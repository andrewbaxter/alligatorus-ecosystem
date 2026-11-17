"""text-wasm.atz: number text for the wat target, with no browser.

`int_text(out, n)` appends the decimal text of the i32 `n` (a `-` and digits) to the byte buffer `out` (a
`bytes_mut`: vec-wasm.atz's `vec(u8)` borrowed mutably) and yields it as a `str` (slice-wasm.atz's `slice(u8)` over
the bytes appended; it points into the buffer, so it is read before the buffer grows again). `int_parse(s)` reads
an i32 from the text `s` (an optional `-` and one or more digits, nothing else) as an `option(i32)`: `none` for any
other text; a value past the i32 range is `none`.

`f64_text(out, x)` appends the shortest text that reads back as the f64 `x` (Steele & White's free-format digit
generation as Burger & Dybvig state it: exact big-integer arithmetic, so the digits are the shortest and the result
is deterministic), laid out as ECMAScript's `Number.prototype.toString` lays numbers out (`0.000001`, `1e-7`,
`1e+21`, `123.45`), as a `str` the same way; a NaN or an infinity has no text (a trap), a zero is `0`. `f64_parse(s)`
reads an f64 from a JSON number's text (`-?digits(.digits)?([eE][+-]?digits)?`) as an `option(f64)`, correctly
rounded (the exactly representable cases directly, every other by exact big-integer comparison against the halfway
points of the candidate, Clinger's AlgorithmR); `none` for any other text, and for a magnitude past the f64 range (a
JSON number cannot be an infinity). The `str`, buffer and option types are exported (`str_t`, `str_of`, `bytes_t`,
`bytes_own`, `bytes_mut`, `bytes_new`, `opt_i32_t`, `opt_i32_some`, `opt_i32_none`, `opt_f64_t`, `opt_f64_some`,
`opt_f64_none`); a library's own `slice(u8)`, `vec(u8)` and options are equal to them (they compare by element
type).

The big integers are fixed arrays of u32 limbs in static blocks (`LIMBS` limbs, a count first), enough for
`4 * 10^(DIGITS_MAX + 309) * 2^1076`; a number with more than `DIGITS_MAX` significant digits keeps one sticky digit
past them (a nonzero tail is a tail, whichever its digits: no halfway point has that many digits).
"""

from . import text_digits
from .text_digits import LIMBS
from .kit import Kit, library

FILE = "text-wasm.atz"
TYPE_EXPORTS = [
    "str_t",
    "str_of",
    "bytes_t",
    "bytes_own",
    "bytes_mut",
    "bytes_new",
    "opt_i32_t",
    "opt_i32_some",
    "opt_i32_none",
    "opt_f64_t",
    "opt_f64_some",
    "opt_f64_none",
]
EXPORTS = ["int_text", "int_parse", "f64_text", "f64_parse"]

# The big integers: u32 limbs after a count (text_digits.LIMBS), in static blocks.
BG_BYTES = (1 + LIMBS) * 4
# Significant decimal digits a parse keeps exactly (a double's halfway points need at most 768).
DIGITS_MAX = 800


def _out_len(e, k):
    """The length (i32) of the `out` buffer, in a formatter's body."""
    return e.mb.as_(e.fld(e.v("out"), "len"), k.lo("t_i32"))


def _out_byte(e, k, byte_at, i):
    """The byte place `i` of the `out` buffer."""
    return byte_at(k.add(k.addr(e.fld(e.v("out"), "data")), i))


def _push(e, k, c):
    """Appends `c` (a character, or an integer expression of the byte's value) to the `out` buffer."""
    if isinstance(c, str):
        c = k.i32(ord(c))
    return k.m(e.v("out"), "push", k.m(c, "wrap", k.lo("t_u8")))


