"""Span arithmetic of timestamps, offsets and zoned datetimes (jiff's `TimestampArithmetic`, `OffsetArithmetic`,
`ZonedArithmetic`), `TimestampDifference` (`Timestamp::until`/`since`), `OffsetRound`, `ZonedRound` and
`ZonedWith`, over the zoned area.

Timestamps and offsets take spans of time units only (calendar units are an error); a timestamp's saturating
addition of a span is fallible (the calendar units error first), an offset's isn't (they saturate too). The span
forms are `timestamp_checked_add_span`, ... (the duration forms keep the plain names, timestamp.py and offset.py).

A zoned datetime adds a span's calendar units to its civil datetime and converts it back (`compatible`), then the
time units to the timestamp; a span of time units alone is added to the timestamp. Rounding (`zoned_round`) rounds
the civil datetime and prefers the zoned datetime's offset when converting back; rounding to days rounds the
progress through the zoned day by its length (23 or 25 hours across a DST transition). `zoned_with_builder` is
jiff's `ZonedWith`: a datetime builder, an offset (the original's unless set), the disambiguation and the offset
conflict resolution.

Not reachable (so untested): `zoned_failed_span_nanoseconds` (a day's start plus at most its length always fits a
signed duration)."""

from . import civil, duration, span, time
from . import round as rounding
from .civil import DATE, TIME, builder_setter
from .offset import OFFSET
from .relative import (
    _calendar_units_check,
    _context_let,
    _all_zero,
    _largest_or,
    _rank_compare,
    _sign_of,
    _signed,
    arithmetic_functions,
    difference_functions,
    difference_result,
)
from .spec import OFFSET_TOTAL_SECONDS_MAX, Case, error, function, option, struct
from .spec import case_timestamp, case_utc
from .timestamp import TIMESTAMP, as_duration, ts_value
from .tz import CONFLICT, DISAMBIGUATION, UTC, offset_of
from .zoned import (
    APIA,
    EST,
    FIXED_MAX,
    FIXED_MIN,
    LORD_HOWE,
    NEW_YORK,
    SAO_PAULO,
    TS_MAX,
    TS_MIN,
    ZONED,
    ZONED_REF,
    _rust_zoned,
    zoned,
)

SPAN, UNIT, ROUND_BUILDER = span.SPAN, rounding.UNIT, span.ROUND_BUILDER
TIMESTAMP_DIFFERENCE = struct("timestamp_difference", ("timestamp", TIMESTAMP), ("round", ROUND_BUILDER))
OFFSET_ROUND = struct("offset_round_builder", *rounding.BUILDER_FIELDS)
ZONED_WITH = struct(
    "zoned_with_builder",
    ("original", ZONED),
    ("datetime_with", time.DATETIME_WITH),
    ("offset", option(OFFSET)),
    ("disambiguation", DISAMBIGUATION),
    ("offset_conflict", CONFLICT),
)

# adding a span to a timestamp overflowed (its seconds, or the signed duration sum)
error("timestamp_overflow_add_span")
# a timestamp difference's largest unit is days or more (the unit)
error("round_to_unit_unsupported", UNIT)
# an offset rounded to a unit other than seconds, minutes or hours (the unit)
error("round_offset_unit", UNIT)
# a rounded offset overflowed (the signed duration rounding, or the offset's range)
error("offset_round_overflow")
# jiff's zoned contexts (error/zoned.rs): adding the span's calendar units to the civil datetime, its time units to
# the timestamp, converting the civil datetime sum to a timestamp, the start of the day and its length when rounding
# to days, the rounded day's timestamp
error("zoned_add_datetime")
error("zoned_add_timestamp")
error("zoned_convert_datetime_to_timestamp")
error("zoned_failed_start_of_day")
error("zoned_failed_length_of_day")
error("zoned_failed_span_nanoseconds")


def _parameter_field(context, parameter_name):
    return lambda *fields: context.get(context.parameter(parameter_name), *fields)


def _negative(context):
    return context.less(context.get(context.parameter("span"), "sign"), context.constant(0, "i8"))


# --- timestamps ---

SUBSECOND_FIELDS = ["milliseconds", "microseconds", "nanoseconds"]


@function(
    "timestamp_checked_add_span",
    [("timestamp", TIMESTAMP), ("span", SPAN)],
    TIMESTAMP,
    fallible=True,
    calls=["span_to_invariant_duration", "timestamp_from_duration"],
)
def timestamp_checked_add_span(context):
    """jiff's `Timestamp::checked_add_span`: time units only; without subseconds (in the timestamp or the span) by
    seconds, else by the span's invariant duration (the sum's timestamp bounds error has no context)."""
    span_field, timestamp_field = _parameter_field(context, "span"), _parameter_field(context, "timestamp")
    hours_minutes_seconds = context.add(
        context.add(
            context.multiply(_signed(context, span_field, "hours"), context.constant_i64(3600)),
            context.multiply(_signed(context, span_field, "minutes"), context.constant_i64(60)),
        ),
        _signed(context, span_field, "seconds"),
    )
    whole = context.sequence(
        context.let("seconds", context.add(timestamp_field("second"), hours_minutes_seconds)),
        context.if_(
            context.not_(context.in_bounds(lambda: context.use("seconds"), "unix_epoch_seconds")),
            context.fail("timestamp_overflow_add_span"),
        ),
        context.return_(ts_value(context, context.use("seconds"), context.constant(0, "i32"))),
    )
    return context.sequence(
        _calendar_units_check(context, span_field),
        context.if_(
            context.equal(span_field("sign"), context.constant(0, "i8")),
            context.return_(context.parameter("timestamp")),
        ),
        context.if_(
            context.and_(
                context.equal(timestamp_field("nanosecond"), context.constant(0, "i32")),
                _all_zero(context, span_field, SUBSECOND_FIELDS),
            ),
            whole,
        ),
        context.let("invariant", context.call("span_to_invariant_duration", context.parameter("span"))),
        duration.signed_duration_add(
            context,
            lambda: as_duration(context, lambda: context.parameter("timestamp")),
            lambda: context.use("invariant"),
            lambda: context.fail("timestamp_overflow_add_span"),
            lambda: context.return_(context.call("timestamp_from_duration", duration.signed_duration_sum(context))),
        ),
    )


difference_functions("timestamp", TIMESTAMP, TIMESTAMP_DIFFERENCE, "trunc", "nanosecond")


@function(
    "timestamp_difference_until_with_largest_unit",
    [("difference", TIMESTAMP_DIFFERENCE), ("timestamp", TIMESTAMP)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "timestamp_duration_until", "span_from_invariant_duration"],
)
def timestamp_difference_until_with_largest_unit(context):
    """jiff's `TimestampDifference::until_with_largest_unit`: the largest unit (the smallest or seconds, whichever
    is larger, by default) below days, the span of the duration from the timestamp to the difference's."""

    def round_field(field):
        return context.get(context.parameter("difference"), "round", field)

    default = rounding.unit_max(context, lambda: round_field("smallest"), lambda: context.enum(UNIT, "second"))
    diff = context.call(
        "timestamp_duration_until",
        context.parameter("timestamp"),
        context.get(context.parameter("difference"), "timestamp"),
    )
    return context.sequence(
        context.let("largest", _largest_or(context, round_field, default)),
        context.if_(
            _rank_compare(context, context.greater_or_equal, context.use("largest"), "day"),
            context.fail("round_to_unit_unsupported", context.use("largest")),
        ),
        context.return_(context.call("span_from_invariant_duration", context.use("largest"), diff)),
    )


