"""128-bit integers (Rust's `i128`, which jiff uses for nanosecond totals and rounding), target-specific
(spec.REPRESENTATIONS):

- `native`: the target's own 128-bit integer (llvm `i128`, js `bigint`): the bodies are its operators;
- `limbs`: where the target has none (dynamic), the struct `i128_limbs` of two's complement limbs: `hi` the
  signed upper 64 bits, `lo` the lower 64 bits as an i64 bit pattern. The bodies use wrapping i64 arithmetic (both
  targets wrap), unsigned comparisons of a limb as `(a ^ i64::MIN) < (b ^ i64::MIN)`, and the halves of a limb as
  `x & 0xffffffff` and `(x >> 32) & 0xffffffff`.

The core reaches i128 values only through these functions: an i128 is opaque to every other body. Like Rust's
operators they require their result to fit (`i128_div` and `i128_rem` a nonzero divisor, and not `i128::MIN / -1`);
jiff's uses never exceed them."""

from .spec import I64_MAX, I64_MIN, Case, option, representation_function, struct

LIMBS = struct("i128_limbs", ("hi", "i64"), ("lo", "i64"), representation="limbs")
OPTION_I64 = option("i64")

MASK_32 = 2**32 - 1


def _limbs(context, high, low):
    return context.new(LIMBS, hi=high, lo=low)


def _unsigned_less(context, left, right):
    """The unsigned comparison `left < right` of the i64 bit patterns `left()` and `right()` (thunks)."""
    return context.less(
        context.xor(left(), context.constant_i64(I64_MIN)), context.xor(right(), context.constant_i64(I64_MIN))
    )


def _half(context, value, upper):
    """The lower or upper 32 bits of the i64 `value()` (a thunk), as a non-negative i64."""
    return context.and_(
        context.shift_right(value(), context.constant_i64(32)) if upper else value(), context.constant_i64(MASK_32)
    )


def _parts(context, name, value):
    """Statements binding `<name>_hi` and `<name>_lo` to the limbs of the i128 `value()` (a thunk; the value is
    read per limb, not bound whole: a struct parameter doesn't bind as a local on every target)."""
    return [
        context.let(name + "_hi", context.get(value(), "hi")),
        context.let(name + "_lo", context.get(value(), "lo")),
    ]


def _limb_uses(context, name):
    return (lambda: context.use(name + "_hi")), (lambda: context.use(name + "_lo"))


def _negate_into(context, out, name):
    """Statements binding `<out>_hi`/`<out>_lo` to the negation of the limbs `<name>_hi`/`<name>_lo`."""
    high, low = _limb_uses(context, name)
    return [
        context.let(out + "_lo", context.subtract(context.constant_i64(0), low())),
        context.let(
            out + "_hi",
            context.if_(
                context.equal(low(), context.constant_i64(0)),
                context.subtract(context.constant_i64(0), high()),
                context.subtract(context.subtract(context.constant_i64(0), high()), context.constant_i64(1)),
            ),
        ),
    ]


def _subtract_into(context, out, left, right):
    """Statements setting the limb locals `<out>_hi`/`<out>_lo` (bound already) to `left - right` (limb names)."""
    left_high, left_low = _limb_uses(context, left)
    right_high, right_low = _limb_uses(context, right)
    return [
        context.let(
            out + "_borrow",
            context.if_(_unsigned_less(context, left_low, right_low), context.constant_i64(1), context.constant_i64(0)),
        ),
        context.set(context.use(out + "_lo"), context.subtract(left_low(), right_low())),
        context.set(
            context.use(out + "_hi"),
            context.subtract(context.subtract(left_high(), right_high()), context.use(out + "_borrow")),
        ),
    ]


def _multiply_high_unsigned(context, out, left, right):
    """Statements binding `out` to the upper 64 bits of the unsigned product of the i64 bit patterns `left()` and
    `right()`."""
    use = context.use
    return [
        context.let(out + "_x0", _half(context, left, False)),
        context.let(out + "_x1", _half(context, left, True)),
        context.let(out + "_y0", _half(context, right, False)),
        context.let(out + "_y1", _half(context, right, True)),
        context.let(out + "_p00", context.multiply(use(out + "_x0"), use(out + "_y0"))),
        context.let(out + "_p01", context.multiply(use(out + "_x0"), use(out + "_y1"))),
        context.let(out + "_p10", context.multiply(use(out + "_x1"), use(out + "_y0"))),
        context.let(out + "_p11", context.multiply(use(out + "_x1"), use(out + "_y1"))),
        context.let(
            out + "_mid",
            context.add(
                context.add(
                    _half(context, lambda: use(out + "_p00"), True), _half(context, lambda: use(out + "_p01"), False)
                ),
                _half(context, lambda: use(out + "_p10"), False),
            ),
        ),
        context.let(
            out,
            context.add(
                context.add(
                    context.add(use(out + "_p11"), _half(context, lambda: use(out + "_p01"), True)),
                    _half(context, lambda: use(out + "_p10"), True),
                ),
                _half(context, lambda: use(out + "_mid"), True),
            ),
        ),
    ]


