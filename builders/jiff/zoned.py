"""Zoned datetimes (jiff zoned.rs `Zoned`, tz/ambiguous.rs `AmbiguousZoned`, the `to_zoned` conversions of
`Timestamp`, `civil::DateTime`, `civil::Date` and `TimeZone`) and time zone equality (`TimeZone`'s `PartialEq`), over
the tz area.

A zoned datetime is the struct `zoned`: jiff's `ZonedInner`, its timestamp, the civil datetime and offset of it in
its time zone, and the time zone. `zoned_eq`/`zoned_cmp` compare the timestamps alone (jiff's `PartialEq`/`Ord`);
`zoned_cmp` is the `Ordering` as -1, 0, 1. An ambiguous zoned datetime is the struct `ambiguous_zoned`: the ambiguous
timestamp (tz.py's `ambiguous_timestamp`) and the time zone; the time zone context jiff adds to its errors names
the zone only (text), so they are the ambiguous timestamp's.

Time zones are equal when of the same kind: UTC, unknown, fixed zones of the same offset, POSIX zones alike field by
field (`posix_tz_eq`), TZif zones of the same name and checksum (`tzif_checksum`: jiff-core's masked CRC32C of the
TZif bytes its parse consumed, `tzif`'s `end`).

The forms looking a zone up in the time zone database (`TimeZone::get`, the types' `in_tz`) are tzdb.py's; the
arithmetic is zoned_arith.py's and zoned_relative.py's, the series series.py's. Not ported: `Zoned::now` (it reads the
system's clock and zone), the `into_*` forms (the same as the `to_*` ones without ownership), `memory_usage`."""

import datetime as pydt
import io
import struct as pystruct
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
    fn,
    option,
    ref_,
    struct,
)
from .spec import case_ts, case_utc, case_wall
from .text import bytes_loop
from .timestamp import TS
from .tz import (
    AMBIGUOUS_TS,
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
    ats,
    fixed,
    fold,
    gap,
    off,
    posix,
    tzif,
    unambiguous,
)
from .tzif import BYTES, tzif_of

ZONED = struct("zoned", ("timestamp", TS), ("datetime", DATETIME), ("offset", OFFSET), ("time_zone", TIME_ZONE))
AMBIGUOUS_ZONED = struct("ambiguous_zoned", ("timestamp", AMBIGUOUS_TS), ("time_zone", TIME_ZONE))
# borrowed zoned datetimes (jiff's `&Zoned`, `&AmbiguousZoned`): what reads one takes
ZONED_REF = ref_(ZONED)
AMBIGUOUS_ZONED_REF = ref_(AMBIGUOUS_ZONED)

TZ_KINDS = ["utc", "unknown", "fixed", "posix", "tzif"]


def _yes(c):
    return c.k(True, "bool")


def _no(c):
    return c.k(False, "bool")


def _all(c, *conds):
    out = conds[0]
    for cond in conds[1:]:
        out = c.and_(out, cond)
    return out


def _seconds_eq(c, a, b):
    return c.eq(c.get(a, "seconds"), c.get(b, "seconds"))


# --- time zone equality ---


@fn("tzif_checksum", [("data", BYTES), ("end", "i64")], "i64", calls=["bytes_byte"])
def tzif_checksum(c):
    """jiff-core's `crc32::sum` of the bytes `0..end`: the CRC32C (Castagnoli, reflected polynomial 0x82F63B78,
    bit by bit), rotated right 15 bits and offset by 0xA282EAD8 (Snappy's mask), as a u32."""
    k = lambda n: c.k64(n)  # noqa: E731
    crc = lambda: c.v("crc")  # noqa: E731
    byte = c.wrap(c.call("bytes_byte", c.p("data"), c.v("i")), "i64")
    bit = c.if_(
        c.eq(c.and_(crc(), k(1)), k(1)),
        c.set(crc(), c.xor(c.shr(crc(), k(1)), k(0x82F63B78))),
        c.set(crc(), c.shr(crc(), k(1))),
    )
    return c.seq(
        c.let("crc", k(0xFFFFFFFF)),
        c.let("i", k(0)),
        bytes_loop(
            c,
            "bytes",
            "i",
            lambda: c.p("end"),
            c.set(crc(), c.xor(crc(), byte)),
            c.let("bit", k(0)),
            bytes_loop(c, "bits", "bit", lambda: k(8), bit),
        ),
        c.set(crc(), c.xor(crc(), k(0xFFFFFFFF))),
        c.let("masked", c.and_(c.or_(c.shr(crc(), k(15)), c.shl(crc(), k(17))), k(0xFFFFFFFF))),
        c.ret(c.and_(c.add(c.v("masked"), k(0xA282EAD8)), k(0xFFFFFFFF))),
    )


