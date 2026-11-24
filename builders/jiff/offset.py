"""Time zone offsets (jiff tz/offset.rs over jiff-core tz/offset.rs).

The conversions between an offset, a timestamp and a datetime (`offset_to_datetime`, `offset_to_timestamp`) need the
timestamp struct, so they live in timestamp.py."""

from . import duration
from .spec import I64_MAX, I64_MIN, OFFSET_TOTAL_SECONDS_MAX, SECONDS_PER_HOUR, Case, error, function, struct

OFFSET = struct("offset", ("seconds", "i32"))

# adding a signed duration whose seconds lie outside the offset bounds (jiff's context over the bounds error)
error("offset_overflow_add_signed_duration")
# a signed duration (rounded to the second) outside the offset bounds (`Offset::try_from(SignedDuration)`)
error("offset_overflow_signed_duration")
# negating a signed duration gave an unsigned one beyond jiff's limits (the negation of `SignedDuration::MIN`)
error("duration_range_unsigned")


def offset_value(context, seconds):
    return context.new(OFFSET, seconds=seconds)


def seconds_of(context, name="offset"):
    return context.get(context.parameter(name), "seconds")


def _seconds(context, name):
    """The i64 local `name` as an offset (it lies within the offset bounds)."""
    return offset_value(context, context.wrap(context.use(name), "i32"))


@function("offset_from_seconds", [("seconds", "i32")], OFFSET, fallible=True)
def offset_from_seconds(context):
    return context.sequence(
        context.let("total_seconds", context.wrap(context.parameter("seconds"), "i64")),
        context.check("total_seconds", "offset_total_seconds"),
        context.return_(offset_value(context, context.parameter("seconds"))),
    )


@function("offset_from_hours", [("hours", "i8")], OFFSET, fallible=True)
def offset_from_hours(context):
    return context.sequence(
        context.let(
            "total_seconds",
            context.multiply(context.wrap(context.parameter("hours"), "i64"), context.constant_i64(SECONDS_PER_HOUR)),
        ),
        context.check("total_seconds", "offset_total_seconds"),
        context.return_(_seconds(context, "total_seconds")),
    )


@function("offset_utc", [], OFFSET)
def offset_utc(context):
    return context.return_(offset_value(context, context.constant_i32(0)))


@function("offset_min", [], OFFSET)
def offset_min(context):
    return context.return_(offset_value(context, context.constant_i32(-OFFSET_TOTAL_SECONDS_MAX)))


@function("offset_max", [], OFFSET)
def offset_max(context):
    return context.return_(offset_value(context, context.constant_i32(OFFSET_TOTAL_SECONDS_MAX)))


@function("offset_seconds", [("offset", OFFSET)], "i32")
def offset_seconds(context):
    return context.return_(seconds_of(context))


@function("offset_negate", [("offset", OFFSET)], OFFSET)
def offset_negate(context):
    return context.return_(offset_value(context, context.negate(seconds_of(context))))


@function("offset_signum", [("offset", OFFSET)], "i8")
def offset_signum(context):
    def seconds():
        return seconds_of(context)

    return context.return_(
        context.if_(
            context.greater(seconds(), context.constant_i32(0)),
            context.constant(1, "i8"),
            context.if_(
                context.less(seconds(), context.constant_i32(0)), context.constant(-1, "i8"), context.constant(0, "i8")
            ),
        )
    )


@function("offset_is_positive", [("offset", OFFSET)], "bool")
def offset_is_positive(context):
    return context.return_(context.greater(seconds_of(context), context.constant_i32(0)))


@function("offset_is_negative", [("offset", OFFSET)], "bool")
def offset_is_negative(context):
    return context.return_(context.less(seconds_of(context), context.constant_i32(0)))


@function("offset_is_zero", [("offset", OFFSET)], "bool")
def offset_is_zero(context):
    return context.return_(context.equal(seconds_of(context), context.constant_i32(0)))


def _add(context, secs, overflow, out_of_range):
    """Statements adding the i64 seconds `secs()` of a signed duration to the parameter `offset` (jiff's
    `checked_add_duration`): `overflow()` when the seconds lie outside the offset bounds, `out_of_range()` when the
    sum does, else the sum is returned."""
    return context.sequence(
        context.if_(context.not_(context.in_bounds(secs, "offset_total_seconds")), overflow()),
        context.let("sum", context.add(secs(), context.wrap(seconds_of(context), "i64"))),
        context.if_(
            context.not_(context.in_bounds(lambda: context.use("sum"), "offset_total_seconds")), out_of_range()
        ),
        context.return_(_seconds(context, "sum")),
    )


