"""readonly.atz: read-only and sealed-after-init wrappers over any runtime type.

`readonly.type(T)` is `T` whose values cannot be assigned: `set` on a read-only value is a compile error, everything
else (fields, calls, operators, conversions to `T`) behaves as `T`. It is shallow, like Java's `final`: a field read
yields the plain field value. Bindings of a read-only value keep it read-only when loaded.

`readonly.sealed(T)` is `T` that may be assigned until it is sealed: loading a sealed binding yields a reference that
acts as `T`; `set` through it assigns until `.seal()` is called on it, after which `set` is a compile error. Sealing
is a compile-time state of the binding, so a binding sealed in some branches but not others is a compile error.

Both have the runtime representation of `T` (retagged values).
"""

from .. import target_mb as tm
from ..core import values
from ..eco_mb import p
from ..target_mb import (
    bind_value_aspects,
    drop_i,
    has_b,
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
    code_t,
    cv_no,
    cv_of,
    cve_has,
    cve_t,
    cve_type,
    def_iface,
    def_obj,
    err_cve,
    fn_def,
    fn_impl,
    has,
    im0,
    in_,
    int_t,
    is_equal,
    loc,
    lookup,
    lt,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    self_type,
    t,
    ty,
    ty_desc,
    type_aspect,
    type_can_cast_from,
    unwrap_m,
    xx,
)
from . import borrows, lifetimes
from .borrows import (
    binding_t,
    binding_use,
    delegate_field,
    dispatch,
    rec_xl,
    retag_m,
    retag_use,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_t,
)

FILE = "readonly.atz"

TARGET = "readonly"


def _wrapper_casts(e, under):
    """can_cast_from / cast_from / can_cast_to / cast_to for a wrapper that reads as `under`."""
    return [
        # An `under` value casts to the wrapper (wrapping it); a wrapped value is its own type.
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    type_can_cast_from(e, xx(e), loc(e), under(), a(e, "source_type")),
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
                e.not_(cve_has(e, a(e, "cv"))),
                ret_m(e, err_cve(e, loc(e), "cast source has no value")),
            ),
            e.let(
                "v",
                unwrap_m(e, cast_value(e, xx(e), loc(e), under(), a(e, "cv")), cve_t(e)),
            ),
            e.ret(ok_cve(e, retag_m(e, e.v("v"), outer(e), cve_t(e)))),
        ),
        # A wrapped value converts to `under` itself (unwrapping it: the wrapper's identity is its own, so the under
        # type does not take the wrapped value for its own) and to whatever `under` converts to.
        e.if_else(
            or_b(
                e,
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                is_equal(e, xx(e), under(), a(e, "dest_type")),
            ),
            e.mb.as_(e.b(True), bool_t(e)),
            bim(
                e,
                e.mb.eval_type(),
                "can_cast_to",
                under(),
                rec_xl(e, p("dest_type", a(e, "dest_type"))),
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("v", retag_m(e, a(e, "cv"), under(), cve_t(e))),
            e.if_only(
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                ret_m(e, ok_cve(e, e.v("v"))),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_type(),
                    "cast_to",
                    under(),
                    rec_xl(e, p("cv", e.v("v")), p("dest_type", a(e, "dest_type"))),
                )
            ),
        ),
    ]


def _drops_dispatch(e, under):
    """The rest of a wrapper's aspect dispatch: the drop aspect (`_under_drop`) when the under type drops (a wrapper
    over a type that does not drop does not either), every other aspect the under type's."""
    return e.mb.if_of(
        [
            (
                and_b(e, e.eq(a(e, "key"), drop_id(e)), has_b(e, xx(e), under(), drop_i(e))),
                e.opt_some(e.mb.types_aspect(), outer(e)),
            )
        ],
        type_aspect(e, xx(e), under(), a(e, "key")),
    )


