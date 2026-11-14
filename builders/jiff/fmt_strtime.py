"""The strftime format (jiff fmt/strtime/{mod,printer}.rs): `BrokenDownTime`, its conversions, `Config`, and the
printer (`BrokenDownTime::format`, `format_with_config`, the module's `format` and the types' `strftime`).

`broken_down_time` is jiff's `BrokenDownTime`, every field an option: `broken_down_time_default`, the conversions
`broken_down_time_from_{date,time,datetime,iso_week_date,timestamp,zoned}` (jiff's `From` impls), an accessor and a
setter per field (`broken_down_time_<field>`, `broken_down_time_set_<field>`, returning the changed value; a setter
checking its value's range is fallible), and `to_date`, `to_time`, `to_datetime`, `to_timestamp` (the printer falls
back on them: `%d` of a broken down time without a day is its date's). The field `tz` (jiff's private time zone,
set by `from_zoned` alone, read by `%Z`) has no accessor, as in jiff. `meridiem` is jiff's `Meridiem`.

`strtime_config` is jiff's `Config`: its `Custom` is the enum `strtime_custom` of jiff's two implementations
(`DefaultCustom`, `PosixCustom`; a user's own `Custom` is code, which a value can't carry), its `lenient` option a
bool. `strtime_config_new`, `strtime_config_custom`, `strtime_config_lenient`.

The printers are fallible printers (their public form returns the printed string in `r_text`):
`broken_down_time_format` (also `to_string`), `broken_down_time_format_with_config` (also `to_string_with_config`),
`strtime_format` (the module's `format` of a broken down time: a caller converts with `from_*`), and the types'
`strftime` (`date_strftime`, `time_strftime`, `datetime_strftime`, `timestamp_strftime`, `zoned_strftime`), which
format leniently, as jiff's `Display` does (it returns `fmt::Result`: an error is possible in its signature alone).

Errors: jiff's `FailedStrftime` context wraps every format error: the function names it. A format string's errors
are a variant each (`strftime_<kind>`, found by `strtime_extension_parse` before anything is written); a directive
lacking what it formats fails `strftime_directive_failure` (jiff's `DirectiveFailure` context: the directive byte
jiff names, which is `H` for `%I` and `b` for `%h`, the colons and the cause, `strftime_requirement`), inside `%c`,
`%x`, `%X` or `%r` `strftime_custom_failure` (that custom directive and the failure: jiff's chain `%c failed:
strftime formatting failed: %Y failed: ...`). The conversions' errors are `strtime_<kind>`; their
contexts (`InvalidDate`, `InvalidISOWeekDate`, `RequiredDateForDateTime`, `RequiredTimeForDateTime`,
`RequiredDateTimeForTimestamp`, `RangeTimestamp`) return the error they wrap (its variant tells them apart).

Not produced, as jiff can't on these paths: `DirectiveFailureDot` (`%.f` never fails) and a write's failure (a sink
takes every byte). Format strings are the target's strings, valid UTF-8 on dynamic and js: `strftime_invalid_utf8`
and the lenient replacement character are reachable on wat and llvm alone (no case: a case's text is a JSON
string)."""

from . import spec
from .civil import DATE, DATETIME, ISO_WEEK_DATE, TIME, WEEKDAY, WEEKDAYS
from .fmt_rfc2822 import _between, _byte_of
from .offset import OFFSET
from .round import call_result
from .spec import I64_MAX, UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, enum, error, fn, option, option_inner
from .spec import struct
from .text import SINK, TEXT, byte, done, k64, push
from .timestamp import TS
from .tz import TIME_ZONE, UTC, _ts, _utc, fixed
from .tz import _json as _tz_json
from .zoned import EST, LORD_HOWE, NY, ZONED, _rust_reg_tz, zoned

O_I8, O_I16, O_I32 = option("i8"), option("i16"), option("i32")
O_OFFSET, O_WEEKDAY, O_TS, O_TZ, O_TEXT, O_DATE = (
    option(OFFSET),
    option(WEEKDAY),
    option(TS),
    option(TIME_ZONE),
    option(TEXT),
    option(DATE),
)
MERIDIEM = enum("meridiem", "am", "pm")
O_MERIDIEM = option(MERIDIEM)
CUSTOM = enum("strtime_custom", "default", "posix")
CONFIG = struct("strtime_config", ("custom", CUSTOM), ("lenient", "bool"))

# (field, type, jiff's accessor name, the bound its setter checks, or None)
FIELDS = [
    ("year", O_I16, "year", "year"),
    ("month", O_I8, "month", "month"),
    ("day", O_I8, "day", "day"),
    ("day_of_year", O_I16, "day_of_year", "day_of_year"),
    ("iso_week_year", O_I16, "iso_week_year", "iso_year"),
    ("iso_week", O_I8, "iso_week", "iso_week"),
    ("week_sun", O_I8, "sunday_based_week", "week_num"),
    ("week_mon", O_I8, "monday_based_week", "week_num"),
    ("hour", O_I8, "hour", "hour"),
    ("minute", O_I8, "minute", "minute"),
    ("second", O_I8, "second", "second"),
    ("subsec", O_I32, "subsec_nanosecond", "subsec_nanosecond"),
    ("offset", O_OFFSET, "offset", None),
    ("weekday", O_WEEKDAY, "weekday", None),
    ("meridiem", O_MERIDIEM, "meridiem", None),
    ("timestamp", O_TS, "timestamp", None),
    ("tz", O_TZ, None, None),
    ("iana", O_TEXT, "iana_time_zone", None),
]
BDT = struct("broken_down_time", *[(n, ty) for n, ty, _, _ in FIELDS])
FIELD_TYPE = {n: ty for n, ty, _, _ in FIELDS}

# the format string's extension of a directive (jiff's `Extension`), the directive and the position after it (after
# the `f` of `%.f`, whose width is the one after the dot)
FLAG = enum("strtime_flag", "pad_space", "pad_zero", "no_pad", "uppercase", "swapcase")
O_FLAG = option(FLAG)
EXT = struct(
    "strtime_extension", ("flag", O_FLAG), ("width", O_I16), ("colons", "i8"), ("directive", "i32"), ("pos", "i64")
)
# an integer directive's value and its default padding (jiff's `ItemInteger`), a string directive's text and its
# default case (`ItemString`; `CASE_*`)
INT_ITEM = struct("strtime_item_int", ("number", "i64"), ("pad_byte", "i32"), ("pad_width", "i8"))
STR_ITEM = struct("strtime_item_str", ("case", "i8"), ("text", TEXT))
CASE_AS_IS, CASE_UPPER, CASE_LOWER = 0, 1, 2

# --- errors (jiff's error/fmt/strtime.rs `Error` and `FormatError`) ---

REQUIREMENT = enum(
    "strftime_requirement",
    "requires_date",
    "requires_instant",
    "requires_offset",
    "requires_time",
    "requires_time_zone",
    "requires_time_zone_or_offset",
    "zero_precision_float",
    "zero_precision_nano",
)
FAILURE = struct("strftime_failure", ("directive", "i32"), ("colons", "i8"), ("requirement", REQUIREMENT))
CUSTOM_FAILURE = struct("strftime_custom_failure", ("custom", "i32"), ("failure", FAILURE))
WEEKDAY_MISMATCH = struct("strtime_weekday_mismatch", ("parsed", WEEKDAY), ("got", WEEKDAY))

error("strftime_colon_count", "i32")
error("strftime_directive_failure", FAILURE)
error("strftime_custom_failure", CUSTOM_FAILURE)
error("strftime_expected_directive_after_colons")
error("strftime_expected_directive_after_flag", "i32")
error("strftime_expected_directive_after_width")
# the width's digits overflow an i64 (jiff's `FailedWidth` of `ParseIntError::TooBig`, its only cause on digits)
error("strftime_failed_width")
error("strftime_range_width")
error("strftime_unexpected_end_after_dot")
error("strftime_unexpected_end_after_percent")
error("strftime_unknown_directive", "i32")
error("strftime_unknown_directive_after_dot", "i32")
error("strftime_invalid_utf8")
error("strtime_invalid_weekday_monday", WEEKDAY)
error("strtime_invalid_weekday_sunday", WEEKDAY)
error("strtime_mismatch_weekday", WEEKDAY_MISMATCH)
error("strtime_missing_time_hour_for_fractional")
error("strtime_missing_time_hour_for_minute")
error("strtime_missing_time_hour_for_second")
error("strtime_missing_time_minute_for_fractional")
error("strtime_missing_time_minute_for_second")
error("strtime_missing_time_second_for_fractional")
error("strtime_required_offset_for_timestamp")
error("strtime_required_some_day_for_date")
error("strtime_required_year_for_date")

WEEKDAY_FULL = {w: w.capitalize() for w in WEEKDAYS}
MONTH_FULL = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
# the conversion specifiers (the custom ones are the loops', the others `strtime_directive`'s)
INT_DIRECTIVES = "CdeGgHIjklMmqSsUuVWwYy"
STR_DIRECTIVES = "%ntAaBbhPp"
CUSTOM_DIRECTIVES = "cxXr"
OTHER_DIRECTIVES = "DFRTQzZfN"
DIRECTIVES = INT_DIRECTIVES + STR_DIRECTIVES + CUSTOM_DIRECTIVES + OTHER_DIRECTIVES
# the formats of jiff's `Custom` implementations: {custom: {directive: (format, format with the `^` flag)}}
CUSTOM_FORMATS = {
    "default": {
        "c": ("%Y M%m %-d, %a %H:%M:%S", "%Y M%m %-d, %^a %H:%M:%S"),
        "x": ("%Y M%m %-d", "%Y M%m %-d"),
        "X": ("%H:%M:%S", "%H:%M:%S"),
        "r": ("%-I:%M:%S %p", "%-I:%M:%S %^p"),
    },
    "posix": {
        "c": ("%a %b %e %H:%M:%S %Y", "%^a %^b %e %H:%M:%S %Y"),
        "x": ("%m/%d/%y", "%m/%d/%y"),
        "X": ("%H:%M:%S", "%H:%M:%S"),
        "r": ("%I:%M:%S %p", "%I:%M:%S %^p"),
    },
}
# buffer.rs `MAX_INTEGER_LEN`: an integer's padding is clamped to it
PAD_MAX = 20
# the most digits of a fraction (`MAX_PRECISION`)
PRECISION_MAX = 9


def k8(c, n):
    return c.k(n, "i8")


def k16(c, n):
    return c.k(n, "i16")


def k32(c, n):
    return c.k(n, "i32")


def _no(c):
    return c.k(False, "bool")


def _yes(c):
    return c.k(True, "bool")


def _tm(c, field):
    return c.get(c.p("tm"), field)


def _new_bdt(c, **fields):
    """A `broken_down_time` with the fields given (expressions, the options' values) and the others none."""
    out = {}
    for name, ty, _, _ in FIELDS:
        out[name] = c.some(ty, fields[name]) if name in fields else c.none(ty)
    return c.new(BDT, **out)


def _keep(c, **fields):
    """The parameter `tm` with the fields given (option expressions) replaced."""
    return c.new(BDT, **{n: fields[n] if n in fields else _tm(c, n) for n, _, _, _ in FIELDS})


def _adjust(c, meridiem, hour):
    """`Meridiem::adjust_hour`: the hour `hour()` (an i8 thunk) on the meridiem `meridiem` (an expression)."""
    twelve = lambda: c.rem(hour(), k8(c, 12))  # noqa: E731
    return c.match(meridiem, [("am", twelve()), ("pm", c.add(twelve(), k8(c, 12)))])


# --- BrokenDownTime: construction, accessors, setters ---


@fn("broken_down_time_default", [], BDT)
def broken_down_time_default(c):
    """`BrokenDownTime::default()`: every field absent."""
    return c.ret(_new_bdt(c))


@fn("meridiem_from_time", [("time", TIME)], MERIDIEM)
def meridiem_from_time(c):
    """`Meridiem::from(Time)`: AM before noon."""
    return c.ret(c.if_(c.lt(c.get(c.p("time"), "hour"), k8(c, 12)), c.enum(MERIDIEM, "am"), c.enum(MERIDIEM, "pm")))


def _time_fields(c, time):
    """The fields of `From<Time>` from the time `time()` (a thunk)."""
    return {
        "hour": c.get(time(), "hour"),
        "minute": c.get(time(), "minute"),
        "second": c.get(time(), "second"),
        "subsec": c.get(time(), "subsec_nanosecond"),
        "meridiem": c.call("meridiem_from_time", time()),
    }


def _date_fields(c, date):
    return {"year": c.get(date(), "year"), "month": c.get(date(), "month"), "day": c.get(date(), "day")}


def _datetime_fields(c, datetime):
    return {
        **_date_fields(c, lambda: c.get(datetime(), "date")),
        **_time_fields(c, lambda: c.get(datetime(), "time")),
    }


