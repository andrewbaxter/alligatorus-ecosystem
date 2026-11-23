"""The strptime parser (jiff fmt/strtime/parse.rs and the parse side of fmt/strtime/mod.rs): `BrokenDownTime::parse`,
`parse_prefix`, the module's `parse`, `to_zoned`/`to_zoned_with` and the types' `strptime`.

- `broken_down_time_parse(fmt, input)` (also `strtime_parse`, the module's `parse`) is jiff's `parse_mono`: the
  format's items in order over the input (`strptime_parser_parse`, jiff's `Parser::parse`), then the whole input
  consumed (`strptime_unconsumed`, the count of the bytes left). `broken_down_time_parse_prefix` gives the broken down
  time and the count of the input bytes parsed (`strptime_step`: jiff's `(BrokenDownTime, usize)`).
- One directive is `strptime_directive` (the composites `%D`, `%F`, `%R`, `%T` as jiff's nested parsers over their
  fixed formats: each directive's non-empty input check, then its parse, each literal matched) over
  `strptime_simple` (every other directive); a numeric directive is `strptime_directive_<field>` over
  `strptime_number` (jiff's `Extension::parse_number`: whitespace skipped, the zero padding of the flag and width,
  at most the larger of the default width and the padding in digits). The extension is fmt_strtime's
  `strtime_extension_parse` (jiff's `parse_extension` and the dispatch's checks: the directive known, `%Q`'s colons,
  `%.f`), with `%q` (a printer's directive alone) an unknown one. Fields are set by fmt_strtime's setters, so an
  hour and a meridiem adjust each other as jiff's `set_hour`/`set_meridiem` do.
- `broken_down_time_to_zoned_with(tm, db)` is jiff's `to_zoned_with`: the timestamp in the unknown time zone, the
  offset's fixed zone, the IANA name's zone (from `db`; `broken_down_time_to_zoned` with `tz_db()`), and with both
  the zone's offset checked against the parsed one (`OffsetConflict::Reject`).
- `date_strptime`, `time_strptime`, `datetime_strptime`, `timestamp_strptime`, `zoned_strptime`: the parse then the
  conversion (`to_date`, ...).

Errors: jiff's `FailedStrptime`, `DirectiveFailure` and `DirectiveFailureDot` contexts return the error they wrap
(the directive's own errors tell the fields apart). A numeric field's context (`ParseDay`, ...: `strptime_parse_<x>`)
carries the cause (`strptime_number_error`: no digits, an i64 overflow, or the field's range: jiff's bounds error,
`Timestamp::from_second`'s for `%s`, and the weekday number past an i8, which jiff reports bare). `UnknownMonthName`
and `UnknownWeekdayAbbreviation` (`%B`, `%A`) drop the list of choices they wrap. The format's errors are
fmt_strtime's `strftime_<kind>`; the offset directives' are fmt_util's offset parser's. `RequiredDateTimeForZoned` and
`RangeTimestamp` return the error they wrap. Not produced, as jiff can't on these paths: `ParseFractionalSeconds`
(nine digits always fit) and `NotAllowedAlloc` (the port allocates)."""

import re

from .civil import WEEKDAYS
from .fmt_strtime import BROKEN_DOWN_TIME, MONTH_FULL, WEEKDAY_FULL, _between, broken_down_time
from .fmt_util import byte_of, unescape
from .offset import OFFSET
from .spec import UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, enum, error, struct
from .spec import case_timestamp, case_utc
from .tzdb import BUNDLED, NONE
from .zicc_lang import zicc_function
from .zoned import NEW_YORK, zoned

# the parser's state after a step: the broken down time and the input position (also `parse_prefix`'s result)
struct("strptime_step", ("tm", BROKEN_DOWN_TIME), ("pos", "i64"))
NUMBER_ERROR = enum("strptime_number_error", "no_digits_found", "too_big", "range")
enum("strptime_number_result", ("parsed", "fmt_parsed_int"), "no_digits_found", "too_big")
LITERAL_MISMATCH = struct("strptime_literal_mismatch", ("expected", "i32"), ("got", "i32"))
OFFSET_MISMATCH = struct("strtime_offset_mismatch", ("parsed", OFFSET), ("got", OFFSET))

# --- errors (jiff's error/fmt/strtime.rs `ParseError`, and `Error`'s parse-side variants) ---

for _name in [
    "expected_am_pm",
    "expected_am_pm_too_short",
    "expected_iana_tz",
    "expected_iana_tz_end_of_input",
    "expected_month_abbreviation",
    "expected_month_abbreviation_too_short",
    "expected_weekday_abbreviation",
    "expected_weekday_abbreviation_too_short",
    "expected_fractional_digit",
    "not_allowed_locale_clock_time",
    "not_allowed_locale_date",
    "not_allowed_locale_date_and_time",
    "not_allowed_locale_twelve_hour_clock_time",
    "not_allowed_time_zone_abbreviation",
    "unknown_month_name",
    "unknown_weekday_abbreviation",
]:
    error("strptime_" + _name)
error("strptime_expected_match_literal_byte", LITERAL_MISMATCH)
error("strptime_expected_match_literal_end_of_input", "i32")
error("strptime_expected_non_empty", "i32")
# jiff's `UnconsumedStrptime`: the count of the input bytes left
error("strptime_unconsumed", "i64")
error("strtime_mismatch_offset", OFFSET_MISMATCH)
error("strtime_zoned_offset_or_tz")

# --- small helpers ---

zicc_function(
    "strptime_is_space(b: i32) -> bool",
    """
    // Rust's `u8::is_ascii_whitespace`
    return b == ' ' || b == '\\t' || b == '\\n' || b == 12 || b == '\\r';
    """,
)

zicc_function(
    "strptime_lower(b: i32) -> i32",
    """
    // Rust's `u8::to_ascii_lowercase`
    if (b >= 'A' && b <= 'Z') { return b + 32i32; }
    return b;
    """,
)

zicc_function(
    "strptime_is_iana_char(b: i32) -> bool",
    """
    return b == '_' || b == '.' || b == '+' || b == '-' || (b >= '0' && b <= '9') || (b >= 'A' && b <= 'Z')
        || (b >= 'a' && b <= 'z');
    """,
)

zicc_function(
    "strptime_skip_space(input: text, pos: i64) -> i64",
    """
    // zero or more ASCII whitespace bytes from `pos`: the position after them
    let len = text_len(input);
    let p = pos;
    while ws (p < len && strptime_is_space(text_byte(input, p))) { p = p + 1; }
    return p;
    """,
)

zicc_function(
    "strptime_literal(input: text, pos: i64, expected: i32) -> i64 !",
    """
    // jiff's `parse_literal`: a whitespace byte of the format matches any whitespace (none too), another byte itself
    if (strptime_is_space(expected)) { return strptime_skip_space(input, pos); }
    if (pos >= text_len(input)) { fail strptime_expected_match_literal_end_of_input(expected); }
    let got = text_byte(input, pos);
    if (got != expected) {
        fail strptime_expected_match_literal_byte(strptime_literal_mismatch{expected: expected, got: got});
    }
    return pos + 1;
    """,
)

