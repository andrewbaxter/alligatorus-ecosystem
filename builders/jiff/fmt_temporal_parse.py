"""The Temporal / RFC 9557 text format's parser (jiff src/fmt/temporal/parser.rs `DateTimeParser`, src/fmt/rfc9557.rs)
for dates, times, datetimes and timestamps, and their `FromStr` forms.

- `datetime_parser` is jiff's `DateTimeParser` (its options `offset_conflict` and `disambiguation`, only read when
  parsing a zoned datetime): `datetime_parser_new`, `datetime_parser_offset_conflict`,
  `datetime_parser_disambiguation`, `datetime_parser_parse_{date,time,datetime,timestamp}`; `date_from_str`,
  `time_from_str`, `datetime_from_str`, `timestamp_from_str` are the types' `FromStr` (the default parser's).
- The parse steps are jiff's private methods over the input's bytes from a position, giving the value parsed and the
  position after it: `temporal_parse_datetime` (`parse_temporal_datetime`: a date, a time after ` `/`T`/`t`, an
  offset after the time, then the RFC 9557 annotations), `temporal_parse_time` (`parse_temporal_time`, with its
  ambiguity checks against a month-day or year-month), `rfc9557_parse_annotations` (the time zone annotation, as
  fmt_temporal's `time_zone_annotation`, then the other annotations, checked and dropped).
- Zoned datetimes: `datetime_parser_parse_zoned[_with]` and `zoned_from_str` (the annotation's zone, looked up in the
  database; the offset resolved with `temporal_offset_conflict_resolve_with`, jiff's `resolve_with` and its
  `is_equal`: a candidate offset with seconds rounded to the minute unless the parsed offset has seconds; a Zulu
  offset always as UTC; then the parser's disambiguation). `datetime_parser_parse_pieces` / `pieces_parse`,
  `datetime_parser_parse_time_zone[_with]` (an offset, an IANA name, or a POSIX zone when the bytes up to ASCII
  whitespace hold a digit and parse as one; as in jiff, the input after that whitespace is dropped for a POSIX zone),
  `iso_week_date_from_str` (`parse_iso_week_date`), and the `SpanParser`'s `span_parser_parse_span` /
  `span_parser_parse_duration` over fmt_util.py's duration units. `Span`/`SignedDuration`'s `FromStr` is jiff's
  ISO-or-friendly hybrid: fmt_friendly_parse.py's; unsigned_duration.py's `span_parser_parse_unsigned_duration` is
  the parser's unsigned form.
- Order as jiff's: the parse, then the unparsed input (`fmt_into_full`, fmt_util.py), then the conversion (a Zulu
  offset for a civil value, the timestamp's missing time or offset, `Offset::to_timestamp`).

Errors: jiff's `fmt::temporal::Error` (`temporal_<kind>`) and `fmt::rfc9557::Error` (`rfc9557_<kind>`); the offset's
and the fraction's are fmt_util.py's. The int fields' contexts (`ParseMonthTwoDigit`, ...) carry the cause
(`fmt_int_error`), the separators' contexts theirs (`temporal_separator_error`); `InvalidDate` carries `Date::new`'s
error's year and month (its only error once the fields are within their bounds: the day past the month's last);
`ConvertDateTimeToTimestamp` the offset; `FailedFractionalSecondInTime`'s cause is always the missing digits.
Not reachable on these paths (so not ported): `InvalidMonthDay`/`InvalidYearMonth` (only inside the ambiguity
checks, which keep whether they succeed). `temporal_failed_separator_after_year` is on jiff's path but no input reaches
it: the format is extended exactly when a `-` follows the year, so the separator after it can't fail."""

import re

from . import tzdb
from .civil import DATE, ISO_WEEK_DATE, TIME
from .fmt_temporal import ANNOTATION
from .fmt_util import DURATION_UNITS, OPTION_PARSED_OFFSET_KIND, PARSED_OFFSET_KIND, byte_of, int_error_of, unescape
from .fmt_util import zicc_field, zicc_separator, zicc_units
from .round import RANK
from .spec import BOUND, BOUND_ENUM, OFFSET_TOTAL_SECONDS_MAX, Case, enum, error, option, struct
from .text import TEXT
from .tz import CONFLICT, DISAMBIGUATION
from .tzdb import BUNDLED
from .tzdb import NONE as DB_NONE
from .zicc_lang import zicc_function

PARSER = struct("datetime_parser", ("offset_conflict", CONFLICT), ("disambiguation", DISAMBIGUATION))
OPTION_TIME = option(TIME)
OPTION_ANNOTATION = option(ANNOTATION)
struct("temporal_parsed_date", ("date", DATE), ("pos", "i64"))
struct("temporal_parsed_time", ("time", TIME), ("extended", "bool"), ("pos", "i64"))
struct("temporal_parsed_civil_time", ("time", TIME), ("pos", "i64"))
struct(
    "temporal_parsed_datetime",
    ("date", DATE),
    ("time", OPTION_TIME),
    ("offset", OPTION_PARSED_OFFSET_KIND),
    ("time_zone", OPTION_ANNOTATION),
    ("pos", "i64"),
)
struct("rfc9557_parsed_annotations", ("time_zone", OPTION_ANNOTATION), ("pos", "i64"))

# --- errors ---

# a date separator's error (jiff's `ExpectedNoSeparator`, `ExpectedSeparatorFoundByte`, `...FoundEndOfInput`)
SEPARATOR_ERROR = enum("temporal_separator_error", "expected_no_separator", ("found_byte", "i32"), "end_of_input")

error("temporal_ambiguous_time_month_day")
error("temporal_ambiguous_time_year_month")
error("temporal_civil_date_time_zulu")
error("temporal_convert_date_time_to_timestamp", "offset")
error("temporal_expected_four_digit_year")
error("temporal_expected_six_digit_year")
error("temporal_expected_two_digit_day")
error("temporal_expected_two_digit_hour")
error("temporal_expected_two_digit_minute")
error("temporal_expected_two_digit_month")
error("temporal_expected_two_digit_second")
error("temporal_failed_fractional_second_in_time")
error("temporal_failed_separator_after_month", SEPARATOR_ERROR)
error("temporal_failed_separator_after_year", SEPARATOR_ERROR)
error("temporal_invalid_date", "date_ym")
error("temporal_invalid_year_zero")
error("temporal_missing_offset_in_timestamp")
error("temporal_missing_time_in_date")
error("temporal_missing_time_in_timestamp")
error("temporal_parse_day_two_digit", "fmt_int_error")
error("temporal_parse_hour_two_digit", "fmt_int_error")
error("temporal_parse_minute_two_digit", "fmt_int_error")
error("temporal_parse_month_two_digit", "fmt_int_error")
error("temporal_parse_second_two_digit", "fmt_int_error")
error("temporal_parse_year_four_digit", "fmt_int_error")
error("temporal_parse_year_six_digit", "fmt_int_error")
error("rfc9557_end_of_input_annotation")
error("rfc9557_end_of_input_annotation_close")
error("rfc9557_end_of_input_annotation_key")
error("rfc9557_end_of_input_annotation_separator")
error("rfc9557_end_of_input_annotation_value")
error("rfc9557_end_of_input_tz_annotation_close")
error("rfc9557_unexpected_byte_annotation", "i32")
error("rfc9557_unexpected_byte_annotation_close", "i32")
error("rfc9557_unexpected_byte_annotation_key", "i32")
error("rfc9557_unexpected_byte_annotation_separator", "i32")
error("rfc9557_unexpected_byte_annotation_value", "i32")
error("rfc9557_unexpected_byte_tz_annotation_close", "i32")
error("rfc9557_unexpected_slash_annotation_separator")
error("rfc9557_unsupported_annotation_critical")


def zicc_substitute(body, **subs):
    """A zicc_lang body with its `@name@` placeholders replaced (no brace doubling as in an f-string)."""
    for name, value in subs.items():
        body = body.replace("@" + name + "@", value)
    assert "@" not in body, body
    return body


def _offset_parser(zulu, subminute):
    """The struct literal of an offset parser (jiff's `offset::Parser::new()`, its Zulu and subminute set)."""

    def boolean(value):
        return "true" if value else "false"

    return (
        "fmt_offset_parser{zulu: "
        + boolean(zulu)
        + ", require_minute: false, require_second: false, subminute: "
        + boolean(subminute)
        + ", subsecond: true, colon: fmt_offset_colon::optional}"
    )


# the datetime's offset (`parse_offset`), the time zone annotation's
DATETIME_OFFSET = _offset_parser(True, True)
ANNOTATION_OFFSET = _offset_parser(False, False)

LENGTH_LET = "let len = text_len(input);"


def _byte_is(byte, chars):
    return "(" + " || ".join(byte + " == '" + character + "'" for character in chars) + ")"


def _in(byte, low, high):
    return "(" + byte + " >= '" + low + "' && " + byte + " <= '" + high + "')"


def _any(byte, chars, ranges):
    """A bool: the byte `byte` is one of `chars` or within one of the ranges (two-character strings)."""
    return "(" + " || ".join([_byte_is(byte, chars)] + [_in(byte, range_[0], range_[1]) for range_ in ranges]) + ")"


# --- the int fields (`parse_year`, `parse_month`, ...) ---


def _field_function(name, count, bound, end_of_input, variant, after=""):
    """A field's step: `count` digits within the bound `bound` (spec.BOUNDS; or (min, max)), then `after`."""
    low, high = (BOUND[bound].min, BOUND[bound].max) if isinstance(bound, str) else bound
    zicc_function(
        name + "(input: text, pos: i64) -> fmt_parsed_int !",
        zicc_substitute(
            "@LEN@ let p = pos; @FIELD@ @AFTER@ return fmt_parsed_int{value: v, pos: p};",
            LEN=LENGTH_LET,
            FIELD=zicc_field(
                "v",
                count,
                low,
                high,
                "fail " + end_of_input + ";",
                lambda builder: "fail " + variant + "(" + builder + ");",
            ),
            AFTER=after,
        ),
    )


_field_function(
    "temporal_parse_month", 2, "month", "temporal_expected_two_digit_month", "temporal_parse_month_two_digit"
)
_field_function("temporal_parse_day", 2, "day", "temporal_expected_two_digit_day", "temporal_parse_day_two_digit")
_field_function("temporal_parse_hour", 2, "hour", "temporal_expected_two_digit_hour", "temporal_parse_hour_two_digit")
_field_function(
    "temporal_parse_minute", 2, "minute", "temporal_expected_two_digit_minute", "temporal_parse_minute_two_digit"
)
# a leap second (60) is the last second
_field_function(
    "temporal_parse_second",
    2,
    # jiff's `LeapSecond`
    (0, 60),
    "temporal_expected_two_digit_second",
    "temporal_parse_second_two_digit",
    after="if (v == 60) { v = 59; }",
)