def _less(context, left, right):
    """`left < right` of the limb names `left` and `right` (signed)."""
    left_high, left_low = _limb_uses(context, left)
    right_high, right_low = _limb_uses(context, right)
    return context.or_(
        context.less(left_high(), right_high()),
        context.and_(context.equal(left_high(), right_high()), _unsigned_less(context, left_low, right_low)),
    )


# --- conversions ---


def _from_i64_native(context):
    return context.return_(context.wrap(context.parameter("x"), "i128"))


def _from_i64_limbs(context):
    return context.return_(
        _limbs(context, context.shift_right(context.parameter("x"), context.constant_i64(63)), context.parameter("x"))
    )


representation_function("i128_from_i64", [("x", "i64")], "i128", {"native": _from_i64_native, "limbs": _from_i64_limbs})


def _to_i64_native(context):
    fits = context.and_(
        context.greater_or_equal(context.parameter("x"), context.wrap(context.constant_i64(I64_MIN), "i128")),
        context.less_or_equal(context.parameter("x"), context.wrap(context.constant_i64(I64_MAX), "i128")),
    )
    return context.return_(
        context.if_(
            fits, context.some(OPTION_I64, context.wrap(context.parameter("x"), "i64")), context.none(OPTION_I64)
        )
    )


def _to_i64_limbs(context):
    high, low = _limb_uses(context, "x")
    return context.sequence(
        *_parts(context, "x", lambda: context.parameter("x")),
        context.return_(
            context.if_(
                context.equal(high(), context.shift_right(low(), context.constant_i64(63))),
                context.some(OPTION_I64, low()),
                context.none(OPTION_I64),
            )
        ),
    )


representation_function("i128_to_i64", [("x", "i128")], OPTION_I64, {"native": _to_i64_native, "limbs": _to_i64_limbs})


def _as_i64_native(context):
    return context.return_(context.wrap(context.parameter("x"), "i64"))


def _as_i64_limbs(context):
    return context.return_(context.get(context.parameter("x"), "lo"))


# Rust's `x as i64` of an `x` that fits (like the operators, the result must fit: js's bigint doesn't wrap).
representation_function("i128_as_i64", [("x", "i128")], "i64", {"native": _as_i64_native, "limbs": _as_i64_limbs})


def _from_parts_native(context):
    """`hi * 2^64 + lo` with `lo` unsigned, by shifts of run-time values (no 128-bit constant)."""

    def wide(value):
        return context.wrap(value, "i128")

    upper = context.shift_left(
        context.shift_left(wide(context.parameter("hi")), context.constant(32, "i128")), context.constant(32, "i128")
    )
    low_upper = context.shift_left(
        wide(_half(context, lambda: context.parameter("lo"), True)), context.constant(32, "i128")
    )
    return context.return_(
        context.add(upper, context.add(low_upper, wide(_half(context, lambda: context.parameter("lo"), False))))
    )


def _from_parts_limbs(context):
    return context.return_(_limbs(context, context.parameter("hi"), context.parameter("lo")))


representation_function(
    "i128_from_parts",
    [("hi", "i64"), ("lo", "i64")],
    "i128",
    {"native": _from_parts_native, "limbs": _from_parts_limbs},
)


# --- arithmetic ---


def _binary(name, native_operator, limbs_body, return_type="i128"):
    """The function `i128_<name>(a, b)`: the native operator `native_operator`, or the statements
    `limbs_body(context)` over the limbs `a_hi`, `a_lo`, `b_hi`, `b_lo`."""

    def native(context):
        return context.return_(native_operator(context, context.parameter("a"), context.parameter("b")))

    def limbs(context):
        return context.sequence(
            *_parts(context, "a", lambda: context.parameter("a")),
            *_parts(context, "b", lambda: context.parameter("b")),
            *limbs_body(context),
        )

    representation_function(
        "i128_" + name, [("a", "i128"), ("b", "i128")], return_type, {"native": native, "limbs": limbs}
    )


def _add_limbs(context):
    left_high, left_low = _limb_uses(context, "a")
    right_high, right_low = _limb_uses(context, "b")
    return [
        context.let("lo", context.add(left_low(), right_low())),
        context.let(
            "carry",
            context.if_(
                _unsigned_less(context, lambda: context.use("lo"), left_low),
                context.constant_i64(1),
                context.constant_i64(0),
            ),
        ),
        context.return_(
            _limbs(
                context, context.add(context.add(left_high(), right_high()), context.use("carry")), context.use("lo")
            )
        ),
    ]