def _timestamp_difference_result(since):
    calls = ["timestamp_difference_until_with_largest_unit", "unit_rank", "span_round"]

    @function(
        "timestamp_" + ("since" if since else "until"),
        [("timestamp", TIMESTAMP), ("other", TIMESTAMP_DIFFERENCE)],
        SPAN,
        fallible=True,
        calls=calls + (["span_negate"] if since else []),
    )
    def gen(context):
        """jiff's `Timestamp::until`/`since`: rounded (no relative reference) when the rounding may change it."""
        helper = "timestamp_difference_until_with_largest_unit"
        return difference_result(
            context,
            "timestamp",
            since,
            False,
            helper,
            lambda context: context.call(
                "span_round", context.use("span"), context.get(context.parameter("other"), "round")
            ),
        )


_timestamp_difference_result(False)
_timestamp_difference_result(True)


# --- offsets ---


@function(
    "offset_checked_add_span",
    [("offset", OFFSET), ("span", SPAN)],
    OFFSET,
    fallible=True,
    calls=["span_to_invariant_duration", "offset_from_seconds"],
)
def offset_checked_add_span(context):
    """jiff's `Offset::checked_add_span`: time units only, the invariant duration's whole seconds within an offset's
    range, added."""
    secs = context.get(context.call("span_to_invariant_duration", context.parameter("span")), "secs")
    return context.sequence(
        _calendar_units_check(context, _parameter_field(context, "span")),
        context.let("seconds", secs),
        context.check("seconds", "offset_total_seconds"),
        context.return_(
            context.call(
                "offset_from_seconds",
                context.add(
                    context.wrap(context.use("seconds"), "i32"), context.get(context.parameter("offset"), "seconds")
                ),
            )
        ),
    )


def _span_forms(name, type_, calendar_first):
    """`<name>_checked_sub_span`, `_saturating_add_span` and `_saturating_sub_span` over `<name>_checked_add_span` (the
    parameter `<name>` of the type `type_`): `MIN` or `MAX` (by the span's sign) when the addition fails; with
    `calendar_first` (a timestamp's), calendar units are an error instead (the saturating forms are fallible)."""
    add_name, saturating_add_name = name + "_checked_add_span", name + "_saturating_add_span"

    @function(
        name + "_checked_sub_span",
        [(name, type_), ("span", SPAN)],
        type_,
        fallible=True,
        calls=["span_negate", add_name],
    )
    def checked_sub(context):
        return context.return_(
            context.call(add_name, context.parameter(name), context.call("span_negate", context.parameter("span")))
        )

    @function(
        saturating_add_name,
        [(name, type_), ("span", SPAN)],
        type_,
        fallible=calendar_first,
        calls=[add_name, name + "_min", name + "_max"],
    )
    def saturating_add(context):
        added = rounding.call_result(context, add_name, context.parameter(name), context.parameter("span"))
        extreme = context.if_(_negative(context), context.call(name + "_min"), context.call(name + "_max"))
        out = context.match(
            added, [("ok", context.return_(context.use("sum"))), ("err", context.return_(extreme))], bind="sum"
        )
        return (
            context.sequence(_calendar_units_check(context, _parameter_field(context, "span")), out)
            if calendar_first
            else out
        )

    @function(
        name + "_saturating_sub_span",
        [(name, type_), ("span", SPAN)],
        type_,
        fallible=calendar_first,
        calls=["span_negate", saturating_add_name],
    )
    def saturating_sub(context):
        return context.return_(
            context.call(
                saturating_add_name, context.parameter(name), context.call("span_negate", context.parameter("span"))
            )
        )


_span_forms("timestamp", TIMESTAMP, True)
_span_forms("offset", OFFSET, False)


@function("offset_until", [("offset", OFFSET), ("other", OFFSET)], SPAN)
def offset_until(context):
    """jiff's `Offset::until`: a span of the seconds from the offset to the other (`Span::new().seconds(..)`)."""

    def diff():
        return context.use("difference")

    fields = {field: context.constant(0, primitive) for field, primitive, _ in span.FIELDS}
    fields["seconds"] = context.if_(context.less(diff(), context.constant_i64(0)), context.negate(diff()), diff())

    def seconds(name):
        return context.wrap(context.get(context.parameter(name), "seconds"), "i64")

    return context.sequence(
        context.let("difference", context.subtract(seconds("other"), seconds("offset"))),
        context.return_(context.new(SPAN, sign=_sign_of(context, diff, "i64"), **fields)),
    )


@function("offset_since", [("offset", OFFSET), ("other", OFFSET)], SPAN, calls=["offset_until", "span_negate"])
def offset_since(context):
    return context.return_(
        context.call(
            "span_negate", context.call("offset_until", context.parameter("offset"), context.parameter("other"))
        )
    )


@function("offset_round_new", [], OFFSET_ROUND)
def offset_round_new(context):
    """jiff's `OffsetRound::new()`: rounding to the second, `HalfExpand`, an increment of 1."""
    return context.return_(
        context.new(
            OFFSET_ROUND,
            smallest=context.enum(UNIT, "second"),
            mode=context.enum(rounding.ROUND_MODE, "half_expand"),
            increment=context.constant_i64(1),
        )
    )


rounding.builder_setters("offset_round", OFFSET_ROUND)


@function(
    "round_increment_for_offset", rounding.INCREMENT_PARAMS, rounding.INCREMENT, fallible=True, calls=["unit_rank"]
)
def round_increment_for_offset(context):
    """jiff's `Increment::for_offset`: seconds, minutes or hours, any increment within range."""
    outside = context.or_(
        _rank_compare(context, context.less, context.parameter("unit"), "second"),
        _rank_compare(context, context.greater, context.parameter("unit"), "hour"),
    )
    return context.sequence(
        context.if_(outside, context.fail("round_offset_unit", context.parameter("unit"))),
        rounding._increment_checked(context, "offset"),
        rounding._increment_ok(context),
    )


@function(
    "offset_round",
    [("offset", OFFSET), ("options", OFFSET_ROUND)],
    OFFSET,
    fallible=True,
    calls=[
        "round_increment_for_offset",
        "round_increment_round",
        "offset_to_signed_duration",
        "offset_try_from_signed_duration",
    ],
)
def offset_round(context):
    """jiff's `OffsetRound::round`: the offset's duration rounded, as an offset (either failing is an overflow)."""

    def option_field(field):
        return context.get(context.parameter("options"), field)

    signed_duration = context.call("offset_to_signed_duration", context.parameter("offset"))
    rounded = rounding.call_result(
        context, "round_increment_round", context.use("increment"), option_field("mode"), signed_duration
    )
    out = rounding.call_result(context, "offset_try_from_signed_duration", context.use("rounded"))
    return context.sequence(
        context.let(
            "increment", context.call("round_increment_for_offset", option_field("smallest"), option_field("increment"))
        ),
        _context_let(context, "rounded", rounded, "offset_round_overflow"),
        _context_let(context, "rounded_offset", out, "offset_round_overflow"),
        context.return_(context.use("rounded_offset")),
    )


