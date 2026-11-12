"""TZif data (jiff-core src/tz/tzif: the parser and its queries, as jiff's `TimeZone::tzif` uses them).

The data is binary (the kit type `bytes`, spec.KIT_TYPES: `bytes_len`, `bytes_byte`, `bytes_text`) and is never
copied: `tzif_parse` validates it all as jiff-core's parser does and yields `tzif`, the header of the data block used
(the v1 block of a v1 file, else the v2+ block), the offsets of the block's sections, the footer's POSIX time zone
(posix.py) and the length the data takes; the queries (`tzif_to_offset`, `tzif_to_offset_info`,
`tzif_to_ambiguous_offset`, `tzif_previous_transition`, `tzif_next_transition`) take the data with it and read the
transitions, local time types and designations from the data, by Rust's binary search over the transition times
(`tzif_search_second`) and over the transitions' civil starts (`tzif_search_civil`): the same algorithm as Rust's
`binary_search`, so even unsorted or duplicated transitions give jiff's results. jiff-core's precomputed sequences are
derived per index: transition 0 is its dummy (`Timestamp::MIN`, local time type 0), transition `j > 0` the data's
`j - 1`th, its time clamped to the timestamps (`tzif_transition_second`), its civil start and end and kind from its
offset and the previous one's (`tzif_civil`).

jiff-core "fattens" TZif data with transitions from the POSIX time zone up to 2038 when its `tz-fat` feature is on (a
speed-up: a slim zone answers from the POSIX time zone instead). Fattening materializes transitions, so the port
answers as the slim data does (jiff-core without `tz-fat`, which the oracle builds).

Errors: jiff-core's `ParseErrorKind`, each an `error` variant (`tzif_<kind>`) whose payload is the nested error as an
enum (`tzif_<type>_error`). Not ported: the header's count conversions and length overflows (`ParseCount`,
`InvalidDataBlock`, `InvalidTimeCount`, `InvalidTypeCount`, `InvalidLeapSecondCount`, and `ParseErrorKind::Header`,
which only they make) and `TimeZoneDesignatorError::InvalidLength`: a count is a u32, which neither overflows a 64-bit
`usize` nor does a product of one with a small constant. A footer's POSIX time zone that doesn't parse
(`FooterError::InvalidPosixTz`) fails with the POSIX parse error itself (posix.py's `posix_*` variants: the error
union can't hold itself). The CRC32 checksum (jiff's equality of time zones) isn't computed."""

import calendar
import struct as pystruct
import time

from . import tzif_data
from .civil import DATE, DATETIME, TIME
from .offset import OFFSET
from .posix import AMBIGUOUS, AMBIGUOUS_PAIR, DST_KIND, O_TRANSITION, OFFSET_INFO, TRANSITION, TZ, tz_of
from .spec import (
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    FIXTURES,
    Case,
    enum,
    error,
    fixture,
    fn,
    kit_fn,
    option,
    struct,
)
from .text import TEXT, k64
from .timestamp import TS

BYTES = "bytes"

kit_fn("bytes_len", [("b", BYTES)], "i64")
kit_fn("bytes_byte", [("b", BYTES), ("i", "i64")], "i32")
kit_fn("bytes_text", [("b", BYTES), ("start", "i64"), ("end", "i64")], TEXT)

# --- the parsed data ---

# a data block's header (jiff-core's `Header`; `version` is its byte)
HEADER = struct(
    "tzif_header",
    ("version", "i32"),
    ("isutcnt", "i64"),
    ("isstdcnt", "i64"),
    ("leapcnt", "i64"),
    ("timecnt", "i64"),
    ("typecnt", "i64"),
    ("charcnt", "i64"),
)
# the data block's sections: their offsets in the data, `time_size` (4 or 8) and the end of the block
BLOCK = struct(
    "tzif_block",
    ("time_size", "i64"),
    ("times", "i64"),
    ("types", "i64"),
    ("infos", "i64"),
    ("chars", "i64"),
    ("leaps", "i64"),
    ("isstd", "i64"),
    ("isut", "i64"),
    ("end", "i64"),
)
O_TZ = option(TZ)
FOOTER = struct("tzif_footer", ("posix_tz", O_TZ), ("end", "i64"))
# the parsed data: the block used, the footer's POSIX time zone and the length the data takes
TZIF = struct("tzif", ("header", HEADER), ("block", BLOCK), ("posix_tz", O_TZ), ("end", "i64"))
# Rust's `binary_search` result: `Ok(index)` (found) or `Err(index)`
SEARCH = struct("tzif_search", ("found", "bool"), ("index", "i64"))
KIND = enum("tzif_transition_kind", "unambiguous", "gap", "fold")
# a transition's civil start and end (jiff-core's `civil_starts`, `civil_ends`, `TransitionKind`)
CIVIL = struct("tzif_transition_civil", ("kind", KIND), ("start", DATETIME), ("end", DATETIME))

# --- the parse errors (jiff-core's error types, see the module docs) ---

HEADER_ERROR = enum(
    "tzif_header_error",
    "mismatch_magic",
    "mismatch_std_type",
    "mismatch_ut_type",
    "too_short",
    "zero_char",
    "zero_type",
)
SPLIT_ERROR = enum(
    "tzif_split_at_error",
    "v1",
    "leap_seconds",
    "local_time_types",
    "standard_wall_indicators",
    "time_zone_designations",
    "transition_times",
    "transition_types",
    "ut_local_indicators",
)
TRANSITION_TYPE_ERROR = enum("tzif_transition_type_error", "exceeds_local_time_types", ("split", SPLIT_ERROR))
DESIGNATOR_ERROR = enum(
    "tzif_time_zone_designator_error",
    "invalid_end",
    "invalid_start",
    "invalid_utf8",
    "missing_nul",
    ("split", SPLIT_ERROR),
)
INDICATOR_ERROR = enum(
    "tzif_indicator_error",
    "invalid_combination",
    "invalid_std_wall_indicator",
    "invalid_ut_wall_combination",
    ("split", SPLIT_ERROR),
    "ut_local_non_zero",
)
FOOTER_ERROR = enum("tzif_footer_error", "mismatch_end", "terminator_not_found", "unexpected_end")
INCONSISTENT_ERROR = enum("tzif_inconsistent_posix_time_zone_error", "designation", "dst", "offset")

# jiff-core's `ParseErrorKind` (the local time type's is its offset)
error("tzif_footer", FOOTER_ERROR)
error("tzif_header32", HEADER_ERROR)
error("tzif_header64", HEADER_ERROR)
error("tzif_inconsistent_posix_time_zone", INCONSISTENT_ERROR)
error("tzif_indicator", INDICATOR_ERROR)
error("tzif_local_time_type", "i32")
error("tzif_split_at", SPLIT_ERROR)
error("tzif_time_zone_designator", DESIGNATOR_ERROR)
error("tzif_transition_type", TRANSITION_TYPE_ERROR)

HEADER_LEN = 44
# jiff-core's footer scan limit
FOOTER_SCAN = 1024


def k32(c, n):
    return c.k(n, "i32")


def _byte(c, at):
    """The byte of the parameter `data` at `at` (an i64 within the data), as an i64."""
    return c.wrap(c.call("bytes_byte", c.p("data"), at), "i64")


def _len(c):
    return c.call("bytes_len", c.p("data"))


def _tz(c, *fields):
    """A field of the parameter `tz` (a `tzif`)."""
    return c.get(c.p("tz"), *fields)


def _for(c, label, index, end, *stmts):
    """`for <index> in 0..end()`: the i64 local `index` (bound here) counting up to `end()` (a thunk)."""
    return c.seq(
        c.let(index, k64(c, 0)),
        c.loop(
            label,
            c.if_(c.ge(c.v(index), end()), c.brk(label)),
            *stmts,
            c.set(c.v(index), c.add(c.v(index), k64(c, 1))),
        ),
    )


# --- reading the data ---


@fn("tzif_u32", [("data", BYTES), ("at", "i64")], "i64", calls=["bytes_byte"])
def tzif_u32(c):
    """The big-endian u32 at `at`."""
    out = _byte(c, c.p("at"))
    for k in range(1, 4):
        out = c.add(c.mul(out, k64(c, 256)), _byte(c, c.add(c.p("at"), k64(c, k))))
    return c.ret(out)


@fn("tzif_i32", [("data", BYTES), ("at", "i64")], "i64", calls=["tzif_u32"])
def tzif_i32(c):
    """The big-endian i32 at `at`, as an i64."""
    return c.seq(
        c.let("u", c.call("tzif_u32", c.p("data"), c.p("at"))),
        c.ret(c.if_(c.ge(c.v("u"), k64(c, 2**31)), c.sub(c.v("u"), k64(c, 2**32)), c.v("u"))),
    )


@fn("tzif_i64", [("data", BYTES), ("at", "i64")], "i64", calls=["tzif_i32", "tzif_u32"])
def tzif_i64(c):
    """The big-endian i64 at `at`: its high half (signed) times 2^32 plus its low half, which never overflows."""
    return c.ret(
        c.add(
            c.mul(c.call("tzif_i32", c.p("data"), c.p("at")), k64(c, 2**32)),
            c.call("tzif_u32", c.p("data"), c.add(c.p("at"), k64(c, 4))),
        )
    )


