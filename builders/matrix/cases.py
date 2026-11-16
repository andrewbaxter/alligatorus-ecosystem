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


def op(e, name):
    """The caller's op `name`, grafted into the check's code."""
    return graft(e, e.v("op_" + name))


def k(e, value, type_op="t"):
    """The const `value` as the type op `type_op`."""
    return e.mb.as_(e.n(value), op(e, type_op))


def kb(e, value):
    return e.mb.as_(e.b(value), op(e, "b"))


def call(e, fn, *args):
    """A call of the function op `fn`: no arguments as `()`, one as itself, more as a tuple."""
    if len(args) == 1:
        return e.call(op(e, fn), args[0])
    return e.call(op(e, fn), e.tup(*args))


def yield_(e, value):
    """Ends a block check with `value`, its result."""
    return e.mb.return_to(LABEL, value)


def _bin(e, name, a, b_, want):
    return e.eq(e.mb.operator_binary(name, k(e, a), k(e, b_)), k(e, want))


def _cmp_k(e, name, a, b_):
    """`a <name> b_` on two consts of `t`."""
    return e.mb.operator_binary(name, k(e, a), k(e, b_))


def both(e, a, b_):
    """`a` and `b_` without the `and` operator or a bool constant: `if a { b_ } else { a }`."""
    return e.if_else(a, b_, a)


def _incr(e, name):
    return e.mb.set(e.v(name), e.mb.operator_add(e.v(name), k(e, 1)))


# --- N: numeric (every numeric type, integer values) ---


def _n4_cond(e):
    return e.seq(
        e.let("x", k(e, 0)),
        e.if_else(e.mb.operator_lt(k(e, 2), k(e, 3)), e.mb.set(e.v("x"), k(e, 1)), e.mb.set(e.v("x"), k(e, 2))),
        yield_(e, e.eq(e.v("x"), k(e, 1))),
    )


def _conv(method):
    return lambda e: e.eq(e.call_m(k(e, 5, "s"), method, op(e, "d")), k(e, 5, "d"))


def _n7_mixed(name, a, b_, a_op, b_op, want):
    """`a <name> b_`, the operands of the types `a_op` and `b_op` (one holding the other), set into a local of the
    wider `d`: an operation over the two has its type."""

    def gen(e):
        return e.seq(
            e.let("y", k(e, 0, "d")),
            e.mb.set(e.v("y"), e.mb.operator_binary(name, k(e, a, a_op), k(e, b_, b_op))),
            yield_(e, e.eq(e.v("y"), k(e, want, "d"))),
        )

    return gen


def _n7_const(result):
    """A run-time `x` and a number constant, the result set into `x`'s own local: the constant takes `x`'s type."""

    def gen(e):
        return e.seq(e.let("x", k(e, 2)), result(e, e.v("x")))

    return gen


def _n7_set(e, x, value):
    return e.seq(e.mb.set(x, value), yield_(e, e.eq(x, k(e, 3))))


# --- B: bool and locals ---


def _short(which, left, want_count):
    """`left <which> (count += 1; true)`: the right operand runs only when `left` doesn't decide."""

    def gen(e):
        mb = e.mb
        right = mb.labeled("r", e.seq(_incr(e, "count"), mb.return_to("r", kb(e, True))))
        return e.seq(
            e.let("count", k(e, 0)),
            e.let("v", mb.operator_binary(which, kb(e, left), right)),
            yield_(e, e.eq(e.v("count"), k(e, want_count))),
        )

    return gen


# --- C: control flow ---


def _c1_chain(e):
    """`if .. else if .. else`: the middle branch taken."""
    mb = e.mb
    chain = e.if_else(
        mb.operator_gt(k(e, 2), k(e, 3)), k(e, 1), e.if_else(mb.operator_lt(k(e, 2), k(e, 3)), k(e, 2), k(e, 3))
    )
    return e.seq(e.let("v", chain), yield_(e, e.eq(e.v("v"), k(e, 2))))


def _b3_bool(e):
    """A bool local set from a comparison, negated, and read as a condition."""
    return e.seq(
        e.let("f", e.mb.operator_lt(k(e, 1), k(e, 2))),
        e.let("x", k(e, 0)),
        e.mb.set(e.v("f"), e.not_(e.v("f"))),
        e.if_else(e.v("f"), e.mb.set(e.v("x"), k(e, 1)), e.mb.set(e.v("x"), k(e, 2))),
        yield_(e, e.eq(e.v("x"), k(e, 2))),
    )


def _c1_stmt(e):
    return e.seq(
        e.let("x", k(e, 1)),
        e.if_only(e.mb.operator_lt(k(e, 2), k(e, 3)), e.mb.set(e.v("x"), k(e, 2))),
        e.if_only(e.mb.operator_gt(k(e, 2), k(e, 3)), e.mb.set(e.v("x"), k(e, 3))),
        yield_(e, e.eq(e.v("x"), k(e, 2))),
    )