def _same_variant(c, value, variants, variant, then):
    """`match value()`: `then(payload)` for `variant`, false for the other `variants`."""
    name = c.fresh("b")
    arms = [(v, then(lambda: c.v(name)) if v == variant else _no(c)) for v in variants]
    return c.match(value(), arms, bind=name)


def _posix_day_eq(c, a, b):
    """The POSIX days `a()`, `b()` alike (their kind and its fields; weekdays by their Monday-zero number)."""
    kinds = ["julian_one", "julian_zero", "weekday_of_month"]
    name = c.fresh("a")
    x = lambda: c.v(name)  # noqa: E731

    def weekday_eq(y):
        mz = lambda w: c.call("weekday_to_monday_zero", c.get(w, "weekday"))  # noqa: E731
        return _all(
            c,
            c.eq(c.get(x(), "month"), c.get(y(), "month")),
            c.eq(c.get(x(), "week"), c.get(y(), "week")),
            c.eq(mz(x()), mz(y())),
        )

    arms = []
    for kind in kinds:
        then = weekday_eq if kind == "weekday_of_month" else (lambda y: c.eq(x(), y()))
        arms.append((kind, _same_variant(c, b, kinds, kind, then)))
    return c.match(a(), arms, bind=name)


def _day_time_eq(c, a, b):
    return c.and_(
        _posix_day_eq(c, lambda: c.get(a(), "date"), lambda: c.get(b(), "date")),
        c.eq(c.get(a(), "time", "second"), c.get(b(), "time", "second")),
    )


@fn("posix_tz_eq", [("a", POSIX_TZ), ("b", POSIX_TZ)], "bool", calls=["text_eq", "weekday_to_monday_zero"])
def posix_tz_eq(c):
    """jiff-core's derived `PartialEq` of POSIX time zones: the abbreviations, offsets and DST rules alike."""
    a = lambda *f: c.get(c.p("a"), *f)  # noqa: E731
    b = lambda *f: c.get(c.p("b"), *f)  # noqa: E731
    x, y = (lambda *f: c.get(c.v("da"), *f)), (lambda *f: c.get(c.v("db"), *f))

    def dst_eq():
        return _all(
            c,
            c.call("text_eq", x("abbrev"), y("abbrev")),
            _seconds_eq(c, x("offset"), y("offset")),
            _day_time_eq(c, lambda: x("rule", "start"), lambda: y("rule", "start")),
            _day_time_eq(c, lambda: x("rule", "end"), lambda: y("rule", "end")),
        )

    dst = c.match(
        a("dst"),
        [
            ("some", c.match(b("dst"), [("some", dst_eq()), ("none", _no(c))], bind="db")),
            ("none", c.match(b("dst"), [("some", _no(c)), ("none", _yes(c))])),
        ],
        bind="da",
    )
    return c.ret(
        _all(
            c,
            c.call("text_eq", a("std_abbrev"), b("std_abbrev")),
            _seconds_eq(c, a("std_offset"), b("std_offset")),
            dst,
        )
    )


@fn(
    "time_zone_eq",
    [("a", TZ_REF), ("b", TZ_REF)],
    "bool",
    calls=["posix_tz_eq", "text_eq", "tzif_checksum", "posix_zone_view", "tzif_zone_view"],
)
def time_zone_eq(c):
    """jiff's `PartialEq` of time zones: the same kind, and the same offset (fixed), the same POSIX time zone, or
    the same name (an option: unnamed zones' are equal) and checksum (TZif)."""
    x = lambda *f: c.get(c.call("tzif_zone_view", c.v("za")), *f)  # noqa: E731
    view = lambda y: c.call("tzif_zone_view", y())  # noqa: E731

    def checksum(z):
        return c.call("tzif_checksum", c.get(z, "data"), c.get(z, "tzif", "end"))

    def tzif_eq(y):
        # the same name: both none (unnamed), or both some of the same text
        some = c.match(
            c.get(view(y), "name"),
            [("some", c.call("text_eq", c.v("na"), c.v("nb"))), ("none", _no(c))],
            bind="nb",
        )
        none = c.match(c.get(view(y), "name"), [("some", _no(c)), ("none", _yes(c))], bind="nc")
        name = c.match(x("name"), [("some", some), ("none", none)], bind="na")
        return c.if_(name, c.eq(checksum(x()), checksum(view(y))), _no(c))

    then = {
        "utc": lambda y: _yes(c),
        "unknown": lambda y: _yes(c),
        "fixed": lambda y: _seconds_eq(c, c.v("za"), y()),
        "posix": lambda y: c.call("posix_tz_eq", c.call("posix_zone_view", c.v("za")), c.call("posix_zone_view", y())),
        "tzif": tzif_eq,
    }
    arms = [(kind, _same_variant(c, lambda: c.p("b"), TZ_KINDS, kind, then[kind])) for kind in TZ_KINDS]
    return c.ret(c.match(c.p("a"), arms, bind="za"))


