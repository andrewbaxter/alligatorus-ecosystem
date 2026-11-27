"""union_llvm.atz: a tagged union, a value that is one of a fixed set of named variants each with a payload.

`union.declare(("idle", "painting", ...))` yields `{raw}`, the union's view type over variant keys (a tuple of constant
keys: strings, integers, booleans, uniques, or records of those), usable at once as a field or payload type behind a
pointer or an owned handle; `union.implement({union: raw, payloads: {idle: unit, painting: paint_t, ...}})` gives it its
payloads (a map from each name to its type; the target's unit for a variant without one) and yields `{type, ref, mut,
make}`: the types and `make`, a map from each name to its constructor, `make.get("painting")(v)` the value of that
variant over `v` (a function value, as option.atz's `some`). Both take the function at the caller's compile time for
constant arguments and its host-dynamic twin for types made dynamically, as every library factory.

A union is a tag and its variants' storage: the target's tuple `(i32, s1, ..., sn)` viewed as its own type (`raw`). The
first component is the tag (the variant's index in the declared order); the rest are the union's parts, derived from the
payload types alone through the target's value aspects. A unit payload has no storage. The union is laid out as C and
Rust lay out a tagged union: one part, the storage (the target's `union_storage`, sized and aligned for the largest
payload), holds the active variant's payload whole at its start, as a value of its own type (`union_store`), so a
payload (a record, a tuple, a nested union) is a place of its own layout inside a union that is one and borrows in place
(`union_view`). A constructor writes the active variant's payload into the storage (zero for a unit variant); the value
binds, is assigned, passed and returned exactly like that tuple, but exposes no components. It is read with `match`: the
type implements `eval.aspect_union` (one variant per name with its payload, the unit for a variant without one), whose
`test` compares the tag and whose `extract` reads the payload from the storage's view. The type's values.atz aspects
(size, zero, ...) are the tuple's. A payload that reaches a union still being implemented (itself, or another declared
one, through records and tuples) would make it infinite: `implemented` refuses it; such a payload sits behind a pointer
or an owned handle.

A payload type with a destructor (destructor.atz) makes the union drop; `type` is the view itself either way (the union
is an owner over its tuple, `ref` and `mut` destructor's borrow types of it). The storage stays the plain tuple; the
ownership is tracked by the bound union's binding (`tagged.py`): it keeps, per variant, whether the payload was moved
out, and is a root in the borrow tracker. The constructors take ownership of the payload
(`make.get("painting")(v.move())`), dropping an unmatched union destroys the active payload (read from its parts) when
it has a destructor, and `match` moves the payload out of a union it consumes (a temporary, or a bound union: the case
gets the payload as an owned value and the variant is marked moved; a binding's `.move()`); matched in place (a union
borrowed, or one held in a record or a container), it hands the payload out as a borrow of it there at the place's
access (shared or mutable, tied to the place's root by lifetimes.atz: a payload whose parts drop is bound as that
borrow, never moved out), leaving the union as it is."""

from .. import target_builder
from ..core import elem_view, values
from ..source_builder import entry
from ..memory import destructor, lifetimes
from ..memory.borrows import bind_exports
from ..memory.destructor import floor_none, levels_implementation, refuse_borrow_part
from ..target_builder import (
    bind_value_aspects,
    drop_aspect,
    TargetLlvm,
    argument,
    aspect_call,
    and_bool,
    aspect_interface,
    interface_call_no_argument,
    body,
    bool_type,
    callable_type,
    cast_value,
    code_sequence,
    const_argument,
    const_eval_in,
    const_function,
    const_result,
    count_let,
    count_loop,
    code_value_of,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    error_code_value,
    fail_return,
    function_definition,
    function_implementation,
    fresh_unique,
    graft,
    has_aspect,
    has_aspect_type,
    host_call_record,
    inner_field,
    int_type,
    is_equal,
    loc,
    aspect_lookup,
    lower_wrapper,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    or_bool,
    outer,
    owner_result,
    return_method,
    retag_values,
    self_type,
    object_type,
    eval_type,
    type_description,
    unique_type,
    unwrap_code_value_method,
    unwrap_method,
    view_result,
    wrapper_data,
    xx,
    xx_type,
)
from . import tagged

FILE = "union_llvm.atz"

TARGET = "union"

