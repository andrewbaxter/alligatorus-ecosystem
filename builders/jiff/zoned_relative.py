"""Spans between zoned datetimes and spans relative to a zoned datetime: jiff's `ZonedDifference` (`Zoned::until`,
`since`), `Zoned::duration_until`/`duration_since`, and the `Span` methods with a zoned `SpanRelativeTo`
(`span_checked_add_zoned` is `span.checked_add((other, &zoned))`, `span_round_zoned` is
`span.round(options.relative(&zoned))`, ...), over the zoned area.

The span methods are relative.py's factories over the zoned kind of reference (`ZONED_KIND`): jiff's
`Relative::Zoned`, a zoned datetime itself, whose arithmetic is `zoned_checked_add` and whose spans are
`Zoned::until` (`relative_zoned_until`). Below days the reference resolves to the invariant forms, as a civil one
does; rounding with an increment of days or more nudges by calendar lengths (a day's length is the zoned day's: 23
or 25 hours across a DST transition), with a largest unit of days or more by the zoned day
(`span_nudge_relative_zoned_time`), invariantly otherwise.

`Zoned::until` with days or more needs equal time zones (`zoned_mismatch_time_zone_until`); it measures the days to
the intermediate datetime of the other's date at this one's time, corrected by a day when that overshoots. jiff
panics where the correction fails (`this should be an error`, a negative span; `... too`, twice): those are
`zoned_until_overshoot_negative` and `zoned_until_overshoot_twice` here.

`zoned_add_days` and `zoned_convert_intermediate_datetime` need the intermediate date or datetime past the range's
end: a zone whose offset drops on the last day (the cases' POSIX zones END_12, END_02)."""

from . import duration, span
from . import round as rounding
from .relative import (
    DIFFERENCE,
    NUDGE,
    RelativeKind,
    _context_let,
    _local_field,
    _parameter_field,
    _rank_compare,
    _round_default,
    _signed_duration_sign,
    _sign_of,
    _signed,
    _unit,
    _with_calendar,
    difference_functions,
    difference_result,
    into_relative_span_function,
    nudge_bubble_function,
    nudge_relative_calendar_function,
    relative_round_function,
    span_relative_functions,
    unit_start_and_end_function,
)
from .spec import Case, enum, error, function, ref_, struct
from .spec import case_timestamp, case_utc
from .timestamp import as_duration
from .tz import UTC, offset_of, posix
from .zoned import (
    APIA,
    EST,
    FIXED_MAX,
    FIXED_MIN,
    LORD_HOWE,
    NEW_YORK,
    NEW_YORK_SLIM,
    SAO_PAULO,
    TS_MAX,
    TS_MIN,
    ZONED,
    ZONED_REF,
    _rust_zoned,
    zoned,
)
from .zoned import _datetime_at
from .zoned_arith import TIMESTAMP_DIFFERENCE

SPAN, UNIT, ROUND_BUILDER = span.SPAN, rounding.UNIT, span.ROUND_BUILDER
ZONED_DIFFERENCE = struct("zoned_difference", ("zoned", ZONED), ("round", ROUND_BUILDER))
# jiff's `RelativeSpan` of zoned datetimes: the balanced span from the start to the end
RELATIVE_SPAN_ZONED = struct("relative_span_zoned", ("span", SPAN), ("start", ZONED), ("end", ZONED))
# `ZonedDifference::until_with_largest_unit`'s span, or where jiff panics (no error context applies to those)
ZONED_UNTIL = enum("zoned_difference_outcome", ("span", SPAN), "overshoot_negative", "overshoot_twice")

# jiff's zoned contexts (error/zoned.rs): the intermediate date's days, its zoned datetime
error("zoned_add_days")
error("zoned_convert_intermediate_datetime")
# `Zoned::until` with days or more (the largest unit) between zoned datetimes of distinct time zones
error("zoned_mismatch_time_zone_until", UNIT)
# jiff's panics in `Zoned::until`: the intermediate datetime overshot a negative span, or overshot again
error("zoned_until_overshoot_negative")
error("zoned_until_overshoot_twice")
# the span between two relative zoned datetimes with the largest unit (`FailedSpanBetweenZonedDateTimes`)
error("span_between_zoned_failed", UNIT)
# `Span::to_duration` with a zoned reference failed (`ToDurationZoned`)
error("span_to_duration_zoned_failed")


def _or_fail(context, call, variant):
    """The value of the fallible call `call` (round.call_result's union), failing with `variant` (jiff's context)."""
    name = context.fresh("result")
    return context.match(call, [("ok", context.use(name)), ("err", context.fail(variant))], bind=name)


# --- `ZonedDifference` ---

# jiff's `ZonedDifference` borrows the zoned datetime (a `Cow`): the builder holds a clone
ZONED_KEEP = (lambda context, zoned_value: context.call("zoned_clone", zoned_value), ["zoned_clone"])
ZONED_DIFFERENCE_REF = ref_(ZONED_DIFFERENCE)
difference_functions("zoned", ZONED_REF, ZONED_DIFFERENCE, "trunc", "nanosecond", ZONED_KEEP)