@fn(
    "tzif_transition_second",
    [("data", BYTES), ("tz", TZIF), ("j", "i64")],
    "i64",
    calls=["tzif_i32", "tzif_i64"],
)
def tzif_transition_second(c):
    """The Unix second of transition `j` (0 is jiff-core's dummy, `Timestamp::MIN`), clamped to the timestamps."""
    at = c.add(_tz(c, "block", "times"), c.mul(c.sub(c.p("j"), k64(c, 1)), _tz(c, "block", "time_size")))
    return c.seq(
        c.if_(c.eq(c.p("j"), k64(c, 0)), c.ret(k64(c, UNIX_EPOCH_SECONDS_MIN))),
        c.let("at", at),
        c.let(
            "s",
            c.if_(
                c.eq(_tz(c, "block", "time_size"), k64(c, 4)),
                c.call("tzif_i32", c.p("data"), c.v("at")),
                c.call("tzif_i64", c.p("data"), c.v("at")),
            ),
        ),
        c.if_(c.lt(c.v("s"), k64(c, UNIX_EPOCH_SECONDS_MIN)), c.ret(k64(c, UNIX_EPOCH_SECONDS_MIN))),
        c.if_(c.gt(c.v("s"), k64(c, UNIX_EPOCH_SECONDS_MAX)), c.ret(k64(c, UNIX_EPOCH_SECONDS_MAX))),
        c.ret(c.v("s")),
    )


@fn("tzif_transition_type", [("data", BYTES), ("tz", TZIF), ("j", "i64")], "i64", calls=["bytes_byte"])
def tzif_transition_type(c):
    """The local time type of transition `j` (the dummy's is 0)."""
    return c.seq(
        c.if_(c.eq(c.p("j"), k64(c, 0)), c.ret(k64(c, 0))),
        c.ret(_byte(c, c.sub(c.add(_tz(c, "block", "types"), c.p("j")), k64(c, 1)))),
    )


@fn(
    "tzif_type_offset",
    [("data", BYTES), ("tz", TZIF), ("j", "i64")],
    OFFSET,
    calls=["tzif_transition_type", "tzif_i32"],
)
def tzif_type_offset(c):
    """The offset of transition `j`'s local time type."""
    return c.seq(
        c.let("t", c.call("tzif_transition_type", c.p("data"), c.p("tz"), c.p("j"))),
        c.let("at", c.add(_tz(c, "block", "infos"), c.mul(c.v("t"), k64(c, 6)))),
        c.ret(c.new(OFFSET, seconds=c.wrap(c.call("tzif_i32", c.p("data"), c.v("at")), "i32"))),
    )


@fn(
    "tzif_type_info",
    [("data", BYTES), ("tz", TZIF), ("j", "i64")],
    OFFSET_INFO,
    calls=["tzif_transition_type", "tzif_type_offset", "bytes_byte", "bytes_text"],
)
def tzif_type_info(c):
    """The offset, abbreviation and DST of transition `j`'s local time type (its designation runs from its start in
    the designations to the NUL the parser found)."""
    chars = lambda: _tz(c, "block", "chars")  # noqa: E731
    return c.seq(
        c.let("t", c.call("tzif_transition_type", c.p("data"), c.p("tz"), c.p("j"))),
        c.let("at", c.add(_tz(c, "block", "infos"), c.mul(c.v("t"), k64(c, 6)))),
        c.let("start", c.add(chars(), _byte(c, c.add(c.v("at"), k64(c, 5))))),
        c.let("end", c.v("start")),
        c.loop(
            "nul",
            c.if_(c.eq(_byte(c, c.v("end")), k64(c, 0)), c.brk("nul")),
            c.set(c.v("end"), c.add(c.v("end"), k64(c, 1))),
        ),
        c.let(
            "dst",
            c.if_(
                c.eq(_byte(c, c.add(c.v("at"), k64(c, 4))), k64(c, 1)),
                c.enum(DST_KIND, "yes"),
                c.enum(DST_KIND, "no"),
            ),
        ),
        c.ret(
            c.new(
                OFFSET_INFO,
                offset=c.call("tzif_type_offset", c.p("data"), c.p("tz"), c.p("j")),
                abbreviation=c.call("bytes_text", c.p("data"), c.v("start"), c.v("end")),
                dst=c.v("dst"),
            )
        ),
    )


@fn(
    "tzif_transition",
    [("data", BYTES), ("tz", TZIF), ("j", "i64")],
    TRANSITION,
    calls=["tzif_type_info", "tzif_transition_second"],
)
def tzif_transition(c):
    """Transition `j` as a `time_zone_transition`."""
    info = lambda f: c.get(c.v("info"), f)  # noqa: E731
    return c.seq(
        c.let("info", c.call("tzif_type_info", c.p("data"), c.p("tz"), c.p("j"))),
        c.let("s", c.call("tzif_transition_second", c.p("data"), c.p("tz"), c.p("j"))),
        c.ret(
            c.new(
                TRANSITION,
                timestamp=c.new(TS, second=c.v("s"), nanosecond=k32(c, 0)),
                offset=info("offset"),
                abbreviation=info("abbreviation"),
                dst=info("dst"),
            )
        ),
    )


def _datetime_min(c):
    """`DateTime::MIN`: -9999-01-01T00:00:00."""
    return c.new(
        DATETIME,
        date=c.new(DATE, year=c.k(-9999, "i16"), month=c.k(1, "i8"), day=c.k(1, "i8")),
        time=c.new(TIME, hour=c.k(0, "i8"), minute=c.k(0, "i8"), second=c.k(0, "i8"), subsec_nanosecond=k32(c, 0)),
    )


@fn("tzif_datetime_second", [("dt", DATETIME)], DATETIME)
def tzif_datetime_second(c):
    """`dt` without its subsecond (jiff-core's TZif `DateTime::new`: the transitions' civil datetimes are seconds)."""
    t = lambda f: c.get(c.p("dt"), "time", f)  # noqa: E731
    d = lambda f: c.get(c.p("dt"), "date", f)  # noqa: E731
    return c.ret(
        c.new(
            DATETIME,
            date=c.new(DATE, year=d("year"), month=d("month"), day=d("day")),
            time=c.new(TIME, hour=t("hour"), minute=t("minute"), second=t("second"), subsec_nanosecond=k32(c, 0)),
        )
    )


@fn("tzif_datetime_cmp", [("a", DATETIME), ("b", DATETIME)], "i8", calls=["posix_datetime_lt"])
def tzif_datetime_cmp(c):
    """The order of `a` and `b` (-1, 0, 1)."""
    return c.seq(
        c.if_(c.call("posix_datetime_lt", c.p("a"), c.p("b")), c.ret(c.k(-1, "i8"))),
        c.if_(c.call("posix_datetime_lt", c.p("b"), c.p("a")), c.ret(c.k(1, "i8"))),
        c.ret(c.k(0, "i8")),
    )


@fn(
    "tzif_civil",
    [("data", BYTES), ("tz", TZIF), ("j", "i64")],
    CIVIL,
    calls=["tzif_transition_second", "tzif_type_offset", "timestamp_to_datetime"],
)
def tzif_civil(c):
    """Transition `j`'s civil start and end (`add_civil_datetimes_to_transitions`): the dummy's are `DateTime::MIN`;
    an offset ahead of the previous one makes a gap, one behind it a fold, from the wall clock time of the earlier
    offset to that of the later."""
    off = lambda name: c.get(c.v(name), "seconds")  # noqa: E731

    def at(offset):
        return c.call("timestamp_to_datetime", c.v("ts"), c.v(offset))

    def civil(kind, start, end):
        return c.ret(c.new(CIVIL, kind=c.enum(KIND, kind), start=start, end=end))

    return c.seq(
        c.if_(c.eq(c.p("j"), k64(c, 0)), civil("unambiguous", _datetime_min(c), _datetime_min(c))),
        c.let(
            "ts",
            c.new(TS, second=c.call("tzif_transition_second", c.p("data"), c.p("tz"), c.p("j")), nanosecond=k32(c, 0)),
        ),
        c.let("off", c.call("tzif_type_offset", c.p("data"), c.p("tz"), c.p("j"))),
        c.let("prev", c.call("tzif_type_offset", c.p("data"), c.p("tz"), c.sub(c.p("j"), k64(c, 1)))),
        c.if_(c.eq(off("prev"), off("off")), civil("unambiguous", at("prev"), at("prev"))),
        c.if_(c.lt(off("prev"), off("off")), civil("gap", at("prev"), at("off"))),
        civil("fold", at("off"), at("prev")),
    )


@fn(
    "tzif_civil_start_cmp",
    [("data", BYTES), ("tz", TZIF), ("j", "i64"), ("dt", DATETIME)],
    "i8",
    calls=["tzif_civil", "tzif_datetime_cmp"],
)
def tzif_civil_start_cmp(c):
    """The order of transition `j`'s civil start and `dt`."""
    return c.seq(
        c.let("civil", c.call("tzif_civil", c.p("data"), c.p("tz"), c.p("j"))),
        c.ret(c.call("tzif_datetime_cmp", c.get(c.v("civil"), "start"), c.p("dt"))),
    )


