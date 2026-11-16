"""Pieces shared by the model generators (themodel-dynamic, model-json, inarybay-dynamic)."""

from ..eco_mb import p


def map_lookup(e, map_, key, missing):
    """Statements returning `map_`'s entry for `key` (as a constant key); `missing` (a panic) when it has none."""
    return e.seq(
        e.let("__k", e.mb.as_(key, e.mb.types_constkey())),
        e.if_only(e.not_(e.call_m(map_, "has", e.v("__k"))), missing),
        e.ret(e.call_m(map_, "get", e.v("__k"))),
    )


def gen_body(e, name, piece, *extra):
    """A generated function's body: a stage calling the constant function bound from `name_b` over the codec `c`,
    the model piece `piece` (lowered: a constant or a key) and the parameters `extra` (the code is made when the
    body compiles)."""
    return e.stage(e.call(e.lower(e.lower(e.fld(e.v(name + "_b"), "func"))), e.tup(e.lower(e.v("c")), piece, *extra)))


def cf_impl(e, out, name, body_):
    """The implementation of the declared constant function `name` (bound as `<name>_b`)."""
    out.append(
        e.call_m(
            e.v(name + "_b"),
            "impl",
            e.rec(
                p("impl_body", e.stage(body_)),
                p("exception_type", e.mb.opt_none_type()),
                p("description", e.opt_none(e.mb.types_string())),
            ),
        )
    )


def int_width_chain(e, r, cases, fallback):
    """Nested ifs over an int view `r` (an expression with `bits` and `signed`): the expression of the case whose
    `(signed, bits)` it has, else `fallback`. `cases`: ((signed, bits), expression) pairs."""
    out = fallback
    for (signed, bits), expr in cases:
        cond = e.if_else(
            e.eq(e.fld(r, "bits"), e.int_of(bits)),
            e.fld(r, "signed") if signed else e.not_(e.fld(r, "signed")),
            e.mb.as_(e.b(False), e.mb.types_bool()),
        )
        out = e.if_else(cond, expr, out)
    return out
