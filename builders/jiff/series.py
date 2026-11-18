"""Series: jiff's `series(period)` of `Date`, `Time`, `DateTime`, `Timestamp` and `Zoned` and their iterators
(`DateSeries`, `TimeSeries`, `DateTimeSeries`, `TimestampSeries`, `ZonedSeries`), over the zoned_arith area.

An iterator is its state, a struct (`<t>_series_iter`, jiff's fields): `<t>_series(value, period)` makes it,
`<t>_series_next(series)` is `Iterator::next`, an option of the item `<t>_series_item`: the value yielded and the
state after it (the state is a value: the caller keeps the item's to go on); `<t>_series_nth(series, n)` is
`Iterator::nth` (the `n`th item, none for a negative `n`: Rust's `usize` has none). Every series is fused (jiff's
`FusedIterator`): once `next` yields none it yields none again, so a none carries no state.

- `Date`, `Time`, `DateTime`: the `step`th value is `start + period * step` (`span_checked_mul`, then the type's
  `checked_add`; not repeated addition: a month series from the 31st clamps each month from the start), the step
  counting up; an error of either (or the step's own overflow) ends the series.
- `Timestamp`: the period as a signed duration (`TryFrom<Span>`; a period with calendar units has none, so its series
  is empty), each next value the previous plus it; a value is yielded only when its successor exists (jiff computes
  the successor first: the last representable timestamp of a series is never yielded).
- `Zoned`: as the civil series, `start + period * step` (`Zoned::checked_add`), with the timestamp of the last item
  yielded (`prev`): a value whose timestamp isn't strictly after it (before it, for a negative period) is skipped
  (a day skipped by a time zone, Pacific/Apia's 2011-12-30, yields the same instant for two steps); a zero period
  yields its start forever."""

from . import duration as d
from . import span as sp
from .round import call_result
from .civil import DATE, DATETIME, TIME, date, jiff_date
from .spec import I64_MAX, Case, fn, option, struct
from .spec import case_ts, case_utc
from .time import _jiff_datetime, _jiff_time
from .timestamp import TS
from .zoned import APIA, LORD_HOWE, NY, TS_MAX, TS_MIN, UTC, ZONED, ZONED_REF, _rust_zoned, _timestamp_cmp, zoned

SPAN = sp.SPAN
O_TS = option(TS)
O_SD = option(d.SD)


# --- the civil series and Zoned's: `start + period * step` ---

# (type, the value's parameter, the type's `checked_add` of a span)
CIVIL = [(DATE, "date", "date_checked_add"), (TIME, "time", "time_checked_add")]
CIVIL.append((DATETIME, "datetime", "datetime_checked_add"))

ITERS = {}
ITEMS = {}
for _ty, _, _ in CIVIL:
    ITERS[_ty] = struct(_ty + "_series_iter", ("start", _ty), ("period", SPAN), ("step", "i64"))
ITERS[ZONED] = struct("zoned_series_iter", ("start", ZONED), ("prev", O_TS), ("period", SPAN), ("step", "i64"))
ITERS[TS] = struct("timestamp_series_iter", ("ts", TS), ("duration", O_SD))
for _ty, _iter in list(ITERS.items()):
    ITEMS[_ty] = struct(_ty + "_series_item", ("series", _iter), ("value", _ty))
O_ITEMS = {_ty: option(_item) for _ty, _item in ITEMS.items()}


def _s(c, *fields):
    return c.get(c.p("series"), *fields)