def _search(c, cmp):
    """Rust's `binary_search_by` over the transitions (`timecnt + 1`, the dummy first) with `cmp(index)` (an i8 or
    i64 expression: the element's order against the target), as it is written in Rust 1.99's core."""
    return c.seq(
        c.let("size", c.add(_tz(c, "header", "timecnt"), k64(c, 1))),
        c.let("base", k64(c, 0)),
        c.loop(
            "search",
            c.if_(c.le(c.v("size"), k64(c, 1)), c.brk("search")),
            c.let("half", c.div(c.v("size"), k64(c, 2))),
            c.let("mid", c.add(c.v("base"), c.v("half"))),
            c.if_(c.le(cmp(c.v("mid")), c.v("zero")), c.set(c.v("base"), c.v("mid"))),
            c.set(c.v("size"), c.sub(c.v("size"), c.v("half"))),
        ),
        c.let("last", cmp(c.v("base"))),
        c.if_(c.eq(c.v("last"), c.v("zero")), c.ret(c.new(SEARCH, found=c.k(True, "bool"), index=c.v("base")))),
        c.ret(
            c.new(
                SEARCH,
                found=c.k(False, "bool"),
                index=c.if_(c.lt(c.v("last"), c.v("zero")), c.add(c.v("base"), k64(c, 1)), c.v("base")),
            )
        ),
    )


@fn(
    "tzif_search_second",
    [("data", BYTES), ("tz", TZIF), ("second", "i64")],
    SEARCH,
    calls=["tzif_transition_second"],
)
def tzif_search_second(c):
    """`timestamps.binary_search(&second)` (the element's order is its difference with `second`, which can't
    overflow: both are timestamps' seconds)."""
    return c.seq(
        c.let("zero", k64(c, 0)),
        _search(c, lambda j: c.sub(c.call("tzif_transition_second", c.p("data"), c.p("tz"), j), c.p("second"))),
    )


@fn(
    "tzif_search_civil",
    [("data", BYTES), ("tz", TZIF), ("dt", DATETIME)],
    SEARCH,
    calls=["tzif_civil_start_cmp"],
)
def tzif_search_civil(c):
    """`civil_starts.binary_search(&dt)` (`dt` to the second, `tzif_datetime_second`)."""
    return c.seq(
        c.let("zero", c.k(0, "i8")),
        _search(c, lambda j: c.call("tzif_civil_start_cmp", c.p("data"), c.p("tz"), j, c.p("dt"))),
    )


@fn(
    "tzif_local_index",
    [("data", BYTES), ("tz", TZIF), ("timestamp", TS)],
    "i64",
    calls=["tzif_transition_second", "tzif_search_second"],
)
def tzif_local_index(c):
    """The transition in effect at the timestamp (`to_local_time_type`'s index): the last one after the last
    transition, else the one found or the one before the insertion point. At the last, the POSIX time zone answers
    when there is one."""
    n = lambda: _tz(c, "header", "timecnt")  # noqa: E731
    second = lambda: c.get(c.p("timestamp"), "second")  # noqa: E731
    return c.seq(
        c.if_(
            c.gt(second(), c.call("tzif_transition_second", c.p("data"), c.p("tz"), n())),
            c.ret(n()),
        ),
        c.let("s", c.call("tzif_search_second", c.p("data"), c.p("tz"), second())),
        c.ret(
            c.if_(
                c.get(c.v("s"), "found"),
                c.get(c.v("s"), "index"),
                c.sub(c.get(c.v("s"), "index"), k64(c, 1)),
            )
        ),
    )


def _posix_at_last(c, index, answer):
    """The statement returning `answer(posix)` (the POSIX time zone bound as `posix`) when the transition `index()`
    is the last and the data has a POSIX time zone."""
    return c.if_(
        c.eq(index(), _tz(c, "header", "timecnt")),
        c.match(_tz(c, "posix_tz"), [("some", c.ret(answer(c.v("posix")))), ("none", c.seq())], bind="posix"),
    )


def _local_fn(name, ret, posix_fn, local_fn):
    """jiff-core's `to_offset` (`to_offset_info`): the local time type in effect at the timestamp, or the POSIX time
    zone's answer at or after the last transition."""

    @fn(
        name,
        [("data", BYTES), ("tz", TZIF), ("timestamp", TS)],
        ret,
        calls=["tzif_local_index", posix_fn, local_fn],
    )
    def gen(c):
        return c.seq(
            c.let("j", c.call("tzif_local_index", c.p("data"), c.p("tz"), c.p("timestamp"))),
            _posix_at_last(c, lambda: c.v("j"), lambda p: c.call(posix_fn, p, c.p("timestamp"))),
            c.ret(c.call(local_fn, c.p("data"), c.p("tz"), c.v("j"))),
        )


_local_fn("tzif_to_offset", OFFSET, "posix_tz_to_offset", "tzif_type_offset")
_local_fn("tzif_to_offset_info", OFFSET_INFO, "posix_tz_to_offset_info", "tzif_type_info")


@fn(
    "tzif_to_ambiguous_offset",
    [("data", BYTES), ("tz", TZIF), ("datetime", DATETIME)],
    AMBIGUOUS,
    calls=[
        "tzif_datetime_second",
        "tzif_search_civil",
        "tzif_civil",
        "tzif_type_offset",
        "posix_datetime_lt",
        "posix_tz_to_ambiguous_offset",
    ],
)
def tzif_to_ambiguous_offset(c):
    """jiff-core's `to_ambiguous_timestamp(..).offset()`: the transition whose civil start is the last at or before
    the datetime; within its gap or fold the datetime is ambiguous, else the POSIX time zone answers at the last
    transition, else its offset is the one."""
    dt = lambda: c.p("datetime")  # noqa: E731
    this = lambda: c.v("this")  # noqa: E731

    def ambiguous(kind):
        before = c.call("tzif_type_offset", c.p("data"), c.p("tz"), c.sub(this(), k64(c, 1)))
        pair = c.new(AMBIGUOUS_PAIR, before=before, after=c.v("off"))
        return c.if_(
            c.call("posix_datetime_lt", c.v("dtt"), c.get(c.v("civil"), "end")),
            c.ret(c.enum(AMBIGUOUS, kind, pair)),
        )

    return c.seq(
        c.let("dtt", c.call("tzif_datetime_second", dt())),
        c.let("s", c.call("tzif_search_civil", c.p("data"), c.p("tz"), c.v("dtt"))),
        c.let(
            "this",
            c.if_(c.get(c.v("s"), "found"), c.get(c.v("s"), "index"), c.sub(c.get(c.v("s"), "index"), k64(c, 1))),
        ),
        c.let("civil", c.call("tzif_civil", c.p("data"), c.p("tz"), this())),
        c.let("off", c.call("tzif_type_offset", c.p("data"), c.p("tz"), this())),
        c.match(
            c.get(c.v("civil"), "kind"),
            [("unambiguous", c.seq()), ("gap", ambiguous("gap")), ("fold", ambiguous("fold"))],
        ),
        _posix_at_last(c, this, lambda p: c.call("posix_tz_to_ambiguous_offset", p, dt())),
        c.ret(c.enum(AMBIGUOUS, "unambiguous", c.v("off"))),
    )


@fn(
    "tzif_previous_transition",
    [("data", BYTES), ("tz", TZIF), ("timestamp", TS)],
    O_TRANSITION,
    calls=["tzif_search_second", "tzif_transition", "posix_tz_previous_transition"],
)
def tzif_previous_transition(c):
    """jiff-core's `previous_transition`: the transition before the timestamp (a subsecond timestamp searched from
    the second after it, saturating); none for the dummy; at the last, the POSIX time zone's when it has one."""
    ts = lambda f: c.get(c.p("timestamp"), f)  # noqa: E731
    posix_prev = c.match(
        c.call("posix_tz_previous_transition", c.v("posix"), c.p("timestamp")),
        [("some", c.ret(c.some(O_TRANSITION, c.v("trans")))), ("none", c.seq())],
        bind="trans",
    )
    return c.seq(
        c.let("second", ts("second")),
        c.if_(
            c.ne(ts("nanosecond"), k32(c, 0)),
            c.if_(
                c.ge(c.v("second"), k64(c, UNIX_EPOCH_SECONDS_MAX)),
                c.set(c.v("second"), k64(c, UNIX_EPOCH_SECONDS_MAX)),
                c.set(c.v("second"), c.add(c.v("second"), k64(c, 1))),
            ),
        ),
        c.let("s", c.call("tzif_search_second", c.p("data"), c.p("tz"), c.v("second"))),
        c.let("index", c.sub(c.get(c.v("s"), "index"), k64(c, 1))),
        c.if_(c.le(c.v("index"), k64(c, 0)), c.ret(c.none(O_TRANSITION))),
        c.if_(
            c.eq(c.v("index"), _tz(c, "header", "timecnt")),
            c.match(_tz(c, "posix_tz"), [("some", posix_prev), ("none", c.seq())], bind="posix"),
        ),
        c.ret(c.some(O_TRANSITION, c.call("tzif_transition", c.p("data"), c.p("tz"), c.v("index")))),
    )


@fn(
    "tzif_next_transition",
    [("data", BYTES), ("tz", TZIF), ("timestamp", TS)],
    O_TRANSITION,
    calls=["tzif_search_second", "tzif_transition", "posix_tz_next_transition"],
)
def tzif_next_transition(c):
    """jiff-core's `next_transition`: the transition after the timestamp; past the last, the POSIX time zone's when
    it has one (none when it has none), else the last."""
    n = lambda: _tz(c, "header", "timecnt")  # noqa: E731
    return c.seq(
        c.let("s", c.call("tzif_search_second", c.p("data"), c.p("tz"), c.get(c.p("timestamp"), "second"))),
        c.let(
            "index",
            c.if_(c.get(c.v("s"), "found"), c.add(c.get(c.v("s"), "index"), k64(c, 1)), c.get(c.v("s"), "index")),
        ),
        c.if_(c.eq(c.v("index"), k64(c, 0)), c.ret(c.none(O_TRANSITION))),
        c.if_(
            c.gt(c.v("index"), n()),
            c.match(
                _tz(c, "posix_tz"),
                [
                    ("some", c.ret(c.call("posix_tz_next_transition", c.v("posix"), c.p("timestamp")))),
                    ("none", c.set(c.v("index"), n())),
                ],
                bind="posix",
            ),
        ),
        c.ret(c.some(O_TRANSITION, c.call("tzif_transition", c.p("data"), c.p("tz"), c.v("index")))),
    )


