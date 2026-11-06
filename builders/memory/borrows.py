"""Builders of lifetimes.atz's borrow checking (built into that module by `lifetimes.py`): the borrow types and
the tracked values reached through them.

A borrow type (`lborrow`: `lifetimes.ref(T)` / `lifetimes.mut(T)`, kind `ref` or `mut`, values.atz's `bkind_t`) is a reference to a
value of type `under`; when `T` is an owner type (`owner_m`: a type over an `under` it owns, destructor.atz's owned
types) the reference reads as the under and `owned` names the owner type (assigning through the reference is the
owner type's assignment). Every binding of a borrow is a root in the tracker (the module's `tracker` set); a
reference loaded from a root, and everything reached from it through fields (`delegate_field`), element accessors
and methods (`lmeth`, kinds from values.atz's `mkind_i`) and `match` (`lunion`), carries the root, its generation
and the path down from it, and holds a reservation of its place while it is a value (`h_wrap`, `h_use`). A reference
to an owned thing refuses to convert to its plain under (the plain value could outlive the borrow); only a host
import's argument gets it, through values.atz's `plain_i`, and an explicit `.raw()` call (`braw`). The hooks
`h_use`, `h_wrap`, `h_cat` and the helpers here that build calls to them are shared with destructor.atz, which binds
the same names from this module's exports for its owned root references."""

from ..eco_mb import p
from ..target_mb import (
    must_v,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    call_result,
    cast_to_panic,
    cast_value,
    code_none,
    code_t,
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
    fn_def,
    fn_impl,
    fn_throws,
    has,
    has_b,
    hf_rec,
    in_,
    int_t,
    is_equal,
    is_target_code,
    loc,
    lookup,
    lookup_v,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    str_,
    self_type,
    t,
    try_er,
    ty,
    ty_desc,
    type_aspect,
    type_can_convert,
    unwrap_cve_m,
    unwrap_m,
    xx,
)

TARGET = "lifetimes"


def binding_t(e):
    return e.mb.eval_binding()


def setter_t(e):
    return e.mb.builtin("eval", "binding_setter")


def must(e, res):
    """Unwraps an eresult inside a host function, rethrowing its errors."""
    return e.match_of(
        res, "__r", None, p("ok", e.v("__r")), p("errs", e.mb.throw_(e.v("__r")))
    )


def rec_xl(e, *fields):
    return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)


def retag(e, cv, type_):
    """The runtime value of `cv` viewed as `type_` (values.atz's `retag_value`; throws for a constant)."""
    return e.call(
        e.lower(e.fld(e.v("values"), "retag_value")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv), p("type", type_)),
    )


def retag_v(e, cv, type_):
    """Retags where no error channel exists (binding use); a failure here is a bug upstream of the binding, reported
    as the compile errors it is."""
    return must_v(e, try_er(e, retag(e, cv, type_), cve_t(e)))


def under_bind(e, label, under, br_t, between=()):
    """Statements opening a wrapping type's `bind`: `ub` the under type `under`'s bind aspect (an error, as
    `label`, without one), `between` (statements before the value is handed down), `v` the value retagged to the
    under type and `r` the under's bind result."""
    return [
        e.let("ub", lookup(e, xx(e), under, e.mb.eval_aspect_bind())),
        e.if_only(
            e.not_(e.fld(e.v("ub"), "is_some")),
            ret_m(
                e,
                e.eresult_err(
                    br_t,
                    loc(e),
                    e.cat(
                        e.s(label + ": "), ty_desc(e, under), e.s(" cannot be bound")
                    ),
                ),
            ),
        ),
        *between,
        e.let("v", retag_m(e, a(e, "cv"), under, br_t)),
        e.let(
            "r",
            unwrap_m(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_bind(),
                    "bind",
                    e.fld(e.v("ub"), "value"),
                    rec_xl(e, p("cv", e.v("v"))),
                ),
                br_t,
            ),
        ),
    ]


def under_initial_bind(e, label, under, slot):
    """Statements opening a wrapping type's `initial_bind`: `ui` the under type's initial-bind aspect (an error
    without one) and `r` its binding over `slot` (the parameter slot expression)."""
    return [
        e.let("ui", lookup(e, xx(e), under, e.mb.eval_aspect_initial_bind())),
        e.if_only(
            e.not_(e.fld(e.v("ui"), "is_some")),
            ret_m(
                e,
                e.eresult_err(
                    binding_t(e),
                    loc(e),
                    e.cat(
                        e.s(label + ": "),
                        ty_desc(e, under),
                        e.s(" cannot be a parameter"),
                    ),
                ),
            ),
        ),
        e.let(
            "r",
            unwrap_m(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_initial_bind(),
                    "initial_bind",
                    e.fld(e.v("ui"), "value"),
                    rec_xl(e, p("slot", slot)),
                ),
                binding_t(e),
            ),
        ),
    ]


def slot_retagged(e, under):
    """The parameter slot viewed as one of the under type `under` (values.atz's `retag_slot`), as `bind` retags the
    value."""
    return bim(
        e,
        e.lower(e.fld(e.v("values"), "retag_slot")),
        "retag_slot",
        e.call(
            e.mb.must_reinterpret(),
            e.tup(a(e, "slot"), e.lower(e.fld(e.v("values"), "retag_slot"))),
        ),
        under,
    )


def bind_wrapping(e, x, obj, label, under, make_binding, slot=None, pre=()):
    """`bind` and `initial_bind` of the wrapping type `obj` over the type `under` (an expression over the type's
    fields): the under type's binding, wrapped by `make_binding(inner, ret_t)` (`ret_t` the method's result type);
    `slot` is the parameter slot handed down (the type's own by default), `pre` statements run after the under's
    binding, before the wrap, in both."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *under_bind(e, label, under, br_t),
                    *pre,
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p(
                                        "binding",
                                        make_binding(e.fld(e.v("r"), "binding"), br_t),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    *under_initial_bind(
                        e, label, under, a(e, "slot") if slot is None else slot
                    ),
                    *pre,
                    e.ret(
                        e.eresult_ok(binding_t(e), make_binding(e.v("r"), binding_t(e)))
                    ),
                ),
            ),
        )
    )


def retag_m(e, cv, type_, ret_inner):
    return unwrap_m(e, try_er(e, retag(e, cv, type_), cve_t(e)), ret_inner)


def cat_m(e, first, second, ret_inner):
    return unwrap_m(
        e,
        try_er(
            e,
            hf_rec(
                e,
                "h_cat",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("first", first),
                p("second", second),
            ),
            code_t(e),
        ),
        ret_inner,
    )


def setter_set(e, setter, binding, drop_modified):
    return bim(
        e,
        setter_t(e),
        "set",
        setter,
        rec_xl(e, p("new_binding", binding), p("drop_modified", drop_modified)),
    )


def binding_use(e, binding, setter, code):
    return bim(
        e, binding_t(e), "use", binding, rec_xl(e, p("setter", setter), p("code", code))
    )


def consumed(e):
    return e.call(e.mb.eval_binding_setter_consumed(), e.tup())


def drop_value(e, cv):
    return e.call(e.mb.eval_drop_value(), rec_xl(e, p("cv", cv)))


def const_str(e, cv):
    return bim(
        e,
        e.mb.eval_aspect_string_const(),
        "get",
        lookup_v(e, xx(e), cve_type(e, cv), e.mb.eval_aspect_string_const()),
        cve_value(e, cv),
    )


def dispatch(e, own_ids, fallback):
    branches = []
    for id_ in own_ids:
        branches.append(
            (e.eq(a(e, "key"), id_), e.opt_some(e.mb.types_aspect(), outer(e)))
        )
    return e.mb.if_of(branches, fallback)


def tr(e):
    """The borrow tracker: the module's lifetimes set."""
    return e.lower(e.v("tracker"))


