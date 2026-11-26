"""meta.atz: the json-like `value_type` union carried in code metadata."""

FILE = "meta.atz"

VARIANTS = ["str", "int", "float", "bool", "list", "map"]


def _value_type(builder):
    return builder.field(builder.use("value_union"), "type")


def module(builder):
    top = []
    top.append(builder.let("definer", builder.define()))
    top.append(builder.let("value_union", builder.call_method_no_argument(builder.use("definer"), "union")))
    for tag in VARIANTS:
        if tag == "str":
            type_ref = builder.module_builder.types_string()
        elif tag == "int":
            type_ref = builder.module_builder.types_int()
        elif tag == "float":
            type_ref = builder.types_double()
        elif tag == "bool":
            type_ref = builder.module_builder.types_bool()
        elif tag == "list":
            type_ref = builder.list_type(_value_type(builder))
        elif tag == "map":
            type_ref = builder.map_type(builder.module_builder.types_string(), _value_type(builder))
        else:
            raise AssertionError(tag)
        top.append(
            builder.let(
                "variant_" + tag,
                builder.call_method(
                    builder.use("value_union"),
                    "variant",
                    builder.record(builder.entry("tag", builder.string(tag)), builder.entry("type_ref", type_ref)),
                ),
            )
        )
    top.append(builder.finish(builder.use("definer")))
    definitions = []
    definitions.append(builder.entry("value_type", _value_type(builder)))
    definitions.append(
        builder.entry(
            "other_type",
            builder.record(
                builder.entry("type", builder.module_builder.types_string()),
                builder.entry("value", _value_type(builder)),
            ),
        )
    )
    for tag in VARIANTS:
        definitions.append(builder.entry(tag, builder.use("variant_" + tag)))
    top.append(builder.return_(builder.record(*definitions)))
    return top
