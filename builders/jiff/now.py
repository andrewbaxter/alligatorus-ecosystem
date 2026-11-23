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
- `system_env_tz()`: the `TZ` environment variable, `unset` or `value(bytes_buf)`, an owned copy (llvm: `getenv`'s;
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
from .spec import I64_MAX, I64_MIN, NANOS_PER_SEC, enum, error, fn, kit_fn, option, struct
from .system import SYSTEM_TIME
from .text import SINK, TEXT
from .timestamp import TS
from .tz import TIME_ZONE
from .tzif import BYTES
from .zoned import ZONED

KITS = ["llvm", "js"]

CLOCK = enum("system_clock_reading", ("timespec", SYSTEM_TIME), ("nanos", "i64"), ("millis", "f64"))
ENV = enum("system_env_reading", "unset", ("value", "bytes_buf"))
DEFAULT = enum("system_zone_default_kind", "none", ("path", TEXT), ("name", TEXT))
O_BYTES_BUF = option("bytes_buf")
O_TIME_ZONE = option(TIME_ZONE)
O_I64 = option("i64")
O_CLOCK = option(CLOCK)
O_SYSTEM_TIME = option(SYSTEM_TIME)
# jiff's cached system time zone (tz/system/mod.rs `Cache`): the zone and its expiration, a monotonic instant (as a
# system time: the seconds and nanoseconds of the platform's monotonic clock) or none, always expired
CACHE = struct("system_cache", ("tz", TIME_ZONE), ("expiration", O_SYSTEM_TIME))
O_CACHE = option(CACHE)
# jiff's `TTL`: the seconds a cached zone stays valid
TTL_SECONDS = 5 * 60

kit_fn("system_clock", [], CLOCK)
kit_fn("system_monotonic", [], O_CLOCK)
kit_fn("system_cache_take", [], O_CACHE)
kit_fn("system_cache_replace", [("entry", CACHE)], O_CACHE)
kit_fn("system_env_tz", [], ENV)
kit_fn("system_zone_default", [], DEFAULT)
kit_fn("system_read_link", [("path", TEXT)], O_BYTES_BUF)
kit_fn("system_read_file", [("path", TEXT)], O_BYTES_BUF)

error("tz_system_failed_env_tz_as_tzif")
error("tz_system_failed_posix_tz_and_utf8")
error("tz_system_failed_system_time_zone")


def _udivmod(c, q, r, bits, d):
    """Binds the i64 locals `q`, `r` to the quotient and remainder of the unsigned 64-bit value of the i64 `bits()`
    (a thunk) by `d` (0 < d < 2^31): with the top bit set, the value is `bits - i64::MIN + 2^63`, and 2^63 is
    `d * (2^63 / d) + 2^63 % d`."""
    big_q, big_r = 2**63 // d, 2**63 % d
    low = lambda: c.sub(bits(), c.k64(I64_MIN))  # noqa: E731
    return [
        c.let(q, c.div(bits(), c.k64(d))),
        c.let(r, c.rem(bits(), c.k64(d))),
        c.if_(
            c.lt(bits(), c.k64(0)),
            c.seq(
                c.set(c.v(r), c.add(c.rem(low(), c.k64(d)), c.k64(big_r))),
                c.set(c.v(q), c.add(c.add(c.div(low(), c.k64(d)), c.k64(big_q)), c.div(c.v(r), c.k64(d)))),
                c.set(c.v(r), c.rem(c.v(r), c.k64(d))),
            ),
        ),
    ]


def _epoch_plus(c, secs, nanos):
    """Returns the Unix epoch plus the duration of the i64 locals `secs` and `nanos` (0 to 999,999,999)."""
    return c.ret(c.new(SYSTEM_TIME, seconds=c.v(secs), nanoseconds=c.wrap(c.v(nanos), "i32")))


def _epoch_offset(c, positive, secs, nanos):
    """Returns the Unix epoch plus (`positive()`) or minus the duration of the i64 locals `secs` (at most 2^63 / 1000)
    and `nanos` (0 to 999,999,999): a `timespec` keeps the nanoseconds non-negative."""
    v = c.v
    plus = _epoch_plus(c, secs, nanos)
    minus = c.if_(
        c.eq(v(nanos), c.k64(0)),
        c.ret(c.new(SYSTEM_TIME, seconds=c.neg(v(secs)), nanoseconds=c.k32(0))),
        c.ret(
            c.new(
                SYSTEM_TIME,
                seconds=c.sub(c.neg(v(secs)), c.k64(1)),
                nanoseconds=c.wrap(c.sub(c.k64(NANOS_PER_SEC), v(nanos)), "i32"),
            )
        ),
    )
    return c.if_(positive(), plus, minus)


@fn("system_time_of_reading", [("reading", CLOCK)], SYSTEM_TIME)
def system_time_of_reading(c):
    """The system time of a clock reading: a `timespec` is one; wasi's nanoseconds are `UNIX_EPOCH +
    Duration::from_nanos(n)` (unsigned); js's milliseconds are jiff's `js` conversion: the sign (`is_sign_positive`:
    -0 is negative, NaN positive), the magnitude as a `u64` (Rust's saturating `as`: NaN 0, past `u64::MAX` the
    maximum), `Duration::from_millis`, then the epoch plus or minus it."""
    v = c.v
    two63 = 2.0**63
    nanos = c.seq(
        *_udivmod(c, "s", "n", lambda: v("x"), NANOS_PER_SEC),
        _epoch_plus(c, "s", "n"),
    )
    # the magnitude's bits (a u64 as an i64): below 2^63 truncated, then the top half, then saturated
    bits = c.if_(
        c.ne(v("abs"), v("abs")),
        c.set(v("bits"), c.k64(0)),
        c.if_(
            c.ge(v("abs"), c.k(2.0**64, "f64")),
            c.set(v("bits"), c.k64(-1)),
            c.if_(
                c.ge(v("abs"), c.k(two63, "f64")),
                c.set(v("bits"), c.add(c.trunc(c.sub(v("abs"), c.k(two63, "f64")), "i64"), c.k64(I64_MIN))),
                c.set(v("bits"), c.trunc(v("abs"), "i64")),
            ),
        ),
    )
    # `is_sign_positive`: not below zero and not -0 (1 / -0 is negative infinity); NaN is positive
    positive = c.or_(
        c.gt(v("x"), c.k(0.0, "f64")),
        c.or_(
            c.ne(v("x"), v("x")),
            c.and_(c.eq(v("x"), c.k(0.0, "f64")), c.gt(c.div(c.k(1.0, "f64"), v("x")), c.k(0.0, "f64"))),
        ),
    )
    millis = c.seq(
        c.let("positive", positive),
        c.let("abs", c.if_(c.lt(v("x"), c.k(0.0, "f64")), c.neg(v("x")), v("x"))),
        c.let("bits", c.k64(0)),
        bits,
        *_udivmod(c, "s", "ms", lambda: v("bits"), 1000),
        c.let("n", c.mul(v("ms"), c.k64(1_000_000))),
        _epoch_offset(c, lambda: v("positive"), "s", "n"),
    )
    return c.match(c.p("reading"), [("timespec", c.ret(v("x"))), ("nanos", nanos), ("millis", millis)], bind="x")


@fn("system_time_now", [], SYSTEM_TIME, calls=["system_clock", "system_time_of_reading"])
def system_time_now(c):
    """jiff's `now::system_time()`: the platform's clock."""
    return c.ret(c.call("system_time_of_reading", c.call("system_clock")))


@fn("timestamp_now", [], TS, fallible=True, calls=["system_time_now", "timestamp_try_from_system_time"])
def timestamp_now(c):
    return c.ret(c.call("timestamp_try_from_system_time", c.call("system_time_now")))


@fn(
    "zoned_try_from_system_time",
    [("system_time", SYSTEM_TIME)],
    ZONED,
    fallible=True,
    calls=["timestamp_try_from_system_time", "time_zone_system", "zoned_new"],
)
def zoned_try_from_system_time(c):
    """`TryFrom<SystemTime> for Zoned`: in the system time zone."""
    return c.seq(
        c.let("ts", c.call("timestamp_try_from_system_time", c.p("system_time"))),
        c.ret(c.call("zoned_new", c.v("ts"), c.call("time_zone_system"))),
    )


@fn("zoned_now", [], ZONED, fallible=True, calls=["system_time_now", "zoned_try_from_system_time"])
def zoned_now(c):
    return c.ret(c.call("zoned_try_from_system_time", c.call("system_time_now")))


@fn("system_rfind_zoneinfo", [("t", TEXT)], O_I64, calls=["text_len", "text_byte"])
def system_rfind_zoneinfo(c):
    """The index of the last `zoneinfo/` in `t` (Rust's `rfind`), none without one."""
    v = c.v
    needle = "zoneinfo/"
    matches = None
    for k, ch in enumerate(needle):
        m = c.eq(c.call("text_byte", c.p("t"), c.add(v("i"), c.k64(k))), c.k32(ord(ch)))
        matches = m if matches is None else c.and_(matches, m)
    return c.seq(
        c.let("i", c.sub(c.call("text_len", c.p("t")), c.k64(len(needle)))),
        c.loop(
            "find",
            c.if_(c.lt(v("i"), c.k64(0)), c.brk("find")),
            c.if_(matches, c.ret(c.some(O_I64, v("i")))),
            c.set(v("i"), c.sub(v("i"), c.k64(1))),
        ),
        c.ret(c.none(O_I64)),
    )


def _db_get(c, name, found, missing):
    """`tz::db().get(name())`: `found` (statements over the local `tz`) when found, else `missing`."""
    call = c.builder.call(c.op("f_time_zone_database_get"), c.builder.tuple(c.call("tz_db"), name()))
    return c.match(call, [("ok", found), ("err", missing)], bind="tz")


@fn(
    "system_read",
    [("path", TEXT)],
    O_TIME_ZONE,
    calls=[
        "system_read_link",
        "system_read_file",
        "bytes_buf_bytes",
        "bytes_len",
        "bytes_text",
        "tzif_utf8_valid",
        "system_rfind_zoneinfo",
        "text_len",
        "text_sub",
        "tz_db",
        "time_zone_database_get",
        "time_zone_tzif_system",
    ],
)
def system_read(c):
    """jiff's Unix `sys::read(db, path)`: a link whose target (UTF-8) has a `zoneinfo/` names the zone after it in
    the database; else the file's TZif data is an unnamed zone; none when neither works (the platform's kit reads
    no link where jiff doesn't, and no file where it can't). The buffers read are viewed (`target`, `data`) while
    they live: a zone made from them owns copies."""
    v = c.v
    n = lambda: c.call("bytes_len", v("target"))  # noqa: E731
    named = c.if_(
        c.call("tzif_utf8_valid", v("target"), c.k64(0), n()),
        c.seq(
            c.let("name", c.call("bytes_text", v("target"), c.k64(0), n())),
            c.match(
                c.call("system_rfind_zoneinfo", v("name")),
                [
                    (
                        "some",
                        _db_get(
                            c,
                            lambda: c.call(
                                "text_sub", v("name"), c.add(v("pos"), c.k64(9)), c.call("text_len", v("name"))
                            ),
                            c.ret(c.some(O_TIME_ZONE, v("tz"))),
                            c.seq(),
                        ),
                    ),
                    ("none", c.seq()),
                ],
                bind="pos",
            ),
        ),
    )
    unnamed = c.builder.call(c.op("f_time_zone_tzif_system"), v("data"))
    viewed = lambda name, then: c.seq(c.let(name, c.call("bytes_buf_bytes", v(name + "_buf"))), then)  # noqa: E731
    return c.seq(
        c.match(
            c.call("system_read_link", c.p("path")),
            [("some", viewed("target", named)), ("none", c.seq())],
            bind="target_buf",
        ),
        c.match(
            c.call("system_read_file", c.p("path")),
            [
                (
                    "some",
                    viewed(
                        "data",
                        c.match(
                            unnamed,
                            [("ok", c.ret(c.some(O_TIME_ZONE, v("tz")))), ("err", c.ret(c.none(O_TIME_ZONE)))],
                            bind="tz",
                        ),
                    ),
                ),
                ("none", c.ret(c.none(O_TIME_ZONE))),
            ],
            bind="data_buf",
        ),
    )


@fn(
    "system_env_tz_zone",
    [("value", BYTES)],
    TIME_ZONE,
    fallible=True,
    calls=[
        "bytes_len",
        "bytes_text",
        "tzif_utf8_valid",
        "tz_env_parse",
        "time_zone_posix",
        "time_zone_utc",
        "system_rfind_zoneinfo",
        "text_len",
        "text_sub",
        "tz_db",
        "time_zone_database_get",
        "system_read",
    ],
)
def system_env_tz_zone(c):
    """jiff's `get_env_tz` of a set `TZ` value."""
    v = c.v
    n = lambda: c.call("bytes_len", c.p("value"))  # noqa: E731
    parsed = c.builder.call(c.op("f_tz_env_parse"), c.p("value"))
    name_of_value = c.if_(
        c.call("tzif_utf8_valid", c.p("value"), c.k64(0), n()),
        c.yield_("name", c.call("bytes_text", c.p("value"), c.k64(0), n())),
        c.fail("tz_system_failed_posix_tz_and_utf8"),
    )
    # jiff's `TimeZone::posix` of the rule: the zone owns a copy of the text
    env = c.ret(c.call("time_zone_posix", c.call("bytes_text", c.p("value"), c.k64(0), n())))
    read = c.match(
        c.call("system_read", v("name")),
        [("some", c.ret(v("read"))), ("none", c.fail("tz_system_failed_env_tz_as_tzif"))],
        bind="read",
    )
    # the name (or path) to look up: an implementation's, or the whole value when it is no rule
    name = c.block(
        "name",
        c.match(
            parsed,
            [
                (
                    "ok",
                    c.match(v("env"), [("rule", env), ("implementation", c.yield_("name", v("k")))], bind="k"),
                ),
                ("err", name_of_value),
            ],
            bind="env",
        ),
    )
    return c.seq(
        c.if_(c.eq(n(), c.k64(0)), c.ret(c.call("time_zone_utc"))),
        c.let("name", name),
        c.match(
            c.call("system_rfind_zoneinfo", v("name")),
            [
                (
                    "some",
                    _db_get(
                        c,
                        lambda: c.call("text_sub", v("name"), c.add(v("pos"), c.k64(9)), c.call("text_len", v("name"))),
                        c.ret(v("tz")),
                        c.seq(),
                    ),
                ),
                ("none", _db_get(c, lambda: v("name"), c.ret(v("tz")), c.seq())),
            ],
            bind="pos",
        ),
        read,
    )


@fn(
    "system_get_force",
    [],
    TIME_ZONE,
    fallible=True,
    calls=[
        "system_env_tz",
        "bytes_buf_bytes",
        "system_env_tz_zone",
        "system_zone_default",
        "system_read",
        "tz_db",
        "time_zone_database_get",
    ],
)
def system_get_force(c):
    """jiff's `tz::system::get_force`: `TZ` when set (its value viewed while it lives), else the platform's zone
    (never cached)."""
    v = c.v
    from_env = lambda value: c.ret(c.call("system_env_tz_zone", c.call("bytes_buf_bytes", value)))  # noqa: E731
    platform = c.match(
        c.call("system_zone_default"),
        [
            ("none", c.seq()),
            (
                "path",
                c.match(c.call("system_read", v("d")), [("some", c.ret(v("z"))), ("none", c.seq())], bind="z"),
            ),
            ("name", _db_get(c, lambda: v("d"), c.ret(v("tz")), c.seq())),
        ],
        bind="d",
    )
    return c.seq(
        c.match(
            c.call("system_env_tz"),
            [
                ("unset", c.seq()),
                ("value", from_env(v("r"))),
            ],
            bind="r",
        ),
        platform,
        c.fail("tz_system_failed_system_time_zone"),
    )


def _later(c, a, b):
    """Whether the system time `a()` is after `b()` (both thunks; Rust's `Instant` `>`)."""
    return c.or_(
        c.gt(c.get(a(), "seconds"), c.get(b(), "seconds")),
        c.and_(
            c.eq(c.get(a(), "seconds"), c.get(b(), "seconds")),
            c.gt(c.get(a(), "nanoseconds"), c.get(b(), "nanoseconds")),
        ),
    )


@fn("system_expiration_after", [], O_SYSTEM_TIME, calls=["system_monotonic", "system_time_of_reading"])
def system_expiration_after(c):
    """jiff's `Expiration::after(TTL)`: the monotonic clock's instant plus the TTL (`checked_add`), none without a
    monotonic clock or past its range (an `Instant` is a `timespec`: the seconds overflow)."""
    v = c.v
    later = c.seq(
        c.let("now", c.call("system_time_of_reading", v("r"))),
        c.if_(
            c.gt(c.get(v("now"), "seconds"), c.k64(I64_MAX - TTL_SECONDS)),
            c.ret(c.none(O_SYSTEM_TIME)),
            c.ret(
                c.some(
                    O_SYSTEM_TIME,
                    c.new(
                        SYSTEM_TIME,
                        seconds=c.add(c.get(v("now"), "seconds"), c.k64(TTL_SECONDS)),
                        nanoseconds=c.get(v("now"), "nanoseconds"),
                    ),
                )
            ),
        ),
    )
    return c.match(c.call("system_monotonic"), [("some", later), ("none", c.ret(c.none(O_SYSTEM_TIME)))], bind="r")


@fn(
    "system_expiration_is_expired",
    [("expiration", O_SYSTEM_TIME)],
    "bool",
    calls=["system_monotonic", "system_time_of_reading"],
)
def system_expiration_is_expired(c):
    """jiff's `Expiration::is_expired`: none is expired, as is any instant without a monotonic clock; else whether
    the clock is past it."""
    v = c.v
    reading = c.match(
        c.call("system_monotonic"),
        [
            (
                "some",
                c.ret(_later(c, lambda: c.call("system_time_of_reading", v("r")), lambda: v("t"))),
            ),
            ("none", c.ret(c.k(True, "bool"))),
        ],
        bind="r",
    )
    return c.match(c.p("expiration"), [("some", reading), ("none", c.ret(c.k(True, "bool")))], bind="t")


@fn(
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
def time_zone_try_system(c):
    """`TimeZone::try_system`, jiff's `tz::system::get`: a clone of the cached zone while it hasn't expired (the
    entry taken out and put back; an expired one dropped), else `get_force`'s, a clone of it cached for the TTL (a
    failure is not cached)."""
    v = c.v
    cached = c.if_(
        c.not_(c.call("system_expiration_is_expired", c.get(v("cache"), "expiration"))),
        c.seq(
            c.let("tz", c.call("time_zone_clone", c.get(v("cache"), "tz"))),
            c.let("emptied", c.call("system_cache_replace", v("cache"))),
            c.ret(v("tz")),
        ),
    )
    entry = c.new(CACHE, tz=c.call("time_zone_clone", v("tz")), expiration=c.call("system_expiration_after"))
    return c.seq(
        c.match(c.call("system_cache_take"), [("some", cached), ("none", c.seq())], bind="cache"),
        c.let("tz", c.call("system_get_force")),
        c.let("replaced", c.call("system_cache_replace", entry)),
        c.ret(v("tz")),
    )


@fn("time_zone_system", [], TIME_ZONE, calls=["time_zone_try_system", "time_zone_unknown"])
def time_zone_system(c):
    """`TimeZone::system`: the system time zone, else the unknown zone."""
    tried = c.builder.call(c.op("f_time_zone_try_system"), c.builder.tuple())
    return c.match(tried, [("ok", c.ret(c.v("tz"))), ("err", c.ret(c.call("time_zone_unknown")))], bind="tz")


# The errors `time_zone_try_system` can return (the report names them).
SYSTEM_ERRORS = [
    "tz_system_failed_env_tz_as_tzif",
    "tz_system_failed_posix_tz_and_utf8",
    "tz_system_failed_system_time_zone",
]
# The instants the report gives a zone's offset at (seconds since the Unix epoch).
REPORT_SECONDS = [0, 1_700_000_000, 1_720_000_000]


@fn(
    "system_report",
    [("w", SINK)],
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
        "sink_len",
    ],
)
def system_report(c):
    """What the platform gives (the check apps' output, tests/jiff/jiff-now.py), one line each:
    `try_system ok <zone> <offset at each of REPORT_SECONDS>` or `try_system err <error>`, `system <zone>`,
    `monotonic some|none`, `now <timestamp>` and `zoned <zoned>` (or `err`); a zone is printed as jiff's
    `print_time_zone` (an unnamed one as `!unnamed`)."""
    v, builder = c.v, c.builder

    def lit(text):
        return c.seq(c.call("text_print", c.text_k(text), c.p("w")), c.seq())

    def zone(tz):
        printed = builder.call(
            c.op("f_datetime_printer_time_zone_to_string"), builder.tuple(c.call("datetime_printer_new"), tz, c.p("w"))
        )
        return c.match(printed, [("ok", c.seq()), ("err", lit("!unnamed"))], bind="printed")

    def offsets():
        out = []
        for n in REPORT_SECONDS:
            ts = c.new(TS, second=c.k64(n), nanosecond=c.k32(0))
            out.append(lit(" "))
            out.append(c.seq(c.call("offset_print", c.call("time_zone_to_offset", v("tz"), ts), c.p("w")), c.seq()))
        return out

    error = builder.match_of(v("tz"), "variant", lit("other"), *[(name, lit(name)) for name in SYSTEM_ERRORS])
    tried = builder.call(c.op("f_time_zone_try_system"), builder.tuple())

    def printed_or_err(fallible, printer):
        made = builder.call(c.op("f_" + fallible), builder.tuple())
        return c.match(made, [("ok", c.seq(c.call(printer, v("x"), c.p("w")), c.seq())), ("err", lit("err"))], bind="x")

    monotonic = c.match(c.call("system_monotonic"), [("some", lit("some")), ("none", lit("none"))], bind="r")
    return c.seq(
        lit("try_system "),
        c.match(
            tried,
            [("ok", c.seq(lit("ok "), zone(v("tz")), *offsets())), ("err", c.seq(lit("err "), error))],
            bind="tz",
        ),
        lit("\nsystem "),
        c.let("system", c.call("time_zone_system")),
        zone(v("system")),
        lit("\nmonotonic "),
        monotonic,
        lit("\nnow "),
        printed_or_err("timestamp_now", "timestamp_to_string"),
        lit("\nzoned "),
        printed_or_err("zoned_now", "zoned_to_string"),
        lit("\n"),
        c.ret(c.call("sink_len", c.p("w"))),
    )


CASES = []


# The check apps' runs (tests/jiff/jiff-now.py): each set `TZ` value (`{dir}` is the scratch directory the check
# makes, holding NOW_FILES), its expected report per target (`NOW_TARGETS`: the llvm kit's triples and js) from jiff
# itself (the second oracle, `oracle_python`: a Rust program of the real crate run under each value on this Unix
# machine) by the target's rule: Linux reads as jiff on Unix does (its own run); `("as", value)`: the target reads
# the value as jiff on Unix reads `value` (WASI has no links: it reads the link's file); `("lossy",)`: js decodes
# the environment's bytes lossily as node does; `("err", variant)`: jiff's error on that target, the system zone
# then unknown (js has no file system); `("skip",)`: no run (wasmtime passes text only). An unset `TZ` reads the
# machine's own zone, which the check computes where it runs (jiff-now.py `unset_expect`) from the oracle's report
# of every database zone (`_now_zones`).
ENV_AS_TZIF = ("err", "tz_system_failed_env_tz_as_tzif")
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
    ("file", "{dir}/unnamed", {"js": ENV_AS_TZIF}),
    ("colon_file", ":{dir}/unnamed", {"js": ENV_AS_TZIF}),
    ("link_zoneinfo", "{dir}/link", {TRIPLE_WASI: ("as", "{dir}/unnamed"), "js": ENV_AS_TZIF}),
    ("link_file", "{dir}/link_unnamed", {"js": ENV_AS_TZIF}),
    ("bad_utf8", b"\xff", {TRIPLE_WASI: ("skip",), "js": ("lossy",)}),
    ("colon_bad_utf8", b":\xff", {TRIPLE_WASI: ("skip",), "js": ("lossy",)}),
]
# The scratch directory: the TZif data of America/New_York (tz.py's `fat_new_york`) as `unnamed` and as
# `zoneinfo/Asia/Tokyo` (so a link read by name gives Tokyo, by its file New York), and two relative links to them
# (wasi follows a link only inside the preopened directory).
NOW_FILES = {"unnamed": "fat_new_york", "zoneinfo/Asia/Tokyo": "fat_new_york"}
NOW_LINKS = {"link": "zoneinfo/Asia/Tokyo", "link_unnamed": "unnamed"}
NOW_TARGETS = [TRIPLE_LINUX, TRIPLE_WASI, "js"]
NOW_EXPECTED = "tests/jiff/jiff-now-expected.json"
# jiff's error texts (error/tz/system.rs; the context `FailedEnvTz` wraps the first two), by variant
_ERROR_TEXTS = [
    ("tz_system_failed_env_tz_as_tzif", "as a TZif file after attempting (and failing) a tzdb lookup"),
    ("tz_system_failed_posix_tz_and_utf8", "as either a POSIX time zone transition string or as valid UTF-8"),
    ("tz_system_failed_system_time_zone", "failed to find system time zone"),
]
_NOW_RS = r"""use jiff::fmt::temporal::DateTimePrinter;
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
    d = pathlib.Path(directory)
    for rel, fx in NOW_FILES.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes(fixture_bytes(fx))
    for rel, target in NOW_LINKS.items():
        os.symlink(target, d / rel)


def _now_value(value, directory):
    """A `NOW_TZ` value as the environment's bytes (`{dir}` substituted)."""
    raw = value if isinstance(value, bytes) else value.encode()
    return raw.replace(b"{dir}", str(directory).encode())


