"""The system clock's values and the `TZ` environment variable's forms, the deterministic parts of jiff's `now` and
system time zone (now.py reads the platform's), on every kit.

- `system_time{seconds, nanoseconds}` is Rust's `std::time::SystemTime` as Unix represents it (a `timespec`: the
  seconds since the Unix epoch, any i64, and the nanoseconds past them, 0 to 999,999,999).
- `signed_duration_system_until(a, b)` is `SignedDuration::system_until` (the duration from `a` to `b`; beyond a
  signed duration's seconds it fails with `signed_duration_convert_system_time`, jiff's `ConvertSystemTime`),
  `timestamp_try_from_system_time` is `TryFrom<SystemTime> for Timestamp` (that duration from the epoch, then
  `Timestamp::from_duration`), `system_time_from_timestamp` and `zoned_to_system_time` are `From<Timestamp>` and
  `From<Zoned>` for `SystemTime`.
- `tz_env_parse(value)` is jiff-core's `TzEnv::parse` (posix.rs): a value starting with `:` is an implementation's
  name (`implementation`, the rest, which must be UTF-8: `tz_env_colon_invalid_utf8`), any other a POSIX time zone
  (`rule`, posix.py's parse and its errors). The value is the environment's bytes (`bytes`: not necessarily UTF-8).
  jiff-core's identifier limit applies only without an allocator (jiff has one)."""

from .duration import SD
from .posix import TZ
from .spec import FIXTURES, I64_MAX, I64_MIN, NANOS_PER_SEC, Case, enum, error, fixture, fn, kit_fn, struct
from .text import TEXT
from .timestamp import TS
from .tzif import BYTES
from .zoned import ZONED

SYSTEM_TIME = struct("system_time", ("seconds", "i64"), ("nanoseconds", "i32"))
TZ_ENV = enum("tz_env", ("rule", TZ), ("implementation", TEXT))

# a run of `bytes` (`start` to `end`, within it), the data itself (a view where the kit has views): the value of an
# environment's entry (now.py)
kit_fn("bytes_sub", [("b", BYTES), ("start", "i64"), ("end", "i64")], BYTES)

error("signed_duration_convert_system_time")
error("tz_env_colon_invalid_utf8")


def k64(c, n):
    return c.k(n, "i64")


def k32(c, n):
    return c.k(n, "i32")


@fn(
    "signed_duration_system_until",
    [("time1", SYSTEM_TIME), ("time2", SYSTEM_TIME)],
    SD,
    fallible=True,
    calls=["i128_from_i64", "i128_sub", "i128_add", "i128_lt", "i128_to_i64"],
)
def signed_duration_system_until(c):
    """`time2.duration_since(time1)` (or its error's duration, negated): the seconds' difference as an i128 (two
    i64s' difference exceeds an i64), the nanoseconds' given its sign, and its seconds within a signed duration's
    (`-i64::MAX` to `i64::MAX`: the unsigned duration of either direction is at most `i64::MAX` seconds)."""
    t = lambda which, f: c.get(c.p(which), f)  # noqa: E731
    i128 = lambda n: c.call("i128_from_i64", k64(c, n))  # noqa: E731
    v = c.v
    return c.seq(
        c.let(
            "ds",
            c.call(
                "i128_sub",
                c.call("i128_from_i64", t("time2", "seconds")),
                c.call("i128_from_i64", t("time1", "seconds")),
            ),
        ),
        c.let("dn", c.sub(t("time2", "nanoseconds"), t("time1", "nanoseconds"))),
        # the nanoseconds take the seconds' sign (a signed duration's parts share it)
        c.if_(
            c.and_(c.call("i128_lt", i128(0), v("ds")), c.lt(v("dn"), k32(c, 0))),
            c.seq(
                c.set(v("ds"), c.call("i128_sub", v("ds"), i128(1))),
                c.set(v("dn"), c.add(v("dn"), k32(c, NANOS_PER_SEC))),
            ),
        ),
        c.if_(
            c.and_(c.call("i128_lt", v("ds"), i128(0)), c.gt(v("dn"), k32(c, 0))),
            c.seq(
                c.set(v("ds"), c.call("i128_add", v("ds"), i128(1))),
                c.set(v("dn"), c.sub(v("dn"), k32(c, NANOS_PER_SEC))),
            ),
        ),
        c.match(
            c.call("i128_to_i64", v("ds")),
            [
                (
                    "some",
                    c.seq(
                        c.if_(c.eq(v("secs"), k64(c, I64_MIN)), c.fail("signed_duration_convert_system_time")),
                        c.ret(c.new(SD, secs=v("secs"), nanos=v("dn"))),
                    ),
                ),
                ("none", c.fail("signed_duration_convert_system_time")),
            ],
            bind="secs",
        ),
    )


