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

from ..eco_mb import entry
from ..collections import vec
from ..core import values
from ..llvm.app import typed_func_dep
from ..target_mb import convert, pointer_at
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


def setup_types(builder, out):
    """The types of the bodies, made in the module's setup block (after `o_system_cache`)."""
    lib = builder.use("lib")

    def ptr(to):
        return builder.call(builder.field(lib, "ptr"), to)

    out.append(builder.let("t_pv", ptr(builder.field(lib, "void"))))
    out.append(builder.let("t_i32_p", ptr(builder.field(lib, "i32"))))
    # the cache cell: the option of the entry
    out.append(builder.let("t_cache", builder.field(builder.use("o_system_cache"), "type")))
    out.append(builder.let("t_cache_p", ptr(builder.use("t_cache"))))
    out.append(builder.let("t_i64_p", ptr(builder.field(lib, "i64"))))
    out.append(builder.let("t_u64_p", ptr(builder.field(lib, "u64"))))
    out.append(builder.let("t_i8_p", ptr(builder.field(lib, "i8"))))


def top(builder, x):
    """The module-level dependencies of the bodies: libc, the text constants and the static blocks."""
    lib = builder.use("lib")

    def dep(name, factory, field):
        x.append(
            builder.let(
                name,
                builder.call(builder.field(lib, factory), builder.record(entry("name", builder.string(name)), field)),
            )
        )

    x.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    x.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    x.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    dep("jiff_c_tz", "cstr_dep", entry("text", builder.string("TZ")))
    dep("jiff_cache_registered", "alloc_dep", entry("ty", builder.field(lib, "i8")))
    dep("jiff_cache", "alloc_dep", entry("ty", builder.use("t_cache")))
    x.append(builder.let("t_void", builder.field(lib, "void")))


