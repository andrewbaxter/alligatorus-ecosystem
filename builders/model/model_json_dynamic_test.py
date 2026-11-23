"""model-json-dynamic-test.atz: the shapes model's values written as JSON and read back on the dynamic target
(model-json-dynamic.atz), at compile time; tests/model/model-json-dynamic-test.att compares the log: the JSON of
each value, the JSON of the value read back from it (the same), and the codes of the errors malformed documents
raise."""

from ..eco_mb import entry
from . import fixture, model_json_dynamic, themodel, themodel_dynamic

BAD = [
    '{"x": 1.5}',  # a missing field
    '{"x": 1.5, "y": 2.5, "z": 3}',  # an unknown key
    '{"x": "no", "y": 2.5}',  # a value of another kind
    '{"x": 1.5, "y": 2.5',  # malformed
    '{"x": 1.5, "y": 2.5} 7',  # trailing data
]


UNIONS = True
READS = True


def module(builder):
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("mj", builder.import_local("mj", model_json_dynamic.FILE)),
    ]
    fixture.shapes(builder, blk, "tm", unions=UNIONS)
    blk.append(builder.let("g", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("m"))))
    blk.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("mj"), "build"),
                builder.record(
                    entry("graph", builder.use("g")),
                    entry("options", builder.call(builder.field(builder.use("mj"), "defaults"), builder.tuple())),
                ),
            ),
        )
    )
    blk.append(
        builder.let(
            "lenient",
            builder.call(
                builder.field(builder.use("mj"), "build"),
                builder.record(
                    entry("graph", builder.use("g")),
                    entry(
                        "options",
                        builder.call(
                            builder.field(builder.use("mj"), "options"),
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
                entry("codec", builder.use("codec")),
                entry("lenient", builder.use("lenient")),
                *[
                    entry(h, builder.use(h))
                    for h in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])
                ],
                *[
                    entry("t_" + h, gtype(h))
                    for h in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])
                ],
                *(
                    [entry("v_circle", variant(0)), entry("v_poly", variant(1)), entry("v_empty", variant(2))]
                    if UNIONS
                    else []
                ),
            )
        )
    )
    top = [
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("mj", builder.import_local("mj", model_json_dynamic.FILE)),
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

    def write(codec, h, v):
        return builder.call(builder.field(builder.use("mj"), "write"), builder.tuple(k(codec), k(h), v))

    def read(codec, h, text):
        return builder.call(builder.field(builder.use("mj"), "read"), builder.tuple(k(codec), k(h), text))

    err_t = builder.field(builder.use("mj"), "error", "type")

    def round_trip(codec, h, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__j", write(codec, h, value)),
                log(builder.use("__j")),
                log(write(codec, h, read(codec, h, builder.use("__j")))) if READS else builder.sequence(),
            ),
            (
                "__err",
                err_t,
                log(
                    builder.concatenate(
                        builder.string("error "),
                        builder.field(builder.use("__err"), "code"),
                        builder.string(": "),
                        builder.field(builder.use("__err"), "detail"),
                    )
                ),
            ),
            None,
        )

    def failing(codec, h, text):
        return builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__v", read(codec, h, builder.string(text))),
                log(builder.concatenate(builder.string("read "), write(codec, h, builder.use("__v")))),
            ),
            (
                "__err",
                err_t,
                log(builder.concatenate(builder.string("error "), builder.field(builder.use("__err"), "code"))),
            ),
            None,
        )

    node_opt = builder.call(builder.module_builder.types_option(), k("t_node"))
    top += [
        builder.let(
            "pt", builder.module_builder.as_(builder.record(entry("x", dbl(1.5)), entry("y", dbl(-2))), k("t_point"))
        ),
        round_trip("codec", "point", builder.use("pt")),
        builder.let(
            "c",
            builder.module_builder.as_(
                builder.record(entry("center", builder.use("pt")), entry("radius", dbl(3))), k("t_circle")
            ),
        ),
        round_trip("codec", "circle", builder.use("c")),
        builder.let(
            "n2",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(-7), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_opt, "none", builder.tuple())),
                ),
                k("t_node"),
            ),
        ),
        builder.let(
            "n1",
            builder.module_builder.as_(
                builder.record(
                    entry("value", builder.module_builder.as_(builder.number(1), builder.module_builder.types_long())),
                    entry("next", builder.call_method(node_opt, "some", builder.use("n2"))),
                ),
                k("t_node"),
            ),
        ),
        round_trip("codec", "node", builder.use("n1")),
        round_trip("lenient", "node", builder.use("n1")),
        builder.let(
            "poly",
            builder.module_builder.as_(
                builder.record(
                    entry("points", builder.list_new(k("t_point"), builder.use("pt"), builder.use("pt"))),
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
                k("t_polygon"),
            ),
        ),
        round_trip("codec", "polygon", builder.use("poly")),
    ]
    if UNIONS:
        top += [
            builder.let("s1", make("v_circle", builder.use("c"))),
            builder.let("s2", make("v_empty", builder.tuple())),
            round_trip("codec", "shape", builder.use("s1")),
            round_trip("codec", "shape", builder.use("s2")),
            round_trip("lenient", "shape", builder.use("s1")),
            round_trip("lenient", "shape", builder.use("s2")),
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
