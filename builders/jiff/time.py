"""Civil times and datetimes (jiff-core civil/time.rs, civil/datetime.rs; jiff civil/time.rs, civil/datetime.rs).

jiff-core's `TimeSecond` and `TimeNanosecond` are their ints (`i32` seconds, `i64` nanoseconds of a civil day). The
builders `TimeWith` and `DateTimeWith` are `time_with_builder` (a `_set` flag next to each of jiff's `Option` fields;
an unset value is 0) and `datetime_with_builder` (a `date_with_builder` and a `time_with_builder`, as jiff's).

`Date::at` and `Time::on` panic in jiff on an invalid time or date (they use `Time::constant`/`Date::constant`):
here they fail with the error of `time_new`/`date_new` instead. jiff-core's `Time::with_subsec_parts` and
`with_subsec_nanosecond` are `time_replace_subsec_*` (the `time_with_*` names are `TimeWith`'s setters)."""

from .civil import (
    DATE,
    DATE_WITH,
    DATE_WITH_SETTERS,
    DATETIME,
    ERA_YEAR,
    ISO_WEEK_DATE,
    TIME,
    WEEKDAY,
    K,
    builder_keep,
    builder_setter,
    date,
    date_with_setters,
    date_with_value,
    jiff_date,
    i64_of,
    rem_euclid,
)
from .spec import Case, NANOS_PER_CIVIL_DAY, SECS_PER_CIVIL_DAY, error, fn, option, struct

# setting `TimeWith::subsec_nanosecond` with one of the subsecond parts
error("time_with_millisecond")
error("time_with_microsecond")
error("time_with_nanosecond")

# jiff-core's `(TimeSecond, i32)` / `(TimeNanosecond, i64)` of `overflowing_add`
TIME_SECOND_OVERFLOW = struct("time_second_overflow", ("second", "i32"), ("days", "i32"))
TIME_NANOSECOND_OVERFLOW = struct("time_nanosecond_overflow", ("nanosecond", "i64"), ("days", "i64"))

TIME_WITH_FIELDS = [
    ("hour", "i8"),
    ("minute", "i8"),
    ("second", "i8"),
    ("millisecond", "i16"),
    ("microsecond", "i16"),
    ("nanosecond", "i16"),
    ("subsec_nanosecond", "i32"),
]
TIME_WITH = struct(
    "time_with_builder", ("original", TIME), *[x for n, ty in TIME_WITH_FIELDS for x in [(n + "_set", "bool"), (n, ty)]]
)
DATETIME_WITH = struct("datetime_with_builder", ("date_with", DATE_WITH), ("time_with", TIME_WITH))

SUBSEC_PARTS = [("millisecond", 1_000_000, 1000), ("microsecond", 1000, 1000), ("nanosecond", 1, 1000)]


def _i64_max(c):
    """`i64::MAX`, built from constants a double holds exactly."""
    k = K(c, "i64")
    return c.add(c.mul(k(2**31), k(2**31)), c.sub(c.mul(k(2**31), k(2**31)), k(1)))


def _time(c, h, m, s, ns):
    return c.new(TIME, hour=h, minute=m, second=s, subsec_nanosecond=ns)


