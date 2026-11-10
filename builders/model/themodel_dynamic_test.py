"""themodel-dynamic-test.atz: the shapes model's data structures on the dynamic target: records (nested, self
referential through options, mutually recursive), containers and union values made with `make`, built and read at
compile time; tests/model/themodel-dynamic-test.att compares the log."""

from ..eco_mb import p
from . import fixture, themodel, themodel_dynamic


def module(e):
    blk = [e.let("tm", e.import_local("tm", themodel.FILE)), e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE))]
    fixture.shapes(e, blk, "tm")
    blk.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("m"))))

    def gtype(h):
        return e.call_m(e.v("g"), "type", e.v(h))

    def variant(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    blk.append(
        e.ret(
            e.rec(
                p("g", e.v("g")),
                p("point", gtype("point")),
                p("circle", gtype("circle")),
                p("polygon", gtype("polygon")),
                p("node", gtype("node")),
                p("a", gtype("a_")),
                p("b", gtype("b_")),
                p("v_circle", variant(0)),
                p("v_poly", variant(1)),
                p("v_empty", variant(2)),
            )
        )
    )
    top = [e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)), e.let("k", e.lower(e.seq(*blk)))]

    def k(name):
        return e.fld(e.v("k"), name)

    def dbl(v):
        return e.mb.as_(e.n(v), e.types_double())

    def log(text):
        return e.call(e.mb.log(), text)

    def make(variant, payload):
        return e.call(e.fld(e.v("tmd"), "make"), e.tup(k("g"), k(variant), payload))

    node_opt = e.call(e.mb.types_option(), k("node"))
    top += [
        e.let("pt", e.mb.as_(e.rec(p("x", dbl(1.5)), p("y", dbl(2.5))), k("point"))),
        log(e.to_str(e.mb.operator_add(e.fld(e.v("pt"), "x"), e.fld(e.v("pt"), "y")))),
        e.let("c", e.mb.as_(e.rec(p("center", e.v("pt")), p("radius", dbl(3))), k("circle"))),
        e.mb.set(e.fld(e.v("c"), "radius"), dbl(4)),
        log(e.to_str(e.mb.operator_mul(e.fld(e.v("c"), "center", "y"), e.fld(e.v("c"), "radius")))),
        e.let(
            "n2",
            e.mb.as_(
                e.rec(p("value", e.mb.as_(e.n(2), e.mb.types_long())), p("next", e.call_m(node_opt, "none", e.tup()))),
                k("node"),
            ),
        ),
        e.let(
            "n1",
            e.mb.as_(
                e.rec(
                    p("value", e.mb.as_(e.n(1), e.mb.types_long())), p("next", e.call_m(node_opt, "some", e.v("n2")))
                ),
                k("node"),
            ),
        ),
        log(
            e.to_str(
                e.mb.operator_add(
                    e.fld(e.v("n1"), "value"),
                    e.match_of(
                        e.fld(e.v("n1"), "next"),
                        "nx",
                        None,
                        p("some", e.fld(e.v("nx"), "value")),
                        p("none", e.mb.as_(e.n(0), e.mb.types_long())),
                    ),
                )
            )
        ),
        e.let(
            "b",
            e.mb.as_(e.rec(p("a", e.call_m(e.call(e.mb.types_option(), k("a")), "none", e.tup()))), k("b")),
        ),
        e.let(
            "a",
            e.mb.as_(e.rec(p("b", e.call_m(e.call(e.mb.types_option(), k("b")), "some", e.v("b")))), k("a")),
        ),
        log(
            e.match_of(
                e.fld(e.v("a"), "b"),
                "bb",
                None,
                p(
                    "some",
                    e.match_of(
                        e.fld(e.v("bb"), "a"), "aa", None, p("some", e.cat(e.s("a.b.a"))), p("none", e.cat(e.s("a.b")))
                    ),
                ),
                p("none", e.cat(e.s("a"))),
            )
        ),
        e.let(
            "poly",
            e.mb.as_(
                e.rec(
                    p("points", e.list_new(k("point"), e.v("pt"), e.v("pt"))),
                    p("name", e.call_m(e.call(e.mb.types_option(), e.mb.types_string()), "some", e.s("tri"))),
                    p("tags", e.map_new(e.mb.types_string(), e.mb.types_int_box(), p("n", e.int_of(7)))),
                    p("raw", e.list_new(e.mb.builtin("types", "ubyte"))),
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
                k("polygon"),
            ),
        ),
        log(
            e.cat(
                e.to_str(e.fld(e.v("poly"), "points", "len")),
                e.s(" "),
                e.match_of(e.fld(e.v("poly"), "name"), "nm", None, p("some", e.v("nm")), p("none", e.cat(e.s("-")))),
                e.s(" "),
                e.to_str(e.mb.as_(e.call_m(e.fld(e.v("poly"), "tags"), "get", e.s("n")), e.mb.types_int())),
                e.s(" "),
                e.to_str(e.mb.as_(e.call_m(e.fld(e.v("poly"), "sizes"), "get", e.int_of(1)), e.mb.types_int())),
            )
        ),
        e.let("s1", make("v_circle", e.v("c"))),
        e.let("s2", make("v_empty", e.tup())),
        e.let("s3", make("v_poly", e.v("poly"))),
    ]
    for s in ["s1", "s2", "s3"]:
        top.append(
            log(
                e.match_of(
                    e.v(s),
                    "pl",
                    None,
                    p("circle", e.cat(e.s("circle "), e.to_str(e.fld(e.v("pl"), "radius")))),
                    p("poly", e.cat(e.s("poly "), e.to_str(e.fld(e.v("pl"), "points", "len")))),
                    p("empty", e.cat(e.s("empty"))),
                )
            )
        )
    return top
