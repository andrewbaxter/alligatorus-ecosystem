"""struct-test-wasm.atz / struct-test-ir.atz: apps exercising a composite as a struct in memory through a pointer
to it: `p.name` on a `ptr(record)` is the field's place (load/store with the field type's own instruction, an `i1`
a byte), fields sit at C offsets (by alignment, in canonical key order), a nested record and a tuple field are
places too, and a tuple field assigns whole. The wasm app exits with the number of failed checks; the llvm app
prints `pass` or `fail` per check (19 checks)."""

from .. import target_mb as tm
from ..apps import AppTest

BLOCKS = [
    ("sblk", "s_t", 24),
    ("nblk", "n_t", 32),
    ("tblk", "t_t", 12),
    ("cell", "t_i32", 4),
]


def _types(e, app):
    """The record types and the pointer types."""
    lib = app.lib_v()
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    app.let(
        "s_t",
        e.call(
            e.fld(lib, "record"),
            e.rec(
                e.p("a", e.v("t_i1")),
                e.p("b", e.v("t_i32")),
                e.p("c", e.v("t_f64")),
                e.p("d", e.v("t_pi32")),
            ),
        ),
    )
    app.let(
        "n_t",
        e.call(
            e.fld(lib, "record"),
            e.rec(e.p("inner", e.v("s_t")), e.p("z", e.v("t_i32"))),
        ),
    )
    app.let("pair_t", e.call(e.fld(lib, "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))))
    app.let(
        "t_t",
        e.call(e.fld(lib, "record"), e.rec(e.p("t", e.v("pair_t")), e.p("w", e.v("t_i32")))),
    )
    for name in ["s_t", "n_t", "t_t", "f64", "u8"]:
        app.ptr("t_p" + name.replace("_t", ""), name if name.endswith("_t") else "t_" + name)


def _checks(e, lo, check):
    def fld(base, name):
        return e.mb.field(base, e.s(name))

    def at(base, i):
        return tm.ptr_at(e, base, e.n(i))

    def block(name, to):
        return tm.conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo(to))

    def view(name, to):
        return block(name, to)

    one = e.v("one")
    return [
        e.let("one", e.mb.as_(e.n(1), lo("t_i32"))),
        e.let("p", block("sblk", "t_ps")),
        e.let("q", block("cell", "t_pi32")),
        # scalar fields through the pointer: each a place with its own load/store
        e.mb.set(fld(at(e.v("p"), 0), "b"), e.n(7)),
        e.mb.set(fld(at(e.v("p"), 0), "c"), e.n(2.5)),
        e.mb.set(fld(at(e.v("p"), 0), "a"), e.eq(one, e.n(1))),
        e.mb.set(fld(at(e.v("p"), 0), "d"), e.v("q")),
        check(e.eq(fld(at(e.v("p"), 0), "b"), e.n(7))),
        check(e.eq(fld(at(e.v("p"), 0), "c"), e.n(2.5))),
        check(fld(at(e.v("p"), 0), "a")),
        check(e.eq(fld(at(e.v("p"), 0), "d"), e.v("q"))),
        # C offsets in canonical key order: a at 0 (one byte), b at 4, c at 8
        check(e.eq(at(view("sblk", "t_pu8"), 0), e.n(1))),
        check(e.eq(at(view("sblk", "t_pi32"), 1), e.n(7))),
        check(e.eq(at(view("sblk", "t_pf64"), 1), e.n(2.5))),
        # writing through the raw view reads back through the field
        e.mb.set(at(view("sblk", "t_pi32"), 1), e.n(11)),
        check(e.eq(fld(at(e.v("p"), 0), "b"), e.n(11))),
        # a nested record: its fields are places inside the outer one; z follows the 24-byte inner at 24
        e.let("pn", block("nblk", "t_pn")),
        e.mb.set(fld(fld(at(e.v("pn"), 0), "inner"), "b"), e.n(3)),
        e.mb.set(fld(fld(at(e.v("pn"), 0), "inner"), "c"), e.n(1.5)),
        e.mb.set(fld(at(e.v("pn"), 0), "z"), e.n(9)),
        check(e.eq(fld(fld(at(e.v("pn"), 0), "inner"), "b"), e.n(3))),
        check(e.eq(fld(at(e.v("pn"), 0), "z"), e.n(9))),
        check(e.eq(at(view("nblk", "t_pi32"), 1), e.n(3))),
        check(e.eq(at(view("nblk", "t_pf64"), 1), e.n(1.5))),
        check(e.eq(at(view("nblk", "t_pi32"), 6), e.n(9))),
        # a tuple field: its components are places (t.0 at 0, t.1 at 4, w at 8); assigned whole too
        e.let("pt", block("tblk", "t_pt")),
        e.mb.set(e.mb.field(fld(at(e.v("pt"), 0), "t"), e.n(1)), e.n(5)),
        e.mb.set(e.mb.field(fld(at(e.v("pt"), 0), "t"), e.n(0)), e.n(4)),
        e.mb.set(fld(at(e.v("pt"), 0), "w"), e.n(6)),
        check(e.eq(e.mb.field(fld(at(e.v("pt"), 0), "t"), e.n(1)), e.n(5))),
        check(e.eq(at(view("tblk", "t_pi32"), 0), e.n(4))),
        check(e.eq(at(view("tblk", "t_pi32"), 1), e.n(5))),
        check(e.eq(at(view("tblk", "t_pi32"), 2), e.n(6))),
        e.mb.set(fld(at(e.v("pt"), 0), "t"), e.mb.as_(e.tup(e.n(8), e.n(9)), lo("pair_t"))),
        check(e.eq(at(view("tblk", "t_pi32"), 1), e.n(9))),
        check(e.eq(fld(at(e.v("pt"), 0), "w"), e.n(6))),
    ]


def module(e, kind):
    app = AppTest(e, kind)
    for prim in ["i1", "f64", "u8"]:
        app.prim(prim)
    app.ptr("t_pi32", "t_i32")
    _types(e, app)
    for name, ty_, size in BLOCKS:
        app.block(name, ty_, size)
    check = app.lower()
    return app.finish(_checks(e, app.lo, check))