# --- parsing ---


@fn("tzif_is_possibly_tzif", [("data", BYTES)], "bool", calls=["bytes_len", "bytes_byte"])
def tzif_is_possibly_tzif(c):
    """jiff-core's `is_possibly_tzif`: the data starts with `TZif`."""
    stmts = [c.if_(c.lt(_len(c), k64(c, 4)), c.ret(c.k(False, "bool")))]
    for i, ch in enumerate("TZif"):
        stmts.append(c.if_(c.ne(_byte(c, k64(c, i)), k64(c, ord(ch))), c.ret(c.k(False, "bool"))))
    return c.seq(*stmts, c.ret(c.k(True, "bool")))


def _header_fn(name, variant):
    """jiff-core's `Header::parse` of the header at `at`, its errors as the error `variant`."""

    @fn(name, [("data", BYTES), ("at", "i64")], HEADER, fallible=True, calls=["bytes_len", "bytes_byte", "tzif_u32"])
    def gen(c):
        def fail(kind):
            return c.fail(variant, c.enum(HEADER_ERROR, kind))

        def count(k):
            return c.call("tzif_u32", c.p("data"), c.add(c.p("at"), k64(c, 20 + 4 * k)))

        magic = [
            c.if_(c.ne(_byte(c, c.add(c.p("at"), k64(c, i))), k64(c, ord(ch))), fail("mismatch_magic"))
            for i, ch in enumerate("TZif")
        ]
        names = ["isutcnt", "isstdcnt", "leapcnt", "timecnt", "typecnt", "charcnt"]
        typecnt = lambda: c.v("typecnt")  # noqa: E731
        return c.seq(
            c.if_(c.lt(c.sub(_len(c), c.p("at")), k64(c, HEADER_LEN)), fail("too_short")),
            *magic,
            *[c.let(n, count(k)) for k, n in enumerate(names)],
            c.if_(c.and_(c.ne(c.v("isutcnt"), k64(c, 0)), c.ne(c.v("isutcnt"), typecnt())), fail("mismatch_ut_type")),
            c.if_(
                c.and_(c.ne(c.v("isstdcnt"), k64(c, 0)), c.ne(c.v("isstdcnt"), typecnt())), fail("mismatch_std_type")
            ),
            c.if_(c.lt(typecnt(), k64(c, 1)), fail("zero_type")),
            c.if_(c.lt(c.v("charcnt"), k64(c, 1)), fail("zero_char")),
            c.ret(
                c.new(
                    HEADER,
                    version=c.call("bytes_byte", c.p("data"), c.add(c.p("at"), k64(c, 4))),
                    **{n: c.v(n) for n in names},
                )
            ),
        )


_header_fn("tzif_header32_parse", "tzif_header32")
_header_fn("tzif_header64_parse", "tzif_header64")


@fn("tzif_utf8_valid", [("data", BYTES), ("start", "i64"), ("end", "i64")], "bool", calls=["bytes_byte"])
def tzif_utf8_valid(c):
    """Whether the bytes `start` to `end` are UTF-8 (Rust's `String::from_utf8`: no overlong forms, surrogates or
    code points past U+10FFFF)."""
    v = c.v
    b = lambda: v("b")  # noqa: E731

    def within(x, lo, hi):
        return c.and_(c.ge(x, k64(c, lo)), c.le(x, k64(c, hi)))

    def lead(cond, width, lo=0x80, hi=0xBF):
        return c.if_(
            cond,
            c.seq(c.set(v("w"), k64(c, width)), c.set(v("lo"), k64(c, lo)), c.set(v("hi"), k64(c, hi))),
        )

    def cont(k):
        return c.if_(
            c.and_(c.gt(v("w"), k64(c, k)), c.not_(within(_byte(c, c.add(v("i"), k64(c, k))), 0x80, 0xBF))),
            c.ret(c.k(False, "bool")),
        )

    return c.seq(
        c.let("i", c.p("start")),
        c.loop(
            "chars",
            c.if_(c.ge(v("i"), c.p("end")), c.brk("chars")),
            c.let("b", _byte(c, v("i"))),
            c.let("w", k64(c, 0)),
            c.let("lo", k64(c, 0x80)),
            c.let("hi", k64(c, 0xBF)),
            lead(c.lt(b(), k64(c, 0x80)), 1),
            lead(within(b(), 0xC2, 0xDF), 2),
            lead(c.eq(b(), k64(c, 0xE0)), 3, lo=0xA0),
            lead(c.or_(within(b(), 0xE1, 0xEC), within(b(), 0xEE, 0xEF)), 3),
            lead(c.eq(b(), k64(c, 0xED)), 3, hi=0x9F),
            lead(c.eq(b(), k64(c, 0xF0)), 4, lo=0x90),
            lead(within(b(), 0xF1, 0xF3), 4),
            lead(c.eq(b(), k64(c, 0xF4)), 4, hi=0x8F),
            c.if_(c.eq(v("w"), k64(c, 0)), c.ret(c.k(False, "bool"))),
            c.if_(c.gt(c.add(v("i"), v("w")), c.p("end")), c.ret(c.k(False, "bool"))),
            c.if_(
                c.and_(
                    c.gt(v("w"), k64(c, 1)),
                    c.not_(
                        c.and_(
                            c.ge(_byte(c, c.add(v("i"), k64(c, 1))), v("lo")),
                            c.le(_byte(c, c.add(v("i"), k64(c, 1))), v("hi")),
                        )
                    ),
                ),
                c.ret(c.k(False, "bool")),
            ),
            cont(2),
            cont(3),
            c.set(v("i"), c.add(v("i"), v("w"))),
        ),
        c.ret(c.k(True, "bool")),
    )


