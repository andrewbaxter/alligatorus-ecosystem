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

# The big integers: u32 limbs after a count, in static blocks.
LIMBS = 176
BG_BYTES = (1 + LIMBS) * 4
# Significant decimal digits a parse keeps exactly (a double's halfway points need at most 768).
DIGITS_MAX = 800
LOG10_2 = 0.30102999566398114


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
                k.set(
                    _out_byte(e, k, byte_at, v("i")), _out_byte(e, k, byte_at, v("j"))
                ),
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
                k.and_(
                    k.gt(v("len"), e.n(0)), k.eq(char(v("s"), e.n(0)), e.n(ord("-")))
                ),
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
    _bigint(e, k, x, byte_at, trap)
    _f64_text(e, k, x, byte_at, trap)
    _f64_parse(e, k, x, char, trap)
    return library(e, x, TYPE_EXPORTS, EXPORTS)


def _i64(k, n):
    return k.e.mb.as_(k.e.n(n), k.lo("t_i64"))


def _max_bits(k):
    """The bits of the largest double (not a double itself: built from its exponent and mantissa)."""
    return k.sub(k.shl(_i64(k, 0x7FF), _i64(k, 52)), _i64(k, 1))


def _as_i64(k, x):
    return k.m(x, "wrap", k.lo("t_i64"))


def _as_u32(k, x):
    return k.m(x, "wrap", k.lo("t_u32"))


