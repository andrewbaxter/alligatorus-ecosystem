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
- Order as jiff's: the parse, then the unparsed input (`fmt_into_full`, fmt_util.py), then the conversion (a Zulu
  offset for a civil value, the timestamp's missing time or offset, `Offset::to_timestamp`).

Errors: jiff's `fmt::temporal::Error` (`temporal_<kind>`) and `fmt::rfc9557::Error` (`rfc9557_<kind>`); the offset's
and the fraction's are fmt_util.py's. The int fields' contexts (`ParseMonthTwoDigit`, ...) carry the cause
(`fmt_int_error`), the separators' contexts theirs (`temporal_separator_error`); `InvalidDate` carries `Date::new`'s
error's year and month (its only error once the fields are within their bounds: the day past the month's last);
`ConvertDateTimeToTimestamp` the offset; `FailedFractionalSecondInTime`'s cause is always the missing digits.
Not reachable on these paths (so not ported): `InvalidMonthDay`/`InvalidYearMonth` (only inside the ambiguity
checks, which keep whether they succeed)."""

from .civil import DATE, TIME
from .fmt_temporal import ANNOTATION
from .fmt_util import O_PARSED_OFFSET_KIND, int_error_of, unescape, zfield, zseparator
from .spec import BOUND, Case, enum, error, option, struct
from .tz import CONFLICT, DISAMBIGUATION
from .zicc_lang import zfn

PARSER = struct("datetime_parser", ("offset_conflict", CONFLICT), ("disambiguation", DISAMBIGUATION))
O_TIME = option(TIME)
O_ANNOTATION = option(ANNOTATION)
PARSED_DATE = struct("temporal_parsed_date", ("date", DATE), ("pos", "i64"))
PARSED_TIME = struct("temporal_parsed_time", ("time", TIME), ("extended", "bool"), ("pos", "i64"))
PARSED_CIVIL_TIME = struct("temporal_parsed_civil_time", ("time", TIME), ("pos", "i64"))
PARSED_DATETIME = struct(
    "temporal_parsed_datetime",
    ("date", DATE),
    ("time", O_TIME),
    ("offset", O_PARSED_OFFSET_KIND),
    ("time_zone", O_ANNOTATION),
    ("pos", "i64"),
)
PARSED_ANNOTATIONS = struct("rfc9557_parsed_annotations", ("time_zone", O_ANNOTATION), ("pos", "i64"))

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


def Z(body, **subs):
    """A zicc_lang body with its `@name@` placeholders replaced (no brace doubling as in an f-string)."""
    for k, v in subs.items():
        body = body.replace("@" + k + "@", v)
    assert "@" not in body, body
    return body


def _offset_parser(zulu, subminute):
    """The struct literal of an offset parser (jiff's `offset::Parser::new()`, its Zulu and subminute set)."""
    t = lambda b: "true" if b else "false"  # noqa: E731
    return (
        "fmt_offset_parser{zulu: "
        + t(zulu)
        + ", require_minute: false, require_second: false, subminute: "
        + t(subminute)
        + ", subsecond: true, colon: fmt_offset_colon::optional}"
    )


# the datetime's offset (`parse_offset`), the time zone annotation's
DATETIME_OFFSET = _offset_parser(True, True)
ANNOTATION_OFFSET = _offset_parser(False, False)

LEN = "let len = text_len(input);"


def _byte_is(b, chars):
    return "(" + " || ".join(b + " == '" + ch + "'" for ch in chars) + ")"


def _in(b, lo, hi):
    return "(" + b + " >= '" + lo + "' && " + b + " <= '" + hi + "')"


def _any(b, chars, ranges):
    """A bool: the byte `b` is one of `chars` or within one of the ranges (two-character strings)."""
    return "(" + " || ".join([_byte_is(b, chars)] + [_in(b, r[0], r[1]) for r in ranges]) + ")"


# --- the int fields (`parse_year`, `parse_month`, ...) ---


def _field_fn(name, n, bound, eoi, variant, after=""):
    """A field's step: `n` digits within the bound `bound` (spec.BOUNDS; or (min, max)), then `after`."""
    lo, hi = (BOUND[bound].min, BOUND[bound].max) if isinstance(bound, str) else bound
    zfn(
        name + "(input: text, pos: i64) -> fmt_parsed_int !",
        Z(
            "@LEN@ let p = pos; @FIELD@ @AFTER@ return fmt_parsed_int{value: v, pos: p};",
            LEN=LEN,
            FIELD=zfield("v", n, lo, hi, "fail " + eoi + ";", lambda e: "fail " + variant + "(" + e + ");"),
            AFTER=after,
        ),
    )


_field_fn("temporal_parse_month", 2, "month", "temporal_expected_two_digit_month", "temporal_parse_month_two_digit")
_field_fn("temporal_parse_day", 2, "day", "temporal_expected_two_digit_day", "temporal_parse_day_two_digit")
_field_fn("temporal_parse_hour", 2, "hour", "temporal_expected_two_digit_hour", "temporal_parse_hour_two_digit")
_field_fn("temporal_parse_minute", 2, "minute", "temporal_expected_two_digit_minute", "temporal_parse_minute_two_digit")
# a leap second (60) is the last second
_field_fn(
    "temporal_parse_second",
    2,
    # jiff's `LeapSecond`
    (0, 60),
    "temporal_expected_two_digit_second",
    "temporal_parse_second_two_digit",
    after="if (v == 60) { v = 59; }",
)

_YEAR = BOUND["year"]
zfn(
    "temporal_parse_year(input: text, pos: i64) -> fmt_parsed_int !",
    Z(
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
        LEN=LEN,
        SIGNED=_byte_is("text_byte(input, p)", "+-"),
        SIX=zfield(
            "v",
            6,
            _YEAR.min,
            _YEAR.max,
            "fail temporal_expected_six_digit_year;",
            lambda e: "fail temporal_parse_year_six_digit(" + e + ");",
        ),
        FOUR=zfield(
            "v",
            4,
            _YEAR.min,
            _YEAR.max,
            "fail temporal_expected_four_digit_year;",
            lambda e: "fail temporal_parse_year_four_digit(" + e + ");",
        ),
    ),
)


def _date_separator(variant):
    """`parse_date_separator` in the context `variant`: basic (the bool local `extended` false), no `-`; extended,
    a `-`, skipped."""
    return Z(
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


zfn(
    "temporal_parse_date_spec(input: text, pos: i64) -> temporal_parsed_date !",
    Z(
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
        LEN=LEN,
        SEP_YEAR=_date_separator("temporal_failed_separator_after_year"),
        SEP_MONTH=_date_separator("temporal_failed_separator_after_month"),
    ),
)


def _time(h, m, s, ns):
    return "time{hour: " + h + ", minute: " + m + ", second: " + s + ", subsec_nanosecond: " + ns + "}"


zfn(
    "temporal_parse_time_spec(input: text, pos: i64) -> temporal_parsed_time !",
    Z(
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
        LEN=LEN,
        SEP_MINUTE=zseparator("has_minute"),
        SEP_SECOND=zseparator("has_second"),
        H=_time("h", "0i8", "0i8", "0i32"),
        HM=_time("h", "m", "0i8", "0i32"),
        HMS=_time("h", "m", "wrap(se.value, i8)", "ns"),
    ),
)

# --- RFC 9557 annotations (rfc9557.rs `Parser`) ---

zfn(
    "rfc9557_tz_annotation_close(input: text, pos: i64) -> i64 !",
    """
    // `parse_tz_annotation_close`: the `]` closing the time zone annotation
    if (pos >= text_len(input)) { fail rfc9557_end_of_input_tz_annotation_close; }
    let b = text_byte(input, pos);
    if (b != ']') { fail rfc9557_unexpected_byte_tz_annotation_close(b); }
    return pos + 1;
    """,
)

zfn(
    "rfc9557_parse_iana_component(input: text, pos: i64) -> i64 !",
    Z(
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
        LEN=LEN,
        LEAD=_byte_is("b", "_.") + " || " + _in("b", "A", "Z") + " || " + _in("b", "a", "z"),
        REST=_any("text_byte(input, p)", "_.+-", ["09", "AZ", "az"]),
    ),
)

zfn(
    "rfc9557_parse_annotation_value(input: text, pos: i64) -> i64 !",
    Z(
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
        LEN=LEN,
        ALNUM_B=" || ".join(_in("b", lo, hi) for lo, hi in ["09", "AZ", "az"]),
        ALNUM_P="(" + " || ".join(_in("text_byte(input, p)", lo, hi) for lo, hi in ["09", "AZ", "az"]) + ")",
    ),
)

zfn(
    "rfc9557_parse_annotation(input: text, pos: i64) -> i64 !",
    Z(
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
        LEN=LEN,
        KEY_LEAD=_in("k", "a", "z"),
        KEY_REST=_any("text_byte(input, p)", "_-", ["09", "az"]),
    ),
)

zfn(
    "rfc9557_parse_time_zone_annotation(input: text, pos: i64) -> rfc9557_parsed_annotations !",
    Z(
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
        LEN=LEN,
        OFFSET=ANNOTATION_OFFSET,
    ),
)

zfn(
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

zfn(
    "temporal_parse_datetime(input: text, pos: i64) -> temporal_parsed_datetime !",
    Z(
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
        LEN=LEN,
        OFFSET=DATETIME_OFFSET,
    ),
)

zfn(
    "temporal_offset_is_zulu(kind: option_fmt_parsed_offset_kind) -> bool",
    """
    // `offset.map_or(false, |o| o.is_zulu())`
    let zulu = false;
    match kind as k { some => { match k as z { zulu => { zulu = true; }, numeric => { } } }, none => { } }
    return zulu;
    """,
)

zfn(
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

zfn(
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

zfn(
    "temporal_parse_time(input: text, pos: i64) -> temporal_parsed_civil_time !",
    Z(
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
        LEN=LEN,
        OFFSET=DATETIME_OFFSET,
    ),
)

# --- the parser (jiff's public `DateTimeParser`) and the `FromStr` forms ---

zfn(
    "datetime_parser_new() -> datetime_parser",
    """
    // `DateTimeParser::new()`
    return datetime_parser{offset_conflict: offset_conflict::reject, disambiguation: disambiguation::compatible};
    """,
)

zfn(
    "datetime_parser_offset_conflict(parser: datetime_parser, strategy: offset_conflict) -> datetime_parser",
    """
    return datetime_parser{offset_conflict: strategy, disambiguation: parser.disambiguation};
    """,
)

zfn(
    "datetime_parser_disambiguation(parser: datetime_parser, strategy: disambiguation) -> datetime_parser",
    """
    return datetime_parser{offset_conflict: parser.offset_conflict, disambiguation: strategy};
    """,
)

INTO_FULL = "if (r.pos != text_len(input)) { fail fmt_into_full(text_len(input) - r.pos); }"
NOT_ZULU = "if (temporal_offset_is_zulu(r.offset)) { fail temporal_civil_date_time_zulu; }"

zfn(
    "datetime_parser_parse_date(parser: datetime_parser, input: text) -> date !",
    Z(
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

zfn(
    "datetime_parser_parse_datetime(parser: datetime_parser, input: text) -> datetime !",
    Z(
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

zfn(
    "datetime_parser_parse_time(parser: datetime_parser, input: text) -> time !",
    Z(
        """
        // `parse_time`
        let r = temporal_parse_time(input, 0);
        @INTO_FULL@
        return r.time;
        """,
        INTO_FULL=INTO_FULL,
    ),
)

zfn(
    "datetime_parser_parse_timestamp(parser: datetime_parser, input: text) -> timestamp !",
    Z(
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

for _ty in ["date", "time", "datetime", "timestamp"]:
    zfn(
        _ty + "_from_str(input: text) -> " + _ty + " !",
        "// `" + _ty + "::from_str`: the default parser's\n"
        "return datetime_parser_parse_" + _ty + "(datetime_parser_new(), input);",
    )

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


def parser(conflict="reject", disambiguation="compatible"):
    return {"offset_conflict": conflict, "disambiguation": disambiguation}


case("datetime_parser_new")
for _c in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
    case("datetime_parser_offset_conflict", parser("prefer_offset", "later"), _c)
for _d in ["compatible", "earlier", "later", "reject"]:
    case("datetime_parser_disambiguation", parser("always_offset", "reject"), _d)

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

for _i in INPUTS:
    for _ty in ["date", "time", "datetime", "timestamp"]:
        case(_ty + "_from_str", _i)
for _i in ["2024-06-14T12:30:45+05:30[America/New_York]", "2024-06-14T12:30Z", "12:30", "2024-06-14x"]:
    for _ty in ["date", "time", "datetime", "timestamp"]:
        case("datetime_parser_parse_" + _ty, parser("always_offset", "later"), _i)

# --- the oracle (oracle.py) ---

FT = "jiff::fmt::temporal::"
_CONFLICTS = {"always_offset": "AlwaysOffset", "always_time_zone": "AlwaysTimeZone", "prefer_offset": "PreferOffset"}
_CONFLICTS["reject"] = "Reject"
_DISAMBIGUATIONS = {"compatible": "Compatible", "earlier": "Earlier", "later": "Later", "reject": "Reject"}


def _rust_parser(p):
    return (
        FT
        + "DateTimeParser::new().offset_conflict(jiff::tz::OffsetConflict::"
        + _CONFLICTS[p["offset_conflict"]]
        + ").disambiguation(jiff::tz::Disambiguation::"
        + _DISAMBIGUATIONS[p["disambiguation"]]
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
    (b,) = unescape(text[len("expected `-` separator, but found `") : -1])
    return {"found_byte": b}


def oracle_error(text):
    """The `[variant, payload]` of a temporal or RFC 9557 parse error's text, or None for another error's."""
    from .oracle import _offset_of, error_of

    if text in _FIXED:
        return [_FIXED[text], None]
    for prefix, suffix, variant in _BYTES:
        if text.startswith(prefix) and text.endswith(suffix) and len(text) > len(prefix) + len(suffix):
            (b,) = unescape(text[len(prefix) : -len(suffix)])
            return [variant, b]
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
