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
    function,
    option,
    struct,
)
from .spec import case_timestamp, case_utc, case_wall
from .text import SINK, TEXT, byte, done, push
from .timestamp import TIMESTAMP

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
TZ_PREFIX = struct("posix_tz_prefix", ("tz", TZ), ("length", "i64"))

# a parser function's value and the position after it
PARSED_I32 = struct("posix_parsed_i32", ("value", "i32"), ("position", "i64"))
PARSED_TEXT = struct("posix_parsed_text", ("text", TEXT), ("position", "i64"))
PARSED_DAY_TIME = struct("posix_parsed_day_time", ("day_time", DAY_TIME), ("position", "i64"))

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


# --- the parser's state: the parameter `text`, the i64 locals `position` and `length` (the text's length) ---

PARSE_CALLS = ["text_length", "text_byte"]


def _start(context):
    """A parser function's first statements: `position` from its parameter, `length` the text's."""
    return [
        context.let("position", context.parameter("position")),
        context.let("length", context.call("text_length", context.parameter("text"))),
    ]


def _position(context):
    return context.use("position")


def _is_done(context):
    return context.equal(context.use("position"), context.use("length"))


def _byte(context):
    """The byte at the position (the parser isn't done)."""
    return context.call("text_byte", context.parameter("text"), context.use("position"))


def _bump(context):
    """Moves past the byte at the position (the parser isn't done): jiff-core's `bump`, whose result (the parser
    isn't done after it) callers test with `_is_done`."""
    return context.set(context.use("position"), context.add(context.use("position"), context.constant_i64(1)))


def _byte_is(context, predicate):
    """A bool: the parser isn't done and its byte (a thunk) satisfies `predicate` (`maybe_byte() == Some(..)`)."""
    return context.if_(_is_done(context), context.constant(False, "bool"), predicate(lambda: _byte(context)))


def _in(context, byte_value, low, high):
    """A bool: the byte `byte_value()` lies within the ASCII characters `low..=high`."""
    return context.and_(
        context.greater_or_equal(byte_value(), byte(context, low)),
        context.less_or_equal(byte_value(), byte(context, high)),
    )


def _is(context, character):
    return lambda byte_value: context.equal(byte_value(), byte(context, character))


def _is_digit(context):
    return lambda byte_value: _in(context, byte_value, "0", "9")


def _is_alpha(context):
    return lambda byte_value: context.or_(_in(context, byte_value, "a", "z"), _in(context, byte_value, "A", "Z"))


def _is_quoted_byte(context):
    """An ASCII alphanumeric, `+` or `-` (a quoted abbreviation's bytes)."""
    return lambda byte_value: context.or_(
        context.or_(_is_alpha(context)(byte_value), _is_digit(context)(byte_value)),
        context.or_(context.equal(byte_value(), byte(context, "+")), context.equal(byte_value(), byte(context, "-"))),
    )


def _digit(context):
    """The digit of the byte at the position, as an i32."""
    return context.subtract(_byte(context), byte(context, "0"))


def _number_up_to(context, out, digits, fail):
    """Statements setting the i32 local `out` (bound already) to a number of 1 to `digits` digits
    (`parse_number_with_upto_n_digits`); `fail(variant)` leaves with the `posix_number_error`."""
    count = context.fresh("digit_count")
    label = context.fresh("digits")
    return [
        context.set(context.use(out), context.constant_i32(0)),
        context.let(count, context.constant_i64(0)),
        context.loop(
            label,
            context.if_(
                context.greater_or_equal(context.use(count), context.constant_i64(digits)), context.break_(label)
            ),
            context.if_(
                context.not_(_byte_is(context, _is_digit(context))),
                context.sequence(
                    context.if_(context.equal(context.use(count), context.constant_i64(0)), fail("empty")),
                    context.break_(label),
                ),
            ),
            context.set(
                context.use(out),
                context.add(context.multiply(context.use(out), context.constant_i32(10)), _digit(context)),
            ),
            _bump(context),
            context.set(context.use(count), context.add(context.use(count), context.constant_i64(1))),
        ),
    ]


def _number_exactly(context, out, digits, fail):
    """Statements setting the i32 local `out` (bound already) to a number of exactly `digits` digits
    (`parse_number_with_exactly_n_digits`)."""
    statements = [context.set(context.use(out), context.constant_i32(0))]
    for _ in range(digits):
        statements += [
            context.if_(_is_done(context), fail("expected_length")),
            context.if_(context.not_(_is_digit(context)(lambda: _byte(context))), fail("invalid_digit")),
            context.set(
                context.use(out),
                context.add(context.multiply(context.use(out), context.constant_i32(10)), _digit(context)),
            ),
            _bump(context),
        ]
    return statements


def _field(context, out, digits, exactly, low, high, fail):
    """Statements setting the i32 local `out` (bound already) to an int field of `digits` digits (exactly, or up to)
    within `low..=high` (jiff-core's `parse_month`, `parse_minute`, ...); `fail(payload)` leaves with the
    `posix_field_error` payload."""
    parse = _number_exactly if exactly else _number_up_to
    statements = parse(
        context,
        out,
        digits,
        lambda variant: fail(context.enum(FIELD_ERROR, "parse", context.enum(NUMBER_ERROR, variant))),
    )
    out_of_range = context.or_(
        context.less(context.use(out), context.constant_i32(low)),
        context.greater(context.use(out), context.constant_i32(high)),
    )
    return statements + [context.if_(out_of_range, fail(context.enum(FIELD_ERROR, "range")))]


def _optional_sign(context, out, fail):
    """Statements setting the i32 local `out` (bound already) to the sign at the position, 1 without one
    (`parse_optional_sign(..).unwrap_or(1)`); `fail(variant)` leaves with the `posix_optional_sign_error`."""

    def sign(ch, value, variant):
        return context.sequence(
            _bump(context),
            context.if_(_is_done(context), fail(variant)),
            context.set(context.use(out), context.constant_i32(value)),
        )

    return [
        context.set(context.use(out), context.constant_i32(1)),
        context.if_(
            context.not_(_is_done(context)),
            context.if_(
                _is(context, "-")(lambda: _byte(context)),
                sign("-", -1, "expected_digit_after_minus"),
                context.if_(_is(context, "+")(lambda: _byte(context)), sign("+", 1, "expected_digit_after_plus")),
            ),
        ),
    ]


def _hms(context, hour, fail, hour_digits, hour_max, hour_variant):
    """Statements parsing `h[:mm[:ss]]` into the i32 locals `hour`, `<hour>_minute`, `<hour>_second` (bound here)
    and setting `hour` to the total seconds: the hour of up to `hour_digits` digits within `0..=hour_max`;
    `fail(variant, payload)` leaves with the error enum's variant (`OffsetError` and `TimeError` share the variant
    names)."""
    minute, second = hour + "_minute", hour + "_second"
    return [
        context.let(hour, context.constant_i32(0)),
        *_field(context, hour, hour_digits, False, 0, hour_max, lambda payload: fail(hour_variant, payload)),
        context.let(minute, context.constant_i32(0)),
        context.let(second, context.constant_i32(0)),
        context.if_(
            _byte_is(context, _is(context, ":")),
            context.sequence(
                _bump(context),
                context.if_(_is_done(context), fail("incomplete_minutes")),
                *_field(context, minute, 2, True, 0, 59, lambda payload: fail("minute", payload)),
                context.if_(
                    _byte_is(context, _is(context, ":")),
                    context.sequence(
                        _bump(context),
                        context.if_(_is_done(context), fail("incomplete_seconds")),
                        *_field(context, second, 2, True, 0, 59, lambda payload: fail("second", payload)),
                    ),
                ),
            ),
        ),
        context.set(
            context.use(hour),
            context.add(
                context.add(
                    context.multiply(context.use(hour), context.constant_i32(3600)),
                    context.multiply(context.use(minute), context.constant_i32(60)),
                ),
                context.use(second),
            ),
        ),
    ]


def _parsed(context, struct_, name, value):
    return context.return_(context.new(struct_, **{name: value, "position": _position(context)}))


def _sided(context, side, first, second, body):
    """The statements `body` (a list) inside the block `failure`, which yields the error payload of a failed parse;
    that payload's error is `second` when the bool parameter `side` is true, else `first`."""
    return context.sequence(
        context.let("failure", context.block("failure", *body)),
        context.if_(context.parameter(side), context.fail(second, context.use("failure"))),
        context.fail(first, context.use("failure")),
    )


# --- abbreviations ---


