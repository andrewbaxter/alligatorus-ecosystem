"""option-wasm.atz / option-llvm.atz: a value that is either `some(v)` or `none`, one module per target from this
builder.

`option.type(elem)` yields `{type, own, raw, some, none, of}` for a constant element type `elem` with a zero
(values.atz's `zero_i`); `option.types({xx, loc, elem})` is the host-function face of the same (for a library making
options in its own host body, as webidl-wasm.atz does for nullable results), yielding the types `{type, own, raw,
some_t, none_t, of_t}` (`types_t`). An option is the target's tuple `(i32, elem)` (the tag, zero for none, and the
payload, `elem`'s zero when none) viewed as its own type (`raw`): it binds, is assigned, passed and returned exactly
like that tuple, but exposes no components. `some(v)`, `none(())` and `of((tag, v))` are function values, the empty
values of constructor types (returned too, as `some_t`, `none_t` and `of_t`, for types that carry them); modules hold
them in lowered setup blocks and bodies lower them. An option is read with `match`: the type implements
`eval.aspect_union` (variants `some` with the payload and `none` with the target's unit), whose `test` compares the tag
and whose `extract` yields the payload for the case to bind.

An element type with a destructor (destructor.atz) is stored as its under type, and `type` is then an owned type
over the view (`own` its adopting type; for a plain element `type` and `own` are the view itself): the constructors
take ownership of the payload (`some(v.move())`, `some(new() as own)`) and yield owned temporaries, dropping an
unmatched option destroys its payload when it holds one, and `match` moves the payload out of an option it consumes
(a temporary, or a binding's `.move()`); matched in place (a bound owned option, or one held in a record or a
container), it hands the payload out as its under value (the raw form an owned type's borrow converts to), leaving
the option as it is.
"""

from ..core import values
from ..memory import destructor
from ..memory.destructor import refuse_borrow_part, floor_none, floor_join, levels_impl
from ..eco_mb import p
from ..target_mb import (
    callable_type,
    view_result,
    TargetKind,
    owned_result,
    lower_wrap,
    retag_values,
    a,
    acc,
    and_b,
    asp_id,
    bind_empty,
    def_empty_binding,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_none,
    code_seq,
    const_eval_in,
    const_fn,
    count_let,
    count_loop,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    err_cve,
    errs_t,
    fail_ret,
    fn_def,
    fn_impl,
    fn_throws,
    graft,
    has,
    has_b,
    ident_of,
    in_,
    is_equal,
    loc,
    loc_t,
    lookup,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    ret_m,
    self_type,
    t,
    throw_err,
    ty,
    ty_desc,
    type_aspect,
    unwrap_cve_m,
    unwrap_m,
    xx,
    xx_t,
)
from .vec import const_type_arg

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "option-wasm.atz", LLVM: "option-llvm.atz"}

KINDS = ["some", "none", "of"]
# What an option type carries: the element type, the type the payload is stored as (`elem`'s under when it has a
# destructor), i32 (the tag), the target's unit (the payload type of `none`), the pair tuple type `(i32, estore)`
# the option is a view of, and whether the element has a destructor.
BASE_TYPES = ["elem", "estore", "i32", "unit", "pt"]
BASE = BASE_TYPES + ["drops", "floor"]
# A constructor also carries the type its results have: the owned option type, or the view for a plain element.
CTOR_FIELDS = BASE + ["rt"]
SOME = 0


