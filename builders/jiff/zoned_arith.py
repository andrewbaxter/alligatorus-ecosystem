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

from . import civil as cv
from . import duration as d
from . import round as r
from . import span as sp
from . import time as tm
from .civil import DATE, TIME, builder_setter
from .offset import OFFSET
from .relative import (
    _calendar_units_check,
    _ctx,
    _all_zero,
    _largest_or,
    _rank_cmp,
    _sign_of,
    _signed,
    arith_fns,
    difference_fns,
    difference_result,
)
from .spec import OFFSET_TOTAL_SECONDS_MAX, Case, error, fn, option, struct
from .spec import case_ts, case_utc
from .timestamp import TS, as_duration, ts_value
from .tz import CONFLICT, DISAMBIGUATION, UTC, off
from .zoned import (
    APIA,
    EST,
    F_MAX,
    F_MIN,
    LORD_HOWE,
    NY,
    SAO_PAULO,
    TS_MAX,
    TS_MIN,
    ZONED,
    ZONED_REF,
    _rust_zoned,
    zoned,
)

SPAN, UNIT, ROUND_BUILDER = sp.SPAN, r.UNIT, sp.ROUND_BUILDER
TIMESTAMP_DIFFERENCE = struct("timestamp_difference", ("timestamp", TS), ("round", ROUND_BUILDER))
OFFSET_ROUND = struct("offset_round_builder", *r.BUILDER_FIELDS)
ZONED_WITH = struct(
    "zoned_with_builder",
    ("original", ZONED),
    ("datetime_with", tm.DATETIME_WITH),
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


def _pf(c, param):
    return lambda *f: c.get(c.p(param), *f)


def _negative(c):
    return c.lt(c.get(c.p("span"), "sign"), c.k(0, "i8"))


# --- timestamps ---

SUBSECOND_FIELDS = ["milliseconds", "microseconds", "nanoseconds"]


@fn(
    "timestamp_checked_add_span",
    [("timestamp", TS), ("span", SPAN)],
    TS,
    fallible=True,
    calls=["span_to_invariant_duration", "timestamp_from_duration"],
)
def timestamp_checked_add_span(c):
    """jiff's `Timestamp::checked_add_span`: time units only; without subseconds (in the timestamp or the span) by
    seconds, else by the span's invariant duration (the sum's timestamp bounds error has no context)."""
    s, t = _pf(c, "span"), _pf(c, "timestamp")
    hms = c.add(
        c.add(c.mul(_signed(c, s, "hours"), c.k64(3600)), c.mul(_signed(c, s, "minutes"), c.k64(60))),
        _signed(c, s, "seconds"),
    )
    whole = c.seq(
        c.let("sec", c.add(t("second"), hms)),
        c.if_(c.not_(c.in_bounds(lambda: c.v("sec"), "unix_epoch_seconds")), c.fail("timestamp_overflow_add_span")),
        c.ret(ts_value(c, c.v("sec"), c.k(0, "i32"))),
    )
    return c.seq(
        _calendar_units_check(c, s),
        c.if_(c.eq(s("sign"), c.k(0, "i8")), c.ret(c.p("timestamp"))),
        c.if_(c.and_(c.eq(t("nanosecond"), c.k(0, "i32")), _all_zero(c, s, SUBSECOND_FIELDS)), whole),
        c.let("inv", c.call("span_to_invariant_duration", c.p("span"))),
        d.sd_add(
            c,
            lambda: as_duration(c, lambda: c.p("timestamp")),
            lambda: c.v("inv"),
            lambda: c.fail("timestamp_overflow_add_span"),
            lambda: c.ret(c.call("timestamp_from_duration", d.sd_sum(c))),
        ),
    )


difference_fns("timestamp", TS, TIMESTAMP_DIFFERENCE, "trunc", "nanosecond")


@fn(
    "timestamp_difference_until_with_largest_unit",
    [("difference", TIMESTAMP_DIFFERENCE), ("timestamp", TS)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "timestamp_duration_until", "span_from_invariant_duration"],
)
def timestamp_difference_until_with_largest_unit(c):
    """jiff's `TimestampDifference::until_with_largest_unit`: the largest unit (the smallest or seconds, whichever
    is larger, by default) below days, the span of the duration from the timestamp to the difference's."""
    o = lambda f: c.get(c.p("difference"), "round", f)  # noqa: E731
    default = r.unit_max(c, lambda: o("smallest"), lambda: c.enum(UNIT, "second"))
    diff = c.call("timestamp_duration_until", c.p("timestamp"), c.get(c.p("difference"), "timestamp"))
    return c.seq(
        c.let("largest", _largest_or(c, o, default)),
        c.if_(_rank_cmp(c, c.ge, c.v("largest"), "day"), c.fail("round_to_unit_unsupported", c.v("largest"))),
        c.ret(c.call("span_from_invariant_duration", c.v("largest"), diff)),
    )


def _timestamp_difference_result(since):
    calls = ["timestamp_difference_until_with_largest_unit", "unit_rank", "span_round"]

    @fn(
        "timestamp_" + ("since" if since else "until"),
        [("timestamp", TS), ("other", TIMESTAMP_DIFFERENCE)],
        SPAN,
        fallible=True,
        calls=calls + (["span_negate"] if since else []),
    )
    def gen(c):
        """jiff's `Timestamp::until`/`since`: rounded (no relative reference) when the rounding may change it."""
        helper = "timestamp_difference_until_with_largest_unit"
        return difference_result(
            c, "timestamp", since, False, helper, lambda c: c.call("span_round", c.v("s"), c.get(c.p("other"), "round"))
        )


_timestamp_difference_result(False)
_timestamp_difference_result(True)


# --- offsets ---


@fn(
    "offset_checked_add_span",
    [("offset", OFFSET), ("span", SPAN)],
    OFFSET,
    fallible=True,
    calls=["span_to_invariant_duration", "offset_from_seconds"],
)
def offset_checked_add_span(c):
    """jiff's `Offset::checked_add_span`: time units only, the invariant duration's whole seconds within an offset's
    range, added."""
    secs = c.get(c.call("span_to_invariant_duration", c.p("span")), "secs")
    return c.seq(
        _calendar_units_check(c, _pf(c, "span")),
        c.let("secs", secs),
        c.check("secs", "offset_total_seconds"),
        c.ret(c.call("offset_from_seconds", c.add(c.wrap(c.v("secs"), "i32"), c.get(c.p("offset"), "seconds")))),
    )


def _span_forms(t, ty, calendar_first):
    """`<t>_checked_sub_span`, `_saturating_add_span` and `_saturating_sub_span` over `<t>_checked_add_span` (the
    parameter `t` of the type `ty`): `MIN` or `MAX` (by the span's sign) when the addition fails; with
    `calendar_first` (a timestamp's), calendar units are an error instead (the saturating forms are fallible)."""
    add, sat = t + "_checked_add_span", t + "_saturating_add_span"

    @fn(t + "_checked_sub_span", [(t, ty), ("span", SPAN)], ty, fallible=True, calls=["span_negate", add])
    def checked_sub(c):
        return c.ret(c.call(add, c.p(t), c.call("span_negate", c.p("span"))))

    @fn(sat, [(t, ty), ("span", SPAN)], ty, fallible=calendar_first, calls=[add, t + "_min", t + "_max"])
    def saturating_add(c):
        added = r.call_result(c, add, c.p(t), c.p("span"))
        extreme = c.if_(_negative(c), c.call(t + "_min"), c.call(t + "_max"))
        out = c.match(added, [("ok", c.ret(c.v("sum"))), ("err", c.ret(extreme))], bind="sum")
        return c.seq(_calendar_units_check(c, _pf(c, "span")), out) if calendar_first else out

    @fn(t + "_saturating_sub_span", [(t, ty), ("span", SPAN)], ty, fallible=calendar_first, calls=["span_negate", sat])
    def saturating_sub(c):
        return c.ret(c.call(sat, c.p(t), c.call("span_negate", c.p("span"))))


_span_forms("timestamp", TS, True)
_span_forms("offset", OFFSET, False)


@fn("offset_until", [("offset", OFFSET), ("other", OFFSET)], SPAN)
def offset_until(c):
    """jiff's `Offset::until`: a span of the seconds from the offset to the other (`Span::new().seconds(..)`)."""
    diff = lambda: c.v("diff")  # noqa: E731
    fields = {f: c.k(0, p) for f, p, _ in sp.FIELDS}
    fields["seconds"] = c.if_(c.lt(diff(), c.k64(0)), c.neg(diff()), diff())
    seconds = lambda name: c.wrap(c.get(c.p(name), "seconds"), "i64")  # noqa: E731
    return c.seq(
        c.let("diff", c.sub(seconds("other"), seconds("offset"))),
        c.ret(c.new(SPAN, sign=_sign_of(c, diff, "i64"), **fields)),
    )


@fn("offset_since", [("offset", OFFSET), ("other", OFFSET)], SPAN, calls=["offset_until", "span_negate"])
def offset_since(c):
    return c.ret(c.call("span_negate", c.call("offset_until", c.p("offset"), c.p("other"))))


@fn("offset_round_new", [], OFFSET_ROUND)
def offset_round_new(c):
    """jiff's `OffsetRound::new()`: rounding to the second, `HalfExpand`, an increment of 1."""
    return c.ret(
        c.new(
            OFFSET_ROUND,
            smallest=c.enum(UNIT, "second"),
            mode=c.enum(r.ROUND_MODE, "half_expand"),
            increment=c.k64(1),
        )
    )


r.builder_setters("offset_round", OFFSET_ROUND)


@fn("round_increment_for_offset", r.INCREMENT_PARAMS, r.INCREMENT, fallible=True, calls=["unit_rank"])
def round_increment_for_offset(c):
    """jiff's `Increment::for_offset`: seconds, minutes or hours, any increment within range."""
    outside = c.or_(_rank_cmp(c, c.lt, c.p("unit"), "second"), _rank_cmp(c, c.gt, c.p("unit"), "hour"))
    return c.seq(
        c.if_(outside, c.fail("round_offset_unit", c.p("unit"))),
        r._increment_checked(c, "offset"),
        r._increment_ok(c),
    )


@fn(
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
def offset_round(c):
    """jiff's `OffsetRound::round`: the offset's duration rounded, as an offset (either failing is an overflow)."""
    o = lambda f: c.get(c.p("options"), f)  # noqa: E731
    sdur = c.call("offset_to_signed_duration", c.p("offset"))
    rounded = r.call_result(c, "round_increment_round", c.v("inc"), o("mode"), sdur)
    out = r.call_result(c, "offset_try_from_signed_duration", c.v("rounded"))
    return c.seq(
        c.let("inc", c.call("round_increment_for_offset", o("smallest"), o("increment"))),
        _ctx(c, "rounded", rounded, "offset_round_overflow"),
        _ctx(c, "out", out, "offset_round_overflow"),
        c.ret(c.v("out")),
    )


# --- zoned datetimes ---


def _z(c, *fields):
    return c.get(c.p("zoned"), *fields)


def _in_zone(c, ts):
    """The zoned datetime of the timestamp `ts` in the (borrowed) parameter's time zone, cloned
    (`Timestamp::to_zoned`)."""
    return c.call("zoned_new", ts, c.call("time_zone_clone", _z(c, "time_zone")))


@fn(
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
def zoned_checked_add(c):
    """jiff's `Zoned::checked_add_span`: time units alone to the timestamp; else the calendar units to the civil
    datetime, back to a timestamp (`compatible`), then the time units to it."""
    day = lambda: c.enum(UNIT, "day")  # noqa: E731
    add_ts = lambda ts, span: r.call_result(c, "timestamp_checked_add_span", ts, span)  # noqa: E731
    time_only = c.seq(
        _ctx(c, "ts", add_ts(_z(c, "timestamp"), c.p("span")), "zoned_add_timestamp"),
        c.ret(_in_zone(c, c.v("ts"))),
    )
    dt = r.call_result(c, "datetime_checked_add", _z(c, "datetime"), c.v("cal"))
    converted = r.call_result(c, "time_zone_to_timestamp", _z(c, "time_zone"), c.v("dt"))
    return c.seq(
        c.let("cal", c.call("span_without_lower", c.p("span"), day())),
        c.if_(c.eq(c.get(c.v("cal"), "sign"), c.k(0, "i8")), time_only),
        _ctx(c, "dt", dt, "zoned_add_datetime"),
        _ctx(c, "start", converted, "zoned_convert_datetime_to_timestamp"),
        _ctx(c, "end", add_ts(c.v("start"), c.call("span_only_lower", c.p("span"), day())), "zoned_add_timestamp"),
        c.ret(_in_zone(c, c.v("end"))),
    )


@fn(
    "zoned_checked_add_duration",
    [("zoned", ZONED_REF), ("duration", d.SD)],
    ZONED,
    fallible=True,
    calls=["timestamp_checked_add", "zoned_new", "time_zone_clone"],
)
def zoned_checked_add_duration(c):
    """jiff's `Zoned::checked_add_duration`: the timestamp's (no context)."""
    return c.seq(
        c.let("ts", c.call("timestamp_checked_add", _z(c, "timestamp"), c.p("duration"))),
        c.ret(_in_zone(c, c.v("ts"))),
    )


def _saturated(name):
    return ([name, "zoned_new", "time_zone_clone"], lambda c: _in_zone(c, c.call(name)))


arith_fns("zoned", ZONED, "zoned", ZONED_REF, _saturated("timestamp_min"), _saturated("timestamp_max"))


# --- rounding ---

r._builder("zoned")


def _same_timestamp(c, a, b):
    return c.and_(
        c.eq(c.get(a(), "timestamp", "second"), c.get(b(), "timestamp", "second")),
        c.eq(c.get(a(), "timestamp", "nanosecond"), c.get(b(), "timestamp", "nanosecond")),
    )


def _round_days(c, o):
    """jiff's `ZonedRound::round_days`: the progress through the zoned day rounded by the day's length."""
    start, end = (lambda: c.v("start")), (lambda: c.v("end"))
    until = lambda a, b: c.call("timestamp_duration_until", c.get(a, "timestamp"), c.get(b, "timestamp"))  # noqa
    done = lambda: c.seq(  # noqa: E731
        c.let("ts", c.call("timestamp_from_duration", d.sd_sum(c))), c.ret(_in_zone(c, c.v("ts")))
    )
    return c.seq(
        c.let("inc", c.call("round_increment_for_datetime", c.enum(UNIT, "day"), o("increment"))),
        _ctx(c, "start", r.call_result(c, "zoned_start_of_day", c.p("zoned")), "zoned_failed_start_of_day"),
        _ctx(c, "end", r.call_result(c, "zoned_tomorrow", start()), "zoned_failed_length_of_day"),
        c.if_(_same_timestamp(c, start, end), c.fail("zoned_failed_length_of_day")),
        c.let("day_length", until(start(), end())),
        c.let("progress", until(start(), c.p("zoned"))),
        c.let("rounded", c.call("round_mode_round_by_duration", o("mode"), c.v("progress"), c.v("day_length"))),
        d.sd_add(
            c,
            lambda: as_duration(c, lambda: c.get(start(), "timestamp")),
            lambda: c.v("rounded"),
            lambda: c.fail("zoned_failed_span_nanoseconds"),
            done,
        ),
    )


@fn(
    "zoned_round",
    [("zoned", ZONED_REF), ("options", r.builder_name("zoned"))],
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
def zoned_round(c):
    """jiff's `ZonedRound::round`: to days by the zoned day (`_round_days`), else the civil datetime rounded and
    converted back preferring the zoned datetime's offset (`OffsetConflict::PreferOffset`, then `compatible`)."""
    o = lambda f: c.get(c.p("options"), f)  # noqa: E731
    options = c.new(r.builder_name("datetime"), smallest=o("smallest"), mode=o("mode"), increment=o("increment"))
    prefer = c.enum(CONFLICT, "prefer_offset")
    resolved = c.call("offset_conflict_resolve", prefer, c.v("end"), _z(c, "offset"), _z(c, "time_zone"))
    return c.seq(
        c.if_(_rank_cmp(c, c.eq, o("smallest"), "day"), _round_days(c, o)),
        c.let("end", c.call("datetime_round", _z(c, "datetime"), options)),
        c.let("amb", resolved),
        c.let("ts", c.call("ambiguous_timestamp_compatible", c.v("amb"))),
        c.ret(_in_zone(c, c.v("ts"))),
    )


# --- the builder (`Zoned::with`) ---


@fn("zoned_with", [("zoned", ZONED_REF)], ZONED_WITH, calls=["datetime_with", "zoned_clone"])
def zoned_with(c):
    """jiff's `Zoned::with`: the original cloned, the civil datetime's builder, the offset unset, `Compatible`,
    `PreferOffset`."""
    return c.ret(
        c.new(
            ZONED_WITH,
            original=c.call("zoned_clone", c.p("zoned")),
            datetime_with=c.call("datetime_with", _z(c, "datetime")),
            offset=c.none(option(OFFSET)),
            disambiguation=c.enum(DISAMBIGUATION, "compatible"),
            offset_conflict=c.enum(CONFLICT, "prefer_offset"),
        )
    )


def _zoned_with_datetime(name, params):
    """`zoned_with_<name>`: the builder with its datetime builder's `datetime_with_<name>` of the parameters."""
    callee = "datetime_with_" + name

    def made(c):
        return c.call(callee, c.get(c.p("builder"), "datetime_with"), *[c.p(n) for n, _ in params])

    builder_setter("zoned_with_" + name, ZONED_WITH, params, {"datetime_with": made}, calls=[callee])


_zoned_with_datetime("date", [("date", DATE)])
_zoned_with_datetime("time", [("time", TIME)])
for _name, _params, _ in cv.DATE_WITH_SETTERS:
    _zoned_with_datetime(_name, _params)
for _n, _ty in tm.TIME_WITH_FIELDS:
    _zoned_with_datetime(_n, [(_n, _ty)])
builder_setter(
    "zoned_with_offset",
    ZONED_WITH,
    [("offset", OFFSET)],
    {"offset": lambda c: c.some(option(OFFSET), c.p("offset"))},
)
builder_setter(
    "zoned_with_offset_conflict", ZONED_WITH, [("strategy", CONFLICT)], {"offset_conflict": lambda c: c.p("strategy")}
)
builder_setter(
    "zoned_with_disambiguation",
    ZONED_WITH,
    [("strategy", DISAMBIGUATION)],
    {"disambiguation": lambda c: c.p("strategy")},
)


@fn(
    "zoned_with_build",
    [("builder", ZONED_WITH)],
    ZONED,
    fallible=True,
    calls=["datetime_with_build", "offset_conflict_resolve", "ambiguous_timestamp_disambiguate", "zoned_new"],
)
def zoned_with_build(c):
    """jiff's `ZonedWith::build`: the built datetime and the offset (the original's unless set) resolved by the
    offset conflict strategy in the original's time zone, then disambiguated."""
    b = _pf(c, "builder")
    offset = c.match(b("offset"), [("some", c.v("o")), ("none", b("original", "offset"))], bind="o")
    tz = lambda: b("original", "time_zone")  # noqa: E731
    return c.seq(
        c.let("dt", c.call("datetime_with_build", b("datetime_with"))),
        c.let("offset", offset),
        c.let("amb", c.call("offset_conflict_resolve", b("offset_conflict"), c.v("dt"), c.v("offset"), tz())),
        c.let("ts", c.call("ambiguous_timestamp_disambiguate", c.v("amb"), b("disambiguation"))),
        c.ret(c.call("zoned_new", c.v("ts"), tz())),
    )


# --- tests: cases (zoned datetimes as zoned.py makes them; the oracle checks each) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


M = OFFSET_TOTAL_SECONDS_MAX
S = sp.span
ZERO = sp.ZERO
MAXIMAL_TIME = S(**{f: sp._max(f) for f in ["hours", "minutes", "seconds", "milliseconds", "microseconds"]})
MAXIMAL_TIME_NEG = S(**{f: -sp._max(f) for f in ["hours", "minutes", "seconds", "nanoseconds"]})

# timestamps: by seconds or by the invariant duration, calendar units, the bounds
_TS = [
    case_ts(0),
    case_ts(1_700_000_000, 5),
    case_ts(-1, -1),
    TS_MAX,
    TS_MIN,
    case_ts(TS_MAX["second"]),
    case_ts(TS_MIN["second"] + 1),
]
_TS_SPANS = [
    ZERO,
    S(hours=1),
    S(hours=-25, minutes=-30, seconds=-1),
    S(seconds=1, milliseconds=1500),
    S(nanoseconds=1),
    S(nanoseconds=-1),
    S(seconds=1),
    S(seconds=-1),
    S(days=1),
    S(weeks=-1),
    S(months=1, hours=1),
    S(years=1),
    MAXIMAL_TIME,
    MAXIMAL_TIME_NEG,
]
for _t in _TS:
    for _s in _TS_SPANS:
        case("timestamp_checked_add_span", _t, _s)
for _t in _TS[:2] + _TS[3:5]:
    for _s in _TS_SPANS[1:6] + _TS_SPANS[8:]:
        case("timestamp_checked_sub_span", _t, _s)
        case("timestamp_saturating_add_span", _t, _s)
        case("timestamp_saturating_sub_span", _t, _s)

B = sp.builder


def tdiff(t, largest=None, smallest="nanosecond", mode="trunc", inc=1):
    return {"timestamp": t, "round": B(largest, smallest, mode, inc)}


case("timestamp_difference_new", _TS[1])
_BASE = tdiff(_TS[1])
case("timestamp_difference_smallest", _BASE, "minute")
case("timestamp_difference_largest", _BASE, "hour")
case("timestamp_difference_mode", _BASE, "half_even")
case("timestamp_difference_increment", _BASE, 5)
_T_A, _T_B = case_ts(case_utc(2024, 3, 10, 6, 59, 30), 250_000_000), case_ts(case_utc(2024, 3, 11, 9, 1, 2), 999)
for _o, _t in [
    (tdiff(_T_B), _T_A),
    (tdiff(_T_A), _T_B),
    (tdiff(_T_B, "hour"), _T_A),
    (tdiff(_T_B, "nanosecond"), _T_A),
    (tdiff(TS_MAX, "nanosecond"), TS_MIN),
    (tdiff(TS_MAX, "microsecond"), TS_MIN),
    (tdiff(TS_MAX), TS_MIN),
    (tdiff(TS_MIN, "hour"), TS_MAX),
    (tdiff(_T_B, "day"), _T_A),
    (tdiff(_T_B, None, "week"), _T_A),
    (tdiff(_T_B, None, "day"), _T_A),
    (tdiff(_T_A), _T_A),
]:
    case("timestamp_difference_until_with_largest_unit", _o, _t)
for _o, _t in [
    (tdiff(_T_B), _T_A),
    (tdiff(_T_B, "hour", "minute", "half_expand"), _T_A),
    (tdiff(_T_A, None, "second", "ceil", 15), _T_B),
    (tdiff(_T_B, "minute", "hour"), _T_A),
    (tdiff(_T_B, None, "hour", "half_even", 5), _T_A),
    (tdiff(_T_B, "hour", "minute", "trunc", 7), _T_A),
    (tdiff(_T_B, "day"), _T_A),
    (tdiff(_T_B, None, "day"), _T_A),
    (tdiff(_T_B, "hour", "day"), _T_A),
    (tdiff(TS_MAX, "nanosecond", "nanosecond", "trunc", 2), TS_MIN),
]:
    case("timestamp_until", _t, _o)
    case("timestamp_since", _t, _o)

# offsets
_OFFSETS = [off(0), off(-18000), off(M), off(-M), off(19800)]
_OFFSET_SPANS = [
    ZERO,
    S(hours=1),
    S(seconds=-1),
    S(milliseconds=-1500),
    S(nanoseconds=999_999_999),
    S(hours=26),
    S(hours=-25, minutes=-59, seconds=-59),
    S(days=1),
    S(weeks=-1),
    S(years=1, seconds=1),
]
for _o in _OFFSETS[:4]:
    for _s in _OFFSET_SPANS:
        case("offset_checked_add_span", _o, _s)
for _o in _OFFSETS[1:4]:
    for _s in _OFFSET_SPANS[1:3] + _OFFSET_SPANS[5:]:
        for _name in ["checked_sub_span", "saturating_add_span", "saturating_sub_span"]:
            case("offset_" + _name, _o, _s)
for _a, _b in [(_OFFSETS[1], _OFFSETS[4]), (_OFFSETS[2], _OFFSETS[3]), (_OFFSETS[3], _OFFSETS[2]), (off(5), off(5))]:
    case("offset_until", _a, _b)
    case("offset_since", _a, _b)

RB = r.builder
case("offset_round_new")
case("offset_round_smallest", RB("second"), "hour")
case("offset_round_mode", RB("second"), "trunc")
case("offset_round_increment", RB("second"), 15)
for _u in r.UNITS:
    case("round_increment_for_offset", _u, 1)
for _u, _v in [("second", 0), ("minute", 1_000_000_000), ("hour", 1_000_000_001), ("second", -1), ("minute", 45)]:
    case("round_increment_for_offset", _u, _v)
for _o in [off(0), off(19800), off(-(5 * 3600 + 45 * 60 + 30)), off(M), off(-M), off(3600 + 29 * 60 + 59)]:
    for _b in [
        RB("second"),
        RB("minute"),
        RB("hour"),
        RB("hour", "trunc"),
        RB("minute", "half_even", 15),
        RB("minute", "ceil", 45),
    ]:
        case("offset_round", _o, _b)
for _o, _b in [
    (off(19800), RB("day")),
    (off(19800), RB("millisecond")),
    (off(19800), RB("second", "half_expand", 0)),
    (off(19800), RB("hour", "half_expand", 1_000_000_001)),
    (off(19800), RB("hour", "ceil", 1_000_000_000)),
    (off(-19800), RB("hour", "floor", 1_000_000_000)),
    (off(19800), RB("hour", "trunc", 1_000_000_000)),
]:
    case("offset_round", _o, _b)

# zoned datetimes: across gaps and folds (both edges), 23/25-hour days, Apia's skipped day, Lord Howe's half hour,
# the extremes and every error
_NY_FIXED = [
    zoned(case_ts(case_utc(2024, 3, 9, 7, 30)), NY),  # 2024-03-09 02:30 EST: + 1 day lands in the gap
    zoned(case_ts(case_utc(2024, 3, 10, 6, 30)), NY),  # 01:30 EST, the hour before the gap
    zoned(case_ts(case_utc(2024, 3, 10, 6, 59, 59), 999_999_999), NY),  # the last instant before the gap
    zoned(case_ts(case_utc(2024, 3, 10, 5)), NY),  # midnight of the 23-hour day
    zoned(case_ts(case_utc(2024, 11, 2, 5, 30)), NY),  # 2024-11-02 01:30 EDT: + 1 day lands in the fold
    zoned(case_ts(case_utc(2024, 11, 3, 5, 30)), NY),  # 01:30 EDT, the fold's first
    zoned(case_ts(case_utc(2024, 11, 3, 6, 30)), NY),  # 01:30 EST, the fold's second
    zoned(case_ts(case_utc(2024, 11, 3, 4)), NY),  # midnight of the 25-hour day
    zoned(case_ts(case_utc(2024, 1, 31, 17)), NY),
]
_APIA = zoned(case_ts(case_utc(2011, 12, 29, 22)), APIA)  # 2011-12-29 12:00 -10: the next day is skipped
_LH = [
    zoned(
        case_ts(case_utc(2024, 4, 5, 14, 45)), LORD_HOWE
    ),  # 2024-04-06 01:45 +11: + 1 day lands in the half-hour fold
    zoned(case_ts(case_utc(2024, 10, 4, 15, 15)), LORD_HOWE),  # 2024-10-05 02:15 +10:30: + 1 day lands in the gap
    zoned(case_ts(case_utc(2024, 4, 6, 14, 45)), LORD_HOWE),  # 01:45 +11, the fold's first
]
_EST = zoned(case_ts(case_utc(2024, 3, 9, 7, 30)), EST)
_SP = zoned(case_ts(case_utc(2018, 11, 3, 14)), SAO_PAULO)  # 2018-11-04 has no midnight
_EDGE = [
    zoned(TS_MAX, UTC),
    zoned(TS_MIN, UTC),
    zoned(TS_MAX, F_MAX),
    zoned(TS_MIN, F_MIN),
    zoned(TS_MAX, F_MIN),
    zoned(TS_MIN, F_MAX),
    zoned(case_ts(case_utc(9999, 12, 30, 21)), UTC),
]
_ZONED_SPANS = [
    S(days=1),
    S(hours=1),
    S(days=-1),
    S(hours=-24),
    S(days=1, hours=1),
    S(months=1),
    S(years=-1, minutes=-30),
    S(weeks=1),
    S(minutes=30, nanoseconds=1),
    ZERO,
]
for _zd in _NY_FIXED + [_APIA] + _LH + [_EST]:
    for _s in _ZONED_SPANS[:5] + ([_ZONED_SPANS[5]] if _zd is _NY_FIXED[8] else []):
        case("zoned_checked_add", _zd, _s)
for _zd, _s in [
    (_NY_FIXED[8], S(years=1, months=1, days=2, hours=3, nanoseconds=7)),
    (_NY_FIXED[0], _ZONED_SPANS[6]),
    (_NY_FIXED[0], _ZONED_SPANS[7]),
    (_NY_FIXED[0], _ZONED_SPANS[8]),
    (_NY_FIXED[0], ZERO),
    (_LH[2], S(minutes=30)),
    (_LH[2], S(minutes=-30)),
    (_SP, S(days=1)),
    (_EDGE[0], S(nanoseconds=1)),
    (_EDGE[1], S(nanoseconds=-1)),
    (_EDGE[2], S(days=1)),
    (_EDGE[4], S(days=1)),
    (_EDGE[5], S(days=-1)),
    (_EDGE[6], S(days=1, hours=2)),
    (_EDGE[6], S(days=1)),
    (_EDGE[3], MAXIMAL_TIME_NEG),
    (_EDGE[3], S(years=19998)),
]:
    case("zoned_checked_add", _zd, _s)
_ZONED_SDS = [d.sd(86400), d.sd(-3600, -1), d.sd(1800), d.SD_MAX, d.SD_MIN]
for _zd in [_NY_FIXED[1], _NY_FIXED[5], _LH[2], _EDGE[0], _EDGE[1]]:
    for _sd in _ZONED_SDS:
        case("zoned_checked_add_duration", _zd, _sd)
for _zd in [_NY_FIXED[1], _NY_FIXED[5], _EDGE[0], _EDGE[1]]:
    for _s in [S(days=1), S(hours=-1), S(days=-1, hours=-1), S(years=19998)]:
        case("zoned_checked_sub", _zd, _s)
        case("zoned_saturating_add", _zd, _s)
        case("zoned_saturating_sub", _zd, _s)
    for _sd in _ZONED_SDS:
        case("zoned_checked_sub_duration", _zd, _sd)
        case("zoned_saturating_add_duration", _zd, _sd)
        case("zoned_saturating_sub_duration", _zd, _sd)

# rounding
case("zoned_round_new")
case("zoned_round_smallest", RB(), "hour")
case("zoned_round_mode", RB(), "trunc")
case("zoned_round_increment", RB(), 15)
_ROUND_ZONED = [
    zoned(case_ts(case_utc(2024, 3, 10, 6, 30)), NY),  # 01:30 EST, half an hour before the gap
    zoned(case_ts(case_utc(2024, 3, 10, 6, 45)), NY),
    zoned(case_ts(case_utc(2024, 11, 3, 5, 40)), NY),  # 01:40 EDT
    zoned(case_ts(case_utc(2024, 11, 3, 6, 40)), NY),  # 01:40 EST
    zoned(case_ts(case_utc(2024, 3, 10, 16)), NY),  # 12:00 EDT on the 23-hour day: 11 of 23 hours
    zoned(case_ts(case_utc(2024, 3, 10, 16, 30)), NY),  # 11.5 of 23 hours
    zoned(case_ts(case_utc(2024, 11, 3, 16, 30)), NY),  # 11:30 EST on the 25-hour day: 12.5 of 25 hours
    zoned(case_ts(case_utc(2024, 11, 3, 16, 29)), NY),
    zoned(case_ts(case_utc(2011, 12, 29, 22)), APIA),
    zoned(case_ts(case_utc(2011, 12, 31, 10)), APIA),
    zoned(case_ts(case_utc(2024, 4, 6, 14, 50)), LORD_HOWE),  # 01:50 +11 (the fold's first)
    zoned(case_ts(case_utc(2024, 4, 6, 15, 20)), LORD_HOWE),  # 01:50 +10:30 (the fold's second)
    zoned(case_ts(case_utc(2024, 4, 6, 1)), LORD_HOWE),  # noon of the 24.5-hour day
    zoned(case_ts(case_utc(2018, 11, 4, 14)), SAO_PAULO),  # noon of the day starting at 01:00
    _EST,
]
for _zd in _ROUND_ZONED:
    for _b in [RB("hour"), RB("minute", "trunc", 30), RB("day"), RB("day", "trunc")]:
        case("zoned_round", _zd, _b)
for _zd, _b in [
    (_ROUND_ZONED[0], RB("day", "half_expand", 2)),
    (_ROUND_ZONED[0], RB("hour", "half_expand", 5)),
    (_ROUND_ZONED[0], RB("month")),
    (_ROUND_ZONED[0], RB("nanosecond")),
    (_ROUND_ZONED[2], RB("second", "expand", 30)),
    (_ROUND_ZONED[4], RB("day", "ceil")),
    (_ROUND_ZONED[4], RB("day", "floor")),
    (_EDGE[0], RB("day")),
    (_EDGE[0], RB("hour")),
    (_EDGE[2], RB("day")),
    (_EDGE[2], RB("hour")),
    (_EDGE[2], RB("minute", "trunc")),
    (_EDGE[3], RB("day")),
    (_EDGE[3], RB("hour", "floor")),
    (_EDGE[5], RB("day")),
    (_EDGE[1], RB("day", "floor")),
    (_EDGE[1], RB("hour", "floor")),
]:
    case("zoned_round", _zd, _b)


# the builder
def zoned_with_value(z, date_set=None, time_set=None, offset=None, disambiguation="compatible", conflict=None):
    """A `zoned_with_builder` of the zoned datetime `z`: its datetime builder with the setters applied, the offset
    (seconds) if set, the strategies."""
    dt = z["datetime"]
    return {
        "original": z,
        "datetime_with": tm.datetime_with_value(dt["date"], dt["time"], date_set, time_set),
        "offset": {"none": None} if offset is None else {"some": off(offset)},
        "disambiguation": disambiguation,
        "offset_conflict": conflict or "prefer_offset",
    }


_ZW_ZONED = [_NY_FIXED[1], _NY_FIXED[5], _EST, zoned(TS_MAX, F_MAX)]
for _zd in _ZW_ZONED[:3]:
    case("zoned_with", _zd)
_ZW_BASE = zoned_with_value(_NY_FIXED[1])
case("zoned_with_date", _ZW_BASE, cv.date(2024, 11, 3))
case("zoned_with_time", _ZW_BASE, tm.time(2, 30, 0, 0))
for _name, _params, _ in cv.DATE_WITH_SETTERS:
    case("zoned_with_" + _name, _ZW_BASE, *[{"era": "bce"}.get(n, 7) for n, _ in _params])
for _n, _ in tm.TIME_WITH_FIELDS:
    case("zoned_with_" + _n, _ZW_BASE, 7)
case("zoned_with_offset", _ZW_BASE, off(-14400))
case("zoned_with_offset_conflict", _ZW_BASE, "reject")
case("zoned_with_disambiguation", _ZW_BASE, "later")
case("zoned_with_hour", zoned_with_value(_NY_FIXED[1], {"year": 2023}, {"hour": 3}, -14400, "reject", "reject"), 4)
_FOLD_EDT, _FOLD_EST = _NY_FIXED[5], _NY_FIXED[6]
for _w in [
    zoned_with_value(_NY_FIXED[1]),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 2}),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 2}, None, "earlier"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 2}, None, "later"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 2}, None, "reject"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 3}),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 3}, None, "compatible", "reject"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 3}, None, "compatible", "always_offset"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 3}, None, "compatible", "always_time_zone"),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 3}, -14400, "compatible", "reject"),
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
    zoned_with_value(_NY_FIXED[1], {"month": 2, "day": 30}),
    zoned_with_value(_NY_FIXED[1], None, {"hour": 24}),
    zoned_with_value(_APIA, {"day": 30}),
    zoned_with_value(_APIA, {"day": 30}, None, None, "later"),
    zoned_with_value(_LH[2], None, {"minute": 59}),
    zoned_with_value(_LH[1], {"day": 6}),
    zoned_with_value(_EST, {"day": 10}, {"hour": 2}),
    zoned_with_value(_ZW_ZONED[3], {"day": 30}),
    zoned_with_value(_ZW_ZONED[3], None, {"hour": 0}, -M, "compatible", "always_offset"),
    zoned_with_value(zoned(TS_MIN, F_MIN), None, None, M, "compatible", "always_offset"),
]:
    case("zoned_with_build", _w)


