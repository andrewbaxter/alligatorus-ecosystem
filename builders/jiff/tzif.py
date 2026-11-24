"""TZif data (jiff-core src/tz/tzif: the parser and its queries, as jiff's `TimeZone::tzif` uses them).

The data is binary (the kit type `bytes`, spec.KIT_TYPES: `bytes_length`, `bytes_byte`, `bytes_text`) and is never
copied: `tzif_parse` validates it all as jiff-core's parser does and yields `tzif`, the header of the data block used
(the v1 block of a v1 file, else the v2+ block), the offsets of the block's sections, the footer's POSIX time zone
(posix.py) and the length the data takes; the queries (`tzif_to_offset`, `tzif_to_offset_info`,
`tzif_to_ambiguous_offset`, `tzif_previous_transition`, `tzif_next_transition`) take the data with it and read the
transitions, local time types and designations from the data, by Rust's binary search over the transition times
(`tzif_search_second`) and over the transitions' civil starts (`tzif_search_civil`): the same algorithm as Rust's
`binary_search`, so even unsorted or duplicated transitions give jiff's results. jiff-core's precomputed sequences are
derived per index: transition 0 is its dummy (`Timestamp::MIN`, local time type 0), transition `index > 0` the data's
`index - 1`th, its time clamped to the timestamps (`tzif_transition_second`), its civil start and end and kind from its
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
import struct as python_struct

from . import tzif_data
from .civil import DATE, DATETIME, TIME
from .offset import OFFSET
from .posix import AMBIGUOUS, AMBIGUOUS_PAIR, DST_KIND, OPTION_TRANSITION, OFFSET_INFO, TRANSITION, TZ, tz_of
from .spec import (
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    FIXTURES,
    Case,
    enum,
    error,
    fixture,
    function,
    kit_function,
    option,
    struct,
)
from .spec import case_timestamp, case_utc, case_wall, case_wall_of
from .text import TEXT
from .timestamp import TIMESTAMP

BYTES = "bytes"

kit_function("bytes_length", [("bytes", BYTES)], "i64")
kit_function("bytes_byte", [("bytes", BYTES), ("index", "i64")], "i32")
kit_function("bytes_text", [("bytes", BYTES), ("start", "i64"), ("end", "i64")], TEXT)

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
OPTION_TZ = option(TZ)
FOOTER = struct("tzif_footer", ("posix_tz", OPTION_TZ), ("end", "i64"))
# the parsed data: the block used, the footer's POSIX time zone and the length the data takes
TZIF = struct("tzif", ("header", HEADER), ("block", BLOCK), ("posix_tz", OPTION_TZ), ("end", "i64"))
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

HEADER_LENGTH = 44
# jiff-core's footer scan limit
FOOTER_SCAN = 1024


def _byte(context, at):
    """The byte of the parameter `data` at `at` (an i64 within the data), as an i64."""
    return context.wrap(context.call("bytes_byte", context.parameter("data"), at), "i64")


def _length(context):
    return context.call("bytes_length", context.parameter("data"))


def _tzif(context, *fields):
    """A field of the parameter `tzif`."""
    return context.get(context.parameter("tzif"), *fields)


def _for(context, label, index, end, *statements):
    """`for <index> in 0..end()`: the i64 local `index` (bound here) counting up to `end()` (a thunk)."""
    return context.sequence(
        context.let(index, context.constant_i64(0)),
        context.loop(
            label,
            context.if_(context.greater_or_equal(context.use(index), end()), context.break_(label)),
            *statements,
            context.set(context.use(index), context.add(context.use(index), context.constant_i64(1))),
        ),
    )


# --- reading the data ---


@function("tzif_u32", [("data", BYTES), ("at", "i64")], "i64", calls=["bytes_byte"])
def tzif_u32(context):
    """The big-endian u32 at `at`."""
    out = _byte(context, context.parameter("at"))
    for offset in range(1, 4):
        out = context.add(
            context.multiply(out, context.constant_i64(256)),
            _byte(context, context.add(context.parameter("at"), context.constant_i64(offset))),
        )
    return context.return_(out)


@function("tzif_i32", [("data", BYTES), ("at", "i64")], "i64", calls=["tzif_u32"])
def tzif_i32(context):
    """The big-endian i32 at `at`, as an i64."""
    return context.sequence(
        context.let("unsigned", context.call("tzif_u32", context.parameter("data"), context.parameter("at"))),
        context.return_(
            context.if_(
                context.greater_or_equal(context.use("unsigned"), context.constant_i64(2**31)),
                context.subtract(context.use("unsigned"), context.constant_i64(2**32)),
                context.use("unsigned"),
            )
        ),
    )


@function("tzif_i64", [("data", BYTES), ("at", "i64")], "i64", calls=["tzif_i32", "tzif_u32"])
def tzif_i64(context):
    """The big-endian i64 at `at`: its high half (signed) times 2^32 plus its low half, which never overflows."""
    return context.return_(
        context.add(
            context.multiply(
                context.call("tzif_i32", context.parameter("data"), context.parameter("at")),
                context.constant_i64(2**32),
            ),
            context.call(
                "tzif_u32", context.parameter("data"), context.add(context.parameter("at"), context.constant_i64(4))
            ),
        )
    )


@function(
    "tzif_transition_second",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64")],
    "i64",
    calls=["tzif_i32", "tzif_i64"],
)
def tzif_transition_second(context):
    """The Unix second of transition `index` (0 is jiff-core's dummy, `Timestamp::MIN`), clamped to the timestamps."""
    at = context.add(
        _tzif(context, "block", "times"),
        context.multiply(
            context.subtract(context.parameter("index"), context.constant_i64(1)), _tzif(context, "block", "time_size")
        ),
    )
    return context.sequence(
        context.if_(
            context.equal(context.parameter("index"), context.constant_i64(0)),
            context.return_(context.constant_i64(UNIX_EPOCH_SECONDS_MIN)),
        ),
        context.let("at", at),
        context.let(
            "second",
            context.if_(
                context.equal(_tzif(context, "block", "time_size"), context.constant_i64(4)),
                context.call("tzif_i32", context.parameter("data"), context.use("at")),
                context.call("tzif_i64", context.parameter("data"), context.use("at")),
            ),
        ),
        context.if_(
            context.less(context.use("second"), context.constant_i64(UNIX_EPOCH_SECONDS_MIN)),
            context.return_(context.constant_i64(UNIX_EPOCH_SECONDS_MIN)),
        ),
        context.if_(
            context.greater(context.use("second"), context.constant_i64(UNIX_EPOCH_SECONDS_MAX)),
            context.return_(context.constant_i64(UNIX_EPOCH_SECONDS_MAX)),
        ),
        context.return_(context.use("second")),
    )


@function("tzif_transition_type", [("data", BYTES), ("tzif", TZIF), ("index", "i64")], "i64", calls=["bytes_byte"])
def tzif_transition_type(context):
    """The local time type of transition `index` (the dummy's is 0)."""
    return context.sequence(
        context.if_(
            context.equal(context.parameter("index"), context.constant_i64(0)), context.return_(context.constant_i64(0))
        ),
        context.return_(
            _byte(
                context,
                context.subtract(
                    context.add(_tzif(context, "block", "types"), context.parameter("index")), context.constant_i64(1)
                ),
            )
        ),
    )


@function(
    "tzif_type_offset",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64")],
    OFFSET,
    calls=["tzif_transition_type", "tzif_i32"],
)
def tzif_type_offset(context):
    """The offset of transition `index`'s local time type."""
    return context.sequence(
        context.let(
            "type_index",
            context.call(
                "tzif_transition_type", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
            ),
        ),
        context.let(
            "at",
            context.add(
                _tzif(context, "block", "infos"), context.multiply(context.use("type_index"), context.constant_i64(6))
            ),
        ),
        context.return_(
            context.new(
                OFFSET,
                seconds=context.wrap(context.call("tzif_i32", context.parameter("data"), context.use("at")), "i32"),
            )
        ),
    )


@function(
    "tzif_type_info",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64")],
    OFFSET_INFO,
    calls=["tzif_transition_type", "tzif_type_offset", "bytes_byte", "bytes_text"],
)
def tzif_type_info(context):
    """The offset, abbreviation and DST of transition `index`'s local time type (its designation runs from its start in
    the designations to the NUL the parser found)."""

    def chars():
        return _tzif(context, "block", "chars")

    return context.sequence(
        context.let(
            "type_index",
            context.call(
                "tzif_transition_type", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
            ),
        ),
        context.let(
            "at",
            context.add(
                _tzif(context, "block", "infos"), context.multiply(context.use("type_index"), context.constant_i64(6))
            ),
        ),
        context.let(
            "start", context.add(chars(), _byte(context, context.add(context.use("at"), context.constant_i64(5))))
        ),
        context.let("end", context.use("start")),
        context.loop(
            "nul",
            context.if_(
                context.equal(_byte(context, context.use("end")), context.constant_i64(0)), context.break_("nul")
            ),
            context.set(context.use("end"), context.add(context.use("end"), context.constant_i64(1))),
        ),
        context.let(
            "dst",
            context.if_(
                context.equal(
                    _byte(context, context.add(context.use("at"), context.constant_i64(4))), context.constant_i64(1)
                ),
                context.enum(DST_KIND, "yes"),
                context.enum(DST_KIND, "no"),
            ),
        ),
        context.return_(
            context.new(
                OFFSET_INFO,
                offset=context.call(
                    "tzif_type_offset", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
                ),
                abbreviation=context.call(
                    "bytes_text", context.parameter("data"), context.use("start"), context.use("end")
                ),
                dst=context.use("dst"),
            )
        ),
    )


@function(
    "tzif_transition",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64")],
    TRANSITION,
    calls=["tzif_type_info", "tzif_transition_second"],
)
def tzif_transition(context):
    """Transition `index` as a `time_zone_transition`."""

    def info(field):
        return context.get(context.use("info"), field)

    return context.sequence(
        context.let(
            "info",
            context.call(
                "tzif_type_info", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
            ),
        ),
        context.let(
            "second",
            context.call(
                "tzif_transition_second",
                context.parameter("data"),
                context.parameter("tzif"),
                context.parameter("index"),
            ),
        ),
        context.return_(
            context.new(
                TRANSITION,
                timestamp=context.new(TIMESTAMP, second=context.use("second"), nanosecond=context.constant_i32(0)),
                offset=info("offset"),
                abbreviation=info("abbreviation"),
                dst=info("dst"),
            )
        ),
    )


def _datetime_min(context):
    """`DateTime::MIN`: -9999-01-01T00:00:00."""
    return context.new(
        DATETIME,
        date=context.new(
            DATE, year=context.constant(-9999, "i16"), month=context.constant(1, "i8"), day=context.constant(1, "i8")
        ),
        time=context.new(
            TIME,
            hour=context.constant(0, "i8"),
            minute=context.constant(0, "i8"),
            second=context.constant(0, "i8"),
            subsec_nanosecond=context.constant_i32(0),
        ),
    )


@function("tzif_datetime_second", [("dt", DATETIME)], DATETIME)
def tzif_datetime_second(context):
    """`dt` without its subsecond (jiff-core's TZif `DateTime::new`: the transitions' civil datetimes are seconds)."""

    def time_field(field):
        return context.get(context.parameter("dt"), "time", field)

    def date_field(field):
        return context.get(context.parameter("dt"), "date", field)

    return context.return_(
        context.new(
            DATETIME,
            date=context.new(DATE, year=date_field("year"), month=date_field("month"), day=date_field("day")),
            time=context.new(
                TIME,
                hour=time_field("hour"),
                minute=time_field("minute"),
                second=time_field("second"),
                subsec_nanosecond=context.constant_i32(0),
            ),
        )
    )


@function("tzif_datetime_compare", [("left", DATETIME), ("right", DATETIME)], "i8", calls=["posix_datetime_less"])
def tzif_datetime_compare(context):
    """The order of `left` and `right` (-1, 0, 1)."""
    return context.sequence(
        context.if_(
            context.call("posix_datetime_less", context.parameter("left"), context.parameter("right")),
            context.return_(context.constant(-1, "i8")),
        ),
        context.if_(
            context.call("posix_datetime_less", context.parameter("right"), context.parameter("left")),
            context.return_(context.constant(1, "i8")),
        ),
        context.return_(context.constant(0, "i8")),
    )


@function(
    "tzif_civil",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64")],
    CIVIL,
    calls=["tzif_transition_second", "tzif_type_offset", "timestamp_to_datetime"],
)
def tzif_civil(context):
    """Transition `index`'s civil start and end (`add_civil_datetimes_to_transitions`): the dummy's are `DateTime::MIN`;
    an offset ahead of the previous one makes a gap, one behind it a fold, from the wall clock time of the earlier
    offset to that of the later."""

    def offset_seconds(name):
        return context.get(context.use(name), "seconds")

    def at(offset):
        return context.call("timestamp_to_datetime", context.use("ts"), context.use(offset))

    def civil(kind, start, end):
        return context.return_(context.new(CIVIL, kind=context.enum(KIND, kind), start=start, end=end))

    return context.sequence(
        context.if_(
            context.equal(context.parameter("index"), context.constant_i64(0)),
            civil("unambiguous", _datetime_min(context), _datetime_min(context)),
        ),
        context.let(
            "ts",
            context.new(
                TIMESTAMP,
                second=context.call(
                    "tzif_transition_second",
                    context.parameter("data"),
                    context.parameter("tzif"),
                    context.parameter("index"),
                ),
                nanosecond=context.constant_i32(0),
            ),
        ),
        context.let(
            "offset",
            context.call(
                "tzif_type_offset", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
            ),
        ),
        context.let(
            "previous",
            context.call(
                "tzif_type_offset",
                context.parameter("data"),
                context.parameter("tzif"),
                context.subtract(context.parameter("index"), context.constant_i64(1)),
            ),
        ),
        context.if_(
            context.equal(offset_seconds("previous"), offset_seconds("offset")),
            civil("unambiguous", at("previous"), at("previous")),
        ),
        context.if_(
            context.less(offset_seconds("previous"), offset_seconds("offset")),
            civil("gap", at("previous"), at("offset")),
        ),
        civil("fold", at("offset"), at("previous")),
    )


@function(
    "tzif_civil_start_compare",
    [("data", BYTES), ("tzif", TZIF), ("index", "i64"), ("dt", DATETIME)],
    "i8",
    calls=["tzif_civil", "tzif_datetime_compare"],
)
def tzif_civil_start_compare(context):
    """The order of transition `index`'s civil start and `dt`."""
    return context.sequence(
        context.let(
            "civil",
            context.call(
                "tzif_civil", context.parameter("data"), context.parameter("tzif"), context.parameter("index")
            ),
        ),
        context.return_(
            context.call("tzif_datetime_compare", context.get(context.use("civil"), "start"), context.parameter("dt"))
        ),
    )


def _search(context, compare):
    """Rust's `binary_search_by` over the transitions (`timecnt + 1`, the dummy first) with `compare(index)` (an i8 or
    i64 expression: the element's order against the target), as it is written in Rust 1.99's core."""
    return context.sequence(
        context.let("size", context.add(_tzif(context, "header", "timecnt"), context.constant_i64(1))),
        context.let("base", context.constant_i64(0)),
        context.loop(
            "search",
            context.if_(context.less_or_equal(context.use("size"), context.constant_i64(1)), context.break_("search")),
            context.let("half", context.divide(context.use("size"), context.constant_i64(2))),
            context.let("mid", context.add(context.use("base"), context.use("half"))),
            context.if_(
                context.less_or_equal(compare(context.use("mid")), context.use("zero")),
                context.set(context.use("base"), context.use("mid")),
            ),
            context.set(context.use("size"), context.subtract(context.use("size"), context.use("half"))),
        ),
        context.let("order", compare(context.use("base"))),
        context.if_(
            context.equal(context.use("order"), context.use("zero")),
            context.return_(context.new(SEARCH, found=context.constant(True, "bool"), index=context.use("base"))),
        ),
        context.return_(
            context.new(
                SEARCH,
                found=context.constant(False, "bool"),
                index=context.if_(
                    context.less(context.use("order"), context.use("zero")),
                    context.add(context.use("base"), context.constant_i64(1)),
                    context.use("base"),
                ),
            )
        ),
    )


@function(
    "tzif_search_second",
    [("data", BYTES), ("tzif", TZIF), ("second", "i64")],
    SEARCH,
    calls=["tzif_transition_second"],
)
def tzif_search_second(context):
    """`timestamps.binary_search(&second)` (the element's order is its difference with `second`, which can't
    overflow: both are timestamps' seconds)."""
    return context.sequence(
        context.let("zero", context.constant_i64(0)),
        _search(
            context,
            lambda index: context.subtract(
                context.call("tzif_transition_second", context.parameter("data"), context.parameter("tzif"), index),
                context.parameter("second"),
            ),
        ),
    )


@function(
    "tzif_search_civil",
    [("data", BYTES), ("tzif", TZIF), ("dt", DATETIME)],
    SEARCH,
    calls=["tzif_civil_start_compare"],
)
def tzif_search_civil(context):
    """`civil_starts.binary_search(&dt)` (`dt` to the second, `tzif_datetime_second`)."""
    return context.sequence(
        context.let("zero", context.constant(0, "i8")),
        _search(
            context,
            lambda index: context.call(
                "tzif_civil_start_compare",
                context.parameter("data"),
                context.parameter("tzif"),
                index,
                context.parameter("dt"),
            ),
        ),
    )


@function(
    "tzif_local_index",
    [("data", BYTES), ("tzif", TZIF), ("timestamp", TIMESTAMP)],
    "i64",
    calls=["tzif_transition_second", "tzif_search_second"],
)
def tzif_local_index(context):
    """The transition in effect at the timestamp (`to_local_time_type`'s index): the last one after the last
    transition, else the one found or the one before the insertion point. At the last, the POSIX time zone answers
    when there is one."""

    def transition_count():
        return _tzif(context, "header", "timecnt")

    def second():
        return context.get(context.parameter("timestamp"), "second")

    return context.sequence(
        context.if_(
            context.greater(
                second(),
                context.call(
                    "tzif_transition_second", context.parameter("data"), context.parameter("tzif"), transition_count()
                ),
            ),
            context.return_(transition_count()),
        ),
        context.let(
            "search", context.call("tzif_search_second", context.parameter("data"), context.parameter("tzif"), second())
        ),
        context.return_(
            context.if_(
                context.get(context.use("search"), "found"),
                context.get(context.use("search"), "index"),
                context.subtract(context.get(context.use("search"), "index"), context.constant_i64(1)),
            )
        ),
    )


def _posix_at_last(context, index, answer):
    """The statement returning `answer(posix)` (the POSIX time zone bound as `posix`) when the transition `index()`
    is the last and the data has a POSIX time zone."""
    return context.if_(
        context.equal(index(), _tzif(context, "header", "timecnt")),
        context.match(
            _tzif(context, "posix_tz"),
            [("some", context.return_(answer(context.use("posix")))), ("none", context.sequence())],
            bind="posix",
        ),
    )


def _local_function(name, return_type, posix_function, local_function):
    """jiff-core's `to_offset` (`to_offset_info`): the local time type in effect at the timestamp, or the POSIX time
    zone's answer at or after the last transition."""

    @function(
        name,
        [("data", BYTES), ("tzif", TZIF), ("timestamp", TIMESTAMP)],
        return_type,
        calls=["tzif_local_index", posix_function, local_function],
    )
    def gen(context):
        return context.sequence(
            context.let(
                "index",
                context.call(
                    "tzif_local_index",
                    context.parameter("data"),
                    context.parameter("tzif"),
                    context.parameter("timestamp"),
                ),
            ),
            _posix_at_last(
                context,
                lambda: context.use("index"),
                lambda posix: context.call(posix_function, posix, context.parameter("timestamp")),
            ),
            context.return_(
                context.call(local_function, context.parameter("data"), context.parameter("tzif"), context.use("index"))
            ),
        )


_local_function("tzif_to_offset", OFFSET, "posix_tz_to_offset", "tzif_type_offset")
_local_function("tzif_to_offset_info", OFFSET_INFO, "posix_tz_to_offset_info", "tzif_type_info")


@function(
    "tzif_to_ambiguous_offset",
    [("data", BYTES), ("tzif", TZIF), ("datetime", DATETIME)],
    AMBIGUOUS,
    calls=[
        "tzif_datetime_second",
        "tzif_search_civil",
        "tzif_civil",
        "tzif_type_offset",
        "posix_datetime_less",
        "posix_tz_to_ambiguous_offset",
    ],
)
def tzif_to_ambiguous_offset(context):
    """jiff-core's `to_ambiguous_timestamp(..).offset()`: the transition whose civil start is the last at or before
    the datetime; within its gap or fold the datetime is ambiguous, else the POSIX time zone answers at the last
    transition, else its offset is the one."""

    def datetime():
        return context.parameter("datetime")

    def this():
        return context.use("index")

    def ambiguous(kind):
        before = context.call(
            "tzif_type_offset",
            context.parameter("data"),
            context.parameter("tzif"),
            context.subtract(this(), context.constant_i64(1)),
        )
        pair = context.new(AMBIGUOUS_PAIR, before=before, after=context.use("offset"))
        return context.if_(
            context.call(
                "posix_datetime_less", context.use("datetime_second"), context.get(context.use("civil"), "end")
            ),
            context.return_(context.enum(AMBIGUOUS, kind, pair)),
        )

    return context.sequence(
        context.let("datetime_second", context.call("tzif_datetime_second", datetime())),
        context.let(
            "search",
            context.call(
                "tzif_search_civil",
                context.parameter("data"),
                context.parameter("tzif"),
                context.use("datetime_second"),
            ),
        ),
        context.let(
            "index",
            context.if_(
                context.get(context.use("search"), "found"),
                context.get(context.use("search"), "index"),
                context.subtract(context.get(context.use("search"), "index"), context.constant_i64(1)),
            ),
        ),
        context.let("civil", context.call("tzif_civil", context.parameter("data"), context.parameter("tzif"), this())),
        context.let(
            "offset", context.call("tzif_type_offset", context.parameter("data"), context.parameter("tzif"), this())
        ),
        context.match(
            context.get(context.use("civil"), "kind"),
            [("unambiguous", context.sequence()), ("gap", ambiguous("gap")), ("fold", ambiguous("fold"))],
        ),
        _posix_at_last(context, this, lambda posix: context.call("posix_tz_to_ambiguous_offset", posix, datetime())),
        context.return_(context.enum(AMBIGUOUS, "unambiguous", context.use("offset"))),
    )


@function(
    "tzif_previous_transition",
    [("data", BYTES), ("tzif", TZIF), ("timestamp", TIMESTAMP)],
    OPTION_TRANSITION,
    calls=["tzif_search_second", "tzif_transition", "posix_tz_previous_transition"],
)
def tzif_previous_transition(context):
    """jiff-core's `previous_transition`: the transition before the timestamp (a subsecond timestamp searched from
    the second after it, saturating); none for the dummy; at the last, the POSIX time zone's when it has one."""

    def timestamp_field(field):
        return context.get(context.parameter("timestamp"), field)

    posix_previous = context.match(
        context.call("posix_tz_previous_transition", context.use("posix"), context.parameter("timestamp")),
        [
            ("some", context.return_(context.some(OPTION_TRANSITION, context.use("transition")))),
            ("none", context.sequence()),
        ],
        bind="transition",
    )
    return context.sequence(
        context.let("second", timestamp_field("second")),
        context.if_(
            context.not_equal(timestamp_field("nanosecond"), context.constant_i32(0)),
            context.if_(
                context.greater_or_equal(context.use("second"), context.constant_i64(UNIX_EPOCH_SECONDS_MAX)),
                context.set(context.use("second"), context.constant_i64(UNIX_EPOCH_SECONDS_MAX)),
                context.set(context.use("second"), context.add(context.use("second"), context.constant_i64(1))),
            ),
        ),
        context.let(
            "search",
            context.call(
                "tzif_search_second", context.parameter("data"), context.parameter("tzif"), context.use("second")
            ),
        ),
        context.let("index", context.subtract(context.get(context.use("search"), "index"), context.constant_i64(1))),
        context.if_(
            context.less_or_equal(context.use("index"), context.constant_i64(0)),
            context.return_(context.none(OPTION_TRANSITION)),
        ),
        context.if_(
            context.equal(context.use("index"), _tzif(context, "header", "timecnt")),
            context.match(
                _tzif(context, "posix_tz"), [("some", posix_previous), ("none", context.sequence())], bind="posix"
            ),
        ),
        context.return_(
            context.some(
                OPTION_TRANSITION,
                context.call(
                    "tzif_transition", context.parameter("data"), context.parameter("tzif"), context.use("index")
                ),
            )
        ),
    )


@function(
    "tzif_next_transition",
    [("data", BYTES), ("tzif", TZIF), ("timestamp", TIMESTAMP)],
    OPTION_TRANSITION,
    calls=["tzif_search_second", "tzif_transition", "posix_tz_next_transition"],
)
def tzif_next_transition(context):
    """jiff-core's `next_transition`: the transition after the timestamp; past the last, the POSIX time zone's when
    it has one (none when it has none), else the last."""

    def transition_count():
        return _tzif(context, "header", "timecnt")

    return context.sequence(
        context.let(
            "search",
            context.call(
                "tzif_search_second",
                context.parameter("data"),
                context.parameter("tzif"),
                context.get(context.parameter("timestamp"), "second"),
            ),
        ),
        context.let(
            "index",
            context.if_(
                context.get(context.use("search"), "found"),
                context.add(context.get(context.use("search"), "index"), context.constant_i64(1)),
                context.get(context.use("search"), "index"),
            ),
        ),
        context.if_(
            context.equal(context.use("index"), context.constant_i64(0)),
            context.return_(context.none(OPTION_TRANSITION)),
        ),
        context.if_(
            context.greater(context.use("index"), transition_count()),
            context.match(
                _tzif(context, "posix_tz"),
                [
                    (
                        "some",
                        context.return_(
                            context.call(
                                "posix_tz_next_transition", context.use("posix"), context.parameter("timestamp")
                            )
                        ),
                    ),
                    ("none", context.set(context.use("index"), transition_count())),
                ],
                bind="posix",
            ),
        ),
        context.return_(
            context.some(
                OPTION_TRANSITION,
                context.call(
                    "tzif_transition", context.parameter("data"), context.parameter("tzif"), context.use("index")
                ),
            )
        ),
    )


# --- parsing ---


@function("tzif_is_possibly_tzif", [("data", BYTES)], "bool", calls=["bytes_length", "bytes_byte"])
def tzif_is_possibly_tzif(context):
    """jiff-core's `is_possibly_tzif`: the data starts with `TZif`."""
    statements = [
        context.if_(
            context.less(_length(context), context.constant_i64(4)), context.return_(context.constant(False, "bool"))
        )
    ]
    for i, character in enumerate("TZif"):
        statements.append(
            context.if_(
                context.not_equal(_byte(context, context.constant_i64(i)), context.constant_i64(ord(character))),
                context.return_(context.constant(False, "bool")),
            )
        )
    return context.sequence(*statements, context.return_(context.constant(True, "bool")))


def _header_function(name, variant):
    """jiff-core's `Header::parse` of the header at `at`, its errors as the error `variant`."""

    @function(
        name, [("data", BYTES), ("at", "i64")], HEADER, fallible=True, calls=["bytes_length", "bytes_byte", "tzif_u32"]
    )
    def gen(context):
        def fail(kind):
            return context.fail(variant, context.enum(HEADER_ERROR, kind))

        def count(index):
            return context.call(
                "tzif_u32",
                context.parameter("data"),
                context.add(context.parameter("at"), context.constant_i64(20 + 4 * index)),
            )

        magic = [
            context.if_(
                context.not_equal(
                    _byte(context, context.add(context.parameter("at"), context.constant_i64(i))),
                    context.constant_i64(ord(ch)),
                ),
                fail("mismatch_magic"),
            )
            for i, ch in enumerate("TZif")
        ]
        names = ["isutcnt", "isstdcnt", "leapcnt", "timecnt", "typecnt", "charcnt"]

        def type_count():
            return context.use("typecnt")

        return context.sequence(
            context.if_(
                context.less(
                    context.subtract(_length(context), context.parameter("at")), context.constant_i64(HEADER_LENGTH)
                ),
                fail("too_short"),
            ),
            *magic,
            *[context.let(name, count(index)) for index, name in enumerate(names)],
            context.if_(
                context.and_(
                    context.not_equal(context.use("isutcnt"), context.constant_i64(0)),
                    context.not_equal(context.use("isutcnt"), type_count()),
                ),
                fail("mismatch_ut_type"),
            ),
            context.if_(
                context.and_(
                    context.not_equal(context.use("isstdcnt"), context.constant_i64(0)),
                    context.not_equal(context.use("isstdcnt"), type_count()),
                ),
                fail("mismatch_std_type"),
            ),
            context.if_(context.less(type_count(), context.constant_i64(1)), fail("zero_type")),
            context.if_(context.less(context.use("charcnt"), context.constant_i64(1)), fail("zero_char")),
            context.return_(
                context.new(
                    HEADER,
                    version=context.call(
                        "bytes_byte",
                        context.parameter("data"),
                        context.add(context.parameter("at"), context.constant_i64(4)),
                    ),
                    **{name: context.use(name) for name in names},
                )
            ),
        )


_header_function("tzif_header32_parse", "tzif_header32")
_header_function("tzif_header64_parse", "tzif_header64")


@function("tzif_utf8_valid", [("data", BYTES), ("start", "i64"), ("end", "i64")], "bool", calls=["bytes_byte"])
def tzif_utf8_valid(context):
    """Whether the bytes `start` to `end` are UTF-8 (Rust's `String::from_utf8`: no overlong forms, surrogates or
    code points past U+10FFFF)."""
    use = context.use

    def byte_value():
        return use("byte")

    def within(value, low, high):
        return context.and_(
            context.greater_or_equal(value, context.constant_i64(low)),
            context.less_or_equal(value, context.constant_i64(high)),
        )

    def lead(condition, width, low=0x80, high=0xBF):
        return context.if_(
            condition,
            context.sequence(
                context.set(use("width"), context.constant_i64(width)),
                context.set(use("low"), context.constant_i64(low)),
                context.set(use("high"), context.constant_i64(high)),
            ),
        )

    def continuation(index):
        return context.if_(
            context.and_(
                context.greater(use("width"), context.constant_i64(index)),
                context.not_(within(_byte(context, context.add(use("i"), context.constant_i64(index))), 0x80, 0xBF)),
            ),
            context.return_(context.constant(False, "bool")),
        )

    return context.sequence(
        context.let("i", context.parameter("start")),
        context.loop(
            "characters",
            context.if_(context.greater_or_equal(use("i"), context.parameter("end")), context.break_("characters")),
            context.let("byte", _byte(context, use("i"))),
            context.let("width", context.constant_i64(0)),
            context.let("low", context.constant_i64(0x80)),
            context.let("high", context.constant_i64(0xBF)),
            lead(context.less(byte_value(), context.constant_i64(0x80)), 1),
            lead(within(byte_value(), 0xC2, 0xDF), 2),
            lead(context.equal(byte_value(), context.constant_i64(0xE0)), 3, low=0xA0),
            lead(context.or_(within(byte_value(), 0xE1, 0xEC), within(byte_value(), 0xEE, 0xEF)), 3),
            lead(context.equal(byte_value(), context.constant_i64(0xED)), 3, high=0x9F),
            lead(context.equal(byte_value(), context.constant_i64(0xF0)), 4, low=0x90),
            lead(within(byte_value(), 0xF1, 0xF3), 4),
            lead(context.equal(byte_value(), context.constant_i64(0xF4)), 4, high=0x8F),
            context.if_(
                context.equal(use("width"), context.constant_i64(0)), context.return_(context.constant(False, "bool"))
            ),
            context.if_(
                context.greater(context.add(use("i"), use("width")), context.parameter("end")),
                context.return_(context.constant(False, "bool")),
            ),
            context.if_(
                context.and_(
                    context.greater(use("width"), context.constant_i64(1)),
                    context.not_(
                        context.and_(
                            context.greater_or_equal(
                                _byte(context, context.add(use("i"), context.constant_i64(1))), use("low")
                            ),
                            context.less_or_equal(
                                _byte(context, context.add(use("i"), context.constant_i64(1))), use("high")
                            ),
                        )
                    ),
                ),
                context.return_(context.constant(False, "bool")),
            ),
            continuation(2),
            continuation(3),
            context.set(use("i"), context.add(use("i"), use("width"))),
        ),
        context.return_(context.constant(True, "bool")),
    )


@function(
    "tzif_block_parse",
    [("data", BYTES), ("header", HEADER), ("at", "i64"), ("time_size", "i64")],
    BLOCK,
    fallible=True,
    calls=["bytes_length", "bytes_byte", "tzif_i32", "tzif_utf8_valid"],
)
def tzif_block_parse(context):
    """jiff-core's `parse_transitions` to `parse_indicators` over the data block at `at` (`time_size` bytes a time):
    each section must fit in the data; transition types must name local time types, offsets lie within jiff's,
    designations be UTF-8 with each type's designation starting on a character, NUL terminated and ending before
    256; leap seconds are skipped; the indicators must be 0 or 1 in the combinations jiff-core allows."""
    use = context.use

    def header_field(field):
        return context.get(context.parameter("header"), field)

    def position():
        return use("position")

    def section(name, size, fail):
        """Binds `name` to the section's offset, fails unless `size()` bytes remain, moves past them."""
        return [
            context.let(name, position()),
            context.if_(context.greater(size(), context.subtract(use("length"), position())), fail),
            context.set(use("position"), context.add(position(), size())),
        ]

    def split(variant, kind, nested=False):
        payload = context.enum(SPLIT_ERROR, kind)
        if nested:
            payload = context.enum(nested, "split", payload)
        return context.fail(variant, payload)

    def fail(variant, enum_, kind):
        return context.fail(variant, context.enum(enum_, kind))

    def info(index):
        return context.add(
            context.add(use("infos"), context.multiply(use("type_index"), context.constant_i64(6))),
            context.constant_i64(index),
        )

    def designation():
        def start():
            return use("designation_start")

        def bad(kind):
            return fail("tzif_time_zone_designator", DESIGNATOR_ERROR, kind)

        continuation = context.equal(
            context.remainder(
                context.divide(_byte(context, context.add(use("chars"), start())), context.constant_i64(64)),
                context.constant_i64(4),
            ),
            context.constant_i64(2),
        )
        return context.sequence(
            context.let("designation_start", _byte(context, info(5))),
            context.if_(context.greater(start(), header_field("charcnt")), bad("invalid_start")),
            context.if_(
                context.and_(context.less(start(), header_field("charcnt")), continuation), bad("invalid_start")
            ),
            context.let("designation_end", start()),
            context.loop(
                "nul",
                context.if_(
                    context.greater_or_equal(use("designation_end"), header_field("charcnt")), bad("missing_nul")
                ),
                context.if_(
                    context.equal(
                        _byte(context, context.add(use("chars"), use("designation_end"))), context.constant_i64(0)
                    ),
                    context.break_("nul"),
                ),
                context.set(use("designation_end"), context.add(use("designation_end"), context.constant_i64(1))),
            ),
            context.if_(context.greater(use("designation_end"), context.constant_i64(255)), bad("invalid_end")),
        )

    def indicator(kind):
        return fail("tzif_indicator", INDICATOR_ERROR, kind)

    def std_indicator():
        return _byte(context, context.add(use("isstd"), use("i")))

    def ut_indicator():
        return _byte(context, context.add(use("isut"), use("i")))

    def equals(value, number):
        return context.equal(value, context.constant_i64(number))

    std_only = _for(
        context,
        "std",
        "i",
        lambda: header_field("isstdcnt"),
        context.if_(
            context.and_(
                context.not_equal(std_indicator(), context.constant_i64(0)),
                context.not_equal(std_indicator(), context.constant_i64(1)),
            ),
            indicator("invalid_std_wall_indicator"),
        ),
    )
    both = _for(
        context,
        "both",
        "i",
        lambda: header_field("isstdcnt"),
        context.let("std_indicator", std_indicator()),
        context.let("ut_indicator", ut_indicator()),
        context.if_(
            context.not_(
                context.or_(
                    context.or_(
                        context.and_(equals(use("std_indicator"), 0), equals(use("ut_indicator"), 0)),
                        context.and_(equals(use("std_indicator"), 1), equals(use("ut_indicator"), 0)),
                    ),
                    context.and_(equals(use("std_indicator"), 1), equals(use("ut_indicator"), 1)),
                )
            ),
            context.if_(
                context.and_(equals(use("std_indicator"), 0), equals(use("ut_indicator"), 1)),
                indicator("invalid_ut_wall_combination"),
                indicator("invalid_combination"),
            ),
        ),
    )
    ut_only = _for(
        context,
        "ut",
        "i",
        lambda: header_field("isutcnt"),
        context.if_(context.not_equal(ut_indicator(), context.constant_i64(0)), indicator("ut_local_non_zero")),
    )
    no_std, no_ut = equals(header_field("isstdcnt"), 0), equals(header_field("isutcnt"), 0)
    return context.sequence(
        context.let("length", _length(context)),
        context.let("position", context.parameter("at")),
        *section(
            "times",
            lambda: context.multiply(header_field("timecnt"), context.parameter("time_size")),
            split("tzif_split_at", "transition_times"),
        ),
        *section(
            "types",
            lambda: header_field("timecnt"),
            split("tzif_transition_type", "transition_types", TRANSITION_TYPE_ERROR),
        ),
        _for(
            context,
            "types",
            "i",
            lambda: header_field("timecnt"),
            context.if_(
                context.greater_or_equal(_byte(context, context.add(use("types"), use("i"))), header_field("typecnt")),
                fail("tzif_transition_type", TRANSITION_TYPE_ERROR, "exceeds_local_time_types"),
            ),
        ),
        *section(
            "infos",
            lambda: context.multiply(header_field("typecnt"), context.constant_i64(6)),
            split("tzif_split_at", "local_time_types"),
        ),
        _for(
            context,
            "offsets",
            "type_index",
            lambda: header_field("typecnt"),
            context.let("offset", context.call("tzif_i32", context.parameter("data"), info(0))),
            context.if_(
                context.not_(context.in_bounds(lambda: use("offset"), "offset_total_seconds")),
                context.fail("tzif_local_time_type", context.wrap(use("offset"), "i32")),
            ),
        ),
        *section(
            "chars",
            lambda: header_field("charcnt"),
            split("tzif_time_zone_designator", "time_zone_designations", DESIGNATOR_ERROR),
        ),
        context.if_(
            context.not_(
                context.call(
                    "tzif_utf8_valid",
                    context.parameter("data"),
                    use("chars"),
                    context.add(use("chars"), header_field("charcnt")),
                )
            ),
            fail("tzif_time_zone_designator", DESIGNATOR_ERROR, "invalid_utf8"),
        ),
        _for(context, "designations", "type_index", lambda: header_field("typecnt"), designation()),
        *section(
            "leaps",
            lambda: context.multiply(
                header_field("leapcnt"), context.add(context.parameter("time_size"), context.constant_i64(4))
            ),
            split("tzif_split_at", "leap_seconds"),
        ),
        *section(
            "isstd",
            lambda: header_field("isstdcnt"),
            split("tzif_indicator", "standard_wall_indicators", INDICATOR_ERROR),
        ),
        *section(
            "isut", lambda: header_field("isutcnt"), split("tzif_indicator", "ut_local_indicators", INDICATOR_ERROR)
        ),
        context.if_(context.and_(no_std, context.not_(no_ut)), ut_only),
        context.if_(
            context.and_(context.not_(equals(header_field("isstdcnt"), 0)), equals(header_field("isutcnt"), 0)),
            std_only,
        ),
        context.if_(
            context.and_(
                context.not_(equals(header_field("isstdcnt"), 0)), context.not_(equals(header_field("isutcnt"), 0))
            ),
            both,
        ),
        context.return_(
            context.new(
                BLOCK,
                time_size=context.parameter("time_size"),
                **{name: use(name) for name in ["times", "types", "infos", "chars", "leaps", "isstd", "isut"]},
                end=position(),
            )
        ),
    )


@function(
    "tzif_footer_parse",
    [("data", BYTES), ("at", "i64")],
    FOOTER,
    fallible=True,
    calls=["bytes_length", "bytes_byte", "bytes_text", "posix_tz_parse"],
)
def tzif_footer_parse(context):
    """jiff-core's `parse_footer`: a newline, the POSIX time zone (none when empty; a newline within the first 1024
    bytes after the first ends it) and the newline."""
    use = context.use

    def fail(kind):
        return context.fail("tzif_footer", context.enum(FOOTER_ERROR, kind))

    return context.sequence(
        context.let("length", _length(context)),
        context.if_(context.greater_or_equal(context.parameter("at"), use("length")), fail("unexpected_end")),
        context.if_(
            context.not_equal(_byte(context, context.parameter("at")), context.constant_i64(10)), fail("mismatch_end")
        ),
        context.let("start", context.add(context.parameter("at"), context.constant_i64(1))),
        context.let("scan_limit", context.subtract(use("length"), use("start"))),
        context.if_(
            context.greater(use("scan_limit"), context.constant_i64(FOOTER_SCAN)),
            context.set(use("scan_limit"), context.constant_i64(FOOTER_SCAN)),
        ),
        context.let("posix_length", context.constant_i64(0)),
        context.loop(
            "newline",
            context.if_(context.greater_or_equal(use("posix_length"), use("scan_limit")), fail("terminator_not_found")),
            context.if_(
                context.equal(_byte(context, context.add(use("start"), use("posix_length"))), context.constant_i64(10)),
                context.break_("newline"),
            ),
            context.set(use("posix_length"), context.add(use("posix_length"), context.constant_i64(1))),
        ),
        context.let("end", context.add(context.add(use("start"), use("posix_length")), context.constant_i64(1))),
        context.if_(
            context.equal(use("posix_length"), context.constant_i64(0)),
            context.return_(context.new(FOOTER, posix_tz=context.none(OPTION_TZ), end=use("end"))),
        ),
        context.let(
            "posix",
            context.call(
                "posix_tz_parse",
                context.call(
                    "bytes_text",
                    context.parameter("data"),
                    use("start"),
                    context.add(use("start"), use("posix_length")),
                ),
            ),
        ),
        context.return_(context.new(FOOTER, posix_tz=context.some(OPTION_TZ, use("posix")), end=use("end"))),
    )


@function(
    "tzif_parse_blocks",
    [("data", BYTES)],
    TZIF,
    fallible=True,
    calls=["bytes_length", "tzif_header32_parse", "tzif_header64_parse", "tzif_block_parse", "tzif_footer_parse"],
)
def tzif_parse_blocks(context):
    """jiff-core's `parse32` (a v1 file: version 0) or `parse64` (the v1 block skipped, the v2+ block and the
    footer)."""
    use = context.use

    def header_field(field):
        return context.get(use("header32"), field)

    def tzif(header, posix_tz, end):
        return context.return_(context.new(TZIF, header=header, block=use("block"), posix_tz=posix_tz, end=end))

    v1_length = context.add(
        context.add(
            context.add(
                context.multiply(header_field("timecnt"), context.constant_i64(5)),
                context.multiply(header_field("typecnt"), context.constant_i64(6)),
            ),
            header_field("charcnt"),
        ),
        context.add(
            context.add(context.multiply(header_field("leapcnt"), context.constant_i64(8)), header_field("isstdcnt")),
            header_field("isutcnt"),
        ),
    )
    v1 = context.sequence(
        context.let(
            "block",
            context.call(
                "tzif_block_parse",
                context.parameter("data"),
                use("header32"),
                context.constant_i64(HEADER_LENGTH),
                context.constant_i64(4),
            ),
        ),
        tzif(use("header32"), context.none(OPTION_TZ), context.get(use("block"), "end")),
    )
    return context.sequence(
        context.let(
            "header32", context.call("tzif_header32_parse", context.parameter("data"), context.constant_i64(0))
        ),
        context.if_(context.equal(header_field("version"), context.constant_i32(0)), v1),
        context.let("v1_length", v1_length),
        context.if_(
            context.greater(use("v1_length"), context.subtract(_length(context), context.constant_i64(HEADER_LENGTH))),
            context.fail("tzif_split_at", context.enum(SPLIT_ERROR, "v1")),
        ),
        context.let("at", context.add(context.constant_i64(HEADER_LENGTH), use("v1_length"))),
        context.let("header64", context.call("tzif_header64_parse", context.parameter("data"), use("at"))),
        context.let(
            "block",
            context.call(
                "tzif_block_parse",
                context.parameter("data"),
                use("header64"),
                context.add(use("at"), context.constant_i64(HEADER_LENGTH)),
                context.constant_i64(8),
            ),
        ),
        context.let(
            "footer", context.call("tzif_footer_parse", context.parameter("data"), context.get(use("block"), "end"))
        ),
        tzif(use("header64"), context.get(use("footer"), "posix_tz"), context.get(use("footer"), "end")),
    )


@function(
    "tzif_parse",
    [("data", BYTES)],
    TZIF,
    fallible=True,
    calls=["tzif_parse_blocks", "tzif_transition_second", "tzif_type_info", "posix_tz_to_offset_info", "text_equal"],
)
def tzif_parse(context):
    """jiff-core's `TimeZone::parse` (jiff's `TimeZone::tzif`): the data blocks, then
    `verify_posix_time_zone_consistency`: with transitions and a POSIX time zone, the POSIX time zone's offset,
    DST and abbreviation at the last transition must be its local time type's."""
    use = context.use

    def transition_count():
        return context.get(use("tzif"), "header", "timecnt")

    def fail(kind):
        return context.fail("tzif_inconsistent_posix_time_zone", context.enum(INCONSISTENT_ERROR, kind))

    def is_dst(dst):
        return context.match(dst, [("no", context.constant(False, "bool")), ("yes", context.constant(True, "bool"))])

    def posix_info(field):
        return context.get(use("posix_info"), field)

    def type_info(field):
        return context.get(use("type_info"), field)

    check = context.sequence(
        context.let(
            "second", context.call("tzif_transition_second", context.parameter("data"), use("tzif"), transition_count())
        ),
        context.let(
            "type_info", context.call("tzif_type_info", context.parameter("data"), use("tzif"), transition_count())
        ),
        context.let(
            "posix_info",
            context.call(
                "posix_tz_to_offset_info",
                use("posix"),
                context.new(TIMESTAMP, second=use("second"), nanosecond=context.constant_i32(0)),
            ),
        ),
        context.if_(
            context.not_equal(
                context.get(posix_info("offset"), "seconds"), context.get(type_info("offset"), "seconds")
            ),
            fail("offset"),
        ),
        context.let("posix_dst", is_dst(posix_info("dst"))),
        context.let("type_dst", is_dst(type_info("dst"))),
        context.if_(context.if_(use("posix_dst"), context.not_(use("type_dst")), use("type_dst")), fail("dst")),
        context.if_(
            context.not_(context.call("text_equal", posix_info("abbreviation"), type_info("abbreviation"))),
            fail("designation"),
        ),
    )
    return context.sequence(
        context.let("tzif", context.call("tzif_parse_blocks", context.parameter("data"))),
        context.if_(
            context.greater(transition_count(), context.constant_i64(0)),
            context.match(
                context.get(use("tzif"), "posix_tz"), [("some", check), ("none", context.sequence())], bind="posix"
            ),
        ),
        context.return_(use("tzif")),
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
        return dict(version=data[at + 4], **dict(zip(names, python_struct.unpack(">6I", data[at + 20 : at + 44]))))

    def block(header_value, at, size):
        out = {"time_size": size, "times": at}
        out["types"] = at + header_value["timecnt"] * size
        out["infos"] = out["types"] + header_value["timecnt"]
        out["chars"] = out["infos"] + 6 * header_value["typecnt"]
        out["leaps"] = out["chars"] + header_value["charcnt"]
        out["isstd"] = out["leaps"] + header_value["leapcnt"] * (size + 4)
        out["isut"] = out["isstd"] + header_value["isstdcnt"]
        out["end"] = out["isut"] + header_value["isutcnt"]
        return out

    header_value = header(0)
    if header_value["version"] == 0:
        block_value = block(header_value, HEADER_LENGTH, 4)
        return {"header": header_value, "block": block_value, "posix_tz": {"none": None}, "end": block_value["end"]}
    at = block(header_value, HEADER_LENGTH, 4)["end"]
    header_value = header(at)
    block_value = block(header_value, at + HEADER_LENGTH, 8)
    newline = data.index(b"\n", block_value["end"] + 1)
    text = data[block_value["end"] + 1 : newline].decode()
    return {
        "header": header_value,
        "block": block_value,
        "posix_tz": {"some": tz_of(text)} if text else {"none": None},
        "end": newline + 1,
    }


def _header(version, isutcnt, isstdcnt, leap, time, typecnt, char):
    return (
        b"TZif" + bytes([version]) + bytes(15) + python_struct.pack(">6I", isutcnt, isstdcnt, leap, time, typecnt, char)
    )


def _block(size, times=(), indexes=(), types=((0, 0, 0),), chars=b"UTC\0", leaps=(), isstd=b"", isut=b"", counts=None):
    """A data block: `types` (offset, dst, designation start), `leaps` (occurrence, correction); `counts` overrides
    the header's (isut, isstd, leap, time, type, char)."""
    time_format = ">i" if size == 4 else ">q"
    body = b"".join(python_struct.pack(time_format, time) for time in times) + bytes(indexes)
    body += b"".join(python_struct.pack(">iBB", offset, dst, designation) for offset, dst, designation in types) + chars
    body += (
        b"".join(
            python_struct.pack(time_format, offset) + python_struct.pack(">i", correction)
            for offset, correction in leaps
        )
        + isstd
        + isut
    )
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


def _new_york_v1():
    """America/New_York's data as a v1 file: its transitions that fit 32 bits, no footer."""
    tzif = tzif_of(REAL["new_york"])
    data = REAL["new_york"]
    block = tzif["block"]
    transition_count, type_count = tzif["header"]["timecnt"], tzif["header"]["typecnt"]
    times = [
        python_struct.unpack(">q", data[block["times"] + 8 * i : block["times"] + 8 * i + 8])[0]
        for i in range(transition_count)
    ]
    indexes = list(data[block["types"] : block["types"] + transition_count])
    keep = [i for i in range(transition_count) if -(2**31) <= times[i] < 2**31]
    types = [
        python_struct.unpack(">iBB", data[block["infos"] + 6 * i : block["infos"] + 6 * i + 6])
        for i in range(type_count)
    ]
    chars = data[block["chars"] : block["chars"] + tzif["header"]["charcnt"]]
    return _file(0, v1=_block(4, [times[i] for i in keep], [indexes[i] for i in keep], types, chars))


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
    "v1_new_york": _new_york_v1(),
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
    "header32_ut": _file(0, v1=_block(4, counts=(2, 0, 0, 0, 1, 4))),
    "header32_std": _file(0, v1=_block(4, counts=(0, 2, 0, 0, 1, 4))),
    "header32_zero_type": _file(0, v1=_block(4, counts=(0, 0, 0, 0, 0, 4))),
    "header32_zero_char": _file(0, v1=_block(4, counts=(0, 0, 0, 0, 1, 0))),
    "header64_short": _file(ord("2"))[: HEADER_LENGTH + 10 + 20],
    "header64_magic": _file(ord("2"))[:54] + b"X" + _file(ord("2"))[55:],
    "header64_ut": _file(ord("2"), _block(8, counts=(1, 1, 0, 0, 2, 4))),
    "header64_std": _file(ord("2"), _block(8, counts=(0, 3, 0, 0, 2, 4))),
    "header64_zero_type": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 0, 4))),
    "header64_zero_char": _file(ord("2"), _block(8, counts=(0, 0, 0, 0, 1, 0))),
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
    "utf8_bad_continuation": _file(ord("2"), _block(8, chars=b"\xe3\x41\x81\0"), footer=b"\n\n"),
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
    "indicator_bad": _file(
        ord("2"), _block(8, types=EST, chars=EST_CHARS, isstd=b"\2\0", isut=b"\0\0"), footer=b"\n\n"
    ),
    "footer_end": _file(ord("2"), footer=b""),
    "footer_mismatch": _file(ord("2"), footer=b"UTC0\n"),
    "footer_no_newline": _file(ord("2"), footer=b"\nUTC0"),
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


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


