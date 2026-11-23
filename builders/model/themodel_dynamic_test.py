"""themodel-dynamic-test.atz: the shapes model's data structures on the dynamic target: records (nested, self
referential through options, mutually recursive), containers and union values made with `make`, built and read at
compile time; tests/model/themodel-dynamic-test.att compares the log."""

from ..eco_mb import entry
from . import fixture, themodel, themodel_dynamic


def module(builder):
    block = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
    ]
    fixture.shapes(builder, block, "tm")
    block.append(builder.let("g", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("m"))))

    def graph_type(handle_name):
        return builder.call_method(builder.use("g"), "type", builder.use(handle_name))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    block.append(
        builder.return_(
            builder.record(
                entry("g", builder.use("g")),
                entry("point", graph_type("point")),
                entry("circle", graph_type("circle")),
                entry("polygon", graph_type("polygon")),
                entry("node", graph_type("node")),
                entry("a", graph_type("a_")),
                entry("b", graph_type("b_")),
                entry("v_circle", variant(0)),
                entry("v_poly", variant(1)),
                entry("v_empty", variant(2)),
            )
        )
    )
    top = [
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("k", builder.lower(builder.sequence(*block))),
    ]

    def constant(name):
        return builder.field(builder.use("k"), name)

    def double(value):
        return builder.module_builder.as_(builder.number(value), builder.types_double())

    def log(text):
        return builder.call(builder.module_builder.log(), text)

    def make(variant, payload):
        return builder.call(
            builder.field(builder.use("tmd"), "make"), builder.tuple(constant("g"), constant(variant), payload)
        )

    node_option = builder.call(builder.module_builder.types_option(), constant("node"))
    top += [
        builder.let(
            "pt",
            builder.module_builder.as_(
                builder.record(entry("x", double(1.5)), entry("y", double(2.5))), constant("point")
            ),
        ),
        log(
            builder.to_string(
                builder.module_builder.operator_add(
                    builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")
                )
            )
        ),
        builder.let(
            "c",
            builder.module_builder.as_(
                builder.record(entry("center", builder.use("pt")), entry("radius", double(3))), constant("circle")
            ),
        ),
        builder.module_builder.set(builder.field(builder.use("c"), "radius"), double(4)),
        log(
            builder.to_string(
                builder.module_builder.operator_mul(
                    builder.field(builder.use("c"), "center", "y"), builder.field(builder.use("c"), "radius")
                )
            )
        ),
        builder.let(
            "n2",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(2), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_option, "none", builder.tuple())),
                ),
                constant("node"),
            ),
        ),
        builder.let(
            "n1",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(1), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_option, "some", builder.use("n2"))),
                ),
                constant("node"),
            ),
        ),
        log(
            builder.to_string(
                builder.module_builder.operator_add(
                    builder.field(builder.use("n1"), "value"),
                    builder.match_of(
                        builder.field(builder.use("n1"), "next"),
                        "nx",
                        None,
                        entry("some", builder.field(builder.use("nx"), "value")),
                        entry(
                            "none", builder.module_builder.as_(builder.number(0), builder.module_builder.types_long())
                        ),
                    ),
                )
            )
        ),
        builder.let(
            "b",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "a",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), constant("a")), "none", builder.tuple()
                        ),
                    )
                ),
                constant("b"),
            ),
        ),
        builder.let(
            "a",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "b",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), constant("b")), "some", builder.use("b")
                        ),
                    )
                ),
                constant("a"),
            ),
        ),
        log(
            builder.match_of(
                builder.field(builder.use("a"), "b"),
                "bb",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(builder.use("bb"), "a"),
                        "aa",
                        None,
                        entry("some", builder.concatenate(builder.string("a.b.a"))),
                        entry("none", builder.concatenate(builder.string("a.b"))),
                    ),
                ),
                entry("none", builder.concatenate(builder.string("a"))),
            )
        ),
        builder.let(
            "poly",
            builder.module_builder.as_(
                builder.record(
                    entry("points", builder.list_new(constant("point"), builder.use("pt"), builder.use("pt"))),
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
                builder.to_string(builder.field(builder.use("poly"), "points", "len")),
                builder.string(" "),
                builder.match_of(
                    builder.field(builder.use("poly"), "name"),
                    "nm",
                    None,
                    entry("some", builder.use("nm")),
                    entry("none", builder.concatenate(builder.string("-"))),
                ),
                builder.string(" "),
                builder.to_string(
                    builder.module_builder.as_(
                        builder.call_method(builder.field(builder.use("poly"), "tags"), "get", builder.string("n")),
                        builder.module_builder.types_int(),
                    )
                ),
                builder.string(" "),
                builder.to_string(
                    builder.module_builder.as_(
                        builder.call_method(builder.field(builder.use("poly"), "sizes"), "get", builder.int_of(1)),
                        builder.module_builder.types_int(),
                    )
                ),
            )
        ),
        builder.let("s1", make("v_circle", builder.use("c"))),
        builder.let("s2", make("v_empty", builder.tuple())),
        builder.let("s3", make("v_poly", builder.use("poly"))),
    ]
    for shape_name in ["s1", "s2", "s3"]:
        top.append(
            log(
                builder.match_of(
                    builder.use(shape_name),
                    "pl",
                    None,
                    entry(
                        "circle",
                        builder.concatenate(
                            builder.string("circle "), builder.to_string(builder.field(builder.use("pl"), "radius"))
                        ),
                    ),
                    entry(
                        "poly",
                        builder.concatenate(
                            builder.string("poly "),
                            builder.to_string(builder.field(builder.use("pl"), "points", "len")),
                        ),
                    ),
                    entry("empty", builder.concatenate(builder.string("empty"))),
                )
            )
        )
    return top
