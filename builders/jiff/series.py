"""Series: jiff's `series(period)` of `Date`, `Time`, `DateTime`, `Timestamp` and `Zoned` and their iterators
(`DateSeries`, `TimeSeries`, `DateTimeSeries`, `TimestampSeries`, `ZonedSeries`), over the zoned_arith area.

An iterator is its state, a struct (`<t>_series_iterator`, jiff's fields): `<t>_series(value, period)` makes it,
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

from . import duration, span
from .round import call_result
from .civil import DATE, DATETIME, TIME, date, jiff_date
from .spec import I64_MAX, Case, function, option, struct
from .spec import case_timestamp, case_utc
from .time import _jiff_datetime, _jiff_time
from .timestamp import TIMESTAMP
from .zoned import (
    APIA,
    LORD_HOWE,
    NEW_YORK,
    TS_MAX,
    TS_MIN,
    UTC,
    ZONED,
    ZONED_REF,
    _rust_zoned,
    _timestamp_compare,
    zoned,
)

SPAN = span.SPAN
OPTION_TIMESTAMP = option(TIMESTAMP)
OPTION_SIGNED_DURATION = option(duration.SIGNED_DURATION)


# --- the civil series and Zoned's: `start + period * step` ---

# (type, the value's parameter, the type's `checked_add` of a span)
CIVIL = [(DATE, "date", "date_checked_add"), (TIME, "time", "time_checked_add")]
CIVIL.append((DATETIME, "datetime", "datetime_checked_add"))

ITERATORS = {}
ITEMS = {}
for _type, _, _ in CIVIL:
    ITERATORS[_type] = struct(_type + "_series_iterator", ("start", _type), ("period", SPAN), ("step", "i64"))
ITERATORS[ZONED] = struct(
    "zoned_series_iterator", ("start", ZONED), ("prev", OPTION_TIMESTAMP), ("period", SPAN), ("step", "i64")
)
ITERATORS[TIMESTAMP] = struct("timestamp_series_iterator", ("ts", TIMESTAMP), ("duration", OPTION_SIGNED_DURATION))
for _type, _iterator in list(ITERATORS.items()):
    ITEMS[_type] = struct(_type + "_series_item", ("series", _iterator), ("value", _type))
OPTION_ITEMS = {_type: option(_item) for _type, _item in ITEMS.items()}


def _series_field(context, *fields):
    return context.get(context.parameter("series"), *fields)


def _stepped(context, type_, add, accept):
    """The body of a `start + period * step` series' `next`: from the state's step, the step's product of the
    period added to the start (`add`); `accept(value)` (`value` a thunk of the value) is a statement list leaving
    with the item or going on to the next step (None: every value is the next item)."""
    option_item = OPTION_ITEMS[type_]

    def item():
        return context.new(
            ITEMS[type_],
            series=_state(context, type_),
            value=context.use("value"),
        )

    on_value = (
        [context.return_(context.some(option_item, item()))] if accept is None else accept(lambda: context.use("value"))
    )
    added = context.match(
        call_result(context, "span_checked_mul", _series_field(context, "period"), context.use("step")),
        [
            ("err", context.return_(context.none(option_item))),
            (
                "ok",
                context.sequence(
                    context.if_(
                        context.equal(context.use("step"), context.constant_i64(I64_MAX)),
                        context.return_(context.none(option_item)),
                    ),
                    context.set(context.use("step"), context.add(context.use("step"), context.constant_i64(1))),
                    context.match(
                        call_result(context, add, context.use("start"), context.use("span")),
                        [("err", context.return_(context.none(option_item))), ("ok", context.sequence(*on_value))],
                        bind="value",
                    ),
                ),
            ),
        ],
        bind="span",
    )
    # the start taken out of the state once (a zoned one is moved into the item's state, borrowed by each step)
    return context.sequence(
        context.let("start", _series_field(context, "start")),
        context.let("step", _series_field(context, "step")),
        context.loop("steps", added),
    )


def _state(context, type_):
    """The state after the item `value` at the step `step` from `start` (locals)."""
    if type_ == ZONED:
        return context.new(
            ITERATORS[type_],
            start=context.use("start"),
            prev=context.some(OPTION_TIMESTAMP, context.get(context.use("value"), "timestamp")),
            period=_series_field(context, "period"),
            step=context.use("step"),
        )
    return context.new(
        ITERATORS[type_], start=context.use("start"), period=_series_field(context, "period"), step=context.use("step")
    )


def _civil_functions(type_, parameter, add):
    @function(type_ + "_series", [(parameter, type_), ("period", SPAN)], ITERATORS[type_])
    def series(context):
        return context.return_(
            context.new(
                ITERATORS[type_],
                start=context.parameter(parameter),
                period=context.parameter("period"),
                step=context.constant_i64(0),
            )
        )

    @function(
        type_ + "_series_next", [("series", ITERATORS[type_])], OPTION_ITEMS[type_], calls=["span_checked_mul", add]
    )
    def series_next(context):
        return _stepped(context, type_, add, None)

    _nth_function(type_)


def _nth_function(type_):
    @function(
        type_ + "_series_nth",
        [("series", ITERATORS[type_]), ("n", "i64")],
        OPTION_ITEMS[type_],
        calls=[type_ + "_series_next"],
    )
    def series_nth(context):
        """`Iterator::nth`: `n` items skipped (as `next` yields them, ending at the first none), then the next."""
        option_item = OPTION_ITEMS[type_]
        step = context.match(
            context.use("current"),
            [
                ("none", context.return_(context.none(option_item))),
                (
                    "some",
                    context.sequence(
                        context.if_(
                            context.equal(context.use("i"), context.parameter("n")),
                            context.return_(context.some(option_item, context.use("item"))),
                        ),
                        context.set(
                            context.use("current"),
                            context.call(type_ + "_series_next", context.get(context.use("item"), "series")),
                        ),
                        context.set(context.use("i"), context.add(context.use("i"), context.constant_i64(1))),
                    ),
                ),
            ],
            bind="item",
        )
        return context.sequence(
            context.if_(
                context.less(context.parameter("n"), context.constant_i64(0)),
                context.return_(context.none(option_item)),
            ),
            context.let("i", context.constant_i64(0)),
            context.let("current", context.call(type_ + "_series_next", context.parameter("series"))),
            context.loop("items", step),
        )


for _type, _param, _add in CIVIL:
    _civil_functions(_type, _param, _add)


@function("zoned_series", [("zoned", ZONED_REF), ("period", SPAN)], ITERATORS[ZONED], calls=["zoned_clone"])
def zoned_series(context):
    """jiff's `Zoned::series(&self, period)`: the series starts at a clone of it."""
    start = context.call("zoned_clone", context.parameter("zoned"))
    return context.return_(
        context.new(
            ITERATORS[ZONED],
            start=start,
            prev=context.none(OPTION_TIMESTAMP),
            period=context.parameter("period"),
            step=context.constant_i64(0),
        )
    )


