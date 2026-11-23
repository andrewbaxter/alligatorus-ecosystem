"""Builders of the binding of a tagged value (a union, an option: a tuple of a tag and the parts its payloads are stored
in, one storage holding the payload whole) whose payloads drop, shared by union.py and option.py: a module calls
`bound(e, sh, x)` among its objects and `bound_type(e, sh, x)` among its type's impls, `sh` the `Shape` telling how to
read its type's variants.

Storage and ownership are separate. The storage is the tuple, all plain values: a bound tagged value binds it through
the tuple's own (plain) binding, so a parameter's binding is a view of its slots and emits no code. The ownership is the
tagged binding's own: it keeps the variants the value may be (`active`) and, per variant, whether its payload was moved
out (`moved`, meaningful only for a variant whose payload drops: one that doesn't is never pending a drop, so nothing
marks it); a payload that drops and was not moved is pending its drop, and borrows register against the binding itself
(a root in the borrow tracker). A use is a reference to the binding: matched, a case's extraction narrows it to the
case's variant and reads the payload from its storage; a payload that drops is handed to the case as an owned value, the
variant marked moved. Taken whole it reads the tuple and marks every variant whose payload drops moved; borrowed (cast
to a borrow type over its tuple, lifetimes.atz) it reads the tuple in place under the borrow; dropped (at its scope's
end, or now by the reference's `.drop()`), the payload of each active variant that drops and was not moved is read from
its parts and dropped under the test of the tag. Matching, taking, assigning and dropping it are uses checked against
the borrows of it."""

from .. import target_mb as tm
from ..eco_mb import p
from ..memory.borrows import (
    bk,
    cast_held,
    drop_value,
    empty_path,
    is_lb_over,
    is_owner_over,
    lb,
    lb_acc,
    ref_make_er,
    origin_of,
    root_drop_m,
    rref,
    rstate_t,
    slot_retagged,
    state_copy,
    states_merge,
    tr,
    use_m,
)
from ..target_mb import (
    drop_id,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    body,
    bool_t,
    cast_to_panic,
    cast_value,
    code_none,
    code_seq,
    code_t,
    const_eval_in,
    count_let,
    cv_no,
    cv_of,
    cve_code,
    cve_value,
    cve_t,
    def_iface,
    def_obj,
    graft,
    has,
    in_,
    int_t,
    is_equal,
    key_eq,
    key_str,
    loc,
    lookup,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    retag_values,
    self_type,
    t,
    ty,
    ty_desc,
    unwrap_m,
    xx,
)


class Shape:
    """How a tagged type reads: `f(e, ty, field)` (with the method's `xx`) and `f_bare(e, ty, field)` (without) read
    the field of the type object `ty`: `names` (constkeys, the variants in order), `pooled` (each variant's slots'
    part indices, an option: none for a variant without storage), `drops` (each variant's payload drops), `elems`
    (each variant's payload type), `i32`, `unit`, `pt` (the tuple); `tag_test(e, tag_cv, ty, index, ret_t)` stages
    the test of the tag code value against a variant index (a host int) as a code value (errors leaving as `ret_t`);
    `pair_in(e)` is the tuple type inside the type's own methods; `obj` names the module's type object."""

    def __init__(self, obj, f, f_bare, tag_test, pair_in):
        self.obj = obj
        self.f = f
        self.f_bare = f_bare
        self.tag_test = tag_test
        self.pair_in = pair_in


def component(e, pair_cv, index_expr, ret_t):
    """The component `index_expr` (a host int: a component index plus one, after the tag) of the tuple `pair_cv`,
    projected (the tuple's record aspect: reading it takes nothing else out of the tuple, whose other components
    belong to inactive variants); its errors leave the method as an eresult of `ret_t`."""
    return unwrap_m(e, e.call_m(tm.composite_parts(e, pair_cv, "record"), "get", tm.index_key(e, index_expr)), ret_t)


def _storage_view(e, ty_, parts):
    """The value of `ty_` held whole in the storage, the one part of `parts` (the target's `union_view`)."""
    return e.call(
        e.lower(e.fld(e.v("lib"), "union_view")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("ty", ty_), p("cv", e.call_m(parts, "get", e.int_of(0)))),
    )


def storage_store(e, storage_t, cv_opt):
    """The storage `storage_t` holding the payload `cv_opt` (an option of a code value; none: the storage's zero), the
    target's `union_store`: an eresult(cve)."""
    return e.call(
        e.lower(e.fld(e.v("lib"), "union_store")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("ty", storage_t), p("cv", cv_opt)),
    )


def storage_type(e, elems):
    """The storage type for the payload types `elems` (a host list), the target's `union_storage`."""
    return e.call(e.lower(e.fld(e.v("lib"), "union_storage")), e.rec(p("xx", xx(e)), p("elems", elems)))


