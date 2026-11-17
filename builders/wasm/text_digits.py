"""The shortest-digits formatting of text-wasm.atz and text-llvm.atz, one source for both targets: the big integers
(`bigint`) and `f64_text` (`f64_text`), over a target's text kit `t` (text_wasm.TextWat, text_llvm.TextLlvm): its
code kit `t.k` and expression builder `t.e`, numbers (`i32`, `i64`, `u32`, `f64`, `wrap`), the big integers' storage
and places (`storage`, `blk`, `n_of`, `limb`, `bg_t`), the digit buffer and the double's bits (`digit_at`, `fk`,
`fbits_f64`, `fbits_i64`), the out buffer (`push`, `out_len`, `appended`), `dep`, `ifelse`, `trap`, `ceil` and the
boolean type `bool_t`.

The digits are Steele & White's free-format generation as Burger & Dybvig state it (exact big-integer arithmetic,
so the digits are the shortest and the result deterministic), laid out as ECMAScript's `Number.prototype.toString`
lays numbers out."""

# The big integers' limbs: enough for `4 * 10^(DIGITS_MAX + 309) * 2^1076` (text_wasm.DIGITS_MAX: its parse's).
LIMBS = 176
LOG10_2 = 0.30102999566398114

def bigint(t, x):
    """The big-integer dependencies over limb blocks (a count, then `LIMBS` u32 limbs, lowest first):
    `bg_zero(a)`, `bg_set(a, n: i64)` (a u64 value), `bg_copy(dst, src)`, `bg_mul(a, m: u32)`, `bg_shl(a, bits)`,
    `bg_pow10(a, k)` (times 10^k), `bg_add(a, b)`, `bg_sub(a, b)` (a >= b), `bg_cmp(a, b)` (-1, 0, 1) and
    `bg_digit(r, s)` (r / s for a quotient below ten, by subtraction: r becomes the remainder). A result past the
    limbs traps."""
    e, k = t.e, t.k
    v = e.v
    n_of = t.n_of
    limb = t.limb

    def count(a):
        return t.wrap("t_i32", n_of(a))

    def set_count(a, n):
        if isinstance(n, int):
            n = t.i32(n)
        return k.set(n_of(a), t.wrap("t_u32", n))

    def normalize(a):
        """Drops the leading zero limbs."""
        return k.loop(
            "norm",
            k.if_(k.eq(count(a), e.n(0)), k.brk("norm")),
            k.if_(k.ne(limb(a, k.sub(count(a), e.n(1))), e.n(0)), k.brk("norm")),
            set_count(a, k.sub(count(a), e.n(1))),
        )

    def i64_or_zero(cond, value):
        return t.ifelse(cond, value, t.i64(0))

    t.dep(x, "bg_zero", ["a"], [t.bg_t], "t_void", set_count(v("a"), 0))
    t.dep(
        x,
        "bg_set",
        ["a", "n"],
        [t.bg_t, "t_i64"],
        "t_void",
        k.set(limb(v("a"), 0), t.wrap("t_u32", v("n"))),
        k.set(limb(v("a"), 1), t.wrap("t_u32", k.ushr(v("n"), t.i64(32)))),
        set_count(v("a"), 2),
        normalize(v("a")),
    )
    t.dep(
        x,
        "bg_copy",
        ["dst", "src"],
        [t.bg_t, t.bg_t],
        "t_void",
        set_count(v("dst"), count(v("src"))),
        k.for_("i", 0, count(v("src")), "copy", k.set(limb(v("dst"), v("i")), limb(v("src"), v("i")))),
    )
    t.dep(
        x,
        "bg_mul",
        ["a", "m"],
        [t.bg_t, "t_u32"],
        "t_void",
        e.let("carry", t.i64(0)),
        e.let("mm", t.wrap("t_i64", v("m"))),
        k.for_(
            "i",
            0,
            count(v("a")),
            "mul",
            e.let("t", k.add(k.mul(t.wrap("t_i64", limb(v("a"), v("i"))), v("mm")), v("carry"))),
            k.set(limb(v("a"), v("i")), t.wrap("t_u32", v("t"))),
            e.mb.set(v("carry"), k.ushr(v("t"), t.i64(32))),
        ),
        k.if_(
            k.ne(v("carry"), t.i64(0)),
            k.if_(k.ge(count(v("a")), e.n(LIMBS)), t.trap()),
            k.set(limb(v("a"), count(v("a"))), t.wrap("t_u32", v("carry"))),
            set_count(v("a"), k.add(count(v("a")), e.n(1))),
        ),
    )
    # from the top (one past the last limb, where its top bits land): limb i moves to i + words, carrying `sh` bits
    # from the limb below
    t.dep(
        x,
        "bg_shl",
        ["a", "bits"],
        [t.bg_t, "t_i32"],
        "t_void",
        k.if_(k.eq(count(v("a")), e.n(0)), k.ret()),
        e.let("words", k.div(v("bits"), e.n(32))),
        e.let("sh", k.rem(v("bits"), e.n(32))),
        e.let("n", count(v("a"))),
        k.if_(k.gt(k.add(k.add(v("n"), v("words")), e.n(1)), e.n(LIMBS)), t.trap()),
        e.let("i", k.add(v("n"), e.n(1))),
        k.loop(
            "shift",
            k.if_(k.eq(v("i"), e.n(0)), k.brk("shift")),
            e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
            e.let("hi", i64_or_zero(k.lt(v("i"), v("n")), t.wrap("t_i64", limb(v("a"), v("i"))))),
            e.let("lo", i64_or_zero(k.gt(v("i"), e.n(0)), t.wrap("t_i64", limb(v("a"), k.sub(v("i"), e.n(1)))))),
            e.let("w", k.ushr(k.or_(k.shl(v("hi"), t.i64(32)), v("lo")), t.wrap("t_i64", k.sub(e.n(32), v("sh"))))),
            k.set(limb(v("a"), k.add(v("i"), v("words"))), t.wrap("t_u32", v("w"))),
        ),
        k.for_("j", 0, v("words"), "zero", k.set(limb(v("a"), v("j")), t.u32(0))),
        set_count(v("a"), k.add(k.add(v("n"), v("words")), e.n(1))),
        normalize(v("a")),
    )
    t.dep(
        x,
        "bg_pow10",
        ["a", "p"],
        [t.bg_t, "t_i32"],
        "t_void",
        e.let("r", v("p")),
        k.loop(
            "big",
            k.if_(k.lt(v("r"), e.n(9)), k.brk("big")),
            k.call("bg_mul", v("a"), t.u32(1000000000)),
            e.mb.set(v("r"), k.sub(v("r"), e.n(9))),
        ),
        k.loop(
            "small",
            k.if_(k.eq(v("r"), e.n(0)), k.brk("small")),
            k.call("bg_mul", v("a"), t.u32(10)),
            e.mb.set(v("r"), k.sub(v("r"), e.n(1))),
        ),
    )
    t.dep(
        x,
        "bg_add",
        ["a", "b"],
        [t.bg_t, t.bg_t],
        "t_void",
        e.let("n", t.ifelse(k.gt(count(v("a")), count(v("b"))), count(v("a")), count(v("b")))),
        k.if_(k.ge(v("n"), e.n(LIMBS)), t.trap()),
        k.for_("i", count(v("a")), v("n"), "pad", k.set(limb(v("a"), v("i")), t.u32(0))),
        e.let("carry", t.i64(0)),
        k.for_(
            "i",
            0,
            v("n"),
            "add",
            e.let(
                "t",
                k.add(
                    k.add(
                        t.wrap("t_i64", limb(v("a"), v("i"))),
                        i64_or_zero(k.lt(v("i"), count(v("b"))), t.wrap("t_i64", limb(v("b"), v("i")))),
                    ),
                    v("carry"),
                ),
            ),
            k.set(limb(v("a"), v("i")), t.wrap("t_u32", v("t"))),
            e.mb.set(v("carry"), k.ushr(v("t"), t.i64(32))),
        ),
        k.set(limb(v("a"), v("n")), t.wrap("t_u32", v("carry"))),
        set_count(v("a"), k.add(v("n"), e.n(1))),
        normalize(v("a")),
    )
    t.dep(
        x,
        "bg_sub",
        ["a", "b"],
        [t.bg_t, t.bg_t],
        "t_void",
        e.let("borrow", t.i64(0)),
        k.for_(
            "i",
            0,
            count(v("a")),
            "sub",
            e.let(
                "t",
                k.sub(
                    k.sub(
                        t.wrap("t_i64", limb(v("a"), v("i"))),
                        i64_or_zero(k.lt(v("i"), count(v("b"))), t.wrap("t_i64", limb(v("b"), v("i")))),
                    ),
                    v("borrow"),
                ),
            ),
            k.set(limb(v("a"), v("i")), t.wrap("t_u32", v("t"))),
            e.mb.set(v("borrow"), t.ifelse(k.lt(v("t"), t.i64(0)), t.i64(1), t.i64(0))),
        ),
        k.if_(k.ne(v("borrow"), t.i64(0)), t.trap()),
        normalize(v("a")),
    )
    t.dep(
        x,
        "bg_cmp",
        ["a", "b"],
        [t.bg_t, t.bg_t],
        "t_i32",
        k.if_(k.gt(count(v("a")), count(v("b"))), k.ret(t.i32(1))),
        k.if_(k.lt(count(v("a")), count(v("b"))), k.ret(t.i32(-1))),
        e.let("i", count(v("a"))),
        k.loop(
            "cmp",
            k.if_(k.eq(v("i"), e.n(0)), k.brk("cmp")),
            e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
            e.let("x", t.wrap("t_i64", limb(v("a"), v("i")))),
            e.let("y", t.wrap("t_i64", limb(v("b"), v("i")))),
            k.if_(k.gt(v("x"), v("y")), k.ret(t.i32(1))),
            k.if_(k.lt(v("x"), v("y")), k.ret(t.i32(-1))),
        ),
        k.ret(t.i32(0)),
    )
    t.dep(
        x,
        "bg_digit",
        ["r", "s"],
        [t.bg_t, t.bg_t],
        "t_i32",
        e.let("q", t.i32(0)),
        k.loop(
            "div",
            k.if_(k.lt(k.call("bg_cmp", v("r"), v("s")), e.n(0)), k.brk("div")),
            k.call("bg_sub", v("r"), v("s")),
            e.mb.set(v("q"), k.add(v("q"), e.n(1))),
            k.if_(k.gt(v("q"), e.n(9)), t.trap()),
        ),
        k.ret(v("q")),
    )


