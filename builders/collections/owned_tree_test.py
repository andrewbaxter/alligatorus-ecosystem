"""owned-tree-test.atz: an llvm app exercising a recursive owned structure on record-llvm.atz: a node record
`{v: i32, next: ptr(void)}` (the raw node type is the struct's pointer: a next link converts to and from it with
`ptr_cast`) whose drop dependency is declared (`llvm.func_declare`, at the level that lowers it:
a declaration does not cross a level) before `record.owning` makes the owned node type over it, and given its body
after: it adopts the next node as an owned node, so dropping the
root destroys the whole chain (counted into a cell). The exit status is the number of failed checks.
"""

from .. import target_mb as tm
from ..apps import LLVM, AppTest
from ..memory import destructor
from ..target_mb import conv
from . import record


def module(e):
    app = AppTest(e, LLVM)
    lib = app.lib_v()
    app.setup.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    app.setup.append(e.let("record", e.import_local("record", record.FILE)))
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.let("null_pv", e.call(e.fld(lib, "ref_fn"), e.rec(e.p("ref", e.s("null")), e.p("ty", e.v("t_pv")))))
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    app.block("count", "t_i32", 4)
    app.let(
        "node_s",
        e.call(
            e.fld(lib, "record"),
            e.rec(e.p("v", e.v("t_i32")), e.p("next", e.v("t_pv"))),
        ),
    )
    app.setup.append(e.let("o", e.call(e.fld(e.v("record"), "over"), e.v("node_s"))))
    app.let("node_raw", e.fld(e.v("o"), "raw"))
    app.fn_type("drop_fn_t", ["node_raw"], "t_void")
    check = app.lower()
    app.top.append(e.let("record", e.import_local("record", record.FILE)))
    app.top.append(
        e.let(
            "node_drop",
            e.call(
                e.fld(lib, "func_declare"),
                e.rec(
                    e.p("name", e.s("node_drop")),
                    e.p("params", e.tup(e.s("self"))),
                    e.p("ty", e.v("drop_fn_t")),
                ),
            ),
        )
    )
    app.top.append(
        e.let(
            "nt",
            e.call(
                e.fld(e.v("record"), "owning"),
                e.rec(e.p("struct", e.v("node_s")), e.p("drop", e.v("node_drop"))),
            ),
        )
    )
    app.top.append(e.let("node_new", e.fld(e.v("nt"), "new")))
    # the drop adopts the next node back from its plain pointer (a sys layer's adoption)
    app.top.append(
        e.let(
            "node_own",
            e.fld(e.call(e.fld(e.v("destructor"), "owner_parts"), e.fld(e.v("nt"), "type")), "own"),
        )
    )
    lo = app.lo
    counter = tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))
    null = lo("null_pv")

    def as_raw(pv):
        return conv(e, lo("ptr_cast"), pv, lo("node_raw"))

    def as_node(pv):
        return e.mb.as_(as_raw(pv), lo("node_own"))

    # The drop: counts, then adopts the next node (when there is one) so its drop runs too.
    app.top.append(
        e.let(
            "node_drop",
            e.call(
                e.fld(lib, "func_impl"),
                e.rec(
                    e.p("dep", e.v("node_drop")),
                    e.p(
                        "body",
                        e.stage(
                            e.seq(
                                e.mb.set(counter, e.mb.operator_add(counter, e.n(1))),
                                e.let("nx", e.fld(e.v("self"), "next")),
                                e.if_only(
                                    e.not_(e.eq(e.v("nx"), null)),
                                    e.seq(e.let("__c", as_node(e.v("nx")))),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    def node(v, next_):
        return e.call(lo("node_new"), e.rec(e.p("v", e.n(v)), e.p("next", next_)))

    def forgotten(name):
        return conv(
            e, lo("ptr_cast"), tm.sys_forget(e, e.v(name), e.lower(e.fld(e.v("destructor"), "forget_key"))), lo("t_pv")
        )

    return app.finish(
        [
            e.mb.set(counter, e.n(0)),
            e.seq(
                e.let("a", node(1, null)),
                e.let("b", node(2, forgotten("a"))),
                e.let("c", node(3, forgotten("b"))),
                check(e.eq(e.fld(e.v("c"), "v"), e.n(3))),
                # the chain is reachable through the plain pointers
                check(
                    e.eq(
                        e.fld(as_raw(e.fld(e.v("c"), "next")), "v"),
                        e.n(2),
                    )
                ),
                check(e.eq(counter, e.n(0))),
            ),
            # dropping the root destroyed all three nodes
            check(e.eq(counter, e.n(3))),
        ]
    )
