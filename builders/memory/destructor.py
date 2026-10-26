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
binding yields a reference that acts as `under` everywhere, except that `.move()` yields the owned value again and
marks the binding moved, `.forget()` yields the plain `under` value and marks the binding moved (ownership leaves the
tracked bindings, as for a value parked in a global), and assigning an owned value to it destroys the previous one
first. When the binding is dropped unmoved, `destroy(value)` is emitted. A binding moved in some branches but not
others is a compile error.

Through lifetimes.atz, an owned binding is a root: loading it yields a reference (`oref`) whose fields, element
accessors, methods and `match` carry the root (lifetimes' `h_wrap`), that casts to the borrow types over the under
(`ref`/`mut`, the ones `destructor.type` returns beside the owned type) but not to the under itself (a plain value
could outlive the binding; a host import's argument gets it through values.atz's `plain_i`, and an explicit
`.raw()` call does: for a field, capture or global typed as the raw pointer whose holder keeps the binding alive),
and that is refused as a binding (borrow it, or `move()` it). Dropping, moving or reassigning the binding while a
borrow of it is live is a compile error. Assigning through a mutable borrow of an owned place is the owned type's
assignment: the old value is destroyed first. The owned type is an owner type (lifetimes' `owner_m`: its `under`).

`destructor.adopt(T)` is `T`'s adopting type `own` again, for a container that stores elements as `under` and hands
ownership back (`v as own`); `owned_m` is the owned types' interface (`under`, `destroy`), for finding the under type
of one.
"""

from ..core import values
from . import lifetimes
from .borrows import (
    is_lb,
    plain_refused,
    raw_method,
    binding_t,
    setter_t,
    must,
    rec_xl,
    retag,
    retag_m,
    retag_v,
    cat_m,
    setter_set,
    binding_use,
    consumed,
    drop_value,
    const_str,
    dispatch,
    tr,
    lb,
    lb_acc,
    key_text,
    use_m,
    wrap_m,
    root_drop_m,
    empty_path,
    lunion_dispatch,
    merge_gen,
    bind_exports,
)
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    can_cast_from_self,
    can_cast_from_unit,
    cast_from_empty,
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
    def_iface,
    def_obj,
    err_cve,
    errs_t,
    fn_def,
    fn_impl,
    fn_of,
    fn_throws,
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
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    rt_bind_impl,
    rt_dispatch,
    rt_lift_impl,
    rt_use_impl,
    self_type,
    t,
    throw_err,
    to_str,
    try_er,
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

FILE = "destructor.atz"

TARGET = "destructor"


def _host_fns(e, x):
    """`h_destroy({xx, loc, owned, cv})`: the code destroying the value `cv` of the owned type `owned`: its destroy
    function called with the under value, the call's result dropped."""
    fn_def(
        e,
        x,
        TARGET,
        "h_destroy",
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("owned", ty(e)), p("cv", cve_t(e))),
        code_t(e),
    )
    fn_throws(e, "h_destroy", errs_t(e))
    fn_impl(
        e,
        x,
        "h_destroy",
        body(
            e,
            e.let("under", _under_of(e, a(e, "owned"))),
            e.let("dv", e.mb.as_(acc(e, xx(e), a(e, "owned"), "owned_m", "destroy"), e.mb.eval_value())),
            e.let("dcv0", cv_of(e, code_none(e, loc(e)), e.v("dv"))),
            e.let("destroy", e.v("dcv0")),
            e.let("fk", lookup(e, xx(e), cve_type(e, e.v("destroy")), asp_iface(e, "function"))),
            e.if_only(
                e.not_(e.fld(e.v("fk"), "is_some")),
                throw_err(
                    e,
                    loc(e),
                    e.cat(e.s("destructor: destroy is not callable: "), ty_desc(e, cve_type(e, e.v("destroy")))),
                ),
            ),
            e.let("v", retag(e, a(e, "cv"), e.v("under"))),
            e.let(
                "r",
                must(
                    e,
                    bim(
                        e,
                        asp_iface(e, "function"),
                        "call",
                        e.fld(e.v("fk"), "value"),
                        rec_xl(e, p("function", e.v("destroy")), p("argument", e.v("v"))),
                    ),
                ),
            ),
            e.if_only(e.not_(cve_has(e, e.v("r"))), ret_m(e, cve_code(e, e.v("r")))),
            e.ret(
                hf_rec(
                    e,
                    "h_cat",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("first", cve_code(e, e.v("r"))),
                    p("second", must(e, drop_value(e, e.v("r")))),
                )
            ),
        ),
    )


def _floor_of(e, typ, ret):
    """Expression: the level floor of the type `typ` (`floor_t`): a leveled type's or a level reference's set and
    level, an aggregate's own floor (`levels_m`), an owned type's under's, else none."""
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
            e.mb.return_to("__fo", e.opt_none(lv(e, "floor_rec_t"))),
        ),
    )


def _floor_join_fn(e, x):
    """`destructor.floor_join({xx, loc, acc, type})`: the floor `acc` (an aggregate's so far) joined with the floor of
    the part type `type`: the higher level, in one set (parts of different sets in one aggregate are an error);
    an aggregate folds its field or element types through it for its `levels_m`."""
    fn_def(
        e,
        x,
        TARGET,
        "c_floor_join",
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("acc", e.v("floor_t")), p("type", ty(e))),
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
            e.if_only(e.not_(e.fld(e.v("own"), "is_some")), ret_m(e, e.eresult_ok(ft, a(e, "acc")))),
            e.if_only(e.not_(e.fld(a(e, "acc"), "is_some")), ret_m(e, e.eresult_ok(ft, e.v("own")))),
            e.if_only(
                e.not_(
                    _same_set(e, e.fld(e.fld(a(e, "acc"), "value"), "set"), e.fld(e.fld(e.v("own"), "value"), "set"))
                ),
                ret_m(
                    e,
                    e.eresult_err(
                        ft,
                        loc(e),
                        e.cat(
                            e.s("lifetime: references of the sets "),
                            e.call_m(e.fld(e.fld(a(e, "acc"), "value"), "set"), "name", e.tup()),
                            e.s(" and "),
                            e.call_m(e.fld(e.fld(e.v("own"), "value"), "set"), "name", e.tup()),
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
                            e.fld(e.fld(e.v("own"), "value"), "level"), e.fld(e.fld(a(e, "acc"), "value"), "level")
                        ),
                        e.v("own"),
                        a(e, "acc"),
                    ),
                )
            ),
        ),
    )


def _destroy_m(e, owned, cv, ret_inner):
    return unwrap_m(
        e,
        try_er(e, hf_rec(e, "h_destroy", p("xx", xx(e)), p("loc", loc(e)), p("owned", owned), p("cv", cv)), code_t(e)),
        ret_inner,
    )


def _under_of(e, owned):
    return acc(e, xx(e), owned, "owned_m", "under")


def _under_x(e, xx_, owned):
    return acc(e, xx_, owned, "owned_m", "under")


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


def _borrow_dest(e, dest):
    """Whether `dest` is a borrow type over this reference's under or over a type it converts to (an upcast)."""
    return and_b(
        e,
        is_lb(e, dest),
        or_b(
            e,
            is_equal(e, xx(e), _ref_under(e), lb_acc(e, dest, "under")),
            type_can_convert(e, xx(e), loc(e), _ref_under(e), lb_acc(e, dest, "under")),
        ),
    )


