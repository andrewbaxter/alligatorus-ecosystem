"""values.atz: interfaces every target's dynamic value object implements, plus the value aspects target TYPES
implement so generic libraries (collections) can work with any element type.

Interfaces on values: `retag(type) -> value`, the same dynamic value (same place or register) viewed as `type`;
`retag_slot(type) -> binding_slot`, a target's parameter slot viewed as a slot of `type`; `taken(()) -> value`, by
a target's value object that can be a raw place (llvm's: memory reached through a pointer, a global or a part of one,
holding a value that drops, which refuses to be read whole: the place still holds what the read would move out), the
same value read out of its place, the caller's to own: what `element_take_function` yields. On bindings:
`binding_parts(()) -> list(binding)`, the part bindings of a target's composite binding (a composite whose components
drop binds them part by part, in component order), for a type that keeps its own binding over those parts (a union).

Aspects on types (looked up through the type's aspect dispatch):
- `drop_aspect`: `drop({xx, loc, cv}) -> eresult(code)`, answered by a type whose values drop (an owned type, a
  composite or container holding one): stages the drop of the value `cv`. Every ecosystem target's `drop` asks it, and a
  container asks it of its element type (whether the element drops, and to drop one).
- `element_aspect`: the element aspect, answered by a type whose values a container (a vec, map, record or other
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
- `size_aspect`: `size(xx) -> int`, the byte size of a stored value of the type, padded to its alignment (as C's
  sizeof).
- `alignment_aspect`: `alignment(xx) -> int`, the alignment of a stored value of the type.
- `hash_aspect`: `hash({xx, loc, cv}) -> eresult(cve)`, stages a 32-bit integer hash of the value `cv`.
- `equal_aspect`: `equal({xx, loc, left, right}) -> eresult(cve)`, stages the target's native comparison of two values
  (usable as an `if` condition).
- `zero_aspect`: `zero({xx, loc}) -> eresult(cve)`, stages the type's zero value (all bits clear: zero numbers, the null
  pointer, a tuple of zeros), the value a container holds where there is none yet.
- `leaves_aspect`: `leaves({xx, loc}) -> eresult(())`, asked by a target of a function body's result type when the value
  leaves the function; a reference rooted at a binding of that function (destructor.atz's reference to a bound owned
  value, lifetimes.atz's borrows with a root, whatever borrow type they are spelled as) refuses: the binding drops as
  the function returns.
- `escape_aspect`: `escape({xx, loc}) -> eresult(())`, asked by a target of an argument passed as a reference parameter
  of a function that keeps it past the call (a coroutine frame by value: its `new` and `init`, a frame that can be
  spawned or stored); a reference into the borrow tracker (lifetimes.atz's borrow with a root, destructor.atz's
  reference to an owned binding) refuses: nothing bounds how long the frame holds it. An awaited call lends it instead.
- `argument_aspect`: a reference passed as a call's argument, converted to its parameter: `argument_hold({xx, loc}) ->
  eresult(int)` registers a borrow of its place at its kind for the call's duration (an error when a live borrow
  conflicts, the call's earlier arguments' among them: every argument borrow of one call coexists), yielding its id;
  `argument_release({xx, loc, id}) -> int` ends it once the call has all its arguments (nothing else runs before it
  returns; `loc` the call's). Answered by a reference into the borrow tracker (lifetimes.atz's borrow with a root).
- `carry_aspect`: `carry({xx, loc, cv}) -> eresult(cve)`, asked by a target of a value leaving a block for its landing
  (the block's result), before the block's bindings drop: a reference into the borrow tracker (lifetimes.atz's
  borrow with a root) registers a borrow of its place at its kind and yields itself holding it, so a root the block
  drops refuses to drop under it (the result would outlive it); the target's conversion of the carried value to the
  landing's type, after the drops, keeps it held by the landing value (the landing's type names it) until that value
  is consumed.
- `plain_aspect`: `plain({xx, loc, cv}) -> eresult(cve)`, answered by the same types: the borrowed value as its plain
  under type, which a borrow refuses to convert to anywhere else (the plain value could outlive the borrow); the targets
  ask it for a host import's argument alone, the foreign call boundary where tracking ends.
- `method_kind_aspect`: `method_kinds(()) -> {self: method_self_type, result: method_result_type}`, answered by a bound
  method's type (a value whose data is its receiver): how the call borrows the receiver (`self`: `method_self_shared`,
  `method_self_mut`, or `method_self_inherit` for an accessor whose result is a part of the receiver) and what it yields
  (`result`: `method_result_value`, or `method_result_borrow` for a part of the receiver, which keeps the receiver's
  provenance; destructor.atz checks calls through tracked references). The kinds are closed unions (`borrow_kind_type`
  with `borrow_kind_ref`/`borrow_kind_mut` for borrows and uses, `method_self_type`, `method_result_type`), read with
  `match`.
- `dereference_aspect`: `pointee(()) -> type`, answered by a target's pointer types: the type a pointer's element place
  has.
- `under_aspect`: `under(()) -> type`, answered by a reference type represented as the address of its place
  (lifetimes.atz's borrows): the type of the place it reads as. A target reading a value where nothing fixes its type
  (a pointer offset, an element index) casts a reference to its under, which reads the place.
- `identity_aspect`: `identity(()) -> unique`, the identity of the type's kind. A type answers it for itself, never by
  delegating to a representation, so a wrapper (a handle, a read-only view) is told apart from the type it reads as:
  two types are equal only when their identities agree and the type accepts the other's parameters.
- the thread aspects, each `({xx, loc}) -> eresult(())`, an `ok` answering yes and an error (naming the type and the
  reason) answering no: `send_interface`: `send`, a value of the type may move to another thread; `sync_interface`:
  `sync`, a value may be read through shared references from several threads at once; `detach_interface`: `detach`, a
  value may outlive every binding of the function it is in (nothing in it refers to a binding: no borrow, no lifetime
  level, no loan). A target's leaf types answer them (an integer: yes to all; a raw pointer: it may alias anything, so
  no `send`, no `sync`, but `detach`); a composite answers through `parts_aspect` (the walks below); a safety library's
  types answer for what they track (lifetimes.atz's borrows and levels refuse `detach`; destructor.atz's owned types say
  what their constructor declared). A type with no answer and no parts is refused: the walks fail closed.
- `suspend_interface`: `suspend({xx, loc}) -> eresult(())`, answered by a type whose bindings may not stay live across a
  coroutine suspension (a mutex guard: the thread's other tasks would wait on the lock); an error refuses. A target's
  coroutine lowering asks `suspend_check` at every suspension. `held_interface`: `held_type(()) -> type`, answered by a
  binding (not a type) for the type of the value it holds (destructor.atz's owned bindings), what the walk over the
  live scope reads.

Host functions: `element_use_function({xx, loc, cv})`, `element_put_function({xx, loc, place, cv})` and
`element_take_function({xx, loc, cv})` (each `-> eresult(cve)`) are the element aspect's methods of the place's type, a
plain place's operation for a type without it; `retag_value({xx, loc, cv, type}) -> cve`, the dynamic value of `cv`
viewed as `type`, the dynamic target's values and the target libraries' value objects alike (a constant is a bug of the
caller), and `is_dynamic_value({xx, loc, cv}) -> bool`, whether `cv` holds such a value; `argument_hold({xx, loc, type})
-> eresult(int)` and `argument_release({xx, loc, type, id}) -> int`, a call argument's `argument_aspect` (id -1: a type
holding no borrow); `carry({xx, loc, cv}) -> eresult(cve)`, a block's carried result's `carry_aspect` (the value itself
for a type without it). `send_check`, `sync_check` and `detach_check` (each `({xx, loc, type}) -> eresult(())`) walk a
type for a thread aspect: the type's own answer when it has one, else every part (`parts_aspect`) checked, their errors
gathered under one naming the whole; a type with neither is an error (never assumed safe). `suspend_check({xx, loc}) ->
eresult(())` walks the live scope's bindings (`eval.scope_bindings`, a composite's parts too) and the scope's live
temporaries (`eval.scope_temp_types`) and refuses when one holds a value whose type refuses `suspend_interface`, itself
or through its parts (`suspend_type_check({xx, loc, type})`). The type of a block landing over its arrivals' types (the
valued arms of an `if`/`match`, the value of a try and its catch, a labeled block's return sites and its fall-through)
is no aspect of this module: it is every type's `merge` (the `eval.type` method, asked of the first valued arrival's
type with the other arrivals' types in order; every arrival is then cast to the answer by the ordinary cast), which
lifetimes.atz's borrow and level types answer for a list of their own kind.

Callables for use in target code: `element_use(place)`, `element_put((place, v))` and `element_take(place)` (the element
operations above), `hash(v)`, `equal((a, b))`, `size(type)` and `alignment(type)` (host integers) and `zero(type)`; each
errors when the type lacks the aspect. `is_send(type)`, `is_sync(type)` and `is_detach(type)` are constant bools:
whether the walk above accepts the type (a refusal of any kind, an unknown type among them, is false). The aspect ids
(`drop_aspect_id`, `element_aspect_id`, `size_aspect_id`, `alignment_aspect_id`, `hash_aspect_id`, `equal_aspect_id`,
`zero_aspect_id`, `identity_aspect_id`, `leaves_aspect_id`, `escape_aspect_id`, `argument_aspect_id`, `carry_aspect_id`,
`plain_aspect_id`, `method_kind_aspect_id`, `dereference_aspect_id`, `under_aspect_id`, `parts_aspect_id`,
`loans_aspect_id`, `send_id`, `sync_id`, `detach_id`) are exported for type dispatch tables.
"""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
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
    code_value_of,
    code_value_code,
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
    """`eresult(code_value)`, bound once at the module's top (`_argument_types`)."""
    return builder.use("eresult_code_value")


