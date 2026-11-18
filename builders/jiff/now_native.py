"""The now area's kit functions (now.py) on the llvm kit (kit_native.py): each platform's own facilities, the
configuration's (llvm_config.py `os`: a function whose body differs by os is a record of the staged bodies by os, its
field the configuration's os). Every os's libc is reached through libc-2.42.atz (`size_t` and `ssize_t` its `usize`
and `isize`).

- linux (libc): the clocks are `clock_gettime` (`CLOCK_REALTIME`, `CLOCK_MONOTONIC`) into a heap `timespec`
  (an owned 16-byte vec: the target's structs have no zero to bind one on the stack); the platform's zone is the
  file `/etc/localtime`; a link is `readlink` into a buffer doubling from 256 bytes until the target fits (Rust's
  `fs::read_link`).
- wasi (wasi-libc, WASI preview 1): the clocks are WASI's `clock_time_get` (realtime, monotonic; precision 1, as
  Rust's std asks; wasi-libc's `clockid_t` is no integer), its unsigned 64-bit nanoseconds into a heap cell; there
  is no platform zone and no link (jiff's fallback `sys`).
- both: `TZ` is `getenv`'s value, copied (a zone keeps views into what it was read from); a file is
  `open(O_RDONLY | O_CLOEXEC)` (wasi-libc's resolves the path under the preopened directories, as Rust's `fs::read`
  there) then `read` to the end (retrying `EINTR`, as Rust's `read_to_end`); a path holding a NUL is no C string
  (Rust's `run_path_with_cstr` fails), so neither is read. The flags and the errno are the os's libc's.
- the cache cell (jiff's `CACHE`, one per process) is a zeroed static block of the entry beside a flag, read and
  written in place; the programs are single-threaded (jiff's lock guards threads)."""

from collections import namedtuple

from ..eco_mb import p
from ..target_mb import conv, ptr_at

# An os's libc constants: `open`'s flags, `EINTR`, and the clocks' ids (`clock_gettime`'s on linux, WASI's
# `clockid` on wasi).
Os = namedtuple("Os", ["o_rdonly", "o_cloexec", "eintr", "clock_realtime", "clock_monotonic"])
OSES = {
    "linux": Os(0, 0o2000000, 4, 0, 1),
    # wasi-libc: `O_RDONLY` is `O_READ` (0x04000000), `O_CLOEXEC` 0; `EINTR` is WASI's errno `intr`
    "wasi": Os(0x04000000, 0, 27, 0, 1),
}
# Rust's `fs::read_link`'s first buffer
LINK_CAPACITY = 256
# the bytes a read asks for at a time
READ_CHUNK = 8192

# setup-block bindings (types), exported to the module level
SETUP = ["t_i64_p", "t_u64_p", "t_pv", "t_i32_p", "t_i8_p", "t_system_cache_p"]


def setup(e, out):
    """The types of the bodies, made in the kit's setup block (after the structs)."""
    lib = e.v("lib")

    def ptr(to):
        return e.call(e.fld(lib, "ptr"), to)

    out.append(e.let("t_pv", ptr(e.fld(lib, "void"))))
    out.append(e.let("t_i32_p", ptr(e.fld(lib, "i32"))))
    out.append(e.let("t_system_cache_p", ptr(e.v("s_system_cache"))))
    out.append(e.let("t_i64_p", ptr(e.fld(lib, "i64"))))
    out.append(e.let("t_u64_p", ptr(e.fld(lib, "u64"))))
    out.append(e.let("t_i8_p", ptr(e.fld(lib, "i8"))))


def top(e, x):
    """The module-level dependencies of the bodies: libc, WASI's clock (a call adds the import: wasi's bodies only),
    the text constants and the static blocks."""
    lib = e.v("lib")

    def dep(name, factory, field):
        x.append(e.let(name, e.call(e.fld(lib, factory), e.rec(p("name", e.s(name)), field))))

    x.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    x.append(e.let("wasi", e.import_local("wasi", "wasi-0.1-llvm.atz")))
    imported = e.rec(
        p("module", e.fld(e.v("wasi"), "module")),
        p("name", e.s("clock_time_get")),
        p("ty", e.fld(e.v("wasi"), "clock_time_get_t")),
    )
    x.append(e.let("wasi_clock_time_get", e.call(e.fld(lib, "import_fn"), imported)))
    dep("jiff_c_tz", "cstr_dep", p("text", e.s("TZ")))
    dep("jiff_c_localtime", "cstr_dep", p("text", e.s("/etc/localtime")))
    dep("jiff_cache_flag", "alloc_dep", p("ty", e.fld(lib, "i8")))
    dep("jiff_cache", "alloc_dep", p("ty", e.v("s_system_cache")))


class _Code:
    """Staged code in a kit function body (module bindings one stage up); every body is one block labeled `fn`."""

    def __init__(self, e, body, os):
        self.e = e
        self.body = body
        self.os = OSES[os]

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
        """A pointer's address, an `isize`."""
        return self.conv("ptr_to_int", ptr, self.t("isize"))

    def offset(self, ptr, n, ty):
        """The pointer `n` (an i32) bytes after `ptr`, as the pointer type binding `ty`."""
        moved = self.e.mb.operator_add(self.addr(ptr), self.wrap(n, "isize"))
        return self.conv("int_to_ptr", moved, self.lo(ty))

    def is_null(self, ptr):
        return self.e.eq(self.addr(ptr), self.n(0, "isize"))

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
    entry = ptr_at(k.e, k.cast(k.call("jiff_cache", k.e.tup()), "t_system_cache_p"), k.e.n(0))
    flag = ptr_at(k.e, k.cast(k.call("jiff_cache_flag", k.e.tup()), "t_i8_p"), k.e.n(0))
    return entry, flag


