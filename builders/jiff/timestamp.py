"""Timestamps (jiff timestamp.rs over jiff-core timestamp.rs), and the conversions between an offset, a timestamp and a
civil datetime (jiff-core tz/offset.rs `to_datetime`/`to_timestamp`, jiff-core civil/time.rs `TimeSecond`).

The civil-day-second helpers are `ts_`-prefixed (`ts_time_from_second`, `ts_time_to_second`): time.py owns the
`time_*` names."""

from . import duration
from .civil import DATETIME, TIME
from .offset import OFFSET
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOSECONDS_PER_SECOND,
    OFFSET_TOTAL_SECONDS_MAX,
    SECONDS_PER_CIVIL_DAY,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    error,
    function,
    struct,
)

TIMESTAMP = struct("timestamp", ("second", "i64"), ("nanosecond", "i32"))

# a datetime with the offset (the payload) lies outside the timestamp bounds (jiff's context over the bounds error)
error("offset_convert_datetime_to_timestamp", OFFSET)
# adding a signed duration to a timestamp overflowed the signed duration (before the timestamp bounds are checked)
error("timestamp_overflow_add_duration")

# jiff-core's shift making every (timestamp + offset) second positive for its unsigned day split
DAY_SHIFT = 30 * 146097
SECOND_SHIFT = DAY_SHIFT * SECONDS_PER_CIVIL_DAY


def ts_value(context, second, nanosecond):
    return context.new(TIMESTAMP, second=second, nanosecond=nanosecond)


def ts_min(context):
    return ts_value(context, context.constant_i64(UNIX_EPOCH_SECONDS_MIN), context.constant_i32(0))


def ts_max(context):
    return ts_value(
        context, context.constant_i64(UNIX_EPOCH_SECONDS_MAX), context.constant_i32(NANOSECONDS_PER_SECOND - 1)
    )


def as_duration(context, timestamp):
    """The timestamp `timestamp()` (a thunk) as a signed duration (`Timestamp::as_duration`)."""
    return duration.signed_duration_value(
        context, context.get(timestamp(), "second"), context.get(timestamp(), "nanosecond")
    )


def _timestamp_parameter(context, name="timestamp"):
    return lambda: context.parameter(name)


def _duration_parameter(context):
    return lambda: context.parameter("duration")


def ts_parts(context, second_local, nanosecond_local, out_of_range):
    """Statements validating the locals `second_local` (i64 seconds) and `nanosecond_local` (i32 nanoseconds,
    `|nanosecond| < 10^9`) as a timestamp (jiff-core `Timestamp::new` after its nanosecond check): `out_of_range()`
    leaves when they lie outside the timestamp bounds; then they're given one sign."""
    second, nanosecond = (lambda: context.use(second_local)), (lambda: context.use(nanosecond_local))
    return context.sequence(
        context.if_(context.not_(context.in_bounds(second, "unix_epoch_seconds")), out_of_range()),
        context.if_(
            context.and_(
                context.equal(second(), context.constant_i64(UNIX_EPOCH_SECONDS_MIN)),
                context.less(nanosecond(), context.constant_i32(0)),
            ),
            out_of_range(),
        ),
        duration.balance(context, second_local, nanosecond_local),
    )


def _fail_seconds(context):
    return context.fail_bounds("unix_epoch_seconds")


# --- civil-day seconds (jiff-core civil/time.rs) ---


@function("ts_time_from_second", [("second", "i32")], TIME)
def ts_time_from_second(context):
    """`TimeSecond::to_time`: the time `second` seconds (in a civil day) after midnight."""

    def second():
        return context.parameter("second")

    within_hour = context.remainder(second(), context.constant_i32(3600))
    return context.return_(
        context.new(
            TIME,
            hour=context.wrap(context.divide(second(), context.constant_i32(3600)), "i8"),
            minute=context.wrap(context.divide(within_hour, context.constant_i32(60)), "i8"),
            second=context.wrap(context.remainder(second(), context.constant_i32(60)), "i8"),
            subsec_nanosecond=context.constant_i32(0),
        )
    )


