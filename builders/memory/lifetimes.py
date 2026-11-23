"""lifetimes.atz: lifetime-ordered references, checked at drop sites in one pass.

`lifetimes.set({name, count})` makes a lifetime set: a total order of `count` levels where a lower level lives longer.
From a set, `s.own(T)` is the owner type over `T` (bind an owner to track its lifetime) and `s.at({index, under})`
is the reference type `L<index>(under)`: a reference whose referent is promised to live at least as long as level
`index`, so it may only point at owners of level `index` or lower (longer-lived).

An owner's binding starts with no level. Loading it yields a reference with an unassigned level that acts as `under`
everywhere; converting that reference to `L<i>(under)` (an `as`, a typed `let`, a call argument) assigns level `i` to
the owner's binding, once (a different level later is a compile error). Every level-carrying binding, owner or
reference, counts as live until it is dropped. Dropping an owner of level `i` while anything of a higher level is still
alive is a compile error: a shorter-lived reference could still point at it. References may be dropped at any time.
Checks happen at each drop site as the compiler reaches it, so one pass suffices.

Branches: the compiler evaluates every branch, arm, arrival and loop body in a scope of its own, forking every
binding into it, and merges the branches' bindings into the continuing scope afterwards (only branches that fall
through; an exiting branch drops its forks); the arrivals of a landing are cast in their own scopes after all of them
were evaluated. The set keeps no table of its bindings: a binding holds the levels it has (`holder_m`: an owner's
assigned level, a level reference's level, a leveled owned binding's levels) and an owner's release (its drop, move or
reassignment at level i) scans the live scope (`eval.scope_bindings`: the current scope chain's binding entries) for a
holder of a higher level of the set.

Owners have the runtime representation of `under` (they are retagged values); a level reference `L<i>(under)` is the
target's reference to the owner's place (the compiler's reference aspect), as a borrow is: writes through it reach the owner, and it reads
as the place (its fields, operators and conversions are the place's).

A set is also a borrow tracker, and the module keeps one (`tracker`) for the borrow checking it provides over any
owner type (`owner_m`, a type over an `under` it owns: destructor.atz's owned types; borrows.py builds this part):
`lifetimes.ref(T)` and `lifetimes.mut(T)` are the shared and mutable borrow types over `T` (an owner type's under,
else `T` itself), every binding of an owner or a borrow is a root, and what is reached from a root's reference
(fields, elements, methods, `match`) carries the root and the path down from it; a mutable borrow excludes other
borrows of a related path, a shared one excludes mutable ones, until the borrowing binding drops, and a root cannot
be dropped, moved or reassigned while borrowed. A root binding (`root_m`) owns its tracker state: the list of its live
stakes, each a reservation id with the kind (`ref` or `mut`) and path (the field names from the root down; "*" an
element) it holds; a reservation (one id) stakes exactly one root, and a value that borrows several roots (a block
landing fed by arms rooted differently) names one id in its type and holds the others as loans (`loan_t`, each its
own id on its own root). A reference's provenance (`origin_t`) names its root as an `rref_t`: the root's id and the
compiler's handle (`eval.binding_setter`) to the binding, which every tracker method resolves in the context it runs
in (so a check inside a branch sees the branch's fork of the root, and a registration lands in it; forks copy the
state, merges union the branches' stakes by id). A root the handle no longer leads to (out of scope, or being dropped
itself) refuses checks and registrations and makes releases no-ops.
`borrow` registers one stake, refusing it while a live borrow of a related path (one a prefix of the other) is
mutable or the new one is; `use_check` makes the same test for a temporary use by the holder of a reservation (its
own is not counted); `unborrow` ends one stake; `root_drop` refuses dropping, moving or reassigning a root while any
borrow of it is live (the dropping binding passes its own state). A reservation (`reserve`) is a stake registered
without a check for a reference that exists as a value but is not bound yet (shared for a reference a load makes, of
the cast's kind for one a cast to a borrow type makes): it refuses conflicting uses and borrows by others until the
value is consumed (`unborrow` ends it); `derive` makes the reservation of a reference derived from another (a part
reached, a cast: the stake narrowed to the part), and `borrow_as` makes a reservation a checked borrow (bound, a
call's argument or receiver, a block's landing), under a new id or in place.

Borrows come only from owned values: a plain `under` value (a plain local, parameter, field or temporary: one that
does not drop) never converts to a borrow type, so nothing takes the address of a place no binding tracks. A plain
value lent by reference is made owned first (destructor.atz's `local(T)`, an owned type with a destroy that does
nothing); one that is only read is passed by value. A raw pointer or a host handle re-enters as a borrow only in the
sys layers (registry.py `SYS_IMPORTERS`), through lifetimes-sys.atz's `unchecked(B)` (borrows.py's `lbun`): a fresh
root nothing checks against. The other direction is refused: a borrow of an owned binding never
becomes a plain `under` value (as one it could be stored and outlive the borrow), so a parameter, field or element
that wants the value takes a `ref`/`mut` of the owned type, or the owner is moved or forgotten. Two things get the
plain value: a host import's argument (values.atz's `plain_i`, asked by the targets' import and extern calls:
tracking ends at the foreign boundary) and the sys surface's `raw` field of the reference (borrows.py's `braw`, named
by destructor-sys.atz's `raw_key`: sys layers only, a plain `.raw()` call is refused), for a field, closure capture
or global typed as the raw pointer whose holder keeps the owner alive while it is used; the word `raw` finds every
such place. A borrow type is refused as a field or element type: a reference kept in an
aggregate is a level reference `L<i>` of a set, and the aggregate is bound as a leveled owned type above i
(destructor.leveled: its bindings are live at their level from the moment they bind, and the owner at level i
cannot drop, move or reassign while they live). An owned binding takes a level when a reference to it converts to
`L<i>` (once), or at bind when its type is leveled.
"""

import functools

from .. import target_mb as tm

from ..core import elem_view, values
from . import borrows
from .borrows import (
    rref_t,
    rstate_t,
    same_set,
    stake_t,
    binding_t,
    binding_use,
    dispatch,
    path_t,
    rec_xl,
    retag,
    retag_m,
    retag_use,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_t,
)
from ..eco_mb import p
from ..target_mb import (
    bind_value_aspects,
    drop_i,
    drop_id,
    unique_t,
    fresh_unique,
    a,
    acc,
    and_b,
    asp_id,
    bim,
    body,
    bool_t,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_t,
    count_let,
    count_loop,
    cve_has,
    cve_t,
    cve_type,
    def_iface,
    def_obj,
    err_cve,
    fn_def,
    fn_impl,
    has,
    hf,
    hf_rec,
    im0,
    in_,
    int_t,
    is_equal,
    loc,
    lt,
    lv,
    method,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    self_type,
    str_,
    t,
    to_str,
    ty,
    ty_desc,
    type_aspect,
    type_can_cast_from,
    unwrap_m,
    unwrap_cve_m,
    use_then,
    as_er,
    has_b,
    lookup_v,
    xx,
)

FILE = "lifetimes.atz"
# The implementation and its sys-only surface (`SYS_EXPORTS`): imported only by the sys layers (registry.py
# `SYS_IMPORTERS`).
FILE_SYS = "lifetimes-sys.atz"
# What the public module re-exports of the implementation: the lifetime sets and levels, the borrow types and the
# lifetime functions, and the interfaces and ids for recognizing them.
PUBLIC_EXPORTS = [
    "set",
    "ref",
    "mut",
    "ref_type",
    "mut_type",
    "input",
    "output",
    "call_of",
    "at",
    "own",
    "level_m",
    "level_m_id",
    "set_t",
    *borrows.PUBLIC_EXPORTS,
]

TARGET = "lifetimes"


def _binding_parts_t(e):
    """values' `binding_parts` interface (a composite binding's parts), in a method's host code."""
    return e.lower(e.fld(e.v("values"), "binding_parts"))


def lvlh_t(e, module=False):
    """One level a binding holds: the set and the level (`holder_m`'s `levels`)."""
    return e.rec(p("set", t(e, "lset") if module else lt(e, "lset")), p("level", int_t(e)))


def _act_t(e):
    """One pending receiver activation (`activate`): the root, the receiver's path of it, its reservation, the call."""
    return e.rec(p("root", int_t(e)), p("path", path_t(e)), p("id", int_t(e)), p("loc", e.types_loc()))


def _path_desc(e, path):
    """Statements computing the text of a path (the root as `value`, its fields joined by `.`) into `__d.s`."""
    return [
        e.let("__d", e.rec(p("s", e.dstr("value")))),
        e.foreach(
            path,
            "__c",
            e.mb.set(
                e.fld(e.v("__d"), "s"),
                e.cat(e.fld(e.v("__d"), "s"), e.s("."), tm.key_str(e, e.v("__c"))),
            ),
        ),
    ]


def _err_add(e, c, loc_, msg):
    """Statement: the compile error `msg` at `loc_` added to the expr_err list `c` (`tm.gather_let`)."""
    return e.match_er(
        e.eresult_err(e.mb.types_int_box(), loc_, msg),
        "__x",
        e.mb.panic(e.s("unreachable")),
        e.foreach(e.v("__x"), "__ce", e.push(e.v(c), e.v("__ce"))),
    )


def _errs_leave(e, c):
    """Statement: a lifetime set method (label `m`, an eresult of an int) leaves with the errors gathered in `c`,
    if any."""
    return e.if_only(
        e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(0))),
        e.mb.return_to("m", e.eresult_errs(e.mb.types_int_box(), e.v(c))),
    )


def _kind_desc(e, kind):
    return e.if_else(borrows.is_mut(e, kind), e.dstr("mutably"), e.dstr("shared"))


def _lbinding(e, inner, lown, level, set_, st, tid):
    """An owner binding: its level in its set (an option) and its root in the tracker (`st` its state, `tid` its
    id)."""
    return mk(
        e,
        "lbinding",
        p("inner", inner),
        p("lown", lown),
        p("level", level),
        p("set", set_),
        p("st", st),
        p("tid", tid),
    )


def _latb(e, inner, lat, set_, level, declared):
    """A level binding: live at its `level` in its set while it is bound (`holder_m`); `declared` for a parameter's
    (its loads are the declared level type: what it references lives in the caller)."""
    return mk(
        e,
        "latb",
        p("inner", inner),
        p("lat", lat),
        p("set", set_),
        p("level", level),
        p("declared", declared),
    )


def _own_set(e, lown):
    return acc(e, xx(e), lown, "lown_m", "set")