def _epoch(c):
    return c.new(SYSTEM_TIME, seconds=k64(c, 0), nanoseconds=k32(c, 0))


@fn(
    "timestamp_try_from_system_time",
    [("system_time", SYSTEM_TIME)],
    TS,
    fallible=True,
    calls=["signed_duration_system_until", "timestamp_from_duration"],
)
def timestamp_try_from_system_time(c):
    return c.seq(
        c.let("dur", c.call("signed_duration_system_until", _epoch(c), c.p("system_time"))),
        c.ret(c.call("timestamp_from_duration", c.v("dur"))),
    )


def _from_timestamp(c, ts):
    """The system time of the timestamp `ts()` (a thunk): the Unix epoch plus or minus its duration, whose
    nanoseconds a `timespec` keeps non-negative."""
    return c.if_(
        c.lt(c.get(ts(), "nanosecond"), k32(c, 0)),
        c.ret(
            c.new(
                SYSTEM_TIME,
                seconds=c.sub(c.get(ts(), "second"), k64(c, 1)),
                nanoseconds=c.add(c.get(ts(), "nanosecond"), k32(c, NANOS_PER_SEC)),
            )
        ),
        c.ret(c.new(SYSTEM_TIME, seconds=c.get(ts(), "second"), nanoseconds=c.get(ts(), "nanosecond"))),
    )


@fn("system_time_from_timestamp", [("timestamp", TS)], SYSTEM_TIME)
def system_time_from_timestamp(c):
    return _from_timestamp(c, lambda: c.p("timestamp"))


@fn("zoned_to_system_time", [("zoned", ZONED)], SYSTEM_TIME)
def zoned_to_system_time(c):
    return _from_timestamp(c, lambda: c.get(c.p("zoned"), "timestamp"))


@fn(
    "tz_env_parse",
    [("value", BYTES)],
    TZ_ENV,
    fallible=True,
    calls=["bytes_len", "bytes_byte", "bytes_text", "tzif_utf8_valid", "posix_tz_parse"],
)
def tz_env_parse(c):
    n = lambda: c.call("bytes_len", c.p("value"))  # noqa: E731
    colon = c.and_(c.gt(n(), k64(c, 0)), c.eq(c.call("bytes_byte", c.p("value"), k64(c, 0)), c.k(ord(":"), "i32")))
    implementation = c.seq(
        c.if_(
            c.not_(c.call("tzif_utf8_valid", c.p("value"), k64(c, 1), n())),
            c.fail("tz_env_colon_invalid_utf8"),
        ),
        c.ret(c.enum(TZ_ENV, "implementation", c.call("bytes_text", c.p("value"), k64(c, 1), n()))),
    )
    rule = c.ret(c.enum(TZ_ENV, "rule", c.call("posix_tz_parse", c.call("bytes_text", c.p("value"), k64(c, 0), n()))))
    return c.if_(colon, implementation, rule)


# --- cases ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


def st(seconds, nanoseconds=0):
    return {"seconds": seconds, "nanoseconds": nanoseconds}


def ts(second, nanosecond=0):
    return {"second": second, "nanosecond": nanosecond}


EPOCH = st(0)
_TIMES = [
    EPOCH,
    st(0, 1),
    st(1, 5),
    st(-1, 999_999_999),
    st(1_700_000_000, 123_456_789),
    st(-1_700_000_000, 1),
    st(I64_MIN),
    st(I64_MIN, 1),
    st(I64_MIN + 1),
    st(I64_MAX, 999_999_999),
    st(I64_MAX),
    st(-1),
    st(-1, 500_000_000),
]
for _a in _TIMES:
    for _b in _TIMES:
        case("signed_duration_system_until", _a, _b)

for _t in _TIMES + [
    st(253402207200 - 1, 999_999_999),
    st(253402207200),
    st(253402207201),
    st(-377705023201),
    st(-377705023201, 999_999_999),
    st(-377705023202, 999_999_999),
]:
    case("timestamp_try_from_system_time", _t)

for _ts in [
    ts(0),
    ts(1),
    ts(-1),
    ts(0, -1),
    ts(-1, -999_999_999),
    ts(1_700_000_000, 5),
    ts(-1_700_000_000, -5),
    ts(-377705023201),
    ts(253402207200 - 1, 999_999_999),
]:
    case("system_time_from_timestamp", _ts)


