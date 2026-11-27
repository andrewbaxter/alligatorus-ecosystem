"""matrix.atz: the code of the target acceptance matrix's checks (spec.py), belonging to no target.

Every export is a const function: called from inside a target function body with a record of operands (values of the
caller's target, spec.py), it stages its code in the caller's context. A check yields a value of the caller's bool
type, true when it passes: one expression, or a block whose statements end in `yield_` (a labeled return out of
the check's block). A function body (`<case>_<function>_body`) is staged over the function's parameters and the case's
functions: an expression body is the function's return value, a block body returns with `return` itself. A
negative case's rejected forms are exported as `<name>_bad`."""

from ..json.json import ops_module
from ..target_builder import graft
from . import keys, spec

FILE = "matrix.atz"

LABEL = "check"


def operand(builder, name):
    """The caller's operand `name`, grafted into the check's code."""
    return graft(builder, builder.use("operation_" + name))


def typed_constant(builder, value, type_operand="type"):
    """The const `value` as the type operand `type_operand`."""
    return builder.module_builder.as_(builder.number(value), operand(builder, type_operand))


def boolean_constant(builder, value):
    return builder.module_builder.as_(builder.boolean(value), operand(builder, "boolean"))


def call(builder, function, *arguments):
    """A call of the function operand `function`: no arguments as `()`, one as itself, more as a tuple."""
    if len(arguments) == 1:
        return builder.call(operand(builder, function), arguments[0])
    return builder.call(operand(builder, function), builder.tuple(*arguments))


def yield_(builder, value):
    """Ends a block check with `value`, its result."""
    return builder.module_builder.return_to(LABEL, value)


def _binary(builder, name, left, right, want):
    return builder.equal(
        builder.module_builder.operator_binary(name, typed_constant(builder, left), typed_constant(builder, right)),
        typed_constant(builder, want),
    )


def _compare_constants(builder, name, left, right):
    """`left <name> right` on two consts of `type`."""
    return builder.module_builder.operator_binary(name, typed_constant(builder, left), typed_constant(builder, right))


def both(builder, first, second):
    """`first` and `second` without the `and` operator or a bool constant: `if first { second } else { first }`."""
    return builder.if_else(first, second, first)


def _increment(builder, name):
    return builder.module_builder.set(
        builder.use(name), builder.module_builder.operator_add(builder.use(name), typed_constant(builder, 1))
    )


# --- N: numeric (every numeric type, integer values) ---


def _n4_cond(builder):
    return builder.sequence(
        builder.let("result", typed_constant(builder, 0)),
        builder.if_else(
            builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3)),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 1)),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 2)),
        ),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 1))),
    )


def _convert(method):
    return lambda builder: builder.equal(
        builder.call_method(typed_constant(builder, 5, "source"), method, operand(builder, "destination")),
        typed_constant(builder, 5, "destination"),
    )


def _n7_mixed(name, left, right, left_type, right_type, want):
    """`left <name> right`, the operands of the types `left_type` and `right_type` (one holding the other), set into a
    local of the wider `destination`: an operation over the two has its type."""

    def generate(builder):
        return builder.sequence(
            builder.let("wider", typed_constant(builder, 0, "destination")),
            builder.module_builder.set(
                builder.use("wider"),
                builder.module_builder.operator_binary(
                    name, typed_constant(builder, left, left_type), typed_constant(builder, right, right_type)
                ),
            ),
            yield_(builder, builder.equal(builder.use("wider"), typed_constant(builder, want, "destination"))),
        )

    return generate


def _n7_const(result):
    """A dynamic `local` and a number constant, the result set into `local`'s own local: the constant takes `local`'s
    type."""

    def generate(builder):
        return builder.sequence(builder.let("local", typed_constant(builder, 2)), result(builder, builder.use("local")))

    return generate


def _n7_set(builder, local, value):
    return builder.sequence(
        builder.module_builder.set(local, value), yield_(builder, builder.equal(local, typed_constant(builder, 3)))
    )


# --- B: bool and locals ---


def _short(which, left, want_count):
    """`left <which> (count += 1; true)`: the right operand runs only when `left` doesn't decide."""

    def generate(builder):
        module_builder = builder.module_builder
        right = module_builder.labeled(
            "right_operand",
            builder.sequence(
                _increment(builder, "count"), module_builder.return_to("right_operand", boolean_constant(builder, True))
            ),
        )
        return builder.sequence(
            builder.let("count", typed_constant(builder, 0)),
            builder.let("result", module_builder.operator_binary(which, boolean_constant(builder, left), right)),
            yield_(builder, builder.equal(builder.use("count"), typed_constant(builder, want_count))),
        )

    return generate


# --- C: control flow ---


def _c1_chain(builder):
    """`if .. else if .. else`: the middle branch taken."""
    module_builder = builder.module_builder
    chain = builder.if_else(
        module_builder.operator_gt(typed_constant(builder, 2), typed_constant(builder, 3)),
        typed_constant(builder, 1),
        builder.if_else(
            module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3)),
            typed_constant(builder, 2),
            typed_constant(builder, 3),
        ),
    )
    return builder.sequence(
        builder.let("result", chain), yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 2)))
    )


def _b3_bool(builder):
    """A bool local set from a comparison, negated, and read as a condition."""
    return builder.sequence(
        builder.let("flag", builder.module_builder.operator_lt(typed_constant(builder, 1), typed_constant(builder, 2))),
        builder.let("result", typed_constant(builder, 0)),
        builder.module_builder.set(builder.use("flag"), builder.not_(builder.use("flag"))),
        builder.if_else(
            builder.use("flag"),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 1)),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 2)),
        ),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 2))),
    )


def _c1_stmt(builder):
    return builder.sequence(
        builder.let("result", typed_constant(builder, 1)),
        builder.if_only(
            builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3)),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 2)),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(typed_constant(builder, 2), typed_constant(builder, 3)),
            builder.module_builder.set(builder.use("result"), typed_constant(builder, 3)),
        ),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 2))),
    )


def _c2_loop(builder):
    """Sums 1..10 in a loop left by a labeled return."""
    module_builder = builder.module_builder
    return builder.sequence(
        builder.let("i", typed_constant(builder, 1)),
        builder.let("sum", typed_constant(builder, 0)),
        module_builder.labeled(
            "loop",
            module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        module_builder.operator_gt(builder.use("i"), typed_constant(builder, 10)),
                        module_builder.return_label("loop"),
                    ),
                    module_builder.set(
                        builder.use("sum"), module_builder.operator_add(builder.use("sum"), builder.use("i"))
                    ),
                    _increment(builder, "i"),
                )
            ),
        ),
        yield_(builder, builder.equal(builder.use("sum"), typed_constant(builder, 55))),
    )


