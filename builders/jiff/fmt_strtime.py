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

The printers are fallible printers (their public form returns the printed string in `result_text`):
`broken_down_time_format` (also `to_string`), `broken_down_time_format_with_config` (also `to_string_with_config`),
`strtime_format` (the module's `format` of a broken down time: a caller converts with `from_*`), and the types'
`strftime` (`date_strftime`, `time_strftime`, `datetime_strftime`, `timestamp_strftime`, `zoned_strftime`), which
format leniently, as jiff's `Display` does (it returns `fmt::Result`: an error is possible in its signature alone).

Errors: jiff's `FailedStrftime` context wraps every format error: the function names it. A format string's errors
are a variant each (`strftime_<kind>`, found by `strtime_extension_parse` before anything is written); a directive
lacking what it formats fails `strftime_directive_failure` (jiff's `DirectiveFailure` context: the directive byte
jiff names, which is `H` for `%I` and `b` for `%h`, the colons, and the error it wraps, `strftime_failure_cause`:
the requirement, jiff's `FormatError`; or, for `%c`, `%x`, `%X` and `%r`, `failed_strftime`, the `FailedStrftime` of
their format's own directive failure, `strftime_failure`: jiff's chain `%c failed: strftime formatting failed: %Y
failed: ...`). The conversions' errors are `strtime_<kind>`; their
contexts (`InvalidDate`, `InvalidISOWeekDate`, `RequiredDateForDateTime`, `RequiredTimeForDateTime`,
`RequiredDateTimeForTimestamp`, `RangeTimestamp`) return the error they wrap (its variant tells them apart).

Not produced, as jiff can't on these paths: `DirectiveFailureDot` (`%.f` never fails) and a write's failure (a sink
takes every byte). Format strings are the target's strings, valid UTF-8 on dynamic and js: `strftime_invalid_utf8`
and the lenient replacement character are reachable on llvm alone (no case: a case's text is a JSON
string)."""

from . import spec
from .civil import DATE, DATETIME, ISO_WEEK_DATE, TIME, WEEKDAY, WEEKDAYS
from .fmt_rfc2822 import _between
from .fmt_util import byte_of
from .offset import OFFSET
from .spec import (
    I64_MAX,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    enum,
    error,
    function,
    option,
    option_inner,
)
from .spec import case_timestamp, case_utc
from .spec import ref_, struct
from .text import SINK, TEXT, byte, done, push
from .timestamp import TIMESTAMP
from .tz import TIME_ZONE, UTC, fixed
from .tz import _json as _tz_json
from .zoned import EST, LORD_HOWE, NEW_YORK, ZONED_REF, _rust_registered_tz, zoned

OPTION_I8, OPTION_I16, OPTION_I32 = option("i8"), option("i16"), option("i32")
OPTION_OFFSET, OPTION_WEEKDAY, OPTION_TIMESTAMP, OPTION_TZ, OPTION_TEXT, OPTION_DATE = (
    option(OFFSET),
    option(WEEKDAY),
    option(TIMESTAMP),
    option(TIME_ZONE),
    option(TEXT),
    option(DATE),
)
MERIDIEM = enum("meridiem", "am", "pm")
OPTION_MERIDIEM = option(MERIDIEM)
CUSTOM = enum("strtime_custom", "default", "posix")
CONFIG = struct("strtime_config", ("custom", CUSTOM), ("lenient", "bool"))

# (field, type, jiff's accessor name, the bound its setter checks, or None)
FIELDS = [
    ("year", OPTION_I16, "year", "year"),
    ("month", OPTION_I8, "month", "month"),
    ("day", OPTION_I8, "day", "day"),
    ("day_of_year", OPTION_I16, "day_of_year", "day_of_year"),
    ("iso_week_year", OPTION_I16, "iso_week_year", "iso_year"),
    ("iso_week", OPTION_I8, "iso_week", "iso_week"),
    ("week_sun", OPTION_I8, "sunday_based_week", "week_num"),
    ("week_mon", OPTION_I8, "monday_based_week", "week_num"),
    ("hour", OPTION_I8, "hour", "hour"),
    ("minute", OPTION_I8, "minute", "minute"),
    ("second", OPTION_I8, "second", "second"),
    ("subsec", OPTION_I32, "subsec_nanosecond", "subsec_nanosecond"),
    ("offset", OPTION_OFFSET, "offset", None),
    ("weekday", OPTION_WEEKDAY, "weekday", None),
    ("meridiem", OPTION_MERIDIEM, "meridiem", None),
    ("timestamp", OPTION_TIMESTAMP, "timestamp", None),
    ("tz", OPTION_TZ, None, None),
    ("iana", OPTION_TEXT, "iana_time_zone", None),
]
BROKEN_DOWN_TIME = struct("broken_down_time", *[(name, type_) for name, type_, _, _ in FIELDS])
# a borrowed broken down time (jiff's `&BrokenDownTime`, `&self`): what reads one takes; a setter takes and returns
# one (jiff's `&mut self`)
BROKEN_DOWN_TIME_REF = ref_(BROKEN_DOWN_TIME)
FIELD_TYPE = {name: type_ for name, type_, _, _ in FIELDS}

# the format string's extension of a directive (jiff's `Extension`), the directive and the position after it (after
# the `f` of `%.f`, whose width is the one after the dot)
FLAG = enum("strtime_flag", "pad_space", "pad_zero", "no_pad", "uppercase", "swapcase")
OPTION_FLAG = option(FLAG)
EXTENSION = struct(
    "strtime_extension",
    ("flag", OPTION_FLAG),
    ("width", OPTION_I16),
    ("colons", "i8"),
    ("directive", "i32"),
    ("position", "i64"),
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
# jiff's `DirectiveFailure { directive, colons }` context and the error it wraps: a directive's `FormatError`, or (a
# custom directive's) the `FailedStrftime` of its format's own directive failure, which wraps a `FormatError`
FAILURE = struct("strftime_failure", ("directive", "i32"), ("colons", "i8"), ("requirement", REQUIREMENT))
CAUSE = enum("strftime_failure_cause", ("format", REQUIREMENT), ("failed_strftime", FAILURE))
DIRECTIVE_FAILURE = struct("strftime_directive_failure", ("directive", "i32"), ("colons", "i8"), ("cause", CAUSE))
WEEKDAY_MISMATCH = struct("strtime_weekday_mismatch", ("parsed", WEEKDAY), ("got", WEEKDAY))

error("strftime_colon_count", "i32")
error("strftime_directive_failure", DIRECTIVE_FAILURE)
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

WEEKDAY_FULL = {weekday: weekday.capitalize() for weekday in WEEKDAYS}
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


def _no(context):
    return context.constant(False, "bool")


def _yes(context):
    return context.constant(True, "bool")


def _broken_down_time_field(context, field):
    return context.get(context.parameter("tm"), field)


def _new_broken_down_time(context, **fields):
    """A `broken_down_time` with the fields given (expressions, the options' values) and the others none."""
    out = {}
    for name, type_, _, _ in FIELDS:
        out[name] = context.some(type_, fields[name]) if name in fields else context.none(type_)
    return context.new(BROKEN_DOWN_TIME, **out)


def _keep(context, **fields):
    """The parameter `tm` with the fields given (option expressions) replaced."""
    return context.new(
        BROKEN_DOWN_TIME,
        **{
            name: fields[name] if name in fields else _broken_down_time_field(context, name) for name, _, _, _ in FIELDS
        },
    )


def _adjust(context, meridiem, hour):
    """`Meridiem::adjust_hour`: the hour `hour()` (an i8 thunk) on the meridiem `meridiem` (an expression)."""

    def twelve():
        return context.remainder(hour(), context.constant_i8(12))

    return context.match(meridiem, [("am", twelve()), ("pm", context.add(twelve(), context.constant_i8(12)))])


# --- BrokenDownTime: construction, accessors, setters ---


@function("broken_down_time_default", [], BROKEN_DOWN_TIME)
def broken_down_time_default(context):
    """`BrokenDownTime::default()`: every field absent."""
    return context.return_(_new_broken_down_time(context))


@function("meridiem_from_time", [("time", TIME)], MERIDIEM)
def meridiem_from_time(context):
    """`Meridiem::from(Time)`: AM before noon."""
    return context.return_(
        context.if_(
            context.less(context.get(context.parameter("time"), "hour"), context.constant_i8(12)),
            context.enum(MERIDIEM, "am"),
            context.enum(MERIDIEM, "pm"),
        )
    )


def _time_fields(context, time):
    """The fields of `From<Time>` from the time `time()` (a thunk)."""
    return {
        "hour": context.get(time(), "hour"),
        "minute": context.get(time(), "minute"),
        "second": context.get(time(), "second"),
        "subsec": context.get(time(), "subsec_nanosecond"),
        "meridiem": context.call("meridiem_from_time", time()),
    }


def _date_fields(context, date):
    return {
        "year": context.get(date(), "year"),
        "month": context.get(date(), "month"),
        "day": context.get(date(), "day"),
    }


def _datetime_fields(context, datetime):
    return {
        **_date_fields(context, lambda: context.get(datetime(), "date")),
        **_time_fields(context, lambda: context.get(datetime(), "time")),
    }


@function("broken_down_time_from_date", [("date", DATE)], BROKEN_DOWN_TIME)
def broken_down_time_from_date(context):
    return context.return_(_new_broken_down_time(context, **_date_fields(context, lambda: context.parameter("date"))))


@function("broken_down_time_from_time", [("time", TIME)], BROKEN_DOWN_TIME, calls=["meridiem_from_time"])
def broken_down_time_from_time(context):
    return context.return_(_new_broken_down_time(context, **_time_fields(context, lambda: context.parameter("time"))))


@function("broken_down_time_from_datetime", [("datetime", DATETIME)], BROKEN_DOWN_TIME, calls=["meridiem_from_time"])
def broken_down_time_from_datetime(context):
    return context.return_(
        _new_broken_down_time(context, **_datetime_fields(context, lambda: context.parameter("datetime")))
    )


@function("broken_down_time_from_iso_week_date", [("iso_week_date", ISO_WEEK_DATE)], BROKEN_DOWN_TIME)
def broken_down_time_from_iso_week_date(context):
    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    return context.return_(
        _new_broken_down_time(
            context, iso_week_year=iso_field("year"), iso_week=iso_field("week"), weekday=iso_field("weekday")
        )
    )


@function(
    "broken_down_time_from_timestamp",
    [("timestamp", TIMESTAMP)],
    BROKEN_DOWN_TIME,
    calls=["meridiem_from_time", "offset_to_datetime", "offset_utc"],
)
def broken_down_time_from_timestamp(context):
    """`From<Timestamp>`: the civil datetime in UTC, the UTC offset and the timestamp."""
    fields = _datetime_fields(context, lambda: context.use("datetime"))
    return context.sequence(
        context.let(
            "datetime", context.call("offset_to_datetime", context.call("offset_utc"), context.parameter("timestamp"))
        ),
        context.return_(
            _new_broken_down_time(
                context, **fields, offset=context.call("offset_utc"), timestamp=context.parameter("timestamp")
            )
        ),
    )


@function(
    "broken_down_time_from_zoned",
    [("zoned", ZONED_REF)],
    BROKEN_DOWN_TIME,
    calls=["meridiem_from_time", "time_zone_iana_name", "time_zone_clone"],
)
def broken_down_time_from_zoned(context):
    """`From<&Zoned>`: the civil datetime, the offset, the timestamp, the time zone (cloned) and its IANA name (if
    any)."""

    def zoned_field(field):
        return context.get(context.parameter("zoned"), field)

    fields = _datetime_fields(context, lambda: zoned_field("datetime"))
    fields = {name: context.some(FIELD_TYPE[name], value) for name, value in fields.items()}
    for name in ["offset", "timestamp"]:
        fields[name] = context.some(FIELD_TYPE[name], zoned_field(name))
    fields["tz"] = context.some(OPTION_TZ, context.call("time_zone_clone", zoned_field("time_zone")))
    fields["iana"] = context.call("time_zone_iana_name", zoned_field("time_zone"))
    return context.return_(
        context.new(
            BROKEN_DOWN_TIME,
            **{name: fields[name] if name in fields else context.none(type_) for name, type_, _, _ in FIELDS},
        )
    )


def _accessor(field, type_, name):
    @function("broken_down_time_" + name, [("tm", BROKEN_DOWN_TIME_REF)], type_)
    def gen(context):
        return context.return_(_broken_down_time_field(context, field))


def _setter(field, type_, name, bound):
    """`set_<name>`: the field replaced by the option parameter `value` (checked within `bound`, if any: fallible);
    the hour on a set meridiem (and a meridiem's hour) as jiff's `adjust_hour` makes it."""

    @function(
        "broken_down_time_set_" + name,
        [("tm", BROKEN_DOWN_TIME), ("value", type_)],
        BROKEN_DOWN_TIME,
        fallible=bound is not None,
    )
    def gen(context):
        statements = []
        if bound is not None:
            check = context.sequence(
                context.let("given_i64", context.wrap(context.use("given"), "i64")), context.check("given_i64", bound)
            )
            statements.append(
                context.match(context.parameter("value"), [("some", check), ("none", context.sequence())], bind="given")
            )
        value = context.parameter("value")
        if field == "hour":

            def on(meridiem):
                return context.match(
                    context.parameter("value"),
                    [
                        ("some", context.some(OPTION_I8, _adjust(context, meridiem, lambda: context.use("hour")))),
                        ("none", context.none(OPTION_I8)),
                    ],
                    bind="hour",
                )

            value = context.match(
                _broken_down_time_field(context, "meridiem"),
                [("some", on(context.use("meridiem"))), ("none", context.parameter("value"))],
                bind="meridiem",
            )
        if field == "meridiem":
            hour = context.match(
                _broken_down_time_field(context, "hour"),
                [
                    (
                        "some",
                        context.some(OPTION_I8, _adjust(context, context.use("meridiem"), lambda: context.use("hour"))),
                    ),
                    ("none", context.none(OPTION_I8)),
                ],
                bind="hour",
            )
            adjusted = context.match(
                context.parameter("value"),
                [("some", hour), ("none", _broken_down_time_field(context, "hour"))],
                bind="meridiem",
            )
            return context.sequence(
                *statements, context.return_(_keep(context, meridiem=context.parameter("value"), hour=adjusted))
            )
        return context.sequence(*statements, context.return_(_keep(context, **{field: value})))


for _field, _type, _name, _bound in FIELDS:
    if _name is not None:
        _accessor(_field, _type, _name)
        _setter(_field, _type, _name, _bound)


# --- BrokenDownTime's conversions (to_date, to_time, to_datetime, to_timestamp) ---


def _or(context, options, last):
    """The first `some` of the option expressions `options` (thunks, each made only when those before are none), its
    value; `last` (an expression) when every one is none."""
    if not options:
        return last
    name = context.fresh("found")
    return context.match(
        options[0](), [("some", context.use(name)), ("none", _or(context, options[1:], last))], bind=name
    )


def _weekday_number(context, weekday):
    return context.call("weekday_to_monday_zero", weekday)


@function(
    "broken_down_time_to_date_from_iso",
    [("tm", BROKEN_DOWN_TIME_REF)],
    OPTION_DATE,
    fallible=True,
    calls=["iso_week_date_new", "iso_week_date_date"],
)
def broken_down_time_to_date_from_iso(context):
    """`to_date_from_iso`: the date of the ISO week year, week and weekday, if all are set (an invalid one's error
    returned: jiff's `InvalidISOWeekDate` context)."""
    iso = context.call("iso_week_date_new", context.use("year"), context.use("week"), context.use("weekday"))
    found = context.some(OPTION_DATE, context.call("iso_week_date_date", iso))
    by_day = context.match(
        _broken_down_time_field(context, "weekday"),
        [("some", context.return_(found)), ("none", context.sequence())],
        bind="weekday",
    )
    by_week = context.match(
        _broken_down_time_field(context, "iso_week"), [("some", by_day), ("none", context.sequence())], bind="week"
    )
    return context.sequence(
        context.match(
            _broken_down_time_field(context, "iso_week_year"),
            [("some", by_week), ("none", context.sequence())],
            bind="year",
        ),
        context.return_(context.none(OPTION_DATE)),
    )


@function(
    "broken_down_time_to_date_from_day_of_year",
    [("tm", BROKEN_DOWN_TIME_REF), ("year", "i16")],
    OPTION_DATE,
    fallible=True,
    calls=["date_new", "date_with", "date_with_day_of_year", "date_with_build"],
)
def broken_down_time_to_date_from_day_of_year(context):
    """`to_date_from_day_of_year`: the year's day, if set."""
    first = context.call("date_new", context.parameter("year"), context.constant_i8(1), context.constant_i8(1))
    built = context.call(
        "date_with_build",
        context.call("date_with_day_of_year", context.call("date_with", first), context.use("day_of_year")),
    )
    return context.return_(
        context.match(
            _broken_down_time_field(context, "day_of_year"),
            [("some", context.some(OPTION_DATE, built)), ("none", context.none(OPTION_DATE))],
            "day_of_year",
        )
    )


def _to_date_from_week(name, field, start, offset_function, invalid):
    """`to_date_from_week_sun` / `to_date_from_week_mon`: the day of the week number `field` (week 1 starts on the
    year's first `start`, week 0 holds the days before it) and the weekday."""

    @function(
        name,
        [("tm", BROKEN_DOWN_TIME_REF), ("year", "i16")],
        OPTION_DATE,
        fallible=True,
        calls=["date_new", "date_nth_weekday_of_month", "date_day_of_year", offset_function]
        + ["date_with", "date_with_day_of_year", "date_with_build"],
    )
    def gen(context):
        use = context.use

        def first():
            return context.call("date_new", context.parameter("year"), context.constant_i8(1), context.constant_i8(1))

        nth = context.call("date_nth_weekday_of_month", first(), context.constant_i8(1), context.enum(WEEKDAY, start))

        def week_zero():
            return context.equal(use("week"), context.constant_i16(0))

        before = context.subtract(use("first_day"), context.subtract(context.constant_i16(7), use("weekday_offset")))
        after = context.add(
            use("first_day"),
            context.add(
                context.multiply(context.subtract(use("week"), context.constant_i16(1)), context.constant_i16(7)),
                use("weekday_offset"),
            ),
        )
        built = context.call(
            "date_with_build",
            context.call("date_with_day_of_year", context.call("date_with", first()), use("day_of_year")),
        )
        body = context.sequence(
            context.let("week", context.wrap(use("week_number"), "i16")),
            context.let("weekday_offset", context.wrap(context.call(offset_function, use("weekday")), "i16")),
            context.let("first_day", context.call("date_day_of_year", nth)),
            context.let("day_of_year", context.if_(week_zero(), before, after)),
            # the day before week 1's first can be zero: no day of the year (a negative one is out of range)
            context.if_(
                context.and_(week_zero(), context.equal(use("day_of_year"), context.constant_i16(0))),
                context.fail(invalid, use("weekday")),
            ),
            context.return_(context.some(OPTION_DATE, built)),
        )
        with_weekday = context.match(
            _broken_down_time_field(context, "weekday"), [("some", body), ("none", context.sequence())], bind="weekday"
        )
        return context.sequence(
            context.match(
                _broken_down_time_field(context, field),
                [("some", with_weekday), ("none", context.sequence())],
                bind="week_number",
            ),
            context.return_(context.none(OPTION_DATE)),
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


@function(
    "broken_down_time_to_date",
    [("tm", BROKEN_DOWN_TIME_REF)],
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
def broken_down_time_to_date(context):
    """`BrokenDownTime::to_date`: from the year and the month and day, else the ISO week date, the day of the year,
    the Sunday or the Monday based week and the weekday; a weekday set must be the date's. Without a year, the ISO
    week date alone (unchecked: its weekday is the date's)."""
    use = context.use

    def gregorian():
        return context.match(
            _broken_down_time_field(context, "month"),
            [
                (
                    "some",
                    context.match(
                        _broken_down_time_field(context, "day"),
                        [
                            (
                                "some",
                                context.some(
                                    OPTION_DATE, context.call("date_new", use("year"), use("month"), use("day"))
                                ),
                            ),
                            ("none", context.none(OPTION_DATE)),
                        ],
                        bind="day",
                    ),
                ),
                ("none", context.none(OPTION_DATE)),
            ],
            bind="month",
        )

    found = _or(
        context,
        [
            gregorian,
            lambda: context.call("broken_down_time_to_date_from_iso", context.parameter("tm")),
            lambda: context.call("broken_down_time_to_date_from_day_of_year", context.parameter("tm"), use("year")),
            lambda: context.call("broken_down_time_to_date_from_week_sun", context.parameter("tm"), use("year")),
            lambda: context.call("broken_down_time_to_date_from_week_mon", context.parameter("tm"), use("year")),
        ],
        context.fail("strtime_required_some_day_for_date"),
    )

    def got():
        return context.call("date_weekday", use("date"))

    mismatch = context.new(WEEKDAY_MISMATCH, parsed=use("weekday"), got=got())
    check = context.if_(
        context.not_equal(_weekday_number(context, use("weekday")), _weekday_number(context, got())),
        context.fail("strtime_mismatch_weekday", mismatch),
    )
    with_year = context.sequence(
        context.let("date", found),
        context.match(
            _broken_down_time_field(context, "weekday"), [("some", check), ("none", context.sequence())], bind="weekday"
        ),
        context.return_(use("date")),
    )
    without_year = context.return_(
        _or(
            context,
            [lambda: context.call("broken_down_time_to_date_from_iso", context.parameter("tm"))],
            context.fail("strtime_required_year_for_date"),
        )
    )
    return context.match(
        _broken_down_time_field(context, "year"), [("some", with_year), ("none", without_year)], bind="year"
    )


@function("broken_down_time_to_time", [("tm", BROKEN_DOWN_TIME_REF)], TIME, fallible=True, calls=["time_new"])
def broken_down_time_to_time(context):
    """`BrokenDownTime::to_time`: midnight's units for those absent, but a unit can't be set while a bigger one is
    absent."""
    use = context.use

    def none_of(*checks):
        """Statements failing with the variant of the first set field among `checks` ((field, variant))."""
        return [
            context.match(
                _broken_down_time_field(context, field),
                [("some", context.fail(variant)), ("none", context.sequence())],
                bind=context.fresh("set"),
            )
            for field, variant in checks
        ]

    def time(hour, minute, second, nanosecond):
        return context.return_(context.call("time_new", hour, minute, second, nanosecond))

    def zero_i8():
        return context.constant_i8(0)

    with_second = context.match(
        _broken_down_time_field(context, "subsec"),
        [
            ("some", time(use("hour"), use("minute"), use("second"), use("nanosecond"))),
            ("none", time(use("hour"), use("minute"), use("second"), context.constant_i32(0))),
        ],
        bind="nanosecond",
    )
    without_second = context.sequence(
        *none_of(("subsec", "strtime_missing_time_second_for_fractional")),
        time(use("hour"), use("minute"), zero_i8(), context.constant_i32(0)),
    )
    with_minute = context.match(
        _broken_down_time_field(context, "second"), [("some", with_second), ("none", without_second)], bind="second"
    )
    without_minute = context.sequence(
        *none_of(
            ("second", "strtime_missing_time_minute_for_second"),
            ("subsec", "strtime_missing_time_minute_for_fractional"),
        ),
        time(use("hour"), zero_i8(), zero_i8(), context.constant_i32(0)),
    )
    with_hour = context.match(
        _broken_down_time_field(context, "minute"), [("some", with_minute), ("none", without_minute)], bind="minute"
    )
    without_hour = context.sequence(
        *none_of(
            ("minute", "strtime_missing_time_hour_for_minute"),
            ("second", "strtime_missing_time_hour_for_second"),
            ("subsec", "strtime_missing_time_hour_for_fractional"),
        ),
        time(zero_i8(), zero_i8(), zero_i8(), context.constant_i32(0)),
    )
    return context.match(
        _broken_down_time_field(context, "hour"), [("some", with_hour), ("none", without_hour)], bind="hour"
    )


@function(
    "broken_down_time_to_datetime",
    [("tm", BROKEN_DOWN_TIME_REF)],
    DATETIME,
    fallible=True,
    calls=["broken_down_time_to_date", "broken_down_time_to_time", "datetime_from_parts"],
)
def broken_down_time_to_datetime(context):
    """`BrokenDownTime::to_datetime`: the date and the time (each one's error returned)."""
    return context.sequence(
        context.let("date", context.call("broken_down_time_to_date", context.parameter("tm"))),
        context.let("time", context.call("broken_down_time_to_time", context.parameter("tm"))),
        context.return_(context.call("datetime_from_parts", context.use("date"), context.use("time"))),
    )


@function(
    "broken_down_time_to_timestamp",
    [("tm", BROKEN_DOWN_TIME_REF)],
    TIMESTAMP,
    fallible=True,
    calls=["broken_down_time_to_datetime", "offset_to_timestamp"],
)
def broken_down_time_to_timestamp(context):
    """`BrokenDownTime::to_timestamp`: the timestamp, else the datetime at the offset."""
    at_offset = context.sequence(
        context.let("datetime", context.call("broken_down_time_to_datetime", context.parameter("tm"))),
        context.match(
            _broken_down_time_field(context, "offset"),
            [
                (
                    "some",
                    context.return_(
                        context.call("offset_to_timestamp", context.use("offset"), context.use("datetime"))
                    ),
                ),
                ("none", context.fail("strtime_required_offset_for_timestamp")),
            ],
            bind="offset",
        ),
    )
    return context.match(
        _broken_down_time_field(context, "timestamp"),
        [("some", context.return_(context.use("timestamp"))), ("none", at_offset)],
        bind="timestamp",
    )


def _ok_of(name, conversion, type_):
    """`<conversion>().ok()`: the printer's fallback (any error is none)."""

    @function(name, [("tm", BROKEN_DOWN_TIME_REF)], type_, calls=[conversion])
    def gen(context):
        result = context.call_result(conversion, context.parameter("tm"))
        return context.return_(
            context.match(
                result, [("ok", context.some(type_, context.use("value"))), ("err", context.none(type_))], bind="value"
            )
        )


_ok_of("broken_down_time_date_ok", "broken_down_time_to_date", OPTION_DATE)
_ok_of("broken_down_time_timestamp_ok", "broken_down_time_to_timestamp", OPTION_TIMESTAMP)


# --- Config ---


@function("strtime_config_new", [], CONFIG)
def strtime_config_new(context):
    """`Config::new()`: the default `Custom`, strict."""
    return context.return_(context.new(CONFIG, custom=context.enum(CUSTOM, "default"), lenient=_no(context)))


@function("strtime_config_custom", [("config", CONFIG), ("custom", CUSTOM)], CONFIG)
def strtime_config_custom(context):
    return context.return_(
        context.new(
            CONFIG, custom=context.parameter("custom"), lenient=context.get(context.parameter("config"), "lenient")
        )
    )


@function("strtime_config_lenient", [("config", CONFIG), ("yes", "bool")], CONFIG)
def strtime_config_lenient(context):
    return context.return_(
        context.new(CONFIG, custom=context.get(context.parameter("config"), "custom"), lenient=context.parameter("yes"))
    )


# --- the format string (jiff's `Extension` parsing and `format_one`'s checks) ---


def _at(context, index):
    return context.call("text_byte", context.parameter("fmt"), index)


def _in(context, value, low, high):
    return context.and_(
        context.greater_or_equal(value(), byte(context, low)), context.less_or_equal(value(), byte(context, high))
    )


def _is_digit(context, value):
    return _in(context, value, "0", "9")


def _one_of(context, value, chars):
    """A bool: the byte `value()` is one of the ASCII `chars`."""
    out = None
    for character in chars:
        equal = context.equal(value(), byte(context, character))
        out = equal if out is None else context.or_(out, equal)
    return out


def _bump(context, name="position"):
    return context.set(context.use(name), context.add(context.use(name), context.constant_i64(1)))


def _width(context, label):
    """Statements parsing an optional width at the position (jiff's `Extension::parse_width`) into the option local
    `width` (bound already): the digits' value, an error when it overflows an i64 (`FailedWidth`) or exceeds 255
    (`RangeWidth`), or when the format string ends after it."""
    use = context.use

    def digit():
        return context.wrap(context.subtract(_at(context, use("position")), byte(context, "0")), "i64")

    big = context.greater(
        use("value"),
        context.divide(context.subtract(context.constant(I64_MAX, "i64"), digit()), context.constant_i64(10)),
    )
    return [
        context.let(label + "_start", use("position")),
        context.let("value", context.constant_i64(0)),
        context.let("big", _no(context)),
        context.loop(
            label,
            context.if_(context.greater_or_equal(use("position"), use("length")), context.break_(label)),
            context.if_(context.not_(_is_digit(context, lambda: _at(context, use("position")))), context.break_(label)),
            context.if_(
                big,
                context.set(use("big"), _yes(context)),
                context.if_(
                    context.not_(use("big")),
                    context.set(
                        use("value"), context.add(context.multiply(use("value"), context.constant_i64(10)), digit())
                    ),
                ),
            ),
            _bump(context),
        ),
        context.if_(
            context.greater(use("position"), use(label + "_start")),
            context.sequence(
                context.if_(use("big"), context.fail("strftime_failed_width")),
                context.if_(
                    context.greater(use("value"), context.constant_i64(255)), context.fail("strftime_range_width")
                ),
                context.if_(
                    context.greater_or_equal(use("position"), use("length")),
                    context.fail("strftime_expected_directive_after_width"),
                ),
                context.set(use("width"), context.some(OPTION_I16, context.wrap(use("value"), "i16"))),
            ),
        ),
    ]


def _extension(context, directive, position):
    use = context.use
    return context.new(
        EXTENSION, flag=use("flag"), width=use("width"), colons=use("colons"), directive=directive, position=position
    )


@function(
    "strtime_extension_parse",
    [("fmt", TEXT), ("start", "i64")],
    EXTENSION,
    fallible=True,
    calls=["text_length", "text_byte"],
)
def strtime_extension_parse(context):
    """The directive at `start` (right after a `%`, within the format string) and its extension: jiff's
    `parse_extension` (a flag, a width, up to three colons, unless the directive byte is alphabetic) and the checks
    `format_one` makes before formatting (a `%.f`'s width after the dot, the directive known, `%Q`'s colons)."""
    use = context.use

    def current():
        return use("current")

    flags = [("_", "pad_space"), ("0", "pad_zero"), ("-", "no_pad"), ("^", "uppercase"), ("#", "swapcase")]
    flag = context.sequence(
        *[
            context.if_(
                context.equal(current(), byte(context, character)),
                context.set(use("flag"), context.some(OPTION_FLAG, context.enum(FLAG, flag))),
            )
            for character, flag in flags
        ],
        context.if_(
            _one_of(context, current, "_0-^#"),
            context.sequence(
                _bump(context),
                context.if_(
                    context.greater_or_equal(use("position"), use("length")),
                    context.fail("strftime_expected_directive_after_flag", current()),
                ),
            ),
        ),
    )
    colon_at = context.equal(_at(context, use("position")), byte(context, ":"))
    colons = [
        context.loop(
            "colons",
            context.if_(context.greater_or_equal(use("colons"), context.constant_i8(3)), context.break_("colons")),
            context.if_(
                context.not_(context.if_(context.less(use("position"), use("length")), colon_at, _no(context))),
                context.break_("colons"),
            ),
            context.set(use("colons"), context.add(use("colons"), context.constant_i8(1))),
            _bump(context),
        ),
        context.if_(
            context.and_(
                context.greater(use("colons"), context.constant_i8(0)),
                context.greater_or_equal(use("position"), use("length")),
            ),
            context.fail("strftime_expected_directive_after_colons"),
        ),
    ]
    alphabetic = context.or_(_in(context, current, "a", "z"), _in(context, current, "A", "Z"))
    extension = context.if_(context.not_(alphabetic), context.sequence(flag, *_width(context, "width"), *colons))

    def directive():
        return use("directive")

    dot = context.sequence(
        _bump(context),
        context.if_(
            context.greater_or_equal(use("position"), use("length")), context.fail("strftime_unexpected_end_after_dot")
        ),
        # the width after the dot replaces the one before it (none without digits)
        context.set(use("width"), context.none(OPTION_I16)),
        *_width(context, "dot_width"),
        context.let("dot_directive", _at(context, use("position"))),
        context.if_(
            context.not_equal(use("dot_directive"), byte(context, "f")),
            context.fail("strftime_unknown_directive_after_dot", use("dot_directive")),
        ),
        context.return_(_extension(context, directive(), context.add(use("position"), context.constant_i64(1)))),
    )
    return context.sequence(
        context.let("position", context.parameter("start")),
        context.let("length", context.call("text_length", context.parameter("fmt"))),
        context.let("current", _at(context, use("position"))),
        context.let("flag", context.none(OPTION_FLAG)),
        context.let("width", context.none(OPTION_I16)),
        context.let("colons", context.constant_i8(0)),
        extension,
        context.let("directive", _at(context, use("position"))),
        context.if_(context.equal(directive(), byte(context, ".")), dot),
        context.if_(
            context.not_(_one_of(context, directive, DIRECTIVES)),
            context.fail("strftime_unknown_directive", directive()),
        ),
        # `%z` takes up to three colons, as many as are parsed
        context.if_(
            context.and_(
                context.equal(directive(), byte(context, "Q")), context.greater(use("colons"), context.constant_i8(1))
            ),
            context.fail("strftime_colon_count", directive()),
        ),
        context.return_(_extension(context, directive(), context.add(use("position"), context.constant_i64(1)))),
    )


@function("strtime_utf8_length", [("fmt", TEXT), ("start", "i64")], "i64", calls=["text_length", "text_byte"])
def strtime_utf8_length(context):
    """The UTF-8 sequence at `start` (a non-ASCII byte): its length when it is a scalar value's, else the negated
    length of its maximal valid prefix (at least one byte: jiff's `utf8::decode` error, Rust's `error_len`, or the
    rest of the format string when it ends inside the sequence)."""
    use = context.use

    def first():
        return use("lead")

    def sequence_of(second_low, second_high, length):
        """The sequence's length: its lead byte takes `length` bytes, the second within `second_low..=second_high`."""
        statements = [context.let("sequence_length", context.constant_i64(length))]
        for i in range(1, length):
            low, high = (second_low, second_high) if i == 1 else (0x80, 0xBF)

            def at(i=i):
                return _at(context, context.add(context.parameter("start"), context.constant_i64(i)))

            valid = context.and_(
                context.greater_or_equal(at(), context.constant_i32(low)),
                context.less_or_equal(at(), context.constant_i32(high)),
            )
            statements.append(
                context.if_(
                    context.greater_or_equal(
                        context.add(context.parameter("start"), context.constant_i64(i)), use("format_length")
                    ),
                    context.return_(context.constant_i64(-i)),
                )
            )
            statements.append(context.if_(context.not_(valid), context.return_(context.constant_i64(-i))))
        statements.append(context.return_(use("sequence_length")))
        return context.sequence(*statements)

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
    return context.sequence(
        context.let("format_length", context.call("text_length", context.parameter("fmt"))),
        context.let("lead", _at(context, context.parameter("start"))),
        *[
            context.if_(
                context.and_(
                    context.greater_or_equal(first(), context.constant_i32(low)),
                    context.less_or_equal(first(), context.constant_i32(high)),
                ),
                sequence_of(second_low, second_high, length),
            )
            for low, high, second_low, second_high, length in leads
        ],
        # a continuation byte or one no sequence starts with
        context.return_(context.constant_i64(-1)),
    )


# --- the printer's writers (jiff's `Extension::write_int`, `write_str`; buffer.rs `write_fraction` is fmt_util.py's
# `fraction_print`) ---

INT_CALLS = ["sink_push", "sink_length", "text_print_int", "strtime_digits"]


@function("strtime_digits", [("number", "i64")], "i64")
def strtime_digits(context):
    """The count of decimal digits of `number` (not negative; one for zero)."""
    return context.sequence(
        context.let("count", context.constant_i64(1)),
        context.let("rest", context.divide(context.parameter("number"), context.constant_i64(10))),
        context.loop(
            "digits",
            context.if_(context.equal(context.use("rest"), context.constant_i64(0)), context.break_("digits")),
            context.set(context.use("count"), context.add(context.use("count"), context.constant_i64(1))),
            context.set(context.use("rest"), context.divide(context.use("rest"), context.constant_i64(10))),
        ),
        context.return_(context.use("count")),
    )


def _pads(context, label, count, pad):
    """The statements writing `count()` (an i64 thunk) bytes `pad()` (an i32 thunk)."""
    index_name = context.fresh("i")
    return context.sequence(
        context.let(index_name, context.constant_i64(0)),
        context.loop(
            label,
            context.if_(context.greater_or_equal(context.use(index_name), count()), context.break_(label)),
            push(context, "sink", pad()),
            _bump(context, index_name),
        ),
    )


@function(
    "strtime_write_int_pad",
    [("number", "i64"), ("pad_byte", "i32"), ("pad_width", "i64"), ("sink", SINK)],
    "i64",
    calls=INT_CALLS,
)
def strtime_write_int_pad(context):
    """buffer.rs `write_int_pad`: the digits of `number` (not negative) after `pad_byte`s up to `pad_width` (clamped to
    20) bytes in all."""
    use = context.use
    return context.sequence(
        context.let(
            "pad",
            context.if_(
                context.greater(context.parameter("pad_width"), context.constant_i64(PAD_MAX)),
                context.constant_i64(PAD_MAX),
                context.parameter("pad_width"),
            ),
        ),
        context.let("digits", context.call("strtime_digits", context.parameter("number"))),
        _pads(
            context, "pad", lambda: context.subtract(use("pad"), use("digits")), lambda: context.parameter("pad_byte")
        ),
        context.sequence(
            context.call(
                "text_print_int", context.parameter("number"), context.constant_i8(1), context.parameter("sink")
            ),
            context.sequence(),
        ),
        done(context, "sink"),
    )


def _flag_is(context, flag_option, flag):
    """A bool: the option of a flag `flag_option` holds the flag `flag`."""
    return context.match(
        flag_option,
        [
            (
                "some",
                context.match(
                    context.use("given_flag"),
                    [(variant, _yes(context) if variant == flag else _no(context)) for variant in FLAG_VARIANTS],
                ),
            ),
            ("none", _no(context)),
        ],
        bind="given_flag",
    )


@function(
    "strtime_write_int",
    [("flag", OPTION_FLAG), ("width", OPTION_I16), ("item", INT_ITEM), ("sink", SINK)],
    "i64",
    calls=["sink_push", "sink_length", "strtime_digits", "strtime_write_int_pad"],
)
def strtime_write_int(context):
    """`Extension::write_int`: the item's number padded by its default, the flag's padding byte (`_`, `0`), no
    padding (`-`) or the width; a negative number's `-` counts in the width, before zeros and after spaces
    (`write_negative_int`: unclamped spaces)."""
    use = context.use

    def item(field):
        return context.get(context.parameter("item"), field)

    width = context.match(
        context.parameter("width"),
        [("some", context.wrap(context.use("given_width"), "i64")), ("none", context.wrap(item("pad_width"), "i64"))],
        "given_width",
    )

    def pad(count):
        return context.call(
            "strtime_write_int_pad", count, use("pad_byte"), use("pad_width"), context.parameter("sink")
        )

    negative = context.sequence(
        context.set(use("pad_width"), context.subtract(use("pad_width"), context.constant_i64(1))),
        context.if_(
            context.equal(use("pad_byte"), byte(context, " ")),
            context.sequence(
                _pads(
                    context,
                    "spaces",
                    lambda: context.subtract(use("pad_width"), context.call("strtime_digits", use("magnitude"))),
                    lambda: byte(context, " "),
                ),
                context.set(use("pad_width"), context.constant_i64(0)),
            ),
        ),
        push(context, "sink", "-"),
        context.sequence(pad(use("magnitude")), context.sequence()),
        done(context, "sink"),
    )
    return context.sequence(
        context.let("number", item("number")),
        context.let(
            "magnitude",
            context.if_(
                context.less(use("number"), context.constant_i64(0)), context.negate(use("number")), use("number")
            ),
        ),
        context.let("pad_byte", item("pad_byte")),
        context.if_(
            _flag_is(context, context.parameter("flag"), "pad_zero"), context.set(use("pad_byte"), byte(context, "0"))
        ),
        context.if_(
            _flag_is(context, context.parameter("flag"), "pad_space"), context.set(use("pad_byte"), byte(context, " "))
        ),
        context.let(
            "pad_width",
            context.if_(_flag_is(context, context.parameter("flag"), "no_pad"), context.constant_i64(0), width),
        ),
        context.if_(
            context.less(use("number"), context.constant_i64(0)),
            context.if_(
                context.greater(use("pad_width"), context.constant_i64(0)), negative, push(context, "sink", "-")
            ),
        ),
        context.sequence(pad(use("magnitude")), context.sequence()),
        done(context, "sink"),
    )


FLAG_VARIANTS = ["pad_space", "pad_zero", "no_pad", "uppercase", "swapcase"]


@function(
    "strtime_write_str",
    [("flag", OPTION_FLAG), ("letter_case", "i8"), ("text", TEXT), ("sink", SINK)],
    "i64",
    calls=["text_length", "text_byte", "sink_push", "sink_length"],
)
def strtime_write_str(context):
    """`Extension::write_str`: the text in its default case `letter_case` (`CASE_*`; `case` is reserved on js),
    upper with the `^` flag, swapped with `#` (as-is stays as-is); ASCII letters alone change."""
    use = context.use

    def current():
        return use("current")

    swap = context.if_(
        context.equal(context.parameter("letter_case"), context.constant_i8(CASE_UPPER)),
        context.constant_i8(CASE_LOWER),
        context.if_(
            context.equal(context.parameter("letter_case"), context.constant_i8(CASE_LOWER)),
            context.constant_i8(CASE_UPPER),
            context.constant_i8(CASE_AS_IS),
        ),
    )
    by_flag = context.match(
        context.use("given_flag"),
        [
            (
                flag,
                (
                    context.constant_i8(CASE_UPPER)
                    if flag == "uppercase"
                    else (swap if flag == "swapcase" else context.parameter("letter_case"))
                ),
            )
            for flag in FLAG_VARIANTS
        ],
    )
    mapped = context.if_(
        context.and_(
            context.equal(use("effective_case"), context.constant_i8(CASE_UPPER)), _in(context, current, "a", "z")
        ),
        context.subtract(current(), context.constant_i32(32)),
        context.if_(
            context.and_(
                context.equal(use("effective_case"), context.constant_i8(CASE_LOWER)), _in(context, current, "A", "Z")
            ),
            context.add(current(), context.constant_i32(32)),
            current(),
        ),
    )
    return context.sequence(
        context.let(
            "effective_case",
            context.match(
                context.parameter("flag"),
                [("some", by_flag), ("none", context.parameter("letter_case"))],
                bind="given_flag",
            ),
        ),
        context.let("length", context.call("text_length", context.parameter("text"))),
        context.let("i", context.constant_i64(0)),
        context.loop(
            "bytes",
            context.if_(context.greater_or_equal(use("i"), use("length")), context.break_("bytes")),
            context.let("current", context.call("text_byte", context.parameter("text"), use("i"))),
            push(context, "sink", mapped),
            _bump(context, "i"),
        ),
        done(context, "sink"),
    )


@function(
    "strtime_write_offset",
    [("offset", OFFSET), ("colon", "bool"), ("minute", "bool"), ("second", "bool"), ("sink", SINK)],
    "i64",
    calls=["sink_push", "sink_length", "text_print_int"],
)
def strtime_write_offset(context):
    """printer.rs `write_offset`: the sign and the hours, the minutes when `minute` or not zero, the seconds when
    `second` or not zero, `:` between them when `colon`."""
    use = context.use

    def pad_two(value):
        return context.sequence(
            context.call("text_print_int", value, context.constant_i8(2), context.parameter("sink")), context.sequence()
        )

    colon = context.if_(context.parameter("colon"), push(context, "sink", ":"))
    seconds = context.sequence(colon, pad_two(context.remainder(use("total"), context.constant_i64(60))))
    minutes = context.sequence(
        context.if_(context.parameter("colon"), push(context, "sink", ":")),
        pad_two(context.remainder(context.divide(use("total"), context.constant_i64(60)), context.constant_i64(60))),
        context.if_(
            context.or_(
                context.parameter("second"),
                context.not_equal(context.remainder(use("total"), context.constant_i64(60)), context.constant_i64(0)),
            ),
            seconds,
        ),
    )
    return context.sequence(
        context.let("seconds", context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")),
        context.let(
            "total",
            context.if_(
                context.less(use("seconds"), context.constant_i64(0)), context.negate(use("seconds")), use("seconds")
            ),
        ),
        context.if_(
            context.less(use("seconds"), context.constant_i64(0)),
            push(context, "sink", "-"),
            push(context, "sink", "+"),
        ),
        pad_two(context.divide(use("total"), context.constant_i64(3600))),
        context.if_(
            context.or_(
                context.parameter("minute"),
                context.not_equal(context.remainder(use("total"), context.constant_i64(3600)), context.constant_i64(0)),
            ),
            minutes,
        ),
        done(context, "sink"),
    )


# --- the directives (jiff's `Formatter::fmt_*`) ---


def _require(context, directive, requirement, colons=0):
    """Fails with the directive's failure (jiff's `DirectiveFailure` context of the directive byte jiff names and
    the colons, around the requirement), inside a custom directive (the parameter `custom`, unless zero) the custom
    directive's failure around it (`%c failed: strftime formatting failed: %Y failed: ...`)."""

    def directive_():
        return context.constant_i32(ord(directive)) if isinstance(directive, str) else directive()

    def colons_():
        return context.constant_i8(colons) if isinstance(colons, int) else colons()

    def requirement_():
        return context.enum(REQUIREMENT, requirement)

    top = context.new(
        DIRECTIVE_FAILURE, directive=directive_(), colons=colons_(), cause=context.enum(CAUSE, "format", requirement_())
    )
    inner = context.new(FAILURE, directive=directive_(), colons=colons_(), requirement=requirement_())
    nested = context.new(
        DIRECTIVE_FAILURE,
        directive=context.parameter("custom"),
        colons=context.constant_i8(0),
        cause=context.enum(CAUSE, "failed_strftime", inner),
    )
    return context.if_(
        context.equal(context.parameter("custom"), context.constant_i32(0)),
        context.fail("strftime_directive_failure", top),
        context.fail("strftime_directive_failure", nested),
    )


def _field_or_date(context, field, from_date, directive):
    """The field's value, else (none) `from_date(date)` of `to_date().ok()`, else the requirement of a date."""
    field_name, date_name = context.fresh("field"), context.fresh("date")
    date = context.match(
        context.call("broken_down_time_date_ok", context.parameter("tm")),
        [("some", from_date(context.use(date_name))), ("none", _require(context, directive, "requires_date"))],
        bind=date_name,
    )
    return context.match(
        _broken_down_time_field(context, field), [("some", context.use(field_name)), ("none", date)], bind=field_name
    )


def _year(context, directive):
    return context.wrap(_field_or_date(context, "year", lambda date: context.get(date, "year"), directive), "i64")


def _month(context, directive):
    return context.wrap(_field_or_date(context, "month", lambda date: context.get(date, "month"), directive), "i64")


def _day(context, directive):
    return context.wrap(_field_or_date(context, "day", lambda date: context.get(date, "day"), directive), "i64")


def _day_of_year(context, directive):
    return context.wrap(
        _field_or_date(context, "day_of_year", lambda date: context.call("date_day_of_year", date), directive), "i64"
    )


def _iso(context, directive, part):
    return context.wrap(
        _field_or_date(
            context,
            "iso_week_year" if part == "year" else "iso_week",
            lambda date: context.get(context.call("date_iso_week_date", date), part),
            directive,
        ),
        "i64",
    )


def _weekday(context, directive):
    return _field_or_date(context, "weekday", lambda date: context.call("date_weekday", date), directive)


def _time_unit(context, field, directive):
    """A time field's value (i64), else the requirement of a time."""
    field_name = context.fresh("unit")
    return context.wrap(
        context.match(
            _broken_down_time_field(context, field),
            [("some", context.use(field_name)), ("none", _require(context, directive, "requires_time"))],
            field_name,
        ),
        "i64",
    )


def _hour12(context, hour):
    return context.if_(
        context.equal(hour(), context.constant_i64(0)),
        context.constant_i64(12),
        context.if_(
            context.greater(hour(), context.constant_i64(12)),
            context.subtract(hour(), context.constant_i64(12)),
            hour(),
        ),
    )


def _week_number(context, directive, field, monday):
    """`%U` / `%W`: the week number set, else from the day of the year and the weekday."""
    field_name = context.fresh("week")
    weekday = context.wrap(context.call("weekday_to_sunday_zero", _weekday(context, directive)), "i64")
    if monday:
        weekday = context.remainder(context.add(weekday, context.constant_i64(6)), context.constant_i64(7))
    computed = context.divide(
        context.subtract(context.add(_day_of_year(context, directive), context.constant_i64(6)), weekday),
        context.constant_i64(7),
    )
    return context.match(
        _broken_down_time_field(context, field),
        [("some", context.wrap(context.use(field_name), "i64")), ("none", computed)],
        bind=field_name,
    )


def _integers(context):
    """{directive: (number thunk, pad byte, pad width)} of the integer directives (`fmt_*` giving `ItemInteger`)."""

    def hour(directive):
        return _time_unit(context, "hour", directive)

    def instant():
        return context.match(
            context.call("broken_down_time_timestamp_ok", context.parameter("tm")),
            [
                ("some", context.call("timestamp_as_second", context.use("timestamp"))),
                ("none", _require(context, "s", "requires_instant")),
            ],
            bind="timestamp",
        )

    return {
        "C": (lambda: context.divide(_year(context, "C"), context.constant_i64(100)), " ", 0),
        "d": (lambda: _day(context, "d"), "0", 2),
        "e": (lambda: _day(context, "e"), " ", 2),
        "G": (lambda: _iso(context, "G", "year"), "0", 4),
        "g": (lambda: context.remainder(_iso(context, "g", "year"), context.constant_i64(100)), "0", 2),
        "H": (lambda: hour("H"), "0", 2),
        "I": (lambda: _hour12(context, lambda: context.use("hour")), "0", 2),
        "j": (lambda: _day_of_year(context, "j"), "0", 3),
        "k": (lambda: hour("k"), " ", 2),
        "l": (lambda: _hour12(context, lambda: context.use("hour")), " ", 2),
        "M": (lambda: _time_unit(context, "minute", "M"), "0", 2),
        "m": (lambda: _month(context, "m"), "0", 2),
        "q": (
            lambda: context.divide(context.add(_month(context, "q"), context.constant_i64(2)), context.constant_i64(3)),
            "0",
            0,
        ),
        "S": (lambda: _time_unit(context, "second", "S"), "0", 2),
        "s": (instant, " ", 0),
        "U": (lambda: _week_number(context, "U", "week_sun", False), "0", 2),
        "u": (lambda: context.wrap(context.call("weekday_to_monday_one", _weekday(context, "u")), "i64"), " ", 0),
        "V": (lambda: _iso(context, "V", "week"), "0", 2),
        "W": (lambda: _week_number(context, "W", "week_mon", True), "0", 2),
        "w": (lambda: context.wrap(context.call("weekday_to_sunday_zero", _weekday(context, "w")), "i64"), " ", 0),
        "Y": (lambda: _year(context, "Y"), "0", 4),
        "y": (lambda: context.remainder(_year(context, "y"), context.constant_i64(100)), "0", 2),
    }


DATE_CALLS = ["broken_down_time_date_ok", "date_day_of_year", "date_iso_week_date", "date_weekday"]


def _dispatch(context, directives, arm):
    """Statements running `arm(directive)` (statements leaving the body) for the parameter `extension`'s directive among
    `directives`, the last one unchecked (the caller passes one of them)."""

    def directive():
        return context.get(context.parameter("extension"), "directive")

    out = [context.if_(context.equal(directive(), byte(context, ch)), arm(ch)) for ch in directives[:-1]]
    return out + [arm(directives[-1])]


@function(
    "strtime_int_item",
    [("tm", BROKEN_DOWN_TIME_REF), ("extension", EXTENSION), ("custom", "i32")],
    INT_ITEM,
    fallible=True,
    calls=DATE_CALLS
    + ["broken_down_time_timestamp_ok", "timestamp_as_second"]
    + ["weekday_to_sunday_zero", "weekday_to_monday_one"],
)
def strtime_int_item(context):
    """The integer directive's item (the directive one of `INT_DIRECTIVES`)."""
    ints = _integers(context)

    def arm(ch):
        number, pad_byte, pad_width = ints[ch]
        item = context.new(
            INT_ITEM, number=number(), pad_byte=byte(context, pad_byte), pad_width=context.constant_i8(pad_width)
        )
        if ch in "Il":
            # `%I` names `H` in its failure (jiff's context), `%l` itself
            return context.sequence(
                context.let("hour", _time_unit(context, "hour", "H" if ch == "I" else "l")), context.return_(item)
            )
        return context.return_(item)

    return context.sequence(*_dispatch(context, INT_DIRECTIVES, arm))


def _meridiem(context, directive):
    """The meridiem set, else the hour's, else the requirement of a time."""
    by_hour = context.match(
        _broken_down_time_field(context, "hour"),
        [
            (
                "some",
                context.if_(
                    context.less(context.use("hour"), context.constant_i8(12)),
                    context.enum(MERIDIEM, "am"),
                    context.enum(MERIDIEM, "pm"),
                ),
            ),
            ("none", _require(context, directive, "requires_time")),
        ],
        bind="hour",
    )
    return context.match(
        _broken_down_time_field(context, "meridiem"),
        [("some", context.use("meridiem")), ("none", by_hour)],
        bind="meridiem",
    )


def _strings(context):
    """{directive: thunk} of the string directives (`fmt_*` giving `ItemString`, every one as-is): the statements
    binding what the text reads and the text (a text chosen in a block's value is no string on js)."""

    def weekday(directive, length):
        return context.match(
            _weekday(context, directive),
            [
                (
                    weekday_name,
                    context.text_constant(
                        WEEKDAY_FULL[weekday_name][:length] if length else WEEKDAY_FULL[weekday_name]
                    ),
                )
                for weekday_name in WEEKDAYS
            ],
        )

    def month(directive, length):
        out = context.text_constant(MONTH_FULL[11][:length] if length else MONTH_FULL[11])
        for i in reversed(range(11)):
            out = context.if_(
                context.equal(context.use("month"), context.constant_i64(i + 1)),
                context.text_constant(MONTH_FULL[i][:length] if length else MONTH_FULL[i]),
                out,
            )
        return [context.let("month", _month(context, directive))], out

    def lower():
        return context.match(
            _meridiem(context, "P"), [("am", context.text_constant("am")), ("pm", context.text_constant("pm"))]
        )

    def upper():
        return context.match(
            context.use("printed_meridiem"),
            [
                (
                    "am",
                    context.if_(
                        _flag_is(context, context.get(context.parameter("extension"), "flag"), "swapcase"),
                        context.text_constant("am"),
                        context.text_constant("AM"),
                    ),
                ),
                (
                    "pm",
                    context.if_(
                        _flag_is(context, context.get(context.parameter("extension"), "flag"), "swapcase"),
                        context.text_constant("pm"),
                        context.text_constant("PM"),
                    ),
                ),
            ],
        )

    return {
        "%": lambda: ([], context.text_constant("%")),
        "n": lambda: ([], context.text_constant("\n")),
        "t": lambda: ([], context.text_constant("\t")),
        "A": lambda: ([], weekday("A", 0)),
        "a": lambda: ([], weekday("a", 3)),
        "B": lambda: month("B", 0),
        "b": lambda: month("b", 3),
        "h": lambda: month("b", 3),
        "P": lambda: ([], lower()),
        "p": lambda: ([context.let("printed_meridiem", _meridiem(context, "p"))], upper()),
    }


@function(
    "strtime_str_item",
    [("tm", BROKEN_DOWN_TIME_REF), ("extension", EXTENSION), ("custom", "i32")],
    STR_ITEM,
    fallible=True,
    calls=["broken_down_time_date_ok", "date_weekday"],
)
def strtime_str_item(context):
    """The string directive's item (the directive one of `STR_DIRECTIVES`)."""
    strings = _strings(context)

    def arm(ch):
        statements, text = strings[ch]()
        return context.sequence(
            *statements, context.return_(context.new(STR_ITEM, case=context.constant_i8(CASE_AS_IS), text=text))
        )

    return context.sequence(*_dispatch(context, STR_DIRECTIVES, arm))


def _statement_of(context, call):
    """The statement of a printer call (its value dropped)."""
    return context.sequence(call, context.sequence())


def _pad_number(context, number, width):
    """`write_int_pad2` / `write_int_pad4` of the i64 `number` (not negative, within the width)."""
    return _statement_of(
        context, context.call("text_print_int", number, context.constant_i8(width), context.parameter("sink"))
    )


def _absolute(context, name):
    return context.if_(
        context.less(context.use(name), context.constant_i64(0)), context.negate(context.use(name)), context.use(name)
    )


DIRECTIVE_CALLS = (
    ["broken_down_time_date_ok"]
    + ["sink_push", "sink_length", "text_print_int", "text_print", "strtime_int_item", "strtime_str_item"]
    + ["strtime_write_int", "strtime_write_str", "fraction_print", "strtime_write_offset"]
    + ["broken_down_time_timestamp_ok", "time_zone_to_offset_info", "offset_print"]
)


@function(
    "strtime_directive",
    [("tm", BROKEN_DOWN_TIME_REF), ("extension", EXTENSION), ("custom", "i32"), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=DIRECTIVE_CALLS,
)
def strtime_directive(context):
    """jiff's `format_one` of the directive (not a custom one: `%c`, `%x`, `%X`, `%r` are the loops'), checked by
    `strtime_extension_parse`; inside the custom directive `custom` (else zero). `%D`, `%F`, `%R` and `%T` write
    their parts as they go (a part lacking fails after those before it are written, as jiff's do)."""
    use = context.use

    def extension_field(field):
        return context.get(context.parameter("extension"), field)

    def colons():
        return extension_field("colons")

    def offset_item(directive, colon, minute, second, requirement):
        write = context.call(
            "strtime_write_offset",
            use("offset"),
            context.constant(colon, "bool"),
            context.constant(minute, "bool"),
            context.constant(second, "bool"),
            context.parameter("sink"),
        )
        return context.match(
            _broken_down_time_field(context, "offset"),
            [("some", context.return_(write)), ("none", _require(context, directive, requirement, colons))],
            bind="offset",
        )

    def fraction(precision):
        return context.return_(context.call("fraction_print", precision, subsecond(), context.parameter("sink")))

    def subsecond():
        return use("subsecond")

    def width_is(name):
        return context.match(
            extension_field("width"),
            [("some", context.equal(use("given_width"), context.constant_i16(name))), ("none", _no(context))],
            bind="given_width",
        )

    def width_none():
        return context.match(
            extension_field("width"), [("some", _no(context)), ("none", _yes(context))], bind="given_width"
        )

    def subsec(body, missing):
        return context.match(
            _broken_down_time_field(context, "subsec"), [("some", body), ("none", missing)], bind="subsecond"
        )

    def other(ch):
        if ch == "D":
            return context.sequence(
                context.let("month", _month(context, "D")),
                _pad_number(context, use("month"), 2),
                push(context, "sink", "/"),
                context.let("day", _day(context, "D")),
                _pad_number(context, use("day"), 2),
                push(context, "sink", "/"),
                context.let("year", context.remainder(_year(context, "D"), context.constant_i64(100))),
                context.if_(context.less(use("year"), context.constant_i64(0)), push(context, "sink", "-")),
                _pad_number(context, _absolute(context, "year"), 2),
                done(context, "sink"),
            )
        if ch == "F":
            return context.sequence(
                context.let("year", _year(context, "F")),
                context.if_(context.less(use("year"), context.constant_i64(0)), push(context, "sink", "-")),
                _pad_number(context, _absolute(context, "year"), 4),
                push(context, "sink", "-"),
                context.let("month", _month(context, "F")),
                _pad_number(context, use("month"), 2),
                push(context, "sink", "-"),
                context.let("day", _day(context, "F")),
                _pad_number(context, use("day"), 2),
                done(context, "sink"),
            )
        if ch in "RT":
            units = [("hour", "hour"), ("minute", "minute")] + ([("second", "second")] if ch == "T" else [])
            statements = []
            for i, (field, name) in enumerate(units):
                if i:
                    statements.append(push(context, "sink", ":"))
                statements += [context.let(name, _time_unit(context, field, ch)), _pad_number(context, use(name), 2)]
            return context.sequence(*statements, done(context, "sink"))
        if ch == "Q":
            by_offset = context.match(
                _broken_down_time_field(context, "offset"),
                [
                    (
                        "some",
                        context.return_(
                            context.call(
                                "strtime_write_offset",
                                use("offset"),
                                context.not_equal(colons(), context.constant_i8(0)),
                                _yes(context),
                                _no(context),
                                context.parameter("sink"),
                            )
                        ),
                    ),
                    ("none", _require(context, "Q", "requires_time_zone_or_offset", colons)),
                ],
                bind="offset",
            )
            return context.match(
                _broken_down_time_field(context, "iana"),
                [
                    ("some", context.return_(context.call("text_print", use("iana"), context.parameter("sink")))),
                    ("none", by_offset),
                ],
                bind="iana",
            )
        if ch == "z":
            kinds = [(0, False, True, False), (1, True, True, False), (2, True, True, True)]
            out = [
                context.if_(
                    context.equal(colons(), context.constant_i8(name)), offset_item("z", *kind_rest, "requires_offset")
                )
                for name, *kind_rest in kinds
            ]
            return context.sequence(*out, offset_item("z", True, False, False, "requires_offset"))
        if ch == "Z":
            abbreviation = context.match(
                context.get(
                    context.call("time_zone_to_offset_info", use("time_zone"), use("timestamp")), "abbreviation"
                ),
                [
                    (
                        "text",
                        context.return_(
                            context.call(
                                "strtime_write_str",
                                extension_field("flag"),
                                context.constant_i8(CASE_UPPER),
                                use("abbreviation"),
                                context.parameter("sink"),
                            )
                        ),
                    ),
                    (
                        "offset",
                        context.return_(context.call("offset_print", use("abbreviation"), context.parameter("sink"))),
                    ),
                ],
                bind="abbreviation",
            )
            at = context.match(
                context.call("broken_down_time_timestamp_ok", context.parameter("tm")),
                [("some", abbreviation), ("none", _require(context, "Z", "requires_instant"))],
                bind="timestamp",
            )
            return context.match(
                _broken_down_time_field(context, "tz"),
                [("some", at), ("none", _require(context, "Z", "requires_time_zone"))],
                bind="time_zone",
            )
        if ch == "f":
            zero = context.return_(
                context.call(
                    "strtime_write_str",
                    extension_field("flag"),
                    context.constant_i8(CASE_AS_IS),
                    context.text_constant("0"),
                    context.parameter("sink"),
                )
            )
            body = context.sequence(
                context.if_(width_is(0), _require(context, "f", "zero_precision_float")),
                context.if_(context.and_(context.equal(use("subsecond"), context.constant_i32(0)), width_none()), zero),
                fraction(extension_field("width")),
            )
            return subsec(body, _require(context, "f", "requires_time"))
        assert ch == "N"
        body = context.sequence(
            context.if_(width_is(0), _require(context, "N", "zero_precision_nano")),
            context.if_(width_none(), fraction(context.some(OPTION_I16, context.constant_i16(9)))),
            fraction(extension_field("width")),
        )
        return subsec(body, _require(context, "N", "requires_time"))

    def dot():
        """`%.f`: nothing without a fraction (or with a zero one and no width, or a zero width), else `.` and it."""
        empty = context.or_(
            context.and_(context.equal(use("subsecond"), context.constant_i32(0)), width_none()), width_is(0)
        )
        body = context.sequence(
            context.if_(empty, done(context, "sink")), push(context, "sink", "."), fraction(extension_field("width"))
        )
        return subsec(body, done(context, "sink"))

    int_item = context.sequence(
        context.let(
            "item",
            context.call(
                "strtime_int_item", context.parameter("tm"), context.parameter("extension"), context.parameter("custom")
            ),
        ),
        context.return_(
            context.call(
                "strtime_write_int",
                extension_field("flag"),
                extension_field("width"),
                use("item"),
                context.parameter("sink"),
            )
        ),
    )
    str_item = context.sequence(
        context.let(
            "item",
            context.call(
                "strtime_str_item", context.parameter("tm"), context.parameter("extension"), context.parameter("custom")
            ),
        ),
        context.return_(
            context.call(
                "strtime_write_str",
                extension_field("flag"),
                context.get(use("item"), "case"),
                context.get(use("item"), "text"),
                context.parameter("sink"),
            )
        ),
    )

    def directive():
        return extension_field("directive")

    return context.sequence(
        context.if_(_one_of(context, directive, INT_DIRECTIVES), int_item),
        context.if_(_one_of(context, directive, STR_DIRECTIVES), str_item),
        context.if_(context.equal(directive(), byte(context, ".")), dot()),
        *_dispatch(context, OTHER_DIRECTIVES, other),
    )


# --- the format loops (jiff's `Formatter::format`) ---

LOOP_CALLS = ["text_length", "text_byte", "sink_push", "sink_length", "strtime_utf8_length", "strtime_extension_parse"]
LOOP_CALLS += ["strtime_directive"]


def _custom_text(context):
    """The format of the custom directive of `extension` (one of `CUSTOM_DIRECTIVES`) by the config's `Custom` and the
    `^` flag (jiff's `Custom` methods)."""

    def extension_field(field):
        return context.get(context.use("extension"), field)

    upper = context.match(
        extension_field("flag"),
        [
            (
                "some",
                context.match(
                    context.use("given_flag"),
                    [(flag, _yes(context) if flag == "uppercase" else _no(context)) for flag in FLAG_VARIANTS],
                ),
            ),
            ("none", _no(context)),
        ],
        bind="given_flag",
    )

    def chain(kind):
        def text(ch):
            plain, uppercase = CUSTOM_FORMATS[kind][ch]
            if plain == uppercase:
                return context.text_constant(plain)
            return context.if_(context.use("upper"), context.text_constant(uppercase), context.text_constant(plain))

        out = text(CUSTOM_DIRECTIVES[-1])
        for ch in reversed(CUSTOM_DIRECTIVES[:-1]):
            out = context.if_(context.equal(extension_field("directive"), byte(context, ch)), text(ch), out)
        return out

    kinds = context.match(
        context.get(context.parameter("config"), "custom"), [(kind, chain(kind)) for kind in ["default", "posix"]]
    )
    return [context.let("upper", upper), context.let("custom_format", kinds)]


def _format_loop(context, top):
    """jiff's `Formatter::format` of the parameter `fmt`: literal text copied (UTF-8 checked), each directive
    formatted; leniently (the config's `lenient`), a directive failing (or a malformed one) writes `%` and its bytes
    as literal text, after whatever it wrote before failing. `top`: the format's own loop, which formats the custom
    directives by their `Custom` format (`strtime_format_custom`); else a custom format's (`custom`, its directive)."""
    use = context.use

    def lenient():
        return context.get(context.parameter("config"), "lenient")

    def custom():
        return context.constant_i32(0) if top else context.parameter("custom")

    def is_custom():
        return _one_of(context, lambda: context.get(use("extension"), "directive"), CUSTOM_DIRECTIVES)

    def directive(result):
        args = (context.parameter("tm"), use("extension"), custom(), context.parameter("sink"))
        return (
            context.call_result("strtime_directive", *args)
            if result
            else _statement_of(context, context.call("strtime_directive", *args))
        )

    def nested(result):
        args = (
            context.parameter("tm"),
            context.parameter("config"),
            use("custom_format"),
            context.get(use("extension"), "directive"),
            context.parameter("sink"),
        )
        call = (
            context.call_result("strtime_format_custom", *args)
            if result
            else _statement_of(context, context.call("strtime_format_custom", *args))
        )
        return (
            context.block("nested", *_custom_text(context), context.yield_("nested", call))
            if result
            else context.sequence(*_custom_text(context), call)
        )

    def dispatch(result):
        return context.if_(is_custom(), nested(result), directive(result)) if top else directive(result)

    def catch():
        return context.sequence(push(context, "sink", "%"), context.set(use("position"), use("directive_start")))

    def after():
        return context.set(use("position"), context.get(use("extension"), "position"))

    strict = context.sequence(
        context.let("extension", context.call("strtime_extension_parse", context.parameter("fmt"), use("position"))),
        dispatch(False),
        after(),
    )
    parsed = context.sequence(
        context.let("extension", use("parsed_extension")),
        context.match(dispatch(True), [("ok", after()), ("err", catch())], bind="written"),
    )
    leniently = context.match(
        context.call_result("strtime_extension_parse", context.parameter("fmt"), use("position")),
        [("ok", parsed), ("err", catch())],
        bind="parsed_extension",
    )
    percent = context.sequence(
        _bump(context),
        context.if_(
            context.greater_or_equal(use("position"), use("length")),
            context.if_(
                lenient(),
                context.sequence(push(context, "sink", "%"), context.break_("format")),
                context.fail("strftime_unexpected_end_after_percent"),
            ),
        ),
        context.let("directive_start", use("position")),
        context.if_(lenient(), leniently, strict),
    )
    copy = context.sequence(
        context.let("i", context.constant_i64(0)),
        context.loop(
            "copy",
            context.if_(context.greater_or_equal(use("i"), use("sequence_length")), context.break_("copy")),
            push(context, "sink", _at(context, context.add(use("position"), use("i")))),
            _bump(context, "i"),
        ),
        context.set(use("position"), context.add(use("position"), use("sequence_length"))),
    )
    # lenient: the maximal invalid prefix is U+FFFD
    replace = context.sequence(
        *[push(context, "sink", context.constant_i32(value)) for value in "�".encode()],
        context.set(use("position"), context.subtract(use("position"), use("sequence_length"))),
    )
    unicode = context.sequence(
        context.let("sequence_length", context.call("strtime_utf8_length", context.parameter("fmt"), use("position"))),
        context.if_(
            context.greater(use("sequence_length"), context.constant_i64(0)),
            copy,
            context.if_(lenient(), replace, context.fail("strftime_invalid_utf8")),
        ),
    )
    literal = context.if_(
        context.less(use("current"), context.constant_i32(0x80)),
        context.sequence(push(context, "sink", use("current")), _bump(context)),
        unicode,
    )
    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("fmt"))),
        context.let("position", context.constant_i64(0)),
        context.loop(
            "format",
            context.if_(context.greater_or_equal(use("position"), use("length")), context.break_("format")),
            context.let("current", _at(context, use("position"))),
            context.if_(context.not_equal(use("current"), byte(context, "%")), literal, percent),
        ),
        done(context, "sink"),
    )


@function(
    "strtime_format_custom",
    [("tm", BROKEN_DOWN_TIME_REF), ("config", CONFIG), ("fmt", TEXT), ("custom", "i32"), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=LOOP_CALLS,
)
def strtime_format_custom(context):
    """A custom directive's format (`Custom::format_*`'s `format_with_config`): its failures name the directive
    `custom`. Its formats hold no custom directive."""
    return _format_loop(context, False)


@function(
    "broken_down_time_format_with_config",
    [("tm", BROKEN_DOWN_TIME_REF), ("config", CONFIG), ("fmt", TEXT), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=LOOP_CALLS + ["strtime_format_custom"],
)
def broken_down_time_format_with_config(context):
    """`BrokenDownTime::format_with_config` (and `to_string_with_config`)."""
    return _format_loop(context, True)


def _formatter(name, parameters, made, lenient, calls=()):
    """A format of the borrowed parameter `tm`, or (`made`) of the broken down time `made(context)` (bound first: the
    format borrows it), with the default config (lenient: the types' `strftime`)."""

    @function(
        name,
        parameters + [("sink", SINK)],
        "i64",
        fallible=True,
        calls=["broken_down_time_format_with_config", "strtime_config_new"]
        + list(calls)
        + (["strtime_config_lenient"] if lenient else []),
    )
    def gen(context):
        config = context.call("strtime_config_new")
        if lenient:
            config = context.call("strtime_config_lenient", config, _yes(context))
        tm = context.parameter("tm") if made is None else context.use("tm_made")
        formatted = context.return_(
            context.call(
                "broken_down_time_format_with_config", tm, config, context.parameter("fmt"), context.parameter("sink")
            )
        )
        return formatted if made is None else context.sequence(context.let("tm_made", made(context)), formatted)


# `BrokenDownTime::format` (and `to_string`), the module's `format`
_formatter("broken_down_time_format", [("tm", BROKEN_DOWN_TIME_REF), ("fmt", TEXT)], None, False)
_formatter("strtime_format", [("fmt", TEXT), ("tm", BROKEN_DOWN_TIME_REF)], None, False)
# the types' `strftime` (jiff's `Display` formats leniently)
for _type_name, _type in [
    ("date", DATE),
    ("time", TIME),
    ("datetime", DATETIME),
    ("timestamp", TIMESTAMP),
    ("zoned", ZONED_REF),
]:
    _formatter(
        _type_name + "_strftime",
        [(_type_name, _type), ("fmt", TEXT)],
        lambda context, type_name=_type_name: context.call(
            "broken_down_time_from_" + type_name, context.parameter(type_name)
        ),
        True,
        calls=["broken_down_time_from_" + _type_name],
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


def _date(year, month, day):
    return {"year": year, "month": month, "day": day}


def _time(hour, minute, second, nanosecond=0):
    return {"hour": hour, "minute": minute, "second": second, "subsec_nanosecond": nanosecond}


def _datetime(date, time):
    return {"date": date, "time": time}


def _offset(seconds):
    return {"seconds": seconds}


def _option(value):
    return {"none": None} if value is None else {"some": value}


def broken_down_time(**fields):
    """The JSON of a `broken_down_time` with the fields given (their values) and the others none."""
    assert set(fields) <= set(FIELD_TYPE), fields
    return {name: _option(fields.get(name)) for name, _, _, _ in FIELDS}


# every directive alone (and those taking colons or a dot)
SPECS = list(DIRECTIVES) + [".f", ":z", "::z", ":::z", ":Q"]
FORMAT_ALL = "|".join("%" + directive for directive in SPECS)
FLAGS = "_0-^#"
FORMAT_FLAGS = ["|".join("%" + flag + directive for directive in SPECS) for flag in FLAGS]
FORMAT_WIDTHS = ["|".join("%" + str(width) + directive for directive in SPECS) for width in [3, 25]]
# the widest width (an integer's zeros clamped to 20, a negative one's spaces not), flags with widths, the dot's
# precision, `%f`/`%N` precisions
FORMAT_EXTRA = [
    "%255Y|%255s|%255d|%_255Y|%0255Y|%-255Y|%255f|%255N|%.255f|%255.f",
    "%_10Y|%-10Y|%010e|%^10a|%#10p|%_3C|%05s|%_4y|%_6j|%^#B|%#Z|%^Z|%#a|%#P|%^P",
    "%1f|%3f|%6f|%9f|%12f|%1N|%3N|%6N|%12N|%.1f|%.3f|%.6f|%.9f|%.12f|%5.3f|%.f|%3.f|%:.3f",
    "x%%y|%n|%t|é%Y→%m|%:Y|%::d|%:::e|%:%|%^%|%10%|%-n",
]
FORMAT_TYPED = [FORMAT_ALL] + FORMAT_FLAGS + FORMAT_WIDTHS + FORMAT_EXTRA

DATES = [
    _date(2024, 7, 14),
    _date(2024, 1, 1),
    _date(2023, 1, 1),
    _date(2020, 12, 31),
    _date(2021, 1, 3),
    _date(2026, 12, 28),
    _date(-42, 3, 5),
    _date(-9999, 1, 1),
    _date(9999, 12, 31),
    _date(0, 2, 29),
    _date(5, 11, 30),
    _date(-1, 12, 31),
    _date(-100, 10, 4),
]
TIMES = [
    _time(0, 0, 0),
    _time(12, 0, 0),
    _time(23, 59, 59, 999_999_999),
    _time(1, 2, 3, 500_000_000),
    _time(13, 7, 8, 123_000),
    _time(11, 59, 59, 1),
    _time(9, 5, 7, 120),
]
DATETIMES = [
    _datetime(_date(2024, 7, 14), _time(16, 30, 9, 123_456_789)),
    _datetime(_date(5, 1, 1), _time(0, 0, 0)),
    _datetime(_date(-42, 12, 31), _time(12, 5, 6, 1000)),
    _datetime(_date(9999, 12, 31), _time(23, 59, 59, 999_999_999)),
    _datetime(_date(-9999, 1, 1), _time(0, 0, 0)),
    _datetime(_date(2021, 1, 3), _time(7, 8, 9, 10)),
]
STAMPS = [
    case_timestamp(0),
    case_timestamp(-1, -1),
    case_timestamp(UNIX_EPOCH_SECONDS_MIN),
    case_timestamp(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    case_timestamp(1_700_000_000, 123_456_789),
    case_timestamp(-1_577_923_200, 5),
]
# offsets with minutes and seconds, the widest ones
OFFSETS = [19800, -5415, 93599, -93599, 45, -3600]
ZONEDS = [
    zoned(case_timestamp(case_utc(2024, 7, 14, 16, 30, 9), 5), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 1, 14, 16, 30)), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 1, 14, 16, 30)), LORD_HOWE),
    zoned(case_timestamp(case_utc(2024, 7, 14)), LORD_HOWE),
    zoned(case_timestamp(case_utc(2024, 7, 14, 3)), EST),
    zoned(case_timestamp(case_utc(2024, 1, 14, 3)), EST),
    zoned(case_timestamp(0), UTC),
    zoned(case_timestamp(case_utc(1850, 1, 1)), NEW_YORK),
    *[zoned(case_timestamp(case_utc(2024, 7, 14, 1, 2, 3), 400), fixed(offset)) for offset in OFFSETS],
]

for _format in FORMAT_TYPED:
    for _argument in DATES:
        case("date_strftime", _argument, _format)
    for _argument in TIMES:
        case("time_strftime", _argument, _format)
    for _argument in DATETIMES:
        case("datetime_strftime", _argument, _format)
    for _argument in STAMPS:
        case("timestamp_strftime", _argument, _format)
for _format in [FORMAT_ALL, FORMAT_FLAGS[3], FORMAT_FLAGS[4], FORMAT_WIDTHS[1], FORMAT_EXTRA[0], FORMAT_EXTRA[1]]:
    for _argument in ZONEDS:
        case("zoned_strftime", _argument, _format)

# broken down times holding some fields (the printer's fallbacks on `to_date`/`to_timestamp`, and their errors)
NEW_YORK_TZ = NEW_YORK
PARTIAL = [
    broken_down_time(),
    broken_down_time(year=2024),
    broken_down_time(year=-42),
    broken_down_time(year=2024, day_of_year=60),
    broken_down_time(year=2023, day_of_year=366),
    broken_down_time(year=2023, week_sun=0, weekday="saturday"),
    broken_down_time(year=2023, week_sun=0, weekday="sunday"),
    broken_down_time(year=2024, week_sun=10, weekday="wednesday"),
    broken_down_time(year=2024, week_sun=0, weekday="sunday"),
    broken_down_time(year=2024, week_mon=0, weekday="sunday"),
    broken_down_time(year=2024, week_mon=0, weekday="monday"),
    broken_down_time(year=2024, week_mon=53, weekday="tuesday"),
    broken_down_time(year=2023, week_mon=53, weekday="sunday"),
    broken_down_time(year=9999, week_mon=53, weekday="sunday"),
    broken_down_time(iso_week_year=2020, iso_week=53, weekday="friday"),
    broken_down_time(year=2021, iso_week_year=2020, iso_week=53, weekday="friday"),
    broken_down_time(iso_week_year=2021, iso_week=53, weekday="friday"),
    broken_down_time(iso_week_year=-9999, iso_week=1, weekday="monday"),
    broken_down_time(weekday="thursday"),
    broken_down_time(year=2024, month=7, day=14, weekday="monday"),
    broken_down_time(year=2024, month=7, day=14, weekday="sunday"),
    broken_down_time(year=2023, month=2, day=29),
    broken_down_time(month=7, day=14),
    broken_down_time(year=2024, month=7),
    broken_down_time(year=2024, month=7, day=14, day_of_year=1, week_sun=3, week_mon=4, iso_week=9, iso_week_year=1999),
    broken_down_time(hour=16),
    broken_down_time(hour=0),
    broken_down_time(hour=12, minute=0),
    broken_down_time(hour=4, meridiem="am"),
    broken_down_time(hour=16, meridiem="pm"),
    broken_down_time(meridiem="pm"),
    broken_down_time(hour=1, minute=2),
    broken_down_time(minute=5),
    broken_down_time(hour=1, second=5),
    broken_down_time(hour=1, minute=2, subsec=5),
    broken_down_time(hour=1, minute=2, second=3, subsec=0),
    broken_down_time(hour=1, minute=2, second=3, subsec=5000),
    broken_down_time(subsec=7),
    broken_down_time(second=7),
    broken_down_time(offset=_offset(-18000)),
    broken_down_time(offset=_offset(-5415)),
    broken_down_time(offset=_offset(0)),
    broken_down_time(iana="America/New_York"),
    broken_down_time(iana="Etc/Unknown", offset=_offset(3600)),
    broken_down_time(timestamp=case_timestamp(1_700_000_000, 5)),
    broken_down_time(timestamp=case_timestamp(-1, -1), offset=_offset(3600), year=2024),
    broken_down_time(year=2024, month=7, day=14, hour=16, minute=30, second=9, subsec=0, offset=_offset(3600)),
    broken_down_time(year=2024, month=7, day=14, offset=_offset(3600)),
    broken_down_time(year=9999, month=12, day=31, hour=23, minute=59, second=59, offset=_offset(-93599)),
    broken_down_time(year=-9999, month=1, day=1, hour=0, minute=0, second=0, offset=_offset(93599)),
    broken_down_time(year=-42, month=3, day=5, hour=13, minute=7, second=1),
    broken_down_time(year=2024, month=7, day=14, hour=16, minute=30, tz=NEW_YORK_TZ),
    broken_down_time(year=2024, month=7, day=14, hour=16, minute=30, offset=_offset(-14400), tz=NEW_YORK_TZ),
    broken_down_time(timestamp=case_timestamp(case_utc(2024, 1, 14, 3)), tz=EST),
    broken_down_time(timestamp=case_timestamp(case_utc(2024, 1, 14, 3)), tz=fixed(-5415)),
    broken_down_time(timestamp=case_timestamp(case_utc(2024, 1, 14, 3)), tz=UTC),
]
LENIENT = {"custom": "default", "lenient": True}
POSIX_LENIENT = {"custom": "posix", "lenient": True}
STRICT = {"custom": "default", "lenient": False}
POSIX = {"custom": "posix", "lenient": False}
for _argument in PARTIAL:
    for _config in [LENIENT, POSIX_LENIENT]:
        case("broken_down_time_format_with_config", _argument, _config, FORMAT_ALL)
    case("broken_down_time_format_with_config", _argument, LENIENT, "%D|%F|%R|%T|%^c|%^r")

# strict: every directive alone on an empty broken down time, a date's, a time's and a timestamp's (each
# requirement's failure, inside a custom directive the custom failure)
FULL = broken_down_time(
    year=2024,
    month=7,
    day=14,
    hour=16,
    minute=30,
    second=9,
    subsec=123_456_789,
    offset=_offset(-14400),
    meridiem="pm",
    iana="America/New_York",
)
for _argument in [
    broken_down_time(),
    broken_down_time(year=2024, month=7, day=14),
    broken_down_time(hour=16, minute=30, second=9),
    broken_down_time(timestamp=case_timestamp(5)),
    FULL,
]:
    for _directive in SPECS:
        case("broken_down_time_format", _argument, "%" + _directive)
for _argument in [
    broken_down_time(),
    broken_down_time(year=2024, month=7, day=14),
    broken_down_time(hour=16, minute=30, second=9),
    FULL,
]:
    for _config in [STRICT, POSIX]:
        for _directive in ["c", "x", "X", "r", "^c", "^r", "#c", "_c", "5x"]:
            case("broken_down_time_format_with_config", _argument, _config, "<%" + _directive + ">")
for _argument in [
    broken_down_time(year=2024, month=7, day=14, hour=16, minute=30, tz=NEW_YORK_TZ),
    broken_down_time(timestamp=case_timestamp(5), tz=NEW_YORK_TZ),
]:
    case("broken_down_time_format", _argument, "%Z")
    case("broken_down_time_format", _argument, "%s|%Z")
for _format in ["%f", "%N", "%5f", "%5N", "%.f", "%.5f"]:
    case("broken_down_time_format", broken_down_time(subsec=0), _format)
    case("broken_down_time_format", broken_down_time(subsec=999_999_999), _format)
for _format in ["%00f", "%0N", "%00N", "%.0f", "%0.0f", "%_0f"]:
    case("broken_down_time_format", FULL, _format)
    case("broken_down_time_format_with_config", FULL, LENIENT, "a" + _format + "b")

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
for _format in BAD_FORMATS:
    case("broken_down_time_format", FULL, _format)
    case("broken_down_time_format_with_config", FULL, LENIENT, _format)
    case("broken_down_time_format_with_config", broken_down_time(), POSIX_LENIENT, _format + "|%Y")
for _format in ["", "plain text", "é→✓", "%%", "%Y-%m-%dT%H:%M:%S%.f%:z", "%A, %B %-d, %Y at %-I:%M %p (%Q)"]:
    case("broken_down_time_format", FULL, _format)
    case("strtime_format", _format, FULL)
case("strtime_format", "%Y|%c", broken_down_time(year=2024))
case("strtime_format", "%Y|%X", broken_down_time(year=2024))

# --- BrokenDownTime: construction, accessors, setters, conversions ---

case("broken_down_time_default")
for _argument in TIMES[:4]:
    case("meridiem_from_time", _argument)
for _argument in DATES[:4]:
    case("broken_down_time_from_date", _argument)
for _argument in TIMES:
    case("broken_down_time_from_time", _argument)
for _argument in DATETIMES:
    case("broken_down_time_from_datetime", _argument)
for _argument in [
    {"year": 2020, "week": 53, "weekday": "friday"},
    {"year": -9999, "week": 1, "weekday": "monday"},
    {"year": 9999, "week": 52, "weekday": "friday"},
]:
    case("broken_down_time_from_iso_week_date", _argument)
for _argument in STAMPS:
    case("broken_down_time_from_timestamp", _argument)
for _argument in ZONEDS[:8] + ZONEDS[8:10]:
    case("broken_down_time_from_zoned", _argument)

EVERY = broken_down_time(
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
    offset=_offset(-14400),
    weekday="sunday",
    meridiem="pm",
    timestamp=case_timestamp(1_720_989_009, 5),
    iana="America/New_York",
)
for _field, _type, _name, _bound in FIELDS:
    if _name is not None:
        case("broken_down_time_" + _name, EVERY)
        case("broken_down_time_" + _name, broken_down_time())

# setters: in range, out of range (both ends), none; the hour on a meridiem and the meridiem on an hour
for _field, _type, _name, _bound in FIELDS:
    if _name is None or _field in ("hour", "meridiem"):
        continue
    if _bound is not None:
        _bounds = spec.BOUND[_bound]
        values = [_bounds.min, _bounds.max, _bounds.min - 1, _bounds.max + 1, None]
    else:
        values = {
            "offset": [_offset(-93599), _offset(93599), _offset(0), None],
            "weekday": ["monday", "sunday", None],
            "timestamp": [case_timestamp(UNIX_EPOCH_SECONDS_MIN), case_timestamp(-1, -1), None],
            "iana": ["Europe/Paris", "", None],
        }[_field]
    for _value in values:
        case("broken_down_time_set_" + _name, broken_down_time(), _option(_value))
        case("broken_down_time_set_" + _name, EVERY, _option(_value))
for _value in [0, 4, 11, 12, 16, 23, -1, 24, None]:
    for _meridiem_name in [None, "am", "pm"]:
        case(
            "broken_down_time_set_hour",
            broken_down_time(meridiem=_meridiem_name) if _meridiem_name else broken_down_time(),
            _option(_value),
        )
for _hour in [None, 0, 4, 12, 16, 23]:
    for _meridiem_name in [None, "am", "pm"]:
        _base = broken_down_time(hour=_hour) if _hour is not None else broken_down_time()
        case("broken_down_time_set_meridiem", _base, _option(_meridiem_name))
case("broken_down_time_set_meridiem", broken_down_time(hour=16, meridiem="pm"), _option(None))
case("broken_down_time_set_meridiem", broken_down_time(hour=4, meridiem="am"), _option("pm"))

for _argument in PARTIAL + [EVERY, FULL]:
    case("broken_down_time_to_date", _argument)
    case("broken_down_time_to_datetime", _argument)
    case("broken_down_time_to_timestamp", _argument)
for _argument in PARTIAL[25:39] + [EVERY, broken_down_time(hour=23, minute=59, second=59, subsec=999_999_999)]:
    case("broken_down_time_to_time", _argument)

# --- Config ---

case("strtime_config_new")
for _config in [STRICT, POSIX, LENIENT, POSIX_LENIENT]:
    for _custom in ["default", "posix"]:
        case("strtime_config_custom", _config, _custom)
    for _lenient in [True, False]:
        case("strtime_config_lenient", _config, _lenient)

# --- the oracle (oracle.py) ---

_RUST_STRTIME = "jiff::fmt::strtime::"
_MERIDIEM_RUST = {"am": _RUST_STRTIME + "Meridiem::AM", "pm": _RUST_STRTIME + "Meridiem::PM"}
_CUSTOM_RUST = {"default": _RUST_STRTIME + "DefaultCustom::new()", "posix": _RUST_STRTIME + "PosixCustom::new()"}


def _rust_option(type_, value):
    """The Rust `Option` of an option field's JSON value."""
    from .oracle import rust_string

    if "none" in value:
        return "None"
    some, inner = value["some"], option_inner(type_)
    if inner in ("i8", "i16", "i32"):
        return "Some({})".format(some)
    rust = {
        OFFSET: lambda: "jiff::tz::Offset::from_seconds({}).unwrap()".format(some["seconds"]),
        WEEKDAY: lambda: "jiff::civil::Weekday::" + some.capitalize(),
        MERIDIEM: lambda: _MERIDIEM_RUST[some],
        TIMESTAMP: lambda: "jiff::Timestamp::new({}, {}).unwrap()".format(some["second"], some["nanosecond"]),
        TEXT: lambda: rust_string(some) + ".to_string()",
    }[inner]
    return "Some(" + rust() + ")"


def _rust_broken_down_time(broken_down_time_json):
    """`Bt` (the broken down time and its time zone's JSON) of a `broken_down_time`: every field set (the meridiem
    last: its JSON hour is the one it adjusts to), from a zoned datetime's when its time zone is set (jiff sets it in
    `From<&Zoned>` alone)."""
    from .oracle import rust_string

    tz = broken_down_time_json["tz"]
    if "some" in tz:
        start = _RUST_STRTIME + "BrokenDownTime::from(&jiff::Zoned::new(jiff::Timestamp::UNIX_EPOCH, {}))".format(
            _rust_registered_tz(tz["some"])
        )
        tz_rs = "Some({}.to_string())".format(rust_string(_tz_json(tz["some"])))
    else:
        start, tz_rs = _RUST_STRTIME + "BrokenDownTime::default()", "None"
    meridiem, hour = broken_down_time_json["meridiem"], broken_down_time_json["hour"]
    if "some" in meridiem and "some" in hour:
        assert hour["some"] % 12 + (12 if meridiem["some"] == "pm" else 0) == hour["some"], broken_down_time_json
    sets = ["t.set_meridiem(None);"]
    for name, type_, jiff_name, bound in FIELDS:
        if jiff_name is not None and name != "meridiem":
            sets.append(
                "t.set_{}({}){};".format(
                    jiff_name, _rust_option(type_, broken_down_time_json[name]), ".unwrap()" if bound else ""
                )
            )
    sets.append("t.set_meridiem({});".format(_rust_option(OPTION_MERIDIEM, meridiem)))
    return "Bt({{ let mut t = {}; {} t }}, {})".format(start, " ".join(sets), tz_rs)


def _rust_config(cf):
    return _RUST_STRTIME + "Config::new().custom({}).lenient({})".format(
        _CUSTOM_RUST[cf["custom"]], "true" if cf["lenient"] else "false"
    )


_BROKEN_DOWN_TIME_TEMPLATE = "Bt(" + _RUST_STRTIME + "BrokenDownTime::from({0}), None)"
_STRFTIME = "Ok::<String, jiff::Error>({{{0}0}}.strftime({{a1}}).to_string())"

ORACLE = {
    "broken_down_time_default": "Bt(" + _RUST_STRTIME + "BrokenDownTime::default(), None)",
    "meridiem_from_time": _RUST_STRTIME + "Meridiem::from({T0})",
    "broken_down_time_from_date": _BROKEN_DOWN_TIME_TEMPLATE.format("{D0}"),
    "broken_down_time_from_time": _BROKEN_DOWN_TIME_TEMPLATE.format("{T0}"),
    "broken_down_time_from_datetime": _BROKEN_DOWN_TIME_TEMPLATE.format("{DT0}"),
    "broken_down_time_from_iso_week_date": _BROKEN_DOWN_TIME_TEMPLATE.format("{I0}"),
    "broken_down_time_from_timestamp": _BROKEN_DOWN_TIME_TEMPLATE.format("{T0}"),
    "broken_down_time_from_zoned": "{{ let z = {ZD0}; Bt("
    + _RUST_STRTIME
    + "BrokenDownTime::from(&z), Some(tz_json(z.time_zone()))) }}",
    "broken_down_time_to_date": "{BT0}.0.to_date()",
    "broken_down_time_to_time": "{BT0}.0.to_time()",
    "broken_down_time_to_datetime": "{BT0}.0.to_datetime()",
    "broken_down_time_to_timestamp": "{BT0}.0.to_timestamp()",
    "strtime_config_new": "CfOut(" + _RUST_STRTIME + "Config::new())",
    "strtime_config_custom": "CfOut({CF0}.custom({CU1}))",
    "strtime_config_lenient": "CfOut({CF0}.lenient({a1}))",
    "broken_down_time_format": "{BT0}.0.to_string({a1})",
    "broken_down_time_format_with_config": "{BT0}.0.to_string_with_config(&{CF1}, {a2})",
    "strtime_format": _RUST_STRTIME + "format({a0}, {BT1}.0)",
    "date_strftime": _STRFTIME.format("D"),
    "time_strftime": _STRFTIME.format("T"),
    "datetime_strftime": _STRFTIME.format("DT"),
    "timestamp_strftime": _STRFTIME.format("T"),
    "zoned_strftime": _STRFTIME.format("ZD"),
}
for _field, _type, _name, _bound in FIELDS:
    if _name is None:
        continue
    ORACLE["broken_down_time_" + _name] = (
        "{BT0}.0." + _name + "()" + (".map(|s| s.to_string())" if _type == OPTION_TEXT else "")
    )
    if _bound is not None:
        ORACLE["broken_down_time_set_" + _name] = "{{ let mut b = {BT0}; b.0.set_" + _name + "({OP1}).map(|_| b) }}"
    else:
        ORACLE["broken_down_time_set_" + _name] = "{{ let mut b = {BT0}; b.0.set_" + _name + "({OP1}); b }}"

ORACLE_ARGS = {
    BROKEN_DOWN_TIME: ("BT", _rust_broken_down_time),
    CONFIG: ("CF", _rust_config),
    **{
        type_: ("OP", lambda value, type_=type_: _rust_option(type_, value))
        for type_ in [OPTION_I8, OPTION_I32, OPTION_OFFSET, OPTION_WEEKDAY, OPTION_MERIDIEM]
    },
    **{
        type_: ("OP", lambda value, type_=type_: _rust_option(type_, value))
        for type_ in [OPTION_TIMESTAMP, OPTION_TEXT]
    },
}

ORACLE_ENUM_ARGS = {CUSTOM: ("CU", _CUSTOM_RUST)}


def _broken_down_time_out_rust():
    """`Bt`'s `Out`: every field by its accessor, the time zone (no accessor) by the JSON carried."""
    parts, args = [], []
    for name, type_, jiff_name, _ in FIELDS:
        parts.append('\\"{}\\":{{}}'.format(name))
        args.append("tz" if name == "tz" else "t.{}().out()".format(jiff_name))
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
""" + _broken_down_time_out_rust()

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
    return {"directive": byte_of(directive), "colons": colons, "requirement": _REQUIREMENTS[rest]}


def oracle_error(text):
    """The `[variant, payload]` of a strftime (or a broken down time's conversion) error's text, or None for another
    error's."""
    from .oracle import error_of

    if text.startswith(_FAILED_STRFTIME):
        text = text[len(_FAILED_STRFTIME) :]
        if text.startswith("%") and " failed: " + _FAILED_STRFTIME in text:
            head, inner = text.split(" failed: " + _FAILED_STRFTIME, 1)
            assert len(head) == 2, text
            cause = {"failed_strftime": _failure(inner)}
            return ["strftime_directive_failure", {"directive": byte_of(head[1]), "colons": 0, "cause": cause}]
        if text.startswith("%") and " failed: " in text:
            failure = _failure(text)
            cause = {"format": failure["requirement"]}
            return [
                "strftime_directive_failure",
                {"directive": failure["directive"], "colons": failure["colons"], "cause": cause},
            ]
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
    found = _between(text, "invalid number of `:` in `%", "` directive")
    if found is not None:
        return ["strftime_colon_count", byte_of(found[0])]
    found = _between(text, "expected to find specifier directive after flag `", "`, but found end of format string")
    if found is not None:
        return ["strftime_expected_directive_after_flag", byte_of(found[0])]
    found = _between(text, "found unrecognized specifier directive `", "` following `%.`")
    if found is not None:
        return ["strftime_unknown_directive_after_dot", byte_of(found[0])]
    found = _between(text, "found unrecognized specifier directive `", "`")
    if found is not None:
        return ["strftime_unknown_directive", byte_of(found[0])]
    for kind in ["monday", "sunday"]:
        found = _between(text, "weekday `", "` is not valid for " + kind.capitalize() + " based week number")
        if found is not None:
            return ["strtime_invalid_weekday_" + kind, found[0].lower()]
    found = _between(text, "parsed weekday `", "` does not match weekday `", "` from parsed date")
    if found is not None:
        return ["strtime_mismatch_weekday", {"parsed": found[0].lower(), "got": found[1].lower()}]
    return None
