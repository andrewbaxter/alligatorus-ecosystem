"""Test cases over mirror schemas (inarybay_mirror.py) for the ported crate tests on the llvm target, the counterpart of
inarybay_check.py: each case (one of the crate's test functions) is its own llvm app (llvm.app.AppTest) printing nothing
when every check holds, `fail N` (N the check's index in the case, from 0) per failed check or `error` when the
case throws, and exiting with the number of failures; the modules are the setup module (`setup_module`: a constant
function making the models, schemas, graphs, codecs and the test's node functions:
inarybay_llvm_functions.LlvmFunctions) and one app per case (`Suite`, binding what the setup yields and running the
case: `finish_case`).

Values on llvm move (a `let` of a binding moves it; inarybay_llvm.atz's `write` lends the value it writes). So a
case's value variables are recipes (how the value is made: read from bytes, built from a Python mirror value, or a
copy of another variable modified), materialized into a fresh binding when first used and again when a modified copy
has taken the live binding over. Byte variables (written output, input data) are owned byte vecs, only ever borrowed
(reads, comparisons), never consumed; a payload taken out of a value (`part`) is a copy.

`Case(suite, mirror, label)` mirrors inarybay_check.Case: `read`, `round_trip`, `check(var, path, expected)` (paths as
inarybay_check: field names, list indexes, `("variant", name)` a union's variant payload, `"some"` an option's value,
`"len"` a list's length; a check is one `pass` line), `write`, `modify`, `write_binding`, `read_binding`, `check_bytes`,
`bytes_equal`, `write_error`, `write_binding_error`, `read_error` (the error's kind, node id and offset are checked: a
write error's offset is `none`), `check_variant`, `modify_path`; and the network tests' checks: `bytes_of`, `layer`,
`part`, `wrap_bytes`, `update` (leaves `to`, `append`), `same`, `same_after_read`, `list_`, `find`, `contains`, `ints`,
`plaintext_handshake`; `Checks` presents them as inarybay_network_test.Checks does (the case first), so the dynamic
tests' case scripts run over llvm cases. `statement()` is the case's statement (an unexpected error is one `error`
failure); the suite's C strings and data constants are bound per case (`late`), so a case's app holds only its own."""

import itertools

from ..llvm.app import AppTest
from ..core import values
from ..source_builder import entry
from ..target_builder import (
    bind_value_aspects,
    body,
    const_eval_in,
    loc,
    ok_code_value,
    return_method,
    unwrap_code_value_method,
    xx,
)
from . import inarybay_mirror, inarybay, inarybay_llvm, themodel, themodel_llvm
from .gen import constant_function_implementation
from .inarybay_mirror import Record, Variant, data_of

PRIMITIVES = ["i1", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "usize", "f32", "f64"]
# a byte literal up to this long is pushed byte by byte; longer ones are constant data copied in
SMALL_LITERAL = 32


def type_name_part(type_):
    """A mirror type as an identifier part."""
    type_ = data_of(type_)
    if type_[0] in ("list", "option"):
        return f"{type_[0]}_{type_name_part(type_[1])}"
    return "_".join(str(part) for part in type_)


def primitive_of(type_):
    """The llvm primitive (`t_<primitive>`) of a plain mirror type."""
    type_ = data_of(type_)
    if type_[0] == "usize":
        return "usize"
    if type_[0] == "int":
        return ("i" if type_[1] else "u") + str(type_[2])
    if type_[0] == "bool":
        return "i1"
    if type_[0] == "float":
        return "f" + str(type_[1])
    raise ValueError(type_)


def collect_types(mirror):
    """The list and option types in the mirror's records and unions (each once, inner ones first)."""
    lists, options = [], []

    def walk(type_):
        if type_ is None:
            return
        type_ = data_of(type_)
        if type_[0] in ("list", "option"):
            walk(type_[1])
            out = lists if type_[0] == "list" else options
            if type_[1] not in out:
                out.append(type_[1])

    for fields in mirror.records.values():
        for _, field_type in fields:
            walk(field_type)
    for variants in mirror.unions.values():
        for _, variant_type in variants:
            walk(variant_type)
    return lists, options


def boxed_types(mirror):
    """The mirror's named types themodel_llvm boxes (docs/themodel.md, llvm: recursion), by its rule: types
    implemented in declaration order (records, then unions, as inarybay_mirror.Mirror declares them), each after the
    named types its fields or payloads reach (through lists and options); a type reached while it is being implemented
    is boxed, and every field, payload or element of that type is its box (an owned pointer to the value)."""
    boxed, done, busy = set(), set(), set()

    def named(type_):
        type_ = data_of(type_)
        while type_[0] in ("list", "option"):
            type_ = data_of(type_[1])
        return type_[1] if type_[0] == "named" else None

    def implement(name):
        if name in done:
            return
        if name in busy:
            boxed.add(name)
            return
        busy.add(name)
        held = (
            [field_type for _, field_type in mirror.records[name]]
            if name in mirror.records
            else [variant_type for _, variant_type in mirror.unions[name]]
        )
        for type_ in held:
            if type_ is not None and named(type_) is not None:
                implement(named(type_))
        done.add(name)

    for name in [*mirror.records, *mirror.unions]:
        implement(name)
    return boxed


def list_information(case, element_type):
    return f"{case}_list_{type_name_part(element_type)}"


def option_information(case, element_type):
    return f"{case}_option_{type_name_part(element_type)}"


def _primitive_lets(builder, out):
    for primitive in PRIMITIVES:
        out.append(builder.let("type_" + primitive, builder.field(builder.use("llvm"), primitive)))


def error_lets(builder, out):
    """`type_error`, `error_kind_custom` and `error_kind_payload_custom` from the `inarybay_llvm` binding."""
    out.append(builder.let("type_error", builder.field(builder.use("inarybay_llvm"), "error", "type")))
    out.append(builder.let("error_kind_custom", builder.field(builder.use("inarybay_llvm"), "error", "make", "custom")))
    out.append(
        builder.let(
            "error_kind_payload_custom", builder.field(builder.use("inarybay_llvm"), "error", "payloads", "custom")
        )
    )


