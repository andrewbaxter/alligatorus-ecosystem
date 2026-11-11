"""Timestamps (jiff timestamp.rs over jiff-core timestamp.rs), and the conversions between an offset, a timestamp and a
civil datetime (jiff-core tz/offset.rs `to_datetime`/`to_timestamp`, jiff-core civil/time.rs `TimeSecond`).

The civil-day-second helpers are `ts_`-prefixed (`ts_time_from_second`, `ts_time_to_second`): time.py owns the
`time_*` names."""

from . import duration as d
from .civil import DATETIME, TIME
from .offset import OFFSET
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOS_PER_SEC,
    OFFSET_TOTAL_SECONDS_MAX,
    SECS_PER_CIVIL_DAY,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    error,
    fn,
    struct,
)

TS = struct("timestamp", ("second", "i64"), ("nanosecond", "i32"))

# a datetime with the offset (the payload) lies outside the timestamp bounds (jiff's context over the bounds error)
error("offset_convert_datetime_to_timestamp", OFFSET)
# adding a signed duration to a timestamp overflowed the signed duration (before the timestamp bounds are checked)
error("timestamp_overflow_add_duration")

# jiff-core's shift making every (timestamp + offset) second positive for its unsigned day split
DAY_SHIFT = 30 * 146097
SEC_SHIFT = DAY_SHIFT * SECS_PER_CIVIL_DAY


def ts_value(c, second, nanosecond):
    return c.new(TS, second=second, nanosecond=nanosecond)


def ts_min(c):
    return ts_value(c, d.k64(c, UNIX_EPOCH_SECONDS_MIN), d.k32(c, 0))


def ts_max(c):
    return ts_value(c, d.k64(c, UNIX_EPOCH_SECONDS_MAX), d.k32(c, NANOS_PER_SEC - 1))


def as_duration(c, t):
    """The timestamp `t()` (a thunk) as a signed duration (`Timestamp::as_duration`)."""
    return d.sd_value(c, c.get(t(), "second"), c.get(t(), "nanosecond"))


def _ts(c, name="timestamp"):
    return lambda: c.p(name)


def _dur(c):
    return lambda: c.p("duration")


def ts_parts(c, s, n, out_of_range):
    """Statements validating the locals `s` (i64 seconds) and `n` (i32 nanoseconds, `|n| < 10^9`) as a timestamp
    (jiff-core `Timestamp::new` after its nanosecond check): `out_of_range()` leaves when they lie outside the
    timestamp bounds; then they're given one sign."""
    sv, nv = (lambda: c.v(s)), (lambda: c.v(n))
    return c.seq(
        c.if_(c.not_(c.in_bounds(sv, "unix_epoch_seconds")), out_of_range()),
        c.if_(c.and_(c.eq(sv(), d.k64(c, UNIX_EPOCH_SECONDS_MIN)), c.lt(nv(), d.k32(c, 0))), out_of_range()),
        d.balance(c, s, n),
    )


def _fail_seconds(c):
    return c.fail_bounds("unix_epoch_seconds")


# --- civil-day seconds (jiff-core civil/time.rs) ---


@fn("ts_time_from_second", [("second", "i32")], TIME)
def ts_time_from_second(c):
    """`TimeSecond::to_time`: the time `second` seconds (in a civil day) after midnight."""
    s = lambda: c.p("second")  # noqa: E731
    m = c.rem(s(), d.k32(c, 3600))
    return c.ret(
        c.new(
            TIME,
            hour=c.wrap(c.div(s(), d.k32(c, 3600)), "i8"),
            minute=c.wrap(c.div(m, d.k32(c, 60)), "i8"),
            second=c.wrap(c.rem(s(), d.k32(c, 60)), "i8"),
            subsec_nanosecond=d.k32(c, 0),
        )
    )


