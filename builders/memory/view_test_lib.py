"""view-test-lib-llvm.atz: a test library (loans-test's): `view.of(b)`, for a constant borrow type `b`
(lifetimes.atz), is a handle type over `b` (target_mb's `handle_type`, made from its representation) whose one place
`n` is the field `n` of the borrowed record: the shape of a library state handle over a record's mutable borrow
(json-llvm.atz's parser places). A loaded borrow binding converts to it by its own conversion to `b` first, so the
reservation its load holds ends there, and the handle ends the one the conversion's borrow holds (loans-test
`view`)."""

from ..core import values
from ..eco_mb import p
from ..target_mb import (
    TargetLlvm,
    a,
    body,
    const_eval_in,
    const_fn,
    const_type_arg,
    cve_has,
    err_cve,
    handle_type,
    loc,
    mk,
    ret_m,
    ty,
    unwrap_cve_m,
    xx,
)

FILE = "view-test-lib-llvm.atz"


def module(e):
    tg = TargetLlvm()
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    handle_type(
        e,
        x,
        "vw",
        "vw_m",
        "record view",
        [p("rm", ty(e))],
        {"n": lambda self_as: e.fld(self_as("rm"), "n")},
        [],
        under="rm",
    )
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "view.of: argument has no value")),
        ),
        *const_type_arg(e, "view.of", e.v("argv"), "rm"),
        e.let("vw_t", e.mb.as_(mk(e, "vw", p("rm", e.v("rm"))), e.mb.eval_type())),
        e.ret(
            e.eresult_ok(
                e.mb.types_cve(),
                unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("vw_t"))))),
            )
        ),
    ]
    const_fn(e, x, "of_b", "view.of", body(e, *parts), result="type", arg="type")
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("of", e.fld(e.v("of_b"), "func")))))
    return x