def setup_module(builder, qualifier, cases, node_functions):
    """The setup module: per case `<case>`, the constant function `setup_<case>(())` making the case's model, schema,
    graph and codec in its body with the node functions `node_functions` (an inarybay_llvm_functions.LlvmFunctions,
    filled) and yielding the graph, codec, type handles and variant handles (constants), as
    inarybay_llvm_test.setup_module."""
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)),
        builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)),
        builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")),
        builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")),
        builder.let("values", builder.import_local("values", values.FILE)),
    ]
    _primitive_lets(builder, top)
    error_lets(builder, top)
    bind_value_aspects(builder, top)
    top += [
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        *[
            builder.let(
                f"setup_{name}_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string(f"{qualifier}.setup_{name}")),
            )
            for name in cases
        ],
        *node_functions.declarations,
    ]
    for name, build in cases.items():
        constant_function_implementation(
            builder, top, "setup_" + name, _case_setup(builder, name, build, node_functions)
        )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                *[
                    entry("setup_" + name, builder.field(builder.use(f"setup_{name}_definition"), "func"))
                    for name in cases
                ]
            )
        )
    )
    return top


def _case_setup(builder, name, build, node_functions):
    """The body of the case `name`'s setup function (`setup_module`)."""
    block = [
        builder.let("themodel", builder.lower(builder.use("themodel"))),
        builder.let("inarybay", builder.lower(builder.use("inarybay"))),
    ]
    xx_loc = [entry("xx", xx(builder)), entry("loc", loc(builder))]
    mirror = inarybay_mirror.Mirror(builder, name, node_functions.names)
    block += mirror.run(build)
    for binding_prefix, function_name, fields in [
        ("graph_", "themodel_llvm", [entry("model", builder.use(name + "_model"))]),
        (
            "codec_",
            "inarybay_llvm",
            [entry("schema", builder.use(name + "_schema")), entry("graph", builder.use("graph_" + name))],
        ),
    ]:
        block.append(
            builder.let(
                binding_prefix + name,
                unwrap_code_value_method(
                    builder,
                    builder.call(
                        builder.lower(builder.field(builder.use(function_name), "build_host")),
                        builder.record(*xx_loc, *fields),
                    ),
                ),
            )
        )
    exports = [
        entry("graph_" + name, builder.use("graph_" + name)),
        entry("codec_" + name, builder.use("codec_" + name)),
    ]
    exports += [
        entry(f"{name}_handle_{type_name}", mirror.handle(type_name)) for type_name in [*mirror.records, *mirror.unions]
    ]
    exports += [
        entry(f"{name}_variant_{union}_{variant_name}", builder.use(f"{name}_variant_{union}_{variant_name}"))
        for union, variants in mirror.unions.items()
        for variant_name, _ in variants
    ]
    # one borrow type per union (types compare by identity: a match through a borrow made per use would not
    # convert between uses), as inarybay_llvm lends a value (inarybay_llvm_gen.lend_of): lifetimes.atz's shared
    # (`_shared_`) and mutable (`_mutable_`) borrow of a union that drops, the union itself (a copy) otherwise
    for union in mirror.unions:
        union_type = builder.call_method(builder.use("graph_" + name), "type", mirror.handle(union))
        drops = builder.field(
            builder.call(
                builder.module_builder.eval_aspect_lookup(),
                builder.tuple(union_type, builder.lower(builder.use("drop_aspect")), xx(builder)),
            ),
            "is_some",
        )
        for part, function_name in [("shared", "ref"), ("mutable", "mut")]:
            block.append(
                builder.let(
                    f"{name}_{part}_{union}",
                    builder.if_else(
                        drops,
                        builder.call(
                            builder.lower(builder.field(builder.use("lifetimes"), function_name)),
                            builder.record(*xx_loc, entry("type", union_type)),
                        ),
                        union_type,
                    ),
                )
            )
            exports.append(entry(f"{name}_{part}_{union}", builder.use(f"{name}_{part}_{union}")))
    return body(
        builder,
        *block,
        return_method(
            builder,
            ok_code_value(
                builder,
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.record(*exports)))
                    ),
                ),
            ),
        ),
    )