@fn(
    "tzif_block_parse",
    [("data", BYTES), ("header", HEADER), ("at", "i64"), ("time_size", "i64")],
    BLOCK,
    fallible=True,
    calls=["bytes_len", "bytes_byte", "tzif_i32", "tzif_utf8_valid"],
)
def tzif_block_parse(c):
    """jiff-core's `parse_transitions` to `parse_indicators` over the data block at `at` (`time_size` bytes a time):
    each section must fit in the data; transition types must name local time types, offsets lie within jiff's,
    designations be UTF-8 with each type's designation starting on a character, NUL terminated and ending before
    256; leap seconds are skipped; the indicators must be 0 or 1 in the combinations jiff-core allows."""
    v = c.v
    h = lambda f: c.get(c.p("header"), f)  # noqa: E731
    pos = lambda: v("pos")  # noqa: E731

    def section(name, size, fail):
        """Binds `name` to the section's offset, fails unless `size()` bytes remain, moves past them."""
        return [
            c.let(name, pos()),
            c.if_(c.gt(size(), c.sub(v("len"), pos())), fail),
            c.set(v("pos"), c.add(pos(), size())),
        ]

    def split(variant, kind, nested=False):
        payload = c.enum(SPLIT_ERROR, kind)
        if nested:
            payload = c.enum(nested, "split", payload)
        return c.fail(variant, payload)

    def fail(variant, enum_, kind):
        return c.fail(variant, c.enum(enum_, kind))

    def info(k):
        return c.add(c.add(v("infos"), c.mul(v("t"), k64(c, 6))), k64(c, k))

    def designation():
        start = lambda: v("dstart")  # noqa: E731
        bad = lambda kind: fail("tzif_time_zone_designator", DESIGNATOR_ERROR, kind)  # noqa: E731
        cont = c.eq(c.rem(c.div(_byte(c, c.add(v("chars"), start())), k64(c, 64)), k64(c, 4)), k64(c, 2))
        return c.seq(
            c.let("dstart", _byte(c, info(5))),
            c.if_(c.gt(start(), h("charcnt")), bad("invalid_start")),
            c.if_(c.and_(c.lt(start(), h("charcnt")), cont), bad("invalid_start")),
            c.let("dend", start()),
            c.loop(
                "nul",
                c.if_(c.ge(v("dend"), h("charcnt")), bad("missing_nul")),
                c.if_(c.eq(_byte(c, c.add(v("chars"), v("dend"))), k64(c, 0)), c.brk("nul")),
                c.set(v("dend"), c.add(v("dend"), k64(c, 1))),
            ),
            c.if_(c.gt(v("dend"), k64(c, 255)), bad("invalid_end")),
        )

    def indicator(kind):
        return fail("tzif_indicator", INDICATOR_ERROR, kind)

    std = lambda: _byte(c, c.add(v("isstd"), v("i")))  # noqa: E731
    ut = lambda: _byte(c, c.add(v("isut"), v("i")))  # noqa: E731
    is_ = lambda x, n: c.eq(x, k64(c, n))  # noqa: E731
    std_only = _for(
        c,
        "std",
        "i",
        lambda: h("isstdcnt"),
        c.if_(c.and_(c.ne(std(), k64(c, 0)), c.ne(std(), k64(c, 1))), indicator("invalid_std_wall_indicator")),
    )
    both = _for(
        c,
        "both",
        "i",
        lambda: h("isstdcnt"),
        c.let("s", std()),
        c.let("u", ut()),
        c.if_(
            c.not_(
                c.or_(
                    c.or_(c.and_(is_(v("s"), 0), is_(v("u"), 0)), c.and_(is_(v("s"), 1), is_(v("u"), 0))),
                    c.and_(is_(v("s"), 1), is_(v("u"), 1)),
                )
            ),
            c.if_(
                c.and_(is_(v("s"), 0), is_(v("u"), 1)),
                indicator("invalid_ut_wall_combination"),
                indicator("invalid_combination"),
            ),
        ),
    )
    ut_only = _for(c, "ut", "i", lambda: h("isutcnt"), c.if_(c.ne(ut(), k64(c, 0)), indicator("ut_local_non_zero")))
    no_std, no_ut = is_(h("isstdcnt"), 0), is_(h("isutcnt"), 0)
    return c.seq(
        c.let("len", _len(c)),
        c.let("pos", c.p("at")),
        *section("times", lambda: c.mul(h("timecnt"), c.p("time_size")), split("tzif_split_at", "transition_times")),
        *section(
            "types",
            lambda: h("timecnt"),
            split("tzif_transition_type", "transition_types", TRANSITION_TYPE_ERROR),
        ),
        _for(
            c,
            "types",
            "i",
            lambda: h("timecnt"),
            c.if_(
                c.ge(_byte(c, c.add(v("types"), v("i"))), h("typecnt")),
                fail("tzif_transition_type", TRANSITION_TYPE_ERROR, "exceeds_local_time_types"),
            ),
        ),
        *section("infos", lambda: c.mul(h("typecnt"), k64(c, 6)), split("tzif_split_at", "local_time_types")),
        _for(
            c,
            "offsets",
            "t",
            lambda: h("typecnt"),
            c.let("off", c.call("tzif_i32", c.p("data"), info(0))),
            c.if_(
                c.not_(c.in_bounds(lambda: v("off"), "offset_total_seconds")),
                c.fail("tzif_local_time_type", c.wrap(v("off"), "i32")),
            ),
        ),
        *section(
            "chars",
            lambda: h("charcnt"),
            split("tzif_time_zone_designator", "time_zone_designations", DESIGNATOR_ERROR),
        ),
        c.if_(
            c.not_(c.call("tzif_utf8_valid", c.p("data"), v("chars"), c.add(v("chars"), h("charcnt")))),
            fail("tzif_time_zone_designator", DESIGNATOR_ERROR, "invalid_utf8"),
        ),
        _for(c, "designations", "t", lambda: h("typecnt"), designation()),
        *section(
            "leaps",
            lambda: c.mul(h("leapcnt"), c.add(c.p("time_size"), k64(c, 4))),
            split("tzif_split_at", "leap_seconds"),
        ),
        *section(
            "isstd",
            lambda: h("isstdcnt"),
            split("tzif_indicator", "standard_wall_indicators", INDICATOR_ERROR),
        ),
        *section("isut", lambda: h("isutcnt"), split("tzif_indicator", "ut_local_indicators", INDICATOR_ERROR)),
        c.if_(c.and_(no_std, c.not_(no_ut)), ut_only),
        c.if_(c.and_(c.not_(is_(h("isstdcnt"), 0)), is_(h("isutcnt"), 0)), std_only),
        c.if_(c.and_(c.not_(is_(h("isstdcnt"), 0)), c.not_(is_(h("isutcnt"), 0))), both),
        c.ret(
            c.new(
                BLOCK,
                time_size=c.p("time_size"),
                **{n: v(n) for n in ["times", "types", "infos", "chars", "leaps", "isstd", "isut"]},
                end=pos(),
            )
        ),
    )


@fn(
    "tzif_footer_parse",
    [("data", BYTES), ("at", "i64")],
    FOOTER,
    fallible=True,
    calls=["bytes_len", "bytes_byte", "bytes_text", "posix_tz_parse"],
)
def tzif_footer_parse(c):
    """jiff-core's `parse_footer`: a newline, the POSIX time zone (none when empty; a newline within the first 1024
    bytes after the first ends it) and the newline."""
    v = c.v

    def fail(kind):
        return c.fail("tzif_footer", c.enum(FOOTER_ERROR, kind))

    return c.seq(
        c.let("len", _len(c)),
        c.if_(c.ge(c.p("at"), v("len")), fail("unexpected_end")),
        c.if_(c.ne(_byte(c, c.p("at")), k64(c, 10)), fail("mismatch_end")),
        c.let("start", c.add(c.p("at"), k64(c, 1))),
        c.let("scan", c.sub(v("len"), v("start"))),
        c.if_(c.gt(v("scan"), k64(c, FOOTER_SCAN)), c.set(v("scan"), k64(c, FOOTER_SCAN))),
        c.let("k", k64(c, 0)),
        c.loop(
            "nl",
            c.if_(c.ge(v("k"), v("scan")), fail("terminator_not_found")),
            c.if_(c.eq(_byte(c, c.add(v("start"), v("k"))), k64(c, 10)), c.brk("nl")),
            c.set(v("k"), c.add(v("k"), k64(c, 1))),
        ),
        c.let("end", c.add(c.add(v("start"), v("k")), k64(c, 1))),
        c.if_(c.eq(v("k"), k64(c, 0)), c.ret(c.new(FOOTER, posix_tz=c.none(O_TZ), end=v("end")))),
        c.let(
            "posix", c.call("posix_tz_parse", c.call("bytes_text", c.p("data"), v("start"), c.add(v("start"), v("k"))))
        ),
        c.ret(c.new(FOOTER, posix_tz=c.some(O_TZ, v("posix")), end=v("end"))),
    )


@fn(
    "tzif_parse_blocks",
    [("data", BYTES)],
    TZIF,
    fallible=True,
    calls=["bytes_len", "tzif_header32_parse", "tzif_header64_parse", "tzif_block_parse", "tzif_footer_parse"],
)
def tzif_parse_blocks(c):
    """jiff-core's `parse32` (a v1 file: version 0) or `parse64` (the v1 block skipped, the v2+ block and the
    footer)."""
    v = c.v
    h = lambda f: c.get(v("h32"), f)  # noqa: E731

    def tzif(header, posix_tz, end):
        return c.ret(c.new(TZIF, header=header, block=v("block"), posix_tz=posix_tz, end=end))

    v1_len = c.add(
        c.add(c.add(c.mul(h("timecnt"), k64(c, 5)), c.mul(h("typecnt"), k64(c, 6))), h("charcnt")),
        c.add(c.add(c.mul(h("leapcnt"), k64(c, 8)), h("isstdcnt")), h("isutcnt")),
    )
    v1 = c.seq(
        c.let("block", c.call("tzif_block_parse", c.p("data"), v("h32"), k64(c, HEADER_LEN), k64(c, 4))),
        tzif(v("h32"), c.none(O_TZ), c.get(v("block"), "end")),
    )
    return c.seq(
        c.let("h32", c.call("tzif_header32_parse", c.p("data"), k64(c, 0))),
        c.if_(c.eq(h("version"), k32(c, 0)), v1),
        c.let("v1_len", v1_len),
        c.if_(
            c.gt(v("v1_len"), c.sub(_len(c), k64(c, HEADER_LEN))), c.fail("tzif_split_at", c.enum(SPLIT_ERROR, "v1"))
        ),
        c.let("at", c.add(k64(c, HEADER_LEN), v("v1_len"))),
        c.let("h64", c.call("tzif_header64_parse", c.p("data"), v("at"))),
        c.let(
            "block", c.call("tzif_block_parse", c.p("data"), v("h64"), c.add(v("at"), k64(c, HEADER_LEN)), k64(c, 8))
        ),
        c.let("footer", c.call("tzif_footer_parse", c.p("data"), c.get(v("block"), "end"))),
        tzif(v("h64"), c.get(v("footer"), "posix_tz"), c.get(v("footer"), "end")),
    )


@fn(
    "tzif_parse",
    [("data", BYTES)],
    TZIF,
    fallible=True,
    calls=["tzif_parse_blocks", "tzif_transition_second", "tzif_type_info", "posix_tz_to_offset_info", "text_eq"],
)
def tzif_parse(c):
    """jiff-core's `TimeZone::parse` (jiff's `TimeZone::tzif`): the data blocks, then
    `verify_posix_time_zone_consistency`: with transitions and a POSIX time zone, the POSIX time zone's offset,
    DST and abbreviation at the last transition must be its local time type's."""
    v = c.v
    n = lambda: c.get(v("tz"), "header", "timecnt")  # noqa: E731

    def fail(kind):
        return c.fail("tzif_inconsistent_posix_time_zone", c.enum(INCONSISTENT_ERROR, kind))

    def is_dst(x):
        return c.match(x, [("no", c.k(False, "bool")), ("yes", c.k(True, "bool"))])

    p = lambda f: c.get(v("pinfo"), f)  # noqa: E731
    t = lambda f: c.get(v("tinfo"), f)  # noqa: E731
    check = c.seq(
        c.let("second", c.call("tzif_transition_second", c.p("data"), v("tz"), n())),
        c.let("tinfo", c.call("tzif_type_info", c.p("data"), v("tz"), n())),
        c.let(
            "pinfo", c.call("posix_tz_to_offset_info", v("posix"), c.new(TS, second=v("second"), nanosecond=k32(c, 0)))
        ),
        c.if_(c.ne(c.get(p("offset"), "seconds"), c.get(t("offset"), "seconds")), fail("offset")),
        c.let("pdst", is_dst(p("dst"))),
        c.let("tdst", is_dst(t("dst"))),
        c.if_(c.if_(v("pdst"), c.not_(v("tdst")), v("tdst")), fail("dst")),
        c.if_(c.not_(c.call("text_eq", p("abbreviation"), t("abbreviation"))), fail("designation")),
    )
    return c.seq(
        c.let("tz", c.call("tzif_parse_blocks", c.p("data"))),
        c.if_(
            c.gt(n(), k64(c, 0)),
            c.match(c.get(v("tz"), "posix_tz"), [("some", check), ("none", c.seq())], bind="posix"),
        ),
        c.ret(v("tz")),
    )