_YEAR = BOUND["year"]
zicc_function(
    "temporal_parse_year(input: text, pos: i64) -> fmt_parsed_int !",
    zicc_substitute(
        """
        // `parse_year`: four digits, or a sign and six
        @LEN@
        let p = pos;
        if (p < len && @SIGNED@) {
            let negative = text_byte(input, p) == '-';
            p = p + 1;
            @SIX@
            if (v == 0 && negative) { fail temporal_invalid_year_zero; }
            return fmt_parsed_int{value: negative ? -v : v, pos: p};
        }
        @FOUR@
        return fmt_parsed_int{value: v, pos: p};
        """,
        LEN=LENGTH_LET,
        SIGNED=_byte_is("text_byte(input, p)", "+-"),
        SIX=zicc_field(
            "v",
            6,
            _YEAR.min,
            _YEAR.max,
            "fail temporal_expected_six_digit_year;",
            lambda builder: "fail temporal_parse_year_six_digit(" + builder + ");",
        ),
        FOUR=zicc_field(
            "v",
            4,
            _YEAR.min,
            _YEAR.max,
            "fail temporal_expected_four_digit_year;",
            lambda builder: "fail temporal_parse_year_four_digit(" + builder + ");",
        ),
    ),
)


def _date_separator(variant):
    """`parse_date_separator` in the context `variant`: basic (the bool local `extended` false), no `-`; extended,
    a `-`, skipped."""
    return zicc_substitute(
        """
        if (!extended) {
            if (p < len && text_byte(input, p) == '-') { fail @V@(temporal_separator_error::expected_no_separator); }
        } else {
            if (p >= len) { fail @V@(temporal_separator_error::end_of_input); }
            if (text_byte(input, p) != '-') { fail @V@(temporal_separator_error::found_byte(text_byte(input, p))); }
            p = p + 1;
        }
        """,
        V=variant,
    )


zicc_function(
    "temporal_parse_date_spec(input: text, pos: i64) -> temporal_parsed_date !",
    zicc_substitute(
        """
        // `parse_date_spec`: year, month, day, all separated by `-` or none; `Date::new`'s check
        @LEN@
        let yr = temporal_parse_year(input, pos);
        let p = yr.pos;
        let extended = p < len && text_byte(input, p) == '-';
        @SEP_YEAR@
        let mo = temporal_parse_month(input, p);
        p = mo.pos;
        @SEP_MONTH@
        let dy = temporal_parse_day(input, p);
        let y = wrap(yr.value, i16);
        let m = wrap(mo.value, i8);
        if (dy.value > wrap(days_in_month(y, m), i64)) { fail temporal_invalid_date(date_ym{year: y, month: m}); }
        return temporal_parsed_date{date: date{year: y, month: m, day: wrap(dy.value, i8)}, pos: dy.pos};
        """,
        LEN=LENGTH_LET,
        SEP_YEAR=_date_separator("temporal_failed_separator_after_year"),
        SEP_MONTH=_date_separator("temporal_failed_separator_after_month"),
    ),
)


def _time(hour, minute, second, nanosecond):
    return (
        "time{hour: "
        + hour
        + ", minute: "
        + minute
        + ", second: "
        + second
        + ", subsec_nanosecond: "
        + nanosecond
        + "}"
    )


zicc_function(
    "temporal_parse_time_spec(input: text, pos: i64) -> temporal_parsed_time !",
    zicc_substitute(
        """
        // `parse_time_spec`: hour, then minute and second when they follow (separated by `:` or none), then a
        // fraction after the second
        @LEN@
        let hr = temporal_parse_hour(input, pos);
        let p = hr.pos;
        let h = wrap(hr.value, i8);
        let extended = p < len && text_byte(input, p) == ':';
        @SEP_MINUTE@
        if (!has_minute) { return temporal_parsed_time{time: @H@, extended: extended, pos: p}; }
        let mi = temporal_parse_minute(input, p);
        p = mi.pos;
        let m = wrap(mi.value, i8);
        @SEP_SECOND@
        if (!has_second) { return temporal_parsed_time{time: @HM@, extended: extended, pos: p}; }
        let se = temporal_parse_second(input, p);
        let f = ctx(temporal_failed_fractional_second_in_time, fmt_fraction_parse(input, se.pos));
        let ns = match f.nanos as n { some => n, none => 0i32 };
        return temporal_parsed_time{time: @HMS@, extended: extended, pos: f.pos};
        """,
        LEN=LENGTH_LET,
        SEP_MINUTE=zicc_separator("has_minute"),
        SEP_SECOND=zicc_separator("has_second"),
        H=_time("h", "0i8", "0i8", "0i32"),
        HM=_time("h", "m", "0i8", "0i32"),
        HMS=_time("h", "m", "wrap(se.value, i8)", "ns"),
    ),
)

# --- RFC 9557 annotations (rfc9557.rs `Parser`) ---

zicc_function(
    "rfc9557_tz_annotation_close(input: text, pos: i64) -> i64 !",
    """
    // `parse_tz_annotation_close`: the `]` closing the time zone annotation
    if (pos >= text_len(input)) { fail rfc9557_end_of_input_tz_annotation_close; }
    let b = text_byte(input, pos);
    if (b != ']') { fail rfc9557_unexpected_byte_tz_annotation_close(b); }
    return pos + 1;
    """,
)

zicc_function(
    "rfc9557_parse_iana_component(input: text, pos: i64) -> i64 !",
    zicc_substitute(
        """
        // `parse_tz_annotation_iana_name`: one component of an IANA name (between `/`s)
        @LEN@
        if (pos >= len) { fail rfc9557_end_of_input_annotation; }
        let b = text_byte(input, pos);
        if (!(@LEAD@)) { fail rfc9557_unexpected_byte_annotation(b); }
        let p = pos + 1;
        while chars (p < len && @REST@) { p = p + 1; }
        return p;
        """,
        LEN=LENGTH_LET,
        LEAD=_byte_is("b", "_.") + " || " + _in("b", "A", "Z") + " || " + _in("b", "a", "z"),
        REST=_any("text_byte(input, p)", "_.+-", ["09", "AZ", "az"]),
    ),
)

zicc_function(
    "rfc9557_parse_annotation_value(input: text, pos: i64) -> i64 !",
    zicc_substitute(
        """
        // `parse_annotation_value`: one value (between `-`s) of an annotation
        @LEN@
        if (pos >= len) { fail rfc9557_end_of_input_annotation_value; }
        let b = text_byte(input, pos);
        if (!(@ALNUM_B@)) { fail rfc9557_unexpected_byte_annotation_value(b); }
        let p = pos + 1;
        while chars (p < len && @ALNUM_P@) { p = p + 1; }
        return p;
        """,
        LEN=LENGTH_LET,
        ALNUM_B=" || ".join(_in("b", lo, hi) for lo, hi in ["09", "AZ", "az"]),
        ALNUM_P="(" + " || ".join(_in("text_byte(input, p)", lo, hi) for lo, hi in ["09", "AZ", "az"]) + ")",
    ),
)

zicc_function(
    "rfc9557_parse_annotation(input: text, pos: i64) -> i64 !",
    zicc_substitute(
        """
        // `parse_annotation`: a `[`, an optional `!`, a key, `=`, values separated by `-`, `]` (the position after
        // it; unmoved when no `[` follows); a critical one is unsupported
        @LEN@
        if (pos >= len || text_byte(input, pos) != '[') { return pos; }
        let p = pos + 1;
        let critical = false;
        if (p < len && text_byte(input, p) == '!') { critical = true; p = p + 1; }
        if (p >= len) { fail rfc9557_end_of_input_annotation_key; }
        let k = text_byte(input, p);
        if (!(k == '_' || @KEY_LEAD@)) { fail rfc9557_unexpected_byte_annotation_key(k); }
        p = p + 1;
        while key (p < len && @KEY_REST@) { p = p + 1; }
        if (p >= len) { fail rfc9557_end_of_input_annotation_separator; }
        let s = text_byte(input, p);
        if (s != '=') {
            if (s == '/') { fail rfc9557_unexpected_slash_annotation_separator; }
            fail rfc9557_unexpected_byte_annotation_separator(s);
        }
        p = rfc9557_parse_annotation_value(input, p + 1);
        while values (p < len && text_byte(input, p) == '-') { p = rfc9557_parse_annotation_value(input, p + 1); }
        if (p >= len) { fail rfc9557_end_of_input_annotation_close; }
        let cb = text_byte(input, p);
        if (cb != ']') { fail rfc9557_unexpected_byte_annotation_close(cb); }
        if (critical) { fail rfc9557_unsupported_annotation_critical; }
        return p + 1;
        """,
        LEN=LENGTH_LET,
        KEY_LEAD=_in("k", "a", "z"),
        KEY_REST=_any("text_byte(input, p)", "_-", ["09", "az"]),
    ),
)

zicc_function(
    "rfc9557_parse_time_zone_annotation(input: text, pos: i64) -> rfc9557_parsed_annotations !",
    zicc_substitute(
        """
        // `parse_time_zone_annotation`: `[`, an optional `!`, then an offset (no subminute precision) or an IANA name
        // and `]`; none when no `[` follows or the first component is a key (`=` after it)
        @LEN@
        let none_ = rfc9557_parsed_annotations{time_zone: none(option_time_zone_annotation), pos: pos};
        if (pos >= len || text_byte(input, pos) != '[') { return none_; }
        let p = pos + 1;
        let critical = false;
        if (p < len && text_byte(input, p) == '!') { critical = true; p = p + 1; }
        if (p < len && (text_byte(input, p) == '+' || text_byte(input, p) == '-')) {
            let r = fmt_offset_parse(@OFFSET@, input, p);
            let close = rfc9557_tz_annotation_close(input, r.pos);
            let kind = time_zone_annotation_kind::offset(fmt_parsed_offset_kind_to_offset(r.kind));
            let a = time_zone_annotation{kind: kind, critical: critical};
            return rfc9557_parsed_annotations{time_zone: some(option_time_zone_annotation, a), pos: close};
        }
        let start = p;
        p = rfc9557_parse_iana_component(input, p);
        if (p < len && text_byte(input, p) == '=') { return none_; }
        while names (p < len && text_byte(input, p) == '/') { p = rfc9557_parse_iana_component(input, p + 1); }
        let name = text_sub(input, start, p);
        let close = rfc9557_tz_annotation_close(input, p);
        let a = time_zone_annotation{kind: time_zone_annotation_kind::named(name), critical: critical};
        return rfc9557_parsed_annotations{time_zone: some(option_time_zone_annotation, a), pos: close};
        """,
        LEN=LENGTH_LET,
        OFFSET=ANNOTATION_OFFSET,
    ),
)

zicc_function(
    "rfc9557_parse_annotations(input: text, pos: i64) -> rfc9557_parsed_annotations !",
    """
    // `parse_annotations` (rfc9557's `Parser::parse` when a `[` follows): the time zone annotation, then the others
    let tz = rfc9557_parse_time_zone_annotation(input, pos);
    let p = tz.pos;
    loop annotations {
        let q = rfc9557_parse_annotation(input, p);
        if (q == p) { break annotations; }
        p = q;
    }
    return rfc9557_parsed_annotations{time_zone: tz.time_zone, pos: p};
    """,
)

# --- the datetime and time steps ---