@fn("broken_down_time_from_date", [("date", DATE)], BDT)
def broken_down_time_from_date(c):
    return c.ret(_new_bdt(c, **_date_fields(c, lambda: c.p("date"))))


@fn("broken_down_time_from_time", [("time", TIME)], BDT, calls=["meridiem_from_time"])
def broken_down_time_from_time(c):
    return c.ret(_new_bdt(c, **_time_fields(c, lambda: c.p("time"))))


@fn("broken_down_time_from_datetime", [("datetime", DATETIME)], BDT, calls=["meridiem_from_time"])
def broken_down_time_from_datetime(c):
    return c.ret(_new_bdt(c, **_datetime_fields(c, lambda: c.p("datetime"))))


@fn("broken_down_time_from_iso_week_date", [("iso", ISO_WEEK_DATE)], BDT)
def broken_down_time_from_iso_week_date(c):
    i = lambda f: c.get(c.p("iso"), f)  # noqa: E731
    return c.ret(_new_bdt(c, iso_week_year=i("year"), iso_week=i("week"), weekday=i("weekday")))


@fn(
    "broken_down_time_from_timestamp",
    [("timestamp", TS)],
    BDT,
    calls=["meridiem_from_time", "offset_to_datetime", "offset_utc"],
)
def broken_down_time_from_timestamp(c):
    """`From<Timestamp>`: the civil datetime in UTC, the UTC offset and the timestamp."""
    fields = _datetime_fields(c, lambda: c.v("dt"))
    return c.seq(
        c.let("dt", c.call("offset_to_datetime", c.call("offset_utc"), c.p("timestamp"))),
        c.ret(_new_bdt(c, **fields, offset=c.call("offset_utc"), timestamp=c.p("timestamp"))),
    )


@fn("broken_down_time_from_zoned", [("zoned", ZONED)], BDT, calls=["meridiem_from_time", "time_zone_iana_name"])
def broken_down_time_from_zoned(c):
    """`From<&Zoned>`: the civil datetime, the offset, the timestamp, the time zone and its IANA name (if any)."""
    z = lambda f: c.get(c.p("zoned"), f)  # noqa: E731
    fields = _datetime_fields(c, lambda: z("datetime"))
    fields = {n: c.some(FIELD_TYPE[n], v) for n, v in fields.items()}
    for name in ["offset", "timestamp"]:
        fields[name] = c.some(FIELD_TYPE[name], z(name))
    fields["tz"] = c.some(O_TZ, z("time_zone"))
    fields["iana"] = c.call("time_zone_iana_name", z("time_zone"))
    return c.ret(c.new(BDT, **{n: fields[n] if n in fields else c.none(ty) for n, ty, _, _ in FIELDS}))


def _accessor(field, ty, name):
    @fn("broken_down_time_" + name, [("tm", BDT)], ty)
    def gen(c):
        return c.ret(_tm(c, field))


def _setter(field, ty, name, bound):
    """`set_<name>`: the field replaced by the option parameter `value` (checked within `bound`, if any: fallible);
    the hour on a set meridiem (and a meridiem's hour) as jiff's `adjust_hour` makes it."""

    @fn("broken_down_time_set_" + name, [("tm", BDT), ("value", ty)], BDT, fallible=bound is not None)
    def gen(c):
        stmts = []
        if bound is not None:
            check = c.seq(c.let("n", c.wrap(c.v("x"), "i64")), c.check("n", bound))
            stmts.append(c.match(c.p("value"), [("some", check), ("none", c.seq())], bind="x"))
        value = c.p("value")
        if field == "hour":
            on = lambda m: c.match(  # noqa: E731
                c.p("value"),
                [("some", c.some(O_I8, _adjust(c, m, lambda: c.v("h")))), ("none", c.none(O_I8))],
                bind="h",
            )
            value = c.match(_tm(c, "meridiem"), [("some", on(c.v("m"))), ("none", c.p("value"))], bind="m")
        if field == "meridiem":
            hour = c.match(
                _tm(c, "hour"),
                [("some", c.some(O_I8, _adjust(c, c.v("m"), lambda: c.v("h")))), ("none", c.none(O_I8))],
                bind="h",
            )
            adjusted = c.match(c.p("value"), [("some", hour), ("none", _tm(c, "hour"))], bind="m")
            return c.seq(*stmts, c.ret(_keep(c, meridiem=c.p("value"), hour=adjusted)))
        return c.seq(*stmts, c.ret(_keep(c, **{field: value})))


for _field, _ty, _name, _bound in FIELDS:
    if _name is not None:
        _accessor(_field, _ty, _name)
        _setter(_field, _ty, _name, _bound)


# --- BrokenDownTime's conversions (to_date, to_time, to_datetime, to_timestamp) ---


def _or(c, options, last):
    """The first `some` of the option expressions `options` (thunks, each made only when those before are none), its
    value; `last` (an expression) when every one is none."""
    if not options:
        return last
    name = c.fresh("d")
    return c.match(options[0](), [("some", c.v(name)), ("none", _or(c, options[1:], last))], bind=name)


def _weekday_n(c, weekday):
    return c.call("weekday_to_monday_zero", weekday)


@fn(
    "broken_down_time_to_date_from_iso",
    [("tm", BDT)],
    O_DATE,
    fallible=True,
    calls=["iso_week_date_new", "iso_week_date_date"],
)
def broken_down_time_to_date_from_iso(c):
    """`to_date_from_iso`: the date of the ISO week year, week and weekday, if all are set (an invalid one's error
    returned: jiff's `InvalidISOWeekDate` context)."""
    iso = c.call("iso_week_date_new", c.v("y"), c.v("w"), c.v("d"))
    found = c.some(O_DATE, c.call("iso_week_date_date", iso))
    by_day = c.match(_tm(c, "weekday"), [("some", c.ret(found)), ("none", c.seq())], bind="d")
    by_week = c.match(_tm(c, "iso_week"), [("some", by_day), ("none", c.seq())], bind="w")
    return c.seq(
        c.match(_tm(c, "iso_week_year"), [("some", by_week), ("none", c.seq())], bind="y"),
        c.ret(c.none(O_DATE)),
    )


@fn(
    "broken_down_time_to_date_from_day_of_year",
    [("tm", BDT), ("year", "i16")],
    O_DATE,
    fallible=True,
    calls=["date_new", "date_with", "date_with_day_of_year", "date_with_build"],
)
def broken_down_time_to_date_from_day_of_year(c):
    """`to_date_from_day_of_year`: the year's day, if set."""
    first = c.call("date_new", c.p("year"), k8(c, 1), k8(c, 1))
    built = c.call("date_with_build", c.call("date_with_day_of_year", c.call("date_with", first), c.v("doy")))
    return c.ret(c.match(_tm(c, "day_of_year"), [("some", c.some(O_DATE, built)), ("none", c.none(O_DATE))], "doy"))


def _to_date_from_week(name, field, start, offset_fn, invalid):
    """`to_date_from_week_sun` / `to_date_from_week_mon`: the day of the week number `field` (week 1 starts on the
    year's first `start`, week 0 holds the days before it) and the weekday."""

    @fn(
        name,
        [("tm", BDT), ("year", "i16")],
        O_DATE,
        fallible=True,
        calls=["date_new", "date_nth_weekday_of_month", "date_day_of_year", offset_fn]
        + ["date_with", "date_with_day_of_year", "date_with_build"],
    )
    def gen(c):
        v = c.v
        first = lambda: c.call("date_new", c.p("year"), k8(c, 1), k8(c, 1))  # noqa: E731
        nth = c.call("date_nth_weekday_of_month", first(), k8(c, 1), c.enum(WEEKDAY, start))
        week0 = lambda: c.eq(v("week"), k16(c, 0))  # noqa: E731
        before = c.sub(v("first_day"), c.sub(k16(c, 7), v("wday")))
        after = c.add(v("first_day"), c.add(c.mul(c.sub(v("week"), k16(c, 1)), k16(c, 7)), v("wday")))
        built = c.call("date_with_build", c.call("date_with_day_of_year", c.call("date_with", first()), v("doy")))
        body = c.seq(
            c.let("week", c.wrap(v("week_n"), "i16")),
            c.let("wday", c.wrap(c.call(offset_fn, v("weekday")), "i16")),
            c.let("first_day", c.call("date_day_of_year", nth)),
            c.let("doy", c.if_(week0(), before, after)),
            # the day before week 1's first can be zero: no day of the year (a negative one is out of range)
            c.if_(c.and_(week0(), c.eq(v("doy"), k16(c, 0))), c.fail(invalid, v("weekday"))),
            c.ret(c.some(O_DATE, built)),
        )
        with_weekday = c.match(_tm(c, "weekday"), [("some", body), ("none", c.seq())], bind="weekday")
        return c.seq(
            c.match(_tm(c, field), [("some", with_weekday), ("none", c.seq())], bind="week_n"),
            c.ret(c.none(O_DATE)),
        )


_to_date_from_week(
    "broken_down_time_to_date_from_week_sun",
    "week_sun",
    "sunday",
    "weekday_to_sunday_zero",
    "strtime_invalid_weekday_sunday",
)
_to_date_from_week(
    "broken_down_time_to_date_from_week_mon",
    "week_mon",
    "monday",
    "weekday_to_monday_zero",
    "strtime_invalid_weekday_monday",
)


@fn(
    "broken_down_time_to_date",
    [("tm", BDT)],
    DATE,
    fallible=True,
    calls=[
        "date_new",
        "date_weekday",
        "weekday_to_monday_zero",
        "broken_down_time_to_date_from_iso",
        "broken_down_time_to_date_from_day_of_year",
        "broken_down_time_to_date_from_week_sun",
        "broken_down_time_to_date_from_week_mon",
    ],
)
def broken_down_time_to_date(c):
    """`BrokenDownTime::to_date`: from the year and the month and day, else the ISO week date, the day of the year,
    the Sunday or the Monday based week and the weekday; a weekday set must be the date's. Without a year, the ISO
    week date alone (unchecked: its weekday is the date's)."""
    v = c.v
    gregorian = lambda: c.match(  # noqa: E731
        _tm(c, "month"),
        [
            (
                "some",
                c.match(
                    _tm(c, "day"),
                    [("some", c.some(O_DATE, c.call("date_new", v("y"), v("mo"), v("dd")))), ("none", c.none(O_DATE))],
                    bind="dd",
                ),
            ),
            ("none", c.none(O_DATE)),
        ],
        bind="mo",
    )
    found = _or(
        c,
        [
            gregorian,
            lambda: c.call("broken_down_time_to_date_from_iso", c.p("tm")),
            lambda: c.call("broken_down_time_to_date_from_day_of_year", c.p("tm"), v("y")),
            lambda: c.call("broken_down_time_to_date_from_week_sun", c.p("tm"), v("y")),
            lambda: c.call("broken_down_time_to_date_from_week_mon", c.p("tm"), v("y")),
        ],
        c.fail("strtime_required_some_day_for_date"),
    )
    got = lambda: c.call("date_weekday", v("date"))  # noqa: E731
    mismatch = c.new(WEEKDAY_MISMATCH, parsed=v("wd"), got=got())
    check = c.if_(c.ne(_weekday_n(c, v("wd")), _weekday_n(c, got())), c.fail("strtime_mismatch_weekday", mismatch))
    with_year = c.seq(
        c.let("date", found),
        c.match(_tm(c, "weekday"), [("some", check), ("none", c.seq())], bind="wd"),
        c.ret(v("date")),
    )
    without_year = c.ret(
        _or(
            c,
            [lambda: c.call("broken_down_time_to_date_from_iso", c.p("tm"))],
            c.fail("strtime_required_year_for_date"),
        )
    )
    return c.match(_tm(c, "year"), [("some", with_year), ("none", without_year)], bind="y")


@fn("broken_down_time_to_time", [("tm", BDT)], TIME, fallible=True, calls=["time_new"])
def broken_down_time_to_time(c):
    """`BrokenDownTime::to_time`: midnight's units for those absent, but a unit can't be set while a bigger one is
    absent."""
    v = c.v

    def none_of(*checks):
        """Statements failing with the variant of the first set field among `checks` ((field, variant))."""
        return [
            c.match(_tm(c, f), [("some", c.fail(variant)), ("none", c.seq())], bind=c.fresh("x"))
            for f, variant in checks
        ]

    def time(h, m, s, ns):
        return c.ret(c.call("time_new", h, m, s, ns))

    zero8 = lambda: k8(c, 0)  # noqa: E731
    with_second = c.match(
        _tm(c, "subsec"),
        [("some", time(v("h"), v("m"), v("s"), v("ns"))), ("none", time(v("h"), v("m"), v("s"), k32(c, 0)))],
        bind="ns",
    )
    without_second = c.seq(
        *none_of(("subsec", "strtime_missing_time_second_for_fractional")), time(v("h"), v("m"), zero8(), k32(c, 0))
    )
    with_minute = c.match(_tm(c, "second"), [("some", with_second), ("none", without_second)], bind="s")
    without_minute = c.seq(
        *none_of(
            ("second", "strtime_missing_time_minute_for_second"),
            ("subsec", "strtime_missing_time_minute_for_fractional"),
        ),
        time(v("h"), zero8(), zero8(), k32(c, 0)),
    )
    with_hour = c.match(_tm(c, "minute"), [("some", with_minute), ("none", without_minute)], bind="m")
    without_hour = c.seq(
        *none_of(
            ("minute", "strtime_missing_time_hour_for_minute"),
            ("second", "strtime_missing_time_hour_for_second"),
            ("subsec", "strtime_missing_time_hour_for_fractional"),
        ),
        time(zero8(), zero8(), zero8(), k32(c, 0)),
    )
    return c.match(_tm(c, "hour"), [("some", with_hour), ("none", without_hour)], bind="h")