zicc_function(
    "strptime_number(ext: strtime_extension, width: i64, flag: strtime_flag, input: text, pos: i64) "
    "-> strptime_number_result",
    """
    // jiff's `Extension::parse_number` (the default width `width` and flag `flag`)
    let f = match ext.flag as x { some => x, none => flag };
    let given = match ext.width as w { some => wrap(w, i64), none => width };
    let pad = match f as g { pad_space => 0, no_pad => 0, pad_zero => given, uppercase => given, swapcase => given };
    let most = width;
    if (pad > most) { most = pad; }
    let len = text_len(input);
    let start = strptime_skip_space(input, pos);
    let p = start;
    while zeros (p - start < pad && p < len && text_byte(input, p) == '0') { p = p + 1; }
    let n = 0;
    while digits (p - start < most && p < len && text_byte(input, p) >= '0' && text_byte(input, p) <= '9') {
        let d = wrap(text_byte(input, p) - '0', i64);
        if (n > (9223372036854775807 - d) / 10) { return strptime_number_result::too_big; }
        n = n * 10 + d;
        p = p + 1;
    }
    if (p == start) { return strptime_number_result::no_digits_found; }
    return strptime_number_result::parsed(fmt_parsed_int{value: n, pos: p});
    """,
)

# --- the numeric directives ---

# (function suffix, error variant suffix, default width, default flag, signed, checked value, lo, hi, the new
# broken down time (over `tm`, `n`, `sign`))
_NUMERIC = [
    ("day", "day", 2, "pad_zero", False, "n", 1, 31, "broken_down_time_set_day(tm, some(option_i8, wrap(n, i8)))"),
    (
        "day_of_year",
        "day_of_year",
        3,
        "pad_zero",
        False,
        "n",
        1,
        366,
        "broken_down_time_set_day_of_year(tm, some(option_i16, wrap(n, i16)))",
    ),
    ("hour24", "hour", 2, "pad_zero", False, "n", 0, 23, "broken_down_time_set_hour(tm, some(option_i8, wrap(n, i8)))"),
    ("hour12", "hour", 2, "pad_zero", False, "n", 1, 12, "broken_down_time_set_hour(tm, some(option_i8, wrap(n, i8)))"),
    (
        "minute",
        "minute",
        2,
        "pad_zero",
        False,
        "n",
        0,
        59,
        "broken_down_time_set_minute(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "second",
        "second",
        2,
        "pad_zero",
        False,
        "n",
        0,
        59,
        "broken_down_time_set_second(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "month",
        "month",
        2,
        "pad_zero",
        False,
        "n",
        1,
        12,
        "broken_down_time_set_month(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "week_sun",
        "sunday_week_number",
        2,
        "pad_zero",
        False,
        "n",
        0,
        53,
        "broken_down_time_set_sunday_based_week(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "week_mon",
        "monday_week_number",
        2,
        "pad_zero",
        False,
        "n",
        0,
        53,
        "broken_down_time_set_monday_based_week(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "week_iso",
        "iso_week_number",
        2,
        "pad_zero",
        False,
        "n",
        1,
        53,
        "broken_down_time_set_iso_week(tm, some(option_i8, wrap(n, i8)))",
    ),
    (
        "weekday_mon",
        "weekday_number",
        1,
        "no_pad",
        False,
        "n",
        1,
        7,
        "broken_down_time_set_weekday(tm, some(option_weekday, weekday_from_monday_one(wrap(n, i8))))",
    ),
    (
        "weekday_sun",
        "weekday_number",
        1,
        "no_pad",
        False,
        "n",
        0,
        6,
        "broken_down_time_set_weekday(tm, some(option_weekday, weekday_from_sunday_zero(wrap(n, i8))))",
    ),
    (
        "year",
        "year",
        4,
        "pad_zero",
        True,
        "sign * n",
        -9999,
        9999,
        "broken_down_time_set_year(tm, some(option_i16, wrap(sign * n, i16)))",
    ),
    (
        "year2",
        "year_two_digit",
        2,
        "pad_zero",
        False,
        "n",
        0,
        99,
        "broken_down_time_set_year(tm, some(option_i16, wrap(n <= 68 ? n + 2000 : n + 1900, i16)))",
    ),
    (
        "century",
        "century",
        2,
        "no_pad",
        True,
        "n",
        0,
        99,
        "broken_down_time_set_year(tm, some(option_i16, wrap(sign * n * 100, i16)))",
    ),
    (
        "iso_week_year",
        "iso_week_year",
        4,
        "pad_zero",
        True,
        "sign * n",
        -9999,
        9999,
        "broken_down_time_set_iso_week_year(tm, some(option_i16, wrap(sign * n, i16)))",
    ),
    (
        "iso_week_year2",
        "iso_week_year_two_digit",
        2,
        "pad_zero",
        False,
        "n",
        0,
        99,
        "broken_down_time_set_iso_week_year(tm, some(option_i16, wrap(n <= 68 ? n + 2000 : n + 1900, i16)))",
    ),
    (
        "timestamp",
        "timestamp",
        19,
        "pad_space",
        True,
        "sign * n",
        UNIX_EPOCH_SECONDS_MIN,
        UNIX_EPOCH_SECONDS_MAX,
        "broken_down_time_set_timestamp(tm, some(option_timestamp, timestamp_from_second(sign * n)))",
    ),
]
for _variant in dict.fromkeys(entry[1] for entry in _NUMERIC):
    error("strptime_parse_" + _variant, NUMBER_ERROR)
for _name, _variant, _width, _flag, _signed, _checked, _low, _high, _set in _NUMERIC:
    _error = "strptime_parse_" + _variant
    _sign = (
        """
    if (p < len && text_byte(input, p) == '-') { sign = -1; p = p + 1; }
    else if (p < len && text_byte(input, p) == '+') { p = p + 1; }
    """
        if _signed
        else ""
    )
    # `%S` takes 60 as 59 (jiff has no leap seconds)
    _leap = "if (n == 60) { n = 59; }" if _name == "second" else ""
    zicc_function(
        f"strptime_directive_{_name}(tm: broken_down_time, input: text, pos: i64, ext: strtime_extension) "
        "-> strptime_step !",
        f"""
    let len = text_len(input);
    let p = pos;
    let sign = 1;
    {_sign}
    let n = 0;
    match strptime_number(ext, {_width}, strtime_flag::{_flag}, input, p) as r {{
        parsed => {{ n = r.value; p = r.pos; }},
        no_digits_found => {{ fail {_error}(strptime_number_error::no_digits_found); }},
        too_big => {{ fail {_error}(strptime_number_error::too_big); }},
    }}
    {_leap}
    if ({_checked} < {_low} || {_checked} > {_high}) {{ fail {_error}(strptime_number_error::range); }}
    return strptime_step{{tm: {_set}, pos: p}};
    """,
    )

# --- the other directives ---

zicc_function(
    "strptime_fraction(tm: broken_down_time, input: text, pos: i64) -> strptime_step !",
    """
    // jiff's `parse_fractional` (`%f`, `%N`): one to nine digits as nanoseconds (no whitespace skipped)
    let len = text_len(input);
    let p = pos;
    while digits (p - pos < 9 && p < len && text_byte(input, p) >= '0' && text_byte(input, p) <= '9') { p = p + 1; }
    if (p == pos) { fail strptime_expected_fractional_digit; }
    let n = fmt_fraction(input, pos, p);
    return strptime_step{tm: broken_down_time_set_subsec_nanosecond(tm, some(option_i32, n)), pos: p};
    """,
)