# --- tests: fixtures (spec.FIXTURES) ---

REAL = tzif_data.zones()
for _name, _data in REAL.items():
    fixture(_name, _data)


# --- tests: the parsed form of a valid fixture (the oracle checks jiff-core's parse agrees, `tzq`) ---


def tzif_of(data):
    """The `tzif` JSON value of the valid TZif `data`."""

    def header(at):
        names = ["isutcnt", "isstdcnt", "leapcnt", "timecnt", "typecnt", "charcnt"]
        return dict(version=data[at + 4], **dict(zip(names, pystruct.unpack(">6I", data[at + 20 : at + 44]))))

    def block(h, at, size):
        out = {"time_size": size, "times": at}
        out["types"] = at + h["timecnt"] * size
        out["infos"] = out["types"] + h["timecnt"]
        out["chars"] = out["infos"] + 6 * h["typecnt"]
        out["leaps"] = out["chars"] + h["charcnt"]
        out["isstd"] = out["leaps"] + h["leapcnt"] * (size + 4)
        out["isut"] = out["isstd"] + h["isstdcnt"]
        out["end"] = out["isut"] + h["isutcnt"]
        return out

    h = header(0)
    if h["version"] == 0:
        b = block(h, HEADER_LEN, 4)
        return {"header": h, "block": b, "posix_tz": {"none": None}, "end": b["end"]}
    at = block(h, HEADER_LEN, 4)["end"]
    h = header(at)
    b = block(h, at + HEADER_LEN, 8)
    nl = data.index(b"\n", b["end"] + 1)
    text = data[b["end"] + 1 : nl].decode()
    return {"header": h, "block": b, "posix_tz": {"some": tz_of(text)} if text else {"none": None}, "end": nl + 1}


def _header(version, isut, isstd, leap, time, typ, char):
    return b"TZif" + bytes([version]) + bytes(15) + pystruct.pack(">6I", isut, isstd, leap, time, typ, char)


def _block(size, times=(), idxs=(), types=((0, 0, 0),), chars=b"UTC\0", leaps=(), isstd=b"", isut=b"", counts=None):
    """A data block: `types` (offset, dst, designation start), `leaps` (occurrence, correction); `counts` overrides
    the header's (isut, isstd, leap, time, type, char)."""
    fmt = ">i" if size == 4 else ">q"
    body = b"".join(pystruct.pack(fmt, t) for t in times) + bytes(idxs)
    body += b"".join(pystruct.pack(">iBB", o, d, s) for o, d, s in types) + chars
    body += b"".join(pystruct.pack(fmt, o) + pystruct.pack(">i", r) for o, r in leaps) + isstd + isut
    real = (len(isut), len(isstd), len(leaps), len(times), len(types), len(chars))
    return counts or real, body


def _file(version, v2=None, v1=None, footer=b"\n\n", tail=b""):
    """A TZif file: the v1 block `v1` (a `_block` of size 4; the empty UTC block by default), the v2+ block `v2` (size
    8) and the footer for a version other than 0."""
    counts, body = v1 or _block(4)
    out = _header(version, *counts) + body
    if version == 0:
        return out + tail
    counts, body = v2 or _block(8)
    return out + _header(version, *counts) + body + footer + tail


def _ny_v1():
    """America/New_York's data as a v1 file: its transitions that fit 32 bits, no footer."""
    t = tzif_of(REAL["new_york"])
    data = REAL["new_york"]
    b = t["block"]
    n, nt = t["header"]["timecnt"], t["header"]["typecnt"]
    times = [pystruct.unpack(">q", data[b["times"] + 8 * i : b["times"] + 8 * i + 8])[0] for i in range(n)]
    idxs = list(data[b["types"] : b["types"] + n])
    keep = [i for i in range(n) if -(2**31) <= times[i] < 2**31]
    types = [pystruct.unpack(">iBB", data[b["infos"] + 6 * i : b["infos"] + 6 * i + 6]) for i in range(nt)]
    chars = data[b["chars"] : b["chars"] + t["header"]["charcnt"]]
    return _file(0, v1=_block(4, [times[i] for i in keep], [idxs[i] for i in keep], types, chars))


EST = [(-18000, 0, 4), (-14400, 1, 0)]
EST_CHARS = b"EDT\0EST\0"
# a v3 file: transitions beyond jiff's range (clamped), leap seconds and both indicators
_CLAMPED = _block(
    8,
    [-(2**62), -(2**40), 0, 2**40, 2**62],
    [0, 1, 0, 1, 0],
    EST,
    EST_CHARS,
    leaps=[(78796800, 1), (2**40, 2)],
    isstd=b"\1\0",
    isut=b"\1\0",
)
# unsorted and repeated transition times
_UNSORTED = _block(8, [1000, 500, 500, 2000, 1500, 1500, 3000], [1, 0, 1, 0, 1, 1, 0], EST, EST_CHARS)
GOOD = {
    "v1_new_york": _ny_v1(),
    "minimal_v1": _file(0),
    "minimal_v2": _file(ord("2"), footer=b"\nUTC0\n"),
    "v2_dst_rule_only": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS), footer=b"\nEST5EDT,M3.2.0,M11.1.0\n"),
    "v3_clamped": _file(ord("3"), _CLAMPED, footer=b"\nEST5EDT,M3.2.0,M11.1.0\n", tail=b"trailing"),
    "v4_unsorted": _file(ord("4"), _UNSORTED, footer=b"\n\n"),
    # a version byte that isn't a digit is a v2+ file
    "vx_utf8": _file(
        ord("X"),
        _block(8, [0, 100000], [1, 2], [(0, 0, 0), (32400, 0, 7), (3600, 1, 3)], "日本\0".encode() + b"\0"),
        footer=b"\n\n",
    ),
    "std_only": _file(ord("2"), _block(8, [0], [1], EST, EST_CHARS, isstd=b"\1\0"), footer=b"\n\n"),
    "ut_zero": _file(ord("2"), _block(8, [0], [1], EST, EST_CHARS, isut=b"\0\0"), footer=b"\n\n"),
}

# (fixture, the bytes): every error path
BAD = {
    "short": b"TZif2",
    "magic": b"TZjf" + _file(ord("2"))[4:],
    "h32_ut": _file(0, v1=_block(4, counts=(2, 0, 0, 0, 1, 4))),
    "h32_std": _file(0, v1=_block(4, counts=(0, 2, 0, 0, 1, 4))),
    "h32_zero_type": _file(0, v1=_block(4, counts=(0, 0, 0, 0, 0, 4))),
    "h32_zero_char": _file(0, v1=_block(4, counts=(0, 0, 0, 0, 1, 0))),
    "h64_short": _file(ord("2"))[: HEADER_LEN + 10 + 20],
    "h64_magic": _file(ord("2"))[:54] + b"X" + _file(ord("2"))[55:],
    "h64_ut": _file(ord("2"), _block(8, counts=(1, 1, 0, 0, 2, 4))),
    "h64_std": _file(ord("2"), _block(8, counts=(0, 3, 0, 0, 2, 4))),
    "h64_zero_type": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 0, 4))),
    "h64_zero_char": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 1, 0))),
    "split_v1": _file(ord("2"), v1=_block(4, counts=(0, 0, 0, 0, 1, 400))),
    "split_times": _file(0, v1=_block(4, counts=(0, 0, 0, 100, 1, 4))),
    "split_types": _file(ord("2"), _block(8, [0, 1], counts=(0, 0, 0, 2, 1, 4)))[:-11],
    "exceeds_types": _file(ord("2"), _block(8, [0, 1], [0, 1]), footer=b"\n\n"),
    "split_infos": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 9, 4))),
    "offset_high": _file(ord("2"), _block(8, types=[(93600, 0, 0)]), footer=b"\n\n"),
    "offset_low": _file(ord("2"), _block(8, types=[(0, 0, 0), (-93600, 0, 0)]), footer=b"\n\n"),
    "offset_min": _file(0, v1=_block(4, types=[(-(2**31), 0, 0)])),
    "split_chars": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 1, 40))),
    "utf8_ff": _file(ord("2"), _block(8, chars=b"U\xffC\0"), footer=b"\n\n"),
    "utf8_overlong": _file(ord("2"), _block(8, chars=b"\xc0\x80\0"), footer=b"\n\n"),
    "utf8_surrogate": _file(ord("2"), _block(8, chars=b"\xed\xa0\x80\0"), footer=b"\n\n"),
    "utf8_too_big": _file(ord("2"), _block(8, chars=b"\xf4\x90\x80\x80\0"), footer=b"\n\n"),
    "utf8_truncated": _file(ord("2"), _block(8, chars=b"A\xe3\x81"), footer=b"\n\n"),
    "utf8_bad_cont": _file(ord("2"), _block(8, chars=b"\xe3\x41\x81\0"), footer=b"\n\n"),
    "start_past": _file(ord("2"), _block(8, types=[(0, 0, 9)]), footer=b"\n\n"),
    "start_mid_char": _file(ord("2"), _block(8, types=[(0, 0, 1)], chars="é\0".encode()), footer=b"\n\n"),
    "no_nul": _file(ord("2"), _block(8, chars=b"UTC"), footer=b"\n\n"),
    "start_at_end": _file(ord("2"), _block(8, types=[(0, 0, 4)]), footer=b"\n\n"),
    "end_past_255": _file(ord("2"), _block(8, types=[(0, 0, 250)], chars=b"A" * 260 + b"\0"), footer=b"\n\n"),
    "split_leaps": _file(ord("2"), _block(8, counts=(0, 0, 3, 0, 1, 4))),
    "split_std": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS, counts=(0, 2, 0, 0, 2, 8)), footer=b""),
    "split_ut": _file(
        ord("2"), _block(8, types=EST, chars=EST_CHARS, isstd=b"\0\0", counts=(2, 2, 0, 0, 2, 8)), footer=b""
    ),
    "ut_non_zero": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS, isut=b"\0\1"), footer=b"\n\n"),
    "std_bad": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS, isstd=b"\0\2"), footer=b"\n\n"),
    "ut_wall": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS, isstd=b"\1\0", isut=b"\1\1"), footer=b"\n\n"),
    "ind_bad": _file(ord("2"), _block(8, types=EST, chars=EST_CHARS, isstd=b"\2\0", isut=b"\0\0"), footer=b"\n\n"),
    "footer_end": _file(ord("2"), footer=b""),
    "footer_mismatch": _file(ord("2"), footer=b"UTC0\n"),
    "footer_no_nl": _file(ord("2"), footer=b"\nUTC0"),
    "footer_long": _file(ord("2"), footer=b"\n" + b"A" * 1100 + b"\n"),
    "footer_posix": _file(ord("2"), footer=b"\nEST5EDT\n"),
    "footer_posix_abbrev": _file(ord("2"), footer=b"\nE5\n"),
    "inconsistent_offset": _file(ord("2"), _block(8, [0], [1], EST, EST_CHARS), footer=b"\nEDT5\n"),
    "inconsistent_dst": _file(ord("2"), _block(8, [0], [1], EST, EST_CHARS), footer=b"\nEDT4\n"),
    "inconsistent_designation": _file(ord("2"), _block(8, [0], [0], EST, EST_CHARS), footer=b"\nXST5\n"),
}
for _name, _data in list(GOOD.items()) + list(BAD.items()):
    fixture(_name, _data)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


