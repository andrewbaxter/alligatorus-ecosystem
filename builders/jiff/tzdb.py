"""The time zone database (jiff tz/db/mod.rs `TimeZoneDatabase`, its bundled database tz/db/bundled and jiff-tzdb
0.1.9's lookup), over the database the compiler builds: tz 2026e compiled by `zic_compile` as jiff-tzdb.atz
compiles (tzdb_compile.py, tzdb_module.py), embedded into every kit as constant data.

A database is the enum `time_zone_database`: `none` (jiff's `TimeZoneDatabase::none()`, where every lookup fails)
or `bundled(tzdb)`, the embedded database, a kit type (spec.KIT_TYPES): its names in jiff's order (ASCII
case-insensitive, as jiff-tzdb's table) and each name's TZif data (identical data stored once, so a link shares its
target's), read by the kit functions `tzdb_len`, `tzdb_name` and `tzdb_tzif` (the data itself, never copied: a
view on wat, llvm and js; on dynamic a copy of the one name or data read). The kit function `tzdb_bundled()` makes
the bundled database (the dynamic kit: a fieldless record, the kit functions reading the module's constant lists in
place; the other kits: the record of views on the kit's data); `tz_db()` (jiff's `tz::db()`)
is the default database, `bundled` of it, which `time_zone_get` (`TimeZone::get`) and the `in_tz` of `Timestamp`,
`Zoned`, `DateTime` and `Date` look up in.

`time_zone_database_get` is jiff's `get`: on `none` the error `tz_db_no_database_configured`; else `UTC` and
`Etc/Unknown` (any ASCII case) are jiff's special zones (`TimeZone::UTC`, `TimeZone::unknown()`), any other name is
looked up ASCII case-insensitively (jiff-tzdb's binary search) and is the TZif zone of the database's own spelling of
the name (its `iana_name`), or the error `tz_db_failed_time_zone`. `available` (jiff's iterator, in its order) is
`time_zone_database_available_len` and `time_zone_database_available_get` (the `i`th name, none past the end);
`is_definitively_empty` is true for `none` alone. jiff's `reset` clears a cache of parsed zones (an optimization
with no observable effect): not ported. `time_zone_database_to_offset` is `db.get(name)?.to_offset(timestamp)`.

Tests: the oracle is jiff with jiff-tzdb 0.1.9 (`tzdb-bundle-always`) for the lookup and the names, the zone made by
`TimeZone::tzif(name, data)` over zic's `-b fat` output of the same sources (zic_db_expected.json, the zic oracle's)
for the data (jiff-tzdb's own data is slim)."""

import json

from . import zic_db
from .civil import DATE, DATETIME
from .offset import OFFSET
from .spec import Case, enum, error, fixture_of, fn, kit_fn, option
from .text import TEXT
from .timestamp import TS
from .tz import TIME_ZONE, TS_MAX, TS_MIN, UTC, WALL_MAX, WALL_MIN
from .tz import _ts as ts_of
from .tz import _utc as utc_of
from .tz import _w as wall_of
from .tzif import BYTES
from .zoned import ZONED, zoned
from .zicc_lang import zfn

TZDB = "tzdb"
DATABASE = enum("time_zone_database", "none", ("bundled", TZDB))
O_TEXT = option(TEXT)
O_I64 = option("i64")

# a name the database doesn't hold
error("tz_db_failed_time_zone")
# a lookup in `time_zone_database_none()`
error("tz_db_no_database_configured")

kit_fn("tzdb_len", [("db", TZDB)], "i64")
kit_fn("tzdb_name", [("db", TZDB), ("i", "i64")], TEXT)
kit_fn("tzdb_tzif", [("db", TZDB), ("i", "i64")], BYTES)
# the bundled database (the kit's data: jiff-tzdb.atz's)
kit_fn("tzdb_bundled", [], TZDB)


def k64(c, n):
    return c.k(n, "i64")


zfn(
    "tzdb_cmp_ignore_ascii_case(a: text, b: text) -> i8",
    r"""
    // jiff's `utf8::cmp_ignore_ascii_case`: the bytes ASCII-lowercased, compared lexicographically (-1, 0, 1)
    let na = text_len(a);
    let nb = text_len(b);
    for bytes (let i = 0; i < na && i < nb; i = i + 1) {
        let x = wrap(text_byte(a, i), i64);
        let y = wrap(text_byte(b, i), i64);
        if (x >= 65 && x <= 90) { x = x + 32; }
        if (y >= 65 && y <= 90) { y = y + 32; }
        if (x < y) { return -1i8; }
        if (x > y) { return 1i8; }
    }
    if (na < nb) { return -1i8; }
    if (na > nb) { return 1i8; }
    return 0i8;
    """,
)