def _cv_argument_type(builder):
    """`{xx, loc, cv}`: the argument of a method or host function over one code value, bound once at the top."""
    return builder.use("cv_argument")


def _xx_loc_argument_type(builder):
    """`{xx, loc}`, bound once at the module's top."""
    return builder.use("xx_loc_argument")


def _type_argument_type(builder):
    """`{xx, loc, type}`: the argument of a walk over a type, bound once at the module's top."""
    return builder.use("type_argument")


def _argument_types(builder, top):
    """The argument and result types the interfaces and host functions below share, bound once."""
    top.append(
        builder.let(
            "eresult_code_value", builder.call(builder.module_builder.types_eresult(), code_value_type(builder))
        )
    )
    top.append(
        builder.let(
            "cv_argument",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
            ),
        )
    )
    top.append(
        builder.let("xx_loc_argument", builder.record(entry("xx", xx_type(builder)), entry("loc", loc_type(builder))))
    )
    top.append(
        builder.let(
            "type_argument",
            builder.record(
                entry("xx", xx_type(builder)),
                entry("loc", loc_type(builder)),
                entry("type", builder.module_builder.eval_type()),
            ),
        )
    )


def _aspect_found(builder, name, type_, aspect):
    """Binds `name` to the lookup of the aspect `aspect` (a function making the lowered interface type) on `type_`:
    an option of the implementation, read as `name.is_some` / `name.value` where it is used."""
    return builder.let(name, aspect_lookup(builder, xx(builder), type_, aspect()))


def _lowered_type(builder, name):
    """A function making the lowered `name.type` (an interface of this module, read from a host body)."""
    return lambda: builder.lower(builder.field(builder.use(name), "type"))