@fn("ts_time_to_second", [("time", TIME)], "i32")
def ts_time_to_second(c):
    """`Time::to_second`: the seconds from midnight to the time (its subsecond part dropped)."""
    t = lambda f: c.wrap(c.get(c.p("time"), f), "i32")  # noqa: E731
    hours = c.mul(t("hour"), d.k32(c, 3600))
    return c.ret(c.add(c.add(hours, c.mul(t("minute"), d.k32(c, 60))), t("second")))


# --- offsets and datetimes (jiff-core tz/offset.rs) ---


@fn(
    "offset_to_datetime",
    [("offset", OFFSET), ("timestamp", TS)],
    DATETIME,
    calls=["date_from_unix_epoch_day", "ts_time_from_second"],
)
def offset_to_datetime(c):
    t = _ts(c)
    day, sec, nano = (lambda: c.v("day")), (lambda: c.v("sec")), (lambda: c.v("nano"))
    shifted = c.add(c.add(c.get(t(), "second"), c.wrap(c.get(c.p("offset"), "seconds"), "i64")), d.k64(c, SEC_SHIFT))
    hms = lambda f: c.get(c.v("hms"), f)  # noqa: E731
    return c.seq(
        c.let("pos", shifted),
        c.let("day", c.wrap(c.div(c.v("pos"), d.k64(c, SECS_PER_CIVIL_DAY)), "i32")),
        c.let("sec", c.wrap(c.rem(c.v("pos"), d.k64(c, SECS_PER_CIVIL_DAY)), "i32")),
        c.let("nano", c.get(t(), "nanosecond")),
        c.if_(
            c.lt(nano(), d.k32(c, 0)),
            c.seq(
                c.if_(
                    c.gt(sec(), d.k32(c, 0)),
                    c.set(sec(), c.sub(sec(), d.k32(c, 1))),
                    c.seq(
                        c.set(day(), c.sub(day(), d.k32(c, 1))),
                        c.set(sec(), c.add(sec(), d.k32(c, SECS_PER_CIVIL_DAY - 1))),
                    ),
                ),
                c.set(nano(), c.add(nano(), d.k32(c, NANOS_PER_SEC))),
            ),
        ),
        c.set(day(), c.sub(day(), d.k32(c, DAY_SHIFT))),
        c.let("hms", c.call("ts_time_from_second", sec())),
        c.ret(
            c.new(
                DATETIME,
                date=c.call("date_from_unix_epoch_day", day()),
                time=c.new(
                    TIME, hour=hms("hour"), minute=hms("minute"), second=hms("second"), subsec_nanosecond=nano()
                ),
            )
        ),
    )


@fn(
    "offset_to_timestamp",
    [("offset", OFFSET), ("datetime", DATETIME)],
    TS,
    fallible=True,
    calls=["date_to_unix_epoch_day", "ts_time_to_second"],
)
def offset_to_timestamp(c):
    dt = lambda *f: c.get(c.p("datetime"), *f)  # noqa: E731
    sec, nano = (lambda: c.v("sec")), (lambda: c.v("nano"))
    days = c.mul(c.wrap(c.call("date_to_unix_epoch_day", dt("date")), "i64"), d.k64(c, SECS_PER_CIVIL_DAY))
    return c.seq(
        c.let("sec", c.add(days, c.wrap(c.call("ts_time_to_second", dt("time")), "i64"))),
        c.let("nano", dt("time", "subsec_nanosecond")),
        c.set(sec(), c.sub(sec(), c.wrap(c.get(c.p("offset"), "seconds"), "i64"))),
        c.if_(
            c.and_(c.lt(sec(), d.k64(c, 0)), c.ne(nano(), d.k32(c, 0))),
            c.seq(c.set(sec(), c.add(sec(), d.k64(c, 1))), c.set(nano(), c.sub(nano(), d.k32(c, NANOS_PER_SEC)))),
        ),
        c.if_(
            c.not_(c.in_bounds(sec, "unix_epoch_seconds")),
            c.fail("offset_convert_datetime_to_timestamp", c.p("offset")),
        ),
        c.ret(ts_value(c, sec(), nano())),
    )