def _subtract_limbs(context):
    return [
        context.let("d_hi", context.constant_i64(0)),
        context.let("d_lo", context.constant_i64(0)),
        *_subtract_into(context, "d", "a", "b"),
        context.return_(_limbs(context, context.use("d_hi"), context.use("d_lo"))),
    ]


def _multiply_limbs(context):
    left_high, left_low = _limb_uses(context, "a")
    right_high, right_low = _limb_uses(context, "b")
    return [
        *_multiply_high_unsigned(context, "h", left_low, right_low),
        context.return_(
            _limbs(
                context,
                context.add(
                    context.add(context.use("h"), context.multiply(left_high(), right_low())),
                    context.multiply(left_low(), right_high()),
                ),
                context.multiply(left_low(), right_low()),
            )
        ),
    ]


_binary("add", lambda context, left, right: context.add(left, right), _add_limbs)
_binary("sub", lambda context, left, right: context.subtract(left, right), _subtract_limbs)
_binary("mul", lambda context, left, right: context.multiply(left, right), _multiply_limbs)


def _division_limbs(context, want):
    """Truncating division of the limbs `a` by `b`: the quotient (`want` "q") or remainder ("r"), by long
    division of the magnitudes (unsigned, so `i128::MIN`'s magnitude 2^127 is exact), one bit per step."""
    use = context.use
    left_high, _ = _limb_uses(context, "a")
    right_high, _ = _limb_uses(context, "b")

    def magnitude(out, name, negative):
        high, low = _limb_uses(context, name)
        return [
            context.let(out + "_hi", high()),
            context.let(out + "_lo", low()),
            context.if_(
                negative(),
                context.sequence(
                    *_negate_into(context, out + "n", name),
                    context.set(use(out + "_hi"), use(out + "n_hi")),
                    context.set(use(out + "_lo"), use(out + "n_lo")),
                ),
            ),
        ]

    def negative_left():
        return context.less(left_high(), context.constant_i64(0))

    def negative_right():
        return context.less(right_high(), context.constant_i64(0))

    def i():
        return use("i")

    def index_high():
        return context.subtract(i(), context.constant_i64(64))

    bit = context.if_(
        context.greater_or_equal(i(), context.constant_i64(64)),
        context.and_(context.shift_right(use("ua_hi"), index_high()), context.constant_i64(1)),
        context.and_(context.shift_right(use("ua_lo"), i()), context.constant_i64(1)),
    )
    # r >= ub, unsigned: ub's upper limb below r's, or equal with the lower limb not below
    remainder_high, remainder_low = _limb_uses(context, "r")
    divisor_high, divisor_low = _limb_uses(context, "ub")
    remainder_at_least_divisor = context.or_(
        _unsigned_less(context, divisor_high, remainder_high),
        context.and_(
            context.equal(remainder_high(), divisor_high()),
            context.not_(_unsigned_less(context, remainder_low, divisor_low)),
        ),
    )
    step = context.loop(
        "bits",
        context.if_(context.less(i(), context.constant_i64(0)), context.break_("bits")),
        context.set(
            use("r_hi"),
            context.or_(
                context.shift_left(use("r_hi"), context.constant_i64(1)),
                context.and_(context.shift_right(use("r_lo"), context.constant_i64(63)), context.constant_i64(1)),
            ),
        ),
        context.set(use("r_lo"), context.or_(context.shift_left(use("r_lo"), context.constant_i64(1)), bit)),
        context.if_(
            remainder_at_least_divisor,
            context.sequence(
                *_subtract_into(context, "r", "r", "ub"),
                context.if_(
                    context.greater_or_equal(i(), context.constant_i64(64)),
                    context.set(
                        use("q_hi"), context.or_(use("q_hi"), context.shift_left(context.constant_i64(1), index_high()))
                    ),
                    context.set(
                        use("q_lo"), context.or_(use("q_lo"), context.shift_left(context.constant_i64(1), i()))
                    ),
                ),
            ),
        ),
        context.set(use("i"), context.subtract(i(), context.constant_i64(1))),
    )
    negative = (lambda: context.not_equal(negative_left(), negative_right())) if want == "q" else negative_left
    return [
        *magnitude("ua", "a", negative_left),
        *magnitude("ub", "b", negative_right),
        context.let("q_hi", context.constant_i64(0)),
        context.let("q_lo", context.constant_i64(0)),
        context.let("r_hi", context.constant_i64(0)),
        context.let("r_lo", context.constant_i64(0)),
        context.let("i", context.constant_i64(127)),
        step,
        context.if_(
            negative(),
            context.sequence(
                *_negate_into(context, want + "n", want),
                context.return_(_limbs(context, use(want + "n_hi"), use(want + "n_lo"))),
            ),
        ),
        context.return_(_limbs(context, use(want + "_hi"), use(want + "_lo"))),
    ]