zicc_function(
    "temporal_parse_datetime(input: text, pos: i64) -> temporal_parsed_datetime !",
    zicc_substitute(
        """
        // `parse_temporal_datetime`: a date, then (after ` `, `T` or `t`) a time and an optional offset, then the
        // annotations
        @LEN@
        let d = temporal_parse_date_spec(input, pos);
        let p = d.pos;
        let t = none(option_time);
        let o = none(option_fmt_parsed_offset_kind);
        if (p < len && (text_byte(input, p) == ' ' || text_byte(input, p) == 'T' || text_byte(input, p) == 't')) {
            let ts = temporal_parse_time_spec(input, p + 1);
            t = some(option_time, ts.time);
            let po = fmt_offset_parse_optional(@OFFSET@, input, ts.pos);
            o = po.kind;
            p = po.pos;
        }
        let a = rfc9557_parse_annotations(input, p);
        return temporal_parsed_datetime{date: d.date, time: t, offset: o, time_zone: a.time_zone, pos: a.pos};
        """,
        LEN=LENGTH_LET,
        OFFSET=DATETIME_OFFSET,
    ),
)

zicc_function(
    "temporal_offset_is_zulu(kind: option_fmt_parsed_offset_kind) -> bool",
    """
    // `offset.map_or(false, |o| o.is_zulu())`
    let zulu = false;
    match kind as k { some => { match k as z { zulu => { zulu = true; }, numeric => { } } }, none => { } }
    return zulu;
    """,
)

zicc_function(
    "temporal_month_day_is_ok(input: text) -> bool",
    """
    // `parse_month_day(..).is_ok()`: a month, an optional `-`, a day valid in a leap year
    let valid = false;
    match catch(temporal_parse_month(input, 0)) as mo {
        ok => {
            let p = mo.pos;
            if (p < text_len(input) && text_byte(input, p) == '-') { p = p + 1; }
            match catch(temporal_parse_day(input, p)) as dy {
                ok => { valid = dy.value <= wrap(days_in_month(2024i16, wrap(mo.value, i8)), i64); },
                err => { },
            }
        },
        err => { },
    }
    return valid;
    """,
)

zicc_function(
    "temporal_year_month_is_ok(input: text) -> bool",
    """
    // `parse_year_month(..).is_ok()`: a year, an optional `-`, a month (the first of the month is always a date)
    let valid = false;
    match catch(temporal_parse_year(input, 0)) as yr {
        ok => {
            let p = yr.pos;
            if (p < text_len(input) && text_byte(input, p) == '-') { p = p + 1; }
            match catch(temporal_parse_month(input, p)) as mo { ok => { valid = true; }, err => { } }
        },
        err => { },
    }
    return valid;
    """,
)

zicc_function(
    "temporal_parse_time(input: text, pos: i64) -> temporal_parsed_civil_time !",
    zicc_substitute(
        """
        // `parse_temporal_time`: a time after `T`/`t`; else the time of a full datetime; else a time unless it reads
        // as a month-day or year-month too (basic format); each with an offset (not Zulu) and annotations
        @LEN@
        if (pos < len && (text_byte(input, pos) == 'T' || text_byte(input, pos) == 't')) {
            let tt = temporal_parse_time_spec(input, pos + 1);
            let to = fmt_offset_parse_optional(@OFFSET@, input, tt.pos);
            if (temporal_offset_is_zulu(to.kind)) { fail temporal_civil_date_time_zulu; }
            let ta = rfc9557_parse_annotations(input, to.pos);
            return temporal_parsed_civil_time{time: tt.time, pos: ta.pos};
        }
        match catch(temporal_parse_datetime(input, pos)) as r {
            ok => {
                if (temporal_offset_is_zulu(r.offset)) { fail temporal_civil_date_time_zulu; }
                match r.time as rt {
                    some => { return temporal_parsed_civil_time{time: rt, pos: r.pos}; },
                    none => { fail temporal_missing_time_in_date; },
                }
            },
            err => { },
        }
        let ts = temporal_parse_time_spec(input, pos);
        let o = fmt_offset_parse_optional(@OFFSET@, input, ts.pos);
        if (temporal_offset_is_zulu(o.kind)) { fail temporal_civil_date_time_zulu; }
        if (!ts.extended) {
            let slice = text_sub(input, pos, o.pos);
            if (temporal_month_day_is_ok(slice)) { fail temporal_ambiguous_time_month_day; }
            if (temporal_year_month_is_ok(slice)) { fail temporal_ambiguous_time_year_month; }
        }
        let a = rfc9557_parse_annotations(input, o.pos);
        return temporal_parsed_civil_time{time: ts.time, pos: a.pos};
        """,
        LEN=LENGTH_LET,
        OFFSET=DATETIME_OFFSET,
    ),
)

# --- the parser (jiff's public `DateTimeParser`) and the `FromStr` forms ---

zicc_function(
    "datetime_parser_new() -> datetime_parser",
    """
    // `DateTimeParser::new()`
    return datetime_parser{offset_conflict: offset_conflict::reject, disambiguation: disambiguation::compatible};
    """,
)

zicc_function(
    "datetime_parser_offset_conflict(parser: datetime_parser, strategy: offset_conflict) -> datetime_parser",
    """
    return datetime_parser{offset_conflict: strategy, disambiguation: parser.disambiguation};
    """,
)

zicc_function(
    "datetime_parser_disambiguation(parser: datetime_parser, strategy: disambiguation) -> datetime_parser",
    """
    return datetime_parser{offset_conflict: parser.offset_conflict, disambiguation: strategy};
    """,
)

INTO_FULL = "if (r.pos != text_len(input)) { fail fmt_into_full(text_len(input) - r.pos); }"
NOT_ZULU = "if (temporal_offset_is_zulu(r.offset)) { fail temporal_civil_date_time_zulu; }"

zicc_function(
    "datetime_parser_parse_date(parser: datetime_parser, input: text) -> date !",
    zicc_substitute(
        """
        // `parse_date`: a full datetime's date (no Zulu offset)
        let r = temporal_parse_datetime(input, 0);
        @INTO_FULL@
        @NOT_ZULU@
        return r.date;
        """,
        INTO_FULL=INTO_FULL,
        NOT_ZULU=NOT_ZULU,
    ),
)

zicc_function(
    "datetime_parser_parse_datetime(parser: datetime_parser, input: text) -> datetime !",
    zicc_substitute(
        """
        // `parse_datetime`: the date and time (midnight when none; no Zulu offset)
        let r = temporal_parse_datetime(input, 0);
        @INTO_FULL@
        @NOT_ZULU@
        let t = match r.time as rt { some => rt, none => @MIDNIGHT@ };
        return datetime{date: r.date, time: t};
        """,
        INTO_FULL=INTO_FULL,
        NOT_ZULU=NOT_ZULU,
        MIDNIGHT=_time("0i8", "0i8", "0i8", "0i32"),
    ),
)

zicc_function(
    "datetime_parser_parse_time(parser: datetime_parser, input: text) -> time !",
    zicc_substitute(
        """
        // `parse_time`
        let r = temporal_parse_time(input, 0);
        @INTO_FULL@
        return r.time;
        """,
        INTO_FULL=INTO_FULL,
    ),
)

zicc_function(
    "datetime_parser_parse_timestamp(parser: datetime_parser, input: text) -> timestamp !",
    zicc_substitute(
        """
        // `parse_timestamp`: a datetime with a time and an offset, converted
        let r = temporal_parse_datetime(input, 0);
        @INTO_FULL@
        match r.time as rt {
            some => {
                match r.offset as ro {
                    some => {
                        let o = fmt_parsed_offset_kind_to_offset(ro);
                        let dt = datetime{date: r.date, time: rt};
                        return ctx(temporal_convert_date_time_to_timestamp(o), offset_to_timestamp(o, dt));
                    },
                    none => { fail temporal_missing_offset_in_timestamp; },
                }
            },
            none => { fail temporal_missing_time_in_timestamp; },
        }
        """,
        INTO_FULL=INTO_FULL,
    ),
)

for _type_name in ["date", "time", "datetime", "timestamp"]:
    zicc_function(
        _type_name + "_from_str(input: text) -> " + _type_name + " !",
        "// `" + _type_name + "::from_str`: the default parser's\n"
        "return datetime_parser_parse_" + _type_name + "(datetime_parser_new(), input);",
    )

# --- zoned datetimes (`ParsedDateTime::to_zoned`) ---

zicc_function(
    "temporal_offset_is_equal(parsed: offset, candidate: offset, has_subminute: bool) -> bool",
    f"""
    // `to_ambiguous_zoned`'s `is_equal`: the same seconds, or (a candidate with seconds, a parsed offset without)
    // the candidate rounded to the nearest minute (half away from zero; within jiff's range)
    let p = wrap(parsed.seconds, i64);
    let c = wrap(candidate.seconds, i64);
    if (p == c) {{ return true; }}
    if (c % 60 == 0 || has_subminute) {{ return false; }}
    let m = c < 0 ? -c : c;
    let rounded = (m + 30) / 60 * 60;
    if (rounded > {OFFSET_TOTAL_SECONDS_MAX}) {{ return false; }}
    return (c < 0 ? -rounded : rounded) == p;
    """,
)

_AS_GIVEN = (
    "ambiguous_zoned{timestamp: ambiguous_timestamp{datetime: dt, offset: ambiguous_offset::unambiguous(given)}, "
    "time_zone: tz}"
)

zicc_function(
    "temporal_offset_conflict_resolve_with(conflict: offset_conflict, dt: datetime, given: offset, tz: time_zone, "
    "has_subminute: bool) -> ambiguous_zoned !",
    zicc_substitute(
        """
        // `OffsetConflict::resolve_with` with `to_ambiguous_zoned`'s `is_equal` (tz.py's `offset_conflict_resolve`
        // compares exactly)
        match conflict as cf {
            always_offset => { return @AS_GIVEN@; },
            always_time_zone => { return time_zone_to_ambiguous_zoned(tz, dt); },
            prefer_offset => {
                let amb = time_zone_to_ambiguous_timestamp(tz, dt);
                match amb.offset as o {
                    unambiguous => { },
                    gap => { },
                    fold => {
                        if (temporal_offset_is_equal(given, o.before, has_subminute)
                            || temporal_offset_is_equal(given, o.after, has_subminute)) {
                            return @AS_GIVEN@;
                        }
                    },
                }
                return ambiguous_zoned{timestamp: amb, time_zone: tz};
            },
            reject => {
                let amb = time_zone_to_ambiguous_timestamp(tz, dt);
                match amb.offset as o {
                    unambiguous => {
                        if (!temporal_offset_is_equal(given, o, has_subminute)) {
                            fail offset_resolve_reject_unambiguous(offset_conflict_reject_unambiguous{given: given,
                                offset: o});
                        }
                    },
                    gap => {
                        fail offset_resolve_reject_gap(offset_conflict_reject{given: given, before: o.before,
                            after: o.after});
                    },
                    fold => {
                        if (!temporal_offset_is_equal(given, o.before, has_subminute)
                            && !temporal_offset_is_equal(given, o.after, has_subminute)) {
                            fail offset_resolve_reject_fold(offset_conflict_reject{given: given, before: o.before,
                                after: o.after});
                        }
                        return @AS_GIVEN@;
                    },
                }
                return ambiguous_zoned{timestamp: amb, time_zone: tz};
            },
        }
        """,
        AS_GIVEN=_AS_GIVEN,
    ),
)