# --- zoned datetimes ---


def _zoned_field(context, *fields):
    return context.get(context.parameter("zoned"), *fields)


def _in_zone(context, timestamp):
    """The zoned datetime of the timestamp `timestamp` in the (borrowed) parameter's time zone, cloned
    (`Timestamp::to_zoned`)."""
    return context.call("zoned_new", timestamp, context.call("time_zone_clone", _zoned_field(context, "time_zone")))


@function(
    "zoned_checked_add",
    [("zoned", ZONED_REF), ("span", SPAN)],
    ZONED,
    fallible=True,
    calls=[
        "span_without_lower",
        "span_only_lower",
        "timestamp_checked_add_span",
        "datetime_checked_add",
        "time_zone_to_timestamp",
        "zoned_new",
        "time_zone_clone",
    ],
)
def zoned_checked_add(context):
    """jiff's `Zoned::checked_add_span`: time units alone to the timestamp; else the calendar units to the civil
    datetime, back to a timestamp (`compatible`), then the time units to it."""

    def day():
        return context.enum(UNIT, "day")

    def add_ts(ts, span):
        return rounding.call_result(context, "timestamp_checked_add_span", ts, span)

    time_only = context.sequence(
        _context_let(
            context, "ts", add_ts(_zoned_field(context, "timestamp"), context.parameter("span")), "zoned_add_timestamp"
        ),
        context.return_(_in_zone(context, context.use("ts"))),
    )
    datetime = rounding.call_result(
        context, "datetime_checked_add", _zoned_field(context, "datetime"), context.use("calendar")
    )
    converted = rounding.call_result(
        context, "time_zone_to_timestamp", _zoned_field(context, "time_zone"), context.use("datetime")
    )
    return context.sequence(
        context.let("calendar", context.call("span_without_lower", context.parameter("span"), day())),
        context.if_(context.equal(context.get(context.use("calendar"), "sign"), context.constant(0, "i8")), time_only),
        _context_let(context, "datetime", datetime, "zoned_add_datetime"),
        _context_let(context, "start", converted, "zoned_convert_datetime_to_timestamp"),
        _context_let(
            context,
            "end",
            add_ts(context.use("start"), context.call("span_only_lower", context.parameter("span"), day())),
            "zoned_add_timestamp",
        ),
        context.return_(_in_zone(context, context.use("end"))),
    )


@function(
    "zoned_checked_add_duration",
    [("zoned", ZONED_REF), ("duration", duration.SIGNED_DURATION)],
    ZONED,
    fallible=True,
    calls=["timestamp_checked_add", "zoned_new", "time_zone_clone"],
)
def zoned_checked_add_duration(context):
    """jiff's `Zoned::checked_add_duration`: the timestamp's (no context)."""
    return context.sequence(
        context.let(
            "ts",
            context.call("timestamp_checked_add", _zoned_field(context, "timestamp"), context.parameter("duration")),
        ),
        context.return_(_in_zone(context, context.use("ts"))),
    )


def _saturated(name):
    return ([name, "zoned_new", "time_zone_clone"], lambda context: _in_zone(context, context.call(name)))


arithmetic_functions("zoned", ZONED, "zoned", ZONED_REF, _saturated("timestamp_min"), _saturated("timestamp_max"))


# --- rounding ---

rounding._builder("zoned")


def _same_timestamp(context, left, right):
    return context.and_(
        context.equal(context.get(left(), "timestamp", "second"), context.get(right(), "timestamp", "second")),
        context.equal(context.get(left(), "timestamp", "nanosecond"), context.get(right(), "timestamp", "nanosecond")),
    )


def _round_days(context, option_field):
    """jiff's `ZonedRound::round_days`: the progress through the zoned day rounded by the day's length."""
    start, end = (lambda: context.use("start")), (lambda: context.use("end"))

    def until(left, right):
        return context.call("timestamp_duration_until", context.get(left, "timestamp"), context.get(right, "timestamp"))

    def done():
        return context.sequence(
            context.let("ts", context.call("timestamp_from_duration", duration.signed_duration_sum(context))),
            context.return_(_in_zone(context, context.use("ts"))),
        )

    return context.sequence(
        context.let(
            "increment",
            context.call("round_increment_for_datetime", context.enum(UNIT, "day"), option_field("increment")),
        ),
        _context_let(
            context,
            "start",
            rounding.call_result(context, "zoned_start_of_day", context.parameter("zoned")),
            "zoned_failed_start_of_day",
        ),
        _context_let(
            context, "end", rounding.call_result(context, "zoned_tomorrow", start()), "zoned_failed_length_of_day"
        ),
        context.if_(_same_timestamp(context, start, end), context.fail("zoned_failed_length_of_day")),
        context.let("day_length", until(start(), end())),
        context.let("progress", until(start(), context.parameter("zoned"))),
        context.let(
            "rounded",
            context.call(
                "round_mode_round_by_duration", option_field("mode"), context.use("progress"), context.use("day_length")
            ),
        ),
        duration.signed_duration_add(
            context,
            lambda: as_duration(context, lambda: context.get(start(), "timestamp")),
            lambda: context.use("rounded"),
            lambda: context.fail("zoned_failed_span_nanoseconds"),
            done,
        ),
    )


@function(
    "zoned_round",
    [("zoned", ZONED_REF), ("options", rounding.builder_name("zoned"))],
    ZONED,
    fallible=True,
    calls=[
        "unit_rank",
        "round_increment_for_datetime",
        "zoned_start_of_day",
        "zoned_tomorrow",
        "timestamp_duration_until",
        "round_mode_round_by_duration",
        "timestamp_from_duration",
        "datetime_round",
        "offset_conflict_resolve",
        "ambiguous_timestamp_compatible",
        "zoned_new",
        "time_zone_clone",
    ],
)
def zoned_round(context):
    """jiff's `ZonedRound::round`: to days by the zoned day (`_round_days`), else the civil datetime rounded and
    converted back preferring the zoned datetime's offset (`OffsetConflict::PreferOffset`, then `compatible`)."""

    def option_field(field):
        return context.get(context.parameter("options"), field)

    options = context.new(
        rounding.builder_name("datetime"),
        smallest=option_field("smallest"),
        mode=option_field("mode"),
        increment=option_field("increment"),
    )
    prefer = context.enum(CONFLICT, "prefer_offset")
    resolved = context.call(
        "offset_conflict_resolve",
        prefer,
        context.use("rounded_datetime"),
        _zoned_field(context, "offset"),
        _zoned_field(context, "time_zone"),
    )
    return context.sequence(
        context.if_(
            _rank_compare(context, context.equal, option_field("smallest"), "day"), _round_days(context, option_field)
        ),
        context.let("rounded_datetime", context.call("datetime_round", _zoned_field(context, "datetime"), options)),
        context.let("ambiguous", resolved),
        context.let("ts", context.call("ambiguous_timestamp_compatible", context.use("ambiguous"))),
        context.return_(_in_zone(context, context.use("ts"))),
    )


