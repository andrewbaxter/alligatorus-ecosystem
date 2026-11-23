"""matrix.atz: the code of the target acceptance matrix's checks (spec.py), belonging to no target.

Every export is a const function: called from inside a target function body with a record of ops (values of the
caller's target, spec.py), it stages its code in the caller's context. A check yields a value of the caller's bool
type, true when it passes: one expression, or a block whose statements end in `yield_` (a labeled return out of
the check's block). A function body (`<case>_<fn>_body`) is staged over the function's parameters and the case's
functions: an expression body is the function's return value, a block body returns with `return` itself. A
negative case's rejected forms are exported as `<name>_bad`."""

from ..json.json import ops_module
from ..target_mb import graft
from . import keys, spec

FILE = "matrix.atz"

LABEL = "check"


def op(builder, name):
    """The caller's op `name`, grafted into the check's code."""
    return graft(builder, builder.use("op_" + name))


def k(builder, value, type_op="t"):
    """The const `value` as the type op `type_op`."""
    return builder.module_builder.as_(builder.number(value), op(builder, type_op))


def kb(builder, value):
    return builder.module_builder.as_(builder.boolean(value), op(builder, "b"))


def call(builder, fn, *args):
    """A call of the function op `fn`: no arguments as `()`, one as itself, more as a tuple."""
    if len(args) == 1:
        return builder.call(op(builder, fn), args[0])
    return builder.call(op(builder, fn), builder.tuple(*args))


def yield_(builder, value):
    """Ends a block check with `value`, its result."""
    return builder.module_builder.return_to(LABEL, value)


def _bin(builder, name, a, b_, want):
    return builder.equal(builder.module_builder.operator_binary(name, k(builder, a), k(builder, b_)), k(builder, want))


def _cmp_k(builder, name, a, b_):
    """`a <name> b_` on two consts of `t`."""
    return builder.module_builder.operator_binary(name, k(builder, a), k(builder, b_))


def both(builder, a, b_):
    """`a` and `b_` without the `and` operator or a bool constant: `if a { b_ } else { a }`."""
    return builder.if_else(a, b_, a)


def _incr(builder, name):
    return builder.module_builder.set(
        builder.use(name), builder.module_builder.operator_add(builder.use(name), k(builder, 1))
    )


# --- N: numeric (every numeric type, integer values) ---


def _n4_cond(builder):
    return builder.sequence(
        builder.let("x", k(builder, 0)),
        builder.if_else(
            builder.module_builder.operator_lt(k(builder, 2), k(builder, 3)),
            builder.module_builder.set(builder.use("x"), k(builder, 1)),
            builder.module_builder.set(builder.use("x"), k(builder, 2)),
        ),
        yield_(builder, builder.equal(builder.use("x"), k(builder, 1))),
    )


def _conv(method):
    return lambda builder: builder.equal(
        builder.call_method(k(builder, 5, "s"), method, op(builder, "d")), k(builder, 5, "d")
    )


def _n7_mixed(name, a, b_, a_op, b_op, want):
    """`a <name> b_`, the operands of the types `a_op` and `b_op` (one holding the other), set into a local of the
    wider `d`: an operation over the two has its type."""

    def gen(builder):
        return builder.sequence(
            builder.let("y", k(builder, 0, "d")),
            builder.module_builder.set(
                builder.use("y"),
                builder.module_builder.operator_binary(name, k(builder, a, a_op), k(builder, b_, b_op)),
            ),
            yield_(builder, builder.equal(builder.use("y"), k(builder, want, "d"))),
        )

    return gen


def _n7_const(result):
    """A run-time `x` and a number constant, the result set into `x`'s own local: the constant takes `x`'s type."""

    def gen(builder):
        return builder.sequence(builder.let("x", k(builder, 2)), result(builder, builder.use("x")))

    return gen


def _n7_set(builder, x, value):
    return builder.sequence(builder.module_builder.set(x, value), yield_(builder, builder.equal(x, k(builder, 3))))


# --- B: bool and locals ---


def _short(which, left, want_count):
    """`left <which> (count += 1; true)`: the right operand runs only when `left` doesn't decide."""

    def gen(builder):
        mb = builder.module_builder
        right = mb.labeled("r", builder.sequence(_incr(builder, "count"), mb.return_to("r", kb(builder, True))))
        return builder.sequence(
            builder.let("count", k(builder, 0)),
            builder.let("v", mb.operator_binary(which, kb(builder, left), right)),
            yield_(builder, builder.equal(builder.use("count"), k(builder, want_count))),
        )

    return gen


# --- C: control flow ---


def _c1_chain(builder):
    """`if .. else if .. else`: the middle branch taken."""
    mb = builder.module_builder
    chain = builder.if_else(
        mb.operator_gt(k(builder, 2), k(builder, 3)),
        k(builder, 1),
        builder.if_else(mb.operator_lt(k(builder, 2), k(builder, 3)), k(builder, 2), k(builder, 3)),
    )
    return builder.sequence(builder.let("v", chain), yield_(builder, builder.equal(builder.use("v"), k(builder, 2))))


def _b3_bool(builder):
    """A bool local set from a comparison, negated, and read as a condition."""
    return builder.sequence(
        builder.let("f", builder.module_builder.operator_lt(k(builder, 1), k(builder, 2))),
        builder.let("x", k(builder, 0)),
        builder.module_builder.set(builder.use("f"), builder.not_(builder.use("f"))),
        builder.if_else(
            builder.use("f"),
            builder.module_builder.set(builder.use("x"), k(builder, 1)),
            builder.module_builder.set(builder.use("x"), k(builder, 2)),
        ),
        yield_(builder, builder.equal(builder.use("x"), k(builder, 2))),
    )


