"""The now area's kit functions (now.py) on the wat and llvm kits (kit_native.py): each platform's own facilities.

- llvm (Linux, libc): the clocks are `clock_gettime` (`CLOCK_REALTIME`, `CLOCK_MONOTONIC`) into a heap `timespec`
  (an owned 16-byte vec: the target's structs have no zero to bind one on the stack);
  `TZ` is `getenv`'s value, copied (a zone keeps views into what it was read from); the platform's zone is the file
  `/etc/localtime`; a link is `readlink` into a buffer doubling from 256 bytes until the target fits (Rust's
  `fs::read_link`), a file `open(O_RDONLY | O_CLOEXEC)` then `read` to the end (retrying `EINTR`, as Rust's
  `read_to_end`); a path holding a NUL is no C string (Rust's `run_path_with_cstr` fails), so neither is read.
- wasm (wasi preview 1): the clocks are `clock_time_get` (realtime, monotonic; precision 1, as Rust's std asks);
  the environment is `environ_get`'s whole buffer (`environ`); there is no platform zone and no link (jiff's
  fallback `sys`); a file is read as wasi-libc's `open` finds it, which Rust's `fs::read` calls: the path made
  absolute (the working directory is `/`: an empty path, `.` or `./` is `/`, a leading `./` is dropped), its
  leading slashes dropped, under the preopened directory (fds from 3 until `fd_prestat_get` fails) with the longest
  matching name (its own leading `/`, `./` and `.` stripped; a name matches whole path components, its trailing
  slashes ignored; the empty name matches any path; the last of equal lengths wins), opened relative to it
  (`path_open`, following links, with the directory's inheriting rights) and read with `fd_read` to the end.
- the cache cell (jiff's `CACHE`, one per process) is a zeroed static block of the entry beside a flag, read and
  written in place; the programs are single-threaded (jiff's lock guards threads)."""

from ..eco_mb import p
from ..target_mb import conv, ptr_at

O_RDONLY = 0
O_CLOEXEC = 0o2000000
EINTR = 4
CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1
# Rust's `fs::read_link`'s first buffer
LINK_CAPACITY = 256
# the bytes a read asks for at a time
READ_CHUNK = 8192
# wasi's `lookupflags::symlink_follow`
WASI_SYMLINK_FOLLOW = 1
# the u32 cells of the wasi scratch block: the clock's u64 (0, 1), `environ_sizes_get`'s count and size (2, 3), a
# prestat (4: its tag byte, 5: its name's length), `path_open`'s fd (6), `fd_read`'s count (7), an iovec (8, 9)
WASI_CELLS = 10
# a wasi fdstat (24 bytes: its inheriting rights, a u64, at byte 16)
WASI_FDSTAT = 24

# setup-block bindings (types), exported to the module level
SETUP = {
    "llvm": ["t_i64_p", "t_pv", "t_i32_p", "t_i8_p", "t_system_cache_p"],
    "wasm": ["t_pv", "t_u8_p", "t_u32_p", "t_u64_p", "t_i32_p", "t_pp_u8", "t_system_cache_p"],
}
WASI_IMPORTS = [
    "clock_time_get",
    "environ_sizes_get",
    "environ_get",
    "fd_prestat_get",
    "fd_prestat_dir_name",
    "fd_fdstat_get",
    "path_open",
    "fd_read",
    "fd_close",
]


def setup(e, out, kind):
    """The types of the bodies, made in the kit's setup block (after the structs)."""
    lib = e.v("lib")

    def ptr(to):
        return e.call(e.fld(lib, "ptr"), to)

    out.append(e.let("t_pv", ptr(e.fld(lib, "void"))))
    out.append(e.let("t_i32_p", ptr(e.fld(lib, "i32"))))
    out.append(e.let("t_system_cache_p", ptr(e.v("s_system_cache"))))
    if kind == "llvm":
        out.append(e.let("t_i64_p", ptr(e.fld(lib, "i64"))))
        out.append(e.let("t_i8_p", ptr(e.fld(lib, "i8"))))
    else:
        out.append(e.let("t_u8_p", ptr(e.fld(lib, "u8"))))
        out.append(e.let("t_u32_p", ptr(e.fld(lib, "u32"))))
        out.append(e.let("t_u64_p", ptr(e.fld(lib, "u64"))))
        out.append(e.let("t_pp_u8", ptr(ptr(e.fld(lib, "u8")))))


