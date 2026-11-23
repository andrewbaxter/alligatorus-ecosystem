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

Owners have the dynamic representation of `under` (they are retagged values); a level reference `L<i>(under)` is the
target's reference to the owner's place (the compiler's reference aspect), as a borrow is: writes through it reach the
owner, and it reads as the place (its fields, operators and conversions are the place's).

A set is also a borrow tracker, and the module keeps one (`tracker`) for the borrow checking it provides over any
owner type (`owner_m`, a type over an `under` it owns: destructor.atz's owned types; borrows.py builds this part):
`lifetimes.ref(T)` and `lifetimes.mut(T)` are the shared and mutable borrow types over `T` (an owner type's under,
else `T` itself), every binding of an owner or a borrow is a root, and what is reached from a root's reference
(fields, elements, methods, `match`) carries the root and the path down from it; a mutable borrow excludes other
borrows of a related path, a shared one excludes mutable ones, until the borrowing binding drops, and a root cannot
be dropped, moved or reassigned while borrowed. A root binding (`root_m`) owns its tracker state: the list of its live
stakes, each a reservation id with the kind (`ref` or `mut`) and path (the field names from the root down; "*" an
element) it holds; a reservation (one id) stakes exactly one root, and a value that borrows several roots (a block
landing fed by arms rooted differently) names one id in its type and holds the others as loans (`loan_type`, each its
own id on its own root). A reference's provenance (`origin_type`) names its root as a `root_reference_type`: the root's
id and the compiler's handle (`eval.binding_setter`) to the binding, which every tracker method resolves in the context
it runs in (so a check inside a branch sees the branch's fork of the root, and a registration lands in it; forks copy
the state, merges union the branches' stakes by id). A root the handle no longer leads to (out of scope, or being
dropped itself) refuses checks and registrations and makes releases no-ops.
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

from .. import target_mb

from ..core import elem_view, values
from . import borrows
from .borrows import (
    root_reference_type,
    rstate_t,
    same_set,
    stake_type,
    binding_t,
    binding_use,
    dispatch,
    path_type,
    record_xx_loc,
    retag,
    retag_in_method,
    retag_use,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_type,
)
from ..eco_mb import entry
from ..target_mb import (
    bind_value_aspects,
    drop_aspect,
    drop_aspect_id,
    unique_type,
    fresh_unique,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    interface_call,
    body,
    bool_type,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_type,
    count_let,
    count_loop,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    define_interface,
    define_object,
    error_code_value,
    function_definition,
    function_implementation,
    has_aspect,
    host_call,
    host_call_record,
    lowered_interface_call_no_argument,
    inner_field,
    int_type,
    is_equal,
    loc,
    lowered_object_type,
    lower_use,
    method,
    construct,
    ok_code_value,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    string_type,
    object_type,
    to_string,
    eval_type,
    type_description,
    type_aspect,
    type_can_cast_from,
    unwrap_method,
    unwrap_code_value_method,
    use_then,
    as_eresult,
    has_aspect_type,
    aspect_of_type,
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


def _binding_parts_interface(builder):
    """values' `binding_parts` interface (a composite binding's parts), in a method's host code."""
    return builder.lower(builder.field(builder.use("values"), "binding_parts"))


def level_held_type(builder, module=False):
    """One level a binding holds: the set and the level (`holder_m`'s `levels`)."""
    return builder.record(
        entry("set", object_type(builder, "lset") if module else lowered_object_type(builder, "lset")),
        entry("level", int_type(builder)),
    )


def _activation_type(builder):
    """One pending receiver activation (`activate`): the root, the receiver's path of it, its reservation, the call."""
    return builder.record(
        entry("root", int_type(builder)),
        entry("path", path_type(builder)),
        entry("id", int_type(builder)),
        entry("loc", builder.types_loc()),
    )


def _path_description(builder, path):
    """Statements computing the text of a path (the root as `value`, its fields joined by `.`) into `__d.s`."""
    return [
        builder.let("__d", builder.record(entry("s", builder.string_constant("value")))),
        builder.foreach(
            path,
            "__c",
            builder.module_builder.set(
                builder.field(builder.use("__d"), "s"),
                builder.concatenate(
                    builder.field(builder.use("__d"), "s"),
                    builder.string("."),
                    target_mb.key_string(builder, builder.use("__c")),
                ),
            ),
        ),
    ]


def _error_add(builder, errors, location, message):
    """Statement: the compile error `message` at `location` added to the expr_err list named `errors`
    (`target_mb.gather_let`)."""
    return builder.match_eresult(
        builder.eresult_error(builder.module_builder.types_int_box(), location, message),
        "__x",
        builder.module_builder.panic(builder.string("unreachable")),
        builder.foreach(builder.use("__x"), "__ce", builder.push(builder.use(errors), builder.use("__ce"))),
    )


def _errors_leave(builder, errors):
    """Statement: a lifetime set method (label `m`, an eresult of an int) leaves with the errors gathered in `errors`,
    if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(builder.use(errors), "len"), builder.int_of(0))),
        builder.module_builder.return_to(
            "m", builder.eresult_errors(builder.module_builder.types_int_box(), builder.use(errors))
        ),
    )


def _kind_description(builder, kind):
    return builder.if_else(
        borrows.is_mutable(builder, kind), builder.string_constant("mutably"), builder.string_constant("shared")
    )


def _owner_binding(builder, inner, owner_type, level, set_, state, tracker_id):
    """An owner binding: its level in its set (an option) and its root in the tracker (`state` its state,
    `tracker_id` its id)."""
    return construct(
        builder,
        "lbinding",
        entry("inner", inner),
        entry("lown", owner_type),
        entry("level", level),
        entry("set", set_),
        entry("st", state),
        entry("tid", tracker_id),
    )


def _level_binding(builder, inner, level_type, set_, level, declared):
    """A level binding: live at its `level` in its set while it is bound (`holder_m`); `declared` for a parameter's
    (its loads are the declared level type: what it references lives in the caller)."""
    return construct(
        builder,
        "latb",
        entry("inner", inner),
        entry("lat", level_type),
        entry("set", set_),
        entry("level", level),
        entry("declared", declared),
    )


def _own_set(builder, owner_type):
    return aspect_call(builder, xx(builder), owner_type, "lown_m", "set")


def _own_under(builder, owner_type):
    return aspect_call(builder, xx(builder), owner_type, "lown_m", "under")


def _at_set(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "lat_m", "set")


def _at_level(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "lat_m", "level")


def _at_under(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "lat_m", "under")


def _at_view(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "lat_m", "view")


def _level_type_of(builder, set_, level, under, view):
    """The level type `L<level>(under)` of the set `set_` over `view` (a borrow type of the under) as its view."""
    return builder.module_builder.as_(
        construct(
            builder, "lat", entry("set", set_), entry("level", level), entry("under", under), entry("view", view)
        ),
        eval_type(builder),
    )


def _level_type_with_view(builder, level_type, view):
    """The level type of `level_type`'s set, level and under over `view` (a borrow type of the under) as its view."""
    return _level_type_of(
        builder, _at_set(builder, level_type), _at_level(builder, level_type), _at_under(builder, level_type), view
    )


def _release_eresult(builder, set_, level):
    """The set's check that an owner of `level` may be released (dropped, moved, reassigned): nothing live in the
    scope holds a higher level of the set (`release`)."""
    return builder.call_method(
        set_, "release", builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("level", level))
    )


def _borrow_functions(builder, out):
    """`h_related(a, b)`: whether two paths overlap (equal up to the shorter one); `h_common(a, b)`: their common
    prefix; `h_path_desc(path)`: its text."""
    function_definition(
        builder,
        out,
        TARGET,
        "h_related",
        builder.record(entry("a", path_type(builder)), entry("b", path_type(builder))),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_related",
        body(
            builder,
            count_let(builder, "nb"),
            count_loop(builder, "nb", argument(builder, "b")),
            builder.let("i", builder.record(entry("v", builder.int_of(0)))),
            builder.let("ok", builder.record(entry("v", builder.int_of(1)))),
            builder.foreach(
                argument(builder, "a"),
                "ca",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("i"), "v"), builder.field(builder.use("nb"), "v")
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("ca"),
                                    builder.call_method(
                                        argument(builder, "b"), "get", builder.field(builder.use("i"), "v")
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("ok"), "v"), builder.int_of(0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("i"), "v")),
                ),
            ),
            builder.return_(builder.equal(builder.field(builder.use("ok"), "v"), builder.int_of(1))),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "h_common",
        builder.record(entry("a", path_type(builder)), entry("b", path_type(builder))),
        path_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_common",
        body(
            builder,
            count_let(builder, "nb"),
            count_loop(builder, "nb", argument(builder, "b")),
            builder.let("i", builder.record(entry("v", builder.int_of(0)))),
            builder.let("same", builder.record(entry("v", builder.int_of(1)))),
            builder.let("c", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                argument(builder, "a"),
                "ca",
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("same"), "v"), builder.int_of(1)),
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("i"), "v"), builder.field(builder.use("nb"), "v")
                            ),
                        ),
                        builder.if_else(
                            builder.equal(
                                builder.use("ca"),
                                builder.call_method(
                                    argument(builder, "b"), "get", builder.field(builder.use("i"), "v")
                                ),
                            ),
                            builder.push(builder.use("c"), builder.use("ca")),
                            builder.module_builder.set(builder.field(builder.use("same"), "v"), builder.int_of(0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("i"), "v")),
                ),
            ),
            builder.return_(builder.use("c")),
        ),
    )
    function_definition(builder, out, TARGET, "h_path_desc", path_type(builder), string_type(builder))
    function_implementation(
        builder,
        out,
        "h_path_desc",
        body(
            builder,
            *_path_description(builder, builder.use("arg")),
            builder.return_(builder.field(builder.use("__d"), "s")),
        ),
    )


