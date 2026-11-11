"""128-bit integers (Rust's `i128`, which jiff uses for nanosecond totals and rounding), target-specific (spec.REPRS):

- `native`: the target's own 128-bit integer (llvm `i128`, js `bigint`): the bodies are its operators;
- `limbs`: where the target has none (wat, dynamic), the struct `i128_limbs` of two's complement limbs: `hi` the
  signed upper 64 bits, `lo` the lower 64 bits as an i64 bit pattern. The bodies use wrapping i64 arithmetic (both
  targets wrap), unsigned comparisons of a limb as `(a ^ i64::MIN) < (b ^ i64::MIN)`, and the halves of a limb as
  `x & 0xffffffff` and `(x >> 32) & 0xffffffff`.

The core reaches i128 values only through these functions: an i128 is opaque to every other body. Like Rust's
operators they require their result to fit (`i128_div` and `i128_rem` a nonzero divisor, and not `i128::MIN / -1`);
jiff's uses never exceed them."""

from .spec import I64_MAX, I64_MIN, Case, option, repr_fn, struct

LIMBS = struct("i128_limbs", ("hi", "i64"), ("lo", "i64"), repr="limbs")
OI64 = option("i64")

M32 = 2**32 - 1


def _k(c, n):
    return c.k(n, "i64")


def _limbs(c, hi, lo):
    return c.new(LIMBS, hi=hi, lo=lo)


def _ult(c, a, b):
    """The unsigned comparison `a < b` of the i64 bit patterns `a()` and `b()` (thunks)."""
    return c.lt(c.xor(a(), _k(c, I64_MIN)), c.xor(b(), _k(c, I64_MIN)))


def _half(c, x, upper):
    """The lower or upper 32 bits of the i64 `x()` (a thunk), as a non-negative i64."""
    return c.and_(c.shr(x(), _k(c, 32)) if upper else x(), _k(c, M32))


def _parts(c, name, value):
    """Statements binding `<name>_hi` and `<name>_lo` to the limbs of the i128 `value()` (a thunk; the value is
    read per limb, not bound whole: a struct parameter doesn't bind as a local on every target)."""
    return [
        c.let(name + "_hi", c.get(value(), "hi")),
        c.let(name + "_lo", c.get(value(), "lo")),
    ]


def _hl(c, name):
    return (lambda: c.v(name + "_hi")), (lambda: c.v(name + "_lo"))


def _neg_into(c, out, name):
    """Statements binding `<out>_hi`/`<out>_lo` to the negation of the limbs `<name>_hi`/`<name>_lo`."""
    hi, lo = _hl(c, name)
    return [
        c.let(out + "_lo", c.sub(_k(c, 0), lo())),
        c.let(
            out + "_hi",
            c.if_(c.eq(lo(), _k(c, 0)), c.sub(_k(c, 0), hi()), c.sub(c.sub(_k(c, 0), hi()), _k(c, 1))),
        ),
    ]


def _sub_into(c, out, a, b):
    """Statements setting the limb locals `<out>_hi`/`<out>_lo` (bound already) to `a - b` (limb names)."""
    ahi, alo = _hl(c, a)
    bhi, blo = _hl(c, b)
    return [
        c.let(out + "_borrow", c.if_(_ult(c, alo, blo), _k(c, 1), _k(c, 0))),
        c.set(c.v(out + "_lo"), c.sub(alo(), blo())),
        c.set(c.v(out + "_hi"), c.sub(c.sub(ahi(), bhi()), c.v(out + "_borrow"))),
    ]