def _c2_loop(e):
    """Sums 1..10 in a loop left by a labeled return."""
    mb = e.mb
    return e.seq(
        e.let("i", k(e, 1)),
        e.let("s", k(e, 0)),
        mb.labeled(
            "l",
            mb.loop(
                e.seq(
                    e.if_only(mb.operator_gt(e.v("i"), k(e, 10)), mb.return_label("l")),
                    mb.set(e.v("s"), mb.operator_add(e.v("s"), e.v("i"))),
                    _incr(e, "i"),
                )
            ),
        ),
        yield_(e, e.eq(e.v("s"), k(e, 55))),
    )


def _c3_skip(e):
    """Sums 1..10 but 5: the iteration for 5 leaves the loop body's labeled block early."""
    mb = e.mb
    return e.seq(
        e.let("i", k(e, 0)),
        e.let("s", k(e, 0)),
        mb.labeled(
            "l",
            mb.loop(
                mb.labeled(
                    "c",
                    e.seq(
                        _incr(e, "i"),
                        e.if_only(mb.operator_gt(e.v("i"), k(e, 10)), mb.return_label("l")),
                        e.if_only(e.eq(e.v("i"), k(e, 5)), mb.return_label("c")),
                        mb.set(e.v("s"), mb.operator_add(e.v("s"), e.v("i"))),
                    ),
                )
            ),
        ),
        yield_(e, e.eq(e.v("s"), k(e, 50))),
    )


def _c4_nested(e):
    """Nested loops; the inner one leaves the outer one with a value (the first i*10+j with i*j = 6)."""
    mb = e.mb
    found = e.if_only(
        e.eq(mb.operator_mul(e.v("i"), e.v("j")), k(e, 6)),
        mb.return_to("o", mb.operator_add(mb.operator_mul(e.v("i"), k(e, 10)), e.v("j"))),
    )
    inner = mb.labeled(
        "in", mb.loop(e.seq(e.if_only(mb.operator_gt(e.v("j"), k(e, 3)), mb.return_label("in")), found, _incr(e, "j")))
    )
    return e.seq(
        e.let("i", k(e, 1)),
        e.let("r", mb.labeled("o", mb.loop(e.seq(e.let("j", k(e, 1)), inner, _incr(e, "i"))))),
        yield_(e, e.eq(e.v("r"), k(e, 23))),
    )


def _c5_block(e):
    """A labeled block (not a loop) left early with a value."""
    mb = e.mb
    left = mb.labeled(
        "b",
        e.seq(e.if_only(mb.operator_gt(e.v("x"), k(e, 1)), mb.return_to("b", k(e, 10))), mb.return_to("b", k(e, 20))),
    )
    return e.seq(e.let("x", k(e, 2)), e.let("v", left), yield_(e, e.eq(e.v("v"), k(e, 10))))


def _c6_find(e):
    """The first i with i * i >= n, returned from inside the loop. An unlabeled `return` leaves its innermost block
    (the loop body), so the body is a labeled block the `return` names: its value is the function's return value."""
    mb = e.mb
    found = e.if_only(mb.operator_ge(mb.operator_mul(e.v("i"), e.v("i")), op(e, "n")), mb.return_to("f", e.v("i")))
    return mb.labeled("f", e.seq(e.let("i", k(e, 0)), mb.loop(e.seq(found, _incr(e, "i")))))


def _c7_leave(e):
    """`n + 100` for `n` under 10, else 1 under 20, else 2: the valued `if`'s else arm is an `if` whose branches
    both leave the function's labeled block (no value falls out of it)."""
    mb = e.mb
    n = op(e, "n")
    leave = e.if_else(mb.operator_lt(n, k(e, 20)), mb.return_to("f", k(e, 1)), mb.return_to("f", k(e, 2)))
    v = e.if_else(mb.operator_lt(n, k(e, 10)), n, leave)
    return mb.labeled("f", e.seq(e.let("v", v), mb.return_to("f", mb.operator_add(e.v("v"), k(e, 100)))))


def _c7_spin(e):
    """`n + 100` for `n` under 10, else 2: the valued `if`'s else arm is a loop its body's return leaves."""
    mb = e.mb
    n = op(e, "n")
    v = e.if_else(mb.operator_lt(n, k(e, 10)), n, mb.loop(mb.return_to("f", k(e, 2))))
    return mb.labeled("f", e.seq(e.let("v", v), mb.return_to("f", mb.operator_add(e.v("v"), k(e, 100)))))


# --- F: functions ---


def _f3_fact(e):
    mb = e.mb
    n = op(e, "n")
    return e.if_else(
        mb.operator_le(n, k(e, 1)), k(e, 1), mb.operator_mul(n, call(e, "fact", mb.operator_sub(n, k(e, 1))))
    )


def _parity(this_zero, other):
    def gen(e):
        n = op(e, "n")
        return e.if_else(e.eq(n, k(e, 0)), kb(e, this_zero), call(e, other, e.mb.operator_sub(n, k(e, 1))))

    return gen


