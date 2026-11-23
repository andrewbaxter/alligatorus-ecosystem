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

from . import duration as d
from .civil import DATETIME, TIME, builder_setter, date
from .spec import NANOS_PER_CIVIL_DAY, NANOS_PER_SEC, SECS_PER_CIVIL_DAY, Case, enum, error, fn, fn_named, struct
from .time import dt, time
from .timestamp import TS, ts

UNITS = ["nanosecond", "microsecond", "millisecond", "second", "minute", "hour", "day", "week", "month", "year"]
UNIT = enum("unit", *UNITS)
RANK = {u: i for i, u in enumerate(UNITS)}
PLURAL = {u: u + "s" for u in UNITS}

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
MAXIMUMS_TIMESTAMP = [NANOS_PER_CIVIL_DAY, NANOS_PER_CIVIL_DAY // 1000, NANOS_PER_CIVIL_DAY // 10**6, 86400, 1440, 24]

UNIT_DURATIONS = {
    "nanosecond": (0, 1),
    "microsecond": (0, 1000),
    "millisecond": (0, 1_000_000),
    "second": (1, 0),
    "minute": (60, 0),
    "hour": (3600, 0),
    "day": (SECS_PER_CIVIL_DAY, 0),
    "week": (7 * SECS_PER_CIVIL_DAY, 0),
}

# the int128.py functions of the nanosecond conversions (`sd_nanos`, `sd_from_nanos`)
I128_CALLS = ["i128_from_i64", "i128_to_i64", "i128_add", "i128_mul", "i128_div", "i128_rem"]


def call_result(c, name, *args):
    """The call of the fallible function `name` (one of `f.calls`) as its result union, unmatched (Ctx.call returns
    an error at once; this lets the caller give it jiff's context)."""
    assert name in c.f.calls and fn_named(name).fallible, (c.f.name, name)
    return c.builder.call(c.op("f_" + name), args[0] if len(args) == 1 else c.builder.tuple(*args))


def rank(c, unit):
    return c.call("unit_rank", unit)


def unit_max(c, a, b):
    """The larger of the units `a()` and `b()` (thunks; `unit_rank` in the calls): the first arm cast to the unit
    (`a()` may be read through a borrow)."""
    return c.if_(c.ge(rank(c, a()), rank(c, b())), c.builder.module_builder.as_(a(), c.ty(UNIT)), b())


def k128(c, n):
    return c.call("i128_from_i64", c.k(n, "i64"))


def sd_nanos(c, sd):
    """The i128 nanoseconds of the signed duration `sd()` (a thunk): `SignedDuration::as_nanos`."""
    secs = c.call("i128_mul", c.call("i128_from_i64", c.get(sd(), "secs")), k128(c, NANOS_PER_SEC))
    return c.call("i128_add", secs, c.call("i128_from_i64", c.wrap(c.get(sd(), "nanos"), "i64")))


def sd_from_nanos(c, nanos, out_of_range, done):
    """`SignedDuration::try_from_nanos_i128` of `nanos()` (a thunk): `done(sd)`, or `out_of_range()` when its seconds
    overflow an i64 (the remainder always fits: its `none` arm is the same exit, never taken)."""
    return c.match(
        c.call("i128_to_i64", c.call("i128_div", nanos(), k128(c, NANOS_PER_SEC))),
        [
            (
                "some",
                c.match(
                    c.call("i128_to_i64", c.call("i128_rem", nanos(), k128(c, NANOS_PER_SEC))),
                    [
                        ("some", done(d.sd_value(c, c.v("__secs"), c.wrap(c.v("__sub"), "i32")))),
                        ("none", out_of_range()),
                    ],
                    bind="__sub",
                ),
            ),
            ("none", out_of_range()),
        ],
        bind="__secs",
    )


# --- units ---


@fn("unit_rank", [("unit", UNIT)], "i8")
def unit_rank(c):
    return c.ret(c.match(c.p("unit"), [(u, c.k(RANK[u], "i8")) for u in UNITS]))


@fn("unit_duration", [("unit", UNIT)], d.SD, fallible=True)
def unit_duration(c):
    arms = [(u, c.ret(d.sd_value(c, c.k64(s), c.k32(n)))) for u, (s, n) in UNIT_DURATIONS.items()]
    arms += [(u, c.fail("unit_duration_variable", c.p("unit"))) for u in ["month", "year"]]
    return c.match(c.p("unit"), arms)


# --- rounding ---


@fn(
    "round_mode_round_by_i128",
    [("mode", ROUND_MODE), ("quantity", "i128"), ("increment", "i128")],
    "i128",
    calls=["i128_from_i64", "i128_add", "i128_mul", "i128_div", "i128_rem", "i128_neg", "i128_eq", "i128_lt"],
)
def round_mode_round_by_i128(c):
    """jiff's `RoundMode::round_by_i128` (`increment` >= 1)."""
    q, inc = (lambda: c.p("quantity")), (lambda: c.p("increment"))
    rem, quot = (lambda: c.v("rem")), (lambda: c.v("quot"))
    neg, tie, nearer = (lambda: c.v("neg")), (lambda: c.v("tie")), (lambda: c.v("nearer"))
    yes = lambda: c.k(True, "bool")  # noqa: E731
    odd = lambda: c.not_(c.call("i128_eq", c.call("i128_rem", quot(), k128(c, 2)), k128(c, 0)))  # noqa: E731
    bump = {
        "ceil": lambda: c.not_(neg()),
        "floor": neg,
        "expand": yes,
        "trunc": lambda: c.k(False, "bool"),
        "half_ceil": lambda: c.or_(nearer(), c.and_(tie(), c.not_(neg()))),
        "half_floor": lambda: c.or_(nearer(), c.and_(tie(), neg())),
        "half_expand": lambda: c.or_(nearer(), tie()),
        "half_trunc": nearer,
        "half_even": lambda: c.or_(nearer(), c.and_(tie(), odd())),
    }
    return c.seq(
        c.let("quot", c.call("i128_div", q(), inc())),
        c.let("rem", c.call("i128_rem", q(), inc())),
        c.if_(c.call("i128_eq", rem(), k128(c, 0)), c.ret(q())),
        c.let("neg", c.call("i128_lt", rem(), k128(c, 0))),
        c.let("twice", c.call("i128_add", rem(), rem())),
        c.let("tb", c.if_(neg(), c.call("i128_neg", c.v("twice")), c.v("twice"))),
        c.let("tie", c.call("i128_eq", c.v("tb"), inc())),
        c.let("nearer", c.call("i128_lt", inc(), c.v("tb"))),
        c.if_(
            c.match(c.p("mode"), [(m, bump[m]()) for m in MODES]),
            c.set(quot(), c.call("i128_add", quot(), c.if_(neg(), k128(c, -1), k128(c, 1)))),
        ),
        c.ret(c.call("i128_mul", quot(), inc())),
    )


@fn(
    "round_mode_round_by_duration",
    [("mode", ROUND_MODE), ("quantity", d.SD), ("increment", d.SD)],
    d.SD,
    fallible=True,
    calls=I128_CALLS + ["round_mode_round_by_i128"],
)
def round_mode_round_by_duration(c):
    """jiff's `RoundMode::round_by_duration` (`increment` positive)."""
    rounded = c.call(
        "round_mode_round_by_i128",
        c.p("mode"),
        sd_nanos(c, lambda: c.p("quantity")),
        sd_nanos(c, lambda: c.p("increment")),
    )
    return c.seq(
        c.let("rounded", rounded),
        sd_from_nanos(c, lambda: c.v("rounded"), lambda: c.fail_bounds("signed_duration_seconds"), c.ret),
    )


@fn(
    "round_increment_round",
    [("increment", INCREMENT), ("mode", ROUND_MODE), ("quantity", d.SD)],
    d.SD,
    fallible=True,
    calls=["unit_duration", "round_mode_round_by_duration"],
)
def round_increment_round(c):
    """jiff's `Increment::round`: the quantity rounded to `value * unit.duration()`."""
    k = lambda n: c.k(n, "i64")  # noqa: E731
    return c.seq(
        c.let("dur", c.call("unit_duration", c.get(c.p("increment"), "unit"))),
        c.let("value", c.wrap(c.get(c.p("increment"), "value"), "i64")),
        c.let("total", c.mul(c.wrap(c.get(c.v("dur"), "nanos"), "i64"), c.v("value"))),
        c.let("secs", c.add(c.mul(c.get(c.v("dur"), "secs"), c.v("value")), c.div(c.v("total"), k(NANOS_PER_SEC)))),
        c.let("inc", d.sd_value(c, c.v("secs"), c.wrap(c.rem(c.v("total"), k(NANOS_PER_SEC)), "i32"))),
        c.ret(c.call("round_mode_round_by_duration", c.p("mode"), c.p("quantity"), c.v("inc"))),
    )


# --- increments (jiff's `Increment::for_*`) ---

INCREMENT_PARAMS = [("unit", UNIT), ("value", "i64")]


def _target(c, target):
    return c.enum(ROUND_TARGET, target)


def _increment_ok(c):
    return c.ret(c.new(INCREMENT, unit=c.p("unit"), value=c.wrap(c.p("value"), "i32")))


def _increment_checked(c, target):
    """Fails unless the increment lies within 1..=1_000_000_000 (`b::Increment32::check`)."""
    v = lambda: c.p("value")  # noqa: E731
    out = c.or_(c.lt(v(), c.k(1, "i64")), c.gt(v(), c.k(MAX_INCREMENT, "i64")))
    return c.if_(out, c.fail("round_increment_bounds", _target(c, target)))


def _divides(c, target, unit, must, inclusive):
    """`for_limits`/`for_maximums` of one unit: the increment below (or up to, `inclusive`) `must` and dividing it."""
    v = lambda: c.p("value")  # noqa: E731
    below = c.le(v(), c.k(must, "i64")) if inclusive else c.lt(v(), c.k(must, "i64"))
    divides = c.eq(c.rem(c.k(must, "i64"), v()), c.k(0, "i64"))
    payload = c.new(ROUND_DIVIDE, target=_target(c, target), unit=c.enum(UNIT, unit), must_divide=c.k(must, "i64"))
    return c.seq(
        _increment_checked(c, target),
        c.if_(c.and_(below, divides), _increment_ok(c)),
        c.fail("round_increment_divide", payload),
    )


def _unsupported(c, target):
    return c.fail("round_unit_unsupported", c.new(ROUND_UNIT, target=_target(c, target), unit=c.p("unit")))


def _limits_arms(c, target, limits, inclusive, beyond=None):
    """The arms (one per unit) of a validation by `limits` (by rank); a unit past them is unsupported, or
    `beyond(unit)` (statements)."""
    arms = []
    for u in UNITS:
        if RANK[u] < len(limits):
            arms.append((u, _divides(c, target, u, limits[RANK[u]], inclusive)))
        else:
            arms.append((u, _unsupported(c, target) if beyond is None else beyond(u)))
    return arms


def _increment_fn(target, limits, inclusive, beyond=None):
    @fn("round_increment_for_" + target, INCREMENT_PARAMS, INCREMENT, fallible=True)
    def for_target(c):
        return c.match(c.p("unit"), _limits_arms(c, target, limits, inclusive, beyond and (lambda u: beyond(c, u))))


_increment_fn("span", LIMITS_TIME, False, lambda c, u: c.seq(_increment_checked(c, "span"), _increment_ok(c)))
_increment_fn("datetime", LIMITS_DATETIME, False)
_increment_fn("time", LIMITS_TIME, False)
_increment_fn("timestamp", MAXIMUMS_TIMESTAMP, True)


@fn("round_increment_for_signed_duration", INCREMENT_PARAMS, INCREMENT, fallible=True)
def round_increment_for_signed_duration(c):
    calendar = lambda: c.fail("round_signed_duration_calendar_unit", c.p("unit"))  # noqa: E731
    checked = lambda: c.seq(_increment_checked(c, "signed_duration"), _increment_ok(c))  # noqa: E731
    return c.match(c.p("unit"), [(u, calendar() if RANK[u] > RANK["hour"] else checked()) for u in UNITS])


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


def builder_default(c, struct_name, **more):
    """jiff's `*Round::new()`: rounding to the nanosecond, `HalfExpand`, an increment of 1."""
    fields = dict(smallest=c.enum(UNIT, "nanosecond"), mode=c.enum(ROUND_MODE, "half_expand"))
    return c.new(struct_name, increment=c.k(1, "i64"), **fields, **more)


def builder_setters(prefix, struct_name):
    """The setters `<prefix>_smallest`, `_mode` and `_increment` of a rounding builder."""
    for name, ty in BUILDER_FIELDS:
        builder_setter(prefix + "_" + name, struct_name, [(name, ty)], {name: lambda c, n=name: c.p(n)})


def _builder(target):
    s = struct(builder_name(target), *BUILDER_FIELDS)

    @fn(target + "_round_new", [], s)
    def new(c):
        return c.ret(builder_default(c, s))

    builder_setters(target + "_round", s)


for _t, _ in BUILDERS:
    _builder(_t)


def _options(c):
    return lambda field: c.get(c.p("options"), field)


def _increment(c, target):
    o = _options(c)
    return c.let("inc", c.call("round_increment_for_" + target, o("smallest"), o("increment")))


def _rounded(c, quantity):
    return c.let("rounded", c.call("round_increment_round", c.v("inc"), _options(c)("mode"), quantity))


@fn(
    "signed_duration_round",
    [("duration", d.SD), ("options", builder_name("signed_duration"))],
    d.SD,
    fallible=True,
    calls=["round_increment_for_signed_duration", "round_increment_round"],
)
def signed_duration_round(c):
    o = _options(c)
    result = call_result(c, "round_increment_round", c.v("inc"), o("mode"), c.p("duration"))
    return c.seq(
        _increment(c, "signed_duration"),
        c.match(
            result, [("ok", c.ret(c.v("r"))), ("err", c.fail("round_signed_duration_overflowed", o("smallest")))], "r"
        ),
    )


@fn(
    "timestamp_round",
    [("timestamp", TS), ("options", builder_name("timestamp"))],
    TS,
    fallible=True,
    calls=[
        "round_increment_for_timestamp",
        "round_increment_round",
        "timestamp_as_duration",
        "timestamp_from_duration",
    ],
)
def timestamp_round(c):
    return c.seq(
        _increment(c, "timestamp"),
        _rounded(c, c.call("timestamp_as_duration", c.p("timestamp"))),
        c.ret(c.call("timestamp_from_duration", c.v("rounded"))),
    )


def _time_nanos(c, sd):
    """The i64 nanoseconds of the signed duration `sd()` (a thunk) within a civil day."""
    return c.add(c.mul(c.get(sd(), "secs"), c.k64(NANOS_PER_SEC)), c.wrap(c.get(sd(), "nanos"), "i64"))


@fn(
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
def time_round(c):
    r = lambda: c.v("rounded")  # noqa: E731
    nanos = c.call("signed_duration_from_nanos", c.call("time_to_nanosecond", c.p("time")))
    return c.seq(
        _increment(c, "time"),
        _rounded(c, nanos),
        c.if_(c.eq(c.get(r(), "secs"), c.k64(SECS_PER_CIVIL_DAY)), c.ret(c.call("time_min"))),
        c.ret(c.call("time_nanosecond_to_time", _time_nanos(c, r))),
    )


@fn(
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
def datetime_round(c):
    """jiff's `DateTimeRound::round`, whose rounded days take the sign of the year (0 in year 0)."""
    o = _options(c)
    k = lambda n: c.k64(n)  # noqa: E731
    r = lambda: c.v("rounded")  # noqa: E731
    dt_ = lambda *f: c.get(c.p("datetime"), *f)  # noqa: E731
    year = lambda: dt_("date", "year")  # noqa: E731
    sign = c.if_(c.gt(year(), c.k(0, "i16")), k(1), c.if_(c.lt(year(), c.k(0, "i16")), k(-1), k(0)))
    nanos = c.call("signed_duration_from_nanos", c.call("time_to_nanosecond", dt_("time")))
    added = call_result(
        c, "date_checked_add_days", c.call("date_first_of_month", dt_("date")), c.wrap(c.v("days_len"), "i32")
    )
    return c.seq(
        c.if_(
            c.and_(
                c.match(o("smallest"), [(u, c.k(u == "nanosecond", "bool")) for u in UNITS]),
                c.eq(o("increment"), k(1)),
            ),
            c.ret(c.p("datetime")),
        ),
        _increment(c, "datetime"),
        _rounded(c, nanos),
        c.let("days", c.mul(sign, c.div(c.get(r(), "secs"), k(SECS_PER_CIVIL_DAY)))),
        c.let("rem", d.sd_value(c, c.rem(c.get(r(), "secs"), k(SECS_PER_CIVIL_DAY)), c.get(r(), "nanos"))),
        c.let("time", c.call("time_nanosecond_to_time", _time_nanos(c, lambda: c.v("rem")))),
        c.let("days_len", c.add(c.sub(c.wrap(dt_("date", "day"), "i64"), k(1)), c.v("days"))),
        c.match(
            added,
            [
                ("ok", c.ret(c.call("datetime_from_parts", c.v("date"), c.v("time")))),
                ("err", c.fail("date_add_days_failed")),
            ],
            "date",
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def increment(unit, value):
    return {"unit": unit, "value": value}


def builder(smallest="nanosecond", mode="half_expand", inc=1):
    return {"smallest": smallest, "mode": mode, "increment": inc}


for _u in UNITS:
    case("unit_rank", _u)
for _u in UNIT_DURATIONS:
    case("unit_duration", _u)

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
for _m in MODES:
    for _q, _inc in QUANTITIES:
        case("round_mode_round_by_i128", _m, _q, _inc)
for _m in MODES:
    for _q, _inc in [(d.sd(1, 500_000_000), d.sd(1)), (d.sd(-7, -250_000_000), d.sd(0, 500_000_000))]:
        case("round_mode_round_by_duration", _m, _q, _inc)
for _q, _inc in [(d.sd(-90061, -1), d.sd(3600)), (d.SD_MAX, d.sd(0, 1)), (d.sd(-1, -1), d.sd(604800))]:
    case("round_mode_round_by_duration", "half_even", _q, _inc)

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
for _t in ["span", "datetime", "time", "timestamp", "signed_duration"]:
    for _u in UNITS:
        for _v in (
            INCREMENT_COMMON + INCREMENT_BY_UNIT[_u] + (INCREMENT_TIMESTAMP.get(_u, []) if _t == "timestamp" else [])
        ):
            case("round_increment_for_" + _t, _u, _v)
case("round_increment_for_span", "nanosecond", -1)
for _t in ["span", "signed_duration"]:
    for _u in ["day", "week", "month", "year"]:
        case("round_increment_for_" + _t, _u, MAX_INCREMENT)

for _inc, _m, _q in [
    (increment("nanosecond", 1), "half_expand", d.sd(5, 5)),
    (increment("microsecond", 250), "ceil", d.sd(-3, -123_456_789)),
    (increment("second", 30), "half_even", d.sd(45)),
    (increment("hour", 6), "floor", d.sd(-1)),
    (increment("hour", 1000), "expand", d.sd(1)),
]:
    case("round_increment_round", _inc, _m, _q)

for _t, _ in BUILDERS:
    case(_t + "_round_new")
    for _b in [builder(), builder("hour", "trunc", 3)]:
        case(_t + "_round_smallest", _b, "minute")
        case(_t + "_round_mode", _b, "half_even")
        case(_t + "_round_increment", _b, 15)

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


def _roundings(fn, values, more=(), first_more=()):
    for i, v in enumerate(values):
        for b in ROUNDINGS + list(more) + (ROUNDINGS_ONCE + list(first_more) if i == 0 else []):
            case(fn, v, b)


_roundings(
    "signed_duration_round",
    [d.sd(90061, 500_000_000), d.sd(0), d.sd(-90061, -500_000_000), d.sd(7200), d.SD_MAX, d.SD_MIN],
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
        dt(date(2024, 2, 29), time(12, 30, 45, 123_456_789)),
        dt(date(2024, 12, 31), time(23, 59, 59, 999_999_999)),
        dt(date(9999, 12, 31), time(23, 59, 59, 999_999_999)),
        dt(date(-5, 3, 1), time(18, 0, 0, 0)),
        dt(date(0, 6, 30), time(12, 0, 0, 0)),
        dt(date(-9999, 1, 1), time(13, 0, 0, 0)),
    ],
    more=[builder("day", "ceil")],
    first_more=[builder("day", "floor", 2), builder("day", "half_even")],
)


# --- the oracle (oracle.py) ---

RUST_UNITS = {u: u.capitalize() for u in UNITS}
RUST_MODES = {m: "".join(p.capitalize() for p in m.split("_")) for m in MODES}


def rust_builder(name, b, more=""):
    return "{}::new().smallest(jiff::Unit::{}).mode(jiff::RoundMode::{}).increment({}){}".format(
        name, RUST_UNITS[b["smallest"]], RUST_MODES[b["mode"]], b["increment"], more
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
for _t, _name in BUILDERS:
    _p = "{" + BUILDER_PREFIX[_t] + "0}"
    ORACLE[_t + "_round_new"] = _name + "::new()"
    ORACLE[_t + "_round_smallest"] = _p + ".smallest(jiff::Unit::{U1})"
    ORACLE[_t + "_round_mode"] = _p + ".mode(jiff::RoundMode::{M1})"
    ORACLE[_t + "_round_increment"] = _p + ".increment({a1})"

ORACLE_ARGS = {
    INCREMENT: ("RI", lambda a: [RUST_UNITS[a["unit"]], a["value"]]),
}
for _t, _name in BUILDERS:
    ORACLE_ARGS[builder_name(_t)] = (BUILDER_PREFIX[_t], lambda b, n=_name: rust_builder(n, b))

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
    unit_of = {PLURAL[u]: u for u in UNITS}
    unit_of.update({u: u for u in UNITS})
    target_of = {TARGET_TEXT.get(t, t.replace("_", " ")): t for t in TARGETS}
    m = re.match(r"failed rounding ([a-z ]+): (.*)$", text)
    if m:
        target, rest = target_of[m.group(1)], m.group(2)
        if rest.startswith("parameter 'rounding increment' is not in the required range of 1..=1000000000"):
            return ["round_increment_bounds", target]
        u = re.match(r"rounding to '([a-z]+)' is not supported", rest)
        if u:
            return ["round_unit_unsupported", {"target": target, "unit": unit_of[u.group(1)]}]
        u = re.match(r"increment for rounding to '([a-z]+)' must (?:divide into `(\d+)` evenly|be equal to `1`)", rest)
        assert u, text
        must = int(u.group(2)) if u.group(2) else 2
        return ["round_increment_divide", {"target": target, "unit": unit_of[u.group(1)], "must_divide": must}]
    m = re.match(r"rounding `jiff::SignedDuration` failed because the smallest unit provided, '([a-z]+)'", text)
    if m:
        return ["round_signed_duration_calendar_unit", unit_of[m.group(1)]]
    m = re.match(r"rounding signed duration to nearest ([a-z]+) resulted in a value outside", text)
    if m:
        return ["round_signed_duration_overflowed", unit_of[m.group(1)]]
    if text.startswith("failed to add days to date"):
        return ["date_add_days_failed", None]
    return None