@function(
    "zoned_series_next",
    [("series", ITERATORS[ZONED])],
    OPTION_ITEMS[ZONED],
    calls=["span_checked_mul", "zoned_checked_add"],
)
def zoned_series_next(context):
    """jiff's `ZonedSeries::next`: the value is the item when its timestamp is strictly after the previous item's
    (before it, for a negative period; any, for a zero period or the first item)."""

    def accept(value):
        def sign():
            return context.get(_series_field(context, "period"), "sign")

        def compare():
            return _timestamp_compare(
                context, lambda: context.use("previous"), lambda: context.get(value(), "timestamp")
            )

        ordered = context.if_(
            context.greater(sign(), context.constant(0, "i8")),
            context.equal(compare(), context.constant(-1, "i8")),
            context.if_(
                context.less(sign(), context.constant(0, "i8")),
                context.equal(compare(), context.constant(1, "i8")),
                context.constant(True, "bool"),
            ),
        )

        def item():
            return context.new(ITEMS[ZONED], series=_state(context, ZONED), value=value())

        return [
            context.match(
                _series_field(context, "prev"),
                [
                    ("none", context.return_(context.some(OPTION_ITEMS[ZONED], item()))),
                    ("some", context.if_(ordered, context.return_(context.some(OPTION_ITEMS[ZONED], item())))),
                ],
                bind="previous",
            )
        ]

    return _stepped(context, ZONED, "zoned_checked_add", accept)