zicc_function(
    "strptime_ampm(tm: broken_down_time, input: text, pos: i64) -> strptime_step !",
    """
    // jiff's `parse_ampm` (`%p`, `%P`): `AM` or `PM` in any case
    if (pos + 2 > text_len(input)) { fail strptime_expected_am_pm_too_short; }
    let a = strptime_lower(text_byte(input, pos));
    if (strptime_lower(text_byte(input, pos + 1)) != 'm' || (a != 'a' && a != 'p')) { fail strptime_expected_am_pm; }
    let m = a == 'a' ? meridiem::am : meridiem::pm;
    return strptime_step{tm: broken_down_time_set_meridiem(tm, some(option_meridiem, m)), pos: pos + 2};
    """,
)


def _matches(word, at):
    """A zicc_lang bool: the input from `at` starts with the ASCII `word` (lowercase) in any case."""
    return " && ".join(
        "strptime_lower(text_byte(input, {} + {})) == '{}'".format(at, i, character) for i, character in enumerate(word)
    )


def _abbreviation(name, words, too_short, expected, result):
    """jiff's `parse_weekday_abbrev` / `parse_month_name_abbrev`: three bytes, one of `words` in any case."""
    chain = " else ".join(
        "if ({}) {{ i = {}; }}".format(_matches(word, "pos"), index) for index, word in enumerate(words)
    )
    zicc_function(
        f"strptime_{name}(tm: broken_down_time, input: text, pos: i64) -> strptime_step !",
        f"""
    if (pos + 3 > text_len(input)) {{ fail {too_short}; }}
    let i = -1;
    {chain}
    if (i < 0) {{ fail {expected}; }}
    return strptime_step{{tm: {result}, pos: pos + 3}};
    """,
    )


def _choice(name, words, unknown, result):
    """jiff's `parse_choice`: the first of `words` the input starts with, in any case."""
    chain = " else ".join(
        "if (pos + {} <= len && {}) {{ i = {}; p = pos + {}; }}".format(
            len(word), _matches(word, "pos"), index, len(word)
        )
        for index, word in enumerate(words)
    )
    zicc_function(
        f"strptime_{name}(tm: broken_down_time, input: text, pos: i64) -> strptime_step !",
        f"""
    let len = text_len(input);
    let i = -1;
    let p = pos;
    {chain}
    if (i < 0) {{ fail {unknown}; }}
    return strptime_step{{tm: {result}, pos: p}};
    """,
    )


_WEEKDAY_SET = "broken_down_time_set_weekday(tm, some(option_weekday, weekday_from_sunday_zero(wrap(i, i8))))"
_MONTH_SET = "broken_down_time_set_month(tm, some(option_i8, wrap(i + 1, i8)))"
# jiff's weekday order from Sunday
_SUNDAY_FIRST = [WEEKDAYS[6]] + WEEKDAYS[:6]
_abbreviation(
    "weekday_abbrev",
    [weekday[:3] for weekday in _SUNDAY_FIRST],
    "strptime_expected_weekday_abbreviation_too_short",
    "strptime_expected_weekday_abbreviation",
    _WEEKDAY_SET,
)
_abbreviation(
    "month_abbrev",
    [month[:3].lower() for month in MONTH_FULL],
    "strptime_expected_month_abbreviation_too_short",
    "strptime_expected_month_abbreviation",
    _MONTH_SET,
)
_choice(
    "weekday_full",
    [WEEKDAY_FULL[weekday].lower() for weekday in _SUNDAY_FIRST],
    "strptime_unknown_weekday_abbreviation",
    _WEEKDAY_SET,
)
_choice("month_full", [month.lower() for month in MONTH_FULL], "strptime_unknown_month_name", _MONTH_SET)

zicc_function(
    "strptime_iana(tm: broken_down_time, input: text, pos: i64) -> strptime_step !",
    """
    // jiff's `parse_iana`: components (a letter, `_` or `.`, then IANA bytes) separated by `/`
    let len = text_len(input);
    let p = pos;
    loop components {
        if (p >= len) { fail strptime_expected_iana_tz_end_of_input; }
        let b = text_byte(input, p);
        let first = b == '_' || b == '.' || (b >= 'A' && b <= 'Z') || (b >= 'a' && b <= 'z');
        if (!first) { fail strptime_expected_iana_tz; }
        p = p + 1;
        while chars (p < len && strptime_is_iana_char(text_byte(input, p))) { p = p + 1; }
        if (p < len && text_byte(input, p) == '/') { p = p + 1; } else { break components; }
    }
    let name = text_sub(input, pos, p);
    return strptime_step{tm: broken_down_time_set_iana_time_zone(tm, some(option_text, name)), pos: p};
    """,
)

zicc_function(
    "strptime_offset(tm: broken_down_time, input: text, pos: i64, parser: fmt_offset_parser) -> strptime_step !",
    """
    let r = fmt_offset_parse_offset(parser, input, pos);
    return strptime_step{tm: broken_down_time_set_offset(tm, some(option_offset, r.offset)), pos: r.pos};
    """,
)


def _offset_parser(colon, require_minute, require_second):
    def boolean(value):
        return "true" if value else "false"

    return (
        f"fmt_offset_parser{{zulu: false, require_minute: {boolean(require_minute)}, "
        f"require_second: {boolean(require_second)}, "
        f"subminute: true, subsecond: false, colon: fmt_offset_colon::{colon}}}"
    )


# `%z`, `%:z`, `%::z`, `%:::z`
_OFFSETS = [
    _offset_parser("absent", True, False),
    _offset_parser("required", True, False),
    _offset_parser("required", True, True),
    _offset_parser("required", False, False),
]
# the numeric directives' functions
_DIRECTIVES = {
    "day": "de",
    "day_of_year": "j",
    "hour24": "Hk",
    "hour12": "Il",
    "minute": "M",
    "second": "S",
    "month": "m",
    "week_sun": "U",
    "week_mon": "W",
    "week_iso": "V",
    "weekday_mon": "u",
    "weekday_sun": "w",
    "year": "Y",
    "year2": "y",
    "century": "C",
    "iso_week_year": "G",
    "iso_week_year2": "g",
    "timestamp": "s",
}
_NUMERIC_ARMS = "\n".join(
    "if (d == '{}') {{ return strptime_directive_{}(tm, input, pos, ext); }}".format(character, function_name)
    for function_name, chars in _DIRECTIVES.items()
    for character in chars
)
_STEP_ARMS = "\n".join(
    "if (d == '{}') {{ return strptime_{}(tm, input, pos); }}".format(character, function_name)
    for character, function_name in [
        ("A", "weekday_full"),
        ("a", "weekday_abbrev"),
        ("B", "month_full"),
        ("b", "month_abbrev"),
        ("h", "month_abbrev"),
        ("f", "fraction"),
        ("N", "fraction"),
        ("P", "ampm"),
        ("p", "ampm"),
    ]
)
_NOT_ALLOWED = "\n".join(
    "if (d == '{}') {{ fail strptime_not_allowed_{}; }}".format(character, variant)
    for character, variant in [
        ("c", "locale_date_and_time"),
        ("r", "locale_twelve_hour_clock_time"),
        ("X", "locale_clock_time"),
        ("x", "locale_date"),
        ("Z", "time_zone_abbreviation"),
    ]
)