def _obinding(e, inner, owned, moved, gen, id_, lvl):
    return mk(
        e,
        "obinding",
        p("inner", inner),
        p("owned", owned),
        p("moved", moved),
        p("gen", gen),
        p("id", id_),
        p("lvl", lvl),
    )


def _obinding_new(e, inner, owned, ret_inner):
    """A fresh owned binding: a root in the tracker's current generation with a fresh id, at its type's level when
    it has one (`ret_inner`: the enclosing method's result type, left on an error)."""
    return _obinding(
        e,
        inner,
        owned,
        e.b(False),
        e.call_m(tr(e), "cur_gen", e.tup()),
        e.call_m(tr(e), "next_id", e.tup()),
        _level_new(e, owned, ret_inner),
    )


def _lvl_some(e, set_, level, gen):
    return e.opt_some(lv(e, "lvl_rec_t"), e.rec(p("set", set_), p("level", level), p("gen", gen)))


def _lvl_none(e):
    return e.opt_none(lv(e, "lvl_rec_t"))


def _lvl_v(e, lvl, field):
    return e.fld(e.fld(lvl, "value"), field)


def _same_set(e, s1, s2):
    return e.eq(e.call_m(s1, "name", e.tup()), e.call_m(s2, "name", e.tup()))


def _level_new(e, owned, ret_inner):
    """The level of a fresh binding of the owned type `owned`: for a leveled type (`leveled_m`), its declared level
    acquired in its set in the set's current generation; else none. A plain type whose under holds level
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
            e.let("__ls", acc(e, xx(e), owned, "leveled_m", "set")),
            e.let("__ll", acc(e, xx(e), owned, "leveled_m", "level")),
            e.let("__lg", e.call_m(e.v("__ls"), "cur_gen", e.tup())),
            e.let("__ln", e.call_m(e.v("__ls"), "acquire", e.rec(p("gen", e.v("__lg")), p("level", e.v("__ll"))))),
            e.mb.return_to("__lv", _lvl_some(e, e.v("__ls"), e.v("__ll"), e.v("__lg"))),
        ),
    )


def _lvl_event(e, lvl):
    """Statement: the binding's level set, when it has one, sees an event in the binding's generation."""
    return e.if_only(
        e.fld(lvl, "is_some"), e.seq(e.let("__lev", e.call_m(_lvl_v(e, lvl, "set"), "event", _lvl_v(e, lvl, "gen"))))
    )


def _lvl_release(e, lvl, id_, ret_inner):
    """Statement: the binding `id_` leaves its level, when it has one: nothing of a higher level may be alive."""
    return e.if_only(
        e.fld(lvl, "is_some"),
        e.seq(
            e.let(
                "__ln",
                unwrap_m(
                    e,
                    e.call_m(
                        _lvl_v(e, lvl, "set"),
                        "release",
                        e.rec(
                            p("loc", loc(e)),
                            p("gen", _lvl_v(e, lvl, "gen")),
                            p("level", _lvl_v(e, lvl, "level")),
                            p("id", id_),
                            p("check", e.b(True)),
                        ),
                    ),
                    ret_inner,
                ),
            )
        ),
    )


def _lvl_fork(e, lvl, id_):
    """The level of a forked binding: the same, in the set's forked generation."""
    return e.if_else(
        e.fld(lvl, "is_some"),
        _lvl_some(
            e,
            _lvl_v(e, lvl, "set"),
            _lvl_v(e, lvl, "level"),
            e.call_m(_lvl_v(e, lvl, "set"), "fork_gen", e.rec(p("src", _lvl_v(e, lvl, "gen")), p("id", id_))),
        ),
        _lvl_none(e),
    )


def _lvl_merge(e, lvl, others, id_, bind_as):
    """Statements binding `mlvl`, the level of a merged binding: the branches must agree on it; its generation is
    the set's merge of theirs."""
    return [
        e.let("lcands", e.list_new(int_t(e))),
        e.if_only(e.fld(lvl, "is_some"), e.push(e.v("lcands"), _lvl_v(e, lvl, "gen"))),
        e.foreach(
            others,
            "o2",
            e.seq(
                e.let("olv", e.call_m(reinterpret(e, e.v("o2"), "obinding"), "lvl", e.tup())),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v("olv"), "is_some"), e.fld(lvl, "is_some"))),
                    ret_m(
                        e,
                        e.eresult_err(bind_as, loc(e), e.s("lifetime level assigned in some branches but not others")),
                    ),
                ),
                e.if_only(
                    e.fld(e.v("olv"), "is_some"),
                    e.seq(
                        e.if_only(
                            e.not_(e.eq(_lvl_v(e, e.v("olv"), "level"), _lvl_v(e, lvl, "level"))),
                            ret_m(
                                e,
                                e.eresult_err(
                                    bind_as, loc(e), e.s("lifetime level assigned differently across branches")
                                ),
                            ),
                        ),
                        e.push(e.v("lcands"), _lvl_v(e, e.v("olv"), "gen")),
                    ),
                ),
            ),
        ),
        e.let(
            "mlvl",
            e.if_else(
                e.fld(lvl, "is_some"),
                _lvl_some(
                    e,
                    _lvl_v(e, lvl, "set"),
                    _lvl_v(e, lvl, "level"),
                    e.call_m(_lvl_v(e, lvl, "set"), "merge_gen", e.rec(p("gens", e.v("lcands")), p("id", id_))),
                ),
                _lvl_none(e),
            ),
        ),
    ]