def _c3_skip(builder):
    """Sums 1..10 but 5: the iteration for 5 leaves the loop body's labeled block early."""
    module_builder = builder.module_builder
    return builder.sequence(
        builder.let("i", typed_constant(builder, 0)),
        builder.let("sum", typed_constant(builder, 0)),
        module_builder.labeled(
            "loop",
            module_builder.loop(
                module_builder.labeled(
                    "iteration",
                    builder.sequence(
                        _increment(builder, "i"),
                        builder.if_only(
                            module_builder.operator_gt(builder.use("i"), typed_constant(builder, 10)),
                            module_builder.return_label("loop"),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("i"), typed_constant(builder, 5)),
                            module_builder.return_label("iteration"),
                        ),
                        module_builder.set(
                            builder.use("sum"), module_builder.operator_add(builder.use("sum"), builder.use("i"))
                        ),
                    ),
                )
            ),
        ),
        yield_(builder, builder.equal(builder.use("sum"), typed_constant(builder, 50))),
    )


def _c4_nested(builder):
    """Nested loops; the inner one leaves the outer one with a value (the first i*10+j with i*j = 6)."""
    module_builder = builder.module_builder
    found = builder.if_only(
        builder.equal(module_builder.operator_mul(builder.use("i"), builder.use("j")), typed_constant(builder, 6)),
        module_builder.return_to(
            "outer_loop",
            module_builder.operator_add(
                module_builder.operator_mul(builder.use("i"), typed_constant(builder, 10)), builder.use("j")
            ),
        ),
    )
    inner = module_builder.labeled(
        "inner_loop",
        module_builder.loop(
            builder.sequence(
                builder.if_only(
                    module_builder.operator_gt(builder.use("j"), typed_constant(builder, 3)),
                    module_builder.return_label("inner_loop"),
                ),
                found,
                _increment(builder, "j"),
            )
        ),
    )
    return builder.sequence(
        builder.let("i", typed_constant(builder, 1)),
        builder.let(
            "result",
            module_builder.labeled(
                "outer_loop",
                module_builder.loop(
                    builder.sequence(builder.let("j", typed_constant(builder, 1)), inner, _increment(builder, "i"))
                ),
            ),
        ),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 23))),
    )


def _c5_block(builder):
    """A labeled block (not a loop) left early with a value."""
    module_builder = builder.module_builder
    left = module_builder.labeled(
        "early",
        builder.sequence(
            builder.if_only(
                module_builder.operator_gt(builder.use("number"), typed_constant(builder, 1)),
                module_builder.return_to("early", typed_constant(builder, 10)),
            ),
            module_builder.return_to("early", typed_constant(builder, 20)),
        ),
    )
    return builder.sequence(
        builder.let("number", typed_constant(builder, 2)),
        builder.let("result", left),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 10))),
    )


def _c6_find(builder):
    """The first i with i * i >= limit, returned from inside the loop. An unlabeled `return` leaves its innermost block
    (the loop body), so the body is a labeled block the `return` names: its value is the function's return value."""
    module_builder = builder.module_builder
    found = builder.if_only(
        module_builder.operator_ge(
            module_builder.operator_mul(builder.use("i"), builder.use("i")), operand(builder, "limit")
        ),
        module_builder.return_to("function_body", builder.use("i")),
    )
    return module_builder.labeled(
        "function_body",
        builder.sequence(
            builder.let("i", typed_constant(builder, 0)),
            module_builder.loop(builder.sequence(found, _increment(builder, "i"))),
        ),
    )


def _c7_leave(builder):
    """`number + 100` for `number` under 10, else 1 under 20, else 2: the valued `if`'s else arm is an `if` whose
    branches both leave the function's labeled block (no value falls out of it)."""
    module_builder = builder.module_builder
    number = operand(builder, "number")
    leave = builder.if_else(
        module_builder.operator_lt(number, typed_constant(builder, 20)),
        module_builder.return_to("function_body", typed_constant(builder, 1)),
        module_builder.return_to("function_body", typed_constant(builder, 2)),
    )
    valued = builder.if_else(module_builder.operator_lt(number, typed_constant(builder, 10)), number, leave)
    return module_builder.labeled(
        "function_body",
        builder.sequence(
            builder.let("valued", valued),
            module_builder.return_to(
                "function_body", module_builder.operator_add(builder.use("valued"), typed_constant(builder, 100))
            ),
        ),
    )


def _c7_spin(builder):
    """`number + 100` for `number` under 10, else 2: the valued `if`'s else arm is a loop its body's return leaves."""
    module_builder = builder.module_builder
    number = operand(builder, "number")
    valued = builder.if_else(
        module_builder.operator_lt(number, typed_constant(builder, 10)),
        number,
        module_builder.loop(module_builder.return_to("function_body", typed_constant(builder, 2))),
    )
    return module_builder.labeled(
        "function_body",
        builder.sequence(
            builder.let("valued", valued),
            module_builder.return_to(
                "function_body", module_builder.operator_add(builder.use("valued"), typed_constant(builder, 100))
            ),
        ),
    )


# --- F: functions ---


def _f3_fact(builder):
    module_builder = builder.module_builder
    number = operand(builder, "number")
    return builder.if_else(
        module_builder.operator_le(number, typed_constant(builder, 1)),
        typed_constant(builder, 1),
        module_builder.operator_mul(
            number, call(builder, "factorial", module_builder.operator_sub(number, typed_constant(builder, 1)))
        ),
    )


def _parity(this_zero, other):
    def generate(builder):
        number = operand(builder, "number")
        return builder.if_else(
            builder.equal(number, typed_constant(builder, 0)),
            boolean_constant(builder, this_zero),
            call(builder, other, builder.module_builder.operator_sub(number, typed_constant(builder, 1))),
        )

    return generate


def _one(builder):
    return builder.module_builder.operator_add(operand(builder, "value"), typed_constant(builder, 1))


def _pick(builder):
    """`value` when `condition`, else `value + 1`."""
    return builder.if_else(
        operand(builder, "condition"),
        operand(builder, "value"),
        builder.module_builder.operator_add(operand(builder, "value"), typed_constant(builder, 1)),
    )


# --- K: keys ---


