"""jiff's `now` and the system time zone (src/now.rs, `Timestamp::now`, `Zoned::now`, `TryFrom<SystemTime> for
Zoned`, src/tz/system: `TimeZone::try_system`, `TimeZone::system`), on the targets with a clock and an environment:
llvm and js (`KITS`: the dynamic kit, where the compiler runs, has neither, and another kit's function reaching
these is rejected by spec.check_kits).

The platform facilities are kit functions returning the platform's own reading; the core does the rest with jiff's
rules for that platform (which the reading's variant names):

- `system_clock()`: the realtime clock, `timespec(system_time)` (llvm on linux: libc's
  `clock_gettime(CLOCK_REALTIME)`), `nanos(i64)` (llvm on wasi: WASI's `clock_time_get(realtime)`, an unsigned
  64-bit count as the i64 of its bits) or
  `millis(f64)` (js: `Date.now()`, which jiff's `js` feature converts as `system_time_of_reading` does).
- `system_env_tz()`: the `TZ` environment variable, `unset` or `value(bytes_buffer)`, an owned copy (llvm: `getenv`'s;
  js: `process.env.TZ` as UTF-8).
- `system_zone_default()`: where the platform keeps its own zone (jiff's `sys::get`): `path(text)` (llvm on linux,
  Unix: the file `/etc/localtime`, read as `system_read`), `name(text)` (js:
  `Intl.DateTimeFormat().resolvedOptions().timeZone`, looked up in the database) or `none` (llvm on wasi: jiff has no
  system zone there).
- `system_monotonic()`: the monotonic clock as a reading (llvm: `CLOCK_MONOTONIC`, WASI's monotonic clock on wasi),
  none on js (jiff's `js` feature has none). `system_cache_take()`: the cache cell's entry, taken out (the cell left
  empty; Rust's `Option::take`), `system_cache_replace(entry)`: the entry put in, the one it replaces taken out
  (`Option::replace`): the cell owns its entry, dropped at the program's exit where the platform drops it.
- `system_read_link(path)`: a symbolic link's target (llvm on linux: `readlink`; none elsewhere: jiff reads links on
  Unix only), `system_read_file(path)`: a file's bytes (llvm: libc, on wasi wasi-libc's `open` under the preopened
  directories, as Rust's `fs::read` there; none on js, where jiff's `std::fs` has no file system), each an owned
  buffer (jiff's `Vec<u8>`: a zone read from it is parsed into data of its own, as the constructors copy). Both none
  when the platform call fails.

`system_get_force` is jiff's `tz::system::get_force`: `TZ` first (empty: UTC; jiff-core's `TzEnv` parse (system.py):
a POSIX rule is the zone, an implementation's name or (the parse failing) the whole value, as UTF-8 (else
`tz_system_failed_posix_tz_and_utf8`), is looked up in the bundled database (tzdb.py) by the part after its last
`zoneinfo/`, or whole when it has none, else read as a file (`system_read`), else
`tz_system_failed_env_tz_as_tzif`), then the platform's zone, else `tz_system_failed_system_time_zone`. A file is
read as jiff's Unix `sys::read` does: a link whose target has a `zoneinfo/` names a database zone, else the file's TZif
data is an unnamed zone (tz.py's `time_zone_tzif_system`). jiff's context error `FailedEnvTz` wraps the `TZ` errors: the
port keeps their kinds. `time_zone_try_system` is jiff's cached `tz::system::get`: a clone of a zone found is kept
(`system_cache_replace`, the kit's one cell per process) with an expiration five minutes later on the monotonic clock
(`system_monotonic`: none where the platform has none, js, so that nothing is ever read back), and a clone of it
returned until then (the entry taken out, `system_cache_take`, and put back); `time_zone_system` is the zone, or the
unknown zone on any error; `timestamp_now`, `zoned_now` fail where jiff panics (a clock outside the timestamp's
range)."""

import json
import os
import pathlib
import subprocess
import tempfile

from ..registry import TRIPLE_LINUX, TRIPLE_WASI
from .spec import I64_MAX, I64_MIN, NANOSECONDS_PER_SECOND, enum, error, function, kit_function, option, struct
from .system import SYSTEM_TIME
from .text import SINK, TEXT
from .timestamp import TIMESTAMP
from .tz import TIME_ZONE
from .tzif import BYTES
from .zoned import ZONED

KITS = ["llvm", "js"]

CLOCK = enum("system_clock_reading", ("timespec", SYSTEM_TIME), ("nanos", "i64"), ("millis", "f64"))
ENVIRONMENT = enum("system_env_reading", "unset", ("value", "bytes_buffer"))
DEFAULT = enum("system_zone_default_kind", "none", ("path", TEXT), ("name", TEXT))
OPTION_BYTES_BUFFER = option("bytes_buffer")
OPTION_TIME_ZONE = option(TIME_ZONE)
OPTION_I64 = option("i64")
OPTION_CLOCK = option(CLOCK)
OPTION_SYSTEM_TIME = option(SYSTEM_TIME)
# jiff's cached system time zone (tz/system/mod.rs `Cache`): the zone and its expiration, a monotonic instant (as a
# system time: the seconds and nanoseconds of the platform's monotonic clock) or none, always expired
CACHE = struct("system_cache", ("tz", TIME_ZONE), ("expiration", OPTION_SYSTEM_TIME))
OPTION_CACHE = option(CACHE)
# jiff's `TTL`: the seconds a cached zone stays valid
TTL_SECONDS = 5 * 60