def _obinding_impl(e, x):
    def gen():
        return in_(e, "gen")

    x.append(
        e.impl_interface(
            e.v("obinding"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    e.let("__ev", e.call_m(tr(e), "event", gen())),
                    _lvl_event(e, in_(e, "lvl")),
                    e.ret(
                        retag_v(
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
                                    p("gen", gen()),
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
                                p("gen", gen()),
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
                            e.let("__ev", e.call_m(tr(e), "event", gen())),
                            ret_m(e, e.eresult_ok(code_t(e), code_none(e, loc(e)))),
                        ),
                    ),
                    e.let("__rd", root_drop_m(e, gen(), in_(e, "id"), "dropped", code_t(e))),
                    _lvl_release(e, in_(e, "lvl"), in_(e, "id"), code_t(e)),
                    e.let("cv", binding_use(e, in_(e, "inner"), consumed(e), code_none(e, loc(e)))),
                    e.let("c1", _destroy_m(e, in_(e, "owned"), e.v("cv"), code_t(e))),
                    e.let("c2", unwrap_m(e, bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e)), code_t(e))),
                    e.ret(e.eresult_ok(code_t(e), cat_m(e, e.v("c1"), e.v("c2"), code_t(e)))),
                ),
            ),
            p(
                "fork",
                _obinding(
                    e,
                    bim0(e, binding_t(e), "fork", in_(e, "inner")),
                    in_(e, "owned"),
                    in_(e, "moved"),
                    e.call_m(tr(e), "fork_gen", e.rec(p("src", gen()), p("id", in_(e, "id")))),
                    in_(e, "id"),
                    _lvl_fork(e, in_(e, "lvl"), in_(e, "id")),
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
                        e.seq(
                            e.let("ob", reinterpret(e, e.v("o"), "obinding")),
                            e.if_only(
                                e.not_(e.eq(e.call_m(e.v("ob"), "moved", e.tup()), in_(e, "moved"))),
                                ret_m(
                                    e,
                                    e.eresult_err(
                                        binding_t(e), loc(e), e.s("owned value moved in some branches but not others")
                                    ),
                                ),
                            ),
                            e.push(e.v("inners"), e.call_m(e.v("ob"), "inner", e.tup())),
                        ),
                    ),
                    *merge_gen(e, gen(), in_(e, "id"), a(e, "others"), "obinding"),
                    *_lvl_merge(e, in_(e, "lvl"), a(e, "others"), in_(e, "id"), binding_t(e)),
                    e.let(
                        "m",
                        unwrap_m(
                            e,
                            bim(e, binding_t(e), "merge", in_(e, "inner"), rec_xl(e, p("others", e.v("inners")))),
                            binding_t(e),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            _obinding(
                                e, e.v("m"), in_(e, "owned"), in_(e, "moved"), e.v("mgen"), in_(e, "id"), e.v("mlvl")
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
            p(
                "set",
                setter_set(
                    e,
                    in_(e, "setter"),
                    _obinding(
                        e,
                        a(e, "new_binding"),
                        in_(e, "owned"),
                        in_(e, "moved"),
                        in_(e, "gen"),
                        in_(e, "id"),
                        in_(e, "lvl"),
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
        )
    )
    x.append(e.impl_interface(e.v("owned"), t(e, "owner_m"), p("under", in_(e, "under"))))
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
                e.mb.eval_aspect_drop_dynamic_id(),
                lv(e, "owned_m_id"),
                lv(e, "owner_m_id"),
            ],
            type_aspect(e, xx(e), in_(e, "under"), a(e, "key")),
        ),
        # Only an owned value is the owned type: ownership is taken by `own`, never by a cast or coercion. An
        # adopting type takes an owned value itself (a transfer), as does a leveled type over this one; every other
        # destination is refused here.
        can_cast_from_self(e),
        cast_from_self(e),
        e.not_(or_b(e, has(e, xx(e), a(e, "dest_type"), "oadopt_m"), has(e, xx(e), a(e, "dest_type"), "leveled_m"))),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), a(e, "dest_type")), ret_m(e, ok_cve(e, a(e, "cv")))),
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
    _bind_impls(e, x, "owned", in_(e, "under"))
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
            p(
                "type_opt",
                body(
                    e,
                    e.let("uf", lookup(e, xx(e), in_(e, "under"), asp_iface(e, "field"))),
                    e.if_only(e.not_(e.fld(e.v("uf"), "is_some")), ret_m(e, e.option_type_lowered_none())),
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
            p(
                "keys",
                body(
                    e,
                    e.let("uf", lookup(e, e.v("arg"), _under_x(e, e.v("arg"), outer(e)), asp_iface(e, "field"))),
                    e.if_only(e.not_(e.fld(e.v("uf"), "is_some")), ret_m(e, e.list_new(e.mb.types_constkey()))),
                    e.ret(bim(e, asp_iface(e, "field"), "keys", e.fld(e.v("uf"), "value"), e.v("arg"))),
                ),
            ),
        )
    )
    # Assigning to an owned place reached through a mutable borrow (lifetimes' borrow type delegates here): the
    # assigned owned value (a temporary or a `move()`) replaces the current one, which is destroyed first.
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.if_only(
                        e.not_(cve_has(e, a(e, "value"))),
                        ret_m(e, err_cve(e, loc(e), "assigned expression has no value")),
                    ),
                    e.if_only(
                        e.not_(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "value")))),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(e.s("only an "), ty_desc(e, outer(e)), e.s(" value can be assigned here")),
                            ),
                        ),
                    ),
                    e.let("us", lookup(e, xx(e), in_(e, "under"), e.mb.eval_aspect_set())),
                    e.if_only(
                        e.not_(e.fld(e.v("us"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "the value is not assignable")),
                    ),
                    e.let("ub", lookup(e, xx(e), in_(e, "under"), e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("ub"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "owned value cannot be stored")),
                    ),
                    e.let("nv", retag_m(e, a(e, "value"), in_(e, "under"), cve_t(e))),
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
                    e.let("tmp", binding_use(e, e.fld(e.v("br"), "binding"), consumed(e), code_none(e, loc(e)))),
                    # The place is computed once: its code runs after the new value's, and its value (a place) is
                    # read by the destroy and written by the store.
                    e.let("sp", cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "target")))),
                    e.let("c2", _destroy_m(e, outer(e), e.v("sp"), cve_t(e))),
                    e.let("sv", retag_m(e, e.v("sp"), in_(e, "under"), cve_t(e))),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_set(),
                                "set",
                                e.fld(e.v("us"), "value"),
                                rec_xl(e, p("target", e.v("sv")), p("value", e.v("tmp"))),
                            ),
                        ),
                    ),
                    e.let("c12", cat_m(e, e.fld(e.v("br"), "code"), cve_code(e, a(e, "target")), cve_t(e))),
                    e.let("c123", cat_m(e, e.v("c12"), e.v("c2"), cve_t(e))),
                    e.ret(ok_cve(e, cv_no(e, cat_m(e, e.v("c123"), cve_code(e, e.v("r")), cve_t(e))))),
                ),
            ),
        )
    )
    # Dropping an owned value held outside a binding (a temporary) destroys it.
    x.append(
        e.impl_interface(
            e.v("owned"),
            e.mb.eval_aspect_drop_dynamic(),
            p(
                "drop",
                body(
                    e,
                    e.let("c1", _destroy_m(e, outer(e), a(e, "cv"), code_t(e))),
                    e.let("v", retag_m(e, a(e, "cv"), in_(e, "under"), code_t(e))),
                    e.let("c2", unwrap_m(e, drop_value(e, e.v("v")), code_t(e))),
                    e.ret(e.eresult_ok(code_t(e), cat_m(e, e.v("c1"), e.v("c2"), code_t(e)))),
                ),
            ),
        )
    )