def _zoned_cases():
    from .zoned import NY, zoned

    for _ts in [ts(0), ts(-1, -1), ts(1_700_000_000, 7)]:
        case("zoned_to_system_time", zoned(_ts, NY))


_zoned_cases()

# `TZ` values: rules, implementations (the colon's), names that aren't rules, the empty value, invalid UTF-8
_TZ_VALUES = [
    ("est5edt", b"EST5EDT,M3.2.0,M11.1.0"),
    ("est5edt_bare", b"EST5EDT"),
    ("utc0", b"UTC0"),
    ("half", b"<+0330>-3:30"),
    ("colon_ny", b":America/New_York"),
    ("colon", b":"),
    ("colon_path", b":/usr/share/zoneinfo/Europe/Paris"),
    ("colon_ff", b":\xff"),
    ("colon_rule", b":EST5EDT,M3.2.0,M11.1.0"),
    ("name_ny", b"America/New_York"),
    ("path", b"/usr/share/zoneinfo/Europe/Paris"),
    ("ff", b"\xff"),
    ("rule_ff", b"EST5EDT\xff"),
    ("space", b" "),
]
_TZ_FIXTURES = [fixture("tz_env_" + _name, _data) for _name, _data in _TZ_VALUES]
for _fx in _TZ_FIXTURES:
    case("tz_env_parse", _fx)

# --- the oracle ---

_ST = "st_of({seconds}, {nanoseconds})"

ORACLE = {
    "signed_duration_system_until": "jiff::SignedDuration::system_until({ST0}, {ST1})",
    "timestamp_try_from_system_time": "jiff::Timestamp::try_from({ST0})",
    "system_time_from_timestamp": "StOut(std::time::SystemTime::from({T0}))",
    "zoned_to_system_time": "StOut(std::time::SystemTime::from({ZD0}))",
    "tz_env_parse": "jiff_core::tz::posix::TzEnv::parse({B0}).map(TzEnvOut)",
}

ORACLE_ARGS = {SYSTEM_TIME: ("ST", _ST)}

ORACLE_ENUM_ARGS = {}

# `st_of`: a system time of its Unix parts (the epoch plus or minus whole seconds, plus the nanoseconds); `StOut`: a
# system time as its parts; `TzEnvOut`: jiff-core's `TzEnv`.
# the fixtures of this area (tzif.py's ORACLE_OUT holds those registered before it)
ORACLE_OUT = (
    "".join(
        "static FX_{}: &[u8] = &[{}];\n".format(name.upper(), ", ".join(str(b) for b in FIXTURES[name]))
        for name in _TZ_FIXTURES
    )
    + r"""
fn st_of(seconds: i64, nanoseconds: u32) -> std::time::SystemTime {
    let epoch = std::time::SystemTime::UNIX_EPOCH;
    let whole = if seconds >= 0 {
        epoch.checked_add(std::time::Duration::from_secs(seconds as u64)).unwrap()
    } else {
        epoch.checked_sub(std::time::Duration::from_secs(seconds.unsigned_abs())).unwrap()
    };
    whole.checked_add(std::time::Duration::new(0, nanoseconds)).unwrap()
}

struct StOut(std::time::SystemTime);

impl Out for StOut {
    fn out(&self) -> String {
        let (seconds, nanoseconds) = match self.0.duration_since(std::time::SystemTime::UNIX_EPOCH) {
            Ok(d) => (d.as_secs() as i128, d.subsec_nanos()),
            Err(e) => {
                let d = e.duration();
                if d.subsec_nanos() == 0 {
                    (-(d.as_secs() as i128), 0)
                } else {
                    (-(d.as_secs() as i128) - 1, 1_000_000_000 - d.subsec_nanos())
                }
            }
        };
        format!("{{\"seconds\":{},\"nanoseconds\":{}}}", seconds, nanoseconds)
    }
}

struct TzEnvOut(jiff_core::tz::posix::TzEnv);

impl Out for TzEnvOut {
    fn out(&self) -> String {
        match &self.0 {
            jiff_core::tz::posix::TzEnv::Rule(tz) => format!("{{\"rule\":{}}}", tz.out()),
            jiff_core::tz::posix::TzEnv::Implementation(id) => format!("{{\"implementation\":{}}}", text_json(id)),
        }
    }
}
"""
)

# jiff's error texts of this area (oracle.error_of, by prefix): `ConvertSystemTime`'s context, jiff-core's
# `TzEnvColonInvalidUtf8`
ORACLE_ERRORS = [
    ("failed to get duration between `std::time::SystemTime` values", "signed_duration_convert_system_time"),
    ("IANA time zone identifier is invalid UTF-8", "tz_env_colon_invalid_utf8"),
]
