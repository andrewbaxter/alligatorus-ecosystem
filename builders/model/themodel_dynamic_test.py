"""themodel-dynamic-test.atz: the shapes model's data structures on the dynamic target: records (nested, self
referential through options, mutually recursive), containers and union values made with `make`, built and read at
compile time; tests/model/themodel-dynamic-test.att compares the log."""

from ..eco_mb import entry
from . import fixture, themodel, themodel_dynamic


def module(builder):
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
    ]
    fixture.shapes(builder, blk, "tm")
    blk.append(builder.let("g", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("m"))))

    def gtype(h):
        return builder.call_method(builder.use("g"), "type", builder.use(h))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    blk.append(
        builder.return_(
            builder.record(
                entry("g", builder.use("g")),
                entry("point", gtype("point")),
                entry("circle", gtype("circle")),
                entry("polygon", gtype("polygon")),
                entry("node", gtype("node")),
                entry("a", gtype("a_")),
                entry("b", gtype("b_")),
                entry("v_circle", variant(0)),
                entry("v_poly", variant(1)),
                entry("v_empty", variant(2)),
            )
        )
    )
    top = [
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("k", builder.lower(builder.sequence(*blk))),
    ]

    def k(name):
        return builder.field(builder.use("k"), name)

    def dbl(v):
        return builder.module_builder.as_(builder.number(v), builder.types_double())

    def log(text):
        return builder.call(builder.module_builder.log(), text)

    def make(variant, payload):
        return builder.call(builder.field(builder.use("tmd"), "make"), builder.tuple(k("g"), k(variant), payload))

    node_opt = builder.call(builder.module_builder.types_option(), k("node"))
    top += [
        builder.let(
            "pt", builder.module_builder.as_(builder.record(entry("x", dbl(1.5)), entry("y", dbl(2.5))), k("point"))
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
                builder.record(entry("center", builder.use("pt")), entry("radius", dbl(3))), k("circle")
            ),
        ),
        builder.module_builder.set(builder.field(builder.use("c"), "radius"), dbl(4)),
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
                    entry("next", builder.call_method(node_opt, "none", builder.tuple())),
                ),
                k("node"),
            ),
        ),
        builder.let(
            "n1",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(1), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_opt, "some", builder.use("n2"))),
                ),
                k("node"),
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
                            builder.call(builder.module_builder.types_option(), k("a")), "none", builder.tuple()
                        ),
                    )
                ),
                k("b"),
            ),
        ),
        builder.let(
            "a",
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "b",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), k("b")), "some", builder.use("b")
                        ),
                    )
                ),
                k("a"),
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
                    entry("points", builder.list_new(k("point"), builder.use("pt"), builder.use("pt"))),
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
                k("polygon"),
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
    for s in ["s1", "s2", "s3"]:
        top.append(
            log(
                builder.match_of(
                    builder.use(s),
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