def _staged(e, expr):
    return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def _codes(e, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def _as_pair(e, cv):
    """The option value `cv` viewed as its pair tuple."""
    return retag_values(e, cv, in_(e, "pt"))


def _variant(e, key, type_):
    return e.call(
        e.eval_builtin("aspect_union_variant"),
        e.rec(p("key", e.mb.as_(e.s(key), e.mb.types_constkey())), p("type", type_)),
    )


def _setup(e):
    """Staged in the caller's context: the option type (`type`: the owned type for an owned element, else the view),
    its adopting type (`own`), the view (`raw`) and the constructor types for `elem` (made in the host body,
    constants here), and the constructors' function values."""
    out = []
    out.append(e.let("type", e.lower(e.v("rt"))))
    out.append(e.let("own", e.lower(e.v("oown"))))
    out.append(e.let("ref", e.lower(e.v("oref"))))
    out.append(e.let("mut", e.lower(e.v("omut"))))
    out.append(e.let("raw", e.lower(e.v("view_t"))))
    for kind in KINDS:
        out.append(
            e.let(kind + "_t", e.lower(e.mb.as_(e.v(kind + "_i"), e.mb.eval_type())))
        )
        out.append(e.let(kind, e.lower(e.v(kind + "_w"))))
    out.append(
        e.ret(
            e.rec(
                p("type", e.v("type")),
                p("own", e.v("own")),
                p("ref", e.v("ref")),
                p("mut", e.v("mut")),
                p("raw", e.v("raw")),
                *[p(k, e.v(k)) for k in KINDS],
                *[p(k + "_t", e.v(k + "_t")) for k in KINDS],
            )
        )
    )
    return e.mb.seq(out)


def _objs(e, x):
    base_fields = [p(f, ty(e)) for f in BASE_TYPES] + [
        p("drops", bool_t(e)),
        p("floor", e.fld(e.v("destructor"), "floor_t")),
    ]
    def_iface(e, x, "ot_m", *base_fields)
    def_obj(e, x, "ot", "option type", e.rec(*base_fields))
    no = no_cast_to(e)

    # ---- the constructors `some(v)`, `none(())`, `of((tag, v))`: constant callables that modules bind and export,
    # one object type each (`oc_some`, `oc_none`, `oc_of`) over the option's types and its result type `rt` ----
    def result(pair_cv):
        """Ends a constructor call: the pair `pair_cv` viewed as the option type, after the callee's own code."""
        return view_result(e, pair_cv, in_(e, "rt"))

    def_empty_binding(e, x, "oebinding", "option constructor binding")

    def ctor(kind, stmts):
        """The constructor `kind`'s object type: the option's types and `rt`; its call runs `stmts`."""
        obj = "oc_" + kind
        callable_type(
            e,
            x,
            obj,
            e.cat(e.s("option." + kind + "("), ty_desc(e, in_(e, "elem")), e.s(")")),
            base_fields + [p("rt", ty(e))],
            lambda other: is_equal(
                e, xx(e), in_(e, "elem"), acc(e, xx(e), other, obj + "_m", "elem")
            ),
            "oebinding",
            stmts,
        )

    ctor(
        "some",
        [
            e.let(
                "c",
                unwrap_cve_m(
                    e, cast_value(e, xx(e), loc(e), in_(e, "elem"), a(e, "argument"))
                ),
            ),
            # an owned payload is stored as its under value (the option owns it now)
            e.let(
                "cs",
                e.if_else(
                    in_(e, "drops"),
                    retag_values(e, e.v("c"), in_(e, "estore")),
                    e.v("c"),
                ),
            ),
            result(
                _staged(
                    e,
                    e.mb.as_(e.tup(e.n(1), graft(e, e.v("cs"))), e.lower(in_(e, "pt"))),
                )
            ),
        ],
    )
    ctor(
        "none",
        [
            e.let(
                "ez",
                retag_values(
                    e,
                    unwrap_cve_m(
                        e,
                        bim(
                            e,
                            e.lower(e.fld(e.v("values"), "zero_i")),
                            "zero",
                            e.fld(
                                lookup(
                                    e,
                                    xx(e),
                                    in_(e, "estore"),
                                    e.lower(e.fld(e.v("values"), "zero_i")),
                                ),
                                "value",
                            ),
                            e.rec(p("xx", xx(e)), p("loc", loc(e))),
                        ),
                    ),
                    in_(e, "estore"),
                ),
            ),
            e.let(
                "z",
                _staged(
                    e,
                    e.mb.as_(e.tup(e.n(0), graft(e, e.v("ez"))), e.lower(in_(e, "pt"))),
                ),
            ),
            result(
                cv_of(
                    e,
                    _codes(e, cve_code(e, a(e, "argument")), cve_code(e, e.v("z"))),
                    cve_value(e, e.v("z")),
                )
            ),
        ],
    )
    ctor(
        "of",
        [
            e.if_only(
                in_(e, "drops"),
                e.seq(
                    e.let(
                        "tk",
                        lookup(
                            e,
                            xx(e),
                            cve_type(e, a(e, "argument")),
                            asp_iface(e, "tuple"),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("tk"), "is_some")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "option.of: the argument must be a (tag, value) tuple",
                            ),
                        ),
                    ),
                    e.let("els", e.list_new(e.mb.types_cve())),
                    e.foreach(
                        bim(
                            e,
                            asp_iface(e, "tuple"),
                            "take_elements",
                            e.fld(e.v("tk"), "value"),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("value", cve_value(e, a(e, "argument"))),
                            ),
                        ),
                        "er",
                        e.push(e.v("els"), unwrap_cve_m(e, e.v("er"))),
                    ),
                    count_let(e, "nels"),
                    count_loop(e, "nels", e.v("els")),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("nels"), "v"), e.int_of(2))),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "option.of: the argument must be a (tag, value) tuple",
                            ),
                        ),
                    ),
                    e.let(
                        "tag",
                        unwrap_cve_m(
                            e,
                            cast_value(
                                e,
                                xx(e),
                                loc(e),
                                in_(e, "i32"),
                                e.call_m(e.v("els"), "get", e.int_of(0)),
                            ),
                        ),
                    ),
                    e.let(
                        "ov",
                        unwrap_cve_m(
                            e,
                            cast_value(
                                e,
                                xx(e),
                                loc(e),
                                in_(e, "elem"),
                                e.call_m(e.v("els"), "get", e.int_of(1)),
                            ),
                        ),
                    ),
                    e.let("vs", retag_values(e, e.v("ov"), in_(e, "estore"))),
                    result(
                        _staged(
                            e,
                            e.mb.as_(
                                e.tup(graft(e, e.v("tag")), graft(e, e.v("vs"))),
                                e.lower(in_(e, "pt")),
                            ),
                        )
                    ),
                ),
            ),
            result(
                unwrap_cve_m(
                    e, cast_value(e, xx(e), loc(e), in_(e, "pt"), a(e, "argument"))
                )
            ),
        ],
    )

    # ---- the option type: the pair tuple's aspects, except that it has no components and matches as a union ----
    x.append(
        e.impl_interface(e.v("ot"), t(e, "ot_m"), *[p(f, in_(e, f)) for f in BASE])
    )
    levels_impl(e, x, "ot")
    self_type(
        e,
        x,
        "ot",
        e.cat(e.s("option("), ty_desc(e, in_(e, "elem")), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "union")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "ot_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("destructor"), "levels_m_id"))),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
            ],
            type_aspect(e, xx(e), in_(e, "pt"), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    is_equal(e, xx(e), in_(e, "pt"), a(e, "source_type")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.if_only(
                e.not_(is_equal(e, xx(e), in_(e, "pt"), cve_type(e, a(e, "cv")))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        "option: only the option's pair tuple can become an option",
                    ),
                ),
            ),
            e.ret(ok_cve(e, retag_values(e, a(e, "cv"), outer(e)))),
        ),
        no,
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ot_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "elem"),
                        acc(e, xx(e), a(e, "other"), "ot_m", "elem"),
                    ),
                )
            ),
        ),
    )
    # `match` reads the pair: variant `some` holds when the tag is not zero; the `none` payload is the unit.
    x.append(
        e.impl_interface(
            e.v("ot"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                e.list_new(
                    e.mb.builtin("types", "aspect_union_variant"),
                    _variant(e, "some", in_(e, "elem")),
                    _variant(e, "none", in_(e, "unit")),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.if_only(
                        e.eq(a(e, "variant_index"), e.int_of(SOME)),
                        ret_m(
                            e,
                            e.eresult_ok(
                                cve_t(e),
                                _staged(
                                    e,
                                    e.not_(
                                        e.eq(
                                            e.mb.field(graft(e, e.v("pair")), e.n(0)),
                                            e.n(0),
                                        )
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            _staged(
                                e,
                                e.eq(e.mb.field(graft(e, e.v("pair")), e.n(0)), e.n(0)),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.if_only(
                        e.eq(a(e, "variant_index"), e.int_of(SOME)),
                        e.seq(
                            e.let(
                                "payload",
                                _staged(e, e.mb.field(graft(e, e.v("pair")), e.n(1))),
                            ),
                            # An owned payload moves out of the option the match consumes: an owned temporary or
                            # the view itself; a bound owned option is matched through its `.move()`.
                            e.let(
                                "consuming",
                                or_b(
                                    e,
                                    has_b(
                                        e,
                                        xx(e),
                                        cve_type(e, a(e, "base")),
                                        e.lower(e.fld(e.v("destructor"), "owned_m")),
                                    ),
                                    is_equal(
                                        e, xx(e), outer(e), cve_type(e, a(e, "base"))
                                    ),
                                ),
                            ),
                            # Read in place (a bound owned option, or one held in a record or container), the
                            # payload is handed out as its under value (the raw, untracked form an owned type's
                            # borrow converts to), left in the option.
                            e.if_only(
                                and_b(e, in_(e, "drops"), e.not_(e.v("consuming"))),
                                ret_m(
                                    e,
                                    e.eresult_ok(
                                        cve_t(e),
                                        retag_values(
                                            e, e.v("payload"), in_(e, "estore")
                                        ),
                                    ),
                                ),
                            ),
                            ret_m(
                                e,
                                e.eresult_ok(
                                    cve_t(e),
                                    retag_values(e, e.v("payload"), in_(e, "elem")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                e.call(e.eval_builtin("value_empty"), in_(e, "unit")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _type_parts(e, fail, ret_inner):
    """Host statements over `elem` (a constant element type) binding the option's types and constructors: `rt`
    (`type`), `oown` (`own`), `view_t` (`raw`) and `<kind>_i`; `fail(msg)` leaves with the error `msg`.
    """
    return [
        refuse_borrow_part(
            e, "option.type", e.s("the element type"), e.v("elem"), fail
        ),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), ret_inner)),
        e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))),
        e.let("drops", has_b(e, xx(e), e.v("elem"), e.v("owned_m"))),
        e.if_only(
            and_b(
                e,
                e.not_(e.v("drops")),
                has_b(e, xx(e), e.v("elem"), e.mb.eval_aspect_drop_dynamic()),
            ),
            fail(
                e.cat(
                    e.s("option.type: element type "),
                    ty_desc(e, e.v("elem")),
                    e.s(" drops but is not an owned type"),
                )
            ),
        ),
        # An owned element is stored as its under value, read through a borrow and given back as the owned value.
        e.let(
            "estore",
            e.if_else(
                e.v("drops"),
                bim0(
                    e,
                    e.v("owned_m"),
                    "under",
                    e.fld(lookup(e, xx(e), e.v("elem"), e.v("owned_m")), "value"),
                ),
                e.v("elem"),
            ),
        ),
        e.let(
            "eown",
            e.if_else(
                e.v("drops"),
                e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("elem")),
                e.v("elem"),
            ),
        ),
        e.if_only(
            e.not_(
                has_b(e, xx(e), e.v("estore"), e.lower(e.fld(e.v("values"), "zero_i")))
            ),
            fail(
                e.cat(
                    e.s("option.type: element type "),
                    ty_desc(e, e.v("elem")),
                    e.s(" has no zero (values.zero_i)"),
                )
            ),
        ),
        e.let("i32", e.lower(e.v("i32"))),
        e.let("unit", e.lower(e.v("unit"))),
        # The pair tuple type `(i32, estore)` the option is a view of.
        e.let(
            "pt",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_tuple")),
                e.list_new(e.mb.eval_type(), e.v("i32"), e.v("estore")),
            ),
        ),
        # The owned option type's destroy (a dependency of the caller's module; a plain element's goes unused): it
        # destroys the payload when the tag is set, by adopting it into an owned binding that drops at once.
        e.let(
            "odestroy",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p(
                        "name",
                        e.cat(
                            e.s("option_destroy_"), ident_of(e, ty_desc(e, e.v("elem")))
                        ),
                    ),
                    p("params", e.list_new(e.mb.types_string(), e.s("o"))),
                    p(
                        "ty",
                        e.call(
                            e.lower(e.fld(e.v("lib"), "h_fn")),
                            e.rec(
                                p("params", e.list_new(e.mb.eval_type(), e.v("pt"))),
                                p("ret", e.lower(e.v("void"))),
                            ),
                        ),
                    ),
                    p(
                        "body",
                        e.stage(
                            e.if_only(
                                e.not_(e.eq(e.mb.field(e.v("o"), e.n(0)), e.n(0))),
                                e.seq(
                                    e.let(
                                        "__p",
                                        e.mb.as_(
                                            e.mb.field(e.v("o"), e.n(1)),
                                            e.lower(e.v("eown")),
                                        ),
                                    )
                                ),
                            )
                        ),
                    ),
                ),
            ),
        ),
        e.let("ot_i", mk(e, "ot", *[p(f, e.v(f)) for f in BASE])),
        e.let("view_t", e.mb.as_(e.v("ot_i"), e.mb.eval_type())),
        # The owned option type over the view (destructor.owned_of: made here, so the constructors, lowered into the
        # setup as constants, carry it); a plain element's option is the view itself.
        e.let(
            "oo",
            e.if_else(
                e.v("drops"),
                e.call(
                    e.lower(e.fld(e.v("destructor"), "owned_of")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("under", e.v("view_t")),
                        p(
                            "destroy",
                            e.stage(e.call(e.lower(e.v("odestroy")), e.v("self"))),
                        ),
                    ),
                ),
                e.rec(
                    p("type", e.v("view_t")),
                    p("own", e.v("view_t")),
                    *[
                        p(
                            kname,
                            e.call(
                                e.lower(e.fld(e.v("destructor"), kname)),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("type", e.v("view_t")),
                                ),
                            ),
                        )
                        for kname in ["ref", "mut"]
                    ],
                ),
            ),
        ),
        e.let("rt", e.fld(e.v("oo"), "type")),
        e.let("oown", e.fld(e.v("oo"), "own")),
        e.let("oref", e.fld(e.v("oo"), "ref")),
        e.let("omut", e.fld(e.v("oo"), "mut")),
        *[
            e.let(
                kind + "_i",
                mk(e, "oc_" + kind, *[p(f, e.v(f)) for f in BASE], p("rt", e.v("rt"))),
            )
            for kind in KINDS
        ],
    ]


def _types_t(e):
    """The record of types `option.types` yields."""
    return e.rec(
        p("type", ty(e)),
        p("own", ty(e)),
        p("ref", ty(e)),
        p("mut", ty(e)),
        p("raw", ty(e)),
        *[p(kind + "_t", ty(e)) for kind in KINDS],
        *[p(kind, e.mb.eval_value()) for kind in KINDS],
    )


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("unit", e.fld(e.v("lib"), "unit")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    _objs(e, x)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "option.type: argument has no value")),
        ),
        *const_type_arg(e, "option.type", e.v("argv"), "elem"),
        *_type_parts(e, fail_ret(e), cve_t(e)),
        # The constructors' lowering wrappers, made here (host code) and lowered into the result.
        *[e.let(kind + "_w", lower_wrap(e, e.v(kind + "_i"))) for kind in KINDS],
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
        "option_b",
        "option.type",
        body(e, *parts),
        result=owned_result(
            ("raw", "type"),
            *[(k, "wrapper") for k in KINDS],
            *[(k + "_t", "type") for k in KINDS],
        ),
        arg="type",
    )
    # `option.types({xx, loc, elem})`: a host function (callable from another module's host code, like
    # destructor.owned_of) yielding the same types as plain types: `{type, own, ref, mut, raw, some_t, none_t, of_t}`.
    fn_def(
        e,
        x,
        "option",
        "c_types",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("elem", ty(e))),
        _types_t(e),
    )
    fn_throws(e, "c_types", errs_t(e))
    fn_impl(
        e,
        x,
        "c_types",
        body(
            e,
            e.let("elem", a(e, "elem")),
            *_type_parts(e, lambda msg: throw_err(e, loc(e), msg), None),
            e.ret(
                e.rec(
                    p("type", e.v("rt")),
                    p("own", e.v("oown")),
                    p("ref", e.v("oref")),
                    p("mut", e.v("omut")),
                    p("raw", e.v("view_t")),
                    *[
                        p(kind + "_t", e.mb.as_(e.v(kind + "_i"), e.mb.eval_type()))
                        for kind in KINDS
                    ],
                    # the constructors' lowering wrappers
                    *[p(kind, lower_wrap(e, e.v(kind + "_i"))) for kind in KINDS],
                )
            ),
        ),
    )
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("type", e.fld(e.v("option_b"), "func")),
                p("types", e.v("c_types")),
                p("types_t", _types_t(e)),
            )
        )
    )

    return x