kit_function("system_clock", [], CLOCK)
kit_function("system_monotonic", [], OPTION_CLOCK)
kit_function("system_cache_take", [], OPTION_CACHE)
kit_function("system_cache_replace", [("entry", CACHE)], OPTION_CACHE)
kit_function("system_env_tz", [], ENVIRONMENT)
kit_function("system_zone_default", [], DEFAULT)
kit_function("system_read_link", [("path", TEXT)], OPTION_BYTES_BUFFER)
kit_function("system_read_file", [("path", TEXT)], OPTION_BYTES_BUFFER)

error("tz_system_failed_env_tz_as_tzif")
error("tz_system_failed_posix_tz_and_utf8")
error("tz_system_failed_system_time_zone")


def _unsigned_divide_remainder(context, quotient, remainder, bits, divisor):
    """Binds the i64 locals `quotient`, `remainder` to the quotient and remainder of the unsigned 64-bit value of
    the i64 `bits()` (a thunk) by `divisor` (0 < divisor < 2^31): with the top bit set, the value is
    `bits - i64::MIN + 2^63`, and 2^63 is `divisor * (2^63 / divisor) + 2^63 % divisor`."""
    high_quotient, high_remainder = 2**63 // divisor, 2**63 % divisor

    def low():
        return context.subtract(bits(), context.constant_i64(I64_MIN))

    return [
        context.let(quotient, context.divide(bits(), context.constant_i64(divisor))),
        context.let(remainder, context.remainder(bits(), context.constant_i64(divisor))),
        context.if_(
            context.less(bits(), context.constant_i64(0)),
            context.sequence(
                context.set(
                    context.use(remainder),
                    context.add(
                        context.remainder(low(), context.constant_i64(divisor)), context.constant_i64(high_remainder)
                    ),
                ),
                context.set(
                    context.use(quotient),
                    context.add(
                        context.add(
                            context.divide(low(), context.constant_i64(divisor)), context.constant_i64(high_quotient)
                        ),
                        context.divide(context.use(remainder), context.constant_i64(divisor)),
                    ),
                ),
                context.set(
                    context.use(remainder), context.remainder(context.use(remainder), context.constant_i64(divisor))
                ),
            ),
        ),
    ]


def _epoch_plus(context, seconds, nanoseconds):
    """Returns the Unix epoch plus the duration of the i64 locals `seconds` and `nanoseconds` (0 to
    999,999,999)."""
    return context.return_(
        context.new(
            SYSTEM_TIME, seconds=context.use(seconds), nanoseconds=context.wrap(context.use(nanoseconds), "i32")
        )
    )


def _epoch_offset(context, positive, seconds, nanoseconds):
    """Returns the Unix epoch plus (`positive()`) or minus the duration of the i64 locals `seconds` (at most 2^63 /
    1000) and `nanoseconds` (0 to 999,999,999): a `timespec` keeps the nanoseconds non-negative."""
    use = context.use
    plus = _epoch_plus(context, seconds, nanoseconds)
    minus = context.if_(
        context.equal(use(nanoseconds), context.constant_i64(0)),
        context.return_(
            context.new(SYSTEM_TIME, seconds=context.negate(use(seconds)), nanoseconds=context.constant_i32(0))
        ),
        context.return_(
            context.new(
                SYSTEM_TIME,
                seconds=context.subtract(context.negate(use(seconds)), context.constant_i64(1)),
                nanoseconds=context.wrap(
                    context.subtract(context.constant_i64(NANOSECONDS_PER_SECOND), use(nanoseconds)), "i32"
                ),
            )
        ),
    )
    return context.if_(positive(), plus, minus)


