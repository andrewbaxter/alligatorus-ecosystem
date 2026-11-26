"""jiff-<kit>-test-<area>-<part>.atz: a part of an area's cases (table.py, cases.py) on one kit, checked against the
oracle (checks.py).

- dynamic: the checks run as the module compiles; a failed case panics with its index (`at build` fails).
- llvm: an app whose `main` returns the failed case's index (0 when every case passes), built for Linux and for
  WASI (registry.py: a file per triple, each importing the kit's build for it; the WASI one a command run by
  wasmtime).
- js: a node app (kit_js)."""

import functools
import json

from .. import target_builder
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import spec, checks, kit, kit_dynamic, kit_js, kit_native, oracle, table
from .cases import CASES

# The size (bytes of a statement's expression JSON) of the cases a staged test function holds (llvm, js): a
# function's staged body is one item of the root's JVM method, which the compiler can't split across its method
# chunks (32000 bytes of bytecode), so the cases are spread over functions (`jiff_cases_<i>`) the entry calls in
# order, by size (case sizes differ by orders of magnitude: a span case against an int case).
CHUNK_SIZE = 150000


@functools.cache
def _area_cases():
    """{area: [(case, expected)]}: every case with its expected result (the oracle's, read once), by its
    function's area, in case order."""
    expected = oracle.load()
    assert len(expected) == len(CASES), (len(expected), len(CASES))
    out = {}
    for case, want in zip(CASES, expected):
        out.setdefault(spec.area_of(spec.function_named(case.function)), []).append((case, want))
    return out