for _name in ["new_york", "minimal_v1", "short", "magic"]:
    case("bytes_length", _name)
for _name, _index in [("new_york", 0), ("new_york", 4), ("new_york", 1743), ("vx_utf8", 120)]:
    case("bytes_byte", _name, _index)
_new_york = tzif_of(REAL["new_york"])
for _start, _end in [(0, 4), (_new_york["block"]["chars"], _new_york["block"]["chars"] + 3), (10, 10)]:
    case("bytes_text", "new_york", _start, _end)
for _name in ["new_york", "utc", "short", "magic", "v1_new_york"]:
    case("tzif_is_possibly_tzif", _name)
for _name in list(REAL) + list(GOOD) + list(BAD):
    case("tzif_parse", _name)


def _shift(datetime, seconds, nanos=0):
    out = case_wall_of(calendar.timegm(_parts(datetime)) + seconds)
    out["time"]["subsec_nanosecond"] = nanos
    return out


def _parts(datetime):
    return (datetime["date"]["year"], datetime["date"]["month"], datetime["date"]["day"]) + tuple(
        datetime["time"][field] for field in ["hour", "minute", "second"]
    )


TIMESTAMP_MIN = case_timestamp(UNIX_EPOCH_SECONDS_MIN)
TIMESTAMP_MAX = case_timestamp(UNIX_EPOCH_SECONDS_MAX, 999_999_999)
WALL_MIN = {
    "date": {"year": -9999, "month": 1, "day": 1},
    "time": {"hour": 0, "minute": 0, "second": 0, "subsec_nanosecond": 0},
}
WALL_MAX = {
    "date": {"year": 9999, "month": 12, "day": 31},
    "time": {"hour": 23, "minute": 59, "second": 59, "subsec_nanosecond": 999_999_999},
}
_EVERY = [TIMESTAMP_MIN, TIMESTAMP_MAX, case_timestamp(0), case_timestamp(-1, -1)]