class Suite:
    """The test apps' common part: `setup_file`'s `setup_<case>` of every case run at compile time (`setup_<case>`),
    each case's graph, codec, types, variants and collection information objects bound; `finish_case(label)` is the app
    of one case, its statement run by `main` (`current` is the case whose C strings and data constants are being
    made)."""

    def __init__(self, builder, cases, function_names, setup_file):
        self.builder = builder
        self.app = AppTest(builder)
        for primitive in PRIMITIVES:
            self.app.primitive(primitive)
        self.app.top.extend(self.app.setup)
        self.top = self.app.top
        self.ids = itertools.count()
        self.cases = []
        self.current = None
        self.c_strings = {}
        self.data_globals = {}
        self.late = {}
        top = self.top
        top.append(
            builder.let(
                "string_fail", builder.call_method(builder.use("llvm_module"), "c_string", builder.string("fail %d\n"))
            )
        )
        top.append(
            builder.let(
                "string_error", builder.call_method(builder.use("llvm_module"), "c_string", builder.string("error"))
            )
        )
        top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
        top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
        top.append(builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)))
        top.append(builder.let("slice", builder.import_local("slice", "slice_llvm.atz")))
        top.append(builder.let("values", builder.import_local("values", values.FILE)))
        top.append(builder.let("test_setup", builder.import_local("test_setup", setup_file)))
        error_lets(builder, top)
        top.append(
            builder.let("slice_u8", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8")))
        )
        top.append(builder.let("slice_u8_of", builder.field(builder.use("slice_u8"), "of")))
        dummies = {name: builder.tuple() for name in function_names}
        self.mirrors = {}
        self.boxed = {}
        for name, build in cases.items():
            top.append(
                builder.let(
                    "setup_" + name,
                    builder.call(builder.field(builder.use("test_setup"), "setup_" + name), builder.tuple()),
                )
            )
            setup = builder.use("setup_" + name)
            mirror = inarybay_mirror.Mirror(builder, name, dummies)
            mirror.run(build)
            self.mirrors[name] = mirror
            top.append(builder.let("graph_" + name, builder.field(setup, "graph_" + name)))
            top.append(builder.let("codec_" + name, builder.field(setup, "codec_" + name)))
            for type_name in [*mirror.records, *mirror.unions]:
                top.append(
                    builder.let(f"{name}_handle_{type_name}", builder.field(setup, f"{name}_handle_{type_name}"))
                )
                top.append(
                    builder.let(
                        f"{name}_type_{type_name}",
                        builder.call_method(
                            builder.use("graph_" + name), "type", builder.use(f"{name}_handle_{type_name}")
                        ),
                    )
                )
            for union, variants in mirror.unions.items():
                for variant_name, _ in variants:
                    top.append(
                        builder.let(
                            f"{name}_variant_{union}_{variant_name}",
                            builder.field(setup, f"{name}_variant_{union}_{variant_name}"),
                        )
                    )
                for part in ["shared", "mutable"]:
                    top.append(builder.let(f"{name}_{part}_{union}", builder.field(setup, f"{name}_{part}_{union}")))
            self.boxed[name] = boxed_types(mirror)
            top.append(
                builder.let("bytes_" + name, builder.call_method_no_argument(builder.use("graph_" + name), "bytes"))
            )
            for part in ["new", "ref"]:
                top.append(
                    builder.let(
                        f"bytes_{name}_{part}", builder.call_method_no_argument(builder.use("bytes_" + name), part)
                    )
                )
            lists, options = collect_types(mirror)
            for element_type in lists:
                information = list_information(name, element_type)
                top.append(
                    builder.let(
                        information,
                        builder.call_method(builder.use("graph_" + name), "list", mirror.ref(("list", element_type))),
                    )
                )
                top.append(
                    builder.let(information + "_new", builder.call_method_no_argument(builder.use(information), "new"))
                )
            for element_type in options:
                information = option_information(name, element_type)
                top.append(
                    builder.let(
                        information,
                        builder.call_method(
                            builder.use("graph_" + name), "option", mirror.ref(("option", element_type))
                        ),
                    )
                )
                for part in ["some", "none", "ref", "mut"]:
                    top.append(
                        builder.let(
                            information + "_" + part, builder.call_method_no_argument(builder.use(information), part)
                        )
                    )

    def lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def fresh(self, base):
        return f"__{base}_{next(self.ids)}"

    def loop(self):
        return self.builder.lower(self.builder.field(self.builder.use("llvm"), "loop"))

    def late_let(self, name, value):
        """A binding of the current case's app, after the common part."""
        self.late.setdefault(self.current, []).append(self.builder.let(name, value))

    def c_string(self, text):
        """The C string `text` (bound once per case), lowered."""
        if (self.current, text) not in self.c_strings:
            text_part = "".join(character if character.isalnum() else "_" for character in text)
            name = f"string_{len(self.c_strings)}_{text_part}"
            self.c_strings[self.current, text] = name
            self.late_let(
                name, self.builder.call_method(self.builder.use("llvm_module"), "c_string", self.builder.string(text))
            )
        return self.lower_use(self.c_strings[self.current, text])

    def check(self, condition, index):
        """The check `index` of the current case: a failure prints `fail N` and counts (`fails`); `index` None is
        the case's unexpected error (`error`)."""
        builder = self.builder
        printf, puts = builder.lower(builder.field(builder.use("libc"), "printf")), builder.lower(
            builder.field(builder.use("libc"), "puts")
        )
        report = (
            builder.call(puts, self.lower_use("string_error"))
            if index is None
            else builder.call(
                printf,
                builder.tuple(
                    self.lower_use("string_fail"),
                    builder.module_builder.as_(builder.number(index), self.lower_use("type_i32")),
                ),
            )
        )
        count = builder.module_builder.set(
            builder.use("fails"),
            builder.module_builder.operator_add(
                builder.use("fails"), builder.module_builder.as_(builder.number(1), self.lower_use("type_i32"))
            ),
        )
        return builder.if_only(
            builder.not_(condition), builder.sequence(builder.let(self.fresh("report"), report), count)
        )

    def data_pointer(self, data):
        """The pointer to the constant bytes `data` (a data dependency, bound once per case), in a body. The values
        are decoded at the module from one hex string literal by a short loop: a literal of thousands of bytes (a
        tuple, or a push per byte) is host code the JVM method splitter cannot cut."""
        builder = self.builder
        if (self.current, data) not in self.data_globals:
            name = f"data_{len(self.data_globals)}"
            self.data_globals[self.current, data] = name
            values_name, pending_name = name + "_values", name + "_pending"
            nibble = builder.if_else(
                builder.module_builder.operator_lt(builder.use("__hex_digit"), builder.int_of(58)),
                builder.module_builder.operator_sub(builder.use("__hex_digit"), builder.int_of(48)),
                builder.module_builder.operator_sub(builder.use("__hex_digit"), builder.int_of(87)),
            )
            self.late_let(values_name, builder.list_new(builder.module_builder.types_int()))
            self.late_let(pending_name, builder.int_of(-1))
            self.late.setdefault(self.current, []).append(
                builder.foreach(
                    builder.call(builder.module_builder.eval_str_utf8(), builder.string(data.hex())),
                    "__hex_digit",
                    builder.sequence(
                        builder.let("__nibble", nibble),
                        builder.if_else(
                            builder.module_builder.operator_lt(builder.use(pending_name), builder.int_of(0)),
                            builder.module_builder.set(builder.use(pending_name), builder.use("__nibble")),
                            builder.sequence(
                                builder.push(
                                    builder.use(values_name),
                                    builder.module_builder.operator_add(
                                        builder.module_builder.operator_mul(
                                            builder.use(pending_name), builder.int_of(16)
                                        ),
                                        builder.use("__nibble"),
                                    ),
                                ),
                                builder.module_builder.set(builder.use(pending_name), builder.int_of(-1)),
                            ),
                        ),
                    ),
                )
            )
            self.late_let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "data_dependency"),
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("element", builder.use("type_u8")),
                        entry("values", builder.use(name + "_values")),
                    ),
                ),
            )
        return builder.call(self.lower_use(self.data_globals[self.current, data]), builder.tuple())

    def case(self, schema, label):
        if any(test_case.label == label for test_case in self.cases):
            raise ValueError(f"two cases labelled {label}")
        test_case = Case(self, self.mirrors[schema], label)
        self.cases.append(test_case)
        self.current = label
        return test_case

    def finish_case(self, label):
        """The module's statements for the case `label`: its app, `main` running its statement and returning the
        number of failed checks."""
        builder = self.builder
        test_case = next(test_case for test_case in self.cases if test_case.label == label)
        self.current = label
        statement = test_case.statement()
        self.top.extend(self.late.get(label, []))
        return self.app.entry(
            builder.sequence(
                builder.let("fails", builder.module_builder.as_(builder.number(0), self.lower_use("type_i32"))),
                statement,
                builder.return_(builder.use("fails")),
            )
        )