def _mkind_t(e):
    return e.lower(e.fld(e.v("values"), "mkind_i"))


def deref_t_v(e):
    return e.v("deref_t")


def path_t(e):
    return e.list_type(str_(e))


def _path_add(e, path, key):
    """A new path: `path` with `key` appended."""
    return e.seq(
        e.let("__np", e.list_new(str_(e))),
        e.foreach(path, "__pc", e.push(e.v("__np"), e.v("__pc"))),
        e.push(e.v("__np"), key),
        e.ret(e.v("__np")),
    )


def bkind_t(e):
    """The borrow kind type (values.atz), at module level."""
    return e.fld(e.v("values"), "bkind_t")


def bk(e, mut):
    """A borrow kind value (in a host body): `bk_mut` or `bk_ref`."""
    return e.call(e.lower(e.fld(e.v("values"), "bk_mut" if mut else "bk_ref")), e.rec())


def is_mut(e, kind):
    """Whether the borrow kind `kind` is the mutable one."""
    return e.match_of(
        kind,
        "__k",
        None,
        p("mut", e.mb.as_(e.b(True), bool_t(e))),
        p("ref", e.mb.as_(e.b(False), bool_t(e))),
    )


def kind_eq(e, k1, k2):
    return e.eq(is_mut(e, k1), is_mut(e, k2))


def kind_min(e, k1, k2):
    """The weaker of two borrow kinds: mutable only when both are."""
    return e.if_else(and_b(e, is_mut(e, k1), is_mut(e, k2)), k1, bk(e, False))


def kind_above(e, asked, given):
    """Whether the kind `asked` wants more than the kind `given` allows (a mutable borrow of a shared reference)."""
    return and_b(e, is_mut(e, asked), e.not_(is_mut(e, given)))


def ms_is(e, mself, tag):
    """Whether the method self kind `mself` is the variant `tag` (`shared`, `mut`, `inherit`)."""
    return e.match_of(
        mself,
        "__m",
        e.mb.as_(e.b(False), bool_t(e)),
        p(tag, e.mb.as_(e.b(True), bool_t(e))),
    )


def mr_is_borrow(e, mresult):
    return e.match_of(
        mresult,
        "__r",
        None,
        p("borrow", e.mb.as_(e.b(True), bool_t(e))),
        p("value", e.mb.as_(e.b(False), bool_t(e))),
    )


def lb(e, kind, under, owned, declared, origin, path, held):
    return e.mb.as_(
        mk(
            e,
            "lborrow",
            p("kind", kind),
            p("under", under),
            p("owned", owned),
            p("declared", declared),
            p("origin", origin),
            p("path", path),
            p("held", held),
        ),
        e.mb.eval_type(),
    )


def _reserve(e, gen, root, path):
    """Expression: a new reservation (a shared borrow registered unchecked) of `path` of `root` in `gen`; its id."""
    return e.call_m(
        tr(e),
        "reserve",
        e.rec(
            p("gen", gen),
            p("root", root),
            p("path", path),
            p("id", e.call_m(tr(e), "next_id", e.tup())),
        ),
    )


def opt_int_t(e):
    """The type of an optional id: a reservation a reference holds (none for no reservation), a level assigned."""
    return e.call(e.mb.types_option(), int_t(e))


def origin_t(e):
    """A reference's provenance: its root binding and the generation it was made in."""
    return e.rec(p("root", int_t(e)), p("gen", int_t(e)))


def opt_origin_t(e):
    """The type of a reference's provenance: none for a reference nothing checks against."""
    return e.call(e.mb.types_option(), origin_t(e))


def origin_of(e, root, gen):
    return e.opt_some(origin_t(e), e.rec(p("root", root), p("gen", gen)))


def no_origin(e):
    return e.opt_none(origin_t(e))


def has_origin(e, origin):
    return e.fld(origin, "is_some")


def origin_root(e, origin):
    return e.fld(e.fld(origin, "value"), "root")


def origin_gen(e, origin):
    return e.fld(e.fld(origin, "value"), "gen")


def opt_ty_t(e):
    """The type of an optional type: a reference's owned type, when its referent is an owned thing."""
    return e.call(e.mb.types_option(), ty(e))


def has_owned(e, owned):
    return e.fld(owned, "is_some")


def _unreserve(e, origin, held):
    """Statement: reservation `held` of the reference with provenance `origin` ends (nothing when `held` is none: no
    reservation)."""
    return e.if_only(
        e.fld(held, "is_some"),
        e.seq(
            e.let(
                "__rel",
                e.call_m(
                    tr(e),
                    "unreserve",
                    e.rec(
                        p("root", origin_root(e, origin)), p("id", e.fld(held, "value"))
                    ),
                ),
            )
        ),
    )


def lb_acc(e, typ, field):
    return acc(e, xx(e), typ, "lb_m", field)


def is_lb_over(e, under_, dest):
    """Whether `dest` is a borrow type over `under_` or over a type it converts to (an upcast)."""
    return and_b(
        e,
        is_lb(e, dest),
        or_b(
            e,
            is_equal(e, xx(e), under_, lb_acc(e, dest, "under")),
            type_can_convert(e, xx(e), loc(e), under_, lb_acc(e, dest, "under")),
        ),
    )


def _is_runtime(e, cv):
    """Whether the value of `cv` is a runtime value (one a reference can be retagged over), not a constant
    (values.atz's `is_runtime_value`)."""
    return e.call(
        e.lower(e.fld(e.v("values"), "is_runtime_value")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv)),
    )


def key_text(e, keycv):
    """A field key as a path component: its text for a constant string, else `*` (an index)."""
    return e.if_else(
        has_b(e, xx(e), cve_type(e, keycv), e.mb.eval_aspect_string_const()),
        const_str(e, keycv),
        e.dstr("*"),
    )


def use_m(e, origin, path, kind, held, ret_inner):
    """Statement value: the borrow check of a temporary `kind` use (h_use) by the holder of reservation `held` (an
    option), leaving the method on an error."""
    return unwrap_m(
        e,
        try_er(
            e,
            hf_rec(
                e,
                "h_use",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("origin", origin),
                p("path", path),
                p("kind", kind),
                p("held", held),
            ),
            e.mb.types_int_box(),
        ),
        ret_inner,
    )


