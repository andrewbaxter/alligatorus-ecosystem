"""model_json_dynamic_test.atz: the shapes model's values written as JSON and read back on the dynamic target
(model_json_dynamic.atz), at compile time; tests/model/model_json_dynamic_test.att compares the log: the JSON of
each value, the JSON of the value read back from it (the same), and the codes of the errors malformed documents
raise."""

from ..source_builder import entry
from ..target_builder import argument
from . import fixture, gen, model_json_dynamic, themodel, themodel_dynamic

BAD = [
    '{"x": 1.5}',  # a missing field
    '{"x": 1.5, "y": 2.5, "z": 3}',  # an unknown key
    '{"x": "no", "y": 2.5}',  # a value of another kind
    '{"x": 1.5, "y": 2.5',  # malformed
    '{"x": 1.5, "y": 2.5} 7',  # trailing data
]


# The catch arms' report functions: name, the error's fields logged.
REPORTS = [("report_error", ["code"]), ("report_error_detail", ["code", "detail"])]

UNIONS = True
READS = True


def module(builder):
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("model_json", builder.import_local("model_json", model_json_dynamic.FILE)),
    ]
    fixture.shapes(builder, block, "themodel", unions=UNIONS)
    block.append(
        builder.let("graph", builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use("m")))
    )
    block.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("model_json"), "build"),
                builder.record(
                    entry("graph", builder.use("graph")),
                    entry(
                        "options", builder.call(builder.field(builder.use("model_json"), "defaults"), builder.tuple())
                    ),
                ),
            ),
        )
    )
    block.append(
        builder.let(
            "lenient",
            builder.call(
                builder.field(builder.use("model_json"), "build"),
                builder.record(
                    entry("graph", builder.use("graph")),
                    entry(
                        "options",
                        builder.call(
                            builder.field(builder.use("model_json"), "options"),
                            builder.record(
                                entry("union", builder.string("adjacent")),
                                entry("tag_key", builder.string("kind")),
                                entry("value_key", builder.string("data")),
                                entry("unknown_keys", builder.string("ignore")),
                                entry(
                                    "omit_none",
                                    builder.module_builder.as_(
                                        builder.boolean(False), builder.module_builder.types_bool()
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )

    # report_error{error}, report_error_detail{error}: a catch arm's log of "error " and the error's code (and detail),
    # host functions of the setup's definition set
    block += [builder.let("definer", builder.define()), builder.option_type_let()]
    for name, parts in REPORTS:
        texts = [builder.string("error "), builder.field(argument(builder, "error"), parts[0])]
        for part in parts[1:]:
            texts += [builder.string(": "), builder.field(argument(builder, "error"), part)]
        gen.host_function(
            builder,
            block,
            name,
            [("error", builder.field(builder.use("model_json"), "error", "type"))],
            None,
            builder.call(builder.module_builder.log(), builder.concatenate(*texts)),
        )
    block.append(builder.finish(builder.use("definer")))

    def graph_type(handle):
        return builder.call_method(builder.use("graph"), "type", builder.use(handle))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    block.append(
        builder.return_(
            builder.record(
                entry("graph", builder.use("graph")),
                entry("codec", builder.use("codec")),
                entry("lenient", builder.use("lenient")),
                *[entry(name, builder.use(name)) for name, _ in REPORTS],
                *[
                    entry(handle, builder.use(handle))
                    for handle in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])
                ],
                *[
                    entry("type_" + handle, graph_type(handle))
                    for handle in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])
                ],
                *(
                    [
                        entry("variant_circle", variant(0)),
                        entry("variant_polygon", variant(1)),
                        entry("variant_empty", variant(2)),
                    ]
                    if UNIONS
                    else []
                ),
            )
        )
    )
    top = [
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("model_json", builder.import_local("model_json", model_json_dynamic.FILE)),
        builder.let("constant", builder.lower(builder.sequence(*block))),
    ]

    def constant(name):
        return builder.field(builder.use("constant"), name)

    def double(value):
        return builder.module_builder.as_(builder.number(value), builder.types_double())

    def log(text):
        return builder.call(builder.module_builder.log(), text)

    def make(variant, payload):
        return builder.call(
            builder.field(builder.use("themodel_dynamic"), "make"),
            builder.tuple(constant("graph"), constant(variant), payload),
        )

    def write(codec, handle, value):
        return builder.call(
            builder.field(builder.use("model_json"), "write"), builder.tuple(constant(codec), constant(handle), value)
        )

    def read(codec, handle, text):
        return builder.call(
            builder.field(builder.use("model_json"), "read"), builder.tuple(constant(codec), constant(handle), text)
        )

    error_type = builder.field(builder.use("model_json"), "error", "type")

    def round_trip(codec, handle, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__json", write(codec, handle, value)),
                log(builder.use("__json")),
                log(write(codec, handle, read(codec, handle, builder.use("__json")))) if READS else builder.sequence(),
            ),
            (
                "__error",
                error_type,
                builder.call(constant("report_error_detail"), builder.record(entry("error", builder.use("__error")))),
            ),
            None,
        )

    def failing(codec, handle, text):
        return builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__value", read(codec, handle, builder.string(text))),
                log(builder.concatenate(builder.string("read "), write(codec, handle, builder.use("__value")))),
            ),
            (
                "__error",
                error_type,
                builder.call(constant("report_error"), builder.record(entry("error", builder.use("__error")))),
            ),
            None,
        )

    node_opt = builder.call(builder.module_builder.types_option(), constant("type_node"))
    top += [
        builder.let(
            "point_value",
            builder.module_builder.as_(
                builder.record(entry("x", double(1.5)), entry("y", double(-2))), constant("type_point")
            ),
        ),
        round_trip("codec", "point", builder.use("point_value")),
        builder.let(
            "circle_value",
            builder.module_builder.as_(
                builder.record(entry("center", builder.use("point_value")), entry("radius", double(3))),
                constant("type_circle"),
            ),
        ),
        round_trip("codec", "circle", builder.use("circle_value")),
        builder.let(
            "node_2",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(-7), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_opt, "none", builder.tuple())),
                ),
                constant("type_node"),
            ),
        ),
        builder.let(
            "node_1",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(1), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_opt, "some", builder.use("node_2"))),
                ),
                constant("type_node"),
            ),
        ),
        round_trip("codec", "node", builder.use("node_1")),
        round_trip("lenient", "node", builder.use("node_1")),
        builder.let(
            "polygon_value",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        builder.list_new(
                            constant("type_point"), builder.use("point_value"), builder.use("point_value")
                        ),
                    ),
                    entry(
                        "name",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), builder.module_builder.types_string()),
                            "some",
                            builder.string('tri "quoted"'),
                        ),
                    ),
                    entry(
                        "tags",
                        builder.map_new(
                            builder.module_builder.types_string(),
                            builder.module_builder.types_int_box(),
                            entry("n", builder.int_of(7)),
                            entry("m", builder.int_of(-1)),
                        ),
                    ),
                    entry(
                        "raw",
                        builder.list_new(
                            builder.module_builder.builtin("types", "ubyte"),
                            builder.module_builder.as_(
                                builder.number(0), builder.module_builder.builtin("types", "ubyte")
                            ),
                            builder.module_builder.as_(
                                builder.number(255), builder.module_builder.builtin("types", "ubyte")
                            ),
                        ),
                    ),
                    entry(
                        "flag", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
                    ),
                    entry(
                        "sizes",
                        builder.list_new(
                            builder.module_builder.builtin("types", "ubyte"),
                            builder.module_builder.as_(
                                builder.number(1), builder.module_builder.builtin("types", "ubyte")
                            ),
                            builder.module_builder.as_(
                                builder.number(2), builder.module_builder.builtin("types", "ubyte")
                            ),
                        ),
                    ),
                    entry(
                        "extra", builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
                    ),
                ),
                constant("type_polygon"),
            ),
        ),
        round_trip("codec", "polygon", builder.use("polygon_value")),
    ]
    if UNIONS:
        top += [
            builder.let("shape_1", make("variant_circle", builder.use("circle_value"))),
            builder.let("shape_2", make("variant_empty", builder.tuple())),
            round_trip("codec", "shape", builder.use("shape_1")),
            round_trip("codec", "shape", builder.use("shape_2")),
            round_trip("lenient", "shape", builder.use("shape_1")),
            round_trip("lenient", "shape", builder.use("shape_2")),
        ]
    if READS:
        for text in BAD:
            top.append(failing("codec", "point", text))
        top.append(failing("lenient", "point", BAD[1]))
    if UNIONS:
        top.append(failing("codec", "shape", '{"circle": {"center": {"x": 1, "y": 2}, "radius": 1}, "extra": 1}'))
        top.append(failing("codec", "shape", '"nothing"'))
    if READS:
        top.append(failing("codec", "node", '{"value": 99999999999999999999}'))
        top.append(
            failing(
                "codec", "polygon", '{"points": [], "tags": {}, "raw": [256], "flag": true, "sizes": [], "extra": true}'
            )
        )
    return top
