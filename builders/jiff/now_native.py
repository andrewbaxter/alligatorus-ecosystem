"""jiff-now-<platform>.atz (now_linux.py, now_wasi.py): the now area's functions (now.py) on the llvm kit, over
jiff-llvm.atz built for the platform's triple (kit_native.py: its `setup` types, the functions the area calls,
`fns`, and its text constants, `texts`), the platform's facilities its kit functions (`Platform`). Every platform's
libc is reached through libc-hosted.atz (`size_t` and `ssize_t` its `usize` and `isize`).

- every platform: `TZ` is `getenv`'s value, copied into an owned buffer; a file is `open(O_RDONLY | O_CLOEXEC)` then
  `read` to the end in chunks (retrying `EINTR`, as Rust's `read_to_end`), each chunk's bytes appended to the owned
  buffer; a path holding a NUL is no C string (Rust's `run_path_with_cstr` fails), so neither is read. The flags and
  the errno are the platform's libc's (`Libc`).
- the cache cell (jiff's `CACHE`, one per process) is a static block holding an option of the entry (zeroed: none):
  values.atz's element operations take the option out of its place (`elem_take`) and put one into it (`elem_put`), as
  box-llvm.atz does with its block's element; the first entry put in registers
  `jiff_cache_clear` with libc's `atexit`, which takes the entry out (dropping it) at the program's normal
  exit. The programs are single-threaded (jiff's lock guards threads).
- the clocks, the platform's zone and links are the platform's (`Platform.bodies`)."""

from collections import namedtuple

from ..eco_mb import p
from ..collections import vec
from ..core import values
from ..llvm.app import typed_func_dep
from ..target_mb import conv, ptr_at
from . import core, kit_native, spec

# A platform libc's constants: `open`'s flags and `EINTR`.
Libc = namedtuple("Libc", ["o_rdonly", "o_cloexec", "eintr"])
# A platform: its libc's constants (`Libc`); `imports(e, x)`: the module-level bindings its bodies use;
# `bodies(k)`: {kit function name: thunk of its body statements} of `PLATFORM_FNS`, over the code shorthand `k`.
Platform = namedtuple("Platform", ["libc", "imports", "bodies"])
# the kit functions a platform gives
PLATFORM_FNS = ["system_clock", "system_monotonic", "system_zone_default", "system_read_link"]
# the bytes a read asks for at a time
READ_CHUNK = 8192

# the setup block's bindings (types), the module level's too
SETUP = ["t_i64_p", "t_u64_p", "t_pv", "t_i32_p", "t_i8_p", "t_cache", "t_cache_p"]


def setup_types(e, out):
    """The types of the bodies, made in the module's setup block (after `o_system_cache`)."""
    lib = e.v("lib")

    def ptr(to):
        return e.call(e.fld(lib, "ptr"), to)

    out.append(e.let("t_pv", ptr(e.fld(lib, "void"))))
    out.append(e.let("t_i32_p", ptr(e.fld(lib, "i32"))))
    # the cache cell: the option of the entry
    out.append(e.let("t_cache", e.fld(e.v("o_system_cache"), "type")))
    out.append(e.let("t_cache_p", ptr(e.v("t_cache"))))
    out.append(e.let("t_i64_p", ptr(e.fld(lib, "i64"))))
    out.append(e.let("t_u64_p", ptr(e.fld(lib, "u64"))))
    out.append(e.let("t_i8_p", ptr(e.fld(lib, "i8"))))


def top(e, x):
    """The module-level dependencies of the bodies: libc, the text constants and the static blocks."""
    lib = e.v("lib")

    def dep(name, factory, field):
        x.append(e.let(name, e.call(e.fld(lib, factory), e.rec(p("name", e.s(name)), field))))

    x.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    x.append(e.let("vec_sys", e.import_local("vec_sys", vec.FILE_SYS)))
    x.append(e.let("vec_data_key", e.fld(e.v("vec_sys"), "data_key")))
    dep("jiff_c_tz", "cstr_dep", p("text", e.s("TZ")))
    dep("jiff_cache_registered", "alloc_dep", p("ty", e.fld(lib, "i8")))
    dep("jiff_cache", "alloc_dep", p("ty", e.v("t_cache")))
    x.append(e.let("t_void", e.fld(lib, "void")))


