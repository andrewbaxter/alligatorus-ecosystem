"""Units and rounding (jiff src/util/round.rs, src/span.rs's `Unit`, the `*Round` builders of signed_duration.rs,
timestamp.rs, civil/time.rs and civil/datetime.rs; civil/date.rs has no rounding of its own).

- `unit` is jiff's `Unit`, its variants in the order of jiff's discriminants (`unit_rank`, Rust's `unit as usize`):
  units compare by rank.
- `round_mode` is `RoundMode`; `round_mode_round_by_i128` is its rounding of an i128 quantity to a multiple of an
  increment (`round_by_i128`, through int128.py), `round_mode_round_by_duration` of signed durations. jiff 0.2.38
  has no i64 forms: every rounding goes through i128 nanoseconds.
- `round_increment` is jiff's `Increment` (a unit and a 32-bit value), validated per rounded type by
  `round_increment_for_<type>` (jiff's `Increment::for_*`), with jiff's errors: the context naming the rounded type
  (`round_target`) leads a validation error, as in jiff's message.
- The builders (`SignedDurationRound`, `TimestampRound`, `TimeRound`, `DateTimeRound`) are the structs
  `<type>_round_builder` (smallest unit, mode, increment); `<type>_round` is the type's `round`.

jiff panics in `Unit::duration` for a month or a year (`unreachable!`, never reached through the API): it is
fallible here (`unit_duration_variable`)."""

import re

from . import duration as duration_area
from .civil import DATETIME, TIME, builder_setter, date
from .spec import (
    NANOSECONDS_PER_CIVIL_DAY,
    NANOSECONDS_PER_SECOND,
    SECONDS_PER_CIVIL_DAY,
    Case,
    enum,
    error,
    function,
    function_named,
    struct,
)
from .time import datetime_value, time
from .timestamp import TIMESTAMP, ts

UNITS = ["nanosecond", "microsecond", "millisecond", "second", "minute", "hour", "day", "week", "month", "year"]
UNIT = enum("unit", *UNITS)
RANK = {unit: i for i, unit in enumerate(UNITS)}
PLURAL = {unit: unit + "s" for unit in UNITS}

MODES = ["ceil", "floor", "expand", "trunc", "half_ceil", "half_floor", "half_expand", "half_trunc", "half_even"]
ROUND_MODE = enum("round_mode", *MODES)

# the rounded type a rounding error's context names (jiff's `RoundingIncrementError`)
TARGETS = ["datetime", "offset", "signed_duration", "span", "time", "timestamp"]
TARGET_TEXT = {"offset": "time zone offset", "signed_duration": "signed duration"}
ROUND_TARGET = enum("round_target", *TARGETS)

INCREMENT = struct("round_increment", ("unit", UNIT), ("value", "i32"))
ROUND_UNIT = struct("round_unit_error", ("target", ROUND_TARGET), ("unit", UNIT))
ROUND_DIVIDE = struct("round_divide_error", ("target", ROUND_TARGET), ("unit", UNIT), ("must_divide", "i64"))

# the increment lies outside 1..=1_000_000_000 (the payload: the rounded type)
error("round_increment_bounds", ROUND_TARGET)
# rounding to the unit isn't supported for the rounded type
error("round_unit_unsupported", ROUND_UNIT)
# the increment doesn't divide `must_divide` evenly (2 where it must be 1: jiff's `MustDivide::Days`)
error("round_increment_divide", ROUND_DIVIDE)
# a signed duration rounded to a calendar unit (the unit)
error("round_signed_duration_calendar_unit", UNIT)
# a rounded signed duration overflowed (the smallest unit)
error("round_signed_duration_overflowed", UNIT)
# a rounded datetime's days overflowed its date (jiff's `FailedAddDays`)
error("date_add_days_failed")
# `Unit::duration` of a month or a year (jiff's `unreachable!`)
error("unit_duration_variable", UNIT)

MAX_INCREMENT = 1_000_000_000

# jiff's `MustDivide` limits, by unit rank (round.rs)
LIMITS_TIME = [1000, 1000, 1000, 60, 60, 24]
LIMITS_DATETIME = LIMITS_TIME + [2]
MAXIMUMS_TIMESTAMP = [
    NANOSECONDS_PER_CIVIL_DAY,
    NANOSECONDS_PER_CIVIL_DAY // 1000,
    NANOSECONDS_PER_CIVIL_DAY // 10**6,
    86400,
    1440,
    24,
]

UNIT_DURATIONS = {
    "nanosecond": (0, 1),
    "microsecond": (0, 1000),
    "millisecond": (0, 1_000_000),
    "second": (1, 0),
    "minute": (60, 0),
    "hour": (3600, 0),
    "day": (SECONDS_PER_CIVIL_DAY, 0),
    "week": (7 * SECONDS_PER_CIVIL_DAY, 0),
}

# the int128.py functions of the nanosecond conversions (`sd_nanos`, `sd_from_nanos`)
I128_CALLS = ["i128_from_i64", "i128_to_i64", "i128_add", "i128_multiply", "i128_divide", "i128_remainder"]