zicc_function(
    "strptime_simple(tm: broken_down_time, input: text, pos: i64, ext: strtime_extension) -> strptime_step !",
    f"""
    // one directive (not a composite one) at `pos`: jiff's `Parser::parse` dispatch
    let d = ext.directive;
    {_NUMERIC_ARMS}
    {_STEP_ARMS}
    {_NOT_ALLOWED}
    if (d == '%') {{
        let got = text_byte(input, pos);
        if (got != '%') {{
            fail strptime_expected_match_literal_byte(strptime_literal_mismatch{{expected: 37i32, got: got}});
        }}
        return strptime_step{{tm: tm, pos: pos + 1}};
    }}
    if (d == 'n' || d == 't') {{
        return strptime_step{{tm: tm, pos: strptime_skip_space(input, pos)}};
    }}
    if (d == '.') {{
        // `%.f`: nothing without a dot
        if (pos < text_len(input) && text_byte(input, pos) == '.') {{ return strptime_fraction(tm, input, pos + 1); }}
        return strptime_step{{tm: tm, pos: pos}};
    }}
    if (d == 'Q') {{
        let b = text_byte(input, pos);
        if (b == '+' || b == '-') {{
            if (ext.colons == 0) {{ return strptime_offset(tm, input, pos, {_OFFSETS[0]}); }}
            return strptime_offset(tm, input, pos, {_OFFSETS[1]});
        }}
        return strptime_iana(tm, input, pos);
    }}
    if (d == 'z') {{
        if (ext.colons == 0) {{ return strptime_offset(tm, input, pos, {_OFFSETS[0]}); }}
        if (ext.colons == 1) {{ return strptime_offset(tm, input, pos, {_OFFSETS[1]}); }}
        if (ext.colons == 2) {{ return strptime_offset(tm, input, pos, {_OFFSETS[2]}); }}
        return strptime_offset(tm, input, pos, {_OFFSETS[3]});
    }}
    // `%q` (the printer's alone)
    fail strftime_unknown_directive(d);
    """,
)

zicc_function(
    "strptime_nested(tm: broken_down_time, input: text, pos: i64, directive: i32) -> strptime_step !",
    """
    // a directive of a composite's format (no extension): its non-empty input check, then its parse
    if (pos >= text_len(input)) { fail strptime_expected_non_empty(directive); }
    let ext = strtime_extension{flag: none(option_strtime_flag), width: none(option_i16), colons: 0i8,
        directive: directive, pos: 0};
    return strptime_simple(tm, input, pos, ext);
    """,
)

# the composites' formats
_COMPOSITES = {"D": "%m/%d/%y", "F": "%Y-%m-%d", "R": "%H:%M", "T": "%H:%M:%S"}


def _composite(format_):
    """zicc_lang statements parsing the fixed format `format_` (directives and literals) from `pos`."""
    out = ["let s = strptime_step{tm: tm, pos: pos};"]
    i = 0
    while i < len(format_):
        if format_[i] == "%":
            out.append(f"s = strptime_nested(s.tm, input, s.pos, wrap('{format_[i + 1]}', i32));")
            i += 2
        else:
            out.append(
                f"s = strptime_step{{tm: s.tm, pos: strptime_literal(input, s.pos, wrap('{format_[i]}', i32))}};"
            )
            i += 1
    out.append("return s;")
    return "\n".join(out)


zicc_function(
    "strptime_directive(tm: broken_down_time, input: text, pos: i64, ext: strtime_extension) -> strptime_step !",
    "let d = ext.directive;\n"
    + "\n".join(
        "if (d == '{}') {{ {} }}".format(directive, _composite(composite_format))
        for directive, composite_format in _COMPOSITES.items()
    )
    + "\nreturn strptime_simple(tm, input, pos, ext);",
)

zicc_function(
    "strptime_parser_parse(fmt: text, input: text) -> strptime_step !",
    """
    // jiff's `Parser::parse` from the start of both: the format's items in order
    let flen = text_len(fmt);
    let len = text_len(input);
    let tm = broken_down_time_default();
    let fpos = 0;
    let pos = 0;
    while items (fpos < flen) {
        let f = text_byte(fmt, fpos);
        if (f != '%') {
            pos = strptime_literal(input, pos, f);
            fpos = fpos + 1;
            continue items;
        }
        fpos = fpos + 1;
        if (fpos >= flen) { fail strftime_unexpected_end_after_percent; }
        let d = text_byte(fmt, fpos);
        // `%.f` can parse nothing
        if (pos >= len && d != '.') { fail strptime_expected_non_empty(d); }
        let ext = strtime_extension_parse(fmt, fpos);
        let s = strptime_directive(tm, input, pos, ext);
        tm = s.tm;
        pos = s.pos;
        fpos = ext.pos;
    }
    return strptime_step{tm: tm, pos: pos};
    """,
)

zicc_function(
    "broken_down_time_parse(fmt: text, input: text) -> broken_down_time !",
    """
    // jiff's `BrokenDownTime::parse`: the whole input
    let s = strptime_parser_parse(fmt, input);
    let len = text_len(input);
    if (s.pos < len) { fail strptime_unconsumed(len - s.pos); }
    return s.tm;
    """,
)

zicc_function(
    "broken_down_time_parse_prefix(fmt: text, input: text) -> strptime_step !",
    """
    // jiff's `BrokenDownTime::parse_prefix`: the broken down time and the count of the input bytes parsed
    return strptime_parser_parse(fmt, input);
    """,
)

zicc_function(
    "strtime_parse(fmt: text, input: text) -> broken_down_time !",
    """
    // the module's `parse`
    return broken_down_time_parse(fmt, input);
    """,
)

zicc_function(
    "broken_down_time_to_zoned_with(tm: ref_broken_down_time, db: time_zone_database) -> zoned !",
    """
    // jiff's `BrokenDownTime::to_zoned_with`
    match tm.iana as name {
        none => {
            match tm.offset as o {
                none => {
                    match tm.timestamp as ts {
                        some => { return timestamp_to_zoned(ts, time_zone_unknown()); },
                        none => { fail strtime_zoned_offset_or_tz; },
                    }
                },
                some => {
                    match tm.timestamp as ts {
                        some => { return timestamp_to_zoned(ts, time_zone_fixed(o)); },
                        none => {
                            let at = offset_to_timestamp(o, broken_down_time_to_datetime(tm));
                            return timestamp_to_zoned(at, time_zone_fixed(o));
                        },
                    }
                },
            }
        },
        some => {
            let tz = time_zone_database_get(db, name);
            match tm.offset as o {
                none => {
                    match tm.timestamp as ts {
                        some => { return timestamp_to_zoned(ts, tz); },
                        none => { return time_zone_to_zoned(tz, broken_down_time_to_datetime(tm)); },
                    }
                },
                some => {
                    match tm.timestamp as ts {
                        some => {
                            let got = time_zone_to_offset(tz, ts);
                            if (got.seconds != o.seconds) {
                                fail strtime_mismatch_offset(strtime_offset_mismatch{parsed: o, got: got});
                            }
                            return timestamp_to_zoned(ts, tz);
                        },
                        none => {
                            let dt = broken_down_time_to_datetime(tm);
                            let amb = offset_conflict_resolve(offset_conflict::reject, dt, o, tz);
                            let at = ambiguous_timestamp_unambiguous(amb);
                            return zoned_new(at, tz);
                        },
                    }
                },
            }
        },
    }
    """,
)