zfn(
    "tzdb_find(db: tzdb, name: text) -> option_i64",
    r"""
    // jiff-tzdb's `binary_search_by(cmp_ignore_ascii_case(entry, query))` (the names are distinct ignoring ASCII
    // case, so a found index is the one name matching)
    let lo = 0;
    let hi = tzdb_len(db);
    while search (lo < hi) {
        let mid = lo + (hi - lo) / 2;
        let o = tzdb_cmp_ignore_ascii_case(tzdb_name(db, mid), name);
        if (o == 0i8) { return some(option_i64, mid); }
        if (o < 0i8) { lo = mid + 1; } else { hi = mid; }
    }
    return none(option_i64);
    """,
)


@fn("time_zone_database_none", [], DATABASE)
def time_zone_database_none(c):
    """`TimeZoneDatabase::none()`."""
    return c.ret(c.enum(DATABASE, "none"))


@fn(
    "time_zone_database_get",
    [("db", DATABASE), ("name", TEXT)],
    TIME_ZONE,
    fallible=True,
    calls=["tzdb_cmp_ignore_ascii_case", "tzdb_find", "tzdb_name", "tzdb_tzif", "time_zone_tzif"],
)
def time_zone_database_get(c):
    """`TimeZoneDatabase::get`: the special zones (db/mod.rs `special_time_zone`), then the bundled lookup (its
    `get`: a TZif parse failing is a failed lookup too)."""

    def special(text):
        return c.eq(c.call("tzdb_cmp_ignore_ascii_case", c.text_k(text), c.p("name")), c.k(0, "i8"))

    def found(i):
        zone = c.e.call(
            c.op("f_time_zone_tzif"), c.e.tup(c.call("tzdb_name", c.v("db"), i()), c.call("tzdb_tzif", c.v("db"), i()))
        )
        return c.match(zone, [("ok", c.ret(c.v("tz"))), ("err", c.fail("tz_db_failed_time_zone"))], bind="tz")

    bundled = c.seq(
        c.if_(special("utc"), c.ret(c.enum(TIME_ZONE, "utc"))),
        c.if_(special("etc/unknown"), c.ret(c.enum(TIME_ZONE, "unknown"))),
        c.match(
            c.call("tzdb_find", c.v("db"), c.p("name")),
            [("some", found(lambda: c.v("i"))), ("none", c.fail("tz_db_failed_time_zone"))],
            bind="i",
        ),
    )
    return c.match(c.p("db"), [("none", c.fail("tz_db_no_database_configured")), ("bundled", bundled)], bind="db")


@fn("time_zone_database_available_len", [("db", DATABASE)], "i64", calls=["tzdb_len"])
def time_zone_database_available_len(c):
    """The number of names `available()` yields."""
    return c.ret(c.match(c.p("db"), [("none", k64(c, 0)), ("bundled", c.call("tzdb_len", c.v("db")))], bind="db"))


@fn(
    "time_zone_database_available_get",
    [("db", DATABASE), ("i", "i64")],
    O_TEXT,
    calls=["tzdb_len", "tzdb_name"],
)
def time_zone_database_available_get(c):
    """The `i`th name `available()` yields (none outside them)."""
    i = lambda: c.p("i")  # noqa: E731
    within = c.and_(c.ge(i(), k64(c, 0)), c.lt(i(), c.call("tzdb_len", c.v("db"))))
    bundled = c.if_(within, c.some(O_TEXT, c.call("tzdb_name", c.v("db"), i())), c.none(O_TEXT))
    return c.ret(c.match(c.p("db"), [("none", c.none(O_TEXT)), ("bundled", bundled)], bind="db"))


@fn("time_zone_database_is_definitively_empty", [("db", DATABASE)], "bool")
def time_zone_database_is_definitively_empty(c):
    """`is_definitively_empty`: `none` only (the bundled database is never empty)."""
    return c.ret(c.match(c.p("db"), [("none", c.k(True, "bool")), ("bundled", c.k(False, "bool"))], bind="db"))


@fn(
    "time_zone_database_to_offset",
    [("db", DATABASE), ("name", TEXT), ("timestamp", TS)],
    OFFSET,
    fallible=True,
    calls=["time_zone_database_get", "time_zone_to_offset"],
)
def time_zone_database_to_offset(c):
    """`db.get(name)?.to_offset(timestamp)`."""
    return c.seq(
        c.let("tz", c.call("time_zone_database_get", c.p("db"), c.p("name"))),
        c.ret(c.call("time_zone_to_offset", c.v("tz"), c.p("timestamp"))),
    )


@fn("tz_db", [], DATABASE, calls=["tzdb_bundled"])
def tz_db(c):
    """`jiff::tz::db()`, the default database: the bundled one (a port has no system zoneinfo to read: jiff's
    default without `tzdb-zoneinfo`)."""
    return c.ret(c.enum(DATABASE, "bundled", c.call("tzdb_bundled")))