@fn("timestamp_to_datetime", [("timestamp", TS), ("offset", OFFSET)], DATETIME, calls=["offset_to_datetime"])
def timestamp_to_datetime(c):
    """jiff-core's `Timestamp::to_datetime` (jiff reaches it through `Offset::to_datetime`)."""
    return c.ret(c.call("offset_to_datetime", c.p("offset"), c.p("timestamp")))


# --- construction ---


@fn("timestamp_new", [("second", "i64"), ("nanosecond", "i32")], TS, fallible=True)
def timestamp_new(c):
    return c.seq(
        c.let("s", c.p("second")),
        c.check("s", "unix_epoch_seconds"),
        c.let("n64", c.wrap(c.p("nanosecond"), "i64")),
        c.check("n64", "signed_subsec_nanosecond"),
        c.let("n", c.p("nanosecond")),
        ts_parts(c, "s", "n", lambda: _fail_seconds(c)),
        c.ret(ts_value(c, c.v("s"), c.v("n"))),
    )


@fn("timestamp_unix_epoch", [], TS)
def timestamp_unix_epoch(c):
    return c.ret(ts_value(c, d.k64(c, 0), d.k32(c, 0)))


@fn("timestamp_min", [], TS)
def timestamp_min(c):
    return c.ret(ts_min(c))


@fn("timestamp_max", [], TS)
def timestamp_max(c):
    return c.ret(ts_max(c))


@fn("timestamp_from_second", [("second", "i64")], TS, fallible=True)
def timestamp_from_second(c):
    return c.seq(
        c.let("s", c.p("second")), c.check("s", "unix_epoch_seconds"), c.ret(ts_value(c, c.v("s"), d.k32(c, 0)))
    )