zicc_function(
    "broken_down_time_to_zoned(tm: ref_broken_down_time) -> zoned !",
    """
    // jiff's `BrokenDownTime::to_zoned`: in the default database
    return broken_down_time_to_zoned_with(tm, tz_db());
    """,
)

for _type, _conversion in [("date", "date"), ("time", "time"), ("datetime", "datetime"), ("timestamp", "timestamp")]:
    zicc_function(
        f"{_type}_strptime(fmt: text, input: text) -> {_type} !",
        f"let tm = broken_down_time_parse(fmt, input);\nreturn broken_down_time_to_{_conversion}(tm);",
    )
zicc_function(
    "zoned_strptime(fmt: text, input: text) -> zoned !",
    "let tm = broken_down_time_parse(fmt, input);\nreturn broken_down_time_to_zoned(tm);",
)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


def parse(format_, input_):
    case("broken_down_time_parse", format_, input_)


# every directive (each in many inputs), then the flags and widths, the whitespace, the composites
_SINGLE = {
    "%Y": ["2024", "-0042", "+2024", "0", "9999", "-9999", "  2024", "-  12", "10000", "-10000", "x", "-", "+", "024"],
    "%y": ["00", "68", "69", "99", "7", "100", " 24", "-1", "a"],
    "%C": ["20", "-3", "+19", "0", "99", "100", "9", "", "_"],
    "%G": ["2020", "-0001", "+9999", "10000", "-99999", "z"],
    "%g": ["00", "68", "69", "99", "5", "x"],
    "%m": ["1", "01", "12", "13", "00", "0", "123", "x", " 7"],
    "%d": ["1", "01", "31", "32", "0", "00", "9", "a", "  5"],
    "%e": ["7", " 7", "31", "32"],
    "%j": ["1", "001", "366", "367", "000", "0366", "12a"],
    "%H": ["00", "23", "24", "7", "x"],
    "%k": [" 7", "23", "24"],
    "%I": ["01", "12", "13", "00", "9"],
    "%l": [" 1", "12", "0"],
    "%M": ["00", "59", "60", "5", "z"],
    "%S": ["00", "59", "60", "61", "7", "q"],
    "%f": ["1", "123", "123456789", "1234567891", "000000001", "x", " 1", "0"],
    "%N": ["5", "999999999", "x"],
    "%.f": ["", ".", ".5", ".123456789", ".1234567890", "5", ".x"],
    "%s": [
        "0",
        "-1",
        "+1",
        "1720000000",
        "253402207200",
        "253402207199",
        "-377705116800",
        "-377705116801",
        "9223372036854775807",
        "9999999999999999999",
        "99999999999999999999",
        "x",
        " 12",
    ],
    "%U": ["00", "53", "54", "7"],
    "%W": ["00", "53", "54", "1"],
    "%V": ["01", "53", "00", "54"],
    "%u": ["1", "7", "0", "8", "12"],
    "%w": ["0", "6", "7", "x"],
    "%a": ["Sun", "mon", "TUE", "wEd", "Thu", "fri", "sat", "Su", "Sunday", "abc", "x"],
    "%A": ["Sunday", "monday", "TUESDAY", "Wednesday", "thursday", "Friday", "Saturday", "Sun", "Sundays", "x"],
    "%b": ["Jan", "feb", "MAR", "apr", "May", "jun", "Jul", "aug", "Sep", "oct", "Nov", "dec", "Ja", "Jun2", "xyz"],
    "%h": ["Dec", "de"],
    "%B": [
        "January",
        "february",
        "MARCH",
        "April",
        "may",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
        "Mayday",
        "Jan",
        "x",
    ],
    "%p": ["AM", "pm", "Am", "pM", "A", "xm", "ax"],
    "%P": ["am", "PM", "p"],
    "%z": ["+0530", "-0000", "+2559", "-05", "+05:30", "+053045", "+2600", "+0560", "x", "+", "+05301"],
    "%:z": ["+05:30", "-00:00", "+05", "+0530", "+05:30:45", "+05:30:4"],
    "%::z": ["+05:30:45", "+05:30", "-25:59:59", "+05"],
    "%:::z": ["+05", "-05:30", "+05:30:45", "+5", "z"],
    "%Q": [
        "America/New_York",
        "america/new_york",
        "UTC",
        "Etc/GMT-14",
        "America/Argentina/Buenos_Aires",
        "America/Port-au-Prince",
        "+0530",
        "-05",
        "+05:30",
        "_x",
        ".y",
        "9x",
        "America/",
        "America//x",
        "/x",
        "A b",
    ],
    "%:Q": ["Australia/Lord_Howe", "+05:30", "-0530", "Asia/Kolkata"],
    "%::Q": ["UTC"],
    "%%": ["%", "x"],
    "%n": ["", " ", "\t\n\r\x0c x", "x"],
    "%t": ["  ", "\x0b"],
    "%D": ["07/14/24", "7/4/99", "07-14-24", "07/14", "07/", "13/01/01", "07/14/2024"],
    "%F": ["2024-07-14", "-0042-03-05", "2024-7-4", "2024-07", "2024/07/14", "2024-02-30"],
    "%R": ["16:24", "16:", "16-24", "24:00", "6:4"],
    "%T": ["16:24:59", "23:59:60", "16:24", "16:24:5x"],
    "%c": ["x"],
    "%r": ["x"],
    "%X": ["x"],
    "%x": ["x"],
    "%Z": ["EST"],
    "%q": ["1"],
}
for _format, _inputs in _SINGLE.items():
    for _input in _inputs:
        parse(_format, _input)
# the flags and widths (a parse reads the width alone: the padding's zeros and the digits' limit)
for _format, _inputs in {
    "%5d": ["00012", "12", "000012", "12345"],
    "%_5d": ["12", "00012"],
    "%-5d": ["12", "012"],
    "%05d": ["00012"],
    "%^d": ["07"],
    "%#d": ["07"],
    "%1d": ["12", "7"],
    "%0Y": ["2024"],
    "%10Y": ["0000002024", "2024", "0000099999", "-0000002024"],
    "%_10Y": ["2024"],
    "%-Y": ["202", "20245"],
    "%3m": ["012", "12"],
    "%20s": ["00000000001720000000"],
    "%025s": ["0000000000000000000000001"],
    "%025Y": ["0000000000000000000000001"],
    "%30Y": ["999999999999999999999999999999"],
    "%3u": ["001", "300"],
    "%5w": ["00006"],
    "%3C": ["020", "20"],
    "%_3C": ["20"],
    "%4y": ["0024", "24"],
    "%5j": ["00366"],
    "%^a": ["MON"],
    "%^B": ["july"],
    "%#p": ["pm"],
    "%3f": ["123456"],
    "%12N": ["123456789123"],
    "%.3f": [".123456"],
    "%5.3f": [".5"],
    "%:.f": [".5"],
    "%_.f": [".5", ""],
    "%:Y": ["2024"],
    "%::m": ["07"],
    "%255Y": ["2024"],
    "%256Y": ["2024"],
    "%99999999999999999999Y": ["2024"],
}.items():
    for _input in _inputs:
        parse(_format, _input)
