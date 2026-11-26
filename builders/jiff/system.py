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

from .duration import SIGNED_DURATION
from .posix import TZ
from .spec import (
    FIXTURES,
    I64_MAX,
    I64_MIN,
    NANOSECONDS_PER_SECOND,
    Case,
    enum,
    error,
    fixture,
    function,
    kit_function,
    struct,
)
from .text import TEXT
from .timestamp import TIMESTAMP
from .tzif import BYTES
from .zoned import ZONED_REF

SYSTEM_TIME = struct("system_time", ("seconds", "i64"), ("nanoseconds", "i32"))
TZ_ENV = enum("tz_env", ("rule", TZ), ("implementation", TEXT))

# a run of `bytes` (`start` to `end`, within it), the data itself (a view where the kit has views): the value of an
# environment's entry (now.py)
kit_function("bytes_slice", [("bytes", BYTES), ("start", "i64"), ("end", "i64")], BYTES)

error("signed_duration_convert_system_time")
error("tz_env_colon_invalid_utf8")


@function(
    "signed_duration_system_until",
    [("time1", SYSTEM_TIME), ("time2", SYSTEM_TIME)],
    SIGNED_DURATION,
    fallible=True,
    calls=["i128_from_i64", "i128_subtract", "i128_add", "i128_less", "i128_to_i64"],
)
def signed_duration_system_until(context):
    """`time2.duration_since(time1)` (or its error's duration, negated): the seconds' difference as an i128 (two
    i64s' difference exceeds an i64), the nanoseconds' given its sign, and its seconds within a signed duration's
    (`-i64::MAX` to `i64::MAX`: the unsigned duration of either direction is at most `i64::MAX` seconds)."""

    def parameter_field(which, field):
        return context.get(context.parameter(which), field)

    def i128_of(value):
        return context.call("i128_from_i64", context.constant_i64(value))

    use = context.use
    return context.sequence(
        context.let(
            "second_difference",
            context.call(
                "i128_subtract",
                context.call("i128_from_i64", parameter_field("time2", "seconds")),
                context.call("i128_from_i64", parameter_field("time1", "seconds")),
            ),
        ),
        context.let(
            "nanosecond_difference",
            context.subtract(parameter_field("time2", "nanoseconds"), parameter_field("time1", "nanoseconds")),
        ),
        # the nanoseconds take the seconds' sign (a signed duration's parts share it)
        context.if_(
            context.and_(
                context.call("i128_less", i128_of(0), use("second_difference")),
                context.less(use("nanosecond_difference"), context.constant_i32(0)),
            ),
            context.sequence(
                context.set(
                    use("second_difference"), context.call("i128_subtract", use("second_difference"), i128_of(1))
                ),
                context.set(
                    use("nanosecond_difference"),
                    context.add(use("nanosecond_difference"), context.constant_i32(NANOSECONDS_PER_SECOND)),
                ),
            ),
        ),
        context.if_(
            context.and_(
                context.call("i128_less", use("second_difference"), i128_of(0)),
                context.greater(use("nanosecond_difference"), context.constant_i32(0)),
            ),
            context.sequence(
                context.set(use("second_difference"), context.call("i128_add", use("second_difference"), i128_of(1))),
                context.set(
                    use("nanosecond_difference"),
                    context.subtract(use("nanosecond_difference"), context.constant_i32(NANOSECONDS_PER_SECOND)),
                ),
            ),
        ),
        context.match(
            context.call("i128_to_i64", use("second_difference")),
            [
                (
                    "some",
                    context.sequence(
                        context.if_(
                            context.equal(use("seconds"), context.constant_i64(I64_MIN)),
                            context.fail("signed_duration_convert_system_time"),
                        ),
                        context.return_(
                            context.new(SIGNED_DURATION, secs=use("seconds"), nanos=use("nanosecond_difference"))
                        ),
                    ),
                ),
                ("none", context.fail("signed_duration_convert_system_time")),
            ],
            bind="seconds",
        ),
    )


def _epoch(context):
    return context.new(SYSTEM_TIME, seconds=context.constant_i64(0), nanoseconds=context.constant_i32(0))


@function(
    "timestamp_try_from_system_time",
    [("system_time", SYSTEM_TIME)],
    TIMESTAMP,
    fallible=True,
    calls=["signed_duration_system_until", "timestamp_from_duration"],
)
def timestamp_try_from_system_time(context):
    return context.sequence(
        context.let(
            "duration", context.call("signed_duration_system_until", _epoch(context), context.parameter("system_time"))
        ),
        context.return_(context.call("timestamp_from_duration", context.use("duration"))),
    )


def _from_timestamp(context, timestamp):
    """The system time of the timestamp `timestamp()` (a thunk): the Unix epoch plus or minus its duration, whose
    nanoseconds a `timespec` keeps non-negative."""
    return context.if_(
        context.less(context.get(timestamp(), "nanosecond"), context.constant_i32(0)),
        context.return_(
            context.new(
                SYSTEM_TIME,
                seconds=context.subtract(context.get(timestamp(), "second"), context.constant_i64(1)),
                nanoseconds=context.add(
                    context.get(timestamp(), "nanosecond"), context.constant_i32(NANOSECONDS_PER_SECOND)
                ),
            )
        ),
        context.return_(
            context.new(
                SYSTEM_TIME,
                seconds=context.get(timestamp(), "second"),
                nanoseconds=context.get(timestamp(), "nanosecond"),
            )
        ),
    )


