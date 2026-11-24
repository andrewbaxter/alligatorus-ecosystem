"""java.atz, part four: the target's hooks (`eval.target`). Blocks are labels: an exit stores its value into the
landing's local and jumps; a landing marks its label and reads that local. Exceptions travel as `AtThrown` objects:
a guarded region is an exception table entry whose handler is the landing's label (the JVM enters it with the
exception on the stack), a transfer between landings pushes the exception and jumps, so a landing always starts
with the exception on the stack and stores it into its own local; a landing with no next landing rethrows
(`athrow`). `if`/`match` arms jump over each other and assign a result local; `loop` jumps back; `try` lays out the
body, the catch (unboxing the exception into the catch's slot) and the join."""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    and_b,
    body,
    cast_value,
    code_none,
    code_t,
    count_let,
    count_loop,
    cv_no,
    cve_code,
    cve_ended,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    err_cve,
    in_,
    is_target_code,
    loc,
    mk,
    ok_cve,
    reinterpret,
    ret_m,
    xx,
)
from .java_core import (
    THROWN,
    append_code,
    code_of,
    cv_of_val,
    fresh_local,
    hf,
    insts_new,
    is_java,
    load,
    store_into,
    value_ty,
    width_of,
    xmod,
)
from .java_decls import exc_transfer, unwrap_thrown, wrap_thrown
from .java_types import bool_t


def _lbl(e, key, mod=None):
    return e.call_m(in_(e, "mod") if mod is None else mod, "label_of", key)


def _exc_local(e, key, mod=None):
    return e.call_m(in_(e, "mod") if mod is None else mod, "exc_local", key)


def _exit_local(e, key, typ, mod=None):
    return e.call_m(in_(e, "mod") if mod is None else mod, "exit_local", e.tup(key, width_of(e, xx(e), typ)))


def _arm_stmts(e, j, cv_var, fail):
    """Appends an arm's code to `bo` and, for a valued arm, the store of its value into the result local (allocated
    by the first valued arm, typed by it); tracks the arms' state (`st`)."""
    valued = cve_has(e, e.v(cv_var))
    return e.seq(
        e.if_only(e.not_(valued), append_code(e, e.v("bo"), cve_code(e, e.v(cv_var)))),
        e.if_only(
            valued,
            e.seq(
                tm.arms_first_valued(
                    e,
                    value_ty(e, xx(e), cve_type(e, e.v(cv_var))),
                    e.if_only(
                        e.not_(is_java(e, xx(e), e.v(cv_var))), fail("the first valued branch must yield a java value")
                    ),
                    e.mb.set(
                        e.fld(e.v("st"), "res"),
                        fresh_local(e, e.v("mod"), value_ty(e, xx(e), cve_type(e, e.v(cv_var)))),
                    ),
                ),
                e.let(
                    "bv",
                    tm.unwrap_or(e, cast_value(e, xx(e), loc(e), e.fld(e.v("st"), "ty", "value"), e.v(cv_var)), fail),
                ),
                append_code(e, e.v("bo"), cve_code(e, e.v("bv"))),
                load(e, e.v("bo"), e.v("bv")),
                store_into(e, e.v("bo"), e.fld(e.v("st"), "res"), e.fld(e.v("st"), "ty", "value")),
            ),
        ),
        e.if_only(
            and_b(e, e.not_(valued), e.not_(cve_ended(e, e.v(cv_var)))),
            e.mb.set(e.fld(e.v("st"), "novalue"), tm.dtrue(e)),
        ),
        e.if_only(e.not_(cve_ended(e, e.v(cv_var))), e.mb.set(e.fld(e.v("st"), "ended"), tm.dfalse(e))),
    )


