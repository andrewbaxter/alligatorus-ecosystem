"""destructor.atz: owned values whose destroy function runs when the binding holding them is dropped. The borrow
checking of references to them is lifetimes.atz's (its borrow types `lifetimes.ref(T)`/`lifetimes.mut(T)`, its
tracker and hooks); an owned binding is a root there, and its reference (`owned_reference`) hands what is reached
through it to lifetimes' hooks with the root's provenance.

`destructor.type({under, destroy})` yields `{type, own, ref, mut}` for a dynamic type `under` of any target: `type` is
the owned type over it and `destroy` the function to call with the `under` value: a function value (a function, an
import, an extern) or a function dependency (its callable type), kept as the function value either way. Taking
ownership is explicit and named: `v as own` converts an `under` value into an owned value (`own` is the adopting type;
the cast's result is the owned type), and nothing else coerces into the owned type, so a raw value never becomes owned
by passing where an owned value is expected. Binding an owned value tracks a moved flag on the binding: loading the
binding yields a reference that acts as `under` everywhere. Moving is the default: where the owned value itself is
taken (binding the reference, an owned parameter, a return, a store into an owned place) the reference converts to
the owned value and marks the binding moved, as `.move()` does explicitly; a use after that is a compile error.
The sys surface's `forget` field (destructor_sys.atz's `forget_key`, a unique the sys layers alone name: a plain
`.forget()` call is refused, public_test_error_forget) yields the plain `under` value and marks the binding moved
(ownership leaves the tracked bindings, as for a value parked in a global). Assigning an owned value to a binding
destroys the previous one first. When the binding is dropped unmoved, `destroy(value)` is emitted. A binding moved
in some branches but not others is a compile error.

Through lifetimes.atz, an owned binding is a root: loading it yields a reference (`owned_reference`) whose fields,
element accessors, methods and `match` carry the root (lifetimes' `host_wrap`), that casts to the borrow types over the
under (`ref`/`mut`, the ones `destructor.type` returns beside the owned type) but not to the under itself (a plain value
could outlive the binding; a host import's argument gets it through values.atz's `plain_aspect`, and the sys surface's
`raw` field does (destructor_sys.atz's `raw_key`: a plain `.raw()` call is refused, public_test_error_raw), for a
field, capture or global typed as the raw pointer whose holder keeps the binding alive),
and that moves when bound. Dropping, moving or reassigning the binding while a
borrow of it is live is a compile error. Assigning through a mutable borrow of an owned place replaces the value
there: the old value is destroyed first. A raw place of the owned type (a pointer's element, a global, or a part of
one whose type drops) is not a binding: nothing tracks whether it holds a value. A plain assignment to it is refused
(`raw_place_refused`), and so is reading it whole (binding it, discarding it, passing or returning it: the read would
move the value out while the place still holds it; llvm's `host_ssa` refuses a raw place): values.atz's `element_use`
(the value in place: an owned type's mutable borrow of it), `element_take` (the value out, the caller's) and
`element_put` (a value into a place holding none) are the operations there. The owned type is an owner type
(lifetimes' `owner_interface`: its `under`).
An owned binding given a lifetime level (its reference converted to a level reference `L<i>`, lifetimes.atz; a
leveled type's binding has its declared level from its bind) keeps that level until it is dropped, moved or
reassigned, where it releases it: refused while a value of a higher level is alive (a reference to the owner
outliving it). A level taken through a reference is also a shared borrow of the binding in the tracker for as long
as it is held, so no mutable borrow of the binding (an assignment through one destroys the referenced value) exists
meanwhile.

An owned value can hold loans (lifetimes' `loans_interface`): a `lifetimes.call_of` result of an owned type holds one on
each argument it borrowed, at the parameter's kind, each registered at the call as a borrow of the argument's binding
(refused while a conflicting borrow is live; the loan holds its id and the root as lifetimes' `root_reference_type`: the
binding's tracker id and the handle leading to it, through which the loan's end reaches the binding's own tracker
state). The value keeps them wherever it goes (bound, moved to another binding, carried out of a block) and they end
where it does: dropped (bound or not), forgotten, or replaced by an assignment; so the arguments cannot be dropped,
moved, reassigned or borrowed against a loan's kind while the value lives, including at the end of a block it is carried
out of. A value holding loans converts only to a type holding them all: it cannot be passed, stored, returned, adopted
or leveled as a type that does not, which would let it outlive the arguments it borrows. A binding holding different
loans in some branches than in others is refused at the join.

`destructor.local(T)` (public; `destructor.type` and the rest of the constructors are sys-only) is `{type, own, ref,
mut}` for a plain type `T` that does not drop, with a destroy that does nothing: the owned local. Borrows come only
from owned values (a plain value never converts to a borrow type, lifetimes.atz), so a plain value that is lent by
reference is made owned first (`let x = 5 as l.own`, `l = destructor.local(i32)`) and gets an owned binding's
tracking: its borrows are checked against each other, and it cannot drop, move or be reassigned while one is live. A
`T` that drops is refused (its own owned type owns it).

`destructor.adopt(T)` is `T`'s adopting type `own` again, for a container that stores elements as `under` and hands
ownership back (`v as own`); `owned_interface` is the owned types' interface (`under`, `destroy`), for finding the under
type of one.
"""

from .. import target_builder
from ..core import elem_view, values
from ..source_builder import entry
from ..target_builder import (
    aspect_of,
    bind_value_aspects,
    drop_aspect,
    drop_aspect_id,
    element_aspect_id,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    bind_empty,
    body,
    bool_type,
    cast_from_panic,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_sequence,
    code_type,
    const_eval_in,
    const_function,
    const_type_argument,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    error_code_value,
    function_definition,
    function_implementation,
    function_fails,
    fresh_unique,
    graft,
    has_aspect,
    has_aspect_type,
    host_call_record,
    inner_field,
    int_type,
    is_const,
    is_equal,
    loc,
    aspect_lookup,
    lower_wrapper,
    lowered_object_type,
    lower_use,
    construct,
    no_cast_from,
    no_cast_to,
    ok_code_value,
    or_bool,
    outer,
    reinterpret,
    source_type,
    return_method,
    self_type,
    staged_in,
    object_type,
    fail_error,
    to_string,
    as_eresult,
    eval_type,
    type_description,
    type_aspect,
    type_can_cast_from,
    type_can_convert,
    unwrap_code_value_method,
    unwrap_method,
    value_object_const_type,
    xx,
)
from . import lifetimes
from .borrows import (
    bind_exports,
    bind_functions,
    bind_wrapping,
    binding_type,
    binding_use,
    borrow_kind_type,
    borrow_kind,
    branch_check,
    cast_held,
    concatenate_in_method,
    consume_through_cell,
    consumed,
    delegate_field,
    dispatch,
    drop_value,
    empty_path,
    escape_refused,
    fail_result,
    field_statements,
    inner_merge,
    inners_let,
    is_borrow_type_over_call,
    is_owner_over,
    is_raw_key,
    kind_equal,
    borrow_type,
    borrow_field,
    level_view,
    loan_type,
    loans_add,
    loans_release,
    borrow_union_dispatch,
    root_reference,
    root_state_type,
    states_merge,
    must,
    no_origin,
    origin_of,
    raw_method,
    record_xx_loc,
    reference_make_call,
    reference_make_in_method,
    retag,
    retag_in_method,
    retag_use,
    root_drop_eresult,
    root_drop_in_method,
    same_set,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_type,
    slot_retagged,
    tracker,
    wrap_in_method,
)

FILE = "destructor.atz"
# The implementation, whose record adds the sys-only surface (`SYS_EXPORTS`) to the public one: imported only by the
# sys layers (registry.py `SYS_IMPORTERS`).
FILE_SYS = "destructor_sys.atz"
# The sys-only surface: making owned types over a raw under (`type`, `owning`, their host forms, `owned_of`,
# `owning_of`, each with the adopting type `own`), adopting (`adopt`), an owned type's adopting and under types
# (`owner_parts`: what a library's owned type keeps to itself, for the sys layer holding its values), and the keys of a
# reference's `raw` and `forget` fields (`raw_key`, `forget_key`: `r.[raw_key]()`, `b.[forget_key]()`, target_builder
# `sys_raw`/`sys_forget`).
PUBLIC_EXPORTS = [
    "local",
    "ref",
    "mut",
    "owned_interface",
    "owner_interface",
    "owner_interface_id",
    "owned_reference_interface",
    "leveled",
    "borrow_type_interface",
    "level_type_interface",
    "levels_interface",
    "levels_interface_id",
    "floor_type",
    "floor_record_type",
    "floor_join",
]
SYS_EXPORTS = [
    "type",
    "type_thread",
    "host_type_thread",
    "host_type_elements",
    "host_owning_elements",
    "adopt",
    "owned_of",
    "host_type",
    "host_owning",
    "owning_of",
    "owning",
    "owner_parts",
    "raw_key",
    "forget_key",
]

TARGET = "destructor"


def _host_functions(builder, out):
    """`host_destroy({xx, loc, owned, code_value})`: the code destroying the value `code_value` of the owned type
    `owned`: its destroy function called with the under value, the call's result dropped."""
    function_definition(
        builder,
        out,
        TARGET,
        "host_destroy",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("owned", eval_type(builder)),
            entry("code_value", code_value_type(builder)),
        ),
        code_type(builder),
    )
    function_fails(builder, "host_destroy")
    function_implementation(
        builder,
        out,
        "host_destroy",
        body(
            builder,
            builder.let("under", _under_of(builder, argument(builder, "owned"))),
            builder.let(
                "destroy_body",
                aspect_call(builder, xx(builder), argument(builder, "owned"), "owned_interface", "destroy"),
            ),
            builder.let("under_value", retag(builder, argument(builder, "code_value"), builder.use("under"))),
            builder.let(
                "bind_aspect",
                aspect_lookup(builder, xx(builder), builder.use("under"), builder.module_builder.eval_aspect_bind()),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("bind_aspect"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("destructor: the under type cannot be bound: "),
                        type_description(builder, builder.use("under")),
                    ),
                ),
            ),
            builder.let(
                "bound",
                must(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_bind(),
                        "bind",
                        builder.field(builder.use("bind_aspect"), "value"),
                        record_xx_loc(builder, entry("cv", builder.use("under_value"))),
                    ),
                ),
            ),
            builder.let("entries", builder.map_new(builder.module_builder.types_constkey(), binding_type(builder))),
            builder.call_method(
                builder.use("entries"),
                "put",
                builder.tuple(
                    builder.module_builder.as_(builder.string("self"), builder.module_builder.types_constkey()),
                    builder.field(builder.use("bound"), "binding"),
                ),
            ),
            builder.let(
                "destroy_scope",
                builder.call(
                    # the destroy body runs where the value drops: in that function's body
                    builder.eval_builtin("scope_nested"),
                    builder.record(entry("xx", xx(builder)), entry("entries", builder.use("entries"))),
                ),
            ),
            builder.let(
                "destroy_context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        entry("scope", builder.use("destroy_scope")),
                        entry("target", builder.field(xx(builder), "target")),
                        entry("vx", builder.field(xx(builder), "vx")),
                        entry("exception_type", builder.module_builder.option_none_type()),
                    ),
                ),
            ),
            builder.let(
                "destroy_result",
                must(
                    builder,
                    const_eval_in(builder, builder.use("destroy_context"), loc(builder), builder.use("destroy_body")),
                ),
            ),
            builder.let(
                "destroy_code",
                host_call_record(
                    builder,
                    "host_concatenate",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("first", builder.field(builder.use("bound"), "code")),
                    entry("second", code_value_code(builder, builder.use("destroy_result"))),
                ),
            ),
            builder.let(
                "result_drop_code",
                builder.if_else(
                    code_value_has_value(builder, builder.use("destroy_result")),
                    host_call_record(
                        builder,
                        "host_concatenate",
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("first", builder.use("destroy_code")),
                        entry("second", must(builder, drop_value(builder, builder.use("destroy_result")))),
                    ),
                    builder.use("destroy_code"),
                ),
            ),
            # `self` is dropped as the body left it in the scope (a part the body moved out is dropped as moved),
            # not as it was bound
            builder.return_(
                host_call_record(
                    builder,
                    "host_concatenate",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("first", builder.use("result_drop_code")),
                    entry(
                        "second",
                        must(
                            builder,
                            builder.call(
                                builder.eval_builtin("drop_scope"),
                                builder.record(
                                    entry("xx", builder.use("destroy_context")),
                                    entry("loc", loc(builder)),
                                    entry("fork", builder.boolean(False)),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _floor_of(builder, type_, result_inner_type):
    """Expression: the level floor of the type `type_` (`floor_type`): a leveled type's or a level reference's set and
    level, an aggregate's own floor (`levels_interface`), an owned type's under's, a target composite's parts' joined
    (values.atz's `parts_aspect`), else none: a pointer or function type holds no level value (what a pointer's pointee
    holds is its owner's), a borrow type none of its own (its referent has it)."""
    return builder.module_builder.labeled(
        "__floor",
        builder.sequence(
            builder.if_only(
                has_aspect(builder, xx(builder), type_, "leveled_interface"),
                builder.module_builder.return_to(
                    "__floor",
                    builder.option_some(
                        lower_use(builder, "floor_record_type"),
                        builder.record(
                            entry("set", aspect_call(builder, xx(builder), type_, "leveled_interface", "set")),
                            entry("level", aspect_call(builder, xx(builder), type_, "leveled_interface", "level")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), type_, "level_type_interface"),
                builder.module_builder.return_to(
                    "__floor",
                    builder.option_some(
                        lower_use(builder, "floor_record_type"),
                        builder.record(
                            entry("set", aspect_call(builder, xx(builder), type_, "level_type_interface", "set")),
                            entry("level", aspect_call(builder, xx(builder), type_, "level_type_interface", "level")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), type_, "levels_interface"),
                builder.module_builder.return_to(
                    "__floor", aspect_call(builder, xx(builder), type_, "levels_interface", "floor")
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), type_, "owned_interface"),
                builder.module_builder.return_to(
                    "__floor",
                    unwrap_method(
                        builder,
                        host_call_record(
                            builder,
                            "host_floor_join",
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("accumulated", builder.option_none(lower_use(builder, "floor_record_type"))),
                            entry("type", _under_of(builder, type_)),
                        ),
                        result_inner_type,
                    ),
                ),
            ),
            builder.if_only(
                has_aspect_type(builder, xx(builder), type_, _parts_interface(builder)),
                builder.sequence(
                    builder.let(
                        "__parts_floor",
                        builder.record(entry("value", builder.option_none(lower_use(builder, "floor_record_type")))),
                    ),
                    builder.foreach(
                        _part_types(builder, type_),
                        "__part",
                        builder.module_builder.set(
                            builder.field(builder.use("__parts_floor"), "value"),
                            unwrap_method(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_floor_join",
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("accumulated", builder.field(builder.use("__parts_floor"), "value")),
                                    entry("type", builder.field(builder.use("__part"), "value")),
                                ),
                                result_inner_type,
                            ),
                        ),
                    ),
                    builder.module_builder.return_to("__floor", builder.field(builder.use("__parts_floor"), "value")),
                ),
            ),
            builder.module_builder.return_to("__floor", builder.option_none(lower_use(builder, "floor_record_type"))),
        ),
    )


def _parts_interface(builder):
    """values.atz's `parts_aspect` (the module binds `values`), lowered into host code."""
    return builder.lower(builder.field(builder.use("values"), "parts_aspect"))


def _part_types(builder, type_):
    """The part types by key of the composite type `type_` (one answering `parts_aspect`)."""
    return interface_call_no_argument(
        builder,
        _parts_interface(builder),
        "part_types",
        builder.field(aspect_lookup(builder, xx(builder), type_, _parts_interface(builder)), "value"),
    )


def _floor_join_function(builder, out):
    """`destructor.floor_join({xx, loc, accumulated, type})`: the floor `accumulated` (an aggregate's so far) joined
    with the floor of the part type `type`: the higher level, in one set (parts of different sets in one aggregate are
    an error); an aggregate folds its field or element types through it for its `levels_interface`."""
    function_definition(
        builder,
        out,
        TARGET,
        "host_floor_join",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("accumulated", builder.use("floor_type")),
            entry("type", eval_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("floor_type")),
    )
    floor_type = lower_use(builder, "floor_type")
    function_implementation(
        builder,
        out,
        "host_floor_join",
        body(
            builder,
            builder.let("part_floor", _floor_of(builder, argument(builder, "type"), floor_type)),
            builder.if_only(
                builder.not_(builder.field(builder.use("part_floor"), "is_some")),
                return_method(builder, builder.eresult_ok(floor_type, argument(builder, "accumulated"))),
            ),
            builder.if_only(
                builder.not_(builder.field(argument(builder, "accumulated"), "is_some")),
                return_method(builder, builder.eresult_ok(floor_type, builder.use("part_floor"))),
            ),
            builder.if_only(
                builder.not_(
                    same_set(
                        builder,
                        builder.field(builder.field(argument(builder, "accumulated"), "value"), "set"),
                        builder.field(builder.field(builder.use("part_floor"), "value"), "set"),
                    )
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        floor_type,
                        loc(builder),
                        builder.concatenate(
                            builder.string("lifetime: references of the sets "),
                            builder.call_method(
                                builder.field(builder.field(argument(builder, "accumulated"), "value"), "set"),
                                "name",
                                builder.tuple(),
                            ),
                            builder.string(" and "),
                            builder.call_method(
                                builder.field(builder.field(builder.use("part_floor"), "value"), "set"),
                                "name",
                                builder.tuple(),
                            ),
                            builder.string(" in one aggregate"),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    floor_type,
                    builder.if_else(
                        builder.module_builder.operator_gt(
                            builder.field(builder.field(builder.use("part_floor"), "value"), "level"),
                            builder.field(builder.field(argument(builder, "accumulated"), "value"), "level"),
                        ),
                        builder.use("part_floor"),
                        argument(builder, "accumulated"),
                    ),
                )
            ),
        ),
    )


def _destroy_eresult(builder, owned, code_value):
    """The code destroying `code_value`, a value of the owned type `owned`, as an eresult."""
    return as_eresult(
        builder,
        host_call_record(
            builder,
            "host_destroy",
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("owned", owned),
            entry("code_value", code_value),
        ),
        code_type(builder),
    )


def _destroy_in_method(builder, owned, code_value, result_inner_type):
    return unwrap_method(builder, _destroy_eresult(builder, owned, code_value), result_inner_type)


def _assign_checks(builder, owned, under):
    """Statements beginning an assignment of an owned value (`value`) to a place of the owned type `owned` over
    `under`: the value present and of that type, the under storable and assignable; bind `new_under` (the new under
    value, bound and consumed) and `bound` (its binding result, whose code runs first)."""
    # the value's checks and the under's bind and set are independent: the errors of all of them are the
    # assignment's
    check_fail = target_builder.fail_collect(builder, "__assign_errors", builder.sequence())

    def value_statements(fail):
        return [
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "value"))),
                fail("assigned expression has no value"),
            ),
            builder.let("value_type", code_value_value_type(builder, argument(builder, "value"))),
            # an owned local (`destructor.local`) also takes a plain value of (or converting to) its under: a copy,
            # nothing owned
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), owned, builder.use("value_type")),
                        and_bool(
                            builder,
                            is_local(builder, owned),
                            or_bool(
                                builder,
                                is_equal(builder, xx(builder), under, builder.use("value_type")),
                                type_can_convert(builder, xx(builder), loc(builder), builder.use("value_type"), under),
                            ),
                        ),
                    )
                ),
                fail(
                    builder.concatenate(
                        builder.string("only an "),
                        type_description(builder, owned),
                        builder.string(" value can be assigned here"),
                    )
                ),
            ),
            builder.let(
                "new_value",
                target_builder.unwrap_or(
                    builder,
                    builder.if_else(
                        is_equal(builder, xx(builder), owned, builder.use("value_type")),
                        as_eresult(
                            builder, retag(builder, argument(builder, "value"), under), code_value_type(builder)
                        ),
                        cast_value(builder, xx(builder), loc(builder), under, argument(builder, "value")),
                    ),
                    fail,
                ),
            ),
        ]

    return [
        builder.let(
            "bind_aspect", aspect_lookup(builder, xx(builder), under, builder.module_builder.eval_aspect_bind())
        ),
        builder.let("set_aspect", aspect_lookup(builder, xx(builder), under, builder.module_builder.eval_aspect_set())),
        target_builder.gather_let(builder, "__assign_errors"),
        target_builder.part_option(builder, "__assign_errors", "new_value", code_value_type(builder), value_statements),
        builder.if_only(
            builder.not_(builder.field(builder.use("bind_aspect"), "is_some")),
            check_fail("owned value cannot be stored"),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("set_aspect"), "is_some")),
            check_fail("owned value is not assignable"),
        ),
        target_builder.fail_gathered(builder, "__assign_errors", target_builder.fail_return(builder)),
        target_builder.part_value(builder, "new_value"),
        builder.let(
            "bound",
            unwrap_method(
                builder,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_bind(),
                    "bind",
                    builder.field(builder.use("bind_aspect"), "value"),
                    record_xx_loc(builder, entry("cv", builder.use("new_value"))),
                ),
                code_value_type(builder),
            ),
        ),
        builder.let(
            "new_under",
            unwrap_code_value_method(
                builder,
                binding_use(
                    builder,
                    builder.field(builder.use("bound"), "binding"),
                    consumed(builder),
                    code_none(builder, loc(builder)),
                ),
            ),
        ),
    ]


