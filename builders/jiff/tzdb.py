"""The time zone database (jiff tz/db/mod.rs `TimeZoneDatabase`, its bundled database tz/db/bundled and jiff_tzdb
0.1.9's lookup), over the database the compiler builds: tz 2026e compiled by `zic_compile` as jiff_tzdb.atz
compiles (tzdb_compile.py, tzdb_module.py), embedded into every kit as constant data.

A database is the enum `time_zone_database`: `none` (jiff's `TimeZoneDatabase::none()`, where every lookup fails)
or `bundled(tzdb)`, the embedded database, a kit type (spec.KIT_TYPES): its names in jiff's order (ASCII
case-insensitive, as jiff_tzdb's table) and each name's TZif data (identical data stored once, so a link shares its
target's), read by the kit functions `tzdb_length`, `tzdb_name` and `tzdb_tzif` (the data itself, never copied: a
view on llvm and js; on dynamic a copy of the one name or data read). The kit function `tzdb_bundled()` makes
the bundled database (the dynamic kit: a fieldless record, the kit functions reading the module's constant lists in
place; the other kits: the record of views on the kit's data); `tz_db()` (jiff's `tz::db()`)
is the default database, `bundled` of it, which `time_zone_get` (`TimeZone::get`) and the `in_tz` of `Timestamp`,
`Zoned`, `DateTime` and `Date` look up in.

`time_zone_database_get` is jiff's `get`: on `none` the error `tz_db_no_database_configured`; else `UTC` and
`Etc/Unknown` (any ASCII case) are jiff's special zones (`TimeZone::UTC`, `TimeZone::unknown()`), any other name is
looked up ASCII case-insensitively (jiff_tzdb's binary search) and is the TZif zone of the database's own spelling of
the name (its `iana_name`), or the error `tz_db_failed_time_zone`. `available` (jiff's iterator, in its order) is
`time_zone_database_available_length` and `time_zone_database_available_get` (the `index`th name, none past the end);
`is_definitively_empty` is true for `none` alone. jiff's `reset` clears a cache of parsed zones (an optimization
with no observable effect): not ported. `time_zone_database_to_offset` is `db.get(name)?.to_offset(timestamp)`.

Tests: the oracle is jiff with jiff_tzdb 0.1.9 (`tzdb-bundle-always`) for the lookup and the names, the zone made by
`TimeZone::tzif(name, data)` over zic's `-b fat` output of the same sources (zic_db_expected.json, the zic oracle's)
for the data (jiff_tzdb's own data is slim)."""

import json

from . import zic_db
from .civil import DATE, DATETIME
from .offset import OFFSET
from .spec import Case, enum, error, fixture_of, function, kit_function, option
from .spec import case_timestamp, case_utc, case_wall
from .text import TEXT
from .timestamp import TIMESTAMP
from .tz import TIME_ZONE, TIMESTAMP_MAX, TIMESTAMP_MIN, UTC, WALL_MAX, WALL_MIN
from .tzif import BYTES
from .zoned import ZONED, ZONED_REF, zoned
from .zicc_lang import zicc_function

TZDB = "tzdb"
DATABASE = enum("time_zone_database", "none", ("bundled", TZDB))
OPTION_TEXT = option(TEXT)
# the option `tzdb_find`'s source names
option("i64")

# a name the database doesn't hold
error("tz_db_failed_time_zone")
# a lookup in `time_zone_database_none()`
error("tz_db_no_database_configured")

kit_function("tzdb_length", [("database", TZDB)], "i64")
kit_function("tzdb_name", [("database", TZDB), ("index", "i64")], TEXT)
kit_function("tzdb_tzif", [("database", TZDB), ("index", "i64")], BYTES)
# the bundled database (the kit's data: jiff_tzdb.atz's)
kit_function("tzdb_bundled", [], TZDB)