# What a union type carries: its identity, the variant names, their payload types, each variant's parts (`pooled`:
# the storage's part index; none for a unit payload), the type of every part (the tuple's
# components after the tag), whether each payload has a destructor, i32 (the tag), the target's unit, the tuple type
# the union is a view of, the level floor of the payloads, and whether the payloads are given (`implemented`).
BASE_TYPES = [
    ("id", unique_type),
    ("names", lambda builder: builder.list_type(builder.module_builder.types_constkey())),
    ("elements", lambda builder: builder.list_type(eval_type(builder))),
    (
        "pooled",
        lambda builder: builder.list_type(
            builder.call(builder.module_builder.types_option(), builder.list_type(int_type(builder)))
        ),
    ),
    ("parts", lambda builder: builder.list_type(eval_type(builder))),
    ("drops", lambda builder: builder.list_type(bool_type(builder))),
    ("i32", eval_type),
    ("unit", eval_type),
    ("pair_type", eval_type),
    ("implemented", bool_type),
]
BASE = [name for name, _ in BASE_TYPES] + ["floor"]
# What `implemented` sets.
PAYLOAD_FIELDS = ["elements", "pooled", "parts", "drops", "pair_type", "floor"]


def _valued(builder, label, *statements):
    """A valued block `label` over `statements`, which leave it with `_leave`."""
    return builder.module_builder.labeled(label, builder.sequence(*statements))


def _leave(builder, label, value):
    return builder.module_builder.return_to(label, value)


def _staged(builder, expr, fail):
    """The code value of `expr` staged in, its errors leaving by `fail` (a `Fail`)."""
    return target_builder.unwrap_or(
        builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)), fail
    )


