"""Span arithmetic relative to a civil date or datetime (jiff src/span.rs's `SpanRelativeTo`, `SpanArithmetic`,
`SpanTotal`, `SpanCompare`, `SpanRound` with a relative; src/civil/date.rs, datetime.rs, time.rs's span arithmetic,
`until`/`since` and their `*Difference` builders).

- `span_relative_to` is jiff's `SpanRelativeTo` without its zoned kind (time zones are a later phase): `civil`
  (a datetime; `From<Date>` is the date at midnight) or `days_are_24_hours`. jiff resolves it per largest unit
  (`to_relative`): below days, and with `days_are_24_hours`, the invariant forms of span.py (`days_are_24_hours`
  true) are jiff's; above, the civil reference is jiff's `RelativeCivil` (`relative_civil`: the datetime and its UTC
  timestamp).
- The `span_*_relative` functions are the `Span` methods with a relative reference: `span_checked_add_relative` is
  `checked_add((span, relative))`, `span_round_relative` is `round(options.relative(relative))` (the reference
  replaces the builder's `days_are_24_hours`), and so on.
- jiff's `DateArithmetic`, `DateTimeArithmetic` and `TimeArithmetic` take a span or a signed duration: the functions
  are `<type>_checked_add` (a span) and `<type>_checked_add_duration` (a signed duration), and so on. A signed
  duration of `i64::MIN` seconds negates (`checked_sub`, `saturating_sub`, `wrapping_sub`) into jiff's unsigned
  duration, as jiff does: it can't be added (`duration_range_unsigned`), saturates to the maximum and wraps exactly.
- `DateDifference`, `DateTimeDifference` and `TimeDifference` are `<type>_difference` (the value and jiff's
  `SpanRound`, a `span_round_builder` whose `days_are_24_hours` stays false), with jiff's setters.
- jiff's errors are chains of contexts: the outermost is the variant here (`datetime_add_span_date_failed` for any
  error adding a span's date units to a datetime's date, ...), as in round.py and span.py.
- jiff asserts (panics) where a relative unit has no length (`unit_start_and_end`: `Span::total` of a zero span to a
  calendar unit): that's `span_relative_unit_zero_length` here.

Not ported here: `Zoned` references (zoned_relative.py's) and `UnsignedDuration` arguments (unsigned_duration.py's
`span_checked_add_unsigned_duration_relative`, ...). Not ported: the `From` conversions of the
builders (`(Unit, Date)`, ...: the setters make the same values)."""

import re
from collections import namedtuple

from . import civil as civil_area
from . import duration as duration_area
from . import round as round_area
from . import span as span_area
from . import time as time_area
from .civil import DATE, DATETIME, TIME
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOSECONDS_PER_CIVIL_DAY,
    NANOSECONDS_PER_SECOND,
    SECONDS_PER_CIVIL_DAY,
    BOUND,
    Case,
    enum,
    error,
    function,
    option,
    struct,
    struct_named,
)
from .timestamp import TIMESTAMP

SPAN, UNIT, RANK, FIELDS = span_area.SPAN, round_area.UNIT, round_area.RANK, span_area.FIELDS
ROUND_BUILDER = span_area.ROUND_BUILDER
CALENDAR = ["years", "months", "weeks", "days"]
TIME_FIELDS = [field for field, _, _ in FIELDS if field not in CALENDAR]

RELATIVE_TO = enum("span_relative_to", ("civil", DATETIME), "days_are_24_hours")
RELATIVE_CIVIL = struct("relative_civil", ("datetime", DATETIME), ("timestamp", TIMESTAMP))
# jiff's `RelativeSpan` of a civil reference: the balanced span between `start` and `end`
RELATIVE_SPAN = struct("relative_span", ("span", SPAN), ("start", RELATIVE_CIVIL), ("end", RELATIVE_CIVIL))
NUDGE = struct(
    "span_nudge", ("span", SPAN), ("rounded_relative_end", duration_area.SIGNED_DURATION), ("grew_big_unit", "bool")
)
# `unit_start_and_end`'s pair of durations (the reference plus a span, and plus the span with one unit more)
UNIT_START_END = struct(
    "span_unit_start_end", ("start", duration_area.SIGNED_DURATION), ("end", duration_area.SIGNED_DURATION)
)
# jiff's `(Time, Span)` of `Time::overflowing_add` and `(Time, SignedDuration)` of `overflowing_add_duration`
TIME_SPAN_OVERFLOW = struct("time_span_overflow", ("time", TIME), ("span", SPAN))
TIME_DURATION_OVERFLOW = struct("time_duration_overflow", ("time", TIME), ("duration", duration_area.SIGNED_DURATION))
DIFFERENCES = [("date", DATE), ("datetime", DATETIME), ("time", TIME)]
DIFFERENCE = {
    type_name: struct(type_name + "_difference", (type_name, type_), ("round", ROUND_BUILDER))
    for type_name, type_ in DIFFERENCES
}

# a date difference's smallest or largest unit below days (jiff's `UnitConfigError::CivilDate`)
error("unit_not_allowed_civil_date", UNIT)
# a time difference's smallest or largest unit of days or more (`UnitConfigError::CivilTime`)
error("unit_not_allowed_civil_time", UNIT)
# a span with calendar units added to a time (the largest such unit: `CalendarUnitsNotAllowed`)
error("span_calendar_units_not_allowed", UNIT)
# adding to a time overflowed its day (jiff's `OverflowTimeNanoseconds`)
error("time_overflow_nanoseconds")
# a signed duration's days exceed a date's (`OverflowDaysDuration`)
error("date_overflow_days_duration")
# adding a span to a datetime: its date units to the date, its time units to the time, the time's overflowing days
# to the date; adding a signed duration: the overflowing days to the date (jiff's `FailedAdd*` contexts)
error("datetime_add_span_date_failed")
error("datetime_add_span_time_failed")
error("datetime_add_span_overflowing_failed")
error("datetime_add_duration_overflowing_failed")
# a relative datetime has no UTC timestamp (`ConvertDateTimeToTimestamp`)
error("span_relative_datetime_to_timestamp")
# the span between two relative datetimes with the largest unit (`FailedSpanBetweenDateTimes`)
error("span_between_datetimes_failed", UNIT)
# `Span::to_duration` with a civil reference failed (`ToDurationCivil`)
error("span_to_duration_civil_failed")
# a relative unit of no length (jiff's assertion in `unit_start_and_end`)
error("span_relative_unit_zero_length")


def _local_field(context, local):
    return lambda *fields: context.get(context.use(local), *fields)


def _parameter_field(context, param):
    return lambda *fields: context.get(context.parameter(param), *fields)


def _unit(context, unit):
    return context.enum(UNIT, unit)


def _rank(context, unit):
    return round_area.rank(context, unit)


def _rank_compare(context, op, unit, other_unit):
    """A bool: the rank of the unit `unit` (an expression) compared (`op`, a Context comparison) with the unit
    `other_unit`'s."""
    return op(_rank(context, unit), context.constant(RANK[other_unit], "i8"))


def _sign_of(context, value, primitive):
    """The sign (an i8: -1, 0, 1) of the `primitive` value `value()` (a thunk)."""
    return context.if_(
        context.greater(value(), context.constant(0, primitive)),
        context.constant(1, "i8"),
        context.if_(
            context.less(value(), context.constant(0, primitive)), context.constant(-1, "i8"), context.constant(0, "i8")
        ),
    )


def _context_let(context, local, call, variant, payload=None):
    """Binds `local` to the value of the fallible call `call` (Context.call_result's union), failing with the error
    `variant` (jiff's context) when it fails."""
    result_name = context.fresh("call_result")
    arms = [("ok", context.use(result_name)), ("err", context.fail(variant, payload() if payload else None))]
    return context.let(local, context.match(call, arms, bind=result_name))


def _all_zero(context, span_field, fields):
    out = None
    for field in fields:
        zero = context.equal(span_field(field), context.constant(0, span_area.PRIMITIVE_OF[field]))
        out = zero if out is None else context.and_(out, zero)
    return out


def _signed(context, span_field, field):
    """The signed value (an i64) of the span's field `field` (`span_field` reads a field)."""
    return context.multiply(context.wrap(span_field("sign"), "i64"), context.wrap(span_field(field), "i64"))


def _signed_duration_compare(context, left, right):
    """The ordering (an i8) of the signed durations `left()`, `right()` (thunks)."""
    less = context.or_(
        context.less(context.get(left(), "secs"), context.get(right(), "secs")),
        context.and_(
            context.equal(context.get(left(), "secs"), context.get(right(), "secs")),
            context.less(context.get(left(), "nanos"), context.get(right(), "nanos")),
        ),
    )
    equal = context.and_(
        context.equal(context.get(left(), "secs"), context.get(right(), "secs")),
        context.equal(context.get(left(), "nanos"), context.get(right(), "nanos")),
    )
    return context.if_(
        less, context.constant(-1, "i8"), context.if_(equal, context.constant(0, "i8"), context.constant(1, "i8"))
    )


def _signed_duration_sign(context, duration):
    return duration_area.signum_of(context, duration)


def _date_compare(context, left, right):
    """The ordering (an i8) of the dates `left(field)`, `right(field)` (field readers)."""
    out = context.constant(0, "i8")
    for field, primitive in reversed([("year", "i16"), ("month", "i8"), ("day", "i8")]):
        out = context.if_(
            context.less(left(field), right(field)),
            context.constant(-1, "i8"),
            context.if_(context.greater(left(field), right(field)), context.constant(1, "i8"), out),
        )
    return out


def _date_equal(context, left, right):
    return context.and_(
        context.and_(context.equal(left("year"), right("year")), context.equal(left("month"), right("month"))),
        context.equal(left("day"), right("day")),
    )


def _time_equal(context, left, right):
    out = None
    for field in ["hour", "minute", "second", "subsec_nanosecond"]:
        same = context.equal(left(field), right(field))
        out = same if out is None else context.and_(out, same)
    return out


def _constant_i128(context, value):
    return context.call("i128_from_i64", context.constant_i64(value))


def _div_euclid_i128(context, value, divisor, quotient, remainder):
    """Statements binding the i128 locals `quotient` and `remainder` to `value().div_euclid(divisor)` and
    `value().rem_euclid(divisor)` (`divisor` > 0, an i64 constant), to splice into the statements using them (a
    `sequence` scopes its `let`s)."""
    return [
        context.let(quotient, context.call("i128_divide", value(), _constant_i128(context, divisor))),
        context.let(remainder, context.call("i128_remainder", value(), _constant_i128(context, divisor))),
        context.if_(
            context.call("i128_less", context.use(remainder), _constant_i128(context, 0)),
            context.sequence(
                context.set(
                    context.use(quotient),
                    context.call("i128_subtract", context.use(quotient), _constant_i128(context, 1)),
                ),
                context.set(
                    context.use(remainder),
                    context.call("i128_add", context.use(remainder), _constant_i128(context, divisor)),
                ),
            ),
        ),
    ]


DIV_EUCLID_CALLS = ["i128_from_i64", "i128_divide", "i128_remainder", "i128_less", "i128_subtract", "i128_add"]


def _round_default(context, mode, smallest, largest=None):
    """A `SpanRound::new()` with the mode and smallest unit (variant names) set, and the largest unit (an
    expression) when given."""
    largest_option = context.none(option(UNIT)) if largest is None else context.some(option(UNIT), largest)
    return context.new(
        ROUND_BUILDER,
        largest=largest_option,
        smallest=_unit(context, smallest),
        mode=context.enum(round_area.ROUND_MODE, mode),
        increment=context.constant_i64(1),
        days_are_24_hours=context.constant(False, "bool"),
    )


def _round_days_are_24_hours(context, rounding):
    """The rounding builder read by `rounding` with `days_are_24_hours` set (jiff's relative reference replaced by
    it)."""
    kept = {name: rounding(name) for name in ["largest", "smallest", "mode", "increment"]}
    return context.new(ROUND_BUILDER, days_are_24_hours=context.constant(True, "bool"), **kept)


# --- kinds of relative reference (jiff's `Relative`: civil here, zoned in zoned_relative.py) ---

# A kind of relative reference, over which the helpers and span methods below are factories (`kind` their first
# parameter): `names` maps a civil function's name (and `span_to_duration_civil_failed`, an error variant) to the kind's
# (None: the kind has no such function, as the zoned kind has no `relative_civil_new`; absent: the same); `reference` is
# the reference's type in the helpers (the civil one is `relative_civil`); `relative_span` the relative span's struct;
# `param` the span methods' `relative` parameter type; `by_relative(context, unit, invariant, body)` is
# `SpanRelativeTo::to_relative(unit())`: `invariant()` (statements) where the reference resolves to the invariant forms,
# else `body(start_statement, start)` (a list of statements), where `start_statement(variant=None)` makes the statement
# binding the reference (failing with the error `variant` when given, the kind's conversion error) and `start()` reads
# it; `nudge(context, increment, largest, calendar, invariant)` chooses the nudge of `Relative::round` (`calendar` and
# `invariant` the two nudge calls, `increment` the increment reader, `largest` the largest unit thunk); `round_calls`
# are the extra functions that choice calls; `keep(context, reference)` is the relative span's copy of the reference (a
# parameter: the zoned one's is cloned, jiff's `Relative::Zoned` holding a borrow), calling `keep_calls`.
RelativeKind = namedtuple(
    "RelativeKind",
    ["names", "reference", "relative_span", "param", "by_relative", "nudge", "round_calls", "keep", "keep_calls"],
)


def kind_name(kind, name):
    """The kind's name of the civil name `name`."""
    return kind.names.get(name, name)


def kind_calls(kind, calls):
    """The callee list `calls` (civil names) in the kind's names, without those the kind lacks."""
    return [kind_name(kind, name) for name in calls if kind_name(kind, name) is not None]


def _by_relative(context, unit, invariant, body):
    """The civil kind's `by_relative`: `invariant()` for `days_are_24_hours` (span.py's forms with
    `days_are_24_hours` true fail for years and months as jiff does) and for a civil reference with `unit` below
    days, the body over the civil reference (`relative_civil_new` of the datetime) otherwise."""
    datetime = lambda: context.use("__relative")  # noqa: E731

    def start_statement(variant=None):
        if variant is None:
            return context.let("start", context.call("relative_civil_new", datetime()))
        return _context_let(context, "start", context.call_result("relative_civil_new", datetime()), variant)

    return context.match(
        context.parameter("relative"),
        [
            (
                "civil",
                context.sequence(
                    context.if_(_rank_compare(context, context.less, unit(), "day"), invariant()),
                    *body(start_statement, lambda: context.use("start")),
                ),
            ),
            ("days_are_24_hours", invariant()),
        ],
        bind="__relative",
    )


def _civil_nudge(context, increment, largest, calendar, invariant):
    """The civil kind's `nudge`: by calendar lengths for an increment of weeks or more, invariantly otherwise."""
    return context.if_(_rank_compare(context, context.greater, increment("unit"), "day"), calendar, invariant)


CIVIL = RelativeKind(
    {},
    RELATIVE_CIVIL,
    RELATIVE_SPAN,
    RELATIVE_TO,
    _by_relative,
    _civil_nudge,
    [],
    lambda context, reference: reference,
    [],
)


# --- the relative reference ---


@function("span_relative_to_from_date", [("date", DATE)], RELATIVE_TO, calls=["time_min"])
def span_relative_to_from_date(context):
    return context.return_(
        context.enum(
            RELATIVE_TO, "civil", context.new(DATETIME, date=context.parameter("date"), time=context.call("time_min"))
        )
    )


@function("span_relative_to_from_datetime", [("datetime", DATETIME)], RELATIVE_TO)
def span_relative_to_from_datetime(context):
    return context.return_(context.enum(RELATIVE_TO, "civil", context.parameter("datetime")))


@function("span_relative_to_days_are_24_hours", [], RELATIVE_TO)
def span_relative_to_days_are_24_hours(context):
    return context.return_(context.enum(RELATIVE_TO, "days_are_24_hours"))


# --- span units by a unit value ---


@function("span_get_unit", [("span", SPAN), ("unit", UNIT)], "i64")
def span_get_unit(context):
    """jiff's `Span::get_unit`: the unit's signed value."""
    span_field = _parameter_field(context, "span")
    return context.return_(
        context.match(
            context.parameter("unit"),
            [(unit, _signed(context, span_field, span_area.FIELD_OF[unit])) for unit in round_area.UNITS],
        )
    )


@function(
    "span_try_unit",
    [("span", SPAN), ("unit", UNIT), ("value", "i64")],
    SPAN,
    fallible=True,
    calls=["span_try_" + field for field, _, _ in FIELDS],
)
def span_try_unit(context):
    """jiff's `Span::try_unit`."""
    arms = [
        (
            unit,
            context.return_(
                context.call(
                    "span_try_" + span_area.FIELD_OF[unit], context.parameter("span"), context.parameter("value")
                )
            ),
        )
        for unit in round_area.UNITS
    ]
    return context.match(context.parameter("unit"), arms)


def _lower_units_function(name, keep_below):
    @function(name, [("span", SPAN), ("unit", UNIT)], SPAN, calls=["unit_rank"])
    def lower(context):
        """jiff's `Span::only_lower` (the units below `unit` kept) or `without_lower` (those below dropped); the
        span becomes zero when every unit is."""
        span_field = _parameter_field(context, "span")
        kept = _local_field(context, "lowered")
        fields = {}
        for field, primitive, _ in FIELDS:
            below = context.greater(
                _rank(context, context.parameter("unit")), context.constant(RANK[span_area.UNIT_OF[field]], "i8")
            )
            fields[field] = (
                context.if_(below, span_field(field), context.constant(0, primitive))
                if keep_below
                else context.if_(below, context.constant(0, primitive), span_field(field))
            )
        sign = context.if_(
            _all_zero(context, kept, [field for field, _, _ in FIELDS]), context.constant(0, "i8"), kept("sign")
        )
        return context.sequence(
            context.let("lowered", context.new(SPAN, sign=span_field("sign"), **fields)),
            context.return_(context.new(SPAN, sign=sign, **{field: kept(field) for field, _, _ in FIELDS})),
        )


_lower_units_function("span_only_lower", True)
_lower_units_function("span_without_lower", False)


def _with_calendar(context, span, source):
    """Statements setting the span local `span`'s years, months, weeks and days to the span `source`'s (a field
    reader), jiff's `.years(..).months(..).weeks(..).days(..)` (re-signing as they do)."""
    return context.sequence(
        *[
            context.set(
                context.use(span), context.call("span_try_" + field, context.use(span), _signed(context, source, field))
            )
            for field in CALENDAR
        ]
    )