# --- construction ---


def _zoned(c, timestamp, datetime, offset, tz):
    return c.new(ZONED, timestamp=timestamp, datetime=datetime, offset=offset, time_zone=tz)


@fn("zoned_new", [("timestamp", TS), ("tz", TIME_ZONE)], ZONED, calls=["time_zone_to_offset", "offset_to_datetime"])
def zoned_new(c):
    """`Zoned::new`: the time zone's offset at the timestamp, and the civil datetime of the timestamp at it."""
    datetime = c.call("offset_to_datetime", c.v("offset"), c.p("timestamp"))
    return c.seq(
        c.let("offset", c.call("time_zone_to_offset", c.p("tz"), c.p("timestamp"))),
        c.ret(_zoned(c, c.p("timestamp"), datetime, c.v("offset"), c.p("tz"))),
    )


@fn("timestamp_to_zoned", [("timestamp", TS), ("tz", TIME_ZONE)], ZONED, calls=["zoned_new"])
def timestamp_to_zoned(c):
    return c.ret(c.call("zoned_new", c.p("timestamp"), c.p("tz")))


@fn("zoned_with_time_zone", [("zoned", ZONED_REF), ("tz", TIME_ZONE)], ZONED, calls=["zoned_new"])
def zoned_with_time_zone(c):
    return c.ret(c.call("zoned_new", c.get(c.p("zoned"), "timestamp"), c.p("tz")))


@fn("zoned_unix_epoch", [], ZONED, calls=["zoned_new", "timestamp_unix_epoch", "time_zone_utc"])
def zoned_unix_epoch(c):
    """`Zoned::UNIX_EPOCH`: the Unix epoch in UTC."""
    return c.ret(c.call("zoned_new", c.call("timestamp_unix_epoch"), c.call("time_zone_utc")))


@fn(
    "datetime_to_zoned",
    [("datetime", DATETIME), ("tz", TIME_ZONE)],
    ZONED,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp", "offset_to_timestamp", "zoned_new"],
)
def datetime_to_zoned(c):
    """`DateTime::to_zoned`: an unambiguous datetime keeps itself and its offset; in a gap or fold, the timestamp of
    the offset before it, as `Zoned::new` makes it (jiff's `compatible`, written out)."""
    dt = lambda: c.p("datetime")  # noqa: E731

    def ambiguous(o):
        return c.ret(c.call("zoned_new", c.call("offset_to_timestamp", c.get(o, "before"), dt()), c.p("tz")))

    unambiguous = c.seq(
        c.let("ts", c.call("offset_to_timestamp", c.v("o"), dt())),
        c.ret(_zoned(c, c.v("ts"), dt(), c.v("o"), c.p("tz"))),
    )
    return c.seq(
        c.let("amb", c.call("time_zone_to_ambiguous_timestamp", c.p("tz"), dt())),
        c.match(
            c.get(c.v("amb"), "offset"),
            [("unambiguous", unambiguous), ("gap", ambiguous(c.v("o"))), ("fold", ambiguous(c.v("o")))],
            bind="o",
        ),
    )


@fn(
    "date_to_zoned",
    [("date", DATE), ("tz", TIME_ZONE)],
    ZONED,
    fallible=True,
    calls=["date_to_datetime", "time_min", "datetime_to_zoned"],
)
def date_to_zoned(c):
    """`Date::to_zoned`: the date at midnight."""
    dt = c.call("date_to_datetime", c.p("date"), c.call("time_min"))
    return c.ret(c.call("datetime_to_zoned", dt, c.p("tz")))


@fn(
    "time_zone_to_ambiguous_zoned",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    AMBIGUOUS_ZONED,
    calls=["time_zone_to_ambiguous_timestamp", "time_zone_clone"],
)
def time_zone_to_ambiguous_zoned(c):
    """jiff's `TimeZone::to_ambiguous_zoned` (`&self`): the zone cloned into it."""
    ambiguous = c.call("time_zone_to_ambiguous_timestamp", c.p("tz"), c.p("datetime"))
    return c.ret(c.new(AMBIGUOUS_ZONED, timestamp=ambiguous, time_zone=c.call("time_zone_clone", c.p("tz"))))


@fn(
    "time_zone_to_zoned",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    ZONED,
    fallible=True,
    calls=["time_zone_to_ambiguous_zoned", "ambiguous_zoned_compatible"],
)
def time_zone_to_zoned(c):
    """`TimeZone::to_zoned`: the ambiguous zoned datetime's `compatible` one."""
    ambiguous = c.call("time_zone_to_ambiguous_zoned", c.p("tz"), c.p("datetime"))
    return c.ret(c.call("ambiguous_zoned_compatible", ambiguous))