def _bind_impls(e, x, obj, under):
    """The `bind` and `initial_bind` aspects of an owned type `obj` over the under type `under` (an expression over
    its fields): the under type's binding, wrapped as an owned binding (`_obinding_new`, at the type's level when
    it has one)."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    e.let("ub", lookup(e, xx(e), under, e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("ub"), "is_some")),
                        ret_m(
                            e,
                            e.eresult_err(
                                br_t,
                                loc(e),
                                e.cat(e.s("owned: "), ty_desc(e, under), e.s(" cannot be bound")),
                            ),
                        ),
                    ),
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
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p("binding", _obinding_new(e, e.fld(e.v("r"), "binding"), outer(e), br_t)),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A parameter slot: the under type's binding over it (the slot viewed as one of the under type, as `bind` retags
    # the value), tracked like a bound owned value.
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    e.let("ui", lookup(e, xx(e), under, e.mb.eval_aspect_initial_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("ui"), "is_some")),
                        ret_m(
                            e,
                            e.eresult_err(
                                binding_t(e),
                                loc(e),
                                e.cat(e.s("owned: "), ty_desc(e, under), e.s(" cannot be a parameter")),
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
                                rec_xl(
                                    e,
                                    p(
                                        "slot",
                                        bim(
                                            e,
                                            e.lower(e.fld(e.v("values"), "retag_slot")),
                                            "retag_slot",
                                            e.call(
                                                e.mb.must_reinterpret(),
                                                e.tup(a(e, "slot"), e.lower(e.fld(e.v("values"), "retag_slot"))),
                                            ),
                                            under,
                                        ),
                                    ),
                                ),
                            ),
                            binding_t(e),
                        ),
                    ),
                    e.ret(e.eresult_ok(binding_t(e), _obinding_new(e, e.v("r"), outer(e), binding_t(e)))),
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
            [asp_id(e, "bind"), asp_id(e, "initial_bind"), lv(e, "leveled_m_id")],
            type_aspect(e, xx(e), in_(e, "inner"), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    is_equal(e, xx(e), in_(e, "inner"), a(e, "source_type")),
                )
            ),
        ),
        body(e, e.ret(ok_cve(e, retag_m(e, a(e, "cv"), outer(e), cve_t(e))))),
        e.not_(has(e, xx(e), a(e, "dest_type"), "oadopt_m")),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), a(e, "dest_type")), ret_m(e, ok_cve(e, a(e, "cv")))),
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
                        is_equal(e, xx(e), in_(e, "inner"), acc(e, xx(e), a(e, "other"), "leveled_m", "inner")),
                        and_b(
                            e,
                            e.eq(in_(e, "level"), acc(e, xx(e), a(e, "other"), "leveled_m", "level")),
                            _same_set(e, in_(e, "set"), acc(e, xx(e), a(e, "other"), "leveled_m", "set")),
                        ),
                    ),
                )
            ),
        ),
    )
    _bind_impls(e, x, "olev", _under_of(e, in_(e, "inner")))


def _oref(e, x):
    br_t = e.mb.types_bind_result()
    # A reference is the borrow itself (values.atz's `loan_i`): a target refuses to return one from a function.
    x.append(e.impl_interface(e.v("oref"), e.fld(e.v("values"), "loan_i"), p("origin", ty_desc(e, in_(e, "owned")))))
    x.append(
        e.impl_interface(
            e.v("oref"),
            t(e, "oref_m"),
            p("owned", in_(e, "owned")),
            p("inner", in_(e, "inner")),
            p("setter", in_(e, "setter")),
            p("moved", in_(e, "moved")),
            p("gen", in_(e, "gen")),
            p("id", in_(e, "id")),
            p("lvl", in_(e, "lvl")),
        )
    )

    def use_(kind, ret_inner):
        return use_m(e, e.b(True), in_(e, "id"), in_(e, "gen"), empty_path(e), kind, e.int_of(0), ret_inner)

    x.append(
        e.impl_interface(
            e.v("oref"),
            e.fld(e.v("values"), "plain_i"),
            p(
                "plain",
                body(
                    e,
                    e.if_only(in_(e, "moved"), ret_m(e, err_cve(e, loc(e), "use of a moved owned value"))),
                    e.let("__u", use_(e.int_of(0), cve_t(e))),
                    e.ret(ok_cve(e, retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e)))),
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
                (e.eq(a(e, "key"), asp_id(e, "field")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), asp_id(e, "set")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), e.mb.eval_aspect_drop_dynamic_id()), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), asp_id(e, "bind")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), lv(e, "oref_m_id")), e.opt_some(e.mb.types_aspect(), outer(e))),
                *[
                    (e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), aid))), e.opt_some(e.mb.types_aspect(), outer(e)))
                    for aid in ["loan_id", "plain_id"]
                ],
                lunion_dispatch(
                    e, _ref_under(e), e.int_of(1), e.b(True), in_(e, "id"), in_(e, "gen"), empty_path(e), e.int_of(0)
                ),
            ],
            e.if_else(
                in_(e, "moved"), e.opt_none(e.mb.types_aspect()), type_aspect(e, xx(e), _ref_under(e), a(e, "key"))
            ),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        # A reference to an owned value casts to a borrow type over its under (a shared or mutable borrow of the
        # binding), to a level type `L<i>` over it (lifetimes' sets: the binding takes level i, once) and nothing
        # else: as the plain under it could outlive the binding (`can_cast_to` admits the under so the refusal is
        # this type's error, not a generic one).
        e.if_else(
            in_(e, "moved"),
            e.mb.as_(e.b(True), bool_t(e)),
            or_b(
                e,
                or_b(e, _borrow_dest(e, a(e, "dest_type")), _lat_dest(e, a(e, "dest_type"))),
                or_b(
                    e,
                    is_equal(e, xx(e), _ref_under(e), a(e, "dest_type")),
                    type_can_convert(e, xx(e), loc(e), _ref_under(e), a(e, "dest_type")),
                ),
            ),
        ),
        body(
            e,
            e.if_only(in_(e, "moved"), ret_m(e, err_cve(e, loc(e), "use of a moved owned value"))),
            e.if_only(
                _borrow_dest(e, a(e, "dest_type")),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.let("__u", use_(e.v("bk"), cve_t(e))),
                    e.let("du", lb_acc(e, a(e, "dest_type"), "under")),
                    # over the under itself, or over a type it converts to (an upcast), the binding as the root
                    e.let(
                        "uc",
                        e.if_else(
                            is_equal(e, xx(e), _ref_under(e), e.v("du")),
                            retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e)),
                            unwrap_cve_m(
                                e,
                                cast_value(
                                    e, xx(e), loc(e), e.v("du"), retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e))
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
                                    lb_acc(e, a(e, "dest_type"), "has_owned"),
                                    lb_acc(e, a(e, "dest_type"), "owned"),
                                    e.b(True),
                                    e.b(True),
                                    in_(e, "id"),
                                    in_(e, "gen"),
                                    empty_path(e),
                                    e.int_of(0),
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
                    e.let("__u", use_(e.int_of(0), cve_t(e))),
                    e.if_else(
                        e.fld(in_(e, "lvl"), "is_some"),
                        e.if_only(
                            or_b(
                                e,
                                e.not_(e.eq(_lvl_v(e, in_(e, "lvl"), "level"), e.v("ll"))),
                                e.not_(_same_set(e, _lvl_v(e, in_(e, "lvl"), "set"), e.v("ls"))),
                            ),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("lifetime: this owner already has level "),
                                        to_str(e, _lvl_v(e, in_(e, "lvl"), "level")),
                                        e.s(", it cannot also be level "),
                                        to_str(e, e.v("ll")),
                                    ),
                                ),
                            ),
                        ),
                        e.seq(
                            e.let("lg", e.call_m(e.v("ls"), "cur_gen", e.tup())),
                            e.let(
                                "__ln",
                                e.call_m(e.v("ls"), "acquire", e.rec(p("gen", e.v("lg")), p("level", e.v("ll")))),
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
                                        in_(e, "gen"),
                                        in_(e, "id"),
                                        _lvl_some(e, e.v("ls"), e.v("ll"), e.v("lg")),
                                    ),
                                    e.b(True),
                                ),
                            ),
                        ),
                    ),
                    e.let("rv", retag_m(e, a(e, "cv"), _ref_under(e), cve_t(e))),
                    e.let(
                        "uc",
                        e.if_else(
                            is_equal(e, xx(e), _ref_under(e), e.v("lu")),
                            e.v("rv"),
                            unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("lu"), e.v("rv"))),
                        ),
                    ),
                    ret_m(e, ok_cve(e, retag_m(e, e.v("uc"), a(e, "dest_type"), cve_t(e)))),
                ),
            ),
            e.ret(err_cve(e, loc(e), plain_refused(e, in_(e, "owned"), _ref_under(e)))),
        ),
        e.if_else(in_(e, "moved"), e.mb.as_(e.b(False), bool_t(e)), is_equal(e, xx(e), _ref_under(e), a(e, "other"))),
    )
    # Fields: `.raw()` (lifetimes' `braw`: the plain under, unchecked), `.move()` and `.forget()` first; every other
    # field is the under type's, given this reference's provenance.
    x.append(
        e.impl_interface(
            e.v("oref"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.if_only(in_(e, "moved"), ret_m(e, err_cve(e, loc(e), "use of a moved owned value"))),
                    e.if_only(
                        and_b(
                            e,
                            has_b(e, xx(e), cve_type(e, a(e, "key")), e.mb.eval_aspect_string_const()),
                            e.eq(const_str(e, a(e, "key")), e.s("raw")),
                        ),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                raw_method(
                                    e,
                                    _ref_under(e),
                                    a(e, "value"),
                                    e.b(True),
                                    in_(e, "id"),
                                    in_(e, "gen"),
                                    empty_path(e),
                                    e.int_of(0),
                                ),
                            ),
                        ),
                    ),
                    *[
                        e.if_only(
                            and_b(
                                e,
                                has_b(e, xx(e), cve_type(e, a(e, "key")), e.mb.eval_aspect_string_const()),
                                e.eq(const_str(e, a(e, "key")), e.s(key)),
                            ),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    cv_of(
                                        e,
                                        code_none(e, loc(e)),
                                        e.call(
                                            e.eval_builtin("value_object_const"),
                                            e.rec(
                                                p("type", mk(e, obj, p("ref", outer(e)), p("self", a(e, "value")))),
                                                p("data", e.tup()),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        for key, obj in [("move", "omove"), ("forget", "oforget")]
                    ],
                    e.let("uf", lookup(e, xx(e), _ref_under(e), asp_iface(e, "field"))),
                    e.if_only(
                        e.not_(e.fld(e.v("uf"), "is_some")), ret_m(e, err_cve(e, loc(e), "owned value has no fields"))
                    ),
                    e.let("v", retag_m(e, a(e, "value"), _ref_under(e), cve_t(e))),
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
                    e.ret(
                        ok_cve(
                            e,
                            wrap_m(
                                e,
                                e.v("r"),
                                e.int_of(1),
                                e.b(True),
                                in_(e, "id"),
                                in_(e, "gen"),
                                empty_path(e),
                                key_text(e, a(e, "key")),
                                e.int_of(0),
                                cve_t(e),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "type_opt",
                body(
                    e,
                    e.let("uf", lookup(e, xx(e), _ref_under(e), asp_iface(e, "field"))),
                    e.if_only(e.not_(e.fld(e.v("uf"), "is_some")), ret_m(e, e.option_type_lowered_none())),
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
                    e.let("uf", lookup(e, e.v("arg"), _under_x(e, e.v("arg"), in_(e, "owned")), asp_iface(e, "field"))),
                    e.if_only(e.not_(e.fld(e.v("uf"), "is_some")), ret_m(e, e.list_new(e.mb.types_constkey()))),
                    e.ret(bim(e, asp_iface(e, "field"), "keys", e.fld(e.v("uf"), "value"), e.v("arg"))),
                ),
            ),
        )
    )
    # Assigning an owned value: evaluate it, destroy the current value (unless moved), store, and mark live; refused
    # while the binding is borrowed.
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.if_only(
                        e.not_(cve_has(e, a(e, "value"))),
                        ret_m(e, err_cve(e, loc(e), "assigned expression has no value")),
                    ),
                    e.if_only(
                        e.not_(is_equal(e, xx(e), in_(e, "owned"), cve_type(e, a(e, "value")))),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(e.s("only an "), ty_desc(e, in_(e, "owned")), e.s(" value can be assigned here")),
                            ),
                        ),
                    ),
                    e.let("__rd", root_drop_m(e, in_(e, "gen"), in_(e, "id"), "reassigned", cve_t(e))),
                    e.let("ub", lookup(e, xx(e), _ref_under(e), e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("ub"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "owned value cannot be stored")),
                    ),
                    e.let("us", lookup(e, xx(e), _ref_under(e), e.mb.eval_aspect_set())),
                    e.if_only(
                        e.not_(e.fld(e.v("us"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), "owned value is not assignable")),
                    ),
                    e.let("nv", retag_m(e, a(e, "value"), _ref_under(e), cve_t(e))),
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
                    e.let("tmp", binding_use(e, e.fld(e.v("br"), "binding"), consumed(e), code_none(e, loc(e)))),
                    e.let(
                        "c2",
                        e.if_else(
                            in_(e, "moved"),
                            code_none(e, loc(e)),
                            _destroy_m(e, in_(e, "owned"), a(e, "target"), cve_t(e)),
                        ),
                    ),
                    e.let("sv", retag_m(e, a(e, "target"), _ref_under(e), cve_t(e))),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_set(),
                                "set",
                                e.fld(e.v("us"), "value"),
                                rec_xl(e, p("target", e.v("sv")), p("value", e.v("tmp"))),
                            ),
                        ),
                    ),
                    e.if_only(
                        in_(e, "moved"),
                        e.seq(
                            e.let(
                                "__live",
                                setter_set(
                                    e,
                                    in_(e, "setter"),
                                    _obinding(
                                        e,
                                        in_(e, "inner"),
                                        in_(e, "owned"),
                                        e.b(False),
                                        in_(e, "gen"),
                                        in_(e, "id"),
                                        _level_new(e, in_(e, "owned"), cve_t(e)),
                                    ),
                                    e.b(True),
                                ),
                            )
                        ),
                    ),
                    e.let("c12", cat_m(e, e.fld(e.v("br"), "code"), e.v("c2"), cve_t(e))),
                    e.ret(ok_cve(e, cv_no(e, cat_m(e, e.v("c12"), cve_code(e, e.v("r")), cve_t(e))))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("oref"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                e.eresult_err(
                    br_t,
                    loc(e),
                    e.s("a reference to an owned value cannot be bound; borrow it (as ref/mut) or move() it"),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("oref"), e.mb.eval_aspect_drop_dynamic(), p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e))))
        )
    )
    no = e.mb.as_(e.b(False), bool_t(e))
    # `move` yields the owned value, `forget` the plain under value; both mark the binding moved, neither while the
    # binding is borrowed.
    for obj, desc, result in [
        ("omove", "owned move", e.v("owned")),
        ("oforget", "owned forget", _under_of(e, e.v("owned"))),
    ]:
        _move_like(e, x, obj, desc, result, no)


def _move_like(e, x, obj, desc, result, no):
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
                    e.if_only(
                        acc(e, xx(e), e.v("r"), "oref_m", "moved"),
                        ret_m(e, err_cve(e, loc(e), "owned value already moved")),
                    ),
                    e.let("owned", acc(e, xx(e), e.v("r"), "oref_m", "owned")),
                    e.let("gen", acc(e, xx(e), e.v("r"), "oref_m", "gen")),
                    e.let("id", acc(e, xx(e), e.v("r"), "oref_m", "id")),
                    e.let("__rd", root_drop_m(e, e.v("gen"), e.v("id"), "moved", cve_t(e))),
                    e.let("lvl", acc(e, xx(e), e.v("r"), "oref_m", "lvl")),
                    _lvl_release(e, e.v("lvl"), e.v("id"), cve_t(e)),
                    e.let(
                        "__moved",
                        setter_set(
                            e,
                            acc(e, xx(e), e.v("r"), "oref_m", "setter"),
                            _obinding(
                                e,
                                acc(e, xx(e), e.v("r"), "oref_m", "inner"),
                                e.v("owned"),
                                e.b(True),
                                e.v("gen"),
                                e.v("id"),
                                _lvl_none(e),
                            ),
                            e.b(True),
                        ),
                    ),
                    e.ret(ok_cve(e, retag_m(e, in_(e, "self"), result, cve_t(e)))),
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
                or_b(e, has(e, xx(e), a(e, "source_type"), "oref_m"), has(e, xx(e), a(e, "source_type"), "lb_m")),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
            e.if_only(
                has(e, xx(e), a(e, "source_type"), "owned_m"),
                ret_m(
                    e,
                    type_can_cast_from(
                        e, xx(e), loc(e), _under_of(e, in_(e, "owned")), _under_of(e, a(e, "source_type"))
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
            e.if_only(
                or_b(e, has(e, xx(e), e.v("st"), "oref_m"), has(e, xx(e), e.v("st"), "lb_m")),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("own: "),
                            ty_desc(e, e.v("st")),
                            e.s(" already has an owner: move() it, or forget() it where ownership leaves the bindings"),
                        ),
                    ),
                ),
            ),
            e.let(
                "src",
                e.if_else(
                    has(e, xx(e), e.v("st"), "owned_m"),
                    retag_m(e, a(e, "cv"), _under_of(e, e.v("st")), cve_t(e)),
                    a(e, "cv"),
                ),
            ),
            e.let("v", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), _under_of(e, in_(e, "owned")), e.v("src")))),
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
                    is_equal(e, xx(e), in_(e, "owned"), acc(e, xx(e), a(e, "other"), "oadopt_m", "owned")),
                )
            ),
        ),
    )


def _owning(e, x):
    """`destructor.owning({inner, own})`: a const function yielding `{new}`, the owning constructor over the
    constructor type `inner` (a callable type whose call yields a raw value): `new(arg)` calls `inner` with `arg` and
    adopts the result into the owned type (`own` its adopting type), so a collection's `new` yields an owned value
    and nothing adopts at the call site."""
    def_iface(e, x, "oc_m", p("inner", ty(e)), p("own", ty(e)))
    def_obj(e, x, "oc", "owning constructor", e.rec(p("inner", ty(e)), p("own", ty(e))))
    x.append(e.impl_interface(e.v("oc"), t(e, "oc_m"), p("inner", in_(e, "inner")), p("own", in_(e, "own"))))
    self_type(
        e,
        x,
        "oc",
        e.cat(e.s("owning "), ty_desc(e, in_(e, "inner"))),
        rt_dispatch(e, e.mb.types_string(), e.aspect_dispatch(asp_id(e, "function"))),
        can_cast_from_unit(e),
        cast_from_empty(e),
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
                        is_equal(e, xx(e), in_(e, "inner"), acc(e, xx(e), a(e, "other"), "oc_m", "inner")),
                        is_equal(e, xx(e), in_(e, "own"), acc(e, xx(e), a(e, "other"), "oc_m", "own")),
                    ),
                )
            ),
        ),
    )
    rt_lift_impl(e, x, "oc")
    rt_bind_impl(e, x, "oc", e.mb.types_string())
    rt_use_impl(e, x, "oc")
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
                                e.stage(e.call(fn_of(e, e.lower(in_(e, "inner"))), graft(e, a(e, "argument")))),
                            ),
                        ),
                    ),
                    e.let("o", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "own"), e.v("r")))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                unwrap_m(
                                    e,
                                    code_seq(e, cve_code(e, a(e, "function")), cve_code(e, e.v("o"))),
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
            e.not_(cve_has(e, e.v("argv"))), ret_m(e, err_cve(e, loc(e), "destructor.leveled: argument has no value"))
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), "destructor.leveled: argument must be {type, set, level}")),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, e.v("argv")))),
            ),
        ),
    ]
    for name in ["type", "set", "level"]:
        parts.append(e.let(name + "cv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s(name)))))
        parts.append(
            e.if_only(
                e.not_(cve_has(e, e.v(name + "cv"))),
                ret_m(e, err_cve(e, loc(e), "destructor.leveled: " + name + " has no value")),
            )
        )
    parts.extend(const_type_arg(e, "destructor.leveled", e.v("typecv"), "ot"))
    parts.append(
        e.if_only(
            e.not_(has(e, xx(e), e.v("ot"), "owned_m")),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(e.s("destructor.leveled: type must be an owned type, not "), ty_desc(e, e.v("ot"))),
                ),
            ),
        )
    )
    # the set: a constant lifetime set value (a constant object: its data; anything else fails the reinterpretation)
    parts.append(
        e.let(
            "svoc",
            unwrap_m(e, e.call(e.mb.reinterpret(), e.tup(loc(e), cve_value(e, e.v("setcv")), voc_t(e))), cve_t(e)),
        )
    )
    parts.append(
        e.let(
            "ls",
            unwrap_m(
                e, e.call(e.mb.reinterpret(), e.tup(loc(e), e.fld(e.v("svoc"), "data"), lv(e, "lset_t"))), cve_t(e)
            ),
        )
    )
    parts.append(
        e.if_only(
            e.not_(is_const(e, xx(e), cve_type(e, e.v("levelcv")))),
            ret_m(e, err_cve(e, loc(e), "destructor.leveled: level must be a constant integer")),
        )
    )
    parts.append(
        e.let(
            "ld",
            e.call(
                e.eval_builtin("const_numeric_to_double"),
                e.rec(p("xx", xx(e)), p("value", cve_value(e, e.v("levelcv")))),
            ),
        )
    )
    parts.append(e.let("ll", e.mb.as_(e.v("ld"), int_t(e))))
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
                    e.not_(_same_set(e, e.fld(e.fld(e.v("fl"), "value"), "set"), e.v("ls"))),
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
    # The leveled type is made where the caller runs, like destructor.type's.
    parts.append(
        e.ret(
            e.eresult_ok(
                cve_t(e),
                unwrap_cve_m(
                    e,
                    const_eval_in(
                        e,
                        xx(e),
                        loc(e),
                        e.stage(
                            e.rec(
                                p(
                                    "type",
                                    e.mb.as_(
                                        e.call(
                                            e.lower(e.v("olev_new")),
                                            e.rec(
                                                p("inner", e.lower(e.v("ot"))),
                                                p("set", e.lower(e.v("ls"))),
                                                p("level", e.lower(e.v("ll"))),
                                            ),
                                        ),
                                        e.mb.eval_type(),
                                    ),
                                )
                            )
                        ),
                    ),
                ),
            )
        )
    )
    const_fn(e, x, "leveled_b", "destructor.leveled", body(e, *parts))


def _derive_fns(e, x):
    """`destructor.adopt(T)`: `T`'s adopting type `own` (the one `destructor.type` returned beside it; any two are
    the same type when their owned types are), for a container that stores elements as `under` and hands them out as
    borrows or back as owned values. A caller finds `under` through the exported `owned_m` interface."""
    # `destructor.under_of({xx, loc, type})`: the type a value of `type` reads as: an owned type's under, a
    # reference's under (a bound owned value's, a borrow's), any other type itself; for a library taking a value
    # "raw or owned or borrowed" (closure.callback_of).
    fn_def(
        e,
        x,
        TARGET,
        "c_under_of",
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("type", ty(e))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_under_of",
        body(
            e,
            e.if_only(has(e, xx(e), a(e, "type"), "owned_m"), ret_m(e, _under_of(e, a(e, "type")))),
            e.if_only(
                has(e, xx(e), a(e, "type"), "oref_m"),
                ret_m(e, _under_of(e, acc(e, xx(e), a(e, "type"), "oref_m", "owned"))),
            ),
            e.if_only(has(e, xx(e), a(e, "type"), "lb_m"), ret_m(e, lb_acc(e, a(e, "type"), "under"))),
            e.ret(a(e, "type")),
        ),
    )
    fn_def(e, x, TARGET, "c_adopt", ty(e), ty(e))
    fn_impl(e, x, "c_adopt", body(e, e.ret(mk(e, "oadopt", p("owned", e.v("arg"))))))
    # `destructor.owning_of({own, new})`: a host function yielding the owning constructor type over the constructor
    # type `new` (a callable type whose call yields a raw value) for an existing adopting type `own`: its function
    # value (the unit cast to it) calls `new` and adopts the result, so a constructor yields an owned value.
    fn_def(e, x, TARGET, "c_owning_of", e.rec(p("own", ty(e)), p("new", ty(e))), ty(e))
    fn_impl(
        e,
        x,
        "c_owning_of",
        body(e, e.ret(mk(e, "oc", p("inner", e.fld(e.v("arg"), "new")), p("own", e.fld(e.v("arg"), "own"))))),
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
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("under", ty(e)), p("destroy", ty(e))),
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
                        p("destroy", e.call(e.eval_builtin("value_empty"), e.fld(e.v("arg"), "destroy"))),
                    ),
                    e.mb.eval_type(),
                ),
            ),
            e.ret(
                e.rec(
                    p("type", e.v("__ot")),
                    p("own", e.mb.as_(mk(e, "oadopt", p("owned", e.v("__ot"))), e.mb.eval_type())),
                    p("ref", hf_rec(e, "c_ref", p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("__ot")))),
                    p("mut", hf_rec(e, "c_mut", p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("__ot")))),
                )
            ),
        ),
    )


def _octor(e, x, with_new):
    """`destructor.type`: a const function taking `{under, destroy}` as its call argument (so `destroy` may be any
    target function value) and yielding `{type, own, ref, mut}`; with `with_new`, `destructor.owning`, taking
    `{under, destroy, new}` (`new` a constructor type whose call yields a raw `under` value) and yielding `{type,
    own, ref, mut, new}` too: the owning constructor (`oc`) whose call adopts what `new` yields, made here where the
    adopting type is a
    constant."""
    # The destroy function value in the caller's runtime (the one stored representation): a dependency (given as
    # its callable type) as its function value, the unit cast to it; else its type over the target's host object
    # when the type has a runtime form, else the empty value of its type.
    destroy_rt = e.if_else(
        e.lower(e.v("tdyn")),
        e.call(
            e.eval_builtin("value_empty"),
            e.call(e.mb.must_reinterpret(), e.tup(graft(e, e.v("destroy")), e.mb.eval_type())),
        ),
        e.if_else(
            e.lower(e.v("is_type")),
            e.call(e.eval_builtin("value_empty"), e.lower(e.v("dt"))),
            e.if_else(
                e.lower(e.v("has_form")),
                e.call(
                    e.eval_builtin("value_object_const"),
                    e.rec(
                        p("type", e.lower(e.v("dt"))),
                        p(
                            "data",
                            e.call(
                                e.mb.must_reinterpret(),
                                e.tup(graft(e, e.v("destroy")), e.mb.builtin("types", "object")),
                            ),
                        ),
                    ),
                ),
                e.call(e.eval_builtin("value_empty"), e.lower(e.v("dt"))),
            ),
        ),
    )
    label = "destructor.owning" if with_new else "destructor.type"
    new_lets = (
        [
            e.let("newcv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("new")))),
            e.if_only(e.not_(cve_has(e, e.v("newcv"))), ret_m(e, err_cve(e, loc(e), label + ": new has no value"))),
            e.let("oc_new", e.lower(e.fld(e.v("oc"), "new"))),
        ]
        if with_new
        else []
    )
    new_entries = (
        [
            p(
                "new",
                e.call(
                    e.eval_builtin("value_empty"),
                    e.mb.as_(
                        e.call(
                            e.lower(e.v("oc_new")),
                            e.rec(p("inner", graft(e, e.v("newcv"))), p("own", e.v("__own"))),
                        ),
                        e.mb.eval_type(),
                    ),
                ),
            )
        ]
        if with_new
        else []
    )
    const_fn(
        e,
        x,
        "owning_b" if with_new else "octor_b",
        label,
        body(
            e,
            e.let("argv", a(e, "argument")),
            e.if_only(
                e.not_(cve_has(e, e.v("argv"))),
                ret_m(e, err_cve(e, loc(e), label + ": argument has no value")),
            ),
            e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
            e.if_only(
                e.not_(e.fld(e.v("rk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), label + ": argument must be a record")),
            ),
            e.let(
                "fields",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("rk"), "value"),
                    rec_xl(e, p("value", cve_value(e, e.v("argv")))),
                ),
            ),
            e.let("undercv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("under")))),
            e.let("destroy", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("destroy")))),
            *new_lets,
            e.if_only(
                e.not_(cve_has(e, e.v("undercv"))),
                ret_m(e, err_cve(e, loc(e), "destructor.type: under has no value")),
            ),
            e.if_only(
                e.not_(cve_has(e, e.v("destroy"))),
                ret_m(e, err_cve(e, loc(e), "destructor.type: destroy has no value")),
            ),
            e.let("owned_new", e.lower(e.fld(e.v("owned"), "new"))),
            e.let("oadopt_new", e.lower(e.fld(e.v("oadopt"), "new"))),
            e.let("lb_new", e.lower(e.fld(e.v("lborrow"), "new"))),
            e.let("dt0", cve_type(e, e.v("destroy"))),
            # A dependency given as its type: the cve holds a type (its type implements `type`, or is `eval.type`).
            e.let("tk", lookup(e, xx(e), e.v("dt0"), asp_iface(e, "type"))),
            e.let("tdyn", is_equal(e, xx(e), e.v("dt0"), e.mb.eval_type())),
            e.let("is_type", or_b(e, e.fld(e.v("tk"), "is_some"), e.v("tdyn"))),
            # (a type held as a dynamic value, `tdyn`: a same-stage `let` of the caller, is read in the caller's
            # runtime below; its callable check is the drop's)
            e.let(
                "dt",
                e.if_else(
                    e.fld(e.v("tk"), "is_some"),
                    bim(e, asp_iface(e, "type"), "type", e.fld(e.v("tk"), "value"), cve_value(e, e.v("destroy"))),
                    e.v("dt0"),
                ),
            ),
            e.if_only(
                and_b(e, e.not_(e.v("tdyn")), e.not_(has_b(e, xx(e), e.v("dt"), asp_iface(e, "function")))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(label + ": destroy must be a function value or a dependency, not "),
                            ty_desc(e, e.v("dt")),
                        ),
                    ),
                ),
            ),
            e.let("has_form", has_b(e, xx(e), e.v("dt"), asp_iface(e, "consume_dynamic"))),
            # The owned type and its adopting type are made where the caller runs (the inputs may be bindings
            # there, grafted in).
            e.ret(
                e.eresult_ok(
                    cve_t(e),
                    unwrap_cve_m(
                        e,
                        const_eval_in(
                            e,
                            xx(e),
                            loc(e),
                            e.stage(
                                e.mb.labeled(
                                    "__r",
                                    e.seq(
                                        e.let("__u", graft(e, e.v("undercv"))),
                                        e.let(
                                            "__ot",
                                            e.mb.as_(
                                                e.call(
                                                    e.lower(e.v("owned_new")),
                                                    e.rec(
                                                        p("under", e.v("__u")),
                                                        p("destroy", destroy_rt),
                                                    ),
                                                ),
                                                e.mb.eval_type(),
                                            ),
                                        ),
                                        e.let(
                                            "__own",
                                            e.mb.as_(
                                                e.call(e.lower(e.v("oadopt_new")), e.rec(p("owned", e.v("__ot")))),
                                                e.mb.eval_type(),
                                            ),
                                        ),
                                        e.mb.return_to(
                                            "__r",
                                            e.rec(
                                                p("type", e.v("__ot")),
                                                p("own", e.v("__own")),
                                                *[
                                                    p(
                                                        kname,
                                                        e.mb.as_(
                                                            e.call(
                                                                e.lower(e.v("lb_new")),
                                                                e.rec(
                                                                    p("kind", e.int_of(kind)),
                                                                    p("under", e.v("__u")),
                                                                    p("has_owned", e.b(True)),
                                                                    p("owned", e.v("__ot")),
                                                                    p("declared", e.b(True)),
                                                                    p("has_origin", e.b(False)),
                                                                    p("held", e.int_of(0)),
                                                                    p("root", e.int_of(0)),
                                                                    p("gen", e.int_of(0)),
                                                                    p("path", e.list_new(e.mb.types_string())),
                                                                ),
                                                            ),
                                                            e.mb.eval_type(),
                                                        ),
                                                    )
                                                    for kname, kind in [("ref", 0), ("mut", 1)]
                                                ],
                                                *new_entries,
                                            ),
                                        ),
                                    ),
                                )
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    # The borrow machinery is lifetimes.atz's: its tracker, hooks, borrow objects and interfaces are bound here under
    # the names the shared builders (borrows.py) use.
    bind_exports(e, x, e.v("lifetimes"))
    for n in ["ref", "mut"]:
        x.append(e.let("c_" + n, e.fld(e.v("lifetimes"), n)))
    # The lifetime levels (lifetimes.atz's sets): the level type interface `lat_m`, the set type, a binding's level
    # (`lvl`: none, or its set, level and generation in that set) and an aggregate's floor (the highest level of a
    # reference inside it: a holder of the aggregate must sit above it).
    x.append(e.let("lat_m", e.rec(p("type", e.fld(e.v("lifetimes"), "lat_m")))))
    x.append(e.let("lat_m_id", e.fld(e.v("lifetimes"), "lat_m_id")))
    x.append(e.let("lset_t", e.fld(e.v("lifetimes"), "lset")))
    x.append(e.let("lvl_rec_t", e.rec(p("set", e.v("lset_t")), p("level", int_t(e)), p("gen", int_t(e)))))
    x.append(e.let("lvl_t", e.call(e.mb.types_option(), e.v("lvl_rec_t"))))
    x.append(e.let("floor_rec_t", e.rec(p("set", e.v("lset_t")), p("level", int_t(e)))))
    x.append(e.let("floor_t", e.call(e.mb.types_option(), e.v("floor_rec_t"))))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(e, x, "owned_m", p("under", ty(e)), p("destroy", e.mb.eval_value()))
    def_iface(e, x, "leveled_m", p("inner", ty(e)), p("set", e.v("lset_t")), p("level", int_t(e)))
    def_iface(e, x, "levels_m", p("floor", e.v("floor_t")))
    gen_id = [p("gen", int_t(e)), p("id", int_t(e)), p("lvl", e.v("lvl_t"))]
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
    def_obj(e, x, "owned", "owned type", e.rec(p("under", ty(e)), p("destroy", e.mb.eval_value())))
    def_obj(e, x, "olev", "leveled owned type", e.rec(p("inner", ty(e)), p("set", e.v("lset_t")), p("level", int_t(e))))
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
        e.rec(p("owned", ty(e)), p("inner", binding_t(e)), p("setter", setter_t(e)), p("moved", bool_t(e)), *gen_id),
    )
    def_obj(e, x, "omove", "owned move", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    def_obj(e, x, "oforget", "owned forget", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    for f, ft in [("inner", binding_t(e)), ("moved", bool_t(e)), ("gen", int_t(e)), ("lvl", e.v("lvl_t"))]:
        x.append(e.method_impl(e.v("obinding"), f, e.tup(), e.option_type_some(ft), e.stage(in_(e, f))))
    _host_fns(e, x)
    _floor_join_fn(e, x)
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
    _octor(e, x, False)
    _octor(e, x, True)
    x.append(e.finish(e.v("d")))
    exported = [
        "type",
        "ref",
        "mut",
        "adopt",
        "under_of",
        "owned_of",
        "owning_of",
        "owning",
        "owned_m",
        "leveled",
        "lb_m",
        "lat_m",
        "levels_m",
        "levels_m_id",
        "floor_t",
        "floor_rec_t",
        "floor_join",
    ]
    x.append(
        e.ret(
            e.rec(
                p("type", e.fld(e.v("octor_b"), "func")),
                p("ref", e.v("c_ref")),
                p("mut", e.v("c_mut")),
                p("adopt", e.v("c_adopt")),
                p("under_of", e.v("c_under_of")),
                p("owned_of", e.v("c_owned_of")),
                p("owning_of", e.v("c_owning_of")),
                p("owning", e.fld(e.v("owning_b"), "func")),
                p("owned_m", t(e, "owned_m")),
                p("leveled", e.fld(e.v("leveled_b"), "func")),
                p("lb_m", t(e, "lb_m")),
                p("lat_m", t(e, "lat_m")),
                p("levels_m", t(e, "levels_m")),
                p("levels_m_id", e.v("levels_m_id")),
                p("floor_t", e.v("floor_t")),
                p("floor_rec_t", e.v("floor_rec_t")),
                p("floor_join", e.v("c_floor_join")),
            )
        )
    )

    top = []
    top.append(e.let("k", e.lower(e.mb.seq(x))))
    top.append(e.ret(e.rec(*[p(n, e.fld(e.v("k"), n)) for n in exported])))
    return top