def _k1_bind(builder):
    """Each key names a binding (key i bound to i + 1); the bindings read back by their keys."""

    def name(key):
        return builder.use("unique_key") if key is keys.UNIQUE else keys.key_expression(builder, key, True)

    statements = [builder.let("unique_key", keys.key_expression(builder, keys.UNIQUE, True))]
    statements += [
        builder.module_builder.bind_key(name(key), typed_constant(builder, i + 1))
        for i, key in enumerate(spec.SAMPLE_KEYS)
    ]
    total = typed_constant(builder, 0)
    for key in spec.SAMPLE_KEYS:
        total = builder.module_builder.operator_add(total, builder.module_builder.scope_use_key(name(key)))
    count = len(spec.SAMPLE_KEYS)
    return builder.sequence(
        *statements, yield_(builder, builder.equal(total, typed_constant(builder, count * (count + 1) // 2)))
    )


def _k2_fields(builder):
    """A `keyed` (key i holding i + 1) read field by field, then one field assigned."""
    fields = [(key, typed_constant(builder, i + 1)) for i, key in enumerate(spec.SAMPLE_KEYS)]
    total = typed_constant(builder, 0)
    for key in spec.SAMPLE_KEYS:
        total = builder.module_builder.operator_add(
            total, builder.module_builder.field(builder.use("keyed"), keys.key_expression(builder, key, True))
        )
    count = len(spec.SAMPLE_KEYS)
    moved = keys.key_expression(builder, spec.SAMPLE_KEYS[2], True)
    return builder.sequence(
        builder.let(
            "keyed", builder.module_builder.as_(keys.record_of(builder, fields, True), operand(builder, "keyed"))
        ),
        builder.let("sum", total),
        builder.module_builder.set(
            builder.module_builder.field(builder.use("keyed"), moved), typed_constant(builder, 10)
        ),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.use("sum"), typed_constant(builder, count * (count + 1) // 2)),
                builder.equal(builder.module_builder.field(builder.use("keyed"), moved), typed_constant(builder, 10)),
            ),
        ),
    )


def _k3_tuple(builder):
    """A tuple literal and a record keyed 1 then 0 both cast to `pair` (keys 0, 1), read by index."""
    return builder.sequence(
        builder.let(
            "from_tuple",
            builder.module_builder.as_(
                builder.tuple(typed_constant(builder, 1), typed_constant(builder, 2)), operand(builder, "pair")
            ),
        ),
        builder.let(
            "from_record",
            builder.module_builder.as_(
                keys.record_of(builder, [(1, typed_constant(builder, 4)), (0, typed_constant(builder, 3))], True),
                operand(builder, "pair"),
            ),
        ),
        yield_(
            builder,
            both(
                builder,
                builder.equal(
                    builder.module_builder.field(builder.use("from_tuple"), builder.number(1)),
                    typed_constant(builder, 2),
                ),
                builder.equal(
                    builder.module_builder.field(builder.use("from_record"), builder.number(0)),
                    typed_constant(builder, 3),
                ),
            ),
        ),
    )


def _k4_convert(builder):
    """A `keyed` (key i holding i + 1) cast to `keyed_reordered`, and a `pair` cast to `pair_reordered`: every field
    arrives under its key."""
    fields = [(key, typed_constant(builder, i + 1)) for i, key in enumerate(spec.SAMPLE_KEYS)]
    total = typed_constant(builder, 0)
    for key in spec.SAMPLE_KEYS:
        total = builder.module_builder.operator_add(
            total, builder.module_builder.field(builder.use("keyed_reordered"), keys.key_expression(builder, key, True))
        )
    count = len(spec.SAMPLE_KEYS)
    return builder.sequence(
        builder.let(
            "keyed", builder.module_builder.as_(keys.record_of(builder, fields, True), operand(builder, "keyed"))
        ),
        builder.let(
            "keyed_reordered", builder.module_builder.as_(builder.use("keyed"), operand(builder, "keyed_reordered"))
        ),
        builder.let(
            "pair",
            builder.module_builder.as_(
                builder.tuple(typed_constant(builder, 1), typed_constant(builder, 2)), operand(builder, "pair")
            ),
        ),
        builder.let(
            "pair_reordered", builder.module_builder.as_(builder.use("pair"), operand(builder, "pair_reordered"))
        ),
        yield_(
            builder,
            both(
                builder,
                builder.equal(total, typed_constant(builder, count * (count + 1) // 2)),
                both(
                    builder,
                    builder.equal(
                        builder.module_builder.field(
                            builder.use("keyed_reordered"), keys.key_expression(builder, spec.SAMPLE_KEYS[2], True)
                        ),
                        typed_constant(builder, 3),
                    ),
                    builder.equal(
                        builder.module_builder.field(builder.use("pair_reordered"), builder.number(1)),
                        typed_constant(builder, 2),
                    ),
                ),
            ),
        ),
    )


def _k6_union(builder):
    """Each variant of `keyed_union` (key i) made over i + 1, then matched over every variant: only its own case adds
    the payload (any other adds 100)."""
    keyed_union = operand(builder, "keyed_union")
    statements = [builder.let("got", typed_constant(builder, 0))]
    for i, key in enumerate(spec.SAMPLE_KEYS):
        value = builder.module_builder.as_(
            builder.call(
                builder.module_builder.field(keyed_union, keys.key_expression(builder, key, True)),
                typed_constant(builder, i + 1),
            ),
            builder.field(keyed_union, "type"),
        )
        cases = [
            (
                keys.key_expression(builder, case_key, True),
                builder.module_builder.set(
                    builder.use("got"),
                    builder.module_builder.operator_add(
                        builder.use("got"), builder.use("payload") if case_key is key else typed_constant(builder, 100)
                    ),
                ),
            )
            for case_key in spec.SAMPLE_KEYS
        ]
        statements.append(builder.module_builder.match_of(value, builder.module_builder.string("payload"), cases, None))
    count = len(spec.SAMPLE_KEYS)
    statements.append(
        yield_(builder, builder.equal(builder.use("got"), typed_constant(builder, count * (count + 1) // 2)))
    )
    return builder.sequence(*statements)


# --- D: data structures ---


def _point(builder, horizontal, vertical):
    return builder.module_builder.as_(
        builder.record(
            builder.entry("horizontal", typed_constant(builder, horizontal)),
            builder.entry("vertical", typed_constant(builder, vertical)),
        ),
        operand(builder, "point"),
    )


def _point_of(builder, horizontal, vertical):
    return builder.module_builder.as_(
        builder.record(builder.entry("horizontal", horizontal), builder.entry("vertical", vertical)),
        operand(builder, "point"),
    )


def _d2_nested(builder):
    nested = builder.module_builder.as_(
        builder.record(
            builder.entry("point", _point(builder, 1, 2)), builder.entry("depth", typed_constant(builder, 3))
        ),
        operand(builder, "nested"),
    )
    return builder.sequence(
        builder.let("nested", nested),
        yield_(
            builder,
            builder.equal(builder.field(builder.use("nested"), "point", "vertical"), typed_constant(builder, 2)),
        ),
    )


def _d4_set(builder):
    return builder.sequence(
        builder.let("point", _point(builder, 1, 2)),
        builder.module_builder.set(builder.field(builder.use("point"), "horizontal"), typed_constant(builder, 5)),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.field(builder.use("point"), "horizontal"), typed_constant(builder, 5)),
                builder.equal(builder.field(builder.use("point"), "vertical"), typed_constant(builder, 2)),
            ),
        ),
    )


def _d10_some(builder, value):
    """`optional.some(point.horizontal)` of a struct local `point` (`horizontal` is `value`, the field after it 100): a
    labeled block's value."""
    some = builder.call(
        builder.field(operand(builder, "optional"), "some"), builder.field(builder.use("point"), "horizontal")
    )
    return builder.module_builder.labeled(
        "made",
        builder.sequence(
            builder.let("point", _point_of(builder, value, typed_constant(builder, 100))),
            builder.module_builder.return_to("made", some),
        ),
    )


def _d10_matched(value):
    """The option `value(builder)` matched as it is (bound to no local): its payload must be the field alone, not the
    struct's memory from the field on."""

    def generate(builder):
        return builder.sequence(
            builder.let("got", typed_constant(builder, 0)),
            builder.match_of(
                value(builder),
                "payload",
                None,
                builder.entry("some", builder.module_builder.set(builder.use("got"), builder.use("payload"))),
                builder.entry("none", builder.module_builder.set(builder.use("got"), typed_constant(builder, 1))),
            ),
            yield_(builder, builder.equal(builder.use("got"), typed_constant(builder, 3))),
        )

    return generate


def _matched(declaration, typed, first, variant, payload, want):
    """A value of the declared type `declaration` made by its constructor `variant` (over the const `payload`, or `()`),
    cast to the declaration's `type` when `typed` (a union), matched into `got`: the payload under its `first`
    variant, 1 under `none`; the check compares `got` with `want`."""

    def generate(builder):
        declared = operand(builder, declaration)
        value = builder.call(
            builder.field(declared, variant), builder.tuple() if payload is None else typed_constant(builder, payload)
        )
        if typed:
            value = builder.module_builder.as_(value, builder.field(declared, "type"))
        return builder.sequence(
            builder.let("value", value),
            builder.let("got", typed_constant(builder, 0)),
            builder.match_of(
                builder.use("value"),
                "payload",
                None,
                builder.entry(first, builder.module_builder.set(builder.use("got"), builder.use("payload"))),
                builder.entry("none", builder.module_builder.set(builder.use("got"), typed_constant(builder, 1))),
            ),
            yield_(builder, builder.equal(builder.use("got"), typed_constant(builder, want))),
        )

    return generate


def _node(builder, value, next_):
    return builder.module_builder.as_(
        builder.record(builder.entry("value", typed_constant(builder, value)), builder.entry("next", next_)),
        operand(builder, "node"),
    )


def _d8_sum(builder):
    module_builder = builder.module_builder
    some = lambda value: builder.call(builder.field(operand(builder, "optional_node"), "some"), value)  # noqa: E731
    step = builder.match_of(
        builder.use("current"),
        "node",
        None,
        builder.entry(
            "some",
            builder.sequence(
                module_builder.set(
                    builder.use("sum"),
                    module_builder.operator_add(builder.use("sum"), builder.field(builder.use("node"), "value")),
                ),
                module_builder.set(builder.use("current"), builder.field(builder.use("node"), "next")),
            ),
        ),
        builder.entry("none", module_builder.return_label("loop")),
    )
    return builder.sequence(
        builder.let(
            "third_node",
            _node(builder, 3, builder.call(builder.field(operand(builder, "optional_node"), "none"), builder.tuple())),
        ),
        builder.let("second_node", _node(builder, 2, some(builder.use("third_node")))),
        builder.let("first_node", _node(builder, 1, some(builder.use("second_node")))),
        builder.let("sum", typed_constant(builder, 0)),
        builder.let("current", some(builder.use("first_node"))),
        module_builder.labeled("loop", module_builder.loop(step)),
        yield_(builder, builder.equal(builder.use("sum"), typed_constant(builder, 6))),
    )


def _d9_walk(builder):
    beta = builder.module_builder.as_(
        builder.record(
            builder.entry("value", typed_constant(builder, 2)),
            builder.entry(
                "alpha", builder.call(builder.field(operand(builder, "optional_alpha"), "none"), builder.tuple())
            ),
        ),
        operand(builder, "beta"),
    )
    alpha = builder.module_builder.as_(
        builder.record(
            builder.entry("value", typed_constant(builder, 1)),
            builder.entry(
                "beta", builder.call(builder.field(operand(builder, "optional_beta"), "some"), builder.use("beta"))
            ),
        ),
        operand(builder, "alpha"),
    )
    across = builder.match_of(
        builder.field(builder.use("alpha"), "beta"),
        "payload",
        None,
        builder.entry("some", builder.field(builder.use("payload"), "value")),
        builder.entry("none", typed_constant(builder, 0)),
    )
    return builder.sequence(
        builder.let("beta", beta),
        builder.let("alpha", alpha),
        yield_(
            builder,
            builder.equal(
                builder.module_builder.operator_add(builder.field(builder.use("alpha"), "value"), across),
                typed_constant(builder, 3),
            ),
        ),
    )


# --- O: interfaces ---


def _via(builder, implementation):
    """`valued.value(<implementation>.new(3))`: the method called through the interface on an implementation's value."""
    return builder.call(
        builder.field(operand(builder, "valued"), "value"),
        builder.tuple(builder.call(builder.field(operand(builder, implementation), "new"), typed_constant(builder, 3))),
    )


# --- X: type safety (accepted form, rejected form) ---


def _x12(condition):
    def generate(builder):
        return builder.sequence(
            builder.let("result", typed_constant(builder, 0)),
            builder.if_only(
                condition(builder), builder.module_builder.set(builder.use("result"), typed_constant(builder, 1))
            ),
            yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 1))),
        )

    return generate


def _x13(with_else):
    def generate(builder):
        condition = builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3))
        valued = (
            builder.if_else(condition, typed_constant(builder, 1), typed_constant(builder, 2))
            if with_else
            else builder.if_only(condition, typed_constant(builder, 1))
        )
        return builder.sequence(
            builder.let("result", valued),
            yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 1))),
        )

    return generate


