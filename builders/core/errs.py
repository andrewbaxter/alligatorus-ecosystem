"""errs.atz: deferred errors for host code (target hooks, const functions, other in-compiler code on the dynamic
target), so independent sub-results report their errors together instead of the first one alone. Failures are
results (`eresult`), never thrown: like the compiler's `Erb`, a collector gathers the errors of every independent
result, and the code returns them together once all have run.

- `collector(())` makes a collector: a `list(expr_err)`.
- `add((c, res))` (a const function) adds the errors of the result `res` (an `eresult(T)`) to `c` when it failed.
- `leave(c)` (a const function), for module-level code (no error channel), leaves with `c`'s errors by
  `eval.compile_errors` when it holds any.

Host functions return the collected errors with `target_mb.fail_if_any` (in a failing host function or `as_er`) or
as `eresult(T).errs(c)`; `target_mb.deferred`/`deferred_m` bind independent results that way.
"""

from ..eco_mb import p
from ..target_mb import (
    a,
    and_b,
    asp_iface,
    body,
    cast_value,
    compile_errs,
    const_eval_in,
    const_fn,
    cve_has,
    cve_t,
    cve_type,
    err_cve,
    errs_t,
    fn_def,
    fn_impl,
    loc,
    lookup,
    ret_m,
    tuple_parts,
    unwrap_cve_m,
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


def _leave(e, x):
    """`leave(c)`: where no error channel exists (module-level code at its runtime), `c`'s errors leave by
    `eval.compile_errors` when it holds any; staged in the caller."""
    const_fn(
        e,
        x,
        "leave_b",
        "errs.leave",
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
                            e.if_only(e.not_(e.eq(e.fld(e.v("__c"), "len"), e.int_of(0))), compile_errs(e, e.v("__c"))),
                        )
                    ),
                )
            ),
        ),
    )


def _add(e, x):
    """`add((c, res))`: the failure `res`'s errors go into the collector `c`, staged in the caller; no value."""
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
    fn_def(e, x, TARGET, "collector", e.tup(), errs_t(e))
    fn_impl(e, x, "collector", body(e, e.ret(e.list_new(e.mb.builtin("types", "expr_err")))))
    _add(e, x)
    _leave(e, x)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("collector", e.v("collector")),
                p("add", e.fld(e.v("add_b"), "func")),
                p("leave", e.fld(e.v("leave_b"), "func")),
            )
        )
    )
    return x
