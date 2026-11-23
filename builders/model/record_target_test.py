"""record-target-test.atz (an llvm app): target_mb's `record_target`, the record of runtime values the model
generators make (inarybay's procedure arguments and scope states, model-json's partial and assembled structs, the
object nodes of gen.py), is the record literal's path, so its parts bind and drop as a literal's. A constant function
`rv(x)` makes `{a: x}` through `record_target`; beside each literal, the same record through `rv`: an owned box
element drops with the record's binding (the heap balance check of the test platform fails a leaked box), and a
shared borrow element ends with the record, so the borrowed owner drops after it (a live borrow would refuse the
drop). The app exits 0 (tests/model/record-target-test.att)."""

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import a, body, const_fn, ok_cve, record_target, ret_m


def _lo(e, name):
    return e.lower(e.v(name))


def module(e):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("t_i32", e.fld(e.v("llvm"), "i32")))
    top.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    top.append(e.let("box", e.import_local("box", "box-llvm.atz")))
    top.append(e.let("bi", e.call(e.fld(e.v("box"), "type"), e.v("t_i32"))))
    top.append(e.let("bi_ref", e.fld(e.v("bi"), "ref")))
    top.append(e.let("bi_new", e.fld(e.v("bi"), "new")))
    top.append(e.let("d", e.define()))
    const_fn(
        e,
        top,
        "rv_b",
        "record_target_test.rv",
        body(
            e,
            e.let(
                "fields",
                e.map_new(
                    e.mb.types_constkey(),
                    e.call(e.mb.types_eresult(), e.mb.types_cve()),
                    e.p("a", e.eresult_ok(e.mb.types_cve(), a(e, "argument"))),
                ),
            ),
            ret_m(e, ok_cve(e, record_target(e, e.v("fields")))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.let("rv", e.fld(e.v("rv_b"), "func")))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def new(n):
        return e.call(_lo(e, "bi_new"), i32(n))

    def ref(v):
        return e.mb.as_(v, _lo(e, "bi_ref"))

    def rv(x):
        return e.call(_lo(e, "rv"), x)

    main = e.seq(
        e.seq(e.let("r1", e.rec(e.p("a", new(1))))),
        e.seq(e.let("r2", rv(new(2)))),
        e.let("x", new(3)),
        e.seq(e.let("r3", e.rec(e.p("a", ref(e.v("x")))))),
        e.seq(e.let("r4", rv(ref(e.v("x"))))),
        e.ret(i32(0)),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(main)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