def call_result(context, name, *args):
    """The call of the fallible function `name` (one of `context.function.calls`) as its result union, unmatched
    (`Context.call` returns an error at once; this lets the caller give it jiff's context)."""
    assert name in context.function.calls and function_named(name).fallible, (context.function.name, name)
    return context.builder.call(
        context.operation("function_" + name), args[0] if len(args) == 1 else context.builder.tuple(*args)
    )


def rank(context, unit):
    return context.call("unit_rank", unit)


def unit_max(context, left, right):
    """The larger of the units `left()` and `right()` (thunks; `unit_rank` in the calls): the first arm cast to the
    unit (`left()` may be read through a borrow)."""
    return context.if_(
        context.greater_or_equal(rank(context, left()), rank(context, right())),
        context.builder.module_builder.as_(left(), context.type_(UNIT)),
        right(),
    )


def constant_i128(context, value):
    return context.call("i128_from_i64", context.constant(value, "i64"))


def signed_duration_as_nanos(context, duration):
    """The i128 nanoseconds of the signed duration `duration()` (a thunk): `SignedDuration::as_nanos`."""
    secs = context.call(
        "i128_multiply",
        context.call("i128_from_i64", context.get(duration(), "secs")),
        constant_i128(context, NANOSECONDS_PER_SECOND),
    )
    return context.call(
        "i128_add", secs, context.call("i128_from_i64", context.wrap(context.get(duration(), "nanos"), "i64"))
    )


def signed_duration_from_nanos(context, nanos, out_of_range, done):
    """`SignedDuration::try_from_nanos_i128` of `nanos()` (a thunk): `done(duration)`, or `out_of_range()` when its
    seconds overflow an i64 (the remainder always fits: its `none` arm is the same exit, never taken)."""
    return context.match(
        context.call(
            "i128_to_i64", context.call("i128_divide", nanos(), constant_i128(context, NANOSECONDS_PER_SECOND))
        ),
        [
            (
                "some",
                context.match(
                    context.call(
                        "i128_to_i64",
                        context.call("i128_remainder", nanos(), constant_i128(context, NANOSECONDS_PER_SECOND)),
                    ),
                    [
                        (
                            "some",
                            done(
                                duration_area.signed_duration_value(
                                    context, context.use("__seconds"), context.wrap(context.use("__subsecond"), "i32")
                                )
                            ),
                        ),
                        ("none", out_of_range()),
                    ],
                    bind="__subsecond",
                ),
            ),
            ("none", out_of_range()),
        ],
        bind="__seconds",
    )


# --- units ---


@function("unit_rank", [("unit", UNIT)], "i8")
def unit_rank(context):
    return context.return_(
        context.match(context.parameter("unit"), [(unit, context.constant(RANK[unit], "i8")) for unit in UNITS])
    )


@function("unit_duration", [("unit", UNIT)], duration_area.SIGNED_DURATION, fallible=True)
def unit_duration(context):
    arms = [
        (
            unit,
            context.return_(
                duration_area.signed_duration_value(
                    context, context.constant_i64(seconds), context.constant_i32(nanoseconds)
                )
            ),
        )
        for unit, (seconds, nanoseconds) in UNIT_DURATIONS.items()
    ]
    arms += [(unit, context.fail("unit_duration_variable", context.parameter("unit"))) for unit in ["month", "year"]]
    return context.match(context.parameter("unit"), arms)


# --- rounding ---


@function(
    "round_mode_round_by_i128",
    [("mode", ROUND_MODE), ("quantity", "i128"), ("increment", "i128")],
    "i128",
    calls=[
        "i128_from_i64",
        "i128_add",
        "i128_multiply",
        "i128_divide",
        "i128_remainder",
        "i128_negate",
        "i128_equal",
        "i128_less",
    ],
)
def round_mode_round_by_i128(context):
    """jiff's `RoundMode::round_by_i128` (`increment` >= 1)."""
    quantity, increment = (lambda: context.parameter("quantity")), (lambda: context.parameter("increment"))
    remainder, quotient = (lambda: context.use("remainder")), (lambda: context.use("quotient"))
    negative, tie, nearer = (
        (lambda: context.use("negative")),
        (lambda: context.use("tie")),
        (lambda: context.use("nearer")),
    )
    yes = lambda: context.constant(True, "bool")  # noqa: E731

    def odd():
        return context.not_(
            context.call(
                "i128_equal",
                context.call("i128_remainder", quotient(), constant_i128(context, 2)),
                constant_i128(context, 0),
            )
        )

    bump = {
        "ceil": lambda: context.not_(negative()),
        "floor": negative,
        "expand": yes,
        "trunc": lambda: context.constant(False, "bool"),
        "half_ceil": lambda: context.or_(nearer(), context.and_(tie(), context.not_(negative()))),
        "half_floor": lambda: context.or_(nearer(), context.and_(tie(), negative())),
        "half_expand": lambda: context.or_(nearer(), tie()),
        "half_trunc": nearer,
        "half_even": lambda: context.or_(nearer(), context.and_(tie(), odd())),
    }
    return context.sequence(
        context.let("quotient", context.call("i128_divide", quantity(), increment())),
        context.let("remainder", context.call("i128_remainder", quantity(), increment())),
        context.if_(context.call("i128_equal", remainder(), constant_i128(context, 0)), context.return_(quantity())),
        context.let("negative", context.call("i128_less", remainder(), constant_i128(context, 0))),
        context.let("twice", context.call("i128_add", remainder(), remainder())),
        context.let(
            "twice_magnitude",
            context.if_(negative(), context.call("i128_negate", context.use("twice")), context.use("twice")),
        ),
        context.let("tie", context.call("i128_equal", context.use("twice_magnitude"), increment())),
        context.let("nearer", context.call("i128_less", increment(), context.use("twice_magnitude"))),
        context.if_(
            context.match(context.parameter("mode"), [(mode, bump[mode]()) for mode in MODES]),
            context.set(
                quotient(),
                context.call(
                    "i128_add",
                    quotient(),
                    context.if_(negative(), constant_i128(context, -1), constant_i128(context, 1)),
                ),
            ),
        ),
        context.return_(context.call("i128_multiply", quotient(), increment())),
    )