zicc_function(
    "tzdb_cmp_ignore_ascii_case(left: text, right: text) -> i8",
    r"""
    // jiff's `utf8::cmp_ignore_ascii_case`: the bytes ASCII-lowercased, compared lexicographically (-1, 0, 1)
    let left_length = text_length(left);
    let right_length = text_length(right);
    for bytes (let i = 0; i < left_length && i < right_length; i = i + 1) {
        let left_byte = wrap(text_byte(left, i), i64);
        let right_byte = wrap(text_byte(right, i), i64);
        if (left_byte >= 65 && left_byte <= 90) { left_byte = left_byte + 32; }
        if (right_byte >= 65 && right_byte <= 90) { right_byte = right_byte + 32; }
        if (left_byte < right_byte) { return -1i8; }
        if (left_byte > right_byte) { return 1i8; }
    }
    if (left_length < right_length) { return -1i8; }
    if (left_length > right_length) { return 1i8; }
    return 0i8;
    """,
)

zicc_function(
    "tzdb_find(db: tzdb, name: text) -> option_i64",
    r"""
    // jiff_tzdb's `binary_search_by(cmp_ignore_ascii_case(entry, query))` (the names are distinct ignoring ASCII
    // case, so a found index is the one name matching)
    let low = 0;
    let high = tzdb_length(db);
    while search (low < high) {
        let middle = low + (high - low) / 2;
        let ordering = tzdb_cmp_ignore_ascii_case(tzdb_name(db, middle), name);
        if (ordering == 0i8) { return some(option_i64, middle); }
        if (ordering < 0i8) { low = middle + 1; } else { high = middle; }
    }
    return none(option_i64);
    """,
)


@function("time_zone_database_none", [], DATABASE)
def time_zone_database_none(context):
    """`TimeZoneDatabase::none()`."""
    return context.return_(context.enum(DATABASE, "none"))


@function(
    "time_zone_database_get",
    [("db", DATABASE), ("name", TEXT)],
    TIME_ZONE,
    fallible=True,
    calls=["tzdb_cmp_ignore_ascii_case", "tzdb_find", "tzdb_name", "tzdb_tzif", "time_zone_tzif"],
)
def time_zone_database_get(context):
    """`TimeZoneDatabase::get`: the special zones (db/mod.rs `special_time_zone`), then the bundled lookup (its
    `get`: a TZif parse failing is a failed lookup too)."""

    def special(text):
        return context.equal(
            context.call("tzdb_cmp_ignore_ascii_case", context.text_constant(text), context.parameter("name")),
            context.constant(0, "i8"),
        )

    def found(index):
        zone = context.builder.call(
            context.operation("function_time_zone_tzif"),
            context.builder.tuple(
                context.call("tzdb_name", context.use("bundled"), index()),
                context.call("tzdb_tzif", context.use("bundled"), index()),
            ),
        )
        return context.match(
            zone,
            [("ok", context.return_(context.use("tz"))), ("err", context.fail("tz_db_failed_time_zone"))],
            bind="tz",
        )

    bundled = context.sequence(
        context.if_(special("utc"), context.return_(context.enum(TIME_ZONE, "utc"))),
        context.if_(special("etc/unknown"), context.return_(context.enum(TIME_ZONE, "unknown"))),
        context.match(
            context.call("tzdb_find", context.use("bundled"), context.parameter("name")),
            [("some", found(lambda: context.use("index"))), ("none", context.fail("tz_db_failed_time_zone"))],
            bind="index",
        ),
    )
    return context.match(
        context.parameter("db"),
        [("none", context.fail("tz_db_no_database_configured")), ("bundled", bundled)],
        bind="bundled",
    )


@function("time_zone_database_available_length", [("db", DATABASE)], "i64", calls=["tzdb_length"])
def time_zone_database_available_length(context):
    """The number of names `available()` yields."""
    return context.return_(
        context.match(
            context.parameter("db"),
            [("none", context.constant_i64(0)), ("bundled", context.call("tzdb_length", context.use("bundled")))],
            bind="bundled",
        )
    )


