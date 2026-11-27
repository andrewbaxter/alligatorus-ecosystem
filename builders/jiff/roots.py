"""jiff-<kit>-test-<area>-<part>.atz: a part of an area's cases (table.py, cases.py) on one kit, checked against the
oracle (checks.py).

- dynamic: the checks run as the module compiles; a failed case panics with its index (`at build` fails).
- llvm: an app whose `main` returns the failed case's index (0 when every case passes), built for Linux and for
  WASI (registry.py: a file per triple, each importing the kit's build for it; the WASI one a command run by
  wasmtime).
- js: a node app (kit_js)."""

import collections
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
        kit.function_dependency(builder, statements, library_function, name, "jiff_" + name, [], type_(), code)
        names.append(name)
    return names


class DynamicBody:
    """A view of the dynamic root (`kind`): the module's top level, where the checks run (`top`); the level of its
    definitions block (`block`: a `lower` block, the only place a dynamic function the top level calls can be
    defined), holding the kit import `jiff`, the fixtures, the check functions (checks.Repeats) and the values made
    once that they read, returned to the top level as the record `lowered`; or the body of a check function
    (`function`), one stage above the block. A fixture (spec.FIXTURES) is a `list(byte)` bound once in the block
    (`fixtures`: the names used, in order). A value no check function reads (directly or through another value) is
    bound at the top level, before the case first making it (`pending`): the root's cases are made twice, first to
    find the values the block holds (`place`)."""

    def __init__(self, builder, top=None, kind="top"):
        self.builder = builder
        self.top = self if top is None else top
        self.kind = kind
        if top is None:
            self.values = checks.Repeats("value")
            self.checks = checks.Repeats("check")
            # the values the block holds (None while the cases are first made), the values check functions read and
            # the values each value reads (when first made)
            self.held = None
            self.read_by_checks = set()
            self.reads = collections.defaultdict(set)
            self.making = []
            self._start()
        else:
            self.values = top.values
            self.checks = top.checks

    def _start(self):
        self.fixtures = []
        # the bindings of the block's values and the check functions' statements (checks.Repeats), the names of both
        # (the block returns them), and the top-level bindings of the values the next case makes first
        self.value_lets = []
        self.check_functions = []
        self.names = []
        self.pending = []

    def place(self):
        """After the cases were first made: the values the block holds, and a fresh start."""
        held = set()
        unread = list(self.read_by_checks)
        while unread:
            name = unread.pop()
            if name not in held:
                held.add(name)
                unread.extend(self.reads[name])
        self.held = held
        self.values.restart()
        self.checks.restart()
        self._start()

    def _module(self, expression):
        """The binding expression `x` of the top level or the block (`jiff`) read here."""
        return self.builder.lower(expression) if self.kind == "function" else expression

    def _block(self, name):
        """The block's binding `name` read here."""
        if self.kind == "top":
            return self.builder.field(self.builder.use("lowered"), name)
        return self._module(self.builder.use(name))

    def _held(self, name):
        return self.top.held is None or name in self.top.held

    def value_define(self, name, type_, make):
        top = self.top
        if not self._held(name):
            top.pending.append(self.builder.let(name, make(top)))
            return
        top.making.append(name)
        top.value_lets.append(self.builder.let(name, make(DynamicBody(self.builder, top, "block"))))
        top.making.pop()
        top.names.append(name)

    def value_use(self, name, type_):
        top = self.top
        if top.held is None:
            if self.kind == "function":
                top.read_by_checks.add(name)
            elif top.making:
                top.reads[top.making[-1]].add(name)
        if not self._held(name):
            return self.builder.use(name)
        return self._block(name)

    def check_define(self, name, type_, public, make):
        builder = self.builder
        block = DynamicBody(builder, self.top, "block")
        argument_type = kit_dynamic.string_type(builder) if public else kit.type_of(block, type_)
        _dynamic_function(
            builder,
            self.top.check_functions,
            "definitions_checks",
            name,
            argument_type,
            builder.use("type_check"),
            builder.return_(make(DynamicBody(builder, self.top, "function"), lambda: builder.use("arg"))),
        )
        self.top.names.append(name)

    def check_use(self, name, got):
        return self.builder.call(self._block(name), got)

    def fixture(self, name):
        if name not in self.top.fixtures:
            self.top.fixtures.append(name)
        return self._block("fixture_" + name)

    def primitive(self, primitive):
        if primitive == "bool":
            return self.builder.module_builder.types_bool()
        if primitive in ("text", "bytes", "text_buffer", "bytes_buffer"):
            # a list's or option's element (zic_compiler.py, an owned buffer's: spec.BUFFER_TYPES): the kit's
            # `list(byte)`
            return kit_dynamic.text_type(self.builder)
        if primitive == "i128":
            # the kit's i128 (kit_dynamic.I128_LIMBS)
            return self.struct(kit_dynamic.I128_LIMBS)
        return self.builder.module_builder.builtin("types", kit_dynamic.PRIMITIVES[primitive])

    def struct(self, name):
        return self._module(self.builder.field(self.builder.use("jiff"), name))

    def union(self, name):
        return self._module(self.builder.field(self.builder.use("jiff"), name))

    def enum_type(self, name):
        return self._module(self.builder.field(self.builder.use("jiff"), name, "type"))

    def option(self, type_):
        return self.builder.call(self.builder.module_builder.types_option(), kit.type_of(self, type_))

    def option_type(self, type_):
        """The option `ty`: its type, which makes its values (`option`)."""
        return self.option(type_)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def list_type(self, type_):
        return self.builder.list_type(kit.type_of(self, type_))

    def function(self, name):
        return self._module(self.builder.field(self.builder.use("jiff"), name))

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


