"""The shortest-digits formatting of text-llvm.atz: the big integers (`bigint`) and `f64_text` (`f64_text`), over
the text kit `t` (text_llvm.TextLlvm): its code kit `t.k` and expression builder `t.e`, numbers (`i32`, `i64`, `u32`,
`f64`, `wrap`), the big integers' storage and places (`storage`, `blk`, `n_of`, `limb`, `bg_t`), the digit buffer and
the double's bits (`digit_at`, `fk`, `fbits_f64`, `fbits_i64`), the out buffer (`push`, `out_len`, `appended`), `dep`,
`ifelse`, `trap`, `ceil` and the boolean type `bool_t`.

The digits are Steele & White's free-format generation as Burger & Dybvig state it (exact big-integer arithmetic,
so the digits are the shortest and the result deterministic), laid out as ECMAScript's `Number.prototype.toString`
lays numbers out."""

# The big integers' limbs: enough for `4 * 10^(800 + 309) * 2^1076`.
LIMBS = 176
LOG10_2 = 0.30102999566398114


def big_integers(text_kit, top):
    """The big-integer dependencies over limb blocks (a count, then `LIMBS` u32 limbs, lowest first):
    `bg_zero(a)`, `bg_set(a, n: i64)` (a u64 value), `bg_copy(dst, src)`, `bg_mul(a, m: u32)`, `bg_shl(a, bits)`,
    `bg_pow10(a, k)` (times 10^k), `bg_add(a, b)`, `bg_sub(a, b)` (a >= b), `bg_cmp(a, b)` (-1, 0, 1) and
    `bg_digit(r, s)` (r / s for a quotient below ten, by subtraction: r becomes the remainder). A result past the
    limbs traps."""
    builder, kit = text_kit.builder, text_kit.kit
    use = builder.use
    count_place = text_kit.count_place
    limb = text_kit.limb

    def count(big_integer):
        return text_kit.wrap("t_i32", count_place(big_integer))

    def set_count(big_integer, value):
        if isinstance(value, int):
            value = text_kit.i32(value)
        return kit.set(count_place(big_integer), text_kit.wrap("t_u32", value))

    def normalize(big_integer):
        """Drops the leading zero limbs."""
        return kit.loop(
            "norm",
            kit.if_(kit.eq(count(big_integer), builder.number(0)), kit.brk("norm")),
            kit.if_(
                kit.ne(limb(big_integer, kit.sub(count(big_integer), builder.number(1))), builder.number(0)),
                kit.brk("norm"),
            ),
            set_count(big_integer, kit.sub(count(big_integer), builder.number(1))),
        )

    def i64_or_zero(condition, value):
        return text_kit.if_else(condition, value, text_kit.i64(0))

    text_kit.dependency(top, "bg_zero", ["a"], [text_kit.big_integer_type], "t_void", set_count(use("a"), 0))
    text_kit.dependency(
        top,
        "bg_set",
        ["a", "n"],
        [text_kit.big_integer_type, "t_i64"],
        "t_void",
        kit.set(limb(use("a"), 0), text_kit.wrap("t_u32", use("n"))),
        kit.set(limb(use("a"), 1), text_kit.wrap("t_u32", kit.ushr(use("n"), text_kit.i64(32)))),
        set_count(use("a"), 2),
        normalize(use("a")),
    )
    text_kit.dependency(
        top,
        "bg_copy",
        ["dst", "src"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "t_void",
        set_count(use("dst"), count(use("src"))),
        kit.for_("i", 0, count(use("src")), "copy", kit.set(limb(use("dst"), use("i")), limb(use("src"), use("i")))),
    )
    text_kit.dependency(
        top,
        "bg_mul",
        ["a", "m"],
        [text_kit.big_integer_type, "t_u32"],
        "t_void",
        builder.let("carry", text_kit.i64(0)),
        builder.let("mm", text_kit.wrap("t_i64", use("m"))),
        kit.for_(
            "i",
            0,
            count(use("a")),
            "mul",
            builder.let(
                "t", kit.add(kit.mul(text_kit.wrap("t_i64", limb(use("a"), use("i"))), use("mm")), use("carry"))
            ),
            kit.set(limb(use("a"), use("i")), text_kit.wrap("t_u32", use("t"))),
            builder.module_builder.set(use("carry"), kit.ushr(use("t"), text_kit.i64(32))),
        ),
        kit.if_(
            kit.ne(use("carry"), text_kit.i64(0)),
            kit.if_(kit.ge(count(use("a")), builder.number(LIMBS)), text_kit.trap()),
            kit.set(limb(use("a"), count(use("a"))), text_kit.wrap("t_u32", use("carry"))),
            set_count(use("a"), kit.add(count(use("a")), builder.number(1))),
        ),
    )
    # from the top (one past the last limb, where its top bits land): limb i moves to i + words, carrying `sh` bits
    # from the limb below
    text_kit.dependency(
        top,
        "bg_shl",
        ["a", "bits"],
        [text_kit.big_integer_type, "t_i32"],
        "t_void",
        kit.if_(kit.eq(count(use("a")), builder.number(0)), kit.ret()),
        builder.let("words", kit.div(use("bits"), builder.number(32))),
        builder.let("sh", kit.rem(use("bits"), builder.number(32))),
        builder.let("n", count(use("a"))),
        kit.if_(
            kit.gt(kit.add(kit.add(use("n"), use("words")), builder.number(1)), builder.number(LIMBS)), text_kit.trap()
        ),
        builder.let("i", kit.add(use("n"), builder.number(1))),
        kit.loop(
            "shift",
            kit.if_(kit.eq(use("i"), builder.number(0)), kit.brk("shift")),
            builder.module_builder.set(use("i"), kit.sub(use("i"), builder.number(1))),
            builder.let(
                "hi", i64_or_zero(kit.lt(use("i"), use("n")), text_kit.wrap("t_i64", limb(use("a"), use("i"))))
            ),
            builder.let(
                "lo",
                i64_or_zero(
                    kit.gt(use("i"), builder.number(0)),
                    text_kit.wrap("t_i64", limb(use("a"), kit.sub(use("i"), builder.number(1)))),
                ),
            ),
            builder.let(
                "w",
                kit.ushr(
                    kit.or_(kit.shl(use("hi"), text_kit.i64(32)), use("lo")),
                    text_kit.wrap("t_i64", kit.sub(builder.number(32), use("sh"))),
                ),
            ),
            kit.set(limb(use("a"), kit.add(use("i"), use("words"))), text_kit.wrap("t_u32", use("w"))),
        ),
        kit.for_("j", 0, use("words"), "zero", kit.set(limb(use("a"), use("j")), text_kit.u32(0))),
        set_count(use("a"), kit.add(kit.add(use("n"), use("words")), builder.number(1))),
        normalize(use("a")),
    )
    text_kit.dependency(
        top,
        "bg_pow10",
        ["a", "p"],
        [text_kit.big_integer_type, "t_i32"],
        "t_void",
        builder.let("r", use("p")),
        kit.loop(
            "big",
            kit.if_(kit.lt(use("r"), builder.number(9)), kit.brk("big")),
            kit.call("bg_mul", use("a"), text_kit.u32(1000000000)),
            builder.module_builder.set(use("r"), kit.sub(use("r"), builder.number(9))),
        ),
        kit.loop(
            "small",
            kit.if_(kit.eq(use("r"), builder.number(0)), kit.brk("small")),
            kit.call("bg_mul", use("a"), text_kit.u32(10)),
            builder.module_builder.set(use("r"), kit.sub(use("r"), builder.number(1))),
        ),
    )
    text_kit.dependency(
        top,
        "bg_add",
        ["a", "b"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "t_void",
        builder.let("n", text_kit.if_else(kit.gt(count(use("a")), count(use("b"))), count(use("a")), count(use("b")))),
        kit.if_(kit.ge(use("n"), builder.number(LIMBS)), text_kit.trap()),
        kit.for_("i", count(use("a")), use("n"), "pad", kit.set(limb(use("a"), use("i")), text_kit.u32(0))),
        builder.let("carry", text_kit.i64(0)),
        kit.for_(
            "i",
            0,
            use("n"),
            "add",
            builder.let(
                "t",
                kit.add(
                    kit.add(
                        text_kit.wrap("t_i64", limb(use("a"), use("i"))),
                        i64_or_zero(
                            kit.lt(use("i"), count(use("b"))), text_kit.wrap("t_i64", limb(use("b"), use("i")))
                        ),
                    ),
                    use("carry"),
                ),
            ),
            kit.set(limb(use("a"), use("i")), text_kit.wrap("t_u32", use("t"))),
            builder.module_builder.set(use("carry"), kit.ushr(use("t"), text_kit.i64(32))),
        ),
        kit.set(limb(use("a"), use("n")), text_kit.wrap("t_u32", use("carry"))),
        set_count(use("a"), kit.add(use("n"), builder.number(1))),
        normalize(use("a")),
    )
    text_kit.dependency(
        top,
        "bg_sub",
        ["a", "b"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "t_void",
        builder.let("borrow", text_kit.i64(0)),
        kit.for_(
            "i",
            0,
            count(use("a")),
            "sub",
            builder.let(
                "t",
                kit.sub(
                    kit.sub(
                        text_kit.wrap("t_i64", limb(use("a"), use("i"))),
                        i64_or_zero(
                            kit.lt(use("i"), count(use("b"))), text_kit.wrap("t_i64", limb(use("b"), use("i")))
                        ),
                    ),
                    use("borrow"),
                ),
            ),
            kit.set(limb(use("a"), use("i")), text_kit.wrap("t_u32", use("t"))),
            builder.module_builder.set(
                use("borrow"), text_kit.if_else(kit.lt(use("t"), text_kit.i64(0)), text_kit.i64(1), text_kit.i64(0))
            ),
        ),
        kit.if_(kit.ne(use("borrow"), text_kit.i64(0)), text_kit.trap()),
        normalize(use("a")),
    )
    text_kit.dependency(
        top,
        "bg_cmp",
        ["a", "b"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "t_i32",
        kit.if_(kit.gt(count(use("a")), count(use("b"))), kit.ret(text_kit.i32(1))),
        kit.if_(kit.lt(count(use("a")), count(use("b"))), kit.ret(text_kit.i32(-1))),
        builder.let("i", count(use("a"))),
        kit.loop(
            "cmp",
            kit.if_(kit.eq(use("i"), builder.number(0)), kit.brk("cmp")),
            builder.module_builder.set(use("i"), kit.sub(use("i"), builder.number(1))),
            builder.let("x", text_kit.wrap("t_i64", limb(use("a"), use("i")))),
            builder.let("y", text_kit.wrap("t_i64", limb(use("b"), use("i")))),
            kit.if_(kit.gt(use("x"), use("y")), kit.ret(text_kit.i32(1))),
            kit.if_(kit.lt(use("x"), use("y")), kit.ret(text_kit.i32(-1))),
        ),
        kit.ret(text_kit.i32(0)),
    )
    text_kit.dependency(
        top,
        "bg_digit",
        ["r", "s"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "t_i32",
        builder.let("q", text_kit.i32(0)),
        kit.loop(
            "div",
            kit.if_(kit.lt(kit.call("bg_cmp", use("r"), use("s")), builder.number(0)), kit.brk("div")),
            kit.call("bg_sub", use("r"), use("s")),
            builder.module_builder.set(use("q"), kit.add(use("q"), builder.number(1))),
            kit.if_(kit.gt(use("q"), builder.number(9)), text_kit.trap()),
        ),
        kit.ret(use("q")),
    )


def f64_text(text_kit, top):
    """`f64_text` and its digit generation over the big integers `bg_r`, `bg_s`, `bg_mp`, `bg_mm`, `bg_t`, the digit
    buffer `fdigits` and the decimal point's position `fk`; `fbits` holds a double to read its bits."""
    builder, kit = text_kit.builder, text_kit.kit
    use = builder.use
    for name in ["bg_r", "bg_s", "bg_mp", "bg_mm", "bg_t"]:
        text_kit.storage(top, name, "bg")
    text_kit.storage(top, "fdigits", "digits")
    text_kit.storage(top, "fbits", "f64")
    text_kit.storage(top, "fk", "i32")

    def digit_at(i):
        if isinstance(i, int):
            i = builder.number(i)
        return text_kit.digit_at(i)

    def put(i, digit):
        """Writes the digit byte `c` (an i32 expression) at position `i` of `fdigits`."""
        return kit.set(digit_at(i), text_kit.wrap("t_u8", digit))

    def two_or_one(condition):
        return text_kit.if_else(condition, text_kit.i32(2), text_kit.i32(1))

    def ceil(value):
        return text_kit.ceil(value)

    # The shortest digits of the positive, finite, nonzero double of mantissa `f` (the hidden bit included) and
    # exponent `ex` (value f * 2^ex): written into `fdigits`, their count returned, `fk` set to the decimal point's
    # position (value = 0.d1d2... * 10^fk).
    text_kit.dependency(
        top,
        "f64_digits",
        ["f", "ex", "unequal"],
        ["t_i64", "t_i32", text_kit.bool_type],
        "t_i32",
        builder.let("r", text_kit.block("bg_r")),
        builder.let("s", text_kit.block("bg_s")),
        builder.let("mp", text_kit.block("bg_mp")),
        builder.let("mm", text_kit.block("bg_mm")),
        # r/s = v with the gaps m+/s and m-/s to the neighbours; a power-of-two mantissa has a smaller gap below
        kit.call("bg_set", use("r"), use("f")),
        kit.call("bg_set", use("s"), text_kit.i64(1)),
        kit.call("bg_set", use("mp"), text_kit.i64(1)),
        kit.call("bg_set", use("mm"), text_kit.i64(1)),
        text_kit.if_else(
            kit.ge(use("ex"), builder.number(0)),
            builder.sequence(
                kit.call("bg_shl", use("r"), kit.add(use("ex"), two_or_one(use("unequal")))),
                kit.call("bg_shl", use("s"), two_or_one(use("unequal"))),
                kit.call(
                    "bg_shl",
                    use("mp"),
                    kit.add(use("ex"), text_kit.if_else(use("unequal"), text_kit.i32(1), text_kit.i32(0))),
                ),
                kit.call("bg_shl", use("mm"), use("ex")),
            ),
            builder.sequence(
                kit.call("bg_shl", use("r"), two_or_one(use("unequal"))),
                kit.call("bg_shl", use("s"), kit.sub(two_or_one(use("unequal")), use("ex"))),
                kit.if_(use("unequal"), kit.call("bg_shl", use("mp"), text_kit.i32(1))),
            ),
        ),
        # the decimal exponent, estimated below (from the value's binary magnitude) and fixed up once
        builder.let("bl", text_kit.i32(0)),
        builder.let("fb", use("f")),
        kit.loop(
            "bits",
            kit.if_(kit.eq(use("fb"), text_kit.i64(0)), kit.brk("bits")),
            builder.module_builder.set(use("fb"), kit.ushr(use("fb"), text_kit.i64(1))),
            builder.module_builder.set(use("bl"), kit.add(use("bl"), builder.number(1))),
        ),
        builder.let(
            "kk",
            kit.m(
                ceil(
                    kit.sub(
                        kit.mul(
                            kit.m(
                                kit.add(use("ex"), kit.sub(use("bl"), builder.number(1))), "to_float", kit.lo("t_f64")
                            ),
                            text_kit.f64(LOG10_2),
                        ),
                        text_kit.f64(1e-10),
                    )
                ),
                "trunc",
                kit.lo("t_i32"),
            ),
        ),
        text_kit.if_else(
            kit.ge(use("kk"), builder.number(0)),
            kit.call("bg_pow10", use("s"), use("kk")),
            builder.sequence(
                kit.call("bg_pow10", use("r"), kit.neg(use("kk"))),
                kit.call("bg_pow10", use("mp"), kit.neg(use("kk"))),
                kit.call("bg_pow10", use("mm"), kit.neg(use("kk"))),
            ),
        ),
        builder.let("even", kit.eq(kit.and_(use("f"), text_kit.i64(1)), text_kit.i64(0))),
        builder.let("t", text_kit.block("bg_t")),
        kit.call("bg_copy", use("t"), use("r")),
        kit.call("bg_add", use("t"), use("mp")),
        builder.let("c", kit.call("bg_cmp", use("t"), use("s"))),
        kit.if_(
            kit.or_(kit.gt(use("c"), builder.number(0)), kit.and_(use("even"), kit.eq(use("c"), builder.number(0)))),
            builder.module_builder.set(use("kk"), kit.add(use("kk"), builder.number(1))),
            kit.call("bg_mul", use("s"), text_kit.u32(10)),
        ),
        kit.set(text_kit.decimal_point(), use("kk")),
        builder.let("n", text_kit.i32(0)),
        kit.loop(
            "gen",
            kit.call("bg_mul", use("r"), text_kit.u32(10)),
            kit.call("bg_mul", use("mp"), text_kit.u32(10)),
            kit.call("bg_mul", use("mm"), text_kit.u32(10)),
            builder.let("q", kit.call("bg_digit", use("r"), use("s"))),
            builder.let("c1", kit.call("bg_cmp", use("r"), use("mm"))),
            builder.let(
                "tc1",
                kit.or_(
                    kit.lt(use("c1"), builder.number(0)), kit.and_(use("even"), kit.eq(use("c1"), builder.number(0)))
                ),
            ),
            kit.call("bg_copy", use("t"), use("r")),
            kit.call("bg_add", use("t"), use("mp")),
            builder.let("c2", kit.call("bg_cmp", use("t"), use("s"))),
            builder.let(
                "tc2",
                kit.or_(
                    kit.gt(use("c2"), builder.number(0)), kit.and_(use("even"), kit.eq(use("c2"), builder.number(0)))
                ),
            ),
            kit.if_(kit.ge(use("n"), builder.number(30)), text_kit.trap()),
            kit.if_(
                kit.not_(kit.or_(use("tc1"), use("tc2"))),
                put(use("n"), kit.add(use("q"), builder.number(ord("0")))),
                builder.module_builder.set(use("n"), kit.add(use("n"), builder.number(1))),
                kit.cont("gen"),
            ),
            builder.let("last", use("q")),
            kit.if_(
                kit.not_(kit.and_(use("tc1"), kit.not_(use("tc2")))),
                text_kit.if_else(
                    kit.and_(use("tc2"), kit.not_(use("tc1"))),
                    builder.module_builder.set(use("last"), kit.add(use("q"), builder.number(1))),
                    builder.sequence(
                        kit.call("bg_shl", use("r"), text_kit.i32(1)),
                        kit.if_(
                            kit.ge(kit.call("bg_cmp", use("r"), use("s")), builder.number(0)),
                            builder.module_builder.set(use("last"), kit.add(use("q"), builder.number(1))),
                        ),
                    ),
                ),
            ),
            put(use("n"), kit.add(use("last"), builder.number(ord("0")))),
            builder.module_builder.set(use("n"), kit.add(use("n"), builder.number(1))),
            kit.brk("gen"),
        ),
        kit.ret(use("n")),
    )

    def write_int(value):
        """Statements appending the non-negative i32 binding `n_` (at most three digits) to `out`."""
        return [
            kit.if_(
                kit.ge(value, builder.number(100)),
                text_kit.push(kit.add(kit.div(value, builder.number(100)), builder.number(ord("0")))),
            ),
            kit.if_(
                kit.ge(value, builder.number(10)),
                text_kit.push(
                    kit.add(kit.rem(kit.div(value, builder.number(10)), builder.number(10)), builder.number(ord("0")))
                ),
            ),
            text_kit.push(kit.add(kit.rem(value, builder.number(10)), builder.number(ord("0")))),
        ]

    def copy_digits(start, end):
        """Statements appending the digits `start` to `end` (i32 expressions) to `out`."""
        return [kit.for_("ci", start, end, "copy", kit.m(use("out"), "push", digit_at(use("ci"))))]

    def zeros(start, end):
        """Statements appending `end - start` zeros to `out`."""
        return [kit.for_("zi", start, end, "zeros", text_kit.push("0"))]

    def i32(number):
        return text_kit.i32(number)

    text_kit.dependency(
        top,
        "f64_text",
        ["out", "x"],
        ["bytes_mut", "t_f64"],
        "str_t",
        kit.set(text_kit.bits_f64(), use("x")),
        builder.let("bits", text_kit.bits_i64()),
        builder.let(
            "ebits", text_kit.wrap("t_i32", kit.and_(kit.ushr(use("bits"), text_kit.i64(52)), text_kit.i64(0x7FF)))
        ),
        builder.let("frac", kit.and_(use("bits"), text_kit.i64(0xFFFFFFFFFFFFF))),
        builder.let("neg", kit.lt(use("bits"), text_kit.i64(0))),
        kit.if_(kit.eq(use("ebits"), builder.number(0x7FF)), text_kit.trap()),
        builder.let("start", text_kit.out_length()),
        kit.if_(
            kit.and_(kit.eq(use("ebits"), builder.number(0)), kit.eq(use("frac"), text_kit.i64(0))),
            text_kit.push("0"),
            kit.ret(text_kit.appended(use("start"))),
        ),
        kit.if_(use("neg"), text_kit.push("-")),
        builder.let(
            "f",
            text_kit.if_else(
                kit.eq(use("ebits"), builder.number(0)),
                use("frac"),
                kit.or_(use("frac"), text_kit.i64(0x10000000000000)),
            ),
        ),
        builder.let(
            "ex",
            text_kit.if_else(
                kit.eq(use("ebits"), builder.number(0)), i32(-1074), kit.sub(use("ebits"), builder.number(1075))
            ),
        ),
        builder.let("unequal", kit.and_(kit.eq(use("frac"), text_kit.i64(0)), kit.gt(use("ebits"), builder.number(1)))),
        builder.let("m", kit.call("f64_digits", use("f"), use("ex"), use("unequal"))),
        builder.let("n", text_kit.decimal_point()),
        # ECMAScript's layout: plain digits up to 10^21, a leading `0.` down to 10^-6, else an exponent
        text_kit.if_else(
            kit.and_(kit.gt(use("n"), builder.number(0)), kit.le(use("n"), builder.number(21))),
            text_kit.if_else(
                kit.ge(use("n"), use("m")),
                builder.sequence(*copy_digits(i32(0), use("m")), *zeros(use("m"), use("n"))),
                builder.sequence(*copy_digits(i32(0), use("n")), text_kit.push("."), *copy_digits(use("n"), use("m"))),
            ),
            text_kit.if_else(
                kit.and_(kit.gt(use("n"), builder.number(-6)), kit.le(use("n"), builder.number(0))),
                builder.sequence(
                    text_kit.push("0"), text_kit.push("."), *zeros(use("n"), i32(0)), *copy_digits(i32(0), use("m"))
                ),
                builder.sequence(
                    kit.m(use("out"), "push", digit_at(0)),
                    kit.if_(kit.gt(use("m"), builder.number(1)), text_kit.push("."), *copy_digits(i32(1), use("m"))),
                    text_kit.push("e"),
                    builder.let("ee", kit.sub(use("n"), builder.number(1))),
                    text_kit.if_else(kit.lt(use("ee"), builder.number(0)), text_kit.push("-"), text_kit.push("+")),
                    builder.let(
                        "ea", text_kit.if_else(kit.lt(use("ee"), builder.number(0)), kit.neg(use("ee")), use("ee"))
                    ),
                    *write_int(use("ea")),
                ),
            ),
        ),
        kit.ret(text_kit.appended(use("start"))),
    )
