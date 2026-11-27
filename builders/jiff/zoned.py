"""Zoned datetimes (jiff zoned.rs `Zoned`, tz/ambiguous.rs `AmbiguousZoned`, the `to_zoned` conversions of
`Timestamp`, `civil::DateTime`, `civil::Date` and `TimeZone`) and time zone equality (`TimeZone`'s `PartialEq`), over
the tz area.

A zoned datetime is the struct `zoned`: jiff's `ZonedInner`, its timestamp, the civil datetime and offset of it in
its time zone, and the time zone. `zoned_equal`/`zoned_compare` compare the timestamps alone (jiff's
`PartialEq`/`Ord`); `zoned_compare` is the `Ordering` as -1, 0, 1. An ambiguous zoned datetime is the struct
`ambiguous_zoned`: the ambiguous timestamp (tz.py's `ambiguous_timestamp`) and the time zone; the time zone context
jiff adds to its errors names the zone only (text), so they are the ambiguous timestamp's.

Time zones are equal when of the same kind: UTC, unknown, fixed zones of the same offset, POSIX zones alike field by
field (`posix_tz_equal`), TZif zones of the same name and checksum (`tzif_checksum`: jiff-core's masked CRC32C of the
TZif bytes its parse consumed, `tzif`'s `end`).

The forms looking a zone up in the time zone database (`TimeZone::get`, the types' `in_tz`) are tzdb.py's; the
arithmetic is zoned_arith.py's and zoned_relative.py's, the series series.py's. Not ported: `Zoned::now` (it reads the
system's clock and zone), the `into_*` forms (the same as the `to_*` ones without ownership), `memory_usage`."""

import datetime as python_datetime
import io
import struct as python_struct
import zoneinfo

from .civil import DATE, DATETIME, ERA_YEAR, ISO_WEEK_DATE, TIME, WEEKDAY
from .offset import OFFSET
from .posix import AMBIGUOUS, tz_of, tz_text
from .posix import TZ as POSIX_TZ
from .spec import (
    FIXTURES,
    OFFSET_TOTAL_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    function,
    option,
    ref_,
    struct,
)
from .spec import case_timestamp, case_utc, case_wall
from .text import bytes_loop
from .timestamp import TIMESTAMP
from .tz import (
    AMBIGUOUS_TIMESTAMP,
    DISAMBIGUATION,
    RESOLVERS,
    TIME_ZONE,
    TZ_REF,
    UNKNOWN,
    UTC,
    WALL_MAX,
    WALL_MIN,
    _json,
    _rust_tz,
    ambiguous_timestamp_of,
    fixed,
    fold,
    gap,
    offset_of,
    posix,
    tzif,
    unambiguous,
)
from .tzif import BYTES, tzif_of

ZONED = struct("zoned", ("timestamp", TIMESTAMP), ("datetime", DATETIME), ("offset", OFFSET), ("time_zone", TIME_ZONE))
AMBIGUOUS_ZONED = struct("ambiguous_zoned", ("timestamp", AMBIGUOUS_TIMESTAMP), ("time_zone", TIME_ZONE))
# borrowed zoned datetimes (jiff's `&Zoned`, `&AmbiguousZoned`): what reads one takes
ZONED_REF = ref_(ZONED)
AMBIGUOUS_ZONED_REF = ref_(AMBIGUOUS_ZONED)

TZ_KINDS = ["utc", "unknown", "fixed", "posix", "tzif"]


def _yes(context):
    return context.constant(True, "bool")


def _no(context):
    return context.constant(False, "bool")


def _all(context, *conditions):
    out = conditions[0]
    for condition in conditions[1:]:
        out = context.and_(out, condition)
    return out


def _seconds_equal(context, left, right):
    return context.equal(context.get(left, "seconds"), context.get(right, "seconds"))


# --- time zone equality ---


@function("tzif_checksum", [("data", BYTES), ("end", "i64")], "i64", calls=["bytes_byte"])
def tzif_checksum(context):
    """jiff-core's `crc32::sum` of the bytes `0..end`: the CRC32C (Castagnoli, reflected polynomial 0x82F63B78,
    bit by bit), rotated right 15 bits and offset by 0xA282EAD8 (Snappy's mask), as a u32."""

    def constant(value):
        return context.constant_i64(value)

    def crc():
        return context.use("crc")

    byte = context.wrap(context.call("bytes_byte", context.parameter("data"), context.use("i")), "i64")
    bit = context.if_(
        context.equal(context.and_(crc(), constant(1)), constant(1)),
        context.set(crc(), context.xor(context.shift_right(crc(), constant(1)), constant(0x82F63B78))),
        context.set(crc(), context.shift_right(crc(), constant(1))),
    )
    return context.sequence(
        context.let("crc", constant(0xFFFFFFFF)),
        context.let("i", constant(0)),
        bytes_loop(
            context,
            "bytes",
            "i",
            lambda: context.parameter("end"),
            context.set(crc(), context.xor(crc(), byte)),
            context.let("bit", constant(0)),
            bytes_loop(context, "bits", "bit", lambda: constant(8), bit),
        ),
        context.set(crc(), context.xor(crc(), constant(0xFFFFFFFF))),
        context.let(
            "masked",
            context.and_(
                context.or_(context.shift_right(crc(), constant(15)), context.shift_left(crc(), constant(17))),
                constant(0xFFFFFFFF),
            ),
        ),
        context.return_(context.and_(context.add(context.use("masked"), constant(0xA282EAD8)), constant(0xFFFFFFFF))),
    )


def _same_variant(context, value, variants, variant, then):
    """`match value()`: `then(payload)` for `variant`, false for the other `variants`."""
    name = context.fresh("payload")
    arms = [
        (candidate, then(lambda: context.use(name)) if candidate == variant else _no(context)) for candidate in variants
    ]
    return context.match(value(), arms, bind=name)


