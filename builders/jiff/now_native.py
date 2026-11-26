"""jiff-now-<platform>.atz (now_linux.py, now_wasi.py): the now area's functions (now.py) on the llvm kit, over
jiff_llvm.atz built for the platform's triple (kit_native.py: its `setup` types, the functions the area calls,
`functions`, and its text constants, `texts`), the platform's facilities its kit functions (`Platform`). Every
platform's libc is reached through libc_hosted.atz (`size_t` and `ssize_t` its `usize` and `isize`).

- every platform: `TZ` is `getenv`'s value, copied into an owned buffer; a file is `open(O_RDONLY | O_CLOEXEC)` then
  `read` to the end in chunks (retrying `EINTR`, as Rust's `read_to_end`), each chunk's bytes appended to the owned
  buffer; a path holding a NUL is no C string (Rust's `run_path_with_cstr` fails), so neither is read. The flags and
  the errno are the platform's libc's (`Libc`).
- the cache cell (jiff's `CACHE`, one per process) is a static block holding an option of the entry (zeroed: none):
  values.atz's element operations take the option out of its place (`element_take`) and put one into it (`element_put`),
  as box_llvm.atz does with its block's element; the first entry put in registers `jiff_cache_clear` with libc's
  `atexit`, which takes the entry out (dropping it) at the program's normal exit. The programs are single-threaded
  (jiff's lock guards threads).
- the clocks, the platform's zone and links are the platform's (`Platform.bodies`)."""

from collections import namedtuple

from ..source_builder import entry
from ..collections import vec
from ..core import values
from ..llvm.app import typed_function_dependency
from ..target_builder import convert, pointer_at
from . import core, kit_native, spec

# A platform libc's constants: `open`'s flags and `EINTR`.
Libc = namedtuple("Libc", ["o_rdonly", "o_cloexec", "eintr"])
# A platform: its libc's constants (`Libc`); `imports(builder, statements)`: the module-level bindings its bodies use;
# `bodies(code)`: {kit function name: thunk of its body statements} of `PLATFORM_FUNCTIONS`, over the code
# shorthand `code` (`Code`).
Platform = namedtuple("Platform", ["libc", "imports", "bodies"])
# the kit functions a platform gives
PLATFORM_FUNCTIONS = ["system_clock", "system_monotonic", "system_zone_default", "system_read_link"]
# the bytes a read asks for at a time
READ_CHUNK = 8192

# the setup block's bindings (types), the module level's too
SETUP = [
    "type_i64_pointer",
    "type_u64_pointer",
    "type_void_pointer",
    "type_i32_pointer",
    "type_i8_pointer",
    "type_cache",
    "type_cache_pointer",
]


def setup_types(builder, out):
    """The types of the bodies, made in the module's setup block (after `option_system_cache`)."""
    library = builder.use("library")

    def pointer(to):
        return builder.call(builder.field(library, "pointer"), to)

    out.append(builder.let("type_void_pointer", pointer(builder.field(library, "void"))))
    out.append(builder.let("type_i32_pointer", pointer(builder.field(library, "i32"))))
    # the cache cell: the option of the entry
    out.append(builder.let("type_cache", builder.field(builder.use("option_system_cache"), "type")))
    out.append(builder.let("type_cache_pointer", pointer(builder.use("type_cache"))))
    out.append(builder.let("type_i64_pointer", pointer(builder.field(library, "i64"))))
    out.append(builder.let("type_u64_pointer", pointer(builder.field(library, "u64"))))
    out.append(builder.let("type_i8_pointer", pointer(builder.field(library, "i8"))))


def top(builder, statements):
    """The module-level dependencies of the bodies: libc, the text constants and the static blocks."""
    library = builder.use("library")

    def dependency(name, factory, field):
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(library, factory), builder.record(entry("name", builder.string(name)), field)
                ),
            )
        )

    statements.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    statements.append(builder.let("vector_system", builder.import_local("vector_system", vec.FILE_SYS)))
    statements.append(builder.let("vector_data_key", builder.field(builder.use("vector_system"), "data_key")))
    dependency("jiff_c_string_tz", "c_string_dependency", entry("text", builder.string("TZ")))
    dependency("jiff_cache_registered", "allocation_dependency", entry("type", builder.field(library, "i8")))
    dependency("jiff_cache", "allocation_dependency", entry("type", builder.use("type_cache")))
    statements.append(builder.let("type_void", builder.field(library, "void")))