@function(
    "round_mode_round_by_duration",
    [("mode", ROUND_MODE), ("quantity", duration_area.SIGNED_DURATION), ("increment", duration_area.SIGNED_DURATION)],
    duration_area.SIGNED_DURATION,
    fallible=True,
    calls=I128_CALLS + ["round_mode_round_by_i128"],
)
def round_mode_round_by_duration(context):
    """jiff's `RoundMode::round_by_duration` (`increment` positive)."""
    rounded = context.call(
        "round_mode_round_by_i128",
        context.parameter("mode"),
        signed_duration_as_nanos(context, lambda: context.parameter("quantity")),
        signed_duration_as_nanos(context, lambda: context.parameter("increment")),
    )
    return context.sequence(
        context.let("rounded", rounded),
        signed_duration_from_nanos(
            context,
            lambda: context.use("rounded"),
            lambda: context.fail_bounds("signed_duration_seconds"),
            context.return_,
        ),
    )


@function(
    "round_increment_round",
    [("increment", INCREMENT), ("mode", ROUND_MODE), ("quantity", duration_area.SIGNED_DURATION)],
    duration_area.SIGNED_DURATION,
    fallible=True,
    calls=["unit_duration", "round_mode_round_by_duration"],
)
def round_increment_round(context):
    """jiff's `Increment::round`: the quantity rounded to `value * unit.duration()`."""
    constant = lambda value: context.constant(value, "i64")  # noqa: E731
    return context.sequence(
        context.let(
            "unit_duration", context.call("unit_duration", context.get(context.parameter("increment"), "unit"))
        ),
        context.let("value", context.wrap(context.get(context.parameter("increment"), "value"), "i64")),
        context.let(
            "total",
            context.multiply(
                context.wrap(context.get(context.use("unit_duration"), "nanos"), "i64"), context.use("value")
            ),
        ),
        context.let(
            "seconds",
            context.add(
                context.multiply(context.get(context.use("unit_duration"), "secs"), context.use("value")),
                context.divide(context.use("total"), constant(NANOSECONDS_PER_SECOND)),
            ),
        ),
        context.let(
            "increment_duration",
            duration_area.signed_duration_value(
                context,
                context.use("seconds"),
                context.wrap(context.remainder(context.use("total"), constant(NANOSECONDS_PER_SECOND)), "i32"),
            ),
        ),
        context.return_(
            context.call(
                "round_mode_round_by_duration",
                context.parameter("mode"),
                context.parameter("quantity"),
                context.use("increment_duration"),
            )
        ),
    )


# --- increments (jiff's `Increment::for_*`) ---

INCREMENT_PARAMS = [("unit", UNIT), ("value", "i64")]


def _target(context, target):
    return context.enum(ROUND_TARGET, target)


def _increment_ok(context):
    return context.return_(
        context.new(INCREMENT, unit=context.parameter("unit"), value=context.wrap(context.parameter("value"), "i32"))
    )


def _increment_checked(context, target):
    """Fails unless the increment lies within 1..=1_000_000_000 (`b::Increment32::check`)."""
    value = lambda: context.parameter("value")  # noqa: E731
    out = context.or_(
        context.less(value(), context.constant(1, "i64")),
        context.greater(value(), context.constant(MAX_INCREMENT, "i64")),
    )
    return context.if_(out, context.fail("round_increment_bounds", _target(context, target)))


def _divides(context, target, unit, must, inclusive):
    """`for_limits`/`for_maximums` of one unit: the increment below (or up to, `inclusive`) `must` and dividing it."""
    value = lambda: context.parameter("value")  # noqa: E731
    below = (
        context.less_or_equal(value(), context.constant(must, "i64"))
        if inclusive
        else context.less(value(), context.constant(must, "i64"))
    )
    divides = context.equal(context.remainder(context.constant(must, "i64"), value()), context.constant(0, "i64"))
    payload = context.new(
        ROUND_DIVIDE,
        target=_target(context, target),
        unit=context.enum(UNIT, unit),
        must_divide=context.constant(must, "i64"),
    )
    return context.sequence(
        _increment_checked(context, target),
        context.if_(context.and_(below, divides), _increment_ok(context)),
        context.fail("round_increment_divide", payload),
    )