for _name in ["new_york", "minimal_v1", "short", "magic"]:
    case("bytes_len", _name)
for _name, _i in [("new_york", 0), ("new_york", 4), ("new_york", 1743), ("vx_utf8", 120)]:
    case("bytes_byte", _name, _i)
_ny = tzif_of(REAL["new_york"])
for _a, _b in [(0, 4), (_ny["block"]["chars"], _ny["block"]["chars"] + 3), (10, 10)]:
    case("bytes_text", "new_york", _a, _b)
for _name in ["new_york", "utc", "short", "magic", "v1_new_york"]:
    case("tzif_is_possibly_tzif", _name)
for _name in list(REAL) + list(GOOD) + list(BAD):
    case("tzif_parse", _name)


def _ts(second, nanosecond=0):
    """A timestamp as jiff-core's `Timestamp::new(second, nanosecond)` makes it: a negative second's subsecond is
    negative (the value is the struct's, which the port takes as it is)."""
    if second < 0 < nanosecond:
        second, nanosecond = second + 1, nanosecond - 1_000_000_000
    return {"second": second, "nanosecond": nanosecond}


def _wall(second, offset):
    """The civil datetime of the Unix second `second` at the offset `offset` (seconds)."""
    y, mo, d, h, mi, s = time.gmtime(second + offset)[:6]
    return {
        "date": {"year": y, "month": mo, "day": d},
        "time": {"hour": h, "minute": mi, "second": s, "subsec_nanosecond": 0},
    }


def _shift(dt, seconds, nanos=0):
    out = _wall(calendar.timegm(_parts(dt)) + seconds, 0)
    out["time"]["subsec_nanosecond"] = nanos
    return out


def _parts(dt):
    return (dt["date"]["year"], dt["date"]["month"], dt["date"]["day"]) + tuple(
        dt["time"][f] for f in ["hour", "minute", "second"]
    )


TS_MIN = _ts(UNIX_EPOCH_SECONDS_MIN)
TS_MAX = _ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999)
WALL_MIN = {
    "date": {"year": -9999, "month": 1, "day": 1},
    "time": {"hour": 0, "minute": 0, "second": 0, "subsec_nanosecond": 0},
}
WALL_MAX = {
    "date": {"year": 9999, "month": 12, "day": 31},
    "time": {"hour": 23, "minute": 59, "second": 59, "subsec_nanosecond": 999_999_999},
}
_EVERY = [TS_MIN, TS_MAX, _ts(0), _ts(-1, -1)]


def _transitions(data, t):
    """[(second, offset, previous offset)] of the data's transitions (unclamped seconds)."""
    b, n = t["block"], t["header"]["timecnt"]
    fmt, size = (">i", 4) if b["time_size"] == 4 else (">q", 8)

    def offset(j):
        typ = 0 if j == 0 else data[b["types"] + j - 1]
        return pystruct.unpack(">i", data[b["infos"] + 6 * typ : b["infos"] + 6 * typ + 4])[0]

    times = [pystruct.unpack(fmt, data[b["times"] + size * i : b["times"] + size * (i + 1)])[0] for i in range(n)]
    return [(times[j - 1], offset(j), offset(j - 1)) for j in range(1, n + 1)]


def _cases_of(name, picks, extra_ts=(), extra_walls=()):
    """The query cases of the valid fixture `name`: the limits, the transitions `picks` (indices into its
    transitions) and around them, `extra_ts` timestamps, `extra_walls` datetimes."""
    data = FIXTURES[name]
    t = tzif_of(data)
    trans = _transitions(data, t)
    stamps, walls = list(_EVERY), [WALL_MIN, WALL_MAX]
    for i in picks:
        s, off, prev = trans[i]
        if not UNIX_EPOCH_SECONDS_MIN < s < UNIX_EPOCH_SECONDS_MAX:
            continue
        stamps += [_ts(s - 1, 999_999_999), _ts(s), _ts(s + 1)]
        lo, hi = _wall(s, min(off, prev)), _wall(s, max(off, prev))
        walls += [_shift(lo, -1, 999_999_999), lo, hi, _shift(hi, -1)] if off != prev else [lo]
    stamps += list(extra_ts)
    walls += list(extra_walls)
    for ts in stamps:
        case("tzif_to_offset_info", name, t, ts)
    for ts in stamps[:3]:
        case("tzif_to_offset", name, t, ts)
    for ts in stamps:
        case("tzif_previous_transition", name, t, ts)
        case("tzif_next_transition", name, t, ts)
    for dt in walls:
        case("tzif_to_ambiguous_offset", name, t, dt)


def _utc(y, mo, d, h=0, mi=0, s=0):
    return calendar.timegm((y, mo, d, h, mi, s))


def _w(y, mo, d, h=0, mi=0, s=0, ns=0):
    return {
        "date": {"year": y, "month": mo, "day": d},
        "time": {"hour": h, "minute": mi, "second": s, "subsec_nanosecond": ns},
    }


_cases_of(
    "new_york",
    [0, 1, 100, 173, 174],
    [_ts(_utc(2024, 3, 10, 7)), _ts(_utc(2024, 11, 3, 6) - 1), _ts(_utc(2024, 7, 1))],
    [_w(2024, 3, 10, 2, 30), _w(2024, 11, 3, 1, 30), _w(2024, 7, 1)],
)
_cases_of(
    "london",
    [0, 158],
    [_ts(_utc(2024, 3, 31, 1)), _ts(_utc(2024, 10, 27, 1) - 1)],
    [_w(2024, 3, 31, 1, 30), _w(2024, 10, 27, 1, 30)],
)
_cases_of("lord_howe", [1, 55], [_ts(_utc(2024, 10, 5, 15, 30))], [_w(2024, 10, 6, 2, 15), _w(2024, 4, 7, 1, 45)])
_cases_of("kolkata", [0, 6])
_cases_of("utc", [])
_cases_of("honolulu", [5, 6], [], [_w(1947, 6, 8, 2, 15)])
_cases_of("sao_paulo", [89, 90], [_ts(_utc(2024, 1, 1))], [_w(2019, 2, 16, 23, 30)])
_cases_of("v1_new_york", [0, 172], [_ts(_utc(2024, 1, 1))], [_w(2024, 11, 3, 1, 30)])
_cases_of("minimal_v2", [])
_cases_of("v2_dst_rule_only", [], [_ts(_utc(2024, 3, 10, 7))], [_w(2024, 3, 10, 2, 30), _w(2024, 11, 3, 1, 30)])
_cases_of("v3_clamped", [2], [_ts(_utc(2024, 7, 1))])
_cases_of("v4_unsorted", [0, 1, 2, 3, 4], [_ts(250), _ts(1750), _ts(2500)])
_cases_of("vx_utf8", [0, 1])

# --- the oracle (oracle.py) ---

CORE_TS = "jiff_core::Timestamp::new({a2[second]}, {a2[nanosecond]}).unwrap()"
CORE_DT = (
    "jiff_core::civil::DateTime::new({a2[date][year]}, {a2[date][month]}, {a2[date][day]}, {a2[time][hour]}, "
    "{a2[time][minute]}, {a2[time][second]}, {a2[time][subsec_nanosecond]}).unwrap()"
)
TZQ = "tzq({B0}, {Z1})"