# --- the builder (`Zoned::with`) ---


@function("zoned_with", [("zoned", ZONED_REF)], ZONED_WITH, calls=["datetime_with", "zoned_clone"])
def zoned_with(context):
    """jiff's `Zoned::with`: the original cloned, the civil datetime's builder, the offset unset, `Compatible`,
    `PreferOffset`."""
    return context.return_(
        context.new(
            ZONED_WITH,
            original=context.call("zoned_clone", context.parameter("zoned")),
            datetime_with=context.call("datetime_with", _zoned_field(context, "datetime")),
            offset=context.none(option(OFFSET)),
            disambiguation=context.enum(DISAMBIGUATION, "compatible"),
            offset_conflict=context.enum(CONFLICT, "prefer_offset"),
        )
    )


def _zoned_with_datetime(name, parameters):
    """`zoned_with_<name>`: the builder with its datetime builder's `datetime_with_<name>` of the parameters."""
    callee = "datetime_with_" + name

    def made(context):
        return context.call(
            callee,
            context.get(context.parameter("builder"), "datetime_with"),
            *[context.parameter(name) for name, _ in parameters],
        )

    builder_setter("zoned_with_" + name, ZONED_WITH, parameters, {"datetime_with": made}, calls=[callee])


_zoned_with_datetime("date", [("date", DATE)])
_zoned_with_datetime("time", [("time", TIME)])
for _name, _params, _ in civil.DATE_WITH_SETTERS:
    _zoned_with_datetime(_name, _params)
for _field, _type in time.TIME_WITH_FIELDS:
    _zoned_with_datetime(_field, [(_field, _type)])
builder_setter(
    "zoned_with_offset",
    ZONED_WITH,
    [("offset", OFFSET)],
    {"offset": lambda context: context.some(option(OFFSET), context.parameter("offset"))},
)
builder_setter(
    "zoned_with_offset_conflict",
    ZONED_WITH,
    [("strategy", CONFLICT)],
    {"offset_conflict": lambda context: context.parameter("strategy")},
)
builder_setter(
    "zoned_with_disambiguation",
    ZONED_WITH,
    [("strategy", DISAMBIGUATION)],
    {"disambiguation": lambda context: context.parameter("strategy")},
)


@function(
    "zoned_with_build",
    [("builder", ZONED_WITH)],
    ZONED,
    fallible=True,
    calls=["datetime_with_build", "offset_conflict_resolve", "ambiguous_timestamp_disambiguate", "zoned_new"],
)
def zoned_with_build(context):
    """jiff's `ZonedWith::build`: the built datetime and the offset (the original's unless set) resolved by the
    offset conflict strategy in the original's time zone, then disambiguated."""
    builder_field = _parameter_field(context, "builder")
    offset = context.match(
        builder_field("offset"),
        [("some", context.use("builder_offset")), ("none", builder_field("original", "offset"))],
        bind="builder_offset",
    )

    def tz():
        return builder_field("original", "time_zone")

    return context.sequence(
        context.let("datetime", context.call("datetime_with_build", builder_field("datetime_with"))),
        context.let("offset", offset),
        context.let(
            "ambiguous",
            context.call(
                "offset_conflict_resolve",
                builder_field("offset_conflict"),
                context.use("datetime"),
                context.use("offset"),
                tz(),
            ),
        ),
        context.let(
            "ts",
            context.call("ambiguous_timestamp_disambiguate", context.use("ambiguous"), builder_field("disambiguation")),
        ),
        context.return_(context.call("zoned_new", context.use("ts"), tz())),
    )


# --- tests: cases (zoned datetimes as zoned.py makes them; the oracle checks each) ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


OFFSET_SECONDS_MAX = OFFSET_TOTAL_SECONDS_MAX
span_of = span.span
ZERO = span.ZERO
MAXIMAL_TIME = span_of(
    **{field: span._max(field) for field in ["hours", "minutes", "seconds", "milliseconds", "microseconds"]}
)
MAXIMAL_TIME_NEG = span_of(**{field: -span._max(field) for field in ["hours", "minutes", "seconds", "nanoseconds"]})

# timestamps: by seconds or by the invariant duration, calendar units, the bounds
_TS = [
    case_timestamp(0),
    case_timestamp(1_700_000_000, 5),
    case_timestamp(-1, -1),
    TS_MAX,
    TS_MIN,
    case_timestamp(TS_MAX["second"]),
    case_timestamp(TS_MIN["second"] + 1),
]
_TS_SPANS = [
    ZERO,
    span_of(hours=1),
    span_of(hours=-25, minutes=-30, seconds=-1),
    span_of(seconds=1, milliseconds=1500),
    span_of(nanoseconds=1),
    span_of(nanoseconds=-1),
    span_of(seconds=1),
    span_of(seconds=-1),
    span_of(days=1),
    span_of(weeks=-1),
    span_of(months=1, hours=1),
    span_of(years=1),
    MAXIMAL_TIME,
    MAXIMAL_TIME_NEG,
]
for _timestamp in _TS:
    for _span in _TS_SPANS:
        case("timestamp_checked_add_span", _timestamp, _span)
for _timestamp in _TS[:2] + _TS[3:5]:
    for _span in _TS_SPANS[1:6] + _TS_SPANS[8:]:
        case("timestamp_checked_sub_span", _timestamp, _span)
        case("timestamp_saturating_add_span", _timestamp, _span)
        case("timestamp_saturating_sub_span", _timestamp, _span)

span_round_of = span.builder


def timestamp_difference_of(timestamp, largest=None, smallest="nanosecond", mode="trunc", increment=1):
    return {"timestamp": timestamp, "round": span_round_of(largest, smallest, mode, increment)}


case("timestamp_difference_new", _TS[1])
_BASE = timestamp_difference_of(_TS[1])
case("timestamp_difference_smallest", _BASE, "minute")
case("timestamp_difference_largest", _BASE, "hour")
case("timestamp_difference_mode", _BASE, "half_even")
case("timestamp_difference_increment", _BASE, 5)
_TIMESTAMP_FIRST, _TIMESTAMP_SECOND = case_timestamp(case_utc(2024, 3, 10, 6, 59, 30), 250_000_000), case_timestamp(
    case_utc(2024, 3, 11, 9, 1, 2), 999
)
for _difference, _timestamp in [
    (timestamp_difference_of(_TIMESTAMP_SECOND), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_FIRST), _TIMESTAMP_SECOND),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "hour"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "nanosecond"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(TS_MAX, "nanosecond"), TS_MIN),
    (timestamp_difference_of(TS_MAX, "microsecond"), TS_MIN),
    (timestamp_difference_of(TS_MAX), TS_MIN),
    (timestamp_difference_of(TS_MIN, "hour"), TS_MAX),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "day"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, None, "week"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, None, "day"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_FIRST), _TIMESTAMP_FIRST),
]:
    case("timestamp_difference_until_with_largest_unit", _difference, _timestamp)