def _mulhu(c, out, x, y):
    """Statements binding `out` to the upper 64 bits of the unsigned product of the i64 bit patterns `x()`, `y()`."""
    v = c.v
    return [
        c.let(out + "_x0", _half(c, x, False)),
        c.let(out + "_x1", _half(c, x, True)),
        c.let(out + "_y0", _half(c, y, False)),
        c.let(out + "_y1", _half(c, y, True)),
        c.let(out + "_p00", c.mul(v(out + "_x0"), v(out + "_y0"))),
        c.let(out + "_p01", c.mul(v(out + "_x0"), v(out + "_y1"))),
        c.let(out + "_p10", c.mul(v(out + "_x1"), v(out + "_y0"))),
        c.let(out + "_p11", c.mul(v(out + "_x1"), v(out + "_y1"))),
        c.let(
            out + "_mid",
            c.add(
                c.add(_half(c, lambda: v(out + "_p00"), True), _half(c, lambda: v(out + "_p01"), False)),
                _half(c, lambda: v(out + "_p10"), False),
            ),
        ),
        c.let(
            out,
            c.add(
                c.add(
                    c.add(v(out + "_p11"), _half(c, lambda: v(out + "_p01"), True)),
                    _half(c, lambda: v(out + "_p10"), True),
                ),
                _half(c, lambda: v(out + "_mid"), True),
            ),
        ),
    ]


def _lt(c, a, b):
    """`a < b` of the limb names `a` and `b` (signed)."""
    ahi, alo = _hl(c, a)
    bhi, blo = _hl(c, b)
    return c.or_(c.lt(ahi(), bhi()), c.and_(c.eq(ahi(), bhi()), _ult(c, alo, blo)))


# --- conversions ---


def _from_i64_native(c):
    return c.ret(c.wrap(c.p("x"), "i128"))


def _from_i64_limbs(c):
    return c.ret(_limbs(c, c.shr(c.p("x"), _k(c, 63)), c.p("x")))


repr_fn("i128_from_i64", [("x", "i64")], "i128", {"native": _from_i64_native, "limbs": _from_i64_limbs})


def _to_i64_native(c):
    fits = c.and_(c.ge(c.p("x"), c.wrap(_k(c, I64_MIN), "i128")), c.le(c.p("x"), c.wrap(_k(c, I64_MAX), "i128")))
    return c.ret(c.if_(fits, c.some(OI64, c.wrap(c.p("x"), "i64")), c.none(OI64)))


def _to_i64_limbs(c):
    hi, lo = _hl(c, "x")
    return c.seq(
        *_parts(c, "x", lambda: c.p("x")),
        c.ret(c.if_(c.eq(hi(), c.shr(lo(), _k(c, 63))), c.some(OI64, lo()), c.none(OI64))),
    )


repr_fn("i128_to_i64", [("x", "i128")], OI64, {"native": _to_i64_native, "limbs": _to_i64_limbs})


def _as_i64_native(c):
    return c.ret(c.wrap(c.p("x"), "i64"))


def _as_i64_limbs(c):
    return c.ret(c.get(c.p("x"), "lo"))


# Rust's `x as i64` of an `x` that fits (like the operators, the result must fit: js's bigint doesn't wrap).
repr_fn("i128_as_i64", [("x", "i128")], "i64", {"native": _as_i64_native, "limbs": _as_i64_limbs})


def _from_parts_native(c):
    """`hi * 2^64 + lo` with `lo` unsigned, by shifts of run-time values (no 128-bit constant)."""

    def wide(x):
        return c.wrap(x, "i128")

    upper = c.shl(c.shl(wide(c.p("hi")), c.k(32, "i128")), c.k(32, "i128"))
    lo_hi = c.shl(wide(_half(c, lambda: c.p("lo"), True)), c.k(32, "i128"))
    return c.ret(c.add(upper, c.add(lo_hi, wide(_half(c, lambda: c.p("lo"), False)))))


def _from_parts_limbs(c):
    return c.ret(_limbs(c, c.p("hi"), c.p("lo")))


repr_fn(
    "i128_from_parts",
    [("hi", "i64"), ("lo", "i64")],
    "i128",
    {"native": _from_parts_native, "limbs": _from_parts_limbs},
)


# --- arithmetic ---


