"""themodel-dynamic-test.atz: the shapes model's data structures on the dynamic target: records (nested, self
referential through options, mutually recursive), containers and union values made with `make`, built and read at
compile time; tests/model/themodel-dynamic-test.att compares the log."""

from ..source_builder import entry
from . import fixture, themodel, themodel_dynamic


def module(builder):
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
    ]
    fixture.shapes(builder, block, "themodel")
    block.append(
        builder.let("graph", builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use("m")))
    )

    def graph_type(handle_name):
        return builder.call_method(builder.use("graph"), "type", builder.use(handle_name))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    block.append(
        builder.return_(
            builder.record(
                entry("graph", builder.use("graph")),
                entry("point", graph_type("point")),
                entry("circle", graph_type("circle")),
                entry("polygon", graph_type("polygon")),
                entry("node", graph_type("node")),
                entry("a_type", graph_type("a_")),
                entry("b_type", graph_type("b_")),
                entry("variant_circle", variant(0)),
                entry("variant_poly", variant(1)),
                entry("variant_empty", variant(2)),
            )
        )
    )
    top = [
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("constants", builder.lower(builder.sequence(*block))),
    ]

    def constant(name):
        return builder.field(builder.use("constants"), name)

    def double(value):
        return builder.module_builder.as_(builder.number(value), builder.types_double())

    def log(text):
        return builder.call(builder.module_builder.log(), text)

    def make(variant, payload):
        return builder.call(
            builder.field(builder.use("themodel_dynamic"), "make"),
            builder.tuple(constant("graph"), constant(variant), payload),
        )

    node_option = builder.call(builder.module_builder.types_option(), constant("node"))
    top += [
        builder.let(
            "point_value",
            builder.module_builder.as_(
                builder.record(entry("x", double(1.5)), entry("y", double(2.5))), constant("point")
            ),
        ),
        log(
            builder.to_string(
                builder.module_builder.operator_add(
                    builder.field(builder.use("point_value"), "x"), builder.field(builder.use("point_value"), "y")
                )
            )
        ),
        builder.let(
            "circle_value",
            builder.module_builder.as_(
                builder.record(entry("center", builder.use("point_value")), entry("radius", double(3))),
                constant("circle"),
            ),
        ),
        builder.module_builder.set(builder.field(builder.use("circle_value"), "radius"), double(4)),
        log(
            builder.to_string(
                builder.module_builder.operator_mul(
                    builder.field(builder.use("circle_value"), "center", "y"),
                    builder.field(builder.use("circle_value"), "radius"),
                )
            )
        ),
        builder.let(
            "node_2",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(2), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_option, "none", builder.tuple())),
                ),
                constant("node"),
            ),
        ),
        builder.let(
            "node_1",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(1), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_option, "some", builder.use("node_2"))),
                ),
                constant("node"),
            ),
        ),
        log(
            builder.to_string(
                builder.module_builder.operator_add(
                    builder.field(builder.use("node_1"), "value"),
                    builder.match_of(
                        builder.field(builder.use("node_1"), "next"),
                        "next_node",
                        None,
                        entry("some", builder.field(builder.use("next_node"), "value")),
                        entry(
                            "none", builder.module_builder.as_(builder.number(0), builder.module_builder.types_long())
                        ),
                    ),
                )
            )
        ),
        builder.let(
            "b_value",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "a",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), constant("a_type")),
                            "none",
                            builder.tuple(),
                        ),
                    )
                ),
                constant("b_type"),
            ),
        ),
        builder.let(
            "a_value",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "b",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), constant("b_type")),
                            "some",
                            builder.use("b_value"),
                        ),
                    )
                ),
                constant("a_type"),
            ),
        ),
        log(
            builder.match_of(
                builder.field(builder.use("a_value"), "b"),
                "b_of_a",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(builder.use("b_of_a"), "a"),
                        "a_of_b",
                        None,
                        entry("some", builder.concatenate(builder.string("a.b.a"))),
                        entry("none", builder.concatenate(builder.string("a.b"))),
                    ),
                ),
                entry("none", builder.concatenate(builder.string("a"))),
            )
        ),
        builder.let(
            "polygon_value",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        builder.list_new(constant("point"), builder.use("point_value"), builder.use("point_value")),
                    ),
                    entry(
                        "name",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), builder.module_builder.types_string()),
                            "some",
                            builder.string("tri"),
                        ),
                    ),
                    entry(
                        "tags",
                        builder.map_new(
                            builder.module_builder.types_string(),
                            builder.module_builder.types_int_box(),
                            entry("n", builder.int_of(7)),
                        ),
                    ),
                    entry("raw", builder.list_new(builder.module_builder.builtin("types", "ubyte"))),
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
                constant("polygon"),
            ),
        ),
        log(
            builder.concatenate(
                builder.to_string(builder.field(builder.use("polygon_value"), "points", "len")),
                builder.string(" "),
                builder.match_of(
                    builder.field(builder.use("polygon_value"), "name"),
                    "name_value",
                    None,
                    entry("some", builder.use("name_value")),
                    entry("none", builder.concatenate(builder.string("-"))),
                ),
                builder.string(" "),
                builder.to_string(
                    builder.module_builder.as_(
                        builder.call_method(
                            builder.field(builder.use("polygon_value"), "tags"), "get", builder.string("n")
                        ),
                        builder.module_builder.types_int(),
                    )
                ),
                builder.string(" "),
                builder.to_string(
                    builder.module_builder.as_(
                        builder.call_method(
                            builder.field(builder.use("polygon_value"), "sizes"), "get", builder.int_of(1)
                        ),
                        builder.module_builder.types_int(),
                    )
                ),
            )
        ),
        builder.let("shape_1", make("variant_circle", builder.use("circle_value"))),
        builder.let("shape_2", make("variant_empty", builder.tuple())),
        builder.let("shape_3", make("variant_poly", builder.use("polygon_value"))),
    ]
    for shape_name in ["shape_1", "shape_2", "shape_3"]:
        top.append(
            log(
                builder.match_of(
                    builder.use(shape_name),
                    "payload",
                    None,
                    entry(
                        "circle",
                        builder.concatenate(
                            builder.string("circle "),
                            builder.to_string(builder.field(builder.use("payload"), "radius")),
                        ),
                    ),
                    entry(
                        "poly",
                        builder.concatenate(
                            builder.string("poly "),
                            builder.to_string(builder.field(builder.use("payload"), "points", "len")),
                        ),
                    ),
                    entry("empty", builder.concatenate(builder.string("empty"))),
                )
            )
        )
    return top