for _difference, _timestamp in [
    (timestamp_difference_of(_TIMESTAMP_SECOND), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "hour", "minute", "half_expand"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_FIRST, None, "second", "ceil", 15), _TIMESTAMP_SECOND),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "minute", "hour"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, None, "hour", "half_even", 5), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "hour", "minute", "trunc", 7), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "day"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, None, "day"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(_TIMESTAMP_SECOND, "hour", "day"), _TIMESTAMP_FIRST),
    (timestamp_difference_of(TS_MAX, "nanosecond", "nanosecond", "trunc", 2), TS_MIN),
]:
    case("timestamp_until", _timestamp, _difference)
    case("timestamp_since", _timestamp, _difference)

# offsets
_OFFSETS = [
    offset_of(0),
    offset_of(-18000),
    offset_of(OFFSET_SECONDS_MAX),
    offset_of(-OFFSET_SECONDS_MAX),
    offset_of(19800),
]
_OFFSET_SPANS = [
    ZERO,
    span_of(hours=1),
    span_of(seconds=-1),
    span_of(milliseconds=-1500),
    span_of(nanoseconds=999_999_999),
    span_of(hours=26),
    span_of(hours=-25, minutes=-59, seconds=-59),
    span_of(days=1),
    span_of(weeks=-1),
    span_of(years=1, seconds=1),
]
for _offset in _OFFSETS[:4]:
    for _span in _OFFSET_SPANS:
        case("offset_checked_add_span", _offset, _span)
for _offset in _OFFSETS[1:4]:
    for _span in _OFFSET_SPANS[1:3] + _OFFSET_SPANS[5:]:
        for _name in ["checked_sub_span", "saturating_add_span", "saturating_sub_span"]:
            case("offset_" + _name, _offset, _span)
for _first, _builder in [
    (_OFFSETS[1], _OFFSETS[4]),
    (_OFFSETS[2], _OFFSETS[3]),
    (_OFFSETS[3], _OFFSETS[2]),
    (offset_of(5), offset_of(5)),
]:
    case("offset_until", _first, _builder)
    case("offset_since", _first, _builder)

round_of = rounding.builder
case("offset_round_new")
case("offset_round_smallest", round_of("second"), "hour")
case("offset_round_mode", round_of("second"), "trunc")
case("offset_round_increment", round_of("second"), 15)
for _unit in rounding.UNITS:
    case("round_increment_for_offset", _unit, 1)
for _unit, _value in [
    ("second", 0),
    ("minute", 1_000_000_000),
    ("hour", 1_000_000_001),
    ("second", -1),
    ("minute", 45),
]:
    case("round_increment_for_offset", _unit, _value)
for _offset in [
    offset_of(0),
    offset_of(19800),
    offset_of(-(5 * 3600 + 45 * 60 + 30)),
    offset_of(OFFSET_SECONDS_MAX),
    offset_of(-OFFSET_SECONDS_MAX),
    offset_of(3600 + 29 * 60 + 59),
]:
    for _builder in [
        round_of("second"),
        round_of("minute"),
        round_of("hour"),
        round_of("hour", "trunc"),
        round_of("minute", "half_even", 15),
        round_of("minute", "ceil", 45),
    ]:
        case("offset_round", _offset, _builder)
for _offset, _builder in [
    (offset_of(19800), round_of("day")),
    (offset_of(19800), round_of("millisecond")),
    (offset_of(19800), round_of("second", "half_expand", 0)),
    (offset_of(19800), round_of("hour", "half_expand", 1_000_000_001)),
    (offset_of(19800), round_of("hour", "ceil", 1_000_000_000)),
    (offset_of(-19800), round_of("hour", "floor", 1_000_000_000)),
    (offset_of(19800), round_of("hour", "trunc", 1_000_000_000)),
]:
    case("offset_round", _offset, _builder)

# zoned datetimes: across gaps and folds (both edges), 23/25-hour days, Apia's skipped day, Lord Howe's half hour,
# the extremes and every error
_NEW_YORK_FIXED = [
    zoned(case_timestamp(case_utc(2024, 3, 9, 7, 30)), NEW_YORK),  # 2024-03-09 02:30 EST: + 1 day lands in the gap
    zoned(case_timestamp(case_utc(2024, 3, 10, 6, 30)), NEW_YORK),  # 01:30 EST, the hour before the gap
    zoned(case_timestamp(case_utc(2024, 3, 10, 6, 59, 59), 999_999_999), NEW_YORK),  # the last instant before the gap
    zoned(case_timestamp(case_utc(2024, 3, 10, 5)), NEW_YORK),  # midnight of the 23-hour day
    zoned(case_timestamp(case_utc(2024, 11, 2, 5, 30)), NEW_YORK),  # 2024-11-02 01:30 EDT: + 1 day lands in the fold
    zoned(case_timestamp(case_utc(2024, 11, 3, 5, 30)), NEW_YORK),  # 01:30 EDT, the fold's first
    zoned(case_timestamp(case_utc(2024, 11, 3, 6, 30)), NEW_YORK),  # 01:30 EST, the fold's second
    zoned(case_timestamp(case_utc(2024, 11, 3, 4)), NEW_YORK),  # midnight of the 25-hour day
    zoned(case_timestamp(case_utc(2024, 1, 31, 17)), NEW_YORK),
]
_APIA = zoned(case_timestamp(case_utc(2011, 12, 29, 22)), APIA)  # 2011-12-29 12:00 -10: the next day is skipped
_LORD_HOWE_ZONEDS = [
    zoned(
        case_timestamp(case_utc(2024, 4, 5, 14, 45)), LORD_HOWE
    ),  # 2024-04-06 01:45 +11: + 1 day lands in the half-hour fold
    zoned(
        case_timestamp(case_utc(2024, 10, 4, 15, 15)), LORD_HOWE
    ),  # 2024-10-05 02:15 +10:30: + 1 day lands in the gap
    zoned(case_timestamp(case_utc(2024, 4, 6, 14, 45)), LORD_HOWE),  # 01:45 +11, the fold's first
]
_EST = zoned(case_timestamp(case_utc(2024, 3, 9, 7, 30)), EST)
_SAO_PAULO_ZONED = zoned(case_timestamp(case_utc(2018, 11, 3, 14)), SAO_PAULO)  # 2018-11-04 has no midnight
_EDGE = [
    zoned(TS_MAX, UTC),
    zoned(TS_MIN, UTC),
    zoned(TS_MAX, FIXED_MAX),
    zoned(TS_MIN, FIXED_MIN),
    zoned(TS_MAX, FIXED_MIN),
    zoned(TS_MIN, FIXED_MAX),
    zoned(case_timestamp(case_utc(9999, 12, 30, 21)), UTC),
]
_ZONED_SPANS = [
    span_of(days=1),
    span_of(hours=1),
    span_of(days=-1),
    span_of(hours=-24),
    span_of(days=1, hours=1),
    span_of(months=1),
    span_of(years=-1, minutes=-30),
    span_of(weeks=1),
    span_of(minutes=30, nanoseconds=1),
    ZERO,
]
for _zoned_datetime in _NEW_YORK_FIXED + [_APIA] + _LORD_HOWE_ZONEDS + [_EST]:
    for _span in _ZONED_SPANS[:5] + ([_ZONED_SPANS[5]] if _zoned_datetime is _NEW_YORK_FIXED[8] else []):
        case("zoned_checked_add", _zoned_datetime, _span)
