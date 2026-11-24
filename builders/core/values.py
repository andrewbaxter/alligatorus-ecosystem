"""values.atz: interfaces every target's dynamic value object implements, plus the value aspects target TYPES
implement so generic libraries (collections) can work with any element type.

Interfaces on values: `retag(type) -> value`, the same dynamic value (same place or register) viewed as `type`;
`retag_slot(type) -> binding_slot`, a target's parameter slot viewed as a slot of `type`. On bindings:
`binding_parts(()) -> list(binding)`, the part bindings of a target's composite binding (a composite whose components
drop binds them part by part, in component order), for a type that keeps its own binding over those parts (a union).

Aspects on types (looked up through the type's aspect dispatch):
- `drop_i`: `drop({xx, loc, cv}) -> eresult(code)`, answered by a type whose values drop (an owned type, a composite
  or container holding one): stages the drop of the value `cv`. Every ecosystem target's `drop` asks it, and a
  container asks it of its element type (whether the element drops, and to drop one).
- `elem_i`: the element aspect, answered by a type whose values a container (a vec, map, record or other
  aggregate in memory) cannot handle as plain places: an owned type, a composite or union holding one. Its methods
  take the element's place `cv`/`place` (a dynamic place of the type, as the container's storage gives it):
  `use({xx, loc, cv}) -> eresult(cve)` is an access of the element where it is (what `v.at(i)` or a field read
  yields: an owned type's mutable borrow of the place, a composite's place whose parts are reached through their own
  element aspects), `put({xx, loc, place, cv}) -> eresult(cve)` moves the value `cv` into the place, which holds no
  value (nothing is dropped; `cv` is consumed), and `take({xx, loc, cv}) -> eresult(cve)` moves the element out of
  its place (the result is the type's own value, which the caller owns; the place holds no value after it). A type
  without the aspect is a plain place: used as it is, put by assignment, taken by reading it; one whose values drop
  must have it (the functions below refuse a dropping type without it). A container drops a stored element by
  dropping what `take` yields.
- `size_i`: `size(xx) -> int`, the byte size of a stored value of the type, padded to its alignment (as C's sizeof).
- `align_i`: `align(xx) -> int`, the alignment of a stored value of the type.
- `hash_i`: `hash({xx, loc, cv}) -> eresult(cve)`, stages a 32-bit integer hash of the value `cv`.
- `eq_i`: `eq({xx, loc, a, b}) -> eresult(cve)`, stages the target's native comparison of two values (usable as an
  `if` condition).
- `zero_i`: `zero({xx, loc}) -> eresult(cve)`, stages the type's zero value (all bits clear: zero numbers, the null
  pointer, a tuple of zeros), the value a container holds where there is none yet.
- `leaves_i`: `leaves({xx, loc}) -> eresult(())`, asked by a target of a function body's result type when the value
  leaves the function; a reference rooted at a binding of that function (destructor.atz's reference to a bound owned
  value, lifetimes.atz's borrows with a root, whatever borrow type they are spelled as) refuses: the binding drops as
  the function returns.
- `escape_i`: `escape({xx, loc}) -> eresult(())`, asked by a target of an argument passed as a reference parameter of
  a function that keeps it past the call (a coroutine frame by value: its `new` and `init`, a frame that can be
  spawned or stored); a reference into the borrow tracker (lifetimes.atz's borrow with a root, destructor.atz's
  reference to an owned binding) refuses: nothing bounds how long the frame holds it. An awaited call lends it
  instead.
- `arg_i`: a reference passed as a call's argument, converted to its parameter: `arg_hold({xx, loc}) -> eresult(int)`
  registers a borrow of its place at its kind for the call's duration (an error when a live borrow conflicts, the
  call's earlier arguments' among them: every argument borrow of one call coexists), yielding its id;
  `arg_release({xx, loc, id}) -> int` ends it once the call has all its arguments (nothing else runs before it
  returns; `loc` the call's).
  Answered by a reference into the borrow tracker (lifetimes.atz's borrow with a root).
- `carry_i`: `carry({xx, loc, cv}) -> eresult(cve)`, asked by a target of a value leaving a block for its landing
  (the block's result), before the block's bindings drop: a reference into the borrow tracker (lifetimes.atz's
  borrow with a root) registers a borrow of its place at its kind and yields itself holding it, so a root the block
  drops refuses to drop under it (the result would outlive it); the target's conversion of the carried value to the
  landing's type, after the drops, keeps it held by the landing value (the landing's type names it) until that value
  is consumed.
- `plain_i`: `plain({xx, loc, cv}) -> eresult(cve)`, answered by the same types: the borrowed value as its plain under
  type, which a borrow refuses to convert to anywhere else (the plain value could outlive the borrow); the targets
  ask it for a host import's argument alone, the foreign call boundary where tracking ends.
- `mkind_i`: `method_kinds(()) -> {self: mself_t, result: mresult_t}`, answered by a bound method's type (a value
  whose data is its receiver): how the call borrows the receiver (`self`: `ms_shared`, `ms_mut`, or `ms_inherit`
  for an accessor whose result is a part of the receiver) and what it yields (`result`: `mr_value`, or `mr_borrow`
  for a part of the receiver, which keeps the receiver's provenance; destructor.atz checks calls through tracked
  references). The kinds are closed unions (`bkind_t` with `bk_ref`/`bk_mut` for borrows and uses, `mself_t`,
  `mresult_t`), read with `match`.
- `deref_i`: `pointee(()) -> type`, answered by a target's pointer types: the type a pointer's element place has.
- `under_i`: `under(()) -> type`, answered by a reference type represented as the address of its place
  (lifetimes.atz's borrows): the type of the place it reads as. A target reading a value where nothing fixes its type
  (a pointer offset, an element index) casts a reference to its under, which reads the place.
- `ident_i`: `ident(()) -> unique`, the identity of the type's kind. A type answers it for itself, never by
  delegating to a representation, so a wrapper (a handle, a read-only view) is told apart from the type it reads as:
  two types are equal only when their identities agree and the type accepts the other's parameters.

Host functions: `elem_use_fn({xx, loc, cv})`, `elem_put_fn({xx, loc, place, cv})` and `elem_take_fn({xx, loc,
cv})` (each `-> eresult(cve)`) are the element aspect's methods of the place's type, a plain place's operation for a
type without it; `retag_value({xx, loc, cv, type}) -> cve`, the dynamic value of `cv` viewed as `type`, the dynamic
target's values and the target libraries' value objects alike (a constant is a bug of the caller), and
`is_runtime_value({xx, loc, cv}) -> bool`, whether `cv` holds such a value; `arg_hold({xx, loc, type}) ->
eresult(int)` and `arg_release({xx, loc, type, id}) -> int`, a call argument's `arg_i` (id -1: a type holding no
borrow);
`carry({xx, loc, cv}) -> eresult(cve)`, a block's carried result's `carry_i` (the value itself for a type without
it). The type of a block landing over its arrivals' types (the valued arms of an `if`/`match`, the value of a try and
its catch, a labeled block's return sites and its fall-through) is no aspect of this module: it is every type's
`merge` (the `eval.type` method, asked of the first valued arrival's type with the other arrivals' types in order;
every arrival is then cast to the answer by the ordinary cast), which lifetimes.atz's borrow and level types answer
for a list of their own kind.

Callables for use in target code: `elem_use(place)`, `elem_put((place, v))` and `elem_take(place)` (the element
operations above), `hash(v)`, `eq((a, b))`, `size(type)` and `align(type)` (host integers) and
`zero(type)`; each errors when the type lacks the aspect. The aspect ids (`drop_id`, `elem_id`, `size_id`, `align_id`,
`hash_id`, `eq_id`, `zero_id`, `ident_id`, `leaves_id`, `escape_id`, `arg_id`, `carry_id`, `plain_id`,
`mkind_id`,
`deref_id`, `under_id`, `parts_id`, `loans_id`) are exported for type dispatch tables.
"""

