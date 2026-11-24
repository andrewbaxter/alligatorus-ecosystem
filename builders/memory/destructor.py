"""destructor.atz: owned values whose destroy function runs when the binding holding them is dropped. The borrow
checking of references to them is lifetimes.atz's (its borrow types `lifetimes.ref(T)`/`lifetimes.mut(T)`, its
tracker and hooks); an owned binding is a root there, and its reference (`oref`) hands what is reached through it
to lifetimes' hooks with the root's provenance.

`destructor.type({under, destroy})` yields `{type, own, ref, mut}` for a runtime type `under` of any target: `type` is
the owned type over it and `destroy` the function to call with the `under` value: a function value (a function, an
import, an extern) or a function dependency (its callable type), kept as the function value either way. Taking
ownership is explicit and named: `v as own` converts an `under` value into an owned value (`own` is the adopting type;
the cast's result is the owned type), and nothing else coerces into the owned type, so a raw value never becomes owned
by passing where an owned value is expected. Binding an owned value tracks a moved flag on the binding: loading the
binding yields a reference that acts as `under` everywhere. Moving is the default: where the owned value itself is
taken (binding the reference, an owned parameter, a return, a store into an owned place) the reference converts to
the owned value and marks the binding moved, as `.move()` does explicitly; a use after that is a compile error.
The sys surface's `forget` field (destructor-sys.atz's `forget_key`, a unique the sys layers alone name: a plain
`.forget()` call is refused, public-test-err-forget) yields the plain `under` value and marks the binding moved
(ownership leaves the tracked bindings, as for a value parked in a global). Assigning an owned value to a binding
destroys the previous one first. When the binding is dropped unmoved, `destroy(value)` is emitted. A binding moved in some branches but not
others is a compile error.

Through lifetimes.atz, an owned binding is a root: loading it yields a reference (`oref`) whose fields, element
accessors, methods and `match` carry the root (lifetimes' `h_wrap`), that casts to the borrow types over the under
(`ref`/`mut`, the ones `destructor.type` returns beside the owned type) but not to the under itself (a plain value
could outlive the binding; a host import's argument gets it through values.atz's `plain_i`, and the sys surface's
`raw` field does (destructor-sys.atz's `raw_key`: a plain `.raw()` call is refused, public-test-err-raw), for a
field, capture or global typed as the raw pointer whose holder keeps the binding alive),
and that moves when bound. Dropping, moving or reassigning the binding while a
borrow of it is live is a compile error. Assigning through a mutable borrow of an owned place replaces the value
there: the old value is destroyed first. A plain assignment to a raw place of the owned type (a pointer's element, a
field of one) is refused: values.atz's `elem_take`/`elem_put` are the operations there. The owned type is an owner
type (lifetimes' `owner_m`: its `under`).
An owned binding given a lifetime level (its reference converted to a level reference `L<i>`, lifetimes.atz; a
leveled type's binding has its declared level from its bind) keeps that level until it is dropped, moved or
reassigned, where it releases it: refused while a value of a higher level is alive (a reference to the owner
outliving it). A level taken through a reference is also a shared borrow of the binding in the tracker for as long
as it is held, so no mutable borrow of the binding (an assignment through one destroys the referenced value) exists
meanwhile.

An owned value can hold loans (lifetimes' `loans_m`): a `lifetimes.call_of` result of an owned type holds one on each
argument it borrowed, at the parameter's kind, each registered at the call as a borrow of the argument's binding
(refused while a conflicting borrow is live; the loan holds its id and the root as lifetimes' `rref_t`: the binding's
tracker id and the handle leading to it, through which the loan's end reaches the binding's own tracker state). The
value keeps them wherever it goes (bound,
moved to another binding, carried out of a block) and they end where it does: dropped (bound or not), forgotten, or
replaced by an assignment; so the arguments cannot be dropped, moved, reassigned or borrowed against a loan's kind
while the value lives, including at the end of a block it is carried out of. A
value holding loans converts only to a type holding them all: it cannot be passed, stored, returned, adopted or
leveled as a type that does not, which would let it outlive the arguments it borrows. A binding holding different
loans in some branches than in others is refused at the join.

`destructor.local(T)` (public; `destructor.type` and the rest of the constructors are sys-only) is `{type, own, ref,
mut}` for a plain type `T` that does not drop, with a destroy that does nothing: the owned local. Borrows come only
from owned values (a plain value never converts to a borrow type, lifetimes.atz), so a plain value that is lent by
reference is made owned first (`let x = 5 as l.own`, `l = destructor.local(i32)`) and gets an owned binding's
tracking: its borrows are checked against each other, and it cannot drop, move or be reassigned while one is live. A
`T` that drops is refused (its own owned type owns it).

`destructor.adopt(T)` is `T`'s adopting type `own` again, for a container that stores elements as `under` and hands
ownership back (`v as own`); `owned_m` is the owned types' interface (`under`, `destroy`), for finding the under type
of one.
"""

from .. import target_mb as tm
from ..core import elem_view, values
from ..eco_mb import p
from ..target_mb import (
    asp,
    bind_value_aspects,
    drop_i,
    drop_id,
    elem_id,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    bind_empty,
    body,
    bool_t,
    cast_from_panic,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_seq,
    code_t,
    const_eval_in,
    const_fn,
    const_type_arg,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_empty_binding,
    def_iface,
    def_obj,
    err_cve,
    fn_def,
    fn_impl,
    fn_fails,
    fresh_unique,
    graft,
    has,
    has_b,
    hf_rec,
    in_,
    int_t,
    is_const,
    is_equal,
    loc,
    lookup,
    lower_wrap,
    lt,
    lv,
    mk,
    no_cast_from,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    src_type,
    ret_m,
    self_type,
    staged_in,
    t,
    fail_err,
    to_str,
    as_er,
    ty,
    ty_desc,
    type_aspect,
    type_can_cast_from,
    type_can_convert,
    unwrap_cve_m,
    unwrap_m,
    voc_t,
    xx,
)
from . import lifetimes
from .borrows import (
    bind_exports,
    bind_wrapping,
    binding_t,
    binding_use,
    bk,
    branch_check,
    cast_held,
    cat_m,
    consume_through_cell,
    consumed,
    delegate_field,
    dispatch,
    drop_value,
    empty_path,
    escape_refused,
    fail_result,
    field_stmts,
    inner_merge,
    inners_let,
    is_lb_over,
    is_owner_over,
    is_raw_key,
    kind_eq,
    lb,
    lb_acc,
    level_view,
    loan_t,
    loans_add,
    loans_release,
    lunion_dispatch,
    rref,
    rstate_t,
    state_copy,
    states_merge,
    must,
    no_origin,
    origin_of,
    raw_method,
    rec_xl,
    ref_make_er,
    ref_make_m,
    retag,
    retag_m,
    retag_use,
    root_drop_er,
    root_drop_m,
    same_set,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_t,
    slot_retagged,
    tr,
    use_m,
    wrap_m,
)

FILE = "destructor.atz"
# The implementation, whose record adds the sys-only surface (`SYS_EXPORTS`) to the public one: imported only by the
# sys layers (registry.py `SYS_IMPORTERS`).
FILE_SYS = "destructor-sys.atz"
# The sys-only surface: making owned types over a raw under (`type`, `owning`, their host forms, `owned_of`,
# `owning_of`, each with the adopting type `own`), adopting (`adopt`), an owned type's adopting and under types
# (`owner_parts`: what a library's owned type keeps to itself, for the sys layer holding its values), and the keys of a
# reference's `raw` and `forget` fields (`raw_key`, `forget_key`: `r.[raw_key]()`, `b.[forget_key]()`, target_mb
# `sys_raw`/`sys_forget`).
PUBLIC_EXPORTS = [
    "local",
    "ref",
    "mut",
    "owned_m",
    "owner_m",
    "owner_m_id",
    "oref_m",
    "leveled",
    "lb_m",
    "lat_m",
    "levels_m",
    "levels_m_id",
    "floor_t",
    "floor_rec_t",
    "floor_join",
]
SYS_EXPORTS = [
    "type",
    "type_thread",
    "h_type_thread",
    "h_type_elems",
    "h_owning_elems",
    "adopt",
    "owned_of",
    "h_type",
    "h_owning",
    "owning_of",
    "owning",
    "owner_parts",
    "raw_key",
    "forget_key",
]

TARGET = "destructor"