def _own_under(e, lown):
    return acc(e, xx(e), lown, "lown_m", "under")


def _at_set(e, lat):
    return acc(e, xx(e), lat, "lat_m", "set")


def _at_level(e, lat):
    return acc(e, xx(e), lat, "lat_m", "level")


def _at_under(e, lat):
    return acc(e, xx(e), lat, "lat_m", "under")


def _at_view(e, lat):
    return acc(e, xx(e), lat, "lat_m", "view")


def _lat_of(e, set_, level, under, view):
    """The level type `L<level>(under)` of the set `set_` over `view` (a borrow type of the under) as its view."""
    return e.mb.as_(
        mk(e, "lat", p("set", set_), p("level", level), p("under", under), p("view", view)),
        ty(e),
    )


def _lat_with_view(e, lat, view):
    """The level type of `lat`'s set, level and under over `view` (a borrow type of the under) as its view."""
    return _lat_of(e, _at_set(e, lat), _at_level(e, lat), _at_under(e, lat), view)


def _release_er(e, set_, level):
    """The set's check that an owner of `level` may be released (dropped, moved, reassigned): nothing live in the
    scope holds a higher level of the set (`release`)."""
    return e.call_m(set_, "release", e.rec(p("xx", xx(e)), p("loc", loc(e)), p("level", level)))