def part_cases(area, part):
    """(case, expected) of the part `part` of the area `area`'s cases (table.PARTS: the area's cases in order, split
    into that many runs of nearly equal length)."""
    pairs = _area_cases()[area]
    parts = table.PARTS[area]
    size = -(-len(pairs) // parts)
    return pairs[part * size : (part + 1) * size]


def _makers(root):
    """The makers `make(e, body, index)` of the root `root`'s checks ((area, part)): its cases, then (on
    checks.UTF8_ROOT) the kits' `text_to_string` checks."""
    out = [
        lambda builder, body, i, case=case, want=want: checks.case_statement(builder, body, i, case, want)
        for case, want in part_cases(*root)
    ]
    if root == checks.UTF8_ROOT:
        out += [
            lambda builder, body, i, fixture=fixture: checks.utf8_statement(builder, body, i, fixture)
            for fixture in checks.UTF8_FIXTURES
        ]
    return out


def _statements(builder, root, body):
    """The checks of the root `root` ((area, part)), numbered from 1."""
    return [make(builder, body, i) for i, make in enumerate(_makers(root), 1)]


def _chunks(statements):
    """The case statements in consecutive runs of at most `CHUNK_SIZE` (a statement larger alone is a run alone)."""
    out, size = [], 0
    for statement in statements:
        length = len(json.dumps(statement))
        if not out or size + length > CHUNK_SIZE:
            out.append([])
            size = 0
        out[-1].append(statement)
        size += length
    return out


def _chunk_functions(builder, statements, library_function, type_, bodies):
    """Appends to `x` a function per staged body of `bodies`, of the type `ty()`, through the target library's
    `func(name)` (`function_declare`/`function_implementation`); their binding names, in order."""
    names = []
    for i, code in enumerate(bodies):
        name = "cases_" + str(i)
        declared = builder.record(
            entry("name", builder.string("jiff_" + name)), entry("parameters", builder.tuple()), entry("type", type_())
        )
        statements.append(builder.let(name, builder.call(library_function("function_declare"), declared)))
        statements.append(
            builder.let(
                name,
                builder.call(
                    library_function("function_implementation"),
                    builder.record(entry("dependency", builder.use(name)), entry("body", builder.stage(code))),
                ),
            )
        )
        names.append(name)
    return names


class DynamicBody:
    """The module's top level, where the checks run. A fixture (spec.FIXTURES) is a `list(byte)` bound once at the
    top (`fixtures`: the names used, in order)."""

    def __init__(self, builder):
        self.builder = builder
        self.fixtures = []

    def fixture(self, name):
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.builder.use("fixture_" + name)

    def primitive(self, primitive):
        if primitive == "bool":
            return self.builder.module_builder.types_bool()
        if primitive in ("text", "bytes", "text_buffer", "bytes_buffer"):
            # a list's or option's element (zic_compiler.py, an owned buffer's: spec.BUFFER_TYPES): the kit's
            # `list(byte)`
            return kit_dynamic.text_type(self.builder)
        return self.builder.module_builder.builtin("types", kit_dynamic.PRIMITIVES[primitive])

    def struct(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def union(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def enum_type(self, name):
        return self.builder.field(self.builder.use("jiff"), name, "type")

    def option(self, type_):
        return self.builder.call(self.builder.module_builder.types_option(), kit.type_of(self, type_))

    def list_type(self, type_):
        return self.builder.list_type(kit.type_of(self, type_))

    def function(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def fail(self, index):
        return self.builder.module_builder.panic(self.builder.string("jiff: case " + str(index) + " failed"))

    def string(self, value):
        return self.builder.string(value)

    def text(self, value):
        return self.builder.call(self.function("text_from_string"), self.string(value))

    def text_out(self, value):
        return self.builder.call(self.function("text_to_string"), value)

    def borrow(self, type_, value):
        """The owned `x` itself (checks.py): memory is managed."""
        return value

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.function("tzdb_bundled"), self.builder.tuple())


def _dynamic_fixture(builder, name):
    """The statements binding the fixture `name` as `fixture_<name>`, a `list(byte)` decoded from its lowercase hex
    digits (a fixture's bytes need not be UTF-8, so no string holds them)."""
    module_builder = builder.module_builder
    fixture, high = "fixture_" + name, "fixture_" + name + "_high"
    digit = builder.call_method(builder.use("hex_digit"), "wrap", module_builder.types_int())
    value = builder.if_else(
        module_builder.operator_lt(digit, builder.int_of(58)),
        module_builder.operator_sub(
            builder.call_method(builder.use("hex_digit"), "wrap", module_builder.types_int()), builder.int_of(48)
        ),
        module_builder.operator_sub(
            builder.call_method(builder.use("hex_digit"), "wrap", module_builder.types_int()), builder.int_of(87)
        ),
    )
    pair = module_builder.operator_add(
        module_builder.operator_mul(builder.use(high), builder.int_of(16)), builder.use("digit")
    )
    step = builder.sequence(
        builder.let("digit", value),
        builder.if_else(
            module_builder.operator_lt(builder.use(high), builder.int_of(0)),
            module_builder.set(builder.use(high), builder.use("digit")),
            builder.sequence(
                builder.push(builder.use(fixture), builder.call_method(pair, "wrap", module_builder.types_byte())),
                module_builder.set(builder.use(high), builder.int_of(-1)),
            ),
        ),
    )
    return [
        builder.let(fixture, builder.list_new(module_builder.types_byte())),
        builder.let(high, builder.int_of(-1)),
        builder.foreach(
            builder.call(module_builder.eval_str_utf8(), builder.string(spec.FIXTURES[name].hex())), "hex_digit", step
        ),
    ]


def dynamic(builder, area):
    body = DynamicBody(builder)
    statements = _statements(builder, area, body)
    fixtures = [statement for name in body.fixtures for statement in _dynamic_fixture(builder, name)]
    return [builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE)), *fixtures, *statements]


class NativeBody:
    """The entry function's view: module bindings one stage up. A text constant is a `c_string_dependency` bound at the
    module level (`texts`: {text: binding name}); a printer appends to the chunk function's buffer `out`."""

    def __init__(self, builder):
        self.builder = builder
        self.texts = {}
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES) as a `str` over its `data_dependency` (`fixture_<name>`, bound at the
        module level)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        builder = self.builder
        length = builder.module_builder.as_(
            builder.number(len(spec.FIXTURES[name])), builder.lower(builder.field(builder.use("library"), "usize"))
        )
        return builder.module_builder.as_(
            builder.tuple(builder.call(builder.lower(builder.use("fixture_" + name)), builder.tuple()), length),
            self._lower_jiff_field("string_of"),
        )

    def string(self, value):
        if value not in self.texts:
            self.texts[value] = "text_" + str(len(self.texts))
        return self.builder.module_builder.as_(
            self.builder.call(self.builder.lower(self.builder.use(self.texts[value])), self.builder.tuple()),
            self._lower_jiff_field("string_of"),
        )

    def text(self, value):
        return self.string(value)

    def text_out(self, value):
        return self.builder.call(self.function("text_to_string"), value)

    def borrow(self, type_, value):
        """A borrow of the owned `x` of the type reference `ty` (checks.py): the kit's borrow type of it."""
        builder = self.builder
        return builder.module_builder.as_(
            value, builder.lower(builder.field(builder.field(builder.use("jiff"), "setup"), kit_native.ref_name(type_)))
        )

    def sink(self):
        return self.builder.module_builder.as_(
            self.builder.use("out"), self._lower_jiff_field("type_byte_vector_mutable")
        )

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.function("tzdb_bundled"), self.builder.tuple())

    def _lower_jiff_field(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def primitive(self, primitive):
        return self.builder.lower(self.builder.field(self.builder.use("library"), kit_native.PRIMITIVES[primitive]))

    def struct(self, name):
        return self._lower_jiff_field(name)

    def union(self, name):
        return self._lower_jiff_field(name)

    def option(self, type_):
        return self._lower_jiff_field("option_" + type_)

    def function(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def fail(self, index):
        builder = self.builder
        return builder.module_builder.return_to(
            "main",
            builder.module_builder.as_(
                builder.number(index), builder.lower(builder.field(builder.use("library"), "i32"))
            ),
        )


def native(builder, area):
    lib = kit_native.LIB
    setup = [
        builder.let("library", builder.import_local("library", lib)),
        builder.let("target_module", builder.call(builder.field(builder.use("library"), "new"), builder.tuple())),
    ]
    setup.append(
        builder.let(
            "type_entry",
            builder.call(
                builder.field(builder.use("library"), "function"),
                builder.record(
                    entry("parameters", builder.tuple()),
                    entry("return_type", builder.field(builder.use("library"), "i32")),
                ),
            ),
        )
    )
    setup.append(
        builder.return_(
            builder.record(
                entry("library", builder.use("library")),
                entry("target_module", builder.use("target_module")),
                entry("type_entry", builder.use("type_entry")),
            )
        )
    )
    # the target is the setup level's (one instance: the module `target_module` is made by it)
    module_statements = [
        builder.let("setup", builder.lower(builder.module_builder.sequence(setup))),
        builder.let("library", builder.field(builder.use("setup"), "library")),
    ]
    module_statements.append(builder.let("jiff", builder.import_local("jiff", kit_native.FILE)))
    module_statements.append(builder.let("target_module", builder.field(builder.use("setup"), "target_module")))
    body = NativeBody(builder)

    def as_i32(value):
        return builder.module_builder.as_(value, builder.lower(builder.field(builder.use("library"), "i32")))

    def main_block(statements):
        """llvm: a `return` leaves its innermost block: the failures leave the block labeled `main` with their
        index, else it yields 0."""
        return builder.return_(
            builder.module_builder.labeled(
                "main",
                builder.sequence(*statements, builder.module_builder.return_to("main", as_i32(builder.number(0)))),
            )
        )

    chunks = _chunks(_statements(builder, area, body))
    for value, name in body.texts.items():
        dependency = builder.record(entry("name", builder.string("jiff_" + name)), entry("text", builder.string(value)))
        module_statements.append(
            builder.let(name, builder.call(builder.field(builder.use("library"), "c_string_dependency"), dependency))
        )
    for name in body.fixtures:
        values = builder.tuple(*[builder.number(byte) for byte in spec.FIXTURES[name]])
        dependency = builder.record(
            entry("name", builder.string("jiff_fixture_" + name)),
            entry("element", builder.field(builder.use("library"), "u8")),
            entry("values", values),
        )
        module_statements.append(
            builder.let(
                "fixture_" + name, builder.call(builder.field(builder.use("library"), "data_dependency"), dependency)
            )
        )
    if any(spec.is_printer(spec.function_named(case.function)) for case, _ in part_cases(*area)):
        # the buffer the printers append to, owned by each chunk function
        def out():
            return builder.let("out", builder.call(body._lower_jiff_field("byte_vector_new"), builder.tuple()))

        chunks = [[out(), *case] for case in chunks]
    bodies = [builder.sequence(main_block(case)) for case in chunks]
    names = _chunk_functions(
        builder,
        module_statements,
        lambda name: builder.field(builder.use("library"), name),
        lambda: builder.field(builder.use("setup"), "type_entry"),
        bodies,
    )
    statements = []
    for chunk_name in names:
        statements.append(
            builder.let("result_" + chunk_name, builder.call(builder.lower(builder.use(chunk_name)), builder.tuple()))
        )
        statements.append(
            builder.if_only(
                builder.module_builder.operator_ne(builder.use("result_" + chunk_name), as_i32(builder.number(0))),
                builder.module_builder.return_to("main", builder.use("result_" + chunk_name)),
            )
        )
    statements = [main_block(statements)]
    module_statements.append(platform_let(builder))
    module_statements.append(
        builder.call(
            builder.field(builder.use("platform"), "main_function"),
            builder.record(
                entry("module", builder.use("target_module")),
                entry("parameters", builder.tuple()),
                entry("type", builder.field(builder.use("setup"), "type_entry")),
                entry("body", builder.stage(builder.sequence(*statements))),
            ),
        )
    )
    module_statements.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("target_module")))
    return module_statements