def _set_borrow_methods(builder, out):
    """The borrow tracker methods of the set (see the module doc). A root binding (`root_m`) owns its state: the
    list of live stakes on it (`rstate_t`), each a reservation id with the kind and path it holds. A method is given
    the root as a `root_reference_type` (its id and the handle leading to the binding) and resolves the state in the
    context it runs in (the current fork's), so a check sees the branch's state and a registration lands in it. A root
    the handle no longer leads to (the binding left its scope, or is being dropped itself) refuses every check and
    registration and makes every release a no-op (the stakes left with the root). `activations` are the receivers
    of calls mutating them that await their mutable borrow at the call (`activate`)."""
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())
    counter = [0]

    def fresh(prefix):
        counter[0] += 1
        return prefix + str(counter[0])

    def ok_zero():
        return builder.module_builder.return_to(
            "m", builder.eresult_ok(builder.module_builder.types_int_box(), builder.int_of(0))
        )

    def ok(value):
        return builder.module_builder.return_to("m", builder.eresult_ok(builder.module_builder.types_int_box(), value))

    def resolve(bind):
        """Statements binding `bind` to the state (an option) of the root `arg.root` in the method's context."""
        return [
            builder.let(
                bind,
                builder.match_of(
                    target_mb.setter_get(builder, argument(builder, "root", "setter")),
                    "__g",
                    None,
                    entry("none", builder.option_none(rstate_t(builder))),
                    entry(
                        "some",
                        builder.option_some(
                            rstate_t(builder),
                            lowered_interface_call_no_argument(
                                builder, "root_m", "tracked", reinterpret(builder, builder.use("__g"), "root_m")
                            ),
                        ),
                    ),
                ),
            )
        ]

    def resolved(bind):
        """Statements binding `bind` to the state of `arg.root`, leaving (label `m`) with the error when the root is
        out of scope."""
        return [
            *resolve(bind + "_o"),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_o"), "is_some")),
                builder.module_builder.return_to(
                    "m",
                    builder.eresult_error(
                        builder.module_builder.types_int_box(),
                        argument(builder, "loc"),
                        builder.string("borrow: the root of this reference is no longer in scope"),
                    ),
                ),
            ),
            builder.let(bind, builder.field(builder.use(bind + "_o"), "value")),
        ]

    def stakes(state):
        return builder.field(builder.use(state), "stakes")

    def stake_of(stake_list, id_, bind):
        """Statements binding `bind.r` to the stake of reservation `id_` in `stake_list`, an option."""
        return target_mb.find_in(
            builder,
            stake_list,
            lambda: stake_type(builder),
            bind,
            fresh("__so"),
            lambda stake: builder.equal(builder.field(stake, "id"), id_),
        )

    def conflict_check(state, root, path, kind, location, excepts, what, via):
        """Statements leaving the method (label `m`) with an error for every live stake of the state `state` (of the
        root with id `root`) other than those in `excepts` (the user's own reservations) and those in `via` (the
        payload bindings the user reaches the root through: it derives from their borrows) that conflicts with a
        `kind` use of `path`."""
        stake_variable = fresh("__sk")
        errors_variable = fresh("__cc")
        excepted_variable = fresh("__ex")
        via_variable = fresh("__cv")
        loop = builder.foreach(
            stakes(state),
            stake_variable,
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(
                        or_bool(
                            builder,
                            target_mb.any_of(
                                builder,
                                excepts,
                                excepted_variable,
                                builder.equal(
                                    builder.use(excepted_variable), builder.field(builder.use(stake_variable), "id")
                                ),
                                excepted_variable + "l",
                            ),
                            target_mb.any_of(
                                builder,
                                via,
                                via_variable,
                                builder.equal(
                                    builder.use(via_variable), builder.field(builder.use(stake_variable), "id")
                                ),
                                via_variable + "l",
                            ),
                        )
                    ),
                    and_bool(
                        builder,
                        host_call_record(
                            builder,
                            "h_related",
                            entry("a", builder.field(builder.use(stake_variable), "path")),
                            entry("b", path),
                        ),
                        or_bool(
                            builder,
                            borrows.is_mutable(builder, kind),
                            borrows.is_mutable(builder, builder.field(builder.use(stake_variable), "kind")),
                        ),
                    ),
                ),
                builder.sequence(
                    _error_add(
                        builder,
                        errors_variable,
                        location,
                        builder.concatenate(
                            builder.string("borrow: "),
                            host_call(builder, "h_path_desc", path),
                            builder.string(" used "),
                            _kind_description(builder, kind),
                            builder.string(" while "),
                            host_call(builder, "h_path_desc", builder.field(builder.use(stake_variable), "path")),
                            builder.string(" is borrowed "),
                            _kind_description(builder, builder.field(builder.use(stake_variable), "kind")),
                            builder.string(" (by "),
                            what,
                            builder.string(", root "),
                            to_string(builder, root),
                            builder.string(")"),
                        ),
                    ),
                    _error_add(
                        builder,
                        errors_variable,
                        builder.field(builder.use(stake_variable), "loc"),
                        builder.concatenate(
                            builder.string("borrow: "),
                            host_call(builder, "h_path_desc", builder.field(builder.use(stake_variable), "path")),
                            builder.string(" is borrowed here ("),
                            builder.field(builder.use(stake_variable), "how"),
                            builder.string(" id "),
                            to_string(builder, builder.field(builder.use(stake_variable), "id")),
                            builder.string("), still live at the conflicting use"),
                        ),
                    ),
                ),
            ),
        )
        return [target_mb.gather_let(builder, errors_variable), loop, _errors_leave(builder, errors_variable)]

    def stake_put(state, path, kind, id_, location, how):
        """Statements: reservation `id_` has a stake of `kind` on `path` of the root whose state is `state` (no conflict
        check; a stake it already has there is replaced), registered at `location` as `how` (a Python string or a string
        expression)."""
        new_stakes_variable = fresh("__ns")
        stake_variable = fresh("__s")
        return [
            builder.let(new_stakes_variable, builder.list_new(stake_type(builder))),
            builder.foreach(
                stakes(state),
                stake_variable,
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use(stake_variable), "id"), id_)),
                    builder.push(builder.use(new_stakes_variable), builder.use(stake_variable)),
                ),
            ),
            builder.push(
                builder.use(new_stakes_variable),
                builder.record(
                    entry("id", id_),
                    entry("kind", kind),
                    entry("path", path),
                    entry("loc", location),
                    entry("how", builder.string(how) if isinstance(how, str) else how),
                ),
            ),
            builder.module_builder.set(stakes(state), builder.use(new_stakes_variable)),
        ]

    def stake_remove(state, id_):
        """Statements: the stake of reservation `id_` on the root whose state is `state` ends (nothing when it has
        none)."""
        remaining_variable = fresh("__nr")
        stake_variable = fresh("__r")
        return [
            builder.let(remaining_variable, builder.list_new(stake_type(builder))),
            builder.foreach(
                stakes(state),
                stake_variable,
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use(stake_variable), "id"), id_)),
                    builder.push(builder.use(remaining_variable), builder.use(stake_variable)),
                ),
            ),
            builder.module_builder.set(stakes(state), builder.use(remaining_variable)),
        ]

    def path_concatenate(path, extension, bind):
        """Statements binding `bind` to the path `path` extended by the keys `extension`."""
        key_variable = fresh("__pc")
        return [
            builder.let(bind, builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(path, key_variable, builder.push(builder.use(bind), builder.use(key_variable))),
            builder.foreach(
                extension, key_variable + "x", builder.push(builder.use(bind), builder.use(key_variable + "x"))
            ),
        ]

    def xx_loc_fields():
        return [entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())]

    # state_new(()): a fresh root's state, nothing staked.
    method(
        builder,
        out,
        "lset",
        "state_new",
        builder.tuple(),
        rstate_t(builder, module=True),
        builder.record(entry("stakes", builder.list_new(stake_type(builder)))),
    )
    # state_copy(state): a fork's state: the same stakes in a list of its own (the records are immutable).
    method(
        builder,
        out,
        "lset",
        "state_copy",
        rstate_t(builder, module=True),
        rstate_t(builder, module=True),
        builder.sequence(
            builder.let("__cs", builder.list_new(stake_type(builder))),
            builder.foreach(
                builder.field(builder.use("arg"), "stakes"),
                "__c",
                builder.push(builder.use("__cs"), builder.use("__c")),
            ),
            builder.return_(builder.record(entry("stakes", builder.use("__cs")))),
        ),
    )
    # state_merge({self, others}): the state of a merged root binding: the union of the branches' stakes by id; an id
    # staked in several branches with different paths or kinds (a landing's arrivals narrow their stakes differently)
    # holds the common path prefix, mutably if any branch does. A stake live in one branch and ended in another stays
    # live (the value may still be held on the continuing path: it ends when its holder ends).
    method(
        builder,
        out,
        "lset",
        "state_merge",
        builder.record(
            entry("self", rstate_t(builder, module=True)),
            entry("others", builder.list_type(rstate_t(builder, module=True))),
        ),
        rstate_t(builder, module=True),
        builder.sequence(
            builder.let("__all", builder.list_new(rstate_t(builder), argument(builder, "self"))),
            builder.foreach(
                argument(builder, "others"), "__mo", builder.push(builder.use("__all"), builder.use("__mo"))
            ),
            builder.let("__out", builder.record(entry("l", builder.list_new(stake_type(builder))))),
            builder.foreach(
                builder.use("__all"),
                "__ms",
                builder.foreach(
                    builder.field(builder.use("__ms"), "stakes"),
                    "__s",
                    builder.sequence(
                        *stake_of(
                            builder.field(builder.use("__out"), "l"), builder.field(builder.use("__s"), "id"), "__f"
                        ),
                        builder.if_else(
                            builder.field(builder.use("__f"), "r", "is_some"),
                            builder.sequence(
                                builder.let("__n", builder.list_new(stake_type(builder))),
                                builder.foreach(
                                    builder.field(builder.use("__out"), "l"),
                                    "__o",
                                    builder.if_else(
                                        builder.equal(
                                            builder.field(builder.use("__o"), "id"),
                                            builder.field(builder.use("__s"), "id"),
                                        ),
                                        builder.push(
                                            builder.use("__n"),
                                            builder.record(
                                                entry("id", builder.field(builder.use("__o"), "id")),
                                                entry(
                                                    "kind",
                                                    builder.if_else(
                                                        borrows.is_mutable(
                                                            builder, builder.field(builder.use("__o"), "kind")
                                                        ),
                                                        builder.field(builder.use("__o"), "kind"),
                                                        builder.field(builder.use("__s"), "kind"),
                                                    ),
                                                ),
                                                entry(
                                                    "path",
                                                    host_call_record(
                                                        builder,
                                                        "h_common",
                                                        entry("a", builder.field(builder.use("__o"), "path")),
                                                        entry("b", builder.field(builder.use("__s"), "path")),
                                                    ),
                                                ),
                                                entry("loc", builder.field(builder.use("__o"), "loc")),
                                                entry("how", builder.field(builder.use("__o"), "how")),
                                            ),
                                        ),
                                        builder.push(builder.use("__n"), builder.use("__o")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__out"), "l"), builder.use("__n")
                                ),
                            ),
                            builder.push(builder.field(builder.use("__out"), "l"), builder.use("__s")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.record(entry("stakes", builder.field(builder.use("__out"), "l")))),
        ),
    )
    # borrow({xx, loc, root, path, kind, id, via}): binding `id` borrows `path` of `root` with `kind`, through the
    # payload bindings `via` (their borrows do not conflict with it).
    method(
        builder,
        out,
        "lset",
        "borrow",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("id", int_type(builder)),
            entry("via", builder.list_type(int_type(builder))),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                *resolved("st"),
                *conflict_check(
                    "st",
                    argument(builder, "root", "id"),
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.list_new(int_type(builder)),
                    builder.string_constant("borrow"),
                    argument(builder, "via"),
                ),
                *stake_put(
                    "st",
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    "bound",
                ),
                ok_zero(),
            ),
        ),
    )
    # use_check({xx, loc, root, path, kind, except, via, what}): a temporary `kind` use of `path` of `root` (a call's
    # receiver, a read, an assignment) by the holder of reservation `except` (an option) reaching the root through the
    # payload bindings `via`: refused while a conflicting borrow is live.
    method(
        builder,
        out,
        "lset",
        "use_check",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("except", borrows.optional_int_type(builder)),
            entry("via", builder.list_type(int_type(builder))),
            entry("what", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                *resolved("st"),
                builder.let("exs", builder.list_new(int_type(builder))),
                builder.if_only(
                    builder.field(argument(builder, "except"), "is_some"),
                    builder.push(builder.use("exs"), builder.field(argument(builder, "except"), "value")),
                ),
                *conflict_check(
                    "st",
                    argument(builder, "root", "id"),
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.use("exs"),
                    argument(builder, "what"),
                    argument(builder, "via"),
                ),
                ok_zero(),
            ),
        ),
    )
    # reserve({xx, loc, root, path, kind, id}): a reference to `path` of `root` exists as a value (not yet bound): a
    # borrow of `kind` registered without a check (its uses are checked), which refuses conflicting uses and borrows
    # by others (any, for a mutable one; mutable ones, for a shared one) until it is consumed, bound (then it borrows
    # at its kind) or dropped. Yields `id`; a reservation needs a live root.
    method(
        builder,
        out,
        "lset",
        "reserve",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("id", int_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                *resolved("st"),
                *stake_put(
                    "st",
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    "reserved",
                ),
                ok(argument(builder, "id")),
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
        builder,
        out,
        "lset",
        "derive",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("from", borrows.optional_int_type(builder)),
            entry("id", int_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("ext", path_type(builder)),
            entry("how", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                *resolved("st"),
                builder.let("pp", builder.record(entry("v", argument(builder, "path")))),
                builder.if_only(
                    builder.field(argument(builder, "from"), "is_some"),
                    builder.sequence(
                        *stake_of(stakes("st"), builder.field(argument(builder, "from"), "value"), "__fs"),
                        builder.if_only(
                            builder.field(builder.use("__fs"), "r", "is_some"),
                            builder.sequence(
                                *path_concatenate(
                                    builder.field(builder.use("__fs"), "r", "value", "path"),
                                    argument(builder, "ext"),
                                    "dpp",
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("pp"), "v"),
                                    host_call_record(
                                        builder,
                                        "h_common",
                                        entry("a", builder.use("dpp")),
                                        entry("b", argument(builder, "path")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                *stake_put(
                    "st",
                    builder.field(builder.use("pp"), "v"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    argument(builder, "how"),
                ),
                ok(argument(builder, "id")),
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
        builder,
        out,
        "lset",
        "borrow_as",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("from", borrows.optional_int_type(builder)),
            entry("to", int_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("via", builder.list_type(int_type(builder))),
            entry("how", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                *resolved("st"),
                builder.let("exs", builder.list_new(int_type(builder), argument(builder, "to"))),
                builder.let("bp", builder.record(entry("v", argument(builder, "path")))),
                builder.if_only(
                    builder.field(argument(builder, "from"), "is_some"),
                    builder.sequence(
                        builder.push(builder.use("exs"), builder.field(argument(builder, "from"), "value")),
                        *stake_of(stakes("st"), builder.field(argument(builder, "from"), "value"), "__bs"),
                        builder.if_only(
                            builder.field(builder.use("__bs"), "r", "is_some"),
                            builder.module_builder.set(
                                builder.field(builder.use("bp"), "v"),
                                builder.field(builder.use("__bs"), "r", "value", "path"),
                            ),
                        ),
                    ),
                ),
                *conflict_check(
                    "st",
                    argument(builder, "root", "id"),
                    builder.field(builder.use("bp"), "v"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.use("exs"),
                    argument(builder, "how"),
                    argument(builder, "via"),
                ),
                *stake_put(
                    "st",
                    builder.field(builder.use("bp"), "v"),
                    argument(builder, "kind"),
                    argument(builder, "to"),
                    argument(builder, "loc"),
                    argument(builder, "how"),
                ),
                ok_zero(),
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
        builder,
        out,
        "lset",
        "activate",
        builder.record(
            entry("loc", builder.types_loc()),
            entry("root", int_type(builder)),
            entry("path", path_type(builder)),
            entry("id", int_type(builder)),
        ),
        int_type(builder),
        builder.sequence(
            builder.push(
                inner_field(builder, "activations"),
                builder.record(
                    entry("root", argument(builder, "root")),
                    entry("path", argument(builder, "path")),
                    entry("id", argument(builder, "id")),
                    entry("loc", argument(builder, "loc")),
                ),
            ),
            builder.return_(builder.int_of(0)),
        ),
    )
    method(
        builder,
        out,
        "lset",
        "deactivate",
        builder.record(entry("id", int_type(builder))),
        int_type(builder),
        builder.sequence(
            builder.let("nacts", builder.list_new(_activation_type(builder))),
            builder.foreach(
                inner_field(builder, "activations"),
                "ac",
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use("ac"), "id"), argument(builder, "id"))),
                    builder.push(builder.use("nacts"), builder.use("ac")),
                ),
            ),
            builder.module_builder.set(inner_field(builder, "activations"), builder.use("nacts")),
            builder.return_(builder.int_of(0)),
        ),
    )
    # activation_check({loc, root, path, id}): a call's argument holding a borrow (reservation `id`) of `path` of
    # `root` for the call is refused while a receiver at a related path of the root awaits a mutable activation
    # (other than under `id` itself).
    method(
        builder,
        out,
        "lset",
        "activation_check",
        builder.record(
            entry("loc", builder.types_loc()),
            entry("root", int_type(builder)),
            entry("path", path_type(builder)),
            entry("id", int_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                target_mb.gather_let(builder, "__ac"),
                builder.foreach(
                    inner_field(builder, "activations"),
                    "ac",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("ac"), "root"), argument(builder, "root")),
                            and_bool(
                                builder,
                                builder.not_(
                                    builder.equal(builder.field(builder.use("ac"), "id"), argument(builder, "id"))
                                ),
                                host_call_record(
                                    builder,
                                    "h_related",
                                    entry("a", builder.field(builder.use("ac"), "path")),
                                    entry("b", argument(builder, "path")),
                                ),
                            ),
                        ),
                        builder.sequence(
                            _error_add(
                                builder,
                                "__ac",
                                argument(builder, "loc"),
                                builder.concatenate(
                                    builder.string("borrow: "),
                                    host_call(builder, "h_path_desc", argument(builder, "path")),
                                    builder.string(" held by an argument while "),
                                    host_call(builder, "h_path_desc", builder.field(builder.use("ac"), "path")),
                                    builder.string(" is the receiver of a call mutating it (root "),
                                    to_string(builder, argument(builder, "root")),
                                    builder.string(")"),
                                ),
                            ),
                            _error_add(
                                builder,
                                "__ac",
                                builder.field(builder.use("ac"), "loc"),
                                builder.concatenate(
                                    builder.string("borrow: the receiver is borrowed mutably here, at the call (id "),
                                    to_string(builder, builder.field(builder.use("ac"), "id")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__ac"),
                ok_zero(),
            ),
        ),
    )
    # unborrow({xx, loc, root, id}): the stake of reservation `id` on `root` ends (a borrow binding drops, a loan
    # ends, a reservation is consumed); nothing when the root is out of scope (its death ended everything it held).
    method(
        builder,
        out,
        "lset",
        "unborrow",
        builder.record(*xx_loc_fields(), entry("root", root_reference_type(builder)), entry("id", int_type(builder))),
        int_type(builder),
        builder.sequence(
            *resolve("__uo"),
            builder.if_only(
                builder.field(builder.use("__uo"), "is_some"),
                builder.sequence(
                    builder.let("st", builder.field(builder.use("__uo"), "value")),
                    *stake_remove("st", argument(builder, "id")),
                ),
            ),
            builder.return_(builder.int_of(0)),
        ),
    )
    # unstake({state, id}): the stake of reservation `id` on the root whose state is `state` ends: a binding ending a
    # stake on itself during its own drop or move (the borrow of itself a level holds), when its handle no longer
    # leads to it.
    method(
        builder,
        out,
        "lset",
        "unstake",
        builder.record(entry("state", rstate_t(builder, module=True)), entry("id", int_type(builder))),
        int_type(builder),
        builder.sequence(
            builder.let("st", argument(builder, "state")),
            *stake_remove("st", argument(builder, "id")),
            builder.return_(builder.int_of(0)),
        ),
    )
    # root_drop({loc, state, what}): a root binding whose state is `state` is dropped, moved or reassigned (`what`):
    # refused while any borrow of it is live (the dropping binding passes its own state: its handle no longer leads
    # to it).
    method(
        builder,
        out,
        "lset",
        "root_drop",
        builder.record(
            entry("loc", builder.types_loc()),
            entry("state", rstate_t(builder, module=True)),
            entry("what", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                target_mb.gather_let(builder, "__rdc"),
                builder.foreach(
                    builder.field(argument(builder, "state"), "stakes"),
                    "sk",
                    builder.sequence(
                        _error_add(
                            builder,
                            "__rdc",
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("borrow: the value is "),
                                argument(builder, "what"),
                                builder.string(" while "),
                                host_call(builder, "h_path_desc", builder.field(builder.use("sk"), "path")),
                                builder.string(" is borrowed "),
                                _kind_description(builder, builder.field(builder.use("sk"), "kind")),
                            ),
                        ),
                        _error_add(
                            builder,
                            "__rdc",
                            builder.field(builder.use("sk"), "loc"),
                            builder.concatenate(
                                builder.string("borrow: "),
                                host_call(builder, "h_path_desc", builder.field(builder.use("sk"), "path")),
                                builder.string(" is borrowed here ("),
                                builder.field(builder.use("sk"), "how"),
                                builder.string("), outliving the value"),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__rdc"),
                ok_zero(),
            ),
        ),
    )


def _set_object(builder, out):
    """The set object: its identity (`id`: a binding's level is in exactly one set; the set's types compare by
    it), a name, the level count, the id counter and the pending activations. A set keeps no table of its bindings:
    a root binding holds its own tracker state (`root_m`), a level-holding binding its own levels (`holder_m`), and a
    release scans the live scope."""
    for field_name, field_type in [
        ("id", unique_type(builder)),
        ("name", string_type(builder)),
        ("count", int_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("lset"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    method(
        builder,
        out,
        "lset",
        "next_id",
        builder.tuple(),
        int_type(builder),
        builder.sequence(
            builder.module_builder.set(
                inner_field(builder, "ids"),
                builder.module_builder.operator_add(inner_field(builder, "ids"), builder.int_of(1)),
            ),
            builder.return_(inner_field(builder, "ids")),
        ),
    )
    # release({xx, loc, level}): an owner of `level` is dropped, moved or reassigned: anything live in the scope
    # (`eval.scope_bindings`: the live binding entries of the current scope chain; a composite binding's parts,
    # values' `binding_parts`, are bindings of that scope too) holding a higher level of this set (`holder_m`) is a
    # lifetime violation (a shorter-lived reference could still point at the owner).
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())
    method(
        builder,
        out,
        "lset",
        "release",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("level", int_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                target_mb.gather_let(builder, "__rlc"),
                # the scope's bindings, each composite's parts appended as it is reached (a worklist: parts nest)
                builder.let("__wl", builder.list_new(builder.module_builder.eval_binding())),
                builder.foreach(
                    builder.call(builder.eval_builtin("scope_bindings"), argument(builder, "xx")),
                    "__sb",
                    builder.push(builder.use("__wl"), builder.use("__sb")),
                ),
                builder.let("__wi", builder.record(entry("v", builder.int_of(0)))),
                builder.module_builder.labeled(
                    "__wk",
                    builder.module_builder.loop(
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("__wi"), "v"),
                                        builder.field(builder.use("__wl"), "len"),
                                    )
                                ),
                                builder.module_builder.return_label("__wk"),
                            ),
                            builder.let(
                                "__sb",
                                builder.call_method(
                                    builder.use("__wl"), "get", builder.field(builder.use("__wi"), "v")
                                ),
                            ),
                            builder.increment(builder.field(builder.use("__wi"), "v")),
                            builder.let(
                                "__pp",
                                target_mb.reinterpret_option(
                                    builder, builder.use("__sb"), _binding_parts_interface(builder), "__ppv"
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("__pp"), "is_some"),
                                builder.foreach(
                                    interface_call(
                                        builder,
                                        _binding_parts_interface(builder),
                                        "binding_parts",
                                        builder.field(builder.use("__pp"), "value"),
                                        builder.tuple(),
                                    ),
                                    "__pb",
                                    builder.push(builder.use("__wl"), builder.use("__pb")),
                                ),
                            ),
                            builder.let(
                                "__h",
                                target_mb.reinterpret_option(
                                    builder, builder.use("__sb"), lowered_object_type(builder, "holder_m"), "__hv"
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("__h"), "is_some"),
                                builder.foreach(
                                    lowered_interface_call_no_argument(
                                        builder, "holder_m", "levels", builder.field(builder.use("__h"), "value")
                                    ),
                                    "__hl",
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            same_set(
                                                builder, builder.field(builder.use("__hl"), "set"), outer(builder)
                                            ),
                                            builder.module_builder.operator_gt(
                                                builder.field(builder.use("__hl"), "level"), argument(builder, "level")
                                            ),
                                        ),
                                        _error_add(
                                            builder,
                                            "__rlc",
                                            argument(builder, "loc"),
                                            builder.concatenate(
                                                builder.string("lifetime "),
                                                inner_field(builder, "name"),
                                                builder.string(": an owner of level "),
                                                to_string(builder, argument(builder, "level")),
                                                builder.string(" is dropped while a value of level "),
                                                to_string(builder, builder.field(builder.use("__hl"), "level")),
                                                builder.string(" is still alive"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__rlc"),
                builder.module_builder.return_to(
                    "m", builder.eresult_ok(builder.module_builder.types_int_box(), builder.int_of(0))
                ),
            ),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "c_set",
        builder.record(entry("name", string_type(builder)), entry("count", int_type(builder))),
        object_type(builder, "lset"),
    )
    function_implementation(
        builder,
        out,
        "c_set",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(argument(builder, "count"), builder.int_of(1)),
                builder.module_builder.panic(builder.string("lifetimes.set: count must be at least 1")),
            ),
            builder.return_(
                construct(
                    builder,
                    "lset",
                    entry("id", fresh_unique(builder)),
                    entry("name", argument(builder, "name")),
                    entry("count", argument(builder, "count")),
                    entry("ids", builder.int_of(0)),
                    entry("activations", builder.list_new(_activation_type(builder))),
                )
            ),
        ),
    )


def _owner_object(builder, out):
    """The owner type: binds to a level-tracking binding; its reference is `luref`."""
    out.append(
        builder.implement_interface(
            builder.use("lown"),
            object_type(builder, "lown_m"),
            entry("set", inner_field(builder, "set")),
            entry("under", inner_field(builder, "under")),
        )
    )
    self_type(
        builder,
        out,
        "lown",
        builder.concatenate(
            builder.string("lifetime owner "), type_description(builder, inner_field(builder, "under"))
        ),
        dispatch(
            builder,
            [
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                drop_aspect_id(builder),
                lower_use(builder, "lown_m_id"),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "under"), argument(builder, "key")),
        ),
        # An `under` value casts to the owner type (taking ownership); an owner value is its own type.
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    type_can_cast_from(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "under"),
                        argument(builder, "source_type"),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(
                    builder, error_code_value(builder, loc(builder), "lifetime owner: cast source has no value")
                ),
            ),
            builder.let(
                "v",
                unwrap_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "under"), argument(builder, "cv")
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder, retag_in_method(builder, builder.use("v"), outer(builder), code_value_type(builder))
                )
            ),
        ),
        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("lifetime owner used as "),
                        type_description(builder, argument(builder, "dest_type")),
                        builder.string(": bind it, then borrow it through the binding"),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lown_m"),
                    and_bool(
                        builder,
                        same_set(builder, inner_field(builder, "set"), _own_set(builder, argument(builder, "other"))),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "under"),
                            _own_under(builder, argument(builder, "other")),
                        ),
                    ),
                )
            ),
        ),
    )
    borrows.bind_wrapping(
        builder,
        out,
        "lown",
        "lifetimes",
        inner_field(builder, "under"),
        lambda inner, result_type, initial: _owner_binding(
            builder,
            inner,
            outer(builder),
            builder.option_none(int_type(builder)),
            inner_field(builder, "set"),
            builder.call_method(borrows.tr(builder), "state_new", builder.tuple()),
            builder.call_method(borrows.tr(builder), "next_id", builder.tuple()),
        ),
    )
    # An owner value outside a binding carries no level: dropping it drops the `under` value.
    out.append(
        builder.implement_interface(
            builder.use("lown"),
            builder.use("drop_i"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "v",
                        retag_in_method(
                            builder, argument(builder, "cv"), inner_field(builder, "under"), code_type(builder)
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            record_xx_loc(builder, entry("cv", builder.use("v"))),
                        )
                    ),
                ),
            ),
        )
    )


def _level_equal(builder, first, second):
    """Whether two optional levels are the same (both none, or both the same level)."""
    return builder.if_else(
        builder.field(first, "is_some"),
        and_bool(
            builder,
            builder.field(second, "is_some"),
            builder.equal(builder.field(first, "value"), builder.field(second, "value")),
        ),
        builder.not_(builder.field(second, "is_some")),
    )


def _owner_binding_implementation(builder, out):
    def set_():
        return inner_field(builder, "set")

    def tracker_id():
        return inner_field(builder, "tid")

    def state():
        return inner_field(builder, "st")

    def levels(level):
        """The levels (`holder_m`) of an owner binding whose level is `level` (an option): one in its set, or none."""
        return builder.if_else(
            builder.field(level, "is_some"),
            builder.list_new(
                level_held_type(builder),
                builder.record(entry("set", set_()), entry("level", builder.field(level, "value"))),
            ),
            builder.list_new(level_held_type(builder)),
        )

    out.append(
        builder.implement_interface(builder.use("lbinding"), object_type(builder, "root_m"), entry("tracked", state()))
    )
    out.append(
        builder.implement_interface(
            builder.use("lbinding"),
            object_type(builder, "holder_m"),
            entry("levels", levels(inner_field(builder, "level"))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lbinding"),
            binding_t(builder),
            entry(
                "use",
                builder.sequence(
                    builder.return_(
                        retag_use(
                            builder,
                            binding_use(
                                builder,
                                inner_field(builder, "inner"),
                                construct(
                                    builder,
                                    "lsetter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("lown", inner_field(builder, "lown")),
                                    entry("level", inner_field(builder, "level")),
                                    entry("set", inner_field(builder, "set")),
                                    entry("st", state()),
                                    entry("tid", tracker_id()),
                                ),
                                argument(builder, "code"),
                            ),
                            construct(
                                builder,
                                "luref",
                                entry("lown", inner_field(builder, "lown")),
                                entry("inner", inner_field(builder, "inner")),
                                entry("setter", argument(builder, "setter")),
                                entry("level", inner_field(builder, "level")),
                                entry("set", inner_field(builder, "set")),
                                entry("st", state()),
                                entry("tid", tracker_id()),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "drop",
                body(
                    builder,
                    # the level's release, the tracker's drop check and the inner drop are independent: the errors
                    # of all of them are the drop's
                    target_mb.gather_let(builder, "__ldc"),
                    builder.if_only(
                        builder.field(inner_field(builder, "level"), "is_some"),
                        builder.module_builder.labeled(
                            "__ld_lr",
                            builder.sequence(
                                builder.let(
                                    "__n",
                                    target_mb.unwrap_or(
                                        builder,
                                        _release_eresult(
                                            builder, set_(), builder.field(inner_field(builder, "level"), "value")
                                        ),
                                        target_mb.fail_collect(
                                            builder, "__ldc", builder.module_builder.return_label("__ld_lr")
                                        ),
                                    ),
                                )
                            ),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__ld_rd",
                        builder.sequence(
                            builder.let(
                                "__rd",
                                target_mb.unwrap_or(
                                    builder,
                                    borrows.root_drop_eresult(
                                        builder,
                                        state(),
                                        builder.concatenate(
                                            builder.string("dropped ("),
                                            type_description(builder, inner_field(builder, "lown")),
                                            builder.string(")"),
                                        ),
                                    ),
                                    target_mb.fail_collect(
                                        builder, "__ldc", builder.module_builder.return_label("__ld_rd")
                                    ),
                                ),
                            )
                        ),
                    ),
                    target_mb.part_option(
                        builder,
                        "__ldc",
                        "c",
                        code_type(builder),
                        lambda fail: [
                            builder.let(
                                "c",
                                target_mb.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        binding_t(builder),
                                        "drop",
                                        inner_field(builder, "inner"),
                                        record_xx_loc(builder),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    target_mb.fail_gathered(builder, "__ldc", borrows.fail_result(builder, code_type(builder))),
                    target_mb.part_value(builder, "c"),
                    builder.return_(builder.eresult_ok(code_type(builder), builder.use("c"))),
                ),
            ),
            entry(
                "fork",
                _owner_binding(
                    builder,
                    target_mb.fork_inner(builder, binding_t(builder), inner_field(builder, "inner")),
                    inner_field(builder, "lown"),
                    inner_field(builder, "level"),
                    set_(),
                    borrows.state_copy(builder, state()),
                    tracker_id(),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    # the branches' levels and the inner merge are independent: the errors of both (the first
                    # disagreement of the levels) are the merge's
                    target_mb.gather_let(builder, "__lmc"),
                    borrows.branch_check(
                        builder,
                        "__lmc",
                        argument(builder, "others"),
                        "lbinding",
                        lambda other: builder.not_(
                            _level_equal(
                                builder,
                                builder.call_method(other, "level", builder.tuple()),
                                inner_field(builder, "level"),
                            )
                        ),
                        "lifetime level assigned differently across branches",
                    ),
                    *borrows.inners_let(builder, argument(builder, "others"), "lbinding"),
                    *borrows.states_merge(builder, state(), argument(builder, "others"), "lbinding", "mst"),
                    borrows.inner_merge(builder, "__lmc"),
                    target_mb.fail_gathered(builder, "__lmc", borrows.fail_result(builder, binding_t(builder))),
                    target_mb.part_value(builder, "m"),
                    builder.return_(
                        builder.eresult_ok(
                            binding_t(builder),
                            _owner_binding(
                                builder,
                                builder.use("m"),
                                inner_field(builder, "lown"),
                                inner_field(builder, "level"),
                                set_(),
                                builder.use("mst"),
                                tracker_id(),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lsetter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "lbinding")),
            # the binding as it is now keeps its level (assigned since the reference was taken) and its tracker state
            # (the current fork's)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "lbinding",
                    lambda current: _owner_binding(
                        builder,
                        argument(builder, "new_binding"),
                        inner_field(builder, "lown"),
                        builder.call_method(current, "level", builder.tuple()),
                        inner_field(builder, "set"),
                        builder.call_method(current, "st", builder.tuple()),
                        tracker_id(),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


def _owner_reference_object(builder, out):
    """A reference loaded from an owner binding: acts as `under`; converting it to `L<i>` assigns the level."""

    def under():
        return _own_under(builder, inner_field(builder, "lown"))

    def is_at(destination):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), destination, "lat_m"),
            and_bool(
                builder,
                same_set(builder, _own_set(builder, inner_field(builder, "lown")), _at_set(builder, destination)),
                is_equal(builder, xx(builder), under(), _at_under(builder, destination)),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("luref"),
            object_type(builder, "luref_m"),
            entry("lown", inner_field(builder, "lown")),
            entry("inner", inner_field(builder, "inner")),
            entry("setter", inner_field(builder, "setter")),
            entry("level", inner_field(builder, "level")),
            entry("set", inner_field(builder, "set")),
            entry("st", inner_field(builder, "st")),
            entry("tid", inner_field(builder, "tid")),
        )
    )
    self_type(
        builder,
        out,
        "luref",
        builder.concatenate(builder.string("reference to "), type_description(builder, inner_field(builder, "lown"))),
        dispatch(
            builder,
            [
                aspect_id(builder, "field"),
                aspect_id(builder, "set"),
                drop_aspect_id(builder),
                aspect_id(builder, "bind"),
                lower_use(builder, "luref_m_id"),
            ],
            type_aspect(builder, xx(builder), under(), argument(builder, "key")),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        # A reference casts to a level, to its under type itself (the reference read as the value) and to whatever
        # the under type casts to.
        builder.if_else(
            is_at(argument(builder, "dest_type")),
            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
            or_bool(
                builder,
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "can_cast_to",
                    under(),
                    record_xx_loc(builder, entry("dest_type", argument(builder, "dest_type"))),
                ),
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_at(argument(builder, "dest_type")),
                builder.sequence(
                    builder.let("lvl", _at_level(builder, argument(builder, "dest_type"))),
                    builder.if_only(
                        builder.if_else(
                            builder.field(inner_field(builder, "level"), "is_some"),
                            builder.not_(
                                builder.equal(builder.field(inner_field(builder, "level"), "value"), builder.use("lvl"))
                            ),
                            builder.boolean(False),
                        ),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("lifetime: this owner already has level "),
                                    to_string(builder, builder.field(inner_field(builder, "level"), "value")),
                                    builder.string(", it cannot also be level "),
                                    to_string(builder, builder.use("lvl")),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(inner_field(builder, "level"), "is_some")),
                        builder.sequence(
                            builder.let(
                                "__set",
                                setter_set(
                                    builder,
                                    inner_field(builder, "setter"),
                                    _owner_binding(
                                        builder,
                                        inner_field(builder, "inner"),
                                        inner_field(builder, "lown"),
                                        builder.option_some(int_type(builder), builder.use("lvl")),
                                        inner_field(builder, "set"),
                                        inner_field(builder, "st"),
                                        inner_field(builder, "tid"),
                                    ),
                                    builder.boolean(True),
                                ),
                            ),
                        ),
                    ),
                    # the level reference is the owner's place's address, carrying the owner binding's provenance
                    # in its view (a shared borrow of the under rooted there, holding the cast's reservation):
                    # leaving, escaping, being carried out of a block or passed to a call is checked for the level
                    # reference as for the borrow
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            borrows.reference_make_in_method(
                                builder,
                                under(),
                                argument(builder, "cv"),
                                borrows.bk(builder, False),
                                _level_type_of(
                                    builder,
                                    _at_set(builder, argument(builder, "dest_type")),
                                    builder.use("lvl"),
                                    under(),
                                    borrows.level_view(
                                        builder,
                                        under(),
                                        builder.option_none(eval_type(builder)),
                                        borrows.rref(
                                            builder, inner_field(builder, "tid"), inner_field(builder, "setter")
                                        ),
                                        code_value_type(builder),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("v", retag_in_method(builder, argument(builder, "cv"), under(), code_value_type(builder))),
            builder.if_only(
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, builder.use("v"))),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "cast_to",
                    under(),
                    record_xx_loc(
                        builder, entry("cv", builder.use("v")), entry("dest_type", argument(builder, "dest_type"))
                    ),
                )
            ),
        ),
        # equal to another lifetime reference over the same under
        and_bool(
            builder,
            has_aspect(builder, xx(builder), argument(builder, "other"), "luref_m"),
            is_equal(
                builder,
                xx(builder),
                under(),
                _own_under(builder, aspect_call(builder, xx(builder), argument(builder, "other"), "luref_m", "lown")),
            ),
        ),
    )
    borrows.delegate_field(
        builder,
        out,
        "luref",
        under,
        "lifetime reference: the value has no fields",
    )
    # Assigning an owner: refused while the binding is borrowed (a level reference derived from it is alive); the
    # value (an owner value or one of the under, which converts to the owner type) is assigned as the under. The
    # binding is read as it is now, not as the reference was loaded. Its level stays: what has it is the binding.
    out.append(
        builder.implement_interface(
            builder.use("luref"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "__cur",
                        builder.match_of(
                            target_mb.setter_get(builder, inner_field(builder, "setter")),
                            "__g",
                            None,
                            entry(
                                "none",
                                return_method(
                                    builder,
                                    error_code_value(
                                        builder,
                                        loc(builder),
                                        "assignment to a lifetime owner binding that is no longer in scope",
                                    ),
                                ),
                            ),
                            entry("some", reinterpret(builder, builder.use("__g"), "lbinding")),
                        ),
                    ),
                    # the drop check, the under's set and the value are independent: the errors of all of them are
                    # the assignment's
                    target_mb.gather_let(builder, "__lsc"),
                    builder.module_builder.labeled(
                        "__ls_rd",
                        builder.sequence(
                            builder.let(
                                "__rd",
                                target_mb.unwrap_or(
                                    builder,
                                    borrows.root_drop_eresult(
                                        builder,
                                        builder.call_method(builder.use("__cur"), "st", builder.tuple()),
                                        "reassigned",
                                    ),
                                    target_mb.fail_collect(
                                        builder, "__lsc", builder.module_builder.return_label("__ls_rd")
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.let(
                        "us",
                        target_mb.aspect_lookup(
                            builder, xx(builder), under(), builder.module_builder.eval_aspect_set()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("us"), "is_some")),
                        target_mb.fail_collect(builder, "__lsc", builder.sequence())(
                            "lifetime owner: the value is not assignable"
                        ),
                    ),
                    target_mb.part_option(
                        builder,
                        "__lsc",
                        "nv",
                        code_value_type(builder),
                        lambda fail: [
                            builder.if_only(
                                builder.not_(code_value_has_value(builder, argument(builder, "value"))),
                                fail("assigned expression has no value"),
                            ),
                            builder.let(
                                "ov",
                                target_mb.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        inner_field(builder, "lown"),
                                        argument(builder, "value"),
                                    ),
                                    fail,
                                ),
                            ),
                            builder.let(
                                "nv",
                                target_mb.unwrap_or(
                                    builder,
                                    as_eresult(
                                        builder, retag(builder, builder.use("ov"), under()), code_value_type(builder)
                                    ),
                                    fail,
                                ),
                            ),
                        ],
                    ),
                    target_mb.fail_gathered(builder, "__lsc", target_mb.fail_return(builder)),
                    target_mb.part_value(builder, "nv"),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            builder.field(builder.use("us"), "value"),
                            record_xx_loc(
                                builder,
                                entry(
                                    "target",
                                    retag_in_method(
                                        builder, argument(builder, "target"), under(), code_value_type(builder)
                                    ),
                                ),
                                entry("value", builder.use("nv")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("luref"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                builder.eresult_error(
                    builder.module_builder.types_bind_result(),
                    loc(builder),
                    builder.string("a lifetime reference cannot be bound as is; convert it to a level type first"),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("luref"),
            builder.use("drop_i"),
            entry("drop", builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
        )
    )


def _level_type_object(builder, out):
    """`L<i>(under)`: a reference of level i; binding one counts as live at that level until it is dropped. Its `view`
    is the shared borrow type of the under the reference reads through (fields and methods), carrying the reference's
    provenance when it has one (a cast of an owned binding to the level type: the binding as the root, holding the
    cast's reservation; `lifetimes.at`'s declared type names none): what the borrow layer checks of a borrow
    (leaving its function, escaping into a frame, being carried out of a block, held for a call, read as a plain
    value, bound) is checked of the level reference by delegating to the view's implementations, the results
    retagged to level types over the view they yield."""

    def under():
        return inner_field(builder, "under")

    def view():
        return inner_field(builder, "view")

    def as_view(code_value):
        """Statement value: the reference `code_value` as its view (the same pointer); for methods returning
        eresult(code_value) (`drop`, returning eresult(code), retags with `code_t`)."""
        return retag_in_method(builder, code_value, view(), code_value_type(builder))

    def as_level_type(code_value):
        """Statement value: the borrow `code_value` the view's implementation yielded, as the level type over its
        type."""
        return retag_in_method(
            builder,
            code_value,
            _level_type_with_view(builder, outer(builder), code_value_value_type(builder, code_value)),
            code_value_type(builder),
        )

    def values_interface(name):
        """values.atz's `name` (an interface or id), in a method body or dispatch (one stage in)."""
        return builder.lower(builder.field(builder.use("values"), name))

    def values_interface_module(name):
        """values.atz's interface `name` at the module level (an `impl_interface`'s interface)."""
        return builder.field(builder.use("values"), name)

    def same_level_type(type_):
        """Whether `type_` is a level type of this set and under (any level)."""
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), type_, "lat_m"),
            and_bool(
                builder,
                same_set(builder, inner_field(builder, "set"), _at_set(builder, type_)),
                is_equal(builder, xx(builder), under(), _at_under(builder, type_)),
            ),
        )

    def to_level(destination):
        """Whether `destination` is a level type of this set and under at this level or a shorter-lived one (a higher
        number)."""
        return and_bool(
            builder,
            same_level_type(destination),
            builder.module_builder.operator_ge(_at_level(builder, destination), inner_field(builder, "level")),
        )

    def view_call(interface, name, *fields):
        """The view type's implementation of `name` of the values.atz interface `interface`, over `fields` with this
        method's `xx` and `loc`."""
        return interface_call(
            builder,
            interface,
            name,
            aspect_of_type(builder, xx(builder), view(), interface),
            record_xx_loc(builder, *fields),
        )

    out.append(
        builder.implement_interface(
            builder.use("lat"),
            object_type(builder, "lat_m"),
            entry("set", inner_field(builder, "set")),
            entry("level", inner_field(builder, "level")),
            entry("under", inner_field(builder, "under")),
            entry("view", inner_field(builder, "view")),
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
            builder,
            builder.if_only(
                target_mb.any_of(
                    builder,
                    argument(builder, "others"),
                    "__ja",
                    builder.not_(same_level_type(builder.use("__ja"))),
                    "__jal",
                ),
                return_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_type_merge_default(),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("self", outer(builder)),
                            entry("others", argument(builder, "others")),
                        ),
                    ),
                ),
            ),
            builder.let("__jv", builder.list_new(eval_type(builder))),
            builder.foreach(
                argument(builder, "others"),
                "__jt",
                builder.push(builder.use("__jv"), _at_view(builder, builder.use("__jt"))),
            ),
            builder.let(
                "__jw",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_type(),
                        "merge",
                        view(),
                        record_xx_loc(builder, entry("others", builder.use("__jv"))),
                    ),
                    eval_type(builder),
                ),
            ),
            builder.let("__jm", builder.record(entry("v", inner_field(builder, "level")))),
            builder.foreach(
                argument(builder, "others"),
                "__jl",
                builder.if_only(
                    builder.module_builder.operator_gt(
                        _at_level(builder, builder.use("__jl")), builder.field(builder.use("__jm"), "v")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__jm"), "v"), _at_level(builder, builder.use("__jl"))
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    eval_type(builder),
                    _level_type_of(
                        builder,
                        inner_field(builder, "set"),
                        builder.field(builder.use("__jm"), "v"),
                        under(),
                        builder.use("__jw"),
                    ),
                )
            ),
        )

    self_type(
        builder,
        out,
        "lat",
        builder.concatenate(
            builder.string("L"),
            to_string(builder, inner_field(builder, "level")),
            builder.string(" "),
            type_description(builder, inner_field(builder, "under")),
        ),
        dispatch(
            builder,
            [
                aspect_id(builder, "field"),
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                drop_aspect_id(builder),
                lower_use(builder, "lat_m_id"),
                builder.lower(builder.field(builder.use("values"), "under_id")),
            ],
            # What the borrow layer asks of a borrow (values.atz's leaves, escape, arg, carry and plain) is asked
            # of the level reference when its view answers it (one with provenance). An operator is the
            # under's, which takes its operands by casting them to its type (the reference reads as its place); what the
            # reference is to the target (its storage, size, alignment, zero) is the reference type's (the reference
            # aspect's `ref_type`, a shared reference), and so is assigning one (a field or binding of it stores the
            # reference: `set` below); nothing else.
            builder.if_else(
                functools.reduce(
                    lambda accumulated, condition: or_bool(builder, accumulated, condition),
                    [
                        and_bool(
                            builder,
                            builder.equal(argument(builder, "key"), values_interface(id_name)),
                            has_aspect_type(builder, xx(builder), view(), values_interface(interface_name)),
                        )
                        for id_name, interface_name in [
                            ("leaves_id", "leaves_i"),
                            ("escape_id", "escape_i"),
                            ("arg_id", "arg_i"),
                            ("carry_id", "carry_i"),
                            ("plain_id", "plain_i"),
                        ]
                    ],
                ),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                builder.if_else(
                    borrows.is_operator_key(builder, argument(builder, "key")),
                    type_aspect(builder, xx(builder), under(), argument(builder, "key")),
                    builder.if_else(
                        borrows.has_reference(builder, under()),
                        builder.if_else(
                            builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                            builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                            type_aspect(
                                builder,
                                xx(builder),
                                borrows.ref_type(builder, under(), borrows.bk(builder, False)),
                                argument(builder, "key"),
                            ),
                        ),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
            ),
        ),
        body(
            builder, builder.return_(is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")))
        ),
        cast_from_self(builder),
        builder.if_else(
            to_level(argument(builder, "dest_type")),
            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
            or_bool(
                builder,
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "can_cast_to",
                    under(),
                    record_xx_loc(builder, entry("dest_type", argument(builder, "dest_type"))),
                ),
            ),
        ),
        body(
            builder,
            # to a level type of this set and under at this level or a shorter-lived one (a higher number: a block
            # landing's join, a declared field's or parameter's; never a longer-lived one, which the reference could
            # not outlive): the view's cast to the destination's view (a borrow landing or leaving to a declared
            # type, as the borrow layer does it), the result the destination's level over the view it yields
            builder.if_only(
                to_level(argument(builder, "dest_type")),
                builder.sequence(
                    builder.let(
                        "vr",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_type(),
                                "cast_to",
                                view(),
                                record_xx_loc(
                                    builder,
                                    entry("cv", as_view(argument(builder, "cv"))),
                                    entry("dest_type", _at_view(builder, argument(builder, "dest_type"))),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                builder.use("vr"),
                                _level_type_with_view(
                                    builder,
                                    argument(builder, "dest_type"),
                                    code_value_value_type(builder, builder.use("vr")),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            # to the under or what it converts to: the view's conversion (a plain use of the referenced place,
            # refused for an owned thing with a root)
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "cast_to",
                    view(),
                    record_xx_loc(
                        builder,
                        entry("cv", as_view(argument(builder, "cv"))),
                        entry("dest_type", argument(builder, "dest_type")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lat_m"),
                    and_bool(
                        builder,
                        same_set(builder, inner_field(builder, "set"), _at_set(builder, argument(builder, "other"))),
                        and_bool(
                            builder,
                            builder.equal(
                                inner_field(builder, "level"), _at_level(builder, argument(builder, "other"))
                            ),
                            is_equal(builder, xx(builder), under(), _at_under(builder, argument(builder, "other"))),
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
        builder,
        out,
        "lat",
        lambda: inner_field(builder, "view"),
        "lifetime reference: the value has no fields",
    )
    # what the reference reads as where nothing fixes a type for it (values.atz's `under_i`)
    out.append(
        builder.implement_interface(
            builder.use("lat"), builder.field(builder.use("values"), "under_i"), entry("under", under())
        )
    )
    # bound or a parameter: the view's binding (a borrow binding: the pointer, registered with the root the view
    # borrows), live at this level until the binding drops
    borrows.bind_wrapping(
        builder,
        out,
        "lat",
        "lifetimes",
        view(),
        lambda inner, result_type, initial: _level_binding(
            builder,
            inner,
            outer(builder),
            inner_field(builder, "set"),
            inner_field(builder, "level"),
            builder.boolean(initial),
        ),
    )
    # Assigning a reference (a record field of it, a binding's use) stores the reference: the value converted to the
    # level reference, both sides as the target's reference type over the under (`ref_type`), assigned by that
    # type's set aspect. Only a target whose places can be referenced dispatches to it (see the dispatch above).
    out.append(
        builder.implement_interface(
            builder.use("lat"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "ov",
                        unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                            code_value_type(builder),
                        ),
                    ),
                    # the converted value is stored (consumed): its view's reservation ends (the view's drop: the
                    # conversion's result carries its own view, which may differ from the place type's), the pointer
                    # is what is stored
                    builder.let("ovw", _at_view(builder, code_value_value_type(builder, builder.use("ov")))),
                    builder.let(
                        "__vd",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                drop_aspect(builder),
                                "drop",
                                aspect_of_type(builder, xx(builder), builder.use("ovw"), drop_aspect(builder)),
                                record_xx_loc(
                                    builder,
                                    entry(
                                        "cv",
                                        retag_in_method(
                                            builder, builder.use("ov"), builder.use("ovw"), code_value_type(builder)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "pv",
                        retag_in_method(
                            builder,
                            builder.use("ov"),
                            borrows.ref_type(builder, under(), borrows.bk(builder, False)),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "pt",
                        retag_in_method(
                            builder,
                            argument(builder, "target"),
                            borrows.ref_type(builder, under(), borrows.bk(builder, False)),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        target_mb.const_eval_in(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.stage(
                                builder.module_builder.set(
                                    target_mb.graft(builder, builder.use("pt")),
                                    target_mb.graft(builder, builder.use("pv")),
                                )
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A reference value outside a binding (a temporary) carries no live count of its own; dropping it drops it as its
    # view (the borrow's drop: its reservation ends) and drops the pointer (the referent is the owner's).
    out.append(
        builder.implement_interface(
            builder.use("lat"),
            builder.use("drop_i"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "__vd",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                drop_aspect(builder),
                                "drop",
                                aspect_of_type(builder, xx(builder), view(), drop_aspect(builder)),
                                record_xx_loc(
                                    builder,
                                    entry(
                                        "cv",
                                        retag_in_method(builder, argument(builder, "cv"), view(), code_type(builder)),
                                    ),
                                ),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.let(
                        "v",
                        retag_in_method(
                            builder,
                            argument(builder, "cv"),
                            borrows.ref_type(builder, under(), borrows.bk(builder, False)),
                            code_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            record_xx_loc(builder, entry("cv", builder.use("v"))),
                        )
                    ),
                ),
            ),
        )
    )
    # The borrow layer's checks (values.atz's interfaces, dispatched when the view answers them): the view's
    # implementations over the reference as its view; a carried result is a level reference over the carried view.
    for interface_name, name, fields, result in [
        ("leaves_i", "leaves", [], None),
        ("escape_i", "escape", [], None),
        ("plain_i", "plain", [entry("cv", as_view(argument(builder, "cv")))], None),
    ]:
        out.append(
            builder.implement_interface(
                builder.use("lat"),
                values_interface_module(interface_name),
                entry(name, body(builder, builder.return_(view_call(values_interface(interface_name), name, *fields)))),
            )
        )
    out.append(
        builder.implement_interface(
            builder.use("lat"),
            values_interface_module("arg_i"),
            entry("arg_hold", body(builder, builder.return_(view_call(values_interface("arg_i"), "arg_hold")))),
            entry(
                "arg_release",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            values_interface("arg_i"),
                            "arg_release",
                            aspect_of_type(builder, xx(builder), view(), values_interface("arg_i")),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("id", argument(builder, "id")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lat"),
            values_interface_module("carry_i"),
            entry(
                "carry",
                body(
                    builder,
                    builder.let(
                        "vr",
                        unwrap_code_value_method(
                            builder,
                            view_call(
                                values_interface("carry_i"), "carry", entry("cv", as_view(argument(builder, "cv")))
                            ),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, as_level_type(builder.use("vr")))),
                ),
            ),
        )
    )

    def level_set():
        return inner_field(builder, "set")

    out.append(
        builder.implement_interface(
            builder.use("latb"),
            binding_t(builder),
            entry(
                "use",
                builder.sequence(
                    # the view's binding loads a borrow rooted at the binding (holding its reservation): the level
                    # type over it; a parameter's is the declared level type (the borrow's reservation ends: what the
                    # parameter references lives in the caller, which checks it, so it may be returned)
                    builder.return_(
                        use_then(
                            builder,
                            binding_use(
                                builder,
                                inner_field(builder, "inner"),
                                construct(
                                    builder,
                                    "latsetter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("lat", inner_field(builder, "lat")),
                                    entry("set", inner_field(builder, "set")),
                                    entry("level", inner_field(builder, "level")),
                                    entry("declared", inner_field(builder, "declared")),
                                ),
                                argument(builder, "code"),
                            ),
                            lambda use_value: builder.if_else(
                                inner_field(builder, "declared"),
                                builder.sequence(
                                    borrows.reservation_end(builder, code_value_value_type(builder, use_value)),
                                    builder.return_(
                                        as_eresult(
                                            builder,
                                            retag(builder, use_value, inner_field(builder, "lat")),
                                            code_value_type(builder),
                                        )
                                    ),
                                ),
                                as_eresult(
                                    builder,
                                    retag(
                                        builder,
                                        use_value,
                                        _level_type_with_view(
                                            builder,
                                            inner_field(builder, "lat"),
                                            code_value_value_type(builder, use_value),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
            # a reference may be dropped at any time: nothing to check (it stops holding its level)
            entry(
                "drop",
                interface_call(
                    builder, binding_t(builder), "drop", inner_field(builder, "inner"), record_xx_loc(builder)
                ),
            ),
            entry(
                "fork",
                _level_binding(
                    builder,
                    target_mb.fork_inner(builder, binding_t(builder), inner_field(builder, "inner")),
                    inner_field(builder, "lat"),
                    level_set(),
                    inner_field(builder, "level"),
                    inner_field(builder, "declared"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_t(builder))),
                    builder.foreach(
                        argument(builder, "others"),
                        "o",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("o"), "latb"), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    builder.let(
                        "m",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_t(builder),
                                "merge",
                                inner_field(builder, "inner"),
                                record_xx_loc(builder, entry("others", builder.use("inners"))),
                            ),
                            binding_t(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_t(builder),
                            _level_binding(
                                builder,
                                builder.use("m"),
                                inner_field(builder, "lat"),
                                level_set(),
                                inner_field(builder, "level"),
                                inner_field(builder, "declared"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("latsetter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "latb")),
            entry(
                "set",
                setter_set(
                    builder,
                    inner_field(builder, "setter"),
                    _level_binding(
                        builder,
                        argument(builder, "new_binding"),
                        inner_field(builder, "lat"),
                        inner_field(builder, "set"),
                        inner_field(builder, "level"),
                        inner_field(builder, "declared"),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


def _at_factory(builder, out):
    """`lifetimes.at({set, index, under})`, in the borrow layer: the level type of a set over `under`, its view (what
    its fields and methods are reached through, and what the borrow layer's checks delegate to) the declared shared
    borrow type of `under` with no provenance (a value of the declared type is a pointer, bound as one; the level
    holds the owner's shared borrow). `lset` names the set type here (the sets' level exports it)."""
    function_definition(
        builder,
        out,
        TARGET,
        "c_at",
        builder.record(
            entry("set", object_type(builder, "lset")),
            entry("index", int_type(builder)),
            entry("under", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "c_at",
        body(
            builder,
            builder.return_(
                _level_type_of(
                    builder,
                    argument(builder, "set"),
                    argument(builder, "index"),
                    argument(builder, "under"),
                    borrows.lb(
                        builder,
                        borrows.bk(builder, False),
                        argument(builder, "under"),
                        builder.option_none(eval_type(builder)),
                        builder.boolean(True),
                        borrows.no_origin(builder),
                        borrows.empty_path(builder),
                        builder.option_none(int_type(builder)),
                    ),
                )
            ),
        ),
    )
    # `at_view({set, index, under, view})`: the level type over a given view (a borrow carrying a root's provenance:
    # destructor.atz's cast of an owned binding's reference to a level type), for host code.
    function_definition(
        builder,
        out,
        TARGET,
        "c_at_view",
        builder.record(
            entry("set", object_type(builder, "lset")),
            entry("index", int_type(builder)),
            entry("under", eval_type(builder)),
            entry("view", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "c_at_view",
        body(
            builder,
            builder.return_(
                _level_type_of(
                    builder,
                    argument(builder, "set"),
                    argument(builder, "index"),
                    argument(builder, "under"),
                    argument(builder, "view"),
                )
            ),
        ),
    )
    fail = target_mb.fail_return(builder)

    def at_check(factory_argument):
        index = builder.field(factory_argument, "index")
        count = builder.call_method(builder.field(factory_argument, "set"), "count", builder.tuple())
        return [
            builder.if_only(
                builder.module_builder.operator_lt(index, builder.int_of(0)),
                fail(
                    builder.concatenate(
                        builder.string("lifetimes.at: level "),
                        to_string(builder, index),
                        builder.string(" is negative"),
                    )
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(index, count),
                fail(
                    builder.concatenate(
                        builder.string("lifetimes.at: level "),
                        to_string(builder, index),
                        builder.string(" is beyond the set's "),
                        to_string(builder, count),
                        builder.string(" levels"),
                    )
                ),
            ),
        ]

    target_mb.const_factory(
        builder,
        out,
        "at_b",
        "lifetimes.at",
        builder.use("c_at"),
        (
            "rec",
            [
                ("set", ("obj", builder.lower(object_type(builder, "lset")))),
                ("index", "int"),
                ("under", "type"),
            ],
        ),
        check=at_check,
    )


def _level_objects(builder, out):
    """The owner and level objects, over the finished set type and the borrow layer (the tracker an owner binding
    is a root in, the borrow types a level reference's view is one of)."""
    set_fields = [entry("set", object_type(builder, "lset"))]
    define_interface(builder, out, "lown_m", *set_fields, entry("under", eval_type(builder)))
    # an owner binding's root in the tracker: its state and id there
    root_fields = [entry("st", rstate_t(builder, module=True)), entry("tid", int_type(builder))]
    define_interface(
        builder,
        out,
        "luref_m",
        entry("lown", eval_type(builder)),
        entry("inner", binding_t(builder)),
        entry("setter", setter_type(builder)),
        entry("level", borrows.optional_int_type(builder)),
        *set_fields,
        *root_fields,
    )
    define_object(
        builder,
        out,
        "lown",
        "lifetime owner type",
        builder.record(entry("set", object_type(builder, "lset")), entry("under", eval_type(builder))),
    )
    define_object(
        builder,
        out,
        "lbinding",
        "lifetime owner binding",
        builder.record(
            entry("inner", binding_t(builder)),
            entry("lown", eval_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *root_fields,
        ),
    )
    define_object(
        builder,
        out,
        "lsetter",
        "lifetime owner binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("lown", eval_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *root_fields,
        ),
    )
    define_object(
        builder,
        out,
        "luref",
        "lifetime reference type",
        builder.record(
            entry("lown", eval_type(builder)),
            entry("inner", binding_t(builder)),
            entry("setter", setter_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *root_fields,
        ),
    )
    define_object(
        builder,
        out,
        "lat",
        "lifetime level type",
        builder.record(
            entry("set", object_type(builder, "lset")),
            entry("level", int_type(builder)),
            entry("under", eval_type(builder)),
            entry("view", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "latb",
        "lifetime level binding",
        builder.record(
            entry("inner", binding_t(builder)),
            entry("lat", eval_type(builder)),
            *set_fields,
            entry("level", int_type(builder)),
            entry("declared", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "latsetter",
        "lifetime level binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("lat", eval_type(builder)),
            *set_fields,
            entry("level", int_type(builder)),
            entry("declared", bool_type(builder)),
        ),
    )
    for field_name, field_type in [
        ("inner", binding_t(builder)),
        ("level", borrows.optional_int_type(builder)),
        ("st", rstate_t(builder, module=True)),
        ("tid", int_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("lbinding"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    out.append(
        builder.method_implementation(
            builder.use("latb"),
            "inner",
            builder.tuple(),
            builder.option_type_some(binding_t(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "inner")),
        )
    )
    # a level binding holds its level (`holder_m`) while it is bound
    out.append(
        builder.implement_interface(
            builder.use("latb"),
            object_type(builder, "holder_m"),
            entry(
                "levels",
                builder.list_new(
                    level_held_type(builder),
                    builder.record(
                        entry("set", inner_field(builder, "set")), entry("level", inner_field(builder, "level"))
                    ),
                ),
            ),
        )
    )


def module(builder, variant="public"):
    if variant == "public":
        library = builder.import_local("lifetimes_sys", FILE_SYS)
        return [
            builder.let("sys", library),
            builder.return_(
                builder.record(*[entry(name, builder.field(builder.use("sys"), name)) for name in PUBLIC_EXPORTS])
            ),
        ]
    set_statements = []
    set_statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    set_statements.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, set_statements)
    set_statements.append(builder.let("d", builder.define()))
    set_statements.append(builder.option_type_let())
    define_object(
        builder,
        set_statements,
        "lset",
        "lifetime set",
        builder.record(
            entry("id", unique_type(builder)),
            entry("name", string_type(builder)),
            entry("count", int_type(builder)),
            entry("ids", int_type(builder)),
            entry("activations", builder.list_type(_activation_type(builder))),
        ),
    )
    define_interface(
        builder,
        set_statements,
        "lat_m",
        entry("set", object_type(builder, "lset")),
        entry("level", int_type(builder)),
        entry("under", eval_type(builder)),
        entry("view", eval_type(builder)),
    )
    # A root binding of the tracker (an owner, borrow, payload borrow or union binding): `tracked`, its own state.
    define_interface(builder, set_statements, "root_m", entry("tracked", rstate_t(builder, module=True)))
    # A binding holding levels (an owner with a level, a level reference, a leveled owned binding): `levels`, the
    # set and level of each; a set's `release` scans the live scope for them.
    define_interface(
        builder, set_statements, "holder_m", entry("levels", builder.list_type(level_held_type(builder, module=True)))
    )
    _borrow_functions(builder, set_statements)
    _set_object(builder, set_statements)
    _set_borrow_methods(builder, set_statements)
    # The set and type factories as const functions (constants in, constants out); the host functions (`h_set`...)
    # are for host code.
    fail = target_mb.fail_return(builder)
    target_mb.const_factory(
        builder,
        set_statements,
        "set_b",
        "lifetimes.set",
        builder.use("c_set"),
        ("rec", [("name", "str"), ("count", "int")]),
        check=lambda argument_value: [
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(argument_value, "count"), builder.int_of(1)),
                fail("lifetimes.set: count must be at least 1"),
            )
        ],
    )
    set_statements.append(builder.finish(builder.use("d")))
    set_statements.append(
        builder.return_(
            builder.record(
                entry("set", builder.field(builder.use("set_b"), "func")),
                entry("h_set", builder.use("c_set")),
                entry("h_common", builder.use("h_common")),
                entry("lat_m", object_type(builder, "lat_m")),
                entry("lat_m_id", builder.use("lat_m_id")),
                entry("root_m", object_type(builder, "root_m")),
                entry("holder_m", object_type(builder, "holder_m")),
                entry("lset", object_type(builder, "lset")),
            )
        )
    )
    # The borrow checking, one level above the sets: the tracker every root and borrow binding registers with (a set
    # whose levels are unused: one) is made with the finished set constructor, and the borrow objects (borrows.py)
    # are defined over it.
    out = []
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, out)
    out.append(builder.let("k1", builder.lower(builder.module_builder.sequence(set_statements))))
    for name in ["set", "lat_m_id", "h_set", "h_common"]:
        out.append(builder.let(name, builder.field(builder.use("k1"), name)))
    # the level interface and the set type, as the sets' module names them (`t(e, name)`)
    for name in ["lat_m", "root_m", "holder_m", "lset"]:
        out.append(builder.let(name, builder.record(entry("type", builder.field(builder.use("k1"), name)))))
    out.append(
        builder.let(
            "tracker",
            builder.call(
                builder.use("h_set"),
                builder.record(entry("name", builder.string("borrows")), entry("count", builder.int_of(1))),
            ),
        )
    )
    # the key of the sys-only `raw` field of a reference to an owned thing (borrows.py `is_raw_key`)
    out.append(builder.let("raw_key", fresh_unique(builder)))
    out.append(builder.let("d", builder.define()))
    out.append(builder.option_type_let())
    borrows.definitions(builder, out)
    borrows.build(builder, out)
    _level_objects(builder, out)
    _owner_object(builder, out)
    _owner_binding_implementation(builder, out)
    _owner_reference_object(builder, out)
    _level_type_object(builder, out)
    # `lifetimes.own({set, under})`: the owning type of a set, as a host function (`lifetimes.at` is the borrow
    # layer's, below: a level type's view is a borrow type).
    function_definition(
        builder,
        out,
        TARGET,
        "c_own",
        builder.record(entry("set", object_type(builder, "lset")), entry("under", eval_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "c_own",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "lown",
                        entry("set", argument(builder, "set")),
                        entry("under", argument(builder, "under")),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    target_mb.const_factory(
        builder,
        out,
        "own_b",
        "lifetimes.own",
        builder.use("c_own"),
        ("rec", [("set", ("obj", builder.lower(object_type(builder, "lset")))), ("under", "type")]),
    )
    borrows.function_builder(builder, out)
    _at_factory(builder, out)
    out.append(builder.let("at", builder.field(builder.use("at_b"), "func")))
    out.append(builder.let("own", builder.field(builder.use("own_b"), "func")))
    out.append(builder.finish(builder.use("d")))
    # The level API: the level types' interface (its id for dispatch tables) and the set type a level names.
    level_exports = [
        ("at", "at"),
        ("at_view", "c_at_view"),
        ("own", "own"),
        ("level_m_id", "lat_m_id"),
    ]
    out.append(
        builder.return_(
            builder.record(
                entry("set", builder.use("set")),
                entry("ref", builder.use("c_ref")),
                entry("mut", builder.use("c_mut")),
                entry("ref_type", builder.field(builder.use("ref_type_b"), "func")),
                entry("mut_type", builder.field(builder.use("mut_type_b"), "func")),
                entry("input", builder.field(builder.use("input_b"), "func")),
                entry("output", builder.field(builder.use("output_b"), "func")),
                entry("call_of", builder.field(builder.use("call_of_b"), "func")),
                *[entry(name, builder.use(local)) for name, local in level_exports],
                entry("level_m", object_type(builder, "lat_m")),
                entry("set_t", object_type(builder, "lset")),
                *borrows.exports(builder),
            )
        )
    )

    return out