@function("system_time_of_reading", [("reading", CLOCK)], SYSTEM_TIME)
def system_time_of_reading(context):
    """The system time of a clock reading: a `timespec` is one; wasi's nanoseconds are `UNIX_EPOCH +
    Duration::from_nanos(n)` (unsigned); js's milliseconds are jiff's `js` conversion: the sign (`is_sign_positive`:
    -0 is negative, NaN positive), the magnitude as a `u64` (Rust's saturating `as`: NaN 0, past `u64::MAX` the
    maximum), `Duration::from_millis`, then the epoch plus or minus it."""
    use = context.use
    two_to_63 = 2.0**63
    nanos_arm = context.sequence(
        *_unsigned_divide_remainder(context, "seconds", "nanoseconds", lambda: use("payload"), NANOSECONDS_PER_SECOND),
        _epoch_plus(context, "seconds", "nanoseconds"),
    )
    # the magnitude's bits (a u64 as an i64): below 2^63 truncated, then the top half, then saturated
    bits = context.if_(
        context.not_equal(use("magnitude"), use("magnitude")),
        context.set(use("bits"), context.constant_i64(0)),
        context.if_(
            context.greater_or_equal(use("magnitude"), context.constant(2.0**64, "f64")),
            context.set(use("bits"), context.constant_i64(-1)),
            context.if_(
                context.greater_or_equal(use("magnitude"), context.constant(two_to_63, "f64")),
                context.set(
                    use("bits"),
                    context.add(
                        context.truncate(context.subtract(use("magnitude"), context.constant(two_to_63, "f64")), "i64"),
                        context.constant_i64(I64_MIN),
                    ),
                ),
                context.set(use("bits"), context.truncate(use("magnitude"), "i64")),
            ),
        ),
    )
    # `is_sign_positive`: not below zero and not -0 (1 / -0 is negative infinity); NaN is positive
    positive = context.or_(
        context.greater(use("payload"), context.constant(0.0, "f64")),
        context.or_(
            context.not_equal(use("payload"), use("payload")),
            context.and_(
                context.equal(use("payload"), context.constant(0.0, "f64")),
                context.greater(
                    context.divide(context.constant(1.0, "f64"), use("payload")), context.constant(0.0, "f64")
                ),
            ),
        ),
    )
    millis_arm = context.sequence(
        context.let("positive", positive),
        context.let(
            "magnitude",
            context.if_(
                context.less(use("payload"), context.constant(0.0, "f64")),
                context.negate(use("payload")),
                use("payload"),
            ),
        ),
        context.let("bits", context.constant_i64(0)),
        bits,
        *_unsigned_divide_remainder(context, "seconds", "milliseconds", lambda: use("bits"), 1000),
        context.let("nanoseconds", context.multiply(use("milliseconds"), context.constant_i64(1_000_000))),
        _epoch_offset(context, lambda: use("positive"), "seconds", "nanoseconds"),
    )
    return context.match(
        context.parameter("reading"),
        [("timespec", context.return_(use("payload"))), ("nanos", nanos_arm), ("millis", millis_arm)],
        bind="payload",
    )


@function("system_time_now", [], SYSTEM_TIME, calls=["system_clock", "system_time_of_reading"])
def system_time_now(context):
    """jiff's `now::system_time()`: the platform's clock."""
    return context.return_(context.call("system_time_of_reading", context.call("system_clock")))


@function("timestamp_now", [], TIMESTAMP, fallible=True, calls=["system_time_now", "timestamp_try_from_system_time"])
def timestamp_now(context):
    return context.return_(context.call("timestamp_try_from_system_time", context.call("system_time_now")))


@function(
    "zoned_try_from_system_time",
    [("system_time", SYSTEM_TIME)],
    ZONED,
    fallible=True,
    calls=["timestamp_try_from_system_time", "time_zone_system", "zoned_new"],
)
def zoned_try_from_system_time(context):
    """`TryFrom<SystemTime> for Zoned`: in the system time zone."""
    return context.sequence(
        context.let("timestamp", context.call("timestamp_try_from_system_time", context.parameter("system_time"))),
        context.return_(context.call("zoned_new", context.use("timestamp"), context.call("time_zone_system"))),
    )


@function("zoned_now", [], ZONED, fallible=True, calls=["system_time_now", "zoned_try_from_system_time"])
def zoned_now(context):
    return context.return_(context.call("zoned_try_from_system_time", context.call("system_time_now")))


@function("system_rfind_zoneinfo", [("text", TEXT)], OPTION_I64, calls=["text_length", "text_byte"])
def system_rfind_zoneinfo(context):
    """The index of the last `zoneinfo/` in `text` (Rust's `rfind`), none without one."""
    use = context.use
    needle = "zoneinfo/"
    matches = None
    for offset, character in enumerate(needle):
        matched = context.equal(
            context.call("text_byte", context.parameter("text"), context.add(use("i"), context.constant_i64(offset))),
            context.constant_i32(ord(character)),
        )
        matches = matched if matches is None else context.and_(matches, matched)
    return context.sequence(
        context.let(
            "i",
            context.subtract(context.call("text_length", context.parameter("text")), context.constant_i64(len(needle))),
        ),
        context.loop(
            "find",
            context.if_(context.less(use("i"), context.constant_i64(0)), context.break_("find")),
            context.if_(matches, context.return_(context.some(OPTION_I64, use("i")))),
            context.set(use("i"), context.subtract(use("i"), context.constant_i64(1))),
        ),
        context.return_(context.none(OPTION_I64)),
    )


def _database_get(context, name, found, missing):
    """`tz::db().get(name())`: `found` (statements over the local `tz`) when found, else `missing`."""
    call = context.builder.call(
        context.operation("function_time_zone_database_get"), context.builder.tuple(context.call("tz_db"), name())
    )
    return context.match(call, [("ok", found), ("err", missing)], bind="tz")