class JsBody:
    """The script's view: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES): the chunk function's binding `fixture_<name>` (`_js_fixture`)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.builder.use("fixture_" + name)

    def _lower_jiff_field(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def primitive(self, primitive):
        return self.builder.lower(self.builder.field(self.builder.use("js"), kit_js.primitive_name(primitive)))

    def struct(self, name):
        return self._lower_jiff_field(name)

    def union(self, name):
        return self._lower_jiff_field(name)

    def option(self, type_):
        return self._lower_jiff_field("option_" + type_)

    def function(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def fail(self, index):
        builder = self.builder
        return builder.call(
            builder.lower(builder.use("exit")),
            builder.module_builder.as_(
                builder.number(index), builder.lower(builder.field(builder.use("js"), "number"))
            ),
        )

    def string(self, value):
        return self.builder.module_builder.as_(
            self.builder.string(value), self.builder.lower(self.builder.field(self.builder.use("js"), "string"))
        )

    def text(self, value):
        return self.builder.call(self.function("text_from_string"), self.string(value))

    def text_out(self, value):
        return self.builder.call(self.function("text_to_string"), value)

    def borrow(self, type_, value):
        """The owned `x` itself (checks.py): memory is managed."""
        return value

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.function("tzdb_bundled"), self.builder.tuple())


def js(builder, area):
    module_statements = [
        builder.let("js", builder.import_local("js", "js_es2020.atz")),
        builder.let("jiff", builder.import_local("jiff", kit_js.FILE)),
    ]
    module_statements.append(
        builder.let("target_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple()))
    )
    exit_type = builder.call(
        builder.field(builder.use("js"), "function"),
        builder.record(
            entry("parameters", builder.tuple(builder.field(builder.use("js"), "number"))),
            entry("return_type", builder.field(builder.use("js"), "void")),
        ),
    )
    module_statements.append(
        builder.let(
            "exit",
            builder.call(
                builder.field(builder.use("js"), "global_function"),
                builder.record(entry("name", builder.string("process.exit")), entry("type", exit_type)),
            ),
        )
    )
    chunk_type = builder.call(
        builder.field(builder.use("js"), "function"),
        builder.record(
            entry("parameters", builder.tuple()), entry("return_type", builder.field(builder.use("js"), "void"))
        ),
    )
    module_statements.append(builder.let("type_chunk", chunk_type))
    body = JsBody(builder)
    # each case's statement with the fixtures it uses: a chunk function binds those of its cases
    statements = []
    for i, make in enumerate(_makers(area), 1):
        statements.append((make(builder, body, i), list(body.fixtures)))
        body.fixtures.clear()
    if any(names for _, names in statements):
        # Node's `Buffer.from(hex, "hex")`: a fixture's bytes (spec.FIXTURES; a `Buffer` is a `Uint8Array`)
        from_type = builder.call(
            builder.field(builder.use("js"), "function"),
            builder.record(
                entry(
                    "parameters",
                    builder.tuple(
                        builder.field(builder.use("js"), "string"), builder.field(builder.use("js"), "string")
                    ),
                ),
                entry("return_type", builder.field(builder.field(builder.use("js"), "uint8array"), "type")),
            ),
        )
        buffer_from = builder.call(
            builder.field(builder.use("js"), "global_function"),
            builder.record(entry("name", builder.string("Buffer.from")), entry("type", from_type)),
        )
        module_statements.append(builder.let("buffer_from", buffer_from))

    def fixture(name):
        hex_ = body.string(spec.FIXTURES[name].hex())
        return builder.let(
            "fixture_" + name,
            builder.call(builder.lower(builder.use("buffer_from")), builder.tuple(hex_, body.string("hex"))),
        )

    bodies = []
    for chunk in _chunks([statement for statement, _ in statements]):
        used = []
        for statement, names in statements:
            if any(statement is case for case in chunk):
                used += [name for name in names if name not in used]
        bodies.append(builder.sequence(*[fixture(name) for name in used], *chunk))
    names = _chunk_functions(
        builder,
        module_statements,
        lambda name: builder.field(builder.use("js"), name),
        lambda: builder.use("type_chunk"),
        bodies,
    )
    module_statements.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("target_module"),
                "run",
                builder.stage(
                    builder.sequence(
                        *[builder.call(builder.lower(builder.use(name)), builder.tuple()) for name in names]
                    )
                ),
            ),
        )
    )
    module_statements.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("target_module"),
                    "render",
                    builder.record(entry("frames", builder.string("frames.json"))),
                ),
            ),
        )
    )
    module_statements.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    entry(
                        "bytes",
                        builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js")),
                    ),
                ),
            )
        )
    )
    return module_statements


def module(builder, kit, area, part):
    root = (area, part)
    if kit == "dynamic":
        return dynamic(builder, root)
    if kit == "js":
        return js(builder, root)
    return native(builder, root)