def _stepped(c, ty, add, accept):
    """The body of a `start + period * step` series' `next`: from the state's step, the step's product of the
    period added to the start (`add`); `accept(z)` (z a thunk of the value) is a statement list leaving with the item
    or going on to the next step (None: every value is the next item)."""
    o = O_ITEMS[ty]
    item = lambda: c.new(  # noqa: E731
        ITEMS[ty],
        series=_state(c, ty),
        value=c.v("v"),
    )
    on_value = [c.ret(c.some(o, item()))] if accept is None else accept(lambda: c.v("v"))
    added = c.match(
        call_result(c, "span_checked_mul", _s(c, "period"), c.v("step")),
        [
            ("err", c.ret(c.none(o))),
            (
                "ok",
                c.seq(
                    c.if_(c.eq(c.v("step"), c.k64(I64_MAX)), c.ret(c.none(o))),
                    c.set(c.v("step"), c.add(c.v("step"), c.k64(1))),
                    c.match(
                        call_result(c, add, c.v("start"), c.v("span")),
                        [("err", c.ret(c.none(o))), ("ok", c.seq(*on_value))],
                        bind="v",
                    ),
                ),
            ),
        ],
        bind="span",
    )
    # the start taken out of the state once (a zoned one is moved into the item's state, borrowed by each step)
    return c.seq(c.let("start", _s(c, "start")), c.let("step", _s(c, "step")), c.loop("steps", added))


def _state(c, ty):
    """The state after the item `v` at the step `step` from `start` (locals)."""
    if ty == ZONED:
        return c.new(
            ITERS[ty],
            start=c.v("start"),
            prev=c.some(O_TS, c.get(c.v("v"), "timestamp")),
            period=_s(c, "period"),
            step=c.v("step"),
        )
    return c.new(ITERS[ty], start=c.v("start"), period=_s(c, "period"), step=c.v("step"))


def _civil_fns(ty, param, add):
    @fn(ty + "_series", [(param, ty), ("period", SPAN)], ITERS[ty])
    def series(c):
        return c.ret(c.new(ITERS[ty], start=c.p(param), period=c.p("period"), step=c.k64(0)))

    @fn(ty + "_series_next", [("series", ITERS[ty])], O_ITEMS[ty], calls=["span_checked_mul", add])
    def series_next(c):
        return _stepped(c, ty, add, None)

    _nth_fn(ty)


def _nth_fn(ty):
    @fn(ty + "_series_nth", [("series", ITERS[ty]), ("n", "i64")], O_ITEMS[ty], calls=[ty + "_series_next"])
    def series_nth(c):
        """`Iterator::nth`: `n` items skipped (as `next` yields them, ending at the first none), then the next."""
        o = O_ITEMS[ty]
        step = c.match(
            c.v("cur"),
            [
                ("none", c.ret(c.none(o))),
                (
                    "some",
                    c.seq(
                        c.if_(c.eq(c.v("i"), c.p("n")), c.ret(c.some(o, c.v("it")))),
                        c.set(c.v("cur"), c.call(ty + "_series_next", c.get(c.v("it"), "series"))),
                        c.set(c.v("i"), c.add(c.v("i"), c.k64(1))),
                    ),
                ),
            ],
            bind="it",
        )
        return c.seq(
            c.if_(c.lt(c.p("n"), c.k64(0)), c.ret(c.none(o))),
            c.let("i", c.k64(0)),
            c.let("cur", c.call(ty + "_series_next", c.p("series"))),
            c.loop("items", step),
        )


for _ty, _param, _add in CIVIL:
    _civil_fns(_ty, _param, _add)


@fn("zoned_series", [("zoned", ZONED_REF), ("period", SPAN)], ITERS[ZONED], calls=["zoned_clone"])
def zoned_series(c):
    """jiff's `Zoned::series(&self, period)`: the series starts at a clone of it."""
    start = c.call("zoned_clone", c.p("zoned"))
    return c.ret(c.new(ITERS[ZONED], start=start, prev=c.none(O_TS), period=c.p("period"), step=c.k64(0)))


