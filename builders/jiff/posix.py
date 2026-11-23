"""POSIX TZ strings (jiff-core src/tz/posix.rs as jiff uses it, `TimeZone::posix`; the printer is jiff's
fmt/temporal/printer.rs `print_posix_time_zone`).

A parsed POSIX time zone is the struct `posix_tz` (jiff-core's `posix::TimeZone`): its standard abbreviation and
offset and an option of its DST (`posix_dst`: abbreviation, offset and transition rule). jiff only ever makes one by
parsing (`TimeZone::posix`, `posix_tz_parse`), so the functions over it take a parsed one (jiff-core's `expect`s on
its fields hold).

Parsing is jiff-core's `Parser` with the IANA v3+ extensions on (as both `TimeZone::parse` and `parse_prefix` set
it). Its errors are jiff-core's `ParseErrorKind`, each an `error` variant (`posix_<kind>`) whose payload is the
nested error as enums mirroring jiff-core's error types (`posix_<type>_error`; the number and range errors of every
int field share `posix_field_error`, the field being the variant holding it). Variants jiff-core can't produce on
this path are not ported: `NumberError::TooBig` (numbers have at most three digits), the `InvalidUtf8` errors (an
abbreviation is ASCII), `TimeError::HourPosix` (the IANA hours are always on) and the `TzEnv*` kinds (`TzEnv` is not
`TimeZone::posix`). The parser's position is passed between its functions with the value parsed (`posix_parsed_*`).

Evaluation is jiff-core's: `posix_tz_to_offset`, `posix_tz_to_offset_info` (jiff's `TimeZoneOffsetInfo`, with the
`dst` enum), `posix_tz_to_ambiguous_offset` (`to_ambiguous_timestamp(..).offset()`, jiff's `AmbiguousOffset`) and
`posix_tz_previous_transition`/`posix_tz_next_transition` (options of `time_zone_transition`), over the DST range of
a year (`posix_dst_info`, in UTC or wall clock time). They never fail (jiff-core's `expect`s hold on parsed zones).
"""

from . import civil
from .civil import DATE, DATETIME, TIME, WEEKDAY, WEEKDAYS
from .offset import OFFSET
from .spec import (
    OFFSET_TOTAL_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    enum,
    error,
    fn,
    option,
    struct,
)
from .spec import case_ts, case_utc, case_wall
from .text import SINK, TEXT, byte, done, push
from .timestamp import TS

# jiff-core's `REASONABLE_ABBREVIATION_MAX` (with `alloc`, as jiff builds it)
ABBREVIATION_MAX = 255
# `TransitionCivilTime::DEFAULT`: 02:00:00
TIME_DEFAULT = 2 * 3600

# --- the parsed time zone ---

WEEKDAY_OF_MONTH = struct("posix_weekday_of_month", ("month", "i8"), ("week", "i8"), ("weekday", WEEKDAY))
DAY = enum("posix_day", ("julian_one", "i16"), ("julian_zero", "i16"), ("weekday_of_month", WEEKDAY_OF_MONTH))
TRANSITION_TIME = struct("posix_transition_civil_time", ("second", "i32"))
DAY_TIME = struct("posix_day_time", ("date", DAY), ("time", TRANSITION_TIME))
RULE = struct("posix_rule", ("start", DAY_TIME), ("end", DAY_TIME))
DST = struct("posix_dst", ("abbrev", TEXT), ("offset", OFFSET), ("rule", RULE))
TZ = struct("posix_tz", ("std_abbrev", TEXT), ("std_offset", OFFSET), ("dst", option(DST)))
# `TimeZone::parse_prefix`'s `(TimeZone, usize)`
TZ_PREFIX = struct("posix_tz_prefix", ("tz", TZ), ("len", "i64"))

# a parser function's value and the position after it
PARSED_I32 = struct("posix_parsed_i32", ("value", "i32"), ("pos", "i64"))
PARSED_TEXT = struct("posix_parsed_text", ("text", TEXT), ("pos", "i64"))
PARSED_DAY_TIME = struct("posix_parsed_day_time", ("day_time", DAY_TIME), ("pos", "i64"))

# --- the parse errors (jiff-core's error types, see the module docs) ---

NUMBER_ERROR = enum("posix_number_error", "empty", "expected_length", "invalid_digit")
FIELD_ERROR = enum("posix_field_error", ("parse", NUMBER_ERROR), "range")
SIGN_ERROR = enum("posix_optional_sign_error", "expected_digit_after_minus", "expected_digit_after_plus")
OFFSET_ERROR = enum(
    "posix_offset_error",
    ("hour_posix", FIELD_ERROR),
    "incomplete_minutes",
    "incomplete_seconds",
    ("minute", FIELD_ERROR),
    ("optional_sign", SIGN_ERROR),
    ("second", FIELD_ERROR),
)
QUOTED_ERROR = enum(
    "posix_quoted_abbreviation_error",
    "too_long",
    "too_short",
    "unexpected_end",
    "unexpected_end_after_opening",
    "unexpected_last_byte",
)
UNQUOTED_ERROR = enum("posix_unquoted_abbreviation_error", "too_long", "too_short")
ABBREVIATION_ERROR = enum("posix_abbreviation_error", ("quoted", QUOTED_ERROR), ("unquoted", UNQUOTED_ERROR))
WEEKDAY_OF_MONTH_ERROR = enum(
    "posix_weekday_of_month_error",
    "expected_day_of_week_after_week",
    "expected_dot_after_month",
    "expected_dot_after_week",
    "expected_week_after_month",
    ("month", FIELD_ERROR),
    ("week_of_month", FIELD_ERROR),
    ("weekday", FIELD_ERROR),
)
DATE_ERROR = enum(
    "posix_date_error",
    "expected_julian_no_leap",
    "expected_month_week_weekday",
    ("julian_leap", FIELD_ERROR),
    ("julian_no_leap", FIELD_ERROR),
    "unexpected_byte",
    ("weekday_of_month", WEEKDAY_OF_MONTH_ERROR),
)
TIME_ERROR = enum(
    "posix_time_error",
    ("hour_iana", FIELD_ERROR),
    "incomplete_minutes",
    "incomplete_seconds",
    ("minute", FIELD_ERROR),
    ("optional_sign", SIGN_ERROR),
    ("second", FIELD_ERROR),
)
DATETIME_ERROR = enum("posix_datetime_error", ("date", DATE_ERROR), "expected_time", ("time", TIME_ERROR))
RULE_ERROR = enum(
    "posix_rule_error", ("datetime_end", DATETIME_ERROR), ("datetime_start", DATETIME_ERROR), "expected_end"
)

# jiff-core's `ParseErrorKind`
error("posix_abbreviation_dst", ABBREVIATION_ERROR)
error("posix_abbreviation_std", ABBREVIATION_ERROR)
error("posix_empty")
error("posix_expected_comma_after_dst")
error("posix_found_dst_no_rule")
error("posix_found_dst_no_rule_with_offset")
error("posix_found_end_after_comma")
error("posix_found_remaining")
error("posix_offset_dst", OFFSET_ERROR)
error("posix_offset_std", OFFSET_ERROR)
error("posix_rule", RULE_ERROR)


# --- the parser's state: the parameter `text`, the i64 locals `pos` (the position) and `len` (the text's length) ---

PARSE_CALLS = ["text_len", "text_byte"]


def _start(c):
    """A parser function's first statements: `pos` from its parameter, `len` the text's."""
    return [c.let("pos", c.p("pos")), c.let("len", c.call("text_len", c.p("text")))]


def _pos(c):
    return c.v("pos")


def _is_done(c):
    return c.eq(c.v("pos"), c.v("len"))


def _byte(c):
    """The byte at the position (the parser isn't done)."""
    return c.call("text_byte", c.p("text"), c.v("pos"))


def _bump(c):
    """Moves past the byte at the position (the parser isn't done): jiff-core's `bump`, whose result (the parser
    isn't done after it) callers test with `_is_done`."""
    return c.set(c.v("pos"), c.add(c.v("pos"), c.k64(1)))


def _byte_is(c, pred):
    """A bool: the parser isn't done and its byte (a thunk) satisfies `pred` (`maybe_byte() == Some(..)`)."""
    return c.if_(_is_done(c), c.k(False, "bool"), pred(lambda: _byte(c)))


def _in(c, b, lo, hi):
    """A bool: the byte `b()` lies within the ASCII characters `lo..=hi`."""
    return c.and_(c.ge(b(), byte(c, lo)), c.le(b(), byte(c, hi)))


def _is(c, ch):
    return lambda b: c.eq(b(), byte(c, ch))


def _is_digit(c):
    return lambda b: _in(c, b, "0", "9")


def _is_alpha(c):
    return lambda b: c.or_(_in(c, b, "a", "z"), _in(c, b, "A", "Z"))


def _is_quoted_byte(c):
    """An ASCII alphanumeric, `+` or `-` (a quoted abbreviation's bytes)."""
    return lambda b: c.or_(
        c.or_(_is_alpha(c)(b), _is_digit(c)(b)), c.or_(c.eq(b(), byte(c, "+")), c.eq(b(), byte(c, "-")))
    )


def _digit(c):
    """The digit of the byte at the position, as an i32."""
    return c.sub(_byte(c), byte(c, "0"))


def _number_upto(c, out, n, fail):
    """Statements setting the i32 local `out` (bound already) to a number of 1 to `n` digits
    (`parse_number_with_upto_n_digits`); `fail(variant)` leaves with the `posix_number_error`."""
    i = c.fresh("i")
    label = c.fresh("digits")
    return [
        c.set(c.v(out), c.k32(0)),
        c.let(i, c.k64(0)),
        c.loop(
            label,
            c.if_(c.ge(c.v(i), c.k64(n)), c.brk(label)),
            c.if_(
                c.not_(_byte_is(c, _is_digit(c))),
                c.seq(c.if_(c.eq(c.v(i), c.k64(0)), fail("empty")), c.brk(label)),
            ),
            c.set(c.v(out), c.add(c.mul(c.v(out), c.k32(10)), _digit(c))),
            _bump(c),
            c.set(c.v(i), c.add(c.v(i), c.k64(1))),
        ),
    ]


def _number_exactly(c, out, n, fail):
    """Statements setting the i32 local `out` (bound already) to a number of exactly `n` digits
    (`parse_number_with_exactly_n_digits`)."""
    stmts = [c.set(c.v(out), c.k32(0))]
    for _ in range(n):
        stmts += [
            c.if_(_is_done(c), fail("expected_length")),
            c.if_(c.not_(_is_digit(c)(lambda: _byte(c))), fail("invalid_digit")),
            c.set(c.v(out), c.add(c.mul(c.v(out), c.k32(10)), _digit(c))),
            _bump(c),
        ]
    return stmts


def _field(c, out, digits, exactly, lo, hi, fail):
    """Statements setting the i32 local `out` (bound already) to an int field of `digits` digits (exactly, or up to)
    within `lo..=hi` (jiff-core's `parse_month`, `parse_minute`, ...); `fail(payload)` leaves with the
    `posix_field_error` payload."""
    parse = _number_exactly if exactly else _number_upto
    stmts = parse(c, out, digits, lambda v: fail(c.enum(FIELD_ERROR, "parse", c.enum(NUMBER_ERROR, v))))
    out_of_range = c.or_(c.lt(c.v(out), c.k32(lo)), c.gt(c.v(out), c.k32(hi)))
    return stmts + [c.if_(out_of_range, fail(c.enum(FIELD_ERROR, "range")))]