class Case:
    def __init__(self, suite, mirror, label):
        self.suite = suite
        self.builder = suite.builder
        self.mirror = mirror
        self.label = label
        self.checks = itertools.count()
        self.statements = []
        self.uncaught = []
        self.recipes = {}
        self.types = {}
        self.live = {}
        self.data = {}
        self.python_bytes = {}

    # --- expressions ---

    def lower_use(self, name):
        return self.suite.lower_use(name)

    def fresh(self, base):
        return self.suite.fresh(self.label + "_" + base)

    def literal(self, type_, value):
        builder = self.builder
        type_ = data_of(type_)
        if type_[0] == "bool":
            return builder.module_builder.as_(builder.boolean(value), self.lower_use("type_i1"))
        return builder.module_builder.as_(builder.number(value), self.lower_use("type_" + primitive_of(type_)))

    def usize(self, number):
        """The usize constant `number` (an index, a length)."""
        return self.builder.module_builder.as_(self.builder.number(number), self.lower_use("type_usize"))

    def true(self):
        return self.builder.module_builder.as_(self.builder.boolean(True), self.lower_use("type_i1"))

    def false(self):
        return self.builder.module_builder.as_(self.builder.boolean(False), self.lower_use("type_i1"))

    def and_(self, first, second):
        return self.builder.if_else(first, second, self.false())

    def at(self, sequence, index):
        return self.builder.call(self.builder.field(sequence, "at"), index)

    def length(self, sequence):
        return self.builder.field(sequence, "len")

    def bytes_new(self):
        builder = self.builder
        return builder.call(self.lower_use(f"bytes_{self.mirror.name}_new"), builder.tuple())

    def move(self, name):
        return self.builder.call(self.builder.field(self.builder.use(name), "move"), self.builder.tuple())

    def loop(self, label, i, limit, *statements):
        """`statements` for `i` (a binding made here) from 0 below `limit`."""
        builder = self.builder
        return builder.sequence(
            builder.let(i, self.usize(0)),
            builder.module_builder.labeled(
                label,
                builder.foreach(
                    self.suite.loop(),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use(i), limit)),
                            builder.module_builder.return_label(label),
                        ),
                        *statements,
                        builder.module_builder.set(
                            builder.use(i), builder.module_builder.operator_add(builder.use(i), self.usize(1))
                        ),
                    ),
                ),
            ),
        )

    def bytes_lit(self, data):
        """Statements binding a fresh owned byte vec holding `data`; yields (statements, name)."""
        builder = self.builder
        data = bytes(data)
        name = self.fresh("literal")
        out = [builder.let(name, self.bytes_new())]
        if len(data) <= SMALL_LITERAL:
            out += [
                builder.call(builder.field(builder.use(name), "push"), self.literal(("int", False, 8), byte))
                for byte in data
            ]
        else:
            byte_slice = builder.module_builder.as_(
                builder.tuple(self.suite.data_pointer(data), self.usize(len(data))), self.lower_use("slice_u8_of")
            )
            out.append(builder.call(builder.field(builder.use(name), "extend"), byte_slice))
        return out, name

    def bytes_copy(self, source):
        """Statements binding a fresh owned byte vec holding the bytes of `source` (an expression); (statements,
        name)."""
        builder = self.builder
        name = self.fresh("copy")
        return [
            builder.let(name, self.bytes_new()),
            builder.call(
                builder.field(builder.use(name), "extend"),
                builder.call(builder.field(source, "slice"), builder.tuple()),
            ),
        ], name

    def bytes_same(self, first, second):
        """Whether the byte vecs `first` and `second` (expressions, evaluated more than once) hold the same bytes."""
        builder = self.builder
        label, i = self.fresh("bytes_same"), self.fresh("bytes_same_index")
        return builder.module_builder.labeled(
            label,
            builder.sequence(
                builder.if_only(
                    builder.not_(builder.equal(self.length(first), self.length(second))),
                    builder.module_builder.return_to(label, self.false()),
                ),
                self.loop(
                    label + "_loop",
                    i,
                    self.length(first),
                    builder.if_only(
                        builder.not_(builder.equal(self.at(first, builder.use(i)), self.at(second, builder.use(i)))),
                        builder.module_builder.return_to(label, self.false()),
                    ),
                ),
                builder.module_builder.return_to(label, self.true()),
            ),
        )

    # --- values ---

    def boxed(self, type_):
        """Whether a value of the mirror type `type_` held by another (a field, a payload, an element) is a box."""
        type_ = data_of(type_)
        return type_[0] == "named" and type_[1] in self.suite.boxed[self.mirror.name]

    def dereference(self, expr, type_):
        """The place of the value `expr` of the mirror type `type_` holds: the pointee of a box, else `expr` itself."""
        return self.builder.call(self.builder.field(expr, "get"), self.builder.tuple()) if self.boxed(type_) else expr

    def union_ref(self, expr, type_, mutable):
        """The union value `expr` (of the mirror type `type_`) as the one borrow type a match reads it through (the
        setup's `_shared_`/`_mutable_` types; a union that drops is matched through a borrow, a copied one as itself).
        """
        return self.builder.module_builder.as_(
            expr, self.lower_use(f"{self.mirror.name}_{'mutable' if mutable else 'shared'}_{data_of(type_)[1]}")
        )

    def value(self, type_, value, held=False):
        """Statements and the expression of the mirror value `value` of the mirror type `type_`; (statements,
        expression). `held`: the value is a field, payload or element of another: of a boxed type, it is boxed
        (`themodel_llvm.box`)."""
        builder, mirror = self.builder, self.mirror
        type_ = data_of(type_)
        if type_[0] == "named":
            statements, value_expr = self._named(type_[1], value)
            if held and self.boxed(type_):
                value_expr = builder.call(
                    builder.lower(builder.field(builder.use("themodel_llvm"), "box")),
                    builder.tuple(
                        self.lower_use("graph_" + mirror.name),
                        self.lower_use(f"{mirror.name}_handle_{type_[1]}"),
                        value_expr,
                    ),
                )
            return statements, value_expr
        if type_[0] in ("int", "bool", "float"):
            return [], self.literal(type_, value)
        if type_[0] in ("vec", "string"):
            statements, name = self.bytes_lit(value.encode() if isinstance(value, str) else value)
            return statements, self.move(name)
        if type_[0] == "list":
            information = list_information(mirror.name, type_[1])
            name = self.fresh("list")
            statements = [builder.let(name, builder.call(self.lower_use(information + "_new"), builder.tuple()))]
            for value_expr in value:
                element_statements, element_expr = self.value(type_[1], value_expr, True)
                statements += element_statements
                statements.append(builder.call(builder.field(builder.use(name), "push"), element_expr))
            return statements, self.move(name)
        if type_[0] == "option":
            information = option_information(mirror.name, type_[1])
            if value is None:
                return [], builder.call(self.lower_use(information + "_none"), builder.tuple())
            statements, value_expr = self.value(type_[1], value.value, True)
            return statements, builder.call(self.lower_use(information + "_some"), value_expr)
        raise ValueError(type_)

    def _named(self, name, value):
        """`value` of the named type `name` (unboxed)."""
        builder, mirror = self.builder, self.mirror
        if name in mirror.records:
            if not isinstance(value, Record) or value.name != name:
                raise ValueError(f"{name} value expected, got {value}")
            fields = dict(mirror.records[name])
            if set(fields) != set(value.fields):
                raise ValueError(f"{name}: fields {sorted(fields)} vs {sorted(value.fields)}")
            statements, parts = [], []
            for field_name, field_type in mirror.records[name]:
                field_statements, field_expr = self.value(field_type, value.fields[field_name], True)
                statements += field_statements
                parts.append(entry(field_name, field_expr))
            if not parts:
                return statements, builder.call(
                    builder.lower(builder.field(builder.use("values"), "zero")),
                    self.lower_use(f"{mirror.name}_type_{name}"),
                )
            return statements, builder.module_builder.as_(
                builder.record(*parts), self.lower_use(f"{mirror.name}_type_{name}")
            )
        variants = dict(mirror.unions[name])
        if not isinstance(value, Variant) or value.union != name:
            raise ValueError(f"{name} variant expected, got {value}")
        payload_type = variants[value.variant]
        statements, payload = (
            ([], builder.tuple()) if payload_type is None else self.value(payload_type, value.payload, True)
        )
        return statements, builder.call(
            builder.lower(builder.field(builder.use("themodel_llvm"), "make")),
            builder.tuple(
                self.lower_use("graph_" + mirror.name),
                self.lower_use(f"{mirror.name}_variant_{name}_{value.variant}"),
                payload,
            ),
        )

    # --- variables ---

    def _call(self, operation, prefix, argument):
        """`operation` (`read`: over the byte vec `argument`'s slice; `write`) of the message `prefix`."""
        builder = self.builder
        if operation == "read":
            argument = builder.call(builder.field(argument, "slice"), builder.tuple())
        return builder.call(
            builder.lower(builder.field(builder.use("inarybay_llvm"), operation)),
            builder.tuple(self.lower_use("codec_" + self.mirror.name), builder.string(prefix), argument),
        )

    def _run(self, operation, prefix, argument):
        """`_call` outside an expected-error `try`: its error reaches the case's catch (`uncaught` records it)."""
        self.uncaught.append((operation, prefix))
        return self._call(operation, prefix, argument)

    def _define(self, var, type_, recipe):
        """`var` is made by `recipe(name)` (statements binding `name`); materialized now."""
        self.recipes[var] = recipe
        self.types[var] = type_
        self.live[var] = None
        self._materialize(var)

    def _materialize(self, var):
        name = self.fresh(var)
        self.statements += self.recipes[var](name)
        self.live[var] = name
        return name

    def use(self, var):
        """The live binding of `var` (made again when a modified copy took it over)."""
        if self.live[var] is None:
            self._materialize(var)
        return self.builder.use(self.live[var])

    def _define_read(self, var, data_name, prefix):
        builder = self.builder

        def recipe(name):
            read_result = self.fresh("read_result")
            return [
                builder.let(read_result, self._run("read", prefix, builder.use(data_name))),
                builder.let(name, builder.field(builder.use(read_result), "value")),
            ]

        self._define(var, inarybay_mirror.root_type(self.mirror, prefix), recipe)

    def _derive(self, new, var, mutate):
        """`new` is `var`'s value changed by `mutate(name)` (statements over the binding `name`): the live binding
        taken over when there is one, else `var` made again."""
        base = self.recipes[var]

        def recipe(name):
            return base(name) + mutate(name)

        self.recipes[new] = recipe
        self.types[new] = self.types[var]
        if self.live[var] is not None:
            name = self.live[var]
            self.live[var] = None
            self.statements += mutate(name)
            self.live[new] = name
        else:
            self.live[new] = None
            self._materialize(new)

    def _check(self, condition):
        self.statements.append(self.suite.check(condition, next(self.checks)))

    # --- paths ---

    def start(self, var):
        """The expression and mirror type of the variable `var`: a value (its live binding) or bytes (a `vec`)."""
        if var in self.recipes:
            return self.use(var), self.types[var]
        return self.builder.use(self.data[var]), ("vec",)

    def path(self, expr, type_, path, default, mutable=False):
        """The expression and type at `path` from `expr` of the mirror type `type_`, and the wrappers (functions over an
        inner expression) of the matches on the way (a variant's payload, an option's value), each yielding
        `default` on the other arms. A union or option is matched through its borrow type (`mutable`: the mutable one,
        for a path a change goes through), a boxed value reached through its box (`dereference`)."""
        builder, mirror = self.builder, self.mirror
        wraps = []
        for step in path:
            type_ = data_of(type_)
            if step == "len":
                expr, type_ = self.length(expr), ("usize",)
            elif step == "some":
                information, match_binding = option_information(mirror.name, type_[1]), self.fresh("some")
                ref = self.lower_use(information + ("_mut" if mutable else "_ref"))
                wraps.append(
                    lambda inner, matched=expr, match_binding=match_binding, ref=ref: builder.match_of(
                        builder.module_builder.as_(matched, ref),
                        match_binding,
                        None,
                        entry("some", inner),
                        entry("none", default),
                    )
                )
                expr, type_ = builder.use(match_binding), type_[1]
            elif isinstance(step, int):
                expr, type_ = self.at(expr, self.usize(step)), ("int", False, 8) if type_[0] == "vec" else type_[1]
            elif isinstance(step, tuple) and step[0] == "variant":
                match_binding, base = self.fresh("variant_payload"), self.union_ref(expr, type_, mutable)
                wraps.append(
                    lambda inner, matched=base, match_binding=match_binding, variant_name=step[1]: builder.match_of(
                        matched, match_binding, default, entry(variant_name, inner)
                    )
                )
                expr, type_ = builder.use(match_binding), dict(mirror.unions[type_[1]])[step[1]]
            else:
                expr, type_ = builder.field(expr, step), dict(mirror.records[type_[1]])[step]
            if type_ is not None:
                expr = self.dereference(expr, type_)
        return expr, None if type_ is None else data_of(type_), wraps

    def wrap(self, wraps, inner):
        for wrapper in reversed(wraps):
            inner = wrapper(inner)
        return inner

    def condition(self, expr, type_, expected):
        """Whether `expr` of the mirror type `type_` is `expected` (a Python value as inarybay_check.Case.check takes);
        statements a comparison needs first go to the case."""
        builder = self.builder
        if type_[0] == "option":
            if expected is not None:
                raise ValueError("an option's value is checked through the `some` step")
            information, match_binding = option_information(self.mirror.name, type_[1]), self.fresh("option")
            return builder.match_of(
                builder.module_builder.as_(expr, self.lower_use(information + "_ref")),
                match_binding,
                None,
                entry("some", self.false()),
                entry("none", self.true()),
            )
        if type_[0] in ("vec", "string"):
            statements, literal_name = self.bytes_lit(expected.encode() if isinstance(expected, str) else expected)
            self.statements += statements
            return self.bytes_same(expr, builder.use(literal_name))
        if type_[0] == "int" and expected >= 1 << 63:
            high, low = expected >> 32, expected & 0xFFFFFFFF
            return self.and_(
                builder.equal(
                    builder.module_builder.operator_ushr(expr, self.literal(type_, 32)), self.literal(type_, high)
                ),
                builder.equal(
                    builder.module_builder.operator_and(expr, self.literal(type_, 0xFFFFFFFF)), self.literal(type_, low)
                ),
            )
        return builder.equal(expr, self.literal(type_, expected))

    # --- the crate's assertions ---

    def read(self, var, data, prefix=""):
        statements, source = self.bytes_lit(data)
        self.statements += statements
        self.data[var + "__source"] = source
        self._define_read(var, source, prefix)

    def round_trip(self, var, data, prefix=""):
        """`read`, then the value written again is `data`."""
        self.read(var, data, prefix)
        self._written_back(var, self.data[var + "__source"], prefix)

    def _written_back(self, var, source, prefix):
        """The value `var` written by `prefix` is the bytes bound as `source`."""
        builder = self.builder
        out = self.fresh("round_trip")
        self.statements.append(builder.let(out, self._run("write", prefix, self.use(var))))
        self._check(self.bytes_same(builder.use(out), builder.use(source)))

    def check(self, var, path, expected):
        expr, type_, wraps = self.path(*self.start(var), path, self.false())
        self._check(self.wrap(wraps, self.condition(expr, type_, expected)))

    def check_variant(self, var, path, expected):
        """The value at `path` is a union value of the variant `expected`."""
        builder = self.builder
        expr, type_, wraps = self.path(*self.start(var), path, self.false())
        match_binding = self.fresh("variant_name")
        base = self.union_ref(expr, type_, False)
        self._check(self.wrap(wraps, builder.match_of(base, match_binding, self.false(), entry(expected, self.true()))))

    def write(self, var, value, prefix=""):
        """`var` is the bytes the mirror value `value` writes (bound first: the writer lends it)."""
        statements, value_expr = self.value(inarybay_mirror.root_type(self.mirror, prefix), value)
        name = self.fresh("written_value")
        self.statements += statements + [self.builder.let(name, value_expr)]
        self._bind_written(var, prefix, self.builder.use(name))

    def _bind_written(self, var, prefix, value_expr):
        name = self.fresh(var)
        self.statements.append(self.builder.let(name, self._run("write", prefix, value_expr)))
        self.data[var] = name

    def write_binding(self, out, var, prefix=""):
        self._bind_written(out, prefix, self.use(var))

    def read_binding(self, var, data_var, prefix=""):
        self._define_read(var, self.data[data_var], prefix)

    def modify(self, new, var, field, value):
        self.modify_path(new, var, [field], value)

    def modify_path(self, new, var, path, value):
        """`new` is `var` with the record field at `path` set to the mirror value `value`."""
        self.update(new, var, path, self.to(value))

    def check_bytes(self, var, index, expected):
        builder = self.builder
        self._check(
            builder.equal(
                self.at(builder.use(self.data[var]), self.usize(index)), self.literal(("int", False, 8), expected)
            )
        )

    def bytes_equal(self, var, data):
        statements, literal_name = self.bytes_lit(data)
        self.statements += statements
        self._check(self.bytes_same(self.builder.use(self.data[var]), self.builder.use(literal_name)))

    def _fails(self, operation, prefix, argument_statements, argument, kind, node, offset):
        """Running `operation` over `argument` (made by `argument_statements`, inside the try) throws the error of
        `kind` at the node `node`, read at `offset` (None: a write error, its offset `none`). The body and the catch are
        sequences (neither yields a value)."""
        builder = self.builder
        error_binding, kind_binding, offset_binding = (
            self.fresh("error"),
            self.fresh("error_kind"),
            self.fresh("error_offset"),
        )
        if offset is None:
            offset_check = builder.match_of(
                builder.field(builder.use(error_binding), "offset"),
                offset_binding,
                None,
                entry("some", self.false()),
                entry("none", self.true()),
            )
        else:
            offset_check = builder.match_of(
                builder.field(builder.use(error_binding), "offset"),
                offset_binding,
                None,
                entry("some", builder.equal(builder.use(offset_binding), self.usize(offset))),
                entry("none", self.false()),
            )
        matches = self.and_(
            builder.match_of(
                builder.field(builder.use(error_binding), "kind"), kind_binding, self.false(), entry(kind, self.true())
            ),
            self.and_(
                builder.equal(
                    builder.call(
                        builder.lower(builder.field(builder.use("libc"), "strcmp")),
                        builder.tuple(builder.field(builder.use(error_binding), "node"), self.suite.c_string(node)),
                    ),
                    builder.module_builder.as_(builder.number(0), self.lower_use("type_i32")),
                ),
                offset_check,
            ),
        )
        index = next(self.checks)
        self.statements.append(
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    *argument_statements,
                    builder.let(self.fresh("failing"), self._call(operation, prefix, argument)),
                    self.suite.check(self.false(), index),
                ),
                (error_binding, self.lower_use("type_error"), builder.sequence(self.suite.check(matches, index))),
                None,
            )
        )

    def write_error(self, value, kind, node, prefix=""):
        statements, value_expr = self.value(inarybay_mirror.root_type(self.mirror, prefix), value)
        name = self.fresh("written_value")
        self._fails(
            "write", prefix, statements + [self.builder.let(name, value_expr)], self.builder.use(name), kind, node, None
        )

    def write_binding_error(self, var, kind, node, prefix=""):
        self._fails("write", prefix, [], self.use(var), kind, node, None)

    def read_error(self, data, kind, node, offset, prefix=""):
        statements, literal_name = self.bytes_lit(data)
        self._fails("read", prefix, statements, self.builder.use(literal_name), kind, node, offset)

    # --- the network tests' checks ---

    def bytes_of(self, var, data):
        """`var` is the bytes `data`."""
        statements, literal_name = self.bytes_lit(data)
        self.statements += statements
        self.data[var] = literal_name
        self.python_bytes[var] = bytes(data)

    def layer(self, var, data_var, prefix):
        """`var` read by the layer `prefix` from the bytes `data_var`, which it writes again."""
        self.read_binding(var, data_var, prefix)
        self._written_back(var, self.data[data_var], prefix)

    def part(self, new, var, path):
        """`new` is a copy of the bytes at `path` of `var`."""
        expr, type_, wraps = self.path(*self.start(var), path, self.builder.sequence())
        if wraps or type_[0] not in ("vec", "string"):
            raise ValueError("part: a byte field reached without matches")
        statements, name = self.bytes_copy(expr)
        self.statements += statements
        self.data[new] = name

    def wrap_bytes(self, new, var, path, inner):
        """`new` is `var` with the bytes at `path` replaced by a copy of the bytes `inner`."""
        builder = self.builder

        def leaf(place, type_):
            statements, name = self.bytes_copy(builder.use(self.data[inner]))
            return statements + [builder.module_builder.set(place, self.move(name))]

        self.update(new, var, path, leaf)

    def update(self, new, var, path, leaf):
        """`new` is `var` with the value at `path` changed by `leaf(place, type)` (statements over the place)."""
        builder = self.builder

        def mutate(name):
            place, type_, wraps = self.path(builder.use(name), self.types[var], path, builder.sequence(), True)
            return [self.wrap(wraps, builder.sequence(*leaf(place, type_)))]

        self._derive(new, var, mutate)

    def to(self, value):
        """An `update` leaf: the place set to the mirror value."""

        def leaf(place, type_):
            statements, value_expr = self.value(type_, value)
            return statements + [self.builder.module_builder.set(place, value_expr)]

        return leaf

    def append(self, values):
        """An `update` leaf: the mirror values pushed onto the list."""

        def leaf(place, type_):
            element_type = ("int", False, 8) if type_[0] == "vec" else type_[1]
            out = []
            for element_value in values:
                statements, element_expr = self.value(element_type, element_value, True)
                out += statements
                out.append(self.builder.call(self.builder.field(place, "push"), element_expr))
            return out

        return leaf

    def same(self, first, second):
        """The byte variables `first` and `second` hold the same bytes."""
        self._check(self.bytes_same(self.builder.use(self.data[first]), self.builder.use(self.data[second])))

    def same_after_read(self, out, var, prefix=""):
        """The value read back from the bytes `out` (written from `var`) writes `out` again."""
        back = var + "_back"
        self.read_binding(back, out, prefix)
        self.write_binding(back + "_out", back, prefix)
        self.same(back + "_out", out)

    def list_(self, var, path, values):
        self.check(var, path + ["len"], len(values))
        for i, element in enumerate(values):
            self.check(var, path + [i], element)

    def ints(self, var, path, field, expected):
        self.check(var, path + ["len"], len(expected))
        for i, expected_element in enumerate(expected):
            self.check(var, path + [i, field], expected_element)

    def _search(self, var, path, found, missing):
        """A block over the list at `path`: `found(element, type)` yields the statements for each element (returning
        to the block's label ends the search), `missing` the block's value after them."""
        builder = self.builder
        list_expr, list_type, wraps = self.path(*self.start(var), path, self.false())
        label, i = self.fresh("search_exit"), self.fresh("search_index")
        element_type = data_of(list_type[1])
        block = builder.module_builder.labeled(
            label,
            builder.sequence(
                self.loop(
                    label + "_loop",
                    i,
                    self.length(list_expr),
                    *found(self.at(list_expr, builder.use(i)), element_type, label),
                ),
                builder.module_builder.return_to(label, missing),
            ),
        )
        return self.wrap(wraps, block)

    def find(self, var, path, variant, sub, expected):
        """The value at `sub` in the payload of the first element of the list at `path` that is the variant
        `variant` is `expected` (None: no element is)."""
        builder = self.builder

        def found(element, element_type, label):
            match_binding, base = self.fresh("search_payload"), self.union_ref(element, element_type, False)
            if expected is None:
                return [
                    builder.match_of(
                        base,
                        match_binding,
                        builder.sequence(),
                        entry(variant, builder.module_builder.return_to(label, self.false())),
                    )
                ]
            payload_type = dict(self.mirror.unions[element_type[1]])[variant]
            expr, type_, wraps = self.path(
                self.dereference(builder.use(match_binding), payload_type), payload_type, sub, self.false()
            )
            inner = self.wrap(wraps, self.condition(expr, type_, expected))
            return [
                builder.match_of(
                    base,
                    match_binding,
                    builder.sequence(),
                    entry(variant, builder.module_builder.return_to(label, inner)),
                )
            ]

        self._check(self._search(var, path, found, self.true() if expected is None else self.false()))

    def contains(self, var, path, variant, value, expected):
        """Whether the list payload of the first `variant` element of the list at `path` contains the int `value`:
        `expected` True, False, or None when no element is that variant."""
        builder = self.builder

        def found(element, element_type, label):
            match_binding, j = self.fresh("contains_payload"), self.fresh("contains_index")
            payload_type = data_of(dict(self.mirror.unions[element_type[1]])[variant])
            inner = builder.sequence(
                self.loop(
                    label + "_inner",
                    j,
                    self.length(builder.use(match_binding)),
                    builder.if_only(
                        builder.equal(
                            self.at(builder.use(match_binding), builder.use(j)), self.literal(payload_type[1], value)
                        ),
                        builder.module_builder.return_to(label, self.literal(("bool",), expected is True)),
                    ),
                ),
                builder.module_builder.return_to(label, self.literal(("bool",), expected is False)),
            )
            return [
                builder.match_of(
                    self.union_ref(element, element_type, False),
                    match_binding,
                    builder.sequence(),
                    entry(variant, inner),
                )
            ]

        self._check(self._search(var, path, found, self.literal(("bool",), expected is None)))

    def plaintext_handshake(self, out, var):
        """`out` is the plaintext handshake layer of the record stream `var` (the crate's
        `captures::plaintext_handshake`): handshake fragments up to the first ChangeCipherSpec."""
        builder = self.builder
        records = builder.field(self.use(var), "records")
        name, label, i = self.fresh(out), self.fresh("handshake_exit"), self.fresh("handshake_index")
        u8 = ("int", False, 8)
        record = self.at(records, builder.use(i))
        self.statements += [
            builder.let(name, self.bytes_new()),
            self.loop(
                label,
                i,
                self.length(records),
                builder.if_only(
                    builder.equal(builder.field(record, "content_type"), self.literal(u8, 20)),
                    builder.module_builder.return_label(label),
                ),
                builder.if_only(
                    builder.equal(builder.field(record, "content_type"), self.literal(u8, 22)),
                    builder.call(
                        builder.field(builder.use(name), "extend"),
                        builder.call(builder.field(builder.field(record, "fragment"), "slice"), builder.tuple()),
                    ),
                ),
            ),
        ]
        self.data[out] = name

    # --- the case's statement ---

    def statement(self):
        """The case's statement: a `try` failing the case on an error, unless every codec call is inside an
        expected-error `try` (then the catch could never run)."""
        builder = self.builder
        if not self.uncaught:
            return builder.sequence(*self.statements)
        return builder.module_builder.try_catch_finally(
            builder.sequence(*self.statements),
            (self.fresh("error"), self.lower_use("type_error"), builder.sequence(self.suite.check(self.false(), None))),
            None,
        )