ORACLE = {
    "bytes_len": "{B0}.len() as i64",
    "bytes_byte": "{B0}[{a1}] as i32",
    "bytes_text": "std::str::from_utf8(&{B0}[{a1}..{a2}]).unwrap()",
    "tzif_is_possibly_tzif": "jiff_core::tz::tzif::is_possibly_tzif({B0})",
    "tzif_parse": "tzif_parsed({B0})",
    "tzif_to_offset": TZQ + ".to_offset(" + CORE_TS + ")",
    "tzif_to_offset_info": TZQ + ".to_offset_info(" + CORE_TS + ")",
    "tzif_to_ambiguous_offset": TZQ + ".to_ambiguous_timestamp(" + CORE_DT + ").offset()",
    "tzif_previous_transition": TZQ + ".previous_transition(" + CORE_TS + ")",
    "tzif_next_transition": TZQ + ".next_transition(" + CORE_TS + ")",
}


def _rust_json(value):
    import json

    from .oracle import rust_str

    return rust_str(json.dumps(value, separators=(",", ":"), ensure_ascii=False))


ORACLE_ARGS = {
    BYTES: ("B", lambda name: "FX_" + name.upper()),
    TZIF: ("Z", _rust_json),
}

ORACLE_ENUM_ARGS = {}


def _fixtures_rs():
    return "".join(
        "static FX_{}: &[u8] = &[{}];\n".format(name.upper(), ", ".join(str(b) for b in data))
        for name, data in FIXTURES.items()
    )


# the fixtures; `tzif_summary` (the JSON of a `tzif` from the data jiff-core parsed: the header used and the
# sections' offsets, RFC 9636's layout, and jiff-core's POSIX time zone); `tzif_parsed` (jiff-core's parse, its
# value the summary); `tzq` (jiff-core's parse of the data, checked to agree with a case's `tzif` argument)
ORACLE_OUT = _fixtures_rs() + r"""
struct TzifOut(String);

impl Out for TzifOut {
    fn out(&self) -> String {
        self.0.clone()
    }
}

fn tzif_summary(data: &[u8], tz: &jiff_core::tz::tzif::TimeZone) -> String {
    let be = |o: usize| u32::from_be_bytes(data[o..o + 4].try_into().unwrap()) as usize;
    let header = |o: usize| (data[o + 4], [be(o + 20), be(o + 24), be(o + 28), be(o + 32), be(o + 36), be(o + 40)]);
    let block = |c: [usize; 6], at: usize, size: usize| {
        let types = at + c[3] * size;
        let infos = types + c[3];
        let chars = infos + 6 * c[4];
        let leaps = chars + c[5];
        let isstd = leaps + c[2] * (size + 4);
        let isut = isstd + c[1];
        [size, at, types, infos, chars, leaps, isstd, isut, isut + c[0]]
    };
    let (v1, c1) = header(0);
    let (version, c, b) = if v1 == 0 {
        (0, c1, block(c1, 44, 4))
    } else {
        let at = block(c1, 44, 4)[8];
        let (v, c) = header(at);
        (v, c, block(c, at + 44, 8))
    };
    assert_eq!(version, tz.version);
    let end = if v1 == 0 {
        b[8]
    } else {
        b[8] + 1 + data[b[8] + 1..].iter().position(|&x| x == b'\n').unwrap() + 1
    };
    format!(
        "{{\"header\":{{\"version\":{},\"isutcnt\":{},\"isstdcnt\":{},\"leapcnt\":{},\"timecnt\":{},\"typecnt\":{},\
         \"charcnt\":{}}},\"block\":{{\"time_size\":{},\"times\":{},\"types\":{},\"infos\":{},\"chars\":{},\
         \"leaps\":{},\"isstd\":{},\"isut\":{},\"end\":{}}},\"posix_tz\":{},\"end\":{}}}",
        version, c[0], c[1], c[2], c[3], c[4], c[5], b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7], b[8],
        tz.posix_tz.out(), end
    )
}

fn tzif_parsed(data: &[u8]) -> Result<TzifOut, jiff_core::tz::tzif::ParseError> {
    let tz = jiff_core::tz::tzif::TimeZone::parse(data)?;
    Ok(TzifOut(tzif_summary(data, &tz)))
}

fn tzq(data: &[u8], summary: &str) -> jiff_core::tz::tzif::TimeZone {
    let tz = jiff_core::tz::tzif::TimeZone::parse(data).unwrap();
    assert_eq!(tzif_summary(data, &tz), summary);
    tz
}
"""

# --- the oracle's error mapping (oracle.error_of): jiff-core's `Display` of a TZif `ParseError` ---

_SPLIT = {
    "v1 TZif": "v1",
    "leap seconds": "leap_seconds",
    "local time types": "local_time_types",
    "standard/wall indicators": "standard_wall_indicators",
    "time zone designations": "time_zone_designations",
    "transition times": "transition_times",
    "transition types": "transition_types",
    "UT/local indicators": "ut_local_indicators",
}
_HEADER = {
    "magic bytes mismatch": "mismatch_magic",
    "expected number of standard/wall indicators to be zero or equal to the number of local time types": (
        "mismatch_std_type"
    ),
    "expected number of UT/local indicators to be zero or equal to the number of local time types": "mismatch_ut_type",
    "too short": "too_short",
    "expected number of time zone abbreviations to be at least 1": "zero_char",
    "expected number of local time types to be at least 1": "zero_type",
}
_DESIGNATOR = {
    "found invalid end of time zone designator for local time type": "invalid_end",
    "found invalid start of time zone designator for local time type": "invalid_start",
    "found invalid UTF-8 in time zone designators": "invalid_utf8",
    "could not find NUL terminator for time zone designator": "missing_nul",
}
_INDICATOR = {
    "found invalid std/wall or UT/local value for local time type, each must be 0 or 1": "invalid_combination",
    "found invalid std/wall indicator, expected it to be 0 or 1": "invalid_std_wall_indicator",
    "found invalid UT-wall combination for local time type, only local-wall, local-standard and UT-standard are "
    "allowed": "invalid_ut_wall_combination",
    "found non-zero UT/local indicator, but all such indicators should be zero": "ut_local_non_zero",
}
_FOOTER = {
    "expected to find `\\n` at the beginning of the TZif file footer, but found something else instead": "mismatch_end",
    "expected to find `\\n` terminating the TZif file footer, but no line terminator could be found": (
        "terminator_not_found"
    ),
    "expected to find `\\n` at the beginning of the TZif file footer, but found unexpected end of data": (
        "unexpected_end"
    ),
}
_INCONSISTENT = {
    "expected last transition in TZif file to have a time zone abbreviation matching the abbreviation derived from "
    "the POSIX time zone transition rule": "designation",
    "expected last transition in TZif file to have a DST status matching the status derived from the POSIX time zone "
    "transition rule": "dst",
    "expected last transition in TZif file to have DST offset matching the offset derived from the POSIX time zone "
    "transition rule": "offset",
}
_TRANSITION_TYPE = {
    "found time zone transition type index that exceeds the number of local time types": "exceeds_local_time_types"
}
_POSIX_PREFIX = "invalid TZif footer: invalid POSIX time zone transition rule"


def _split(text):
    """The split error's variant of `expected bytes for '<what> data block', but did not find enough bytes`."""
    prefix, suffix = "expected bytes for '", "data block', but did not find enough bytes"
    if text.startswith(prefix) and text.endswith(suffix):
        return _SPLIT[text[len(prefix) : -len(suffix)]]
    return None


def _nested(text, fixed):
    """`{variant}` of a nested error with a split variant (`{"split": kind}`) or a fixed text."""
    if text in fixed:
        return fixed[text]
    kind = _split(text)
    assert kind is not None, text
    return {"split": kind}


def oracle_error(text):
    """The `[variant, payload]` of a TZif parse error's text, or None for another error's (a footer's POSIX parse
    error is the POSIX error itself: posix.py's mapping)."""
    from . import posix

    if text.startswith(_POSIX_PREFIX):
        found = posix.oracle_error(text[len(_POSIX_PREFIX) :])
        assert found is not None, text
        return found
    for prefix, variant in [
        ("invalid 32-bit TZif header: ", "tzif_header32"),
        ("invalid 64-bit TZif header: ", "tzif_header64"),
    ]:
        if text.startswith(prefix):
            return [variant, _HEADER[text[len(prefix) :]]]
    tops = [
        ("invalid TZif footer: ", "tzif_footer", _FOOTER),
        (
            "found inconsistency with POSIX time zone transition rule in TZif file footer: ",
            "tzif_inconsistent_posix_time_zone",
            _INCONSISTENT,
        ),
        ("failed to parse indicators: ", "tzif_indicator", _INDICATOR),
        ("failed to parse time zone designators: ", "tzif_time_zone_designator", _DESIGNATOR),
        (
            "failed to parse time zone transition types: ",
            "tzif_transition_type",
            _TRANSITION_TYPE,
        ),
    ]
    for prefix, variant, fixed in tops:
        if text.startswith(prefix):
            return [variant, _nested(text[len(prefix) :], fixed)]
    prefix = "failed to parse local time types: found local time type with out-of-bounds time zone offset: "
    if text.startswith(prefix):
        return ["tzif_local_time_type", int(text[len(prefix) :].split(",")[0])]
    kind = _split(text)
    if kind is not None:
        return ["tzif_split_at", kind]
    return None
