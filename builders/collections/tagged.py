"""Builders of the binding of a tagged value (a union, an option: a tuple of a tag and the parts its payloads are stored
in, one storage holding the payload whole) whose payloads drop, shared by union.py and option.py: a module calls
`bound(builder, shape, statements)` among its objects and `bound_type(builder, shape, statements)` among its type's
implementations, `shape` the `Shape` telling how to read its type's variants.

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

from .. import target_builder
from ..source_builder import entry
from ..memory.borrows import (
    borrow_kind,
    borrow_kind_type,
    cast_held,
    drop_value,
    empty_path,
    is_borrow_type_over,
    is_owner_over,
    borrow_type,
    borrow_type_field,
    reference_make_eresult,
    origin_of,
    root_drop_in_method,
    root_reference,
    root_state_type,
    slot_retagged,
    states_merge,
    tracker,
    use_in_method,
)
from ..target_builder import (
    drop_aspect_id,
    element_aspect_id,
    type_aspect,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    body,
    bool_type,
    cast_to_panic,
    cast_value,
    code_none,
    code_sequence,
    code_type,
    const_eval_in,
    count_let,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_value,
    code_value_type,
    define_interface,
    define_object,
    graft,
    has_aspect,
    inner_field,
    int_type,
    is_equal,
    key_equals,
    key_string,
    loc,
    aspect_lookup,
    lower_use,
    construct,
    ok_code_value,
    or_bool,
    outer,
    reinterpret,
    return_method,
    retag_values,
    self_type,
    object_type,
    eval_type,
    type_description,
    unwrap_method,
    xx,
)


class Shape:
    """How a tagged type reads: `field(builder, type_, field)` (with the method's `xx`) and `field_bare(builder, type_,
    field)` (without) read the field of the type object `type_`: `names` (constkeys, the variants in order), `pooled`
    (each variant's slots' part indices, an option: none for a variant without storage), `drops` (each variant's payload
    drops), `elements` (each variant's payload type), `i32`, `unit`, `pair_type` (the tuple); `tag_test(builder,
    tag_code_value, type_, index, return_type)` stages the test of the tag code value against a variant index (a host
    int) as a code value (errors leaving as `return_type`); `pair_in(builder)` is the tuple type inside the type's own
    methods; `object_name` names the module's type object."""

    def __init__(self, object_name, field, field_bare, tag_test, pair_in):
        self.object_name = object_name
        self.field = field
        self.field_bare = field_bare
        self.tag_test = tag_test
        self.pair_in = pair_in


def component(builder, pair_code_value, index_expr, return_type):
    """The component `index_expr` (a host int: a component index plus one, after the tag) of the tuple
    `pair_code_value`, projected (the tuple's record aspect: reading it takes nothing else out of the tuple, whose other
    components belong to inactive variants); its errors leave the method as an eresult of `return_type`."""
    return unwrap_method(
        builder,
        builder.call_method(
            target_builder.composite_parts(builder, pair_code_value, "record"),
            "get",
            target_builder.index_key(builder, index_expr),
        ),
        return_type,
    )


def _storage_view(builder, type_, parts):
    """The value of `type_` held whole in the storage, the one part of `parts` (the target's `union_view`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_view")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("type", type_),
            entry("cv", builder.call_method(parts, "get", builder.int_of(0))),
        ),
    )


def storage_store(builder, storage_type, code_value_option):
    """The storage `storage_type` holding the payload `code_value_option` (an option of a code value; none: the
    storage's zero), the target's `union_store`: an eresult(cve)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_store")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("type", storage_type),
            entry("cv", code_value_option),
        ),
    )


def storage_type(builder, elements):
    """The storage type for the payload types `elements` (a host list), the target's `union_storage`."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_storage")),
        builder.record(entry("xx", xx(builder)), entry("elements", elements)),
    )


def context_call(builder, name, *fields):
    """The call of the module's host function `name` with the method's `xx` and `loc` and `fields`."""
    return builder.call(
        builder.lower(builder.use(name)),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
    )


def call_unwrapped(builder, name, return_type, *fields):
    """The value of the call of the failing host function `name` (`context_call`); its errors leave the method as an
    eresult of `return_type`."""
    return unwrap_method(builder, context_call(builder, name, *fields), return_type)


def payload_of(builder, tagged_type, pair_code_value, variant_index, return_type):
    """The payload of the variant `variant_index` (a host int) of the tagged type `tagged_type` in its tuple
    `pair_code_value` (`tagged_payload`); errors leave the method as an eresult of `return_type`."""
    return call_unwrapped(
        builder,
        "tagged_payload",
        return_type,
        entry("tagged_type", tagged_type),
        entry("pair", pair_code_value),
        entry("index", variant_index),
    )


def _payload_of(builder, shape, tagged_type, pair_code_value, variant_index, return_type):
    """The payload of the variant `variant_index` (a host int) of the tagged type `tagged_type` in its tuple
    `pair_code_value`: the unit (no code) for a variant without storage, else the payload read from its parts (code
    values of the tuple's components named by `pooled`: the storage, `_storage_view`), a value of the payload type;
    errors leave the method as an eresult of `return_type`."""
    return builder.match_of(
        builder.call_method(shape.field(builder, tagged_type, "pooled"), "get", variant_index),
        "__pooled",
        None,
        entry(
            "none",
            code_value_of(
                builder,
                code_none(builder, loc(builder)),
                builder.call(builder.eval_builtin("value_empty"), shape.field(builder, tagged_type, "unit")),
            ),
        ),
        entry(
            "some",
            builder.module_builder.labeled(
                "__payload",
                builder.sequence(
                    builder.let("__pair_parts", target_builder.composite_parts(builder, pair_code_value, "record")),
                    builder.let("__payload_parts", builder.list_new(code_value_type(builder))),
                    builder.foreach(
                        builder.use("__pooled"),
                        "__part_index",
                        builder.push(
                            builder.use("__payload_parts"),
                            unwrap_method(
                                builder,
                                builder.call_method(
                                    builder.use("__pair_parts"),
                                    "get",
                                    target_builder.index_key(
                                        builder,
                                        builder.module_builder.operator_add(
                                            builder.use("__part_index"), builder.int_of(1)
                                        ),
                                    ),
                                ),
                                return_type,
                            ),
                        ),
                    ),
                    builder.module_builder.return_to(
                        "__payload",
                        _storage_view(
                            builder,
                            builder.call_method(shape.field(builder, tagged_type, "elements"), "get", variant_index),
                            builder.use("__payload_parts"),
                        ),
                    ),
                ),
            ),
        ),
    )


def _codes(builder, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_method(builder, code_sequence(builder, *codes), builder.module_builder.types_code_value())


def _binding_interface(builder):
    return builder.module_builder.eval_binding()


def _setter_interface(builder):
    return builder.module_builder.builtin("eval", "binding_setter")


def _union_binding_new(builder, tagged_type, pair, active, moved, state, id_):
    return construct(
        builder,
        "union_binding",
        entry("tagged_type", tagged_type),
        entry("pair", pair),
        entry("active", active),
        entry("moved", moved),
        entry("state", state),
        entry("id", id_),
    )


def _union_binding_with(builder, union_binding, pair, active, moved):
    """The union binding `union_binding` with a new storage binding and variant state: the same root (its type, tracker
    state and id)."""
    return _union_binding_new(
        builder,
        builder.call_method(union_binding, "tagged_type", builder.tuple()),
        pair,
        active,
        moved,
        builder.call_method(union_binding, "state", builder.tuple()),
        builder.call_method(union_binding, "id", builder.tuple()),
    )


def _union_binding_origin(builder, union_binding, setter):
    """The provenance of a reference to the union binding `union_binding`: the binding as the root, reached through
    `setter` (the reference's handle)."""
    return origin_of(
        builder, root_reference(builder, builder.call_method(union_binding, "id", builder.tuple()), setter)
    )


def _union_binding_use(builder, union_binding, kind, return_type, setter):
    """Statement: a `kind` use of the union binding `union_binding` reached through `setter` (a temporary one, checked
    against the borrows of it)."""
    return builder.let(
        "__use",
        use_in_method(
            builder,
            _union_binding_origin(builder, union_binding, setter),
            empty_path(builder),
            kind,
            builder.option_none(int_type(builder)),
            return_type,
            "union use",
        ),
    )


def _union_binding_get_match(builder, return_type, setter):
    """The union binding the handle `setter` leads to in the method's context (the current fork's own); a handle
    leading nowhere (the binding left its scope, or was consumed) is the error (leaving as `return_type`)."""
    return builder.match_of(
        target_builder.setter_get(builder, setter),
        "__found",
        None,
        entry(
            "none",
            target_builder.return_method(
                builder,
                builder.eresult_error(
                    return_type,
                    loc(builder),
                    builder.string("union reference: its binding is no longer in scope"),
                ),
            ),
        ),
        entry("some", reinterpret(builder, builder.use("__found"), "union_binding")),
    )


def _union_binding_get(builder, return_type):
    """Inside a `union_reference` method (errors leaving as `return_type`): statements binding `union_binding` to the
    union binding the reference's handle leads to (`union_binding_get`)."""
    return [
        builder.let(
            "union_binding",
            call_unwrapped(
                builder,
                "union_binding_get",
                return_type,
                entry("setter", _reference_setter(builder)),
            ),
        )
    ]


def _union_binding_enter(builder, kind, return_type):
    """Inside a `union_reference` method (errors leaving as `return_type`): statements binding `union_binding` to the
    union binding the reference's handle leads to, after a `kind` use of it (`union_binding_enter`)."""
    return [
        builder.let(
            "union_binding",
            call_unwrapped(
                builder,
                "union_binding_enter",
                return_type,
                entry("setter", _reference_setter(builder)),
                entry("kind", kind),
            ),
        )
    ]


def _reference_setter(builder):
    """Inside a `union_reference` method: the handle to the referenced binding."""
    return inner_field(builder, "setter")


def _union_binding_mark(builder, active, moved, drop_modified, setter):
    """Inside a `union_reference` method: the setting (whether the handle led somewhere) of the tracker state of the
    referenced binding as it is now (`current_binding`): its active variants `active(current_binding)` and moved flags
    `moved(current_binding)`, the storage binding kept."""
    return builder.match_of(
        target_builder.setter_get(builder, setter),
        "__found",
        None,
        entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
        entry(
            "some",
            builder.module_builder.labeled(
                "__mark",
                builder.sequence(
                    builder.let("current_binding", reinterpret(builder, builder.use("__found"), "union_binding")),
                    builder.module_builder.return_to(
                        "__mark",
                        _set_through(
                            builder,
                            setter,
                            _union_binding_with(
                                builder,
                                builder.use("current_binding"),
                                builder.call_method(builder.use("current_binding"), "pair", builder.tuple()),
                                active(builder.use("current_binding")),
                                moved(builder.use("current_binding")),
                            ),
                            builder.module_builder.as_(builder.boolean(drop_modified), bool_type(builder)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _union_setter(builder, setter):
    """The handle to the storage binding of the binding `setter` leads to."""
    return construct(builder, "union_setter", entry("setter", setter))


def _union_pair_use(builder, union_binding, return_type):
    """Inside a `union_reference` method: the use of the storage of `union_binding` through the reference's handle
    (`union_pair_use`; its errors leave as `return_type`)."""
    return call_unwrapped(
        builder,
        "union_pair_use",
        return_type,
        entry("setter", _reference_setter(builder)),
        entry("union_binding", union_binding),
    )


def _use(builder, binding, setter, return_type):
    """Inside a method yielding an eresult of `return_type`: the use of `binding` through `setter` (its errors
    leave)."""
    return unwrap_method(
        builder,
        interface_call(
            builder,
            _binding_interface(builder),
            "use",
            binding,
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("setter", setter),
                entry("code", code_none(builder, loc(builder))),
            ),
        ),
        return_type,
    )


def _set_through(builder, setter, binding, drop_modified):
    return interface_call(
        builder,
        _setter_interface(builder),
        "set",
        setter,
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("new_binding", binding),
            entry("drop_modified", drop_modified),
        ),
    )


def _consumed(builder):
    return builder.call(builder.module_builder.eval_binding_setter_consumed(), builder.tuple())


def _per_variant(builder, shape, tagged_type, value, label):
    """A list with `value(i)` (a bool) for every variant index `i` of `tagged_type` (a valued block labeled `label`)."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.let(label + "_list", builder.list_new(bool_type(builder))),
            count_let(builder, label + "_index"),
            builder.foreach(
                shape.field(builder, tagged_type, "names"),
                "_",
                builder.sequence(
                    builder.push(
                        builder.use(label + "_list"), value(builder.field(builder.use(label + "_index"), "value"))
                    ),
                    builder.increment(builder.field(builder.use(label + "_index"), "value")),
                ),
            ),
            builder.module_builder.return_to(label, builder.use(label + "_list")),
        ),
    )


def _active_all(builder, shape, tagged_type):
    """Every variant index of `tagged_type`."""
    return builder.module_builder.labeled(
        "active_all",
        builder.sequence(
            builder.let("active_all_list", builder.list_new(int_type(builder))),
            count_let(builder, "active_all_index"),
            builder.foreach(
                shape.field(builder, tagged_type, "names"),
                "_",
                builder.sequence(
                    builder.push(
                        builder.use("active_all_list"), builder.field(builder.use("active_all_index"), "value")
                    ),
                    builder.increment(builder.field(builder.use("active_all_index"), "value")),
                ),
            ),
            builder.module_builder.return_to("active_all", builder.use("active_all_list")),
        ),
    )


def _bound_of(builder, shape, tagged_type, bind_result, bind_result_type):
    """The bind result (an eresult of `bind_result_type`) of the union binding over the tuple's binding of the bind
    result `bind_result`, every variant active and none moved, its code `bind_result`'s."""
    return builder.eresult_ok(
        bind_result_type,
        builder.call(
            builder.module_builder.eval_bind_result(),
            builder.record(
                entry("code", builder.field(bind_result, "code")),
                entry(
                    "binding",
                    _union_binding_new(
                        builder,
                        tagged_type,
                        builder.field(bind_result, "binding"),
                        _variants(builder, "tagged_variants_all", tagged_type),
                        _variants(builder, "tagged_variants_none", tagged_type),
                        builder.call_method(tracker(builder), "state_new", builder.tuple()),
                        builder.call_method(tracker(builder), "next_id", builder.tuple()),
                    ),
                ),
            ),
        ),
    )


def bound(builder, shape, statements):
    """The union binding `union_binding{tagged_type, pair, active, moved, st, id}` of a union whose payloads drop,
    its use's reference type `union_reference{tagged_type, setter}` and the storage setter `union_setter{setter}`.
    `pair` is the plain binding of the tuple (the storage); `active` the variants the value may be (every one when
    bound; the one a match case extracts, there); `moved` whether each variant's payload was moved out (by a match, or
    with the whole value; only a variant whose payload drops is ever marked); `state` and `id` make it a root in the
    borrow tracker (lifetimes.atz, `root_interface`: its own state of live borrows, its id): a borrow of the union
    registers against it, and matching, taking whole, assigning and dropping the binding are uses checked against the
    live borrows (a match that moves a payload out, and taking it whole, are mutable uses; the test of a tag and the
    extraction of a payload that does not drop are shared).

    A use is the reference (no dynamic value) carrying only the handle to the binding: each operation reads the binding
    through it in its own context, so a match case (a fork of the scope the reference was read in) works on its own
    copy, and the storage's setter is a handle through the union's. Matched, a case's extraction narrows the binding to
    its variant and reads the payload from its parts; a payload that drops is handed out as an owned value (a temporary
    the case binds) and its variant marked moved, refused when it was moved already; taken whole (converted to the union
    type, bound, passed) it reads the tuple and marks every variant whose payload drops moved, refused when an active
    variant was moved; assigned, the old value's live payload drops and the new value binds. Dropping the binding drops,
    for each active variant whose payload drops and was not moved, its payload rebuilt from the slots when the tag is
    that variant. Branches merge their active sets and their storage; a variant's moved flag merges over the branches
    where the variant is active, which must agree."""
    binding_interface = _binding_interface(builder)
    setter_interface = _setter_interface(builder)
    _variant_functions(builder, shape, statements)
    ints_type = builder.list_type(int_type(builder))
    bools_type = builder.list_type(bool_type(builder))
    define_object(
        builder,
        statements,
        "union_binding",
        "union binding",
        builder.record(
            entry("tagged_type", eval_type(builder)),
            entry("pair", binding_interface),
            entry("active", ints_type),
            entry("moved", bools_type),
            entry("state", root_state_type(builder)),
            entry("id", int_type(builder)),
        ),
    )
    target_builder.accessor(builder, statements, "union_binding", "tagged_type", eval_type(builder))
    target_builder.accessor(builder, statements, "union_binding", "pair", binding_interface)
    target_builder.accessor(builder, statements, "union_binding", "active", ints_type)
    target_builder.accessor(builder, statements, "union_binding", "moved", bools_type)
    target_builder.accessor(builder, statements, "union_binding", "state", root_state_type(builder))
    target_builder.accessor(builder, statements, "union_binding", "id", int_type(builder))
    statements.append(
        builder.implement_interface(
            builder.use("union_binding"),
            object_type(builder, "root_interface"),
            entry("tracked", inner_field(builder, "state")),
            entry(
                "retracked",
                _union_binding_new(
                    builder,
                    inner_field(builder, "tagged_type"),
                    inner_field(builder, "pair"),
                    inner_field(builder, "active"),
                    inner_field(builder, "moved"),
                    builder.use("arg"),
                    inner_field(builder, "id"),
                ),
            ),
        )
    )
    define_object(
        builder, statements, "union_setter", "union storage setter", builder.record(entry("setter", setter_interface))
    )
    statements.append(
        builder.implement_interface(
            builder.use("union_setter"),
            setter_interface,
            entry(
                "get",
                builder.match_of(
                    target_builder.setter_get(builder, inner_field(builder, "setter")),
                    "__found",
                    None,
                    entry("none", builder.option_none(binding_interface)),
                    entry(
                        "some",
                        builder.option_some(
                            binding_interface,
                            builder.call_method(
                                reinterpret(builder, builder.use("__found"), "union_binding"), "pair", builder.tuple()
                            ),
                        ),
                    ),
                ),
            ),
            # the binding as it is now keeps its tracker state
            entry(
                "set",
                builder.match_of(
                    target_builder.setter_get(builder, inner_field(builder, "setter")),
                    "__found",
                    None,
                    entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "setter_set",
                            builder.sequence(
                                builder.let(
                                    "current_binding", reinterpret(builder, builder.use("__found"), "union_binding")
                                ),
                                builder.module_builder.return_to(
                                    "setter_set",
                                    _set_through(
                                        builder,
                                        inner_field(builder, "setter"),
                                        _union_binding_with(
                                            builder,
                                            builder.use("current_binding"),
                                            argument(builder, "new_binding"),
                                            builder.call_method(
                                                builder.use("current_binding"), "active", builder.tuple()
                                            ),
                                            builder.call_method(
                                                builder.use("current_binding"), "moved", builder.tuple()
                                            ),
                                        ),
                                        argument(builder, "drop_modified"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    define_interface(builder, statements, "union_reference_interface", entry("tagged_type", eval_type(builder)))
    define_object(
        builder,
        statements,
        "union_reference",
        "union reference",
        builder.record(entry("tagged_type", eval_type(builder)), entry("setter", setter_interface)),
    )
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            object_type(builder, "union_reference_interface"),
            entry("tagged_type", inner_field(builder, "tagged_type")),
        )
    )

    def record_with_context(*fields):
        return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields)

    def has_int(list_, value, label):
        return target_builder.any_of(
            builder, list_, label + "_item", builder.equal(builder.use(label + "_item"), value), label
        )

    def merge_moved():
        """Inside the union binding's merge: `merged_moved`, each variant's moved flag over the branches where the
        variant is active (this branch's own when none is), which must agree."""
        return [
            builder.let("merged_moved", builder.list_new(bool_type(builder))),
            count_let(builder, "moved_index"),
            builder.foreach(
                inner_field(builder, "moved"),
                "self_moved",
                builder.sequence(
                    builder.let("variant_index", builder.field(builder.use("moved_index"), "value")),
                    builder.let(
                        "moved_flag",
                        builder.record(
                            entry("set", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                            entry("value", builder.use("self_moved")),
                        ),
                    ),
                    builder.if_only(
                        has_int(inner_field(builder, "active"), builder.use("variant_index"), "active_in_self"),
                        builder.module_builder.set(
                            builder.field(builder.use("moved_flag"), "set"),
                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                        ),
                    ),
                    builder.foreach(
                        builder.use("other_bindings"),
                        "other_binding",
                        builder.if_only(
                            has_int(
                                builder.call_method(builder.use("other_binding"), "active", builder.tuple()),
                                builder.use("variant_index"),
                                "active_in_other",
                            ),
                            builder.sequence(
                                builder.let(
                                    "other_moved",
                                    builder.call_method(
                                        builder.call_method(builder.use("other_binding"), "moved", builder.tuple()),
                                        "get",
                                        builder.use("variant_index"),
                                    ),
                                ),
                                builder.if_else(
                                    builder.field(builder.use("moved_flag"), "set"),
                                    builder.if_only(
                                        builder.not_(
                                            builder.equal(
                                                builder.use("other_moved"),
                                                builder.field(builder.use("moved_flag"), "value"),
                                            )
                                        ),
                                        target_builder.return_method(
                                            builder,
                                            builder.eresult_error(
                                                binding_interface,
                                                loc(builder),
                                                builder.concatenate(
                                                    builder.string("owned payload "),
                                                    target_builder.key_string(
                                                        builder,
                                                        builder.call_method(
                                                            shape.field(
                                                                builder, inner_field(builder, "tagged_type"), "names"
                                                            ),
                                                            "get",
                                                            builder.use("variant_index"),
                                                        ),
                                                    ),
                                                    builder.string(" of "),
                                                    type_description(builder, inner_field(builder, "tagged_type")),
                                                    builder.string(" moved in some branches but not others"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("moved_flag"), "set"),
                                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                                        ),
                                        builder.module_builder.set(
                                            builder.field(builder.use("moved_flag"), "value"),
                                            builder.use("other_moved"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.push(builder.use("merged_moved"), builder.field(builder.use("moved_flag"), "value")),
                    builder.increment(builder.field(builder.use("moved_index"), "value")),
                ),
            ),
        ]

    statements.append(
        builder.implement_interface(
            builder.use("union_binding"),
            binding_interface,
            entry(
                "use",
                builder.sequence(
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            code_value_of(
                                builder,
                                argument(builder, "code"),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    builder.module_builder.as_(
                                        construct(
                                            builder,
                                            "union_reference",
                                            entry("tagged_type", inner_field(builder, "tagged_type")),
                                            entry("setter", argument(builder, "setter")),
                                        ),
                                        builder.module_builder.eval_type(),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            # dropped: refused while borrowed; then the live payloads, by the tag
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "__root_drop",
                        root_drop_in_method(
                            builder, inner_field(builder, "state"), "dropped (union binding)", code_type(builder)
                        ),
                    ),
                    _drop_live(builder, lambda name: inner_field(builder, name), code_type(builder)),
                    builder.return_(_code_list_sequence(builder, builder.use("drop_codes"))),
                ),
            ),
            entry(
                "fork",
                _union_binding_new(
                    builder,
                    inner_field(builder, "tagged_type"),
                    target_builder.fork_inner(builder, binding_interface, inner_field(builder, "pair")),
                    inner_field(builder, "active"),
                    inner_field(builder, "moved"),
                    inner_field(builder, "state"),
                    inner_field(builder, "id"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let(
                        "other_bindings", builder.list_new(target_builder.lowered_object_type(builder, "union_binding"))
                    ),
                    builder.let("other_pairs", builder.list_new(binding_interface)),
                    builder.let("merged_active", builder.list_new(int_type(builder))),
                    builder.foreach(
                        inner_field(builder, "active"),
                        "self_active",
                        builder.push(builder.use("merged_active"), builder.use("self_active")),
                    ),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.sequence(
                            builder.let("other_binding", reinterpret(builder, builder.use("other"), "union_binding")),
                            builder.push(builder.use("other_bindings"), builder.use("other_binding")),
                            builder.push(
                                builder.use("other_pairs"),
                                builder.call_method(builder.use("other_binding"), "pair", builder.tuple()),
                            ),
                            builder.foreach(
                                builder.call_method(builder.use("other_binding"), "active", builder.tuple()),
                                "other_active",
                                builder.if_only(
                                    builder.not_(
                                        has_int(
                                            builder.use("merged_active"), builder.use("other_active"), "active_merged"
                                        )
                                    ),
                                    builder.push(builder.use("merged_active"), builder.use("other_active")),
                                ),
                            ),
                        ),
                    ),
                    *merge_moved(),
                    builder.let(
                        "merged_pair",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_interface,
                                "merge",
                                inner_field(builder, "pair"),
                                record_with_context(entry("others", builder.use("other_pairs"))),
                            ),
                            binding_interface,
                        ),
                    ),
                    *states_merge(
                        builder,
                        inner_field(builder, "state"),
                        argument(builder, "others"),
                        "union_binding",
                        "merged_state",
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_interface,
                            _union_binding_new(
                                builder,
                                inner_field(builder, "tagged_type"),
                                builder.use("merged_pair"),
                                builder.use("merged_active"),
                                builder.use("merged_moved"),
                                builder.use("merged_state"),
                                inner_field(builder, "id"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _union_functions(builder, shape, statements)
    _bound_ref(builder, shape, statements)


def _variants(builder, function, tagged_type):
    """The per-variant list the host function `function` (`tagged_variants_all`, `tagged_variants_none`) makes for
    `tagged_type`."""
    return builder.call(
        builder.lower(builder.use(function)),
        builder.record(entry("xx", xx(builder)), entry("tagged_type", tagged_type)),
    )


def _variant_functions(builder, shape, statements):
    """The module's host functions over a tagged type's variants, which do not need its binding objects: the
    per-variant lists `tagged_variants_all`, `tagged_variants_none`, a variant's payload `tagged_payload` and
    `union_binding_drop_live`."""

    def define(name, fields, result_type, body_expression):
        target_builder.function_definition(builder, statements, "tagged", name, builder.record(*fields), result_type)
        target_builder.function_implementation(builder, statements, name, body_expression)

    for name, element_type, value in [
        ("tagged_variants_all", int_type, None),
        ("tagged_variants_none", bool_type, builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
    ]:
        define(
            name,
            [entry("xx", target_builder.xx_type(builder)), entry("tagged_type", eval_type(builder))],
            builder.list_type(element_type(builder)),
            body(
                builder,
                builder.return_(
                    _active_all(builder, shape, argument(builder, "tagged_type"))
                    if value is None
                    else _per_variant(builder, shape, argument(builder, "tagged_type"), lambda i: value, "moved_none")
                ),
            ),
        )
    define(
        "tagged_payload",
        [
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("tagged_type", eval_type(builder)),
            entry("pair", code_value_type(builder)),
            entry("index", int_type(builder)),
        ],
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        body(
            builder,
            builder.return_(
                builder.eresult_ok(
                    code_value_type(builder),
                    _payload_of(
                        builder,
                        shape,
                        argument(builder, "tagged_type"),
                        argument(builder, "pair"),
                        argument(builder, "index"),
                        code_value_type(builder),
                    ),
                )
            ),
        ),
    )
    _drop_live_function(builder, shape, statements)


def _union_functions(builder, shape, statements):
    """The module's host functions over union bindings, which the reference's methods call: `union_binding_get`,
    `union_binding_enter`, `union_pair_use`, `union_binding_mark_taken`, `union_binding_drop_sequence`
    and `union_reference_take`."""
    union_binding_type = object_type(builder, "union_binding")
    union_binding_inner = target_builder.lowered_object_type(builder, "union_binding")

    def define(name, fields, result_type, body_expression):
        target_builder.function_definition(builder, statements, "tagged", name, builder.record(*fields), result_type)
        target_builder.function_implementation(builder, statements, name, body_expression)

    def eresult(type_):
        return builder.call(builder.module_builder.types_eresult(), type_)

    def xx_loc():
        return [entry("xx", target_builder.xx_type(builder)), entry("loc", target_builder.loc_type(builder))]

    def setter():
        return entry("setter", _setter_interface(builder))

    define(
        "union_binding_get",
        [*xx_loc(), setter()],
        eresult(union_binding_type),
        body(
            builder,
            builder.return_(
                builder.eresult_ok(
                    union_binding_inner,
                    _union_binding_get_match(builder, union_binding_inner, argument(builder, "setter")),
                )
            ),
        ),
    )
    define(
        "union_binding_enter",
        [*xx_loc(), setter(), entry("kind", borrow_kind_type(builder))],
        eresult(union_binding_type),
        body(
            builder,
            builder.let(
                "union_binding",
                _union_binding_get_match(builder, union_binding_inner, argument(builder, "setter")),
            ),
            _union_binding_use(
                builder,
                builder.use("union_binding"),
                argument(builder, "kind"),
                union_binding_inner,
                argument(builder, "setter"),
            ),
            builder.return_(builder.eresult_ok(union_binding_inner, builder.use("union_binding"))),
        ),
    )
    define(
        "union_pair_use",
        [*xx_loc(), setter(), entry("union_binding", union_binding_type)],
        eresult(code_value_type(builder)),
        body(
            builder,
            builder.return_(
                interface_call(
                    builder,
                    _binding_interface(builder),
                    "use",
                    builder.call_method(argument(builder, "union_binding"), "pair", builder.tuple()),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("setter", _union_setter(builder, argument(builder, "setter"))),
                        entry("code", code_none(builder, loc(builder))),
                    ),
                )
            ),
        ),
    )
    define(
        "union_binding_mark_taken",
        [*xx_loc(), setter(), entry("tagged_type", eval_type(builder))],
        bool_type(builder),
        body(
            builder,
            builder.return_(
                _union_binding_mark(
                    builder,
                    lambda current_binding: builder.call_method(current_binding, "active", builder.tuple()),
                    lambda current_binding: _per_variant(
                        builder,
                        shape,
                        argument(builder, "tagged_type"),
                        lambda i: builder.call_method(
                            shape.field(builder, argument(builder, "tagged_type"), "drops"), "get", i
                        ),
                        "moved_all",
                    ),
                    True,
                    argument(builder, "setter"),
                )
            ),
        ),
    )
    define(
        "union_binding_drop_sequence",
        [*xx_loc(), entry("union_binding", union_binding_type)],
        eresult(code_type(builder)),
        body(
            builder,
            _drop_live(
                builder,
                lambda name: builder.call_method(argument(builder, "union_binding"), name, builder.tuple()),
                code_type(builder),
            ),
            builder.return_(_code_list_sequence(builder, builder.use("drop_codes"))),
        ),
    )
    define(
        "union_reference_take",
        [*xx_loc(), setter(), entry("tagged_type", eval_type(builder))],
        eresult(code_value_type(builder)),
        _union_reference_take_body(builder, shape),
    )


def _code_list_sequence(builder, codes):
    """The target's sequence of the code list `codes` (an eresult of a code)."""
    return interface_call(
        builder,
        builder.module_builder.eval_target(),
        "seq",
        builder.field(xx(builder), "target"),
        builder.record(entry("loc", loc(builder)), entry("entries", codes)),
    )


def _union_binding_drop_live(builder, shape, field, return_type):
    """Statements binding `drop_codes`, the drops of a union binding's live payloads (`field(name)` reads the binding's
    fields): for each active variant whose payload drops and was not moved, the payload rebuilt from the slots and
    dropped, under the test of the tag against its variant; errors leave as `return_type`."""
    tagged_type = field("tagged_type")
    return [
        builder.let("drop_codes", builder.list_new(code_type(builder))),
        builder.foreach(
            field("active"),
            "active_index",
            builder.if_only(
                and_bool(
                    builder,
                    builder.call_method(shape.field(builder, tagged_type, "drops"), "get", builder.use("active_index")),
                    builder.not_(builder.call_method(field("moved"), "get", builder.use("active_index"))),
                ),
                builder.sequence(
                    builder.let("drop_pair_value", _use(builder, field("pair"), _consumed(builder), return_type)),
                    builder.let(
                        "drop_payload",
                        payload_of(
                            builder,
                            tagged_type,
                            builder.use("drop_pair_value"),
                            builder.use("active_index"),
                            return_type,
                        ),
                    ),
                    builder.let(
                        "payload_drop_code",
                        unwrap_method(builder, drop_value(builder, builder.use("drop_payload")), return_type),
                    ),
                    builder.let(
                        "payload_condition",
                        shape.tag_test(
                            builder,
                            component(builder, builder.use("drop_pair_value"), builder.int_of(0), return_type),
                            tagged_type,
                            builder.use("active_index"),
                            return_type,
                        ),
                    ),
                    builder.let(
                        "payload_statement",
                        unwrap_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.if_only(
                                        graft(builder, builder.use("payload_condition")),
                                        builder.sequence(
                                            graft(
                                                builder, code_value_no_value(builder, builder.use("payload_drop_code"))
                                            )
                                        ),
                                    )
                                ),
                            ),
                            return_type,
                        ),
                    ),
                    builder.push(builder.use("drop_codes"), code_value_code(builder, builder.use("payload_statement"))),
                ),
            ),
        ),
    ]


def _drop_live_function(builder, shape, statements):
    """`union_binding_drop_live({xx, loc, tagged_type, active, moved, pair})`: the drops of a union binding's live
    payloads (`_union_binding_drop_live` over the argument's fields), an eresult of the code list."""
    statements.append(builder.let("code_list_type", builder.list_type(code_type(builder))))
    target_builder.function_definition(
        builder,
        statements,
        "tagged",
        "union_binding_drop_live",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("tagged_type", eval_type(builder)),
            entry("active", builder.list_type(int_type(builder))),
            entry("moved", builder.list_type(bool_type(builder))),
            entry("pair", _binding_interface(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("code_list_type")),
    )
    codes_type = builder.lower(builder.use("code_list_type"))
    target_builder.function_implementation(
        builder,
        statements,
        "union_binding_drop_live",
        body(
            builder,
            *_union_binding_drop_live(builder, shape, lambda name: argument(builder, name), codes_type),
            builder.return_(builder.eresult_ok(codes_type, builder.use("drop_codes"))),
        ),
    )


def _drop_live(builder, field, return_type):
    """Statement binding `drop_codes`, the drops of the live payloads of the union binding whose fields `field(name)`
    reads (`union_binding_drop_live`); errors leave as `return_type`."""
    return builder.let(
        "drop_codes",
        call_unwrapped(
            builder,
            "union_binding_drop_live",
            return_type,
            *[entry(name, field(name)) for name in ["tagged_type", "active", "moved", "pair"]],
        ),
    )


def _drop_sequence(builder, union_binding):
    """Inside a method yielding an eresult of the code value: the drops of the live payloads of the union binding
    `union_binding`, in sequence (a code, `union_binding_drop_sequence`; errors leave)."""
    return call_unwrapped(
        builder, "union_binding_drop_sequence", code_value_type(builder), entry("union_binding", union_binding)
    )


def _refuse_moved(builder, shape, union_binding, return_type, what, tagged_type):
    """Statement leaving with the error (an eresult of `return_type`) when an active variant of the union binding
    `union_binding` (of the type `tagged_type`) was moved out; `what` ends the message (the use refused)."""
    return builder.foreach(
        builder.call_method(union_binding, "active", builder.tuple()),
        "active_variant",
        builder.if_only(
            builder.call_method(
                builder.call_method(union_binding, "moved", builder.tuple()), "get", builder.use("active_variant")
            ),
            target_builder.return_method(
                builder,
                builder.eresult_error(
                    return_type,
                    loc(builder),
                    builder.concatenate(
                        builder.string("the payload of "),
                        target_builder.key_string(
                            builder,
                            builder.call_method(
                                shape.field(builder, tagged_type, "names"), "get", builder.use("active_variant")
                            ),
                        ),
                        builder.string(" was moved out of this "),
                        type_description(builder, tagged_type),
                        builder.string(what),
                    ),
                ),
            ),
        ),
    )


def _union_reference_take_body(builder, shape):
    """The body of `union_reference_take({xx, loc, setter, tagged_type})`: the union value (an eresult of the code
    value) the reference whose handle is `setter` loads whole (a mutable use of the binding, refused when an active
    variant was moved out): the tuple read from the storage binding and viewed as the union; every variant whose
    payload drops is marked moved (the binding holds nothing to drop after)."""
    setter = argument(builder, "setter")
    tagged_type = argument(builder, "tagged_type")
    return body(
        builder,
        builder.let(
            "union_binding",
            call_unwrapped(
                builder,
                "union_binding_enter",
                code_value_type(builder),
                entry("setter", setter),
                entry("kind", borrow_kind(builder, True)),
            ),
        ),
        _refuse_moved(
            builder,
            shape,
            builder.use("union_binding"),
            code_value_type(builder),
            ": the union can't be taken whole",
            tagged_type,
        ),
        builder.let(
            "taken_pair_value",
            _use(
                builder,
                builder.call_method(builder.use("union_binding"), "pair", builder.tuple()),
                _union_setter(builder, setter),
                code_value_type(builder),
            ),
        ),
        builder.let("__marked", _mark_taken(builder, setter, tagged_type)),
        builder.return_(ok_code_value(builder, retag_values(builder, builder.use("taken_pair_value"), tagged_type))),
    )


def _union_reference_take(builder, return_type):
    """Inside a `union_reference` method: statement binding `union_value`, the union value the reference loads whole
    (`union_reference_take`; errors leave as `return_type`)."""
    return builder.let(
        "union_value",
        call_unwrapped(
            builder,
            "union_reference_take",
            return_type,
            entry("setter", _reference_setter(builder)),
            entry("tagged_type", inner_field(builder, "tagged_type")),
        ),
    )


def _mark_taken(builder, setter, tagged_type):
    """The marking of every variant whose payload drops moved in the binding `setter` leads to
    (`union_binding_mark_taken`)."""
    return context_call(builder, "union_binding_mark_taken", entry("setter", setter), entry("tagged_type", tagged_type))


def key_is(builder, *keys):
    """Inside a type's aspect dispatch: whether the asked key is one of `keys`."""
    condition = builder.equal(argument(builder, "key"), keys[0])
    for key in keys[1:]:
        condition = or_bool(builder, condition, builder.equal(argument(builder, "key"), key))
    return condition


def type_dispatch(builder, interface_id, drops, pair):
    """A tagged type's aspect dispatch (`self_type`): its union aspect, its own interface (`interface_id`) and levels
    are itself; one whose payloads drop (`drops()`) is an owner over its tuple, drops, binds and takes parameters per
    variant (`bound`); its other aspects are its tuple's (`pair()`)."""
    return builder.module_builder.if_of(
        [
            (
                key_is(
                    builder,
                    aspect_id(builder, "union"),
                    interface_id,
                    builder.lower(builder.field(builder.use("destructor"), "levels_interface_id")),
                ),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
            (
                builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                builder.option_none(builder.module_builder.types_aspect()),
            ),
            # a tagged type whose payloads drop is an owner over its tuple (lifetimes' `owner_interface`: a borrow of it
            # reads as the tuple, matched through this type's union aspect), and drops, binds and takes parameters
            # per variant (`bound`)
            (
                key_is(
                    builder,
                    builder.lower(builder.field(builder.use("destructor"), "owner_interface_id")),
                    drop_aspect_id(builder),
                    element_aspect_id(builder),
                ),
                builder.if_else(
                    drops(),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ),
            # bind, initial_bind and set are its own when a payload drops, else the tuple's as the others
            (
                and_bool(
                    builder,
                    key_is(builder, *[aspect_id(builder, name) for name in ["bind", "initial_bind", "set"]]),
                    drops(),
                ),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
        ],
        type_aspect(builder, xx(builder), pair(), argument(builder, "key")),
    )


def bound_type(builder, shape, statements):
    """The union type's `bind`, `initial_bind` and drop when a payload drops (its dispatch routes them here only
    then): the tuple's plain binding, taken over as the union binding (a parameter's emits no code: it is a view of
    the slots plus the tracker state); a dropped value is bound and its binding dropped."""
    bind_result_type = builder.module_builder.types_bind_result()

    # `tagged_pair_bind({xx, loc, pair_type, cv})`: the tuple's plain binding of `cv` (viewed as the tuple `pair_type`)
    target_builder.function_definition(
        builder,
        statements,
        "tagged",
        "tagged_pair_bind",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("pair_type", eval_type(builder)),
            entry("cv", code_value_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), bind_result_type),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "tagged_pair_bind",
        body(
            builder,
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_bind(),
                    "bind",
                    builder.field(
                        aspect_lookup(
                            builder,
                            xx(builder),
                            argument(builder, "pair_type"),
                            builder.module_builder.eval_aspect_bind(),
                        ),
                        "value",
                    ),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("cv", retag_values(builder, argument(builder, "cv"), argument(builder, "pair_type"))),
                    ),
                )
            ),
        ),
    )

    def pair_bind(code_value, return_type):
        return call_unwrapped(
            builder,
            "tagged_pair_bind",
            return_type,
            entry("pair_type", shape.pair_in(builder)),
            entry("cv", code_value),
        )

    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    builder.let("union_bind_result", pair_bind(argument(builder, "cv"), bind_result_type)),
                    builder.return_(
                        _bound_of(builder, shape, outer(builder), builder.use("union_bind_result"), bind_result_type)
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                body(
                    builder,
                    builder.let(
                        "union_initial_binding",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_initial_bind(),
                                "initial_bind",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        shape.pair_in(builder),
                                        builder.module_builder.eval_aspect_initial_bind(),
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "slot",
                                        slot_retagged(builder, shape.pair_in(builder)),
                                    ),
                                ),
                            ),
                            _binding_interface(builder),
                        ),
                    ),
                    builder.let(
                        "initial_bind_result",
                        builder.record(
                            entry("code", code_none(builder, loc(builder))),
                            entry("binding", builder.use("union_initial_binding")),
                        ),
                    ),
                    builder.let(
                        "initial_bound",
                        unwrap_method(
                            builder,
                            _bound_of(
                                builder, shape, outer(builder), builder.use("initial_bind_result"), bind_result_type
                            ),
                            _binding_interface(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            _binding_interface(builder), builder.field(builder.use("initial_bound"), "binding")
                        )
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let("drop_bind_result", pair_bind(argument(builder, "cv"), code_type(builder))),
                    builder.let(
                        "drop_union_binding",
                        unwrap_method(
                            builder,
                            _bound_of(
                                builder, shape, outer(builder), builder.use("drop_bind_result"), bind_result_type
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.let(
                        "drop_code",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                _binding_interface(builder),
                                "drop",
                                builder.field(builder.use("drop_union_binding"), "binding"),
                                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.return_(
                        code_sequence(
                            builder, builder.field(builder.use("drop_union_binding"), "code"), builder.use("drop_code")
                        )
                    ),
                ),
            ),
        )
    )


def raw_set_implementation(builder, shape, statements):
    """The union type's assignment (its dispatch routes `set` here when a payload drops): a place of the union type
    itself is a raw place (a bound union is assigned through its reference, `union_reference`; an element in its
    container's storage through its view; a mutable borrow's place through the borrow): refused (`raw_place_refused`),
    as reading such a place whole is (the target's raw place refusal: `element_use`/`element_take` are the operations).
    """
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.module_builder.eval_aspect_set(),
            entry("set", target_builder.raw_place_refused(builder, outer(builder))),
        )
    )


def element_implementation(builder, shape, statements):
    """values.atz's element aspect of the union type (its dispatch routes it here when a payload drops): used in
    its container's storage, the element is its view (elem_view.atz: `match` on it borrows the payload in place); put,
    the value (cast to the union: a binding's use moves) is put as its tuple; taken, the place is read as the union
    value."""
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.use("element_aspect"),
            entry(
                "use",
                body(
                    builder,
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_values(
                                builder,
                                argument(builder, "cv"),
                                builder.call(
                                    builder.lower(builder.field(builder.use("elem_view"), "of")), outer(builder)
                                ),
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
                        "union_value",
                        unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                            builder.module_builder.types_code_value(),
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "element_put_function")),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry(
                                    "place", retag_values(builder, argument(builder, "place"), shape.pair_in(builder))
                                ),
                                entry("cv", retag_values(builder, builder.use("union_value"), shape.pair_in(builder))),
                            ),
                        )
                    ),
                ),
            ),
            entry("take", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
        )
    )


def _bound_ref(builder, shape, statements):
    """The `union_reference` type's aspects (see `bound`)."""
    bind_result_type = builder.module_builder.types_bind_result()
    tagged_type = inner_field(builder, "tagged_type")
    union_binding = builder.use("union_binding")
    self_type(
        builder,
        statements,
        "union_reference",
        builder.concatenate(builder.string("reference to "), type_description(builder, tagged_type)),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), key),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                )
                for key in [
                    aspect_id(builder, "union"),
                    aspect_id(builder, "field"),
                    aspect_id(builder, "bind"),
                    aspect_id(builder, "set"),
                    aspect_id(builder, "field"),
                    drop_aspect_id(builder),
                    lower_use(builder, "union_reference_interface_id"),
                ]
            ],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        target_builder.cast_from_panic(builder),
        # taken as the union itself (a parameter, a return, a store): loaded whole; as a borrow type over what the
        # union reads as (its tuple: lifetimes' `owner_interface`): borrowed in place
        or_bool(
            builder,
            is_equal(builder, xx(builder), tagged_type, argument(builder, "dest_type")),
            is_borrow_type_over(builder, tagged_type, argument(builder, "dest_type")),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), tagged_type, argument(builder, "dest_type")),
                builder.sequence(
                    _union_reference_take(builder, code_value_type(builder)),
                    target_builder.return_method(builder, ok_code_value(builder, builder.use("union_value"))),
                ),
            ),
            builder.let("borrow_kind", borrow_type_field(builder, argument(builder, "dest_type"), "kind")),
            *_union_binding_enter(builder, builder.use("borrow_kind"), code_value_type(builder)),
            _refuse_moved(
                builder,
                shape,
                union_binding,
                code_value_type(builder),
                " (by a match): nothing to borrow",
                inner_field(builder, "tagged_type"),
            ),
            builder.let(
                "union_value",
                retag_values(
                    builder,
                    _union_pair_use(builder, union_binding, code_value_type(builder)),
                    tagged_type,
                ),
            ),
            builder.let("borrow_under", borrow_type_field(builder, argument(builder, "dest_type"), "under")),
            # the borrow is the address of the union's place (read as the borrow's under: itself, what it reads as,
            # or a type it converts to)
            builder.let(
                "borrow_value",
                unwrap_method(
                    builder,
                    reference_make_eresult(
                        builder,
                        builder.use("borrow_under"),
                        builder.if_else(
                            or_bool(
                                builder,
                                is_equal(builder, xx(builder), tagged_type, builder.use("borrow_under")),
                                is_owner_over(builder, tagged_type, builder.use("borrow_under")),
                            ),
                            retag_values(builder, builder.use("union_value"), builder.use("borrow_under")),
                            unwrap_method(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("borrow_under"),
                                    builder.use("union_value"),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        builder.use("borrow_kind"),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "cast_borrow_type",
                borrow_type(
                    builder,
                    builder.use("borrow_kind"),
                    builder.use("borrow_under"),
                    borrow_type_field(builder, argument(builder, "dest_type"), "owned"),
                    builder.boolean(True),
                    _union_binding_origin(builder, union_binding, inner_field(builder, "setter")),
                    empty_path(builder),
                    cast_held(
                        builder,
                        builder.use("borrow_kind"),
                        root_reference(
                            builder,
                            builder.call_method(union_binding, "id", builder.tuple()),
                            inner_field(builder, "setter"),
                        ),
                        empty_path(builder),
                        code_value_type(builder),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder, retag_values(builder, builder.use("borrow_value"), builder.use("cast_borrow_type"))
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "union_reference_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        tagged_type,
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "union_reference_interface", "tagged_type"
                        ),
                    ),
                )
            ),
        ),
    )
    # `move()`: the union taken whole as itself (the cast a parameter, a return or a store makes: the binding ends
    # moved), wherever the reference was reached (a binding, or a field of a record)
    target_builder.define_object(
        builder,
        statements,
        "union_move",
        "union move",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    target_builder.call_object(
        builder,
        statements,
        "union_move",
        "union move",
        body(
            builder,
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    aspect_call(
                        builder, xx(builder), inner_field(builder, "ref"), "union_reference_interface", "tagged_type"
                    ),
                    inner_field(builder, "self"),
                )
            ),
        ),
    )
    _union_drop(builder, shape, statements)
    # fields: `.move()` and `.drop()` (the ones the reference answers: a union has no fields)
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.if_only(
                        target_builder.key_equals(builder, argument(builder, "key"), "move"),
                        target_builder.return_method(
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
                                            "union_move",
                                            entry("ref", outer(builder)),
                                            entry("self", argument(builder, "value")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(key_equals(builder, argument(builder, "key"), "drop")),
                        return_method(
                            builder,
                            builder.eresult_error(
                                code_value_type(builder),
                                loc(builder),
                                builder.concatenate(
                                    type_description(builder, tagged_type),
                                    builder.string(" has no field "),
                                    key_string(builder, argument(builder, "key")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    construct(
                                        builder,
                                        "union_drop",
                                        entry("tagged_type", tagged_type),
                                        entry("setter", inner_field(builder, "setter")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # bound: loaded whole into the new binding
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    _union_reference_take(builder, bind_result_type),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_bind(),
                            "bind",
                            builder.field(
                                aspect_lookup(
                                    builder, xx(builder), tagged_type, builder.module_builder.eval_aspect_bind()
                                ),
                                "value",
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("cv", builder.use("union_value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # an unused reference drops nothing
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            builder.use("drop_aspect"),
            entry("drop", builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
        )
    )
    # assigned: the new value binds, then the old one's live payload drops (refused while borrowed), and the
    # binding is the new one, the same root
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "new_bind_result",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(
                                    aspect_lookup(
                                        builder, xx(builder), tagged_type, builder.module_builder.eval_aspect_bind()
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "cv",
                                        unwrap_method(
                                            builder,
                                            cast_value(
                                                builder,
                                                xx(builder),
                                                loc(builder),
                                                tagged_type,
                                                argument(builder, "value"),
                                            ),
                                            code_value_type(builder),
                                        ),
                                    ),
                                ),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    *_union_binding_get(builder, code_value_type(builder)),
                    builder.let(
                        "__root_drop",
                        root_drop_in_method(
                            builder,
                            builder.call_method(union_binding, "state", builder.tuple()),
                            "reassigned",
                            code_value_type(builder),
                        ),
                    ),
                    builder.let("old_drop_code", _drop_sequence(builder, union_binding)),
                    # the new value's tuple, read from its temporary binding, is stored into the binding's own
                    # storage (through the tuple's `set`): the storage stays the binding's, so branches that assign
                    # it and branches that don't merge one storage
                    builder.let(
                        "new_binding",
                        reinterpret(builder, builder.field(builder.use("new_bind_result"), "binding"), "union_binding"),
                    ),
                    builder.let(
                        "new_tuple",
                        _use(
                            builder,
                            builder.call_method(builder.use("new_binding"), "pair", builder.tuple()),
                            _consumed(builder),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "storage_target",
                        _union_pair_use(builder, union_binding, code_value_type(builder)),
                    ),
                    builder.let(
                        "set_result",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_set(),
                                "set",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        shape.field(builder, tagged_type, "pair_type"),
                                        builder.module_builder.eval_aspect_set(),
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "target",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("storage_target")),
                                        ),
                                    ),
                                    entry(
                                        "value",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("new_tuple")),
                                        ),
                                    ),
                                ),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    # the binding holds the new value: every variant may be active, none moved
                    builder.let(
                        "__marked",
                        _union_binding_mark(
                            builder,
                            lambda current_binding: _variants(builder, "tagged_variants_all", tagged_type),
                            lambda current_binding: _variants(builder, "tagged_variants_none", tagged_type),
                            True,
                            _reference_setter(builder),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_no_value(
                                builder,
                                _codes(
                                    builder,
                                    builder.field(builder.use("new_bind_result"), "code"),
                                    code_value_code(builder, builder.use("new_tuple")),
                                    code_value_code(builder, builder.use("storage_target")),
                                    builder.use("old_drop_code"),
                                    code_value_code(builder, builder.use("set_result")),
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
    statements.append(
        builder.implement_interface(
            builder.use("union_reference"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                variants(
                    builder,
                    shape.field_bare(builder, tagged_type, "names"),
                    shape.field_bare(builder, tagged_type, "elements"),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    *_union_binding_enter(builder, borrow_kind(builder, False), code_value_type(builder)),
                    builder.let(
                        "taken_pair_value",
                        _use(
                            builder,
                            builder.call_method(union_binding, "pair", builder.tuple()),
                            _consumed(builder),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            shape.tag_test(
                                builder,
                                component(
                                    builder,
                                    builder.use("taken_pair_value"),
                                    builder.int_of(0),
                                    code_value_type(builder),
                                ),
                                tagged_type,
                                argument(builder, "variant_index"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    builder.let("extracted_variant", argument(builder, "variant_index")),
                    builder.let(
                        "extracted_drops",
                        builder.call_method(
                            shape.field(builder, tagged_type, "drops"), "get", builder.use("extracted_variant")
                        ),
                    ),
                    *_union_binding_enter(
                        builder,
                        builder.if_else(
                            builder.use("extracted_drops"), borrow_kind(builder, True), borrow_kind(builder, False)
                        ),
                        code_value_type(builder),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.use("extracted_drops"),
                            builder.call_method(
                                builder.call_method(union_binding, "moved", builder.tuple()),
                                "get",
                                builder.use("extracted_variant"),
                            ),
                        ),
                        target_builder.return_method(
                            builder,
                            builder.eresult_error(
                                code_value_type(builder),
                                loc(builder),
                                builder.concatenate(
                                    builder.string("owned payload "),
                                    target_builder.key_string(
                                        builder,
                                        builder.call_method(
                                            shape.field(builder, tagged_type, "names"),
                                            "get",
                                            builder.use("extracted_variant"),
                                        ),
                                    ),
                                    builder.string(" of "),
                                    type_description(builder, tagged_type),
                                    builder.string(" already moved"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "__marked",
                        builder.if_else(
                            builder.use("extracted_drops"),
                            _union_binding_mark(
                                builder,
                                lambda current_binding: builder.list_new(
                                    int_type(builder), builder.use("extracted_variant")
                                ),
                                lambda current_binding: _per_variant(
                                    builder,
                                    shape,
                                    tagged_type,
                                    lambda i: or_bool(
                                        builder,
                                        builder.equal(i, builder.use("extracted_variant")),
                                        builder.call_method(
                                            builder.call_method(current_binding, "moved", builder.tuple()), "get", i
                                        ),
                                    ),
                                    "moved_extracted",
                                ),
                                True,
                                _reference_setter(builder),
                            ),
                            _union_binding_mark(
                                builder,
                                lambda current_binding: builder.list_new(
                                    int_type(builder), builder.use("extracted_variant")
                                ),
                                lambda current_binding: builder.call_method(current_binding, "moved", builder.tuple()),
                                False,
                                _reference_setter(builder),
                            ),
                        ),
                    ),
                    builder.let(
                        "extracted_pair_value",
                        _union_pair_use(builder, union_binding, code_value_type(builder)),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            payload_of(
                                builder,
                                tagged_type,
                                builder.use("extracted_pair_value"),
                                builder.use("extracted_variant"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _union_drop(builder, shape, statements):
    """`union_drop{tagged_type, setter}`, the `.drop()` of a reference to a union binding (the owned binding's `odrop`):
    called, it drops the binding's live payloads now, as its scope's end would (each active variant whose payload drops
    and was not moved, read from its parts and dropped under the test of the tag), and marks every variant whose payload
    drops moved; refused while the binding is borrowed. It yields no value."""
    define_object(
        builder,
        statements,
        "union_drop",
        "union drop",
        builder.record(entry("tagged_type", eval_type(builder)), entry("setter", _setter_interface(builder))),
    )
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        statements,
        "union_drop",
        builder.string("union drop"),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )
    union_binding = builder.use("union_binding")
    statements.append(
        builder.implement_interface(
            builder.use("union_drop"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    *_union_binding_get(builder, code_value_type(builder)),
                    builder.let(
                        "__root_drop",
                        root_drop_in_method(
                            builder,
                            builder.call_method(union_binding, "state", builder.tuple()),
                            "dropped",
                            code_value_type(builder),
                        ),
                    ),
                    builder.let("drop_code", _drop_sequence(builder, union_binding)),
                    builder.let(
                        "__marked",
                        _mark_taken(builder, _reference_setter(builder), inner_field(builder, "tagged_type")),
                    ),
                    builder.return_(ok_code_value(builder, code_value_no_value(builder, builder.use("drop_code")))),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def variants(builder, names, elements):
    """The `aspect_union` variants of a union type (its `names` and payload `elements`): one per name with its
    payload type."""
    return builder.sequence(
        builder.let("variants", builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant"))),
        builder.let("variant_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            names,
            "name",
            builder.sequence(
                builder.push(
                    builder.use("variants"),
                    builder.call(
                        builder.eval_builtin("aspect_union_variant"),
                        builder.record(
                            entry("key", builder.use("name")),
                            entry(
                                "type",
                                builder.call_method(
                                    elements, "get", builder.field(builder.use("variant_index"), "value")
                                ),
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("variant_index"), "value")),
            ),
        ),
        builder.return_(builder.use("variants")),
    )
