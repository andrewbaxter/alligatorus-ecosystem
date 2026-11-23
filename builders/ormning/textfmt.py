"""Text formatting helpers shared by the dialects: Rust's float `Display`/`Debug` text (the crate formats literals
with Rust; the host's double text differs in when it switches to exponents), and the UTC date/time text of the
time literals (`%Y-%m-%d %H:%M:%S%.3f`, RFC 3339)."""

from ..eco_mb import entry


def declare(L):
    builder, mb = L.builder, L.module_builder

    def b2i(x):
        return mb.as_(x, mb.types_int())

    def ch(c):
        return L.int_(ord(c))

    # Shortest digits of a host float text (`1.5E-7`, `123.25`, `NaN`, `Infinity`): {special, neg, digits, point} with
    # the value 0.DIGITS * 10^point, digits without leading or trailing zeros ("" for zero).
    L.record("fdigits", [("special", "str"), ("neg", "bool"), ("digits", ("list", "byte")), ("point", "int")])
    L.func(
        "float_digits",
        "str",
        "fdigits",
        lambda: [
            builder.let("bs", builder.call(mb.eval_str_utf8(), builder.use("arg"))),
            builder.let("text", builder.use("arg")),
            L.if_(
                L.eq(builder.use("text"), L.s("NaN")),
                L.ret(
                    L.mk(
                        "fdigits",
                        entry("special", L.s("NaN")),
                        entry("neg", L.false()),
                        entry("digits", builder.list_new(mb.types_byte())),
                        entry("point", L.int_(0)),
                    )
                ),
            ),
            L.if_(
                L.eq(builder.use("text"), L.s("Infinity")),
                L.ret(
                    L.mk(
                        "fdigits",
                        entry("special", L.s("inf")),
                        entry("neg", L.false()),
                        entry("digits", builder.list_new(mb.types_byte())),
                        entry("point", L.int_(0)),
                    )
                ),
            ),
            L.if_(
                L.eq(builder.use("text"), L.s("-Infinity")),
                L.ret(
                    L.mk(
                        "fdigits",
                        entry("special", L.s("inf")),
                        entry("neg", L.true()),
                        entry("digits", builder.list_new(mb.types_byte())),
                        entry("point", L.int_(0)),
                    )
                ),
            ),
            L.cell("neg", L.false()),
            builder.let("ds", builder.list_new(mb.types_byte())),
            L.cell("before", L.int_(0)),
            L.cell("seen_point", L.false()),
            L.cell("in_exp", L.false()),
            L.cell("exp_neg", L.false()),
            L.cell("exp", L.int_(0)),
            L.each(
                builder.use("bs"),
                "b",
                builder.let("c", b2i(builder.use("b"))),
                L.ifel(
                    L.cv("in_exp"),
                    [
                        L.ifel(
                            L.eq(builder.use("c"), ch("-")),
                            [L.cset("exp_neg", L.true())],
                            [
                                L.cset(
                                    "exp",
                                    L.add(mb.operator_mul(L.cv("exp"), L.int_(10)), L.sub(builder.use("c"), ch("0"))),
                                )
                            ],
                        )
                    ],
                    [
                        L.ifel(
                            L.eq(builder.use("c"), ch("-")),
                            [L.cset("neg", L.true())],
                            [
                                L.ifel(
                                    L.eq(builder.use("c"), ch(".")),
                                    [L.cset("seen_point", L.true())],
                                    [
                                        L.ifel(
                                            L.eq(builder.use("c"), ch("E")),
                                            [L.cset("in_exp", L.true())],
                                            [
                                                L.push(builder.use("ds"), builder.use("b")),
                                                L.if_(
                                                    L.not_(L.cv("seen_point")),
                                                    L.cset("before", L.add(L.cv("before"), L.int_(1))),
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
            builder.let("expv", L.cond(L.cv("exp_neg"), L.sub(L.int_(0), L.cv("exp")), L.cv("exp"))),
            # strip leading zeros (each moves the point left) and trailing zeros
            L.cell("start", L.int_(0)),
            builder.module_builder.labeled(
                "lz",
                builder.module_builder.loop(
                    builder.sequence(
                        L.if_(
                            L.not_(L.lt(L.cv("start"), L.len_(builder.use("ds")))),
                            builder.module_builder.return_label("lz"),
                        ),
                        L.if_(
                            L.not_(L.eq(b2i(L.get(builder.use("ds"), L.cv("start"))), ch("0"))),
                            builder.module_builder.return_label("lz"),
                        ),
                        L.cset("start", L.add(L.cv("start"), L.int_(1))),
                    )
                ),
            ),
            L.cell("end", L.len_(builder.use("ds"))),
            builder.module_builder.labeled(
                "tz",
                builder.module_builder.loop(
                    builder.sequence(
                        L.if_(L.not_(L.lt(L.cv("start"), L.cv("end"))), builder.module_builder.return_label("tz")),
                        L.if_(
                            L.not_(L.eq(b2i(L.get(builder.use("ds"), L.sub(L.cv("end"), L.int_(1)))), ch("0"))),
                            builder.module_builder.return_label("tz"),
                        ),
                        L.cset("end", L.sub(L.cv("end"), L.int_(1))),
                    )
                ),
            ),
            builder.let("digits", builder.list_new(mb.types_byte())),
            L.range_(
                L.sub(L.cv("end"), L.cv("start")),
                "di",
                L.push(builder.use("digits"), L.get(builder.use("ds"), L.add(L.cv("start"), builder.use("di")))),
            ),
            L.ret(
                L.mk(
                    "fdigits",
                    entry("special", L.s("")),
                    entry("neg", L.cv("neg")),
                    entry("digits", builder.use("digits")),
                    entry("point", L.add(L.sub(L.cv("before"), L.cv("start")), builder.use("expv"))),
                )
            ),
        ],
    )

    def zeros_into(out, n):
        return L.range_(n, "zi", L.push(out, L.get(builder.call(mb.eval_str_utf8(), builder.string("0")), L.int_(0))))

    def push_str(out, text):
        return L.each(builder.call(mb.eval_str_utf8(), builder.string(text)), "pc", L.push(out, builder.use("pc")))

    def push_digits(out, digits, lo, hi):
        return L.range_(L.sub(hi, lo), "pd", L.push(out, L.get(digits, L.add(lo, builder.use("pd")))))

    def decimal(out, fd, min_frac):
        """`fd` in plain decimal notation into `out`; `min_frac` 1 for Debug (`1.0`), 0 for Display (`1`)."""
        digits = builder.field(fd, "digits")
        point = builder.field(fd, "point")
        n = L.len_(digits)
        return builder.sequence(
            L.ifel(
                L.eq(n, L.int_(0)),
                [push_str(out, "0"), *([push_str(out, ".0")] if min_frac else [])],
                [
                    L.ifel(
                        L.not_(L.lt(L.int_(0), point)),
                        [
                            push_str(out, "0."),
                            zeros_into(out, L.sub(L.int_(0), point)),
                            push_digits(out, digits, L.int_(0), n),
                        ],
                        [
                            L.ifel(
                                L.not_(L.lt(point, n)),
                                [
                                    push_digits(out, digits, L.int_(0), n),
                                    zeros_into(out, L.sub(point, n)),
                                    *([push_str(out, ".0")] if min_frac else []),
                                ],
                                [
                                    push_digits(out, digits, L.int_(0), point),
                                    push_str(out, "."),
                                    push_digits(out, digits, point, n),
                                ],
                            )
                        ],
                    )
                ],
            ),
        )

    def exponential(out, fd):
        digits = builder.field(fd, "digits")
        n = L.len_(digits)
        return builder.sequence(
            push_digits(out, digits, L.int_(0), L.int_(1)),
            L.if_(L.lt(L.int_(1), n), push_str(out, "."), push_digits(out, digits, L.int_(1), n)),
            push_str(out, "e"),
            L.each(
                builder.call(mb.eval_str_utf8(), L.to_s(L.sub(builder.field(fd, "point"), L.int_(1)))),
                "ec",
                L.push(out, builder.use("ec")),
            ),
        )

    def fmt(debug):
        def body():
            out = builder.use("out")
            return [
                builder.let("fd", L.call("float_digits", builder.use("arg"))),
                L.if_(
                    L.not_(L.eq(builder.field(builder.use("fd"), "special"), L.s(""))),
                    L.ret(
                        L.cond(
                            builder.field(builder.use("fd"), "neg"),
                            L.cat("-", builder.field(builder.use("fd"), "special")),
                            builder.field(builder.use("fd"), "special"),
                        )
                    ),
                ),
                builder.let("out", builder.list_new(mb.types_byte())),
                L.if_(builder.field(builder.use("fd"), "neg"), push_str(out, "-")),
                *(
                    [
                        L.ifel(
                            L.and_(
                                L.lt(L.int_(0), L.len_(builder.field(builder.use("fd"), "digits"))),
                                # |x| < 1e-4 is point < -3; |x| >= 1e16 is point > 16
                                L.or_(
                                    L.lt(builder.field(builder.use("fd"), "point"), L.int_(-3)),
                                    L.lt(L.int_(16), builder.field(builder.use("fd"), "point")),
                                ),
                            ),
                            [exponential(out, builder.use("fd"))],
                            [decimal(out, builder.use("fd"), 1)],
                        )
                    ]
                    if debug
                    else [decimal(out, builder.use("fd"), 0)]
                ),
                L.ret(L.call("utf8", out)),
            ]

        return body

    # `float_display(text)`/`float_debug(text)`: Rust's `to_string()` / `{:?}` of the float whose host text is `text`
    L.func("float_display", "str", "str", fmt(False))
    L.func("float_debug", "str", "str", fmt(True))

    # ---- dates: civil from days since the epoch (Howard Hinnant's algorithm)

    def fdiv(a, b):
        """Floor division of longs."""
        q = mb.operator_div(a, b)
        return L.cond(
            L.and_(L.not_(L.eq(mb.operator_mod(a, b), L.long(0))), L.lt(a, L.long(0))),
            L.sub(q, L.long(1)),
            q,
        )

    L.record(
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
    L.func(
        "civil_of_ms",
        "long",
        "civil",
        lambda: [
            builder.let("days", fdiv(builder.use("arg"), L.long(86400000))),
            builder.let("rem", L.sub(builder.use("arg"), mb.operator_mul(builder.use("days"), L.long(86400000)))),
            builder.let("z", L.add(builder.use("days"), L.long(719468))),
            builder.let("era", fdiv(builder.use("z"), L.long(146097))),
            builder.let("doe", L.sub(builder.use("z"), mb.operator_mul(builder.use("era"), L.long(146097)))),
            builder.let(
                "yoe",
                mb.operator_div(
                    L.sub(
                        L.add(
                            L.sub(builder.use("doe"), mb.operator_div(builder.use("doe"), L.long(1460))),
                            mb.operator_div(builder.use("doe"), L.long(36524)),
                        ),
                        mb.operator_div(builder.use("doe"), L.long(146096)),
                    ),
                    L.long(365),
                ),
            ),
            builder.let("y", L.add(builder.use("yoe"), mb.operator_mul(builder.use("era"), L.long(400)))),
            builder.let(
                "doy",
                L.sub(
                    builder.use("doe"),
                    L.sub(
                        L.add(
                            mb.operator_mul(L.long(365), builder.use("yoe")),
                            mb.operator_div(builder.use("yoe"), L.long(4)),
                        ),
                        mb.operator_div(builder.use("yoe"), L.long(100)),
                    ),
                ),
            ),
            builder.let(
                "mp", mb.operator_div(L.add(mb.operator_mul(L.long(5), builder.use("doy")), L.long(2)), L.long(153))
            ),
            builder.let(
                "d",
                L.add(
                    L.sub(
                        builder.use("doy"),
                        mb.operator_div(L.add(mb.operator_mul(L.long(153), builder.use("mp")), L.long(2)), L.long(5)),
                    ),
                    L.long(1),
                ),
            ),
            builder.let(
                "m",
                L.cond(
                    L.lt(builder.use("mp"), L.long(10)),
                    L.add(builder.use("mp"), L.long(3)),
                    L.sub(builder.use("mp"), L.long(9)),
                ),
            ),
            L.ret(
                L.mk(
                    "civil",
                    entry(
                        "year",
                        L.cond(L.lt(builder.use("m"), L.long(3)), L.add(builder.use("y"), L.long(1)), builder.use("y")),
                    ),
                    entry("month", builder.use("m")),
                    entry("day", builder.use("d")),
                    entry("hour", mb.operator_div(builder.use("rem"), L.long(3600000))),
                    entry("minute", mb.operator_mod(mb.operator_div(builder.use("rem"), L.long(60000)), L.long(60))),
                    entry("second", mb.operator_mod(mb.operator_div(builder.use("rem"), L.long(1000)), L.long(60))),
                    entry("ms", mb.operator_mod(builder.use("rem"), L.long(1000))),
                )
            ),
        ],
    )

    def pad(x, width):
        """`x` (a non-negative long) zero-padded to `width` digits."""
        return L.call("pad_long", builder.tuple(x, L.int_(width)))

    L.func(
        "pad_long",
        ("tup", "long", "int"),
        "str",
        lambda: [
            builder.let("t", L.to_s(L.a(0))),
            builder.let("parts", L.new_list("str")),
            L.range_(
                L.sub(L.a(1), L.len_(builder.call(mb.eval_str_utf8(), builder.use("t")))),
                "pi",
                L.push(builder.use("parts"), L.s("0")),
            ),
            L.push(builder.use("parts"), builder.use("t")),
            L.ret(L.join(builder.use("parts"), "")),
        ],
    )

    def ymd_hms(c, date_sep):
        return [
            pad(builder.field(c, "year"), 4),
            "-",
            pad(builder.field(c, "month"), 2),
            "-",
            pad(builder.field(c, "day"), 2),
            date_sep,
            pad(builder.field(c, "hour"), 2),
            ":",
            pad(builder.field(c, "minute"), 2),
            ":",
            pad(builder.field(c, "second"), 2),
        ]

    # `utc_ms_text(ms)`: `%Y-%m-%d %H:%M:%S%.3f` of a UTC time in milliseconds since the epoch
    L.func(
        "utc_ms_text",
        "long",
        "str",
        lambda: [
            builder.let("c", L.call("civil_of_ms", builder.use("arg"))),
            L.ret(L.cat(*ymd_hms(builder.use("c"), " "), ".", pad(builder.field(builder.use("c"), "ms"), 3))),
        ],
    )
    # `rfc3339_text((ms, offset_minutes))`: chrono's `to_rfc3339()` of the time at that offset (fraction only when
    # not whole seconds)
    L.func(
        "rfc3339_text",
        ("tup", "long", "int"),
        "str",
        lambda: [
            builder.let("off", mb.as_(L.a(1), mb.types_long())),
            builder.let("c", L.call("civil_of_ms", L.add(L.a(0), mb.operator_mul(builder.use("off"), L.long(60000))))),
            builder.let(
                "aoff",
                L.cond(L.lt(builder.use("off"), L.long(0)), L.sub(L.long(0), builder.use("off")), builder.use("off")),
            ),
            L.ret(
                L.cat(
                    *ymd_hms(builder.use("c"), "T"),
                    L.cond(
                        L.eq(builder.field(builder.use("c"), "ms"), L.long(0)),
                        L.s(""),
                        L.cat(".", pad(builder.field(builder.use("c"), "ms"), 3)),
                    ),
                    L.cond(L.lt(builder.use("off"), L.long(0)), L.s("-"), L.s("+")),
                    pad(mb.operator_div(builder.use("aoff"), L.long(60)), 2),
                    ":",
                    pad(mb.operator_mod(builder.use("aoff"), L.long(60)), 2),
                )
            ),
        ],
    )