# --- relative civil datetimes ---

UTC_CALLS = ["offset_utc", "offset_to_timestamp"]


def _utc(context, local, datetime):
    """Binds `local` to the UTC timestamp of the datetime `datetime` (an expression), failing as jiff's
    `ConvertDateTimeToTimestamp`."""
    call = context.call_result("offset_to_timestamp", context.call("offset_utc"), datetime)
    return _context_let(context, local, call, "span_relative_datetime_to_timestamp")


@function("relative_civil_new", [("datetime", DATETIME)], RELATIVE_CIVIL, fallible=True, calls=UTC_CALLS)
def relative_civil_new(context):
    return context.sequence(
        _utc(context, "timestamp", context.parameter("datetime")),
        context.return_(
            context.new(RELATIVE_CIVIL, datetime=context.parameter("datetime"), timestamp=context.use("timestamp"))
        ),
    )


def _relative_add(name, argument, type_, add):
    @function(
        name, [("relative", RELATIVE_CIVIL), (argument, type_)], RELATIVE_CIVIL, fallible=True, calls=[add] + UTC_CALLS
    )
    def relative_add(context):
        return context.sequence(
            context.let(
                "datetime",
                context.call(add, context.get(context.parameter("relative"), "datetime"), context.parameter(argument)),
            ),
            _utc(context, "timestamp", context.use("datetime")),
            context.return_(
                context.new(RELATIVE_CIVIL, datetime=context.use("datetime"), timestamp=context.use("timestamp"))
            ),
        )


_relative_add("relative_civil_checked_add", "span", SPAN, "datetime_checked_add")
_relative_add(
    "relative_civil_checked_add_duration", "duration", duration_area.SIGNED_DURATION, "datetime_checked_add_duration"
)


@function(
    "relative_civil_until",
    [("relative", RELATIVE_CIVIL), ("largest", UNIT), ("other", RELATIVE_CIVIL)],
    SPAN,
    fallible=True,
    calls=["datetime_difference_until_with_largest_unit"],
)
def relative_civil_until(context):
    """`RelativeCivil::until`: `datetime.until((largest, other.datetime))` (truncating to nanoseconds: no
    rounding)."""
    difference = context.new(
        DIFFERENCE["datetime"],
        datetime=context.get(context.parameter("other"), "datetime"),
        round=_round_default(context, "trunc", "nanosecond", context.parameter("largest")),
    )
    call = context.call_result(
        "datetime_difference_until_with_largest_unit",
        difference,
        context.get(context.parameter("relative"), "datetime"),
    )
    return context.sequence(
        _context_let(context, "span", call, "span_between_datetimes_failed", lambda: context.parameter("largest")),
        context.return_(context.use("span")),
    )


def into_relative_span_function(kind):
    add, until = kind_name(kind, "relative_civil_checked_add"), kind_name(kind, "relative_civil_until")

    @function(
        kind_name(kind, "relative_civil_into_relative_span"),
        [("relative", kind.reference), ("largest", UNIT), ("span", SPAN)],
        kind.relative_span,
        fallible=True,
        calls=[add, until] + kind.keep_calls,
    )
    def into_relative_span(context):
        """`Relative::into_relative_span`: the span balanced up to `largest` (jiff's assertion that the sign is kept
        never fails)."""
        return context.sequence(
            context.let("end", context.call(add, context.parameter("relative"), context.parameter("span"))),
            context.let(
                "balanced",
                context.call(until, context.parameter("relative"), context.parameter("largest"), context.use("end")),
            ),
            context.return_(
                context.new(
                    kind.relative_span,
                    span=context.use("balanced"),
                    start=kind.keep(context, context.parameter("relative")),
                    end=context.use("end"),
                )
            ),
        )


into_relative_span_function(CIVIL)


def _timestamp_duration(context, relative_civil):
    """The timestamp of the relative civil `relative_civil()` (a thunk) as a signed duration
    (`Relative::to_duration`)."""
    return duration_area.signed_duration_value(
        context,
        context.get(relative_civil(), "timestamp", "second"),
        context.get(relative_civil(), "timestamp", "nanosecond"),
    )


@function(
    "relative_duration_add",
    [("left", duration_area.SIGNED_DURATION), ("right", duration_area.SIGNED_DURATION)],
    duration_area.SIGNED_DURATION,
    calls=["signed_duration_add_unchecked"],
)
def relative_duration_add(context):
    """`lhs + rhs` of the durations of relative references and their differences (jiff's panicking `+`, never
    overflowing here: every value lies within a few times the span of all timestamps)."""
    return context.return_(
        context.call("signed_duration_add_unchecked", context.parameter("left"), context.parameter("right"))
    )


@function(
    "relative_duration_sub",
    [("left", duration_area.SIGNED_DURATION), ("right", duration_area.SIGNED_DURATION)],
    duration_area.SIGNED_DURATION,
    calls=["signed_duration_add_unchecked"],
)
def relative_duration_sub(context):
    """`left - right` (as `relative_duration_add`; `right` is never `SignedDuration::MIN`)."""
    negated = duration_area.signed_duration_negate(context, lambda: context.parameter("right"))
    return context.return_(context.call("signed_duration_add_unchecked", context.parameter("left"), negated))


def unit_start_and_end_function(kind):
    add = kind_name(kind, "relative_civil_checked_add")

    @function(
        kind_name(kind, "span_unit_start_and_end"),
        [("relative", kind.reference), ("span", SPAN), ("unit", UNIT), ("amount", "i64")],
        UNIT_START_END,
        fallible=True,
        calls=["span_get_unit", "span_try_unit", add],
    )
    def span_unit_start_and_end(context):
        """jiff's `unit_start_and_end`: the reference plus the span, and plus the span with `amount` more of `unit`
        (a unit of days or more: the sum never overflows). jiff asserts the two differ."""
        start_duration, end_duration = (lambda: context.use("start_duration")), (lambda: context.use("end_duration"))
        amount = context.add(
            context.call("span_get_unit", context.parameter("span"), context.parameter("unit")),
            context.parameter("amount"),
        )
        same = context.and_(
            context.equal(context.get(start_duration(), "secs"), context.get(end_duration(), "secs")),
            context.equal(context.get(start_duration(), "nanos"), context.get(end_duration(), "nanos")),
        )
        return context.sequence(
            context.let(
                "span_amount",
                context.call("span_try_unit", context.parameter("span"), context.parameter("unit"), amount),
            ),
            context.let("start", context.call(add, context.parameter("relative"), context.parameter("span"))),
            context.let("end", context.call(add, context.parameter("relative"), context.use("span_amount"))),
            context.let("start_duration", _timestamp_duration(context, lambda: context.use("start"))),
            context.let("end_duration", _timestamp_duration(context, lambda: context.use("end"))),
            context.if_(same, context.fail("span_relative_unit_zero_length")),
            context.return_(context.new(UNIT_START_END, start=start_duration(), end=end_duration())),
        )


unit_start_and_end_function(CIVIL)


# --- time arithmetic ---

TIME_OVERFLOW_CALLS = ["span_to_invariant_duration", "time_to_nanosecond", "time_nanosecond_to_time", "i128_as_i64"]


@function("span_calendar_unit", [("span", SPAN)], option(UNIT))
def span_calendar_unit(context):
    """The largest calendar unit the span has (jiff's `smallest_non_time_non_zero_unit_error`'s unit), none when it has
    time units only."""
    return context.sequence(
        *[
            context.if_(
                context.not_equal(
                    context.get(context.parameter("span"), field), context.constant(0, span_area.PRIMITIVE_OF[field])
                ),
                context.return_(context.some(option(UNIT), _unit(context, span_area.UNIT_OF[field]))),
            )
            for field in CALENDAR
        ],
        context.return_(context.none(option(UNIT))),
    )


def _calendar_units_check(context):
    """Fails as jiff's `smallest_non_time_non_zero_unit_error` when the span parameter `span` has calendar units (the
    largest; `span_calendar_unit` in the calls)."""
    return context.match(
        context.call("span_calendar_unit", context.parameter("span")),
        [
            ("some", context.fail("span_calendar_units_not_allowed", context.use("calendar_unit"))),
            ("none", context.sequence()),
        ],
        bind="calendar_unit",
    )


def _time_nanos_i128(context, time):
    return context.call("i128_from_i64", context.call("time_to_nanosecond", time))


@function(
    "time_overflowing_add",
    [("time", TIME), ("span", SPAN)],
    TIME_SPAN_OVERFLOW,
    fallible=True,
    calls=TIME_OVERFLOW_CALLS + DIV_EUCLID_CALLS + ["i128_multiply", "span_new", "span_try_days", "span_calendar_unit"],
)
def time_overflowing_add(context):
    """jiff's `Time::overflowing_add`: the time plus the span's (time) units, and the whole days overflowing."""
    invariant = lambda: context.use("invariant_duration")  # noqa: E731
    return context.sequence(
        _calendar_units_check(context),
        context.let("invariant_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        context.let(
            "sum",
            context.call(
                "i128_add",
                round_area.signed_duration_as_nanos(context, invariant),
                _time_nanos_i128(context, context.parameter("time")),
            ),
        ),
        *_div_euclid_i128(
            context, lambda: context.use("sum"), NANOSECONDS_PER_CIVIL_DAY, "overflow_days", "day_nanosecond"
        ),
        context.let(
            "days",
            context.call(
                "span_try_days", context.call("span_new"), context.call("i128_as_i64", context.use("overflow_days"))
            ),
        ),
        context.let(
            "result_time",
            context.call("time_nanosecond_to_time", context.call("i128_as_i64", context.use("day_nanosecond"))),
        ),
        context.return_(context.new(TIME_SPAN_OVERFLOW, time=context.use("result_time"), span=context.use("days"))),
    )


@function(
    "time_overflowing_add_duration",
    [("time", TIME), ("duration", duration_area.SIGNED_DURATION)],
    TIME_DURATION_OVERFLOW,
    fallible=True,
    calls=TIME_OVERFLOW_CALLS[1:] + DIV_EUCLID_CALLS + ["i128_multiply", "i128_to_i64"],
)
def time_overflowing_add_duration(context):
    """jiff's `Time::overflowing_add_duration` (its fast path over seconds computes the same): the overflowing days
    within a span's days."""
    days = lambda: context.use("days")  # noqa: E731
    return context.sequence(
        context.let(
            "sum",
            context.call(
                "i128_add",
                round_area.signed_duration_as_nanos(context, lambda: context.parameter("duration")),
                _time_nanos_i128(context, context.parameter("time")),
            ),
        ),
        *_div_euclid_i128(
            context, lambda: context.use("sum"), NANOSECONDS_PER_CIVIL_DAY, "overflow_days", "day_nanosecond"
        ),
        context.let(
            "days",
            context.match(
                context.call("i128_to_i64", context.use("overflow_days")),
                [("some", context.use("__days")), ("none", context.fail_bounds("span_days"))],
                "__days",
            ),
        ),
        context.check("days", "span_days"),
        context.let(
            "result_time",
            context.call("time_nanosecond_to_time", context.call("i128_as_i64", context.use("day_nanosecond"))),
        ),
        context.return_(
            context.new(
                TIME_DURATION_OVERFLOW,
                time=context.use("result_time"),
                duration=duration_area.signed_duration_value(
                    context,
                    context.multiply(days(), context.constant_i64(SECONDS_PER_CIVIL_DAY)),
                    context.constant(0, "i32"),
                ),
            )
        ),
    )


@function("time_checked_add", [("time", TIME), ("span", SPAN)], TIME, fallible=True, calls=["time_overflowing_add"])
def time_checked_add(context):
    """jiff's `Time::checked_add` of a span: no days may overflow."""
    overflow = _local_field(context, "overflow")
    return context.sequence(
        context.let(
            "overflow", context.call("time_overflowing_add", context.parameter("time"), context.parameter("span"))
        ),
        context.if_(
            context.not_equal(overflow("span", "days"), context.constant(0, "i32")),
            context.fail("time_overflow_nanoseconds"),
        ),
        context.return_(overflow("time")),
    )


@function(
    "time_checked_add_duration",
    [("time", TIME), ("duration", duration_area.SIGNED_DURATION)],
    TIME,
    fallible=True,
    calls=["time_to_nanosecond", "time_from_nanosecond", "i128_from_i64", "i128_add", "i128_multiply", "i128_to_i64"],
)
def time_checked_add_duration(context):
    """jiff's `Time::checked_add` of a signed duration: its nanoseconds as an i64, added, within a day."""
    start, duration_nanos = (lambda: context.use("start")), (lambda: context.use("duration_nanos"))
    nanos = context.call(
        "i128_to_i64", round_area.signed_duration_as_nanos(context, lambda: context.parameter("duration"))
    )
    return context.sequence(
        context.let(
            "duration_nanos",
            context.match(
                nanos,
                [("some", context.use("__nanos")), ("none", context.fail("time_overflow_nanoseconds"))],
                "__nanos",
            ),
        ),
        context.let("start", context.call("time_to_nanosecond", context.parameter("time"))),
        context.if_(
            duration_area.add_overflows(context, start, duration_nanos), context.fail("time_overflow_nanoseconds")
        ),
        context.return_(context.call("time_from_nanosecond", context.add(start(), duration_nanos()))),
    )


def _saturate(saturation):
    """(calls, make(c)) of a saturating extreme: a function's name (its call without arguments) or the pair itself."""
    if isinstance(saturation, str):
        return [saturation], lambda context: context.call(saturation)
    return saturation


def arithmetic_functions(type_name, type_, parameter_name, parameter_type, saturate_min, saturate_max):
    """`<t>_checked_sub`, `_checked_sub_duration`, `_saturating_add`, `_saturating_add_duration`,
    `_saturating_sub` and `_saturating_sub_duration` over the type's `<t>_checked_add` and
    `<t>_checked_add_duration` (jiff's `*Arithmetic` shared forms), taking the parameter `param` of the type
    `param_ty` (`ty`, or a borrow of it: spec.ref_) and returning a `ty`. `saturate_min` and `saturate_max` are the
    extremes (`_saturate`'s forms)."""
    add, add_duration = type_name + "_checked_add", type_name + "_checked_add_duration"
    parameter = lambda context: context.parameter(parameter_name)  # noqa: E731
    (min_calls, make_min), (max_calls, make_max) = _saturate(saturate_min), _saturate(saturate_max)
    extreme_calls = list(dict.fromkeys(min_calls + max_calls))

    @function(
        type_name + "_checked_sub",
        [(parameter_name, parameter_type), ("span", SPAN)],
        type_,
        fallible=True,
        calls=["span_negate", add],
    )
    def checked_sub(context):
        return context.return_(
            context.call(add, parameter(context), context.call("span_negate", context.parameter("span")))
        )

    @function(
        type_name + "_checked_sub_duration",
        [(parameter_name, parameter_type), ("duration", duration_area.SIGNED_DURATION)],
        type_,
        fallible=True,
        calls=[add_duration],
    )
    def checked_sub_duration(context):
        duration = lambda: context.parameter("duration")  # noqa: E731
        return context.sequence(
            context.if_(duration_area.seconds_is_min(context, duration), context.fail("duration_range_unsigned")),
            context.return_(
                context.call(add_duration, parameter(context), duration_area.signed_duration_negate(context, duration))
            ),
        )

    def saturated(context, negative):
        return context.if_(negative, make_min(context), make_max(context))

    def saturating(suffix, argument, argument_type, add_function, negative):
        @function(
            type_name + "_saturating_add" + suffix,
            [(parameter_name, parameter_type), (argument, argument_type)],
            type_,
            calls=[add_function] + extreme_calls,
        )
        def saturating_add(context):
            """jiff's `saturating_add`: the extreme value on the argument's side when the addition fails."""
            result = context.call_result(add_function, parameter(context), context.parameter(argument))
            return context.match(
                result,
                [
                    ("ok", context.return_(context.use("__added"))),
                    ("err", context.return_(saturated(context, negative(context)))),
                ],
                "__added",
            )

    saturating(
        "",
        "span",
        SPAN,
        add,
        lambda context: context.less(context.get(context.parameter("span"), "sign"), context.constant(0, "i8")),
    )
    saturating(
        "_duration",
        "duration",
        duration_area.SIGNED_DURATION,
        add_duration,
        lambda context: duration_area.is_negative(context, lambda: context.parameter("duration")),
    )

    @function(
        type_name + "_saturating_sub",
        [(parameter_name, parameter_type), ("span", SPAN)],
        type_,
        calls=["span_negate", type_name + "_saturating_add"],
    )
    def saturating_sub(context):
        return context.return_(
            context.call(
                type_name + "_saturating_add",
                parameter(context),
                context.call("span_negate", context.parameter("span")),
            )
        )

    @function(
        type_name + "_saturating_sub_duration",
        [(parameter_name, parameter_type), ("duration", duration_area.SIGNED_DURATION)],
        type_,
        calls=list(dict.fromkeys([type_name + "_saturating_add_duration"] + max_calls)),
    )
    def saturating_sub_duration(context):
        """`SignedDuration::MIN` negates into an unsigned duration, which fails to add and isn't negative: the
        maximum."""
        duration = lambda: context.parameter("duration")  # noqa: E731
        return context.sequence(
            context.if_(duration_area.seconds_is_min(context, duration), context.return_(make_max(context))),
            context.return_(
                context.call(
                    type_name + "_saturating_add_duration",
                    parameter(context),
                    duration_area.signed_duration_negate(context, duration),
                )
            ),
        )


arithmetic_functions("time", TIME, "time", TIME, "time_min", "time_max")

WRAP_CALLS = [
    "i128_from_i64",
    "i128_from_parts",
    "i128_remainder",
    "i128_add",
    "i128_subtract",
    "i128_less_or_equal",
    "i128_less",
]


def _wrap64(context, local):
    """Statements setting the i128 local `local` to its value modulo 2^64 as a signed 64-bit value (Rust's wrapping
    i64 arithmetic, done exactly in i128)."""
    two64 = lambda: context.call("i128_from_parts", context.constant_i64(1), context.constant_i64(0))  # noqa: E731
    value = lambda: context.use(local)  # noqa: E731
    return context.sequence(
        context.set(value(), context.call("i128_remainder", value(), two64())),
        context.if_(
            context.call(
                "i128_less_or_equal",
                context.call("i128_from_parts", context.constant_i64(0), context.constant_i64(I64_MIN)),
                value(),
            ),
            context.set(value(), context.call("i128_subtract", value(), two64())),
        ),
        context.if_(
            context.call("i128_less", value(), context.call("i128_from_i64", context.constant_i64(I64_MIN))),
            context.set(value(), context.call("i128_add", value(), two64())),
        ),
    )