_nth_function(ZONED)


# --- Timestamp's: the period as a signed duration, added to the previous value ---


@function(
    "timestamp_series",
    [("timestamp", TIMESTAMP), ("period", SPAN)],
    ITERATORS[TIMESTAMP],
    calls=["span_to_signed_duration"],
)
def timestamp_series(context):
    """`TimestampSeries::new`: the period's signed duration, none when it has none (calendar units)."""

    def made(duration):
        return context.new(ITERATORS[TIMESTAMP], ts=context.parameter("timestamp"), duration=duration)

    return context.return_(
        context.match(
            call_result(context, "span_to_signed_duration", context.parameter("period")),
            [
                ("ok", made(context.some(OPTION_SIGNED_DURATION, context.use("signed_duration")))),
                ("err", made(context.none(OPTION_SIGNED_DURATION))),
            ],
            bind="signed_duration",
        )
    )


@function(
    "timestamp_series_next",
    [("series", ITERATORS[TIMESTAMP])],
    OPTION_ITEMS[TIMESTAMP],
    calls=["timestamp_checked_add"],
)
def timestamp_series_next(context):
    """`TimestampSeries::next`: the state's timestamp, when adding the duration to it succeeds (the sum is the next
    state's)."""
    option_item = OPTION_ITEMS[TIMESTAMP]

    def item():
        return context.new(
            ITEMS[TIMESTAMP],
            series=context.new(
                ITERATORS[TIMESTAMP], ts=context.use("next"), duration=_series_field(context, "duration")
            ),
            value=_series_field(context, "ts"),
        )

    added = context.match(
        call_result(context, "timestamp_checked_add", _series_field(context, "ts"), context.use("duration")),
        [("err", context.none(option_item)), ("ok", context.some(option_item, item()))],
        bind="next",
    )
    return context.return_(
        context.match(
            _series_field(context, "duration"), [("none", context.none(option_item)), ("some", added)], bind="duration"
        )
    )


_nth_function(TIMESTAMP)


# --- tests ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


span_of = span.span
# items of each series: the first ones, and far ones (the series' ends)
_NTH_INDICES = [0, 1, 2, 3, 4, 5, 12]


def _civil_cases(type_, starts_periods, far):
    for start, period in starts_periods:
        case(type_ + "_series", start, period)
        state = {"start": start, "period": period, "step": 0}
        case(type_ + "_series_next", state)
        for index in _NTH_INDICES + far + [-1]:
            case(type_ + "_series_nth", state, index)