def _unsupported(context, target):
    return context.fail(
        "round_unit_unsupported",
        context.new(ROUND_UNIT, target=_target(context, target), unit=context.parameter("unit")),
    )


def _limits_arms(context, target, limits, inclusive, beyond=None):
    """The arms (one per unit) of a validation by `limits` (by rank); a unit past them is unsupported, or
    `beyond(unit)` (statements)."""
    arms = []
    for unit in UNITS:
        if RANK[unit] < len(limits):
            arms.append((unit, _divides(context, target, unit, limits[RANK[unit]], inclusive)))
        else:
            arms.append((unit, _unsupported(context, target) if beyond is None else beyond(unit)))
    return arms


def _increment_function(target, limits, inclusive, beyond=None):
    @function("round_increment_for_" + target, INCREMENT_PARAMS, INCREMENT, fallible=True)
    def for_target(context):
        return context.match(
            context.parameter("unit"),
            _limits_arms(context, target, limits, inclusive, beyond and (lambda unit: beyond(context, unit))),
        )


_increment_function(
    "span",
    LIMITS_TIME,
    False,
    lambda context, unit: context.sequence(_increment_checked(context, "span"), _increment_ok(context)),
)
_increment_function("datetime", LIMITS_DATETIME, False)
_increment_function("time", LIMITS_TIME, False)
_increment_function("timestamp", MAXIMUMS_TIMESTAMP, True)


@function("round_increment_for_signed_duration", INCREMENT_PARAMS, INCREMENT, fallible=True)
def round_increment_for_signed_duration(context):
    calendar = lambda: context.fail("round_signed_duration_calendar_unit", context.parameter("unit"))  # noqa: E731

    def checked():
        return context.sequence(_increment_checked(context, "signed_duration"), _increment_ok(context))

    return context.match(
        context.parameter("unit"), [(unit, calendar() if RANK[unit] > RANK["hour"] else checked()) for unit in UNITS]
    )


# --- the builders and the `round` methods ---

BUILDER_FIELDS = [("smallest", UNIT), ("mode", ROUND_MODE), ("increment", "i64")]
# (type, the jiff builder's Rust name)
BUILDERS = [
    ("signed_duration", "jiff::SignedDurationRound"),
    ("timestamp", "jiff::TimestampRound"),
    ("time", "jiff::civil::TimeRound"),
    ("datetime", "jiff::civil::DateTimeRound"),
]


def builder_name(target):
    return target + "_round_builder"


def builder_default(context, struct_name, **more):
    """jiff's `*Round::new()`: rounding to the nanosecond, `HalfExpand`, an increment of 1."""
    fields = dict(smallest=context.enum(UNIT, "nanosecond"), mode=context.enum(ROUND_MODE, "half_expand"))
    return context.new(struct_name, increment=context.constant(1, "i64"), **fields, **more)


def builder_setters(prefix, struct_name):
    """The setters `<prefix>_smallest`, `_mode` and `_increment` of a rounding builder."""
    for name, type_ in BUILDER_FIELDS:
        builder_setter(
            prefix + "_" + name,
            struct_name,
            [(name, type_)],
            {name: lambda context, field=name: context.parameter(field)},
        )


def _builder(target):
    struct_name = struct(builder_name(target), *BUILDER_FIELDS)

    @function(target + "_round_new", [], struct_name)
    def new(context):
        return context.return_(builder_default(context, struct_name))

    builder_setters(target + "_round", struct_name)


for _rounded_type, _ in BUILDERS:
    _builder(_rounded_type)


def _options(context):
    return lambda field: context.get(context.parameter("options"), field)


def _increment(context, target):
    options = _options(context)
    return context.let(
        "validated_increment", context.call("round_increment_for_" + target, options("smallest"), options("increment"))
    )


def _rounded(context, quantity):
    return context.let(
        "rounded",
        context.call("round_increment_round", context.use("validated_increment"), _options(context)("mode"), quantity),
    )


@function(
    "signed_duration_round",
    [("duration", duration_area.SIGNED_DURATION), ("options", builder_name("signed_duration"))],
    duration_area.SIGNED_DURATION,
    fallible=True,
    calls=["round_increment_for_signed_duration", "round_increment_round"],
)
def signed_duration_round(context):
    options = _options(context)
    result = call_result(
        context,
        "round_increment_round",
        context.use("validated_increment"),
        options("mode"),
        context.parameter("duration"),
    )
    return context.sequence(
        _increment(context, "signed_duration"),
        context.match(
            result,
            [
                ("ok", context.return_(context.use("rounded"))),
                ("err", context.fail("round_signed_duration_overflowed", options("smallest"))),
            ],
            "rounded",
        ),
    )