@function(
    "zoned_until_outcome",
    [("difference", ZONED_DIFFERENCE_REF), ("zoned", ZONED_REF)],
    ZONED_UNTIL,
    fallible=True,
    calls=[
        "time_zone_clone",
        "zoned_compare",
        "span_new",
        "unit_rank",
        "timestamp_difference_until_with_largest_unit",
        "time_zone_equal",
        "time_to_nanosecond",
        "span_try_days",
        "date_checked_add",
        "date_to_datetime",
        "datetime_to_zoned",
        "relative_duration_sub",
        "date_difference_since_with_largest_unit",
        "span_from_invariant_duration",
    ]
    + ["span_try_" + field for field in ["years", "months", "weeks"]],
)
def zoned_until_outcome(context):
    """jiff's `ZonedDifference::until_with_largest_unit`, its panics as outcomes: below days (the smallest or hours,
    whichever is larger, by default) the timestamps' span; else, in one time zone, the dates' span to the
    intermediate datetime (the other's date, moved a day back toward this one when the times say it overshoots, at
    this one's time) and the hours of the rest."""

    def round_field(field):
        return context.get(context.parameter("difference"), "round", field)

    zoned_field, difference_field = _parameter_field(context, "zoned"), _parameter_field(context, "difference")
    sign, largest = (lambda: context.use("sign")), (lambda: context.use("largest"))

    def nanoseconds(time):
        return context.call("time_to_nanosecond", time)

    time_sign = _sign_of(
        context,
        lambda: context.subtract(
            nanoseconds(zoned_field("datetime", "time")), nanoseconds(difference_field("zoned", "datetime", "time"))
        ),
        "i64",
    )
    timestamp_difference = context.new(
        TIMESTAMP_DIFFERENCE,
        timestamp=difference_field("zoned", "timestamp"),
        round=_round_default(context, "trunc", "nanosecond", largest()),
    )
    by_timestamps = context.call(
        "timestamp_difference_until_with_largest_unit", timestamp_difference, zoned_field("timestamp")
    )

    def outcome(*arguments):
        return context.return_(context.enum(ZONED_UNTIL, *arguments))

    default = rounding.unit_max(context, lambda: round_field("smallest"), lambda: _unit(context, "hour"))

    def middle_datetime():
        days = context.call(
            "span_try_days",
            context.call("span_new"),
            context.multiply(context.use("day_correction"), context.negate(context.wrap(sign(), "i64"))),
        )
        moved = rounding.call_result(context, "date_checked_add", difference_field("zoned", "datetime", "date"), days)
        return context.call(
            "date_to_datetime", _or_fail(context, moved, "zoned_add_days"), zoned_field("datetime", "time")
        )

    def middle_zoned():
        made = rounding.call_result(
            context,
            "datetime_to_zoned",
            context.use("middle_datetime"),
            context.call("time_zone_clone", zoned_field("time_zone")),
        )
        return _or_fail(context, made, "zoned_convert_intermediate_datetime")

    def overshoots():
        return context.equal(
            context.call("zoned_compare", difference_field("zoned"), context.use("middle_zoned")),
            context.negate(sign()),
        )

    date_difference = context.new(
        DIFFERENCE["date"],
        date=context.get(context.use("middle_datetime"), "date"),
        round=_round_default(context, "trunc", "day", largest()),
    )

    def middle_timestamp():
        return context.get(context.use("middle_zoned"), "timestamp")

    remainder = context.call(
        "relative_duration_sub",
        as_duration(context, lambda: difference_field("zoned", "timestamp")),
        as_duration(context, middle_timestamp),
    )
    return context.sequence(
        context.let("sign", context.call("zoned_compare", difference_field("zoned"), context.parameter("zoned"))),
        context.if_(context.equal(sign(), context.constant(0, "i8")), outcome("span", context.call("span_new"))),
        context.let(
            "largest",
            context.match(
                round_field("largest"), [("some", context.use("__largest")), ("none", default)], bind="__largest"
            ),
        ),
        context.if_(_rank_compare(context, context.less, largest(), "day"), outcome("span", by_timestamps)),
        context.if_(
            context.not_(
                context.call("time_zone_equal", zoned_field("time_zone"), difference_field("zoned", "time_zone"))
            ),
            context.fail("zoned_mismatch_time_zone_until", largest()),
        ),
        context.let(
            "day_correction",
            context.if_(context.equal(time_sign, sign()), context.constant_i64(1), context.constant_i64(0)),
        ),
        context.let("middle_datetime", middle_datetime()),
        context.let("middle_zoned", middle_zoned()),
        context.if_(
            overshoots(),
            context.sequence(
                context.if_(context.less(sign(), context.constant(0, "i8")), outcome("overshoot_negative")),
                context.set(
                    context.use("day_correction"), context.add(context.use("day_correction"), context.constant_i64(1))
                ),
                context.set(context.use("middle_datetime"), middle_datetime()),
                context.set(context.use("middle_zoned"), middle_zoned()),
                context.if_(overshoots(), outcome("overshoot_twice")),
            ),
        ),
        context.let("remainder", remainder),
        context.let(
            "date_span",
            context.call("date_difference_since_with_largest_unit", date_difference, zoned_field("datetime", "date")),
        ),
        context.let(
            "span", context.call("span_from_invariant_duration", _unit(context, "hour"), context.use("remainder"))
        ),
        _with_calendar(context, "span", _local_field(context, "date_span")),
        outcome("span", context.use("span")),
    )


def _outcome(context, value):
    """The span of the outcome `value`, or jiff's panic as its error."""
    arms = [
        ("span", context.return_(context.use("__span"))),
        ("overshoot_negative", context.fail("zoned_until_overshoot_negative")),
        ("overshoot_twice", context.fail("zoned_until_overshoot_twice")),
    ]
    return context.match(value, arms, bind="__span")


@function(
    "zoned_difference_until_with_largest_unit",
    [("difference", ZONED_DIFFERENCE_REF), ("zoned", ZONED_REF)],
    SPAN,
    fallible=True,
    calls=["zoned_until_outcome"],
)
def zoned_difference_until_with_largest_unit(context):
    """jiff's `ZonedDifference::until_with_largest_unit`."""
    return _outcome(
        context, context.call("zoned_until_outcome", context.parameter("difference"), context.parameter("zoned"))
    )


def _zoned_difference_result(since):
    helper = "zoned_difference_until_with_largest_unit"

    @function(
        "zoned_since" if since else "zoned_until",
        [("zoned", ZONED_REF), ("other", ZONED_DIFFERENCE)],
        SPAN,
        fallible=True,
        calls=[helper, "unit_rank", "span_round_zoned"] + (["span_negate"] if since else []),
    )
    def gen(context):
        """jiff's `Zoned::until`/`since`: rounded relative to this zoned datetime when the rounding may change it."""
        round_ = context.get(context.parameter("other"), "round")
        return difference_result(
            context,
            "zoned",
            since,
            False,
            helper,
            lambda context: context.call("span_round_zoned", context.use("span"), round_, context.parameter("zoned")),
        )


_zoned_difference_result(False)
_zoned_difference_result(True)


@function(
    "zoned_duration_until",
    [("zoned", ZONED_REF), ("other", ZONED_REF)],
    duration.SIGNED_DURATION,
    calls=["timestamp_duration_until"],
)
def zoned_duration_until(context):
    """`SignedDuration::zoned_until`: the timestamps' duration."""
    return context.return_(
        context.call(
            "timestamp_duration_until",
            _parameter_field(context, "zoned")("timestamp"),
            _parameter_field(context, "other")("timestamp"),
        )
    )


@function(
    "zoned_duration_since",
    [("zoned", ZONED_REF), ("other", ZONED_REF)],
    duration.SIGNED_DURATION,
    calls=["zoned_duration_until"],
)
def zoned_duration_since(context):
    return context.return_(context.call("zoned_duration_until", context.parameter("other"), context.parameter("zoned")))


# --- the zoned kind of relative reference ---


@function(
    "relative_zoned_until",
    [("relative", ZONED_REF), ("largest", UNIT), ("other", ZONED_REF)],
    SPAN,
    fallible=True,
    calls=["zoned_until_outcome", "zoned_clone"],
)
def relative_zoned_until(context):
    """`RelativeZoned::until`: `zoned.until((largest, other))` (truncating to nanoseconds: no rounding); its errors
    in jiff's context, its panics not."""
    round_ = _round_default(context, "trunc", "nanosecond", context.parameter("largest"))
    difference = context.new(
        ZONED_DIFFERENCE, zoned=context.call("zoned_clone", context.parameter("other")), round=round_
    )
    call = rounding.call_result(
        context, "zoned_until_outcome", context.use("difference"), context.parameter("relative")
    )
    return context.sequence(
        context.let("difference", difference),
        _context_let(context, "outcome", call, "span_between_zoned_failed", lambda: context.parameter("largest")),
        _outcome(context, context.use("outcome")),
    )


def _by_relative(context, unit, invariant, body):
    """The zoned kind's `by_relative`: `invariant()` below days, else the body over the reference itself (nothing to
    convert: `start_stmt` binds nothing)."""
    return context.sequence(
        context.if_(_rank_compare(context, context.less, unit(), "day"), invariant()),
        *body(lambda variant=None: context.sequence(), lambda: context.parameter("relative")),
    )


def _nudge(context, increment, largest, calendar, invariant):
    """The zoned kind's `nudge`: by calendar lengths for an increment of days or more, by the zoned day
    (`span_nudge_relative_zoned_time`) for a largest unit of days or more, invariantly otherwise (over the relative
    span `relative_span` of `span_relative_round_zoned`)."""
    relative_span = _local_field(context, "relative_span")
    zoned_time = context.call(
        "span_nudge_relative_zoned_time",
        relative_span("span"),
        relative_span("start"),
        context.parameter("increment"),
        context.parameter("mode"),
    )
    by_largest = context.if_(_rank_compare(context, context.greater_or_equal, largest(), "day"), zoned_time, invariant)
    return context.if_(_rank_compare(context, context.greater_or_equal, increment("unit"), "day"), calendar, by_largest)