# --- the oracle (oracle.py) ---

_RUST_TS = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()"


def _rust_timestamp_difference(a):
    b = a["round"]
    largest = b["largest"].get("some")
    setters = "" if largest is None else ".largest(jiff::Unit::{})".format(r.RUST_UNITS[largest])
    made = r.rust_builder("jiff::TimestampDifference", b, setters)
    return made.replace("::new()", "::new(" + _RUST_TS.format(**a["timestamp"]) + ")", 1)


_RUST_DA = {"compatible": "Compatible", "earlier": "Earlier", "later": "Later", "reject": "Reject"}
_RUST_OC = {
    "always_offset": "AlwaysOffset",
    "always_time_zone": "AlwaysTimeZone",
    "prefer_offset": "PreferOffset",
    "reject": "Reject",
}


def _rust_zoned_with(w):
    """`zw_of(zoned, |w| w<setters>)`: the original's builder with the date or time replaced when the datetime
    builder's originals differ from the zoned datetime's, then the setters."""
    dtw, dt = w["datetime_with"], w["original"]["datetime"]
    setters = ""
    if dtw["date_with"]["original"] != dt["date"]:
        setters += ".date({})".format(cv.jiff_date(dtw["date_with"]["original"]))
    if dtw["time_with"]["original"] != dt["time"]:
        setters += ".time({})".format(tm._jiff_time(dtw["time_with"]["original"]))
    setters += cv.date_with_setters(dtw["date_with"]) + tm._time_with_setters(dtw["time_with"])
    if "some" in w["offset"]:
        setters += ".offset(jiff::tz::Offset::from_seconds({}).unwrap())".format(w["offset"]["some"]["seconds"])
    setters += ".disambiguation(jiff::tz::Disambiguation::{})".format(_RUST_DA[w["disambiguation"]])
    setters += ".offset_conflict(jiff::tz::OffsetConflict::{})".format(_RUST_OC[w["offset_conflict"]])
    return "zw_of({}, |w| w{})".format(_rust_zoned(w["original"]), setters)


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
for _n in [n for n, _, _ in cv.DATE_WITH_SETTERS if n != "era_year"] + [n for n, _ in tm.TIME_WITH_FIELDS]:
    ORACLE["zoned_with_" + _n] = "{ZW0}.map(|w| w." + _n + "({a1}))"

ORACLE_ARGS = {
    TIMESTAMP_DIFFERENCE: ("TSD", _rust_timestamp_difference),
    OFFSET_ROUND: ("OR", lambda b: r.rust_builder("jiff::tz::OffsetRound", b)),
    r.builder_name("zoned"): ("ZR", lambda b: r.rust_builder("jiff::ZonedRound", b)),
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
    unit_of = {r.PLURAL[u]: u for u in r.UNITS}
    m = re.match(r"rounding to '([a-z]+)' is not supported", text)
    if m:
        return ["round_to_unit_unsupported", unit_of[m.group(1)]]
    m = re.match(r"'([a-z]+)' not allowed when rounding time zone offset", text)
    if m:
        return ["round_offset_unit", m.group(1)]
    return None
