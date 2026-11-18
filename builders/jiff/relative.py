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

from . import civil as cv
from . import duration as d
from . import round as r
from . import span as sp
from . import time as tm
from .civil import DATE, DATETIME, TIME
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOS_PER_CIVIL_DAY,
    NANOS_PER_SEC,
    SECS_PER_CIVIL_DAY,
    BOUND,
    Case,
    enum,
    error,
    fn,
    option,
    struct,
    struct_named,
)
from .timestamp import TS

SPAN, UNIT, RANK, FIELDS = sp.SPAN, r.UNIT, r.RANK, sp.FIELDS
ROUND_BUILDER = sp.ROUND_BUILDER
CALENDAR = ["years", "months", "weeks", "days"]
TIME_FIELDS = [f for f, _, _ in FIELDS if f not in CALENDAR]

REL = enum("span_relative_to", ("civil", DATETIME), "days_are_24_hours")
RELATIVE_CIVIL = struct("relative_civil", ("datetime", DATETIME), ("timestamp", TS))
# jiff's `RelativeSpan` of a civil reference: the balanced span between `start` and `end`
RELATIVE_SPAN = struct("relative_span", ("span", SPAN), ("start", RELATIVE_CIVIL), ("end", RELATIVE_CIVIL))
NUDGE = struct("span_nudge", ("span", SPAN), ("rounded_relative_end", d.SD), ("grew_big_unit", "bool"))
# `unit_start_and_end`'s pair of durations (the reference plus a span, and plus the span with one unit more)
UNIT_START_END = struct("span_unit_start_end", ("start", d.SD), ("end", d.SD))
# jiff's `(Time, Span)` of `Time::overflowing_add` and `(Time, SignedDuration)` of `overflowing_add_duration`
TIME_SPAN_OVERFLOW = struct("time_span_overflow", ("time", TIME), ("span", SPAN))
TIME_DURATION_OVERFLOW = struct("time_duration_overflow", ("time", TIME), ("duration", d.SD))
DIFFERENCES = [("date", DATE), ("datetime", DATETIME), ("time", TIME)]
DIFFERENCE = {t: struct(t + "_difference", (t, ty), ("round", ROUND_BUILDER)) for t, ty in DIFFERENCES}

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


def _of(c, local):
    return lambda *f: c.get(c.v(local), *f)


def _pf(c, param):
    return lambda *f: c.get(c.p(param), *f)


def _unit(c, u):
    return c.enum(UNIT, u)


def _rank(c, unit):
    return r.rank(c, unit)


def _rank_cmp(c, op, unit, u):
    """A bool: the rank of the unit `unit` (an expression) compared (`op`, a Ctx comparison) with the unit `u`'s."""
    return op(_rank(c, unit), c.k(RANK[u], "i8"))


def _sign_of(c, x, prim):
    """The sign (an i8: -1, 0, 1) of the `prim` value `x()` (a thunk)."""
    return c.if_(c.gt(x(), c.k(0, prim)), c.k(1, "i8"), c.if_(c.lt(x(), c.k(0, prim)), c.k(-1, "i8"), c.k(0, "i8")))


def _ctx(c, local, call, variant, payload=None):
    """Binds `local` to the value of the fallible call `call` (round.call_result's union), failing with the error
    `variant` (jiff's context) when it fails."""
    m = c.fresh("ctx")
    arms = [("ok", c.v(m)), ("err", c.fail(variant, payload() if payload else None))]
    return c.let(local, c.match(call, arms, bind=m))


def _all_zero(c, s, fields):
    out = None
    for f in fields:
        z = c.eq(s(f), c.k(0, sp.PRIM_OF[f]))
        out = z if out is None else c.and_(out, z)
    return out


def _signed(c, s, field):
    """The signed value (an i64) of the span `s`'s field `field` (`s` reads a field)."""
    return c.mul(c.wrap(s("sign"), "i64"), c.wrap(s(field), "i64"))


def _cmp_sd(c, a, b):
    """The ordering (an i8) of the signed durations `a()`, `b()` (thunks)."""
    lt = c.or_(
        c.lt(c.get(a(), "secs"), c.get(b(), "secs")),
        c.and_(c.eq(c.get(a(), "secs"), c.get(b(), "secs")), c.lt(c.get(a(), "nanos"), c.get(b(), "nanos"))),
    )
    eq = c.and_(c.eq(c.get(a(), "secs"), c.get(b(), "secs")), c.eq(c.get(a(), "nanos"), c.get(b(), "nanos")))
    return c.if_(lt, c.k(-1, "i8"), c.if_(eq, c.k(0, "i8"), c.k(1, "i8")))


def _sd_sign(c, x):
    return d.signum_of(c, x)


def _date_cmp(c, a, b):
    """The ordering (an i8) of the dates `a(f)`, `b(f)` (field readers)."""
    out = c.k(0, "i8")
    for f, p in reversed([("year", "i16"), ("month", "i8"), ("day", "i8")]):
        out = c.if_(c.lt(a(f), b(f)), c.k(-1, "i8"), c.if_(c.gt(a(f), b(f)), c.k(1, "i8"), out))
    return out


def _date_eq(c, a, b):
    return c.and_(c.and_(c.eq(a("year"), b("year")), c.eq(a("month"), b("month"))), c.eq(a("day"), b("day")))


def _time_eq(c, a, b):
    out = None
    for f in ["hour", "minute", "second", "subsec_nanosecond"]:
        z = c.eq(a(f), b(f))
        out = z if out is None else c.and_(out, z)
    return out


def _k128(c, n):
    return c.call("i128_from_i64", c.k64(n))


def _div_euclid128(c, x, m, q, rr):
    """Statements binding the i128 locals `q` and `rr` to `x().div_euclid(m)` and `x().rem_euclid(m)` (`m` > 0, an
    i64 constant), to splice into the statements using them (a `seq` scopes its `let`s)."""
    return [
        c.let(q, c.call("i128_div", x(), _k128(c, m))),
        c.let(rr, c.call("i128_rem", x(), _k128(c, m))),
        c.if_(
            c.call("i128_lt", c.v(rr), _k128(c, 0)),
            c.seq(
                c.set(c.v(q), c.call("i128_sub", c.v(q), _k128(c, 1))),
                c.set(c.v(rr), c.call("i128_add", c.v(rr), _k128(c, m))),
            ),
        ),
    ]


DIV_EUCLID_CALLS = ["i128_from_i64", "i128_div", "i128_rem", "i128_lt", "i128_sub", "i128_add"]


def _round_default(c, mode, smallest, largest=None):
    """A `SpanRound::new()` with the mode and smallest unit (variant names) set, and the largest unit (an
    expression) when given."""
    lo = c.none(option(UNIT)) if largest is None else c.some(option(UNIT), largest)
    return c.new(
        ROUND_BUILDER,
        largest=lo,
        smallest=_unit(c, smallest),
        mode=c.enum(r.ROUND_MODE, mode),
        increment=c.k64(1),
        days_are_24_hours=c.k(False, "bool"),
    )


def _round_d24(c, o):
    """The rounding builder read by `o` with `days_are_24_hours` set (jiff's relative reference replaced by it)."""
    kept = {n: o(n) for n in ["largest", "smallest", "mode", "increment"]}
    return c.new(ROUND_BUILDER, days_are_24_hours=c.k(True, "bool"), **kept)


# --- kinds of relative reference (jiff's `Relative`: civil here, zoned in zoned_relative.py) ---

# A kind of relative reference, over which the helpers and span methods below are factories (`kind` their first
# parameter): `names` maps a civil function's name (and `span_to_duration_civil_failed`, an error variant) to the
# kind's (None: the kind has no such function, as the zoned kind has no `relative_civil_new`; absent: the same); `ref`
# is the reference's type in the helpers (the civil one is `relative_civil`); `rspan` the relative span's struct;
# `param` the span methods' `relative` parameter type; `by_relative(c, unit, invariant, body)` is
# `SpanRelativeTo::to_relative(unit())`: `invariant()` (statements) where the reference resolves to the invariant
# forms, else `body(start_stmt, start)` (a list of statements), where `start_stmt(variant=None)` makes the statement
# binding the reference (failing with the error `variant` when given, the kind's conversion error) and `start()`
# reads it; `nudge(c, inc, largest, calendar, invariant)` chooses the nudge of `Relative::round` (`calendar` and
# `invariant` the two nudge calls, `inc` the increment reader, `largest` the largest unit thunk); `round_calls` are
# the extra functions that choice calls; `keep(c, x)` is the relative span's copy of the reference `x` (a parameter:
# the zoned one's is cloned, jiff's `Relative::Zoned` holding a borrow), calling `keep_calls`.
RelativeKind = namedtuple(
    "RelativeKind", ["names", "ref", "rspan", "param", "by_relative", "nudge", "round_calls", "keep", "keep_calls"]
)


def kind_name(kind, name):
    """The kind's name of the civil name `name`."""
    return kind.names.get(name, name)


def kind_calls(kind, calls):
    """The callee list `calls` (civil names) in the kind's names, without those the kind lacks."""
    return [kind_name(kind, n) for n in calls if kind_name(kind, n) is not None]


def _by_relative(c, unit, invariant, body):
    """The civil kind's `by_relative`: `invariant()` for `days_are_24_hours` (span.py's forms with
    `days_are_24_hours` true fail for years and months as jiff does) and for a civil reference with `unit` below
    days, the body over the civil reference (`relative_civil_new` of the datetime) otherwise."""
    dt = lambda: c.v("__rel")  # noqa: E731

    def start_stmt(variant=None):
        if variant is None:
            return c.let("start", c.call("relative_civil_new", dt()))
        return _ctx(c, "start", r.call_result(c, "relative_civil_new", dt()), variant)

    return c.match(
        c.p("relative"),
        [
            (
                "civil",
                c.seq(c.if_(_rank_cmp(c, c.lt, unit(), "day"), invariant()), *body(start_stmt, lambda: c.v("start"))),
            ),
            ("days_are_24_hours", invariant()),
        ],
        bind="__rel",
    )


def _civil_nudge(c, inc, largest, calendar, invariant):
    """The civil kind's `nudge`: by calendar lengths for an increment of weeks or more, invariantly otherwise."""
    return c.if_(_rank_cmp(c, c.gt, inc("unit"), "day"), calendar, invariant)


CIVIL = RelativeKind({}, RELATIVE_CIVIL, RELATIVE_SPAN, REL, _by_relative, _civil_nudge, [], lambda c, x: x, [])


# --- the relative reference ---


@fn("span_relative_to_from_date", [("date", DATE)], REL, calls=["time_min"])
def span_relative_to_from_date(c):
    return c.ret(c.enum(REL, "civil", c.new(DATETIME, date=c.p("date"), time=c.call("time_min"))))


@fn("span_relative_to_from_datetime", [("datetime", DATETIME)], REL)
def span_relative_to_from_datetime(c):
    return c.ret(c.enum(REL, "civil", c.p("datetime")))


@fn("span_relative_to_days_are_24_hours", [], REL)
def span_relative_to_days_are_24_hours(c):
    return c.ret(c.enum(REL, "days_are_24_hours"))


# --- span units by a unit value ---


@fn("span_get_unit", [("span", SPAN), ("unit", UNIT)], "i64")
def span_get_unit(c):
    """jiff's `Span::get_unit`: the unit's signed value."""
    s = _pf(c, "span")
    return c.ret(c.match(c.p("unit"), [(u, _signed(c, s, sp.FIELD_OF[u])) for u in r.UNITS]))


@fn(
    "span_try_unit",
    [("span", SPAN), ("unit", UNIT), ("value", "i64")],
    SPAN,
    fallible=True,
    calls=["span_try_" + f for f, _, _ in FIELDS],
)
def span_try_unit(c):
    """jiff's `Span::try_unit`."""
    arms = [(u, c.ret(c.call("span_try_" + sp.FIELD_OF[u], c.p("span"), c.p("value")))) for u in r.UNITS]
    return c.match(c.p("unit"), arms)


def _lower_fn(name, keep_below):
    @fn(name, [("span", SPAN), ("unit", UNIT)], SPAN, calls=["unit_rank"])
    def lower(c):
        """jiff's `Span::only_lower` (the units below `unit` kept) or `without_lower` (those below dropped); the
        span becomes zero when every unit is."""
        s = _pf(c, "span")
        w = _of(c, "w")
        fields = {}
        for f, p, _ in FIELDS:
            below = c.gt(_rank(c, c.p("unit")), c.k(RANK[sp.UNIT_OF[f]], "i8"))
            fields[f] = c.if_(below, s(f), c.k(0, p)) if keep_below else c.if_(below, c.k(0, p), s(f))
        sign = c.if_(_all_zero(c, w, [f for f, _, _ in FIELDS]), c.k(0, "i8"), w("sign"))
        return c.seq(
            c.let("w", c.new(SPAN, sign=s("sign"), **fields)),
            c.ret(c.new(SPAN, sign=sign, **{f: w(f) for f, _, _ in FIELDS})),
        )


_lower_fn("span_only_lower", True)
_lower_fn("span_without_lower", False)


def _with_calendar(c, span, source):
    """Statements setting the span local `span`'s years, months, weeks and days to the span `source`'s (a field
    reader), jiff's `.years(..).months(..).weeks(..).days(..)` (re-signing as they do)."""
    return c.seq(*[c.set(c.v(span), c.call("span_try_" + f, c.v(span), _signed(c, source, f))) for f in CALENDAR])


# --- relative civil datetimes ---