def _dynamic_function(builder, statements, definitions, name, argument_type, return_type, *body):
    """Appends to `x` the dynamic function `name` of the definition set bound to `definitions` (`jiff_test.<name>`)
    taking `arg` of the type `argument_type`, its body the statements `body` (`return_type`: the option of the type it
    returns, `option_some_type`)."""
    statements.append(
        builder.let(name + "_definition", builder.define_function(builder.use(definitions), "jiff_test." + name))
    )
    statements.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    statements.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            argument_type,
            return_type,
            builder.module_builder.option_none_type(),
            builder.stage(builder.sequence(*body)),
        )
    )


def _dynamic_definitions(builder, definitions, functions):
    """The statements of the definition set bound to `definitions` holding the functions `functions` (their
    statements)."""
    return [builder.let(definitions, builder.define()), *functions, builder.finish(builder.use(definitions))]


def _dynamic_fixture_bytes(builder):
    """The statements of the definition set of `fixture_bytes`: a fixture's (spec.FIXTURES) `list(byte)` decoded
    from its lowercase hex digits, a string (a fixture's bytes need not be UTF-8, so no string holds them)."""
    module_builder = builder.module_builder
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
        module_builder.operator_mul(builder.use("high"), builder.int_of(16)), builder.use("digit")
    )
    step = builder.sequence(
        builder.let("digit", value),
        builder.if_else(
            module_builder.operator_lt(builder.use("high"), builder.int_of(0)),
            module_builder.set(builder.use("high"), builder.use("digit")),
            builder.sequence(
                builder.push(builder.use("bytes"), builder.call_method(pair, "wrap", module_builder.types_byte())),
                module_builder.set(builder.use("high"), builder.int_of(-1)),
            ),
        ),
    )
    functions = []
    _dynamic_function(
        builder,
        functions,
        "definitions_fixtures",
        "fixture_bytes",
        module_builder.types_string(),
        module_builder.option_some_type(builder.list_type(module_builder.types_byte())),
        builder.let("bytes", builder.list_new(module_builder.types_byte())),
        builder.let("high", builder.int_of(-1)),
        builder.foreach(builder.call(module_builder.eval_str_utf8(), builder.use("arg")), "hex_digit", step),
        builder.return_(builder.use("bytes")),
    )
    return _dynamic_definitions(builder, "definitions_fixtures", functions)


def _count_values(builder, root, body):
    """Counts the constant values the root's cases build and the comparisons they make (checks.count_values)."""
    checks.count_values(builder, body, part_cases(*root))


def dynamic(builder, area):
    body = DynamicBody(builder)
    _count_values(builder, area, body)
    _statements(builder, area, body)
    body.place()
    statements = []
    for i, make in enumerate(_makers(area), 1):
        statement = make(builder, body, i)
        statements += body.pending
        body.pending = []
        statements.append(statement)
    jiff = builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE))
    if not (body.fixtures or body.value_lets or body.check_functions):
        return [jiff, *statements]
    block = [jiff]
    if body.fixtures:
        # a dynamic function is called one stage above its definition
        definition = [*_dynamic_fixture_bytes(builder), builder.return_(builder.use("fixture_bytes"))]
        block.append(builder.let("fixture_bytes", builder.lower(builder.sequence(*definition))))
        block += [
            builder.let(
                "fixture_" + name,
                builder.call(builder.use("fixture_bytes"), builder.string(spec.FIXTURES[name].hex())),
            )
            for name in body.fixtures
        ]
    block += body.value_lets
    if body.check_functions:
        # a check function's return type: a bool
        check_type = builder.module_builder.option_some_type(builder.module_builder.types_bool())
        block += [
            builder.let("type_check", check_type),
            *_dynamic_definitions(builder, "definitions_checks", body.check_functions),
        ]
    names = ["jiff", *["fixture_" + name for name in body.fixtures], *body.names]
    block.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in names])))
    return [
        builder.let("lowered", builder.lower(builder.sequence(*block))),
        builder.let("jiff", builder.field(builder.use("lowered"), "jiff")),
        *statements,
    ]