_civil_cases(
    DATE,
    [
        (date(2024, 1, 31), span_of(months=1)),  # clamped from the start each step: Feb 29, Mar 31, Apr 30
        (date(2024, 2, 29), span_of(years=1)),
        (date(2024, 3, 1), span_of(days=-1)),
        (date(2024, 1, 1), span_of(weeks=2, days=3)),
        (date(9999, 12, 25), span_of(days=2)),  # ends at the year's end
        (date(-9999, 1, 5), span_of(days=-1)),
        (date(2024, 6, 1), span.ZERO),
        (date(2024, 6, 1), span_of(hours=36)),
        (date(2024, 6, 1), span_of(years=19998)),
        (date(-9999, 1, 1), span_of(years=19998)),
        (date(2000, 1, 1), span_of(years=1000)),  # the span's product overflows past 19 steps
    ],
    [100, 7999],
)
_civil_cases(
    TIME,
    [
        ({"hour": 23, "minute": 0, "second": 0, "subsec_nanosecond": 0}, span_of(minutes=15)),  # ends at midnight
        ({"hour": 0, "minute": 0, "second": 1, "subsec_nanosecond": 5}, span_of(seconds=-1)),
        ({"hour": 12, "minute": 0, "second": 0, "subsec_nanosecond": 0}, span_of(hours=5, nanoseconds=7)),
        ({"hour": 12, "minute": 0, "second": 0, "subsec_nanosecond": 0}, span_of(days=1)),
        ({"hour": 1, "minute": 2, "second": 3, "subsec_nanosecond": 4}, span.ZERO),
        ({"hour": 0, "minute": 0, "second": 0, "subsec_nanosecond": 0}, span_of(nanoseconds=span._max("nanoseconds"))),
    ],
    [100, 1440],
)


def _datetime_of(year, month, day, hour=0, minute=0):
    return {
        "date": date(year, month, day),
        "time": {"hour": hour, "minute": minute, "second": 0, "subsec_nanosecond": 0},
    }


_civil_cases(
    DATETIME,
    [
        (_datetime_of(2024, 1, 31, 23, 30), span_of(months=1, hours=1)),
        (_datetime_of(2024, 2, 28, 22), span_of(hours=1)),
        (_datetime_of(2024, 3, 1, 0, 30), span_of(minutes=-45)),
        (_datetime_of(9999, 12, 31, 20), span_of(hours=1)),
        (_datetime_of(-9999, 1, 1, 3), span_of(hours=-1)),
        (_datetime_of(2024, 5, 5), span.ZERO),
        (_datetime_of(2024, 5, 5), span_of(years=19998, months=11)),
    ],
    [100, 30],
)

_SIGNED_DURATION_HOUR, _SIGNED_DURATION_NEGATIVE = duration.signed_duration_argument(
    3600
), duration.signed_duration_argument(-1, -500_000_000)
for _timestamp, _period in [
    (case_timestamp(1_700_000_000), span_of(hours=1)),
    (case_timestamp(-1, -1), span_of(seconds=-1, milliseconds=-500)),
    (case_timestamp(0), span_of(days=1)),
    (case_timestamp(0), span_of(months=1)),
    (case_timestamp(0), span.ZERO),
    (TS_MAX, span_of(nanoseconds=1)),
    (case_timestamp(TS_MAX["second"] - 2), span_of(seconds=1)),
    (case_timestamp(TS_MIN["second"] + 3), span_of(seconds=-1)),
]:
    case("timestamp_series", _timestamp, _period)
for _timestamp, _duration in [
    (case_timestamp(1_700_000_000), {"some": _SIGNED_DURATION_HOUR}),
    (case_timestamp(-1, -1), {"some": _SIGNED_DURATION_NEGATIVE}),
    (case_timestamp(0), {"none": None}),
    (case_timestamp(5), {"some": duration.signed_duration_argument(0)}),
    (TS_MAX, {"some": duration.signed_duration_argument(0, 1)}),
    (
        case_timestamp(TS_MAX["second"] - 2),
        {"some": duration.signed_duration_argument(1)},
    ),  # the last second isn't yielded: its successor overflows
    (case_timestamp(TS_MIN["second"] + 3), {"some": duration.signed_duration_argument(-1)}),
]:
    _iterator_state = {"ts": _timestamp, "duration": _duration}
    case("timestamp_series_next", _iterator_state)
    for _index in _NTH_INDICES + [100, -1]:
        case("timestamp_series_nth", _iterator_state, _index)