# --- ambiguous zoned datetimes ---


def _az(c, *fields):
    return c.get(c.p("ambiguous"), *fields)


@fn("ambiguous_zoned_time_zone", [("ambiguous", AMBIGUOUS_ZONED_REF)], TIME_ZONE, calls=["time_zone_clone"])
def ambiguous_zoned_time_zone(c):
    """jiff's `&TimeZone` of it, cloned."""
    return c.ret(c.call("time_zone_clone", _az(c, "time_zone")))


@fn("ambiguous_zoned_datetime", [("ambiguous", AMBIGUOUS_ZONED_REF)], DATETIME)
def ambiguous_zoned_datetime(c):
    return c.ret(_az(c, "timestamp", "datetime"))


@fn("ambiguous_zoned_offset", [("ambiguous", AMBIGUOUS_ZONED_REF)], AMBIGUOUS)
def ambiguous_zoned_offset(c):
    return c.ret(_az(c, "timestamp", "offset"))


@fn(
    "ambiguous_zoned_is_ambiguous",
    [("ambiguous", AMBIGUOUS_ZONED_REF)],
    "bool",
    calls=["ambiguous_timestamp_is_ambiguous"],
)
def ambiguous_zoned_is_ambiguous(c):
    return c.ret(c.call("ambiguous_timestamp_is_ambiguous", _az(c, "timestamp")))


def _zoned_resolve_fn(resolver):
    """`AmbiguousZoned::<resolver>`: the ambiguous timestamp's, in the time zone."""
    callee = "ambiguous_timestamp_" + resolver

    @fn(
        "ambiguous_zoned_" + resolver,
        [("ambiguous", AMBIGUOUS_ZONED)],
        ZONED,
        fallible=True,
        calls=[callee, "zoned_new"],
    )
    def gen(c):
        return c.seq(
            c.let("ts", c.call(callee, _az(c, "timestamp"))),
            c.ret(c.call("zoned_new", c.v("ts"), _az(c, "time_zone"))),
        )


for _r in RESOLVERS:
    _zoned_resolve_fn(_r)


@fn(
    "ambiguous_zoned_disambiguate",
    [("ambiguous", AMBIGUOUS_ZONED), ("option", DISAMBIGUATION)],
    ZONED,
    fallible=True,
    calls=["ambiguous_timestamp_disambiguate", "zoned_new"],
)
def ambiguous_zoned_disambiguate(c):
    """`AmbiguousZoned::disambiguate`: the option's resolver (the ambiguous timestamp's, in the time zone)."""
    return c.seq(
        c.let("ts", c.call("ambiguous_timestamp_disambiguate", _az(c, "timestamp"), c.p("option"))),
        c.ret(c.call("zoned_new", c.v("ts"), _az(c, "time_zone"))),
    )


# --- accessors ---


def _z(c, *fields):
    return c.get(c.p("zoned"), *fields)


def _getter_fn(name, ret, *path):
    @fn("zoned_" + name, [("zoned", ZONED_REF)], ret)
    def gen(c):
        return c.ret(_z(c, *path))


@fn("zoned_time_zone", [("zoned", ZONED_REF)], TIME_ZONE, calls=["time_zone_clone"])
def zoned_time_zone(c):
    """jiff's `&TimeZone` of it, cloned."""
    return c.ret(c.call("time_zone_clone", _z(c, "time_zone")))


@fn("zoned_clone", [("zoned", ZONED_REF)], ZONED, calls=["time_zone_clone"])
def zoned_clone(c):
    """jiff's `Clone`: the same zoned datetime, its zone cloned."""
    fields = {n: _z(c, n) for n in ["timestamp", "datetime", "offset"]}
    return c.ret(c.new(ZONED, **fields, time_zone=c.call("time_zone_clone", _z(c, "time_zone"))))


for _name, _ret, _path in [
    ("timestamp", TS, ["timestamp"]),
    ("datetime", DATETIME, ["datetime"]),
    ("date", DATE, ["datetime", "date"]),
    ("time", TIME, ["datetime", "time"]),
    ("offset", OFFSET, ["offset"]),
]:
    _getter_fn(_name, _ret, *_path)
for _name, _ret in [("year", "i16"), ("month", "i8"), ("day", "i8")]:
    _getter_fn(_name, _ret, "datetime", "date", _name)
