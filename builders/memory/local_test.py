"""local-test.atz: an llvm app over the public memory surface checking that borrows come only from owned values: a
plain value lent by reference is made owned first (`destructor.local(T)`, an owned type whose destroy does nothing)
and gets the owned binding's tracking. The exit status is the number of failed checks:
- an owned local i32 assigned through a local mutable borrow of it, then in a function taking a mutable borrow of it
  (`seti`), read through a shared borrow in a function (`geti`), and assigned a plain value computed from its own
  (an owned local reads as a copy of its value and takes a plain value of its under);
- an owned local record {n, k}: a field assigned in a function taking a mutable borrow of the record (`setn`), the
  field itself lent to `seti` (a borrow reached from the owned root), and read in a function taking a shared borrow
  (`getn`).

ERR_MODES each build one use that must fail to compile. Over an owned local: `twice` lends it to both mutable parameters
of one call (`pair`), `outlive` moves it out (its binding ends) while a mutable borrow of it is still used. Over plain
values (no owned type: a plain value never converts to a borrow type): `plain_mut` and `plain_ref` borrow a plain local
mutably and shared, `plain_record` lends a plain record to `setn`, `plain_field` a plain record's field to `seti`, and
`plain_param` a plain parameter to `seti`. Its builder is not one of registry.py's `SYS_IMPORTERS`.
"""

from ..llvm.app import fails_check, func, llvm_setup, main_func
from ..eco_mb import p
from ..root_mode import APP, root_mode_finish

ERR_MODES = ["twice", "outlive", "plain_mut", "plain_ref", "plain_record", "plain_field", "plain_param"]


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("llvm"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(e, top)
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    top.append(e.let("rec_t", e.call(e.fld(e.v("llvm"), "record"), e.rec(p("n", e.v("t_i32")), p("k", e.v("t_i32"))))))
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(e.let(name, e.call(e.fld(e.v("destructor"), "local"), e.v(of))))
        top.append(e.let(name + "_own", e.fld(e.v(name), "own")))
    for name, of in [
        ("i32_mut", ("mut_type", "t_i32")),
        ("i32_ref", ("ref_type", "t_i32")),
        ("rec_mut", ("mut_type", "rec_t")),
        ("rec_ref", ("ref_type", "rec_t")),
    ]:
        top.append(e.let(name, e.call(e.fld(e.v("lt"), of[0]), e.v(of[1]))))
    top.append(e.let("seti_fn_t", _fn_t(e, [e.v("i32_mut"), e.v("t_i32")], e.v("t_void"))))
    top.append(e.let("geti_fn_t", _fn_t(e, [e.v("i32_ref")], e.v("t_i32"))))
    top.append(e.let("setn_fn_t", _fn_t(e, [e.v("rec_mut"), e.v("t_i32")], e.v("t_void"))))
    top.append(e.let("getn_fn_t", _fn_t(e, [e.v("rec_ref")], e.v("t_i32"))))
    top.append(e.let("pair_fn_t", _fn_t(e, [e.v("i32_mut"), e.v("i32_mut")], e.v("t_void"))))
    top.append(e.let("i32_fn_t", _fn_t(e, [e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("main_fn_t", _fn_t(e, [], e.v("t_i32"))))

    def lo(name):
        return e.lower(e.v(name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def rec(n, k):
        return e.rec(p("n", i32(n)), p("k", i32(k)))

    def plain(name, params, fn_t, *stmts):
        top.append(func(e, "llvm", "ll", name, params, fn_t, e.seq(*stmts)))

    def pcall(name, *args):
        return e.call(lo(name), args[0] if len(args) == 1 else e.tup(*args))

    plain("seti", ["m", "n"], "seti_fn_t", e.mb.set(e.v("m"), e.v("n")))
    plain("geti", ["m"], "geti_fn_t", e.ret(e.mb.operator_add(e.v("m"), e.n(0))))
    plain("setn", ["m", "n"], "setn_fn_t", e.mb.set(e.fld(e.v("m"), "n"), e.v("n")))
    plain("getn", ["m"], "getn_fn_t", e.ret(e.fld(e.v("m"), "n")))
    plain(
        "pair",
        ["a", "b"],
        "pair_fn_t",
        e.mb.set(e.v("a"), e.mb.operator_add(e.v("a"), e.n(1))),
        e.mb.set(e.v("b"), e.mb.operator_add(e.v("b"), e.n(1))),
    )
    if err is None:
        check = fails_check(e)
        checks = [
            e.let("fails", i32(0)),
            e.seq(
                e.let("x", e.mb.as_(i32(1), lo("i32_l_own"))),
                e.seq(e.let("xm", e.mb.as_(e.v("x"), lo("i32_mut"))), e.mb.set(e.v("xm"), i32(2))),
                check(e.eq(e.v("x"), e.n(2))),
                pcall("seti", e.v("x"), i32(7)),
                check(e.eq(e.v("x"), e.n(7))),
                check(e.eq(pcall("geti", e.v("x")), e.n(7))),
                e.mb.set(e.v("x"), e.mb.operator_add(e.v("x"), e.n(2))),
                check(e.eq(e.v("x"), e.n(9))),
            ),
            e.seq(
                e.let("r", e.mb.as_(e.mb.as_(rec(1, 9), lo("rec_t")), lo("rec_l_own"))),
                pcall("setn", e.v("r"), i32(5)),
                check(e.eq(e.fld(e.v("r"), "n"), e.n(5))),
                pcall("seti", e.fld(e.v("r"), "k"), i32(3)),
                check(e.eq(e.fld(e.v("r"), "k"), e.n(3))),
                check(e.eq(pcall("getn", e.v("r")), e.n(5))),
            ),
            e.ret(e.v("fails")),
        ]
    else:
        bodies = {
            "twice": [e.let("x", e.mb.as_(e.v("n"), lo("i32_l_own"))), pcall("pair", e.v("x"), e.v("x"))],
            "outlive": [
                e.let("x", e.mb.as_(e.v("n"), lo("i32_l_own"))),
                e.let("m", e.mb.as_(e.v("x"), lo("i32_mut"))),
                e.let("z", e.call(e.fld(e.v("x"), "move"), e.tup())),
                pcall("seti", e.v("m"), i32(2)),
            ],
            "plain_mut": [
                e.let("q", e.mb.operator_add(e.v("n"), e.n(0))),
                e.let("qm", e.mb.as_(e.v("q"), lo("i32_mut"))),
                e.mb.set(e.v("qm"), i32(2)),
            ],
            "plain_ref": [
                e.let("q", e.mb.operator_add(e.v("n"), e.n(0))),
                e.let("qr", e.mb.as_(e.v("q"), lo("i32_ref"))),
                e.mb.set(e.v("n"), e.v("qr")),
            ],
            "plain_record": [e.let("s", e.mb.as_(rec(1, 2), lo("rec_t"))), pcall("setn", e.v("s"), i32(5))],
            "plain_field": [e.let("s", e.mb.as_(rec(1, 2), lo("rec_t"))), pcall("seti", e.fld(e.v("s"), "n"), i32(5))],
            "plain_param": [pcall("seti", e.v("n"), i32(5))],
        }
        plain("bad", ["n"], "i32_fn_t", *bodies[err], e.ret(e.v("n")))
        checks = [e.ret(pcall("bad", i32(1)))]
    top.append(main_func(e, "ll", "main_fn_t", e.seq(*checks)))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
