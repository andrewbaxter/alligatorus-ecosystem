"""Text formatting helpers shared by the dialects: Rust's float `Display`/`Debug` text (the crate formats literals
with Rust; the host's double text differs in when it switches to exponents), and the UTC date/time text of the
time literals (`%Y-%m-%d %H:%M:%S%.3f`, RFC 3339)."""

from ..eco_mb import entry


def declare(library):
    builder, module_builder = library.builder, library.module_builder

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    def character_code(character):
        return library.int_(ord(character))

    # Shortest digits of a host float text (`1.5E-7`, `123.25`, `NaN`, `Infinity`): {special, negative, digits, point}
    # with the value 0.DIGITS * 10^point, digits without leading or trailing zeros ("" for zero).
    library.record(
        "float_digits", [("special", "str"), ("negative", "bool"), ("digits", ("list", "byte")), ("point", "int")]
    )
    library.func(
        "float_digits",
        "str",
        "float_digits",
        lambda: [
            builder.let("text_bytes", builder.call(module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("text", builder.use("arg")),
            library.if_(
                library.eq(builder.use("text"), library.s("NaN")),
                library.ret(
                    library.mk(
                        "float_digits",
                        entry("special", library.s("NaN")),
                        entry("negative", library.false()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.if_(
                library.eq(builder.use("text"), library.s("Infinity")),
                library.ret(
                    library.mk(
                        "float_digits",
                        entry("special", library.s("inf")),
                        entry("negative", library.false()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.if_(
                library.eq(builder.use("text"), library.s("-Infinity")),
                library.ret(
                    library.mk(
                        "float_digits",
                        entry("special", library.s("inf")),
                        entry("negative", library.true()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.cell("negative", library.false()),
            builder.let("digit_bytes", builder.list_new(module_builder.types_byte())),
            library.cell("before", library.int_(0)),
            library.cell("seen_point", library.false()),
            library.cell("in_exponent", library.false()),
            library.cell("exponent_negative", library.false()),
            library.cell("exponent", library.int_(0)),
            library.each(
                builder.use("text_bytes"),
                "byte",
                builder.let("code", byte_to_int(builder.use("byte"))),
                library.ifel(
                    library.cell_value("in_exponent"),
                    [
                        library.ifel(
                            library.eq(builder.use("code"), character_code("-")),
                            [library.cell_set("exponent_negative", library.true())],
                            [
                                library.cell_set(
                                    "exponent",
                                    library.add(
                                        module_builder.operator_mul(library.cell_value("exponent"), library.int_(10)),
                                        library.sub(builder.use("code"), character_code("0")),
                                    ),
                                )
                            ],
                        )
                    ],
                    [
                        library.ifel(
                            library.eq(builder.use("code"), character_code("-")),
                            [library.cell_set("negative", library.true())],
                            [
                                library.ifel(
                                    library.eq(builder.use("code"), character_code(".")),
                                    [library.cell_set("seen_point", library.true())],
                                    [
                                        library.ifel(
                                            library.eq(builder.use("code"), character_code("E")),
                                            [library.cell_set("in_exponent", library.true())],
                                            [
                                                library.push(builder.use("digit_bytes"), builder.use("byte")),
                                                library.if_(
                                                    library.not_(library.cell_value("seen_point")),
                                                    library.cell_set(
                                                        "before",
                                                        library.add(library.cell_value("before"), library.int_(1)),
                                                    ),
                                                ),
                                            ],
                                        )
                                    ],
                                )
                            ],
                        )
                    ],
                ),
            ),
            builder.let(
                "exponent_value",
                library.cond(
                    library.cell_value("exponent_negative"),
                    library.sub(library.int_(0), library.cell_value("exponent")),
                    library.cell_value("exponent"),
                ),
            ),
            # strip leading zeros (each moves the point left) and trailing zeros
            library.cell("start", library.int_(0)),
            builder.module_builder.labeled(
                "leading_zeros",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.lt(library.cell_value("start"), library.len_(builder.use("digit_bytes")))
                            ),
                            builder.module_builder.return_label("leading_zeros"),
                        ),
                        library.if_(
                            library.not_(
                                library.eq(
                                    byte_to_int(library.get(builder.use("digit_bytes"), library.cell_value("start"))),
                                    character_code("0"),
                                )
                            ),
                            builder.module_builder.return_label("leading_zeros"),
                        ),
                        library.cell_set("start", library.add(library.cell_value("start"), library.int_(1))),
                    )
                ),
            ),
            library.cell("end", library.len_(builder.use("digit_bytes"))),
            builder.module_builder.labeled(
                "trailing_zeros",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.cell_value("start"), library.cell_value("end"))),
                            builder.module_builder.return_label("trailing_zeros"),
                        ),
                        library.if_(
                            library.not_(
                                library.eq(
                                    byte_to_int(
                                        library.get(
                                            builder.use("digit_bytes"),
                                            library.sub(library.cell_value("end"), library.int_(1)),
                                        )
                                    ),
                                    character_code("0"),
                                )
                            ),
                            builder.module_builder.return_label("trailing_zeros"),
                        ),
                        library.cell_set("end", library.sub(library.cell_value("end"), library.int_(1))),
                    )
                ),
            ),
            builder.let("digits", builder.list_new(module_builder.types_byte())),
            library.range_(
                library.sub(library.cell_value("end"), library.cell_value("start")),
                "digit_index",
                library.push(
                    builder.use("digits"),
                    library.get(
                        builder.use("digit_bytes"), library.add(library.cell_value("start"), builder.use("digit_index"))
                    ),
                ),
            ),
            library.ret(
                library.mk(
                    "float_digits",
                    entry("special", library.s("")),
                    entry("negative", library.cell_value("negative")),
                    entry("digits", builder.use("digits")),
                    entry(
                        "point",
                        library.add(
                            library.sub(library.cell_value("before"), library.cell_value("start")),
                            builder.use("exponent_value"),
                        ),
                    ),
                )
            ),
        ],
    )

    def zeros_into(out, count):
        return library.range_(
            count,
            "zero_index",
            library.push(
                out, library.get(builder.call(module_builder.eval_str_utf8(), builder.string("0")), library.int_(0))
            ),
        )

    def push_string(out, text):
        return library.each(
            builder.call(module_builder.eval_str_utf8(), builder.string(text)),
            "character",
            library.push(out, builder.use("character")),
        )

    def push_digits(out, digits, start, end):
        return library.range_(
            library.sub(end, start),
            "digit_index",
            library.push(out, library.get(digits, library.add(start, builder.use("digit_index")))),
        )

    def decimal(out, float_digits, minimum_fraction):
        """`float_digits` in plain decimal notation into `out`; `minimum_fraction` 1 for Debug (`1.0`), 0 for Display
        (`1`)."""
        digits = builder.field(float_digits, "digits")
        point = builder.field(float_digits, "point")
        digit_count = library.len_(digits)
        return builder.sequence(
            library.ifel(
                library.eq(digit_count, library.int_(0)),
                [push_string(out, "0"), *([push_string(out, ".0")] if minimum_fraction else [])],
                [
                    library.ifel(
                        library.not_(library.lt(library.int_(0), point)),
                        [
                            push_string(out, "0."),
                            zeros_into(out, library.sub(library.int_(0), point)),
                            push_digits(out, digits, library.int_(0), digit_count),
                        ],
                        [
                            library.ifel(
                                library.not_(library.lt(point, digit_count)),
                                [
                                    push_digits(out, digits, library.int_(0), digit_count),
                                    zeros_into(out, library.sub(point, digit_count)),
                                    *([push_string(out, ".0")] if minimum_fraction else []),
                                ],
                                [
                                    push_digits(out, digits, library.int_(0), point),
                                    push_string(out, "."),
                                    push_digits(out, digits, point, digit_count),
                                ],
                            )
                        ],
                    )
                ],
            ),
        )

    def exponential(out, float_digits):
        digits = builder.field(float_digits, "digits")
        digit_count = library.len_(digits)
        return builder.sequence(
            push_digits(out, digits, library.int_(0), library.int_(1)),
            library.if_(
                library.lt(library.int_(1), digit_count),
                push_string(out, "."),
                push_digits(out, digits, library.int_(1), digit_count),
            ),
            push_string(out, "e"),
            library.each(
                builder.call(
                    module_builder.eval_str_utf8(),
                    library.to_s(library.sub(builder.field(float_digits, "point"), library.int_(1))),
                ),
                "exponent_character",
                library.push(out, builder.use("exponent_character")),
            ),
        )

    def float_format(debug):
        def body():
            out = builder.use("out")
            return [
                builder.let("parsed_digits", library.call("float_digits", builder.use("arg"))),
                library.if_(
                    library.not_(library.eq(builder.field(builder.use("parsed_digits"), "special"), library.s(""))),
                    library.ret(
                        library.cond(
                            builder.field(builder.use("parsed_digits"), "negative"),
                            library.cat("-", builder.field(builder.use("parsed_digits"), "special")),
                            builder.field(builder.use("parsed_digits"), "special"),
                        )
                    ),
                ),
                builder.let("out", builder.list_new(module_builder.types_byte())),
                library.if_(builder.field(builder.use("parsed_digits"), "negative"), push_string(out, "-")),
                *(
                    [
                        library.ifel(
                            library.and_(
                                library.lt(
                                    library.int_(0), library.len_(builder.field(builder.use("parsed_digits"), "digits"))
                                ),
                                # |x| < 1e-4 is point < -3; |x| >= 1e16 is point > 16
                                library.or_(
                                    library.lt(builder.field(builder.use("parsed_digits"), "point"), library.int_(-3)),
                                    library.lt(library.int_(16), builder.field(builder.use("parsed_digits"), "point")),
                                ),
                            ),
                            [exponential(out, builder.use("parsed_digits"))],
                            [decimal(out, builder.use("parsed_digits"), 1)],
                        )
                    ]
                    if debug
                    else [decimal(out, builder.use("parsed_digits"), 0)]
                ),
                library.ret(library.call("utf8", out)),
            ]

        return body

    # `float_display(text)`/`float_debug(text)`: Rust's `to_string()` / `{:?}` of the float whose host text is `text`
    library.func("float_display", "str", "str", float_format(False))
    library.func("float_debug", "str", "str", float_format(True))

    # ---- dates: civil from days since the epoch (Howard Hinnant's algorithm)

    def floor_divide(dividend, divisor):
        """Floor division of longs."""
        quotient = module_builder.operator_div(dividend, divisor)
        return library.cond(
            library.and_(
                library.not_(library.eq(module_builder.operator_mod(dividend, divisor), library.long(0))),
                library.lt(dividend, library.long(0)),
            ),
            library.sub(quotient, library.long(1)),
            quotient,
        )

    library.record(
        "civil",
        [
            ("year", "long"),
            ("month", "long"),
            ("day", "long"),
            ("hour", "long"),
            ("minute", "long"),
            ("second", "long"),
            ("millisecond", "long"),
        ],
    )
    library.func(
        "civil_of_milliseconds",
        "long",
        "civil",
        lambda: [
            builder.let("days", floor_divide(builder.use("arg"), library.long(86400000))),
            builder.let(
                "remainder",
                library.sub(
                    builder.use("arg"), module_builder.operator_mul(builder.use("days"), library.long(86400000))
                ),
            ),
            builder.let("shifted_days", library.add(builder.use("days"), library.long(719468))),
            builder.let("era", floor_divide(builder.use("shifted_days"), library.long(146097))),
            builder.let(
                "day_of_era",
                library.sub(
                    builder.use("shifted_days"), module_builder.operator_mul(builder.use("era"), library.long(146097))
                ),
            ),
            builder.let(
                "year_of_era",
                module_builder.operator_div(
                    library.sub(
                        library.add(
                            library.sub(
                                builder.use("day_of_era"),
                                module_builder.operator_div(builder.use("day_of_era"), library.long(1460)),
                            ),
                            module_builder.operator_div(builder.use("day_of_era"), library.long(36524)),
                        ),
                        module_builder.operator_div(builder.use("day_of_era"), library.long(146096)),
                    ),
                    library.long(365),
                ),
            ),
            builder.let(
                "march_year",
                library.add(
                    builder.use("year_of_era"), module_builder.operator_mul(builder.use("era"), library.long(400))
                ),
            ),
            builder.let(
                "day_of_year",
                library.sub(
                    builder.use("day_of_era"),
                    library.sub(
                        library.add(
                            module_builder.operator_mul(library.long(365), builder.use("year_of_era")),
                            module_builder.operator_div(builder.use("year_of_era"), library.long(4)),
                        ),
                        module_builder.operator_div(builder.use("year_of_era"), library.long(100)),
                    ),
                ),
            ),
            builder.let(
                "month_index",
                module_builder.operator_div(
                    library.add(
                        module_builder.operator_mul(library.long(5), builder.use("day_of_year")), library.long(2)
                    ),
                    library.long(153),
                ),
            ),
            builder.let(
                "day",
                library.add(
                    library.sub(
                        builder.use("day_of_year"),
                        module_builder.operator_div(
                            library.add(
                                module_builder.operator_mul(library.long(153), builder.use("month_index")),
                                library.long(2),
                            ),
                            library.long(5),
                        ),
                    ),
                    library.long(1),
                ),
            ),
            builder.let(
                "month",
                library.cond(
                    library.lt(builder.use("month_index"), library.long(10)),
                    library.add(builder.use("month_index"), library.long(3)),
                    library.sub(builder.use("month_index"), library.long(9)),
                ),
            ),
            library.ret(
                library.mk(
                    "civil",
                    entry(
                        "year",
                        library.cond(
                            library.lt(builder.use("month"), library.long(3)),
                            library.add(builder.use("march_year"), library.long(1)),
                            builder.use("march_year"),
                        ),
                    ),
                    entry("month", builder.use("month")),
                    entry("day", builder.use("day")),
                    entry("hour", module_builder.operator_div(builder.use("remainder"), library.long(3600000))),
                    entry(
                        "minute",
                        module_builder.operator_mod(
                            module_builder.operator_div(builder.use("remainder"), library.long(60000)), library.long(60)
                        ),
                    ),
                    entry(
                        "second",
                        module_builder.operator_mod(
                            module_builder.operator_div(builder.use("remainder"), library.long(1000)), library.long(60)
                        ),
                    ),
                    entry("millisecond", module_builder.operator_mod(builder.use("remainder"), library.long(1000))),
                )
            ),
        ],
    )

    def pad(value, width):
        """`value` (a non-negative long) zero-padded to `width` digits."""
        return library.call("pad_long", builder.tuple(value, library.int_(width)))

    library.func(
        "pad_long",
        ("tup", "long", "int"),
        "str",
        lambda: [
            builder.let("text", library.to_s(library.a(0))),
            builder.let("parts", library.new_list("str")),
            library.range_(
                library.sub(
                    library.a(1), library.len_(builder.call(module_builder.eval_str_utf8(), builder.use("text")))
                ),
                "padding_index",
                library.push(builder.use("parts"), library.s("0")),
            ),
            library.push(builder.use("parts"), builder.use("text")),
            library.ret(library.join(builder.use("parts"), "")),
        ],
    )

    def date_time_parts(civil, date_separator):
        return [
            pad(builder.field(civil, "year"), 4),
            "-",
            pad(builder.field(civil, "month"), 2),
            "-",
            pad(builder.field(civil, "day"), 2),
            date_separator,
            pad(builder.field(civil, "hour"), 2),
            ":",
            pad(builder.field(civil, "minute"), 2),
            ":",
            pad(builder.field(civil, "second"), 2),
        ]

    # `utc_milliseconds_text(ms)`: `%Y-%m-%d %H:%M:%S%.3f` of a UTC time in milliseconds since the epoch
    library.func(
        "utc_milliseconds_text",
        "long",
        "str",
        lambda: [
            builder.let("civil", library.call("civil_of_milliseconds", builder.use("arg"))),
            library.ret(
                library.cat(
                    *date_time_parts(builder.use("civil"), " "),
                    ".",
                    pad(builder.field(builder.use("civil"), "millisecond"), 3),
                )
            ),
        ],
    )
    # `rfc3339_text((ms, offset_minutes))`: chrono's `to_rfc3339()` of the time at that offset (fraction only when
    # not whole seconds)
    library.func(
        "rfc3339_text",
        ("tup", "long", "int"),
        "str",
        lambda: [
            builder.let("offset", module_builder.as_(library.a(1), module_builder.types_long())),
            builder.let(
                "civil",
                library.call(
                    "civil_of_milliseconds",
                    library.add(library.a(0), module_builder.operator_mul(builder.use("offset"), library.long(60000))),
                ),
            ),
            builder.let(
                "absolute_offset",
                library.cond(
                    library.lt(builder.use("offset"), library.long(0)),
                    library.sub(library.long(0), builder.use("offset")),
                    builder.use("offset"),
                ),
            ),
            library.ret(
                library.cat(
                    *date_time_parts(builder.use("civil"), "T"),
                    library.cond(
                        library.eq(builder.field(builder.use("civil"), "millisecond"), library.long(0)),
                        library.s(""),
                        library.cat(".", pad(builder.field(builder.use("civil"), "millisecond"), 3)),
                    ),
                    library.cond(library.lt(builder.use("offset"), library.long(0)), library.s("-"), library.s("+")),
                    pad(module_builder.operator_div(builder.use("absolute_offset"), library.long(60)), 2),
                    ":",
                    pad(module_builder.operator_mod(builder.use("absolute_offset"), library.long(60)), 2),
                )
            ),
        ],
    )
