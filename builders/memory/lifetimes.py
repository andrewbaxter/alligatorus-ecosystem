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
were evaluated. The set keeps no table of its bindings: a binding holds the levels it has (`holder_interface`: an
owner's assigned level, a level reference's level, a leveled owned binding's levels) and an owner's release (its drop,
move or reassignment at level i) scans the live scope (`eval.scope_bindings`: the current scope chain's binding entries)
for a holder of a higher level of the set.

Owners have the dynamic representation of `under` (they are retagged values); a level reference `L<i>(under)` is the
target's reference to the owner's place (the compiler's reference aspect), as a borrow is: writes through it reach the
owner, and it reads as the place (its fields, operators and conversions are the place's).

A set is also a borrow tracker, and the module keeps one (`tracker`) for the borrow checking it provides over any
owner type (`owner_interface`, a type over an `under` it owns: destructor.atz's owned types; borrows.py builds this
part): `lifetimes.ref(T)` and `lifetimes.mut(T)` are the shared and mutable borrow types over `T` (an owner type's
under, else `T` itself), every binding of an owner or a borrow is a root, and what is reached from a root's reference
(fields, elements, methods, `match`) carries the root and the path down from it; a mutable borrow excludes other borrows
of a related path, a shared one excludes mutable ones, until the borrowing binding drops, and a root cannot be dropped,
moved or reassigned while borrowed. A root binding (`root_interface`) owns its tracker state: the list of its live
stakes, each a reservation id with the kind (`ref` or `mut`) and path (the field names from the root down; "*" an
element) it holds; a reservation (one id) stakes exactly one root, and a value that borrows several roots (a block
landing fed by arms rooted differently) names one id in its type and holds the others as loans (`loan_type`, each its
own id on its own root). A reference's provenance (`origin_type`) names its root as a `root_reference_type`: the root's
id and the compiler's handle (`eval.binding_setter`) to the binding, which every tracker method resolves in the context
it runs in (so a check inside a branch sees the branch's fork of the root). The state is a value, never written: a
registration or release makes the new state and replaces the root binding through the handle with one holding it
(`root_interface`'s `retracked`), so it lands in that fork alone; forks share their source's state and merges union the
branches' stakes by id. A root the handle no longer leads to (out of scope, or being
dropped itself) refuses checks and registrations and makes releases no-ops. `borrow` registers one stake, refusing it
while a live borrow of a related path (one a prefix of the other) is mutable or the new one is; `use_check` makes the
same test for a temporary use by the holder of a reservation (its own is not counted); `unborrow` ends one stake;
`root_drop` refuses dropping, moving or reassigning a root while any borrow of it is live (the dropping binding passes
its own state). A reservation (`reserve`) is a stake registered without a check for a reference that exists as a value
but is not bound yet (shared for a reference a load makes, of the cast's kind for one a cast to a borrow type makes): it
refuses conflicting uses and borrows by others until the value is consumed (`unborrow` ends it); `derive` makes the
reservation of a reference derived from another (a part reached, a cast: the stake narrowed to the part), and
`borrow_as` makes a reservation a checked borrow (bound, a call's argument or receiver, a block's landing), under a new
id or in place.

Borrows come only from owned values: a plain `under` value (a plain local, parameter, field or temporary: one that
does not drop) never converts to a borrow type, so nothing takes the address of a place no binding tracks. A plain
value lent by reference is made owned first (destructor.atz's `local(T)`, an owned type with a destroy that does
nothing); one that is only read is passed by value. A raw pointer or a host handle re-enters as a borrow only in the
sys layers (registry.py `SYS_IMPORTERS`), through lifetimes_sys.atz's `unchecked(B)` (borrows.py's `unchecked_borrow`):
a fresh root nothing checks against. The other direction is refused: a borrow of an owned binding never becomes a plain
`under` value (as one it could be stored and outlive the borrow), so a parameter, field or element that wants the value
takes a `ref`/`mut` of the owned type, or the owner is moved or forgotten. Two things get the plain value: a host
import's argument (values.atz's `plain_aspect`, asked by the targets' import and extern calls: tracking ends at the
foreign boundary) and the sys surface's `raw` field of the reference (borrows.py's `borrow_raw`, named by
destructor_sys.atz's `raw_key`: sys layers only, a plain `.raw()` call is refused), for a field, closure capture or
global typed as the raw pointer whose holder keeps the owner alive while it is used; the word `raw` finds every such
place. A borrow type is refused as a field or element type: a reference kept in an aggregate is a level reference `L<i>`
of a set, and the aggregate is bound as a leveled owned type above i (destructor.leveled: its bindings are live at their
level from the moment they bind, and the owner at level i cannot drop, move or reassign while they live). An owned
binding takes a level when a reference to it converts to `L<i>` (once), or at bind when its type is leveled.
"""

import functools

from .. import target_builder

from ..core import elem_view, values
from . import borrows
from .borrows import (
    root_reference_type,
    root_state_type,
    same_set,
    stake_type,
    binding_type,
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
from ..source_builder import entry
from ..target_builder import (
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
FILE_SYS = "lifetimes_sys.atz"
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
    "level_type_interface",
    "level_type_interface_id",
    "set_type",
    *borrows.PUBLIC_EXPORTS,
]

TARGET = "lifetimes"


def _binding_parts_interface(builder):
    """values' `binding_parts` interface (a composite binding's parts), in a method's host code."""
    return builder.lower(builder.field(builder.use("values"), "binding_parts"))


def level_held_type(builder, module=False):
    """One level a binding holds: the set and the level (`holder_interface`'s `levels`)."""
    return builder.record(
        entry("set", object_type(builder, "lifetime_set") if module else lowered_object_type(builder, "lifetime_set")),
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
    """Statements computing the text of a path (the root as `value`, its fields joined by `.`) into
    `__description.text`."""
    return [
        builder.let("__description", builder.record(entry("text", builder.string_constant("value")))),
        builder.foreach(
            path,
            "__key",
            builder.module_builder.set(
                builder.field(builder.use("__description"), "text"),
                builder.concatenate(
                    builder.field(builder.use("__description"), "text"),
                    builder.string("."),
                    target_builder.key_string(builder, builder.use("__key")),
                ),
            ),
        ),
    ]


def _error_add(builder, errors, location, message):
    """Statement: the compile error `message` at `location` added to the expr_err list named `errors`
    (`target_builder.gather_let`)."""
    return builder.match_eresult(
        builder.eresult_error(builder.module_builder.types_int_box(), location, message),
        "__errors",
        builder.module_builder.panic(builder.string("unreachable")),
        builder.foreach(builder.use("__errors"), "__error", builder.push(builder.use(errors), builder.use("__error"))),
    )


def _errors_leave(builder, errors):
    """Statement: a lifetime set method (label `method`, an eresult of an int) leaves with the errors gathered in
    `errors`, if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(builder.use(errors), "len"), builder.int_of(0))),
        builder.module_builder.return_to(
            "method", builder.eresult_errors(builder.module_builder.types_int_box(), builder.use(errors))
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
        "lifetime_owner_binding",
        entry("inner", inner),
        entry("owner_type", owner_type),
        entry("level", level),
        entry("set", set_),
        entry("state", state),
        entry("tracker_id", tracker_id),
    )


def _level_binding(builder, inner, level_type, set_, level, declared):
    """A level binding: live at its `level` in its set while it is bound (`holder_interface`); `declared` for a
    parameter's (its loads are the declared level type: what it references lives in the caller)."""
    return construct(
        builder,
        "level_binding",
        entry("inner", inner),
        entry("level_type", level_type),
        entry("set", set_),
        entry("level", level),
        entry("declared", declared),
    )


def _own_set(builder, owner_type):
    return aspect_call(builder, xx(builder), owner_type, "lifetime_owner_interface", "set")


def _own_under(builder, owner_type):
    """The under type of the lifetime owner type `owner_type` (the module function `lifetime_owner_under`)."""

    def make():
        return body(
            builder,
            builder.return_(
                aspect_call(builder, xx(builder), argument(builder, "type"), "lifetime_owner_interface", "under")
            ),
        )

    function = target_builder.module_function(
        builder,
        "lifetime_owner_under",
        [("xx", lambda: target_builder.xx_type(builder)), ("type", lambda: eval_type(builder))],
        lambda: eval_type(builder),
        make,
    )
    return target_builder.module_function_call(builder, function, entry("xx", xx(builder)), entry("type", owner_type))


def _is_level_type_over(builder, type_, set_, under):
    """Whether `type_` is a level type (any level) of the lifetime set `set_` over the type `under` (the module
    function `is_level_type_over`)."""

    def make():
        return body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "type"), "level_type_interface"),
                    and_bool(
                        builder,
                        same_set(builder, argument(builder, "set"), _at_set(builder, argument(builder, "type"))),
                        is_equal(
                            builder,
                            xx(builder),
                            argument(builder, "under"),
                            _at_under(builder, argument(builder, "type")),
                        ),
                    ),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "is_level_type_over",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("type", lambda: eval_type(builder)),
            ("set", lambda: object_type(builder, "lifetime_set")),
            ("under", lambda: eval_type(builder)),
        ],
        lambda: bool_type(builder),
        make,
    )
    return target_builder.module_function_call(
        builder,
        function,
        entry("xx", xx(builder)),
        entry("type", type_),
        entry("set", set_),
        entry("under", under),
    )


def _at_set(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "level_type_interface", "set")


def _at_level(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "level_type_interface", "level")


def _at_under(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "level_type_interface", "under")


def _at_view(builder, level_type):
    return aspect_call(builder, xx(builder), level_type, "level_type_interface", "view")