@function(
    "posix_parse_abbreviation",
    [("text", TEXT), ("position", "i64"), ("dst", "bool")],
    PARSED_TEXT,
    fallible=True,
    calls=PARSE_CALLS + ["text_slice"],
)
def posix_parse_abbreviation(context):
    """Parses an abbreviation (`parse_abbreviation`) at the position `position` of `text`, failing with
    `posix_abbreviation_std` (`posix_abbreviation_dst` when `dst`)."""

    def fail(kind, variant):
        enum_ = QUOTED_ERROR if kind == "quoted" else UNQUOTED_ERROR
        return context.yield_("failure", context.enum(ABBREVIATION_ERROR, kind, context.enum(enum_, variant)))

    def scan(kind, predicate):
        """The loop over the abbreviation's bytes from `start`."""
        label = "scan_" + kind
        return context.loop(
            label,
            context.if_(context.not_(predicate(lambda: _byte(context))), context.break_(label)),
            context.if_(
                context.greater_or_equal(
                    context.subtract(_position(context), context.use("start")),
                    context.constant_i64(ABBREVIATION_MAX),
                ),
                fail(kind, "too_long"),
            ),
            _bump(context),
            context.if_(_is_done(context), context.break_(label)),
        )

    def short(kind):
        return context.if_(
            context.less(context.subtract(context.use("end"), context.use("start")), context.constant_i64(3)),
            fail(kind, "too_short"),
        )

    def abbrev():
        return context.call("text_slice", context.parameter("text"), context.use("start"), context.use("end"))

    quoted = context.sequence(
        _bump(context),
        context.if_(_is_done(context), fail("quoted", "unexpected_end_after_opening")),
        context.let("start", _position(context)),
        scan("quoted", _is_quoted_byte(context)),
        context.let("end", _position(context)),
        context.if_(_is_done(context), fail("quoted", "unexpected_end")),
        context.if_(context.not_equal(_byte(context), byte(context, ">")), fail("quoted", "unexpected_last_byte")),
        _bump(context),
        short("quoted"),
        _parsed(context, PARSED_TEXT, "text", abbrev()),
    )
    return _sided(
        context,
        "dst",
        "posix_abbreviation_std",
        "posix_abbreviation_dst",
        [
            *_start(context),
            context.if_(context.equal(_byte(context), byte(context, "<")), quoted),
            context.let("start", _position(context)),
            scan("unquoted", _is_alpha(context)),
            context.let("end", _position(context)),
            short("unquoted"),
            _parsed(context, PARSED_TEXT, "text", abbrev()),
        ],
    )


# --- offsets ---


@function(
    "posix_parse_offset",
    [("text", TEXT), ("position", "i64"), ("dst", "bool")],
    PARSED_I32,
    fallible=True,
    calls=PARSE_CALLS,
)
def posix_parse_offset(context):
    """Parses an offset (`parse_posix_offset`) at the position `position` of `text` into its seconds, failing with
    `posix_offset_std` (`posix_offset_dst` when `dst`)."""

    def fail(variant, payload=None):
        return context.yield_("failure", context.enum(OFFSET_ERROR, variant, payload))

    return _sided(
        context,
        "dst",
        "posix_offset_std",
        "posix_offset_dst",
        [
            *_start(context),
            context.let("sign", context.constant_i32(0)),
            *_optional_sign(context, "sign", lambda variant: fail("optional_sign", context.enum(SIGN_ERROR, variant))),
            *_hms(context, "offset", fail, 2, 24, "hour_posix"),
            # POSIX is backwards: `EST5` is `-05`
            context.if_(
                context.greater(context.use("sign"), context.constant_i32(0)),
                context.set(context.use("offset"), context.negate(context.use("offset"))),
            ),
            _parsed(context, PARSED_I32, "value", context.use("offset")),
        ],
    )


# --- transition rules ---


def _date(context, fail):
    """A labeled block yielding the `posix_day` at the position (`parse_posix_date`); `fail(payload)` leaves with
    the `posix_date_error`."""
    label = "date"

    def field(out, digits, exactly, low, high, wrap):
        return _field(context, out, digits, exactly, low, high, wrap)

    def julian_day(kind, low):
        return context.sequence(
            context.let("julian_day", context.constant_i32(0)),
            *field("julian_day", 3, False, low, 365, lambda payload: fail(context.enum(DATE_ERROR, kind, payload))),
            context.yield_(
                label,
                context.enum(
                    DAY,
                    "julian_one" if kind == "julian_no_leap" else "julian_zero",
                    context.wrap(context.use("julian_day"), "i16"),
                ),
            ),
        )

    def weekday_of_month_fail(variant, payload=None):
        return fail(
            context.enum(DATE_ERROR, "weekday_of_month", context.enum(WEEKDAY_OF_MONTH_ERROR, variant, payload))
        )

    def dot(missing_dot, missing_next):
        return [
            context.if_(context.not_(_byte_is(context, _is(context, "."))), weekday_of_month_fail(missing_dot)),
            _bump(context),
            context.if_(_is_done(context), weekday_of_month_fail(missing_next)),
        ]

    def weekday_sunday_zero():
        return context.wrap(context.use("weekday_sunday_zero"), "i8")

    def weekday_monday_one():
        return context.if_(
            context.equal(weekday_sunday_zero(), context.constant(0, "i8")),
            context.constant(7, "i8"),
            weekday_sunday_zero(),
        )

    weekday_of_month = context.sequence(
        _bump(context),
        context.if_(_is_done(context), fail(context.enum(DATE_ERROR, "expected_month_week_weekday"))),
        context.let("month", context.constant_i32(0)),
        *field("month", 2, False, 1, 12, lambda payload: weekday_of_month_fail("month", payload)),
        *dot("expected_dot_after_month", "expected_week_after_month"),
        context.let("week", context.constant_i32(0)),
        *field("week", 1, True, 1, 5, lambda payload: weekday_of_month_fail("week_of_month", payload)),
        *dot("expected_dot_after_week", "expected_day_of_week_after_week"),
        context.let("weekday_sunday_zero", context.constant_i32(0)),
        *field("weekday_sunday_zero", 1, True, 0, 6, lambda payload: weekday_of_month_fail("weekday", payload)),
        context.let("weekday_monday_one", weekday_monday_one()),
        context.yield_(
            label,
            context.enum(
                DAY,
                "weekday_of_month",
                context.new(
                    WEEKDAY_OF_MONTH,
                    month=context.wrap(context.use("month"), "i8"),
                    week=context.wrap(context.use("week"), "i8"),
                    weekday=civil.weekday_of(context, lambda: context.use("weekday_monday_one")),
                ),
            ),
        ),
    )
    return context.block(
        label,
        context.if_(
            _is(context, "J")(lambda: _byte(context)),
            context.sequence(
                _bump(context),
                context.if_(_is_done(context), fail(context.enum(DATE_ERROR, "expected_julian_no_leap"))),
                julian_day("julian_no_leap", 1),
            ),
        ),
        context.if_(_is_digit(context)(lambda: _byte(context)), julian_day("julian_leap", 0)),
        context.if_(_is(context, "M")(lambda: _byte(context)), weekday_of_month),
        fail(context.enum(DATE_ERROR, "unexpected_byte")),
    )


@function(
    "posix_parse_datetime",
    [("text", TEXT), ("position", "i64"), ("end", "bool")],
    PARSED_DAY_TIME,
    fallible=True,
    calls=PARSE_CALLS,
)
def posix_parse_datetime(context):
    """Parses a transition's date and time (`parse_posix_datetime`) at the position `position` of `text`, failing with
    `posix_rule` of the rule error `datetime_start` (`datetime_end` when `end`)."""

    def fail(variant, payload=None):
        return context.yield_("failure", context.enum(DATETIME_ERROR, variant, payload))

    def time_fail(variant, payload=None):
        return fail("time", context.enum(TIME_ERROR, variant, payload))

    time = context.sequence(
        _bump(context),
        context.if_(_is_done(context), fail("expected_time")),
        context.let("sign", context.constant_i32(0)),
        *_optional_sign(context, "sign", lambda variant: time_fail("optional_sign", context.enum(SIGN_ERROR, variant))),
        *_hms(context, "time_magnitude", time_fail, 3, 167, "hour_iana"),
        context.set(context.use("time"), context.multiply(context.use("time_magnitude"), context.use("sign"))),
    )
    parse = [
        *_start(context),
        context.let("day", _date(context, lambda payload: fail("date", payload))),
        context.let("time", context.constant_i32(TIME_DEFAULT)),
        context.if_(_byte_is(context, _is(context, "/")), time),
        _parsed(
            context,
            PARSED_DAY_TIME,
            "day_time",
            context.new(
                DAY_TIME, date=context.use("day"), time=context.new(TRANSITION_TIME, second=context.use("time"))
            ),
        ),
    ]
    return context.sequence(
        context.let("failure", context.block("failure", *parse)),
        context.if_(
            context.parameter("end"),
            context.fail("posix_rule", context.enum(RULE_ERROR, "datetime_end", context.use("failure"))),
        ),
        context.fail("posix_rule", context.enum(RULE_ERROR, "datetime_start", context.use("failure"))),
    )