for _zoned_datetime, _span in [
    (_NEW_YORK_FIXED[8], span_of(years=1, months=1, days=2, hours=3, nanoseconds=7)),
    (_NEW_YORK_FIXED[0], _ZONED_SPANS[6]),
    (_NEW_YORK_FIXED[0], _ZONED_SPANS[7]),
    (_NEW_YORK_FIXED[0], _ZONED_SPANS[8]),
    (_NEW_YORK_FIXED[0], ZERO),
    (_LORD_HOWE_ZONEDS[2], span_of(minutes=30)),
    (_LORD_HOWE_ZONEDS[2], span_of(minutes=-30)),
    (_SAO_PAULO_ZONED, span_of(days=1)),
    (_EDGE[0], span_of(nanoseconds=1)),
    (_EDGE[1], span_of(nanoseconds=-1)),
    (_EDGE[2], span_of(days=1)),
    (_EDGE[4], span_of(days=1)),
    (_EDGE[5], span_of(days=-1)),
    (_EDGE[6], span_of(days=1, hours=2)),
    (_EDGE[6], span_of(days=1)),
    (_EDGE[3], MAXIMAL_TIME_NEG),
    (_EDGE[3], span_of(years=19998)),
]:
    case("zoned_checked_add", _zoned_datetime, _span)
_ZONED_SIGNED_DURATIONS = [
    duration.signed_duration_argument(86400),
    duration.signed_duration_argument(-3600, -1),
    duration.signed_duration_argument(1800),
    duration.SIGNED_DURATION_MAX,
    duration.SIGNED_DURATION_MIN,
]
for _zoned_datetime in [_NEW_YORK_FIXED[1], _NEW_YORK_FIXED[5], _LORD_HOWE_ZONEDS[2], _EDGE[0], _EDGE[1]]:
    for _signed_duration in _ZONED_SIGNED_DURATIONS:
        case("zoned_checked_add_duration", _zoned_datetime, _signed_duration)
for _zoned_datetime in [_NEW_YORK_FIXED[1], _NEW_YORK_FIXED[5], _EDGE[0], _EDGE[1]]:
    for _span in [span_of(days=1), span_of(hours=-1), span_of(days=-1, hours=-1), span_of(years=19998)]:
        case("zoned_checked_sub", _zoned_datetime, _span)
        case("zoned_saturating_add", _zoned_datetime, _span)
        case("zoned_saturating_sub", _zoned_datetime, _span)
    for _signed_duration in _ZONED_SIGNED_DURATIONS:
        case("zoned_checked_sub_duration", _zoned_datetime, _signed_duration)
        case("zoned_saturating_add_duration", _zoned_datetime, _signed_duration)
        case("zoned_saturating_sub_duration", _zoned_datetime, _signed_duration)

# rounding
case("zoned_round_new")
case("zoned_round_smallest", round_of(), "hour")
case("zoned_round_mode", round_of(), "trunc")
case("zoned_round_increment", round_of(), 15)
_ROUND_ZONED = [
    zoned(case_timestamp(case_utc(2024, 3, 10, 6, 30)), NEW_YORK),  # 01:30 EST, half an hour before the gap
    zoned(case_timestamp(case_utc(2024, 3, 10, 6, 45)), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 11, 3, 5, 40)), NEW_YORK),  # 01:40 EDT
    zoned(case_timestamp(case_utc(2024, 11, 3, 6, 40)), NEW_YORK),  # 01:40 EST
    zoned(case_timestamp(case_utc(2024, 3, 10, 16)), NEW_YORK),  # 12:00 EDT on the 23-hour day: 11 of 23 hours
    zoned(case_timestamp(case_utc(2024, 3, 10, 16, 30)), NEW_YORK),  # 11.5 of 23 hours
    zoned(case_timestamp(case_utc(2024, 11, 3, 16, 30)), NEW_YORK),  # 11:30 EST on the 25-hour day: 12.5 of 25 hours
    zoned(case_timestamp(case_utc(2024, 11, 3, 16, 29)), NEW_YORK),
    zoned(case_timestamp(case_utc(2011, 12, 29, 22)), APIA),
    zoned(case_timestamp(case_utc(2011, 12, 31, 10)), APIA),
    zoned(case_timestamp(case_utc(2024, 4, 6, 14, 50)), LORD_HOWE),  # 01:50 +11 (the fold's first)
    zoned(case_timestamp(case_utc(2024, 4, 6, 15, 20)), LORD_HOWE),  # 01:50 +10:30 (the fold's second)
    zoned(case_timestamp(case_utc(2024, 4, 6, 1)), LORD_HOWE),  # noon of the 24.5-hour day
    zoned(case_timestamp(case_utc(2018, 11, 4, 14)), SAO_PAULO),  # noon of the day starting at 01:00
    _EST,
]
for _zoned_datetime in _ROUND_ZONED:
    for _builder in [round_of("hour"), round_of("minute", "trunc", 30), round_of("day"), round_of("day", "trunc")]:
        case("zoned_round", _zoned_datetime, _builder)
for _zoned_datetime, _builder in [
    (_ROUND_ZONED[0], round_of("day", "half_expand", 2)),
    (_ROUND_ZONED[0], round_of("hour", "half_expand", 5)),
    (_ROUND_ZONED[0], round_of("month")),
    (_ROUND_ZONED[0], round_of("nanosecond")),
    (_ROUND_ZONED[2], round_of("second", "expand", 30)),
    (_ROUND_ZONED[4], round_of("day", "ceil")),
    (_ROUND_ZONED[4], round_of("day", "floor")),
    (_EDGE[0], round_of("day")),
    (_EDGE[0], round_of("hour")),
    (_EDGE[2], round_of("day")),
    (_EDGE[2], round_of("hour")),
    (_EDGE[2], round_of("minute", "trunc")),
    (_EDGE[3], round_of("day")),
    (_EDGE[3], round_of("hour", "floor")),
    (_EDGE[5], round_of("day")),
    (_EDGE[1], round_of("day", "floor")),
    (_EDGE[1], round_of("hour", "floor")),
]:
    case("zoned_round", _zoned_datetime, _builder)


# the builder
def zoned_with_value(
    zoned_value, date_set=None, time_set=None, offset=None, disambiguation="compatible", conflict=None
):
    """A `zoned_with_builder` of the zoned datetime `zoned_value`: its datetime builder with the setters applied,
    the offset (seconds) if set, the strategies."""
    datetime = zoned_value["datetime"]
    return {
        "original": zoned_value,
        "datetime_with": time.datetime_with_value(datetime["date"], datetime["time"], date_set, time_set),
        "offset": {"none": None} if offset is None else {"some": offset_of(offset)},
        "disambiguation": disambiguation,
        "offset_conflict": conflict or "prefer_offset",
    }