def _appended(e, k, start):
    """The `str` over the bytes of the `out` buffer from `start` (an i32 expression) to its end."""
    return k.str_of(
        k.ptr_of(k.add(k.addr(e.fld(e.v("out"), "data")), start), "t_pu8"),
        k.sub(_out_len(e, k), start),
    )


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    x.append(e.let("t_pu8", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_u8"))))
    x.append(e.let("slice", e.import_local("slice", "slice-wasm.atz")))
    x.append(e.let("option", e.import_local("option", "option-wasm.atz")))
    x.append(e.let("vec", e.import_local("vec", "vec-wasm.atz")))
    x.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    x.append(e.let("str_t", e.fld(e.v("str_r"), "type")))
    x.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
    x.append(e.let("bytes_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    for f, g in [("t", "type"), ("own", "own"), ("mut", "mut"), ("new", "new")]:
        x.append(e.let("bytes_" + f, e.fld(e.v("bytes_r"), g)))
    x.append(e.let("opt_r", e.call(e.fld(e.v("option"), "type"), e.v("t_i32"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_i32_" + f, e.fld(e.v("opt_r"), g)))
    x.append(e.let("opt_f64_r", e.call(e.fld(e.v("option"), "type"), e.v("t_f64"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_f64_" + f, e.fld(e.v("opt_f64_r"), g)))
    x.append(e.let("t_pi64", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i64"))))
    v = e.v

    def byte_at(addr):
        return k.at(addr, 0, "t_pu8")

    def trap():
        return e.call(e.lower(e.fld(e.v("wasm"), "trap")), e.tup())

    def char(s, i):
        return e.mb.as_(k.m(s, "at", i), k.lo("t_i32"))

    # The digits come out lowest first and are reversed in place; the magnitude as u32 covers the most negative i32.
    k.dep(
        x,
        "int_text",
        ["out", "n"],
        ["bytes_mut", "t_i32"],
        "str_t",
        e.seq(
            e.let("start", _out_len(e, k)),
            e.let(
                "m",
                k.m(
                    k.ifelse(k.lt(v("n"), e.n(0)), k.neg(v("n")), v("n")),
                    "wrap",
                    k.lo("t_u32"),
                ),
            ),
            k.loop(
                "digits",
                _push(e, k, k.add(k.rem(v("m"), e.n(10)), e.n(ord("0")))),
                e.mb.set(v("m"), k.div(v("m"), e.n(10))),
                k.if_(k.eq(v("m"), e.n(0)), k.brk("digits")),
            ),
            k.if_(k.lt(v("n"), e.n(0)), _push(e, k, "-")),
            e.let("i", v("start")),
            e.let("j", k.sub(_out_len(e, k), e.n(1))),
            k.loop(
                "reverse",
                k.if_(k.ge(v("i"), v("j")), k.brk("reverse")),
                e.let("c", _out_byte(e, k, byte_at, v("i"))),
                k.set(_out_byte(e, k, byte_at, v("i")), _out_byte(e, k, byte_at, v("j"))),
                k.set(_out_byte(e, k, byte_at, v("j")), v("c")),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
                e.mb.set(v("j"), k.sub(v("j"), e.n(1))),
            ),
            e.ret(_appended(e, k, v("start"))),
        ),
    )
    k.dep(
        x,
        "int_parse",
        ["s"],
        ["str_t"],
        "opt_i32_t",
        e.seq(
            e.let("len", e.fld(v("s"), "len")),
            # digits accumulate negatively (the i32 range has one more negative value than positive)
            e.let("n", k.i32(0)),
            e.let("i", k.i32(0)),
            e.let("neg", k.i32(0)),
            k.if_(
                k.and_(k.gt(v("len"), e.n(0)), k.eq(char(v("s"), e.n(0)), e.n(ord("-")))),
                e.mb.set(v("neg"), e.n(1)),
                e.mb.set(v("i"), e.n(1)),
            ),
            k.if_(k.ge(v("i"), v("len")), k.ret(k.call("opt_i32_none"))),
            k.loop(
                "digits",
                k.if_(k.ge(v("i"), v("len")), k.brk("digits")),
                e.let("c", char(v("s"), v("i"))),
                k.if_(
                    k.or_(k.lt(v("c"), e.n(ord("0"))), k.gt(v("c"), e.n(ord("9")))),
                    k.ret(k.call("opt_i32_none")),
                ),
                e.let("d", k.sub(v("c"), e.n(ord("0")))),
                k.if_(
                    k.or_(
                        k.lt(v("n"), e.n(-214748364)),
                        k.and_(k.eq(v("n"), e.n(-214748364)), k.gt(v("d"), e.n(8))),
                    ),
                    k.ret(k.call("opt_i32_none")),
                ),
                e.mb.set(v("n"), k.sub(k.mul(v("n"), e.n(10)), v("d"))),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            ),
            k.if_(
                k.and_(k.eq(v("neg"), e.n(0)), k.eq(v("n"), e.n(-2147483648))),
                k.ret(k.call("opt_i32_none")),
            ),
            e.ret(
                k.call(
                    "opt_i32_some",
                    k.ifelse(k.ne(v("neg"), e.n(0)), v("n"), k.neg(v("n"))),
                )
            ),
        ),
    )
    t = TextWat(e, k, trap)
    text_digits.bigint(t, x)
    text_digits.f64_text(t, x)
    _bg_mul64(e, k, x)
    _f64_parse(e, k, x, char, trap)
    return library(e, x, TYPE_EXPORTS, EXPORTS)


def _i64(k, n):
    return k.e.mb.as_(k.e.n(n), k.lo("t_i64"))


def _max_bits(k):
    """The bits of the largest double (not a double itself: built from its exponent and mantissa)."""
    return k.sub(k.shl(_i64(k, 0x7FF), _i64(k, 52)), _i64(k, 1))


def _as_i64(k, x):
    return k.m(x, "wrap", k.lo("t_i64"))


def _bg_mul64(e, k, x):
    """`bg_mul64(a, t, m)`: the big integer `a` times the u64 `m` (an i64), `t` the scratch: the low half, plus the
    high half shifted up a limb."""
    v = e.v
    k.dep(
        x,
        "bg_mul64",
        ["a", "t", "m"],
        ["t_i32", "t_i32", "t_i64"],
        "t_void",
        e.seq(
            k.dcall("bg_copy", v("t"), v("a")),
            k.dcall("bg_mul", v("a"), k.m(v("m"), "wrap", k.lo("t_u32"))),
            k.dcall("bg_mul", v("t"), k.m(k.ushr(v("m"), _i64(k, 32)), "wrap", k.lo("t_u32"))),
            k.dcall("bg_shl", v("t"), k.i32(32)),
            k.dcall("bg_add", v("a"), v("t")),
        ),
    )


class TextWat:
    """text_digits's text kit over the wat kit `k`: the big integers are addresses (i32) of zeroed static blocks
    (`BG_BYTES`: the count, then the limbs), the digit buffer, the decimal point's position and the double's bits
    blocks of their own; `ceil` is wasm's."""

    STORAGE = {"bg": BG_BYTES, "digits": 32, "f64": 8, "i32": 4}
    bg_t = "t_i32"
    bool_t = "t_bool"

    def __init__(self, e, k, trap):
        self.e = e
        self.k = k
        self.trap = trap

    def i32(self, n):
        return self.k.i32(n)

    def i64(self, n):
        return _i64(self.k, n)

    def u32(self, n):
        return self.e.mb.as_(self.e.n(n), self.k.lo("t_u32"))

    def f64(self, n):
        return self.k.f64(n)

    def wrap(self, ty, x):
        return self.k.m(x, "wrap", self.k.lo(ty))

    def dep(self, out, name, params, param_types, ret, *stmts):
        self.k.dep(out, name, params, param_types, ret, self.e.seq(*stmts))

    def ifelse(self, cond, then, else_):
        return self.k.ifelse(cond, then, else_)

    def ceil(self, f):
        return self.k.ceil(f)

    def storage(self, out, name, kind):
        self.k.block(out, name, self.STORAGE[kind])

    def blk(self, name):
        return self.k.block_addr(name)

    def n_of(self, a):
        return self.k.at(a, 0, "t_pu32")

    def limb(self, a, i):
        return self.k.at(self.k.add(a, self.e.n(4)), i, "t_pu32")

    def digit_at(self, i):
        return self.k.at(self.blk("fdigits"), i, "t_pu8")

    def fk(self):
        return self.k.at(self.blk("fk"), 0)

    def fbits_f64(self):
        return self.k.at(self.blk("fbits"), 0, "t_pf64")

    def fbits_i64(self):
        return self.k.at(self.blk("fbits"), 0, "t_pi64")

    def push(self, c):
        return _push(self.e, self.k, c)

    def out_len(self):
        return _out_len(self.e, self.k)

    def appended(self, start):
        return _appended(self.e, self.k, start)


def _f64_parse(e, k, x, char, trap):
    """`f64_parse` over the blocks `bg_d` (the decimal digits), `bg_a`, `bg_b`, `bg_c`, `bg_u` (the comparison)."""
    v = e.v
    for name in ["bg_d", "bg_a", "bg_b", "bg_c", "bg_u"]:
        k.block(x, name, BG_BYTES)

    def blk(name):
        return k.block_addr(name)

    def bits_of(x_):
        return e.seq(
            k.set(k.at(blk("fbits"), 0, "t_pf64"), x_),
            e.ret(k.at(blk("fbits"), 0, "t_pi64")),
        )

    k.dep(x, "f64_bits", ["x"], ["t_f64"], "t_i64", bits_of(v("x")))
    k.dep(
        x,
        "f64_of_bits",
        ["b"],
        ["t_i64"],
        "t_f64",
        e.seq(
            k.set(k.at(blk("fbits"), 0, "t_pi64"), v("b")),
            e.ret(k.at(blk("fbits"), 0, "t_pf64")),
        ),
    )
    # 10^p as a double, by squaring (inexact past 10^22: an estimate)
    k.dep(
        x,
        "f64_pow10",
        ["p"],
        ["t_i32"],
        "t_f64",
        e.seq(
            e.let("r", k.f64(1.0)),
            e.let("b", k.f64(10.0)),
            e.let("q", v("p")),
            k.loop(
                "sq",
                k.if_(k.eq(v("q"), e.n(0)), k.brk("sq")),
                k.if_(
                    k.ne(k.band(v("q"), e.n(1)), e.n(0)),
                    e.mb.set(v("r"), k.mul(v("r"), v("b"))),
                ),
                e.mb.set(v("q"), k.ushr(v("q"), e.n(1))),
                k.if_(k.ne(v("q"), e.n(0)), e.mb.set(v("b"), k.mul(v("b"), v("b")))),
            ),
            e.ret(v("r")),
        ),
    )
    # x times 10^p as a double (an estimate past 10^22): scaled in two halves so neither power overflows
    k.dep(
        x,
        "f64_scale",
        ["x", "p"],
        ["t_f64", "t_i32"],
        "t_f64",
        e.seq(
            e.let("p1", k.div(v("p"), e.n(2))),
            e.let("p2", k.sub(v("p"), v("p1"))),
            e.let("r", v("x")),
            k.ifelse(
                k.ge(v("p1"), e.n(0)),
                e.mb.set(v("r"), k.mul(v("r"), k.dcall("f64_pow10", v("p1")))),
                e.mb.set(v("r"), k.div(v("r"), k.dcall("f64_pow10", k.neg(v("p1"))))),
            ),
            k.ifelse(
                k.ge(v("p2"), e.n(0)),
                e.mb.set(v("r"), k.mul(v("r"), k.dcall("f64_pow10", v("p2")))),
                e.mb.set(v("r"), k.div(v("r"), k.dcall("f64_pow10", k.neg(v("p2"))))),
            ),
            e.ret(v("r")),
        ),
    )
    # Whether the exact value d * 10^e10 (`bg_d`, scaled so the comparison is between integers) lies below, within
    # or above the rounding interval of the positive double of bits `zb`: -1 (below), 0 (within), 1 (above); the
    # interval's ends belong to it when the mantissa is even.
    k.dep(
        x,
        "f64_place",
        ["e10", "zb"],
        ["t_i32", "t_i64"],
        "t_i32",
        e.seq(
            e.let(
                "ebits",
                k.m(
                    k.band(k.ushr(v("zb"), _i64(k, 52)), _i64(k, 0x7FF)),
                    "wrap",
                    k.lo("t_i32"),
                ),
            ),
            e.let("frac", k.band(v("zb"), _i64(k, 0xFFFFFFFFFFFFF))),
            e.let(
                "m",
                k.ifelse(
                    k.eq(v("ebits"), e.n(0)),
                    v("frac"),
                    k.bor(v("frac"), _i64(k, 0x10000000000000)),
                ),
            ),
            e.let(
                "q",
                k.ifelse(k.eq(v("ebits"), e.n(0)), k.i32(-1074), k.sub(v("ebits"), e.n(1075))),
            ),
            e.let("unequal", k.and_(k.eq(v("frac"), _i64(k, 0)), k.gt(v("ebits"), e.n(1)))),
            e.let("a", blk("bg_a")),
            e.let("b", blk("bg_b")),
            e.let("c", blk("bg_c")),
            e.let("u", blk("bg_u")),
            # a = 4 d P 2^max(0,-q); u = Q 2^max(0,q) (one unit of 2^q); b = 4 m u; the interval is [b - u or 2u, b + 2u]
            k.dcall("bg_copy", v("a"), blk("bg_d")),
            k.dcall("bg_shl", v("a"), k.i32(2)),
            k.dcall("bg_set", v("u"), _i64(k, 1)),
            k.ifelse(
                k.ge(v("e10"), e.n(0)),
                k.dcall("bg_pow10", v("a"), v("e10")),
                k.dcall("bg_pow10", v("u"), k.neg(v("e10"))),
            ),
            k.ifelse(
                k.ge(v("q"), e.n(0)),
                k.dcall("bg_shl", v("u"), v("q")),
                k.dcall("bg_shl", v("a"), k.neg(v("q"))),
            ),
            k.dcall("bg_copy", v("b"), v("u")),
            k.dcall("bg_mul64", v("b"), v("c"), k.shl(v("m"), _i64(k, 2))),
            # the upper end: b + 2u
            k.dcall("bg_copy", v("c"), v("u")),
            k.dcall("bg_shl", v("c"), k.i32(1)),
            k.dcall("bg_add", v("c"), v("b")),
            e.let("even", k.eq(k.band(v("m"), _i64(k, 1)), _i64(k, 0))),
            e.let("ch", k.dcall("bg_cmp", v("a"), v("c"))),
            k.if_(
                k.or_(
                    k.gt(v("ch"), e.n(0)),
                    k.and_(k.eq(v("ch"), e.n(0)), k.not_(v("even"))),
                ),
                k.ret(k.i32(1)),
            ),
            # the lower end: b - 2u, or b - u below a power of two
            k.dcall("bg_copy", v("c"), v("b")),
            k.if_(k.not_(v("unequal")), k.dcall("bg_sub", v("c"), v("u"))),
            k.dcall("bg_sub", v("c"), v("u")),
            e.let("cl", k.dcall("bg_cmp", v("a"), v("c"))),
            k.if_(
                k.or_(
                    k.lt(v("cl"), e.n(0)),
                    k.and_(k.eq(v("cl"), e.n(0)), k.not_(v("even"))),
                ),
                k.ret(k.i32(-1)),
            ),
            e.ret(k.i32(0)),
        ),
    )
    k.dep(
        x,
        "f64_parse",
        ["s"],
        ["str_t"],
        "opt_f64_t",
        e.seq(
            e.let("len", e.fld(v("s"), "len")),
            e.let("i", k.i32(0)),
            e.let("neg", k.b(False)),
            k.if_(
                k.and_(k.gt(v("len"), e.n(0)), k.eq(char(v("s"), e.n(0)), e.n(ord("-")))),
                e.mb.set(v("neg"), k.b(True)),
                e.mb.set(v("i"), e.n(1)),
            ),
            e.let("d", blk("bg_d")),
            k.dcall("bg_zero", v("d")),
            # the significant digits: into `d` (up to DIGITS_MAX, then a sticky one) and the first 19 into `m64`
            e.let("ndig", k.i32(0)),
            e.let("m64", _i64(k, 0)),
            e.let("n64", k.i32(0)),
            e.let("extra", k.i32(0)),
            e.let("sticky", k.b(False)),
            e.let("frac_digits", k.i32(0)),
            e.let("int_digits", k.i32(0)),
            e.let("in_frac", k.b(False)),
            k.loop(
                "digits",
                k.if_(k.ge(v("i"), v("len")), k.brk("digits")),
                e.let("c", char(v("s"), v("i"))),
                k.if_(
                    k.eq(v("c"), e.n(ord("."))),
                    k.if_(
                        k.or_(v("in_frac"), k.eq(v("int_digits"), e.n(0))),
                        k.ret(k.call("opt_f64_none")),
                    ),
                    e.mb.set(v("in_frac"), k.b(True)),
                    e.mb.set(v("i"), k.add(v("i"), e.n(1))),
                    k.cont("digits"),
                ),
                k.if_(
                    k.or_(k.lt(v("c"), e.n(ord("0"))), k.gt(v("c"), e.n(ord("9")))),
                    k.brk("digits"),
                ),
                e.let("dg", k.sub(v("c"), e.n(ord("0")))),
                k.ifelse(
                    v("in_frac"),
                    e.mb.set(v("frac_digits"), k.add(v("frac_digits"), e.n(1))),
                    e.mb.set(v("int_digits"), k.add(v("int_digits"), e.n(1))),
                ),
                k.if_(
                    k.or_(k.gt(v("ndig"), e.n(0)), k.ne(v("dg"), e.n(0))),
                    k.ifelse(
                        k.lt(v("ndig"), e.n(DIGITS_MAX)),
                        e.seq(
                            k.dcall("bg_mul", v("d"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                            k.dcall("bg_set", blk("bg_a"), _as_i64(k, v("dg"))),
                            k.dcall("bg_add", v("d"), blk("bg_a")),
                        ),
                        e.seq(
                            e.mb.set(v("extra"), k.add(v("extra"), e.n(1))),
                            k.if_(k.ne(v("dg"), e.n(0)), e.mb.set(v("sticky"), k.b(True))),
                        ),
                    ),
                    e.mb.set(v("ndig"), k.add(v("ndig"), e.n(1))),
                    k.ifelse(
                        k.lt(v("n64"), e.n(19)),
                        e.seq(
                            e.mb.set(
                                v("m64"),
                                k.add(k.mul(v("m64"), _i64(k, 10)), _as_i64(k, v("dg"))),
                            ),
                            e.mb.set(v("n64"), k.add(v("n64"), e.n(1))),
                        ),
                        e.seq(),
                    ),
                ),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            ),
            k.if_(k.eq(v("int_digits"), e.n(0)), k.ret(k.call("opt_f64_none"))),
            k.if_(
                k.and_(v("in_frac"), k.eq(v("frac_digits"), e.n(0))),
                k.ret(k.call("opt_f64_none")),
            ),
            # the exponent part
            e.let("exp", k.i32(0)),
            k.if_(
                k.and_(
                    k.lt(v("i"), v("len")),
                    k.or_(
                        k.eq(char(v("s"), v("i")), e.n(ord("e"))),
                        k.eq(char(v("s"), v("i")), e.n(ord("E"))),
                    ),
                ),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
                e.let("eneg", k.b(False)),
                k.if_(
                    k.and_(
                        k.lt(v("i"), v("len")),
                        k.or_(
                            k.eq(char(v("s"), v("i")), e.n(ord("+"))),
                            k.eq(char(v("s"), v("i")), e.n(ord("-"))),
                        ),
                    ),
                    e.mb.set(v("eneg"), k.eq(char(v("s"), v("i")), e.n(ord("-")))),
                    e.mb.set(v("i"), k.add(v("i"), e.n(1))),
                ),
                k.if_(k.ge(v("i"), v("len")), k.ret(k.call("opt_f64_none"))),
                k.loop(
                    "edigits",
                    k.if_(k.ge(v("i"), v("len")), k.brk("edigits")),
                    e.let("c", char(v("s"), v("i"))),
                    k.if_(
                        k.or_(k.lt(v("c"), e.n(ord("0"))), k.gt(v("c"), e.n(ord("9")))),
                        k.ret(k.call("opt_f64_none")),
                    ),
                    k.if_(
                        k.lt(v("exp"), e.n(100000)),
                        e.mb.set(
                            v("exp"),
                            k.add(k.mul(v("exp"), e.n(10)), k.sub(v("c"), e.n(ord("0")))),
                        ),
                    ),
                    e.mb.set(v("i"), k.add(v("i"), e.n(1))),
                ),
                k.if_(v("eneg"), e.mb.set(v("exp"), k.neg(v("exp")))),
            ),
            k.if_(k.ne(v("i"), v("len")), k.ret(k.call("opt_f64_none"))),
            e.let(
                "sign_bits",
                k.ifelse(v("neg"), k.shl(_i64(k, 1), _i64(k, 63)), _i64(k, 0)),
            ),
            k.if_(
                k.eq(v("ndig"), e.n(0)),
                k.ret(k.call("opt_f64_some", k.dcall("f64_of_bits", v("sign_bits")))),
            ),
            # value = d * 10^e10 (d holds the kept digits; the dropped ones become a sticky digit)
            e.let("e10", k.add(k.sub(v("exp"), v("frac_digits")), v("extra"))),
            k.if_(
                v("sticky"),
                k.dcall("bg_mul", v("d"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                k.dcall("bg_set", blk("bg_a"), _i64(k, 1)),
                k.dcall("bg_add", v("d"), blk("bg_a")),
                e.mb.set(v("e10"), k.sub(v("e10"), e.n(1))),
            ),
            e.let("mag", k.add(v("ndig"), v("e10"))),
            k.if_(k.gt(v("mag"), e.n(310)), k.ret(k.call("opt_f64_none"))),
            k.if_(
                k.lt(v("mag"), e.n(-330)),
                k.ret(k.call("opt_f64_some", k.dcall("f64_of_bits", v("sign_bits")))),
            ),
            e.let("mf", k.m(v("m64"), "to_float", k.lo("t_f64"))),
            e.let("z", k.f64(0.0)),
            k.ifelse(
                k.and_(
                    k.le(v("ndig"), e.n(15)),
                    k.and_(k.ge(v("e10"), e.n(-22)), k.le(v("e10"), e.n(22))),
                ),
                # exactly representable operands: one correctly rounded operation
                e.mb.set(
                    v("z"),
                    k.ifelse(
                        k.ge(v("e10"), e.n(0)),
                        k.mul(v("mf"), k.dcall("f64_pow10", v("e10"))),
                        k.div(v("mf"), k.dcall("f64_pow10", k.neg(v("e10")))),
                    ),
                ),
                e.seq(
                    # an estimate, then exact refinement by one unit at a time
                    e.let("ee", k.add(v("e10"), k.sub(v("ndig"), v("n64")))),
                    e.mb.set(v("z"), k.dcall("f64_scale", v("mf"), v("ee"))),
                    e.let("zb", k.dcall("f64_bits", v("z"))),
                    # past the largest double: start from it (the comparison rejects the value if it is above)
                    k.if_(
                        k.ge(v("zb"), _i64(k, 0x7FF0000000000000)),
                        e.mb.set(v("zb"), _max_bits(k)),
                    ),
                    e.let("steps", k.i32(0)),
                    k.loop(
                        "refine",
                        e.mb.set(v("steps"), k.add(v("steps"), e.n(1))),
                        k.if_(k.gt(v("steps"), e.n(64)), trap()),
                        e.let("where", k.dcall("f64_place", v("e10"), v("zb"))),
                        k.if_(k.eq(v("where"), e.n(0)), k.brk("refine")),
                        k.ifelse(
                            k.gt(v("where"), e.n(0)),
                            e.seq(
                                k.if_(
                                    k.eq(v("zb"), _max_bits(k)),
                                    k.ret(k.call("opt_f64_none")),
                                ),
                                e.mb.set(v("zb"), k.add(v("zb"), _i64(k, 1))),
                            ),
                            e.seq(
                                k.if_(k.eq(v("zb"), _i64(k, 0)), trap()),
                                e.mb.set(v("zb"), k.sub(v("zb"), _i64(k, 1))),
                            ),
                        ),
                    ),
                    e.mb.set(v("z"), k.dcall("f64_of_bits", v("zb"))),
                ),
            ),
            e.ret(
                k.call(
                    "opt_f64_some",
                    k.dcall(
                        "f64_of_bits",
                        k.bor(k.dcall("f64_bits", v("z")), v("sign_bits")),
                    ),
                )
            ),
        ),
    )