def _under_drop(e, x, obj):
    """Dropping a wrapped value outside a binding drops the `under` value."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    e.let("v", retag_m(e, a(e, "cv"), in_(e, "under"), code_t(e))),
                    e.ret(e.call(e.mb.eval_drop_value(), rec_xl(e, p("cv", e.v("v"))))),
                ),
            ),
        )
    )


def _holds(e, inner):
    """Host expression (where the method has a `loc`): whether the binding `inner` holds lifetime levels (lifetimes'
    `holder_m`): a wrapper records it when it is made, so its `levels` (no `loc`) can forward."""
    return e.fld(tm.reinterpret_opt(e, inner, lt(e, "holder_m"), "__hb"), "is_some")


def _tracker_forwards(e, x, obj):
    """The borrow tracker's interfaces of the wrapper binding `obj` over `inner`, forwarded to it (lifetimes.atz
    scans the live scope for level holders, and resolves roots: a wrapper is what its inner is): `holder_m` lists the
    inner's levels where the inner holds any (`holder`, recorded at bind), else none; `root_m` is the inner's own
    state (a wrapper over a binding that is no root is never resolved as one: `must_reinterpret`)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            t(e, "holder_m"),
            p(
                "levels",
                e.if_else(
                    in_(e, "holder"),
                    im0(e, "holder_m", "levels", reinterpret(e, in_(e, "inner"), "holder_m")),
                    e.list_new(lv(e, "lvlh_t")),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            t(e, "root_m"),
            p("tracked", im0(e, "root_m", "tracked", reinterpret(e, in_(e, "inner"), "root_m"))),
        )
    )


def _plain_binding(e, x, obj, setter_obj, wrap_type, make):
    """A binding wrapping the under binding whose loads are retagged to `wrap_type()`; `make(inner, holder)` rebuilds
    it (`holder`: whether the inner holds lifetime levels, carried from the binding it rebuilds)."""
    _tracker_forwards(e, x, obj)
    x.append(
        e.impl_interface(
            e.v(obj),
            binding_t(e),
            p(
                "use",
                retag_use(
                    e,
                    binding_use(
                        e,
                        in_(e, "inner"),
                        mk(
                            e,
                            setter_obj,
                            p("setter", a(e, "setter")),
                            p("ty", wrap_type()),
                        ),
                        a(e, "code"),
                    ),
                    wrap_type(),
                ),
            ),
            p("drop", bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e))),
            p("fork", make(tm.fork_inner(e, binding_t(e), in_(e, "inner")), in_(e, "holder"))),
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
                            e.call_m(reinterpret(e, e.v("o"), obj), "inner", e.tup()),
                        ),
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
                    e.ret(e.eresult_ok(binding_t(e), make(e.v("m"), in_(e, "holder")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(setter_obj),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), obj)),
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    obj,
                    lambda cur: make(a(e, "new_binding"), e.call_m(cur, "holder", e.tup())),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


# ---- read-only ---------------------------------------------------------------------------------------------------


def _ro(e, x):
    def under():
        return in_(e, "under")

    x.append(e.impl_interface(e.v("ro"), t(e, "ro_m"), p("under", under())))
    self_type(
        e,
        x,
        "ro",
        e.cat(e.s("read-only "), ty_desc(e, under())),
        dispatch(
            e,
            [
                asp_id(e, "set"),
                asp_id(e, "field"),
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                lv(e, "ro_m_id"),
            ],
            _drops_dispatch(e, under),
        ),
        *_wrapper_casts(e, under),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ro_m"),
                    is_equal(e, xx(e), under(), acc(e, xx(e), a(e, "other"), "ro_m", "under")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("ro"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("read-only "),
                        ty_desc(e, under()),
                        e.s(" cannot be assigned"),
                    ),
                ),
            ),
        )
    )
    delegate_field(e, x, "ro", under, "the value has no fields")
    _under_drop(e, x, "ro")
    borrows.bind_wrapping(
        e,
        x,
        "ro",
        "readonly",
        in_(e, "under"),
        lambda inner, rt, initial: mk(e, "rob", p("inner", inner), p("ty", outer(e)), p("holder", _holds(e, inner))),
    )
    _plain_binding(
        e,
        x,
        "rob",
        "robsetter",
        lambda: in_(e, "ty"),
        lambda inner, holder: mk(e, "rob", p("inner", inner), p("ty", in_(e, "ty")), p("holder", holder)),
    )


# ---- sealed ------------------------------------------------------------------------------------------------------