def _borrow_fns(e, x):
    """`h_related(a, b)`: whether two paths overlap (equal up to the shorter one); `h_common(a, b)`: their common
    prefix; `h_path_desc(path)`: its text."""
    fn_def(
        e,
        x,
        TARGET,
        "h_related",
        e.rec(p("a", path_t(e)), p("b", path_t(e))),
        bool_t(e),
    )
    fn_impl(
        e,
        x,
        "h_related",
        body(
            e,
            count_let(e, "nb"),
            count_loop(e, "nb", a(e, "b")),
            e.let("i", e.rec(p("v", e.int_of(0)))),
            e.let("ok", e.rec(p("v", e.int_of(1)))),
            e.foreach(
                a(e, "a"),
                "ca",
                e.seq(
                    e.if_only(
                        e.mb.operator_lt(e.fld(e.v("i"), "v"), e.fld(e.v("nb"), "v")),
                        e.if_only(
                            e.not_(
                                e.eq(
                                    e.v("ca"),
                                    e.call_m(a(e, "b"), "get", e.fld(e.v("i"), "v")),
                                )
                            ),
                            e.mb.set(e.fld(e.v("ok"), "v"), e.int_of(0)),
                        ),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.ret(e.eq(e.fld(e.v("ok"), "v"), e.int_of(1))),
        ),
    )
    fn_def(e, x, TARGET, "h_common", e.rec(p("a", path_t(e)), p("b", path_t(e))), path_t(e))
    fn_impl(
        e,
        x,
        "h_common",
        body(
            e,
            count_let(e, "nb"),
            count_loop(e, "nb", a(e, "b")),
            e.let("i", e.rec(p("v", e.int_of(0)))),
            e.let("same", e.rec(p("v", e.int_of(1)))),
            e.let("c", e.list_new(e.mb.types_constkey())),
            e.foreach(
                a(e, "a"),
                "ca",
                e.seq(
                    e.if_only(
                        and_b(
                            e,
                            e.eq(e.fld(e.v("same"), "v"), e.int_of(1)),
                            e.mb.operator_lt(e.fld(e.v("i"), "v"), e.fld(e.v("nb"), "v")),
                        ),
                        e.if_else(
                            e.eq(e.v("ca"), e.call_m(a(e, "b"), "get", e.fld(e.v("i"), "v"))),
                            e.push(e.v("c"), e.v("ca")),
                            e.mb.set(e.fld(e.v("same"), "v"), e.int_of(0)),
                        ),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.ret(e.v("c")),
        ),
    )
    fn_def(e, x, TARGET, "h_path_desc", path_t(e), str_(e))
    fn_impl(
        e,
        x,
        "h_path_desc",
        body(e, *_path_desc(e, e.v("arg")), e.ret(e.fld(e.v("__d"), "s"))),
    )


def _lset_borrows(e, x):
    """The borrow tracker methods of the set (see the module doc). A root binding (`root_m`) owns its state: the
    list of live stakes on it (`rstate_t`), each a reservation id with the kind and path it holds. A method is given
    the root as an `rref_t` (its id and the handle leading to the binding) and resolves the state in the context it
    runs in (the current fork's), so a check sees the branch's state and a registration lands in it. A root the
    handle no longer leads to (the binding left its scope, or is being dropped itself) refuses every check and
    registration and makes every release a no-op (the stakes left with the root). `activations` are the receivers
    of calls mutating them that await their mutable borrow at the call (`activate`)."""
    eres_int = e.call(e.mb.types_eresult(), e.mb.types_int_box())
    counter = [0]

    def fresh(prefix):
        counter[0] += 1
        return prefix + str(counter[0])

    def ok0():
        return e.mb.return_to("m", e.eresult_ok(e.mb.types_int_box(), e.int_of(0)))

    def ok(v):
        return e.mb.return_to("m", e.eresult_ok(e.mb.types_int_box(), v))

    def resolve(bind):
        """Statements binding `bind` to the state (an option) of the root `arg.root` in the method's context."""
        return [
            e.let(
                bind,
                e.match_of(
                    tm.setter_get(e, a(e, "root", "setter")),
                    "__g",
                    None,
                    p("none", e.opt_none(rstate_t(e))),
                    p(
                        "some",
                        e.opt_some(rstate_t(e), im0(e, "root_m", "tracked", reinterpret(e, e.v("__g"), "root_m"))),
                    ),
                ),
            )
        ]

    def resolved(bind):
        """Statements binding `bind` to the state of `arg.root`, leaving (label `m`) with the error when the root is
        out of scope."""
        return [
            *resolve(bind + "_o"),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_o"), "is_some")),
                e.mb.return_to(
                    "m",
                    e.eresult_err(
                        e.mb.types_int_box(),
                        a(e, "loc"),
                        e.s("borrow: the root of this reference is no longer in scope"),
                    ),
                ),
            ),
            e.let(bind, e.fld(e.v(bind + "_o"), "value")),
        ]

    def stakes(st):
        return e.fld(e.v(st), "stakes")

    def stake_of(stakes_, id_, bind):
        """Statements binding `bind.r` to the stake of reservation `id_` in `stakes_`, an option."""
        return tm.find_in(e, stakes_, lambda: stake_t(e), bind, fresh("__so"), lambda s: e.eq(e.fld(s, "id"), id_))

    def conflict_check(st, root, path, kind, loc_, excepts, what, via):
        """Statements leaving the method (label `m`) with an error for every live stake of the state `st` (of the
        root with id `root`) other than those in `excepts` (the user's own reservations) and those in `via` (the
        payload bindings the user reaches the root through: it derives from their borrows) that conflicts with a
        `kind` use of `path`."""
        sk = fresh("__sk")
        cc = fresh("__cc")
        ex = fresh("__ex")
        cv = fresh("__cv")
        loop = e.foreach(
            stakes(st),
            sk,
            e.if_only(
                and_b(
                    e,
                    e.not_(
                        or_b(
                            e,
                            tm.any_of(e, excepts, ex, e.eq(e.v(ex), e.fld(e.v(sk), "id")), ex + "l"),
                            tm.any_of(e, via, cv, e.eq(e.v(cv), e.fld(e.v(sk), "id")), cv + "l"),
                        )
                    ),
                    and_b(
                        e,
                        hf_rec(e, "h_related", p("a", e.fld(e.v(sk), "path")), p("b", path)),
                        or_b(
                            e,
                            borrows.is_mut(e, kind),
                            borrows.is_mut(e, e.fld(e.v(sk), "kind")),
                        ),
                    ),
                ),
                e.seq(
                    _err_add(
                        e,
                        cc,
                        loc_,
                        e.cat(
                            e.s("borrow: "),
                            hf(e, "h_path_desc", path),
                            e.s(" used "),
                            _kind_desc(e, kind),
                            e.s(" while "),
                            hf(e, "h_path_desc", e.fld(e.v(sk), "path")),
                            e.s(" is borrowed "),
                            _kind_desc(e, e.fld(e.v(sk), "kind")),
                            e.s(" (by "),
                            what,
                            e.s(", root "),
                            to_str(e, root),
                            e.s(")"),
                        ),
                    ),
                    _err_add(
                        e,
                        cc,
                        e.fld(e.v(sk), "loc"),
                        e.cat(
                            e.s("borrow: "),
                            hf(e, "h_path_desc", e.fld(e.v(sk), "path")),
                            e.s(" is borrowed here ("),
                            e.fld(e.v(sk), "how"),
                            e.s(" id "),
                            to_str(e, e.fld(e.v(sk), "id")),
                            e.s("), still live at the conflicting use"),
                        ),
                    ),
                ),
            ),
        )
        return [tm.gather_let(e, cc), loop, _errs_leave(e, cc)]

    def stake_put(st, path, kind, id_, loc_, how):
        """Statements: reservation `id_` has a stake of `kind` on `path` of the root whose state is `st` (no conflict
        check; a stake it already has there is replaced), registered at `loc_` as `how` (a Python string or a string
        expression)."""
        n = fresh("__ns")
        s = fresh("__s")
        return [
            e.let(n, e.list_new(stake_t(e))),
            e.foreach(
                stakes(st),
                s,
                e.if_only(e.not_(e.eq(e.fld(e.v(s), "id"), id_)), e.push(e.v(n), e.v(s))),
            ),
            e.push(
                e.v(n),
                e.rec(
                    p("id", id_),
                    p("kind", kind),
                    p("path", path),
                    p("loc", loc_),
                    p("how", e.s(how) if isinstance(how, str) else how),
                ),
            ),
            e.mb.set(stakes(st), e.v(n)),
        ]

    def stake_remove(st, id_):
        """Statements: the stake of reservation `id_` on the root whose state is `st` ends (nothing when it has
        none)."""
        n = fresh("__nr")
        s = fresh("__r")
        return [
            e.let(n, e.list_new(stake_t(e))),
            e.foreach(
                stakes(st),
                s,
                e.if_only(e.not_(e.eq(e.fld(e.v(s), "id"), id_)), e.push(e.v(n), e.v(s))),
            ),
            e.mb.set(stakes(st), e.v(n)),
        ]

    def path_cat(path, ext, bind):
        """Statements binding `bind` to the path `path` extended by the keys `ext`."""
        c = fresh("__pc")
        return [
            e.let(bind, e.list_new(e.mb.types_constkey())),
            e.foreach(path, c, e.push(e.v(bind), e.v(c))),
            e.foreach(ext, c + "x", e.push(e.v(bind), e.v(c + "x"))),
        ]

    def xl():
        return [p("xx", e.types_expr_context()), p("loc", e.types_loc())]

    # state_new(()): a fresh root's state, nothing staked.
    method(
        e,
        x,
        "lset",
        "state_new",
        e.tup(),
        rstate_t(e, module=True),
        e.rec(p("stakes", e.list_new(stake_t(e)))),
    )
    # state_copy(state): a fork's state: the same stakes in a list of its own (the records are immutable).
    method(
        e,
        x,
        "lset",
        "state_copy",
        rstate_t(e, module=True),
        rstate_t(e, module=True),
        e.seq(
            e.let("__cs", e.list_new(stake_t(e))),
            e.foreach(e.fld(e.v("arg"), "stakes"), "__c", e.push(e.v("__cs"), e.v("__c"))),
            e.ret(e.rec(p("stakes", e.v("__cs")))),
        ),
    )
    # state_merge({self, others}): the state of a merged root binding: the union of the branches' stakes by id; an id
    # staked in several branches with different paths or kinds (a landing's arrivals narrow their stakes differently)
    # holds the common path prefix, mutably if any branch does. A stake live in one branch and ended in another stays
    # live (the value may still be held on the continuing path: it ends when its holder ends).
    method(
        e,
        x,
        "lset",
        "state_merge",
        e.rec(p("self", rstate_t(e, module=True)), p("others", e.list_type(rstate_t(e, module=True)))),
        rstate_t(e, module=True),
        e.seq(
            e.let("__all", e.list_new(rstate_t(e), a(e, "self"))),
            e.foreach(a(e, "others"), "__mo", e.push(e.v("__all"), e.v("__mo"))),
            e.let("__out", e.rec(p("l", e.list_new(stake_t(e))))),
            e.foreach(
                e.v("__all"),
                "__ms",
                e.foreach(
                    e.fld(e.v("__ms"), "stakes"),
                    "__s",
                    e.seq(
                        *stake_of(e.fld(e.v("__out"), "l"), e.fld(e.v("__s"), "id"), "__f"),
                        e.if_else(
                            e.fld(e.v("__f"), "r", "is_some"),
                            e.seq(
                                e.let("__n", e.list_new(stake_t(e))),
                                e.foreach(
                                    e.fld(e.v("__out"), "l"),
                                    "__o",
                                    e.if_else(
                                        e.eq(e.fld(e.v("__o"), "id"), e.fld(e.v("__s"), "id")),
                                        e.push(
                                            e.v("__n"),
                                            e.rec(
                                                p("id", e.fld(e.v("__o"), "id")),
                                                p(
                                                    "kind",
                                                    e.if_else(
                                                        borrows.is_mut(e, e.fld(e.v("__o"), "kind")),
                                                        e.fld(e.v("__o"), "kind"),
                                                        e.fld(e.v("__s"), "kind"),
                                                    ),
                                                ),
                                                p(
                                                    "path",
                                                    hf_rec(
                                                        e,
                                                        "h_common",
                                                        p("a", e.fld(e.v("__o"), "path")),
                                                        p("b", e.fld(e.v("__s"), "path")),
                                                    ),
                                                ),
                                                p("loc", e.fld(e.v("__o"), "loc")),
                                                p("how", e.fld(e.v("__o"), "how")),
                                            ),
                                        ),
                                        e.push(e.v("__n"), e.v("__o")),
                                    ),
                                ),
                                e.mb.set(e.fld(e.v("__out"), "l"), e.v("__n")),
                            ),
                            e.push(e.fld(e.v("__out"), "l"), e.v("__s")),
                        ),
                    ),
                ),
            ),
            e.ret(e.rec(p("stakes", e.fld(e.v("__out"), "l")))),
        ),
    )
    # borrow({xx, loc, root, path, kind, id, via}): binding `id` borrows `path` of `root` with `kind`, through the
    # payload bindings `via` (their borrows do not conflict with it).
    method(
        e,
        x,
        "lset",
        "borrow",
        e.rec(
            *xl(),
            p("root", rref_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("id", int_t(e)),
            p("via", e.list_type(int_t(e))),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                *resolved("st"),
                *conflict_check(
                    "st",
                    a(e, "root", "id"),
                    a(e, "path"),
                    a(e, "kind"),
                    a(e, "loc"),
                    e.list_new(int_t(e)),
                    e.dstr("borrow"),
                    a(e, "via"),
                ),
                *stake_put("st", a(e, "path"), a(e, "kind"), a(e, "id"), a(e, "loc"), "bound"),
                ok0(),
            ),
        ),
    )
    # use_check({xx, loc, root, path, kind, except, via, what}): a temporary `kind` use of `path` of `root` (a call's
    # receiver, a read, an assignment) by the holder of reservation `except` (an option) reaching the root through the
    # payload bindings `via`: refused while a conflicting borrow is live.
    method(
        e,
        x,
        "lset",
        "use_check",
        e.rec(
            *xl(),
            p("root", rref_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("except", borrows.opt_int_t(e)),
            p("via", e.list_type(int_t(e))),
            p("what", str_(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                *resolved("st"),
                e.let("exs", e.list_new(int_t(e))),
                e.if_only(e.fld(a(e, "except"), "is_some"), e.push(e.v("exs"), e.fld(a(e, "except"), "value"))),
                *conflict_check(
                    "st",
                    a(e, "root", "id"),
                    a(e, "path"),
                    a(e, "kind"),
                    a(e, "loc"),
                    e.v("exs"),
                    a(e, "what"),
                    a(e, "via"),
                ),
                ok0(),
            ),
        ),
    )
    # reserve({xx, loc, root, path, kind, id}): a reference to `path` of `root` exists as a value (not yet bound): a
    # borrow of `kind` registered without a check (its uses are checked), which refuses conflicting uses and borrows
    # by others (any, for a mutable one; mutable ones, for a shared one) until it is consumed, bound (then it borrows
    # at its kind) or dropped. Yields `id`; a reservation needs a live root.
    method(
        e,
        x,
        "lset",
        "reserve",
        e.rec(
            *xl(),
            p("root", rref_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("id", int_t(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                *resolved("st"),
                *stake_put("st", a(e, "path"), a(e, "kind"), a(e, "id"), a(e, "loc"), "reserved"),
                ok(a(e, "id")),
            ),
        ),
    )
    # derive({xx, loc, root, from, id, path, kind, ext, how}): a reference derived (an access of a part, a cast) from
    # a reference rooted at `root` holding reservation `from` (an option: none for a root's own reference, an owned
    # binding's) holds reservation `id`: a stake of `kind` on `root` at `path` (the derived type's own provenance),
    # or, where `from` has a stake there (at a prefix of the source's path: a landing's two arrivals from one root,
    # joined), at that stake's path extended by the keys `ext` as far as it agrees with `path` (the join kept).
    # Unchecked (the derived reference's uses are checked); the caller ends `from`. Yields `id`.
    method(
        e,
        x,
        "lset",
        "derive",
        e.rec(
            *xl(),
            p("root", rref_t(e)),
            p("from", borrows.opt_int_t(e)),
            p("id", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("ext", path_t(e)),
            p("how", str_(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                *resolved("st"),
                e.let("pp", e.rec(p("v", a(e, "path")))),
                e.if_only(
                    e.fld(a(e, "from"), "is_some"),
                    e.seq(
                        *stake_of(stakes("st"), e.fld(a(e, "from"), "value"), "__fs"),
                        e.if_only(
                            e.fld(e.v("__fs"), "r", "is_some"),
                            e.seq(
                                *path_cat(e.fld(e.v("__fs"), "r", "value", "path"), a(e, "ext"), "dpp"),
                                e.mb.set(
                                    e.fld(e.v("pp"), "v"),
                                    hf_rec(e, "h_common", p("a", e.v("dpp")), p("b", a(e, "path"))),
                                ),
                            ),
                        ),
                    ),
                ),
                *stake_put("st", e.fld(e.v("pp"), "v"), a(e, "kind"), a(e, "id"), a(e, "loc"), a(e, "how")),
                ok(a(e, "id")),
            ),
        ),
    )
    # borrow_as({xx, loc, root, from, to, path, kind, via, how}): a reference rooted at `root` (its own provenance:
    # `path` of it) holding reservation `from` (an option: none for a root's own reference) becomes a borrow (`how`: a
    # binding, a call's argument, a call's receiver, a block's landing) held by `to` (the same id: the reservation
    # promoted in place, the type naming it unchanged; another: the caller ends `from`): the stake's path (`from`'s,
    # a landing's join kept; else `path`) at `kind` is checked against the live borrows of the root (`from` and `to`
    # excepted, and the payload bindings `via`), then registered under `to`.
    method(
        e,
        x,
        "lset",
        "borrow_as",
        e.rec(
            *xl(),
            p("root", rref_t(e)),
            p("from", borrows.opt_int_t(e)),
            p("to", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("via", e.list_type(int_t(e))),
            p("how", str_(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                *resolved("st"),
                e.let("exs", e.list_new(int_t(e), a(e, "to"))),
                e.let("bp", e.rec(p("v", a(e, "path")))),
                e.if_only(
                    e.fld(a(e, "from"), "is_some"),
                    e.seq(
                        e.push(e.v("exs"), e.fld(a(e, "from"), "value")),
                        *stake_of(stakes("st"), e.fld(a(e, "from"), "value"), "__bs"),
                        e.if_only(
                            e.fld(e.v("__bs"), "r", "is_some"),
                            e.mb.set(e.fld(e.v("bp"), "v"), e.fld(e.v("__bs"), "r", "value", "path")),
                        ),
                    ),
                ),
                *conflict_check(
                    "st",
                    a(e, "root", "id"),
                    e.fld(e.v("bp"), "v"),
                    a(e, "kind"),
                    a(e, "loc"),
                    e.v("exs"),
                    a(e, "how"),
                    a(e, "via"),
                ),
                *stake_put("st", e.fld(e.v("bp"), "v"), a(e, "kind"), a(e, "to"), a(e, "loc"), a(e, "how")),
                ok0(),
            ),
        ),
    )
    # activate({loc, root, path, id}): the receiver of a call that mutates it, held shared under reservation `id`
    # while the call's arguments are evaluated and converted, awaits its promotion to a mutable borrow at the call
    # (two-phase, as in Rust): an argument holding a borrow of its place for the call is refused (`activation_check`,
    # run by the arguments' `arg_hold`) until `deactivate` ends the wait; borrows ended by the conversion (an element
    # copied into a value argument) are not seen. `root` is the root's id: an activation is call-duration state, not
    # a branch's.
    method(
        e,
        x,
        "lset",
        "activate",
        e.rec(p("loc", e.types_loc()), p("root", int_t(e)), p("path", path_t(e)), p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.push(
                in_(e, "activations"),
                e.rec(p("root", a(e, "root")), p("path", a(e, "path")), p("id", a(e, "id")), p("loc", a(e, "loc"))),
            ),
            e.ret(e.int_of(0)),
        ),
    )
    method(
        e,
        x,
        "lset",
        "deactivate",
        e.rec(p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.let("nacts", e.list_new(_act_t(e))),
            e.foreach(
                in_(e, "activations"),
                "ac",
                e.if_only(e.not_(e.eq(e.fld(e.v("ac"), "id"), a(e, "id"))), e.push(e.v("nacts"), e.v("ac"))),
            ),
            e.mb.set(in_(e, "activations"), e.v("nacts")),
            e.ret(e.int_of(0)),
        ),
    )
    # activation_check({loc, root, path, id}): a call's argument holding a borrow (reservation `id`) of `path` of
    # `root` for the call is refused while a receiver at a related path of the root awaits a mutable activation
    # (other than under `id` itself).
    method(
        e,
        x,
        "lset",
        "activation_check",
        e.rec(p("loc", e.types_loc()), p("root", int_t(e)), p("path", path_t(e)), p("id", int_t(e))),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                tm.gather_let(e, "__ac"),
                e.foreach(
                    in_(e, "activations"),
                    "ac",
                    e.if_only(
                        and_b(
                            e,
                            e.eq(e.fld(e.v("ac"), "root"), a(e, "root")),
                            and_b(
                                e,
                                e.not_(e.eq(e.fld(e.v("ac"), "id"), a(e, "id"))),
                                hf_rec(e, "h_related", p("a", e.fld(e.v("ac"), "path")), p("b", a(e, "path"))),
                            ),
                        ),
                        e.seq(
                            _err_add(
                                e,
                                "__ac",
                                a(e, "loc"),
                                e.cat(
                                    e.s("borrow: "),
                                    hf(e, "h_path_desc", a(e, "path")),
                                    e.s(" held by an argument while "),
                                    hf(e, "h_path_desc", e.fld(e.v("ac"), "path")),
                                    e.s(" is the receiver of a call mutating it (root "),
                                    to_str(e, a(e, "root")),
                                    e.s(")"),
                                ),
                            ),
                            _err_add(
                                e,
                                "__ac",
                                e.fld(e.v("ac"), "loc"),
                                e.cat(
                                    e.s("borrow: the receiver is borrowed mutably here, at the call (id "),
                                    to_str(e, e.fld(e.v("ac"), "id")),
                                    e.s(")"),
                                ),
                            ),
                        ),
                    ),
                ),
                _errs_leave(e, "__ac"),
                ok0(),
            ),
        ),
    )
    # unborrow({xx, loc, root, id}): the stake of reservation `id` on `root` ends (a borrow binding drops, a loan
    # ends, a reservation is consumed); nothing when the root is out of scope (its death ended everything it held).
    method(
        e,
        x,
        "lset",
        "unborrow",
        e.rec(*xl(), p("root", rref_t(e)), p("id", int_t(e))),
        int_t(e),
        e.seq(
            *resolve("__uo"),
            e.if_only(
                e.fld(e.v("__uo"), "is_some"),
                e.seq(e.let("st", e.fld(e.v("__uo"), "value")), *stake_remove("st", a(e, "id"))),
            ),
            e.ret(e.int_of(0)),
        ),
    )
    # unstake({state, id}): the stake of reservation `id` on the root whose state is `state` ends: a binding ending a
    # stake on itself during its own drop or move (the borrow of itself a level holds), when its handle no longer
    # leads to it.
    method(
        e,
        x,
        "lset",
        "unstake",
        e.rec(p("state", rstate_t(e, module=True)), p("id", int_t(e))),
        int_t(e),
        e.seq(e.let("st", a(e, "state")), *stake_remove("st", a(e, "id")), e.ret(e.int_of(0))),
    )
    # root_drop({loc, state, what}): a root binding whose state is `state` is dropped, moved or reassigned (`what`):
    # refused while any borrow of it is live (the dropping binding passes its own state: its handle no longer leads
    # to it).
    method(
        e,
        x,
        "lset",
        "root_drop",
        e.rec(p("loc", e.types_loc()), p("state", rstate_t(e, module=True)), p("what", str_(e))),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                tm.gather_let(e, "__rdc"),
                e.foreach(
                    e.fld(a(e, "state"), "stakes"),
                    "sk",
                    e.seq(
                        _err_add(
                            e,
                            "__rdc",
                            a(e, "loc"),
                            e.cat(
                                e.s("borrow: the value is "),
                                a(e, "what"),
                                e.s(" while "),
                                hf(e, "h_path_desc", e.fld(e.v("sk"), "path")),
                                e.s(" is borrowed "),
                                _kind_desc(e, e.fld(e.v("sk"), "kind")),
                            ),
                        ),
                        _err_add(
                            e,
                            "__rdc",
                            e.fld(e.v("sk"), "loc"),
                            e.cat(
                                e.s("borrow: "),
                                hf(e, "h_path_desc", e.fld(e.v("sk"), "path")),
                                e.s(" is borrowed here ("),
                                e.fld(e.v("sk"), "how"),
                                e.s("), outliving the value"),
                            ),
                        ),
                    ),
                ),
                _errs_leave(e, "__rdc"),
                ok0(),
            ),
        ),
    )


def _lset(e, x):
    """The set object: its identity (`id`: a binding's level is in exactly one set; the set's types compare by
    it), a name, the level count, the id counter and the pending activations. A set keeps no table of its bindings:
    a root binding holds its own tracker state (`root_m`), a level-holding binding its own levels (`holder_m`), and a
    release scans the live scope."""
    for f, ft in [
        ("id", unique_t(e)),
        ("name", str_(e)),
        ("count", int_t(e)),
    ]:
        x.append(
            e.method_impl(e.v("lset"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f)))
        )
    method(
        e,
        x,
        "lset",
        "next_id",
        e.tup(),
        int_t(e),
        e.seq(
            e.mb.set(in_(e, "ids"), e.mb.operator_add(in_(e, "ids"), e.int_of(1))),
            e.ret(in_(e, "ids")),
        ),
    )
    # release({xx, loc, level}): an owner of `level` is dropped, moved or reassigned: anything live in the scope
    # (`eval.scope_bindings`: the live binding entries of the current scope chain; a composite binding's parts,
    # values' `binding_parts`, are bindings of that scope too) holding a higher level of this set (`holder_m`) is a
    # lifetime violation (a shorter-lived reference could still point at the owner).
    eres_int = e.call(e.mb.types_eresult(), e.mb.types_int_box())
    method(
        e,
        x,
        "lset",
        "release",
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("level", int_t(e))),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                tm.gather_let(e, "__rlc"),
                # the scope's bindings, each composite's parts appended as it is reached (a worklist: parts nest)
                e.let("__wl", e.list_new(e.mb.eval_binding())),
                e.foreach(
                    e.call(e.eval_builtin("scope_bindings"), a(e, "xx")), "__sb", e.push(e.v("__wl"), e.v("__sb"))
                ),
                e.let("__wi", e.rec(p("v", e.int_of(0)))),
                e.mb.labeled(
                    "__wk",
                    e.mb.loop(
                        e.seq(
                            e.if_only(
                                e.not_(e.mb.operator_lt(e.fld(e.v("__wi"), "v"), e.fld(e.v("__wl"), "len"))),
                                e.mb.return_label("__wk"),
                            ),
                            e.let("__sb", e.call_m(e.v("__wl"), "get", e.fld(e.v("__wi"), "v"))),
                            e.incr(e.fld(e.v("__wi"), "v")),
                            e.let("__pp", tm.reinterpret_opt(e, e.v("__sb"), _binding_parts_t(e), "__ppv")),
                            e.if_only(
                                e.fld(e.v("__pp"), "is_some"),
                                e.foreach(
                                    bim(e, _binding_parts_t(e), "binding_parts", e.fld(e.v("__pp"), "value"), e.tup()),
                                    "__pb",
                                    e.push(e.v("__wl"), e.v("__pb")),
                                ),
                            ),
                            e.let("__h", tm.reinterpret_opt(e, e.v("__sb"), lt(e, "holder_m"), "__hv")),
                            e.if_only(
                                e.fld(e.v("__h"), "is_some"),
                                e.foreach(
                                    im0(e, "holder_m", "levels", e.fld(e.v("__h"), "value")),
                                    "__hl",
                                    e.if_only(
                                        and_b(
                                            e,
                                            same_set(e, e.fld(e.v("__hl"), "set"), outer(e)),
                                            e.mb.operator_gt(e.fld(e.v("__hl"), "level"), a(e, "level")),
                                        ),
                                        _err_add(
                                            e,
                                            "__rlc",
                                            a(e, "loc"),
                                            e.cat(
                                                e.s("lifetime "),
                                                in_(e, "name"),
                                                e.s(": an owner of level "),
                                                to_str(e, a(e, "level")),
                                                e.s(" is dropped while a value of level "),
                                                to_str(e, e.fld(e.v("__hl"), "level")),
                                                e.s(" is still alive"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                _errs_leave(e, "__rlc"),
                e.mb.return_to("m", e.eresult_ok(e.mb.types_int_box(), e.int_of(0))),
            ),
        ),
    )
    fn_def(
        e,
        x,
        TARGET,
        "c_set",
        e.rec(p("name", str_(e)), p("count", int_t(e))),
        t(e, "lset"),
    )
    fn_impl(
        e,
        x,
        "c_set",
        body(
            e,
            e.if_only(
                e.mb.operator_lt(a(e, "count"), e.int_of(1)),
                e.mb.panic(e.s("lifetimes.set: count must be at least 1")),
            ),
            e.ret(
                mk(
                    e,
                    "lset",
                    p("id", fresh_unique(e)),
                    p("name", a(e, "name")),
                    p("count", a(e, "count")),
                    p("ids", e.int_of(0)),
                    p("activations", e.list_new(_act_t(e))),
                )
            ),
        ),
    )


def _lown(e, x):
    """The owner type: binds to a level-tracking binding; its reference is `luref`."""
    x.append(
        e.impl_interface(
            e.v("lown"),
            t(e, "lown_m"),
            p("set", in_(e, "set")),
            p("under", in_(e, "under")),
        )
    )
    self_type(
        e,
        x,
        "lown",
        e.cat(e.s("lifetime owner "), ty_desc(e, in_(e, "under"))),
        dispatch(
            e,
            [
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                drop_id(e),
                lv(e, "lown_m_id"),
            ],
            type_aspect(e, xx(e), in_(e, "under"), a(e, "key")),
        ),
        # An `under` value casts to the owner type (taking ownership); an owner value is its own type.
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    type_can_cast_from(e, xx(e), loc(e), in_(e, "under"), a(e, "source_type")),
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
                ret_m(e, err_cve(e, loc(e), "lifetime owner: cast source has no value")),
            ),
            e.let(
                "v",
                unwrap_m(
                    e,
                    cast_value(e, xx(e), loc(e), in_(e, "under"), a(e, "cv")),
                    cve_t(e),
                ),
            ),
            e.ret(ok_cve(e, retag_m(e, e.v("v"), outer(e), cve_t(e)))),
        ),
        e.mb.as_(e.b(True), bool_t(e)),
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
                        e.s("lifetime owner used as "),
                        ty_desc(e, a(e, "dest_type")),
                        e.s(": bind it, then borrow it through the binding"),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lown_m"),
                    and_b(
                        e,
                        same_set(e, in_(e, "set"), _own_set(e, a(e, "other"))),
                        is_equal(e, xx(e), in_(e, "under"), _own_under(e, a(e, "other"))),
                    ),
                )
            ),
        ),
    )
    borrows.bind_wrapping(
        e,
        x,
        "lown",
        "lifetimes",
        in_(e, "under"),
        lambda inner, rt, initial: _lbinding(
            e,
            inner,
            outer(e),
            e.opt_none(int_t(e)),
            in_(e, "set"),
            e.call_m(borrows.tr(e), "state_new", e.tup()),
            e.call_m(borrows.tr(e), "next_id", e.tup()),
        ),
    )
    # An owner value outside a binding carries no level: dropping it drops the `under` value.
    x.append(
        e.impl_interface(
            e.v("lown"),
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


def _level_eq(e, a_, b_):
    """Whether two optional levels are the same (both none, or both the same level)."""
    return e.if_else(
        e.fld(a_, "is_some"),
        and_b(e, e.fld(b_, "is_some"), e.eq(e.fld(a_, "value"), e.fld(b_, "value"))),
        e.not_(e.fld(b_, "is_some")),
    )


def _lbinding_impl(e, x):
    def set_():
        return in_(e, "set")

    def tid():
        return in_(e, "tid")

    def st():
        return in_(e, "st")

    def levels(level):
        """The levels (`holder_m`) of an owner binding whose level is `level` (an option): one in its set, or none."""
        return e.if_else(
            e.fld(level, "is_some"),
            e.list_new(lvlh_t(e), e.rec(p("set", set_()), p("level", e.fld(level, "value")))),
            e.list_new(lvlh_t(e)),
        )

    x.append(e.impl_interface(e.v("lbinding"), t(e, "root_m"), p("tracked", st())))
    x.append(e.impl_interface(e.v("lbinding"), t(e, "holder_m"), p("levels", levels(in_(e, "level")))))
    x.append(
        e.impl_interface(
            e.v("lbinding"),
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
                                    "lsetter",
                                    p("setter", a(e, "setter")),
                                    p("lown", in_(e, "lown")),
                                    p("level", in_(e, "level")),
                                    p("set", in_(e, "set")),
                                    p("st", st()),
                                    p("tid", tid()),
                                ),
                                a(e, "code"),
                            ),
                            mk(
                                e,
                                "luref",
                                p("lown", in_(e, "lown")),
                                p("inner", in_(e, "inner")),
                                p("setter", a(e, "setter")),
                                p("level", in_(e, "level")),
                                p("set", in_(e, "set")),
                                p("st", st()),
                                p("tid", tid()),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    # the level's release, the tracker's drop check and the inner drop are independent: the errors
                    # of all of them are the drop's
                    tm.gather_let(e, "__ldc"),
                    e.if_only(
                        e.fld(in_(e, "level"), "is_some"),
                        e.mb.labeled(
                            "__ld_lr",
                            e.seq(
                                e.let(
                                    "__n",
                                    tm.unwrap_or(
                                        e,
                                        _release_er(e, set_(), e.fld(in_(e, "level"), "value")),
                                        tm.fail_collect(e, "__ldc", e.mb.return_label("__ld_lr")),
                                    ),
                                )
                            ),
                        ),
                    ),
                    e.mb.labeled(
                        "__ld_rd",
                        e.seq(
                            e.let(
                                "__rd",
                                tm.unwrap_or(
                                    e,
                                    borrows.root_drop_er(
                                        e,
                                        st(),
                                        e.cat(e.s("dropped ("), ty_desc(e, in_(e, "lown")), e.s(")")),
                                    ),
                                    tm.fail_collect(e, "__ldc", e.mb.return_label("__ld_rd")),
                                ),
                            )
                        ),
                    ),
                    tm.part_opt(
                        e,
                        "__ldc",
                        "c",
                        code_t(e),
                        lambda fail: [
                            e.let("c", tm.unwrap_or(e, bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e)), fail))
                        ],
                    ),
                    tm.fail_gathered(e, "__ldc", borrows.fail_result(e, code_t(e))),
                    tm.part_value(e, "c"),
                    e.ret(e.eresult_ok(code_t(e), e.v("c"))),
                ),
            ),
            p(
                "fork",
                _lbinding(
                    e,
                    tm.fork_inner(e, binding_t(e), in_(e, "inner")),
                    in_(e, "lown"),
                    in_(e, "level"),
                    set_(),
                    borrows.state_copy(e, st()),
                    tid(),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    # the branches' levels and the inner merge are independent: the errors of both (the first
                    # disagreement of the levels) are the merge's
                    tm.gather_let(e, "__lmc"),
                    borrows.branch_check(
                        e,
                        "__lmc",
                        a(e, "others"),
                        "lbinding",
                        lambda ob: e.not_(_level_eq(e, e.call_m(ob, "level", e.tup()), in_(e, "level"))),
                        "lifetime level assigned differently across branches",
                    ),
                    *borrows.inners_let(e, a(e, "others"), "lbinding"),
                    *borrows.states_merge(e, st(), a(e, "others"), "lbinding", "mst"),
                    borrows.inner_merge(e, "__lmc"),
                    tm.fail_gathered(e, "__lmc", borrows.fail_result(e, binding_t(e))),
                    tm.part_value(e, "m"),
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            _lbinding(
                                e,
                                e.v("m"),
                                in_(e, "lown"),
                                in_(e, "level"),
                                set_(),
                                e.v("mst"),
                                tid(),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lsetter"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "lbinding")),
            # the binding as it is now keeps its level (assigned since the reference was taken) and its tracker state
            # (the current fork's)
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    "lbinding",
                    lambda cur: _lbinding(
                        e,
                        a(e, "new_binding"),
                        in_(e, "lown"),
                        e.call_m(cur, "level", e.tup()),
                        in_(e, "set"),
                        e.call_m(cur, "st", e.tup()),
                        tid(),
                    ),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def _luref(e, x):
    """A reference loaded from an owner binding: acts as `under`; converting it to `L<i>` assigns the level."""

    def under():
        return _own_under(e, in_(e, "lown"))

    def is_at(dest):
        return and_b(
            e,
            has(e, xx(e), dest, "lat_m"),
            and_b(
                e,
                same_set(e, _own_set(e, in_(e, "lown")), _at_set(e, dest)),
                is_equal(e, xx(e), under(), _at_under(e, dest)),
            ),
        )

    x.append(
        e.impl_interface(
            e.v("luref"),
            t(e, "luref_m"),
            p("lown", in_(e, "lown")),
            p("inner", in_(e, "inner")),
            p("setter", in_(e, "setter")),
            p("level", in_(e, "level")),
            p("set", in_(e, "set")),
            p("st", in_(e, "st")),
            p("tid", in_(e, "tid")),
        )
    )
    self_type(
        e,
        x,
        "luref",
        e.cat(e.s("reference to "), ty_desc(e, in_(e, "lown"))),
        dispatch(
            e,
            [
                asp_id(e, "field"),
                asp_id(e, "set"),
                drop_id(e),
                asp_id(e, "bind"),
                lv(e, "luref_m_id"),
            ],
            type_aspect(e, xx(e), under(), a(e, "key")),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        # A reference casts to a level, to its under type itself (the reference read as the value) and to whatever
        # the under type casts to.
        e.if_else(
            is_at(a(e, "dest_type")),
            e.mb.as_(e.b(True), bool_t(e)),
            or_b(
                e,
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                bim(
                    e,
                    e.mb.eval_type(),
                    "can_cast_to",
                    under(),
                    rec_xl(e, p("dest_type", a(e, "dest_type"))),
                ),
            ),
        ),
        body(
            e,
            e.if_only(
                is_at(a(e, "dest_type")),
                e.seq(
                    e.let("lvl", _at_level(e, a(e, "dest_type"))),
                    e.if_only(
                        e.if_else(
                            e.fld(in_(e, "level"), "is_some"),
                            e.not_(e.eq(e.fld(in_(e, "level"), "value"), e.v("lvl"))),
                            e.b(False),
                        ),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("lifetime: this owner already has level "),
                                    to_str(e, e.fld(in_(e, "level"), "value")),
                                    e.s(", it cannot also be level "),
                                    to_str(e, e.v("lvl")),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(in_(e, "level"), "is_some")),
                        e.seq(
                            e.let(
                                "__set",
                                setter_set(
                                    e,
                                    in_(e, "setter"),
                                    _lbinding(
                                        e,
                                        in_(e, "inner"),
                                        in_(e, "lown"),
                                        e.opt_some(int_t(e), e.v("lvl")),
                                        in_(e, "set"),
                                        in_(e, "st"),
                                        in_(e, "tid"),
                                    ),
                                    e.b(True),
                                ),
                            ),
                        ),
                    ),
                    # the level reference is the owner's place's address, carrying the owner binding's provenance
                    # in its view (a shared borrow of the under rooted there, holding the cast's reservation):
                    # leaving, escaping, being carried out of a block or passed to a call is checked for the level
                    # reference as for the borrow
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            borrows.ref_make_m(
                                e,
                                under(),
                                a(e, "cv"),
                                borrows.bk(e, False),
                                _lat_of(
                                    e,
                                    _at_set(e, a(e, "dest_type")),
                                    e.v("lvl"),
                                    under(),
                                    borrows.level_view(
                                        e,
                                        under(),
                                        e.opt_none(ty(e)),
                                        borrows.rref(e, in_(e, "tid"), in_(e, "setter")),
                                        cve_t(e),
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                    ),
                ),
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
        # equal to another lifetime reference over the same under
        and_b(
            e,
            has(e, xx(e), a(e, "other"), "luref_m"),
            is_equal(
                e,
                xx(e),
                under(),
                _own_under(e, acc(e, xx(e), a(e, "other"), "luref_m", "lown")),
            ),
        ),
    )
    borrows.delegate_field(
        e,
        x,
        "luref",
        under,
        "lifetime reference: the value has no fields",
    )
    # Assigning an owner: refused while the binding is borrowed (a level reference derived from it is alive); the
    # value (an owner value or one of the under, which converts to the owner type) is assigned as the under. The
    # binding is read as it is now, not as the reference was loaded. Its level stays: what has it is the binding.
    x.append(
        e.impl_interface(
            e.v("luref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let(
                        "__cur",
                        e.match_of(
                            tm.setter_get(e, in_(e, "setter")),
                            "__g",
                            None,
                            p(
                                "none",
                                ret_m(
                                    e,
                                    err_cve(
                                        e, loc(e), "assignment to a lifetime owner binding that is no longer in scope"
                                    ),
                                ),
                            ),
                            p("some", reinterpret(e, e.v("__g"), "lbinding")),
                        ),
                    ),
                    # the drop check, the under's set and the value are independent: the errors of all of them are
                    # the assignment's
                    tm.gather_let(e, "__lsc"),
                    e.mb.labeled(
                        "__ls_rd",
                        e.seq(
                            e.let(
                                "__rd",
                                tm.unwrap_or(
                                    e,
                                    borrows.root_drop_er(
                                        e,
                                        e.call_m(e.v("__cur"), "st", e.tup()),
                                        "reassigned",
                                    ),
                                    tm.fail_collect(e, "__lsc", e.mb.return_label("__ls_rd")),
                                ),
                            )
                        ),
                    ),
                    e.let("us", tm.lookup(e, xx(e), under(), e.mb.eval_aspect_set())),
                    e.if_only(
                        e.not_(e.fld(e.v("us"), "is_some")),
                        tm.fail_collect(e, "__lsc", e.seq())("lifetime owner: the value is not assignable"),
                    ),
                    tm.part_opt(
                        e,
                        "__lsc",
                        "nv",
                        cve_t(e),
                        lambda fail: [
                            e.if_only(e.not_(cve_has(e, a(e, "value"))), fail("assigned expression has no value")),
                            e.let(
                                "ov",
                                tm.unwrap_or(e, cast_value(e, xx(e), loc(e), in_(e, "lown"), a(e, "value")), fail),
                            ),
                            e.let("nv", tm.unwrap_or(e, as_er(e, retag(e, e.v("ov"), under()), cve_t(e)), fail)),
                        ],
                    ),
                    tm.fail_gathered(e, "__lsc", tm.fail_ret(e)),
                    tm.part_value(e, "nv"),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            e.fld(e.v("us"), "value"),
                            rec_xl(
                                e, p("target", retag_m(e, a(e, "target"), under(), cve_t(e))), p("value", e.v("nv"))
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("luref"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                e.eresult_err(
                    e.mb.types_bind_result(),
                    loc(e),
                    e.s("a lifetime reference cannot be bound as is; convert it to a level type first"),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("luref"),
            e.v("drop_i"),
            p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e)))),
        )
    )


def _lat(e, x):
    """`L<i>(under)`: a reference of level i; binding one counts as live at that level until it is dropped. Its `view`
    is the shared borrow type of the under the reference reads through (fields and methods), carrying the reference's
    provenance when it has one (a cast of an owned binding to the level type: the binding as the root, holding the
    cast's reservation; `lifetimes.at`'s declared type names none): what the borrow layer checks of a borrow
    (leaving its function, escaping into a frame, being carried out of a block, held for a call, read as a plain
    value, bound) is checked of the level reference by delegating to the view's implementations, the results
    retagged to level types over the view they yield."""

    def under():
        return in_(e, "under")

    def view():
        return in_(e, "view")

    def as_view(cv):
        """Statement value: the reference `cv` as its view (the same pointer); for methods returning eresult(cve) (`drop`,
        returning eresult(code), retags with `code_t`)."""
        return retag_m(e, cv, view(), cve_t(e))

    def as_lat(cv):
        """Statement value: the borrow `cv` the view's implementation yielded, as the level type over its type."""
        return retag_m(e, cv, _lat_with_view(e, outer(e), cve_type(e, cv)), cve_t(e))

    def values_i(name):
        """values.atz's `name` (an interface or id), in a method body or dispatch (one stage in)."""
        return e.lower(e.fld(e.v("values"), name))

    def values_t(name):
        """values.atz's interface `name` at the module level (an `impl_interface`'s interface)."""
        return e.fld(e.v("values"), name)

    def same_level_type(t_):
        """Whether `t_` is a level type of this set and under (any level)."""
        return and_b(
            e,
            has(e, xx(e), t_, "lat_m"),
            and_b(
                e,
                same_set(e, in_(e, "set"), _at_set(e, t_)),
                is_equal(e, xx(e), under(), _at_under(e, t_)),
            ),
        )

    def to_level(dest):
        """Whether `dest` is a level type of this set and under at this level or a shorter-lived one (a higher
        number)."""
        return and_b(e, same_level_type(dest), e.mb.operator_ge(_at_level(e, dest), in_(e, "level")))

    def view_bim(iface, name, *fields):
        """The view type's implementation of `name` of the values.atz interface `iface`, over `fields` with this
        method's `xx` and `loc`."""
        return bim(e, iface, name, lookup_v(e, xx(e), view(), iface), rec_xl(e, *fields))

    x.append(
        e.impl_interface(
            e.v("lat"),
            t(e, "lat_m"),
            p("set", in_(e, "set")),
            p("level", in_(e, "level")),
            p("under", in_(e, "under")),
            p("view", in_(e, "view")),
        )
    )

    # The type of a block landing fed by level references (`merge`, asked of the first arrival's type with the other
    # arrivals' types in order): a list every member of which is a level reference of this set and under is joined
    # as a whole; any other list is the compiler's default rule's (`type_merge_default`). A landing's reference lives
    # as long as the lesser of its arrivals: the join's level is the HIGHEST of the arrivals' level numbers (a lower
    # level lives longer: the merged reference promises only what the shortest-lived arrival does, so it is bound,
    # kept and checked at that level), over the merge of the views (this view's `merge` with the other arrivals'
    # views: the borrow layer's join, a borrow of every rooted view's roots). Every arrival casts to the join, the
    # cast above (to a level at or above its own) casting its view to the joined view.
    def _merge():
        return body(
            e,
            e.if_only(
                tm.any_of(e, a(e, "others"), "__ja", e.not_(same_level_type(e.v("__ja"))), "__jal"),
                ret_m(
                    e,
                    e.call(
                        e.mb.eval_type_merge_default(),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("self", outer(e)), p("others", a(e, "others"))),
                    ),
                ),
            ),
            e.let("__jv", e.list_new(ty(e))),
            e.foreach(a(e, "others"), "__jt", e.push(e.v("__jv"), _at_view(e, e.v("__jt")))),
            e.let(
                "__jw",
                unwrap_m(
                    e,
                    bim(e, e.mb.eval_type(), "merge", view(), rec_xl(e, p("others", e.v("__jv")))),
                    ty(e),
                ),
            ),
            e.let("__jm", e.rec(p("v", in_(e, "level")))),
            e.foreach(
                a(e, "others"),
                "__jl",
                e.if_only(
                    e.mb.operator_gt(_at_level(e, e.v("__jl")), e.fld(e.v("__jm"), "v")),
                    e.mb.set(e.fld(e.v("__jm"), "v"), _at_level(e, e.v("__jl"))),
                ),
            ),
            e.ret(e.eresult_ok(ty(e), _lat_of(e, in_(e, "set"), e.fld(e.v("__jm"), "v"), under(), e.v("__jw")))),
        )

    self_type(
        e,
        x,
        "lat",
        e.cat(e.s("L"), to_str(e, in_(e, "level")), e.s(" "), ty_desc(e, in_(e, "under"))),
        dispatch(
            e,
            [
                asp_id(e, "field"),
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                drop_id(e),
                lv(e, "lat_m_id"),
                e.lower(e.fld(e.v("values"), "under_id")),
                *tm.thread_ids(e),
            ],
            # What the borrow layer asks of a borrow (values.atz's leaves, escape, arg, carry and plain) is asked
            # of the level reference when its view answers it (one with provenance). An operator is the
            # under's, which takes its operands by casting them to its type (the reference reads as its place); what the
            # reference is to the target (its storage, size, alignment, zero) is the reference type's (the reference
            # aspect's `ref_type`, a shared reference), and so is assigning one (a field or binding of it stores the
            # reference: `set` below); nothing else.
            e.if_else(
                functools.reduce(
                    lambda acc, c: or_b(e, acc, c),
                    [
                        and_b(
                            e,
                            e.eq(a(e, "key"), values_i(vid)),
                            has_b(e, xx(e), view(), values_i(vi)),
                        )
                        for vid, vi in [
                            ("leaves_id", "leaves_i"),
                            ("escape_id", "escape_i"),
                            ("arg_id", "arg_i"),
                            ("carry_id", "carry_i"),
                            ("plain_id", "plain_i"),
                        ]
                    ],
                ),
                e.opt_some(e.mb.types_aspect(), outer(e)),
                e.if_else(
                    borrows.is_operator_key(e, a(e, "key")),
                    type_aspect(e, xx(e), under(), a(e, "key")),
                    e.if_else(
                        borrows.has_ref(e, under()),
                        e.if_else(
                            e.eq(a(e, "key"), asp_id(e, "set")),
                            e.opt_some(e.mb.types_aspect(), outer(e)),
                            type_aspect(e, xx(e), borrows.ref_type(e, under(), borrows.bk(e, False)), a(e, "key")),
                        ),
                        e.opt_none(e.mb.types_aspect()),
                    ),
                ),
            ),
        ),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "source_type")))),
        cast_from_self(e),
        e.if_else(
            to_level(a(e, "dest_type")),
            e.mb.as_(e.b(True), bool_t(e)),
            or_b(
                e,
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                bim(
                    e,
                    e.mb.eval_type(),
                    "can_cast_to",
                    under(),
                    rec_xl(e, p("dest_type", a(e, "dest_type"))),
                ),
            ),
        ),
        body(
            e,
            # to a level type of this set and under at this level or a shorter-lived one (a higher number: a block
            # landing's join, a declared field's or parameter's; never a longer-lived one, which the reference could
            # not outlive): the view's cast to the destination's view (a borrow landing or leaving to a declared
            # type, as the borrow layer does it), the result the destination's level over the view it yields
            e.if_only(
                to_level(a(e, "dest_type")),
                e.seq(
                    e.let(
                        "vr",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_type(),
                                "cast_to",
                                view(),
                                rec_xl(e, p("cv", as_view(a(e, "cv"))), p("dest_type", _at_view(e, a(e, "dest_type")))),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(
                                e, e.v("vr"), _lat_with_view(e, a(e, "dest_type"), cve_type(e, e.v("vr"))), cve_t(e)
                            ),
                        ),
                    ),
                ),
            ),
            # to the under or what it converts to: the view's conversion (a plain use of the referenced place,
            # refused for an owned thing with a root)
            e.ret(
                bim(
                    e,
                    e.mb.eval_type(),
                    "cast_to",
                    view(),
                    rec_xl(e, p("cv", as_view(a(e, "cv"))), p("dest_type", a(e, "dest_type"))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lat_m"),
                    and_b(
                        e,
                        same_set(e, in_(e, "set"), _at_set(e, a(e, "other"))),
                        and_b(
                            e,
                            e.eq(in_(e, "level"), _at_level(e, a(e, "other"))),
                            is_equal(e, xx(e), under(), _at_under(e, a(e, "other"))),
                        ),
                    ),
                )
            ),
        ),
        merge=_merge(),
    )
    # Fields and methods are reached through the reference's view: a shared borrow of the under over the same
    # pointer (the borrow layer's, made by `lifetimes.at`), so a part reached is a shared reference and nothing is
    # assigned or mutated through a level reference (a level holds a shared borrow of its owner).
    borrows.delegate_field(
        e,
        x,
        "lat",
        lambda: in_(e, "view"),
        "lifetime reference: the value has no fields",
    )
    # what the reference reads as where nothing fixes a type for it (values.atz's `under_i`)
    x.append(e.impl_interface(e.v("lat"), e.fld(e.v("values"), "under_i"), p("under", under())))
    # The thread aspects (values.atz): a level reference is a shared reference into a function's lifetime set, so it
    # never detaches, and it moves to or is shared between threads when its under may be shared.
    x.append(
        e.impl_interface(
            e.v("lat"),
            values_t("detach_i"),
            p(
                "detach",
                tm.thread_no(
                    e,
                    outer(e),
                    e.cat(
                        e.s("a level "),
                        to_str(e, in_(e, "level")),
                        e.s(" reference of a lifetime set of the function: it may not outlive the function"),
                    ),
                ),
            ),
        )
    )
    for name in ["send", "sync"]:
        x.append(
            e.impl_interface(
                e.v("lat"),
                values_t(name + "_i"),
                p(
                    name,
                    e.call(
                        e.lower(e.fld(e.v("values"), "sync_check")),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", under())),
                    ),
                ),
            )
        )
    # bound or a parameter: the view's binding (a borrow binding: the pointer, registered with the root the view
    # borrows), live at this level until the binding drops
    borrows.bind_wrapping(
        e,
        x,
        "lat",
        "lifetimes",
        view(),
        lambda inner, rt, initial: _latb(e, inner, outer(e), in_(e, "set"), in_(e, "level"), e.b(initial)),
    )
    # Assigning a reference (a record field of it, a binding's use) stores the reference: the value converted to the
    # level reference, both sides as the target's reference type over the under (`ref_type`), assigned by that
    # type's set aspect. Only a target whose places can be referenced dispatches to it (see the dispatch above).
    x.append(
        e.impl_interface(
            e.v("lat"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let("ov", unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value")), cve_t(e))),
                    # the converted value is stored (consumed): its view's reservation ends (the view's drop: the
                    # conversion's result carries its own view, which may differ from the place type's), the pointer
                    # is what is stored
                    e.let("ovw", _at_view(e, cve_type(e, e.v("ov")))),
                    e.let(
                        "__vd",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                drop_i(e),
                                "drop",
                                lookup_v(e, xx(e), e.v("ovw"), drop_i(e)),
                                rec_xl(e, p("cv", retag_m(e, e.v("ov"), e.v("ovw"), cve_t(e)))),
                            ),
                        ),
                    ),
                    e.let("pv", retag_m(e, e.v("ov"), borrows.ref_type(e, under(), borrows.bk(e, False)), cve_t(e))),
                    e.let(
                        "pt", retag_m(e, a(e, "target"), borrows.ref_type(e, under(), borrows.bk(e, False)), cve_t(e))
                    ),
                    e.ret(
                        tm.const_eval_in(
                            e,
                            xx(e),
                            loc(e),
                            e.stage(e.mb.set(tm.graft(e, e.v("pt")), tm.graft(e, e.v("pv")))),
                        )
                    ),
                ),
            ),
        )
    )
    # A reference value outside a binding (a temporary) carries no live count of its own; dropping it drops it as its
    # view (the borrow's drop: its reservation ends) and drops the pointer (the referent is the owner's).
    x.append(
        e.impl_interface(
            e.v("lat"),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "__vd",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                drop_i(e),
                                "drop",
                                lookup_v(e, xx(e), view(), drop_i(e)),
                                rec_xl(e, p("cv", retag_m(e, a(e, "cv"), view(), code_t(e)))),
                            ),
                            code_t(e),
                        ),
                    ),
                    e.let("v", retag_m(e, a(e, "cv"), borrows.ref_type(e, under(), borrows.bk(e, False)), code_t(e))),
                    e.ret(e.call(e.mb.eval_drop_value(), rec_xl(e, p("cv", e.v("v"))))),
                ),
            ),
        )
    )
    # The borrow layer's checks (values.atz's interfaces, dispatched when the view answers them): the view's
    # implementations over the reference as its view; a carried result is a level reference over the carried view.
    for iface, name, fields, ret in [
        ("leaves_i", "leaves", [], None),
        ("escape_i", "escape", [], None),
        ("plain_i", "plain", [p("cv", as_view(a(e, "cv")))], None),
    ]:
        x.append(
            e.impl_interface(
                e.v("lat"),
                values_t(iface),
                p(name, body(e, e.ret(view_bim(values_i(iface), name, *fields)))),
            )
        )
    x.append(
        e.impl_interface(
            e.v("lat"),
            values_t("arg_i"),
            p("arg_hold", body(e, e.ret(view_bim(values_i("arg_i"), "arg_hold")))),
            p(
                "arg_release",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            values_i("arg_i"),
                            "arg_release",
                            lookup_v(e, xx(e), view(), values_i("arg_i")),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("id", a(e, "id"))),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lat"),
            values_t("carry_i"),
            p(
                "carry",
                body(
                    e,
                    e.let(
                        "vr",
                        unwrap_cve_m(e, view_bim(values_i("carry_i"), "carry", p("cv", as_view(a(e, "cv"))))),
                    ),
                    e.ret(ok_cve(e, as_lat(e.v("vr")))),
                ),
            ),
        )
    )

    def lat_set():
        return in_(e, "set")

    x.append(
        e.impl_interface(
            e.v("latb"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    # the view's binding loads a borrow rooted at the binding (holding its reservation): the level
                    # type over it; a parameter's is the declared level type (the borrow's reservation ends: what the
                    # parameter references lives in the caller, which checks it, so it may be returned)
                    e.ret(
                        use_then(
                            e,
                            binding_use(
                                e,
                                in_(e, "inner"),
                                mk(
                                    e,
                                    "latsetter",
                                    p("setter", a(e, "setter")),
                                    p("lat", in_(e, "lat")),
                                    p("set", in_(e, "set")),
                                    p("level", in_(e, "level")),
                                    p("declared", in_(e, "declared")),
                                ),
                                a(e, "code"),
                            ),
                            lambda u: e.if_else(
                                in_(e, "declared"),
                                e.seq(
                                    borrows.reservation_end(e, cve_type(e, u)),
                                    e.ret(as_er(e, retag(e, u, in_(e, "lat")), cve_t(e))),
                                ),
                                as_er(e, retag(e, u, _lat_with_view(e, in_(e, "lat"), cve_type(e, u))), cve_t(e)),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
            # a reference may be dropped at any time: nothing to check (it stops holding its level)
            p("drop", bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e))),
            p(
                "fork",
                _latb(
                    e,
                    tm.fork_inner(e, binding_t(e), in_(e, "inner")),
                    in_(e, "lat"),
                    lat_set(),
                    in_(e, "level"),
                    in_(e, "declared"),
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
                            e.call_m(reinterpret(e, e.v("o"), "latb"), "inner", e.tup()),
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
                    e.ret(
                        e.eresult_ok(
                            binding_t(e),
                            _latb(e, e.v("m"), in_(e, "lat"), lat_set(), in_(e, "level"), in_(e, "declared")),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("latsetter"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "latb")),
            p(
                "set",
                setter_set(
                    e,
                    in_(e, "setter"),
                    _latb(e, a(e, "new_binding"), in_(e, "lat"), in_(e, "set"), in_(e, "level"), in_(e, "declared")),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def _at_factory(e, x):
    """`lifetimes.at({set, index, under})`, in the borrow layer: the level type of a set over `under`, its view (what
    its fields and methods are reached through, and what the borrow layer's checks delegate to) the declared shared
    borrow type of `under` with no provenance (a value of the declared type is a pointer, bound as one; the level
    holds the owner's shared borrow). `lset` names the set type here (the sets' level exports it)."""
    fn_def(
        e,
        x,
        TARGET,
        "c_at",
        e.rec(p("set", t(e, "lset")), p("index", int_t(e)), p("under", ty(e))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_at",
        body(
            e,
            e.ret(
                _lat_of(
                    e,
                    a(e, "set"),
                    a(e, "index"),
                    a(e, "under"),
                    borrows.lb(
                        e,
                        borrows.bk(e, False),
                        a(e, "under"),
                        e.opt_none(ty(e)),
                        e.b(True),
                        borrows.no_origin(e),
                        borrows.empty_path(e),
                        e.opt_none(int_t(e)),
                    ),
                )
            ),
        ),
    )
    # `at_view({set, index, under, view})`: the level type over a given view (a borrow carrying a root's provenance:
    # destructor.atz's cast of an owned binding's reference to a level type), for host code.
    fn_def(
        e,
        x,
        TARGET,
        "c_at_view",
        e.rec(p("set", t(e, "lset")), p("index", int_t(e)), p("under", ty(e)), p("view", ty(e))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_at_view",
        body(e, e.ret(_lat_of(e, a(e, "set"), a(e, "index"), a(e, "under"), a(e, "view")))),
    )
    fail = tm.fail_ret(e)

    def at_check(arg):
        index = e.fld(arg, "index")
        count = e.call_m(e.fld(arg, "set"), "count", e.tup())
        return [
            e.if_only(
                e.mb.operator_lt(index, e.int_of(0)),
                fail(
                    e.cat(
                        e.s("lifetimes.at: level "),
                        to_str(e, index),
                        e.s(" is negative"),
                    )
                ),
            ),
            e.if_only(
                e.mb.operator_ge(index, count),
                fail(
                    e.cat(
                        e.s("lifetimes.at: level "),
                        to_str(e, index),
                        e.s(" is beyond the set's "),
                        to_str(e, count),
                        e.s(" levels"),
                    )
                ),
            ),
        ]

    tm.const_factory(
        e,
        x,
        "at_b",
        "lifetimes.at",
        e.v("c_at"),
        (
            "rec",
            [
                ("set", ("obj", e.lower(t(e, "lset")))),
                ("index", "int"),
                ("under", "type"),
            ],
        ),
        check=at_check,
    )


def _level_objs(e, x):
    """The owner and level objects, over the finished set type and the borrow layer (the tracker an owner binding
    is a root in, the borrow types a level reference's view is one of)."""
    set_f = [p("set", t(e, "lset"))]
    def_iface(e, x, "lown_m", *set_f, p("under", ty(e)))
    # an owner binding's root in the tracker: its state and id there
    root_f = [p("st", rstate_t(e, module=True)), p("tid", int_t(e))]
    def_iface(
        e,
        x,
        "luref_m",
        p("lown", ty(e)),
        p("inner", binding_t(e)),
        p("setter", setter_t(e)),
        p("level", borrows.opt_int_t(e)),
        *set_f,
        *root_f,
    )
    def_obj(
        e,
        x,
        "lown",
        "lifetime owner type",
        e.rec(p("set", t(e, "lset")), p("under", ty(e))),
    )
    def_obj(
        e,
        x,
        "lbinding",
        "lifetime owner binding",
        e.rec(
            p("inner", binding_t(e)),
            p("lown", ty(e)),
            p("level", borrows.opt_int_t(e)),
            *set_f,
            *root_f,
        ),
    )
    def_obj(
        e,
        x,
        "lsetter",
        "lifetime owner binding setter",
        e.rec(
            p("setter", setter_t(e)),
            p("lown", ty(e)),
            p("level", borrows.opt_int_t(e)),
            *set_f,
            *root_f,
        ),
    )
    def_obj(
        e,
        x,
        "luref",
        "lifetime reference type",
        e.rec(
            p("lown", ty(e)),
            p("inner", binding_t(e)),
            p("setter", setter_t(e)),
            p("level", borrows.opt_int_t(e)),
            *set_f,
            *root_f,
        ),
    )
    def_obj(
        e,
        x,
        "lat",
        "lifetime level type",
        e.rec(p("set", t(e, "lset")), p("level", int_t(e)), p("under", ty(e)), p("view", ty(e))),
    )
    def_obj(
        e,
        x,
        "latb",
        "lifetime level binding",
        e.rec(p("inner", binding_t(e)), p("lat", ty(e)), *set_f, p("level", int_t(e)), p("declared", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "latsetter",
        "lifetime level binding setter",
        e.rec(p("setter", setter_t(e)), p("lat", ty(e)), *set_f, p("level", int_t(e)), p("declared", bool_t(e))),
    )
    for f, ft in [
        ("inner", binding_t(e)),
        ("level", borrows.opt_int_t(e)),
        ("st", rstate_t(e, module=True)),
        ("tid", int_t(e)),
    ]:
        x.append(
            e.method_impl(e.v("lbinding"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f)))
        )
    x.append(
        e.method_impl(
            e.v("latb"),
            "inner",
            e.tup(),
            e.option_type_some(binding_t(e)),
            e.mb.opt_none_type(),
            e.stage(in_(e, "inner")),
        )
    )
    # a level binding holds its level (`holder_m`) while it is bound
    x.append(
        e.impl_interface(
            e.v("latb"),
            t(e, "holder_m"),
            p("levels", e.list_new(lvlh_t(e), e.rec(p("set", in_(e, "set")), p("level", in_(e, "level"))))),
        )
    )


def module(e, variant="public"):
    if variant == "public":
        lib = e.import_local("lifetimes_sys", FILE_SYS)
        return [e.let("sys", lib), e.ret(e.rec(*[p(n, e.fld(e.v("sys"), n)) for n in PUBLIC_EXPORTS]))]
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_obj(
        e,
        x,
        "lset",
        "lifetime set",
        e.rec(
            p("id", unique_t(e)),
            p("name", str_(e)),
            p("count", int_t(e)),
            p("ids", int_t(e)),
            p("activations", e.list_type(_act_t(e))),
        ),
    )
    def_iface(e, x, "lat_m", p("set", t(e, "lset")), p("level", int_t(e)), p("under", ty(e)), p("view", ty(e)))
    # A root binding of the tracker (an owner, borrow, payload borrow or union binding): `tracked`, its own state.
    def_iface(e, x, "root_m", p("tracked", rstate_t(e, module=True)))
    # A binding holding levels (an owner with a level, a level reference, a leveled owned binding): `levels`, the
    # set and level of each; a set's `release` scans the live scope for them.
    def_iface(e, x, "holder_m", p("levels", e.list_type(lvlh_t(e, module=True))))
    _borrow_fns(e, x)
    _lset(e, x)
    _lset_borrows(e, x)
    # The set and type factories as const functions (constants in, constants out); the host functions (`h_set`...)
    # are for host code.
    fail = tm.fail_ret(e)
    tm.const_factory(
        e,
        x,
        "set_b",
        "lifetimes.set",
        e.v("c_set"),
        ("rec", [("name", "str"), ("count", "int")]),
        check=lambda arg: [
            e.if_only(
                e.mb.operator_lt(e.fld(arg, "count"), e.int_of(1)),
                fail("lifetimes.set: count must be at least 1"),
            )
        ],
    )
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("set", e.fld(e.v("set_b"), "func")),
                p("h_set", e.v("c_set")),
                p("h_common", e.v("h_common")),
                p("lat_m", t(e, "lat_m")),
                p("lat_m_id", e.v("lat_m_id")),
                p("root_m", t(e, "root_m")),
                p("holder_m", t(e, "holder_m")),
                p("lset", t(e, "lset")),
            )
        )
    )
    # The borrow checking, one level above the sets: the tracker every root and borrow binding registers with (a set
    # whose levels are unused: one) is made with the finished set constructor, and the borrow objects (borrows.py)
    # are defined over it.
    x2 = []
    x2.append(e.let("values", e.import_local("values", values.FILE)))
    x2.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(e, x2)
    x2.append(e.let("k1", e.lower(e.mb.seq(x))))
    for n in ["set", "lat_m_id", "h_set", "h_common"]:
        x2.append(e.let(n, e.fld(e.v("k1"), n)))
    # the level interface and the set type, as the sets' module names them (`t(e, name)`)
    for n in ["lat_m", "root_m", "holder_m", "lset"]:
        x2.append(e.let(n, e.rec(p("type", e.fld(e.v("k1"), n)))))
    x2.append(
        e.let(
            "tracker",
            e.call(e.v("h_set"), e.rec(p("name", e.s("borrows")), p("count", e.int_of(1)))),
        )
    )
    # the key of the sys-only `raw` field of a reference to an owned thing (borrows.py `is_raw_key`)
    x2.append(e.let("raw_key", fresh_unique(e)))
    x2.append(e.let("d", e.define()))
    x2.append(e.option_type_let())
    borrows.defs(e, x2)
    borrows.build(e, x2)
    _level_objs(e, x2)
    _lown(e, x2)
    _lbinding_impl(e, x2)
    _luref(e, x2)
    _lat(e, x2)
    # `lifetimes.own({set, under})`: the owning type of a set, as a host function (`lifetimes.at` is the borrow
    # layer's, below: a level type's view is a borrow type).
    fn_def(e, x2, TARGET, "c_own", e.rec(p("set", t(e, "lset")), p("under", ty(e))), ty(e))
    fn_impl(
        e, x2, "c_own", body(e, e.ret(e.mb.as_(mk(e, "lown", p("set", a(e, "set")), p("under", a(e, "under"))), ty(e))))
    )
    tm.const_factory(
        e,
        x2,
        "own_b",
        "lifetimes.own",
        e.v("c_own"),
        ("rec", [("set", ("obj", e.lower(t(e, "lset")))), ("under", "type")]),
    )
    borrows.func_builder(e, x2)
    _at_factory(e, x2)
    x2.append(e.let("at", e.fld(e.v("at_b"), "func")))
    x2.append(e.let("own", e.fld(e.v("own_b"), "func")))
    x2.append(e.finish(e.v("d")))
    # The level API: the level types' interface (its id for dispatch tables) and the set type a level names.
    level_exports = [
        ("at", "at"),
        ("at_view", "c_at_view"),
        ("own", "own"),
        ("level_m_id", "lat_m_id"),
    ]
    x2.append(
        e.ret(
            e.rec(
                p("set", e.v("set")),
                p("ref", e.v("c_ref")),
                p("mut", e.v("c_mut")),
                p("ref_type", e.fld(e.v("ref_type_b"), "func")),
                p("mut_type", e.fld(e.v("mut_type_b"), "func")),
                p("input", e.fld(e.v("input_b"), "func")),
                p("output", e.fld(e.v("output_b"), "func")),
                p("call_of", e.fld(e.v("call_of_b"), "func")),
                *[p(n, e.v(local)) for n, local in level_exports],
                p("level_m", t(e, "lat_m")),
                p("set_t", t(e, "lset")),
                *borrows.exports(e),
            )
        )
    )

    return x2