_ZONED_WITH_ZONEDS = [_NEW_YORK_FIXED[1], _NEW_YORK_FIXED[5], _EST, zoned(TS_MAX, FIXED_MAX)]
for _zoned_datetime in _ZONED_WITH_ZONEDS[:3]:
    case("zoned_with", _zoned_datetime)
_ZONED_WITH_BASE = zoned_with_value(_NEW_YORK_FIXED[1])
case("zoned_with_date", _ZONED_WITH_BASE, civil.date(2024, 11, 3))
case("zoned_with_time", _ZONED_WITH_BASE, time.time(2, 30, 0, 0))
for _name, _params, _ in civil.DATE_WITH_SETTERS:
    case("zoned_with_" + _name, _ZONED_WITH_BASE, *[{"era": "bce"}.get(name, 7) for name, _ in _params])
for _field, _ in time.TIME_WITH_FIELDS:
    case("zoned_with_" + _field, _ZONED_WITH_BASE, 7)
case("zoned_with_offset", _ZONED_WITH_BASE, offset_of(-14400))
case("zoned_with_offset_conflict", _ZONED_WITH_BASE, "reject")
case("zoned_with_disambiguation", _ZONED_WITH_BASE, "later")
case(
    "zoned_with_hour", zoned_with_value(_NEW_YORK_FIXED[1], {"year": 2023}, {"hour": 3}, -14400, "reject", "reject"), 4
)
_FOLD_EDT, _FOLD_EST = _NEW_YORK_FIXED[5], _NEW_YORK_FIXED[6]
for _zoned_with in [
    zoned_with_value(_NEW_YORK_FIXED[1]),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 2}),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 2}, None, "earlier"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 2}, None, "later"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 2}, None, "reject"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 3}),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 3}, None, "compatible", "reject"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 3}, None, "compatible", "always_offset"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 3}, None, "compatible", "always_time_zone"),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 3}, -14400, "compatible", "reject"),
    zoned_with_value(_FOLD_EDT, None, {"minute": 45}),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, None, "compatible", "always_time_zone"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, None, "earlier", "always_time_zone"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, None, "reject", "always_time_zone"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, None, "reject", "reject"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, -3600, "compatible", "reject"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, -3600, "compatible", "prefer_offset"),
    zoned_with_value(_FOLD_EST, None, {"minute": 45}, -3600, "compatible", "always_offset"),
    zoned_with_value(_FOLD_EST, {"month": 7}),
    zoned_with_value(_NEW_YORK_FIXED[1], {"month": 2, "day": 30}),
    zoned_with_value(_NEW_YORK_FIXED[1], None, {"hour": 24}),
    zoned_with_value(_APIA, {"day": 30}),
    zoned_with_value(_APIA, {"day": 30}, None, None, "later"),
    zoned_with_value(_LORD_HOWE_ZONEDS[2], None, {"minute": 59}),
    zoned_with_value(_LORD_HOWE_ZONEDS[1], {"day": 6}),
    zoned_with_value(_EST, {"day": 10}, {"hour": 2}),
    zoned_with_value(_ZONED_WITH_ZONEDS[3], {"day": 30}),
    zoned_with_value(_ZONED_WITH_ZONEDS[3], None, {"hour": 0}, -OFFSET_SECONDS_MAX, "compatible", "always_offset"),
    zoned_with_value(zoned(TS_MIN, FIXED_MIN), None, None, OFFSET_SECONDS_MAX, "compatible", "always_offset"),
]:
    case("zoned_with_build", _zoned_with)


# --- the oracle (oracle.py) ---

_RUST_TS = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()"


def _rust_timestamp_difference(difference):
    builder = difference["round"]
    largest = builder["largest"].get("some")
    setters = "" if largest is None else ".largest(jiff::Unit::{})".format(rounding.RUST_UNITS[largest])
    made = rounding.rust_builder("jiff::TimestampDifference", builder, setters)
    return made.replace("::new()", "::new(" + _RUST_TS.format(**difference["timestamp"]) + ")", 1)


_RUST_DISAMBIGUATION = {"compatible": "Compatible", "earlier": "Earlier", "later": "Later", "reject": "Reject"}
_RUST_OFFSET_CONFLICT = {
    "always_offset": "AlwaysOffset",
    "always_time_zone": "AlwaysTimeZone",
    "prefer_offset": "PreferOffset",
    "reject": "Reject",
}


def _rust_zoned_with(zoned_with):
    """`zw_of(zoned, |w| w<setters>)`: the original's builder with the date or time replaced when the datetime
    builder's originals differ from the zoned datetime's, then the setters."""
    datetime_with, datetime = zoned_with["datetime_with"], zoned_with["original"]["datetime"]
    setters = ""
    if datetime_with["date_with"]["original"] != datetime["date"]:
        setters += ".date({})".format(civil.jiff_date(datetime_with["date_with"]["original"]))
    if datetime_with["time_with"]["original"] != datetime["time"]:
        setters += ".time({})".format(time._jiff_time(datetime_with["time_with"]["original"]))
    setters += civil.date_with_setters(datetime_with["date_with"]) + time._time_with_setters(datetime_with["time_with"])
    if "some" in zoned_with["offset"]:
        setters += ".offset(jiff::tz::Offset::from_seconds({}).unwrap())".format(
            zoned_with["offset"]["some"]["seconds"]
        )
    setters += ".disambiguation(jiff::tz::Disambiguation::{})".format(
        _RUST_DISAMBIGUATION[zoned_with["disambiguation"]]
    )
    setters += ".offset_conflict(jiff::tz::OffsetConflict::{})".format(
        _RUST_OFFSET_CONFLICT[zoned_with["offset_conflict"]]
    )
    return "zw_of({}, |w| w{})".format(_rust_zoned(zoned_with["original"]), setters)