for _name, _ret in [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")]:
    _getter_fn(_name, _ret, "datetime", "time", _name)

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


def _query_fn(name, ret):
    @fn("zoned_" + name, [("zoned", ZONED_REF)], ret, calls=["datetime_" + name])
    def gen(c):
        return c.ret(c.call("datetime_" + name, _z(c, "datetime")))


for _name, _ret in QUERIES:
    _query_fn(_name, _ret)


def _timestamp_cmp(c, a, b):
    """-1, 0 or 1: the timestamp `a()` before, at or after `b()` (by the second, then the nanosecond)."""
    lt = lambda f: c.lt(c.get(a(), f), c.get(b(), f))  # noqa: E731
    gt = lambda f: c.gt(c.get(a(), f), c.get(b(), f))  # noqa: E731
    k = lambda n: c.k(n, "i8")  # noqa: E731
    by_nano = c.if_(lt("nanosecond"), k(-1), c.if_(gt("nanosecond"), k(1), k(0)))
    return c.if_(lt("second"), k(-1), c.if_(gt("second"), k(1), by_nano))


@fn("zoned_eq", [("zoned", ZONED_REF), ("other", ZONED_REF)], "bool")
def zoned_eq(c):
    """jiff's `PartialEq` of zoned datetimes: the same timestamp (the time zones aside)."""
    t = lambda name: c.get(c.p(name), "timestamp")  # noqa: E731
    return c.ret(
        c.and_(
            c.eq(c.get(t("zoned"), "second"), c.get(t("other"), "second")),
            c.eq(c.get(t("zoned"), "nanosecond"), c.get(t("other"), "nanosecond")),
        )
    )


@fn("zoned_cmp", [("zoned", ZONED_REF), ("other", ZONED_REF)], "i8")
def zoned_cmp(c):
    """jiff's `Ord` of zoned datetimes: their timestamps'."""
    return c.ret(_timestamp_cmp(c, lambda: _z(c, "timestamp"), lambda: c.get(c.p("other"), "timestamp")))


# --- moves: the civil datetime's, in the time zone again (`DateTime::to_zoned`) ---


def _move_fn(name, params=()):
    """`zoned_<name>`: the civil datetime's `datetime_<name>`, in the time zone (fallible: the datetime may not
    convert to a timestamp)."""
    callee = "datetime_" + name
    params = list(params)

    calls = [callee, "datetime_to_zoned", "time_zone_clone"]

    @fn("zoned_" + name, [("zoned", ZONED_REF)] + params, ZONED, fallible=True, calls=calls)
    def gen(c):
        moved = c.call(callee, _z(c, "datetime"), *[c.p(n) for n, _ in params])
        tz = c.call("time_zone_clone", _z(c, "time_zone"))
        return c.seq(c.let("dt", moved), c.ret(c.call("datetime_to_zoned", c.v("dt"), tz)))


_MOVES = ["start_of_day", "first_of_month", "last_of_month", "first_of_year", "last_of_year", "tomorrow", "yesterday"]
for _name in _MOVES:
    _move_fn(_name)
_move_fn("nth_weekday_of_month", [("nth", "i8"), ("weekday", WEEKDAY)])
_move_fn("nth_weekday", [("nth", "i32"), ("weekday", WEEKDAY)])


@fn(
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
def zoned_end_of_day(c):
    """`Zoned::end_of_day`: the civil day's last datetime at its offset, or (in a gap or fold) the offset after."""
    after = lambda: c.get(c.v("o"), "after")  # noqa: E731
    amb = c.call("time_zone_to_ambiguous_timestamp", _z(c, "time_zone"), c.v("end"))
    offset = c.match(
        c.get(c.v("amb"), "offset"), [("unambiguous", c.v("o")), ("gap", after()), ("fold", after())], bind="o"
    )
    return c.seq(
        c.let("end", c.call("datetime_end_of_day", _z(c, "datetime"))),
        c.let("amb", amb),
        c.let("ts", c.call("offset_to_timestamp", offset, c.v("end"))),
        c.ret(c.call("zoned_new", c.v("ts"), c.call("time_zone_clone", _z(c, "time_zone")))),
    )


# --- tests: case values (a zoned datetime's offset and civil datetime computed with Python's zoneinfo over the
# fixture's TZif data, or TZif data holding a POSIX zone's text as its footer; the oracle checks each) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


M = OFFSET_TOTAL_SECONDS_MAX
TS_MIN, TS_MAX = case_ts(UNIX_EPOCH_SECONDS_MIN), case_ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999)

NY = tzif("fat_new_york", "America/New_York")
NY_SLIM = tzif("new_york", "America/New_York")
LORD_HOWE = tzif("fat_lord_howe", "Australia/Lord_Howe")
APIA = tzif("fat_apia", "Pacific/Apia")
SAO_PAULO = tzif("sao_paulo", "America/Sao_Paulo")
EST = posix("EST5EDT,M3.2.0,M11.1.0")
IST, F_MIN, F_MAX = fixed(19800), fixed(-M), fixed(M)

_ZONEINFO = {}


def _posix_data(text):
    """TZif data of no transitions and one local time type whose footer is the POSIX time zone `text`."""
    header = pystruct.pack(">6I", 0, 0, 0, 0, 1, 4)
    block = pystruct.pack(">iBB", 0, 0, 0) + b"UTC\0"
    return b"TZif2" + bytes(15) + header + block + b"TZif2" + bytes(15) + header + block + b"\n" + text.encode() + b"\n"


def _zoneinfo(tz):
    key = _json(tz)
    if key not in _ZONEINFO:
        data = FIXTURES[tz["tzif"]["data"]] if "tzif" in tz else _posix_data(tz_text(tz["posix"]))
        _ZONEINFO[key] = zoneinfo.ZoneInfo.from_file(io.BytesIO(data))
    return _ZONEINFO[key]


def _fixed_seconds(tz):
    """The offset of a zone without transitions (UTC, unknown, fixed), else None."""
    if tz in (UTC, UNKNOWN):
        return 0
    return tz["fixed"]["seconds"] if "fixed" in tz else None


def _offset_at(tz, ts):
    """The zone's offset at the timestamp (jiff-core looks up its second)."""
    s = _fixed_seconds(tz)
    if s is not None:
        return s
    return int(pydt.datetime.fromtimestamp(ts["second"], _zoneinfo(tz)).utcoffset().total_seconds())


def _civil_from_days(z):
    """(year, month, day) of the Unix epoch day `z` (proleptic Gregorian)."""
    z += 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    m = mp + 3 if mp < 10 else mp - 9
    return yoe + era * 400 + (m <= 2), m, doy - (153 * mp + 2) // 5 + 1


def _datetime_at(ts, offset):
    """The civil datetime of the timestamp at the offset (`Offset::to_datetime`)."""
    day, sec = divmod(ts["second"] + offset, 86400)
    nano = ts["nanosecond"]
    if nano < 0:
        day, sec = divmod(day * 86400 + sec - 1, 86400)
        nano += 1_000_000_000
    return case_wall(*_civil_from_days(day), sec // 3600, sec // 60 % 60, sec % 60, nano)


def zoned(ts, tz):
    """The zoned datetime of the timestamp in the zone (`Zoned::new`)."""
    o = _offset_at(tz, ts)
    return {"timestamp": ts, "datetime": _datetime_at(ts, o), "offset": off(o), "time_zone": tz}


def _ambiguous_offset(tz, dt):
    s = _fixed_seconds(tz)
    if s is not None:
        return unambiguous(s)
    d, t = dt["date"], dt["time"]
    naive = pydt.datetime(d["year"], d["month"], d["day"], t["hour"], t["minute"], t["second"])
    before, after = [int(naive.replace(tzinfo=_zoneinfo(tz), fold=f).utcoffset().total_seconds()) for f in (0, 1)]
    if before == after:
        return unambiguous(before)
    return gap(before, after) if after > before else fold(before, after)


def ambiguous_zoned(tz, dt):
    """The ambiguous zoned datetime of the civil datetime in the zone (`TimeZone::to_ambiguous_zoned`)."""
    return {"timestamp": ats(dt, _ambiguous_offset(tz, dt)), "time_zone": tz}


# time zone equality: checksums of the valid fixtures, POSIX zones alike or not, every kind against the others
for _fx in [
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
    case("tzif_checksum", _fx, tzif_of(FIXTURES[_fx])["end"])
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
for _t in _POSIX:
    case("posix_tz_eq", tz_of(_POSIX[0]), tz_of(_t))
    case("posix_tz_eq", tz_of(_t), tz_of(_t))
case("posix_tz_eq", tz_of("EST5EDT,J60,M11.1.0"), tz_of("EST5EDT,59,M11.1.0"))
case("posix_tz_eq", tz_of("EST5EDT,J60,M11.1.0"), tz_of("EST5EDT,J61,M11.1.0"))
case("posix_tz_eq", tz_of("EST5EDT,59,M11.1.0"), tz_of("EST5EDT,60,M11.1.0"))
case("posix_tz_eq", tz_of("EST5"), tz_of("EST5EDT,M3.2.0,M11.1.0"))
# the unnamed zone (tz.py) differs from every named one of the same data
_EQ_ZONES = [UTC, UNKNOWN, fixed(3600), EST, NY, NY_SLIM, tzif("new_york", "US/Eastern"), tzif("fat_new_york", None)]
for _a in _EQ_ZONES:
    for _b in _EQ_ZONES:
        case("time_zone_eq", _a, _b)
for _a, _b in [
    (fixed(3600), fixed(-3600)),
    (EST, posix("EST5EDT4,M3.2.0/2,M11.1.0/02:00:00")),
    (EST, posix("EST5EDT,M3.2.0,M11.1.1")),
    (NY_SLIM, tzif("v1_new_york", "America/New_York")),
    (tzif("utc", "UTC"), UTC),
]:
    case("time_zone_eq", _a, _b)

# construction
_COMMON_TS = [case_ts(case_utc(2024, 7, 1, 12), 123_456_789), case_ts(0), case_ts(-1, -1)]
_ALL_ZONES = [UTC, UNKNOWN, IST, F_MIN, F_MAX, EST, NY, NY_SLIM, LORD_HOWE, APIA, SAO_PAULO]
for _tz in _ALL_ZONES:
    for _t in _COMMON_TS:
        case("zoned_new", _t, _tz)
_NY_TS = [
    case_ts(case_utc(2024, 3, 10, 7) - 1, 999_999_999),
    case_ts(case_utc(2024, 3, 10, 7)),
    case_ts(case_utc(2024, 11, 3, 6) - 1),
    case_ts(case_utc(2024, 11, 3, 6)),
    case_ts(case_utc(1800, 1, 1)),
    case_ts(case_utc(2100, 7, 1)),
]
for _t in _NY_TS:
    case("zoned_new", _t, NY)
for _tz in [UTC, IST, F_MIN, F_MAX]:
    for _t in [TS_MIN, TS_MAX]:
        case("zoned_new", _t, _tz)
for _t, _tz in [(_COMMON_TS[0], NY), (TS_MIN, F_MIN), (TS_MAX, UTC), (_NY_TS[4], NY_SLIM)]:
    case("timestamp_to_zoned", _t, _tz)
case("zoned_unix_epoch")
for _zd, _tz in [(zoned(_COMMON_TS[0], NY), LORD_HOWE), (zoned(TS_MAX, UTC), F_MAX), (zoned(TS_MIN, F_MIN), NY)]:
    case("zoned_with_time_zone", _zd, _tz)
case("zoned_with_time_zone", zoned(_COMMON_TS[0], UTC), UTC)

# civil datetimes in zones: unambiguous, in a gap or fold (at their edges), a skipped day, the extremes
_WALLS = [
    (NY, case_wall(2024, 7, 1, 12)),
    (NY, case_wall(2024, 3, 10, 2, 30)),
    (NY, case_wall(2024, 3, 10, 1, 59, 59, 999_999_999)),
    (NY, case_wall(2024, 3, 10, 3)),
    (NY, case_wall(2024, 11, 3, 1, 30)),
    (NY, case_wall(2024, 11, 3, 0, 59, 59, 999_999_999)),
    (NY, case_wall(2024, 11, 3, 2)),
    (NY_SLIM, case_wall(2024, 3, 10, 2, 30)),
    (EST, case_wall(2024, 3, 10, 2, 30)),
    (EST, case_wall(2024, 11, 3, 1, 30)),
    (APIA, case_wall(2011, 12, 30, 12)),
    (LORD_HOWE, case_wall(2024, 4, 7, 1, 45)),
    (LORD_HOWE, case_wall(2024, 10, 6, 2, 15)),
    (SAO_PAULO, case_wall(2018, 11, 4)),
    (UTC, WALL_MAX),
    (UTC, WALL_MIN),
    (F_MAX, WALL_MAX),
    (F_MAX, WALL_MIN),
    (F_MIN, WALL_MIN),
    (F_MIN, WALL_MAX),
    (UNKNOWN, case_wall(2024, 7, 1, 12)),
]
for _tz, _dt in _WALLS:
    case("datetime_to_zoned", _dt, _tz)
    case("time_zone_to_zoned", _tz, _dt)
    case("time_zone_to_ambiguous_zoned", _tz, _dt)
for _d, _tz in [
    ({"year": 2018, "month": 11, "day": 4}, SAO_PAULO),
    ({"year": 2024, "month": 3, "day": 10}, NY),
    ({"year": 9999, "month": 12, "day": 31}, UTC),
    ({"year": 9999, "month": 12, "day": 31}, F_MAX),
    ({"year": -9999, "month": 1, "day": 1}, UTC),
    ({"year": -9999, "month": 1, "day": 1}, F_MIN),
]:
    case("date_to_zoned", _d, _tz)

# ambiguous zoned datetimes
_AZ = [ambiguous_zoned(_tz, _dt) for _tz, _dt in _WALLS[:2] + _WALLS[4:5] + _WALLS[8:16] + _WALLS[19:20]]
for _a in _AZ:
    for _name in ["time_zone", "datetime", "offset", "is_ambiguous"] + RESOLVERS:
        case("ambiguous_zoned_" + _name, _a)
for _a in _AZ[1:3]:
    for _o in ["compatible", "earlier", "later", "reject"]:
        case("ambiguous_zoned_disambiguate", _a, _o)

# accessors
_ZS = [
    zoned(_COMMON_TS[0], NY),
    zoned(TS_MIN, F_MIN),
    zoned(TS_MAX, F_MAX),
    zoned(case_ts(-1, -1), UTC),
    zoned(case_ts(case_utc(2024, 3, 10, 12)), EST),
    zoned(case_ts(case_utc(2023, 12, 31, 23)), IST),
]
_ACCESSORS = ["timestamp", "datetime", "date", "time", "offset", "time_zone", "year", "month", "day"]
_ACCESSORS += ["hour", "minute", "second", "subsec_nanosecond"] + [n for n, _ in QUERIES]
for _zd in _ZS:
    for _name in _ACCESSORS:
        case("zoned_" + _name, _zd)
for _a, _b in [
    (_ZS[0], zoned(_COMMON_TS[0], UTC)),
    (_ZS[0], zoned(case_ts(case_utc(2024, 7, 1, 12), 123_456_790), NY)),
    (_ZS[1], _ZS[2]),
    (_ZS[2], _ZS[1]),
    (_ZS[3], zoned(case_ts(-1), UTC)),
    (_ZS[3], zoned(case_ts(-1, -2), IST)),
]:
    case("zoned_eq", _a, _b)
    case("zoned_cmp", _a, _b)

# moves: across a gap or fold, into a skipped day or a gap at midnight, past the extremes
_MOVED = [
    zoned(case_ts(case_utc(2024, 7, 1, 12)), NY),
    zoned(case_ts(case_utc(2024, 3, 9, 7, 30)), NY),
    zoned(case_ts(case_utc(2024, 11, 2, 5, 30)), NY),
    zoned(case_ts(case_utc(2024, 3, 9, 7, 30)), EST),
    zoned(case_ts(case_utc(2018, 11, 4, 14)), SAO_PAULO),
    zoned(case_ts(case_utc(2018, 11, 3, 14)), SAO_PAULO),
    zoned(case_ts(case_utc(2011, 12, 28, 22)), APIA),
    zoned(case_ts(case_utc(2024, 4, 5, 15, 15)), LORD_HOWE),
    zoned(TS_MAX, UTC),
    zoned(TS_MIN, UTC),
    zoned(TS_MIN, F_MIN),
    zoned(TS_MAX, F_MAX),
]
for _zd in _MOVED:
    for _name in _MOVES + ["end_of_day"]:
        case("zoned_" + _name, _zd)
    for _nth, _wd in [(1, "sunday"), (-1, "friday")]:
        case("zoned_nth_weekday_of_month", _zd, _nth, _wd)
    for _nth, _wd in [(1, "sunday"), (-2, "monday")]:
        case("zoned_nth_weekday", _zd, _nth, _wd)


# --- the oracle (oracle.py) ---


def _rust_reg_tz(tz):
    """The jiff `TimeZone` of the JSON `tz` (tz.py's), registered with its JSON (`reg_tz`: a zoned result prints its
    time zone as the JSON of the equal registered one)."""
    from .oracle import rust_str

    return "reg_tz({}, {})".format(_rust_tz(tz), rust_str(_json(tz)))


def _rust_zoned(z):
    from .oracle import rust_str

    ts = "jiff::Timestamp::new({second}, {nanosecond}).unwrap()".format(**z["timestamp"])
    return "zoned_of({}, {}, {})".format(ts, _rust_reg_tz(z["time_zone"]), rust_str(_json(z)))


def _rust_ambiguous_zoned(a):
    from .oracle import rust_str
    from .time import _jiff_datetime

    ts = a["timestamp"]
    return "az_of({}, {}, {})".format(
        _rust_reg_tz(a["time_zone"]), _jiff_datetime(ts["datetime"]), rust_str(_json(ts["offset"]))
    )


ORACLE = {
    "tzif_checksum": "jiff_core::tz::tzif::TimeZone::parse({B0}).unwrap().checksum as i64",
    "posix_tz_eq": "{P0}.0 == {P1}.0",
    "time_zone_eq": "{TZ0} == {TZ1}",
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
    "zoned_eq": "{ZD0} == {ZD1}",
    "zoned_cmp": "{ZD0}.cmp(&{ZD1})",
    "zoned_nth_weekday_of_month": "{ZD0}.nth_weekday_of_month({a1}, jiff::civil::Weekday::{W2})",
    "zoned_nth_weekday": "{ZD0}.nth_weekday({a1}, jiff::civil::Weekday::{W2})",
}
for _r in RESOLVERS:
    ORACLE["ambiguous_zoned_" + _r] = "{AZ0}." + _r + "()"
for _name in [a for a in _ACCESSORS if a != "time_zone"] + _MOVES + ["end_of_day"]:
    ORACLE["zoned_" + _name] = "{ZD0}." + _name + "()"

ORACLE_ARGS = {
    TIME_ZONE: ("TZ", _rust_reg_tz),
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