def _binary(name, native_op, limbs_body, ret="i128"):
    """The function `i128_<name>(a, b)`: the native operator `native_op`, or the statements `limbs_body(c)` over the
    limbs `a_hi`, `a_lo`, `b_hi`, `b_lo`."""

    def native(c):
        return c.ret(native_op(c, c.p("a"), c.p("b")))

    def limbs(c):
        return c.seq(*_parts(c, "a", lambda: c.p("a")), *_parts(c, "b", lambda: c.p("b")), *limbs_body(c))

    repr_fn("i128_" + name, [("a", "i128"), ("b", "i128")], ret, {"native": native, "limbs": limbs})


def _add_limbs(c):
    ahi, alo = _hl(c, "a")
    bhi, blo = _hl(c, "b")
    return [
        c.let("lo", c.add(alo(), blo())),
        c.let("carry", c.if_(_ult(c, lambda: c.v("lo"), alo), _k(c, 1), _k(c, 0))),
        c.ret(_limbs(c, c.add(c.add(ahi(), bhi()), c.v("carry")), c.v("lo"))),
    ]


def _sub_limbs(c):
    return [
        c.let("d_hi", _k(c, 0)),
        c.let("d_lo", _k(c, 0)),
        *_sub_into(c, "d", "a", "b"),
        c.ret(_limbs(c, c.v("d_hi"), c.v("d_lo"))),
    ]


def _mul_limbs(c):
    ahi, alo = _hl(c, "a")
    bhi, blo = _hl(c, "b")
    return [
        *_mulhu(c, "h", alo, blo),
        c.ret(_limbs(c, c.add(c.add(c.v("h"), c.mul(ahi(), blo())), c.mul(alo(), bhi())), c.mul(alo(), blo()))),
    ]


_binary("add", lambda c, a, b: c.add(a, b), _add_limbs)
_binary("sub", lambda c, a, b: c.sub(a, b), _sub_limbs)
_binary("mul", lambda c, a, b: c.mul(a, b), _mul_limbs)


def _divmod_limbs(c, want):
    """Truncating division of the limbs `a` by `b`: the quotient (`want` "q") or remainder ("r"), by long
    division of the magnitudes (unsigned, so `i128::MIN`'s magnitude 2^127 is exact), one bit per step."""
    v = c.v
    ahi, _ = _hl(c, "a")
    bhi, _ = _hl(c, "b")

    def magnitude(out, name, negative):
        hi, lo = _hl(c, name)
        return [
            c.let(out + "_hi", hi()),
            c.let(out + "_lo", lo()),
            c.if_(
                negative(),
                c.seq(
                    *_neg_into(c, out + "n", name),
                    c.set(v(out + "_hi"), v(out + "n_hi")),
                    c.set(v(out + "_lo"), v(out + "n_lo")),
                ),
            ),
        ]

    neg_a = lambda: c.lt(ahi(), _k(c, 0))  # noqa: E731
    neg_b = lambda: c.lt(bhi(), _k(c, 0))  # noqa: E731
    i = lambda: v("i")  # noqa: E731
    i_hi = lambda: c.sub(i(), _k(c, 64))  # noqa: E731
    bit = c.if_(
        c.ge(i(), _k(c, 64)),
        c.and_(c.shr(v("ua_hi"), i_hi()), _k(c, 1)),
        c.and_(c.shr(v("ua_lo"), i()), _k(c, 1)),
    )
    # r >= ub, unsigned: ub's upper limb below r's, or equal with the lower limb not below
    rh, rl = _hl(c, "r")
    uh, ul = _hl(c, "ub")
    r_ge = c.or_(_ult(c, uh, rh), c.and_(c.eq(rh(), uh()), c.not_(_ult(c, rl, ul))))
    step = c.loop(
        "bits",
        c.if_(c.lt(i(), _k(c, 0)), c.brk("bits")),
        c.set(v("r_hi"), c.or_(c.shl(v("r_hi"), _k(c, 1)), c.and_(c.shr(v("r_lo"), _k(c, 63)), _k(c, 1)))),
        c.set(v("r_lo"), c.or_(c.shl(v("r_lo"), _k(c, 1)), bit)),
        c.if_(
            r_ge,
            c.seq(
                *_sub_into(c, "r", "r", "ub"),
                c.if_(
                    c.ge(i(), _k(c, 64)),
                    c.set(v("q_hi"), c.or_(v("q_hi"), c.shl(_k(c, 1), i_hi()))),
                    c.set(v("q_lo"), c.or_(v("q_lo"), c.shl(_k(c, 1), i()))),
                ),
            ),
        ),
        c.set(v("i"), c.sub(i(), _k(c, 1))),
    )
    negative = (lambda: c.ne(neg_a(), neg_b())) if want == "q" else neg_a
    return [
        *magnitude("ua", "a", neg_a),
        *magnitude("ub", "b", neg_b),
        c.let("q_hi", _k(c, 0)),
        c.let("q_lo", _k(c, 0)),
        c.let("r_hi", _k(c, 0)),
        c.let("r_lo", _k(c, 0)),
        c.let("i", _k(c, 127)),
        step,
        c.if_(negative(), c.seq(*_neg_into(c, want + "n", want), c.ret(_limbs(c, v(want + "n_hi"), v(want + "n_lo"))))),
        c.ret(_limbs(c, v(want + "_hi"), v(want + "_lo"))),
    ]