def _now_run(exe, value, directory):
    done = subprocess.run([exe], env={b"TZ": _now_value(value, directory)}, capture_output=True, check=True)
    lines = dict(line.split(" ", 1) for line in done.stdout.decode().splitlines())
    tried = lines["try_system"]
    if tried.startswith("err "):
        found = [variant for variant, text in _ERROR_TEXTS if text in tried]
        tried = "err " + (found[0] if found else "other")
    return {"try_system": tried, "system": lines["system"], "zoned_at": lines["zoned_at"]}, lines["unknown_zoned_at"]


def _now_zones(exe):
    """The report of every database zone (the expected file's `zones`; the zic oracle's TZif data of each name,
    zic_db_expected.json, as the bundled database holds it; `UTC` and `Etc/Unknown` jiff's special zones): by name,
    its offsets at REPORT_SECONDS (the text after the zone in `try_system ok`) and its text at ZONED_AT."""
    from .zic_db import EXPECTED

    lines = [name + " " + data for name, _, data in json.loads(EXPECTED.read_text())] + ["Etc/Unknown "]
    names = [line.split(" ", 1)[0] for line in lines]
    assert "UTC" in names and len(set(n.lower() for n in names)) == len(names)
    done = subprocess.run(
        [exe, "zones"], input="\n".join(lines) + "\n", env={}, capture_output=True, text=True, check=True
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
    d = pathlib.Path(directory).resolve()
    project = d / "now"
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "Cargo.toml").write_text(CARGO_TOML.replace('name = "jiff-oracle"', 'name = "jiff-now-oracle"'))
    rs = _NOW_RS.replace("SECONDS", ", ".join(str(n) for n in REPORT_SECONDS)).replace("ZONED_AT", str(ZONED_AT))
    (project / "src" / "main.rs").write_text(rs)
    target = d / "target"
    subprocess.run(
        ["cargo", "build", "--offline", "-q", "--release"],
        cwd=project,
        check=True,
        env={**os.environ, "CARGO_TARGET_DIR": str(target)},
    )
    exe = str(target / "release" / "jiff-now-oracle")
    runs = []
    unknown = None
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        now_scratch(tmp, lambda fx: bytes(FAT[fx][1]))
        for label, value, rules in NOW_TZ:
            own, unknown = _now_run(exe, value, tmp)
            expect = {}
            for t in NOW_TARGETS:
                rule = rules.get(t)
                if rule is None:
                    expect[t] = own
                elif rule[0] == "as":
                    expect[t] = _now_run(exe, rule[1], tmp)[0]
                elif rule[0] == "lossy":
                    expect[t] = _now_run(exe, value.decode("utf-8", "replace"), tmp)[0]
                elif rule[0] == "err":
                    expect[t] = {"try_system": "err " + rule[1], "system": "Etc/Unknown", "zoned_at": unknown}
                else:
                    assert rule == ("skip",), rule
                    expect[t] = None
            tz = {"hex": value.hex()} if isinstance(value, bytes) else {"text": value}
            runs.append({"label": label, "tz": tz, "expect": expect})
    fixtures = {fx: bytes(FAT[fx][1]).hex() for fx in sorted(set(NOW_FILES.values()))}
    out = {
        "zoned_at": ZONED_AT,
        "report_seconds": REPORT_SECONDS,
        "unknown_zoned_at": unknown,
        "files": NOW_FILES,
        "links": NOW_LINKS,
        "fixtures": fixtures,
        "runs": runs,
        "zones": _now_zones(exe),
    }
    return [], {NOW_EXPECTED: json.dumps(out, indent=1) + "\n"}