class Code:
    """Staged code in a kit function body (module bindings one stage up); every body is one block labeled `function`."""

    def __init__(self, builder, body, libc):
        self.builder = builder
        self.body = body
        self.libc_constants = libc

    def lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def lower_field(self, base, name):
        return self.builder.lower(self.builder.field(self.builder.use(base), name))

    def type_(self, primitive):
        """The target type `primitive` (a library field: `i32`, `u64`, ...)."""
        return self.lower_field("library", primitive)

    def number(self, value, primitive):
        return self.builder.module_builder.as_(self.builder.number(value), self.type_(primitive))

    def wrap(self, value, primitive):
        return self.builder.call_method(value, "wrap", self.type_(primitive))

    def conversion(self, name, value, to):
        return convert(self.builder, self.lower_field("library", name), value, to)

    def cast(self, value, type_binding):
        """The pointer `value` as the pointer type binding `type_binding`."""
        return self.conversion("pointer_cast", value, self.lower_use(type_binding))

    def is_null(self, pointer):
        return self.builder.equal(
            self.conversion("pointer_to_integer", pointer, self.type_("isize")), self.number(0, "isize")
        )

    def function_pointer(self, function):
        """The module-level function `function` as a `ptr(void)` (a C callback)."""
        return self.conversion("function_to_pointer", self.lower_use(function), self.lower_use("type_void_pointer"))

    def call(self, callable, *arguments):
        """A call of the module-level callable `callable`."""
        builder = self.builder
        return builder.call(
            self.lower_use(callable), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def libc(self, function, *arguments):
        builder = self.builder
        return builder.call(
            self.lower_field("libc", function),
            builder.tuple() if not arguments else arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def leave(self, value):
        return self.builder.module_builder.return_to("function", value)

    def loop(self, label, *statements):
        builder = self.builder
        return builder.module_builder.labeled(
            label,
            builder.module_builder.loop(
                builder.module_builder.labeled(label + "_continue", builder.sequence(*statements))
            ),
        )

    def break_(self, label):
        return self.builder.module_builder.return_label(label)

    def continue_(self, label):
        return self.builder.module_builder.return_label(label + "_continue")

    def if_(self, condition, *then):
        return self.builder.if_only(condition, self.builder.sequence(*then))

    def less(self, left, right):
        return self.builder.module_builder.operator_lt(left, right)

    def greater_or_equal(self, left, right):
        return self.builder.module_builder.operator_ge(left, right)

    def add(self, left, right):
        return self.builder.module_builder.operator_add(left, right)

    def subtract(self, left, right):
        return self.builder.module_builder.operator_sub(left, right)

    def equal(self, left, right):
        return self.builder.equal(left, right)

    def not_equal(self, left, right):
        return self.builder.not_(self.builder.equal(left, right))

    def bool(self, value):
        return self.builder.module_builder.as_(self.builder.boolean(value), self.type_("i1"))

    def byte(self, view, index):
        """The byte `index` (a usize) of the `str` `view` (an expression thunk), as an i32."""
        return self.builder.module_builder.as_(self.builder.call_method(view(), "at", index), self.type_("i32"))

    def length(self, view):
        return self.builder.field(view(), "len")

    def count(self, read_count):
        """The byte count `read_count` a successful `read`/`readlink` returned (an `isize`, ssize_t: non-negative
        once the -1 failure is excluded) as a `usize`: the one conversion from C's signed count, lossless there."""
        return self.wrap(read_count, "usize")

    def string_of(self, pointer, length):
        """The `str` over `length` (a usize) bytes at the `ptr(u8)` `pointer`."""
        return self.builder.module_builder.as_(self.builder.tuple(pointer, length), self.lower_use("string_of"))

    def text_dependency(self, name):
        """The `str` of the text dependency `name`."""
        return self.builder.module_builder.as_(
            self.builder.call(self.lower_use(name), self.builder.tuple()), self.lower_use("string_of")
        )

    def c_string(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        return self.builder.module_builder.field(
            self.builder.call(self.lower_use(name), self.builder.tuple()), self.builder.number(0)
        )

    def fresh_bytes(self, name, length):
        """Statements binding `name` to a new owned byte vec of `length` (a usize) zero bytes (freed when the binding
        drops)."""
        builder = self.builder
        return [
            builder.let(name, builder.call(self.lower_use("byte_vector_new"), builder.tuple())),
            builder.call_method(builder.use(name), "zeroed", length),
        ]

    def head(self, name, length):
        """Statements binding `out` to a new owned byte vec of the first `length` (a usize) bytes of the byte vec
        binding `name` (its sub-slice appended)."""
        builder = self.builder
        sub_slice = builder.call_method(
            builder.call_method(builder.use(name), "slice", builder.tuple()),
            "sub",
            builder.tuple(self.number(0, "usize"), length),
        )
        return [
            builder.let("out", builder.call(self.lower_use("byte_vector_new"), builder.tuple())),
            builder.call_method(builder.use("out"), "extend", sub_slice),
        ]

    def data(self, name):
        """The raw storage of the byte vec binding `name` (vec's sys `data_key`): the buffer a platform call fills."""
        return self.builder.module_builder.field(self.builder.use(name), self.lower_use("vector_data_key"))

    def union(self, name, variant, payload=None):
        """The kit union `name`'s (`enum_<enum>`) value `variant`."""
        builder = self.builder
        union = self.body.union(name)
        return builder.module_builder.as_(
            builder.call(builder.field(union, variant), builder.tuple() if payload is None else payload),
            builder.field(union, "type"),
        )

    def some(self, type_, value):
        return self.builder.call(self.builder.field(self.body.option(type_), "some"), value)

    def none(self, type_):
        return self.builder.call(self.builder.field(self.body.option(type_), "none"), self.builder.tuple())

    def block(self, *statements):
        """The body: one block labeled `function`, left by `leave`."""
        builder = self.builder
        return [builder.return_(builder.module_builder.labeled("function", builder.sequence(*statements)))]


def _cache_cell(code):
    """The cache cell's place: the option of the entry."""
    builder = code.builder
    return pointer_at(
        builder, code.cast(code.call("jiff_cache", builder.tuple()), "type_cache_pointer"), builder.number(0)
    )


def _registered(code):
    """The place of the flag set once `jiff_cache_clear` is registered."""
    builder = code.builder
    return pointer_at(
        builder, code.cast(code.call("jiff_cache_registered", builder.tuple()), "type_i8_pointer"), builder.number(0)
    )


def _cache_bodies(code):
    builder = code.builder

    def swap(value):
        """Statements leaving with the cell's option, `value` (an option) put in its place."""
        return [
            builder.let("old", builder.call(code.lower_field("values", "element_take"), _cache_cell(code))),
            builder.call(code.lower_field("values", "element_put"), builder.tuple(_cache_cell(code), value)),
            code.leave(builder.call_method(builder.use("old"), "move", builder.tuple())),
        ]

    def take():
        return code.block(*swap(code.none("system_cache")))

    def replace():
        return code.block(
            code.if_(
                code.equal(_registered(code), code.number(0, "i8")),
                builder.module_builder.set(_registered(code), code.number(1, "i8")),
                code.libc("atexit", code.function_pointer("jiff_cache_clear")),
            ),
            *swap(code.some("system_cache", builder.use("entry"))),
        )

    return {"system_cache_take": take, "system_cache_replace": replace}


def _cache_clear(builder, statements, code):
    """`jiff_cache_clear()`, the cell's exit handler: the cell's option taken out (dropped with its binding), none put
    in its place."""
    body = builder.sequence(
        builder.let("old", builder.call(code.lower_field("values", "element_take"), _cache_cell(code))),
        builder.call(
            code.lower_field("values", "element_put"), builder.tuple(_cache_cell(code), code.none("system_cache"))
        ),
    )
    statements.append(
        typed_function_dependency(builder, builder.use("library"), "jiff_cache_clear", [], [], "type_void", body)
    )


def c_string_path(code, name):
    """Statements binding `name` to an owned NUL-terminated copy of the parameter `path`, leaving with none when
    the path holds a NUL."""
    builder = code.builder

    def path():
        return builder.use("path")

    return [
        builder.let(name, builder.call(code.lower_use("byte_vector_new"), builder.tuple())),
        builder.let("index", code.number(0, "usize")),
        code.loop(
            "copy_path",
            code.if_(code.greater_or_equal(builder.use("index"), code.length(path)), code.break_("copy_path")),
            code.if_(
                code.equal(code.byte(path, builder.use("index")), code.number(0, "i32")),
                code.leave(code.none("bytes_buffer")),
            ),
            builder.call_method(builder.use(name), "push", builder.call_method(path(), "at", builder.use("index"))),
            builder.module_builder.set(builder.use("index"), code.add(builder.use("index"), code.number(1, "usize"))),
        ),
        builder.call_method(builder.use(name), "push", code.number(0, "u8")),
    ]


def _libc_bodies(code):
    """`TZ` and a file's bytes, through the platform's libc."""
    builder = code.builder

    def environment_time_zone():
        return code.block(
            builder.let("value", code.libc("getenv", code.c_string("jiff_c_string_tz"))),
            code.if_(code.is_null(builder.use("value")), code.leave(code.union("enum_system_env_reading", "unset"))),
            builder.let("length", code.libc("strlen", builder.use("value"))),
            builder.let("tz", builder.call(code.lower_use("byte_vector_new"), builder.tuple())),
            builder.call_method(
                builder.use("tz"), "extend", code.string_of(builder.use("value"), builder.use("length"))
            ),
            code.leave(code.union("enum_system_env_reading", "value", builder.use("tz"))),
        )

    def read_file():
        errno = pointer_at(builder, code.cast(code.libc("__errno_location"), "type_i32_pointer"), builder.number(0))
        return code.block(
            *c_string_path(code, "c_path"),
            builder.let(
                "file_descriptor",
                code.libc(
                    "open",
                    code.data("c_path"),
                    code.number(code.libc_constants.o_rdonly | code.libc_constants.o_cloexec, "i32"),
                ),
            ),
            code.if_(
                code.less(builder.use("file_descriptor"), code.number(0, "i32")), code.leave(code.none("bytes_buffer"))
            ),
            builder.let("buffer", builder.call(code.lower_use("byte_vector_new"), builder.tuple())),
            *code.fresh_bytes("chunk", code.number(READ_CHUNK, "usize")),
            code.loop(
                "read",
                builder.let(
                    "read_count",
                    code.libc(
                        "read",
                        builder.use("file_descriptor"),
                        code.cast(code.data("chunk"), "type_void_pointer"),
                        code.number(READ_CHUNK, "usize"),
                    ),
                ),
                code.if_(
                    code.less(builder.use("read_count"), code.number(0, "isize")),
                    code.if_(code.equal(errno, code.number(code.libc_constants.eintr, "i32")), code.continue_("read")),
                    code.libc("close", builder.use("file_descriptor")),
                    code.leave(code.none("bytes_buffer")),
                ),
                code.if_(code.equal(builder.use("read_count"), code.number(0, "isize")), code.break_("read")),
                builder.call_method(
                    builder.use("buffer"),
                    "extend",
                    builder.call_method(
                        builder.call_method(builder.use("chunk"), "slice", builder.tuple()),
                        "sub",
                        builder.tuple(code.number(0, "usize"), code.count(builder.use("read_count"))),
                    ),
                ),
            ),
            code.libc("close", builder.use("file_descriptor")),
            code.leave(code.some("bytes_buffer", builder.use("buffer"))),
        )

    return {"system_env_tz": environment_time_zone, "system_read_file": read_file}


def _kit_bodies(builder, body, platform):
    """{kit function name: its staged body}: the platform's (`Platform.bodies`) and the shared ones."""
    code = Code(builder, body, platform.libc)
    thunks = _cache_bodies(code)
    thunks.update(_libc_bodies(code))
    own = platform.bodies(code)
    assert sorted(own) == sorted(PLATFORM_FUNCTIONS), sorted(own)
    thunks.update(own)
    assert sorted(thunks) == sorted(
        function.name for function in kit_native.now_functions() if spec.is_kit_function(function)
    ), sorted(thunks)
    return {name: builder.stage(builder.sequence(*body_thunk())) for name, body_thunk in thunks.items()}


def module(builder, platform):
    now = kit_native.now_functions()
    now_names = {function.name for function in now}
    jiff_llvm = builder.use("jiff_llvm")
    statements = [
        builder.let(
            "jiff_" + kit_native.NOW, builder.import_local("jiff_" + kit_native.NOW, core.file_of(kit_native.NOW))
        ),
        builder.let("library", builder.import_local("library", kit_native.LIB)),
        builder.let("jiff_llvm", builder.import_local("jiff_llvm", kit_native.FILE)),
        builder.let("values", builder.import_local("values", values.FILE)),
    ]
    # jiff_llvm.atz's types (but the other functions' types), the functions the area calls, its text constants
    function_types = {
        "function_type_" + function.name
        for function in spec.functions_for(kit_native.KIT)
        if function.name not in now_names
    }
    function_types |= {
        "function_type_public_" + function.name
        for function in spec.functions_for(kit_native.KIT)
        if function.name not in now_names
    }
    for name in kit_native.setup_names():
        if name not in function_types:
            statements.append(builder.let(name, builder.field(jiff_llvm, "setup", name)))
    for name in kit_native.now_calls():
        statements.append(builder.let("function_" + name, builder.field(jiff_llvm, "functions", name)))
    for name in kit_native.now_texts():
        statements.append(builder.let(name, builder.field(jiff_llvm, "texts", name)))
    # the bodies' own types, made in a setup block of their own
    setup = [
        builder.let("library", builder.import_local("library", kit_native.LIB)),
        builder.let("jiff_llvm", builder.import_local("jiff_llvm", kit_native.FILE)),
    ]
    setup.append(builder.let("option_system_cache", builder.field(jiff_llvm, "setup", "option_system_cache")))
    setup_types(builder, setup)
    setup.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in SETUP])))
    statements.append(builder.let("body_types", builder.lower(builder.module_builder.sequence(setup))))
    for name in SETUP:
        statements.append(builder.let(name, builder.field(builder.use("body_types"), name)))
    top(builder, statements)
    platform.imports(builder, statements)
    for function in now:
        kit_native.declare(builder, statements, function)
    body = kit_native.Body(builder)
    _cache_clear(builder, statements, Code(builder, body, platform.libc))
    kit_native.implementation_functions(builder, statements, body, now, _kit_bodies(builder, body, platform))
    statements.append(builder.return_(builder.record(*kit_native.function_exports(builder, now))))
    return statements