@function("system_time_from_timestamp", [("timestamp", TIMESTAMP)], SYSTEM_TIME)
def system_time_from_timestamp(context):
    return _from_timestamp(context, lambda: context.parameter("timestamp"))


@function("zoned_to_system_time", [("zoned", ZONED_REF)], SYSTEM_TIME)
def zoned_to_system_time(context):
    return _from_timestamp(context, lambda: context.get(context.parameter("zoned"), "timestamp"))


@function(
    "tz_env_parse",
    [("value", BYTES)],
    TZ_ENV,
    fallible=True,
    calls=["bytes_length", "bytes_byte", "bytes_text", "tzif_utf8_valid", "posix_tz_parse"],
)
def tz_env_parse(context):
    def length():
        return context.call("bytes_length", context.parameter("value"))

    colon = context.and_(
        context.greater(length(), context.constant_i64(0)),
        context.equal(
            context.call("bytes_byte", context.parameter("value"), context.constant_i64(0)),
            context.constant(ord(":"), "i32"),
        ),
    )
    implementation = context.sequence(
        context.if_(
            context.not_(
                context.call("tzif_utf8_valid", context.parameter("value"), context.constant_i64(1), length())
            ),
            context.fail("tz_env_colon_invalid_utf8"),
        ),
        context.return_(
            context.enum(
                TZ_ENV,
                "implementation",
                context.call("bytes_text", context.parameter("value"), context.constant_i64(1), length()),
            )
        ),
    )
    rule = context.return_(
        context.enum(
            TZ_ENV,
            "rule",
            context.call(
                "posix_tz_parse",
                context.call("bytes_text", context.parameter("value"), context.constant_i64(0), length()),
            ),
        )
    )
    return context.if_(colon, implementation, rule)


# --- cases ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


def system_time(seconds, nanoseconds=0):
    return {"seconds": seconds, "nanoseconds": nanoseconds}


def timestamp(second, nanosecond=0):
    return {"second": second, "nanosecond": nanosecond}


EPOCH = system_time(0)
_TIMES = [
    EPOCH,
    system_time(0, 1),
    system_time(1, 5),
    system_time(-1, 999_999_999),
    system_time(1_700_000_000, 123_456_789),
    system_time(-1_700_000_000, 1),
    system_time(I64_MIN),
    system_time(I64_MIN, 1),
    system_time(I64_MIN + 1),
    system_time(I64_MAX, 999_999_999),
    system_time(I64_MAX),
    system_time(-1),
    system_time(-1, 500_000_000),
]
for _time1 in _TIMES:
    for _time2 in _TIMES:
        case("signed_duration_system_until", _time1, _time2)

for _time in _TIMES + [
    system_time(253402207200 - 1, 999_999_999),
    system_time(253402207200),
    system_time(253402207201),
    system_time(-377705023201),
    system_time(-377705023201, 999_999_999),
    system_time(-377705023202, 999_999_999),
]:
    case("timestamp_try_from_system_time", _time)

for _timestamp in [
    timestamp(0),
    timestamp(1),
    timestamp(-1),
    timestamp(0, -1),
    timestamp(-1, -999_999_999),
    timestamp(1_700_000_000, 5),
    timestamp(-1_700_000_000, -5),
    timestamp(-377705023201),
    timestamp(253402207200 - 1, 999_999_999),
]:
    case("system_time_from_timestamp", _timestamp)


def _zoned_cases():
    from .zoned import NEW_YORK, zoned

    for _ts in [timestamp(0), timestamp(-1, -1), timestamp(1_700_000_000, 7)]:
        case("zoned_to_system_time", zoned(_ts, NEW_YORK))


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
for _fixture in _TZ_FIXTURES:
    case("tz_env_parse", _fixture)

# --- the oracle ---

_SYSTEM_TIME_ORACLE = "st_of({seconds}, {nanoseconds})"

ORACLE = {
    "signed_duration_system_until": "jiff::SignedDuration::system_until({ST0}, {ST1})",
    "timestamp_try_from_system_time": "jiff::Timestamp::try_from({ST0})",
    "system_time_from_timestamp": "StOut(std::time::SystemTime::from({T0}))",
    "zoned_to_system_time": "StOut(std::time::SystemTime::from({ZD0}))",
    "tz_env_parse": "jiff_core::tz::posix::TzEnv::parse({B0}).map(TzEnvOut)",
}

ORACLE_ARGS = {SYSTEM_TIME: ("ST", _SYSTEM_TIME_ORACLE)}

ORACLE_ENUM_ARGS = {}

# `st_of`: a system time of its Unix parts (the epoch plus or minus whole seconds, plus the nanoseconds); `StOut`: a
# system time as its parts; `TzEnvOut`: jiff-core's `TzEnv`.
# the fixtures of this area (tzif.py's ORACLE_OUT holds those registered before it)
ORACLE_OUT = (
    "".join(
        "static FX_{}: &[u8] = &[{}];\n".format(name.upper(), ", ".join(str(byte) for byte in FIXTURES[name]))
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