def top(e, x, kind):
    """The module-level dependencies of the bodies: libc (llvm) or the wasi imports (wasm), the text constants and
    the static blocks."""
    lib = e.v("lib")

    def dep(name, factory, field):
        x.append(e.let(name, e.call(e.fld(lib, factory), e.rec(p("name", e.s(name)), field))))

    if kind == "llvm":
        x.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
        dep("jiff_c_tz", "cstr_dep", p("text", e.s("TZ")))
        dep("jiff_c_localtime", "cstr_dep", p("text", e.s("/etc/localtime")))
        dep("jiff_cache_flag", "alloc_dep", p("ty", e.fld(lib, "i8")))
        dep("jiff_cache", "alloc_dep", p("ty", e.v("s_system_cache")))
        return
    x.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    for name in WASI_IMPORTS:
        imported = e.rec(
            p("module", e.fld(e.v("wasi"), "module")),
            p("name", e.s(name)),
            p("ty", e.fld(e.v("wasi"), name + "_t")),
        )
        x.append(e.let("wasi_" + name, e.call(e.fld(lib, "import_fn"), imported)))
    x.append(e.let("values", e.import_local("values", "values.atz")))
    dep("jiff_wasi_cells", "alloc_dep", p("size", e.n(4 * WASI_CELLS)))
    dep("jiff_wasi_fdstat", "alloc_dep", p("size", e.n(WASI_FDSTAT)))
    dep("jiff_cache_flag", "alloc_dep", p("size", e.n(4)))
    dep("jiff_cache", "alloc_dep", p("size", e.call(e.fld(e.v("values"), "size"), e.v("s_system_cache"))))