# (field, nanoseconds per unit) of `Time::wrapping_add_span`
WRAP_UNITS = [
    ("hours", 3_600_000_000_000),
    ("minutes", 60_000_000_000),
    ("seconds", NANOSECONDS_PER_SECOND),
    ("milliseconds", 1_000_000),
    ("microseconds", 1000),
    ("nanoseconds", 1),
]


@function(
    "time_wrapping_add",
    [("time", TIME), ("span", SPAN)],
    TIME,
    calls=WRAP_CALLS + ["i128_multiply", "i128_as_i64", "time_to_nanosecond", "time_nanosecond_to_time"],
)
def time_wrapping_add(context):
    """jiff's `Time::wrapping_add` of a span: the time's nanoseconds plus the span's time units with wrapping i64
    arithmetic (the exact sum modulo 2^64), modulo a civil day (calendar units are ignored)."""
    span_field = _parameter_field(context, "span")
    total = _time_nanos_i128(context, context.parameter("time"))
    for field, per in WRAP_UNITS:
        part = context.call("i128_from_i64", _signed(context, span_field, field))
        if per != 1:
            part = context.call("i128_multiply", part, _constant_i128(context, per))
        total = context.call("i128_add", total, part)
    wrapped = lambda: context.use("wrapped")  # noqa: E731
    return context.sequence(
        context.let("total", total),
        _wrap64(context, "total"),
        context.let(
            "wrapped",
            context.remainder(
                context.call("i128_as_i64", context.use("total")), context.constant_i64(NANOSECONDS_PER_CIVIL_DAY)
            ),
        ),
        context.if_(
            context.less(wrapped(), context.constant_i64(0)),
            context.set(wrapped(), context.add(wrapped(), context.constant_i64(NANOSECONDS_PER_CIVIL_DAY))),
        ),
        context.return_(context.call("time_nanosecond_to_time", wrapped())),
    )


@function(
    "time_wrapping_add_duration",
    [("time", TIME), ("duration", duration_area.SIGNED_DURATION)],
    TIME,
    calls=DIV_EUCLID_CALLS + ["i128_multiply", "i128_as_i64", "time_to_nanosecond", "time_nanosecond_to_time"],
)
def time_wrapping_add_duration(context):
    """jiff's `Time::wrapping_add` of a signed duration (in i128 nanoseconds, modulo a civil day)."""
    return context.sequence(
        context.let(
            "sum",
            context.call(
                "i128_add",
                _time_nanos_i128(context, context.parameter("time")),
                round_area.signed_duration_as_nanos(context, lambda: context.parameter("duration")),
            ),
        ),
        *_div_euclid_i128(
            context, lambda: context.use("sum"), NANOSECONDS_PER_CIVIL_DAY, "overflow_days", "day_nanosecond"
        ),
        context.return_(
            context.call("time_nanosecond_to_time", context.call("i128_as_i64", context.use("day_nanosecond")))
        ),
    )


@function("time_wrapping_sub", [("time", TIME), ("span", SPAN)], TIME, calls=["span_negate", "time_wrapping_add"])
def time_wrapping_sub(context):
    return context.return_(
        context.call(
            "time_wrapping_add", context.parameter("time"), context.call("span_negate", context.parameter("span"))
        )
    )


@function(
    "time_wrapping_sub_duration",
    [("time", TIME), ("duration", duration_area.SIGNED_DURATION)],
    TIME,
    calls=[
        "time_wrapping_add_duration",
        "i128_from_i64",
        "i128_negate",
        "i128_multiply",
        "i128_add",
        "i128_remainder",
        "i128_as_i64",
        "time_to_nanosecond",
        "time_nanosecond_to_time",
    ],
)
def time_wrapping_sub_duration(context):
    """jiff's `Time::wrapping_sub` of a signed duration: `SignedDuration::MIN` negates into the unsigned duration
    `(2^63 s, |nanos|)`, added (positive) modulo a civil day."""
    duration = lambda: context.parameter("duration")  # noqa: E731
    nanos = context.get(duration(), "nanos")
    abs_nanos = context.if_(
        context.less(nanos, context.constant(0, "i32")),
        context.negate(context.get(duration(), "nanos")),
        context.get(duration(), "nanos"),
    )
    two63 = context.call("i128_negate", context.call("i128_from_i64", context.constant_i64(I64_MIN)))
    unsigned = context.call(
        "i128_add",
        context.call("i128_multiply", two63, _constant_i128(context, NANOSECONDS_PER_SECOND)),
        context.call("i128_from_i64", context.wrap(abs_nanos, "i64")),
    )
    total = context.call("i128_add", _time_nanos_i128(context, context.parameter("time")), unsigned)
    end = context.call(
        "i128_as_i64", context.call("i128_remainder", total, _constant_i128(context, NANOSECONDS_PER_CIVIL_DAY))
    )
    return context.sequence(
        context.if_(
            duration_area.seconds_is_min(context, duration),
            context.return_(context.call("time_nanosecond_to_time", end)),
        ),
        context.return_(
            context.call(
                "time_wrapping_add_duration",
                context.parameter("time"),
                duration_area.signed_duration_negate(context, duration),
            )
        ),
    )


# --- the difference builders ---

DIFFERENCE_DEFAULTS = {"date": ("trunc", "day"), "datetime": ("trunc", "nanosecond"), "time": ("trunc", "nanosecond")}


def difference_functions(
    type_name, type_, struct_name, mode, smallest, keep=(lambda context, reference: reference, [])
):
    """jiff's `<Type>Difference` builder of the type `t` (the struct `s` of the value `t` and `round`): `new` (the
    rounding mode `mode` to the unit `smallest`) and the setters. `keep`: (make(c, x), calls), the builder's copy of
    the parameter `x` of the type `ty` (a borrow of a zoned datetime, cloned)."""
    make, keep_calls = keep

    @function(type_name + "_difference_new", [(type_name, type_)], struct_name, calls=keep_calls)
    def new(context):
        """jiff's `<Type>Difference::new`: truncating, to the day for a date, to the nanosecond otherwise."""
        return context.return_(
            context.new(
                struct_name,
                **{type_name: make(context, context.parameter(type_name))},
                round=_round_default(context, mode, smallest),
            )
        )

    def setter(name, parameters, value):
        @function(type_name + "_difference_" + name, [("builder", struct_name)] + parameters, struct_name)
        def set_(context):
            rounding = lambda field: context.get(context.parameter("builder"), "round", field)  # noqa: E731
            fields = {
                field: (value(context) if field == name else rounding(field))
                for field, _ in struct_named(ROUND_BUILDER).fields
            }
            return context.return_(
                context.new(
                    struct_name,
                    **{type_name: context.get(context.parameter("builder"), type_name)},
                    round=context.new(ROUND_BUILDER, **fields),
                )
            )

    setter("smallest", [("unit", UNIT)], lambda context: context.parameter("unit"))
    setter("largest", [("unit", UNIT)], lambda context: context.some(option(UNIT), context.parameter("unit")))
    setter("mode", [("mode", round_area.ROUND_MODE)], lambda context: context.parameter("mode"))
    setter("increment", [("increment", "i64")], lambda context: context.parameter("increment"))


for _type_name, _type in DIFFERENCES:
    difference_functions(_type_name, _type, DIFFERENCE[_type_name], *DIFFERENCE_DEFAULTS[_type_name])


def _largest_or(context, rounding, default):
    """The largest unit of the rounding read by `rounding`, or `default` (an expression)."""
    return context.match(rounding("largest"), [("some", context.use("__largest")), ("none", default)], bind="__largest")


# --- time differences ---