# --- time zones ---

PARTS = ["posix_parse_abbreviation", "posix_parse_offset", "posix_parse_datetime"]


@function("posix_tz_parse_prefix", [("text", TEXT)], TZ_PREFIX, fallible=True, calls=PARSE_CALLS + PARTS)
def posix_tz_parse_prefix(context):
    """jiff-core's `TimeZone::parse_prefix` (`parse_posix_time_zone`, `parse_posix_dst`, `parse_rule`): the time
    zone at the start of `text` and the length it takes."""

    def part(local, name, second):
        """`name` of the text at the position (its second side when `second`)."""
        return [
            context.let(
                local,
                context.call(name, context.parameter("text"), _position(context), context.constant(second, "bool")),
            ),
            context.set(_position(context), context.get(context.use(local), "position")),
        ]

    def tz(dst):
        return context.return_(
            context.new(
                TZ_PREFIX,
                tz=context.new(
                    TZ,
                    std_abbrev=context.get(context.use("std_abbrev"), "text"),
                    std_offset=context.new(OFFSET, seconds=context.get(context.use("std_offset"), "value")),
                    dst=dst,
                ),
                length=_position(context),
            )
        )

    has_dst = _byte_is(
        context, lambda byte_value: context.or_(_is_alpha(context)(byte_value), _is(context, "<")(byte_value))
    )
    dst_offset = context.sequence(
        *part("dst_offset", "posix_parse_offset", True),
        context.set(context.use("dst_seconds"), context.get(context.use("dst_offset"), "value")),
        context.if_(_is_done(context), context.fail("posix_found_dst_no_rule_with_offset")),
    )
    rule = context.new(
        RULE, start=context.get(context.use("start"), "day_time"), end=context.get(context.use("end"), "day_time")
    )
    dst = context.new(
        DST,
        abbrev=context.get(context.use("dst_abbrev"), "text"),
        offset=context.new(OFFSET, seconds=context.use("dst_seconds")),
        rule=rule,
    )
    return context.sequence(
        context.let("position", context.constant_i64(0)),
        context.let("length", context.call("text_length", context.parameter("text"))),
        context.if_(_is_done(context), context.fail("posix_empty")),
        *part("std_abbrev", "posix_parse_abbreviation", False),
        *part("std_offset", "posix_parse_offset", False),
        context.if_(context.not_(has_dst), tz(context.none(option(DST)))),
        *part("dst_abbrev", "posix_parse_abbreviation", True),
        context.if_(_is_done(context), context.fail("posix_found_dst_no_rule")),
        # the default: an hour ahead of standard time (parsed offsets are at most 24:59:59, so it fits)
        context.let(
            "dst_seconds", context.add(context.get(context.use("std_offset"), "value"), context.constant_i32(3600))
        ),
        context.if_(context.not_equal(_byte(context), byte(context, ",")), dst_offset),
        context.if_(
            context.not_equal(_byte(context), byte(context, ",")), context.fail("posix_expected_comma_after_dst")
        ),
        _bump(context),
        context.if_(_is_done(context), context.fail("posix_found_end_after_comma")),
        *part("start", "posix_parse_datetime", False),
        context.if_(
            context.not_(_byte_is(context, _is(context, ","))),
            context.fail("posix_rule", context.enum(RULE_ERROR, "expected_end")),
        ),
        _bump(context),
        context.if_(_is_done(context), context.fail("posix_rule", context.enum(RULE_ERROR, "expected_end"))),
        *part("end", "posix_parse_datetime", True),
        tz(context.some(option(DST), dst)),
    )


@function("posix_tz_parse", [("text", TEXT)], TZ, fallible=True, calls=["text_length", "posix_tz_parse_prefix"])
def posix_tz_parse(context):
    """jiff-core's `TimeZone::parse` (jiff's `TimeZone::posix`): the whole of `text` is one time zone."""
    return context.sequence(
        context.let("prefix", context.call("posix_tz_parse_prefix", context.parameter("text"))),
        context.if_(
            context.not_equal(
                context.get(context.use("prefix"), "length"), context.call("text_length", context.parameter("text"))
            ),
            context.fail("posix_found_remaining"),
        ),
        context.return_(context.get(context.use("prefix"), "tz")),
    )


# --- the printer (jiff's `print_posix_time_zone`) ---


def _print(context, name, *args):
    """The statement calling the printer `name` with `args` and the sink `sink`."""
    return context.sequence(context.call(name, *args, context.parameter("sink")), context.sequence())


@function(
    "posix_print_abbreviation",
    [("abbrev", TEXT), ("sink", SINK)],
    "i64",
    calls=["text_length", "text_byte", "text_print", "sink_push", "sink_length"],
)
def posix_print_abbreviation(context):
    """An abbreviation, quoted (`<...>`) when it holds a `+` or a `-`."""

    def abbreviation_byte():
        return context.call("text_byte", context.parameter("abbrev"), context.use("i"))

    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("abbrev"))),
        context.let("quote", context.constant(False, "bool")),
        context.let("i", context.constant_i64(0)),
        context.loop(
            "bytes",
            context.if_(context.greater_or_equal(context.use("i"), context.use("length")), context.break_("bytes")),
            context.if_(
                context.or_(_is(context, "+")(abbreviation_byte), _is(context, "-")(abbreviation_byte)),
                context.set(context.use("quote"), context.constant(True, "bool")),
            ),
            context.set(context.use("i"), context.add(context.use("i"), context.constant_i64(1))),
        ),
        context.if_(context.use("quote"), push(context, "sink", "<")),
        _print(context, "text_print", context.parameter("abbrev")),
        context.if_(context.use("quote"), push(context, "sink", ">")),
        done(context, "sink"),
    )


@function(
    "posix_print_seconds",
    [("second", "i32"), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "sink_push", "sink_length"],
)
def posix_print_seconds(context):
    """`print_posix_time_offset_seconds`: the magnitude of `second` as `h[:mm[:ss]]`."""

    def absolute():
        return context.use("absolute")

    return context.sequence(
        context.let("absolute", context.wrap(context.parameter("second"), "i64")),
        context.if_(
            context.less(absolute(), context.constant_i64(0)), context.set(absolute(), context.negate(absolute()))
        ),
        context.let(
            "minute", context.remainder(context.divide(absolute(), context.constant_i64(60)), context.constant_i64(60))
        ),
        context.let("second", context.remainder(absolute(), context.constant_i64(60))),
        _print(
            context, "text_print_int", context.divide(absolute(), context.constant_i64(3600)), context.constant(1, "i8")
        ),
        context.if_(
            context.or_(
                context.not_equal(context.use("minute"), context.constant_i64(0)),
                context.not_equal(context.use("second"), context.constant_i64(0)),
            ),
            context.sequence(
                push(context, "sink", ":"),
                _print(context, "text_print_int", context.use("minute"), context.constant(2, "i8")),
                context.if_(
                    context.not_equal(context.use("second"), context.constant_i64(0)),
                    context.sequence(
                        push(context, "sink", ":"),
                        _print(context, "text_print_int", context.use("second"), context.constant(2, "i8")),
                    ),
                ),
            ),
        ),
        done(context, "sink"),
    )


@function(
    "posix_print_day_time",
    [("day_time", DAY_TIME), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "posix_print_seconds", "weekday_to_sunday_zero", "sink_push", "sink_length"],
)
def posix_print_day_time(context):
    """`print_posix_day_time`: the day, then the time unless it is the default (`/` and the time, `-` first when
    it is negative)."""

    def day():
        return context.get(context.parameter("day_time"), "date")

    def second():
        return context.get(context.parameter("day_time"), "time", "second")

    def print_one_digit(number):
        return _print(context, "text_print_int", context.wrap(number, "i64"), context.constant(1, "i8"))

    def weekday_of_month_field(field):
        return context.get(context.use("day_payload"), field)

    return context.sequence(
        context.match(
            day(),
            [
                (
                    "julian_one",
                    context.sequence(push(context, "sink", "J"), print_one_digit(context.use("day_payload"))),
                ),
                ("julian_zero", print_one_digit(context.use("day_payload"))),
                (
                    "weekday_of_month",
                    context.sequence(
                        push(context, "sink", "M"),
                        print_one_digit(weekday_of_month_field("month")),
                        push(context, "sink", "."),
                        print_one_digit(weekday_of_month_field("week")),
                        push(context, "sink", "."),
                        print_one_digit(context.call("weekday_to_sunday_zero", weekday_of_month_field("weekday"))),
                    ),
                ),
            ],
            bind="day_payload",
        ),
        context.if_(
            context.not_equal(second(), context.constant_i32(TIME_DEFAULT)),
            context.sequence(
                push(context, "sink", "/"),
                context.if_(context.less(second(), context.constant_i32(0)), push(context, "sink", "-")),
                _print(context, "posix_print_seconds", second()),
            ),
        ),
        done(context, "sink"),
    )