def _duration_seconds(context):
    return lambda: context.get(context.parameter("duration"), "secs")


def _negated_seconds(context):
    return lambda: context.negate(context.get(context.parameter("duration"), "secs"))


def _min_secs(context):
    return context.equal(context.get(context.parameter("duration"), "secs"), context.constant_i64(I64_MIN))


@function("offset_checked_add", [("offset", OFFSET), ("duration", duration.SIGNED_DURATION)], OFFSET, fallible=True)
def offset_checked_add(context):
    return _add(
        context,
        _duration_seconds(context),
        lambda: context.fail("offset_overflow_add_signed_duration"),
        lambda: context.fail_bounds("offset_total_seconds"),
    )


@function("offset_checked_sub", [("offset", OFFSET), ("duration", duration.SIGNED_DURATION)], OFFSET, fallible=True)
def offset_checked_sub(context):
    return context.sequence(
        context.if_(_min_secs(context), context.fail("duration_range_unsigned")),
        _add(
            context,
            _negated_seconds(context),
            lambda: context.fail("offset_overflow_add_signed_duration"),
            lambda: context.fail_bounds("offset_total_seconds"),
        ),
    )


def _saturated(context, negative):
    """Returns `Offset::MIN` when `negative()` (a bool thunk), else `Offset::MAX`."""
    maximum = OFFSET_TOTAL_SECONDS_MAX
    return lambda: context.return_(
        context.if_(
            negative(),
            offset_value(context, context.constant_i32(-maximum)),
            offset_value(context, context.constant_i32(maximum)),
        )
    )


@function("offset_saturating_add", [("offset", OFFSET), ("duration", duration.SIGNED_DURATION)], OFFSET)
def offset_saturating_add(context):
    saturate = _saturated(context, lambda: duration.is_negative(context, lambda: context.parameter("duration")))
    return _add(context, _duration_seconds(context), saturate, saturate)