UTC_CALLS = ["offset_utc", "offset_to_timestamp"]


def _utc(c, local, dt):
    """Binds `local` to the UTC timestamp of the datetime `dt` (an expression), failing as jiff's
    `ConvertDateTimeToTimestamp`."""
    call = r.call_result(c, "offset_to_timestamp", c.call("offset_utc"), dt)
    return _ctx(c, local, call, "span_relative_datetime_to_timestamp")


@fn("relative_civil_new", [("datetime", DATETIME)], RELATIVE_CIVIL, fallible=True, calls=UTC_CALLS)
def relative_civil_new(c):
    return c.seq(
        _utc(c, "ts", c.p("datetime")),
        c.ret(c.new(RELATIVE_CIVIL, datetime=c.p("datetime"), timestamp=c.v("ts"))),
    )


def _relative_add(name, arg, ty, add):
    @fn(name, [("relative", RELATIVE_CIVIL), (arg, ty)], RELATIVE_CIVIL, fallible=True, calls=[add] + UTC_CALLS)
    def relative_add(c):
        return c.seq(
            c.let("dt", c.call(add, c.get(c.p("relative"), "datetime"), c.p(arg))),
            _utc(c, "ts", c.v("dt")),
            c.ret(c.new(RELATIVE_CIVIL, datetime=c.v("dt"), timestamp=c.v("ts"))),
        )


_relative_add("relative_civil_checked_add", "span", SPAN, "datetime_checked_add")
_relative_add("relative_civil_checked_add_duration", "duration", d.SD, "datetime_checked_add_duration")


@fn(
    "relative_civil_until",
    [("relative", RELATIVE_CIVIL), ("largest", UNIT), ("other", RELATIVE_CIVIL)],
    SPAN,
    fallible=True,
    calls=["datetime_difference_until_with_largest_unit"],
)
def relative_civil_until(c):
    """`RelativeCivil::until`: `datetime.until((largest, other.datetime))` (truncating to nanoseconds: no
    rounding)."""
    diff = c.new(
        DIFFERENCE["datetime"],
        datetime=c.get(c.p("other"), "datetime"),
        round=_round_default(c, "trunc", "nanosecond", c.p("largest")),
    )
    call = r.call_result(c, "datetime_difference_until_with_largest_unit", diff, c.get(c.p("relative"), "datetime"))
    return c.seq(
        _ctx(c, "s", call, "span_between_datetimes_failed", lambda: c.p("largest")),
        c.ret(c.v("s")),
    )


def into_relative_span_fn(kind):
    add, until = kind_name(kind, "relative_civil_checked_add"), kind_name(kind, "relative_civil_until")

    @fn(
        kind_name(kind, "relative_civil_into_relative_span"),
        [("relative", kind.ref), ("largest", UNIT), ("span", SPAN)],
        kind.rspan,
        fallible=True,
        calls=[add, until] + kind.keep_calls,
    )
    def into_relative_span(c):
        """`Relative::into_relative_span`: the span balanced up to `largest` (jiff's assertion that the sign is kept
        never fails)."""
        return c.seq(
            c.let("end", c.call(add, c.p("relative"), c.p("span"))),
            c.let("s", c.call(until, c.p("relative"), c.p("largest"), c.v("end"))),
            c.ret(c.new(kind.rspan, span=c.v("s"), start=kind.keep(c, c.p("relative")), end=c.v("end"))),
        )


into_relative_span_fn(CIVIL)


def _ts_duration(c, rc):
    """The timestamp of the relative civil `rc()` (a thunk) as a signed duration (`Relative::to_duration`)."""
    return d.sd_value(c, c.get(rc(), "timestamp", "second"), c.get(rc(), "timestamp", "nanosecond"))


@fn("relative_duration_add", [("lhs", d.SD), ("rhs", d.SD)], d.SD)
def relative_duration_add(c):
    """`lhs + rhs` of the durations of relative references and their differences (jiff's panicking `+`, never
    overflowing here: every value lies within a few times the span of all timestamps)."""
    return d.sd_add(c, lambda: c.p("lhs"), lambda: c.p("rhs"), None, lambda: c.ret(d.sd_sum(c)))


@fn("relative_duration_sub", [("lhs", d.SD), ("rhs", d.SD)], d.SD)
def relative_duration_sub(c):
    """`lhs - rhs` (as `relative_duration_add`; `rhs` is never `SignedDuration::MIN`)."""
    neg = lambda: d.sd_neg(c, lambda: c.p("rhs"))  # noqa: E731
    return d.sd_add(c, lambda: c.p("lhs"), neg, None, lambda: c.ret(d.sd_sum(c)))


def unit_start_and_end_fn(kind):
    add = kind_name(kind, "relative_civil_checked_add")

    @fn(
        kind_name(kind, "span_unit_start_and_end"),
        [("relative", kind.ref), ("span", SPAN), ("unit", UNIT), ("amount", "i64")],
        UNIT_START_END,
        fallible=True,
        calls=["span_get_unit", "span_try_unit", add],
    )
    def span_unit_start_and_end(c):
        """jiff's `unit_start_and_end`: the reference plus the span, and plus the span with `amount` more of `unit`
        (a unit of days or more: the sum never overflows). jiff asserts the two differ."""
        r0, r1 = (lambda: c.v("r0")), (lambda: c.v("r1"))
        amount = c.add(c.call("span_get_unit", c.p("span"), c.p("unit")), c.p("amount"))
        same = c.and_(c.eq(c.get(r0(), "secs"), c.get(r1(), "secs")), c.eq(c.get(r0(), "nanos"), c.get(r1(), "nanos")))
        return c.seq(
            c.let("span_amount", c.call("span_try_unit", c.p("span"), c.p("unit"), amount)),
            c.let("a0", c.call(add, c.p("relative"), c.p("span"))),
            c.let("a1", c.call(add, c.p("relative"), c.v("span_amount"))),
            c.let("r0", _ts_duration(c, lambda: c.v("a0"))),
            c.let("r1", _ts_duration(c, lambda: c.v("a1"))),
            c.if_(same, c.fail("span_relative_unit_zero_length")),
            c.ret(c.new(UNIT_START_END, start=r0(), end=r1())),
        )


unit_start_and_end_fn(CIVIL)


# --- time arithmetic ---

TIME_OVERFLOW_CALLS = ["span_to_invariant_duration", "time_to_nanosecond", "time_nanosecond_to_time", "i128_as_i64"]


def _calendar_units_check(c, s):
    """Fails as jiff's `smallest_non_time_non_zero_unit_error` when the span `s` (a field reader) has calendar
    units (the largest)."""
    out = c.seq()
    for f in reversed(CALENDAR):
        out = c.if_(
            c.ne(s(f), c.k(0, sp.PRIM_OF[f])),
            c.fail("span_calendar_units_not_allowed", _unit(c, sp.UNIT_OF[f])),
            out,
        )
    return out


def _time_nanos128(c, time):
    return c.call("i128_from_i64", c.call("time_to_nanosecond", time))


@fn(
    "time_overflowing_add",
    [("time", TIME), ("span", SPAN)],
    TIME_SPAN_OVERFLOW,
    fallible=True,
    calls=TIME_OVERFLOW_CALLS + DIV_EUCLID_CALLS + ["i128_mul", "span_new", "span_try_days"],
)
def time_overflowing_add(c):
    """jiff's `Time::overflowing_add`: the time plus the span's (time) units, and the whole days overflowing."""
    inv = lambda: c.v("inv")  # noqa: E731
    return c.seq(
        _calendar_units_check(c, _pf(c, "span")),
        c.let("inv", c.call("span_to_invariant_duration", c.p("span"))),
        c.let("sum", c.call("i128_add", r.sd_nanos(c, inv), _time_nanos128(c, c.p("time")))),
        *_div_euclid128(c, lambda: c.v("sum"), NANOS_PER_CIVIL_DAY, "q", "rr"),
        c.let("days", c.call("span_try_days", c.call("span_new"), c.call("i128_as_i64", c.v("q")))),
        c.let("t", c.call("time_nanosecond_to_time", c.call("i128_as_i64", c.v("rr")))),
        c.ret(c.new(TIME_SPAN_OVERFLOW, time=c.v("t"), span=c.v("days"))),
    )


@fn(
    "time_overflowing_add_duration",
    [("time", TIME), ("duration", d.SD)],
    TIME_DURATION_OVERFLOW,
    fallible=True,
    calls=TIME_OVERFLOW_CALLS[1:] + DIV_EUCLID_CALLS + ["i128_mul", "i128_to_i64"],
)
def time_overflowing_add_duration(c):
    """jiff's `Time::overflowing_add_duration` (its fast path over seconds computes the same): the overflowing days
    within a span's days."""
    days = lambda: c.v("days")  # noqa: E731
    return c.seq(
        c.let("sum", c.call("i128_add", r.sd_nanos(c, lambda: c.p("duration")), _time_nanos128(c, c.p("time")))),
        *_div_euclid128(c, lambda: c.v("sum"), NANOS_PER_CIVIL_DAY, "q", "rr"),
        c.let(
            "days",
            c.match(
                c.call("i128_to_i64", c.v("q")), [("some", c.v("__q")), ("none", c.fail_bounds("span_days"))], "__q"
            ),
        ),
        c.check("days", "span_days"),
        c.let("t", c.call("time_nanosecond_to_time", c.call("i128_as_i64", c.v("rr")))),
        c.ret(
            c.new(
                TIME_DURATION_OVERFLOW,
                time=c.v("t"),
                duration=d.sd_value(c, c.mul(days(), c.k64(SECS_PER_CIVIL_DAY)), c.k(0, "i32")),
            )
        ),
    )


@fn("time_checked_add", [("time", TIME), ("span", SPAN)], TIME, fallible=True, calls=["time_overflowing_add"])
def time_checked_add(c):
    """jiff's `Time::checked_add` of a span: no days may overflow."""
    o = _of(c, "o")
    return c.seq(
        c.let("o", c.call("time_overflowing_add", c.p("time"), c.p("span"))),
        c.if_(c.ne(o("span", "days"), c.k(0, "i32")), c.fail("time_overflow_nanoseconds")),
        c.ret(o("time")),
    )


@fn(
    "time_checked_add_duration",
    [("time", TIME), ("duration", d.SD)],
    TIME,
    fallible=True,
    calls=["time_to_nanosecond", "time_from_nanosecond", "i128_from_i64", "i128_add", "i128_mul", "i128_to_i64"],
)
def time_checked_add_duration(c):
    """jiff's `Time::checked_add` of a signed duration: its nanoseconds as an i64, added, within a day."""
    start, dn = (lambda: c.v("start")), (lambda: c.v("dn"))
    nanos = c.call("i128_to_i64", r.sd_nanos(c, lambda: c.p("duration")))
    return c.seq(
        c.let("dn", c.match(nanos, [("some", c.v("__n")), ("none", c.fail("time_overflow_nanoseconds"))], "__n")),
        c.let("start", c.call("time_to_nanosecond", c.p("time"))),
        c.if_(d.add_overflows(c, start, dn), c.fail("time_overflow_nanoseconds")),
        c.ret(c.call("time_from_nanosecond", c.add(start(), dn()))),
    )


def _saturate(sat):
    """(calls, make(c)) of a saturating extreme: a function's name (its call without arguments) or the pair itself."""
    if isinstance(sat, str):
        return [sat], lambda c: c.call(sat)
    return sat


def arith_fns(t, ty, param, param_ty, saturate_min, saturate_max):
    """`<t>_checked_sub`, `_checked_sub_duration`, `_saturating_add`, `_saturating_add_duration`,
    `_saturating_sub` and `_saturating_sub_duration` over the type's `<t>_checked_add` and
    `<t>_checked_add_duration` (jiff's `*Arithmetic` shared forms), taking the parameter `param` of the type
    `param_ty` (`ty`, or a borrow of it: spec.ref_) and returning a `ty`. `saturate_min` and `saturate_max` are the
    extremes (`_saturate`'s forms)."""
    add, add_d = t + "_checked_add", t + "_checked_add_duration"
    p = lambda c: c.p(param)  # noqa: E731
    (min_calls, make_min), (max_calls, make_max) = _saturate(saturate_min), _saturate(saturate_max)
    extreme_calls = list(dict.fromkeys(min_calls + max_calls))

    @fn(t + "_checked_sub", [(param, param_ty), ("span", SPAN)], ty, fallible=True, calls=["span_negate", add])
    def checked_sub(c):
        return c.ret(c.call(add, p(c), c.call("span_negate", c.p("span"))))

    @fn(t + "_checked_sub_duration", [(param, param_ty), ("duration", d.SD)], ty, fallible=True, calls=[add_d])
    def checked_sub_duration(c):
        dur = lambda: c.p("duration")  # noqa: E731
        return c.seq(
            c.if_(d.secs_is_min(c, dur), c.fail("duration_range_unsigned")),
            c.ret(c.call(add_d, p(c), d.sd_neg(c, dur))),
        )

    def saturated(c, negative):
        return c.if_(negative, make_min(c), make_max(c))

    def saturating(suffix, arg, ty_arg, add_fn, negative):
        @fn(t + "_saturating_add" + suffix, [(param, param_ty), (arg, ty_arg)], ty, calls=[add_fn] + extreme_calls)
        def saturating_add(c):
            """jiff's `saturating_add`: the extreme value on the argument's side when the addition fails."""
            result = r.call_result(c, add_fn, p(c), c.p(arg))
            return c.match(result, [("ok", c.ret(c.v("__s"))), ("err", c.ret(saturated(c, negative(c))))], "__s")

    saturating("", "span", SPAN, add, lambda c: c.lt(c.get(c.p("span"), "sign"), c.k(0, "i8")))
    saturating("_duration", "duration", d.SD, add_d, lambda c: d.is_negative(c, lambda: c.p("duration")))

    @fn(t + "_saturating_sub", [(param, param_ty), ("span", SPAN)], ty, calls=["span_negate", t + "_saturating_add"])
    def saturating_sub(c):
        return c.ret(c.call(t + "_saturating_add", p(c), c.call("span_negate", c.p("span"))))

    @fn(
        t + "_saturating_sub_duration",
        [(param, param_ty), ("duration", d.SD)],
        ty,
        calls=list(dict.fromkeys([t + "_saturating_add_duration"] + max_calls)),
    )
    def saturating_sub_duration(c):
        """`SignedDuration::MIN` negates into an unsigned duration, which fails to add and isn't negative: the
        maximum."""
        dur = lambda: c.p("duration")  # noqa: E731
        return c.seq(
            c.if_(d.secs_is_min(c, dur), c.ret(make_max(c))),
            c.ret(c.call(t + "_saturating_add_duration", p(c), d.sd_neg(c, dur))),
        )