class Code:
    """Staged code in a kit function body (module bindings one stage up); every body is one block labeled `fn`."""

    def __init__(self, e, body, libc):
        self.e = e
        self.body = body
        self.libc_consts = libc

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

    def is_null(self, ptr):
        return self.e.eq(self.conv("ptr_to_int", ptr, self.t("isize")), self.n(0, "isize"))

    def fn_ptr(self, f):
        """The module-level function `f` as a `ptr(void)` (a C callback)."""
        return self.conv("fn_to_ptr", self.lo(f), self.lo("t_pv"))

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
        """The byte `i` (a usize) of the `str` `view` (an expression thunk), as an i32."""
        return self.e.mb.as_(self.e.call_m(view(), "at", i), self.t("i32"))

    def length(self, view):
        return self.e.fld(view(), "len")

    def count(self, n):
        """The byte count `n` a successful `read`/`readlink` returned (an `isize`, ssize_t: non-negative once the -1
        failure is excluded) as a `usize`: the one conversion from C's signed count, lossless there."""
        return self.wrap(n, "usize")

    def str_of(self, ptr, n):
        """The `str` over `n` (a usize) bytes at the `ptr(u8)` `ptr`."""
        return self.e.mb.as_(self.e.tup(ptr, n), self.lo("str_of"))

    def text_dep(self, name):
        """The `str` of the text dependency `name`."""
        return self.e.mb.as_(self.e.call(self.lo(name), self.e.tup()), self.lo("str_of"))

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        return self.e.mb.field(self.e.call(self.lo(name), self.e.tup()), self.e.n(0))

    def fresh_bytes(self, name, n):
        """Statements binding `name` to a new owned byte vec of `n` (a usize) zero bytes (freed when the binding
        drops)."""
        e = self.e
        return [e.let(name, e.call(self.lo("bytes_new"), e.tup())), e.call_m(e.v(name), "zeroed", n)]

    def head(self, name, n):
        """Statements binding `out` to a new owned byte vec of the first `n` (a usize) bytes of the byte vec binding
        `name` (its sub-slice appended)."""
        e = self.e
        sub = e.call_m(e.call_m(e.v(name), "slice", e.tup()), "sub", e.tup(self.n(0, "usize"), n))
        return [e.let("out", e.call(self.lo("bytes_new"), e.tup())), e.call_m(e.v("out"), "extend", sub)]

    def data(self, name):
        """The raw storage of the byte vec binding `name` (vec's sys `data_key`): the buffer a platform call fills."""
        return self.e.mb.field(self.e.v(name), self.lo("vec_data_key"))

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


def _cache_cell(k):
    """The cache cell's place: the option of the entry."""
    e = k.e
    return ptr_at(e, k.cast(k.call("jiff_cache", e.tup()), "t_cache_p"), e.n(0))


def _registered(k):
    """The place of the flag set once `jiff_cache_clear` is registered."""
    e = k.e
    return ptr_at(e, k.cast(k.call("jiff_cache_registered", e.tup()), "t_i8_p"), e.n(0))


def _cache_bodies(k):
    e = k.e

    def swap(value):
        """Statements leaving with the cell's option, `value` (an option) put in its place."""
        return [
            e.let("old", e.call(k.lof("values", "elem_take"), _cache_cell(k))),
            e.call(k.lof("values", "elem_put"), e.tup(_cache_cell(k), value)),
            k.leave(e.call_m(e.v("old"), "move", e.tup())),
        ]

    def take():
        return k.block(*swap(k.none("system_cache")))

    def replace():
        return k.block(
            k.if_(
                k.eq(_registered(k), k.n(0, "i8")),
                e.mb.set(_registered(k), k.n(1, "i8")),
                k.libc("atexit", k.fn_ptr("jiff_cache_clear")),
            ),
            *swap(k.some("system_cache", e.v("entry"))),
        )

    return {"system_cache_take": take, "system_cache_replace": replace}


def _cache_clear(e, x, k):
    """`jiff_cache_clear()`, the cell's exit handler: the cell's option taken out (dropped with its binding), none put
    in its place."""
    body = e.seq(
        e.let("old", e.call(k.lof("values", "elem_take"), _cache_cell(k))),
        e.call(k.lof("values", "elem_put"), e.tup(_cache_cell(k), k.none("system_cache"))),
    )
    x.append(typed_func_dep(e, e.v("lib"), "jiff_cache_clear", [], [], "t_void", body))


def c_path(k, name):
    """Statements binding `name` to an owned NUL-terminated copy of the parameter `path`, leaving with none when
    the path holds a NUL."""
    e = k.e
    path = lambda: e.v("path")  # noqa: E731
    return [
        e.let(name, e.call(k.lo("bytes_new"), e.tup())),
        e.let("ci", k.n(0, "usize")),
        k.loop(
            "cpath",
            k.if_(k.ge(e.v("ci"), k.length(path)), k.brk("cpath")),
            k.if_(k.eq(k.byte(path, e.v("ci")), k.n(0, "i32")), k.leave(k.none("bytes_buf"))),
            e.call_m(e.v(name), "push", e.call_m(path(), "at", e.v("ci"))),
            e.mb.set(e.v("ci"), k.add(e.v("ci"), k.n(1, "usize"))),
        ),
        e.call_m(e.v(name), "push", k.n(0, "u8")),
    ]