def _print_offset(context, offset):
    """Statements printing the offset `offset()` (POSIX's backwards sign: `-` when it is positive)."""
    return [
        context.if_(
            context.greater(context.get(offset(), "seconds"), context.constant_i32(0)), push(context, "sink", "-")
        ),
        _print(context, "posix_print_seconds", context.get(offset(), "seconds")),
    ]


@function(
    "posix_tz_to_string",
    [("tz", TZ), ("sink", SINK)],
    "i64",
    calls=["posix_print_abbreviation", "posix_print_seconds", "posix_print_day_time", "sink_push", "sink_length"],
)
def posix_tz_to_string(context):
    """jiff's `Display` of a POSIX time zone (`print_posix_time_zone`): the DST offset only when it isn't the
    default (an hour ahead of standard time, when that is an offset)."""

    def std():
        return context.get(context.parameter("tz"), "std_offset", "seconds")

    def dst_field(*fields):
        return context.get(context.use("dst"), *fields)

    default = context.and_(
        context.less_or_equal(
            context.add(std(), context.constant_i32(3600)), context.constant_i32(OFFSET_TOTAL_SECONDS_MAX)
        ),
        context.equal(dst_field("offset", "seconds"), context.add(std(), context.constant_i32(3600))),
    )
    dst = context.sequence(
        _print(context, "posix_print_abbreviation", dst_field("abbrev")),
        context.if_(context.not_(default), context.sequence(*_print_offset(context, lambda: dst_field("offset")))),
        push(context, "sink", ","),
        _print(context, "posix_print_day_time", dst_field("rule", "start")),
        push(context, "sink", ","),
        _print(context, "posix_print_day_time", dst_field("rule", "end")),
    )
    return context.sequence(
        _print(context, "posix_print_abbreviation", context.get(context.parameter("tz"), "std_abbrev")),
        *_print_offset(context, lambda: context.get(context.parameter("tz"), "std_offset")),
        context.match(
            context.get(context.parameter("tz"), "dst"), [("some", dst), ("none", context.sequence())], bind="dst"
        ),
        done(context, "sink"),
    )


# --- evaluation (jiff-core's `TimeZone::to_offset`, `to_offset_info`, `to_ambiguous_timestamp`, transitions) ---

DST_KIND = enum("dst", "no", "yes")
OFFSET_INFO = struct("time_zone_offset_info", ("offset", OFFSET), ("abbreviation", TEXT), ("dst", DST_KIND))
TRANSITION = struct(
    "time_zone_transition", ("timestamp", TIMESTAMP), ("offset", OFFSET), ("abbreviation", TEXT), ("dst", DST_KIND)
)
AMBIGUOUS_PAIR = struct("ambiguous_offset_pair", ("before", OFFSET), ("after", OFFSET))
AMBIGUOUS = enum("ambiguous_offset", ("unambiguous", OFFSET), ("gap", AMBIGUOUS_PAIR), ("fold", AMBIGUOUS_PAIR))
# jiff-core's `DstInfo`: the DST range of a year (start inclusive, end exclusive; start may be after end)
DST_INFO = struct("posix_dst_info", ("start", DATETIME), ("end", DATETIME))
OPTION_DATE, OPTION_DATETIME, OPTION_TIMESTAMP, OPTION_TRANSITION = (
    option(DATE),
    option(DATETIME),
    option(TIMESTAMP),
    option(TRANSITION),
)


def _civil_date(context, year, month, day):
    return context.new(DATE, year=year, month=context.constant(month, "i8"), day=context.constant(day, "i8"))


def _civil_time(context, hour, minute, second, nanosecond):
    return context.new(
        TIME,
        hour=context.constant(hour, "i8"),
        minute=context.constant(minute, "i8"),
        second=context.constant(second, "i8"),
        subsec_nanosecond=context.constant_i32(nanosecond),
    )


def _year_min(context, year):
    """The first datetime of the year `year()`."""
    return context.new(DATETIME, date=_civil_date(context, year(), 1, 1), time=_civil_time(context, 0, 0, 0, 0))


def _year_max(context, year):
    """The last datetime of the year `year()`."""
    return context.new(
        DATETIME, date=_civil_date(context, year(), 12, 31), time=_civil_time(context, 23, 59, 59, 999_999_999)
    )


def _div_euclid(context, name, days, modulus):
    """Statements binding the i64 locals `days` and `name` (which holds an i64) to `name`'s `div_euclid(m)` and
    `rem_euclid(m)`."""
    return [
        context.let(days, context.divide(context.use(name), context.constant_i64(modulus))),
        context.set(context.use(name), context.remainder(context.use(name), context.constant_i64(modulus))),
        context.if_(
            context.less(context.use(name), context.constant_i64(0)),
            context.sequence(
                context.set(context.use(name), context.add(context.use(name), context.constant_i64(modulus))),
                context.set(context.use(days), context.subtract(context.use(days), context.constant_i64(1))),
            ),
        ),
    ]


def _epoch(context, date):
    return context.wrap(context.call("date_to_unix_epoch_day", date), "i64")


def _from_epoch(context, day):
    return context.call("date_from_unix_epoch_day", context.wrap(day, "i32"))


def _outside_dates(context, day):
    """A bool: the epoch day `day()` (an i64) lies outside the dates (`Date::MIN..=Date::MAX`, the Unix epoch days)."""
    return context.not_(context.in_bounds(day, "unix_epoch_days"))


@function("posix_datetime_less", [("left", DATETIME), ("right", DATETIME)], "bool")
def posix_datetime_less(context):
    """`left < right` (datetimes order by their date, then their time)."""
    statements = []
    for part, field in [("date", "year"), ("date", "month"), ("date", "day")] + [
        ("time", field_name) for field_name in ["hour", "minute", "second", "subsec_nanosecond"]
    ]:
        left, right = (lambda: context.get(context.parameter("left"), part, field)), (
            lambda: context.get(context.parameter("right"), part, field)
        )
        statements += [
            context.if_(context.less(left(), right()), context.return_(context.constant(True, "bool"))),
            context.if_(context.greater(left(), right()), context.return_(context.constant(False, "bool"))),
        ]
    return context.sequence(*statements, context.return_(context.constant(False, "bool")))