def _transitions(data, tzif):
    """[(second, offset, previous offset)] of the data's transitions (unclamped seconds)."""
    block, transition_count = tzif["block"], tzif["header"]["timecnt"]
    time_format, size = (">i", 4) if block["time_size"] == 4 else (">q", 8)

    def offset(index):
        type_index = 0 if index == 0 else data[block["types"] + index - 1]
        return python_struct.unpack(">i", data[block["infos"] + 6 * type_index : block["infos"] + 6 * type_index + 4])[
            0
        ]

    times = [
        python_struct.unpack(time_format, data[block["times"] + size * i : block["times"] + size * (i + 1)])[0]
        for i in range(transition_count)
    ]
    return [(times[index - 1], offset(index), offset(index - 1)) for index in range(1, transition_count + 1)]


def _cases_of(name, picks, extra_timestamps=(), extra_walls=()):
    """The query cases of the valid fixture `name`: the limits, the transitions `picks` (indices into its
    transitions) and around them, `extra_ts` timestamps, `extra_walls` datetimes."""
    data = FIXTURES[name]
    tzif = tzif_of(data)
    transitions = _transitions(data, tzif)
    stamps, walls = list(_EVERY), [WALL_MIN, WALL_MAX]
    for i in picks:
        second, offset, previous = transitions[i]
        if not UNIX_EPOCH_SECONDS_MIN < second < UNIX_EPOCH_SECONDS_MAX:
            continue
        stamps += [case_timestamp(second - 1, 999_999_999), case_timestamp(second), case_timestamp(second + 1)]
        low, high = case_wall_of(second + min(offset, previous)), case_wall_of(second + max(offset, previous))
        walls += [_shift(low, -1, 999_999_999), low, high, _shift(high, -1)] if offset != previous else [low]
    stamps += list(extra_timestamps)
    walls += list(extra_walls)
    for timestamp in stamps:
        case("tzif_to_offset_info", name, tzif, timestamp)
    for timestamp in stamps[:3]:
        case("tzif_to_offset", name, tzif, timestamp)
    for timestamp in stamps:
        case("tzif_previous_transition", name, tzif, timestamp)
        case("tzif_next_transition", name, tzif, timestamp)
    for datetime in walls:
        case("tzif_to_ambiguous_offset", name, tzif, datetime)