class Code:
    """Staged code in a kit function body (module bindings one stage up); every body is one block labeled `fn`."""

    def __init__(self, builder, body, libc):
        self.builder = builder
        self.body = body
        self.libc_consts = libc

    def lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def lof(self, base, name):
        return self.builder.lower(self.builder.field(self.builder.use(base), name))

    def t(self, prim):
        """The target type `prim` (a lib field: `i32`, `u64`, ...)."""
        return self.lof("lib", prim)

    def n(self, value, prim):
        return self.builder.module_builder.as_(self.builder.number(value), self.t(prim))

    def wrap(self, x, prim):
        return self.builder.call_method(x, "wrap", self.t(prim))

    def conv(self, name, value, to):
        return convert(self.builder, self.lof("lib", name), value, to)

    def cast(self, value, ty):
        """The pointer `value` as the pointer type binding `ty`."""
        return self.conv("ptr_cast", value, self.lo(ty))

    def is_null(self, ptr):
        return self.builder.equal(self.conv("ptr_to_int", ptr, self.t("isize")), self.n(0, "isize"))

    def fn_ptr(self, f):
        """The module-level function `f` as a `ptr(void)` (a C callback)."""
        return self.conv("fn_to_ptr", self.lo(f), self.lo("t_pv"))

    def call(self, f, *args):
        """A call of the module-level callable `f`."""
        builder = self.builder
        return builder.call(self.lo(f), args[0] if len(args) == 1 else builder.tuple(*args))

    def libc(self, f, *args):
        builder = self.builder
        return builder.call(
            self.lof("c", f), builder.tuple() if not args else args[0] if len(args) == 1 else builder.tuple(*args)
        )

    def leave(self, value):
        return self.builder.module_builder.return_to("fn", value)

    def loop(self, label, *stmts):
        builder = self.builder
        return builder.module_builder.labeled(
            label, builder.module_builder.loop(builder.module_builder.labeled(label + "_c", builder.sequence(*stmts)))
        )

    def brk(self, label):
        return self.builder.module_builder.return_label(label)

    def cont(self, label):
        return self.builder.module_builder.return_label(label + "_c")

    def if_(self, cond, *then):
        return self.builder.if_only(cond, self.builder.sequence(*then))

    def lt(self, a, b):
        return self.builder.module_builder.operator_lt(a, b)

    def ge(self, a, b):
        return self.builder.module_builder.operator_ge(a, b)

    def add(self, a, b):
        return self.builder.module_builder.operator_add(a, b)

    def sub(self, a, b):
        return self.builder.module_builder.operator_sub(a, b)

    def eq(self, a, b):
        return self.builder.equal(a, b)

    def ne(self, a, b):
        return self.builder.not_(self.builder.equal(a, b))

    def bool(self, value):
        return self.builder.module_builder.as_(self.builder.boolean(value), self.t("i1"))

    def byte(self, view, i):
        """The byte `i` (a usize) of the `str` `view` (an expression thunk), as an i32."""
        return self.builder.module_builder.as_(self.builder.call_method(view(), "at", i), self.t("i32"))

    def length(self, view):
        return self.builder.field(view(), "len")

    def count(self, n):
        """The byte count `n` a successful `read`/`readlink` returned (an `isize`, ssize_t: non-negative once the -1
        failure is excluded) as a `usize`: the one conversion from C's signed count, lossless there."""
        return self.wrap(n, "usize")

    def str_of(self, ptr, n):
        """The `str` over `n` (a usize) bytes at the `ptr(u8)` `ptr`."""
        return self.builder.module_builder.as_(self.builder.tuple(ptr, n), self.lo("str_of"))

    def text_dep(self, name):
        """The `str` of the text dependency `name`."""
        return self.builder.module_builder.as_(
            self.builder.call(self.lo(name), self.builder.tuple()), self.lo("str_of")
        )

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        return self.builder.module_builder.field(
            self.builder.call(self.lo(name), self.builder.tuple()), self.builder.number(0)
        )

    def fresh_bytes(self, name, n):
        """Statements binding `name` to a new owned byte vec of `n` (a usize) zero bytes (freed when the binding
        drops)."""
        builder = self.builder
        return [
            builder.let(name, builder.call(self.lo("bytes_new"), builder.tuple())),
            builder.call_method(builder.use(name), "zeroed", n),
        ]

    def head(self, name, n):
        """Statements binding `out` to a new owned byte vec of the first `n` (a usize) bytes of the byte vec binding
        `name` (its sub-slice appended)."""
        builder = self.builder
        sub = builder.call_method(
            builder.call_method(builder.use(name), "slice", builder.tuple()),
            "sub",
            builder.tuple(self.n(0, "usize"), n),
        )
        return [
            builder.let("out", builder.call(self.lo("bytes_new"), builder.tuple())),
            builder.call_method(builder.use("out"), "extend", sub),
        ]

    def data(self, name):
        """The raw storage of the byte vec binding `name` (vec's sys `data_key`): the buffer a platform call fills."""
        return self.builder.module_builder.field(self.builder.use(name), self.lo("vec_data_key"))

    def union(self, name, variant, payload=None):
        """The kit union `name`'s (`n_<enum>`) value `variant`."""
        builder = self.builder
        u = self.body.union(name)
        return builder.module_builder.as_(
            builder.call(builder.field(u, variant), builder.tuple() if payload is None else payload),
            builder.field(u, "type"),
        )

    def some(self, ty, value):
        return self.builder.call(self.builder.field(self.body.option(ty), "some"), value)

    def none(self, ty):
        return self.builder.call(self.builder.field(self.body.option(ty), "none"), self.builder.tuple())

    def block(self, *stmts):
        """The body: one block labeled `fn`, left by `leave`."""
        builder = self.builder
        return [builder.return_(builder.module_builder.labeled("fn", builder.sequence(*stmts)))]


def _cache_cell(k):
    """The cache cell's place: the option of the entry."""
    builder = k.builder
    return pointer_at(builder, k.cast(k.call("jiff_cache", builder.tuple()), "t_cache_p"), builder.number(0))


def _registered(k):
    """The place of the flag set once `jiff_cache_clear` is registered."""
    builder = k.builder
    return pointer_at(builder, k.cast(k.call("jiff_cache_registered", builder.tuple()), "t_i8_p"), builder.number(0))


