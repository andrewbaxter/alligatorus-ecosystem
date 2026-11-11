"""Time zone offsets (jiff tz/offset.rs over jiff-core tz/offset.rs).

The conversions between an offset, a timestamp and a datetime (`offset_to_datetime`, `offset_to_timestamp`) need the
timestamp struct, so they live in timestamp.py."""

from . import duration as d
from .spec import I64_MAX, I64_MIN, OFFSET_TOTAL_SECONDS_MAX, SECS_PER_HOUR, Case, error, fn, struct

OFFSET = struct("offset", ("seconds", "i32"))

# adding a signed duration whose seconds lie outside the offset bounds (jiff's context over the bounds error)
error("offset_overflow_add_signed_duration")
# a signed duration (rounded to the second) outside the offset bounds (`Offset::try_from(SignedDuration)`)
error("offset_overflow_signed_duration")
# negating a signed duration gave an unsigned one beyond jiff's limits (the negation of `SignedDuration::MIN`)
error("duration_range_unsigned")


def offset_value(c, seconds):
    return c.new(OFFSET, seconds=seconds)


def seconds_of(c, name="offset"):
    return c.get(c.p(name), "seconds")


def _seconds(c, name):
    """The i64 local `name` as an offset (it lies within the offset bounds)."""
    return offset_value(c, c.wrap(c.v(name), "i32"))


@fn("offset_from_seconds", [("seconds", "i32")], OFFSET, fallible=True)
def offset_from_seconds(c):
    return c.seq(
        c.let("s", c.wrap(c.p("seconds"), "i64")),
        c.check("s", "offset_total_seconds"),
        c.ret(offset_value(c, c.p("seconds"))),
    )


@fn("offset_from_hours", [("hours", "i8")], OFFSET, fallible=True)
def offset_from_hours(c):
    return c.seq(
        c.let("s", c.mul(c.wrap(c.p("hours"), "i64"), d.k64(c, SECS_PER_HOUR))),
        c.check("s", "offset_total_seconds"),
        c.ret(_seconds(c, "s")),
    )


@fn("offset_utc", [], OFFSET)
def offset_utc(c):
    return c.ret(offset_value(c, d.k32(c, 0)))


@fn("offset_min", [], OFFSET)
def offset_min(c):
    return c.ret(offset_value(c, d.k32(c, -OFFSET_TOTAL_SECONDS_MAX)))


@fn("offset_max", [], OFFSET)
def offset_max(c):
    return c.ret(offset_value(c, d.k32(c, OFFSET_TOTAL_SECONDS_MAX)))


@fn("offset_seconds", [("offset", OFFSET)], "i32")
def offset_seconds(c):
    return c.ret(seconds_of(c))


@fn("offset_negate", [("offset", OFFSET)], OFFSET)
def offset_negate(c):
    return c.ret(offset_value(c, c.neg(seconds_of(c))))


@fn("offset_signum", [("offset", OFFSET)], "i8")
def offset_signum(c):
    s = lambda: seconds_of(c)  # noqa: E731
    return c.ret(
        c.if_(c.gt(s(), d.k32(c, 0)), c.k(1, "i8"), c.if_(c.lt(s(), d.k32(c, 0)), c.k(-1, "i8"), c.k(0, "i8")))
    )


@fn("offset_is_positive", [("offset", OFFSET)], "bool")
def offset_is_positive(c):
    return c.ret(c.gt(seconds_of(c), d.k32(c, 0)))


@fn("offset_is_negative", [("offset", OFFSET)], "bool")
def offset_is_negative(c):
    return c.ret(c.lt(seconds_of(c), d.k32(c, 0)))


@fn("offset_is_zero", [("offset", OFFSET)], "bool")
def offset_is_zero(c):
    return c.ret(c.eq(seconds_of(c), d.k32(c, 0)))


def _add(c, secs, overflow, out_of_range):
    """Statements adding the i64 seconds `secs()` of a signed duration to the parameter `offset` (jiff's
    `checked_add_duration`): `overflow()` when the seconds lie outside the offset bounds, `out_of_range()` when the
    sum does, else the sum is returned."""
    return c.seq(
        c.if_(c.not_(c.in_bounds(secs, "offset_total_seconds")), overflow()),
        c.let("sum", c.add(secs(), c.wrap(seconds_of(c), "i64"))),
        c.if_(c.not_(c.in_bounds(lambda: c.v("sum"), "offset_total_seconds")), out_of_range()),
        c.ret(_seconds(c, "sum")),
    )


def _dur_secs(c):
    return lambda: c.get(c.p("duration"), "secs")


def _neg_secs(c):
    return lambda: c.neg(c.get(c.p("duration"), "secs"))


def _min_secs(c):
    return c.eq(c.get(c.p("duration"), "secs"), d.k64(c, I64_MIN))


@fn("offset_checked_add", [("offset", OFFSET), ("duration", d.SD)], OFFSET, fallible=True)
def offset_checked_add(c):
    return _add(
        c,
        _dur_secs(c),
        lambda: c.fail("offset_overflow_add_signed_duration"),
        lambda: c.fail_bounds("offset_total_seconds"),
    )


@fn("offset_checked_sub", [("offset", OFFSET), ("duration", d.SD)], OFFSET, fallible=True)
def offset_checked_sub(c):
    return c.seq(
        c.if_(_min_secs(c), c.fail("duration_range_unsigned")),
        _add(
            c,
            _neg_secs(c),
            lambda: c.fail("offset_overflow_add_signed_duration"),
            lambda: c.fail_bounds("offset_total_seconds"),
        ),
    )


def _saturated(c, negative):
    """Returns `Offset::MIN` when `negative()` (a bool thunk), else `Offset::MAX`."""
    m = OFFSET_TOTAL_SECONDS_MAX
    return lambda: c.ret(c.if_(negative(), offset_value(c, d.k32(c, -m)), offset_value(c, d.k32(c, m))))