class NativeBody:
    """The entry function's view: module bindings one stage up. A text constant is a `c_string_dependency` bound at the
    module level (`texts`: {text: binding name}); a printer appends to the chunk function's buffer `out`."""

    def __init__(self, builder):
        self.builder = builder
        self.texts = {}
        self.fixtures = []
        self.values = checks.Repeats("value")
        self.checks = checks.Repeats("check")
        self.function_types = kit.BoundTypes(builder, "type_function_")
        # the function dependencies of the values made once and of the check functions (checks.Repeats): (name,
        # parameters, function type, body statement)
        self.functions = []

    def value_define(self, name, type_, make):
        types = NativeTypes(self.builder)
        function_type = self.function_types.type_of(
            (type_,), lambda: kit.function_type(self.builder, "library", [], kit.type_of(types, type_))
        )
        self.functions.append((name, [], function_type, self.builder.return_(make(self))))

    def value_use(self, name, type_):
        return self.builder.call(self.builder.lower(self.builder.use(name)), self.builder.tuple())

    def check_define(self, name, type_, public, make):
        builder = self.builder
        types = NativeTypes(builder)
        if public:
            parameter = builder.field(builder.use("jiff"), "type_string")
        elif spec.owns(type_):
            parameter = builder.field(builder.use("jiff"), "setup", kit_native.ref_name(type_))
        else:
            parameter = kit.type_of(types, type_)
        function_type = self.function_types.type_of(
            (type_, public, "bool"),
            lambda: kit.function_type(builder, "library", [parameter], types.primitive("bool")),
        )
        self.functions.append((name, ["got"], function_type, builder.return_(make(self, lambda: builder.use("got")))))

    def check_use(self, name, got):
        return self.builder.call(self.builder.lower(self.builder.use(name)), got)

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

    _count_values(builder, area, body)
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
    module_statements += body.function_types.lets
    for name, parameters, function_type, statement in body.functions:
        kit.function_dependency(
            builder,
            module_statements,
            lambda name: builder.field(builder.use("library"), name),
            name,
            "jiff_" + name,
            parameters,
            function_type,
            builder.sequence(statement),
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


class NativeTypes:
    """The module level's types (kit.type_of), for the value and check functions' types (checks.Repeats)."""

    def __init__(self, builder):
        self.builder = builder

    def _jiff(self, *names):
        return self.builder.field(self.builder.use("jiff"), *names)

    def primitive(self, primitive):
        return self._jiff("setup", "type_" + kit_native.PRIMITIVES.get(primitive, primitive))

    def struct(self, name):
        return self._jiff(name)

    def enum_type(self, name):
        return self._jiff(name, "type")

    def option_type(self, type_):
        return self._jiff("option_" + type_, "type")

    def shared_type(self, name):
        return self._jiff("setup", "shared_" + name, "type")


class JsTypes(NativeTypes):
    """The module level's types (kit.type_of), for the value and check functions' types (checks.Repeats): a counted
    struct is the struct (memory is managed)."""

    def primitive(self, primitive):
        if spec.is_kit_type(primitive):
            return self._jiff("type_" + primitive)
        return self.builder.field(self.builder.use("js"), kit_js.primitive_name(primitive))

    def shared_type(self, name):
        return self.struct(name)


class JsBody:
    """The script's view: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder
        self.fixtures = []
        self.values = checks.Repeats("value")
        self.checks = checks.Repeats("check")
        self.function_types = kit.BoundTypes(builder, "type_function_")
        # the function dependencies of the values made once and of the check functions (checks.Repeats): (name,
        # parameters, function type, body statement, the fixtures it binds)
        self.functions = []

    def _function(self, name, parameters, function_type, make):
        """Records the function `name` whose body's statement `make()` makes, binding the fixtures it uses."""
        fixtures, self.fixtures = self.fixtures, []
        self.functions.append((name, parameters, function_type, make(), self.fixtures))
        self.fixtures = fixtures

    def value_define(self, name, type_, make):
        function_type = self.function_types.type_of(
            (type_,), lambda: kit.function_type(self.builder, "js", [], kit.type_of(JsTypes(self.builder), type_))
        )
        self._function(name, [], function_type, lambda: self.builder.return_(make(self)))

    def value_use(self, name, type_):
        return self.builder.call(self.builder.lower(self.builder.use(name)), self.builder.tuple())

    def check_define(self, name, type_, public, make):
        builder = self.builder
        types = JsTypes(builder)
        parameter = builder.field(builder.use("js"), "string") if public else kit.type_of(types, type_)
        function_type = self.function_types.type_of(
            (type_, public, "bool"), lambda: kit.function_type(builder, "js", [parameter], types.primitive("bool"))
        )
        self._function(name, ["got"], function_type, lambda: builder.return_(make(self, lambda: builder.use("got"))))

    def check_use(self, name, got):
        return self.builder.call(self.builder.lower(self.builder.use(name)), got)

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
    _count_values(builder, area, body)
    body.fixtures.clear()
    # each case's statement with the fixtures it uses: a chunk function binds those of its cases
    statements = []
    for i, make in enumerate(_makers(area), 1):
        statements.append((make(builder, body, i), list(body.fixtures)))
        body.fixtures.clear()
    if any(names for _, names in statements) or any(names for *_, names in body.functions):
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

    module_statements += body.function_types.lets
    for name, parameters, function_type, statement, used in body.functions:
        kit.function_dependency(
            builder,
            module_statements,
            lambda name: builder.field(builder.use("js"), name),
            name,
            "jiff_" + name,
            parameters,
            function_type,
            builder.sequence(*[fixture(name) for name in used], statement),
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
