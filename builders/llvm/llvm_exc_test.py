"""llvm-exc-test.atz: an app checking exceptions on the llvm target (exc.py): a function declared to throw
(`llvm.fn_throws`) throwing with `llvm.throw`, caught by its caller in a valued `try`; a `finally` on the normal and
the exceptional path; an owned value (destructor.atz) dropped while the exception unwinds through a frame that does
not catch; a callee's exception converted to the caller's wider exception type on its way up; a void throwing
function and a rethrow from a catch; exceptions that drop (an owned block counted into `drops`, a union whose
`Part` payload owns a byte vec): swallowed, caught and read (matched by move), through a caller of the same exception
type, rethrown from a catch, through a `finally` and a frame's owned token, thrown straight to the try's own catch
(the heap balance check of the test platform catches a leak, a double drop crashes); the exit status is the number of
failed checks.

`err_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build failure.
"""

from .. import target_mb as tm
from .app import fails_check, func, llvm_setup
from ..root_mode import APP, root_mode_finish


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(e, top)
    top.append(e.let("t_i64", e.fld(e.v("llvm"), "i64")))
    top.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    for name, params, ret, throws in [
        ("check_fn_t", ["t_i32"], "t_i32", "t_i32"),
        ("wide_fn_t", ["t_i32"], "t_i64", "t_i64"),
        ("vcheck_fn_t", ["t_i32"], "t_void", "t_i32"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn_throws"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                        e.p("throws", e.v(throws)),
                    ),
                ),
            )
        )
    top.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def throw(v):
        return e.call(lof("llvm", "throw"), v)

    def try_(body_, name, exc_t, catch_body, finally_=None):
        return e.mb.try_catch_finally(body_, (name, exc_t, catch_body), finally_)

    n = e.v("n")
    # check(n): n, or throws n when n is over 2.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "check",
            ["n"],
            "check_fn_t",
            e.seq(e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)), e.ret(n)),
        )
    )
    # An owned i32 token whose destroy counts into `drops`.
    top.append(
        e.let(
            "drops",
            e.call(e.fld(e.v("llvm"), "alloc_dep"), e.rec(e.p("name", e.s("drops")), e.p("ty", e.v("t_i32")))),
        )
    )

    def drops():
        return tm.ptr_at(e, e.call(lo("drops"), e.tup()), e.n(0))

    def fins():
        return tm.ptr_at(e, e.call(lo("fins"), e.tup()), e.n(0))

    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(
        e.let(
            "tok_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_i32")),
                    e.p("destroy", e.stage(e.mb.set(drops(), e.mb.operator_add(drops(), e.n(1))))),
                ),
            ),
        )
    )
    top.append(e.let("own_tok", e.fld(e.v("tok_r"), "own")))
    top.append(
        e.let(
            "ttok_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn_throws"),
                e.rec(
                    e.p("params", e.tup(e.fld(e.v("tok_r"), "type"), e.v("t_i32"))),
                    e.p("ret", e.v("t_i32")),
                    e.p("throws", e.v("t_i32")),
                ),
            ),
        )
    )
    # An owned pointer block whose destroy counts into `drops` too and frees it (a union payload needs a zero: pointers
    # have one).
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_void"))))
    top.append(e.let("t_i1", e.fld(e.v("llvm"), "i1")))
    top.append(e.let("t_usize", e.fld(e.v("llvm"), "usize")))
    top.append(e.let("t_i8", e.fld(e.v("llvm"), "i8")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_pv")),
                    e.p(
                        "destroy",
                        e.stage(
                            e.seq(
                                e.mb.set(drops(), e.mb.operator_add(drops(), e.n(1))),
                                e.call(lof("c", "free"), e.v("self")),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(e.let("blk_type", e.fld(e.v("blk"), "type")))
    top.append(e.let("blk_own", e.fld(e.v("blk"), "own")))
    # A union whose `Part` payload is an owned byte vec, a vec of it, and an owned record holding the vec and a block
    # (the element place borrowed shared and matched through the borrow, inside a throwing function taking the record).
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("bv", e.call(e.fld(e.v("vec"), "type"), e.v("t_i8"))))
    for f in ["type", "new"]:
        top.append(e.let("bv_" + f, e.fld(e.v("bv"), f)))
    top.append(e.let("union", e.import_local("union", "union-llvm.atz")))
    top.append(e.let("ud", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s("Part"), e.s("End")))))
    top.append(
        e.let(
            "ui",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v("ud"), "raw")),
                    e.p("payloads", e.rec(e.p("Part", e.v("bv_type")), e.p("End", e.fld(e.v("llvm"), "unit")))),
                ),
            ),
        )
    )
    top.append(e.let("u_part", e.call(e.fld(e.fld(e.v("ui"), "make"), "get"), e.s("Part"))))
    top.append(e.let("u_end", e.call(e.fld(e.fld(e.v("ui"), "make"), "get"), e.s("End"))))
    top.append(e.let("u_t", e.fld(e.v("ui"), "type")))
    top.append(e.let("u_ref", e.fld(e.v("ui"), "ref")))
    top.append(e.let("uv", e.call(e.fld(e.v("vec"), "type"), e.v("u_t"))))
    for f in ["type", "new", "ref"]:
        top.append(e.let("uv_" + f, e.fld(e.v("uv"), f)))
    top.append(
        e.let(
            "name_t",
            e.call(
                e.fld(e.v("llvm"), "record"),
                e.rec(e.p("labels", e.v("uv_type")), e.p("tok", e.v("blk_type"))),
            ),
        )
    )
    top.append(
        e.let(
            "tvec_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn_throws"),
                e.rec(
                    e.p("params", e.tup(e.v("name_t"), e.v("t_i32"))),
                    e.p("ret", e.v("t_i32")),
                    e.p("throws", e.v("t_i32")),
                ),
            ),
        )
    )

    def labels_at():
        return e.mb.as_(e.call(e.fld(e.fld(e.v("v"), "labels"), "at"), e.v("i")), lo("u_ref"))

    def i1(b):
        return e.mb.as_(e.b(b), lo("t_i1"))

    # tvec(v, n): takes the record; for each label, matched through a shared borrow of its place: whether it is the
    # end (a match with a fallback), then by variant: holding the `Part` payload reference (its fields read), throws
    # n when n is over 2. The record (its vec, the payloads and the block) drops once on either path.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "tvec",
            ["v", "n"],
            "tvec_fn_t",
            e.seq(
                e.let("i", e.mb.as_(e.n(0), lo("t_usize"))),
                e.let("an", e.fld(e.fld(e.v("v"), "labels"), "len")),
                e.mb.labeled(
                    "al",
                    e.foreach(
                        lof("llvm", "loop"),
                        "_",
                        e.seq(
                            e.if_only(e.not_(e.mb.operator_lt(e.v("i"), e.v("an"))), e.mb.return_label("al")),
                            e.let("is_end", e.match_of(labels_at(), "__lb", i1(False), e.p("End", i1(True)))),
                            e.match_of(
                                labels_at(),
                                "p",
                                None,
                                e.p(
                                    "Part",
                                    e.seq(
                                        e.let("vs", e.v("p")),
                                        e.let("sn", e.fld(e.v("vs"), "len")),
                                        e.let("sd", e.fld(e.call_m(e.v("vs"), "slice", e.tup()), "data")),
                                        e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)),
                                    ),
                                ),
                                e.p("End", e.seq()),
                            ),
                            e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                        ),
                    ),
                ),
                e.ret(n),
            ),
        )
    )
    top.append(
        e.let(
            "tvec2_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn_throws"),
                e.rec(
                    e.p("params", e.tup(e.v("uv_type"), e.v("t_i32"))),
                    e.p("ret", e.v("t_i32")),
                    e.p("throws", e.v("t_i32")),
                ),
            ),
        )
    )

    # Functions throwing an owned value: the counted block, the union whose `Part` payload owns a byte vec.
    for name, throws in [("ofn_t", "blk_type"), ("ufn_t", "u_t")]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn_throws"),
                    e.rec(e.p("params", e.tup(e.v("t_i32"))), e.p("ret", e.v("t_i32")), e.p("throws", e.v(throws))),
                ),
            )
        )
    # finally runs, counted
    top.append(
        e.let("fins", e.call(e.fld(e.v("llvm"), "alloc_dep"), e.rec(e.p("name", e.s("fins")), e.p("ty", e.v("t_i32")))))
    )

    def vec_at():
        return e.mb.as_(e.call(e.fld(e.v("v"), "at"), e.v("i")), lo("u_ref"))

    # tvec2(v, n): the same over the vec itself taken (its elements matched through a borrow of their place).
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "tvec2",
            ["v", "n"],
            "tvec2_fn_t",
            e.seq(
                e.let("i", e.mb.as_(e.n(0), lo("t_usize"))),
                e.let("an", e.fld(e.v("v"), "len")),
                e.mb.labeled(
                    "al",
                    e.foreach(
                        lof("llvm", "loop"),
                        "_",
                        e.seq(
                            e.if_only(e.not_(e.mb.operator_lt(e.v("i"), e.v("an"))), e.mb.return_label("al")),
                            e.match_of(
                                vec_at(),
                                "p",
                                None,
                                e.p(
                                    "Part",
                                    e.seq(
                                        e.let("vs", e.v("p")),
                                        e.let("sn", e.fld(e.v("vs"), "len")),
                                        e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)),
                                    ),
                                ),
                                e.p("End", e.seq()),
                            ),
                            e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                        ),
                    ),
                ),
                e.ret(n),
            ),
        )
    )
    # ttok(t, n): takes the token (dropped once, as it returns or throws); throws n when n is over 2, else n.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "ttok",
            ["t", "n"],
            "ttok_fn_t",
            e.seq(e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)), e.ret(n)),
        )
    )
    # held(n): a token bound before a try whose body moves it into ttok(t, n); the catch rethrows (the token is
    # ttok's on the exception edge too: no drop here).
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "held",
            ["n"],
            "check_fn_t",
            e.seq(
                e.let("t", e.mb.as_(n, lo("own_tok"))),
                e.ret(try_(e.call(lo("ttok"), e.tup(e.v("t"), n)), "err", lo("t_i32"), throw(e.v("err")))),
            ),
        )
    )
    # mid(n): holds a token while calling check(n) (no catch: the token drops as the exception unwinds); check(n) + 1.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "mid",
            ["n"],
            "check_fn_t",
            e.seq(
                e.let("tok", e.mb.as_(n, lo("own_tok"))),
                e.ret(e.mb.operator_add(e.call(lo("check"), n), e.n(1))),
            ),
        )
    )
    # wide(n): check(n) as i64; check's i32 exception converts to wide's i64 one on its way up.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "wide",
            ["n"],
            "wide_fn_t",
            e.seq(e.ret(e.mb.as_(e.call(lo("check"), n), lo("t_i64")))),
        )
    )
    # vcheck(n): throws n when n is over 2, else nothing.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "vcheck",
            ["n"],
            "vcheck_fn_t",
            e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)),
        )
    )
    # rethrow(n): vcheck(n) then 0, or its exception plus one, thrown again from the catch.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "rethrow",
            ["n"],
            "check_fn_t",
            e.seq(
                e.let(
                    "r",
                    try_(
                        e.seq(e.call(lo("vcheck"), n), e.ret(i32(0))),
                        "err",
                        lo("t_i32"),
                        throw(e.mb.operator_add(e.v("err"), e.n(1))),
                    ),
                ),
                e.ret(e.v("r")),
            ),
        )
    )
    # othrow(n): n, or throws a fresh owned block when n is over 2.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "othrow",
            ["n"],
            "ofn_t",
            e.seq(
                e.if_only(
                    e.mb.operator_gt(n, e.n(2)), throw(e.mb.as_(e.call(lof("c", "malloc"), e.n(16)), lo("blk_own")))
                ),
                e.ret(n),
            ),
        )
    )
    # opass(n): othrow(n) + 1 (the owned exception passes through unconverted).
    top.append(
        func(e, "llvm", "ll", "opass", ["n"], "ofn_t", e.seq(e.ret(e.mb.operator_add(e.call(lo("othrow"), n), e.n(1)))))
    )
    # orethrow(n): othrow(n), its exception caught and thrown again (moved out of the catch binding).
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "orethrow",
            ["n"],
            "ofn_t",
            e.seq(
                e.let("r", try_(e.call(lo("othrow"), n), "err", lo("blk_type"), throw(e.v("err")))),
                e.ret(e.v("r")),
            ),
        )
    )
    # uthrow(n): n, or throws `Part` of a byte vec holding n (which the throwing path moves into the exception, the
    # normal path drops) when n is over 2.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "uthrow",
            ["n"],
            "ufn_t",
            e.seq(
                e.let("sb", e.call(lo("bv_new"), e.tup())),
                e.call(e.fld(e.v("sb"), "push"), e.call(e.fld(n, "wrap"), lo("t_i8"))),
                e.if_only(e.mb.operator_gt(n, e.n(2)), throw(e.call(lo("u_part"), e.v("sb")))),
                e.ret(n),
            ),
        )
    )
    # upass(n): uthrow(n) + 1.
    top.append(
        func(e, "llvm", "ll", "upass", ["n"], "ufn_t", e.seq(e.ret(e.mb.operator_add(e.call(lo("uthrow"), n), e.n(1)))))
    )
    # ufin(n): holds a token while uthrow(n) runs in a try with only a finally (counting into `fins`): the exception
    # passes through the finally and the token's drop on its way up.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "ufin",
            ["n"],
            "ufn_t",
            e.seq(
                e.let("tok", e.mb.as_(n, lo("own_tok"))),
                e.let(
                    "r",
                    e.mb.try_catch_finally(
                        e.call(lo("uthrow"), n),
                        None,
                        e.mb.set(fins(), e.mb.operator_add(fins(), e.n(1))),
                    ),
                ),
                e.ret(e.v("r")),
            ),
        )
    )
    # urethrow(n): uthrow(n), its exception caught and thrown again.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "urethrow",
            ["n"],
            "ufn_t",
            e.seq(
                e.let("r", try_(e.call(lo("uthrow"), n), "err", lo("u_t"), throw(e.v("err")))),
                e.ret(e.v("r")),
            ),
        )
    )

    def part_value():
        """The caught union `err` (moved out of the catch binding) matched: `Part`'s vec length * 100 + its first
        byte, `End` 0."""
        pv = e.v("p")
        return e.match_of(
            e.call(e.fld(e.v("err"), "move"), e.tup()),
            "p",
            None,
            e.p(
                "Part",
                e.mb.operator_add(
                    e.mb.operator_mul(e.call(e.fld(e.fld(pv, "len"), "wrap"), lo("t_i32")), e.n(100)),
                    e.mb.as_(e.call(e.fld(pv, "at"), e.n(0)), lo("t_i32")),
                ),
            ),
            e.p("End", i32(0)),
        )

    check = fails_check(e)

    def tvec_call(k):
        """A fresh record holding a vec of one `Part` (a byte vec) and one `End`, and a block, taken by tvec(k) (the
        record bound inside the try body: the catch does not see it)."""
        return e.mb.labeled(
            "tv",
            e.seq(
                e.let("sb", e.call(lo("bv_new"), e.tup())),
                e.call(e.fld(e.v("sb"), "push"), e.mb.as_(e.n(7), lo("t_i8"))),
                e.let("va", e.call(lo("uv_new"), e.tup())),
                e.call(e.fld(e.v("va"), "push"), e.call(lo("u_part"), e.v("sb"))),
                e.call(e.fld(e.v("va"), "push"), e.call(lo("u_end"), e.tup())),
                e.let(
                    "nm",
                    e.mb.as_(
                        e.rec(
                            e.p("labels", e.v("va")),
                            e.p("tok", e.mb.as_(e.call(lof("c", "malloc"), e.n(16)), lo("blk_own"))),
                        ),
                        lo("name_t"),
                    ),
                ),
                e.mb.return_to("tv", e.call(lo("tvec"), e.tup(e.v("nm"), i32(k)))),
            ),
        )

    def tvec2_call(k):
        return e.mb.labeled(
            "tv2",
            e.seq(
                e.let("sb", e.call(lo("bv_new"), e.tup())),
                e.call(e.fld(e.v("sb"), "push"), e.mb.as_(e.n(7), lo("t_i8"))),
                e.let("va", e.call(lo("uv_new"), e.tup())),
                e.call(e.fld(e.v("va"), "push"), e.call(lo("u_part"), e.v("sb"))),
                e.call(e.fld(e.v("va"), "push"), e.call(lo("u_end"), e.tup())),
                e.mb.return_to("tv2", e.call(lo("tvec2"), e.tup(e.v("va"), i32(k)))),
            ),
        )

    def err_steps():
        """`err_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build
        failure."""
        if err is None:
            return []
        assert err == "thrown_use", err
        return [
            e.let("ob", e.mb.as_(e.call(lof("c", "malloc"), e.n(16)), lo("blk_own"))),
            try_(throw(e.v("ob")), "err", lo("blk_type"), e.seq()),
            e.let("ob2", e.v("ob")),
        ]

    body = e.seq(
        e.let("fails", i32(0)),
        # A valued try: the body's value, or the catch's.
        e.let("v1", try_(e.call(lo("check"), i32(1)), "err", lo("t_i32"), e.mb.operator_add(e.v("err"), e.n(100)))),
        check(e.eq(e.v("v1"), e.n(1))),
        e.let("v2", try_(e.call(lo("check"), i32(5)), "err", lo("t_i32"), e.mb.operator_add(e.v("err"), e.n(100)))),
        check(e.eq(e.v("v2"), e.n(105))),
        # finally runs on the normal path and on the exceptional path.
        e.let("fin", i32(0)),
        e.let("caught", i32(0)),
        try_(
            e.seq(e.let("c1", e.call(lo("check"), i32(1)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("caught"), e.mb.operator_add(e.v("caught"), e.n(1))),
            e.mb.set(e.v("fin"), e.mb.operator_add(e.v("fin"), e.n(1))),
        ),
        check(e.eq(e.v("fin"), e.n(1))),
        check(e.eq(e.v("caught"), e.n(0))),
        try_(
            e.seq(e.let("c2", e.call(lo("check"), i32(5)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("caught"), e.mb.operator_add(e.v("caught"), e.n(1))),
            e.mb.set(e.v("fin"), e.mb.operator_add(e.v("fin"), e.n(1))),
        ),
        check(e.eq(e.v("fin"), e.n(2))),
        check(e.eq(e.v("caught"), e.n(1))),
        # The token mid holds drops once whether check throws (the unwind) or returns (the fallthrough).
        e.mb.set(drops(), i32(0)),
        e.let("v3", try_(e.call(lo("mid"), i32(9)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v3"), e.n(9))),
        check(e.eq(drops(), e.n(1))),
        e.let("v4", try_(e.call(lo("mid"), i32(1)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v4"), e.n(2))),
        check(e.eq(drops(), e.n(2))),
        # check's i32 exception, widened to wide's i64, reaches the catch as an i64.
        e.let("v5", try_(e.call(lo("wide"), i32(4)), "err", lo("t_i64"), e.mb.operator_add(e.v("err"), e.n(1000)))),
        check(e.eq(e.v("v5"), e.n(1004))),
        e.let("v6", try_(e.call(lo("wide"), i32(2)), "err", lo("t_i64"), e.mb.operator_add(e.v("err"), e.n(1000)))),
        check(e.eq(e.v("v6"), e.n(2))),
        # A void throwing function; a throw from a catch leaves the function with the new exception.
        e.let("v7", try_(e.call(lo("rethrow"), i32(3)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v7"), e.n(4))),
        e.let("v8", try_(e.call(lo("rethrow"), i32(1)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v8"), e.n(0))),
        # The taken vec of unions drops once (its token with it) whether tvec throws from inside the match arm or not.
        e.mb.set(drops(), i32(0)),
        e.let("v9", try_(tvec_call(9), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v9"), e.n(9))),
        check(e.eq(drops(), e.n(1))),
        e.let("v10", try_(tvec_call(1), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v10"), e.n(1))),
        check(e.eq(drops(), e.n(2))),
        # A token bound before the try and moved into a throwing call in its body is the callee's on both edges:
        # dropped once (by ttok) whether ttok throws or returns, the catch swallowing or rethrowing.
        e.mb.set(drops(), i32(0)),
        e.let("t13", e.mb.as_(i32(13), lo("own_tok"))),
        e.let("v13", try_(e.call(lo("ttok"), e.tup(e.v("t13"), i32(13))), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v13"), e.n(13))),
        check(e.eq(drops(), e.n(1))),
        e.let("v14", try_(e.call(lo("held"), i32(14)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v14"), e.n(14))),
        check(e.eq(drops(), e.n(2))),
        e.let("v15", try_(e.call(lo("held"), i32(1)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v15"), e.n(1))),
        check(e.eq(drops(), e.n(3))),
        e.mb.set(drops(), i32(0)),
        e.let("v11", try_(tvec2_call(9), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v11"), e.n(9))),
        e.let("v12", try_(tvec2_call(1), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v12"), e.n(1))),
        # An owned block thrown: swallowed by the catch (dropped once at its end), or not thrown.
        e.mb.set(drops(), i32(0)),
        e.let("o1", try_(e.call(lo("othrow"), i32(5)), "err", lo("blk_type"), i32(7))),
        check(e.eq(e.v("o1"), e.n(7))),
        check(e.eq(drops(), e.n(1))),
        e.let("o2", try_(e.call(lo("othrow"), i32(1)), "err", lo("blk_type"), i32(7))),
        check(e.eq(e.v("o2"), e.n(1))),
        check(e.eq(drops(), e.n(1))),
        # through a caller of the same exception type, and rethrown from a catch: still dropped once
        e.let("o3", try_(e.call(lo("opass"), i32(5)), "err", lo("blk_type"), i32(7))),
        check(e.eq(e.v("o3"), e.n(7))),
        check(e.eq(drops(), e.n(2))),
        e.let("o4", try_(e.call(lo("orethrow"), i32(5)), "err", lo("blk_type"), i32(7))),
        check(e.eq(e.v("o4"), e.n(7))),
        check(e.eq(drops(), e.n(3))),
        e.let("o5", try_(e.call(lo("orethrow"), i32(2)), "err", lo("blk_type"), i32(7))),
        check(e.eq(e.v("o5"), e.n(2))),
        check(e.eq(drops(), e.n(3))),
        # thrown in the try body itself, straight to its catch
        e.let(
            "o6",
            try_(
                throw(e.mb.as_(e.call(lof("c", "malloc"), e.n(16)), lo("blk_own"))),
                "err",
                lo("blk_type"),
                i32(8),
            ),
        ),
        check(e.eq(e.v("o6"), e.n(8))),
        check(e.eq(drops(), e.n(4))),
        # An owned union thrown (its payload's vec owned by the exception): caught and read, swallowed, through a
        # caller, rethrown, through a finally; the heap balance check catches a leak, a double drop crashes.
        e.let("u1", try_(e.call(lo("uthrow"), i32(5)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u1"), e.n(105))),
        e.let("u2", try_(e.call(lo("uthrow"), i32(5)), "err", lo("u_t"), i32(9))),
        check(e.eq(e.v("u2"), e.n(9))),
        e.let("u3", try_(e.call(lo("uthrow"), i32(2)), "err", lo("u_t"), i32(9))),
        check(e.eq(e.v("u3"), e.n(2))),
        e.let("u4", try_(e.call(lo("upass"), i32(6)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u4"), e.n(106))),
        e.let("u5", try_(e.call(lo("upass"), i32(1)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u5"), e.n(2))),
        e.let("u6", try_(e.call(lo("urethrow"), i32(7)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u6"), e.n(107))),
        e.let("u7", try_(e.call(lo("urethrow"), i32(7)), "err", lo("u_t"), i32(9))),
        check(e.eq(e.v("u7"), e.n(9))),
        e.mb.set(drops(), i32(0)),
        e.mb.set(fins(), i32(0)),
        e.let("u8", try_(e.call(lo("ufin"), i32(8)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u8"), e.n(108))),
        check(e.eq(fins(), e.n(1))),
        check(e.eq(drops(), e.n(1))),
        e.let("u9", try_(e.call(lo("ufin"), i32(1)), "err", lo("u_t"), part_value())),
        check(e.eq(e.v("u9"), e.n(1))),
        check(e.eq(fins(), e.n(2))),
        check(e.eq(drops(), e.n(2))),
        *err_steps(),
        e.ret(e.v("fails")),
    )
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP if err else mode, e, e.v("platform"), e.v("ll")))
    return top