def _posix_day_equal(context, left, right):
    """The POSIX days `left()`, `right()` alike (their kind and its fields; weekdays by their Monday-zero number)."""
    kinds = ["julian_one", "julian_zero", "weekday_of_month"]
    name = context.fresh("left_day")

    def left_day():
        return context.use(name)

    def weekday_equal(right_day):
        def monday_zero(day):
            return context.call("weekday_to_monday_zero", context.get(day, "weekday"))

        return _all(
            context,
            context.equal(context.get(left_day(), "month"), context.get(right_day(), "month")),
            context.equal(context.get(left_day(), "week"), context.get(right_day(), "week")),
            context.equal(monday_zero(left_day()), monday_zero(right_day())),
        )

    arms = []
    for kind in kinds:
        then = (
            weekday_equal if kind == "weekday_of_month" else (lambda right_day: context.equal(left_day(), right_day()))
        )
        arms.append((kind, _same_variant(context, right, kinds, kind, then)))
    return context.match(left(), arms, bind=name)


def _day_time_equal(context, left, right):
    return context.and_(
        _posix_day_equal(context, lambda: context.get(left(), "date"), lambda: context.get(right(), "date")),
        context.equal(context.get(left(), "time", "second"), context.get(right(), "time", "second")),
    )


@function(
    "posix_tz_equal", [("left", POSIX_TZ), ("right", POSIX_TZ)], "bool", calls=["text_equal", "weekday_to_monday_zero"]
)
def posix_tz_equal(context):
    """jiff-core's derived `PartialEq` of POSIX time zones: the abbreviations, offsets and DST rules alike."""

    def left(*fields):
        return context.get(context.parameter("left"), *fields)

    def right(*fields):
        return context.get(context.parameter("right"), *fields)

    left_dst, right_dst = (lambda *fields: context.get(context.use("left_dst"), *fields)), (
        lambda *fields: context.get(context.use("right_dst"), *fields)
    )

    def dst_equal():
        return _all(
            context,
            context.call("text_equal", left_dst("abbrev"), right_dst("abbrev")),
            _seconds_equal(context, left_dst("offset"), right_dst("offset")),
            _day_time_equal(context, lambda: left_dst("rule", "start"), lambda: right_dst("rule", "start")),
            _day_time_equal(context, lambda: left_dst("rule", "end"), lambda: right_dst("rule", "end")),
        )

    dst = context.match(
        left("dst"),
        [
            ("some", context.match(right("dst"), [("some", dst_equal()), ("none", _no(context))], bind="right_dst")),
            ("none", context.match(right("dst"), [("some", _no(context)), ("none", _yes(context))])),
        ],
        bind="left_dst",
    )
    return context.return_(
        _all(
            context,
            context.call("text_equal", left("std_abbrev"), right("std_abbrev")),
            _seconds_equal(context, left("std_offset"), right("std_offset")),
            dst,
        )
    )


@function(
    "time_zone_equal",
    [("left", TZ_REF), ("right", TZ_REF)],
    "bool",
    calls=["posix_tz_equal", "text_equal", "tzif_checksum", "posix_zone_view", "tzif_zone_view"],
)
def time_zone_equal(context):
    """jiff's `PartialEq` of time zones: the same kind, and the same offset (fixed), the same POSIX time zone, or
    the same name (an option: unnamed zones' are equal) and checksum (TZif)."""

    def left_tzif(*fields):
        return context.get(context.call("tzif_zone_view", context.use("left_zone")), *fields)

    def view(right):
        return context.call("tzif_zone_view", right())

    def checksum(zone):
        """The checksum of the TZif zone view `zone()` makes."""
        return context.call("tzif_checksum", context.get(zone(), "data"), context.get(zone(), "tzif", "end"))

    def tzif_equal(right):
        # the same name: both none (unnamed), or both some of the same text
        some = context.match(
            context.get(view(right), "name"),
            [
                ("some", context.call("text_equal", context.use("left_name"), context.use("right_name"))),
                ("none", _no(context)),
            ],
            bind="right_name",
        )
        none = context.match(
            context.get(view(right), "name"), [("some", _no(context)), ("none", _yes(context))], bind="right_name"
        )
        name = context.match(left_tzif("name"), [("some", some), ("none", none)], bind="left_name")
        return context.if_(name, context.equal(checksum(left_tzif), checksum(lambda: view(right))), _no(context))

    then = {
        "utc": lambda right: _yes(context),
        "unknown": lambda right: _yes(context),
        "fixed": lambda right: _seconds_equal(context, context.use("left_zone"), right()),
        "posix": lambda right: context.call(
            "posix_tz_equal",
            context.call("posix_zone_view", context.use("left_zone")),
            context.call("posix_zone_view", right()),
        ),
        "tzif": tzif_equal,
    }
    arms = [
        (kind, _same_variant(context, lambda: context.parameter("right"), TZ_KINDS, kind, then[kind]))
        for kind in TZ_KINDS
    ]
    return context.return_(context.match(context.parameter("left"), arms, bind="left_zone"))


# --- construction ---


def _zoned(context, timestamp, datetime, offset, tz):
    return context.new(ZONED, timestamp=timestamp, datetime=datetime, offset=offset, time_zone=tz)


@function(
    "zoned_new",
    [("timestamp", TIMESTAMP), ("tz", TIME_ZONE)],
    ZONED,
    calls=["time_zone_to_offset", "offset_to_datetime"],
)
def zoned_new(context):
    """`Zoned::new`: the time zone's offset at the timestamp, and the civil datetime of the timestamp at it."""
    datetime = context.call("offset_to_datetime", context.use("offset"), context.parameter("timestamp"))
    return context.sequence(
        context.let(
            "offset", context.call("time_zone_to_offset", context.parameter("tz"), context.parameter("timestamp"))
        ),
        context.return_(
            _zoned(context, context.parameter("timestamp"), datetime, context.use("offset"), context.parameter("tz"))
        ),
    )


@function("timestamp_to_zoned", [("timestamp", TIMESTAMP), ("tz", TIME_ZONE)], ZONED, calls=["zoned_new"])
def timestamp_to_zoned(context):
    return context.return_(context.call("zoned_new", context.parameter("timestamp"), context.parameter("tz")))