def payload_of(e, sh, ut, pair_cv, vix, ret_t):
    """The payload of the variant `vix` (a host int) of the tagged type `ut` in its tuple `pair_cv`: the unit (no code)
    for a variant without storage, else the payload read from its parts (code values of the tuple's components named by
    `pooled`: the storage, `_storage_view`), a value of the payload type; errors leave the method as an eresult of
    `ret_t`."""
    return e.match_of(
        e.call_m(sh.f(e, ut, "pooled"), "get", vix),
        "__pl",
        None,
        p("none", cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("value_empty"), sh.f(e, ut, "unit")))),
        p(
            "some",
            e.mb.labeled(
                "__po",
                e.seq(
                    e.let("__pps", tm.composite_parts(e, pair_cv, "record")),
                    e.let("__pls", e.list_new(cve_t(e))),
                    e.foreach(
                        e.v("__pl"),
                        "__pj",
                        e.push(
                            e.v("__pls"),
                            unwrap_m(
                                e,
                                e.call_m(
                                    e.v("__pps"),
                                    "get",
                                    tm.index_key(e, e.mb.operator_add(e.v("__pj"), e.int_of(1))),
                                ),
                                ret_t,
                            ),
                        ),
                    ),
                    e.mb.return_to("__po", _storage_view(e, e.call_m(sh.f(e, ut, "elems"), "get", vix), e.v("__pls"))),
                ),
            ),
        ),
    )