@function(
    "time_zone_database_available_get",
    [("db", DATABASE), ("index", "i64")],
    OPTION_TEXT,
    calls=["tzdb_length", "tzdb_name"],
)
def time_zone_database_available_get(context):
    """The `index`th name `available()` yields (none outside them)."""

    def index():
        return context.parameter("index")

    within = context.and_(
        context.greater_or_equal(index(), context.constant_i64(0)),
        context.less(index(), context.call("tzdb_length", context.use("bundled"))),
    )
    bundled = context.if_(
        within,
        context.some(OPTION_TEXT, context.call("tzdb_name", context.use("bundled"), index())),
        context.none(OPTION_TEXT),
    )
    return context.return_(
        context.match(
            context.parameter("db"), [("none", context.none(OPTION_TEXT)), ("bundled", bundled)], bind="bundled"
        )
    )


@function("time_zone_database_is_definitively_empty", [("db", DATABASE)], "bool")
def time_zone_database_is_definitively_empty(context):
    """`is_definitively_empty`: `none` only (the bundled database is never empty)."""
    return context.return_(
        context.match(
            context.parameter("db"),
            [("none", context.constant(True, "bool")), ("bundled", context.constant(False, "bool"))],
            bind="bundled",
        )
    )


@function(
    "time_zone_database_to_offset",
    [("db", DATABASE), ("name", TEXT), ("timestamp", TIMESTAMP)],
    OFFSET,
    fallible=True,
    calls=["time_zone_database_get", "time_zone_to_offset"],
)
def time_zone_database_to_offset(context):
    """`db.get(name)?.to_offset(timestamp)`."""
    return context.sequence(
        context.let("tz", context.call("time_zone_database_get", context.parameter("db"), context.parameter("name"))),
        context.return_(context.call("time_zone_to_offset", context.use("tz"), context.parameter("timestamp"))),
    )


@function("tz_db", [], DATABASE, calls=["tzdb_bundled"])
def tz_db(context):
    """`jiff::tz::db()`, the default database: the bundled one (a port has no system zoneinfo to read: jiff's
    default without `tzdb-zoneinfo`)."""
    return context.return_(context.enum(DATABASE, "bundled", context.call("tzdb_bundled")))


@function("time_zone_get", [("name", TEXT)], TIME_ZONE, fallible=True, calls=["tz_db", "time_zone_database_get"])
def time_zone_get(context):
    """`TimeZone::get`: `tz::db().get(name)`."""
    return context.return_(context.call("time_zone_database_get", context.call("tz_db"), context.parameter("name")))


def _in_tz(name, parameter, type_, to_zoned):
    """`<ty>::in_tz(name)`: `tz::db().get(name)` and the value's `to_zoned` (`with_time_zone` of a `Zoned`)."""

    @function(name, [(parameter, type_), ("name", TEXT)], ZONED, fallible=True, calls=["time_zone_get", to_zoned])
    def in_tz(context):
        return context.sequence(
            context.let("tz", context.call("time_zone_get", context.parameter("name"))),
            context.return_(context.call(to_zoned, context.parameter(parameter), context.use("tz"))),
        )

    return in_tz


_in_tz("timestamp_in_tz", "timestamp", TIMESTAMP, "timestamp_to_zoned")
_in_tz("zoned_in_tz", "zoned", ZONED_REF, "zoned_with_time_zone")
_in_tz("datetime_in_tz", "datetime", DATETIME, "datetime_to_zoned")
_in_tz("date_in_tz", "date", DATE, "date_to_zoned")


# --- tests ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


BUNDLED, NONE = {"bundled": "bundled"}, "none"

# zic's `-b fat` output of the database's sources (the zic oracle's), by name
_FAT = {name: bytes.fromhex(hex_data) for name, _, hex_data in json.loads(zic_db.EXPECTED.read_text())}
_FOLDED = {name.lower(): name for name in _FAT}


def _fixture(query):
    """The fixture of the fat data of the name `query` matches (ASCII case-insensitively), or None."""
    found = _FOLDED.get(query.lower()) if query.isascii() else None
    return None if found is None else (found, fixture_of(_FAT[found]))