@function("ts_time_to_second", [("time", TIME)], "i32")
def ts_time_to_second(context):
    """`Time::to_second`: the seconds from midnight to the time (its subsecond part dropped)."""

    def time_field(field):
        return context.wrap(context.get(context.parameter("time"), field), "i32")

    hours = context.multiply(time_field("hour"), context.constant_i32(3600))
    return context.return_(
        context.add(
            context.add(hours, context.multiply(time_field("minute"), context.constant_i32(60))), time_field("second")
        )
    )


# --- offsets and datetimes (jiff-core tz/offset.rs) ---


@function(
    "offset_to_datetime",
    [("offset", OFFSET), ("timestamp", TIMESTAMP)],
    DATETIME,
    calls=["date_from_unix_epoch_day", "ts_time_from_second"],
)
def offset_to_datetime(context):
    timestamp = _timestamp_parameter(context)
    day, second, nanosecond = (
        (lambda: context.use("day")),
        (lambda: context.use("second")),
        (lambda: context.use("nanosecond")),
    )
    shifted = context.add(
        context.add(
            context.get(timestamp(), "second"), context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")
        ),
        context.constant_i64(SECOND_SHIFT),
    )

    def clock_field(field):
        return context.get(context.use("hms"), field)

    return context.sequence(
        context.let("shifted", shifted),
        context.let(
            "day",
            context.wrap(context.divide(context.use("shifted"), context.constant_i64(SECONDS_PER_CIVIL_DAY)), "i32"),
        ),
        context.let(
            "second",
            context.wrap(context.remainder(context.use("shifted"), context.constant_i64(SECONDS_PER_CIVIL_DAY)), "i32"),
        ),
        context.let("nanosecond", context.get(timestamp(), "nanosecond")),
        context.if_(
            context.less(nanosecond(), context.constant_i32(0)),
            context.sequence(
                context.if_(
                    context.greater(second(), context.constant_i32(0)),
                    context.set(second(), context.subtract(second(), context.constant_i32(1))),
                    context.sequence(
                        context.set(day(), context.subtract(day(), context.constant_i32(1))),
                        context.set(second(), context.add(second(), context.constant_i32(SECONDS_PER_CIVIL_DAY - 1))),
                    ),
                ),
                context.set(nanosecond(), context.add(nanosecond(), context.constant_i32(NANOSECONDS_PER_SECOND))),
            ),
        ),
        context.set(day(), context.subtract(day(), context.constant_i32(DAY_SHIFT))),
        context.let("hms", context.call("ts_time_from_second", second())),
        context.return_(
            context.new(
                DATETIME,
                date=context.call("date_from_unix_epoch_day", day()),
                time=context.new(
                    TIME,
                    hour=clock_field("hour"),
                    minute=clock_field("minute"),
                    second=clock_field("second"),
                    subsec_nanosecond=nanosecond(),
                ),
            )
        ),
    )