from .. import target_mb
from ..eco_mb import entry
from ..target_mb import (
    unwrap_code_value_method,
    tuple_parts,
    define_interface,
    function_implementation,
    function_definition,
    argument,
    interface_call,
    body,
    const_function,
    const_type_argument,
    code_value_has_value,
    code_type,
    code_value_type,
    code_value_value_type,
    code_value_value,
    error_code_value,
    const_eval_in,
    int_type,
    loc,
    loc_type,
    aspect_lookup,
    ok_code_value,
    return_method,
    type_description,
    unique_type,
    xx,
    xx_type,
)

FILE = "values.atz"


def _eresult_code_value_type(builder):
    return builder.call(builder.module_builder.types_eresult(), code_value_type(builder))


def _argument_code_value(builder, label):
    return [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
    ]


def _need(builder, label, type_, aspect_name, what):
    """Checks `type_` implements the aspect `aspect_name` (the lookup is left in `aspect_implementation`), else errors
    out of the const function."""
    return [
        builder.let(
            "aspect_implementation",
            aspect_lookup(builder, xx(builder), type_, builder.lower(builder.field(builder.use(aspect_name), "type"))),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("aspect_implementation"), "is_some")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string(label + ": type "),
                        type_description(builder, type_),
                        builder.string(" has no " + what),
                    ),
                ),
            ),
        ),
    ]


def _implementation(builder):
    """The implementation `_need` found (an interface value cannot be bound, so it is read where it is used)."""
    return builder.field(builder.use("aspect_implementation"), "value")