@fn("zoned_series_next", [("series", ITERS[ZONED])], O_ITEMS[ZONED], calls=["span_checked_mul", "zoned_checked_add"])
def zoned_series_next(c):
    """jiff's `ZonedSeries::next`: the value is the item when its timestamp is strictly after the previous item's
    (before it, for a negative period; any, for a zero period or the first item)."""

    def accept(z):
        sign = lambda: c.get(_s(c, "period"), "sign")  # noqa: E731
        cmp = lambda: _timestamp_cmp(c, lambda: c.v("prev"), lambda: c.get(z(), "timestamp"))  # noqa: E731
        ordered = c.if_(
            c.gt(sign(), c.k(0, "i8")),
            c.eq(cmp(), c.k(-1, "i8")),
            c.if_(c.lt(sign(), c.k(0, "i8")), c.eq(cmp(), c.k(1, "i8")), c.k(True, "bool")),
        )
        item = lambda: c.new(ITEMS[ZONED], series=_state(c, ZONED), value=z())  # noqa: E731
        return [
            c.match(
                _s(c, "prev"),
                [
                    ("none", c.ret(c.some(O_ITEMS[ZONED], item()))),
                    ("some", c.if_(ordered, c.ret(c.some(O_ITEMS[ZONED], item())))),
                ],
                bind="prev",
            )
        ]

    return _stepped(c, ZONED, "zoned_checked_add", accept)


_nth_fn(ZONED)


# --- Timestamp's: the period as a signed duration, added to the previous value ---


@fn("timestamp_series", [("timestamp", TS), ("period", SPAN)], ITERS[TS], calls=["span_to_signed_duration"])
def timestamp_series(c):
    """`TimestampSeries::new`: the period's signed duration, none when it has none (calendar units)."""
    made = lambda dur: c.new(ITERS[TS], ts=c.p("timestamp"), duration=dur)  # noqa: E731
    return c.ret(
        c.match(
            call_result(c, "span_to_signed_duration", c.p("period")),
            [("ok", made(c.some(O_SD, c.v("sd")))), ("err", made(c.none(O_SD)))],
            bind="sd",
        )
    )


@fn("timestamp_series_next", [("series", ITERS[TS])], O_ITEMS[TS], calls=["timestamp_checked_add"])
def timestamp_series_next(c):
    """`TimestampSeries::next`: the state's timestamp, when adding the duration to it succeeds (the sum is the next
    state's)."""
    o = O_ITEMS[TS]
    item = lambda: c.new(  # noqa: E731
        ITEMS[TS], series=c.new(ITERS[TS], ts=c.v("next"), duration=_s(c, "duration")), value=_s(c, "ts")
    )
    added = c.match(
        call_result(c, "timestamp_checked_add", _s(c, "ts"), c.v("dur")),
        [("err", c.none(o)), ("ok", c.some(o, item()))],
        bind="next",
    )
    return c.ret(c.match(_s(c, "duration"), [("none", c.none(o)), ("some", added)], bind="dur"))


_nth_fn(TS)


# --- tests ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


S = sp.span
# items of each series: the first ones, and far ones (the series' ends)
_NTHS = [0, 1, 2, 3, 4, 5, 12]


def _civil_cases(ty, starts_periods, far):
    for start, period in starts_periods:
        case(ty + "_series", start, period)
        it = {"start": start, "period": period, "step": 0}
        case(ty + "_series_next", it)
        for n in _NTHS + far + [-1]:
            case(ty + "_series_nth", it, n)