_cases_of(
    "new_york",
    [0, 1, 100, 173, 174],
    [
        case_timestamp(case_utc(2024, 3, 10, 7)),
        case_timestamp(case_utc(2024, 11, 3, 6) - 1),
        case_timestamp(case_utc(2024, 7, 1)),
    ],
    [case_wall(2024, 3, 10, 2, 30), case_wall(2024, 11, 3, 1, 30), case_wall(2024, 7, 1)],
)
_cases_of(
    "london",
    [0, 158],
    [case_timestamp(case_utc(2024, 3, 31, 1)), case_timestamp(case_utc(2024, 10, 27, 1) - 1)],
    [case_wall(2024, 3, 31, 1, 30), case_wall(2024, 10, 27, 1, 30)],
)
_cases_of(
    "lord_howe",
    [1, 55],
    [case_timestamp(case_utc(2024, 10, 5, 15, 30))],
    [case_wall(2024, 10, 6, 2, 15), case_wall(2024, 4, 7, 1, 45)],
)
_cases_of("kolkata", [0, 6])
_cases_of("utc", [])
_cases_of("honolulu", [5, 6], [], [case_wall(1947, 6, 8, 2, 15)])
_cases_of("sao_paulo", [89, 90], [case_timestamp(case_utc(2024, 1, 1))], [case_wall(2019, 2, 16, 23, 30)])
_cases_of("v1_new_york", [0, 172], [case_timestamp(case_utc(2024, 1, 1))], [case_wall(2024, 11, 3, 1, 30)])
_cases_of("minimal_v2", [])
_cases_of(
    "v2_dst_rule_only",
    [],
    [case_timestamp(case_utc(2024, 3, 10, 7))],
    [case_wall(2024, 3, 10, 2, 30), case_wall(2024, 11, 3, 1, 30)],
)
_cases_of("v3_clamped", [2], [case_timestamp(case_utc(2024, 7, 1))])
_cases_of("v4_unsorted", [0, 1, 2, 3, 4], [case_timestamp(250), case_timestamp(1750), case_timestamp(2500)])
_cases_of("vx_utf8", [0, 1])