@fn(
    "broken_down_time_to_datetime",
    [("tm", BDT)],
    DATETIME,
    fallible=True,
    calls=["broken_down_time_to_date", "broken_down_time_to_time", "datetime_from_parts"],
)
def broken_down_time_to_datetime(c):
    """`BrokenDownTime::to_datetime`: the date and the time (each one's error returned)."""
    return c.seq(
        c.let("date", c.call("broken_down_time_to_date", c.p("tm"))),
        c.let("time", c.call("broken_down_time_to_time", c.p("tm"))),
        c.ret(c.call("datetime_from_parts", c.v("date"), c.v("time"))),
    )


@fn(
    "broken_down_time_to_timestamp",
    [("tm", BDT)],
    TS,
    fallible=True,
    calls=["broken_down_time_to_datetime", "offset_to_timestamp"],
)
def broken_down_time_to_timestamp(c):
    """`BrokenDownTime::to_timestamp`: the timestamp, else the datetime at the offset."""
    at_offset = c.seq(
        c.let("dt", c.call("broken_down_time_to_datetime", c.p("tm"))),
        c.match(
            _tm(c, "offset"),
            [
                ("some", c.ret(c.call("offset_to_timestamp", c.v("o"), c.v("dt")))),
                ("none", c.fail("strtime_required_offset_for_timestamp")),
            ],
            bind="o",
        ),
    )
    return c.match(_tm(c, "timestamp"), [("some", c.ret(c.v("t"))), ("none", at_offset)], bind="t")


def _ok_of(name, conversion, ty):
    """`<conversion>().ok()`: the printer's fallback (any error is none)."""

    @fn(name, [("tm", BDT)], ty, calls=[conversion])
    def gen(c):
        result = call_result(c, conversion, c.p("tm"))
        return c.ret(c.match(result, [("ok", c.some(ty, c.v("r"))), ("err", c.none(ty))], bind="r"))


_ok_of("broken_down_time_date_ok", "broken_down_time_to_date", O_DATE)
_ok_of("broken_down_time_timestamp_ok", "broken_down_time_to_timestamp", O_TS)


# --- Config ---


@fn("strtime_config_new", [], CONFIG)
def strtime_config_new(c):
    """`Config::new()`: the default `Custom`, strict."""
    return c.ret(c.new(CONFIG, custom=c.enum(CUSTOM, "default"), lenient=_no(c)))


@fn("strtime_config_custom", [("config", CONFIG), ("custom", CUSTOM)], CONFIG)
def strtime_config_custom(c):
    return c.ret(c.new(CONFIG, custom=c.p("custom"), lenient=c.get(c.p("config"), "lenient")))


@fn("strtime_config_lenient", [("config", CONFIG), ("yes", "bool")], CONFIG)
def strtime_config_lenient(c):
    return c.ret(c.new(CONFIG, custom=c.get(c.p("config"), "custom"), lenient=c.p("yes")))


# --- the format string (jiff's `Extension` parsing and `format_one`'s checks) ---


def _at(c, i):
    return c.call("text_byte", c.p("fmt"), i)


def _in(c, b, lo, hi):
    return c.and_(c.ge(b(), byte(c, lo)), c.le(b(), byte(c, hi)))


def _is_digit(c, b):
    return _in(c, b, "0", "9")


def _one_of(c, b, chars):
    """A bool: the byte `b()` is one of the ASCII `chars`."""
    out = None
    for ch in chars:
        eq = c.eq(b(), byte(c, ch))
        out = eq if out is None else c.or_(out, eq)
    return out


def _bump(c, name="pos"):
    return c.set(c.v(name), c.add(c.v(name), k64(c, 1)))


def _width(c, label):
    """Statements parsing an optional width at the position (jiff's `Extension::parse_width`) into the option local
    `width` (bound already): the digits' value, an error when it overflows an i64 (`FailedWidth`) or exceeds 255
    (`RangeWidth`), or when the format string ends after it."""
    v = c.v
    digit = lambda: c.wrap(c.sub(_at(c, v("pos")), byte(c, "0")), "i64")  # noqa: E731
    big = c.gt(v("value"), c.div(c.sub(c.k(I64_MAX, "i64"), digit()), k64(c, 10)))
    return [
        c.let(label + "_start", v("pos")),
        c.let("value", k64(c, 0)),
        c.let("big", _no(c)),
        c.loop(
            label,
            c.if_(c.ge(v("pos"), v("len")), c.brk(label)),
            c.if_(c.not_(_is_digit(c, lambda: _at(c, v("pos")))), c.brk(label)),
            c.if_(
                big,
                c.set(v("big"), _yes(c)),
                c.if_(c.not_(v("big")), c.set(v("value"), c.add(c.mul(v("value"), k64(c, 10)), digit()))),
            ),
            _bump(c),
        ),
        c.if_(
            c.gt(v("pos"), v(label + "_start")),
            c.seq(
                c.if_(v("big"), c.fail("strftime_failed_width")),
                c.if_(c.gt(v("value"), k64(c, 255)), c.fail("strftime_range_width")),
                c.if_(c.ge(v("pos"), v("len")), c.fail("strftime_expected_directive_after_width")),
                c.set(v("width"), c.some(O_I16, c.wrap(v("value"), "i16"))),
            ),
        ),
    ]


def _ext(c, directive, pos):
    v = c.v
    return c.new(EXT, flag=v("flag"), width=v("width"), colons=v("colons"), directive=directive, pos=pos)


@fn("strtime_extension_parse", [("fmt", TEXT), ("pos", "i64")], EXT, fallible=True, calls=["text_len", "text_byte"])
def strtime_extension_parse(c):
    """The directive at `pos` (right after a `%`, within the format string) and its extension: jiff's
    `parse_extension` (a flag, a width, up to three colons, unless the directive byte is alphabetic) and the checks
    `format_one` makes before formatting (a `%.f`'s width after the dot, the directive known, `%Q`'s colons)."""
    v = c.v
    b = lambda: v("b")  # noqa: E731
    flags = [("_", "pad_space"), ("0", "pad_zero"), ("-", "no_pad"), ("^", "uppercase"), ("#", "swapcase")]
    flag = c.seq(
        *[c.if_(c.eq(b(), byte(c, ch)), c.set(v("flag"), c.some(O_FLAG, c.enum(FLAG, f)))) for ch, f in flags],
        c.if_(
            _one_of(c, b, "_0-^#"),
            c.seq(_bump(c), c.if_(c.ge(v("pos"), v("len")), c.fail("strftime_expected_directive_after_flag", b()))),
        ),
    )
    colon_at = c.eq(_at(c, v("pos")), byte(c, ":"))
    colons = [
        c.loop(
            "colons",
            c.if_(c.ge(v("colons"), k8(c, 3)), c.brk("colons")),
            c.if_(c.not_(c.if_(c.lt(v("pos"), v("len")), colon_at, _no(c))), c.brk("colons")),
            c.set(v("colons"), c.add(v("colons"), k8(c, 1))),
            _bump(c),
        ),
        c.if_(
            c.and_(c.gt(v("colons"), k8(c, 0)), c.ge(v("pos"), v("len"))),
            c.fail("strftime_expected_directive_after_colons"),
        ),
    ]
    alphabetic = c.or_(_in(c, b, "a", "z"), _in(c, b, "A", "Z"))
    extension = c.if_(c.not_(alphabetic), c.seq(flag, *_width(c, "width"), *colons))
    d = lambda: v("d")  # noqa: E731
    dot = c.seq(
        _bump(c),
        c.if_(c.ge(v("pos"), v("len")), c.fail("strftime_unexpected_end_after_dot")),
        # the width after the dot replaces the one before it (none without digits)
        c.set(v("width"), c.none(O_I16)),
        *_width(c, "dot_width"),
        c.let("f", _at(c, v("pos"))),
        c.if_(c.ne(v("f"), byte(c, "f")), c.fail("strftime_unknown_directive_after_dot", v("f"))),
        c.ret(_ext(c, d(), c.add(v("pos"), k64(c, 1)))),
    )
    return c.seq(
        c.let("pos", c.p("pos")),
        c.let("len", c.call("text_len", c.p("fmt"))),
        c.let("b", _at(c, v("pos"))),
        c.let("flag", c.none(O_FLAG)),
        c.let("width", c.none(O_I16)),
        c.let("colons", k8(c, 0)),
        extension,
        c.let("d", _at(c, v("pos"))),
        c.if_(c.eq(d(), byte(c, ".")), dot),
        c.if_(c.not_(_one_of(c, d, DIRECTIVES)), c.fail("strftime_unknown_directive", d())),
        # `%z` takes up to three colons, as many as are parsed
        c.if_(c.and_(c.eq(d(), byte(c, "Q")), c.gt(v("colons"), k8(c, 1))), c.fail("strftime_colon_count", d())),
        c.ret(_ext(c, d(), c.add(v("pos"), k64(c, 1)))),
    )


@fn("strtime_utf8_len", [("fmt", TEXT), ("pos", "i64")], "i64", calls=["text_len", "text_byte"])
def strtime_utf8_len(c):
    """The UTF-8 sequence at `pos` (a non-ASCII byte): its length when it is a scalar value's, else the negated
    length of its maximal valid prefix (at least one byte: jiff's `utf8::decode` error, Rust's `error_len`, or the
    rest of the format string when it ends inside the sequence)."""
    v = c.v
    b0 = lambda: v("b0")  # noqa: E731

    def seq_of(second_lo, second_hi, n):
        """The sequence's length: its lead byte takes `n` bytes, the second within `second_lo..=second_hi`."""
        stmts = [c.let("n", k64(c, n))]
        for i in range(1, n):
            lo, hi = (second_lo, second_hi) if i == 1 else (0x80, 0xBF)
            at = lambda i=i: _at(c, c.add(c.p("pos"), k64(c, i)))  # noqa: E731
            ok = c.and_(c.ge(at(), k32(c, lo)), c.le(at(), k32(c, hi)))
            stmts.append(c.if_(c.ge(c.add(c.p("pos"), k64(c, i)), v("len")), c.ret(k64(c, -i))))
            stmts.append(c.if_(c.not_(ok), c.ret(k64(c, -i))))
        stmts.append(c.ret(v("n")))
        return c.seq(*stmts)

    leads = [
        (0xC2, 0xDF, 0x80, 0xBF, 2),
        (0xE0, 0xE0, 0xA0, 0xBF, 3),
        (0xE1, 0xEC, 0x80, 0xBF, 3),
        (0xED, 0xED, 0x80, 0x9F, 3),
        (0xEE, 0xEF, 0x80, 0xBF, 3),
        (0xF0, 0xF0, 0x90, 0xBF, 4),
        (0xF1, 0xF3, 0x80, 0xBF, 4),
        (0xF4, 0xF4, 0x80, 0x8F, 4),
    ]
    return c.seq(
        c.let("len", c.call("text_len", c.p("fmt"))),
        c.let("b0", _at(c, c.p("pos"))),
        *[
            c.if_(c.and_(c.ge(b0(), k32(c, lo)), c.le(b0(), k32(c, hi))), seq_of(s_lo, s_hi, n))
            for lo, hi, s_lo, s_hi, n in leads
        ],
        # a continuation byte or one no sequence starts with
        c.ret(k64(c, -1)),
    )


# --- the printer's writers (jiff's `Extension::write_int`, `write_str`, buffer.rs `write_fraction`) ---

INT_CALLS = ["sink_push", "sink_len", "text_print_int", "strtime_digits"]


@fn("strtime_digits", [("n", "i64")], "i64")
def strtime_digits(c):
    """The count of decimal digits of `n` (not negative; one for zero)."""
    return c.seq(
        c.let("d", k64(c, 1)),
        c.let("m", c.div(c.p("n"), k64(c, 10))),
        c.loop(
            "digits",
            c.if_(c.eq(c.v("m"), k64(c, 0)), c.brk("digits")),
            c.set(c.v("d"), c.add(c.v("d"), k64(c, 1))),
            c.set(c.v("m"), c.div(c.v("m"), k64(c, 10))),
        ),
        c.ret(c.v("d")),
    )