@function(
    "system_read",
    [("path", TEXT)],
    OPTION_TIME_ZONE,
    calls=[
        "system_read_link",
        "system_read_file",
        "bytes_buffer_bytes",
        "bytes_length",
        "bytes_text",
        "tzif_utf8_valid",
        "system_rfind_zoneinfo",
        "text_length",
        "text_slice",
        "tz_db",
        "time_zone_database_get",
        "time_zone_tzif_system",
    ],
)
def system_read(context):
    """jiff's Unix `sys::read(db, path)`: a link whose target (UTF-8) has a `zoneinfo/` names the zone after it in
    the database; else the file's TZif data is an unnamed zone; none when neither works (the platform's kit reads
    no link where jiff doesn't, and no file where it can't). The buffers read are viewed (`target`, `data`) while
    they live: a zone made from them owns copies."""
    use = context.use

    def length():
        return context.call("bytes_length", use("target"))

    named = context.if_(
        context.call("tzif_utf8_valid", use("target"), context.constant_i64(0), length()),
        context.sequence(
            context.let("name", context.call("bytes_text", use("target"), context.constant_i64(0), length())),
            context.match(
                context.call("system_rfind_zoneinfo", use("name")),
                [
                    (
                        "some",
                        _database_get(
                            context,
                            lambda: context.call(
                                "text_slice",
                                use("name"),
                                context.add(use("zoneinfo_index"), context.constant_i64(9)),
                                context.call("text_length", use("name")),
                            ),
                            context.return_(context.some(OPTION_TIME_ZONE, use("tz"))),
                            context.sequence(),
                        ),
                    ),
                    ("none", context.sequence()),
                ],
                bind="zoneinfo_index",
            ),
        ),
    )
    unnamed = context.builder.call(context.operation("function_time_zone_tzif_system"), use("data"))

    def viewed(name, then):
        return context.sequence(context.let(name, context.call("bytes_buffer_bytes", use(name + "_buffer"))), then)

    return context.sequence(
        context.match(
            context.call("system_read_link", context.parameter("path")),
            [("some", viewed("target", named)), ("none", context.sequence())],
            bind="target_buffer",
        ),
        context.match(
            context.call("system_read_file", context.parameter("path")),
            [
                (
                    "some",
                    viewed(
                        "data",
                        context.match(
                            unnamed,
                            [
                                ("ok", context.return_(context.some(OPTION_TIME_ZONE, use("tz")))),
                                ("err", context.return_(context.none(OPTION_TIME_ZONE))),
                            ],
                            bind="tz",
                        ),
                    ),
                ),
                ("none", context.return_(context.none(OPTION_TIME_ZONE))),
            ],
            bind="data_buffer",
        ),
    )


@function(
    "system_env_tz_zone",
    [("value", BYTES)],
    TIME_ZONE,
    fallible=True,
    calls=[
        "bytes_length",
        "bytes_text",
        "tzif_utf8_valid",
        "tz_env_parse",
        "time_zone_posix",
        "time_zone_utc",
        "system_rfind_zoneinfo",
        "text_length",
        "text_slice",
        "tz_db",
        "time_zone_database_get",
        "system_read",
    ],
)
def system_env_tz_zone(context):
    """jiff's `get_env_tz` of a set `TZ` value."""
    use = context.use

    def length():
        return context.call("bytes_length", context.parameter("value"))

    parsed = context.builder.call(context.operation("function_tz_env_parse"), context.parameter("value"))
    name_of_value = context.if_(
        context.call("tzif_utf8_valid", context.parameter("value"), context.constant_i64(0), length()),
        context.yield_(
            "name", context.call("bytes_text", context.parameter("value"), context.constant_i64(0), length())
        ),
        context.fail("tz_system_failed_posix_tz_and_utf8"),
    )
    # jiff's `TimeZone::posix` of the rule: the zone owns a copy of the text
    rule_zone = context.return_(
        context.call(
            "time_zone_posix", context.call("bytes_text", context.parameter("value"), context.constant_i64(0), length())
        )
    )
    read = context.match(
        context.call("system_read", use("name")),
        [("some", context.return_(use("read"))), ("none", context.fail("tz_system_failed_env_tz_as_tzif"))],
        bind="read",
    )
    # the name (or path) to look up: an implementation's, or the whole value when it is no rule
    name = context.block(
        "name",
        context.match(
            parsed,
            [
                (
                    "ok",
                    context.match(
                        use("tz_env"),
                        [("rule", rule_zone), ("implementation", context.yield_("name", use("implementation_name")))],
                        bind="implementation_name",
                    ),
                ),
                ("err", name_of_value),
            ],
            bind="tz_env",
        ),
    )
    return context.sequence(
        context.if_(context.equal(length(), context.constant_i64(0)), context.return_(context.call("time_zone_utc"))),
        context.let("name", name),
        context.match(
            context.call("system_rfind_zoneinfo", use("name")),
            [
                (
                    "some",
                    _database_get(
                        context,
                        lambda: context.call(
                            "text_slice",
                            use("name"),
                            context.add(use("zoneinfo_index"), context.constant_i64(9)),
                            context.call("text_length", use("name")),
                        ),
                        context.return_(use("tz")),
                        context.sequence(),
                    ),
                ),
                ("none", _database_get(context, lambda: use("name"), context.return_(use("tz")), context.sequence())),
            ],
            bind="zoneinfo_index",
        ),
        read,
    )