_ZONED = [
    (
        zoned(case_timestamp(case_utc(2024, 3, 9, 7, 30)), NEW_YORK),
        span_of(days=1),
    ),  # 2024-03-09 02:30 EST: the next day's is in the gap
    (
        zoned(case_timestamp(case_utc(2024, 3, 10, 5)), NEW_YORK),
        span_of(minutes=30),
    ),  # through the gap by the clock's time
    (
        zoned(case_timestamp(case_utc(2024, 11, 3, 4, 30)), NEW_YORK),
        span_of(minutes=30),
    ),  # through the fold: both 01:30s
    (
        zoned(case_timestamp(case_utc(2024, 11, 2, 5, 30)), NEW_YORK),
        span_of(days=1),
    ),  # 01:30 EDT: the next day's is the fold's first
    (
        zoned(case_timestamp(case_utc(2011, 12, 28, 10)), APIA),
        span_of(days=1),
    ),  # 2011-12-28 00:00 -10: 12-30 is skipped
    (zoned(case_timestamp(case_utc(2012, 1, 1, 10) - 86400 * 1), APIA), span_of(days=-1)),  # back over the skipped day
    (zoned(case_timestamp(case_utc(2011, 12, 28, 10)), APIA), span.ZERO),
    (zoned(case_timestamp(case_utc(2024, 4, 5, 14, 45)), LORD_HOWE), span_of(days=1)),  # the half-hour fold
    (zoned(case_timestamp(case_utc(2024, 1, 31, 17)), NEW_YORK), span_of(months=1)),
    (zoned(case_timestamp(TS_MAX["second"] - 3600 * 2), UTC), span_of(hours=1)),  # ends at the timestamp's end
    (zoned(case_timestamp(TS_MIN["second"] + 3600 * 2), UTC), span_of(hours=-1)),
]
for _zoned, _period in _ZONED:
    case("zoned_series", _zoned, _period)
    _iterator_state = {"start": _zoned, "prev": {"none": None}, "period": _period, "step": 0}
    case("zoned_series_next", _iterator_state)
    for _index in _NTH_INDICES + [40, -1]:
        case("zoned_series_nth", _iterator_state, _index)


# --- the oracle (oracle.py) ---

_SIGNED_DURATION_RUST = "jiff::SignedDuration::new({secs}, {nanos})"


def _rust_civil_iterator(make):
    """A civil series' state as `(start, period, the iterator at its step)` (`ser_at`)."""

    def rust(state):
        start, period = make(state["start"]), span._rust_span(state["period"])
        return "({}, {}, ser_at({}.series({}), {}))".format(start, period, start, period, state["step"])

    return rust


def _rust_timestamp_iterator(state):
    duration = state["duration"]
    rust_duration = (
        "None" if "none" in duration else "Some({})".format(_SIGNED_DURATION_RUST.format(**duration["some"]))
    )
    timestamp = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()".format(**state["ts"])
    return "({}, tser({}, {}))".format(rust_duration, timestamp, rust_duration)


def _rust_zoned_iterator(state):
    """A zoned series' first state (the cases' only one)."""
    assert "none" in state["prev"] and state["step"] == 0, state
    start, period = _rust_zoned(state["start"]), span._rust_span(state["period"])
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
ORACLE_ARGS = {ITERATORS[TIMESTAMP]: ("TSI", _rust_timestamp_iterator), ITERATORS[ZONED]: ("ZSI", _rust_zoned_iterator)}
for _type, _, _ in CIVIL:
    _value_prefix, _iterator_prefix = _PREFIX[_type]
    ORACLE[_type + "_series"] = "CivSer({%s0}, {SP1}, {%s0}.series({SP1}))" % (_value_prefix, _value_prefix)
    ORACLE[_type + "_series_next"] = "ser_nth({%s0}, 0)" % _iterator_prefix
    ORACLE[_type + "_series_nth"] = "ser_nth({%s0}, {a1})" % _iterator_prefix
    ORACLE_ARGS[ITERATORS[_type]] = (_iterator_prefix, _rust_civil_iterator(_MAKE[_type]))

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