@fn("time_zone_get", [("name", TEXT)], TIME_ZONE, fallible=True, calls=["tz_db", "time_zone_database_get"])
def time_zone_get(c):
    """`TimeZone::get`: `tz::db().get(name)`."""
    return c.ret(c.call("time_zone_database_get", c.call("tz_db"), c.p("name")))


def _in_tz(name, param, ty, to_zoned):
    """`<ty>::in_tz(name)`: `tz::db().get(name)` and the value's `to_zoned` (`with_time_zone` of a `Zoned`)."""

    @fn(name, [(param, ty), ("name", TEXT)], ZONED, fallible=True, calls=["time_zone_get", to_zoned])
    def in_tz(c):
        return c.seq(
            c.let("tz", c.call("time_zone_get", c.p("name"))),
            c.ret(c.call(to_zoned, c.p(param), c.v("tz"))),
        )

    return in_tz


_in_tz("timestamp_in_tz", "timestamp", TS, "timestamp_to_zoned")
_in_tz("zoned_in_tz", "zoned", ZONED, "zoned_with_time_zone")
_in_tz("datetime_in_tz", "datetime", DATETIME, "datetime_to_zoned")
_in_tz("date_in_tz", "date", DATE, "date_to_zoned")


# --- the kits' data (the flat form the wat, llvm and js kits embed) ---


def flat_lets(e, bundle):
    """Module-level statements (dynamic code) flattening jiff-tzdb.atz's lists (`bundle()`, a thunk: the module)
    into three `list(int)`: `tzdb_name_bytes` (the names' bytes, one after another), `tzdb_data_bytes` (each stored
    TZif data's bytes, one after another) and `tzdb_index` (four per name, in order: its name's start and end in
    the names' bytes, its data's start and end in the data's bytes)."""
    mb = e.mb
    i = lambda: e.call_m(e.v("tzdb_i"), "wrap", mb.types_int())  # noqa: E731

    def byte(list_, b):
        return e.push(e.v(list_), mb.operator_and(e.call_m(e.v(b), "wrap", mb.types_int()), e.int_of(255)))

    def at(list_, index):
        return e.call_m(e.v(list_), "get", index)

    def size(list_):
        return e.call_m(e.fld(e.v(list_), "len"), "wrap", mb.types_int())

    starts = [
        e.push(e.v("tzdb_starts"), size("tzdb_data_bytes")),
        e.foreach(e.v("tzdb_t"), "tzdb_b", byte("tzdb_data_bytes", "tzdb_b")),
    ]
    data = lambda: e.call_m(at("tzdb_which", i()), "wrap", mb.types_int())  # noqa: E731
    names = [
        e.push(e.v("tzdb_index"), size("tzdb_name_bytes")),
        e.foreach(e.v("tzdb_n"), "tzdb_b", byte("tzdb_name_bytes", "tzdb_b")),
        e.push(e.v("tzdb_index"), size("tzdb_name_bytes")),
        e.push(e.v("tzdb_index"), at("tzdb_starts", data())),
        e.push(e.v("tzdb_index"), at("tzdb_starts", mb.operator_add(data(), e.int_of(1)))),
        mb.set(e.v("tzdb_i"), mb.operator_add(e.v("tzdb_i"), e.int_of(1))),
    ]
    return [
        e.let("tzdb_which", e.fld(bundle(), "index")),
        *[e.let(n, e.list_new(mb.types_int())) for n in ["tzdb_name_bytes", "tzdb_data_bytes", "tzdb_index"]],
        e.let("tzdb_starts", e.list_new(mb.types_int())),
        e.foreach(e.fld(bundle(), "tzifs"), "tzdb_t", e.seq(*starts)),
        e.push(e.v("tzdb_starts"), size("tzdb_data_bytes")),
        e.let("tzdb_i", e.int_of(0)),
        e.foreach(e.fld(bundle(), "names"), "tzdb_n", e.seq(*names)),
    ]


# --- tests ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


BUNDLED, NONE = {"bundled": "bundled"}, "none"

# zic's `-b fat` output of the database's sources (the zic oracle's), by name
_FAT = {name: bytes.fromhex(h) for name, _, h in json.loads(zic_db.EXPECTED.read_text())}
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


def _ts(second):
    return {"second": second, "nanosecond": 0}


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
    for _s in _seconds:
        case("time_zone_database_to_offset", BUNDLED, _name, _ts(_s))
case("time_zone_database_to_offset", BUNDLED, "Nowhere/Never", _ts(0))
case("time_zone_database_to_offset", NONE, "UTC", _ts(0))

for _db in [BUNDLED, NONE]:
    case("time_zone_database_is_definitively_empty", _db)
    case("time_zone_database_available_len", _db)
    for _i in [-1, 0, 1]:
        case("time_zone_database_available_get", _db, _i)