def _pads(c, label, count, pad):
    """The statements writing `count()` (an i64 thunk) bytes `pad()` (an i32 thunk)."""
    i = c.fresh("i")
    return c.seq(
        c.let(i, k64(c, 0)),
        c.loop(label, c.if_(c.ge(c.v(i), count()), c.brk(label)), push(c, "w", pad()), _bump(c, i)),
    )


@fn(
    "strtime_write_int_pad",
    [("n", "i64"), ("pad_byte", "i32"), ("pad_width", "i64"), ("w", SINK)],
    "i64",
    calls=INT_CALLS,
)
def strtime_write_int_pad(c):
    """buffer.rs `write_int_pad`: the digits of `n` (not negative) after `pad_byte`s up to `pad_width` (clamped to
    20) bytes in all."""
    v = c.v
    return c.seq(
        c.let("pad", c.if_(c.gt(c.p("pad_width"), k64(c, PAD_MAX)), k64(c, PAD_MAX), c.p("pad_width"))),
        c.let("d", c.call("strtime_digits", c.p("n"))),
        _pads(c, "pad", lambda: c.sub(v("pad"), v("d")), lambda: c.p("pad_byte")),
        c.seq(c.call("text_print_int", c.p("n"), k8(c, 1), c.p("w")), c.seq()),
        done(c, "w"),
    )


@fn(
    "strtime_write_int",
    [("flag", O_FLAG), ("width", O_I16), ("item", INT_ITEM), ("w", SINK)],
    "i64",
    calls=["sink_push", "sink_len", "strtime_digits", "strtime_write_int_pad"],
)
def strtime_write_int(c):
    """`Extension::write_int`: the item's number padded by its default, the flag's padding byte (`_`, `0`), no
    padding (`-`) or the width; a negative number's `-` counts in the width, before zeros and after spaces
    (`write_negative_int`: unclamped spaces)."""
    v = c.v
    item = lambda f: c.get(c.p("item"), f)  # noqa: E731
    flag_is = lambda f: c.match(  # noqa: E731
        c.p("flag"),
        [("some", c.match(c.v("fl"), [(x, _yes(c) if x == f else _no(c)) for x in FLAG_VARIANTS])), ("none", _no(c))],
        bind="fl",
    )
    width = c.match(
        c.p("width"), [("some", c.wrap(c.v("wd"), "i64")), ("none", c.wrap(item("pad_width"), "i64"))], "wd"
    )
    pad = lambda n: c.call("strtime_write_int_pad", n, v("pad_byte"), v("pad_width"), c.p("w"))  # noqa: E731
    negative = c.seq(
        c.set(v("pad_width"), c.sub(v("pad_width"), k64(c, 1))),
        c.if_(
            c.eq(v("pad_byte"), byte(c, " ")),
            c.seq(
                _pads(
                    c, "spaces", lambda: c.sub(v("pad_width"), c.call("strtime_digits", v("m"))), lambda: byte(c, " ")
                ),
                c.set(v("pad_width"), k64(c, 0)),
            ),
        ),
        push(c, "w", "-"),
        c.seq(pad(v("m")), c.seq()),
        done(c, "w"),
    )
    return c.seq(
        c.let("n", item("number")),
        c.let("m", c.if_(c.lt(v("n"), k64(c, 0)), c.neg(v("n")), v("n"))),
        c.let("pad_byte", item("pad_byte")),
        c.if_(flag_is("pad_zero"), c.set(v("pad_byte"), byte(c, "0"))),
        c.if_(flag_is("pad_space"), c.set(v("pad_byte"), byte(c, " "))),
        c.let("pad_width", c.if_(flag_is("no_pad"), k64(c, 0), width)),
        c.if_(
            c.lt(v("n"), k64(c, 0)),
            c.if_(c.gt(v("pad_width"), k64(c, 0)), negative, push(c, "w", "-")),
        ),
        c.seq(pad(v("m")), c.seq()),
        done(c, "w"),
    )


FLAG_VARIANTS = ["pad_space", "pad_zero", "no_pad", "uppercase", "swapcase"]


@fn(
    "strtime_write_str",
    [("flag", O_FLAG), ("letter_case", "i8"), ("text", TEXT), ("w", SINK)],
    "i64",
    calls=["text_len", "text_byte", "sink_push", "sink_len"],
)
def strtime_write_str(c):
    """`Extension::write_str`: the text in its default case `letter_case` (`CASE_*`; `case` is reserved on js),
    upper with the `^` flag, swapped with `#` (as-is stays as-is); ASCII letters alone change."""
    v = c.v
    b = lambda: v("b")  # noqa: E731
    swap = c.if_(
        c.eq(c.p("letter_case"), k8(c, CASE_UPPER)),
        k8(c, CASE_LOWER),
        c.if_(c.eq(c.p("letter_case"), k8(c, CASE_LOWER)), k8(c, CASE_UPPER), k8(c, CASE_AS_IS)),
    )
    by_flag = c.match(
        c.v("fl"),
        [
            (f, k8(c, CASE_UPPER) if f == "uppercase" else (swap if f == "swapcase" else c.p("letter_case")))
            for f in FLAG_VARIANTS
        ],
    )
    mapped = c.if_(
        c.and_(c.eq(v("cs"), k8(c, CASE_UPPER)), _in(c, b, "a", "z")),
        c.sub(b(), k32(c, 32)),
        c.if_(c.and_(c.eq(v("cs"), k8(c, CASE_LOWER)), _in(c, b, "A", "Z")), c.add(b(), k32(c, 32)), b()),
    )
    return c.seq(
        c.let("cs", c.match(c.p("flag"), [("some", by_flag), ("none", c.p("letter_case"))], bind="fl")),
        c.let("n", c.call("text_len", c.p("text"))),
        c.let("i", k64(c, 0)),
        c.loop(
            "bytes",
            c.if_(c.ge(v("i"), v("n")), c.brk("bytes")),
            c.let("b", c.call("text_byte", c.p("text"), v("i"))),
            push(c, "w", mapped),
            _bump(c, "i"),
        ),
        done(c, "w"),
    )


@fn(
    "strtime_write_fraction",
    [("precision", O_I16), ("subsec", "i32"), ("w", SINK)],
    "i64",
    calls=["sink_push", "sink_len"],
)
def strtime_write_fraction(c):
    """buffer.rs `write_fraction`: the nine digits of `subsec`, the first `precision` of them (clamped to 9), or
    without trailing zeros when absent."""
    v = c.v
    trimmed = c.seq(
        c.let("t", k64(c, PRECISION_MAX)),
        c.let("rest", c.wrap(c.p("subsec"), "i64")),
        c.loop(
            "trim",
            c.if_(c.eq(v("t"), k64(c, 0)), c.brk("trim")),
            c.if_(c.ne(c.rem(v("rest"), k64(c, 10)), k64(c, 0)), c.brk("trim")),
            c.set(v("rest"), c.div(v("rest"), k64(c, 10))),
            c.set(v("t"), c.sub(v("t"), k64(c, 1))),
        ),
        c.yield_("end", v("t")),
    )
    end = c.match(
        c.p("precision"),
        [
            ("some", c.if_(c.gt(v("p"), k16(c, PRECISION_MAX)), k64(c, PRECISION_MAX), c.wrap(v("p"), "i64"))),
            ("none", c.block("end", trimmed)),
        ],
        bind="p",
    )
    digit = c.wrap(c.add(c.rem(c.div(c.wrap(c.p("subsec"), "i64"), v("pow")), k64(c, 10)), k64(c, ord("0"))), "i32")
    return c.seq(
        c.let("end", end),
        c.let("pow", k64(c, 10 ** (PRECISION_MAX - 1))),
        c.let("i", k64(c, 0)),
        c.loop(
            "digits",
            c.if_(c.ge(v("i"), v("end")), c.brk("digits")),
            push(c, "w", digit),
            c.set(v("pow"), c.div(v("pow"), k64(c, 10))),
            _bump(c, "i"),
        ),
        done(c, "w"),
    )


@fn(
    "strtime_write_offset",
    [("offset", OFFSET), ("colon", "bool"), ("minute", "bool"), ("second", "bool"), ("w", SINK)],
    "i64",
    calls=["sink_push", "sink_len", "text_print_int"],
)
def strtime_write_offset(c):
    """printer.rs `write_offset`: the sign and the hours, the minutes when `minute` or not zero, the seconds when
    `second` or not zero, `:` between them when `colon`."""
    v = c.v
    pad2 = lambda x: c.seq(c.call("text_print_int", x, k8(c, 2), c.p("w")), c.seq())  # noqa: E731
    colon = c.if_(c.p("colon"), push(c, "w", ":"))
    seconds = c.seq(colon, pad2(c.rem(v("total"), k64(c, 60))))
    minutes = c.seq(
        c.if_(c.p("colon"), push(c, "w", ":")),
        pad2(c.rem(c.div(v("total"), k64(c, 60)), k64(c, 60))),
        c.if_(c.or_(c.p("second"), c.ne(c.rem(v("total"), k64(c, 60)), k64(c, 0))), seconds),
    )
    return c.seq(
        c.let("s", c.wrap(c.get(c.p("offset"), "seconds"), "i64")),
        c.let("total", c.if_(c.lt(v("s"), k64(c, 0)), c.neg(v("s")), v("s"))),
        c.if_(c.lt(v("s"), k64(c, 0)), push(c, "w", "-"), push(c, "w", "+")),
        pad2(c.div(v("total"), k64(c, 3600))),
        c.if_(c.or_(c.p("minute"), c.ne(c.rem(v("total"), k64(c, 3600)), k64(c, 0))), minutes),
        done(c, "w"),
    )


# --- the directives (jiff's `Formatter::fmt_*`) ---


def _require(c, directive, requirement, colons=0):
    """Fails with the directive's failure (jiff's `DirectiveFailure` context of the directive byte jiff names and
    the colons), wrapped in the custom directive the parameter `custom` names (unless zero: `%c failed: ...`)."""

    def failure():
        return c.new(
            FAILURE,
            directive=k32(c, ord(directive)) if isinstance(directive, str) else directive(),
            colons=k8(c, colons) if isinstance(colons, int) else colons(),
            requirement=c.enum(REQUIREMENT, requirement),
        )

    return c.if_(
        c.eq(c.p("custom"), k32(c, 0)),
        c.fail("strftime_directive_failure", failure()),
        c.fail("strftime_custom_failure", c.new(CUSTOM_FAILURE, custom=c.p("custom"), failure=failure())),
    )


def _field_or_date(c, field, from_date, directive):
    """The field's value, else (none) `from_date(date)` of `to_date().ok()`, else the requirement of a date."""
    x, d = c.fresh("x"), c.fresh("d")
    date = c.match(
        c.call("broken_down_time_date_ok", c.p("tm")),
        [("some", from_date(c.v(d))), ("none", _require(c, directive, "requires_date"))],
        bind=d,
    )
    return c.match(_tm(c, field), [("some", c.v(x)), ("none", date)], bind=x)


def _year(c, directive):
    return c.wrap(_field_or_date(c, "year", lambda d: c.get(d, "year"), directive), "i64")


def _month(c, directive):
    return c.wrap(_field_or_date(c, "month", lambda d: c.get(d, "month"), directive), "i64")


def _day(c, directive):
    return c.wrap(_field_or_date(c, "day", lambda d: c.get(d, "day"), directive), "i64")


def _day_of_year(c, directive):
    return c.wrap(_field_or_date(c, "day_of_year", lambda d: c.call("date_day_of_year", d), directive), "i64")


def _iso(c, directive, part):
    return c.wrap(
        _field_or_date(
            c,
            "iso_week_year" if part == "year" else "iso_week",
            lambda d: c.get(c.call("date_iso_week_date", d), part),
            directive,
        ),
        "i64",
    )


def _weekday(c, directive):
    return _field_or_date(c, "weekday", lambda d: c.call("date_weekday", d), directive)


def _time_unit(c, field, directive):
    """A time field's value (i64), else the requirement of a time."""
    x = c.fresh("x")
    return c.wrap(
        c.match(_tm(c, field), [("some", c.v(x)), ("none", _require(c, directive, "requires_time"))], x), "i64"
    )


def _hour12(c, hour):
    return c.if_(
        c.eq(hour(), k64(c, 0)), k64(c, 12), c.if_(c.gt(hour(), k64(c, 12)), c.sub(hour(), k64(c, 12)), hour())
    )


def _week_number(c, directive, field, monday):
    """`%U` / `%W`: the week number set, else from the day of the year and the weekday."""
    x = c.fresh("x")
    wd = c.wrap(c.call("weekday_to_sunday_zero", _weekday(c, directive)), "i64")
    if monday:
        wd = c.rem(c.add(wd, k64(c, 6)), k64(c, 7))
    computed = c.div(c.sub(c.add(_day_of_year(c, directive), k64(c, 6)), wd), k64(c, 7))
    return c.match(_tm(c, field), [("some", c.wrap(c.v(x), "i64")), ("none", computed)], bind=x)