arith_fns("time", TIME, "time", TIME, "time_min", "time_max")

WRAP_CALLS = ["i128_from_i64", "i128_from_parts", "i128_rem", "i128_add", "i128_sub", "i128_le", "i128_lt"]


def _wrap64(c, x):
    """Statements setting the i128 local `x` to its value modulo 2^64 as a signed 64-bit value (Rust's wrapping
    i64 arithmetic, done exactly in i128)."""
    two64 = lambda: c.call("i128_from_parts", c.k64(1), c.k64(0))  # noqa: E731
    xv = lambda: c.v(x)  # noqa: E731
    return c.seq(
        c.set(xv(), c.call("i128_rem", xv(), two64())),
        c.if_(
            c.call("i128_le", c.call("i128_from_parts", c.k64(0), c.k64(I64_MIN)), xv()),
            c.set(xv(), c.call("i128_sub", xv(), two64())),
        ),
        c.if_(
            c.call("i128_lt", xv(), c.call("i128_from_i64", c.k64(I64_MIN))),
            c.set(xv(), c.call("i128_add", xv(), two64())),
        ),
    )


# (field, nanoseconds per unit) of `Time::wrapping_add_span`
WRAP_UNITS = [
    ("hours", 3_600_000_000_000),
    ("minutes", 60_000_000_000),
    ("seconds", NANOS_PER_SEC),
    ("milliseconds", 1_000_000),
    ("microseconds", 1000),
    ("nanoseconds", 1),
]


@fn(
    "time_wrapping_add",
    [("time", TIME), ("span", SPAN)],
    TIME,
    calls=WRAP_CALLS + ["i128_mul", "i128_as_i64", "time_to_nanosecond", "time_nanosecond_to_time"],
)
def time_wrapping_add(c):
    """jiff's `Time::wrapping_add` of a span: the time's nanoseconds plus the span's time units with wrapping i64
    arithmetic (the exact sum modulo 2^64), modulo a civil day (calendar units are ignored)."""
    s = _pf(c, "span")
    sum_ = _time_nanos128(c, c.p("time"))
    for f, per in WRAP_UNITS:
        part = c.call("i128_from_i64", _signed(c, s, f))
        if per != 1:
            part = c.call("i128_mul", part, _k128(c, per))
        sum_ = c.call("i128_add", sum_, part)
    w = lambda: c.v("w")  # noqa: E731
    return c.seq(
        c.let("x", sum_),
        _wrap64(c, "x"),
        c.let("w", c.rem(c.call("i128_as_i64", c.v("x")), c.k64(NANOS_PER_CIVIL_DAY))),
        c.if_(c.lt(w(), c.k64(0)), c.set(w(), c.add(w(), c.k64(NANOS_PER_CIVIL_DAY)))),
        c.ret(c.call("time_nanosecond_to_time", w())),
    )


@fn(
    "time_wrapping_add_duration",
    [("time", TIME), ("duration", d.SD)],
    TIME,
    calls=DIV_EUCLID_CALLS + ["i128_mul", "i128_as_i64", "time_to_nanosecond", "time_nanosecond_to_time"],
)
def time_wrapping_add_duration(c):
    """jiff's `Time::wrapping_add` of a signed duration (in i128 nanoseconds, modulo a civil day)."""
    return c.seq(
        c.let("sum", c.call("i128_add", _time_nanos128(c, c.p("time")), r.sd_nanos(c, lambda: c.p("duration")))),
        *_div_euclid128(c, lambda: c.v("sum"), NANOS_PER_CIVIL_DAY, "q", "rr"),
        c.ret(c.call("time_nanosecond_to_time", c.call("i128_as_i64", c.v("rr")))),
    )


@fn("time_wrapping_sub", [("time", TIME), ("span", SPAN)], TIME, calls=["span_negate", "time_wrapping_add"])
def time_wrapping_sub(c):
    return c.ret(c.call("time_wrapping_add", c.p("time"), c.call("span_negate", c.p("span"))))


@fn(
    "time_wrapping_sub_duration",
    [("time", TIME), ("duration", d.SD)],
    TIME,
    calls=[
        "time_wrapping_add_duration",
        "i128_from_i64",
        "i128_neg",
        "i128_mul",
        "i128_add",
        "i128_rem",
        "i128_as_i64",
        "time_to_nanosecond",
        "time_nanosecond_to_time",
    ],
)
def time_wrapping_sub_duration(c):
    """jiff's `Time::wrapping_sub` of a signed duration: `SignedDuration::MIN` negates into the unsigned duration
    `(2^63 s, |nanos|)`, added (positive) modulo a civil day."""
    dur = lambda: c.p("duration")  # noqa: E731
    nanos = c.get(dur(), "nanos")
    abs_nanos = c.if_(c.lt(nanos, c.k(0, "i32")), c.neg(c.get(dur(), "nanos")), c.get(dur(), "nanos"))
    two63 = c.call("i128_neg", c.call("i128_from_i64", c.k64(I64_MIN)))
    unsigned = c.call(
        "i128_add",
        c.call("i128_mul", two63, _k128(c, NANOS_PER_SEC)),
        c.call("i128_from_i64", c.wrap(abs_nanos, "i64")),
    )
    total = c.call("i128_add", _time_nanos128(c, c.p("time")), unsigned)
    end = c.call("i128_as_i64", c.call("i128_rem", total, _k128(c, NANOS_PER_CIVIL_DAY)))
    return c.seq(
        c.if_(d.secs_is_min(c, dur), c.ret(c.call("time_nanosecond_to_time", end))),
        c.ret(c.call("time_wrapping_add_duration", c.p("time"), d.sd_neg(c, dur))),
    )


# --- the difference builders ---

DIFFERENCE_DEFAULTS = {"date": ("trunc", "day"), "datetime": ("trunc", "nanosecond"), "time": ("trunc", "nanosecond")}


def difference_fns(t, ty, s, mode, smallest, keep=(lambda c, x: x, [])):
    """jiff's `<Type>Difference` builder of the type `t` (the struct `s` of the value `t` and `round`): `new` (the
    rounding mode `mode` to the unit `smallest`) and the setters. `keep`: (make(c, x), calls), the builder's copy of
    the parameter `x` of the type `ty` (a borrow of a zoned datetime, cloned)."""
    make, keep_calls = keep

    @fn(t + "_difference_new", [(t, ty)], s, calls=keep_calls)
    def new(c):
        """jiff's `<Type>Difference::new`: truncating, to the day for a date, to the nanosecond otherwise."""
        return c.ret(c.new(s, **{t: make(c, c.p(t))}, round=_round_default(c, mode, smallest)))

    def setter(name, params, value):
        @fn(t + "_difference_" + name, [("builder", s)] + params, s)
        def set_(c):
            o = lambda f: c.get(c.p("builder"), "round", f)  # noqa: E731
            fields = {f: (value(c) if f == name else o(f)) for f, _ in struct_named(ROUND_BUILDER).fields}
            return c.ret(c.new(s, **{t: c.get(c.p("builder"), t)}, round=c.new(ROUND_BUILDER, **fields)))

    setter("smallest", [("unit", UNIT)], lambda c: c.p("unit"))
    setter("largest", [("unit", UNIT)], lambda c: c.some(option(UNIT), c.p("unit")))
    setter("mode", [("mode", r.ROUND_MODE)], lambda c: c.p("mode"))
    setter("increment", [("increment", "i64")], lambda c: c.p("increment"))


for _t, _ty in DIFFERENCES:
    difference_fns(_t, _ty, DIFFERENCE[_t], *DIFFERENCE_DEFAULTS[_t])


def _largest_or(c, o, default):
    """The largest unit of the rounding read by `o`, or `default` (an expression)."""
    return c.match(o("largest"), [("some", c.v("__lg")), ("none", default)], bind="__lg")


# --- time differences ---