def _optional_sign(c, out, fail):
    """Statements setting the i32 local `out` (bound already) to the sign at the position, 1 without one
    (`parse_optional_sign(..).unwrap_or(1)`); `fail(variant)` leaves with the `posix_optional_sign_error`."""
    sign = lambda ch, value, variant: c.seq(  # noqa: E731
        _bump(c), c.if_(_is_done(c), fail(variant)), c.set(c.v(out), c.k32(value))
    )
    return [
        c.set(c.v(out), c.k32(1)),
        c.if_(
            c.not_(_is_done(c)),
            c.if_(
                _is(c, "-")(lambda: _byte(c)),
                sign("-", -1, "expected_digit_after_minus"),
                c.if_(_is(c, "+")(lambda: _byte(c)), sign("+", 1, "expected_digit_after_plus")),
            ),
        ),
    ]


def _hms(c, hour, fail, hour_digits, hour_max, hour_variant):
    """Statements parsing `h[:mm[:ss]]` into the i32 locals `hour`, `<hour>_m`, `<hour>_s` (bound here) and setting
    `hour` to the total seconds: the hour of up to `hour_digits` digits within `0..=hour_max`; `fail(variant,
    payload)` leaves with the error enum's variant (`OffsetError` and `TimeError` share the variant names)."""
    m, s = hour + "_m", hour + "_s"
    return [
        c.let(hour, c.k32(0)),
        *_field(c, hour, hour_digits, False, 0, hour_max, lambda builder: fail(hour_variant, builder)),
        c.let(m, c.k32(0)),
        c.let(s, c.k32(0)),
        c.if_(
            _byte_is(c, _is(c, ":")),
            c.seq(
                _bump(c),
                c.if_(_is_done(c), fail("incomplete_minutes")),
                *_field(c, m, 2, True, 0, 59, lambda builder: fail("minute", builder)),
                c.if_(
                    _byte_is(c, _is(c, ":")),
                    c.seq(
                        _bump(c),
                        c.if_(_is_done(c), fail("incomplete_seconds")),
                        *_field(c, s, 2, True, 0, 59, lambda builder: fail("second", builder)),
                    ),
                ),
            ),
        ),
        c.set(
            c.v(hour),
            c.add(c.add(c.mul(c.v(hour), c.k32(3600)), c.mul(c.v(m), c.k32(60))), c.v(s)),
        ),
    ]


def _parsed(c, struct_, name, value):
    return c.ret(c.new(struct_, **{name: value, "pos": _pos(c)}))


# --- abbreviations ---


def _abbreviation_fn(name, top):
    """The function `name` parsing an abbreviation (`parse_abbreviation`) at the position `pos` of `text`, failing
    with the error variant `top`."""

    @fn(name, [("text", TEXT), ("pos", "i64")], PARSED_TEXT, fallible=True, calls=PARSE_CALLS + ["text_sub"])
    def gen(c):
        def fail(kind, variant):
            enum_ = QUOTED_ERROR if kind == "quoted" else UNQUOTED_ERROR
            return c.fail(top, c.enum(ABBREVIATION_ERROR, kind, c.enum(enum_, variant)))

        def scan(kind, pred):
            """The loop over the abbreviation's bytes from `start`."""
            label = "scan_" + kind
            return c.loop(
                label,
                c.if_(c.not_(pred(lambda: _byte(c))), c.brk(label)),
                c.if_(
                    c.ge(c.sub(_pos(c), c.v("start")), c.k64(ABBREVIATION_MAX)),
                    fail(kind, "too_long"),
                ),
                _bump(c),
                c.if_(_is_done(c), c.brk(label)),
            )

        def short(kind):
            return c.if_(c.lt(c.sub(c.v("end"), c.v("start")), c.k64(3)), fail(kind, "too_short"))

        def abbrev():
            return c.call("text_sub", c.p("text"), c.v("start"), c.v("end"))

        quoted = c.seq(
            _bump(c),
            c.if_(_is_done(c), fail("quoted", "unexpected_end_after_opening")),
            c.let("start", _pos(c)),
            scan("quoted", _is_quoted_byte(c)),
            c.let("end", _pos(c)),
            c.if_(_is_done(c), fail("quoted", "unexpected_end")),
            c.if_(c.ne(_byte(c), byte(c, ">")), fail("quoted", "unexpected_last_byte")),
            _bump(c),
            short("quoted"),
            _parsed(c, PARSED_TEXT, "text", abbrev()),
        )
        return c.seq(
            *_start(c),
            c.if_(c.eq(_byte(c), byte(c, "<")), quoted),
            c.let("start", _pos(c)),
            scan("unquoted", _is_alpha(c)),
            c.let("end", _pos(c)),
            short("unquoted"),
            _parsed(c, PARSED_TEXT, "text", abbrev()),
        )


_abbreviation_fn("posix_parse_abbreviation_std", "posix_abbreviation_std")
_abbreviation_fn("posix_parse_abbreviation_dst", "posix_abbreviation_dst")


# --- offsets ---


def _offset_fn(name, top):
    """The function `name` parsing an offset (`parse_posix_offset`) at the position `pos` of `text` into its
    seconds, failing with the error variant `top`."""

    @fn(name, [("text", TEXT), ("pos", "i64")], PARSED_I32, fallible=True, calls=PARSE_CALLS)
    def gen(c):
        def fail(variant, payload=None):
            return c.fail(top, c.enum(OFFSET_ERROR, variant, payload))

        return c.seq(
            *_start(c),
            c.let("sign", c.k32(0)),
            *_optional_sign(c, "sign", lambda v: fail("optional_sign", c.enum(SIGN_ERROR, v))),
            *_hms(c, "secs", fail, 2, 24, "hour_posix"),
            # POSIX is backwards: `EST5` is `-05`
            c.if_(c.gt(c.v("sign"), c.k32(0)), c.set(c.v("secs"), c.neg(c.v("secs")))),
            _parsed(c, PARSED_I32, "value", c.v("secs")),
        )


_offset_fn("posix_parse_offset_std", "posix_offset_std")
_offset_fn("posix_parse_offset_dst", "posix_offset_dst")


# --- transition rules ---


def _date(c, fail):
    """A labeled block yielding the `posix_day` at the position (`parse_posix_date`); `fail(payload)` leaves with
    the `posix_date_error`."""
    label = "date"
    field = lambda out, digits, exactly, lo, hi, wrap: _field(c, out, digits, exactly, lo, hi, wrap)  # noqa: E731
    julian = lambda kind, lo: c.seq(  # noqa: E731
        c.let("n", c.k32(0)),
        *field("n", 3, False, lo, 365, lambda builder: fail(c.enum(DATE_ERROR, kind, builder))),
        c.yield_(
            label, c.enum(DAY, "julian_one" if kind == "julian_no_leap" else "julian_zero", c.wrap(c.v("n"), "i16"))
        ),
    )

    def wom(variant, payload=None):
        return fail(c.enum(DATE_ERROR, "weekday_of_month", c.enum(WEEKDAY_OF_MONTH_ERROR, variant, payload)))

    def dot(missing_dot, missing_next):
        return [
            c.if_(c.not_(_byte_is(c, _is(c, "."))), wom(missing_dot)),
            _bump(c),
            c.if_(_is_done(c), wom(missing_next)),
        ]

    sunday_zero = lambda: c.wrap(c.v("wd"), "i8")  # noqa: E731
    monday_one = lambda: c.if_(c.eq(sunday_zero(), c.k(0, "i8")), c.k(7, "i8"), sunday_zero())  # noqa: E731
    weekday_of_month = c.seq(
        _bump(c),
        c.if_(_is_done(c), fail(c.enum(DATE_ERROR, "expected_month_week_weekday"))),
        c.let("month", c.k32(0)),
        *field("month", 2, False, 1, 12, lambda builder: wom("month", builder)),
        *dot("expected_dot_after_month", "expected_week_after_month"),
        c.let("week", c.k32(0)),
        *field("week", 1, True, 1, 5, lambda builder: wom("week_of_month", builder)),
        *dot("expected_dot_after_week", "expected_day_of_week_after_week"),
        c.let("wd", c.k32(0)),
        *field("wd", 1, True, 0, 6, lambda builder: wom("weekday", builder)),
        c.let("mo", monday_one()),
        c.yield_(
            label,
            c.enum(
                DAY,
                "weekday_of_month",
                c.new(
                    WEEKDAY_OF_MONTH,
                    month=c.wrap(c.v("month"), "i8"),
                    week=c.wrap(c.v("week"), "i8"),
                    weekday=civil.weekday_of(c, lambda: c.v("mo")),
                ),
            ),
        ),
    )
    return c.block(
        label,
        c.if_(
            _is(c, "J")(lambda: _byte(c)),
            c.seq(
                _bump(c),
                c.if_(_is_done(c), fail(c.enum(DATE_ERROR, "expected_julian_no_leap"))),
                julian("julian_no_leap", 1),
            ),
        ),
        c.if_(_is_digit(c)(lambda: _byte(c)), julian("julian_leap", 0)),
        c.if_(_is(c, "M")(lambda: _byte(c)), weekday_of_month),
        fail(c.enum(DATE_ERROR, "unexpected_byte")),
    )


def _datetime_fn(name, side):
    """The function `name` parsing a transition's date and time (`parse_posix_datetime`) at the position `pos` of
    `text`, failing with `posix_rule` of the rule error `side` (`datetime_start`, `datetime_end`)."""

    @fn(name, [("text", TEXT), ("pos", "i64")], PARSED_DAY_TIME, fallible=True, calls=PARSE_CALLS)
    def gen(c):
        def fail(variant, payload=None):
            return c.fail("posix_rule", c.enum(RULE_ERROR, side, c.enum(DATETIME_ERROR, variant, payload)))

        def time_fail(variant, payload=None):
            return fail("time", c.enum(TIME_ERROR, variant, payload))

        time = c.seq(
            _bump(c),
            c.if_(_is_done(c), fail("expected_time")),
            c.let("sign", c.k32(0)),
            *_optional_sign(c, "sign", lambda v: time_fail("optional_sign", c.enum(SIGN_ERROR, v))),
            *_hms(c, "secs", time_fail, 3, 167, "hour_iana"),
            c.set(c.v("time"), c.mul(c.v("secs"), c.v("sign"))),
        )
        return c.seq(
            *_start(c),
            c.let("day", _date(c, lambda builder: fail("date", builder))),
            c.let("time", c.k32(TIME_DEFAULT)),
            c.if_(_byte_is(c, _is(c, "/")), time),
            _parsed(
                c,
                PARSED_DAY_TIME,
                "day_time",
                c.new(DAY_TIME, date=c.v("day"), time=c.new(TRANSITION_TIME, second=c.v("time"))),
            ),
        )


_datetime_fn("posix_parse_datetime_start", "datetime_start")
_datetime_fn("posix_parse_datetime_end", "datetime_end")


# --- time zones ---

PARTS = [
    "posix_parse_abbreviation_std",
    "posix_parse_abbreviation_dst",
    "posix_parse_offset_std",
    "posix_parse_offset_dst",
    "posix_parse_datetime_start",
    "posix_parse_datetime_end",
]


