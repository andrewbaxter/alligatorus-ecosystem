"""option-wasm.atz / option-llvm.atz: a value that is either `some(v)` or `none`, one module per target from this
builder.

`option.type(elem)` yields `{type, own, raw, some, none, of}` for a constant element type `elem` with a zero
(values.atz's `zero_i`); `option.types({xx, loc, elem})` is the host-function face of the same (for a library making
options in its own host body, as webidl-wasm.atz does for nullable results), yielding the types `{type, own, raw,
some_t, none_t, of_t}` (`types_t`). An option is laid out as union.atz lays out a union of `some` and `none`: the
target's tuple `(i32, s1, ..., sn)` (the tag, zero for none, then the element's parts; a unit element has none) viewed
as its own type (`raw`): it binds, is assigned, passed and returned exactly like that tuple, but exposes no components.
On llvm the one part is the storage holding the element whole (the target's `union_storage`; zero when none), so an
element (a record, a tuple, a union) is a place of its own layout inside an option that is one. On wasm the parts are
the slots of the element's leaves (the target's `flat_slots`, derived from the element type alone through the target's
value aspects, every element flattened, owned or not; their zeros when none), every slot type with a zero and not
dropping. `some(v)`, `none(())` and `of((tag, v))` are function values, the empty values of constructor types (returned
too, as `some_t`, `none_t` and `of_t`, for types that carry them); modules hold them in lowered setup blocks and bodies
lower them. An option is read with `match`: the type implements `eval.aspect_union` (variants `some` with the payload
and `none` with the target's unit), whose `test` compares the tag and whose `extract` reads the payload from its parts
(the storage's view, or its slots rebuilt by the target's `flat_join`) for the case to bind.

An element type with a destructor (destructor.atz) makes the option drop; `type` and `own` are the view itself either
way (the option is an owner over its tuple, `ref` and `mut` destructor's borrow types of it). The storage stays the
plain tuple; the ownership is tracked by the bound option's binding (`tagged.py`): it keeps whether the payload was
moved out, and is a root in the borrow tracker. The constructors take ownership of the payload (`some(v.move())`,
`some(new() as own)`) and yield owned temporaries, dropping an unmatched option destroys its payload (read from its
parts) when it holds one, and `match` moves the payload out of an option it consumes (a temporary, or a bound option:
the case gets the payload as an owned value and the binding marks it moved; a binding's `.move()`); matched in
place (an option borrowed, or one held in a record or a container), it hands the payload out as its under value (the
raw form an owned type's borrow converts to), leaving the option as it is.
"""

from .. import target_mb as tm
from . import tagged
from ..core import elem_view, errs, values
from ..memory import destructor, lifetimes
from ..memory.borrows import bind_exports
from ..memory.destructor import refuse_borrow_part, floor_none, floor_join, levels_impl
from ..eco_mb import p
from ..target_mb import (
    bind_value_aspects,
    drop_i,
    drop_id,
    elem_id,
    Fail,
    deferred_m,
    fail_collect,
    fail_errs,
    fail_gathered,
    gather_let,
    tuple_elements_any,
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
    def_empty_binding,
    bim,
    body,
    bool_t,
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
    fail_ret,
    fn_def,
    fn_impl,
    fn_fails,
    graft,
    has,
    has_b,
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
    fail_err,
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
# What an option type carries: the element type, i32 (the tag), the target's unit (the payload type of `none`), the
# tuple type `(i32, s1, ..., sn)` the option is a view of, whether the element has a destructor, its level floor, the
# slot types of the element's leaves (`slots`) and the part index of each (`spool`: none for a unit element).
BASE_TYPES = ["elem", "i32", "unit", "pt"]
BASE = BASE_TYPES + ["drops", "floor", "slots", "spool"]
# A constructor also carries the type its results have: the owned option type, or the view for a plain element.
CTOR_FIELDS = BASE + ["rt"]
SOME = 0


def _spool_t(e):
    return e.call(e.mb.types_option(), e.list_type(tm.int_t(e)))


def _split_t(e):
    """What the target's `flat_split` yields: the code read, and the leaves."""
    return e.rec(p("code", tm.code_t(e)), p("leaves", e.list_type(cve_t(e))))


def _split(e, cv, target):
    """The parts of the element value `cv` and the code reading them (`_split_t`): its leaves (wasm, the target's
    `flat_split`), or the storage holding it whole (llvm, the target's `union_store`; a constructor errors out with
    its errors); a unit element has none, its code `cv`'s."""
    return e.match_of(
        in_(e, "spool"),
        "__sp",
        None,
        p("none", e.rec(p("code", cve_code(e, cv)), p("leaves", e.list_new(cve_t(e))))),
        p("some", _stored(e, cv) if target == LLVM else _flat_split(e, cv)),
    )


def _flat_split(e, cv):
    return e.call(e.lower(e.fld(e.v("lib"), "flat_split")), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv)))