def _host_fns(e, x):
    """`h_destroy({xx, loc, owned, cv})`: the code destroying the value `cv` of the owned type `owned`: its destroy
    function called with the under value, the call's result dropped."""
    fn_def(
        e,
        x,
        TARGET,
        "h_destroy",
        e.rec(
            p("xx", e.types_expr_context()),
            p("loc", e.types_loc()),
            p("owned", ty(e)),
            p("cv", cve_t(e)),
        ),
        code_t(e),
    )
    fn_fails(e, "h_destroy")
    fn_impl(
        e,
        x,
        "h_destroy",
        body(
            e,
            e.let("under", _under_of(e, a(e, "owned"))),
            e.let("dbody", acc(e, xx(e), a(e, "owned"), "owned_m", "destroy")),
            e.let("v", retag(e, a(e, "cv"), e.v("under"))),
            e.let("ub", lookup(e, xx(e), e.v("under"), e.mb.eval_aspect_bind())),
            e.if_only(
                e.not_(e.fld(e.v("ub"), "is_some")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("destructor: the under type cannot be bound: "),
                        ty_desc(e, e.v("under")),
                    ),
                ),
            ),
            e.let(
                "br",
                must(
                    e,
                    bim(
                        e,
                        e.mb.eval_aspect_bind(),
                        "bind",
                        e.fld(e.v("ub"), "value"),
                        rec_xl(e, p("cv", e.v("v"))),
                    ),
                ),
            ),
            e.let("entries", e.map_new(e.mb.types_constkey(), binding_t(e))),
            e.call_m(
                e.v("entries"),
                "put",
                e.tup(
                    e.mb.as_(e.s("self"), e.mb.types_constkey()),
                    e.fld(e.v("br"), "binding"),
                ),
            ),
            e.let(
                "sc",
                e.call(
                    # the destroy body runs where the value drops: in that function's body
                    e.eval_builtin("scope_nested"),
                    e.rec(p("xx", xx(e)), p("entries", e.v("entries"))),
                ),
            ),
            e.let(
                "ctx",
                e.call(
                    e.eval_builtin("expr_context"),
                    e.rec(
                        p("scope", e.v("sc")),
                        p("target", e.fld(xx(e), "target")),
                        p("vx", e.fld(xx(e), "vx")),
                        p("exception_type", e.mb.opt_none_type()),
                    ),
                ),
            ),
            e.let("r", must(e, const_eval_in(e, e.v("ctx"), loc(e), e.v("dbody")))),
            e.let(
                "c1",
                hf_rec(
                    e,
                    "h_cat",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("first", e.fld(e.v("br"), "code")),
                    p("second", cve_code(e, e.v("r"))),
                ),
            ),
            e.let(
                "c2",
                e.if_else(
                    cve_has(e, e.v("r")),
                    hf_rec(
                        e,
                        "h_cat",
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("first", e.v("c1")),
                        p("second", must(e, drop_value(e, e.v("r")))),
                    ),
                    e.v("c1"),
                ),
            ),
            # `self` is dropped as the body left it in the scope (a part the body moved out is dropped as moved),
            # not as it was bound
            e.ret(
                hf_rec(
                    e,
                    "h_cat",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("first", e.v("c2")),
                    p(
                        "second",
                        must(
                            e,
                            e.call(
                                e.eval_builtin("drop_scope"),
                                e.rec(p("xx", e.v("ctx")), p("loc", loc(e)), p("fork", e.b(False))),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _floor_of(e, typ, ret):
    """Expression: the level floor of the type `typ` (`floor_t`): a leveled type's or a level reference's set and
    level, an aggregate's own floor (`levels_m`), an owned type's under's, a target composite's parts' joined
    (values.atz's `parts_i`), else none: a pointer or function type holds no level value (what a pointer's pointee
    holds is its owner's), a borrow type none of its own (its referent has it)."""
    return e.mb.labeled(
        "__fo",
        e.seq(
            e.if_only(
                has(e, xx(e), typ, "leveled_m"),
                e.mb.return_to(
                    "__fo",
                    e.opt_some(
                        lv(e, "floor_rec_t"),
                        e.rec(
                            p("set", acc(e, xx(e), typ, "leveled_m", "set")),
                            p("level", acc(e, xx(e), typ, "leveled_m", "level")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), typ, "lat_m"),
                e.mb.return_to(
                    "__fo",
                    e.opt_some(
                        lv(e, "floor_rec_t"),
                        e.rec(
                            p("set", acc(e, xx(e), typ, "lat_m", "set")),
                            p("level", acc(e, xx(e), typ, "lat_m", "level")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), typ, "levels_m"),
                e.mb.return_to("__fo", acc(e, xx(e), typ, "levels_m", "floor")),
            ),
            e.if_only(
                has(e, xx(e), typ, "owned_m"),
                e.mb.return_to(
                    "__fo",
                    unwrap_m(
                        e,
                        hf_rec(
                            e,
                            "c_floor_join",
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            p("acc", e.opt_none(lv(e, "floor_rec_t"))),
                            p("type", _under_of(e, typ)),
                        ),
                        ret,
                    ),
                ),
            ),
            e.if_only(
                has_b(e, xx(e), typ, _parts_i(e)),
                e.seq(
                    e.let("__pf", e.rec(p("v", e.opt_none(lv(e, "floor_rec_t"))))),
                    e.foreach(
                        _part_types(e, typ),
                        "__pe",
                        e.mb.set(
                            e.fld(e.v("__pf"), "v"),
                            unwrap_m(
                                e,
                                hf_rec(
                                    e,
                                    "c_floor_join",
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("acc", e.fld(e.v("__pf"), "v")),
                                    p("type", e.fld(e.v("__pe"), "value")),
                                ),
                                ret,
                            ),
                        ),
                    ),
                    e.mb.return_to("__fo", e.fld(e.v("__pf"), "v")),
                ),
            ),
            e.mb.return_to("__fo", e.opt_none(lv(e, "floor_rec_t"))),
        ),
    )


def _parts_i(e):
    """values.atz's `parts_i` (the module binds `values`), lowered into host code."""
    return e.lower(e.fld(e.v("values"), "parts_i"))


def _part_types(e, typ):
    """The part types by key of the composite type `typ` (one answering `parts_i`)."""
    return bim0(e, _parts_i(e), "part_types", e.fld(lookup(e, xx(e), typ, _parts_i(e)), "value"))


def _floor_join_fn(e, x):
    """`destructor.floor_join({xx, loc, acc, type})`: the floor `acc` (an aggregate's so far) joined with the floor of
    the part type `type`: the higher level, in one set (parts of different sets in one aggregate are an error);
    an aggregate folds its field or element types through it for its `levels_m`."""
    fn_def(
        e,
        x,
        TARGET,
        "c_floor_join",
        e.rec(
            p("xx", e.types_expr_context()),
            p("loc", e.types_loc()),
            p("acc", e.v("floor_t")),
            p("type", ty(e)),
        ),
        e.call(e.mb.types_eresult(), e.v("floor_t")),
    )
    ft = lv(e, "floor_t")
    fn_impl(
        e,
        x,
        "c_floor_join",
        body(
            e,
            e.let("own", _floor_of(e, a(e, "type"), ft)),
            e.if_only(
                e.not_(e.fld(e.v("own"), "is_some")),
                ret_m(e, e.eresult_ok(ft, a(e, "acc"))),
            ),
            e.if_only(
                e.not_(e.fld(a(e, "acc"), "is_some")),
                ret_m(e, e.eresult_ok(ft, e.v("own"))),
            ),
            e.if_only(
                e.not_(
                    same_set(
                        e,
                        e.fld(e.fld(a(e, "acc"), "value"), "set"),
                        e.fld(e.fld(e.v("own"), "value"), "set"),
                    )
                ),
                ret_m(
                    e,
                    e.eresult_err(
                        ft,
                        loc(e),
                        e.cat(
                            e.s("lifetime: references of the sets "),
                            e.call_m(
                                e.fld(e.fld(a(e, "acc"), "value"), "set"),
                                "name",
                                e.tup(),
                            ),
                            e.s(" and "),
                            e.call_m(
                                e.fld(e.fld(e.v("own"), "value"), "set"),
                                "name",
                                e.tup(),
                            ),
                            e.s(" in one aggregate"),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.eresult_ok(
                    ft,
                    e.if_else(
                        e.mb.operator_gt(
                            e.fld(e.fld(e.v("own"), "value"), "level"),
                            e.fld(e.fld(a(e, "acc"), "value"), "level"),
                        ),
                        e.v("own"),
                        a(e, "acc"),
                    ),
                )
            ),
        ),
    )


def _destroy_er(e, owned, cv):
    """The code destroying `cv`, a value of the owned type `owned`, as an eresult."""
    return as_er(
        e,
        hf_rec(
            e,
            "h_destroy",
            p("xx", xx(e)),
            p("loc", loc(e)),
            p("owned", owned),
            p("cv", cv),
        ),
        code_t(e),
    )


def _destroy_m(e, owned, cv, ret_inner):
    return unwrap_m(e, _destroy_er(e, owned, cv), ret_inner)


def _assign_checks(e, owned, under):
    """Statements beginning an assignment of an owned value (`value`) to a place of the owned type `owned` over
    `under`: the value present and of that type, the under storable and assignable; bind `tmp` (the new under value,
    bound and consumed) and `br` (its binding result, whose code runs first)."""
    # the value's checks and the under's bind and set are independent: the errors of all of them are the
    # assignment's
    check_fail = tm.fail_collect(e, "__aec", e.seq())

    def value_stmts(fail):
        return [
            e.if_only(e.not_(cve_has(e, a(e, "value"))), fail("assigned expression has no value")),
            e.let("vt", cve_type(e, a(e, "value"))),
            # an owned local (`destructor.local`) also takes a plain value of (or converting to) its under: a copy,
            # nothing owned
            e.if_only(
                e.not_(
                    or_b(
                        e,
                        is_equal(e, xx(e), owned, e.v("vt")),
                        and_b(
                            e,
                            is_local(e, owned),
                            or_b(
                                e,
                                is_equal(e, xx(e), under, e.v("vt")),
                                type_can_convert(e, xx(e), loc(e), e.v("vt"), under),
                            ),
                        ),
                    )
                ),
                fail(
                    e.cat(
                        e.s("only an "),
                        ty_desc(e, owned),
                        e.s(" value can be assigned here"),
                    )
                ),
            ),
            e.let(
                "nv",
                tm.unwrap_or(
                    e,
                    e.if_else(
                        is_equal(e, xx(e), owned, e.v("vt")),
                        as_er(e, retag(e, a(e, "value"), under), cve_t(e)),
                        cast_value(e, xx(e), loc(e), under, a(e, "value")),
                    ),
                    fail,
                ),
            ),
        ]

    return [
        e.let("ub", lookup(e, xx(e), under, e.mb.eval_aspect_bind())),
        e.let("us", lookup(e, xx(e), under, e.mb.eval_aspect_set())),
        tm.gather_let(e, "__aec"),
        tm.part_opt(e, "__aec", "nv", cve_t(e), value_stmts),
        e.if_only(e.not_(e.fld(e.v("ub"), "is_some")), check_fail("owned value cannot be stored")),
        e.if_only(e.not_(e.fld(e.v("us"), "is_some")), check_fail("owned value is not assignable")),
        tm.fail_gathered(e, "__aec", tm.fail_ret(e)),
        tm.part_value(e, "nv"),
        e.let(
            "br",
            unwrap_m(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_bind(),
                    "bind",
                    e.fld(e.v("ub"), "value"),
                    rec_xl(e, p("cv", e.v("nv"))),
                ),
                cve_t(e),
            ),
        ),
        e.let(
            "tmp",
            unwrap_cve_m(e, binding_use(e, e.fld(e.v("br"), "binding"), consumed(e), code_none(e, loc(e)))),
        ),
    ]


def _assign_store(e, under, target):
    """The statement storing `tmp` (the new under value) into the place `target` (a code value) through values'
    `elem_put_fn` (the caller destroyed the old value there: the place holds no value, and storage holding no value
    is filled by put, never by an assignment, which would drop what it holds), binding `r` (the store's code
    value)."""
    return e.let(
        "r",
        unwrap_cve_m(
            e,
            e.call(
                e.lower(e.fld(e.v("values"), "elem_put_fn")),
                rec_xl(
                    e,
                    p("place", retag_m(e, target, under, cve_t(e))),
                    p("cv", e.v("tmp")),
                ),
            ),
        ),
    )


def _under_of(e, owned):
    return acc(e, xx(e), owned, "owned_m", "under")


def _ref_under(e):
    return _under_of(e, in_(e, "owned"))


def _lat_dest(e, dest):
    """Whether `dest` is a level type (lifetimes' `L<i>(T)`) over this reference's under or a type it converts to."""
    return and_b(
        e,
        has(e, xx(e), dest, "lat_m"),
        or_b(
            e,
            is_equal(e, xx(e), _ref_under(e), acc(e, xx(e), dest, "lat_m", "under")),
            type_can_convert(e, xx(e), loc(e), _ref_under(e), acc(e, xx(e), dest, "lat_m", "under")),
        ),
    )


def _view_under(e):
    """Statements in an `oref` method binding `vw` to the reference's value as a plain value of its under type: the
    under's view (values.atz's `view_i`: a composite's owned parts read as owner-typed values, nothing moved) when it
    has one, the retagged value otherwise."""
    vi = e.lower(e.fld(e.v("values"), "view_i"))
    return [
        e.let("vu", retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e))),
        e.let("vwi", lookup(e, xx(e), _ref_under(e), vi)),
        e.let(
            "vw",
            e.if_else(
                e.fld(e.v("vwi"), "is_some"),
                unwrap_cve_m(
                    e,
                    bim(
                        e,
                        vi,
                        "view",
                        e.fld(e.v("vwi"), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("vu"))),
                    ),
                ),
                e.v("vu"),
            ),
        ),
    ]


def is_local(e, owned):
    """Whether the owned type `owned` (an `owned_m`) is an owned local (`destructor.local`): its under does not drop
    and its destroy does nothing, so a reference to it reads as a copy of the value."""
    return acc(e, xx(e), owned, "owned_m", "local")


def _copy_dest(e, dest):
    """Whether this reference's owned type is an owned local and `dest` its under or a type the under converts to
    (not a borrow or level type: those borrow the binding)."""
    return and_b(
        e,
        is_local(e, in_(e, "owned")),
        and_b(
            e,
            e.not_(or_b(e, _borrow_dest(e, dest), _lat_dest(e, dest))),
            or_b(
                e,
                is_equal(e, xx(e), _ref_under(e), dest),
                type_can_convert(e, xx(e), loc(e), _ref_under(e), dest),
            ),
        ),
    )


def _borrow_dest(e, dest):
    """Whether `dest` is a borrow type over this reference's under or over a type it converts to (an upcast)."""
    return is_lb_over(e, _ref_under(e), dest)


def _obinding(e, inner, owned, moved, st, id_, lvl):
    return mk(
        e,
        "obinding",
        p("inner", inner),
        p("owned", owned),
        p("moved", moved),
        p("st", st),
        p("id", id_),
        p("lvl", lvl),
    )


def _obinding_new(e, inner, owned, ret_inner):
    """A fresh owned binding: a root in the tracker (a state of its own, a fresh id), at its type's level when it has
    one (`ret_inner`: the enclosing method's result type, left on an error). Its value's loans, registered where the
    value was made, are its own from now on: they end where the binding does."""
    return _obinding(
        e,
        inner,
        owned,
        e.b(False),
        e.call_m(tr(e), "state_new", e.tup()),
        e.call_m(tr(e), "next_id", e.tup()),
        _level_new(e, owned, ret_inner),
    )


def _loans_of(e, typ):
    """Expression: the loans the type `typ` holds (lifetimes' `loans_m`: an owned type's), none for a type that holds
    none."""
    return e.if_else(
        has(e, xx(e), typ, "loans_m"),
        acc(e, xx(e), typ, "loans_m", "loans"),
        e.list_new(lv(e, "loan_t")),
    )


def _loans_release(e, owned):
    """Statement: the loans a value of the owned type `owned` holds end (each its stake on its root: registered where
    the value was made): the value is dropped, forgotten or replaced."""
    return loans_release(e, _loans_of(e, owned))


def _loans_eq(e, l1, l2):
    """Expression: whether the loan lists `l1` and `l2` are the same loans, in order (destructor's `c_loans_eq`)."""
    return hf_rec(e, "c_loans_eq", p("a", l1), p("b", l2))


def _loans_cover(e, held, by):
    """Expression: whether every loan in `held` is in `by` (destructor's `c_loans_cover`): a value holding `held`
    may convert to a type holding `by` (a value never sheds a loan)."""
    return hf_rec(e, "c_loans_cover", p("held", held), p("by", by))


def _loans_fns(e, x):
    """The loan comparisons (their borrow ids aside): `c_loans_eq({a, b})`, the same loans in order (root by its id,
    path and kind), and `c_loans_cover({held, by})`, every loan of `held` in `by`."""
    loans_t = e.list_type(e.v("loan_t"))
    yes = e.mb.as_(e.b(True), bool_t(e))
    no = e.mb.as_(e.b(False), bool_t(e))

    def same(l1, l2):
        """Statements: `__same.v` is whether the loans `l1` and `l2` are the same loan."""
        return [
            e.mb.set(
                e.fld(e.v("__same"), "v"),
                and_b(
                    e,
                    e.eq(e.fld(l1, "root", "id"), e.fld(l2, "root", "id")),
                    and_b(
                        e,
                        kind_eq(e, e.fld(l1, "kind"), e.fld(l2, "kind")),
                        e.eq(e.fld(e.fld(l1, "path"), "len"), e.fld(e.fld(l2, "path"), "len")),
                    ),
                ),
            ),
            e.let("__pi", e.rec(p("v", e.int_of(0)))),
            e.if_only(
                e.fld(e.v("__same"), "v"),
                e.foreach(
                    e.fld(l1, "path"),
                    "__pk",
                    e.seq(
                        e.if_only(
                            e.not_(e.eq(e.v("__pk"), e.call_m(e.fld(l2, "path"), "get", e.fld(e.v("__pi"), "v")))),
                            e.mb.set(e.fld(e.v("__same"), "v"), no),
                        ),
                        e.incr(e.fld(e.v("__pi"), "v")),
                    ),
                ),
            ),
        ]

    fn_def(e, x, TARGET, "c_loans_eq", e.rec(p("a", loans_t), p("b", loans_t)), bool_t(e))
    fn_impl(
        e,
        x,
        "c_loans_eq",
        body(
            e,
            e.if_only(e.not_(e.eq(e.fld(a(e, "a"), "len"), e.fld(a(e, "b"), "len"))), ret_m(e, no)),
            e.let("__same", e.rec(p("v", yes))),
            e.let("__i", e.rec(p("v", e.int_of(0)))),
            e.foreach(
                a(e, "a"),
                "__la",
                e.seq(
                    *same(e.v("__la"), e.call_m(a(e, "b"), "get", e.fld(e.v("__i"), "v"))),
                    e.if_only(e.not_(e.fld(e.v("__same"), "v")), ret_m(e, no)),
                    e.incr(e.fld(e.v("__i"), "v")),
                ),
            ),
            e.ret(yes),
        ),
    )
    fn_def(e, x, TARGET, "c_loans_cover", e.rec(p("held", loans_t), p("by", loans_t)), bool_t(e))
    fn_impl(
        e,
        x,
        "c_loans_cover",
        body(
            e,
            e.let("__same", e.rec(p("v", yes))),
            e.foreach(
                a(e, "held"),
                "__lh",
                e.seq(
                    e.let("__found", e.rec(p("v", no))),
                    e.foreach(
                        a(e, "by"),
                        "__lg",
                        e.seq(
                            *same(e.v("__lh"), e.v("__lg")),
                            e.if_only(e.fld(e.v("__same"), "v"), e.mb.set(e.fld(e.v("__found"), "v"), yes)),
                        ),
                    ),
                    e.if_only(e.not_(e.fld(e.v("__found"), "v")), ret_m(e, no)),
                ),
            ),
            e.ret(yes),
        ),
    )


def _loans_err(e, dest):
    """The error of a value holding loans converted to `dest`, a type not holding them."""
    return err_cve(
        e,
        loc(e),
        e.cat(
            e.s("a value holding loans (the result of a call borrowing its arguments while it lives) cannot become "),
            ty_desc(e, dest),
            e.s(": bind it where it is made, and drop it before the arguments it borrows"),
        ),
    )


def _lvl_rec(e, set_, level, held):
    """One level of a binding: its set, its level and `held`, the shared borrows of the binding in the tracker that
    levels taken through a reference hold (one per branch that took it; none for a declared level)."""
    return e.rec(p("set", set_), p("level", level), p("held", held))


def _lvl_one(e, set_, level):
    """A binding's levels: one, in `set_`, its type's declared level."""
    return e.list_new(lv(e, "lvl_rec_t"), _lvl_rec(e, set_, level, e.list_new(int_t(e))))


def _lvl_none(e):
    """A binding's levels: none (a binding has a level in each set it was given one in)."""
    return e.list_new(lv(e, "lvl_rec_t"))


def _level_new(e, owned, ret_inner):
    """The level of a fresh binding of the owned type `owned`: for a leveled type (`leveled_m`), its declared level
    in its set (held while the binding lives: `holder_m`); else none. A plain type whose under holds level
    references (a floor) is refused: its binding could outlive what they point at."""
    return e.mb.labeled(
        "__lv",
        e.seq(
            e.if_only(
                e.not_(has(e, xx(e), owned, "leveled_m")),
                e.seq(
                    e.let(
                        "__fl",
                        unwrap_m(
                            e,
                            hf_rec(
                                e,
                                "c_floor_join",
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("acc", e.opt_none(lv(e, "floor_rec_t"))),
                                p("type", _under_of(e, owned)),
                            ),
                            ret_inner,
                        ),
                    ),
                    e.if_only(
                        e.fld(e.v("__fl"), "is_some"),
                        ret_m(
                            e,
                            e.eresult_err(
                                ret_inner,
                                loc(e),
                                e.cat(
                                    e.s("destructor: "),
                                    ty_desc(e, owned),
                                    e.s(" holds a level "),
                                    to_str(e, e.fld(e.fld(e.v("__fl"), "value"), "level")),
                                    e.s(" reference: bind it as a leveled type above that level (destructor.leveled)"),
                                ),
                            ),
                        ),
                    ),
                    e.mb.return_to("__lv", _lvl_none(e)),
                ),
            ),
            e.mb.return_to(
                "__lv",
                _lvl_one(e, acc(e, xx(e), owned, "leveled_m", "set"), acc(e, xx(e), owned, "leveled_m", "level")),
            ),
        ),
    )


def _lvl_release(e, lvl, st, fail):
    """Statement: the binding (its tracker state `st`: its own, its handle no longer leads to it while it ends) leaves
    each of its levels: the borrows of itself a level holds end, and in each set, nothing live in the scope may hold a
    higher level (else its errors leave by `fail`). Before the tracker's own drop check: the borrows are the
    binding's."""
    return e.foreach(
        lvl,
        "__lr",
        e.seq(
            e.foreach(
                e.fld(e.v("__lr"), "held"),
                "__lh",
                e.seq(
                    e.let("__lu", e.call_m(tr(e), "unstake", e.rec(p("state", st), p("id", e.v("__lh"))))),
                ),
            ),
            e.let(
                "__ln",
                tm.unwrap_or(
                    e,
                    e.call_m(
                        e.fld(e.v("__lr"), "set"),
                        "release",
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("level", e.fld(e.v("__lr"), "level"))),
                    ),
                    fail,
                ),
            ),
        ),
    )


def _lvl_find(e, lvl, set_, bind):
    """Statements binding `bind.r` to the record (an option) of `lvl` in exactly `set_`."""
    return tm.find_in(
        e, lvl, lambda: lv(e, "lvl_rec_t"), bind, bind + "_e", lambda r: same_set(e, e.fld(r, "set"), set_)
    )


def _lvl_merge(e, lvl, others, fail):
    """Statements binding `mlvl`, the levels of a merged binding. A level must be there on every branch, the same
    level. The merged level holds the union of the branches' held borrows (a level taken through a reference in
    several branches holds one borrow of the binding per branch; every one ends at the release). A disagreement
    leaves by `fail`."""
    others_lvl = e.call_m(reinterpret(e, e.v("o2"), "obinding"), "lvl", e.tup())
    return [
        # every set any branch has a level in, once
        e.let("__mall", _lvl_none(e)),
        e.foreach(lvl, "__mr", e.push(e.v("__mall"), e.v("__mr"))),
        e.foreach(
            others,
            "o2",
            e.foreach(
                others_lvl,
                "__mo",
                e.seq(
                    *_lvl_find(e, e.v("__mall"), e.fld(e.v("__mo"), "set"), "__mf"),
                    e.if_only(e.not_(e.fld(e.v("__mf"), "r", "is_some")), e.push(e.v("__mall"), e.v("__mo"))),
                ),
            ),
        ),
        e.let("mlvl", _lvl_none(e)),
        e.foreach(
            e.v("__mall"),
            "__ma",
            e.seq(
                e.let("__mheld", e.list_new(int_t(e))),
                e.let("__mset", e.fld(e.v("__ma"), "set")),
                e.let("__mmiss", e.rec(p("n", e.int_of(0)))),
                *_lvl_find(e, lvl, e.v("__mset"), "__ms"),
                *_lvl_merge_cand(e, "__ms", fail),
                e.foreach(
                    others,
                    "o2",
                    e.seq(*_lvl_find(e, others_lvl, e.v("__mset"), "__mt"), *_lvl_merge_cand(e, "__mt", fail)),
                ),
                e.if_only(
                    e.mb.operator_gt(e.fld(e.v("__mmiss"), "n"), e.int_of(0)),
                    fail("lifetime level assigned in some branches but not others"),
                ),
                e.push(e.v("mlvl"), _lvl_rec(e, e.v("__mset"), e.fld(e.v("__ma"), "level"), e.v("__mheld"))),
            ),
        ),
    ]


def _lvl_merge_cand(e, tag, fail):
    """Statements: the branch's record `tag` (from `_lvl_find`) adds its held borrows to `__mheld` (each once), or
    counts as missing; a different level than `__ma`'s leaves by `fail`."""
    return [
        e.if_else(
            e.fld(e.v(tag), "r", "is_some"),
            e.seq(
                e.if_only(
                    e.not_(e.eq(e.fld(e.v(tag), "r", "value", "level"), e.fld(e.v("__ma"), "level"))),
                    fail("lifetime level assigned differently across branches"),
                ),
                e.foreach(
                    e.fld(e.v(tag), "r", "value", "held"),
                    "__mch",
                    e.if_only(
                        e.not_(tm.any_of(e, e.v("__mheld"), "__mcx", e.eq(e.v("__mcx"), e.v("__mch")), "__mcf")),
                        e.push(e.v("__mheld"), e.v("__mch")),
                    ),
                ),
            ),
            e.mb.set(e.fld(e.v("__mmiss"), "n"), e.mb.operator_add(e.fld(e.v("__mmiss"), "n"), e.int_of(1))),
        ),
    ]


def _obinding_impl(e, x):
    def st():
        return in_(e, "st")

    # the binding is a root (`root_m`: its own tracker state) and a level holder (`holder_m`: its levels)
    x.append(e.impl_interface(e.v("obinding"), t(e, "root_m"), p("tracked", st())))
    # the held type (values.atz's `held_i`): what a walk over the live scope asks of a binding
    x.append(e.impl_interface(e.v("obinding"), e.fld(e.v("values"), "held_i"), p("held_type", in_(e, "owned"))))
    x.append(
        e.impl_interface(
            e.v("obinding"),
            t(e, "holder_m"),
            p(
                "levels",
                e.mb.labeled(
                    "__hl",
                    e.seq(
                        e.let("__hll", e.list_new(lv(e, "lvlh_t"))),
                        e.foreach(
                            in_(e, "lvl"),
                            "__hlr",
                            e.push(
                                e.v("__hll"),
                                e.rec(p("set", e.fld(e.v("__hlr"), "set")), p("level", e.fld(e.v("__hlr"), "level"))),
                            ),
                        ),
                        e.mb.return_to("__hl", e.v("__hll")),
                    ),
                ),
            ),
        )
    )

    x.append(
        e.impl_interface(
            e.v("obinding"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    e.ret(
                        retag_use(
                            e,
                            binding_use(
                                e,
                                in_(e, "inner"),
                                mk(
                                    e,
                                    "osetter",
                                    p("setter", a(e, "setter")),
                                    p("owned", in_(e, "owned")),
                                    p("moved", in_(e, "moved")),
                                    p("st", st()),
                                    p("id", in_(e, "id")),
                                    p("lvl", in_(e, "lvl")),
                                ),
                                a(e, "code"),
                            ),
                            mk(
                                e,
                                "oref",
                                p("owned", in_(e, "owned")),
                                p("inner", in_(e, "inner")),
                                p("setter", a(e, "setter")),
                                p("moved", in_(e, "moved")),
                                p("st", st()),
                                p("id", in_(e, "id")),
                                p("lvl", in_(e, "lvl")),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    e.if_only(
                        in_(e, "moved"),
                        e.seq(
                            ret_m(e, e.eresult_ok(code_t(e), code_none(e, loc(e)))),
                        ),
                    ),
                    # the level's release, the tracker's drop check, the destroy and the inner drop are independent:
                    # the errors of all of them are the drop's (the release first: it ends the borrow of itself a
                    # level holds, which the drop check must not see)
                    tm.gather_let(e, "__dec"),
                    _loans_release(e, in_(e, "owned")),
                    e.mb.labeled(
                        "__dl_lr",
                        _lvl_release(e, in_(e, "lvl"), st(), tm.fail_collect(e, "__dec", e.mb.return_label("__dl_lr"))),
                    ),
                    e.mb.labeled(
                        "__dl_rd",
                        e.seq(
                            e.let(
                                "__rd",
                                tm.unwrap_or(
                                    e,
                                    root_drop_er(
                                        e, st(), e.cat(e.s("dropped (owned "), ty_desc(e, _ref_under(e)), e.s(")"))
                                    ),
                                    tm.fail_collect(e, "__dec", e.mb.return_label("__dl_rd")),
                                ),
                            ),
                        ),
                    ),
                    # the inner is consumed by the destroy through a handle of this drop's own: what the destroy
                    # moves out of it (an owned part into the destroy body) is dropped as moved after
                    e.let("hold", mk(e, "bcell", p("v", in_(e, "inner")))),
                    tm.part_opt(
                        e,
                        "__dec",
                        "c1",
                        code_t(e),
                        lambda fail: [
                            e.let("cv", tm.unwrap_or(e, consume_through_cell(e, in_(e, "inner"), e.v("hold")), fail)),
                            e.let("c1", tm.unwrap_or(e, _destroy_er(e, in_(e, "owned"), e.v("cv")), fail)),
                        ],
                    ),
                    tm.part_opt(
                        e,
                        "__dec",
                        "c2",
                        code_t(e),
                        lambda fail: [
                            e.let(
                                "c2",
                                tm.unwrap_or(
                                    e,
                                    bim(e, binding_t(e), "drop", e.call_m(e.v("hold"), "get", e.tup()), rec_xl(e)),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    tm.fail_gathered(e, "__dec", fail_result(e, code_t(e))),
                    tm.part_value(e, "c1"),
                    tm.part_value(e, "c2"),
                    e.ret(e.eresult_ok(code_t(e), cat_m(e, e.v("c1"), e.v("c2"), code_t(e)))),
                ),
            ),
            p(
                "fork",
                _obinding(
                    e,
                    tm.fork_inner(e, binding_t(e), in_(e, "inner")),
                    in_(e, "owned"),
                    in_(e, "moved"),
                    state_copy(e, st()),
                    in_(e, "id"),
                    in_(e, "lvl"),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    # the branches' moved states, their levels and the inner merge are independent: the errors of
                    # all of them (the first disagreement of each) are the merge's
                    tm.gather_let(e, "__mec"),
                    branch_check(
                        e,
                        "__mec",
                        a(e, "others"),
                        "obinding",
                        lambda ob: e.not_(e.eq(e.call_m(ob, "moved", e.tup()), in_(e, "moved"))),
                        "owned value moved in some branches but not others",
                    ),
                    branch_check(
                        e,
                        "__mec",
                        a(e, "others"),
                        "obinding",
                        lambda ob: e.not_(
                            _loans_eq(e, _loans_of(e, e.call_m(ob, "owned", e.tup())), _loans_of(e, in_(e, "owned")))
                        ),
                        "owned value holding different loans in some branches (a call's result assigned in only some)",
                    ),
                    *inners_let(e, a(e, "others"), "obinding"),
                    *states_merge(e, st(), a(e, "others"), "obinding", "mst"),
                    # the loans the merged value holds: every branch's (the same loans, checked above, but each
                    # branch's value registered its own ids: each is a live stake until this binding ends)
                    e.let("mloans", e.list_new(lv(e, "loan_t"))),
                    loans_add(e, e.v("mloans"), _loans_of(e, in_(e, "owned")), "__ml"),
                    e.foreach(
                        a(e, "others"),
                        "o2",
                        loans_add(
                            e,
                            e.v("mloans"),
                            _loans_of(e, e.call_m(reinterpret(e, e.v("o2"), "obinding"), "owned", e.tup())),
                            "__ml",
                        ),
                    ),
                    e.let(
                        "mowned",
                        e.if_else(
                            has(e, xx(e), in_(e, "owned"), "loans_m"),
                            bim(
                                e,
                                lt(e, "loans_m"),
                                "with_loans",
                                asp(e, xx(e), in_(e, "owned"), "loans_m"),
                                e.v("mloans"),
                            ),
                            in_(e, "owned"),
                        ),
                    ),
                    tm.part_opt(
                        e,
                        "__mec",
                        "mlvl",
                        e.list_type(lv(e, "lvl_rec_t")),
                        lambda fail: _lvl_merge(e, in_(e, "lvl"), a(e, "others"), fail),
                    ),
                    inner_merge(e, "__mec"),
                    tm.fail_gathered(e, "__mec", fail_result(e, binding_t(e))),
                    tm.part_value(e, "mlvl"),
                    tm.part_value(e, "m"),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            _obinding(
                                e,
                                e.v("m"),
                                e.v("mowned"),
                                in_(e, "moved"),
                                e.v("mst"),
                                in_(e, "id"),
                                e.v("mlvl"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("osetter"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "obinding")),
            # the binding as it is now keeps its moved flag and level (a part set after the whole moved stays moved)
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    "obinding",
                    lambda cur: _obinding(
                        e,
                        a(e, "new_binding"),
                        e.call_m(cur, "owned", e.tup()),
                        e.call_m(cur, "moved", e.tup()),
                        e.call_m(cur, "st", e.tup()),
                        in_(e, "id"),
                        e.call_m(cur, "lvl", e.tup()),
                    ),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def _owned(e, x):
    x.append(
        e.impl_interface(
            e.v("owned"),
            t(e, "owned_m"),
            p("under", in_(e, "under")),
            p("destroy", in_(e, "destroy")),
            p("local", in_(e, "local")),
        )
    )
    x.append(e.impl_interface(e.v("owned"), t(e, "owner_m"), p("under", in_(e, "under"))))
    x.append(
        e.impl_interface(
            e.v("owned"),
            t(e, "loans_m"),
            p("loans", in_(e, "loans")),
            p(
                "with_loans",
                e.mb.as_(
                    mk(
                        e,
                        "owned",
                        p("under", in_(e, "under")),
                        p("destroy", in_(e, "destroy")),
                        p("local", in_(e, "local")),
                        p("loans", e.v("arg")),
                        p("send", in_(e, "send")),
                        p("sync", in_(e, "sync")),
                        p("elems", in_(e, "elems")),
                    ),
                    ty(e),
                ),
            ),
        )
    )
    self_type(
        e,
        x,
        "owned",
        e.cat(e.s("owned "), ty_desc(e, in_(e, "under"))),
        dispatch(
            e,
            [
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                asp_id(e, "field"),
                asp_id(e, "set"),
                drop_id(e),
                elem_id(e),
                e.mb.eval_aspect_element_use_dynamic_id(),
                lv(e, "owned_m_id"),
                lv(e, "owner_m_id"),
                lv(e, "loans_m_id"),
                *tm.thread_ids(e),
            ],
            type_aspect(e, xx(e), in_(e, "under"), a(e, "key")),
        ),
        # Only an owned value is the owned type: ownership is taken by `own`, never by a cast or coercion. An
        # adopting type takes an owned value itself (a transfer), as does a leveled type over this one; every other
        # destination is refused here. A value holding loans converts only to a type holding them all (it never
        # sheds a loan: it would outlive the bindings it borrows).
        body(
            e,
            e.ret(
                and_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    _loans_cover(e, _loans_of(e, src_type(e)), in_(e, "loans")),
                )
            ),
        ),
        cast_from_self(e),
        e.not_(
            or_b(
                e,
                has(e, xx(e), a(e, "dest_type"), "oadopt_m"),
                has(e, xx(e), a(e, "dest_type"), "leveled_m"),
            )
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                e.if_else(
                    _loans_cover(e, in_(e, "loans"), _loans_of(e, a(e, "dest_type"))),
                    ret_m(e, ok_cve(e, a(e, "cv"))),
                    ret_m(e, _loans_err(e, a(e, "dest_type"))),
                ),
            ),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("owned value used as "),
                        ty_desc(e, a(e, "dest_type")),
                        e.s(": borrow it through a binding or move() it into an owned parameter"),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "owned_m"),
                    is_equal(e, xx(e), in_(e, "under"), _under_of(e, a(e, "other"))),
                )
            ),
        ),
    )
    # The thread aspects (values.atz): `send` and `sync` as the constructor declared them, or derived from the element
    # types it named (every element must pass the walk; the first refusal is the answer); `detach` when nothing in
    # the value refers to a binding of a function: its under holds no lifetime level (its floor is none) and the type
    # holds no loans.
    for name in ["send", "sync"]:
        x.append(
            e.impl_interface(
                e.v("owned"),
                e.fld(e.v("values"), name + "_i"),
                p(
                    name,
                    body(
                        e,
                        e.if_only(in_(e, name), ret_m(e, tm.thread_yes(e))),
                        e.if_only(
                            e.eq(e.fld(in_(e, "elems"), "len"), e.int_of(0)),
                            ret_m(
                                e,
                                tm.thread_no(
                                    e,
                                    outer(e),
                                    e.s(
                                        "not declared " + name + " by its constructor (destructor.type_thread declares"
                                        " it; a container derives it from its element types)"
                                    ),
                                ),
                            ),
                        ),
                        e.foreach(
                            in_(e, "elems"),
                            "__el",
                            e.seq(
                                e.let(
                                    "__er",
                                    e.call(
                                        e.lower(e.fld(e.v("values"), name + "_check")),
                                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("__el"))),
                                    ),
                                ),
                                e.if_only(
                                    e.match_er(
                                        e.v("__er"),
                                        "__ok",
                                        e.mb.as_(e.b(False), e.mb.types_bool()),
                                        e.mb.as_(e.b(True), e.mb.types_bool()),
                                    ),
                                    ret_m(e, e.v("__er")),
                                ),
                            ),
                        ),
                        e.ret(tm.thread_yes(e)),
                    ),
                ),
            )
        )
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.fld(e.v("values"), "detach_i"),
            p(
                "detach",
                body(
                    e,
                    e.let("__fl", _floor_of(e, in_(e, "under"), e.tup())),
                    e.if_only(
                        e.fld(e.v("__fl"), "is_some"),
                        ret_m(
                            e,
                            tm.thread_no(
                                e,
                                outer(e),
                                e.cat(
                                    e.s("holds a level "),
                                    to_str(e, e.fld(e.fld(e.v("__fl"), "value"), "level")),
                                    e.s(" reference of a lifetime set: it is tied to the function's bindings"),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(in_(e, "loans"), "len"), e.int_of(0))),
                        ret_m(
                            e,
                            tm.thread_no(
                                e, outer(e), e.s("holds loans on bindings of the function: it may not outlive them")
                            ),
                        ),
                    ),
                    e.ret(tm.thread_yes(e)),
                ),
            ),
        )
    )
    bind_wrapping(
        e,
        x,
        "owned",
        "owned",
        in_(e, "under"),
        lambda inner, rt, initial: _obinding_new(e, inner, outer(e), rt),
        slot=slot_retagged(e, in_(e, "under")),
    )
    # An owned value that is not bound is a temporary: used as the receiver of a field access or a method call, it
    # would be consumed as its under type and never destroyed, so that is refused (the fields are the under type's,
    # for type queries).
    x.append(
        e.impl_interface(
            e.v("owned"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.ret(
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("owned temporary ("),
                                ty_desc(e, in_(e, "under")),
                                e.s(") used directly: bind it or pass it where an owned value is taken"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # Assigning to a place of the owned type itself is assigning to a raw place (a pointer's element, a field of
    # one): refused. An owned binding is assigned through its reference (`oref`), an element in a container's storage
    # or a place a mutable borrow points at through the borrow (lifetimes' `replace_in_place`).
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.mb.eval_aspect_set(),
            p("set", tm.raw_place_refused(e, outer(e))),
        )
    )
    # An owned value as the element of a compiler container (a dynamic list, array or map) has no owner binding to
    # borrow from: the lifetimes tracker knows no root for it, so such an element cannot be used; the ecosystem
    # containers (vec, map, set) hand out borrows with the container's provenance instead.
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.mb.eval_aspect_element_use_dynamic(),
            p(
                "element_use_dynamic",
                body(
                    e,
                    e.ret(
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("owned value ("),
                                ty_desc(e, in_(e, "under")),
                                e.s(
                                    ") as an element of a compiler container: no owner to borrow it from; hold"
                                    " owned values in an ecosystem container (vec, map, set)"
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # An owned value as the element of an ecosystem container (values.atz's element aspect): the container stores
    # the under value. Used in place it is a mutable borrow of its place (usable as the under, assignable with an
    # owned value, which destroys the old one, never bound: the container's accessor gives it the container's
    # provenance); put, the owned value (moved: a temporary or a binding's reference) is put as its under value
    # (the under's own element put);
    # taken, the stored under value is adopted back into an owned value the caller owns.
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.v("elem_i"),
            p(
                "use",
                body(
                    e,
                    e.let("mt", hf_rec(e, "c_mut", p("xx", xx(e)), p("loc", loc(e)), p("type", outer(e)))),
                    e.ret(ok_cve(e, ref_make_m(e, in_(e, "under"), a(e, "cv"), bk(e, True), e.v("mt"), cve_t(e)))),
                ),
            ),
            p(
                "put",
                body(
                    e,
                    e.let("ov", unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")), cve_t(e))),
                    e.let("uv", retag_m(e, e.v("ov"), in_(e, "under"), cve_t(e))),
                    e.let("up", retag_m(e, a(e, "place"), in_(e, "under"), cve_t(e))),
                    # the under's own put: an under that drops (a composite holding owned values) fills its parts'
                    # places, which hold none
                    e.ret(
                        e.call(
                            e.lower(e.fld(e.v("values"), "elem_put_fn")),
                            rec_xl(e, p("place", e.v("up")), p("cv", e.v("uv"))),
                        )
                    ),
                ),
            ),
            p(
                "take",
                body(
                    e,
                    e.let("uv", retag_m(e, a(e, "cv"), in_(e, "under"), cve_t(e))),
                    e.ret(
                        cast_value(
                            e,
                            xx(e),
                            loc(e),
                            e.mb.as_(mk(e, "oadopt", p("owned", outer(e))), e.mb.eval_type()),
                            e.v("uv"),
                        )
                    ),
                ),
            ),
        )
    )
    # Dropping an owned value held outside a binding (a temporary) is dropping it bound: the binding's drop destroys
    # it and drops what the destroy left of the under (a destroy taking the under by value consumes its owned parts,
    # one borrowing it does not: destroying, then dropping the under whole, would drop those parts twice). The
    # compiler drops a value in a view of the live scope (the bindings of its scope chain resolve through their
    # setters), so the loans of an unbound temporary end here on the roots they stake (an argument's binding, found
    # through the loan's root handle); the binding below is the drop's own, nothing refers to it.
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    loans_release(e, _loans_of(e, outer(e))),
                    e.let(
                        "__tb",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                tm.lookup_v(e, xx(e), outer(e), e.mb.eval_aspect_bind()),
                                rec_xl(e, p("cv", a(e, "cv"))),
                            ),
                            code_t(e),
                        ),
                    ),
                    e.let(
                        "__td",
                        unwrap_m(e, bim(e, binding_t(e), "drop", e.fld(e.v("__tb"), "binding"), rec_xl(e)), code_t(e)),
                    ),
                    e.ret(e.eresult_ok(code_t(e), cat_m(e, e.fld(e.v("__tb"), "code"), e.v("__td"), code_t(e)))),
                ),
            ),
        )
    )


def _olev(e, x):
    """`olev`: `destructor.leveled({type, set, level})`, an owned type at a lifetime level (lifetimes.atz's sets):
    the owned type `inner` with every aspect delegated to it (so its values are `inner`'s values: owned, destroyed
    the same way, with the same fields and methods), except that its bindings take `level` in `set` from the
    moment they bind, and a reference to such a binding is `L<level>` of the under. It is made from an owned value
    of `inner` (a temporary: `make() as leveled`), which it takes over."""
    x.append(
        e.impl_interface(
            e.v("olev"),
            t(e, "leveled_m"),
            p("inner", in_(e, "inner")),
            p("set", in_(e, "set")),
            p("level", in_(e, "level")),
        )
    )
    self_type(
        e,
        x,
        "olev",
        e.cat(e.s("L"), to_str(e, in_(e, "level")), e.s(" "), ty_desc(e, in_(e, "inner"))),
        dispatch(
            e,
            [
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                lv(e, "leveled_m_id"),
                e.lower(e.fld(e.v("values"), "detach_id")),
            ],
            type_aspect(e, xx(e), in_(e, "inner"), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    and_b(
                        e,
                        is_equal(e, xx(e), in_(e, "inner"), a(e, "source_type")),
                        _loans_cover(e, _loans_of(e, a(e, "source_type")), _loans_of(e, in_(e, "inner"))),
                    ),
                )
            ),
        ),
        body(e, e.ret(ok_cve(e, retag_m(e, a(e, "cv"), outer(e), cve_t(e))))),
        e.not_(has(e, xx(e), a(e, "dest_type"), "oadopt_m")),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("leveled owned value used as "),
                        ty_desc(e, a(e, "dest_type")),
                        e.s(": borrow it through a binding or move() it into an owned parameter"),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "leveled_m"),
                    and_b(
                        e,
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "inner"),
                            acc(e, xx(e), a(e, "other"), "leveled_m", "inner"),
                        ),
                        and_b(
                            e,
                            e.eq(
                                in_(e, "level"),
                                acc(e, xx(e), a(e, "other"), "leveled_m", "level"),
                            ),
                            same_set(
                                e,
                                in_(e, "set"),
                                acc(e, xx(e), a(e, "other"), "leveled_m", "set"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # A leveled value lives at a level of a function's lifetime set: it never detaches from the function (values.atz's
    # `detach_i`); `send` and `sync` are the inner owned type's (delegated above).
    x.append(
        e.impl_interface(
            e.v("olev"),
            e.fld(e.v("values"), "detach_i"),
            p(
                "detach",
                tm.thread_no(
                    e,
                    outer(e),
                    e.cat(
                        e.s("lives at level "),
                        to_str(e, in_(e, "level")),
                        e.s(" of a lifetime set of the function: it may not outlive the function's bindings"),
                    ),
                ),
            ),
        )
    )
    bind_wrapping(
        e,
        x,
        "olev",
        "owned",
        _under_of(e, in_(e, "inner")),
        lambda inner, rt, initial: _obinding_new(e, inner, outer(e), rt),
        slot=slot_retagged(e, _under_of(e, in_(e, "inner"))),
    )


def _oref(e, x):
    br_t = e.mb.types_bind_result()
    # Kept past a call (values.atz's `escape_i`: a coroutine frame by value), it would keep the binding borrowed for
    # as long as the frame lives.
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.fld(e.v("values"), "escape_i"),
            p("escape", escape_refused(e, outer(e))),
        )
    )
    # A reference is the borrow itself (values.atz's `leaves_i`): a target refuses to return one from a function.
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.fld(e.v("values"), "leaves_i"),
            p(
                "leaves",
                e.eresult_err(
                    e.tup(),
                    a(e, "loc"),
                    e.cat(
                        e.s("function returns a borrow ("),
                        ty_desc(e, outer(e)),
                        e.s(") of its own "),
                        ty_desc(e, in_(e, "owned")),
                        e.s(": return an owned value (move() it out) or a borrow of a parameter"),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("oref"),
            t(e, "oref_m"),
            p("owned", in_(e, "owned")),
            p("inner", in_(e, "inner")),
            p("setter", in_(e, "setter")),
            p("moved", in_(e, "moved")),
            p("st", in_(e, "st")),
            p("id", in_(e, "id")),
            p("lvl", in_(e, "lvl")),
        )
    )

    def use_(kind, ret_inner):
        return use_m(
            e,
            origin_of(e, rref(e, in_(e, "id"), in_(e, "setter"))),
            empty_path(e),
            kind,
            e.opt_none(int_t(e)),
            ret_inner,
            "owner use",
        )

    x.append(
        e.impl_interface(
            e.v("oref"),
            e.fld(e.v("values"), "plain_i"),
            p(
                "plain",
                body(
                    e,
                    e.if_only(
                        in_(e, "moved"),
                        ret_m(e, err_cve(e, loc(e), "use of a moved owned value")),
                    ),
                    e.let("__u", use_(bk(e, False), cve_t(e))),
                    e.ret(ok_cve(e, retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e)))),
                ),
            ),
        )
    )
    # The view: the owned value as a plain value of its owner type (what a borrow of it, or of a composite holding
    # it, carries): the under's view when it has one (a composite's parts viewed), nothing moved. No use is recorded:
    # the borrow taking the view records its own.
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.fld(e.v("values"), "view_i"),
            p(
                "view",
                body(
                    e,
                    e.if_only(
                        in_(e, "moved"),
                        ret_m(e, err_cve(e, loc(e), "use of a moved owned value")),
                    ),
                    *_view_under(e),
                    e.ret(ok_cve(e, retag_m(e, e.v("vw"), in_(e, "owned"), cve_t(e)))),
                ),
            ),
        )
    )
    self_type(
        e,
        x,
        "oref",
        e.cat(e.s("reference to "), ty_desc(e, in_(e, "owned"))),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "set")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), drop_id(e)),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "oref_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "owner_ref_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                *[
                    (
                        e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), aid))),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                    )
                    for aid in ["leaves_id", "escape_id", "plain_id", "view_id"]
                ],
                lunion_dispatch(
                    e,
                    _ref_under(e),
                    bk(e, True),
                    origin_of(e, rref(e, in_(e, "id"), in_(e, "setter"))),
                    empty_path(e),
                    e.opt_none(int_t(e)),
                    e.list_new(lv(e, "loan_t")),
                ),
            ],
            e.if_else(
                in_(e, "moved"),
                e.opt_none(e.mb.types_aspect()),
                type_aspect(e, xx(e), _ref_under(e), a(e, "key")),
            ),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        # A reference to an owned value casts to a borrow type over its under (a shared or mutable borrow of the
        # binding), to a level type `L<i>` over it (lifetimes' sets: the binding takes level i, once) and nothing
        # else: as the plain under it could outlive the binding. An owned local's (`destructor.local`: its under does
        # not drop, its destroy does nothing) also reads as a copy of its value (a shared use of the binding).
        or_b(
            e,
            is_equal(e, xx(e), in_(e, "owned"), a(e, "dest_type")),
            e.if_else(
                in_(e, "moved"),
                e.mb.as_(e.b(False), bool_t(e)),
                or_b(
                    e,
                    or_b(e, _borrow_dest(e, a(e, "dest_type")), _lat_dest(e, a(e, "dest_type"))),
                    _copy_dest(e, a(e, "dest_type")),
                ),
            ),
        ),
        body(
            e,
            # Where the owned value itself is taken (an owned parameter, a return, a store), it moves out of the
            # binding (the default move), into a type holding its loans only.
            e.if_only(
                is_equal(e, xx(e), in_(e, "owned"), a(e, "dest_type")),
                e.seq(
                    e.if_only(
                        e.not_(_loans_cover(e, _loans_of(e, in_(e, "owned")), _loans_of(e, a(e, "dest_type")))),
                        ret_m(e, _loans_err(e, a(e, "dest_type"))),
                    ),
                    *_moving(e, lambda f: in_(e, f), a(e, "cv"), in_(e, "owned"), cve_t(e)),
                    ret_m(e, ok_cve(e, e.v("moved_v"))),
                ),
            ),
            e.if_only(
                _borrow_dest(e, a(e, "dest_type")),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.let("__u", use_(e.v("bk"), cve_t(e))),
                    e.let("du", lb_acc(e, a(e, "dest_type"), "under")),
                    # the borrow is the address of the binding's place: over the under itself or what it reads as
                    # (an owner's under: the same place), or over a type it converts to (an upcast: the converted
                    # value's place), the binding as the root
                    e.let(
                        "uc",
                        e.if_else(
                            or_b(
                                e,
                                is_equal(e, xx(e), _ref_under(e), e.v("du")),
                                is_owner_over(e, _ref_under(e), e.v("du")),
                            ),
                            unwrap_cve_m(e, ref_make_er(e, _ref_under(e), a(e, "cv"), e.v("bk"))),
                            e.mb.labeled(
                                "__uv",
                                e.seq(
                                    *_view_under(e),
                                    e.mb.return_to(
                                        "__uv",
                                        unwrap_cve_m(
                                            e,
                                            ref_make_er(
                                                e,
                                                e.v("du"),
                                                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("du"), e.v("vw"))),
                                                e.v("bk"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(
                                e,
                                e.v("uc"),
                                lb(
                                    e,
                                    e.v("bk"),
                                    e.v("du"),
                                    lb_acc(e, a(e, "dest_type"), "owned"),
                                    e.b(True),
                                    origin_of(e, rref(e, in_(e, "id"), in_(e, "setter"))),
                                    empty_path(e),
                                    cast_held(
                                        e, e.v("bk"), rref(e, in_(e, "id"), in_(e, "setter")), empty_path(e), cve_t(e)
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                _lat_dest(e, a(e, "dest_type")),
                e.seq(
                    e.let("ls", acc(e, xx(e), a(e, "dest_type"), "lat_m", "set")),
                    e.let("ll", acc(e, xx(e), a(e, "dest_type"), "lat_m", "level")),
                    e.let("lu", acc(e, xx(e), a(e, "dest_type"), "lat_m", "under")),
                    e.let("__u", use_(bk(e, False), cve_t(e))),
                    *_lvl_find(e, in_(e, "lvl"), e.v("ls"), "__la"),
                    e.if_else(
                        e.fld(e.v("__la"), "r", "is_some"),
                        e.if_only(
                            e.not_(e.eq(e.fld(e.v("__la"), "r", "value", "level"), e.v("ll"))),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("lifetime: this owner already has level "),
                                        to_str(e, e.fld(e.v("__la"), "r", "value", "level")),
                                        e.s(", it cannot also be level "),
                                        to_str(e, e.v("ll")),
                                    ),
                                ),
                            ),
                        ),
                        e.seq(
                            # the level holds a shared borrow of the binding: no mutable borrow (an assignment
                            # through one) while a reference at this level is alive
                            e.let("__hb", e.call_m(tr(e), "next_id", e.tup())),
                            e.let(
                                "__hr",
                                unwrap_m(
                                    e,
                                    e.call_m(
                                        tr(e),
                                        "borrow",
                                        e.rec(
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("root", rref(e, in_(e, "id"), in_(e, "setter"))),
                                            p("path", empty_path(e)),
                                            p("kind", bk(e, False)),
                                            p("id", e.v("__hb")),
                                            p("via", e.list_new(int_t(e))),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                            e.let("__lnew", _lvl_none(e)),
                            e.foreach(in_(e, "lvl"), "__lo", e.push(e.v("__lnew"), e.v("__lo"))),
                            e.push(
                                e.v("__lnew"),
                                _lvl_rec(e, e.v("ls"), e.v("ll"), e.list_new(int_t(e), e.v("__hb"))),
                            ),
                            e.let(
                                "__set",
                                setter_set(
                                    e,
                                    in_(e, "setter"),
                                    _obinding(
                                        e,
                                        in_(e, "inner"),
                                        in_(e, "owned"),
                                        in_(e, "moved"),
                                        in_(e, "st"),
                                        in_(e, "id"),
                                        e.v("__lnew"),
                                    ),
                                    e.b(True),
                                ),
                            ),
                        ),
                    ),
                    # the level reference is the address of the binding's place: over the under itself, or over a
                    # type it converts to (the converted value's place)
                    e.let("rv", retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e))),
                    e.let(
                        "uc",
                        e.if_else(
                            is_equal(e, xx(e), _ref_under(e), e.v("lu")),
                            unwrap_cve_m(e, ref_make_er(e, e.v("lu"), e.v("rv"), bk(e, False))),
                            unwrap_cve_m(
                                e,
                                ref_make_er(
                                    e,
                                    e.v("lu"),
                                    unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("lu"), e.v("rv"))),
                                    bk(e, False),
                                ),
                            ),
                        ),
                    ),
                    # the reference carries the binding's provenance in its view (a shared borrow of the under rooted
                    # here, holding the cast's reservation): leaving, escaping, being carried out of a block or
                    # passed to a call is checked for the level reference as for the borrow
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(
                                e,
                                e.v("uc"),
                                hf_rec(
                                    e,
                                    "c_at_view",
                                    p("set", e.v("ls")),
                                    p("index", e.v("ll")),
                                    p("under", e.v("lu")),
                                    p(
                                        "view",
                                        level_view(
                                            e,
                                            e.v("lu"),
                                            e.if_else(
                                                is_equal(e, xx(e), _ref_under(e), e.v("lu")),
                                                e.opt_some(ty(e), in_(e, "owned")),
                                                e.opt_none(ty(e)),
                                            ),
                                            rref(e, in_(e, "id"), in_(e, "setter")),
                                            cve_t(e),
                                        ),
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                    ),
                ),
            ),
            # an owned local's copy: its value, then the under's conversion to the destination
            e.if_only(
                _copy_dest(e, a(e, "dest_type")),
                e.seq(
                    e.let("__u", use_(bk(e, False), cve_t(e))),
                    e.let("cpv", retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e))),
                    e.if_only(
                        is_equal(e, xx(e), _ref_under(e), a(e, "dest_type")),
                        ret_m(e, ok_cve(e, e.v("cpv"))),
                    ),
                    ret_m(e, cast_value(e, xx(e), loc(e), a(e, "dest_type"), e.v("cpv"))),
                ),
            ),
            e.ret(cast_to_panic(e)),
        ),
        # equal to another reference to an owned value of the same under
        e.if_else(
            in_(e, "moved"),
            e.mb.as_(e.b(False), bool_t(e)),
            and_b(
                e,
                has(e, xx(e), a(e, "other"), "oref_m"),
                is_equal(
                    e,
                    xx(e),
                    _ref_under(e),
                    _under_of(e, acc(e, xx(e), a(e, "other"), "oref_m", "owned")),
                ),
            ),
        ),
    )
    # the owner this reference refers to (lifetimes' `owner_ref_m`: reached from a root, it is a borrow of it)
    x.append(e.impl_interface(e.v("oref"), t(e, "owner_ref_m"), p("owner", in_(e, "owned"))))
    # Fields: the sys keys' `raw` (lifetimes' `braw`: the plain under, unchecked) and `forget`, `.move()` and
    # `.drop()` first;
    # every other field is the under type's, given this reference's provenance (an owned part's reference becomes a
    # borrow of it at this root: `h_wrap`).
    delegate_field(
        e,
        x,
        "oref",
        lambda: _ref_under(e),
        "owned value has no fields",
        wrap=lambda r: wrap_m(
            e,
            r,
            bk(e, True),
            origin_of(e, rref(e, in_(e, "id"), in_(e, "setter"))),
            empty_path(e),
            a(e, "key"),
            e.opt_none(int_t(e)),
            e.list_new(lv(e, "loan_t")),
            cve_t(e),
        ),
        prelude=[
            e.if_only(
                in_(e, "moved"),
                ret_m(e, err_cve(e, loc(e), "use of a moved owned value")),
            ),
            e.if_only(
                is_raw_key(e, a(e, "key")),
                ret_m(
                    e,
                    ok_cve(
                        e,
                        raw_method(
                            e,
                            _ref_under(e),
                            a(e, "value"),
                            origin_of(e, rref(e, in_(e, "id"), in_(e, "setter"))),
                            empty_path(e),
                            e.opt_none(int_t(e)),
                        ),
                    ),
                ),
            ),
            *[
                e.if_only(
                    (
                        e.eq(a(e, "key"), e.mb.as_(e.lower(e.v("forget_key")), e.mb.types_constkey()))
                        if key == "forget"
                        else tm.key_eq(e, a(e, "key"), key)
                    ),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    mk(
                                        e,
                                        obj,
                                        p("ref", outer(e)),
                                        p("self", a(e, "value")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
                for key, obj in [
                    ("move", "omove"),
                    ("forget", "oforget"),
                    ("drop", "odrop"),
                ]
            ],
        ],
    )
    # Assigning an owned value: evaluate it, release the binding's levels (unless moved: the move released them;
    # refused while a value of a higher level is alive, it referenced the value destroyed here), destroy the current
    # value (unless moved), store, and mark live at its type's declared level holding the new value's loans (the
    # old value's end with it); refused while the binding is borrowed. The binding is read as it is now, not as the
    # reference was loaded: the assigned value may have moved it out (`x = f(x.move())`), and then nothing is
    # destroyed here.
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    *_assign_checks(e, in_(e, "owned"), _ref_under(e)),
                    e.let(
                        "__cur",
                        e.match_of(
                            tm.setter_get(e, in_(e, "setter")),
                            "__g",
                            None,
                            p(
                                "none",
                                ret_m(
                                    e, err_cve(e, loc(e), "assignment to an owned binding that is no longer in scope")
                                ),
                            ),
                            p("some", reinterpret(e, e.v("__g"), "obinding")),
                        ),
                    ),
                    e.let("__moved", e.call_m(e.v("__cur"), "moved", e.tup())),
                    e.let("__st", e.call_m(e.v("__cur"), "st", e.tup())),
                    e.let("__id", e.call_m(e.v("__cur"), "id", e.tup())),
                    e.if_only(
                        e.not_(e.v("__moved")),
                        e.seq(
                            _loans_release(e, e.call_m(e.v("__cur"), "owned", e.tup())),
                            _lvl_release(e, e.call_m(e.v("__cur"), "lvl", e.tup()), e.v("__st"), tm.fail_ret(e)),
                        ),
                    ),
                    e.let("__rd", root_drop_m(e, e.v("__st"), "reassigned", cve_t(e))),
                    e.let(
                        "c2",
                        e.if_else(
                            e.v("__moved"),
                            code_none(e, loc(e)),
                            _destroy_m(e, in_(e, "owned"), a(e, "target"), cve_t(e)),
                        ),
                    ),
                    _assign_store(e, _ref_under(e), a(e, "target")),
                    e.let(
                        "__live",
                        setter_set(
                            e,
                            in_(e, "setter"),
                            _obinding(
                                e,
                                e.call_m(e.v("__cur"), "inner", e.tup()),
                                # the assigned value's type (its loans); a plain value assigned to an owned local
                                # holds none
                                e.if_else(
                                    is_equal(e, xx(e), in_(e, "owned"), cve_type(e, a(e, "value"))),
                                    cve_type(e, a(e, "value")),
                                    in_(e, "owned"),
                                ),
                                e.b(False),
                                e.v("__st"),
                                e.v("__id"),
                                _level_new(e, in_(e, "owned"), cve_t(e)),
                            ),
                            e.v("__moved"),
                        ),
                    ),
                    e.let("c12", cat_m(e, e.fld(e.v("br"), "code"), e.v("c2"), cve_t(e))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_no(e, cat_m(e, e.v("c12"), cve_code(e, e.v("r")), cve_t(e))),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.mb.eval_aspect_bind(),
            # Binding a reference moves the owned value into the new binding (the default move).
            p(
                "bind",
                body(
                    e,
                    *_moving(
                        e,
                        lambda f: in_(e, f),
                        a(e, "cv"),
                        in_(e, "owned"),
                        br_t,
                        lambda msg: ret_m(e, e.eresult_err(br_t, loc(e), e.s(msg))),
                    ),
                    e.let("ob", lookup(e, xx(e), in_(e, "owned"), e.mb.eval_aspect_bind())),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_bind(),
                            "bind",
                            e.fld(e.v("ob"), "value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("moved_v"))),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.v("drop_i"),
            p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e)))),
        )
    )
    no = e.mb.as_(e.b(False), bool_t(e))
    # `move` yields the owned value (holding its loans), `forget` the plain under value (its loans end), `drop`
    # destroys the value now (the moved value bound in a scope that ends at once); all mark the binding moved, none
    # while the binding is borrowed.
    for obj, desc, result, drop, ends_loans in [
        ("omove", "owned move", e.v("owned"), False, False),
        ("oforget", "owned forget", _under_of(e, e.v("owned")), False, True),
        ("odrop", "owned drop", e.v("owned"), True, False),
    ]:
        _move_like(e, x, obj, desc, result, no, drop, ends_loans)


def _moving(e, field, cv, result, ret_t, fail=None, ends_loans=False):
    """Statements moving an owned binding out through its reference: `field(name)` reads the reference's fields,
    `cv` is the value moved; the binding is marked moved (its levels released first, ending the borrows of itself
    they hold; then refused while borrowed) and
    `moved_v` is `cv` retagged to `result` (`ret_t` the method's result type, for the errors; `fail(message)` the
    error leaving it, a code-value error by default)."""
    fail = fail or (lambda msg: ret_m(e, err_cve(e, loc(e), msg)))
    return [
        e.if_only(field("moved"), fail("owned value already moved")),
        e.let("owned", field("owned")),
        e.let("st", field("st")),
        e.let("id", field("id")),
        e.let("lvl", field("lvl")),
        *([_loans_release(e, e.v("owned"))] if ends_loans else []),
        _lvl_release(e, e.v("lvl"), e.v("st"), fail_result(e, ret_t)),
        e.let("__rd", root_drop_m(e, e.v("st"), "moved", ret_t)),
        e.let(
            "__moved",
            setter_set(
                e,
                field("setter"),
                _obinding(e, field("inner"), e.v("owned"), e.b(True), e.v("st"), e.v("id"), _lvl_none(e)),
                e.b(True),
            ),
        ),
        e.let("moved_v", retag_m(e, cv, result, ret_t)),
    ]


def _move_like(e, x, obj, desc, result, no, drop, ends_loans):
    self_type(
        e,
        x,
        obj,
        e.s(desc),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("r", in_(e, "ref")),
                    *_moving(
                        e,
                        lambda f: acc(e, xx(e), e.v("r"), "oref_m", f),
                        in_(e, "self"),
                        result,
                        cve_t(e),
                        ends_loans=ends_loans,
                    ),
                    (
                        e.ret(
                            ok_cve(
                                e,
                                staged_in(
                                    e,
                                    e.seq(e.let("__dropped", graft(e, e.v("moved_v")))),
                                ),
                            )
                        )
                        if drop
                        else e.ret(ok_cve(e, e.v("moved_v")))
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _oadopt(e, x):
    """`own`: the adopting type over an owned type. Casting an `under` value to `own` yields it as the owned value
    (the cast's result has the owned type, not `own`): the one way ownership is taken, and one that must be
    named. Casting an owned value (a temporary or a binding's `move()`) of another owned type whose under converts
    to this one's transfers the ownership (a handle downcast): no raw value appears. A binding's reference or a
    container's borrow is not adopted: the value already has an owner (`move()` it, or `forget()` it where
    ownership really leaves the tracked bindings)."""
    x.append(e.impl_interface(e.v("oadopt"), t(e, "oadopt_m"), p("owned", in_(e, "owned"))))
    self_type(
        e,
        x,
        "oadopt",
        e.cat(e.s("own "), ty_desc(e, in_(e, "owned"))),
        dispatch(e, [lv(e, "oadopt_m_id")], e.opt_none(e.mb.types_aspect())),
        body(
            e,
            e.if_only(
                has(e, xx(e), a(e, "source_type"), "owned_m"),
                ret_m(
                    e,
                    and_b(
                        e,
                        _loans_cover(e, _loans_of(e, a(e, "source_type")), _loans_of(e, in_(e, "owned"))),
                        type_can_cast_from(
                            e,
                            xx(e),
                            loc(e),
                            _under_of(e, in_(e, "owned")),
                            _under_of(e, a(e, "source_type")),
                        ),
                    ),
                ),
            ),
            e.ret(type_can_cast_from(e, xx(e), loc(e), _under_of(e, in_(e, "owned")), a(e, "source_type"))),
        ),
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                ret_m(e, err_cve(e, loc(e), "own: the value to own is missing")),
            ),
            e.let("st", cve_type(e, a(e, "cv"))),
            e.let(
                "src",
                e.if_else(
                    has(e, xx(e), e.v("st"), "owned_m"),
                    retag_m(e, a(e, "cv"), _under_of(e, e.v("st")), cve_t(e)),
                    a(e, "cv"),
                ),
            ),
            e.let(
                "v",
                unwrap_cve_m(
                    e,
                    cast_value(e, xx(e), loc(e), _under_of(e, in_(e, "owned")), e.v("src")),
                ),
            ),
            e.ret(ok_cve(e, retag_m(e, e.v("v"), in_(e, "owned"), cve_t(e)))),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "oadopt_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "owned"),
                        acc(e, xx(e), a(e, "other"), "oadopt_m", "owned"),
                    ),
                )
            ),
        ),
    )


# ---- what a library storing values of these types needs (the aggregate libraries) ----


def refuse_borrow_part(e, label, what, typ, fail):
    """Host statement in a module binding `destructor`: the stored field or element type `typ` (`what` names it, an
    expression) may not be a borrow type: a stored reference carries a lifetime level (lifetimes.set's `at`);
    `fail(msg)` leaves with the error."""
    return e.if_only(
        has_b(e, xx(e), typ, e.lower(e.fld(e.v("destructor"), "lb_m"))),
        fail(
            e.cat(
                e.s(label + ": "),
                what,
                e.s(" is "),
                ty_desc(e, typ),
                e.s(", a borrow type; a stored reference carries a lifetime level (lifetimes.set's at)"),
            )
        ),
    )


def floor_none(e):
    """The empty level floor (destructor's `floor_t`), in a module binding `destructor`."""
    return e.opt_none(e.lower(e.fld(e.v("destructor"), "floor_rec_t")))


def floor_join(e, acc, typ, ret_inner):
    """The level floor `acc` joined with the part type `typ`'s (destructor.floor_join), leaving the method on an
    error (`ret_inner` its result type; none: a throwing host function, the errors rethrown).
    """
    res = e.call(
        e.lower(e.fld(e.v("destructor"), "floor_join")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("acc", acc), p("type", typ)),
    )
    if ret_inner is None:
        return tm.must_ok(e, res)
    return unwrap_m(e, res, ret_inner)


def levels_dispatch(e):
    """The `extra_dispatch` entry of an aggregate handle type answering destructor's `levels_m` itself."""
    return (e.lower(e.fld(e.v("destructor"), "levels_m_id")), outer(e))


def levels_impl(e, x, obj):
    """Statement: the aggregate type `obj` implements destructor's `levels_m` with its `floor` field."""
    x.append(e.impl_interface(e.v(obj), e.fld(e.v("destructor"), "levels_m"), p("floor", in_(e, "floor"))))


def _owning(e, x):
    """`destructor.owning({inner, own})`: a const function yielding `{new}`, the owning constructor over the
    constructor type `inner` (a callable type whose call yields a raw value): `new(arg)` calls `inner` with `arg` and
    adopts the result into the owned type (`own` its adopting type), so a collection's `new` yields an owned value
    and nothing adopts at the call site."""
    def_empty_binding(e, x, "debinding", "owning constructor binding")
    def_iface(e, x, "oc_m", p("inner", e.mb.eval_value()), p("own", ty(e)))
    def_obj(
        e,
        x,
        "oc",
        "owning constructor",
        e.rec(p("inner", e.mb.eval_value()), p("own", ty(e))),
    )
    x.append(
        e.impl_interface(
            e.v("oc"),
            t(e, "oc_m"),
            p("inner", in_(e, "inner")),
            p("own", in_(e, "own")),
        )
    )
    self_type(
        e,
        x,
        "oc",
        e.cat(e.s("owning "), ty_desc(e, tm.wrap_type(e, in_(e, "inner")))),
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
                    has(e, xx(e), a(e, "other"), "oc_m"),
                    and_b(
                        e,
                        is_equal(
                            e,
                            xx(e),
                            tm.wrap_type(e, in_(e, "inner")),
                            tm.wrap_type(e, acc(e, xx(e), a(e, "other"), "oc_m", "inner")),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "own"),
                            acc(e, xx(e), a(e, "other"), "oc_m", "own"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("oc"), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, "debinding"))))
    x.append(
        e.impl_interface(
            e.v("oc"),
            e.eval_builtin("aspect_function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(
                                    e.call(
                                        e.lower(in_(e, "inner")),
                                        graft(e, a(e, "argument")),
                                    )
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "o",
                        unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "own"), e.v("r"))),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                unwrap_m(
                                    e,
                                    code_seq(
                                        e,
                                        cve_code(e, a(e, "function")),
                                        cve_code(e, e.v("o")),
                                    ),
                                    e.mb.types_cve(),
                                ),
                                cve_value(e, e.v("o")),
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _leveled_fn(e, x):
    """`destructor.leveled({type, set, level})`: `{type}`, the owned type `type` as a leveled owned type at `level`
    in the lifetime set `set` (constants): its bindings are live at that level from the moment they bind, so a
    reference to one is `L<level>`; it must sit above the floor of `type` (the highest level of a reference its
    values hold)."""
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "destructor.leveled: argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(
                e,
                err_cve(e, loc(e), "destructor.leveled: argument must be {type, set, level}"),
            ),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("value", cve_value(e, e.v("argv"))),
                ),
            ),
        ),
    ]

    # the type, the set and the level are each read before any failure leaves: the errors of all of them are the
    # call's
    def type_stmts(fail):
        return [
            *const_type_arg(e, "destructor.leveled", e.v("typecv"), "ot", fail),
            e.if_only(
                e.not_(has(e, xx(e), e.v("ot"), "owned_m")),
                fail(
                    e.cat(
                        e.s("destructor.leveled: type must be an owned type, not "),
                        ty_desc(e, e.v("ot")),
                    )
                ),
            ),
        ]

    # the set: a constant lifetime set value (a constant object: its data; anything else fails the reinterpretation)
    def set_stmts(fail):
        return [
            e.let(
                "svoc",
                tm.unwrap_or(
                    e,
                    e.call(
                        e.mb.reinterpret(),
                        e.tup(loc(e), cve_value(e, e.v("setcv")), voc_t(e)),
                    ),
                    fail,
                ),
            ),
            e.let(
                "ls",
                tm.unwrap_or(
                    e,
                    e.call(
                        e.mb.reinterpret(),
                        e.tup(loc(e), e.fld(e.v("svoc"), "data"), lv(e, "lset_t")),
                    ),
                    fail,
                ),
            ),
        ]

    def level_stmts(fail):
        return [
            e.if_only(
                e.not_(is_const(e, xx(e), cve_type(e, e.v("levelcv")))),
                fail("destructor.leveled: level must be a constant integer"),
            )
        ]

    parts += [
        tm.gather_let(e, "__lec"),
        tm.part_opt(e, "__lec", "ot", ty(e), field_stmts(e, "destructor.leveled", "type", type_stmts)),
        tm.part_opt(e, "__lec", "ls", lv(e, "lset_t"), field_stmts(e, "destructor.leveled", "set", set_stmts)),
        tm.part_opt(e, "__lec", "levelcv", cve_t(e), field_stmts(e, "destructor.leveled", "level", level_stmts)),
        tm.fail_gathered(e, "__lec", tm.fail_ret(e)),
        tm.part_value(e, "ot"),
        tm.part_value(e, "ls"),
        tm.part_value(e, "levelcv"),
    ]
    parts.append(
        e.let(
            "ld",
            e.call(
                e.eval_builtin("const_numeric_to_double"),
                e.rec(p("xx", xx(e)), p("value", cve_value(e, e.v("levelcv")))),
            ),
        )
    )
    parts.append(e.let("ll", e.call_m(e.v("ld"), "trunc", int_t(e))))
    parts.append(e.let("olev_new", e.lower(e.fld(e.v("olev"), "new"))))
    parts.append(
        e.let(
            "fl",
            unwrap_cve_m(
                e,
                hf_rec(
                    e,
                    "c_floor_join",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("acc", e.opt_none(lv(e, "floor_rec_t"))),
                    p("type", _under_of(e, e.v("ot"))),
                ),
            ),
        )
    )
    parts.append(
        e.if_only(
            and_b(
                e,
                e.fld(e.v("fl"), "is_some"),
                or_b(
                    e,
                    e.not_(same_set(e, e.fld(e.fld(e.v("fl"), "value"), "set"), e.v("ls"))),
                    e.not_(e.mb.operator_gt(e.v("ll"), e.fld(e.fld(e.v("fl"), "value"), "level"))),
                ),
            ),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("destructor.leveled: level "),
                        to_str(e, e.v("ll")),
                        e.s(" of set "),
                        e.call_m(e.v("ls"), "name", e.tup()),
                        e.s(" is not above the level "),
                        to_str(e, e.fld(e.fld(e.v("fl"), "value"), "level")),
                        e.s(" of set "),
                        e.call_m(e.fld(e.fld(e.v("fl"), "value"), "set"), "name", e.tup()),
                        e.s(" of a reference the values hold"),
                    ),
                ),
            ),
        )
    )
    parts.append(
        e.let(
            "__lt",
            e.mb.as_(
                e.call(
                    e.v("olev_new"),
                    e.rec(
                        p("inner", e.v("ot")),
                        p("set", e.v("ls")),
                        p("level", e.v("ll")),
                    ),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(tm.const_result(e, ("type", e.v("__lt"))))
    const_fn(
        e,
        x,
        "leveled_b",
        "destructor.leveled",
        body(e, *parts),
        result=("rec", [("type", "type")]),
        arg=("rec", [("type", "type"), ("set", "voc"), ("level", "int")]),
    )


def _derive_fns(e, x):
    """`destructor.adopt(T)`: `T`'s adopting type `own` (the one `destructor.type` returned beside it; any two are
    the same type when their owned types are), for a container that stores elements as `under` and hands them out as
    borrows or back as owned values. A caller finds `under` through the exported `owned_m` interface.
    """
    fn_def(e, x, TARGET, "c_adopt", ty(e), ty(e))
    fn_impl(e, x, "c_adopt", body(e, e.ret(mk(e, "oadopt", p("owned", e.v("arg"))))))
    # `destructor.owning_of({own, new})`: a host function yielding the owning constructor (its lowering wrapper)
    # over the constructor `new` (a lowering wrapper whose function value yields a raw value) for an existing
    # adopting type `own`: its function value calls `new` and adopts the result, so a constructor yields an owned
    # value.
    fn_def(
        e,
        x,
        TARGET,
        "c_owning_of",
        e.rec(p("own", ty(e)), p("new", e.mb.eval_value())),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_owning_of",
        body(
            e,
            e.ret(
                lower_wrap(
                    e,
                    mk(
                        e,
                        "oc",
                        p("inner", e.fld(e.v("arg"), "new")),
                        p("own", e.fld(e.v("arg"), "own")),
                    ),
                )
            ),
        ),
    )
    # `destructor.owned_of({xx, loc, under, destroy})`: a host function (callable from host code with a context)
    # yielding `{type, own, ref, mut}` for a runtime type `under` and a destroy dependency (its callable type, kept as
    # its function value); for a library making owned types in its own host body, where `destructor.type` (a const
    # function
    # whose result belongs to the caller's stage) cannot serve.
    fn_def(
        e,
        x,
        TARGET,
        "c_owned_of",
        e.rec(
            p("xx", e.types_expr_context()),
            p("loc", e.types_loc()),
            p("under", ty(e)),
            p("destroy", e.mb.types_expr()),
            p("elems", e.list_type(ty(e))),
        ),
        e.rec(p("type", ty(e)), p("own", ty(e)), p("ref", ty(e)), p("mut", ty(e))),
    )
    fn_impl(
        e,
        x,
        "c_owned_of",
        body(
            e,
            e.let(
                "__ot",
                e.mb.as_(
                    mk(
                        e,
                        "owned",
                        p("under", e.fld(e.v("arg"), "under")),
                        p("destroy", e.fld(e.v("arg"), "destroy")),
                        p("local", e.b(False)),
                        p("loans", e.list_new(lv(e, "loan_t"))),
                        p("send", e.b(False)),
                        p("sync", e.b(False)),
                        p("elems", e.fld(e.v("arg"), "elems")),
                    ),
                    e.mb.eval_type(),
                ),
            ),
            e.ret(
                e.rec(
                    p("type", e.v("__ot")),
                    p(
                        "own",
                        e.mb.as_(mk(e, "oadopt", p("owned", e.v("__ot"))), e.mb.eval_type()),
                    ),
                    p(
                        "ref",
                        hf_rec(
                            e,
                            "c_ref",
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            p("type", e.v("__ot")),
                        ),
                    ),
                    p(
                        "mut",
                        hf_rec(
                            e,
                            "c_mut",
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            p("type", e.v("__ot")),
                        ),
                    ),
                )
            ),
        ),
    )


def _ctor_fns(e, x):
    """`destructor.type({under, destroy})`: `{type, own, ref, mut}` for the plain type `under` and the staged body
    `destroy`, run where a value is destroyed with `self` bound to the under value. `destructor.type_thread({under,
    destroy, send, sync})` is the same owned type declaring its thread answers (values.atz's `send_i`/`sync_i`:
    whether a value may move to another thread, whether it may be shared between threads): the declaration is the
    library author's assertion about what the under holds and the destroy does (as an unsafe impl is), checked by
    nothing here. `h_type_elems`/`h_owning_elems` (`c_type_elems`, `c_owning_elems`: `{under, destroy[, new],
    elems}`) derive the answers from the element types `elems` the value holds (a container's): the value moves
    (is shared) when every element may, never when `elems` is empty. The other constructors declare nothing: false. `destructor.owning({under,
    destroy, new})` yields `new` too: the owning constructor over the constructor type `new` (whose call yields a raw
    `under` value), adopting what it yields, so a collection's `new` yields an owned value. `c_local(T)` is
    `destructor.local`'s: the owned local over the plain type `T` (one that does not drop, checked by
    `destructor.local`), whose destroy does nothing and whose references read as a copy of the value; its `ref` and
    `mut` are the plain borrow types over `T`.
    """
    for name, with_new, local, thread, elems in [
        ("c_type", False, False, False, False),
        ("c_type_thread", False, False, True, False),
        ("c_type_elems", False, False, False, True),
        ("c_owning", True, False, False, False),
        ("c_owning_elems", True, False, False, True),
        ("c_local", False, True, False, False),
    ]:
        send = a(e, "send") if thread else e.b(False)
        sync = a(e, "sync") if thread else e.b(False)
        elem_types = a(e, "elems") if elems else e.list_new(ty(e))
        if local:
            arg_t = ty(e)
            under = e.v("arg")
            destroy = e.stage(e.tup())
        else:
            arg_t = e.rec(
                p("under", ty(e)),
                p("destroy", e.mb.types_expr()),
                *([p("new", e.mb.eval_value())] if with_new else []),
                *([p("send", bool_t(e)), p("sync", bool_t(e))] if thread else []),
                *([p("elems", e.list_type(ty(e)))] if elems else []),
            )
            under = a(e, "under")
            destroy = a(e, "destroy")
        ret = [p(f, ty(e)) for f in ["type", "own", "ref", "mut"]] + ([p("new", e.mb.eval_value())] if with_new else [])
        fn_def(e, x, TARGET, name, arg_t, e.rec(*ret))
        fn_impl(
            e,
            x,
            name,
            body(
                e,
                e.let(
                    "__ot",
                    e.mb.as_(
                        mk(
                            e,
                            "owned",
                            p("under", under),
                            p("destroy", destroy),
                            p("local", e.b(local)),
                            p("loans", e.list_new(lv(e, "loan_t"))),
                            p("send", send),
                            p("sync", sync),
                            p("elems", elem_types),
                        ),
                        e.mb.eval_type(),
                    ),
                ),
                e.let(
                    "__own",
                    e.mb.as_(mk(e, "oadopt", p("owned", e.v("__ot"))), e.mb.eval_type()),
                ),
                e.ret(
                    e.rec(
                        p("type", e.v("__ot")),
                        p("own", e.v("__own")),
                        *[
                            p(
                                kname,
                                lb(
                                    e,
                                    bk(e, kind == "mut"),
                                    under,
                                    # an owned local's are the plain borrow types over its under (`lifetimes.ref(T)`
                                    # / `mut(T)`): nothing drops, so assigning through one destroys nothing
                                    e.opt_none(ty(e)) if local else e.opt_some(ty(e), e.v("__ot")),
                                    e.b(True),
                                    no_origin(e),
                                    empty_path(e),
                                    e.opt_none(int_t(e)),
                                ),
                            )
                            for kname, kind in [("ref", "ref"), ("mut", "mut")]
                        ],
                        *(
                            [
                                p(
                                    "new",
                                    lower_wrap(
                                        e,
                                        mk(
                                            e,
                                            "oc",
                                            p("inner", a(e, "new")),
                                            p("own", e.v("__own")),
                                        ),
                                    ),
                                )
                            ]
                            if with_new
                            else []
                        ),
                    )
                ),
            ),
        )


def _octor(e, x):
    """`destructor.type` and `destructor.owning` as const functions over `c_type`/`c_owning`: constants in (the under
    type, the staged destroy body, the constructor's lowering wrapper), constants out.
    """
    tm.const_factory(
        e,
        x,
        "octor_b",
        "destructor.type",
        e.v("c_type"),
        ("rec", [("under", "type"), ("destroy", "expr")]),
        result=tm.owner_result(("own", "type")),
    )
    tm.const_factory(
        e,
        x,
        "type_thread_b",
        "destructor.type_thread",
        e.v("c_type_thread"),
        ("rec", [("under", "type"), ("destroy", "expr"), ("send", "bool"), ("sync", "bool")]),
        result=tm.owner_result(("own", "type")),
    )
    tm.const_factory(
        e,
        x,
        "owning_b",
        "destructor.owning",
        e.v("c_owning"),
        ("rec", [("under", "type"), ("destroy", "expr"), ("new", "wrapper")]),
        result=tm.owner_result(("own", "type"), ("new", "wrapper")),
    )
    tm.const_factory(
        e,
        x,
        "local_b",
        "destructor.local",
        e.v("c_local"),
        "type",
        result=tm.owner_result(("own", "type")),
        check=lambda arg: [
            e.if_only(
                has_b(e, xx(e), arg, drop_i(e)),
                tm.fail_ret(e)(
                    e.cat(
                        e.s("destructor.local: "),
                        ty_desc(e, arg),
                        e.s(" drops: a value that drops is owned through its own owned type, not a local"),
                    )
                ),
            )
        ],
    )


def _owner_parts(e, x):
    """`destructor.owner_parts(T)`, for an owned type `T` (any library's: a vec, a record, an iface value): `{own,
    raw}`, its adopting type and its under type. Sys layers only: a sys layer parking an owned value's under in
    memory the tracker does not see (a C library's slot) and adopting it back."""
    label = "destructor.owner_parts"
    const_fn(
        e,
        x,
        "owner_parts_b",
        label,
        body(
            e,
            *tm.const_type_arg(e, label, a(e, "argument"), "ot"),
            e.if_only(
                e.not_(has(e, xx(e), e.v("ot"), "owned_m")),
                ret_m(e, err_cve(e, loc(e), e.cat(e.s(label + ": not an owned type: "), ty_desc(e, e.v("ot"))))),
            ),
            tm.const_result(
                e,
                ("own", e.mb.as_(mk(e, "oadopt", p("owned", e.v("ot"))), e.mb.eval_type())),
                ("raw", _under_of(e, e.v("ot"))),
            ),
        ),
        result=("rec", [("own", "type"), ("raw", "type")]),
        arg="type",
    )


def module(e, variant="public"):
    if variant == "public":
        return [
            e.let("sys", e.import_local("destructor_sys", FILE_SYS)),
            e.ret(e.rec(*[p(n, e.fld(e.v("sys"), n)) for n in PUBLIC_EXPORTS])),
        ]
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE_SYS)))
    # the key of the sys-only `forget` field of an owned binding's reference
    x.append(e.let("forget_key", fresh_unique(e)))
    # The borrow machinery is lifetimes.atz's: its tracker, hooks, borrow objects and interfaces are bound here under
    # the names the shared builders (borrows.py) use.
    bind_exports(e, x, e.v("lifetimes"))
    for n in ["ref", "mut", "at_view"]:
        x.append(e.let("c_" + n, e.fld(e.v("lifetimes"), n)))
    # The lifetime levels (lifetimes.atz's sets): the level type interface `lat_m`, the set type, a binding's level
    # (`lvl`: a record per set it has a level in: set, level and the borrows of itself the level holds) and an
    # aggregate's floor (the
    # highest level of a reference inside it: a holder of the aggregate must sit above it).
    x.append(e.let("lat_m", e.rec(p("type", e.fld(e.v("lifetimes"), "level_m")))))
    x.append(e.let("lat_m_id", e.fld(e.v("lifetimes"), "level_m_id")))
    x.append(e.let("lset_t", e.fld(e.v("lifetimes"), "set_t")))
    x.append(
        e.let(
            "lvl_rec_t",
            e.rec(p("set", e.v("lset_t")), p("level", int_t(e)), p("held", e.list_type(int_t(e)))),
        )
    )
    x.append(e.let("lvl_t", e.list_type(e.v("lvl_rec_t"))))
    # one level a binding holds, as lifetimes' `holder_m` lists them
    x.append(e.let("lvlh_t", e.rec(p("set", e.v("lset_t")), p("level", int_t(e)))))
    x.append(e.let("floor_rec_t", e.rec(p("set", e.v("lset_t")), p("level", int_t(e)))))
    # A loan an owned value holds (lifetimes' `loans_m`: a `lifetimes.call_of` result's on its borrowed arguments).
    x.append(e.let("loan_t", loan_t(e, module=True)))
    x.append(e.let("floor_t", e.call(e.mb.types_option(), e.v("floor_rec_t"))))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(e, x, "owned_m", p("under", ty(e)), p("destroy", e.mb.types_expr()), p("local", bool_t(e)))
    def_iface(
        e,
        x,
        "leveled_m",
        p("inner", ty(e)),
        p("set", e.v("lset_t")),
        p("level", int_t(e)),
    )
    def_iface(e, x, "levels_m", p("floor", e.v("floor_t")))
    gen_id = [p("st", rstate_t(e, module=True)), p("id", int_t(e)), p("lvl", e.v("lvl_t"))]
    def_iface(
        e,
        x,
        "oref_m",
        p("owned", ty(e)),
        p("inner", binding_t(e)),
        p("setter", setter_t(e)),
        p("moved", bool_t(e)),
        *gen_id,
    )
    def_obj(
        e,
        x,
        "owned",
        "owned type",
        e.rec(
            p("under", ty(e)),
            p("destroy", e.mb.types_expr()),
            p("local", bool_t(e)),
            p("loans", e.list_type(e.v("loan_t"))),
            p("send", bool_t(e)),
            p("sync", bool_t(e)),
            p("elems", e.list_type(ty(e))),
        ),
    )
    def_obj(
        e,
        x,
        "olev",
        "leveled owned type",
        e.rec(p("inner", ty(e)), p("set", e.v("lset_t")), p("level", int_t(e))),
    )
    def_obj(
        e,
        x,
        "obinding",
        "owned binding",
        e.rec(p("inner", binding_t(e)), p("owned", ty(e)), p("moved", bool_t(e)), *gen_id),
    )
    def_obj(
        e,
        x,
        "osetter",
        "owned binding setter",
        e.rec(p("setter", setter_t(e)), p("owned", ty(e)), p("moved", bool_t(e)), *gen_id),
    )
    def_obj(
        e,
        x,
        "oref",
        "owned reference type",
        e.rec(
            p("owned", ty(e)),
            p("inner", binding_t(e)),
            p("setter", setter_t(e)),
            p("moved", bool_t(e)),
            *gen_id,
        ),
    )
    def_obj(e, x, "omove", "owned move", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    def_obj(e, x, "oforget", "owned forget", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    def_obj(e, x, "odrop", "owned drop", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    for f, ft in [
        ("inner", binding_t(e)),
        ("moved", bool_t(e)),
        ("st", rstate_t(e, module=True)),
        ("id", int_t(e)),
        ("lvl", e.v("lvl_t")),
        ("owned", ty(e)),
    ]:
        x.append(
            e.method_impl(e.v("obinding"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f)))
        )
    _host_fns(e, x)
    _floor_join_fn(e, x)
    _loans_fns(e, x)
    def_iface(e, x, "oadopt_m", p("owned", ty(e)))
    def_obj(e, x, "oadopt", "owned adopt", e.rec(p("owned", ty(e))))
    _owned(e, x)
    _olev(e, x)
    _obinding_impl(e, x)
    _oref(e, x)
    _oadopt(e, x)
    _owning(e, x)
    _derive_fns(e, x)
    _leveled_fn(e, x)
    _ctor_fns(e, x)
    _octor(e, x)
    _owner_parts(e, x)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("type", e.fld(e.v("octor_b"), "func")),
                p("type_thread", e.fld(e.v("type_thread_b"), "func")),
                p("h_type_thread", e.v("c_type_thread")),
                p("h_type_elems", e.v("c_type_elems")),
                p("h_owning_elems", e.v("c_owning_elems")),
                p("local", e.fld(e.v("local_b"), "func")),
                p("ref", e.v("c_ref")),
                p("mut", e.v("c_mut")),
                p("adopt", e.v("c_adopt")),
                p("owned_of", e.v("c_owned_of")),
                p("h_type", e.v("c_type")),
                p("h_owning", e.v("c_owning")),
                p("owning_of", e.v("c_owning_of")),
                p("owning", e.fld(e.v("owning_b"), "func")),
                p("owner_parts", e.fld(e.v("owner_parts_b"), "func")),
                p("owned_m", t(e, "owned_m")),
                p("owner_m", t(e, "owner_m")),
                p("owner_m_id", e.v("owner_m_id")),
                p("oref_m", t(e, "oref_m")),
                p("leveled", e.fld(e.v("leveled_b"), "func")),
                p("lb_m", t(e, "lb_m")),
                p("lat_m", t(e, "lat_m")),
                p("levels_m", t(e, "levels_m")),
                p("levels_m_id", e.v("levels_m_id")),
                p("floor_t", e.v("floor_t")),
                p("floor_rec_t", e.v("floor_rec_t")),
                p("floor_join", e.v("c_floor_join")),
                p("raw_key", e.v("raw_key")),
                p("forget_key", e.v("forget_key")),
            )
        )
    )

    return x