def _cache_bodies(k):
    e = k.e
    flag_t = "i8"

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


def _clock_bodies(k):
    """The clocks: linux's `clock_gettime` into a `timespec`, wasi's `clock_time_get` nanoseconds."""
    e = k.e
    linux = k.os is OSES["linux"]

    def clock(clock_id, wrap):
        def timespec():
            def field(i):
                return ptr_at(e, k.cast(k.data("ts"), "t_i64_p"), e.n(i))

            reading = k.union("n_system_clock_reading", "timespec", _system_time(k, field(0), k.wrap(field(1), "i32")))
            return k.block(
                *k.fresh_bytes("ts", k.n(16, "i32")),
                k.libc("clock_gettime", k.n(clock_id, "i32"), k.cast(k.data("ts"), "t_pv")),
                k.leave(wrap(reading)),
            )

        def nanos():
            cell = ptr_at(e, k.cast(k.data("ns"), "t_u64_p"), e.n(0))
            reading = k.union("n_system_clock_reading", "nanos", k.wrap(cell, "i64"))
            return k.block(
                *k.fresh_bytes("ns", k.n(8, "i32")),
                k.call("wasi_clock_time_get", k.n(clock_id, "u32"), k.n(1, "u64"), k.cast(k.data("ns"), "t_u64_p")),
                k.leave(wrap(reading)),
            )

        return timespec if linux else nanos

    return {
        "system_clock": clock(k.os.clock_realtime, lambda r: r),
        "system_monotonic": clock(k.os.clock_monotonic, lambda r: k.some("system_clock_reading", r)),
    }


def _zone_bodies(k):
    """Where the platform keeps its zone, and links: linux's `/etc/localtime` and `readlink`; none on wasi."""
    e = k.e

    def zone_default():
        return k.block(k.leave(k.union("n_system_zone_default_kind", "path", k.text_dep("jiff_c_localtime"))))

    def read_link():
        got = lambda: k.wrap(e.v("got"), "i32")  # noqa: E731
        return k.block(
            *_c_path(k, "cp"),
            e.let("cap", k.n(LINK_CAPACITY, "i32")),
            e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
            e.let("got", k.n(0, "isize")),
            k.loop(
                "link",
                e.call_m(e.v("buf"), "zeroed", e.v("cap")),
                e.mb.set(e.v("got"), k.libc("readlink", k.data("cp"), k.data("buf"), k.wrap(e.v("cap"), "usize"))),
                k.if_(k.lt(e.v("got"), k.n(0, "isize")), k.leave(k.none("bytes"))),
                k.if_(k.lt(got(), e.v("cap")), k.brk("link")),
                e.mb.set(e.v("cap"), k.add(e.v("cap"), e.v("cap"))),
            ),
            k.leave(k.some("bytes", k.kept("buf", got()))),
        )

    if k.os is OSES["linux"]:
        return {"system_zone_default": zone_default, "system_read_link": read_link}
    return {
        "system_zone_default": lambda: k.block(k.leave(k.union("n_system_zone_default_kind", "none"))),
        "system_read_link": lambda: k.block(k.leave(k.none("bytes"))),
    }


def _libc_bodies(k):
    """`TZ` and a file's bytes, through the os's libc."""
    e = k.e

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

    def read_file():
        errno = ptr_at(e, k.cast(k.libc("__errno_location"), "t_i32_p"), e.n(0))
        return k.block(
            *_c_path(k, "cp"),
            e.let("fd", k.libc("open", k.data("cp"), k.n(k.os.o_rdonly | k.os.o_cloexec, "i32"))),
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
                        k.n(READ_CHUNK, "usize"),
                    ),
                ),
                k.if_(
                    k.lt(e.v("got"), k.n(0, "isize")),
                    k.if_(k.eq(errno, k.n(k.os.eintr, "i32")), k.cont("read")),
                    k.libc("close", e.v("fd")),
                    k.leave(k.none("bytes")),
                ),
                k.if_(k.eq(e.v("got"), k.n(0, "isize")), k.brk("read")),
                e.mb.set(e.v("len"), k.add(e.v("len"), k.wrap(e.v("got"), "i32"))),
            ),
            k.libc("close", e.v("fd")),
            k.leave(k.some("bytes", k.kept("buf", e.v("len")))),
        )

    return {"system_env_tz": env_tz, "system_read_file": read_file}


def _os_bodies(e, body, os):
    """{kit function name: thunk of its body statements} on the os `os`."""
    k = _Code(e, body, os)
    out = _cache_bodies(k)
    out.update(_clock_bodies(k))
    out.update(_zone_bodies(k))
    out.update(_libc_bodies(k))
    return out


def bodies(e, body):
    """{kit function name: its staged body}: the record of its staged bodies by os, its field the configuration's
    os (`lib.config.os`)."""
    by_os = {os: _os_bodies(e, body, os) for os in OSES}
    names = sorted(by_os["linux"])
    assert all(sorted(b) == names for b in by_os.values()), by_os
    os_ = e.fld(e.v("lib"), "config", "os")
    return {
        n: e.mb.field(e.rec(*[p(os, e.stage(e.seq(*b[n]()))) for os, b in by_os.items()]), os_) for n in names
    }
