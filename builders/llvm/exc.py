"""Exceptions on the llvm target, without an unwinder: a function declared to throw (`llvm.fn_throws{params, ret,
throws}`) returns through an aggregate, its ABI result `{ i1 threw, ret, throws }` (`{ i1, throws }` for a void
function: `h_abi_ret`), and every call of such a function reads the flag (the `excheck` instruction: the flag and
the exception value extracted from the aggregate). Inside a function, an exception in flight travels between the
compiler's landings (the cleanups of `eval.exc_dest`, a call's exception conversion, a catch) in a slot per landing
(`h_exc_slot`, keyed by the landing's label, so a transfer and its landing agree on the slot whichever is made first):

- `llvm.throw(v)` (`lthrow_t`) converts `v` to the enclosing function's exception type and transfers it to the
  exception destination: a store into the landing's slot and a branch, or, past the last landing, the `throw`
  instruction;
- `exc_cleanup` lands, runs the cleanup, reloads the exception and transfers it on to the parent landing (or out);
  `cast_exception` lands, converts the callee's exception (loaded from the landing's slot: a value, not a binding,
  so an exception type that drops moves through unchanged) to the caller's and transfers it; `guarded` resolves the
  `excheck` of a call into a store to the destination's slot and a branch on the flag; `try_catch_finally` lands
  the catch's handler, moves the exception into the catch binding's slot (the clause's `slot`, the one the target's
  `initial_bind` made the binding over and handed back with it: whatever the binding's kind, a tracked owned one
  included, it starts out holding the exception, like a parameter's) and runs the arms into one join, the
  normal-path finally after it;

An exception in flight is a value moving between slots: only the catch binding owns it (it drops at the catch's end
unless moved out: rethrown, matched by move), so an exception type that drops is dropped exactly once.
- the function compile lowers what is left: an `excheck` nobody guarded (the exception leaves the function straight
  away) becomes a branch to a `throw`, and `throw` and `ret` become the ABI aggregate (`h_exc_lower`, `h_fn_exits`).

Panics are not exceptions: `llvm.trap` stays a trap.
"""

from .. import target_mb
from ..eco_mb import p
from ..target_mb import (
    a,
    append_code,
    asp,
    bim,
    body,
    callable_type,
    code_none,
    code_t,
    cv_of,
    cve_code,
    cve_t,
    err_cve,
    fn_impl,
    has,
    hf,
    hf_rec,
    im0,
    is_target_code,
    loc,
    lookup_v,
    lower_wrap,
    lt,
    lty,
    t,
    mk,
    ok_cve,
    p_,
    push,
    ret_m,
    str_,
    as_er,
    ty,
    unwrap_m,
    xx,
)
from . import llvm_ir as li


def opt_ty(e):
    return e.call(e.mb.types_option(), ty(e))


def abi_of(e, xx_, fn_ty):
    """Host expression: the ABI result type of the function type `fn_ty` (an `lfn`)."""
    return hf_rec(
        e,
        "h_abi_ret",
        p("xx", xx_),
        p("ret", im0(e, "lfn", "ret", asp(e, xx_, fn_ty, "lfn"))),
        p("throws", im0(e, "lfn", "throws", asp(e, xx_, fn_ty, "lfn"))),
    )


def abi_ret(e, xx_, ret, throws):
    return hf_rec(e, "h_abi_ret", p("xx", xx_), p("ret", ret), p("throws", throws))


def exc_slot(e, mod, label, ty_):
    """Host expression: the slot (its pointer name) carrying the exception into the landing `label`."""
    return hf_rec(e, "h_exc_slot", p("mod", mod), p("label", label), p("ty", ty_))


def throw_inst(e, loc_, exc):
    return li._inst(e, loc_, "throw", p("exc", exc))


def transfer(e, out, dest, exc, mod, loc_):
    """Statement: onto `out`, the exception value `exc` (an lval) sent to the landing `dest` (an `option(jump_key)`):
    stored into the landing's slot, then the branch; past the last landing, the `throw` instruction."""
    return e.match_of(
        dest,
        "__d",
        None,
        p(
            "some",
            e.seq(
                e.let("__lbl", e.call_m(mod, "label_of", e.v("__d"))),
                push(e, out, li._store_inst(e, loc_, exc, exc_slot(e, mod, e.v("__lbl"), li._lv_ty(e, exc)))),
                push(e, out, li._br_inst(e, e.v("__lbl"))),
            ),
        ),
        p("none", push(e, out, throw_inst(e, loc_, exc))),
    )