def _libc_bodies(k):
    """`TZ` and a file's bytes, through the platform's libc."""
    e = k.e

    def env_tz():
        return k.block(
            e.let("p", k.libc("getenv", k.cstr("jiff_c_tz"))),
            k.if_(k.is_null(e.v("p")), k.leave(k.union("n_system_env_reading", "unset"))),
            e.let("n", k.libc("strlen", e.v("p"))),
            e.let("tz", e.call(k.lo("bytes_new"), e.tup())),
            e.call_m(e.v("tz"), "extend", k.str_of(e.v("p"), e.v("n"))),
            k.leave(k.union("n_system_env_reading", "value", e.v("tz"))),
        )

    def read_file():
        errno = ptr_at(e, k.cast(k.libc("__errno_location"), "t_i32_p"), e.n(0))
        return k.block(
            *c_path(k, "cp"),
            e.let("fd", k.libc("open", k.data("cp"), k.n(k.libc_consts.o_rdonly | k.libc_consts.o_cloexec, "i32"))),
            k.if_(k.lt(e.v("fd"), k.n(0, "i32")), k.leave(k.none("bytes_buf"))),
            e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
            *k.fresh_bytes("chunk", k.n(READ_CHUNK, "usize")),
            k.loop(
                "read",
                e.let("got", k.libc("read", e.v("fd"), k.cast(k.data("chunk"), "t_pv"), k.n(READ_CHUNK, "usize"))),
                k.if_(
                    k.lt(e.v("got"), k.n(0, "isize")),
                    k.if_(k.eq(errno, k.n(k.libc_consts.eintr, "i32")), k.cont("read")),
                    k.libc("close", e.v("fd")),
                    k.leave(k.none("bytes_buf")),
                ),
                k.if_(k.eq(e.v("got"), k.n(0, "isize")), k.brk("read")),
                e.call_m(
                    e.v("buf"),
                    "extend",
                    e.call_m(
                        e.call_m(e.v("chunk"), "slice", e.tup()), "sub", e.tup(k.n(0, "usize"), k.count(e.v("got")))
                    ),
                ),
            ),
            k.libc("close", e.v("fd")),
            k.leave(k.some("bytes_buf", e.v("buf"))),
        )

    return {"system_env_tz": env_tz, "system_read_file": read_file}


def _kit_bodies(e, body, platform):
    """{kit function name: its staged body}: the platform's (`Platform.bodies`) and the shared ones."""
    k = Code(e, body, platform.libc)
    thunks = _cache_bodies(k)
    thunks.update(_libc_bodies(k))
    own = platform.bodies(k)
    assert sorted(own) == sorted(PLATFORM_FNS), sorted(own)
    thunks.update(own)
    assert sorted(thunks) == sorted(f.name for f in kit_native.now_fns() if spec.is_kit_fn(f)), sorted(thunks)
    return {n: e.stage(e.seq(*b())) for n, b in thunks.items()}


def module(e, platform):
    now = kit_native.now_fns()
    now_names = {f.name for f in now}
    jl = e.v("jl")
    x = [
        e.let("jiff_" + kit_native.NOW, e.import_local("jiff_" + kit_native.NOW, core.file_of(kit_native.NOW))),
        e.let("lib", e.import_local("lib", kit_native.LIB)),
        e.let("jl", e.import_local("jl", kit_native.FILE)),
        e.let("values", e.import_local("values", values.FILE)),
    ]
    # jiff-llvm.atz's types (but the other functions' types), the functions the area calls, its text constants
    fn_types = {"fn_t_" + f.name for f in spec.fns_for(kit_native.KIT) if f.name not in now_names}
    fn_types |= {"fn_tp_" + f.name for f in spec.fns_for(kit_native.KIT) if f.name not in now_names}
    for n in kit_native.setup_names():
        if n not in fn_types:
            x.append(e.let(n, e.fld(jl, "setup", n)))
    for n in kit_native.now_calls():
        x.append(e.let("fn_" + n, e.fld(jl, "fns", n)))
    for n in kit_native.now_texts():
        x.append(e.let(n, e.fld(jl, "texts", n)))
    # the bodies' own types, made in a setup block of their own
    setup = [e.let("lib", e.import_local("lib", kit_native.LIB)), e.let("jl", e.import_local("jl", kit_native.FILE))]
    setup.append(e.let("o_system_cache", e.fld(jl, "setup", "o_system_cache")))
    setup_types(e, setup)
    setup.append(e.ret(e.rec(*[p(n, e.v(n)) for n in SETUP])))
    x.append(e.let("kn", e.lower(e.mb.seq(setup))))
    for n in SETUP:
        x.append(e.let(n, e.fld(e.v("kn"), n)))
    top(e, x)
    platform.imports(e, x)
    for f in now:
        kit_native.declare(e, x, f)
    body = kit_native.Body(e)
    _cache_clear(e, x, Code(e, body, platform.libc))
    kit_native.impl_fns(e, x, body, now, _kit_bodies(e, body, platform))
    x.append(e.ret(e.rec(*kit_native.fn_exports(e, now))))
    return x