@function("offset_saturating_sub", [("offset", OFFSET), ("duration", duration.SIGNED_DURATION)], OFFSET)
def offset_saturating_sub(context):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, whose addition fails and saturates to `MAX`."""
    saturate = _saturated(context, lambda: duration.is_positive(context, lambda: context.parameter("duration")))
    return context.sequence(
        context.if_(_min_secs(context), saturate()), _add(context, _negated_seconds(context), saturate, saturate)
    )


def _between(context, start, end):
    """The signed duration from the offset parameter `start` to `end` (`SignedDuration::offset_until`)."""
    difference = context.subtract(
        context.wrap(seconds_of(context, end), "i64"), context.wrap(seconds_of(context, start), "i64")
    )
    return context.return_(duration.signed_duration_value(context, difference, context.constant_i32(0)))


@function("offset_duration_until", [("offset", OFFSET), ("other", OFFSET)], duration.SIGNED_DURATION)
def offset_duration_until(context):
    return _between(context, "offset", "other")


@function("offset_duration_since", [("offset", OFFSET), ("other", OFFSET)], duration.SIGNED_DURATION)
def offset_duration_since(context):
    return _between(context, "other", "offset")


@function("offset_to_signed_duration", [("offset", OFFSET)], duration.SIGNED_DURATION)
def offset_to_signed_duration(context):
    """`SignedDuration::from(Offset)`."""
    return context.return_(
        duration.signed_duration_value(context, context.wrap(seconds_of(context), "i64"), context.constant_i32(0))
    )


@function("offset_try_from_signed_duration", [("duration", duration.SIGNED_DURATION)], OFFSET, fallible=True)
def offset_try_from_signed_duration(context):
    """`Offset::try_from(SignedDuration)`: the duration rounded half away from zero to the second (saturating at the
    i64 limits)."""
    seconds, nanoseconds = (lambda: context.use("total_seconds")), (
        lambda: context.get(context.parameter("duration"), "nanos")
    )
    return context.sequence(
        context.let("total_seconds", context.get(context.parameter("duration"), "secs")),
        context.if_(
            context.and_(
                context.greater_or_equal(nanoseconds(), context.constant_i32(500_000_000)),
                context.not_equal(seconds(), context.constant_i64(I64_MAX)),
            ),
            context.set(seconds(), context.add(seconds(), context.constant_i64(1))),
        ),
        context.if_(
            context.and_(
                context.less_or_equal(nanoseconds(), context.constant_i32(-500_000_000)),
                context.not_equal(seconds(), context.constant_i64(I64_MIN)),
            ),
            context.set(seconds(), context.subtract(seconds(), context.constant_i64(1))),
        ),
        context.if_(
            context.not_(context.in_bounds(seconds, "offset_total_seconds")),
            context.fail("offset_overflow_signed_duration"),
        ),
        context.return_(_seconds(context, "total_seconds")),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *args):
    CASES.append(Case(function_name, list(args)))


def offset_argument(seconds):
    return {"seconds": seconds}


OFFSET_MAX = OFFSET_TOTAL_SECONDS_MAX
for seconds in [-1, 19800, OFFSET_MAX, -OFFSET_MAX, OFFSET_MAX + 1, -OFFSET_MAX - 1, -(2**31)]:
    case("offset_from_seconds", seconds)
for hours in [0, -8, 25, -25, 26, -26, 127]:
    case("offset_from_hours", hours)
for name in ["offset_utc", "offset_min", "offset_max"]:
    case(name)

for case_offset in [offset_argument(0), offset_argument(-34200), offset_argument(3661)]:
    for name in ["seconds", "negate", "signum", "is_positive", "is_negative", "is_zero", "to_signed_duration"]:
        case("offset_" + name, case_offset)

SIGNED_DURATIONS = [
    duration.signed_duration_argument(1),
    duration.signed_duration_argument(-1),
    duration.signed_duration_argument(0, 999_999_999),
    duration.signed_duration_argument(OFFSET_MAX + 1),
    duration.signed_duration_argument(-OFFSET_MAX - 1),
    duration.SIGNED_DURATION_MAX,
    duration.SIGNED_DURATION_MIN,
]
ARITHMETIC = ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]
for case_offset, signed_durations in [
    (offset_argument(OFFSET_MAX), SIGNED_DURATIONS),
    (offset_argument(-OFFSET_MAX), SIGNED_DURATIONS),
    (
        offset_argument(3600),
        [
            duration.signed_duration_argument(3600, 500_000_000),
            duration.signed_duration_argument(-2 * OFFSET_MAX),
            duration.signed_duration_argument(I64_MIN),
        ],
    ),
]:
    for signed_duration in signed_durations:
        for name in ARITHMETIC:
            case("offset_" + name, case_offset, signed_duration)
for start, end in [
    (offset_argument(OFFSET_MAX), offset_argument(-OFFSET_MAX)),
    (offset_argument(-OFFSET_MAX), offset_argument(OFFSET_MAX)),
    (offset_argument(3600), offset_argument(-1800)),
]:
    case("offset_duration_until", start, end)
    case("offset_duration_since", start, end)
for signed_duration in [
    duration.signed_duration_argument(OFFSET_MAX + 1),
    duration.SIGNED_DURATION_MIN,
    duration.SIGNED_DURATION_MAX,
    duration.signed_duration_argument(OFFSET_MAX, 499_999_999),
    duration.signed_duration_argument(OFFSET_MAX, 500_000_000),
    duration.signed_duration_argument(-OFFSET_MAX, -500_000_000),
    duration.signed_duration_argument(-OFFSET_MAX, -499_999_999),
    duration.signed_duration_argument(0, 500_000_000),
    duration.signed_duration_argument(-5, -600_000_000),
]:
    case("offset_try_from_signed_duration", signed_duration)


# --- the oracle (oracle.py) ---

RUST_OFFSET = "jiff::tz::Offset"

ORACLE = {
    "offset_from_seconds": RUST_OFFSET + "::from_seconds({a0})",
    "offset_from_hours": RUST_OFFSET + "::from_hours({a0})",
    "offset_utc": RUST_OFFSET + "::UTC",
    "offset_min": RUST_OFFSET + "::MIN",
    "offset_max": RUST_OFFSET + "::MAX",
    "offset_to_signed_duration": "jiff::SignedDuration::from({O0})",
    "offset_try_from_signed_duration": RUST_OFFSET + "::try_from({S0})",
}
for _name in ["seconds", "negate", "signum", "is_positive", "is_negative", "is_zero"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "()"
for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "({S1})"
for _name in ["duration_until", "duration_since"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "({O1})"

ORACLE_ARGS = {
    OFFSET: ("O", RUST_OFFSET + "::from_seconds({seconds}).unwrap()"),
}

ORACLE_ENUM_ARGS = {}

ORACLE_OUT = """
impl Out for jiff::tz::Offset {
    fn out(&self) -> String {
        format!("{{\\"seconds\\":{}}}", self.seconds())
    }
}
"""