def _sb(e, inner, sealed, done, holder):
    return mk(e, "sb", p("inner", inner), p("sealed", sealed), p("done", done), p("holder", holder))


def _sealed(e, x):
    def under():
        return in_(e, "under")

    x.append(e.impl_interface(e.v("sealed"), t(e, "sealed_m"), p("under", under())))
    self_type(
        e,
        x,
        "sealed",
        e.cat(e.s("sealed "), ty_desc(e, under())),
        dispatch(
            e,
            [
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                lv(e, "sealed_m_id"),
            ],
            _drops_dispatch(e, under),
        ),
        *_wrapper_casts(e, under),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "sealed_m"),
                    is_equal(
                        e,
                        xx(e),
                        under(),
                        acc(e, xx(e), a(e, "other"), "sealed_m", "under"),
                    ),
                )
            ),
        ),
    )
    _under_drop(e, x, "sealed")
    borrows.bind_wrapping(
        e,
        x,
        "sealed",
        "sealed",
        in_(e, "under"),
        lambda inner, rt, initial: _sb(e, inner, outer(e), e.b(False), _holds(e, inner)),
    )
    _tracker_forwards(e, x, "sb")
    # the binding: loads yield a reference that knows whether the binding is sealed
    x.append(
        e.impl_interface(
            e.v("sb"),
            binding_t(e),
            p(
                "use",
                retag_use(
                    e,
                    binding_use(
                        e,
                        in_(e, "inner"),
                        mk(
                            e,
                            "sbsetter",
                            p("setter", a(e, "setter")),
                            p("sealed", in_(e, "sealed")),
                            p("done", in_(e, "done")),
                        ),
                        a(e, "code"),
                    ),
                    mk(
                        e,
                        "sref",
                        p("sealed", in_(e, "sealed")),
                        p("inner", in_(e, "inner")),
                        p("setter", a(e, "setter")),
                        p("done", in_(e, "done")),
                    ),
                ),
            ),
            p("drop", bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e))),
            p(
                "fork",
                _sb(
                    e,
                    tm.fork_inner(e, binding_t(e), in_(e, "inner")),
                    in_(e, "sealed"),
                    in_(e, "done"),
                    in_(e, "holder"),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    # the branches' sealed states and the inner merge are independent: the errors of both (the
                    # first disagreement of the states) are the merge's
                    tm.gather_let(e, "__smc"),
                    borrows.branch_check(
                        e,
                        "__smc",
                        a(e, "others"),
                        "sb",
                        lambda ob: e.not_(e.eq(e.call_m(ob, "done", e.tup()), in_(e, "done"))),
                        "value sealed in some branches but not others",
                    ),
                    *borrows.inners_let(e, a(e, "others"), "sb"),
                    borrows.inner_merge(e, "__smc"),
                    tm.fail_gathered(e, "__smc", borrows.fail_result(e, binding_t(e))),
                    tm.part_value(e, "m"),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            _sb(e, e.v("m"), in_(e, "sealed"), in_(e, "done"), in_(e, "holder")),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("sbsetter"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "sb")),
            # the binding as it is now keeps its sealed flag (sealed since the reference was taken)
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    "sb",
                    lambda cur: _sb(
                        e,
                        a(e, "new_binding"),
                        in_(e, "sealed"),
                        e.call_m(cur, "done", e.tup()),
                        e.call_m(cur, "holder", e.tup()),
                    ),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )

    # the reference: acts as `under`; `set` assigns until sealed; `.seal()` seals the binding
    def runder():
        return acc(e, xx(e), in_(e, "sealed"), "sealed_m", "under")

    x.append(
        e.impl_interface(
            e.v("sref"),
            t(e, "sref_m"),
            p("sealed", in_(e, "sealed")),
            p("inner", in_(e, "inner")),
            p("setter", in_(e, "setter")),
            p("done", in_(e, "done")),
        )
    )
    self_type(
        e,
        x,
        "sref",
        e.cat(e.s("reference to "), ty_desc(e, in_(e, "sealed"))),
        dispatch(
            e,
            [
                asp_id(e, "set"),
                asp_id(e, "field"),
                drop_id(e),
                asp_id(e, "bind"),
                lv(e, "sref_m_id"),
            ],
            type_aspect(e, xx(e), runder(), a(e, "key")),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        # the reference reads as its under: it converts to the under itself and to whatever the under converts to
        or_b(
            e,
            is_equal(e, xx(e), runder(), a(e, "dest_type")),
            bim(
                e,
                e.mb.eval_type(),
                "can_cast_to",
                runder(),
                rec_xl(e, p("dest_type", a(e, "dest_type"))),
            ),
        ),
        body(
            e,
            e.let("v", retag_m(e, a(e, "cv"), runder(), cve_t(e))),
            e.if_only(
                is_equal(e, xx(e), runder(), a(e, "dest_type")),
                ret_m(e, ok_cve(e, e.v("v"))),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_type(),
                    "cast_to",
                    runder(),
                    rec_xl(e, p("cv", e.v("v")), p("dest_type", a(e, "dest_type"))),
                )
            ),
        ),
        # equal to another reference to a sealed value of the same under
        and_b(
            e,
            has(e, xx(e), a(e, "other"), "sref_m"),
            is_equal(
                e,
                xx(e),
                runder(),
                acc(
                    e,
                    xx(e),
                    acc(e, xx(e), a(e, "other"), "sref_m", "sealed"),
                    "sealed_m",
                    "under",
                ),
            ),
        ),
    )
    delegate_field(
        e,
        x,
        "sref",
        runder,
        "the value has no fields",
        prelude=[
            e.if_only(
                tm.key_eq(e, a(e, "key"), "seal"),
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
                                    "sseal",
                                    p("ref", outer(e)),
                                    p("self", a(e, "value")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    x.append(
        e.impl_interface(
            e.v("sref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    # the seal, the under's set, the value and the target are independent: the errors of all of
                    # them are the assignment's
                    tm.gather_let(e, "__rsc"),
                    e.if_only(
                        in_(e, "done"),
                        tm.fail_collect(e, "__rsc", e.seq())(
                            e.cat(
                                e.s("sealed "),
                                ty_desc(e, runder()),
                                e.s(" cannot be assigned"),
                            )
                        ),
                    ),
                    e.let("us", lookup(e, xx(e), runder(), e.mb.eval_aspect_set())),
                    e.if_only(
                        e.not_(e.fld(e.v("us"), "is_some")),
                        tm.fail_collect(e, "__rsc", e.seq())("the value is not assignable"),
                    ),
                    tm.part_opt(
                        e,
                        "__rsc",
                        "nv",
                        cve_t(e),
                        lambda fail: [
                            e.if_only(e.not_(cve_has(e, a(e, "value"))), fail("assigned expression has no value")),
                            e.let("nv", tm.unwrap_or(e, cast_value(e, xx(e), loc(e), runder(), a(e, "value")), fail)),
                        ],
                    ),
                    tm.part_opt(
                        e,
                        "__rsc",
                        "sv",
                        cve_t(e),
                        lambda fail: [
                            e.let(
                                "sv",
                                tm.unwrap_or(
                                    e, tm.as_er(e, borrows.retag(e, a(e, "target"), runder()), cve_t(e)), fail
                                ),
                            )
                        ],
                    ),
                    tm.fail_gathered(e, "__rsc", tm.fail_ret(e)),
                    tm.part_value(e, "nv"),
                    tm.part_value(e, "sv"),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            e.fld(e.v("us"), "value"),
                            rec_xl(e, p("target", e.v("sv")), p("value", e.v("nv"))),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("sref"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                e.eresult_err(
                    e.mb.types_bind_result(),
                    loc(e),
                    e.s("a reference to a sealed binding cannot be bound; convert it to its type"),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("sref"),
            e.v("drop_i"),
            p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e)))),
        )
    )
    # `.seal()`: marks the binding sealed; yields no value.
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "sseal",
        e.s("seal"),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    x.append(
        e.impl_interface(
            e.v("sseal"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("r", in_(e, "ref")),
                    e.let(
                        "__s",
                        setter_set(
                            e,
                            acc(e, xx(e), e.v("r"), "sref_m", "setter"),
                            _sb(
                                e,
                                acc(e, xx(e), e.v("r"), "sref_m", "inner"),
                                acc(e, xx(e), e.v("r"), "sref_m", "sealed"),
                                e.b(True),
                                _holds(e, acc(e, xx(e), e.v("r"), "sref_m", "inner")),
                            ),
                            e.b(True),
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, code_none(e, loc(e))))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    # The borrow tracker's interfaces (lifetimes.atz) a wrapper binding forwards to its inner: a root's state
    # (`root_m`) and the levels a binding holds (`holder_m`, one as `lvlh_t`: the set and the level).
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE_SYS)))
    for n in ["root_m", "holder_m"]:
        x.append(e.let(n, e.rec(p("type", e.fld(e.v("lifetimes"), n)))))
    x.append(e.let("lvlh_t", e.rec(p("set", e.fld(e.v("lifetimes"), "set_t")), p("level", int_t(e)))))
    def_iface(e, x, "ro_m", p("under", ty(e)))
    def_iface(e, x, "sealed_m", p("under", ty(e)))
    def_iface(
        e,
        x,
        "sref_m",
        p("sealed", ty(e)),
        p("inner", binding_t(e)),
        p("setter", setter_t(e)),
        p("done", bool_t(e)),
    )
    def_obj(e, x, "ro", "read-only type", e.rec(p("under", ty(e))))
    def_obj(
        e,
        x,
        "rob",
        "read-only binding",
        e.rec(p("inner", binding_t(e)), p("ty", ty(e)), p("holder", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "robsetter",
        "read-only binding setter",
        e.rec(p("setter", setter_t(e)), p("ty", ty(e))),
    )
    def_obj(e, x, "sealed", "sealed type", e.rec(p("under", ty(e))))
    def_obj(
        e,
        x,
        "sb",
        "sealed binding",
        e.rec(p("inner", binding_t(e)), p("sealed", ty(e)), p("done", bool_t(e)), p("holder", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "sbsetter",
        "sealed binding setter",
        e.rec(p("setter", setter_t(e)), p("sealed", ty(e)), p("done", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "sref",
        "sealed reference type",
        e.rec(
            p("sealed", ty(e)),
            p("inner", binding_t(e)),
            p("setter", setter_t(e)),
            p("done", bool_t(e)),
        ),
    )
    def_obj(e, x, "sseal", "seal", e.rec(p("ref", ty(e)), p("self", cve_t(e))))
    x.append(
        e.method_impl(
            e.v("rob"),
            "inner",
            e.tup(),
            e.option_type_some(binding_t(e)),
            e.mb.opt_none_type(),
            e.stage(in_(e, "inner")),
        )
    )
    for f, ft in [("inner", binding_t(e)), ("done", bool_t(e)), ("holder", bool_t(e))]:
        x.append(e.method_impl(e.v("sb"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f))))
    x.append(
        e.method_impl(
            e.v("rob"),
            "holder",
            e.tup(),
            e.option_type_some(bool_t(e)),
            e.mb.opt_none_type(),
            e.stage(in_(e, "holder")),
        )
    )
    _ro(e, x)
    _sealed(e, x)
    fn_def(e, x, TARGET, "c_ro", ty(e), ty(e))
    fn_impl(
        e,
        x,
        "c_ro",
        body(e, e.ret(e.mb.as_(mk(e, "ro", p("under", e.v("arg"))), ty(e)))),
    )
    fn_def(e, x, TARGET, "c_sealed", ty(e), ty(e))
    fn_impl(
        e,
        x,
        "c_sealed",
        body(e, e.ret(e.mb.as_(mk(e, "sealed", p("under", e.v("arg"))), ty(e)))),
    )
    # The type factories as const functions (a constant type in, a constant type out); the host functions
    # (`h_type`, `h_sealed`) are for other libraries' host code.
    tm.const_factory(e, x, "ro_b", "readonly.type", e.v("c_ro"), "type")
    tm.const_factory(e, x, "sealed_b", "readonly.sealed", e.v("c_sealed"), "type")
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("type", e.fld(e.v("ro_b"), "func")),
                p("sealed", e.fld(e.v("sealed_b"), "func")),
                p("h_type", e.v("c_ro")),
                p("h_sealed", e.v("c_sealed")),
            )
        )
    )

    return x