_NAMES = {
    "relative_civil_new": None,
    "relative_civil_checked_add": "zoned_checked_add",
    "relative_civil_checked_add_duration": "zoned_checked_add_duration",
    "relative_civil_until": "relative_zoned_until",
    "relative_civil_into_relative_span": "relative_zoned_into_relative_span",
    "span_to_duration_civil_failed": "span_to_duration_zoned_failed",
}
for _name in [
    "span_unit_start_and_end",
    "span_nudge_relative_calendar",
    "span_nudge_bubble",
    "span_relative_round",
]:
    _NAMES[_name] = _name + "_zoned"
_SPAN_METHODS = ["checked_add", "checked_add_duration", "checked_sub", "checked_sub_duration", "compare", "total"]
for _name in _SPAN_METHODS + ["round", "to_duration"]:
    _NAMES["span_" + _name + "_relative"] = "span_" + _name + "_zoned"

ZONED_KIND = RelativeKind(
    _NAMES,
    ZONED_REF,
    RELATIVE_SPAN_ZONED,
    ZONED_REF,
    _by_relative,
    _nudge,
    ["span_nudge_relative_zoned_time"],
    *ZONED_KEEP,
)

into_relative_span_function(ZONED_KIND)
unit_start_and_end_function(ZONED_KIND)
nudge_relative_calendar_function(ZONED_KIND)


@function(
    "span_nudge_relative_zoned_time",
    [
        ("balanced", SPAN),
        ("relative_start", ZONED_REF),
        ("increment", rounding.INCREMENT),
        ("mode", rounding.ROUND_MODE),
    ],
    NUDGE,
    fallible=True,
    calls=[
        "span_only_lower",
        "span_without_lower",
        "span_to_invariant_duration",
        "round_increment_round",
        "span_unit_start_and_end_zoned",
        "relative_duration_sub",
        "relative_duration_add",
        "span_from_invariant_duration",
    ]
    + ["span_try_" + field for field in ["years", "months", "weeks", "days"]],
)
def span_nudge_relative_zoned_time(context):
    """`Nudge::relative_zoned_time`: the balanced span's time units rounded; past the zoned day's length (from the
    reference plus the span's calendar units) the day grows by one and the rest rounds again."""
    balanced_field = _parameter_field(context, "balanced")
    bounds = _local_field(context, "bounds")

    def sign():
        return balanced_field("sign")

    def beyond():
        return context.use("beyond")

    day = _unit(context, "day")

    def rounded(amount):
        return context.call("round_increment_round", context.parameter("increment"), context.parameter("mode"), amount)

    span_call = rounding.call_result(
        context, "span_from_invariant_duration", _unit(context, "hour"), context.use("rounded_time")
    )
    grows = context.or_(
        context.equal(_signed_duration_sign(context, beyond), context.constant(0, "i8")),
        context.equal(_signed_duration_sign(context, beyond), sign()),
    )
    days = context.add(_signed(context, balanced_field, "days"), context.use("day_delta"))

    def grew():
        return context.not_equal(context.use("day_delta"), context.constant_i64(0))

    return context.sequence(
        context.let(
            "time_duration",
            context.call(
                "span_to_invariant_duration", context.call("span_only_lower", context.parameter("balanced"), day)
            ),
        ),
        context.let("rounded_time", rounded(context.use("time_duration"))),
        context.let(
            "bounds",
            context.call(
                "span_unit_start_and_end_zoned",
                context.parameter("relative_start"),
                context.call("span_without_lower", context.parameter("balanced"), _unit(context, "day")),
                _unit(context, "day"),
                context.wrap(sign(), "i64"),
            ),
        ),
        context.let("day_length", context.call("relative_duration_sub", bounds("end"), bounds("start"))),
        context.let(
            "beyond", context.call("relative_duration_sub", context.use("rounded_time"), context.use("day_length"))
        ),
        context.let("day_delta", context.if_(grows, context.constant_i64(1), context.constant_i64(0))),
        context.if_(grew(), context.set(context.use("rounded_time"), rounded(beyond()))),
        context.let(
            "end",
            context.call(
                "relative_duration_add",
                context.if_(grew(), bounds("end"), bounds("start")),
                context.use("rounded_time"),
            ),
        ),
        _context_let(context, "span", span_call, "span_convert_nanoseconds", lambda: _unit(context, "hour")),
        *[
            context.set(
                context.use("span"),
                context.call("span_try_" + field, context.use("span"), _signed(context, balanced_field, field)),
            )
            for field in ["years", "months", "weeks"]
        ],
        context.set(context.use("span"), context.call("span_try_days", context.use("span"), days)),
        context.return_(
            context.new(NUDGE, span=context.use("span"), rounded_relative_end=context.use("end"), grew_big_unit=grew())
        ),
    )


nudge_bubble_function(ZONED_KIND)
relative_round_function(ZONED_KIND)
span_relative_functions(ZONED_KIND)

# --- tests: cases (zoned datetimes as zoned.py makes them; the oracle checks each) ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


span_of, ZERO, span_round_of = span.span, span.ZERO, span.builder


def zoned_at(tz, year, month, day, hour=0, minute=0, second=0, nanosecond=0):
    """The zoned datetime in `tz` of the UTC instant year-month-day hour:minute:second.nanosecond."""
    return zoned(case_timestamp(case_utc(year, month, day, hour, minute, second), nanosecond), tz)


def zoned_difference_of(other, largest=None, smallest="nanosecond", mode="trunc", increment=1):
    return {"zoned": other, "round": span_round_of(largest, smallest, mode, increment)}


# references: NY's 23-hour (2024-03-10) and 25-hour (2024-11-03) days, Apia's skipped 2011-12-30, Lord Howe's
# half-hour shifts, Sao Paulo's day without a midnight (2018-11-04), a POSIX zone, the extremes
NEW_YORK_GAP_EVE = zoned_at(NEW_YORK, 2024, 3, 9, 17)  # 2024-03-09 12:00 EST
NEW_YORK_GAP_DAY = zoned_at(NEW_YORK, 2024, 3, 10, 5)  # 2024-03-10 00:00 EST, the 23-hour day's midnight
NEW_YORK_GAP_NOON = zoned_at(NEW_YORK, 2024, 3, 10, 16)  # 12:00 EDT
NEW_YORK_FOLD_EVE = zoned_at(NEW_YORK, 2024, 11, 2, 16)  # 2024-11-02 12:00 EDT
NEW_YORK_FOLD_DAY = zoned_at(NEW_YORK, 2024, 11, 3, 4)  # 2024-11-03 00:00 EDT, the 25-hour day's midnight
NEW_YORK_FOLD_NOON = zoned_at(NEW_YORK, 2024, 11, 3, 17)  # 12:00 EST
NEW_YORK_FOLD_EDT = zoned_at(NEW_YORK, 2024, 11, 3, 5, 30)  # 01:30 EDT, the fold's first
NEW_YORK_FOLD_EST = zoned_at(NEW_YORK, 2024, 11, 3, 6, 30)  # 01:30 EST, the fold's second
NEW_YORK_FOLD_EST_40 = zoned_at(NEW_YORK, 2024, 11, 3, 6, 40)  # 01:40 EST
NEW_YORK_PRE_GAP = zoned_at(NEW_YORK, 2024, 3, 9, 7, 30)  # 2024-03-09 02:30 EST: a day later is in the gap
NEW_YORK_POST_GAP = zoned_at(NEW_YORK, 2024, 3, 10, 7)  # 2024-03-10 03:00 EDT
NEW_YORK_JAN = zoned_at(NEW_YORK, 2024, 1, 31, 17, 0, 0, 250_000_000)  # 2024-01-31 12:00:00.25 EST
APIA_EVE = zoned_at(APIA, 2011, 12, 29, 22)  # 2011-12-29 12:00 -10
APIA_LATE = zoned_at(APIA, 2011, 12, 30, 9)  # 2011-12-29 23:00 -10
APIA_NEXT = zoned_at(APIA, 2011, 12, 30, 10, 30)  # 2011-12-31 00:30 +14
APIA_AFTER = zoned_at(APIA, 2011, 12, 30, 22)  # 2011-12-31 12:00 +14
LORD_HOWE_EVE = zoned_at(LORD_HOWE, 2024, 4, 6, 1)  # 2024-04-06 12:00 +11
LORD_HOWE_NEXT = zoned_at(LORD_HOWE, 2024, 4, 7, 1, 30)  # 2024-04-07 12:00 +10:30
SAO_PAULO_EVE = zoned_at(SAO_PAULO, 2018, 11, 3, 14)  # 2018-11-03 11:00 -03
SAO_PAULO_NEXT = zoned_at(SAO_PAULO, 2018, 11, 4, 14)  # 2018-11-04 12:00 -02
EST_EVE = zoned_at(EST, 2024, 3, 9, 17)
EST_NOON = zoned_at(EST, 2024, 3, 10, 16)
UTC_MAX, UTC_MIN = zoned(TS_MAX, UTC), zoned(TS_MIN, UTC)
FIXED_MAX_MAX, FIXED_MAX_MIN = zoned(TS_MAX, FIXED_MAX), zoned(TS_MIN, FIXED_MAX)
FIXED_MIN_MAX, FIXED_MIN_MIN = zoned(TS_MAX, FIXED_MIN), zoned(TS_MIN, FIXED_MIN)
UTC_LEAP_DAY = zoned_at(UTC, 2024, 2, 29, 12)
# a POSIX zone of a 48-hour gap (-24:00 to +24:00 at 2024-04-10 00:00): Python's zoneinfo takes no offset of a day,
# so its zoned datetimes are made at their known offsets
WIDE = posix("<-24>24<+24>-24,J100/0,J200/0")