def _codes(e, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def _bt(e):
    return e.mb.eval_binding()


def _st(e):
    return e.mb.builtin("eval", "binding_setter")


def _ub_new(e, ut, pair, active, moved, st, id_):
    return mk(
        e,
        "ubinding",
        p("ut", ut),
        p("pair", pair),
        p("active", active),
        p("moved", moved),
        p("st", st),
        p("id", id_),
    )


def _ub_with(e, ub, pair, active, moved):
    """The union binding `ub` with a new storage binding and variant state: the same root (its type, tracker state
    and id)."""
    return _ub_new(
        e,
        e.call_m(ub, "ut", e.tup()),
        pair,
        active,
        moved,
        e.call_m(ub, "st", e.tup()),
        e.call_m(ub, "id", e.tup()),
    )


def _ub_origin(e, ub, setter):
    """The provenance of a reference to the union binding `ub`: the binding as the root, reached through `setter`
    (the reference's handle)."""
    return origin_of(e, rref(e, e.call_m(ub, "id", e.tup()), setter))


def _ub_use(e, ub, kind, ret_t):
    """Statement, inside a `uref` method: a `kind` use of the union binding `ub` (a temporary one, checked against
    the borrows of it)."""
    return e.let(
        "__u",
        use_m(e, _ub_origin(e, ub, in_(e, "setter")), empty_path(e), kind, e.opt_none(int_t(e)), ret_t, "union use"),
    )


def _ub_get(e, ret_t):
    """Inside a `uref` method (errors leaving as `ret_t`): statements binding `ub` to the union binding the
    reference's handle leads to in the method's context (the current fork's own); a handle leading nowhere (the
    binding left its scope, or was consumed) is the error."""
    return [
        e.let(
            "ub",
            e.match_of(
                tm.setter_get(e, in_(e, "setter")),
                "__g",
                None,
                p(
                    "none",
                    tm.ret_m(
                        e, e.eresult_err(ret_t, loc(e), e.s("union reference: its binding is no longer in scope"))
                    ),
                ),
                p("some", reinterpret(e, e.v("__g"), "ubinding")),
            ),
        )
    ]


def _ub_mark(e, active, moved, drop_modified):
    """Inside a `uref` method: the setting (whether the handle led somewhere) of the tracker state of the referenced
    binding as it is now (`gb`): its active variants `active(gb)` and moved flags `moved(gb)`, the storage binding
    kept."""
    return e.match_of(
        tm.setter_get(e, in_(e, "setter")),
        "__g",
        None,
        p("none", e.mb.as_(e.b(False), bool_t(e))),
        p(
            "some",
            e.mb.labeled(
                "__mkb",
                e.seq(
                    e.let("gb", reinterpret(e, e.v("__g"), "ubinding")),
                    e.mb.return_to(
                        "__mkb",
                        _set_through(
                            e,
                            in_(e, "setter"),
                            _ub_with(
                                e, e.v("gb"), e.call_m(e.v("gb"), "pair", e.tup()), active(e.v("gb")), moved(e.v("gb"))
                            ),
                            e.mb.as_(e.b(drop_modified), bool_t(e)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _usetter(e):
    """Inside a `uref` method: the handle to the storage binding of the referenced binding."""
    return mk(e, "usetter", p("setter", in_(e, "setter")))


def _use(e, binding, setter, ret_t):
    """Inside a method yielding an eresult of `ret_t`: the use of `binding` through `setter` (its errors leave)."""
    return unwrap_m(
        e,
        bim(
            e,
            _bt(e),
            "use",
            binding,
            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("setter", setter), p("code", code_none(e, loc(e)))),
        ),
        ret_t,
    )


def _set_through(e, setter, binding, drop_modified):
    return bim(
        e,
        _st(e),
        "set",
        setter,
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("new_binding", binding), p("drop_modified", drop_modified)),
    )


def _consumed(e):
    return e.call(e.mb.eval_binding_setter_consumed(), e.tup())


def _per_variant(e, sh, ut, value, lbl):
    """A list with `value(i)` (a bool) for every variant index `i` of `ut` (a valued block labeled `lbl`)."""
    return e.mb.labeled(
        lbl,
        e.seq(
            e.let(lbl + "_l", e.list_new(bool_t(e))),
            count_let(e, lbl + "_i"),
            e.foreach(
                sh.f(e, ut, "names"),
                "_",
                e.seq(
                    e.push(e.v(lbl + "_l"), value(e.fld(e.v(lbl + "_i"), "v"))),
                    e.incr(e.fld(e.v(lbl + "_i"), "v")),
                ),
            ),
            e.mb.return_to(lbl, e.v(lbl + "_l")),
        ),
    )


def _active_all(e, sh, ut):
    """Every variant index of `ut`."""
    return e.mb.labeled(
        "aa",
        e.seq(
            e.let("aal", e.list_new(int_t(e))),
            count_let(e, "aai"),
            e.foreach(
                sh.f(e, ut, "names"),
                "_",
                e.seq(e.push(e.v("aal"), e.fld(e.v("aai"), "v")), e.incr(e.fld(e.v("aai"), "v"))),
            ),
            e.mb.return_to("aa", e.v("aal")),
        ),
    )


def _bound_of(e, sh, ut, br, br_t):
    """The bind result (an eresult of `br_t`) of the union binding over the tuple's binding of the bind result `br`,
    every variant active and none moved, its code `br`'s."""
    return e.eresult_ok(
        br_t,
        e.call(
            e.mb.eval_bind_result(),
            e.rec(
                p("code", e.fld(br, "code")),
                p(
                    "binding",
                    _ub_new(
                        e,
                        ut,
                        e.fld(br, "binding"),
                        _active_all(e, sh, ut),
                        _per_variant(e, sh, ut, lambda i: e.mb.as_(e.b(False), bool_t(e)), "mn"),
                        e.call_m(tr(e), "state_new", e.tup()),
                        e.call_m(tr(e), "next_id", e.tup()),
                    ),
                ),
            ),
        ),
    )


def bound(e, sh, x):
    """The union binding `ubinding{ut, pair, active, moved, st, id}` of a union whose payloads drop, its use's
    reference type `uref{ut, setter}` and the storage setter `usetter{setter}`. `pair` is the plain binding of the tuple
    (the storage); `active` the variants the value may be (every one when bound; the one a match case extracts, there);
    `moved` whether each variant's payload was moved out (by a match, or with the whole value; only a variant whose
    payload drops is ever marked); `st` and `id` make it a root in the borrow tracker (lifetimes.atz, `root_m`: its own
    state of live borrows, its id): a borrow of the union registers against it, and matching, taking whole, assigning and dropping the binding are uses checked against
    the live borrows (a match that moves a payload out, and taking it whole, are mutable uses; the test of a tag and the
    extraction of a payload that does not drop are shared).

    A use is the reference (no runtime value) carrying only the handle to the binding: each operation reads the binding
    through it in its own context, so a match case (a fork of the scope the reference was read in) works on its own
    copy, and the storage's setter is a handle through the union's. Matched, a case's extraction narrows the binding to
    its variant and reads the payload from its parts; a payload that drops is handed out as an owned value (a
    temporary the case binds) and its variant marked moved, refused when it was moved already; taken whole (converted to
    the union type, bound, passed) it reads the tuple and marks every variant whose payload drops moved, refused when an
    active variant was moved; assigned, the old value's live payload drops and the new value binds. Dropping the binding
    drops, for each active variant whose payload drops and was not moved, its payload rebuilt from the slots when the
    tag is that variant. Branches merge their active sets and their storage; a variant's moved flag merges over the
    branches where the variant is active, which must agree."""
    bt = _bt(e)
    st = _st(e)
    ints_t = e.list_type(int_t(e))
    bools_t = e.list_type(bool_t(e))
    def_obj(
        e,
        x,
        "ubinding",
        "union binding",
        e.rec(
            p("ut", ty(e)),
            p("pair", bt),
            p("active", ints_t),
            p("moved", bools_t),
            p("st", rstate_t(e, module=True)),
            p("id", int_t(e)),
        ),
    )
    tm.accessor(e, x, "ubinding", "ut", ty(e))
    tm.accessor(e, x, "ubinding", "pair", bt)
    tm.accessor(e, x, "ubinding", "active", ints_t)
    tm.accessor(e, x, "ubinding", "moved", bools_t)
    tm.accessor(e, x, "ubinding", "st", rstate_t(e, module=True))
    tm.accessor(e, x, "ubinding", "id", int_t(e))
    x.append(e.impl_interface(e.v("ubinding"), t(e, "root_m"), p("tracked", in_(e, "st"))))
    def_obj(e, x, "usetter", "union storage setter", e.rec(p("setter", st)))
    x.append(
        e.impl_interface(
            e.v("usetter"),
            st,
            p(
                "get",
                e.match_of(
                    tm.setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.opt_none(bt)),
                    p("some", e.opt_some(bt, e.call_m(reinterpret(e, e.v("__g"), "ubinding"), "pair", e.tup()))),
                ),
            ),
            # the binding as it is now keeps its tracker state
            p(
                "set",
                e.match_of(
                    tm.setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.mb.as_(e.b(False), bool_t(e))),
                    p(
                        "some",
                        e.mb.labeled(
                            "us",
                            e.seq(
                                e.let("gb", reinterpret(e, e.v("__g"), "ubinding")),
                                e.mb.return_to(
                                    "us",
                                    _set_through(
                                        e,
                                        in_(e, "setter"),
                                        _ub_with(
                                            e,
                                            e.v("gb"),
                                            a(e, "new_binding"),
                                            e.call_m(e.v("gb"), "active", e.tup()),
                                            e.call_m(e.v("gb"), "moved", e.tup()),
                                        ),
                                        a(e, "drop_modified"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    def_iface(e, x, "uref_m", p("ut", ty(e)))
    def_obj(e, x, "uref", "union reference", e.rec(p("ut", ty(e)), p("setter", st)))
    x.append(e.impl_interface(e.v("uref"), t(e, "uref_m"), p("ut", in_(e, "ut"))))

    def rec_xl(*fields):
        return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)

    def has_int(list_, v, lbl):
        return tm.any_of(e, list_, lbl + "_q", e.eq(e.v(lbl + "_q"), v), lbl)

    def merge_moved():
        """Inside the union binding's merge: `mmoved`, each variant's moved flag over the branches where the variant
        is active (this branch's own when none is), which must agree."""
        return [
            e.let("mmoved", e.list_new(bool_t(e))),
            count_let(e, "mvi"),
            e.foreach(
                in_(e, "moved"),
                "mself",
                e.seq(
                    e.let("vi", e.fld(e.v("mvi"), "v")),
                    e.let("mf", e.rec(p("set", e.mb.as_(e.b(False), bool_t(e))), p("v", e.v("mself")))),
                    e.if_only(
                        has_int(in_(e, "active"), e.v("vi"), "ma_self"),
                        e.mb.set(e.fld(e.v("mf"), "set"), e.mb.as_(e.b(True), bool_t(e))),
                    ),
                    e.foreach(
                        e.v("obs"),
                        "ob",
                        e.if_only(
                            has_int(e.call_m(e.v("ob"), "active", e.tup()), e.v("vi"), "ma_other"),
                            e.seq(
                                e.let("om", e.call_m(e.call_m(e.v("ob"), "moved", e.tup()), "get", e.v("vi"))),
                                e.if_else(
                                    e.fld(e.v("mf"), "set"),
                                    e.if_only(
                                        e.not_(e.eq(e.v("om"), e.fld(e.v("mf"), "v"))),
                                        tm.ret_m(
                                            e,
                                            e.eresult_err(
                                                bt,
                                                loc(e),
                                                e.cat(
                                                    e.s("owned payload "),
                                                    tm.key_str(
                                                        e, e.call_m(sh.f(e, in_(e, "ut"), "names"), "get", e.v("vi"))
                                                    ),
                                                    e.s(" of "),
                                                    ty_desc(e, in_(e, "ut")),
                                                    e.s(" moved in some branches but not others"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    e.seq(
                                        e.mb.set(e.fld(e.v("mf"), "set"), e.mb.as_(e.b(True), bool_t(e))),
                                        e.mb.set(e.fld(e.v("mf"), "v"), e.v("om")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.push(e.v("mmoved"), e.fld(e.v("mf"), "v")),
                    e.incr(e.fld(e.v("mvi"), "v")),
                ),
            ),
        ]

    x.append(
        e.impl_interface(
            e.v("ubinding"),
            bt,
            p(
                "use",
                e.seq(
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            cv_of(
                                e,
                                a(e, "code"),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    e.mb.as_(
                                        mk(e, "uref", p("ut", in_(e, "ut")), p("setter", a(e, "setter"))),
                                        e.mb.eval_type(),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            # dropped: refused while borrowed; then the live payloads, by the tag
            p(
                "drop",
                body(
                    e,
                    e.let("__rd", root_drop_m(e, in_(e, "st"), "dropped (union binding)", code_t(e))),
                    *_ub_drop_live(e, sh, lambda f: in_(e, f), code_t(e)),
                    e.ret(_ub_codes(e, e.v("dcodes"))),
                ),
            ),
            p(
                "fork",
                _ub_new(
                    e,
                    in_(e, "ut"),
                    tm.fork_inner(e, bt, in_(e, "pair")),
                    in_(e, "active"),
                    in_(e, "moved"),
                    state_copy(e, in_(e, "st")),
                    in_(e, "id"),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("obs", e.list_new(tm.lt(e, "ubinding"))),
                    e.let("opairs", e.list_new(bt)),
                    e.let("mact", e.list_new(int_t(e))),
                    e.foreach(in_(e, "active"), "sa", e.push(e.v("mact"), e.v("sa"))),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.seq(
                            e.let("ob", reinterpret(e, e.v("o"), "ubinding")),
                            e.push(e.v("obs"), e.v("ob")),
                            e.push(e.v("opairs"), e.call_m(e.v("ob"), "pair", e.tup())),
                            e.foreach(
                                e.call_m(e.v("ob"), "active", e.tup()),
                                "oa",
                                e.if_only(
                                    e.not_(has_int(e.v("mact"), e.v("oa"), "ct_merged")),
                                    e.push(e.v("mact"), e.v("oa")),
                                ),
                            ),
                        ),
                    ),
                    *merge_moved(),
                    e.let(
                        "mpair",
                        unwrap_m(e, bim(e, bt, "merge", in_(e, "pair"), rec_xl(p("others", e.v("opairs")))), bt),
                    ),
                    *states_merge(e, in_(e, "st"), a(e, "others"), "ubinding", "mst"),
                    e.ret(
                        e.eresult_ok(
                            bt,
                            _ub_new(
                                e, in_(e, "ut"), e.v("mpair"), e.v("mact"), e.v("mmoved"), e.v("mst"), in_(e, "id")
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _bound_ref(e, sh, x)


def _ub_codes(e, codes):
    """The target's sequence of the code list `codes` (an eresult of a code)."""
    return bim(
        e,
        e.mb.eval_target(),
        "seq",
        e.fld(xx(e), "target"),
        e.rec(p("loc", loc(e)), p("entries", codes)),
    )


def _ub_drop_live(e, sh, field, ret_t):
    """Statements binding `dcodes`, the drops of a union binding's live payloads (`field(name)` reads the binding's
    fields): for each active variant whose payload drops and was not moved, the payload rebuilt from the slots and
    dropped, under the test of the tag against its variant; errors leave as `ret_t`."""
    ut = field("ut")
    return [
        e.let("dcodes", e.list_new(code_t(e))),
        e.foreach(
            field("active"),
            "aj",
            e.if_only(
                and_b(
                    e,
                    e.call_m(sh.f(e, ut, "drops"), "get", e.v("aj")),
                    e.not_(e.call_m(field("moved"), "get", e.v("aj"))),
                ),
                e.seq(
                    e.let("dpv", _use(e, field("pair"), _consumed(e), ret_t)),
                    e.let("dpay", payload_of(e, sh, ut, e.v("dpv"), e.v("aj"), ret_t)),
                    e.let("pdc", unwrap_m(e, drop_value(e, e.v("dpay")), ret_t)),
                    e.let("pcond", sh.tag_test(e, component(e, e.v("dpv"), e.int_of(0), ret_t), ut, e.v("aj"), ret_t)),
                    e.let(
                        "pst",
                        unwrap_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(e.if_only(graft(e, e.v("pcond")), e.seq(graft(e, cv_no(e, e.v("pdc")))))),
                            ),
                            ret_t,
                        ),
                    ),
                    e.push(e.v("dcodes"), cve_code(e, e.v("pst"))),
                ),
            ),
        ),
    ]


def _refuse_moved(e, sh, ub, ret_t, what):
    """Inside a `uref` method: statement leaving with the error (an eresult of `ret_t`) when an active variant of the
    union binding `ub` was moved out; `what` ends the message (the use refused)."""
    ut = in_(e, "ut")
    return e.foreach(
        e.call_m(ub, "active", e.tup()),
        "rmv",
        e.if_only(
            e.call_m(e.call_m(ub, "moved", e.tup()), "get", e.v("rmv")),
            tm.ret_m(
                e,
                e.eresult_err(
                    ret_t,
                    loc(e),
                    e.cat(
                        e.s("the payload of "),
                        tm.key_str(e, e.call_m(sh.f(e, ut, "names"), "get", e.v("rmv"))),
                        e.s(" was moved out of this "),
                        ty_desc(e, ut),
                        e.s(what),
                    ),
                ),
            ),
        ),
    )


def _uref_take(e, sh, ret_t):
    """Inside a `uref` method: statements binding `ub` and `uv`, the union value the reference loads whole (a
    mutable use of the binding, refused when an active variant was moved out): the tuple read from the storage
    binding and viewed as the union; every variant whose payload drops is marked moved (the binding holds nothing
    to drop after)."""
    ut = in_(e, "ut")
    return [
        *_ub_get(e, ret_t),
        _ub_use(e, e.v("ub"), bk(e, True), ret_t),
        _refuse_moved(e, sh, e.v("ub"), ret_t, ": the union can't be taken whole"),
        e.let("tpv", _use(e, e.call_m(e.v("ub"), "pair", e.tup()), _usetter(e), ret_t)),
        e.let(
            "__mk",
            _ub_mark(
                e,
                lambda gb: e.call_m(gb, "active", e.tup()),
                lambda gb: _per_variant(e, sh, ut, lambda i: e.call_m(sh.f(e, ut, "drops"), "get", i), "mall"),
                True,
            ),
        ),
        e.let("uv", retag_values(e, e.v("tpv"), ut)),
    ]


def bound_type(e, sh, x):
    """The union type's `bind`, `initial_bind` and drop when a payload drops (its dispatch routes them here only
    then): the tuple's plain binding, taken over as the union binding (a parameter's emits no code: it is a view of
    the slots plus the tracker state); a dropped value is bound and its binding dropped."""
    br_t = e.mb.types_bind_result()

    def pair_bind(cv, ret_t):
        return unwrap_m(
            e,
            bim(
                e,
                e.mb.eval_aspect_bind(),
                "bind",
                e.fld(lookup(e, xx(e), sh.pair_in(e), e.mb.eval_aspect_bind()), "value"),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", retag_values(e, cv, sh.pair_in(e)))),
            ),
            ret_t,
        )

    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(e, e.let("ubr", pair_bind(a(e, "cv"), br_t)), e.ret(_bound_of(e, sh, outer(e), e.v("ubr"), br_t))),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    e.let(
                        "uib",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_initial_bind(),
                                "initial_bind",
                                e.fld(lookup(e, xx(e), sh.pair_in(e), e.mb.eval_aspect_initial_bind()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p(
                                        "slot",
                                        slot_retagged(e, sh.pair_in(e)),
                                    ),
                                ),
                            ),
                            _bt(e),
                        ),
                    ),
                    e.let("ibr", e.rec(p("code", code_none(e, loc(e))), p("binding", e.v("uib")))),
                    e.let(
                        "ibound",
                        unwrap_m(e, _bound_of(e, sh, outer(e), e.v("ibr"), br_t), _bt(e)),
                    ),
                    e.ret(e.eresult_ok(_bt(e), e.fld(e.v("ibound"), "binding"))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    e.let("dbr", pair_bind(a(e, "cv"), code_t(e))),
                    e.let(
                        "dub",
                        unwrap_m(e, _bound_of(e, sh, outer(e), e.v("dbr"), br_t), code_t(e)),
                    ),
                    e.let(
                        "ddc",
                        unwrap_m(
                            e,
                            bim(
                                e, _bt(e), "drop", e.fld(e.v("dub"), "binding"), e.rec(p("xx", xx(e)), p("loc", loc(e)))
                            ),
                            code_t(e),
                        ),
                    ),
                    e.ret(code_seq(e, e.fld(e.v("dub"), "code"), e.v("ddc"))),
                ),
            ),
        )
    )


def raw_set_impl(e, sh, x):
    """The union type's assignment (its dispatch routes `set` here when a payload drops): a place of the union type
    itself is a raw place (a bound union is assigned through its reference, `uref`; an element in its container's
    storage through its view; a mutable borrow's place through the borrow): refused (`raw_place_refused`)."""
    x.append(e.impl_interface(e.v(sh.obj), e.mb.eval_aspect_set(), p("set", tm.raw_place_refused(e, outer(e)))))


def elem_impl(e, sh, x):
    """values.atz's element aspect of the union type (its dispatch routes it here when a payload drops): used in
    its container's storage, the element is its view (elem-view.atz: `match` on it borrows the payload in place); put,
    the value (cast to the union: a binding's use moves) is put as its tuple; taken, the place is read as the union
    value."""
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.v("elem_i"),
            p(
                "use",
                body(
                    e,
                    e.ret(
                        ok_cve(e, retag_values(e, a(e, "cv"), e.call(e.lower(e.fld(e.v("elem_view"), "of")), outer(e))))
                    ),
                ),
            ),
            p(
                "put",
                body(
                    e,
                    e.let("uv", unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")), e.mb.types_cve())),
                    e.ret(
                        e.call(
                            e.lower(e.fld(e.v("values"), "elem_put_fn")),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("place", retag_values(e, a(e, "place"), sh.pair_in(e))),
                                p("cv", retag_values(e, e.v("uv"), sh.pair_in(e))),
                            ),
                        )
                    ),
                ),
            ),
            p("take", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
        )
    )


def _bound_ref(e, sh, x):
    """The `uref` type's aspects (see `bound`)."""
    br_t = e.mb.types_bind_result()
    ut = in_(e, "ut")
    ub = e.v("ub")
    self_type(
        e,
        x,
        "uref",
        e.cat(e.s("reference to "), ty_desc(e, ut)),
        e.mb.if_of(
            [
                (e.eq(a(e, "key"), k), e.opt_some(e.mb.types_aspect(), outer(e)))
                for k in [
                    asp_id(e, "union"),
                    asp_id(e, "field"),
                    asp_id(e, "bind"),
                    asp_id(e, "set"),
                    asp_id(e, "field"),
                    drop_id(e),
                    lv(e, "uref_m_id"),
                ]
            ],
            e.opt_none(e.mb.types_aspect()),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        tm.cast_from_panic(e),
        # taken as the union itself (a parameter, a return, a store): loaded whole; as a borrow type over what the
        # union reads as (its tuple: lifetimes' `owner_m`): borrowed in place
        or_b(e, is_equal(e, xx(e), ut, a(e, "dest_type")), is_lb_over(e, ut, a(e, "dest_type"))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), ut, a(e, "dest_type")),
                e.seq(*_uref_take(e, sh, cve_t(e)), tm.ret_m(e, ok_cve(e, e.v("uv")))),
            ),
            e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
            *_ub_get(e, cve_t(e)),
            _ub_use(e, ub, e.v("bk"), cve_t(e)),
            _refuse_moved(e, sh, ub, cve_t(e), " (by a match): nothing to borrow"),
            e.let("uv", retag_values(e, _use(e, e.call_m(ub, "pair", e.tup()), _usetter(e), cve_t(e)), ut)),
            e.let("du", lb_acc(e, a(e, "dest_type"), "under")),
            # the borrow is the address of the union's place (read as the borrow's under: itself, what it reads as,
            # or a type it converts to)
            e.let(
                "uc",
                unwrap_m(
                    e,
                    ref_make_er(
                        e,
                        e.v("du"),
                        e.if_else(
                            or_b(e, is_equal(e, xx(e), ut, e.v("du")), is_owner_over(e, ut, e.v("du"))),
                            retag_values(e, e.v("uv"), e.v("du")),
                            unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("du"), e.v("uv")), cve_t(e)),
                        ),
                        e.v("bk"),
                    ),
                    cve_t(e),
                ),
            ),
            e.let(
                "blt",
                lb(
                    e,
                    e.v("bk"),
                    e.v("du"),
                    lb_acc(e, a(e, "dest_type"), "owned"),
                    e.b(True),
                    _ub_origin(e, ub, in_(e, "setter")),
                    empty_path(e),
                    cast_held(
                        e, e.v("bk"), rref(e, e.call_m(ub, "id", e.tup()), in_(e, "setter")), empty_path(e), cve_t(e)
                    ),
                ),
            ),
            e.ret(ok_cve(e, retag_values(e, e.v("uc"), e.v("blt")))),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "uref_m"),
                    is_equal(e, xx(e), ut, acc(e, xx(e), a(e, "other"), "uref_m", "ut")),
                )
            ),
        ),
    )
    # `move()`: the union taken whole as itself (the cast a parameter, a return or a store makes: the binding ends
    # moved), wherever the reference was reached (a binding, or a field of a record)
    tm.def_obj(e, x, "umove", "union move", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    tm.call_object(
        e,
        x,
        "umove",
        "union move",
        body(
            e,
            e.ret(cast_value(e, xx(e), loc(e), acc(e, xx(e), in_(e, "ref"), "uref_m", "ut"), in_(e, "self"))),
        ),
    )
    _udrop(e, sh, x)
    # fields: `.move()` and `.drop()` (the ones the reference answers: a union has no fields)
    x.append(
        e.impl_interface(
            e.v("uref"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.if_only(
                        tm.key_eq(e, a(e, "key"), "move"),
                        tm.ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    code_none(e, loc(e)),
                                    e.call(
                                        e.eval_builtin("value_empty"),
                                        mk(e, "umove", p("ref", outer(e)), p("self", a(e, "value"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(key_eq(e, a(e, "key"), "drop")),
                        ret_m(
                            e,
                            e.eresult_err(
                                cve_t(e),
                                loc(e),
                                e.cat(ty_desc(e, ut), e.s(" has no field "), key_str(e, a(e, "key"))),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    mk(e, "udrop", p("ut", ut), p("setter", in_(e, "setter"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # bound: loaded whole into the new binding
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *_uref_take(e, sh, br_t),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_bind(),
                            "bind",
                            e.fld(lookup(e, xx(e), ut, e.mb.eval_aspect_bind()), "value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("uv"))),
                        )
                    ),
                ),
            ),
        )
    )
    # an unused reference drops nothing
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.v("drop_i"),
            p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e)))),
        )
    )
    # assigned: the new value binds, then the old one's live payload drops (refused while borrowed), and the
    # binding is the new one, the same root
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let(
                        "nbr",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                e.fld(lookup(e, xx(e), ut, e.mb.eval_aspect_bind()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("cv", unwrap_m(e, cast_value(e, xx(e), loc(e), ut, a(e, "value")), cve_t(e))),
                                ),
                            ),
                            cve_t(e),
                        ),
                    ),
                    *_ub_get(e, cve_t(e)),
                    e.let(
                        "__rd",
                        root_drop_m(e, e.call_m(ub, "st", e.tup()), "reassigned", cve_t(e)),
                    ),
                    *_ub_drop_live(e, sh, lambda f: e.call_m(ub, f, e.tup()), cve_t(e)),
                    e.let("odc", unwrap_m(e, _ub_codes(e, e.v("dcodes")), cve_t(e))),
                    # the new value's tuple, read from its temporary binding, is stored into the binding's own
                    # storage (through the tuple's `set`): the storage stays the binding's, so branches that assign
                    # it and branches that don't merge one storage
                    e.let("nb", reinterpret(e, e.fld(e.v("nbr"), "binding"), "ubinding")),
                    e.let("ntup", _use(e, e.call_m(e.v("nb"), "pair", e.tup()), _consumed(e), cve_t(e))),
                    e.let("stgt", _use(e, e.call_m(ub, "pair", e.tup()), _usetter(e), cve_t(e))),
                    e.let(
                        "sr",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_set(),
                                "set",
                                e.fld(lookup(e, xx(e), sh.f(e, ut, "pt"), e.mb.eval_aspect_set()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("target", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("stgt")))),
                                    p("value", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("ntup")))),
                                ),
                            ),
                            cve_t(e),
                        ),
                    ),
                    # the binding holds the new value: every variant may be active, none moved
                    e.let(
                        "__mk",
                        _ub_mark(
                            e,
                            lambda gb: _active_all(e, sh, ut),
                            lambda gb: _per_variant(e, sh, ut, lambda i: e.mb.as_(e.b(False), bool_t(e)), "mn"),
                            True,
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_no(
                                e,
                                _codes(
                                    e,
                                    e.fld(e.v("nbr"), "code"),
                                    cve_code(e, e.v("ntup")),
                                    cve_code(e, e.v("stgt")),
                                    e.v("odc"),
                                    cve_code(e, e.v("sr")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # matched: the tag is the binding's (a shared use); a case's extraction narrows the binding to its variant and
    # reads the payload from its parts: one that drops is moved out to the case (a mutable use; refused when it
    # was moved already)
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                variants(
                    e,
                    sh.f_bare(e, ut, "names"),
                    sh.f_bare(e, ut, "elems"),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    *_ub_get(e, cve_t(e)),
                    _ub_use(e, ub, bk(e, False), cve_t(e)),
                    e.let("tpv", _use(e, e.call_m(ub, "pair", e.tup()), _consumed(e), cve_t(e))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            sh.tag_test(
                                e, component(e, e.v("tpv"), e.int_of(0), cve_t(e)), ut, a(e, "variant_index"), cve_t(e)
                            ),
                        )
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    *_ub_get(e, cve_t(e)),
                    e.let("xv", a(e, "variant_index")),
                    e.let("xd", e.call_m(sh.f(e, ut, "drops"), "get", e.v("xv"))),
                    _ub_use(e, ub, e.if_else(e.v("xd"), bk(e, True), bk(e, False)), cve_t(e)),
                    e.if_only(
                        and_b(e, e.v("xd"), e.call_m(e.call_m(ub, "moved", e.tup()), "get", e.v("xv"))),
                        tm.ret_m(
                            e,
                            e.eresult_err(
                                cve_t(e),
                                loc(e),
                                e.cat(
                                    e.s("owned payload "),
                                    tm.key_str(e, e.call_m(sh.f(e, ut, "names"), "get", e.v("xv"))),
                                    e.s(" of "),
                                    ty_desc(e, ut),
                                    e.s(" already moved"),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "__mk",
                        e.if_else(
                            e.v("xd"),
                            _ub_mark(
                                e,
                                lambda gb: e.list_new(int_t(e), e.v("xv")),
                                lambda gb: _per_variant(
                                    e,
                                    sh,
                                    ut,
                                    lambda i: or_b(
                                        e, e.eq(i, e.v("xv")), e.call_m(e.call_m(gb, "moved", e.tup()), "get", i)
                                    ),
                                    "mx",
                                ),
                                True,
                            ),
                            _ub_mark(
                                e,
                                lambda gb: e.list_new(int_t(e), e.v("xv")),
                                lambda gb: e.call_m(gb, "moved", e.tup()),
                                False,
                            ),
                        ),
                    ),
                    e.let("xpv", _use(e, e.call_m(ub, "pair", e.tup()), _usetter(e), cve_t(e))),
                    e.ret(e.eresult_ok(cve_t(e), payload_of(e, sh, ut, e.v("xpv"), e.v("xv"), cve_t(e)))),
                ),
            ),
        )
    )


def _udrop(e, sh, x):
    """`udrop{ut, setter}`, the `.drop()` of a reference to a union binding (the owned binding's `odrop`): called, it
    drops the binding's live payloads now, as its scope's end would (each active variant whose payload drops and was
    not moved, read from its parts and dropped under the test of the tag), and marks every variant whose payload
    drops moved; refused while the binding is borrowed. It yields no value."""
    def_obj(e, x, "udrop", "union drop", e.rec(p("ut", ty(e)), p("setter", _st(e))))
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "udrop",
        e.s("union drop"),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    ub = e.v("ub")
    x.append(
        e.impl_interface(
            e.v("udrop"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    *_ub_get(e, cve_t(e)),
                    e.let(
                        "__rd",
                        root_drop_m(e, e.call_m(ub, "st", e.tup()), "dropped", cve_t(e)),
                    ),
                    *_ub_drop_live(e, sh, lambda f: e.call_m(ub, f, e.tup()), cve_t(e)),
                    e.let("ddc", unwrap_m(e, _ub_codes(e, e.v("dcodes")), cve_t(e))),
                    e.let(
                        "__mk",
                        _ub_mark(
                            e,
                            lambda gb: e.call_m(gb, "active", e.tup()),
                            lambda gb: _per_variant(
                                e,
                                sh,
                                in_(e, "ut"),
                                lambda i: e.call_m(sh.f(e, in_(e, "ut"), "drops"), "get", i),
                                "mall",
                            ),
                            True,
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, e.v("ddc")))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def variants(e, names, elems):
    """The `aspect_union` variants of a union type (its `names` and payload `elems`): one per name with its
    payload type."""
    return e.seq(
        e.let("vs", e.list_new(e.mb.builtin("types", "aspect_union_variant"))),
        e.let("vi", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            names,
            "n",
            e.seq(
                e.push(
                    e.v("vs"),
                    e.call(
                        e.eval_builtin("aspect_union_variant"),
                        e.rec(
                            p("key", e.v("n")),
                            p("type", e.call_m(elems, "get", e.fld(e.v("vi"), "v"))),
                        ),
                    ),
                ),
                e.incr(e.fld(e.v("vi"), "v")),
            ),
        ),
        e.ret(e.v("vs")),
    )