def _codes(builder, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_method(builder, code_sequence(builder, *codes), builder.module_builder.types_code_value())


def _union_type_field(builder, field):
    """Inside a constructor method: the union type's field `field` (through its interface)."""
    return _union_info(builder, inner_field(builder, "union_type"), field)


def _pair_of(builder):
    """Inside a union type method: the tuple the union is a view of (its method `viewed_pair`)."""
    return builder.call_method(outer(builder), "viewed_pair", builder.tuple())


def _union_info(builder, union_type, field):
    """The field `field` of the union type `union_type` (through its interface, `union_type_of`)."""
    return target_builder.lowered_interface_call_no_argument(
        builder,
        "union_type_interface",
        field,
        builder.call(
            builder.lower(builder.use("union_type_of")),
            builder.record(entry("xx", xx(builder)), entry("type", union_type)),
        ),
    )


def _type_functions(builder, statements):
    """The module's host functions over a union type's fields: `union_any_drops({drops})`, whether a payload drops, and
    `union_type_of({xx, type})`, a union type's interface."""
    target_builder.function_definition(
        builder,
        statements,
        "union",
        "union_type_of",
        builder.record(entry("xx", xx_type(builder)), entry("type", eval_type(builder))),
        object_type(builder, "union_type_interface"),
    )
    function_implementation(
        builder,
        statements,
        "union_type_of",
        body(
            builder,
            builder.return_(
                target_builder.aspect_of(builder, xx(builder), argument(builder, "type"), "union_type_interface")
            ),
        ),
    )
    target_builder.function_definition(
        builder,
        statements,
        "union",
        "union_any_drops",
        builder.record(entry("drops", builder.list_type(bool_type(builder)))),
        bool_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "union_any_drops",
        body(
            builder,
            builder.return_(
                target_builder.any_of(
                    builder, argument(builder, "drops"), "__drops_item", builder.use("__drops_item"), "any_drops"
                )
            ),
        ),
    )


def _as_pair(builder, code_value):
    """The union value `code_value` viewed as its tuple."""
    return retag_values(builder, code_value, _pair_of(builder))


def _objects(builder, statements):
    shape = _shape()
    base_fields = [entry(field_name, field_type(builder)) for field_name, field_type in BASE_TYPES] + [
        entry("floor", builder.field(builder.use("destructor"), "floor_type"))
    ]
    define_interface(builder, statements, "union_type_interface", *base_fields)
    define_object(builder, statements, "union_type", "union type", builder.record(*base_fields))
    _type_functions(builder, statements)
    # `joined_names`: the variant names, joined by `|` (for messages)
    target_builder.method(
        builder,
        statements,
        "union_type",
        "joined_names",
        builder.tuple(),
        target_builder.string_type(builder),
        body(builder, builder.return_(target_builder.keys_joined(builder, inner_field(builder, "names"), "|"))),
    )
    # `viewed_pair`: the tuple the union is a view of; a union without its payloads yet has none
    target_builder.method(
        builder,
        statements,
        "union_type",
        "viewed_pair",
        builder.tuple(),
        eval_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(inner_field(builder, "implemented")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("union: "),
                        builder.call_method(outer(builder), "joined_names", builder.tuple()),
                        builder.string(" is declared but its payloads are not given"),
                    )
                ),
            ),
            builder.return_(inner_field(builder, "pair_type")),
        ),
    )
    _tag_test_function(builder, statements)
    define_empty_binding(builder, statements, "union_constructor_binding", "union constructor binding")
    tagged.bound(builder, shape, statements)

    # ---- the constructors, one callable object type `union_constructor` (the union type, the variant's index, the
    # result type): `make.get("painting")(v)` is the tuple with the tag and `v` in its component, zeros elsewhere,
    # viewed as the union ----
    def cell(expr):
        return builder.stage(expr)

    callable_type(
        builder,
        statements,
        "union_constructor",
        builder.concatenate(
            builder.string("union constructor "), type_description(builder, inner_field(builder, "union_type"))
        ),
        [
            entry("union_type", eval_type(builder)),
            entry("index", int_type(builder)),
            entry("result_type", eval_type(builder)),
        ],
        lambda other: and_bool(
            builder,
            builder.equal(
                inner_field(builder, "index"),
                aspect_call(builder, xx(builder), other, "union_constructor_interface", "index"),
            ),
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "union_type"),
                aspect_call(builder, xx(builder), other, "union_constructor_interface", "union_type"),
            ),
        ),
        "union_constructor_binding",
        [
            builder.let("cells", builder.list_new(builder.module_builder.types_expr())),
            builder.push(
                builder.use("cells"),
                cell(
                    builder.module_builder.as_(
                        builder.lower(inner_field(builder, "index")), builder.lower(_union_type_field(builder, "i32"))
                    )
                ),
            ),
            # the payload, converted (an owned one taken over); a unit variant takes `()`
            builder.let(
                "payload",
                builder.match_of(
                    builder.call_method(_union_type_field(builder, "pooled"), "get", inner_field(builder, "index")),
                    "__pooled",
                    None,
                    entry("none", builder.option_none(code_value_type(builder))),
                    entry(
                        "some",
                        _valued(
                            builder,
                            "__payload",
                            builder.let(
                                "converted",
                                unwrap_code_value_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.call_method(
                                            _union_type_field(builder, "elements"), "get", inner_field(builder, "index")
                                        ),
                                        argument(builder, "argument"),
                                    ),
                                ),
                            ),
                            # the union takes the converted payload whole (what the conversion made it hold ends)
                            *target_builder.taken_whole(
                                builder,
                                builder.use("converted"),
                                lambda errors: target_builder.return_method(
                                    builder, builder.eresult_errors(target_builder.code_value_type(builder), errors)
                                ),
                            ),
                            _leave(
                                builder,
                                "__payload",
                                builder.option_some(code_value_type(builder), builder.use("converted")),
                            ),
                        ),
                    ),
                ),
            ),
            *_constructor_stored(builder, cell),
        ],
    )

    # ---- the union type: the tuple's aspects, except that it has no components and matches as a union ----
    statements.append(
        builder.implement_interface(
            builder.use("union_type"),
            object_type(builder, "union_type_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name in BASE],
        )
    )
    levels_implementation(builder, statements, "union_type")
    statements.append(
        builder.implement_interface(
            builder.use("union_type"),
            builder.field(builder.use("destructor"), "owner_interface"),
            entry("under", _pair_of(builder)),
        )
    )
    tagged.bound_type(builder, shape, statements)
    tagged.element_implementation(builder, shape, statements)
    tagged.raw_set_implementation(builder, shape, statements)
    # `implemented` gives a declared union its payloads, once.
    statements.append(
        builder.method_implementation(
            builder.use("union_type"),
            "set_payloads",
            builder.record(
                *[
                    entry(field_name, field_type(builder))
                    for field_name, field_type in BASE_TYPES
                    if field_name in PAYLOAD_FIELDS
                ],
                entry("floor", builder.field(builder.use("destructor"), "floor_type")),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "implemented"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("union: "),
                                builder.call_method(outer(builder), "joined_names", builder.tuple()),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    *[
                        builder.module_builder.set(inner_field(builder, field_name), argument(builder, field_name))
                        for field_name in PAYLOAD_FIELDS
                    ],
                    builder.module_builder.set(
                        inner_field(builder, "implemented"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                )
            ),
        )
    )
    self_type(
        builder,
        statements,
        "union_type",
        builder.concatenate(
            builder.string("union("),
            builder.call_method(outer(builder), "joined_names", builder.tuple()),
            builder.string(")"),
        ),
        tagged.type_dispatch(
            builder,
            lower_use(builder, "union_type_interface_id"),
            lambda: _any_drops(builder),
            lambda: _pair_of(builder),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    is_equal(builder, xx(builder), _pair_of(builder), argument(builder, "source_type")),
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
                builder.not_(
                    is_equal(
                        builder, xx(builder), _pair_of(builder), code_value_value_type(builder, argument(builder, "cv"))
                    )
                ),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "union: only the union's tuple can become a union"),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, argument(builder, "cv"), outer(builder)))),
        ),
        no_cast_to(builder),
        body(builder, builder.return_(error_code_value(builder, loc(builder), "union: a union converts to nothing"))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "union_type_interface"),
                    builder.equal(
                        inner_field(builder, "id"),
                        _union_info(builder, argument(builder, "other"), "id"),
                    ),
                )
            ),
        ),
    )
    # `match`: variant `i` holds when the tag is `i`; its payload is rebuilt from its leaves' slots (the unit for a
    # variant without a payload). A union value (a temporary: a bound one whose payloads drop is matched through its
    # binding's reference) gives its payload up: the case takes it.
    statements.append(
        builder.implement_interface(
            builder.use("union_type"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants", tagged.variants(builder, inner_field(builder, "names"), inner_field(builder, "elements"))
            ),
            entry(
                "test",
                body(
                    builder,
                    builder.let("pair", _as_pair(builder, argument(builder, "base"))),
                    builder.let(
                        "pair_tag",
                        tagged.component(builder, builder.use("pair"), builder.int_of(0), code_value_type(builder)),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            shape.tag_test(
                                builder,
                                builder.use("pair_tag"),
                                outer(builder),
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
                    builder.let("pair", _as_pair(builder, argument(builder, "base"))),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            tagged.payload_of(
                                builder,
                                outer(builder),
                                builder.use("pair"),
                                argument(builder, "variant_index"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _constructor_tuple(builder):
    """Constructor statements over `cells` (the tag's and the parts' staged code values): binds `pair_value`, the tuple
    of them as the union's tuple type."""
    return [
        builder.let(
            "tuple_value",
            unwrap_code_value_method(
                builder,
                builder.call(
                    builder.eval_builtin("const_eval"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "staged",
                            builder.call(
                                builder.eval_builtin("expr_tuple"),
                                builder.record(entry("loc", loc(builder)), entry("elements", builder.use("cells"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "pair_value",
            unwrap_code_value_method(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    _union_type_field(builder, "pair_type"),
                    builder.use("tuple_value"),
                ),
            ),
        ),
    ]


def _constructor_stored(builder, cell):
    """Constructor statements past the payload `payload`: the payload in the storage, then the result."""
    return [
        # the payload in the storage (the one part, laid out for the largest payload), the storage's zero for a unit
        # variant; its code before the tuple's
        builder.let(
            "stored_payload",
            builder.if_else(
                builder.module_builder.operator_gt(
                    builder.field(_union_type_field(builder, "parts"), "len"), builder.int_of(0)
                ),
                builder.option_some(
                    code_value_type(builder),
                    unwrap_code_value_method(
                        builder,
                        tagged.storage_store(
                            builder,
                            builder.call_method(_union_type_field(builder, "parts"), "get", builder.int_of(0)),
                            builder.use("payload"),
                        ),
                    ),
                ),
                builder.option_none(code_value_type(builder)),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("stored_payload"), "is_some"),
            builder.sequence(
                builder.let(
                    "stored_value",
                    code_value_of(
                        builder,
                        target_builder.code_none(builder, loc(builder)),
                        code_value_value(builder, builder.field(builder.use("stored_payload"), "value")),
                    ),
                ),
                builder.push(builder.use("cells"), cell(graft(builder, builder.use("stored_value")))),
            ),
        ),
        *_constructor_tuple(builder),
        # a unit variant's call keeps its argument's code (`()` has none; a sequence of statements would)
        view_result(
            builder,
            code_value_of(
                builder,
                _codes(
                    builder,
                    builder.if_else(
                        builder.field(builder.use("payload"), "is_some"),
                        target_builder.code_none(builder, loc(builder)),
                        code_value_code(builder, argument(builder, "argument")),
                    ),
                    builder.if_else(
                        builder.field(builder.use("stored_payload"), "is_some"),
                        code_value_code(builder, builder.field(builder.use("stored_payload"), "value")),
                        target_builder.code_none(builder, loc(builder)),
                    ),
                    code_value_code(builder, builder.use("pair_value")),
                ),
                code_value_value(builder, builder.use("pair_value")),
            ),
            inner_field(builder, "result_type"),
        ),
    ]


def _reaches_unimplemented(builder, statements):
    """`host_reaches_unimplemented{xx, type}`: whether `type` is, or holds as a record field or tuple element, a union
    without its payloads yet (one being implemented: a payload of it would make the union infinite).
    """
    function_definition(
        builder,
        statements,
        TARGET,
        "host_reaches_unimplemented",
        builder.record(entry("xx", xx_type(builder)), entry("type", eval_type(builder))),
        bool_type(builder),
    )
    record_interface = aspect_interface(builder, "record")

    def part_reaches(types_expr):
        return builder.foreach(
            types_expr,
            "__part_type",
            builder.if_only(
                host_call_record(
                    builder,
                    "host_reaches_unimplemented",
                    entry("xx", argument(builder, "xx")),
                    entry("type", builder.use("__part_type")),
                ),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
        )

    function_implementation(
        builder,
        statements,
        "host_reaches_unimplemented",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, argument(builder, "xx"), argument(builder, "type"), "union_type_interface"),
                return_method(
                    builder,
                    builder.not_(
                        aspect_call(
                            builder,
                            argument(builder, "xx"),
                            argument(builder, "type"),
                            "union_type_interface",
                            "implemented",
                        )
                    ),
                ),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, argument(builder, "xx"), argument(builder, "type"), record_interface),
            ),
            builder.if_only(
                builder.field(builder.use("record_aspect"), "is_some"),
                builder.sequence(
                    builder.let("field_types", builder.list_new(eval_type(builder))),
                    builder.foreach(
                        interface_call_no_argument(
                            builder,
                            record_interface,
                            "field_types",
                            builder.field(builder.use("record_aspect"), "value"),
                        ),
                        "__field_entry",
                        builder.push(builder.use("field_types"), builder.field(builder.use("__field_entry"), "value")),
                    ),
                    part_reaches(builder.use("field_types")),
                ),
            ),
            builder.return_(builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
        ),
    )


def _implementation_parts(builder, fail):
    """Host statements of `union.implement` over `__argument` (`{union, payloads}`): the payloads in the declared order,
    the tuple type, the destroy dependency, the owned type and the constructors; binds `result_type`, `reference_type`,
    `mutable_type`, `view_type` and `make`. Past the union's own check, every error (implemented twice, the payload
    count, each variant's payload) is gathered in `implement_errors` and they leave by `fail` together."""
    # an independent check: its error is gathered and the checks go on
    check_fail = target_builder.fail_collect(builder, "implement_errors", builder.sequence())
    # a variant's checks: its first error is gathered and the variant left
    variant_fail = target_builder.fail_collect(
        builder, "implement_errors", builder.module_builder.return_label("implement_payload")
    )
    return [
        builder.let("view_type", builder.field(builder.use("__argument"), "union")),
        builder.let("payloads", builder.field(builder.use("__argument"), "payloads")),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("view_type"), "union_type_interface")),
            fail(
                builder.concatenate(
                    builder.string("union.implement: union must be a declared union, not "),
                    type_description(builder, builder.use("view_type")),
                )
            ),
        ),
        builder.let("names", _union_info(builder, builder.use("view_type"), "names")),
        target_builder.gather_let(builder, "implement_errors"),
        builder.if_only(
            _union_info(builder, builder.use("view_type"), "implemented"),
            check_fail(
                builder.concatenate(
                    builder.string("union.implement: "),
                    type_description(builder, builder.use("view_type")),
                    builder.string(" is implemented twice"),
                )
            ),
        ),
        count_let(builder, "name_count"),
        count_loop(builder, "name_count", builder.use("names")),
        count_let(builder, "payload_count"),
        count_loop(builder, "payload_count", builder.use("payloads")),
        builder.if_only(
            builder.not_(
                builder.equal(
                    builder.field(builder.use("name_count"), "value"),
                    builder.field(builder.use("payload_count"), "value"),
                )
            ),
            check_fail(
                builder.concatenate(
                    builder.string("union.implement: the payloads must name exactly the variants of "),
                    type_description(builder, builder.use("view_type")),
                )
            ),
        ),
        builder.let("i32", builder.lower(builder.use("i32"))),
        builder.let("unit", builder.lower(builder.use("unit"))),
        builder.let("elements", builder.list_new(eval_type(builder))),
        builder.let("drops", builder.list_new(bool_type(builder))),
        *_stored_lets(builder),
        builder.let("floor_accumulator", builder.record(entry("value", floor_none(builder)))),
        builder.foreach(
            builder.use("names"),
            "name",
            builder.module_builder.labeled(
                "implement_payload",
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.call_method(builder.use("payloads"), "has", builder.use("name"))),
                        variant_fail(
                            builder.concatenate(
                                builder.string("union.implement: no payload for the variant "),
                                target_builder.key_string(builder, builder.use("name")),
                            )
                        ),
                    ),
                    builder.let(
                        "payload_type", builder.call_method(builder.use("payloads"), "get", builder.use("name"))
                    ),
                    builder.if_only(
                        host_call_record(
                            builder,
                            "host_reaches_unimplemented",
                            entry("xx", xx(builder)),
                            entry("type", builder.use("payload_type")),
                        ),
                        variant_fail(
                            builder.concatenate(
                                builder.string("union.implement: the payload of "),
                                target_builder.key_string(builder, builder.use("name")),
                                builder.string(", "),
                                type_description(builder, builder.use("payload_type")),
                                builder.string(
                                    ", holds a union being implemented: an infinite union (put it behind a pointer)"
                                ),
                            )
                        ),
                    ),
                    refuse_borrow_part(
                        builder,
                        "union.implement",
                        builder.concatenate(
                            builder.string("the payload of "), target_builder.key_string(builder, builder.use("name"))
                        ),
                        builder.use("payload_type"),
                        variant_fail,
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("floor_accumulator"), "value"),
                        target_builder.unwrap_or(
                            builder,
                            builder.call(
                                builder.lower(builder.field(builder.use("destructor"), "floor_join")),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("accumulated", builder.field(builder.use("floor_accumulator"), "value")),
                                    entry("type", builder.use("payload_type")),
                                ),
                            ),
                            variant_fail,
                        ),
                    ),
                    # A payload that drops makes the union drop (by its tag): the union's binding tracks it.
                    builder.let(
                        "payload_drops",
                        has_aspect_type(builder, xx(builder), builder.use("payload_type"), drop_aspect(builder)),
                    ),
                    builder.push(builder.use("elements"), builder.use("payload_type")),
                    builder.push(builder.use("drops"), builder.use("payload_drops")),
                    *_variant_stored(builder),
                ),
            ),
        ),
        target_builder.fail_gathered(builder, "implement_errors", fail),
        *_storage(builder),
        # The tuple type the union is a view of: the tag, then the parts.
        builder.let("component_types", builder.list_new(eval_type(builder), builder.use("i32"))),
        builder.foreach(
            builder.use("parts"),
            "component_type",
            builder.push(builder.use("component_types"), builder.use("component_type")),
        ),
        builder.let(
            "pair_type",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_tuple")), builder.use("component_types")
            ),
        ),
        # the declared type gets its payloads
        builder.call_method(
            builder.call(
                builder.module_builder.must_reinterpret(),
                builder.tuple(builder.use("view_type"), lowered_union_type(builder)),
            ),
            "set_payloads",
            builder.record(
                entry("elements", builder.use("elements")),
                entry("pooled", builder.use("pooled")),
                entry("parts", builder.use("parts")),
                entry("drops", builder.use("drops")),
                entry("pair_type", builder.use("pair_type")),
                entry("floor", builder.field(builder.use("floor_accumulator"), "value")),
            ),
        ),
        # The union is its own type: what it holds is owned through its binding (`tagged.py`).
        builder.let(
            "owner_types",
            builder.record(
                entry("type", builder.use("view_type")),
                *[
                    entry(
                        borrow_kind,
                        builder.call(
                            builder.lower(builder.field(builder.use("destructor"), borrow_kind)),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("type", builder.use("view_type")),
                            ),
                        ),
                    )
                    for borrow_kind in ["ref", "mut"]
                ],
            ),
        ),
        builder.let("result_type", builder.field(builder.use("owner_types"), "type")),
        builder.let("reference_type", builder.field(builder.use("owner_types"), "ref")),
        builder.let("mutable_type", builder.field(builder.use("owner_types"), "mut")),
        # the constructors by name
        builder.let(
            "make", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty())
        ),
        builder.let("constructor_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            builder.use("names"),
            "__name",
            builder.sequence(
                builder.call_method(
                    builder.use("make"),
                    "put",
                    builder.tuple(
                        builder.use("__name"),
                        wrapper_data(
                            builder,
                            lower_wrapper(
                                builder,
                                construct(
                                    builder,
                                    "union_constructor",
                                    entry("union_type", builder.use("view_type")),
                                    entry("index", builder.field(builder.use("constructor_index"), "value")),
                                    entry("result_type", builder.use("result_type")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("constructor_index"), "value")),
            ),
        ),
    ]


def _stored_lets(builder):
    """`union.implement` statements before the variants: each variant's part indices (`pooled`: the storage, part 0,
    or none for a unit payload) and the payloads the storage holds (`stored`)."""
    return [
        builder.let(
            "pooled",
            builder.list_new(builder.call(builder.module_builder.types_option(), builder.list_type(int_type(builder)))),
        ),
        builder.let("stored", builder.list_new(eval_type(builder))),
    ]


def _variant_stored(builder):
    """`union.implement`'s statements placing the variant's payload `payload_type`: a unit payload has no storage, any
    other is all of the storage."""
    return [
        builder.if_else(
            is_equal(builder, xx(builder), builder.use("payload_type"), builder.use("unit")),
            builder.push(builder.use("pooled"), builder.option_none(builder.list_type(int_type(builder)))),
            builder.sequence(
                builder.push(
                    builder.use("pooled"),
                    builder.option_some(
                        builder.list_type(int_type(builder)), builder.list_new(int_type(builder), builder.int_of(0))
                    ),
                ),
                builder.push(builder.use("stored"), builder.use("payload_type")),
            ),
        )
    ]


def _storage(builder):
    """`union.implement` statements past the payload checks: `parts`, the storage sized and aligned for the largest
    payload (the target's `union_storage`), none when no variant has a payload."""
    return [
        builder.let("parts", builder.list_new(eval_type(builder))),
        builder.if_only(
            builder.module_builder.operator_gt(builder.field(builder.use("stored"), "len"), builder.int_of(0)),
            builder.push(
                builder.use("parts"),
                tagged.storage_type(builder, builder.use("stored")),
            ),
        ),
    ]


def lowered_union_type(builder):
    return builder.lower(object_type(builder, "union_type"))


def _tag_test_function(builder, statements):
    """`union_tag_test({xx, loc, tag, union_type, index})`: the staged test (an eresult of the code value) of the tag
    code value `tag` against the variant `index` (a host int) of the union type `union_type`: the tag is the variant's
    index."""
    target_builder.function_definition(
        builder,
        statements,
        "union",
        "union_tag_test",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("tag", code_value_type(builder)),
            entry("union_type", eval_type(builder)),
            entry("index", int_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
    )
    function_implementation(
        builder,
        statements,
        "union_tag_test",
        body(
            builder,
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.equal(
                            graft(builder, argument(builder, "tag")),
                            builder.module_builder.as_(
                                builder.lower(argument(builder, "index")),
                                builder.lower(_union_info(builder, argument(builder, "union_type"), "i32")),
                            ),
                        )
                    ),
                )
            ),
        ),
    )


def _tag_test(builder, tag_code_value, union_type, index, return_type):
    """The staged test of the tag code value `tag_code_value` against the variant `index` (a host int) of the union type
    `union_type` (`union_tag_test`; errors leave as `return_type`)."""
    return tagged.call_unwrapped(
        builder,
        "union_tag_test",
        return_type,
        entry("tag", tag_code_value),
        entry("union_type", union_type),
        entry("index", index),
    )


def _shape():
    """A union's variants, for the bound-union machinery (tagged.py): a payload is read from the storage."""
    return tagged.Shape(
        "union_type",
        _union_info,
        lambda builder, union_type, field: target_builder.lowered_interface_call_no_argument(
            builder,
            "union_type_interface",
            field,
            builder.call(
                builder.module_builder.must_reinterpret(), builder.tuple(union_type, lowered_union_type(builder))
            ),
        ),
        _tag_test,
        lambda builder: _pair_of(builder),
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    # The borrow machinery (lifetimes.atz) under the names the shared builders use (borrows.py): a bound union whose
    # payloads drop is a root in its tracker and borrows as a borrow type over its tuple (tagged.py).
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    bind_exports(builder, statements, builder.use("lifetimes"))
    for borrow_kind in ["ref", "mut"]:
        statements.append(builder.let("c_" + borrow_kind, builder.field(builder.use("lifetimes"), borrow_kind)))
    statements.append(
        builder.let(
            "owned_reference_interface",
            builder.record(entry("type", builder.field(builder.use("destructor"), "owned_reference_interface"))),
        )
    )
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(builder.let("unit", builder.field(builder.use("lib"), "unit")))
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    _objects(builder, statements)
    _reaches_unimplemented(builder, statements)
    names_specification = ("tuple", "key", builder.module_builder.types_constkey())
    const_function(
        builder,
        statements,
        "declare_definition",
        "union.declare",
        body(
            builder,
            *const_argument(builder, "union.declare", argument(builder, "argument"), names_specification, "names"),
            builder.let(
                "declared_type",
                construct(
                    builder,
                    "union_type",
                    entry("id", fresh_unique(builder)),
                    entry("names", builder.use("names")),
                    entry("elements", builder.list_new(eval_type(builder))),
                    entry(
                        "pooled",
                        builder.list_new(
                            builder.call(builder.module_builder.types_option(), builder.list_type(int_type(builder)))
                        ),
                    ),
                    entry("parts", builder.list_new(eval_type(builder))),
                    entry("drops", builder.list_new(bool_type(builder))),
                    entry("i32", builder.lower(builder.use("i32"))),
                    entry("unit", builder.lower(builder.use("unit"))),
                    entry("pair_type", builder.lower(builder.use("unit"))),
                    entry("implemented", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                    entry("floor", floor_none(builder)),
                ),
            ),
            const_result(
                builder,
                ("raw", builder.module_builder.as_(builder.use("declared_type"), builder.module_builder.eval_type())),
            ),
        ),
        result=("record", [("raw", "type")]),
        argument_spec=names_specification,
    )
    implementation_specification = ("record", [("union", "type"), ("payloads", ("keyed", "type"))])
    const_function(
        builder,
        statements,
        "implement_definition",
        "union.implement",
        body(
            builder,
            *const_argument(
                builder, "union.implement", argument(builder, "argument"), implementation_specification, "__argument"
            ),
            *_implementation_parts(builder, fail_return(builder)),
            const_result(
                builder,
                ("type", builder.use("result_type")),
                ("ref", builder.use("reference_type")),
                ("mut", builder.use("mutable_type")),
                ("make", builder.use("make")),
            ),
        ),
        result=owner_result(("make", ("keyed", "wrapper"))),
        argument_spec=implementation_specification,
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("declare", builder.field(builder.use("declare_definition"), "func")),
                entry("implement", builder.field(builder.use("implement_definition"), "func")),
            )
        )
    )
    return statements


def _any_drops(builder):
    """Inside a union type method: whether a payload drops (`union_any_drops`)."""
    return builder.call(
        builder.lower(builder.use("union_any_drops")), builder.record(entry("drops", inner_field(builder, "drops")))
    )
