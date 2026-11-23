"""loans-test.atz (an llvm app): owned results of lifetime functions (lifetimes.atz's
`call_of`) holding loans on their borrowed arguments (an owned value whose type holds loans, destructor.atz). A
block (destructor.atz, a destroy counting into a cell) is passed to `pend`, a lifetime function taking a shared borrow
of it and returning an owned record holding its plain pointer, or to `pendm`, the same over a mutable borrow; each
step is bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0,
else the number of the first step whose count was wrong. The steps: a result held while its block lives, results
bound in each round of a loop a branch leaves, a result moved to another binding, a result reassigned with another
over the same block, in one branch only, a result as a temporary, the block moved out once the result is dropped, a
borrow result of `idf` (returning its mutable borrow) passed to a plain function and the block moved out after the
call (the call borrows it for its duration only); matches on the borrow `ido` returns of an owned option of blocks
(a reference without a root, its loans on the option): every arm ends them, the `none` arm (its unit payload reaches
nothing) and the `some` arm (its payload binding drops), with and without a fallback, so the option moves out after
the match (`match_*`), and the `none` arm borrows the option mutably again inside the match (`match_arm`).

ERR_<step> builds one step that must fail to compile: the block moved out while a result lives (`move`),
reassigned (`set`) or borrowed mutably (`mut`) while a result holds a shared loan on it, read while a result holds a
mutable loan on it (`read`), a result passed where an owned record without its loans is taken (`pass`) or bound as
that type (`typed`), the block reassigned while a result moved on from the first still lives (`moved`), a result
reassigned with one over another block in one branch only (`branch`), and a result carried out of the block holding
its argument (`escape`: the block drops while the result, whose loans were registered at the call, lives), as is a
borrow result of a lifetime function (`escape_borrow`: `idf`, returning its mutable borrow); through the borrow a
lifetime function returns of a record (a reference without a root), its plain field assigned through the shared one
(`wrap_set`) and its owned field passed where an owned block is taken (`wrap_take`: a borrow of the field); a call's
argument borrows coexist (each is held for the call, as every target's call holds them), so one block passed to `pair`
(a mutable borrow and a shared one) as both arguments (`overlap`), or to `pairm` (two mutable borrows) twice (`twice`),
is refused, while two blocks passed to `pair` build and run (`pair2`).
"""