def _one(e):
    return e.mb.operator_add(op(e, "a"), k(e, 1))


def _pick(e):
    """`a` when `c`, else `a + 1`."""
    return e.if_else(op(e, "c"), op(e, "a"), e.mb.operator_add(op(e, "a"), k(e, 1)))


# --- K: keys ---


def _k1_bind(e):
    """Each key names a binding (key i bound to i + 1); the bindings read back by their keys."""

    def name(key):
        return e.v("uk") if key is keys.UNIQ else keys.key_expr(e, key, True)

    stmts = [e.let("uk", keys.key_expr(e, keys.UNIQ, True))]
    stmts += [e.mb.bind_key(name(key), k(e, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(e, 0)
    for key in spec.K_KEYS:
        total = e.mb.operator_add(total, e.mb.scope_use_key(name(key)))
    n = len(spec.K_KEYS)
    return e.seq(*stmts, yield_(e, e.eq(total, k(e, n * (n + 1) // 2))))


def _k2_fields(e):
    """A K (key i holding i + 1) read field by field, then one field assigned."""
    fields = [(key, k(e, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(e, 0)
    for key in spec.K_KEYS:
        total = e.mb.operator_add(total, e.mb.field(e.v("kr"), keys.key_expr(e, key, True)))
    n = len(spec.K_KEYS)
    moved = keys.key_expr(e, spec.K_KEYS[2], True)
    return e.seq(
        e.let("kr", e.mb.as_(keys.rec_of(e, fields, True), op(e, "K"))),
        e.let("sum", total),
        e.mb.set(e.mb.field(e.v("kr"), moved), k(e, 10)),
        yield_(
            e,
            both(
                e,
                e.eq(e.v("sum"), k(e, n * (n + 1) // 2)),
                e.eq(e.mb.field(e.v("kr"), moved), k(e, 10)),
            ),
        ),
    )


def _k3_tuple(e):
    """A tuple literal and a record keyed 1 then 0 both cast to T2 (keys 0, 1), read by index."""
    return e.seq(
        e.let("ta", e.mb.as_(e.tup(k(e, 1), k(e, 2)), op(e, "T2"))),
        e.let("tb", e.mb.as_(keys.rec_of(e, [(1, k(e, 4)), (0, k(e, 3))], True), op(e, "T2"))),
        yield_(
            e,
            both(
                e,
                e.eq(e.mb.field(e.v("ta"), e.n(1)), k(e, 2)),
                e.eq(e.mb.field(e.v("tb"), e.n(0)), k(e, 3)),
            ),
        ),
    )


def _k4_convert(e):
    """A K (key i holding i + 1) cast to K2, and a T2 cast to T2b: every field arrives under its key."""
    fields = [(key, k(e, i + 1)) for i, key in enumerate(spec.K_KEYS)]
    total = k(e, 0)
    for key in spec.K_KEYS:
        total = e.mb.operator_add(total, e.mb.field(e.v("kb"), keys.key_expr(e, key, True)))
    n = len(spec.K_KEYS)
    return e.seq(
        e.let("ka", e.mb.as_(keys.rec_of(e, fields, True), op(e, "K"))),
        e.let("kb", e.mb.as_(e.v("ka"), op(e, "K2"))),
        e.let("ta", e.mb.as_(e.tup(k(e, 1), k(e, 2)), op(e, "T2"))),
        e.let("tb", e.mb.as_(e.v("ta"), op(e, "T2b"))),
        yield_(
            e,
            both(
                e,
                e.eq(total, k(e, n * (n + 1) // 2)),
                both(
                    e,
                    e.eq(e.mb.field(e.v("kb"), keys.key_expr(e, spec.K_KEYS[2], True)), k(e, 3)),
                    e.eq(e.mb.field(e.v("tb"), e.n(1)), k(e, 2)),
                ),
            ),
        ),
    )


def _k6_union(e):
    """Each variant of KU (key i) made over i + 1, then matched over every variant: only its own case adds the
    payload (any other adds 100)."""
    d = op(e, "KU")
    stmts = [e.let("got", k(e, 0))]
    for i, key in enumerate(spec.K_KEYS):
        value = e.mb.as_(e.call(e.mb.field(d, keys.key_expr(e, key, True)), k(e, i + 1)), e.fld(d, "type"))
        cases = [
            (
                keys.key_expr(e, case_key, True),
                e.mb.set(
                    e.v("got"),
                    e.mb.operator_add(e.v("got"), e.v("pl") if case_key is key else k(e, 100)),
                ),
            )
            for case_key in spec.K_KEYS
        ]
        stmts.append(e.mb.match_of(value, e.mb.str("pl"), cases, None))
    n = len(spec.K_KEYS)
    stmts.append(yield_(e, e.eq(e.v("got"), k(e, n * (n + 1) // 2))))
    return e.seq(*stmts)


# --- D: data structures ---


def _p(e, x, y):
    return e.mb.as_(e.rec(e.p("x", k(e, x)), e.p("y", k(e, y))), op(e, "P"))


def _p_of(e, x, y):
    return e.mb.as_(e.rec(e.p("x", x), e.p("y", y)), op(e, "P"))


def _d2_nested(e):
    q = e.mb.as_(e.rec(e.p("p", _p(e, 1, 2)), e.p("z", k(e, 3))), op(e, "Q"))
    return e.seq(e.let("q", q), yield_(e, e.eq(e.fld(e.v("q"), "p", "y"), k(e, 2))))


def _d4_set(e):
    return e.seq(
        e.let("p", _p(e, 1, 2)),
        e.mb.set(e.fld(e.v("p"), "x"), k(e, 5)),
        yield_(e, both(e, e.eq(e.fld(e.v("p"), "x"), k(e, 5)), e.eq(e.fld(e.v("p"), "y"), k(e, 2)))),
    )


def _d10_some(e, a):
    """`O.some(p.x)` of a struct local `p` (`x` is `a`, the field after it 100): a labeled block's value."""
    some = e.call(e.fld(op(e, "O"), "some"), e.fld(e.v("p"), "x"))
    return e.mb.labeled("o", e.seq(e.let("p", _p_of(e, a, k(e, 100))), e.mb.return_to("o", some)))


def _d10_matched(value):
    """The option `value(e)` matched as it is (bound to no local): its payload must be the field alone, not the
    struct's memory from the field on."""

    def gen(e):
        return e.seq(
            e.let("got", k(e, 0)),
            e.match_of(
                value(e),
                "pl",
                None,
                e.p("some", e.mb.set(e.v("got"), e.v("pl"))),
                e.p("none", e.mb.set(e.v("got"), k(e, 1))),
            ),
            yield_(e, e.eq(e.v("got"), k(e, 3))),
        )

    return gen


def _matched(decl, typed, first, variant, payload, want):
    """A value of the declared type `decl` made by its constructor `variant` (over the const `payload`, or `()`),
    cast to the declaration's `type` when `typed` (a union), matched into `got`: the payload under its `first`
    variant, 1 under `none`; the check compares `got` with `want`."""

    def gen(e):
        d = op(e, decl)
        value = e.call(e.fld(d, variant), e.tup() if payload is None else k(e, payload))
        if typed:
            value = e.mb.as_(value, e.fld(d, "type"))
        return e.seq(
            e.let("a", value),
            e.let("got", k(e, 0)),
            e.match_of(
                e.v("a"),
                "pl",
                None,
                e.p(first, e.mb.set(e.v("got"), e.v("pl"))),
                e.p("none", e.mb.set(e.v("got"), k(e, 1))),
            ),
            yield_(e, e.eq(e.v("got"), k(e, want))),
        )

    return gen


def _node(e, v, next_):
    return e.mb.as_(e.rec(e.p("v", k(e, v)), e.p("next", next_)), op(e, "Node"))


def _d8_sum(e):
    mb = e.mb
    some = lambda v: e.call(e.fld(op(e, "ON"), "some"), v)  # noqa: E731
    step = e.match_of(
        e.v("cur"),
        "n",
        None,
        e.p(
            "some",
            e.seq(
                mb.set(e.v("s"), mb.operator_add(e.v("s"), e.fld(e.v("n"), "v"))),
                mb.set(e.v("cur"), e.fld(e.v("n"), "next")),
            ),
        ),
        e.p("none", mb.return_label("l")),
    )
    return e.seq(
        e.let("n3", _node(e, 3, e.call(e.fld(op(e, "ON"), "none"), e.tup()))),
        e.let("n2", _node(e, 2, some(e.v("n3")))),
        e.let("n1", _node(e, 1, some(e.v("n2")))),
        e.let("s", k(e, 0)),
        e.let("cur", some(e.v("n1"))),
        mb.labeled("l", mb.loop(step)),
        yield_(e, e.eq(e.v("s"), k(e, 6))),
    )


def _d9_walk(e):
    b = e.mb.as_(e.rec(e.p("v", k(e, 2)), e.p("a", e.call(e.fld(op(e, "OA"), "none"), e.tup()))), op(e, "B"))
    a = e.mb.as_(e.rec(e.p("v", k(e, 1)), e.p("b", e.call(e.fld(op(e, "OB"), "some"), e.v("b")))), op(e, "A"))
    across = e.match_of(e.fld(e.v("a"), "b"), "x", None, e.p("some", e.fld(e.v("x"), "v")), e.p("none", k(e, 0)))
    return e.seq(
        e.let("b", b), e.let("a", a), yield_(e, e.eq(e.mb.operator_add(e.fld(e.v("a"), "v"), across), k(e, 3)))
    )


# --- O: interfaces ---


def _via(e, impl):
    """`S.val(<impl>.new(3))`: the method called through the interface on an implementation's value."""
    return e.call(e.fld(op(e, "S"), "val"), e.tup(e.call(e.fld(op(e, impl), "new"), k(e, 3))))


# --- X: type safety (accepted form, rejected form) ---


def _x12(cond):
    def gen(e):
        return e.seq(
            e.let("x", k(e, 0)),
            e.if_only(cond(e), e.mb.set(e.v("x"), k(e, 1))),
            yield_(e, e.eq(e.v("x"), k(e, 1))),
        )

    return gen


def _x13(with_else):
    def gen(e):
        cond = e.mb.operator_lt(k(e, 2), k(e, 3))
        valued = e.if_else(cond, k(e, 1), k(e, 2)) if with_else else e.if_only(cond, k(e, 1))
        return e.seq(e.let("v", valued), yield_(e, e.eq(e.v("v"), k(e, 1))))

    return gen


def _x14(method):
    """A run-time value of `s` to the narrower `d`: by `method` (accepted), or by `as` (rejected)."""

    def gen(e):
        x = e.v("x")
        narrowed = e.mb.as_(x, op(e, "d")) if method is None else e.call_m(x, method, op(e, "d"))
        return e.seq(e.let("x", k(e, 5, "s")), yield_(e, e.eq(narrowed, k(e, 5, "d"))))

    return gen


def _x4_plus(constant):
    """`(1 as t) + constant`: the constant takes `t`'s type, so it must fit it."""
    return lambda e: e.eq(e.mb.operator_add(k(e, 1), constant(e)), k(e, 2))


_x4_plus_one = _x4_plus(lambda e: e.n(1))


def _cmp(e):
    """A value of the bool type made without a bool constant."""
    return e.mb.operator_lt(k(e, 1), k(e, 2))


def _x10(variant):
    def gen(e):
        u = op(e, "U")
        value = e.mb.as_(e.call(e.fld(u, variant), k(e, 7)), e.fld(u, "type"))
        got = e.match_of(e.v("a"), "pl", None, e.p("num", e.v("pl")), e.p("none", k(e, 1)))
        return e.seq(e.let("a", value), yield_(e, e.eq(got, k(e, 7))))

    return gen


def _x11(exhaustive):
    def gen(e):
        u = op(e, "U")
        branches = [e.p("num", e.mb.set(e.v("got"), e.v("pl")))]
        if exhaustive:
            branches.append(e.p("none", e.mb.set(e.v("got"), k(e, 1))))
        return e.seq(
            e.let("a", e.mb.as_(e.call(e.fld(u, "num"), k(e, 7)), e.fld(u, "type"))),
            e.let("got", k(e, 0)),
            e.match_of(e.v("a"), "pl", None, *branches),
            yield_(e, e.eq(e.v("got"), k(e, 7))),
        )

    return gen


def _x16(good):
    def gen(e):
        value = k(e, 2) if good else _cmp(e)
        return e.seq(e.let("x", k(e, 1)), e.mb.set(e.v("x"), value), yield_(e, e.eq(e.v("x"), k(e, 2))))

    return gen


def _same(e):
    return e.eq(k(e, 1), k(e, 1))


GENS = {
    "n1_eq": lambda e: e.eq(k(e, 5), k(e, 5)),
    "n1_ne": lambda e: e.mb.operator_ne(k(e, 5), k(e, 6)),
    "n1_local": lambda e: e.seq(e.let("x", k(e, 5)), yield_(e, e.eq(e.v("x"), k(e, 5)))),
    "n2_add": lambda e: _bin(e, "add", 2, 3, 5),
    "n2_sub": lambda e: _bin(e, "sub", 5, 3, 2),
    "n2_mul": lambda e: _bin(e, "mul", 2, 3, 6),
    "n2_neg": lambda e: e.eq(e.mb.operator_add(e.mb.operator_neg(k(e, 2)), k(e, 5)), k(e, 3)),
    "n2_group_mul": lambda e: e.eq(e.mb.operator_mul(e.mb.operator_add(k(e, 2), k(e, 3)), k(e, 4)), k(e, 20)),
    "n2_group_add": lambda e: e.eq(e.mb.operator_add(k(e, 2), e.mb.operator_mul(k(e, 3), k(e, 4))), k(e, 14)),
    "n2_sub_left": lambda e: e.eq(e.mb.operator_sub(e.mb.operator_sub(k(e, 10), k(e, 4)), k(e, 3)), k(e, 3)),
    "n2_sub_right": lambda e: e.eq(e.mb.operator_sub(k(e, 10), e.mb.operator_sub(k(e, 4), k(e, 3))), k(e, 9)),
    "n2_neg_group": lambda e: e.eq(
        e.mb.operator_add(e.mb.operator_neg(e.mb.operator_add(k(e, 2), k(e, 3))), k(e, 10)), k(e, 5)
    ),
    "n3_div": lambda e: _bin(e, "div", 6, 2, 3),
    "n3_int": lambda e: _bin(e, "div", 7, 2, 3),
    "n4_eq": lambda e: e.eq(k(e, 2), k(e, 2)),
    "n4_ne": lambda e: e.mb.operator_ne(k(e, 2), k(e, 3)),
    "n4_lt": lambda e: e.mb.operator_lt(k(e, 2), k(e, 3)),
    "n4_le": lambda e: e.mb.operator_le(k(e, 3), k(e, 3)),
    "n4_gt": lambda e: e.mb.operator_gt(k(e, 3), k(e, 2)),
    "n4_ge": lambda e: e.mb.operator_ge(k(e, 3), k(e, 3)),
    "n4_not_lt": lambda e: e.not_(e.mb.operator_lt(k(e, 3), k(e, 2))),
    "n4_le_lt": lambda e: _cmp_k(e, "le", 2, 3),
    "n4_ge_gt": lambda e: _cmp_k(e, "ge", 3, 2),
    "n4_neg_lt": lambda e: _cmp_k(e, "lt", -2, 1),
    "n4_neg_gt": lambda e: _cmp_k(e, "gt", -1, -2),
    "n4_cond": _n4_cond,
    "n5_wrap": _conv("wrap"),
    "n5_to_float": _conv("to_float"),
    "n5_trunc": _conv("trunc"),
    "n6_const": lambda e: e.eq(k(e, 2.5), k(e, 2.5)),
    "n6_add": lambda e: _bin(e, "add", 1.5, 1, 2.5),
    "n6_div": lambda e: _bin(e, "div", 5, 2, 2.5),
    "n6_lt": lambda e: _cmp_k(e, "lt", 2.5, 3),
    "n6_trunc": lambda e: e.eq(e.call_m(k(e, 2.5, "s"), "trunc", op(e, "d")), k(e, 2, "d")),
    "n7_add": _n7_mixed("add", 2, 3, "s", "d", 5),
    "n7_sub": _n7_mixed("sub", 5, 2, "d", "s", 3),
    "n7_lt": lambda e: e.mb.operator_lt(k(e, 2, "s"), k(e, 3, "d")),
    "n7_const": _n7_const(lambda e, x: _n7_set(e, x, e.mb.operator_add(x, e.n(1)))),
    "n7_const_left": _n7_const(lambda e, x: _n7_set(e, x, e.mb.operator_add(e.n(1), x))),
    "n7_const_lt": _n7_const(lambda e, x: yield_(e, e.mb.operator_lt(x, e.n(3)))),
    "i1_mod": lambda e: _bin(e, "mod", 7, 2, 1),
    "i2_and": lambda e: _bin(e, "and", 6, 3, 2),
    "i2_or": lambda e: _bin(e, "or", 6, 3, 7),
    "i2_xor": lambda e: _bin(e, "xor", 6, 3, 5),
    "i2_not": lambda e: e.eq(e.mb.operator_bit_not(k(e, 6)), k(e, -7)),
    "i3_shl": lambda e: _bin(e, "shl", 3, 2, 12),
    "i3_shr": lambda e: _bin(e, "shr", 12, 2, 3),
    "i3_ushr": lambda e: _bin(e, "ushr", 12, 2, 3),
    "u1_gt": lambda e: _cmp_k(e, "gt", 200, 100),
    "u1_div": lambda e: _bin(e, "div", 200, 2, 100),
    "u1_shr": lambda e: _bin(e, "shr", 200, 1, 100),
    "u1_sub": lambda e: _bin(e, "sub", 250, 50, 200),
    "b1_true": lambda e: kb(e, True),
    "b1_not_false": lambda e: e.not_(kb(e, False)),
    "b1_eq": lambda e: e.eq(kb(e, True), kb(e, True)),
    "b1_ne": lambda e: e.mb.operator_ne(kb(e, True), kb(e, False)),
    "b2_and": lambda e: e.not_(e.mb.operator_and(kb(e, True), kb(e, False))),
    "b2_or": lambda e: e.mb.operator_or(kb(e, False), kb(e, True)),
    "b2_not": lambda e: e.not_(e.not_(kb(e, True))),
    "b2_and_skips": _short("and", False, 0),
    "b2_and_runs": _short("and", True, 1),
    "b2_or_skips": _short("or", True, 0),
    "b2_or_runs": _short("or", False, 1),
    "b3_set": lambda e: e.seq(
        e.let("x", k(e, 1)),
        e.mb.set(e.v("x"), e.mb.operator_add(e.v("x"), k(e, 1))),
        yield_(e, e.eq(e.v("x"), k(e, 2))),
    ),
    "c1_valued": lambda e: e.seq(
        e.let("v", e.if_else(e.mb.operator_lt(k(e, 2), k(e, 3)), k(e, 1), k(e, 2))), yield_(e, e.eq(e.v("v"), k(e, 1)))
    ),
    "b3_bool": _b3_bool,
    "c1_stmt": _c1_stmt,
    "c1_chain": _c1_chain,
    "c2_loop": _c2_loop,
    "c3_skip": _c3_skip,
    "c4_nested": _c4_nested,
    "c5_block": _c5_block,
    "c6_find": lambda e: e.eq(call(e, "find", k(e, 10)), k(e, 4)),
    "c6_find_body": _c6_find,
    "c7_near": lambda e: e.eq(call(e, "leave", k(e, 5)), k(e, 105)),
    "c7_mid": lambda e: e.eq(call(e, "leave", k(e, 15)), k(e, 1)),
    "c7_far": lambda e: e.eq(call(e, "leave", k(e, 25)), k(e, 2)),
    "c7_leave_body": _c7_leave,
    "c7_loop_near": lambda e: e.eq(call(e, "spin", k(e, 5)), k(e, 105)),
    "c7_loop_far": lambda e: e.eq(call(e, "spin", k(e, 25)), k(e, 2)),
    "c7_spin_body": _c7_spin,
    "f1_zero": lambda e: e.eq(call(e, "zero"), k(e, 7)),
    "f1_one": lambda e: e.eq(call(e, "one", k(e, 2)), k(e, 3)),
    "f1_three": lambda e: e.eq(call(e, "three", k(e, 1), k(e, 2), k(e, 3)), k(e, 6)),
    "f1_zero_body": lambda e: k(e, 7),
    "f1_one_body": _one,
    "f1_three_body": lambda e: e.mb.operator_add(e.mb.operator_add(op(e, "a"), op(e, "b2")), op(e, "c")),
    "f1_pick_true": lambda e: e.eq(call(e, "pick", e.mb.operator_lt(k(e, 1), k(e, 2)), k(e, 4)), k(e, 4)),
    "f1_pick_false": lambda e: e.eq(call(e, "pick", e.mb.operator_gt(k(e, 1), k(e, 2)), k(e, 4)), k(e, 5)),
    "f1_pick_body": _pick,
    "f2_call": lambda e: e.seq(call(e, "noop", k(e, 1)), yield_(e, _same(e))),
    "f2_noop_body": lambda e: e.seq(e.let("x", e.mb.operator_add(op(e, "a"), k(e, 1)))),
    "f3_fact": lambda e: e.eq(call(e, "fact", k(e, 5)), k(e, 120)),
    "f3_fact_body": _f3_fact,
    "f4_even": lambda e: call(e, "even", k(e, 6)),
    "f4_odd": lambda e: call(e, "odd", k(e, 7)),
    "f4_even_body": _parity(True, "odd"),
    "f4_odd_body": _parity(False, "even"),
    "d1_read": lambda e: e.seq(
        e.let("p", _p(e, 1, 2)),
        yield_(e, both(e, e.eq(e.fld(e.v("p"), "x"), k(e, 1)), e.eq(e.fld(e.v("p"), "y"), k(e, 2)))),
    ),
    "d2_nested": _d2_nested,
    "d3_swap": lambda e: e.eq(e.fld(call(e, "swap", _p(e, 1, 2)), "x"), k(e, 2)),
    "d3_swap_body": lambda e: _p_of(e, e.fld(op(e, "p"), "y"), e.fld(op(e, "p"), "x")),
    "d4_set": _d4_set,
    "d5_tuple": lambda e: e.seq(
        e.let("tp", e.tup(k(e, 1), k(e, 2))), yield_(e, e.eq(e.mb.field(e.v("tp"), e.n(1)), k(e, 2)))
    ),
    "k1_bind": _k1_bind,
    "k2_fields": _k2_fields,
    "k3_tuple": _k3_tuple,
    "k4_convert": _k4_convert,
    "k5_call": lambda e: e.seq(
        e.let("ta", e.mb.as_(e.tup(k(e, 3), k(e, 4)), op(e, "T2"))),
        yield_(e, both(e, e.eq(call(e, "first", e.v("ta")), k(e, 3)), e.eq(call(e, "add", e.v("ta")), k(e, 7)))),
    ),
    "k6_union": _k6_union,
    "k5_first_body": lambda e: e.mb.field(op(e, "p"), e.n(0)),
    "k5_add_body": lambda e: e.mb.operator_add(op(e, "a"), op(e, "b")),
    "d6_payload": _matched("U", True, "num", "num", 7, 7),
    "d6_empty": _matched("U", True, "num", "none", None, 1),
    "d10_local": _d10_matched(lambda e: _d10_some(e, k(e, 3))),
    "d10_returned": _d10_matched(lambda e: call(e, "some_x", k(e, 3))),
    "d10_some_x_body": lambda e: _d10_some(e, op(e, "a")),
    "d7_some": _matched("O", False, "some", "some", 9, 9),
    "d7_none": _matched("O", False, "some", "none", None, 1),
    "d8_sum": _d8_sum,
    "d9_walk": _d9_walk,
    "o1_twice": lambda e: e.eq(_via(e, "A"), k(e, 6)),
    "o1_plus": lambda e: e.eq(_via(e, "B"), k(e, 4)),
    "o1_A_val_body": lambda e: e.mb.operator_mul(op(e, "inner"), k(e, 2)),
    "o1_B_val_body": lambda e: e.mb.operator_add(op(e, "inner"), k(e, 1)),
    "x1_frac": _same,
    "x1_frac_bad": lambda e: e.eq(k(e, 1.5), k(e, 1)),
    "x2_neg": _same,
    "x2_neg_bad": lambda e: e.eq(k(e, -1), k(e, 1)),
    "x3_bool": _same,
    "x3_bool_bad": lambda e: e.eq(e.mb.as_(e.b(True), op(e, "t")), k(e, 1)),
    "x3_str": _same,
    "x3_str_bad": lambda e: e.eq(e.mb.as_(e.s("1"), op(e, "t")), k(e, 1)),
    "x3_num_bool": lambda e: kb(e, True),
    "x3_num_bool_bad": lambda e: e.mb.as_(e.n(1), op(e, "b")),
    "x4_add": lambda e: e.eq(e.mb.operator_add(k(e, 1, "s"), k(e, 1, "s")), k(e, 2, "s")),
    "x4_add_bad": lambda e: e.eq(e.mb.operator_add(k(e, 1, "s"), k(e, 1, "d")), k(e, 2, "s")),
    "x4_eq": lambda e: e.eq(k(e, 1, "s"), k(e, 1, "s")),
    "x4_eq_bad": lambda e: e.eq(k(e, 1, "s"), k(e, 1, "d")),
    "x4_lt": lambda e: e.mb.operator_lt(k(e, 1, "s"), k(e, 2, "s")),
    "x4_lt_bad": lambda e: e.mb.operator_lt(k(e, 1, "s"), k(e, 2, "d")),
    "x4_bool": lambda e: e.eq(e.mb.operator_add(k(e, 1), k(e, 1)), k(e, 2)),
    "x4_bool_bad": lambda e: e.eq(e.mb.operator_add(_cmp(e), k(e, 1)), k(e, 2)),
    "x4_frac": _x4_plus_one,
    "x4_frac_bad": _x4_plus(lambda e: e.n(1.5)),
    "x4_range": _x4_plus_one,
    "x4_range_bad": _x4_plus(lambda e: op(e, "k")),
    "x5_arg": lambda e: e.eq(call(e, "one", k(e, 1)), k(e, 2)),
    "x5_arg_bad": lambda e: e.eq(call(e, "one", _cmp(e)), k(e, 2)),
    "x5_one_body": _one,
    "x6_count": lambda e: e.eq(call(e, "one", k(e, 1)), k(e, 2)),
    "x6_count_bad": lambda e: e.eq(call(e, "one", k(e, 1), k(e, 2)), k(e, 2)),
    "x6_one_body": _one,
    "x7_ret": lambda e: e.eq(call(e, "r"), k(e, 1)),
    "x7_r_body": lambda e: k(e, 1),
    "x7_r_body_bad": _cmp,
    "x8_missing": lambda e: e.eq(e.fld(_p(e, 1, 2), "x"), k(e, 1)),
    "x8_missing_bad": lambda e: e.eq(e.fld(e.mb.as_(e.rec(e.p("x", k(e, 1))), op(e, "P")), "x"), k(e, 1)),
    "x8_unknown": lambda e: e.eq(e.fld(_p(e, 1, 2), "x"), k(e, 1)),
    "x8_unknown_bad": lambda e: e.eq(
        e.fld(e.mb.as_(e.rec(e.p("x", k(e, 1)), e.p("y", k(e, 2)), e.p("w", k(e, 3))), op(e, "P")), "x"), k(e, 1)
    ),
    "x8_type": lambda e: e.eq(e.fld(_p(e, 1, 2), "x"), k(e, 1)),
    "x8_type_bad": lambda e: e.eq(e.fld(_p_of(e, k(e, 1), _cmp(e)), "x"), k(e, 1)),
    "x9_field": lambda e: e.eq(e.fld(_p(e, 1, 2), "y"), k(e, 2)),
    "x9_field_bad": lambda e: e.eq(e.fld(_p(e, 1, 2), "w"), k(e, 2)),
    "x10_variant": _x10("num"),
    "x10_variant_bad": _x10("bogus"),
    "x11_match": _x11(True),
    "x11_match_bad": _x11(False),
    "x12_cond": _x12(lambda e: e.mb.operator_lt(k(e, 2), k(e, 3))),
    "x12_cond_bad": _x12(lambda e: k(e, 1)),
    "x13_no_else": _x13(True),
    "x13_no_else_bad": _x13(False),
    "x14_int": _x14("wrap"),
    "x14_int_bad": _x14(None),
    "x14_float": _x14("to_float"),
    "x14_float_bad": _x14(None),
    "x15_range": _same,
    "x15_range_bad": lambda e: e.eq(e.mb.as_(op(e, "k"), op(e, "t")), k(e, 1)),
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


def module(e):
    def code(name, is_block):
        return lambda: e.mb.labeled(LABEL, GENS[name](e)) if is_block else GENS[name](e)

    return ops_module(e, "matrix", [(name, ops, code(name, is_block)) for name, ops, is_block in exports()])