@function("zoned_with_time_zone", [("zoned", ZONED_REF), ("tz", TIME_ZONE)], ZONED, calls=["zoned_new"])
def zoned_with_time_zone(context):
    return context.return_(
        context.call("zoned_new", context.get(context.parameter("zoned"), "timestamp"), context.parameter("tz"))
    )


@function("zoned_unix_epoch", [], ZONED, calls=["zoned_new", "timestamp_unix_epoch", "time_zone_utc"])
def zoned_unix_epoch(context):
    """`Zoned::UNIX_EPOCH`: the Unix epoch in UTC."""
    return context.return_(
        context.call("zoned_new", context.call("timestamp_unix_epoch"), context.call("time_zone_utc"))
    )


@function(
    "datetime_to_zoned",
    [("datetime", DATETIME), ("tz", TIME_ZONE)],
    ZONED,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp", "offset_to_timestamp", "zoned_new"],
)
def datetime_to_zoned(context):
    """`DateTime::to_zoned`: an unambiguous datetime keeps itself and its offset; in a gap or fold, the timestamp of
    the offset before it, as `Zoned::new` makes it (jiff's `compatible`, written out)."""

    def datetime():
        return context.parameter("datetime")

    def ambiguous(offset):
        return context.return_(
            context.call(
                "zoned_new",
                context.call("offset_to_timestamp", context.get(offset, "before"), datetime()),
                context.parameter("tz"),
            )
        )

    unambiguous = context.sequence(
        context.let("ts", context.call("offset_to_timestamp", context.use("offset"), datetime())),
        context.return_(_zoned(context, context.use("ts"), datetime(), context.use("offset"), context.parameter("tz"))),
    )
    return context.sequence(
        context.let("ambiguous", context.call("time_zone_to_ambiguous_timestamp", context.parameter("tz"), datetime())),
        context.match(
            context.get(context.use("ambiguous"), "offset"),
            [
                ("unambiguous", unambiguous),
                ("gap", ambiguous(context.use("offset"))),
                ("fold", ambiguous(context.use("offset"))),
            ],
            bind="offset",
        ),
    )


@function(
    "date_to_zoned",
    [("date", DATE), ("tz", TIME_ZONE)],
    ZONED,
    fallible=True,
    calls=["date_to_datetime", "time_min", "datetime_to_zoned"],
)
def date_to_zoned(context):
    """`Date::to_zoned`: the date at midnight."""
    datetime = context.call("date_to_datetime", context.parameter("date"), context.call("time_min"))
    return context.return_(context.call("datetime_to_zoned", datetime, context.parameter("tz")))


@function(
    "time_zone_to_ambiguous_zoned",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    AMBIGUOUS_ZONED,
    calls=["time_zone_to_ambiguous_timestamp", "time_zone_clone"],
)
def time_zone_to_ambiguous_zoned(context):
    """jiff's `TimeZone::to_ambiguous_zoned` (`&self`): the zone cloned into it."""
    ambiguous = context.call("time_zone_to_ambiguous_timestamp", context.parameter("tz"), context.parameter("datetime"))
    return context.return_(
        context.new(
            AMBIGUOUS_ZONED, timestamp=ambiguous, time_zone=context.call("time_zone_clone", context.parameter("tz"))
        )
    )


@function(
    "time_zone_to_zoned",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    ZONED,
    fallible=True,
    calls=["time_zone_to_ambiguous_zoned", "ambiguous_zoned_compatible"],
)
def time_zone_to_zoned(context):
    """`TimeZone::to_zoned`: the ambiguous zoned datetime's `compatible` one."""
    ambiguous = context.call("time_zone_to_ambiguous_zoned", context.parameter("tz"), context.parameter("datetime"))
    return context.return_(context.call("ambiguous_zoned_compatible", ambiguous))


# --- ambiguous zoned datetimes ---


def _ambiguous_field(context, *fields):
    return context.get(context.parameter("ambiguous"), *fields)


@function("ambiguous_zoned_time_zone", [("ambiguous", AMBIGUOUS_ZONED_REF)], TIME_ZONE, calls=["time_zone_clone"])
def ambiguous_zoned_time_zone(context):
    """jiff's `&TimeZone` of it, cloned."""
    return context.return_(context.call("time_zone_clone", _ambiguous_field(context, "time_zone")))


@function("ambiguous_zoned_datetime", [("ambiguous", AMBIGUOUS_ZONED_REF)], DATETIME)
def ambiguous_zoned_datetime(context):
    return context.return_(_ambiguous_field(context, "timestamp", "datetime"))


@function("ambiguous_zoned_offset", [("ambiguous", AMBIGUOUS_ZONED_REF)], AMBIGUOUS)
def ambiguous_zoned_offset(context):
    return context.return_(_ambiguous_field(context, "timestamp", "offset"))


@function(
    "ambiguous_zoned_is_ambiguous",
    [("ambiguous", AMBIGUOUS_ZONED_REF)],
    "bool",
    calls=["ambiguous_timestamp_is_ambiguous"],
)
def ambiguous_zoned_is_ambiguous(context):
    return context.return_(context.call("ambiguous_timestamp_is_ambiguous", _ambiguous_field(context, "timestamp")))


def _zoned_resolve_function(resolver):
    """`AmbiguousZoned::<resolver>`: the ambiguous timestamp's, in the time zone."""
    callee = "ambiguous_timestamp_" + resolver

    @function(
        "ambiguous_zoned_" + resolver,
        [("ambiguous", AMBIGUOUS_ZONED)],
        ZONED,
        fallible=True,
        calls=[callee, "zoned_new"],
    )
    def gen(context):
        return context.sequence(
            context.let("ts", context.call(callee, _ambiguous_field(context, "timestamp"))),
            context.return_(context.call("zoned_new", context.use("ts"), _ambiguous_field(context, "time_zone"))),
        )


for _resolver in RESOLVERS:
    _zoned_resolve_function(_resolver)