def _xx_loc(builder):
    return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)))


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
        builder.let("needed_type", type_),
        _aspect_found(
            builder, "aspect_implementation", builder.use("needed_type"), _lowered_type(builder, aspect_name)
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
                        type_description(builder, builder.use("needed_type")),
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
    element aspect is used in place first (`element_aspect`: an owned element's use is a borrow of it), then a value
    whose type answers `plain_aspect` (a borrow of an owned thing, a reference to an owned binding) is read as its plain
    under: a hash or a comparison reads the value and keeps nothing, as a host import's argument does."""
    plain_aspect = _lowered_type(builder, "plain_aspect")
    element_aspect = _lowered_type(builder, "element_aspect")
    return [
        _aspect_found(
            builder, out + "_element_implementation", code_value_value_type(builder, builder.use(var)), element_aspect
        ),
        builder.let(
            out + "_used",
            builder.if_else(
                builder.field(builder.use(out + "_element_implementation"), "is_some"),
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        element_aspect(),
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
        _aspect_found(
            builder,
            out + "_plain_implementation",
            code_value_value_type(builder, builder.use(out + "_used")),
            plain_aspect,
        ),
        builder.let(
            out,
            builder.if_else(
                builder.field(builder.use(out + "_plain_implementation"), "is_some"),
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        plain_aspect(),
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


def _tuple_parts_function(builder, top):
    """`tuple_parts_function({xx, loc, cv})`: an option of the parts of the code value `cv` keyed 0..n-1 (eresults of
    code values, in key order); none when it is no tuple."""
    function_definition(
        builder,
        top,
        "values",
        "tuple_parts_function",
        _cv_argument_type(builder),
        builder.call(builder.module_builder.types_option(), builder.list_type(_eresult_code_value_type(builder))),
    )
    function_implementation(
        builder,
        top,
        "tuple_parts_function",
        body(builder, builder.return_(tuple_parts(builder, xx(builder), loc(builder), argument(builder, "cv")))),
    )


def _tuple_parts_of(builder, code_value):
    return builder.call(
        builder.lower(builder.use("tuple_parts_function")),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", code_value)),
    )


def _element_operations(builder, top):
    """The element aspect's host functions (`element_use_function`, `element_put_function`, `element_take_function`) and
    their const function twins for target code (`element_use`, `element_put`, `element_take`)."""
    element_aspect = _lowered_type(builder, "element_aspect")

    def dispatch(label, method, argument_record, plain):
        """The host body: the method `method` of the element aspect of the place's type (`a.place` for `put`, `a.cv`
        otherwise) on `arg_rec`; a type without it is a plain place (`plain`), unless its values drop."""
        place = argument(builder, "place") if method == "put" else argument(builder, "cv")
        return body(
            builder,
            builder.let("place_type", code_value_value_type(builder, place)),
            _aspect_found(builder, "element_implementation", builder.use("place_type"), element_aspect),
            builder.if_only(
                builder.field(builder.use("element_implementation"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        element_aspect(),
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
                        builder.lower(builder.field(builder.use("drop_aspect"), "type")),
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
                            builder.string(" drops but has no element aspect (values.element_aspect)"),
                        ),
                    ),
                ),
            ),
            builder.return_(plain),
        )

    def pair():
        return builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("place", code_value_type(builder)),
            entry("cv", code_value_type(builder)),
        )

    for name, argument_type in [
        ("element_use_function", _cv_argument_type),
        ("element_put_function", lambda _: pair()),
        ("element_take_dispatch", _cv_argument_type),
        ("element_take_function", _cv_argument_type),
    ]:
        function_definition(builder, top, "values", name, argument_type(builder), _eresult_code_value_type(builder))

    def one_record():
        return builder.record(
            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))
        )

    # A plain place is used and taken as it is (reading it is the use's business), and put by assignment.
    function_implementation(
        builder,
        top,
        "element_use_function",
        dispatch("values.element_use", "use", one_record(), ok_code_value(builder, argument(builder, "cv"))),
    )
    function_implementation(
        builder,
        top,
        "element_take_dispatch",
        dispatch("values.element_take", "take", one_record(), ok_code_value(builder, argument(builder, "cv"))),
    )
    # The value taken out is no longer its place: a target value object that can be a raw place (`taken`) yields
    # itself read out of it; any other value (a register, a plain place) is the value taken as it is.
    taken_type = builder.lower(builder.field(builder.use("taken"), "type"))
    function_implementation(
        builder,
        top,
        "element_take_function",
        body(
            builder,
            builder.let(
                "taken_value",
                unwrap_code_value_method(
                    builder, builder.call(builder.lower(builder.use("element_take_dispatch")), one_record())
                ),
            ),
            builder.return_(
                builder.match_eresult(
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(loc(builder), code_value_value(builder, builder.use("taken_value")), taken_type),
                    ),
                    "__taken_place",
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("taken_value")),
                            interface_call(builder, taken_type, "taken", builder.use("__taken_place"), builder.tuple()),
                        ),
                    ),
                    ok_code_value(builder, builder.use("taken_value")),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        top,
        "element_put_function",
        dispatch(
            "values.element_put",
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
    for name, function_name in [("element_use", "element_use_function"), ("element_take", "element_take_function")]:
        const_function(
            builder,
            top,
            name + "_definition",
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
        "element_put_definition",
        "values.element_put",
        body(
            builder,
            *_argument_code_value(builder, "values.element_put"),
            builder.let("tuple_parts", _tuple_parts_of(builder, builder.use("argument_value"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                return_method(
                    builder,
                    error_code_value(
                        builder, loc(builder), "values.element_put: argument must be a tuple (place, value)"
                    ),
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
                    error_code_value(
                        builder, loc(builder), "values.element_put: argument must be a tuple of two values"
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.use("element_put_function")),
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


# The thread aspects: each an interface `<name>_i` with the method `<name>({xx, loc}) -> eresult(())`, a walk
# `<name>_check({xx, loc, type})` and a constant `is_<name>(type)`.
THREAD_ASPECTS = ["send", "sync", "detach"]
THREAD_WHAT = {
    "send": "move to another thread",
    "sync": "be shared between threads",
    "detach": "outlive the function's bindings",
}


def _thread_check(builder, top, name):
    """`<name>_check({xx, loc, type}) -> eresult(())`: the type's own answer to the thread aspect `<name>_i`; else
    every part (`parts_aspect`) walked, the parts' errors gathered under one naming the type; else an error: the type
    declares nothing and has no parts, so it is not assumed safe. `is_<name>(type)`: the constant bool, true when
    the walk accepts the type."""
    check = name + "_check"
    label = "values." + check
    thread_interface = _lowered_type(builder, name + "_interface")
    parts_aspect = _lowered_type(builder, "parts_aspect")
    function_definition(
        builder,
        top,
        "values",
        check,
        _type_argument_type(builder),
        builder.tuple(),
    )
    target_builder.function_fails(builder, check)

    def part_check(part_type):
        return builder.call(
            builder.lower(builder.use(check)),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", part_type)),
        )

    function_implementation(
        builder,
        top,
        check,
        body(
            builder,
            _aspect_found(builder, "__answer", argument(builder, "type"), thread_interface),
            builder.if_only(
                builder.field(builder.use("__answer"), "is_some"),
                builder.sequence(
                    target_builder.must_ok(
                        builder,
                        interface_call(
                            builder,
                            thread_interface(),
                            name,
                            builder.field(builder.use("__answer"), "value"),
                            _xx_loc(builder),
                        ),
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            _aspect_found(builder, "__parts", argument(builder, "type"), parts_aspect),
            builder.if_only(
                builder.field(builder.use("__parts"), "is_some"),
                builder.sequence(
                    target_builder.gather_let(builder, "__part_errors"),
                    builder.foreach(
                        interface_call(
                            builder,
                            parts_aspect(),
                            "part_types",
                            builder.field(builder.use("__parts"), "value"),
                            builder.tuple(),
                        ),
                        "__tuple_parts",
                        builder.module_builder.labeled(
                            "__part_check",
                            builder.sequence(
                                target_builder.unwrap_or(
                                    builder,
                                    target_builder.as_eresult(
                                        builder,
                                        part_check(builder.field(builder.use("__tuple_parts"), "value")),
                                        builder.tuple(),
                                    ),
                                    target_builder.fail_collect(
                                        builder, "__part_errors", builder.module_builder.return_label("__part_check")
                                    ),
                                )
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(builder.field(builder.use("__part_errors"), "len"), builder.int_of(0))
                        ),
                        builder.sequence(
                            target_builder.fail_collect(builder, "__part_errors", builder.sequence())(
                                builder.concatenate(
                                    builder.string(label + ": a part of "),
                                    type_description(builder, argument(builder, "type")),
                                    builder.string(" may not " + THREAD_WHAT[name]),
                                )
                            ),
                            target_builder.fail_errors(builder, builder.use("__part_errors")),
                        ),
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            target_builder.fail_error(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string(label + ": "),
                    type_description(builder, argument(builder, "type")),
                    builder.string(
                        " declares no " + name + " answer and has no parts: it is not assumed to " + THREAD_WHAT[name]
                    ),
                ),
            ),
        ),
    )
    const_function(
        builder,
        top,
        "is_" + name + "_definition",
        "values.is_" + name,
        body(
            builder,
            *_argument_code_value(builder, "values.is_" + name),
            *const_type_argument(builder, "values.is_" + name, builder.use("argument_value"), "argument_type"),
            builder.let(
                "yes",
                builder.match_eresult(
                    part_check(builder.use("argument_type")),
                    "__result",
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                ),
            ),
            builder.return_(
                const_eval_in(builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("yes"))))
            ),
        ),
    )


def _suspend_check(builder, top):
    """`suspend_type_check({xx, loc, type}) -> eresult(())`: the type's own `suspend_interface` answer when it has one,
    else every part (`parts_aspect`) checked, else accepted (a type that answers nothing may stay live).
    `suspend_check({xx, loc}) -> eresult(())`: every binding live in the scope (`eval.scope_bindings`, the parts of
    a composite binding too) whose held type (`held_interface`) refuses that walk is an error, as is every temporary the
    scope keeps alive (`eval.scope_temp_types`: a statement's unnamed intermediates) whose type refuses it."""
    suspend_interface = _lowered_type(builder, "suspend_interface")
    held_interface = _lowered_type(builder, "held_interface")
    parts_aspect = _lowered_type(builder, "binding_parts")
    type_parts_aspect = _lowered_type(builder, "parts_aspect")
    function_definition(
        builder,
        top,
        "values",
        "suspend_type_check",
        _type_argument_type(builder),
        builder.tuple(),
    )
    target_builder.function_fails(builder, "suspend_type_check")

    def type_check(type_):
        return builder.call(
            builder.lower(builder.use("suspend_type_check")),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", type_)),
        )

    function_implementation(
        builder,
        top,
        "suspend_type_check",
        body(
            builder,
            _aspect_found(builder, "__answer", argument(builder, "type"), suspend_interface),
            builder.if_only(
                builder.field(builder.use("__answer"), "is_some"),
                builder.sequence(
                    target_builder.must_ok(
                        builder,
                        interface_call(
                            builder,
                            suspend_interface(),
                            "suspend",
                            builder.field(builder.use("__answer"), "value"),
                            _xx_loc(builder),
                        ),
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            _aspect_found(builder, "__parts", argument(builder, "type"), type_parts_aspect),
            builder.if_only(
                builder.field(builder.use("__parts"), "is_some"),
                builder.foreach(
                    interface_call(
                        builder,
                        type_parts_aspect(),
                        "part_types",
                        builder.field(builder.use("__parts"), "value"),
                        builder.tuple(),
                    ),
                    "__part_type",
                    # (a failing function's call: its errors leave this one)
                    builder.sequence(type_check(builder.field(builder.use("__part_type"), "value"))),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    function_definition(
        builder,
        top,
        "values",
        "suspend_check",
        _xx_loc_argument_type(builder),
        builder.tuple(),
    )
    target_builder.function_fails(builder, "suspend_check")
    function_implementation(
        builder,
        top,
        "suspend_check",
        body(
            builder,
            builder.let("__work_list", builder.list_new(builder.module_builder.eval_binding())),
            builder.foreach(
                builder.call(builder.eval_builtin("scope_bindings"), xx(builder)),
                "__scope_binding",
                builder.push(builder.use("__work_list"), builder.use("__scope_binding")),
            ),
            builder.let("__work_index", builder.record(entry("count", builder.int_of(0)))),
            builder.module_builder.labeled(
                "__walk",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                builder.module_builder.operator_lt(
                                    builder.field(builder.use("__work_index"), "count"),
                                    builder.field(builder.use("__work_list"), "len"),
                                )
                            ),
                            builder.module_builder.return_label("__walk"),
                        ),
                        builder.let(
                            "__scope_binding",
                            builder.call_method(
                                builder.use("__work_list"), "get", builder.field(builder.use("__work_index"), "count")
                            ),
                        ),
                        builder.increment(builder.field(builder.use("__work_index"), "count")),
                        builder.let(
                            "__parts_option",
                            target_builder.reinterpret_option(
                                builder, builder.use("__scope_binding"), parts_aspect(), "__parts_value"
                            ),
                        ),
                        builder.if_only(
                            builder.field(builder.use("__parts_option"), "is_some"),
                            builder.foreach(
                                interface_call(
                                    builder,
                                    parts_aspect(),
                                    "binding_parts",
                                    builder.field(builder.use("__parts_option"), "value"),
                                    builder.tuple(),
                                ),
                                "__part_binding",
                                builder.push(builder.use("__work_list"), builder.use("__part_binding")),
                            ),
                        ),
                        builder.let(
                            "__held",
                            target_builder.reinterpret_option(
                                builder, builder.use("__scope_binding"), held_interface(), "__held_value"
                            ),
                        ),
                        builder.if_only(
                            builder.field(builder.use("__held"), "is_some"),
                            builder.sequence(
                                type_check(
                                    interface_call(
                                        builder,
                                        held_interface(),
                                        "held_type",
                                        builder.field(builder.use("__held"), "value"),
                                        builder.tuple(),
                                    )
                                )
                            ),
                        ),
                    )
                ),
            ),
            builder.foreach(
                builder.call(builder.eval_builtin("scope_temp_types"), xx(builder)),
                "__temporary_type",
                builder.sequence(type_check(builder.use("__temporary_type"))),
            ),
            builder.return_(builder.tuple()),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    _argument_types(builder, top)
    # The closed kinds: how a borrow or a use takes its value (`bkind`: `ref` shared, `mut` mutable), how a bound
    # method takes its receiver (`mself`: `shared`, `mut`, or `inherit` for an accessor yielding a part of it) and
    # what it yields (`mresult`: a `value`, or a `borrow` of the receiver). Each is a union of empty variants, read
    # with `match`; its constructors take `()`.
    for union, variants in [
        ("borrow_kind_union", [("borrow_kind_ref", "ref"), ("borrow_kind_mut", "mut")]),
        (
            "method_self_union",
            [("method_self_shared", "shared"), ("method_self_mut", "mut"), ("method_self_inherit", "inherit")],
        ),
        ("method_result_union", [("method_result_value", "value"), ("method_result_borrow", "borrow")]),
    ]:
        top.append(builder.let(union, builder.call_method_no_argument(builder.use("definer"), "union")))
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
    top.append(builder.let("retag", builder.call_method_no_argument(builder.use("definer"), "interface")))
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
    top.append(builder.let("taken", builder.call_method_no_argument(builder.use("definer"), "interface")))
    top.append(builder.interface_implementation(builder.use("taken"), False))
    top.append(
        builder.call_method(
            builder.use("taken"),
            "func",
            builder.record(
                builder.entry("name", builder.string("taken")),
                builder.entry("arg", builder.tuple()),
                builder.entry("ret", builder.option_type_some(builder.module_builder.eval_value())),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    top.append(builder.let("retag_slot", builder.call_method_no_argument(builder.use("definer"), "interface")))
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
    top.append(builder.let("binding_parts", builder.call_method_no_argument(builder.use("definer"), "interface")))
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
        "drop_aspect",
        (
            "drop",
            _cv_argument_type(builder),
            builder.call(builder.module_builder.types_eresult(), code_type(builder)),
        ),
        id_name="drop_aspect_id",
    )
    define_interface(
        builder,
        top,
        "element_aspect",
        (
            "use",
            _cv_argument_type(builder),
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
            _cv_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="element_aspect_id",
    )
    define_interface(
        builder, top, "size_aspect", ("size", xx_type(builder), int_type(builder)), id_name="size_aspect_id"
    )
    define_interface(
        builder,
        top,
        "alignment_aspect",
        ("alignment", xx_type(builder), int_type(builder)),
        id_name="alignment_aspect_id",
    )
    define_interface(
        builder,
        top,
        "hash_aspect",
        (
            "hash",
            _cv_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="hash_aspect_id",
    )
    define_interface(
        builder,
        top,
        "equal_aspect",
        (
            "equal",
            builder.record(
                entry("xx", xx_type(builder)),
                entry("loc", loc_type(builder)),
                entry("left", code_value_type(builder)),
                entry("right", code_value_type(builder)),
            ),
            _eresult_code_value_type(builder),
        ),
        id_name="equal_aspect_id",
    )
    define_interface(
        builder,
        top,
        "zero_aspect",
        (
            "zero",
            _xx_loc_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="zero_aspect_id",
    )
    define_interface(
        builder,
        top,
        "identity_aspect",
        ("identity", builder.tuple(), unique_type(builder)),
        id_name="identity_aspect_id",
    )
    define_interface(
        builder,
        top,
        "leaves_aspect",
        (
            "leaves",
            _xx_loc_argument_type(builder),
            builder.call(builder.module_builder.types_eresult(), builder.tuple()),
        ),
        id_name="leaves_aspect_id",
    )
    define_interface(
        builder,
        top,
        "escape_aspect",
        (
            "escape",
            _xx_loc_argument_type(builder),
            builder.call(builder.module_builder.types_eresult(), builder.tuple()),
        ),
        id_name="escape_aspect_id",
    )
    define_interface(
        builder,
        top,
        "argument_aspect",
        (
            "argument_hold",
            _xx_loc_argument_type(builder),
            builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box()),
        ),
        (
            "argument_release",
            builder.record(
                entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("id", int_type(builder))
            ),
            int_type(builder),
        ),
        id_name="argument_aspect_id",
    )
    define_interface(
        builder,
        top,
        "carry_aspect",
        (
            "carry",
            _cv_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="carry_aspect_id",
    )
    define_interface(
        builder,
        top,
        "plain_aspect",
        (
            "plain",
            _cv_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="plain_aspect_id",
    )
    # `view_aspect`: the value read as a plain value of its own type without taking it: an owned binding's reference
    # reads as its owner-typed value (nothing moves), a composite as its parts viewed. What a borrow of a value carries:
    # no later materialization of it can move a part out of its owner. Invariant: a view's owner-typed parts are not
    # owners (nothing destroys them, nothing may move them); only a borrow (`borrow_type`) hands them out, as references
    # derived from its root.
    define_interface(
        builder,
        top,
        "view_aspect",
        (
            "view",
            _cv_argument_type(builder),
            _eresult_code_value_type(builder),
        ),
        id_name="view_aspect_id",
    )
    define_interface(
        builder,
        top,
        "dereference_aspect",
        ("pointee", builder.tuple(), builder.module_builder.eval_type()),
        id_name="dereference_aspect_id",
    )
    define_interface(
        builder,
        top,
        "under_aspect",
        ("under", builder.tuple(), builder.module_builder.eval_type()),
        id_name="under_aspect_id",
    )
    # `parts_aspect`: a composite type's parts (a target's record, tuple, array or struct): `part_types(())`, the type
    # of every part by key (a constant held in the type by the constant's type). A library reading a composite's parts
    # (destructor.atz's level floors) needs no code of the target's.
    part_types_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    define_interface(
        builder,
        top,
        "parts_aspect",
        ("part_types", builder.tuple(), part_types_type),
        id_name="parts_aspect_id",
    )
    # `loans_aspect`: a value holding loans on bindings (lifetimes.atz: a lifetime function's result) passed to a call:
    # `loans_end({xx, loc})` ends them once the call has its arguments (the call borrows them for its duration only,
    # its parameter knowing nothing of them); yields how many ended.
    define_interface(
        builder,
        top,
        "loans_aspect",
        (
            "loans_end",
            builder.record(entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())),
            builder.module_builder.types_int(),
        ),
        id_name="loans_aspect_id",
    )
    for aspect_name in THREAD_ASPECTS + ["suspend"]:
        define_interface(
            builder,
            top,
            aspect_name + "_interface",
            (
                aspect_name,
                _xx_loc_argument_type(builder),
                builder.call(builder.module_builder.types_eresult(), builder.tuple()),
            ),
            id_name=aspect_name + "_id",
        )
    define_interface(
        builder,
        top,
        "held_interface",
        ("held_type", builder.tuple(), builder.module_builder.eval_type()),
        id_name="held_id",
    )
    define_interface(
        builder,
        top,
        "method_kind_aspect",
        (
            "method_kinds",
            builder.tuple(),
            builder.record(
                entry("self", builder.field(builder.use("method_self_union"), "type")),
                entry("result", builder.field(builder.use("method_result_union"), "type")),
            ),
        ),
        id_name="method_kind_aspect_id",
    )
    _tuple_parts_function(builder, top)
    const_function(
        builder,
        top,
        "hash_definition",
        "values.hash",
        body(
            builder,
            *_argument_code_value(builder, "values.hash"),
            *_plain(builder, "argument_value", "argument_plain"),
            *_need(
                builder,
                "values.hash",
                code_value_value_type(builder, builder.use("argument_plain")),
                "hash_aspect",
                "hash",
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("hash_aspect"), "type")),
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
        "equal_definition",
        "values.equal",
        body(
            builder,
            *_argument_code_value(builder, "values.equal"),
            builder.let("tuple_parts", _tuple_parts_of(builder, builder.use("argument_value"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "values.equal: argument must be a tuple (left, right)"),
                ),
            ),
            # every part and the count are checked before any failure leaves: the errors of all of them are the
            # call's
            target_builder.gather_let(builder, "__equal_errors"),
            builder.let("parts", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.field(builder.use("tuple_parts"), "value"),
                "part_result",
                builder.module_builder.labeled(
                    "__equal_part",
                    builder.sequence(
                        builder.push(
                            builder.use("parts"),
                            target_builder.unwrap_or(
                                builder,
                                builder.use("part_result"),
                                target_builder.fail_collect(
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
                target_builder.fail_collect(builder, "__equal_errors", builder.sequence())(
                    "values.equal: argument must be a tuple of two values"
                ),
            ),
            target_builder.fail_gathered(builder, "__equal_errors", target_builder.fail_return(builder)),
            builder.let("first_value", builder.call_method(builder.use("parts"), "get", builder.int_of(0))),
            builder.let("second_value", builder.call_method(builder.use("parts"), "get", builder.int_of(1))),
            *_plain(builder, "first_value", "first_plain"),
            *_plain(builder, "second_value", "second_plain"),
            *_need(
                builder,
                "values.equal",
                code_value_value_type(builder, builder.use("first_plain")),
                "equal_aspect",
                "equal",
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("equal_aspect"), "type")),
                    "equal",
                    _implementation(builder),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("left", builder.use("first_plain")),
                        entry("right", builder.use("second_plain")),
                    ),
                )
            ),
        ),
    )
    const_function(
        builder,
        top,
        "size_definition",
        "values.size",
        body(
            builder,
            *_argument_code_value(builder, "values.size"),
            *const_type_argument(builder, "values.size", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.size", builder.use("argument_type"), "size_aspect", "size"),
            builder.let(
                "byte_count",
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("size_aspect"), "type")),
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
        "alignment_definition",
        "values.alignment",
        body(
            builder,
            *_argument_code_value(builder, "values.alignment"),
            *const_type_argument(builder, "values.alignment", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.alignment", builder.use("argument_type"), "alignment_aspect", "alignment"),
            builder.let(
                "byte_count",
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("alignment_aspect"), "type")),
                    "alignment",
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
    # `loans_end({xx, loc, type})`: the loans a value of `type` holds end (`loans_aspect`), those of its parts too (a
    # composite's, `parts_aspect`): a call has the value as an argument; yields how many ended.
    function_definition(
        builder,
        top,
        "values",
        "loans_end",
        _type_argument_type(builder),
        int_type(builder),
    )
    loans_aspect = _lowered_type(builder, "loans_aspect")
    parts_aspect = _lowered_type(builder, "parts_aspect")
    function_implementation(
        builder,
        top,
        "loans_end",
        body(
            builder,
            _aspect_found(builder, "__loans", argument(builder, "type"), loans_aspect),
            builder.if_only(
                builder.field(builder.use("__loans"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        loans_aspect(),
                        "loans_end",
                        builder.field(builder.use("__loans"), "value"),
                        _xx_loc(builder),
                    ),
                ),
            ),
            builder.let("__loans_ended", builder.record(entry("count", builder.int_of(0)))),
            _aspect_found(builder, "__parts", argument(builder, "type"), parts_aspect),
            builder.if_only(
                builder.field(builder.use("__parts"), "is_some"),
                builder.foreach(
                    interface_call(
                        builder,
                        parts_aspect(),
                        "part_types",
                        builder.field(builder.use("__parts"), "value"),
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
    for aspect_name in THREAD_ASPECTS:
        _thread_check(builder, top, aspect_name)
    _suspend_check(builder, top)
    # `arg_hold({xx, loc, type})`: a call's argument of `type` (converted to its parameter) holds its borrow for the
    # call's duration (`arg_i`); its id, -1 for a value holding none. `arg_release({xx, loc, type, id})` ends it.
    eresult_int = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_int_box())
    function_definition(
        builder,
        top,
        "values",
        "argument_hold",
        _type_argument_type(builder),
        eresult_int,
    )
    argument_aspect = _lowered_type(builder, "argument_aspect")
    function_implementation(
        builder,
        top,
        "argument_hold",
        body(
            builder,
            _aspect_found(builder, "__argument", argument(builder, "type"), argument_aspect),
            builder.if_only(
                builder.field(builder.use("__argument"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        argument_aspect(),
                        "argument_hold",
                        builder.field(builder.use("__argument"), "value"),
                        _xx_loc(builder),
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
        "argument_release",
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
        "argument_release",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(argument(builder, "id"), builder.int_of(-1))),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        argument_aspect(),
                        "argument_release",
                        builder.field(
                            aspect_lookup(builder, xx(builder), argument(builder, "type"), argument_aspect()), "value"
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
    # drops and, as the landing value, until it is consumed (`carry_aspect`); the value itself for a type without the
    # aspect.
    function_definition(
        builder,
        top,
        "values",
        "carry",
        _cv_argument_type(builder),
        _eresult_code_value_type(builder),
    )
    carry_aspect = _lowered_type(builder, "carry_aspect")
    function_implementation(
        builder,
        top,
        "carry",
        body(
            builder,
            _aspect_found(builder, "__ct", code_value_value_type(builder, argument(builder, "cv")), carry_aspect),
            builder.if_only(
                builder.field(builder.use("__ct"), "is_some"),
                return_method(
                    builder,
                    interface_call(
                        builder,
                        carry_aspect(),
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
        "is_dynamic_value",
        _cv_argument_type(builder),
        builder.module_builder.types_bool(),
    )
    function_implementation(
        builder,
        top,
        "is_dynamic_value",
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
        "zero_definition",
        "values.zero",
        body(
            builder,
            *_argument_code_value(builder, "values.zero"),
            *const_type_argument(builder, "values.zero", builder.use("argument_value"), "argument_type"),
            *_need(builder, "values.zero", builder.use("argument_type"), "zero_aspect", "zero"),
            builder.return_(
                interface_call(
                    builder,
                    builder.lower(builder.field(builder.use("zero_aspect"), "type")),
                    "zero",
                    _implementation(builder),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    exported = [
        entry("retag", builder.field(builder.use("retag"), "type")),
        entry("retag_slot", builder.field(builder.use("retag_slot"), "type")),
        entry("taken", builder.field(builder.use("taken"), "type")),
        entry("binding_parts", builder.field(builder.use("binding_parts"), "type")),
        entry("drop_aspect", builder.field(builder.use("drop_aspect"), "type")),
        entry("element_aspect", builder.field(builder.use("element_aspect"), "type")),
        entry("size_aspect", builder.field(builder.use("size_aspect"), "type")),
        entry("alignment_aspect", builder.field(builder.use("alignment_aspect"), "type")),
        entry("hash_aspect", builder.field(builder.use("hash_aspect"), "type")),
        entry("equal_aspect", builder.field(builder.use("equal_aspect"), "type")),
        entry("zero_aspect", builder.field(builder.use("zero_aspect"), "type")),
        entry("identity_aspect", builder.field(builder.use("identity_aspect"), "type")),
        entry("leaves_aspect", builder.field(builder.use("leaves_aspect"), "type")),
        entry("escape_aspect", builder.field(builder.use("escape_aspect"), "type")),
        entry("argument_aspect", builder.field(builder.use("argument_aspect"), "type")),
        entry("carry_aspect", builder.field(builder.use("carry_aspect"), "type")),
        entry("plain_aspect", builder.field(builder.use("plain_aspect"), "type")),
        entry("view_aspect", builder.field(builder.use("view_aspect"), "type")),
        entry("method_kind_aspect", builder.field(builder.use("method_kind_aspect"), "type")),
        entry("dereference_aspect", builder.field(builder.use("dereference_aspect"), "type")),
        entry("under_aspect", builder.field(builder.use("under_aspect"), "type")),
        entry("parts_aspect", builder.field(builder.use("parts_aspect"), "type")),
        entry("loans_aspect", builder.field(builder.use("loans_aspect"), "type")),
        *[
            entry(name + "_interface", builder.field(builder.use(name + "_interface"), "type"))
            for name in THREAD_ASPECTS + ["suspend", "held"]
        ],
        *[entry(name + "_id", builder.use(name + "_id")) for name in THREAD_ASPECTS + ["suspend", "held"]],
        *[
            entry(name + "_check", builder.use(name + "_check"))
            for name in THREAD_ASPECTS + ["suspend", "suspend_type"]
        ],
        *[
            entry("is_" + name, builder.field(builder.use("is_" + name + "_definition"), "func"))
            for name in THREAD_ASPECTS
        ],
        entry("borrow_kind_type", builder.field(builder.use("borrow_kind_union"), "type")),
        entry("borrow_kind_ref", builder.use("borrow_kind_ref")),
        entry("borrow_kind_mut", builder.use("borrow_kind_mut")),
        entry("method_self_type", builder.field(builder.use("method_self_union"), "type")),
        entry("method_self_shared", builder.use("method_self_shared")),
        entry("method_self_mut", builder.use("method_self_mut")),
        entry("method_self_inherit", builder.use("method_self_inherit")),
        entry("method_result_type", builder.field(builder.use("method_result_union"), "type")),
        entry("method_result_value", builder.use("method_result_value")),
        entry("method_result_borrow", builder.use("method_result_borrow")),
        entry("drop_aspect_id", builder.use("drop_aspect_id")),
        entry("element_aspect_id", builder.use("element_aspect_id")),
        entry("size_aspect_id", builder.use("size_aspect_id")),
        entry("alignment_aspect_id", builder.use("alignment_aspect_id")),
        entry("hash_aspect_id", builder.use("hash_aspect_id")),
        entry("equal_aspect_id", builder.use("equal_aspect_id")),
        entry("zero_aspect_id", builder.use("zero_aspect_id")),
        entry("identity_aspect_id", builder.use("identity_aspect_id")),
        entry("leaves_aspect_id", builder.use("leaves_aspect_id")),
        entry("escape_aspect_id", builder.use("escape_aspect_id")),
        entry("argument_aspect_id", builder.use("argument_aspect_id")),
        entry("carry_aspect_id", builder.use("carry_aspect_id")),
        entry("plain_aspect_id", builder.use("plain_aspect_id")),
        entry("view_aspect_id", builder.use("view_aspect_id")),
        entry("method_kind_aspect_id", builder.use("method_kind_aspect_id")),
        entry("dereference_aspect_id", builder.use("dereference_aspect_id")),
        entry("under_aspect_id", builder.use("under_aspect_id")),
        entry("parts_aspect_id", builder.use("parts_aspect_id")),
        entry("loans_aspect_id", builder.use("loans_aspect_id")),
        entry("size", builder.field(builder.use("size_definition"), "func")),
        entry("alignment", builder.field(builder.use("alignment_definition"), "func")),
        entry("hash", builder.field(builder.use("hash_definition"), "func")),
        entry("equal", builder.field(builder.use("equal_definition"), "func")),
        entry("zero", builder.field(builder.use("zero_definition"), "func")),
        entry("element_use", builder.field(builder.use("element_use_definition"), "func")),
        entry("element_put", builder.field(builder.use("element_put_definition"), "func")),
        entry("element_take", builder.field(builder.use("element_take_definition"), "func")),
        entry("element_use_function", builder.use("element_use_function")),
        entry("element_put_function", builder.use("element_put_function")),
        entry("element_take_function", builder.use("element_take_function")),
        entry("retag_value", builder.use("retag_value")),
        entry("is_dynamic_value", builder.use("is_dynamic_value")),
        entry("loans_end", builder.use("loans_end")),
        entry("argument_hold", builder.use("argument_hold")),
        entry("argument_release", builder.use("argument_release")),
        entry("carry", builder.use("carry")),
    ]
    top.append(builder.return_(builder.record(*exported)))
    return top