_civil_cases(
    DATE,
    [
        (date(2024, 1, 31), S(months=1)),  # clamped from the start each step: Feb 29, Mar 31, Apr 30
        (date(2024, 2, 29), S(years=1)),
        (date(2024, 3, 1), S(days=-1)),
        (date(2024, 1, 1), S(weeks=2, days=3)),
        (date(9999, 12, 25), S(days=2)),  # ends at the year's end
        (date(-9999, 1, 5), S(days=-1)),
        (date(2024, 6, 1), sp.ZERO),
        (date(2024, 6, 1), S(hours=36)),
        (date(2024, 6, 1), S(years=19998)),
        (date(-9999, 1, 1), S(years=19998)),
        (date(2000, 1, 1), S(years=1000)),  # the span's product overflows past 19 steps
    ],
    [100, 7999],
)
_civil_cases(
    TIME,
    [
        ({"hour": 23, "minute": 0, "second": 0, "subsec_nanosecond": 0}, S(minutes=15)),  # ends at midnight
        ({"hour": 0, "minute": 0, "second": 1, "subsec_nanosecond": 5}, S(seconds=-1)),
        ({"hour": 12, "minute": 0, "second": 0, "subsec_nanosecond": 0}, S(hours=5, nanoseconds=7)),
        ({"hour": 12, "minute": 0, "second": 0, "subsec_nanosecond": 0}, S(days=1)),
        ({"hour": 1, "minute": 2, "second": 3, "subsec_nanosecond": 4}, sp.ZERO),
        ({"hour": 0, "minute": 0, "second": 0, "subsec_nanosecond": 0}, S(nanoseconds=sp._max("nanoseconds"))),
    ],
    [100, 1440],
)
_W = lambda y, mo, dd, h=0, mi=0: {  # noqa: E731
    "date": date(y, mo, dd),
    "time": {"hour": h, "minute": mi, "second": 0, "subsec_nanosecond": 0},
}
_civil_cases(
    DATETIME,
    [
        (_W(2024, 1, 31, 23, 30), S(months=1, hours=1)),
        (_W(2024, 2, 28, 22), S(hours=1)),
        (_W(2024, 3, 1, 0, 30), S(minutes=-45)),
        (_W(9999, 12, 31, 20), S(hours=1)),
        (_W(-9999, 1, 1, 3), S(hours=-1)),
        (_W(2024, 5, 5), sp.ZERO),
        (_W(2024, 5, 5), S(years=19998, months=11)),
    ],
    [100, 30],
)

_SD_HOUR, _SD_NEG = d.sd(3600), d.sd(-1, -500_000_000)
for _t, _period in [
    (case_ts(1_700_000_000), S(hours=1)),
    (case_ts(-1, -1), S(seconds=-1, milliseconds=-500)),
    (case_ts(0), S(days=1)),
    (case_ts(0), S(months=1)),
    (case_ts(0), sp.ZERO),
    (TS_MAX, S(nanoseconds=1)),
    (case_ts(TS_MAX["second"] - 2), S(seconds=1)),
    (case_ts(TS_MIN["second"] + 3), S(seconds=-1)),
]:
    case("timestamp_series", _t, _period)
for _t, _dur in [
    (case_ts(1_700_000_000), {"some": _SD_HOUR}),
    (case_ts(-1, -1), {"some": _SD_NEG}),
    (case_ts(0), {"none": None}),
    (case_ts(5), {"some": d.sd(0)}),
    (TS_MAX, {"some": d.sd(0, 1)}),
    (case_ts(TS_MAX["second"] - 2), {"some": d.sd(1)}),  # the last second isn't yielded: its successor overflows
    (case_ts(TS_MIN["second"] + 3), {"some": d.sd(-1)}),
]:
    _it = {"ts": _t, "duration": _dur}
    case("timestamp_series_next", _it)
    for _n in _NTHS + [100, -1]:
        case("timestamp_series_nth", _it, _n)