@function(
    "ambiguous_zoned_disambiguate",
    [("ambiguous", AMBIGUOUS_ZONED), ("option", DISAMBIGUATION)],
    ZONED,
    fallible=True,
    calls=["ambiguous_timestamp_disambiguate", "zoned_new"],
)
def ambiguous_zoned_disambiguate(context):
    """`AmbiguousZoned::disambiguate`: the option's resolver (the ambiguous timestamp's, in the time zone)."""
    return context.sequence(
        context.let(
            "ts",
            context.call(
                "ambiguous_timestamp_disambiguate", _ambiguous_field(context, "timestamp"), context.parameter("option")
            ),
        ),
        context.return_(context.call("zoned_new", context.use("ts"), _ambiguous_field(context, "time_zone"))),
    )


# --- accessors ---


def _zoned_field(context, *fields):
    return context.get(context.parameter("zoned"), *fields)


def _getter_function(name, return_type, *path):
    @function("zoned_" + name, [("zoned", ZONED_REF)], return_type)
    def gen(context):
        return context.return_(_zoned_field(context, *path))


@function("zoned_time_zone", [("zoned", ZONED_REF)], TIME_ZONE, calls=["time_zone_clone"])
def zoned_time_zone(context):
    """jiff's `&TimeZone` of it, cloned."""
    return context.return_(context.call("time_zone_clone", _zoned_field(context, "time_zone")))


@function("zoned_clone", [("zoned", ZONED_REF)], ZONED, calls=["time_zone_clone"])
def zoned_clone(context):
    """jiff's `Clone`: the same zoned datetime, its zone cloned."""
    fields = {name: _zoned_field(context, name) for name in ["timestamp", "datetime", "offset"]}
    return context.return_(
        context.new(ZONED, **fields, time_zone=context.call("time_zone_clone", _zoned_field(context, "time_zone")))
    )


for _name, _return_type, _path in [
    ("timestamp", TIMESTAMP, ["timestamp"]),
    ("datetime", DATETIME, ["datetime"]),
    ("date", DATE, ["datetime", "date"]),
    ("time", TIME, ["datetime", "time"]),
    ("offset", OFFSET, ["offset"]),
]:
    _getter_function(_name, _return_type, *_path)
for _name, _return_type in [("year", "i16"), ("month", "i8"), ("day", "i8")]:
    _getter_function(_name, _return_type, "datetime", "date", _name)