from .. import target_mb as tm
from ..llvm.app import lifetime_func_deps, typed_func_dep
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERR_STEPS = [
    "move",
    "set",
    "mut",
    "read",
    "pass",
    "typed",
    "moved",
    "branch",
    "escape",
    "escape_borrow",
    "wrap_set",
    "wrap_take",
    "wrap_bound",
    "overlap",
    "twice",
]
# the run's steps in order, each with the destroys it adds
RUN_STEPS = [
    ("hold", 1),
    ("loop", 1),
    ("moveon", 1),
    ("reset", 1),
    ("branch1", 1),
    ("tmp", 1),
    ("after", 1),
    ("pass_borrow", 1),
    ("wrap_mut", 1),
    ("wrap_read", 1),
    ("view", 1),
    ("match_unit", 1),
    ("match_some", 1),
    ("match_else", 1),
    ("match_else_some", 1),
    ("match_arm", 1),
    ("pair2", 2),
]


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    lib = e.v("llvm")
    for t in ["i32", "void"]:
        top.append(e.let("t_" + t, e.fld(lib, t)))
    top.append(e.let("t_pv", e.call(e.fld(lib, "ptr"), e.v("t_void"))))
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(e.let("main_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))))))
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(lib, "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), e.p("ty", e.v("t_i32"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    def fn_dep(name, params, param_types, ret, body_):
        return typed_func_dep(e, lib, name, params, param_types, ret, body_)

    top.append(
        fn_dep(
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            e.seq(e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))), e.call(e.fld(_lo(e, "c"), "free"), e.v("p"))),
        )
    )
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own", "ref", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    # the result: an owned record holding the block's plain pointer (the loan keeps the block alive)
    top.append(e.let("rec_t", e.call(e.fld(lib, "record"), e.rec(e.p("b", e.v("t_pv")), e.p("x", e.v("t_i32"))))))
    top.append(fn_dep("rsink", ["q"], ["rec_t"], "t_void", e.seq()))
    top.append(
        e.let(
            "prec",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("rec_t")), e.p("destroy", e.stage(e.call(e.lower(e.v("rsink")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(e.let("prec_" + f, e.fld(e.v("prec"), f)))
    top.append(fn_dep("bsink", ["q"], ["blk_type"], "t_void", e.seq()))
    top.append(fn_dep("keep", ["q"], ["prec_type"], "t_void", e.seq()))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes-sys.atz")))

    def result(b):
        return e.seq(
            e.ret(
                e.mb.as_(
                    e.rec(
                        e.p("b", tm.sys_raw(e, b, e.lower(e.fld(e.v("destructor"), "raw_key")))),
                        e.p("x", e.mb.as_(e.n(1), _lo(e, "t_i32"))),
                    ),
                    _lo(e, "prec_own"),
                )
            )
        )

    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "pend", ["b"], ["blk_ref"], "prec_type", result(e.v("b"))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "pendm", ["b"], ["blk_mut"], "prec_type", result(e.v("b"))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "idf", ["b"], ["blk_mut"], "blk_mut", e.seq(e.ret(e.v("b")))))
    # two borrowed parameters: a mutable one and a shared one, and two mutable ones (the call's holds of its
    # argument borrows coexist, so both over one block are refused)
    top.extend(
        lifetime_func_deps(e, lib, e.v("lt"), "pair", ["a", "b"], ["blk_mut", "blk_ref"], "prec_type", result(e.v("a")))
    )
    top.extend(
        lifetime_func_deps(
            e, lib, e.v("lt"), "pairm", ["a", "b"], ["blk_mut", "blk_mut"], "prec_type", result(e.v("a"))
        )
    )
    top.append(fn_dep("msink", ["q"], ["blk_mut"], "t_void", e.seq()))
    # a record of a plain field and an owned one, and lifetime functions returning their borrow of it (references
    # without a root: what is reached through them is wrapped at the borrow's kind)
    top.append(e.let("record", e.import_local("record", "record-llvm.atz")))
    top.append(
        e.let(
            "hrec",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(e.p("fields", e.rec(e.p("n", e.v("t_i32")), e.p("b", e.v("blk_type"))))),
            ),
        )
    )
    for f in ["new", "ref", "mut"]:
        top.append(e.let("hrec_" + f, e.fld(e.v("hrec"), f)))
    # a library's handle type over the record's mutable borrow (view-test-lib-llvm.atz)
    top.append(e.let("view", e.import_local("view", "view-test-lib-llvm.atz")))
    top.append(e.let("hrec_view", e.call(e.fld(e.v("view"), "of"), e.v("hrec_mut"))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "idr", ["h"], ["hrec_ref"], "hrec_ref", e.seq(e.ret(e.v("h")))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "idm", ["h"], ["hrec_mut"], "hrec_mut", e.seq(e.ret(e.v("h")))))

    # an option of blocks and a lifetime function returning its mutable borrow (a reference without a root: a match on
    # the result reaches the payload through it)
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("ob", e.call(e.fld(e.v("option"), "type"), e.v("blk_type"))))
    for f in ["some", "none", "mut"]:
        top.append(e.let("ob_" + f, e.fld(e.v("ob"), f)))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "ido", ["o"], ["ob_mut"], "ob_mut", e.seq(e.ret(e.v("o")))))

    def block():
        return e.mb.as_(e.call(e.fld(_lo(e, "c"), "malloc"), e.n(16)), _lo(e, "blk_own"))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def fail(code):
        return e.if_only(e.eq(e.v("fails"), i32(0)), e.mb.set(e.v("fails"), i32(code)))

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def move(name):
        return e.call(e.fld(e.v(name), "move"), e.tup())

    def rounds(*body):
        """Three rounds of `body`, left by a branch."""
        return e.seq(
            e.let("i", i32(0)),
            e.mb.labeled(
                "rounds",
                e.mb.loop(
                    e.seq(
                        *body,
                        e.if_only(e.mb.operator_ge(e.v("i"), e.n(2)), e.mb.return_label("rounds")),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    )
                ),
            ),
        )

    steps = {
        "hold": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x")))),
        "loop": e.seq(e.let("x", block()), rounds(e.let("r", call("pend", e.v("x"))))),
        "moveon": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.let("r2", move("r"))),
        "reset": e.seq(
            e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.mb.set(e.v("r"), call("pend", e.v("x")))
        ),
        "branch1": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.if_only(e.eq(cell(), e.n(4)), e.mb.set(e.v("r"), call("pend", e.v("x")))),
        ),
        "tmp": e.seq(e.let("x", block()), call("pend", e.v("x"))),
        "after": e.seq(e.let("x", block()), e.seq(e.let("r", call("pendm", e.v("x")))), call("bsink", move("x"))),
        # the errors
        "move": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), call("bsink", move("x"))),
        "set": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.mb.set(e.v("x"), block())),
        "mut": e.seq(
            e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.let("w", e.mb.as_(e.v("x"), _lo(e, "blk_mut")))
        ),
        "read": e.seq(
            e.let("x", block()), e.let("r", call("pendm", e.v("x"))), e.let("w", e.mb.as_(e.v("x"), _lo(e, "blk_ref")))
        ),
        "pass": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), call("keep", move("r"))),
        "typed": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.let("q", e.mb.as_(move("r"), _lo(e, "prec_type"))),
        ),
        "moved": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.let("r2", move("r")),
            e.mb.set(e.v("x"), block()),
        ),
        "branch": e.seq(
            e.let("x", block()),
            e.let("y", block()),
            e.let("r", call("pend", e.v("x"))),
            e.if_only(e.eq(cell(), e.n(0)), e.mb.set(e.v("r"), call("pend", e.v("y")))),
        ),
    }

    steps["escape"] = e.seq(
        e.let("r", e.mb.labeled("lb", e.seq(e.let("x", block()), e.mb.return_to("lb", call("pend", e.v("x")))))),
    )
    steps["pass_borrow"] = e.seq(e.let("x", block()), call("msink", call("idf", e.v("x"))), call("bsink", move("x")))
    steps["escape_borrow"] = e.seq(
        e.let("r", e.mb.labeled("lb", e.seq(e.let("x", block()), e.mb.return_to("lb", call("idf", e.v("x")))))),
    )

    def hrec():
        return e.call(_lo(e, "hrec_new"), e.rec(e.p("n", i32(1)), e.p("b", block())))

    # the plain field assigned through the shared result (its place is a shared borrow)
    steps["wrap_set"] = e.seq(e.let("x", hrec()), e.mb.set(e.fld(call("idr", e.v("x")), "n"), i32(5)))
    # the owned field passed where an owned block is taken through the mutable result (a borrow of the record's
    # field: nothing moves out of the record through a reference)
    steps["wrap_take"] = e.seq(e.let("x", hrec()), call("bsink", e.fld(call("idm", e.v("x")), "b")))
    # the controls: a borrow a lifetime function returns, accessed as a temporary, holds its loans as long as what
    # is reached through it lives (to the end of the statement here): the record is used again after the
    # assignment through it, after a read through it in a condition, and dropped at the end
    steps["wrap_mut"] = e.seq(
        e.let("x", hrec()),
        e.mb.set(e.fld(call("idm", e.v("x")), "n"), i32(5)),
        e.seq(e.let("w", e.mb.as_(e.v("x"), _lo(e, "hrec_ref")))),
        e.mb.set(e.fld(call("idm", e.v("x")), "n"), i32(6)),
    )
    steps["wrap_read"] = e.seq(
        e.let("x", hrec()),
        e.if_only(e.eq(e.fld(call("idr", e.v("x")), "n"), i32(1)), e.mb.set(e.fld(call("idm", e.v("x")), "n"), i32(2))),
        e.let("w", e.mb.as_(e.v("x"), _lo(e, "hrec_mut"))),
    )
    # a borrow binding loaded and converted to a handle over its type (a library's view of the record): the load's
    # reservation ends at the conversion, so the binding drops at its block's end and the record is used after
    steps["view"] = e.seq(
        e.let("x", hrec()),
        e.seq(
            e.let("m", e.mb.as_(e.v("x"), _lo(e, "hrec_mut"))),
            e.let("v", e.mb.as_(e.v("m"), _lo(e, "hrec_view"))),
            e.mb.set(e.fld(e.v("v"), "n"), i32(3)),
        ),
        e.mb.set(e.fld(call("idm", e.v("x")), "n"), i32(4)),
    )
    # a match on the result: every arm ends the result's loans, the arm binding no payload (a unit variant's) and
    # the arm whose payload binding drops alike, so the option moves out after the match
    for name, ctor, arg in [("match_unit", "ob_none", e.tup()), ("match_some", "ob_some", block())]:
        steps[name] = e.seq(
            e.let("x", call(ctor, arg)),
            e.match_of(call("ido", e.v("x")), "v", None, e.p("some", e.seq()), e.p("none", e.seq())),
            e.let("y", move("x")),
            e.match_of(
                move("y"),
                "v",
                None,
                e.p("some", e.seq()),
                e.p("none", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))),
            ),
        )
    for name, ctor, arg in [("match_else", "ob_none", e.tup()), ("match_else_some", "ob_some", block())]:
        steps[name] = e.seq(
            e.let("x", call(ctor, arg)),
            e.match_of(call("ido", e.v("x")), "v", e.seq(), e.p("some", e.seq())),
            e.let("y", move("x")),
            e.match_of(
                move("y"),
                "v",
                None,
                e.p("some", e.seq()),
                e.p("none", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))),
            ),
        )
    steps["match_arm"] = e.seq(
        e.let("x", call("ob_none", e.tup())),
        e.match_of(
            call("ido", e.v("x")),
            "v",
            None,
            e.p("some", e.seq()),
            e.p(
                "none",
                e.seq(
                    e.let("w", e.mb.as_(e.v("x"), _lo(e, "ob_mut"))),
                    e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
                ),
            ),
        ),
    )
    # one block as both arguments of a call: its mutable borrow and its shared one (`pair`), or two mutable ones
    # (`pairm`), are held for the call together and conflict; two blocks are two unrelated paths
    steps["overlap"] = e.seq(e.let("x", block()), e.let("r", call("pair", e.v("x"), e.v("x"))))
    steps["twice"] = e.seq(e.let("x", block()), e.let("r", call("pairm", e.v("x"), e.v("x"))))
    steps["pair2"] = e.seq(e.let("x", block()), e.let("y", block()), e.let("r", call("pair", e.v("x"), e.v("y"))))
    # a reference reached through the result and bound holds the loans: the record cannot move while it lives
    steps["wrap_bound"] = e.seq(
        e.let("x", hrec()),
        e.let("r", e.mb.as_(e.fld(call("idm", e.v("x")), "b"), _lo(e, "blk_mut"))),
        e.let("y", move("x")),
    )
    stmts = [e.let("fails", i32(0))]
    if err is not None:
        stmts.append(steps[err])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            stmts.append(steps[name])
            total += delta
            stmts.append(e.if_only(e.not_(e.eq(cell(), e.n(total))), fail(number)))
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
                    e.p("body", e.stage(e.seq(*stmts, e.ret(e.v("fails"))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(IR if err is not None else mode, e, e.v("platform"), e.v("ll")))
    return top
