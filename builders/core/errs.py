"""errs.atz: deferred errors for host code (target hooks, const functions, other in-compiler code on the dynamic
target), so independent sub-results report their errors together instead of the first one alone.

- `collector(())` makes a collector: a `list(expr_err)` the failures of the results wrapped with it are added to.
- `wrap((c, res))` (a const function) takes the collector `c` and a result `res` (an `eresult(T)`) and yields `res`
  as a wrapped result: `res`'s errors, when it failed, are added to `c` at once. A wrapped result reads as its `T`:
  a field of it (so a method of it too) and a conversion of it (`as`, an argument or result of type `T` or of
  anything `T` converts to) take the value when `res` succeeded and otherwise throw everything `c` holds at that
  moment (a `list(expr_err)`, so the code reading it is one that declares, or catches, that exception type). A
  wrapped result is not assignable; it binds, is passed and dropped as `res`.
- `add((c, res))` (a const function) adds a failure's errors to `c` and yields nothing: for results kept in a
  list (a loop's), which wrapped results cannot be the elements of; `end` then throws before the list is read.
- `end(c)` (a const function) throws `c`'s errors when it holds any.
- `leave(c)` (a const function) is `end` for code with no error channel: `c`'s errors leave by
  `eval.compile_errors` (ending control; the stage boundary reports them) when it holds any.

The order is: wrap every independent result first, then read any of them. Reading a failed result throws the
errors gathered so far, and results wrapped after that point are never evaluated. A failed result that is never
read reports nothing unless `end(c)` runs after the last wrap, so code that may leave results unread ends with
`end(c)`.

A wrapped failure holds `c` itself as its error list (the same list object), so the errors added to `c` after the
failure was wrapped are part of what reading it throws.
"""

from ..eco_mb import p
from ..memory import borrows
from ..memory.borrows import (
    binding_t,
    dispatch,
    rec_xl,
    retag_m,
)
from ..memory.readonly import plain_binding, under_drop
from ..target_mb import (
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    body,
    bool_t,
    cast_value,
    compile_errs,
    const_eval_in,
    const_fn,
    cve_has,
    cve_t,
    cve_type,
    def_iface,
    def_obj,
    err_cve,
    errs_t,
    fn_def,
    fn_impl,
    has,
    in_,
    is_equal,
    loc,
    lookup,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    ret_m,
    self_type,
    t,
    tuple_parts,
    ty,
    ty_desc,
    type_aspect,
    unwrap_cve_m,
    unwrap_m,
    xx,
)
from . import values

FILE = "errs.atz"

TARGET = "errs"