_binary("div", lambda c, a, b: c.div(a, b), lambda c: _divmod_limbs(c, "q"))
_binary("rem", lambda c, a, b: c.rem(a, b), lambda c: _divmod_limbs(c, "r"))


def _neg_native(c):
    return c.ret(c.sub(c.k(0, "i128"), c.p("x")))


def _neg_limbs(c):
    return c.seq(*_parts(c, "x", lambda: c.p("x")), *_neg_into(c, "n", "x"), c.ret(_limbs(c, c.v("n_hi"), c.v("n_lo"))))


repr_fn("i128_neg", [("x", "i128")], "i128", {"native": _neg_native, "limbs": _neg_limbs})


# --- comparisons ---


def _eq_limbs(c):
    ahi, alo = _hl(c, "a")
    bhi, blo = _hl(c, "b")
    return c.and_(c.eq(ahi(), bhi()), c.eq(alo(), blo()))


_binary("eq", lambda c, a, b: c.eq(a, b), lambda c: [c.ret(_eq_limbs(c))], "bool")
_binary("lt", lambda c, a, b: c.lt(a, b), lambda c: [c.ret(_lt(c, "a", "b"))], "bool")
_binary("le", lambda c, a, b: c.le(a, b), lambda c: [c.ret(c.not_(_lt(c, "b", "a")))], "bool")


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


I64S = [0, 1, -1, 7, -7, I64_MAX, I64_MIN, 2**53 + 1, -(2**53) - 1]
for x in I64S:
    case("i128_from_i64", x)
for x in I64S:
    case("i128_as_i64", x)
for hi, lo in [(0, 0), (0, -1), (-1, -1), (-1, 0), (1, 0), (I64_MAX, -1), (I64_MIN, 0), (12345, -98765), (-3, 5)]:
    case("i128_from_parts", hi, lo)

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
for x in VALUES + [2**127 - 1, -(2**127) + 1]:
    case("i128_to_i64", x)
    case("i128_neg", x)
# pairs over values crossing each limb boundary (a root's cases are bounded: one test root per target and area)
PAIRS = [0, 1, -1, I64_MAX + 1, I64_MIN - 1, 2**100 + 12345, -(10**30), 2**126 - 1]
for a in PAIRS:
    for b in PAIRS:
        case("i128_add", a, b)
        case("i128_sub", a, b)
        case("i128_eq", a, b)
        case("i128_lt", a, b)
        case("i128_le", a, b)
        if b != 0:
            case("i128_div", a, b)
            case("i128_rem", a, b)
SMALL = [0, -1, 3, I64_MAX, I64_MIN, 2**40 + 3, -(10**18), 2**63 + 5]
for a in SMALL:
    for b in SMALL:
        case("i128_mul", a, b)
for a, b in [(2**120, 7), (10**30, 1000), (-(10**30), 1000), (2**126, -2), (123456789012345678901234567, -3)]:
    case("i128_mul", a, b)
    case("i128_div", a * b, b)
    case("i128_rem", a * b + 1, b)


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