def _plain(builder, var, out):
    """Statements binding `out` to the code value `var` read as a plain value: an element place of a type with the
    element aspect is used in place first (`elem_i`: an owned element's use is a borrow of it), then a value whose
    type answers `plain_i` (a borrow of an owned thing, a reference to an owned binding) is read as its plain under:
    a hash or a comparison reads the value and keeps nothing, as a host import's argument does."""
    plain_aspect = builder.lower(builder.field(builder.use("plain_i"), "type"))
    element_aspect = builder.lower(builder.field(builder.use("elem_i"), "type"))
    return [
        builder.let(
            out + "_element_implementation",
            aspect_lookup(builder, xx(builder), code_value_value_type(builder, builder.use(var)), element_aspect),
        ),
        builder.let(
            out + "_used",
            builder.if_else(
                builder.field(builder.use(out + "_element_implementation"), "is_some"),
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        element_aspect,
                        "use",
                        builder.field(builder.use(out + "_element_implementation"), "value"),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use(var))
                        ),
                    ),
                ),
                builder.use(var),
            ),
        ),
        builder.let(
            out + "_plain_implementation",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, builder.use(out + "_used")), plain_aspect
            ),
        ),
        builder.let(
            out,
            builder.if_else(
                builder.field(builder.use(out + "_plain_implementation"), "is_some"),
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        plain_aspect,
                        "plain",
                        builder.field(builder.use(out + "_plain_implementation"), "value"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("cv", builder.use(out + "_used")),
                        ),
                    ),
                ),
                builder.use(out + "_used"),
            ),
        ),
    ]