def _assign_store(builder, under, target):
    """The statement storing `new_under` (the new under value) into the place `target` (a code value) through values'
    `element_put_function` (the caller destroyed the old value there: the place holds no value, and storage holding no
    value is filled by put, never by an assignment, which would drop what it holds), binding `stored` (the store's code
    value)."""
    return builder.let(
        "stored",
        unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use("values"), "element_put_function")),
                record_xx_loc(
                    builder,
                    entry("place", retag_in_method(builder, target, under, code_value_type(builder))),
                    entry("cv", builder.use("new_under")),
                ),
            ),
        ),
    )


def _owned_call(builder, name, type_):
    return host_call_record(builder, name, entry("xx", xx(builder)), entry("type", type_))


def _under_of(builder, owned):
    """The under of the owned type `owned`, the host function `host_owned_under` (`_owned_functions`)."""
    return _owned_call(builder, "host_owned_under", owned)


def _reference_under(builder):
    return _under_of(builder, inner_field(builder, "owned"))


def _level_type_destination(builder, destination, under):
    """Whether `destination` is a level type (lifetimes' `L<i>(T)`) over the reference's under `under` or a type it
    converts to: the module function `level_type_destination`."""

    def make():
        return body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "destination"), "level_type_interface"),
                    or_bool(
                        builder,
                        is_equal(
                            builder,
                            xx(builder),
                            argument(builder, "under"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "destination"), "level_type_interface", "under"
                            ),
                        ),
                        type_can_convert(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "under"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "destination"), "level_type_interface", "under"
                            ),
                        ),
                    ),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "level_type_destination",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("destination", lambda: eval_type(builder)),
            ("under", lambda: eval_type(builder)),
        ],
        lambda: bool_type(builder),
        make,
    )
    return target_builder.module_function_call(
        builder,
        function,
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("destination", destination),
        entry("under", under),
    )


def _owner_use(builder, kind):
    """Expression in an `owned_reference` method: the eresult of the borrow check of a temporary `kind` use of the
    owned binding by its owner (host_use over the binding's root, no reservation held), the module function
    `owner_use`."""

    def make():
        return body(
            builder,
            builder.return_(
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_use",
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "origin",
                            origin_of(
                                builder, root_reference(builder, argument(builder, "id"), argument(builder, "setter"))
                            ),
                        ),
                        entry("path", empty_path(builder)),
                        entry("kind", argument(builder, "kind")),
                        entry("held", builder.option_none(int_type(builder))),
                        entry("what", builder.string("owner use")),
                    ),
                    builder.module_builder.types_int_box(),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "owner_use",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("id", lambda: int_type(builder)),
            ("setter", lambda: setter_type(builder)),
            ("kind", lambda: borrow_kind_type(builder)),
        ],
        lambda: builder.module_builder.call(
            builder.module_builder.types_eresult(), builder.module_builder.types_int_box()
        ),
        make,
    )
    return target_builder.module_function_call(
        builder,
        function,
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("id", inner_field(builder, "id")),
        entry("setter", inner_field(builder, "setter")),
        entry("kind", kind),
    )


def _view_under(builder):
    """Statements in an `owned_reference` method binding `under_view` to the reference's value as a plain value of its
    under type: the under's view (values.atz's `view_aspect`: a composite's owned parts read as owner-typed values,
    nothing moved) when it has one, the retagged value otherwise."""
    view_interface = builder.lower(builder.field(builder.use("values"), "view_aspect"))
    return [
        builder.let(
            "under_value",
            retag_in_method(builder, argument(builder, "cv"), _reference_under(builder), code_value_type(builder)),
        ),
        builder.let(
            "view_implementation", aspect_lookup(builder, xx(builder), _reference_under(builder), view_interface)
        ),
        builder.let(
            "under_view",
            builder.if_else(
                builder.field(builder.use("view_implementation"), "is_some"),
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        view_interface,
                        "view",
                        builder.field(builder.use("view_implementation"), "value"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("cv", builder.use("under_value")),
                        ),
                    ),
                ),
                builder.use("under_value"),
            ),
        ),
    ]


def is_local(builder, owned):
    """Whether the owned type `owned` (an `owned_interface`) is an owned local (`destructor.local`): its under does not
    drop and its destroy does nothing, so a reference to it reads as a copy of the value."""
    return _owned_call(builder, "host_owned_local", owned)


