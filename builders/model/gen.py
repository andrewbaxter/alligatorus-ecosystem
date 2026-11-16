"""Pieces shared by the model generators (themodel-dynamic, themodel-js, themodel-llvm, model-json, inarybay-dynamic,
inarybay-llvm)."""

from ..eco_mb import p
from ..target_mb import (
    a,
    body,
    cast_value,
    code_none,
    const_eval_in,
    const_fn,
    cv_of,
    cve_type,
    loc,
    ok_cve,
    ret_m,
    unwrap_cve_m,
    xx,
)


def map_lookup(e, map_, key, missing):
    """Statements returning `map_`'s entry for `key` (cast to a constant key); `missing` (a panic) when it has none."""
    return codec_lookup(e, map_, e.mb.as_(key, e.mb.types_constkey()), missing)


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


def parts_object(e, top, obj, desc, parts):
    """An object `obj` (described `desc`) of the definition set `d` holding `parts` ((name, `e.mb` type builder name)
    pairs), each read by an accessor method taking `()`: an object, so it lifts into the code a generator makes."""
    top.append(e.let(obj, e.def_object(e.v("d"), desc)))
    top.append(e.object_impl(e.v(obj), e.rec(*[p(n, getattr(e.mb, t_)()) for n, t_ in parts])))
    for n, t_ in parts:
        top.append(
            e.method_impl(
                e.v(obj),
                n,
                e.tup(),
                e.option_type_some(getattr(e.mb, t_)()),
                e.stage(e.seq(e.ret(e.fld(e.v("inner"), n)))),
            )
        )


CONSTV_KINDS = ["int", "bool", "str", "bytes"]


def by_constv(e, tv, build, block=None):
    """Host: `build(kind)` for the kind of the inarybay constv `tv`, its value bound as `tvv`; with `block(label,
    *stmts)` (a valued block: an arm's sequence ending in a value yields nothing) the match yields `build`'s value."""

    def arm(kind):
        bind = e.let("tvv", e.fld(e.v("__tv"), "v"))
        if block is None:
            return e.seq(bind, build(kind))
        return block("__cb", bind, build(kind))

    return e.match_of(tv, "__tv", None, *[p(kind, arm(kind)) for kind in CONSTV_KINDS])


def codec_lookup(e, map_, key_expr, missing):
    """Host statements of a codec method: the entry of `map_` at `key_expr` returned, `missing` (a panic) when it
    has none."""
    return e.seq(
        e.let("__k", key_expr),
        e.if_only(e.not_(e.call_m(map_, "has", e.v("__k"))), missing),
        e.ret(e.call_m(map_, "get", e.v("__k"))),
    )


def object_lets(e, graph, type_handle, field_value, empty):
    """Host lets of an inarybay object node's reading (`node` bound): `rec`, the code value of its struct, made from
    each field's value (`field_value()`: the cve of the field port bound as `fp`) and cast to the graph's type of
    `type_handle`; a struct without fields is `empty()`'s cve when the target gives one (llvm: a record literal with
    no fields has no value there, the type's zero is the value), else the cast of the empty record."""
    ck = e.mb.types_constkey()
    cast = unwrap_cve_m(
        e,
        cast_value(
            e,
            xx(e),
            loc(e),
            e.call_m(graph, "type", type_handle),
            cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
        ),
    )
    made = (
        cast
        if empty is None
        else e.if_else(e.eq(e.fld(e.fld(e.v("node"), "fields"), "len"), e.int_of(0)), empty(), cast)
    )
    return [
        e.let("fields", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        e.foreach(
            e.fld(e.v("node"), "fields"),
            "f",
            e.seq(
                e.let("fp", e.fld(e.v("f"), "port")),
                e.call_m(
                    e.v("fields"),
                    "put",
                    e.tup(
                        e.mb.as_(e.call_m0(e.fld(e.v("f"), "field"), "name"), ck),
                        e.eresult_ok(e.mb.types_cve(), field_value()),
                    ),
                ),
            ),
        ),
        e.let("rec", made),
    ]


def typeof_fn(e, top, qual):
    """`typeof(x)` of the module `qual` (`<qual>.typeof`, bound as `typeof_b`): the type of the value `x` as a constant,
    for naming the type of a value where no type expression names it. In a set of its own (`dt`), finished first: a
    constant function is callable only once its set is finished."""
    top.append(e.let("dt", e.define()))
    const_fn(
        e,
        top,
        "typeof_b",
        qual + ".typeof",
        body(
            e,
            ret_m(
                e,
                ok_cve(
                    e,
                    unwrap_cve_m(
                        e,
                        const_eval_in(e, xx(e), loc(e), e.stage(e.lower(cve_type(e, a(e, "argument"))))),
                    ),
                ),
            ),
        ),
        d="dt",
    )
    top.append(e.finish(e.v("dt")))
