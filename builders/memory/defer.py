"""defer.atz: code run when a scope ends, Go's `defer`. `defer.of(stage(body))` takes a staged body and yields a
constant value (no runtime representation, nothing moves) whose drop emits the body (compiled at the drop site, in its
scope; its result, when it has one, dropped with it). So `let _d = defer.of(stage(free(p)))` runs `free(p)` when the
binding `_d` drops: at its block's end and on every exit through it (a return, a labeled return), in reverse binding
order like every drop, after the bindings made later and before those made earlier (so what the body loads, bound
before it, is still live). A defer value that is not bound is a temporary: it drops at once and its body runs
there."""

from ..core import values
from ..eco_mb import p
from .borrows import rec_xl
from ..target_mb import (
    bind_value_aspects,
    drop_id,
    a,
    asp_id,
    body,
    bool_t,
    cast_to_panic,
    code_none,
    code_seq,
    code_t,
    const_eval_in,
    const_fn,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_obj,
    err_cve,
    in_,
    type_can_cast_from,
    loc,
    mk,
    ok_cve,
    outer,
    ret_m,
    self_type,
    ty_desc,
    unwrap_m,
    xx,
)

FILE = "defer.atz"


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_obj(e, x, "dfr", "deferred body", e.rec(p("body", e.mb.types_expr())))
    # The binding of a defer value: a constant (loading it yields the value again), dropped through the value's drop.
    def_obj(e, x, "dbinding", "deferred call binding", e.rec(p("cv", cve_t(e))))
    x.append(
        e.impl_interface(
            e.v("dbinding"),
            e.mb.eval_binding(),
            p("use", ok_cve(e, cv_of(e, code_none(e, loc(e)), cve_value(e, in_(e, "cv"))))),
            p("drop", e.call(e.mb.eval_drop_value(), rec_xl(e, p("cv", in_(e, "cv"))))),
            p("fork", outer(e)),
            p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "dfr",
        e.s("deferred body"),
        e.aspect_dispatch(drop_id(e), asp_id(e, "bind")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )

    x.append(
        e.impl_interface(
            e.v("dfr"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                e.eresult_ok(
                    e.mb.types_bind_result(),
                    e.call(
                        e.mb.eval_bind_result(),
                        e.rec(
                            p("code", cve_code(e, a(e, "cv"))),
                            p("binding", mk(e, "dbinding", p("cv", a(e, "cv")))),
                        ),
                    ),
                ),
            ),
        )
    )
    # Dropping the value emits the body, compiled at the drop site, and the drop of its result.
    x.append(
        e.impl_interface(
            e.v("dfr"),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            const_eval_in(e, xx(e), loc(e), in_(e, "body")),
                            code_t(e),
                        ),
                    ),
                    e.if_only(
                        e.not_(cve_has(e, e.v("r"))),
                        ret_m(e, e.eresult_ok(code_t(e), cve_code(e, e.v("r")))),
                    ),
                    e.let(
                        "dc",
                        unwrap_m(
                            e,
                            e.call(
                                e.mb.eval_drop_value(),
                                rec_xl(
                                    e,
                                    p(
                                        "cv",
                                        cv_of(
                                            e,
                                            code_none(e, loc(e)),
                                            cve_value(e, e.v("r")),
                                        ),
                                    ),
                                ),
                            ),
                            code_t(e),
                        ),
                    ),
                    e.ret(code_seq(e, cve_code(e, e.v("r")), e.v("dc"))),
                ),
            ),
        )
    )
    const_fn(
        e,
        x,
        "of_b",
        "defer.of",
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "argument"))),
                ret_m(e, err_cve(e, loc(e), "defer.of: the argument has no value")),
            ),
            # A staged body is an expr constant (the const form of `types.expr`, which converts to it).
            e.if_only(
                e.not_(
                    type_can_cast_from(
                        e,
                        xx(e),
                        loc(e),
                        e.mb.types_expr(),
                        cve_type(e, a(e, "argument")),
                    )
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("defer.of takes a staged body, not a "),
                            ty_desc(e, cve_type(e, a(e, "argument"))),
                        ),
                    ),
                ),
            ),
            # The deferred value: its type over the staged body (a constant `types.expr`: its host cell).
            e.let(
                "cell",
                e.call(e.eval_builtin("expr_cell"), cve_value(e, a(e, "argument"))),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, loc(e)),
                        e.call(
                            e.eval_builtin("value_empty"),
                            mk(e, "dfr", p("body", e.v("cell"))),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("of", e.fld(e.v("of_b"), "func")))))

    return x