@fn(
    "time_difference_until_with_largest_unit",
    [("difference", DIFFERENCE["time"]), ("time", TIME)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new", "time_to_nanosecond", "signed_duration_from_nanos", "span_from_invariant_duration"],
)
def time_difference_until_with_largest_unit(c):
    o = lambda f: c.get(c.p("difference"), "round", f)  # noqa: E731
    largest = lambda: c.v("largest")  # noqa: E731
    t1, t2 = (lambda f: c.get(c.p("time"), f)), (lambda f: c.get(c.p("difference"), "time", f))
    nanos = lambda x: c.call("time_to_nanosecond", x)  # noqa: E731
    diff = c.sub(nanos(c.get(c.p("difference"), "time")), nanos(c.p("time")))
    return c.seq(
        c.if_(_rank_cmp(c, c.ge, o("smallest"), "day"), c.fail("unit_not_allowed_civil_time", o("smallest"))),
        c.let("largest", _largest_or(c, o, _unit(c, "hour"))),
        c.if_(_rank_cmp(c, c.ge, largest(), "day"), c.fail("unit_not_allowed_civil_time", largest())),
        c.if_(_time_eq(c, t1, t2), c.ret(c.call("span_new"))),
        c.ret(c.call("span_from_invariant_duration", largest(), c.call("signed_duration_from_nanos", diff))),
    )


def _may_change(c, o, calendar_only):
    """jiff's `rounding_may_change_span` (`rounding_calendar_only_may_change_span`: smallest above days)."""
    smallest = "day" if calendar_only else "nanosecond"
    return c.or_(_rank_cmp(c, c.gt, o("smallest"), smallest), c.ne(o("increment"), c.k64(1)))


@fn(
    "time_until",
    [("time", TIME), ("other", DIFFERENCE["time"])],
    SPAN,
    fallible=True,
    calls=["time_difference_until_with_largest_unit", "unit_rank", "span_round"],
)
def time_until(c):
    return _difference_result(c, "time", False, False)


@fn(
    "time_since",
    [("time", TIME), ("other", DIFFERENCE["time"])],
    SPAN,
    fallible=True,
    calls=["time_difference_until_with_largest_unit", "unit_rank", "span_round", "span_negate"],
)
def time_since(c):
    return _difference_result(c, "time", True, False)


def difference_result(c, t, since, calendar_only, helper, rounded):
    """`until`/`since` of the parameter `t` and the difference `other`: the span of `helper(other, t)` (negated for
    `since`), rounded by `rounded(c)` (over the local `s`) when the rounding may change it."""
    o = lambda f: c.get(c.p("other"), "round", f)  # noqa: E731
    s = c.call(helper, c.p("other"), c.p(t))
    if since:
        s = c.call("span_negate", s)
    made = rounded(c)
    return c.seq(c.let("s", s), c.if_(_may_change(c, o, calendar_only), c.ret(made)), c.ret(c.v("s")))


def _difference_result(c, t, since, calendar_only):
    """The civil types' `until`/`since`: rounded without a relative reference (a time), relative to itself (a date or
    datetime)."""
    helper = {
        "time": "time_difference_until_with_largest_unit",
        "date": "date_difference_since_with_largest_unit",
        "datetime": "datetime_difference_until_with_largest_unit",
    }[t]

    def rounded(c):
        if t == "time":
            return c.call("span_round", c.v("s"), c.get(c.p("other"), "round"))
        rel_call = "span_relative_to_from_date" if t == "date" else "span_relative_to_from_datetime"
        return c.call("span_round_relative", c.v("s"), c.get(c.p("other"), "round"), c.call(rel_call, c.p(t)))

    return difference_result(c, t, since, calendar_only, helper, rounded)


@fn(
    "time_duration_until",
    [("time", TIME), ("other", TIME)],
    d.SD,
    calls=["time_to_nanosecond", "signed_duration_from_nanos"],
)
def time_duration_until(c):
    n = lambda p: c.call("time_to_nanosecond", c.p(p))  # noqa: E731
    return c.ret(c.call("signed_duration_from_nanos", c.sub(n("other"), n("time"))))


@fn("time_duration_since", [("time", TIME), ("other", TIME)], d.SD, calls=["time_duration_until"])
def time_duration_since(c):
    return c.ret(c.call("time_duration_until", c.p("other"), c.p("time")))


# --- date arithmetic ---


@fn(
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
def date_checked_add(c):
    """jiff's `Date::checked_add` of a span: months and years (the day constrained to the month), then weeks and
    days, then the time units' whole days."""
    s = _pf(c, "span")
    sg = lambda prim: c.wrap(s("sign"), prim)  # noqa: E731
    total, year, days = (lambda: c.v("total")), (lambda: c.v("year")), (lambda: c.v("days"))
    only_days = c.and_(_all_zero(c, s, [f for f, _, _ in FIELDS if f != "days"]), c.ne(s("days"), c.k(0, "i32")))
    time_days = c.div(
        c.get(c.call("span_to_invariant_duration", c.call("span_only_lower", c.p("span"), _unit(c, "day"))), "secs"),
        c.k64(SECS_PER_CIVIL_DAY),
    )
    return c.seq(
        c.if_(c.eq(s("sign"), c.k(0, "i8")), c.ret(c.p("date"))),
        c.if_(only_days, c.ret(c.call("date_checked_add_days", c.p("date"), c.mul(sg("i32"), s("days"))))),
        # `month_add_overflowing`
        c.let(
            "total",
            c.add(c.sub(c.wrap(c.get(c.p("date"), "month"), "i32"), c.k(1, "i32")), c.mul(sg("i32"), s("months"))),
        ),
        c.let("years", c.div(total(), c.k(12, "i32"))),
        c.let("month", c.rem(total(), c.k(12, "i32"))),
        c.if_(
            c.lt(c.v("month"), c.k(0, "i32")),
            c.seq(
                c.set(c.v("month"), c.add(c.v("month"), c.k(12, "i32"))),
                c.set(c.v("years"), c.sub(c.v("years"), c.k(1, "i32"))),
            ),
        ),
        c.let("year", c.add(c.wrap(c.get(c.p("date"), "year"), "i64"), c.wrap(c.v("years"), "i64"))),
        c.check("year", "year"),
        c.set(year(), c.add(year(), c.mul(sg("i64"), c.wrap(s("years"), "i64")))),
        c.check("year", "year"),
        c.let(
            "nd",
            c.call(
                "date_new_constrain",
                c.wrap(year(), "i16"),
                c.wrap(c.add(c.v("month"), c.k(1, "i32")), "i8"),
                c.get(c.p("date"), "day"),
            ),
        ),
        c.let(
            "days",
            c.call(
                "unix_epoch_day_checked_add",
                c.call("date_to_unix_epoch_day", c.v("nd")),
                c.mul(c.k(7, "i32"), c.mul(sg("i32"), s("weeks"))),
            ),
        ),
        c.set(days(), c.call("unix_epoch_day_checked_add", days(), c.mul(sg("i32"), s("days")))),
        c.if_(
            c.not_(_all_zero(c, s, TIME_FIELDS)),
            c.seq(
                c.let("td", time_days),
                c.check("td", "unix_epoch_days"),
                c.set(days(), c.call("unix_epoch_day_checked_add", days(), c.wrap(c.v("td"), "i32"))),
            ),
        ),
        c.ret(c.call("date_from_unix_epoch_day", days())),
    )


@fn(
    "date_checked_add_duration",
    [("date", DATE), ("duration", d.SD)],
    DATE,
    fallible=True,
    calls=["date_checked_add_days"],
)
def date_checked_add_duration(c):
    """jiff's `Date::checked_add` of a signed duration: its whole civil days."""
    return c.seq(
        c.let("days", c.div(c.get(c.p("duration"), "secs"), c.k64(SECS_PER_CIVIL_DAY))),
        c.if_(c.not_(c.in_bounds(lambda: c.v("days"), "unix_epoch_days")), c.fail("date_overflow_days_duration")),
        c.ret(c.call("date_checked_add_days", c.p("date"), c.wrap(c.v("days"), "i32"))),
    )


arith_fns("date", DATE, "date", DATE, "date_min", "date_max")


@fn(
    "date_difference_since_with_largest_unit",
    [("difference", DIFFERENCE["date"]), ("date", DATE)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new", "date_until_days", "span_try_weeks", "span_try_days", "days_in_month"]
    + ["span_try_years", "span_try_months"],
)
def date_difference_since_with_largest_unit(c):
    """jiff's `DateDifference::since_with_largest_unit`: the span from `date` to the difference's date (Temporal's
    `CalendarDateUntil`)."""
    o = lambda f: c.get(c.p("difference"), "round", f)  # noqa: E731
    d1, d2 = (lambda f: c.get(c.p("date"), f)), (lambda f: c.get(c.p("difference"), "date", f))
    v = c.v
    largest = lambda: v("largest")  # noqa: E731
    i8, i16, i32 = (lambda n: c.k(n, "i8")), (lambda n: c.k(n, "i16")), (lambda n: c.k(n, "i32"))
    w32 = lambda x: c.wrap(x, "i32")  # noqa: E731
    sign = lambda: v("sign")  # noqa: E731
    weeks_days = c.seq(
        c.let("wd", c.call("date_until_days", c.p("date"), c.get(c.p("difference"), "date"))),
        c.let("weeks", i32(0)),
        c.if_(
            c.eq(_rank(c, largest()), i8(RANK["week"])),
            c.seq(c.set(v("weeks"), c.div(v("wd"), i32(7))), c.set(v("wd"), c.rem(v("wd"), i32(7)))),
        ),
        c.ret(
            c.call(
                "span_try_days",
                c.call("span_try_weeks", c.call("span_new"), c.wrap(v("weeks"), "i64")),
                c.wrap(v("wd"), "i64"),
            )
        ),
    )
    corrected = c.seq(
        # `month_add_one(year2, month2, -sign)`
        c.set(v("month2"), c.sub(v("month2"), sign())),
        c.if_(
            c.lt(v("month2"), i8(1)),
            c.seq(c.set(v("year2"), c.sub(v("year2"), i16(1))), c.set(v("month2"), c.add(v("month2"), i8(12)))),
            c.if_(
                c.gt(v("month2"), i8(12)),
                c.seq(c.set(v("year2"), c.add(v("year2"), i16(1))), c.set(v("month2"), c.sub(v("month2"), i8(12)))),
            ),
        ),
        c.set(v("years"), c.sub(v("year2"), d1("year"))),
        c.set(v("months"), w32(c.sub(v("month2"), d1("month")))),
        c.let("orig", v("dim2")),
        c.set(v("dim2"), c.call("days_in_month", v("year2"), v("month2"))),
        c.set(v("day_correct"), c.if_(c.lt(sign(), i8(0)), c.neg(v("orig")), v("dim2"))),
    )
    years_correct = c.seq(
        c.set(v("months"), w32(c.sub(v("month2"), d1("month")))),
        c.if_(
            c.eq(_sign_of(c, lambda: v("months"), "i32"), c.neg(sign())),
            c.seq(
                c.set(v("year2"), c.sub(v("year2"), c.wrap(sign(), "i16"))),
                c.set(v("years"), c.sub(v("year2"), d1("year"))),
                c.set(v("months"), c.add(w32(c.sub(v("month2"), d1("month"))), c.mul(w32(sign()), i32(12)))),
            ),
        ),
    )
    day0 = c.if_(c.lt(d1("day"), v("dim2")), d1("day"), v("dim2"))
    adjust = c.seq(
        c.let(
            "sign",
            c.if_(
                c.ne(v("years"), i16(0)),
                _sign_of(c, lambda: v("years"), "i16"),
                _sign_of(c, lambda: v("months"), "i32"),
            ),
        ),
        c.let("dim2", c.call("days_in_month", v("year2"), v("month2"))),
        c.let("day_correct", i8(0)),
        c.if_(c.eq(_sign_of(c, lambda: v("days"), "i32"), c.neg(sign())), corrected),
        c.set(v("days"), c.add(c.sub(w32(d2("day")), w32(day0)), w32(v("day_correct")))),
        c.if_(c.ne(v("years"), i16(0)), years_correct),
    )
    to_months = c.seq(
        c.let("m", c.add(c.wrap(v("months"), "i64"), c.mul(c.wrap(v("years"), "i64"), c.k64(12)))),
        c.check("m", "span_months"),
        c.set(v("months"), c.wrap(v("m"), "i32")),
        c.set(v("years"), i16(0)),
    )
    out = lambda: v("out")  # noqa: E731
    return c.seq(
        c.if_(_rank_cmp(c, c.lt, o("smallest"), "day"), c.fail("unit_not_allowed_civil_date", o("smallest"))),
        c.let("largest", _largest_or(c, o, o("smallest"))),
        c.if_(_rank_cmp(c, c.lt, largest(), "day"), c.fail("unit_not_allowed_civil_date", largest())),
        c.if_(_date_eq(c, d1, d2), c.ret(c.call("span_new"))),
        c.if_(_rank_cmp(c, c.le, largest(), "week"), weeks_days),
        c.let("year2", d2("year")),
        c.let("month2", d2("month")),
        c.let("years", c.sub(v("year2"), d1("year"))),
        c.let("months", w32(c.sub(v("month2"), d1("month")))),
        c.let("days", w32(c.sub(d2("day"), d1("day")))),
        c.if_(c.or_(c.ne(v("years"), i16(0)), c.ne(v("months"), i32(0))), adjust),
        c.if_(c.and_(c.eq(_rank(c, largest()), i8(RANK["month"])), c.ne(v("years"), i16(0))), to_months),
        c.let("out", c.call("span_try_years", c.call("span_new"), c.wrap(v("years"), "i64"))),
        c.set(out(), c.call("span_try_months", out(), c.wrap(v("months"), "i64"))),
        c.ret(c.call("span_try_days", out(), c.wrap(v("days"), "i64"))),
    )


DATE_DIFF_CALLS = ["date_difference_since_with_largest_unit", "unit_rank", "span_round_relative"]
DATE_DIFF_CALLS += ["span_relative_to_from_date"]


@fn("date_until", [("date", DATE), ("other", DIFFERENCE["date"])], SPAN, fallible=True, calls=DATE_DIFF_CALLS)
def date_until(c):
    return _difference_result(c, "date", False, True)


@fn(
    "date_since",
    [("date", DATE), ("other", DIFFERENCE["date"])],
    SPAN,
    fallible=True,
    calls=DATE_DIFF_CALLS + ["span_negate"],
)
def date_since(c):
    return _difference_result(c, "date", True, True)


@fn("date_duration_until", [("date", DATE), ("other", DATE)], d.SD, calls=["date_until_days"])
def date_duration_until(c):
    """`SignedDuration::date_until`: 24 hours per day."""
    days = c.wrap(c.call("date_until_days", c.p("date"), c.p("other")), "i64")
    return c.ret(d.sd_value(c, c.mul(days, c.k64(SECS_PER_CIVIL_DAY)), c.k(0, "i32")))


@fn("date_duration_since", [("date", DATE), ("other", DATE)], d.SD, calls=["date_duration_until"])
def date_duration_since(c):
    return c.ret(c.call("date_duration_until", c.p("other"), c.p("date")))


# --- datetime arithmetic ---


@fn(
    "datetime_checked_add",
    [("datetime", DATETIME), ("span", SPAN)],
    DATETIME,
    fallible=True,
    calls=["date_checked_add", "time_overflowing_add", "span_without_lower", "span_only_lower"],
)
def datetime_checked_add(c):
    """jiff's `DateTime::checked_add` of a span: the calendar units to the date, the time units to the time and
    their overflowing days to the date (time first when both are present: `checked_add_span_general`)."""
    s = _pf(c, "span")
    dt = _pf(c, "datetime")
    o = _of(c, "o")
    cal_empty = _all_zero(c, s, CALENDAR)
    time_empty = _all_zero(c, s, TIME_FIELDS)

    def add_date(local, date, span, variant):
        return _ctx(c, local, r.call_result(c, "date_checked_add", date, span), variant)

    def add_time(span):
        return _ctx(c, "o", r.call_result(c, "time_overflowing_add", dt("time"), span), "datetime_add_span_time_failed")

    def done(date, time):
        return c.ret(c.new(DATETIME, date=date, time=time))

    general = c.seq(
        add_time(c.call("span_only_lower", c.p("span"), _unit(c, "day"))),
        add_date(
            "nd",
            dt("date"),
            c.call("span_without_lower", c.p("span"), _unit(c, "day")),
            "datetime_add_span_date_failed",
        ),
        add_date("nd2", c.v("nd"), o("span"), "datetime_add_span_overflowing_failed"),
        done(c.v("nd2"), o("time")),
    )
    return c.seq(
        c.if_(c.and_(cal_empty, time_empty), c.ret(c.p("datetime"))),
        c.if_(
            _all_zero(c, s, TIME_FIELDS),
            c.seq(
                add_date("nd", dt("date"), c.p("span"), "datetime_add_span_date_failed"), done(c.v("nd"), dt("time"))
            ),
        ),
        c.if_(
            _all_zero(c, s, CALENDAR),
            c.seq(
                add_time(c.p("span")),
                add_date("nd", dt("date"), o("span"), "datetime_add_span_overflowing_failed"),
                done(c.v("nd"), o("time")),
            ),
        ),
        general,
    )


@fn(
    "datetime_checked_add_duration",
    [("datetime", DATETIME), ("duration", d.SD)],
    DATETIME,
    fallible=True,
    calls=["time_overflowing_add_duration", "date_checked_add_duration"],
)
def datetime_checked_add_duration(c):
    """jiff's `DateTime::checked_add` of a signed duration: to the time, its overflowing days to the date."""
    dt = _pf(c, "datetime")
    o = _of(c, "o")
    call = r.call_result(c, "date_checked_add_duration", dt("date"), o("duration"))
    return c.seq(
        c.let("o", c.call("time_overflowing_add_duration", dt("time"), c.p("duration"))),
        _ctx(c, "nd", call, "datetime_add_duration_overflowing_failed"),
        c.ret(c.new(DATETIME, date=c.v("nd"), time=o("time"))),
    )


arith_fns("datetime", DATETIME, "datetime", DATETIME, "datetime_min", "datetime_max")


def _datetime_duration(c, dt):
    """jiff's `DateTime::to_duration` of the datetime `dt(f...)` (a field reader): not balanced (a sum through
    `sd_add` balances it)."""
    secs = c.add(
        c.mul(c.wrap(c.call("date_to_unix_epoch_day", dt("date")), "i64"), c.k64(SECS_PER_CIVIL_DAY)),
        c.wrap(c.call("time_to_second", dt("time")), "i64"),
    )
    return d.sd_value(c, secs, dt("time", "subsec_nanosecond"))


@fn(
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
    + ["span_try_" + f for f in CALENDAR],
)
def datetime_difference_until_with_largest_unit(c):
    """jiff's `DateTimeDifference::until_with_largest_unit`: up to days, the invariant difference; else the dates'
    difference (the later date moved a day when the time difference has the other sign) and the times'."""
    o = lambda f: c.get(c.p("difference"), "round", f)  # noqa: E731
    dt1, dt2 = _pf(c, "datetime"), (lambda *f: c.get(c.p("difference"), "datetime", *f))
    v = c.v
    largest, sign = (lambda: v("largest")), (lambda: v("sign"))
    i8 = lambda n: c.k(n, "i8")  # noqa: E731
    nanos = lambda x: c.call("time_to_nanosecond", x)  # noqa: E731
    invariant = c.seq(
        c.let("diff", c.call("relative_duration_sub", _datetime_duration(c, dt2), _datetime_duration(c, dt1))),
        c.ret(c.call("span_from_invariant_duration", largest(), v("diff"))),
    )
    date_diff = c.new(DIFFERENCE["date"], date=v("d2"), round=_round_default(c, "trunc", "day", largest()))
    return c.seq(
        c.let("largest", _largest_or(c, o, r.unit_max(c, lambda: o("smallest"), lambda: _unit(c, "day")))),
        c.if_(_rank_cmp(c, c.le, largest(), "day"), invariant),
        c.let("d2", dt2("date")),
        c.let("sign", _date_cmp(c, lambda f: dt2("date", f), lambda f: dt1("date", f))),
        c.let("tdiff", c.sub(nanos(dt2("time")), nanos(dt1("time")))),
        c.if_(
            c.eq(_sign_of(c, lambda: v("tdiff"), "i64"), c.neg(sign())),
            c.seq(
                c.if_(
                    c.gt(sign(), i8(0)),
                    c.set(v("d2"), c.call("date_yesterday", v("d2"))),
                    c.if_(c.lt(sign(), i8(0)), c.set(v("d2"), c.call("date_tomorrow", v("d2")))),
                ),
                c.set(v("tdiff"), c.add(v("tdiff"), c.mul(c.k64(NANOS_PER_CIVIL_DAY), c.wrap(sign(), "i64")))),
            ),
        ),
        c.let("ds", c.call("date_difference_since_with_largest_unit", date_diff, dt1("date"))),
        c.let(
            "ts", c.call("span_from_invariant_duration", largest(), c.call("signed_duration_from_nanos", v("tdiff")))
        ),
        _with_calendar(c, "ts", _of(c, "ds")),
        c.ret(v("ts")),
    )


DATETIME_DIFF_CALLS = ["datetime_difference_until_with_largest_unit", "unit_rank", "span_round_relative"]
DATETIME_DIFF_CALLS += ["span_relative_to_from_datetime"]


@fn(
    "datetime_until",
    [("datetime", DATETIME), ("other", DIFFERENCE["datetime"])],
    SPAN,
    fallible=True,
    calls=DATETIME_DIFF_CALLS,
)
def datetime_until(c):
    return _difference_result(c, "datetime", False, False)


@fn(
    "datetime_since",
    [("datetime", DATETIME), ("other", DIFFERENCE["datetime"])],
    SPAN,
    fallible=True,
    calls=DATETIME_DIFF_CALLS + ["span_negate"],
)
def datetime_since(c):
    return _difference_result(c, "datetime", True, False)


@fn(
    "datetime_duration_until",
    [("datetime", DATETIME), ("other", DATETIME)],
    d.SD,
    calls=["date_duration_until", "time_duration_until", "relative_duration_add"],
)
def datetime_duration_until(c):
    """`SignedDuration::datetime_until`: the dates' difference (24-hour days) plus the times'."""
    a, b = _pf(c, "datetime"), _pf(c, "other")
    return c.ret(
        c.call(
            "relative_duration_add",
            c.call("date_duration_until", a("date"), b("date")),
            c.call("time_duration_until", a("time"), b("time")),
        )
    )


@fn("datetime_duration_since", [("datetime", DATETIME), ("other", DATETIME)], d.SD, calls=["datetime_duration_until"])
def datetime_duration_since(c):
    return c.ret(c.call("datetime_duration_until", c.p("other"), c.p("datetime")))


# --- rounding relative to a civil datetime (jiff's `Nudge`, `Relative::round`) ---


@fn(
    "span_nudge_relative_invariant",
    [("balanced", SPAN), ("relative_end", d.SD), ("largest", UNIT), ("increment", r.INCREMENT), ("mode", r.ROUND_MODE)],
    NUDGE,
    fallible=True,
    calls=[
        "span_to_invariant_duration",
        "round_increment_round",
        "span_from_invariant_duration",
        "relative_duration_sub",
        "relative_duration_add",
    ]
    + ["span_try_" + f for f in CALENDAR[:3]],
)
def span_nudge_relative_invariant(c):
    """`Nudge::relative_invariant`: the balanced span's invariant units rounded (its years, months and weeks
    kept)."""
    b = _pf(c, "balanced")
    rn, bn = (lambda: c.v("rn")), (lambda: c.v("bn"))
    call = r.call_result(c, "span_from_invariant_duration", c.p("largest"), rn())
    days = lambda x: c.div(c.get(x(), "secs"), c.k64(SECS_PER_CIVIL_DAY))  # noqa: E731
    diff_days = lambda: c.sub(days(rn), days(bn))  # noqa: E731
    return c.seq(
        c.let("bn", c.call("span_to_invariant_duration", c.p("balanced"))),
        c.let("rn", c.call("round_increment_round", c.p("increment"), c.p("mode"), bn())),
        _ctx(c, "s", call, "span_convert_nanoseconds", lambda: c.p("largest")),
        *[c.set(c.v("s"), c.call("span_try_" + f, c.v("s"), _signed(c, b, f))) for f in CALENDAR[:3]],
        c.let("diff", c.call("relative_duration_sub", rn(), bn())),
        c.ret(
            c.new(
                NUDGE,
                span=c.v("s"),
                rounded_relative_end=c.call("relative_duration_add", c.p("relative_end"), c.v("diff")),
                grew_big_unit=c.eq(_sign_of(c, diff_days, "i64"), b("sign")),
            )
        ),
    )


def nudge_relative_calendar_fn(kind):
    calls = [
        "span_get_unit",
        "span_without_lower",
        "span_try_unit",
        "span_unit_start_and_end",
        "relative_duration_sub",
        "round_mode_round_by_duration",
        "signed_duration_abs",
    ]

    @fn(
        kind_name(kind, "span_nudge_relative_calendar"),
        [
            ("balanced", SPAN),
            ("relative_start", kind.ref),
            ("relative_end", kind.ref),
            ("increment", r.INCREMENT),
            ("mode", r.ROUND_MODE),
        ],
        NUDGE,
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_nudge_relative_calendar(c):
        """`Nudge::relative_calendar`: the progress from the truncated span to the next increment (both measured from
        the reference) rounded in nanoseconds."""
        inc = _pf(c, "increment")
        smallest = lambda: inc("unit")  # noqa: E731
        units, sign, trunc = (lambda: c.v("units")), (lambda: c.v("sign")), (lambda: c.v("truncated"))
        bounds = _of(c, "bounds")
        progress, inc_nanos, rounded = (lambda: c.v("progress")), (lambda: c.v("inc_nanos")), (lambda: c.v("rounded"))
        steps = c.div(c.get(rounded(), "secs"), c.get(inc_nanos(), "secs"))
        grew = c.eq(sign(), _sd_sign(c, lambda: c.call("relative_duration_sub", rounded(), progress())))
        return c.seq(
            c.let("units", c.wrap(inc("value"), "i64")),
            c.let("sign", c.wrap(c.get(c.p("balanced"), "sign"), "i64")),
            c.let("truncated", c.mul(units(), c.div(c.call("span_get_unit", c.p("balanced"), smallest()), units()))),
            c.let(
                "s",
                c.call("span_try_unit", c.call("span_without_lower", c.p("balanced"), smallest()), smallest(), trunc()),
            ),
            c.let(
                "bounds",
                c.call(
                    kind_name(kind, "span_unit_start_and_end"),
                    c.p("relative_start"),
                    c.v("s"),
                    smallest(),
                    c.mul(sign(), units()),
                ),
            ),
            c.let(
                "progress",
                c.call("relative_duration_sub", _ts_duration(c, lambda: c.p("relative_end")), bounds("start")),
            ),
            c.let(
                "inc_nanos",
                c.call("signed_duration_abs", c.call("relative_duration_sub", bounds("end"), bounds("start"))),
            ),
            c.let("rounded", c.call("round_mode_round_by_duration", c.p("mode"), progress(), inc_nanos())),
            c.let("grew", grew),
            c.let("s2", c.call("span_try_unit", c.v("s"), smallest(), c.add(trunc(), c.mul(units(), steps)))),
            c.ret(
                c.new(
                    NUDGE,
                    span=c.v("s2"),
                    rounded_relative_end=c.if_(c.v("grew"), bounds("end"), bounds("start")),
                    grew_big_unit=c.v("grew"),
                )
            ),
        )


nudge_relative_calendar_fn(CIVIL)


def nudge_bubble_fn(kind):
    calls = [
        "unit_rank",
        "span_without_lower",
        "span_get_unit",
        "span_try_unit",
        "relative_civil_checked_add",
        "relative_duration_sub",
    ]

    @fn(
        kind_name(kind, "span_nudge_bubble"),
        [("nudge", NUDGE), ("relative", kind.rspan), ("smallest", UNIT), ("largest", UNIT)],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_nudge_bubble(c):
        """`Nudge::bubble`: a rounding that grew carried into the larger units up to `largest` (into weeks only when
        `largest` is a week), while the reference plus the larger span doesn't pass the rounded end. jiff's loop over
        `Unit::next` from `max(smallest, day)` is unrolled over weeks, months and years (the sums of one unit never
        overflow)."""
        n = _pf(c, "nudge")
        balanced, sign = (lambda: c.v("balanced")), (lambda: c.v("sign"))
        i8 = lambda x: c.k(x, "i8")  # noqa: E731
        smallest_rank = lambda: c.v("sr")  # noqa: E731
        largest_rank = lambda: _rank(c, c.p("largest"))  # noqa: E731

        def step(u):
            start = lambda: c.v("start_" + u)  # noqa: E731
            end = lambda: c.v("end_" + u)  # noqa: E731
            threshold = c.call(kind_name(kind, "relative_civil_checked_add"), c.get(c.p("relative"), "start"), end())
            beyond = lambda: c.v("beyond_" + u)  # noqa: E731
            body = c.seq(
                c.let("start_" + u, c.call("span_without_lower", balanced(), _unit(c, u))),
                c.let(
                    "end_" + u,
                    c.call(
                        "span_try_unit",
                        start(),
                        _unit(c, u),
                        c.add(c.call("span_get_unit", start(), _unit(c, u)), c.wrap(sign(), "i64")),
                    ),
                ),
                c.let("th_" + u, threshold),
                c.let(
                    "beyond_" + u,
                    c.call("relative_duration_sub", n("rounded_relative_end"), _ts_duration(c, lambda: c.v("th_" + u))),
                ),
                c.if_(
                    c.or_(
                        c.eq(_sd_sign(c, beyond), i8(0)),
                        c.eq(_sd_sign(c, beyond), sign()),
                    ),
                    c.set(balanced(), end()),
                    c.brk("units"),
                ),
            )
            considered = c.lt(smallest_rank(), i8(RANK[u]))
            within = c.le(i8(RANK[u]), largest_rank())
            stmts = c.if_(c.and_(considered, c.not_(within)), c.brk("units"))
            if u == "week":
                skip = c.ne(largest_rank(), i8(RANK["week"]))
                return c.seq(stmts, c.if_(c.and_(considered, c.not_(skip)), body))
            return c.seq(stmts, c.if_(considered, body))

        return c.seq(
            c.if_(
                c.or_(c.not_(n("grew_big_unit")), c.eq(_rank(c, c.p("smallest")), i8(RANK["week"]))), c.ret(n("span"))
            ),
            c.let("sr", _rank(c, r.unit_max(c, lambda: c.p("smallest"), lambda: _unit(c, "day")))),
            c.let("balanced", n("span")),
            c.let("sign", n("span", "sign")),
            c.loop("units", step("week"), step("month"), step("year"), c.brk("units")),
            c.ret(balanced()),
        )


nudge_bubble_fn(CIVIL)


def relative_round_fn(kind):
    calls = [
        "relative_civil_into_relative_span",
        "unit_rank",
        "span_nudge_relative_calendar",
        "span_nudge_relative_invariant",
        "span_nudge_bubble",
    ]

    @fn(
        kind_name(kind, "span_relative_round"),
        [
            ("relative", kind.ref),
            ("span", SPAN),
            ("largest", UNIT),
            ("increment", r.INCREMENT),
            ("mode", r.ROUND_MODE),
        ],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, calls) + kind.round_calls,
    )
    def span_relative_round(c):
        """`Relative::round` of a civil reference: the span balanced up to `largest`, nudged (by calendar lengths for an
        increment of weeks or more, invariantly otherwise) and bubbled up."""
        rs = _of(c, "rs")
        inc = _pf(c, "increment")
        calendar = c.call(
            kind_name(kind, "span_nudge_relative_calendar"),
            rs("span"),
            rs("start"),
            rs("end"),
            c.p("increment"),
            c.p("mode"),
        )
        invariant = c.call(
            "span_nudge_relative_invariant",
            rs("span"),
            _ts_duration(c, lambda: rs("end")),
            c.p("largest"),
            c.p("increment"),
            c.p("mode"),
        )
        return c.seq(
            c.let(
                "rs",
                c.call(
                    kind_name(kind, "relative_civil_into_relative_span"), c.p("relative"), c.p("largest"), c.p("span")
                ),
            ),
            c.if_(c.eq(rs("span", "sign"), c.k(0, "i8")), c.ret(rs("span"))),
            c.let("nudge", kind.nudge(c, inc, lambda: c.p("largest"), calendar, invariant)),
            c.ret(c.call(kind_name(kind, "span_nudge_bubble"), c.v("nudge"), c.v("rs"), inc("unit"), c.p("largest"))),
        )


relative_round_fn(CIVIL)


# --- the span methods with a relative reference (factories over the kind of reference) ---


def _largest_both(c):
    return r.unit_max(
        c, lambda: c.call("span_largest_unit", c.p("span")), lambda: c.call("span_largest_unit", c.p("other"))
    )


RELATIVE_ADD_CALLS = ["span_largest_unit", "unit_rank", "relative_civil_new", "relative_civil_checked_add"]
RELATIVE_ADD_CALLS += ["relative_civil_until"]


def _add_relative_fn(kind, name, arg, ty, invariant_add, relative_add):
    """`Span::checked_add((arg, relative))` (`arg` a span or a signed duration): relative to a reference, the span
    from it to it plus the span and `arg`, up to the largest unit of both spans (of the span, for a duration); the
    invariant addition `invariant_add` (span.py's, with `days_are_24_hours`) otherwise."""
    base = kind_calls(kind, RELATIVE_ADD_CALLS)
    relative_add = kind_name(kind, relative_add)
    calls = base + sorted({invariant_add, relative_add} - set(base))

    @fn(kind_name(kind, name), [("span", SPAN), (arg, ty), ("relative", kind.param)], SPAN, fallible=True, calls=calls)
    def add_relative(c):
        invariant = lambda: c.ret(c.call(invariant_add, c.p("span"), c.p(arg), c.k(True, "bool")))  # noqa: E731

        def body(start_stmt, start):
            return [
                start_stmt(),
                c.let("mid", c.call(kind_name(kind, "relative_civil_checked_add"), start(), c.p("span"))),
                c.let("end", c.call(relative_add, c.v("mid"), c.p(arg))),
                c.ret(c.call(kind_name(kind, "relative_civil_until"), start(), c.v("unit"), c.v("end"))),
            ]

        largest = _largest_both(c) if ty == SPAN else c.call("span_largest_unit", c.p("span"))
        return c.seq(c.let("unit", largest), kind.by_relative(c, lambda: c.v("unit"), invariant, body))


def _sub_relative_fns(kind):
    """`Span::checked_sub((other, relative))` and its signed duration form: the negated argument added."""
    add, add_d = kind_name(kind, "span_checked_add_relative"), kind_name(kind, "span_checked_add_duration_relative")

    @fn(
        kind_name(kind, "span_checked_sub_relative"),
        [("span", SPAN), ("other", SPAN), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=["span_negate", add],
    )
    def checked_sub_relative(c):
        neg = c.call("span_negate", c.p("other"))
        return c.ret(c.call(add, c.p("span"), neg, c.p("relative")))

    @fn(
        kind_name(kind, "span_checked_sub_duration_relative"),
        [("span", SPAN), ("duration", d.SD), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=[add_d],
    )
    def checked_sub_duration_relative(c):
        """`SignedDuration::MIN` negates into an unsigned duration, beyond a signed one's range."""
        dur = lambda: c.p("duration")  # noqa: E731
        return c.seq(
            c.if_(d.secs_is_min(c, dur), c.fail("duration_range_unsigned")),
            c.ret(c.call(add_d, c.p("span"), d.sd_neg(c, dur), c.p("relative"))),
        )


def _compare_relative_fn(kind):
    calls = ["span_largest_unit", "unit_rank", "relative_civil_new", "relative_civil_checked_add", "span_compare"]

    @fn(
        kind_name(kind, "span_compare_relative"),
        [("span", SPAN), ("other", SPAN), ("relative", kind.param)],
        "i8",
        fallible=True,
        calls=kind_calls(kind, calls),
    )
    def span_compare_relative(c):
        """jiff's `Span::compare((other, relative))`: relative to a reference, the order of the reference plus each
        span (as timestamps)."""
        invariant = lambda: c.ret(c.call("span_compare", c.p("span"), c.p("other"), c.k(True, "bool")))  # noqa: E731
        add = kind_name(kind, "relative_civil_checked_add")

        def body(start_stmt, start):
            return [
                start_stmt(),
                c.let("end1", c.call(add, start(), c.p("span"))),
                c.let("end2", c.call(add, start(), c.p("other"))),
                c.ret(
                    _cmp_sd(
                        c,
                        lambda: _ts_duration(c, lambda: c.v("end1")),
                        lambda: _ts_duration(c, lambda: c.v("end2")),
                    )
                ),
            ]

        return c.seq(c.let("unit", _largest_both(c)), kind.by_relative(c, lambda: c.v("unit"), invariant, body))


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
    "i128_mul",
]


def _total_relative_fn(kind):
    @fn(
        kind_name(kind, "span_total_relative"),
        [("span", SPAN), ("unit", UNIT), ("relative", kind.param)],
        "f64",
        fallible=True,
        calls=kind_calls(kind, TOTAL_CALLS),
    )
    def span_total_relative(c):
        """jiff's `Span::total((unit, relative))`: relative to a reference and to a unit of days or more, the span's
        units of `unit` plus the fraction of the next one covered (lengths measured from the reference)."""
        invariant = lambda: c.ret(c.call("span_total", c.p("span"), c.p("unit"), c.k(True, "bool")))  # noqa: E731
        rs, bounds = _of(c, "rs"), _of(c, "bounds")
        sign = lambda: c.wrap(rs("span", "sign"), "i64")  # noqa: E731

        def nanos_f64(a, b):
            diff = lambda: c.call("relative_duration_sub", a(), b())  # noqa: E731
            return c.call("i128_to_f64", r.sd_nanos(c, diff))

        def body(start_stmt, start):
            fraction = c.div(
                nanos_f64(lambda: _ts_duration(c, lambda: rs("end")), lambda: bounds("start")),
                nanos_f64(lambda: bounds("end"), lambda: bounds("start")),
            )
            unit_val = c.to_float(c.call("span_get_unit", rs("span"), c.p("unit")))
            return [
                start_stmt(),
                c.let(
                    "rs",
                    c.call(kind_name(kind, "relative_civil_into_relative_span"), start(), c.p("unit"), c.p("span")),
                ),
                c.if_(
                    _rank_cmp(c, c.lt, c.p("unit"), "day"),
                    c.ret(c.call("span_total", rs("span"), c.p("unit"), c.k(True, "bool"))),
                ),
                c.let(
                    "bounds",
                    c.call(
                        kind_name(kind, "span_unit_start_and_end"),
                        rs("start"),
                        c.call("span_without_lower", rs("span"), c.p("unit")),
                        c.p("unit"),
                        sign(),
                    ),
                ),
                c.ret(c.add(unit_val, c.mul(fraction, c.to_float(sign())))),
            ]

        largest = lambda: c.call("span_largest_unit", c.p("span"))  # noqa: E731
        return c.seq(
            c.let("max", r.unit_max(c, lambda: c.p("unit"), largest)),
            kind.by_relative(c, lambda: c.v("max"), invariant, body),
        )


ROUND_RELATIVE_CALLS = ["span_largest_unit", "unit_rank", "round_increment_for_span", "span_round"]
ROUND_RELATIVE_CALLS += ["relative_civil_new", "span_relative_round"]


def _round_relative_fn(kind):
    @fn(
        kind_name(kind, "span_round_relative"),
        [("span", SPAN), ("options", ROUND_BUILDER), ("relative", kind.param)],
        SPAN,
        fallible=True,
        calls=kind_calls(kind, ROUND_RELATIVE_CALLS),
    )
    def span_round_relative(c):
        """jiff's `Span::round(options.relative(relative))`: the increment and units checked first (as
        `SpanRound::round` does), then rounded invariantly (span.py's `span_round` with `days_are_24_hours`) or
        relative to the reference."""
        o = lambda f: c.get(c.p("options"), f)  # noqa: E731
        existing, largest = (lambda: c.v("existing")), (lambda: c.v("largest"))
        invariant = lambda: c.ret(c.call("span_round", c.p("span"), _round_d24(c, o)))  # noqa: E731

        def body(start_stmt, start):
            return [
                start_stmt(),
                c.ret(
                    c.call(
                        kind_name(kind, "span_relative_round"), start(), c.p("span"), largest(), c.v("inc"), o("mode")
                    )
                ),
            ]

        return c.seq(
            c.let("existing", c.call("span_largest_unit", c.p("span"))),
            c.let("largest", _largest_or(c, o, r.unit_max(c, lambda: o("smallest"), existing))),
            c.let("max", r.unit_max(c, existing, largest)),
            c.let("inc", c.call("round_increment_for_span", o("smallest"), o("increment"))),
            c.if_(
                c.lt(_rank(c, largest()), _rank(c, o("smallest"))),
                c.fail(
                    "unit_largest_smaller_than_smallest",
                    c.new(sp.UNIT_RANGE, smallest=o("smallest"), largest=largest()),
                ),
            ),
            kind.by_relative(c, lambda: c.v("max"), invariant, body),
        )


TO_DURATION_CALLS = ["span_largest_unit", "unit_rank", "span_to_duration_days_are_24_hours", "relative_civil_new"]
TO_DURATION_CALLS += ["relative_civil_into_relative_span", "span_to_invariant_duration"]


def _to_duration_relative_fn(kind):
    @fn(
        kind_name(kind, "span_to_duration_relative"),
        [("span", SPAN), ("relative", kind.param)],
        d.SD,
        fallible=True,
        calls=kind_calls(kind, TO_DURATION_CALLS),
    )
    def span_to_duration_relative(c):
        """jiff's `Span::to_duration(relative)`: relative to a reference, the span balanced up to seconds (any error
        there is jiff's `ToDurationCivil`, the kind's `span_to_duration_civil_failed`)."""
        invariant = lambda: c.ret(c.call("span_to_duration_days_are_24_hours", c.p("span")))  # noqa: E731
        failed = kind_name(kind, "span_to_duration_civil_failed")

        def body(start_stmt, start):
            into = kind_name(kind, "relative_civil_into_relative_span")
            balanced = r.call_result(c, into, start(), _unit(c, "second"), c.p("span"))
            return [
                start_stmt(failed),
                _ctx(c, "rs", balanced, failed),
                c.ret(c.call("span_to_invariant_duration", c.get(c.v("rs"), "span"))),
            ]

        return c.seq(
            c.let("max", c.call("span_largest_unit", c.p("span"))),
            kind.by_relative(c, lambda: c.v("max"), invariant, body),
        )


def span_relative_fns(kind):
    """The span methods relative to the kind's reference (`span_checked_add_relative`, ... in the kind's names)."""
    _add_relative_fn(kind, "span_checked_add_relative", "other", SPAN, "span_checked_add", "relative_civil_checked_add")
    _add_relative_fn(
        kind,
        "span_checked_add_duration_relative",
        "duration",
        d.SD,
        "span_checked_add_duration",
        "relative_civil_checked_add_duration",
    )
    _sub_relative_fns(kind)
    _compare_relative_fn(kind)
    _total_relative_fn(kind)
    _round_relative_fn(kind)
    _to_duration_relative_fn(kind)


span_relative_fns(CIVIL)


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def _days_from_civil(y, m, dd):
    y -= 1 if m <= 2 else 0
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + dd - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468


def rc(datetime):
    """A `relative_civil` argument: the datetime and its UTC timestamp (seconds and nanoseconds of one sign)."""
    dd, t = datetime["date"], datetime["time"]
    secs = t["hour"] * 3600 + t["minute"] * 60 + t["second"]
    total = (_days_from_civil(dd["year"], dd["month"], dd["day"]) * SECS_PER_CIVIL_DAY + secs) * NANOS_PER_SEC
    total += t["subsec_nanosecond"]
    second = abs(total) // NANOS_PER_SEC * (1 if total >= 0 else -1)
    return {"datetime": datetime, "timestamp": {"second": second, "nanosecond": total - second * NANOS_PER_SEC}}


def _dt(y, mo, dd, h=0, mi=0, s=0, ns=0):
    return tm.dt(cv.date(y, mo, dd), tm.time(h, mi, s, ns))


def civil_rel(datetime):
    return {"civil": datetime}


D24 = "days_are_24_hours"
MIDNIGHT = tm.time(0, 0, 0, 0)
DT_A = _dt(2024, 1, 31)
DT_B = _dt(2024, 2, 29, 12, 30, 0, 500_000_000)
DT_C = _dt(1969, 12, 31, 23, 59, 59, 999_999_999)
# the last datetime whose next day has no UTC timestamp, and datetimes without one
DT_NEAR_MAX = _dt(9999, 12, 30)
DT_NEAR_MIN = _dt(-9999, 1, 3)
DT_MIN = _dt(-9999, 1, 1)
DT_MAX = _dt(9999, 12, 31, 23, 59, 59, 999_999_999)
REL_A, REL_B, REL_NEAR_MAX, REL_MIN = [civil_rel(x) for x in [DT_A, DT_B, DT_NEAR_MAX, DT_MIN]]
RC_A, RC_B, RC_NEAR_MAX, RC_C = [rc(x) for x in [DT_A, DT_B, DT_NEAR_MAX, DT_C]]

sspan = sp.span
ZERO = sspan()
TIME_S = sspan(hours=26, minutes=61, seconds=59, milliseconds=1500, nanoseconds=999)
TIME_NEG = sspan(hours=-1, minutes=-30, nanoseconds=-5)
MONTH = sspan(months=1)
MONTH_DAYS = sspan(months=1, days=15)
YEARS = sspan(years=2, months=3, days=4)
MONTHS_NEG = sspan(months=-1, hours=-12)
YEAR_NEG = sspan(years=-1, months=-6, days=-20)
DAYS = sspan(days=45, hours=13)
WEEK = sspan(weeks=1)
MAXIMAL_TIME = sspan(**{f: BOUND[sp.BOUND_OF[f]].max for f in TIME_FIELDS})

case("span_relative_to_from_date", cv.date(2024, 1, 31))
case("span_relative_to_from_datetime", DT_B)
case("span_relative_to_days_are_24_hours")

for _s, _u in [(YEARS, "year"), (YEAR_NEG, "day"), (TIME_NEG, "nanosecond"), (YEARS, "hour")]:
    case("span_get_unit", _s, _u)
for _s, _u, _v in [(YEARS, "month", -7), (ZERO, "week", 3), (TIME_NEG, "minute", 0), (sspan(hours=2), "hour", 0)]:
    case("span_try_unit", _s, _u, _v)
case("span_try_unit", ZERO, "year", 20000)
for _s, _u in [(YEARS, "month"), (DAYS, "day"), (sspan(days=1), "hour"), (YEAR_NEG, "year")]:
    case("span_only_lower", _s, _u)
    case("span_without_lower", _s, _u)

for _x in [DT_A, DT_C, DT_NEAR_MIN, DT_MIN, DT_MAX]:
    case("relative_civil_new", _x)
for _r, _s in [(RC_A, MONTH), (RC_B, YEAR_NEG), (RC_NEAR_MAX, sspan(days=1)), (RC_A, sspan(years=19998))]:
    case("relative_civil_checked_add", _r, _s)
for _r, _sd in [(RC_A, d.sd(86400 * 31, 5)), (RC_C, d.sd(0, 1)), (RC_NEAR_MAX, d.sd(86400)), (RC_A, d.SD_MAX)]:
    case("relative_civil_checked_add_duration", _r, _sd)
for _r, _u, _o in [
    (RC_A, "month", RC_B),
    (RC_B, "year", RC_A),
    (RC_A, "hour", RC_C),
    (rc(DT_NEAR_MIN), "nanosecond", RC_NEAR_MAX),
]:
    case("relative_civil_until", _r, _u, _o)
for _r, _u, _s in [(RC_A, "year", sspan(days=400)), (RC_B, "month", YEAR_NEG), (RC_A, "nanosecond", sspan(days=-1))]:
    case("relative_civil_into_relative_span", _r, _u, _s)
case("relative_civil_into_relative_span", RC_NEAR_MAX, "day", sspan(days=1))
case("relative_civil_into_relative_span", rc(DT_NEAR_MIN), "nanosecond", sspan(years=10000))
for _a, _b in [(d.sd(1, 600_000_000), d.sd(0, 500_000_000)), (d.sd(-5, -1), d.sd(7)), (d.sd(-1, -1), d.sd(1, 1))]:
    case("relative_duration_add", _a, _b)
    case("relative_duration_sub", _a, _b)
for _r, _s, _u, _a in [
    (RC_A, MONTH, "month", 1),
    (RC_B, sspan(years=-1), "year", -1),
    (RC_A, ZERO, "day", 1),
    (RC_A, ZERO, "month", 0),
    (RC_NEAR_MAX, ZERO, "day", 1),
]:
    case("span_unit_start_and_end", _r, _s, _u, _a)

# --- time arithmetic ---

T_A = tm.time(23, 30, 0, 0)
T_B = tm.time(0, 0, 0, 1)
T_C = tm.time(12, 0, 59, 999_999_999)
for _t, _s in [
    (T_A, sspan(hours=1)),
    (T_B, sspan(hours=-25, nanoseconds=-1)),
    (T_C, TIME_S),
    (T_A, WEEK),
    (T_A, MONTHS_NEG),
    (T_B, MAXIMAL_TIME),
]:
    case("time_overflowing_add", _t, _s)
for _t, _sd in [(T_A, d.sd(90000)), (T_B, d.sd(-1, -1)), (T_C, d.sd(1, 1)), (T_A, d.SD_MAX), (T_B, d.SD_MIN)]:
    case("time_overflowing_add_duration", _t, _sd)
TIME_SPANS = [sspan(minutes=29), sspan(hours=1), sspan(nanoseconds=-1), sspan(days=1), MAXIMAL_TIME, ZERO]
TIME_SDS = [d.sd(1799, 999_999_999), d.sd(1800), d.sd(-1, -1), d.SD_MAX, d.SD_MIN]
for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub", "wrapping_add", "wrapping_sub"]:
    for _t in [T_A, T_B] if _name.startswith("checked") else [T_A]:
        for _s in TIME_SPANS:
            case("time_" + _name, _t, _s)
        for _sd in TIME_SDS:
            case("time_" + _name + "_duration", _t, _sd)
case("time_wrapping_add", T_C, sspan(nanoseconds=-I64_MAX))
case("time_wrapping_sub", T_C, sspan(hours=-(BOUND["span_hours"].max)))

# --- the difference builders ---

B = sp.builder
for _t, _v in [("date", cv.date(2024, 2, 29)), ("datetime", DT_B), ("time", T_C)]:
    case(_t + "_difference_new", _v)
    _base = {_t: _v, "round": B(None, "day" if _t == "date" else "nanosecond", "trunc")}
    case(_t + "_difference_smallest", _base, "month")
    case(_t + "_difference_largest", _base, "week")
    case(_t + "_difference_mode", _base, "half_even")
    case(_t + "_difference_increment", _base, 5)


def diff(t, value, largest=None, smallest=None, mode="trunc", inc=1):
    if smallest is None:
        smallest = "day" if t == "date" else "nanosecond"
    return {t: value, "round": B(largest, smallest, mode, inc)}


# the spans between, unrounded (`*_with_largest_unit`: smallest unit and increment 1, or a unit error)
for _o, _t in [
    (diff("time", T_A), T_B),
    (diff("time", T_B, "minute"), T_A),
    (diff("time", T_C, "nanosecond"), T_A),
    (diff("time", T_C, "day"), T_A),
    (diff("time", T_C, None, "day"), T_A),
    (diff("time", T_A), T_A),
]:
    case("time_difference_until_with_largest_unit", _o, _t)
for _o, _t in [
    (diff("time", T_A, None, "minute", "half_expand"), T_C),
    (diff("time", T_C, "minute", "second", "ceil", 15), T_B),
    (diff("time", T_A, "hour", "hour", "half_even"), T_C),
    (diff("time", T_C, "year"), T_B),
    (diff("time", T_C, None, "minute", "trunc", 7), T_B),
]:
    case("time_until", _t, _o)
    case("time_since", _t, _o)
for _a, _b in [(T_A, T_B), (T_C, T_A)]:
    case("time_duration_until", _a, _b)
    case("time_duration_since", _a, _b)

# --- date arithmetic ---

D_A = cv.date(2024, 1, 31)
D_B = cv.date(2024, 2, 29)
D_MAX = cv.date(9999, 12, 31)
D_MIN = cv.date(-9999, 1, 1)
for _dd, _s in [
    (D_A, MONTH),
    (D_B, sspan(years=1)),
    (D_B, sspan(years=-4, months=-1)),
    (cv.date(2024, 3, 31), sspan(months=-1, days=-1)),
    (D_A, sspan(hours=48, minutes=1)),
    (D_A, sspan(hours=-23)),
    (D_A, sspan(weeks=3, days=2, hours=24)),
    (D_A, sspan(days=-2)),
    (D_A, ZERO),
    (D_MAX, sspan(days=1)),
    (D_MAX, sspan(months=1)),
    (D_MIN, sspan(months=-1)),
    (D_MIN, sspan(years=19998)),
    (D_A, sspan(years=-19998)),
    (D_MIN, sspan(weeks=BOUND["span_weeks"].max)),
    (D_A, MAXIMAL_TIME),
]:
    case("date_checked_add", _dd, _s)
DATE_SDS = [d.sd(86400 * 3 // 2), d.sd(-86399, -999_999_999), d.sd(-86400), d.SD_MAX, d.SD_MIN]
for _sd in DATE_SDS:
    for _dd in [D_A, D_MAX]:
        case("date_checked_add_duration", _dd, _sd)
        case("date_checked_sub_duration", _dd, _sd)
        case("date_saturating_add_duration", _dd, _sd)
        case("date_saturating_sub_duration", _dd, _sd)
for _s in [MONTH, sspan(days=-1), sspan(years=19998)]:
    for _dd in [D_A, D_MIN]:
        case("date_checked_sub", _dd, _s)
        case("date_saturating_add", _dd, _s)
        case("date_saturating_sub", _dd, _s)

for _o, _dd in [
    (diff("date", D_B), D_A),
    (diff("date", D_A, "month"), D_B),
    (diff("date", cv.date(2025, 2, 28), "year"), D_B),
    (diff("date", D_B, "year"), cv.date(2025, 2, 28)),
    (diff("date", cv.date(2024, 3, 30), "month"), D_A),
    (diff("date", D_A, "month"), cv.date(2024, 3, 30)),
    (diff("date", cv.date(2023, 12, 31), "year"), cv.date(2025, 1, 1)),
    (diff("date", D_MAX, "week"), D_MIN),
    (diff("date", D_MAX, "month"), D_MIN),
    (diff("date", D_MIN, "year"), D_MAX),
    (diff("date", D_A, "hour"), D_B),
    (diff("date", D_A, None, "hour"), D_B),
    (diff("date", D_A, "year"), D_A),
]:
    case("date_difference_since_with_largest_unit", _o, _dd)
for _o, _dd in [
    (diff("date", D_B, "year", "month", "half_expand"), D_A),
    (diff("date", cv.date(2024, 8, 15), "year", "month", "half_even"), D_A),
    (diff("date", cv.date(2026, 7, 1), None, "year", "ceil"), D_B),
    (diff("date", cv.date(2024, 3, 20), None, "week", "half_expand"), D_A),
    (diff("date", cv.date(2024, 3, 20), None, "day", "floor", 10), D_A),
    (diff("date", D_A, "month"), D_B),
    (diff("date", D_MAX, "year", "year", "expand"), D_MIN),
    (diff("date", D_A, None, "minute"), D_B),
]:
    case("date_until", _dd, _o)
    case("date_since", _dd, _o)
for _a, _b in [(D_A, D_B), (D_MAX, D_MIN)]:
    case("date_duration_until", _a, _b)
    case("date_duration_since", _a, _b)

# --- datetime arithmetic ---

DT_LATE = _dt(9999, 12, 31, 23)
for _x, _s in [
    (DT_A, MONTH_DAYS),
    (DT_B, sspan(years=1, hours=12)),
    (DT_B, sspan(hours=-36, nanoseconds=-500_000_000)),
    (DT_C, sspan(nanoseconds=1)),
    (DT_A, YEAR_NEG),
    (DT_A, ZERO),
    (DT_A, MAXIMAL_TIME),
    (_dt(9999, 12, 31), MONTH),
    (_dt(9999, 12, 31), sspan(months=1, hours=1)),
    (DT_LATE, sspan(hours=2)),
    (_dt(9999, 12, 30, 23), sspan(days=1, hours=2)),
    (_dt(-9999, 1, 1), sspan(nanoseconds=-1)),
]:
    case("datetime_checked_add", _x, _s)
DATETIME_SDS = [d.sd(3600, 1), d.sd(-86400 * 40, -1), d.SD_MAX, d.SD_MIN]
for _sd in DATETIME_SDS + [d.sd(7200)]:
    for _x in [DT_B, DT_LATE]:
        case("datetime_checked_add_duration", _x, _sd)
for _sd in DATETIME_SDS:
    for _x in [DT_B, DT_MIN]:
        case("datetime_checked_sub_duration", _x, _sd)
        case("datetime_saturating_add_duration", _x, _sd)
        case("datetime_saturating_sub_duration", _x, _sd)
for _s in [MONTH_DAYS, sspan(nanoseconds=-1), sspan(years=19998)]:
    for _x in [DT_B, DT_MIN]:
        case("datetime_checked_sub", _x, _s)
        case("datetime_saturating_add", _x, _s)
        case("datetime_saturating_sub", _x, _s)

for _o, _x in [
    (diff("datetime", DT_B), DT_A),
    (diff("datetime", DT_B, "year"), DT_A),
    (diff("datetime", DT_A, "month"), DT_B),
    (diff("datetime", _dt(2024, 3, 1, 6), "month"), DT_B),
    (diff("datetime", DT_B, "week"), DT_C),
    (diff("datetime", DT_C, "hour"), DT_B),
    (diff("datetime", DT_MAX, "nanosecond"), DT_MIN),
    (diff("datetime", DT_MAX, "year"), DT_MIN),
    (diff("datetime", DT_A), DT_B),
    (diff("datetime", DT_A, "year"), DT_A),
]:
    case("datetime_difference_until_with_largest_unit", _o, _x)
for _o, _x in [
    (diff("datetime", DT_B, "year", "day", "half_expand"), DT_A),
    (diff("datetime", DT_B, None, "hour", "ceil", 5), DT_C),
    (diff("datetime", DT_B, "month", "minute", "half_even", 15), DT_A),
    (diff("datetime", _dt(2024, 3, 15, 12), "year", "month", "half_expand"), DT_A),
    (diff("datetime", _dt(2024, 3, 15, 12), None, "week", "half_expand"), DT_A),
    (diff("datetime", DT_MAX, "year", "year", "expand"), DT_MIN),
    (diff("datetime", DT_B, "hour", "day"), DT_A),
    (diff("datetime", DT_B, None, "hour", "trunc", 7), DT_A),
]:
    case("datetime_until", _x, _o)
    case("datetime_since", _x, _o)
for _a, _b in [(DT_A, DT_B), (DT_MAX, DT_MIN)]:
    case("datetime_duration_until", _a, _b)
    case("datetime_duration_since", _a, _b)

# --- rounding relative to a civil datetime ---

for _bal, _end, _lg, _inc, _m in [
    (sspan(days=1, hours=13), d.sd(1706745600 + 86400 + 13 * 3600), "day", r.increment("day", 1), "half_expand"),
    (sspan(months=-1, hours=-11), d.sd(-1000), "month", r.increment("hour", 6), "ceil"),
    (sspan(weeks=1, minutes=1), d.sd(0), "nanosecond", r.increment("minute", 1), "trunc"),
]:
    case("span_nudge_relative_invariant", _bal, _end, _lg, _inc, _m)
for _bal, _start, _end, _inc, _m in [
    (sspan(months=1, days=15), RC_A, rc(_dt(2024, 3, 15)), r.increment("month", 1), "half_expand"),
    (sspan(years=-1, months=-6), RC_B, rc(_dt(2022, 8, 29, 12, 30, 0, 500_000_000)), r.increment("year", 1), "floor"),
    (sspan(days=10), RC_A, rc(_dt(2024, 2, 10)), r.increment("week", 2), "half_even"),
]:
    case("span_nudge_relative_calendar", _bal, _start, _end, _inc, _m)


def nudge(span_, end, grew):
    return {"span": span_, "rounded_relative_end": end, "grew_big_unit": grew}


def relspan(start, end, span_):
    return {"span": span_, "start": start, "end": end}


_RS_A = relspan(RC_A, rc(_dt(2024, 12, 31)), sspan(months=11))
for _n, _rs, _sm, _lg in [
    (nudge(sspan(months=12), d.sd(1735603200 + 86400), True), _RS_A, "month", "year"),
    (nudge(sspan(months=12), d.sd(1735603200 + 86400), True), _RS_A, "month", "month"),
    (nudge(sspan(months=12), d.sd(1735603200 + 86400), False), _RS_A, "month", "year"),
    (nudge(sspan(days=7), d.sd(1706745600 + 6 * 86400), True), relspan(RC_A, RC_A, sspan(days=6)), "day", "week"),
    (nudge(sspan(days=7), d.sd(1706745600 + 6 * 86400), True), relspan(RC_A, RC_A, sspan(days=6)), "day", "month"),
    (nudge(sspan(weeks=1), d.sd(0), True), _RS_A, "week", "year"),
]:
    case("span_nudge_bubble", _n, _rs, _sm, _lg)
for _r, _s, _lg, _inc, _m in [
    (RC_A, MONTH_DAYS, "year", r.increment("month", 1), "half_expand"),
    (RC_B, YEAR_NEG, "year", r.increment("day", 1), "trunc"),
    (RC_A, DAYS, "month", r.increment("hour", 12), "half_even"),
    (RC_A, ZERO, "year", r.increment("year", 1), "expand"),
    (RC_A, sspan(days=-20), "month", r.increment("month", 1), "expand"),
]:
    case("span_relative_round", _r, _s, _lg, _inc, _m)

# --- the span methods with a relative reference ---

RELS = [REL_A, REL_B, D24, REL_NEAR_MAX, REL_MIN]
for _a, _b in [
    (MONTH, sspan(days=1)),
    (sspan(days=30), sspan(hours=-1)),
    (TIME_S, TIME_NEG),
    (YEARS, MONTHS_NEG),
    (WEEK, sspan(days=1)),
    (ZERO, ZERO),
]:
    for _r in RELS:
        case("span_checked_add_relative", _a, _b, _r)
    for _r in [REL_A, D24]:
        case("span_checked_sub_relative", _a, _b, _r)
case("span_checked_add_relative", sspan(years=19998), sspan(years=1), REL_A)
for _s, _sd in [
    (MONTH, d.sd(86400)),
    (sspan(years=1), d.sd(-1, -5)),
    (TIME_S, d.sd(3600)),
    (sspan(days=1), d.SD_MIN),
    (MONTH, d.SD_MAX),
    (sspan(seconds=1), d.SD_MAX),
]:
    for _r in [REL_A, D24, REL_NEAR_MAX]:
        case("span_checked_add_duration_relative", _s, _sd, _r)
    for _r in [REL_B, D24]:
        case("span_checked_sub_duration_relative", _s, _sd, _r)
for _a, _b, _rs in [
    (MONTH, sspan(days=30), [REL_A, REL_B, D24]),
    (sspan(months=1), sspan(days=29), [REL_B]),
    (sspan(years=1), sspan(days=365), [REL_A, civil_rel(_dt(2023, 3, 1))]),
    (TIME_S, TIME_NEG, [REL_A, D24]),
    (WEEK, sspan(days=7), [REL_A, D24]),
    (sspan(days=1), ZERO, [REL_NEAR_MAX, REL_MIN]),
]:
    for _r in _rs:
        case("span_compare_relative", _a, _b, _r)
        case("span_compare_relative", _b, _a, _r)
for _s, _u, _rs in [
    (MONTH_DAYS, "month", [REL_A, REL_B]),
    (sspan(years=1), "day", [REL_A, REL_B, D24]),
    (DAYS, "month", [REL_A]),
    (MONTHS_NEG, "day", [REL_A, REL_B]),
    (YEAR_NEG, "year", [REL_A]),
    (sspan(days=1), "hour", [REL_A, D24]),
    (DAYS, "week", [REL_A, D24]),
    (ZERO, "day", [REL_A]),
    (ZERO, "hour", [REL_A]),
    (TIME_S, "minute", [REL_MIN]),
    (MONTH, "day", [REL_NEAR_MAX, REL_MIN]),
]:
    for _r in _rs:
        case("span_total_relative", _s, _u, _r)
ROUND_RELATIVE = [
    B(None, "month"),
    B("year", "day"),
    B(None, "day", "ceil"),
    B(None, "year", "trunc"),
    B("day", "hour"),
    B(None, "week", "half_expand", 2),
    B(None, "day", "half_even", 7),
    B("hour", "minute"),
]
ROUND_RELATIVE_ONCE = [B("day", "month"), B(None, "hour", "half_expand", 7), B("month", "day", d24=True)]
for _i, _s in enumerate([MONTH_DAYS, DAYS, YEAR_NEG, sspan(hours=36), TIME_NEG, ZERO]):
    for _b in ROUND_RELATIVE + (ROUND_RELATIVE_ONCE if _i == 0 else []):
        for _r in [REL_A, REL_B] if _i in [0, 2] else [REL_A]:
            case("span_round_relative", _s, _b, _r)
for _s, _b, _r in [
    (DAYS, B("week", "day"), D24),
    (MONTH_DAYS, B(None, "day"), D24),
    (TIME_S, B(None, "hour"), D24),
    (MONTH, B(None, "day"), REL_NEAR_MAX),
    (MONTH, B(None, "day"), REL_MIN),
    (TIME_S, B(None, "minute"), REL_MIN),
    (sspan(days=-1), B("nanosecond", "nanosecond", d24=True), REL_A),
]:
    case("span_round_relative", _s, _b, _r)
for _s in [MONTH, sspan(days=2), TIME_S, sspan(years=1, days=1), ZERO, sspan(weeks=-1, nanoseconds=-1)]:
    for _r in [REL_A, D24, REL_MIN]:
        case("span_to_duration_relative", _s, _r)
case("span_to_duration_relative", MONTH, REL_NEAR_MAX)
case("span_to_duration_relative", sspan(years=1), REL_B)

# --- the oracle (oracle.py) ---

RUST_UNITS = r.RUST_UNITS


def _rust_rc(a):
    t = a["timestamp"]
    return "RC({}, jiff::Timestamp::new({}, {}).unwrap())".format(
        tm._jiff_datetime(a["datetime"]), t["second"], t["nanosecond"]
    )


def _rust_difference(t, rust, value):
    def make(a):
        b = a["round"]
        more = ""
        if "some" in b["largest"]:
            more += ".largest(jiff::Unit::{})".format(RUST_UNITS[b["largest"]["some"]])
        return r.rust_builder("jiff::civil::" + rust, b, more).replace("::new()", "::new(" + value(a[t]) + ")", 1)

    return make


def _rust_rel(a):
    return "Rel::D24" if a == D24 else "Rel::Civil({})".format(tm._jiff_datetime(a["civil"]))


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
for _t, _rust in [("date", "DateDifference"), ("datetime", "DateTimeDifference"), ("time", "TimeDifference")]:
    _p = {"date": "{DD0}", "datetime": "{DTD0}", "time": "{TD0}"}[_t]
    _v = {"date": "{D0}", "datetime": "{DT0}", "time": "{T0}"}[_t]
    ORACLE[_t + "_difference_new"] = "jiff::civil::" + _rust + "::new(" + _v + ")"
    ORACLE[_t + "_difference_smallest"] = _p + ".smallest(jiff::Unit::{U1})"
    ORACLE[_t + "_difference_largest"] = _p + ".largest(jiff::Unit::{U1})"
    ORACLE[_t + "_difference_mode"] = _p + ".mode(jiff::RoundMode::{M1})"
    ORACLE[_t + "_difference_increment"] = _p + ".increment({a1})"
    _arg = {"date": "D", "datetime": "DT", "time": "T"}[_t]
    for _name in ["until", "since"]:
        ORACLE[_t + "_" + _name] = "{" + _arg + "0}." + _name + "(" + _p.replace("0", "1") + ")"
        ORACLE[_t + "_duration_" + _name] = "{" + _arg + "0}.duration_" + _name + "({" + _arg + "1})"
    for _name in ["checked_add", "checked_sub"]:
        ORACLE[_t + "_" + _name] = "{" + _arg + "0}." + _name + "({SP1})"
        ORACLE[_t + "_" + _name + "_duration"] = "{" + _arg + "0}." + _name + "({S1})"
    for _name in ["saturating_add", "saturating_sub"] + (["wrapping_add", "wrapping_sub"] if _t == "time" else []):
        ORACLE[_t + "_" + _name] = "{" + _arg + "0}." + _name + "({SP1})"
        ORACLE[_t + "_" + _name + "_duration"] = "{" + _arg + "0}." + _name + "({S1})"

ORACLE_ARGS = {
    REL: ("R", _rust_rel),
    RELATIVE_CIVIL: ("RC", _rust_rc),
    RELATIVE_SPAN: (
        "RS",
        lambda a: "RS({}, {}, {})".format(sp._rust_span(a["span"]), _rust_rc(a["start"]), _rust_rc(a["end"])),
    ),
    NUDGE: (
        "NU",
        lambda a: "NU({}, jiff::SignedDuration::new({secs}, {nanos}), {})".format(
            sp._rust_span(a["span"]), "true" if a["grew_big_unit"] else "false", **a["rounded_relative_end"]
        ),
    ),
    DIFFERENCE["date"]: ("DD", _rust_difference("date", "DateDifference", cv.jiff_date)),
    DIFFERENCE["datetime"]: ("DTD", _rust_difference("datetime", "DateTimeDifference", tm._jiff_datetime)),
    DIFFERENCE["time"]: ("TD", _rust_difference("time", "TimeDifference", tm._jiff_time)),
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


_UNIT_TEXT = {r.PLURAL[u]: u for u in r.UNITS}
_UNIT_TEXT.update({u: u for u in r.UNITS})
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
    m = re.match(r"failed to get span between datetimes with largest unit set to '([a-z]+)'", text)
    if m:
        return ["span_between_datetimes_failed", _UNIT_TEXT[m.group(1)]]
    m = re.match(r"operation can only be performed with units of hours or smaller, but found non-zero '([a-z]+)'", text)
    if m:
        return ["span_calendar_units_not_allowed", _UNIT_TEXT[m.group(1)]]
    m = re.match(r"'([a-z]+)' not allowed as a (time|date) unit for rounding span", text)
    if m:
        return ["unit_not_allowed_civil_" + m.group(2), _UNIT_TEXT[m.group(1)]]
    return None