def check_labels(suite, spec):
    """The cases the scripts made are exactly the registered apps' (inarybay_llvm_cases.Suite `spec`)."""
    made = sorted(test_case.label for test_case in suite.cases)
    if made != sorted(spec.labels):
        raise ValueError(f"the cases made {made} differ from the labels registered {sorted(spec.labels)}")


def shared(test_case, mirror, label):
    """A case over the mirror `mirror` sharing `test_case`'s statements, bindings and checks."""
    shared_case = Case(test_case.suite, mirror, label)
    shared_case.statements, shared_case.recipes, shared_case.types, shared_case.live, shared_case.data = (
        test_case.statements,
        test_case.recipes,
        test_case.types,
        test_case.live,
        test_case.data,
    )
    shared_case.python_bytes, shared_case.checks, shared_case.uncaught = (
        test_case.python_bytes,
        test_case.checks,
        test_case.uncaught,
    )
    return shared_case


def dns_name_offset(message, path):
    """The offset in the DNS message `message` (dns_full) of the name at `path`: a question's `name`, or a record's
    `name` or its `data` payload (a name: Cname, Ns)."""
    offset = 12
    counts = [int.from_bytes(message[4 + 2 * i : 6 + 2 * i], "big") for i in range(4)]

    def skip_name(at):
        while True:
            byte = message[at]
            if byte & 0xC0 == 0xC0:
                return at + 2
            at += 1
            if byte == 0:
                return at
            at += byte

    for section, count in zip(["questions", "answers", "authority", "additional"], counts):
        for i in range(count):
            name_at = offset
            offset = skip_name(offset)
            if section == "questions":
                data_at, offset = None, offset + 4
            else:
                rdlength = int.from_bytes(message[offset + 8 : offset + 10], "big")
                data_at, offset = offset + 10, offset + 10 + rdlength
            if path[:2] == [section, i]:
                if path[2:] == ["name"]:
                    return name_at
                if len(path) == 4 and path[2] == "data" and path[3][0] == "variant":
                    return data_at
    raise ValueError(path)


