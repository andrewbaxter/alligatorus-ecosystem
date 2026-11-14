"""themodel-llvm-test.atz: a model's data structures on the llvm target, an llvm app printing `pass` or `fail` per
check (17 checks): a struct of floats made from a record literal (fields read and assigned), a struct holding
another, a struct holding a list of structs, an option of text, bytes, a bool, a list of bytes and a map (its
fields owned: the struct's drop frees them), and union values made with the graph's constructors and with `make`,
read with `match`.

The model (no type holds itself, which needs a box on llvm): `Point {x: f64, y: f64}`, `Circle {center: Point,
radius: f64}`, `Polygon {points: list(Point), name: option(string), raw: bytes, flag: bool, sizes: list(u8),
counts: map(i32, i32)}`, `Shape = circle(Circle) | poly(Polygon) | empty`.
"""

from ..apps import AppTest
from ..eco_mb import p
from . import fixture, themodel, themodel_llvm


def _model(e, out):
    """Statements building the test model as `m` (handles `point`, `circle`, `polygon`, `shape`)."""
    b = fixture.ModelBuilder(e, out, "tm")
    r, int_, f64 = b.r, b.int_, b.f64
    for name, bind in [("Point", "point"), ("Circle", "circle"), ("Polygon", "polygon"), ("Shape", "shape")]:
        b.declare(name, bind)
    for h in ["point", "circle", "polygon"]:
        b.struct(h)
    b.field("point", "x", f64())
    b.field("point", "y", f64())
    b.field("circle", "center", r("named", e.v("point")))
    b.field("circle", "radius", f64())
    b.field("polygon", "points", r("list", r("named", e.v("point"))))
    b.field("polygon", "name", r("option", r("string")))
    b.field("polygon", "raw", r("bytes"))
    b.field("polygon", "flag", r("bool"))
    b.field("polygon", "sizes", r("list", int_(False, 8)))
    b.field("polygon", "counts", r("map", e.tup(int_(True, 32), int_(True, 32))))
    b.union("shape")
    b.variant("shape", "circle", r("named", e.v("circle")))
    b.variant("shape", "poly", r("named", e.v("polygon")))
    b.variant("shape", "empty", None)
    b.finish()