def at_offset(tz, year, month, day, hour, offset):
    """The zoned datetime in `tz` of the UTC instant year-month-day hour:00 at its known offset (seconds)."""
    timestamp = case_timestamp(case_utc(year, month, day, hour))
    return {
        "timestamp": timestamp,
        "datetime": _datetime_at(timestamp, offset),
        "offset": offset_of(offset),
        "time_zone": tz,
    }


def wide(year, month, day, hour, offset):
    return at_offset(WIDE, year, month, day, hour, offset)


WIDE_BEFORE = wide(2024, 4, 10, 23, -86400)  # 2024-04-09 23:00 -24
WIDE_AFTER = wide(2024, 4, 11, 0, 86400)  # 2024-04-12 00:00 +24: both intermediate datetimes lie in the gap


# POSIX zones whose DST (+20) ends at 9999-12-31 15:00 (19:00Z, three hours before the last timestamp), to +12 or +02:
# the intermediate date past the last date (+12: 14:00 to a later 09:00 corrects to the next day), or the intermediate
# datetime past the last timestamp (+02: from 14:00 to the later 9999-12-30 23:00, the 31st at 23:00)
END_12, END_02 = posix("<+12>-12<+20>-20,J1/0,J365/15"), posix("<+02>-2<+20>-20,J1/0,J365/15")
END_12_DST, END_12_STD = at_offset(END_12, 9999, 12, 30, 18, 72000), at_offset(END_12, 9999, 12, 30, 21, 43200)
END_02_DST, END_02_STD = at_offset(END_02, 9999, 12, 30, 18, 72000), at_offset(END_02, 9999, 12, 30, 21, 7200)

# `ZonedDifference`
case("zoned_difference_new", NEW_YORK_JAN)
_BASE = zoned_difference_of(NEW_YORK_JAN)
case("zoned_difference_smallest", _BASE, "minute")
case("zoned_difference_largest", _BASE, "year")
case("zoned_difference_mode", _BASE, "half_even")
case("zoned_difference_increment", _BASE, 5)

# the span from the second to the first (`until_with_largest_unit`, no rounding)
_PAIRS = [
    (NEW_YORK_GAP_EVE, NEW_YORK_GAP_NOON),
    (NEW_YORK_FOLD_EVE, NEW_YORK_FOLD_NOON),
    (NEW_YORK_GAP_DAY, NEW_YORK_GAP_NOON),
    (NEW_YORK_FOLD_DAY, NEW_YORK_FOLD_NOON),
    (NEW_YORK_FOLD_EDT, NEW_YORK_FOLD_EST),
    (NEW_YORK_PRE_GAP, NEW_YORK_POST_GAP),
    (NEW_YORK_JAN, NEW_YORK_FOLD_EST),
    (APIA_EVE, APIA_AFTER),
    (APIA_LATE, APIA_NEXT),
    (LORD_HOWE_EVE, LORD_HOWE_NEXT),
    (SAO_PAULO_EVE, SAO_PAULO_NEXT),
    (EST_EVE, EST_NOON),
    (UTC_MIN, UTC_MAX),
    (FIXED_MAX_MIN, FIXED_MAX_MAX),
    (FIXED_MIN_MIN, FIXED_MIN_MAX),
]
for _first, _second in _PAIRS:
    for _largest in [None, "day", "month", "year"]:
        case("zoned_difference_until_with_largest_unit", zoned_difference_of(_second, _largest), _first)
        case("zoned_difference_until_with_largest_unit", zoned_difference_of(_first, _largest), _second)