def _cache_bodies(k):
    builder = k.builder

    def swap(value):
        """Statements leaving with the cell's option, `value` (an option) put in its place."""
        return [
            builder.let("old", builder.call(k.lof("values", "elem_take"), _cache_cell(k))),
            builder.call(k.lof("values", "elem_put"), builder.tuple(_cache_cell(k), value)),
            k.leave(builder.call_method(builder.use("old"), "move", builder.tuple())),
        ]

    def take():
        return k.block(*swap(k.none("system_cache")))

    def replace():
        return k.block(
            k.if_(
                k.eq(_registered(k), k.n(0, "i8")),
                builder.module_builder.set(_registered(k), k.n(1, "i8")),
                k.libc("atexit", k.fn_ptr("jiff_cache_clear")),
            ),
            *swap(k.some("system_cache", builder.use("entry"))),
        )

    return {"system_cache_take": take, "system_cache_replace": replace}


def _cache_clear(builder, x, k):
    """`jiff_cache_clear()`, the cell's exit handler: the cell's option taken out (dropped with its binding), none put
    in its place."""
    body = builder.sequence(
        builder.let("old", builder.call(k.lof("values", "elem_take"), _cache_cell(k))),
        builder.call(k.lof("values", "elem_put"), builder.tuple(_cache_cell(k), k.none("system_cache"))),
    )
    x.append(typed_func_dep(builder, builder.use("lib"), "jiff_cache_clear", [], [], "t_void", body))


def c_path(k, name):
    """Statements binding `name` to an owned NUL-terminated copy of the parameter `path`, leaving with none when
    the path holds a NUL."""
    builder = k.builder
    path = lambda: builder.use("path")  # noqa: E731
    return [
        builder.let(name, builder.call(k.lo("bytes_new"), builder.tuple())),
        builder.let("ci", k.n(0, "usize")),
        k.loop(
            "cpath",
            k.if_(k.ge(builder.use("ci"), k.length(path)), k.brk("cpath")),
            k.if_(k.eq(k.byte(path, builder.use("ci")), k.n(0, "i32")), k.leave(k.none("bytes_buf"))),
            builder.call_method(builder.use(name), "push", builder.call_method(path(), "at", builder.use("ci"))),
            builder.module_builder.set(builder.use("ci"), k.add(builder.use("ci"), k.n(1, "usize"))),
        ),
        builder.call_method(builder.use(name), "push", k.n(0, "u8")),
    ]


def _libc_bodies(k):
    """`TZ` and a file's bytes, through the platform's libc."""
    builder = k.builder

    def env_tz():
        return k.block(
            builder.let("p", k.libc("getenv", k.cstr("jiff_c_tz"))),
            k.if_(k.is_null(builder.use("p")), k.leave(k.union("n_system_env_reading", "unset"))),
            builder.let("n", k.libc("strlen", builder.use("p"))),
            builder.let("tz", builder.call(k.lo("bytes_new"), builder.tuple())),
            builder.call_method(builder.use("tz"), "extend", k.str_of(builder.use("p"), builder.use("n"))),
            k.leave(k.union("n_system_env_reading", "value", builder.use("tz"))),
        )

    def read_file():
        errno = pointer_at(builder, k.cast(k.libc("__errno_location"), "t_i32_p"), builder.number(0))
        return k.block(
            *c_path(k, "cp"),
            builder.let(
                "fd", k.libc("open", k.data("cp"), k.n(k.libc_consts.o_rdonly | k.libc_consts.o_cloexec, "i32"))
            ),
            k.if_(k.lt(builder.use("fd"), k.n(0, "i32")), k.leave(k.none("bytes_buf"))),
            builder.let("buf", builder.call(k.lo("bytes_new"), builder.tuple())),
            *k.fresh_bytes("chunk", k.n(READ_CHUNK, "usize")),
            k.loop(
                "read",
                builder.let(
                    "got", k.libc("read", builder.use("fd"), k.cast(k.data("chunk"), "t_pv"), k.n(READ_CHUNK, "usize"))
                ),
                k.if_(
                    k.lt(builder.use("got"), k.n(0, "isize")),
                    k.if_(k.eq(errno, k.n(k.libc_consts.eintr, "i32")), k.cont("read")),
                    k.libc("close", builder.use("fd")),
                    k.leave(k.none("bytes_buf")),
                ),
                k.if_(k.eq(builder.use("got"), k.n(0, "isize")), k.brk("read")),
                builder.call_method(
                    builder.use("buf"),
                    "extend",
                    builder.call_method(
                        builder.call_method(builder.use("chunk"), "slice", builder.tuple()),
                        "sub",
                        builder.tuple(k.n(0, "usize"), k.count(builder.use("got"))),
                    ),
                ),
            ),
            k.libc("close", builder.use("fd")),
            k.leave(k.some("bytes_buf", builder.use("buf"))),
        )

    return {"system_env_tz": env_tz, "system_read_file": read_file}


