"""handle-wasm.atz / handle-llvm.atz: a newtype, a target value viewed as its own type, one module per target from
this builder.

`handle.type(under)` yields `{type, of, raw}` for a constant target integer type `under`: the handle type (`type`),
`of(x)`, a function value making the handle of an `under` value, and `raw(h)`, the `under` value of a handle. A
handle is `under`'s value viewed as its own type: it binds, is assigned (only a handle of the type), compares with
`==` (the same), passes to and returns
from functions and is stored (values.atz `size`, `zero`, `hash`) exactly like `under`, but nothing else converts
into it or out of it, and `under`'s arithmetic, ordering and bit operations are not its: an index that names a
thing (a store's section) is told apart from every other integer, and from the handles of other `handle.type`
results (each call mints an identity)."""

from ..core import values
from ..eco_mb import p
from ..target_mb import (
    TargetKind,
    lower_wrap,
    retag_values,
    a,
    acc,
    and_b,
    asp_id,
    bind_empty,
    def_empty_binding,
    bim,
    body,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_seq,
    const_eval_in,
    cve_t,
    const_fn,
    cv_of,
    cve_code,
    cve_has,
    cve_value,
    def_iface,
    def_obj,
    err_cve,
    fresh_unique,
    has,
    in_,
    is_equal,
    loc,
    lookup_v,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    op,
    op_iface,
    op_id,
    or_b,
    outer,
    ret_m,
    self_type,
    str_,
    t,
    try_er,
    ty,
    ty_desc,
    type_aspect,
    unique_t,
    unwrap_cve_m,
    unwrap_m,
    xx,
)
from .vec import const_type_arg

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "handle-wasm.atz", LLVM: "handle-llvm.atz"}

# The conversions, by name: the types they convert from and to (`of`: the under value to the handle, `raw`: back).
CONVERSIONS = {"of": ("under", "ht_t"), "raw": ("ht_t", "under")}
KINDS = list(CONVERSIONS)
# What a handle type carries: its identity and its representation.
FIELDS = [("id", unique_t), ("under", ty)]
# A conversion function carries its name and the types it converts from and to.
FN_FIELDS = [("name", str_), ("from", ty), ("to", ty)]


def _delegated(e, key):
    """Whether the aspect `key` is one a handle takes from its under type: its target type, storage, size and
    alignment, hashing, equality and assignment (never the target's integer aspect: that is what lets a numeric
    literal convert and what `wrap`/`trunc` read)."""
    ids = [e.lower(e.fld(e.v("lib"), "type_id"))]
    ids += [
        e.lower(e.fld(e.v("values"), n))
        for n in ["size_id", "align_id", "zero_id", "hash_id", "eq_id"]
    ]
    ids += [asp_id(e, n) for n in ["initial_bind", "bind"]]
    test = e.eq(key, ids[0])
    for i in ids[1:]:
        test = or_b(e, test, e.eq(key, i))
    return test