zicc_function(
    "temporal_to_ambiguous_zoned(conflict: offset_conflict, dt: datetime, parsed: option_fmt_parsed_offset_kind, "
    "tz: time_zone) -> ambiguous_zoned !",
    zicc_substitute(
        """
        // `to_ambiguous_zoned` once the zone is found: without an offset the zone's; a Zulu one as UTC always; else
        // resolved
        match parsed as po {
            none => { return time_zone_to_ambiguous_zoned(tz, dt); },
            some => {
                match po as k {
                    zulu => {
                        let given = offset{seconds: 0i32};
                        return @AS_GIVEN@;
                    },
                    numeric => {
                        let o = fmt_offset_numeric_to_offset(k);
                        let sub = match k.seconds as s { some => true, none => false };
                        return temporal_offset_conflict_resolve_with(conflict, dt, o, tz, sub);
                    },
                }
            },
        }
        """,
        AS_GIVEN=_AS_GIVEN,
    ),
)

zicc_function(
    "datetime_parser_parse_zoned_with(parser: datetime_parser, db: time_zone_database, input: text) -> zoned !",
    zicc_substitute(
        """
        // `parse_zoned_with`: a datetime (midnight when no time) with a time zone annotation (looked up in `db`),
        // its offset resolved against the zone (the parser's `offset_conflict`), then disambiguated
        let r = temporal_parse_datetime(input, 0);
        @INTO_FULL@
        let t = match r.time as rt { some => rt, none => @MIDNIGHT@ };
        let dt = datetime{date: r.date, time: t};
        match r.time_zone as a {
            none => { fail temporal_missing_time_zone_annotation; },
            some => {
                let tz = time_zone_annotation_to_time_zone_with(a, db);
                let amb = temporal_to_ambiguous_zoned(parser.offset_conflict, dt, r.offset, tz);
                return ambiguous_zoned_disambiguate(amb, parser.disambiguation);
            },
        }
        """,
        INTO_FULL=INTO_FULL,
        MIDNIGHT=_time("0i8", "0i8", "0i8", "0i32"),
    ),
)

zicc_function(
    "datetime_parser_parse_zoned(parser: datetime_parser, input: text) -> zoned !",
    "// `parse_zoned`: in the default database\nreturn datetime_parser_parse_zoned_with(parser, tz_db(), input);",
)

zicc_function(
    "zoned_from_str(input: text) -> zoned !",
    "// `Zoned::from_str`: the default parser's\nreturn datetime_parser_parse_zoned(datetime_parser_new(), input);",
)

# --- pieces (`ParsedDateTime::to_pieces`) ---

zicc_function(
    "temporal_offset_to_pieces_offset(kind: fmt_parsed_offset_kind) -> pieces_offset !",
    """
    // `ParsedOffset::to_pieces_offset`: a numeric offset keeps its sign (`-00:00`)
    match kind as k {
        zulu => { return pieces_offset::zulu; },
        numeric => {
            let o = fmt_offset_numeric_to_offset(k);
            let negative = k.negative || o.seconds < 0i32;
            return pieces_offset::numeric(pieces_numeric_offset{offset: o, is_negative: negative});
        },
    }
    """,
)

zicc_function(
    "datetime_parser_parse_pieces(parser: datetime_parser, input: text) -> pieces !",
    zicc_substitute(
        """
        // `parse_pieces`: a datetime's parts as parsed
        let r = temporal_parse_datetime(input, 0);
        @INTO_FULL@
        let po = none(option_pieces_offset);
        match r.offset as k { some => { po = some(option_pieces_offset, temporal_offset_to_pieces_offset(k)); },
            none => { } }
        return pieces{date: r.date, time: r.time, offset: po, time_zone_annotation: r.time_zone};
        """,
        INTO_FULL=INTO_FULL,
    ),
)

zicc_function(
    "pieces_parse(input: text) -> pieces !",
    "// `Pieces::parse`: the default parser's\nreturn datetime_parser_parse_pieces(datetime_parser_new(), input);",
)

# --- time zones (`parse_time_zone`) ---

PARSED_TZ_KIND = enum(
    "temporal_parsed_time_zone_kind", ("named", TEXT), ("offset", PARSED_OFFSET_KIND), ("posix", TEXT)
)
# a parsed time zone (a POSIX zone as its text, parsed again into the zone owning a copy of it: jiff parses into owned
# data) and the count of the input's bytes it leaves unparsed (a POSIX zone's drops the input after
# the whitespace ending it, as in jiff)
struct("temporal_parsed_time_zone", ("kind", PARSED_TZ_KIND), ("unparsed", "i64"))

error("temporal_empty_time_zone")
error("temporal_failed_tzdb_lookup")
error("temporal_missing_time_zone_annotation")

# `parse_time_zone`'s offset: subminute precision, no subsecond
TZ_OFFSET = (
    "fmt_offset_parser{zulu: false, require_minute: false, require_second: false, subminute: true, "
    "subsecond: false, colon: fmt_offset_colon::optional}"
)

zicc_function(
    "temporal_parse_time_zone(input: text) -> temporal_parsed_time_zone !",
    zicc_substitute(
        """
        // `parse_time_zone`: an offset after `+`/`-`; else the bytes up to ASCII whitespace: an IANA name without a
        // digit, else a POSIX zone when its prefix parses as one (the rest after its length unparsed), else a name
        @LEN@
        if (len == 0) { fail temporal_empty_time_zone; }
        let first = text_byte(input, 0);
        if (first == '+' || first == '-') {
            let r = fmt_offset_parse(@OFFSET@, input, 0);
            let kind = temporal_parsed_time_zone_kind::offset(r.kind);
            return temporal_parsed_time_zone{kind: kind, unparsed: len - r.pos};
        }
        let p = 0;
        let saw_number = false;
        while bytes (p < len && !@WS@) {
            saw_number = saw_number || @DIGIT@;
            p = p + 1;
        }
        let consumed = text_sub(input, 0, p);
        if (saw_number) {
            match catch(posix_tz_parse_prefix(consumed)) as pr {
                ok => {
                    let kind = temporal_parsed_time_zone_kind::posix(text_sub(consumed, 0, pr.len));
                    return temporal_parsed_time_zone{kind: kind, unparsed: p - pr.len};
                },
                err => { },
            }
        }
        return temporal_parsed_time_zone{kind: temporal_parsed_time_zone_kind::named(consumed), unparsed: len - p};
        """,
        LEN=LENGTH_LET,
        OFFSET=TZ_OFFSET,
        # Rust's `is_ascii_whitespace` (no vertical tab)
        WS="(text_byte(input, p) == ' ' || text_byte(input, p) == 9i32 || text_byte(input, p) == 10i32 "
        "|| text_byte(input, p) == 12i32 || text_byte(input, p) == 13i32)",
        DIGIT="(text_byte(input, p) >= '0' && text_byte(input, p) <= '9')",
    ),
)

zicc_function(
    "datetime_parser_parse_time_zone_with(parser: datetime_parser, db: time_zone_database, input: text) "
    "-> time_zone !",
    """
    // `parse_time_zone_with`: the parsed zone (all input parsed): a name looked up in `db`, an offset's fixed zone,
    // a POSIX zone
    let r = temporal_parse_time_zone(input);
    if (r.unparsed != 0) { fail fmt_into_full(r.unparsed); }
    match r.kind as k {
        named => { return ctx(temporal_failed_tzdb_lookup, time_zone_database_get(db, k)); },
        offset => { return time_zone_fixed(fmt_parsed_offset_kind_to_offset(k)); },
        posix => { return time_zone_posix(k); },
    }
    """,
)

zicc_function(
    "datetime_parser_parse_time_zone(parser: datetime_parser, input: text) -> time_zone !",
    "// `parse_time_zone`: in the default database\n"
    "return datetime_parser_parse_time_zone_with(parser, tz_db(), input);",
)

# --- ISO 8601 week dates (`parse_iso_week_date`) ---

struct("temporal_parsed_iso_week_date", ("iso", ISO_WEEK_DATE), ("pos", "i64"))
# the week number prefix's error (jiff's `ExpectedWeekPrefixFoundByte`, `...FoundEndOfInput`)
WEEK_PREFIX_ERROR = enum("temporal_week_prefix_error", ("found_byte", "i32"), "end_of_input")

error("temporal_expected_one_digit_weekday")
error("temporal_expected_two_digit_week_number")
error("temporal_failed_separator_after_week_number", SEPARATOR_ERROR)
error("temporal_failed_week_number_prefix_in_date", WEEK_PREFIX_ERROR)
# `ISOWeekDate::new`'s error (its bound: a week 53 in a short year, a weekday past 9999-W52-5)
error("temporal_invalid_week_date", BOUND_ENUM)
error("temporal_parse_week_number_two_digit", "fmt_int_error")
error("temporal_parse_weekday_one_digit", "fmt_int_error")

_field_function(
    "temporal_parse_week_num",
    2,
    "iso_week",
    "temporal_expected_two_digit_week_number",
    "temporal_parse_week_number_two_digit",
)
_field_function(
    "temporal_parse_weekday",
    1,
    "weekday_monday_one",
    "temporal_expected_one_digit_weekday",
    "temporal_parse_weekday_one_digit",
)

zicc_function(
    "temporal_parse_iso_week_date(input: text, pos: i64) -> temporal_parsed_iso_week_date !",
    zicc_substitute(
        """
        // `parse_iso_week_date`: a year, `W`/`w`, a week number and a weekday (Monday 1), all separated by `-` or
        // none; `ISOWeekDate::new`'s checks
        @LEN@
        let yr = temporal_parse_year(input, pos);
        let p = yr.pos;
        let extended = p < len && text_byte(input, p) == '-';
        @SEP_YEAR@
        if (p >= len) { fail temporal_failed_week_number_prefix_in_date(temporal_week_prefix_error::end_of_input); }
        let w = text_byte(input, p);
        if (w != 'W' && w != 'w') {
            fail temporal_failed_week_number_prefix_in_date(temporal_week_prefix_error::found_byte(w));
        }
        let wk = temporal_parse_week_num(input, p + 1);
        p = wk.pos;
        @SEP_WEEK@
        let wd = temporal_parse_weekday(input, p);
        let y = wrap(yr.value, i16);
        let week = wrap(wk.value, i8);
        if (week == 53i8 && !is_long_iso_week_year(y)) { fail temporal_invalid_week_date(@ISO_WEEK@); }
        if (y == @YEAR_MAX@ && week == 52i8 && wd.value > 5) { fail temporal_invalid_week_date(@WEEKDAY@); }
        let iso = iso_week_date{year: y, week: week, weekday: weekday_from_monday_one(wrap(wd.value, i8))};
        return temporal_parsed_iso_week_date{iso: iso, pos: wd.pos};
        """,
        LEN=LENGTH_LET,
        SEP_YEAR=_date_separator("temporal_failed_separator_after_year"),
        SEP_WEEK=_date_separator("temporal_failed_separator_after_week_number"),
        ISO_WEEK=BOUND_ENUM + "::iso_week",
        WEEKDAY=BOUND_ENUM + "::weekday_monday_one",
        YEAR_MAX=str(BOUND["year"].max) + "i16",
    ),
)