def _ok_type(e, name, rt):
    """The `ok` variant's type of the eresult type `rt` (statements binding it to `okt`, leaving the const function
    with an error when `rt` is no eresult)."""
    union_t = asp_iface(e, "union")
    variant_key = e.mb.types_constkey()

    def key_is(i, name):
        return e.eq(
            e.fld(e.call_m(e.v("vs"), "get", e.int_of(i)), "key"),
            e.mb.as_(e.s(name), variant_key),
        )

    return [
        e.let("uk", lookup(e, xx(e), rt, union_t)),
        e.if_only(
            e.not_(e.fld(e.v("uk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), name + ": the result is not an eresult")),
        ),
        e.let("vs", e.pipe(e.fld(e.v("uk"), "value"), e.fld(union_t, "variants"), e.tup())),
        e.if_only(
            e.not_(
                and_b(
                    e,
                    e.eq(e.fld(e.v("vs"), "len"), e.int_of(2)),
                    and_b(e, key_is(0, "ok"), key_is(1, "errs")),
                )
            ),
            ret_m(e, err_cve(e, loc(e), name + ": the result is not an eresult")),
        ),
        e.let("okt", e.fld(e.call_m(e.v("vs"), "get", e.int_of(0)), "type")),
    ]


def _unwrap(e, cv, ret_inner):
    """Host expression: the `T` value of the wrapped result `cv` (a variable), staged as `ok` or a throw of the
    collector's errors; staging errors leave the method with an eresult of `ret_inner`."""
    return unwrap_m(
        e,
        const_eval_in(
            e,
            xx(e),
            loc(e),
            e.stage(
                e.match_of(
                    e.mb.graft(e.v(cv)),
                    "__x",
                    None,
                    p("ok", e.v("__x")),
                    p("errs", e.mb.throw_(e.v("__x"))),
                )
            ),
        ),
        ret_inner,
    )


def _wt(e, x):
    def rt():
        return in_(e, "rt")

    def okt():
        return in_(e, "t")

    x.append(e.impl_interface(e.v("wt"), t(e, "wt_m"), p("rt", rt()), p("t", okt())))
    self_type(
        e,
        x,
        "wt",
        e.cat(e.s("wrapped "), ty_desc(e, rt())),
        e.mb.if_of(
            [
                # Not matchable: a wrapped result reads as its value, never as the eresult it is.
                (e.eq(a(e, "key"), asp_id(e, "union")), e.opt_none(e.mb.types_aspect())),
            ],
            dispatch(
                e,
                [
                    asp_id(e, "set"),
                    asp_id(e, "field"),
                    asp_id(e, "bind"),
                    asp_id(e, "initial_bind"),
                    e.mb.eval_aspect_drop_dynamic_id(),
                    lv(e, "wt_m_id"),
                ],
                type_aspect(e, xx(e), rt(), a(e, "key")),
            ),
        ),
        # Only `wrap` makes one; a wrapped result is its own type.
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "source_type")))),
        body(
            e,
            e.if_only(
                e.not_(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv")))),
                ret_m(e, err_cve(e, loc(e), "only errs.wrap makes a wrapped result")),
            ),
            e.ret(ok_cve(e, a(e, "cv"))),
        ),
        # It converts to itself, to `T` (the value, or the throw) and to what `T` converts to.
        e.if_else(
            or_b(
                e,
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                is_equal(e, xx(e), okt(), a(e, "dest_type")),
            ),
            e.mb.as_(e.b(True), bool_t(e)),
            bim(
                e,
                e.mb.eval_type(),
                "can_cast_to",
                okt(),
                rec_xl(e, p("dest_type", a(e, "dest_type"))),
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("ev", retag_m(e, a(e, "cv"), rt(), cve_t(e))),
            e.let("v", _unwrap(e, "ev", cve_t(e))),
            e.if_only(
                is_equal(e, xx(e), okt(), a(e, "dest_type")),
                ret_m(e, ok_cve(e, e.v("v"))),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_type(),
                    "cast_to",
                    okt(),
                    rec_xl(e, p("cv", e.v("v")), p("dest_type", a(e, "dest_type"))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "wt_m"),
                    is_equal(e, xx(e), rt(), acc(e, xx(e), a(e, "other"), "wt_m", "rt")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt"),
            e.mb.eval_aspect_set(),
            p("set", err_cve(e, loc(e), "a wrapped result cannot be assigned")),
        )
    )
    # A field of the value: the value (or the throw), then `T`'s field of it.
    x.append(
        e.impl_interface(
            e.v("wt"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("tf", lookup(e, xx(e), okt(), asp_iface(e, "field"))),
                    e.if_only(
                        e.not_(e.fld(e.v("tf"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "the value has no fields")),
                    ),
                    e.let("ev", retag_m(e, a(e, "value"), rt(), cve_t(e))),
                    e.let("tv", _unwrap(e, "ev", cve_t(e))),
                    e.ret(
                        bim(
                            e,
                            asp_iface(e, "field"),
                            "field",
                            e.fld(e.v("tf"), "value"),
                            rec_xl(e, p("value", e.v("tv")), p("key", a(e, "key"))),
                        )
                    ),
                ),
            ),
        )
    )
    under_drop(e, x, "wt", rt)
    borrows.bind_wrapping(
        e,
        x,
        "wt",
        "errs",
        rt(),
        lambda inner, rt_: mk(e, "wb", p("inner", inner), p("ty", outer(e))),
    )
    plain_binding(
        e,
        x,
        "wb",
        "wbsetter",
        lambda: in_(e, "ty"),
        lambda inner: mk(e, "wb", p("inner", inner), p("ty", in_(e, "ty"))),
    )


def _pair_arg(e, name):
    """Statements reading the const function `name`'s argument `(collector, result)`: `ccv` the collector, `rcv` the
    result, `rt` its eresult type and `okt` the `ok` type, leaving with the parts' errors together."""
    return [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), name + ": argument has no value")),
        ),
        e.let("tk", tuple_parts(e, xx(e), loc(e), e.v("argv"))),
        e.if_only(
            e.not_(
                and_b(
                    e,
                    e.fld(e.v("tk"), "is_some"),
                    e.eq(e.fld(e.fld(e.v("tk"), "value"), "len"), e.int_of(2)),
                )
            ),
            ret_m(e, err_cve(e, loc(e), name + ": argument must be a tuple (collector, result)")),
        ),
        e.let("cpart", e.call_m(e.fld(e.v("tk"), "value"), "get", e.int_of(0))),
        e.let("rpart", e.call_m(e.fld(e.v("tk"), "value"), "get", e.int_of(1))),
        # Both parts' errors together.
        e.let("perrs", e.list_new(e.mb.builtin("types", "expr_err"))),
        *[
            e.match_of(
                e.v(part),
                "__pe",
                None,
                p("ok", e.seq()),
                p("errs", e.foreach(e.v("__pe"), "__e", e.push(e.v("perrs"), e.v("__e")))),
            )
            for part in ("cpart", "rpart")
        ],
        e.if_only(
            e.not_(e.eq(e.fld(e.v("perrs"), "len"), e.int_of(0))),
            ret_m(e, e.eresult_errs(cve_t(e), e.v("perrs"))),
        ),
        e.let(
            "ccv",
            unwrap_cve_m(e, cast_value(e, xx(e), loc(e), errs_t(e), unwrap_cve_m(e, e.v("cpart")))),
        ),
        e.let("rcv", unwrap_cve_m(e, e.v("rpart"))),
        e.if_only(
            e.not_(cve_has(e, e.v("rcv"))),
            ret_m(e, err_cve(e, loc(e), name + ": the result has no value")),
        ),
        e.let("rt", cve_type(e, e.v("rcv"))),
        *_ok_type(e, name, e.v("rt")),
    ]