# the format's own errors (and those the input reaches first)
for _format, _input in [
    ("%", "x"),
    ("%Y%", "2024"),
    ("%_", "x"),
    ("%5", "x"),
    ("%:", "x"),
    ("%::::z", "x"),
    ("%.", "x"),
    ("%.5", "x"),
    ("%.x", "x"),
    ("%+", "x"),
    ("%é", "x"),
    ("%é", ""),
    ("%Y%é", "2024"),
    ("%_", ""),
    ("%Y", ""),
    ("%Y%m", "2024"),
    ("%.f", ""),
    ("%.f%.f", ""),
    ("%Y-%m-%d", "2024-07"),
    ("%Y-%m-%d", "2024-07-14x"),
    ("%Y-%m-%d", "2024-07-14 "),
    ("%Y-%m-%d ", "2024-07-14   "),
    ("%Y %m", "2024    07"),
    ("%Y %m", "202407"),
    ("%Y\t%m", "2024 \n 07"),
    ("x%Y", "y2024"),
    ("x%Y", ""),
    ("%Yx", "2024"),
    ("é%Y→%m", "é2024→07"),
    ("é%Y", "e2024"),
    ("%Y%m%d", "20240714"),
    ("%Y%m%d%H%M%S", "20240714162459"),
    ("%H%M%S%.f", "162459.123"),
    ("%d %B %Y", "14 July 2024"),
    ("%A, %B %e, %Y", "Sunday, July 14, 2024"),
    ("%a %b %e %H:%M:%S %Y", "Sun Jul 14 16:24:59 2024"),
    ("%I:%M %p", "04:24 PM"),
    ("%I:%M %p", "12:00 AM"),
    ("%I:%M %p", "12:00 PM"),
    ("%p %I", "PM 3"),
    ("%H %p", "03 PM"),
    ("%H %p", "15 AM"),
    ("%l %P", "12 am"),
    ("%I", "12"),
    ("%Y-%m-%dT%H:%M:%S%:z", "2024-07-14T16:24:59-04:00"),
    ("%Y-%m-%dT%H:%M:%S%.f%:z[%Q]", "2024-07-14T16:24:59.5-04:00[America/New_York]"),
    ("%s.%f", "1720000000.123"),
    ("%G-W%V-%u", "2020-W53-5"),
    ("%Y %U %w", "2024 00 0"),
    ("%Y %W %u", "2024 53 1"),
    ("%Y %j", "2024 366"),
    ("%D %T", "07/14/24 16:24:59"),
    ("%F %R", "2024-07-14 16:24"),
    ("%%%Y", "%2024"),
    ("%Y%%", "2024x"),
    ("%n%Y", "  2024"),
    ("%Y%t", "2024"),
    ("%F%n", "2024-07-14"),
]:
    parse(_format, _input)

# the module's `parse` and `parse_prefix`
for _format, _input in [("%Y-%m-%d", "2024-07-14"), ("%Y", "2024x"), ("%Q", "x/")]:
    case("strtime_parse", _format, _input)
for _format, _input in [
    ("%Y-%m-%d", "2024-07-14"),
    ("%Y-%m-%d", "2024-07-14 and more"),
    ("%Y", "2024x"),
    ("%Y", "x"),
    ("%d", "123"),
    ("%.f", ""),
    ("%n", "  x"),
    ("%Q", "America/New_York rest"),
    ("é", "éé"),
]:
    case("broken_down_time_parse_prefix", _format, _input)

# the types' strptime (the conversions' rules: fmt_strtime tests them on broken down times)
for _format, _input in [
    ("%Y-%m-%d", "2024-07-14"),
    ("%Y-%m-%d", "2024-02-30"),
    ("%Y-%m-%d", "2023-02-29"),
    ("%Y-%m-%d", "-9999-01-01"),
    ("%Y-%m-%d", "9999-12-31"),
    ("%m/%d", "07/14"),
    ("%Y", "2024"),
    ("%Y-%m", "2024-07"),
    ("%Y %j", "2024 366"),
    ("%Y %j", "2023 366"),
    ("%Y %j", "2024 001"),
    ("%Y %U %a", "2024 00 Sat"),
    ("%Y %U %a", "2024 00 Sun"),
    ("%Y %U %a", "2023 00 Sun"),
    ("%Y %U %a", "2024 53 Tue"),
    ("%Y %W %a", "2024 00 Sun"),
    ("%Y %W %a", "2024 00 Mon"),
    ("%Y %W %a", "2024 01 Mon"),
    ("%Y %W", "2024 01"),
    ("%G %V %u", "2020 53 5"),
    ("%G %V %u", "2021 53 5"),
    ("%G %V %a", "2024 01 Mon"),
    ("%Y %G %V %u", "2025 2024 01 1"),
    ("%G %V", "2024 01"),
    ("%a %Y-%m-%d", "Sun 2024-07-14"),
    ("%a %Y-%m-%d", "Mon 2024-07-14"),
    ("%A %F", "Friday 2024-07-14"),
    ("%D", "07/14/24"),
    ("%D", "02/29/68"),
    ("%D", "02/29/69"),
    ("%C%y-%m-%d", "1999-01-01"),
    ("%C-%m-%d", "19-07-14"),
    ("%F %T", "2024-07-14 16:24:59"),
    ("%s", "1720000000"),
    ("%s", "-1"),
]:
    case("date_strptime", _format, _input)
for _format, _input in [
    ("%H:%M:%S", "16:24:59"),
    ("%H:%M:%S%.f", "16:24:59.123456789"),
    ("%H:%M:%S.%f", "16:24:59.000000001"),
    ("%T", "23:59:60"),
    ("%H", "16"),
    ("%H:%M", "16:24"),
    ("%M", "24"),
    ("%S", "59"),
    ("%f", "5"),
    ("%H %S", "16 59"),
    ("%H %f", "16 5"),
    ("%H:%M %f", "16:24 5"),
    ("%M:%S", "24:59"),
    ("%I:%M %p", "12:30 am"),
    ("%I:%M %p", "11:59 PM"),
    ("%l:%M:%S %P", " 1:00:00 pm"),
    ("%p", "PM"),
    ("%Y", "2024"),
    ("%R", "00:00"),
    ("%s", "1720000000"),
]:
    case("time_strptime", _format, _input)
for _format, _input in [
    ("%Y-%m-%d %H:%M:%S", "2024-07-14 16:24:59"),
    ("%Y-%m-%dT%H:%M:%S%.f", "2024-07-14T16:24:59.5"),
    ("%F", "2024-07-14"),
    ("%F %T", "-9999-01-01 00:00:00"),
    ("%F %T", "9999-12-31 23:59:59"),
    ("%F %M", "2024-07-14 24"),
    ("%H:%M", "16:24"),
    ("%c", "x"),
    ("%Y %j %I %p", "2024 200 3 pm"),
    ("%a %b %e %T %Y", "Sun Jul 14 16:24:59 2024"),
    ("%a %b %e %T %Y", "Sat Jul 14 16:24:59 2024"),
    ("%F %T %z", "2024-07-14 16:24:59 +0530"),
    ("%s", "0"),
]:
    case("datetime_strptime", _format, _input)