@fn("posix_tz_parse_prefix", [("text", TEXT)], TZ_PREFIX, fallible=True, calls=PARSE_CALLS + PARTS)
def posix_tz_parse_prefix(c):
    """jiff-core's `TimeZone::parse_prefix` (`parse_posix_time_zone`, `parse_posix_dst`, `parse_rule`): the time
    zone at the start of `text` and the length it takes."""

    def part(local, name):
        return [c.let(local, c.call(name, c.p("text"), _pos(c))), c.set(_pos(c), c.get(c.v(local), "pos"))]

    def tz(dst):
        return c.ret(
            c.new(
                TZ_PREFIX,
                tz=c.new(
                    TZ,
                    std_abbrev=c.get(c.v("std_abbrev"), "text"),
                    std_offset=c.new(OFFSET, seconds=c.get(c.v("std_offset"), "value")),
                    dst=dst,
                ),
                len=_pos(c),
            )
        )

    has_dst = _byte_is(c, lambda b: c.or_(_is_alpha(c)(b), _is(c, "<")(b)))
    dst_offset = c.seq(
        *part("dst_offset", "posix_parse_offset_dst"),
        c.set(c.v("dst_secs"), c.get(c.v("dst_offset"), "value")),
        c.if_(_is_done(c), c.fail("posix_found_dst_no_rule_with_offset")),
    )
    rule = c.new(RULE, start=c.get(c.v("start"), "day_time"), end=c.get(c.v("end"), "day_time"))
    dst = c.new(DST, abbrev=c.get(c.v("dst_abbrev"), "text"), offset=c.new(OFFSET, seconds=c.v("dst_secs")), rule=rule)
    return c.seq(
        c.let("pos", c.k64(0)),
        c.let("len", c.call("text_len", c.p("text"))),
        c.if_(_is_done(c), c.fail("posix_empty")),
        *part("std_abbrev", "posix_parse_abbreviation_std"),
        *part("std_offset", "posix_parse_offset_std"),
        c.if_(c.not_(has_dst), tz(c.none(option(DST)))),
        *part("dst_abbrev", "posix_parse_abbreviation_dst"),
        c.if_(_is_done(c), c.fail("posix_found_dst_no_rule")),
        # the default: an hour ahead of standard time (parsed offsets are at most 24:59:59, so it fits)
        c.let("dst_secs", c.add(c.get(c.v("std_offset"), "value"), c.k32(3600))),
        c.if_(c.ne(_byte(c), byte(c, ",")), dst_offset),
        c.if_(c.ne(_byte(c), byte(c, ",")), c.fail("posix_expected_comma_after_dst")),
        _bump(c),
        c.if_(_is_done(c), c.fail("posix_found_end_after_comma")),
        *part("start", "posix_parse_datetime_start"),
        c.if_(
            c.not_(_byte_is(c, _is(c, ","))),
            c.fail("posix_rule", c.enum(RULE_ERROR, "expected_end")),
        ),
        _bump(c),
        c.if_(_is_done(c), c.fail("posix_rule", c.enum(RULE_ERROR, "expected_end"))),
        *part("end", "posix_parse_datetime_end"),
        tz(c.some(option(DST), dst)),
    )


@fn("posix_tz_parse", [("text", TEXT)], TZ, fallible=True, calls=["text_len", "posix_tz_parse_prefix"])
def posix_tz_parse(c):
    """jiff-core's `TimeZone::parse` (jiff's `TimeZone::posix`): the whole of `text` is one time zone."""
    return c.seq(
        c.let("prefix", c.call("posix_tz_parse_prefix", c.p("text"))),
        c.if_(
            c.ne(c.get(c.v("prefix"), "len"), c.call("text_len", c.p("text"))),
            c.fail("posix_found_remaining"),
        ),
        c.ret(c.get(c.v("prefix"), "tz")),
    )


# --- the printer (jiff's `print_posix_time_zone`) ---


def _print(c, name, *args):
    """The statement calling the printer `name` with `args` and the sink `w`."""
    return c.seq(c.call(name, *args, c.p("w")), c.seq())


@fn(
    "posix_print_abbreviation",
    [("abbrev", TEXT), ("w", SINK)],
    "i64",
    calls=["text_len", "text_byte", "text_print", "sink_push", "sink_len"],
)
def posix_print_abbreviation(c):
    """An abbreviation, quoted (`<...>`) when it holds a `+` or a `-`."""
    b = lambda: c.call("text_byte", c.p("abbrev"), c.v("i"))  # noqa: E731
    return c.seq(
        c.let("n", c.call("text_len", c.p("abbrev"))),
        c.let("quote", c.k(False, "bool")),
        c.let("i", c.k64(0)),
        c.loop(
            "bytes",
            c.if_(c.ge(c.v("i"), c.v("n")), c.brk("bytes")),
            c.if_(c.or_(_is(c, "+")(b), _is(c, "-")(b)), c.set(c.v("quote"), c.k(True, "bool"))),
            c.set(c.v("i"), c.add(c.v("i"), c.k64(1))),
        ),
        c.if_(c.v("quote"), push(c, "w", "<")),
        _print(c, "text_print", c.p("abbrev")),
        c.if_(c.v("quote"), push(c, "w", ">")),
        done(c, "w"),
    )


@fn("posix_print_seconds", [("second", "i32"), ("w", SINK)], "i64", calls=["text_print_int", "sink_push", "sink_len"])
def posix_print_seconds(c):
    """`print_posix_time_offset_seconds`: the magnitude of `second` as `h[:mm[:ss]]`."""
    a = lambda: c.v("a")  # noqa: E731
    return c.seq(
        c.let("a", c.wrap(c.p("second"), "i64")),
        c.if_(c.lt(a(), c.k64(0)), c.set(a(), c.neg(a()))),
        c.let("m", c.rem(c.div(a(), c.k64(60)), c.k64(60))),
        c.let("s", c.rem(a(), c.k64(60))),
        _print(c, "text_print_int", c.div(a(), c.k64(3600)), c.k(1, "i8")),
        c.if_(
            c.or_(c.ne(c.v("m"), c.k64(0)), c.ne(c.v("s"), c.k64(0))),
            c.seq(
                push(c, "w", ":"),
                _print(c, "text_print_int", c.v("m"), c.k(2, "i8")),
                c.if_(
                    c.ne(c.v("s"), c.k64(0)),
                    c.seq(push(c, "w", ":"), _print(c, "text_print_int", c.v("s"), c.k(2, "i8"))),
                ),
            ),
        ),
        done(c, "w"),
    )


@fn(
    "posix_print_day_time",
    [("day_time", DAY_TIME), ("w", SINK)],
    "i64",
    calls=["text_print_int", "posix_print_seconds", "weekday_to_sunday_zero", "sink_push", "sink_len"],
)
def posix_print_day_time(c):
    """`print_posix_day_time`: the day, then the time unless it is the default (`/` and the time, `-` first when
    it is negative)."""
    day = lambda: c.get(c.p("day_time"), "date")  # noqa: E731
    second = lambda: c.get(c.p("day_time"), "time", "second")  # noqa: E731
    int1 = lambda n: _print(c, "text_print_int", c.wrap(n, "i64"), c.k(1, "i8"))  # noqa: E731
    w = lambda f: c.get(c.v("d"), f)  # noqa: E731
    return c.seq(
        c.match(
            day(),
            [
                ("julian_one", c.seq(push(c, "w", "J"), int1(c.v("d")))),
                ("julian_zero", int1(c.v("d"))),
                (
                    "weekday_of_month",
                    c.seq(
                        push(c, "w", "M"),
                        int1(w("month")),
                        push(c, "w", "."),
                        int1(w("week")),
                        push(c, "w", "."),
                        int1(c.call("weekday_to_sunday_zero", w("weekday"))),
                    ),
                ),
            ],
            bind="d",
        ),
        c.if_(
            c.ne(second(), c.k32(TIME_DEFAULT)),
            c.seq(
                push(c, "w", "/"),
                c.if_(c.lt(second(), c.k32(0)), push(c, "w", "-")),
                _print(c, "posix_print_seconds", second()),
            ),
        ),
        done(c, "w"),
    )


def _print_offset(c, offset):
    """Statements printing the offset `offset()` (POSIX's backwards sign: `-` when it is positive)."""
    return [
        c.if_(c.gt(c.get(offset(), "seconds"), c.k32(0)), push(c, "w", "-")),
        _print(c, "posix_print_seconds", c.get(offset(), "seconds")),
    ]


@fn(
    "posix_tz_to_string",
    [("tz", TZ), ("w", SINK)],
    "i64",
    calls=["posix_print_abbreviation", "posix_print_seconds", "posix_print_day_time", "sink_push", "sink_len"],
)
def posix_tz_to_string(c):
    """jiff's `Display` of a POSIX time zone (`print_posix_time_zone`): the DST offset only when it isn't the
    default (an hour ahead of standard time, when that is an offset)."""
    std = lambda: c.get(c.p("tz"), "std_offset", "seconds")  # noqa: E731
    d = lambda *f: c.get(c.v("d"), *f)  # noqa: E731
    default = c.and_(
        c.le(c.add(std(), c.k32(3600)), c.k32(OFFSET_TOTAL_SECONDS_MAX)),
        c.eq(d("offset", "seconds"), c.add(std(), c.k32(3600))),
    )
    dst = c.seq(
        _print(c, "posix_print_abbreviation", d("abbrev")),
        c.if_(c.not_(default), c.seq(*_print_offset(c, lambda: d("offset")))),
        push(c, "w", ","),
        _print(c, "posix_print_day_time", d("rule", "start")),
        push(c, "w", ","),
        _print(c, "posix_print_day_time", d("rule", "end")),
    )
    return c.seq(
        _print(c, "posix_print_abbreviation", c.get(c.p("tz"), "std_abbrev")),
        *_print_offset(c, lambda: c.get(c.p("tz"), "std_offset")),
        c.match(c.get(c.p("tz"), "dst"), [("some", dst), ("none", c.seq())], bind="d"),
        done(c, "w"),
    )


# --- evaluation (jiff-core's `TimeZone::to_offset`, `to_offset_info`, `to_ambiguous_timestamp`, transitions) ---

DST_KIND = enum("dst", "no", "yes")
OFFSET_INFO = struct("time_zone_offset_info", ("offset", OFFSET), ("abbreviation", TEXT), ("dst", DST_KIND))
TRANSITION = struct(
    "time_zone_transition", ("timestamp", TS), ("offset", OFFSET), ("abbreviation", TEXT), ("dst", DST_KIND)
)
AMBIGUOUS_PAIR = struct("ambiguous_offset_pair", ("before", OFFSET), ("after", OFFSET))
AMBIGUOUS = enum("ambiguous_offset", ("unambiguous", OFFSET), ("gap", AMBIGUOUS_PAIR), ("fold", AMBIGUOUS_PAIR))
# jiff-core's `DstInfo`: the DST range of a year (start inclusive, end exclusive; start may be after end)
DST_INFO = struct("posix_dst_info", ("start", DATETIME), ("end", DATETIME))
O_DATE, O_DATETIME, O_TS, O_TRANSITION = option(DATE), option(DATETIME), option(TS), option(TRANSITION)


def _civil_date(c, year, month, day):
    return c.new(DATE, year=year, month=c.k(month, "i8"), day=c.k(day, "i8"))


def _civil_time(c, h, m, s, ns):
    return c.new(TIME, hour=c.k(h, "i8"), minute=c.k(m, "i8"), second=c.k(s, "i8"), subsec_nanosecond=c.k32(ns))


def _year_min(c, year):
    """The first datetime of the year `year()`."""
    return c.new(DATETIME, date=_civil_date(c, year(), 1, 1), time=_civil_time(c, 0, 0, 0, 0))


def _year_max(c, year):
    """The last datetime of the year `year()`."""
    return c.new(DATETIME, date=_civil_date(c, year(), 12, 31), time=_civil_time(c, 23, 59, 59, 999_999_999))


def _div_euclid(c, name, days, m):
    """Statements binding the i64 locals `days` and `name` (which holds an i64) to `name`'s `div_euclid(m)` and
    `rem_euclid(m)`."""
    return [
        c.let(days, c.div(c.v(name), c.k64(m))),
        c.set(c.v(name), c.rem(c.v(name), c.k64(m))),
        c.if_(
            c.lt(c.v(name), c.k64(0)),
            c.seq(c.set(c.v(name), c.add(c.v(name), c.k64(m))), c.set(c.v(days), c.sub(c.v(days), c.k64(1)))),
        ),
    ]


def _epoch(c, date):
    return c.wrap(c.call("date_to_unix_epoch_day", date), "i64")


def _from_epoch(c, day):
    return c.call("date_from_unix_epoch_day", c.wrap(day, "i32"))


