"""The shortest-digits formatting of text_llvm.atz: the big integers (`big_integers`) and `f64_text` (`f64_text`),
over the text kit `text_kit` (text_llvm.TextLlvm): its code kit `text_kit.kit` and source builder `text_kit.builder`,
numbers (`i32`, `i64`, `u32`, `f64`, `wrap`), the big integers' storage and places (`storage`, `block`, `count_place`,
`limb`, `big_integer_type`), the digit buffer and the double's bits (`digit_at`, `decimal_point`, `bits_f64`,
`bits_i64`), the out buffer (`push`, `out_length`, `appended`), `dependency`, `if_else`, `trap`, `ceil` and the boolean
type `bool_type`.

The digits are Steele & White's free-format generation as Burger & Dybvig state it (exact big-integer arithmetic,
so the digits are the shortest and the result deterministic), laid out as ECMAScript's `Number.prototype.toString`
lays numbers out."""

# The big integers' limbs: enough for `4 * 10^(800 + 309) * 2^1076`.
LIMBS = 176
LOG10_2 = 0.30102999566398114


def big_integers(text_kit, top):
    """The big-integer dependencies over limb blocks (a count, then `LIMBS` u32 limbs, lowest first):
    `big_integer_zero(value)`, `big_integer_set(value, number: i64)` (a u64 value), `big_integer_copy(destination,
    source)`, `big_integer_multiply(value, multiplier: u32)`, `big_integer_shift_left(value, bits)`,
    `big_integer_power_of_10(value, power)` (times 10^power), `big_integer_add(value, other)`,
    `big_integer_subtract(value, other)` (value >= other), `big_integer_compare(value, other)` (-1, 0, 1) and
    `big_integer_digit(remaining, denominator)` (remaining / denominator for a quotient below ten, by subtraction:
    remaining becomes the remainder). A result past the
    limbs traps."""
    builder, kit = text_kit.builder, text_kit.kit
    use = builder.use
    count_place = text_kit.count_place
    limb = text_kit.limb

    def count(big_integer):
        return text_kit.wrap("type_i32", count_place(big_integer))

    def set_count(big_integer, value):
        if isinstance(value, int):
            value = text_kit.i32(value)
        return kit.set(count_place(big_integer), text_kit.wrap("type_u32", value))

    def normalize(big_integer):
        """Drops the leading zero limbs."""
        return kit.loop(
            "normalize",
            kit.if_(kit.equal(count(big_integer), builder.number(0)), kit.break_("normalize")),
            kit.if_(
                kit.not_equal(
                    limb(big_integer, kit.subtract(count(big_integer), builder.number(1))), builder.number(0)
                ),
                kit.break_("normalize"),
            ),
            set_count(big_integer, kit.subtract(count(big_integer), builder.number(1))),
        )

    def i64_or_zero(condition, value):
        return text_kit.if_else(condition, value, text_kit.i64(0))

    text_kit.dependency(
        top, "big_integer_zero", ["value"], [text_kit.big_integer_type], "type_void", set_count(use("value"), 0)
    )
    text_kit.dependency(
        top,
        "big_integer_set",
        ["value", "number"],
        [text_kit.big_integer_type, "type_i64"],
        "type_void",
        kit.set(limb(use("value"), 0), text_kit.wrap("type_u32", use("number"))),
        kit.set(
            limb(use("value"), 1), text_kit.wrap("type_u32", kit.shift_right_unsigned(use("number"), text_kit.i64(32)))
        ),
        set_count(use("value"), 2),
        normalize(use("value")),
    )
    text_kit.dependency(
        top,
        "big_integer_copy",
        ["destination", "source"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "type_void",
        set_count(use("destination"), count(use("source"))),
        kit.for_(
            "i",
            0,
            count(use("source")),
            "copy",
            kit.set(limb(use("destination"), use("i")), limb(use("source"), use("i"))),
        ),
    )
    text_kit.dependency(
        top,
        "big_integer_multiply",
        ["value", "multiplier"],
        [text_kit.big_integer_type, "type_u32"],
        "type_void",
        builder.let("carry", text_kit.i64(0)),
        builder.let("multiplier_i64", text_kit.wrap("type_i64", use("multiplier"))),
        kit.for_(
            "i",
            0,
            count(use("value")),
            "multiply",
            builder.let(
                "limb_result",
                kit.add(
                    kit.multiply(text_kit.wrap("type_i64", limb(use("value"), use("i"))), use("multiplier_i64")),
                    use("carry"),
                ),
            ),
            kit.set(limb(use("value"), use("i")), text_kit.wrap("type_u32", use("limb_result"))),
            builder.module_builder.set(use("carry"), kit.shift_right_unsigned(use("limb_result"), text_kit.i64(32))),
        ),
        kit.if_(
            kit.not_equal(use("carry"), text_kit.i64(0)),
            kit.if_(kit.greater_equal(count(use("value")), builder.number(LIMBS)), text_kit.trap()),
            kit.set(limb(use("value"), count(use("value"))), text_kit.wrap("type_u32", use("carry"))),
            set_count(use("value"), kit.add(count(use("value")), builder.number(1))),
        ),
    )
    # from the top (one past the last limb, where its top bits land): limb i moves to i + words, carrying
    # `bit_shift` bits from the limb below
    text_kit.dependency(
        top,
        "big_integer_shift_left",
        ["value", "bits"],
        [text_kit.big_integer_type, "type_i32"],
        "type_void",
        kit.if_(kit.equal(count(use("value")), builder.number(0)), kit.return_()),
        builder.let("words", kit.divide(use("bits"), builder.number(32))),
        builder.let("bit_shift", kit.remainder(use("bits"), builder.number(32))),
        builder.let("number", count(use("value"))),
        kit.if_(
            kit.greater(kit.add(kit.add(use("number"), use("words")), builder.number(1)), builder.number(LIMBS)),
            text_kit.trap(),
        ),
        builder.let("i", kit.add(use("number"), builder.number(1))),
        kit.loop(
            "shift",
            kit.if_(kit.equal(use("i"), builder.number(0)), kit.break_("shift")),
            builder.module_builder.set(use("i"), kit.subtract(use("i"), builder.number(1))),
            builder.let(
                "high",
                i64_or_zero(kit.less(use("i"), use("number")), text_kit.wrap("type_i64", limb(use("value"), use("i")))),
            ),
            builder.let(
                "low",
                i64_or_zero(
                    kit.greater(use("i"), builder.number(0)),
                    text_kit.wrap("type_i64", limb(use("value"), kit.subtract(use("i"), builder.number(1)))),
                ),
            ),
            builder.let(
                "word",
                kit.shift_right_unsigned(
                    kit.or_(kit.shift_left(use("high"), text_kit.i64(32)), use("low")),
                    text_kit.wrap("type_i64", kit.subtract(builder.number(32), use("bit_shift"))),
                ),
            ),
            kit.set(limb(use("value"), kit.add(use("i"), use("words"))), text_kit.wrap("type_u32", use("word"))),
        ),
        kit.for_("j", 0, use("words"), "zero", kit.set(limb(use("value"), use("j")), text_kit.u32(0))),
        set_count(use("value"), kit.add(kit.add(use("number"), use("words")), builder.number(1))),
        normalize(use("value")),
    )
    text_kit.dependency(
        top,
        "big_integer_power_of_10",
        ["value", "power"],
        [text_kit.big_integer_type, "type_i32"],
        "type_void",
        builder.let("remaining", use("power")),
        kit.loop(
            "big",
            kit.if_(kit.less(use("remaining"), builder.number(9)), kit.break_("big")),
            kit.call("big_integer_multiply", use("value"), text_kit.u32(1000000000)),
            builder.module_builder.set(use("remaining"), kit.subtract(use("remaining"), builder.number(9))),
        ),
        kit.loop(
            "small",
            kit.if_(kit.equal(use("remaining"), builder.number(0)), kit.break_("small")),
            kit.call("big_integer_multiply", use("value"), text_kit.u32(10)),
            builder.module_builder.set(use("remaining"), kit.subtract(use("remaining"), builder.number(1))),
        ),
    )
    text_kit.dependency(
        top,
        "big_integer_add",
        ["value", "other"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "type_void",
        builder.let(
            "number",
            text_kit.if_else(
                kit.greater(count(use("value")), count(use("other"))), count(use("value")), count(use("other"))
            ),
        ),
        kit.if_(kit.greater_equal(use("number"), builder.number(LIMBS)), text_kit.trap()),
        kit.for_(
            "i", count(use("value")), use("number"), "pad", kit.set(limb(use("value"), use("i")), text_kit.u32(0))
        ),
        builder.let("carry", text_kit.i64(0)),
        kit.for_(
            "i",
            0,
            use("number"),
            "add",
            builder.let(
                "limb_result",
                kit.add(
                    kit.add(
                        text_kit.wrap("type_i64", limb(use("value"), use("i"))),
                        i64_or_zero(
                            kit.less(use("i"), count(use("other"))),
                            text_kit.wrap("type_i64", limb(use("other"), use("i"))),
                        ),
                    ),
                    use("carry"),
                ),
            ),
            kit.set(limb(use("value"), use("i")), text_kit.wrap("type_u32", use("limb_result"))),
            builder.module_builder.set(use("carry"), kit.shift_right_unsigned(use("limb_result"), text_kit.i64(32))),
        ),
        kit.set(limb(use("value"), use("number")), text_kit.wrap("type_u32", use("carry"))),
        set_count(use("value"), kit.add(use("number"), builder.number(1))),
        normalize(use("value")),
    )
    text_kit.dependency(
        top,
        "big_integer_subtract",
        ["value", "other"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "type_void",
        builder.let("borrow", text_kit.i64(0)),
        kit.for_(
            "i",
            0,
            count(use("value")),
            "subtract",
            builder.let(
                "limb_result",
                kit.subtract(
                    kit.subtract(
                        text_kit.wrap("type_i64", limb(use("value"), use("i"))),
                        i64_or_zero(
                            kit.less(use("i"), count(use("other"))),
                            text_kit.wrap("type_i64", limb(use("other"), use("i"))),
                        ),
                    ),
                    use("borrow"),
                ),
            ),
            kit.set(limb(use("value"), use("i")), text_kit.wrap("type_u32", use("limb_result"))),
            builder.module_builder.set(
                use("borrow"),
                text_kit.if_else(kit.less(use("limb_result"), text_kit.i64(0)), text_kit.i64(1), text_kit.i64(0)),
            ),
        ),
        kit.if_(kit.not_equal(use("borrow"), text_kit.i64(0)), text_kit.trap()),
        normalize(use("value")),
    )
    text_kit.dependency(
        top,
        "big_integer_compare",
        ["value", "other"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "type_i32",
        kit.if_(kit.greater(count(use("value")), count(use("other"))), kit.return_(text_kit.i32(1))),
        kit.if_(kit.less(count(use("value")), count(use("other"))), kit.return_(text_kit.i32(-1))),
        builder.let("i", count(use("value"))),
        kit.loop(
            "compare",
            kit.if_(kit.equal(use("i"), builder.number(0)), kit.break_("compare")),
            builder.module_builder.set(use("i"), kit.subtract(use("i"), builder.number(1))),
            builder.let("left_limb", text_kit.wrap("type_i64", limb(use("value"), use("i")))),
            builder.let("right_limb", text_kit.wrap("type_i64", limb(use("other"), use("i")))),
            kit.if_(kit.greater(use("left_limb"), use("right_limb")), kit.return_(text_kit.i32(1))),
            kit.if_(kit.less(use("left_limb"), use("right_limb")), kit.return_(text_kit.i32(-1))),
        ),
        kit.return_(text_kit.i32(0)),
    )
    text_kit.dependency(
        top,
        "big_integer_digit",
        ["remaining", "denominator"],
        [text_kit.big_integer_type, text_kit.big_integer_type],
        "type_i32",
        builder.let("quotient", text_kit.i32(0)),
        kit.loop(
            "divide",
            kit.if_(
                kit.less(kit.call("big_integer_compare", use("remaining"), use("denominator")), builder.number(0)),
                kit.break_("divide"),
            ),
            kit.call("big_integer_subtract", use("remaining"), use("denominator")),
            builder.module_builder.set(use("quotient"), kit.add(use("quotient"), builder.number(1))),
            kit.if_(kit.greater(use("quotient"), builder.number(9)), text_kit.trap()),
        ),
        kit.return_(use("quotient")),
    )


def f64_text(text_kit, top):
    """`f64_text` and its digit generation over the big integers `big_integer_numerator`,
    `big_integer_denominator`, `big_integer_margin_plus`, `big_integer_margin_minus`, `big_integer_temporary`, the
    digit buffer `float_digits` and the decimal point's position `decimal_point`; `float_bits` holds a double to read
    its bits."""
    builder, kit = text_kit.builder, text_kit.kit
    use = builder.use
    for name in [
        "big_integer_numerator",
        "big_integer_denominator",
        "big_integer_margin_plus",
        "big_integer_margin_minus",
        "big_integer_temporary",
    ]:
        text_kit.storage(top, name, "big_integer")
    text_kit.storage(top, "float_digits", "digits")
    text_kit.storage(top, "float_bits", "f64")
    text_kit.storage(top, "decimal_point", "i32")

    def digit_at(i):
        if isinstance(i, int):
            i = builder.number(i)
        return text_kit.digit_at(i)

    def put(i, digit):
        """Writes the digit byte `digit` (an i32 expression) at position `i` of `float_digits`."""
        return kit.set(digit_at(i), text_kit.wrap("type_u8", digit))

    def two_or_one(condition):
        return text_kit.if_else(condition, text_kit.i32(2), text_kit.i32(1))

    def ceil(value):
        return text_kit.ceil(value)

    # The shortest digits of the positive, finite, nonzero double of mantissa `mantissa` (the hidden bit included) and
    # exponent `exponent` (value mantissa * 2^exponent): written into `float_digits`, their count returned,
    # `decimal_point` set to the decimal point's position (value = 0.d1d2... * 10^decimal_point).
    text_kit.dependency(
        top,
        "f64_digits",
        ["mantissa", "exponent", "unequal"],
        ["type_i64", "type_i32", text_kit.bool_type],
        "type_i32",
        builder.let("numerator", text_kit.block("big_integer_numerator")),
        builder.let("denominator", text_kit.block("big_integer_denominator")),
        builder.let("margin_plus", text_kit.block("big_integer_margin_plus")),
        builder.let("margin_minus", text_kit.block("big_integer_margin_minus")),
        # numerator/denominator = the value, with the gaps margin_plus/denominator and margin_minus/denominator to
        # the neighbours; a power-of-two mantissa has a smaller gap below
        kit.call("big_integer_set", use("numerator"), use("mantissa")),
        kit.call("big_integer_set", use("denominator"), text_kit.i64(1)),
        kit.call("big_integer_set", use("margin_plus"), text_kit.i64(1)),
        kit.call("big_integer_set", use("margin_minus"), text_kit.i64(1)),
        text_kit.if_else(
            kit.greater_equal(use("exponent"), builder.number(0)),
            builder.sequence(
                kit.call(
                    "big_integer_shift_left", use("numerator"), kit.add(use("exponent"), two_or_one(use("unequal")))
                ),
                kit.call("big_integer_shift_left", use("denominator"), two_or_one(use("unequal"))),
                kit.call(
                    "big_integer_shift_left",
                    use("margin_plus"),
                    kit.add(use("exponent"), text_kit.if_else(use("unequal"), text_kit.i32(1), text_kit.i32(0))),
                ),
                kit.call("big_integer_shift_left", use("margin_minus"), use("exponent")),
            ),
            builder.sequence(
                kit.call("big_integer_shift_left", use("numerator"), two_or_one(use("unequal"))),
                kit.call(
                    "big_integer_shift_left",
                    use("denominator"),
                    kit.subtract(two_or_one(use("unequal")), use("exponent")),
                ),
                kit.if_(use("unequal"), kit.call("big_integer_shift_left", use("margin_plus"), text_kit.i32(1))),
            ),
        ),
        # the decimal exponent, estimated below (from the value's binary magnitude) and fixed up once
        builder.let("bit_length", text_kit.i32(0)),
        builder.let("mantissa_bits", use("mantissa")),
        kit.loop(
            "bits",
            kit.if_(kit.equal(use("mantissa_bits"), text_kit.i64(0)), kit.break_("bits")),
            builder.module_builder.set(
                use("mantissa_bits"), kit.shift_right_unsigned(use("mantissa_bits"), text_kit.i64(1))
            ),
            builder.module_builder.set(use("bit_length"), kit.add(use("bit_length"), builder.number(1))),
        ),
        builder.let(
            "decimal_exponent",
            kit.call_method(
                ceil(
                    kit.subtract(
                        kit.multiply(
                            kit.call_method(
                                kit.add(use("exponent"), kit.subtract(use("bit_length"), builder.number(1))),
                                "to_float",
                                kit.lower_use("type_f64"),
                            ),
                            text_kit.f64(LOG10_2),
                        ),
                        text_kit.f64(1e-10),
                    )
                ),
                "trunc",
                kit.lower_use("type_i32"),
            ),
        ),
        text_kit.if_else(
            kit.greater_equal(use("decimal_exponent"), builder.number(0)),
            kit.call("big_integer_power_of_10", use("denominator"), use("decimal_exponent")),
            builder.sequence(
                kit.call("big_integer_power_of_10", use("numerator"), kit.negate(use("decimal_exponent"))),
                kit.call("big_integer_power_of_10", use("margin_plus"), kit.negate(use("decimal_exponent"))),
                kit.call("big_integer_power_of_10", use("margin_minus"), kit.negate(use("decimal_exponent"))),
            ),
        ),
        builder.let("even", kit.equal(kit.and_(use("mantissa"), text_kit.i64(1)), text_kit.i64(0))),
        builder.let("temporary", text_kit.block("big_integer_temporary")),
        kit.call("big_integer_copy", use("temporary"), use("numerator")),
        kit.call("big_integer_add", use("temporary"), use("margin_plus")),
        builder.let("comparison", kit.call("big_integer_compare", use("temporary"), use("denominator"))),
        kit.if_(
            kit.or_(
                kit.greater(use("comparison"), builder.number(0)),
                kit.and_(use("even"), kit.equal(use("comparison"), builder.number(0))),
            ),
            builder.module_builder.set(use("decimal_exponent"), kit.add(use("decimal_exponent"), builder.number(1))),
            kit.call("big_integer_multiply", use("denominator"), text_kit.u32(10)),
        ),
        kit.set(text_kit.decimal_point(), use("decimal_exponent")),
        builder.let("count", text_kit.i32(0)),
        kit.loop(
            "generate",
            kit.call("big_integer_multiply", use("numerator"), text_kit.u32(10)),
            kit.call("big_integer_multiply", use("margin_plus"), text_kit.u32(10)),
            kit.call("big_integer_multiply", use("margin_minus"), text_kit.u32(10)),
            builder.let("digit", kit.call("big_integer_digit", use("numerator"), use("denominator"))),
            builder.let("low_comparison", kit.call("big_integer_compare", use("numerator"), use("margin_minus"))),
            builder.let(
                "low_done",
                kit.or_(
                    kit.less(use("low_comparison"), builder.number(0)),
                    kit.and_(use("even"), kit.equal(use("low_comparison"), builder.number(0))),
                ),
            ),
            kit.call("big_integer_copy", use("temporary"), use("numerator")),
            kit.call("big_integer_add", use("temporary"), use("margin_plus")),
            builder.let("high_comparison", kit.call("big_integer_compare", use("temporary"), use("denominator"))),
            builder.let(
                "high_done",
                kit.or_(
                    kit.greater(use("high_comparison"), builder.number(0)),
                    kit.and_(use("even"), kit.equal(use("high_comparison"), builder.number(0))),
                ),
            ),
            kit.if_(kit.greater_equal(use("count"), builder.number(30)), text_kit.trap()),
            kit.if_(
                kit.not_(kit.or_(use("low_done"), use("high_done"))),
                put(use("count"), kit.add(use("digit"), builder.number(ord("0")))),
                builder.module_builder.set(use("count"), kit.add(use("count"), builder.number(1))),
                kit.continue_("generate"),
            ),
            builder.let("last", use("digit")),
            kit.if_(
                kit.not_(kit.and_(use("low_done"), kit.not_(use("high_done")))),
                text_kit.if_else(
                    kit.and_(use("high_done"), kit.not_(use("low_done"))),
                    builder.module_builder.set(use("last"), kit.add(use("digit"), builder.number(1))),
                    builder.sequence(
                        kit.call("big_integer_shift_left", use("numerator"), text_kit.i32(1)),
                        kit.if_(
                            kit.greater_equal(
                                kit.call("big_integer_compare", use("numerator"), use("denominator")), builder.number(0)
                            ),
                            builder.module_builder.set(use("last"), kit.add(use("digit"), builder.number(1))),
                        ),
                    ),
                ),
            ),
            put(use("count"), kit.add(use("last"), builder.number(ord("0")))),
            builder.module_builder.set(use("count"), kit.add(use("count"), builder.number(1))),
            kit.break_("generate"),
        ),
        kit.return_(use("count")),
    )

    def write_int(value):
        """Statements appending the non-negative i32 binding `n_` (at most three digits) to `out`."""
        return [
            kit.if_(
                kit.greater_equal(value, builder.number(100)),
                text_kit.push(kit.add(kit.divide(value, builder.number(100)), builder.number(ord("0")))),
            ),
            kit.if_(
                kit.greater_equal(value, builder.number(10)),
                text_kit.push(
                    kit.add(
                        kit.remainder(kit.divide(value, builder.number(10)), builder.number(10)),
                        builder.number(ord("0")),
                    )
                ),
            ),
            text_kit.push(kit.add(kit.remainder(value, builder.number(10)), builder.number(ord("0")))),
        ]

    def copy_digits(start, end):
        """Statements appending the digits `start` to `end` (i32 expressions) to `out`."""
        return [
            kit.for_("copy_index", start, end, "copy", kit.call_method(use("out"), "push", digit_at(use("copy_index"))))
        ]

    def zeros(start, end):
        """Statements appending `end - start` zeros to `out`."""
        return [kit.for_("zero_index", start, end, "zeros", text_kit.push("0"))]

    def i32(number):
        return text_kit.i32(number)

    text_kit.dependency(
        top,
        "f64_text",
        ["out", "value"],
        ["bytes_mut", "type_f64"],
        "string_type",
        kit.set(text_kit.bits_f64(), use("value")),
        builder.let("bits", text_kit.bits_i64()),
        builder.let(
            "exponent_bits",
            text_kit.wrap(
                "type_i32", kit.and_(kit.shift_right_unsigned(use("bits"), text_kit.i64(52)), text_kit.i64(0x7FF))
            ),
        ),
        builder.let("fraction", kit.and_(use("bits"), text_kit.i64(0xFFFFFFFFFFFFF))),
        builder.let("negative", kit.less(use("bits"), text_kit.i64(0))),
        kit.if_(kit.equal(use("exponent_bits"), builder.number(0x7FF)), text_kit.trap()),
        builder.let("start", text_kit.out_length()),
        kit.if_(
            kit.and_(kit.equal(use("exponent_bits"), builder.number(0)), kit.equal(use("fraction"), text_kit.i64(0))),
            text_kit.push("0"),
            kit.return_(text_kit.appended(use("start"))),
        ),
        kit.if_(use("negative"), text_kit.push("-")),
        builder.let(
            "mantissa",
            text_kit.if_else(
                kit.equal(use("exponent_bits"), builder.number(0)),
                use("fraction"),
                kit.or_(use("fraction"), text_kit.i64(0x10000000000000)),
            ),
        ),
        builder.let(
            "exponent",
            text_kit.if_else(
                kit.equal(use("exponent_bits"), builder.number(0)),
                i32(-1074),
                kit.subtract(use("exponent_bits"), builder.number(1075)),
            ),
        ),
        builder.let(
            "unequal",
            kit.and_(kit.equal(use("fraction"), text_kit.i64(0)), kit.greater(use("exponent_bits"), builder.number(1))),
        ),
        builder.let("digit_count", kit.call("f64_digits", use("mantissa"), use("exponent"), use("unequal"))),
        builder.let("point", text_kit.decimal_point()),
        # ECMAScript's layout: plain digits up to 10^21, a leading `0.` down to 10^-6, else an exponent
        text_kit.if_else(
            kit.and_(kit.greater(use("point"), builder.number(0)), kit.less_equal(use("point"), builder.number(21))),
            text_kit.if_else(
                kit.greater_equal(use("point"), use("digit_count")),
                builder.sequence(*copy_digits(i32(0), use("digit_count")), *zeros(use("digit_count"), use("point"))),
                builder.sequence(
                    *copy_digits(i32(0), use("point")),
                    text_kit.push("."),
                    *copy_digits(use("point"), use("digit_count")),
                ),
            ),
            text_kit.if_else(
                kit.and_(
                    kit.greater(use("point"), builder.number(-6)), kit.less_equal(use("point"), builder.number(0))
                ),
                builder.sequence(
                    text_kit.push("0"),
                    text_kit.push("."),
                    *zeros(use("point"), i32(0)),
                    *copy_digits(i32(0), use("digit_count")),
                ),
                builder.sequence(
                    kit.call_method(use("out"), "push", digit_at(0)),
                    kit.if_(
                        kit.greater(use("digit_count"), builder.number(1)),
                        text_kit.push("."),
                        *copy_digits(i32(1), use("digit_count")),
                    ),
                    text_kit.push("e"),
                    builder.let("printed_exponent", kit.subtract(use("point"), builder.number(1))),
                    text_kit.if_else(
                        kit.less(use("printed_exponent"), builder.number(0)), text_kit.push("-"), text_kit.push("+")
                    ),
                    builder.let(
                        "exponent_magnitude",
                        text_kit.if_else(
                            kit.less(use("printed_exponent"), builder.number(0)),
                            kit.negate(use("printed_exponent")),
                            use("printed_exponent"),
                        ),
                    ),
                    *write_int(use("exponent_magnitude")),
                ),
            ),
        ),
        kit.return_(text_kit.appended(use("start"))),
    )