def _stored(e, cv):
    return e.mb.labeled(
        "__ss",
        e.seq(
            e.let(
                "__st",
                unwrap_cve_m(
                    e,
                    tagged.storage_store(
                        e, e.call_m(in_(e, "slots"), "get", e.int_of(0)), e.opt_some(cve_t(e), cv)
                    ),
                ),
            ),
            e.mb.return_to(
                "__ss",
                e.rec(
                    p("code", cve_code(e, e.v("__st"))),
                    p("leaves", e.list_new(cve_t(e), cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("__st"))))),
                ),
            ),
        ),
    )


def _pair_value(e, tag_cell, leaves, code):
    """Inside a constructor: statements ending its call with the option over the tuple of the tag (`tag_cell`, a
    staged expression) and the slot values `leaves` (code values, in slot order), after the code `code`."""
    return [
        e.let("cells", e.list_new(e.mb.types_expr(), tag_cell)),
        e.foreach(leaves, "pl", e.push(e.v("cells"), e.stage(graft(e, e.v("pl"))))),
        e.let(
            "tup",
            unwrap_cve_m(
                e,
                e.call(
                    e.eval_builtin("const_eval"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "staged",
                            e.call(e.eval_builtin("expr_tuple"), e.rec(p("loc", loc(e)), p("elements", e.v("cells")))),
                        ),
                    ),
                ),
            ),
        ),
        e.let("pv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "pt"), e.v("tup")))),
        view_result(e, cv_of(e, _codes(e, code, cve_code(e, e.v("pv"))), cve_value(e, e.v("pv"))), in_(e, "rt")),
    ]


def _tag_cell(e, n):
    return e.stage(e.mb.as_(e.n(n), e.lower(in_(e, "i32"))))


def _codes(e, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def _as_pair(e, cv):
    """The option value `cv` viewed as its tuple."""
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
        out.append(e.let(kind + "_t", e.lower(e.mb.as_(e.v(kind + "_i"), e.mb.eval_type()))))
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


def _tag_test(e, tag_cv, ot, index, ret_t):
    """The staged test of the tag code value `tag_cv` against the variant `index` (a host int: `some` is 0, `none`
    1): `some` holds when the tag is not zero."""

    def staged(expr):
        return unwrap_m(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), ret_t)

    zero = e.mb.as_(e.n(0), e.lower(acc(e, xx(e), ot, "ot_m", "i32")))
    return e.if_else(
        e.eq(index, e.int_of(SOME)),
        staged(e.not_(e.eq(graft(e, tag_cv), zero))),
        staged(e.eq(graft(e, tag_cv), zero)),
    )


def _field(e, read, field):
    """An option type's variant info as the union-shaped field `field` (`tagged.Shape`), over `read(name)`, its own
    fields: the variants `some` (the element, in every slot) and `none` (the unit, no storage)."""
    names = {
        "names": lambda: e.list_new(
            e.mb.types_constkey(),
            e.mb.as_(e.s("some"), e.mb.types_constkey()),
            e.mb.as_(e.s("none"), e.mb.types_constkey()),
        ),
        "pooled": lambda: e.list_new(_spool_t(e), read("spool"), e.opt_none(e.list_type(tm.int_t(e)))),
        "drops": lambda: e.list_new(bool_t(e), read("drops"), e.mb.as_(e.b(False), bool_t(e))),
        "elems": lambda: e.list_new(ty(e), read("elem"), read("unit")),
    }
    if field in names:
        return names[field]()
    return read(field)


