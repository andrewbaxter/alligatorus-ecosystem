"""Text formatting helpers shared by the dialects: Rust's float `Display`/`Debug` text (the crate formats literals
with Rust; the host's double text differs in when it switches to exponents), and the UTC date/time text of the
time literals (`%Y-%m-%d %H:%M:%S%.3f`, RFC 3339)."""

from ..eco_mb import p


def declare(L):
    e, mb = L.e, L.mb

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
            e.let("bs", e.call(mb.eval_str_utf8(), e.v("arg"))),
            e.let("text", e.v("arg")),
            L.if_(
                L.eq(e.v("text"), L.s("NaN")),
                L.ret(
                    L.mk(
                        "fdigits",
                        p("special", L.s("NaN")),
                        p("neg", L.false()),
                        p("digits", e.list_new(mb.types_byte())),
                        p("point", L.int_(0)),
                    )
                ),
            ),
            L.if_(
                L.eq(e.v("text"), L.s("Infinity")),
                L.ret(
                    L.mk(
                        "fdigits",
                        p("special", L.s("inf")),
                        p("neg", L.false()),
                        p("digits", e.list_new(mb.types_byte())),
                        p("point", L.int_(0)),
                    )
                ),
            ),
            L.if_(
                L.eq(e.v("text"), L.s("-Infinity")),
                L.ret(
                    L.mk(
                        "fdigits",
                        p("special", L.s("inf")),
                        p("neg", L.true()),
                        p("digits", e.list_new(mb.types_byte())),
                        p("point", L.int_(0)),
                    )
                ),
            ),
            L.cell("neg", L.false()),
            e.let("ds", e.list_new(mb.types_byte())),
            L.cell("before", L.int_(0)),
            L.cell("seen_point", L.false()),
            L.cell("in_exp", L.false()),
            L.cell("exp_neg", L.false()),
            L.cell("exp", L.int_(0)),
            L.each(
                e.v("bs"),
                "b",
                e.let("c", b2i(e.v("b"))),
                L.ifel(
                    L.cv("in_exp"),
                    [
                        L.ifel(
                            L.eq(e.v("c"), ch("-")),
                            [L.cset("exp_neg", L.true())],
                            [L.cset("exp", L.add(mb.operator_mul(L.cv("exp"), L.int_(10)), L.sub(e.v("c"), ch("0"))))],
                        )
                    ],
                    [
                        L.ifel(
                            L.eq(e.v("c"), ch("-")),
                            [L.cset("neg", L.true())],
                            [
                                L.ifel(
                                    L.eq(e.v("c"), ch(".")),
                                    [L.cset("seen_point", L.true())],
                                    [
                                        L.ifel(
                                            L.eq(e.v("c"), ch("E")),
                                            [L.cset("in_exp", L.true())],
                                            [
                                                L.push(e.v("ds"), e.v("b")),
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
            e.let("expv", L.cond(L.cv("exp_neg"), L.sub(L.int_(0), L.cv("exp")), L.cv("exp"))),
            # strip leading zeros (each moves the point left) and trailing zeros
            L.cell("start", L.int_(0)),
            e.mb.labeled(
                "lz",
                e.mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.cv("start"), L.len_(e.v("ds")))), e.mb.return_label("lz")),
                        L.if_(L.not_(L.eq(b2i(L.get(e.v("ds"), L.cv("start"))), ch("0"))), e.mb.return_label("lz")),
                        L.cset("start", L.add(L.cv("start"), L.int_(1))),
                    )
                ),
            ),
            L.cell("end", L.len_(e.v("ds"))),
            e.mb.labeled(
                "tz",
                e.mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.cv("start"), L.cv("end"))), e.mb.return_label("tz")),
                        L.if_(
                            L.not_(L.eq(b2i(L.get(e.v("ds"), L.sub(L.cv("end"), L.int_(1)))), ch("0"))),
                            e.mb.return_label("tz"),
                        ),
                        L.cset("end", L.sub(L.cv("end"), L.int_(1))),
                    )
                ),
            ),
            e.let("digits", e.list_new(mb.types_byte())),
            L.range_(
                L.sub(L.cv("end"), L.cv("start")),
                "di",
                L.push(e.v("digits"), L.get(e.v("ds"), L.add(L.cv("start"), e.v("di")))),
            ),
            L.ret(
                L.mk(
                    "fdigits",
                    p("special", L.s("")),
                    p("neg", L.cv("neg")),
                    p("digits", e.v("digits")),
                    p("point", L.add(L.sub(L.cv("before"), L.cv("start")), e.v("expv"))),
                )
            ),
        ],
    )

    def zeros_into(out, n):
        return L.range_(n, "zi", L.push(out, L.get(e.call(mb.eval_str_utf8(), e.s("0")), L.int_(0))))

    def push_str(out, text):
        return L.each(e.call(mb.eval_str_utf8(), e.s(text)), "pc", L.push(out, e.v("pc")))

    def push_digits(out, digits, lo, hi):
        return L.range_(L.sub(hi, lo), "pd", L.push(out, L.get(digits, L.add(lo, e.v("pd")))))

    def decimal(out, fd, min_frac):
        """`fd` in plain decimal notation into `out`; `min_frac` 1 for Debug (`1.0`), 0 for Display (`1`)."""
        digits = e.fld(fd, "digits")
        point = e.fld(fd, "point")
        n = L.len_(digits)
        return e.seq(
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
        digits = e.fld(fd, "digits")
        n = L.len_(digits)
        return e.seq(
            push_digits(out, digits, L.int_(0), L.int_(1)),
            L.if_(L.lt(L.int_(1), n), push_str(out, "."), push_digits(out, digits, L.int_(1), n)),
            push_str(out, "e"),
            L.each(
                e.call(mb.eval_str_utf8(), L.to_s(L.sub(e.fld(fd, "point"), L.int_(1)))), "ec", L.push(out, e.v("ec"))
            ),
        )

    def fmt(debug):
        def body():
            out = e.v("out")
            return [
                e.let("fd", L.call("float_digits", e.v("arg"))),
                L.if_(
                    L.not_(L.eq(e.fld(e.v("fd"), "special"), L.s(""))),
                    L.ret(
                        L.cond(
                            e.fld(e.v("fd"), "neg"),
                            L.cat("-", e.fld(e.v("fd"), "special")),
                            e.fld(e.v("fd"), "special"),
                        )
                    ),
                ),
                e.let("out", e.list_new(mb.types_byte())),
                L.if_(e.fld(e.v("fd"), "neg"), push_str(out, "-")),
                *(
                    [
                        L.ifel(
                            L.and_(
                                L.lt(L.int_(0), L.len_(e.fld(e.v("fd"), "digits"))),
                                # |x| < 1e-4 is point < -3; |x| >= 1e16 is point > 16
                                L.or_(
                                    L.lt(e.fld(e.v("fd"), "point"), L.int_(-3)),
                                    L.lt(L.int_(16), e.fld(e.v("fd"), "point")),
                                ),
                            ),
                            [exponential(out, e.v("fd"))],
                            [decimal(out, e.v("fd"), 1)],
                        )
                    ]
                    if debug
                    else [decimal(out, e.v("fd"), 0)]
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
            e.let("days", fdiv(e.v("arg"), L.long(86400000))),
            e.let("rem", L.sub(e.v("arg"), mb.operator_mul(e.v("days"), L.long(86400000)))),
            e.let("z", L.add(e.v("days"), L.long(719468))),
            e.let("era", fdiv(e.v("z"), L.long(146097))),
            e.let("doe", L.sub(e.v("z"), mb.operator_mul(e.v("era"), L.long(146097)))),
            e.let(
                "yoe",
                mb.operator_div(
                    L.sub(
                        L.add(
                            L.sub(e.v("doe"), mb.operator_div(e.v("doe"), L.long(1460))),
                            mb.operator_div(e.v("doe"), L.long(36524)),
                        ),
                        mb.operator_div(e.v("doe"), L.long(146096)),
                    ),
                    L.long(365),
                ),
            ),
            e.let("y", L.add(e.v("yoe"), mb.operator_mul(e.v("era"), L.long(400)))),
            e.let(
                "doy",
                L.sub(
                    e.v("doe"),
                    L.sub(
                        L.add(mb.operator_mul(L.long(365), e.v("yoe")), mb.operator_div(e.v("yoe"), L.long(4))),
                        mb.operator_div(e.v("yoe"), L.long(100)),
                    ),
                ),
            ),
            e.let("mp", mb.operator_div(L.add(mb.operator_mul(L.long(5), e.v("doy")), L.long(2)), L.long(153))),
            e.let(
                "d",
                L.add(
                    L.sub(
                        e.v("doy"),
                        mb.operator_div(L.add(mb.operator_mul(L.long(153), e.v("mp")), L.long(2)), L.long(5)),
                    ),
                    L.long(1),
                ),
            ),
            e.let("m", L.cond(L.lt(e.v("mp"), L.long(10)), L.add(e.v("mp"), L.long(3)), L.sub(e.v("mp"), L.long(9)))),
            L.ret(
                L.mk(
                    "civil",
                    p("year", L.cond(L.lt(e.v("m"), L.long(3)), L.add(e.v("y"), L.long(1)), e.v("y"))),
                    p("month", e.v("m")),
                    p("day", e.v("d")),
                    p("hour", mb.operator_div(e.v("rem"), L.long(3600000))),
                    p("minute", mb.operator_mod(mb.operator_div(e.v("rem"), L.long(60000)), L.long(60))),
                    p("second", mb.operator_mod(mb.operator_div(e.v("rem"), L.long(1000)), L.long(60))),
                    p("ms", mb.operator_mod(e.v("rem"), L.long(1000))),
                )
            ),
        ],
    )

    def pad(x, width):
        """`x` (a non-negative long) zero-padded to `width` digits."""
        return L.call("pad_long", e.tup(x, L.int_(width)))

    L.func(
        "pad_long",
        ("tup", "long", "int"),
        "str",
        lambda: [
            e.let("t", L.to_s(L.a(0))),
            e.let("parts", L.new_list("str")),
            L.range_(L.sub(L.a(1), L.len_(e.call(mb.eval_str_utf8(), e.v("t")))), "pi", L.push(e.v("parts"), L.s("0"))),
            L.push(e.v("parts"), e.v("t")),
            L.ret(L.join(e.v("parts"), "")),
        ],
    )

    def ymd_hms(c, date_sep):
        return [
            pad(e.fld(c, "year"), 4),
            "-",
            pad(e.fld(c, "month"), 2),
            "-",
            pad(e.fld(c, "day"), 2),
            date_sep,
            pad(e.fld(c, "hour"), 2),
            ":",
            pad(e.fld(c, "minute"), 2),
            ":",
            pad(e.fld(c, "second"), 2),
        ]

    # `utc_ms_text(ms)`: `%Y-%m-%d %H:%M:%S%.3f` of a UTC time in milliseconds since the epoch
    L.func(
        "utc_ms_text",
        "long",
        "str",
        lambda: [
            e.let("c", L.call("civil_of_ms", e.v("arg"))),
            L.ret(L.cat(*ymd_hms(e.v("c"), " "), ".", pad(e.fld(e.v("c"), "ms"), 3))),
        ],
    )
    # `rfc3339_text((ms, offset_minutes))`: chrono's `to_rfc3339()` of the time at that offset (fraction only when
    # not whole seconds)
    L.func(
        "rfc3339_text",
        ("tup", "long", "int"),
        "str",
        lambda: [
            e.let("off", mb.as_(L.a(1), mb.types_long())),
            e.let("c", L.call("civil_of_ms", L.add(L.a(0), mb.operator_mul(e.v("off"), L.long(60000))))),
            e.let("aoff", L.cond(L.lt(e.v("off"), L.long(0)), L.sub(L.long(0), e.v("off")), e.v("off"))),
            L.ret(
                L.cat(
                    *ymd_hms(e.v("c"), "T"),
                    L.cond(L.eq(e.fld(e.v("c"), "ms"), L.long(0)), L.s(""), L.cat(".", pad(e.fld(e.v("c"), "ms"), 3))),
                    L.cond(L.lt(e.v("off"), L.long(0)), L.s("-"), L.s("+")),
                    pad(mb.operator_div(e.v("aoff"), L.long(60)), 2),
                    ":",
                    pad(mb.operator_mod(e.v("aoff"), L.long(60)), 2),
                )
            ),
        ],
    )