def _x14(method):
    """A dynamic value of `source` to the narrower `destination`: by `method` (accepted), or by `as` (rejected)."""

    def generate(builder):
        source_value = builder.use("source_value")
        narrowed = (
            builder.module_builder.as_(source_value, operand(builder, "destination"))
            if method is None
            else builder.call_method(source_value, method, operand(builder, "destination"))
        )
        return builder.sequence(
            builder.let("source_value", typed_constant(builder, 5, "source")),
            yield_(builder, builder.equal(narrowed, typed_constant(builder, 5, "destination"))),
        )

    return generate


def _x4_plus(constant):
    """`(1 as type) + constant`: the constant takes `type`'s type, so it must fit it."""
    return lambda builder: builder.equal(
        builder.module_builder.operator_add(typed_constant(builder, 1), constant(builder)), typed_constant(builder, 2)
    )


_x4_plus_one = _x4_plus(lambda builder: builder.number(1))


def _comparison(builder):
    """A value of the bool type made without a bool constant."""
    return builder.module_builder.operator_lt(typed_constant(builder, 1), typed_constant(builder, 2))


def _x10(variant):
    def generate(builder):
        choice = operand(builder, "choice")
        value = builder.module_builder.as_(
            builder.call(builder.field(choice, variant), typed_constant(builder, 7)), builder.field(choice, "type")
        )
        got = builder.match_of(
            builder.use("value"),
            "payload",
            None,
            builder.entry("number", builder.use("payload")),
            builder.entry("none", typed_constant(builder, 1)),
        )
        return builder.sequence(
            builder.let("value", value), yield_(builder, builder.equal(got, typed_constant(builder, 7)))
        )

    return generate