def _bigint(e, k, x, byte_at, trap):
    """The big-integer dependencies over limb blocks (addresses): `bg_zero(a)`, `bg_set(a, n: i64)` (a u64 value),
    `bg_copy(dst, src)`, `bg_mul(a, m: u32)`, `bg_mul64(a, m: i64)` (a u64 factor), `bg_shl(a, bits)`,
    `bg_pow10(a, k)` (times 10^k), `bg_add(a, b)`, `bg_sub(a, b)` (a >= b), `bg_cmp(a, b)` (-1, 0, 1) and
    `bg_digit(r, s)` (r / s for a quotient below ten, by subtraction: r becomes the remainder).
    """
    v = e.v

    def n_of(a):
        return k.at(a, 0, "t_pu32")

    def limb(a, i):
        """Limb `i` (0-based) of the big integer at `a`: a u32 place."""
        return k.at(k.add(a, e.n(4)), i, "t_pu32")

    def count(a):
        return k.m(n_of(a), "wrap", k.lo("t_i32"))

    def set_count(a, n):
        return k.set(n_of(a), _as_u32(k, k.i32(n)))

    def normalize(a):
        """Drops the leading zero limbs."""
        return k.loop(
            "norm",
            k.if_(k.eq(count(a), e.n(0)), k.brk("norm")),
            k.if_(k.ne(limb(a, k.sub(count(a), e.n(1))), e.n(0)), k.brk("norm")),
            set_count(a, k.sub(count(a), e.n(1))),
        )

    k.dep(x, "bg_zero", ["a"], ["t_i32"], "t_void", set_count(v("a"), e.n(0)))
    k.dep(
        x,
        "bg_set",
        ["a", "n"],
        ["t_i32", "t_i64"],
        "t_void",
        e.seq(
            k.set(limb(v("a"), 0), _as_u32(k, v("n"))),
            k.set(limb(v("a"), 1), _as_u32(k, k.ushr(v("n"), _i64(k, 32)))),
            set_count(v("a"), e.n(2)),
            normalize(v("a")),
        ),
    )
    k.dep(
        x,
        "bg_copy",
        ["dst", "src"],
        ["t_i32", "t_i32"],
        "t_void",
        e.seq(
            set_count(v("dst"), count(v("src"))),
            k.for_(
                "i",
                0,
                count(v("src")),
                "copy",
                k.set(limb(v("dst"), v("i")), limb(v("src"), v("i"))),
            ),
        ),
    )
    k.dep(
        x,
        "bg_mul",
        ["a", "m"],
        ["t_i32", "t_u32"],
        "t_void",
        e.seq(
            e.let("carry", _i64(k, 0)),
            e.let("mm", _as_i64(k, v("m"))),
            k.for_(
                "i",
                0,
                count(v("a")),
                "mul",
                e.let(
                    "t",
                    k.add(k.mul(_as_i64(k, limb(v("a"), v("i"))), v("mm")), v("carry")),
                ),
                k.set(limb(v("a"), v("i")), _as_u32(k, v("t"))),
                e.mb.set(v("carry"), k.ushr(v("t"), _i64(k, 32))),
            ),
            k.if_(
                k.ne(v("carry"), _i64(k, 0)),
                k.if_(k.ge(count(v("a")), e.n(LIMBS)), trap()),
                k.set(limb(v("a"), count(v("a"))), _as_u32(k, v("carry"))),
                set_count(v("a"), k.add(count(v("a")), e.n(1))),
            ),
        ),
    )
    k.dep(
        x,
        "bg_shl",
        ["a", "bits"],
        ["t_i32", "t_i32"],
        "t_void",
        e.seq(
            k.if_(k.eq(count(v("a")), e.n(0)), k.ret()),
            e.let("words", k.div(v("bits"), e.n(32))),
            e.let("sh", k.rem(v("bits"), e.n(32))),
            e.let("n", count(v("a"))),
            k.if_(k.gt(k.add(k.add(v("n"), v("words")), e.n(1)), e.n(LIMBS)), trap()),
            # from the top (one past the last limb, where its top bits land): limb i moves to i + words, carrying
            # `sh` bits from the limb below
            e.let("i", k.add(v("n"), e.n(1))),
            k.loop(
                "shift",
                k.if_(k.eq(v("i"), e.n(0)), k.brk("shift")),
                e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
                e.let(
                    "hi",
                    k.ifelse(
                        k.lt(v("i"), v("n")),
                        _as_i64(k, limb(v("a"), v("i"))),
                        _i64(k, 0),
                    ),
                ),
                e.let(
                    "lo",
                    k.ifelse(
                        k.gt(v("i"), e.n(0)),
                        _as_i64(k, limb(v("a"), k.sub(v("i"), e.n(1)))),
                        _i64(k, 0),
                    ),
                ),
                e.let(
                    "w",
                    k.ushr(
                        k.bor(k.shl(v("hi"), _i64(k, 32)), v("lo")),
                        _as_i64(k, k.sub(e.n(32), v("sh"))),
                    ),
                ),
                k.set(limb(v("a"), k.add(v("i"), v("words"))), _as_u32(k, v("w"))),
            ),
            k.for_(
                "j",
                0,
                v("words"),
                "zero",
                k.set(limb(v("a"), v("j")), e.mb.as_(e.n(0), k.lo("t_u32"))),
            ),
            set_count(v("a"), k.add(k.add(v("n"), v("words")), e.n(1))),
            normalize(v("a")),
        ),
    )
    k.dep(
        x,
        "bg_pow10",
        ["a", "p"],
        ["t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let("r", v("p")),
            k.loop(
                "big",
                k.if_(k.lt(v("r"), e.n(9)), k.brk("big")),
                k.dcall("bg_mul", v("a"), e.mb.as_(e.n(1000000000), k.lo("t_u32"))),
                e.mb.set(v("r"), k.sub(v("r"), e.n(9))),
            ),
            k.loop(
                "small",
                k.if_(k.eq(v("r"), e.n(0)), k.brk("small")),
                k.dcall("bg_mul", v("a"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                e.mb.set(v("r"), k.sub(v("r"), e.n(1))),
            ),
        ),
    )
    k.dep(
        x,
        "bg_add",
        ["a", "b"],
        ["t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let(
                "n",
                k.ifelse(
                    k.gt(count(v("a")), count(v("b"))), count(v("a")), count(v("b"))
                ),
            ),
            k.if_(k.ge(v("n"), e.n(LIMBS)), trap()),
            k.for_(
                "i",
                count(v("a")),
                v("n"),
                "pad",
                k.set(limb(v("a"), v("i")), e.mb.as_(e.n(0), k.lo("t_u32"))),
            ),
            e.let("carry", _i64(k, 0)),
            k.for_(
                "i",
                0,
                v("n"),
                "add",
                e.let(
                    "t",
                    k.add(
                        k.add(
                            _as_i64(k, limb(v("a"), v("i"))),
                            k.ifelse(
                                k.lt(v("i"), count(v("b"))),
                                _as_i64(k, limb(v("b"), v("i"))),
                                _i64(k, 0),
                            ),
                        ),
                        v("carry"),
                    ),
                ),
                k.set(limb(v("a"), v("i")), _as_u32(k, v("t"))),
                e.mb.set(v("carry"), k.ushr(v("t"), _i64(k, 32))),
            ),
            k.set(limb(v("a"), v("n")), _as_u32(k, v("carry"))),
            set_count(v("a"), k.add(v("n"), e.n(1))),
            normalize(v("a")),
        ),
    )
    # times a u64: the low half, plus the high half shifted up a limb
    k.dep(
        x,
        "bg_mul64",
        ["a", "t", "m"],
        ["t_i32", "t_i32", "t_i64"],
        "t_void",
        e.seq(
            k.dcall("bg_copy", v("t"), v("a")),
            k.dcall("bg_mul", v("a"), _as_u32(k, v("m"))),
            k.dcall("bg_mul", v("t"), _as_u32(k, k.ushr(v("m"), _i64(k, 32)))),
            k.dcall("bg_shl", v("t"), k.i32(32)),
            k.dcall("bg_add", v("a"), v("t")),
        ),
    )
    k.dep(
        x,
        "bg_sub",
        ["a", "b"],
        ["t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let("borrow", _i64(k, 0)),
            k.for_(
                "i",
                0,
                count(v("a")),
                "sub",
                e.let(
                    "t",
                    k.sub(
                        k.sub(
                            _as_i64(k, limb(v("a"), v("i"))),
                            k.ifelse(
                                k.lt(v("i"), count(v("b"))),
                                _as_i64(k, limb(v("b"), v("i"))),
                                _i64(k, 0),
                            ),
                        ),
                        v("borrow"),
                    ),
                ),
                k.set(limb(v("a"), v("i")), _as_u32(k, v("t"))),
                e.mb.set(
                    v("borrow"),
                    k.ifelse(k.lt(v("t"), _i64(k, 0)), _i64(k, 1), _i64(k, 0)),
                ),
            ),
            k.if_(k.ne(v("borrow"), _i64(k, 0)), trap()),
            normalize(v("a")),
        ),
    )
    k.dep(
        x,
        "bg_cmp",
        ["a", "b"],
        ["t_i32", "t_i32"],
        "t_i32",
        e.seq(
            k.if_(k.gt(count(v("a")), count(v("b"))), k.ret(k.i32(1))),
            k.if_(k.lt(count(v("a")), count(v("b"))), k.ret(k.i32(-1))),
            e.let("i", count(v("a"))),
            k.loop(
                "cmp",
                k.if_(k.eq(v("i"), e.n(0)), k.brk("cmp")),
                e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
                e.let("x", _as_i64(k, limb(v("a"), v("i")))),
                e.let("y", _as_i64(k, limb(v("b"), v("i")))),
                k.if_(k.gt(v("x"), v("y")), k.ret(k.i32(1))),
                k.if_(k.lt(v("x"), v("y")), k.ret(k.i32(-1))),
            ),
            e.ret(k.i32(0)),
        ),
    )
    k.dep(
        x,
        "bg_digit",
        ["r", "s"],
        ["t_i32", "t_i32"],
        "t_i32",
        e.seq(
            e.let("q", k.i32(0)),
            k.loop(
                "div",
                k.if_(k.lt(k.dcall("bg_cmp", v("r"), v("s")), e.n(0)), k.brk("div")),
                k.dcall("bg_sub", v("r"), v("s")),
                e.mb.set(v("q"), k.add(v("q"), e.n(1))),
                k.if_(k.gt(v("q"), e.n(9)), trap()),
            ),
            e.ret(v("q")),
        ),
    )


def _f64_text(e, k, x, byte_at, trap):
    """`f64_text` and its digit generation over the blocks `bg_r`, `bg_s`, `bg_mp`, `bg_mm`, `bg_t` and the digit
    block `fdigits`; `fbits` holds a double to read its bits."""
    v = e.v
    for name in ["bg_r", "bg_s", "bg_mp", "bg_mm", "bg_t"]:
        k.block(x, name, BG_BYTES)
    k.block(x, "fdigits", 32)
    k.block(x, "fbits", 8)

    def blk(name):
        return k.block_addr(name)

    def digit_at(i):
        return k.at(blk("fdigits"), i, "t_pu8")

    def put(addr, c):
        """Writes the byte `c` (an i32 expression, or a character) at `addr`."""
        if isinstance(c, str):
            c = e.n(ord(c))
        return k.set(
            byte_at(addr),
            k.m(k.i32(c) if isinstance(c, type(e.n(0))) else c, "wrap", k.lo("t_u8")),
        )

    # The shortest digits of the positive, finite, nonzero double of mantissa `f` (the hidden bit included) and
    # exponent `ex` (value f * 2^ex): written into `fdigits`, their count returned, `fk` set to the decimal point's
    # position (value = 0.d1d2... * 10^fk).
    k.block(x, "fk", 4)
    k.dep(
        x,
        "f64_digits",
        ["f", "ex", "unequal"],
        ["t_i64", "t_i32", "t_bool"],
        "t_i32",
        e.seq(
            e.let("r", blk("bg_r")),
            e.let("s", blk("bg_s")),
            e.let("mp", blk("bg_mp")),
            e.let("mm", blk("bg_mm")),
            # r/s = v with the gaps m+/s and m-/s to the neighbours; a power-of-two mantissa has a smaller gap below
            k.dcall("bg_set", v("r"), v("f")),
            k.dcall("bg_set", v("s"), _i64(k, 1)),
            k.dcall("bg_set", v("mp"), _i64(k, 1)),
            k.dcall("bg_set", v("mm"), _i64(k, 1)),
            k.ifelse(
                k.ge(v("ex"), e.n(0)),
                e.seq(
                    k.dcall(
                        "bg_shl",
                        v("r"),
                        k.add(v("ex"), k.ifelse(v("unequal"), k.i32(2), k.i32(1))),
                    ),
                    k.dcall(
                        "bg_shl", v("s"), k.ifelse(v("unequal"), k.i32(2), k.i32(1))
                    ),
                    k.dcall(
                        "bg_shl",
                        v("mp"),
                        k.add(v("ex"), k.ifelse(v("unequal"), k.i32(1), k.i32(0))),
                    ),
                    k.dcall("bg_shl", v("mm"), v("ex")),
                ),
                e.seq(
                    k.dcall(
                        "bg_shl", v("r"), k.ifelse(v("unequal"), k.i32(2), k.i32(1))
                    ),
                    k.dcall(
                        "bg_shl",
                        v("s"),
                        k.sub(k.ifelse(v("unequal"), k.i32(2), k.i32(1)), v("ex")),
                    ),
                    k.if_(v("unequal"), k.dcall("bg_shl", v("mp"), k.i32(1))),
                ),
            ),
            # the decimal exponent, estimated below (from the value's binary magnitude) and fixed up once
            e.let("bl", k.i32(0)),
            e.let("fb", v("f")),
            k.loop(
                "bits",
                k.if_(k.eq(v("fb"), _i64(k, 0)), k.brk("bits")),
                e.mb.set(v("fb"), k.ushr(v("fb"), _i64(k, 1))),
                e.mb.set(v("bl"), k.add(v("bl"), e.n(1))),
            ),
            e.let(
                "kk",
                k.trunc(
                    k.ceil(
                        k.sub(
                            k.mul(
                                k.to_f64(k.add(v("ex"), k.sub(v("bl"), e.n(1)))),
                                k.f64(LOG10_2),
                            ),
                            k.f64(1e-10),
                        )
                    )
                ),
            ),
            k.ifelse(
                k.ge(v("kk"), e.n(0)),
                k.dcall("bg_pow10", v("s"), v("kk")),
                e.seq(
                    k.dcall("bg_pow10", v("r"), k.neg(v("kk"))),
                    k.dcall("bg_pow10", v("mp"), k.neg(v("kk"))),
                    k.dcall("bg_pow10", v("mm"), k.neg(v("kk"))),
                ),
            ),
            e.let("even", k.eq(k.band(v("f"), _i64(k, 1)), _i64(k, 0))),
            e.let("t", blk("bg_t")),
            k.dcall("bg_copy", v("t"), v("r")),
            k.dcall("bg_add", v("t"), v("mp")),
            e.let("c", k.dcall("bg_cmp", v("t"), v("s"))),
            k.if_(
                k.or_(k.gt(v("c"), e.n(0)), k.and_(v("even"), k.eq(v("c"), e.n(0)))),
                e.mb.set(v("kk"), k.add(v("kk"), e.n(1))),
                k.dcall("bg_mul", v("s"), e.mb.as_(e.n(10), k.lo("t_u32"))),
            ),
            k.set(k.at(blk("fk"), 0), v("kk")),
            e.let("n", k.i32(0)),
            k.loop(
                "gen",
                k.dcall("bg_mul", v("r"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                k.dcall("bg_mul", v("mp"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                k.dcall("bg_mul", v("mm"), e.mb.as_(e.n(10), k.lo("t_u32"))),
                e.let("q", k.dcall("bg_digit", v("r"), v("s"))),
                e.let("c1", k.dcall("bg_cmp", v("r"), v("mm"))),
                e.let(
                    "tc1",
                    k.or_(
                        k.lt(v("c1"), e.n(0)), k.and_(v("even"), k.eq(v("c1"), e.n(0)))
                    ),
                ),
                k.dcall("bg_copy", v("t"), v("r")),
                k.dcall("bg_add", v("t"), v("mp")),
                e.let("c2", k.dcall("bg_cmp", v("t"), v("s"))),
                e.let(
                    "tc2",
                    k.or_(
                        k.gt(v("c2"), e.n(0)), k.and_(v("even"), k.eq(v("c2"), e.n(0)))
                    ),
                ),
                k.if_(k.ge(v("n"), e.n(30)), trap()),
                k.if_(
                    k.not_(k.or_(v("tc1"), v("tc2"))),
                    put(k.add(blk("fdigits"), v("n")), k.add(v("q"), e.n(ord("0")))),
                    e.mb.set(v("n"), k.add(v("n"), e.n(1))),
                    k.cont("gen"),
                ),
                e.let("last", v("q")),
                k.if_(
                    k.not_(k.and_(v("tc1"), k.not_(v("tc2")))),
                    k.ifelse(
                        k.and_(v("tc2"), k.not_(v("tc1"))),
                        e.mb.set(v("last"), k.add(v("q"), e.n(1))),
                        e.seq(
                            k.dcall("bg_shl", v("r"), k.i32(1)),
                            k.if_(
                                k.ge(k.dcall("bg_cmp", v("r"), v("s")), e.n(0)),
                                e.mb.set(v("last"), k.add(v("q"), e.n(1))),
                            ),
                        ),
                    ),
                ),
                put(k.add(blk("fdigits"), v("n")), k.add(v("last"), e.n(ord("0")))),
                e.mb.set(v("n"), k.add(v("n"), e.n(1))),
                k.brk("gen"),
            ),
            e.ret(v("n")),
        ),
    )

    def write_int(n_):
        """Statements appending the non-negative i32 binding `n_` (at most three digits) to `out`."""
        return [
            k.if_(
                k.ge(n_, e.n(100)),
                _push(e, k, k.add(k.div(n_, e.n(100)), e.n(ord("0")))),
            ),
            k.if_(
                k.ge(n_, e.n(10)),
                _push(e, k, k.add(k.rem(k.div(n_, e.n(10)), e.n(10)), e.n(ord("0")))),
            ),
            _push(e, k, k.add(k.rem(n_, e.n(10)), e.n(ord("0")))),
        ]

    def copy_digits(start, end):
        """Statements appending the digits `start` to `end` (i32 expressions) to `out`."""
        return [
            k.for_("ci", start, end, "copy", k.m(v("out"), "push", digit_at(v("ci"))))
        ]

    def zeros(start, end):
        """Statements appending `end - start` zeros to `out`."""
        return [k.for_("zi", start, end, "zeros", _push(e, k, "0"))]

    k.dep(
        x,
        "f64_text",
        ["out", "x"],
        ["bytes_mut", "t_f64"],
        "str_t",
        e.seq(
            k.set(k.at(blk("fbits"), 0, "t_pf64"), v("x")),
            e.let("bits", k.at(blk("fbits"), 0, "t_pi64")),
            e.let(
                "ebits",
                k.m(
                    k.band(k.ushr(v("bits"), _i64(k, 52)), _i64(k, 0x7FF)),
                    "wrap",
                    k.lo("t_i32"),
                ),
            ),
            e.let("frac", k.band(v("bits"), _i64(k, 0xFFFFFFFFFFFFF))),
            e.let("neg", k.lt(v("bits"), _i64(k, 0))),
            k.if_(k.eq(v("ebits"), e.n(0x7FF)), trap()),
            e.let("start", _out_len(e, k)),
            k.if_(
                k.and_(k.eq(v("ebits"), e.n(0)), k.eq(v("frac"), _i64(k, 0))),
                _push(e, k, "0"),
                k.ret(_appended(e, k, v("start"))),
            ),
            k.if_(v("neg"), _push(e, k, "-")),
            e.let(
                "f",
                k.ifelse(
                    k.eq(v("ebits"), e.n(0)),
                    v("frac"),
                    k.bor(v("frac"), _i64(k, 0x10000000000000)),
                ),
            ),
            e.let(
                "ex",
                k.ifelse(
                    k.eq(v("ebits"), e.n(0)), k.i32(-1074), k.sub(v("ebits"), e.n(1075))
                ),
            ),
            e.let(
                "unequal", k.and_(k.eq(v("frac"), _i64(k, 0)), k.gt(v("ebits"), e.n(1)))
            ),
            e.let("m", k.dcall("f64_digits", v("f"), v("ex"), v("unequal"))),
            e.let("n", k.at(blk("fk"), 0)),
            # ECMAScript's layout: plain digits up to 10^21, a leading `0.` down to 10^-6, else an exponent
            k.ifelse(
                k.and_(k.gt(v("n"), e.n(0)), k.le(v("n"), e.n(21))),
                k.ifelse(
                    k.ge(v("n"), v("m")),
                    e.seq(*copy_digits(k.i32(0), v("m")), *zeros(v("m"), v("n"))),
                    e.seq(
                        *copy_digits(k.i32(0), v("n")),
                        _push(e, k, "."),
                        *copy_digits(v("n"), v("m")),
                    ),
                ),
                k.ifelse(
                    k.and_(k.gt(v("n"), e.n(-6)), k.le(v("n"), e.n(0))),
                    e.seq(
                        _push(e, k, "0"),
                        _push(e, k, "."),
                        *zeros(v("n"), k.i32(0)),
                        *copy_digits(k.i32(0), v("m")),
                    ),
                    e.seq(
                        k.m(v("out"), "push", digit_at(0)),
                        k.if_(
                            k.gt(v("m"), e.n(1)),
                            _push(e, k, "."),
                            *copy_digits(k.i32(1), v("m")),
                        ),
                        _push(e, k, "e"),
                        e.let("ee", k.sub(v("n"), e.n(1))),
                        k.ifelse(
                            k.lt(v("ee"), e.n(0)), _push(e, k, "-"), _push(e, k, "+")
                        ),
                        e.let(
                            "ea",
                            k.ifelse(k.lt(v("ee"), e.n(0)), k.neg(v("ee")), v("ee")),
                        ),
                        *write_int(v("ea")),
                    ),
                ),
            ),
            e.ret(_appended(e, k, v("start"))),
        ),
    )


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
                k.ifelse(
                    k.eq(v("ebits"), e.n(0)), k.i32(-1074), k.sub(v("ebits"), e.n(1075))
                ),
            ),
            e.let(
                "unequal", k.and_(k.eq(v("frac"), _i64(k, 0)), k.gt(v("ebits"), e.n(1)))
            ),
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
                k.and_(
                    k.gt(v("len"), e.n(0)), k.eq(char(v("s"), e.n(0)), e.n(ord("-")))
                ),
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
                            k.if_(
                                k.ne(v("dg"), e.n(0)), e.mb.set(v("sticky"), k.b(True))
                            ),
                        ),
                    ),
                    e.mb.set(v("ndig"), k.add(v("ndig"), e.n(1))),
                    k.ifelse(
                        k.lt(v("n64"), e.n(19)),
                        e.seq(
                            e.mb.set(
                                v("m64"),
                                k.add(
                                    k.mul(v("m64"), _i64(k, 10)), _as_i64(k, v("dg"))
                                ),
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
                            k.add(
                                k.mul(v("exp"), e.n(10)), k.sub(v("c"), e.n(ord("0")))
                            ),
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