def f64_text(t, x):
    """`f64_text` and its digit generation over the big integers `bg_r`, `bg_s`, `bg_mp`, `bg_mm`, `bg_t`, the digit
    buffer `fdigits` and the decimal point's position `fk`; `fbits` holds a double to read its bits."""
    e, k = t.e, t.k
    v = e.v
    for name in ["bg_r", "bg_s", "bg_mp", "bg_mm", "bg_t"]:
        t.storage(x, name, "bg")
    t.storage(x, "fdigits", "digits")
    t.storage(x, "fbits", "f64")
    t.storage(x, "fk", "i32")

    def digit_at(i):
        if isinstance(i, int):
            i = e.n(i)
        return t.digit_at(i)

    def put(i, c):
        """Writes the digit byte `c` (an i32 expression) at position `i` of `fdigits`."""
        return k.set(digit_at(i), t.wrap("t_u8", c))

    def two_or_one(cond):
        return t.ifelse(cond, t.i32(2), t.i32(1))

    def ceil(f):
        return t.ceil(f)

    # The shortest digits of the positive, finite, nonzero double of mantissa `f` (the hidden bit included) and
    # exponent `ex` (value f * 2^ex): written into `fdigits`, their count returned, `fk` set to the decimal point's
    # position (value = 0.d1d2... * 10^fk).
    t.dep(
        x,
        "f64_digits",
        ["f", "ex", "unequal"],
        ["t_i64", "t_i32", t.bool_t],
        "t_i32",
        e.let("r", t.blk("bg_r")),
        e.let("s", t.blk("bg_s")),
        e.let("mp", t.blk("bg_mp")),
        e.let("mm", t.blk("bg_mm")),
        # r/s = v with the gaps m+/s and m-/s to the neighbours; a power-of-two mantissa has a smaller gap below
        k.call("bg_set", v("r"), v("f")),
        k.call("bg_set", v("s"), t.i64(1)),
        k.call("bg_set", v("mp"), t.i64(1)),
        k.call("bg_set", v("mm"), t.i64(1)),
        t.ifelse(
            k.ge(v("ex"), e.n(0)),
            e.seq(
                k.call("bg_shl", v("r"), k.add(v("ex"), two_or_one(v("unequal")))),
                k.call("bg_shl", v("s"), two_or_one(v("unequal"))),
                k.call(
                    "bg_shl",
                    v("mp"),
                    k.add(v("ex"), t.ifelse(v("unequal"), t.i32(1), t.i32(0))),
                ),
                k.call("bg_shl", v("mm"), v("ex")),
            ),
            e.seq(
                k.call("bg_shl", v("r"), two_or_one(v("unequal"))),
                k.call("bg_shl", v("s"), k.sub(two_or_one(v("unequal")), v("ex"))),
                k.if_(v("unequal"), k.call("bg_shl", v("mp"), t.i32(1))),
            ),
        ),
        # the decimal exponent, estimated below (from the value's binary magnitude) and fixed up once
        e.let("bl", t.i32(0)),
        e.let("fb", v("f")),
        k.loop(
            "bits",
            k.if_(k.eq(v("fb"), t.i64(0)), k.brk("bits")),
            e.mb.set(v("fb"), k.ushr(v("fb"), t.i64(1))),
            e.mb.set(v("bl"), k.add(v("bl"), e.n(1))),
        ),
        e.let(
            "kk",
            k.m(
                ceil(
                    k.sub(
                        k.mul(k.m(k.add(v("ex"), k.sub(v("bl"), e.n(1))), "to_float", k.lo("t_f64")), t.f64(LOG10_2)),
                        t.f64(1e-10),
                    )
                ),
                "trunc",
                k.lo("t_i32"),
            ),
        ),
        t.ifelse(
            k.ge(v("kk"), e.n(0)),
            k.call("bg_pow10", v("s"), v("kk")),
            e.seq(
                k.call("bg_pow10", v("r"), k.neg(v("kk"))),
                k.call("bg_pow10", v("mp"), k.neg(v("kk"))),
                k.call("bg_pow10", v("mm"), k.neg(v("kk"))),
            ),
        ),
        e.let("even", k.eq(k.and_(v("f"), t.i64(1)), t.i64(0))),
        e.let("t", t.blk("bg_t")),
        k.call("bg_copy", v("t"), v("r")),
        k.call("bg_add", v("t"), v("mp")),
        e.let("c", k.call("bg_cmp", v("t"), v("s"))),
        k.if_(
            k.or_(k.gt(v("c"), e.n(0)), k.and_(v("even"), k.eq(v("c"), e.n(0)))),
            e.mb.set(v("kk"), k.add(v("kk"), e.n(1))),
            k.call("bg_mul", v("s"), t.u32(10)),
        ),
        k.set(t.fk(), v("kk")),
        e.let("n", t.i32(0)),
        k.loop(
            "gen",
            k.call("bg_mul", v("r"), t.u32(10)),
            k.call("bg_mul", v("mp"), t.u32(10)),
            k.call("bg_mul", v("mm"), t.u32(10)),
            e.let("q", k.call("bg_digit", v("r"), v("s"))),
            e.let("c1", k.call("bg_cmp", v("r"), v("mm"))),
            e.let("tc1", k.or_(k.lt(v("c1"), e.n(0)), k.and_(v("even"), k.eq(v("c1"), e.n(0))))),
            k.call("bg_copy", v("t"), v("r")),
            k.call("bg_add", v("t"), v("mp")),
            e.let("c2", k.call("bg_cmp", v("t"), v("s"))),
            e.let("tc2", k.or_(k.gt(v("c2"), e.n(0)), k.and_(v("even"), k.eq(v("c2"), e.n(0))))),
            k.if_(k.ge(v("n"), e.n(30)), t.trap()),
            k.if_(
                k.not_(k.or_(v("tc1"), v("tc2"))),
                put(v("n"), k.add(v("q"), e.n(ord("0")))),
                e.mb.set(v("n"), k.add(v("n"), e.n(1))),
                k.cont("gen"),
            ),
            e.let("last", v("q")),
            k.if_(
                k.not_(k.and_(v("tc1"), k.not_(v("tc2")))),
                t.ifelse(
                    k.and_(v("tc2"), k.not_(v("tc1"))),
                    e.mb.set(v("last"), k.add(v("q"), e.n(1))),
                    e.seq(
                        k.call("bg_shl", v("r"), t.i32(1)),
                        k.if_(
                            k.ge(k.call("bg_cmp", v("r"), v("s")), e.n(0)),
                            e.mb.set(v("last"), k.add(v("q"), e.n(1))),
                        ),
                    ),
                ),
            ),
            put(v("n"), k.add(v("last"), e.n(ord("0")))),
            e.mb.set(v("n"), k.add(v("n"), e.n(1))),
            k.brk("gen"),
        ),
        k.ret(v("n")),
    )

    def write_int(n_):
        """Statements appending the non-negative i32 binding `n_` (at most three digits) to `out`."""
        return [
            k.if_(k.ge(n_, e.n(100)), t.push(k.add(k.div(n_, e.n(100)), e.n(ord("0"))))),
            k.if_(k.ge(n_, e.n(10)), t.push(k.add(k.rem(k.div(n_, e.n(10)), e.n(10)), e.n(ord("0"))))),
            t.push(k.add(k.rem(n_, e.n(10)), e.n(ord("0")))),
        ]

    def copy_digits(start, end):
        """Statements appending the digits `start` to `end` (i32 expressions) to `out`."""
        return [k.for_("ci", start, end, "copy", k.m(v("out"), "push", digit_at(v("ci"))))]

    def zeros(start, end):
        """Statements appending `end - start` zeros to `out`."""
        return [k.for_("zi", start, end, "zeros", t.push("0"))]

    def i32(n):
        return t.i32(n)

    t.dep(
        x,
        "f64_text",
        ["out", "x"],
        ["bytes_mut", "t_f64"],
        "str_t",
        k.set(t.fbits_f64(), v("x")),
        e.let("bits", t.fbits_i64()),
        e.let("ebits", t.wrap("t_i32", k.and_(k.ushr(v("bits"), t.i64(52)), t.i64(0x7FF)))),
        e.let("frac", k.and_(v("bits"), t.i64(0xFFFFFFFFFFFFF))),
        e.let("neg", k.lt(v("bits"), t.i64(0))),
        k.if_(k.eq(v("ebits"), e.n(0x7FF)), t.trap()),
        e.let("start", t.out_len()),
        k.if_(
            k.and_(k.eq(v("ebits"), e.n(0)), k.eq(v("frac"), t.i64(0))),
            t.push("0"),
            k.ret(t.appended(v("start"))),
        ),
        k.if_(v("neg"), t.push("-")),
        e.let("f", t.ifelse(k.eq(v("ebits"), e.n(0)), v("frac"), k.or_(v("frac"), t.i64(0x10000000000000)))),
        e.let("ex", t.ifelse(k.eq(v("ebits"), e.n(0)), i32(-1074), k.sub(v("ebits"), e.n(1075)))),
        e.let("unequal", k.and_(k.eq(v("frac"), t.i64(0)), k.gt(v("ebits"), e.n(1)))),
        e.let("m", k.call("f64_digits", v("f"), v("ex"), v("unequal"))),
        e.let("n", t.fk()),
        # ECMAScript's layout: plain digits up to 10^21, a leading `0.` down to 10^-6, else an exponent
        t.ifelse(
            k.and_(k.gt(v("n"), e.n(0)), k.le(v("n"), e.n(21))),
            t.ifelse(
                k.ge(v("n"), v("m")),
                e.seq(*copy_digits(i32(0), v("m")), *zeros(v("m"), v("n"))),
                e.seq(*copy_digits(i32(0), v("n")), t.push("."), *copy_digits(v("n"), v("m"))),
            ),
            t.ifelse(
                k.and_(k.gt(v("n"), e.n(-6)), k.le(v("n"), e.n(0))),
                e.seq(t.push("0"), t.push("."), *zeros(v("n"), i32(0)), *copy_digits(i32(0), v("m"))),
                e.seq(
                    k.m(v("out"), "push", digit_at(0)),
                    k.if_(k.gt(v("m"), e.n(1)), t.push("."), *copy_digits(i32(1), v("m"))),
                    t.push("e"),
                    e.let("ee", k.sub(v("n"), e.n(1))),
                    t.ifelse(k.lt(v("ee"), e.n(0)), t.push("-"), t.push("+")),
                    e.let("ea", t.ifelse(k.lt(v("ee"), e.n(0)), k.neg(v("ee")), v("ee"))),
                    *write_int(v("ea")),
                ),
            ),
        ),
        k.ret(t.appended(v("start"))),
    )