zicc_function(
    "iso_week_date_from_str(input: text) -> iso_week_date !",
    """
    // `ISOWeekDate::from_str`: the default parser's `parse_iso_week_date`, all input parsed
    let r = temporal_parse_iso_week_date(input, 0);
    if (r.pos != text_len(input)) { fail fmt_into_full(text_len(input) - r.pos); }
    return r.iso;
    """,
)

# --- spans and signed durations (`SpanParser`) ---

error("temporal_expected_date_designator_found_byte", "i32")
error("temporal_expected_date_designator_found_end_of_input")
error("temporal_expected_duration_designator_found_byte", "i32")
error("temporal_expected_duration_designator_found_end_of_input")
error("temporal_expected_time_designator")
error("temporal_expected_time_designator_found_byte", "i32")
error("temporal_expected_time_designator_found_end_of_input")
error("temporal_expected_time_units")

struct("temporal_parsed_duration_units", ("units", DURATION_UNITS), ("pos", "i64"))


def _designator(local, end_of_input, found, letters):
    """zicc_lang statements binding the unit local `local` of the designator at `p` (`letters`: (letter, unit) pairs,
    either case), then `p` past it."""
    arms = " else ".join(
        f"if (d_{local} == '{letter}' || d_{local} == '{letter.lower()}') {{ {local} = unit::{unit}; }}"
        for letter, unit in letters
    )
    return f"""
    if (p >= len) {{ fail {end_of_input}; }}
    let d_{local} = text_byte(input, p);
    let {local} = unit::nanosecond;
    {arms} else {{ fail {found}(d_{local}); }}
    p = p + 1;
    """


zicc_function(
    "temporal_parse_duration_start(input: text) -> fmt_parsed_int !",
    zicc_substitute(
        """
        // `parse_calendar_and_time`'s and `parse_time_only`'s start: an optional sign (the value: -1 or 1), then
        // `P`/`p`
        @LEN@
        let p = 0;
        let sign = 1;
        if (p < len && (text_byte(input, p) == '+' || text_byte(input, p) == '-')) {
            if (text_byte(input, p) == '-') { sign = -1; }
            p = p + 1;
        }
        if (p >= len) { fail temporal_expected_duration_designator_found_end_of_input; }
        let b = text_byte(input, p);
        if (b != 'P' && b != 'p') { fail temporal_expected_duration_designator_found_byte(b); }
        return fmt_parsed_int{value: sign, pos: p + 1};
        """,
        LEN=LENGTH_LET,
    ),
)

zicc_function(
    "temporal_parse_date_units(input: text, pos: i64, units: fmt_duration_units) -> temporal_parsed_duration_units !",
    zicc_substitute(
        """
        // `parse_date_units`: values each with a date designator (`Y`, `M`, `W`, `D`)
        @LEN@
        let p = pos;
        let u = @COPY@;
        loop values {
            let r = fmt_u64_prefix(input, p);
            p = r.pos;
            match r.value as v {
                none => { break values; },
                some => {
                    @DESIGNATOR@
                    u = fmt_duration_units_set_unit_value(u, unit_, v);
                },
            }
        }
        return temporal_parsed_duration_units{units: u, pos: p};
        """,
        LEN=LENGTH_LET,
        COPY=zicc_units("units"),
        DESIGNATOR=_designator(
            "unit_",
            "temporal_expected_date_designator_found_end_of_input",
            "temporal_expected_date_designator_found_byte",
            [("Y", "year"), ("M", "month"), ("W", "week"), ("D", "day")],
        ),
    ),
)

zicc_function(
    "temporal_parse_time_units(input: text, pos: i64, units: fmt_duration_units) -> temporal_parsed_duration_units !",
    zicc_substitute(
        """
        // `parse_time_units`: values each with an optional fraction and a time designator (`H`, `M`, `S`); a fraction
        // ends them
        @LEN@
        let p = pos;
        let u = @COPY@;
        loop values {
            let r = fmt_u64_prefix(input, p);
            p = r.pos;
            match r.value as v {
                none => { break values; },
                some => {
                    let f = fmt_fraction_parse(input, p);
                    p = f.pos;
                    @DESIGNATOR@
                    u = fmt_duration_units_set_unit_value(u, unit_, v);
                    match f.nanos as n {
                        some => {
                            u = fmt_duration_units_set_fraction(u, n);
                            break values;
                        },
                        none => { },
                    }
                },
            }
        }
        return temporal_parsed_duration_units{units: u, pos: p};
        """,
        LEN=LENGTH_LET,
        COPY=zicc_units("units"),
        DESIGNATOR=_designator(
            "unit_",
            "temporal_expected_time_designator_found_end_of_input",
            "temporal_expected_time_designator_found_byte",
            [("H", "hour"), ("M", "minute"), ("S", "second")],
        ),
    ),
)

_TIME_UNITS_SEEN = f"""
    match fmt_duration_units_get_min(tu.units) as mn {{
        some => {{ if (unit_rank(mn) > {RANK["hour"]}i8) {{ fail temporal_expected_time_units; }} }},
        none => {{ fail temporal_expected_time_units; }},
    }}
"""

_SPAN_DONE = """
    let span_@U@ = fmt_duration_units_to_span(fmt_duration_units_set_sign(@U@.units, wrap(start.value, i8)));
    if (@U@.pos != len) { fail fmt_into_full(len - @U@.pos); }
    return span_@U@;
"""

zicc_function(
    "span_parser_parse_span(input: text) -> span !",
    zicc_substitute(
        """
        // `SpanParser::parse_span`: a sign, `P`, date units, then (after `T`/`t`) time units (at least one); the span,
        // then the unparsed input
        @LEN@
        let start = temporal_parse_duration_start(input);
        let du = temporal_parse_date_units(input, start.pos, fmt_duration_units_new());
        let p = du.pos;
        if (p < len && (text_byte(input, p) == 'T' || text_byte(input, p) == 't')) {
            let tu = temporal_parse_time_units(input, p + 1, du.units);
            @TIME_UNITS@
            @DONE_TU@
        }
        @DONE_DU@
        """,
        LEN=LENGTH_LET,
        TIME_UNITS=_TIME_UNITS_SEEN,
        DONE_TU=_SPAN_DONE.replace("@U@", "tu"),
        DONE_DU=_SPAN_DONE.replace("@U@", "du"),
    ),
)

zicc_function(
    "span_parser_parse_duration(input: text) -> signed_duration !",
    zicc_substitute(
        """
        // `SpanParser::parse_duration`: a sign, `P`, `T`/`t`, time units (at least one); the signed duration, then
        // the unparsed input
        @LEN@
        let start = temporal_parse_duration_start(input);
        let p = start.pos;
        if (p >= len || (text_byte(input, p) != 'T' && text_byte(input, p) != 't')) {
            fail temporal_expected_time_designator;
        }
        let tu = temporal_parse_time_units(input, p + 1, fmt_duration_units_new());
        @TIME_UNITS@
        let d = fmt_duration_units_to_signed_duration(fmt_duration_units_set_sign(tu.units, wrap(start.value, i8)));
        if (tu.pos != len) { fail fmt_into_full(len - tu.pos); }
        return d;
        """,
        LEN=LENGTH_LET,
        TIME_UNITS=_TIME_UNITS_SEEN,
    ),
)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


def parser(conflict="reject", disambiguation="compatible"):
    return {"offset_conflict": conflict, "disambiguation": disambiguation}


case("datetime_parser_new")
for _conflict in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
    case("datetime_parser_offset_conflict", parser("prefer_offset", "later"), _conflict)
for _disambiguation in ["compatible", "earlier", "later", "reject"]:
    case("datetime_parser_disambiguation", parser("always_offset", "reject"), _disambiguation)

# inputs every parse form reads (each one's errors differ: a time, a Zulu offset, the unparsed input)
INPUTS = [
    # dates, basic and extended, the year's range and sign
    "2024-06-14",
    "20240614",
    "-009999-01-01",
    "+009999-12-31",
    "+000000-01-01",
    "-000000-01-01",
    "-000001-02-29",
    "9999-12-31",
    "0000-01-01",
    "+2024-01-01",
    "+202406-14",
    "-0099",
    "202",
    "",
    "x024-01-01",
    "2a24-01-01",
    "+01000-01-01",
    "+010000-01-01",
    "-a00000-01-01",
    "2024-1",
    "2024-13-01",
    "2024-00-01",
    "2024-1x-01",
    "2024-06-1",
    "2024-06-00",
    "2024-06-32",
    "2024-06-x1",
    "2024-02-29",
    "2023-02-29",
    "2024-04-31",
    "2024-02-30",
    "1900-02-29",
    "2000-02-29",
    "2024-0614",
    "202406-14",
    "2024-06",
    "2024-",
    "2024-06-",
    "2024/06/14",
    "2024-06/14",
    "2024-06-14x",
    "2024-06-14 ",
    # times after the date
    "2024-06-14T12",
    "2024-06-14T1230",
    "2024-06-14T123045",
    "2024-06-14T12:30",
    "2024-06-14T12:30:45",
    "2024-06-14 12:30:45",
    "2024-06-14t12:30:45",
    "2024-06-14T12:30:45.123",
    "2024-06-14T12:30:45,123456789",
    "2024-06-14T12:30:45.1234567891",
    "2024-06-14T12:30:45.",
    "2024-06-14T12:30:45.x",
    "2024-06-14T12:30:60",
    "2024-06-14T12:30:61",
    "2024-06-14T23:59:60.999999999",
    "2024-06-14T24:00",
    "2024-06-14T12:60",
    "2024-06-14T1",
    "2024-06-14T",
    "2024-06-14T12:3",
    "2024-06-14T12:30:4",
    "2024-06-14T1x",
    "2024-06-14T12:x0",
    "2024-06-14T12:30:4x",
    "2024-06-14T12:3045",
    "2024-06-14T1230:45",
    "2024-06-14T12:30:45.000000000",
    # offsets
    "2024-06-14T12:30:45Z",
    "2024-06-14T12:30:45z",
    "2024-06-14T12:30:45+05:30",
    "2024-06-14T12:30:45-0530",
    "2024-06-14T12:30:45+05",
    "2024-06-14T12:30:45-00:00",
    "2024-06-14T12:30:45+05:30:15",
    "2024-06-14T12:30:45+05:30:15.5",
    "2024-06-14T12:30:45+05:30:15.499999999",
    "2024-06-14T12:30:45+25:59:59.5",
    "2024-06-14T12:30:45-25:59:59",
    "2024-06-14T12:30:45+26",
    "2024-06-14T12:30:45+",
    "2024-06-14T12:30:45+5",
    "2024-06-14T12:30:45+05:3",
    "2024-06-14T12:30:45+05:30:1",
    "2024-06-14T12:30:45+05:30:15.",
    "2024-06-14T12:30:45+05:60",
    "2024-06-14T12:30:45+05:30.5",
    "2024-06-14T12:30:45+0530:15",
    "-009999-01-01T00:00:00+25:59",
    "-009999-01-01T00:00Z",
    "9999-12-31T23:59:59-25:59",
    "9999-12-31T23:59:59Z",
    "1970-01-01T00:00Z",
    # annotations
    "2024-06-14[America/New_York]",
    "2024-06-14T12:30[America/New_York]",
    "2024-06-14T12:30Z[America/New_York]",
    "2024-06-14T12:30-04[!America/New_York]",
    "2024-06-14T12:30+05:30[+05:30]",
    "2024-06-14T12:30+05:30[-05]",
    "2024-06-14T12:30[+05:30:15]",
    "2024-06-14T12:30[+0530]",
    "2024-06-14T12:30[Z]",
    "2024-06-14T12:30[+05:30",
    "2024-06-14T12:30[+05:30x]",
    "2024-06-14T12:30[Etc/GMT+5]",
    "2024-06-14T12:30[_a.b-c+1/D_]",
    "2024-06-14T12:30[UTC][u-ca=iso8601]",
    "2024-06-14T12:30[u-ca=iso8601]",
    "2024-06-14T12:30[u-ca=iso8601][foo=bar-baz-1]",
    "2024-06-14T12:30[UTC][!u-ca=iso8601]",
    "2024-06-14T12:30[!u-ca=iso8601]",
    "2024-06-14T12:30[a/b=c]",
    "2024-06-14T12:30[UTC][a/b]",
    "2024-06-14T12:30[UTC][Ab=c]",
    "2024-06-14T12:30[UTC][_k-1=v]",
    "2024-06-14T12:30[UTC][k",
    "2024-06-14T12:30[UTC][k=",
    "2024-06-14T12:30[UTC][k=v",
    "2024-06-14T12:30[UTC][k=v-",
    "2024-06-14T12:30[UTC][k=v-]",
    "2024-06-14T12:30[UTC][k=_]",
    "2024-06-14T12:30[UTC][k=vx/",
    "2024-06-14T12:30[UTC][",
    "2024-06-14T12:30[UTC][!",
    "2024-06-14T12:30[UTC][k:v]",
    "2024-06-14T12:30[UTC]x",
    "2024-06-14T12:30[",
    "2024-06-14T12:30[!",
    "2024-06-14T12:30[1]",
    "2024-06-14T12:30[America/]",
    "2024-06-14T12:30[America/New_York",
    "2024-06-14T12:30[America/New York]",
    "2024-06-14T12:30[America=x]",
    "2024-06-14T12:30[é]",
    "2024-06-14T12:30[UTC][k=é]",
    "2024-06-14T12:30[UTC][é]",
    "2024-06-14é",
    "2024-06é14",
    # times alone (the time parse's paths), and their ambiguity with month-days and year-months
    "T12:30",
    "t1230",
    "T12",
    "T12:30Z",
    "T12:30+05[UTC]",
    "T",
    "T25",
    "12:30",
    "12:30:45.5",
    "12:30:45-05:00",
    "12:30Z",
    "12:30:45[UTC]",
    "123045",
    "1230",
    "1231",
    "1232",
    "0229",
    "0230",
    "1300",
    "12-30",
    "2024-01",
    "202401",
    "202413",
    "2412",
    "241301",
    "12+05",
    "1230-05",
    "1260",
    "12:30:45,",
    "12:3",
    "12x",
    "1",
    "x",
]