for _name, _return_type in [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")]:
    _getter_function(_name, _return_type, "datetime", "time", _name)

# the datetime's own queries (time.py's `datetime_<name>`)
QUERIES = [
    ("era_year", ERA_YEAR),
    ("weekday", WEEKDAY),
    ("day_of_year", "i16"),
    ("day_of_year_no_leap", option("i16")),
    ("days_in_month", "i8"),
    ("days_in_year", "i16"),
    ("in_leap_year", "bool"),
    ("iso_week_date", ISO_WEEK_DATE),
    ("millisecond", "i16"),
    ("microsecond", "i16"),
    ("nanosecond", "i16"),
]


def _query_function(name, return_type):
    @function("zoned_" + name, [("zoned", ZONED_REF)], return_type, calls=["datetime_" + name])
    def gen(context):
        return context.return_(context.call("datetime_" + name, _zoned_field(context, "datetime")))


for _name, _return_type in QUERIES:
    _query_function(_name, _return_type)


def _timestamp_compare(context, left, right):
    """-1, 0 or 1: the timestamp `left()` before, at or after `right()` (by the second, then the nanosecond)."""

    def less(field):
        return context.less(context.get(left(), field), context.get(right(), field))

    def greater(field):
        return context.greater(context.get(left(), field), context.get(right(), field))

    def constant(value):
        return context.constant(value, "i8")

    by_nanosecond = context.if_(
        less("nanosecond"), constant(-1), context.if_(greater("nanosecond"), constant(1), constant(0))
    )
    return context.if_(less("second"), constant(-1), context.if_(greater("second"), constant(1), by_nanosecond))


@function("zoned_equal", [("zoned", ZONED_REF), ("other", ZONED_REF)], "bool")
def zoned_equal(context):
    """jiff's `PartialEq` of zoned datetimes: the same timestamp (the time zones aside)."""

    def timestamp_of(name):
        return context.get(context.parameter(name), "timestamp")

    return context.return_(
        context.and_(
            context.equal(context.get(timestamp_of("zoned"), "second"), context.get(timestamp_of("other"), "second")),
            context.equal(
                context.get(timestamp_of("zoned"), "nanosecond"), context.get(timestamp_of("other"), "nanosecond")
            ),
        )
    )


@function("zoned_compare", [("zoned", ZONED_REF), ("other", ZONED_REF)], "i8")
def zoned_compare(context):
    """jiff's `Ord` of zoned datetimes: their timestamps'."""
    return context.return_(
        _timestamp_compare(
            context,
            lambda: _zoned_field(context, "timestamp"),
            lambda: context.get(context.parameter("other"), "timestamp"),
        )
    )


# --- moves: the civil datetime's, in the time zone again (`DateTime::to_zoned`) ---


def _move_function(name, parameters=()):
    """`zoned_<name>`: the civil datetime's `datetime_<name>`, in the time zone (fallible: the datetime may not
    convert to a timestamp)."""
    callee = "datetime_" + name
    parameters = list(parameters)

    calls = [callee, "datetime_to_zoned", "time_zone_clone"]

    @function("zoned_" + name, [("zoned", ZONED_REF)] + parameters, ZONED, fallible=True, calls=calls)
    def gen(context):
        moved = context.call(
            callee, _zoned_field(context, "datetime"), *[context.parameter(name) for name, _ in parameters]
        )
        tz = context.call("time_zone_clone", _zoned_field(context, "time_zone"))
        return context.sequence(
            context.let("datetime", moved),
            context.return_(context.call("datetime_to_zoned", context.use("datetime"), tz)),
        )


_MOVES = ["start_of_day", "first_of_month", "last_of_month", "first_of_year", "last_of_year", "tomorrow", "yesterday"]
for _name in _MOVES:
    _move_function(_name)
_move_function("nth_weekday_of_month", [("nth", "i8"), ("weekday", WEEKDAY)])
_move_function("nth_weekday", [("nth", "i32"), ("weekday", WEEKDAY)])


@function(
    "zoned_end_of_day",
    [("zoned", ZONED_REF)],
    ZONED,
    fallible=True,
    calls=[
        "datetime_end_of_day",
        "time_zone_to_ambiguous_timestamp",
        "offset_to_timestamp",
        "zoned_new",
        "time_zone_clone",
    ],
)
def zoned_end_of_day(context):
    """`Zoned::end_of_day`: the civil day's last datetime at its offset, or (in a gap or fold) the offset after."""

    def after():
        return context.get(context.use("offset"), "after")

    ambiguous = context.call("time_zone_to_ambiguous_timestamp", _zoned_field(context, "time_zone"), context.use("end"))
    offset = context.match(
        context.get(context.use("ambiguous"), "offset"),
        [("unambiguous", context.use("offset")), ("gap", after()), ("fold", after())],
        bind="offset",
    )
    return context.sequence(
        context.let("end", context.call("datetime_end_of_day", _zoned_field(context, "datetime"))),
        context.let("ambiguous", ambiguous),
        context.let("ts", context.call("offset_to_timestamp", offset, context.use("end"))),
        context.return_(
            context.call(
                "zoned_new", context.use("ts"), context.call("time_zone_clone", _zoned_field(context, "time_zone"))
            )
        ),
    )


# --- tests: case values (a zoned datetime's offset and civil datetime computed with Python's zoneinfo over the
# fixture's TZif data, or TZif data holding a POSIX zone's text as its footer; the oracle checks each) ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


OFFSET_SECONDS_MAX = OFFSET_TOTAL_SECONDS_MAX
TS_MIN, TS_MAX = case_timestamp(UNIX_EPOCH_SECONDS_MIN), case_timestamp(UNIX_EPOCH_SECONDS_MAX, 999_999_999)

NEW_YORK = tzif("fat_new_york", "America/New_York")
NEW_YORK_SLIM = tzif("new_york", "America/New_York")
LORD_HOWE = tzif("fat_lord_howe", "Australia/Lord_Howe")
APIA = tzif("fat_apia", "Pacific/Apia")
SAO_PAULO = tzif("sao_paulo", "America/Sao_Paulo")
EST = posix("EST5EDT,M3.2.0,M11.1.0")
IST, FIXED_MIN, FIXED_MAX = fixed(19800), fixed(-OFFSET_SECONDS_MAX), fixed(OFFSET_SECONDS_MAX)

_ZONE_INFO = {}


def _posix_data(text):
    """TZif data of no transitions and one local time type whose footer is the POSIX time zone `text`."""
    header = python_struct.pack(">6I", 0, 0, 0, 0, 1, 4)
    block = python_struct.pack(">iBB", 0, 0, 0) + b"UTC\0"
    return b"TZif2" + bytes(15) + header + block + b"TZif2" + bytes(15) + header + block + b"\n" + text.encode() + b"\n"


def _zone_info(tz):
    key = _json(tz)
    if key not in _ZONE_INFO:
        data = FIXTURES[tz["tzif"]["data"]] if "tzif" in tz else _posix_data(tz_text(tz["posix"]))
        _ZONE_INFO[key] = zoneinfo.ZoneInfo.from_file(io.BytesIO(data))
    return _ZONE_INFO[key]


def _fixed_seconds(tz):
    """The offset of a zone without transitions (UTC, unknown, fixed), else None."""
    if tz in (UTC, UNKNOWN):
        return 0
    return tz["fixed"]["seconds"] if "fixed" in tz else None


def _offset_at(tz, timestamp):
    """The zone's offset at the timestamp (jiff-core looks up its second)."""
    seconds = _fixed_seconds(tz)
    if seconds is not None:
        return seconds
    return int(python_datetime.datetime.fromtimestamp(timestamp["second"], _zone_info(tz)).utcoffset().total_seconds())


def _civil_from_days(days):
    """(year, month, day) of the Unix epoch day `days` (proleptic Gregorian)."""
    days += 719468
    era = days // 146097
    day_of_era = days - era * 146097
    year_of_era = (day_of_era - day_of_era // 1460 + day_of_era // 36524 - day_of_era // 146096) // 365
    day_of_year = day_of_era - (365 * year_of_era + year_of_era // 4 - year_of_era // 100)
    month_position = (5 * day_of_year + 2) // 153
    month = month_position + 3 if month_position < 10 else month_position - 9
    return year_of_era + era * 400 + (month <= 2), month, day_of_year - (153 * month_position + 2) // 5 + 1


def _datetime_at(timestamp, offset):
    """The civil datetime of the timestamp at the offset (`Offset::to_datetime`)."""
    day, second_of_day = divmod(timestamp["second"] + offset, 86400)
    nanosecond = timestamp["nanosecond"]
    if nanosecond < 0:
        day, second_of_day = divmod(day * 86400 + second_of_day - 1, 86400)
        nanosecond += 1_000_000_000
    return case_wall(
        *_civil_from_days(day), second_of_day // 3600, second_of_day // 60 % 60, second_of_day % 60, nanosecond
    )


def zoned(timestamp, tz):
    """The zoned datetime of the timestamp in the zone (`Zoned::new`)."""
    offset = _offset_at(tz, timestamp)
    return {
        "timestamp": timestamp,
        "datetime": _datetime_at(timestamp, offset),
        "offset": offset_of(offset),
        "time_zone": tz,
    }


def _ambiguous_offset(tz, datetime):
    seconds = _fixed_seconds(tz)
    if seconds is not None:
        return unambiguous(seconds)
    date, time = datetime["date"], datetime["time"]
    naive = python_datetime.datetime(
        date["year"], date["month"], date["day"], time["hour"], time["minute"], time["second"]
    )
    before, after = [
        int(naive.replace(tzinfo=_zone_info(tz), fold=fold_flag).utcoffset().total_seconds()) for fold_flag in (0, 1)
    ]
    if before == after:
        return unambiguous(before)
    return gap(before, after) if after > before else fold(before, after)


def ambiguous_zoned(tz, datetime):
    """The ambiguous zoned datetime of the civil datetime in the zone (`TimeZone::to_ambiguous_zoned`)."""
    return {"timestamp": ambiguous_timestamp_of(datetime, _ambiguous_offset(tz, datetime)), "time_zone": tz}


# time zone equality: checksums of the valid fixtures, POSIX zones alike or not, every kind against the others
for _fixture in [
    "new_york",
    "london",
    "lord_howe",
    "kolkata",
    "utc",
    "honolulu",
    "sao_paulo",
    "v1_new_york",
    "minimal_v1",
    "minimal_v2",
    "v2_dst_rule_only",
    "fat_new_york",
    "fat_london",
    "fat_lord_howe",
    "fat_apia",
    "fat_casablanca",
]:
    case("tzif_checksum", _fixture, tzif_of(FIXTURES[_fixture])["end"])
_POSIX = [
    "EST5EDT,M3.2.0,M11.1.0",
    "EST5EDT4,M3.2.0/2,M11.1.0/02:00:00",
    "EST5EDT,M3.2.0,M11.1.1",
    "EST5EDT,M3.2.0,M11.2.0",
    "EST5EDT,M3.2.0,M12.1.0",
    "EST5EDT,M3.2.0,M11.1.0/3",
    "EST5EDT3,M3.2.0,M11.1.0",
    "EST5DST,M3.2.0,M11.1.0",
    "XST5EDT,M3.2.0,M11.1.0",
    "EST4EDT,M3.2.0,M11.1.0",
    "EST5EDT,J60,M11.1.0",
    "EST5EDT,59,M11.1.0",
    "EST5",
    "JST-9",
]
for _text in _POSIX:
    case("posix_tz_equal", tz_of(_POSIX[0]), tz_of(_text))
    case("posix_tz_equal", tz_of(_text), tz_of(_text))
case("posix_tz_equal", tz_of("EST5EDT,J60,M11.1.0"), tz_of("EST5EDT,59,M11.1.0"))
case("posix_tz_equal", tz_of("EST5EDT,J60,M11.1.0"), tz_of("EST5EDT,J61,M11.1.0"))
case("posix_tz_equal", tz_of("EST5EDT,59,M11.1.0"), tz_of("EST5EDT,60,M11.1.0"))
case("posix_tz_equal", tz_of("EST5"), tz_of("EST5EDT,M3.2.0,M11.1.0"))
# the unnamed zone (tz.py) differs from every named one of the same data
_EQUALITY_ZONES = [
    UTC,
    UNKNOWN,
    fixed(3600),
    EST,
    NEW_YORK,
    NEW_YORK_SLIM,
    tzif("new_york", "US/Eastern"),
    tzif("fat_new_york", None),
]
for _first in _EQUALITY_ZONES:
    for _second in _EQUALITY_ZONES:
        case("time_zone_equal", _first, _second)
for _first, _second in [
    (fixed(3600), fixed(-3600)),
    (EST, posix("EST5EDT4,M3.2.0/2,M11.1.0/02:00:00")),
    (EST, posix("EST5EDT,M3.2.0,M11.1.1")),
    (NEW_YORK_SLIM, tzif("v1_new_york", "America/New_York")),
    (tzif("utc", "UTC"), UTC),
]:
    case("time_zone_equal", _first, _second)

# construction
_COMMON_TIMESTAMPS = [case_timestamp(case_utc(2024, 7, 1, 12), 123_456_789), case_timestamp(0), case_timestamp(-1, -1)]
_ALL_ZONES = [UTC, UNKNOWN, IST, FIXED_MIN, FIXED_MAX, EST, NEW_YORK, NEW_YORK_SLIM, LORD_HOWE, APIA, SAO_PAULO]
for _tz in _ALL_ZONES:
    for _timestamp in _COMMON_TIMESTAMPS:
        case("zoned_new", _timestamp, _tz)
_NEW_YORK_TIMESTAMPS = [
    case_timestamp(case_utc(2024, 3, 10, 7) - 1, 999_999_999),
    case_timestamp(case_utc(2024, 3, 10, 7)),
    case_timestamp(case_utc(2024, 11, 3, 6) - 1),
    case_timestamp(case_utc(2024, 11, 3, 6)),
    case_timestamp(case_utc(1800, 1, 1)),
    case_timestamp(case_utc(2100, 7, 1)),
]
for _timestamp in _NEW_YORK_TIMESTAMPS:
    case("zoned_new", _timestamp, NEW_YORK)
for _tz in [UTC, IST, FIXED_MIN, FIXED_MAX]:
    for _timestamp in [TS_MIN, TS_MAX]:
        case("zoned_new", _timestamp, _tz)
for _timestamp, _tz in [
    (_COMMON_TIMESTAMPS[0], NEW_YORK),
    (TS_MIN, FIXED_MIN),
    (TS_MAX, UTC),
    (_NEW_YORK_TIMESTAMPS[4], NEW_YORK_SLIM),
]:
    case("timestamp_to_zoned", _timestamp, _tz)
case("zoned_unix_epoch")
for _zoned_datetime, _tz in [
    (zoned(_COMMON_TIMESTAMPS[0], NEW_YORK), LORD_HOWE),
    (zoned(TS_MAX, UTC), FIXED_MAX),
    (zoned(TS_MIN, FIXED_MIN), NEW_YORK),
]:
    case("zoned_with_time_zone", _zoned_datetime, _tz)
case("zoned_with_time_zone", zoned(_COMMON_TIMESTAMPS[0], UTC), UTC)

# civil datetimes in zones: unambiguous, in a gap or fold (at their edges), a skipped day, the extremes
_WALLS = [
    (NEW_YORK, case_wall(2024, 7, 1, 12)),
    (NEW_YORK, case_wall(2024, 3, 10, 2, 30)),
    (NEW_YORK, case_wall(2024, 3, 10, 1, 59, 59, 999_999_999)),
    (NEW_YORK, case_wall(2024, 3, 10, 3)),
    (NEW_YORK, case_wall(2024, 11, 3, 1, 30)),
    (NEW_YORK, case_wall(2024, 11, 3, 0, 59, 59, 999_999_999)),
    (NEW_YORK, case_wall(2024, 11, 3, 2)),
    (NEW_YORK_SLIM, case_wall(2024, 3, 10, 2, 30)),
    (EST, case_wall(2024, 3, 10, 2, 30)),
    (EST, case_wall(2024, 11, 3, 1, 30)),
    (APIA, case_wall(2011, 12, 30, 12)),
    (LORD_HOWE, case_wall(2024, 4, 7, 1, 45)),
    (LORD_HOWE, case_wall(2024, 10, 6, 2, 15)),
    (SAO_PAULO, case_wall(2018, 11, 4)),
    (UTC, WALL_MAX),
    (UTC, WALL_MIN),
    (FIXED_MAX, WALL_MAX),
    (FIXED_MAX, WALL_MIN),
    (FIXED_MIN, WALL_MIN),
    (FIXED_MIN, WALL_MAX),
    (UNKNOWN, case_wall(2024, 7, 1, 12)),
]
for _tz, _datetime in _WALLS:
    case("datetime_to_zoned", _datetime, _tz)
    case("time_zone_to_zoned", _tz, _datetime)
    case("time_zone_to_ambiguous_zoned", _tz, _datetime)
for _date, _tz in [
    ({"year": 2018, "month": 11, "day": 4}, SAO_PAULO),
    ({"year": 2024, "month": 3, "day": 10}, NEW_YORK),
    ({"year": 9999, "month": 12, "day": 31}, UTC),
    ({"year": 9999, "month": 12, "day": 31}, FIXED_MAX),
    ({"year": -9999, "month": 1, "day": 1}, UTC),
    ({"year": -9999, "month": 1, "day": 1}, FIXED_MIN),
]:
    case("date_to_zoned", _date, _tz)

# ambiguous zoned datetimes
_AMBIGUOUS_ZONEDS = [
    ambiguous_zoned(_tz, _datetime) for _tz, _datetime in _WALLS[:2] + _WALLS[4:5] + _WALLS[8:16] + _WALLS[19:20]
]
for _first in _AMBIGUOUS_ZONEDS:
    for _name in ["time_zone", "datetime", "offset", "is_ambiguous"] + RESOLVERS:
        case("ambiguous_zoned_" + _name, _first)
for _first in _AMBIGUOUS_ZONEDS[1:3]:
    for _disambiguation in ["compatible", "earlier", "later", "reject"]:
        case("ambiguous_zoned_disambiguate", _first, _disambiguation)

# accessors
_ZONEDS = [
    zoned(_COMMON_TIMESTAMPS[0], NEW_YORK),
    zoned(TS_MIN, FIXED_MIN),
    zoned(TS_MAX, FIXED_MAX),
    zoned(case_timestamp(-1, -1), UTC),
    zoned(case_timestamp(case_utc(2024, 3, 10, 12)), EST),
    zoned(case_timestamp(case_utc(2023, 12, 31, 23)), IST),
]
_ACCESSORS = ["timestamp", "datetime", "date", "time", "offset", "time_zone", "year", "month", "day"]
_ACCESSORS += ["hour", "minute", "second", "subsec_nanosecond"] + [name for name, _ in QUERIES]
for _zoned_datetime in _ZONEDS:
    for _name in _ACCESSORS:
        case("zoned_" + _name, _zoned_datetime)
for _first, _second in [
    (_ZONEDS[0], zoned(_COMMON_TIMESTAMPS[0], UTC)),
    (_ZONEDS[0], zoned(case_timestamp(case_utc(2024, 7, 1, 12), 123_456_790), NEW_YORK)),
    (_ZONEDS[1], _ZONEDS[2]),
    (_ZONEDS[2], _ZONEDS[1]),
    (_ZONEDS[3], zoned(case_timestamp(-1), UTC)),
    (_ZONEDS[3], zoned(case_timestamp(-1, -2), IST)),
]:
    case("zoned_equal", _first, _second)
    case("zoned_compare", _first, _second)

# moves: across a gap or fold, into a skipped day or a gap at midnight, past the extremes
_MOVED = [
    zoned(case_timestamp(case_utc(2024, 7, 1, 12)), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 3, 9, 7, 30)), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 11, 2, 5, 30)), NEW_YORK),
    zoned(case_timestamp(case_utc(2024, 3, 9, 7, 30)), EST),
    zoned(case_timestamp(case_utc(2018, 11, 4, 14)), SAO_PAULO),
    zoned(case_timestamp(case_utc(2018, 11, 3, 14)), SAO_PAULO),
    zoned(case_timestamp(case_utc(2011, 12, 28, 22)), APIA),
    zoned(case_timestamp(case_utc(2024, 4, 5, 15, 15)), LORD_HOWE),
    zoned(TS_MAX, UTC),
    zoned(TS_MIN, UTC),
    zoned(TS_MIN, FIXED_MIN),
    zoned(TS_MAX, FIXED_MAX),
]
for _zoned_datetime in _MOVED:
    for _name in _MOVES + ["end_of_day"]:
        case("zoned_" + _name, _zoned_datetime)
    for _nth, _weekday in [(1, "sunday"), (-1, "friday")]:
        case("zoned_nth_weekday_of_month", _zoned_datetime, _nth, _weekday)
    for _nth, _weekday in [(1, "sunday"), (-2, "monday")]:
        case("zoned_nth_weekday", _zoned_datetime, _nth, _weekday)