LOOKUPS = [
    # exact
    "America/New_York",
    "Europe/London",
    "Europe/Dublin",
    "Asia/Kolkata",
    "Australia/Lord_Howe",
    "Africa/Casablanca",
    "Pacific/Apia",
    "Antarctica/Troll",
    "America/Argentina/Buenos_Aires",
    "America/Port-au-Prince",
    "Etc/UTC",
    "Etc/GMT+5",
    "Etc/GMT-14",
    "EST5EDT",
    "Factory",
    "Africa/Abidjan",
    # other ASCII case
    "america/new_york",
    "EUROPE/LONDON",
    "aSiA/kOlKaTa",
    "etc/gmt+5",
    "est5edt",
    # links
    "US/Eastern",
    "Asia/Calcutta",
    "GB",
    "Africa/Accra",
    "Etc/GMT0",
    "Zulu",
    "us/pacific",
    # the special zones
    "UTC",
    "utc",
    "Utc",
    "uTC",
    "Etc/Unknown",
    "etc/unknown",
    "ETC/UNKNOWN",
    "etc/utc",
    "UCT",
    # unknown names
    "Etc/Unknow",
    " UTC",
    "UTC ",
    "Mars/Olympus_Mons",
    "America/New_Yor",
    "America/New_Yorkk",
    "America/",
    "America",
    "",
    "/",
    "A" * 300,
    "America/" + "x" * 200,
    "Europe/Zürich",
    "EUROPE/ZÜRICH",
    "Ásia/Tokyo",
    "Asia/Tokyo\u0000",
    "Africa/Abidjan/",
]
for _name in LOOKUPS:
    case("time_zone_database_get", BUNDLED, _name)
for _name in ["UTC", "America/New_York", "", "Etc/Unknown"]:
    case("time_zone_database_get", NONE, _name)


# a few offsets per zone (the data's: a TZif zone's offsets are its transitions and its POSIX rule's)
_OFFSETS = {
    "America/New_York": [-2208988800 - 86400 * 365 * 70, 0, 1710054000 - 1, 1710054000, 1720000000, 4102444800],
    "Europe/Dublin": [0, 1720000000, 1735689600],
    "Australia/Lord_Howe": [1720000000, 1735689600, 4102444800],
    "Africa/Casablanca": [1710000000, 1712000000, 1735689600],
    "US/Eastern": [1720000000, 1735689600],
    "asia/kolkata": [-3000000000, 0, 1720000000],
    "Antarctica/Troll": [1100000000, 1720000000, 1735689600],
    "Etc/GMT-14": [0],
    "utc": [1720000000],
    "Factory": [0],
}
for _name, _seconds in _OFFSETS.items():
    for _second in _seconds:
        case("time_zone_database_to_offset", BUNDLED, _name, case_timestamp(_second))
case("time_zone_database_to_offset", BUNDLED, "Nowhere/Never", case_timestamp(0))
case("time_zone_database_to_offset", NONE, "UTC", case_timestamp(0))

for _database in [BUNDLED, NONE]:
    case("time_zone_database_is_definitively_empty", _database)
    case("time_zone_database_available_length", _database)
    for _index in [-1, 0, 1]:
        case("time_zone_database_available_get", _database, _index)
# every name, in order, and past the end
for _index in range(2, len(_FAT) + 2):
    case("time_zone_database_available_get", BUNDLED, _index)
case("time_zone_database_available_get", BUNDLED, 1 << 40)
case("time_zone_database_none")
# the default database (`tz::db()`, the bundled one): lookups and `in_tz`
_DEFAULT = ["America/New_York", "asia/calcutta", "Europe/Dublin", "Australia/Lord_Howe", "UTC", "etc/unknown"]
_DEFAULT += ["Etc/UTC", "Etc/GMT+12", "Etc/GMT-14", "Nowhere/Never", "", "utc "]
for _name in _DEFAULT:
    case("time_zone_get", _name)