def _ints(c):
    """{directive: (number thunk, pad byte, pad width)} of the integer directives (`fmt_*` giving `ItemInteger`)."""
    hour = lambda d: _time_unit(c, "hour", d)  # noqa: E731
    instant = lambda: c.match(  # noqa: E731
        c.call("broken_down_time_timestamp_ok", c.p("tm")),
        [("some", c.call("timestamp_as_second", c.v("ts"))), ("none", _require(c, "s", "requires_instant"))],
        bind="ts",
    )
    return {
        "C": (lambda: c.div(_year(c, "C"), k64(c, 100)), " ", 0),
        "d": (lambda: _day(c, "d"), "0", 2),
        "e": (lambda: _day(c, "e"), " ", 2),
        "G": (lambda: _iso(c, "G", "year"), "0", 4),
        "g": (lambda: c.rem(_iso(c, "g", "year"), k64(c, 100)), "0", 2),
        "H": (lambda: hour("H"), "0", 2),
        "I": (lambda: _hour12(c, lambda: c.v("hour")), "0", 2),
        "j": (lambda: _day_of_year(c, "j"), "0", 3),
        "k": (lambda: hour("k"), " ", 2),
        "l": (lambda: _hour12(c, lambda: c.v("hour")), " ", 2),
        "M": (lambda: _time_unit(c, "minute", "M"), "0", 2),
        "m": (lambda: _month(c, "m"), "0", 2),
        "q": (lambda: c.div(c.add(_month(c, "q"), k64(c, 2)), k64(c, 3)), "0", 0),
        "S": (lambda: _time_unit(c, "second", "S"), "0", 2),
        "s": (instant, " ", 0),
        "U": (lambda: _week_number(c, "U", "week_sun", False), "0", 2),
        "u": (lambda: c.wrap(c.call("weekday_to_monday_one", _weekday(c, "u")), "i64"), " ", 0),
        "V": (lambda: _iso(c, "V", "week"), "0", 2),
        "W": (lambda: _week_number(c, "W", "week_mon", True), "0", 2),
        "w": (lambda: c.wrap(c.call("weekday_to_sunday_zero", _weekday(c, "w")), "i64"), " ", 0),
        "Y": (lambda: _year(c, "Y"), "0", 4),
        "y": (lambda: c.rem(_year(c, "y"), k64(c, 100)), "0", 2),
    }


DATE_CALLS = ["broken_down_time_date_ok", "date_day_of_year", "date_iso_week_date", "date_weekday"]


def _dispatch(c, directives, arm):
    """Statements running `arm(directive)` (statements leaving the body) for the parameter `ext`'s directive among
    `directives`, the last one unchecked (the caller passes one of them)."""
    d = lambda: c.get(c.p("ext"), "directive")  # noqa: E731
    out = [c.if_(c.eq(d(), byte(c, ch)), arm(ch)) for ch in directives[:-1]]
    return out + [arm(directives[-1])]


@fn(
    "strtime_int_item",
    [("tm", BDT), ("ext", EXT), ("custom", "i32")],
    INT_ITEM,
    fallible=True,
    calls=DATE_CALLS
    + ["broken_down_time_timestamp_ok", "timestamp_as_second"]
    + ["weekday_to_sunday_zero", "weekday_to_monday_one"],
)
def strtime_int_item(c):
    """The integer directive's item (the directive one of `INT_DIRECTIVES`)."""
    ints = _ints(c)

    def arm(ch):
        number, pad_byte, pad_width = ints[ch]
        item = c.new(INT_ITEM, number=number(), pad_byte=byte(c, pad_byte), pad_width=k8(c, pad_width))
        if ch in "Il":
            # `%I` names `H` in its failure (jiff's context), `%l` itself
            return c.seq(c.let("hour", _time_unit(c, "hour", "H" if ch == "I" else "l")), c.ret(item))
        return c.ret(item)

    return c.seq(*_dispatch(c, INT_DIRECTIVES, arm))


def _meridiem(c, directive):
    """The meridiem set, else the hour's, else the requirement of a time."""
    by_hour = c.match(
        _tm(c, "hour"),
        [
            ("some", c.if_(c.lt(c.v("h"), k8(c, 12)), c.enum(MERIDIEM, "am"), c.enum(MERIDIEM, "pm"))),
            ("none", _require(c, directive, "requires_time")),
        ],
        bind="h",
    )
    return c.match(_tm(c, "meridiem"), [("some", c.v("mr")), ("none", by_hour)], bind="mr")


def _strs(c):
    """{directive: thunk} of the string directives (`fmt_*` giving `ItemString`, every one as-is): the statements
    binding what the text reads and the text (a text chosen in a block's value is no string on js)."""
    weekday = lambda d, n: c.match(  # noqa: E731
        _weekday(c, d), [(w, c.text_k(WEEKDAY_FULL[w][:n] if n else WEEKDAY_FULL[w])) for w in WEEKDAYS]
    )

    def month(d, n):
        out = c.text_k(MONTH_FULL[11][:n] if n else MONTH_FULL[11])
        for i in reversed(range(11)):
            out = c.if_(c.eq(c.v("mo"), k64(c, i + 1)), c.text_k(MONTH_FULL[i][:n] if n else MONTH_FULL[i]), out)
        return [c.let("mo", _month(c, d))], out

    swap = c.match(
        c.get(c.p("ext"), "flag"),
        [
            ("some", c.match(c.v("fl"), [(f, _yes(c) if f == "swapcase" else _no(c)) for f in FLAG_VARIANTS])),
            ("none", _no(c)),
        ],
        bind="fl",
    )
    lower = lambda: c.match(_meridiem(c, "P"), [("am", c.text_k("am")), ("pm", c.text_k("pm"))])  # noqa: E731
    upper = lambda: c.match(  # noqa: E731
        c.v("mp"),
        [("am", c.if_(swap, c.text_k("am"), c.text_k("AM"))), ("pm", c.if_(swap, c.text_k("pm"), c.text_k("PM")))],
    )
    return {
        "%": lambda: ([], c.text_k("%")),
        "n": lambda: ([], c.text_k("\n")),
        "t": lambda: ([], c.text_k("\t")),
        "A": lambda: ([], weekday("A", 0)),
        "a": lambda: ([], weekday("a", 3)),
        "B": lambda: month("B", 0),
        "b": lambda: month("b", 3),
        "h": lambda: month("b", 3),
        "P": lambda: ([], lower()),
        "p": lambda: ([c.let("mp", _meridiem(c, "p"))], upper()),
    }


@fn(
    "strtime_str_item",
    [("tm", BDT), ("ext", EXT), ("custom", "i32")],
    STR_ITEM,
    fallible=True,
    calls=["broken_down_time_date_ok", "date_weekday"],
)
def strtime_str_item(c):
    """The string directive's item (the directive one of `STR_DIRECTIVES`)."""
    strs = _strs(c)

    def arm(ch):
        stmts, text = strs[ch]()
        return c.seq(*stmts, c.ret(c.new(STR_ITEM, case=k8(c, CASE_AS_IS), text=text)))

    return c.seq(*_dispatch(c, STR_DIRECTIVES, arm))


def _w(c, call):
    """The statement of a printer call (its value dropped)."""
    return c.seq(call, c.seq())


def _pad_n(c, n, width):
    """`write_int_pad2` / `write_int_pad4` of the i64 `n` (not negative, within the width)."""
    return _w(c, c.call("text_print_int", n, k8(c, width), c.p("w")))


def _abs(c, name):
    return c.if_(c.lt(c.v(name), k64(c, 0)), c.neg(c.v(name)), c.v(name))


DIRECTIVE_CALLS = (
    ["broken_down_time_date_ok"]
    + ["sink_push", "sink_len", "text_print_int", "text_print", "strtime_int_item", "strtime_str_item"]
    + ["strtime_write_int", "strtime_write_str", "strtime_write_fraction", "strtime_write_offset"]
    + ["broken_down_time_timestamp_ok", "time_zone_to_offset_info", "offset_print"]
)


@fn(
    "strtime_directive",
    [("tm", BDT), ("ext", EXT), ("custom", "i32"), ("w", SINK)],
    "i64",
    fallible=True,
    calls=DIRECTIVE_CALLS,
)
def strtime_directive(c):
    """jiff's `format_one` of the directive (not a custom one: `%c`, `%x`, `%X`, `%r` are the loops'), checked by
    `strtime_extension_parse`; inside the custom directive `custom` (else zero). `%D`, `%F`, `%R` and `%T` write
    their parts as they go (a part lacking fails after those before it are written, as jiff's do)."""
    v = c.v
    ext = lambda f: c.get(c.p("ext"), f)  # noqa: E731
    colons = lambda: ext("colons")  # noqa: E731

    def offset_item(directive, colon, minute, second, requirement):
        write = c.call(
            "strtime_write_offset", v("o"), c.k(colon, "bool"), c.k(minute, "bool"), c.k(second, "bool"), c.p("w")
        )
        return c.match(
            _tm(c, "offset"),
            [("some", c.ret(write)), ("none", _require(c, directive, requirement, colons))],
            bind="o",
        )

    def fraction(precision):
        return c.ret(c.call("strtime_write_fraction", precision, _tm_subsec(), c.p("w")))

    _tm_subsec = lambda: v("ss")  # noqa: E731
    width_is = lambda n: c.match(  # noqa: E731
        ext("width"), [("some", c.eq(v("wd"), k16(c, n))), ("none", _no(c))], bind="wd"
    )
    width_none = lambda: c.match(ext("width"), [("some", _no(c)), ("none", _yes(c))], bind="wn")  # noqa: E731
    subsec = lambda body, missing: c.match(  # noqa: E731
        _tm(c, "subsec"), [("some", body), ("none", missing)], bind="ss"
    )

    def other(ch):
        if ch == "D":
            return c.seq(
                c.let("mo", _month(c, "D")),
                _pad_n(c, v("mo"), 2),
                push(c, "w", "/"),
                c.let("dd", _day(c, "D")),
                _pad_n(c, v("dd"), 2),
                push(c, "w", "/"),
                c.let("y", c.rem(_year(c, "D"), k64(c, 100))),
                c.if_(c.lt(v("y"), k64(c, 0)), push(c, "w", "-")),
                _pad_n(c, _abs(c, "y"), 2),
                done(c, "w"),
            )
        if ch == "F":
            return c.seq(
                c.let("y", _year(c, "F")),
                c.if_(c.lt(v("y"), k64(c, 0)), push(c, "w", "-")),
                _pad_n(c, _abs(c, "y"), 4),
                push(c, "w", "-"),
                c.let("mo", _month(c, "F")),
                _pad_n(c, v("mo"), 2),
                push(c, "w", "-"),
                c.let("dd", _day(c, "F")),
                _pad_n(c, v("dd"), 2),
                done(c, "w"),
            )
        if ch in "RT":
            units = [("hour", "hh"), ("minute", "mm")] + ([("second", "sc")] if ch == "T" else [])
            stmts = []
            for i, (field, name) in enumerate(units):
                if i:
                    stmts.append(push(c, "w", ":"))
                stmts += [c.let(name, _time_unit(c, field, ch)), _pad_n(c, v(name), 2)]
            return c.seq(*stmts, done(c, "w"))
        if ch == "Q":
            by_offset = c.match(
                _tm(c, "offset"),
                [
                    (
                        "some",
                        c.ret(
                            c.call("strtime_write_offset", v("o"), c.ne(colons(), k8(c, 0)), _yes(c), _no(c), c.p("w"))
                        ),
                    ),
                    ("none", _require(c, "Q", "requires_time_zone_or_offset", colons)),
                ],
                bind="o",
            )
            return c.match(
                _tm(c, "iana"),
                [("some", c.ret(c.call("text_print", v("iana"), c.p("w")))), ("none", by_offset)],
                bind="iana",
            )
        if ch == "z":
            kinds = [(0, False, True, False), (1, True, True, False), (2, True, True, True)]
            out = [c.if_(c.eq(colons(), k8(c, n)), offset_item("z", *k, "requires_offset")) for n, *k in kinds]
            return c.seq(*out, offset_item("z", True, False, False, "requires_offset"))
        if ch == "Z":
            abbreviation = c.match(
                c.get(c.call("time_zone_to_offset_info", v("tz"), v("ts")), "abbreviation"),
                [
                    ("text", c.ret(c.call("strtime_write_str", ext("flag"), k8(c, CASE_UPPER), v("ab"), c.p("w")))),
                    ("offset", c.ret(c.call("offset_print", v("ab"), c.p("w")))),
                ],
                bind="ab",
            )
            at = c.match(
                c.call("broken_down_time_timestamp_ok", c.p("tm")),
                [("some", abbreviation), ("none", _require(c, "Z", "requires_instant"))],
                bind="ts",
            )
            return c.match(_tm(c, "tz"), [("some", at), ("none", _require(c, "Z", "requires_time_zone"))], bind="tz")
        if ch == "f":
            zero = c.ret(c.call("strtime_write_str", ext("flag"), k8(c, CASE_AS_IS), c.text_k("0"), c.p("w")))
            body = c.seq(
                c.if_(width_is(0), _require(c, "f", "zero_precision_float")),
                c.if_(c.and_(c.eq(v("ss"), k32(c, 0)), width_none()), zero),
                fraction(ext("width")),
            )
            return subsec(body, _require(c, "f", "requires_time"))
        assert ch == "N"
        body = c.seq(
            c.if_(width_is(0), _require(c, "N", "zero_precision_nano")),
            c.if_(width_none(), fraction(c.some(O_I16, k16(c, 9)))),
            fraction(ext("width")),
        )
        return subsec(body, _require(c, "N", "requires_time"))

    def dot():
        """`%.f`: nothing without a fraction (or with a zero one and no width, or a zero width), else `.` and it."""
        empty = c.or_(c.and_(c.eq(v("ss"), k32(c, 0)), width_none()), width_is(0))
        body = c.seq(c.if_(empty, done(c, "w")), push(c, "w", "."), fraction(ext("width")))
        return subsec(body, done(c, "w"))

    int_item = c.seq(
        c.let("item", c.call("strtime_int_item", c.p("tm"), c.p("ext"), c.p("custom"))),
        c.ret(c.call("strtime_write_int", ext("flag"), ext("width"), v("item"), c.p("w"))),
    )
    str_item = c.seq(
        c.let("item", c.call("strtime_str_item", c.p("tm"), c.p("ext"), c.p("custom"))),
        c.ret(c.call("strtime_write_str", ext("flag"), c.get(v("item"), "case"), c.get(v("item"), "text"), c.p("w"))),
    )
    d = lambda: ext("directive")  # noqa: E731
    return c.seq(
        c.if_(_one_of(c, d, INT_DIRECTIVES), int_item),
        c.if_(_one_of(c, d, STR_DIRECTIVES), str_item),
        c.if_(c.eq(d(), byte(c, ".")), dot()),
        *_dispatch(c, OTHER_DIRECTIVES, other),
    )