def module(e):
    mb = e.mb
    app = AppTest(e, "llvm")
    for prim in ["f64", "u8", "i1"]:
        app.prim(prim)
    check = app.lower()
    top = app.top
    lo = app.lo
    # the model, built one level up (its host objects are constants here)
    blk = [e.let("tm", e.import_local("tm", themodel.FILE))]
    _model(e, blk)
    blk.append(e.ret(e.rec(*[p(n, e.v(n)) for n in ["m", "point", "circle", "polygon", "shape"]])))
    top.append(e.let("mk", e.lower(e.seq(*blk))))
    for n in ["m", "point", "circle", "polygon", "shape"]:
        top.append(e.let(n, e.fld(e.v("mk"), n)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("g", e.call(e.fld(e.v("tml"), "build"), e.v("m"))))

    def field_ref(h, i):
        return e.call_m0(e.call_m(e.call_m0(e.v(h), "fields"), "get", e.int_of(i)), "type")

    def variant_(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    for name, h in [("point_t", "point"), ("circle_t", "circle"), ("polygon_t", "polygon")]:
        top.append(e.let(name, e.call_m(e.v("g"), "type", e.v(h))))
    for name, i in [("v_circle", 0), ("v_poly", 1), ("v_empty", 2)]:
        top.append(e.let(name, variant_(i)))
        top.append(e.let("ctor_" + name[2:], e.call_m(e.v("g"), "ctor", e.v(name))))
    top.append(e.let("points", e.call_m(e.v("g"), "list", field_ref("polygon", 0))))
    top.append(e.let("name_opt", e.call_m(e.v("g"), "option", field_ref("polygon", 1))))
    top.append(e.let("sizes", e.call_m(e.v("g"), "list", field_ref("polygon", 4))))
    top.append(e.let("counts", e.call_m(e.v("g"), "map", field_ref("polygon", 5))))
    top.append(e.let("bytes", e.call_m0(e.v("g"), "bytes")))
    for info, parts in [
        ("points", ["own", "new"]),
        ("sizes", ["own", "new"]),
        ("counts", ["own", "new"]),
        ("bytes", ["own", "new"]),
        ("name_opt", ["some", "none", "ref"]),
    ]:
        for part in parts:
            top.append(e.let(info + "_" + part, e.call_m0(e.v(info), part)))

    def f64(v):
        return mb.as_(e.n(v), lo("t_f64"))

    def i32(v):
        return mb.as_(e.n(v), lo("t_i32"))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def new(info):
        return mb.as_(e.call(lo(info + "_new"), e.tup()), lo(info + "_own"))

    def tag(x):
        return e.match_of(x, "pl", None, p("circle", i32(1)), p("poly", i32(2)), p("empty", i32(0)))

    checks = [
        e.let("pt", mb.as_(e.rec(p("x", f64(1.5)), p("y", f64(2.5))), lo("point_t"))),
        check(e.eq(mb.operator_add(e.fld(e.v("pt"), "x"), e.fld(e.v("pt"), "y")), f64(4))),
        e.let("c", mb.as_(e.rec(p("center", e.v("pt")), p("radius", f64(3))), lo("circle_t"))),
        mb.set(e.fld(e.v("c"), "radius"), f64(4)),
        check(e.eq(mb.operator_mul(e.fld(e.v("c"), "center", "y"), e.fld(e.v("c"), "radius")), f64(10))),
        check(e.eq(e.fld(e.v("c"), "center", "x"), f64(1.5))),
        # the polygon's owned fields: made, moved into the struct, read through it
        e.let("ps", new("points")),
        method("ps", "push", e.v("pt")),
        method("ps", "push", mb.as_(e.rec(p("x", f64(7)), p("y", f64(8))), lo("point_t"))),
        e.let("nm", new("bytes")),
        *[method("nm", "push", e.n(b)) for b in b"tri"],
        e.let("raw", new("bytes")),
        method("raw", "push", e.n(1)),
        method("raw", "push", e.n(255)),
        e.let("sz", new("sizes")),
        method("sz", "push", e.n(3)),
        e.let("cn", new("counts")),
        method("cn", "put", i32(7), i32(70)),
        method("cn", "put", i32(8), i32(80)),
        e.let(
            "poly",
            mb.as_(
                e.rec(
                    p("points", e.v("ps")),
                    p("name", e.call(lo("name_opt_some"), e.v("nm"))),
                    p("raw", e.v("raw")),
                    p("flag", mb.as_(e.b(True), lo("t_i1"))),
                    p("sizes", e.v("sz")),
                    p("counts", e.v("cn")),
                ),
                lo("polygon_t"),
            ),
        ),
        check(e.eq(e.fld(e.v("poly"), "points", "len"), e.n(2))),
        check(e.eq(e.fld(e.call(e.fld(e.v("poly"), "points", "at"), e.n(1)), "y"), f64(8))),
        check(
            e.eq(
                # matched through a borrow: a match on the field itself would move its payload out (as in Rust)
                e.match_of(
                    mb.as_(e.fld(e.v("poly"), "name"), lo("name_opt_ref")),
                    "n",
                    None,
                    p("some", mb.as_(e.fld(e.v("n"), "len"), lo("t_i32"))),
                    p("none", i32(0)),
                ),
                e.n(3),
            )
        ),
        check(e.eq(e.call(e.fld(e.v("poly"), "raw", "at"), e.n(1)), e.n(255))),
        check(e.fld(e.v("poly"), "flag")),
        check(e.eq(e.call(e.fld(e.v("poly"), "sizes", "at"), e.n(0)), e.n(3))),
        check(
            e.eq(
                e.match_of(
                    e.call(e.fld(e.v("poly"), "counts", "get"), i32(8)),
                    "q",
                    None,
                    p("some", e.call(e.fld(e.v("q"), "at"), e.n(0))),
                    p("none", i32(-1)),
                ),
                e.n(80),
            )
        ),
        check(e.call(e.fld(e.v("poly"), "counts", "has"), i32(7))),
        check(e.not_(e.call(e.fld(e.v("poly"), "counts", "has"), i32(9)))),
        # assigning an owned field: the old value is destroyed, the new one held
        e.let("raw2", new("bytes")),
        method("raw2", "push", e.n(9)),
        mb.set(e.fld(e.v("poly"), "raw"), e.call(e.fld(e.v("raw2"), "move"), e.tup())),
        check(e.eq(e.fld(e.v("poly"), "raw", "len"), e.n(1))),
        check(e.eq(e.call(e.fld(e.v("poly"), "raw", "at"), e.n(0)), e.n(9))),
        # union values: the graph's constructors and `make`
        e.let("s1", e.call(lo("ctor_circle"), e.v("c"))),
        e.let("s2", e.call(lo("ctor_empty"), e.tup())),
        e.let(
            "s3",
            e.call(e.lower(e.fld(e.v("tml"), "make")), e.tup(lo("g"), lo("v_poly"), e.v("poly"))),
        ),
        # each union is matched once: a match moves the payload out of a bound union
        check(e.eq(tag(e.v("s2")), e.n(0))),
        check(
            e.eq(
                e.match_of(
                    e.v("s1"),
                    "cc",
                    None,
                    p("circle", mb.as_(e.fld(e.v("cc"), "radius"), lo("t_f64"))),
                    p("poly", f64(-1)),
                    p("empty", f64(-1)),
                ),
                f64(4),
            )
        ),
        check(
            e.eq(
                e.match_of(
                    e.v("s3"),
                    "pp",
                    None,
                    p("circle", i32(-1)),
                    p("poly", mb.as_(e.fld(e.v("pp"), "points", "len"), lo("t_i32"))),
                    p("empty", i32(-1)),
                ),
                e.n(2),
            )
        ),
    ]
    return app.finish([e.seq(*checks)])