@fn("offset_saturating_add", [("offset", OFFSET), ("duration", d.SD)], OFFSET)
def offset_saturating_add(c):
    saturate = _saturated(c, lambda: d.is_negative(c, lambda: c.p("duration")))
    return _add(c, _dur_secs(c), saturate, saturate)


@fn("offset_saturating_sub", [("offset", OFFSET), ("duration", d.SD)], OFFSET)
def offset_saturating_sub(c):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, whose addition fails and saturates to `MAX`."""
    saturate = _saturated(c, lambda: d.is_positive(c, lambda: c.p("duration")))
    return c.seq(c.if_(_min_secs(c), saturate()), _add(c, _neg_secs(c), saturate, saturate))


def _between(c, a, b):
    """The signed duration from the offset parameter `a` to `b` (`SignedDuration::offset_until`)."""
    diff = c.sub(c.wrap(seconds_of(c, b), "i64"), c.wrap(seconds_of(c, a), "i64"))
    return c.ret(d.sd_value(c, diff, d.k32(c, 0)))


@fn("offset_duration_until", [("offset", OFFSET), ("other", OFFSET)], d.SD)
def offset_duration_until(c):
    return _between(c, "offset", "other")


@fn("offset_duration_since", [("offset", OFFSET), ("other", OFFSET)], d.SD)
def offset_duration_since(c):
    return _between(c, "other", "offset")


@fn("offset_to_signed_duration", [("offset", OFFSET)], d.SD)
def offset_to_signed_duration(c):
    """`SignedDuration::from(Offset)`."""
    return c.ret(d.sd_value(c, c.wrap(seconds_of(c), "i64"), d.k32(c, 0)))


@fn("offset_try_from_signed_duration", [("duration", d.SD)], OFFSET, fallible=True)
def offset_try_from_signed_duration(c):
    """`Offset::try_from(SignedDuration)`: the duration rounded half away from zero to the second (saturating at the
    i64 limits)."""
    s, n = (lambda: c.v("s")), (lambda: c.get(c.p("duration"), "nanos"))
    return c.seq(
        c.let("s", c.get(c.p("duration"), "secs")),
        c.if_(
            c.and_(c.ge(n(), d.k32(c, 500_000_000)), c.ne(s(), d.k64(c, I64_MAX))),
            c.set(s(), c.add(s(), d.k64(c, 1))),
        ),
        c.if_(
            c.and_(c.le(n(), d.k32(c, -500_000_000)), c.ne(s(), d.k64(c, I64_MIN))),
            c.set(s(), c.sub(s(), d.k64(c, 1))),
        ),
        c.if_(c.not_(c.in_bounds(s, "offset_total_seconds")), c.fail("offset_overflow_signed_duration")),
        c.ret(_seconds(c, "s")),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def off(seconds):
    return {"seconds": seconds}


M = OFFSET_TOTAL_SECONDS_MAX
for s in [-1, 19800, M, -M, M + 1, -M - 1, -(2**31)]:
    case("offset_from_seconds", s)
for h in [0, -8, 25, -25, 26, -26, 127]:
    case("offset_from_hours", h)
for name in ["offset_utc", "offset_min", "offset_max"]:
    case(name)

for o in [off(0), off(-34200), off(3661)]:
    for name in ["seconds", "negate", "signum", "is_positive", "is_negative", "is_zero", "to_signed_duration"]:
        case("offset_" + name, o)

SDS = [d.sd(1), d.sd(-1), d.sd(0, 999_999_999), d.sd(M + 1), d.sd(-M - 1), d.SD_MAX, d.SD_MIN]
ARITH = ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]
for o, sds in [(off(M), SDS), (off(-M), SDS), (off(3600), [d.sd(3600, 500_000_000), d.sd(-2 * M), d.sd(I64_MIN)])]:
    for sdur in sds:
        for name in ARITH:
            case("offset_" + name, o, sdur)
for a, b in [(off(M), off(-M)), (off(-M), off(M)), (off(3600), off(-1800))]:
    case("offset_duration_until", a, b)
    case("offset_duration_since", a, b)
for sdur in [
    d.sd(M + 1),
    d.SD_MIN,
    d.SD_MAX,
    d.sd(M, 499_999_999),
    d.sd(M, 500_000_000),
    d.sd(-M, -500_000_000),
    d.sd(-M, -499_999_999),
    d.sd(0, 500_000_000),
    d.sd(-5, -600_000_000),
]:
    case("offset_try_from_signed_duration", sdur)


# --- the oracle (oracle.py) ---

OT = "jiff::tz::Offset"

ORACLE = {
    "offset_from_seconds": OT + "::from_seconds({a0})",
    "offset_from_hours": OT + "::from_hours({a0})",
    "offset_utc": OT + "::UTC",
    "offset_min": OT + "::MIN",
    "offset_max": OT + "::MAX",
    "offset_to_signed_duration": "jiff::SignedDuration::from({O0})",
    "offset_try_from_signed_duration": OT + "::try_from({S0})",
}
for _name in ["seconds", "negate", "signum", "is_positive", "is_negative", "is_zero"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "()"
for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "({S1})"
for _name in ["duration_until", "duration_since"]:
    ORACLE["offset_" + _name] = "{O0}." + _name + "({O1})"

ORACLE_ARGS = {
    OFFSET: ("O", OT + "::from_seconds({seconds}).unwrap()"),
}

ORACLE_ENUM_ARGS = {}

ORACLE_OUT = """
impl Out for jiff::tz::Offset {
    fn out(&self) -> String {
        format!("{{\\"seconds\\":{}}}", self.seconds())
    }
}
"""