def _copy_destination(builder, destination):
    """Whether this reference's owned type is an owned local and `destination` its under or a type the under converts to
    (not a borrow or level type: those borrow the binding): the module function `owned_copy_destination`."""

    def make():
        owned = argument(builder, "owned")
        under = builder.use("under")
        destination_ = argument(builder, "destination")
        return body(
            builder,
            builder.let("under", _under_of(builder, owned)),
            builder.return_(
                and_bool(
                    builder,
                    is_local(builder, owned),
                    and_bool(
                        builder,
                        builder.not_(
                            or_bool(
                                builder,
                                _borrow_destination(builder, destination_, under),
                                _level_type_destination(builder, destination_, under),
                            )
                        ),
                        or_bool(
                            builder,
                            is_equal(builder, xx(builder), under, destination_),
                            type_can_convert(builder, xx(builder), loc(builder), under, destination_),
                        ),
                    ),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "owned_copy_destination",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("owned", lambda: eval_type(builder)),
            ("destination", lambda: eval_type(builder)),
        ],
        lambda: bool_type(builder),
        make,
    )
    return target_builder.module_function_call(
        builder,
        function,
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("owned", inner_field(builder, "owned")),
        entry("destination", destination),
    )


def _borrow_destination(builder, destination, under):
    """Whether `destination` is a borrow type over the reference's under `under` or over a type it converts to (an
    upcast)."""
    return is_borrow_type_over_call(builder, under, destination)


def _owned_binding(builder, inner, owned, moved, state, id_, levels):
    return construct(
        builder,
        "owned_binding",
        entry("inner", inner),
        entry("owned", owned),
        entry("moved", moved),
        entry("state", state),
        entry("id", id_),
        entry("level_records", levels),
    )


def _owned_binding_new(builder, inner, owned, result_inner_type):
    """A fresh owned binding: a root in the tracker (a state of its own, a fresh id), at its type's level when it has
    one (`result_inner_type`: the enclosing method's result type, left on an error). Its value's loans, registered
    where the value was made, are its own from now on: they end where the binding does."""
    return _owned_binding(
        builder,
        inner,
        owned,
        builder.boolean(False),
        builder.call_method(tracker(builder), "state_new", builder.tuple()),
        builder.call_method(tracker(builder), "next_id", builder.tuple()),
        _level_new(builder, owned, result_inner_type),
    )


def _loans_of(builder, type_):
    """Expression: the loans the type `type_` holds (lifetimes' `loans_interface`: an owned type's), none for a type
    that holds none."""
    return _owned_call(builder, "host_loans_of", type_)


def _owned_functions(builder, out):
    """`host_owned_under`, `host_owned_local` (`{xx, type}`: the owned type's under and whether it is a local) and
    `host_loans_of` (`{xx, type}`: the loans the type holds, `_loans_of`)."""
    argument_type = builder.record(entry("xx", builder.types_expr_context()), entry("type", eval_type(builder)))
    for name, result_type, expression in [
        (
            "host_owned_under",
            eval_type(builder),
            lambda: aspect_call(builder, xx(builder), argument(builder, "type"), "owned_interface", "under"),
        ),
        (
            "host_owned_local",
            bool_type(builder),
            lambda: aspect_call(builder, xx(builder), argument(builder, "type"), "owned_interface", "local"),
        ),
        (
            "host_loans_of",
            builder.list_type(builder.use("loan_type")),
            lambda: builder.if_else(
                has_aspect(builder, xx(builder), argument(builder, "type"), "loans_interface"),
                aspect_call(builder, xx(builder), argument(builder, "type"), "loans_interface", "loans"),
                builder.list_new(lower_use(builder, "loan_type")),
            ),
        ),
    ]:
        function_definition(builder, out, TARGET, name, argument_type, result_type)
        function_implementation(builder, out, name, body(builder, builder.return_(expression())))


def _loans_release(builder, owned):
    """Statement: the loans a value of the owned type `owned` holds end (each its stake on its root: registered where
    the value was made): the value is dropped, forgotten or replaced."""
    return loans_release(builder, _loans_of(builder, owned))


def _loans_equal(builder, first_loans, second_loans):
    """Expression: whether the loan lists `first_loans` and `second_loans` are the same loans, in order (destructor's
    `host_loans_equal`)."""
    return host_call_record(builder, "host_loans_equal", entry("first", first_loans), entry("second", second_loans))


def _loans_cover(builder, held, by):
    """Expression: whether every loan in `held` is in `by` (destructor's `host_loans_cover`): a value holding `held`
    may convert to a type holding `by` (a value never sheds a loan)."""
    return host_call_record(builder, "host_loans_cover", entry("held", held), entry("by", by))


def _loans_functions(builder, out):
    """The loan comparisons (their borrow ids aside): `host_loans_equal({first, second})`, the same loans in order (root
    by its id, path and kind), and `host_loans_cover({held, by})`, every loan of `held` in `by`."""
    loans_type = builder.list_type(builder.use("loan_type"))
    yes = builder.module_builder.as_(builder.boolean(True), bool_type(builder))
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))

    def same(first_loan, second_loan):
        """Statements: `__same.value` is whether the loans `first_loan` and `second_loan` are the same loan."""
        return [
            builder.module_builder.set(
                builder.field(builder.use("__same"), "value"),
                and_bool(
                    builder,
                    builder.equal(builder.field(first_loan, "root", "id"), builder.field(second_loan, "root", "id")),
                    and_bool(
                        builder,
                        kind_equal(builder, builder.field(first_loan, "kind"), builder.field(second_loan, "kind")),
                        builder.equal(
                            builder.field(builder.field(first_loan, "path"), "len"),
                            builder.field(builder.field(second_loan, "path"), "len"),
                        ),
                    ),
                ),
            ),
            builder.let("__path_index", builder.record(entry("value", builder.int_of(0)))),
            builder.if_only(
                builder.field(builder.use("__same"), "value"),
                builder.foreach(
                    builder.field(first_loan, "path"),
                    "__path_key",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("__path_key"),
                                    builder.call_method(
                                        builder.field(second_loan, "path"),
                                        "get",
                                        builder.field(builder.use("__path_index"), "value"),
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("__same"), "value"), no),
                        ),
                        builder.increment(builder.field(builder.use("__path_index"), "value")),
                    ),
                ),
            ),
        ]

    function_definition(
        builder,
        out,
        TARGET,
        "host_loans_equal",
        builder.record(entry("first", loans_type), entry("second", loans_type)),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_loans_equal",
        body(
            builder,
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(argument(builder, "first"), "len"),
                        builder.field(argument(builder, "second"), "len"),
                    )
                ),
                return_method(builder, no),
            ),
            builder.let("__same", builder.record(entry("value", yes))),
            builder.let("__index", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "first"),
                "__first_loan",
                builder.sequence(
                    *same(
                        builder.use("__first_loan"),
                        builder.call_method(
                            argument(builder, "second"), "get", builder.field(builder.use("__index"), "value")
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__same"), "value")), return_method(builder, no)
                    ),
                    builder.increment(builder.field(builder.use("__index"), "value")),
                ),
            ),
            builder.return_(yes),
        ),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_loans_cover",
        builder.record(entry("held", loans_type), entry("by", loans_type)),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_loans_cover",
        body(
            builder,
            builder.let("__same", builder.record(entry("value", yes))),
            builder.foreach(
                argument(builder, "held"),
                "__held_loan",
                builder.sequence(
                    builder.let("__found", builder.record(entry("value", no))),
                    builder.foreach(
                        argument(builder, "by"),
                        "__by_loan",
                        builder.sequence(
                            *same(builder.use("__held_loan"), builder.use("__by_loan")),
                            builder.if_only(
                                builder.field(builder.use("__same"), "value"),
                                builder.module_builder.set(builder.field(builder.use("__found"), "value"), yes),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__found"), "value")), return_method(builder, no)
                    ),
                ),
            ),
            builder.return_(yes),
        ),
    )


def _loans_error(builder, destination):
    """The error of a value holding loans converted to `destination`, a type not holding them."""
    return error_code_value(
        builder,
        loc(builder),
        builder.concatenate(
            builder.string(
                "a value holding loans (the result of a call borrowing its arguments while it lives) cannot become "
            ),
            type_description(builder, destination),
            builder.string(": bind it where it is made, and drop it before the arguments it borrows"),
        ),
    )


def _level_record(builder, set_, level, held):
    """One level of a binding: its set, its level and `held`, the shared borrows of the binding in the tracker that
    levels taken through a reference hold (one per branch that took it; none for a declared level)."""
    return builder.record(entry("set", set_), entry("level", level), entry("held", held))


def _levels_one(builder, set_, level):
    """A binding's levels: one, in `set_`, its type's declared level."""
    return builder.list_new(
        lower_use(builder, "level_record_type"),
        _level_record(builder, set_, level, builder.list_new(int_type(builder))),
    )


def _levels_none(builder):
    """A binding's levels: none (a binding has a level in each set it was given one in)."""
    return builder.list_new(lower_use(builder, "level_record_type"))


def _level_new(builder, owned, result_inner_type):
    """The level of a fresh binding of the owned type `owned` (the module function `owned_level_new`, its errors left as
    `result_inner_type`'s, the enclosing method's result type): for a leveled type (`leveled_interface`), its declared
    level in its set (held while the binding lives: `holder_interface`); else none. A plain type whose under holds level
    references (a floor) is refused: its binding could outlive what they point at."""

    def make():
        levels_type = builder.list_type(lower_use(builder, "level_record_type"))
        levels = builder.module_builder.labeled(
            "__levels",
            builder.sequence(
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), argument(builder, "owned"), "leveled_interface")),
                    builder.sequence(
                        builder.let(
                            "__under_floor",
                            unwrap_method(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_floor_join",
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("accumulated", builder.option_none(lower_use(builder, "floor_record_type"))),
                                    entry("type", _under_of(builder, argument(builder, "owned"))),
                                ),
                                levels_type,
                            ),
                        ),
                        builder.if_only(
                            builder.field(builder.use("__under_floor"), "is_some"),
                            return_method(
                                builder,
                                builder.eresult_error(
                                    levels_type,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("destructor: "),
                                        type_description(builder, argument(builder, "owned")),
                                        builder.string(" holds a level "),
                                        to_string(
                                            builder,
                                            builder.field(
                                                builder.field(builder.use("__under_floor"), "value"), "level"
                                            ),
                                        ),
                                        builder.string(
                                            " reference: bind it as a leveled type above that level"
                                            " (destructor.leveled)"
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to("__levels", _levels_none(builder)),
                    ),
                ),
                builder.module_builder.return_to(
                    "__levels",
                    _levels_one(
                        builder,
                        aspect_call(builder, xx(builder), argument(builder, "owned"), "leveled_interface", "set"),
                        aspect_call(builder, xx(builder), argument(builder, "owned"), "leveled_interface", "level"),
                    ),
                ),
            ),
        )

        return body(builder, builder.return_(builder.eresult_ok(levels_type, levels)))

    function = target_builder.module_function(
        builder,
        "owned_level_new",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("owned", lambda: eval_type(builder)),
        ],
        lambda: builder.module_builder.call(
            builder.module_builder.types_eresult(), builder.list_type(builder.use("level_record_type"))
        ),
        make,
    )
    return unwrap_method(
        builder,
        target_builder.module_function_call(
            builder, function, entry("xx", xx(builder)), entry("loc", loc(builder)), entry("owned", owned)
        ),
        result_inner_type,
    )


def _levels_unstaked(builder, levels, state):
    """Expression: the tracker state `state` of a binding ending (its own: its handle no longer leads to it) without
    the borrows of itself its levels `levels` hold (tracker `unstake`). Before the tracker's own drop check: the borrows
    are the binding's."""
    return builder.module_builder.labeled(
        "__unstaked",
        builder.sequence(
            builder.let("__held_ids", builder.list_new(int_type(builder))),
            builder.foreach(
                levels,
                "__level_record",
                builder.foreach(
                    builder.field(builder.use("__level_record"), "held"),
                    "__held_id",
                    builder.push(builder.use("__held_ids"), builder.use("__held_id")),
                ),
            ),
            builder.module_builder.return_to(
                "__unstaked",
                builder.call_method(
                    tracker(builder),
                    "unstake",
                    builder.record(entry("state", state), entry("ids", builder.use("__held_ids"))),
                ),
            ),
        ),
    )


def _levels_release(builder, levels, fail):
    """Statement: the binding leaves each of its levels `levels`: in each set, nothing live in the scope may hold a
    higher level (else its errors leave by `fail`)."""
    return builder.foreach(
        levels,
        "__level_record",
        builder.let(
            "__released",
            target_builder.unwrap_or(
                builder,
                builder.call_method(
                    builder.field(builder.use("__level_record"), "set"),
                    "release",
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("level", builder.field(builder.use("__level_record"), "level")),
                    ),
                ),
                fail,
            ),
        ),
    )


def _level_find(builder, levels, set_, bind):
    """Statements binding `bind.found` to the record (an option) of `levels` in exactly `set_`."""
    return target_builder.find_in(
        builder,
        levels,
        lambda: lower_use(builder, "level_record_type"),
        bind,
        bind + "_element",
        lambda record: same_set(builder, builder.field(record, "set"), set_),
    )


def _levels_merge(builder, levels, others, fail):
    """Statements binding `merged_levels`, the levels of a merged binding. A level must be there on every branch, the
    same level. The merged level holds the union of the branches' held borrows (a level taken through a reference in
    several branches holds one borrow of the binding per branch; every one ends at the release). A disagreement
    leaves by `fail`."""
    others_levels = builder.call_method(
        reinterpret(builder, builder.use("other_branch"), "owned_binding"), "level_records", builder.tuple()
    )
    return [
        # every set any branch has a level in, once
        builder.let("__merge_all", _levels_none(builder)),
        builder.foreach(
            levels, "__merge_record", builder.push(builder.use("__merge_all"), builder.use("__merge_record"))
        ),
        builder.foreach(
            others,
            "other_branch",
            builder.foreach(
                others_levels,
                "__other_record",
                builder.sequence(
                    *_level_find(
                        builder,
                        builder.use("__merge_all"),
                        builder.field(builder.use("__other_record"), "set"),
                        "__merge_found",
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__merge_found"), "found", "is_some")),
                        builder.push(builder.use("__merge_all"), builder.use("__other_record")),
                    ),
                ),
            ),
        ),
        builder.let("merged_levels", _levels_none(builder)),
        builder.foreach(
            builder.use("__merge_all"),
            "__merge_level",
            builder.sequence(
                builder.let("__merge_held", builder.list_new(int_type(builder))),
                builder.let("__merge_set", builder.field(builder.use("__merge_level"), "set")),
                builder.let("__merge_missing", builder.record(entry("count", builder.int_of(0)))),
                *_level_find(builder, levels, builder.use("__merge_set"), "__merge_self"),
                *_levels_merge_candidate(builder, "__merge_self", fail),
                builder.foreach(
                    others,
                    "other_branch",
                    builder.sequence(
                        *_level_find(builder, others_levels, builder.use("__merge_set"), "__merge_other"),
                        *_levels_merge_candidate(builder, "__merge_other", fail),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.field(builder.use("__merge_missing"), "count"), builder.int_of(0)
                    ),
                    fail("lifetime level assigned in some branches but not others"),
                ),
                builder.push(
                    builder.use("merged_levels"),
                    _level_record(
                        builder,
                        builder.use("__merge_set"),
                        builder.field(builder.use("__merge_level"), "level"),
                        builder.use("__merge_held"),
                    ),
                ),
            ),
        ),
    ]


def _levels_merge_candidate(builder, tag, fail):
    """Statements: the branch's record `tag` (from `_level_find`) adds its held borrows to `__mheld` (each once), or
    counts as missing; a different level than `__ma`'s leaves by `fail`."""
    return [
        builder.if_else(
            builder.field(builder.use(tag), "found", "is_some"),
            builder.sequence(
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.use(tag), "found", "value", "level"),
                            builder.field(builder.use("__merge_level"), "level"),
                        )
                    ),
                    fail("lifetime level assigned differently across branches"),
                ),
                builder.foreach(
                    builder.field(builder.use(tag), "found", "value", "held"),
                    "__candidate_held",
                    builder.if_only(
                        builder.not_(
                            target_builder.any_of(
                                builder,
                                builder.use("__merge_held"),
                                "__merge_existing",
                                builder.equal(builder.use("__merge_existing"), builder.use("__candidate_held")),
                                "__merge_existing_found",
                            )
                        ),
                        builder.push(builder.use("__merge_held"), builder.use("__candidate_held")),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.field(builder.use("__merge_missing"), "count"),
                builder.module_builder.operator_add(
                    builder.field(builder.use("__merge_missing"), "count"), builder.int_of(1)
                ),
            ),
        ),
    ]


