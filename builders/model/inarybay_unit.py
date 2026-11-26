"""inarybay-unit-<case>.atz: the inarybay crate's unit tests (src/tests.rs), each a schema built directly over
inarybay.atz. A misuse case panics while its schema is built or validated (the crate's `should_panic` cases:
tests/model/inarybay-unit-<case>.att expect the build to fail); `ok` builds the crate's passing cases and their
codecs (validated and generated). The crate's `type_normalization` (Rust type text) has no counterpart: types are
the model's."""

from ..source_builder import entry
from ..target_builder import set_function
from . import inarybay, inarybay_dynamic, themodel, themodel_dynamic

FAILING = [
    "type_mismatch",
    "constraint_mismatch",
    "unresolved_output",
    "cross_array_boundary",
    "unconnected_field",
    "overlapping_range",
    "value_escapes_one_variant",
    "default_tag_unconsumed",
    "parameter_outside_procedure",
    "procedure_captures_outer_value",
]


class SchemaStatements:
    """Direct schema statements: `inarybay_call(name, **fields)` binds a fresh name to an inarybay.atz call."""

    def __init__(self, builder, top):
        self.builder = builder
        self.top = top
        self.count = 0

    def inarybay_call(self, function_name, *arguments, **fields):
        builder = self.builder
        function = builder.field(builder.use("inarybay"), function_name)
        if fields:
            return builder.call(
                function,
                builder.record(*[entry(field_name, field_value) for field_name, field_value in fields.items()]),
            )
        return builder.call(function, arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def let(self, expr):
        self.count += 1
        name = f"statement_{self.count}"
        self.top.append(self.builder.let(name, expr))
        return self.builder.use(name)

    def do(self, expr):
        self.top.append(expr)

    def model(self, records, unions=()):
        """Declares the records (name, [(field, ref)]) and unions (name, [(variant, ref or None)]); binds
        `handle_<name>`, `field_<name>_<field>`, `variant_<name>_<variant>`."""
        builder = self.builder

        def themodel_field(*keys):
            return builder.field(builder.use("themodel"), *keys)

        self.do(builder.let("model", builder.call(themodel_field("model", "new"), builder.tuple())))
        for name, _ in list(records) + list(unions):
            self.do(
                builder.let(
                    "handle_" + name,
                    builder.call_method(
                        builder.use("model"),
                        "declare",
                        builder.record(entry("name", builder.string(name)), entry("description", builder.string(""))),
                    ),
                )
            )
        for name, fields in records:
            self.do(builder.call_method(builder.use("handle_" + name), "struct", builder.tuple()))
            for field_name, ref in fields:
                self.do(
                    builder.let(
                        f"field_{name}_{field_name}",
                        builder.call_method(
                            builder.use("handle_" + name),
                            "field",
                            builder.record(
                                entry("name", builder.string(field_name)),
                                entry("description", builder.string("")),
                                entry("type", ref),
                            ),
                        ),
                    )
                )
        option_ref = builder.call(builder.module_builder.types_option(), themodel_field("ref", "type"))
        for name, variants in unions:
            self.do(builder.call_method(builder.use("handle_" + name), "union", builder.tuple()))
            for variant_name, ref in variants:
                payload = (
                    builder.call_method(option_ref, "none", builder.tuple())
                    if ref is None
                    else builder.call_method(option_ref, "some", ref)
                )
                self.do(
                    builder.let(
                        f"variant_{name}_{variant_name}",
                        builder.call_method(
                            builder.use("handle_" + name),
                            "variant",
                            builder.record(
                                entry("name", builder.string(variant_name)),
                                entry("description", builder.string("")),
                                entry("payload", payload),
                            ),
                        ),
                    )
                )
        self.do(builder.call_method(builder.use("model"), "finish", builder.tuple()))

    def ref(self, name, *arguments):
        builder = self.builder
        constructor = builder.field(builder.use("themodel"), "ref", name)
        return builder.call(constructor, arguments[0] if arguments else builder.tuple())

    def u8(self):
        builder = self.builder
        return self.ref(
            "int", builder.record(entry("signed", builder.boolean(False)), entry("bits", builder.int_of(8)))
        )

    def scope(self, schema):
        builder = self.builder
        return self.let(
            self.inarybay_call(
                "scope",
                schema=schema,
                id=builder.string("root"),
                prefix=builder.string(""),
                read=builder.boolean(True),
                write=builder.boolean(True),
            )
        )

    def int(self, scope, id_, signed=False, big=False):
        builder = self.builder
        return self.let(
            self.inarybay_call(
                "int", scope=scope, id=builder.string(id_), big=builder.boolean(big), signed=builder.boolean(signed)
            )
        )

    def range_port(self, scope, id_, byte_count):
        builder = self.builder
        return self.inarybay_call(
            "range_port",
            self.let(
                self.inarybay_call("fixed_range", scope=scope, id=builder.string(id_), bytes=builder.int_of(byte_count))
            ),
        )

    def connect(self, output, input_):
        self.do(self.inarybay_call("connect", output, input_))

    def object_(self, scope, id_, type_name):
        return self.let(
            self.inarybay_call(
                "object", scope=scope, id=self.builder.string(id_), type=self.builder.use("handle_" + type_name)
            )
        )

    def field(self, object_, type_name, field):
        return self.inarybay_call(
            "field", obj=self.builder.field(object_, "node"), field=self.builder.use(f"field_{type_name}_{field}")
        )


def _case(builder, statements, case):
    """The statements of a case, its schema bound as `schema`."""
    field = builder.field
    statements.do(builder.let("schema", statements.inarybay_call("schema", builder.tuple())))
    schema = builder.use("schema")
    if case == "type_mismatch":
        statements.model([("T1", [("f", statements.u8())])])
        scope = statements.scope(schema)
        int_a = statements.int(scope, "a")
        statements.connect(statements.range_port(scope, "range0", 1), field(int_a, "input"))
        int_b = statements.int(scope, "b")
        statements.connect(statements.range_port(scope, "range1", 2), field(int_b, "input"))
        object_ = statements.object_(scope, "obj", "T1")
        field_port = statements.let(statements.field(object_, "T1", "f"))
        statements.connect(field(int_a, "output"), field_port)
        statements.connect(field(int_b, "output"), field_port)
    elif case == "constraint_mismatch":
        statements.model([])
        scope = statements.scope(schema)
        dynamic_bytes = statements.let(
            statements.inarybay_call("dynamic_bytes", scope=scope, id=builder.string("bytes"))
        )
        statements.connect(statements.range_port(scope, "range0", 1), field(dynamic_bytes, "len"))
    elif case == "unresolved_output":
        statements.model([("T1", [("f", statements.u8())])])
        scope = statements.scope(schema)
        int_a = statements.int(scope, "a")
        object_ = statements.object_(scope, "obj", "T1")
        statements.connect(field(int_a, "output"), statements.field(object_, "T1", "f"))
    elif case == "cross_array_boundary":
        statements.model([("Elem", [("f", statements.u8())])])
        scope = statements.scope(schema)
        length = statements.int(scope, "len")
        statements.connect(statements.range_port(scope, "range0", 1), field(length, "input"))
        array = statements.let(statements.inarybay_call("dynamic_array", scope=scope, id=builder.string("arr")))
        statements.connect(field(length, "output"), field(array, "len"))
        object_ = statements.object_(field(array, "element"), "obj", "Elem")
        statements.connect(field(length, "output"), statements.field(object_, "Elem", "f"))
    elif case == "unconnected_field":
        statements.model([("T1", [("f", statements.u8())])])
        scope = statements.scope(schema)
        object_ = statements.object_(scope, "obj", "T1")
        statements.let(statements.field(object_, "T1", "f"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
        statements.do(statements.inarybay_call("validate_schema", schema))
    elif case == "overlapping_range":
        statements.model([("T1", [("f", statements.ref("bytes")), ("g", statements.ref("bytes"))])])
        scope = statements.scope(schema)
        fixed_range = statements.let(
            statements.inarybay_call("fixed_range", scope=scope, id=builder.string("range0"), bytes=builder.int_of(1))
        )
        object_ = statements.object_(scope, "obj", "T1")
        statements.connect(statements.inarybay_call("range_port", fixed_range), statements.field(object_, "T1", "f"))
        statements.connect(statements.inarybay_call("range_port", fixed_range), statements.field(object_, "T1", "g"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
        statements.do(statements.inarybay_call("validate_schema", schema))
    elif case in ("value_escapes_one_variant", "value_provided_in_every_variant"):
        every = case == "value_provided_in_every_variant"
        records = [
            ("A", []),
            ("B", []),
            ("T1", [("e", statements.ref("named", builder.use("handle_E"))), ("inner", statements.u8())]),
        ]
        statements.model(
            records,
            [
                (
                    "E",
                    [
                        ("A", statements.ref("named", builder.use("handle_A"))),
                        ("B", statements.ref("named", builder.use("handle_B"))),
                    ],
                )
            ],
        )
        scope = statements.scope(schema)
        tag = statements.int(scope, "tag")
        statements.connect(statements.range_port(scope, "range0", 1), field(tag, "input"))
        enum_ = statements.let(
            statements.inarybay_call("enum_", scope=scope, id=builder.string("e"), type=builder.use("handle_E"))
        )
        statements.connect(field(tag, "output"), field(enum_, "tag"))
        object_ = statements.object_(scope, "obj", "T1")
        inner_field = statements.let(statements.field(object_, "T1", "inner"))
        for i, (variant_id, variant_name) in enumerate([("var_a", "A"), ("var_b", "B")]):
            variant = statements.let(
                statements.inarybay_call(
                    "variant",
                    enum_=field(enum_, "node"),
                    id=builder.string(variant_id),
                    variant=builder.use(f"variant_E_{variant_name}"),
                    tag=statements.inarybay_call(
                        "tag_int", builder.module_builder.as_(builder.number(i), builder.module_builder.types_long())
                    ),
                )
            )
            variant_object = statements.object_(
                variant, f"{variant_id}_obj" if every else f"{variant_name.lower()}_obj", variant_name
            )
            statements.do(statements.inarybay_call("root", scope=variant, port=field(variant_object, "output")))
            if every or variant_name == "A":
                inner = statements.int(variant, f"{variant_id}_inner" if every else "inner")
                statements.connect(
                    statements.range_port(variant, f"{variant_id}_range" if every else "range1", 1),
                    field(inner, "input"),
                )
                statements.connect(field(inner, "output"), inner_field)
        statements.connect(field(enum_, "output"), statements.field(object_, "T1", "e"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
        statements.do(statements.inarybay_call("validate_schema", schema))
    elif case == "default_tag_unconsumed":
        statements.model(
            [("D", []), ("T1", [("e", statements.ref("named", builder.use("handle_E")))])],
            [("E", [("D", statements.ref("named", builder.use("handle_D")))])],
        )
        scope = statements.scope(schema)
        tag = statements.int(scope, "tag")
        statements.connect(statements.range_port(scope, "range0", 1), field(tag, "input"))
        enum_ = statements.let(
            statements.inarybay_call("enum_", scope=scope, id=builder.string("e"), type=builder.use("handle_E"))
        )
        statements.connect(field(tag, "output"), field(enum_, "tag"))
        default = statements.let(
            statements.inarybay_call(
                "default", enum_=field(enum_, "node"), id=builder.string("var_d"), variant=builder.use("variant_E_D")
            )
        )
        default_object = statements.object_(field(default, "scope"), "d_obj", "D")
        statements.do(
            statements.inarybay_call("root", scope=field(default, "scope"), port=field(default_object, "output"))
        )
        object_ = statements.object_(scope, "obj", "T1")
        statements.connect(field(enum_, "output"), statements.field(object_, "T1", "e"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
        statements.do(statements.inarybay_call("validate_schema", schema))
    elif case == "parameter_outside_procedure":
        statements.model([])
        scope = statements.scope(schema)
        statements.let(statements.inarybay_call("param", scope=scope, name=builder.string("x"), type=statements.u8()))
    elif case == "procedure_captures_outer_value":
        statements.model([("P", [("f", statements.u8())])])
        procedure = statements.let(statements.inarybay_call("procedure", schema=schema, id=builder.string("p")))
        scope = statements.scope(schema)
        value = statements.int(scope, "v")
        statements.connect(statements.range_port(scope, "range0", 1), field(value, "input"))
        object_ = statements.object_(procedure, "obj", "P")
        statements.connect(field(value, "output"), statements.field(object_, "P", "f"))
    elif case == "generates":
        statements.model(
            [
                (
                    "T1",
                    [
                        (
                            "f",
                            statements.ref(
                                "int",
                                builder.record(
                                    entry("signed", builder.boolean(True)), entry("bits", builder.int_of(16))
                                ),
                            ),
                        )
                    ],
                )
            ]
        )
        scope = statements.scope(schema)
        int_a = statements.int(scope, "a", signed=True, big=True)
        statements.connect(statements.range_port(scope, "range0", 2), field(int_a, "input"))
        object_ = statements.object_(scope, "obj", "T1")
        statements.connect(field(int_a, "output"), statements.field(object_, "T1", "f"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
    elif case == "context_port_reads_across_array_boundary":
        u16 = statements.ref(
            "int", builder.record(entry("signed", builder.boolean(False)), entry("bits", builder.int_of(16)))
        )
        statements.model([("T1", [("arr", statements.ref("list", u16))])])
        scope = statements.scope(schema)
        length = statements.int(scope, "len")
        statements.connect(statements.range_port(scope, "range0", 1), field(length, "input"))
        array = statements.let(statements.inarybay_call("dynamic_array", scope=scope, id=builder.string("arr")))
        statements.connect(field(length, "output"), field(array, "len"))
        element = field(array, "element")
        element_int = statements.int(element, "elem")
        statements.connect(statements.range_port(element, "range1", 1), field(element_int, "input"))
        custom = statements.let(
            statements.inarybay_call(
                "custom",
                scope=element,
                id=builder.string("scaled"),
                type=u16,
                read=builder.use("scaled_read"),
                write=builder.use("scaled_write"),
            )
        )
        statements.connect(
            field(element_int, "output"),
            statements.inarybay_call("input", node=field(custom, "node"), name=builder.string("v")),
        )
        statements.connect(
            field(length, "output"),
            statements.inarybay_call("context", node=field(custom, "node"), name=builder.string("k")),
        )
        statements.do(statements.inarybay_call("root", scope=element, port=field(custom, "output")))
        object_ = statements.object_(scope, "obj", "T1")
        statements.connect(field(array, "output"), statements.field(object_, "T1", "arr"))
        statements.do(statements.inarybay_call("root", scope=scope, port=field(object_, "output")))
    else:
        raise ValueError(case)


PASSING = ["generates", "value_provided_in_every_variant", "context_port_reads_across_array_boundary"]


def _scaled_functions(builder, top):
    """The context case's conversion: the element times the outer length, and back."""
    ubyte = builder.module_builder.builtin("types", "ubyte")
    ushort = builder.module_builder.builtin("types", "ushort")
    context_type = builder.field(builder.use("inarybay_dynamic"), "node_context", "type")
    top += [builder.let("definer", builder.define()), builder.option_type_let()]

    def argument_field(*keys):
        return builder.field(builder.use("arg"), *keys)

    set_function(
        builder,
        top,
        "inarybay_unit",
        "scaled_read",
        builder.record(entry("node_context", context_type), entry("inputs", ubyte), entry("context", ubyte)),
        ushort,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_mul(
                    builder.call_method(argument_field("inputs"), "wrap", ushort),
                    builder.call_method(argument_field("context"), "wrap", ushort),
                )
            )
        ),
    )
    set_function(
        builder,
        top,
        "inarybay_unit",
        "scaled_write",
        builder.record(entry("node_context", context_type), entry("value", ushort), entry("context", ubyte)),
        ubyte,
        builder.sequence(
            builder.return_(
                builder.call_method(
                    builder.module_builder.operator_div(
                        argument_field("value"), builder.call_method(argument_field("context"), "wrap", ushort)
                    ),
                    "wrap",
                    ubyte,
                )
            )
        ),
    )
    top.append(builder.finish(builder.use("definer")))


def module(builder, case):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
    ]
    if case != "ok":
        _case(builder, SchemaStatements(builder, top), case)
        return top
    top += [
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
    ]
    _scaled_functions(builder, top)
    for name in PASSING:
        block = []
        _case(builder, SchemaStatements(builder, block), name)
        block += [
            builder.call(builder.field(builder.use("inarybay"), "validate_schema"), builder.use("schema")),
            builder.let(
                "codec",
                builder.call(
                    builder.field(builder.use("inarybay_dynamic"), "build"),
                    builder.record(
                        entry("schema", builder.use("schema")),
                        entry(
                            "graph",
                            builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use("model")),
                        ),
                    ),
                ),
            ),
            builder.call(builder.module_builder.log(), builder.string(name + ": generated")),
        ]
        top.append(builder.sequence(*block))
    return top