for _input in INPUTS:
    for _type_name in ["date", "time", "datetime", "timestamp"]:
        case(_type_name + "_from_str", _input)
for _input in ["2024-06-14T12:30:45+05:30[America/New_York]", "2024-06-14T12:30Z", "12:30", "2024-06-14x"]:
    for _type_name in ["date", "time", "datetime", "timestamp"]:
        case("datetime_parser_parse_" + _type_name, parser("always_offset", "later"), _input)

# --- part 2: zoned datetimes, pieces, time zones, ISO week dates, spans ---

# every parse form's inputs as a zoned datetime and as pieces
for _input in INPUTS:
    case("zoned_from_str", _input)
    case("pieces_parse", _input)

NEW_YORK_ANNOTATION = "[America/New_York]"
# the zoned datetimes' own inputs: offsets resolved against the zone (gaps, folds, LMT offsets with seconds rounded to
# the minute unless the parsed offset has seconds), the zones (named, offsets, UTC, unknown), the range's ends
ZONED_INPUTS = [
    "2024-06-14T12:30:45-04:00" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45" + NEW_YORK_ANNOTATION,
    "2024-06-14" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45Z" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45+00:00" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45-05:00" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45-04:00:00" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30:45-04:00:01" + NEW_YORK_ANNOTATION,
    "2024-03-10T02:30:00-05:00" + NEW_YORK_ANNOTATION,
    "2024-03-10T02:30:00-04:00" + NEW_YORK_ANNOTATION,
    "2024-03-10T02:30:00" + NEW_YORK_ANNOTATION,
    "2024-11-03T01:30:00-04:00" + NEW_YORK_ANNOTATION,
    "2024-11-03T01:30:00-05:00" + NEW_YORK_ANNOTATION,
    "2024-11-03T01:30:00-06:00" + NEW_YORK_ANNOTATION,
    "2024-11-03T01:30:00" + NEW_YORK_ANNOTATION,
    "2024-11-03T01:30:00Z" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00-04:56" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00-04:56:02" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00-04:56:00" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00-04:57" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00-04:56:02.4" + NEW_YORK_ANNOTATION,
    "1800-01-01T00:00+05:53[Asia/Kolkata]",
    "1800-01-01T00:00+05:53:28[Asia/Kolkata]",
    "1800-01-01T00:00+05:54[Asia/Kolkata]",
    "1880-01-01T00:00+05:21[Asia/Kolkata]",
    "1800-01-01T00:00-00:01[Europe/London]",
    "1800-01-01T00:00-00:02[Europe/London]",
    "1800-01-01T00:00-00:25[Europe/Dublin]",
    "1800-01-01T00:00-00:30[Africa/Casablanca]",
    "1800-01-01T00:00+10:36[Australia/Lord_Howe]",
    "2024-04-07T01:45+11:00[Australia/Lord_Howe]",
    "2024-04-07T01:45+10:30[Australia/Lord_Howe]",
    "2024-04-07T01:45[Australia/Lord_Howe]",
    "2024-06-14T12:30:45+05:30[Asia/Kolkata]",
    "2024-06-14T12:30:45-05:00[Etc/GMT+5]",
    "2024-06-14T12:30:45-04:00[america/new_york]",
    "2024-06-14T12:30:45-04:00[US/Eastern]",
    "2024-06-14T12:30:45-04:00[!America/New_York]",
    "2024-06-14T12:30:45-04:00[America/New_York][u-ca=iso8601]",
    "2024-06-14T12:30:45-04:00[America/New_York]x",
    "2024-06-14T12:30:45+05:30[+05:30]",
    "2024-06-14T12:30:45[-05]",
    "2024-06-14T12:30:45+01:00[+05:30]",
    "2024-06-14T12:30:45Z[+05:30]",
    "2024-06-14T12:30[+00:00]",
    "2024-06-14T12:30[-00:00]",
    "2024-06-14T12:30:45[UTC]",
    "2024-06-14T12:30:45+00:00[UTC]",
    "2024-06-14T12:30:45-00:01[UTC]",
    "2024-06-14T12:30:45[Etc/Unknown]",
    "2024-06-14T12:30:45Z[etc/unknown]",
    "2024-06-14T12:30:45[Mars/Olympus_Mons]",
    "2024-06-14T12:30:45-04:00[Mars/Olympus_Mons]",
    "2024-06-14T12:30:45",
    "2024-06-14T12:30:45-04:00",
    "2024-06-14T12:30:45Z",
    "2024-06-14T12:30:45[u-ca=iso8601]",
    "2024-06-14T12:30:45+25:59:59.5[UTC]",
    "2024-06-14T12:30:45+05:30:15.5[+05:30]",
    "-009999-01-01T00:00:00[UTC]",
    "-009999-01-01T00:00:00+25:59[UTC]",
    "-009999-01-01T00:00:00+25:59[+25:59]",
    "-009999-01-01T00:00:00-25:59[-25:59]",
    "-009999-01-01T00:00:00" + NEW_YORK_ANNOTATION,
    "9999-12-31T23:59:59.999999999[UTC]",
    "9999-12-31T23:59:59-25:59[UTC]",
    "9999-12-31T23:59:59-25:59[-25:59]",
    "9999-12-31T23:59:59" + NEW_YORK_ANNOTATION,
    "9999-12-31T23:59:59+25:59[+25:59]",
    # the printer's forms (round trips)
    "2024-06-14T12:30:45.123456789-04:00[America/New_York]",
    "1970-01-01T00:00:00+00:00[UTC]",
    "2024-06-14T12:30:00+05:30[Asia/Kolkata]",
    "2024-06-14T12:30:00-05:00[-05:00]",
    "2024-06-14T12:30:00Z[Etc/Unknown]",
]
_PARSERS = [
    parser(),
    parser("always_offset"),
    parser("always_time_zone"),
    parser("prefer_offset"),
    parser("reject", "earlier"),
    parser("prefer_offset", "later"),
    parser("always_time_zone", "reject"),
]
for _input in ZONED_INPUTS:
    case("zoned_from_str", _input)
for _input in ZONED_INPUTS[:24]:
    for _parser in _PARSERS[1:]:
        case("datetime_parser_parse_zoned", _parser, _input)
for _input in [
    "2024-06-14T12:30[UTC]",
    "2024-06-14T12:30[+05:30]",
    "2024-06-14T12:30" + NEW_YORK_ANNOTATION,
    "2024-06-14T12:30",
]:
    for _database in [BUNDLED, DB_NONE]:
        case("datetime_parser_parse_zoned_with", parser(), _database, _input)

# the pieces' own inputs: the offsets' signs and rounding, the annotations kept as parsed
PIECES_INPUTS = [
    "2024-06-14T12:30-00:00",
    "2024-06-14T12:30+00:00",
    "2024-06-14T12:30-00:00:00.4",
    "2024-06-14T12:30+00:00:00.6",
    "2024-06-14T12:30-00:00:00.6",
    "2024-06-14T12:30-05:30:15.5",
    "2024-06-14T12:30+25:59:59.5",
    "2024-06-14T12:30-25:59:59.4",
    "2024-06-14T12:30Z",
    "2024-06-14[!America/New_York]",
    "2024-06-14T12:30[+05:30]",
    "2024-06-14T12:30[!-00:00]",
    "2024-06-14T12:30-04[America/New_York][u-ca=x]",
    "2024-06-14-04:00",
    "2024-06-14T12:30:45.123456789-04:00[America/New_York]",
]
for _input in PIECES_INPUTS:
    case("pieces_parse", _input)
for _input in PIECES_INPUTS[:4]:
    case("datetime_parser_parse_pieces", parser("always_offset", "later"), _input)

