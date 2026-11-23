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
from ..eco_mb import entry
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
    drop_aspect_id,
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
    """How a tagged type reads: `f(e, ty, field)` (with the method's `xx`) and `f_bare(e, ty, field)` (without) read
    the field of the type object `ty`: `names` (constkeys, the variants in order), `pooled` (each variant's slots'
    part indices, an option: none for a variant without storage), `drops` (each variant's payload drops), `elems`
    (each variant's payload type), `i32`, `unit`, `pt` (the tuple); `tag_test(e, tag_cv, ty, index, ret_t)` stages
    the test of the tag code value against a variant index (a host int) as a code value (errors leaving as `ret_t`);
    `pair_in(e)` is the tuple type inside the type's own methods; `obj` names the module's type object."""

    def __init__(self, object_name, field, field_bare, tag_test, pair_in):
        self.object_name = object_name
        self.field = field
        self.field_bare = field_bare
        self.tag_test = tag_test
        self.pair_in = pair_in


def component(builder, pair_code_value, index_expr, return_type):
    """The component `index_expr` (a host int: a component index plus one, after the tag) of the tuple `pair_cv`,
    projected (the tuple's record aspect: reading it takes nothing else out of the tuple, whose other components
    belong to inactive variants); its errors leave the method as an eresult of `ret_t`."""
    return unwrap_method(
        builder,
        builder.call_method(
            tm.composite_parts(builder, pair_code_value, "record"), "get", tm.index_key(builder, index_expr)
        ),
        return_type,
    )


def _storage_view(builder, type_, parts):
    """The value of `ty_` held whole in the storage, the one part of `parts` (the target's `union_view`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_view")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("ty", type_),
            entry("cv", builder.call_method(parts, "get", builder.int_of(0))),
        ),
    )


def storage_store(builder, storage_type, code_value_option):
    """The storage `storage_t` holding the payload `cv_opt` (an option of a code value; none: the storage's zero), the
    target's `union_store`: an eresult(cve)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_store")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("ty", storage_type),
            entry("cv", code_value_option),
        ),
    )