def _shape(target):
    """An option's variants, for the bound-tagged-value machinery (tagged.py): the element is read from its slots
    (wasm) or from the storage (llvm)."""
    return tagged.Shape(
        "ot",
        lambda e, ot, field: _field(e, lambda f: acc(e, xx(e), ot, "ot_m", f), field),
        lambda e, ot, field: _field(
            e,
            lambda f: tm.im0(e, "ot_m", f, e.call(e.mb.must_reinterpret(), e.tup(ot, e.lower(t(e, "ot"))))),
            field,
        ),
        _tag_test,
        lambda e: in_(e, "pt"),
        tagged.storage_view if target == LLVM else tagged.flat_join,
    )


def _objs(e, x, target):
    sh = _shape(target)
    base_fields = [p(f, ty(e)) for f in BASE_TYPES] + [
        p("drops", bool_t(e)),
        p("floor", e.fld(e.v("destructor"), "floor_t")),
        p("slots", e.list_type(ty(e))),
        p("spool", _spool_t(e)),
    ]
    def_iface(e, x, "ot_m", *base_fields)
    def_obj(e, x, "ot", "option type", e.rec(*base_fields))
    tagged.bound(e, sh, x)
    no = no_cast_to(e)

    # ---- the constructors `some(v)`, `none(())`, `of((tag, v))`: constant callables that modules bind and export,
    # one object type each (`oc_some`, `oc_none`, `oc_of`) over the option's types and its result type `rt` ----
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
            lambda other: is_equal(e, xx(e), in_(e, "elem"), acc(e, xx(e), other, obj + "_m", "elem")),
            "oebinding",
            stmts,
        )

    # some(v): the tag 1 and the element's leaves
    ctor(
        "some",
        [
            e.let("c", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "elem"), a(e, "argument")))),
            e.let("spl", _split(e, e.v("c"), target)),
            *_pair_value(e, _tag_cell(e, 1), e.fld(e.v("spl"), "leaves"), e.fld(e.v("spl"), "code")),
        ],
    )
    # none(()): the tag 0 and every slot's zero
    ctor(
        "none",
        [
            e.let("zs", e.list_new(cve_t(e))),
            e.foreach(
                in_(e, "slots"),
                "zt",
                e.push(
                    e.v("zs"),
                    retag_values(
                        e,
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                e.lower(e.fld(e.v("values"), "zero_i")),
                                "zero",
                                e.fld(lookup(e, xx(e), e.v("zt"), e.lower(e.fld(e.v("values"), "zero_i"))), "value"),
                                e.rec(p("xx", xx(e)), p("loc", loc(e))),
                            ),
                        ),
                        e.v("zt"),
                    ),
                ),
            ),
            *_pair_value(e, _tag_cell(e, 0), e.v("zs"), cve_code(e, a(e, "argument"))),
        ],
    )
    # of((tag, v)): the tag as given (its code first) and the element's leaves
    ctor(
        "of",
        [
            *tuple_elements_any(e, "option.of: the argument must be a (tag, value) tuple", a(e, "argument"), "els"),
            count_let(e, "nels"),
            count_loop(e, "nels", e.v("els")),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("nels"), "v"), e.int_of(2))),
                ret_m(e, err_cve(e, loc(e), "option.of: the argument must be a (tag, value) tuple")),
            ),
            # the tag and the value cast: the errors of both together
            *deferred_m(
                e,
                cve_t(e),
                ("tag", cast_value(e, xx(e), loc(e), in_(e, "i32"), e.call_m(e.v("els"), "get", e.int_of(0)))),
                ("ov", cast_value(e, xx(e), loc(e), in_(e, "elem"), e.call_m(e.v("els"), "get", e.int_of(1)))),
            ),
            e.let("spl", _split(e, e.v("ov"), target)),
            *_pair_value(
                e,
                e.stage(graft(e, cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("tag"))))),
                e.fld(e.v("spl"), "leaves"),
                _codes(e, cve_code(e, e.v("tag")), e.fld(e.v("spl"), "code")),
            ),
        ],
    )

    # ---- the option type: the pair tuple's aspects, except that it has no components and matches as a union ----
    x.append(e.impl_interface(e.v("ot"), t(e, "ot_m"), *[p(f, in_(e, f)) for f in BASE]))
    levels_impl(e, x, "ot")
    x.append(e.impl_interface(e.v("ot"), e.fld(e.v("destructor"), "owner_m"), p("under", in_(e, "pt"))))
    tagged.bound_type(e, sh, x)
    tagged.elem_impl(e, sh, x)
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
                # an option whose element drops is an owner over its pair (lifetimes' `owner_m`): a borrow of it
                # reads as the pair, matched through this type's union aspect
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("destructor"), "owner_m_id"))),
                    e.if_else(
                        in_(e, "drops"), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
                # an option whose element drops drops, binds and takes parameters per variant (`tagged.py`)
                (
                    e.eq(a(e, "key"), drop_id(e)),
                    e.if_else(
                        in_(e, "drops"), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                (
                    e.eq(a(e, "key"), elem_id(e)),
                    e.if_else(
                        in_(e, "drops"), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                *[
                    (
                        e.eq(a(e, "key"), asp_id(e, k)),
                        e.if_else(
                            in_(e, "drops"),
                            e.opt_some(e.mb.types_aspect(), outer(e)),
                            type_aspect(e, xx(e), in_(e, "pt"), a(e, "key")),
                        ),
                    )
                    for k in ["bind", "initial_bind"]
                ],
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
                    e.let("ptag", tagged.component(e, _as_pair(e, a(e, "base")), e.int_of(0), cve_t(e))),
                    e.ret(e.eresult_ok(cve_t(e), _tag_test(e, e.v("ptag"), outer(e), a(e, "variant_index"), cve_t(e)))),
                ),
            ),
            # an option value (a temporary: a bound one whose element drops is matched through its binding's
            # reference) gives its payload up, rebuilt from its slots: the case takes it
            p(
                "extract",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            tagged.payload_of(e, sh, outer(e), e.v("pair"), a(e, "variant_index"), cve_t(e)),
                        )
                    ),
                ),
            ),
        )
    )