def _outside_dates(c, day):
    """A bool: the epoch day `day()` (an i64) lies outside the dates (`Date::MIN..=Date::MAX`, the Unix epoch days)."""
    return c.not_(c.in_bounds(day, "unix_epoch_days"))


@fn("posix_datetime_lt", [("a", DATETIME), ("b", DATETIME)], "bool")
def posix_datetime_lt(c):
    """`a < b` (datetimes order by their date, then their time)."""
    stmts = []
    for part, field in [("date", "year"), ("date", "month"), ("date", "day")] + [
        ("time", f) for f in ["hour", "minute", "second", "subsec_nanosecond"]
    ]:
        a, b = (lambda: c.get(c.p("a"), part, field)), (lambda: c.get(c.p("b"), part, field))
        stmts += [c.if_(c.lt(a(), b()), c.ret(c.k(True, "bool"))), c.if_(c.gt(a(), b()), c.ret(c.k(False, "bool")))]
    return c.seq(*stmts, c.ret(c.k(False, "bool")))


@fn(
    "posix_datetime_checked_add_seconds",
    [("dt", DATETIME), ("seconds", "i32")],
    O_DATETIME,
    calls=["ts_time_to_second", "ts_time_from_second", "date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def posix_datetime_checked_add_seconds(c):
    """jiff-core's `DateTime::checked_add_seconds`, its error as none: the date leaves the dates."""
    dt = lambda *f: c.get(c.p("dt"), *f)  # noqa: E731
    t = lambda f: c.get(c.v("t"), f)  # noqa: E731
    return c.seq(
        c.let("s", c.add(c.wrap(c.call("ts_time_to_second", dt("time")), "i64"), c.wrap(c.p("seconds"), "i64"))),
        *_div_euclid(c, "s", "days", 86400),
        c.let("day", c.add(_epoch(c, dt("date")), c.v("days"))),
        c.if_(_outside_dates(c, lambda: c.v("day")), c.ret(c.none(O_DATETIME))),
        c.let("t", c.call("ts_time_from_second", c.wrap(c.v("s"), "i32"))),
        c.ret(
            c.some(
                O_DATETIME,
                c.new(
                    DATETIME,
                    date=_from_epoch(c, c.v("day")),
                    time=c.new(
                        TIME,
                        hour=t("hour"),
                        minute=t("minute"),
                        second=t("second"),
                        subsec_nanosecond=dt("time", "subsec_nanosecond"),
                    ),
                ),
            )
        ),
    )


@fn(
    "posix_datetime_saturating_add_seconds",
    [("dt", DATETIME), ("seconds", "i32")],
    DATETIME,
    calls=["posix_datetime_checked_add_seconds"],
)
def posix_datetime_saturating_add_seconds(c):
    """jiff-core's `DateTime::saturating_add_seconds`: `DateTime::MIN` or `MAX` when the sum leaves the dates."""
    year = lambda y: lambda: c.k(y, "i16")  # noqa: E731
    saturated = c.if_(c.lt(c.p("seconds"), c.k32(0)), _year_min(c, year(-9999)), _year_max(c, year(9999)))
    return c.ret(
        c.match(
            c.call("posix_datetime_checked_add_seconds", c.p("dt"), c.p("seconds")),
            [("some", c.v("sum")), ("none", saturated)],
            bind="sum",
        )
    )


@fn(
    "posix_datetime_to_timestamp_utc",
    [("dt", DATETIME)],
    O_TS,
    calls=["date_to_unix_epoch_day", "ts_time_to_second"],
)
def posix_datetime_to_timestamp_utc(c):
    """jiff-core's `DateTime::to_timestamp(Offset::UTC)`, its error as none (outside the timestamps)."""
    dt = lambda *f: c.get(c.p("dt"), *f)  # noqa: E731
    sec, nano = (lambda: c.v("sec")), (lambda: c.v("nano"))
    return c.seq(
        c.let(
            "sec",
            c.add(
                c.mul(_epoch(c, dt("date")), c.k64(86400)),
                c.wrap(c.call("ts_time_to_second", dt("time")), "i64"),
            ),
        ),
        c.let("nano", dt("time", "subsec_nanosecond")),
        c.if_(
            c.and_(c.lt(sec(), c.k64(0)), c.ne(nano(), c.k32(0))),
            c.seq(c.set(sec(), c.add(sec(), c.k64(1))), c.set(nano(), c.sub(nano(), c.k32(1_000_000_000)))),
        ),
        c.if_(c.not_(c.in_bounds(sec, "unix_epoch_seconds")), c.ret(c.none(O_TS))),
        c.ret(c.some(O_TS, c.new(TS, second=sec(), nanosecond=nano()))),
    )


@fn(
    "posix_day_to_date",
    [("day", DAY), ("year", "i16")],
    O_DATE,
    calls=[
        "date_to_unix_epoch_day",
        "date_from_unix_epoch_day",
        "is_leap_year",
        "days_in_year",
        "days_in_month",
        "unix_epoch_day_weekday",
        "weekday_to_monday_zero",
    ],
)
def posix_day_to_date(c):
    """jiff-core's `Day::to_date`: none for a zero-based Julian day 365 of a year without one."""
    year = lambda: c.p("year")  # noqa: E731
    n = lambda: c.wrap(c.v("n"), "i64")  # noqa: E731
    w = lambda f: c.get(c.v("n"), f)  # noqa: E731
    mz = lambda wd: c.wrap(c.call("weekday_to_monday_zero", wd), "i64")  # noqa: E731

    def mod7(x):
        return c.rem(c.add(c.rem(x, c.k64(7)), c.k64(7)), c.k64(7))

    first = lambda: _epoch(c, c.new(DATE, year=year(), month=w("month"), day=c.k(1, "i8")))  # noqa: E731
    first_wd = lambda: mz(c.call("unix_epoch_day_weekday", c.wrap(first(), "i32")))  # noqa: E731
    last = lambda: c.sub(c.add(first(), c.wrap(c.call("days_in_month", year(), w("month")), "i64")), c.k64(1))  # noqa
    last_wd = lambda: mz(c.call("unix_epoch_day_weekday", c.wrap(last(), "i32")))  # noqa: E731
    # the last weekday of the month (week 5), else the `week`th
    last_of = c.sub(last(), mod7(c.sub(last_wd(), mz(w("weekday")))))
    nth = c.add(
        c.add(first(), mod7(c.sub(mz(w("weekday")), first_wd()))),
        c.mul(c.sub(c.wrap(w("week"), "i64"), c.k64(1)), c.k64(7)),
    )
    leap_skip = c.if_(c.and_(c.call("is_leap_year", year()), c.ge(n(), c.k64(60))), c.k64(0), c.k64(-1))
    return c.seq(
        c.let("jan1", _epoch(c, _civil_date(c, year(), 1, 1))),
        c.ret(
            c.match(
                c.p("day"),
                [
                    ("julian_one", c.some(O_DATE, _from_epoch(c, c.add(c.add(c.v("jan1"), n()), leap_skip)))),
                    (
                        "julian_zero",
                        c.if_(
                            c.ge(n(), c.wrap(c.call("days_in_year", year()), "i64")),
                            c.none(O_DATE),
                            c.some(O_DATE, _from_epoch(c, c.add(c.v("jan1"), n()))),
                        ),
                    ),
                    (
                        "weekday_of_month",
                        c.some(O_DATE, _from_epoch(c, c.if_(c.eq(w("week"), c.k(5, "i8")), last_of, nth))),
                    ),
                ],
                bind="n",
            )
        ),
    )


@fn(
    "posix_day_time_to_datetime",
    [("day_time", DAY_TIME), ("year", "i16"), ("offset", "i32")],
    DATETIME,
    calls=["posix_day_to_date", "date_to_unix_epoch_day", "date_from_unix_epoch_day", "ts_time_from_second"],
)
def posix_day_time_to_datetime(c):
    """jiff-core's `DayTime::to_datetime`: the transition in the year `year` with the offset `offset` (its seconds)
    subtracted, kept within the year (its first or last datetime)."""
    year = lambda: c.p("year")  # noqa: E731
    d = lambda: c.v("d")  # noqa: E731
    on_date = c.seq(
        c.let("s", c.sub(c.wrap(c.get(c.p("day_time"), "time", "second"), "i64"), c.wrap(c.p("offset"), "i64"))),
        c.let("negative", c.lt(c.v("s"), c.k64(0))),
        *_div_euclid(c, "s", "days", 86400),
        c.let("day", c.add(_epoch(c, d()), c.v("days"))),
        c.if_(
            _outside_dates(c, lambda: c.v("day")),
            c.ret(c.if_(c.v("negative"), _year_min(c, year), _year_max(c, year))),
        ),
        c.let("date", _from_epoch(c, c.v("day"))),
        c.if_(c.lt(c.get(c.v("date"), "year"), year()), c.ret(_year_min(c, year))),
        c.if_(c.gt(c.get(c.v("date"), "year"), year()), c.ret(_year_max(c, year))),
        c.ret(c.new(DATETIME, date=c.v("date"), time=c.call("ts_time_from_second", c.wrap(c.v("s"), "i32")))),
    )
    return c.seq(
        c.match(
            c.call("posix_day_to_date", c.get(c.p("day_time"), "date"), year()),
            [("some", on_date), ("none", c.ret(_year_max(c, year)))],
            bind="d",
        ),
    )


def _lt(c, a, b):
    return c.call("posix_datetime_lt", a, b)


@fn(
    "posix_dst_info_utc",
    [("dst", DST), ("std_offset", OFFSET), ("year", "i16")],
    DST_INFO,
    calls=["posix_day_time_to_datetime", "posix_datetime_saturating_add_seconds"],
)
def posix_dst_info_utc(c):
    """jiff-core's `TimeZone::dst_info_utc`: the year's DST range in UTC (starting from standard time, ending from
    DST), DST all year when it starts on January 1 at midnight and standard time can't occur before the year ends."""
    std = lambda: c.get(c.p("std_offset"), "seconds")  # noqa: E731
    rule = lambda f: c.get(c.p("dst"), "rule", f)  # noqa: E731
    start = lambda *f: c.get(c.v("start"), *f)  # noqa: E731
    midnight = c.and_(
        c.and_(c.eq(start("time", "hour"), c.k(0, "i8")), c.eq(start("time", "minute"), c.k(0, "i8"))),
        c.and_(c.eq(start("time", "second"), c.k(0, "i8")), c.eq(start("time", "subsec_nanosecond"), c.k32(0))),
    )
    jan1 = c.and_(c.eq(start("date", "month"), c.k(1, "i8")), c.eq(start("date", "day"), c.k(1, "i8")))
    return c.seq(
        c.let("start", c.call("posix_day_time_to_datetime", rule("start"), c.p("year"), std())),
        c.let(
            "end",
            c.call("posix_day_time_to_datetime", rule("end"), c.p("year"), c.get(c.p("dst"), "offset", "seconds")),
        ),
        # the end reread with the standard offset
        c.let("end_std", c.call("posix_datetime_saturating_add_seconds", c.v("end"), std())),
        c.if_(
            c.and_(c.and_(jan1, midnight), c.ne(c.p("year"), c.get(c.v("end_std"), "date", "year"))),
            c.ret(c.new(DST_INFO, start=c.v("start"), end=_year_max(c, lambda: c.p("year")))),
        ),
        c.ret(c.new(DST_INFO, start=c.v("start"), end=c.v("end"))),
    )


@fn("posix_dst_info_wall", [("dst", DST), ("year", "i16")], DST_INFO, calls=["posix_day_time_to_datetime"])
def posix_dst_info_wall(c):
    """jiff-core's `TimeZone::dst_info_wall`: the year's DST range in wall clock time."""
    rule = lambda f: c.get(c.p("dst"), "rule", f)  # noqa: E731
    at = lambda f: c.call("posix_day_time_to_datetime", rule(f), c.p("year"), c.k32(0))  # noqa: E731
    return c.ret(c.new(DST_INFO, start=at("start"), end=at("end")))


@fn("posix_dst_info_in_dst", [("info", DST_INFO), ("dt", DATETIME)], "bool", calls=["posix_datetime_lt"])
def posix_dst_info_in_dst(c):
    """jiff-core's `DstInfo::in_dst`."""
    s, builder, dt = (lambda: c.get(c.p("info"), "start")), (lambda: c.get(c.p("info"), "end")), (lambda: c.p("dt"))
    return c.ret(
        c.if_(
            c.not_(_lt(c, builder(), s())),
            c.and_(c.not_(_lt(c, dt(), s())), _lt(c, dt(), builder())),
            c.not_(c.and_(c.not_(_lt(c, dt(), builder())), _lt(c, dt(), s()))),
        )
    )


@fn("posix_dst_info_ordered", [("info", DST_INFO)], DST_INFO, calls=["posix_datetime_lt"])
def posix_dst_info_ordered(c):
    """jiff-core's `DstInfo::ordered`: the range's earlier datetime as `start`, its later as `end`."""
    s, builder = (lambda: c.get(c.p("info"), "start")), (lambda: c.get(c.p("info"), "end"))
    return c.ret(
        c.if_(
            c.not_(_lt(c, builder(), s())),
            c.new(DST_INFO, start=s(), end=builder()),
            c.new(DST_INFO, start=builder(), end=s()),
        )
    )


def _std(c):
    return c.get(c.p("tz"), "std_offset")


def _utc(c):
    return c.new(OFFSET, seconds=c.k32(0))


def _utc_info(c):
    """Statements binding `dt` (the parameter `timestamp` in UTC) and `info` (the DST range of its year, of the DST
    `d` bound by a match)."""
    return [
        c.let("dt", c.call("timestamp_to_datetime", c.p("timestamp"), _utc(c))),
        c.let("info", c.call("posix_dst_info_utc", c.v("d"), _std(c), c.get(c.v("dt"), "date", "year"))),
    ]


def _in_dst_utc(c):
    """`_utc_info`, then `in_dst`: the DST is in effect at the timestamp."""
    return _utc_info(c) + [c.let("in_dst", c.call("posix_dst_info_in_dst", c.v("info"), c.v("dt")))]


UTC_CALLS = ["timestamp_to_datetime", "posix_dst_info_utc", "posix_dst_info_in_dst"]


def _by_dst(c, dst_value, std_value):
    """Returns `dst_value()` when DST is in effect at the parameter `timestamp`, else `std_value()`."""
    dst = c.seq(*_in_dst_utc(c), c.ret(c.if_(c.v("in_dst"), dst_value(), std_value())))
    return c.match(c.get(c.p("tz"), "dst"), [("some", dst), ("none", c.ret(std_value()))], bind="d")


@fn("posix_tz_to_offset", [("tz", TZ), ("timestamp", TS)], OFFSET, calls=UTC_CALLS)
def posix_tz_to_offset(c):
    """jiff-core's `TimeZone::to_offset`."""
    return _by_dst(c, lambda: c.get(c.v("d"), "offset"), lambda: _std(c))


def _info(c, kind, offset, abbreviation, struct_=OFFSET_INFO, **fields):
    return c.new(struct_, offset=offset, abbreviation=abbreviation, dst=c.enum(DST_KIND, kind), **fields)


def _std_info(c, struct_=OFFSET_INFO, **fields):
    return _info(c, "no", _std(c), c.get(c.p("tz"), "std_abbrev"), struct_, **fields)


def _dst_info(c, struct_=OFFSET_INFO, **fields):
    return _info(c, "yes", c.get(c.v("d"), "offset"), c.get(c.v("d"), "abbrev"), struct_, **fields)


@fn("posix_tz_to_offset_info", [("tz", TZ), ("timestamp", TS)], OFFSET_INFO, calls=UTC_CALLS)
def posix_tz_to_offset_info(c):
    """jiff-core's `TimeZone::to_offset_info` (jiff's `TimeZoneOffsetInfo`)."""
    return _by_dst(c, lambda: _dst_info(c), lambda: _std_info(c))


@fn(
    "posix_tz_to_ambiguous_offset",
    [("tz", TZ), ("datetime", DATETIME)],
    AMBIGUOUS,
    calls=[
        "posix_dst_info_wall",
        "posix_dst_info_in_dst",
        "posix_datetime_saturating_add_seconds",
        "posix_datetime_lt",
    ],
)
def posix_tz_to_ambiguous_offset(c):
    """jiff-core's `TimeZone::to_ambiguous_timestamp(..).offset()` (jiff's `AmbiguousOffset` of a civil datetime):
    a positive DST difference makes a gap at DST's start and a fold at its end, a negative one the reverse."""
    dt = lambda: c.p("datetime")  # noqa: E731
    std = lambda: _std(c)  # noqa: E731
    dst = lambda: c.get(c.v("d"), "offset")  # noqa: E731
    info = lambda f: c.get(c.v("info"), f)  # noqa: E731
    sat = lambda at, secs: c.call("posix_datetime_saturating_add_seconds", at, secs)  # noqa: E731
    diff = lambda: c.v("diff")  # noqa: E731

    def within(lo, hi):
        """`lo() <= datetime < hi()`."""
        return c.and_(c.not_(_lt(c, dt(), lo())), _lt(c, dt(), hi()))

    def unambiguous(offset):
        return c.ret(c.enum(AMBIGUOUS, "unambiguous", offset))

    def pair(kind, before, after):
        return c.ret(c.enum(AMBIGUOUS, kind, c.new(AMBIGUOUS_PAIR, before=before, after=after)))

    behind = c.seq(
        c.if_(c.v("in_dst"), unambiguous(dst())),
        c.let("fold_start", sat(info("start"), diff())),
        c.let("gap_end", sat(info("end"), c.neg(diff()))),
        c.if_(within(lambda: c.v("fold_start"), lambda: info("start")), pair("fold", std(), dst())),
        c.if_(within(lambda: info("end"), lambda: c.v("gap_end")), pair("gap", dst(), std())),
        unambiguous(std()),
    )
    ahead = c.seq(
        c.if_(c.not_(c.v("in_dst")), unambiguous(std())),
        c.let("gap_end", sat(info("start"), diff())),
        c.let("fold_start", sat(info("end"), c.neg(diff()))),
        c.if_(within(lambda: info("start"), lambda: c.v("gap_end")), pair("gap", std(), dst())),
        c.if_(within(lambda: c.v("fold_start"), lambda: info("end")), pair("fold", dst(), std())),
        unambiguous(dst()),
    )
    some = c.seq(
        c.let("info", c.call("posix_dst_info_wall", c.v("d"), c.get(dt(), "date", "year"))),
        c.let("diff", c.sub(c.get(dst(), "seconds"), c.get(std(), "seconds"))),
        c.if_(c.eq(diff(), c.k32(0)), unambiguous(std())),
        c.let("in_dst", c.call("posix_dst_info_in_dst", c.v("info"), dt())),
        c.if_(c.lt(diff(), c.k32(0)), behind),
        ahead,
    )
    return c.match(c.get(c.p("tz"), "dst"), [("some", some), ("none", unambiguous(std()))], bind="d")


TRANSITION_CALLS = UTC_CALLS + ["posix_dst_info_ordered", "posix_datetime_lt", "posix_datetime_to_timestamp_utc"]


def _transition(c, at, info):
    """Returns the transition at the UTC datetime `at()` with the DST range `info()` (none outside the
    timestamps)."""
    at_dt = c.call("timestamp_to_datetime", c.v("ts"), _utc(c))
    in_dst = c.call("posix_dst_info_in_dst", info(), at_dt)
    found = c.some(
        O_TRANSITION,
        c.if_(in_dst, _dst_info(c, TRANSITION, timestamp=c.v("ts")), _std_info(c, TRANSITION, timestamp=c.v("ts"))),
    )
    return c.ret(
        c.match(
            c.call("posix_datetime_to_timestamp_utc", at()),
            [("some", found), ("none", c.none(O_TRANSITION))],
            bind="ts",
        )
    )


def _transition_fn(name, before):
    """jiff-core's `TimeZone::previous_transition` (`before`) or `next_transition`: the transition nearest the
    timestamp on that side of it, looked for in its year (UTC) and then the year before (after)."""

    @fn(name, [("tz", TZ), ("timestamp", TS)], O_TRANSITION, calls=TRANSITION_CALLS)
    def gen(c):
        dt = lambda: c.v("dt")  # noqa: E731
        o = lambda f: c.get(c.v("o"), f)  # noqa: E731
        year = lambda: c.get(dt(), "date", "year")  # noqa: E731
        if before:
            # previous: the later if before the timestamp, else the earlier if before it, else last year's later
            other = c.not_(_lt(c, o("start"), dt()))
            edge, step, near, far, other_edge = -9999, -1, "end", "start", "end"
            first = _lt(c, o(near), dt())
            second = _lt(c, o(far), dt())
        else:
            # next: the earlier if after the timestamp, else the later if after it, else next year's earlier
            other = c.not_(_lt(c, dt(), o("end")))
            edge, step, near, far, other_edge = 9999, 1, "start", "end", "start"
            first = _lt(c, dt(), o(near))
            second = _lt(c, dt(), o(far))
        other_info = c.call("posix_dst_info_utc", c.v("d"), _std(c), c.add(year(), c.k(step, "i16")))
        at = c.if_(
            first, o(near), c.if_(second, o(far), c.get(c.call("posix_dst_info_ordered", c.v("info2")), other_edge))
        )
        some = c.seq(
            *_utc_info(c),
            c.let("o", c.call("posix_dst_info_ordered", c.v("info"))),
            c.let("other", other),
            c.if_(c.and_(c.v("other"), c.eq(year(), c.k(edge, "i16"))), c.ret(c.none(O_TRANSITION))),
            c.let("info2", c.if_(c.v("other"), other_info, c.v("info"))),
            c.let("at", at),
            _transition(c, lambda: c.v("at"), lambda: c.v("info2")),
        )
        return c.match(c.get(c.p("tz"), "dst"), [("some", some), ("none", c.ret(c.none(O_TRANSITION)))], bind="d")


_transition_fn("posix_tz_previous_transition", True)
_transition_fn("posix_tz_next_transition", False)


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def _ascii_alpha(ch):
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z")


def tz_of(s):
    """The `posix_tz` JSON value of the valid POSIX TZ string `s` (a parser for writing cases: the oracle checks
    jiff-core parses `s` to the same time zone, `ptz`)."""
    pos = [0]

    def peek():
        return s[pos[0]] if pos[0] < len(s) else None

    def take(n=1):
        out = s[pos[0] : pos[0] + n]
        pos[0] += n
        return out

    def abbrev():
        if peek() == "<":
            end = s.index(">", pos[0])
            out = s[pos[0] + 1 : end]
            pos[0] = end + 1
            return out
        start = pos[0]
        while peek() is not None and _ascii_alpha(peek()):
            take()
        return s[start : pos[0]]

    def number():
        start = pos[0]
        while peek() is not None and peek().isdigit():
            take()
        return int(s[start : pos[0]])

    def hms():
        sign = 1
        if peek() in ("+", "-"):
            sign = -1 if take() == "-" else 1
        secs = number() * 3600
        if peek() == ":":
            take()
            secs += int(take(2)) * 60
            if peek() == ":":
                take()
                secs += int(take(2))
        return sign * secs

    def day_time():
        if peek() == "J":
            take()
            date = {"julian_one": number()}
        elif peek() == "M":
            take()
            month = number()
            assert take() == "."
            week = int(take())
            assert take() == "."
            wd = int(take())
            date = {"weekday_of_month": {"month": month, "week": week, "weekday": WEEKDAYS[(wd + 6) % 7]}}
        else:
            date = {"julian_zero": number()}
        second = TIME_DEFAULT
        if peek() == "/":
            take()
            second = hms()
        return {"date": date, "time": {"second": second}}

    std_abbrev = abbrev()
    std_offset = -hms()
    out = {"std_abbrev": std_abbrev, "std_offset": {"seconds": std_offset}, "dst": {"none": None}}
    if peek() is not None:
        dst_abbrev = abbrev()
        offset = std_offset + 3600
        if peek() != ",":
            offset = -hms()
        assert take() == ","
        start = day_time()
        assert take() == ","
        end = day_time()
        rule = {"start": start, "end": end}
        out["dst"] = {"some": {"abbrev": dst_abbrev, "offset": {"seconds": offset}, "rule": rule}}
    assert pos[0] == len(s), s
    return out


VALID = [
    "EST5",
    "UTC0",
    "EST+5",
    "EST-5",
    "ABC24",
    "ABC-24",
    "ABC-24:59:59",
    "ABC+24:59:59",
    "ABC5:30",
    "ABC-5:30:15",
    "ABC00:00:01",
    "<+0330>-3:30",
    "<-03>3",
    "<UTC>0",
    "abc5",
    "EST5EDT,M3.2.0,M11.1.0",
    "EST5EDT4,M3.2.0,M11.1.0",
    "EST5EDT,M3.2.0/2,M11.1.0/2:00:00",
    "WART4WARST,J1/-3,J365/20",
    "WART4WARST,J1/-4,J365/21",
    "XXX-2<+01>-1,0/0,J365/23",
    "EST24EDT,J1,J365",
    "EST-24EDT,J1,J365",
    "EST5EDT,J1,J365/5:12:34",
    "EST+5EDT,M3.2.0/2,M11.1.0/2",
    "EST+5EDT,M1.1.1,M12.5.2",
    "EST5EDT,0/0,J365/25",
    "XXX3EDT4,0/0,J365/23",
    "XXX3EDT4,0/0,365",
    "XXX3EDT4,J1/-167:59:59,J365/167:59:59",
    "EST+5EDT,J60,J365",
    "EST+5EDT,59,365",
    "EST5EDT,J1/23:59:59,J365/24:00:00",
    "EST5EDT,J1/-1,J365/167:00:00",
    "EST5EDT,M3.2.0/+2,M11.1.0/-0",
    "IST-1GMT0,M10.5.0,M3.5.0/1",
    "AEST-10AEDT,M10.1.0,M4.1.0/3",
    "NZST-12NZDT,M9.5.0,M4.1.0/3",
    "<-04>4<-03>,M9.1.6/24,M4.1.6/24",
    "CET-1CEST,M3.5.0,M10.5.0/3",
    "ABC5DEF6:30:01,M12.5.6/-12:30:45,M1.1.0/7",
    "ABC5DEF,M3.2.0/012,M11.1.0/002:03",
    "ABC5DEF,J001,J099",
    "ABC5DEF,000,09",
    "ABC5DEF,M03.2.0,M11.1.0",
    "AAA" + "B" * 252 + "5",
    "<" + "A1+-" * 63 + "AAA>5",
]
for _s in VALID:
    case("posix_tz_parse", _s)

INVALID = [
    "",
    "5",
    "ES5",
    "E5",
    "A" * 256 + "5",
    "日本5",
    "<",
    "<AB",
    "<ABC",
    "<AB*",
    "<AB>5",
    "<>5",
    "<+05:30>-5",
    "<" + "A" * 256 + ">5",
    "EST",
    "EST-",
    "EST+",
    "EST-x",
    "EST25",
    "EST99",
    "EST5:",
    "EST5:3",
    "EST5:3x",
    "EST5:x0",
    "EST5:60",
    "EST5:00:",
    "EST5:00:6",
    "EST5:00:6a",
    "EST5:00:60",
    "EST123",
    "EST5 ",
    "EST5:00:00:00",
    "EST5EDT",
    "EST5EDT4",
    "EST5EDT4x",
    "EST5EDT4:00:00x",
    "EST5EDTx",
    "EST5EDT,",
    "EST5ED",
    "EST5<AB",
    "EST5<A>,M3.2.0,M11.1.0",
    "EST5EDT25,M3.2.0,M11.1.0",
    "EST5EDT-",
    "EST5EDT+,M3.2.0,M11.1.0",
    "EST5EDT4:,M3.2.0,M11.1.0",
    "EST5EDT4:0",
    "EST5EDT4:00:61,M3.2.0,M11.1.0",
    "EST5EDT,M3.2.0",
    "EST5EDT,M3.2.0,",
    "EST5EDT,M3.2.0x",
    "EST5EDT,X",
    "EST5EDT,J",
    "EST5EDT,J0,J1",
    "EST5EDT,J366,J1",
    "EST5EDT,Jx",
    "EST5EDT,J1000",
    "EST5EDT,366,1",
    "EST5EDT,1000",
    "EST5EDT,M",
    "EST5EDT,Mx",
    "EST5EDT,M13.1.0,M11.1.0",
    "EST5EDT,M0.1.0,M11.1.0",
    "EST5EDT,M3",
    "EST5EDT,M3x",
    "EST5EDT,M3.",
    "EST5EDT,M3.x",
    "EST5EDT,M3.6.0",
    "EST5EDT,M3.0.0",
    "EST5EDT,M3.2",
    "EST5EDT,M3.10.0",
    "EST5EDT,M3.2.",
    "EST5EDT,M3.2.7",
    "EST5EDT,M3.2.x",
    "EST5EDT,M3.2.0/",
    "EST5EDT,M3.2.0/x,M11.1.0",
    "EST5EDT,M3.2.0/168,M11.1.0",
    "EST5EDT,M3.2.0/1000,M11.1.0",
    "EST5EDT,M3.2.0/-",
    "EST5EDT,M3.2.0/+",
    "EST5EDT,M3.2.0/-x,M11.1.0",
    "EST5EDT,M3.2.0/2:",
    "EST5EDT,M3.2.0/2:0",
    "EST5EDT,M3.2.0/2:0x,M11.1.0",
    "EST5EDT,M3.2.0/2:61,M11.1.0",
    "EST5EDT,M3.2.0/2:00:",
    "EST5EDT,M3.2.0/2:00:6",
    "EST5EDT,M3.2.0/2:00:61,M11.1.0",
    "EST5EDT,M3.2.0,X",
    "EST5EDT,M3.2.0,J",
    "EST5EDT,M3.2.0,J366",
    "EST5EDT,M3.2.0,366",
    "EST5EDT,M3.2.0,M",
    "EST5EDT,M3.2.0,M13.1.0",
    "EST5EDT,M3.2.0,M11",
    "EST5EDT,M3.2.0,M11.",
    "EST5EDT,M3.2.0,M11.0.0",
    "EST5EDT,M3.2.0,M11.1",
    "EST5EDT,M3.2.0,M11.1.",
    "EST5EDT,M3.2.0,M11.1.9",
    "EST5EDT,M3.2.0,M11.1.0/",
    "EST5EDT,M3.2.0,M11.1.0/x",
    "EST5EDT,M3.2.0,M11.1.0/-168",
    "EST5EDT,M3.2.0,M11.1.0/+",
    "EST5EDT,M3.2.0,M11.1.0/2:",
    "EST5EDT,M3.2.0,M11.1.0/2:5",
    "EST5EDT,M3.2.0,M11.1.0/2:00:",
    "EST5EDT,M3.2.0,M11.1.0/2:00:x0",
    "EST5EDT,M3.2.0,M11.1.0/2:00:99",
    "EST5EDT,M3.2.0,M11.1.0x",
    "EST5EDT,M3.2.0,M11.1.0,",
    "EST5EDT,M3.2.0,M11.1.0/2:00:00:00",
    "EST5EDT,M3.2.0,M11.1.0[America/New_York]",
]
for _s in INVALID:
    case("posix_tz_parse", _s)

for _s in [
    "EST5",
    "EST5EDT,M3.2.0,M11.1.0",
    "EST5EDT,M3.2.0,M11.1.0[America/New_York]",
    "EST5 rest",
    "EST5EDT,M3.2.0,M11.1.0/2:00:00:00",
    "EST5EDT,M3.2.0,M11.1.0,",
    "<+0330>-3:30x",
    "",
    "EST",
    "EST5EDT",
]:
    case("posix_tz_parse_prefix", _s)


def tz_text(tz):
    """jiff's printing of the `posix_tz` JSON value `tz` (what the oracle checks jiff-core parses back)."""

    def abbrev(a):
        return "<" + a + ">" if ("+" in a or "-" in a) else a

    def secs(n):
        n = abs(n)
        h, m, s = n // 3600, n // 60 % 60, n % 60
        out = str(h)
        if m or s:
            out += ":%02d" % m
            if s:
                out += ":%02d" % s
        return out

    def offset(o):
        return ("-" if o["seconds"] > 0 else "") + secs(o["seconds"])

    def day_time(dt):
        ((kind, v),) = dt["date"].items()
        if kind == "julian_one":
            out = "J" + str(v)
        elif kind == "julian_zero":
            out = str(v)
        else:
            out = "M%d.%d.%d" % (v["month"], v["week"], (WEEKDAYS.index(v["weekday"]) + 1) % 7)
        second = dt["time"]["second"]
        if second != TIME_DEFAULT:
            out += "/" + ("-" if second < 0 else "") + secs(second)
        return out

    out = abbrev(tz["std_abbrev"]) + offset(tz["std_offset"])
    if "some" in tz["dst"]:
        d = tz["dst"]["some"]
        out += abbrev(d["abbrev"])
        std = tz["std_offset"]["seconds"]
        if not (std + 3600 <= OFFSET_TOTAL_SECONDS_MAX and d["offset"]["seconds"] == std + 3600):
            out += offset(d["offset"])
        out += "," + day_time(d["rule"]["start"]) + "," + day_time(d["rule"]["end"])
    return out


for _s in VALID:
    case("posix_tz_to_string", tz_of(_s))


def _near(second):
    """The timestamps around the UTC second `second`: a second and a nanosecond before it, it, a second after."""
    return [case_ts(second - 1), case_ts(second - 1, 999_999_999), case_ts(second), case_ts(second + 1)]


# the timestamps every evaluated time zone gets: the limits, the epoch (and just before it), around 2024
EVAL_TIMESTAMPS = [
    case_ts(UNIX_EPOCH_SECONDS_MIN),
    case_ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    case_ts(0),
    case_ts(-1, -1),
    case_ts(case_utc(2024, 1, 1) - 1),
    case_ts(case_utc(2024, 1, 1)),
    case_ts(case_utc(2024, 7, 1, 12)),
    case_ts(case_utc(2024, 12, 31, 23, 59, 59), 999_999_999),
]
# the civil datetimes every evaluated time zone gets: the limits, around 2024
EVAL_WALLS = [
    case_wall(-9999, 1, 1),
    case_wall(9999, 12, 31, 23, 59, 59, 999_999_999),
    case_wall(2024, 1, 1),
    case_wall(2024, 7, 1, 12),
    case_wall(2024, 12, 31, 23, 30),
]
# (time zone, its own timestamps (around its transitions), its own civil datetimes (around its wall transitions))
EVAL = [
    ("EST5", [], []),
    (
        "EST5EDT,M3.2.0,M11.1.0",
        _near(case_utc(2024, 3, 10, 7)) + _near(case_utc(2024, 11, 3, 6)),
        [
            case_wall(2024, 3, 10, 1, 59, 59, 999_999_999),
            case_wall(2024, 3, 10, 2),
            case_wall(2024, 3, 10, 2, 30),
            case_wall(2024, 3, 10, 3),
            case_wall(2024, 11, 3, 0, 59, 59),
            case_wall(2024, 11, 3, 1),
            case_wall(2024, 11, 3, 1, 59, 59, 999_999_999),
            case_wall(2024, 11, 3, 2),
        ],
    ),
    (
        "AEST-10AEDT,M10.1.0,M4.1.0/3",
        _near(case_utc(2024, 4, 6, 16)) + _near(case_utc(2024, 10, 5, 16)),
        [
            case_wall(2024, 4, 7, 1, 59, 59),
            case_wall(2024, 4, 7, 2),
            case_wall(2024, 4, 7, 2, 30),
            case_wall(2024, 4, 7, 3),
            case_wall(2024, 10, 6, 1, 59, 59),
            case_wall(2024, 10, 6, 2),
            case_wall(2024, 10, 6, 2, 59, 59),
            case_wall(2024, 10, 6, 3),
        ],
    ),
    (
        "IST-1GMT0,M10.5.0,M3.5.0/1",
        _near(case_utc(2024, 3, 31, 1)) + _near(case_utc(2024, 10, 27, 1)),
        [
            case_wall(2024, 3, 31, 0, 59, 59),
            case_wall(2024, 3, 31, 1),
            case_wall(2024, 3, 31, 1, 30),
            case_wall(2024, 3, 31, 2),
            case_wall(2024, 10, 27, 0, 59, 59),
            case_wall(2024, 10, 27, 1),
            case_wall(2024, 10, 27, 1, 30),
            case_wall(2024, 10, 27, 2),
        ],
    ),
    (
        "CET-1CEST,M3.5.0,M10.5.0/3",
        [case_ts(case_utc(2024, 3, 31, 1)), case_ts(case_utc(2024, 10, 27, 1) - 1), case_ts(case_utc(2024, 10, 27, 1))],
        [
            case_wall(2024, 3, 31, 2, 30),
            case_wall(2024, 3, 31, 3),
            case_wall(2024, 10, 27, 2, 30),
            case_wall(2024, 10, 27, 3),
        ],
    ),
    (
        "<-04>4<-03>,M9.1.6/24,M4.1.6/24",
        [
            case_ts(case_utc(2024, 4, 7, 3) - 1),
            case_ts(case_utc(2024, 4, 7, 3)),
            case_ts(case_utc(2024, 9, 8, 4) - 1),
            case_ts(case_utc(2024, 9, 8, 4)),
        ],
        [
            case_wall(2024, 4, 6, 22, 59, 59),
            case_wall(2024, 4, 6, 23),
            case_wall(2024, 4, 6, 23, 30),
            case_wall(2024, 4, 7),
            case_wall(2024, 9, 7, 23, 59, 59),
            case_wall(2024, 9, 8),
            case_wall(2024, 9, 8, 0, 30),
            case_wall(2024, 9, 8, 1),
        ],
    ),
    (
        "NZST-12NZDT,M9.5.0,M4.1.0/3",
        [case_ts(case_utc(2024, 4, 6, 14)), case_ts(case_utc(2024, 9, 28, 14) - 1), case_ts(case_utc(2024, 9, 28, 14))],
        [case_wall(2024, 4, 7, 2, 30), case_wall(2024, 9, 29, 2, 30)],
    ),
    (
        "EST5EDT,M3.5.0,M11.5.0",
        [case_ts(case_utc(2024, 3, 31, 7) - 1), case_ts(case_utc(2024, 3, 31, 7)), case_ts(case_utc(2024, 11, 24, 6))],
        [case_wall(2024, 3, 31, 2, 30), case_wall(2024, 11, 24, 1, 30)],
    ),
    # permanent DST, behind standard time
    (
        "XXX-2<+01>-1,0/0,J365/23",
        [
            case_ts(case_utc(2024, 12, 31, 22) - 1),
            case_ts(case_utc(2024, 12, 31, 22)),
            case_ts(case_utc(2023, 12, 31, 23)),
        ],
        [
            case_wall(2024, 12, 31, 22, 30),
            case_wall(2024, 12, 31, 23),
            case_wall(2024, 1, 1, 0, 30),
            case_wall(2087, 12, 31, 23),
        ],
    ),
    (
        "WART4WARST,J1/-3,J365/20",
        _near(case_utc(2024, 1, 1, 1)) + _near(case_utc(2024, 12, 31, 23)),
        [
            case_wall(2024, 12, 31, 19, 59, 59),
            case_wall(2024, 12, 31, 20),
            case_wall(2024, 12, 31, 20, 30),
            case_wall(2024, 12, 31, 21),
        ],
    ),
    (
        "EST5EDT,0/0,J365/25",
        _near(case_utc(2024, 1, 1, 5)) + [case_ts(case_utc(2025, 1, 1, 4, 59, 59))],
        [case_wall(2024, 1, 1, 0, 30), case_wall(2024, 1, 1, 1), case_wall(2024, 12, 31, 23, 59, 59)],
    ),
    (
        "XXX3EDT4,0/0,J365/23",
        [case_ts(case_utc(2024, 12, 31, 22)), case_ts(case_utc(2025, 1, 1, 2, 59, 59))],
        [case_wall(2024, 12, 31, 23, 30)],
    ),
    ("XXX3EDT4,J1/-167:59:59,J365/167:59:59", [], [case_wall(2024, 3, 1)]),
    (
        "EST5EDT,59,365",
        [
            case_ts(case_utc(2024, 2, 29, 7)),
            case_ts(case_utc(2023, 3, 1, 7)),
            case_ts(case_utc(2024, 12, 31, 6)),
            case_ts(case_utc(2023, 12, 31, 6)),
        ],
        [
            case_wall(2024, 2, 29, 2, 30),
            case_wall(2023, 3, 1, 2, 30),
            case_wall(2024, 12, 31, 1, 30),
            case_wall(2023, 12, 31, 1, 30),
        ],
    ),
    (
        "EST5EDT,J60,J365",
        [case_ts(case_utc(2024, 3, 1, 7)), case_ts(case_utc(2023, 3, 1, 7)), case_ts(case_utc(2023, 12, 31, 6))],
        [case_wall(2024, 3, 1, 2, 30), case_wall(2024, 2, 29, 2, 30)],
    ),
    (
        "ABC5DEF5,M3.2.0,M11.1.0",
        [case_ts(case_utc(2024, 3, 10, 7))],
        [case_wall(2024, 3, 10, 2, 30), case_wall(2024, 11, 3, 1, 30)],
    ),
    ("EST24EDT,J1,J365", [], []),
    ("EST-24EDT,J1,J365", [], []),
    (
        "ABC5DEF6:30:01,M12.5.6/-12:30:45,M1.1.0/7",
        [case_ts(case_utc(2024, 1, 7, 13, 30, 1)), case_ts(case_utc(2024, 12, 27, 16, 29, 15))],
        [
            case_wall(2024, 12, 27, 11, 29, 15),
            case_wall(2024, 12, 27, 10),
            case_wall(2024, 1, 7, 7),
            case_wall(2024, 1, 7, 8, 30),
        ],
    ),
]
for _s, _stamps, _walls in EVAL:
    _tz = tz_of(_s)
    for _t in EVAL_TIMESTAMPS[:4] + _stamps:
        case("posix_tz_to_offset_info", _tz, _t)
    for _t in EVAL_TIMESTAMPS[:2] + EVAL_TIMESTAMPS[6:7] + _stamps:
        case("posix_tz_previous_transition", _tz, _t)
        case("posix_tz_next_transition", _tz, _t)
    for _t in EVAL_TIMESTAMPS[1:3] + EVAL_TIMESTAMPS[6:7]:
        case("posix_tz_to_offset", _tz, _t)
    for _w in EVAL_WALLS[:2] + EVAL_WALLS[3:4] + _walls:
        case("posix_tz_to_ambiguous_offset", _tz, _w)


# --- the oracle (oracle.py) ---

CORE = "jiff_core::tz::posix::"


def _rust_offset(o):
    return "jiff_core::tz::Offset::from_seconds({}).unwrap()".format(o["seconds"])


def _rust_abbrev(a):
    from .oracle import rust_str

    return "jiff_core::tz::Abbreviation::new({}).unwrap()".format(rust_str(a))


def _rust_day_time(dt):
    ((kind, v),) = dt["date"].items()
    if kind == "weekday_of_month":
        wd = "jiff_core::civil::Weekday::" + v["weekday"].capitalize()
        date = CORE + "Day::WeekdayOfMonth {{ month: {}, week: {}, weekday: {} }}".format(v["month"], v["week"], wd)
    else:
        date = CORE + "Day::" + {"julian_one": "JulianOne", "julian_zero": "JulianZero"}[kind] + "({})".format(v)
    time = CORE + "TransitionCivilTime {{ second: {} }}".format(dt["time"]["second"])
    return CORE + "DayTime {{ date: {}, time: {} }}".format(date, time)


def _rust_tz(tz):
    """`ptz(<the time zone as a Rust value>, <its text>)` (`ptz` asserts jiff-core parses the text to it)."""
    from .oracle import rust_str

    if "some" in tz["dst"]:
        d = tz["dst"]["some"]
        rule = CORE + "Rule {{ start: {}, end: {} }}".format(
            _rust_day_time(d["rule"]["start"]), _rust_day_time(d["rule"]["end"])
        )
        dst = "Some({}Dst {{ abbrev: {}, offset: {}, rule: {} }})".format(
            CORE, _rust_abbrev(d["abbrev"]), _rust_offset(d["offset"]), rule
        )
    else:
        dst = "None"
    value = CORE + "TimeZone {{ std_abbrev: {}, std_offset: {}, dst: {} }}".format(
        _rust_abbrev(tz["std_abbrev"]), _rust_offset(tz["std_offset"]), dst
    )
    return "ptz({}, {})".format(value, rust_str(tz_text(tz)))


# the second argument as a jiff-core timestamp or civil datetime
CORE_TS = "jiff_core::Timestamp::new({a1[second]}, {a1[nanosecond]}).unwrap()"
CORE_DT = (
    "jiff_core::civil::DateTime::new({a1[date][year]}, {a1[date][month]}, {a1[date][day]}, {a1[time][hour]}, "
    "{a1[time][minute]}, {a1[time][second]}, {a1[time][subsec_nanosecond]}).unwrap()"
)

ORACLE = {
    "posix_tz_parse": CORE + "TimeZone::parse({a0})",
    "posix_tz_parse_prefix": CORE + "TimeZone::parse_prefix({a0})",
    "posix_tz_to_string": "posix_print({P0})",
    "posix_tz_to_offset": "{P0}.0.to_offset(" + CORE_TS + ")",
    "posix_tz_to_offset_info": "{P0}.0.to_offset_info(" + CORE_TS + ")",
    "posix_tz_to_ambiguous_offset": "{P0}.0.to_ambiguous_timestamp(" + CORE_DT + ").offset()",
    "posix_tz_previous_transition": "{P0}.0.previous_transition(" + CORE_TS + ")",
    "posix_tz_next_transition": "{P0}.0.next_transition(" + CORE_TS + ")",
}

ORACLE_ARGS = {
    TZ: ("P", _rust_tz),
}

ORACLE_ENUM_ARGS = {}

# `Out` of a jiff-core POSIX time zone; `ptz` (a time zone written as a Rust value, checked against jiff-core's
# parse of its text); `posix_print` (jiff's printing of a POSIX time zone: `TimeZone::posix` of the text, printed by
# the Temporal printer)
ORACLE_OUT = r"""
fn posix_offset_json(o: jiff_core::tz::Offset) -> String {
    format!("{{\"seconds\":{}}}", o.seconds())
}

fn posix_day_time_json(d: &jiff_core::tz::posix::DayTime) -> String {
    use jiff_core::tz::posix::Day;
    let date = match d.date {
        Day::JulianOne(n) => format!("{{\"julian_one\":{}}}", n),
        Day::JulianZero(n) => format!("{{\"julian_zero\":{}}}", n),
        Day::WeekdayOfMonth { month, week, weekday } => format!(
            "{{\"weekday_of_month\":{{\"month\":{},\"week\":{},\"weekday\":{}}}}}",
            month, week, weekday.out()
        ),
    };
    format!("{{\"date\":{},\"time\":{{\"second\":{}}}}}", date, d.time.second)
}

impl Out for jiff_core::tz::posix::TimeZone {
    fn out(&self) -> String {
        let dst = match self.dst {
            None => "{\"none\":null}".to_string(),
            Some(ref d) => format!(
                "{{\"some\":{{\"abbrev\":{},\"offset\":{},\"rule\":{{\"start\":{},\"end\":{}}}}}}}",
                text_json(d.abbrev.as_str()),
                posix_offset_json(d.offset),
                posix_day_time_json(&d.rule.start),
                posix_day_time_json(&d.rule.end)
            ),
        };
        format!(
            "{{\"std_abbrev\":{},\"std_offset\":{},\"dst\":{}}}",
            text_json(self.std_abbrev.as_str()),
            posix_offset_json(self.std_offset),
            dst
        )
    }
}

impl Out for (jiff_core::tz::posix::TimeZone, usize) {
    fn out(&self) -> String {
        format!("{{\"tz\":{},\"len\":{}}}", self.0.out(), self.1)
    }
}

impl Out for jiff_core::tz::Offset {
    fn out(&self) -> String {
        posix_offset_json(*self)
    }
}

impl Out for jiff_core::Timestamp {
    fn out(&self) -> String {
        format!("{{\"second\":{},\"nanosecond\":{}}}", self.as_second(), self.subsec_nanosecond())
    }
}

fn posix_dst_json(dst: jiff_core::tz::Dst) -> &'static str {
    if dst.is_dst() { "\"yes\"" } else { "\"no\"" }
}

impl Out for jiff_core::tz::OffsetInfo {
    fn out(&self) -> String {
        format!(
            "{{\"offset\":{},\"abbreviation\":{},\"dst\":{}}}",
            posix_offset_json(self.offset()),
            text_json(self.abbreviation().as_str()),
            posix_dst_json(self.dst())
        )
    }
}

impl Out for jiff_core::tz::Transition {
    fn out(&self) -> String {
        format!(
            "{{\"timestamp\":{},\"offset\":{},\"abbreviation\":{},\"dst\":{}}}",
            self.timestamp().out(),
            posix_offset_json(self.offset()),
            text_json(self.abbreviation().as_str()),
            posix_dst_json(self.dst())
        )
    }
}

impl Out for jiff_core::tz::AmbiguousOffset {
    fn out(&self) -> String {
        use jiff_core::tz::AmbiguousOffset as A;
        let pair = |b: jiff_core::tz::Offset, a: jiff_core::tz::Offset| {
            format!("{{\"before\":{},\"after\":{}}}", posix_offset_json(b), posix_offset_json(a))
        };
        match *self {
            A::Unambiguous { offset } => format!("{{\"unambiguous\":{}}}", posix_offset_json(offset)),
            A::Gap { before, after } => format!("{{\"gap\":{}}}", pair(before, after)),
            A::Fold { before, after } => format!("{{\"fold\":{}}}", pair(before, after)),
        }
    }
}

fn ptz(tz: jiff_core::tz::posix::TimeZone, text: &'static str) -> (jiff_core::tz::posix::TimeZone, &'static str) {
    assert_eq!(jiff_core::tz::posix::TimeZone::parse(text).unwrap(), tz, "{}", text);
    (tz, text)
}

fn posix_print(tz: (jiff_core::tz::posix::TimeZone, &'static str)) -> String {
    let parsed = jiff::tz::TimeZone::posix(tz.1).unwrap();
    jiff::fmt::temporal::DateTimePrinter::new().time_zone_to_string(&parsed).unwrap()
}
"""

# --- the oracle's error mapping (oracle.error_of): jiff-core's `Display` of a `ParseError`, as its variant ---

_NUMBER = {
    "invalid number, no digits found": "empty",
    "expected a fixed number of digits, but found incorrect number": "expected_length",
    "expected digit in range `0..=9`": "invalid_digit",
}

# a field's (digits text, range text)
_FIELDS = {
    "julian_no_leap": (
        "one-based Julian day",
        "parsed one-based Julian day, but it's not in supported range of `1..=365`",
    ),
    "julian_leap": (
        "zero-based Julian day",
        "parsed zero-based Julian day, but it's not in supported range of `0..=365`",
    ),
    "month": ("month", "parsed month, but it's not in supported range of `1..=12`"),
    "week_of_month": ("week-of-month", "parsed week-of-month, but it's not in supported range of `1..=5`"),
    "weekday": (
        "weekday",
        "parsed weekday, but it's not in supported range of `0..=6` (with `0` corresponding to Sunday)",
    ),
    "hour_iana": ("hour", "parsed hours, but it's not in supported range of `-167..=167`"),
    "hour_posix": ("hour", "parsed hours, but it's not in supported range of `0..=24`"),
    "minute": ("minute", "parsed minutes, but it's not in supported range of `0..=59`"),
    "second": ("second", "parsed seconds, but it's not in supported range of `0..=59`"),
}


def _field_error(text, field):
    """The `posix_field_error` of `text` as the field `field`'s error, or None."""
    digits, out_of_range = _FIELDS[field]
    prefix = "invalid " + digits + " digits: "
    if text.startswith(prefix):
        return {"parse": _NUMBER[text[len(prefix) :]]}
    if text == out_of_range:
        return "range"
    return None


def _one_of(text, fixed, fields, prefixed=()):
    """The enum value of `text`: a payload-less variant by its exact text (`fixed`: {text: variant}), a field's
    error (`fields`: the variants holding one, named as the field), or a variant whose payload follows a prefix
    (`prefixed`: (prefix, variant, decoder of the rest))."""
    if text in fixed:
        return fixed[text]
    for field in fields:
        found = _field_error(text, field)
        if found is not None:
            return {field: found}
    for prefix, variant, decode in prefixed:
        if text.startswith(prefix):
            found = decode(text[len(prefix) :])
            if found is not None:
                return {variant: found}
    return None


def _sign(text):
    return {
        "expected digit after `-` sign, but got end of input": "expected_digit_after_minus",
        "expected digit after `+` sign, but got end of input": "expected_digit_after_plus",
    }.get(text)


def _offset_error(text):
    fixed = {
        "incomplete time in POSIX time zone string (missing minutes)": "incomplete_minutes",
        "incomplete time in POSIX time zone string (missing seconds)": "incomplete_seconds",
    }
    sign = [("failed to parse sign for time offset POSIX time zone string", "optional_sign", _sign)]
    return _one_of(text, fixed, ["hour_posix", "minute", "second"], sign)


def _time_error(text):
    fixed = {
        "incomplete time zone transition time in POSIX time zone string (missing minutes)": "incomplete_minutes",
        "incomplete time zone transition time in POSIX time zone string (missing seconds)": "incomplete_seconds",
    }
    sign = [("failed to parse sign for time zone transition time", "optional_sign", _sign)]
    return _one_of(text, fixed, ["hour_iana", "minute", "second"], sign)


def _weekday_of_month_error(text):
    fixed = {
        "expected day-of-week after week in POSIX time zone rule": "expected_day_of_week_after_week",
        "expected `.` after month in POSIX time zone rule": "expected_dot_after_month",
        "expected `.` after week in POSIX time zone rule": "expected_dot_after_week",
        "expected week after month in POSIX time zone rule": "expected_week_after_month",
    }
    return _one_of(text, fixed, ["month", "week_of_month", "weekday"])


def _date_error(text):
    rule = " in date specification of a POSIX time zone DST transition rule, but found the end of input"
    fixed = {
        "expected one-based Julian day after `J`" + rule: "expected_julian_no_leap",
        "expected month-week-weekday after `M`" + rule: "expected_month_week_weekday",
        "expected `J`, a digit or `M` at the beginning of a date specification of a POSIX time zone DST transition "
        "rule": "unexpected_byte",
    }
    found = _one_of(text, fixed, ["julian_leap", "julian_no_leap"])
    if found is not None:
        return found
    wom = _weekday_of_month_error(text)
    return None if wom is None else {"weekday_of_month": wom}


def _datetime_error(text):
    # this message holds a literal newline (escaped by the oracle)
    if text.startswith("expected time specification after `/` following a date"):
        return "expected_time"
    for variant, decode in [("date", _date_error), ("time", _time_error)]:
        found = decode(text)
        if found is not None:
            return {variant: found}
    return None


def _rule_error(text):
    fixed = {"expected end of DST rule after parsing the start of the DST rule": "expected_end"}
    prefixed = [
        ("failed to parse end of DST transition rule: ", "datetime_end", _datetime_error),
        ("failed to parse start of DST transition rule: ", "datetime_start", _datetime_error),
    ]
    return _one_of(text, fixed, [], prefixed)


def _quoted_error(text):
    return {
        "expected quoted time zone abbreviation with at most 255 bytes, but found an abbreviation that is longer": (
            "too_long"
        ),
        "expected quoted time zone abbreviation to have length of 3 or more bytes, but an abbreviation that is "
        "shorter": "too_short",
        "found non-empty quoted time zone abbreviation, but found end of input before an end-of-quoted abbreviation "
        "`>` character": "unexpected_end",
        "found opening `<` quote for time zone abbreviation in POSIX time zone transition rule, and expected a name "
        "following it, but found the end of input instead": "unexpected_end_after_opening",
        "found non-empty quoted time zone abbreviation, but found did not find end-of-quoted abbreviation `>` "
        "character": "unexpected_last_byte",
    }.get(text)


def _unquoted_error(text):
    return {
        "expected unquoted time zone abbreviation with at most 255 bytes, but found an abbreviation that is longer": (
            "too_long"
        ),
        "expected unquoted time zone abbreviation to have length of 3 or more bytes, but an abbreviation that is "
        "shorter": "too_short",
    }.get(text)


def _abbreviation_error(text):
    for variant, decode in [("quoted", _quoted_error), ("unquoted", _unquoted_error)]:
        found = decode(text)
        if found is not None:
            return {variant: found}
    return None


_TOP_FIXED = {
    "an empty string is not a valid POSIX time zone transition rule": "posix_empty",
    "expected `,` after parsing DST offset in POSIX time zone string": "posix_expected_comma_after_dst",
    "found DST abbreviation in POSIX time zone string, but no transition rule (this is technically allowed by POSIX, "
    "but has unspecified behavior)": "posix_found_dst_no_rule",
    "found DST abbreviation and offset in POSIX time zone string, but no transition rule (this is technically "
    "allowed by POSIX, but has unspecified behavior)": "posix_found_dst_no_rule_with_offset",
    "after parsing DST offset in POSIX time zone string, found end of string after a trailing `,`": (
        "posix_found_end_after_comma"
    ),
    "expected entire POSIX TZ string to be a valid time zone transition rule, but found data after parsing a valid "
    "time zone transition rule": "posix_found_remaining",
}

_TOP_PREFIXED = [
    ("failed to parse DST time zone abbreviation: ", "posix_abbreviation_dst", _abbreviation_error),
    ("failed to parse standard time zone abbreviation: ", "posix_abbreviation_std", _abbreviation_error),
    ("failed to parse DST offset: ", "posix_offset_dst", _offset_error),
    ("failed to parse standard offset: ", "posix_offset_std", _offset_error),
]


def oracle_error(text):
    """The `[variant, payload]` of a POSIX TZ parse error's text, or None for another error's."""
    if text in _TOP_FIXED:
        return [_TOP_FIXED[text], None]
    for prefix, variant, decode in _TOP_PREFIXED:
        if text.startswith(prefix):
            found = decode(text[len(prefix) :])
            assert found is not None, text
            return [variant, found]
    found = _rule_error(text)
    return None if found is None else ["posix_rule", found]