def wrap_m(e, r, cap, origin, path, key, held, ret_inner):
    return unwrap_m(
        e,
        try_er(
            e,
            hf_rec(
                e,
                "h_wrap",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("r", r),
                p("cap", cap),
                p("origin", origin),
                p("path", path),
                p("key", key),
                p("held", held),
            ),
            cve_t(e),
        ),
        ret_inner,
    )


def root_drop_m(e, gen, id_, what, ret_inner):
    """Statement value: the tracker's check that root binding `id_` may be dropped, moved or reassigned (`what`)."""
    return unwrap_m(
        e,
        e.call_m(
            tr(e),
            "root_drop",
            e.rec(
                p("loc", loc(e)),
                p("gen", gen),
                p("root", id_),
                p("id", id_),
                p("what", e.s(what)),
            ),
        ),
        ret_inner,
    )


def plain_refused(e, owned, under):
    """The error text for a reference to an owned thing converted to its plain under type."""
    return e.cat(
        e.s("borrow: a reference to "),
        ty_desc(e, owned),
        e.s(" cannot become a plain "),
        ty_desc(e, under),
        e.s(
            " (the plain value could outlive the borrow): declare a ref or mut of the owned type there, or move() or"
        ),
        e.s(" forget() the owner"),
    )


def empty_path(e):
    return e.list_new(str_(e))


def raw_method(e, under, self_cv, origin, path, held):
    """The `raw()` method value of a reference to an owned thing (`braw` over the reference's provenance)."""
    return cv_of(
        e,
        code_none(e, loc(e)),
        e.call(
            e.eval_builtin("value_empty"),
            mk(
                e,
                "braw",
                p("under", under),
                p("self", self_cv),
                p("origin", origin),
                p("path", path),
                p("held", held),
            ),
        ),
    )


def _braw(e, x):
    """`braw`: the `raw()` method of a reference to an owned thing. Its call is a shared use of the referent that
    yields the plain under value, unchecked from there on (nothing relates it to the owner any more): for a record
    field, a closure capture or a global typed as the raw pointer, whose holder keeps the owner alive while it is
    used. Besides a host import's argument it is the one way a reference becomes plain, so `raw` finds every
    such place."""
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "braw",
        e.cat(e.s("raw of "), ty_desc(e, in_(e, "under"))),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    x.append(
        e.impl_interface(
            e.v("braw"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "__u",
                        use_m(
                            e,
                            in_(e, "origin"),
                            in_(e, "path"),
                            bk(e, False),
                            in_(e, "held"),
                            cve_t(e),
                        ),
                    ),
                    _unreserve(e, in_(e, "origin"), in_(e, "held")),
                    e.ret(
                        ok_cve(e, retag_m(e, in_(e, "self"), in_(e, "under"), cve_t(e)))
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def delegate_field(e, x, obj, under, under_x, missing, wrap=None, prelude=()):
    """The field aspect of a wrapper or reference type `obj` over its under type: the `prelude` statements first
    (keys the type answers itself, each ending the method with a return), then the under type's field over the
    retagged value, the result through `wrap` (a reference gives it its provenance); `type_opt` and `keys` are the
    under's. `under()` / `under_x(xx)` name the under type (`keys` receives the context alone); `missing` is the
    error when the under has no fields."""

    def result(r):
        return wrap(r) if wrap else r

    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    *prelude,
                    e.let("uf", lookup(e, xx(e), under(), asp_iface(e, "field"))),
                    e.if_only(
                        e.not_(e.fld(e.v("uf"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), missing)),
                    ),
                    e.let("v", retag_m(e, a(e, "value"), under(), cve_t(e))),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "field"),
                                "field",
                                e.fld(e.v("uf"), "value"),
                                rec_xl(e, p("value", e.v("v")), p("key", a(e, "key"))),
                            ),
                        ),
                    ),
                    e.ret(ok_cve(e, result(e.v("r")))),
                ),
            ),
            p(
                "type_opt",
                body(
                    e,
                    e.let("uf", lookup(e, xx(e), under(), asp_iface(e, "field"))),
                    e.if_only(
                        e.not_(e.fld(e.v("uf"), "is_some")),
                        ret_m(e, e.option_type_lowered_none()),
                    ),
                    e.ret(
                        bim(
                            e,
                            asp_iface(e, "field"),
                            "type_opt",
                            e.fld(e.v("uf"), "value"),
                            e.rec(p("xx", xx(e)), p("key", a(e, "key"))),
                        )
                    ),
                ),
            ),
            # keys takes the context alone, so here `arg` is the context.
            p(
                "keys",
                body(
                    e,
                    e.let(
                        "uf",
                        lookup(
                            e, e.v("arg"), under_x(e.v("arg")), asp_iface(e, "field")
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("uf"), "is_some")),
                        ret_m(e, e.list_new(e.mb.types_constkey())),
                    ),
                    e.ret(
                        bim(
                            e,
                            asp_iface(e, "field"),
                            "keys",
                            e.fld(e.v("uf"), "value"),
                            e.v("arg"),
                        )
                    ),
                ),
            ),
        )
    )


def lunion_dispatch(e, under, cap, origin, path, held):
    """A dispatch branch of a reference type: `match` on it, when its under type has a union aspect, goes to a
    `lunion` over that aspect (resolved here, where the context is at hand) carrying the reference's provenance.
    """
    return (
        and_b(
            e,
            e.eq(a(e, "key"), asp_id(e, "union")),
            has_b(e, xx(e), under, asp_iface(e, "union")),
        ),
        e.opt_some(
            e.mb.types_aspect(),
            mk(
                e,
                "lunion",
                p("inner", lookup_v(e, xx(e), under, asp_iface(e, "union"))),
                p("cap", cap),
                p("origin", origin),
                p("path", path),
                p("held", held),
            ),
        ),
    )