def _element_operations(builder, top):
    """The element aspect's host functions (`elem_use_fn`, `elem_put_fn`, `elem_take_fn`) and their const function
    twins for target code (`elem_use`, `elem_put`, `elem_take`)."""
    element_aspect = builder.lower(builder.field(builder.use("elem_i"), "type"))

    def dispatch(label, method, argument_record, plain):
        """The host body: the method `method` of the element aspect of the place's type (`a.place` for `put`, `a.cv`
        otherwise) on `arg_rec`; a type without it is a plain place (`plain`), unless its values drop."""
        place = argument(builder, "place") if method == "put" else argument(builder, "cv")
        return body(
            builder,
            builder.let("place_type", code_value_value_type(builder, place)),
            builder.let(
                "element_implementation", aspect_lookup(builder, xx(builder), builder.use("place_type"), element_aspect)
            ),
            builder.if_only(
                builder.field(builder.use("element_implementation"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        element_aspect,
                        method,
                        builder.field(builder.use("element_implementation"), "value"),
                        argument_record,
                    ),
                ),
            ),
            builder.if_only(
                builder.field(
                    aspect_lookup(
                        builder,
                        xx(builder),
                        builder.use("place_type"),
                        builder.lower(builder.field(builder.use("drop_i"), "type")),
                    ),
                    "is_some",
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(label + ": the element type "),
                            type_description(builder, builder.use("place_type")),
                            builder.string(" drops but has no element aspect (values.elem_i)"),
                        ),
                    ),
                ),
            ),
            builder.return_(plain),
        )

    one = builder.record(
        entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
    )
    pair = builder.record(
        entry("xx", xx_type(builder)),
        entry("loc", loc_type(builder)),
        entry("place", code_value_type(builder)),
        entry("cv", code_value_type(builder)),
    )
    for name, argument_type in [("elem_use_fn", one), ("elem_put_fn", pair), ("elem_take_fn", one)]:
        function_definition(builder, top, "values", name, argument_type, _eresult_code_value_type(builder))
    one_record = builder.record(
        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))
    )
    # A plain place is used and taken as it is (reading it is the use's business), and put by assignment.
    function_implementation(
        builder,
        top,
        "elem_use_fn",
        dispatch("values.elem_use", "use", one_record, ok_code_value(builder, argument(builder, "cv"))),
    )
    function_implementation(
        builder,
        top,
        "elem_take_fn",
        dispatch("values.elem_take", "take", one_record, ok_code_value(builder, argument(builder, "cv"))),
    )
    function_implementation(
        builder,
        top,
        "elem_put_fn",
        dispatch(
            "values.elem_put",
            "put",
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("place", argument(builder, "place")),
                entry("cv", argument(builder, "cv")),
            ),
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.module_builder.set(
                        builder.module_builder.graft(argument(builder, "place")),
                        builder.module_builder.graft(argument(builder, "cv")),
                    )
                ),
            ),
        ),
    )
    for name, function_name in [("elem_use", "elem_use_fn"), ("elem_take", "elem_take_fn")]:
        const_function(
            builder,
            top,
            name + "_b",
            "values." + name,
            body(
                builder,
                *_argument_code_value(builder, "values." + name),
                builder.return_(
                    builder.call(
                        builder.lower(builder.use(function_name)),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("cv", builder.use("argument_value")),
                        ),
                    )
                ),
            ),
        )
    const_function(
        builder,
        top,
        "elem_put_b",
        "values.elem_put",
        body(
            builder,
            *_argument_code_value(builder, "values.elem_put"),
            builder.let("tuple_parts", tuple_parts(builder, xx(builder), loc(builder), builder.use("argument_value"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "values.elem_put: argument must be a tuple (place, value)"),
                ),
            ),
            builder.let("parts", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.field(builder.use("tuple_parts"), "value"),
                "part_result",
                builder.call_method(
                    builder.use("parts"), "push", unwrap_code_value_method(builder, builder.use("part_result"))
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("parts"), "len"), builder.int_of(2))),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "values.elem_put: argument must be a tuple of two values"),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.use("elem_put_fn")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("place", builder.call_method(builder.use("parts"), "get", builder.int_of(0))),
                        entry("cv", builder.call_method(builder.use("parts"), "get", builder.int_of(1))),
                    ),
                )
            ),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    # The closed kinds: how a borrow or a use takes its value (`bkind`: `ref` shared, `mut` mutable), how a bound
    # method takes its receiver (`mself`: `shared`, `mut`, or `inherit` for an accessor yielding a part of it) and
    # what it yields (`mresult`: a `value`, or a `borrow` of the receiver). Each is a union of empty variants, read
    # with `match`; its constructors take `()`.
    for union, variants in [
        ("borrow_kind_union", [("bk_ref", "ref"), ("bk_mut", "mut")]),
        (
            "method_self_union",
            [("ms_shared", "shared"), ("ms_mut", "mut"), ("ms_inherit", "inherit")],
        ),
        ("method_result_union", [("mr_value", "value"), ("mr_borrow", "borrow")]),
    ]:
        top.append(builder.let(union, builder.call_method_no_argument(builder.use("d"), "union")))
        for name, tag in variants:
            top.append(
                builder.let(
                    name,
                    builder.call_method(
                        builder.use(union),
                        "variant",
                        builder.record(entry("tag", builder.string(tag)), entry("type_ref", builder.record())),
                    ),
                )
            )
    top.append(builder.let("retag", builder.call_method_no_argument(builder.use("d"), "interface")))
    top.append(builder.interface_implementation(builder.use("retag"), False))
    top.append(
        builder.call_method(
            builder.use("retag"),
            "func",
            builder.record(
                builder.entry("name", builder.string("retag")),
                builder.entry("arg", builder.module_builder.eval_type()),
                builder.entry("ret", builder.option_type_some(builder.module_builder.eval_value())),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    # The slot analog: a parameter slot of a target viewed as a slot of `type`, for a type that wraps another's
    # parameter binding.
    top.append(builder.let("retag_slot", builder.call_method_no_argument(builder.use("d"), "interface")))
    top.append(builder.interface_implementation(builder.use("retag_slot"), False))
    top.append(
        builder.call_method(
            builder.use("retag_slot"),
            "func",
            builder.record(
                builder.entry("name", builder.string("retag_slot")),
                builder.entry("arg", builder.module_builder.eval_type()),
                builder.entry("ret", builder.option_type_some(builder.module_builder.eval_binding_slot())),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    top.append(builder.let("binding_parts", builder.call_method_no_argument(builder.use("d"), "interface")))
    top.append(builder.interface_implementation(builder.use("binding_parts"), False))
    top.append(
        builder.call_method(
            builder.use("binding_parts"),
            "func",
            builder.record(
                builder.entry("name", builder.string("binding_parts")),
                builder.entry("arg", builder.tuple()),
                builder.entry(
                    "ret", builder.option_type_some(builder.list_type(builder.module_builder.eval_binding()))
                ),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    define_interface(
        builder,
        top,
        "drop_i",
        (
            "drop",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            builder.call(builder.module_builder.types_eresult(), code_type(builder)),
        ),
        id_name="drop_id",
    )
    define_interface(
        builder,
        top,
        "elem_i",
        (
            "use",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        (
            "put",
            builder.record(
                entry("xx", xx_type(builder)),
                entry("loc", loc_type(builder)),
                entry("place", code_value_type(builder)),
                entry("cv", code_value_type(builder)),
            ),
            _eresult_code_value_type(builder),
        ),
        (
            "take",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="elem_id",
    )
    define_interface(builder, top, "size_i", ("size", xx_type(builder), int_type(builder)), id_name="size_id")
    define_interface(builder, top, "align_i", ("align", xx_type(builder), int_type(builder)), id_name="align_id")
    define_interface(
        builder,
        top,
        "hash_i",
        (
            "hash",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="hash_id",
    )
    define_interface(
        builder,
        top,
        "eq_i",
        (
            "eq",
            builder.record(
                entry("xx", xx_type(builder)),
                entry("loc", loc_type(builder)),
                entry("a", code_value_type(builder)),
                entry("b", code_value_type(builder)),
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="eq_id",
    )
    define_interface(
        builder,
        top,
        "zero_i",
        (
            "zero",
            builder.record(entry("xx", xx_type(builder)), entry("loc", loc_type(builder))),
            _eresult_code_value_type(builder),
        ),
        id_name="zero_id",
    )
    define_interface(builder, top, "ident_i", ("ident", builder.tuple(), unique_type(builder)), id_name="ident_id")
    define_interface(
        builder,
        top,
        "leaves_i",
        (
            "leaves",
            builder.record(entry("xx", xx_type(builder)), entry("loc", loc_type(builder))),
            builder.call(builder.module_builder.types_eresult(), builder.tuple()),
        ),
        id_name="leaves_id",
    )
    define_interface(
        builder,
        top,
        "escape_i",
        (
            "escape",
            builder.record(entry("xx", xx_type(builder)), entry("loc", loc_type(builder))),
            builder.call(builder.module_builder.types_eresult(), builder.tuple()),
        ),
        id_name="escape_id",
    )
    define_interface(
        builder,
        top,
        "arg_i",
        (
            "arg_hold",
            builder.record(entry("xx", xx_type(builder)), entry("loc", loc_type(builder))),
            builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box()),
        ),
        (
            "arg_release",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("id", int_type(builder))
            ),
            int_type(builder),
        ),
        id_name="arg_id",
    )
    define_interface(
        builder,
        top,
        "carry_i",
        (
            "carry",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="carry_id",
    )
    define_interface(
        builder,
        top,
        "plain_i",
        (
            "plain",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="plain_id",
    )
    # `view_i`: the value read as a plain value of its own type without taking it: an owned binding's reference reads
    # as its owner-typed value (nothing moves), a composite as its parts viewed. What a borrow of a value carries: no
    # later materialization of it can move a part out of its owner.
    # Invariant: a view's owner-typed parts are not owners (nothing destroys them, nothing may move them); only a
    # borrow (`lborrow`) hands them out, as references derived from its root.
    define_interface(
        builder,
        top,
        "view_i",
        (
            "view",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="view_id",
    )
    define_interface(
        builder, top, "deref_i", ("pointee", builder.tuple(), builder.module_builder.eval_type()), id_name="deref_id"
    )
    define_interface(
        builder, top, "under_i", ("under", builder.tuple(), builder.module_builder.eval_type()), id_name="under_id"
    )
    # `parts_i`: a composite type's parts (a target's record, tuple, array or struct): `part_types(())`, the type of
    # every part by key (a constant held in the type by the constant's type). A library reading a composite's parts
    # (destructor.atz's level floors) needs no code of the target's.
    part_types_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    define_interface(
        builder,
        top,
        "parts_i",
        ("part_types", builder.tuple(), part_types_type),
        id_name="parts_id",
    )
    # `loans_i`: a value holding loans on bindings (lifetimes.atz: a lifetime function's result) passed to a call:
    # `loans_end({xx, loc})` ends them once the call has its arguments (the call borrows them for its duration only,
    # its parameter knowing nothing of them); yields how many ended.
    define_interface(
        builder,
        top,
        "loans_i",
        (
            "loans_end",
            builder.record(entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())),
            builder.module_builder.types_int(),
        ),
        id_name="loans_id",
    )
    define_interface(
        builder,
        top,
        "mkind_i",
        (
            "method_kinds",
            builder.tuple(),
            builder.record(
                entry("self", builder.field(builder.use("method_self_union"), "type")),
                entry("result", builder.field(builder.use("method_result_union"), "type")),
            ),
        ),
        id_name="mkind_id",
    )
    const_function(
        builder,
        top,
        "hash_b",
        "values.hash",
        body(
            builder,
            *_argument_code_value(builder, "values.hash"),
            *_plain(builder, "argument_value", "argument_plain"),
            *_need(
                builder, "values.hash", code_value_value_type(builder, builder.use("argument_plain")), "hash_i", "hash"
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("hash_i"), "type")),
                    "hash",
                    _implementation(builder),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use("argument_plain"))
                    ),
                )
            ),
        ),
    )
    const_function(
        builder,
        top,
        "eq_b",
        "values.eq",
        body(
            builder,
            *_argument_code_value(builder, "values.eq"),
            builder.let("tuple_parts", tuple_parts(builder, xx(builder), loc(builder), builder.use("argument_value"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                return_method(
                    builder, error_code_value(builder, loc(builder), "values.eq: argument must be a tuple (a, b)")
                ),
            ),
            # every part and the count are checked before any failure leaves: the errors of all of them are the
            # call's
            target_mb.gather_let(builder, "__equal_errors"),
            builder.let("parts", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.field(builder.use("tuple_parts"), "value"),
                "part_result",
                builder.module_builder.labeled(
                    "__equal_part",
                    builder.sequence(
                        builder.push(
                            builder.use("parts"),
                            target_mb.unwrap_or(
                                builder,
                                builder.use("part_result"),
                                target_mb.fail_collect(
                                    builder, "__equal_errors", builder.module_builder.return_label("__equal_part")
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.field(builder.use("tuple_parts"), "value"), "len"), builder.int_of(2)
                    )
                ),
                target_mb.fail_collect(builder, "__equal_errors", builder.sequence())(
                    "values.eq: argument must be a tuple of two values"
                ),
            ),
            target_mb.fail_gathered(builder, "__equal_errors", target_mb.fail_return(builder)),
            builder.let("first_value", builder.call_method(builder.use("parts"), "get", builder.int_of(0))),
            builder.let("second_value", builder.call_method(builder.use("parts"), "get", builder.int_of(1))),
            *_plain(builder, "first_value", "first_plain"),
            *_plain(builder, "second_value", "second_plain"),
            *_need(builder, "values.eq", code_value_value_type(builder, builder.use("first_plain")), "eq_i", "eq"),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("eq_i"), "type")),
                    "eq",
                    _implementation(builder),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("a", builder.use("first_plain")),
                        entry("b", builder.use("second_plain")),
                    ),
                )
            ),
        ),
    )
    const_function(
        builder,
        top,
        "size_b",
        "values.size",
        body(
            builder,
            *_argument_code_value(builder, "values.size"),
            *const_type_argument(builder, "values.size", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.size", builder.use("argument_type"), "size_i", "size"),
            builder.let(
                "byte_count",
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("size_i"), "type")),
                    "size",
                    _implementation(builder),
                    xx(builder),
                ),
            ),
            builder.return_(
                const_eval_in(
                    builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("byte_count")))
                )
            ),
        ),
    )
    const_function(
        builder,
        top,
        "align_b",
        "values.align",
        body(
            builder,
            *_argument_code_value(builder, "values.align"),
            *const_type_argument(builder, "values.align", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.align", builder.use("argument_type"), "align_i", "alignment"),
            builder.let(
                "byte_count",
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("align_i"), "type")),
                    "align",
                    _implementation(builder),
                    xx(builder),
                ),
            ),
            builder.return_(
                const_eval_in(
                    builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("byte_count")))
                )
            ),
        ),
    )
    _element_operations(builder, top)
    # `loans_end({xx, loc, type})`: the loans a value of `type` holds end (`loans_i`), those of its parts too (a
    # composite's, `parts_i`): a call has the value as an argument; yields how many ended.
    function_definition(
        builder,
        top,
        "values",
        "loans_end",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("type", builder.module_builder.eval_type()),
        ),
        int_type(builder),
    )
    loans_aspect = builder.lower(builder.field(builder.use("loans_i"), "type"))
    parts_aspect = builder.lower(builder.field(builder.use("parts_i"), "type"))
    function_implementation(
        builder,
        top,
        "loans_end",
        body(
            builder,
            builder.if_only(
                builder.field(aspect_lookup(builder, xx(builder), argument(builder, "type"), loans_aspect), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        loans_aspect,
                        "loans_end",
                        builder.field(
                            aspect_lookup(builder, xx(builder), argument(builder, "type"), loans_aspect), "value"
                        ),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                    ),
                ),
            ),
            builder.let("__loans_ended", builder.record(entry("count", builder.int_of(0)))),
            builder.if_only(
                builder.field(aspect_lookup(builder, xx(builder), argument(builder, "type"), parts_aspect), "is_some"),
                builder.foreach(
                    interface_call(
                        builder,
                        parts_aspect,
                        "part_types",
                        builder.field(
                            aspect_lookup(builder, xx(builder), argument(builder, "type"), parts_aspect), "value"
                        ),
                        builder.tuple(),
                    ),
                    "__part_type",
                    builder.module_builder.set(
                        builder.field(builder.use("__loans_ended"), "count"),
                        builder.module_builder.operator_add(
                            builder.field(builder.use("__loans_ended"), "count"),
                            builder.call(
                                builder.lower(builder.use("loans_end")),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("type", builder.field(builder.use("__part_type"), "value")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("__loans_ended"), "count")),
        ),
    )
    # `arg_hold({xx, loc, type})`: a call's argument of `type` (converted to its parameter) holds its borrow for the
    # call's duration (`arg_i`); its id, -1 for a value holding none. `arg_release({xx, loc, type, id})` ends it.
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())
    function_definition(
        builder,
        top,
        "values",
        "arg_hold",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("type", builder.module_builder.eval_type()),
        ),
        eresult_int,
    )
    argument_aspect = builder.lower(builder.field(builder.use("arg_i"), "type"))
    function_implementation(
        builder,
        top,
        "arg_hold",
        body(
            builder,
            builder.if_only(
                builder.field(
                    aspect_lookup(builder, xx(builder), argument(builder, "type"), argument_aspect), "is_some"
                ),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        argument_aspect,
                        "arg_hold",
                        builder.field(
                            aspect_lookup(builder, xx(builder), argument(builder, "type"), argument_aspect), "value"
                        ),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                    ),
                ),
            ),
            builder.return_(builder.eresult_ok(builder.module_builder.types_int_box(), builder.int_of(-1))),
        ),
    )
    function_definition(
        builder,
        top,
        "values",
        "arg_release",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("type", builder.module_builder.eval_type()),
            entry("id", int_type(builder)),
        ),
        int_type(builder),
    )
    function_implementation(
        builder,
        top,
        "arg_release",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(argument(builder, "id"), builder.int_of(-1))),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        argument_aspect,
                        "arg_release",
                        builder.field(
                            aspect_lookup(builder, xx(builder), argument(builder, "type"), argument_aspect), "value"
                        ),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("id", argument(builder, "id"))
                        ),
                    ),
                ),
            ),
            builder.return_(builder.int_of(0)),
        ),
    )
    # `carry({xx, loc, cv})`: the value `cv` leaving a block for its landing, holding its borrow across the block's
    # drops and, as the landing value, until it is consumed (`carry_i`); the value itself for a type without the aspect.
    function_definition(
        builder,
        top,
        "values",
        "carry",
        builder.record(
            entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
        ),
        _eresult_code_value_type(builder),
    )
    carry_aspect = builder.lower(builder.field(builder.use("carry_i"), "type"))
    function_implementation(
        builder,
        top,
        "carry",
        body(
            builder,
            builder.let(
                "__ct",
                aspect_lookup(
                    builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), carry_aspect
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__ct"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        carry_aspect,
                        "carry",
                        builder.field(builder.use("__ct"), "value"),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))
                        ),
                    ),
                ),
            ),
            builder.return_(builder.eresult_ok(builder.module_builder.types_code_value(), argument(builder, "cv"))),
        ),
    )
    # One retag for every dynamic value: a register of the current target (`value_dynamic`, retagged by source and
    # type: a target library's value object, one that implements `retag`); a
    # constant is neither, and reinterpreting it as a `retag` implementer is the caller's bug.
    # Whether `cv` holds a dynamic value: a register of the current target, or a value object answering `retag`
    # (asked of the value itself, the one carrier of its interfaces: a dynamic cast, none for a constant).
    function_definition(
        builder,
        top,
        "values",
        "is_runtime_value",
        builder.record(
            entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
        ),
        builder.module_builder.types_bool(),
    )
    function_implementation(
        builder,
        top,
        "is_runtime_value",
        body(
            builder,
            # a target's value object (it retags) or a register (`types.value_dynamic`, as `retag_value` retags it)
            builder.return_(
                builder.match_eresult(
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(
                            loc(builder),
                            code_value_value(builder, argument(builder, "cv")),
                            builder.lower(builder.field(builder.use("retag"), "type")),
                        ),
                    ),
                    "__retagged",
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.match_eresult(
                        builder.call(
                            builder.module_builder.reinterpret(),
                            builder.tuple(
                                loc(builder),
                                code_value_value(builder, argument(builder, "cv")),
                                builder.module_builder.builtin("types", "value_dynamic"),
                            ),
                        ),
                        "__dynamic",
                        builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                    ),
                )
            ),
        ),
    )
    function_definition(
        builder,
        top,
        "values",
        "retag_value",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("cv", code_value_type(builder)),
            entry("type", builder.module_builder.eval_type()),
        ),
        code_value_type(builder),
    )
    function_implementation(
        builder,
        top,
        "retag_value",
        body(
            builder,
            # A register (a dynamic value: the value reinterprets as one) keeps its source under the new type.
            builder.match_eresult(
                builder.call(
                    builder.module_builder.reinterpret(),
                    builder.tuple(
                        loc(builder),
                        code_value_value(builder, argument(builder, "cv")),
                        builder.module_builder.builtin("types", "value_dynamic"),
                    ),
                ),
                "__dynamic",
                return_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_code_value(),
                        builder.record(
                            entry("code", builder.field(argument(builder, "cv"), "code")),
                            entry(
                                "value",
                                builder.call(
                                    builder.eval_builtin("value_dynamic"),
                                    builder.record(
                                        entry("source", builder.field(builder.use("__dynamic"), "source")),
                                        entry("type", argument(builder, "type")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.sequence(),
            ),
            builder.return_(
                builder.call(
                    builder.module_builder.eval_code_value(),
                    builder.record(
                        entry("code", builder.field(argument(builder, "cv"), "code")),
                        entry(
                            "value",
                            interface_call(
                                builder,
                                builder.lower(builder.field(builder.use("retag"), "type")),
                                "retag",
                                builder.call(
                                    builder.module_builder.must_reinterpret(),
                                    builder.tuple(
                                        code_value_value(builder, argument(builder, "cv")),
                                        builder.lower(builder.field(builder.use("retag"), "type")),
                                    ),
                                ),
                                argument(builder, "type"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    const_function(
        builder,
        top,
        "zero_b",
        "values.zero",
        body(
            builder,
            *_argument_code_value(builder, "values.zero"),
            *const_type_argument(builder, "values.zero", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.zero", builder.use("argument_type"), "zero_i", "zero"),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("zero_i"), "type")),
                    "zero",
                    _implementation(builder),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("d")))
    exported = [
        entry("retag", builder.field(builder.use("retag"), "type")),
        entry("retag_slot", builder.field(builder.use("retag_slot"), "type")),
        entry("binding_parts", builder.field(builder.use("binding_parts"), "type")),
        entry("drop_i", builder.field(builder.use("drop_i"), "type")),
        entry("elem_i", builder.field(builder.use("elem_i"), "type")),
        entry("size_i", builder.field(builder.use("size_i"), "type")),
        entry("align_i", builder.field(builder.use("align_i"), "type")),
        entry("hash_i", builder.field(builder.use("hash_i"), "type")),
        entry("eq_i", builder.field(builder.use("eq_i"), "type")),
        entry("zero_i", builder.field(builder.use("zero_i"), "type")),
        entry("ident_i", builder.field(builder.use("ident_i"), "type")),
        entry("leaves_i", builder.field(builder.use("leaves_i"), "type")),
        entry("escape_i", builder.field(builder.use("escape_i"), "type")),
        entry("arg_i", builder.field(builder.use("arg_i"), "type")),
        entry("carry_i", builder.field(builder.use("carry_i"), "type")),
        entry("plain_i", builder.field(builder.use("plain_i"), "type")),
        entry("view_i", builder.field(builder.use("view_i"), "type")),
        entry("mkind_i", builder.field(builder.use("mkind_i"), "type")),
        entry("deref_i", builder.field(builder.use("deref_i"), "type")),
        entry("under_i", builder.field(builder.use("under_i"), "type")),
        entry("parts_i", builder.field(builder.use("parts_i"), "type")),
        entry("loans_i", builder.field(builder.use("loans_i"), "type")),
        entry("bkind_t", builder.field(builder.use("borrow_kind_union"), "type")),
        entry("bk_ref", builder.use("bk_ref")),
        entry("bk_mut", builder.use("bk_mut")),
        entry("mself_t", builder.field(builder.use("method_self_union"), "type")),
        entry("ms_shared", builder.use("ms_shared")),
        entry("ms_mut", builder.use("ms_mut")),
        entry("ms_inherit", builder.use("ms_inherit")),
        entry("mresult_t", builder.field(builder.use("method_result_union"), "type")),
        entry("mr_value", builder.use("mr_value")),
        entry("mr_borrow", builder.use("mr_borrow")),
        entry("drop_id", builder.use("drop_id")),
        entry("elem_id", builder.use("elem_id")),
        entry("size_id", builder.use("size_id")),
        entry("align_id", builder.use("align_id")),
        entry("hash_id", builder.use("hash_id")),
        entry("eq_id", builder.use("eq_id")),
        entry("zero_id", builder.use("zero_id")),
        entry("ident_id", builder.use("ident_id")),
        entry("leaves_id", builder.use("leaves_id")),
        entry("escape_id", builder.use("escape_id")),
        entry("arg_id", builder.use("arg_id")),
        entry("carry_id", builder.use("carry_id")),
        entry("plain_id", builder.use("plain_id")),
        entry("view_id", builder.use("view_id")),
        entry("mkind_id", builder.use("mkind_id")),
        entry("deref_id", builder.use("deref_id")),
        entry("under_id", builder.use("under_id")),
        entry("parts_id", builder.use("parts_id")),
        entry("loans_id", builder.use("loans_id")),
        entry("size", builder.field(builder.use("size_b"), "func")),
        entry("align", builder.field(builder.use("align_b"), "func")),
        entry("hash", builder.field(builder.use("hash_b"), "func")),
        entry("eq", builder.field(builder.use("eq_b"), "func")),
        entry("zero", builder.field(builder.use("zero_b"), "func")),
        entry("elem_use", builder.field(builder.use("elem_use_b"), "func")),
        entry("elem_put", builder.field(builder.use("elem_put_b"), "func")),
        entry("elem_take", builder.field(builder.use("elem_take_b"), "func")),
        entry("elem_use_fn", builder.use("elem_use_fn")),
        entry("elem_put_fn", builder.use("elem_put_fn")),
        entry("elem_take_fn", builder.use("elem_take_fn")),
        entry("retag_value", builder.use("retag_value")),
        entry("is_runtime_value", builder.use("is_runtime_value")),
        entry("loans_end", builder.use("loans_end")),
        entry("arg_hold", builder.use("arg_hold")),
        entry("arg_release", builder.use("arg_release")),
        entry("carry", builder.use("carry")),
    ]
    top.append(builder.return_(builder.record(*exported)))
    return top