@function(
    "posix_datetime_checked_add_seconds",
    [("datetime", DATETIME), ("seconds", "i32")],
    OPTION_DATETIME,
    calls=["ts_time_to_second", "ts_time_from_second", "date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def posix_datetime_checked_add_seconds(context):
    """jiff-core's `DateTime::checked_add_seconds`, its error as none: the date leaves the dates."""

    def datetime_field(*fields):
        return context.get(context.parameter("datetime"), *fields)

    def time_field(field):
        return context.get(context.use("time"), field)

    return context.sequence(
        context.let(
            "second",
            context.add(
                context.wrap(context.call("ts_time_to_second", datetime_field("time")), "i64"),
                context.wrap(context.parameter("seconds"), "i64"),
            ),
        ),
        *_div_euclid(context, "second", "days", 86400),
        context.let("day", context.add(_epoch(context, datetime_field("date")), context.use("days"))),
        context.if_(
            _outside_dates(context, lambda: context.use("day")), context.return_(context.none(OPTION_DATETIME))
        ),
        context.let("time", context.call("ts_time_from_second", context.wrap(context.use("second"), "i32"))),
        context.return_(
            context.some(
                OPTION_DATETIME,
                context.new(
                    DATETIME,
                    date=_from_epoch(context, context.use("day")),
                    time=context.new(
                        TIME,
                        hour=time_field("hour"),
                        minute=time_field("minute"),
                        second=time_field("second"),
                        subsec_nanosecond=datetime_field("time", "subsec_nanosecond"),
                    ),
                ),
            )
        ),
    )


@function(
    "posix_datetime_saturating_add_seconds",
    [("datetime", DATETIME), ("seconds", "i32")],
    DATETIME,
    calls=["posix_datetime_checked_add_seconds"],
)
def posix_datetime_saturating_add_seconds(context):
    """jiff-core's `DateTime::saturating_add_seconds`: `DateTime::MIN` or `MAX` when the sum leaves the dates."""

    def year(year_value):
        return lambda: context.constant(year_value, "i16")

    saturated = context.if_(
        context.less(context.parameter("seconds"), context.constant_i32(0)),
        _year_min(context, year(-9999)),
        _year_max(context, year(9999)),
    )
    return context.return_(
        context.match(
            context.call(
                "posix_datetime_checked_add_seconds", context.parameter("datetime"), context.parameter("seconds")
            ),
            [("some", context.use("sum")), ("none", saturated)],
            bind="sum",
        )
    )


@function(
    "posix_datetime_to_timestamp_utc",
    [("datetime", DATETIME)],
    OPTION_TIMESTAMP,
    calls=["date_to_unix_epoch_day", "ts_time_to_second"],
)
def posix_datetime_to_timestamp_utc(context):
    """jiff-core's `DateTime::to_timestamp(Offset::UTC)`, its error as none (outside the timestamps)."""

    def datetime_field(*fields):
        return context.get(context.parameter("datetime"), *fields)

    sec, nanosecond = (lambda: context.use("second")), (lambda: context.use("nanosecond"))
    return context.sequence(
        context.let(
            "second",
            context.add(
                context.multiply(_epoch(context, datetime_field("date")), context.constant_i64(86400)),
                context.wrap(context.call("ts_time_to_second", datetime_field("time")), "i64"),
            ),
        ),
        context.let("nanosecond", datetime_field("time", "subsec_nanosecond")),
        context.if_(
            context.and_(
                context.less(sec(), context.constant_i64(0)), context.not_equal(nanosecond(), context.constant_i32(0))
            ),
            context.sequence(
                context.set(sec(), context.add(sec(), context.constant_i64(1))),
                context.set(nanosecond(), context.subtract(nanosecond(), context.constant_i32(1_000_000_000))),
            ),
        ),
        context.if_(
            context.not_(context.in_bounds(sec, "unix_epoch_seconds")), context.return_(context.none(OPTION_TIMESTAMP))
        ),
        context.return_(context.some(OPTION_TIMESTAMP, context.new(TIMESTAMP, second=sec(), nanosecond=nanosecond()))),
    )


@function(
    "posix_day_to_date",
    [("day", DAY), ("year", "i16")],
    OPTION_DATE,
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
def posix_day_to_date(context):
    """jiff-core's `Day::to_date`: none for a zero-based Julian day 365 of a year without one."""

    def year():
        return context.parameter("year")

    def day_number():
        return context.wrap(context.use("day_payload"), "i64")

    def weekday_of_month_field(field):
        return context.get(context.use("day_payload"), field)

    def monday_zero(weekday):
        return context.wrap(context.call("weekday_to_monday_zero", weekday), "i64")

    def modulo_7(value):
        return context.remainder(
            context.add(context.remainder(value, context.constant_i64(7)), context.constant_i64(7)),
            context.constant_i64(7),
        )

    def first():
        return _epoch(
            context,
            context.new(DATE, year=year(), month=weekday_of_month_field("month"), day=context.constant(1, "i8")),
        )

    def first_weekday():
        return monday_zero(context.call("unix_epoch_day_weekday", context.wrap(first(), "i32")))

    def last():
        return context.subtract(
            context.add(
                first(), context.wrap(context.call("days_in_month", year(), weekday_of_month_field("month")), "i64")
            ),
            context.constant_i64(1),
        )

    def last_weekday():
        return monday_zero(context.call("unix_epoch_day_weekday", context.wrap(last(), "i32")))

    # the last weekday of the month (week 5), else the `week`th
    last_of = context.subtract(
        last(), modulo_7(context.subtract(last_weekday(), monday_zero(weekday_of_month_field("weekday"))))
    )
    nth = context.add(
        context.add(
            first(), modulo_7(context.subtract(monday_zero(weekday_of_month_field("weekday")), first_weekday()))
        ),
        context.multiply(
            context.subtract(context.wrap(weekday_of_month_field("week"), "i64"), context.constant_i64(1)),
            context.constant_i64(7),
        ),
    )
    leap_skip = context.if_(
        context.and_(
            context.call("is_leap_year", year()), context.greater_or_equal(day_number(), context.constant_i64(60))
        ),
        context.constant_i64(0),
        context.constant_i64(-1),
    )
    return context.sequence(
        context.let("january_first", _epoch(context, _civil_date(context, year(), 1, 1))),
        context.return_(
            context.match(
                context.parameter("day"),
                [
                    (
                        "julian_one",
                        context.some(
                            OPTION_DATE,
                            _from_epoch(
                                context, context.add(context.add(context.use("january_first"), day_number()), leap_skip)
                            ),
                        ),
                    ),
                    (
                        "julian_zero",
                        context.if_(
                            context.greater_or_equal(
                                day_number(), context.wrap(context.call("days_in_year", year()), "i64")
                            ),
                            context.none(OPTION_DATE),
                            context.some(
                                OPTION_DATE,
                                _from_epoch(context, context.add(context.use("january_first"), day_number())),
                            ),
                        ),
                    ),
                    (
                        "weekday_of_month",
                        context.some(
                            OPTION_DATE,
                            _from_epoch(
                                context,
                                context.if_(
                                    context.equal(weekday_of_month_field("week"), context.constant(5, "i8")),
                                    last_of,
                                    nth,
                                ),
                            ),
                        ),
                    ),
                ],
                bind="day_payload",
            )
        ),
    )


@function(
    "posix_day_time_to_datetime",
    [("day_time", DAY_TIME), ("year", "i16"), ("offset", "i32")],
    DATETIME,
    calls=["posix_day_to_date", "date_to_unix_epoch_day", "date_from_unix_epoch_day", "ts_time_from_second"],
)
def posix_day_time_to_datetime(context):
    """jiff-core's `DayTime::to_datetime`: the transition in the year `year` with the offset `offset` (its seconds)
    subtracted, kept within the year (its first or last datetime)."""

    def year():
        return context.parameter("year")

    def date():
        return context.use("rule_date")

    on_date = context.sequence(
        context.let(
            "second",
            context.subtract(
                context.wrap(context.get(context.parameter("day_time"), "time", "second"), "i64"),
                context.wrap(context.parameter("offset"), "i64"),
            ),
        ),
        context.let("negative", context.less(context.use("second"), context.constant_i64(0))),
        *_div_euclid(context, "second", "days", 86400),
        context.let("day", context.add(_epoch(context, date()), context.use("days"))),
        context.if_(
            _outside_dates(context, lambda: context.use("day")),
            context.return_(context.if_(context.use("negative"), _year_min(context, year), _year_max(context, year))),
        ),
        context.let("date", _from_epoch(context, context.use("day"))),
        context.if_(
            context.less(context.get(context.use("date"), "year"), year()), context.return_(_year_min(context, year))
        ),
        context.if_(
            context.greater(context.get(context.use("date"), "year"), year()), context.return_(_year_max(context, year))
        ),
        context.return_(
            context.new(
                DATETIME,
                date=context.use("date"),
                time=context.call("ts_time_from_second", context.wrap(context.use("second"), "i32")),
            )
        ),
    )
    return context.sequence(
        context.match(
            context.call("posix_day_to_date", context.get(context.parameter("day_time"), "date"), year()),
            [("some", on_date), ("none", context.return_(_year_max(context, year)))],
            bind="rule_date",
        ),
    )


def _less(context, left, right):
    return context.call("posix_datetime_less", left, right)


@function(
    "posix_dst_info_utc",
    [("dst", DST), ("std_offset", OFFSET), ("year", "i16")],
    DST_INFO,
    calls=["posix_day_time_to_datetime", "posix_datetime_saturating_add_seconds"],
)
def posix_dst_info_utc(context):
    """jiff-core's `TimeZone::dst_info_utc`: the year's DST range in UTC (starting from standard time, ending from
    DST), DST all year when it starts on January 1 at midnight and standard time can't occur before the year ends."""

    def std():
        return context.get(context.parameter("std_offset"), "seconds")

    def rule(field):
        return context.get(context.parameter("dst"), "rule", field)

    def start(*fields):
        return context.get(context.use("start"), *fields)

    midnight = context.and_(
        context.and_(
            context.equal(start("time", "hour"), context.constant(0, "i8")),
            context.equal(start("time", "minute"), context.constant(0, "i8")),
        ),
        context.and_(
            context.equal(start("time", "second"), context.constant(0, "i8")),
            context.equal(start("time", "subsec_nanosecond"), context.constant_i32(0)),
        ),
    )
    starts_january_first = context.and_(
        context.equal(start("date", "month"), context.constant(1, "i8")),
        context.equal(start("date", "day"), context.constant(1, "i8")),
    )
    return context.sequence(
        context.let(
            "start", context.call("posix_day_time_to_datetime", rule("start"), context.parameter("year"), std())
        ),
        context.let(
            "end",
            context.call(
                "posix_day_time_to_datetime",
                rule("end"),
                context.parameter("year"),
                context.get(context.parameter("dst"), "offset", "seconds"),
            ),
        ),
        # the end reread with the standard offset
        context.let("end_std", context.call("posix_datetime_saturating_add_seconds", context.use("end"), std())),
        context.if_(
            context.and_(
                context.and_(starts_january_first, midnight),
                context.not_equal(context.parameter("year"), context.get(context.use("end_std"), "date", "year")),
            ),
            context.return_(
                context.new(
                    DST_INFO, start=context.use("start"), end=_year_max(context, lambda: context.parameter("year"))
                )
            ),
        ),
        context.return_(context.new(DST_INFO, start=context.use("start"), end=context.use("end"))),
    )


@function("posix_dst_info_wall", [("dst", DST), ("year", "i16")], DST_INFO, calls=["posix_day_time_to_datetime"])
def posix_dst_info_wall(context):
    """jiff-core's `TimeZone::dst_info_wall`: the year's DST range in wall clock time."""

    def rule(field):
        return context.get(context.parameter("dst"), "rule", field)

    def at(field):
        return context.call(
            "posix_day_time_to_datetime", rule(field), context.parameter("year"), context.constant_i32(0)
        )

    return context.return_(context.new(DST_INFO, start=at("start"), end=at("end")))


@function("posix_dst_info_in_dst", [("info", DST_INFO), ("datetime", DATETIME)], "bool", calls=["posix_datetime_less"])
def posix_dst_info_in_dst(context):
    """jiff-core's `DstInfo::in_dst`."""
    start, end, datetime = (
        (lambda: context.get(context.parameter("info"), "start")),
        (lambda: context.get(context.parameter("info"), "end")),
        (lambda: context.parameter("datetime")),
    )
    return context.return_(
        context.if_(
            context.not_(_less(context, end(), start())),
            context.and_(context.not_(_less(context, datetime(), start())), _less(context, datetime(), end())),
            context.not_(
                context.and_(context.not_(_less(context, datetime(), end())), _less(context, datetime(), start()))
            ),
        )
    )


@function("posix_dst_info_ordered", [("info", DST_INFO)], DST_INFO, calls=["posix_datetime_less"])
def posix_dst_info_ordered(context):
    """jiff-core's `DstInfo::ordered`: the range's earlier datetime as `start`, its later as `end`."""
    start, end = (lambda: context.get(context.parameter("info"), "start")), (
        lambda: context.get(context.parameter("info"), "end")
    )
    return context.return_(
        context.if_(
            context.not_(_less(context, end(), start())),
            context.new(DST_INFO, start=start(), end=end()),
            context.new(DST_INFO, start=end(), end=start()),
        )
    )


def _std(context):
    return context.get(context.parameter("tz"), "std_offset")


def _utc(context):
    return context.new(OFFSET, seconds=context.constant_i32(0))


def _utc_info(context):
    """Statements binding `dt` (the parameter `timestamp` in UTC) and `info` (the DST range of its year, of the DST
    `dst` bound by a match)."""
    return [
        context.let("dt", context.call("timestamp_to_datetime", context.parameter("timestamp"), _utc(context))),
        context.let(
            "info",
            context.call(
                "posix_dst_info_utc", context.use("dst"), _std(context), context.get(context.use("dt"), "date", "year")
            ),
        ),
    ]


def _in_dst_utc(context):
    """`_utc_info`, then `in_dst`: the DST is in effect at the timestamp."""
    return _utc_info(context) + [
        context.let("in_dst", context.call("posix_dst_info_in_dst", context.use("info"), context.use("dt")))
    ]


UTC_CALLS = ["timestamp_to_datetime", "posix_dst_info_utc", "posix_dst_info_in_dst"]


def _by_dst(context, dst_value, std_value):
    """Returns `dst_value()` when DST is in effect at the parameter `timestamp`, else `std_value()`."""
    dst = context.sequence(
        *_in_dst_utc(context), context.return_(context.if_(context.use("in_dst"), dst_value(), std_value()))
    )
    return context.match(
        context.get(context.parameter("tz"), "dst"), [("some", dst), ("none", context.return_(std_value()))], bind="dst"
    )


@function("posix_tz_to_offset", [("tz", TZ), ("timestamp", TIMESTAMP)], OFFSET, calls=UTC_CALLS)
def posix_tz_to_offset(context):
    """jiff-core's `TimeZone::to_offset`."""
    return _by_dst(context, lambda: context.get(context.use("dst"), "offset"), lambda: _std(context))


def _info(context, kind, offset, abbreviation, struct_=OFFSET_INFO, **fields):
    return context.new(struct_, offset=offset, abbreviation=abbreviation, dst=context.enum(DST_KIND, kind), **fields)


def _std_info(context, struct_=OFFSET_INFO, **fields):
    return _info(context, "no", _std(context), context.get(context.parameter("tz"), "std_abbrev"), struct_, **fields)


def _dst_info(context, struct_=OFFSET_INFO, **fields):
    return _info(
        context,
        "yes",
        context.get(context.use("dst"), "offset"),
        context.get(context.use("dst"), "abbrev"),
        struct_,
        **fields,
    )


@function("posix_tz_to_offset_info", [("tz", TZ), ("timestamp", TIMESTAMP)], OFFSET_INFO, calls=UTC_CALLS)
def posix_tz_to_offset_info(context):
    """jiff-core's `TimeZone::to_offset_info` (jiff's `TimeZoneOffsetInfo`)."""
    return _by_dst(context, lambda: _dst_info(context), lambda: _std_info(context))


@function(
    "posix_tz_to_ambiguous_offset",
    [("tz", TZ), ("datetime", DATETIME)],
    AMBIGUOUS,
    calls=[
        "posix_dst_info_wall",
        "posix_dst_info_in_dst",
        "posix_datetime_saturating_add_seconds",
        "posix_datetime_less",
    ],
)
def posix_tz_to_ambiguous_offset(context):
    """jiff-core's `TimeZone::to_ambiguous_timestamp(..).offset()` (jiff's `AmbiguousOffset` of a civil datetime):
    a positive DST difference makes a gap at DST's start and a fold at its end, a negative one the reverse."""

    def datetime():
        return context.parameter("datetime")

    def std():
        return _std(context)

    def dst():
        return context.get(context.use("dst"), "offset")

    def info(field):
        return context.get(context.use("info"), field)

    def sat(at, secs):
        return context.call("posix_datetime_saturating_add_seconds", at, secs)

    def diff():
        return context.use("diff")

    def within(lo, hi):
        """`lo() <= datetime < hi()`."""
        return context.and_(context.not_(_less(context, datetime(), lo())), _less(context, datetime(), hi()))

    def unambiguous(offset):
        return context.return_(context.enum(AMBIGUOUS, "unambiguous", offset))

    def pair(kind, before, after):
        return context.return_(context.enum(AMBIGUOUS, kind, context.new(AMBIGUOUS_PAIR, before=before, after=after)))

    behind = context.sequence(
        context.if_(context.use("in_dst"), unambiguous(dst())),
        context.let("fold_start", sat(info("start"), diff())),
        context.let("gap_end", sat(info("end"), context.negate(diff()))),
        context.if_(within(lambda: context.use("fold_start"), lambda: info("start")), pair("fold", std(), dst())),
        context.if_(within(lambda: info("end"), lambda: context.use("gap_end")), pair("gap", dst(), std())),
        unambiguous(std()),
    )
    ahead = context.sequence(
        context.if_(context.not_(context.use("in_dst")), unambiguous(std())),
        context.let("gap_end", sat(info("start"), diff())),
        context.let("fold_start", sat(info("end"), context.negate(diff()))),
        context.if_(within(lambda: info("start"), lambda: context.use("gap_end")), pair("gap", std(), dst())),
        context.if_(within(lambda: context.use("fold_start"), lambda: info("end")), pair("fold", dst(), std())),
        unambiguous(dst()),
    )
    some = context.sequence(
        context.let(
            "info", context.call("posix_dst_info_wall", context.use("dst"), context.get(datetime(), "date", "year"))
        ),
        context.let("diff", context.subtract(context.get(dst(), "seconds"), context.get(std(), "seconds"))),
        context.if_(context.equal(diff(), context.constant_i32(0)), unambiguous(std())),
        context.let("in_dst", context.call("posix_dst_info_in_dst", context.use("info"), datetime())),
        context.if_(context.less(diff(), context.constant_i32(0)), behind),
        ahead,
    )
    return context.match(
        context.get(context.parameter("tz"), "dst"), [("some", some), ("none", unambiguous(std()))], bind="dst"
    )


TRANSITION_CALLS = UTC_CALLS + ["posix_dst_info_ordered", "posix_datetime_less", "posix_datetime_to_timestamp_utc"]


def _transition(context, at, info):
    """Returns the transition at the UTC datetime `at()` with the DST range `info()` (none outside the
    timestamps)."""
    at_datetime = context.call("timestamp_to_datetime", context.use("transition_timestamp"), _utc(context))
    in_dst = context.call("posix_dst_info_in_dst", info(), at_datetime)
    found = context.some(
        OPTION_TRANSITION,
        context.if_(
            in_dst,
            _dst_info(context, TRANSITION, timestamp=context.use("transition_timestamp")),
            _std_info(context, TRANSITION, timestamp=context.use("transition_timestamp")),
        ),
    )
    return context.return_(
        context.match(
            context.call("posix_datetime_to_timestamp_utc", at()),
            [("some", found), ("none", context.none(OPTION_TRANSITION))],
            bind="transition_timestamp",
        )
    )


def _transition_function(name, before):
    """jiff-core's `TimeZone::previous_transition` (`before`) or `next_transition`: the transition nearest the
    timestamp on that side of it, looked for in its year (UTC) and then the year before (after)."""

    @function(name, [("tz", TZ), ("timestamp", TIMESTAMP)], OPTION_TRANSITION, calls=TRANSITION_CALLS)
    def gen(context):
        def datetime():
            return context.use("dt")

        def option_field(field):
            return context.get(context.use("ordered"), field)

        def year():
            return context.get(datetime(), "date", "year")

        if before:
            # previous: the later if before the timestamp, else the earlier if before it, else last year's later
            other = context.not_(_less(context, option_field("start"), datetime()))
            edge, step, near, far, other_edge = -9999, -1, "end", "start", "end"
            first = _less(context, option_field(near), datetime())
            second = _less(context, option_field(far), datetime())
        else:
            # next: the earlier if after the timestamp, else the later if after it, else next year's earlier
            other = context.not_(_less(context, datetime(), option_field("end")))
            edge, step, near, far, other_edge = 9999, 1, "start", "end", "start"
            first = _less(context, datetime(), option_field(near))
            second = _less(context, datetime(), option_field(far))
        other_info = context.call(
            "posix_dst_info_utc", context.use("dst"), _std(context), context.add(year(), context.constant(step, "i16"))
        )
        at = context.if_(
            first,
            option_field(near),
            context.if_(
                second,
                option_field(far),
                context.get(context.call("posix_dst_info_ordered", context.use("transition_info")), other_edge),
            ),
        )
        some = context.sequence(
            *_utc_info(context),
            context.let("ordered", context.call("posix_dst_info_ordered", context.use("info"))),
            context.let("other_year", other),
            context.if_(
                context.and_(context.use("other_year"), context.equal(year(), context.constant(edge, "i16"))),
                context.return_(context.none(OPTION_TRANSITION)),
            ),
            context.let("transition_info", context.if_(context.use("other_year"), other_info, context.use("info"))),
            context.let("at", at),
            _transition(context, lambda: context.use("at"), lambda: context.use("transition_info")),
        )
        return context.match(
            context.get(context.parameter("tz"), "dst"),
            [("some", some), ("none", context.return_(context.none(OPTION_TRANSITION)))],
            bind="dst",
        )


_transition_function("posix_tz_previous_transition", True)
_transition_function("posix_tz_next_transition", False)


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


def _ascii_alpha(character):
    return ("a" <= character <= "z") or ("A" <= character <= "Z")


def tz_of(text):
    """The `posix_tz` JSON value of the valid POSIX TZ string `s` (a parser for writing cases: the oracle checks
    jiff-core parses `s` to the same time zone, `ptz`)."""
    position = [0]

    def peek():
        return text[position[0]] if position[0] < len(text) else None

    def take(count=1):
        out = text[position[0] : position[0] + count]
        position[0] += count
        return out

    def abbreviation():
        if peek() == "<":
            end = text.index(">", position[0])
            out = text[position[0] + 1 : end]
            position[0] = end + 1
            return out
        start = position[0]
        while peek() is not None and _ascii_alpha(peek()):
            take()
        return text[start : position[0]]

    def number():
        start = position[0]
        while peek() is not None and peek().isdigit():
            take()
        return int(text[start : position[0]])

    def hms():
        sign = 1
        if peek() in ("+", "-"):
            sign = -1 if take() == "-" else 1
        seconds = number() * 3600
        if peek() == ":":
            take()
            seconds += int(take(2)) * 60
            if peek() == ":":
                take()
                seconds += int(take(2))
        return sign * seconds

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
            weekday = int(take())
            date = {"weekday_of_month": {"month": month, "week": week, "weekday": WEEKDAYS[(weekday + 6) % 7]}}
        else:
            date = {"julian_zero": number()}
        second = TIME_DEFAULT
        if peek() == "/":
            take()
            second = hms()
        return {"date": date, "time": {"second": second}}

    std_abbrev = abbreviation()
    std_offset = -hms()
    out = {"std_abbrev": std_abbrev, "std_offset": {"seconds": std_offset}, "dst": {"none": None}}
    if peek() is not None:
        dst_abbrev = abbreviation()
        offset = std_offset + 3600
        if peek() != ",":
            offset = -hms()
        assert take() == ","
        start = day_time()
        assert take() == ","
        end = day_time()
        rule = {"start": start, "end": end}
        out["dst"] = {"some": {"abbrev": dst_abbrev, "offset": {"seconds": offset}, "rule": rule}}
    assert position[0] == len(text), text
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
for _text in VALID:
    case("posix_tz_parse", _text)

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
for _text in INVALID:
    case("posix_tz_parse", _text)

for _text in [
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
    case("posix_tz_parse_prefix", _text)


def tz_text(tz):
    """jiff's printing of the `posix_tz` JSON value `tz` (what the oracle checks jiff-core parses back)."""

    def abbreviation(abbreviation):
        return "<" + abbreviation + ">" if ("+" in abbreviation or "-" in abbreviation) else abbreviation

    def seconds_text(seconds):
        seconds = abs(seconds)
        hours, minutes, rest = seconds // 3600, seconds // 60 % 60, seconds % 60
        out = str(hours)
        if minutes or rest:
            out += ":%02d" % minutes
            if rest:
                out += ":%02d" % rest
        return out

    def offset(offset_value):
        return ("-" if offset_value["seconds"] > 0 else "") + seconds_text(offset_value["seconds"])

    def day_time(day_time_value):
        ((kind, value),) = day_time_value["date"].items()
        if kind == "julian_one":
            out = "J" + str(value)
        elif kind == "julian_zero":
            out = str(value)
        else:
            out = "M%d.%d.%d" % (value["month"], value["week"], (WEEKDAYS.index(value["weekday"]) + 1) % 7)
        second = day_time_value["time"]["second"]
        if second != TIME_DEFAULT:
            out += "/" + ("-" if second < 0 else "") + seconds_text(second)
        return out

    out = abbreviation(tz["std_abbrev"]) + offset(tz["std_offset"])
    if "some" in tz["dst"]:
        dst = tz["dst"]["some"]
        out += abbreviation(dst["abbrev"])
        std = tz["std_offset"]["seconds"]
        if not (std + 3600 <= OFFSET_TOTAL_SECONDS_MAX and dst["offset"]["seconds"] == std + 3600):
            out += offset(dst["offset"])
        out += "," + day_time(dst["rule"]["start"]) + "," + day_time(dst["rule"]["end"])
    return out


for _text in VALID:
    case("posix_tz_to_string", tz_of(_text))


def _near(second):
    """The timestamps around the UTC second `second`: a second and a nanosecond before it, it, a second after."""
    return [
        case_timestamp(second - 1),
        case_timestamp(second - 1, 999_999_999),
        case_timestamp(second),
        case_timestamp(second + 1),
    ]


# the timestamps every evaluated time zone gets: the limits, the epoch (and just before it), around 2024
EVAL_TIMESTAMPS = [
    case_timestamp(UNIX_EPOCH_SECONDS_MIN),
    case_timestamp(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    case_timestamp(0),
    case_timestamp(-1, -1),
    case_timestamp(case_utc(2024, 1, 1) - 1),
    case_timestamp(case_utc(2024, 1, 1)),
    case_timestamp(case_utc(2024, 7, 1, 12)),
    case_timestamp(case_utc(2024, 12, 31, 23, 59, 59), 999_999_999),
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
        [
            case_timestamp(case_utc(2024, 3, 31, 1)),
            case_timestamp(case_utc(2024, 10, 27, 1) - 1),
            case_timestamp(case_utc(2024, 10, 27, 1)),
        ],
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
            case_timestamp(case_utc(2024, 4, 7, 3) - 1),
            case_timestamp(case_utc(2024, 4, 7, 3)),
            case_timestamp(case_utc(2024, 9, 8, 4) - 1),
            case_timestamp(case_utc(2024, 9, 8, 4)),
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
        [
            case_timestamp(case_utc(2024, 4, 6, 14)),
            case_timestamp(case_utc(2024, 9, 28, 14) - 1),
            case_timestamp(case_utc(2024, 9, 28, 14)),
        ],
        [case_wall(2024, 4, 7, 2, 30), case_wall(2024, 9, 29, 2, 30)],
    ),
    (
        "EST5EDT,M3.5.0,M11.5.0",
        [
            case_timestamp(case_utc(2024, 3, 31, 7) - 1),
            case_timestamp(case_utc(2024, 3, 31, 7)),
            case_timestamp(case_utc(2024, 11, 24, 6)),
        ],
        [case_wall(2024, 3, 31, 2, 30), case_wall(2024, 11, 24, 1, 30)],
    ),
    # permanent DST, behind standard time
    (
        "XXX-2<+01>-1,0/0,J365/23",
        [
            case_timestamp(case_utc(2024, 12, 31, 22) - 1),
            case_timestamp(case_utc(2024, 12, 31, 22)),
            case_timestamp(case_utc(2023, 12, 31, 23)),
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
        _near(case_utc(2024, 1, 1, 5)) + [case_timestamp(case_utc(2025, 1, 1, 4, 59, 59))],
        [case_wall(2024, 1, 1, 0, 30), case_wall(2024, 1, 1, 1), case_wall(2024, 12, 31, 23, 59, 59)],
    ),
    (
        "XXX3EDT4,0/0,J365/23",
        [case_timestamp(case_utc(2024, 12, 31, 22)), case_timestamp(case_utc(2025, 1, 1, 2, 59, 59))],
        [case_wall(2024, 12, 31, 23, 30)],
    ),
    ("XXX3EDT4,J1/-167:59:59,J365/167:59:59", [], [case_wall(2024, 3, 1)]),
    (
        "EST5EDT,59,365",
        [
            case_timestamp(case_utc(2024, 2, 29, 7)),
            case_timestamp(case_utc(2023, 3, 1, 7)),
            case_timestamp(case_utc(2024, 12, 31, 6)),
            case_timestamp(case_utc(2023, 12, 31, 6)),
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
        [
            case_timestamp(case_utc(2024, 3, 1, 7)),
            case_timestamp(case_utc(2023, 3, 1, 7)),
            case_timestamp(case_utc(2023, 12, 31, 6)),
        ],
        [case_wall(2024, 3, 1, 2, 30), case_wall(2024, 2, 29, 2, 30)],
    ),
    (
        "ABC5DEF5,M3.2.0,M11.1.0",
        [case_timestamp(case_utc(2024, 3, 10, 7))],
        [case_wall(2024, 3, 10, 2, 30), case_wall(2024, 11, 3, 1, 30)],
    ),
    ("EST24EDT,J1,J365", [], []),
    ("EST-24EDT,J1,J365", [], []),
    (
        "ABC5DEF6:30:01,M12.5.6/-12:30:45,M1.1.0/7",
        [case_timestamp(case_utc(2024, 1, 7, 13, 30, 1)), case_timestamp(case_utc(2024, 12, 27, 16, 29, 15))],
        [
            case_wall(2024, 12, 27, 11, 29, 15),
            case_wall(2024, 12, 27, 10),
            case_wall(2024, 1, 7, 7),
            case_wall(2024, 1, 7, 8, 30),
        ],
    ),
]
for _text, _timestamps, _walls in EVAL:
    _time_zone = tz_of(_text)
    for _timestamp in EVAL_TIMESTAMPS[:4] + _timestamps:
        case("posix_tz_to_offset_info", _time_zone, _timestamp)
    for _timestamp in EVAL_TIMESTAMPS[:2] + EVAL_TIMESTAMPS[6:7] + _timestamps:
        case("posix_tz_previous_transition", _time_zone, _timestamp)
        case("posix_tz_next_transition", _time_zone, _timestamp)
    for _timestamp in EVAL_TIMESTAMPS[1:3] + EVAL_TIMESTAMPS[6:7]:
        case("posix_tz_to_offset", _time_zone, _timestamp)
    for _wall in EVAL_WALLS[:2] + EVAL_WALLS[3:4] + _walls:
        case("posix_tz_to_ambiguous_offset", _time_zone, _wall)


# --- the oracle (oracle.py) ---

CORE = "jiff_core::tz::posix::"


def _rust_offset(offset):
    return "jiff_core::tz::Offset::from_seconds({}).unwrap()".format(offset["seconds"])


def _rust_abbreviation(abbreviation):
    from .oracle import rust_string

    return "jiff_core::tz::Abbreviation::new({}).unwrap()".format(rust_string(abbreviation))


def _rust_day_time(day_time):
    ((kind, value),) = day_time["date"].items()
    if kind == "weekday_of_month":
        weekday = "jiff_core::civil::Weekday::" + value["weekday"].capitalize()
        date = CORE + "Day::WeekdayOfMonth {{ month: {}, week: {}, weekday: {} }}".format(
            value["month"], value["week"], weekday
        )
    else:
        date = CORE + "Day::" + {"julian_one": "JulianOne", "julian_zero": "JulianZero"}[kind] + "({})".format(value)
    time = CORE + "TransitionCivilTime {{ second: {} }}".format(day_time["time"]["second"])
    return CORE + "DayTime {{ date: {}, time: {} }}".format(date, time)


def _rust_tz(tz):
    """`ptz(<the time zone as a Rust value>, <its text>)` (`ptz` asserts jiff-core parses the text to it)."""
    from .oracle import rust_string

    if "some" in tz["dst"]:
        dst_value = tz["dst"]["some"]
        rule = CORE + "Rule {{ start: {}, end: {} }}".format(
            _rust_day_time(dst_value["rule"]["start"]), _rust_day_time(dst_value["rule"]["end"])
        )
        dst = "Some({}Dst {{ abbrev: {}, offset: {}, rule: {} }})".format(
            CORE, _rust_abbreviation(dst_value["abbrev"]), _rust_offset(dst_value["offset"]), rule
        )
    else:
        dst = "None"
    value = CORE + "TimeZone {{ std_abbrev: {}, std_offset: {}, dst: {} }}".format(
        _rust_abbreviation(tz["std_abbrev"]), _rust_offset(tz["std_offset"]), dst
    )
    return "ptz({}, {})".format(value, rust_string(tz_text(tz)))


# the second argument as a jiff-core timestamp or civil datetime
CORE_TS = "jiff_core::Timestamp::new({a1[second]}, {a1[nanosecond]}).unwrap()"
CORE_DATETIME = (
    "jiff_core::civil::DateTime::new({a1[date][year]}, {a1[date][month]}, {a1[date][day]}, {a1[time][hour]}, "
    "{a1[time][minute]}, {a1[time][second]}, {a1[time][subsec_nanosecond]}).unwrap()"
)

ORACLE = {
    "posix_tz_parse": CORE + "TimeZone::parse({a0})",
    "posix_tz_parse_prefix": CORE + "TimeZone::parse_prefix({a0})",
    "posix_tz_to_string": "posix_print({P0})",
    "posix_tz_to_offset": "{P0}.0.to_offset(" + CORE_TS + ")",
    "posix_tz_to_offset_info": "{P0}.0.to_offset_info(" + CORE_TS + ")",
    "posix_tz_to_ambiguous_offset": "{P0}.0.to_ambiguous_timestamp(" + CORE_DATETIME + ").offset()",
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
        format!("{{\"tz\":{},\"length\":{}}}", self.0.out(), self.1)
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
    weekday_of_month = _weekday_of_month_error(text)
    return None if weekday_of_month is None else {"weekday_of_month": weekday_of_month}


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