for _format, _input in [
    ("%s", "1720000000"),
    ("%s", "-377705116800"),
    ("%s", "253402207199"),
    ("%s %z", "0 +0530"),
    ("%F %T %z", "2024-07-14 16:24:59 -0400"),
    ("%F %T%.f %:z", "2024-07-14 16:24:59.123 +05:30"),
    ("%F %T %::z", "-9999-01-01 00:00:00 +25:59:59"),
    ("%F %T %::z", "-9999-01-01 00:00:00 -25:59:59"),
    ("%F %T %::z", "9999-12-31 23:59:59 -25:59:59"),
    ("%F %T %::z", "9999-12-31 23:59:59 +25:59:59"),
    ("%F %T", "2024-07-14 16:24:59"),
    ("%F %z", "2024-07-14 +0000"),
    ("%z", "+0000"),
    ("%F %T %Q", "2024-07-14 16:24:59 America/New_York"),
    ("%s %Q", "0 Nowhere/Zone"),
]:
    case("timestamp_strptime", _format, _input)
for _format, _input in [
    ("%F %T %Q", "2024-07-14 16:24:59 America/New_York"),
    ("%F %T %Q", "2024-07-14 16:24:59 america/NEW_york"),
    ("%F %T %:Q", "2024-07-14 16:24:59 +05:30"),
    ("%F %T %Q", "2024-07-14 16:24:59 -0400"),
    ("%F %T %z", "2024-07-14 16:24:59 -0400"),
    ("%F %T %z", "2024-07-14 16:24:59 +0000"),
    ("%F %T %z %Q", "2024-07-14 16:24:59 -0400 America/New_York"),
    ("%F %T %z %Q", "2024-07-14 16:24:59 -0500 America/New_York"),
    ("%F %T %z %Q", "2024-03-10 02:30:00 -0500 America/New_York"),
    ("%F %T %z %Q", "2024-11-03 01:30:00 -0400 America/New_York"),
    ("%F %T %z %Q", "2024-11-03 01:30:00 -0500 America/New_York"),
    ("%F %T %z %Q", "2024-11-03 01:30:00 -0600 America/New_York"),
    ("%F %T %Q", "2024-03-10 02:30:00 America/New_York"),
    ("%F %T %Q", "2024-11-03 01:30:00 America/New_York"),
    ("%F %T %Q", "2024-07-14 16:24:59 UTC"),
    ("%F %T %Q", "2024-07-14 16:24:59 Etc/GMT-14"),
    ("%F %T %Q", "2024-07-14 16:24:59 Australia/Lord_Howe"),
    ("%F %T %Q", "2024-07-14 16:24:59 Nowhere/Zone"),
    ("%F %T %Q", "9999-12-31 23:59:59 Etc/GMT-14"),
    ("%F %T %z", "9999-12-31 23:59:59 -0100"),
    ("%F %T", "2024-07-14 16:24:59"),
    ("%F %Q", "2024-07-14 America/New_York"),
    ("%T %Q", "16:24:59 America/New_York"),
    ("%s", "1720000000"),
    ("%s %z", "1720000000 -0400"),
    ("%s %Q", "1720000000 America/New_York"),
    ("%s %Q", "1720000000 Asia/Kolkata"),
    ("%s %z %Q", "1720000000 -0400 America/New_York"),
    ("%s %z %Q", "1720000000 -0500 America/New_York"),
    ("%s %z %Q", "1720000000 +0530 Asia/Kolkata"),
    ("%s %z %Q", "1720000000 +0530 Nowhere/Zone"),
    ("%F %T %:z %Q", "2024-07-14 16:24:59 +05:30 Asia/Kolkata"),
    ("%F %T %:z[%Q]", "2024-07-14 16:24:59 -04:00[US/Eastern]"),
    ("%F %T %:z", "2024-07-14 16:24:59 +25:59"),
]:
    case("zoned_strptime", _format, _input)

# `to_zoned` and `to_zoned_with` on broken down times
_DATETIME_FIELDS = {"year": 2024, "month": 7, "day": 14, "hour": 16, "minute": 24, "second": 59}
_TIMESTAMP = {"second": 1720000000, "nanosecond": 0}
for _broken_down_time in [
    broken_down_time(),
    broken_down_time(timestamp=_TIMESTAMP),
    broken_down_time(timestamp=_TIMESTAMP, offset={"seconds": -14400}),
    broken_down_time(timestamp=_TIMESTAMP, offset={"seconds": -18000}, iana="America/New_York"),
    broken_down_time(timestamp=_TIMESTAMP, offset={"seconds": -14400}, iana="America/New_York"),
    broken_down_time(timestamp=_TIMESTAMP, iana="Europe/London"),
    broken_down_time(**_DATETIME_FIELDS, offset={"seconds": 19800}),
    broken_down_time(**_DATETIME_FIELDS, iana="Asia/Kolkata"),
    broken_down_time(**_DATETIME_FIELDS, offset={"seconds": 19800}, iana="Asia/Kolkata"),
    broken_down_time(**_DATETIME_FIELDS, offset={"seconds": 0}, iana="Asia/Kolkata"),
    broken_down_time(**_DATETIME_FIELDS, iana="Nowhere"),
    broken_down_time(**_DATETIME_FIELDS),
    broken_down_time(year=2024, iana="UTC"),
    broken_down_time(year=2024, month=7, day=14, offset={"seconds": 0}),
    broken_down_time(year=2024, month=7, day=14, minute=5, offset={"seconds": 0}),
]:
    case("broken_down_time_to_zoned", _broken_down_time)
    for _database in [BUNDLED, NONE]:
        case("broken_down_time_to_zoned_with", _broken_down_time, _database)

# round trips with strftime: the printer's output parsed back
for _function, _value, _format, _text in [
    ("date_strftime", {"year": 2024, "month": 7, "day": 14}, "%A, %B %d, %Y (%j)", "Sunday, July 14, 2024 (196)"),
    ("date_strftime", {"year": -42, "month": 3, "day": 5}, "%Y-%m-%d %a %b", "-0042-03-05 Wed Mar"),
    ("date_strftime", {"year": 2020, "month": 12, "day": 31}, "%G-W%V-%u", "2020-W53-4"),
    ("date_strftime", {"year": 2024, "month": 12, "day": 31}, "%Y %U %w %W %u", "2024 52 2 53 2"),
    (
        "time_strftime",
        {"hour": 0, "minute": 5, "second": 9, "subsec_nanosecond": 120},
        "%I:%M:%S%.f %p",
        "12:05:09.00000012 AM",
    ),
    ("time_strftime", {"hour": 13, "minute": 5, "second": 9, "subsec_nanosecond": 0}, "%-l:%M %P", "1:05 pm"),
]:
    case(_function, _value, _format)
    case(_function.replace("strftime", "strptime"), _format, _text)
_NEW_YORK_ZONED = zoned(case_timestamp(case_utc(2024, 7, 14, 20, 24, 59), 123456789), NEW_YORK)
for _format, _text in [
    ("%Y-%m-%dT%H:%M:%S%.f%:z[%Q]", "2024-07-14T16:24:59.123456789-04:00[America/New_York]"),
    ("%s%.f %::z", "1720988699.123456789 -04:00:00"),
    ("%F %T %:z", "2024-07-14 16:24:59 -04:00"),
]:
    case("zoned_strftime", _NEW_YORK_ZONED, _format)
    case("zoned_strptime", _format, _text)


# --- the oracle (oracle.py) ---