@function(
    "timestamp_round",
    [("timestamp", TIMESTAMP), ("options", builder_name("timestamp"))],
    TIMESTAMP,
    fallible=True,
    calls=[
        "round_increment_for_timestamp",
        "round_increment_round",
        "timestamp_as_duration",
        "timestamp_from_duration",
    ],
)
def timestamp_round(context):
    return context.sequence(
        _increment(context, "timestamp"),
        _rounded(context, context.call("timestamp_as_duration", context.parameter("timestamp"))),
        context.return_(context.call("timestamp_from_duration", context.use("rounded"))),
    )


def _time_nanos(context, duration):
    """The i64 nanoseconds of the signed duration `duration()` (a thunk) within a civil day."""
    return context.add(
        context.multiply(context.get(duration(), "secs"), context.constant_i64(NANOSECONDS_PER_SECOND)),
        context.wrap(context.get(duration(), "nanos"), "i64"),
    )


@function(
    "time_round",
    [("time", TIME), ("options", builder_name("time"))],
    TIME,
    fallible=True,
    calls=[
        "round_increment_for_time",
        "round_increment_round",
        "time_to_nanosecond",
        "signed_duration_from_nanos",
        "time_min",
        "time_nanosecond_to_time",
    ],
)
def time_round(context):
    rounded = lambda: context.use("rounded")  # noqa: E731
    nanos = context.call("signed_duration_from_nanos", context.call("time_to_nanosecond", context.parameter("time")))
    return context.sequence(
        _increment(context, "time"),
        _rounded(context, nanos),
        context.if_(
            context.equal(context.get(rounded(), "secs"), context.constant_i64(SECONDS_PER_CIVIL_DAY)),
            context.return_(context.call("time_min")),
        ),
        context.return_(context.call("time_nanosecond_to_time", _time_nanos(context, rounded))),
    )


