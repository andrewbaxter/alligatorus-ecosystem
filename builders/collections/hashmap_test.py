"""hashmap-test.atz: an llvm app exercising map and set (`map-llvm.atz`, `set-llvm.atz`) with i32 keys, then with owned
block keys (destructor.atz, a destroy counting into a cell; a key is a block's identity, its address): `add`/`put` move
the key in, a present key drops the one passed, lookups take a borrow of the key type (a raw address converts to one
unchecked, lifetimes-sys's `unchecked`), and `remove` and `clear` destroy the stored keys. The app exits with the number
of failed checks (37)."""

from .. import target_mb as tm
from ..apps import LLVM, AppTest, opt_ptr_value, typed_func_dep

COUNT = 200


def module(e):
    app = AppTest(e, LLVM)
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(app.lib_v(), "ptr_cast"))
    app.block("count", "t_i32", 4)
    check = app.lower()
    app.sibling("map")
    app.sibling("set")
    top = app.top
    lo = app.lo
    lib = e.v(app.lib)
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("imap", e.call(e.fld(e.v("map"), "type"), e.tup(e.v("t_i32"), e.v("t_i32")))))
    top.append(e.let("iset", e.call(e.fld(e.v("set"), "type"), e.v("t_i32"))))
    for tname in ["imap", "iset"]:
        for f in ["type", "new"]:
            top.append(e.let(tname + "_" + f, e.fld(e.v(tname), f)))

    def cell():
        return tm.ptr_at(e, tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))

    # the owned block: its destroy counts into the cell (the block itself is a test's identity key, owned by several
    # keys in turn: the test frees it at the end)
    top.append(
        typed_func_dep(
            e, lib, "destroy", ["p"], ["t_pv"], "t_void", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))
        )
    )
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(lo("destroy"), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "ref", "own"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    # a raw address re-enters as a borrow only unchecked (lifetimes-sys's `unchecked`): the lookups' keys
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("blk_ref_raw", tm.sys_unchecked(e, e.v("lt"), e.v("blk_ref"))))
    top.append(e.let("oset", e.call(e.fld(e.v("set"), "type"), e.v("blk_type"))))
    top.append(e.let("omap", e.call(e.fld(e.v("map"), "type"), e.tup(e.v("blk_type"), e.v("t_i32")))))
    for tname in ["oset", "omap"]:
        top.append(e.let(tname + "_new", e.fld(e.v(tname), "new")))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def malloc():
        return e.call(e.fld(lo("c"), "malloc"), e.n(16))

    def own(ptr):
        return e.mb.as_(e.v(ptr), lo("blk_own"))

    def ref(ptr):
        return e.mb.as_(e.v(ptr), lo("blk_ref_raw"))

    def got(m, key):
        return opt_ptr_value(e, lo, method(m, "get", key))

    owned = [
        e.mb.set(cell(), e.n(0)),
        e.let("p1", malloc()),
        e.let("p2", malloc()),
        e.let("os", e.call(lo("oset_new"), e.tup())),
        # the set: two blocks moved in, looked up by address, one removed (destroyed), the rest cleared (destroyed)
        e.seq(
            e.let("b1", own("p1")),
            e.let("b2", own("p2")),
            method("os", "add", e.v("b1")),
            method("os", "add", e.v("b2")),
        ),
        check(e.eq(e.fld(e.v("os"), "len"), e.n(2))),
        check(method("os", "has", ref("p1"))),
        check(e.eq(cell(), e.n(0))),
        check(method("os", "remove", ref("p1"))),
        check(e.eq(cell(), e.n(1))),
        check(e.not_(method("os", "has", ref("p1")))),
        check(e.eq(e.fld(e.v("os"), "len"), e.n(1))),
        # adding a present key drops the one passed and keeps the stored one
        e.seq(e.let("b2b", own("p2")), method("os", "add", e.v("b2b"))),
        check(e.eq(cell(), e.n(2))),
        check(e.eq(e.fld(e.v("os"), "len"), e.n(1))),
        method("os", "clear", e.tup()),
        check(e.eq(cell(), e.n(3))),
        check(e.eq(e.fld(e.v("os"), "len"), e.n(0))),
        # the map: a key put twice keeps the stored key, drops the one passed and takes the new value
        e.let("om", e.call(lo("omap_new"), e.tup())),
        e.seq(
            e.let("b3", own("p1")),
            e.let("b3b", own("p1")),
            e.let("b4", own("p2")),
            method("om", "put", e.v("b3"), e.n(7)),
            method("om", "put", e.v("b4"), e.n(8)),
            check(e.eq(cell(), e.n(3))),
            method("om", "put", e.v("b3b"), e.n(9)),
            check(e.eq(cell(), e.n(4))),
        ),
        check(e.eq(got("om", ref("p1")), e.n(9))),
        check(e.eq(got("om", ref("p2")), e.n(8))),
        check(e.eq(e.fld(e.v("om"), "len"), e.n(2))),
        check(method("om", "remove", ref("p2"))),
        check(e.eq(cell(), e.n(5))),
        check(e.eq(got("om", ref("p2")), e.n(-1))),
        method("om", "clear", e.tup()),
        check(e.eq(cell(), e.n(6))),
        e.call(e.fld(lo("c"), "free"), e.v("p1")),
        e.call(e.fld(lo("c"), "free"), e.v("p2")),
    ]

    return app.finish(
        [
            e.seq(
                e.let("mp", e.call(lo("imap_new"), e.tup())),
                app.counted_loop(
                    "fill",
                    COUNT,
                    method("mp", "put", e.v("i"), e.mb.operator_mul(e.v("i"), e.n(3))),
                ),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT))),
                check(method("mp", "has", e.n(150))),
                check(
                    e.eq(
                        got("mp", e.n(7)),
                        e.n(21),
                    )
                ),
                check(
                    e.eq(
                        got("mp", e.n(500)),
                        e.n(-1),
                    )
                ),
                check(e.not_(method("mp", "has", e.n(500)))),
                check(method("mp", "remove", e.n(100))),
                check(e.not_(method("mp", "has", e.n(100)))),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT - 1))),
                method("mp", "put", e.n(100), e.n(5)),
                check(
                    e.eq(
                        got("mp", e.n(100)),
                        e.n(5),
                    )
                ),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT))),
                check(e.not_(method("mp", "remove", e.n(999)))),
                method("mp", "clear", e.tup()),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(0))),
                check(e.not_(method("mp", "has", e.n(7)))),
                e.let("st", e.call(lo("iset_new"), e.tup())),
                app.counted_loop("fills", 50, method("st", "add", e.v("i"))),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(50))),
                check(method("st", "has", e.n(25))),
                check(method("st", "remove", e.n(25))),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(49))),
                check(e.not_(method("st", "has", e.n(25)))),
                method("st", "add", e.n(25)),
                method("st", "add", e.n(25)),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(50))),
                *owned,
            )
        ]
    )