def _from_units(c, name, bound, per_sec):
    """`Timestamp::from_<unit>` for the i64 parameter `name` (checked against `bound`) of `per_sec` to the second."""
    x = lambda: c.v("x")  # noqa: E731
    nanos = c.mul(c.wrap(c.rem(x(), d.k64(c, per_sec)), "i32"), d.k32(c, NANOS_PER_SEC // per_sec))
    return c.seq(c.let("x", c.p(name)), c.check("x", bound), c.ret(ts_value(c, c.div(x(), d.k64(c, per_sec)), nanos)))


@fn("timestamp_from_millisecond", [("millisecond", "i64")], TS, fallible=True)
def timestamp_from_millisecond(c):
    return _from_units(c, "millisecond", "unix_epoch_milliseconds", 1000)


@fn("timestamp_from_microsecond", [("microsecond", "i64")], TS, fallible=True)
def timestamp_from_microsecond(c):
    return _from_units(c, "microsecond", "unix_epoch_microseconds", 1_000_000)


@fn("timestamp_from_nanosecond", [("nanosecond", "i128")], TS, fallible=True, calls=d.I128_SPLIT)
def timestamp_from_nanosecond(c):
    def done(secs, rem):
        return c.seq(
            c.let("s", secs),
            c.check("s", "unix_epoch_seconds"),
            c.let("n", c.wrap(rem, "i32")),
            c.if_(
                c.and_(c.eq(c.v("s"), d.k64(c, UNIX_EPOCH_SECONDS_MIN)), c.lt(c.v("n"), d.k32(c, 0))), _fail_seconds(c)
            ),
            c.ret(ts_value(c, c.v("s"), c.v("n"))),
        )

    return d.i128_split(c, "nanosecond", NANOS_PER_SEC, lambda: c.fail("unix_epoch_nanoseconds"), done)


@fn("timestamp_from_duration", [("duration", d.SD)], TS, fallible=True, calls=["timestamp_new"])
def timestamp_from_duration(c):
    return c.ret(c.call("timestamp_new", c.get(c.p("duration"), "secs"), c.get(c.p("duration"), "nanos")))


# --- accessors ---


@fn("timestamp_as_second", [("timestamp", TS)], "i64")
def timestamp_as_second(c):
    return c.ret(c.get(c.p("timestamp"), "second"))


def _as_units(c, per_sec):
    t = _ts(c)
    sub = c.wrap(c.div(c.get(t(), "nanosecond"), d.k32(c, NANOS_PER_SEC // per_sec)), "i64")
    return c.ret(c.add(c.mul(c.get(t(), "second"), d.k64(c, per_sec)), sub))


@fn("timestamp_as_millisecond", [("timestamp", TS)], "i64")
def timestamp_as_millisecond(c):
    return _as_units(c, 1000)


@fn("timestamp_as_microsecond", [("timestamp", TS)], "i64")
def timestamp_as_microsecond(c):
    return _as_units(c, 1_000_000)


@fn("timestamp_as_nanosecond", [("timestamp", TS)], "i128", calls=d.I128_TOTALS)
def timestamp_as_nanosecond(c):
    t = _ts(c)
    sub = lambda: c.wrap(c.get(t(), "nanosecond"), "i64")  # noqa: E731
    return c.ret(d.i128_total(c, lambda: c.get(t(), "second"), sub, NANOS_PER_SEC))


@fn("timestamp_subsec_nanosecond", [("timestamp", TS)], "i32")
def timestamp_subsec_nanosecond(c):
    return c.ret(c.get(c.p("timestamp"), "nanosecond"))


@fn("timestamp_subsec_microsecond", [("timestamp", TS)], "i32")
def timestamp_subsec_microsecond(c):
    return c.ret(c.div(c.get(c.p("timestamp"), "nanosecond"), d.k32(c, 1000)))


@fn("timestamp_subsec_millisecond", [("timestamp", TS)], "i32")
def timestamp_subsec_millisecond(c):
    return c.ret(c.div(c.get(c.p("timestamp"), "nanosecond"), d.k32(c, 1_000_000)))


@fn("timestamp_as_duration", [("timestamp", TS)], d.SD)
def timestamp_as_duration(c):
    return c.ret(as_duration(c, _ts(c)))


@fn("timestamp_signum", [("timestamp", TS)], "i8")
def timestamp_signum(c):
    return c.ret(d.signum_of(c, lambda: as_duration(c, _ts(c))))


@fn("timestamp_is_zero", [("timestamp", TS)], "bool")
def timestamp_is_zero(c):
    t = _ts(c)
    return c.ret(c.and_(c.eq(c.get(t(), "second"), d.k64(c, 0)), c.eq(c.get(t(), "nanosecond"), d.k32(c, 0))))


# --- arithmetic ---


def _add(c, b, overflow, out_of_range):
    """Statements adding the signed duration `b()` to the parameter `timestamp` (jiff's `checked_add_duration`):
    `overflow()` when the signed duration sum overflows, `out_of_range()` when the sum isn't a timestamp, else the
    sum is returned."""
    done = lambda: c.seq(  # noqa: E731
        ts_parts(c, "__ss", "__sn", out_of_range), c.ret(ts_value(c, c.v("__ss"), c.v("__sn")))
    )
    return d.sd_add(c, lambda: as_duration(c, _ts(c)), b, overflow, done)


def _min_secs(c):
    return d.secs_is_min(c, _dur(c))


@fn("timestamp_checked_add", [("timestamp", TS), ("duration", d.SD)], TS, fallible=True)
def timestamp_checked_add(c):
    return _add(c, _dur(c), lambda: c.fail("timestamp_overflow_add_duration"), lambda: _fail_seconds(c))


@fn("timestamp_checked_sub", [("timestamp", TS), ("duration", d.SD)], TS, fallible=True)
def timestamp_checked_sub(c):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, which it can't add."""
    neg = lambda: d.sd_neg(c, _dur(c))  # noqa: E731
    return c.seq(
        c.if_(_min_secs(c), c.fail("duration_range_unsigned")),
        _add(c, neg, lambda: c.fail("timestamp_overflow_add_duration"), lambda: _fail_seconds(c)),
    )


def _saturated(c, negative):
    """Returns `Timestamp::MIN` when `negative()` (a bool thunk), else `Timestamp::MAX`."""
    return lambda: c.ret(c.if_(negative(), ts_min(c), ts_max(c)))


@fn("timestamp_saturating_add", [("timestamp", TS), ("duration", d.SD)], TS)
def timestamp_saturating_add(c):
    saturate = _saturated(c, lambda: d.is_negative(c, _dur(c)))
    return _add(c, _dur(c), saturate, saturate)


@fn("timestamp_saturating_sub", [("timestamp", TS), ("duration", d.SD)], TS)
def timestamp_saturating_sub(c):
    """jiff negates `SignedDuration::MIN` into an unsigned duration, whose addition fails and saturates to `MAX`."""
    saturate = _saturated(c, lambda: d.is_positive(c, _dur(c)))
    return c.seq(c.if_(_min_secs(c), saturate()), _add(c, lambda: d.sd_neg(c, _dur(c)), saturate, saturate))


def _between(c, a, b):
    """The signed duration from the timestamp parameter `a` to `b` (`SignedDuration::timestamp_until`: never
    overflows)."""
    ta, tb = _ts(c, a), _ts(c, b)
    neg_a = lambda: d.sd_value(c, c.neg(c.get(ta(), "second")), c.neg(c.get(ta(), "nanosecond")))  # noqa: E731
    return d.sd_add(c, lambda: as_duration(c, tb), neg_a, None, lambda: c.ret(d.sd_sum(c)))


@fn("timestamp_duration_until", [("timestamp", TS), ("other", TS)], d.SD)
def timestamp_duration_until(c):
    return _between(c, "timestamp", "other")


@fn("timestamp_duration_since", [("timestamp", TS), ("other", TS)], d.SD)
def timestamp_duration_since(c):
    return _between(c, "other", "timestamp")


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def ts(second, nanosecond=0):
    """A timestamp argument: one sign (the oracle builds it with `new`, which would rebalance it)."""
    assert second == 0 or nanosecond == 0 or (second < 0) == (nanosecond < 0), (second, nanosecond)
    return {"second": second, "nanosecond": nanosecond}


def time(h, m, s, ns=0):
    return {"hour": h, "minute": m, "second": s, "subsec_nanosecond": ns}


def datetime(y, mo, dd, h, mi, s, ns=0):
    return {"date": {"year": y, "month": mo, "day": dd}, "time": time(h, mi, s, ns)}


SMIN, SMAX = UNIX_EPOCH_SECONDS_MIN, UNIX_EPOCH_SECONDS_MAX
TS_MIN, TS_MAX = ts(SMIN), ts(SMAX, NANOS_PER_SEC - 1)

for s in [0, 59, 3661, 86399]:
    case("ts_time_from_second", s)
for t in [time(0, 0, 1, 5), time(23, 59, 59, 999_999_999)]:
    case("ts_time_to_second", t)

for args in [
    (0, -123_000_000),
    (1, -123_000_000),
    (-1, 123_000_000),
    (-1, -123_000_000),
    (0, 1_000_000_000),
    (-1, -(2**31)),
    (SMIN, 0),
    (SMIN, -1),
    (SMIN, 1),
    (SMIN - 1, 1),
    (SMAX, 999_999_999),
    (SMAX + 1, -1),
    (I64_MIN, 0),
]:
    case("timestamp_new", *args)
for name in ["timestamp_unix_epoch", "timestamp_min", "timestamp_max"]:
    case(name)
for s in [-1, SMIN, SMAX + 1, I64_MIN]:
    case("timestamp_from_second", s)
for ms in [-1999, SMIN * 1000, SMAX * 1000 + 1, I64_MIN]:
    case("timestamp_from_millisecond", ms)
for us in [-1_999_999, SMAX * 10**6, SMIN * 10**6 - 1]:
    case("timestamp_from_microsecond", us)
TS_NANOS_MIN, TS_NANOS_MAX = SMIN * NANOS_PER_SEC, SMAX * NANOS_PER_SEC + NANOS_PER_SEC - 1
for ns in [
    0,
    -1,
    1_700_000_000_123_456_789,
    -1_234_567_890_123,
    TS_NANOS_MIN,
    TS_NANOS_MIN - 1,
    TS_NANOS_MAX,
    TS_NANOS_MAX + 1,
    I64_MAX * NANOS_PER_SEC,
    (I64_MAX + 1) * NANOS_PER_SEC,
    I64_MIN * NANOS_PER_SEC - NANOS_PER_SEC,
    2**127 - 1,
    -(2**127) + 1,
]:
    case("timestamp_from_nanosecond", ns)
for sdur in [d.sd(-5, -5), d.sd(SMIN, -1), d.SD_MAX]:
    case("timestamp_from_duration", sdur)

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
    for t in stamps:
        for name in names:
            case("timestamp_" + name, t)

ARITH = ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]
SDS = [d.sd(0, 1), d.sd(SMAX - SMIN, 999_999_999), d.sd(SMIN - SMAX, -999_999_999), d.SD_MAX, d.SD_MIN]
for t, sds in [
    (TS_MIN, SDS + [d.sd(0, -1)]),
    (TS_MAX, SDS),
    (ts(1, 1), [d.sd(-1, -500_000_000), d.sd(I64_MIN)]),
    (ts(-1, -1), [d.sd(1, 999_999_999)]),
]:
    for sdur in sds:
        for name in ARITH:
            case("timestamp_" + name, t, sdur)
for a, b in [(TS_MIN, TS_MAX), (TS_MAX, TS_MIN), (ts(5, 1), ts(4, 2))]:
    case("timestamp_duration_until", a, b)
    case("timestamp_duration_since", a, b)

M = OFFSET_TOTAL_SECONDS_MAX
OFFSETS = [{"seconds": x} for x in [0, -5400, M, -M]]
for t in [ts(-1800), ts(-1799, -999_999_877), ts(86399, 999_999_999), ts(-86401, -1), ts(0, -1), TS_MIN, TS_MAX]:
    for o in OFFSETS:
        case("offset_to_datetime", o, t)
for t, o in [(TS_MIN, {"seconds": -M}), (ts(1_700_000_000, 5), {"seconds": 19800})]:
    case("timestamp_to_datetime", t, o)

for dt in [
    datetime(1969, 12, 31, 23, 30, 0, 123),
    datetime(2024, 2, 29, 12, 34, 56, 789_000_000),
    datetime(-9999, 1, 1, 1, 0, 0),
    datetime(9999, 12, 31, 22, 0, 0),
    datetime(1, 1, 1, 0, 0, 0, 1),
]:
    for o in OFFSETS:
        case("offset_to_timestamp", o, dt)


# --- the oracle (oracle.py) ---

TST = "jiff::Timestamp"
DT1 = (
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
    "offset_to_timestamp": "{O0}.to_timestamp(" + DT1 + ")",
    "timestamp_to_datetime": (
        "ts_dt_core(jiff_core::Timestamp::new({a0[second]}, {a0[nanosecond]}).unwrap()"
        ".to_datetime(jiff_core::tz::Offset::from_seconds({a1[seconds]}).unwrap()))"
    ),
    "timestamp_new": TST + "::new({a0}, {a1})",
    "timestamp_unix_epoch": TST + "::UNIX_EPOCH",
    "timestamp_min": TST + "::MIN",
    "timestamp_max": TST + "::MAX",
    "timestamp_from_duration": TST + "::from_duration({S0})",
    "timestamp_from_nanosecond": TST + "::from_nanosecond({a0}i128)",
}
for _name in ["from_second", "from_millisecond", "from_microsecond"]:
    ORACLE["timestamp_" + _name] = TST + "::" + _name + "({a0})"
for _name in UNARY:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "()"
for _name in ["checked_add", "checked_sub"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({S1})"
for _name in ["saturating_add", "saturating_sub"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({S1}).unwrap()"
for _name in ["duration_until", "duration_since"]:
    ORACLE["timestamp_" + _name] = "{T0}." + _name + "({T1})"

ORACLE_ARGS = {
    TS: ("T", TST + "::new({second}, {nanosecond}).unwrap()"),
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