def _level_type_of(builder, set_, level, under, view):
    """The level type `L<level>(under)` of the set `set_` over `view` (a borrow type of the under) as its view."""
    return builder.module_builder.as_(
        construct(
            builder, "level_type", entry("set", set_), entry("level", level), entry("under", under), entry("view", view)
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
    """`host_related(first_path, second_path)`: whether two paths overlap (equal up to the shorter one);
    `h_common(a, b)`: their common prefix; `host_path_description(path)`: its text."""
    function_definition(
        builder,
        out,
        TARGET,
        "host_related",
        builder.record(entry("first_path", path_type(builder)), entry("second_path", path_type(builder))),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_related",
        body(
            builder,
            count_let(builder, "second_count"),
            count_loop(builder, "second_count", argument(builder, "second_path")),
            builder.let("index", builder.record(entry("value", builder.int_of(0)))),
            builder.let("related", builder.record(entry("value", builder.int_of(1)))),
            builder.foreach(
                argument(builder, "first_path"),
                "first_key",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("index"), "value"),
                            builder.field(builder.use("second_count"), "value"),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("first_key"),
                                    builder.call_method(
                                        argument(builder, "second_path"),
                                        "get",
                                        builder.field(builder.use("index"), "value"),
                                    ),
                                )
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("related"), "value"), builder.int_of(0)
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("index"), "value")),
                ),
            ),
            builder.return_(builder.equal(builder.field(builder.use("related"), "value"), builder.int_of(1))),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_common_path",
        builder.record(entry("first_path", path_type(builder)), entry("second_path", path_type(builder))),
        path_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_common_path",
        body(
            builder,
            count_let(builder, "second_count"),
            count_loop(builder, "second_count", argument(builder, "second_path")),
            builder.let("index", builder.record(entry("value", builder.int_of(0)))),
            builder.let("same", builder.record(entry("value", builder.int_of(1)))),
            builder.let("common_prefix", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                argument(builder, "first_path"),
                "first_key",
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("same"), "value"), builder.int_of(1)),
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("index"), "value"),
                                builder.field(builder.use("second_count"), "value"),
                            ),
                        ),
                        builder.if_else(
                            builder.equal(
                                builder.use("first_key"),
                                builder.call_method(
                                    argument(builder, "second_path"),
                                    "get",
                                    builder.field(builder.use("index"), "value"),
                                ),
                            ),
                            builder.push(builder.use("common_prefix"), builder.use("first_key")),
                            builder.module_builder.set(builder.field(builder.use("same"), "value"), builder.int_of(0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("index"), "value")),
                ),
            ),
            builder.return_(builder.use("common_prefix")),
        ),
    )
    function_definition(builder, out, TARGET, "host_path_description", path_type(builder), string_type(builder))
    function_implementation(
        builder,
        out,
        "host_path_description",
        body(
            builder,
            *_path_description(builder, builder.use("arg")),
            builder.return_(builder.field(builder.use("__description"), "text")),
        ),
    )


