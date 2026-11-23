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

    # Shortest digits of a host float text (`1.5E-7`, `123.25`, `NaN`, `Infinity`): {special, neg, digits, point} with
    # the value 0.DIGITS * 10^point, digits without leading or trailing zeros ("" for zero).
    library.record("fdigits", [("special", "str"), ("neg", "bool"), ("digits", ("list", "byte")), ("point", "int")])
    library.func(
        "float_digits",
        "str",
        "fdigits",
        lambda: [
            builder.let("bs", builder.call(module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("text", builder.use("arg")),
            library.if_(
                library.eq(builder.use("text"), library.s("NaN")),
                library.ret(
                    library.mk(
                        "fdigits",
                        entry("special", library.s("NaN")),
                        entry("neg", library.false()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.if_(
                library.eq(builder.use("text"), library.s("Infinity")),
                library.ret(
                    library.mk(
                        "fdigits",
                        entry("special", library.s("inf")),
                        entry("neg", library.false()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.if_(
                library.eq(builder.use("text"), library.s("-Infinity")),
                library.ret(
                    library.mk(
                        "fdigits",
                        entry("special", library.s("inf")),
                        entry("neg", library.true()),
                        entry("digits", builder.list_new(module_builder.types_byte())),
                        entry("point", library.int_(0)),
                    )
                ),
            ),
            library.cell("neg", library.false()),
            builder.let("ds", builder.list_new(module_builder.types_byte())),
            library.cell("before", library.int_(0)),
            library.cell("seen_point", library.false()),
            library.cell("in_exp", library.false()),
            library.cell("exp_neg", library.false()),
            library.cell("exp", library.int_(0)),
            library.each(
                builder.use("bs"),
                "b",
                builder.let("c", byte_to_int(builder.use("b"))),
                library.ifel(
                    library.cv("in_exp"),
                    [
                        library.ifel(
                            library.eq(builder.use("c"), character_code("-")),
                            [library.cset("exp_neg", library.true())],
                            [
                                library.cset(
                                    "exp",
                                    library.add(
                                        module_builder.operator_mul(library.cv("exp"), library.int_(10)),
                                        library.sub(builder.use("c"), character_code("0")),
                                    ),
                                )
                            ],
                        )
                    ],
                    [
                        library.ifel(
                            library.eq(builder.use("c"), character_code("-")),
                            [library.cset("neg", library.true())],
                            [
                                library.ifel(
                                    library.eq(builder.use("c"), character_code(".")),
                                    [library.cset("seen_point", library.true())],
                                    [
                                        library.ifel(
                                            library.eq(builder.use("c"), character_code("E")),
                                            [library.cset("in_exp", library.true())],
                                            [
                                                library.push(builder.use("ds"), builder.use("b")),
                                                library.if_(
                                                    library.not_(library.cv("seen_point")),
                                                    library.cset(
                                                        "before", library.add(library.cv("before"), library.int_(1))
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
                "expv",
                library.cond(library.cv("exp_neg"), library.sub(library.int_(0), library.cv("exp")), library.cv("exp")),
            ),
            # strip leading zeros (each moves the point left) and trailing zeros
            library.cell("start", library.int_(0)),
            builder.module_builder.labeled(
                "lz",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.cv("start"), library.len_(builder.use("ds")))),
                            builder.module_builder.return_label("lz"),
                        ),
                        library.if_(
                            library.not_(
                                library.eq(
                                    byte_to_int(library.get(builder.use("ds"), library.cv("start"))),
                                    character_code("0"),
                                )
                            ),
                            builder.module_builder.return_label("lz"),
                        ),
                        library.cset("start", library.add(library.cv("start"), library.int_(1))),
                    )
                ),
            ),
            library.cell("end", library.len_(builder.use("ds"))),
            builder.module_builder.labeled(
                "tz",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.cv("start"), library.cv("end"))),
                            builder.module_builder.return_label("tz"),
                        ),
                        library.if_(
                            library.not_(
                                library.eq(
                                    byte_to_int(
                                        library.get(builder.use("ds"), library.sub(library.cv("end"), library.int_(1)))
                                    ),
                                    character_code("0"),
                                )
                            ),
                            builder.module_builder.return_label("tz"),
                        ),
                        library.cset("end", library.sub(library.cv("end"), library.int_(1))),
                    )
                ),
            ),
            builder.let("digits", builder.list_new(module_builder.types_byte())),
            library.range_(
                library.sub(library.cv("end"), library.cv("start")),
                "di",
                library.push(
                    builder.use("digits"),
                    library.get(builder.use("ds"), library.add(library.cv("start"), builder.use("di"))),
                ),
            ),
            library.ret(
                library.mk(
                    "fdigits",
                    entry("special", library.s("")),
                    entry("neg", library.cv("neg")),
                    entry("digits", builder.use("digits")),
                    entry(
                        "point",
                        library.add(library.sub(library.cv("before"), library.cv("start")), builder.use("expv")),
                    ),
                )
            ),
        ],
    )

    def zeros_into(out, count):
        return library.range_(
            count,
            "zi",
            library.push(
                out, library.get(builder.call(module_builder.eval_str_utf8(), builder.string("0")), library.int_(0))
            ),
        )

    def push_string(out, text):
        return library.each(
            builder.call(module_builder.eval_str_utf8(), builder.string(text)),
            "pc",
            library.push(out, builder.use("pc")),
        )

    def push_digits(out, digits, start, end):
        return library.range_(
            library.sub(end, start), "pd", library.push(out, library.get(digits, library.add(start, builder.use("pd"))))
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
                "ec",
                library.push(out, builder.use("ec")),
            ),
        )

    def float_format(debug):
        def body():
            out = builder.use("out")
            return [
                builder.let("fd", library.call("float_digits", builder.use("arg"))),
                library.if_(
                    library.not_(library.eq(builder.field(builder.use("fd"), "special"), library.s(""))),
                    library.ret(
                        library.cond(
                            builder.field(builder.use("fd"), "neg"),
                            library.cat("-", builder.field(builder.use("fd"), "special")),
                            builder.field(builder.use("fd"), "special"),
                        )
                    ),
                ),
                builder.let("out", builder.list_new(module_builder.types_byte())),
                library.if_(builder.field(builder.use("fd"), "neg"), push_string(out, "-")),
                *(
                    [
                        library.ifel(
                            library.and_(
                                library.lt(library.int_(0), library.len_(builder.field(builder.use("fd"), "digits"))),
                                # |x| < 1e-4 is point < -3; |x| >= 1e16 is point > 16
                                library.or_(
                                    library.lt(builder.field(builder.use("fd"), "point"), library.int_(-3)),
                                    library.lt(library.int_(16), builder.field(builder.use("fd"), "point")),
                                ),
                            ),
                            [exponential(out, builder.use("fd"))],
                            [decimal(out, builder.use("fd"), 1)],
                        )
                    ]
                    if debug
                    else [decimal(out, builder.use("fd"), 0)]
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
            ("ms", "long"),
        ],
    )
    library.func(
        "civil_of_ms",
        "long",
        "civil",
        lambda: [
            builder.let("days", floor_divide(builder.use("arg"), library.long(86400000))),
            builder.let(
                "rem",
                library.sub(
                    builder.use("arg"), module_builder.operator_mul(builder.use("days"), library.long(86400000))
                ),
            ),
            builder.let("z", library.add(builder.use("days"), library.long(719468))),
            builder.let("era", floor_divide(builder.use("z"), library.long(146097))),
            builder.let(
                "doe",
                library.sub(builder.use("z"), module_builder.operator_mul(builder.use("era"), library.long(146097))),
            ),
            builder.let(
                "yoe",
                module_builder.operator_div(
                    library.sub(
                        library.add(
                            library.sub(
                                builder.use("doe"), module_builder.operator_div(builder.use("doe"), library.long(1460))
                            ),
                            module_builder.operator_div(builder.use("doe"), library.long(36524)),
                        ),
                        module_builder.operator_div(builder.use("doe"), library.long(146096)),
                    ),
                    library.long(365),
                ),
            ),
            builder.let(
                "y", library.add(builder.use("yoe"), module_builder.operator_mul(builder.use("era"), library.long(400)))
            ),
            builder.let(
                "doy",
                library.sub(
                    builder.use("doe"),
                    library.sub(
                        library.add(
                            module_builder.operator_mul(library.long(365), builder.use("yoe")),
                            module_builder.operator_div(builder.use("yoe"), library.long(4)),
                        ),
                        module_builder.operator_div(builder.use("yoe"), library.long(100)),
                    ),
                ),
            ),
            builder.let(
                "mp",
                module_builder.operator_div(
                    library.add(module_builder.operator_mul(library.long(5), builder.use("doy")), library.long(2)),
                    library.long(153),
                ),
            ),
            builder.let(
                "d",
                library.add(
                    library.sub(
                        builder.use("doy"),
                        module_builder.operator_div(
                            library.add(
                                module_builder.operator_mul(library.long(153), builder.use("mp")), library.long(2)
                            ),
                            library.long(5),
                        ),
                    ),
                    library.long(1),
                ),
            ),
            builder.let(
                "m",
                library.cond(
                    library.lt(builder.use("mp"), library.long(10)),
                    library.add(builder.use("mp"), library.long(3)),
                    library.sub(builder.use("mp"), library.long(9)),
                ),
            ),
            library.ret(
                library.mk(
                    "civil",
                    entry(
                        "year",
                        library.cond(
                            library.lt(builder.use("m"), library.long(3)),
                            library.add(builder.use("y"), library.long(1)),
                            builder.use("y"),
                        ),
                    ),
                    entry("month", builder.use("m")),
                    entry("day", builder.use("d")),
                    entry("hour", module_builder.operator_div(builder.use("rem"), library.long(3600000))),
                    entry(
                        "minute",
                        module_builder.operator_mod(
                            module_builder.operator_div(builder.use("rem"), library.long(60000)), library.long(60)
                        ),
                    ),
                    entry(
                        "second",
                        module_builder.operator_mod(
                            module_builder.operator_div(builder.use("rem"), library.long(1000)), library.long(60)
                        ),
                    ),
                    entry("ms", module_builder.operator_mod(builder.use("rem"), library.long(1000))),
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
            builder.let("t", library.to_s(library.a(0))),
            builder.let("parts", library.new_list("str")),
            library.range_(
                library.sub(library.a(1), library.len_(builder.call(module_builder.eval_str_utf8(), builder.use("t")))),
                "pi",
                library.push(builder.use("parts"), library.s("0")),
            ),
            library.push(builder.use("parts"), builder.use("t")),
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

    # `utc_ms_text(ms)`: `%Y-%m-%d %H:%M:%S%.3f` of a UTC time in milliseconds since the epoch
    library.func(
        "utc_ms_text",
        "long",
        "str",
        lambda: [
            builder.let("c", library.call("civil_of_ms", builder.use("arg"))),
            library.ret(
                library.cat(*date_time_parts(builder.use("c"), " "), ".", pad(builder.field(builder.use("c"), "ms"), 3))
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
            builder.let("off", module_builder.as_(library.a(1), module_builder.types_long())),
            builder.let(
                "c",
                library.call(
                    "civil_of_ms",
                    library.add(library.a(0), module_builder.operator_mul(builder.use("off"), library.long(60000))),
                ),
            ),
            builder.let(
                "aoff",
                library.cond(
                    library.lt(builder.use("off"), library.long(0)),
                    library.sub(library.long(0), builder.use("off")),
                    builder.use("off"),
                ),
            ),
            library.ret(
                library.cat(
                    *date_time_parts(builder.use("c"), "T"),
                    library.cond(
                        library.eq(builder.field(builder.use("c"), "ms"), library.long(0)),
                        library.s(""),
                        library.cat(".", pad(builder.field(builder.use("c"), "ms"), 3)),
                    ),
                    library.cond(library.lt(builder.use("off"), library.long(0)), library.s("-"), library.s("+")),
                    pad(module_builder.operator_div(builder.use("aoff"), library.long(60)), 2),
                    ":",
                    pad(module_builder.operator_mod(builder.use("aoff"), library.long(60)), 2),
                )
            ),
        ],
    )