@function(
    "time_difference_until_with_largest_unit",
    [("difference", DIFFERENCE["time"]), ("time", TIME)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new", "time_to_nanosecond", "signed_duration_from_nanos", "span_from_invariant_duration"],
)
def time_difference_until_with_largest_unit(context):
    rounding = lambda field: context.get(context.parameter("difference"), "round", field)  # noqa: E731
    largest = lambda: context.use("largest")  # noqa: E731
    time_field, other_time_field = (lambda field: context.get(context.parameter("time"), field)), (
        lambda field: context.get(context.parameter("difference"), "time", field)
    )
    nanos = lambda value: context.call("time_to_nanosecond", value)  # noqa: E731
    difference = context.subtract(
        nanos(context.get(context.parameter("difference"), "time")), nanos(context.parameter("time"))
    )
    return context.sequence(
        context.if_(
            _rank_compare(context, context.greater_or_equal, rounding("smallest"), "day"),
            context.fail("unit_not_allowed_civil_time", rounding("smallest")),
        ),
        context.let("largest", _largest_or(context, rounding, _unit(context, "hour"))),
        context.if_(
            _rank_compare(context, context.greater_or_equal, largest(), "day"),
            context.fail("unit_not_allowed_civil_time", largest()),
        ),
        context.if_(_time_equal(context, time_field, other_time_field), context.return_(context.call("span_new"))),
        context.return_(
            context.call(
                "span_from_invariant_duration", largest(), context.call("signed_duration_from_nanos", difference)
            )
        ),
    )


def _may_change(context, rounding, calendar_only):
    """jiff's `rounding_may_change_span` (`rounding_calendar_only_may_change_span`: smallest above days)."""
    smallest = "day" if calendar_only else "nanosecond"
    return context.or_(
        _rank_compare(context, context.greater, rounding("smallest"), smallest),
        context.not_equal(rounding("increment"), context.constant_i64(1)),
    )


@function(
    "time_until",
    [("time", TIME), ("other", DIFFERENCE["time"])],
    SPAN,
    fallible=True,
    calls=["time_difference_until_with_largest_unit", "unit_rank", "span_round"],
)
def time_until(context):
    return _difference_result(context, "time", False, False)


@function(
    "time_since",
    [("time", TIME), ("other", DIFFERENCE["time"])],
    SPAN,
    fallible=True,
    calls=["time_difference_until_with_largest_unit", "unit_rank", "span_round", "span_negate"],
)
def time_since(context):
    return _difference_result(context, "time", True, False)


def difference_result(context, type_name, since, calendar_only, helper, rounded):
    """`until`/`since` of the parameter `t` and the difference `other`: the span of `helper(other, t)` (negated for
    `since`), rounded by `rounded(c)` (over the local `span`) when the rounding may change it."""
    rounding = lambda field: context.get(context.parameter("other"), "round", field)  # noqa: E731
    span_value = context.call(helper, context.parameter("other"), context.parameter(type_name))
    if since:
        span_value = context.call("span_negate", span_value)
    made = rounded(context)
    return context.sequence(
        context.let("span", span_value),
        context.if_(_may_change(context, rounding, calendar_only), context.return_(made)),
        context.return_(context.use("span")),
    )


def _difference_result(context, type_name, since, calendar_only):
    """The civil types' `until`/`since`: rounded without a relative reference (a time), relative to itself (a date or
    datetime)."""
    helper = {
        "time": "time_difference_until_with_largest_unit",
        "date": "date_difference_since_with_largest_unit",
        "datetime": "datetime_difference_until_with_largest_unit",
    }[type_name]

    def rounded(context):
        if type_name == "time":
            return context.call("span_round", context.use("span"), context.get(context.parameter("other"), "round"))
        relative_call = "span_relative_to_from_date" if type_name == "date" else "span_relative_to_from_datetime"
        return context.call(
            "span_round_relative",
            context.use("span"),
            context.get(context.parameter("other"), "round"),
            context.call(relative_call, context.parameter(type_name)),
        )

    return difference_result(context, type_name, since, calendar_only, helper, rounded)


@function(
    "time_duration_until",
    [("time", TIME), ("other", TIME)],
    duration_area.SIGNED_DURATION,
    calls=["time_to_nanosecond", "signed_duration_from_nanos"],
)
def time_duration_until(context):
    nanosecond_of = lambda parameter: context.call("time_to_nanosecond", context.parameter(parameter))  # noqa: E731
    return context.return_(
        context.call("signed_duration_from_nanos", context.subtract(nanosecond_of("other"), nanosecond_of("time")))
    )


@function(
    "time_duration_since",
    [("time", TIME), ("other", TIME)],
    duration_area.SIGNED_DURATION,
    calls=["time_duration_until"],
)
def time_duration_since(context):
    return context.return_(context.call("time_duration_until", context.parameter("other"), context.parameter("time")))


# --- date arithmetic ---


@function(
    "date_checked_add",
    [("date", DATE), ("span", SPAN)],
    DATE,
    fallible=True,
    calls=[
        "date_checked_add_days",
        "date_new_constrain",
        "date_to_unix_epoch_day",
        "unix_epoch_day_checked_add",
        "date_from_unix_epoch_day",
        "span_to_invariant_duration",
        "span_only_lower",
    ],
)
def date_checked_add(context):
    """jiff's `Date::checked_add` of a span: months and years (the day constrained to the month), then weeks and
    days, then the time units' whole days."""
    span_field = _parameter_field(context, "span")
    sign = lambda primitive: context.wrap(span_field("sign"), primitive)  # noqa: E731
    total, year, days = (lambda: context.use("total")), (lambda: context.use("year")), (lambda: context.use("days"))
    only_days = context.and_(
        _all_zero(context, span_field, [field for field, _, _ in FIELDS if field != "days"]),
        context.not_equal(span_field("days"), context.constant(0, "i32")),
    )
    time_days = context.divide(
        context.get(
            context.call(
                "span_to_invariant_duration",
                context.call("span_only_lower", context.parameter("span"), _unit(context, "day")),
            ),
            "secs",
        ),
        context.constant_i64(SECONDS_PER_CIVIL_DAY),
    )
    return context.sequence(
        context.if_(
            context.equal(span_field("sign"), context.constant(0, "i8")), context.return_(context.parameter("date"))
        ),
        context.if_(
            only_days,
            context.return_(
                context.call(
                    "date_checked_add_days",
                    context.parameter("date"),
                    context.multiply(sign("i32"), span_field("days")),
                )
            ),
        ),
        # `month_add_overflowing`
        context.let(
            "total",
            context.add(
                context.subtract(
                    context.wrap(context.get(context.parameter("date"), "month"), "i32"), context.constant(1, "i32")
                ),
                context.multiply(sign("i32"), span_field("months")),
            ),
        ),
        context.let("years", context.divide(total(), context.constant(12, "i32"))),
        context.let("month", context.remainder(total(), context.constant(12, "i32"))),
        context.if_(
            context.less(context.use("month"), context.constant(0, "i32")),
            context.sequence(
                context.set(context.use("month"), context.add(context.use("month"), context.constant(12, "i32"))),
                context.set(context.use("years"), context.subtract(context.use("years"), context.constant(1, "i32"))),
            ),
        ),
        context.let(
            "year",
            context.add(
                context.wrap(context.get(context.parameter("date"), "year"), "i64"),
                context.wrap(context.use("years"), "i64"),
            ),
        ),
        context.check("year", "year"),
        context.set(
            year(), context.add(year(), context.multiply(sign("i64"), context.wrap(span_field("years"), "i64")))
        ),
        context.check("year", "year"),
        context.let(
            "month_date",
            context.call(
                "date_new_constrain",
                context.wrap(year(), "i16"),
                context.wrap(context.add(context.use("month"), context.constant(1, "i32")), "i8"),
                context.get(context.parameter("date"), "day"),
            ),
        ),
        context.let(
            "days",
            context.call(
                "unix_epoch_day_checked_add",
                context.call("date_to_unix_epoch_day", context.use("month_date")),
                context.multiply(context.constant(7, "i32"), context.multiply(sign("i32"), span_field("weeks"))),
            ),
        ),
        context.set(
            days(),
            context.call("unix_epoch_day_checked_add", days(), context.multiply(sign("i32"), span_field("days"))),
        ),
        context.if_(
            context.not_(_all_zero(context, span_field, TIME_FIELDS)),
            context.sequence(
                context.let("time_days", time_days),
                context.check("time_days", "unix_epoch_days"),
                context.set(
                    days(),
                    context.call("unix_epoch_day_checked_add", days(), context.wrap(context.use("time_days"), "i32")),
                ),
            ),
        ),
        context.return_(context.call("date_from_unix_epoch_day", days())),
    )


@function(
    "date_checked_add_duration",
    [("date", DATE), ("duration", duration_area.SIGNED_DURATION)],
    DATE,
    fallible=True,
    calls=["date_checked_add_days"],
)
def date_checked_add_duration(context):
    """jiff's `Date::checked_add` of a signed duration: its whole civil days."""
    return context.sequence(
        context.let(
            "days",
            context.divide(
                context.get(context.parameter("duration"), "secs"), context.constant_i64(SECONDS_PER_CIVIL_DAY)
            ),
        ),
        context.if_(
            context.not_(context.in_bounds(lambda: context.use("days"), "unix_epoch_days")),
            context.fail("date_overflow_days_duration"),
        ),
        context.return_(
            context.call("date_checked_add_days", context.parameter("date"), context.wrap(context.use("days"), "i32"))
        ),
    )


arithmetic_functions("date", DATE, "date", DATE, "date_min", "date_max")


@function(
    "date_difference_since_with_largest_unit",
    [("difference", DIFFERENCE["date"]), ("date", DATE)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new", "date_until_days", "span_try_weeks", "span_try_days", "days_in_month"]
    + ["span_try_years", "span_try_months"],
)
def date_difference_since_with_largest_unit(context):
    """jiff's `DateDifference::since_with_largest_unit`: the span from `date` to the difference's date (Temporal's
    `CalendarDateUntil`)."""
    rounding = lambda field: context.get(context.parameter("difference"), "round", field)  # noqa: E731
    date_field, other_date_field = (lambda field: context.get(context.parameter("date"), field)), (
        lambda field: context.get(context.parameter("difference"), "date", field)
    )
    use = context.use
    largest = lambda: use("largest")  # noqa: E731
    constant_i8, constant_i16, constant_i32 = (
        (lambda value: context.constant(value, "i8")),
        (lambda value: context.constant(value, "i16")),
        (lambda value: context.constant(value, "i32")),
    )
    wrap_i32 = lambda value: context.wrap(value, "i32")  # noqa: E731
    sign = lambda: use("sign")  # noqa: E731
    weeks_days = context.sequence(
        context.let(
            "days_between",
            context.call(
                "date_until_days", context.parameter("date"), context.get(context.parameter("difference"), "date")
            ),
        ),
        context.let("weeks", constant_i32(0)),
        context.if_(
            context.equal(_rank(context, largest()), constant_i8(RANK["week"])),
            context.sequence(
                context.set(use("weeks"), context.divide(use("days_between"), constant_i32(7))),
                context.set(use("days_between"), context.remainder(use("days_between"), constant_i32(7))),
            ),
        ),
        context.return_(
            context.call(
                "span_try_days",
                context.call("span_try_weeks", context.call("span_new"), context.wrap(use("weeks"), "i64")),
                context.wrap(use("days_between"), "i64"),
            )
        ),
    )
    corrected = context.sequence(
        # jiff's `month_add_one(year2, month2, -sign)` of the other year and month
        context.set(use("other_month"), context.subtract(use("other_month"), sign())),
        context.if_(
            context.less(use("other_month"), constant_i8(1)),
            context.sequence(
                context.set(use("other_year"), context.subtract(use("other_year"), constant_i16(1))),
                context.set(use("other_month"), context.add(use("other_month"), constant_i8(12))),
            ),
            context.if_(
                context.greater(use("other_month"), constant_i8(12)),
                context.sequence(
                    context.set(use("other_year"), context.add(use("other_year"), constant_i16(1))),
                    context.set(use("other_month"), context.subtract(use("other_month"), constant_i8(12))),
                ),
            ),
        ),
        context.set(use("years"), context.subtract(use("other_year"), date_field("year"))),
        context.set(use("months"), wrap_i32(context.subtract(use("other_month"), date_field("month")))),
        context.let("original_days_in_month", use("other_days_in_month")),
        context.set(use("other_days_in_month"), context.call("days_in_month", use("other_year"), use("other_month"))),
        context.set(
            use("day_correction"),
            context.if_(
                context.less(sign(), constant_i8(0)),
                context.negate(use("original_days_in_month")),
                use("other_days_in_month"),
            ),
        ),
    )
    years_correct = context.sequence(
        context.set(use("months"), wrap_i32(context.subtract(use("other_month"), date_field("month")))),
        context.if_(
            context.equal(_sign_of(context, lambda: use("months"), "i32"), context.negate(sign())),
            context.sequence(
                context.set(use("other_year"), context.subtract(use("other_year"), context.wrap(sign(), "i16"))),
                context.set(use("years"), context.subtract(use("other_year"), date_field("year"))),
                context.set(
                    use("months"),
                    context.add(
                        wrap_i32(context.subtract(use("other_month"), date_field("month"))),
                        context.multiply(wrap_i32(sign()), constant_i32(12)),
                    ),
                ),
            ),
        ),
    )
    first_day = context.if_(
        context.less(date_field("day"), use("other_days_in_month")), date_field("day"), use("other_days_in_month")
    )
    adjust = context.sequence(
        context.let(
            "sign",
            context.if_(
                context.not_equal(use("years"), constant_i16(0)),
                _sign_of(context, lambda: use("years"), "i16"),
                _sign_of(context, lambda: use("months"), "i32"),
            ),
        ),
        context.let("other_days_in_month", context.call("days_in_month", use("other_year"), use("other_month"))),
        context.let("day_correction", constant_i8(0)),
        context.if_(context.equal(_sign_of(context, lambda: use("days"), "i32"), context.negate(sign())), corrected),
        context.set(
            use("days"),
            context.add(
                context.subtract(wrap_i32(other_date_field("day")), wrap_i32(first_day)),
                wrap_i32(use("day_correction")),
            ),
        ),
        context.if_(context.not_equal(use("years"), constant_i16(0)), years_correct),
    )
    to_months = context.sequence(
        context.let(
            "total_months",
            context.add(
                context.wrap(use("months"), "i64"),
                context.multiply(context.wrap(use("years"), "i64"), context.constant_i64(12)),
            ),
        ),
        context.check("total_months", "span_months"),
        context.set(use("months"), context.wrap(use("total_months"), "i32")),
        context.set(use("years"), constant_i16(0)),
    )
    out = lambda: use("span")  # noqa: E731
    return context.sequence(
        context.if_(
            _rank_compare(context, context.less, rounding("smallest"), "day"),
            context.fail("unit_not_allowed_civil_date", rounding("smallest")),
        ),
        context.let("largest", _largest_or(context, rounding, rounding("smallest"))),
        context.if_(
            _rank_compare(context, context.less, largest(), "day"),
            context.fail("unit_not_allowed_civil_date", largest()),
        ),
        context.if_(_date_equal(context, date_field, other_date_field), context.return_(context.call("span_new"))),
        context.if_(_rank_compare(context, context.less_or_equal, largest(), "week"), weeks_days),
        context.let("other_year", other_date_field("year")),
        context.let("other_month", other_date_field("month")),
        context.let("years", context.subtract(use("other_year"), date_field("year"))),
        context.let("months", wrap_i32(context.subtract(use("other_month"), date_field("month")))),
        context.let("days", wrap_i32(context.subtract(other_date_field("day"), date_field("day")))),
        context.if_(
            context.or_(
                context.not_equal(use("years"), constant_i16(0)), context.not_equal(use("months"), constant_i32(0))
            ),
            adjust,
        ),
        context.if_(
            context.and_(
                context.equal(_rank(context, largest()), constant_i8(RANK["month"])),
                context.not_equal(use("years"), constant_i16(0)),
            ),
            to_months,
        ),
        context.let(
            "span", context.call("span_try_years", context.call("span_new"), context.wrap(use("years"), "i64"))
        ),
        context.set(out(), context.call("span_try_months", out(), context.wrap(use("months"), "i64"))),
        context.return_(context.call("span_try_days", out(), context.wrap(use("days"), "i64"))),
    )


DATE_DIFF_CALLS = ["date_difference_since_with_largest_unit", "unit_rank", "span_round_relative"]
DATE_DIFF_CALLS += ["span_relative_to_from_date"]


@function("date_until", [("date", DATE), ("other", DIFFERENCE["date"])], SPAN, fallible=True, calls=DATE_DIFF_CALLS)
def date_until(context):
    return _difference_result(context, "date", False, True)


@function(
    "date_since",
    [("date", DATE), ("other", DIFFERENCE["date"])],
    SPAN,
    fallible=True,
    calls=DATE_DIFF_CALLS + ["span_negate"],
)
def date_since(context):
    return _difference_result(context, "date", True, True)


@function(
    "date_duration_until", [("date", DATE), ("other", DATE)], duration_area.SIGNED_DURATION, calls=["date_until_days"]
)
def date_duration_until(context):
    """`SignedDuration::date_until`: 24 hours per day."""
    days = context.wrap(context.call("date_until_days", context.parameter("date"), context.parameter("other")), "i64")
    return context.return_(
        duration_area.signed_duration_value(
            context, context.multiply(days, context.constant_i64(SECONDS_PER_CIVIL_DAY)), context.constant(0, "i32")
        )
    )


@function(
    "date_duration_since",
    [("date", DATE), ("other", DATE)],
    duration_area.SIGNED_DURATION,
    calls=["date_duration_until"],
)
def date_duration_since(context):
    return context.return_(context.call("date_duration_until", context.parameter("other"), context.parameter("date")))


# --- datetime arithmetic ---


@function(
    "datetime_checked_add",
    [("datetime", DATETIME), ("span", SPAN)],
    DATETIME,
    fallible=True,
    calls=["date_checked_add", "time_overflowing_add", "span_without_lower", "span_only_lower"],
)
def datetime_checked_add(context):
    """jiff's `DateTime::checked_add` of a span: the calendar units to the date, the time units to the time and
    their overflowing days to the date (time first when both are present: `checked_add_span_general`)."""
    span_field = _parameter_field(context, "span")
    datetime_field = _parameter_field(context, "datetime")
    overflowing = _local_field(context, "overflow")
    cal_empty = _all_zero(context, span_field, CALENDAR)
    time_empty = _all_zero(context, span_field, TIME_FIELDS)

    def add_date(local, date, span, variant):
        return _context_let(context, local, context.call_result("date_checked_add", date, span), variant)

    def add_time(span):
        return _context_let(
            context,
            "overflow",
            context.call_result("time_overflowing_add", datetime_field("time"), span),
            "datetime_add_span_time_failed",
        )

    def done(date, time):
        return context.return_(context.new(DATETIME, date=date, time=time))

    general = context.sequence(
        add_time(context.call("span_only_lower", context.parameter("span"), _unit(context, "day"))),
        add_date(
            "new_date",
            datetime_field("date"),
            context.call("span_without_lower", context.parameter("span"), _unit(context, "day")),
            "datetime_add_span_date_failed",
        ),
        add_date("final_date", context.use("new_date"), overflowing("span"), "datetime_add_span_overflowing_failed"),
        done(context.use("final_date"), overflowing("time")),
    )
    return context.sequence(
        context.if_(context.and_(cal_empty, time_empty), context.return_(context.parameter("datetime"))),
        context.if_(
            _all_zero(context, span_field, TIME_FIELDS),
            context.sequence(
                add_date(
                    "new_date", datetime_field("date"), context.parameter("span"), "datetime_add_span_date_failed"
                ),
                done(context.use("new_date"), datetime_field("time")),
            ),
        ),
        context.if_(
            _all_zero(context, span_field, CALENDAR),
            context.sequence(
                add_time(context.parameter("span")),
                add_date(
                    "new_date", datetime_field("date"), overflowing("span"), "datetime_add_span_overflowing_failed"
                ),
                done(context.use("new_date"), overflowing("time")),
            ),
        ),
        general,
    )


@function(
    "datetime_checked_add_duration",
    [("datetime", DATETIME), ("duration", duration_area.SIGNED_DURATION)],
    DATETIME,
    fallible=True,
    calls=["time_overflowing_add_duration", "date_checked_add_duration"],
)
def datetime_checked_add_duration(context):
    """jiff's `DateTime::checked_add` of a signed duration: to the time, its overflowing days to the date."""
    datetime_field = _parameter_field(context, "datetime")
    overflowing = _local_field(context, "overflow")
    call = context.call_result("date_checked_add_duration", datetime_field("date"), overflowing("duration"))
    return context.sequence(
        context.let(
            "overflow",
            context.call("time_overflowing_add_duration", datetime_field("time"), context.parameter("duration")),
        ),
        _context_let(context, "new_date", call, "datetime_add_duration_overflowing_failed"),
        context.return_(context.new(DATETIME, date=context.use("new_date"), time=overflowing("time"))),
    )


arithmetic_functions("datetime", DATETIME, "datetime", DATETIME, "datetime_min", "datetime_max")


def _datetime_duration(context, datetime):
    """jiff's `DateTime::to_duration` of the datetime `datetime(field...)` (a field reader): not balanced (a sum through
    `sd_add` balances it)."""
    secs = context.add(
        context.multiply(
            context.wrap(context.call("date_to_unix_epoch_day", datetime("date")), "i64"),
            context.constant_i64(SECONDS_PER_CIVIL_DAY),
        ),
        context.wrap(context.call("time_to_second", datetime("time")), "i64"),
    )
    return duration_area.signed_duration_value(context, secs, datetime("time", "subsec_nanosecond"))


@function(
    "datetime_difference_until_with_largest_unit",
    [("difference", DIFFERENCE["datetime"]), ("datetime", DATETIME)],
    SPAN,
    fallible=True,
    calls=[
        "unit_rank",
        "date_to_unix_epoch_day",
        "time_to_second",
        "relative_duration_sub",
        "span_from_invariant_duration",
        "time_to_nanosecond",
        "date_yesterday",
        "date_tomorrow",
        "date_difference_since_with_largest_unit",
        "signed_duration_from_nanos",
    ]
    + ["span_try_" + field for field in CALENDAR],
)
def datetime_difference_until_with_largest_unit(context):
    """jiff's `DateTimeDifference::until_with_largest_unit`: up to days, the invariant difference; else the dates'
    difference (the later date moved a day when the time difference has the other sign) and the times'."""
    rounding = lambda field: context.get(context.parameter("difference"), "round", field)  # noqa: E731
    datetime_field, other_datetime_field = _parameter_field(context, "datetime"), (
        lambda *field: context.get(context.parameter("difference"), "datetime", *field)
    )
    use = context.use
    largest, sign = (lambda: use("largest")), (lambda: use("sign"))
    constant_i8 = lambda value: context.constant(value, "i8")  # noqa: E731
    nanos = lambda value: context.call("time_to_nanosecond", value)  # noqa: E731
    invariant = context.sequence(
        context.let(
            "invariant_difference",
            context.call(
                "relative_duration_sub",
                _datetime_duration(context, other_datetime_field),
                _datetime_duration(context, datetime_field),
            ),
        ),
        context.return_(context.call("span_from_invariant_duration", largest(), use("invariant_difference"))),
    )
    date_diff = context.new(
        DIFFERENCE["date"], date=use("other_date"), round=_round_default(context, "trunc", "day", largest())
    )
    return context.sequence(
        context.let(
            "largest",
            _largest_or(
                context,
                rounding,
                round_area.unit_max(context, lambda: rounding("smallest"), lambda: _unit(context, "day")),
            ),
        ),
        context.if_(_rank_compare(context, context.less_or_equal, largest(), "day"), invariant),
        context.let("other_date", other_datetime_field("date")),
        context.let(
            "sign",
            _date_compare(
                context, lambda field: other_datetime_field("date", field), lambda field: datetime_field("date", field)
            ),
        ),
        context.let(
            "time_difference", context.subtract(nanos(other_datetime_field("time")), nanos(datetime_field("time")))
        ),
        context.if_(
            context.equal(_sign_of(context, lambda: use("time_difference"), "i64"), context.negate(sign())),
            context.sequence(
                context.if_(
                    context.greater(sign(), constant_i8(0)),
                    context.set(use("other_date"), context.call("date_yesterday", use("other_date"))),
                    context.if_(
                        context.less(sign(), constant_i8(0)),
                        context.set(use("other_date"), context.call("date_tomorrow", use("other_date"))),
                    ),
                ),
                context.set(
                    use("time_difference"),
                    context.add(
                        use("time_difference"),
                        context.multiply(context.constant_i64(NANOSECONDS_PER_CIVIL_DAY), context.wrap(sign(), "i64")),
                    ),
                ),
            ),
        ),
        context.let(
            "date_span", context.call("date_difference_since_with_largest_unit", date_diff, datetime_field("date"))
        ),
        context.let(
            "time_span",
            context.call(
                "span_from_invariant_duration",
                largest(),
                context.call("signed_duration_from_nanos", use("time_difference")),
            ),
        ),
        _with_calendar(context, "time_span", _local_field(context, "date_span")),
        context.return_(use("time_span")),
    )


DATETIME_DIFFERENCE_CALLS = ["datetime_difference_until_with_largest_unit", "unit_rank", "span_round_relative"]
DATETIME_DIFFERENCE_CALLS += ["span_relative_to_from_datetime"]


@function(
    "datetime_until",
    [("datetime", DATETIME), ("other", DIFFERENCE["datetime"])],
    SPAN,
    fallible=True,
    calls=DATETIME_DIFFERENCE_CALLS,
)
def datetime_until(context):
    return _difference_result(context, "datetime", False, False)


@function(
    "datetime_since",
    [("datetime", DATETIME), ("other", DIFFERENCE["datetime"])],
    SPAN,
    fallible=True,
    calls=DATETIME_DIFFERENCE_CALLS + ["span_negate"],
)
def datetime_since(context):
    return _difference_result(context, "datetime", True, False)


@function(
    "datetime_duration_until",
    [("datetime", DATETIME), ("other", DATETIME)],
    duration_area.SIGNED_DURATION,
    calls=["date_duration_until", "time_duration_until", "relative_duration_add"],
)
def datetime_duration_until(context):
    """`SignedDuration::datetime_until`: the dates' difference (24-hour days) plus the times'."""
    left, right = _parameter_field(context, "datetime"), _parameter_field(context, "other")
    return context.return_(
        context.call(
            "relative_duration_add",
            context.call("date_duration_until", left("date"), right("date")),
            context.call("time_duration_until", left("time"), right("time")),
        )
    )


@function(
    "datetime_duration_since",
    [("datetime", DATETIME), ("other", DATETIME)],
    duration_area.SIGNED_DURATION,
    calls=["datetime_duration_until"],
)
def datetime_duration_since(context):
    return context.return_(
        context.call("datetime_duration_until", context.parameter("other"), context.parameter("datetime"))
    )


# --- rounding relative to a civil datetime (jiff's `Nudge`, `Relative::round`) ---


@function(
    "span_nudge_relative_invariant",
    [
        ("balanced", SPAN),
        ("relative_end", duration_area.SIGNED_DURATION),
        ("largest", UNIT),
        ("increment", round_area.INCREMENT),
        ("mode", round_area.ROUND_MODE),
    ],
    NUDGE,
    fallible=True,
    calls=[
        "span_to_invariant_duration",
        "round_increment_round",
        "span_from_invariant_duration",
        "relative_duration_sub",
        "relative_duration_add",
    ]
    + ["span_try_" + field for field in CALENDAR[:3]],
)
def span_nudge_relative_invariant(context):
    """`Nudge::relative_invariant`: the balanced span's invariant units rounded (its years, months and weeks
    kept)."""
    balanced = _parameter_field(context, "balanced")
    rounded_nanos, balanced_nanos = (lambda: context.use("rounded_nanos")), (lambda: context.use("balanced_nanos"))
    call = context.call_result("span_from_invariant_duration", context.parameter("largest"), rounded_nanos())

    def days(value):
        return context.divide(context.get(value(), "secs"), context.constant_i64(SECONDS_PER_CIVIL_DAY))

    diff_days = lambda: context.subtract(days(rounded_nanos), days(balanced_nanos))  # noqa: E731
    return context.sequence(
        context.let("balanced_nanos", context.call("span_to_invariant_duration", context.parameter("balanced"))),
        context.let(
            "rounded_nanos",
            context.call(
                "round_increment_round", context.parameter("increment"), context.parameter("mode"), balanced_nanos()
            ),
        ),
        _context_let(context, "span", call, "span_convert_nanoseconds", lambda: context.parameter("largest")),
        *[
            context.set(
                context.use("span"),
                context.call("span_try_" + field, context.use("span"), _signed(context, balanced, field)),
            )
            for field in CALENDAR[:3]
        ],
        context.let("difference", context.call("relative_duration_sub", rounded_nanos(), balanced_nanos())),
        context.return_(
            context.new(
                NUDGE,
                span=context.use("span"),
                rounded_relative_end=context.call(
                    "relative_duration_add", context.parameter("relative_end"), context.use("difference")
                ),
                grew_big_unit=context.equal(_sign_of(context, diff_days, "i64"), balanced("sign")),
            )
        ),
    )


def nudge_relative_calendar_function(kind):
    calls = [
        "span_get_unit",
        "span_without_lower",
        "span_try_unit",
        "span_unit_start_and_end",
        "relative_duration_sub",
        "round_mode_round_by_duration",
        "signed_duration_abs",
    ]

    @function(
        kind_name(kind, "span_nudge_relative_calendar"),
        [
            ("balanced", SPAN),
            ("relative_start", kind.reference),
            ("relative_end", kind.reference),
            ("increment", round_area.INCREMENT),
            ("mode", round_area.ROUND_MODE),
        ],
        NUDGE,
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_nudge_relative_calendar(context):
        """`Nudge::relative_calendar`: the progress from the truncated span to the next increment (both measured from
        the reference) rounded in nanoseconds."""
        increment = _parameter_field(context, "increment")
        smallest = lambda: increment("unit")  # noqa: E731
        units, sign, truncated = (
            (lambda: context.use("units")),
            (lambda: context.use("sign")),
            (lambda: context.use("truncated")),
        )
        bounds = _local_field(context, "bounds")
        progress, increment_nanos, rounded = (
            (lambda: context.use("progress")),
            (lambda: context.use("increment_nanos")),
            (lambda: context.use("rounded")),
        )
        steps = context.divide(context.get(rounded(), "secs"), context.get(increment_nanos(), "secs"))
        grew = context.equal(
            sign(), _signed_duration_sign(context, lambda: context.call("relative_duration_sub", rounded(), progress()))
        )
        return context.sequence(
            context.let("units", context.wrap(increment("value"), "i64")),
            context.let("sign", context.wrap(context.get(context.parameter("balanced"), "sign"), "i64")),
            context.let(
                "truncated",
                context.multiply(
                    units(),
                    context.divide(context.call("span_get_unit", context.parameter("balanced"), smallest()), units()),
                ),
            ),
            context.let(
                "truncated_span",
                context.call(
                    "span_try_unit",
                    context.call("span_without_lower", context.parameter("balanced"), smallest()),
                    smallest(),
                    truncated(),
                ),
            ),
            context.let(
                "bounds",
                context.call(
                    kind_name(kind, "span_unit_start_and_end"),
                    context.parameter("relative_start"),
                    context.use("truncated_span"),
                    smallest(),
                    context.multiply(sign(), units()),
                ),
            ),
            context.let(
                "progress",
                context.call(
                    "relative_duration_sub",
                    _timestamp_duration(context, lambda: context.parameter("relative_end")),
                    bounds("start"),
                ),
            ),
            context.let(
                "increment_nanos",
                context.call(
                    "signed_duration_abs", context.call("relative_duration_sub", bounds("end"), bounds("start"))
                ),
            ),
            context.let(
                "rounded",
                context.call("round_mode_round_by_duration", context.parameter("mode"), progress(), increment_nanos()),
            ),
            context.let("grew", grew),
            context.let(
                "rounded_span",
                context.call(
                    "span_try_unit",
                    context.use("truncated_span"),
                    smallest(),
                    context.add(truncated(), context.multiply(units(), steps)),
                ),
            ),
            context.return_(
                context.new(
                    NUDGE,
                    span=context.use("rounded_span"),
                    rounded_relative_end=context.if_(context.use("grew"), bounds("end"), bounds("start")),
                    grew_big_unit=context.use("grew"),
                )
            ),
        )


nudge_relative_calendar_function(CIVIL)


def nudge_bubble_function(kind):
    calls = [
        "unit_rank",
        "span_without_lower",
        "span_get_unit",
        "span_try_unit",
        "relative_civil_checked_add",
        "relative_duration_sub",
    ]

    @function(
        kind_name(kind, "span_nudge_bubble"),
        [("nudge", NUDGE), ("relative", kind.relative_span), ("smallest", UNIT), ("largest", UNIT)],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_nudge_bubble(context):
        """`Nudge::bubble`: a rounding that grew carried into the larger units up to `largest` (into weeks only when
        `largest` is a week), while the reference plus the larger span doesn't pass the rounded end. jiff's loop over
        `Unit::next` from `max(smallest, day)` is unrolled over weeks, months and years (the sums of one unit never
        overflow)."""
        nudge = _parameter_field(context, "nudge")
        balanced, sign = (lambda: context.use("balanced")), (lambda: context.use("sign"))
        constant_i8 = lambda value: context.constant(value, "i8")  # noqa: E731
        smallest_rank = lambda: context.use("smallest_rank")  # noqa: E731
        largest_rank = lambda: _rank(context, context.parameter("largest"))  # noqa: E731

        def step(unit):
            start = lambda: context.use("start_" + unit)  # noqa: E731
            end = lambda: context.use("end_" + unit)  # noqa: E731
            threshold = context.call(
                kind_name(kind, "relative_civil_checked_add"),
                context.get(context.parameter("relative"), "start"),
                end(),
            )
            beyond = lambda: context.use("beyond_" + unit)  # noqa: E731
            body = context.sequence(
                context.let("start_" + unit, context.call("span_without_lower", balanced(), _unit(context, unit))),
                context.let(
                    "end_" + unit,
                    context.call(
                        "span_try_unit",
                        start(),
                        _unit(context, unit),
                        context.add(
                            context.call("span_get_unit", start(), _unit(context, unit)), context.wrap(sign(), "i64")
                        ),
                    ),
                ),
                context.let("threshold_" + unit, threshold),
                context.let(
                    "beyond_" + unit,
                    context.call(
                        "relative_duration_sub",
                        nudge("rounded_relative_end"),
                        _timestamp_duration(context, lambda: context.use("threshold_" + unit)),
                    ),
                ),
                context.if_(
                    context.or_(
                        context.equal(_signed_duration_sign(context, beyond), constant_i8(0)),
                        context.equal(_signed_duration_sign(context, beyond), sign()),
                    ),
                    context.set(balanced(), end()),
                    context.break_("units"),
                ),
            )
            considered = context.less(smallest_rank(), constant_i8(RANK[unit]))
            within = context.less_or_equal(constant_i8(RANK[unit]), largest_rank())
            statements = context.if_(context.and_(considered, context.not_(within)), context.break_("units"))
            if unit == "week":
                skip = context.not_equal(largest_rank(), constant_i8(RANK["week"]))
                return context.sequence(statements, context.if_(context.and_(considered, context.not_(skip)), body))
            return context.sequence(statements, context.if_(considered, body))

        return context.sequence(
            context.if_(
                context.or_(
                    context.not_(nudge("grew_big_unit")),
                    context.equal(_rank(context, context.parameter("smallest")), constant_i8(RANK["week"])),
                ),
                context.return_(nudge("span")),
            ),
            context.let(
                "smallest_rank",
                _rank(
                    context,
                    round_area.unit_max(context, lambda: context.parameter("smallest"), lambda: _unit(context, "day")),
                ),
            ),
            context.let("balanced", nudge("span")),
            context.let("sign", nudge("span", "sign")),
            context.loop("units", step("week"), step("month"), step("year"), context.break_("units")),
            context.return_(balanced()),
        )


nudge_bubble_function(CIVIL)


def relative_round_function(kind):
    calls = [
        "relative_civil_into_relative_span",
        "unit_rank",
        "span_nudge_relative_calendar",
        "span_nudge_relative_invariant",
        "span_nudge_bubble",
    ]

    @function(
        kind_name(kind, "span_relative_round"),
        [
            ("relative", kind.reference),
            ("span", SPAN),
            ("largest", UNIT),
            ("increment", round_area.INCREMENT),
            ("mode", round_area.ROUND_MODE),
        ],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, calls) + kind.round_calls,
    )
    def span_relative_round(context):
        """`Relative::round` of a civil reference: the span balanced up to `largest`, nudged (by calendar lengths for an
        increment of weeks or more, invariantly otherwise) and bubbled up."""
        relative_span = _local_field(context, "relative_span")
        increment = _parameter_field(context, "increment")
        calendar = context.call(
            kind_name(kind, "span_nudge_relative_calendar"),
            relative_span("span"),
            relative_span("start"),
            relative_span("end"),
            context.parameter("increment"),
            context.parameter("mode"),
        )
        invariant = context.call(
            "span_nudge_relative_invariant",
            relative_span("span"),
            _timestamp_duration(context, lambda: relative_span("end")),
            context.parameter("largest"),
            context.parameter("increment"),
            context.parameter("mode"),
        )
        return context.sequence(
            context.let(
                "relative_span",
                context.call(
                    kind_name(kind, "relative_civil_into_relative_span"),
                    context.parameter("relative"),
                    context.parameter("largest"),
                    context.parameter("span"),
                ),
            ),
            context.if_(
                context.equal(relative_span("span", "sign"), context.constant(0, "i8")),
                context.return_(relative_span("span")),
            ),
            context.let(
                "nudge", kind.nudge(context, increment, lambda: context.parameter("largest"), calendar, invariant)
            ),
            context.return_(
                context.call(
                    kind_name(kind, "span_nudge_bubble"),
                    context.use("nudge"),
                    context.use("relative_span"),
                    increment("unit"),
                    context.parameter("largest"),
                )
            ),
        )


relative_round_function(CIVIL)


# --- the span methods with a relative reference (factories over the kind of reference) ---


def _largest_both(context):
    return round_area.unit_max(
        context,
        lambda: context.call("span_largest_unit", context.parameter("span")),
        lambda: context.call("span_largest_unit", context.parameter("other")),
    )


RELATIVE_ADD_CALLS = ["span_largest_unit", "unit_rank", "relative_civil_new", "relative_civil_checked_add"]
RELATIVE_ADD_CALLS += ["relative_civil_until"]


def _add_relative_function(kind, name, argument, type_, invariant_add, relative_add):
    """`Span::checked_add((argument, relative))` (`argument` a span or a signed duration): relative to a reference,
    the span from it to it plus the span and `argument`, up to the largest unit of both spans (of the span, for a
    duration); the invariant addition `invariant_add` (span.py's, with `days_are_24_hours`) otherwise."""
    base = kind_calls(kind, RELATIVE_ADD_CALLS)
    relative_add = kind_name(kind, relative_add)
    calls = base + sorted({invariant_add, relative_add} - set(base))

    @function(
        kind_name(kind, name),
        [("span", SPAN), (argument, type_), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=calls,
    )
    def add_relative(context):
        def invariant():
            return context.return_(
                context.call(
                    invariant_add,
                    context.parameter("span"),
                    context.parameter(argument),
                    context.constant(True, "bool"),
                )
            )

        def body(start_statement, start):
            return [
                start_statement(),
                context.let(
                    "middle",
                    context.call(kind_name(kind, "relative_civil_checked_add"), start(), context.parameter("span")),
                ),
                context.let("end", context.call(relative_add, context.use("middle"), context.parameter(argument))),
                context.return_(
                    context.call(
                        kind_name(kind, "relative_civil_until"), start(), context.use("unit"), context.use("end")
                    )
                ),
            ]

        largest = (
            _largest_both(context) if type_ == SPAN else context.call("span_largest_unit", context.parameter("span"))
        )
        return context.sequence(
            context.let("unit", largest), kind.by_relative(context, lambda: context.use("unit"), invariant, body)
        )


def _sub_relative_functions(kind):
    """`Span::checked_sub((other, relative))` and its signed duration form: the negated argument added."""
    add, add_duration = kind_name(kind, "span_checked_add_relative"), kind_name(
        kind, "span_checked_add_duration_relative"
    )

    @function(
        kind_name(kind, "span_checked_sub_relative"),
        [("span", SPAN), ("other", SPAN), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=["span_negate", add],
    )
    def checked_sub_relative(context):
        negated = context.call("span_negate", context.parameter("other"))
        return context.return_(context.call(add, context.parameter("span"), negated, context.parameter("relative")))

    @function(
        kind_name(kind, "span_checked_sub_duration_relative"),
        [("span", SPAN), ("duration", duration_area.SIGNED_DURATION), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=[add_duration],
    )
    def checked_sub_duration_relative(context):
        """`SignedDuration::MIN` negates into an unsigned duration, beyond a signed one's range."""
        duration = lambda: context.parameter("duration")  # noqa: E731
        return context.sequence(
            context.if_(duration_area.seconds_is_min(context, duration), context.fail("duration_range_unsigned")),
            context.return_(
                context.call(
                    add_duration,
                    context.parameter("span"),
                    duration_area.signed_duration_negate(context, duration),
                    context.parameter("relative"),
                )
            ),
        )


def _compare_relative_function(kind):
    calls = ["span_largest_unit", "unit_rank", "relative_civil_new", "relative_civil_checked_add", "span_compare"]

    @function(
        kind_name(kind, "span_compare_relative"),
        [("span", SPAN), ("other", SPAN), ("relative", kind.param)],
        "i8",
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_compare_relative(context):
        """jiff's `Span::compare((other, relative))`: relative to a reference, the order of the reference plus each
        span (as timestamps)."""

        def invariant():
            return context.return_(
                context.call(
                    "span_compare",
                    context.parameter("span"),
                    context.parameter("other"),
                    context.constant(True, "bool"),
                )
            )

        add = kind_name(kind, "relative_civil_checked_add")

        def body(start_statement, start):
            return [
                start_statement(),
                context.let("span_end", context.call(add, start(), context.parameter("span"))),
                context.let("other_end", context.call(add, start(), context.parameter("other"))),
                context.return_(
                    _signed_duration_compare(
                        context,
                        lambda: _timestamp_duration(context, lambda: context.use("span_end")),
                        lambda: _timestamp_duration(context, lambda: context.use("other_end")),
                    )
                ),
            ]

        return context.sequence(
            context.let("unit", _largest_both(context)),
            kind.by_relative(context, lambda: context.use("unit"), invariant, body),
        )


TOTAL_CALLS = [
    "span_largest_unit",
    "unit_rank",
    "relative_civil_new",
    "relative_civil_into_relative_span",
    "span_total",
    "span_without_lower",
    "span_unit_start_and_end",
    "span_get_unit",
    "relative_duration_sub",
    "i128_to_f64",
    "i128_from_i64",
    "i128_add",
    "i128_multiply",
]


def _total_relative_function(kind):
    @function(
        kind_name(kind, "span_total_relative"),
        [("span", SPAN), ("unit", UNIT), ("relative", kind.param)],
        "f64",
        fallible=True,
        calls=kind_calls(kind, TOTAL_CALLS),
    )
    def span_total_relative(context):
        """jiff's `Span::total((unit, relative))`: relative to a reference and to a unit of days or more, the span's
        units of `unit` plus the fraction of the next one covered (lengths measured from the reference)."""

        def invariant():
            return context.return_(
                context.call(
                    "span_total", context.parameter("span"), context.parameter("unit"), context.constant(True, "bool")
                )
            )

        relative_span, bounds = _local_field(context, "relative_span"), _local_field(context, "bounds")
        sign = lambda: context.wrap(relative_span("span", "sign"), "i64")  # noqa: E731

        def nanos_f64(end, start):
            difference = lambda: context.call("relative_duration_sub", end(), start())  # noqa: E731
            return context.call("i128_to_f64", round_area.signed_duration_as_nanos(context, difference))

        def body(start_statement, start):
            fraction = context.divide(
                nanos_f64(lambda: _timestamp_duration(context, lambda: relative_span("end")), lambda: bounds("start")),
                nanos_f64(lambda: bounds("end"), lambda: bounds("start")),
            )
            unit_value = context.to_float(
                context.call("span_get_unit", relative_span("span"), context.parameter("unit"))
            )
            return [
                start_statement(),
                context.let(
                    "relative_span",
                    context.call(
                        kind_name(kind, "relative_civil_into_relative_span"),
                        start(),
                        context.parameter("unit"),
                        context.parameter("span"),
                    ),
                ),
                context.if_(
                    _rank_compare(context, context.less, context.parameter("unit"), "day"),
                    context.return_(
                        context.call(
                            "span_total",
                            relative_span("span"),
                            context.parameter("unit"),
                            context.constant(True, "bool"),
                        )
                    ),
                ),
                context.let(
                    "bounds",
                    context.call(
                        kind_name(kind, "span_unit_start_and_end"),
                        relative_span("start"),
                        context.call("span_without_lower", relative_span("span"), context.parameter("unit")),
                        context.parameter("unit"),
                        sign(),
                    ),
                ),
                context.return_(context.add(unit_value, context.multiply(fraction, context.to_float(sign())))),
            ]

        largest = lambda: context.call("span_largest_unit", context.parameter("span"))  # noqa: E731
        return context.sequence(
            context.let("largest", round_area.unit_max(context, lambda: context.parameter("unit"), largest)),
            kind.by_relative(context, lambda: context.use("largest"), invariant, body),
        )


ROUND_RELATIVE_CALLS = ["span_largest_unit", "unit_rank", "round_increment_for_span", "span_round"]
ROUND_RELATIVE_CALLS += ["relative_civil_new", "span_relative_round"]


def _round_relative_function(kind):
    @function(
        kind_name(kind, "span_round_relative"),
        [("span", SPAN), ("options", ROUND_BUILDER), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, ROUND_RELATIVE_CALLS),
    )
    def span_round_relative(context):
        """jiff's `Span::round(options.relative(relative))`: the increment and units checked first (as
        `SpanRound::round` does), then rounded invariantly (span.py's `span_round` with `days_are_24_hours`) or
        relative to the reference."""
        options = lambda field: context.get(context.parameter("options"), field)  # noqa: E731
        existing, largest = (lambda: context.use("existing")), (lambda: context.use("largest"))

        def invariant():
            return context.return_(
                context.call("span_round", context.parameter("span"), _round_days_are_24_hours(context, options))
            )

        def body(start_statement, start):
            return [
                start_statement(),
                context.return_(
                    context.call(
                        kind_name(kind, "span_relative_round"),
                        start(),
                        context.parameter("span"),
                        largest(),
                        context.use("increment"),
                        options("mode"),
                    )
                ),
            ]

        return context.sequence(
            context.let("existing", context.call("span_largest_unit", context.parameter("span"))),
            context.let(
                "largest",
                _largest_or(context, options, round_area.unit_max(context, lambda: options("smallest"), existing)),
            ),
            context.let("largest_overall", round_area.unit_max(context, existing, largest)),
            context.let(
                "increment", context.call("round_increment_for_span", options("smallest"), options("increment"))
            ),
            context.if_(
                context.less(_rank(context, largest()), _rank(context, options("smallest"))),
                context.fail(
                    "unit_largest_smaller_than_smallest",
                    context.new(span_area.UNIT_RANGE, smallest=options("smallest"), largest=largest()),
                ),
            ),
            kind.by_relative(context, lambda: context.use("largest_overall"), invariant, body),
        )


TO_DURATION_CALLS = ["span_largest_unit", "unit_rank", "span_to_duration_days_are_24_hours", "relative_civil_new"]
TO_DURATION_CALLS += ["relative_civil_into_relative_span", "span_to_invariant_duration"]


def _to_duration_relative_function(kind):
    @function(
        kind_name(kind, "span_to_duration_relative"),
        [("span", SPAN), ("relative", kind.param)],
        duration_area.SIGNED_DURATION,
        fallible=True,
        calls=kind_calls(kind, TO_DURATION_CALLS),
    )
    def span_to_duration_relative(context):
        """jiff's `Span::to_duration(relative)`: relative to a reference, the span balanced up to seconds (any error
        there is jiff's `ToDurationCivil`, the kind's `span_to_duration_civil_failed`)."""

        def invariant():
            return context.return_(context.call("span_to_duration_days_are_24_hours", context.parameter("span")))

        failed = kind_name(kind, "span_to_duration_civil_failed")

        def body(start_statement, start):
            into = kind_name(kind, "relative_civil_into_relative_span")
            balanced = context.call_result(into, start(), _unit(context, "second"), context.parameter("span"))
            return [
                start_statement(failed),
                _context_let(context, "relative_span", balanced, failed),
                context.return_(
                    context.call("span_to_invariant_duration", context.get(context.use("relative_span"), "span"))
                ),
            ]

        return context.sequence(
            context.let("largest", context.call("span_largest_unit", context.parameter("span"))),
            kind.by_relative(context, lambda: context.use("largest"), invariant, body),
        )


def span_relative_functions(kind):
    """The span methods relative to the kind's reference (`span_checked_add_relative`, ... in the kind's names)."""
    _add_relative_function(
        kind, "span_checked_add_relative", "other", SPAN, "span_checked_add", "relative_civil_checked_add"
    )
    _add_relative_function(
        kind,
        "span_checked_add_duration_relative",
        "duration",
        duration_area.SIGNED_DURATION,
        "span_checked_add_duration",
        "relative_civil_checked_add_duration",
    )
    _sub_relative_functions(kind)
    _compare_relative_function(kind)
    _total_relative_function(kind)
    _round_relative_function(kind)
    _to_duration_relative_function(kind)


span_relative_functions(CIVIL)


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


def _days_from_civil(year, month, day):
    year -= 1 if month <= 2 else 0
    era = year // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468


def relative_civil_argument(datetime):
    """A `relative_civil` argument: the datetime and its UTC timestamp (seconds and nanoseconds of one sign)."""
    date, time = datetime["date"], datetime["time"]
    seconds = time["hour"] * 3600 + time["minute"] * 60 + time["second"]
    total = (
        _days_from_civil(date["year"], date["month"], date["day"]) * SECONDS_PER_CIVIL_DAY + seconds
    ) * NANOSECONDS_PER_SECOND
    total += time["subsec_nanosecond"]
    second = abs(total) // NANOSECONDS_PER_SECOND * (1 if total >= 0 else -1)
    return {
        "datetime": datetime,
        "timestamp": {"second": second, "nanosecond": total - second * NANOSECONDS_PER_SECOND},
    }


def _datetime_argument(year, month, day, hour=0, minute=0, second=0, nanosecond=0):
    return time_area.datetime_value(civil_area.date(year, month, day), time_area.time(hour, minute, second, nanosecond))


def civil_relative(datetime):
    return {"civil": datetime}


DAYS_ARE_24_HOURS = "days_are_24_hours"
MIDNIGHT = time_area.time(0, 0, 0, 0)
DATETIME_A = _datetime_argument(2024, 1, 31)
DATETIME_B = _datetime_argument(2024, 2, 29, 12, 30, 0, 500_000_000)
DATETIME_C = _datetime_argument(1969, 12, 31, 23, 59, 59, 999_999_999)
# the last datetime whose next day has no UTC timestamp, and datetimes without one
DATETIME_NEAR_MAX = _datetime_argument(9999, 12, 30)
DATETIME_NEAR_MIN = _datetime_argument(-9999, 1, 3)
DATETIME_MIN = _datetime_argument(-9999, 1, 1)
DATETIME_MAX = _datetime_argument(9999, 12, 31, 23, 59, 59, 999_999_999)
RELATIVE_TO_A, RELATIVE_TO_B, RELATIVE_TO_NEAR_MAX, RELATIVE_TO_MIN = [
    civil_relative(datetime) for datetime in [DATETIME_A, DATETIME_B, DATETIME_NEAR_MAX, DATETIME_MIN]
]
RELATIVE_CIVIL_A, RELATIVE_CIVIL_B, RELATIVE_CIVIL_NEAR_MAX, RELATIVE_CIVIL_C = [
    relative_civil_argument(datetime) for datetime in [DATETIME_A, DATETIME_B, DATETIME_NEAR_MAX, DATETIME_C]
]

span_argument = span_area.span
ZERO = span_argument()
TIME_SPAN = span_argument(hours=26, minutes=61, seconds=59, milliseconds=1500, nanoseconds=999)
TIME_NEG = span_argument(hours=-1, minutes=-30, nanoseconds=-5)
MONTH = span_argument(months=1)
MONTH_DAYS = span_argument(months=1, days=15)
YEARS = span_argument(years=2, months=3, days=4)
MONTHS_NEG = span_argument(months=-1, hours=-12)
YEAR_NEG = span_argument(years=-1, months=-6, days=-20)
DAYS = span_argument(days=45, hours=13)
WEEK = span_argument(weeks=1)
MAXIMAL_TIME = span_argument(**{field: BOUND[span_area.BOUND_OF[field]].max for field in TIME_FIELDS})

case("span_relative_to_from_date", civil_area.date(2024, 1, 31))
case("span_relative_to_from_datetime", DATETIME_B)
case("span_relative_to_days_are_24_hours")

for _span, _unit_name in [(YEARS, "year"), (YEAR_NEG, "day"), (TIME_NEG, "nanosecond"), (YEARS, "hour")]:
    case("span_get_unit", _span, _unit_name)
for _span, _unit_name, _value in [
    (YEARS, "month", -7),
    (ZERO, "week", 3),
    (TIME_NEG, "minute", 0),
    (span_argument(hours=2), "hour", 0),
]:
    case("span_try_unit", _span, _unit_name, _value)
case("span_try_unit", ZERO, "year", 20000)
for _span, _unit_name in [(YEARS, "month"), (DAYS, "day"), (span_argument(days=1), "hour"), (YEAR_NEG, "year")]:
    case("span_only_lower", _span, _unit_name)
    case("span_without_lower", _span, _unit_name)

for _datetime in [DATETIME_A, DATETIME_C, DATETIME_NEAR_MIN, DATETIME_MIN, DATETIME_MAX]:
    case("relative_civil_new", _datetime)
for _relative_civil, _span in [
    (RELATIVE_CIVIL_A, MONTH),
    (RELATIVE_CIVIL_B, YEAR_NEG),
    (RELATIVE_CIVIL_NEAR_MAX, span_argument(days=1)),
    (RELATIVE_CIVIL_A, span_argument(years=19998)),
]:
    case("relative_civil_checked_add", _relative_civil, _span)
for _relative_civil, _signed_duration in [
    (RELATIVE_CIVIL_A, duration_area.signed_duration_argument(86400 * 31, 5)),
    (RELATIVE_CIVIL_C, duration_area.signed_duration_argument(0, 1)),
    (RELATIVE_CIVIL_NEAR_MAX, duration_area.signed_duration_argument(86400)),
    (RELATIVE_CIVIL_A, duration_area.SIGNED_DURATION_MAX),
]:
    case("relative_civil_checked_add_duration", _relative_civil, _signed_duration)
for _relative_civil, _unit_name, _other in [
    (RELATIVE_CIVIL_A, "month", RELATIVE_CIVIL_B),
    (RELATIVE_CIVIL_B, "year", RELATIVE_CIVIL_A),
    (RELATIVE_CIVIL_A, "hour", RELATIVE_CIVIL_C),
    (relative_civil_argument(DATETIME_NEAR_MIN), "nanosecond", RELATIVE_CIVIL_NEAR_MAX),
]:
    case("relative_civil_until", _relative_civil, _unit_name, _other)
for _relative_civil, _unit_name, _span in [
    (RELATIVE_CIVIL_A, "year", span_argument(days=400)),
    (RELATIVE_CIVIL_B, "month", YEAR_NEG),
    (RELATIVE_CIVIL_A, "nanosecond", span_argument(days=-1)),
]:
    case("relative_civil_into_relative_span", _relative_civil, _unit_name, _span)
case("relative_civil_into_relative_span", RELATIVE_CIVIL_NEAR_MAX, "day", span_argument(days=1))
case(
    "relative_civil_into_relative_span",
    relative_civil_argument(DATETIME_NEAR_MIN),
    "nanosecond",
    span_argument(years=10000),
)
for _left, _right in [
    (duration_area.signed_duration_argument(1, 600_000_000), duration_area.signed_duration_argument(0, 500_000_000)),
    (duration_area.signed_duration_argument(-5, -1), duration_area.signed_duration_argument(7)),
    (duration_area.signed_duration_argument(-1, -1), duration_area.signed_duration_argument(1, 1)),
]:
    case("relative_duration_add", _left, _right)
    case("relative_duration_sub", _left, _right)
for _relative_civil, _span, _unit_name, _amount in [
    (RELATIVE_CIVIL_A, MONTH, "month", 1),
    (RELATIVE_CIVIL_B, span_argument(years=-1), "year", -1),
    (RELATIVE_CIVIL_A, ZERO, "day", 1),
    (RELATIVE_CIVIL_A, ZERO, "month", 0),
    (RELATIVE_CIVIL_NEAR_MAX, ZERO, "day", 1),
]:
    case("span_unit_start_and_end", _relative_civil, _span, _unit_name, _amount)

# --- time arithmetic ---

TIME_A = time_area.time(23, 30, 0, 0)
TIME_B = time_area.time(0, 0, 0, 1)
TIME_C = time_area.time(12, 0, 59, 999_999_999)
for _time, _span in [
    (TIME_A, span_argument(hours=1)),
    (TIME_B, span_argument(hours=-25, nanoseconds=-1)),
    (TIME_C, TIME_SPAN),
    (TIME_A, WEEK),
    (TIME_A, MONTHS_NEG),
    (TIME_B, MAXIMAL_TIME),
]:
    case("time_overflowing_add", _time, _span)
for _time, _signed_duration in [
    (TIME_A, duration_area.signed_duration_argument(90000)),
    (TIME_B, duration_area.signed_duration_argument(-1, -1)),
    (TIME_C, duration_area.signed_duration_argument(1, 1)),
    (TIME_A, duration_area.SIGNED_DURATION_MAX),
    (TIME_B, duration_area.SIGNED_DURATION_MIN),
]:
    case("time_overflowing_add_duration", _time, _signed_duration)
TIME_SPANS = [
    span_argument(minutes=29),
    span_argument(hours=1),
    span_argument(nanoseconds=-1),
    span_argument(days=1),
    MAXIMAL_TIME,
    ZERO,
]
TIME_SIGNED_DURATIONS = [
    duration_area.signed_duration_argument(1799, 999_999_999),
    duration_area.signed_duration_argument(1800),
    duration_area.signed_duration_argument(-1, -1),
    duration_area.SIGNED_DURATION_MAX,
    duration_area.SIGNED_DURATION_MIN,
]
for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub", "wrapping_add", "wrapping_sub"]:
    for _time in [TIME_A, TIME_B] if _name.startswith("checked") else [TIME_A]:
        for _span in TIME_SPANS:
            case("time_" + _name, _time, _span)
        for _signed_duration in TIME_SIGNED_DURATIONS:
            case("time_" + _name + "_duration", _time, _signed_duration)
case("time_wrapping_add", TIME_C, span_argument(nanoseconds=-I64_MAX))
case("time_wrapping_sub", TIME_C, span_argument(hours=-(BOUND["span_hours"].max)))

# --- the difference builders ---

round_builder = span_area.builder
for _type_name, _value in [("date", civil_area.date(2024, 2, 29)), ("datetime", DATETIME_B), ("time", TIME_C)]:
    case(_type_name + "_difference_new", _value)
    _base = {_type_name: _value, "round": round_builder(None, "day" if _type_name == "date" else "nanosecond", "trunc")}
    case(_type_name + "_difference_smallest", _base, "month")
    case(_type_name + "_difference_largest", _base, "week")
    case(_type_name + "_difference_mode", _base, "half_even")
    case(_type_name + "_difference_increment", _base, 5)


def diff(type_name, value, largest=None, smallest=None, mode="trunc", increment=1):
    if smallest is None:
        smallest = "day" if type_name == "date" else "nanosecond"
    return {type_name: value, "round": round_builder(largest, smallest, mode, increment)}


# the spans between, unrounded (`*_with_largest_unit`: smallest unit and increment 1, or a unit error)
for _difference, _time in [
    (diff("time", TIME_A), TIME_B),
    (diff("time", TIME_B, "minute"), TIME_A),
    (diff("time", TIME_C, "nanosecond"), TIME_A),
    (diff("time", TIME_C, "day"), TIME_A),
    (diff("time", TIME_C, None, "day"), TIME_A),
    (diff("time", TIME_A), TIME_A),
]:
    case("time_difference_until_with_largest_unit", _difference, _time)
for _difference, _time in [
    (diff("time", TIME_A, None, "minute", "half_expand"), TIME_C),
    (diff("time", TIME_C, "minute", "second", "ceil", 15), TIME_B),
    (diff("time", TIME_A, "hour", "hour", "half_even"), TIME_C),
    (diff("time", TIME_C, "year"), TIME_B),
    (diff("time", TIME_C, None, "minute", "trunc", 7), TIME_B),
]:
    case("time_until", _time, _difference)
    case("time_since", _time, _difference)
for _left, _right in [(TIME_A, TIME_B), (TIME_C, TIME_A)]:
    case("time_duration_until", _left, _right)
    case("time_duration_since", _left, _right)

# --- date arithmetic ---

DATE_A = civil_area.date(2024, 1, 31)
DATE_B = civil_area.date(2024, 2, 29)
DATE_MAX = civil_area.date(9999, 12, 31)
DATE_MIN = civil_area.date(-9999, 1, 1)
for _date, _span in [
    (DATE_A, MONTH),
    (DATE_B, span_argument(years=1)),
    (DATE_B, span_argument(years=-4, months=-1)),
    (civil_area.date(2024, 3, 31), span_argument(months=-1, days=-1)),
    (DATE_A, span_argument(hours=48, minutes=1)),
    (DATE_A, span_argument(hours=-23)),
    (DATE_A, span_argument(weeks=3, days=2, hours=24)),
    (DATE_A, span_argument(days=-2)),
    (DATE_A, ZERO),
    (DATE_MAX, span_argument(days=1)),
    (DATE_MAX, span_argument(months=1)),
    (DATE_MIN, span_argument(months=-1)),
    (DATE_MIN, span_argument(years=19998)),
    (DATE_A, span_argument(years=-19998)),
    (DATE_MIN, span_argument(weeks=BOUND["span_weeks"].max)),
    (DATE_A, MAXIMAL_TIME),
]:
    case("date_checked_add", _date, _span)
DATE_SIGNED_DURATIONS = [
    duration_area.signed_duration_argument(86400 * 3 // 2),
    duration_area.signed_duration_argument(-86399, -999_999_999),
    duration_area.signed_duration_argument(-86400),
    duration_area.SIGNED_DURATION_MAX,
    duration_area.SIGNED_DURATION_MIN,
]
for _signed_duration in DATE_SIGNED_DURATIONS:
    for _date in [DATE_A, DATE_MAX]:
        case("date_checked_add_duration", _date, _signed_duration)
        case("date_checked_sub_duration", _date, _signed_duration)
        case("date_saturating_add_duration", _date, _signed_duration)
        case("date_saturating_sub_duration", _date, _signed_duration)
for _span in [MONTH, span_argument(days=-1), span_argument(years=19998)]:
    for _date in [DATE_A, DATE_MIN]:
        case("date_checked_sub", _date, _span)
        case("date_saturating_add", _date, _span)
        case("date_saturating_sub", _date, _span)

for _difference, _date in [
    (diff("date", DATE_B), DATE_A),
    (diff("date", DATE_A, "month"), DATE_B),
    (diff("date", civil_area.date(2025, 2, 28), "year"), DATE_B),
    (diff("date", DATE_B, "year"), civil_area.date(2025, 2, 28)),
    (diff("date", civil_area.date(2024, 3, 30), "month"), DATE_A),
    (diff("date", DATE_A, "month"), civil_area.date(2024, 3, 30)),
    (diff("date", civil_area.date(2023, 12, 31), "year"), civil_area.date(2025, 1, 1)),
    (diff("date", DATE_MAX, "week"), DATE_MIN),
    (diff("date", DATE_MAX, "month"), DATE_MIN),
    (diff("date", DATE_MIN, "year"), DATE_MAX),
    (diff("date", DATE_A, "hour"), DATE_B),
    (diff("date", DATE_A, None, "hour"), DATE_B),
    (diff("date", DATE_A, "year"), DATE_A),
]:
    case("date_difference_since_with_largest_unit", _difference, _date)
for _difference, _date in [
    (diff("date", DATE_B, "year", "month", "half_expand"), DATE_A),
    (diff("date", civil_area.date(2024, 8, 15), "year", "month", "half_even"), DATE_A),
    (diff("date", civil_area.date(2026, 7, 1), None, "year", "ceil"), DATE_B),
    (diff("date", civil_area.date(2024, 3, 20), None, "week", "half_expand"), DATE_A),
    (diff("date", civil_area.date(2024, 3, 20), None, "day", "floor", 10), DATE_A),
    (diff("date", DATE_A, "month"), DATE_B),
    (diff("date", DATE_MAX, "year", "year", "expand"), DATE_MIN),
    (diff("date", DATE_A, None, "minute"), DATE_B),
]:
    case("date_until", _date, _difference)
    case("date_since", _date, _difference)
for _left, _right in [(DATE_A, DATE_B), (DATE_MAX, DATE_MIN)]:
    case("date_duration_until", _left, _right)
    case("date_duration_since", _left, _right)

# --- datetime arithmetic ---

DATETIME_LATE = _datetime_argument(9999, 12, 31, 23)
for _datetime, _span in [
    (DATETIME_A, MONTH_DAYS),
    (DATETIME_B, span_argument(years=1, hours=12)),
    (DATETIME_B, span_argument(hours=-36, nanoseconds=-500_000_000)),
    (DATETIME_C, span_argument(nanoseconds=1)),
    (DATETIME_A, YEAR_NEG),
    (DATETIME_A, ZERO),
    (DATETIME_A, MAXIMAL_TIME),
    (_datetime_argument(9999, 12, 31), MONTH),
    (_datetime_argument(9999, 12, 31), span_argument(months=1, hours=1)),
    (DATETIME_LATE, span_argument(hours=2)),
    (_datetime_argument(9999, 12, 30, 23), span_argument(days=1, hours=2)),
    (_datetime_argument(-9999, 1, 1), span_argument(nanoseconds=-1)),
]:
    case("datetime_checked_add", _datetime, _span)
DATETIME_SIGNED_DURATIONS = [
    duration_area.signed_duration_argument(3600, 1),
    duration_area.signed_duration_argument(-86400 * 40, -1),
    duration_area.SIGNED_DURATION_MAX,
    duration_area.SIGNED_DURATION_MIN,
]
for _signed_duration in DATETIME_SIGNED_DURATIONS + [duration_area.signed_duration_argument(7200)]:
    for _datetime in [DATETIME_B, DATETIME_LATE]:
        case("datetime_checked_add_duration", _datetime, _signed_duration)
for _signed_duration in DATETIME_SIGNED_DURATIONS:
    for _datetime in [DATETIME_B, DATETIME_MIN]:
        case("datetime_checked_sub_duration", _datetime, _signed_duration)
        case("datetime_saturating_add_duration", _datetime, _signed_duration)
        case("datetime_saturating_sub_duration", _datetime, _signed_duration)
for _span in [MONTH_DAYS, span_argument(nanoseconds=-1), span_argument(years=19998)]:
    for _datetime in [DATETIME_B, DATETIME_MIN]:
        case("datetime_checked_sub", _datetime, _span)
        case("datetime_saturating_add", _datetime, _span)
        case("datetime_saturating_sub", _datetime, _span)

for _difference, _datetime in [
    (diff("datetime", DATETIME_B), DATETIME_A),
    (diff("datetime", DATETIME_B, "year"), DATETIME_A),
    (diff("datetime", DATETIME_A, "month"), DATETIME_B),
    (diff("datetime", _datetime_argument(2024, 3, 1, 6), "month"), DATETIME_B),
    (diff("datetime", DATETIME_B, "week"), DATETIME_C),
    (diff("datetime", DATETIME_C, "hour"), DATETIME_B),
    (diff("datetime", DATETIME_MAX, "nanosecond"), DATETIME_MIN),
    (diff("datetime", DATETIME_MAX, "year"), DATETIME_MIN),
    (diff("datetime", DATETIME_A), DATETIME_B),
    (diff("datetime", DATETIME_A, "year"), DATETIME_A),
]:
    case("datetime_difference_until_with_largest_unit", _difference, _datetime)
for _difference, _datetime in [
    (diff("datetime", DATETIME_B, "year", "day", "half_expand"), DATETIME_A),
    (diff("datetime", DATETIME_B, None, "hour", "ceil", 5), DATETIME_C),
    (diff("datetime", DATETIME_B, "month", "minute", "half_even", 15), DATETIME_A),
    (diff("datetime", _datetime_argument(2024, 3, 15, 12), "year", "month", "half_expand"), DATETIME_A),
    (diff("datetime", _datetime_argument(2024, 3, 15, 12), None, "week", "half_expand"), DATETIME_A),
    (diff("datetime", DATETIME_MAX, "year", "year", "expand"), DATETIME_MIN),
    (diff("datetime", DATETIME_B, "hour", "day"), DATETIME_A),
    (diff("datetime", DATETIME_B, None, "hour", "trunc", 7), DATETIME_A),
]:
    case("datetime_until", _datetime, _difference)
    case("datetime_since", _datetime, _difference)
for _left, _right in [(DATETIME_A, DATETIME_B), (DATETIME_MAX, DATETIME_MIN)]:
    case("datetime_duration_until", _left, _right)
    case("datetime_duration_since", _left, _right)

# --- rounding relative to a civil datetime ---

for _balanced, _end, _largest, _increment, _mode in [
    (
        span_argument(days=1, hours=13),
        duration_area.signed_duration_argument(1706745600 + 86400 + 13 * 3600),
        "day",
        round_area.increment("day", 1),
        "half_expand",
    ),
    (
        span_argument(months=-1, hours=-11),
        duration_area.signed_duration_argument(-1000),
        "month",
        round_area.increment("hour", 6),
        "ceil",
    ),
    (
        span_argument(weeks=1, minutes=1),
        duration_area.signed_duration_argument(0),
        "nanosecond",
        round_area.increment("minute", 1),
        "trunc",
    ),
]:
    case("span_nudge_relative_invariant", _balanced, _end, _largest, _increment, _mode)
for _balanced, _start, _end, _increment, _mode in [
    (
        span_argument(months=1, days=15),
        RELATIVE_CIVIL_A,
        relative_civil_argument(_datetime_argument(2024, 3, 15)),
        round_area.increment("month", 1),
        "half_expand",
    ),
    (
        span_argument(years=-1, months=-6),
        RELATIVE_CIVIL_B,
        relative_civil_argument(_datetime_argument(2022, 8, 29, 12, 30, 0, 500_000_000)),
        round_area.increment("year", 1),
        "floor",
    ),
    (
        span_argument(days=10),
        RELATIVE_CIVIL_A,
        relative_civil_argument(_datetime_argument(2024, 2, 10)),
        round_area.increment("week", 2),
        "half_even",
    ),
]:
    case("span_nudge_relative_calendar", _balanced, _start, _end, _increment, _mode)


def nudge(span_, end, grew):
    return {"span": span_, "rounded_relative_end": end, "grew_big_unit": grew}


def relative_span_argument(start, end, span_):
    return {"span": span_, "start": start, "end": end}


_RELATIVE_SPAN_A = relative_span_argument(
    RELATIVE_CIVIL_A, relative_civil_argument(_datetime_argument(2024, 12, 31)), span_argument(months=11)
)
for _nudge, _relative_span, _smallest, _largest in [
    (
        nudge(span_argument(months=12), duration_area.signed_duration_argument(1735603200 + 86400), True),
        _RELATIVE_SPAN_A,
        "month",
        "year",
    ),
    (
        nudge(span_argument(months=12), duration_area.signed_duration_argument(1735603200 + 86400), True),
        _RELATIVE_SPAN_A,
        "month",
        "month",
    ),
    (
        nudge(span_argument(months=12), duration_area.signed_duration_argument(1735603200 + 86400), False),
        _RELATIVE_SPAN_A,
        "month",
        "year",
    ),
    (
        nudge(span_argument(days=7), duration_area.signed_duration_argument(1706745600 + 6 * 86400), True),
        relative_span_argument(RELATIVE_CIVIL_A, RELATIVE_CIVIL_A, span_argument(days=6)),
        "day",
        "week",
    ),
    (
        nudge(span_argument(days=7), duration_area.signed_duration_argument(1706745600 + 6 * 86400), True),
        relative_span_argument(RELATIVE_CIVIL_A, RELATIVE_CIVIL_A, span_argument(days=6)),
        "day",
        "month",
    ),
    (nudge(span_argument(weeks=1), duration_area.signed_duration_argument(0), True), _RELATIVE_SPAN_A, "week", "year"),
]:
    case("span_nudge_bubble", _nudge, _relative_span, _smallest, _largest)
for _relative_civil, _span, _largest, _increment, _mode in [
    (RELATIVE_CIVIL_A, MONTH_DAYS, "year", round_area.increment("month", 1), "half_expand"),
    (RELATIVE_CIVIL_B, YEAR_NEG, "year", round_area.increment("day", 1), "trunc"),
    (RELATIVE_CIVIL_A, DAYS, "month", round_area.increment("hour", 12), "half_even"),
    (RELATIVE_CIVIL_A, ZERO, "year", round_area.increment("year", 1), "expand"),
    (RELATIVE_CIVIL_A, span_argument(days=-20), "month", round_area.increment("month", 1), "expand"),
]:
    case("span_relative_round", _relative_civil, _span, _largest, _increment, _mode)

# --- the span methods with a relative reference ---

RELATIVE_REFERENCES = [RELATIVE_TO_A, RELATIVE_TO_B, DAYS_ARE_24_HOURS, RELATIVE_TO_NEAR_MAX, RELATIVE_TO_MIN]
for _left, _right in [
    (MONTH, span_argument(days=1)),
    (span_argument(days=30), span_argument(hours=-1)),
    (TIME_SPAN, TIME_NEG),
    (YEARS, MONTHS_NEG),
    (WEEK, span_argument(days=1)),
    (ZERO, ZERO),
]:
    for _relative in RELATIVE_REFERENCES:
        case("span_checked_add_relative", _left, _right, _relative)
    for _relative in [RELATIVE_TO_A, DAYS_ARE_24_HOURS]:
        case("span_checked_sub_relative", _left, _right, _relative)
case("span_checked_add_relative", span_argument(years=19998), span_argument(years=1), RELATIVE_TO_A)
for _span, _signed_duration in [
    (MONTH, duration_area.signed_duration_argument(86400)),
    (span_argument(years=1), duration_area.signed_duration_argument(-1, -5)),
    (TIME_SPAN, duration_area.signed_duration_argument(3600)),
    (span_argument(days=1), duration_area.SIGNED_DURATION_MIN),
    (MONTH, duration_area.SIGNED_DURATION_MAX),
    (span_argument(seconds=1), duration_area.SIGNED_DURATION_MAX),
]:
    for _relative in [RELATIVE_TO_A, DAYS_ARE_24_HOURS, RELATIVE_TO_NEAR_MAX]:
        case("span_checked_add_duration_relative", _span, _signed_duration, _relative)
    for _relative in [RELATIVE_TO_B, DAYS_ARE_24_HOURS]:
        case("span_checked_sub_duration_relative", _span, _signed_duration, _relative)
for _left, _right, _relative_references in [
    (MONTH, span_argument(days=30), [RELATIVE_TO_A, RELATIVE_TO_B, DAYS_ARE_24_HOURS]),
    (span_argument(months=1), span_argument(days=29), [RELATIVE_TO_B]),
    (span_argument(years=1), span_argument(days=365), [RELATIVE_TO_A, civil_relative(_datetime_argument(2023, 3, 1))]),
    (TIME_SPAN, TIME_NEG, [RELATIVE_TO_A, DAYS_ARE_24_HOURS]),
    (WEEK, span_argument(days=7), [RELATIVE_TO_A, DAYS_ARE_24_HOURS]),
    (span_argument(days=1), ZERO, [RELATIVE_TO_NEAR_MAX, RELATIVE_TO_MIN]),
]:
    for _relative in _relative_references:
        case("span_compare_relative", _left, _right, _relative)
        case("span_compare_relative", _right, _left, _relative)
for _span, _unit_name, _relative_references in [
    (MONTH_DAYS, "month", [RELATIVE_TO_A, RELATIVE_TO_B]),
    (span_argument(years=1), "day", [RELATIVE_TO_A, RELATIVE_TO_B, DAYS_ARE_24_HOURS]),
    (DAYS, "month", [RELATIVE_TO_A]),
    (MONTHS_NEG, "day", [RELATIVE_TO_A, RELATIVE_TO_B]),
    (YEAR_NEG, "year", [RELATIVE_TO_A]),
    (span_argument(days=1), "hour", [RELATIVE_TO_A, DAYS_ARE_24_HOURS]),
    (DAYS, "week", [RELATIVE_TO_A, DAYS_ARE_24_HOURS]),
    (ZERO, "day", [RELATIVE_TO_A]),
    (ZERO, "hour", [RELATIVE_TO_A]),
    (TIME_SPAN, "minute", [RELATIVE_TO_MIN]),
    (MONTH, "day", [RELATIVE_TO_NEAR_MAX, RELATIVE_TO_MIN]),
]:
    for _relative in _relative_references:
        case("span_total_relative", _span, _unit_name, _relative)
ROUND_RELATIVE = [
    round_builder(None, "month"),
    round_builder("year", "day"),
    round_builder(None, "day", "ceil"),
    round_builder(None, "year", "trunc"),
    round_builder("day", "hour"),
    round_builder(None, "week", "half_expand", 2),
    round_builder(None, "day", "half_even", 7),
    round_builder("hour", "minute"),
]
ROUND_RELATIVE_ONCE = [
    round_builder("day", "month"),
    round_builder(None, "hour", "half_expand", 7),
    round_builder("month", "day", days_are_24_hours=True),
]
for _i, _span in enumerate([MONTH_DAYS, DAYS, YEAR_NEG, span_argument(hours=36), TIME_NEG, ZERO]):
    for _round in ROUND_RELATIVE + (ROUND_RELATIVE_ONCE if _i == 0 else []):
        for _relative in [RELATIVE_TO_A, RELATIVE_TO_B] if _i in [0, 2] else [RELATIVE_TO_A]:
            case("span_round_relative", _span, _round, _relative)
for _span, _round, _relative in [
    (DAYS, round_builder("week", "day"), DAYS_ARE_24_HOURS),
    (MONTH_DAYS, round_builder(None, "day"), DAYS_ARE_24_HOURS),
    (TIME_SPAN, round_builder(None, "hour"), DAYS_ARE_24_HOURS),
    (MONTH, round_builder(None, "day"), RELATIVE_TO_NEAR_MAX),
    (MONTH, round_builder(None, "day"), RELATIVE_TO_MIN),
    (TIME_SPAN, round_builder(None, "minute"), RELATIVE_TO_MIN),
    (span_argument(days=-1), round_builder("nanosecond", "nanosecond", days_are_24_hours=True), RELATIVE_TO_A),
]:
    case("span_round_relative", _span, _round, _relative)
for _span in [
    MONTH,
    span_argument(days=2),
    TIME_SPAN,
    span_argument(years=1, days=1),
    ZERO,
    span_argument(weeks=-1, nanoseconds=-1),
]:
    for _relative in [RELATIVE_TO_A, DAYS_ARE_24_HOURS, RELATIVE_TO_MIN]:
        case("span_to_duration_relative", _span, _relative)
case("span_to_duration_relative", MONTH, RELATIVE_TO_NEAR_MAX)
case("span_to_duration_relative", span_argument(years=1), RELATIVE_TO_B)

# --- the oracle (oracle.py) ---

RUST_UNITS = round_area.RUST_UNITS


def _rust_relative_civil(argument):
    timestamp = argument["timestamp"]
    return "RC({}, jiff::Timestamp::new({}, {}).unwrap())".format(
        time_area._jiff_datetime(argument["datetime"]), timestamp["second"], timestamp["nanosecond"]
    )


def _rust_difference(type_name, rust, value):
    def make(argument):
        rounding = argument["round"]
        more = ""
        if "some" in rounding["largest"]:
            more += ".largest(jiff::Unit::{})".format(RUST_UNITS[rounding["largest"]["some"]])
        return round_area.rust_builder("jiff::civil::" + rust, rounding, more).replace(
            "::new()", "::new(" + value(argument[type_name]) + ")", 1
        )

    return make


def _rust_relative(argument):
    return (
        "Rel::D24"
        if argument == DAYS_ARE_24_HOURS
        else "Rel::Civil({})".format(time_area._jiff_datetime(argument["civil"]))
    )


ORACLE = {
    "span_relative_to_from_date": "jiff::SpanRelativeTo::from({D0})",
    "span_relative_to_from_datetime": "jiff::SpanRelativeTo::from({DT0})",
    "span_relative_to_days_are_24_hours": "jiff::SpanRelativeTo::days_are_24_hours()",
    "span_get_unit": "sp_get({SP0}, jiff::Unit::{U1})",
    "span_try_unit": "sp_try({SP0}, jiff::Unit::{U1}, {a2})",
    "span_only_lower": "sp_lower({SP0}, jiff::Unit::{U1}, true)",
    "span_without_lower": "sp_lower({SP0}, jiff::Unit::{U1}, false)",
    "relative_civil_new": "rc_new({DT0})",
    "relative_civil_checked_add": "rc_add({RC0}, {SP1})",
    "relative_civil_checked_add_duration": "rc_add_d({RC0}, {S1})",
    "relative_civil_until": "rc_until({RC0}, jiff::Unit::{U1}, {RC2})",
    "relative_civil_into_relative_span": "rc_relspan({RC0}, jiff::Unit::{U1}, {SP2})",
    "relative_duration_add": "{S0} + {S1}",
    "relative_duration_sub": "{S0} - {S1}",
    "span_unit_start_and_end": "unit_start_end({RC0}, {SP1}, jiff::Unit::{U2}, {a3})",
    "time_overflowing_add": "t_over({T0}, {SP1})",
    "time_overflowing_add_duration": "t_over_d({T0}, {S1})",
    "time_difference_until_with_largest_unit": "{T1}.until({TD0})",
    "date_difference_since_with_largest_unit": "{D1}.until({DD0})",
    "datetime_difference_until_with_largest_unit": "{DT1}.until({DTD0})",
    "span_nudge_relative_invariant": "nudge_inv({SP0}, {S1}, jiff::Unit::{U2}, jiff::Unit::{RI3[0]}, {RI3[1]}, "
    "jiff::RoundMode::{M4})",
    "span_nudge_relative_calendar": "nudge_cal({SP0}, {RC1}, {RC2}, jiff::Unit::{RI3[0]}, {RI3[1]}, "
    "jiff::RoundMode::{M4})",
    "span_nudge_bubble": "bubble({NU0}, {RS1}, jiff::Unit::{U2}, jiff::Unit::{U3})",
    "span_relative_round": "{SP1}.round(jiff::SpanRound::new().largest(jiff::Unit::{U2}).smallest(jiff::Unit::{RI3[0]})"
    ".increment({RI3[1]}).mode(jiff::RoundMode::{M4}).relative({RC0}.0))",
    "span_checked_add_relative": "{SP0}.checked_add(sp_rel({SP1}, {R2}))",
    "span_checked_sub_relative": "{SP0}.checked_sub(sp_rel({SP1}, {R2}))",
    "span_checked_add_duration_relative": "flat(sd_catch(|| {SP0}.checked_add(sd_rel({S1}, {R2}))))",
    "span_checked_sub_duration_relative": "flat(sd_catch(|| {SP0}.checked_sub(sd_rel({S1}, {R2}))))",
    "span_compare_relative": "{SP0}.compare(jiff::SpanCompare::from(({SP1}, rel_to({R2}))))",
    "span_total_relative": "flat(unit_catch(|| {SP0}.total((jiff::Unit::{U1}, rel_to({R2})))))",
    "span_round_relative": "{SP0}.round({SPR1}.relative(rel_to({R2})))",
    "span_to_duration_relative": "{SP0}.to_duration(rel_to({R1}))",
}
for _type_name, _rust in [("date", "DateDifference"), ("datetime", "DateTimeDifference"), ("time", "TimeDifference")]:
    _difference_placeholder = {"date": "{DD0}", "datetime": "{DTD0}", "time": "{TD0}"}[_type_name]
    _value = {"date": "{D0}", "datetime": "{DT0}", "time": "{T0}"}[_type_name]
    ORACLE[_type_name + "_difference_new"] = "jiff::civil::" + _rust + "::new(" + _value + ")"
    ORACLE[_type_name + "_difference_smallest"] = _difference_placeholder + ".smallest(jiff::Unit::{U1})"
    ORACLE[_type_name + "_difference_largest"] = _difference_placeholder + ".largest(jiff::Unit::{U1})"
    ORACLE[_type_name + "_difference_mode"] = _difference_placeholder + ".mode(jiff::RoundMode::{M1})"
    ORACLE[_type_name + "_difference_increment"] = _difference_placeholder + ".increment({a1})"
    _argument_letter = {"date": "D", "datetime": "DT", "time": "T"}[_type_name]
    for _name in ["until", "since"]:
        ORACLE[_type_name + "_" + _name] = (
            "{" + _argument_letter + "0}." + _name + "(" + _difference_placeholder.replace("0", "1") + ")"
        )
        ORACLE[_type_name + "_duration_" + _name] = (
            "{" + _argument_letter + "0}.duration_" + _name + "({" + _argument_letter + "1})"
        )
    for _name in ["checked_add", "checked_sub"]:
        ORACLE[_type_name + "_" + _name] = "{" + _argument_letter + "0}." + _name + "({SP1})"
        ORACLE[_type_name + "_" + _name + "_duration"] = "{" + _argument_letter + "0}." + _name + "({S1})"
    for _name in ["saturating_add", "saturating_sub"] + (
        ["wrapping_add", "wrapping_sub"] if _type_name == "time" else []
    ):
        ORACLE[_type_name + "_" + _name] = "{" + _argument_letter + "0}." + _name + "({SP1})"
        ORACLE[_type_name + "_" + _name + "_duration"] = "{" + _argument_letter + "0}." + _name + "({S1})"

ORACLE_ARGS = {
    RELATIVE_TO: ("R", _rust_relative),
    RELATIVE_CIVIL: ("RC", _rust_relative_civil),
    RELATIVE_SPAN: (
        "RS",
        lambda argument: "RS({}, {}, {})".format(
            span_area._rust_span(argument["span"]),
            _rust_relative_civil(argument["start"]),
            _rust_relative_civil(argument["end"]),
        ),
    ),
    NUDGE: (
        "NU",
        lambda argument: "NU({}, jiff::SignedDuration::new({secs}, {nanos}), {})".format(
            span_area._rust_span(argument["span"]),
            "true" if argument["grew_big_unit"] else "false",
            **argument["rounded_relative_end"],
        ),
    ),
    DIFFERENCE["date"]: ("DD", _rust_difference("date", "DateDifference", civil_area.jiff_date)),
    DIFFERENCE["datetime"]: ("DTD", _rust_difference("datetime", "DateTimeDifference", time_area._jiff_datetime)),
    DIFFERENCE["time"]: ("TD", _rust_difference("time", "TimeDifference", time_area._jiff_time)),
}

ORACLE_ENUM_ARGS = {}

# `Rel`/`rel_to`: a `span_relative_to` as jiff's; `sp_rel`/`sd_rel`: a span or signed duration with it; `sp_get`,
# `sp_try`, `sp_lower`: jiff's crate-internal `get_unit`, `try_unit`, `only_lower`/`without_lower` through the
# public setters; `RC`, `RS`, `NU`, `USE`: jiff's internal `RelativeCivil`, `RelativeSpan`, `Nudge` and
# `unit_start_and_end` pair, and `rc_*`, `unit_start_end`, `nudge_*`, `bubble` their functions (src/span.rs)
# written over the public API, their errors as jiff's context chains; `t_over*`: `Time::overflowing_add*`;
# `unit_catch`: jiff's assertion of a unit's nonzero length (`total`) as an error.
ORACLE_OUT = r"""
#[derive(Clone, Copy)]
enum Rel {
    Civil(jiff::civil::DateTime),
    D24,
}

fn rel_to(r: Rel) -> jiff::SpanRelativeTo<'static> {
    match r {
        Rel::Civil(dt) => jiff::SpanRelativeTo::from(dt),
        Rel::D24 => jiff::SpanRelativeTo::days_are_24_hours(),
    }
}

fn sp_rel(s: jiff::Span, r: Rel) -> jiff::SpanArithmetic<'static> {
    match r {
        Rel::Civil(dt) => jiff::SpanArithmetic::from((s, dt)),
        Rel::D24 => jiff::SpanArithmetic::from(s).days_are_24_hours(),
    }
}

fn sd_rel(d: jiff::SignedDuration, r: Rel) -> jiff::SpanArithmetic<'static> {
    match r {
        Rel::Civil(dt) => jiff::SpanArithmetic::from((d, dt)),
        Rel::D24 => jiff::SpanArithmetic::from(d).days_are_24_hours(),
    }
}

impl Out for jiff::SpanRelativeTo<'_> {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        match dbg_field(&s, "kind").strip_prefix("Civil(") {
            Some(r) => {
                let dt: jiff::civil::DateTime = r[..r.len() - 1].parse().unwrap();
                format!("{{\"civil\":{}}}", dt.out())
            }
            None => "\"days_are_24_hours\"".to_string(),
        }
    }
}

fn span_round_json(s: &str) -> String {
    let largest = match dbg_some(dbg_field(s, "largest")) {
        Some(u) => format!("{{\"some\":\"{}\"}}", snake(u)),
        None => "{\"none\":null}".to_string(),
    };
    format!(
        "{{\"largest\":{},\"smallest\":\"{}\",\"mode\":\"{}\",\"increment\":{},\"days_are_24_hours\":{}}}",
        largest, snake(dbg_field(s, "smallest")), snake(dbg_field(s, "mode")), dbg_field(s, "increment"),
        dbg_field(s, "relative") != "None"
    )
}

impl Out for jiff::civil::DateDifference {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        let v: jiff::civil::Date = dbg_field(&s, "date").parse().unwrap();
        format!("{{\"date\":{},\"round\":{}}}", v.out(), span_round_json(&s))
    }
}

impl Out for jiff::civil::DateTimeDifference {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        let v: jiff::civil::DateTime = dbg_field(&s, "datetime").parse().unwrap();
        format!("{{\"datetime\":{},\"round\":{}}}", v.out(), span_round_json(&s))
    }
}

impl Out for jiff::civil::TimeDifference {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        let v: jiff::civil::Time = dbg_field(&s, "time").parse().unwrap();
        format!("{{\"time\":{},\"round\":{}}}", v.out(), span_round_json(&s))
    }
}

const UNITS: [jiff::Unit; 10] = [
    jiff::Unit::Year, jiff::Unit::Month, jiff::Unit::Week, jiff::Unit::Day, jiff::Unit::Hour, jiff::Unit::Minute,
    jiff::Unit::Second, jiff::Unit::Millisecond, jiff::Unit::Microsecond, jiff::Unit::Nanosecond,
];

fn sp_get(s: jiff::Span, u: jiff::Unit) -> i64 {
    use jiff::Unit::*;
    match u {
        Year => s.get_years() as i64, Month => s.get_months() as i64, Week => s.get_weeks() as i64,
        Day => s.get_days() as i64, Hour => s.get_hours() as i64, Minute => s.get_minutes(),
        Second => s.get_seconds(), Millisecond => s.get_milliseconds(), Microsecond => s.get_microseconds(),
        Nanosecond => s.get_nanoseconds(),
    }
}

fn sp_try(s: jiff::Span, u: jiff::Unit, v: i64) -> Result<jiff::Span, jiff::Error> {
    use jiff::Unit::*;
    match u {
        Year => s.try_years(v), Month => s.try_months(v), Week => s.try_weeks(v), Day => s.try_days(v),
        Hour => s.try_hours(v), Minute => s.try_minutes(v), Second => s.try_seconds(v),
        Millisecond => s.try_milliseconds(v), Microsecond => s.try_microseconds(v),
        Nanosecond => s.try_nanoseconds(v),
    }
}

fn sp_lower(s: jiff::Span, u: jiff::Unit, keep_below: bool) -> jiff::Span {
    let mut out = s;
    for x in UNITS {
        if (x < u) != keep_below {
            out = sp_try(out, x, 0).unwrap();
        }
    }
    out
}

fn plural(u: jiff::Unit) -> String {
    snake(&format!("{:?}", u)) + "s"
}

#[derive(Clone, Copy)]
struct RC(jiff::civil::DateTime, jiff::Timestamp);

impl Out for RC {
    fn out(&self) -> String {
        format!("{{\"datetime\":{},\"timestamp\":{}}}", self.0.out(), self.1.out())
    }
}

fn rc_new(dt: jiff::civil::DateTime) -> Result<RC, String> {
    dt.to_zoned(jiff::tz::TimeZone::UTC).map(|z| RC(dt, z.timestamp())).map_err(|e| {
        format!("failed to interpret datetime in UTC in order to convert it to a timestamp: {}", e)
    })
}

fn rc_add(r: RC, s: jiff::Span) -> Result<RC, String> {
    rc_new(r.0.checked_add(s).map_err(|e| e.to_string())?)
}

fn rc_add_d(r: RC, d: jiff::SignedDuration) -> Result<RC, String> {
    rc_new(r.0.checked_add(d).map_err(|e| e.to_string())?)
}

fn rc_until(r: RC, u: jiff::Unit, other: RC) -> Result<jiff::Span, String> {
    r.0.until((u, other.0))
        .map_err(|e| format!("failed to get span between datetimes with largest unit set to '{}': {}", plural(u), e))
}

struct RS(jiff::Span, RC, RC);

impl Out for RS {
    fn out(&self) -> String {
        format!("{{\"span\":{},\"start\":{},\"end\":{}}}", self.0.out(), self.1.out(), self.2.out())
    }
}

fn rc_relspan(r: RC, u: jiff::Unit, s: jiff::Span) -> Result<RS, String> {
    let end = rc_add(r, s)?;
    Ok(RS(rc_until(r, u, end)?, r, end))
}

struct USE(jiff::SignedDuration, jiff::SignedDuration);

impl Out for USE {
    fn out(&self) -> String {
        format!("{{\"start\":{},\"end\":{}}}", self.0.out(), self.1.out())
    }
}

const UNIT_ZERO: &str = "jiff-port: relative unit of zero length";

fn unit_start_end(r: RC, s: jiff::Span, u: jiff::Unit, amount: i64) -> Result<USE, String> {
    let amount = sp_get(s, u).checked_add(amount).unwrap();
    let span_amount = sp_try(s, u, amount).map_err(|e| e.to_string())?;
    let r0 = rc_add(r, s)?.1.as_duration();
    let r1 = rc_add(r, span_amount)?.1.as_duration();
    if r0 == r1 {
        return Err(UNIT_ZERO.to_string());
    }
    Ok(USE(r0, r1))
}

fn unit_catch<T>(f: impl FnOnce() -> T + std::panic::UnwindSafe) -> Result<T, &'static str> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f).map_err(|_| UNIT_ZERO);
    let _ = std::panic::take_hook();
    r
}

struct NU(jiff::Span, jiff::SignedDuration, bool);

impl Out for NU {
    fn out(&self) -> String {
        format!(
            "{{\"span\":{},\"rounded_relative_end\":{},\"grew_big_unit\":{}}}",
            self.0.out(), self.1.out(), self.2
        )
    }
}

fn nudge_inv(
    bal: jiff::Span, end: jiff::SignedDuration, largest: jiff::Unit, iu: jiff::Unit, iv: i64, m: jiff::RoundMode,
) -> Result<NU, String> {
    let bn = sp_inv(bal);
    let inc = unit_duration(iu).unwrap().as_nanos() * iv as i128;
    let rn = jiff::SignedDuration::from_nanos_i128(round_by_i128(m, bn.as_nanos(), inc));
    // `from_invariant_duration` splits a duration into days and smaller units for every unit above weeks
    let units = if largest > jiff::Unit::Week { jiff::Unit::Day } else { largest };
    let s = sp_from_inv(units, rn).map_err(|e| {
        format!("failed to convert rounded nanoseconds to span for largest unit set to '{}': {}", plural(largest), e)
    })?;
    let s = s.years(bal.get_years()).months(bal.get_months()).weeks(bal.get_weeks());
    let diff_days = rn.as_secs() / 86400 - bn.as_secs() / 86400;
    Ok(NU(s, end + (rn - bn), diff_days.signum() == bal.signum() as i64))
}

fn nudge_cal(bal: jiff::Span, start: RC, end: RC, iu: jiff::Unit, iv: i64, m: jiff::RoundMode)
    -> Result<NU, String> {
    let sign = bal.signum() as i64;
    let truncated = iv * (sp_get(bal, iu) / iv);
    let s = sp_try(sp_lower(bal, iu, false), iu, truncated).map_err(|e| e.to_string())?;
    let USE(r0, r1) = unit_start_end(start, s, iu, sign * iv)?;
    let progress = end.1.as_duration() - r0;
    let inc = (r1 - r0).abs();
    let rounded = jiff::SignedDuration::from_nanos_i128(round_by_i128(m, progress.as_nanos(), inc.as_nanos()));
    let grew = sign == (rounded - progress).signum() as i64;
    let s = sp_try(s, iu, truncated + iv * (rounded.as_secs() / inc.as_secs())).map_err(|e| e.to_string())?;
    Ok(NU(s, if grew { r1 } else { r0 }, grew))
}

fn bubble(n: NU, rs: RS, smallest: jiff::Unit, largest: jiff::Unit) -> Result<jiff::Span, String> {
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
        let threshold = rc_add(rs.1, end)?.1;
        let beyond = n.1 - threshold.as_duration();
        if beyond.is_zero() || beyond.signum() as i64 == sign {
            balanced = end;
        } else {
            break;
        }
    }
    Ok(balanced)
}

struct TSO(jiff::civil::Time, jiff::Span);

impl Out for TSO {
    fn out(&self) -> String {
        format!("{{\"time\":{},\"span\":{}}}", self.0.out(), self.1.out())
    }
}

struct TDO(jiff::civil::Time, jiff::SignedDuration);

impl Out for TDO {
    fn out(&self) -> String {
        format!("{{\"time\":{},\"duration\":{}}}", self.0.out(), self.1.out())
    }
}

const NANOS_DAY: i128 = 86_400_000_000_000;

fn t_nanos(t: jiff::civil::Time) -> i128 {
    ((t.hour() as i128 * 60 + t.minute() as i128) * 60 + t.second() as i128) * 1_000_000_000
        + t.subsec_nanosecond() as i128
}

fn t_of(n: i128) -> jiff::civil::Time {
    jiff::civil::Time::MIN.wrapping_add(jiff::SignedDuration::from_nanos(n as i64))
}

fn t_over(t: jiff::civil::Time, s: jiff::Span) -> Result<TSO, jiff::Error> {
    if s.get_years() != 0 || s.get_months() != 0 || s.get_weeks() != 0 || s.get_days() != 0 {
        return t.checked_add(s).map(|_| panic!("calendar units added to a time"));
    }
    let sum = sp_inv(s).as_nanos() + t_nanos(t);
    let days = jiff::Span::new().try_days(sum.div_euclid(NANOS_DAY) as i64)?;
    Ok(TSO(t_of(sum.rem_euclid(NANOS_DAY)), days))
}

fn t_over_d(t: jiff::civil::Time, d: jiff::SignedDuration) -> Result<TDO, jiff::Error> {
    let sum = d.as_nanos() + t_nanos(t);
    let days = jiff::Span::new().try_days(i64::try_from(sum.div_euclid(NANOS_DAY)).unwrap_or(i64::MAX))?;
    Ok(TDO(t_of(sum.rem_euclid(NANOS_DAY)), jiff::SignedDuration::from_secs(days.get_days() as i64 * 86400)))
}
"""


_UNIT_TEXT = {round_area.PLURAL[unit]: unit for unit in round_area.UNITS}
_UNIT_TEXT.update({unit: unit for unit in round_area.UNITS})
# jiff's context texts leading an error chain (outermost first), by the variant they map to
_PREFIXES = [
    (
        "failed to interpret datetime in UTC in order to convert it to a timestamp",
        "span_relative_datetime_to_timestamp",
    ),
    ("failed to add span to date", "datetime_add_span_date_failed"),
    ("failed to add span to time", "datetime_add_span_time_failed"),
    ("failed to add overflowing span", "datetime_add_span_overflowing_failed"),
    ("failed to add overflowing duration", "datetime_add_duration_overflowing_failed"),
    ("number of days derived from duration exceed's Jiff's datetime limits", "date_overflow_days_duration"),
    ("adding duration to time overflowed", "time_overflow_nanoseconds"),
    ("could not compute normalized relative span from civil datetime", "span_to_duration_civil_failed"),
    ("jiff-port: relative unit of zero length", "span_relative_unit_zero_length"),
]


def oracle_error(text):
    """The `[variant, payload]` of a relative arithmetic error's text, or None (oracle.error_of: before round.py's
    and span.py's, whose patterns would take a context chain's inner error)."""
    for prefix, variant in _PREFIXES:
        if text.startswith(prefix):
            return [variant, None]
    match_ = re.match(r"failed to get span between datetimes with largest unit set to '([a-z]+)'", text)
    if match_:
        return ["span_between_datetimes_failed", _UNIT_TEXT[match_.group(1)]]
    match_ = re.match(
        r"operation can only be performed with units of hours or smaller, but found non-zero '([a-z]+)'", text
    )
    if match_:
        return ["span_calendar_units_not_allowed", _UNIT_TEXT[match_.group(1)]]
    match_ = re.match(r"'([a-z]+)' not allowed as a (time|date) unit for rounding span", text)
    if match_:
        return ["unit_not_allowed_civil_" + match_.group(2), _UNIT_TEXT[match_.group(1)]]
    return None
