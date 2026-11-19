"""themodel-llvm-test.atz: the shapes model's (fixture.py) data structures on the llvm target, an llvm app printing
`fail N` per failed check, exiting with their count (25 checks): a struct of floats made from a record literal (fields
read and assigned), a struct holding another, a struct holding a list of structs, an option of text, bytes, bools, a
list of bytes and a map (its fields owned: the struct's drop frees them), union values made with the graph's
constructors and with `make`, read with `match`, and the recursive types: `Node{value, next: option(Node)}` (self
reference: `Node` is boxed, a chain of two nodes is read through the box and dropped with its root) and `A{b:
option(B)}`, `B{a: option(A)}` (mutual recursion: `A`, implemented first, is boxed; `B` is held by value).

The model is the shared fixture with int map keys (`string_keys=False`): llvm's byte vec has no hash aspect, so a
string cannot key a map there.
"""

from ..apps import AppTest
from ..eco_mb import p
from . import fixture, themodel, themodel_llvm

HANDLES = ["point", "circle", "polygon", "shape", "node", "a_", "b_"]


def module(e):
    mb = e.mb
    app = AppTest(e, "llvm")
    for prim in ["f64", "u8", "i1", "i32", "i64", "usize"]:
        app.prim(prim)
    check = app.lower()
    top = app.top
    lo = app.lo
    # the model, built one level up (its host objects are constants here)
    blk = [e.let("tm", e.import_local("tm", themodel.FILE))]
    fixture.shapes(e, blk, "tm", string_keys=False)
    blk.append(e.ret(e.rec(*[p(n, e.v(n)) for n in ["m", *HANDLES]])))
    top.append(e.let("mk", e.lower(e.seq(*blk))))
    for n in ["m", *HANDLES]:
        top.append(e.let(n, e.fld(e.v("mk"), n)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("g", e.call(e.fld(e.v("tml"), "build"), e.v("m"))))

    def field_ref(h, i):
        return e.call_m0(e.call_m(e.call_m0(e.v(h), "fields"), "get", e.int_of(i)), "type")

    def variant_(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    for h in ["point", "circle", "polygon", "node", "a_", "b_"]:
        top.append(e.let(h + "_t", e.call_m(e.v("g"), "type", e.v(h))))
    for name, i in [("v_circle", 0), ("v_poly", 1), ("v_empty", 2)]:
        top.append(e.let(name, variant_(i)))
        top.append(e.let("ctor_" + name[2:], e.call_m(e.v("g"), "ctor", e.v(name))))
    top.append(e.let("points", e.call_m(e.v("g"), "list", field_ref("polygon", 0))))
    top.append(e.let("name_opt", e.call_m(e.v("g"), "option", field_ref("polygon", 1))))
    top.append(e.let("tags", e.call_m(e.v("g"), "map", field_ref("polygon", 2))))
    top.append(e.let("sizes", e.call_m(e.v("g"), "list", field_ref("polygon", 5))))
    top.append(e.let("bytes", e.call_m0(e.v("g"), "bytes")))
    # the recursive fields: options of a box (Node, A) or of the struct itself (B)
    top.append(e.let("node_opt", e.call_m(e.v("g"), "option", field_ref("node", 1))))
    top.append(e.let("a_opt", e.call_m(e.v("g"), "option", field_ref("b_", 0))))
    top.append(e.let("b_opt", e.call_m(e.v("g"), "option", field_ref("a_", 0))))
    for h in ["node", "a_", "b_"]:
        top.append(e.let("boxed_" + h, e.call_m(e.v("g"), "boxed", e.v(h))))
    for info, parts in [
        ("points", ["new"]),
        ("sizes", ["new"]),
        ("tags", ["new"]),
        ("bytes", ["new"]),
        ("name_opt", ["some", "none", "ref"]),
        ("node_opt", ["some", "none", "ref"]),
        ("a_opt", ["some", "none", "ref"]),
        ("b_opt", ["some", "none", "ref"]),
    ]:
        for part in parts:
            top.append(e.let(info + "_" + part, e.call_m0(e.v(info), part)))

    def f64(v):
        return mb.as_(e.n(v), lo("t_f64"))

    def i32(v):
        return mb.as_(e.n(v), lo("t_i32"))

    def i64(v):
        return mb.as_(e.n(v), lo("t_i64"))

    def usize(v):
        """A usize: the number `v`, or the expression `v` (a length) as one."""
        return mb.as_(e.n(v) if isinstance(v, int) else v, lo("t_usize"))

    def i1(v):
        return mb.as_(e.b(v), lo("t_i1"))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def new(info):
        return e.call(lo(info + "_new"), e.tup())

    def box(handle, value):
        return e.call(e.lower(e.fld(e.v("tml"), "box")), e.tup(lo("g"), lo(handle), value))

    def tag(x):
        return e.match_of(x, "pl", None, p("circle", i32(1)), p("poly", i32(2)), p("empty", i32(0)))

    def present(opt_ref):
        """1 when the option (matched through a borrow) holds a value, else 0."""
        return e.match_of(opt_ref, "__q", None, p("some", i32(1)), p("none", i32(0)))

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
        e.let("tg", new("tags")),
        method("tg", "put", i32(7), i32(70)),
        method("tg", "put", i32(8), i32(80)),
        e.let(
            "poly",
            mb.as_(
                e.rec(
                    p("points", e.v("ps")),
                    p("name", e.call(lo("name_opt_some"), e.v("nm"))),
                    p("tags", e.v("tg")),
                    p("raw", e.v("raw")),
                    p("flag", i1(True)),
                    p("sizes", e.v("sz")),
                    p("extra", i1(False)),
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
                    p("some", usize(e.fld(e.v("n"), "len"))),
                    p("none", usize(0)),
                ),
                e.n(3),
            )
        ),
        check(e.eq(e.call(e.fld(e.v("poly"), "raw", "at"), e.n(1)), e.n(255))),
        check(e.fld(e.v("poly"), "flag")),
        check(e.not_(e.fld(e.v("poly"), "extra"))),
        check(e.eq(e.call(e.fld(e.v("poly"), "sizes", "at"), e.n(0)), e.n(3))),
        check(
            e.eq(
                e.match_of(
                    e.call(e.fld(e.v("poly"), "tags", "get"), i32(8)),
                    "q",
                    None,
                    p("some", e.call(e.fld(e.v("q"), "at"), e.n(0))),
                    p("none", i32(-1)),
                ),
                e.n(80),
            )
        ),
        check(e.call(e.fld(e.v("poly"), "tags", "has"), i32(7))),
        check(e.not_(e.call(e.fld(e.v("poly"), "tags", "has"), i32(9)))),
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
                    p("circle", usize(0)),
                    p("poly", usize(e.fld(e.v("pp"), "points", "len"))),
                    p("empty", usize(0)),
                ),
                e.n(2),
            )
        ),
        # recursion: which types are boxed (decided when the graph was built)
        check(mb.as_(lo("boxed_node"), lo("t_i1"))),
        check(mb.as_(lo("boxed_a_"), lo("t_i1"))),
        check(e.not_(mb.as_(lo("boxed_b_"), lo("t_i1")))),
        # a chain of two nodes: the second boxed into the first's `next`; read through the box (the option's payload,
        # matched through a borrow, is a borrow of the box: `get()` the node's place)
        e.let("n2", mb.as_(e.rec(p("value", i64(2)), p("next", e.call(lo("node_opt_none"), e.tup()))), lo("node_t"))),
        e.let(
            "n1",
            mb.as_(
                e.rec(p("value", i64(1)), p("next", e.call(lo("node_opt_some"), box("node", e.v("n2"))))),
                lo("node_t"),
            ),
        ),
        check(e.eq(e.fld(e.v("n1"), "value"), i64(1))),
        check(
            e.eq(
                e.match_of(
                    mb.as_(e.fld(e.v("n1"), "next"), lo("node_opt_ref")),
                    "bx",
                    None,
                    p("some", mb.as_(e.fld(e.call(e.fld(e.v("bx"), "get"), e.tup()), "value"), lo("t_i64"))),
                    p("none", i64(-1)),
                ),
                i64(2),
            )
        ),
        # mutual recursion: B holds A's box, A holds B by value
        e.let("b0", mb.as_(e.rec(p("a", e.call(lo("a_opt_none"), e.tup()))), lo("b__t"))),
        e.let("a0", mb.as_(e.rec(p("b", e.call(lo("b_opt_some"), e.v("b0")))), lo("a__t"))),
        e.let("b1", mb.as_(e.rec(p("a", e.call(lo("a_opt_some"), box("a_", e.v("a0"))))), lo("b__t"))),
        check(e.eq(present(mb.as_(e.fld(e.v("b1"), "a"), lo("a_opt_ref"))), e.n(1))),
        check(
            e.eq(
                e.match_of(
                    mb.as_(e.fld(e.v("b1"), "a"), lo("a_opt_ref")),
                    "pa",
                    None,
                    p("some", present(mb.as_(e.fld(e.call(e.fld(e.v("pa"), "get"), e.tup()), "b"), lo("b_opt_ref")))),
                    p("none", i32(-1)),
                ),
                e.n(1),
            )
        ),
    ]
    return app.finish([e.seq(*checks)])