def storage_type(builder, elements):
    """The storage type for the payload types `elems` (a host list), the target's `union_storage`."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "union_storage")),
        builder.record(entry("xx", xx(builder)), entry("elems", elements)),
    )


def payload_of(builder, shape, tagged_type, pair_code_value, variant_index, return_type):
    """The payload of the variant `vix` (a host int) of the tagged type `ut` in its tuple `pair_cv`: the unit (no code)
    for a variant without storage, else the payload read from its parts (code values of the tuple's components named by
    `pooled`: the storage, `_storage_view`), a value of the payload type; errors leave the method as an eresult of
    `ret_t`."""
    return builder.match_of(
        builder.call_method(shape.field(builder, tagged_type, "pooled"), "get", variant_index),
        "__pl",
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
                "__po",
                builder.sequence(
                    builder.let("__pps", tm.composite_parts(builder, pair_code_value, "record")),
                    builder.let("__pls", builder.list_new(code_value_type(builder))),
                    builder.foreach(
                        builder.use("__pl"),
                        "__pj",
                        builder.push(
                            builder.use("__pls"),
                            unwrap_method(
                                builder,
                                builder.call_method(
                                    builder.use("__pps"),
                                    "get",
                                    tm.index_key(
                                        builder,
                                        builder.module_builder.operator_add(builder.use("__pj"), builder.int_of(1)),
                                    ),
                                ),
                                return_type,
                            ),
                        ),
                    ),
                    builder.module_builder.return_to(
                        "__po",
                        _storage_view(
                            builder,
                            builder.call_method(shape.field(builder, tagged_type, "elems"), "get", variant_index),
                            builder.use("__pls"),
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
        "ubinding",
        entry("ut", tagged_type),
        entry("pair", pair),
        entry("active", active),
        entry("moved", moved),
        entry("st", state),
        entry("id", id_),
    )


def _union_binding_with(builder, union_binding, pair, active, moved):
    """The union binding `ub` with a new storage binding and variant state: the same root (its type, tracker state
    and id)."""
    return _union_binding_new(
        builder,
        builder.call_method(union_binding, "ut", builder.tuple()),
        pair,
        active,
        moved,
        builder.call_method(union_binding, "st", builder.tuple()),
        builder.call_method(union_binding, "id", builder.tuple()),
    )


def _union_binding_origin(builder, union_binding, setter):
    """The provenance of a reference to the union binding `ub`: the binding as the root, reached through `setter`
    (the reference's handle)."""
    return origin_of(builder, rref(builder, builder.call_method(union_binding, "id", builder.tuple()), setter))


def _union_binding_use(builder, union_binding, kind, return_type):
    """Statement, inside a `uref` method: a `kind` use of the union binding `ub` (a temporary one, checked against
    the borrows of it)."""
    return builder.let(
        "__u",
        use_m(
            builder,
            _union_binding_origin(builder, union_binding, inner_field(builder, "setter")),
            empty_path(builder),
            kind,
            builder.option_none(int_type(builder)),
            return_type,
            "union use",
        ),
    )


def _union_binding_get(builder, return_type):
    """Inside a `uref` method (errors leaving as `ret_t`): statements binding `ub` to the union binding the
    reference's handle leads to in the method's context (the current fork's own); a handle leading nowhere (the
    binding left its scope, or was consumed) is the error."""
    return [
        builder.let(
            "ub",
            builder.match_of(
                tm.setter_get(builder, inner_field(builder, "setter")),
                "__g",
                None,
                entry(
                    "none",
                    tm.return_method(
                        builder,
                        builder.eresult_error(
                            return_type,
                            loc(builder),
                            builder.string("union reference: its binding is no longer in scope"),
                        ),
                    ),
                ),
                entry("some", reinterpret(builder, builder.use("__g"), "ubinding")),
            ),
        )
    ]


def _union_binding_mark(builder, active, moved, drop_modified):
    """Inside a `uref` method: the setting (whether the handle led somewhere) of the tracker state of the referenced
    binding as it is now (`gb`): its active variants `active(gb)` and moved flags `moved(gb)`, the storage binding
    kept."""
    return builder.match_of(
        tm.setter_get(builder, inner_field(builder, "setter")),
        "__g",
        None,
        entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
        entry(
            "some",
            builder.module_builder.labeled(
                "__mkb",
                builder.sequence(
                    builder.let("gb", reinterpret(builder, builder.use("__g"), "ubinding")),
                    builder.module_builder.return_to(
                        "__mkb",
                        _set_through(
                            builder,
                            inner_field(builder, "setter"),
                            _union_binding_with(
                                builder,
                                builder.use("gb"),
                                builder.call_method(builder.use("gb"), "pair", builder.tuple()),
                                active(builder.use("gb")),
                                moved(builder.use("gb")),
                            ),
                            builder.module_builder.as_(builder.boolean(drop_modified), bool_type(builder)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _union_setter(builder):
    """Inside a `uref` method: the handle to the storage binding of the referenced binding."""
    return construct(builder, "usetter", entry("setter", inner_field(builder, "setter")))


def _use(builder, binding, setter, return_type):
    """Inside a method yielding an eresult of `ret_t`: the use of `binding` through `setter` (its errors leave)."""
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
    """A list with `value(i)` (a bool) for every variant index `i` of `ut` (a valued block labeled `lbl`)."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.let(label + "_l", builder.list_new(bool_type(builder))),
            count_let(builder, label + "_i"),
            builder.foreach(
                shape.field(builder, tagged_type, "names"),
                "_",
                builder.sequence(
                    builder.push(builder.use(label + "_l"), value(builder.field(builder.use(label + "_i"), "v"))),
                    builder.increment(builder.field(builder.use(label + "_i"), "v")),
                ),
            ),
            builder.module_builder.return_to(label, builder.use(label + "_l")),
        ),
    )


def _active_all(builder, shape, tagged_type):
    """Every variant index of `ut`."""
    return builder.module_builder.labeled(
        "aa",
        builder.sequence(
            builder.let("aal", builder.list_new(int_type(builder))),
            count_let(builder, "aai"),
            builder.foreach(
                shape.field(builder, tagged_type, "names"),
                "_",
                builder.sequence(
                    builder.push(builder.use("aal"), builder.field(builder.use("aai"), "v")),
                    builder.increment(builder.field(builder.use("aai"), "v")),
                ),
            ),
            builder.module_builder.return_to("aa", builder.use("aal")),
        ),
    )


def _bound_of(builder, shape, tagged_type, bind_result, bind_result_type):
    """The bind result (an eresult of `br_t`) of the union binding over the tuple's binding of the bind result `br`,
    every variant active and none moved, its code `br`'s."""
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
                        _active_all(builder, shape, tagged_type),
                        _per_variant(
                            builder,
                            shape,
                            tagged_type,
                            lambda i: builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            "mn",
                        ),
                        builder.call_method(tr(builder), "state_new", builder.tuple()),
                        builder.call_method(tr(builder), "next_id", builder.tuple()),
                    ),
                ),
            ),
        ),
    )


def bound(builder, shape, statements):
    """The union binding `ubinding{ut, pair, active, moved, st, id}` of a union whose payloads drop, its use's
    reference type `uref{ut, setter}` and the storage setter `usetter{setter}`. `pair` is the plain binding of the tuple
    (the storage); `active` the variants the value may be (every one when bound; the one a match case extracts, there);
    `moved` whether each variant's payload was moved out (by a match, or with the whole value; only a variant whose
    payload drops is ever marked); `st` and `id` make it a root in the borrow tracker (lifetimes.atz, `root_m`: its own
    state of live borrows, its id): a borrow of the union registers against it, and matching, taking whole, assigning
    and dropping the binding are uses checked against the live borrows (a match that moves a payload out, and taking it
    whole, are mutable uses; the test of a tag and the extraction of a payload that does not drop are shared).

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
    binding_interface = _binding_interface(builder)
    setter_interface = _setter_interface(builder)
    ints_type = builder.list_type(int_type(builder))
    bools_type = builder.list_type(bool_type(builder))
    define_object(
        builder,
        statements,
        "ubinding",
        "union binding",
        builder.record(
            entry("ut", eval_type(builder)),
            entry("pair", binding_interface),
            entry("active", ints_type),
            entry("moved", bools_type),
            entry("st", rstate_t(builder, module=True)),
            entry("id", int_type(builder)),
        ),
    )
    tm.accessor(builder, statements, "ubinding", "ut", eval_type(builder))
    tm.accessor(builder, statements, "ubinding", "pair", binding_interface)
    tm.accessor(builder, statements, "ubinding", "active", ints_type)
    tm.accessor(builder, statements, "ubinding", "moved", bools_type)
    tm.accessor(builder, statements, "ubinding", "st", rstate_t(builder, module=True))
    tm.accessor(builder, statements, "ubinding", "id", int_type(builder))
    statements.append(
        builder.implement_interface(
            builder.use("ubinding"), object_type(builder, "root_m"), entry("tracked", inner_field(builder, "st"))
        )
    )
    define_object(
        builder, statements, "usetter", "union storage setter", builder.record(entry("setter", setter_interface))
    )
    statements.append(
        builder.implement_interface(
            builder.use("usetter"),
            setter_interface,
            entry(
                "get",
                builder.match_of(
                    tm.setter_get(builder, inner_field(builder, "setter")),
                    "__g",
                    None,
                    entry("none", builder.option_none(binding_interface)),
                    entry(
                        "some",
                        builder.option_some(
                            binding_interface,
                            builder.call_method(
                                reinterpret(builder, builder.use("__g"), "ubinding"), "pair", builder.tuple()
                            ),
                        ),
                    ),
                ),
            ),
            # the binding as it is now keeps its tracker state
            entry(
                "set",
                builder.match_of(
                    tm.setter_get(builder, inner_field(builder, "setter")),
                    "__g",
                    None,
                    entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "us",
                            builder.sequence(
                                builder.let("gb", reinterpret(builder, builder.use("__g"), "ubinding")),
                                builder.module_builder.return_to(
                                    "us",
                                    _set_through(
                                        builder,
                                        inner_field(builder, "setter"),
                                        _union_binding_with(
                                            builder,
                                            builder.use("gb"),
                                            argument(builder, "new_binding"),
                                            builder.call_method(builder.use("gb"), "active", builder.tuple()),
                                            builder.call_method(builder.use("gb"), "moved", builder.tuple()),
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
    define_interface(builder, statements, "uref_m", entry("ut", eval_type(builder)))
    define_object(
        builder,
        statements,
        "uref",
        "union reference",
        builder.record(entry("ut", eval_type(builder)), entry("setter", setter_interface)),
    )
    statements.append(
        builder.implement_interface(
            builder.use("uref"), object_type(builder, "uref_m"), entry("ut", inner_field(builder, "ut"))
        )
    )

    def record_with_context(*fields):
        return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields)

    def has_int(list_, value, label):
        return tm.any_of(builder, list_, label + "_q", builder.equal(builder.use(label + "_q"), value), label)

    def merge_moved():
        """Inside the union binding's merge: `mmoved`, each variant's moved flag over the branches where the variant
        is active (this branch's own when none is), which must agree."""
        return [
            builder.let("mmoved", builder.list_new(bool_type(builder))),
            count_let(builder, "mvi"),
            builder.foreach(
                inner_field(builder, "moved"),
                "mself",
                builder.sequence(
                    builder.let("vi", builder.field(builder.use("mvi"), "v")),
                    builder.let(
                        "mf",
                        builder.record(
                            entry("set", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                            entry("v", builder.use("mself")),
                        ),
                    ),
                    builder.if_only(
                        has_int(inner_field(builder, "active"), builder.use("vi"), "ma_self"),
                        builder.module_builder.set(
                            builder.field(builder.use("mf"), "set"),
                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                        ),
                    ),
                    builder.foreach(
                        builder.use("obs"),
                        "ob",
                        builder.if_only(
                            has_int(
                                builder.call_method(builder.use("ob"), "active", builder.tuple()),
                                builder.use("vi"),
                                "ma_other",
                            ),
                            builder.sequence(
                                builder.let(
                                    "om",
                                    builder.call_method(
                                        builder.call_method(builder.use("ob"), "moved", builder.tuple()),
                                        "get",
                                        builder.use("vi"),
                                    ),
                                ),
                                builder.if_else(
                                    builder.field(builder.use("mf"), "set"),
                                    builder.if_only(
                                        builder.not_(
                                            builder.equal(builder.use("om"), builder.field(builder.use("mf"), "v"))
                                        ),
                                        tm.return_method(
                                            builder,
                                            builder.eresult_error(
                                                binding_interface,
                                                loc(builder),
                                                builder.concatenate(
                                                    builder.string("owned payload "),
                                                    tm.key_string(
                                                        builder,
                                                        builder.call_method(
                                                            shape.field(builder, inner_field(builder, "ut"), "names"),
                                                            "get",
                                                            builder.use("vi"),
                                                        ),
                                                    ),
                                                    builder.string(" of "),
                                                    type_description(builder, inner_field(builder, "ut")),
                                                    builder.string(" moved in some branches but not others"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("mf"), "set"),
                                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                                        ),
                                        builder.module_builder.set(
                                            builder.field(builder.use("mf"), "v"), builder.use("om")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.push(builder.use("mmoved"), builder.field(builder.use("mf"), "v")),
                    builder.increment(builder.field(builder.use("mvi"), "v")),
                ),
            ),
        ]

    statements.append(
        builder.implement_interface(
            builder.use("ubinding"),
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
                                            "uref",
                                            entry("ut", inner_field(builder, "ut")),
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
                        "__rd",
                        root_drop_m(builder, inner_field(builder, "st"), "dropped (union binding)", code_type(builder)),
                    ),
                    *_union_binding_drop_live(
                        builder, shape, lambda name: inner_field(builder, name), code_type(builder)
                    ),
                    builder.return_(_code_list_sequence(builder, builder.use("dcodes"))),
                ),
            ),
            entry(
                "fork",
                _union_binding_new(
                    builder,
                    inner_field(builder, "ut"),
                    tm.fork_inner(builder, binding_interface, inner_field(builder, "pair")),
                    inner_field(builder, "active"),
                    inner_field(builder, "moved"),
                    state_copy(builder, inner_field(builder, "st")),
                    inner_field(builder, "id"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("obs", builder.list_new(tm.lowered_object_type(builder, "ubinding"))),
                    builder.let("opairs", builder.list_new(binding_interface)),
                    builder.let("mact", builder.list_new(int_type(builder))),
                    builder.foreach(
                        inner_field(builder, "active"), "sa", builder.push(builder.use("mact"), builder.use("sa"))
                    ),
                    builder.foreach(
                        argument(builder, "others"),
                        "o",
                        builder.sequence(
                            builder.let("ob", reinterpret(builder, builder.use("o"), "ubinding")),
                            builder.push(builder.use("obs"), builder.use("ob")),
                            builder.push(
                                builder.use("opairs"), builder.call_method(builder.use("ob"), "pair", builder.tuple())
                            ),
                            builder.foreach(
                                builder.call_method(builder.use("ob"), "active", builder.tuple()),
                                "oa",
                                builder.if_only(
                                    builder.not_(has_int(builder.use("mact"), builder.use("oa"), "ct_merged")),
                                    builder.push(builder.use("mact"), builder.use("oa")),
                                ),
                            ),
                        ),
                    ),
                    *merge_moved(),
                    builder.let(
                        "mpair",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_interface,
                                "merge",
                                inner_field(builder, "pair"),
                                record_with_context(entry("others", builder.use("opairs"))),
                            ),
                            binding_interface,
                        ),
                    ),
                    *states_merge(builder, inner_field(builder, "st"), argument(builder, "others"), "ubinding", "mst"),
                    builder.return_(
                        builder.eresult_ok(
                            binding_interface,
                            _union_binding_new(
                                builder,
                                inner_field(builder, "ut"),
                                builder.use("mpair"),
                                builder.use("mact"),
                                builder.use("mmoved"),
                                builder.use("mst"),
                                inner_field(builder, "id"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _bound_ref(builder, shape, statements)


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
    """Statements binding `dcodes`, the drops of a union binding's live payloads (`field(name)` reads the binding's
    fields): for each active variant whose payload drops and was not moved, the payload rebuilt from the slots and
    dropped, under the test of the tag against its variant; errors leave as `ret_t`."""
    tagged_type = field("ut")
    return [
        builder.let("dcodes", builder.list_new(code_type(builder))),
        builder.foreach(
            field("active"),
            "aj",
            builder.if_only(
                and_bool(
                    builder,
                    builder.call_method(shape.field(builder, tagged_type, "drops"), "get", builder.use("aj")),
                    builder.not_(builder.call_method(field("moved"), "get", builder.use("aj"))),
                ),
                builder.sequence(
                    builder.let("dpv", _use(builder, field("pair"), _consumed(builder), return_type)),
                    builder.let(
                        "dpay",
                        payload_of(builder, shape, tagged_type, builder.use("dpv"), builder.use("aj"), return_type),
                    ),
                    builder.let("pdc", unwrap_method(builder, drop_value(builder, builder.use("dpay")), return_type)),
                    builder.let(
                        "pcond",
                        shape.tag_test(
                            builder,
                            component(builder, builder.use("dpv"), builder.int_of(0), return_type),
                            tagged_type,
                            builder.use("aj"),
                            return_type,
                        ),
                    ),
                    builder.let(
                        "pst",
                        unwrap_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.if_only(
                                        graft(builder, builder.use("pcond")),
                                        builder.sequence(
                                            graft(builder, code_value_no_value(builder, builder.use("pdc")))
                                        ),
                                    )
                                ),
                            ),
                            return_type,
                        ),
                    ),
                    builder.push(builder.use("dcodes"), code_value_code(builder, builder.use("pst"))),
                ),
            ),
        ),
    ]


def _refuse_moved(builder, shape, union_binding, return_type, what):
    """Inside a `uref` method: statement leaving with the error (an eresult of `ret_t`) when an active variant of the
    union binding `ub` was moved out; `what` ends the message (the use refused)."""
    tagged_type = inner_field(builder, "ut")
    return builder.foreach(
        builder.call_method(union_binding, "active", builder.tuple()),
        "rmv",
        builder.if_only(
            builder.call_method(
                builder.call_method(union_binding, "moved", builder.tuple()), "get", builder.use("rmv")
            ),
            tm.return_method(
                builder,
                builder.eresult_error(
                    return_type,
                    loc(builder),
                    builder.concatenate(
                        builder.string("the payload of "),
                        tm.key_string(
                            builder,
                            builder.call_method(shape.field(builder, tagged_type, "names"), "get", builder.use("rmv")),
                        ),
                        builder.string(" was moved out of this "),
                        type_description(builder, tagged_type),
                        builder.string(what),
                    ),
                ),
            ),
        ),
    )


def _union_reference_take(builder, shape, return_type):
    """Inside a `uref` method: statements binding `ub` and `uv`, the union value the reference loads whole (a
    mutable use of the binding, refused when an active variant was moved out): the tuple read from the storage
    binding and viewed as the union; every variant whose payload drops is marked moved (the binding holds nothing
    to drop after)."""
    tagged_type = inner_field(builder, "ut")
    return [
        *_union_binding_get(builder, return_type),
        _union_binding_use(builder, builder.use("ub"), bk(builder, True), return_type),
        _refuse_moved(builder, shape, builder.use("ub"), return_type, ": the union can't be taken whole"),
        builder.let(
            "tpv",
            _use(
                builder,
                builder.call_method(builder.use("ub"), "pair", builder.tuple()),
                _union_setter(builder),
                return_type,
            ),
        ),
        builder.let(
            "__mk",
            _union_binding_mark(
                builder,
                lambda current_binding: builder.call_method(current_binding, "active", builder.tuple()),
                lambda current_binding: _per_variant(
                    builder,
                    shape,
                    tagged_type,
                    lambda i: builder.call_method(shape.field(builder, tagged_type, "drops"), "get", i),
                    "mall",
                ),
                True,
            ),
        ),
        builder.let("uv", retag_values(builder, builder.use("tpv"), tagged_type)),
    ]


def bound_type(builder, shape, statements):
    """The union type's `bind`, `initial_bind` and drop when a payload drops (its dispatch routes them here only
    then): the tuple's plain binding, taken over as the union binding (a parameter's emits no code: it is a view of
    the slots plus the tracker state); a dropped value is bound and its binding dropped."""
    bind_result_type = builder.module_builder.types_bind_result()

    def pair_bind(code_value, return_type):
        return unwrap_method(
            builder,
            interface_call(
                builder,
                builder.module_builder.eval_aspect_bind(),
                "bind",
                builder.field(
                    aspect_lookup(
                        builder, xx(builder), shape.pair_in(builder), builder.module_builder.eval_aspect_bind()
                    ),
                    "value",
                ),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("cv", retag_values(builder, code_value, shape.pair_in(builder))),
                ),
            ),
            return_type,
        )

    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    builder.let("ubr", pair_bind(argument(builder, "cv"), bind_result_type)),
                    builder.return_(_bound_of(builder, shape, outer(builder), builder.use("ubr"), bind_result_type)),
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
                        "uib",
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
                        "ibr",
                        builder.record(
                            entry("code", code_none(builder, loc(builder))), entry("binding", builder.use("uib"))
                        ),
                    ),
                    builder.let(
                        "ibound",
                        unwrap_method(
                            builder,
                            _bound_of(builder, shape, outer(builder), builder.use("ibr"), bind_result_type),
                            _binding_interface(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(_binding_interface(builder), builder.field(builder.use("ibound"), "binding"))
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.use("drop_i"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let("dbr", pair_bind(argument(builder, "cv"), code_type(builder))),
                    builder.let(
                        "dub",
                        unwrap_method(
                            builder,
                            _bound_of(builder, shape, outer(builder), builder.use("dbr"), bind_result_type),
                            code_type(builder),
                        ),
                    ),
                    builder.let(
                        "ddc",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                _binding_interface(builder),
                                "drop",
                                builder.field(builder.use("dub"), "binding"),
                                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.return_(
                        code_sequence(builder, builder.field(builder.use("dub"), "code"), builder.use("ddc"))
                    ),
                ),
            ),
        )
    )


def raw_set_implementation(builder, shape, statements):
    """The union type's assignment (its dispatch routes `set` here when a payload drops): a place of the union type
    itself is a raw place (a bound union is assigned through its reference, `uref`; an element in its container's
    storage through its view; a mutable borrow's place through the borrow): refused (`raw_place_refused`)."""
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.module_builder.eval_aspect_set(),
            entry("set", tm.raw_place_refused(builder, outer(builder))),
        )
    )


def element_implementation(builder, shape, statements):
    """values.atz's element aspect of the union type (its dispatch routes it here when a payload drops): used in
    its container's storage, the element is its view (elem-view.atz: `match` on it borrows the payload in place); put,
    the value (cast to the union: a binding's use moves) is put as its tuple; taken, the place is read as the union
    value."""
    statements.append(
        builder.implement_interface(
            builder.use(shape.object_name),
            builder.use("elem_i"),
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
                        "uv",
                        unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                            builder.module_builder.types_code_value(),
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "elem_put_fn")),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry(
                                    "place", retag_values(builder, argument(builder, "place"), shape.pair_in(builder))
                                ),
                                entry("cv", retag_values(builder, builder.use("uv"), shape.pair_in(builder))),
                            ),
                        )
                    ),
                ),
            ),
            entry("take", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
        )
    )


def _bound_ref(builder, shape, statements):
    """The `uref` type's aspects (see `bound`)."""
    bind_result_type = builder.module_builder.types_bind_result()
    tagged_type = inner_field(builder, "ut")
    union_binding = builder.use("ub")
    self_type(
        builder,
        statements,
        "uref",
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
                    lower_use(builder, "uref_m_id"),
                ]
            ],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        tm.cast_from_panic(builder),
        # taken as the union itself (a parameter, a return, a store): loaded whole; as a borrow type over what the
        # union reads as (its tuple: lifetimes' `owner_m`): borrowed in place
        or_bool(
            builder,
            is_equal(builder, xx(builder), tagged_type, argument(builder, "dest_type")),
            is_lb_over(builder, tagged_type, argument(builder, "dest_type")),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), tagged_type, argument(builder, "dest_type")),
                builder.sequence(
                    *_union_reference_take(builder, shape, code_value_type(builder)),
                    tm.return_method(builder, ok_code_value(builder, builder.use("uv"))),
                ),
            ),
            builder.let("bk", lb_acc(builder, argument(builder, "dest_type"), "kind")),
            *_union_binding_get(builder, code_value_type(builder)),
            _union_binding_use(builder, union_binding, builder.use("bk"), code_value_type(builder)),
            _refuse_moved(builder, shape, union_binding, code_value_type(builder), " (by a match): nothing to borrow"),
            builder.let(
                "uv",
                retag_values(
                    builder,
                    _use(
                        builder,
                        builder.call_method(union_binding, "pair", builder.tuple()),
                        _union_setter(builder),
                        code_value_type(builder),
                    ),
                    tagged_type,
                ),
            ),
            builder.let("du", lb_acc(builder, argument(builder, "dest_type"), "under")),
            # the borrow is the address of the union's place (read as the borrow's under: itself, what it reads as,
            # or a type it converts to)
            builder.let(
                "uc",
                unwrap_method(
                    builder,
                    ref_make_er(
                        builder,
                        builder.use("du"),
                        builder.if_else(
                            or_bool(
                                builder,
                                is_equal(builder, xx(builder), tagged_type, builder.use("du")),
                                is_owner_over(builder, tagged_type, builder.use("du")),
                            ),
                            retag_values(builder, builder.use("uv"), builder.use("du")),
                            unwrap_method(
                                builder,
                                cast_value(builder, xx(builder), loc(builder), builder.use("du"), builder.use("uv")),
                                code_value_type(builder),
                            ),
                        ),
                        builder.use("bk"),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "blt",
                lb(
                    builder,
                    builder.use("bk"),
                    builder.use("du"),
                    lb_acc(builder, argument(builder, "dest_type"), "owned"),
                    builder.boolean(True),
                    _union_binding_origin(builder, union_binding, inner_field(builder, "setter")),
                    empty_path(builder),
                    cast_held(
                        builder,
                        builder.use("bk"),
                        rref(
                            builder,
                            builder.call_method(union_binding, "id", builder.tuple()),
                            inner_field(builder, "setter"),
                        ),
                        empty_path(builder),
                        code_value_type(builder),
                    ),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, builder.use("uc"), builder.use("blt")))),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "uref_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        tagged_type,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "uref_m", "ut"),
                    ),
                )
            ),
        ),
    )
    # `move()`: the union taken whole as itself (the cast a parameter, a return or a store makes: the binding ends
    # moved), wherever the reference was reached (a binding, or a field of a record)
    tm.define_object(
        builder,
        statements,
        "umove",
        "union move",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    tm.call_object(
        builder,
        statements,
        "umove",
        "union move",
        body(
            builder,
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    aspect_call(builder, xx(builder), inner_field(builder, "ref"), "uref_m", "ut"),
                    inner_field(builder, "self"),
                )
            ),
        ),
    )
    _union_drop(builder, shape, statements)
    # fields: `.move()` and `.drop()` (the ones the reference answers: a union has no fields)
    statements.append(
        builder.implement_interface(
            builder.use("uref"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.if_only(
                        tm.key_equals(builder, argument(builder, "key"), "move"),
                        tm.return_method(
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
                                            "umove",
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
                                        "udrop",
                                        entry("ut", tagged_type),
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
            builder.use("uref"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    *_union_reference_take(builder, shape, bind_result_type),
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
                                entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use("uv"))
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
            builder.use("uref"),
            builder.use("drop_i"),
            entry("drop", builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
        )
    )
    # assigned: the new value binds, then the old one's live payload drops (refused while borrowed), and the
    # binding is the new one, the same root
    statements.append(
        builder.implement_interface(
            builder.use("uref"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "nbr",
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
                        "__rd",
                        root_drop_m(
                            builder,
                            builder.call_method(union_binding, "st", builder.tuple()),
                            "reassigned",
                            code_value_type(builder),
                        ),
                    ),
                    *_union_binding_drop_live(
                        builder,
                        shape,
                        lambda name: builder.call_method(union_binding, name, builder.tuple()),
                        code_value_type(builder),
                    ),
                    builder.let(
                        "odc",
                        unwrap_method(
                            builder, _code_list_sequence(builder, builder.use("dcodes")), code_value_type(builder)
                        ),
                    ),
                    # the new value's tuple, read from its temporary binding, is stored into the binding's own
                    # storage (through the tuple's `set`): the storage stays the binding's, so branches that assign
                    # it and branches that don't merge one storage
                    builder.let("nb", reinterpret(builder, builder.field(builder.use("nbr"), "binding"), "ubinding")),
                    builder.let(
                        "ntup",
                        _use(
                            builder,
                            builder.call_method(builder.use("nb"), "pair", builder.tuple()),
                            _consumed(builder),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "stgt",
                        _use(
                            builder,
                            builder.call_method(union_binding, "pair", builder.tuple()),
                            _union_setter(builder),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "sr",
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
                                        shape.field(builder, tagged_type, "pt"),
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
                                            code_value_value(builder, builder.use("stgt")),
                                        ),
                                    ),
                                    entry(
                                        "value",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("ntup")),
                                        ),
                                    ),
                                ),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    # the binding holds the new value: every variant may be active, none moved
                    builder.let(
                        "__mk",
                        _union_binding_mark(
                            builder,
                            lambda current_binding: _active_all(builder, shape, tagged_type),
                            lambda current_binding: _per_variant(
                                builder,
                                shape,
                                tagged_type,
                                lambda i: builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                                "mn",
                            ),
                            True,
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_no_value(
                                builder,
                                _codes(
                                    builder,
                                    builder.field(builder.use("nbr"), "code"),
                                    code_value_code(builder, builder.use("ntup")),
                                    code_value_code(builder, builder.use("stgt")),
                                    builder.use("odc"),
                                    code_value_code(builder, builder.use("sr")),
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
            builder.use("uref"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                variants(
                    builder,
                    shape.field_bare(builder, tagged_type, "names"),
                    shape.field_bare(builder, tagged_type, "elems"),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    *_union_binding_get(builder, code_value_type(builder)),
                    _union_binding_use(builder, union_binding, bk(builder, False), code_value_type(builder)),
                    builder.let(
                        "tpv",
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
                                component(builder, builder.use("tpv"), builder.int_of(0), code_value_type(builder)),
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
                    *_union_binding_get(builder, code_value_type(builder)),
                    builder.let("xv", argument(builder, "variant_index")),
                    builder.let(
                        "xd", builder.call_method(shape.field(builder, tagged_type, "drops"), "get", builder.use("xv"))
                    ),
                    _union_binding_use(
                        builder,
                        union_binding,
                        builder.if_else(builder.use("xd"), bk(builder, True), bk(builder, False)),
                        code_value_type(builder),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.use("xd"),
                            builder.call_method(
                                builder.call_method(union_binding, "moved", builder.tuple()), "get", builder.use("xv")
                            ),
                        ),
                        tm.return_method(
                            builder,
                            builder.eresult_error(
                                code_value_type(builder),
                                loc(builder),
                                builder.concatenate(
                                    builder.string("owned payload "),
                                    tm.key_string(
                                        builder,
                                        builder.call_method(
                                            shape.field(builder, tagged_type, "names"), "get", builder.use("xv")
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
                        "__mk",
                        builder.if_else(
                            builder.use("xd"),
                            _union_binding_mark(
                                builder,
                                lambda current_binding: builder.list_new(int_type(builder), builder.use("xv")),
                                lambda current_binding: _per_variant(
                                    builder,
                                    shape,
                                    tagged_type,
                                    lambda i: or_bool(
                                        builder,
                                        builder.equal(i, builder.use("xv")),
                                        builder.call_method(
                                            builder.call_method(current_binding, "moved", builder.tuple()), "get", i
                                        ),
                                    ),
                                    "mx",
                                ),
                                True,
                            ),
                            _union_binding_mark(
                                builder,
                                lambda current_binding: builder.list_new(int_type(builder), builder.use("xv")),
                                lambda current_binding: builder.call_method(current_binding, "moved", builder.tuple()),
                                False,
                            ),
                        ),
                    ),
                    builder.let(
                        "xpv",
                        _use(
                            builder,
                            builder.call_method(union_binding, "pair", builder.tuple()),
                            _union_setter(builder),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            payload_of(
                                builder,
                                shape,
                                tagged_type,
                                builder.use("xpv"),
                                builder.use("xv"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _union_drop(builder, shape, statements):
    """`udrop{ut, setter}`, the `.drop()` of a reference to a union binding (the owned binding's `odrop`): called, it
    drops the binding's live payloads now, as its scope's end would (each active variant whose payload drops and was
    not moved, read from its parts and dropped under the test of the tag), and marks every variant whose payload
    drops moved; refused while the binding is borrowed. It yields no value."""
    define_object(
        builder,
        statements,
        "udrop",
        "union drop",
        builder.record(entry("ut", eval_type(builder)), entry("setter", _setter_interface(builder))),
    )
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        statements,
        "udrop",
        builder.string("union drop"),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )
    union_binding = builder.use("ub")
    statements.append(
        builder.implement_interface(
            builder.use("udrop"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    *_union_binding_get(builder, code_value_type(builder)),
                    builder.let(
                        "__rd",
                        root_drop_m(
                            builder,
                            builder.call_method(union_binding, "st", builder.tuple()),
                            "dropped",
                            code_value_type(builder),
                        ),
                    ),
                    *_union_binding_drop_live(
                        builder,
                        shape,
                        lambda name: builder.call_method(union_binding, name, builder.tuple()),
                        code_value_type(builder),
                    ),
                    builder.let(
                        "ddc",
                        unwrap_method(
                            builder, _code_list_sequence(builder, builder.use("dcodes")), code_value_type(builder)
                        ),
                    ),
                    builder.let(
                        "__mk",
                        _union_binding_mark(
                            builder,
                            lambda current_binding: builder.call_method(current_binding, "active", builder.tuple()),
                            lambda current_binding: _per_variant(
                                builder,
                                shape,
                                inner_field(builder, "ut"),
                                lambda i: builder.call_method(
                                    shape.field(builder, inner_field(builder, "ut"), "drops"), "get", i
                                ),
                                "mall",
                            ),
                            True,
                        ),
                    ),
                    builder.return_(ok_code_value(builder, code_value_no_value(builder, builder.use("ddc")))),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def variants(builder, names, elements):
    """The `aspect_union` variants of a union type (its `names` and payload `elems`): one per name with its
    payload type."""
    return builder.sequence(
        builder.let("vs", builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant"))),
        builder.let("vi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            names,
            "n",
            builder.sequence(
                builder.push(
                    builder.use("vs"),
                    builder.call(
                        builder.eval_builtin("aspect_union_variant"),
                        builder.record(
                            entry("key", builder.use("n")),
                            entry("type", builder.call_method(elements, "get", builder.field(builder.use("vi"), "v"))),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("vi"), "v")),
            ),
        ),
        builder.return_(builder.use("vs")),
    )
