"""defer.atz: a call run when a scope ends, Go's `defer`. `defer.of((f, arg))` takes a callable `f` and its argument
`arg` as values (evaluated where the call is written: their borrows and types are checked there, and what they load is
read then) and yields a constant value (no runtime representation, nothing moves) whose drop emits the call `f(arg)`
(its result, when it has one, dropped with it). So `let _d = defer.of((c.free, p))` runs `free(p)` when the binding
`_d` drops: at its block's end and on every exit through it (a return, a labeled return), in reverse binding order
like every drop, after the bindings made later and before those made earlier (so what the argument loads, bound
before it, is still live). A defer value that is not bound is a temporary: it drops at once and its call runs
there."""

from ..core import values
from ..eco_mb import p
from ..target_mb import (
    a,
    asp_id,
    asp_iface,
    bim,
    body,
    bool_t,
    cast_to_panic,
    code_none,
    code_seq,
    code_t,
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
    loc,
    lookup,
    mk,
    ok_cve,
    outer,
    ret_m,
    self_type,
    tuple_elements,
    ty_desc,
    unwrap_m,
    xx,
)

FILE = "defer.atz"


def _rec_xl(e, *fields):
    return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_obj(e, x, "dfr", "deferred call", e.rec(p("fn", cve_t(e)), p("arg", cve_t(e))))
    # The binding of a defer value: a constant (loading it yields the value again), dropped through the value's drop.
    def_obj(e, x, "dbinding", "deferred call binding", e.rec(p("cv", cve_t(e))))
    x.append(
        e.impl_interface(
            e.v("dbinding"),
            e.mb.eval_binding(),
            p("use", cv_of(e, code_none(e, loc(e)), cve_value(e, in_(e, "cv")))),
            p("drop", e.call(e.mb.eval_drop_value(), _rec_xl(e, p("cv", in_(e, "cv"))))),
            p("fork", outer(e)),
            p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "dfr",
        e.cat(e.s("deferred "), ty_desc(e, cve_type(e, in_(e, "fn")))),
        e.aspect_dispatch(e.mb.eval_aspect_drop_dynamic_id(), asp_id(e, "bind")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )

    def fn_aspect(fcv):
        return lookup(e, xx(e), cve_type(e, fcv), asp_iface(e, "function"))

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
                        e.rec(p("code", cve_code(e, a(e, "cv"))), p("binding", mk(e, "dbinding", p("cv", a(e, "cv"))))),
                    ),
                ),
            ),
        )
    )
    # Dropping the value emits the call: the function's and the argument's code, the call, and the drop of its result.
    x.append(
        e.impl_interface(
            e.v("dfr"),
            e.mb.eval_aspect_drop_dynamic(),
            p(
                "drop",
                body(
                    e,
                    e.let("fk", fn_aspect(in_(e, "fn"))),
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "function"),
                                "call",
                                e.fld(e.v("fk"), "value"),
                                _rec_xl(e, p("function", in_(e, "fn")), p("argument", in_(e, "arg"))),
                            ),
                            code_t(e),
                        ),
                    ),
                    e.if_only(e.not_(cve_has(e, e.v("r"))), ret_m(e, e.eresult_ok(code_t(e), cve_code(e, e.v("r"))))),
                    e.let(
                        "dc",
                        unwrap_m(
                            e,
                            e.call(
                                e.mb.eval_drop_value(),
                                _rec_xl(e, p("cv", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("r"))))),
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
            *tuple_elements(e, "defer.of takes (function, argument)", a(e, "argument"), "__fa", 2),
            e.let("fcv", e.call_m(e.v("__fa"), "get", e.int_of(0))),
            e.let("acv", e.call_m(e.v("__fa"), "get", e.int_of(1))),
            e.if_only(
                e.not_(e.fld(fn_aspect(e.v("fcv")), "is_some")),
                ret_m(
                    e,
                    err_cve(e, loc(e), e.cat(e.s("defer.of: not callable: "), ty_desc(e, cve_type(e, e.v("fcv"))))),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, loc(e)),
                        e.call(
                            e.eval_builtin("value_object_const"),
                            e.rec(
                                p("type", mk(e, "dfr", p("fn", e.v("fcv")), p("arg", e.v("acv")))),
                                p("data", e.tup()),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("of", e.fld(e.v("of_b"), "func")))))

    top = []
    top.append(e.let("k", e.lower(e.mb.seq(x))))
    top.append(e.ret(e.rec(p("of", e.fld(e.v("k"), "of")))))
    return top