@function(
    "system_get_force",
    [],
    TIME_ZONE,
    fallible=True,
    calls=[
        "system_env_tz",
        "bytes_buffer_bytes",
        "system_env_tz_zone",
        "system_zone_default",
        "system_read",
        "tz_db",
        "time_zone_database_get",
    ],
)
def system_get_force(context):
    """jiff's `tz::system::get_force`: `TZ` when set (its value viewed while it lives), else the platform's zone
    (never cached)."""
    use = context.use

    def from_environment(value):
        return context.return_(context.call("system_env_tz_zone", context.call("bytes_buffer_bytes", value)))

    platform = context.match(
        context.call("system_zone_default"),
        [
            ("none", context.sequence()),
            (
                "path",
                context.match(
                    context.call("system_read", use("zone_default")),
                    [("some", context.return_(use("zone"))), ("none", context.sequence())],
                    bind="zone",
                ),
            ),
            (
                "name",
                _database_get(context, lambda: use("zone_default"), context.return_(use("tz")), context.sequence()),
            ),
        ],
        bind="zone_default",
    )
    return context.sequence(
        context.match(
            context.call("system_env_tz"),
            [
                ("unset", context.sequence()),
                ("value", from_environment(use("reading"))),
            ],
            bind="reading",
        ),
        platform,
        context.fail("tz_system_failed_system_time_zone"),
    )


def _later(context, first, second):
    """Whether the system time `first()` is after `second()` (both thunks; Rust's `Instant` `>`)."""
    return context.or_(
        context.greater(context.get(first(), "seconds"), context.get(second(), "seconds")),
        context.and_(
            context.equal(context.get(first(), "seconds"), context.get(second(), "seconds")),
            context.greater(context.get(first(), "nanoseconds"), context.get(second(), "nanoseconds")),
        ),
    )


@function("system_expiration_after", [], OPTION_SYSTEM_TIME, calls=["system_monotonic", "system_time_of_reading"])
def system_expiration_after(context):
    """jiff's `Expiration::after(TTL)`: the monotonic clock's instant plus the TTL (`checked_add`), none without a
    monotonic clock or past its range (an `Instant` is a `timespec`: the seconds overflow)."""
    use = context.use
    later = context.sequence(
        context.let("now", context.call("system_time_of_reading", use("reading"))),
        context.if_(
            context.greater(context.get(use("now"), "seconds"), context.constant_i64(I64_MAX - TTL_SECONDS)),
            context.return_(context.none(OPTION_SYSTEM_TIME)),
            context.return_(
                context.some(
                    OPTION_SYSTEM_TIME,
                    context.new(
                        SYSTEM_TIME,
                        seconds=context.add(context.get(use("now"), "seconds"), context.constant_i64(TTL_SECONDS)),
                        nanoseconds=context.get(use("now"), "nanoseconds"),
                    ),
                )
            ),
        ),
    )
    return context.match(
        context.call("system_monotonic"),
        [("some", later), ("none", context.return_(context.none(OPTION_SYSTEM_TIME)))],
        bind="reading",
    )


@function(
    "system_expiration_is_expired",
    [("expiration", OPTION_SYSTEM_TIME)],
    "bool",
    calls=["system_monotonic", "system_time_of_reading"],
)
def system_expiration_is_expired(context):
    """jiff's `Expiration::is_expired`: none is expired, as is any instant without a monotonic clock; else whether
    the clock is past it."""
    use = context.use
    reading = context.match(
        context.call("system_monotonic"),
        [
            (
                "some",
                context.return_(
                    _later(
                        context, lambda: context.call("system_time_of_reading", use("reading")), lambda: use("instant")
                    )
                ),
            ),
            ("none", context.return_(context.constant(True, "bool"))),
        ],
        bind="reading",
    )
    return context.match(
        context.parameter("expiration"),
        [("some", reading), ("none", context.return_(context.constant(True, "bool")))],
        bind="instant",
    )


@function(
    "time_zone_try_system",
    [],
    TIME_ZONE,
    fallible=True,
    calls=[
        "system_cache_take",
        "system_expiration_is_expired",
        "time_zone_clone",
        "system_cache_replace",
        "system_get_force",
        "system_expiration_after",
    ],
)
def time_zone_try_system(context):
    """`TimeZone::try_system`, jiff's `tz::system::get`: a clone of the cached zone while it hasn't expired (the
    entry taken out and put back; an expired one dropped), else `get_force`'s, a clone of it cached for the TTL (a
    failure is not cached)."""
    use = context.use
    cached = context.if_(
        context.not_(context.call("system_expiration_is_expired", context.get(use("cache"), "expiration"))),
        context.sequence(
            context.let("tz", context.call("time_zone_clone", context.get(use("cache"), "tz"))),
            context.let("emptied", context.call("system_cache_replace", use("cache"))),
            context.return_(use("tz")),
        ),
    )
    entry = context.new(
        CACHE, tz=context.call("time_zone_clone", use("tz")), expiration=context.call("system_expiration_after")
    )
    return context.sequence(
        context.match(
            context.call("system_cache_take"), [("some", cached), ("none", context.sequence())], bind="cache"
        ),
        context.let("tz", context.call("system_get_force")),
        context.let("replaced", context.call("system_cache_replace", entry)),
        context.return_(use("tz")),
    )