class _Code:
    """Staged code in a kit function body (module bindings one stage up); every body is one block labeled `fn`."""

    def __init__(self, e, body, kind):
        self.e = e
        self.body = body
        self.kind = kind

    def lo(self, name):
        return self.e.lower(self.e.v(name))

    def lof(self, base, name):
        return self.e.lower(self.e.fld(self.e.v(base), name))

    def t(self, prim):
        """The target type `prim` (a lib field: `i32`, `u64`, ...)."""
        return self.lof("lib", prim)

    def n(self, value, prim):
        return self.e.mb.as_(self.e.n(value), self.t(prim))

    def wrap(self, x, prim):
        return self.e.call_m(x, "wrap", self.t(prim))

    def conv(self, name, value, to):
        return conv(self.e, self.lof("lib", name), value, to)

    def cast(self, value, ty):
        """The pointer `value` as the pointer type binding `ty`."""
        return self.conv("ptr_cast", value, self.lo(ty))

    def addr(self, ptr):
        """A pointer's address: i64 on llvm, i32 on wasm."""
        return self.conv("ptr_to_int", ptr, self.t(self.int_t()))

    def int_t(self):
        return "i64" if self.kind == "llvm" else "i32"

    def offset(self, ptr, n, ty):
        """The pointer `n` (an i32) bytes after `ptr`, as the pointer type binding `ty`."""
        moved = self.e.mb.operator_add(self.addr(ptr), self.wrap(n, self.int_t()))
        return self.conv("int_to_ptr", moved, self.lo(ty))

    def is_null(self, ptr):
        return self.e.eq(self.addr(ptr), self.n(0, self.int_t()))

    def call(self, f, *args):
        """A call of the module-level callable `f`."""
        e = self.e
        return e.call(self.lo(f), args[0] if len(args) == 1 else e.tup(*args))

    def libc(self, f, *args):
        e = self.e
        return e.call(self.lof("c", f), e.tup() if not args else args[0] if len(args) == 1 else e.tup(*args))

    def leave(self, value):
        return self.e.mb.return_to("fn", value)

    def loop(self, label, *stmts):
        e = self.e
        return e.mb.labeled(label, e.mb.loop(e.mb.labeled(label + "_c", e.seq(*stmts))))

    def brk(self, label):
        return self.e.mb.return_label(label)

    def cont(self, label):
        return self.e.mb.return_label(label + "_c")

    def if_(self, cond, *then):
        return self.e.if_only(cond, self.e.seq(*then))

    def lt(self, a, b):
        return self.e.mb.operator_lt(a, b)

    def ge(self, a, b):
        return self.e.mb.operator_ge(a, b)

    def add(self, a, b):
        return self.e.mb.operator_add(a, b)

    def sub(self, a, b):
        return self.e.mb.operator_sub(a, b)

    def eq(self, a, b):
        return self.e.eq(a, b)

    def ne(self, a, b):
        return self.e.not_(self.e.eq(a, b))

    def bool(self, value):
        return self.e.mb.as_(self.e.b(value), self.t("i1"))

    def byte(self, view, i):
        """The byte `i` (an i32) of the `str` `view` (an expression thunk), as an i32."""
        return self.e.mb.as_(self.e.call_m(view(), "at", i), self.t("i32"))

    def length(self, view):
        return self.wrap(self.e.fld(view(), "len"), "i32")

    def str_of(self, ptr, n):
        """The `str` over `n` (an i32) bytes at the `ptr(u8)` `ptr`."""
        return self.e.mb.as_(self.e.tup(ptr, n), self.lo("str_of"))

    def text_dep(self, name):
        """The `str` of the text dependency `name`."""
        return self.e.mb.as_(self.e.call(self.lo(name), self.e.tup()), self.lo("str_of"))

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        return self.e.mb.field(self.e.call(self.lo(name), self.e.tup()), self.e.n(0))

    def fresh_bytes(self, name, n):
        """Statements binding `name` to a new owned byte vec of `n` (an i32) zero bytes (freed when the binding
        drops, unless `kept` takes its bytes)."""
        e = self.e
        return [e.let(name, e.call(self.lo("bytes_new"), e.tup())), e.call_m(e.v(name), "zeroed", n)]

    def kept(self, name, n):
        """The `str` over the first `n` (an i32) bytes of the owned byte vec binding `name`, whose ownership is
        given up (`forget`): its bytes outlive the function (a zone keeps views into what it was read from)."""
        e = self.e
        return self.str_of(e.fld(e.call(e.fld(e.v(name), "forget"), e.tup()), "data"), n)

    def data(self, name):
        return self.e.fld(self.e.v(name), "data")

    def union(self, name, variant, payload=None):
        """The kit union `name`'s (`n_<enum>`) value `variant`."""
        e = self.e
        u = self.body.union(name)
        return e.mb.as_(e.call(e.fld(u, variant), e.tup() if payload is None else payload), e.fld(u, "type"))

    def some(self, ty, value):
        return self.e.call(self.e.fld(self.body.option(ty), "some"), value)

    def none(self, ty):
        return self.e.call(self.e.fld(self.body.option(ty), "none"), self.e.tup())

    def block(self, *stmts):
        """The body: one block labeled `fn`, left by `leave`."""
        e = self.e
        return [e.ret(e.mb.labeled("fn", e.seq(*stmts)))]


def _system_time(k, seconds, nanoseconds):
    return k.e.mb.as_(k.e.rec(p("seconds", seconds), p("nanoseconds", nanoseconds)), k.body.struct("system_time"))


def _cache_cell(k):
    """The places of the cache block's entry and flag."""
    flag_ty = "t_i8_p" if k.kind == "llvm" else "t_i32_p"
    entry = ptr_at(k.e, k.cast(k.call("jiff_cache", k.e.tup()), "t_system_cache_p"), k.e.n(0))
    flag = ptr_at(k.e, k.cast(k.call("jiff_cache_flag", k.e.tup()), flag_ty), k.e.n(0))
    return entry, flag


