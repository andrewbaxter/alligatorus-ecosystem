"""struct-decl-test.atz / struct-decl-err.atz: llvm apps exercising declared records (`record_declare` then
`record_impl`): a linked node whose field is a pointer to its own type, two mutually referencing records, and (the
err module) a field read on a record declared but not implemented, the build error. The app exits with the number of
failed checks (7)."""

from .. import target_mb as tm
from .app import AppTest

ERR = "err"
BLOCKS = [("n1", "node"), ("n2", "node"), ("ba", "ra"), ("bb", "rb")]


def _types(e, app, implement):
    """The declared records and their pointer types; `implement` gives them their fields (the err module skips
    `node`'s)."""
    lib = app.lib_v()
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    for name in ["node", "ra", "rb"]:
        app.let(name, e.call(e.fld(lib, "record_declare"), e.s(name)))
        app.ptr("t_p" + name, name)

    def impl(name, fields):
        app.setup.append(
            e.call(
                e.fld(lib, "record_impl"),
                e.rec(e.p("rec", e.v(name)), e.p("fields", e.rec(*fields))),
            )
        )

    if implement:
        impl("node", [e.p("next", e.v("t_pnode")), e.p("v", e.v("t_i32"))])
    impl("ra", [e.p("pb", e.v("t_prb")), e.p("x", e.v("t_i32"))])
    impl("rb", [e.p("pa", e.v("t_pra")), e.p("y", e.v("t_i32"))])


def _checks(e, lo, check, err):
    def fld(ptr, name):
        """Field `name` of the record the pointer `ptr` points at (its element 0)."""
        return e.mb.field(tm.ptr_at(e, ptr, e.n(0)), e.s(name))

    def block(name, to):
        return tm.conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo(to))

    p1, p2, pa, pb = e.v("p1"), e.v("p2"), e.v("pa"), e.v("pb")
    if err:
        return [e.let("p1", block("n1", "t_pnode")), check(e.eq(fld(p1, "v"), e.n(1)))]
    return [
        e.let("p1", block("n1", "t_pnode")),
        e.let("p2", block("n2", "t_pnode")),
        # a self-referencing record: the pointer field is a place, and the pointee is read through it
        e.mb.set(fld(p1, "v"), e.n(1)),
        e.mb.set(fld(p1, "next"), p2),
        e.mb.set(fld(p2, "v"), e.n(2)),
        e.mb.set(fld(p2, "next"), p1),
        check(e.eq(fld(p1, "next"), p2)),
        check(e.eq(fld(fld(p1, "next"), "v"), e.n(2))),
        check(e.eq(fld(fld(fld(p1, "next"), "next"), "v"), e.n(1))),
        check(e.eq(fld(fld(p2, "next"), "v"), e.n(1))),
        # two mutually referencing records
        e.let("pa", block("ba", "t_pra")),
        e.let("pb", block("bb", "t_prb")),
        e.mb.set(fld(pa, "x"), e.n(10)),
        e.mb.set(fld(pa, "pb"), pb),
        e.mb.set(fld(pb, "y"), e.n(20)),
        e.mb.set(fld(pb, "pa"), pa),
        check(e.eq(fld(fld(pa, "pb"), "y"), e.n(20))),
        check(e.eq(fld(fld(pb, "pa"), "x"), e.n(10))),
        check(e.eq(fld(fld(fld(pa, "pb"), "pa"), "x"), e.n(10))),
    ]


def module(e, mode=None):
    app = AppTest(e)
    _types(e, app, mode != ERR)
    for name, ty_ in BLOCKS:
        app.block(name, ty_)
    check = app.lower()
    return app.finish(_checks(e, app.lo, check, mode == ERR))