def _type_parts(e, fail, ret_inner, target):
    """Host statements over `elem` (a constant element type) binding the option's types and constructors: `rt`
    (`type`), `oown` (`own`), `view_t` (`raw`) and `<kind>_i`; `fail` (a `Fail`) leaves with the errors.
    """
    # the element type's drop and zero checks: the errors of both together
    each = fail_collect(e, "__tc", e.seq())
    return [
        refuse_borrow_part(e, "option.type", e.s("the element type"), e.v("elem"), fail),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), ret_inner)),
        # An element that drops makes the option drop (when some): the option's binding tracks it (`tagged.py`).
        e.let("drops", has_b(e, xx(e), e.v("elem"), drop_i(e))),
        gather_let(e, "__tc"),
        e.if_only(
            e.not_(has_b(e, xx(e), e.v("elem"), e.lower(e.fld(e.v("values"), "zero_i")))),
            each(
                e.cat(
                    e.s("option.type: element type "),
                    ty_desc(e, e.v("elem")),
                    e.s(" has no zero (values.zero_i)"),
                )
            ),
        ),
        fail_gathered(e, "__tc", fail),
        e.let("i32", e.lower(e.v("i32"))),
        e.let("unit", e.lower(e.v("unit"))),
        # The element's parts (a unit element has none): on wasm flattened to its leaves (the target's `flat_slots`),
        # slot k holding leaf k, each slot type with a zero (`none` fills them) and a plain value; on llvm the storage
        # holding it whole (the target's `union_storage`).
        e.let("slots", e.list_new(ty(e))),
        e.let(
            "spool",
            e.if_else(
                is_equal(e, xx(e), e.v("elem"), e.v("unit")),
                e.opt_none(e.list_type(tm.int_t(e))),
                _storage_spool(e) if target == LLVM else _flat_spool(e, fail),
            ),
        ),
        # The tuple type `(i32, s1, ..., sn)` the option is a view of.
        e.let("ptypes", e.list_new(e.mb.eval_type(), e.v("i32"))),
        e.foreach(e.v("slots"), "pst", e.push(e.v("ptypes"), e.v("pst"))),
        e.let("pt", e.call(e.lower(e.fld(e.v("lib"), "h_tuple")), e.v("ptypes"))),
        e.let("ot_i", mk(e, "ot", *[p(f, e.v(f)) for f in BASE])),
        e.let("view_t", e.mb.as_(e.v("ot_i"), e.mb.eval_type())),
        # The option is its own type: what it holds is owned through its binding (`tagged.py`).
        e.let(
            "oo",
            e.rec(
                p("type", e.v("view_t")),
                p("own", e.v("view_t")),
                *[
                    p(
                        kname,
                        e.call(
                            e.lower(e.fld(e.v("destructor"), kname)),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("view_t"))),
                        ),
                    )
                    for kname in ["ref", "mut"]
                ],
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