def _exc_t(e, xx_):
    """Host expression: the exception type in flight in the context `xx_` (set: the compiler builds exception
    chains only inside a function with one)."""
    return e.match_of(
        e.fld(xx_, "current_exception_type"),
        "__t",
        None,
        p("some", e.v("__t")),
        p("none", e.mb.panic(e.s("llvm: an exception chain in a context without an exception type"))),
    )


def _initial_bind(e, xx_, loc_, type_, slot):
    """Host expression: the eresult of the binding of `type_` over the parameter slot `slot` (an `lparam`; its own
    `initial_bind`)."""
    return bim(
        e,
        e.mb.eval_aspect_initial_bind(),
        "initial_bind",
        lookup_v(e, xx_, type_, e.mb.eval_aspect_initial_bind()),
        e.rec(p("xx", xx_), p("loc", loc_), p("slot", slot)),
    )


def h_defs(e, x):
    """The host functions: `h_abi_ret`, `h_exc_slot`, `h_guard` (an `excheck` resolved to a landing), `h_exc_lower`
    (the unguarded ones to `throw`s) and `h_fn_exits` (`ret`/`throw` to the ABI aggregate)."""
    inst_t = t(e, "linst")
    insts_t = e.list_type(inst_t)
    i1 = li._int_ty(e, "i1")
    li._fn_def(e, x, "h_abi_ret", e.rec(p("xx", target_mb.xx_t(e)), p("ret", ty(e)), p("throws", opt_ty(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_abi_ret",
        body(
            e,
            e.if_only(e.not_(e.fld(a(e, "throws"), "is_some")), ret_m(e, a(e, "ret"))),
            e.let("elems", e.list_new(ty(e), i1)),
            e.if_only(e.not_(has(e, a(e, "xx"), a(e, "ret"), "lvoid")), push(e, e.v("elems"), a(e, "ret"))),
            push(e, e.v("elems"), e.fld(a(e, "throws"), "value")),
            e.let("keys", e.list_new(e.mb.types_constkey())),
            target_mb.count_let(e, "ki"),
            e.foreach(
                e.v("elems"),
                "_",
                e.seq(
                    push(e, e.v("keys"), target_mb.index_key(e, e.fld(e.v("ki"), "v"))),
                    e.incr(e.fld(e.v("ki"), "v")),
                ),
            ),
            e.ret(li._composite_type(e, e.v("elems"), e.v("keys"), li._held_new(e))),
        ),
    )
    li._fn_def(e, x, "h_exc_slot", e.rec(p("mod", li._lmod_t(e)), p("label", str_(e)), p("ty", ty(e))), str_(e))
    fn_impl(
        e,
        x,
        "h_exc_slot",
        body(
            e,
            e.let("slots", e.call_m(a(e, "mod"), "exc_slots", e.tup())),
            e.if_only(
                e.call_m(e.v("slots"), "has", a(e, "label")), ret_m(e, e.call_m(e.v("slots"), "get", a(e, "label")))
            ),
            e.let("s", e.call_m(a(e, "mod"), "slot", a(e, "ty"))),
            e.call_m(e.v("slots"), "put", e.tup(a(e, "label"), e.v("s"))),
            e.ret(e.v("s")),
        ),
    )
    li._fn_def(e, x, "h_guard", e.rec(p("mod", li._lmod_t(e)), p("insts", insts_t), p("label", str_(e))), insts_t)
    fn_impl(
        e,
        x,
        "h_guard",
        body(
            e,
            e.let("out", li._insts_new(e)),
            e.foreach(
                a(e, "insts"),
                "i0",
                e.match_of(
                    e.call_m(e.v("i0"), "k", e.tup()),
                    "p",
                    push(e, e.v("out"), e.v("i0")),
                    p(
                        "excheck",
                        e.seq(
                            e.let("lc", li._fresh_label(e, a(e, "mod"))),
                            e.let("exc", p_(e, "exc")),
                            push(
                                e,
                                e.v("out"),
                                li._inst_bare(
                                    e,
                                    "store",
                                    p("val", e.v("exc")),
                                    p("ptr", exc_slot(e, a(e, "mod"), a(e, "label"), li._lv_ty(e, e.v("exc")))),
                                ),
                            ),
                            push(
                                e,
                                e.v("out"),
                                li._inst_bare(
                                    e, "condbr", p("cond", p_(e, "flag")), p("t", a(e, "label")), p("f", e.v("lc"))
                                ),
                            ),
                            push(e, e.v("out"), li._label_inst(e, e.v("lc"))),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    li._fn_def(e, x, "h_exc_lower", e.rec(p("mod", li._lmod_t(e)), p("insts", insts_t)), insts_t)
    fn_impl(
        e,
        x,
        "h_exc_lower",
        body(
            e,
            e.let("out", li._insts_new(e)),
            e.foreach(
                a(e, "insts"),
                "i0",
                e.match_of(
                    e.call_m(e.v("i0"), "k", e.tup()),
                    "p",
                    push(e, e.v("out"), e.v("i0")),
                    p(
                        "excheck",
                        e.seq(
                            e.let("lt_", li._fresh_label(e, a(e, "mod"))),
                            e.let("lc", li._fresh_label(e, a(e, "mod"))),
                            push(
                                e,
                                e.v("out"),
                                li._inst_bare(
                                    e, "condbr", p("cond", p_(e, "flag")), p("t", e.v("lt_")), p("f", e.v("lc"))
                                ),
                            ),
                            push(e, e.v("out"), li._label_inst(e, e.v("lt_"))),
                            push(
                                e,
                                e.v("out"),
                                mk(
                                    e,
                                    "linst",
                                    p("k", e.call(e.lower_v("li_throw"), e.rec(p("exc", p_(e, "exc"))))),
                                    p("loc", e.call_m(e.v("i0"), "loc", e.tup())),
                                ),
                            ),
                            push(e, e.v("out"), li._label_inst(e, e.v("lc"))),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # `h_fn_exits{mod, loc, insts, abi, throws, is_void}`: with `throws`, every `ret` returns `{0, value, undef}` and
    # every `throw` `{1, undef, exception}` (the value at 1, the exception last) of the aggregate `abi`; without,
    # the instructions stand (a `throw` cannot occur: the body had no exception type to throw along).
    li._fn_def(
        e,
        x,
        "h_fn_exits",
        e.rec(
            p("mod", li._lmod_t(e)),
            p("loc", target_mb.loc_t(e)),
            p("insts", insts_t),
            p("abi", ty(e)),
            p("throws", opt_ty(e)),
            p("is_void", e.mb.types_bool()),
        ),
        insts_t,
    )

    def insv(res, agg_opt, val, idx):
        return li._inst(
            e,
            a(e, "loc"),
            "insv",
            p("res", agg_lv(res)),
            p("ty", a(e, "abi")),
            p("agg", agg_opt),
            p("val", val),
            p("idx", idx),
        )

    def agg_lv(reg):
        return li._lval_new(e, a(e, "abi"), reg)

    def exit_stmts(flag, part_opt, idx):
        """Statements pushing the aggregate `{flag, [part at idx]}` and its `ret` onto `out`."""
        return e.seq(
            e.let("r0", li._fresh(e, a(e, "mod"))),
            push(
                e, e.v("out"), insv(e.v("r0"), e.opt_none(lt(e, "lval")), li._lval_new(e, i1, e.s(flag)), e.int_of(0))
            ),
            # (`flag`: `false` for a return, `true` for a throw)
            e.match_of(
                part_opt,
                "pv",
                None,
                p(
                    "some",
                    e.seq(
                        e.let("r1", li._fresh(e, a(e, "mod"))),
                        push(
                            e, e.v("out"), insv(e.v("r1"), e.opt_some(lt(e, "lval"), agg_lv(e.v("r0"))), e.v("pv"), idx)
                        ),
                        push(
                            e,
                            e.v("out"),
                            li._inst(e, a(e, "loc"), "ret", p("val", e.opt_some(lt(e, "lval"), agg_lv(e.v("r1"))))),
                        ),
                    ),
                ),
                p(
                    "none",
                    push(
                        e,
                        e.v("out"),
                        li._inst(e, a(e, "loc"), "ret", p("val", e.opt_some(lt(e, "lval"), agg_lv(e.v("r0"))))),
                    ),
                ),
            ),
        )

    fn_impl(
        e,
        x,
        "h_fn_exits",
        body(
            e,
            e.if_only(e.not_(e.fld(a(e, "throws"), "is_some")), ret_m(e, a(e, "insts"))),
            e.let("out", li._insts_new(e)),
            e.let("exc_idx", e.if_else(a(e, "is_void"), e.int_of(1), e.int_of(2))),
            e.foreach(
                a(e, "insts"),
                "i0",
                e.match_of(
                    e.call_m(e.v("i0"), "k", e.tup()),
                    "p",
                    push(e, e.v("out"), e.v("i0")),
                    p("ret", exit_stmts("false", p_(e, "val"), e.int_of(1))),
                    p("throw", exit_stmts("true", e.opt_some(lt(e, "lval"), p_(e, "exc")), e.v("exc_idx"))),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )


def type_defs(e, x):
    """`lthrow_t`: its call raises its argument, converted to the enclosing function's exception type, along the
    exception destination."""
    callable_type(
        e,
        x,
        "lthrow_t",
        e.s("throw"),
        [],
        None,
        "lebinding",
        [
            e.let("mod", li._xmod(e)),
            # the argument's conversion (to the enclosing function's exception type) and the exception destination
            # are both taken before any failure leaves
            *target_mb.deferred_m(
                e,
                e.mb.types_cve(),
                (
                    "v",
                    e.match_of(
                        e.fld(xx(e), "current_exception_type"),
                        "__t",
                        None,
                        p(
                            "some",
                            as_er(e, li._operand(e, xx(e), loc(e), e.v("mod"), e.v("__t"), a(e, "argument")), cve_t(e)),
                        ),
                        p(
                            "none",
                            err_cve(e, loc(e), "llvm throw: the enclosing function declares no exception type"),
                        ),
                    ),
                ),
                ("dest", e.call(e.eval_builtin("exc_dest"), e.rec(p("xx", xx(e)), p("loc", loc(e))))),
            ),
            e.let("out", li._insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            transfer(e, e.v("out"), e.v("dest"), li._lval_of(e, e.v("v")), e.v("mod"), loc(e)),
            e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), li._code_of(e, e.v("out"))))),
        ],
    )


def target_hooks(e):
    """The exception hooks of `ltarget` (see the module docstring)."""
    opt_code_t = e.call(e.mb.types_option(), code_t(e))
    mod = li._mod(e)

    def label_of(key):
        return e.call_m(mod, "label_of", key)

    return [
        p(
            "initial_bind",
            body(
                e,
                # a fresh slot, handed back with the binding the type's `initial_bind` made over it (the catch's
                # `try_catch_finally` stores the exception into it)
                e.let(
                    "ps",
                    mk(
                        e,
                        "lparam",
                        p("ty", a(e, "type")),
                        p("ptr", e.call_m(mod, "slot", a(e, "type"))),
                        p("parts", e.list_new(target_mb.lt(e, "lparam"))),
                    ),
                ),
                e.let(
                    "b",
                    unwrap_m(
                        e,
                        _initial_bind(e, xx(e), loc(e), a(e, "type"), e.v("ps")),
                        e.mb.types_initial_bind_result(),
                    ),
                ),
                e.ret(
                    e.eresult_ok(
                        e.mb.types_initial_bind_result(),
                        e.call(e.mb.eval_initial_bind_result(), e.rec(p("binding", e.v("b")), p("slot", e.v("ps")))),
                    )
                ),
            ),
        ),
        p(
            "cast_exception",
            body(
                e,
                e.let("k", label_of(a(e, "key"))),
                e.let("s", exc_slot(e, mod, e.v("k"), a(e, "callee_exc"))),
                # the callee's exception as a value (a load of the slot, emitted only with a conversion), converted
                e.let("r", li._fresh(e, mod)),
                e.let(
                    "cast",
                    unwrap_m(
                        e,
                        e.call(
                            e.eval_builtin("cast_value"),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("type", a(e, "caller_exc")),
                                p("cv", cv_of(e, code_none(e, loc(e)), li._lval_new(e, a(e, "callee_exc"), e.v("r")))),
                            ),
                        ),
                        opt_code_t,
                    ),
                ),
                # A conversion without code only changes the static type (the llvm value is the same): no block,
                # so the core guards the call straight to `next`, or not at all when there is no `next`.
                e.if_only(
                    e.not_(is_target_code(e, cve_code(e, e.v("cast")))),
                    ret_m(e, e.eresult_ok(opt_code_t, e.opt_none(code_t(e)))),
                ),
                e.let("out", li._insts_new(e)),
                push(e, e.v("out"), li._label_inst(e, e.v("k"))),
                push(e, e.v("out"), li._load_inst(e, loc(e), e.v("r"), a(e, "callee_exc"), e.v("s"))),
                append_code(e, e.v("out"), cve_code(e, e.v("cast"))),
                transfer(e, e.v("out"), a(e, "next"), li._lval_of(e, e.v("cast")), mod, loc(e)),
                e.ret(e.eresult_ok(opt_code_t, e.opt_some(code_t(e), li._code_of(e, e.v("out"))))),
            ),
        ),
        p(
            "exc_cleanup",
            body(
                e,
                e.let("t", _exc_t(e, xx(e))),
                e.let("k", label_of(a(e, "key"))),
                e.let("out", li._insts_new(e)),
                push(e, e.v("out"), li._label_inst(e, e.v("k"))),
                append_code(e, e.v("out"), a(e, "cleanup")),
                e.let("r", li._fresh(e, mod)),
                push(e, e.v("out"), li._load_inst(e, loc(e), e.v("r"), e.v("t"), exc_slot(e, mod, e.v("k"), e.v("t")))),
                transfer(e, e.v("out"), a(e, "parent"), li._lval_new(e, e.v("t"), e.v("r")), mod, loc(e)),
                e.ret(e.eresult_ok(code_t(e), li._code_of(e, e.v("out")))),
            ),
        ),
        p(
            "guarded",
            body(
                e,
                e.ret(
                    e.eresult_ok(
                        code_t(e),
                        li._code_of(
                            e,
                            hf_rec(
                                e,
                                "h_guard",
                                p("mod", mod),
                                p("insts", hf(e, "h_insts", a(e, "inner"))),
                                p("label", label_of(a(e, "dest"))),
                            ),
                        ),
                    )
                ),
            ),
        ),
        p(
            "try_catch_finally",
            body(
                e,
                e.let("mod", mod),
                e.let("out", li._insts_new(e)),
                e.let("end", li._fresh_label(e, e.v("mod"))),
                target_mb.arms_state(e, p("slot", e.dstr(""))),
                # the body's and the catch's results are both checked before any failure leaves
                target_mb.gather_let(e, "__trc"),
                e.mb.labeled(
                    "__trb",
                    e.seq(
                        e.let("b", a(e, "body")),
                        li._if_branch_stmts(e, "b", target_mb.fail_collect(e, "__trc", e.mb.return_label("__trb"))),
                    ),
                ),
                e.match_of(
                    a(e, "catch"),
                    "c",
                    None,
                    p("none", e.seq()),
                    p(
                        "some",
                        e.mb.labeled(
                            "__trk",
                            e.seq(
                                e.let("k", label_of(e.fld(a(e, "catch_handler"), "value"))),
                                e.let("t", e.fld(e.v("c"), "exc_type")),
                                push(e, e.v("out"), li._label_inst(e, e.v("k"))),
                                e.let("r", li._fresh(e, e.v("mod"))),
                                push(
                                    e,
                                    e.v("out"),
                                    li._load_inst(
                                        e, loc(e), e.v("r"), e.v("t"), exc_slot(e, e.v("mod"), e.v("k"), e.v("t"))
                                    ),
                                ),
                                # the catch binding's slot (made by `initial_bind`)
                                e.let(
                                    "bptr",
                                    e.call_m(
                                        e.call(
                                            e.mb.must_reinterpret(), e.tup(e.fld(e.v("c"), "slot"), lt(e, "lparam"))
                                        ),
                                        "ptr",
                                        e.tup(),
                                    ),
                                ),
                                push(
                                    e,
                                    e.v("out"),
                                    li._store_inst(e, loc(e), li._lval_new(e, e.v("t"), e.v("r")), e.v("bptr")),
                                ),
                                e.let("b", e.fld(e.v("c"), "body")),
                                li._if_branch_stmts(
                                    e, "b", target_mb.fail_collect(e, "__trc", e.mb.return_label("__trk"))
                                ),
                            ),
                        ),
                    ),
                ),
                target_mb.fail_gathered(e, "__trc", target_mb.fail_ret(e)),
                e.if_only(
                    e.fld(e.v("st"), "ended"),
                    ret_m(e, ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), li._code_of(e, e.v("out"))))),
                ),
                push(e, e.v("out"), li._label_inst(e, e.v("end"))),
                e.match_of(
                    a(e, "finally_normal"),
                    "f",
                    None,
                    p("some", append_code(e, e.v("out"), e.v("f"))),
                    p("none", e.seq()),
                ),
                *target_mb.arms_finish(e, li._code_of(e, e.v("out")), "try"),
                e.let("rv", li._fresh(e, e.v("mod"))),
                push(
                    e,
                    e.v("out"),
                    li._load_inst(e, loc(e), e.v("rv"), e.fld(e.v("st"), "ty", "value"), e.fld(e.v("st"), "slot")),
                ),
                e.ret(
                    ok_cve(
                        e,
                        cv_of(
                            e, li._code_of(e, e.v("out")), li._lval_new(e, e.fld(e.v("st"), "ty", "value"), e.v("rv"))
                        ),
                    )
                ),
            ),
        ),
    ]


def y_defs(e, y, exported):
    """`llvm.throw`: the throw callable's lowering wrapper (`fn_throws` is a type factory, exported with `fn`)."""
    exported.append("throw")
    y.append(e.let("throw", lower_wrap(e, lty(e, "lthrow_t", e.tup()))))