def _kit_bodies(builder, body, platform):
    """{kit function name: its staged body}: the platform's (`Platform.bodies`) and the shared ones."""
    k = Code(builder, body, platform.libc)
    thunks = _cache_bodies(k)
    thunks.update(_libc_bodies(k))
    own = platform.bodies(k)
    assert sorted(own) == sorted(PLATFORM_FNS), sorted(own)
    thunks.update(own)
    assert sorted(thunks) == sorted(f.name for f in kit_native.now_fns() if spec.is_kit_fn(f)), sorted(thunks)
    return {n: builder.stage(builder.sequence(*b())) for n, b in thunks.items()}


def module(builder, platform):
    now = kit_native.now_fns()
    now_names = {f.name for f in now}
    jl = builder.use("jl")
    x = [
        builder.let(
            "jiff_" + kit_native.NOW, builder.import_local("jiff_" + kit_native.NOW, core.file_of(kit_native.NOW))
        ),
        builder.let("lib", builder.import_local("lib", kit_native.LIB)),
        builder.let("jl", builder.import_local("jl", kit_native.FILE)),
        builder.let("values", builder.import_local("values", values.FILE)),
    ]
    # jiff-llvm.atz's types (but the other functions' types), the functions the area calls, its text constants
    fn_types = {"fn_t_" + f.name for f in spec.fns_for(kit_native.KIT) if f.name not in now_names}
    fn_types |= {"fn_tp_" + f.name for f in spec.fns_for(kit_native.KIT) if f.name not in now_names}
    for n in kit_native.setup_names():
        if n not in fn_types:
            x.append(builder.let(n, builder.field(jl, "setup", n)))
    for n in kit_native.now_calls():
        x.append(builder.let("fn_" + n, builder.field(jl, "fns", n)))
    for n in kit_native.now_texts():
        x.append(builder.let(n, builder.field(jl, "texts", n)))
    # the bodies' own types, made in a setup block of their own
    setup = [
        builder.let("lib", builder.import_local("lib", kit_native.LIB)),
        builder.let("jl", builder.import_local("jl", kit_native.FILE)),
    ]
    setup.append(builder.let("o_system_cache", builder.field(jl, "setup", "o_system_cache")))
    setup_types(builder, setup)
    setup.append(builder.return_(builder.record(*[entry(n, builder.use(n)) for n in SETUP])))
    x.append(builder.let("kn", builder.lower(builder.module_builder.sequence(setup))))
    for n in SETUP:
        x.append(builder.let(n, builder.field(builder.use("kn"), n)))
    top(builder, x)
    platform.imports(builder, x)
    for f in now:
        kit_native.declare(builder, x, f)
    body = kit_native.Body(builder)
    _cache_clear(builder, x, Code(builder, body, platform.libc))
    kit_native.impl_fns(builder, x, body, now, _kit_bodies(builder, body, platform))
    x.append(builder.return_(builder.record(*kit_native.fn_exports(builder, now))))
    return x