@function(
    "offset_to_timestamp",
    [("offset", OFFSET), ("datetime", DATETIME)],
    TIMESTAMP,
    fallible=True,
    calls=["date_to_unix_epoch_day", "ts_time_to_second"],
)
def offset_to_timestamp(context):
    def datetime_field(*fields):
        return context.get(context.parameter("datetime"), *fields)

    second, nanosecond = (lambda: context.use("second")), (lambda: context.use("nanosecond"))
    days = context.multiply(
        context.wrap(context.call("date_to_unix_epoch_day", datetime_field("date")), "i64"),
        context.constant_i64(SECONDS_PER_CIVIL_DAY),
    )
    return context.sequence(
        context.let(
            "second", context.add(days, context.wrap(context.call("ts_time_to_second", datetime_field("time")), "i64"))
        ),
        context.let("nanosecond", datetime_field("time", "subsec_nanosecond")),
        context.set(
            second(),
            context.subtract(second(), context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")),
        ),
        context.if_(
            context.and_(
                context.less(second(), context.constant_i64(0)),
                context.not_equal(nanosecond(), context.constant_i32(0)),
            ),
            context.sequence(
                context.set(second(), context.add(second(), context.constant_i64(1))),
                context.set(nanosecond(), context.subtract(nanosecond(), context.constant_i32(NANOSECONDS_PER_SECOND))),
            ),
        ),
        context.if_(
            context.not_(context.in_bounds(second, "unix_epoch_seconds")),
            context.fail("offset_convert_datetime_to_timestamp", context.parameter("offset")),
        ),
        context.return_(ts_value(context, second(), nanosecond())),
    )


@function(
    "timestamp_to_datetime", [("timestamp", TIMESTAMP), ("offset", OFFSET)], DATETIME, calls=["offset_to_datetime"]
)
def timestamp_to_datetime(context):
    """jiff-core's `Timestamp::to_datetime` (jiff reaches it through `Offset::to_datetime`)."""
    return context.return_(
        context.call("offset_to_datetime", context.parameter("offset"), context.parameter("timestamp"))
    )


# --- construction ---


@function("timestamp_new", [("second", "i64"), ("nanosecond", "i32")], TIMESTAMP, fallible=True)
def timestamp_new(context):
    return context.sequence(
        context.let("second", context.parameter("second")),
        context.check("second", "unix_epoch_seconds"),
        context.let("nanosecond_i64", context.wrap(context.parameter("nanosecond"), "i64")),
        context.check("nanosecond_i64", "signed_subsec_nanosecond"),
        context.let("nanosecond", context.parameter("nanosecond")),
        ts_parts(context, "second", "nanosecond", lambda: _fail_seconds(context)),
        context.return_(ts_value(context, context.use("second"), context.use("nanosecond"))),
    )


@function("timestamp_unix_epoch", [], TIMESTAMP)
def timestamp_unix_epoch(context):
    return context.return_(ts_value(context, context.constant_i64(0), context.constant_i32(0)))


@function("timestamp_min", [], TIMESTAMP)
def timestamp_min(context):
    return context.return_(ts_min(context))


@function("timestamp_max", [], TIMESTAMP)
def timestamp_max(context):
    return context.return_(ts_max(context))


@function("timestamp_from_second", [("second", "i64")], TIMESTAMP, fallible=True)
def timestamp_from_second(context):
    return context.sequence(
        context.let("second", context.parameter("second")),
        context.check("second", "unix_epoch_seconds"),
        context.return_(ts_value(context, context.use("second"), context.constant_i32(0))),
    )


def _from_units(context, name, bound, per_second):
    """`Timestamp::from_<unit>` for the i64 parameter `name` (checked against `bound`) of `per_second` to the second."""

    def value():
        return context.use("value")

    nanos = context.multiply(
        context.wrap(context.remainder(value(), context.constant_i64(per_second)), "i32"),
        context.constant_i32(NANOSECONDS_PER_SECOND // per_second),
    )
    return context.sequence(
        context.let("value", context.parameter(name)),
        context.check("value", bound),
        context.return_(ts_value(context, context.divide(value(), context.constant_i64(per_second)), nanos)),
    )


@function("timestamp_from_millisecond", [("millisecond", "i64")], TIMESTAMP, fallible=True)
def timestamp_from_millisecond(context):
    return _from_units(context, "millisecond", "unix_epoch_milliseconds", 1000)


@function("timestamp_from_microsecond", [("microsecond", "i64")], TIMESTAMP, fallible=True)
def timestamp_from_microsecond(context):
    return _from_units(context, "microsecond", "unix_epoch_microseconds", 1_000_000)


@function("timestamp_from_nanosecond", [("nanosecond", "i128")], TIMESTAMP, fallible=True, calls=duration.I128_SPLIT)
def timestamp_from_nanosecond(context):
    def done(seconds, remainder):
        return context.sequence(
            context.let("second", seconds),
            context.check("second", "unix_epoch_seconds"),
            context.let("nanosecond", context.wrap(remainder, "i32")),
            context.if_(
                context.and_(
                    context.equal(context.use("second"), context.constant_i64(UNIX_EPOCH_SECONDS_MIN)),
                    context.less(context.use("nanosecond"), context.constant_i32(0)),
                ),
                _fail_seconds(context),
            ),
            context.return_(ts_value(context, context.use("second"), context.use("nanosecond"))),
        )

    return duration.i128_split(
        context, "nanosecond", NANOSECONDS_PER_SECOND, lambda: context.fail("unix_epoch_nanoseconds"), done
    )


@function(
    "timestamp_from_duration",
    [("duration", duration.SIGNED_DURATION)],
    TIMESTAMP,
    fallible=True,
    calls=["timestamp_new"],
)
def timestamp_from_duration(context):
    return context.return_(
        context.call(
            "timestamp_new",
            context.get(context.parameter("duration"), "secs"),
            context.get(context.parameter("duration"), "nanos"),
        )
    )


# --- accessors ---


@function("timestamp_as_second", [("timestamp", TIMESTAMP)], "i64")
def timestamp_as_second(context):
    return context.return_(context.get(context.parameter("timestamp"), "second"))


def _as_units(context, per_second):
    timestamp = _timestamp_parameter(context)
    subsecond = duration.subsec_units(context, context.get(timestamp(), "nanosecond"), per_second)
    return context.return_(
        context.add(context.multiply(context.get(timestamp(), "second"), context.constant_i64(per_second)), subsecond)
    )


@function("timestamp_as_millisecond", [("timestamp", TIMESTAMP)], "i64")
def timestamp_as_millisecond(context):
    return _as_units(context, 1000)


@function("timestamp_as_microsecond", [("timestamp", TIMESTAMP)], "i64")
def timestamp_as_microsecond(context):
    return _as_units(context, 1_000_000)


@function("timestamp_as_nanosecond", [("timestamp", TIMESTAMP)], "i128", calls=duration.I128_TOTALS)
def timestamp_as_nanosecond(context):
    timestamp = _timestamp_parameter(context)

    def subsecond():
        return context.wrap(context.get(timestamp(), "nanosecond"), "i64")

    return context.return_(
        duration.i128_total(context, lambda: context.get(timestamp(), "second"), subsecond, NANOSECONDS_PER_SECOND)
    )


@function("timestamp_subsec_nanosecond", [("timestamp", TIMESTAMP)], "i32")
def timestamp_subsec_nanosecond(context):
    return context.return_(context.get(context.parameter("timestamp"), "nanosecond"))


@function("timestamp_subsec_microsecond", [("timestamp", TIMESTAMP)], "i32")
def timestamp_subsec_microsecond(context):
    return context.return_(
        context.divide(context.get(context.parameter("timestamp"), "nanosecond"), context.constant_i32(1000))
    )


@function("timestamp_subsec_millisecond", [("timestamp", TIMESTAMP)], "i32")
def timestamp_subsec_millisecond(context):
    return context.return_(
        context.divide(context.get(context.parameter("timestamp"), "nanosecond"), context.constant_i32(1_000_000))
    )


@function("timestamp_as_duration", [("timestamp", TIMESTAMP)], duration.SIGNED_DURATION)
def timestamp_as_duration(context):
    return context.return_(as_duration(context, _timestamp_parameter(context)))


@function("timestamp_signum", [("timestamp", TIMESTAMP)], "i8")
def timestamp_signum(context):
    return context.return_(duration.signum_of(context, lambda: as_duration(context, _timestamp_parameter(context))))


@function("timestamp_is_zero", [("timestamp", TIMESTAMP)], "bool")
def timestamp_is_zero(context):
    timestamp = _timestamp_parameter(context)
    return context.return_(
        context.and_(
            context.equal(context.get(timestamp(), "second"), context.constant_i64(0)),
            context.equal(context.get(timestamp(), "nanosecond"), context.constant_i32(0)),
        )
    )


# --- arithmetic ---


def _add(context, addend, overflow, out_of_range):
    """Statements adding the signed duration `addend()` to the parameter `timestamp` (jiff's `checked_add_duration`):
    `overflow()` when the signed duration sum overflows, `out_of_range()` when the sum isn't a timestamp, else the
    sum is returned."""

    def done():
        return context.sequence(
            context.let("__sum_seconds", context.get(duration.signed_duration_sum(context), "secs")),
            context.let("__sum_nanoseconds", context.get(duration.signed_duration_sum(context), "nanos")),
            ts_parts(context, "__sum_seconds", "__sum_nanoseconds", out_of_range),
            context.return_(ts_value(context, context.use("__sum_seconds"), context.use("__sum_nanoseconds"))),
        )

    return duration.signed_duration_add(
        context, lambda: as_duration(context, _timestamp_parameter(context)), addend, overflow, done
    )


def _min_secs(context):
    return duration.seconds_is_min(context, _duration_parameter(context))


@function(
    "timestamp_checked_add",
    [("timestamp", TIMESTAMP), ("duration", duration.SIGNED_DURATION)],
    TIMESTAMP,
    fallible=True,
    calls=["signed_duration_checked_add"],
)
def timestamp_checked_add(context):
    return _add(
        context,
        _duration_parameter(context),
        lambda: context.fail("timestamp_overflow_add_duration"),
        lambda: _fail_seconds(context),
    )


@function(
    "timestamp_checked_sub",
    [("timestamp", TIMESTAMP), ("duration", duration.SIGNED_DURATION)],
    TIMESTAMP,
    fallible=True,
    calls=["timestamp_checked_add"],
)
def timestamp_checked_sub(context):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, which it can't add."""
    return context.sequence(
        context.if_(_min_secs(context), context.fail("duration_range_unsigned")),
        context.return_(
            context.call(
                "timestamp_checked_add",
                context.parameter("timestamp"),
                duration.signed_duration_negate(context, _duration_parameter(context)),
            )
        ),
    )


def _saturated(context, negative):
    """Returns `Timestamp::MIN` when `negative()` (a bool thunk), else `Timestamp::MAX`."""
    return lambda: context.return_(context.if_(negative(), ts_min(context), ts_max(context)))


def _saturating(context, addend, saturate):
    """Returns the parameter `timestamp` plus the signed duration `addend` (`timestamp_checked_add`), `saturate()` when
    that fails."""
    added = context.call_result("timestamp_checked_add", context.parameter("timestamp"), addend)
    return context.match(added, [("ok", context.return_(context.use("sum"))), ("err", saturate())], bind="sum")


@function(
    "timestamp_saturating_add",
    [("timestamp", TIMESTAMP), ("duration", duration.SIGNED_DURATION)],
    TIMESTAMP,
    calls=["timestamp_checked_add"],
)
def timestamp_saturating_add(context):
    saturate = _saturated(context, lambda: duration.is_negative(context, _duration_parameter(context)))
    return _saturating(context, context.parameter("duration"), saturate)


@function(
    "timestamp_saturating_sub",
    [("timestamp", TIMESTAMP), ("duration", duration.SIGNED_DURATION)],
    TIMESTAMP,
    calls=["timestamp_checked_add"],
)
def timestamp_saturating_sub(context):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, whose addition fails and saturates to `MAX`."""
    saturate = _saturated(context, lambda: duration.is_positive(context, _duration_parameter(context)))
    return context.sequence(
        context.if_(_min_secs(context), saturate()),
        _saturating(context, duration.signed_duration_negate(context, _duration_parameter(context)), saturate),
    )


def _between(context, start, end):
    """The signed duration from the timestamp parameter `start` to `end` (`SignedDuration::timestamp_until`: never
    overflows)."""
    start_timestamp, end_timestamp = _timestamp_parameter(context, start), _timestamp_parameter(context, end)

    def negated_start():
        return duration.signed_duration_value(
            context,
            context.negate(context.get(start_timestamp(), "second")),
            context.negate(context.get(start_timestamp(), "nanosecond")),
        )

    return duration.signed_duration_add(
        context,
        lambda: as_duration(context, end_timestamp),
        negated_start,
        None,
        lambda: context.return_(duration.signed_duration_sum(context)),
    )


@function(
    "timestamp_duration_until",
    [("timestamp", TIMESTAMP), ("other", TIMESTAMP)],
    duration.SIGNED_DURATION,
    calls=["signed_duration_add_unchecked"],
)
def timestamp_duration_until(context):
    return _between(context, "timestamp", "other")


@function(
    "timestamp_duration_since",
    [("timestamp", TIMESTAMP), ("other", TIMESTAMP)],
    duration.SIGNED_DURATION,
    calls=["signed_duration_add_unchecked"],
)
def timestamp_duration_since(context):
    return _between(context, "other", "timestamp")


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *args):
    CASES.append(Case(function_name, list(args)))


def ts(second, nanosecond=0):
    """A timestamp argument: one sign (the oracle builds it with `new`, which would rebalance it)."""
    assert second == 0 or nanosecond == 0 or (second < 0) == (nanosecond < 0), (second, nanosecond)
    return {"second": second, "nanosecond": nanosecond}


def time(hour, minute, second, nanosecond=0):
    return {"hour": hour, "minute": minute, "second": second, "subsec_nanosecond": nanosecond}


def datetime(year, month, day, hour, minute, second, nanosecond=0):
    return {"date": {"year": year, "month": month, "day": day}, "time": time(hour, minute, second, nanosecond)}


SECONDS_MIN, SECONDS_MAX = UNIX_EPOCH_SECONDS_MIN, UNIX_EPOCH_SECONDS_MAX
TS_MIN, TS_MAX = ts(SECONDS_MIN), ts(SECONDS_MAX, NANOSECONDS_PER_SECOND - 1)

for second in [0, 59, 3661, 86399]:
    case("ts_time_from_second", second)
for case_timestamp in [time(0, 0, 1, 5), time(23, 59, 59, 999_999_999)]:
    case("ts_time_to_second", case_timestamp)

for args in [
    (0, -123_000_000),
    (1, -123_000_000),
    (-1, 123_000_000),
    (-1, -123_000_000),
    (0, 1_000_000_000),
    (-1, -(2**31)),
    (SECONDS_MIN, 0),
    (SECONDS_MIN, -1),
    (SECONDS_MIN, 1),
    (SECONDS_MIN - 1, 1),
    (SECONDS_MAX, 999_999_999),
    (SECONDS_MAX + 1, -1),
    (I64_MIN, 0),
]:
    case("timestamp_new", *args)
for name in ["timestamp_unix_epoch", "timestamp_min", "timestamp_max"]:
    case(name)
for second in [-1, SECONDS_MIN, SECONDS_MAX + 1, I64_MIN]:
    case("timestamp_from_second", second)
for millisecond in [-1999, SECONDS_MIN * 1000, SECONDS_MAX * 1000 + 1, I64_MIN]:
    case("timestamp_from_millisecond", millisecond)
for microsecond in [-1_999_999, SECONDS_MAX * 10**6, SECONDS_MIN * 10**6 - 1]:
    case("timestamp_from_microsecond", microsecond)
TS_NANOS_MIN, TS_NANOS_MAX = (
    SECONDS_MIN * NANOSECONDS_PER_SECOND,
    SECONDS_MAX * NANOSECONDS_PER_SECOND + NANOSECONDS_PER_SECOND - 1,
)
for nanosecond in [
    0,
    -1,
    1_700_000_000_123_456_789,
    -1_234_567_890_123,
    TS_NANOS_MIN,
    TS_NANOS_MIN - 1,
    TS_NANOS_MAX,
    TS_NANOS_MAX + 1,
    I64_MAX * NANOSECONDS_PER_SECOND,
    (I64_MAX + 1) * NANOSECONDS_PER_SECOND,
    I64_MIN * NANOSECONDS_PER_SECOND - NANOSECONDS_PER_SECOND,
    2**127 - 1,
    -(2**127) + 1,
]:
    case("timestamp_from_nanosecond", nanosecond)
for signed_duration in [
    duration.signed_duration_argument(-5, -5),
    duration.signed_duration_argument(SECONDS_MIN, -1),
    duration.SIGNED_DURATION_MAX,
]:
    case("timestamp_from_duration", signed_duration)

UNARY = [
    "as_second",
    "as_millisecond",
    "as_microsecond",
    "as_nanosecond",
    "subsec_nanosecond",
    "subsec_microsecond",
    "subsec_millisecond",
    "as_duration",
    "signum",
    "is_zero",
]
for names, stamps in [
    (UNARY[0:4], [ts(-1_234_567, -890_123_456), TS_MIN, TS_MAX]),
    (UNARY[4:7], [ts(1_700_000_000, 123_456_789), ts(-1, -1)]),
    (UNARY[7:10], [ts(0), ts(0, -1), TS_MAX]),
]:
    for case_timestamp in stamps:
        for name in names:
            case("timestamp_" + name, case_timestamp)

ARITHMETIC = ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]
SIGNED_DURATIONS = [
    duration.signed_duration_argument(0, 1),
    duration.signed_duration_argument(SECONDS_MAX - SECONDS_MIN, 999_999_999),
    duration.signed_duration_argument(SECONDS_MIN - SECONDS_MAX, -999_999_999),
    duration.SIGNED_DURATION_MAX,
    duration.SIGNED_DURATION_MIN,
]
for case_timestamp, signed_durations in [
    (TS_MIN, SIGNED_DURATIONS + [duration.signed_duration_argument(0, -1)]),
    (TS_MAX, SIGNED_DURATIONS),
    (ts(1, 1), [duration.signed_duration_argument(-1, -500_000_000), duration.signed_duration_argument(I64_MIN)]),
    (ts(-1, -1), [duration.signed_duration_argument(1, 999_999_999)]),
]:
    for signed_duration in signed_durations:
        for name in ARITHMETIC:
            case("timestamp_" + name, case_timestamp, signed_duration)
for start, end in [(TS_MIN, TS_MAX), (TS_MAX, TS_MIN), (ts(5, 1), ts(4, 2))]:
    case("timestamp_duration_until", start, end)
    case("timestamp_duration_since", start, end)

OFFSET_MAX = OFFSET_TOTAL_SECONDS_MAX
OFFSETS = [{"seconds": seconds} for seconds in [0, -5400, OFFSET_MAX, -OFFSET_MAX]]
for case_timestamp in [
    ts(-1800),
    ts(-1799, -999_999_877),
    ts(86399, 999_999_999),
    ts(-86401, -1),
    ts(0, -1),
    TS_MIN,
    TS_MAX,
]:
    for case_offset in OFFSETS:
        case("offset_to_datetime", case_offset, case_timestamp)
for case_timestamp, case_offset in [(TS_MIN, {"seconds": -OFFSET_MAX}), (ts(1_700_000_000, 5), {"seconds": 19800})]:
    case("timestamp_to_datetime", case_timestamp, case_offset)

for case_datetime in [
    datetime(1969, 12, 31, 23, 30, 0, 123),
    datetime(2024, 2, 29, 12, 34, 56, 789_000_000),
    datetime(-9999, 1, 1, 1, 0, 0),
    datetime(9999, 12, 31, 22, 0, 0),
    datetime(1, 1, 1, 0, 0, 0, 1),
]:
    for case_offset in OFFSETS:
        case("offset_to_timestamp", case_offset, case_datetime)


# --- the oracle (oracle.py) ---

RUST_TIMESTAMP = "jiff::Timestamp"
RUST_DATETIME_ARGUMENT_1 = (
    "jiff::civil::DateTime::new({a1[date][year]}, {a1[date][month]}, {a1[date][day]}, {a1[time][hour]}, "
    "{a1[time][minute]}, {a1[time][second]}, {a1[time][subsec_nanosecond]}).unwrap()"
)

ORACLE = {
    "ts_time_from_second": "TsTime(jiff_core::civil::TimeSecond::new({a0}).unwrap().to_time())",
    "ts_time_to_second": (
        "jiff_core::civil::Time::new({a0[hour]}, {a0[minute]}, {a0[second]}, {a0[subsec_nanosecond]})"
        ".unwrap().to_second().second()"
    ),
    "offset_to_datetime": "ts_dt({O0}.to_datetime({T1}))",
    "offset_to_timestamp": "{O0}.to_timestamp(" + RUST_DATETIME_ARGUMENT_1 + ")",
    "timestamp_to_datetime": (
        "ts_dt_core(jiff_core::Timestamp::new({a0[second]}, {a0[nanosecond]}).unwrap()"
        ".to_datetime(jiff_core::tz::Offset::from_seconds({a1[seconds]}).unwrap()))"
    ),
    "timestamp_new": RUST_TIMESTAMP + "::new({a0}, {a1})",
    "timestamp_unix_epoch": RUST_TIMESTAMP + "::UNIX_EPOCH",
    "timestamp_min": RUST_TIMESTAMP + "::MIN",
    "timestamp_max": RUST_TIMESTAMP + "::MAX",
    "timestamp_from_duration": RUST_TIMESTAMP + "::from_duration({S0})",
    "timestamp_from_nanosecond": RUST_TIMESTAMP + "::from_nanosecond({a0}i128)",
}
for _name in ["from_second", "from_millisecond", "from_microsecond"]:
    ORACLE["timestamp_" + _name] = RUST_TIMESTAMP + "::" + _name + "({a0})"
for _name in UNARY:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "()"
for _name in ["checked_add", "checked_sub"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({S1})"
for _name in ["saturating_add", "saturating_sub"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({S1}).unwrap()"
for _name in ["duration_until", "duration_since"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({T1})"

ORACLE_ARGS = {
    TIMESTAMP: ("T", RUST_TIMESTAMP + "::new({second}, {nanosecond}).unwrap()"),
}

ORACLE_ENUM_ARGS = {}

# `TsTime`, `TsDt`: this area's own wrappers printing times and datetimes (time.py may print the same types).
ORACLE_OUT = """
impl Out for jiff::Timestamp {
    fn out(&self) -> String {
        format!("{{\\"second\\":{},\\"nanosecond\\":{}}}", self.as_second(), self.subsec_nanosecond())
    }
}

struct TsTime(jiff_core::civil::Time);

impl Out for TsTime {
    fn out(&self) -> String {
        format!(
            "{{\\"hour\\":{},\\"minute\\":{},\\"second\\":{},\\"subsec_nanosecond\\":{}}}",
            self.0.hour(),
            self.0.minute(),
            self.0.second(),
            self.0.subsec_nanosecond()
        )
    }
}

struct TsDt([i64; 7]);

fn ts_dt(dt: jiff::civil::DateTime) -> TsDt {
    TsDt([
        dt.year() as i64,
        dt.month() as i64,
        dt.day() as i64,
        dt.hour() as i64,
        dt.minute() as i64,
        dt.second() as i64,
        dt.subsec_nanosecond() as i64,
    ])
}

fn ts_dt_core(dt: jiff_core::civil::DateTime) -> TsDt {
    let (d, t) = (dt.date(), dt.time());
    TsDt([
        d.year() as i64,
        d.month() as i64,
        d.day() as i64,
        t.hour() as i64,
        t.minute() as i64,
        t.second() as i64,
        t.subsec_nanosecond() as i64,
    ])
}

impl Out for TsDt {
    fn out(&self) -> String {
        let v = self.0;
        format!(
            "{{\\"date\\":{{\\"year\\":{},\\"month\\":{},\\"day\\":{}}},\\"time\\":{{\\"hour\\":{},\\"minute\\":{},\\"second\\":{},\\"subsec_nanosecond\\":{}}}}}",
            v[0], v[1], v[2], v[3], v[4], v[5], v[6]
        )
    }
}
"""