# --- the oracle (oracle.py) ---


def _rust_registered_tz(tz):
    """The jiff `TimeZone` of the JSON `tz` (tz.py's), registered with its JSON (`reg_tz`: a zoned result prints its
    time zone as the JSON of the equal registered one)."""
    from .oracle import rust_string

    return "reg_tz({}, {})".format(_rust_tz(tz), rust_string(_json(tz)))


def _rust_zoned(zoned_value):
    from .oracle import rust_string

    timestamp = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()".format(**zoned_value["timestamp"])
    return "zoned_of({}, {}, {})".format(
        timestamp, _rust_registered_tz(zoned_value["time_zone"]), rust_string(_json(zoned_value))
    )


def _rust_ambiguous_zoned(ambiguous):
    from .oracle import rust_string
    from .time import _jiff_datetime

    timestamp = ambiguous["timestamp"]
    return "az_of({}, {}, {})".format(
        _rust_registered_tz(ambiguous["time_zone"]),
        _jiff_datetime(timestamp["datetime"]),
        rust_string(_json(timestamp["offset"])),
    )


ORACLE = {
    "tzif_checksum": "jiff_core::tz::tzif::TimeZone::parse({B0}).unwrap().checksum as i64",
    "posix_tz_equal": "{P0}.0 == {P1}.0",
    "time_zone_equal": "{TZ0} == {TZ1}",
    "zoned_new": "jiff::Zoned::new({T0}, {TZ1})",
    "timestamp_to_zoned": "{T0}.to_zoned({TZ1})",
    "zoned_with_time_zone": "{ZD0}.with_time_zone({TZ1})",
    "zoned_unix_epoch": "zoned_unix_epoch()",
    "datetime_to_zoned": "{DT0}.to_zoned({TZ1})",
    "date_to_zoned": "{D0}.to_zoned({TZ1})",
    "time_zone_to_ambiguous_zoned": "AzOut({TZ0}.to_ambiguous_zoned({DT1}))",
    "time_zone_to_zoned": "{TZ0}.to_zoned({DT1})",
    "ambiguous_zoned_time_zone": "TzOut(tz_json({AZ0}.time_zone()))",
    "ambiguous_zoned_datetime": "{AZ0}.datetime()",
    "ambiguous_zoned_offset": "AmbOut({AZ0}.offset())",
    "ambiguous_zoned_is_ambiguous": "{AZ0}.is_ambiguous()",
    "ambiguous_zoned_disambiguate": "{AZ0}.disambiguate(jiff::tz::Disambiguation::{DA1})",
    "zoned_time_zone": "TzOut(tz_json({ZD0}.time_zone()))",
    "zoned_equal": "{ZD0} == {ZD1}",
    "zoned_compare": "{ZD0}.cmp(&{ZD1})",
    "zoned_nth_weekday_of_month": "{ZD0}.nth_weekday_of_month({a1}, jiff::civil::Weekday::{W2})",
    "zoned_nth_weekday": "{ZD0}.nth_weekday({a1}, jiff::civil::Weekday::{W2})",
}
for _resolver in RESOLVERS:
    ORACLE["ambiguous_zoned_" + _resolver] = "{AZ0}." + _resolver + "()"