def _cache_bodies(k):
    e = k.e
    flag_t = "i8" if k.kind == "llvm" else "i32"

    def get():
        entry, flag = _cache_cell(k)
        return k.block(
            k.if_(k.eq(flag, k.n(0, flag_t)), k.leave(k.none("system_cache"))),
            k.leave(k.some("system_cache", entry)),
        )

    def store():
        entry, flag = _cache_cell(k)
        entry2, _ = _cache_cell(k)
        return k.block(
            e.mb.set(entry, e.v("entry")),
            e.mb.set(flag, k.n(1, flag_t)),
            k.leave(e.fld(entry2, "tz")),
        )

    return {"system_cache_get": get, "system_cache_store": store}


def _c_path(k, name):
    """Statements binding `name` to an owned NUL-terminated copy of the parameter `path`, leaving with none when
    the path holds a NUL."""
    e = k.e
    path = lambda: e.v("path")  # noqa: E731
    return [
        e.let(name, e.mb.as_(e.call(k.lo("bytes_new"), e.tup()), k.lo("bytes_own"))),
        e.let("ci", k.n(0, "i32")),
        k.loop(
            "cpath",
            k.if_(k.ge(e.v("ci"), k.length(path)), k.brk("cpath")),
            k.if_(k.eq(k.byte(path, e.v("ci")), k.n(0, "i32")), k.leave(k.none("bytes"))),
            e.call_m(e.v(name), "push", e.call_m(path(), "at", e.v("ci"))),
            e.mb.set(e.v("ci"), k.add(e.v("ci"), k.n(1, "i32"))),
        ),
        e.call_m(e.v(name), "push", k.n(0, "u8")),
    ]


def _llvm_bodies(k):
    e = k.e

    def clock(clock_id, wrap):
        def made():
            def field(i):
                return ptr_at(e, k.cast(k.data("ts"), "t_i64_p"), e.n(i))

            reading = k.union("n_system_clock_reading", "timespec", _system_time(k, field(0), k.wrap(field(1), "i32")))
            return k.block(
                *k.fresh_bytes("ts", k.n(16, "i32")),
                k.libc("clock_gettime", k.n(clock_id, "i32"), k.cast(k.data("ts"), "t_pv")),
                k.leave(wrap(reading)),
            )

        return made

    def env_tz():
        value = k.union("n_system_env_reading", "value", k.kept("tz", k.wrap(e.v("n"), "i32")))
        return k.block(
            e.let("p", k.libc("getenv", k.cstr("jiff_c_tz"))),
            k.if_(k.is_null(e.v("p")), k.leave(k.union("n_system_env_reading", "unset"))),
            e.let("n", k.libc("strlen", e.v("p"))),
            *k.fresh_bytes("tz", k.wrap(e.v("n"), "i32")),
            k.libc("memcpy", k.cast(k.data("tz"), "t_pv"), k.cast(e.v("p"), "t_pv"), e.v("n")),
            k.leave(value),
        )

    def zone_default():
        return k.block(k.leave(k.union("n_system_zone_default_kind", "path", k.text_dep("jiff_c_localtime"))))

    def read_link():
        got = lambda: k.wrap(e.v("got"), "i32")  # noqa: E731
        return k.block(
            *_c_path(k, "cp"),
            e.let("cap", k.n(LINK_CAPACITY, "i32")),
            e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
            e.let("got", k.n(0, "i64")),
            k.loop(
                "link",
                e.call_m(e.v("buf"), "zeroed", e.v("cap")),
                e.mb.set(e.v("got"), k.libc("readlink", k.data("cp"), k.data("buf"), k.wrap(e.v("cap"), "u64"))),
                k.if_(k.lt(e.v("got"), k.n(0, "i64")), k.leave(k.none("bytes"))),
                k.if_(k.lt(got(), e.v("cap")), k.brk("link")),
                e.mb.set(e.v("cap"), k.add(e.v("cap"), e.v("cap"))),
            ),
            k.leave(k.some("bytes", k.kept("buf", got()))),
        )

    def read_file():
        errno = ptr_at(e, k.cast(k.libc("__errno_location"), "t_i32_p"), e.n(0))
        return k.block(
            *_c_path(k, "cp"),
            e.let("fd", k.libc("open", k.data("cp"), k.n(O_RDONLY | O_CLOEXEC, "i32"))),
            k.if_(k.lt(e.v("fd"), k.n(0, "i32")), k.leave(k.none("bytes"))),
            e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
            e.let("len", k.n(0, "i32")),
            k.loop(
                "read",
                e.call_m(e.v("buf"), "zeroed", k.add(e.v("len"), k.n(READ_CHUNK, "i32"))),
                e.let(
                    "got",
                    k.libc(
                        "read",
                        e.v("fd"),
                        k.offset(k.data("buf"), e.v("len"), "t_pv"),
                        k.n(READ_CHUNK, "u64"),
                    ),
                ),
                k.if_(
                    k.lt(e.v("got"), k.n(0, "i64")),
                    k.if_(k.eq(errno, k.n(EINTR, "i32")), k.cont("read")),
                    k.libc("close", e.v("fd")),
                    k.leave(k.none("bytes")),
                ),
                k.if_(k.eq(e.v("got"), k.n(0, "i64")), k.brk("read")),
                e.mb.set(e.v("len"), k.add(e.v("len"), k.wrap(e.v("got"), "i32"))),
            ),
            k.libc("close", e.v("fd")),
            k.leave(k.some("bytes", k.kept("buf", e.v("len")))),
        )

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda r: r),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda r: k.some("system_clock_reading", r)),
        "system_env_tz": env_tz,
        "system_zone_default": zone_default,
        "system_read_link": read_link,
        "system_read_file": read_file,
    }