def _x11(exhaustive):
    def generate(builder):
        choice = operand(builder, "choice")
        branches = [builder.entry("number", builder.module_builder.set(builder.use("got"), builder.use("payload")))]
        if exhaustive:
            branches.append(
                builder.entry("none", builder.module_builder.set(builder.use("got"), typed_constant(builder, 1)))
            )
        return builder.sequence(
            builder.let(
                "value",
                builder.module_builder.as_(
                    builder.call(builder.field(choice, "number"), typed_constant(builder, 7)),
                    builder.field(choice, "type"),
                ),
            ),
            builder.let("got", typed_constant(builder, 0)),
            builder.match_of(builder.use("value"), "payload", None, *branches),
            yield_(builder, builder.equal(builder.use("got"), typed_constant(builder, 7))),
        )

    return generate


def _x16(good):
    def generate(builder):
        value = typed_constant(builder, 2) if good else _comparison(builder)
        return builder.sequence(
            builder.let("local", typed_constant(builder, 1)),
            builder.module_builder.set(builder.use("local"), value),
            yield_(builder, builder.equal(builder.use("local"), typed_constant(builder, 2))),
        )

    return generate


def _same(builder):
    return builder.equal(typed_constant(builder, 1), typed_constant(builder, 1))


GENERATORS = {
    "n1_eq": lambda builder: builder.equal(typed_constant(builder, 5), typed_constant(builder, 5)),
    "n1_ne": lambda builder: builder.module_builder.operator_ne(typed_constant(builder, 5), typed_constant(builder, 6)),
    "n1_local": lambda builder: builder.sequence(
        builder.let("local", typed_constant(builder, 5)),
        yield_(builder, builder.equal(builder.use("local"), typed_constant(builder, 5))),
    ),
    "n2_add": lambda builder: _binary(builder, "add", 2, 3, 5),
    "n2_sub": lambda builder: _binary(builder, "sub", 5, 3, 2),
    "n2_mul": lambda builder: _binary(builder, "mul", 2, 3, 6),
    "n2_neg": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            builder.module_builder.operator_neg(typed_constant(builder, 2)), typed_constant(builder, 5)
        ),
        typed_constant(builder, 3),
    ),
    "n2_group_mul": lambda builder: builder.equal(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(typed_constant(builder, 2), typed_constant(builder, 3)),
            typed_constant(builder, 4),
        ),
        typed_constant(builder, 20),
    ),
    "n2_group_add": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            typed_constant(builder, 2),
            builder.module_builder.operator_mul(typed_constant(builder, 3), typed_constant(builder, 4)),
        ),
        typed_constant(builder, 14),
    ),
    "n2_sub_left": lambda builder: builder.equal(
        builder.module_builder.operator_sub(
            builder.module_builder.operator_sub(typed_constant(builder, 10), typed_constant(builder, 4)),
            typed_constant(builder, 3),
        ),
        typed_constant(builder, 3),
    ),
    "n2_sub_right": lambda builder: builder.equal(
        builder.module_builder.operator_sub(
            typed_constant(builder, 10),
            builder.module_builder.operator_sub(typed_constant(builder, 4), typed_constant(builder, 3)),
        ),
        typed_constant(builder, 9),
    ),
    "n2_neg_group": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            builder.module_builder.operator_neg(
                builder.module_builder.operator_add(typed_constant(builder, 2), typed_constant(builder, 3))
            ),
            typed_constant(builder, 10),
        ),
        typed_constant(builder, 5),
    ),
    "n3_div": lambda builder: _binary(builder, "div", 6, 2, 3),
    "n3_int": lambda builder: _binary(builder, "div", 7, 2, 3),
    "n4_eq": lambda builder: builder.equal(typed_constant(builder, 2), typed_constant(builder, 2)),
    "n4_ne": lambda builder: builder.module_builder.operator_ne(typed_constant(builder, 2), typed_constant(builder, 3)),
    "n4_lt": lambda builder: builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3)),
    "n4_le": lambda builder: builder.module_builder.operator_le(typed_constant(builder, 3), typed_constant(builder, 3)),
    "n4_gt": lambda builder: builder.module_builder.operator_gt(typed_constant(builder, 3), typed_constant(builder, 2)),
    "n4_ge": lambda builder: builder.module_builder.operator_ge(typed_constant(builder, 3), typed_constant(builder, 3)),
    "n4_not_lt": lambda builder: builder.not_(
        builder.module_builder.operator_lt(typed_constant(builder, 3), typed_constant(builder, 2))
    ),
    "n4_le_lt": lambda builder: _compare_constants(builder, "le", 2, 3),
    "n4_ge_gt": lambda builder: _compare_constants(builder, "ge", 3, 2),
    "n4_neg_lt": lambda builder: _compare_constants(builder, "lt", -2, 1),
    "n4_neg_gt": lambda builder: _compare_constants(builder, "gt", -1, -2),
    "n4_condition": _n4_cond,
    "n5_wrap": _convert("wrap"),
    "n5_to_float": _convert("to_float"),
    "n5_trunc": _convert("trunc"),
    "n6_const": lambda builder: builder.equal(typed_constant(builder, 2.5), typed_constant(builder, 2.5)),
    "n6_add": lambda builder: _binary(builder, "add", 1.5, 1, 2.5),
    "n6_div": lambda builder: _binary(builder, "div", 5, 2, 2.5),
    "n6_lt": lambda builder: _compare_constants(builder, "lt", 2.5, 3),
    "n6_trunc": lambda builder: builder.equal(
        builder.call_method(typed_constant(builder, 2.5, "source"), "trunc", operand(builder, "destination")),
        typed_constant(builder, 2, "destination"),
    ),
    "n7_add": _n7_mixed("add", 2, 3, "source", "destination", 5),
    "n7_sub": _n7_mixed("sub", 5, 2, "destination", "source", 3),
    "n7_lt": lambda builder: builder.module_builder.operator_lt(
        typed_constant(builder, 2, "source"), typed_constant(builder, 3, "destination")
    ),
    "n7_const": _n7_const(
        lambda builder, local: _n7_set(builder, local, builder.module_builder.operator_add(local, builder.number(1)))
    ),
    "n7_const_left": _n7_const(
        lambda builder, local: _n7_set(builder, local, builder.module_builder.operator_add(builder.number(1), local))
    ),
    "n7_const_lt": _n7_const(
        lambda builder, local: yield_(builder, builder.module_builder.operator_lt(local, builder.number(3)))
    ),
    "i1_mod": lambda builder: _binary(builder, "mod", 7, 2, 1),
    "i2_and": lambda builder: _binary(builder, "and", 6, 3, 2),
    "i2_or": lambda builder: _binary(builder, "or", 6, 3, 7),
    "i2_xor": lambda builder: _binary(builder, "xor", 6, 3, 5),
    "i2_not": lambda builder: builder.equal(
        builder.module_builder.operator_bit_not(typed_constant(builder, 6)), typed_constant(builder, -7)
    ),
    "i3_shl": lambda builder: _binary(builder, "shl", 3, 2, 12),
    "i3_shr": lambda builder: _binary(builder, "shr", 12, 2, 3),
    "i3_ushr": lambda builder: _binary(builder, "ushr", 12, 2, 3),
    "u1_gt": lambda builder: _compare_constants(builder, "gt", 200, 100),
    "u1_div": lambda builder: _binary(builder, "div", 200, 2, 100),
    "u1_shr": lambda builder: _binary(builder, "shr", 200, 1, 100),
    "u1_sub": lambda builder: _binary(builder, "sub", 250, 50, 200),
    "b1_true": lambda builder: boolean_constant(builder, True),
    "b1_not_false": lambda builder: builder.not_(boolean_constant(builder, False)),
    "b1_eq": lambda builder: builder.equal(boolean_constant(builder, True), boolean_constant(builder, True)),
    "b1_ne": lambda builder: builder.module_builder.operator_ne(
        boolean_constant(builder, True), boolean_constant(builder, False)
    ),
    "b2_and": lambda builder: builder.not_(
        builder.module_builder.operator_and(boolean_constant(builder, True), boolean_constant(builder, False))
    ),
    "b2_or": lambda builder: builder.module_builder.operator_or(
        boolean_constant(builder, False), boolean_constant(builder, True)
    ),
    "b2_not": lambda builder: builder.not_(builder.not_(boolean_constant(builder, True))),
    "b2_and_skips": _short("and", False, 0),
    "b2_and_runs": _short("and", True, 1),
    "b2_or_skips": _short("or", True, 0),
    "b2_or_runs": _short("or", False, 1),
    "b3_set": lambda builder: builder.sequence(
        builder.let("local", typed_constant(builder, 1)),
        builder.module_builder.set(
            builder.use("local"), builder.module_builder.operator_add(builder.use("local"), typed_constant(builder, 1))
        ),
        yield_(builder, builder.equal(builder.use("local"), typed_constant(builder, 2))),
    ),
    "c1_valued": lambda builder: builder.sequence(
        builder.let(
            "result",
            builder.if_else(
                builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3)),
                typed_constant(builder, 1),
                typed_constant(builder, 2),
            ),
        ),
        yield_(builder, builder.equal(builder.use("result"), typed_constant(builder, 1))),
    ),
    "b3_bool": _b3_bool,
    "c1_stmt": _c1_stmt,
    "c1_chain": _c1_chain,
    "c2_loop": _c2_loop,
    "c3_skip": _c3_skip,
    "c4_nested": _c4_nested,
    "c5_block": _c5_block,
    "c6_find": lambda builder: builder.equal(
        call(builder, "find", typed_constant(builder, 10)), typed_constant(builder, 4)
    ),
    "c6_find_body": _c6_find,
    "c7_near": lambda builder: builder.equal(
        call(builder, "leave", typed_constant(builder, 5)), typed_constant(builder, 105)
    ),
    "c7_mid": lambda builder: builder.equal(
        call(builder, "leave", typed_constant(builder, 15)), typed_constant(builder, 1)
    ),
    "c7_far": lambda builder: builder.equal(
        call(builder, "leave", typed_constant(builder, 25)), typed_constant(builder, 2)
    ),
    "c7_leave_body": _c7_leave,
    "c7_loop_near": lambda builder: builder.equal(
        call(builder, "spin", typed_constant(builder, 5)), typed_constant(builder, 105)
    ),
    "c7_loop_far": lambda builder: builder.equal(
        call(builder, "spin", typed_constant(builder, 25)), typed_constant(builder, 2)
    ),
    "c7_spin_body": _c7_spin,
    "f1_zero": lambda builder: builder.equal(call(builder, "zero"), typed_constant(builder, 7)),
    "f1_one": lambda builder: builder.equal(
        call(builder, "one", typed_constant(builder, 2)), typed_constant(builder, 3)
    ),
    "f1_three": lambda builder: builder.equal(
        call(builder, "three", typed_constant(builder, 1), typed_constant(builder, 2), typed_constant(builder, 3)),
        typed_constant(builder, 6),
    ),
    "f1_zero_body": lambda builder: typed_constant(builder, 7),
    "f1_one_body": _one,
    "f1_three_body": lambda builder: builder.module_builder.operator_add(
        builder.module_builder.operator_add(operand(builder, "first"), operand(builder, "second")),
        operand(builder, "third"),
    ),
    "f1_pick_true": lambda builder: builder.equal(
        call(
            builder,
            "pick",
            builder.module_builder.operator_lt(typed_constant(builder, 1), typed_constant(builder, 2)),
            typed_constant(builder, 4),
        ),
        typed_constant(builder, 4),
    ),
    "f1_pick_false": lambda builder: builder.equal(
        call(
            builder,
            "pick",
            builder.module_builder.operator_gt(typed_constant(builder, 1), typed_constant(builder, 2)),
            typed_constant(builder, 4),
        ),
        typed_constant(builder, 5),
    ),
    "f1_pick_body": _pick,
    "f2_call": lambda builder: builder.sequence(
        call(builder, "no_operation", typed_constant(builder, 1)), yield_(builder, _same(builder))
    ),
    "f2_no_operation_body": lambda builder: builder.sequence(
        builder.let(
            "discarded", builder.module_builder.operator_add(operand(builder, "value"), typed_constant(builder, 1))
        )
    ),
    "f3_fact": lambda builder: builder.equal(
        call(builder, "factorial", typed_constant(builder, 5)), typed_constant(builder, 120)
    ),
    "f3_factorial_body": _f3_fact,
    "f4_even": lambda builder: call(builder, "even", typed_constant(builder, 6)),
    "f4_odd": lambda builder: call(builder, "odd", typed_constant(builder, 7)),
    "f4_even_body": _parity(True, "odd"),
    "f4_odd_body": _parity(False, "even"),
    "d1_read": lambda builder: builder.sequence(
        builder.let("point", _point(builder, 1, 2)),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.field(builder.use("point"), "horizontal"), typed_constant(builder, 1)),
                builder.equal(builder.field(builder.use("point"), "vertical"), typed_constant(builder, 2)),
            ),
        ),
    ),
    "d2_nested": _d2_nested,
    "d3_swap": lambda builder: builder.equal(
        builder.field(call(builder, "swap", _point(builder, 1, 2)), "horizontal"), typed_constant(builder, 2)
    ),
    "d3_swap_body": lambda builder: _point_of(
        builder,
        builder.field(operand(builder, "point_value"), "vertical"),
        builder.field(operand(builder, "point_value"), "horizontal"),
    ),
    "d4_set": _d4_set,
    "d5_tuple": lambda builder: builder.sequence(
        builder.let("pair", builder.tuple(typed_constant(builder, 1), typed_constant(builder, 2))),
        yield_(
            builder,
            builder.equal(
                builder.module_builder.field(builder.use("pair"), builder.number(1)), typed_constant(builder, 2)
            ),
        ),
    ),
    "k1_bind": _k1_bind,
    "k2_fields": _k2_fields,
    "k3_tuple": _k3_tuple,
    "k4_convert": _k4_convert,
    "k5_call": lambda builder: builder.sequence(
        builder.let(
            "pair",
            builder.module_builder.as_(
                builder.tuple(typed_constant(builder, 3), typed_constant(builder, 4)), operand(builder, "pair")
            ),
        ),
        yield_(
            builder,
            both(
                builder,
                builder.equal(call(builder, "first", builder.use("pair")), typed_constant(builder, 3)),
                builder.equal(call(builder, "add", builder.use("pair")), typed_constant(builder, 7)),
            ),
        ),
    ),
    "k6_union": _k6_union,
    "k5_first_body": lambda builder: builder.module_builder.field(operand(builder, "pair"), builder.number(0)),
    "k5_add_body": lambda builder: builder.module_builder.operator_add(
        operand(builder, "left"), operand(builder, "right")
    ),
    "d6_payload": _matched("choice", True, "number", "number", 7, 7),
    "d6_empty": _matched("choice", True, "number", "none", None, 1),
    "d10_local": _d10_matched(lambda builder: _d10_some(builder, typed_constant(builder, 3))),
    "d10_returned": _d10_matched(lambda builder: call(builder, "some_field", typed_constant(builder, 3))),
    "d10_some_field_body": lambda builder: _d10_some(builder, operand(builder, "value")),
    "d7_some": _matched("optional", False, "some", "some", 9, 9),
    "d7_none": _matched("optional", False, "some", "none", None, 1),
    "d8_sum": _d8_sum,
    "d9_walk": _d9_walk,
    "o1_twice": lambda builder: builder.equal(_via(builder, "doubling"), typed_constant(builder, 6)),
    "o1_plus": lambda builder: builder.equal(_via(builder, "incrementing"), typed_constant(builder, 4)),
    "o1_doubling_value_body": lambda builder: builder.module_builder.operator_mul(
        operand(builder, "inner"), typed_constant(builder, 2)
    ),
    "o1_incrementing_value_body": lambda builder: builder.module_builder.operator_add(
        operand(builder, "inner"), typed_constant(builder, 1)
    ),
    "x1_fraction": _same,
    "x1_fraction_bad": lambda builder: builder.equal(typed_constant(builder, 1.5), typed_constant(builder, 1)),
    "x2_neg_bad": lambda builder: builder.equal(typed_constant(builder, -1), typed_constant(builder, 1)),
    "x3_bool_bad": lambda builder: builder.equal(
        builder.module_builder.as_(builder.boolean(True), operand(builder, "type")), typed_constant(builder, 1)
    ),
    "x3_str_bad": lambda builder: builder.equal(
        builder.module_builder.as_(builder.string("1"), operand(builder, "type")), typed_constant(builder, 1)
    ),
    "x3_number_bool_bad": lambda builder: builder.module_builder.as_(builder.number(1), operand(builder, "boolean")),
    "x4_add": lambda builder: builder.equal(
        builder.module_builder.operator_add(typed_constant(builder, 1, "source"), typed_constant(builder, 1, "source")),
        typed_constant(builder, 2, "source"),
    ),
    "x4_add_bad": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            typed_constant(builder, 1, "source"), typed_constant(builder, 1, "destination")
        ),
        typed_constant(builder, 2, "source"),
    ),
    "x4_eq": lambda builder: builder.equal(typed_constant(builder, 1, "source"), typed_constant(builder, 1, "source")),
    "x4_eq_bad": lambda builder: builder.equal(
        typed_constant(builder, 1, "source"), typed_constant(builder, 1, "destination")
    ),
    "x4_lt": lambda builder: builder.module_builder.operator_lt(
        typed_constant(builder, 1, "source"), typed_constant(builder, 2, "source")
    ),
    "x4_lt_bad": lambda builder: builder.module_builder.operator_lt(
        typed_constant(builder, 1, "source"), typed_constant(builder, 2, "destination")
    ),
    "x4_bool": lambda builder: builder.equal(
        builder.module_builder.operator_add(typed_constant(builder, 1), typed_constant(builder, 1)),
        typed_constant(builder, 2),
    ),
    "x4_bool_bad": lambda builder: builder.equal(
        builder.module_builder.operator_add(_comparison(builder), typed_constant(builder, 1)),
        typed_constant(builder, 2),
    ),
    "x4_fraction": _x4_plus_one,
    "x4_fraction_bad": _x4_plus(lambda builder: builder.number(1.5)),
    "x4_range": _x4_plus_one,
    "x4_range_bad": _x4_plus(lambda builder: operand(builder, "constant")),
    "x5_arg": lambda builder: builder.equal(
        call(builder, "one", typed_constant(builder, 1)), typed_constant(builder, 2)
    ),
    "x5_arg_bad": lambda builder: builder.equal(call(builder, "one", _comparison(builder)), typed_constant(builder, 2)),
    "x6_count": lambda builder: builder.equal(
        call(builder, "one", typed_constant(builder, 1)), typed_constant(builder, 2)
    ),
    "x6_count_bad": lambda builder: builder.equal(
        call(builder, "one", typed_constant(builder, 1), typed_constant(builder, 2)), typed_constant(builder, 2)
    ),
    "x7_return": lambda builder: builder.equal(call(builder, "result"), typed_constant(builder, 1)),
    "x7_result_body": lambda builder: typed_constant(builder, 1),
    "x7_result_body_bad": _comparison,
    "x8_missing": lambda builder: builder.equal(
        builder.field(_point(builder, 1, 2), "horizontal"), typed_constant(builder, 1)
    ),
    "x8_missing_bad": lambda builder: builder.equal(
        builder.field(
            builder.module_builder.as_(
                builder.record(builder.entry("horizontal", typed_constant(builder, 1))), operand(builder, "point")
            ),
            "horizontal",
        ),
        typed_constant(builder, 1),
    ),
    "x8_unknown_bad": lambda builder: builder.equal(
        builder.field(
            builder.module_builder.as_(
                builder.record(
                    builder.entry("horizontal", typed_constant(builder, 1)),
                    builder.entry("vertical", typed_constant(builder, 2)),
                    builder.entry("unknown", typed_constant(builder, 3)),
                ),
                operand(builder, "point"),
            ),
            "horizontal",
        ),
        typed_constant(builder, 1),
    ),
    "x8_type_bad": lambda builder: builder.equal(
        builder.field(_point_of(builder, typed_constant(builder, 1), _comparison(builder)), "horizontal"),
        typed_constant(builder, 1),
    ),
    "x9_field": lambda builder: builder.equal(
        builder.field(_point(builder, 1, 2), "vertical"), typed_constant(builder, 2)
    ),
    "x9_field_bad": lambda builder: builder.equal(
        builder.field(_point(builder, 1, 2), "unknown"), typed_constant(builder, 2)
    ),
    "x10_variant": _x10("number"),
    "x10_variant_bad": _x10("bogus"),
    "x11_match_bad": _x11(False),
    "x12_condition": _x12(
        lambda builder: builder.module_builder.operator_lt(typed_constant(builder, 2), typed_constant(builder, 3))
    ),
    "x12_condition_bad": _x12(lambda builder: typed_constant(builder, 1)),
    "x13_no_else_bad": _x13(False),
    "x14_int": _x14("wrap"),
    "x14_int_bad": _x14(None),
    "x14_float": _x14("to_float"),
    "x15_range": _same,
    "x15_range_bad": lambda builder: builder.equal(
        builder.module_builder.as_(operand(builder, "constant"), operand(builder, "type")), typed_constant(builder, 1)
    ),
    "x16_set": _x16(True),
    "x16_set_bad": _x16(False),
}