for _name in [accessor for accessor in _ACCESSORS if accessor != "time_zone"] + _MOVES + ["end_of_day"]:
    ORACLE["zoned_" + _name] = "{ZD0}." + _name + "()"

ORACLE_ARGS = {
    TIME_ZONE: ("TZ", _rust_registered_tz),
    ZONED: ("ZD", _rust_zoned),
    AMBIGUOUS_ZONED: ("AZ", _rust_ambiguous_zoned),
}

ORACLE_ENUM_ARGS = {}

# `reg_tz`/`tz_json`: the registry of the cases' time zones and their JSON (a zoned datetime prints its time zone
# as the equal registered one's JSON, all equal ones' alike); `Out` of `Zoned`; `AzOut` (an ambiguous zoned
# datetime); `zoned_of`, `az_of` (a case's zoned and ambiguous zoned datetimes, checked against their JSON).
ORACLE_OUT = r"""
thread_local! {
    static TZS: std::cell::RefCell<Vec<(jiff::tz::TimeZone, String)>> = std::cell::RefCell::new(Vec::new());
}

fn reg_tz(tz: jiff::tz::TimeZone, json: &str) -> jiff::tz::TimeZone {
    TZS.with(|t| t.borrow_mut().push((tz.clone(), json.to_string())));
    tz
}

fn tz_json(tz: &jiff::tz::TimeZone) -> String {
    TZS.with(|t| {
        let t = t.borrow();
        let found: Vec<&String> = t.iter().filter(|(z, _)| z == tz).map(|(_, j)| j).collect();
        assert!(!found.is_empty(), "unregistered time zone");
        assert!(found.iter().all(|j| *j == found[0]), "equal time zones of different JSON");
        found[0].clone()
    })
}

impl Out for jiff::Zoned {
    fn out(&self) -> String {
        format!(
            "{{\"timestamp\":{},\"datetime\":{},\"offset\":{},\"time_zone\":{}}}",
            self.timestamp().out(),
            self.datetime().out(),
            self.offset().out(),
            tz_json(self.time_zone())
        )
    }
}

struct AzOut(jiff::tz::AmbiguousZoned);

impl Out for AzOut {
    fn out(&self) -> String {
        format!(
            "{{\"timestamp\":{{\"datetime\":{},\"offset\":{}}},\"time_zone\":{}}}",
            self.0.datetime().out(),
            AmbOut(self.0.offset()).out(),
            tz_json(self.0.time_zone())
        )
    }
}

fn zoned_of(ts: jiff::Timestamp, tz: jiff::tz::TimeZone, json: &str) -> jiff::Zoned {
    let z = jiff::Zoned::new(ts, tz);
    assert_eq!(z.out(), json);
    z
}

fn az_of(tz: jiff::tz::TimeZone, dt: jiff::civil::DateTime, offset: &str) -> jiff::tz::AmbiguousZoned {
    let a = tz.to_ambiguous_zoned(dt);
    assert_eq!(AmbOut(a.offset()).out(), offset);
    a
}

fn zoned_unix_epoch() -> jiff::Zoned {
    reg_tz(jiff::tz::TimeZone::UTC, "\"utc\"");
    jiff::Zoned::UNIX_EPOCH
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

_IN_TIME_ZONE = "error converting datetime to instant in time zone "


def oracle_error(text):
    """The `[variant, payload]` of a zoned error's text, or None for another error's: the time zone context
    (`InTimeZone`, naming the zone) is the inner error's."""
    from .oracle import error_of

    if text.startswith(_IN_TIME_ZONE):
        return error_of(text[text.index(": ", len(_IN_TIME_ZONE)) + 2 :])
    return None