def _wrap(e, x):
    const_fn(
        e,
        x,
        "wrap_b",
        "errs.wrap",
        body(
            e,
            *_pair_arg(e, "errs.wrap"),
            e.let("wty", e.mb.as_(mk(e, "wt", p("rt", e.v("rt")), p("t", e.v("okt"))), ty(e))),
            # Staged in the caller: a failure's errors go into the collector and the failure is rebuilt over the
            # collector itself, so what reading it throws is everything gathered by then.
            e.let(
                "sv",
                unwrap_cve_m(
                    e,
                    const_eval_in(
                        e,
                        xx(e),
                        loc(e),
                        e.stage(
                            e.mb.labeled(
                                "w",
                                e.seq(
                                    e.let("__c", e.mb.graft(e.v("ccv"))),
                                    e.let("__r", e.mb.graft(e.v("rcv"))),
                                    e.mb.return_to(
                                        "w",
                                        e.match_of(
                                            e.v("__r"),
                                            "__x",
                                            None,
                                            p("ok", e.v("__r")),
                                            p(
                                                "errs",
                                                e.seq(
                                                    e.foreach(
                                                        e.v("__x"),
                                                        "__e",
                                                        e.push(e.v("__c"), e.v("__e")),
                                                    ),
                                                    e.ret(e.eresult_errs(e.lower(e.v("okt")), e.v("__c"))),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
            e.ret(ok_cve(e, retag_m(e, e.v("sv"), e.v("wty"), cve_t(e)))),
        ),
    )


def _exit_fn(e, x, bind, name, exit_):
    """The const function `name` (bound as `bind`) taking a collector: staged in the caller, its errors leave by
    `exit_(errors)` when it holds any."""
    const_fn(
        e,
        x,
        bind,
        name,
        body(
            e,
            e.let("ccv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), errs_t(e), a(e, "argument")))),
            e.ret(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(
                        e.seq(
                            e.let("__c", e.mb.graft(e.v("ccv"))),
                            e.if_only(e.not_(e.eq(e.fld(e.v("__c"), "len"), e.int_of(0))), exit_(e.v("__c"))),
                        )
                    ),
                )
            ),
        ),
    )


def _end(e, x):
    """`end(c)`: a throw, staged in the caller (so it is the caller's, guarded by its catch or exception type)."""
    _exit_fn(e, x, "end_b", "errs.end", e.mb.throw_)


def _leave(e, x):
    """`leave(c)`: where no error channel exists (a hook whose contract yields a plain value, module code at its
    runtime), `c`'s errors leave by `eval.compile_errors`."""
    _exit_fn(e, x, "leave_b", "errs.leave", lambda errs: compile_errs(e, errs))


def _add(e, x):
    """`add((c, res))`: a failure's errors go into the collector, staged in the caller; no value. For results kept in
    a list (a loop's), which a wrapped result's type, made at each `wrap`, cannot be the element of."""
    const_fn(
        e,
        x,
        "add_b",
        "errs.add",
        body(
            e,
            *_pair_arg(e, "errs.add"),
            e.ret(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(
                        e.seq(
                            e.let("__c", e.mb.graft(e.v("ccv"))),
                            e.match_of(
                                e.mb.graft(e.v("rcv")),
                                "__x",
                                None,
                                p("ok", e.seq()),
                                p("errs", e.foreach(e.v("__x"), "__e", e.push(e.v("__c"), e.v("__e")))),
                            ),
                        )
                    ),
                )
            ),
        ),
    )


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(e, x, "wt_m", p("rt", ty(e)), p("t", ty(e)))
    def_obj(e, x, "wt", "wrapped result type", e.rec(p("rt", ty(e)), p("t", ty(e))))
    def_obj(
        e,
        x,
        "wb",
        "wrapped result binding",
        e.rec(p("inner", binding_t(e)), p("ty", ty(e))),
    )
    def_obj(
        e,
        x,
        "wbsetter",
        "wrapped result binding setter",
        e.rec(p("setter", borrows.setter_t(e)), p("ty", ty(e))),
    )
    x.append(
        e.method_impl(
            e.v("wb"),
            "inner",
            e.tup(),
            e.option_type_some(binding_t(e)),
            e.stage(in_(e, "inner")),
        )
    )
    _wt(e, x)
    _wrap(e, x)
    fn_def(e, x, TARGET, "collector", e.tup(), errs_t(e))
    fn_impl(e, x, "collector", body(e, e.ret(e.list_new(e.mb.builtin("types", "expr_err")))))
    _add(e, x)
    _end(e, x)
    _leave(e, x)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("collector", e.v("collector")),
                p("add", e.fld(e.v("add_b"), "func")),
                p("end", e.fld(e.v("end_b"), "func")),
                p("leave", e.fld(e.v("leave_b"), "func")),
                p("wrap", e.fld(e.v("wrap_b"), "func")),
            )
        )
    )
    return x