@function("time_zone_system", [], TIME_ZONE, calls=["time_zone_try_system", "time_zone_unknown"])
def time_zone_system(context):
    """`TimeZone::system`: the system time zone, else the unknown zone."""
    tried = context.builder.call(context.operation("function_time_zone_try_system"), context.builder.tuple())
    return context.match(
        tried,
        [("ok", context.return_(context.use("tz"))), ("err", context.return_(context.call("time_zone_unknown")))],
        bind="tz",
    )


# The errors `time_zone_try_system` can return (the report names them).
SYSTEM_ERRORS = [
    "tz_system_failed_env_tz_as_tzif",
    "tz_system_failed_posix_tz_and_utf8",
    "tz_system_failed_system_time_zone",
]
# The instants the report gives a zone's offset at (seconds since the Unix epoch).
REPORT_SECONDS = [0, 1_700_000_000, 1_720_000_000]


@function(
    "system_report",
    [("sink", SINK)],
    "i64",
    calls=[
        "text_print",
        "time_zone_try_system",
        "time_zone_system",
        "time_zone_to_offset",
        "offset_print",
        "datetime_printer_new",
        "datetime_printer_time_zone_to_string",
        "system_monotonic",
        "timestamp_now",
        "timestamp_to_string",
        "zoned_now",
        "zoned_to_string",
        "sink_length",
    ],
)
def system_report(context):
    """What the platform gives (the check apps' output, tests/jiff/jiff_now.py), one line each:
    `try_system ok <zone> <offset at each of REPORT_SECONDS>` or `try_system err <error>`, `system <zone>`,
    `monotonic some|none`, `now <timestamp>` and `zoned <zoned>` (or `err`); a zone is printed as jiff's
    `print_time_zone` (an unnamed one as `!unnamed`)."""
    use, builder = context.use, context.builder

    def literal(text):
        return context.sequence(
            context.call("text_print", context.text_constant(text), context.parameter("sink")), context.sequence()
        )

    def zone(time_zone):
        printed = builder.call(
            context.operation("function_datetime_printer_time_zone_to_string"),
            builder.tuple(context.call("datetime_printer_new"), time_zone, context.parameter("sink")),
        )
        return context.match(printed, [("ok", context.sequence()), ("err", literal("!unnamed"))], bind="printed")

    def offsets():
        out = []
        for seconds in REPORT_SECONDS:
            timestamp = context.new(TIMESTAMP, second=context.constant_i64(seconds), nanosecond=context.constant_i32(0))
            out.append(literal(" "))
            out.append(
                context.sequence(
                    context.call(
                        "offset_print",
                        context.call("time_zone_to_offset", use("tz"), timestamp),
                        context.parameter("sink"),
                    ),
                    context.sequence(),
                )
            )
        return out

    error = builder.match_of(use("tz"), "variant", literal("other"), *[(name, literal(name)) for name in SYSTEM_ERRORS])
    tried = builder.call(context.operation("function_time_zone_try_system"), builder.tuple())

    def printed_or_error(fallible, printer):
        made = builder.call(context.operation("function_" + fallible), builder.tuple())
        return context.match(
            made,
            [
                (
                    "ok",
                    context.sequence(
                        context.call(printer, use("value"), context.parameter("sink")), context.sequence()
                    ),
                ),
                ("err", literal("err")),
            ],
            bind="value",
        )

    monotonic = context.match(
        context.call("system_monotonic"), [("some", literal("some")), ("none", literal("none"))], bind="reading"
    )
    return context.sequence(
        literal("try_system "),
        context.match(
            tried,
            [
                ("ok", context.sequence(literal("ok "), zone(use("tz")), *offsets())),
                ("err", context.sequence(literal("err "), error)),
            ],
            bind="tz",
        ),
        literal("\nsystem "),
        context.let("system", context.call("time_zone_system")),
        zone(use("system")),
        literal("\nmonotonic "),
        monotonic,
        literal("\nnow "),
        printed_or_error("timestamp_now", "timestamp_to_string"),
        literal("\nzoned "),
        printed_or_error("zoned_now", "zoned_to_string"),
        literal("\n"),
        context.return_(context.call("sink_length", context.parameter("sink"))),
    )


CASES = []