def _wasm_bodies(k):
    e = k.e
    v = e.v

    def cells(ty):
        return k.cast(k.call("jiff_wasi_cells", e.tup()), ty)

    def cell(i):
        """The u32 cell `i` of the scratch block."""
        return ptr_at(e, cells("t_u32_p"), e.n(i))

    def cell_p(i, ty):
        """The address of the u32 cell `i`, as the pointer type binding `ty`."""
        return k.offset(cells("t_pv"), k.n(4 * i, "i32"), ty)

    def clock(clock_id, wrap):
        def made():
            nanos = k.wrap(ptr_at(e, cells("t_u64_p"), e.n(0)), "i64")
            return k.block(
                k.call("wasi_clock_time_get", k.n(clock_id, "u32"), k.n(1, "u64"), cells("t_u64_p")),
                k.leave(wrap(k.union("n_system_clock_reading", "nanos", nanos))),
            )

        return made

    def env_tz():
        size = lambda: k.wrap(cell(3), "i32")  # noqa: E731
        environ = k.union("n_system_env_reading", "environ", k.kept("buf", size()))
        return k.block(
            e.let("errno", k.call("wasi_environ_sizes_get", cell_p(2, "t_u32_p"), cell_p(3, "t_u32_p"))),
            k.if_(k.ne(v("errno"), k.n(0, "u16")), k.leave(k.union("n_system_env_reading", "unset"))),
            *k.fresh_bytes("ptrs", k.wrap(k.e.mb.operator_mul(cell(2), k.n(4, "u32")), "i32")),
            *k.fresh_bytes("buf", size()),
            e.let("errno2", k.call("wasi_environ_get", k.cast(k.data("ptrs"), "t_pp_u8"), k.data("buf"))),
            k.if_(k.ne(v("errno2"), k.n(0, "u16")), k.leave(k.union("n_system_env_reading", "unset"))),
            k.leave(environ),
        )

    def zone_default():
        return k.block(k.leave(k.union("n_system_zone_default_kind", "none")))

    def read_link():
        return k.block(k.leave(k.none("bytes")))

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda r: r),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda r: k.some("system_clock_reading", r)),
        "system_env_tz": env_tz,
        "system_zone_default": zone_default,
        "system_read_link": read_link,
        "system_read_file": lambda: _wasm_read_file(k, cell, cell_p, cells),
    }