@function(
    "datetime_round",
    [("datetime", DATETIME), ("options", builder_name("datetime"))],
    DATETIME,
    fallible=True,
    calls=[
        "round_increment_for_datetime",
        "round_increment_round",
        "time_to_nanosecond",
        "signed_duration_from_nanos",
        "time_nanosecond_to_time",
        "date_first_of_month",
        "date_checked_add_days",
        "datetime_from_parts",
    ],
)
def datetime_round(context):
    """jiff's `DateTimeRound::round`, whose rounded days take the sign of the year (0 in year 0)."""
    options = _options(context)
    constant = lambda value: context.constant_i64(value)  # noqa: E731
    rounded = lambda: context.use("rounded")  # noqa: E731
    datetime_field = lambda *fields: context.get(context.parameter("datetime"), *fields)  # noqa: E731
    year = lambda: datetime_field("date", "year")  # noqa: E731
    sign = context.if_(
        context.greater(year(), context.constant(0, "i16")),
        constant(1),
        context.if_(context.less(year(), context.constant(0, "i16")), constant(-1), constant(0)),
    )
    nanos = context.call("signed_duration_from_nanos", context.call("time_to_nanosecond", datetime_field("time")))
    added = call_result(
        context,
        "date_checked_add_days",
        context.call("date_first_of_month", datetime_field("date")),
        context.wrap(context.use("days_from_first"), "i32"),
    )
    return context.sequence(
        context.if_(
            context.and_(
                context.match(
                    options("smallest"), [(unit, context.constant(unit == "nanosecond", "bool")) for unit in UNITS]
                ),
                context.equal(options("increment"), constant(1)),
            ),
            context.return_(context.parameter("datetime")),
        ),
        _increment(context, "datetime"),
        _rounded(context, nanos),
        context.let(
            "days",
            context.multiply(sign, context.divide(context.get(rounded(), "secs"), constant(SECONDS_PER_CIVIL_DAY))),
        ),
        context.let(
            "time_remainder",
            duration_area.signed_duration_value(
                context,
                context.remainder(context.get(rounded(), "secs"), constant(SECONDS_PER_CIVIL_DAY)),
                context.get(rounded(), "nanos"),
            ),
        ),
        context.let(
            "time", context.call("time_nanosecond_to_time", _time_nanos(context, lambda: context.use("time_remainder")))
        ),
        context.let(
            "days_from_first",
            context.add(
                context.subtract(context.wrap(datetime_field("date", "day"), "i64"), constant(1)), context.use("days")
            ),
        ),
        context.match(
            added,
            [
                ("ok", context.return_(context.call("datetime_from_parts", context.use("date"), context.use("time")))),
                ("err", context.fail("date_add_days_failed")),
            ],
            "date",
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


def increment(unit, value):
    return {"unit": unit, "value": value}


def builder(smallest="nanosecond", mode="half_expand", increment=1):
    return {"smallest": smallest, "mode": mode, "increment": increment}


for _unit in UNITS:
    case("unit_rank", _unit)
for _unit in UNIT_DURATIONS:
    case("unit_duration", _unit)

# (quantity, increment) pairs of `round_by_i128` for every mode: zero, ties (odd and even quotients), nearer and
# farther remainders of both signs, exact multiples, an increment of 1 and quantities beyond an i64
QUANTITIES = [
    (0, 10),
    (15, 10),
    (-15, 10),
    (25, 10),
    (-25, 10),
    (13, 10),
    (-13, 10),
    (7, 10),
    (-30, 10),
    (7, 1),
    (10**20 + 5 * 10**9, 10**10),
    (-(10**20) - 15 * 10**9, 10**10),
]
for _mode in MODES:
    for _quantity, _increment_value in QUANTITIES:
        case("round_mode_round_by_i128", _mode, _quantity, _increment_value)
for _mode in MODES:
    for _quantity, _increment_value in [
        (duration_area.signed_duration_argument(1, 500_000_000), duration_area.signed_duration_argument(1)),
        (
            duration_area.signed_duration_argument(-7, -250_000_000),
            duration_area.signed_duration_argument(0, 500_000_000),
        ),
    ]:
        case("round_mode_round_by_duration", _mode, _quantity, _increment_value)
for _quantity, _increment_value in [
    (duration_area.signed_duration_argument(-90061, -1), duration_area.signed_duration_argument(3600)),
    (duration_area.SIGNED_DURATION_MAX, duration_area.signed_duration_argument(0, 1)),
    (duration_area.signed_duration_argument(-1, -1), duration_area.signed_duration_argument(604800)),
]:
    case("round_mode_round_by_duration", "half_even", _quantity, _increment_value)

# increments per unit: 1, the range's errors (0, past the maximum), and for each unit a non-divisor, a divisor and
# its limit (`MustDivide`'s)
INCREMENT_COMMON = [1, 0, MAX_INCREMENT + 1]
INCREMENT_BY_UNIT = {
    "nanosecond": [7, 25, 1000],
    "microsecond": [7, 25, 1000],
    "millisecond": [7, 25, 1000],
    "second": [7, 15, 60],
    "minute": [7, 15, 60],
    "hour": [5, 12, 24],
    "day": [2, 3, 1440],
    "week": [2],
    "month": [2],
    "year": [2],
}
# a timestamp's maximums (the day's nanoseconds, microseconds, ... are divisible up to and including them)
INCREMENT_TIMESTAMP = {
    "microsecond": [86_400_000, 86_400_001],
    "millisecond": [86_400_000, 86_400_001],
    "second": [86400, 1440],
    "minute": [1440, 1441],
}
for _rounded_type in ["span", "datetime", "time", "timestamp", "signed_duration"]:
    for _unit in UNITS:
        for _value in (
            INCREMENT_COMMON
            + INCREMENT_BY_UNIT[_unit]
            + (INCREMENT_TIMESTAMP.get(_unit, []) if _rounded_type == "timestamp" else [])
        ):
            case("round_increment_for_" + _rounded_type, _unit, _value)
case("round_increment_for_span", "nanosecond", -1)
for _rounded_type in ["span", "signed_duration"]:
    for _unit in ["day", "week", "month", "year"]:
        case("round_increment_for_" + _rounded_type, _unit, MAX_INCREMENT)

for _increment_value, _mode, _quantity in [
    (increment("nanosecond", 1), "half_expand", duration_area.signed_duration_argument(5, 5)),
    (increment("microsecond", 250), "ceil", duration_area.signed_duration_argument(-3, -123_456_789)),
    (increment("second", 30), "half_even", duration_area.signed_duration_argument(45)),
    (increment("hour", 6), "floor", duration_area.signed_duration_argument(-1)),
    (increment("hour", 1000), "expand", duration_area.signed_duration_argument(1)),
]:
    case("round_increment_round", _increment_value, _mode, _quantity)

for _rounded_type, _ in BUILDERS:
    case(_rounded_type + "_round_new")
    for _rounding in [builder(), builder("hour", "trunc", 3)]:
        case(_rounded_type + "_round_smallest", _rounding, "minute")
        case(_rounded_type + "_round_mode", _rounding, "half_even")
        case(_rounded_type + "_round_increment", _rounding, 15)

# the roundings applied to every value
ROUNDINGS = [
    builder(),
    builder("second"),
    builder("minute", "half_even", 15),
    builder("hour", "trunc", 6),
    builder("hour", "ceil", 12),
    builder("millisecond", "floor", 250),
    builder("microsecond", "expand", 10),
    builder("day"),
]
# those applied to the first value only: the other modes, and the validation errors
ROUNDINGS_ONCE = [
    builder("day", "floor"),
    builder("week"),
    builder("month"),
    builder("second", "half_floor", 7),
    builder("nanosecond", "half_trunc", 0),
    builder("minute", "half_ceil", 60),
]


def _roundings(function, values, more=(), first_more=()):
    for i, value in enumerate(values):
        for rounding in ROUNDINGS + list(more) + (ROUNDINGS_ONCE + list(first_more) if i == 0 else []):
            case(function, value, rounding)


_roundings(
    "signed_duration_round",
    [
        duration_area.signed_duration_argument(90061, 500_000_000),
        duration_area.signed_duration_argument(0),
        duration_area.signed_duration_argument(-90061, -500_000_000),
        duration_area.signed_duration_argument(7200),
        duration_area.SIGNED_DURATION_MAX,
        duration_area.SIGNED_DURATION_MIN,
    ],
    first_more=[builder("hour", "expand", MAX_INCREMENT)],
)
_roundings(
    "timestamp_round",
    [ts(1_700_000_000, 500_000_000), ts(0), ts(-1_700_000_001, -400_000_000), ts(253402207200, 999_999_999)],
    first_more=[builder("hour", "trunc", 24), builder("second", "expand", 86400)],
)
_roundings(
    "time_round",
    [time(12, 30, 45, 123_456_789), time(0, 0, 0, 0), time(23, 59, 59, 999_999_999), time(11, 29, 30, 0)],
)
_roundings(
    "datetime_round",
    [
        datetime_value(date(2024, 2, 29), time(12, 30, 45, 123_456_789)),
        datetime_value(date(2024, 12, 31), time(23, 59, 59, 999_999_999)),
        datetime_value(date(9999, 12, 31), time(23, 59, 59, 999_999_999)),
        datetime_value(date(-5, 3, 1), time(18, 0, 0, 0)),
        datetime_value(date(0, 6, 30), time(12, 0, 0, 0)),
        datetime_value(date(-9999, 1, 1), time(13, 0, 0, 0)),
    ],
    more=[builder("day", "ceil")],
    first_more=[builder("day", "floor", 2), builder("day", "half_even")],
)


# --- the oracle (oracle.py) ---

RUST_UNITS = {unit: unit.capitalize() for unit in UNITS}
RUST_MODES = {mode: "".join(part.capitalize() for part in mode.split("_")) for mode in MODES}


def rust_builder(name, options, more=""):
    return "{}::new().smallest(jiff::Unit::{}).mode(jiff::RoundMode::{}).increment({}){}".format(
        name, RUST_UNITS[options["smallest"]], RUST_MODES[options["mode"]], options["increment"], more
    )


ORACLE = {
    "unit_rank": "(jiff::Unit::{U0} as i8)",
    "unit_duration": "unit_duration(jiff::Unit::{U0})",
    "round_mode_round_by_i128": "round_by_i128(jiff::RoundMode::{M0}, {a1}i128, {a2}i128)",
    "round_mode_round_by_duration": "Ok::<_, jiff::Error>(jiff::SignedDuration::from_nanos_i128("
    "round_by_i128(jiff::RoundMode::{M0}, {S1}.as_nanos(), {S2}.as_nanos())))",
    "round_increment_round": "{S2}.round(jiff::SignedDurationRound::new().smallest(jiff::Unit::{RI0[0]})"
    ".increment({RI0[1]}).mode(jiff::RoundMode::{M1}))",
    "round_increment_for_span": "jiff::Span::new().round(jiff::SpanRound::new().smallest(jiff::Unit::{U0})"
    ".increment({a1}).relative(jiff::civil::date(2000, 1, 1))).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "round_increment_for_signed_duration": "jiff::SignedDuration::ZERO.round(jiff::SignedDurationRound::new()"
    ".smallest(jiff::Unit::{U0}).increment({a1})).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "round_increment_for_datetime": "jiff::civil::date(2000, 1, 1).at(0, 0, 0, 0).round(jiff::civil::DateTimeRound"
    "::new().smallest(jiff::Unit::{U0}).increment({a1})).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "round_increment_for_time": "jiff::civil::Time::MIN.round(jiff::civil::TimeRound::new()"
    ".smallest(jiff::Unit::{U0}).increment({a1})).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "round_increment_for_timestamp": "jiff::Timestamp::UNIX_EPOCH.round(jiff::TimestampRound::new()"
    ".smallest(jiff::Unit::{U0}).increment({a1})).map(|_| Inc(jiff::Unit::{U0}, {a1}))",
    "signed_duration_round": "{S0}.round({SR1})",
    "timestamp_round": "{T0}.round({TSR1})",
    "time_round": "{T0}.round({TR1})",
    "datetime_round": "{DT0}.round({DTR1})",
}
# the builders' argument prefixes (ORACLE_ARGS)
BUILDER_PREFIX = {"signed_duration": "SR", "timestamp": "TSR", "time": "TR", "datetime": "DTR"}
for _rounded_type, _name in BUILDERS:
    _argument = "{" + BUILDER_PREFIX[_rounded_type] + "0}"
    ORACLE[_rounded_type + "_round_new"] = _name + "::new()"
    ORACLE[_rounded_type + "_round_smallest"] = _argument + ".smallest(jiff::Unit::{U1})"
    ORACLE[_rounded_type + "_round_mode"] = _argument + ".mode(jiff::RoundMode::{M1})"
    ORACLE[_rounded_type + "_round_increment"] = _argument + ".increment({a1})"

ORACLE_ARGS = {
    INCREMENT: ("RI", lambda argument: [RUST_UNITS[argument["unit"]], argument["value"]]),
}
for _rounded_type, _name in BUILDERS:
    ORACLE_ARGS[builder_name(_rounded_type)] = (
        BUILDER_PREFIX[_rounded_type],
        lambda options, name=_name: rust_builder(name, options),
    )

ORACLE_ENUM_ARGS = {
    UNIT: ("U", RUST_UNITS),
    ROUND_MODE: ("M", RUST_MODES),
}

# `unit_duration`: `Unit::duration` through a one-unit span (days are 24 hours); `round_by_i128`: `RoundMode`'s
# rounding through `SignedDuration::round`, the increment split into a unit and a value; `Inc`: a validated
# increment; `snake`: a Rust variant name as the spec's; the builders' state read from their `Debug` text.
ORACLE_OUT = """
fn unit_duration(u: jiff::Unit) -> Result<jiff::SignedDuration, jiff::Error> {
    use jiff::Unit::*;
    let s = jiff::Span::new();
    let s = match u {
        Week => s.weeks(1), Day => s.days(1), Hour => s.hours(1), Minute => s.minutes(1), Second => s.seconds(1),
        Millisecond => s.milliseconds(1), Microsecond => s.microseconds(1), Nanosecond => s.nanoseconds(1),
        Year => s.years(1), Month => s.months(1),
    };
    s.to_duration(jiff::SpanRelativeTo::days_are_24_hours())
}

fn round_by_i128(m: jiff::RoundMode, q: i128, inc: i128) -> i128 {
    use jiff::Unit::*;
    for (u, n) in [(Hour, 3_600_000_000_000i128), (Minute, 60_000_000_000), (Second, 1_000_000_000),
                   (Millisecond, 1_000_000), (Microsecond, 1_000), (Nanosecond, 1)] {
        if inc % n == 0 && inc / n <= 1_000_000_000 {
            let r = jiff::SignedDurationRound::new().smallest(u).increment((inc / n) as i64).mode(m);
            return jiff::SignedDuration::from_nanos_i128(q).round(r).unwrap().as_nanos();
        }
    }
    panic!("increment {} has no unit", inc)
}

fn snake(s: &str) -> String {
    let mut out = String::new();
    for (i, ch) in s.char_indices() {
        if ch.is_uppercase() && i > 0 {
            out.push('_');
        }
        out.push(ch.to_ascii_lowercase());
    }
    out
}

struct Inc(jiff::Unit, i64);

impl Out for Inc {
    fn out(&self) -> String {
        format!("{{\\"unit\\":{},\\"value\\":{}}}", self.0.out(), self.1)
    }
}

impl Out for jiff::Unit {
    fn out(&self) -> String {
        format!("\\"{}\\"", snake(&format!("{:?}", self)))
    }
}

impl Out for jiff::RoundMode {
    fn out(&self) -> String {
        format!("\\"{}\\"", snake(&format!("{:?}", self)))
    }
}

fn round_builder_json(s: &str) -> String {
    format!(
        "{{\\"smallest\\":\\"{}\\",\\"mode\\":\\"{}\\",\\"increment\\":{}}}",
        snake(dbg_field(s, "smallest")), snake(dbg_field(s, "mode")), dbg_field(s, "increment")
    )
}

impl Out for jiff::SignedDurationRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}

impl Out for jiff::TimestampRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}

impl Out for jiff::civil::TimeRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}

impl Out for jiff::civil::DateTimeRound {
    fn out(&self) -> String { round_builder_json(&format!("{:?}", self)) }
}
"""


def oracle_error(text):
    """The `[variant, payload]` of a rounding error's text, or None (oracle.error_of)."""
    unit_of = {PLURAL[unit]: unit for unit in UNITS}
    unit_of.update({unit: unit for unit in UNITS})
    target_of = {TARGET_TEXT.get(target, target.replace("_", " ")): target for target in TARGETS}
    target_match = re.match(r"failed rounding ([a-z ]+): (.*)$", text)
    if target_match:
        target, rest = target_of[target_match.group(1)], target_match.group(2)
        if rest.startswith("parameter 'rounding increment' is not in the required range of 1..=1000000000"):
            return ["round_increment_bounds", target]
        unit_match = re.match(r"rounding to '([a-z]+)' is not supported", rest)
        if unit_match:
            return ["round_unit_unsupported", {"target": target, "unit": unit_of[unit_match.group(1)]}]
        unit_match = re.match(
            r"increment for rounding to '([a-z]+)' must (?:divide into `(\d+)` evenly|be equal to `1`)", rest
        )
        assert unit_match, text
        must = int(unit_match.group(2)) if unit_match.group(2) else 2
        return ["round_increment_divide", {"target": target, "unit": unit_of[unit_match.group(1)], "must_divide": must}]
    target_match = re.match(
        r"rounding `jiff::SignedDuration` failed because the smallest unit provided, '([a-z]+)'", text
    )
    if target_match:
        return ["round_signed_duration_calendar_unit", unit_of[target_match.group(1)]]
    target_match = re.match(r"rounding signed duration to nearest ([a-z]+) resulted in a value outside", text)
    if target_match:
        return ["round_signed_duration_overflowed", unit_of[target_match.group(1)]]
    if text.startswith("failed to add days to date"):
        return ["date_add_days_failed", None]
    return None