RUST_STRTIME = "jiff::fmt::strtime::"
ORACLE = {
    "broken_down_time_parse": RUST_STRTIME + "BrokenDownTime::parse({a0}, {a1}).map(|t| Bt(t, None))",
    "strtime_parse": RUST_STRTIME + "parse({a0}, {a1}).map(|t| Bt(t, None))",
    "broken_down_time_parse_prefix": RUST_STRTIME
    + "BrokenDownTime::parse_prefix({a0}, {a1}).map(|(t, n)| StepOut(Bt(t, None), n))",
    "broken_down_time_to_zoned": "bt_zoned({BT0}.0.to_zoned())",
    "broken_down_time_to_zoned_with": "bt_zoned({BT0}.0.to_zoned_with(&{DB1}))",
    "date_strptime": "jiff::civil::Date::strptime({a0}, {a1})",
    "time_strptime": "jiff::civil::Time::strptime({a0}, {a1})",
    "datetime_strptime": "jiff::civil::DateTime::strptime({a0}, {a1})",
    "timestamp_strptime": "jiff::Timestamp::strptime({a0}, {a1})",
    "zoned_strptime": "bt_zoned(jiff::Zoned::strptime({a0}, {a1}))",
}

# `StepOut`: `parse_prefix`'s result; `bt_zoned`: a zoned datetime of a fixed, UTC or unknown zone with its simple
# JSON, of a database's zone as tzdb.py's `tzdb_zoned`
ORACLE_OUT = r"""
struct StepOut(Bt, usize);

impl Out for StepOut {
    fn out(&self) -> String {
        format!("{{\"tm\":{},\"pos\":{}}}", self.0.out(), self.1)
    }
}

fn bt_zoned(z: Result<jiff::Zoned, jiff::Error>) -> Result<TzdbZoned, jiff::Error> {
    let z = z?;
    let tz = z.time_zone().clone();
    if tz.iana_name().is_none() || tz == jiff::tz::TimeZone::UTC || tz.is_unknown() {
        let json = tz_simple(&tz);
        return Ok(TzdbZoned(z, json));
    }
    tzdb_zoned(Ok(z))
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

_FAILED = "strptime parsing failed: "
_DIRECTIVE = re.compile(r"%(:{0,3}|\.)[A-Za-z%] failed: ")
_FIXED = {
    "expected to find `AM` or `PM`": "strptime_expected_am_pm",
    "expected to find `AM` or `PM`, but the remaining input is too short to contain one": (
        "strptime_expected_am_pm_too_short"
    ),
    "expected to find the start of an IANA time zone identifier name or component": "strptime_expected_iana_tz",
    "expected to find the start of an IANA time zone identifier name or component, but found end of input instead": (
        "strptime_expected_iana_tz_end_of_input"
    ),
    "expected to find month name abbreviation": "strptime_expected_month_abbreviation",
    "expected to find month name abbreviation, but the remaining input is too short to contain one": (
        "strptime_expected_month_abbreviation_too_short"
    ),
    "expected to find weekday abbreviation": "strptime_expected_weekday_abbreviation",
    "expected to find weekday abbreviation, but the remaining input is too short to contain one": (
        "strptime_expected_weekday_abbreviation_too_short"
    ),
    "expected at least one fractional decimal digit, but did not find any": "strptime_expected_fractional_digit",
    "parsing locale clock time is not allowed": "strptime_not_allowed_locale_clock_time",
    "parsing locale date is not allowed": "strptime_not_allowed_locale_date",
    "parsing locale date and time is not allowed": "strptime_not_allowed_locale_date_and_time",
    "parsing locale 12-hour clock time is not allowed": "strptime_not_allowed_locale_twelve_hour_clock_time",
    "parsing time zone abbreviation is not allowed": "strptime_not_allowed_time_zone_abbreviation",
    "either offset (from `%z`) or IANA time zone identifier (from `%Q`) is required for parsing zoned datetime": (
        "strtime_zoned_offset_or_tz"
    ),
}
_CHOICES = {
    "unrecognized month name: ": "strptime_unknown_month_name",
    "unrecognized weekday abbreviation: ": "strptime_unknown_weekday_abbreviation",
}
# the numeric fields' contexts
_NUMBERS = {
    "failed to parse day number": "day",
    "failed to parse day of year number": "day_of_year",
    "failed to parse year number for century": "century",
    "failed to parse hour number": "hour",
    "failed to parse minute number": "minute",
    "failed to parse weekday number": "weekday_number",
    "failed to parse ISO 8601 week number": "iso_week_number",
    "failed to parse ISO 8601 week year": "iso_week_year",
    "failed to parse 2-digit ISO 8601 week year": "iso_week_year_two_digit",
    "failed to parse Monday-based week number": "monday_week_number",
    "failed to parse month number": "month",
    "failed to parse second number": "second",
    "failed to parse Sunday-based week number": "sunday_week_number",
    "failed to parse Unix timestamp (in seconds)": "timestamp",
    "failed to parse year": "year",
    "failed to parse 2-digit year": "year_two_digit",
}
_CAUSES = {
    "invalid number, no digits found": "no_digits_found",
    "number too big to parse into 64-bit integer": "too_big",
}
_CONTEXTS = ["datetime required to parse zoned datetime: "]


def _number_error(text):
    """The `strptime_parse_<field>` of a numeric field's error text, or None."""
    for prefix, variant in _NUMBERS.items():
        if text == prefix:
            # the weekday number past an i8, which jiff reports bare
            assert variant == "weekday_number", text
            return ["strptime_parse_" + variant, "range"]
        if text.startswith(prefix + ": "):
            cause = text[len(prefix) + 2 :]
            if cause in _CAUSES:
                return ["strptime_parse_" + variant, _CAUSES[cause]]
            assert "is not in the required range" in cause, text
            return ["strptime_parse_" + variant, "range"]
    return None


def oracle_error(text):
    """The `[variant, payload]` of a strptime (or `to_zoned`) error's text, or None for another error's."""
    from .oracle import _offset_of, error_of

    if text.startswith(_FAILED):
        text = text[len(_FAILED) :]
        while _DIRECTIVE.match(text):
            text = text[_DIRECTIVE.match(text).end() :]
        if text in _FIXED:
            return [_FIXED[text], None]
        for prefix, variant in _CHOICES.items():
            if text.startswith(prefix):
                return [variant, None]
        if text.startswith("failed to parse conversion specifier width: "):
            return ["strftime_failed_width", None]
        found = _number_error(text)
        if found is not None:
            return found
        parts = _between(
            text, "expected to match literal byte `", "` from format string, but found byte `", "` in input"
        )
        if parts is not None:
            return ["strptime_expected_match_literal_byte", {"expected": byte_of(parts[0]), "got": byte_of(parts[1])}]
        parts = _between(text, "expected to match literal byte `", "` from format string, but found end of input")
        if parts is not None:
            return ["strptime_expected_match_literal_end_of_input", byte_of(parts[0])]
        parts = _between(text, "expected non-empty input for directive `%", "`, but found end of input")
        if parts is not None:
            return ["strptime_expected_non_empty", byte_of(parts[0])]
        return error_of(text)
    parts = _between(text, "strptime expects to consume the entire input, but `", "` remains unparsed")
    if parts is not None:
        return ["strptime_unconsumed", len(unescape(parts[0]))]
    parts = _between(text, "parsed time zone offset `", "`, but offset from timestamp and time zone is `", "`")
    if parts is not None:
        return ["strtime_mismatch_offset", {"parsed": _offset_of(parts[0]), "got": _offset_of(parts[1])}]
    if text in _FIXED:
        return [_FIXED[text], None]
    for prefix in _CONTEXTS:
        if text.startswith(prefix):
            return error_of(text[len(prefix) :])
    return None