_IN_TIMESTAMPS = [
    case_timestamp(case_utc(2024, 3, 10, 7) - 1, 999_999_999),
    case_timestamp(case_utc(2024, 11, 3, 6)),
    case_timestamp(0),
    case_timestamp(-1, -1),
]
_IN_TIMESTAMPS += [TIMESTAMP_MIN, TIMESTAMP_MAX]
for _name in ["America/New_York", "Australia/Lord_Howe", "Pacific/Apia", "Etc/GMT-14", "utc", "Etc/Unknown", "Mars"]:
    for _timestamp in _IN_TIMESTAMPS:
        case("timestamp_in_tz", _timestamp, _name)
for _name in ["US/Eastern", "Africa/Casablanca", "UTC", "No/Such"]:
    for _timestamp in [_IN_TIMESTAMPS[0], TIMESTAMP_MIN, TIMESTAMP_MAX]:
        case("zoned_in_tz", zoned(_timestamp, UTC), _name)
_IN_WALLS = [
    case_wall(2024, 7, 1, 12),
    case_wall(2024, 3, 10, 2, 30),
    case_wall(2024, 11, 3, 1, 30),
    WALL_MIN,
    WALL_MAX,
]
_IN_WALLS += [case_wall(2011, 12, 30, 12), case_wall(2024, 10, 6, 2, 15)]
for _name in ["America/New_York", "Pacific/Apia", "Australia/Lord_Howe", "Etc/GMT+12", "Etc/GMT-14", "UTC", "?"]:
    for _datetime in _IN_WALLS:
        case("datetime_in_tz", _datetime, _name)
_IN_DATES = [{"year": 2018, "month": 11, "day": 4}, {"year": 2011, "month": 12, "day": 30}]
_IN_DATES += [{"year": 9999, "month": 12, "day": 31}, {"year": -9999, "month": 1, "day": 1}]
for _name in ["America/Sao_Paulo", "Pacific/Apia", "Etc/GMT+12", "Etc/GMT-14", "etc/unknown", "Atlantis"]:
    for _date in _IN_DATES:
        case("date_in_tz", _date, _name)

for _left, _right in [
    ("UTC", "utc"),
    ("a", "B"),
    ("B", "a"),
    ("ab", "a"),
    ("a", "ab"),
    ("", ""),
    ("[", "a"),
    ("Z", "_"),
]:
    case("tzdb_cmp_ignore_ascii_case", _left, _right)

# --- the oracle (oracle.py) ---

# the fixtures of the zones the lookups find
_FOUND = {}
for _name in (
    LOOKUPS
    + list(_OFFSETS)
    + [
        context.arguments[-1]
        for context in CASES
        if context.function.endswith("_in_tz") or context.function == "time_zone_get"
    ]
):
    _found = _fixture(_name)
    if _found is not None:
        _FOUND[_found[0]] = _found[1]


def _rust_db(db):
    return "jiff::tz::TimeZoneDatabase::" + ("none()" if db == NONE else "bundled()")


ORACLE = {
    "time_zone_database_none": "DbOut(jiff::tz::TimeZoneDatabase::none())",
    "time_zone_database_get": "tzdb_get(&{DB0}, {a1})",
    "time_zone_database_to_offset": "{DB0}.get({a1}).map(|tz| tz.to_offset({T2}))",
    "time_zone_database_available_length": "({DB0}.available().count() as i64)",
    "time_zone_database_available_get": "tzdb_nth(&{DB0}, {a1})",
    "time_zone_database_is_definitively_empty": "{DB0}.is_definitively_empty()",
    "tzdb_cmp_ignore_ascii_case": "tzdb_cmp({a0}, {a1})",
    "time_zone_get": "tzdb_get(jiff::tz::db(), {a0})",
    "timestamp_in_tz": "tzdb_zoned({T0}.in_tz({a1}))",
    "zoned_in_tz": "tzdb_zoned({ZD0}.in_tz({a1}))",
    "datetime_in_tz": "tzdb_zoned({DT0}.in_tz({a1}))",
    "date_in_tz": "tzdb_zoned({D0}.in_tz({a1}))",
}