def _flat_spool(e, fail):
    """`option.type`'s slots of a non-unit element (wasm): its leaves, pushed on `slots`, each with a zero and a plain
    value; their part indices."""
    return e.mb.labeled(
        "__sl",
        e.seq(
            e.let("sidx", e.list_new(tm.int_t(e))),
            e.foreach(
                e.call(e.lower(e.fld(e.v("lib"), "flat_slots")), e.rec(p("xx", xx(e)), p("ty", e.v("elem")))),
                "fsl",
                e.seq(
                    e.if_only(
                        e.not_(has_b(e, xx(e), e.v("fsl"), e.lower(e.fld(e.v("values"), "zero_i")))),
                        fail(
                            e.cat(
                                e.s("option.type: element type "),
                                ty_desc(e, e.v("elem")),
                                e.s(" has a part of type "),
                                ty_desc(e, e.v("fsl")),
                                e.s(" with no zero (values.zero_i)"),
                            )
                        ),
                    ),
                    e.if_only(
                        has_b(e, xx(e), e.v("fsl"), drop_i(e)),
                        fail(
                            e.cat(
                                e.s("option.type: element type "),
                                ty_desc(e, e.v("elem")),
                                e.s(" has a part of type "),
                                ty_desc(e, e.v("fsl")),
                                e.s(" that drops and is no scalar of the target (put it behind a pointer)"),
                            )
                        ),
                    ),
                    e.push(e.v("sidx"), e.fld(e.v("slots"), "len")),
                    e.push(e.v("slots"), e.v("fsl")),
                ),
            ),
            e.mb.return_to("__sl", e.opt_some(e.list_type(tm.int_t(e)), e.v("sidx"))),
        ),
    )


def _storage_spool(e):
    """`option.type`'s slots of a non-unit element (llvm): the storage holding it whole, pushed on `slots`; its part
    index."""
    return e.mb.labeled(
        "__sl",
        e.seq(
            e.push(e.v("slots"), tagged.storage_type(e, e.list_new(ty(e), e.v("elem")))),
            e.mb.return_to("__sl", e.opt_some(e.list_type(tm.int_t(e)), e.list_new(tm.int_t(e), e.int_of(0)))),
        ),
    )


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
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    # The borrow machinery (lifetimes.atz) under the names the shared builders use (borrows.py): a bound union whose
    # payloads drop is a root in its tracker and borrows as a borrow type over its tuple (tagged.py).
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    bind_exports(e, x, e.v("lifetimes"))
    for n in ["ref", "mut"]:
        x.append(e.let("c_" + n, e.fld(e.v("lifetimes"), n)))
    x.append(e.let("oref_m", e.rec(p("type", e.fld(e.v("destructor"), "oref_m")))))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("unit", e.fld(e.v("lib"), "unit")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    _objs(e, x, kind)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "option.type: argument has no value")),
        ),
        *const_type_arg(e, "option.type", e.v("argv"), "elem"),
        *_type_parts(e, fail_ret(e), cve_t(e), kind),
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
    fn_fails(e, "c_types")
    fn_impl(
        e,
        x,
        "c_types",
        body(
            e,
            e.let("elem", a(e, "elem")),
            *_type_parts(e, Fail(lambda msg: fail_err(e, loc(e), msg), lambda errs: fail_errs(e, errs), True), None, kind),
            e.ret(
                e.rec(
                    p("type", e.v("rt")),
                    p("own", e.v("oown")),
                    p("ref", e.v("oref")),
                    p("mut", e.v("omut")),
                    p("raw", e.v("view_t")),
                    *[p(kind + "_t", e.mb.as_(e.v(kind + "_i"), e.mb.eval_type())) for kind in KINDS],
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
