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

from . import duration as d
from . import round as r
from . import span as sp
from .relative import (
    DIFFERENCE,
    NUDGE,
    RelativeKind,
    _ctx,
    _of,
    _pf,
    _rank_cmp,
    _round_default,
    _sd_sign,
    _sign_of,
    _signed,
    _unit,
    _with_calendar,
    difference_fns,
    difference_result,
    into_relative_span_fn,
    nudge_bubble_fn,
    nudge_relative_calendar_fn,
    relative_round_fn,
    span_relative_fns,
    unit_start_and_end_fn,
)
from .spec import Case, enum, error, fn, ref_, struct
from .spec import case_ts, case_utc
from .timestamp import as_duration
from .tz import UTC, off, posix
from .zoned import (
    APIA,
    EST,
    F_MAX,
    F_MIN,
    LORD_HOWE,
    NY,
    NY_SLIM,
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

SPAN, UNIT, ROUND_BUILDER = sp.SPAN, r.UNIT, sp.ROUND_BUILDER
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


def _or_fail(c, call, variant):
    """The value of the fallible call `call` (round.call_result's union), failing with `variant` (jiff's context)."""
    m = c.fresh("ctx")
    return c.match(call, [("ok", c.v(m)), ("err", c.fail(variant))], bind=m)


# --- `ZonedDifference` ---

# jiff's `ZonedDifference` borrows the zoned datetime (a `Cow`): the builder holds a clone
ZONED_KEEP = (lambda c, x: c.call("zoned_clone", x), ["zoned_clone"])
ZONED_DIFFERENCE_REF = ref_(ZONED_DIFFERENCE)
difference_fns("zoned", ZONED_REF, ZONED_DIFFERENCE, "trunc", "nanosecond", ZONED_KEEP)


@fn(
    "zoned_until_outcome",
    [("difference", ZONED_DIFFERENCE_REF), ("zoned", ZONED_REF)],
    ZONED_UNTIL,
    fallible=True,
    calls=[
        "time_zone_clone",
        "zoned_cmp",
        "span_new",
        "unit_rank",
        "timestamp_difference_until_with_largest_unit",
        "time_zone_eq",
        "time_to_nanosecond",
        "span_try_days",
        "date_checked_add",
        "date_to_datetime",
        "datetime_to_zoned",
        "relative_duration_sub",
        "date_difference_since_with_largest_unit",
        "span_from_invariant_duration",
    ]
    + ["span_try_" + f for f in ["years", "months", "weeks"]],
)
def zoned_until_outcome(c):
    """jiff's `ZonedDifference::until_with_largest_unit`, its panics as outcomes: below days (the smallest or hours,
    whichever is larger, by default) the timestamps' span; else, in one time zone, the dates' span to the
    intermediate datetime (the other's date, moved a day back toward this one when the times say it overshoots, at
    this one's time) and the hours of the rest."""
    o = lambda f: c.get(c.p("difference"), "round", f)  # noqa: E731
    z1, z2 = _pf(c, "zoned"), _pf(c, "difference")
    sign, largest = (lambda: c.v("sign")), (lambda: c.v("largest"))
    nanos = lambda t: c.call("time_to_nanosecond", t)  # noqa: E731
    time_sign = _sign_of(c, lambda: c.sub(nanos(z1("datetime", "time")), nanos(z2("zoned", "datetime", "time"))), "i64")
    tsd = c.new(
        TIMESTAMP_DIFFERENCE,
        timestamp=z2("zoned", "timestamp"),
        round=_round_default(c, "trunc", "nanosecond", largest()),
    )
    by_timestamps = c.call("timestamp_difference_until_with_largest_unit", tsd, z1("timestamp"))
    outcome = lambda *v: c.ret(c.enum(ZONED_UNTIL, *v))  # noqa: E731
    default = r.unit_max(c, lambda: o("smallest"), lambda: _unit(c, "hour"))

    def mid():
        days = c.call("span_try_days", c.call("span_new"), c.mul(c.v("day_correct"), c.neg(c.wrap(sign(), "i64"))))
        moved = r.call_result(c, "date_checked_add", z2("zoned", "datetime", "date"), days)
        return c.call("date_to_datetime", _or_fail(c, moved, "zoned_add_days"), z1("datetime", "time"))

    def zmid():
        made = r.call_result(c, "datetime_to_zoned", c.v("mid"), c.call("time_zone_clone", z1("time_zone")))
        return _or_fail(c, made, "zoned_convert_intermediate_datetime")

    overshoots = lambda: c.eq(c.call("zoned_cmp", z2("zoned"), c.v("zmid")), c.neg(sign()))  # noqa: E731
    date_diff = c.new(
        DIFFERENCE["date"], date=c.get(c.v("mid"), "date"), round=_round_default(c, "trunc", "day", largest())
    )
    zmid_ts = lambda: c.get(c.v("zmid"), "timestamp")  # noqa: E731
    remainder = c.call(
        "relative_duration_sub",
        as_duration(c, lambda: z2("zoned", "timestamp")),
        as_duration(c, zmid_ts),
    )
    return c.seq(
        c.let("sign", c.call("zoned_cmp", z2("zoned"), c.p("zoned"))),
        c.if_(c.eq(sign(), c.k(0, "i8")), outcome("span", c.call("span_new"))),
        c.let("largest", c.match(o("largest"), [("some", c.v("__lg")), ("none", default)], bind="__lg")),
        c.if_(_rank_cmp(c, c.lt, largest(), "day"), outcome("span", by_timestamps)),
        c.if_(
            c.not_(c.call("time_zone_eq", z1("time_zone"), z2("zoned", "time_zone"))),
            c.fail("zoned_mismatch_time_zone_until", largest()),
        ),
        c.let("day_correct", c.if_(c.eq(time_sign, sign()), c.k64(1), c.k64(0))),
        c.let("mid", mid()),
        c.let("zmid", zmid()),
        c.if_(
            overshoots(),
            c.seq(
                c.if_(c.lt(sign(), c.k(0, "i8")), outcome("overshoot_negative")),
                c.set(c.v("day_correct"), c.add(c.v("day_correct"), c.k64(1))),
                c.set(c.v("mid"), mid()),
                c.set(c.v("zmid"), zmid()),
                c.if_(overshoots(), outcome("overshoot_twice")),
            ),
        ),
        c.let("remainder", remainder),
        c.let("date_span", c.call("date_difference_since_with_largest_unit", date_diff, z1("datetime", "date"))),
        c.let("s", c.call("span_from_invariant_duration", _unit(c, "hour"), c.v("remainder"))),
        _with_calendar(c, "s", _of(c, "date_span")),
        outcome("span", c.v("s")),
    )


def _outcome(c, value):
    """The span of the outcome `value`, or jiff's panic as its error."""
    arms = [
        ("span", c.ret(c.v("__span"))),
        ("overshoot_negative", c.fail("zoned_until_overshoot_negative")),
        ("overshoot_twice", c.fail("zoned_until_overshoot_twice")),
    ]
    return c.match(value, arms, bind="__span")


@fn(
    "zoned_difference_until_with_largest_unit",
    [("difference", ZONED_DIFFERENCE_REF), ("zoned", ZONED_REF)],
    SPAN,
    fallible=True,
    calls=["zoned_until_outcome"],
)
def zoned_difference_until_with_largest_unit(c):
    """jiff's `ZonedDifference::until_with_largest_unit`."""
    return _outcome(c, c.call("zoned_until_outcome", c.p("difference"), c.p("zoned")))


def _zoned_difference_result(since):
    helper = "zoned_difference_until_with_largest_unit"

    @fn(
        "zoned_since" if since else "zoned_until",
        [("zoned", ZONED_REF), ("other", ZONED_DIFFERENCE)],
        SPAN,
        fallible=True,
        calls=[helper, "unit_rank", "span_round_zoned"] + (["span_negate"] if since else []),
    )
    def gen(c):
        """jiff's `Zoned::until`/`since`: rounded relative to this zoned datetime when the rounding may change it."""
        round_ = c.get(c.p("other"), "round")
        return difference_result(
            c, "zoned", since, False, helper, lambda c: c.call("span_round_zoned", c.v("s"), round_, c.p("zoned"))
        )


_zoned_difference_result(False)
_zoned_difference_result(True)


@fn("zoned_duration_until", [("zoned", ZONED_REF), ("other", ZONED_REF)], d.SD, calls=["timestamp_duration_until"])
def zoned_duration_until(c):
    """`SignedDuration::zoned_until`: the timestamps' duration."""
    return c.ret(c.call("timestamp_duration_until", _pf(c, "zoned")("timestamp"), _pf(c, "other")("timestamp")))


@fn("zoned_duration_since", [("zoned", ZONED_REF), ("other", ZONED_REF)], d.SD, calls=["zoned_duration_until"])
def zoned_duration_since(c):
    return c.ret(c.call("zoned_duration_until", c.p("other"), c.p("zoned")))


# --- the zoned kind of relative reference ---


@fn(
    "relative_zoned_until",
    [("relative", ZONED_REF), ("largest", UNIT), ("other", ZONED_REF)],
    SPAN,
    fallible=True,
    calls=["zoned_until_outcome", "zoned_clone"],
)
def relative_zoned_until(c):
    """`RelativeZoned::until`: `zoned.until((largest, other))` (truncating to nanoseconds: no rounding); its errors
    in jiff's context, its panics not."""
    round_ = _round_default(c, "trunc", "nanosecond", c.p("largest"))
    diff = c.new(ZONED_DIFFERENCE, zoned=c.call("zoned_clone", c.p("other")), round=round_)
    call = r.call_result(c, "zoned_until_outcome", c.v("diff"), c.p("relative"))
    return c.seq(
        c.let("diff", diff),
        _ctx(c, "o", call, "span_between_zoned_failed", lambda: c.p("largest")),
        _outcome(c, c.v("o")),
    )


def _by_relative(c, unit, invariant, body):
    """The zoned kind's `by_relative`: `invariant()` below days, else the body over the reference itself (nothing to
    convert: `start_stmt` binds nothing)."""
    return c.seq(
        c.if_(_rank_cmp(c, c.lt, unit(), "day"), invariant()),
        *body(lambda variant=None: c.seq(), lambda: c.p("relative")),
    )


def _nudge(c, inc, largest, calendar, invariant):
    """The zoned kind's `nudge`: by calendar lengths for an increment of days or more, by the zoned day
    (`span_nudge_relative_zoned_time`) for a largest unit of days or more, invariantly otherwise (over the relative
    span `rs` of `span_relative_round_zoned`)."""
    rs = _of(c, "rs")
    zoned_time = c.call("span_nudge_relative_zoned_time", rs("span"), rs("start"), c.p("increment"), c.p("mode"))
    by_largest = c.if_(_rank_cmp(c, c.ge, largest(), "day"), zoned_time, invariant)
    return c.if_(_rank_cmp(c, c.ge, inc("unit"), "day"), calendar, by_largest)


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

into_relative_span_fn(ZONED_KIND)
unit_start_and_end_fn(ZONED_KIND)
nudge_relative_calendar_fn(ZONED_KIND)


@fn(
    "span_nudge_relative_zoned_time",
    [("balanced", SPAN), ("relative_start", ZONED_REF), ("increment", r.INCREMENT), ("mode", r.ROUND_MODE)],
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
    + ["span_try_" + f for f in ["years", "months", "weeks", "days"]],
)
def span_nudge_relative_zoned_time(c):
    """`Nudge::relative_zoned_time`: the balanced span's time units rounded; past the zoned day's length (from the
    reference plus the span's calendar units) the day grows by one and the rest rounds again."""
    b = _pf(c, "balanced")
    bounds = _of(c, "bounds")
    sign = lambda: b("sign")  # noqa: E731
    beyond = lambda: c.v("beyond")  # noqa: E731
    day = _unit(c, "day")
    rounded = lambda q: c.call("round_increment_round", c.p("increment"), c.p("mode"), q)  # noqa: E731
    span_call = r.call_result(c, "span_from_invariant_duration", _unit(c, "hour"), c.v("rt"))
    grows = c.or_(c.eq(_sd_sign(c, beyond), c.k(0, "i8")), c.eq(_sd_sign(c, beyond), sign()))
    days = c.add(_signed(c, b, "days"), c.v("day_delta"))
    grew = lambda: c.ne(c.v("day_delta"), c.k64(0))  # noqa: E731
    return c.seq(
        c.let("time_dur", c.call("span_to_invariant_duration", c.call("span_only_lower", c.p("balanced"), day))),
        c.let("rt", rounded(c.v("time_dur"))),
        c.let(
            "bounds",
            c.call(
                "span_unit_start_and_end_zoned",
                c.p("relative_start"),
                c.call("span_without_lower", c.p("balanced"), _unit(c, "day")),
                _unit(c, "day"),
                c.wrap(sign(), "i64"),
            ),
        ),
        c.let("day_nanos", c.call("relative_duration_sub", bounds("end"), bounds("start"))),
        c.let("beyond", c.call("relative_duration_sub", c.v("rt"), c.v("day_nanos"))),
        c.let("day_delta", c.if_(grows, c.k64(1), c.k64(0))),
        c.if_(grew(), c.set(c.v("rt"), rounded(beyond()))),
        c.let("end", c.call("relative_duration_add", c.if_(grew(), bounds("end"), bounds("start")), c.v("rt"))),
        _ctx(c, "s", span_call, "span_convert_nanoseconds", lambda: _unit(c, "hour")),
        *[c.set(c.v("s"), c.call("span_try_" + f, c.v("s"), _signed(c, b, f))) for f in ["years", "months", "weeks"]],
        c.set(c.v("s"), c.call("span_try_days", c.v("s"), days)),
        c.ret(c.new(NUDGE, span=c.v("s"), rounded_relative_end=c.v("end"), grew_big_unit=grew())),
    )


nudge_bubble_fn(ZONED_KIND)
relative_round_fn(ZONED_KIND)
span_relative_fns(ZONED_KIND)

# --- tests: cases (zoned datetimes as zoned.py makes them; the oracle checks each) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


S, ZERO, B = sp.span, sp.ZERO, sp.builder


def z(tz, y, mo, dd, h=0, mi=0, sec=0, ns=0):
    """The zoned datetime in `tz` of the UTC instant y-mo-dd h:mi:sec.ns."""
    return zoned(case_ts(case_utc(y, mo, dd, h, mi, sec), ns), tz)


def zdiff(other, largest=None, smallest="nanosecond", mode="trunc", inc=1):
    return {"zoned": other, "round": B(largest, smallest, mode, inc)}


# references: NY's 23-hour (2024-03-10) and 25-hour (2024-11-03) days, Apia's skipped 2011-12-30, Lord Howe's
# half-hour shifts, Sao Paulo's day without a midnight (2018-11-04), a POSIX zone, the extremes
NY_GAP_EVE = z(NY, 2024, 3, 9, 17)  # 2024-03-09 12:00 EST
NY_GAP_DAY = z(NY, 2024, 3, 10, 5)  # 2024-03-10 00:00 EST, the 23-hour day's midnight
NY_GAP_NOON = z(NY, 2024, 3, 10, 16)  # 12:00 EDT
NY_FOLD_EVE = z(NY, 2024, 11, 2, 16)  # 2024-11-02 12:00 EDT
NY_FOLD_DAY = z(NY, 2024, 11, 3, 4)  # 2024-11-03 00:00 EDT, the 25-hour day's midnight
NY_FOLD_NOON = z(NY, 2024, 11, 3, 17)  # 12:00 EST
NY_FOLD_EDT = z(NY, 2024, 11, 3, 5, 30)  # 01:30 EDT, the fold's first
NY_FOLD_EST = z(NY, 2024, 11, 3, 6, 30)  # 01:30 EST, the fold's second
NY_FOLD_EST_40 = z(NY, 2024, 11, 3, 6, 40)  # 01:40 EST
NY_PRE_GAP = z(NY, 2024, 3, 9, 7, 30)  # 2024-03-09 02:30 EST: a day later is in the gap
NY_POST_GAP = z(NY, 2024, 3, 10, 7)  # 2024-03-10 03:00 EDT
NY_JAN = z(NY, 2024, 1, 31, 17, 0, 0, 250_000_000)  # 2024-01-31 12:00:00.25 EST
APIA_EVE = z(APIA, 2011, 12, 29, 22)  # 2011-12-29 12:00 -10
APIA_LATE = z(APIA, 2011, 12, 30, 9)  # 2011-12-29 23:00 -10
APIA_NEXT = z(APIA, 2011, 12, 30, 10, 30)  # 2011-12-31 00:30 +14
APIA_AFTER = z(APIA, 2011, 12, 30, 22)  # 2011-12-31 12:00 +14
LH_EVE = z(LORD_HOWE, 2024, 4, 6, 1)  # 2024-04-06 12:00 +11
LH_NEXT = z(LORD_HOWE, 2024, 4, 7, 1, 30)  # 2024-04-07 12:00 +10:30
SP_EVE = z(SAO_PAULO, 2018, 11, 3, 14)  # 2018-11-03 11:00 -03
SP_NEXT = z(SAO_PAULO, 2018, 11, 4, 14)  # 2018-11-04 12:00 -02
EST_EVE = z(EST, 2024, 3, 9, 17)
EST_NOON = z(EST, 2024, 3, 10, 16)
UTC_MAX, UTC_MIN = zoned(TS_MAX, UTC), zoned(TS_MIN, UTC)
FMAX_MAX, FMAX_MIN = zoned(TS_MAX, F_MAX), zoned(TS_MIN, F_MAX)
FMIN_MAX, FMIN_MIN = zoned(TS_MAX, F_MIN), zoned(TS_MIN, F_MIN)
UTC_A = z(UTC, 2024, 2, 29, 12)
# a POSIX zone of a 48-hour gap (-24:00 to +24:00 at 2024-04-10 00:00): Python's zoneinfo takes no offset of a day,
# so its zoned datetimes are made at their known offsets
WIDE = posix("<-24>24<+24>-24,J100/0,J200/0")


def at_offset(tz, y, mo, dd, h, offset):
    """The zoned datetime in `tz` of the UTC instant y-mo-dd h:00 at its known offset (seconds)."""
    ts = case_ts(case_utc(y, mo, dd, h))
    return {"timestamp": ts, "datetime": _datetime_at(ts, offset), "offset": off(offset), "time_zone": tz}


def wide(y, mo, dd, h, offset):
    return at_offset(WIDE, y, mo, dd, h, offset)


WIDE_BEFORE = wide(2024, 4, 10, 23, -86400)  # 2024-04-09 23:00 -24
WIDE_AFTER = wide(2024, 4, 11, 0, 86400)  # 2024-04-12 00:00 +24: both intermediate datetimes lie in the gap


# POSIX zones whose DST (+20) ends at 9999-12-31 15:00 (19:00Z, three hours before the last timestamp), to +12 or +02:
# the intermediate date past the last date (+12: 14:00 to a later 09:00 corrects to the next day), or the intermediate
# datetime past the last timestamp (+02: from 14:00 to the later 9999-12-30 23:00, the 31st at 23:00)
END_12, END_02 = posix("<+12>-12<+20>-20,J1/0,J365/15"), posix("<+02>-2<+20>-20,J1/0,J365/15")
END_12_DST, END_12_STD = at_offset(END_12, 9999, 12, 30, 18, 72000), at_offset(END_12, 9999, 12, 30, 21, 43200)
END_02_DST, END_02_STD = at_offset(END_02, 9999, 12, 30, 18, 72000), at_offset(END_02, 9999, 12, 30, 21, 7200)

# `ZonedDifference`
case("zoned_difference_new", NY_JAN)
_BASE = zdiff(NY_JAN)
case("zoned_difference_smallest", _BASE, "minute")
case("zoned_difference_largest", _BASE, "year")
case("zoned_difference_mode", _BASE, "half_even")
case("zoned_difference_increment", _BASE, 5)

# the span from the second to the first (`until_with_largest_unit`, no rounding)
_PAIRS = [
    (NY_GAP_EVE, NY_GAP_NOON),
    (NY_FOLD_EVE, NY_FOLD_NOON),
    (NY_GAP_DAY, NY_GAP_NOON),
    (NY_FOLD_DAY, NY_FOLD_NOON),
    (NY_FOLD_EDT, NY_FOLD_EST),
    (NY_PRE_GAP, NY_POST_GAP),
    (NY_JAN, NY_FOLD_EST),
    (APIA_EVE, APIA_AFTER),
    (APIA_LATE, APIA_NEXT),
    (LH_EVE, LH_NEXT),
    (SP_EVE, SP_NEXT),
    (EST_EVE, EST_NOON),
    (UTC_MIN, UTC_MAX),
    (FMAX_MIN, FMAX_MAX),
    (FMIN_MIN, FMIN_MAX),
]
for _a, _b in _PAIRS:
    for _lg in [None, "day", "month", "year"]:
        case("zoned_difference_until_with_largest_unit", zdiff(_b, _lg), _a)
        case("zoned_difference_until_with_largest_unit", zdiff(_a, _lg), _b)
for _o, _zd in [
    (zdiff(NY_FOLD_NOON, "week"), NY_GAP_EVE),
    (zdiff(NY_FOLD_NOON, None, "day"), NY_GAP_EVE),
    (zdiff(NY_FOLD_NOON, None, "minute"), NY_GAP_EVE),
    (zdiff(NY_FOLD_NOON, "nanosecond"), NY_GAP_EVE),
    (zdiff(UTC_MAX, "nanosecond"), UTC_MIN),
    (zdiff(UTC_MAX, "microsecond"), UTC_MIN),
    (zdiff(NY_JAN, "year"), NY_JAN),
    (zdiff(NY_FOLD_EST, "day"), NY_FOLD_EST_40),
    (zdiff(NY_FOLD_EST, "hour"), NY_FOLD_EST_40),
    (zdiff(NY_FOLD_EDT, "day"), NY_FOLD_EST_40),
    (zdiff(EST_NOON, "day"), NY_GAP_EVE),
    (zdiff(EST_NOON, "hour"), NY_GAP_EVE),
    (zdiff(z(NY_SLIM, 2024, 3, 10, 16), "day"), NY_GAP_EVE),
    (zdiff(z(UTC, 2024, 3, 10, 16), "year"), z(F_MAX, 2024, 3, 9)),
    (zdiff(WIDE_AFTER, "day"), WIDE_BEFORE),
    (zdiff(WIDE_AFTER, "hour"), WIDE_BEFORE),
    (zdiff(WIDE_BEFORE, "day"), WIDE_AFTER),
    (zdiff(END_12_DST, "day"), END_12_STD),
    (zdiff(END_02_DST, "day"), END_02_STD),
]:
    case("zoned_difference_until_with_largest_unit", _o, _zd)

for _o, _zd in [
    (zdiff(NY_GAP_NOON, "day"), NY_GAP_EVE),
    (zdiff(NY_FOLD_EST, "day"), NY_FOLD_EST_40),
    (zdiff(WIDE_AFTER, "day"), WIDE_BEFORE),
    (zdiff(EST_NOON, "day"), NY_GAP_EVE),
]:
    case("zoned_until_outcome", _o, _zd)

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
for _a, _b in [(NY_GAP_EVE, NY_GAP_NOON), (NY_FOLD_EVE, NY_FOLD_NOON), (APIA_EVE, APIA_AFTER), (LH_EVE, LH_NEXT)]:
    for _lg, _sm, _m, _i in _ROUNDINGS:
        case("zoned_until", _a, zdiff(_b, _lg, _sm, _m, _i))
        case("zoned_since", _b, zdiff(_a, _lg, _sm, _m, _i))
for _zd, _o in [
    (NY_JAN, zdiff(NY_FOLD_EST, "year", "month", "half_expand")),
    (NY_JAN, zdiff(NY_FOLD_EST, "month", "day", "half_ceil", 2)),
    (NY_FOLD_EST_40, zdiff(NY_FOLD_EST, "day")),
    (NY_GAP_EVE, zdiff(EST_NOON, "day")),
    (NY_GAP_EVE, zdiff(NY_GAP_NOON, "hour", "day")),
    (NY_GAP_EVE, zdiff(NY_GAP_NOON, None, "hour", "half_expand", 0)),
    (UTC_MIN, zdiff(UTC_MAX, "year", "year", "expand")),
    (FMAX_MIN, zdiff(FMAX_MAX, None, "day", "ceil")),
    (WIDE_BEFORE, zdiff(WIDE_AFTER, "day")),
]:
    case("zoned_until", _zd, _o)
    case("zoned_since", _zd, _o)
for _a, _b in [(NY_GAP_EVE, NY_GAP_NOON), (NY_FOLD_EDT, NY_FOLD_EST), (UTC_MIN, UTC_MAX), (APIA_EVE, EST_NOON)]:
    case("zoned_duration_until", _a, _b)
    case("zoned_duration_since", _a, _b)

# the zoned kind's helpers
case("relative_zoned_until", NY_GAP_EVE, "day", NY_GAP_NOON)
case("relative_zoned_until", NY_GAP_EVE, "hour", NY_GAP_NOON)
case("relative_zoned_until", UTC_MIN, "nanosecond", UTC_MAX)
case("relative_zoned_until", NY_GAP_EVE, "month", EST_NOON)
case("relative_zoned_until", NY_FOLD_EST_40, "day", NY_FOLD_EST)
case("relative_zoned_until", WIDE_BEFORE, "day", WIDE_AFTER)
for _r, _u, _s in [
    (NY_GAP_EVE, "day", S(hours=36)),
    (NY_FOLD_NOON, "month", S(days=-40, hours=-1)),
    (APIA_EVE, "hour", S(days=1)),
    (UTC_MAX, "day", S(days=1)),
    (UTC_MIN, "nanosecond", S(years=19000)),
]:
    case("relative_zoned_into_relative_span", _r, _u, _s)
for _r, _s, _u, _amount in [
    (NY_GAP_EVE, S(hours=12), "day", 1),
    (NY_FOLD_EVE, S(days=1), "day", -1),
    (APIA_EVE, ZERO, "day", 1),
    (NY_GAP_EVE, S(months=1), "month", 1),
    (NY_GAP_EVE, ZERO, "day", 0),
    (UTC_MAX, ZERO, "day", 1),
]:
    case("span_unit_start_and_end_zoned", _r, _s, _u, _amount)


def nudge(span_, end, grew):
    return {"span": span_, "rounded_relative_end": end, "grew_big_unit": grew}


def relspan(start, end, span_):
    return {"span": span_, "start": start, "end": end}


_GAP_SEC = NY_GAP_EVE["timestamp"]["second"]
for _bal, _start, _end, _inc, _m in [
    (S(days=1, hours=11), NY_GAP_EVE, z(NY, 2024, 3, 11, 3), r.increment("day", 1), "half_expand"),
    (S(days=-1, hours=-12), NY_FOLD_NOON, z(NY, 2024, 11, 1, 16), r.increment("day", 1), "trunc"),
    (S(months=1, days=10), NY_JAN, z(NY, 2024, 3, 10, 17), r.increment("month", 1), "half_even"),
    (S(weeks=1, days=3), APIA_EVE, z(APIA, 2012, 1, 9, 22), r.increment("week", 1), "ceil"),
]:
    case("span_nudge_relative_calendar_zoned", _bal, _start, _end, _inc, _m)
for _bal, _start, _inc, _m in [
    (S(hours=22, minutes=40), NY_GAP_DAY, r.increment("hour", 1), "half_expand"),
    (S(hours=22, minutes=40), NY_FOLD_DAY, r.increment("hour", 1), "half_expand"),
    (S(days=1, hours=23, minutes=59), NY_GAP_EVE, r.increment("hour", 1), "ceil"),
    (S(hours=-24, minutes=-30), NY_FOLD_NOON, r.increment("minute", 30), "trunc"),
    (S(hours=-24, minutes=-30), NY_FOLD_NOON, r.increment("hour", 12), "expand"),
    (S(hours=23, minutes=59), LH_EVE, r.increment("minute", 30), "half_even"),
]:
    case("span_nudge_relative_zoned_time", _bal, _start, _inc, _m)
_RS_GAP = relspan(NY_GAP_EVE, z(NY, 2024, 4, 9, 16), S(months=1))
for _n, _rs, _sm, _lg in [
    (nudge(S(days=1), d.sd(_GAP_SEC + 23 * 3600), True), relspan(NY_GAP_EVE, NY_GAP_NOON, S(hours=23)), "hour", "day"),
    (nudge(S(days=30), d.sd(_GAP_SEC + 30 * 86400), True), _RS_GAP, "day", "month"),
    (nudge(S(months=12), d.sd(_GAP_SEC + 366 * 86400), True), _RS_GAP, "month", "year"),
    (nudge(S(days=7), d.sd(_GAP_SEC + 7 * 86400 - 3600), True), _RS_GAP, "day", "week"),
    (nudge(S(days=7), d.sd(_GAP_SEC + 7 * 86400 - 3600), False), _RS_GAP, "day", "week"),
]:
    case("span_nudge_bubble_zoned", _n, _rs, _sm, _lg)
for _r, _s, _lg, _inc, _m in [
    (NY_GAP_EVE, S(hours=35, minutes=30), "day", r.increment("day", 1), "half_expand"),
    (NY_GAP_EVE, S(hours=35, minutes=30), "day", r.increment("hour", 6), "half_expand"),
    (NY_FOLD_EVE, S(hours=-49), "month", r.increment("hour", 1), "trunc"),
    (NY_FOLD_EVE, S(hours=24, minutes=30), "hour", r.increment("hour", 1), "ceil"),
    (APIA_EVE, S(days=1, hours=13), "year", r.increment("month", 1), "expand"),
    (NY_JAN, ZERO, "year", r.increment("year", 1), "expand"),
]:
    case("span_relative_round_zoned", _r, _s, _lg, _inc, _m)

# the span methods relative to a zoned datetime
_RELS = [NY_GAP_EVE, NY_FOLD_EVE, APIA_EVE, LH_EVE, SP_EVE, EST_EVE, UTC_MAX, FMIN_MIN]
for _a, _b in [
    (S(days=1), S(hours=1)),
    (S(hours=23), S(hours=1)),
    (S(months=1), S(days=-1)),
    (S(hours=3, minutes=30), S(minutes=-90)),
    (ZERO, ZERO),
    (S(weeks=1), S(days=-1, hours=-23)),
]:
    for _r in _RELS:
        case("span_checked_add_zoned", _a, _b, _r)
    for _r in _RELS[:2]:
        case("span_checked_sub_zoned", _a, _b, _r)
for _sp, _sd in [
    (S(days=1), d.sd(3600)),
    (S(hours=1), d.sd(-7200)),
    (S(months=1), d.sd(-86400, -5)),
    (S(days=1), d.SD_MIN),
    (S(days=1), d.SD_MAX),
    (S(seconds=1), d.SD_MAX),
]:
    for _r in [NY_GAP_EVE, NY_FOLD_EVE, UTC_MAX]:
        case("span_checked_add_duration_zoned", _sp, _sd, _r)
    for _r in [NY_GAP_EVE, UTC_MIN]:
        case("span_checked_sub_duration_zoned", _sp, _sd, _r)
for _a, _b, _rs in [
    (S(days=1), S(hours=24), [NY_GAP_EVE, NY_FOLD_EVE, APIA_EVE, LH_EVE, UTC_A]),
    (S(days=1), S(hours=23), [NY_GAP_EVE]),
    (S(months=1), S(days=30), [NY_JAN, NY_FOLD_EVE]),
    (S(hours=25), S(minutes=1500), [NY_FOLD_EVE]),
    (S(days=1), ZERO, [UTC_MAX, FMIN_MIN]),
]:
    for _r in _rs:
        case("span_compare_zoned", _a, _b, _r)
        case("span_compare_zoned", _b, _a, _r)
for _s, _u, _rs in [
    (S(days=1), "hour", [NY_GAP_EVE, NY_FOLD_EVE, APIA_EVE, LH_EVE]),
    (S(hours=12), "day", [NY_GAP_EVE, NY_FOLD_EVE, NY_GAP_DAY, LH_EVE]),
    (S(hours=-36), "day", [NY_GAP_NOON, NY_FOLD_NOON]),
    (S(months=1, days=15), "month", [NY_JAN, NY_FOLD_EVE]),
    (S(days=1), "minute", [SP_EVE, EST_EVE]),
    (S(hours=36), "week", [NY_GAP_EVE]),
    (ZERO, "day", [NY_GAP_EVE]),
    (ZERO, "hour", [NY_GAP_EVE]),
    (S(days=1), "day", [UTC_MAX]),
    (S(hours=1), "second", [UTC_MAX]),
]:
    for _r in _rs:
        case("span_total_zoned", _s, _u, _r)
_ROUND_SPANS = [S(hours=35, minutes=30), S(days=1, hours=11, minutes=30), S(hours=-47, minutes=-59)]
for _s in _ROUND_SPANS:
    for _b in [
        B(None, "day"),
        B("day", "hour"),
        B(None, "hour", "half_expand", 6),
        B("hour", "minute"),
        B(None, "week"),
    ]:
        for _r in [NY_GAP_EVE, NY_FOLD_EVE, APIA_EVE, LH_EVE]:
            case("span_round_zoned", _s, _b, _r)
for _m in r.MODES:
    for _r in [NY_GAP_EVE, NY_FOLD_EVE]:
        case("span_round_zoned", S(hours=11, minutes=30), B(None, "day", _m), _r)
        case("span_round_zoned", S(hours=-35, minutes=-30), B("day", "hour", _m, 12), _r)
        case("span_round_zoned", S(days=1, hours=11), B(None, "day", _m), _r)
for _s, _b, _r in [
    (S(months=1, days=20), B(None, "month"), NY_JAN),
    (S(months=1, days=20), B("year", "day", "half_expand"), NY_FOLD_EVE),
    (S(days=40), B(None, "week", "half_expand", 2), SP_EVE),
    (S(hours=36), B(None, "day", "half_expand", 2), EST_EVE),
    (ZERO, B(None, "day"), NY_GAP_EVE),
    (S(days=1), B(None, "day"), UTC_MAX),
    (S(days=-1), B(None, "hour"), UTC_MIN),
    (S(hours=1), B(None, "minute"), UTC_MAX),
    (S(hours=1), B("minute", "hour"), NY_GAP_EVE),
    (S(hours=1), B(None, "day", "half_expand", 0), NY_GAP_EVE),
    (S(hours=1), B("month", "day", d24=True), NY_GAP_EVE),
]:
    case("span_round_zoned", _s, _b, _r)
for _s in [S(days=1), S(days=-1, hours=-2), S(months=1), S(hours=26), ZERO, S(weeks=1, nanoseconds=1)]:
    for _r in [NY_GAP_EVE, NY_FOLD_EVE, APIA_EVE]:
        case("span_to_duration_zoned", _s, _r)
case("span_to_duration_zoned", S(days=1), UTC_MAX)
case("span_to_duration_zoned", S(days=-1), UTC_MIN)
case("span_to_duration_zoned", S(years=-1), FMIN_MIN)

# --- the oracle (oracle.py) ---


def _rust_zoned_difference(a):
    """`ZdArg(zoned, largest, smallest, mode, increment)` (`ZdArg::diff` makes the `ZonedDifference`)."""
    b = a["round"]
    largest = b["largest"].get("some")
    return "ZdArg({}, {}, Some(jiff::Unit::{}), Some(jiff::RoundMode::{}), Some({}))".format(
        _rust_zoned(a["zoned"]),
        "None" if largest is None else "Some(jiff::Unit::{})".format(r.RUST_UNITS[largest]),
        r.RUST_UNITS[b["smallest"]],
        r.RUST_MODES[b["mode"]],
        b["increment"],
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
        lambda a: "RZS({}, {}, {})".format(sp._rust_span(a["span"]), _rust_zoned(a["start"]), _rust_zoned(a["end"])),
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

_UNIT_TEXT = {r.PLURAL[u]: u for u in r.UNITS}
_UNIT_TEXT.update({u: u for u in r.UNITS})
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
    m = re.match(r"failed to get span between zoned datetimes with largest unit set to '([a-z]+)'", text)
    if m:
        return ["span_between_zoned_failed", _UNIT_TEXT[m.group(1)]]
    m = re.match(r"computing the span between zoned datetimes, with ([a-z]+) units", text)
    if m:
        return ["zoned_mismatch_time_zone_until", _UNIT_TEXT[m.group(1)]]
    return None