for _difference, _zoned_datetime in [
    (zoned_difference_of(NEW_YORK_FOLD_NOON, "week"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(NEW_YORK_FOLD_NOON, None, "day"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(NEW_YORK_FOLD_NOON, None, "minute"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(NEW_YORK_FOLD_NOON, "nanosecond"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(UTC_MAX, "nanosecond"), UTC_MIN),
    (zoned_difference_of(UTC_MAX, "microsecond"), UTC_MIN),
    (zoned_difference_of(NEW_YORK_JAN, "year"), NEW_YORK_JAN),
    (zoned_difference_of(NEW_YORK_FOLD_EST, "day"), NEW_YORK_FOLD_EST_40),
    (zoned_difference_of(NEW_YORK_FOLD_EST, "hour"), NEW_YORK_FOLD_EST_40),
    (zoned_difference_of(NEW_YORK_FOLD_EDT, "day"), NEW_YORK_FOLD_EST_40),
    (zoned_difference_of(EST_NOON, "day"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(EST_NOON, "hour"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(zoned_at(NEW_YORK_SLIM, 2024, 3, 10, 16), "day"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(zoned_at(UTC, 2024, 3, 10, 16), "year"), zoned_at(FIXED_MAX, 2024, 3, 9)),
    (zoned_difference_of(WIDE_AFTER, "day"), WIDE_BEFORE),
    (zoned_difference_of(WIDE_AFTER, "hour"), WIDE_BEFORE),
    (zoned_difference_of(WIDE_BEFORE, "day"), WIDE_AFTER),
    (zoned_difference_of(END_12_DST, "day"), END_12_STD),
    (zoned_difference_of(END_02_DST, "day"), END_02_STD),
]:
    case("zoned_difference_until_with_largest_unit", _difference, _zoned_datetime)

for _difference, _zoned_datetime in [
    (zoned_difference_of(NEW_YORK_GAP_NOON, "day"), NEW_YORK_GAP_EVE),
    (zoned_difference_of(NEW_YORK_FOLD_EST, "day"), NEW_YORK_FOLD_EST_40),
    (zoned_difference_of(WIDE_AFTER, "day"), WIDE_BEFORE),
    (zoned_difference_of(EST_NOON, "day"), NEW_YORK_GAP_EVE),
]:
    case("zoned_until_outcome", _difference, _zoned_datetime)

# `until`/`since`, rounded relative to the zoned datetime
_ROUNDINGS = [
    (None, "nanosecond", "trunc", 1),
    ("day", "hour", "half_expand", 1),
    (None, "day", "half_expand", 1),
    (None, "day", "trunc", 1),
    ("hour", "minute", "ceil", 30),
    (None, "month", "half_expand", 1),
    ("year", "day", "floor", 1),
    (None, "hour", "half_even", 5),
    ("week", "day", "expand", 1),
]
for _first, _second in [
    (NEW_YORK_GAP_EVE, NEW_YORK_GAP_NOON),
    (NEW_YORK_FOLD_EVE, NEW_YORK_FOLD_NOON),
    (APIA_EVE, APIA_AFTER),
    (LORD_HOWE_EVE, LORD_HOWE_NEXT),
]:
    for _largest, _smallest, _mode, _increment in _ROUNDINGS:
        case("zoned_until", _first, zoned_difference_of(_second, _largest, _smallest, _mode, _increment))
        case("zoned_since", _second, zoned_difference_of(_first, _largest, _smallest, _mode, _increment))
for _zoned_datetime, _difference in [
    (NEW_YORK_JAN, zoned_difference_of(NEW_YORK_FOLD_EST, "year", "month", "half_expand")),
    (NEW_YORK_JAN, zoned_difference_of(NEW_YORK_FOLD_EST, "month", "day", "half_ceil", 2)),
    (NEW_YORK_FOLD_EST_40, zoned_difference_of(NEW_YORK_FOLD_EST, "day")),
    (NEW_YORK_GAP_EVE, zoned_difference_of(EST_NOON, "day")),
    (NEW_YORK_GAP_EVE, zoned_difference_of(NEW_YORK_GAP_NOON, "hour", "day")),
    (NEW_YORK_GAP_EVE, zoned_difference_of(NEW_YORK_GAP_NOON, None, "hour", "half_expand", 0)),
    (UTC_MIN, zoned_difference_of(UTC_MAX, "year", "year", "expand")),
    (FIXED_MAX_MIN, zoned_difference_of(FIXED_MAX_MAX, None, "day", "ceil")),
    (WIDE_BEFORE, zoned_difference_of(WIDE_AFTER, "day")),
]:
    case("zoned_until", _zoned_datetime, _difference)
    case("zoned_since", _zoned_datetime, _difference)
for _first, _second in [
    (NEW_YORK_GAP_EVE, NEW_YORK_GAP_NOON),
    (NEW_YORK_FOLD_EDT, NEW_YORK_FOLD_EST),
    (UTC_MIN, UTC_MAX),
    (APIA_EVE, EST_NOON),
]:
    case("zoned_duration_until", _first, _second)
    case("zoned_duration_since", _first, _second)

# the zoned kind's helpers
case("relative_zoned_until", NEW_YORK_GAP_EVE, "day", NEW_YORK_GAP_NOON)
case("relative_zoned_until", NEW_YORK_GAP_EVE, "hour", NEW_YORK_GAP_NOON)
case("relative_zoned_until", UTC_MIN, "nanosecond", UTC_MAX)
case("relative_zoned_until", NEW_YORK_GAP_EVE, "month", EST_NOON)
case("relative_zoned_until", NEW_YORK_FOLD_EST_40, "day", NEW_YORK_FOLD_EST)
case("relative_zoned_until", WIDE_BEFORE, "day", WIDE_AFTER)
for _relative, _unit_name, _span in [
    (NEW_YORK_GAP_EVE, "day", span_of(hours=36)),
    (NEW_YORK_FOLD_NOON, "month", span_of(days=-40, hours=-1)),
    (APIA_EVE, "hour", span_of(days=1)),
    (UTC_MAX, "day", span_of(days=1)),
    (UTC_MIN, "nanosecond", span_of(years=19000)),
]:
    case("relative_zoned_into_relative_span", _relative, _unit_name, _span)
for _relative, _span, _unit_name, _amount in [
    (NEW_YORK_GAP_EVE, span_of(hours=12), "day", 1),
    (NEW_YORK_FOLD_EVE, span_of(days=1), "day", -1),
    (APIA_EVE, ZERO, "day", 1),
    (NEW_YORK_GAP_EVE, span_of(months=1), "month", 1),
    (NEW_YORK_GAP_EVE, ZERO, "day", 0),
    (UTC_MAX, ZERO, "day", 1),
]:
    case("span_unit_start_and_end_zoned", _relative, _span, _unit_name, _amount)


def nudge(span_, end, grew):
    return {"span": span_, "rounded_relative_end": end, "grew_big_unit": grew}


def relative_span_of(start, end, span_):
    return {"span": span_, "start": start, "end": end}


_GAP_SECOND = NEW_YORK_GAP_EVE["timestamp"]["second"]
for _balanced, _start, _end, _increment, _mode in [
    (
        span_of(days=1, hours=11),
        NEW_YORK_GAP_EVE,
        zoned_at(NEW_YORK, 2024, 3, 11, 3),
        rounding.increment("day", 1),
        "half_expand",
    ),
    (
        span_of(days=-1, hours=-12),
        NEW_YORK_FOLD_NOON,
        zoned_at(NEW_YORK, 2024, 11, 1, 16),
        rounding.increment("day", 1),
        "trunc",
    ),
    (
        span_of(months=1, days=10),
        NEW_YORK_JAN,
        zoned_at(NEW_YORK, 2024, 3, 10, 17),
        rounding.increment("month", 1),
        "half_even",
    ),
    (span_of(weeks=1, days=3), APIA_EVE, zoned_at(APIA, 2012, 1, 9, 22), rounding.increment("week", 1), "ceil"),
]:
    case("span_nudge_relative_calendar_zoned", _balanced, _start, _end, _increment, _mode)
for _balanced, _start, _increment, _mode in [
    (span_of(hours=22, minutes=40), NEW_YORK_GAP_DAY, rounding.increment("hour", 1), "half_expand"),
    (span_of(hours=22, minutes=40), NEW_YORK_FOLD_DAY, rounding.increment("hour", 1), "half_expand"),
    (span_of(days=1, hours=23, minutes=59), NEW_YORK_GAP_EVE, rounding.increment("hour", 1), "ceil"),
    (span_of(hours=-24, minutes=-30), NEW_YORK_FOLD_NOON, rounding.increment("minute", 30), "trunc"),
    (span_of(hours=-24, minutes=-30), NEW_YORK_FOLD_NOON, rounding.increment("hour", 12), "expand"),
    (span_of(hours=23, minutes=59), LORD_HOWE_EVE, rounding.increment("minute", 30), "half_even"),
]:
    case("span_nudge_relative_zoned_time", _balanced, _start, _increment, _mode)
_RELATIVE_SPAN_GAP = relative_span_of(NEW_YORK_GAP_EVE, zoned_at(NEW_YORK, 2024, 4, 9, 16), span_of(months=1))
for _nudge_value, _relative_span, _smallest, _largest in [
    (
        nudge(span_of(days=1), duration.signed_duration_argument(_GAP_SECOND + 23 * 3600), True),
        relative_span_of(NEW_YORK_GAP_EVE, NEW_YORK_GAP_NOON, span_of(hours=23)),
        "hour",
        "day",
    ),
    (
        nudge(span_of(days=30), duration.signed_duration_argument(_GAP_SECOND + 30 * 86400), True),
        _RELATIVE_SPAN_GAP,
        "day",
        "month",
    ),
    (
        nudge(span_of(months=12), duration.signed_duration_argument(_GAP_SECOND + 366 * 86400), True),
        _RELATIVE_SPAN_GAP,
        "month",
        "year",
    ),
    (
        nudge(span_of(days=7), duration.signed_duration_argument(_GAP_SECOND + 7 * 86400 - 3600), True),
        _RELATIVE_SPAN_GAP,
        "day",
        "week",
    ),
    (
        nudge(span_of(days=7), duration.signed_duration_argument(_GAP_SECOND + 7 * 86400 - 3600), False),
        _RELATIVE_SPAN_GAP,
        "day",
        "week",
    ),
]:
    case("span_nudge_bubble_zoned", _nudge_value, _relative_span, _smallest, _largest)
for _relative, _span, _largest, _increment, _mode in [
    (NEW_YORK_GAP_EVE, span_of(hours=35, minutes=30), "day", rounding.increment("day", 1), "half_expand"),
    (NEW_YORK_GAP_EVE, span_of(hours=35, minutes=30), "day", rounding.increment("hour", 6), "half_expand"),
    (NEW_YORK_FOLD_EVE, span_of(hours=-49), "month", rounding.increment("hour", 1), "trunc"),
    (NEW_YORK_FOLD_EVE, span_of(hours=24, minutes=30), "hour", rounding.increment("hour", 1), "ceil"),
    (APIA_EVE, span_of(days=1, hours=13), "year", rounding.increment("month", 1), "expand"),
    (NEW_YORK_JAN, ZERO, "year", rounding.increment("year", 1), "expand"),
]:
    case("span_relative_round_zoned", _relative, _span, _largest, _increment, _mode)

# the span methods relative to a zoned datetime
_RELATIVES = [
    NEW_YORK_GAP_EVE,
    NEW_YORK_FOLD_EVE,
    APIA_EVE,
    LORD_HOWE_EVE,
    SAO_PAULO_EVE,
    EST_EVE,
    UTC_MAX,
    FIXED_MIN_MIN,
]
for _first, _second in [
    (span_of(days=1), span_of(hours=1)),
    (span_of(hours=23), span_of(hours=1)),
    (span_of(months=1), span_of(days=-1)),
    (span_of(hours=3, minutes=30), span_of(minutes=-90)),
    (ZERO, ZERO),
    (span_of(weeks=1), span_of(days=-1, hours=-23)),
]:
    for _relative in _RELATIVES:
        case("span_checked_add_zoned", _first, _second, _relative)
    for _relative in _RELATIVES[:2]:
        case("span_checked_sub_zoned", _first, _second, _relative)
for _added_span, _signed_duration in [
    (span_of(days=1), duration.signed_duration_argument(3600)),
    (span_of(hours=1), duration.signed_duration_argument(-7200)),
    (span_of(months=1), duration.signed_duration_argument(-86400, -5)),
    (span_of(days=1), duration.SIGNED_DURATION_MIN),
    (span_of(days=1), duration.SIGNED_DURATION_MAX),
    (span_of(seconds=1), duration.SIGNED_DURATION_MAX),
]:
    for _relative in [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, UTC_MAX]:
        case("span_checked_add_duration_zoned", _added_span, _signed_duration, _relative)
    for _relative in [NEW_YORK_GAP_EVE, UTC_MIN]:
        case("span_checked_sub_duration_zoned", _added_span, _signed_duration, _relative)
for _first, _second, _relatives in [
    (span_of(days=1), span_of(hours=24), [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, APIA_EVE, LORD_HOWE_EVE, UTC_LEAP_DAY]),
    (span_of(days=1), span_of(hours=23), [NEW_YORK_GAP_EVE]),
    (span_of(months=1), span_of(days=30), [NEW_YORK_JAN, NEW_YORK_FOLD_EVE]),
    (span_of(hours=25), span_of(minutes=1500), [NEW_YORK_FOLD_EVE]),
    (span_of(days=1), ZERO, [UTC_MAX, FIXED_MIN_MIN]),
]:
    for _relative in _relatives:
        case("span_compare_zoned", _first, _second, _relative)
        case("span_compare_zoned", _second, _first, _relative)
for _span, _unit_name, _relatives in [
    (span_of(days=1), "hour", [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, APIA_EVE, LORD_HOWE_EVE]),
    (span_of(hours=12), "day", [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, NEW_YORK_GAP_DAY, LORD_HOWE_EVE]),
    (span_of(hours=-36), "day", [NEW_YORK_GAP_NOON, NEW_YORK_FOLD_NOON]),
    (span_of(months=1, days=15), "month", [NEW_YORK_JAN, NEW_YORK_FOLD_EVE]),
    (span_of(days=1), "minute", [SAO_PAULO_EVE, EST_EVE]),
    (span_of(hours=36), "week", [NEW_YORK_GAP_EVE]),
    (ZERO, "day", [NEW_YORK_GAP_EVE]),
    (ZERO, "hour", [NEW_YORK_GAP_EVE]),
    (span_of(days=1), "day", [UTC_MAX]),
    (span_of(hours=1), "second", [UTC_MAX]),
]:
    for _relative in _relatives:
        case("span_total_zoned", _span, _unit_name, _relative)
_ROUND_SPANS = [span_of(hours=35, minutes=30), span_of(days=1, hours=11, minutes=30), span_of(hours=-47, minutes=-59)]
for _span in _ROUND_SPANS:
    for _second in [
        span_round_of(None, "day"),
        span_round_of("day", "hour"),
        span_round_of(None, "hour", "half_expand", 6),
        span_round_of("hour", "minute"),
        span_round_of(None, "week"),
    ]:
        for _relative in [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, APIA_EVE, LORD_HOWE_EVE]:
            case("span_round_zoned", _span, _second, _relative)
for _mode in rounding.MODES:
    for _relative in [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE]:
        case("span_round_zoned", span_of(hours=11, minutes=30), span_round_of(None, "day", _mode), _relative)
        case("span_round_zoned", span_of(hours=-35, minutes=-30), span_round_of("day", "hour", _mode, 12), _relative)
        case("span_round_zoned", span_of(days=1, hours=11), span_round_of(None, "day", _mode), _relative)
for _span, _second, _relative in [
    (span_of(months=1, days=20), span_round_of(None, "month"), NEW_YORK_JAN),
    (span_of(months=1, days=20), span_round_of("year", "day", "half_expand"), NEW_YORK_FOLD_EVE),
    (span_of(days=40), span_round_of(None, "week", "half_expand", 2), SAO_PAULO_EVE),
    (span_of(hours=36), span_round_of(None, "day", "half_expand", 2), EST_EVE),
    (ZERO, span_round_of(None, "day"), NEW_YORK_GAP_EVE),
    (span_of(days=1), span_round_of(None, "day"), UTC_MAX),
    (span_of(days=-1), span_round_of(None, "hour"), UTC_MIN),
    (span_of(hours=1), span_round_of(None, "minute"), UTC_MAX),
    (span_of(hours=1), span_round_of("minute", "hour"), NEW_YORK_GAP_EVE),
    (span_of(hours=1), span_round_of(None, "day", "half_expand", 0), NEW_YORK_GAP_EVE),
    (span_of(hours=1), span_round_of("month", "day", days_are_24_hours=True), NEW_YORK_GAP_EVE),
]:
    case("span_round_zoned", _span, _second, _relative)
for _span in [
    span_of(days=1),
    span_of(days=-1, hours=-2),
    span_of(months=1),
    span_of(hours=26),
    ZERO,
    span_of(weeks=1, nanoseconds=1),
]:
    for _relative in [NEW_YORK_GAP_EVE, NEW_YORK_FOLD_EVE, APIA_EVE]:
        case("span_to_duration_zoned", _span, _relative)
case("span_to_duration_zoned", span_of(days=1), UTC_MAX)
case("span_to_duration_zoned", span_of(days=-1), UTC_MIN)
case("span_to_duration_zoned", span_of(years=-1), FIXED_MIN_MIN)

# --- the oracle (oracle.py) ---


def _rust_zoned_difference(difference):
    """`ZdArg(zoned, largest, smallest, mode, increment)` (`ZdArg::diff` makes the `ZonedDifference`)."""
    builder = difference["round"]
    largest = builder["largest"].get("some")
    return "ZdArg({}, {}, Some(jiff::Unit::{}), Some(jiff::RoundMode::{}), Some({}))".format(
        _rust_zoned(difference["zoned"]),
        "None" if largest is None else "Some(jiff::Unit::{})".format(rounding.RUST_UNITS[largest]),
        rounding.RUST_UNITS[builder["smallest"]],
        rounding.RUST_MODES[builder["mode"]],
        builder["increment"],
    )


_ROUND = "jiff::SpanRound::new().largest(jiff::Unit::{U2}).smallest(jiff::Unit::{RI3[0]}).increment({RI3[1]})"
ORACLE = {
    "zoned_difference_new": "zd_out(&ZdArg({ZD0}, None, None, None, None), |d| d)",
    "zoned_difference_smallest": "zd_out(&{ZDF0}, |d| d.smallest(jiff::Unit::{U1}))",
    "zoned_difference_largest": "zd_out(&{ZDF0}, |d| d.largest(jiff::Unit::{U1}))",
    "zoned_difference_mode": "zd_out(&{ZDF0}, |d| d.mode(jiff::RoundMode::{M1}))",
    "zoned_difference_increment": "zd_out(&{ZDF0}, |d| d.increment({a1}))",
    "zoned_difference_until_with_largest_unit": "zr_catch(|| zd_until_lu(&{ZDF0}, &{ZD1}))",
    "zoned_until_outcome": "zu_outcome(&{ZDF0}, &{ZD1})",
    "zoned_until": "zr_catch(|| {ZD0}.until({ZDF1}.diff()))",
    "zoned_since": "zr_catch(|| {ZD0}.since({ZDF1}.diff()))",
    "zoned_duration_until": "{ZD0}.duration_until(&{ZD1})",
    "zoned_duration_since": "{ZD0}.duration_since(&{ZD1})",
    "relative_zoned_until": "zr_catch(|| rz_until(&{ZD0}, jiff::Unit::{U1}, &{ZD2}))",
    "relative_zoned_into_relative_span": "zr_catch(|| rz_relspan({ZD0}, jiff::Unit::{U1}, {SP2}))",
    "span_unit_start_and_end_zoned": "unit_start_end_z(&{ZD0}, {SP1}, jiff::Unit::{U2}, {a3})",
    "span_nudge_relative_calendar_zoned": "nudge_cal_z({SP0}, &{ZD1}, &{ZD2}, jiff::Unit::{RI3[0]}, {RI3[1]}, "
    "jiff::RoundMode::{M4})",
    "span_nudge_relative_zoned_time": "nudge_zt({SP0}, &{ZD1}, jiff::Unit::{RI2[0]}, {RI2[1]}, jiff::RoundMode::{M3})",
    "span_nudge_bubble_zoned": "bubble_z({NU0}, {RZS1}, jiff::Unit::{U2}, jiff::Unit::{U3})",
    "span_relative_round_zoned": "zr_catch(|| {SP1}.round("
    + _ROUND
    + ".mode(jiff::RoundMode::{M4}).relative(&{ZD0})))",
    "span_checked_add_zoned": "zr_catch(|| {SP0}.checked_add(({SP1}, &{ZD2})))",
    "span_checked_sub_zoned": "zr_catch(|| {SP0}.checked_sub(({SP1}, &{ZD2})))",
    "span_checked_add_duration_zoned": "zr_catch(|| {SP0}.checked_add(({S1}, &{ZD2})))",
    "span_checked_sub_duration_zoned": "zr_catch(|| {SP0}.checked_sub(({S1}, &{ZD2})))",
    "span_compare_zoned": "zr_catch(|| {SP0}.compare(({SP1}, &{ZD2})))",
    "span_total_zoned": "zr_catch(|| {SP0}.total((jiff::Unit::{U1}, &{ZD2})))",
    "span_round_zoned": "zr_catch(|| {SP0}.round({SPR1}.relative(&{ZD2})))",
    "span_to_duration_zoned": "zr_catch(|| {SP0}.to_duration(&{ZD1}))",
}

ORACLE_ARGS = {
    ZONED_DIFFERENCE: ("ZDF", _rust_zoned_difference),
    RELATIVE_SPAN_ZONED: (
        "RZS",
        lambda relative_span: "RZS({}, {}, {})".format(
            span._rust_span(relative_span["span"]),
            _rust_zoned(relative_span["start"]),
            _rust_zoned(relative_span["end"]),
        ),
    ),
}

ORACLE_ENUM_ARGS = {}

# `ZdArg`/`zd_out`: a `ZonedDifference` and its JSON (the rounding from its `Debug` text); `zr_catch`: jiff's
# panics in `Zoned::until` (and `unit_start_and_end`'s assertion, signed duration overflows) as errors; `rz_*`,
# `RZS`, `unit_start_end_z`, `nudge_*_z`, `nudge_zt`, `bubble_z`: jiff's internal `RelativeZoned`, `RelativeSpan`
# (zoned), `unit_start_and_end`, `Nudge::relative_calendar`/`relative_zoned_time`/`bubble` with a zoned reference
# (src/span.rs) over the public API, their errors as jiff's context chains.
ORACLE_OUT = r"""
// a `ZonedDifference`'s zoned datetime and the settings made (unset: `None`)
struct ZdArg(jiff::Zoned, Option<jiff::Unit>, Option<jiff::Unit>, Option<jiff::RoundMode>, Option<i64>);

impl ZdArg {
    fn diff(&self) -> jiff::ZonedDifference<'_> {
        let mut d = jiff::ZonedDifference::new(&self.0);
        if let Some(u) = self.1 { d = d.largest(u); }
        if let Some(u) = self.2 { d = d.smallest(u); }
        if let Some(m) = self.3 { d = d.mode(m); }
        if let Some(i) = self.4 { d = d.increment(i); }
        d
    }
}

struct ZdJson(String);

impl Out for ZdJson {
    fn out(&self) -> String { self.0.clone() }
}

fn zd_out(a: &ZdArg, f: impl for<'a> FnOnce(jiff::ZonedDifference<'a>) -> jiff::ZonedDifference<'a>) -> ZdJson {
    let s = format!("{:?}", f(a.diff()));
    ZdJson(format!("{{\"zoned\":{},\"round\":{}}}", a.0.out(), span_round_json(&s)))
}

// `ZonedDifference::until_with_largest_unit` (no rounding): `until` with the largest unit it takes
fn zd_until_lu(a: &ZdArg, z: &jiff::Zoned) -> Result<jiff::Span, jiff::Error> {
    let largest = a.1.unwrap_or_else(|| a.2.unwrap().max(jiff::Unit::Hour));
    z.until((largest, &a.0))
}

// `ZonedDifference::until_with_largest_unit`'s span or panic (its variant)
struct ZuOut(Result<jiff::Span, &'static str>);

impl Out for ZuOut {
    fn out(&self) -> String {
        match &self.0 {
            Ok(s) => format!("{{\"span\":{}}}", s.out()),
            Err(v) => format!("\"{}\"", v),
        }
    }
}

fn zu_outcome(a: &ZdArg, z: &jiff::Zoned) -> Result<ZuOut, String> {
    match zr_catch(std::panic::AssertUnwindSafe(|| zd_until_lu(a, z))) {
        Ok(s) => Ok(ZuOut(Ok(s))),
        Err(e) if e == ZU_NEGATIVE => Ok(ZuOut(Err("overshoot_negative"))),
        Err(e) if e == ZU_TWICE => Ok(ZuOut(Err("overshoot_twice"))),
        Err(e) => Err(e),
    }
}

const ZU_NEGATIVE: &str = "jiff-port: zoned until overshot a negative span";
const ZU_TWICE: &str = "jiff-port: zoned until overshot twice";

fn zr_catch<T, E: std::fmt::Display>(f: impl FnOnce() -> Result<T, E> + std::panic::UnwindSafe) -> Result<T, String> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f);
    let _ = std::panic::take_hook();
    match r {
        Ok(v) => v.map_err(|e| e.to_string()),
        Err(p) => {
            let m = p.downcast_ref::<&str>().map(|s| s.to_string()).or_else(|| p.downcast_ref::<String>().cloned());
            Err(match m.as_deref() {
                Some("this should be an error") => ZU_NEGATIVE.to_string(),
                Some("this should be an error too") => ZU_TWICE.to_string(),
                Some(t) if t.starts_with("assertion `left != right` failed") => UNIT_ZERO.to_string(),
                // the signed duration arithmetic of the invariant forms (span.rs `sd_catch`'s)
                Some(t) if t.starts_with("overflow when") => SD_OVERFLOW.to_string(),
                other => format!("jiff-port: unexpected panic {:?}", other),
            })
        }
    }
}

fn rz_until(z: &jiff::Zoned, u: jiff::Unit, other: &jiff::Zoned) -> Result<jiff::Span, String> {
    z.until((u, other)).map_err(|e| {
        format!("failed to get span between zoned datetimes with largest unit set to '{}': {}", plural(u), e)
    })
}

struct RZS(jiff::Span, jiff::Zoned, jiff::Zoned);

impl Out for RZS {
    fn out(&self) -> String {
        format!("{{\"span\":{},\"start\":{},\"end\":{}}}", self.0.out(), self.1.out(), self.2.out())
    }
}

fn rz_relspan(z: jiff::Zoned, u: jiff::Unit, s: jiff::Span) -> Result<RZS, String> {
    let end = z.checked_add(s).map_err(|e| e.to_string())?;
    Ok(RZS(rz_until(&z, u, &end)?, z, end))
}

fn rz_add(z: &jiff::Zoned, s: jiff::Span) -> Result<jiff::SignedDuration, String> {
    Ok(z.checked_add(s).map_err(|e| e.to_string())?.timestamp().as_duration())
}

fn unit_start_end_z(z: &jiff::Zoned, s: jiff::Span, u: jiff::Unit, amount: i64) -> Result<USE, String> {
    let amount = sp_get(s, u).checked_add(amount).unwrap();
    let span_amount = sp_try(s, u, amount).map_err(|e| e.to_string())?;
    let r0 = rz_add(z, s)?;
    let r1 = rz_add(z, span_amount)?;
    if r0 == r1 {
        return Err(UNIT_ZERO.to_string());
    }
    Ok(USE(r0, r1))
}

fn nudge_cal_z(bal: jiff::Span, start: &jiff::Zoned, end: &jiff::Zoned, iu: jiff::Unit, iv: i64, m: jiff::RoundMode)
    -> Result<NU, String> {
    let sign = bal.signum() as i64;
    let truncated = iv * (sp_get(bal, iu) / iv);
    let s = sp_try(sp_lower(bal, iu, false), iu, truncated).map_err(|e| e.to_string())?;
    let USE(r0, r1) = unit_start_end_z(start, s, iu, sign * iv)?;
    let progress = end.timestamp().as_duration() - r0;
    let inc = (r1 - r0).abs();
    let rounded = jiff::SignedDuration::from_nanos_i128(round_by_i128(m, progress.as_nanos(), inc.as_nanos()));
    let grew = sign == (rounded - progress).signum() as i64;
    let s = sp_try(s, iu, truncated + iv * (rounded.as_secs() / inc.as_secs())).map_err(|e| e.to_string())?;
    Ok(NU(s, if grew { r1 } else { r0 }, grew))
}

fn nudge_zt(bal: jiff::Span, start: &jiff::Zoned, iu: jiff::Unit, iv: i64, m: jiff::RoundMode) -> Result<NU, String> {
    let sign = bal.signum() as i64;
    let inc = unit_duration(iu).unwrap().as_nanos() * iv as i128;
    let round = |d: jiff::SignedDuration| jiff::SignedDuration::from_nanos_i128(round_by_i128(m, d.as_nanos(), inc));
    let mut rt = round(sp_inv(sp_lower(bal, jiff::Unit::Day, true)));
    let USE(r0, r1) = unit_start_end_z(start, sp_lower(bal, jiff::Unit::Day, false), jiff::Unit::Day, sign)?;
    let beyond = rt - (r1 - r0);
    let mut delta = 0;
    let end = if beyond.is_zero() || beyond.signum() as i64 == sign {
        delta = 1;
        rt = round(beyond);
        r1 + rt
    } else {
        r0 + rt
    };
    let s = sp_from_inv(jiff::Unit::Hour, rt).map_err(|e| {
        format!("failed to convert rounded nanoseconds to span for largest unit set to 'hours': {}", e)
    })?;
    let s = s.years(bal.get_years()).months(bal.get_months()).weeks(bal.get_weeks());
    let s = s.try_days(bal.get_days() as i64 + delta).map_err(|e| e.to_string())?;
    Ok(NU(s, end, delta != 0))
}

fn bubble_z(n: NU, rs: RZS, smallest: jiff::Unit, largest: jiff::Unit) -> Result<jiff::Span, String> {
    use jiff::Unit::*;
    if !n.2 || smallest == Week {
        return Ok(n.0);
    }
    let smallest = smallest.max(Day);
    let mut balanced = n.0;
    let sign = balanced.signum() as i64;
    for u in [Week, Month, Year] {
        if u <= smallest {
            continue;
        }
        if u > largest {
            break;
        }
        if u == Week && largest != Week {
            continue;
        }
        let start = sp_lower(balanced, u, false);
        let end = sp_try(start, u, sp_get(start, u) + sign).map_err(|e| e.to_string())?;
        let beyond = n.1 - rz_add(&rs.1, end)?;
        if beyond.is_zero() || beyond.signum() as i64 == sign {
            balanced = end;
        } else {
            break;
        }
    }
    Ok(balanced)
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

_UNIT_TEXT = {rounding.PLURAL[unit]: unit for unit in rounding.UNITS}
_UNIT_TEXT.update({unit: unit for unit in rounding.UNITS})
# jiff's context errors of this area (their text leads the chain), by their text
_CONTEXTS = [
    ("failed to add days to date in zoned datetime", "zoned_add_days"),
    ("failed to convert intermediate datetime to zoned timestamp", "zoned_convert_intermediate_datetime"),
    ("could not compute normalized relative span from zoned datetime", "span_to_duration_zoned_failed"),
    ("jiff-port: zoned until overshot a negative span", "zoned_until_overshoot_negative"),
    ("jiff-port: zoned until overshot twice", "zoned_until_overshoot_twice"),
]


def oracle_error(text):
    """The `[variant, payload]` of this area's error text, or None for another error's."""
    import re

    for prefix, variant in _CONTEXTS:
        if text.startswith(prefix):
            return [variant, None]
    match = re.match(r"failed to get span between zoned datetimes with largest unit set to '([a-z]+)'", text)
    if match:
        return ["span_between_zoned_failed", _UNIT_TEXT[match.group(1)]]
    match = re.match(r"computing the span between zoned datetimes, with ([a-z]+) units", text)
    if match:
        return ["zoned_mismatch_time_zone_until", _UNIT_TEXT[match.group(1)]]
    return None