# The check apps' runs (tests/jiff/jiff_now.py): each set `TZ` value (`{dir}` is the scratch directory the check
# makes, holding NOW_FILES), its expected report per target (`NOW_TARGETS`: the llvm kit's triples and js) from jiff
# itself (the second oracle, `oracle_python`: a Rust program of the real crate run under each value on this Unix
# machine) by the target's rule: Linux reads as jiff on Unix does (its own run); `("as", value)`: the target reads
# the value as jiff on Unix reads `value` (WASI has no links: it reads the link's file); `("lossy",)`: js decodes
# the environment's bytes lossily as node does; `("err", variant)`: jiff's error on that target, the system zone
# then unknown (js has no file system); `("skip",)`: no run (wasmtime passes text only). An unset `TZ` reads the
# machine's own zone, which the check computes where it runs (jiff_now.py `unset_expect`) from the oracle's report
# of every database zone (`_now_zones`).
ENVIRONMENT_AS_TZIF = ("err", "tz_system_failed_env_tz_as_tzif")
NOW_TZ = [
    ("empty", "", {}),
    ("name", "America/New_York", {}),
    ("colon_name", ":America/New_York", {}),
    ("posix", "EST5EDT,M3.2.0,M11.1.0", {}),
    ("posix_quoted", "<+0330>-3:30", {}),
    ("zoneinfo_path", "/usr/share/zoneinfo/Europe/Paris", {}),
    ("colon_zoneinfo_path", ":/usr/share/zoneinfo/Asia/Kolkata", {}),
    ("missing_name", "Not/A_Zone", {}),
    ("missing_path", ":/nonexistent/zone/file", {}),
    ("file", "{dir}/unnamed", {"js": ENVIRONMENT_AS_TZIF}),
    ("colon_file", ":{dir}/unnamed", {"js": ENVIRONMENT_AS_TZIF}),
    ("link_zoneinfo", "{dir}/link", {TRIPLE_WASI: ("as", "{dir}/unnamed"), "js": ENVIRONMENT_AS_TZIF}),
    ("link_file", "{dir}/link_unnamed", {"js": ENVIRONMENT_AS_TZIF}),
    ("bad_utf8", b"\xff", {TRIPLE_WASI: ("skip",), "js": ("lossy",)}),
    ("colon_bad_utf8", b":\xff", {TRIPLE_WASI: ("skip",), "js": ("lossy",)}),
]
# The scratch directory: the TZif data of America/New_York (tz.py's `fat_new_york`) as `unnamed` and as
# `zoneinfo/Asia/Tokyo` (so a link read by name gives Tokyo, by its file New York), and two relative links to them
# (wasi follows a link only inside the preopened directory).
NOW_FILES = {"unnamed": "fat_new_york", "zoneinfo/Asia/Tokyo": "fat_new_york"}
NOW_LINKS = {"link": "zoneinfo/Asia/Tokyo", "link_unnamed": "unnamed"}
NOW_TARGETS = [TRIPLE_LINUX, TRIPLE_WASI, "js"]
NOW_EXPECTED = "tests/jiff/jiff_now_expected.json"
# jiff's error texts (error/tz/system.rs; the context `FailedEnvTz` wraps the first two), by variant
_ERROR_TEXTS = [
    ("tz_system_failed_env_tz_as_tzif", "as a TZif file after attempting (and failing) a tzdb lookup"),
    ("tz_system_failed_posix_tz_and_utf8", "as either a POSIX time zone transition string or as valid UTF-8"),
    ("tz_system_failed_system_time_zone", "failed to find system time zone"),
]
_NOW_RUST = r"""use jiff::fmt::temporal::DateTimePrinter;
use jiff::tz::TimeZone;
use jiff::{Timestamp, Zoned};
use std::io::BufRead;

fn zone(tz: &TimeZone) -> String {
    DateTimePrinter::new().time_zone_to_string(tz).unwrap_or_else(|_| "!unnamed".to_string())
}

fn at(n: i64) -> Timestamp {
    Timestamp::from_second(n).unwrap()
}

fn offsets(tz: &TimeZone) -> String {
    let offsets: Vec<String> = [SECONDS].iter().map(|&n| tz.to_offset(at(n)).to_string()).collect();
    offsets.join(" ")
}

// `zones`: each stdin line `<name> <TZif data, hex>` (no data: a special zone, jiff's database lookup) as the line
// `<name>\t<offsets>\t<zoned_at>` of the zone named `name` with that data, as the bundled database makes it
fn zones() {
    for line in std::io::stdin().lock().lines() {
        let line = line.unwrap();
        let (name, hex) = line.split_once(' ').unwrap();
        let tz = if hex.is_empty() {
            jiff::tz::db().get(name).unwrap()
        } else {
            let byte = |i: usize| u8::from_str_radix(&hex[i..i + 2], 16).unwrap();
            let data: Vec<u8> = (0..hex.len()).step_by(2).map(byte).collect();
            TimeZone::tzif(name, &data).unwrap()
        };
        println!("{}\t{}\t{}", name, offsets(&tz), Zoned::new(at(ZONED_AT), tz.clone()));
    }
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("zones") {
        return zones();
    }
    match TimeZone::try_system() {
        Ok(tz) => println!("try_system ok {} {}", zone(&tz), offsets(&tz)),
        Err(e) => println!("try_system err {}", e),
    }
    let tz = TimeZone::system();
    println!("system {}", zone(&tz));
    println!("zoned_at {}", Zoned::new(at(ZONED_AT), tz));
    println!("unknown_zoned_at {}", Zoned::new(at(ZONED_AT), TimeZone::unknown()));
}
"""
# the instant the expected zoned text is printed at (its annotation is what the check compares)
ZONED_AT = 1_700_000_000