def _arms_layout(e, j, *pre, cast_conditions):
    """A structured `if`/`match` over `arms` (`{condition, body}`) and `els`: each condition's code, its load and a
    jump over the arm when false; a valued arm stores into the result local and jumps to the end."""
    return body(
        e,
        e.let("mod", xmod(e)),
        e.let("out", insts_new(e)),
        *pre,
        tm.arms_state(e, p("res", e.int_of(-1))),
        e.let("end", e.call_m(e.v("mod"), "label_fresh", e.tup())),
        tm.gather_let(e, "__arc"),
        e.foreach(
            e.v("arms"),
            "br",
            e.seq(
                e.let("next", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                e.mb.labeled(
                    "__acl",
                    e.seq(
                        (
                            e.let(
                                "c",
                                tm.unwrap_or(
                                    e,
                                    cast_value(e, xx(e), loc(e), bool_t(e), e.fld(e.v("br"), "condition")),
                                    tm.fail_collect(e, "__arc", e.mb.return_label("__acl")),
                                ),
                            )
                            if cast_conditions
                            else e.let("c", e.fld(e.v("br"), "condition"))
                        ),
                        append_code(e, e.v("out"), cve_code(e, e.v("c"))),
                        load(e, e.v("out"), e.v("c")),
                        tm.push(e, e.v("out"), j.jump("ifeq", e.v("next"))),
                    ),
                ),
                e.mb.labeled(
                    "__abl",
                    e.seq(
                        e.let("bo", e.v("out")),
                        e.let("b", e.fld(e.v("br"), "body")),
                        _arm_stmts(e, j, "b", tm.fail_collect(e, "__arc", e.mb.return_label("__abl"))),
                        e.if_only(e.not_(cve_ended(e, e.v("b"))), tm.push(e, e.v("out"), j.jump("goto", e.v("end")))),
                    ),
                ),
                tm.push(e, e.v("out"), j.mark(e.v("next"))),
            ),
        ),
        e.if_only(
            e.fld(e.v("els"), "is_some"),
            e.mb.labeled(
                "__ael",
                e.seq(
                    e.let("bo", e.v("out")),
                    e.let("b", e.fld(e.v("els"), "value")),
                    _arm_stmts(e, j, "b", tm.fail_collect(e, "__arc", e.mb.return_label("__ael"))),
                ),
            ),
        ),
        tm.fail_gathered(e, "__arc", tm.fail_ret(e)),
        e.if_only(e.not_(e.fld(e.v("els"), "is_some")), tm.arms_no_else(e)),
        tm.push(e, e.v("out"), j.mark(e.v("end"))),
        *tm.arms_finish(e, code_of(e, e.v("out")), "if"),
        e.ret(
            ok_cve(
                e,
                cv_of_val(
                    e,
                    code_of(e, e.v("out")),
                    e.fld(e.v("st"), "ty", "value"),
                    j.src("local", index=e.fld(e.v("st"), "res")),
                ),
            )
        ),
    )


def if_hook(e, j):
    return _arms_layout(
        e,
        j,
        e.let("arms", e.list_new(e.rec(p("condition", cve_t(e)), p("body", cve_t(e))))),
        e.foreach(
            a(e, "conditions"),
            "cb",
            tm.push(
                e,
                e.v("arms"),
                e.rec(p("condition", e.fld(e.v("cb"), "condition")), p("body", e.fld(e.v("cb"), "body"))),
            ),
        ),
        e.let("els", a(e, "else")),
        cast_conditions=False,
    )


def match_hook(e, j):
    fb = a(e, "fallback")
    return _arms_layout(
        e,
        j,
        e.if_only(
            e.not_(cve_has(e, a(e, "base"))), ret_m(e, err_cve(e, loc(e), "java: match: the value has no value"))
        ),
        append_code(e, e.v("out"), cve_code(e, a(e, "base"))),
        e.let("arms", e.list_new(e.rec(p("condition", cve_t(e)), p("body", cve_t(e))))),
        count_let(e, "ncase"),
        count_loop(e, "ncase", a(e, "cases")),
        e.let("elsm", e.map_new(e.mb.types_string(), cve_t(e))),
        e.let("ci0", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            a(e, "cases"),
            "cs",
            e.seq(
                e.incr(e.fld(e.v("ci0"), "v")),
                e.if_else(
                    and_b(e, e.not_(e.fld(fb, "is_some")), e.eq(e.fld(e.v("ci0"), "v"), e.fld(e.v("ncase"), "v"))),
                    e.call_m(e.v("elsm"), "put", e.tup(e.s("else"), e.fld(e.v("cs"), "body"))),
                    tm.push(
                        e,
                        e.v("arms"),
                        e.rec(p("condition", e.fld(e.v("cs"), "test")), p("body", e.fld(e.v("cs"), "body"))),
                    ),
                ),
            ),
        ),
        e.let(
            "els", e.if_else(e.fld(fb, "is_some"), fb, e.opt_some(cve_t(e), e.call_m(e.v("elsm"), "get", e.s("else"))))
        ),
        cast_conditions=True,
    )


def exc_hooks(e, j):
    opt_code_t = e.call(e.mb.types_option(), code_t(e))
    return [
        p(
            "jump",
            e.eresult_ok(
                code_t(e), code_of(e, e.list_new(e.lower(e.v("vinsn_t")), j.jump("goto", _lbl(e, a(e, "dest")))))
            ),
        ),
        p(
            "guarded",
            body(
                e,
                e.let("ins", hf(e, "h_insts", a(e, "inner"))),
                e.if_only(
                    e.eq(e.fld(e.v("ins"), "len"), e.int_of(0)), ret_m(e, e.eresult_ok(code_t(e), a(e, "inner")))
                ),
                e.let("mod", in_(e, "mod")),
                e.let("s", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                e.let("en", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                e.let("out", insts_new(e)),
                tm.push(
                    e,
                    e.v("out"),
                    j.insn(
                        "try_catch",
                        start=e.v("s"),
                        end=e.v("en"),
                        handler=_lbl(e, a(e, "dest")),
                        catch=e.opt_some(e.mb.types_string(), e.s(THROWN)),
                    ),
                ),
                tm.push(e, e.v("out"), j.mark(e.v("s"))),
                e.foreach(e.v("ins"), "i0", tm.push(e, e.v("out"), e.v("i0"))),
                tm.push(e, e.v("out"), j.mark(e.v("en"))),
                e.ret(e.eresult_ok(code_t(e), code_of(e, e.v("out")))),
            ),
        ),
        # the landing of a call's exception: the callee's exception, converted to the caller's, moves on
        p(
            "cast_exception",
            body(
                e,
                e.let("mod", in_(e, "mod")),
                e.let("k", _lbl(e, a(e, "key"))),
                e.let("xl", _exc_local(e, a(e, "key"))),
                e.let("out", insts_new(e)),
                tm.push(e, e.v("out"), j.mark(e.v("k"))),
                tm.push(e, e.v("out"), j.local("astore", e.v("xl"))),
                *unwrap_thrown(e, j, e.v("out"), e.v("mod"), e.v("xl"), a(e, "callee_exc")),
                e.let(
                    "v",
                    e.match_er(
                        cast_value(
                            e,
                            xx(e),
                            loc(e),
                            a(e, "caller_exc"),
                            cv_of_val(
                                e, code_none(e, loc(e)), a(e, "callee_exc"), j.src("local", index=e.v("__ul")), True
                            ),
                        ),
                        "__r",
                        e.v("__r"),
                        ret_m(e, e.eresult_errs(opt_code_t, e.v("__r"))),
                    ),
                ),
                append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                *wrap_thrown(e, j, e.v("out"), e.v("v")),
                exc_transfer(e, j, e.v("out"), a(e, "next"), e.v("mod")),
                e.ret(e.eresult_ok(opt_code_t, e.opt_some(code_t(e), code_of(e, e.v("out"))))),
            ),
        ),
        # an unwinding cleanup: its landing, the drops, then on to the parent landing (or out of the function)
        p(
            "exc_cleanup",
            body(
                e,
                e.let("mod", in_(e, "mod")),
                e.let("k", _lbl(e, a(e, "key"))),
                e.let("xl", _exc_local(e, a(e, "key"))),
                e.let("out", insts_new(e)),
                tm.push(e, e.v("out"), j.mark(e.v("k"))),
                tm.push(e, e.v("out"), j.local("astore", e.v("xl"))),
                append_code(e, e.v("out"), a(e, "cleanup")),
                tm.push(e, e.v("out"), j.local("aload", e.v("xl"))),
                exc_transfer(e, j, e.v("out"), a(e, "parent"), e.v("mod")),
                e.ret(e.eresult_ok(code_t(e), code_of(e, e.v("out")))),
            ),
        ),
        # a cleanup on a block exit's way out: a carried value moves on to the next landing's local
        p(
            "exit_trampoline",
            body(
                e,
                e.let("mod", in_(e, "mod")),
                e.let("out", insts_new(e)),
                tm.push(e, e.v("out"), j.mark(_lbl(e, a(e, "key")))),
                append_code(e, e.v("out"), a(e, "cleanup")),
                e.if_only(
                    e.fld(a(e, "argument"), "is_some"),
                    e.seq(
                        e.let("at", e.fld(a(e, "argument"), "value")),
                        tm.push(
                            e,
                            e.v("out"),
                            j.insn(
                                "local", opcode=hf_rec_load(e, e.v("at")), index=_exit_local(e, a(e, "key"), e.v("at"))
                            ),
                        ),
                        store_into(e, e.v("out"), _exit_local(e, a(e, "next"), e.v("at")), e.v("at")),
                    ),
                ),
                tm.push(e, e.v("out"), j.jump("goto", _lbl(e, a(e, "next")))),
                e.ret(e.eresult_ok(code_t(e), code_of(e, e.v("out")))),
            ),
        ),
        p(
            "initial_bind",
            body(
                e,
                e.let(
                    "jb",
                    mk(e, "vbinding", p("index", fresh_local(e, in_(e, "mod"), a(e, "type"))), p("ty", a(e, "type"))),
                ),
                e.ret(
                    e.eresult_ok(
                        e.mb.types_initial_bind_result(),
                        e.call(e.mb.eval_initial_bind_result(), e.rec(p("binding", e.v("jb")), p("slot", e.v("jb")))),
                    )
                ),
            ),
        ),
        p("try_catch_finally", try_hook(e, j)),
    ]


def hf_rec_load(e, typ):
    return tm.hf_rec(e, "h_load_op", p("xx", xx(e)), p("ty", typ))


def try_hook(e, j):
    catch_ = a(e, "catch")
    return body(
        e,
        e.let("mod", in_(e, "mod")),
        e.let("join", e.call_m(e.v("mod"), "label_fresh", e.tup())),
        tm.arms_state(e, p("res", e.int_of(-1))),
        e.let("bo", insts_new(e)),
        e.let("b", a(e, "body")),
        tm.gather_let(e, "__trc"),
        e.mb.labeled("__tbl", _arm_stmts(e, j, "b", tm.fail_collect(e, "__trc", e.mb.return_label("__tbl")))),
        e.if_only(e.not_(cve_ended(e, a(e, "body"))), tm.push(e, e.v("bo"), j.jump("goto", e.v("join")))),
        e.if_only(
            e.fld(catch_, "is_some"),
            e.mb.labeled(
                "__tcl",
                e.seq(
                    e.let("cc", e.fld(catch_, "value")),
                    e.let("hk", e.fld(a(e, "catch_handler"), "value")),
                    e.let("h", _lbl(e, e.v("hk"))),
                    e.let("xl", _exc_local(e, e.v("hk"))),
                    e.let("slot", reinterpret(e, e.fld(e.v("cc"), "slot"), "vbinding")),
                    tm.push(e, e.v("bo"), j.mark(e.v("h"))),
                    tm.push(e, e.v("bo"), j.local("astore", e.v("xl"))),
                    *unwrap_thrown(e, j, e.v("bo"), e.v("mod"), e.v("xl"), e.call_m(e.v("slot"), "ty", e.tup())),
                    tm.push(
                        e,
                        e.v("bo"),
                        j.insn("local", opcode=hf_rec_load(e, e.call_m(e.v("slot"), "ty", e.tup())), index=e.v("__ul")),
                    ),
                    store_into(
                        e, e.v("bo"), e.call_m(e.v("slot"), "index", e.tup()), e.call_m(e.v("slot"), "ty", e.tup())
                    ),
                    e.let("cb", e.fld(e.v("cc"), "body")),
                    _arm_stmts(e, j, "cb", tm.fail_collect(e, "__trc", e.mb.return_label("__tcl"))),
                    e.if_only(e.not_(cve_ended(e, e.v("cb"))), tm.push(e, e.v("bo"), j.jump("goto", e.v("join")))),
                ),
            ),
        ),
        tm.fail_gathered(e, "__trc", tm.fail_ret(e)),
        tm.push(e, e.v("bo"), j.mark(e.v("join"))),
        e.if_only(
            e.fld(a(e, "finally_normal"), "is_some"), append_code(e, e.v("bo"), e.fld(a(e, "finally_normal"), "value"))
        ),
        *tm.arms_finish(e, code_of(e, e.v("bo")), "try"),
        e.ret(
            ok_cve(
                e,
                cv_of_val(
                    e,
                    code_of(e, e.v("bo")),
                    e.fld(e.v("st"), "ty", "value"),
                    j.src("local", index=e.fld(e.v("st"), "res")),
                ),
            )
        ),
    )


def target_impl(e, x, j):
    """The `vtarget` object's implementation of `eval.target`."""
    x.append(
        e.impl_interface(
            e.v("vtarget"),
            e.mb.eval_target(),
            *exc_hooks(e, j),
            p(
                "seq",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    e.let("st", e.rec(p("any", e.int_of(0)))),
                    e.foreach(
                        a(e, "entries"),
                        "en",
                        e.seq(
                            append_code(e, e.v("out"), e.v("en")),
                            e.if_only(is_target_code(e, e.v("en")), e.mb.set(e.fld(e.v("st"), "any"), e.int_of(1))),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            code_t(e),
                            e.if_else(
                                e.eq(e.fld(e.v("st"), "any"), e.int_of(1)), code_of(e, e.v("out")), code_none(e, loc(e))
                            ),
                        )
                    ),
                ),
            ),
            p(
                "land",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    tm.push(e, e.v("out"), j.mark(_lbl(e, a(e, "dest")))),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        ret_m(e, e.eresult_ok(cve_t(e), cv_no(e, code_of(e, e.v("out"))))),
                    ),
                    e.let("at", e.fld(a(e, "argument"), "value")),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            cv_of_val(
                                e,
                                code_of(e, e.v("out")),
                                e.v("at"),
                                j.src("local", index=_exit_local(e, a(e, "dest"), e.v("at"))),
                            ),
                        )
                    ),
                ),
            ),
            *tm.structural_exits(e),
            tm.exit_value_hook(
                e,
                lambda cv: is_java(e, xx(e), cv),
                lambda cv: tm.unwrap_m(
                    e,
                    cast_value(e, xx(e), loc(e), acc(e, xx(e), cve_type(e, cv), "vtype_m", "base"), cv),
                    e.mb.types_exit_value(),
                ),
            ),
            p(
                "exit",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    e.if_only(
                        e.fld(a(e, "argument"), "is_some"),
                        e.seq(
                            e.let("at", e.fld(a(e, "argument"), "value")),
                            e.let(
                                "v", tm.unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("at"), a(e, "value")), code_t(e))
                            ),
                            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                            load(e, e.v("out"), e.v("v")),
                            store_into(e, e.v("out"), _exit_local(e, a(e, "dest"), e.v("at")), e.v("at")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        append_code(e, e.v("out"), cve_code(e, a(e, "value"))),
                    ),
                    tm.push(e, e.v("out"), j.jump("goto", _lbl(e, a(e, "dest")))),
                    e.ret(e.eresult_ok(code_t(e), code_of(e, e.v("out")))),
                ),
            ),
            p("drop", tm.target_drop_body(e)),
            # a function-level return passes through: the block exit carries the value to its landing, and `func_of`
            # returns it
            p("return_function", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
            p(
                "stage",
                body(
                    e,
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.if_only(
                            tm.or_b(e, is_target_code(e, cve_code(e, e.v("__l"))), e.not_(cve_has(e, e.v("__l")))),
                            ret_m(e, err_cve(e, loc(e), "java target: a nested stage may lower constants only")),
                        ),
                    ),
                    e.foreach(
                        a(e, "graft_values"),
                        "__g",
                        ret_m(e, err_cve(e, loc(e), "java target: a nested stage may not graft")),
                    ),
                    e.let("__ls", e.list_new(e.mb.eval_value())),
                    e.foreach(a(e, "lower_values"), "__l", tm.push(e, e.v("__ls"), cve_value(e, e.v("__l")))),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("stage_const"),
                                e.rec(p("loc", loc(e)), p("tree", a(e, "tree")), p("lowers", e.v("__ls"))),
                            ),
                        )
                    ),
                ),
            ),
            p("condition", body(e, e.ret(cast_value(e, xx(e), loc(e), bool_t(e), a(e, "cv"))))),
            p("if", if_hook(e, j)),
            p(
                "loop",
                body(
                    e,
                    e.let("mod", in_(e, "mod")),
                    e.let("top", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                    e.let("out", insts_new(e)),
                    tm.push(e, e.v("out"), j.mark(e.v("top"))),
                    append_code(e, e.v("out"), cve_code(e, a(e, "body"))),
                    e.if_only(e.not_(cve_ended(e, a(e, "body"))), tm.push(e, e.v("out"), j.jump("goto", e.v("top")))),
                    e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code_of(e, e.v("out"))))),
                ),
            ),
            p("match", match_hook(e, j)),
        )
    )