# --- the oracle (oracle.py) ---

CORE_TIMESTAMP = "jiff_core::Timestamp::new({a2[second]}, {a2[nanosecond]}).unwrap()"
CORE_DATETIME = (
    "jiff_core::civil::DateTime::new({a2[date][year]}, {a2[date][month]}, {a2[date][day]}, {a2[time][hour]}, "
    "{a2[time][minute]}, {a2[time][second]}, {a2[time][subsec_nanosecond]}).unwrap()"
)
TZIF_QUERY = "tzq({B0}, {Z1})"

ORACLE = {
    "bytes_length": "{B0}.len() as i64",
    "bytes_byte": "{B0}[{a1}] as i32",
    "bytes_text": "std::str::from_utf8(&{B0}[{a1}..{a2}]).unwrap()",
    "tzif_is_possibly_tzif": "jiff_core::tz::tzif::is_possibly_tzif({B0})",
    "tzif_parse": "tzif_parsed({B0})",
    "tzif_to_offset": TZIF_QUERY + ".to_offset(" + CORE_TIMESTAMP + ")",
    "tzif_to_offset_info": TZIF_QUERY + ".to_offset_info(" + CORE_TIMESTAMP + ")",
    "tzif_to_ambiguous_offset": TZIF_QUERY + ".to_ambiguous_timestamp(" + CORE_DATETIME + ").offset()",
    "tzif_previous_transition": TZIF_QUERY + ".previous_transition(" + CORE_TIMESTAMP + ")",
    "tzif_next_transition": TZIF_QUERY + ".next_transition(" + CORE_TIMESTAMP + ")",
}


def _rust_json(value):
    import json

    from .oracle import rust_string

    return rust_string(json.dumps(value, separators=(",", ":"), ensure_ascii=False))


ORACLE_ARGS = {
    BYTES: ("B", lambda name: "FX_" + name.upper()),
    TZIF: ("Z", _rust_json),
}

ORACLE_ENUM_ARGS = {}


def _fixtures_rs():
    return "".join(
        "static FX_{}: &[u8] = &[{}];\n".format(name.upper(), ", ".join(str(byte_value) for byte_value in data))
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