_binary("div", lambda context, left, right: context.divide(left, right), lambda context: _division_limbs(context, "q"))
_binary(
    "rem", lambda context, left, right: context.remainder(left, right), lambda context: _division_limbs(context, "r")
)


def _negate_native(context):
    return context.return_(context.subtract(context.constant(0, "i128"), context.parameter("x")))


def _negate_limbs(context):
    return context.sequence(
        *_parts(context, "x", lambda: context.parameter("x")),
        *_negate_into(context, "n", "x"),
        context.return_(_limbs(context, context.use("n_hi"), context.use("n_lo"))),
    )


representation_function("i128_neg", [("x", "i128")], "i128", {"native": _negate_native, "limbs": _negate_limbs})


# --- comparisons ---


def _equal_limbs(context):
    left_high, left_low = _limb_uses(context, "a")
    right_high, right_low = _limb_uses(context, "b")
    return context.and_(context.equal(left_high(), right_high()), context.equal(left_low(), right_low()))


_binary(
    "eq",
    lambda context, left, right: context.equal(left, right),
    lambda context: [context.return_(_equal_limbs(context))],
    "bool",
)
_binary(
    "lt",
    lambda context, left, right: context.less(left, right),
    lambda context: [context.return_(_less(context, "a", "b"))],
    "bool",
)
_binary(
    "le",
    lambda context, left, right: context.less_or_equal(left, right),
    lambda context: [context.return_(context.not_(_less(context, "b", "a")))],
    "bool",
)


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


I64_VALUES = [0, 1, -1, 7, -7, I64_MAX, I64_MIN, 2**53 + 1, -(2**53) - 1]
for value in I64_VALUES:
    case("i128_from_i64", value)
for value in I64_VALUES:
    case("i128_as_i64", value)
for high, low in [(0, 0), (0, -1), (-1, -1), (-1, 0), (1, 0), (I64_MAX, -1), (I64_MIN, 0), (12345, -98765), (-3, 5)]:
    case("i128_from_parts", high, low)

VALUES = [
    0,
    1,
    -1,
    I64_MAX,
    I64_MIN,
    I64_MAX + 1,
    I64_MIN - 1,
    2**64,
    -(2**64),
    2**64 - 1,
    2**100 + 12345,
    -(2**100) - 7,
    10**30,
    -(10**30),
    2**126 - 1,
    -(2**126),
]
for value in VALUES + [2**127 - 1, -(2**127) + 1]:
    case("i128_to_i64", value)
    case("i128_neg", value)
# pairs over values crossing each limb boundary (a root's cases are bounded: one test root per target and area)
PAIRS = [0, 1, -1, I64_MAX + 1, I64_MIN - 1, 2**100 + 12345, -(10**30), 2**126 - 1]
for left in PAIRS:
    for right in PAIRS:
        case("i128_add", left, right)
        case("i128_sub", left, right)
        case("i128_eq", left, right)
        case("i128_lt", left, right)
        case("i128_le", left, right)
        if right != 0:
            case("i128_div", left, right)
            case("i128_rem", left, right)
SMALL = [0, -1, 3, I64_MAX, I64_MIN, 2**40 + 3, -(10**18), 2**63 + 5]
for left in SMALL:
    for right in SMALL:
        case("i128_mul", left, right)
for left, right in [(2**120, 7), (10**30, 1000), (-(10**30), 1000), (2**126, -2), (123456789012345678901234567, -3)]:
    case("i128_mul", left, right)
    case("i128_div", left * right, right)
    case("i128_rem", left * right + 1, right)


# --- the oracle (oracle.py) ---

ORACLE = {
    "i128_from_i64": "({a0}i64) as i128",
    "i128_to_i64": "i64::try_from({a0}i128).ok()",
    "i128_as_i64": "({a0}i128) as i64",
    "i128_from_parts": "((({a0}i64) as i128) << 64) + ((({a1}i64) as u64) as i128)",
    "i128_add": "({a0}i128) + ({a1}i128)",
    "i128_sub": "({a0}i128) - ({a1}i128)",
    "i128_mul": "({a0}i128) * ({a1}i128)",
    "i128_div": "({a0}i128) / ({a1}i128)",
    "i128_rem": "({a0}i128) % ({a1}i128)",
    "i128_neg": "-({a0}i128)",
    "i128_eq": "({a0}i128) == ({a1}i128)",
    "i128_lt": "({a0}i128) < ({a1}i128)",
    "i128_le": "({a0}i128) <= ({a1}i128)",
}

ORACLE_ARGS = {}

ORACLE_ENUM_ARGS = {}

ORACLE_OUT = ""