def _tracker_functions(builder, out):
    """The tracker's host functions over root states, called by the set's borrow methods (`_set_borrow_methods`):
    `host_root_state(binding)`, the state of a root binding (an option of one, the handle's `get`: an option);
    `host_store({xx, loc, setter, binding, state})`, the root binding `binding` replaced through the handle `setter`
    with the same binding holding `state` (`root_interface`'s `retracked`): false where the set is refused (the root
    left its scope meanwhile); `host_stake_of({stakes, id})`, the stake of reservation `id`, an option;
    `host_conflicts({stakes, root, path, kind, loc, excepts, what, via})`, the errors for every live stake (of the root
    with id `root`) other than those in `excepts` (the user's own reservations) and those in `via` (the payload bindings
    the user reaches the root through: it derives from their borrows) that conflicts with a `kind` use of `path` by
    `what`; `host_stake_put({state, path, kind, id, loc, how})`, the state with reservation `id` staking `kind` on
    `path` (a stake it already has there is replaced), registered at `loc` as `how`;
    `host_stake_remove({state, id})`, the state without the stake of reservation `id`;
    `host_path_concatenate({path, extension})`, `path` extended by the keys `extension`."""
    state_type = root_state_type(builder)
    option_binding = builder.call(builder.module_builder.types_option(), binding_type(builder))
    function_definition(
        builder,
        out,
        TARGET,
        "host_root_state",
        option_binding,
        builder.call(builder.module_builder.types_option(), state_type),
    )
    function_implementation(
        builder,
        out,
        "host_root_state",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__root_binding",
                    None,
                    entry("none", builder.option_none(root_state_type(builder))),
                    entry(
                        "some",
                        builder.option_some(
                            root_state_type(builder),
                            lowered_interface_call_no_argument(
                                builder,
                                "root_interface",
                                "tracked",
                                reinterpret(builder, builder.use("__root_binding"), "root_interface"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_store",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("setter", setter_type(builder)),
            entry("binding", binding_type(builder)),
            entry("state", state_type),
        ),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_store",
        body(
            builder,
            builder.return_(
                setter_set(
                    builder,
                    argument(builder, "setter"),
                    borrows.retracked(builder, argument(builder, "binding"), argument(builder, "state")),
                    builder.boolean(False),
                )
            ),
        ),
    )
    stakes_type = builder.list_type(stake_type(builder))
    function_definition(
        builder,
        out,
        TARGET,
        "host_stake_of",
        builder.record(entry("stakes", stakes_type), entry("id", int_type(builder))),
        builder.call(builder.module_builder.types_option(), stake_type(builder)),
    )
    function_implementation(
        builder,
        out,
        "host_stake_of",
        body(
            builder,
            *target_builder.find_in(
                builder,
                argument(builder, "stakes"),
                lambda: stake_type(builder),
                "__stake_of",
                "__stake",
                lambda stake: builder.equal(builder.field(stake, "id"), argument(builder, "id")),
            ),
            builder.return_(builder.field(builder.use("__stake_of"), "found")),
        ),
    )
    stake = builder.use("__stake")
    path = argument(builder, "path")
    kind = argument(builder, "kind")
    function_definition(
        builder,
        out,
        TARGET,
        "host_conflicts",
        builder.record(
            entry("stakes", stakes_type),
            entry("root", int_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("loc", builder.types_loc()),
            entry("excepts", builder.list_type(int_type(builder))),
            entry("what", string_type(builder)),
            entry("via", builder.list_type(int_type(builder))),
        ),
        target_builder.errors_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_conflicts",
        body(
            builder,
            target_builder.gather_let(builder, "__conflicts"),
            builder.foreach(
                argument(builder, "stakes"),
                "__stake",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.not_(
                            or_bool(
                                builder,
                                target_builder.any_of(
                                    builder,
                                    argument(builder, "excepts"),
                                    "__excepted",
                                    builder.equal(builder.use("__excepted"), builder.field(stake, "id")),
                                    "__excepted_list",
                                ),
                                target_builder.any_of(
                                    builder,
                                    argument(builder, "via"),
                                    "__via",
                                    builder.equal(builder.use("__via"), builder.field(stake, "id")),
                                    "__via_list",
                                ),
                            )
                        ),
                        and_bool(
                            builder,
                            host_call_record(
                                builder,
                                "host_related",
                                entry("first_path", builder.field(stake, "path")),
                                entry("second_path", path),
                            ),
                            or_bool(
                                builder,
                                borrows.is_mutable(builder, kind),
                                borrows.is_mutable(builder, builder.field(stake, "kind")),
                            ),
                        ),
                    ),
                    builder.sequence(
                        _error_add(
                            builder,
                            "__conflicts",
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("borrow: "),
                                host_call(builder, "host_path_description", path),
                                builder.string(" used "),
                                _kind_description(builder, kind),
                                builder.string(" while "),
                                host_call(builder, "host_path_description", builder.field(stake, "path")),
                                builder.string(" is borrowed "),
                                _kind_description(builder, builder.field(stake, "kind")),
                                builder.string(" (by "),
                                argument(builder, "what"),
                                builder.string(", root "),
                                to_string(builder, argument(builder, "root")),
                                builder.string(")"),
                            ),
                        ),
                        _error_add(
                            builder,
                            "__conflicts",
                            builder.field(stake, "loc"),
                            builder.concatenate(
                                builder.string("borrow: "),
                                host_call(builder, "host_path_description", builder.field(stake, "path")),
                                builder.string(" is borrowed here ("),
                                builder.field(stake, "how"),
                                builder.string(" id "),
                                to_string(builder, builder.field(stake, "id")),
                                builder.string("), still live at the conflicting use"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__conflicts")),
        ),
    )

    def kept_stakes(new_stakes):
        """Statements binding `new_stakes` to the stakes of `arg.state` other than reservation `arg.id`'s."""
        return [
            builder.let(new_stakes, builder.list_new(stake_type(builder))),
            builder.foreach(
                builder.field(argument(builder, "state"), "stakes"),
                "__kept_stake",
                builder.if_only(
                    builder.not_(
                        builder.equal(builder.field(builder.use("__kept_stake"), "id"), argument(builder, "id"))
                    ),
                    builder.push(builder.use(new_stakes), builder.use("__kept_stake")),
                ),
            ),
        ]

    function_definition(
        builder,
        out,
        TARGET,
        "host_stake_put",
        builder.record(
            entry("state", state_type),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("id", int_type(builder)),
            entry("loc", builder.types_loc()),
            entry("how", string_type(builder)),
        ),
        state_type,
    )
    function_implementation(
        builder,
        out,
        "host_stake_put",
        body(
            builder,
            *kept_stakes("__new_stakes"),
            builder.push(
                builder.use("__new_stakes"),
                builder.record(
                    entry("id", argument(builder, "id")),
                    entry("kind", argument(builder, "kind")),
                    entry("path", argument(builder, "path")),
                    entry("loc", argument(builder, "loc")),
                    entry("how", argument(builder, "how")),
                ),
            ),
            builder.return_(builder.record(entry("stakes", builder.use("__new_stakes")))),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_stake_remove",
        builder.record(entry("state", state_type), entry("id", int_type(builder))),
        state_type,
    )
    function_implementation(
        builder,
        out,
        "host_stake_remove",
        body(
            builder,
            *kept_stakes("__remaining"),
            builder.return_(builder.record(entry("stakes", builder.use("__remaining")))),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_path_concatenate",
        builder.record(entry("path", path_type(builder)), entry("extension", path_type(builder))),
        path_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_path_concatenate",
        body(
            builder,
            builder.let("__concatenated", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                argument(builder, "path"),
                "__path_key",
                builder.push(builder.use("__concatenated"), builder.use("__path_key")),
            ),
            builder.foreach(
                argument(builder, "extension"),
                "__extension_key",
                builder.push(builder.use("__concatenated"), builder.use("__extension_key")),
            ),
            builder.return_(builder.use("__concatenated")),
        ),
    )


def _set_borrow_methods(builder, out):
    """The borrow tracker methods of the set (see the module doc). A root binding (`root_interface`) owns its state: the
    list of live stakes on it (`root_state_type`, a value), each a reservation id with the kind and path it holds. A
    method is given the root as a `root_reference_type` (its id and the handle leading to the binding) and resolves the
    binding and its state in the context it runs in (the current fork's), so a check sees the branch's state; a
    registration or release makes the new state and replaces the binding through the handle with one holding it
    (`retracked`), so it lands in that fork and nowhere else. A root the handle no longer leads to (the binding left its
    scope, or is being dropped itself) refuses every check and registration and makes every release a no-op (the stakes
    left with the root). `activations` are the receivers of calls mutating them that await their mutable borrow at the
    call (`activate`)."""
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())

    def ok_zero():
        return builder.module_builder.return_to(
            "method", builder.eresult_ok(builder.module_builder.types_int_box(), builder.int_of(0))
        )

    def ok(value):
        return builder.module_builder.return_to(
            "method", builder.eresult_ok(builder.module_builder.types_int_box(), value)
        )

    def out_of_scope():
        return builder.module_builder.return_to(
            "method",
            builder.eresult_error(
                builder.module_builder.types_int_box(),
                argument(builder, "loc"),
                builder.string("borrow: the root of this reference is no longer in scope"),
            ),
        )

    def resolve(bind):
        """Statements binding `bind + "_binding"` to the root binding the handle of `arg.root` leads to in the method's
        context (an option) and `bind` to its state (an option, `host_root_state`)."""
        return [
            builder.let(bind + "_binding", target_builder.setter_get(builder, argument(builder, "root", "setter"))),
            builder.let(bind, host_call(builder, "host_root_state", builder.use(bind + "_binding"))),
        ]

    def resolved(bind):
        """Statements binding `bind` to the state of `arg.root` and `bind + "_root"` to the root binding itself,
        leaving (label `method`) with the error when the root is out of scope."""
        return [
            *resolve(bind + "_option"),
            builder.if_only(builder.not_(builder.field(builder.use(bind + "_option"), "is_some")), out_of_scope()),
            builder.let(bind, builder.field(builder.use(bind + "_option"), "value")),
            builder.let(bind + "_root", builder.field(builder.use(bind + "_option_binding"), "value")),
        ]

    def stored(root_binding, new_state):
        """Expression: the root binding `root_binding` (what the handle of `arg.root` led to, `resolve`) replaced
        through that handle with the same binding holding the state `new_state` (`host_store`)."""
        return host_call_record(
            builder,
            "host_store",
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("setter", argument(builder, "root", "setter")),
            entry("binding", root_binding),
            entry("state", new_state),
        )

    def store(bind, new_state):
        """Statements replacing the root binding `bind + "_root"` (`resolved`) with the same binding holding the state
        `new_state` (`stored`), leaving (label `method`) with the error when the set is refused."""
        return [
            builder.let("__stored", stored(builder.use(bind + "_root"), new_state)),
            builder.if_only(builder.not_(builder.use("__stored")), out_of_scope()),
        ]

    def stakes(state):
        return builder.field(builder.use(state), "stakes")

    def stake_of(stake_list, id_, bind):
        """Statements binding `bind` to the stake of reservation `id_` in `stake_list`, an option (`host_stake_of`)."""
        return [
            builder.let(
                bind,
                host_call_record(builder, "host_stake_of", entry("stakes", stake_list), entry("id", id_)),
            )
        ]

    def conflict_check(state, root, path, kind, location, excepts, what, via):
        """Statements leaving the method (label `method`) with the errors of `host_conflicts` over the state `state`
        (of the root with id `root`), if any."""
        return [
            builder.let(
                "__conflicts",
                host_call_record(
                    builder,
                    "host_conflicts",
                    entry("stakes", stakes(state)),
                    entry("root", root),
                    entry("path", path),
                    entry("kind", kind),
                    entry("loc", location),
                    entry("excepts", excepts),
                    entry("what", what),
                    entry("via", via),
                ),
            ),
            _errors_leave(builder, "__conflicts"),
        ]

    def stake_put(state, path, kind, id_, location, how, into):
        """Statements binding `into` to the state `state` with reservation `id_` staking `kind` on `path`
        (`host_stake_put`), registered at `location` as `how` (a Python string or a string expression)."""
        return [
            builder.let(
                into,
                host_call_record(
                    builder,
                    "host_stake_put",
                    entry("state", builder.use(state)),
                    entry("path", path),
                    entry("kind", kind),
                    entry("id", id_),
                    entry("loc", location),
                    entry("how", builder.string(how) if isinstance(how, str) else how),
                ),
            )
        ]

    def stake_remove(state, id_, into):
        """Statements binding `into` to the state `state` without the stake of reservation `id_`
        (`host_stake_remove`)."""
        return [
            builder.let(
                into,
                host_call_record(builder, "host_stake_remove", entry("state", builder.use(state)), entry("id", id_)),
            )
        ]

    def path_concatenate(path, extension, bind):
        """Statements binding `bind` to the path `path` extended by the keys `extension`."""
        return [
            builder.let(
                bind,
                host_call_record(builder, "host_path_concatenate", entry("path", path), entry("extension", extension)),
            )
        ]

    def xx_loc_fields():
        return [entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())]

    # state_new(()): a fresh root's state, nothing staked.
    method(
        builder,
        out,
        "lifetime_set",
        "state_new",
        builder.tuple(),
        root_state_type(builder),
        builder.record(entry("stakes", builder.list_new(stake_type(builder)))),
    )
    # state_merge({self, others}): the state of a merged root binding: the union of the branches' stakes by id; an id
    # staked in several branches with different paths or kinds (a landing's arrivals narrow their stakes differently)
    # holds the common path prefix, mutably if any branch does. A stake live in one branch and ended in another stays
    # live (the value may still be held on the continuing path: it ends when its holder ends).
    method(
        builder,
        out,
        "lifetime_set",
        "state_merge",
        builder.record(
            entry("self", root_state_type(builder)),
            entry("others", builder.list_type(root_state_type(builder))),
        ),
        root_state_type(builder),
        builder.sequence(
            builder.let("__states", builder.list_new(root_state_type(builder), argument(builder, "self"))),
            builder.foreach(
                argument(builder, "others"),
                "__other_state",
                builder.push(builder.use("__states"), builder.use("__other_state")),
            ),
            builder.let("__merged", builder.record(entry("stakes", builder.list_new(stake_type(builder))))),
            builder.foreach(
                builder.use("__states"),
                "__state",
                builder.foreach(
                    builder.field(builder.use("__state"), "stakes"),
                    "__branch_stake",
                    builder.sequence(
                        *stake_of(
                            builder.field(builder.use("__merged"), "stakes"),
                            builder.field(builder.use("__branch_stake"), "id"),
                            "__found",
                        ),
                        builder.if_else(
                            builder.field(builder.use("__found"), "is_some"),
                            builder.sequence(
                                builder.let("__joined", builder.list_new(stake_type(builder))),
                                builder.foreach(
                                    builder.field(builder.use("__merged"), "stakes"),
                                    "__merged_stake",
                                    builder.if_else(
                                        builder.equal(
                                            builder.field(builder.use("__merged_stake"), "id"),
                                            builder.field(builder.use("__branch_stake"), "id"),
                                        ),
                                        builder.push(
                                            builder.use("__joined"),
                                            builder.record(
                                                entry("id", builder.field(builder.use("__merged_stake"), "id")),
                                                entry(
                                                    "kind",
                                                    builder.if_else(
                                                        borrows.is_mutable(
                                                            builder,
                                                            builder.field(builder.use("__merged_stake"), "kind"),
                                                        ),
                                                        builder.field(builder.use("__merged_stake"), "kind"),
                                                        builder.field(builder.use("__branch_stake"), "kind"),
                                                    ),
                                                ),
                                                entry(
                                                    "path",
                                                    host_call_record(
                                                        builder,
                                                        "host_common_path",
                                                        entry(
                                                            "first_path",
                                                            builder.field(builder.use("__merged_stake"), "path"),
                                                        ),
                                                        entry(
                                                            "second_path",
                                                            builder.field(builder.use("__branch_stake"), "path"),
                                                        ),
                                                    ),
                                                ),
                                                entry("loc", builder.field(builder.use("__merged_stake"), "loc")),
                                                entry("how", builder.field(builder.use("__merged_stake"), "how")),
                                            ),
                                        ),
                                        builder.push(builder.use("__joined"), builder.use("__merged_stake")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__merged"), "stakes"), builder.use("__joined")
                                ),
                            ),
                            builder.push(
                                builder.field(builder.use("__merged"), "stakes"), builder.use("__branch_stake")
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.record(entry("stakes", builder.field(builder.use("__merged"), "stakes")))),
        ),
    )
    # borrow({xx, loc, root, path, kind, id, via}): binding `id` borrows `path` of `root` with `kind`, through the
    # payload bindings `via` (their borrows do not conflict with it).
    method(
        builder,
        out,
        "lifetime_set",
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
            "method",
            builder.sequence(
                *resolved("root_state"),
                *conflict_check(
                    "root_state",
                    argument(builder, "root", "id"),
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.list_new(int_type(builder)),
                    builder.string_constant("borrow"),
                    argument(builder, "via"),
                ),
                *stake_put(
                    "root_state",
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    "bound",
                    "root_state_new",
                ),
                *store("root_state", builder.use("root_state_new")),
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
        "lifetime_set",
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
            "method",
            builder.sequence(
                *resolved("root_state"),
                builder.let("excepted", builder.list_new(int_type(builder))),
                builder.if_only(
                    builder.field(argument(builder, "except"), "is_some"),
                    builder.push(builder.use("excepted"), builder.field(argument(builder, "except"), "value")),
                ),
                *conflict_check(
                    "root_state",
                    argument(builder, "root", "id"),
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.use("excepted"),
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
        "lifetime_set",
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
            "method",
            builder.sequence(
                *resolved("root_state"),
                *stake_put(
                    "root_state",
                    argument(builder, "path"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    "reserved",
                    "root_state_new",
                ),
                *store("root_state", builder.use("root_state_new")),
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
        "lifetime_set",
        "derive",
        builder.record(
            *xx_loc_fields(),
            entry("root", root_reference_type(builder)),
            entry("from", borrows.optional_int_type(builder)),
            entry("id", int_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrows.borrow_kind_type(builder)),
            entry("extension", path_type(builder)),
            entry("how", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "method",
            builder.sequence(
                *resolved("root_state"),
                builder.let("derived_path", builder.record(entry("value", argument(builder, "path")))),
                builder.if_only(
                    builder.field(argument(builder, "from"), "is_some"),
                    builder.sequence(
                        *stake_of(
                            stakes("root_state"), builder.field(argument(builder, "from"), "value"), "__from_stake"
                        ),
                        builder.if_only(
                            builder.field(builder.use("__from_stake"), "is_some"),
                            builder.sequence(
                                *path_concatenate(
                                    builder.field(builder.use("__from_stake"), "value", "path"),
                                    argument(builder, "extension"),
                                    "extended_path",
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("derived_path"), "value"),
                                    host_call_record(
                                        builder,
                                        "host_common_path",
                                        entry("first_path", builder.use("extended_path")),
                                        entry("second_path", argument(builder, "path")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                *stake_put(
                    "root_state",
                    builder.field(builder.use("derived_path"), "value"),
                    argument(builder, "kind"),
                    argument(builder, "id"),
                    argument(builder, "loc"),
                    argument(builder, "how"),
                    "root_state_new",
                ),
                *store("root_state", builder.use("root_state_new")),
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
        "lifetime_set",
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
            "method",
            builder.sequence(
                *resolved("root_state"),
                builder.let("excepted", builder.list_new(int_type(builder), argument(builder, "to"))),
                builder.let("borrow_path", builder.record(entry("value", argument(builder, "path")))),
                builder.if_only(
                    builder.field(argument(builder, "from"), "is_some"),
                    builder.sequence(
                        builder.push(builder.use("excepted"), builder.field(argument(builder, "from"), "value")),
                        *stake_of(
                            stakes("root_state"), builder.field(argument(builder, "from"), "value"), "__held_stake"
                        ),
                        builder.if_only(
                            builder.field(builder.use("__held_stake"), "is_some"),
                            builder.module_builder.set(
                                builder.field(builder.use("borrow_path"), "value"),
                                builder.field(builder.use("__held_stake"), "value", "path"),
                            ),
                        ),
                    ),
                ),
                *conflict_check(
                    "root_state",
                    argument(builder, "root", "id"),
                    builder.field(builder.use("borrow_path"), "value"),
                    argument(builder, "kind"),
                    argument(builder, "loc"),
                    builder.use("excepted"),
                    argument(builder, "how"),
                    argument(builder, "via"),
                ),
                *stake_put(
                    "root_state",
                    builder.field(builder.use("borrow_path"), "value"),
                    argument(builder, "kind"),
                    argument(builder, "to"),
                    argument(builder, "loc"),
                    argument(builder, "how"),
                    "root_state_new",
                ),
                *store("root_state", builder.use("root_state_new")),
                ok_zero(),
            ),
        ),
    )
    # activate({loc, root, path, id}): the receiver of a call that mutates it, held shared under reservation `id`
    # while the call's arguments are evaluated and converted, awaits its promotion to a mutable borrow at the call
    # (two-phase, as in Rust): an argument holding a borrow of its place for the call is refused (`activation_check`,
    # run by the arguments' `argument_hold`) until `deactivate` ends the wait; borrows ended by the conversion (an
    # element copied into a value argument) are not seen. `root` is the root's id: an activation is call-duration state,
    # not a branch's.
    method(
        builder,
        out,
        "lifetime_set",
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
        "lifetime_set",
        "deactivate",
        builder.record(entry("id", int_type(builder))),
        int_type(builder),
        builder.sequence(
            builder.let("remaining_activations", builder.list_new(_activation_type(builder))),
            builder.foreach(
                inner_field(builder, "activations"),
                "activation",
                builder.if_only(
                    builder.not_(
                        builder.equal(builder.field(builder.use("activation"), "id"), argument(builder, "id"))
                    ),
                    builder.push(builder.use("remaining_activations"), builder.use("activation")),
                ),
            ),
            builder.module_builder.set(inner_field(builder, "activations"), builder.use("remaining_activations")),
            builder.return_(builder.int_of(0)),
        ),
    )
    # activation_check({loc, root, path, id}): a call's argument holding a borrow (reservation `id`) of `path` of
    # `root` for the call is refused while a receiver at a related path of the root awaits a mutable activation
    # (other than under `id` itself).
    method(
        builder,
        out,
        "lifetime_set",
        "activation_check",
        builder.record(
            entry("loc", builder.types_loc()),
            entry("root", int_type(builder)),
            entry("path", path_type(builder)),
            entry("id", int_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "method",
            builder.sequence(
                target_builder.gather_let(builder, "__activation_errors"),
                builder.foreach(
                    inner_field(builder, "activations"),
                    "activation",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("activation"), "root"), argument(builder, "root")),
                            and_bool(
                                builder,
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("activation"), "id"), argument(builder, "id")
                                    )
                                ),
                                host_call_record(
                                    builder,
                                    "host_related",
                                    entry("first_path", builder.field(builder.use("activation"), "path")),
                                    entry("second_path", argument(builder, "path")),
                                ),
                            ),
                        ),
                        builder.sequence(
                            _error_add(
                                builder,
                                "__activation_errors",
                                argument(builder, "loc"),
                                builder.concatenate(
                                    builder.string("borrow: "),
                                    host_call(builder, "host_path_description", argument(builder, "path")),
                                    builder.string(" held by an argument while "),
                                    host_call(
                                        builder,
                                        "host_path_description",
                                        builder.field(builder.use("activation"), "path"),
                                    ),
                                    builder.string(" is the receiver of a call mutating it (root "),
                                    to_string(builder, argument(builder, "root")),
                                    builder.string(")"),
                                ),
                            ),
                            _error_add(
                                builder,
                                "__activation_errors",
                                builder.field(builder.use("activation"), "loc"),
                                builder.concatenate(
                                    builder.string("borrow: the receiver is borrowed mutably here, at the call (id "),
                                    to_string(builder, builder.field(builder.use("activation"), "id")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__activation_errors"),
                ok_zero(),
            ),
        ),
    )
    # unborrow({xx, loc, root, id}): the stake of reservation `id` on `root` ends (a borrow binding drops, a loan
    # ends, a reservation is consumed); nothing when the root is out of scope (its death ended everything it held; a
    # root leaving its scope between the handle's get and its set is the same).
    method(
        builder,
        out,
        "lifetime_set",
        "unborrow",
        builder.record(*xx_loc_fields(), entry("root", root_reference_type(builder)), entry("id", int_type(builder))),
        int_type(builder),
        builder.sequence(
            *resolve("__root_state_option"),
            builder.if_only(
                builder.field(builder.use("__root_state_option"), "is_some"),
                builder.sequence(
                    builder.let("root_state", builder.field(builder.use("__root_state_option"), "value")),
                    *stake_remove("root_state", argument(builder, "id"), "root_state_new"),
                    builder.let(
                        "__stored",
                        stored(
                            builder.field(builder.use("__root_state_option_binding"), "value"),
                            builder.use("root_state_new"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.int_of(0)),
        ),
    )
    # unstake({state, ids}): the state `state` without the stakes of the reservations `ids`: a binding ending the
    # stakes on itself during its own drop or move (the borrows of itself its levels hold), when its handle no longer
    # leads to it (it passes its own state and keeps the result).
    method(
        builder,
        out,
        "lifetime_set",
        "unstake",
        builder.record(entry("state", root_state_type(builder)), entry("ids", builder.list_type(int_type(builder)))),
        root_state_type(builder),
        builder.sequence(
            builder.let("__remaining", builder.list_new(stake_type(builder))),
            builder.foreach(
                builder.field(argument(builder, "state"), "stakes"),
                "__remaining_stake",
                builder.if_only(
                    builder.not_(
                        target_builder.any_of(
                            builder,
                            argument(builder, "ids"),
                            "__ended_id",
                            builder.equal(
                                builder.use("__ended_id"), builder.field(builder.use("__remaining_stake"), "id")
                            ),
                            "__ended",
                        )
                    ),
                    builder.push(builder.use("__remaining"), builder.use("__remaining_stake")),
                ),
            ),
            builder.return_(builder.record(entry("stakes", builder.use("__remaining")))),
        ),
    )
    # root_drop({loc, state, what}): a root binding whose state is `state` is dropped, moved or reassigned (`what`):
    # refused while any borrow of it is live (the dropping binding passes its own state: its handle no longer leads
    # to it).
    method(
        builder,
        out,
        "lifetime_set",
        "root_drop",
        builder.record(
            entry("loc", builder.types_loc()),
            entry("state", root_state_type(builder)),
            entry("what", string_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "method",
            builder.sequence(
                target_builder.gather_let(builder, "__root_drop_errors"),
                builder.foreach(
                    builder.field(argument(builder, "state"), "stakes"),
                    "stake",
                    builder.sequence(
                        _error_add(
                            builder,
                            "__root_drop_errors",
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("borrow: the value is "),
                                argument(builder, "what"),
                                builder.string(" while "),
                                host_call(
                                    builder, "host_path_description", builder.field(builder.use("stake"), "path")
                                ),
                                builder.string(" is borrowed "),
                                _kind_description(builder, builder.field(builder.use("stake"), "kind")),
                            ),
                        ),
                        _error_add(
                            builder,
                            "__root_drop_errors",
                            builder.field(builder.use("stake"), "loc"),
                            builder.concatenate(
                                builder.string("borrow: "),
                                host_call(
                                    builder, "host_path_description", builder.field(builder.use("stake"), "path")
                                ),
                                builder.string(" is borrowed here ("),
                                builder.field(builder.use("stake"), "how"),
                                builder.string("), outliving the value"),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__root_drop_errors"),
                ok_zero(),
            ),
        ),
    )


def _set_object(builder, out):
    """The set object: its identity (`id`: a binding's level is in exactly one set; the set's types compare by
    it), a name, the level count, the id counter and the pending activations. A set keeps no table of its bindings:
    a root binding holds its own tracker state (`root_interface`), a level-holding binding its own levels
    (`holder_interface`), and a release scans the live scope."""
    for field_name, field_type in [
        ("id", unique_type(builder)),
        ("name", string_type(builder)),
        ("count", int_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("lifetime_set"),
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
        "lifetime_set",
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
    # values' `binding_parts`, are bindings of that scope too) holding a higher level of this set (`holder_interface`)
    # is a lifetime violation (a shorter-lived reference could still point at the owner).
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())
    method(
        builder,
        out,
        "lifetime_set",
        "release",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("level", int_type(builder)),
        ),
        eresult_int,
        builder.module_builder.labeled(
            "method",
            builder.sequence(
                target_builder.gather_let(builder, "__release_errors"),
                # the scope's bindings, each composite's parts appended as it is reached (a worklist: parts nest)
                builder.let("__worklist", builder.list_new(builder.module_builder.eval_binding())),
                builder.foreach(
                    builder.call(builder.eval_builtin("scope_bindings"), argument(builder, "xx")),
                    "__scope_binding",
                    builder.push(builder.use("__worklist"), builder.use("__scope_binding")),
                ),
                builder.let("__worklist_index", builder.record(entry("value", builder.int_of(0)))),
                builder.module_builder.labeled(
                    "__worklist_walk",
                    builder.module_builder.loop(
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("__worklist_index"), "value"),
                                        builder.field(builder.use("__worklist"), "len"),
                                    )
                                ),
                                builder.module_builder.return_label("__worklist_walk"),
                            ),
                            builder.let(
                                "__scope_binding",
                                builder.call_method(
                                    builder.use("__worklist"),
                                    "get",
                                    builder.field(builder.use("__worklist_index"), "value"),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("__worklist_index"), "value")),
                            builder.let(
                                "__parts",
                                target_builder.reinterpret_option(
                                    builder,
                                    builder.use("__scope_binding"),
                                    _binding_parts_interface(builder),
                                    "__parts_value",
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("__parts"), "is_some"),
                                builder.foreach(
                                    interface_call(
                                        builder,
                                        _binding_parts_interface(builder),
                                        "binding_parts",
                                        builder.field(builder.use("__parts"), "value"),
                                        builder.tuple(),
                                    ),
                                    "__part_binding",
                                    builder.push(builder.use("__worklist"), builder.use("__part_binding")),
                                ),
                            ),
                            builder.let(
                                "__holder",
                                target_builder.reinterpret_option(
                                    builder,
                                    builder.use("__scope_binding"),
                                    lowered_object_type(builder, "holder_interface"),
                                    "__holder_value",
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("__holder"), "is_some"),
                                builder.foreach(
                                    lowered_interface_call_no_argument(
                                        builder,
                                        "holder_interface",
                                        "levels",
                                        builder.field(builder.use("__holder"), "value"),
                                    ),
                                    "__held_level",
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            same_set(
                                                builder,
                                                builder.field(builder.use("__held_level"), "set"),
                                                outer(builder),
                                            ),
                                            builder.module_builder.operator_gt(
                                                builder.field(builder.use("__held_level"), "level"),
                                                argument(builder, "level"),
                                            ),
                                        ),
                                        _error_add(
                                            builder,
                                            "__release_errors",
                                            argument(builder, "loc"),
                                            builder.concatenate(
                                                builder.string("lifetime "),
                                                inner_field(builder, "name"),
                                                builder.string(": an owner of level "),
                                                to_string(builder, argument(builder, "level")),
                                                builder.string(" is dropped while a value of level "),
                                                to_string(builder, builder.field(builder.use("__held_level"), "level")),
                                                builder.string(" is still alive"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                _errors_leave(builder, "__release_errors"),
                builder.module_builder.return_to(
                    "method", builder.eresult_ok(builder.module_builder.types_int_box(), builder.int_of(0))
                ),
            ),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_set",
        builder.record(entry("name", string_type(builder)), entry("count", int_type(builder))),
        object_type(builder, "lifetime_set"),
    )
    function_implementation(
        builder,
        out,
        "host_set",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(argument(builder, "count"), builder.int_of(1)),
                builder.module_builder.panic(builder.string("lifetimes.set: count must be at least 1")),
            ),
            builder.return_(
                construct(
                    builder,
                    "lifetime_set",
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
    """The owner type: binds to a level-tracking binding; its reference is `lifetime_owner_reference`."""
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner"),
            object_type(builder, "lifetime_owner_interface"),
            entry("set", inner_field(builder, "set")),
            entry("under", inner_field(builder, "under")),
        )
    )
    self_type(
        builder,
        out,
        "lifetime_owner",
        builder.concatenate(
            builder.string("lifetime owner "), type_description(builder, inner_field(builder, "under"))
        ),
        dispatch(
            builder,
            [
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                drop_aspect_id(builder),
                lower_use(builder, "lifetime_owner_interface_id"),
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
                "value",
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
                    builder, retag_in_method(builder, builder.use("value"), outer(builder), code_value_type(builder))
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lifetime_owner_interface"),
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
        "lifetime_owner",
        "lifetimes",
        inner_field(builder, "under"),
        lambda inner, result_type, initial: _owner_binding(
            builder,
            inner,
            outer(builder),
            builder.option_none(int_type(builder)),
            inner_field(builder, "set"),
            builder.call_method(borrows.tracker(builder), "state_new", builder.tuple()),
            builder.call_method(borrows.tracker(builder), "next_id", builder.tuple()),
        ),
    )
    # An owner value outside a binding carries no level: dropping it drops the `under` value.
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner"),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "value",
                        retag_in_method(
                            builder, argument(builder, "cv"), inner_field(builder, "under"), code_type(builder)
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            record_xx_loc(builder, entry("cv", builder.use("value"))),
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
        return inner_field(builder, "tracker_id")

    def state():
        return inner_field(builder, "state")

    def levels(level):
        """The levels (`holder_interface`) of an owner binding whose level is `level` (an option): one in its set, or
        none."""
        return builder.if_else(
            builder.field(level, "is_some"),
            builder.list_new(
                level_held_type(builder),
                builder.record(entry("set", set_()), entry("level", builder.field(level, "value"))),
            ),
            builder.list_new(level_held_type(builder)),
        )

    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_binding"),
            object_type(builder, "root_interface"),
            entry("tracked", state()),
            entry(
                "retracked",
                _owner_binding(
                    builder,
                    inner_field(builder, "inner"),
                    inner_field(builder, "owner_type"),
                    inner_field(builder, "level"),
                    set_(),
                    builder.use("arg"),
                    tracker_id(),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_binding"),
            object_type(builder, "holder_interface"),
            entry("levels", levels(inner_field(builder, "level"))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_binding"),
            binding_type(builder),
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
                                    "lifetime_owner_setter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("owner_type", inner_field(builder, "owner_type")),
                                    entry("level", inner_field(builder, "level")),
                                    entry("set", inner_field(builder, "set")),
                                    entry("tracker_id", tracker_id()),
                                ),
                                argument(builder, "code"),
                            ),
                            construct(
                                builder,
                                "lifetime_owner_reference",
                                entry("owner_type", inner_field(builder, "owner_type")),
                                entry("inner", inner_field(builder, "inner")),
                                entry("setter", argument(builder, "setter")),
                                entry("level", inner_field(builder, "level")),
                                entry("set", inner_field(builder, "set")),
                                entry("tracker_id", tracker_id()),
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
                    target_builder.gather_let(builder, "__drop_errors"),
                    builder.if_only(
                        builder.field(inner_field(builder, "level"), "is_some"),
                        builder.module_builder.labeled(
                            "__drop_level_release",
                            builder.sequence(
                                builder.let(
                                    "__released",
                                    target_builder.unwrap_or(
                                        builder,
                                        _release_eresult(
                                            builder, set_(), builder.field(inner_field(builder, "level"), "value")
                                        ),
                                        target_builder.fail_collect(
                                            builder,
                                            "__drop_errors",
                                            builder.module_builder.return_label("__drop_level_release"),
                                        ),
                                    ),
                                )
                            ),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__drop_root_drop",
                        builder.sequence(
                            builder.let(
                                "__root_dropped",
                                target_builder.unwrap_or(
                                    builder,
                                    borrows.root_drop_eresult(
                                        builder,
                                        state(),
                                        builder.concatenate(
                                            builder.string("dropped ("),
                                            type_description(builder, inner_field(builder, "owner_type")),
                                            builder.string(")"),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__drop_errors",
                                        builder.module_builder.return_label("__drop_root_drop"),
                                    ),
                                ),
                            )
                        ),
                    ),
                    target_builder.part_option(
                        builder,
                        "__drop_errors",
                        "inner_drop",
                        code_type(builder),
                        lambda fail: [
                            builder.let(
                                "inner_drop",
                                target_builder.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        binding_type(builder),
                                        "drop",
                                        inner_field(builder, "inner"),
                                        record_xx_loc(builder),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    target_builder.fail_gathered(
                        builder, "__drop_errors", borrows.fail_result(builder, code_type(builder))
                    ),
                    target_builder.part_value(builder, "inner_drop"),
                    builder.return_(builder.eresult_ok(code_type(builder), builder.use("inner_drop"))),
                ),
            ),
            entry(
                "fork",
                _owner_binding(
                    builder,
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "owner_type"),
                    inner_field(builder, "level"),
                    set_(),
                    state(),
                    tracker_id(),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    # the branches' levels and the inner merge are independent: the errors of both (the first
                    # disagreement of the levels) are the merge's
                    target_builder.gather_let(builder, "__merge_errors"),
                    borrows.branch_check(
                        builder,
                        "__merge_errors",
                        argument(builder, "others"),
                        "lifetime_owner_binding",
                        lambda other: builder.not_(
                            _level_equal(
                                builder,
                                builder.call_method(other, "level", builder.tuple()),
                                inner_field(builder, "level"),
                            )
                        ),
                        "lifetime level assigned differently across branches",
                    ),
                    *borrows.inners_let(builder, argument(builder, "others"), "lifetime_owner_binding"),
                    *borrows.states_merge(
                        builder, state(), argument(builder, "others"), "lifetime_owner_binding", "merged_state"
                    ),
                    borrows.inner_merge(builder, "__merge_errors"),
                    target_builder.fail_gathered(
                        builder, "__merge_errors", borrows.fail_result(builder, binding_type(builder))
                    ),
                    target_builder.part_value(builder, "merged"),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            _owner_binding(
                                builder,
                                builder.use("merged"),
                                inner_field(builder, "owner_type"),
                                inner_field(builder, "level"),
                                set_(),
                                builder.use("merged_state"),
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
            builder.use("lifetime_owner_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "lifetime_owner_binding")),
            # the binding as it is now keeps its level (assigned since the reference was taken) and its tracker state
            # (the current fork's)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "lifetime_owner_binding",
                    lambda current: _owner_binding(
                        builder,
                        argument(builder, "new_binding"),
                        inner_field(builder, "owner_type"),
                        builder.call_method(current, "level", builder.tuple()),
                        inner_field(builder, "set"),
                        builder.call_method(current, "state", builder.tuple()),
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
        return _own_under(builder, inner_field(builder, "owner_type"))

    def is_at(destination):
        return _is_level_type_over(builder, destination, _own_set(builder, inner_field(builder, "owner_type")), under())

    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_reference"),
            object_type(builder, "lifetime_owner_reference_interface"),
            entry("owner_type", inner_field(builder, "owner_type")),
            entry("inner", inner_field(builder, "inner")),
            entry("setter", inner_field(builder, "setter")),
            entry("level", inner_field(builder, "level")),
            entry("set", inner_field(builder, "set")),
            entry("tracker_id", inner_field(builder, "tracker_id")),
        )
    )
    self_type(
        builder,
        out,
        "lifetime_owner_reference",
        builder.concatenate(
            builder.string("reference to "), type_description(builder, inner_field(builder, "owner_type"))
        ),
        dispatch(
            builder,
            [
                aspect_id(builder, "field"),
                aspect_id(builder, "set"),
                drop_aspect_id(builder),
                aspect_id(builder, "bind"),
                lower_use(builder, "lifetime_owner_reference_interface_id"),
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
                    builder.let("level", _at_level(builder, argument(builder, "dest_type"))),
                    # the owner binding as it is now (the reference's handle leads to it in this context): its level
                    # and its tracker state are the binding's, not the reference's
                    builder.let(
                        "__owner",
                        builder.match_of(
                            target_builder.setter_get(builder, inner_field(builder, "setter")),
                            "__owner_found",
                            None,
                            entry(
                                "none",
                                return_method(
                                    builder,
                                    error_code_value(
                                        builder,
                                        loc(builder),
                                        "lifetime: the owner binding of this reference is no longer in scope",
                                    ),
                                ),
                            ),
                            entry("some", reinterpret(builder, builder.use("__owner_found"), "lifetime_owner_binding")),
                        ),
                    ),
                    builder.let("__owner_level", builder.call_method(builder.use("__owner"), "level", builder.tuple())),
                    builder.if_only(
                        builder.if_else(
                            builder.field(builder.use("__owner_level"), "is_some"),
                            builder.not_(
                                builder.equal(
                                    builder.field(builder.use("__owner_level"), "value"), builder.use("level")
                                )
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
                                    to_string(builder, builder.field(builder.use("__owner_level"), "value")),
                                    builder.string(", it cannot also be level "),
                                    to_string(builder, builder.use("level")),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__owner_level"), "is_some")),
                        builder.sequence(
                            builder.let(
                                "__set_result",
                                setter_set(
                                    builder,
                                    inner_field(builder, "setter"),
                                    _owner_binding(
                                        builder,
                                        builder.call_method(builder.use("__owner"), "inner", builder.tuple()),
                                        inner_field(builder, "owner_type"),
                                        builder.option_some(int_type(builder), builder.use("level")),
                                        inner_field(builder, "set"),
                                        builder.call_method(builder.use("__owner"), "state", builder.tuple()),
                                        inner_field(builder, "tracker_id"),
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
                                borrows.borrow_kind(builder, False),
                                _level_type_of(
                                    builder,
                                    _at_set(builder, argument(builder, "dest_type")),
                                    builder.use("level"),
                                    under(),
                                    borrows.level_view(
                                        builder,
                                        under(),
                                        builder.option_none(eval_type(builder)),
                                        borrows.root_reference(
                                            builder, inner_field(builder, "tracker_id"), inner_field(builder, "setter")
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
            builder.let("value", retag_in_method(builder, argument(builder, "cv"), under(), code_value_type(builder))),
            builder.if_only(
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, builder.use("value"))),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "cast_to",
                    under(),
                    record_xx_loc(
                        builder, entry("cv", builder.use("value")), entry("dest_type", argument(builder, "dest_type"))
                    ),
                )
            ),
        ),
        # equal to another lifetime reference over the same under
        and_bool(
            builder,
            has_aspect(builder, xx(builder), argument(builder, "other"), "lifetime_owner_reference_interface"),
            is_equal(
                builder,
                xx(builder),
                under(),
                _own_under(
                    builder,
                    aspect_call(
                        builder,
                        xx(builder),
                        argument(builder, "other"),
                        "lifetime_owner_reference_interface",
                        "owner_type",
                    ),
                ),
            ),
        ),
    )
    borrows.delegate_field(
        builder,
        out,
        "lifetime_owner_reference",
        under,
        "lifetime reference: the value has no fields",
    )
    # Assigning an owner: refused while the binding is borrowed (a level reference derived from it is alive); the
    # value (an owner value or one of the under, which converts to the owner type) is assigned as the under. The
    # binding is read as it is now, not as the reference was loaded. Its level stays: what has it is the binding.
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_reference"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "__current",
                        builder.match_of(
                            target_builder.setter_get(builder, inner_field(builder, "setter")),
                            "__current_binding",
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
                            entry(
                                "some", reinterpret(builder, builder.use("__current_binding"), "lifetime_owner_binding")
                            ),
                        ),
                    ),
                    # the drop check, the under's set and the value are independent: the errors of all of them are
                    # the assignment's
                    target_builder.gather_let(builder, "__set_errors"),
                    builder.module_builder.labeled(
                        "__set_root_drop",
                        builder.sequence(
                            builder.let(
                                "__root_dropped",
                                target_builder.unwrap_or(
                                    builder,
                                    borrows.root_drop_eresult(
                                        builder,
                                        builder.call_method(builder.use("__current"), "state", builder.tuple()),
                                        "reassigned",
                                    ),
                                    target_builder.fail_collect(
                                        builder, "__set_errors", builder.module_builder.return_label("__set_root_drop")
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.let(
                        "under_set",
                        target_builder.aspect_lookup(
                            builder, xx(builder), under(), builder.module_builder.eval_aspect_set()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("under_set"), "is_some")),
                        target_builder.fail_collect(builder, "__set_errors", builder.sequence())(
                            "lifetime owner: the value is not assignable"
                        ),
                    ),
                    target_builder.part_option(
                        builder,
                        "__set_errors",
                        "new_value",
                        code_value_type(builder),
                        lambda fail: [
                            builder.if_only(
                                builder.not_(code_value_has_value(builder, argument(builder, "value"))),
                                fail("assigned expression has no value"),
                            ),
                            builder.let(
                                "owner_value",
                                target_builder.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        inner_field(builder, "owner_type"),
                                        argument(builder, "value"),
                                    ),
                                    fail,
                                ),
                            ),
                            builder.let(
                                "new_value",
                                target_builder.unwrap_or(
                                    builder,
                                    as_eresult(
                                        builder,
                                        retag(builder, builder.use("owner_value"), under()),
                                        code_value_type(builder),
                                    ),
                                    fail,
                                ),
                            ),
                        ],
                    ),
                    target_builder.fail_gathered(builder, "__set_errors", target_builder.fail_return(builder)),
                    target_builder.part_value(builder, "new_value"),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            builder.field(builder.use("under_set"), "value"),
                            record_xx_loc(
                                builder,
                                entry(
                                    "target",
                                    retag_in_method(
                                        builder, argument(builder, "target"), under(), code_value_type(builder)
                                    ),
                                ),
                                entry("value", builder.use("new_value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("lifetime_owner_reference"),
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
            builder.use("lifetime_owner_reference"),
            builder.use("drop_aspect"),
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
        return _is_level_type_over(builder, type_, inner_field(builder, "set"), under())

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
            builder.use("level_type"),
            object_type(builder, "level_type_interface"),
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
                target_builder.any_of(
                    builder,
                    argument(builder, "others"),
                    "__join_arrival",
                    builder.not_(same_level_type(builder.use("__join_arrival"))),
                    "__join_arrival_list",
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
            builder.let("__join_views", builder.list_new(eval_type(builder))),
            builder.foreach(
                argument(builder, "others"),
                "__join_arrival_type",
                builder.push(builder.use("__join_views"), _at_view(builder, builder.use("__join_arrival_type"))),
            ),
            builder.let(
                "__join_view",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_type(),
                        "merge",
                        view(),
                        record_xx_loc(builder, entry("others", builder.use("__join_views"))),
                    ),
                    eval_type(builder),
                ),
            ),
            builder.let("__join_level", builder.record(entry("value", inner_field(builder, "level")))),
            builder.foreach(
                argument(builder, "others"),
                "__join_level_arrival",
                builder.if_only(
                    builder.module_builder.operator_gt(
                        _at_level(builder, builder.use("__join_level_arrival")),
                        builder.field(builder.use("__join_level"), "value"),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__join_level"), "value"),
                        _at_level(builder, builder.use("__join_level_arrival")),
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    eval_type(builder),
                    _level_type_of(
                        builder,
                        inner_field(builder, "set"),
                        builder.field(builder.use("__join_level"), "value"),
                        under(),
                        builder.use("__join_view"),
                    ),
                )
            ),
        )

    self_type(
        builder,
        out,
        "level_type",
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
                lower_use(builder, "level_type_interface_id"),
                builder.lower(builder.field(builder.use("values"), "under_aspect_id")),
                *target_builder.thread_ids(builder),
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
                            ("leaves_aspect_id", "leaves_aspect"),
                            ("escape_aspect_id", "escape_aspect"),
                            ("argument_aspect_id", "argument_aspect"),
                            ("carry_aspect_id", "carry_aspect"),
                            ("plain_aspect_id", "plain_aspect"),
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
                                borrows.ref_type(builder, under(), borrows.borrow_kind(builder, False)),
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
                        "view_result",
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
                                builder.use("view_result"),
                                _level_type_with_view(
                                    builder,
                                    argument(builder, "dest_type"),
                                    code_value_value_type(builder, builder.use("view_result")),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "level_type_interface"),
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
        "level_type",
        lambda: inner_field(builder, "view"),
        "lifetime reference: the value has no fields",
    )
    # what the reference reads as where nothing fixes a type for it (values.atz's `under_aspect`)
    out.append(
        builder.implement_interface(
            builder.use("level_type"), builder.field(builder.use("values"), "under_aspect"), entry("under", under())
        )
    )
    # The thread aspects (values.atz): a level reference is a shared reference into a function's lifetime set, so it
    # never detaches, and it moves to or is shared between threads when its under may be shared.
    out.append(
        builder.implement_interface(
            builder.use("level_type"),
            values_interface_module("detach_interface"),
            entry(
                "detach",
                target_builder.thread_no(
                    builder,
                    outer(builder),
                    builder.concatenate(
                        builder.string("a level "),
                        to_string(builder, inner_field(builder, "level")),
                        builder.string(" reference of a lifetime set of the function: it may not outlive the function"),
                    ),
                ),
            ),
        )
    )
    for name in ["send", "sync"]:
        out.append(
            builder.implement_interface(
                builder.use("level_type"),
                values_interface_module(name + "_interface"),
                entry(
                    name,
                    builder.call(
                        builder.lower(builder.field(builder.use("values"), "sync_check")),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", under())),
                    ),
                ),
            )
        )
    # bound or a parameter: the view's binding (a borrow binding: the pointer, registered with the root the view
    # borrows), live at this level until the binding drops
    borrows.bind_wrapping(
        builder,
        out,
        "level_type",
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
            builder.use("level_type"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "assigned_value",
                        unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                            code_value_type(builder),
                        ),
                    ),
                    # the converted value is stored (consumed): its view's reservation ends (the view's drop: the
                    # conversion's result carries its own view, which may differ from the place type's), the pointer
                    # is what is stored
                    builder.let(
                        "assigned_view",
                        _at_view(builder, code_value_value_type(builder, builder.use("assigned_value"))),
                    ),
                    builder.let(
                        "__view_dropped",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                drop_aspect(builder),
                                "drop",
                                aspect_of_type(
                                    builder, xx(builder), builder.use("assigned_view"), drop_aspect(builder)
                                ),
                                record_xx_loc(
                                    builder,
                                    entry(
                                        "cv",
                                        retag_in_method(
                                            builder,
                                            builder.use("assigned_value"),
                                            builder.use("assigned_view"),
                                            code_value_type(builder),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "stored_reference",
                        retag_in_method(
                            builder,
                            builder.use("assigned_value"),
                            borrows.ref_type(builder, under(), borrows.borrow_kind(builder, False)),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "target_reference",
                        retag_in_method(
                            builder,
                            argument(builder, "target"),
                            borrows.ref_type(builder, under(), borrows.borrow_kind(builder, False)),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        target_builder.const_eval_in(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.stage(
                                builder.module_builder.set(
                                    target_builder.graft(builder, builder.use("target_reference")),
                                    target_builder.graft(builder, builder.use("stored_reference")),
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
            builder.use("level_type"),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "__view_dropped",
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
                        "reference",
                        retag_in_method(
                            builder,
                            argument(builder, "cv"),
                            borrows.ref_type(builder, under(), borrows.borrow_kind(builder, False)),
                            code_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            record_xx_loc(builder, entry("cv", builder.use("reference"))),
                        )
                    ),
                ),
            ),
        )
    )
    # The borrow layer's checks (values.atz's interfaces, dispatched when the view answers them): the view's
    # implementations over the reference as its view; a carried result is a level reference over the carried view.
    for interface_name, name, fields, result in [
        ("leaves_aspect", "leaves", [], None),
        ("escape_aspect", "escape", [], None),
        ("plain_aspect", "plain", [entry("cv", as_view(argument(builder, "cv")))], None),
    ]:
        out.append(
            builder.implement_interface(
                builder.use("level_type"),
                values_interface_module(interface_name),
                entry(name, body(builder, builder.return_(view_call(values_interface(interface_name), name, *fields)))),
            )
        )
    out.append(
        builder.implement_interface(
            builder.use("level_type"),
            values_interface_module("argument_aspect"),
            entry(
                "argument_hold",
                body(builder, builder.return_(view_call(values_interface("argument_aspect"), "argument_hold"))),
            ),
            entry(
                "argument_release",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            values_interface("argument_aspect"),
                            "argument_release",
                            aspect_of_type(builder, xx(builder), view(), values_interface("argument_aspect")),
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
            builder.use("level_type"),
            values_interface_module("carry_aspect"),
            entry(
                "carry",
                body(
                    builder,
                    builder.let(
                        "view_result",
                        unwrap_code_value_method(
                            builder,
                            view_call(
                                values_interface("carry_aspect"), "carry", entry("cv", as_view(argument(builder, "cv")))
                            ),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, as_level_type(builder.use("view_result")))),
                ),
            ),
        )
    )

    def level_set():
        return inner_field(builder, "set")

    out.append(
        builder.implement_interface(
            builder.use("level_binding"),
            binding_type(builder),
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
                                    "level_setter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("level_type", inner_field(builder, "level_type")),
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
                                            retag(builder, use_value, inner_field(builder, "level_type")),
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
                                            inner_field(builder, "level_type"),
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
                    builder, binding_type(builder), "drop", inner_field(builder, "inner"), record_xx_loc(builder)
                ),
            ),
            entry(
                "fork",
                _level_binding(
                    builder,
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "level_type"),
                    level_set(),
                    inner_field(builder, "level"),
                    inner_field(builder, "declared"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_type(builder))),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), "level_binding"), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    builder.let(
                        "merged",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type(builder),
                                "merge",
                                inner_field(builder, "inner"),
                                record_xx_loc(builder, entry("others", builder.use("inners"))),
                            ),
                            binding_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            _level_binding(
                                builder,
                                builder.use("merged"),
                                inner_field(builder, "level_type"),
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
            builder.use("level_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "level_binding")),
            entry(
                "set",
                setter_set(
                    builder,
                    inner_field(builder, "setter"),
                    _level_binding(
                        builder,
                        argument(builder, "new_binding"),
                        inner_field(builder, "level_type"),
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
    holds the owner's shared borrow). `lifetime_set` names the set type here (the sets' level exports it)."""
    function_definition(
        builder,
        out,
        TARGET,
        "host_level_type",
        builder.record(
            entry("set", object_type(builder, "lifetime_set")),
            entry("index", int_type(builder)),
            entry("under", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_level_type",
        body(
            builder,
            builder.return_(
                _level_type_of(
                    builder,
                    argument(builder, "set"),
                    argument(builder, "index"),
                    argument(builder, "under"),
                    borrows.borrow_type(
                        builder,
                        borrows.borrow_kind(builder, False),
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
        "host_level_view",
        builder.record(
            entry("set", object_type(builder, "lifetime_set")),
            entry("index", int_type(builder)),
            entry("under", eval_type(builder)),
            entry("view", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_level_view",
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
    fail = target_builder.fail_return(builder)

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

    target_builder.const_factory(
        builder,
        out,
        "at_definition",
        "lifetimes.at",
        builder.use("host_level_type"),
        (
            "record",
            [
                ("set", ("object", builder.lower(object_type(builder, "lifetime_set")))),
                ("index", "int"),
                ("under", "type"),
            ],
        ),
        check=at_check,
    )


def _level_objects(builder, out):
    """The owner and level objects, over the finished set type and the borrow layer (the tracker an owner binding
    is a root in, the borrow types a level reference's view is one of)."""
    set_fields = [entry("set", object_type(builder, "lifetime_set"))]
    define_interface(builder, out, "lifetime_owner_interface", *set_fields, entry("under", eval_type(builder)))
    # an owner binding's root in the tracker: its state (the binding's alone: a reference or setter made from it reads
    # the state of the binding its handle leads to, never a copy) and id there
    tracker_fields = [entry("tracker_id", int_type(builder))]
    root_fields = [entry("state", root_state_type(builder)), *tracker_fields]
    define_interface(
        builder,
        out,
        "lifetime_owner_reference_interface",
        entry("owner_type", eval_type(builder)),
        entry("inner", binding_type(builder)),
        entry("setter", setter_type(builder)),
        entry("level", borrows.optional_int_type(builder)),
        *set_fields,
        *tracker_fields,
    )
    define_object(
        builder,
        out,
        "lifetime_owner",
        "lifetime owner type",
        builder.record(entry("set", object_type(builder, "lifetime_set")), entry("under", eval_type(builder))),
    )
    define_object(
        builder,
        out,
        "lifetime_owner_binding",
        "lifetime owner binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("owner_type", eval_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *root_fields,
        ),
    )
    define_object(
        builder,
        out,
        "lifetime_owner_setter",
        "lifetime owner binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("owner_type", eval_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *tracker_fields,
        ),
    )
    define_object(
        builder,
        out,
        "lifetime_owner_reference",
        "lifetime reference type",
        builder.record(
            entry("owner_type", eval_type(builder)),
            entry("inner", binding_type(builder)),
            entry("setter", setter_type(builder)),
            entry("level", borrows.optional_int_type(builder)),
            *set_fields,
            *tracker_fields,
        ),
    )
    define_object(
        builder,
        out,
        "level_type",
        "lifetime level type",
        builder.record(
            entry("set", object_type(builder, "lifetime_set")),
            entry("level", int_type(builder)),
            entry("under", eval_type(builder)),
            entry("view", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "level_binding",
        "lifetime level binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("level_type", eval_type(builder)),
            *set_fields,
            entry("level", int_type(builder)),
            entry("declared", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "level_setter",
        "lifetime level binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("level_type", eval_type(builder)),
            *set_fields,
            entry("level", int_type(builder)),
            entry("declared", bool_type(builder)),
        ),
    )
    for field_name, field_type in [
        ("inner", binding_type(builder)),
        ("level", borrows.optional_int_type(builder)),
        ("state", root_state_type(builder)),
        ("tracker_id", int_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("lifetime_owner_binding"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    out.append(
        builder.method_implementation(
            builder.use("level_binding"),
            "inner",
            builder.tuple(),
            builder.option_type_some(binding_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "inner")),
        )
    )
    # a level binding holds its level (`holder_interface`) while it is bound
    out.append(
        builder.implement_interface(
            builder.use("level_binding"),
            object_type(builder, "holder_interface"),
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
    module_builder = builder.module_builder
    set_reads_start = len(module_builder.definition_reads)
    set_statements = []
    set_statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    set_statements.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, set_statements)
    set_statements.append(builder.let("definer", builder.define()))
    set_statements.append(builder.option_type_let())
    define_object(
        builder,
        set_statements,
        "lifetime_set",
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
        "level_type_interface",
        entry("set", object_type(builder, "lifetime_set")),
        entry("level", int_type(builder)),
        entry("under", eval_type(builder)),
        entry("view", eval_type(builder)),
    )
    # A root binding of the tracker (an owner, borrow, payload borrow or union binding): `tracked`, its own state, and
    # `retracked(state)`, the same binding holding `state` instead (what a registration sets through the root's handle).
    define_interface(
        builder,
        set_statements,
        "root_interface",
        entry("tracked", root_state_type(builder)),
        ("retracked", root_state_type(builder), binding_type(builder)),
    )
    # A binding holding levels (an owner with a level, a level reference, a leveled owned binding): `levels`, the
    # set and level of each; a set's `release` scans the live scope for them.
    define_interface(
        builder,
        set_statements,
        "holder_interface",
        entry("levels", builder.list_type(level_held_type(builder, module=True))),
    )
    _borrow_functions(builder, set_statements)
    _tracker_functions(builder, set_statements)
    _set_object(builder, set_statements)
    _set_borrow_methods(builder, set_statements)
    # The set and type factories as const functions (constants in, constants out); the host functions (`host_set`...)
    # are for host code.
    fail = target_builder.fail_return(builder)
    target_builder.const_factory(
        builder,
        set_statements,
        "set_definition",
        "lifetimes.set",
        builder.use("host_set"),
        ("record", [("name", "string"), ("count", "int")]),
        check=lambda argument_value: [
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(argument_value, "count"), builder.int_of(1)),
                fail("lifetimes.set: count must be at least 1"),
            )
        ],
    )
    set_statements.append(builder.finish(builder.use("definer")))
    set_reads = set(module_builder.definition_reads[set_reads_start:])
    set_exports = [
        entry("set", builder.field(builder.use("set_definition"), "func")),
        entry("host_set", builder.use("host_set")),
        entry("host_common_path", builder.use("host_common_path")),
        entry("level_type_interface", object_type(builder, "level_type_interface")),
        entry("level_type_interface_id", builder.use("level_type_interface_id")),
        entry("root_interface", object_type(builder, "root_interface")),
        entry("holder_interface", object_type(builder, "holder_interface")),
        entry("lifetime_set", object_type(builder, "lifetime_set")),
    ]
    # The borrow checking, one level above the sets: the tracker every root and borrow binding registers with (a set
    # whose levels are unused: one) is made with the finished set constructor, and the borrow objects (borrows.py)
    # are defined over it.
    top_reads_start = len(module_builder.definition_reads)
    out = []
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, out)
    sets_at = len(out)
    for name in ["set", "level_type_interface_id", "host_set", "host_common_path"]:
        out.append(builder.let(name, builder.field(builder.use("sets_module"), name)))
    # the level interface and the set type, as the sets' module names them (`t(e, name)`)
    for name in ["level_type_interface", "root_interface", "holder_interface", "lifetime_set"]:
        out.append(builder.let(name, builder.record(entry("type", builder.field(builder.use("sets_module"), name)))))
    out.append(
        builder.let(
            "tracker",
            builder.call(
                builder.use("host_set"),
                builder.record(entry("name", builder.string("borrows")), entry("count", builder.int_of(1))),
            ),
        )
    )
    # the key of the sys-only `raw` field of a reference to an owned thing (borrows.py `is_raw_key`)
    out.append(builder.let("raw_key", fresh_unique(builder)))
    out.append(builder.let("definer", builder.define()))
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
        "host_owner_type",
        builder.record(entry("set", object_type(builder, "lifetime_set")), entry("under", eval_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_owner_type",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "lifetime_owner",
                        entry("set", argument(builder, "set")),
                        entry("under", argument(builder, "under")),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    target_builder.const_factory(
        builder,
        out,
        "own_definition",
        "lifetimes.own",
        builder.use("host_owner_type"),
        ("record", [("set", ("object", builder.lower(object_type(builder, "lifetime_set")))), ("under", "type")]),
    )
    borrows.function_builder(builder, out)
    _at_factory(builder, out)
    out.append(builder.let("at", builder.field(builder.use("at_definition"), "func")))
    out.append(builder.let("own", builder.field(builder.use("own_definition"), "func")))
    out.append(builder.finish(builder.use("definer")))
    # The level API: the level types' interface (its id for dispatch tables) and the set type a level names.
    level_exports = [
        ("at", "at"),
        ("at_view", "host_level_view"),
        ("own", "own"),
        ("level_type_interface_id", "level_type_interface_id"),
    ]
    out.append(
        builder.return_(
            builder.record(
                entry("set", builder.use("set")),
                entry("ref", builder.use("host_reference")),
                entry("mut", builder.use("host_mutable")),
                entry("ref_type", builder.field(builder.use("ref_type_definition"), "func")),
                entry("mut_type", builder.field(builder.use("mut_type_definition"), "func")),
                entry("input", builder.field(builder.use("input_definition"), "func")),
                entry("output", builder.field(builder.use("output_definition"), "func")),
                entry("call_of", builder.field(builder.use("call_of_definition"), "func")),
                *[entry(name, builder.use(local)) for name, local in level_exports],
                entry("level_type_interface", object_type(builder, "level_type_interface")),
                entry("set_type", object_type(builder, "lifetime_set")),
                *borrows.exports(builder),
            )
        )
    )
    # The module definitions both the sets and the code above them use: the sets' module defines and returns them,
    # this level binds what it returns.
    shared_definitions = sorted(set_reads & set(module_builder.definition_reads[top_reads_start:]))
    set_statements.append(
        builder.return_(
            builder.record(
                *set_exports,
                *[entry(name, module_builder.definition_read(name)) for name in shared_definitions],
            )
        )
    )
    out[sets_at:sets_at] = [
        builder.let("sets_module", builder.lower(module_builder.sequence(set_statements))),
        *[
            module_builder.definition_provided(name, builder.field(builder.use("sets_module"), name))
            for name in shared_definitions
        ],
    ]
    return out