# --- the format loops (jiff's `Formatter::format`) ---

LOOP_CALLS = ["text_len", "text_byte", "sink_push", "sink_len", "strtime_utf8_len", "strtime_extension_parse"]
LOOP_CALLS += ["strtime_directive"]


def _custom_text(c):
    """The format of the custom directive of `ext` (one of `CUSTOM_DIRECTIVES`) by the config's `Custom` and the
    `^` flag (jiff's `Custom` methods)."""
    ext = lambda f: c.get(c.v("ext"), f)  # noqa: E731
    upper = c.match(
        ext("flag"),
        [
            ("some", c.match(c.v("fl"), [(f, _yes(c) if f == "uppercase" else _no(c)) for f in FLAG_VARIANTS])),
            ("none", _no(c)),
        ],
        bind="fl",
    )

    def chain(kind):
        def text(ch):
            plain, uppercase = CUSTOM_FORMATS[kind][ch]
            if plain == uppercase:
                return c.text_k(plain)
            return c.if_(c.v("upper"), c.text_k(uppercase), c.text_k(plain))

        out = text(CUSTOM_DIRECTIVES[-1])
        for ch in reversed(CUSTOM_DIRECTIVES[:-1]):
            out = c.if_(c.eq(ext("directive"), byte(c, ch)), text(ch), out)
        return out

    kinds = c.match(c.get(c.p("config"), "custom"), [(k, chain(k)) for k in ["default", "posix"]])
    return [c.let("upper", upper), c.let("custom_fmt", kinds)]


def _format_loop(c, top):
    """jiff's `Formatter::format` of the parameter `fmt`: literal text copied (UTF-8 checked), each directive
    formatted; leniently (the config's `lenient`), a directive failing (or a malformed one) writes `%` and its bytes
    as literal text, after whatever it wrote before failing. `top`: the format's own loop, which formats the custom
    directives by their `Custom` format (`strtime_format_custom`); else a custom format's (`custom`, its directive)."""
    v = c.v
    lenient = lambda: c.get(c.p("config"), "lenient")  # noqa: E731
    custom = (lambda: k32(c, 0)) if top else (lambda: c.p("custom"))  # noqa: E731
    is_custom = lambda: _one_of(c, lambda: c.get(v("ext"), "directive"), CUSTOM_DIRECTIVES)  # noqa: E731

    def directive(result):
        args = (c.p("tm"), v("ext"), custom(), c.p("w"))
        return call_result(c, "strtime_directive", *args) if result else _w(c, c.call("strtime_directive", *args))

    def nested(result):
        args = (c.p("tm"), c.p("config"), v("custom_fmt"), c.get(v("ext"), "directive"), c.p("w"))
        call = (
            call_result(c, "strtime_format_custom", *args) if result else _w(c, c.call("strtime_format_custom", *args))
        )
        return (
            c.block("nested", *_custom_text(c), c.yield_("nested", call)) if result else c.seq(*_custom_text(c), call)
        )

    def dispatch(result):
        return c.if_(is_custom(), nested(result), directive(result)) if top else directive(result)

    catch = lambda: c.seq(push(c, "w", "%"), c.set(v("pos"), v("orig")))  # noqa: E731
    after = lambda: c.set(v("pos"), c.get(v("ext"), "pos"))  # noqa: E731
    strict = c.seq(c.let("ext", c.call("strtime_extension_parse", c.p("fmt"), v("pos"))), dispatch(False), after())
    parsed = c.seq(c.let("ext", v("xr")), c.match(dispatch(True), [("ok", after()), ("err", catch())], bind="dr"))
    leniently = c.match(
        call_result(c, "strtime_extension_parse", c.p("fmt"), v("pos")), [("ok", parsed), ("err", catch())], bind="xr"
    )
    percent = c.seq(
        _bump(c),
        c.if_(
            c.ge(v("pos"), v("len")),
            c.if_(lenient(), c.seq(push(c, "w", "%"), c.brk("fmt")), c.fail("strftime_unexpected_end_after_percent")),
        ),
        c.let("orig", v("pos")),
        c.if_(lenient(), leniently, strict),
    )
    copy = c.seq(
        c.let("i", k64(c, 0)),
        c.loop(
            "copy",
            c.if_(c.ge(v("i"), v("n")), c.brk("copy")),
            push(c, "w", _at(c, c.add(v("pos"), v("i")))),
            _bump(c, "i"),
        ),
        c.set(v("pos"), c.add(v("pos"), v("n"))),
    )
    # lenient: the maximal invalid prefix is U+FFFD
    replace = c.seq(*[push(c, "w", k32(c, b)) for b in "�".encode()], c.set(v("pos"), c.sub(v("pos"), v("n"))))
    unicode = c.seq(
        c.let("n", c.call("strtime_utf8_len", c.p("fmt"), v("pos"))),
        c.if_(
            c.gt(v("n"), k64(c, 0)),
            copy,
            c.if_(lenient(), replace, c.fail("strftime_invalid_utf8")),
        ),
    )
    literal = c.if_(c.lt(v("b"), k32(c, 0x80)), c.seq(push(c, "w", v("b")), _bump(c)), unicode)
    return c.seq(
        c.let("len", c.call("text_len", c.p("fmt"))),
        c.let("pos", k64(c, 0)),
        c.loop(
            "fmt",
            c.if_(c.ge(v("pos"), v("len")), c.brk("fmt")),
            c.let("b", _at(c, v("pos"))),
            c.if_(c.ne(v("b"), byte(c, "%")), literal, percent),
        ),
        done(c, "w"),
    )


@fn(
    "strtime_format_custom",
    [("tm", BDT), ("config", CONFIG), ("fmt", TEXT), ("custom", "i32"), ("w", SINK)],
    "i64",
    fallible=True,
    calls=LOOP_CALLS,
)
def strtime_format_custom(c):
    """A custom directive's format (`Custom::format_*`'s `format_with_config`): its failures name the directive
    `custom`. Its formats hold no custom directive."""
    return _format_loop(c, False)


@fn(
    "broken_down_time_format_with_config",
    [("tm", BDT), ("config", CONFIG), ("fmt", TEXT), ("w", SINK)],
    "i64",
    fallible=True,
    calls=LOOP_CALLS + ["strtime_format_custom"],
)
def broken_down_time_format_with_config(c):
    """`BrokenDownTime::format_with_config` (and `to_string_with_config`)."""
    return _format_loop(c, True)


def _formatter(name, params, tm, lenient, calls=()):
    """A format of the broken down time `tm(c)` with the default config (lenient: the types' `strftime`)."""

    @fn(
        name,
        params + [("w", SINK)],
        "i64",
        fallible=True,
        calls=["broken_down_time_format_with_config", "strtime_config_new"]
        + list(calls)
        + (["strtime_config_lenient"] if lenient else []),
    )
    def gen(c):
        config = c.call("strtime_config_new")
        if lenient:
            config = c.call("strtime_config_lenient", config, _yes(c))
        return c.ret(c.call("broken_down_time_format_with_config", tm(c), config, c.p("fmt"), c.p("w")))