def _copy(k, dst, src, start, end):
    """A loop pushing the bytes `start` to `end` (i32 expression thunks) of the `str` `src` (a thunk) onto the vec
    binding `dst`."""
    e = k.e
    i = "i_" + dst
    return [
        e.let(i, start()),
        k.loop(
            "copy_" + dst,
            k.if_(k.ge(e.v(i), end()), k.brk("copy_" + dst)),
            e.call_m(e.v(dst), "push", e.call_m(src(), "at", e.v(i))),
            e.mb.set(e.v(i), k.add(e.v(i), k.n(1, "i32"))),
        ),
    ]


def _wasm_read_file(k, cell, cell_p, cells):
    """wasi-libc's `open(path, O_RDONLY)` (preopen lookup, `path_open`), then the reads to the end."""
    e = k.e
    v = e.v
    slash, dot = ord("/"), ord(".")
    path = lambda: v("path")  # noqa: E731
    n = lambda: k.length(path)  # noqa: E731
    at = lambda view, i: k.byte(view, i)  # noqa: E731
    i32 = lambda x: k.n(x, "i32")  # noqa: E731
    absv = lambda: v("abs_view")  # noqa: E731
    # make_absolute: the path itself when absolute, else `/` and the path (a leading `./` dropped; empty, `.` or
    # `./` alone are the working directory, `/`)
    dot_slash = lambda: e.mb.operator_and(  # noqa: E731
        k.ge(n(), i32(2)), e.mb.operator_and(k.eq(at(path, i32(0)), i32(dot)), k.eq(at(path, i32(1)), i32(slash)))
    )
    cwd_only = e.mb.operator_or(
        k.eq(n(), i32(0)),
        e.mb.operator_or(
            e.mb.operator_and(k.eq(n(), i32(1)), k.eq(at(path, i32(0)), i32(dot))),
            e.mb.operator_and(k.eq(n(), i32(2)), dot_slash()),
        ),
    )
    absolute = e.mb.operator_and(k.ge(n(), i32(1)), k.eq(at(path, i32(0)), i32(slash)))
    make_absolute = e.if_else(
        absolute,
        e.seq(*_copy(k, "abs", path, lambda: i32(0), n)),
        e.seq(
            e.call_m(v("abs"), "push", k.n(slash, "u8")),
            e.if_only(
                e.not_(cwd_only),
                e.seq(
                    e.let("skip", e.if_else(dot_slash(), i32(2), i32(0))),
                    *_copy(k, "abs", path, lambda: v("skip"), n),
                ),
            ),
        ),
    )
    alen = lambda: k.length(absv)  # noqa: E731
    # the path's start past its leading slashes
    strip = [
        e.let("q", i32(0)),
        k.loop(
            "strip",
            k.if_(k.ge(v("q"), alen()), k.brk("strip")),
            k.if_(k.ne(at(absv, v("q")), i32(slash)), k.brk("strip")),
            e.mb.set(v("q"), k.add(v("q"), i32(1))),
        ),
        e.let("rest", k.sub(alen(), v("q"))),
    ]
    name = lambda: v("name_view")  # noqa: E731
    # the preopen's name: its length (to a NUL), its start past wasi-libc's `strip_prefixes`
    name_bounds = [
        e.let("nl", i32(0)),
        k.loop(
            "nul",
            k.if_(k.ge(v("nl"), k.wrap(cell(5), "i32")), k.brk("nul")),
            k.if_(k.eq(at(name, v("nl")), i32(0)), k.brk("nul")),
            e.mb.set(v("nl"), k.add(v("nl"), i32(1))),
        ),
        e.let("ns", i32(0)),
        k.loop(
            "prefixes",
            k.if_(
                e.mb.operator_and(k.lt(v("ns"), v("nl")), k.eq(at(name, v("ns")), i32(slash))),
                e.mb.set(v("ns"), k.add(v("ns"), i32(1))),
                k.cont("prefixes"),
            ),
            k.if_(
                e.mb.operator_and(
                    k.lt(k.add(v("ns"), i32(1)), v("nl")),
                    e.mb.operator_and(
                        k.eq(at(name, v("ns")), i32(dot)), k.eq(at(name, k.add(v("ns"), i32(1))), i32(slash))
                    ),
                ),
                e.mb.set(v("ns"), k.add(v("ns"), i32(2))),
                k.cont("prefixes"),
            ),
            k.if_(
                e.mb.operator_and(k.eq(k.add(v("ns"), i32(1)), v("nl")), k.eq(at(name, v("ns")), i32(dot))),
                e.mb.set(v("ns"), k.add(v("ns"), i32(1))),
                k.cont("prefixes"),
            ),
            k.brk("prefixes"),
        ),
        e.let("plen", k.sub(v("nl"), v("ns"))),
    ]
    # wasi-libc's `prefix_matches(prefix, plen, path)` over the stripped path: the empty prefix matches; else the
    # path starts with the prefix and goes on with `/` or ends there (the prefix's trailing slashes ignored)
    compare = [
        e.let("same", k.ge(v("rest"), v("plen"))),
        e.let("j", i32(0)),
        k.loop(
            "cmp",
            k.if_(e.not_(v("same")), k.brk("cmp")),
            k.if_(k.ge(v("j"), v("plen")), k.brk("cmp")),
            k.if_(
                k.ne(at(absv, k.add(v("q"), v("j"))), at(name, k.add(v("ns"), v("j")))),
                e.mb.set(v("same"), k.bool(False)),
            ),
            e.mb.set(v("j"), k.add(v("j"), i32(1))),
        ),
        e.let("pi", v("plen")),
        k.loop(
            "trail",
            k.if_(k.ge(i32(0), v("pi")), k.brk("trail")),
            k.if_(k.ne(at(name, k.add(v("ns"), k.sub(v("pi"), i32(1)))), i32(slash)), k.brk("trail")),
            e.mb.set(v("pi"), k.sub(v("pi"), i32(1))),
        ),
        e.let(
            "whole",
            e.mb.operator_or(
                k.ge(v("pi"), v("rest")),
                e.mb.operator_and(k.lt(v("pi"), v("rest")), k.eq(at(absv, k.add(v("q"), v("pi"))), i32(slash))),
            ),
        ),
        e.let("hit", e.mb.operator_or(k.eq(v("plen"), i32(0)), e.mb.operator_and(v("same"), v("whole")))),
    ]
    # the preopens: the matching one with the longest name (the last of equal lengths)
    # the prestat's tag byte (0: a directory)
    tag = e.mb.as_(ptr_at(e, cell_p(4, "t_u8_p"), e.n(0)), k.t("i32"))
    preopens = [
        e.let("best", i32(-1)),
        e.let("best_len", i32(0)),
        e.let("fd", i32(3)),
        k.loop(
            "pre",
            k.if_(k.ne(k.call("wasi_fd_prestat_get", v("fd"), cell_p(4, "t_pv")), k.n(0, "u16")), k.brk("pre")),
            k.if_(
                k.eq(tag, i32(0)),
                *k.fresh_bytes("name", k.wrap(cell(5), "i32")),
                k.if_(
                    k.eq(k.call("wasi_fd_prestat_dir_name", v("fd"), k.data("name"), cell(5)), k.n(0, "u16")),
                    e.let("name_view", e.call_m(v("name"), "slice", e.tup())),
                    *name_bounds,
                    *compare,
                    k.if_(
                        e.mb.operator_and(
                            v("hit"), e.mb.operator_or(k.lt(v("best"), i32(0)), k.ge(v("plen"), v("best_len")))
                        ),
                        e.mb.set(v("best"), v("fd")),
                        e.mb.set(v("best_len"), v("plen")),
                    ),
                ),
            ),
            e.mb.set(v("fd"), k.add(v("fd"), i32(1))),
        ),
        k.if_(k.lt(v("best"), i32(0)), k.leave(k.none("bytes"))),
    ]
    # the relative path: past the match and its slashes, `.` when empty
    relative = [
        e.let("r", k.add(v("q"), v("best_len"))),
        k.loop(
            "rel",
            k.if_(k.ge(v("r"), alen()), k.brk("rel")),
            k.if_(k.ne(at(absv, v("r")), i32(slash)), k.brk("rel")),
            e.mb.set(v("r"), k.add(v("r"), i32(1))),
        ),
        e.let("rel", e.mb.as_(e.call(k.lo("bytes_new"), e.tup()), k.lo("bytes_own"))),
        e.if_else(
            k.ge(v("r"), alen()),
            e.call_m(v("rel"), "push", k.n(dot, "u8")),
            e.seq(*_copy(k, "rel", absv, lambda: v("r"), alen)),
        ),
    ]
    fdstat = k.call("jiff_wasi_fdstat", e.tup())
    inheriting = ptr_at(e, k.offset(k.cast(fdstat, "t_pv"), i32(16), "t_u64_p"), e.n(0))
    inheriting2 = ptr_at(e, k.offset(k.cast(k.call("jiff_wasi_fdstat", e.tup()), "t_pv"), i32(16), "t_u64_p"), e.n(0))
    opened = [
        k.if_(
            k.ne(
                k.call("wasi_fd_fdstat_get", v("best"), k.cast(k.call("jiff_wasi_fdstat", e.tup()), "t_pv")),
                k.n(0, "u16"),
            ),
            k.leave(k.none("bytes")),
        ),
        e.let(
            "errno",
            k.call(
                "wasi_path_open",
                v("best"),
                k.n(WASI_SYMLINK_FOLLOW, "u32"),
                k.data("rel"),
                k.wrap(e.fld(v("rel"), "len"), "u32"),
                k.n(0, "u16"),
                inheriting,
                inheriting2,
                k.n(0, "u16"),
                cell_p(6, "t_i32_p"),
            ),
        ),
        k.if_(k.ne(v("errno"), k.n(0, "u16")), k.leave(k.none("bytes"))),
        e.let("file", ptr_at(e, cell_p(6, "t_i32_p"), e.n(0))),
    ]
    reads = [
        e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
        e.let("len", i32(0)),
        k.loop(
            "read",
            e.call_m(v("buf"), "zeroed", k.add(v("len"), i32(READ_CHUNK))),
            e.mb.set(cell(8), k.wrap(k.addr(k.offset(k.data("buf"), v("len"), "t_pv")), "u32")),
            e.mb.set(cell(9), k.n(READ_CHUNK, "u32")),
            k.if_(
                k.ne(
                    k.call("wasi_fd_read", v("file"), cell_p(8, "t_pv"), k.n(1, "u32"), cell_p(7, "t_u32_p")),
                    k.n(0, "u16"),
                ),
                k.call("wasi_fd_close", v("file")),
                k.leave(k.none("bytes")),
            ),
            k.if_(k.eq(cell(7), k.n(0, "u32")), k.brk("read")),
            e.mb.set(v("len"), k.add(v("len"), k.wrap(cell(7), "i32"))),
        ),
        k.call("wasi_fd_close", v("file")),
        k.leave(k.some("bytes", k.kept("buf", v("len")))),
    ]
    return k.block(
        e.let("abs", e.mb.as_(e.call(k.lo("bytes_new"), e.tup()), k.lo("bytes_own"))),
        make_absolute,
        e.let("abs_view", e.call_m(v("abs"), "slice", e.tup())),
        *strip,
        *preopens,
        *relative,
        *opened,
        *reads,
    )


def bodies(e, body, kind):
    """{kit function name: thunk of its body statements}."""
    k = _Code(e, body, kind)
    out = _cache_bodies(k)
    out.update(_llvm_bodies(k) if kind == "llvm" else _wasm_bodies(k))
    return out