def _lunion_impl(e, x):
    """`lunion`: the union aspect (`match`) of a reference: the under type's aspect `inner` over the base as it is
    (the under type reads it in place), the extracted payload given the reference's provenance at `*`.
    """
    x.append(
        e.impl_interface(
            e.v("lunion"),
            asp_iface(e, "union"),
            p("variants", bim0(e, asp_iface(e, "union"), "variants", in_(e, "inner"))),
            p(
                "test",
                bim(
                    e,
                    asp_iface(e, "union"),
                    "test",
                    in_(e, "inner"),
                    rec_xl(
                        e,
                        p("base", a(e, "base")),
                        p("variant_index", a(e, "variant_index")),
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "union"),
                                "extract",
                                in_(e, "inner"),
                                rec_xl(
                                    e,
                                    p("base", a(e, "base")),
                                    p("variant_index", a(e, "variant_index")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            wrap_m(
                                e,
                                e.v("r"),
                                in_(e, "cap"),
                                in_(e, "origin"),
                                in_(e, "path"),
                                e.dstr("*"),
                                in_(e, "held"),
                                cve_t(e),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _host_fns(e, x):
    def xl():
        return [p("xx", e.types_expr_context()), p("loc", e.types_loc())]

    fn_def(
        e,
        x,
        TARGET,
        "h_cat",
        e.rec(*xl(), p("first", code_t(e)), p("second", code_t(e))),
        code_t(e),
    )
    fn_throws(e, "h_cat", errs_t(e))
    fn_impl(
        e,
        x,
        "h_cat",
        body(
            e,
            e.if_only(
                e.not_(is_target_code(e, a(e, "first"))), ret_m(e, a(e, "second"))
            ),
            e.if_only(
                e.not_(is_target_code(e, a(e, "second"))), ret_m(e, a(e, "first"))
            ),
            e.ret(
                must(
                    e,
                    bim(
                        e,
                        e.mb.eval_target(),
                        "seq",
                        e.fld(xx(e), "target"),
                        e.rec(
                            p("loc", loc(e)),
                            p(
                                "entries",
                                e.list_new(code_t(e), a(e, "first"), a(e, "second")),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # h_use({xx, loc, has_origin, root, gen, path, kind, held}): a temporary `kind` use of a reference holding
    # reservation `held` (an option): checked against the other live borrows of its root when it has one.
    fn_def(
        e,
        x,
        TARGET,
        "h_use",
        e.rec(
            *xl(),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("kind", bkind_t(e)),
            p("held", opt_int_t(e)),
        ),
        int_t(e),
    )
    fn_throws(e, "h_use", errs_t(e))
    fn_impl(
        e,
        x,
        "h_use",
        body(
            e,
            e.if_only(e.not_(has_origin(e, a(e, "origin"))), ret_m(e, e.int_of(0))),
            e.ret(
                must(
                    e,
                    e.call_m(
                        tr(e),
                        "use_check",
                        e.rec(
                            p("loc", loc(e)),
                            p("gen", origin_gen(e, a(e, "origin"))),
                            p("root", origin_root(e, a(e, "origin"))),
                            p("path", a(e, "path")),
                            p("kind", a(e, "kind")),
                            p("except", a(e, "held")),
                        ),
                    ),
                )
            ),
        ),
    )
    # h_wrap({xx, loc, r, cap, has_origin, root, gen, path, key, held}): the result `r` of a field access, element
    # access or match on a reference, given the reference's provenance: a bound method becomes a tracked method
    # (`lmeth`), a borrow place a reference at the path extended by `key` (its kind narrowed to `cap`), any other
    # runtime value a plain reference at that path when there is a root (one that binds tracked when it is a pointer
    # to a borrow place, as a container's `get` yields: values.atz's `deref_i`), else itself (a constant stays what it
    # is). A reference that would bind tracked holds a reservation from here on: the reference's own (`held`, passed
    # down a chain of accesses) or a new one.
    fn_def(
        e,
        x,
        TARGET,
        "h_wrap",
        e.rec(
            *xl(),
            p("r", cve_t(e)),
            p("cap", bkind_t(e)),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("key", str_(e)),
            p("held", opt_int_t(e)),
        ),
        cve_t(e),
    )
    fn_throws(e, "h_wrap", errs_t(e))

    def hold(tracked, path):
        """Expression (in h_wrap): the reservation the wrapped reference holds when it would bind tracked (`tracked`)
        and has a root: the one passed in, else a new one; otherwise none, and the one passed in ends (the reference it
        came from is consumed by this access, and a plain result is a copy nothing checks).
        """
        return e.if_else(
            and_b(
                e,
                tracked,
                and_b(e, has_origin(e, a(e, "origin")), _is_runtime(e, a(e, "r"))),
            ),
            e.if_else(
                e.fld(a(e, "held"), "is_some"),
                a(e, "held"),
                e.opt_some(
                    int_t(e),
                    _reserve(
                        e,
                        origin_gen(e, a(e, "origin")),
                        origin_root(e, a(e, "origin")),
                        path,
                    ),
                ),
            ),
            e.mb.labeled(
                "hz",
                e.seq(
                    _unreserve(e, a(e, "origin"), a(e, "held")),
                    e.mb.return_to("hz", e.opt_none(int_t(e))),
                ),
            ),
        )

    fn_impl(
        e,
        x,
        "h_wrap",
        body(
            e,
            e.if_only(e.not_(cve_has(e, a(e, "r"))), ret_m(e, a(e, "r"))),
            e.let("rt", cve_type(e, a(e, "r"))),
            e.let("npath", _path_add(e, a(e, "path"), a(e, "key"))),
            e.if_only(
                has_b(e, xx(e), e.v("rt"), _mkind_t(e)),
                ret_m(
                    e,
                    cv_of(
                        e,
                        cve_code(e, a(e, "r")),
                        e.call(
                            e.eval_builtin("value_empty"),
                            mk(
                                e,
                                "lmeth",
                                p(
                                    "mcv",
                                    cv_of(
                                        e, code_none(e, loc(e)), cve_value(e, a(e, "r"))
                                    ),
                                ),
                                p("cap", a(e, "cap")),
                                p("origin", a(e, "origin")),
                                p("path", a(e, "path")),
                                p("held", a(e, "held")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), e.v("rt"), "lb_m"),
                e.seq(
                    e.let("rk", lb_acc(e, e.v("rt"), "kind")),
                    e.let("k2", kind_min(e, a(e, "cap"), e.v("rk"))),
                    e.let(
                        "h1",
                        hold(
                            or_b(
                                e,
                                lb_acc(e, e.v("rt"), "declared"),
                                has_owned(e, lb_acc(e, e.v("rt"), "owned")),
                            ),
                            e.v("npath"),
                        ),
                    ),
                    ret_m(
                        e,
                        retag(
                            e,
                            a(e, "r"),
                            lb(
                                e,
                                e.v("k2"),
                                lb_acc(e, e.v("rt"), "under"),
                                lb_acc(e, e.v("rt"), "owned"),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h1"),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("deref_t", e.lower(e.fld(e.v("values"), "deref_i"))),
            e.let(
                "to_borrow",
                and_b(
                    e,
                    has_b(e, xx(e), e.v("rt"), deref_t_v(e)),
                    has(
                        e,
                        xx(e),
                        bim0(
                            e,
                            deref_t_v(e),
                            "pointee",
                            lookup_v(e, xx(e), e.v("rt"), deref_t_v(e)),
                        ),
                        "lb_m",
                    ),
                ),
            ),
            e.if_only(
                and_b(e, has_origin(e, a(e, "origin")), _is_runtime(e, a(e, "r"))),
                e.seq(
                    e.let("h2", hold(e.v("to_borrow"), e.v("npath"))),
                    ret_m(
                        e,
                        retag(
                            e,
                            a(e, "r"),
                            lb(
                                e,
                                a(e, "cap"),
                                e.v("rt"),
                                e.if_else(
                                    e.v("to_borrow"),
                                    e.opt_some(ty(e), e.v("rt")),
                                    e.opt_none(ty(e)),
                                ),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h2"),
                            ),
                        ),
                    ),
                ),
            ),
            _unreserve(e, a(e, "origin"), a(e, "held")),
            e.ret(a(e, "r")),
        ),
    )


def merge_gen(e, set_, self_gen, self_id, others, obj):
    """Statements binding `mgen`, the generation a merged binding continues in, in the lifetime set `set_`: from a
    branch that did not drop it, this one first."""
    return [
        e.let("cands", e.list_new(int_t(e))),
        e.push(e.v("cands"), self_gen),
        e.foreach(
            others,
            "o2",
            e.push(
                e.v("cands"), e.call_m(reinterpret(e, e.v("o2"), obj), "gen", e.tup())
            ),
        ),
        e.let(
            "mgen",
            e.call_m(
                set_, "merge_gen", e.rec(p("gens", e.v("cands")), p("id", self_id))
            ),
        ),
    ]


def same_set(e, s1, s2):
    """Whether two lifetime sets are the same set (by identity)."""
    return e.eq(e.call_m(s1, "id", e.tup()), e.call_m(s2, "id", e.tup()))


def is_lb(e, typ):
    """Whether `typ` is a borrow type (`lborrow`) itself, by its identity: a type delegating its aspects to a borrow
    type (a target's slot type over a returned reference) answers `lb_m` but is not one, and casts to it must store.
    """
    ident_t = e.lower(e.fld(e.v("values"), "ident_i"))
    return and_b(
        e,
        has_b(e, xx(e), typ, ident_t),
        e.eq(
            bim0(e, ident_t, "ident", lookup_v(e, xx(e), typ, ident_t)),
            lv(e, "lborrow_ident_id"),
        ),
    )


def is_lb_of(e, dest, under):
    """Whether `dest` is a borrow type (`lborrow`) over `under`."""
    return and_b(e, is_lb(e, dest), is_equal(e, xx(e), under, lb_acc(e, dest, "under")))


def _lborrow(e, x):
    """`lborrow`: a reference of a kind (0 shared, 1 mutable) to a value of type `under` (`owned` its owned type when it
    has one: assigning through the reference then destroys the old value), with its provenance when it has one
    (`origin`: the root binding and its generation, and the `path` down from it). `declared` marks a type
    written as such (`destructor.ref/mut`, a cast, a container's pointee type), which binds as a tracked borrow; a
    reference derived from another (a field, an element) must be cast to a kind before it binds, unless it is plain (no
    owned type), which binds a copy. A plain value of the under type converts to a declared borrow type too (a raw
    handle a record keeps, a host import's result): a root nothing checks against. It has the runtime representation of
    `under`. `held` is the reservation the reference holds while it is a value (an option): a shared borrow of its
    place that refuses mutable uses and borrows by others, made where the reference is (h_wrap, loading a borrow
    binding), passed down a chain of accesses, and ended when the value is consumed (`consume_dynamic`), converted
    (a cast), bound (the binding borrows at its kind) or dropped. Its own uses are checked against the other
    borrows: a mutable use through the reference is allowed while only its reservation stands (two-phase).
    """
    br_t = e.mb.types_bind_result()
    fields = [
        ("kind", bkind_t(e)),
        ("under", ty(e)),
        ("owned", opt_ty_t(e)),
        ("declared", bool_t(e)),
        ("origin", opt_origin_t(e)),
        ("path", path_t(e)),
        ("held", opt_int_t(e)),
    ]
    x.append(
        e.impl_interface(
            e.v("lborrow"), t(e, "lb_m"), *[p(f, in_(e, f)) for f, _ in fields]
        )
    )

    def under():
        return in_(e, "under")

    def use_(kind, ret_inner):
        return use_m(
            e, in_(e, "origin"), in_(e, "path"), kind, in_(e, "held"), ret_inner
        )

    def release():
        """Statement: the reservation ends (the value is consumed, converted, bound or dropped)."""
        return _unreserve(e, in_(e, "origin"), in_(e, "held"))

    def same_lb(other):
        """Whether `other` is a borrow type of this kind over this under (its provenance aside)."""
        return and_b(
            e,
            is_lb(e, other),
            and_b(
                e,
                kind_eq(e, in_(e, "kind"), lb_acc(e, other, "kind")),
                and_b(
                    e,
                    e.eq(
                        has_owned(e, in_(e, "owned")),
                        has_owned(e, lb_acc(e, other, "owned")),
                    ),
                    is_equal(e, xx(e), under(), lb_acc(e, other, "under")),
                ),
            ),
        )

    def reborrow(kind, declared):
        return lb(
            e,
            kind,
            under(),
            in_(e, "owned"),
            declared,
            in_(e, "origin"),
            in_(e, "path"),
            e.opt_none(int_t(e)),
        )

    def upcast_borrow(dest):
        """The borrow type `dest` (over a type this under converts to) with this reference's provenance."""
        return lb(
            e,
            lb_acc(e, dest, "kind"),
            lb_acc(e, dest, "under"),
            lb_acc(e, dest, "owned"),
            e.b(True),
            in_(e, "origin"),
            in_(e, "path"),
            e.opt_none(int_t(e)),
        )

    def is_lb_over_convertible(dest):
        """Whether `dest` is a borrow type over a type this under converts to (an upcast of the referent)."""
        return and_b(
            e, e.not_(is_lb_of(e, dest, under())), is_lb_over(e, under(), dest)
        )

    self_type(
        e,
        x,
        "lborrow",
        e.cat(
            e.if_else(is_mut(e, in_(e, "kind")), e.dstr("mut "), e.dstr("ref ")),
            ty_desc(e, under()),
        ),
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
                    e.eq(a(e, "key"), asp_id(e, "bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "initial_bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), e.mb.eval_aspect_drop_dynamic_id()),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "lb_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.mb.eval_aspect_consume_dynamic_id()),
                        has_b(e, xx(e), under(), asp_iface(e, "consume_dynamic")),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.mb.eval_aspect_dynamic_id()),
                        has_b(e, xx(e), under(), asp_iface(e, "dynamic")),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                *[
                    (
                        and_b(
                            e,
                            e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), aid))),
                            and_b(
                                e,
                                has_origin(e, in_(e, "origin")),
                                has_owned(e, in_(e, "owned")),
                            ),
                        ),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                    )
                    for aid in ["leaves_id", "plain_id"]
                ],
                lunion_dispatch(
                    e,
                    under(),
                    in_(e, "kind"),
                    in_(e, "origin"),
                    in_(e, "path"),
                    in_(e, "held"),
                ),
            ],
            type_aspect(e, xx(e), under(), a(e, "key")),
        ),
        # A borrow type is made by a cast from a reference (which does the conversion), is itself, or is made from a
        # plain value of its under type (a raw handle kept in a record, a host import's result): an unchecked root.
        body(
            e,
            e.ret(
                or_b(
                    e,
                    same_lb(a(e, "source_type")),
                    is_equal(e, xx(e), under(), a(e, "source_type")),
                )
            ),
        ),
        body(e, e.ret(ok_cve(e, retag_m(e, a(e, "cv"), outer(e), cve_t(e))))),
        # A reference casts to a borrow type whose kind it allows over the same under (a reborrow) or over a type the
        # under converts to (an upcast, the provenance kept) and, unless it is a borrow of an owned thing with a root
        # (the plain value could outlive the borrow), to the under type itself (a shared use) and to whatever the
        # under type converts to (its cast to the destination, else the destination's cast from it: a target's slot
        # type takes the value by storing it).
        or_b(
            e,
            and_b(
                e,
                or_b(
                    e,
                    is_lb_of(e, a(e, "dest_type"), under()),
                    is_lb_over_convertible(a(e, "dest_type")),
                ),
                e.not_(
                    kind_above(e, lb_acc(e, a(e, "dest_type"), "kind"), in_(e, "kind"))
                ),
            ),
            or_b(
                e,
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                type_can_convert(e, xx(e), loc(e), under(), a(e, "dest_type")),
            ),
        ),
        body(
            e,
            e.if_only(
                is_lb_of(e, a(e, "dest_type"), under()),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.if_only(
                        kind_above(e, e.v("bk"), in_(e, "kind")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    e.let("__u", use_(e.v("bk"), cve_t(e))),
                    release(),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(
                                e, a(e, "cv"), reborrow(e.v("bk"), e.b(True)), cve_t(e)
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                is_lb_over_convertible(a(e, "dest_type")),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.if_only(
                        kind_above(e, e.v("bk"), in_(e, "kind")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    e.let("__u", use_(e.v("bk"), cve_t(e))),
                    release(),
                    e.let(
                        "uc",
                        unwrap_cve_m(
                            e,
                            cast_value(
                                e,
                                xx(e),
                                loc(e),
                                lb_acc(e, a(e, "dest_type"), "under"),
                                retag_m(e, a(e, "cv"), under(), cve_t(e)),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(
                                e, e.v("uc"), upcast_borrow(a(e, "dest_type")), cve_t(e)
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                and_b(
                    e, has_owned(e, in_(e, "owned")), has_origin(e, in_(e, "origin"))
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        plain_refused(e, e.fld(in_(e, "owned"), "value"), under()),
                    ),
                ),
            ),
            e.let("__u2", use_(bk(e, False), cve_t(e))),
            release(),
            e.let("v", retag_m(e, a(e, "cv"), under(), cve_t(e))),
            e.if_only(
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                ret_m(e, ok_cve(e, e.v("v"))),
            ),
            e.ret(cast_value(e, xx(e), loc(e), a(e, "dest_type"), e.v("v"))),
        ),
        same_lb(a(e, "other")),
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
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
                        ty_desc(e, e.fld(in_(e, "owned"), "value")),
                        e.s(
                            ": return an owned value (move() it out) or a borrow of a parameter"
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "plain_i"),
            p(
                "plain",
                body(
                    e,
                    e.let("__u", use_(bk(e, False), cve_t(e))),
                    release(),
                    e.ret(ok_cve(e, retag_m(e, a(e, "cv"), under(), cve_t(e)))),
                ),
            ),
        )
    )
    # `.raw()` on a reference to an owned thing (its fields are the under type's otherwise).
    delegate_field(
        e,
        x,
        "lborrow",
        under,
        lambda xx_: in_(e, "under"),
        "the value has no fields",
        wrap=lambda r: wrap_m(
            e,
            r,
            in_(e, "kind"),
            in_(e, "origin"),
            in_(e, "path"),
            key_text(e, a(e, "key")),
            in_(e, "held"),
            cve_t(e),
        ),
        prelude=[
            e.if_only(
                and_b(
                    e,
                    has_owned(e, in_(e, "owned")),
                    and_b(
                        e,
                        has_b(
                            e,
                            xx(e),
                            cve_type(e, a(e, "key")),
                            e.mb.eval_aspect_string_const(),
                        ),
                        e.eq(const_str(e, a(e, "key")), e.s("raw")),
                    ),
                ),
                ret_m(
                    e,
                    ok_cve(
                        e,
                        raw_method(
                            e,
                            under(),
                            a(e, "value"),
                            in_(e, "origin"),
                            in_(e, "path"),
                            in_(e, "held"),
                        ),
                    ),
                ),
            )
        ],
    )
    # Assigning through a reference: a mutable use, then the assignment of the place's type: the owner type's when
    # the under has one (destructor.atz: the old value is destroyed first), else the under type's.
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.if_only(
                        e.not_(is_mut(e, in_(e, "kind"))),
                        ret_m(
                            e,
                            err_cve(e, loc(e), "assignment through a shared reference"),
                        ),
                    ),
                    e.if_only(
                        e.not_(cve_has(e, a(e, "value"))),
                        ret_m(
                            e, err_cve(e, loc(e), "assigned expression has no value")
                        ),
                    ),
                    e.let("__u", use_(bk(e, True), cve_t(e))),
                    release(),
                    e.let("us", lookup(e, xx(e), under(), e.mb.eval_aspect_set())),
                    e.if_only(
                        e.not_(e.fld(e.v("us"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "the value is not assignable")),
                    ),
                    e.if_only(
                        e.not_(has_owned(e, in_(e, "owned"))),
                        e.seq(
                            e.let("sv0", retag_m(e, a(e, "target"), under(), cve_t(e))),
                            ret_m(
                                e,
                                bim(
                                    e,
                                    e.mb.eval_aspect_set(),
                                    "set",
                                    e.fld(e.v("us"), "value"),
                                    rec_xl(
                                        e,
                                        p("target", e.v("sv0")),
                                        p("value", a(e, "value")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "os",
                        lookup(
                            e,
                            xx(e),
                            e.fld(in_(e, "owned"), "value"),
                            e.mb.eval_aspect_set(),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("os"), "is_some")),
                        ret_m(
                            e, err_cve(e, loc(e), "the owned value is not assignable")
                        ),
                    ),
                    e.let(
                        "sv",
                        retag_m(
                            e, a(e, "target"), e.fld(in_(e, "owned"), "value"), cve_t(e)
                        ),
                    ),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            e.fld(e.v("os"), "value"),
                            rec_xl(
                                e, p("target", e.v("sv")), p("value", a(e, "value"))
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    def lbb(inner, gen, id_):
        return mk(
            e, "lbb", p("inner", inner), p("lb", outer(e)), p("gen", gen), p("id", id_)
        )

    # Binding: a declared borrow type, or a derived reference to an owned thing (at the kind it allows: cast it to
    # its ref type to hold less), binds as a tracked borrow (registered with its root when it has one; a root itself
    # for what is derived from it); a derived plain reference binds a copy.
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *under_bind(
                        e,
                        "reference",
                        under(),
                        br_t,
                        between=[e.let("__u", use_(bk(e, False), br_t)), release()],
                    ),
                    e.if_only(
                        and_b(
                            e,
                            e.not_(in_(e, "declared")),
                            e.not_(has_owned(e, in_(e, "owned"))),
                        ),
                        ret_m(e, e.eresult_ok(br_t, e.v("r"))),
                    ),
                    e.let("gen", e.call_m(tr(e), "cur_gen", e.tup())),
                    e.let("id", e.call_m(tr(e), "next_id", e.tup())),
                    e.if_only(
                        has_origin(e, in_(e, "origin")),
                        e.seq(
                            e.let(
                                "__b",
                                unwrap_m(
                                    e,
                                    e.call_m(
                                        tr(e),
                                        "borrow",
                                        e.rec(
                                            p("loc", loc(e)),
                                            p("gen", e.v("gen")),
                                            p("root", origin_root(e, in_(e, "origin"))),
                                            p("path", in_(e, "path")),
                                            p("kind", in_(e, "kind")),
                                            p("id", e.v("id")),
                                        ),
                                    ),
                                    br_t,
                                ),
                            )
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p(
                                        "binding",
                                        lbb(
                                            e.fld(e.v("r"), "binding"),
                                            e.v("gen"),
                                            e.v("id"),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A parameter slot: the under type's binding over it, a root (no borrow of the caller's values is known).
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    *under_initial_bind(
                        e, "reference", under(), slot_retagged(e, under())
                    ),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            lbb(
                                e.v("r"),
                                e.call_m(tr(e), "cur_gen", e.tup()),
                                e.call_m(tr(e), "next_id", e.tup()),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_drop_dynamic(),
            p(
                "drop",
                body(
                    e, release(), e.ret(e.eresult_ok(code_t(e), code_none(e, loc(e))))
                ),
            ),
        )
    )
    # Consuming the value (it becomes a runtime operand) ends its reservation; the under type converts it.
    consume_t = asp_iface(e, "consume_dynamic")
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            consume_t,
            p(
                "to_dynamic",
                body(
                    e,
                    release(),
                    e.let("v", retag_m(e, a(e, "cv"), under(), cve_t(e))),
                    e.ret(
                        bim(
                            e,
                            consume_t,
                            "to_dynamic",
                            lookup_v(e, xx(e), under(), consume_t),
                            rec_xl(e, p("cv", e.v("v"))),
                        )
                    ),
                ),
            ),
        )
    )
    dynamic_t = asp_iface(e, "dynamic")
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            dynamic_t,
            p(
                "jvm_class",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            dynamic_t,
                            "jvm_class",
                            lookup_v(e, e.v("arg"), in_(e, "under"), dynamic_t),
                            e.v("arg"),
                        )
                    ),
                ),
            ),
        )
    )
    _lbb_impl(e, x)


def _lbb_impl(e, x):
    """The borrow binding `lbb`: loading it yields the reference rooted at it, holding a reservation of the binding;
    dropping it ends its borrow (refused while something derived from it is borrowed).
    """

    def lb_f(f):
        return lb_acc(e, in_(e, "lb"), f)

    def lbb(inner, gen, id_):
        return mk(
            e,
            "lbb",
            p("inner", inner),
            p("lb", in_(e, "lb")),
            p("gen", gen),
            p("id", id_),
        )

    x.append(
        e.impl_interface(
            e.v("lbb"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    e.let("__ev", e.call_m(tr(e), "event", in_(e, "gen"))),
                    e.let(
                        "rid", _reserve(e, in_(e, "gen"), in_(e, "id"), empty_path(e))
                    ),
                    e.ret(
                        retag_v(
                            e,
                            binding_use(
                                e,
                                in_(e, "inner"),
                                mk(
                                    e,
                                    "lbs",
                                    p("setter", a(e, "setter")),
                                    p("lb", in_(e, "lb")),
                                    p("gen", in_(e, "gen")),
                                    p("id", in_(e, "id")),
                                ),
                                a(e, "code"),
                            ),
                            lb(
                                e,
                                lb_f("kind"),
                                lb_f("under"),
                                lb_f("owned"),
                                e.b(False),
                                origin_of(e, in_(e, "id"), in_(e, "gen")),
                                empty_path(e),
                                e.opt_some(int_t(e), e.v("rid")),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "__rd",
                        root_drop_m(
                            e, in_(e, "gen"), in_(e, "id"), "dropped", code_t(e)
                        ),
                    ),
                    e.if_only(
                        has_origin(e, lb_f("origin")),
                        e.seq(
                            e.let(
                                "__n",
                                e.call_m(
                                    tr(e),
                                    "unborrow",
                                    e.rec(
                                        p("gen", in_(e, "gen")),
                                        p("root", origin_root(e, lb_f("origin"))),
                                        p("id", in_(e, "id")),
                                    ),
                                ),
                            )
                        ),
                    ),
                    e.ret(bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e))),
                ),
            ),
            p(
                "fork",
                lbb(
                    bim0(e, binding_t(e), "fork", in_(e, "inner")),
                    e.call_m(
                        tr(e),
                        "fork_gen",
                        e.rec(p("src", in_(e, "gen")), p("id", in_(e, "id"))),
                    ),
                    in_(e, "id"),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("inners", e.list_new(binding_t(e))),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.push(
                            e.v("inners"),
                            e.call_m(reinterpret(e, e.v("o"), "lbb"), "inner", e.tup()),
                        ),
                    ),
                    *merge_gen(
                        e, tr(e), in_(e, "gen"), in_(e, "id"), a(e, "others"), "lbb"
                    ),
                    e.let(
                        "m",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                binding_t(e),
                                "merge",
                                in_(e, "inner"),
                                rec_xl(e, p("others", e.v("inners"))),
                            ),
                            binding_t(e),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e), lbb(e.v("m"), e.v("mgen"), in_(e, "id"))
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lbs"),
            setter_t(e),
            p(
                "set",
                setter_set(
                    e,
                    in_(e, "setter"),
                    mk(
                        e,
                        "lbb",
                        p("inner", a(e, "new_binding")),
                        p("lb", in_(e, "lb")),
                        p("gen", in_(e, "gen")),
                        p("id", in_(e, "id")),
                    ),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def _lmeth(e, x):
    """`lmeth`: a bound method reached through a reference: its call borrows the receiver as the method's type
    declares (values.atz's `mkind_i`) and gives a `borrow` result the receiver's provenance and reservation (`held`);
    a value result ends the reservation (the receiver is consumed by the call)."""
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "lmeth",
        e.cat(e.s("tracked "), ty_desc(e, cve_type(e, in_(e, "mcv")))),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )

    def mt():
        return cve_type(e, in_(e, "mcv"))

    def fimpl():
        return lookup_v(e, xx(e), mt(), asp_iface(e, "function"))

    x.append(
        e.impl_interface(
            e.v("lmeth"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "kinds",
                        bim0(
                            e,
                            _mkind_t(e),
                            "method_kinds",
                            lookup_v(e, xx(e), mt(), _mkind_t(e)),
                        ),
                    ),
                    e.let("sk", e.fld(e.v("kinds"), "self")),
                    e.if_only(
                        and_b(
                            e,
                            ms_is(e, e.v("sk"), "mut"),
                            e.not_(is_mut(e, in_(e, "cap"))),
                        ),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    ty_desc(e, mt()),
                                    e.s(
                                        " mutates its receiver, reached through a shared reference"
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(ms_is(e, e.v("sk"), "inherit")),
                        e.seq(
                            e.let(
                                "__u",
                                use_m(
                                    e,
                                    in_(e, "origin"),
                                    in_(e, "path"),
                                    e.if_else(
                                        ms_is(e, e.v("sk"), "mut"),
                                        bk(e, True),
                                        bk(e, False),
                                    ),
                                    in_(e, "held"),
                                    cve_t(e),
                                ),
                            )
                        ),
                    ),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "function"),
                                "call",
                                fimpl(),
                                rec_xl(
                                    e,
                                    p("function", in_(e, "mcv")),
                                    p("argument", a(e, "argument")),
                                ),
                            ),
                        ),
                    ),
                    e.let("is_borrow", mr_is_borrow(e, e.fld(e.v("kinds"), "result"))),
                    e.if_only(
                        e.not_(e.v("is_borrow")),
                        _unreserve(e, in_(e, "origin"), in_(e, "held")),
                    ),
                    *call_result(
                        e,
                        e.if_else(
                            e.v("is_borrow"),
                            wrap_m(
                                e,
                                e.v("r"),
                                in_(e, "cap"),
                                in_(e, "origin"),
                                in_(e, "path"),
                                e.dstr("*"),
                                in_(e, "held"),
                                cve_t(e),
                            ),
                            e.v("r"),
                        ),
                    ),
                ),
            ),
            p(
                "exception_type",
                bim(
                    e,
                    asp_iface(e, "function"),
                    "exception_type",
                    fimpl(),
                    rec_xl(e, p("function", in_(e, "mcv"))),
                ),
            ),
        )
    )


def _derive_fns(e, x):
    """`lifetimes.ref({xx, loc, type})` / `lifetimes.mut(...)`: host functions (callable from host code with a
    context, like option.types) yielding the shared / mutable borrow type of `type` (an owner type, `owner_m`: the
    reference reads as its under; any other type: as itself)."""
    for name, mut in [("c_ref", False), ("c_mut", True)]:
        fn_def(
            e,
            x,
            TARGET,
            name,
            e.rec(
                p("xx", e.types_expr_context()),
                p("loc", e.types_loc()),
                p("type", ty(e)),
            ),
            ty(e),
        )
        fn_impl(
            e,
            x,
            name,
            body(
                e,
                e.let("__ho", has(e, xx(e), a(e, "type"), "owner_m")),
                e.ret(
                    lb(
                        e,
                        bk(e, mut),
                        e.if_else(
                            e.v("__ho"),
                            acc(e, xx(e), a(e, "type"), "owner_m", "under"),
                            a(e, "type"),
                        ),
                        e.if_else(
                            e.v("__ho"),
                            e.opt_some(ty(e), a(e, "type")),
                            e.opt_none(ty(e)),
                        ),
                        e.b(True),
                        no_origin(e),
                        empty_path(e),
                        e.opt_none(int_t(e)),
                    )
                ),
            ),
        )


def defs(e, x):
    """The borrow objects and interfaces (`d` is the module's define set)."""
    gen_id = [p("gen", int_t(e)), p("id", int_t(e))]
    def_iface(e, x, "owner_m", p("under", ty(e)))
    lb_fields = [
        p("kind", bkind_t(e)),
        p("under", ty(e)),
        p("owned", opt_ty_t(e)),
        p("declared", bool_t(e)),
        p("origin", opt_origin_t(e)),
        p("path", path_t(e)),
        p("held", opt_int_t(e)),
    ]
    def_iface(e, x, "lb_m", *lb_fields)
    def_obj(e, x, "lborrow", "borrow type", e.rec(*lb_fields))
    def_obj(
        e,
        x,
        "lbb",
        "borrow binding",
        e.rec(p("inner", binding_t(e)), p("lb", ty(e)), *gen_id),
    )
    def_obj(
        e,
        x,
        "lbs",
        "borrow binding setter",
        e.rec(p("setter", setter_t(e)), p("lb", ty(e)), *gen_id),
    )
    for f, ft in [("inner", binding_t(e)), ("gen", int_t(e))]:
        x.append(
            e.method_impl(
                e.v("lbb"), f, e.tup(), e.option_type_some(ft), e.stage(in_(e, f))
            )
        )
    provenance = [
        p("cap", bkind_t(e)),
        p("origin", opt_origin_t(e)),
        p("path", path_t(e)),
        p("held", opt_int_t(e)),
    ]
    def_obj(
        e,
        x,
        "lunion",
        "tracked match",
        e.rec(p("inner", asp_iface(e, "union")), *provenance),
    )
    def_obj(e, x, "lmeth", "tracked method", e.rec(p("mcv", cve_t(e)), *provenance))
    def_obj(
        e,
        x,
        "braw",
        "borrow raw read",
        e.rec(
            p("under", ty(e)),
            p("self", cve_t(e)),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("held", opt_int_t(e)),
        ),
    )


def build(e, x):
    """The hooks, the borrow types' aspects and `ref`/`mut` (`c_ref`/`c_mut`); after `defs` and the `tracker` let."""
    _host_fns(e, x)
    _lborrow(e, x)
    _lmeth(e, x)
    _lunion_impl(e, x)
    _braw(e, x)
    _derive_fns(e, x)


VALUE_EXPORTS = [
    "tracker",
    "h_cat",
    "h_use",
    "h_wrap",
    "lborrow_ident_id",
    "owner_m_id",
]
TYPE_EXPORTS = ["lb_m", "owner_m"]
NEW_EXPORTS = ["lborrow", "lunion", "braw"]


def exports(e):
    """The fields lifetimes.atz exports for destructor.atz: the tracker, the hooks and ids as they are, the
    interfaces as their types, the objects as their constructors."""
    return (
        [p(n, e.v(n)) for n in VALUE_EXPORTS]
        + [p(n, t(e, n)) for n in TYPE_EXPORTS]
        + [p(n + "_new", e.fld(e.v(n), "new")) for n in NEW_EXPORTS]
    )


def bind_exports(e, x, lib):
    """Statements binding what `exports` exported from the imported module `lib` (an expression) under the names the
    builders here use: an interface as `{type}`, an object as `{new}`."""
    for n in VALUE_EXPORTS:
        x.append(e.let(n, e.fld(lib, n)))
    for n in TYPE_EXPORTS:
        x.append(e.let(n, e.rec(p("type", e.fld(lib, n)))))
    for n in NEW_EXPORTS:
        x.append(e.let(n, e.rec(p("new", e.fld(lib, n + "_new")))))