def _fn(e, x):
    """`hf{name, from, to}`: `of` and `raw`, the callables converting a value of `from` to one of `to` (the under
    value to the handle, or back)."""
    fields = [p(f, ft(e)) for f, ft in FN_FIELDS]
    def_empty_binding(e, x, "hebinding", "handle conversion binding")
    def_iface(e, x, "hf_m", *fields)
    def_obj(e, x, "hf", "handle conversion", e.rec(*fields))
    x.append(
        e.impl_interface(
            e.v("hf"), t(e, "hf_m"), *[p(f, in_(e, f)) for f, _ in FN_FIELDS]
        )
    )
    self_type(
        e,
        x,
        "hf",
        e.cat(
            e.s("handle."),
            in_(e, "name"),
            e.s("("),
            ty_desc(e, in_(e, "from")),
            e.s(")"),
        ),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        no_cast_from(e),
        cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "hf_m"),
                    and_b(
                        e,
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "from"),
                            acc(e, xx(e), a(e, "other"), "hf_m", "from"),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "to"),
                            acc(e, xx(e), a(e, "other"), "hf_m", "to"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("hf"), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, "hebinding"))
        )
    )

    def convert(from_, to):
        """Statements ending the call: the argument as `from_`, viewed as `to`, after the callee's own code."""
        return [
            e.let(
                "c",
                unwrap_cve_m(
                    e, cast_value(e, xx(e), loc(e), in_(e, from_), a(e, "argument"))
                ),
            ),
            e.let("r", retag_values(e, e.v("c"), in_(e, to))),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of(
                        e,
                        unwrap_m(
                            e,
                            code_seq(
                                e, cve_code(e, a(e, "function")), cve_code(e, e.v("r"))
                            ),
                            e.mb.types_cve(),
                        ),
                        cve_value(e, e.v("r")),
                    ),
                ),
            ),
        ]

    x.append(
        e.impl_interface(
            e.v("hf"),
            e.eval_builtin("aspect_function"),
            p("call", body(e, *convert("from", "to"))),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _objs(e, x):
    _fn(e, x)
    fields = [p(f, ft(e)) for f, ft in FIELDS]
    def_iface(e, x, "ht_m", *fields)
    def_obj(e, x, "ht", "handle type", e.rec(*fields))
    x.append(
        e.impl_interface(e.v("ht"), t(e, "ht_m"), *[p(f, in_(e, f)) for f, _ in FIELDS])
    )
    # ---- the type: the under type's storage aspects; only itself converts into it, it converts to nothing ----
    self_type(
        e,
        x,
        "ht",
        e.cat(e.s("handle("), ty_desc(e, in_(e, "under")), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), lv(e, "ht_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), op_id(e, "eq")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), op_id(e, "ne")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "set")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
            ],
            e.if_else(
                _delegated(e, a(e, "key")),
                type_aspect(e, xx(e), in_(e, "under"), a(e, "key")),
                e.opt_none(e.mb.types_aspect()),
            ),
        ),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "source_type")))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ht_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "ht_m", "id")),
                )
            ),
        ),
    )
    # Assignment: the under's store of the value (only a handle of the type), viewed as the under. A delegated `set`
    # would convert the value to the under type itself, which a handle refuses.
    x.append(
        e.impl_interface(
            e.v("ht"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let(
                        "hv",
                        unwrap_cve_m(
                            e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value"))
                        ),
                    ),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            lookup_v(e, xx(e), in_(e, "under"), e.mb.eval_aspect_set()),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("target", a(e, "target")),
                                p("value", retag_values(e, e.v("hv"), in_(e, "under"))),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # `==` and `!=`: only another handle of the type compares (the under's comparison of the two under values).
    for op_ in ["eq", "ne"]:
        op(
            e,
            x,
            "ht",
            op_,
            try_er(
                e,
                e.seq(
                    e.let(
                        "rc",
                        unwrap_cve_m(
                            e, cast_value(e, xx(e), loc(e), outer(e), a(e, "reference"))
                        ),
                    ),
                    e.ret(
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                op_iface(e, op_),
                                op_,
                                lookup_v(e, xx(e), in_(e, "under"), op_iface(e, op_)),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p(
                                        "base",
                                        retag_values(e, a(e, "base"), in_(e, "under")),
                                    ),
                                    p(
                                        "reference",
                                        retag_values(e, e.v("rc"), in_(e, "under")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                cve_t(e),
            ),
        )


def _setup(e):
    """Staged in the caller's context: the handle type and the conversion functions (made in the host body,
    constants here)."""
    out = [e.let("type", e.lower(e.v("ht_i")))]
    for kind in KINDS:
        out.append(e.let(kind, e.lower(e.v(kind + "_w"))))
    out.append(
        e.ret(e.rec(p("type", e.v("type")), *[p(kind, e.v(kind)) for kind in KINDS]))
    )
    return e.mb.seq(out)


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    _objs(e, x)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "handle.type: argument has no value")),
        ),
        *const_type_arg(e, "handle.type", e.v("argv"), "under"),
        e.let("ht_i", mk(e, "ht", p("id", fresh_unique(e)), p("under", e.v("under")))),
        e.let("ht_t", e.mb.as_(e.v("ht_i"), e.mb.eval_type())),
        *[
            e.let(
                k_ + "_i",
                mk(
                    e, "hf", p("name", e.s(k_)), p("from", e.v(from_)), p("to", e.v(to))
                ),
            )
            for k_, (from_, to) in CONVERSIONS.items()
        ],
        # The conversions' lowering wrappers, made here (host code) and lowered into the result.
        *[e.let(k_ + "_w", lower_wrap(e, e.v(k_ + "_i"))) for k_ in KINDS],
        e.ret(
            e.eresult_ok(
                e.mb.types_cve(),
                unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(_setup(e)))),
            )
        ),
    ]
    const_fn(
        e,
        x,
        "handle_b",
        "handle.type",
        body(e, *parts),
        result=("rec", [("type", "type")] + [(k, "wrapper") for k in KINDS]),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("handle_b"), "func")))))

    return x
