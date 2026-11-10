"""model-json-dynamic-test.atz: the shapes model's values written as JSON and read back on the dynamic target
(model-json-dynamic.atz), at compile time; tests/model/model-json-dynamic-test.att compares the log: the JSON of
each value, the JSON of the value read back from it (the same), and the codes of the errors malformed documents
raise."""

from ..eco_mb import p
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


def module(e):
    blk = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("mj", e.import_local("mj", model_json_dynamic.FILE)),
    ]
    fixture.shapes(e, blk, "tm", unions=UNIONS)
    blk.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("m"))))
    blk.append(
        e.let(
            "codec",
            e.call(
                e.fld(e.v("mj"), "build"),
                e.rec(p("graph", e.v("g")), p("options", e.call(e.fld(e.v("mj"), "defaults"), e.tup()))),
            ),
        )
    )
    blk.append(
        e.let(
            "lenient",
            e.call(
                e.fld(e.v("mj"), "build"),
                e.rec(
                    p("graph", e.v("g")),
                    p(
                        "options",
                        e.call(
                            e.fld(e.v("mj"), "options"),
                            e.rec(
                                p("union", e.s("adjacent")),
                                p("tag_key", e.s("kind")),
                                p("value_key", e.s("data")),
                                p("unknown_keys", e.s("ignore")),
                                p("omit_none", e.mb.as_(e.b(False), e.mb.types_bool())),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )

    def gtype(h):
        return e.call_m(e.v("g"), "type", e.v(h))

    def variant(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    blk.append(
        e.ret(
            e.rec(
                p("g", e.v("g")),
                p("codec", e.v("codec")),
                p("lenient", e.v("lenient")),
                *[p(h, e.v(h)) for h in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])],
                *[
                    p("t_" + h, gtype(h))
                    for h in ["point", "circle", "polygon", "node"] + (["shape"] if UNIONS else [])
                ],
                *([p("v_circle", variant(0)), p("v_poly", variant(1)), p("v_empty", variant(2))] if UNIONS else []),
            )
        )
    )
    top = [
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("mj", e.import_local("mj", model_json_dynamic.FILE)),
        e.let("k", e.lower(e.seq(*blk))),
    ]

    def k(name):
        return e.fld(e.v("k"), name)

    def dbl(v):
        return e.mb.as_(e.n(v), e.types_double())

    def log(text):
        return e.call(e.mb.log(), text)

    def make(variant, payload):
        return e.call(e.fld(e.v("tmd"), "make"), e.tup(k("g"), k(variant), payload))

    def write(codec, h, v):
        return e.call(e.fld(e.v("mj"), "write"), e.tup(k(codec), k(h), v))

    def read(codec, h, text):
        return e.call(e.fld(e.v("mj"), "read"), e.tup(k(codec), k(h), text))

    err_t = e.fld(e.v("mj"), "error", "type")

    def round_trip(codec, h, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return e.mb.try_catch_finally(
            e.seq(
                e.let("__j", write(codec, h, value)),
                log(e.v("__j")),
                log(write(codec, h, read(codec, h, e.v("__j")))) if READS else e.seq(),
            ),
            (
                "__err",
                err_t,
                log(e.cat(e.s("error "), e.fld(e.v("__err"), "code"), e.s(": "), e.fld(e.v("__err"), "detail"))),
            ),
            None,
        )

    def failing(codec, h, text):
        return e.mb.try_catch_finally(
            e.seq(e.let("__v", read(codec, h, e.s(text))), log(e.cat(e.s("read "), write(codec, h, e.v("__v"))))),
            ("__err", err_t, log(e.cat(e.s("error "), e.fld(e.v("__err"), "code")))),
            None,
        )

    node_opt = e.call(e.mb.types_option(), k("t_node"))
    top += [
        e.let("pt", e.mb.as_(e.rec(p("x", dbl(1.5)), p("y", dbl(-2))), k("t_point"))),
        round_trip("codec", "point", e.v("pt")),
        e.let("c", e.mb.as_(e.rec(p("center", e.v("pt")), p("radius", dbl(3))), k("t_circle"))),
        round_trip("codec", "circle", e.v("c")),
        e.let(
            "n2",
            e.mb.as_(
                e.rec(p("value", e.mb.as_(e.n(-7), e.mb.types_long())), p("next", e.call_m(node_opt, "none", e.tup()))),
                k("t_node"),
            ),
        ),
        e.let(
            "n1",
            e.mb.as_(
                e.rec(
                    p("value", e.mb.as_(e.n(1), e.mb.types_long())), p("next", e.call_m(node_opt, "some", e.v("n2")))
                ),
                k("t_node"),
            ),
        ),
        round_trip("codec", "node", e.v("n1")),
        round_trip("lenient", "node", e.v("n1")),
        e.let(
            "poly",
            e.mb.as_(
                e.rec(
                    p("points", e.list_new(k("t_point"), e.v("pt"), e.v("pt"))),
                    p("name", e.call_m(e.call(e.mb.types_option(), e.mb.types_string()), "some", e.s('tri "quoted"'))),
                    p(
                        "tags",
                        e.map_new(e.mb.types_string(), e.mb.types_int_box(), p("n", e.int_of(7)), p("m", e.int_of(-1))),
                    ),
                    p(
                        "raw",
                        e.list_new(
                            e.mb.builtin("types", "ubyte"),
                            e.mb.as_(e.n(0), e.mb.builtin("types", "ubyte")),
                            e.mb.as_(e.n(255), e.mb.builtin("types", "ubyte")),
                        ),
                    ),
                    p("flag", e.mb.as_(e.b(True), e.mb.types_bool())),
                    p(
                        "sizes",
                        e.list_new(
                            e.mb.builtin("types", "ubyte"),
                            e.mb.as_(e.n(1), e.mb.builtin("types", "ubyte")),
                            e.mb.as_(e.n(2), e.mb.builtin("types", "ubyte")),
                        ),
                    ),
                    p("extra", e.mb.as_(e.b(False), e.mb.types_bool())),
                ),
                k("t_polygon"),
            ),
        ),
        round_trip("codec", "polygon", e.v("poly")),
    ]
    if UNIONS:
        top += [
            e.let("s1", make("v_circle", e.v("c"))),
            e.let("s2", make("v_empty", e.tup())),
            round_trip("codec", "shape", e.v("s1")),
            round_trip("codec", "shape", e.v("s2")),
            round_trip("lenient", "shape", e.v("s1")),
            round_trip("lenient", "shape", e.v("s2")),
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