ORACLE = {
    "timestamp_difference_new": "jiff::TimestampDifference::new({T0})",
    "timestamp_difference_smallest": "{TSD0}.smallest(jiff::Unit::{U1})",
    "timestamp_difference_largest": "{TSD0}.largest(jiff::Unit::{U1})",
    "timestamp_difference_mode": "{TSD0}.mode(jiff::RoundMode::{M1})",
    "timestamp_difference_increment": "{TSD0}.increment({a1})",
    "timestamp_difference_until_with_largest_unit": "{T1}.until({TSD0})",
    "timestamp_until": "{T0}.until({TSD1})",
    "timestamp_since": "{T0}.since({TSD1})",
    "offset_until": "{O0}.until({O1})",
    "offset_since": "{O0}.since({O1})",
    "offset_round_new": "jiff::tz::OffsetRound::new()",
    "offset_round_smallest": "{OR0}.smallest(jiff::Unit::{U1})",
    "offset_round_mode": "{OR0}.mode(jiff::RoundMode::{M1})",
    "offset_round_increment": "{OR0}.increment({a1})",
    "round_increment_for_offset": "jiff::tz::Offset::UTC.round(jiff::tz::OffsetRound::new()"
    ".smallest(jiff::Unit::{U0}).increment({a1})).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "offset_round": "{O0}.round({OR1})",
    "zoned_checked_add": "{ZD0}.checked_add({SP1})",
    "zoned_checked_sub": "{ZD0}.checked_sub({SP1})",
    "zoned_saturating_add": "{ZD0}.saturating_add({SP1})",
    "zoned_saturating_sub": "{ZD0}.saturating_sub({SP1})",
    "zoned_checked_add_duration": "{ZD0}.checked_add({S1})",
    "zoned_checked_sub_duration": "{ZD0}.checked_sub({S1})",
    "zoned_saturating_add_duration": "{ZD0}.saturating_add({S1})",
    "zoned_saturating_sub_duration": "{ZD0}.saturating_sub({S1})",
    "zoned_round_new": "jiff::ZonedRound::new()",
    "zoned_round_smallest": "{ZR0}.smallest(jiff::Unit::{U1})",
    "zoned_round_mode": "{ZR0}.mode(jiff::RoundMode::{M1})",
    "zoned_round_increment": "{ZR0}.increment({a1})",
    "zoned_round": "{ZD0}.round({ZR1})",
    "zoned_with": "zw({ZD0})",
    "zoned_with_date": "{ZW0}.map(|w| w.date({D1}))",
    "zoned_with_time": "{ZW0}.map(|w| w.time({T1}))",
    "zoned_with_era_year": "{ZW0}.map(|w| w.era_year({a1}, jiff::civil::Era::{E2}))",
    "zoned_with_offset": "{ZW0}.map(|w| w.offset({O1}))",
    "zoned_with_offset_conflict": "{ZW0}.map(|w| w.offset_conflict(jiff::tz::OffsetConflict::{OC1}))",
    "zoned_with_disambiguation": "{ZW0}.map(|w| w.disambiguation(jiff::tz::Disambiguation::{DA1}))",
    "zoned_with_build": "{ZW0}.1.build()",
}
for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
    ORACLE["timestamp_" + _name + "_span"] = "{T0}." + _name + "({SP1})"
    ORACLE["offset_" + _name + "_span"] = "{O0}." + _name + "({SP1})"
for _field in [name for name, _, _ in civil.DATE_WITH_SETTERS if name != "era_year"] + [
    name for name, _ in time.TIME_WITH_FIELDS
]:
    ORACLE["zoned_with_" + _field] = "{ZW0}.map(|w| w." + _field + "({a1}))"

ORACLE_ARGS = {
    TIMESTAMP_DIFFERENCE: ("TSD", _rust_timestamp_difference),
    OFFSET_ROUND: ("OR", lambda builder: rounding.rust_builder("jiff::tz::OffsetRound", builder)),
    rounding.builder_name("zoned"): ("ZR", lambda builder: rounding.rust_builder("jiff::ZonedRound", builder)),
    ZONED_WITH: ("ZW", _rust_zoned_with),
}

ORACLE_ENUM_ARGS = {}

# `Out` of `TimestampDifference`, `OffsetRound`, `ZonedRound` (their state from their `Debug` text); `ZwOut`: a
# `ZonedWith` with its original zoned datetime (printed by `Out`: the builder's `Debug` prints it as text), made by
# `zw`/`zw_of` (a case's builder), `map` applying a setter.
ORACLE_OUT = r"""
impl Out for jiff::TimestampDifference {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        let t: jiff::Timestamp = dbg_field(&s, "timestamp").parse().unwrap();
        format!("{{\"timestamp\":{},\"round\":{}}}", t.out(), span_round_json(&s))
    }
}

impl Out for jiff::tz::OffsetRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}

impl Out for jiff::ZonedRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}

struct ZwOut(jiff::Zoned, jiff::ZonedWith);

impl ZwOut {
    fn map(self, f: impl FnOnce(jiff::ZonedWith) -> jiff::ZonedWith) -> ZwOut {
        ZwOut(self.0, f(self.1))
    }
}

fn zw(z: jiff::Zoned) -> ZwOut {
    let w = z.with();
    ZwOut(z, w)
}

fn zw_of(z: jiff::Zoned, f: impl FnOnce(jiff::ZonedWith) -> jiff::ZonedWith) -> ZwOut {
    zw(z).map(f)
}

// a `Debug` `Option<Offset>` (`Some(-05:00:00)`) as its option JSON
fn dbg_offset(v: &str) -> String {
    match dbg_some(v) {
        None => NONE.to_string(),
        Some(o) => {
            let p: Vec<i32> = o.trim_start_matches('-').split(':').map(|x| x.parse().unwrap()).collect();
            let s = p[0] * 3600 + p[1] * 60 + p[2];
            format!("{{\"some\":{{\"seconds\":{}}}}}", if o.starts_with('-') { -s } else { s })
        }
    }
}

impl Out for ZwOut {
    fn out(&self) -> String {
        let s = format!("{:?}", self.1);
        let dtw = dbg_field(&s, "datetime_with");
        format!(
            "{{\"original\":{},\"datetime_with\":{{\"date_with\":{},\"time_with\":{}}},\"offset\":{},\
             \"disambiguation\":\"{}\",\"offset_conflict\":\"{}\"}}",
            self.0.out(),
            date_with_json(dbg_field(dtw, "date_with")),
            time_with_json(dbg_field(dtw, "time_with")),
            dbg_offset(dbg_field(&s, "offset")),
            snake(dbg_field(&s, "disambiguation")),
            snake(dbg_field(&s, "offset_conflict"))
        )
    }
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

# jiff's context errors of this area (their text leads the chain), by their text
_CONTEXTS = [
    ("adding span overflowed timestamp", "timestamp_overflow_add_span"),
    ("rounding time zone offset resulted in a duration that overflows", "offset_round_overflow"),
    ("failed to add span to datetime from zoned datetime", "zoned_add_datetime"),
    ("failed to add span to timestamp from zoned datetime", "zoned_add_timestamp"),
    ("failed to convert civil datetime to timestamp", "zoned_convert_datetime_to_timestamp"),
    ("failed to find start of day for zoned datetime", "zoned_failed_start_of_day"),
    ("failed to add 1 day to zoned datetime to find length of day", "zoned_failed_length_of_day"),
    ("failed to compute span in nanoseconds between zoned datetimes", "zoned_failed_span_nanoseconds"),
]


def oracle_error(text):
    """The `[variant, payload]` of this area's error text, or None for another error's."""
    import re

    for prefix, variant in _CONTEXTS:
        if text.startswith(prefix):
            return [variant, None]
    unit_of = {rounding.PLURAL[unit]: unit for unit in rounding.UNITS}
    match = re.match(r"rounding to '([a-z]+)' is not supported", text)
    if match:
        return ["round_to_unit_unsupported", unit_of[match.group(1)]]
    match = re.match(r"'([a-z]+)' not allowed when rounding time zone offset", text)
    if match:
        return ["round_offset_unit", match.group(1)]
    return None