class Checks:
    """The network tests' checks (inarybay_network_test.Checks) over llvm cases: each forwards to the Case's
    method; `find`'s and `contains`'s log labels are only the dynamic target's; `dns_name` walks the name in the
    message's bytes at build time, checking each label in place and, at a compression pointer, the pointer's offset
    and then the name the `dns_name` case `name_case` reads from the message there (the crate's `dns_name_string`)."""

    def bytes_of(self, test_case, var, data):
        test_case.bytes_of(var, data)

    def layer(self, test_case, var, data_var, prefix):
        test_case.layer(var, data_var, prefix)

    def part(self, test_case, new, var, path):
        test_case.part(new, var, path)

    def wrap(self, test_case, new, var, path, inner):
        test_case.wrap_bytes(new, var, path, inner)

    def update(self, test_case, new, var, path, leaf):
        test_case.update(new, var, path, leaf)

    def to(self, test_case, value):
        return test_case.to(value)

    def append(self, test_case, values):
        return test_case.append(values)

    def same(self, test_case, first, second):
        test_case.same(first, second)

    def same_after_read(self, test_case, out, var, prefix=""):
        test_case.same_after_read(out, var, prefix)

    def variant(self, test_case, var, path, expected):
        test_case.check_variant(var, path, expected)

    def list_(self, test_case, var, path, values):
        test_case.list_(var, path, values)

    def ints(self, test_case, var, path, field, expected):
        test_case.ints(var, path, field, expected)

    def round_trip(self, test_case, var, data):
        test_case.round_trip(var, data)

    def read_error(self, test_case, data, kind, node, offset):
        test_case.read_error(data, kind, node, offset)

    def find(self, test_case, var, path, variant, sub, label, expected):
        test_case.find(var, path, variant, sub, expected)

    def contains(self, test_case, var, path, variant, value, label, expected):
        test_case.contains(var, path, variant, value, expected)

    def selected(self, test_case, var, path, value):
        test_case.find(var, path, "SelectedVersion", [], value)

    def plaintext_handshake(self, test_case, out, var):
        test_case.plaintext_handshake(out, var)

    def shared(self, test_case, mirror, label):
        return shared(test_case, mirror, label)

    def dns_name(self, test_case, name_case, message, var, path, expected):
        data = test_case.python_bytes[message]
        offset = dns_name_offset(data, path)
        labels = []
        while True:
            byte = data[offset]
            if byte & 0xC0 == 0xC0:
                pointer = ((byte & 0x3F) << 8) | data[offset + 1]
                test_case.check(var, path + [("variant", "Pointer")], pointer)
                test_case, var, path, offset = name_case, name_case.fresh("dns_name"), [], pointer
                test_case.read(var, data[pointer:])
            elif byte == 0:
                test_case.check_variant(var, path + [("variant", "Labels")], "End")
                break
            else:
                text = data[offset + 1 : offset + 1 + byte].decode()
                labels.append(text)
                part = path + [("variant", "Labels"), ("variant", "Part")]
                test_case.check(var, part + ["text"], text)
                path, offset = part + ["next"], offset + 1 + byte
        if ".".join(labels) != expected:
            raise ValueError(f"{path}: {'.'.join(labels)} is not {expected}")