ORACLE_ARGS = {DATABASE: ("DB", _rust_db)}


def _fat_rs():
    out = ["fn tzdb_fat(name: &str) -> (&'static str, &'static [u8]) {\n    match name {\n"]
    for name, fixture_name in sorted(_FOUND.items()):
        data = ", ".join(str(byte_value) for byte_value in _FAT[name])
        out.append('        "{}" => ("{}", &[{}]),\n'.format(name, fixture_name, data))
    out.append('        _ => panic!("tzdb oracle: no fat data for {}", name),\n    }\n}\n')
    return "".join(out)


# `tzdb_get` (jiff's lookup, the found zone remade from the fat data of its name, `tz_tzif_out`), `tzdb_nth` (the
# `i`th name `available()` yields), `tzdb_cmp` (jiff_tzdb's comparison), `DbOut` (a database as its JSON)
ORACLE_OUT = _fat_rs() + r"""
fn tzdb_get(db: &jiff::tz::TimeZoneDatabase, name: &str) -> Result<TzOut, jiff::Error> {
    let tz = db.get(name)?;
    if tz == jiff::tz::TimeZone::UTC || tz.is_unknown() {
        return Ok(TzOut(tz_simple(&tz)));
    }
    let canonical = tz.iana_name().unwrap();
    let (fx, data) = tzdb_fat(canonical);
    tz_tzif_out(canonical, fx, data)
}

fn tzdb_nth(db: &jiff::tz::TimeZoneDatabase, i: i64) -> Option<String> {
    if i < 0 {
        return None;
    }
    db.available().nth(i as usize).map(|n| n.as_str().to_string())
}

fn tzdb_cmp(a: &str, b: &str) -> i8 {
    let x = a.bytes().map(|b| b.to_ascii_lowercase());
    let y = b.bytes().map(|b| b.to_ascii_lowercase());
    match x.cmp(y) {
        std::cmp::Ordering::Less => -1,
        std::cmp::Ordering::Equal => 0,
        std::cmp::Ordering::Greater => 1,
    }
}

// a zoned datetime of a database's zone: its zone remade from the fat data (`tzdb_get`), the datetime and offset
// checked to be the same in it, printed with its zone's JSON
struct TzdbZoned(jiff::Zoned, String);

impl Out for TzdbZoned {
    fn out(&self) -> String {
        format!(
            "{{\"timestamp\":{},\"datetime\":{},\"offset\":{},\"time_zone\":{}}}",
            self.0.timestamp().out(),
            self.0.datetime().out(),
            self.0.offset().out(),
            self.1
        )
    }
}

fn tzdb_zoned(z: Result<jiff::Zoned, jiff::Error>) -> Result<TzdbZoned, jiff::Error> {
    let z = z?;
    let tz = z.time_zone().clone();
    if tz == jiff::tz::TimeZone::UTC || tz.is_unknown() {
        return Ok(TzdbZoned(z, tz_simple(&tz)));
    }
    let canonical = tz.iana_name().unwrap().to_string();
    let (fx, data) = tzdb_fat(&canonical);
    let json = tz_tzif_out(&canonical, fx, data).unwrap().0;
    let fat = z.with_time_zone(jiff::tz::TimeZone::tzif(&canonical, data).unwrap());
    assert_eq!((fat.datetime(), fat.offset()), (z.datetime(), z.offset()));
    Ok(TzdbZoned(fat, json))
}

struct DbOut(jiff::tz::TimeZoneDatabase);

impl Out for DbOut {
    fn out(&self) -> String {
        assert!(self.0.is_definitively_empty());
        "\"none\"".to_string()
    }
}
"""


def oracle_error(text):
    """The `[variant, payload]` of a database error's text, or None for another error's."""
    if text.startswith("failed to find time zone `"):
        if text.endswith("` in time zone database"):
            return ["tz_db_failed_time_zone", None]
        if text.endswith("` since there is no time zone database configured"):
            return ["tz_db_no_database_configured", None]
    return None
