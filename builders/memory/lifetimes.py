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

Branches: the compiler forks every binding per branch and merges afterwards, and emits each exit path's cleanup by
dropping the forked bindings speculatively. The set therefore keeps one live table per fork generation: a fork burst
(the forks of one branch: one fork per binding, told from the next branch's burst by a binding forking again) copies
its source generation's table, events in a branch only touch that branch's table, and a merge (one per binding of a
join, likewise) continues from the table of a branch that did not drop the merged binding (one that did had exited).

Owners have the runtime representation of `under` (they are retagged values); a level reference `L<i>(under)` is the
target's reference to the owner's place (the compiler's reference aspect), as a borrow is: writes through it reach the owner, and it reads
as the place (its fields, operators and conversions are the place's).

A set is also a borrow tracker, and the module keeps one (`tracker`) for the borrow checking it provides over any
owner type (`owner_m`, a type over an `under` it owns: destructor.atz's owned types; borrows.py builds this part):
`lifetimes.ref(T)` and `lifetimes.mut(T)` are the shared and mutable borrow types over `T` (an owner type's under,
else `T` itself), every binding of an owner or a borrow is a root, and what is reached from a root's reference
(fields, elements, methods, `match`) carries the root and the path down from it; a mutable borrow excludes other
borrows of a related path, a shared one excludes mutable ones, until the borrowing binding drops, and a root cannot
be dropped, moved or reassigned while borrowed. In the tracker, a root (a tracked binding, by its id) has a list of
live borrow ids per generation; a borrow id names a reservation, a set of stakes, each on one root with a kind (`ref`
or `mut`) and a path (the field names from the root down; "*" an element): a reference's type names one id, the
tracker knows what it covers (a block landing fed by two arms borrows both roots under the landing's own id, `adopt`:
the landing's type is the arrivals' join, values.atz's `join_i`, a borrow of the lesser kind over the first rooted
arrival's provenance holding a fresh reservation every arrival's cast joins).
`borrow` registers one stake, refusing it while a live borrow of a related path (one a prefix of the other) is
mutable or the new one is; `use_check` makes the same test for a temporary use by the holder of a reservation (its
own is not counted); `unborrow` ends one stake, `unborrow_all` every stake of an id in a generation; `root_drop`
refuses dropping, moving or reassigning a root while any borrow of it is live. A reservation (`reserve`) is a stake
registered without a check for a reference that exists as a value but is not bound yet (shared for a reference a load
makes, of the cast's kind for one a cast to a borrow type makes): it refuses conflicting uses and borrows by others
until the value is consumed (`unreserve` ends it in every generation it was copied into); `derive` makes the
reservation of a reference derived from another (a part reached, a cast: the stakes narrowed to the part), and
`borrow_as` makes a reservation a checked borrow (bound, a call's argument or receiver, a block's carried result),
under a new id or in place.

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
    merge_gen,
    same_set,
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
    bim0,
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
    in_,
    int_t,
    is_equal,
    loc,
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


def _live_t(e):
    """One live count: the fork generation, the level and the number of live bindings carrying it there."""
    return e.rec(p("gen", int_t(e)), p("level", int_t(e)), p("n", int_t(e)))


def _ints_t(e):
    return e.list_type(int_t(e))


def _act_t(e):
    """One pending receiver activation (`activate`): the root, the receiver's path of it, its reservation, the call."""
    return e.rec(p("root", int_t(e)), p("path", path_t(e)), p("id", int_t(e)), p("loc", e.types_loc()))


def _bkey(e, gen, root):
    return e.cat(to_str(e, gen), e.s("/"), to_str(e, root))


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


def _lkey(e, gen, level):
    return e.cat(to_str(e, gen), e.s(":"), to_str(e, level))


def _lbinding(e, inner, lown, level, gen, id_, set_, tgen, tid):
    """An owner binding: its level in its set (`gen`/`id` there) and its root in the tracker (`tgen`/`tid`)."""
    return mk(
        e,
        "lbinding",
        p("inner", inner),
        p("lown", lown),
        p("level", level),
        p("gen", gen),
        p("id", id_),
        p("set", set_),
        p("tgen", tgen),
        p("tid", tid),
    )


def _latb(e, inner, lat, gen, id_, set_, declared):
    """A level binding: live at its level in its set (`gen`/`id` there); `declared` for a parameter's (its loads
    are the declared level type: what it references lives in the caller)."""
    return mk(
        e,
        "latb",
        p("inner", inner),
        p("lat", lat),
        p("gen", gen),
        p("id", id_),
        p("set", set_),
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


def _acquire(e, set_, gen, level):
    return e.call_m(set_, "acquire", e.rec(p("gen", gen), p("level", level)))


def _release_er(e, set_, gen, level, id_, check):
    return e.call_m(
        set_,
        "release",
        e.rec(
            p("loc", loc(e)),
            p("gen", gen),
            p("level", level),
            p("id", id_),
            p("check", check),
        ),
    )


def _release_m(e, set_, gen, level, id_, check, ret_inner):
    return unwrap_m(e, _release_er(e, set_, gen, level, id_, check), ret_inner)


def _event(e, set_, gen):
    return e.seq(e.let("__ev", e.call_m(set_, "event", gen)))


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


def _rkey(e, root, id_):
    return e.cat(to_str(e, root), e.s("/"), to_str(e, id_))


def _lset_borrows(e, x):
    """The borrow tracker methods of the set (see the module doc). A reservation (one id) covers a set of stakes, each
    a root, a path of it and a kind: a value's type names one id (its `held`), the tracker knows what the id covers,
    so a value can borrow more than its own root (a block landing fed by two arms borrows both arms' roots, `adopt`)
    while its type, fixed where it was first made, stays the same. The live borrow ids of a root in a generation are
    a list (`borrows`, keyed "gen/root"); a stake's kind and path are keyed "root/id" (`bkinds`, `bpaths`); the roots
    an id has a stake on are `bstakes` (by id); `blocs` and `bhows` (where and how an id was registered, for its
    errors) are by id; `broots` lists the roots with a borrow list per generation, for copying a generation; `bgens`
    lists the generations holding each id, for ending a reservation wherever it was copied; `activations` are the
    receivers of calls mutating them that await their mutable borrow at the call (`activate`)."""
    eres_int = e.call(e.mb.types_eresult(), e.mb.types_int_box())
    counter = [0]

    def fresh(prefix):
        counter[0] += 1
        return prefix + str(counter[0])

    def ids_of(gen, root, bind):
        """Statements binding `bind` to the live borrow ids of `root` in `gen` (an empty list when none)."""
        return [
            e.let(bind + "_k", _bkey(e, gen, root)),
            e.let(
                bind,
                e.if_else(
                    e.call_m(in_(e, "borrows"), "has", e.v(bind + "_k")),
                    e.call_m(in_(e, "borrows"), "get", e.v(bind + "_k")),
                    e.list_new(int_t(e)),
                ),
            ),
        ]

    def kind_of(root, id_):
        return e.mb.as_(
            e.call_m(in_(e, "bkinds"), "get", _rkey(e, root, id_)),
            e.lower(borrows.bkind_t(e)),
        )

    def path_of(root, id_):
        return e.call_m(in_(e, "bpaths"), "get", _rkey(e, root, id_))

    def loc_of(id_):
        return e.call_m(in_(e, "blocs"), "get", to_str(e, id_))

    def roots_of(id_):
        """Expression: the roots reservation `id_` has a stake on (an empty list for an unknown id)."""
        return e.if_else(
            e.call_m(in_(e, "bstakes"), "has", to_str(e, id_)),
            e.call_m(in_(e, "bstakes"), "get", to_str(e, id_)),
            e.list_new(int_t(e)),
        )

    def has_stake(id_, root):
        """Expression: whether reservation `id_` has a stake on `root`."""
        v = fresh("__hs")
        return tm.any_of(e, roots_of(id_), v, e.eq(e.v(v), root), v + "l")

    def conflict_check(ids, root, path, kind, loc_, excepts, what, via):
        """Statements leaving the method (label `m`) with an error for every live borrow in `ids` (the live ids of
        `root`) other than those in `excepts` (the user's own reservations) and those in `via` (the payload bindings
        the user reaches the root through: it derives from their borrows) that conflicts with a `kind` use of `path`.
        """
        bid = fresh("__bid")
        cc = fresh("__cc")
        ex = fresh("__ex")
        cv = fresh("__cv")
        g3 = fresh("__g")
        loop = e.foreach(
            e.v(ids),
            bid,
            e.if_only(
                and_b(
                    e,
                    e.not_(
                        or_b(
                            e,
                            tm.any_of(e, excepts, ex, e.eq(e.v(ex), e.v(bid)), ex + "l"),
                            tm.any_of(e, via, cv, e.eq(e.v(cv), e.v(bid)), cv + "l"),
                        )
                    ),
                    and_b(
                        e,
                        hf_rec(e, "h_related", p("a", path_of(root, e.v(bid))), p("b", path)),
                        or_b(
                            e,
                            borrows.is_mut(e, kind),
                            borrows.is_mut(e, kind_of(root, e.v(bid))),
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
                            hf(e, "h_path_desc", path_of(root, e.v(bid))),
                            e.s(" is borrowed "),
                            _kind_desc(e, kind_of(root, e.v(bid))),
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
                        loc_of(e.v(bid)),
                        e.cat(
                            e.s("borrow: "),
                            hf(e, "h_path_desc", path_of(root, e.v(bid))),
                            e.s(" is borrowed here ("),
                            e.call_m(in_(e, "bhows"), "get", to_str(e, e.v(bid))),
                            e.s(" id "),
                            to_str(e, e.v(bid)),
                            e.s(", use in gen "),
                            to_str(e, a(e, "gen")),
                            e.s("), still live at the conflicting use"),
                        ),
                    ),
                    e.foreach(
                        e.call_m(in_(e, "bgens"), "get", to_str(e, e.v(bid))),
                        g3,
                        e.seq(
                            _err_add(
                                e,
                                cc,
                                loc_of(e.v(bid)),
                                e.cat(e.s("registered in gen "), to_str(e, e.v(g3))),
                            ),
                            e.if_only(
                                e.call_m(in_(e, "dropped"), "has", _lkey(e, e.v(g3), e.v(bid))),
                                _err_add(
                                    e,
                                    cc,
                                    loc_of(e.v(bid)),
                                    e.cat(e.s("dropped in gen "), to_str(e, e.v(g3))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
        return [tm.gather_let(e, cc), loop, _errs_leave(e, cc)]

    def add_once(map_, key, elem):
        """Statement: `elem` appended to the int list at `key` of `map_` (made when absent) unless already in it."""
        v = fresh("__ao")
        return e.seq(
            e.if_only(
                e.not_(e.call_m(in_(e, map_), "has", key)),
                e.call_m(in_(e, map_), "put", e.tup(key, e.list_new(int_t(e)))),
            ),
            e.if_only(
                e.not_(tm.any_of(e, e.call_m(in_(e, map_), "get", key), v, e.eq(e.v(v), elem), v + "l")),
                e.push(e.call_m(in_(e, map_), "get", key), elem),
            ),
        )

    def stake_put(gen, root, path, kind, id_, loc_, how):
        """Statements: reservation `id_` has a stake of `kind` on `path` of `root` in `gen` (no conflict check; a stake
        it already has on the root is replaced), registered at `loc_` as `how` (named by the errors of a drop it
        outlives and of a use it refuses)."""
        ids = fresh("__ids")
        nids = fresh("__nids")
        bid = fresh("__b")
        return [
            *ids_of(gen, root, ids),
            e.let(nids, e.list_new(int_t(e))),
            e.foreach(e.v(ids), bid, e.push(e.v(nids), e.v(bid))),
            e.if_only(
                e.not_(tm.any_of(e, e.v(ids), bid + "a", e.eq(e.v(bid + "a"), id_), bid + "al")),
                e.push(e.v(nids), id_),
            ),
            e.call_m(in_(e, "bkinds"), "put", e.tup(_rkey(e, root, id_), kind)),
            e.call_m(in_(e, "bpaths"), "put", e.tup(_rkey(e, root, id_), path)),
            e.call_m(in_(e, "blocs"), "put", e.tup(to_str(e, id_), loc_)),
            e.call_m(in_(e, "bhows"), "put", e.tup(to_str(e, id_), e.s(how) if isinstance(how, str) else how)),
            add_once("bgens", to_str(e, id_), gen),
            add_once("bstakes", to_str(e, id_), root),
            put_ids(gen, root, e.v(nids)),
        ]

    def put_ids(gen, root, ids):
        """Statement: the live borrow ids of `root` in `gen` become `ids`; the root is listed in the generation's
        `broots` once, when it first gets a list there (a root listed once per update made every copy of the
        generation copy its borrows once per update, and every copy note the generation that many times in `bgens`:
        growth without bound over a body's registrations and ends)."""
        gk = fresh("__gk")
        return e.seq(
            e.let(gk, to_str(e, gen)),
            e.if_only(
                e.not_(e.call_m(in_(e, "broots"), "has", e.v(gk))),
                e.call_m(in_(e, "broots"), "put", e.tup(e.v(gk), e.list_new(int_t(e)))),
            ),
            e.if_only(
                e.not_(e.call_m(in_(e, "borrows"), "has", _bkey(e, gen, root))),
                e.push(e.call_m(in_(e, "broots"), "get", e.v(gk)), root),
            ),
            e.call_m(in_(e, "borrows"), "put", e.tup(_bkey(e, gen, root), ids)),
        )

    def path_cat(path, ext, bind):
        """Statements binding `bind` to the path `path` extended by the keys `ext`."""
        c = fresh("__pc")
        return [
            e.let(bind, e.list_new(e.mb.types_constkey())),
            e.foreach(path, c, e.push(e.v(bind), e.v(c))),
            e.foreach(ext, c + "x", e.push(e.v(bind), e.v(c + "x"))),
        ]

    def copy_stakes(id_, gens, loc_, how):
        """Statement: every stake of `id_` registered (unchecked) in every generation of `gens`."""
        g = fresh("__cg")
        r = fresh("__cr")
        return e.foreach(
            gens,
            g,
            e.foreach(
                roots_of(id_),
                r,
                e.seq(*stake_put(e.v(g), e.v(r), path_of(e.v(r), id_), kind_of(e.v(r), id_), id_, loc_, how)),
            ),
        )

    def event():
        return e.let(fresh("__ev"), e.call_m(outer(e), "event", a(e, "gen")))

    def ok0():
        return e.mb.return_to("m", e.eresult_ok(e.mb.types_int_box(), e.int_of(0)))

    # borrow({loc, gen, root, path, kind, id, via}): binding `id` borrows `path` of `root` with `kind` in `gen`,
    # through the payload bindings `via` (their borrows do not conflict with it).
    method(
        e,
        x,
        "lset",
        "borrow",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("root", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("id", int_t(e)),
            p("via", e.list_type(int_t(e))),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                event(),
                *ids_of(a(e, "gen"), a(e, "root"), "ids"),
                *conflict_check(
                    "ids",
                    a(e, "root"),
                    a(e, "path"),
                    a(e, "kind"),
                    a(e, "loc"),
                    e.list_new(int_t(e)),
                    e.dstr("borrow"),
                    a(e, "via"),
                ),
                *stake_put(a(e, "gen"), a(e, "root"), a(e, "path"), a(e, "kind"), a(e, "id"), a(e, "loc"), "bound"),
                ok0(),
            ),
        ),
    )
    # use_check({loc, gen, root, path, kind, except, via, what}): a temporary `kind` use of `path` of `root` (a call's
    # receiver, a read, an assignment) by the holder of reservation `except` (an option) reaching the root through the
    # payload bindings `via`: refused while a conflicting borrow is live.
    method(
        e,
        x,
        "lset",
        "use_check",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("root", int_t(e)),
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
                event(),
                *ids_of(a(e, "gen"), a(e, "root"), "ids"),
                e.let("exs", e.list_new(int_t(e))),
                e.if_only(e.fld(a(e, "except"), "is_some"), e.push(e.v("exs"), e.fld(a(e, "except"), "value"))),
                *conflict_check(
                    "ids", a(e, "root"), a(e, "path"), a(e, "kind"), a(e, "loc"), e.v("exs"), a(e, "what"), a(e, "via")
                ),
                ok0(),
            ),
        ),
    )
    # reserve({loc, gen, root, path, kind, id}): a reference to `path` of `root` exists as a value (not yet bound): a
    # borrow of `kind` registered without a check (its uses are checked), which refuses conflicting uses and borrows
    # by others (any, for a mutable one; mutable ones, for a shared one) until it is consumed, bound (then it borrows
    # at its kind) or dropped.
    method(
        e,
        x,
        "lset",
        "reserve",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("root", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("id", int_t(e)),
        ),
        int_t(e),
        e.seq(
            event(),
            *stake_put(a(e, "gen"), a(e, "root"), a(e, "path"), a(e, "kind"), a(e, "id"), a(e, "loc"), "reserved"),
            e.ret(a(e, "id")),
        ),
    )
    # derive({loc, gen, from, id, root, path, kind, ext, how}): a reference derived (an access of a part, a cast) from
    # a reference rooted at `root` holding reservation `from` (an option: none for a root's own reference, an owned
    # binding's) holds reservation `id`: its primary stake of `kind` on `root` at `path` (the derived type's own
    # provenance), or where `from` has a stake on `root` at a prefix of the source's path (a landing's two arrivals
    # from one root, joined) at that stake's path extended by the keys `ext` as far as it agrees with `path` (the
    # join kept); and, for every other stake of `from`, one of the same kind on that stake's path extended by `ext`
    # (a landing's second root, borrowed by what is reached through the landing value as well). Unchecked (the
    # derived reference's uses are checked); the caller ends `from`.
    method(
        e,
        x,
        "lset",
        "derive",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("from", borrows.opt_int_t(e)),
            p("id", int_t(e)),
            p("root", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("ext", path_t(e)),
            p("how", str_(e)),
        ),
        int_t(e),
        e.seq(
            event(),
            e.let(
                "pp",
                e.if_else(
                    and_b(
                        e,
                        e.fld(a(e, "from"), "is_some"),
                        has_stake(e.fld(a(e, "from"), "value"), a(e, "root")),
                    ),
                    e.seq(
                        *path_cat(path_of(a(e, "root"), e.fld(a(e, "from"), "value")), a(e, "ext"), "dpp"),
                        e.ret(hf_rec(e, "h_common", p("a", e.v("dpp")), p("b", a(e, "path")))),
                    ),
                    a(e, "path"),
                ),
            ),
            *stake_put(a(e, "gen"), a(e, "root"), e.v("pp"), a(e, "kind"), a(e, "id"), a(e, "loc"), a(e, "how")),
            e.if_only(
                e.fld(a(e, "from"), "is_some"),
                e.foreach(
                    roots_of(e.fld(a(e, "from"), "value")),
                    "dr",
                    e.if_only(
                        e.not_(e.eq(e.v("dr"), a(e, "root"))),
                        e.seq(
                            *path_cat(path_of(e.v("dr"), e.fld(a(e, "from"), "value")), a(e, "ext"), "dp"),
                            *stake_put(
                                a(e, "gen"),
                                e.v("dr"),
                                e.v("dp"),
                                kind_of(e.v("dr"), e.fld(a(e, "from"), "value")),
                                a(e, "id"),
                                a(e, "loc"),
                                a(e, "how"),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(a(e, "id")),
        ),
    )
    # borrow_as({loc, gen, from, to, root, path, kind, via, how}): a reference rooted at `root` (its own provenance:
    # `path` of it) holding reservation `from` (an option: none for a root's own reference) becomes a borrow (`how`: a
    # binding, a call's argument, a call's receiver, a block's carried result) held by `to` (the same id: the
    # reservation promoted in place, the type naming it unchanged): every stake of `from` is checked in `gen` against
    # the live borrows of its root (`from` and `to` excepted, and the payload bindings `via`), the primary one (on
    # `root`, at the stake's path: a landing's join kept) at `kind` and the others at their own kinds, then registered
    # under `to`; without a stake on `root` (no reservation), the borrow is of `path` at `kind`.
    method(
        e,
        x,
        "lset",
        "borrow_as",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("from", borrows.opt_int_t(e)),
            p("to", int_t(e)),
            p("root", int_t(e)),
            p("path", path_t(e)),
            p("kind", borrows.bkind_t(e)),
            p("via", e.list_type(int_t(e))),
            p("how", str_(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                event(),
                e.let("exs", e.list_new(int_t(e), a(e, "to"))),
                e.let("prim", e.rec(p("v", e.int_of(0)))),
                e.if_only(
                    e.fld(a(e, "from"), "is_some"),
                    e.seq(
                        e.let("bfr", e.fld(a(e, "from"), "value")),
                        e.push(e.v("exs"), e.v("bfr")),
                        e.foreach(
                            roots_of(e.v("bfr")),
                            "br",
                            e.seq(
                                e.if_only(
                                    e.eq(e.v("br"), a(e, "root")), e.mb.set(e.fld(e.v("prim"), "v"), e.int_of(1))
                                ),
                                e.let(
                                    "bkd",
                                    e.if_else(
                                        e.eq(e.v("br"), a(e, "root")), a(e, "kind"), kind_of(e.v("br"), e.v("bfr"))
                                    ),
                                ),
                                e.let("bpt", path_of(e.v("br"), e.v("bfr"))),
                                *ids_of(a(e, "gen"), e.v("br"), "bids"),
                                *conflict_check(
                                    "bids",
                                    e.v("br"),
                                    e.v("bpt"),
                                    e.v("bkd"),
                                    a(e, "loc"),
                                    e.v("exs"),
                                    a(e, "how"),
                                    a(e, "via"),
                                ),
                                *stake_put(
                                    a(e, "gen"), e.v("br"), e.v("bpt"), e.v("bkd"), a(e, "to"), a(e, "loc"), a(e, "how")
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.fld(e.v("prim"), "v"), e.int_of(0)),
                    e.seq(
                        *ids_of(a(e, "gen"), a(e, "root"), "pids"),
                        *conflict_check(
                            "pids",
                            a(e, "root"),
                            a(e, "path"),
                            a(e, "kind"),
                            a(e, "loc"),
                            e.v("exs"),
                            a(e, "how"),
                            a(e, "via"),
                        ),
                        *stake_put(
                            a(e, "gen"), a(e, "root"), a(e, "path"), a(e, "kind"), a(e, "to"), a(e, "loc"), a(e, "how")
                        ),
                    ),
                ),
                ok0(),
            ),
        ),
    )
    # activate({loc, root, path, id}): the receiver of a call that mutates it, held shared under reservation `id`
    # while the call's arguments are evaluated and converted, awaits its promotion to a mutable borrow at the call
    # (two-phase, as in Rust): an argument holding a borrow of its place for the call is refused (`activation_check`,
    # run by the arguments' `arg_hold`) until `deactivate` ends the wait; borrows ended by the conversion (an element
    # copied into a value argument) are not seen.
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
    # adopt({loc, gen, into, from, kind, via, loans}): a block landing holding reservation `into` (its first
    # arrival's, or its first loan's) is reached by another arrival in `gen`, the holder of reservation `from` (an
    # option: its id and the root of its primary stake; none for an arrival with no reservation of its own) reaching
    # it through the payload bindings `via`, and holding the loans `loans` besides: the landing value borrows the
    # arrival's roots too, for as long as it lives. The arrival's stakes (the primary at `kind`, the landing's; the
    # others as they are) and its loans' are checked in `gen` against the live borrows of their roots (`from`, `into`
    # and the loans' own ids excepted) and added under `into`; a root the landing already has a stake on gets one
    # stake, on the common prefix of the two paths, mutable if either is. The landing's stakes are then registered in every generation holding `into` (a merge
    # continues from one branch's table, so each branch's must hold them all). The caller ends `from` and the loans.
    method(
        e,
        x,
        "lset",
        "adopt",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("into", int_t(e)),
            p("from", e.call(e.mb.types_option(), e.rec(p("id", int_t(e)), p("root", int_t(e))))),
            p("kind", borrows.bkind_t(e)),
            p("via", e.list_type(int_t(e))),
            p("loans", e.list_type(borrows.loan_t(e, module=True))),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                event(),
                e.let("exs", e.list_new(int_t(e), a(e, "into"))),
                e.let("adds", e.list_new(borrows.loan_t(e))),
                e.foreach(a(e, "loans"), "alo", e.push(e.v("exs"), e.fld(e.v("alo"), "id"))),
                e.if_only(
                    e.fld(a(e, "from"), "is_some"),
                    e.seq(
                        e.let("afr", e.fld(a(e, "from"), "value", "id")),
                        e.let("afo", e.fld(a(e, "from"), "value", "root")),
                        e.push(e.v("exs"), e.v("afr")),
                        e.foreach(
                            roots_of(e.v("afr")),
                            "ar",
                            e.push(
                                e.v("adds"),
                                e.rec(
                                    p("root", e.v("ar")),
                                    p("path", path_of(e.v("ar"), e.v("afr"))),
                                    p(
                                        "kind",
                                        e.if_else(
                                            e.eq(e.v("ar"), e.v("afo")), a(e, "kind"), kind_of(e.v("ar"), e.v("afr"))
                                        ),
                                    ),
                                    p("id", e.v("afr")),
                                    p("via", a(e, "via")),
                                ),
                            ),
                        ),
                    ),
                ),
                e.foreach(a(e, "loans"), "ast", e.push(e.v("adds"), e.v("ast"))),
                e.foreach(
                    e.v("adds"),
                    "ad",
                    e.seq(
                        *ids_of(a(e, "gen"), e.fld(e.v("ad"), "root"), "aids"),
                        *conflict_check(
                            "aids",
                            e.fld(e.v("ad"), "root"),
                            e.fld(e.v("ad"), "path"),
                            e.fld(e.v("ad"), "kind"),
                            a(e, "loc"),
                            e.v("exs"),
                            e.dstr("a block landing's other arrival"),
                            e.fld(e.v("ad"), "via"),
                        ),
                        e.if_else(
                            has_stake(a(e, "into"), e.fld(e.v("ad"), "root")),
                            e.seq(
                                *stake_put(
                                    a(e, "gen"),
                                    e.fld(e.v("ad"), "root"),
                                    hf_rec(
                                        e,
                                        "h_common",
                                        p("a", path_of(e.fld(e.v("ad"), "root"), a(e, "into"))),
                                        p("b", e.fld(e.v("ad"), "path")),
                                    ),
                                    e.if_else(
                                        borrows.is_mut(e, kind_of(e.fld(e.v("ad"), "root"), a(e, "into"))),
                                        kind_of(e.fld(e.v("ad"), "root"), a(e, "into")),
                                        e.fld(e.v("ad"), "kind"),
                                    ),
                                    a(e, "into"),
                                    a(e, "loc"),
                                    "landing",
                                )
                            ),
                            e.seq(
                                *stake_put(
                                    a(e, "gen"),
                                    e.fld(e.v("ad"), "root"),
                                    e.fld(e.v("ad"), "path"),
                                    e.fld(e.v("ad"), "kind"),
                                    a(e, "into"),
                                    a(e, "loc"),
                                    "landing",
                                )
                            ),
                        ),
                    ),
                ),
                copy_stakes(
                    a(e, "into"), e.call_m(in_(e, "bgens"), "get", to_str(e, a(e, "into"))), a(e, "loc"), "landing"
                ),
                ok0(),
            ),
        ),
    )
    # unreserve({id}): reservation `id` ends, every stake of it in every generation holding it (a value is consumed
    # wherever control went since it was made).
    method(
        e,
        x,
        "lset",
        "unreserve",
        e.rec(p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.let("__ik", to_str(e, a(e, "id"))),
            e.if_only(
                e.call_m(in_(e, "bgens"), "has", e.v("__ik")),
                e.foreach(
                    e.call_m(in_(e, "bgens"), "get", e.v("__ik")),
                    "g0",
                    e.seq(
                        e.let(
                            "__n",
                            e.call_m(outer(e), "unborrow_all", e.rec(p("gen", e.v("g0")), p("id", a(e, "id")))),
                        )
                    ),
                ),
            ),
            e.ret(e.int_of(0)),
        ),
    )
    # unborrow_all({gen, id}): every stake of reservation `id` ends in `gen` (a borrow binding drops, a loan ends).
    method(
        e,
        x,
        "lset",
        "unborrow_all",
        e.rec(p("gen", int_t(e)), p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.foreach(
                roots_of(a(e, "id")),
                "ur",
                e.seq(
                    e.let(
                        "__n",
                        e.call_m(
                            outer(e),
                            "unborrow",
                            e.rec(p("gen", a(e, "gen")), p("root", e.v("ur")), p("id", a(e, "id"))),
                        ),
                    )
                ),
            ),
            e.ret(e.int_of(0)),
        ),
    )
    # unborrow({gen, root, id}): the stake of borrow `id` on `root` ends in `gen`; yields the borrows left.
    # Bookkeeping, not an event: a reservation ends in every generation holding it (`unreserve`), old ones included,
    # and the body's current generation must not follow them back.
    method(
        e,
        x,
        "lset",
        "unborrow",
        e.rec(p("gen", int_t(e)), p("root", int_t(e)), p("id", int_t(e))),
        int_t(e),
        e.seq(
            *ids_of(a(e, "gen"), a(e, "root"), "ids"),
            e.let("nids", e.list_new(int_t(e))),
            e.foreach(
                e.v("ids"),
                "bid",
                e.if_only(
                    e.not_(e.eq(e.v("bid"), a(e, "id"))),
                    e.push(e.v("nids"), e.v("bid")),
                ),
            ),
            put_ids(a(e, "gen"), a(e, "root"), e.v("nids")),
            count_let(e, "n"),
            count_loop(e, "n", e.v("nids")),
            e.ret(e.fld(e.v("n"), "v")),
        ),
    )
    # root_drop({loc, gen, root, id, what}): binding `id` (a root) is dropped, moved or reassigned (`what`) in `gen`:
    # refused while any borrow of it is live; marks the binding dropped for merges.
    method(
        e,
        x,
        "lset",
        "root_drop",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("root", int_t(e)),
            p("id", int_t(e)),
            p("what", str_(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                event(),
                e.call_m(
                    in_(e, "dropped"),
                    "put",
                    e.tup(_lkey(e, a(e, "gen"), a(e, "id")), e.int_of(1)),
                ),
                *ids_of(a(e, "gen"), a(e, "root"), "ids"),
                # every live borrow is reported
                tm.gather_let(e, "__rdc"),
                e.foreach(
                    e.v("ids"),
                    "bid",
                    e.seq(
                        _err_add(
                            e,
                            "__rdc",
                            a(e, "loc"),
                            e.cat(
                                e.s("borrow: the value is "),
                                a(e, "what"),
                                e.s(" while "),
                                hf(e, "h_path_desc", path_of(a(e, "root"), e.v("bid"))),
                                e.s(" is borrowed "),
                                _kind_desc(e, kind_of(a(e, "root"), e.v("bid"))),
                            ),
                        ),
                        _err_add(
                            e,
                            "__rdc",
                            loc_of(e.v("bid")),
                            e.cat(
                                e.s("borrow: "),
                                hf(e, "h_path_desc", path_of(a(e, "root"), e.v("bid"))),
                                e.s(" is borrowed here ("),
                                e.call_m(in_(e, "bhows"), "get", to_str(e, e.v("bid"))),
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
    it), a name, the level count, the live
    counts per generation and level, the dropped marks per (generation, binding), and the fork/merge burst state.
    """
    for f, ft in [
        ("id", unique_t(e)),
        ("name", str_(e)),
        ("count", int_t(e)),
        ("live", e.map_type(str_(e), _live_t(e))),
    ]:
        x.append(e.method_impl(e.v("lset"), f, e.tup(), e.option_type_some(ft), e.stage(in_(e, f))))
    # event(gen): a use, drop, bind or count change in generation `gen` closes any open fork/merge burst and makes
    # `gen` current in its function body (new bindings of that body join its current generation). A burst is never
    # split by another body's events: the compiler forks or merges one branch's bindings in one go.
    method(
        e,
        x,
        "lset",
        "event",
        int_t(e),
        int_t(e),
        e.seq(
            e.mb.set(in_(e, "open_fork_src"), e.opt_none(int_t(e))),
            e.mb.set(in_(e, "open_merge"), e.opt_none(int_t(e))),
            e.mb.set(in_(e, "open_fork_ids"), e.list_new(int_t(e))),
            e.mb.set(in_(e, "open_merge_ids"), e.list_new(int_t(e))),
            e.call_m(
                in_(e, "curs"), "put", e.tup(e.call_m(in_(e, "gen_body"), "get", to_str(e, e.v("arg"))), e.v("arg"))
            ),
            e.ret(e.v("arg")),
        ),
    )
    # cur_gen(body): the current generation of the function body `body` (`eval.scope_body`): a body the set has not
    # seen starts in a generation of its own with nothing live, so one function's bindings never meet another's.
    method(
        e,
        x,
        "lset",
        "cur_gen",
        unique_t(e),
        int_t(e),
        e.seq(
            e.if_only(
                e.call_m(in_(e, "curs"), "has", e.v("arg")),
                e.ret(e.mb.as_(e.call_m(in_(e, "curs"), "get", e.v("arg")), int_t(e))),
            ),
            e.mb.set(in_(e, "gens"), e.mb.operator_add(in_(e, "gens"), e.int_of(1))),
            e.let("g", in_(e, "gens")),
            e.call_m(in_(e, "gen_body"), "put", e.tup(to_str(e, e.v("g")), e.v("arg"))),
            e.call_m(in_(e, "curs"), "put", e.tup(e.v("arg"), e.v("g"))),
            e.ret(e.v("g")),
        ),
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
    # copy_gen(src): a new generation starting from `src`'s table.
    method(
        e,
        x,
        "lset",
        "copy_gen",
        int_t(e),
        int_t(e),
        e.seq(
            e.mb.set(in_(e, "gens"), e.mb.operator_add(in_(e, "gens"), e.int_of(1))),
            e.let("g", in_(e, "gens")),
            e.call_m(
                in_(e, "gen_body"),
                "put",
                e.tup(to_str(e, e.v("g")), e.call_m(in_(e, "gen_body"), "get", to_str(e, e.v("arg")))),
            ),
            e.let("adds", e.list_new(_live_t(e))),
            e.foreach(
                in_(e, "live"),
                "en",
                e.seq(
                    e.let("v", e.fld(e.v("en"), "value")),
                    e.if_only(
                        e.eq(e.fld(e.v("v"), "gen"), e.v("arg")),
                        e.push(
                            e.v("adds"),
                            e.rec(
                                p("gen", e.v("g")),
                                p("level", e.fld(e.v("v"), "level")),
                                p("n", e.fld(e.v("v"), "n")),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.v("adds"),
                "ad",
                e.call_m(
                    in_(e, "live"),
                    "put",
                    e.tup(_lkey(e, e.v("g"), e.fld(e.v("ad"), "level")), e.v("ad")),
                ),
            ),
            e.let("sk", to_str(e, e.v("arg"))),
            e.let("roots", e.list_new(int_t(e))),
            e.if_only(
                e.call_m(in_(e, "broots"), "has", e.v("sk")),
                e.foreach(
                    e.call_m(in_(e, "broots"), "get", e.v("sk")),
                    "r0",
                    e.push(e.v("roots"), e.v("r0")),
                ),
            ),
            e.call_m(in_(e, "broots"), "put", e.tup(to_str(e, e.v("g")), e.v("roots"))),
            e.foreach(
                e.v("roots"),
                "r1",
                e.seq(
                    e.let(
                        "cids",
                        e.call_m(in_(e, "borrows"), "get", _bkey(e, e.v("arg"), e.v("r1"))),
                    ),
                    e.call_m(
                        in_(e, "borrows"),
                        "put",
                        e.tup(_bkey(e, e.v("g"), e.v("r1")), e.v("cids")),
                    ),
                    e.foreach(
                        e.v("cids"),
                        "cid",
                        e.seq(
                            e.let("__ik", to_str(e, e.v("cid"))),
                            e.if_only(
                                e.not_(e.call_m(in_(e, "bgens"), "has", e.v("__ik"))),
                                e.call_m(
                                    in_(e, "bgens"),
                                    "put",
                                    e.tup(e.v("__ik"), e.list_new(int_t(e))),
                                ),
                            ),
                            e.push(e.call_m(in_(e, "bgens"), "get", e.v("__ik")), e.v("g")),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("g")),
        ),
    )
    # fork_gen({src, id}): the generation a fork of binding `id` (in generation `src`) joins. The forks of one
    # branch arrive in a burst with no events between them, so they share one generation; a binding forking a second
    # time in the burst is the next branch's.
    method(
        e,
        x,
        "lset",
        "fork_gen",
        e.rec(p("src", int_t(e)), p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.let(
                "same",
                and_b(
                    e,
                    and_b(
                        e,
                        e.fld(in_(e, "open_fork_src"), "is_some"),
                        e.eq(e.fld(in_(e, "open_fork_src"), "value"), a(e, "src")),
                    ),
                    e.not_(tm.any_of(e, in_(e, "open_fork_ids"), "__x", e.eq(e.v("__x"), a(e, "id")), "__has")),
                ),
            ),
            e.if_only(e.v("same"), e.push(in_(e, "open_fork_ids"), a(e, "id"))),
            e.if_only(e.v("same"), e.ret(in_(e, "open_fork_gen"))),
            e.let("g", e.call_m(outer(e), "copy_gen", a(e, "src"))),
            e.mb.set(in_(e, "open_fork_src"), e.opt_some(int_t(e), a(e, "src"))),
            e.mb.set(in_(e, "open_fork_gen"), e.v("g")),
            e.mb.set(in_(e, "open_fork_ids"), e.list_new(int_t(e), a(e, "id"))),
            e.mb.set(in_(e, "open_merge"), e.opt_none(int_t(e))),
            e.call_m(in_(e, "curs"), "put", e.tup(e.call_m(in_(e, "gen_body"), "get", to_str(e, e.v("g"))), e.v("g"))),
            e.ret(e.v("g")),
        ),
    )
    # merge_gen({gens, id}): the generation a merge continues in: copied from the first candidate generation that
    # did not drop binding `id` (a branch that dropped it exited); the merges of one join share one generation (a
    # binding merging a second time in the burst is the next join's). `merge_pick(())` is the index in `gens` of
    # the candidate the burst's generation was copied from (the same branch for every binding of the join: what
    # was registered per branch, a borrow, survives from that one), read without an event.
    method(
        e,
        x,
        "lset",
        "merge_gen",
        e.rec(p("gens", e.list_type(int_t(e))), p("id", int_t(e))),
        int_t(e),
        e.seq(
            e.let(
                "same",
                and_b(
                    e,
                    e.fld(in_(e, "open_merge"), "is_some"),
                    e.not_(tm.any_of(e, in_(e, "open_merge_ids"), "__x", e.eq(e.v("__x"), a(e, "id")), "__has")),
                ),
            ),
            e.if_only(e.v("same"), e.push(in_(e, "open_merge_ids"), a(e, "id"))),
            e.if_only(e.v("same"), e.ret(e.fld(in_(e, "open_merge"), "value"))),
            e.let("pick", e.rec(p("g", e.opt_none(int_t(e))), p("i", e.int_of(0)), p("n", e.int_of(0)))),
            e.foreach(
                a(e, "gens"),
                "g0",
                e.seq(
                    e.if_only(
                        e.not_(e.fld(e.v("pick"), "g", "is_some")),
                        e.if_only(
                            e.not_(
                                e.call_m(
                                    in_(e, "dropped"),
                                    "has",
                                    _lkey(e, e.v("g0"), a(e, "id")),
                                )
                            ),
                            e.seq(
                                e.mb.set(e.fld(e.v("pick"), "g"), e.opt_some(int_t(e), e.v("g0"))),
                                e.mb.set(e.fld(e.v("pick"), "i"), e.fld(e.v("pick"), "n")),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("pick"), "n")),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("pick"), "g", "is_some")),
                e.seq(
                    e.mb.set(e.fld(e.v("pick"), "g"), e.opt_some(int_t(e), e.call_m(a(e, "gens"), "get", e.int_of(0)))),
                    e.mb.set(e.fld(e.v("pick"), "i"), e.int_of(0)),
                ),
            ),
            e.let("g", e.call_m(outer(e), "copy_gen", e.fld(e.v("pick"), "g", "value"))),
            e.mb.set(in_(e, "open_merge"), e.opt_some(int_t(e), e.v("g"))),
            e.mb.set(in_(e, "open_merge_ids"), e.list_new(int_t(e), a(e, "id"))),
            e.mb.set(in_(e, "open_merge_pick"), e.fld(e.v("pick"), "i")),
            e.mb.set(in_(e, "open_fork_src"), e.opt_none(int_t(e))),
            e.call_m(in_(e, "curs"), "put", e.tup(e.call_m(in_(e, "gen_body"), "get", to_str(e, e.v("g"))), e.v("g"))),
            e.ret(e.v("g")),
        ),
    )
    method(e, x, "lset", "merge_pick", e.tup(), int_t(e), in_(e, "open_merge_pick"))
    # acquire({gen, level}): one more live binding at `level` in `gen`; yields the new count.
    method(
        e,
        x,
        "lset",
        "acquire",
        e.rec(p("gen", int_t(e)), p("level", int_t(e))),
        int_t(e),
        e.seq(
            e.let("__ev", e.call_m(outer(e), "event", a(e, "gen"))),
            e.let("k", _lkey(e, a(e, "gen"), a(e, "level"))),
            e.if_only(
                e.not_(e.call_m(in_(e, "live"), "has", e.v("k"))),
                e.call_m(
                    in_(e, "live"),
                    "put",
                    e.tup(
                        e.v("k"),
                        e.rec(
                            p("gen", a(e, "gen")),
                            p("level", a(e, "level")),
                            p("n", e.int_of(0)),
                        ),
                    ),
                ),
            ),
            e.let(
                "n",
                e.mb.operator_add(e.fld(e.call_m(in_(e, "live"), "get", e.v("k")), "n"), e.int_of(1)),
            ),
            e.call_m(
                in_(e, "live"),
                "put",
                e.tup(
                    e.v("k"),
                    e.rec(
                        p("gen", a(e, "gen")),
                        p("level", a(e, "level")),
                        p("n", e.v("n")),
                    ),
                ),
            ),
            e.ret(e.v("n")),
        ),
    )
    # release({loc, gen, level, id, check}): binding `id` at `level` is dropped in `gen`; with `check` (an owner),
    # anything live at a higher level in that generation is a lifetime violation.
    eres_int = e.call(e.mb.types_eresult(), e.mb.types_int_box())
    method(
        e,
        x,
        "lset",
        "release",
        e.rec(
            p("loc", e.types_loc()),
            p("gen", int_t(e)),
            p("level", int_t(e)),
            p("id", int_t(e)),
            p("check", bool_t(e)),
        ),
        eres_int,
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__ev", e.call_m(outer(e), "event", a(e, "gen"))),
                e.call_m(
                    in_(e, "dropped"),
                    "put",
                    e.tup(_lkey(e, a(e, "gen"), a(e, "id")), e.int_of(1)),
                ),
                # every level still alive is reported
                tm.gather_let(e, "__rlc"),
                e.foreach(
                    in_(e, "live"),
                    "en",
                    e.seq(
                        e.let("v", e.fld(e.v("en"), "value")),
                        e.if_only(
                            and_b(
                                e,
                                a(e, "check"),
                                and_b(
                                    e,
                                    e.eq(e.fld(e.v("v"), "gen"), a(e, "gen")),
                                    and_b(
                                        e,
                                        e.mb.operator_gt(e.fld(e.v("v"), "level"), a(e, "level")),
                                        e.mb.operator_gt(e.fld(e.v("v"), "n"), e.int_of(0)),
                                    ),
                                ),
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
                                    to_str(e, e.fld(e.v("v"), "level")),
                                    e.s(" is still alive"),
                                ),
                            ),
                        ),
                    ),
                ),
                _errs_leave(e, "__rlc"),
                e.let("k", _lkey(e, a(e, "gen"), a(e, "level"))),
                e.let(
                    "n",
                    e.mb.operator_sub(
                        e.fld(e.call_m(in_(e, "live"), "get", e.v("k")), "n"),
                        e.int_of(1),
                    ),
                ),
                e.call_m(
                    in_(e, "live"),
                    "put",
                    e.tup(
                        e.v("k"),
                        e.rec(
                            p("gen", a(e, "gen")),
                            p("level", a(e, "level")),
                            p("n", e.v("n")),
                        ),
                    ),
                ),
                e.mb.return_to("m", e.eresult_ok(e.mb.types_int_box(), e.v("n"))),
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
                    p("live", e.map_new(str_(e), _live_t(e))),
                    p("borrows", e.map_new(str_(e), _ints_t(e))),
                    p("bkinds", e.map_new(str_(e), e.lower(borrows.bkind_t(e)))),
                    p("bpaths", e.map_new(str_(e), path_t(e))),
                    p("blocs", e.map_new(str_(e), e.types_loc())),
                    p("bhows", e.map_new(str_(e), str_(e))),
                    p("bstakes", e.map_new(str_(e), _ints_t(e))),
                    p("broots", e.map_new(str_(e), _ints_t(e))),
                    p("bgens", e.map_new(str_(e), _ints_t(e))),
                    p("dropped", e.map_new(str_(e), e.mb.types_int_box())),
                    p("gens", e.int_of(0)),
                    p("curs", e.map_new(unique_t(e), e.mb.types_int_box())),
                    p("gen_body", e.map_new(str_(e), unique_t(e))),
                    p("ids", e.int_of(0)),
                    p("open_fork_src", e.opt_none(int_t(e))),
                    p("open_fork_gen", e.int_of(0)),
                    p("activations", e.list_new(_act_t(e))),
                    p("open_fork_ids", e.list_new(int_t(e))),
                    p("open_merge", e.opt_none(int_t(e))),
                    p("open_merge_ids", e.list_new(int_t(e))),
                    p("open_merge_pick", e.int_of(0)),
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
            e.call_m(in_(e, "set"), "cur_gen", tm.scope_body(e)),
            e.call_m(in_(e, "set"), "next_id", e.tup()),
            in_(e, "set"),
            e.call_m(borrows.tr(e), "cur_gen", tm.scope_body(e)),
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

    def tgen():
        return in_(e, "tgen")

    def tid():
        return in_(e, "tid")

    x.append(
        e.impl_interface(
            e.v("lbinding"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    _event(e, set_(), in_(e, "gen")),
                    e.let("__tev", e.call_m(borrows.tr(e), "event", tgen())),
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
                                    p("gen", in_(e, "gen")),
                                    p("id", in_(e, "id")),
                                    p("set", in_(e, "set")),
                                    p("tgen", tgen()),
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
                                p("gen", in_(e, "gen")),
                                p("id", in_(e, "id")),
                                p("set", in_(e, "set")),
                                p("tgen", tgen()),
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
                    e.if_else(
                        e.fld(in_(e, "level"), "is_some"),
                        e.mb.labeled(
                            "__ld_lr",
                            e.seq(
                                e.let(
                                    "__n",
                                    tm.unwrap_or(
                                        e,
                                        _release_er(
                                            e,
                                            set_(),
                                            in_(e, "gen"),
                                            e.fld(in_(e, "level"), "value"),
                                            in_(e, "id"),
                                            e.b(True),
                                        ),
                                        tm.fail_collect(e, "__ldc", e.mb.return_label("__ld_lr")),
                                    ),
                                )
                            ),
                        ),
                        _event(e, set_(), in_(e, "gen")),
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
                                        tgen(),
                                        tid(),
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
                    bim0(e, binding_t(e), "fork", in_(e, "inner")),
                    in_(e, "lown"),
                    in_(e, "level"),
                    e.call_m(
                        set_(),
                        "fork_gen",
                        e.rec(p("src", in_(e, "gen")), p("id", in_(e, "id"))),
                    ),
                    in_(e, "id"),
                    set_(),
                    e.call_m(borrows.tr(e), "fork_gen", e.rec(p("src", tgen()), p("id", tid()))),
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
                    *merge_gen(
                        e,
                        set_(),
                        in_(e, "gen"),
                        in_(e, "id"),
                        a(e, "others"),
                        "lbinding",
                    ),
                    *merge_gen(e, borrows.tr(e), tgen(), tid(), a(e, "others"), "lbinding", "tgen", "mtgen"),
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
                                e.v("mgen"),
                                in_(e, "id"),
                                set_(),
                                e.v("mtgen"),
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
            # the binding as it is now keeps its level (released or acquired since the reference was taken)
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
                        in_(e, "gen"),
                        in_(e, "id"),
                        in_(e, "set"),
                        tgen(),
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
            p("gen", in_(e, "gen")),
            p("id", in_(e, "id")),
            p("set", in_(e, "set")),
            p("tgen", in_(e, "tgen")),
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
                                        in_(e, "gen"),
                                        in_(e, "id"),
                                        in_(e, "set"),
                                        in_(e, "tgen"),
                                        in_(e, "tid"),
                                    ),
                                    e.b(True),
                                ),
                            ),
                            e.let(
                                "__n",
                                _acquire(e, in_(e, "set"), in_(e, "gen"), e.v("lvl")),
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
                                    borrows.level_view(e, under(), e.opt_none(ty(e)), in_(e, "tid"), in_(e, "tgen")),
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
                                        e.call_m(e.v("__cur"), "tgen", e.tup()),
                                        e.call_m(e.v("__cur"), "tid", e.tup()),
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
            ],
            # What the borrow layer asks of a borrow (values.atz's leaves, escape, arg, carry, join and plain) is asked
            # of the level reference when its view answers it (one with provenance; join always). An operator is the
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
                            ("join_id", "join_i"),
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
    # bound or a parameter: the view's binding (a borrow binding: the pointer, registered with the root the view
    # borrows), live at this level until the binding drops
    borrows.bind_wrapping(
        e,
        x,
        "lat",
        "lifetimes",
        view(),
        lambda inner, rt, initial: _latb(
            e,
            inner,
            outer(e),
            e.v("gen"),
            e.call_m(in_(e, "set"), "next_id", e.tup()),
            in_(e, "set"),
            e.b(initial),
        ),
        pre=[
            e.let("gen", e.call_m(in_(e, "set"), "cur_gen", tm.scope_body(e))),
            e.let("__n", _acquire(e, in_(e, "set"), e.v("gen"), in_(e, "level"))),
        ],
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
                            e.rec(p("xx", xx(e)), p("id", a(e, "id"))),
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

    # The type of a block landing fed by level references (values.atz's `join_i`, asked when this type is an
    # arrival's): a list every member of which is a level reference of this set and under is joined as a whole; any
    # other list is declined. A landing's reference lives as long as the lesser of its arrivals: the join's level is
    # the HIGHEST of the arrivals' level numbers (a lower level lives longer: the merged reference promises only what
    # the shortest-lived arrival does, so it is bound, kept and checked at that level), over the join of the views
    # (values.atz's `join` of the arrivals' views: the borrow layer's join, a borrow of every rooted view's roots). The
    # anchor is the views' when that arrival is at the join's level (its type is the join already), else none: every
    # arrival casts to the join, the cast above (to a level at or above its own) casting its view to the joined view.
    x.append(
        e.impl_interface(
            e.v("lat"),
            values_t("join_i"),
            p(
                "join",
                body(
                    e,
                    e.if_only(
                        tm.any_of(e, a(e, "arrivals"), "__ja", e.not_(same_level_type(e.v("__ja"))), "__jal"),
                        ret_m(e, e.eresult_ok(values.opt_join_t(e), e.opt_none(e.mb.types_join_result()))),
                    ),
                    e.let("__jv", e.list_new(ty(e))),
                    e.foreach(a(e, "arrivals"), "__jt", e.push(e.v("__jv"), _at_view(e, e.v("__jt")))),
                    e.let(
                        "__jw",
                        unwrap_m(
                            e,
                            e.call(values_i("join"), rec_xl(e, p("arrivals", e.v("__jv")))),
                            values.opt_join_t(e),
                        ),
                    ),
                    e.let("__jm", e.rec(p("v", in_(e, "level")))),
                    e.foreach(
                        a(e, "arrivals"),
                        "__jl",
                        e.if_only(
                            e.mb.operator_gt(_at_level(e, e.v("__jl")), e.fld(e.v("__jm"), "v")),
                            e.mb.set(e.fld(e.v("__jm"), "v"), _at_level(e, e.v("__jl"))),
                        ),
                    ),
                    # the views' anchor stands when that arrival is at the join's level
                    e.let(
                        "__jn",
                        e.mb.labeled(
                            "__jnl",
                            e.seq(
                                e.if_only(
                                    e.fld(e.fld(e.v("__jw"), "anchor"), "is_some"),
                                    e.seq(
                                        e.let("__ji", e.rec(p("v", e.int_of(0)))),
                                        e.foreach(
                                            a(e, "arrivals"),
                                            "__jx",
                                            e.seq(
                                                e.if_only(
                                                    and_b(
                                                        e,
                                                        e.eq(
                                                            e.mb.as_(e.fld(e.v("__ji"), "v"), e.mb.types_long()),
                                                            e.mb.as_(
                                                                e.fld(e.fld(e.v("__jw"), "anchor"), "value"),
                                                                e.mb.types_long(),
                                                            ),
                                                        ),
                                                        e.eq(_at_level(e, e.v("__jx")), e.fld(e.v("__jm"), "v")),
                                                    ),
                                                    e.mb.return_to("__jnl", e.fld(e.v("__jw"), "anchor")),
                                                ),
                                                e.incr(e.fld(e.v("__ji"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                e.mb.return_to("__jnl", e.opt_none(e.mb.types_long_box())),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            values.opt_join_t(e),
                            e.opt_some(
                                e.mb.types_join_result(),
                                e.call(
                                    e.mb.eval_join_result(),
                                    e.rec(
                                        p(
                                            "join",
                                            _lat_of(
                                                e,
                                                in_(e, "set"),
                                                e.fld(e.v("__jm"), "v"),
                                                under(),
                                                e.fld(e.v("__jw"), "join"),
                                            ),
                                        ),
                                        p("anchor", e.v("__jn")),
                                    ),
                                ),
                            ),
                        )
                    ),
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
                    _event(e, lat_set(), in_(e, "gen")),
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
                                    p("gen", in_(e, "gen")),
                                    p("id", in_(e, "id")),
                                    p("set", in_(e, "set")),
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
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "__n",
                        _release_m(
                            e,
                            lat_set(),
                            in_(e, "gen"),
                            _at_level(e, in_(e, "lat")),
                            in_(e, "id"),
                            e.b(False),
                            code_t(e),
                        ),
                    ),
                    e.ret(bim(e, binding_t(e), "drop", in_(e, "inner"), rec_xl(e))),
                ),
            ),
            p(
                "fork",
                _latb(
                    e,
                    bim0(e, binding_t(e), "fork", in_(e, "inner")),
                    in_(e, "lat"),
                    e.call_m(
                        lat_set(),
                        "fork_gen",
                        e.rec(p("src", in_(e, "gen")), p("id", in_(e, "id"))),
                    ),
                    in_(e, "id"),
                    lat_set(),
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
                    *merge_gen(
                        e,
                        lat_set(),
                        in_(e, "gen"),
                        in_(e, "id"),
                        a(e, "others"),
                        "latb",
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
                            _latb(
                                e,
                                e.v("m"),
                                in_(e, "lat"),
                                e.v("mgen"),
                                in_(e, "id"),
                                lat_set(),
                                in_(e, "declared"),
                            ),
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
                    _latb(
                        e,
                        a(e, "new_binding"),
                        in_(e, "lat"),
                        in_(e, "gen"),
                        in_(e, "id"),
                        in_(e, "set"),
                        in_(e, "declared"),
                    ),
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
    gen_id = [p("gen", int_t(e)), p("id", int_t(e)), p("set", t(e, "lset"))]
    def_iface(e, x, "lown_m", p("set", t(e, "lset")), p("under", ty(e)))
    # an owner binding's root in the tracker: its generation and id there
    tgen_id = [p("tgen", int_t(e)), p("tid", int_t(e))]
    def_iface(
        e,
        x,
        "luref_m",
        p("lown", ty(e)),
        p("inner", binding_t(e)),
        p("setter", setter_t(e)),
        p("level", borrows.opt_int_t(e)),
        *gen_id,
        *tgen_id,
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
            *gen_id,
            *tgen_id,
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
            *gen_id,
            *tgen_id,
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
            *gen_id,
            *tgen_id,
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
        e.rec(p("inner", binding_t(e)), p("lat", ty(e)), *gen_id, p("declared", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "latsetter",
        "lifetime level binding setter",
        e.rec(p("setter", setter_t(e)), p("lat", ty(e)), *gen_id, p("declared", bool_t(e))),
    )
    for f, ft in [
        ("inner", binding_t(e)),
        ("level", borrows.opt_int_t(e)),
        ("gen", int_t(e)),
        ("tgen", int_t(e)),
        ("tid", int_t(e)),
    ]:
        x.append(e.method_impl(e.v("lbinding"), f, e.tup(), e.option_type_some(ft), e.stage(in_(e, f))))
    for f, ft in [("inner", binding_t(e)), ("gen", int_t(e))]:
        x.append(e.method_impl(e.v("latb"), f, e.tup(), e.option_type_some(ft), e.stage(in_(e, f))))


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
            p("live", e.map_type(str_(e), _live_t(e))),
            p("borrows", e.map_type(str_(e), _ints_t(e))),
            p("bkinds", e.map_type(str_(e), borrows.bkind_t(e))),
            p("bpaths", e.map_type(str_(e), path_t(e))),
            p("blocs", e.map_type(str_(e), e.types_loc())),
            p("bhows", e.map_type(str_(e), str_(e))),
            p("bstakes", e.map_type(str_(e), _ints_t(e))),
            p("broots", e.map_type(str_(e), _ints_t(e))),
            p("bgens", e.map_type(str_(e), _ints_t(e))),
            p("dropped", e.map_type(str_(e), e.mb.types_int_box())),
            p("gens", int_t(e)),
            p("curs", e.map_type(unique_t(e), e.mb.types_int_box())),
            p("gen_body", e.map_type(str_(e), unique_t(e))),
            p("ids", int_t(e)),
            p("open_fork_src", e.call(e.mb.types_option(), int_t(e))),
            p("open_fork_gen", int_t(e)),
            p("activations", e.list_type(_act_t(e))),
            p("open_fork_ids", e.list_type(int_t(e))),
            p("open_merge", e.call(e.mb.types_option(), int_t(e))),
            p("open_merge_ids", e.list_type(int_t(e))),
            p("open_merge_pick", int_t(e)),
        ),
    )
    def_iface(e, x, "lat_m", p("set", t(e, "lset")), p("level", int_t(e)), p("under", ty(e)), p("view", ty(e)))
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
                p("lat_m", t(e, "lat_m")),
                p("lat_m_id", e.v("lat_m_id")),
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
    for n in ["set", "lat_m_id", "h_set"]:
        x2.append(e.let(n, e.fld(e.v("k1"), n)))
    # the level interface and the set type, as the sets' module names them (`t(e, name)`)
    for n in ["lat_m", "lset"]:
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