_ZONED = [
    (zoned(case_ts(case_utc(2024, 3, 9, 7, 30)), NY), S(days=1)),  # 2024-03-09 02:30 EST: the next day's is in the gap
    (zoned(case_ts(case_utc(2024, 3, 10, 5)), NY), S(minutes=30)),  # through the gap by the clock's time
    (zoned(case_ts(case_utc(2024, 11, 3, 4, 30)), NY), S(minutes=30)),  # through the fold: both 01:30s
    (zoned(case_ts(case_utc(2024, 11, 2, 5, 30)), NY), S(days=1)),  # 01:30 EDT: the next day's is the fold's first
    (zoned(case_ts(case_utc(2011, 12, 28, 10)), APIA), S(days=1)),  # 2011-12-28 00:00 -10: 12-30 is skipped
    (zoned(case_ts(case_utc(2012, 1, 1, 10) - 86400 * 1), APIA), S(days=-1)),  # back over the skipped day
    (zoned(case_ts(case_utc(2011, 12, 28, 10)), APIA), sp.ZERO),
    (zoned(case_ts(case_utc(2024, 4, 5, 14, 45)), LORD_HOWE), S(days=1)),  # the half-hour fold
    (zoned(case_ts(case_utc(2024, 1, 31, 17)), NY), S(months=1)),
    (zoned(case_ts(TS_MAX["second"] - 3600 * 2), UTC), S(hours=1)),  # ends at the timestamp's end
    (zoned(case_ts(TS_MIN["second"] + 3600 * 2), UTC), S(hours=-1)),
]
for _z, _period in _ZONED:
    case("zoned_series", _z, _period)
    _it = {"start": _z, "prev": {"none": None}, "period": _period, "step": 0}
    case("zoned_series_next", _it)
    for _n in _NTHS + [40, -1]:
        case("zoned_series_nth", _it, _n)


# --- the oracle (oracle.py) ---

_SDR = "jiff::SignedDuration::new({secs}, {nanos})"


def _rust_civil_iter(make):
    """A civil series' state as `(start, period, the iterator at its step)` (`ser_at`)."""

    def rust(it):
        start, period = make(it["start"]), sp._rust_span(it["period"])
        return "({}, {}, ser_at({}.series({}), {}))".format(start, period, start, period, it["step"])

    return rust


def _rust_ts_iter(it):
    dur = it["duration"]
    rust_dur = "None" if "none" in dur else "Some({})".format(_SDR.format(**dur["some"]))
    ts = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()".format(**it["ts"])
    return "({}, tser({}, {}))".format(rust_dur, ts, rust_dur)


def _rust_zoned_iter(it):
    """A zoned series' first state (the cases' only one)."""
    assert "none" in it["prev"] and it["step"] == 0, it
    start, period = _rust_zoned(it["start"]), sp._rust_span(it["period"])
    return "({}, {}, {}.series({}))".format(start, period, start, period)


# the value's ORACLE_ARGS prefix and the iterator's
_PREFIX = {DATE: ("D", "DSI"), TIME: ("T", "TMSI"), DATETIME: ("DT", "DTSI")}
_MAKE = {DATE: jiff_date, TIME: _jiff_time, DATETIME: _jiff_datetime}

ORACLE = {
    "timestamp_series": "ts_ser({T0}, {SP1})",
    "timestamp_series_next": "ts_nth({TSI0}, 0)",
    "timestamp_series_nth": "ts_nth({TSI0}, {a1})",
    "zoned_series": "ZSer({ZD0}, {SP1}, {ZD0}.series({SP1}))",
    "zoned_series_next": "z_nth({ZSI0}, 0)",
    "zoned_series_nth": "z_nth({ZSI0}, {a1})",
}
ORACLE_ARGS = {ITERS[TS]: ("TSI", _rust_ts_iter), ITERS[ZONED]: ("ZSI", _rust_zoned_iter)}
for _ty, _, _ in CIVIL:
    _v, _i = _PREFIX[_ty]
    ORACLE[_ty + "_series"] = "CivSer({%s0}, {SP1}, {%s0}.series({SP1}))" % (_v, _v)
    ORACLE[_ty + "_series_next"] = "ser_nth({%s0}, 0)" % _i
    ORACLE[_ty + "_series_nth"] = "ser_nth({%s0}, {a1})" % _i
    ORACLE_ARGS[ITERS[_ty]] = (_i, _rust_civil_iter(_MAKE[_ty]))