def _c1_stmt(builder):
    return builder.sequence(
        builder.let("x", k(builder, 1)),
        builder.if_only(
            builder.module_builder.operator_lt(k(builder, 2), k(builder, 3)),
            builder.module_builder.set(builder.use("x"), k(builder, 2)),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(k(builder, 2), k(builder, 3)),
            builder.module_builder.set(builder.use("x"), k(builder, 3)),
        ),
        yield_(builder, builder.equal(builder.use("x"), k(builder, 2))),
    )


def _c2_loop(builder):
    """Sums 1..10 in a loop left by a labeled return."""
    mb = builder.module_builder
    return builder.sequence(
        builder.let("i", k(builder, 1)),
        builder.let("s", k(builder, 0)),
        mb.labeled(
            "l",
            mb.loop(
                builder.sequence(
                    builder.if_only(mb.operator_gt(builder.use("i"), k(builder, 10)), mb.return_label("l")),
                    mb.set(builder.use("s"), mb.operator_add(builder.use("s"), builder.use("i"))),
                    _incr(builder, "i"),
                )
            ),
        ),
        yield_(builder, builder.equal(builder.use("s"), k(builder, 55))),
    )


def _c3_skip(builder):
    """Sums 1..10 but 5: the iteration for 5 leaves the loop body's labeled block early."""
    mb = builder.module_builder
    return builder.sequence(
        builder.let("i", k(builder, 0)),
        builder.let("s", k(builder, 0)),
        mb.labeled(
            "l",
            mb.loop(
                mb.labeled(
                    "c",
                    builder.sequence(
                        _incr(builder, "i"),
                        builder.if_only(mb.operator_gt(builder.use("i"), k(builder, 10)), mb.return_label("l")),
                        builder.if_only(builder.equal(builder.use("i"), k(builder, 5)), mb.return_label("c")),
                        mb.set(builder.use("s"), mb.operator_add(builder.use("s"), builder.use("i"))),
                    ),
                )
            ),
        ),
        yield_(builder, builder.equal(builder.use("s"), k(builder, 50))),
    )


def _c4_nested(builder):
    """Nested loops; the inner one leaves the outer one with a value (the first i*10+j with i*j = 6)."""
    mb = builder.module_builder
    found = builder.if_only(
        builder.equal(mb.operator_mul(builder.use("i"), builder.use("j")), k(builder, 6)),
        mb.return_to("o", mb.operator_add(mb.operator_mul(builder.use("i"), k(builder, 10)), builder.use("j"))),
    )
    inner = mb.labeled(
        "in",
        mb.loop(
            builder.sequence(
                builder.if_only(mb.operator_gt(builder.use("j"), k(builder, 3)), mb.return_label("in")),
                found,
                _incr(builder, "j"),
            )
        ),
    )
    return builder.sequence(
        builder.let("i", k(builder, 1)),
        builder.let(
            "r", mb.labeled("o", mb.loop(builder.sequence(builder.let("j", k(builder, 1)), inner, _incr(builder, "i"))))
        ),
        yield_(builder, builder.equal(builder.use("r"), k(builder, 23))),
    )


def _c5_block(builder):
    """A labeled block (not a loop) left early with a value."""
    mb = builder.module_builder
    left = mb.labeled(
        "b",
        builder.sequence(
            builder.if_only(mb.operator_gt(builder.use("x"), k(builder, 1)), mb.return_to("b", k(builder, 10))),
            mb.return_to("b", k(builder, 20)),
        ),
    )
    return builder.sequence(
        builder.let("x", k(builder, 2)),
        builder.let("v", left),
        yield_(builder, builder.equal(builder.use("v"), k(builder, 10))),
    )


def _c6_find(builder):
    """The first i with i * i >= n, returned from inside the loop. An unlabeled `return` leaves its innermost block
    (the loop body), so the body is a labeled block the `return` names: its value is the function's return value."""
    mb = builder.module_builder
    found = builder.if_only(
        mb.operator_ge(mb.operator_mul(builder.use("i"), builder.use("i")), op(builder, "n")),
        mb.return_to("f", builder.use("i")),
    )
    return mb.labeled(
        "f", builder.sequence(builder.let("i", k(builder, 0)), mb.loop(builder.sequence(found, _incr(builder, "i"))))
    )


def _c7_leave(builder):
    """`n + 100` for `n` under 10, else 1 under 20, else 2: the valued `if`'s else arm is an `if` whose branches
    both leave the function's labeled block (no value falls out of it)."""
    mb = builder.module_builder
    n = op(builder, "n")
    leave = builder.if_else(
        mb.operator_lt(n, k(builder, 20)), mb.return_to("f", k(builder, 1)), mb.return_to("f", k(builder, 2))
    )
    v = builder.if_else(mb.operator_lt(n, k(builder, 10)), n, leave)
    return mb.labeled(
        "f",
        builder.sequence(builder.let("v", v), mb.return_to("f", mb.operator_add(builder.use("v"), k(builder, 100)))),
    )


def _c7_spin(builder):
    """`n + 100` for `n` under 10, else 2: the valued `if`'s else arm is a loop its body's return leaves."""
    mb = builder.module_builder
    n = op(builder, "n")
    v = builder.if_else(mb.operator_lt(n, k(builder, 10)), n, mb.loop(mb.return_to("f", k(builder, 2))))
    return mb.labeled(
        "f",
        builder.sequence(builder.let("v", v), mb.return_to("f", mb.operator_add(builder.use("v"), k(builder, 100)))),
    )


# --- F: functions ---


def _f3_fact(builder):
    mb = builder.module_builder
    n = op(builder, "n")
    return builder.if_else(
        mb.operator_le(n, k(builder, 1)),
        k(builder, 1),
        mb.operator_mul(n, call(builder, "fact", mb.operator_sub(n, k(builder, 1)))),
    )


def _parity(this_zero, other):
    def gen(builder):
        n = op(builder, "n")
        return builder.if_else(
            builder.equal(n, k(builder, 0)),
            kb(builder, this_zero),
            call(builder, other, builder.module_builder.operator_sub(n, k(builder, 1))),
        )

    return gen