@fn("time_new", [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")], TIME, fallible=True)
def time_new(c):
    names = ["hour", "minute", "second", "subsec_nanosecond"]
    checks = [s for n in names for s in [c.let("x_" + n, i64_of(c, c.p(n))), c.check("x_" + n, n)]]
    return c.seq(*checks, c.ret(_time(c, *[c.p(n) for n in names])))


# (name, hour, minute, second, subsecond nanosecond) of the constant times
TIME_CONSTANTS = [("time_min", 0, 0, 0, 0), ("time_midnight", 0, 0, 0, 0), ("time_max", 23, 59, 59, 999_999_999)]


def _time_constant(name, *parts):
    @fn(name, [], TIME)
    def constant(c):
        return c.ret(_time(c, *[c.k(v, ty) for v, ty in zip(parts, ["i8", "i8", "i8", "i32"])]))


for _c in TIME_CONSTANTS:
    _time_constant(*_c)


def _subsec_part(name, div, mod):
    @fn("time_" + name, [("time", TIME)], "i16")
    def part(c):
        ns = c.get(c.p("time"), "subsec_nanosecond")
        return c.ret(c.wrap(c.rem(c.div(ns, c.k(div, "i32")), c.k(mod, "i32")), "i16"))


for _p in SUBSEC_PARTS:
    _subsec_part(*_p)


def _time_keep(c, **fields):
    """The time parameter `time` with fields replaced (expressions)."""
    return builder_keep(c, TIME, "time", **fields)


@fn(
    "time_replace_subsec_parts",
    [("time", TIME), ("millisecond", "i16"), ("microsecond", "i16"), ("nanosecond", "i16")],
    TIME,
    fallible=True,
)
def time_replace_subsec_parts(c):
    """jiff-core's `Time::with_subsec_parts`."""
    checks = [s for n, _, _ in SUBSEC_PARTS for s in [c.let("x_" + n, i64_of(c, c.p(n))), c.check("x_" + n, n)]]
    total = None
    for n, mul, _ in SUBSEC_PARTS:
        part = c.mul(c.wrap(c.p(n), "i32"), c.k(mul, "i32"))
        total = part if total is None else c.add(total, part)
    return c.seq(*checks, c.ret(_time_keep(c, subsec_nanosecond=total)))


@fn("time_replace_subsec_nanosecond", [("time", TIME), ("subsec_nanosecond", "i32")], TIME, fallible=True)
def time_replace_subsec_nanosecond(c):
    """jiff-core's `Time::with_subsec_nanosecond`."""
    return c.seq(
        c.let("x", i64_of(c, c.p("subsec_nanosecond"))),
        c.check("x", "subsec_nanosecond"),
        c.ret(_time_keep(c, subsec_nanosecond=c.p("subsec_nanosecond"))),
    )


# (unit name, its prim, (field, its multiple in the unit) from the hour down)
CIVIL_DAY_UNITS = [
    ("second", "i32", [("hour", 3600), ("minute", 60), ("second", 1)]),
    ("nanosecond", "i64", [("hour", 3_600_000_000_000), ("minute", 60_000_000_000), ("second", 1_000_000_000)]),
]


def _civil_day_unit(unit, prim, parts):
    """`time_to_<unit>` (jiff-core's `Time::to_<unit>`), `time_<unit>_to_time` (`Time<Unit>::to_time`, of a valid
    value) and `time_from_<unit>` (jiff's `Time::from_<unit>`, checked)."""

    @fn("time_to_" + unit, [("time", TIME)], prim)
    def to_unit(c):
        total = None
        for field, mul in parts:
            part = c.mul(c.wrap(c.get(c.p("time"), field), prim), c.k(mul, prim))
            total = part if total is None else c.add(total, part)
        if unit == "nanosecond":
            total = c.add(total, c.wrap(c.get(c.p("time"), "subsec_nanosecond"), prim))
        return c.ret(total)

    @fn("time_" + unit + "_to_time", [(unit, prim)], TIME)
    def to_time(c):
        k = K(c, prim)
        x = lambda: c.v("x")  # noqa: E731

        def field(i):
            """The field `i` (from the hour): the value modulo the next larger field's multiple, divided by its own."""
            larger = parts[i - 1][1] if i else 86400 * parts[2][1]
            return c.wrap(c.div(c.rem(x(), k(larger)), k(parts[i][1])), "i8")

        subsec = c.k(0, "i32") if unit == "second" else c.wrap(c.rem(x(), k(parts[2][1])), "i32")
        return c.seq(c.let("x", c.p(unit)), c.ret(_time(c, field(0), field(1), field(2), subsec)))

    @fn("time_from_" + unit, [(unit, prim)], TIME, fallible=True, calls=["time_" + unit + "_to_time"])
    def from_unit(c):
        return c.seq(
            c.let("x", i64_of(c, c.p(unit))),
            c.check("x", "civil_day_" + unit),
            c.ret(c.call("time_" + unit + "_to_time", c.p(unit))),
        )

    @fn(
        "time_" + unit + "_overflowing_add",
        [(unit, prim), (unit + "s", prim)],
        "time_" + unit + "_overflow",
        fallible=True,
    )
    def overflowing_add(c):
        """jiff-core's `Time<Unit>::overflowing_add` (`<unit>` a valid value): fails when the sum overflows."""
        per_day = SECS_PER_CIVIL_DAY if unit == "second" else NANOS_PER_CIVIL_DAY
        k = K(c, "i64")
        if unit == "second":
            sum_ = lambda: c.add(i64_of(c, c.p(unit)), i64_of(c, c.p(unit + "s")))  # noqa: E731
            overflows = c.or_(c.lt(sum_(), k(-(2**31))), c.gt(sum_(), k(2**31 - 1)))
        else:
            overflows = c.gt(c.p(unit + "s"), c.sub(_i64_max(c), c.p(unit)))
        return c.seq(
            c.if_(overflows, c.fail_bounds("civil_day_" + unit)),
            c.let("sum", c.add(i64_of(c, c.p(unit)), i64_of(c, c.p(unit + "s")))),
            c.let("rem", c.v("sum")),
            rem_euclid(c, "rem", per_day, "i64"),
            c.let("days", c.div(c.sub(c.v("sum"), c.v("rem")), k(per_day))),
            c.ret(
                c.new(
                    "time_" + unit + "_overflow", **{unit: c.wrap(c.v("rem"), prim), "days": c.wrap(c.v("days"), prim)}
                )
            ),
        )

    @fn(
        "time_wrapping_add_" + unit + "s",
        [("time", TIME), (unit + "s", "i64")],
        TIME,
        calls=["time_to_" + unit, "time_" + unit + "_to_time"],
    )
    def wrapping_add(c):
        """jiff's `Time::wrapping_add` of a `SignedDuration` of whole `<unit>`s: the sum modulo a civil day (the
        amount reduced first, so nothing overflows)."""
        per_day = SECS_PER_CIVIL_DAY if unit == "second" else NANOS_PER_CIVIL_DAY
        k = K(c, "i64")
        end = c.call("time_" + unit + "_to_time", c.wrap(c.v("end"), prim))
        if unit == "second":
            end = builder_keep(c, TIME, "time", **{f: c.get(end, f) for f in ["hour", "minute", "second"]})
        return c.seq(
            c.let("end", c.add(i64_of(c, c.call("time_to_" + unit, c.p("time"))), c.rem(c.p(unit + "s"), k(per_day)))),
            rem_euclid(c, "end", per_day, "i64"),
            c.ret(end),
        )


for _u in CIVIL_DAY_UNITS:
    _civil_day_unit(*_u)


# --- datetimes ---


@fn("datetime_from_parts", [("date", DATE), ("time", TIME)], DATETIME)
def datetime_from_parts(c):
    return c.ret(c.new(DATETIME, date=c.p("date"), time=c.p("time")))


@fn("date_to_datetime", [("date", DATE), ("time", TIME)], DATETIME, calls=["datetime_from_parts"])
def date_to_datetime(c):
    return c.ret(c.call("datetime_from_parts", c.p("date"), c.p("time")))


@fn("time_to_datetime", [("time", TIME), ("date", DATE)], DATETIME, calls=["datetime_from_parts"])
def time_to_datetime(c):
    return c.ret(c.call("datetime_from_parts", c.p("date"), c.p("time")))


DATE_PARAMS = [("year", "i16"), ("month", "i8"), ("day", "i8")]
TIME_PARAMS = [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")]


def _ps(c, params):
    return [c.p(n) for n, _ in params]


@fn("date_at", [("date", DATE)] + TIME_PARAMS, DATETIME, fallible=True, calls=["time_new", "datetime_from_parts"])
def date_at(c):
    return c.ret(c.call("datetime_from_parts", c.p("date"), c.call("time_new", *_ps(c, TIME_PARAMS))))


@fn("time_on", [("time", TIME)] + DATE_PARAMS, DATETIME, fallible=True, calls=["date_new", "datetime_from_parts"])
def time_on(c):
    return c.ret(c.call("datetime_from_parts", c.call("date_new", *_ps(c, DATE_PARAMS)), c.p("time")))


@fn("datetime_new", DATE_PARAMS + TIME_PARAMS, DATETIME, fallible=True, calls=["date_new", "time_new"])
def datetime_new(c):
    return c.seq(
        c.let("date", c.call("date_new", *_ps(c, DATE_PARAMS))),
        c.ret(c.new(DATETIME, date=c.v("date"), time=c.call("time_new", *_ps(c, TIME_PARAMS)))),
    )


# (name, date constant, time constant)
DATETIME_CONSTANTS = [
    ("datetime_min", "date_min", "time_min"),
    ("datetime_max", "date_max", "time_max"),
    ("datetime_zero", "date_zero", "time_min"),
]


def _datetime_constant(name, d, t):
    @fn(name, [], DATETIME, calls=[d, t])
    def constant(c):
        return c.ret(c.new(DATETIME, date=c.call(d), time=c.call(t)))


for _c in DATETIME_CONSTANTS:
    _datetime_constant(*_c)


def _dt(c, part):
    return c.get(c.p("dt"), part)


def _datetime_query(name, part, ret):
    """`datetime_<name>`: the `<part>_<name>` of the datetime's date or time."""

    @fn("datetime_" + name, [("dt", DATETIME)], ret, calls=[part + "_" + name])
    def query(c):
        return c.ret(c.call(part + "_" + name, _dt(c, part)))


for _name, _ret in [
    ("era_year", ERA_YEAR),
    ("weekday", WEEKDAY),
    ("day_of_year", "i16"),
    ("day_of_year_no_leap", option("i16")),
    ("days_in_month", "i8"),
    ("days_in_year", "i16"),
    ("in_leap_year", "bool"),
    ("iso_week_date", ISO_WEEK_DATE),
]:
    _datetime_query(_name, "date", _ret)
for _name, _, _ in SUBSEC_PARTS:
    _datetime_query(_name, "time", "i16")


def _datetime_date_map(name, params, fallible):
    """`datetime_<name>`: the datetime with its date the `date_<name>` of it, its time kept."""

    @fn("datetime_" + name, [("dt", DATETIME)] + params, DATETIME, fallible=fallible, calls=["date_" + name])
    def date_map(c):
        return c.ret(c.new(DATETIME, date=c.call("date_" + name, _dt(c, "date"), *_ps(c, params)), time=_dt(c, "time")))


for _name in ["first_of_month", "last_of_month", "first_of_year", "last_of_year"]:
    _datetime_date_map(_name, [], False)
for _name in ["tomorrow", "yesterday"]:
    _datetime_date_map(_name, [], True)
_datetime_date_map("nth_weekday_of_month", [("nth", "i8"), ("weekday", WEEKDAY)], True)
_datetime_date_map("nth_weekday", [("nth", "i32"), ("weekday", WEEKDAY)], True)


def _datetime_day_bound(name, t):
    @fn("datetime_" + name, [("dt", DATETIME)], DATETIME, calls=[t])
    def day_bound(c):
        return c.ret(c.new(DATETIME, date=_dt(c, "date"), time=c.call(t)))


_datetime_day_bound("start_of_day", "time_min")
_datetime_day_bound("end_of_day", "time_max")


@fn(
    "datetime_checked_add_seconds",
    [("dt", DATETIME), ("seconds", "i32")],
    DATETIME,
    fallible=True,
    calls=["time_to_second", "time_second_overflowing_add", "date_checked_add_days", "time_second_to_time"],
)
def datetime_checked_add_seconds(c):
    """jiff-core's `DateTime::checked_add_seconds`."""
    sum_ = c.call("time_second_overflowing_add", c.call("time_to_second", _dt(c, "time")), c.p("seconds"))
    t = lambda f: c.get(c.v("t"), f)  # noqa: E731
    return c.seq(
        c.let("sum", sum_),
        c.let("date", c.call("date_checked_add_days", _dt(c, "date"), c.get(c.v("sum"), "days"))),
        c.let("t", c.call("time_second_to_time", c.get(c.v("sum"), "second"))),
        c.let("time", _time(c, t("hour"), t("minute"), t("second"), c.get(_dt(c, "time"), "subsec_nanosecond"))),
        c.ret(c.new(DATETIME, date=c.v("date"), time=c.v("time"))),
    )


# --- TimeWith (jiff's `Time::with()`) and DateTimeWith (`DateTime::with()`) ---


def _time_with_builder(c, original):
    unset = {n: c.k(0, ty) for n, ty in TIME_WITH_FIELDS}
    unset.update({n + "_set": c.k(False, "bool") for n, _ in TIME_WITH_FIELDS})
    return c.new(TIME_WITH, original=original, **unset)


@fn("time_with", [("time", TIME)], TIME_WITH)
def time_with(c):
    return c.ret(_time_with_builder(c, c.p("time")))


for _n, _ty in TIME_WITH_FIELDS:
    builder_setter(
        "time_with_" + _n,
        TIME_WITH,
        [(_n, _ty)],
        {_n + "_set": lambda c: c.k(True, "bool"), _n: lambda c, n=_n: c.p(n)},
    )


@fn(
    "time_with_build",
    [("builder", TIME_WITH)],
    TIME,
    fallible=True,
    calls=["time_new", "time_replace_subsec_parts"] + ["time_" + n for n, _, _ in SUBSEC_PARTS],
)
def time_with_build(c):
    w = lambda f: c.get(c.p("builder"), f)  # noqa: E731

    def value(n, original):
        return c.let(n, c.if_(w(n + "_set"), w(n), original))

    hms = ["hour", "minute", "second"]
    values = [value(n, c.get(w("original"), n)) for n in hms]
    values += [value(n, c.call("time_" + n, w("original"))) for n, _, _ in SUBSEC_PARTS]
    illegal = [c.if_(w(n + "_set"), c.fail("time_with_" + n)) for n, _, _ in SUBSEC_PARTS]
    whole = c.call("time_new", *[c.v(n) for n in hms], c.k(0, "i32"))
    return c.seq(
        *values,
        c.if_(
            w("subsec_nanosecond_set"),
            c.seq(*illegal, c.ret(c.call("time_new", *[c.v(n) for n in hms], w("subsec_nanosecond")))),
        ),
        c.ret(c.call("time_replace_subsec_parts", whole, *[c.v(n) for n, _, _ in SUBSEC_PARTS])),
    )


@fn("datetime_with", [("dt", DATETIME)], DATETIME_WITH, calls=["date_with", "time_with"])
def datetime_with(c):
    return c.ret(
        c.new(
            DATETIME_WITH, date_with=c.call("date_with", _dt(c, "date")), time_with=c.call("time_with", _dt(c, "time"))
        )
    )


def _datetime_with_part(name, part, callee, params, keep):
    """`datetime_with_<name>`: the builder with its `<part>_with` the `callee` of (the part when `keep`, then) the
    parameters."""

    def made(c):
        args = ([c.get(c.p("builder"), part + "_with")] if keep else []) + _ps(c, params)
        return c.call(callee, *args)

    builder_setter("datetime_with_" + name, DATETIME_WITH, params, {part + "_with": made}, calls=[callee])


_datetime_with_part("date", "date", "date_with", [("date", DATE)], False)
_datetime_with_part("time", "time", "time_with", [("time", TIME)], False)
for _name, _params, _ in DATE_WITH_SETTERS:
    _datetime_with_part(_name, "date", "date_with_" + _name, _params, True)
for _n, _ty in TIME_WITH_FIELDS:
    _datetime_with_part(_n, "time", "time_with_" + _n, [(_n, _ty)], True)


@fn(
    "datetime_with_build",
    [("builder", DATETIME_WITH)],
    DATETIME,
    fallible=True,
    calls=["date_with_build", "time_with_build"],
)
def datetime_with_build(c):
    w = lambda f: c.get(c.p("builder"), f)  # noqa: E731
    return c.seq(
        c.let("date", c.call("date_with_build", w("date_with"))),
        c.ret(c.new(DATETIME, date=c.v("date"), time=c.call("time_with_build", w("time_with")))),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def time(h, m, s, ns):
    return {"hour": h, "minute": m, "second": s, "subsec_nanosecond": ns}


def dt(d, t):
    return {"date": d, "time": t}


def time_with_value(original, **set_):
    out = {"original": original}
    for n, _ in TIME_WITH_FIELDS:
        out.update({n + "_set": n in set_, n: set_.get(n, 0)})
    return out


NPD = NANOS_PER_CIVIL_DAY
TIMES = [time(0, 0, 0, 0), time(23, 59, 59, 999_999_999), time(12, 30, 45, 123_456_789), time(1, 2, 3, 4)]
for args in [(0, 0, 0, 0), (23, 59, 59, 999_999_999), (24, 0, 0, 0), (-1, 0, 0, 0), (0, 60, 0, 0), (0, -1, 0, 0)]:
    case("time_new", *args)
for args in [(0, 0, 60, 0), (0, 0, -1, 0), (0, 0, 0, 1_000_000_000), (0, 0, 0, -1), (12, 30, 45, 123_456_789)]:
    case("time_new", *args)
for name, *_ in TIME_CONSTANTS + DATETIME_CONSTANTS:
    case(name)
for t in TIMES:
    for f in ["time_millisecond", "time_microsecond", "time_nanosecond", "time_to_second", "time_to_nanosecond"]:
        case(f, t)
    case("time_with", t)
for s in [0, 86399, 86400, -1, 3661, 45296]:
    case("time_from_second", s)
    if 0 <= s < 86400:
        case("time_second_to_time", s)
for ns in [0, NPD - 1, NPD, -1, 3_661_000_000_001, 45_296_123_456_789]:
    case("time_from_nanosecond", ns)
    if 0 <= ns < NPD:
        case("time_nanosecond_to_time", ns)
for s, n in [
    (0, 0),
    (86399, 1),
    (0, -1),
    (0, 2**31 - 1),
    (1, 2**31 - 1),
    (0, -(2**31)),
    (86399, -(2**31)),
    (45296, 259205),
]:
    case("time_second_overflowing_add", s, n)
case("time_second_overflowing_add", 45296, -259205)
for ns, n in [(0, 0), (NPD - 1, 1), (0, -1), (5, 2**53), (5, -(2**53)), (45_296_123_456_789, -5 * NPD - 7)]:
    case("time_nanosecond_overflowing_add", ns, n)
for t in TIMES[:3]:
    for n in [0, 1, -1, NPD, -NPD, 2**53, -(2**53), 123_456_789_012]:
        case("time_wrapping_add_nanoseconds", t, n)
    for n in [0, 1, -1, 86400, -86401, 2**53, -(2**53)]:
        case("time_wrapping_add_seconds", t, n)
for parts in [(1, 2, 3), (999, 999, 999), (1000, 0, 0), (0, 1000, 0), (0, 0, 1000), (-1, 0, 0)]:
    case("time_replace_subsec_parts", TIMES[2], *parts)
for ns in [0, 999_999_999, 1_000_000_000, -1]:
    case("time_replace_subsec_nanosecond", TIMES[2], ns)

D = date(2024, 2, 29)
for t in TIMES[1:3]:
    case("time_to_datetime", t, D)
    case("date_to_datetime", D, t)
    case("datetime_from_parts", D, t)
for args in [(2024, 2, 29), (2023, 2, 29), (10000, 1, 1)]:
    case("time_on", TIMES[2], *args)
for args in [(1, 2, 3, 4), (24, 0, 0, 0), (0, 0, 0, 1_000_000_000)]:
    case("date_at", D, *args)
for args in [
    (2024, 2, 29, 1, 2, 3, 4),
    (2023, 2, 29, 1, 2, 3, 4),
    (2024, 2, 29, 24, 0, 0, 0),
    (2023, 2, 29, 24, 0, 0, 0),
]:
    case("datetime_new", *args)

DTS = [
    dt(D, TIMES[2]),
    dt(date(9999, 12, 31), TIMES[1]),
    dt(date(-9999, 1, 1), TIMES[0]),
    dt(date(2023, 12, 31), TIMES[3]),
]
DATETIME_UNARY = [
    "era_year",
    "weekday",
    "day_of_year",
    "day_of_year_no_leap",
    "days_in_month",
    "days_in_year",
    "in_leap_year",
    "iso_week_date",
]
DATETIME_UNARY += [n for n, _, _ in SUBSEC_PARTS]
DATETIME_UNARY += ["first_of_month", "last_of_month", "first_of_year", "last_of_year", "tomorrow", "yesterday"]
DATETIME_UNARY += ["start_of_day", "end_of_day", "with"]
for d in DTS:
    for name in DATETIME_UNARY:
        case("datetime_" + name, d)
    for nth, w in [(1, "monday"), (5, "friday"), (-1, "sunday"), (0, "monday")]:
        case("datetime_nth_weekday_of_month", d, nth, w)
    for nth, w in [(1, "friday"), (-1, "monday"), (2, "friday")]:
        case("datetime_nth_weekday", d, nth, w)
    for n in [0, 1, -1, 86400, -86400, 2**31 - 1, -(2**31), 3600]:
        case("datetime_checked_add_seconds", d, n)

TW_BASE = time_with_value(TIMES[2])
for n, _ in TIME_WITH_FIELDS:
    case("time_with_" + n, TW_BASE, 7)
for set_ in [
    {},
    {"hour": 5},
    {"hour": 24},
    {"minute": 60},
    {"second": 61},
    {"millisecond": 5},
    {"millisecond": 1000},
    {"microsecond": 7, "nanosecond": 9},
    {"subsec_nanosecond": 5},
    {"subsec_nanosecond": 5, "millisecond": 1},
    {"subsec_nanosecond": 5, "microsecond": 1},
    {"subsec_nanosecond": 5, "nanosecond": 1},
    {"subsec_nanosecond": 1_000_000_000},
    {"hour": 24, "subsec_nanosecond": 5, "millisecond": 1},
]:
    case("time_with_build", time_with_value(TIMES[2], **set_))


def datetime_with_value(d, t, date_set=None, time_set=None):
    return {"date_with": date_with_value(d, **(date_set or {})), "time_with": time_with_value(t, **(time_set or {}))}


DTW_BASE = datetime_with_value(D, TIMES[2])
case("datetime_with_date", DTW_BASE, date(2023, 1, 1))
case("datetime_with_date", datetime_with_value(D, TIMES[2], {"year": 5}), date(2023, 1, 1))
case("datetime_with_time", datetime_with_value(D, TIMES[2], None, {"hour": 5}), TIMES[3])
for name, params, _ in DATE_WITH_SETTERS:
    case("datetime_with_" + name, DTW_BASE, *[{"era": "bce"}.get(n, 7) for n, _ in params])
for n, _ in TIME_WITH_FIELDS:
    case("datetime_with_" + n, DTW_BASE, 7)
for date_set, time_set in [
    (None, None),
    ({"year": 2023}, None),
    ({"year": 2023, "day_of_year": 366}, None),
    (None, {"hour": 24}),
    ({"month": 13}, {"hour": 24}),
    ({"era_year": (5, "bce"), "day_of_year_no_leap": 60}, {"millisecond": 1, "nanosecond": 2}),
]:
    case("datetime_with_build", datetime_with_value(D, TIMES[2], date_set, time_set))


# --- the oracle (oracle.py) ---


def _jiff_time(a):
    return "jiff::civil::Time::new({a[hour]}, {a[minute]}, {a[second]}, {a[subsec_nanosecond]}).unwrap()".format(a=a)


def _jiff_datetime(a):
    return "jiff::civil::DateTime::from_parts({}, {})".format(jiff_date(a["date"]), _jiff_time(a["time"]))


def _time_with_setters(w):
    return "".join(".{}({})".format(n, w[n]) for n, _ in TIME_WITH_FIELDS if w[n + "_set"])


def _jiff_datetime_with(w):
    parts = jiff_date(w["date_with"]["original"]), _jiff_time(w["time_with"]["original"])
    setters = date_with_setters(w["date_with"]) + _time_with_setters(w["time_with"])
    return "jiff::civil::DateTime::from_parts({}, {}).with()".format(*parts) + setters


ORACLE = {
    "time_new": "jiff::civil::Time::new({a0}, {a1}, {a2}, {a3})",
    "time_min": "jiff::civil::Time::MIN",
    "time_midnight": "jiff::civil::Time::midnight()",
    "time_max": "jiff::civil::Time::MAX",
    "time_replace_subsec_parts": "jt({T0}).with_subsec_parts({a1}, {a2}, {a3})",
    "time_replace_subsec_nanosecond": "jt({T0}).with_subsec_nanosecond({a1})",
    "time_to_second": "jt({T0}).to_second().second()",
    "time_to_nanosecond": "jt({T0}).to_nanosecond().nanosecond()",
    "time_second_to_time": "jiff_core::civil::TimeSecond::new({a0}).unwrap().to_time()",
    "time_nanosecond_to_time": "jiff_core::civil::TimeNanosecond::new({a0}).unwrap().to_time()",
    "time_from_second": "jiff_core::civil::TimeSecond::new({a0}).map(|s| s.to_time())",
    "time_from_nanosecond": "jiff_core::civil::TimeNanosecond::new({a0}).map(|s| s.to_time())",
    "time_second_overflowing_add": "jiff_core::civil::TimeSecond::new({a0}).unwrap().overflowing_add({a1})"
    '.map(|(s, d)| Overflow("second", s.second() as i64, d as i64))',
    "time_nanosecond_overflowing_add": "jiff_core::civil::TimeNanosecond::new({a0}).unwrap().overflowing_add({a1})"
    '.map(|(s, d)| Overflow("nanosecond", s.nanosecond(), d))',
    "time_wrapping_add_nanoseconds": "{T0}.wrapping_add(jiff::SignedDuration::from_nanos({a1}))",
    "time_wrapping_add_seconds": "{T0}.wrapping_add(jiff::SignedDuration::from_secs({a1}))",
    "datetime_from_parts": "jiff::civil::DateTime::from_parts({D0}, {T1})",
    "date_to_datetime": "{D0}.to_datetime({T1})",
    "time_to_datetime": "{T0}.to_datetime({D1})",
    "date_at": "jiff::civil::Time::new({a1}, {a2}, {a3}, {a4}).map(|_| {D0}.at({a1}, {a2}, {a3}, {a4}))",
    "time_on": "jiff::civil::Date::new({a1}, {a2}, {a3}).map(|_| {T0}.on({a1}, {a2}, {a3}))",
    "datetime_new": "jiff::civil::DateTime::new({a0}, {a1}, {a2}, {a3}, {a4}, {a5}, {a6})",
    "datetime_min": "jiff::civil::DateTime::MIN",
    "datetime_max": "jiff::civil::DateTime::MAX",
    "datetime_zero": "jiff::civil::DateTime::ZERO",
    "datetime_nth_weekday_of_month": "{DT0}.nth_weekday_of_month({a1}, jiff::civil::Weekday::{W2})",
    "datetime_nth_weekday": "{DT0}.nth_weekday({a1}, jiff::civil::Weekday::{W2})",
    "datetime_checked_add_seconds": "jdt({DT0}).checked_add_seconds({a1})",
    "time_with": "{T0}.with()",
    "time_with_build": "{TW0}.build()",
    "datetime_with_date": "{DTW0}.date({D1})",
    "datetime_with_time": "{DTW0}.time({T1})",
    "datetime_with_era_year": "{DTW0}.era_year({a1}, jiff::civil::Era::{E2})",
    "datetime_with_build": "{DTW0}.build()",
}
for _name in [n for n, _, _ in SUBSEC_PARTS]:
    ORACLE["time_" + _name] = "{T0}." + _name + "()"
for _name in DATETIME_UNARY:
    ORACLE["datetime_" + _name] = "{DT0}." + _name + "()"
for _n, _ in TIME_WITH_FIELDS:
    ORACLE["time_with_" + _n] = "{TW0}." + _n + "({a1})"
for _n in [n for n, _, _ in DATE_WITH_SETTERS if n != "era_year"] + [n for n, _ in TIME_WITH_FIELDS]:
    ORACLE["datetime_with_" + _n] = "{DTW0}." + _n + "({a1})"

ORACLE_ARGS = {
    "time": ("T", _jiff_time),
    "datetime": ("DT", _jiff_datetime),
    "time_with_builder": ("TW", lambda w: _jiff_time(w["original"]) + ".with()" + _time_with_setters(w)),
    "datetime_with_builder": ("DTW", _jiff_datetime_with),
}

ORACLE_ENUM_ARGS = {}

# `jt`/`jdt`: a jiff time/datetime as jiff-core's; `Overflow`: an `overflowing_add` result (the overflow structs);
# `time_with_json`: a `TimeWith`'s `Debug` text as a `time_with_builder`.
ORACLE_OUT = """
fn jt(t: jiff::civil::Time) -> jiff_core::civil::Time {
    jiff_core::civil::Time::new(t.hour(), t.minute(), t.second(), t.subsec_nanosecond()).unwrap()
}

fn jdt(dt: jiff::civil::DateTime) -> jiff_core::civil::DateTime {
    jiff_core::civil::DateTime::from_parts(jd(dt.date()), jt(dt.time()))
}

struct Overflow(&'static str, i64, i64);

impl Out for Overflow {
    fn out(&self) -> String {
        format!("{{\\"{}\\":{},\\"days\\":{}}}", self.0, self.1, self.2)
    }
}

fn time_json(h: i8, m: i8, s: i8, ns: i32) -> String {
    format!("{{\\"hour\\":{},\\"minute\\":{},\\"second\\":{},\\"subsec_nanosecond\\":{}}}", h, m, s, ns)
}

fn time_with_json(s: &str) -> String {
    let original: jiff::civil::Time = dbg_field(s, "original").parse().unwrap();
    let mut out = format!("{{\\"original\\":{}", original.out());
    for name in ["hour", "minute", "second", "millisecond", "microsecond", "nanosecond", "subsec_nanosecond"] {
        let (set, value) = match dbg_some(dbg_field(s, name)) {
            None => (false, "0"),
            Some(n) => (true, n),
        };
        out += &format!(",\\"{0}_set\\":{1},\\"{0}\\":{2}", name, set, value);
    }
    out + "}"
}

impl Out for jiff::civil::Time {
    fn out(&self) -> String {
        time_json(self.hour(), self.minute(), self.second(), self.subsec_nanosecond())
    }
}

impl Out for jiff_core::civil::Time {
    fn out(&self) -> String {
        time_json(self.hour(), self.minute(), self.second(), self.subsec_nanosecond())
    }
}

impl Out for jiff::civil::DateTime {
    fn out(&self) -> String {
        format!("{{\\"date\\":{},\\"time\\":{}}}", self.date().out(), self.time().out())
    }
}

impl Out for jiff_core::civil::DateTime {
    fn out(&self) -> String {
        format!("{{\\"date\\":{},\\"time\\":{}}}", self.date().out(), self.time().out())
    }
}

impl Out for jiff::civil::TimeWith {
    fn out(&self) -> String {
        time_with_json(&format!("{:?}", self))
    }
}

impl Out for jiff::civil::DateTimeWith {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        format!(
            "{{\\"date_with\\":{},\\"time_with\\":{}}}",
            date_with_json(dbg_field(&s, "date_with")),
            time_with_json(dbg_field(&s, "time_with"))
        )
    }
}
"""