def function_export(case_id, function):
    return case_id + "_" + function.name + "_body"


def function_operands(case_, function):
    """The operands of a function's body const function: the case's declared types too."""
    return (
        ["type", "boolean"]
        + [declaration.name for declaration in case_.declarations]
        + [name for name, _ in function.parameters]
        + list(function.calls)
    )


def method_export(case_id, implementation, method):
    return case_id + "_" + implementation + "_" + method + "_body"


METHOD_OPERANDS = ["type", "inner"]


def bad_export(name):
    return name + "_bad"


def exports():
    """(export name, operands, block) of every const function."""
    out = []
    for case_ in spec.CASES:
        for check in case_.checks:
            out.append((check.name, check.operands, check.block))
            if check.bad:
                out.append((bad_export(check.name), check.operands, check.block))
        for function in case_.functions:
            out.append((function_export(case_.id, function), function_operands(case_, function), False))
            if function.bad:
                out.append((bad_export(function_export(case_.id, function)), function_operands(case_, function), False))
        for declaration in case_.declarations:
            if declaration.kind == spec.IMPLEMENTATION:
                out.extend(
                    (method_export(case_.id, declaration.name, method), METHOD_OPERANDS, False)
                    for method, _ in declaration.members
                )
    return out


# Checks whose const function is another's (the same body over the same operands: a rejected check whose operands are
# what is bad, a positive one repeated in a negative case), by export name.
SAME_AS = {
    "x3_number_bool": "b1_true",
    "x13_no_else": "c1_valued",
    "x5_one_body": "f1_one_body",
    "x6_one_body": "f1_one_body",
    "x11_match": "d6_payload",
    "x2_neg": "x1_fraction",
    "x3_bool": "x1_fraction",
    "x3_str": "x1_fraction",
    "x8_unknown": "x8_missing",
    "x8_type": "x8_missing",
    "x14_float_bad": "x14_int_bad",
}

assert sorted(name for name, _, _ in exports()) == sorted([*GENERATORS, *SAME_AS]), (
    set(GENERATORS) ^ {name for name, _, _ in exports()} ^ set(SAME_AS)
)
_EXPORTS = {name: (operands, is_block) for name, operands, is_block in exports()}
assert all(_EXPORTS[alias] == _EXPORTS[name] for alias, name in SAME_AS.items())


def module(builder):
    def code(name, is_block):
        return lambda: (
            builder.module_builder.labeled(LABEL, GENERATORS[name](builder)) if is_block else GENERATORS[name](builder)
        )

    return ops_module(
        builder,
        "matrix",
        [(name, operands, code(name, is_block)) for name, operands, is_block in exports() if name not in SAME_AS],
        aliases=SAME_AS,
    )