# every name, in order, and past the end
for _i in range(2, len(_FAT) + 2):
    case("time_zone_database_available_get", BUNDLED, _i)
case("time_zone_database_available_get", BUNDLED, 1 << 40)
case("time_zone_database_none")
# the default database (`tz::db()`, the bundled one): lookups and `in_tz`
_DEFAULT = ["America/New_York", "asia/calcutta", "Europe/Dublin", "Australia/Lord_Howe", "UTC", "etc/unknown"]
_DEFAULT += ["Etc/UTC", "Etc/GMT+12", "Etc/GMT-14", "Nowhere/Never", "", "utc "]
for _name in _DEFAULT:
    case("time_zone_get", _name)
_IN_TS = [ts_of(utc_of(2024, 3, 10, 7) - 1, 999_999_999), ts_of(utc_of(2024, 11, 3, 6)), ts_of(0), ts_of(-1, -1)]
_IN_TS += [TS_MIN, TS_MAX]
for _name in ["America/New_York", "Australia/Lord_Howe", "Pacific/Apia", "Etc/GMT-14", "utc", "Etc/Unknown", "Mars"]:
    for _t in _IN_TS:
        case("timestamp_in_tz", _t, _name)
for _name in ["US/Eastern", "Africa/Casablanca", "UTC", "No/Such"]:
    for _t in [_IN_TS[0], TS_MIN, TS_MAX]:
        case("zoned_in_tz", zoned(_t, UTC), _name)
_IN_WALLS = [wall_of(2024, 7, 1, 12), wall_of(2024, 3, 10, 2, 30), wall_of(2024, 11, 3, 1, 30), WALL_MIN, WALL_MAX]
_IN_WALLS += [wall_of(2011, 12, 30, 12), wall_of(2024, 10, 6, 2, 15)]
for _name in ["America/New_York", "Pacific/Apia", "Australia/Lord_Howe", "Etc/GMT+12", "Etc/GMT-14", "UTC", "?"]:
    for _dt in _IN_WALLS:
        case("datetime_in_tz", _dt, _name)
_IN_DATES = [{"year": 2018, "month": 11, "day": 4}, {"year": 2011, "month": 12, "day": 30}]
_IN_DATES += [{"year": 9999, "month": 12, "day": 31}, {"year": -9999, "month": 1, "day": 1}]
for _name in ["America/Sao_Paulo", "Pacific/Apia", "Etc/GMT+12", "Etc/GMT-14", "etc/unknown", "Atlantis"]:
    for _d in _IN_DATES:
        case("date_in_tz", _d, _name)

for _a, _b in [("UTC", "utc"), ("a", "B"), ("B", "a"), ("ab", "a"), ("a", "ab"), ("", ""), ("[", "a"), ("Z", "_")]:
    case("tzdb_cmp_ignore_ascii_case", _a, _b)

# --- the oracle (oracle.py) ---

# the fixtures of the zones the lookups find
_FOUND = {}
for _name in (
    LOOKUPS + list(_OFFSETS) + [c.args[-1] for c in CASES if c.fn.endswith("_in_tz") or c.fn == "time_zone_get"]
):
    _f = _fixture(_name)
    if _f is not None:
        _FOUND[_f[0]] = _f[1]


def _rust_db(db):
    return "jiff::tz::TimeZoneDatabase::" + ("none()" if db == NONE else "bundled()")


ORACLE = {
    "time_zone_database_none": "DbOut(jiff::tz::TimeZoneDatabase::none())",
    "time_zone_database_get": "tzdb_get(&{DB0}, {a1})",
    "time_zone_database_to_offset": "{DB0}.get({a1}).map(|tz| tz.to_offset({T2}))",
    "time_zone_database_available_len": "({DB0}.available().count() as i64)",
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
    for name, fx in sorted(_FOUND.items()):
        data = ", ".join(str(b) for b in _FAT[name])
        out.append('        "{}" => ("{}", &[{}]),\n'.format(name, fx, data))
    out.append('        _ => panic!("tzdb oracle: no fat data for {}", name),\n    }\n}\n')
    return "".join(out)


# `tzdb_get` (jiff's lookup, the found zone remade from the fat data of its name, `tz_tzif_out`), `tzdb_nth` (the
# `i`th name `available()` yields), `tzdb_cmp` (jiff-tzdb's comparison), `DbOut` (a database as its JSON)
ORACLE_OUT = (
    _fat_rs()
    + r"""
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
)


def oracle_error(text):
    """The `[variant, payload]` of a database error's text, or None for another error's."""
    if text.startswith("failed to find time zone `"):
        if text.endswith("` in time zone database"):
            return ["tz_db_failed_time_zone", None]
        if text.endswith("` since there is no time zone database configured"):
            return ["tz_db_no_database_configured", None]
    return None