# `BrokenDownTime::format` (and `to_string`), the module's `format`
_formatter("broken_down_time_format", [("tm", BDT), ("fmt", TEXT)], lambda c: c.p("tm"), False)
_formatter("strtime_format", [("fmt", TEXT), ("tm", BDT)], lambda c: c.p("tm"), False)
# the types' `strftime` (jiff's `Display` formats leniently)
for _type, _ty in [("date", DATE), ("time", TIME), ("datetime", DATETIME), ("timestamp", TS), ("zoned", ZONED)]:
    _formatter(
        _type + "_strftime",
        [(_type, _ty), ("fmt", TEXT)],
        lambda c, t=_type: c.call("broken_down_time_from_" + t, c.p(t)),
        True,
        calls=["broken_down_time_from_" + _type],
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def _d(y, mo, d):
    return {"year": y, "month": mo, "day": d}


def _t(h, mi, s, ns=0):
    return {"hour": h, "minute": mi, "second": s, "subsec_nanosecond": ns}


def _dt(d, t):
    return {"date": d, "time": t}


def _off(seconds):
    return {"seconds": seconds}


def _opt(value):
    return {"none": None} if value is None else {"some": value}


def bdt(**fields):
    """The JSON of a `broken_down_time` with the fields given (their values) and the others none."""
    assert set(fields) <= set(FIELD_TYPE), fields
    return {n: _opt(fields.get(n)) for n, _, _, _ in FIELDS}


# every directive alone (and those taking colons or a dot)
SPECS = list(DIRECTIVES) + [".f", ":z", "::z", ":::z", ":Q"]
F_ALL = "|".join("%" + s for s in SPECS)
FLAGS = "_0-^#"
F_FLAGS = ["|".join("%" + f + s for s in SPECS) for f in FLAGS]
F_WIDTHS = ["|".join("%" + str(w) + s for s in SPECS) for w in [3, 25]]
# the widest width (an integer's zeros clamped to 20, a negative one's spaces not), flags with widths, the dot's
# precision, `%f`/`%N` precisions
F_EXTRA = [
    "%255Y|%255s|%255d|%_255Y|%0255Y|%-255Y|%255f|%255N|%.255f|%255.f",
    "%_10Y|%-10Y|%010e|%^10a|%#10p|%_3C|%05s|%_4y|%_6j|%^#B|%#Z|%^Z|%#a|%#P|%^P",
    "%1f|%3f|%6f|%9f|%12f|%1N|%3N|%6N|%12N|%.1f|%.3f|%.6f|%.9f|%.12f|%5.3f|%.f|%3.f|%:.3f",
    "x%%y|%n|%t|é%Y→%m|%:Y|%::d|%:::e|%:%|%^%|%10%|%-n",
]
F_TYPED = [F_ALL] + F_FLAGS + F_WIDTHS + F_EXTRA

DATES = [
    _d(2024, 7, 14),
    _d(2024, 1, 1),
    _d(2023, 1, 1),
    _d(2020, 12, 31),
    _d(2021, 1, 3),
    _d(2026, 12, 28),
    _d(-42, 3, 5),
    _d(-9999, 1, 1),
    _d(9999, 12, 31),
    _d(0, 2, 29),
    _d(5, 11, 30),
    _d(-1, 12, 31),
    _d(-100, 10, 4),
]
TIMES = [
    _t(0, 0, 0),
    _t(12, 0, 0),
    _t(23, 59, 59, 999_999_999),
    _t(1, 2, 3, 500_000_000),
    _t(13, 7, 8, 123_000),
    _t(11, 59, 59, 1),
    _t(9, 5, 7, 120),
]
DATETIMES = [
    _dt(_d(2024, 7, 14), _t(16, 30, 9, 123_456_789)),
    _dt(_d(5, 1, 1), _t(0, 0, 0)),
    _dt(_d(-42, 12, 31), _t(12, 5, 6, 1000)),
    _dt(_d(9999, 12, 31), _t(23, 59, 59, 999_999_999)),
    _dt(_d(-9999, 1, 1), _t(0, 0, 0)),
    _dt(_d(2021, 1, 3), _t(7, 8, 9, 10)),
]
STAMPS = [
    _ts(0),
    _ts(-1, -1),
    _ts(UNIX_EPOCH_SECONDS_MIN),
    _ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    _ts(1_700_000_000, 123_456_789),
    _ts(-1_577_923_200, 5),
]
# offsets with minutes and seconds, the widest ones
OFFSETS = [19800, -5415, 93599, -93599, 45, -3600]
ZONEDS = [
    zoned(_ts(_utc(2024, 7, 14, 16, 30, 9), 5), NY),
    zoned(_ts(_utc(2024, 1, 14, 16, 30)), NY),
    zoned(_ts(_utc(2024, 1, 14, 16, 30)), LORD_HOWE),
    zoned(_ts(_utc(2024, 7, 14)), LORD_HOWE),
    zoned(_ts(_utc(2024, 7, 14, 3)), EST),
    zoned(_ts(_utc(2024, 1, 14, 3)), EST),
    zoned(_ts(0), UTC),
    zoned(_ts(_utc(1850, 1, 1)), NY),
    *[zoned(_ts(_utc(2024, 7, 14, 1, 2, 3), 400), fixed(o)) for o in OFFSETS],
]

for _f in F_TYPED:
    for _x in DATES:
        case("date_strftime", _x, _f)
    for _x in TIMES:
        case("time_strftime", _x, _f)
    for _x in DATETIMES:
        case("datetime_strftime", _x, _f)
    for _x in STAMPS:
        case("timestamp_strftime", _x, _f)
for _f in [F_ALL, F_FLAGS[3], F_FLAGS[4], F_WIDTHS[1], F_EXTRA[0], F_EXTRA[1]]:
    for _x in ZONEDS:
        case("zoned_strftime", _x, _f)

# broken down times holding some fields (the printer's fallbacks on `to_date`/`to_timestamp`, and their errors)
NY_TZ = NY
PARTIAL = [
    bdt(),
    bdt(year=2024),
    bdt(year=-42),
    bdt(year=2024, day_of_year=60),
    bdt(year=2023, day_of_year=366),
    bdt(year=2023, week_sun=0, weekday="saturday"),
    bdt(year=2023, week_sun=0, weekday="sunday"),
    bdt(year=2024, week_sun=10, weekday="wednesday"),
    bdt(year=2024, week_sun=0, weekday="sunday"),
    bdt(year=2024, week_mon=0, weekday="sunday"),
    bdt(year=2024, week_mon=0, weekday="monday"),
    bdt(year=2024, week_mon=53, weekday="tuesday"),
    bdt(year=2023, week_mon=53, weekday="sunday"),
    bdt(year=9999, week_mon=53, weekday="sunday"),
    bdt(iso_week_year=2020, iso_week=53, weekday="friday"),
    bdt(year=2021, iso_week_year=2020, iso_week=53, weekday="friday"),
    bdt(iso_week_year=2021, iso_week=53, weekday="friday"),
    bdt(iso_week_year=-9999, iso_week=1, weekday="monday"),
    bdt(weekday="thursday"),
    bdt(year=2024, month=7, day=14, weekday="monday"),
    bdt(year=2024, month=7, day=14, weekday="sunday"),
    bdt(year=2023, month=2, day=29),
    bdt(month=7, day=14),
    bdt(year=2024, month=7),
    bdt(year=2024, month=7, day=14, day_of_year=1, week_sun=3, week_mon=4, iso_week=9, iso_week_year=1999),
    bdt(hour=16),
    bdt(hour=0),
    bdt(hour=12, minute=0),
    bdt(hour=4, meridiem="am"),
    bdt(hour=16, meridiem="pm"),
    bdt(meridiem="pm"),
    bdt(hour=1, minute=2),
    bdt(minute=5),
    bdt(hour=1, second=5),
    bdt(hour=1, minute=2, subsec=5),
    bdt(hour=1, minute=2, second=3, subsec=0),
    bdt(hour=1, minute=2, second=3, subsec=5000),
    bdt(subsec=7),
    bdt(second=7),
    bdt(offset=_off(-18000)),
    bdt(offset=_off(-5415)),
    bdt(offset=_off(0)),
    bdt(iana="America/New_York"),
    bdt(iana="Etc/Unknown", offset=_off(3600)),
    bdt(timestamp=_ts(1_700_000_000, 5)),
    bdt(timestamp=_ts(-1, -1), offset=_off(3600), year=2024),
    bdt(year=2024, month=7, day=14, hour=16, minute=30, second=9, subsec=0, offset=_off(3600)),
    bdt(year=2024, month=7, day=14, offset=_off(3600)),
    bdt(year=9999, month=12, day=31, hour=23, minute=59, second=59, offset=_off(-93599)),
    bdt(year=-9999, month=1, day=1, hour=0, minute=0, second=0, offset=_off(93599)),
    bdt(year=-42, month=3, day=5, hour=13, minute=7, second=1),
    bdt(year=2024, month=7, day=14, hour=16, minute=30, tz=NY_TZ),
    bdt(year=2024, month=7, day=14, hour=16, minute=30, offset=_off(-14400), tz=NY_TZ),
    bdt(timestamp=_ts(_utc(2024, 1, 14, 3)), tz=EST),
    bdt(timestamp=_ts(_utc(2024, 1, 14, 3)), tz=fixed(-5415)),
    bdt(timestamp=_ts(_utc(2024, 1, 14, 3)), tz=UTC),
]
LENIENT = {"custom": "default", "lenient": True}
POSIX_LENIENT = {"custom": "posix", "lenient": True}
STRICT = {"custom": "default", "lenient": False}
POSIX = {"custom": "posix", "lenient": False}
for _x in PARTIAL:
    for _cf in [LENIENT, POSIX_LENIENT]:
        case("broken_down_time_format_with_config", _x, _cf, F_ALL)
    case("broken_down_time_format_with_config", _x, LENIENT, "%D|%F|%R|%T|%^c|%^r")

# strict: every directive alone on an empty broken down time, a date's, a time's and a timestamp's (each
# requirement's failure, inside a custom directive the custom failure)
FULL = bdt(
    year=2024,
    month=7,
    day=14,
    hour=16,
    minute=30,
    second=9,
    subsec=123_456_789,
    offset=_off(-14400),
    meridiem="pm",
    iana="America/New_York",
)
for _x in [bdt(), bdt(year=2024, month=7, day=14), bdt(hour=16, minute=30, second=9), bdt(timestamp=_ts(5)), FULL]:
    for _s in SPECS:
        case("broken_down_time_format", _x, "%" + _s)
for _x in [bdt(), bdt(year=2024, month=7, day=14), bdt(hour=16, minute=30, second=9), FULL]:
    for _cf in [STRICT, POSIX]:
        for _s in ["c", "x", "X", "r", "^c", "^r", "#c", "_c", "5x"]:
            case("broken_down_time_format_with_config", _x, _cf, "<%" + _s + ">")
for _x in [bdt(year=2024, month=7, day=14, hour=16, minute=30, tz=NY_TZ), bdt(timestamp=_ts(5), tz=NY_TZ)]:
    case("broken_down_time_format", _x, "%Z")
    case("broken_down_time_format", _x, "%s|%Z")
for _s in ["%f", "%N", "%5f", "%5N", "%.f", "%.5f"]:
    case("broken_down_time_format", bdt(subsec=0), _s)
    case("broken_down_time_format", bdt(subsec=999_999_999), _s)
for _s in ["%00f", "%0N", "%00N", "%.0f", "%0.0f", "%_0f"]:
    case("broken_down_time_format", FULL, _s)
    case("broken_down_time_format_with_config", FULL, LENIENT, "a" + _s + "b")

# format strings: malformed ones (strict: the error; lenient: `%` and the rest as literal text)
BAD_FORMATS = [
    "%",
    "abc%",
    "%_",
    "%0",
    "%-",
    "%^",
    "%#",
    "%5",
    "%_5",
    "%10",
    "%:",
    "%::",
    "%:::",
    "%5:",
    "%::Q",
    "%:::Q",
    "%::::z",
    "%:5z",
    "%.",
    "%.5",
    "%.x",
    "%.5x",
    "%5.",
    "%.:f",
    "%+",
    "%é",
    "%E",
    "%i",
    "%_-Y",
    "%^^a",
    "%256Y",
    "%999Y",
    "%9223372036854775807Y",
    "%9223372036854775808Y",
    "%99999999999999999999Y",
    "%.256f",
    "%.99999999999999999999f",
    "a%Yb%Qc%",
]
for _f in BAD_FORMATS:
    case("broken_down_time_format", FULL, _f)
    case("broken_down_time_format_with_config", FULL, LENIENT, _f)
    case("broken_down_time_format_with_config", bdt(), POSIX_LENIENT, _f + "|%Y")
for _f in ["", "plain text", "é→✓", "%%", "%Y-%m-%dT%H:%M:%S%.f%:z", "%A, %B %-d, %Y at %-I:%M %p (%Q)"]:
    case("broken_down_time_format", FULL, _f)
    case("strtime_format", _f, FULL)
case("strtime_format", "%Y|%c", bdt(year=2024))
case("strtime_format", "%Y|%X", bdt(year=2024))

# --- BrokenDownTime: construction, accessors, setters, conversions ---

case("broken_down_time_default")
for _x in TIMES[:4]:
    case("meridiem_from_time", _x)
for _x in DATES[:4]:
    case("broken_down_time_from_date", _x)
for _x in TIMES:
    case("broken_down_time_from_time", _x)
for _x in DATETIMES:
    case("broken_down_time_from_datetime", _x)
for _x in [
    {"year": 2020, "week": 53, "weekday": "friday"},
    {"year": -9999, "week": 1, "weekday": "monday"},
    {"year": 9999, "week": 52, "weekday": "friday"},
]:
    case("broken_down_time_from_iso_week_date", _x)
for _x in STAMPS:
    case("broken_down_time_from_timestamp", _x)
for _x in ZONEDS[:8] + ZONEDS[8:10]:
    case("broken_down_time_from_zoned", _x)

EVERY = bdt(
    year=2024,
    month=7,
    day=14,
    day_of_year=196,
    iso_week_year=2024,
    iso_week=28,
    week_sun=28,
    week_mon=27,
    hour=16,
    minute=30,
    second=9,
    subsec=5,
    offset=_off(-14400),
    weekday="sunday",
    meridiem="pm",
    timestamp=_ts(1_720_989_009, 5),
    iana="America/New_York",
)
for _field, _ty, _name, _bound in FIELDS:
    if _name is not None:
        case("broken_down_time_" + _name, EVERY)
        case("broken_down_time_" + _name, bdt())

# setters: in range, out of range (both ends), none; the hour on a meridiem and the meridiem on an hour
for _field, _ty, _name, _bound in FIELDS:
    if _name is None or _field in ("hour", "meridiem"):
        continue
    if _bound is not None:
        (_b,) = [b for b in spec.BOUNDS if b.name == _bound]
        values = [_b.min, _b.max, _b.min - 1, _b.max + 1, None]
    else:
        values = {
            "offset": [_off(-93599), _off(93599), _off(0), None],
            "weekday": ["monday", "sunday", None],
            "timestamp": [_ts(UNIX_EPOCH_SECONDS_MIN), _ts(-1, -1), None],
            "iana": ["Europe/Paris", "", None],
        }[_field]
    for _v in values:
        case("broken_down_time_set_" + _name, bdt(), _opt(_v))
        case("broken_down_time_set_" + _name, EVERY, _opt(_v))
for _v in [0, 4, 11, 12, 16, 23, -1, 24, None]:
    for _m in [None, "am", "pm"]:
        case("broken_down_time_set_hour", bdt(meridiem=_m) if _m else bdt(), _opt(_v))
for _h in [None, 0, 4, 12, 16, 23]:
    for _m in [None, "am", "pm"]:
        _base = bdt(hour=_h) if _h is not None else bdt()
        case("broken_down_time_set_meridiem", _base, _opt(_m))
case("broken_down_time_set_meridiem", bdt(hour=16, meridiem="pm"), _opt(None))
case("broken_down_time_set_meridiem", bdt(hour=4, meridiem="am"), _opt("pm"))

for _x in PARTIAL + [EVERY, FULL]:
    case("broken_down_time_to_date", _x)
    case("broken_down_time_to_datetime", _x)
    case("broken_down_time_to_timestamp", _x)
for _x in PARTIAL[25:39] + [EVERY, bdt(hour=23, minute=59, second=59, subsec=999_999_999)]:
    case("broken_down_time_to_time", _x)

# --- Config ---

case("strtime_config_new")
for _cf in [STRICT, POSIX, LENIENT, POSIX_LENIENT]:
    for _c in ["default", "posix"]:
        case("strtime_config_custom", _cf, _c)
    for _yes_ in [True, False]:
        case("strtime_config_lenient", _cf, _yes_)

# --- the oracle (oracle.py) ---

_S = "jiff::fmt::strtime::"
_MERIDIEM_RS = {"am": _S + "Meridiem::AM", "pm": _S + "Meridiem::PM"}
_CUSTOM_RS = {"default": _S + "DefaultCustom::new()", "posix": _S + "PosixCustom::new()"}


def _rust_opt(ty, value):
    """The Rust `Option` of an option field's JSON value."""
    from .oracle import rust_str

    if "none" in value:
        return "None"
    v, inner = value["some"], option_inner(ty)
    if inner in ("i8", "i16", "i32"):
        return "Some({})".format(v)
    rust = {
        OFFSET: lambda: "jiff::tz::Offset::from_seconds({}).unwrap()".format(v["seconds"]),
        WEEKDAY: lambda: "jiff::civil::Weekday::" + v.capitalize(),
        MERIDIEM: lambda: _MERIDIEM_RS[v],
        TS: lambda: "jiff::Timestamp::new({}, {}).unwrap()".format(v["second"], v["nanosecond"]),
        TEXT: lambda: rust_str(v) + ".to_string()",
    }[inner]
    return "Some(" + rust() + ")"


def _rust_bdt(t):
    """`Bt` (the broken down time and its time zone's JSON) of a `broken_down_time`: every field set (the meridiem
    last: its JSON hour is the one it adjusts to), from a zoned datetime's when its time zone is set (jiff sets it in
    `From<&Zoned>` alone)."""
    from .oracle import rust_str

    tz = t["tz"]
    if "some" in tz:
        start = _S + "BrokenDownTime::from(&jiff::Zoned::new(jiff::Timestamp::UNIX_EPOCH, {}))".format(
            _rust_reg_tz(tz["some"])
        )
        tz_rs = "Some({}.to_string())".format(rust_str(_tz_json(tz["some"])))
    else:
        start, tz_rs = _S + "BrokenDownTime::default()", "None"
    m, h = t["meridiem"], t["hour"]
    if "some" in m and "some" in h:
        assert h["some"] % 12 + (12 if m["some"] == "pm" else 0) == h["some"], t
    sets = ["t.set_meridiem(None);"]
    for name, ty, jname, bound in FIELDS:
        if jname is not None and name != "meridiem":
            sets.append("t.set_{}({}){};".format(jname, _rust_opt(ty, t[name]), ".unwrap()" if bound else ""))
    sets.append("t.set_meridiem({});".format(_rust_opt(O_MERIDIEM, m)))
    return "Bt({{ let mut t = {}; {} t }}, {})".format(start, " ".join(sets), tz_rs)


def _rust_config(cf):
    return _S + "Config::new().custom({}).lenient({})".format(
        _CUSTOM_RS[cf["custom"]], "true" if cf["lenient"] else "false"
    )


_BT = "Bt(" + _S + "BrokenDownTime::from({0}), None)"
_STRFTIME = "Ok::<String, jiff::Error>({{{0}0}}.strftime({{a1}}).to_string())"

ORACLE = {
    "broken_down_time_default": "Bt(" + _S + "BrokenDownTime::default(), None)",
    "meridiem_from_time": _S + "Meridiem::from({T0})",
    "broken_down_time_from_date": _BT.format("{D0}"),
    "broken_down_time_from_time": _BT.format("{T0}"),
    "broken_down_time_from_datetime": _BT.format("{DT0}"),
    "broken_down_time_from_iso_week_date": _BT.format("{I0}"),
    "broken_down_time_from_timestamp": _BT.format("{T0}"),
    "broken_down_time_from_zoned": "{{ let z = {ZD0}; Bt("
    + _S
    + "BrokenDownTime::from(&z), Some(tz_json(z.time_zone()))) }}",
    "broken_down_time_to_date": "{BT0}.0.to_date()",
    "broken_down_time_to_time": "{BT0}.0.to_time()",
    "broken_down_time_to_datetime": "{BT0}.0.to_datetime()",
    "broken_down_time_to_timestamp": "{BT0}.0.to_timestamp()",
    "strtime_config_new": "CfOut(" + _S + "Config::new())",
    "strtime_config_custom": "CfOut({CF0}.custom({CU1}))",
    "strtime_config_lenient": "CfOut({CF0}.lenient({a1}))",
    "broken_down_time_format": "{BT0}.0.to_string({a1})",
    "broken_down_time_format_with_config": "{BT0}.0.to_string_with_config(&{CF1}, {a2})",
    "strtime_format": _S + "format({a0}, {BT1}.0)",
    "date_strftime": _STRFTIME.format("D"),
    "time_strftime": _STRFTIME.format("T"),
    "datetime_strftime": _STRFTIME.format("DT"),
    "timestamp_strftime": _STRFTIME.format("T"),
    "zoned_strftime": _STRFTIME.format("ZD"),
}
for _field, _ty, _name, _bound in FIELDS:
    if _name is None:
        continue
    ORACLE["broken_down_time_" + _name] = (
        "{BT0}.0." + _name + "()" + (".map(|s| s.to_string())" if _ty == O_TEXT else "")
    )
    if _bound is not None:
        ORACLE["broken_down_time_set_" + _name] = "{{ let mut b = {BT0}; b.0.set_" + _name + "({OP1}).map(|_| b) }}"
    else:
        ORACLE["broken_down_time_set_" + _name] = "{{ let mut b = {BT0}; b.0.set_" + _name + "({OP1}); b }}"

ORACLE_ARGS = {
    BDT: ("BT", _rust_bdt),
    CONFIG: ("CF", _rust_config),
    **{ty: ("OP", lambda v, ty=ty: _rust_opt(ty, v)) for ty in [O_I8, O_I32, O_OFFSET, O_WEEKDAY, O_MERIDIEM]},
    **{ty: ("OP", lambda v, ty=ty: _rust_opt(ty, v)) for ty in [O_TS, O_TEXT]},
}

ORACLE_ENUM_ARGS = {CUSTOM: ("CU", _CUSTOM_RS)}


def _bt_out_rs():
    """`Bt`'s `Out`: every field by its accessor, the time zone (no accessor) by the JSON carried."""
    parts, args = [], []
    for name, ty, jname, _ in FIELDS:
        parts.append('\\"{}\\":{{}}'.format(name))
        args.append("tz" if name == "tz" else "t.{}().out()".format(jname))
    return (
        "impl Out for Bt {\n    fn out(&self) -> String {\n        let t = &self.0;\n"
        '        let tz = match &self.1 { Some(j) => format!("{{\\"some\\":{}}}", j), '
        'None => "{\\"none\\":null}".to_string() };\n'
        '        format!("{{' + ",".join(parts) + '}}", ' + ", ".join(args) + ")\n    }\n}\n"
    )


# `Bt`: a broken down time and the JSON of its time zone (jiff's has no accessor); `CfOut`: a config (its fields
# read from `Debug`); `Meridiem`.
ORACLE_OUT = r"""
struct Bt(jiff::fmt::strtime::BrokenDownTime, Option<String>);

struct CfOut<C>(jiff::fmt::strtime::Config<C>);

impl<C: std::fmt::Debug> Out for CfOut<C> {
    fn out(&self) -> String {
        let d = format!("{:?}", self.0);
        let custom = if d.contains("PosixCustom") { "posix" } else { "default" };
        format!("{{\"custom\":\"{}\",\"lenient\":{}}}", custom, d.contains("lenient: true"))
    }
}

impl Out for jiff::fmt::strtime::Meridiem {
    fn out(&self) -> String {
        match self {
            jiff::fmt::strtime::Meridiem::AM => "\"am\"".to_string(),
            jiff::fmt::strtime::Meridiem::PM => "\"pm\"".to_string(),
        }
    }
}
""" + _bt_out_rs()

# --- the oracle's error mapping (oracle.error_of) ---

_REQUIREMENTS = {
    "requires date to format": "requires_date",
    "requires instant (a timestamp or a date, time and offset)": "requires_instant",
    "requires time zone offset": "requires_offset",
    "requires time to format": "requires_time",
    "requires IANA time zone identifier": "requires_time_zone",
    "requires IANA time zone identifier or time zone offset, but neither were present": (
        "requires_time_zone_or_offset"
    ),
    "zero precision with %f is not allowed": "zero_precision_float",
    "zero precision with %N is not allowed": "zero_precision_nano",
}
_MISSING = "(cannot have smaller time units with bigger time units missing)"
_FIXED_ERRORS = {
    "expected to find specifier directive after colons, but found end of format string": (
        "strftime_expected_directive_after_colons"
    ),
    "expected to find specifier directive after parsed width, but found end of format string": (
        "strftime_expected_directive_after_width"
    ),
    "parsed width is too big, max is 255": "strftime_range_width",
    "invalid format string, expected directive after `%.`": "strftime_unexpected_end_after_dot",
    "invalid format string, expected byte after `%`, but found end of format string": (
        "strftime_unexpected_end_after_percent"
    ),
    "invalid format string, it must be valid UTF-8": "strftime_invalid_utf8",
    "offset required to parse timestamp": "strtime_required_offset_for_timestamp",
    "a month/day, day-of-year or week date must be present to create a date, but none were found": (
        "strtime_required_some_day_for_date"
    ),
    "year required to parse date": "strtime_required_year_for_date",
    **{
        "parsing format did not include {} directive, but did include {} directive {}".format(big, small, _MISSING): (
            "strtime_missing_time_{}_for_{}".format(big, variant)
        )
        for big, small, variant in [
            ("hour", "fractional second", "fractional"),
            ("hour", "minute", "minute"),
            ("hour", "second", "second"),
            ("minute", "fractional second", "fractional"),
            ("minute", "second", "second"),
            ("second", "fractional second", "fractional"),
        ]
    },
}
# the contexts returning the error they wrap (see the module docs)
_CONTEXTS = [
    "invalid date: ",
    "invalid ISO 8601 week date: ",
    "date required to parse datetime: ",
    "time required to parse datetime: ",
    "datetime required to parse timestamp: ",
    "parsed datetime and offset, but combining them into a zoned datetime is outside Jiff's supported timestamp "
    "range: ",
]
_FAILED_STRFTIME = "strftime formatting failed: "
_FAILED_WIDTH = "failed to parse conversion specifier width: "


def _failure(text):
    """The `strftime_failure` of `%<colons><directive> failed: <requirement>`."""
    assert text.startswith("%"), text
    colons = len(text) - len(text[1:].lstrip(":")) - 1
    directive, rest = text[1 + colons :].split(" failed: ", 1)
    return {"directive": _byte_of(directive), "colons": colons, "requirement": _REQUIREMENTS[rest]}


def oracle_error(text):
    """The `[variant, payload]` of a strftime (or a broken down time's conversion) error's text, or None for another
    error's."""
    from .oracle import error_of

    if text.startswith(_FAILED_STRFTIME):
        text = text[len(_FAILED_STRFTIME) :]
        if text.startswith("%") and " failed: " + _FAILED_STRFTIME in text:
            head, inner = text.split(" failed: " + _FAILED_STRFTIME, 1)
            assert len(head) == 2, text
            return ["strftime_custom_failure", {"custom": _byte_of(head[1]), "failure": _failure(inner)}]
        if text.startswith("%") and " failed: " in text:
            return ["strftime_directive_failure", _failure(text)]
        if text in _FIXED_ERRORS:
            return [_FIXED_ERRORS[text], None]
        if text.startswith(_FAILED_WIDTH):
            return ["strftime_failed_width", None]
        found = _payload_error(text)
        assert found is not None, text
        return found
    for prefix in _CONTEXTS:
        if text.startswith(prefix):
            return error_of(text[len(prefix) :])
    if text in _FIXED_ERRORS:
        return [_FIXED_ERRORS[text], None]
    return _payload_error(text)


def _payload_error(text):
    m = _between(text, "invalid number of `:` in `%", "` directive")
    if m is not None:
        return ["strftime_colon_count", _byte_of(m[0])]
    m = _between(text, "expected to find specifier directive after flag `", "`, but found end of format string")
    if m is not None:
        return ["strftime_expected_directive_after_flag", _byte_of(m[0])]
    m = _between(text, "found unrecognized specifier directive `", "` following `%.`")
    if m is not None:
        return ["strftime_unknown_directive_after_dot", _byte_of(m[0])]
    m = _between(text, "found unrecognized specifier directive `", "`")
    if m is not None:
        return ["strftime_unknown_directive", _byte_of(m[0])]
    for kind in ["monday", "sunday"]:
        m = _between(text, "weekday `", "` is not valid for " + kind.capitalize() + " based week number")
        if m is not None:
            return ["strtime_invalid_weekday_" + kind, m[0].lower()]
    m = _between(text, "parsed weekday `", "` does not match weekday `", "` from parsed date")
    if m is not None:
        return ["strtime_mismatch_weekday", {"parsed": m[0].lower(), "got": m[1].lower()}]
    return None