# time zones: offsets, names, POSIX zones (the whitespace ending them, the input after it dropped)
TIME_ZONE_INPUTS = [
    "America/New_York",
    "america/new_york",
    "US/Pacific",
    "UTC",
    "utc",
    "Etc/Unknown",
    "Etc/GMT+5",
    "EST5EDT",
    "+05:30",
    "-05",
    "+0530",
    "+05:30:15",
    "-25:59:59",
    "+00:00",
    "-00:00",
    "+05:30:15.5",
    "+05:30:15,5",
    "+5",
    "+",
    "-",
    "+26",
    "+05:60",
    "+05:30x",
    "+05:30 ",
    "",
    " ",
    " UTC",
    "UTC ",
    "UTC\t",
    "UTC\n",
    "UTC\r",
    "UTC\x0c",
    "UTC\x0b",
    "America/New_York junk",
    "Mars/Olympus_Mons",
    "Z",
    "z",
    "1",
    "A1",
    "EST5",
    "EST5 junk",
    "EST5\tjunk",
    "EST5x",
    "EST5EDT,M3.2.0,M11.1.0",
    "EST5EDT,M3.2.0,M11.1.0 junk",
    "EST5EDT,M3.2.0,M11.1.0x",
    "EST5EDT4,M3.2.0/2,M11.1.0/2",
    "<+0530>-5:30",
    "AEST-10AEDT,M10.1.0,M4.1.0/3",
    "IST-1GMT0,M10.5.0,M3.5.0/1",
    "EST+5EDT,M3.2.0/2,M11.1.0/2",
    "Europe/London",
    "Asia/Kolkata",
]
for _input in TIME_ZONE_INPUTS:
    case("datetime_parser_parse_time_zone", parser(), _input)
for _input in ["UTC", "+05:30", "EST5", "America/New_York", "Etc/Unknown"]:
    case("datetime_parser_parse_time_zone_with", parser(), DB_NONE, _input)
    case("datetime_parser_parse_time_zone_with", parser(), BUNDLED, _input)

# ISO 8601 week dates (the printer's form round trips)
ISO_WEEK_INPUTS = [
    "2024-W24-5",
    "2024W245",
    "2024-w24-5",
    "2024w245",
    "2020-W53-1",
    "2020-W53-7",
    "2021-W53-1",
    "2026-W53-4",
    "9999-W52-5",
    "9999-W52-6",
    "9999-W52-7",
    "9999-W53-1",
    "-009999-W01-1",
    "+009999-W52-5",
    "-000001-W52-7",
    "0000-W01-1",
    "-000000-W01-1",
    "2024-W00-1",
    "2024-W54-1",
    "2024-W99-1",
    "2024-W2x-1",
    "2024-Wx4-1",
    "2024-W24-0",
    "2024-W24-8",
    "2024-W24-x",
    "2024-X24-5",
    "2024-",
    "2024",
    "202",
    "",
    "2024-W",
    "2024-W2",
    "2024-W24",
    "2024-W24-",
    "2024-W245",
    "2024W24-5",
    "2024W-24-5",
    "2024-W24-5x",
    "2024-W24-5T00",
    "2024-W24-5 ",
    "2024-W24-é",
    "2024-Wé",
    "2024-é",
    "2024-06-14",
]
for _input in ISO_WEEK_INPUTS:
    case("iso_week_date_from_str", _input)

_BOUND = BOUND
# spans and signed durations: every designator, sign, fraction; the units' bounds (the fallback spreading an hour
# or smaller unit past its bound over the smaller ones); the u64 values' limits
SPAN_INPUTS = [
    "P1Y2M3W4DT5H6M7S",
    "P1Y2M3W4DT5H6M7.123456789S",
    "p1y2m3w4dt5h6m7s",
    "P1Y",
    "P1M",
    "P1W",
    "P1D",
    "PT1H",
    "PT1M",
    "PT1S",
    "PT0S",
    "P0D",
    "PT0H0M0S",
    "PT0.0S",
    "-P1D",
    "+P1D",
    "-PT0S",
    "-PT1H30M",
    "-PT1.5S",
    "P",
    "PT",
    "-P",
    "P1",
    "P1X",
    "PT1",
    "PT1X",
    "PT1D",
    "P1H",
    "",
    "1D",
    "-",
    "+",
    "X",
    "-X",
    "P1DT",
    "P1DT1H",
    "P1DT1H1M1S",
    "PT1.5H",
    "PT1,5H",
    "PT1.H",
    "PT1.5H30M",
    "PT1.5M",
    "PT1.5S",
    "PT0.000000001S",
    "PT0.000000001H",
    "PT1.000000001H",
    "PT1.123456789S",
    "PT1.1234567891S",
    "PT1.5",
    "P1.5D",
    "P1M1Y",
    "P1D1D",
    "P1D1W",
    "PT1S1M",
    "PT1H1H",
    "PT1M1H",
    "P1DT1D",
    "P1YT",
    "P1YT1H ",
    "P1YT1Hx",
    "PT1Hé",
    "Pé",
    "é",
    "P%dY" % _BOUND["span_years"].max,
    "P%dY" % (_BOUND["span_years"].max + 1),
    "P%dM" % _BOUND["span_months"].max,
    "P%dM" % (_BOUND["span_months"].max + 1),
    "P%dW" % _BOUND["span_weeks"].max,
    "P%dW" % (_BOUND["span_weeks"].max + 1),
    "P%dD" % _BOUND["span_days"].max,
    "P%dD" % (_BOUND["span_days"].max + 1),
    "PT%dH" % _BOUND["span_hours"].max,
    "PT%dH" % (_BOUND["span_hours"].max + 1),
    "-PT%dH" % (_BOUND["span_hours"].max + 1),
    "PT%dH59M" % (_BOUND["span_hours"].max + 1),
    "PT%d.5H" % (_BOUND["span_hours"].max + 1),
    "PT%dM" % _BOUND["span_minutes"].max,
    "PT%dM" % (_BOUND["span_minutes"].max + 1),
    "PT%dS" % _BOUND["delta_seconds"].max,
    "PT%dS" % (_BOUND["delta_seconds"].max + 1),
    "-PT%dS" % (_BOUND["delta_seconds"].max + 1),
    "PT%d.5S" % _BOUND["delta_seconds"].max,
    "PT%d.5S" % (_BOUND["delta_seconds"].max + 1),
    "P19998Y19998M",
    "P19998YT1H",
    "P19999D",
    "PT19999S",
    "PT999H999M999S",
    "PT1000H",
    "PT1000S",
    "PT2562047788015215H",
    "PT2562047788015216H",
    "-PT2562047788015216H",
    "PT2562047788015215H30M7S",
    "PT2562047788015215H30M8S",
    "-PT2562047788015215H30M8S",
    "PT2562047788015215H30M7.999999999S",
    "PT2562047788015215.9H",
    "PT2562047788015215.5H",
    "PT153722867280912930M",
    "PT153722867280912931M",
    "PT153722867280912930.9M",
    # hours past the span's bound spread over the smaller units, the fraction's nanoseconds past an i64
    "PT879100127.9H",
    "PT9223372036854775807S",
    "PT9223372036854775807.999999999S",
    "PT9223372036854775808S",
    "-PT9223372036854775808S",
    "-PT9223372036854775808.5S",
    "-PT9223372036854775809S",
    "PT9223372036.854775807S",
    "PT18446744073709551615S",
    "PT18446744073709551616S",
    "P18446744073709551616Y",
    "PT99999999999999999999S",
    "PT000000000000000000001S",
    "PT0000000000000000000001S",
    "PT00000000000000000000000S",
    "P18446744073709551615D",
    "P9223372036854775807Y",
    # the printer's forms (round trips)
    "P19998Y239976M1043497W7304484DT175307616H10518456960M631107417600S",
    "-PT1H",
    "PT2562047788015215H30M7.999999999S",
    "-PT2562047788015215H30M8S",
    "P1Y2M3DT4H5M6.789S",
]
for _input in SPAN_INPUTS:
    case("span_parser_parse_span", _input)
    case("span_parser_parse_duration", _input)

# --- the oracle (oracle.py) ---

FT = "jiff::fmt::temporal::"
_CONFLICTS = {"always_offset": "AlwaysOffset", "always_time_zone": "AlwaysTimeZone", "prefer_offset": "PreferOffset"}
_CONFLICTS["reject"] = "Reject"
_DISAMBIGUATIONS = {"compatible": "Compatible", "earlier": "Earlier", "later": "Later", "reject": "Reject"}


def _rust_parser(parser):
    return (
        FT
        + "DateTimeParser::new().offset_conflict(jiff::tz::OffsetConflict::"
        + _CONFLICTS[parser["offset_conflict"]]
        + ").disambiguation(jiff::tz::Disambiguation::"
        + _DISAMBIGUATIONS[parser["disambiguation"]]
        + ")"
    )


ORACLE = {
    "datetime_parser_new": "DpOut(" + FT + "DateTimeParser::new())",
    "datetime_parser_offset_conflict": "DpOut({DP0}.offset_conflict(jiff::tz::OffsetConflict::{OC1}))",
    "datetime_parser_disambiguation": "DpOut({DP0}.disambiguation(jiff::tz::Disambiguation::{DA1}))",
    "datetime_parser_parse_date": "{DP0}.parse_date({a1})",
    "datetime_parser_parse_time": "{DP0}.parse_time({a1})",
    "datetime_parser_parse_datetime": "{DP0}.parse_datetime({a1})",
    "datetime_parser_parse_timestamp": "{DP0}.parse_timestamp({a1})",
    "date_from_str": "{a0}.parse::<jiff::civil::Date>()",
    "time_from_str": "{a0}.parse::<jiff::civil::Time>()",
    "datetime_from_str": "{a0}.parse::<jiff::civil::DateTime>()",
    "timestamp_from_str": "{a0}.parse::<jiff::Timestamp>()",
}

ORACLE_ARGS = {PARSER: ("DP", _rust_parser)}

ORACLE_ENUM_ARGS = {}

# `DpOut`: a parser's JSON from its `Debug` (fmt_temporal's `fmt_debug_field`)
ORACLE_OUT = """
struct DpOut(jiff::fmt::temporal::DateTimeParser);

fn fmt_snake(name: &str) -> String {
    let mut out = String::new();
    for (i, c) in name.chars().enumerate() {
        if c.is_ascii_uppercase() && i > 0 {
            out.push('_');
        }
        out.push(c.to_ascii_lowercase());
    }
    out
}

impl Out for DpOut {
    fn out(&self) -> String {
        let debug = format!("{:?}", self.0);
        format!(
            "{{\\"offset_conflict\\":\\"{}\\",\\"disambiguation\\":\\"{}\\"}}",
            fmt_snake(fmt_debug_field(&debug, "offset_conflict")),
            fmt_snake(fmt_debug_field(&debug, "disambiguation").trim_end_matches('}'))
        )
    }
}
"""

# --- the oracle's error texts (oracle.error_of) ---