def _one(builder):
    return builder.module_builder.operator_add(op(builder, "a"), k(builder, 1))


def _pick(builder):
    """`a` when `c`, else `a + 1`."""
    return builder.if_else(
        op(builder, "c"), op(builder, "a"), builder.module_builder.operator_add(op(builder, "a"), k(builder, 1))
    )


# --- K: keys ---


def _k1_bind(builder):
    """Each key names a binding (key i bound to i + 1); the bindings read back by their keys."""

    def name(key):
        return builder.use("uk") if key is keys.UNIQ else keys.key_expr(builder, key, True)

    stmts = [builder.let("uk", keys.key_expr(builder, keys.UNIQ, True))]
    stmts += [builder.module_builder.bind_key(name(key), k(builder, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(builder, 0)
    for key in spec.K_KEYS:
        total = builder.module_builder.operator_add(total, builder.module_builder.scope_use_key(name(key)))
    n = len(spec.K_KEYS)
    return builder.sequence(*stmts, yield_(builder, builder.equal(total, k(builder, n * (n + 1) // 2))))


def _k2_fields(builder):
    """A K (key i holding i + 1) read field by field, then one field assigned."""
    fields = [(key, k(builder, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(builder, 0)
    for key in spec.K_KEYS:
        total = builder.module_builder.operator_add(
            total, builder.module_builder.field(builder.use("kr"), keys.key_expr(builder, key, True))
        )
    n = len(spec.K_KEYS)
    moved = keys.key_expr(builder, spec.K_KEYS[2], True)
    return builder.sequence(
        builder.let("kr", builder.module_builder.as_(keys.rec_of(builder, fields, True), op(builder, "K"))),
        builder.let("sum", total),
        builder.module_builder.set(builder.module_builder.field(builder.use("kr"), moved), k(builder, 10)),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.use("sum"), k(builder, n * (n + 1) // 2)),
                builder.equal(builder.module_builder.field(builder.use("kr"), moved), k(builder, 10)),
            ),
        ),
    )


def _k3_tuple(builder):
    """A tuple literal and a record keyed 1 then 0 both cast to T2 (keys 0, 1), read by index."""
    return builder.sequence(
        builder.let("ta", builder.module_builder.as_(builder.tuple(k(builder, 1), k(builder, 2)), op(builder, "T2"))),
        builder.let(
            "tb",
            builder.module_builder.as_(
                keys.rec_of(builder, [(1, k(builder, 4)), (0, k(builder, 3))], True), op(builder, "T2")
            ),
        ),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.module_builder.field(builder.use("ta"), builder.number(1)), k(builder, 2)),
                builder.equal(builder.module_builder.field(builder.use("tb"), builder.number(0)), k(builder, 3)),
            ),
        ),
    )


def _k4_convert(builder):
    """A K (key i holding i + 1) cast to K2, and a T2 cast to T2b: every field arrives under its key."""
    fields = [(key, k(builder, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(builder, 0)
    for key in spec.K_KEYS:
        total = builder.module_builder.operator_add(
            total, builder.module_builder.field(builder.use("kb"), keys.key_expr(builder, key, True))
        )
    n = len(spec.K_KEYS)
    return builder.sequence(
        builder.let("ka", builder.module_builder.as_(keys.rec_of(builder, fields, True), op(builder, "K"))),
        builder.let("kb", builder.module_builder.as_(builder.use("ka"), op(builder, "K2"))),
        builder.let("ta", builder.module_builder.as_(builder.tuple(k(builder, 1), k(builder, 2)), op(builder, "T2"))),
        builder.let("tb", builder.module_builder.as_(builder.use("ta"), op(builder, "T2b"))),
        yield_(
            builder,
            both(
                builder,
                builder.equal(total, k(builder, n * (n + 1) // 2)),
                both(
                    builder,
                    builder.equal(
                        builder.module_builder.field(builder.use("kb"), keys.key_expr(builder, spec.K_KEYS[2], True)),
                        k(builder, 3),
                    ),
                    builder.equal(builder.module_builder.field(builder.use("tb"), builder.number(1)), k(builder, 2)),
                ),
            ),
        ),
    )


def _k6_union(builder):
    """Each variant of KU (key i) made over i + 1, then matched over every variant: only its own case adds the
    payload (any other adds 100)."""
    d = op(builder, "KU")
    stmts = [builder.let("got", k(builder, 0))]
    for i, key in enumerate(spec.K_KEYS):
        value = builder.module_builder.as_(
            builder.call(builder.module_builder.field(d, keys.key_expr(builder, key, True)), k(builder, i + 1)),
            builder.field(d, "type"),
        )
        cases = [
            (
                keys.key_expr(builder, case_key, True),
                builder.module_builder.set(
                    builder.use("got"),
                    builder.module_builder.operator_add(
                        builder.use("got"), builder.use("pl") if case_key is key else k(builder, 100)
                    ),
                ),
            )
            for case_key in spec.K_KEYS
        ]
        stmts.append(builder.module_builder.match_of(value, builder.module_builder.string("pl"), cases, None))
    n = len(spec.K_KEYS)
    stmts.append(yield_(builder, builder.equal(builder.use("got"), k(builder, n * (n + 1) // 2))))
    return builder.sequence(*stmts)


# --- D: data structures ---


def _p(builder, x, y):
    return builder.module_builder.as_(
        builder.record(builder.entry("x", k(builder, x)), builder.entry("y", k(builder, y))), op(builder, "P")
    )


def _p_of(builder, x, y):
    return builder.module_builder.as_(builder.record(builder.entry("x", x), builder.entry("y", y)), op(builder, "P"))


def _d2_nested(builder):
    q = builder.module_builder.as_(
        builder.record(builder.entry("p", _p(builder, 1, 2)), builder.entry("z", k(builder, 3))), op(builder, "Q")
    )
    return builder.sequence(
        builder.let("q", q), yield_(builder, builder.equal(builder.field(builder.use("q"), "p", "y"), k(builder, 2)))
    )


def _d4_set(builder):
    return builder.sequence(
        builder.let("p", _p(builder, 1, 2)),
        builder.module_builder.set(builder.field(builder.use("p"), "x"), k(builder, 5)),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.field(builder.use("p"), "x"), k(builder, 5)),
                builder.equal(builder.field(builder.use("p"), "y"), k(builder, 2)),
            ),
        ),
    )


def _d10_some(builder, a):
    """`O.some(p.x)` of a struct local `p` (`x` is `a`, the field after it 100): a labeled block's value."""
    some = builder.call(builder.field(op(builder, "O"), "some"), builder.field(builder.use("p"), "x"))
    return builder.module_builder.labeled(
        "o",
        builder.sequence(
            builder.let("p", _p_of(builder, a, k(builder, 100))), builder.module_builder.return_to("o", some)
        ),
    )


def _d10_matched(value):
    """The option `value(e)` matched as it is (bound to no local): its payload must be the field alone, not the
    struct's memory from the field on."""

    def gen(builder):
        return builder.sequence(
            builder.let("got", k(builder, 0)),
            builder.match_of(
                value(builder),
                "pl",
                None,
                builder.entry("some", builder.module_builder.set(builder.use("got"), builder.use("pl"))),
                builder.entry("none", builder.module_builder.set(builder.use("got"), k(builder, 1))),
            ),
            yield_(builder, builder.equal(builder.use("got"), k(builder, 3))),
        )

    return gen


def _matched(decl, typed, first, variant, payload, want):
    """A value of the declared type `decl` made by its constructor `variant` (over the const `payload`, or `()`),
    cast to the declaration's `type` when `typed` (a union), matched into `got`: the payload under its `first`
    variant, 1 under `none`; the check compares `got` with `want`."""

    def gen(builder):
        d = op(builder, decl)
        value = builder.call(builder.field(d, variant), builder.tuple() if payload is None else k(builder, payload))
        if typed:
            value = builder.module_builder.as_(value, builder.field(d, "type"))
        return builder.sequence(
            builder.let("a", value),
            builder.let("got", k(builder, 0)),
            builder.match_of(
                builder.use("a"),
                "pl",
                None,
                builder.entry(first, builder.module_builder.set(builder.use("got"), builder.use("pl"))),
                builder.entry("none", builder.module_builder.set(builder.use("got"), k(builder, 1))),
            ),
            yield_(builder, builder.equal(builder.use("got"), k(builder, want))),
        )

    return gen


def _node(builder, v, next_):
    return builder.module_builder.as_(
        builder.record(builder.entry("v", k(builder, v)), builder.entry("next", next_)), op(builder, "Node")
    )


def _d8_sum(builder):
    mb = builder.module_builder
    some = lambda v: builder.call(builder.field(op(builder, "ON"), "some"), v)  # noqa: E731
    step = builder.match_of(
        builder.use("cur"),
        "n",
        None,
        builder.entry(
            "some",
            builder.sequence(
                mb.set(builder.use("s"), mb.operator_add(builder.use("s"), builder.field(builder.use("n"), "v"))),
                mb.set(builder.use("cur"), builder.field(builder.use("n"), "next")),
            ),
        ),
        builder.entry("none", mb.return_label("l")),
    )
    return builder.sequence(
        builder.let("n3", _node(builder, 3, builder.call(builder.field(op(builder, "ON"), "none"), builder.tuple()))),
        builder.let("n2", _node(builder, 2, some(builder.use("n3")))),
        builder.let("n1", _node(builder, 1, some(builder.use("n2")))),
        builder.let("s", k(builder, 0)),
        builder.let("cur", some(builder.use("n1"))),
        mb.labeled("l", mb.loop(step)),
        yield_(builder, builder.equal(builder.use("s"), k(builder, 6))),
    )


def _d9_walk(builder):
    b = builder.module_builder.as_(
        builder.record(
            builder.entry("v", k(builder, 2)),
            builder.entry("a", builder.call(builder.field(op(builder, "OA"), "none"), builder.tuple())),
        ),
        op(builder, "B"),
    )
    a = builder.module_builder.as_(
        builder.record(
            builder.entry("v", k(builder, 1)),
            builder.entry("b", builder.call(builder.field(op(builder, "OB"), "some"), builder.use("b"))),
        ),
        op(builder, "A"),
    )
    across = builder.match_of(
        builder.field(builder.use("a"), "b"),
        "x",
        None,
        builder.entry("some", builder.field(builder.use("x"), "v")),
        builder.entry("none", k(builder, 0)),
    )
    return builder.sequence(
        builder.let("b", b),
        builder.let("a", a),
        yield_(
            builder,
            builder.equal(
                builder.module_builder.operator_add(builder.field(builder.use("a"), "v"), across), k(builder, 3)
            ),
        ),
    )


# --- O: interfaces ---


def _via(builder, impl):
    """`S.val(<impl>.new(3))`: the method called through the interface on an implementation's value."""
    return builder.call(
        builder.field(op(builder, "S"), "val"),
        builder.tuple(builder.call(builder.field(op(builder, impl), "new"), k(builder, 3))),
    )


# --- X: type safety (accepted form, rejected form) ---


def _x12(cond):
    def gen(builder):
        return builder.sequence(
            builder.let("x", k(builder, 0)),
            builder.if_only(cond(builder), builder.module_builder.set(builder.use("x"), k(builder, 1))),
            yield_(builder, builder.equal(builder.use("x"), k(builder, 1))),
        )

    return gen


def _x13(with_else):
    def gen(builder):
        cond = builder.module_builder.operator_lt(k(builder, 2), k(builder, 3))
        valued = (
            builder.if_else(cond, k(builder, 1), k(builder, 2)) if with_else else builder.if_only(cond, k(builder, 1))
        )
        return builder.sequence(
            builder.let("v", valued), yield_(builder, builder.equal(builder.use("v"), k(builder, 1)))
        )

    return gen


def _x14(method):
    """A run-time value of `s` to the narrower `d`: by `method` (accepted), or by `as` (rejected)."""

    def gen(builder):
        x = builder.use("x")
        narrowed = (
            builder.module_builder.as_(x, op(builder, "d"))
            if method is None
            else builder.call_method(x, method, op(builder, "d"))
        )
        return builder.sequence(
            builder.let("x", k(builder, 5, "s")), yield_(builder, builder.equal(narrowed, k(builder, 5, "d")))
        )

    return gen


def _x4_plus(constant):
    """`(1 as t) + constant`: the constant takes `t`'s type, so it must fit it."""
    return lambda builder: builder.equal(
        builder.module_builder.operator_add(k(builder, 1), constant(builder)), k(builder, 2)
    )


_x4_plus_one = _x4_plus(lambda builder: builder.number(1))


def _cmp(builder):
    """A value of the bool type made without a bool constant."""
    return builder.module_builder.operator_lt(k(builder, 1), k(builder, 2))


def _x10(variant):
    def gen(builder):
        u = op(builder, "U")
        value = builder.module_builder.as_(
            builder.call(builder.field(u, variant), k(builder, 7)), builder.field(u, "type")
        )
        got = builder.match_of(
            builder.use("a"), "pl", None, builder.entry("num", builder.use("pl")), builder.entry("none", k(builder, 1))
        )
        return builder.sequence(builder.let("a", value), yield_(builder, builder.equal(got, k(builder, 7))))

    return gen


def _x11(exhaustive):
    def gen(builder):
        u = op(builder, "U")
        branches = [builder.entry("num", builder.module_builder.set(builder.use("got"), builder.use("pl")))]
        if exhaustive:
            branches.append(builder.entry("none", builder.module_builder.set(builder.use("got"), k(builder, 1))))
        return builder.sequence(
            builder.let(
                "a",
                builder.module_builder.as_(
                    builder.call(builder.field(u, "num"), k(builder, 7)), builder.field(u, "type")
                ),
            ),
            builder.let("got", k(builder, 0)),
            builder.match_of(builder.use("a"), "pl", None, *branches),
            yield_(builder, builder.equal(builder.use("got"), k(builder, 7))),
        )

    return gen


def _x16(good):
    def gen(builder):
        value = k(builder, 2) if good else _cmp(builder)
        return builder.sequence(
            builder.let("x", k(builder, 1)),
            builder.module_builder.set(builder.use("x"), value),
            yield_(builder, builder.equal(builder.use("x"), k(builder, 2))),
        )

    return gen


def _same(builder):
    return builder.equal(k(builder, 1), k(builder, 1))


GENS = {
    "n1_eq": lambda builder: builder.equal(k(builder, 5), k(builder, 5)),
    "n1_ne": lambda builder: builder.module_builder.operator_ne(k(builder, 5), k(builder, 6)),
    "n1_local": lambda builder: builder.sequence(
        builder.let("x", k(builder, 5)), yield_(builder, builder.equal(builder.use("x"), k(builder, 5)))
    ),
    "n2_add": lambda builder: _bin(builder, "add", 2, 3, 5),
    "n2_sub": lambda builder: _bin(builder, "sub", 5, 3, 2),
    "n2_mul": lambda builder: _bin(builder, "mul", 2, 3, 6),
    "n2_neg": lambda builder: builder.equal(
        builder.module_builder.operator_add(builder.module_builder.operator_neg(k(builder, 2)), k(builder, 5)),
        k(builder, 3),
    ),
    "n2_group_mul": lambda builder: builder.equal(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(k(builder, 2), k(builder, 3)), k(builder, 4)
        ),
        k(builder, 20),
    ),
    "n2_group_add": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            k(builder, 2), builder.module_builder.operator_mul(k(builder, 3), k(builder, 4))
        ),
        k(builder, 14),
    ),
    "n2_sub_left": lambda builder: builder.equal(
        builder.module_builder.operator_sub(
            builder.module_builder.operator_sub(k(builder, 10), k(builder, 4)), k(builder, 3)
        ),
        k(builder, 3),
    ),
    "n2_sub_right": lambda builder: builder.equal(
        builder.module_builder.operator_sub(
            k(builder, 10), builder.module_builder.operator_sub(k(builder, 4), k(builder, 3))
        ),
        k(builder, 9),
    ),
    "n2_neg_group": lambda builder: builder.equal(
        builder.module_builder.operator_add(
            builder.module_builder.operator_neg(builder.module_builder.operator_add(k(builder, 2), k(builder, 3))),
            k(builder, 10),
        ),
        k(builder, 5),
    ),
    "n3_div": lambda builder: _bin(builder, "div", 6, 2, 3),
    "n3_int": lambda builder: _bin(builder, "div", 7, 2, 3),
    "n4_eq": lambda builder: builder.equal(k(builder, 2), k(builder, 2)),
    "n4_ne": lambda builder: builder.module_builder.operator_ne(k(builder, 2), k(builder, 3)),
    "n4_lt": lambda builder: builder.module_builder.operator_lt(k(builder, 2), k(builder, 3)),
    "n4_le": lambda builder: builder.module_builder.operator_le(k(builder, 3), k(builder, 3)),
    "n4_gt": lambda builder: builder.module_builder.operator_gt(k(builder, 3), k(builder, 2)),
    "n4_ge": lambda builder: builder.module_builder.operator_ge(k(builder, 3), k(builder, 3)),
    "n4_not_lt": lambda builder: builder.not_(builder.module_builder.operator_lt(k(builder, 3), k(builder, 2))),
    "n4_le_lt": lambda builder: _cmp_k(builder, "le", 2, 3),
    "n4_ge_gt": lambda builder: _cmp_k(builder, "ge", 3, 2),
    "n4_neg_lt": lambda builder: _cmp_k(builder, "lt", -2, 1),
    "n4_neg_gt": lambda builder: _cmp_k(builder, "gt", -1, -2),
    "n4_cond": _n4_cond,
    "n5_wrap": _conv("wrap"),
    "n5_to_float": _conv("to_float"),
    "n5_trunc": _conv("trunc"),
    "n6_const": lambda builder: builder.equal(k(builder, 2.5), k(builder, 2.5)),
    "n6_add": lambda builder: _bin(builder, "add", 1.5, 1, 2.5),
    "n6_div": lambda builder: _bin(builder, "div", 5, 2, 2.5),
    "n6_lt": lambda builder: _cmp_k(builder, "lt", 2.5, 3),
    "n6_trunc": lambda builder: builder.equal(
        builder.call_method(k(builder, 2.5, "s"), "trunc", op(builder, "d")), k(builder, 2, "d")
    ),
    "n7_add": _n7_mixed("add", 2, 3, "s", "d", 5),
    "n7_sub": _n7_mixed("sub", 5, 2, "d", "s", 3),
    "n7_lt": lambda builder: builder.module_builder.operator_lt(k(builder, 2, "s"), k(builder, 3, "d")),
    "n7_const": _n7_const(
        lambda builder, x: _n7_set(builder, x, builder.module_builder.operator_add(x, builder.number(1)))
    ),
    "n7_const_left": _n7_const(
        lambda builder, x: _n7_set(builder, x, builder.module_builder.operator_add(builder.number(1), x))
    ),
    "n7_const_lt": _n7_const(
        lambda builder, x: yield_(builder, builder.module_builder.operator_lt(x, builder.number(3)))
    ),
    "i1_mod": lambda builder: _bin(builder, "mod", 7, 2, 1),
    "i2_and": lambda builder: _bin(builder, "and", 6, 3, 2),
    "i2_or": lambda builder: _bin(builder, "or", 6, 3, 7),
    "i2_xor": lambda builder: _bin(builder, "xor", 6, 3, 5),
    "i2_not": lambda builder: builder.equal(builder.module_builder.operator_bit_not(k(builder, 6)), k(builder, -7)),
    "i3_shl": lambda builder: _bin(builder, "shl", 3, 2, 12),
    "i3_shr": lambda builder: _bin(builder, "shr", 12, 2, 3),
    "i3_ushr": lambda builder: _bin(builder, "ushr", 12, 2, 3),
    "u1_gt": lambda builder: _cmp_k(builder, "gt", 200, 100),
    "u1_div": lambda builder: _bin(builder, "div", 200, 2, 100),
    "u1_shr": lambda builder: _bin(builder, "shr", 200, 1, 100),
    "u1_sub": lambda builder: _bin(builder, "sub", 250, 50, 200),
    "b1_true": lambda builder: kb(builder, True),
    "b1_not_false": lambda builder: builder.not_(kb(builder, False)),
    "b1_eq": lambda builder: builder.equal(kb(builder, True), kb(builder, True)),
    "b1_ne": lambda builder: builder.module_builder.operator_ne(kb(builder, True), kb(builder, False)),
    "b2_and": lambda builder: builder.not_(builder.module_builder.operator_and(kb(builder, True), kb(builder, False))),
    "b2_or": lambda builder: builder.module_builder.operator_or(kb(builder, False), kb(builder, True)),
    "b2_not": lambda builder: builder.not_(builder.not_(kb(builder, True))),
    "b2_and_skips": _short("and", False, 0),
    "b2_and_runs": _short("and", True, 1),
    "b2_or_skips": _short("or", True, 0),
    "b2_or_runs": _short("or", False, 1),
    "b3_set": lambda builder: builder.sequence(
        builder.let("x", k(builder, 1)),
        builder.module_builder.set(
            builder.use("x"), builder.module_builder.operator_add(builder.use("x"), k(builder, 1))
        ),
        yield_(builder, builder.equal(builder.use("x"), k(builder, 2))),
    ),
    "c1_valued": lambda builder: builder.sequence(
        builder.let(
            "v",
            builder.if_else(
                builder.module_builder.operator_lt(k(builder, 2), k(builder, 3)), k(builder, 1), k(builder, 2)
            ),
        ),
        yield_(builder, builder.equal(builder.use("v"), k(builder, 1))),
    ),
    "b3_bool": _b3_bool,
    "c1_stmt": _c1_stmt,
    "c1_chain": _c1_chain,
    "c2_loop": _c2_loop,
    "c3_skip": _c3_skip,
    "c4_nested": _c4_nested,
    "c5_block": _c5_block,
    "c6_find": lambda builder: builder.equal(call(builder, "find", k(builder, 10)), k(builder, 4)),
    "c6_find_body": _c6_find,
    "c7_near": lambda builder: builder.equal(call(builder, "leave", k(builder, 5)), k(builder, 105)),
    "c7_mid": lambda builder: builder.equal(call(builder, "leave", k(builder, 15)), k(builder, 1)),
    "c7_far": lambda builder: builder.equal(call(builder, "leave", k(builder, 25)), k(builder, 2)),
    "c7_leave_body": _c7_leave,
    "c7_loop_near": lambda builder: builder.equal(call(builder, "spin", k(builder, 5)), k(builder, 105)),
    "c7_loop_far": lambda builder: builder.equal(call(builder, "spin", k(builder, 25)), k(builder, 2)),
    "c7_spin_body": _c7_spin,
    "f1_zero": lambda builder: builder.equal(call(builder, "zero"), k(builder, 7)),
    "f1_one": lambda builder: builder.equal(call(builder, "one", k(builder, 2)), k(builder, 3)),
    "f1_three": lambda builder: builder.equal(
        call(builder, "three", k(builder, 1), k(builder, 2), k(builder, 3)), k(builder, 6)
    ),
    "f1_zero_body": lambda builder: k(builder, 7),
    "f1_one_body": _one,
    "f1_three_body": lambda builder: builder.module_builder.operator_add(
        builder.module_builder.operator_add(op(builder, "a"), op(builder, "b2")), op(builder, "c")
    ),
    "f1_pick_true": lambda builder: builder.equal(
        call(builder, "pick", builder.module_builder.operator_lt(k(builder, 1), k(builder, 2)), k(builder, 4)),
        k(builder, 4),
    ),
    "f1_pick_false": lambda builder: builder.equal(
        call(builder, "pick", builder.module_builder.operator_gt(k(builder, 1), k(builder, 2)), k(builder, 4)),
        k(builder, 5),
    ),
    "f1_pick_body": _pick,
    "f2_call": lambda builder: builder.sequence(call(builder, "noop", k(builder, 1)), yield_(builder, _same(builder))),
    "f2_noop_body": lambda builder: builder.sequence(
        builder.let("x", builder.module_builder.operator_add(op(builder, "a"), k(builder, 1)))
    ),
    "f3_fact": lambda builder: builder.equal(call(builder, "fact", k(builder, 5)), k(builder, 120)),
    "f3_fact_body": _f3_fact,
    "f4_even": lambda builder: call(builder, "even", k(builder, 6)),
    "f4_odd": lambda builder: call(builder, "odd", k(builder, 7)),
    "f4_even_body": _parity(True, "odd"),
    "f4_odd_body": _parity(False, "even"),
    "d1_read": lambda builder: builder.sequence(
        builder.let("p", _p(builder, 1, 2)),
        yield_(
            builder,
            both(
                builder,
                builder.equal(builder.field(builder.use("p"), "x"), k(builder, 1)),
                builder.equal(builder.field(builder.use("p"), "y"), k(builder, 2)),
            ),
        ),
    ),
    "d2_nested": _d2_nested,
    "d3_swap": lambda builder: builder.equal(
        builder.field(call(builder, "swap", _p(builder, 1, 2)), "x"), k(builder, 2)
    ),
    "d3_swap_body": lambda builder: _p_of(
        builder, builder.field(op(builder, "p"), "y"), builder.field(op(builder, "p"), "x")
    ),
    "d4_set": _d4_set,
    "d5_tuple": lambda builder: builder.sequence(
        builder.let("tp", builder.tuple(k(builder, 1), k(builder, 2))),
        yield_(
            builder, builder.equal(builder.module_builder.field(builder.use("tp"), builder.number(1)), k(builder, 2))
        ),
    ),
    "k1_bind": _k1_bind,
    "k2_fields": _k2_fields,
    "k3_tuple": _k3_tuple,
    "k4_convert": _k4_convert,
    "k5_call": lambda builder: builder.sequence(
        builder.let("ta", builder.module_builder.as_(builder.tuple(k(builder, 3), k(builder, 4)), op(builder, "T2"))),
        yield_(
            builder,
            both(
                builder,
                builder.equal(call(builder, "first", builder.use("ta")), k(builder, 3)),
                builder.equal(call(builder, "add", builder.use("ta")), k(builder, 7)),
            ),
        ),
    ),
    "k6_union": _k6_union,
    "k5_first_body": lambda builder: builder.module_builder.field(op(builder, "p"), builder.number(0)),
    "k5_add_body": lambda builder: builder.module_builder.operator_add(op(builder, "a"), op(builder, "b")),
    "d6_payload": _matched("U", True, "num", "num", 7, 7),
    "d6_empty": _matched("U", True, "num", "none", None, 1),
    "d10_local": _d10_matched(lambda builder: _d10_some(builder, k(builder, 3))),
    "d10_returned": _d10_matched(lambda builder: call(builder, "some_x", k(builder, 3))),
    "d10_some_x_body": lambda builder: _d10_some(builder, op(builder, "a")),
    "d7_some": _matched("O", False, "some", "some", 9, 9),
    "d7_none": _matched("O", False, "some", "none", None, 1),
    "d8_sum": _d8_sum,
    "d9_walk": _d9_walk,
    "o1_twice": lambda builder: builder.equal(_via(builder, "A"), k(builder, 6)),
    "o1_plus": lambda builder: builder.equal(_via(builder, "B"), k(builder, 4)),
    "o1_A_val_body": lambda builder: builder.module_builder.operator_mul(op(builder, "inner"), k(builder, 2)),
    "o1_B_val_body": lambda builder: builder.module_builder.operator_add(op(builder, "inner"), k(builder, 1)),
    "x1_frac": _same,
    "x1_frac_bad": lambda builder: builder.equal(k(builder, 1.5), k(builder, 1)),
    "x2_neg": _same,
    "x2_neg_bad": lambda builder: builder.equal(k(builder, -1), k(builder, 1)),
    "x3_bool": _same,
    "x3_bool_bad": lambda builder: builder.equal(
        builder.module_builder.as_(builder.boolean(True), op(builder, "t")), k(builder, 1)
    ),
    "x3_str": _same,
    "x3_str_bad": lambda builder: builder.equal(
        builder.module_builder.as_(builder.string("1"), op(builder, "t")), k(builder, 1)
    ),
    "x3_num_bool": lambda builder: kb(builder, True),
    "x3_num_bool_bad": lambda builder: builder.module_builder.as_(builder.number(1), op(builder, "b")),
    "x4_add": lambda builder: builder.equal(
        builder.module_builder.operator_add(k(builder, 1, "s"), k(builder, 1, "s")), k(builder, 2, "s")
    ),
    "x4_add_bad": lambda builder: builder.equal(
        builder.module_builder.operator_add(k(builder, 1, "s"), k(builder, 1, "d")), k(builder, 2, "s")
    ),
    "x4_eq": lambda builder: builder.equal(k(builder, 1, "s"), k(builder, 1, "s")),
    "x4_eq_bad": lambda builder: builder.equal(k(builder, 1, "s"), k(builder, 1, "d")),
    "x4_lt": lambda builder: builder.module_builder.operator_lt(k(builder, 1, "s"), k(builder, 2, "s")),
    "x4_lt_bad": lambda builder: builder.module_builder.operator_lt(k(builder, 1, "s"), k(builder, 2, "d")),
    "x4_bool": lambda builder: builder.equal(
        builder.module_builder.operator_add(k(builder, 1), k(builder, 1)), k(builder, 2)
    ),
    "x4_bool_bad": lambda builder: builder.equal(
        builder.module_builder.operator_add(_cmp(builder), k(builder, 1)), k(builder, 2)
    ),
    "x4_frac": _x4_plus_one,
    "x4_frac_bad": _x4_plus(lambda builder: builder.number(1.5)),
    "x4_range": _x4_plus_one,
    "x4_range_bad": _x4_plus(lambda builder: op(builder, "k")),
    "x5_arg": lambda builder: builder.equal(call(builder, "one", k(builder, 1)), k(builder, 2)),
    "x5_arg_bad": lambda builder: builder.equal(call(builder, "one", _cmp(builder)), k(builder, 2)),
    "x5_one_body": _one,
    "x6_count": lambda builder: builder.equal(call(builder, "one", k(builder, 1)), k(builder, 2)),
    "x6_count_bad": lambda builder: builder.equal(call(builder, "one", k(builder, 1), k(builder, 2)), k(builder, 2)),
    "x6_one_body": _one,
    "x7_ret": lambda builder: builder.equal(call(builder, "r"), k(builder, 1)),
    "x7_r_body": lambda builder: k(builder, 1),
    "x7_r_body_bad": _cmp,
    "x8_missing": lambda builder: builder.equal(builder.field(_p(builder, 1, 2), "x"), k(builder, 1)),
    "x8_missing_bad": lambda builder: builder.equal(
        builder.field(
            builder.module_builder.as_(builder.record(builder.entry("x", k(builder, 1))), op(builder, "P")), "x"
        ),
        k(builder, 1),
    ),
    "x8_unknown": lambda builder: builder.equal(builder.field(_p(builder, 1, 2), "x"), k(builder, 1)),
    "x8_unknown_bad": lambda builder: builder.equal(
        builder.field(
            builder.module_builder.as_(
                builder.record(
                    builder.entry("x", k(builder, 1)),
                    builder.entry("y", k(builder, 2)),
                    builder.entry("w", k(builder, 3)),
                ),
                op(builder, "P"),
            ),
            "x",
        ),
        k(builder, 1),
    ),
    "x8_type": lambda builder: builder.equal(builder.field(_p(builder, 1, 2), "x"), k(builder, 1)),
    "x8_type_bad": lambda builder: builder.equal(
        builder.field(_p_of(builder, k(builder, 1), _cmp(builder)), "x"), k(builder, 1)
    ),
    "x9_field": lambda builder: builder.equal(builder.field(_p(builder, 1, 2), "y"), k(builder, 2)),
    "x9_field_bad": lambda builder: builder.equal(builder.field(_p(builder, 1, 2), "w"), k(builder, 2)),
    "x10_variant": _x10("num"),
    "x10_variant_bad": _x10("bogus"),
    "x11_match": _x11(True),
    "x11_match_bad": _x11(False),
    "x12_cond": _x12(lambda builder: builder.module_builder.operator_lt(k(builder, 2), k(builder, 3))),
    "x12_cond_bad": _x12(lambda builder: k(builder, 1)),
    "x13_no_else": _x13(True),
    "x13_no_else_bad": _x13(False),
    "x14_int": _x14("wrap"),
    "x14_int_bad": _x14(None),
    "x14_float": _x14("to_float"),
    "x14_float_bad": _x14(None),
    "x15_range": _same,
    "x15_range_bad": lambda builder: builder.equal(
        builder.module_builder.as_(op(builder, "k"), op(builder, "t")), k(builder, 1)
    ),
    "x16_set": _x16(True),
    "x16_set_bad": _x16(False),
}


def fn_export(case_id, fn):
    return case_id + "_" + fn.name + "_body"


def fn_ops(case_, fn):
    """The ops of a function's body const function: the case's declared types too."""
    return ["t", "b"] + [d.name for d in case_.decls] + [name for name, _ in fn.params] + list(fn.calls)


def method_export(case_id, impl, method):
    return case_id + "_" + impl + "_" + method + "_body"


METHOD_OPS = ["t", "inner"]


def bad_export(name):
    return name + "_bad"


def exports():
    """(export name, ops, block) of every const function."""
    out = []
    for case_ in spec.CASES:
        for c in case_.checks:
            out.append((c.name, c.ops, c.block))
            if c.bad:
                out.append((bad_export(c.name), c.ops, c.block))
        for fn in case_.fns:
            out.append((fn_export(case_.id, fn), fn_ops(case_, fn), False))
            if fn.bad:
                out.append((bad_export(fn_export(case_.id, fn)), fn_ops(case_, fn), False))
        for d in case_.decls:
            if d.kind == spec.IMPL:
                out.extend((method_export(case_.id, d.name, m), METHOD_OPS, False) for m, _ in d.members)
    return out


assert sorted(name for name, _, _ in exports()) == sorted(GENS), set(GENS) ^ {name for name, _, _ in exports()}


def module(builder):
    def code(name, is_block):
        return lambda: builder.module_builder.labeled(LABEL, GENS[name](builder)) if is_block else GENS[name](builder)

    return ops_module(builder, "matrix", [(name, ops, code(name, is_block)) for name, ops, is_block in exports()])