ORACLE_ENUM_ARGS = {}

# `SerItem`: an item (its state's JSON and its value's); `CivSer`/`ZSer`/`TsSer`: a series' state as its JSON (the
# start and period are the case's, the step, `prev` and `ts` read from the iterator's `Debug` text); `ser_at`: a
# civil series advanced to a step; `tser`: a timestamp series from its state; `*_nth`: `Iterator::nth` with the
# state after it.
ORACLE_OUT = r"""
fn ser_step<I: std::fmt::Debug>(it: &I) -> i64 {
    dbg_field(&format!("{:?}", it), "step").parse().unwrap()
}

fn ser_at<I: Iterator + std::fmt::Debug>(mut it: I, step: i64) -> I {
    for _ in 0..step {
        it.next();
    }
    assert_eq!(ser_step(&it), step);
    it
}

struct SerItem(String, String);

impl Out for SerItem {
    fn out(&self) -> String {
        format!("{{\"series\":{},\"value\":{}}}", self.0, self.1)
    }
}

struct CivSer<V, I>(V, jiff::Span, I);

impl<V: Out, I: std::fmt::Debug> Out for CivSer<V, I> {
    fn out(&self) -> String {
        format!(
            "{{\"start\":{},\"period\":{},\"step\":{}}}",
            self.0.out(),
            self.1.out(),
            ser_step(&self.2)
        )
    }
}

fn ser_nth<V: Out, I: Iterator<Item = V> + std::fmt::Debug>(s: (V, jiff::Span, I), n: i64) -> Option<SerItem> {
    if n < 0 {
        return None;
    }
    let (start, period, mut it) = s;
    let v = it.nth(n as usize)?;
    Some(SerItem(CivSer(start, period, it).out(), v.out()))
}

struct ZSer(jiff::Zoned, jiff::Span, jiff::ZonedSeries);

impl Out for ZSer {
    fn out(&self) -> String {
        let s = format!("{:?}", self.2);
        let prev: Option<jiff::Timestamp> = dbg_some(dbg_field(&s, "prev")).map(|t| t.parse().unwrap());
        format!(
            "{{\"start\":{},\"prev\":{},\"period\":{},\"step\":{}}}",
            self.0.out(),
            prev.out(),
            self.1.out(),
            ser_step(&self.2)
        )
    }
}

fn z_nth(s: (jiff::Zoned, jiff::Span, jiff::ZonedSeries), n: i64) -> Option<SerItem> {
    if n < 0 {
        return None;
    }
    let (start, period, mut it) = s;
    let v = it.nth(n as usize)?;
    Some(SerItem(ZSer(start, period, it).out(), v.out()))
}

struct TsSer(Option<jiff::SignedDuration>, jiff::TimestampSeries);

impl Out for TsSer {
    fn out(&self) -> String {
        let ts: jiff::Timestamp = dbg_field(&format!("{:?}", self.1), "ts").parse().unwrap();
        format!("{{\"ts\":{},\"duration\":{}}}", ts.out(), self.0.out())
    }
}

fn ts_ser(ts: jiff::Timestamp, period: jiff::Span) -> TsSer {
    TsSer(jiff::SignedDuration::try_from(period).ok(), ts.series(period))
}

fn tser(ts: jiff::Timestamp, d: Option<jiff::SignedDuration>) -> jiff::TimestampSeries {
    match d {
        Some(d) => ts.series(jiff::Span::try_from(d).unwrap()),
        None => ts.series(jiff::Span::new().months(1)),
    }
}

fn ts_nth(s: (Option<jiff::SignedDuration>, jiff::TimestampSeries), n: i64) -> Option<SerItem> {
    if n < 0 {
        return None;
    }
    let (dur, mut it) = s;
    let v = it.nth(n as usize)?;
    Some(SerItem(TsSer(dur, it).out(), v.out()))
}
"""