def now_scratch(directory, fixture_bytes):
    """Writes NOW_FILES and NOW_LINKS into `directory` (`fixture_bytes(name)`: a fixture's bytes)."""
    directory_path = pathlib.Path(directory)
    for relative, fixture in NOW_FILES.items():
        (directory_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (directory_path / relative).write_bytes(fixture_bytes(fixture))
    for relative, target in NOW_LINKS.items():
        os.symlink(target, directory_path / relative)


def _now_value(value, directory):
    """A `NOW_TZ` value as the environment's bytes (`{dir}` substituted)."""
    raw = value if isinstance(value, bytes) else value.encode()
    return raw.replace(b"{dir}", str(directory).encode())


def _now_run(executable, value, directory):
    done = subprocess.run([executable], env={b"TZ": _now_value(value, directory)}, capture_output=True, check=True)
    lines = dict(line.split(" ", 1) for line in done.stdout.decode().splitlines())
    tried = lines["try_system"]
    if tried.startswith("err "):
        found = [variant for variant, text in _ERROR_TEXTS if text in tried]
        tried = "err " + (found[0] if found else "other")
    return {"try_system": tried, "system": lines["system"], "zoned_at": lines["zoned_at"]}, lines["unknown_zoned_at"]


def _now_zones(executable):
    """The report of every database zone (the expected file's `zones`; the zic oracle's TZif data of each name,
    zic_db_expected.json, as the bundled database holds it; `UTC` and `Etc/Unknown` jiff's special zones): by name,
    its offsets at REPORT_SECONDS (the text after the zone in `try_system ok`) and its text at ZONED_AT."""
    from .zic_db import EXPECTED

    lines = [name + " " + data for name, _, data in json.loads(EXPECTED.read_text())] + ["Etc/Unknown "]
    names = [line.split(" ", 1)[0] for line in lines]
    assert "UTC" in names and len(set(name.lower() for name in names)) == len(names)
    done = subprocess.run(
        [executable, "zones"], input="\n".join(lines) + "\n", env={}, capture_output=True, text=True, check=True
    )
    zones = {}
    for line in done.stdout.splitlines():
        name, offsets, zoned_at = line.split("\t")
        zones[name] = {"offsets": offsets, "zoned_at": zoned_at}
    assert sorted(zones) == sorted(names)
    return zones


def oracle_python(cases, directory):
    """The second oracle: NOW_TZ's expected reports per target and every database zone's (NOW_EXPECTED), from a Rust
    program over the real jiff (`tz-system`) built in DIR/now and run under each value (with nothing else in its
    environment)."""
    from .oracle import CARGO_TOML
    from .tz import FAT

    assert not cases
    directory_path = pathlib.Path(directory).resolve()
    project = directory_path / "now"
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "Cargo.toml").write_text(CARGO_TOML.replace('name = "jiff-oracle"', 'name = "jiff-now-oracle"'))
    rust_source = _NOW_RUST.replace("SECONDS", ", ".join(str(seconds) for seconds in REPORT_SECONDS)).replace(
        "ZONED_AT", str(ZONED_AT)
    )
    (project / "src" / "main.rs").write_text(rust_source)
    target = directory_path / "target"
    subprocess.run(
        ["cargo", "build", "--offline", "-q", "--release"],
        cwd=project,
        check=True,
        env={**os.environ, "CARGO_TARGET_DIR": str(target)},
    )
    executable = str(target / "release" / "jiff-now-oracle")
    runs = []
    unknown = None
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as scratch:
        now_scratch(scratch, lambda fixture: bytes(FAT[fixture][1]))
        for label, value, rules in NOW_TZ:
            own, unknown = _now_run(executable, value, scratch)
            expect = {}
            for target_name in NOW_TARGETS:
                rule = rules.get(target_name)
                if rule is None:
                    expect[target_name] = own
                elif rule[0] == "as":
                    expect[target_name] = _now_run(executable, rule[1], scratch)[0]
                elif rule[0] == "lossy":
                    expect[target_name] = _now_run(executable, value.decode("utf-8", "replace"), scratch)[0]
                elif rule[0] == "err":
                    expect[target_name] = {"try_system": "err " + rule[1], "system": "Etc/Unknown", "zoned_at": unknown}
                else:
                    assert rule == ("skip",), rule
                    expect[target_name] = None
            tz = {"hex": value.hex()} if isinstance(value, bytes) else {"text": value}
            runs.append({"label": label, "tz": tz, "expect": expect})
    fixtures = {fixture: bytes(FAT[fixture][1]).hex() for fixture in sorted(set(NOW_FILES.values()))}
    out = {
        "zoned_at": ZONED_AT,
        "report_seconds": REPORT_SECONDS,
        "unknown_zoned_at": unknown,
        "files": NOW_FILES,
        "links": NOW_LINKS,
        "fixtures": fixtures,
        "runs": runs,
        "zones": _now_zones(executable),
    }
    return [], {NOW_EXPECTED: json.dumps(out, indent=1) + "\n"}