def _owned_binding_implementation(builder, out):
    def state():
        return inner_field(builder, "state")

    # the binding is a root (`root_interface`: its own tracker state) and a level holder (`holder_interface`: its
    # levels)
    out.append(
        builder.implement_interface(
            builder.use("owned_binding"),
            object_type(builder, "root_interface"),
            entry("tracked", state()),
            entry(
                "retracked",
                _owned_binding(
                    builder,
                    inner_field(builder, "inner"),
                    inner_field(builder, "owned"),
                    inner_field(builder, "moved"),
                    builder.use("arg"),
                    inner_field(builder, "id"),
                    inner_field(builder, "level_records"),
                ),
            ),
        )
    )
    # the held type (values.atz's `held_interface`): what a walk over the live scope asks of a binding
    out.append(
        builder.implement_interface(
            builder.use("owned_binding"),
            builder.field(builder.use("values"), "held_interface"),
            entry("held_type", inner_field(builder, "owned")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned_binding"),
            object_type(builder, "holder_interface"),
            entry(
                "levels",
                builder.module_builder.labeled(
                    "__held_levels",
                    builder.sequence(
                        builder.let("__held_level_list", builder.list_new(lower_use(builder, "level_held_type"))),
                        builder.foreach(
                            inner_field(builder, "level_records"),
                            "__held_level_record",
                            builder.push(
                                builder.use("__held_level_list"),
                                builder.record(
                                    entry("set", builder.field(builder.use("__held_level_record"), "set")),
                                    entry("level", builder.field(builder.use("__held_level_record"), "level")),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to("__held_levels", builder.use("__held_level_list")),
                    ),
                ),
            ),
        )
    )

    out.append(
        builder.implement_interface(
            builder.use("owned_binding"),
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
                                    "owned_setter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("owned", inner_field(builder, "owned")),
                                    entry("moved", inner_field(builder, "moved")),
                                    entry("id", inner_field(builder, "id")),
                                    entry("level_records", inner_field(builder, "level_records")),
                                ),
                                argument(builder, "code"),
                            ),
                            construct(
                                builder,
                                "owned_reference",
                                entry("owned", inner_field(builder, "owned")),
                                entry("inner", inner_field(builder, "inner")),
                                entry("setter", argument(builder, "setter")),
                                entry("moved", inner_field(builder, "moved")),
                                entry("id", inner_field(builder, "id")),
                                entry("level_records", inner_field(builder, "level_records")),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "drop",
                body(
                    builder,
                    builder.if_only(
                        inner_field(builder, "moved"),
                        builder.sequence(
                            return_method(
                                builder, builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))
                            ),
                        ),
                    ),
                    # the level's release, the tracker's drop check, the destroy and the inner drop are independent:
                    # the errors of all of them are the drop's (the drop check sees the state without the borrows of
                    # itself the levels hold, `__own_state`)
                    target_builder.gather_let(builder, "__drop_errors"),
                    _loans_release(builder, inner_field(builder, "owned")),
                    builder.let(
                        "__own_state", _levels_unstaked(builder, inner_field(builder, "level_records"), state())
                    ),
                    builder.module_builder.labeled(
                        "__drop_level_release",
                        _levels_release(
                            builder,
                            inner_field(builder, "level_records"),
                            target_builder.fail_collect(
                                builder, "__drop_errors", builder.module_builder.return_label("__drop_level_release")
                            ),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__drop_root_drop",
                        builder.sequence(
                            builder.let(
                                "__root_drop",
                                target_builder.unwrap_or(
                                    builder,
                                    root_drop_eresult(
                                        builder,
                                        builder.use("__own_state"),
                                        builder.concatenate(
                                            builder.string("dropped (owned "),
                                            type_description(builder, _reference_under(builder)),
                                            builder.string(")"),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__drop_errors",
                                        builder.module_builder.return_label("__drop_root_drop"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    # the inner is consumed by the destroy through a handle of this drop's own: what the destroy
                    # moves out of it (an owned part into the destroy body) is dropped as moved after
                    builder.let(
                        "hold", construct(builder, "binding_cell", entry("value", inner_field(builder, "inner")))
                    ),
                    target_builder.part_option(
                        builder,
                        "__drop_errors",
                        "destroy_code",
                        code_type(builder),
                        lambda fail: [
                            builder.let(
                                "consumed_value",
                                target_builder.unwrap_or(
                                    builder,
                                    consume_through_cell(builder, inner_field(builder, "inner"), builder.use("hold")),
                                    fail,
                                ),
                            ),
                            builder.let(
                                "destroy_code",
                                target_builder.unwrap_or(
                                    builder,
                                    _destroy_eresult(
                                        builder, inner_field(builder, "owned"), builder.use("consumed_value")
                                    ),
                                    fail,
                                ),
                            ),
                        ],
                    ),
                    target_builder.part_option(
                        builder,
                        "__drop_errors",
                        "inner_drop_code",
                        code_type(builder),
                        lambda fail: [
                            builder.let(
                                "inner_drop_code",
                                target_builder.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        binding_type(builder),
                                        "drop",
                                        builder.call_method(builder.use("hold"), "get", builder.tuple()),
                                        record_xx_loc(builder),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    target_builder.fail_gathered(builder, "__drop_errors", fail_result(builder, code_type(builder))),
                    target_builder.part_value(builder, "destroy_code"),
                    target_builder.part_value(builder, "inner_drop_code"),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            concatenate_in_method(
                                builder, builder.use("destroy_code"), builder.use("inner_drop_code"), code_type(builder)
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "fork",
                _owned_binding(
                    builder,
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "owned"),
                    inner_field(builder, "moved"),
                    state(),
                    inner_field(builder, "id"),
                    inner_field(builder, "level_records"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    # the branches' moved states, their levels and the inner merge are independent: the errors of
                    # all of them (the first disagreement of each) are the merge's
                    target_builder.gather_let(builder, "__merge_errors"),
                    branch_check(
                        builder,
                        "__merge_errors",
                        argument(builder, "others"),
                        "owned_binding",
                        lambda other_binding: builder.not_(
                            builder.equal(
                                builder.call_method(other_binding, "moved", builder.tuple()),
                                inner_field(builder, "moved"),
                            )
                        ),
                        "owned value moved in some branches but not others",
                    ),
                    branch_check(
                        builder,
                        "__merge_errors",
                        argument(builder, "others"),
                        "owned_binding",
                        lambda other_binding: builder.not_(
                            _loans_equal(
                                builder,
                                _loans_of(builder, builder.call_method(other_binding, "owned", builder.tuple())),
                                _loans_of(builder, inner_field(builder, "owned")),
                            )
                        ),
                        "owned value holding different loans in some branches (a call's result assigned in only some)",
                    ),
                    *inners_let(builder, argument(builder, "others"), "owned_binding"),
                    *states_merge(builder, state(), argument(builder, "others"), "owned_binding", "merged_state"),
                    # the loans the merged value holds: every branch's (the same loans, checked above, but each
                    # branch's value registered its own ids: each is a live stake until this binding ends)
                    builder.let("merged_loans", builder.list_new(lower_use(builder, "loan_type"))),
                    loans_add(
                        builder,
                        builder.use("merged_loans"),
                        _loans_of(builder, inner_field(builder, "owned")),
                        "__merged_loan",
                    ),
                    builder.foreach(
                        argument(builder, "others"),
                        "other_branch",
                        loans_add(
                            builder,
                            builder.use("merged_loans"),
                            _loans_of(
                                builder,
                                builder.call_method(
                                    reinterpret(builder, builder.use("other_branch"), "owned_binding"),
                                    "owned",
                                    builder.tuple(),
                                ),
                            ),
                            "__merged_loan",
                        ),
                    ),
                    builder.let(
                        "merged_owned",
                        builder.if_else(
                            has_aspect(builder, xx(builder), inner_field(builder, "owned"), "loans_interface"),
                            interface_call(
                                builder,
                                lowered_object_type(builder, "loans_interface"),
                                "with_loans",
                                aspect_of(builder, xx(builder), inner_field(builder, "owned"), "loans_interface"),
                                builder.use("merged_loans"),
                            ),
                            inner_field(builder, "owned"),
                        ),
                    ),
                    target_builder.part_option(
                        builder,
                        "__merge_errors",
                        "merged_levels",
                        builder.list_type(lower_use(builder, "level_record_type")),
                        lambda fail: _levels_merge(
                            builder, inner_field(builder, "level_records"), argument(builder, "others"), fail
                        ),
                    ),
                    inner_merge(builder, "__merge_errors"),
                    target_builder.fail_gathered(
                        builder, "__merge_errors", fail_result(builder, binding_type(builder))
                    ),
                    target_builder.part_value(builder, "merged_levels"),
                    target_builder.part_value(builder, "merged"),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            _owned_binding(
                                builder,
                                builder.use("merged"),
                                builder.use("merged_owned"),
                                inner_field(builder, "moved"),
                                builder.use("merged_state"),
                                inner_field(builder, "id"),
                                builder.use("merged_levels"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "owned_binding")),
            # the binding as it is now keeps its moved flag and level (a part set after the whole moved stays moved)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "owned_binding",
                    lambda current: _owned_binding(
                        builder,
                        argument(builder, "new_binding"),
                        builder.call_method(current, "owned", builder.tuple()),
                        builder.call_method(current, "moved", builder.tuple()),
                        builder.call_method(current, "state", builder.tuple()),
                        inner_field(builder, "id"),
                        builder.call_method(current, "level_records", builder.tuple()),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


def _owned(builder, out):
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            object_type(builder, "owned_interface"),
            entry("under", inner_field(builder, "under")),
            entry("destroy", inner_field(builder, "destroy")),
            entry("local", inner_field(builder, "local")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned"), object_type(builder, "owner_interface"), entry("under", inner_field(builder, "under"))
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            object_type(builder, "loans_interface"),
            entry("loans", inner_field(builder, "loans")),
            entry(
                "with_loans",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "owned",
                        entry("under", inner_field(builder, "under")),
                        entry("destroy", inner_field(builder, "destroy")),
                        entry("local", inner_field(builder, "local")),
                        entry("loans", builder.use("arg")),
                        entry("send", inner_field(builder, "send")),
                        entry("sync", inner_field(builder, "sync")),
                        entry("elements", inner_field(builder, "elements")),
                    ),
                    eval_type(builder),
                ),
            ),
        )
    )
    self_type(
        builder,
        out,
        "owned",
        builder.concatenate(builder.string("owned "), type_description(builder, inner_field(builder, "under"))),
        dispatch(
            builder,
            [
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                aspect_id(builder, "field"),
                aspect_id(builder, "set"),
                drop_aspect_id(builder),
                element_aspect_id(builder),
                builder.module_builder.eval_aspect_element_use_dynamic_id(),
                lower_use(builder, "owned_interface_id"),
                lower_use(builder, "owner_interface_id"),
                lower_use(builder, "loans_interface_id"),
                *target_builder.thread_ids(builder),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "under"), argument(builder, "key")),
        ),
        # Only an owned value is the owned type: ownership is taken by `own`, never by a cast or coercion. An
        # adopting type takes an owned value itself (a transfer), as does a leveled type over this one; every other
        # destination is refused here. A value holding loans converts only to a type holding them all (it never
        # sheds a loan: it would outlive the bindings it borrows).
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    _loans_cover(builder, _loans_of(builder, source_type(builder)), inner_field(builder, "loans")),
                )
            ),
        ),
        cast_from_self(builder),
        builder.not_(
            or_bool(
                builder,
                has_aspect(builder, xx(builder), argument(builder, "dest_type"), "owned_adopt_interface"),
                has_aspect(builder, xx(builder), argument(builder, "dest_type"), "leveled_interface"),
            )
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                builder.if_else(
                    _loans_cover(
                        builder, inner_field(builder, "loans"), _loans_of(builder, argument(builder, "dest_type"))
                    ),
                    return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                    return_method(builder, _loans_error(builder, argument(builder, "dest_type"))),
                ),
            ),
            builder.return_(
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("owned value used as "),
                        type_description(builder, argument(builder, "dest_type")),
                        builder.string(": borrow it through a binding or move() it into an owned parameter"),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "owned_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "under"),
                        _under_of(builder, argument(builder, "other")),
                    ),
                )
            ),
        ),
    )
    # The thread aspects (values.atz): `send` and `sync` as the constructor declared them, or derived from the element
    # types it named (every element must pass the walk; the first refusal is the answer); `detach` when nothing in
    # the value refers to a binding of a function: its under holds no lifetime level (its floor is none) and the type
    # holds no loans.
    for name in ["send", "sync"]:
        out.append(
            builder.implement_interface(
                builder.use("owned"),
                builder.field(builder.use("values"), name + "_interface"),
                entry(
                    name,
                    body(
                        builder,
                        builder.if_only(
                            inner_field(builder, name), return_method(builder, target_builder.thread_yes(builder))
                        ),
                        builder.if_only(
                            builder.equal(builder.field(inner_field(builder, "elements"), "len"), builder.int_of(0)),
                            return_method(
                                builder,
                                target_builder.thread_no(
                                    builder,
                                    outer(builder),
                                    builder.string(
                                        "not declared " + name + " by its constructor (destructor.type_thread declares"
                                        " it; a container derives it from its element types)"
                                    ),
                                ),
                            ),
                        ),
                        builder.foreach(
                            inner_field(builder, "elements"),
                            "__element",
                            builder.sequence(
                                builder.let(
                                    "__element_result",
                                    builder.call(
                                        builder.lower(builder.field(builder.use("values"), name + "_check")),
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry("type", builder.use("__element")),
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.match_eresult(
                                        builder.use("__element_result"),
                                        "__accepted",
                                        builder.module_builder.as_(
                                            builder.boolean(False), builder.module_builder.types_bool()
                                        ),
                                        builder.module_builder.as_(
                                            builder.boolean(True), builder.module_builder.types_bool()
                                        ),
                                    ),
                                    return_method(builder, builder.use("__element_result")),
                                ),
                            ),
                        ),
                        builder.return_(target_builder.thread_yes(builder)),
                    ),
                ),
            )
        )
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            builder.field(builder.use("values"), "detach_interface"),
            entry(
                "detach",
                body(
                    builder,
                    builder.let("__under_floor", _floor_of(builder, inner_field(builder, "under"), builder.tuple())),
                    builder.if_only(
                        builder.field(builder.use("__under_floor"), "is_some"),
                        return_method(
                            builder,
                            target_builder.thread_no(
                                builder,
                                outer(builder),
                                builder.concatenate(
                                    builder.string("holds a level "),
                                    to_string(
                                        builder,
                                        builder.field(builder.field(builder.use("__under_floor"), "value"), "level"),
                                    ),
                                    builder.string(
                                        " reference of a lifetime set: it is tied to the function's bindings"
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(builder.field(inner_field(builder, "loans"), "len"), builder.int_of(0))
                        ),
                        return_method(
                            builder,
                            target_builder.thread_no(
                                builder,
                                outer(builder),
                                builder.string("holds loans on bindings of the function: it may not outlive them"),
                            ),
                        ),
                    ),
                    builder.return_(target_builder.thread_yes(builder)),
                ),
            ),
        )
    )
    bind_wrapping(
        builder,
        out,
        "owned",
        "owned",
        inner_field(builder, "under"),
        lambda inner, result_type, initial: _owned_binding_new(builder, inner, outer(builder), result_type),
        slot=slot_retagged(builder, inner_field(builder, "under")),
    )
    # An owned value that is not bound is a temporary: used as the receiver of a field access or a method call, it
    # would be consumed as its under type and never destroyed, so that is refused (the fields are the under type's,
    # for type queries).
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("owned temporary ("),
                                type_description(builder, inner_field(builder, "under")),
                                builder.string(") used directly: bind it or pass it where an owned value is taken"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # Assigning to a place of the owned type itself is assigning to a raw place (a pointer's element, a global, a
    # part of one): refused, as reading one whole is (the target's raw place refusal: `element_use`/`element_take`
    # are the operations). An owned binding is assigned through its reference (`owned_reference`), an element in a
    # container's storage or a place a mutable borrow points at through the borrow (lifetimes' `replace_in_place`).
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            builder.module_builder.eval_aspect_set(),
            entry("set", target_builder.raw_place_refused(builder, outer(builder))),
        )
    )
    # An owned value as the element of a compiler container (a dynamic list, array or map) has no owner binding to
    # borrow from: the lifetimes tracker knows no root for it, so such an element cannot be used; the ecosystem
    # containers (vec, map, set) hand out borrows with the container's provenance instead.
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            builder.module_builder.eval_aspect_element_use_dynamic(),
            entry(
                "element_use_dynamic",
                body(
                    builder,
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("owned value ("),
                                type_description(builder, inner_field(builder, "under")),
                                builder.string(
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
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            builder.use("element_aspect"),
            entry(
                "use",
                body(
                    builder,
                    builder.let(
                        "mutable_type",
                        host_call_record(
                            builder,
                            "host_mutable",
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("type", outer(builder)),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            reference_make_in_method(
                                builder,
                                inner_field(builder, "under"),
                                argument(builder, "cv"),
                                borrow_kind(builder, True),
                                builder.use("mutable_type"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "put",
                body(
                    builder,
                    builder.let(
                        "owned_value",
                        unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "under_value",
                        retag_in_method(
                            builder, builder.use("owned_value"), inner_field(builder, "under"), code_value_type(builder)
                        ),
                    ),
                    builder.let(
                        "under_place",
                        retag_in_method(
                            builder, argument(builder, "place"), inner_field(builder, "under"), code_value_type(builder)
                        ),
                    ),
                    # the under's own put: an under that drops (a composite holding owned values) fills its parts'
                    # places, which hold none
                    builder.return_(
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "element_put_function")),
                            record_xx_loc(
                                builder,
                                entry("place", builder.use("under_place")),
                                entry("cv", builder.use("under_value")),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "take",
                body(
                    builder,
                    builder.let(
                        "under_value",
                        retag_in_method(
                            builder, argument(builder, "cv"), inner_field(builder, "under"), code_value_type(builder)
                        ),
                    ),
                    builder.return_(
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.module_builder.as_(
                                construct(builder, "owned_adopt", entry("owned", outer(builder))),
                                builder.module_builder.eval_type(),
                            ),
                            builder.use("under_value"),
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
    out.append(
        builder.implement_interface(
            builder.use("owned"),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    loans_release(builder, _loans_of(builder, outer(builder))),
                    builder.let(
                        "__temporary_bound",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                target_builder.aspect_of_type(
                                    builder, xx(builder), outer(builder), builder.module_builder.eval_aspect_bind()
                                ),
                                record_xx_loc(builder, entry("cv", argument(builder, "cv"))),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.let(
                        "__temporary_drop",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type(builder),
                                "drop",
                                builder.field(builder.use("__temporary_bound"), "binding"),
                                record_xx_loc(builder),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            concatenate_in_method(
                                builder,
                                builder.field(builder.use("__temporary_bound"), "code"),
                                builder.use("__temporary_drop"),
                                code_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _owned_leveled(builder, out):
    """`owned_leveled`: `destructor.leveled({type, set, level})`, an owned type at a lifetime level (lifetimes.atz's
    sets): the owned type `inner` with every aspect delegated to it (so its values are `inner`'s values: owned,
    destroyed the same way, with the same fields and methods), except that its bindings take `level` in `set` from the
    moment they bind, and a reference to such a binding is `L<level>` of the under. It is made from an owned value
    of `inner` (a temporary: `make() as leveled`), which it takes over."""
    out.append(
        builder.implement_interface(
            builder.use("owned_leveled"),
            object_type(builder, "leveled_interface"),
            entry("inner", inner_field(builder, "inner")),
            entry("set", inner_field(builder, "set")),
            entry("level", inner_field(builder, "level")),
        )
    )
    self_type(
        builder,
        out,
        "owned_leveled",
        builder.concatenate(
            builder.string("L"),
            to_string(builder, inner_field(builder, "level")),
            builder.string(" "),
            type_description(builder, inner_field(builder, "inner")),
        ),
        dispatch(
            builder,
            [
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                lower_use(builder, "leveled_interface_id"),
                builder.lower(builder.field(builder.use("values"), "detach_id")),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "inner"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    and_bool(
                        builder,
                        is_equal(builder, xx(builder), inner_field(builder, "inner"), argument(builder, "source_type")),
                        _loans_cover(
                            builder,
                            _loans_of(builder, argument(builder, "source_type")),
                            _loans_of(builder, inner_field(builder, "inner")),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                ok_code_value(
                    builder, retag_in_method(builder, argument(builder, "cv"), outer(builder), code_value_type(builder))
                )
            ),
        ),
        builder.not_(has_aspect(builder, xx(builder), argument(builder, "dest_type"), "owned_adopt_interface")),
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
                        builder.string("leveled owned value used as "),
                        type_description(builder, argument(builder, "dest_type")),
                        builder.string(": borrow it through a binding or move() it into an owned parameter"),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "leveled_interface"),
                    and_bool(
                        builder,
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "inner"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "leveled_interface", "inner"),
                        ),
                        and_bool(
                            builder,
                            builder.equal(
                                inner_field(builder, "level"),
                                aspect_call(
                                    builder, xx(builder), argument(builder, "other"), "leveled_interface", "level"
                                ),
                            ),
                            same_set(
                                builder,
                                inner_field(builder, "set"),
                                aspect_call(
                                    builder, xx(builder), argument(builder, "other"), "leveled_interface", "set"
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # A leveled value lives at a level of a function's lifetime set: it never detaches from the function (values.atz's
    # `detach_interface`); `send` and `sync` are the inner owned type's (delegated above).
    out.append(
        builder.implement_interface(
            builder.use("owned_leveled"),
            builder.field(builder.use("values"), "detach_interface"),
            entry(
                "detach",
                target_builder.thread_no(
                    builder,
                    outer(builder),
                    builder.concatenate(
                        builder.string("lives at level "),
                        to_string(builder, inner_field(builder, "level")),
                        builder.string(
                            " of a lifetime set of the function: it may not outlive the function's bindings"
                        ),
                    ),
                ),
            ),
        )
    )
    bind_wrapping(
        builder,
        out,
        "owned_leveled",
        "owned",
        _under_of(builder, inner_field(builder, "inner")),
        lambda inner, result_type, initial: _owned_binding_new(builder, inner, outer(builder), result_type),
        slot=slot_retagged(builder, _under_of(builder, inner_field(builder, "inner"))),
    )


def _owned_reference(builder, out):
    bind_result_type = builder.module_builder.types_bind_result()
    # Kept past a call (values.atz's `escape_aspect`: a coroutine frame by value), it would keep the binding borrowed
    # for as long as the frame lives.
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.field(builder.use("values"), "escape_aspect"),
            entry("escape", escape_refused(builder, outer(builder))),
        )
    )
    # A reference is the borrow itself (values.atz's `leaves_aspect`): a target refuses to return one from a function.
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.field(builder.use("values"), "leaves_aspect"),
            entry(
                "leaves",
                builder.eresult_error(
                    builder.tuple(),
                    argument(builder, "loc"),
                    builder.concatenate(
                        builder.string("function returns a borrow ("),
                        type_description(builder, outer(builder)),
                        builder.string(") of its own "),
                        type_description(builder, inner_field(builder, "owned")),
                        builder.string(": return an owned value (move() it out) or a borrow of a parameter"),
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            object_type(builder, "owned_reference_interface"),
            entry("owned", inner_field(builder, "owned")),
            entry("inner", inner_field(builder, "inner")),
            entry("setter", inner_field(builder, "setter")),
            entry("moved", inner_field(builder, "moved")),
            entry("id", inner_field(builder, "id")),
            entry("level_records", inner_field(builder, "level_records")),
        )
    )

    def use_(kind, result_inner_type):
        return unwrap_method(builder, _owner_use(builder, kind), result_inner_type)

    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.field(builder.use("values"), "plain_aspect"),
            entry(
                "plain",
                body(
                    builder,
                    builder.if_only(
                        inner_field(builder, "moved"),
                        return_method(builder, error_code_value(builder, loc(builder), "use of a moved owned value")),
                    ),
                    builder.let("__use", use_(borrow_kind(builder, False), code_value_type(builder))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder, argument(builder, "cv"), _reference_under(builder), code_value_type(builder)
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # The view: the owned value as a plain value of its owner type (what a borrow of it, or of a composite holding
    # it, carries): the under's view when it has one (a composite's parts viewed), nothing moved. No use is recorded:
    # the borrow taking the view records its own.
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.field(builder.use("values"), "view_aspect"),
            entry(
                "view",
                body(
                    builder,
                    builder.if_only(
                        inner_field(builder, "moved"),
                        return_method(builder, error_code_value(builder, loc(builder), "use of a moved owned value")),
                    ),
                    *_view_under(builder),
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                builder.use("under_view"),
                                inner_field(builder, "owned"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    self_type(
        builder,
        out,
        "owned_reference",
        builder.concatenate(builder.string("reference to "), type_description(builder, inner_field(builder, "owned"))),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), drop_aspect_id(builder)),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "owned_reference_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "owner_reference_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                *[
                    (
                        builder.equal(
                            argument(builder, "key"),
                            builder.lower(builder.field(builder.use("values"), aspect_id_name)),
                        ),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for aspect_id_name in ["leaves_aspect_id", "escape_aspect_id", "plain_aspect_id", "view_aspect_id"]
                ],
                borrow_union_dispatch(
                    builder,
                    _reference_under(builder),
                    borrow_kind(builder, True),
                    origin_of(
                        builder, root_reference(builder, inner_field(builder, "id"), inner_field(builder, "setter"))
                    ),
                    empty_path(builder),
                    builder.option_none(int_type(builder)),
                    builder.list_new(lower_use(builder, "loan_type")),
                ),
            ],
            builder.if_else(
                inner_field(builder, "moved"),
                builder.option_none(builder.module_builder.types_aspect()),
                type_aspect(builder, xx(builder), _reference_under(builder), argument(builder, "key")),
            ),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        # A reference to an owned value casts to a borrow type over its under (a shared or mutable borrow of the
        # binding), to a level type `L<i>` over it (lifetimes' sets: the binding takes level i, once) and nothing
        # else: as the plain under it could outlive the binding. An owned local's (`destructor.local`: its under does
        # not drop, its destroy does nothing) also reads as a copy of its value (a shared use of the binding).
        or_bool(
            builder,
            is_equal(builder, xx(builder), inner_field(builder, "owned"), argument(builder, "dest_type")),
            builder.if_else(
                inner_field(builder, "moved"),
                builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                or_bool(
                    builder,
                    or_bool(
                        builder,
                        _borrow_destination(builder, argument(builder, "dest_type"), _reference_under(builder)),
                        _level_type_destination(builder, argument(builder, "dest_type"), _reference_under(builder)),
                    ),
                    _copy_destination(builder, argument(builder, "dest_type")),
                ),
            ),
        ),
        body(
            builder,
            # Where the owned value itself is taken (an owned parameter, a return, a store), it moves out of the
            # binding (the default move), into a type holding its loans only.
            builder.if_only(
                is_equal(builder, xx(builder), inner_field(builder, "owned"), argument(builder, "dest_type")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            _loans_cover(
                                builder,
                                _loans_of(builder, inner_field(builder, "owned")),
                                _loans_of(builder, argument(builder, "dest_type")),
                            )
                        ),
                        return_method(builder, _loans_error(builder, argument(builder, "dest_type"))),
                    ),
                    *_moving(
                        builder,
                        inner_field(builder, "setter"),
                        argument(builder, "cv"),
                        inner_field(builder, "owned"),
                        code_value_type(builder),
                    ),
                    return_method(builder, ok_code_value(builder, builder.use("moved_value"))),
                ),
            ),
            builder.if_only(
                _borrow_destination(builder, argument(builder, "dest_type"), _reference_under(builder)),
                builder.sequence(
                    builder.let("borrow_kind", borrow_field(builder, argument(builder, "dest_type"), "kind")),
                    builder.let("__use", use_(builder.use("borrow_kind"), code_value_type(builder))),
                    builder.let("destination_under", borrow_field(builder, argument(builder, "dest_type"), "under")),
                    # the borrow is the address of the binding's place: over the under itself or what it reads as
                    # (an owner's under: the same place), or over a type it converts to (an upcast: the converted
                    # value's place), the binding as the root
                    builder.let(
                        "borrow_value",
                        builder.if_else(
                            or_bool(
                                builder,
                                is_equal(
                                    builder, xx(builder), _reference_under(builder), builder.use("destination_under")
                                ),
                                is_owner_over(builder, _reference_under(builder), builder.use("destination_under")),
                            ),
                            unwrap_code_value_method(
                                builder,
                                reference_make_call(
                                    builder,
                                    _reference_under(builder),
                                    argument(builder, "cv"),
                                    builder.use("borrow_kind"),
                                ),
                            ),
                            builder.module_builder.labeled(
                                "__viewed_borrow",
                                builder.sequence(
                                    *_view_under(builder),
                                    builder.module_builder.return_to(
                                        "__viewed_borrow",
                                        unwrap_code_value_method(
                                            builder,
                                            reference_make_call(
                                                builder,
                                                builder.use("destination_under"),
                                                unwrap_code_value_method(
                                                    builder,
                                                    cast_value(
                                                        builder,
                                                        xx(builder),
                                                        loc(builder),
                                                        builder.use("destination_under"),
                                                        builder.use("under_view"),
                                                    ),
                                                ),
                                                builder.use("borrow_kind"),
                                            ),
                                        ),
                                    ),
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
                                builder.use("borrow_value"),
                                borrow_type(
                                    builder,
                                    builder.use("borrow_kind"),
                                    builder.use("destination_under"),
                                    borrow_field(builder, argument(builder, "dest_type"), "owned"),
                                    builder.boolean(True),
                                    origin_of(
                                        builder,
                                        root_reference(
                                            builder, inner_field(builder, "id"), inner_field(builder, "setter")
                                        ),
                                    ),
                                    empty_path(builder),
                                    cast_held(
                                        builder,
                                        builder.use("borrow_kind"),
                                        root_reference(
                                            builder, inner_field(builder, "id"), inner_field(builder, "setter")
                                        ),
                                        empty_path(builder),
                                        code_value_type(builder),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                _level_type_destination(builder, argument(builder, "dest_type"), _reference_under(builder)),
                builder.sequence(
                    builder.let(
                        "level_set",
                        aspect_call(
                            builder, xx(builder), argument(builder, "dest_type"), "level_type_interface", "set"
                        ),
                    ),
                    builder.let(
                        "level_number",
                        aspect_call(
                            builder, xx(builder), argument(builder, "dest_type"), "level_type_interface", "level"
                        ),
                    ),
                    builder.let(
                        "level_under",
                        aspect_call(
                            builder, xx(builder), argument(builder, "dest_type"), "level_type_interface", "under"
                        ),
                    ),
                    builder.let("__use", use_(borrow_kind(builder, False), code_value_type(builder))),
                    # the owned binding as the reference's handle leads to it now: its levels are the binding's, not
                    # the reference's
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
                                        "lifetime: the owned binding of this reference is no longer in scope",
                                    ),
                                ),
                            ),
                            entry("some", reinterpret(builder, builder.use("__owner_found"), "owned_binding")),
                        ),
                    ),
                    *_level_find(
                        builder,
                        builder.call_method(builder.use("__owner"), "level_records", builder.tuple()),
                        builder.use("level_set"),
                        "__level_found",
                    ),
                    builder.if_else(
                        builder.field(builder.use("__level_found"), "found", "is_some"),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.field(builder.use("__level_found"), "found", "value", "level"),
                                    builder.use("level_number"),
                                )
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("lifetime: this owner already has level "),
                                        to_string(
                                            builder,
                                            builder.field(builder.use("__level_found"), "found", "value", "level"),
                                        ),
                                        builder.string(", it cannot also be level "),
                                        to_string(builder, builder.use("level_number")),
                                    ),
                                ),
                            ),
                        ),
                        builder.sequence(
                            # the level holds a shared borrow of the binding: no mutable borrow (an assignment
                            # through one) while a reference at this level is alive
                            builder.let(
                                "__held_borrow", builder.call_method(tracker(builder), "next_id", builder.tuple())
                            ),
                            builder.let(
                                "__held_registration",
                                unwrap_method(
                                    builder,
                                    builder.call_method(
                                        tracker(builder),
                                        "borrow",
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry(
                                                "root",
                                                root_reference(
                                                    builder, inner_field(builder, "id"), inner_field(builder, "setter")
                                                ),
                                            ),
                                            entry("path", empty_path(builder)),
                                            entry("kind", borrow_kind(builder, False)),
                                            entry("id", builder.use("__held_borrow")),
                                            entry("via", builder.list_new(int_type(builder))),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.let("__levels_new", _levels_none(builder)),
                            builder.foreach(
                                builder.call_method(builder.use("__owner"), "level_records", builder.tuple()),
                                "__level_old",
                                builder.push(builder.use("__levels_new"), builder.use("__level_old")),
                            ),
                            builder.push(
                                builder.use("__levels_new"),
                                _level_record(
                                    builder,
                                    builder.use("level_set"),
                                    builder.use("level_number"),
                                    builder.list_new(int_type(builder), builder.use("__held_borrow")),
                                ),
                            ),
                            # the binding again, as the borrow's registration left it (it holds the stake now): the
                            # level is added to that
                            builder.let(
                                "__owner_staked",
                                reinterpret(
                                    builder,
                                    builder.field(
                                        target_builder.setter_get(builder, inner_field(builder, "setter")), "value"
                                    ),
                                    "owned_binding",
                                ),
                            ),
                            builder.let(
                                "__set",
                                setter_set(
                                    builder,
                                    inner_field(builder, "setter"),
                                    _owned_binding(
                                        builder,
                                        builder.call_method(builder.use("__owner_staked"), "inner", builder.tuple()),
                                        inner_field(builder, "owned"),
                                        builder.call_method(builder.use("__owner_staked"), "moved", builder.tuple()),
                                        builder.call_method(builder.use("__owner_staked"), "state", builder.tuple()),
                                        inner_field(builder, "id"),
                                        builder.use("__levels_new"),
                                    ),
                                    builder.boolean(True),
                                ),
                            ),
                        ),
                    ),
                    # the level reference is the address of the binding's place: over the under itself, or over a
                    # type it converts to (the converted value's place)
                    builder.let(
                        "reference_value",
                        retag_in_method(
                            builder, argument(builder, "cv"), _reference_under(builder), code_value_type(builder)
                        ),
                    ),
                    builder.let(
                        "borrow_value",
                        builder.if_else(
                            is_equal(builder, xx(builder), _reference_under(builder), builder.use("level_under")),
                            unwrap_code_value_method(
                                builder,
                                reference_make_call(
                                    builder,
                                    builder.use("level_under"),
                                    builder.use("reference_value"),
                                    borrow_kind(builder, False),
                                ),
                            ),
                            unwrap_code_value_method(
                                builder,
                                reference_make_call(
                                    builder,
                                    builder.use("level_under"),
                                    unwrap_code_value_method(
                                        builder,
                                        cast_value(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            builder.use("level_under"),
                                            builder.use("reference_value"),
                                        ),
                                    ),
                                    borrow_kind(builder, False),
                                ),
                            ),
                        ),
                    ),
                    # the reference carries the binding's provenance in its view (a shared borrow of the under rooted
                    # here, holding the cast's reservation): leaving, escaping, being carried out of a block or
                    # passed to a call is checked for the level reference as for the borrow
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                builder.use("borrow_value"),
                                host_call_record(
                                    builder,
                                    "host_level_view",
                                    entry("set", builder.use("level_set")),
                                    entry("index", builder.use("level_number")),
                                    entry("under", builder.use("level_under")),
                                    entry(
                                        "view",
                                        level_view(
                                            builder,
                                            builder.use("level_under"),
                                            builder.if_else(
                                                is_equal(
                                                    builder,
                                                    xx(builder),
                                                    _reference_under(builder),
                                                    builder.use("level_under"),
                                                ),
                                                builder.option_some(eval_type(builder), inner_field(builder, "owned")),
                                                builder.option_none(eval_type(builder)),
                                            ),
                                            root_reference(
                                                builder, inner_field(builder, "id"), inner_field(builder, "setter")
                                            ),
                                            code_value_type(builder),
                                        ),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            # an owned local's copy: its value, then the under's conversion to the destination
            builder.if_only(
                _copy_destination(builder, argument(builder, "dest_type")),
                builder.sequence(
                    builder.let("__use", use_(borrow_kind(builder, False), code_value_type(builder))),
                    builder.let(
                        "copy_value",
                        retag_in_method(
                            builder, argument(builder, "cv"), _reference_under(builder), code_value_type(builder)
                        ),
                    ),
                    builder.if_only(
                        is_equal(builder, xx(builder), _reference_under(builder), argument(builder, "dest_type")),
                        return_method(builder, ok_code_value(builder, builder.use("copy_value"))),
                    ),
                    return_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "dest_type"),
                            builder.use("copy_value"),
                        ),
                    ),
                ),
            ),
            builder.return_(cast_to_panic(builder)),
        ),
        # equal to another reference to an owned value of the same under
        builder.if_else(
            inner_field(builder, "moved"),
            builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
            and_bool(
                builder,
                has_aspect(builder, xx(builder), argument(builder, "other"), "owned_reference_interface"),
                is_equal(
                    builder,
                    xx(builder),
                    _reference_under(builder),
                    _under_of(
                        builder,
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "owned_reference_interface", "owned"
                        ),
                    ),
                ),
            ),
        ),
    )
    # the owner this reference refers to (lifetimes' `owner_reference_interface`: reached from a root, it is a borrow of
    # it)
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            object_type(builder, "owner_reference_interface"),
            entry("owner", inner_field(builder, "owned")),
        )
    )
    # Fields: the sys keys' `raw` (lifetimes' `borrow_raw`: the plain under, unchecked) and `forget`, `.move()` and
    # `.drop()` first;
    # every other field is the under type's, given this reference's provenance (an owned part's reference becomes a
    # borrow of it at this root: `host_wrap`).
    delegate_field(
        builder,
        out,
        "owned_reference",
        lambda: _reference_under(builder),
        "owned value has no fields",
        wrap=lambda result: wrap_in_method(
            builder,
            result,
            borrow_kind(builder, True),
            origin_of(builder, root_reference(builder, inner_field(builder, "id"), inner_field(builder, "setter"))),
            empty_path(builder),
            argument(builder, "key"),
            builder.option_none(int_type(builder)),
            builder.list_new(lower_use(builder, "loan_type")),
            code_value_type(builder),
        ),
        prelude=[
            builder.if_only(
                inner_field(builder, "moved"),
                return_method(builder, error_code_value(builder, loc(builder), "use of a moved owned value")),
            ),
            builder.if_only(
                is_raw_key(builder, argument(builder, "key")),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        raw_method(
                            builder,
                            _reference_under(builder),
                            argument(builder, "value"),
                            origin_of(
                                builder,
                                root_reference(builder, inner_field(builder, "id"), inner_field(builder, "setter")),
                            ),
                            empty_path(builder),
                            builder.option_none(int_type(builder)),
                        ),
                    ),
                ),
            ),
            *[
                builder.if_only(
                    (
                        builder.equal(
                            argument(builder, "key"),
                            builder.module_builder.as_(
                                builder.lower(builder.use("forget_key")), builder.module_builder.types_constkey()
                            ),
                        )
                        if key == "forget"
                        else target_builder.key_equals(builder, argument(builder, "key"), key)
                    ),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    construct(
                                        builder,
                                        object_name,
                                        entry("ref", outer(builder)),
                                        entry("self", argument(builder, "value")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
                for key, object_name in [
                    ("move", "owned_move"),
                    ("forget", "owned_forget"),
                    ("drop", "owned_drop"),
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
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    *_assign_checks(builder, inner_field(builder, "owned"), _reference_under(builder)),
                    builder.let(
                        "__current_binding",
                        builder.match_of(
                            target_builder.setter_get(builder, inner_field(builder, "setter")),
                            "__got_binding",
                            None,
                            entry(
                                "none",
                                return_method(
                                    builder,
                                    error_code_value(
                                        builder,
                                        loc(builder),
                                        "assignment to an owned binding that is no longer in scope",
                                    ),
                                ),
                            ),
                            entry("some", reinterpret(builder, builder.use("__got_binding"), "owned_binding")),
                        ),
                    ),
                    builder.let(
                        "__moved", builder.call_method(builder.use("__current_binding"), "moved", builder.tuple())
                    ),
                    # the binding's tracker state without the borrows of itself its levels hold (a moved binding holds
                    # no levels)
                    builder.let(
                        "__state",
                        _levels_unstaked(
                            builder,
                            builder.call_method(builder.use("__current_binding"), "level_records", builder.tuple()),
                            builder.call_method(builder.use("__current_binding"), "state", builder.tuple()),
                        ),
                    ),
                    builder.let("__id", builder.call_method(builder.use("__current_binding"), "id", builder.tuple())),
                    builder.if_only(
                        builder.not_(builder.use("__moved")),
                        builder.sequence(
                            _loans_release(
                                builder, builder.call_method(builder.use("__current_binding"), "owned", builder.tuple())
                            ),
                            _levels_release(
                                builder,
                                builder.call_method(builder.use("__current_binding"), "level_records", builder.tuple()),
                                target_builder.fail_return(builder),
                            ),
                        ),
                    ),
                    builder.let(
                        "__root_drop",
                        root_drop_in_method(builder, builder.use("__state"), "reassigned", code_value_type(builder)),
                    ),
                    builder.let(
                        "old_destroy_code",
                        builder.if_else(
                            builder.use("__moved"),
                            code_none(builder, loc(builder)),
                            _destroy_in_method(
                                builder,
                                inner_field(builder, "owned"),
                                argument(builder, "target"),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                    _assign_store(builder, _reference_under(builder), argument(builder, "target")),
                    builder.let(
                        "__live",
                        setter_set(
                            builder,
                            inner_field(builder, "setter"),
                            _owned_binding(
                                builder,
                                builder.call_method(builder.use("__current_binding"), "inner", builder.tuple()),
                                # the assigned value's type (its loans); a plain value assigned to an owned local
                                # holds none
                                builder.if_else(
                                    is_equal(
                                        builder,
                                        xx(builder),
                                        inner_field(builder, "owned"),
                                        code_value_value_type(builder, argument(builder, "value")),
                                    ),
                                    code_value_value_type(builder, argument(builder, "value")),
                                    inner_field(builder, "owned"),
                                ),
                                builder.boolean(False),
                                builder.use("__state"),
                                builder.use("__id"),
                                _level_new(builder, inner_field(builder, "owned"), code_value_type(builder)),
                            ),
                            builder.use("__moved"),
                        ),
                    ),
                    builder.let(
                        "assign_code",
                        concatenate_in_method(
                            builder,
                            builder.field(builder.use("bound"), "code"),
                            builder.use("old_destroy_code"),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_no_value(
                                builder,
                                concatenate_in_method(
                                    builder,
                                    builder.use("assign_code"),
                                    code_value_code(builder, builder.use("stored")),
                                    code_value_type(builder),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.module_builder.eval_aspect_bind(),
            # Binding a reference moves the owned value into the new binding (the default move).
            entry(
                "bind",
                body(
                    builder,
                    *_moving(
                        builder,
                        inner_field(builder, "setter"),
                        argument(builder, "cv"),
                        inner_field(builder, "owned"),
                        bind_result_type,
                    ),
                    builder.let(
                        "bind_aspect",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            inner_field(builder, "owned"),
                            builder.module_builder.eval_aspect_bind(),
                        ),
                    ),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_bind(),
                            "bind",
                            builder.field(builder.use("bind_aspect"), "value"),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("cv", builder.use("moved_value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owned_reference"),
            builder.use("drop_aspect"),
            entry("drop", builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
        )
    )
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    # `move` yields the owned value (holding its loans), `forget` the plain under value (its loans end), `drop`
    # destroys the value now (the moved value bound in a scope that ends at once); all mark the binding moved, none
    # while the binding is borrowed.
    for object_name, description, result, drop, ends_loans in [
        ("owned_move", "owned move", builder.use("owned"), False, False),
        ("owned_forget", "owned forget", _under_of(builder, builder.use("owned")), False, True),
        ("owned_drop", "owned drop", builder.use("owned"), True, False),
    ]:
        _move_like(builder, out, object_name, description, result, no, drop, ends_loans)


def _moving(builder, setter, code_value, result, result_type, ends_loans=False):
    """Statements moving an owned binding out through its reference, `setter` the handle to the binding, `code_value`
    the value moved (the module function `owned_moving`; `ends_loans` where the move ends the loans the owned value
    holds): `owned` is the binding's owned type, `moved_value` is `code_value` retagged to `result` (an
    expression that may read `owned`), their errors leaving the method with an eresult of `result_type`."""
    return [
        builder.let(
            "owned",
            unwrap_method(
                builder,
                target_builder.module_function_call(
                    builder,
                    _owned_moving(builder),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("setter", setter),
                    entry("ends_loans", builder.boolean(ends_loans)),
                ),
                result_type,
            ),
        ),
        builder.let("moved_value", retag_in_method(builder, code_value, result, result_type)),
    ]


def _owned_moving(builder):
    """The module function moving an owned binding out through its reference (`_moving`): the binding as the handle
    `setter` leads to it now (`__moving`: its moved flag, tracker state and levels are the binding's, not the
    reference's) is marked moved (the loans its owned value holds ended first where `ends_loans`, then its levels
    released, ending the borrows of itself they hold, then the binding read again as the releases left it; refused
    while borrowed); the result is the binding's owned type."""

    def make():
        def fail(message):
            return return_method(
                builder, builder.eresult_error(eval_type(builder), loc(builder), builder.string(message))
            )

        def moving(name):
            return builder.call_method(builder.use("__moving"), name, builder.tuple())

        def released(name):
            return builder.call_method(builder.use("__moving_released"), name, builder.tuple())

        return body(
            builder,
            builder.let(
                "__moving",
                builder.match_of(
                    target_builder.setter_get(builder, argument(builder, "setter")),
                    "__moving_found",
                    None,
                    entry("none", fail("owned value moved out of a binding that is no longer in scope")),
                    entry("some", reinterpret(builder, builder.use("__moving_found"), "owned_binding")),
                ),
            ),
            builder.if_only(moving("moved"), fail("owned value already moved")),
            builder.let("owned", moving("owned")),
            builder.let("id", moving("id")),
            builder.let("level_records", moving("level_records")),
            builder.if_only(argument(builder, "ends_loans"), _loans_release(builder, builder.use("owned"))),
            _levels_release(builder, builder.use("level_records"), fail_result(builder, eval_type(builder))),
            # the binding again, as the releases left it (a tracker registration or release in them lands in the
            # binding through its handle, never in `__moving`): what is marked moved is that
            builder.let(
                "__moving_released",
                reinterpret(
                    builder,
                    builder.field(target_builder.setter_get(builder, argument(builder, "setter")), "value"),
                    "owned_binding",
                ),
            ),
            # the binding's tracker state without the borrows of itself its levels hold
            builder.let("moving_state", _levels_unstaked(builder, builder.use("level_records"), released("state"))),
            builder.let(
                "__root_drop",
                root_drop_in_method(builder, builder.use("moving_state"), "moved", eval_type(builder)),
            ),
            builder.let(
                "__moved",
                setter_set(
                    builder,
                    argument(builder, "setter"),
                    _owned_binding(
                        builder,
                        released("inner"),
                        builder.use("owned"),
                        builder.boolean(True),
                        builder.use("moving_state"),
                        builder.use("id"),
                        _levels_none(builder),
                    ),
                    builder.boolean(True),
                ),
            ),
            builder.return_(builder.eresult_ok(eval_type(builder), builder.use("owned"))),
        )

    return target_builder.module_function(
        builder,
        "owned_moving",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("setter", lambda: setter_type(builder)),
            ("ends_loans", lambda: bool_type(builder)),
        ],
        lambda: builder.module_builder.call(builder.module_builder.types_eresult(), eval_type(builder)),
        make,
    )


def _move_like(builder, out, object_name, description, result, no, drop, ends_loans):
    self_type(
        builder,
        out,
        object_name,
        builder.string(description),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("reference", inner_field(builder, "ref")),
                    *_moving(
                        builder,
                        aspect_call(
                            builder, xx(builder), builder.use("reference"), "owned_reference_interface", "setter"
                        ),
                        inner_field(builder, "self"),
                        result,
                        code_value_type(builder),
                        ends_loans=ends_loans,
                    ),
                    (
                        builder.return_(
                            ok_code_value(
                                builder,
                                staged_in(
                                    builder,
                                    builder.sequence(
                                        builder.let("__dropped", graft(builder, builder.use("moved_value")))
                                    ),
                                ),
                            )
                        )
                        if drop
                        else builder.return_(ok_code_value(builder, builder.use("moved_value")))
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _adopting_type(builder, out):
    """`own`: the adopting type over an owned type. Casting an `under` value to `own` yields it as the owned value
    (the cast's result has the owned type, not `own`): the one way ownership is taken, and one that must be
    named. Casting an owned value (a temporary or a binding's `move()`) of another owned type whose under converts
    to this one's transfers the ownership (a handle downcast): no raw value appears. A binding's reference or a
    container's borrow is not adopted: the value already has an owner (`move()` it, or `forget()` it where
    ownership really leaves the tracked bindings)."""
    out.append(
        builder.implement_interface(
            builder.use("owned_adopt"),
            object_type(builder, "owned_adopt_interface"),
            entry("owned", inner_field(builder, "owned")),
        )
    )
    self_type(
        builder,
        out,
        "owned_adopt",
        builder.concatenate(builder.string("own "), type_description(builder, inner_field(builder, "owned"))),
        dispatch(
            builder,
            [lower_use(builder, "owned_adopt_interface_id")],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "source_type"), "owned_interface"),
                return_method(
                    builder,
                    and_bool(
                        builder,
                        _loans_cover(
                            builder,
                            _loans_of(builder, argument(builder, "source_type")),
                            _loans_of(builder, inner_field(builder, "owned")),
                        ),
                        type_can_cast_from(
                            builder,
                            xx(builder),
                            loc(builder),
                            _under_of(builder, inner_field(builder, "owned")),
                            _under_of(builder, argument(builder, "source_type")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                type_can_cast_from(
                    builder,
                    xx(builder),
                    loc(builder),
                    _under_of(builder, inner_field(builder, "owned")),
                    argument(builder, "source_type"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(builder, error_code_value(builder, loc(builder), "own: the value to own is missing")),
            ),
            builder.let("value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.let(
                "source_under",
                builder.if_else(
                    has_aspect(builder, xx(builder), builder.use("value_type"), "owned_interface"),
                    retag_in_method(
                        builder,
                        argument(builder, "cv"),
                        _under_of(builder, builder.use("value_type")),
                        code_value_type(builder),
                    ),
                    argument(builder, "cv"),
                ),
            ),
            builder.let(
                "under_value",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        _under_of(builder, inner_field(builder, "owned")),
                        builder.use("source_under"),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    retag_in_method(
                        builder, builder.use("under_value"), inner_field(builder, "owned"), code_value_type(builder)
                    ),
                )
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "owned_adopt_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "owned"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "owned_adopt_interface", "owned"),
                    ),
                )
            ),
        ),
    )


# ---- what a library storing values of these types needs (the aggregate libraries) ----


def refuse_borrow_part(builder, label, what, type_, fail):
    """Host statement in a module binding `destructor`: the stored field or element type `type_` (`what` names it, an
    expression) may not be a borrow type: a stored reference carries a lifetime level (lifetimes.set's `at`);
    `fail(msg)` leaves with the error."""
    return builder.if_only(
        has_aspect_type(
            builder,
            xx(builder),
            type_,
            builder.lower(builder.field(builder.use("destructor"), "borrow_type_interface")),
        ),
        fail(
            builder.concatenate(
                builder.string(label + ": "),
                what,
                builder.string(" is "),
                type_description(builder, type_),
                builder.string(", a borrow type; a stored reference carries a lifetime level (lifetimes.set's at)"),
            )
        ),
    )


def floor_none(builder):
    """The empty level floor (destructor's `floor_type`), in a module binding `destructor`."""
    return builder.option_none(builder.lower(builder.field(builder.use("destructor"), "floor_record_type")))


def floor_join(builder, accumulated, type_, result_inner_type):
    """The level floor `accumulated` joined with the part type `type_`'s (destructor.floor_join), leaving the method on
    an error (`result_inner_type` its result type; none: a throwing host function, the errors rethrown).
    """
    result = builder.call(
        builder.lower(builder.field(builder.use("destructor"), "floor_join")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("accumulated", accumulated),
            entry("type", type_),
        ),
    )
    if result_inner_type is None:
        return target_builder.must_ok(builder, result)
    return unwrap_method(builder, result, result_inner_type)


def levels_dispatch(builder):
    """The `extra_dispatch` entry of an aggregate handle type answering destructor's `levels_interface` itself."""
    return (builder.lower(builder.field(builder.use("destructor"), "levels_interface_id")), outer(builder))


def levels_implementation(builder, out, object_name):
    """Statement: the aggregate type `object_name` implements destructor's `levels_interface` with its `floor` field."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("destructor"), "levels_interface"),
            entry("floor", inner_field(builder, "floor")),
        )
    )


def _owning(builder, out):
    """`destructor.owning({inner, own})`: a const function yielding `{new}`, the owning constructor over the
    constructor type `inner` (a callable type whose call yields a raw value): `new(arg)` calls `inner` with `arg` and
    adopts the result into the owned type (`own` its adopting type), so a collection's `new` yields an owned value
    and nothing adopts at the call site."""
    define_empty_binding(builder, out, "owning_constructor_binding", "owning constructor binding")
    define_interface(
        builder,
        out,
        "owning_constructor_interface",
        entry("inner", builder.module_builder.eval_value()),
        entry("own", eval_type(builder)),
    )
    define_object(
        builder,
        out,
        "owning_constructor",
        "owning constructor",
        builder.record(entry("inner", builder.module_builder.eval_value()), entry("own", eval_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("owning_constructor"),
            object_type(builder, "owning_constructor_interface"),
            entry("inner", inner_field(builder, "inner")),
            entry("own", inner_field(builder, "own")),
        )
    )
    self_type(
        builder,
        out,
        "owning_constructor",
        builder.concatenate(
            builder.string("owning "),
            type_description(builder, target_builder.wrapper_type(builder, inner_field(builder, "inner"))),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "owning_constructor_interface"),
                    and_bool(
                        builder,
                        is_equal(
                            builder,
                            xx(builder),
                            target_builder.wrapper_type(builder, inner_field(builder, "inner")),
                            target_builder.wrapper_type(
                                builder,
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    argument(builder, "other"),
                                    "owning_constructor_interface",
                                    "inner",
                                ),
                            ),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "own"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "other"), "owning_constructor_interface", "own"
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("owning_constructor"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "owning_constructor_binding")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("owning_constructor"),
            builder.eval_builtin("aspect_function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "inner_result",
                        unwrap_code_value_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.call(
                                        builder.lower(inner_field(builder, "inner")),
                                        graft(builder, argument(builder, "argument")),
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "owned_result",
                        unwrap_code_value_method(
                            builder,
                            cast_value(
                                builder,
                                xx(builder),
                                loc(builder),
                                inner_field(builder, "own"),
                                builder.use("inner_result"),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                unwrap_method(
                                    builder,
                                    code_sequence(
                                        builder,
                                        code_value_code(builder, argument(builder, "function")),
                                        code_value_code(builder, builder.use("owned_result")),
                                    ),
                                    builder.module_builder.types_code_value(),
                                ),
                                code_value_value(builder, builder.use("owned_result")),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _leveled_function(builder, out):
    """`destructor.leveled({type, set, level})`: `{type}`, the owned type `type` as a leveled owned type at `level`
    in the lifetime set `set` (constants): its bindings are live at that level from the moment they bind, so a
    reference to one is `L<level>`; it must sit above the floor of `type` (the highest level of a reference its
    values hold)."""
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(
                builder, error_code_value(builder, loc(builder), "destructor.leveled: argument has no value")
            ),
        ),
        builder.let(
            "record_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("argument_value")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
            return_method(
                builder,
                error_code_value(builder, loc(builder), "destructor.leveled: argument must be {type, set, level}"),
            ),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("record_aspect"), "value"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("value", code_value_value(builder, builder.use("argument_value"))),
                ),
            ),
        ),
    ]

    # the type, the set and the level are each read before any failure leaves: the errors of all of them are the
    # call's
    def type_statements(fail):
        return [
            *const_type_argument(builder, "destructor.leveled", builder.use("type_code_value"), "owned_type", fail),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), builder.use("owned_type"), "owned_interface")),
                fail(
                    builder.concatenate(
                        builder.string("destructor.leveled: type must be an owned type, not "),
                        type_description(builder, builder.use("owned_type")),
                    )
                ),
            ),
        ]

    # the set: a constant lifetime set value (a constant object: its data; anything else fails the reinterpretation)
    def set_statements(fail):
        return [
            builder.let(
                "set_value",
                target_builder.unwrap_or(
                    builder,
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(
                            loc(builder),
                            code_value_value(builder, builder.use("set_code_value")),
                            value_object_const_type(builder),
                        ),
                    ),
                    fail,
                ),
            ),
            builder.let(
                "level_set",
                target_builder.unwrap_or(
                    builder,
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(
                            loc(builder),
                            builder.field(builder.use("set_value"), "data"),
                            lower_use(builder, "lifetime_set_type"),
                        ),
                    ),
                    fail,
                ),
            ),
        ]

    def level_statements(fail):
        return [
            builder.if_only(
                builder.not_(
                    is_const(builder, xx(builder), code_value_value_type(builder, builder.use("level_code_value")))
                ),
                fail("destructor.leveled: level must be a constant integer"),
            )
        ]

    parts += [
        target_builder.gather_let(builder, "__leveled_errors"),
        target_builder.part_option(
            builder,
            "__leveled_errors",
            "owned_type",
            eval_type(builder),
            field_statements(builder, "destructor.leveled", "type", type_statements),
        ),
        target_builder.part_option(
            builder,
            "__leveled_errors",
            "level_set",
            lower_use(builder, "lifetime_set_type"),
            field_statements(builder, "destructor.leveled", "set", set_statements),
        ),
        target_builder.part_option(
            builder,
            "__leveled_errors",
            "level_code_value",
            code_value_type(builder),
            field_statements(builder, "destructor.leveled", "level", level_statements),
        ),
        target_builder.fail_gathered(builder, "__leveled_errors", target_builder.fail_return(builder)),
        target_builder.part_value(builder, "owned_type"),
        target_builder.part_value(builder, "level_set"),
        target_builder.part_value(builder, "level_code_value"),
    ]
    parts.append(
        builder.let(
            "level_double",
            builder.call(
                builder.eval_builtin("const_numeric_to_double"),
                builder.record(
                    entry("xx", xx(builder)), entry("value", code_value_value(builder, builder.use("level_code_value")))
                ),
            ),
        )
    )
    parts.append(
        builder.let("level_number", builder.call_method(builder.use("level_double"), "trunc", int_type(builder)))
    )
    parts.append(builder.let("owned_leveled_new", builder.lower(builder.field(builder.use("owned_leveled"), "new"))))
    parts.append(
        builder.let(
            "under_floor",
            unwrap_code_value_method(
                builder,
                host_call_record(
                    builder,
                    "host_floor_join",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("accumulated", builder.option_none(lower_use(builder, "floor_record_type"))),
                    entry("type", _under_of(builder, builder.use("owned_type"))),
                ),
            ),
        )
    )
    parts.append(
        builder.if_only(
            and_bool(
                builder,
                builder.field(builder.use("under_floor"), "is_some"),
                or_bool(
                    builder,
                    builder.not_(
                        same_set(
                            builder,
                            builder.field(builder.field(builder.use("under_floor"), "value"), "set"),
                            builder.use("level_set"),
                        )
                    ),
                    builder.not_(
                        builder.module_builder.operator_gt(
                            builder.use("level_number"),
                            builder.field(builder.field(builder.use("under_floor"), "value"), "level"),
                        )
                    ),
                ),
            ),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("destructor.leveled: level "),
                        to_string(builder, builder.use("level_number")),
                        builder.string(" of set "),
                        builder.call_method(builder.use("level_set"), "name", builder.tuple()),
                        builder.string(" is not above the level "),
                        to_string(builder, builder.field(builder.field(builder.use("under_floor"), "value"), "level")),
                        builder.string(" of set "),
                        builder.call_method(
                            builder.field(builder.field(builder.use("under_floor"), "value"), "set"),
                            "name",
                            builder.tuple(),
                        ),
                        builder.string(" of a reference the values hold"),
                    ),
                ),
            ),
        )
    )
    parts.append(
        builder.let(
            "__leveled_type",
            builder.module_builder.as_(
                builder.call(
                    builder.use("owned_leveled_new"),
                    builder.record(
                        entry("inner", builder.use("owned_type")),
                        entry("set", builder.use("level_set")),
                        entry("level", builder.use("level_number")),
                    ),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(target_builder.const_result(builder, ("type", builder.use("__leveled_type"))))
    const_function(
        builder,
        out,
        "leveled_definition",
        "destructor.leveled",
        body(builder, *parts),
        result=("record", [("type", "type")]),
        argument_spec=("record", [("type", "type"), ("set", "value"), ("level", "int")]),
    )


def _derive_functions(builder, out):
    """`destructor.adopt(T)`: `T`'s adopting type `own` (the one `destructor.type` returned beside it; any two are
    the same type when their owned types are), for a container that stores elements as `under` and hands them out as
    borrows or back as owned values. A caller finds `under` through the exported `owned_interface` interface.
    """
    function_definition(builder, out, TARGET, "host_adopt", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        out,
        "host_adopt",
        body(builder, builder.return_(construct(builder, "owned_adopt", entry("owned", builder.use("arg"))))),
    )
    # `destructor.owning_of({own, new})`: a host function yielding the owning constructor (its lowering wrapper)
    # over the constructor `new` (a lowering wrapper whose function value yields a raw value) for an existing
    # adopting type `own`: its function value calls `new` and adopts the result, so a constructor yields an owned
    # value.
    function_definition(
        builder,
        out,
        TARGET,
        "host_owning_of",
        builder.record(entry("own", eval_type(builder)), entry("new", builder.module_builder.eval_value())),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "host_owning_of",
        body(
            builder,
            builder.return_(
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "owning_constructor",
                        entry("inner", builder.field(builder.use("arg"), "new")),
                        entry("own", builder.field(builder.use("arg"), "own")),
                    ),
                )
            ),
        ),
    )
    # `destructor.owned_of({xx, loc, under, destroy})`: a host function (callable from host code with a context)
    # yielding `{type, own, ref, mut}` for a dynamic type `under` and a destroy dependency (its callable type, kept as
    # its function value); for a library making owned types in its own host body, where `destructor.type` (a const
    # function
    # whose result belongs to the caller's stage) cannot serve.
    function_definition(
        builder,
        out,
        TARGET,
        "host_owned_of",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("under", eval_type(builder)),
            entry("destroy", builder.module_builder.types_expr()),
            entry("elements", builder.list_type(eval_type(builder))),
        ),
        builder.record(
            entry("type", eval_type(builder)),
            entry("own", eval_type(builder)),
            entry("ref", eval_type(builder)),
            entry("mut", eval_type(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_owned_of",
        body(
            builder,
            builder.let(
                "__owned_type",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "owned",
                        entry("under", builder.field(builder.use("arg"), "under")),
                        entry("destroy", builder.field(builder.use("arg"), "destroy")),
                        entry("local", builder.boolean(False)),
                        entry("loans", builder.list_new(lower_use(builder, "loan_type"))),
                        entry("send", builder.boolean(False)),
                        entry("sync", builder.boolean(False)),
                        entry("elements", builder.field(builder.use("arg"), "elements")),
                    ),
                    builder.module_builder.eval_type(),
                ),
            ),
            builder.return_(
                builder.record(
                    entry("type", builder.use("__owned_type")),
                    entry(
                        "own",
                        builder.module_builder.as_(
                            construct(builder, "owned_adopt", entry("owned", builder.use("__owned_type"))),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "ref",
                        host_call_record(
                            builder,
                            "host_reference",
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("type", builder.use("__owned_type")),
                        ),
                    ),
                    entry(
                        "mut",
                        host_call_record(
                            builder,
                            "host_mutable",
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("type", builder.use("__owned_type")),
                        ),
                    ),
                )
            ),
        ),
    )


def _constructor_functions(builder, out):
    """`destructor.type({under, destroy})`: `{type, own, ref, mut}` for the plain type `under` and the staged body
    `destroy`, run where a value is destroyed with `self` bound to the under value. `destructor.type_thread({under,
    destroy, send, sync})` is the same owned type declaring its thread answers (values.atz's
    `send_interface`/`sync_interface`: whether a value may move to another thread, whether it may be shared between
    threads): the declaration is the library author's assertion about what the under holds and the destroy does (as an
    unsafe impl is), checked by nothing here. `host_type_elements`/`host_owning_elements` (`{under, destroy[, new],
    elements}`) derive the answers from the element types `elements` the value holds (a container's): the value moves
    (is shared) when every element may, never when `elements` is empty. The other constructors declare nothing: false.
    `destructor.owning({under, destroy, new})` yields `new` too: the owning constructor over the constructor type `new`
    (whose call yields a raw `under` value), adopting what it yields, so a collection's `new` yields an owned value.
    `host_local(T)` is `destructor.local`'s: the owned local over the plain type `T` (one that does not drop, checked by
    `destructor.local`), whose destroy does nothing and whose references read as a copy of the value; its `ref` and
    `mut` are the plain borrow types over `T`.
    """
    owned_types = builder.record(*[entry(key, eval_type(builder)) for key in ["type", "own", "ref", "mut"]])
    # `host_owned_types({under, destroy, local, send, sync, elements})`: the owned type over `under` and its own, ref
    # and mut types, which every constructor below yields
    function_definition(
        builder,
        out,
        TARGET,
        "host_owned_types",
        builder.record(
            entry("under", eval_type(builder)),
            entry("destroy", builder.module_builder.types_expr()),
            entry("local", bool_type(builder)),
            entry("send", bool_type(builder)),
            entry("sync", bool_type(builder)),
            entry("elements", builder.list_type(eval_type(builder))),
        ),
        owned_types,
    )
    function_implementation(
        builder,
        out,
        "host_owned_types",
        body(
            builder,
            builder.let(
                "__owned_type",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "owned",
                        entry("under", argument(builder, "under")),
                        entry("destroy", argument(builder, "destroy")),
                        entry("local", argument(builder, "local")),
                        entry("loans", builder.list_new(lower_use(builder, "loan_type"))),
                        entry("send", argument(builder, "send")),
                        entry("sync", argument(builder, "sync")),
                        entry("elements", argument(builder, "elements")),
                    ),
                    builder.module_builder.eval_type(),
                ),
            ),
            # an owned local's are the plain borrow types over its under (`lifetimes.ref(T)` / `mut(T)`): nothing
            # drops, so assigning through one destroys nothing
            builder.let(
                "__borrowed_owned",
                builder.if_else(
                    argument(builder, "local"),
                    builder.option_none(eval_type(builder)),
                    builder.option_some(eval_type(builder), builder.use("__owned_type")),
                ),
            ),
            builder.return_(
                builder.record(
                    entry("type", builder.use("__owned_type")),
                    entry(
                        "own",
                        builder.module_builder.as_(
                            construct(builder, "owned_adopt", entry("owned", builder.use("__owned_type"))),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    *[
                        entry(
                            kind,
                            borrow_type(
                                builder,
                                borrow_kind(builder, kind == "mut"),
                                argument(builder, "under"),
                                builder.use("__borrowed_owned"),
                                builder.boolean(True),
                                no_origin(builder),
                                empty_path(builder),
                                builder.option_none(int_type(builder)),
                            ),
                        )
                        for kind in ["ref", "mut"]
                    ],
                )
            ),
        ),
    )
    for name, with_new, local, thread, elements in [
        ("host_type", False, False, False, False),
        ("host_type_thread", False, False, True, False),
        ("host_type_elements", False, False, False, True),
        ("host_owning", True, False, False, False),
        ("host_owning_elements", True, False, False, True),
        ("host_local", False, True, False, False),
    ]:
        send = argument(builder, "send") if thread else builder.boolean(False)
        sync = argument(builder, "sync") if thread else builder.boolean(False)
        element_types = argument(builder, "elements") if elements else builder.list_new(eval_type(builder))
        if local:
            argument_type = eval_type(builder)
            under = builder.use("arg")
            destroy = builder.stage(builder.tuple())
        else:
            argument_type = builder.record(
                entry("under", eval_type(builder)),
                entry("destroy", builder.module_builder.types_expr()),
                *([entry("new", builder.module_builder.eval_value())] if with_new else []),
                *([entry("send", bool_type(builder)), entry("sync", bool_type(builder))] if thread else []),
                *([entry("elements", builder.list_type(eval_type(builder)))] if elements else []),
            )
            under = argument(builder, "under")
            destroy = argument(builder, "destroy")
        types = host_call_record(
            builder,
            "host_owned_types",
            entry("under", under),
            entry("destroy", destroy),
            entry("local", builder.boolean(local)),
            entry("send", send),
            entry("sync", sync),
            entry("elements", element_types),
        )
        if not with_new:
            function_definition(builder, out, TARGET, name, argument_type, owned_types)
            function_implementation(builder, out, name, body(builder, builder.return_(types)))
            continue
        result_type = builder.record(
            *[entry(key, eval_type(builder)) for key in ["type", "own", "ref", "mut"]],
            entry("new", builder.module_builder.eval_value()),
        )
        function_definition(builder, out, TARGET, name, argument_type, result_type)
        function_implementation(
            builder,
            out,
            name,
            body(
                builder,
                builder.let("__owned_types", types),
                builder.return_(
                    builder.record(
                        *[
                            entry(key, builder.field(builder.use("__owned_types"), key))
                            for key in ["type", "own", "ref", "mut"]
                        ],
                        entry(
                            "new",
                            lower_wrapper(
                                builder,
                                construct(
                                    builder,
                                    "owning_constructor",
                                    entry("inner", argument(builder, "new")),
                                    entry("own", builder.field(builder.use("__owned_types"), "own")),
                                ),
                            ),
                        ),
                    )
                ),
            ),
        )


def _constructor_const_functions(builder, out):
    """`destructor.type` and `destructor.owning` as const functions over `host_type`/`host_owning`: constants in (the
    under type, the staged destroy body, the constructor's lowering wrapper), constants out.
    """
    target_builder.const_factory(
        builder,
        out,
        "owned_type_definition",
        "destructor.type",
        builder.use("host_type"),
        ("record", [("under", "type"), ("destroy", "expr")]),
        result=target_builder.owner_result(("own", "type")),
    )
    target_builder.const_factory(
        builder,
        out,
        "type_thread_definition",
        "destructor.type_thread",
        builder.use("host_type_thread"),
        ("record", [("under", "type"), ("destroy", "expr"), ("send", "bool"), ("sync", "bool")]),
        result=target_builder.owner_result(("own", "type")),
    )
    target_builder.const_factory(
        builder,
        out,
        "owning_definition",
        "destructor.owning",
        builder.use("host_owning"),
        ("record", [("under", "type"), ("destroy", "expr"), ("new", "wrapper")]),
        result=target_builder.owner_result(("own", "type"), ("new", "wrapper")),
    )
    target_builder.const_factory(
        builder,
        out,
        "local_definition",
        "destructor.local",
        builder.use("host_local"),
        "type",
        result=target_builder.owner_result(("own", "type")),
        check=lambda plain_type: [
            builder.if_only(
                has_aspect_type(builder, xx(builder), plain_type, drop_aspect(builder)),
                target_builder.fail_return(builder)(
                    builder.concatenate(
                        builder.string("destructor.local: "),
                        type_description(builder, plain_type),
                        builder.string(" drops: a value that drops is owned through its own owned type, not a local"),
                    )
                ),
            )
        ],
    )


def _owner_parts(builder, out):
    """`destructor.owner_parts(T)`, for an owned type `T` (any library's: a vec, a record, an iface value): `{own,
    raw}`, its adopting type and its under type. Sys layers only: a sys layer parking an owned value's under in
    memory the tracker does not see (a C library's slot) and adopting it back."""
    label = "destructor.owner_parts"
    const_function(
        builder,
        out,
        "owner_parts_definition",
        label,
        body(
            builder,
            *target_builder.const_type_argument(builder, label, argument(builder, "argument"), "owned_type"),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), builder.use("owned_type"), "owned_interface")),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(label + ": not an owned type: "),
                            type_description(builder, builder.use("owned_type")),
                        ),
                    ),
                ),
            ),
            target_builder.const_result(
                builder,
                (
                    "own",
                    builder.module_builder.as_(
                        construct(builder, "owned_adopt", entry("owned", builder.use("owned_type"))),
                        builder.module_builder.eval_type(),
                    ),
                ),
                ("raw", _under_of(builder, builder.use("owned_type"))),
            ),
        ),
        result=("record", [("own", "type"), ("raw", "type")]),
        argument_spec="type",
    )


def module(builder, variant="public"):
    if variant == "public":
        return [
            builder.let("sys", builder.import_local("destructor_sys", FILE_SYS)),
            builder.return_(
                builder.record(*[entry(name, builder.field(builder.use("sys"), name)) for name in PUBLIC_EXPORTS])
            ),
        ]
    out = []
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, out)
    out.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    out.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    # the key of the sys-only `forget` field of an owned binding's reference
    out.append(builder.let("forget_key", fresh_unique(builder)))
    # The borrow machinery is lifetimes.atz's: its tracker, hooks, borrow objects and interfaces are bound here under
    # the names the shared builders (borrows.py) use.
    bind_exports(builder, out, builder.use("lifetimes"))
    bind_functions(builder, out, builder.use("lifetimes"))
    for name, export in [("host_reference", "ref"), ("host_mutable", "mut"), ("host_level_view", "at_view")]:
        out.append(builder.let(name, builder.field(builder.use("lifetimes"), export)))
    # The lifetime levels (lifetimes.atz's sets): the level type interface `level_type_interface`, the set type, a
    # binding's level (`level_records`: a record per set it has a level in: set, level and the borrows of itself the
    # level holds) and an aggregate's floor (the highest level of a reference inside it: a holder of the aggregate must
    # sit above it).
    out.append(
        builder.let(
            "level_type_interface",
            builder.record(entry("type", builder.field(builder.use("lifetimes"), "level_type_interface"))),
        )
    )
    out.append(
        builder.let("level_type_interface_id", builder.field(builder.use("lifetimes"), "level_type_interface_id"))
    )
    out.append(builder.let("lifetime_set_type", builder.field(builder.use("lifetimes"), "set_type")))
    out.append(
        builder.let(
            "level_record_type",
            builder.record(
                entry("set", builder.use("lifetime_set_type")),
                entry("level", int_type(builder)),
                entry("held", builder.list_type(int_type(builder))),
            ),
        )
    )
    out.append(builder.let("level_records_type", builder.list_type(builder.use("level_record_type"))))
    # one level a binding holds, as lifetimes' `holder_interface` lists them
    out.append(
        builder.let(
            "level_held_type",
            builder.record(entry("set", builder.use("lifetime_set_type")), entry("level", int_type(builder))),
        )
    )
    out.append(
        builder.let(
            "floor_record_type",
            builder.record(entry("set", builder.use("lifetime_set_type")), entry("level", int_type(builder))),
        )
    )
    # A loan an owned value holds (lifetimes' `loans_interface`: a `lifetimes.call_of` result's on its borrowed
    # arguments).
    out.append(builder.let("loan_type", loan_type(builder)))
    out.append(
        builder.let("floor_type", builder.call(builder.module_builder.types_option(), builder.use("floor_record_type")))
    )
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    define_interface(
        builder,
        out,
        "owned_interface",
        entry("under", eval_type(builder)),
        entry("destroy", builder.module_builder.types_expr()),
        entry("local", bool_type(builder)),
    )
    define_interface(
        builder,
        out,
        "leveled_interface",
        entry("inner", eval_type(builder)),
        entry("set", builder.use("lifetime_set_type")),
        entry("level", int_type(builder)),
    )
    define_interface(builder, out, "levels_interface", entry("floor", builder.use("floor_type")))
    _owned_functions(builder, out)
    # an owned binding's root in the tracker: its state (the binding's alone: a reference or setter made from it reads
    # the state of the binding its handle leads to, never a copy), its id and its levels
    tracking_fields = [entry("id", int_type(builder)), entry("level_records", builder.use("level_records_type"))]
    root_fields = [entry("state", root_state_type(builder)), *tracking_fields]
    define_interface(
        builder,
        out,
        "owned_reference_interface",
        entry("owned", eval_type(builder)),
        entry("inner", binding_type(builder)),
        entry("setter", setter_type(builder)),
        entry("moved", bool_type(builder)),
        *tracking_fields,
    )
    define_object(
        builder,
        out,
        "owned",
        "owned type",
        builder.record(
            entry("under", eval_type(builder)),
            entry("destroy", builder.module_builder.types_expr()),
            entry("local", bool_type(builder)),
            entry("loans", builder.list_type(builder.use("loan_type"))),
            entry("send", bool_type(builder)),
            entry("sync", bool_type(builder)),
            entry("elements", builder.list_type(eval_type(builder))),
        ),
    )
    define_object(
        builder,
        out,
        "owned_leveled",
        "leveled owned type",
        builder.record(
            entry("inner", eval_type(builder)),
            entry("set", builder.use("lifetime_set_type")),
            entry("level", int_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "owned_binding",
        "owned binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("owned", eval_type(builder)),
            entry("moved", bool_type(builder)),
            *root_fields,
        ),
    )
    define_object(
        builder,
        out,
        "owned_setter",
        "owned binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("owned", eval_type(builder)),
            entry("moved", bool_type(builder)),
            *tracking_fields,
        ),
    )
    define_object(
        builder,
        out,
        "owned_reference",
        "owned reference type",
        builder.record(
            entry("owned", eval_type(builder)),
            entry("inner", binding_type(builder)),
            entry("setter", setter_type(builder)),
            entry("moved", bool_type(builder)),
            *tracking_fields,
        ),
    )
    define_object(
        builder,
        out,
        "owned_move",
        "owned move",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    define_object(
        builder,
        out,
        "owned_forget",
        "owned forget",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    define_object(
        builder,
        out,
        "owned_drop",
        "owned drop",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    for field_name, field_type in [
        ("inner", binding_type(builder)),
        ("moved", bool_type(builder)),
        ("state", root_state_type(builder)),
        ("id", int_type(builder)),
        ("level_records", builder.use("level_records_type")),
        ("owned", eval_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("owned_binding"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    _host_functions(builder, out)
    _floor_join_function(builder, out)
    _loans_functions(builder, out)
    define_interface(builder, out, "owned_adopt_interface", entry("owned", eval_type(builder)))
    define_object(builder, out, "owned_adopt", "owned adopt", builder.record(entry("owned", eval_type(builder))))
    _owned(builder, out)
    _owned_leveled(builder, out)
    _owned_binding_implementation(builder, out)
    _owned_reference(builder, out)
    _adopting_type(builder, out)
    _owning(builder, out)
    _derive_functions(builder, out)
    _leveled_function(builder, out)
    _constructor_functions(builder, out)
    _constructor_const_functions(builder, out)
    _owner_parts(builder, out)
    out.append(builder.finish(builder.use("definer")))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("owned_type_definition"), "func")),
                entry("type_thread", builder.field(builder.use("type_thread_definition"), "func")),
                entry("host_type_thread", builder.use("host_type_thread")),
                entry("host_type_elements", builder.use("host_type_elements")),
                entry("host_owning_elements", builder.use("host_owning_elements")),
                entry("local", builder.field(builder.use("local_definition"), "func")),
                entry("ref", builder.use("host_reference")),
                entry("mut", builder.use("host_mutable")),
                entry("adopt", builder.use("host_adopt")),
                entry("owned_of", builder.use("host_owned_of")),
                entry("host_type", builder.use("host_type")),
                entry("host_owning", builder.use("host_owning")),
                entry("owning_of", builder.use("host_owning_of")),
                entry("owning", builder.field(builder.use("owning_definition"), "func")),
                entry("owner_parts", builder.field(builder.use("owner_parts_definition"), "func")),
                entry("owned_interface", object_type(builder, "owned_interface")),
                entry("owner_interface", object_type(builder, "owner_interface")),
                entry("owner_interface_id", builder.use("owner_interface_id")),
                entry("owned_reference_interface", object_type(builder, "owned_reference_interface")),
                entry("leveled", builder.field(builder.use("leveled_definition"), "func")),
                entry("borrow_type_interface", object_type(builder, "borrow_type_interface")),
                entry("level_type_interface", object_type(builder, "level_type_interface")),
                entry("levels_interface", object_type(builder, "levels_interface")),
                entry("levels_interface_id", builder.use("levels_interface_id")),
                entry("floor_type", builder.use("floor_type")),
                entry("floor_record_type", builder.use("floor_record_type")),
                entry("floor_join", builder.use("host_floor_join")),
                entry("raw_key", builder.use("raw_key")),
                entry("forget_key", builder.use("forget_key")),
            )
        )
    )

    return out