_FIXED = {
    "expected four digit year (or leading sign for six digit year), but found end of input": (
        "temporal_expected_four_digit_year"
    ),
    "expected six digit year (because of a leading sign), but found end of input": "temporal_expected_six_digit_year",
    "year zero must be written without a sign or a positive sign, but not a negative sign": (
        "temporal_invalid_year_zero"
    ),
    "expected two digit month, but found end of input": "temporal_expected_two_digit_month",
    "expected two digit day, but found end of input": "temporal_expected_two_digit_day",
    "expected two digit hour, but found end of input": "temporal_expected_two_digit_hour",
    "expected two digit minute, but found end of input": "temporal_expected_two_digit_minute",
    "expected two digit second, but found end of input": "temporal_expected_two_digit_second",
    "failed to parse fractional seconds in time: found decimal after seconds component, but did not find any digits "
    "after decimal": "temporal_failed_fractional_second_in_time",
    "cannot parse civil date/time from string with a Zulu offset, parse as a `jiff::Timestamp` first and convert to "
    "a civil date/time instead": "temporal_civil_date_time_zulu",
    "successfully parsed date, but no time component was found": "temporal_missing_time_in_date",
    "parsed time is ambiguous with a month-day date": "temporal_ambiguous_time_month_day",
    "parsed time is ambiguous with a year-month date": "temporal_ambiguous_time_year_month",
    "failed to find time component, which is required for parsing a timestamp": "temporal_missing_time_in_timestamp",
    "failed to find offset component, which is required for parsing a timestamp": (
        "temporal_missing_offset_in_timestamp"
    ),
    "expected the start of an RFC 9557 annotation or IANA time zone component name, but found end of input instead": (
        "rfc9557_end_of_input_annotation"
    ),
    "expected an `]` after parsing an RFC 9557 annotation key and value, but found end of input instead": (
        "rfc9557_end_of_input_annotation_close"
    ),
    "expected the start of an RFC 9557 annotation key, but found end of input instead": (
        "rfc9557_end_of_input_annotation_key"
    ),
    "expected an `=` after parsing an RFC 9557 annotation key, but found end of input instead": (
        "rfc9557_end_of_input_annotation_separator"
    ),
    "expected the start of an RFC 9557 annotation value, but found end of input instead": (
        "rfc9557_end_of_input_annotation_value"
    ),
    "expected an `]` after parsing an RFC 9557 time zone annotation, but found end of input instead": (
        "rfc9557_end_of_input_tz_annotation_close"
    ),
    "expected an `=` after parsing an RFC 9557 annotation key, but found `/` instead (time zone annotations must "
    "come first)": "rfc9557_unexpected_slash_annotation_separator",
    "found unsupported RFC 9557 annotation with the critical flag (`!`) set": "rfc9557_unsupported_annotation_critical",
}
# the errors naming a byte: (prefix, suffix, variant)
_BYTES = [
    (
        "expected ASCII alphabetic byte (or underscore or period) at the start of an RFC 9557 annotation or time zone "
        "component name, but found `",
        "` instead",
        "rfc9557_unexpected_byte_annotation",
    ),
    (
        "expected an `]` after parsing an RFC 9557 annotation key and value, but found `",
        "` instead",
        "rfc9557_unexpected_byte_annotation_close",
    ),
    (
        "expected lowercase alphabetic byte (or underscore) at the start of an RFC 9557 annotation key, but found `",
        "` instead",
        "rfc9557_unexpected_byte_annotation_key",
    ),
    (
        "expected alphanumeric ASCII byte at the start of an RFC 9557 annotation value, but found `",
        "` instead",
        "rfc9557_unexpected_byte_annotation_value",
    ),
    (
        "expected an `=` after parsing an RFC 9557 annotation key, but found `",
        "` instead",
        "rfc9557_unexpected_byte_annotation_separator",
    ),
    (
        "expected an `]` after parsing an RFC 9557 time zone annotation, but found `",
        "` instead",
        "rfc9557_unexpected_byte_tz_annotation_close",
    ),
]
# the int fields' contexts
_INT = {
    "failed to parse four digit integer as year: ": "temporal_parse_year_four_digit",
    "failed to parse six digit integer as year: ": "temporal_parse_year_six_digit",
    "failed to parse two digit integer as month: ": "temporal_parse_month_two_digit",
    "failed to parse two digit integer as day: ": "temporal_parse_day_two_digit",
    "failed to parse two digit integer as hour: ": "temporal_parse_hour_two_digit",
    "failed to parse two digit integer as minute: ": "temporal_parse_minute_two_digit",
    "failed to parse two digit integer as second: ": "temporal_parse_second_two_digit",
}
_SEPARATORS = {
    "failed to parse separator after year: ": "temporal_failed_separator_after_year",
    "failed to parse separator after month: ": "temporal_failed_separator_after_month",
}
_CONVERT = "failed to convert civil datetime to timestamp with offset "


def _separator_error(text):
    if text == "expected no separator since none was found after the year, but found a `-` separator":
        return "expected_no_separator"
    if text == "expected `-` separator, but found end of input":
        return "end_of_input"
    assert text.startswith("expected `-` separator, but found `") and text.endswith("`"), text
    (byte,) = unescape(text[len("expected `-` separator, but found `") : -1])
    return {"found_byte": byte}


ORACLE.update(
    {
        "zoned_from_str": "fmt_zoned({a0}.parse::<jiff::Zoned>())",
        "datetime_parser_parse_zoned": "fmt_zoned({DP0}.parse_zoned({a1}))",
        "datetime_parser_parse_zoned_with": "fmt_zoned({DP0}.parse_zoned_with(&{DB1}, {a2}))",
        "pieces_parse": FT + "Pieces::parse({a0})",
        "datetime_parser_parse_pieces": "{DP0}.parse_pieces({a1})",
        "datetime_parser_parse_time_zone": "{DP0}.parse_time_zone({a1}).map(fmt_parsed_tz)",
        "datetime_parser_parse_time_zone_with": "{DP0}.parse_time_zone_with(&{DB1}, {a2}).map(fmt_parsed_tz)",
        "iso_week_date_from_str": "{a0}.parse::<jiff::civil::ISOWeekDate>()",
        "span_parser_parse_span": FT + "SpanParser::new().parse_span({a0})",
        "span_parser_parse_duration": FT + "SpanParser::new().parse_duration({a0})",
    }
)

# `fmt_zoned`: a parsed zoned datetime's JSON (tzdb.py's `tzdb_zoned`, a fixed offset's zone as itself);
# `fmt_parsed_tz`: a parsed zone's (a POSIX zone through its printed text)
ORACLE_OUT += """
fn fmt_zoned(z: Result<jiff::Zoned, jiff::Error>) -> Result<TzdbZoned, jiff::Error> {
    let z = z?;
    if z.time_zone().iana_name().is_none() {
        let json = tz_simple(z.time_zone());
        return Ok(TzdbZoned(z, json));
    }
    tzdb_zoned(Ok(z))
}

fn fmt_parsed_tz(tz: jiff::tz::TimeZone) -> TzOut {
    if tz.iana_name().is_none() && tz.to_fixed_offset().is_err() {
        let text = jiff::fmt::temporal::DateTimePrinter::new().time_zone_to_string(&tz).unwrap();
        return tz_posix_out(&text).unwrap();
    }
    fmt_tz(tz)
}
"""

# the zones the parsed zoned datetimes and time zones find have their fat data in tzdb.py's oracle
for _input in INPUTS + ZONED_INPUTS + TIME_ZONE_INPUTS:
    for _name in re.findall(r"\[!?([A-Za-z_][^\]=]*)\]", _input) + ([_input] if _input in TIME_ZONE_INPUTS else []):
        _fixture_found = tzdb._fixture(_name)
        assert _fixture_found is None or _fixture_found[0] in tzdb._FOUND, _name

_FIXED.update(
    {
        "an empty string is not a valid time zone": "temporal_empty_time_zone",
        "failed to find time zone annotation in square brackets, which is required for parsing a zoned datetime": (
            "temporal_missing_time_zone_annotation"
        ),
        "expected two digit week number, but found end of input": "temporal_expected_two_digit_week_number",
        "expected one digit weekday, but found end of input": "temporal_expected_one_digit_weekday",
        "expected to find date unit designator suffix (`Y`, `M`, `W` or `D`), but found end of input": (
            "temporal_expected_date_designator_found_end_of_input"
        ),
        "expected to find duration beginning with `P` or `p`, but found end of input": (
            "temporal_expected_duration_designator_found_end_of_input"
        ),
        "parsing ISO 8601 duration in this context requires that the duration contain a time component and no "
        "components of days or greater": "temporal_expected_time_designator",
        "expected to find time unit designator suffix (`H`, `M` or `S`), but found end of input": (
            "temporal_expected_time_designator_found_end_of_input"
        ),
        "found a time designator (`T` or `t`) in an ISO 8601 duration string, but did not find any time units": (
            "temporal_expected_time_units"
        ),
    }
)
_BYTES += [
    (
        "expected to find date unit designator suffix (`Y`, `M`, `W` or `D`), but found `",
        "` instead",
        "temporal_expected_date_designator_found_byte",
    ),
    (
        "expected to find duration beginning with `P` or `p`, but found `",
        "` instead",
        "temporal_expected_duration_designator_found_byte",
    ),
    (
        "expected to find time unit designator suffix (`H`, `M` or `S`), but found `",
        "` instead",
        "temporal_expected_time_designator_found_byte",
    ),
]
_INT.update(
    {
        "failed to parse two digit integer as week number: ": "temporal_parse_week_number_two_digit",
        "failed to parse one digit integer as weekday: ": "temporal_parse_weekday_one_digit",
    }
)
_SEPARATORS["failed to parse separator after week number: "] = "temporal_failed_separator_after_week_number"
_WEEK_PREFIX = "failed to parse week number prefix in date: expected `W` or `w`, but found "
_WEEK_DATE = "parsed week date is not valid: "
_TZDB_LOOKUP = "parsed apparent IANA time zone identifier, but the tzdb lookup failed: "


def _part2_error(text):
    """The `[variant, payload]` of the errors whose payloads part 2's parsing builds (a week date's, the tzdb
    lookup's), or None."""
    from .oracle import error_of

    if text.startswith(_WEEK_PREFIX):
        rest = text[len(_WEEK_PREFIX) :]
        if rest == "end of input":
            return ["temporal_failed_week_number_prefix_in_date", "end_of_input"]
        assert rest.startswith("`") and rest.endswith("` instead"), text
        return ["temporal_failed_week_number_prefix_in_date", {"found_byte": byte_of(rest[1 : -len("` instead")])}]
    if text.startswith(_WEEK_DATE):
        cause = error_of(text[len(_WEEK_DATE) :])
        assert cause[0] == "bounds", text
        return ["temporal_invalid_week_date", cause[1]]
    if text.startswith(_TZDB_LOOKUP):
        cause = error_of(text[len(_TZDB_LOOKUP) :])[0]
        assert cause in ("tz_db_failed_time_zone", "tz_db_no_database_configured"), text
        return ["temporal_failed_tzdb_lookup", None]
    return None


def oracle_error(text):
    """The `[variant, payload]` of a temporal or RFC 9557 parse error's text, or None for another error's."""
    from .oracle import _offset_of, error_of

    if text in _FIXED:
        return [_FIXED[text], None]
    found = _part2_error(text)
    if found is not None:
        return found
    for prefix, suffix, variant in _BYTES:
        if text.startswith(prefix) and text.endswith(suffix) and len(text) > len(prefix) + len(suffix):
            (byte,) = unescape(text[len(prefix) : -len(suffix)])
            return [variant, byte]
    for prefix, variant in _INT.items():
        if text.startswith(prefix):
            return [variant, int_error_of(text[len(prefix) :])]
    for prefix, variant in _SEPARATORS.items():
        if text.startswith(prefix):
            return [variant, _separator_error(text[len(prefix) :])]
    if text.startswith("parsed date is not valid: "):
        cause = error_of(text[len("parsed date is not valid: ") :])
        assert cause[0] == "date_invalid_day", text
        return ["temporal_invalid_date", cause[1]]
    if text.startswith(_CONVERT):
        return ["temporal_convert_date_time_to_timestamp", _offset_of(text[len(_CONVERT) : text.index(": ")])]
    return None
