"""The helpers jiff's text formats share (jiff src/fmt/buffer.rs, src/tz/offset.rs), with generic names: every
format area (fmt_temporal, fmt_temporal_parse, fmt_rfc2822, fmt_strtime, fmt_strtime_parse, fmt_friendly,
fmt_friendly_parse) builds on these rather than on its own copies.

- `fraction_print(precision, nanos, sink)` is jiff's `write_fraction`: the nine digits of `nanos` (0 to 999,999,999),
  the first `min(precision, 9)` of them when a precision is given, else all but the trailing zeros (none for zero).
  A precision is jiff's `Option<u8>`: an `option(i16)` from 0 to 255 (the printers' setters check the range).
- `offset_round_to_nearest_minute(offset)` is jiff's `Offset::round_to_nearest_minute`: the magnitudes of the
  offset's hours and minutes, a minute up when its seconds are 30 or more, clamped to 25:59 when that rounds past
  jiff's largest offset.

The parsers' shared steps (jiff src/fmt/util.rs, src/fmt/offset.rs, src/util/parse.rs), each over the input text from
a position, giving the value parsed with the position after it (`fmt_parsed_*`):

- `fmt_digits(input, start, count)`: the decimal value of the `count` bytes from `start` (jiff's `parse::i64` of a split
  field), or the first byte that isn't a digit. A field's error is `fmt_int_error`: that byte, or the field's range.
- `fmt_fraction_parse` is jiff's `parse_temporal_fraction`: nothing unless a `.` or `,` follows, else one to nine
  digits as nanoseconds (`fmt_missing_fractional_digits` when none), their value `fmt_fraction` (jiff's
  `parse::fraction`, strtime's `%f` too).
- `fmt_offset_parse` (and `fmt_offset_parse_optional`) is jiff's offset `Parser` with its configuration
  `fmt_offset_parser` (Zulu, required minute/second, subminute/subsecond precision, the colon); the parsed offset
  (`fmt_parsed_offset_kind`: Zulu or its numeric parts) converts with `fmt_parsed_offset_kind_to_offset`
  (`fmt_offset_precision_loss` when rounding the fraction leaves jiff's range); `fmt_offset_parse_offset` is both
  (strtime's offset directives). Errors are jiff's `fmt::offset::Error` (`fmt_offset_<kind>`): the contexts
  `InvalidSign`/`InvalidHours`/`InvalidMinutes`/`InvalidSeconds` carry their cause (`fmt_offset_sign_error`,
  `fmt_offset_field_error`); `InvalidSecondsFractional`'s cause is always the missing digits.
- `fmt_u64_prefix` is jiff's `parse::u64_prefix` (up to 21 digits; `parse_int_too_big` past u64::MAX), its u64 the i64
  of its bits. `fmt_duration_units` is jiff's `DurationUnits` (each unit's u64 the same way, the fraction, the sign,
  the smallest and largest units): its setters return the new value; `fmt_duration_units_to_span` and
  `..._to_signed_duration` convert it as jiff does (the fast paths, the general ones with jiff's fallback spreading an
  hour-or-smaller value past its span bound over the smaller units, `fmt_fractional_time_to_span`). `set_hms` is
  fmt_friendly_parse.py's, `to_unsigned_duration` unsigned_duration.py's.
- `fmt_into_full` (jiff's `fmt::Error::IntoFull`) is the error of input remaining after a parsed value, its payload
  the count of the unparsed bytes.

Errors on jiff's paths that no input reaches through the public API, kept as jiff has them: `fmt_offset_end_of_input`
(every caller of the offset parser sees a byte first: a `+`/`-`/`Z`, or strtime's non-empty input check) and
`fmt_conversion_to_seconds_failed` (only in `fractional_time_to_span`'s fallback, under the `FailedValueSet` context,
which the port reports: `fmt_failed_value_set`)."""

from . import spec
from .offset import OFFSET
from .round import RANK, UNIT, UNITS
from .spec import BOUND, OFFSET_TOTAL_SECONDS_MAX, Case, enum, error, function, option, struct
from .text import SINK, done, push
from .zicc_lang import zicc_function

OPTION_PRECISION = option("i16")

OFFSET_HOURS_MINUTES = struct("offset_hours_minutes", ("hours", "i8"), ("minutes", "i8"))

# the fraction's digit count (jiff's `MAX_PRECISION`)
MAX_PRECISION = 9

# --- the parsers' shared types and errors ---

OPTION_I8 = option("i8")
OPTION_I32 = option("i32")
OPTION_I64 = option("i64")
OPTION_UNIT = option(UNIT)
# a split field's value (`fmt_digits`), and a field's error (jiff's `ParseIntError::InvalidDigit`, or its bounds)
enum("fmt_digits_result", ("value", "i64"), ("invalid_digit", "i32"))
INT_ERROR = enum("fmt_int_error", ("invalid_digit", "i32"), "range")
struct("fmt_parsed_int", ("value", "i64"), ("position", "i64"))
struct("fmt_parsed_fraction", ("nanos", OPTION_I32), ("position", "i64"))

OFFSET_COLON = enum("fmt_offset_colon", "optional", "required", "absent")
OFFSET_PARSER = struct(
    "fmt_offset_parser",
    ("zulu", "bool"),
    ("require_minute", "bool"),
    ("require_second", "bool"),
    ("subminute", "bool"),
    ("subsecond", "bool"),
    ("colon", OFFSET_COLON),
)
OFFSET_NUMERIC = struct(
    "fmt_offset_numeric",
    ("negative", "bool"),
    ("hours", "i8"),
    ("minutes", OPTION_I8),
    ("seconds", OPTION_I8),
    ("nanos", OPTION_I32),
)
PARSED_OFFSET_KIND = enum("fmt_parsed_offset_kind", "zulu", ("numeric", OFFSET_NUMERIC))
OPTION_PARSED_OFFSET_KIND = option(PARSED_OFFSET_KIND)
struct("fmt_parsed_offset_numeric", ("numeric", OFFSET_NUMERIC), ("position", "i64"))
struct("fmt_parsed_offset", ("kind", PARSED_OFFSET_KIND), ("position", "i64"))
struct("fmt_parsed_offset_optional", ("kind", OPTION_PARSED_OFFSET_KIND), ("position", "i64"))
struct("fmt_parsed_offset_value", ("offset", OFFSET), ("position", "i64"))

OFFSET_SIGN_ERROR = enum("fmt_offset_sign_error", "end_of_input", "not_plus_or_minus")
OFFSET_FIELD_ERROR = enum("fmt_offset_field_error", "end_of_input", ("parse", INT_ERROR))

# jiff's `fmt::Error::IntoFull`: input remains after the parsed value (the count of its bytes)
error("fmt_into_full", "i64")
error("fmt_missing_fractional_digits")
error("fmt_offset_end_of_input")
error("fmt_offset_unexpected_letter_offset_no_zulu", "i32")
error("fmt_offset_invalid_sign", OFFSET_SIGN_ERROR)
error("fmt_offset_invalid_hours", OFFSET_FIELD_ERROR)
error("fmt_offset_no_colon_after_hours")
error("fmt_offset_colon_after_hours")
error("fmt_offset_missing_minute_after_hour")
error("fmt_offset_invalid_minutes", OFFSET_FIELD_ERROR)
error("fmt_offset_subminute_precision_not_enabled")
error("fmt_offset_missing_second_after_minute")
error("fmt_offset_invalid_seconds", OFFSET_FIELD_ERROR)
error("fmt_offset_subsecond_precision_not_enabled")
error("fmt_offset_invalid_seconds_fractional")
error("fmt_offset_precision_loss")


def zicc_field(out, count, low, high, end_of_input, fail):
    """zicc_lang statements over the locals `input`, `length` and `position`: the i64 local `out` (bound here) set to
    the `count`-digit field from `position`, checked within `low..=high`, then `position` past it (jiff's
    `parse::split` then `parse::bi64`). The input too short leaves with the statement `end_of_input`; a bad digit or
    the range with `fail(int_error)` (a statement of the `fmt_int_error` expression)."""
    digits = "digits_" + out
    return f"""
    if (position + {count} > length) {{ {end_of_input} }}
    let {out} = 0;
    match fmt_digits(input, position, {count}) as {digits} {{
        value => {{ {out} = {digits}; }},
        invalid_digit => {{ {fail(f"fmt_int_error::invalid_digit({digits})")} }},
    }}
    if ({out} < {low} || {out} > {high}) {{ {fail("fmt_int_error::range")} }}
    position = position + {count};
    """


def zicc_is_digit(byte):
    return f"({byte} >= '0' && {byte} <= '9')"


zicc_function(
    "fmt_digits(input: text, start: i64, count: i64) -> fmt_digits_result",
    f"""
    // jiff's `parse::i64` of the `count` bytes from `start` (all within the input): the first non-digit is the error
    let value = 0;
    for digits (let i = 0; i < count; i = i + 1) {{
        let byte = text_byte(input, start + i);
        if (!{zicc_is_digit("byte")}) {{ return fmt_digits_result::invalid_digit(byte); }}
        value = value * 10 + wrap(byte - '0', i64);
    }}
    return fmt_digits_result::value(value);
    """,
)

zicc_function(
    "fmt_fraction(input: text, start: i64, end: i64) -> i32",
    f"""
    // jiff's `parse::fraction` of the digits `start..end` (one to nine, all digits: none of its errors can occur), as
    // nanoseconds
    let value = 0;
    for digits (let i = start; i < end; i = i + 1) {{ value = value * 10 + wrap(text_byte(input, i) - '0', i64); }}
    for pad (let digit_count = end - start; digit_count < {MAX_PRECISION}; digit_count = digit_count + 1) {{
        value = value * 10;
    }}
    return wrap(value, i32);
    """,
)

zicc_function(
    "fmt_fraction_parse(input: text, position: i64) -> fmt_parsed_fraction !",
    f"""
    // jiff's `parse_temporal_fraction`: a `.` or `,`, then up to nine digits (at least one) as nanoseconds
    let length = text_length(input);
    if (position >= length) {{ return fmt_parsed_fraction{{nanos: none(option_i32), position: position}}; }}
    let byte = text_byte(input, position);
    if (byte != '.' && byte != ',') {{ return fmt_parsed_fraction{{nanos: none(option_i32), position: position}}; }}
    let start = position + 1;
    let end = start;
    while digits (end - start <= 8 && end < length && {zicc_is_digit("text_byte(input, end)")}) {{ end = end + 1; }}
    if (end == start) {{ fail fmt_missing_fractional_digits; }}
    return fmt_parsed_fraction{{nanos: some(option_i32, fmt_fraction(input, start, end)), position: end}};
    """,
)


def _offset_field(out, bound_low, bound_high, variant):
    return zicc_field(
        out,
        2,
        bound_low,
        bound_high,
        f"fail {variant}(fmt_offset_field_error::end_of_input);",
        lambda builder: f"fail {variant}(fmt_offset_field_error::parse({builder}));",
    )


def zicc_separator(has):
    """zicc_lang statements binding the bool `has`: whether another component follows (jiff's `parse_separator`s of
    offsets and times: basic (the bool local `extended` false), two digits; extended, a colon, skipped)."""
    return f"""
    let {has} = false;
    if (extended) {{
        if (position < length && text_byte(input, position) == ':') {{ {has} = true; position = position + 1; }}
    }} else {{
        {has} = position + 2 <= length && {zicc_is_digit("text_byte(input, position)")}
            && {zicc_is_digit("text_byte(input, position + 1)")};
    }}
    """


_NUMERIC = (
    "return fmt_parsed_offset_numeric{numeric: fmt_offset_numeric{negative: negative, hours: wrap(hours, i8), "
    "minutes: minutes, seconds: seconds, nanos: nanos}, position: position};"
)

zicc_function(
    "fmt_offset_parse_numeric(parser: fmt_offset_parser, input: text, start: i64) -> fmt_parsed_offset_numeric !",
    f"""
    // jiff's `Parser::parse_numeric`
    let length = text_length(input);
    let position = start;
    if (position >= length) {{ fail fmt_offset_invalid_sign(fmt_offset_sign_error::end_of_input); }}
    let sign = text_byte(input, position);
    if (sign != '+' && sign != '-') {{ fail fmt_offset_invalid_sign(fmt_offset_sign_error::not_plus_or_minus); }}
    let negative = sign == '-';
    position = position + 1;
    {_offset_field("hours", -25, 25, "fmt_offset_invalid_hours")}
    let extended = false;
    match parser.colon as colon {{
        optional => {{ extended = position < length && text_byte(input, position) == ':'; }},
        required => {{
            if (position < length && text_byte(input, position) != ':') {{ fail fmt_offset_no_colon_after_hours; }}
            extended = true;
        }},
        absent => {{
            if (position < length && text_byte(input, position) == ':') {{ fail fmt_offset_colon_after_hours; }}
        }},
    }}
    let minutes = none(option_i8);
    let seconds = none(option_i8);
    let nanos = none(option_i32);
    {zicc_separator("has_minutes")}
    if (!has_minutes) {{
        if (parser.require_minute || (parser.subminute && parser.require_second)) {{
            fail fmt_offset_missing_minute_after_hour;
        }}
        {_NUMERIC}
    }}
    {_offset_field("parsed_minutes", -59, 59, "fmt_offset_invalid_minutes")}
    minutes = some(option_i8, wrap(parsed_minutes, i8));
    if (!parser.subminute) {{
        if (position < length && text_byte(input, position) == ':')
            {{ fail fmt_offset_subminute_precision_not_enabled; }}
        {_NUMERIC}
    }}
    {zicc_separator("has_seconds")}
    if (!has_seconds) {{
        if (parser.require_second) {{ fail fmt_offset_missing_second_after_minute; }}
        {_NUMERIC}
    }}
    {_offset_field("parsed_seconds", -59, 59, "fmt_offset_invalid_seconds")}
    seconds = some(option_i8, wrap(parsed_seconds, i8));
    if (!parser.subsecond) {{
        if (position < length && (text_byte(input, position) == '.' || text_byte(input, position) == ',')) {{
            fail fmt_offset_subsecond_precision_not_enabled;
        }}
        {_NUMERIC}
    }}
    let fraction = context(fmt_offset_invalid_seconds_fractional, fmt_fraction_parse(input, position));
    nanos = fraction.nanos;
    position = fraction.position;
    {_NUMERIC}
    """,
)

zicc_function(
    "fmt_offset_parse(parser: fmt_offset_parser, input: text, position: i64) -> fmt_parsed_offset !",
    """
    // jiff's offset `Parser::parse`: `Z`/`z` (when the parser allows it) or a numeric offset
    let length = text_length(input);
    if (position >= length) { fail fmt_offset_end_of_input; }
    let byte = text_byte(input, position);
    if (byte == 'Z' || byte == 'z') {
        if (!parser.zulu) { fail fmt_offset_unexpected_letter_offset_no_zulu(byte); }
        return fmt_parsed_offset{kind: fmt_parsed_offset_kind::zulu, position: position + 1};
    }
    let parsed_numeric = fmt_offset_parse_numeric(parser, input, position);
    return fmt_parsed_offset{
        kind: fmt_parsed_offset_kind::numeric(parsed_numeric.numeric), position: parsed_numeric.position
    };
    """,
)

zicc_function(
    "fmt_offset_parse_optional(parser: fmt_offset_parser, input: text, position: i64) -> fmt_parsed_offset_optional !",
    """
    // jiff's `Parser::parse_optional`: an offset only when a `Z`, `z`, `+` or `-` follows
    let absent = fmt_parsed_offset_optional{kind: none(option_fmt_parsed_offset_kind), position: position};
    if (position >= text_length(input)) { return absent; }
    let byte = text_byte(input, position);
    if (byte != 'Z' && byte != 'z' && byte != '+' && byte != '-') { return absent; }
    let parsed = fmt_offset_parse(parser, input, position);
    return fmt_parsed_offset_optional{
        kind: some(option_fmt_parsed_offset_kind, parsed.kind), position: parsed.position
    };
    """,
)

zicc_function(
    "fmt_offset_numeric_to_offset(numeric: fmt_offset_numeric) -> offset !",
    f"""
    // jiff's `Numeric::to_offset`: a fraction of half a second or more rounds up
    let total_seconds = wrap(numeric.hours, i64) * 3600;
    match numeric.minutes as minutes {{
        some => {{ total_seconds = total_seconds + wrap(minutes, i64) * 60; }}, none => {{ }}
    }}
    match numeric.seconds as seconds {{
        some => {{ total_seconds = total_seconds + wrap(seconds, i64); }}, none => {{ }}
    }}
    match numeric.nanos as nanos {{
        some => {{ if (nanos >= 500000000i32) {{ total_seconds = total_seconds + 1; }} }}, none => {{ }}
    }}
    if (numeric.negative) {{ total_seconds = -total_seconds; }}
    if (total_seconds < -{OFFSET_TOTAL_SECONDS_MAX} || total_seconds > {OFFSET_TOTAL_SECONDS_MAX}) {{
        fail fmt_offset_precision_loss;
    }}
    return offset{{seconds: wrap(total_seconds, i32)}};
    """,
)

zicc_function(
    "fmt_parsed_offset_kind_to_offset(kind: fmt_parsed_offset_kind) -> offset !",
    """
    // jiff's `ParsedOffset::to_offset`
    return match kind as numeric_offset {
        zulu => offset{seconds: 0i32}, numeric => fmt_offset_numeric_to_offset(numeric_offset)
    };
    """,
)

zicc_function(
    "fmt_offset_parse_offset(parser: fmt_offset_parser, input: text, position: i64) -> fmt_parsed_offset_value !",
    """
    // an offset parsed and converted (strtime's offset directives)
    let parsed = fmt_offset_parse(parser, input, position);
    return fmt_parsed_offset_value{offset: fmt_parsed_offset_kind_to_offset(parsed.kind), position: parsed.position};
    """,
)


# --- the unit values of a duration's text (jiff's `parse::u64_prefix`, `DurationUnits`) ---

# a parsed u64 (`parse::u64_prefix`): the u64 as the i64 of its bits (none: no digit)
struct("fmt_parsed_u64", ("value", OPTION_I64), ("position", "i64"))
# the parsed values of a duration's units (jiff's `DurationUnits`): each unit's u64 (as the i64 of its bits), the
# fraction of the smallest unit (nanoseconds), the sign (-1, 0 or 1), the smallest and largest units set, and whether
# any value (or the fraction) is nonzero
DURATION_UNITS = struct(
    "fmt_duration_units",
    *[("value_" + unit, "i64") for unit in UNITS],
    ("fraction", OPTION_I32),
    ("sign", "i8"),
    ("min", OPTION_UNIT),
    ("max", OPTION_UNIT),
    ("any_non_zero", "bool"),
)
OUT_OF_ORDER = struct("fmt_out_of_order_units_error", ("found", UNIT), ("previous", UNIT))

error("parse_int_too_big")
error("fmt_conversion_to_seconds_failed", UNIT)
error("fmt_empty_duration")
error("fmt_failed_value_set", UNIT)
error("fmt_invalid_fraction_nanos")
error("fmt_not_allowed_calendar_unit", UNIT)
error("fmt_not_allowed_fractional_unit", UNIT)
error("fmt_out_of_order_units", OUT_OF_ORDER)
error("fmt_overflow_for_unit", UNIT)
error("fmt_overflow_for_unit_fractional", UNIT)
error("fmt_signed_overflow_for_unit", UNIT)

# u64::MAX and i64::MAX in base-1e10 limbs (hi, lo)
_U64_HIGH, _U64_LOW = divmod(2**64 - 1, 10**10)
_I64_HIGH, _I64_LOW = divmod(2**63 - 1, 10**10)

zicc_function(
    "fmt_u64_prefix(input: text, position: i64) -> fmt_parsed_u64 !",
    f"""
    // jiff's `parse::u64_prefix`: up to 21 digits as a u64 (too big past u64::MAX), none when no digit follows; the
    // value accumulates in base-1e10 limbs, then becomes the i64 of the u64's bits
    let length = text_length(input);
    let cursor = position;
    let high = 0;
    let low = 0;
    let count = 0;
    while digits (count <= 20 && cursor < length && {zicc_is_digit("text_byte(input, cursor)")}) {{
        low = low * 10 + wrap(text_byte(input, cursor) - '0', i64);
        high = high * 10 + low / {10**10};
        low = low % {10**10};
        if (high > {_U64_HIGH} || (high == {_U64_HIGH} && low > {_U64_LOW})) {{ fail parse_int_too_big; }}
        count = count + 1;
        cursor = cursor + 1;
    }}
    if (count == 0) {{ return fmt_parsed_u64{{value: none(option_i64), position: position}}; }}
    let fits = high < {_I64_HIGH} || (high == {_I64_HIGH} && low <= {_I64_LOW});
    // past i64::MAX: the value less 2^64, as (high - {_U64_HIGH - 1}) * 1e10 + (low - {10**10 + _U64_LOW + 1})
    let value = fits ? high * {10**10} + low : (high - {_U64_HIGH - 1}) * {10**10} + (low - {10**10 + _U64_LOW + 1});
    return fmt_parsed_u64{{value: some(option_i64, value), position: cursor}};
    """,
)


def zicc_units(param, **set_):
    """The zicc_lang struct literal of the duration units `param` (a parameter or local) with the fields `set_`
    (zicc_lang expressions) replaced (a copy when none is)."""
    names = [field for field, _ in spec.struct_named("fmt_duration_units").fields]
    assert set(set_) <= set(names), set_
    return (
        "fmt_duration_units{" + ", ".join(field + ": " + set_.get(field, param + "." + field) for field in names) + "}"
    )


def _rank(unit):
    return str(RANK[unit]) + "i8"


def _unit_match(value, arm):
    """A zicc_lang `match` of the unit `value` with an arm per unit (`arm(unit)`: the arm's text)."""
    return "match " + value + " as matched_unit { " + ", ".join(unit + " => " + arm(unit) for unit in UNITS) + " }"


zicc_function(
    "fmt_duration_units_new() -> fmt_duration_units",
    "// `DurationUnits::default()`\nreturn fmt_duration_units{"
    + ", ".join("value_" + unit + ": 0" for unit in UNITS)
    + ", fraction: none(option_i32), sign: 0i8, min: none(option_unit), max: none(option_unit), any_non_zero: false};",
)

zicc_function(
    "fmt_duration_units_value(units: fmt_duration_units, unit: unit) -> i64",
    "// the unit's value (the i64 of the u64's bits)\nreturn "
    + _unit_match("unit", lambda unit: "units.value_" + unit)
    + ";",
)

zicc_function(
    "fmt_duration_units_get_min(units: fmt_duration_units) -> option_unit",
    "// `DurationUnits::get_min`\nreturn units.min;",
)

_SET_VALUE = {"min": "some(option_unit, unit)", "max": "maximum", "any_non_zero": "non_zero"}

zicc_function(
    "fmt_duration_units_set_unit_value(units: fmt_duration_units, unit: unit, value: i64) -> fmt_duration_units !",
    f"""
    // `DurationUnits::set_unit_value`: units from the largest to the smallest, each once
    match units.min as minimum {{
        some => {{
            if (unit_rank(minimum) <= unit_rank(unit)) {{
                fail fmt_out_of_order_units(fmt_out_of_order_units_error{{found: unit, previous: minimum}});
            }}
        }},
        none => {{ }},
    }}
    let maximum = match units.max as current {{ some => some(option_unit, current), none => some(option_unit, unit) }};
    let non_zero = units.any_non_zero || value != 0;
    {_unit_match(
        "unit", lambda unit: "{ return " + zicc_units("units", **_SET_VALUE, **{"value_" + unit: "value"}) + "; }"
    )}
    """,
)

zicc_function(
    "fmt_duration_units_set_fraction(units: fmt_duration_units, fraction: i32) -> fmt_duration_units !",
    f"""
    // `DurationUnits::set_fraction`: the fraction of the smallest unit, an hour or smaller (no nanoseconds)
    match units.min as minimum {{
        some => {{
            if (unit_rank(minimum) > {_rank("hour")} || unit_rank(minimum) == {_rank("nanosecond")}) {{
                fail fmt_not_allowed_fractional_unit(minimum);
            }}
        }},
        none => {{ }},
    }}
    let non_zero = units.any_non_zero || fraction != 0i32;
    return {zicc_units("units", fraction="some(option_i32, fraction)", any_non_zero="non_zero")};
    """,
)

zicc_function(
    "fmt_duration_units_set_sign(units: fmt_duration_units, sign: i8) -> fmt_duration_units",
    "// `DurationUnits::set_sign`\nreturn " + zicc_units("units", sign="sign") + ";",
)

zicc_function(
    "fmt_duration_units_get_sign(units: fmt_duration_units) -> i8",
    "// `DurationUnits::get_sign`: zero when every value is\nreturn units.any_non_zero ? units.sign : 0i8;",
)

zicc_function(
    "fmt_duration_units_get_unit_value(units: fmt_duration_units, unit: unit) -> i64 !",
    """
    // `DurationUnits::get_unit_value`: the unit's value signed (a u64 past i64::MAX overflows, but for |i64::MIN|
    // when negative)
    let value = fmt_duration_units_value(units, unit);
    let negative = fmt_duration_units_get_sign(units) < 0i8;
    if (value < 0) {
        let i64_min = -(1 << 62) * 2;
        if (negative && value == i64_min) { return value; }
        fail fmt_signed_overflow_for_unit(unit);
    }
    return negative ? -value : value;
    """,
)

zicc_function(
    "fmt_duration_units_get_fraction(units: fmt_duration_units) -> option_i32",
    """
    // `DurationUnits::get_fraction`: signed
    let negative = fmt_duration_units_get_sign(units) < 0i8;
    return match units.fraction as fraction {
        some => some(option_i32, negative ? -fraction : fraction), none => none(option_i32)
    };
    """,
)

zicc_function(
    "fmt_duration_units_min_max(units: fmt_duration_units) -> unit_range_error !",
    """
    // `DurationUnits::get_min_max_units` (as a unit pair: `smallest`, `largest`)
    match units.min as smallest {
        some => {
            match units.max as largest {
                some => { return unit_range_error{smallest: smallest, largest: largest}; },
                none => { fail fmt_empty_duration; },
            }
        },
        none => { fail fmt_empty_duration; },
    }
    """,
)

# i64::MAX / 3600 and / 60 (Rust's truncation; i64::MIN's are their negations)
_HOURS_MAX = (2**63 - 1) // 3600
_MINUTES_MAX_HIGH, _MINUTES_MAX_LOW = _HOURS_MAX, (2**63 - 1) // 60 - _HOURS_MAX * 60

zicc_function(
    "fmt_duration_unit_value(unit: unit, value: i64) -> signed_duration !",
    f"""
    // jiff's `duration_unit_value`: the value of an hour, minute, second or subsecond unit as a duration
    let minutes_max = {_MINUTES_MAX_HIGH} * 60 + {_MINUTES_MAX_LOW};
    match unit as matched_unit {{
        hour => {{
            if (value > {_HOURS_MAX} || value < -{_HOURS_MAX}) {{ fail fmt_conversion_to_seconds_failed(unit::hour); }}
            return signed_duration_from_secs(value * 3600);
        }},
        minute => {{
            if (value > minutes_max || value < -minutes_max) {{ fail fmt_conversion_to_seconds_failed(unit::minute); }}
            return signed_duration_from_secs(value * 60);
        }},
        second => {{ return signed_duration_from_secs(value); }},
        millisecond => {{ return signed_duration_from_millis(value); }},
        microsecond => {{ return signed_duration_from_micros(value); }},
        nanosecond => {{ return signed_duration_from_nanos(value); }},
        day => {{ fail fmt_not_allowed_calendar_unit(unit); }},
        week => {{ fail fmt_not_allowed_calendar_unit(unit); }},
        month => {{ fail fmt_not_allowed_calendar_unit(unit); }},
        year => {{ fail fmt_not_allowed_calendar_unit(unit); }},
    }}
    """,
)

zicc_function(
    "fmt_fractional_duration(unit: unit, fraction: i32) -> signed_duration !",
    """
    // jiff's `fractional_duration`: the fraction (nanoseconds of the unit's one) of an hour, minute, second,
    // millisecond or microsecond
    let fraction_i64 = wrap(fraction, i64);
    match unit as matched_unit {
        hour => { return signed_duration_from_nanos(fraction_i64 * 3600); },
        minute => { return signed_duration_from_nanos(fraction_i64 * 60); },
        second => { return signed_duration_from_nanos(fraction_i64); },
        millisecond => { return signed_duration_from_nanos(fraction_i64 / 1000); },
        microsecond => { return signed_duration_from_nanos(fraction_i64 / 1000000); },
        nanosecond => { fail fmt_not_allowed_fractional_unit(unit); },
        day => { fail fmt_not_allowed_fractional_unit(unit); },
        week => { fail fmt_not_allowed_fractional_unit(unit); },
        month => { fail fmt_not_allowed_fractional_unit(unit); },
        year => { fail fmt_not_allowed_fractional_unit(unit); },
    }
    """,
)

zicc_function(
    "fmt_fractional_time_to_duration(unit: unit, value: i64, fraction: i32) -> signed_duration !",
    """
    // jiff's `fractional_time_to_duration`
    let whole = fmt_duration_unit_value(unit, value);
    let fractional = fmt_fractional_duration(unit, fraction);
    match signed_duration_checked_add(whole, fractional) as sum {
        some => { return sum; },
        none => { fail fmt_overflow_for_unit_fractional(unit); },
    }
    """,
)


def _span_copy(param):
    return (
        "span{" + ", ".join(field + ": " + param + "." + field for field, _ in spec.struct_named("span").fields) + "}"
    )


def _clamp_step(rank, field, per, bound):
    """A step of `fractional_time_to_span` for a unit of `per` seconds (hours, minutes): the whole units of the
    duration `seconds`/`nanoseconds` set on the span `result_span`, within the field's bound (the rest stays in the
    duration).
    """
    maximum = BOUND[bound].max
    return f"""
    if (rank >= {rank} && (seconds != 0 || nanoseconds != 0)) {{
        let whole_{field} = seconds / {per};
        seconds = seconds % {per};
        if (whole_{field} > {maximum}) {{
            seconds = seconds + (whole_{field} - {maximum}) * {per};
            whole_{field} = {maximum};
        }} else if (whole_{field} < -{maximum}) {{
            seconds = seconds + (whole_{field} + {maximum}) * {per};
            whole_{field} = -{maximum};
        }}
        result_span = span_try_{field}(result_span, whole_{field});
    }}
    """


def _sub_step(rank, field, per):
    """A subsecond step of `fractional_time_to_span` (milliseconds, microseconds: `per` per second): the whole units
    within the field's bound (`limit` seconds of them) set on `result_span`, the rest left in `seconds`/`nanoseconds`.
    """
    nanoseconds_per_unit = 10**9 // per
    return f"""
    if (rank >= {rank} && (seconds != 0 || nanoseconds != 0)) {{
        let whole_{field} = 0;
        if (seconds > limit || (seconds == limit && nanoseconds / {nanoseconds_per_unit} > 0)) {{
            whole_{field} = limit * {per};
            seconds = seconds - limit;
        }} else if (seconds < -limit || (seconds == -limit && nanoseconds / {nanoseconds_per_unit} < 0)) {{
            whole_{field} = -limit * {per};
            seconds = seconds + limit;
        }} else {{
            whole_{field} = seconds * {per} + nanoseconds / {nanoseconds_per_unit};
            seconds = 0;
            nanoseconds = nanoseconds % {nanoseconds_per_unit};
        }}
        result_span = span_try_{field}(result_span, whole_{field});
    }}
    """


assert BOUND["span_milliseconds"].max == BOUND["delta_seconds"].max * 1000
assert BOUND["span_microseconds"].max == BOUND["delta_seconds"].max * 10**6
_SECONDS = BOUND["delta_seconds"].max
_I64_SECONDS, _I64_NANOS = divmod(2**63 - 1, 10**9)

zicc_function(
    "fmt_fractional_time_to_span(unit: unit, value: i64, fraction: i32, span: span) -> span !",
    f"""
    // jiff's `fractional_time_to_span`: the unit's value and fraction as a duration, spread over the span's units
    // from the unit down (each within its bound, the rest carried on), the last nanoseconds as they are
    let duration = fmt_fractional_time_to_duration(unit, value, fraction);
    let seconds = duration.secs;
    let nanoseconds = wrap(duration.nanos, i64);
    let rank = unit_rank(unit);
    let limit = {_SECONDS};
    let result_span = {_span_copy("span")};
    {_clamp_step(_rank("hour"), "hours", 3600, "span_hours")}
    {_clamp_step(_rank("minute"), "minutes", 60, "span_minutes")}
    if (rank >= {_rank("second")} && (seconds != 0 || nanoseconds != 0)) {{
        let whole_seconds = seconds;
        seconds = 0;
        if (whole_seconds > limit) {{
            seconds = whole_seconds - limit;
            whole_seconds = limit;
        }} else if (whole_seconds < -limit) {{
            seconds = whole_seconds + limit;
            whole_seconds = -limit;
        }}
        result_span = span_try_seconds(result_span, whole_seconds);
    }}
    {_sub_step(_rank("millisecond"), "milliseconds", 1000)}
    {_sub_step(_rank("microsecond"), "microseconds", 10**6)}
    if (seconds != 0 || nanoseconds != 0) {{
        let wide = seconds > {_I64_SECONDS} || seconds < -{_I64_SECONDS}
            || (seconds == {_I64_SECONDS} && nanoseconds > {_I64_NANOS})
            || (seconds == -{_I64_SECONDS} && nanoseconds < -{_I64_NANOS + 1});
        if (wide) {{ fail fmt_invalid_fraction_nanos; }}
        result_span = context(
            fmt_invalid_fraction_nanos, span_try_nanoseconds(result_span, seconds * 1000000000 + nanoseconds)
        );
    }}
    return result_span;
    """,
)

_SPAN_FIELD = {"year": "years", "month": "months", "week": "weeks", "day": "days", "hour": "hours"}
_SPAN_FIELD.update({"minute": "minutes", "second": "seconds", "millisecond": "milliseconds"})
_SPAN_FIELD.update({"microsecond": "microseconds", "nanosecond": "nanoseconds"})
_SPAN_PRIMITIVE = dict(spec.struct_named("span").fields)


def _general_unit(unit):
    """`to_span_general`'s step for the unit `unit`: its value set on the span `result_span` (a time unit's failure
    falls back to `fractional_time_to_span`, but for nanoseconds)."""
    field = _SPAN_FIELD[unit]
    if RANK[unit] > RANK["hour"] or unit == "nanosecond":
        set_ = (
            f"result_span = context(fmt_failed_value_set(unit::{unit}), span_try_{field}(result_span, signed_{unit}));"
        )
    else:
        fallback = f"fmt_fractional_time_to_span(unit::{unit}, signed_{unit}, 0i32, result_span)"
        set_ = f"""
        match catch(span_try_{field}(result_span, signed_{unit})) as attempt_{unit} {{
            ok => {{ result_span = attempt_{unit}; }},
            err => {{
                result_span = context(fmt_failed_value_set(unit::{unit}), {fallback});
            }},
        }}
        """
    return f"""
    if (units.value_{unit} != 0) {{
        let signed_{unit} = fmt_duration_units_get_unit_value(units, unit::{unit});
        {set_}
    }}
    """


zicc_function(
    "fmt_duration_units_to_span_general(units: fmt_duration_units) -> span !",
    "// `DurationUnits::to_span_general`: each unit's value checked (an hour or smaller one past its bound spread\n"
    "// over the smaller units, which the next units' values then replace, as in jiff), then the fraction's\n"
    "let range = fmt_duration_units_min_max(units);\nlet result_span = span_new();\n"
    + "".join(_general_unit(unit) for unit in reversed(UNITS))
    + """
    match fmt_duration_units_get_fraction(units) as fraction {
        some => {
            let smallest_value = fmt_duration_units_get_unit_value(units, range.smallest);
            result_span = fmt_fractional_time_to_span(range.smallest, smallest_value, fraction, result_span);
        },
        none => { },
    }
    return result_span;
    """,
)


def _big(field, limit):
    """A bool: the u64 of the unit field `field` is past `limit`."""
    return f"(units.{field} < 0 || units.{field} > {limit})"


zicc_function(
    "fmt_duration_units_to_span(units: fmt_duration_units) -> span !",
    "// `DurationUnits::to_span`: every value within the smallest bound (no fraction) as it is, else the general\n"
    "let has_fraction = match units.fraction as fraction { some => true, none => false };\n"
    "let no_max = match units.max as largest { some => false, none => true };\n"
    "let general = has_fraction || no_max\n"
    + "".join("    || " + _big("value_" + unit, BOUND["span_years"].max) + "\n" for unit in UNITS)
    + ";\n"
    + "if (general) { return fmt_duration_units_to_span_general(units); }\n"
    + "return span{sign: fmt_duration_units_get_sign(units), "
    + ", ".join(
        f"{_SPAN_FIELD[unit]}: wrap(units.value_{unit}, {_SPAN_PRIMITIVE[_SPAN_FIELD[unit]]})"
        for unit in reversed(UNITS)
    )
    + "};",
)


def _signed_duration_unit(unit, make):
    """`to_signed_duration_general`'s step for the unit `unit`: its duration (`make(value)`, an option when the text
    starts with `?`) added to `total`."""
    optional = make.startswith("?")
    made = make.lstrip("?").replace("@", f"signed_{unit}")
    add = f"""
        match signed_duration_checked_add(total, duration_{unit}) as sum_{unit} {{
            some => {{ total = sum_{unit}; }},
            none => {{ fail fmt_overflow_for_unit(unit::{unit}); }},
        }}
    """
    if optional:
        body = f"""
        match {made} as duration_{unit} {{
            some => {{ {add} }},
            none => {{ fail fmt_overflow_for_unit(unit::{unit}); }},
        }}
        """
    else:
        body = f"let duration_{unit} = {made};\n{add}"
    return f"""
    if (units.value_{unit} != 0) {{
        let signed_{unit} = fmt_duration_units_get_unit_value(units, unit::{unit});
        {body}
    }}
    """


zicc_function(
    "fmt_duration_units_to_signed_duration_general(units: fmt_duration_units) -> signed_duration !",
    f"""
    // `DurationUnits::to_signed_duration_general`: no unit above hours; each unit's value, then the fraction's, added
    let range = fmt_duration_units_min_max(units);
    if (unit_rank(range.largest) > {_rank("hour")}) {{ fail fmt_not_allowed_calendar_unit(range.largest); }}
    let total = signed_duration_zero();
    {_signed_duration_unit("hour", "?signed_duration_try_from_hours(@)")}
    {_signed_duration_unit("minute", "?signed_duration_try_from_mins(@)")}
    {_signed_duration_unit("second", "signed_duration_from_secs(@)")}
    {_signed_duration_unit("millisecond", "signed_duration_from_millis(@)")}
    {_signed_duration_unit("microsecond", "signed_duration_from_micros(@)")}
    {_signed_duration_unit("nanosecond", "signed_duration_from_nanos(@)")}
    match fmt_duration_units_get_fraction(units) as fraction {{
        some => {{
            let fraction_duration = fmt_fractional_duration(range.smallest, fraction);
            match signed_duration_checked_add(total, fraction_duration) as sum {{
                some => {{ total = sum; }},
                none => {{ fail fmt_overflow_for_unit_fractional(range.smallest); }},
            }}
        }},
        none => {{ }},
    }}
    return total;
    """,
)

_TIME_UNITS = ["nanosecond", "microsecond", "millisecond", "second", "minute", "hour"]

zicc_function(
    "fmt_duration_units_to_signed_duration(units: fmt_duration_units) -> signed_duration !",
    "// `DurationUnits::to_signed_duration`: units of an hour or smaller, each at most 999 (no fraction), summed;\n"
    "// else the general\n"
    "let has_fraction = match units.fraction as fraction { some => true, none => false };\n"
    + f"let big_max = match units.max as largest {{ some => unit_rank(largest) > {_rank('hour')}, none => true }};\n"
    + "let general = has_fraction || big_max\n"
    + "".join("    || " + _big("value_" + unit, 999) + "\n" for unit in _TIME_UNITS)
    + ";\n"
    + """
    if (general) { return fmt_duration_units_to_signed_duration_general(units); }
    let seconds = units.value_hour * 3600 + units.value_minute * 60 + units.value_second;
    let nanoseconds = units.value_millisecond * 1000000 + units.value_microsecond * 1000 + units.value_nanosecond;
    let negative = fmt_duration_units_get_sign(units) < 0i8;
    return signed_duration{
        secs: negative ? -seconds : seconds, nanos: wrap(negative ? -nanoseconds : nanoseconds, i32)
    };
    """,
)


@function(
    "fraction_print",
    [("precision", OPTION_PRECISION), ("nanos", "i32"), ("sink", SINK)],
    "i64",
    calls=["sink_push", "sink_length"],
)
def fraction_print(context):
    use = context.use
    trim = context.loop(
        "trim",
        context.if_(
            context.or_(
                context.equal(use("end"), context.constant_i64(0)),
                context.not_equal(context.remainder(use("trimmed"), context.constant_i64(10)), context.constant_i64(0)),
            ),
            context.break_("trim"),
        ),
        context.set(use("trimmed"), context.divide(use("trimmed"), context.constant_i64(10))),
        context.set(use("end"), context.subtract(use("end"), context.constant_i64(1))),
    )
    given = context.if_(
        context.less(context.wrap(use("given_precision"), "i64"), context.constant_i64(MAX_PRECISION)),
        context.set(use("end"), context.wrap(use("given_precision"), "i64")),
    )
    return context.sequence(
        context.let("nanoseconds", context.wrap(context.parameter("nanos"), "i64")),
        context.let("trimmed", context.wrap(context.parameter("nanos"), "i64")),
        context.let("end", context.constant_i64(MAX_PRECISION)),
        context.match(context.parameter("precision"), [("some", given), ("none", trim)], bind="given_precision"),
        context.let("power", context.constant_i64(10 ** (MAX_PRECISION - 1))),
        context.let("i", context.constant_i64(0)),
        context.loop(
            "digits",
            context.if_(context.greater_or_equal(use("i"), use("end")), context.break_("digits")),
            push(
                context,
                "sink",
                context.wrap(
                    context.add(
                        context.constant_i64(ord("0")),
                        context.remainder(context.divide(use("nanoseconds"), use("power")), context.constant_i64(10)),
                    ),
                    "i32",
                ),
            ),
            context.set(use("power"), context.divide(use("power"), context.constant_i64(10))),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        done(context, "sink"),
    )


@function("offset_round_to_nearest_minute", [("offset", OFFSET)], OFFSET_HOURS_MINUTES)
def offset_round_to_nearest_minute(context):
    use = context.use

    def hours_minutes():
        return context.new(
            OFFSET_HOURS_MINUTES, hours=context.wrap(use("hours"), "i8"), minutes=context.wrap(use("minutes"), "i8")
        )

    return context.sequence(
        context.let("total", context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")),
        context.if_(
            context.less(use("total"), context.constant_i64(0)), context.set(use("total"), context.negate(use("total")))
        ),
        context.let("hours", context.divide(use("total"), context.constant_i64(3600))),
        context.let(
            "minutes",
            context.remainder(context.divide(use("total"), context.constant_i64(60)), context.constant_i64(60)),
        ),
        context.if_(
            context.less(context.remainder(use("total"), context.constant_i64(60)), context.constant_i64(30)),
            context.return_(hours_minutes()),
        ),
        context.if_(
            context.equal(use("minutes"), context.constant_i64(59)),
            context.sequence(
                context.set(use("hours"), context.add(use("hours"), context.constant_i64(1))),
                context.set(use("minutes"), context.constant_i64(0)),
                context.if_(
                    context.greater(use("hours"), context.constant_i64(25)),
                    context.sequence(
                        context.set(use("hours"), context.constant_i64(25)),
                        context.set(use("minutes"), context.constant_i64(59)),
                    ),
                ),
            ),
            context.set(use("minutes"), context.add(use("minutes"), context.constant_i64(1))),
        ),
        context.return_(hours_minutes()),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


def some(value):
    return {"some": value}


NONE = {"none": None}

for _nanoseconds in [0, 1, 10, 100_000_000, 123_456_789, 120_000_000, 999_999_999, 5_000, 900_000_001]:
    for _precision in [NONE, some(0), some(1), some(3), some(6), some(8), some(9), some(10), some(255)]:
        case("fraction_print", _precision, _nanoseconds)
for _seconds in [0, 29, 30, 59, 60, 89, 90, 3599, 3570, 19800, 19829, 19830, -29, -30, -3570, -19830]:
    case("offset_round_to_nearest_minute", {"seconds": _seconds})
for _seconds in [
    25 * 3600 + 59 * 60 + 29,
    25 * 3600 + 59 * 60 + 30,
    25 * 3600 + 59 * 60 + 59,
    25 * 3600 + 58 * 60 + 59,
]:
    case("offset_round_to_nearest_minute", {"seconds": _seconds})
    case("offset_round_to_nearest_minute", {"seconds": -_seconds})


def offset_parser(require_minute, require_second, colon):
    """An offset parser of strtime's directives (no Zulu, subminute but no subsecond precision)."""
    return {
        "zulu": False,
        "require_minute": require_minute,
        "require_second": require_second,
        "subminute": True,
        "subsecond": False,
        "colon": colon,
    }


# strtime's offset directives, by their configuration
STRTIME_OFFSETS = {
    "%z": offset_parser(True, False, "absent"),
    "%:z": offset_parser(True, False, "required"),
    "%::z": offset_parser(True, True, "required"),
    "%:::z": offset_parser(False, False, "required"),
}
_OFFSET_INPUTS = {
    "%z": [
        "+0530",
        "-0530",
        "-055959",
        "+2559",
        "-2559",
        "+0000",
        "-0000",
        "+2600",
        "+9900",
        "+0560",
        "+0599",
        "+053060",
        "+05:30",
        "+05",
        "+05a0",
        "x",
        "\u00e90530",
        "Z",
        "z",
        "+",
        "-",
        "+5",
        "+0a30",
        "+05a",
        "+053015.5",
        "+053015,5",
        "+a530",
        "+-530",
    ],
    "%:z": [
        "+05:30",
        "-05:30:15",
        "+0530",
        "+05:3",
        "+05:30:1",
        "+05:30:15,5",
        "+05:30:15.123",
        "+05:3x",
        "+05:x0",
        "+",
        "+05",
        "+05:",
        "+25:59:59",
        "-25:59:59",
        "+05:30:",
        "+05:30:6x",
    ],
    "%::z": ["+05:30:15", "-25:59:59", "+05:30", "+05", "+05:30:1", "+0530", "+05:30:60"],
    "%:::z": ["+05", "-05", "+05:30", "-05:30:15", "-05:3x", "+05:30:", "+5", "+26", "+05:", "+0530", "Z"],
}
for _directive, _inputs in _OFFSET_INPUTS.items():
    for _input in _inputs:
        case("fmt_offset_parse_offset", STRTIME_OFFSETS[_directive], _input, 0)

# --- the oracle (oracle.py) ---


def rust_precision(precision):
    """An `option(i16)` (a precision) as a Rust `Option` of an integer literal (its type inferred by the helper taking
    it: the oracle's precision helpers check it is a `u8`, as the port's setter does)."""
    return "Some({})".format(precision["some"]) if "some" in precision else "None"


ORACLE = {
    "fraction_print": "fmt_fraction({OP0}, {a1})",
    "offset_round_to_nearest_minute": "fmt_round_minute({O0})",
    "fmt_offset_parse_offset": "fmt_strtime_offset({OFP0}, {a1}, {a2})",
}


def _rust_offset_parser(parser):
    """An offset parser as the strtime directive of its configuration (a Rust string literal)."""
    (directive,) = [directive for directive, candidate in STRTIME_OFFSETS.items() if candidate == parser]
    return '"' + directive + '"'


ORACLE_ARGS = {OPTION_PRECISION: ("OP", rust_precision), OFFSET_PARSER: ("OFP", _rust_offset_parser)}

ORACLE_ENUM_ARGS = {}

# `fmt_fraction`: `write_fraction` as a time's printing shows it (what follows `00:00:00` and its `.`);
# `fmt_round_minute`: `round_to_nearest_minute` as a timestamp's offset printing shows it (`+hh:mm`).
ORACLE_OUT = """
fn fmt_fraction(precision: Option<i64>, nanos: i32) -> String {
    let precision = precision.map(|p| u8::try_from(p).unwrap());
    let t = jiff::civil::Time::new(0, 0, 0, nanos).unwrap();
    let s = jiff::fmt::temporal::DateTimePrinter::new().precision(precision).time_to_string(&t);
    let rest = s.strip_prefix("00:00:00").unwrap();
    rest.strip_prefix('.').unwrap_or(rest).to_string()
}

struct HoursMinutes(i8, i8);

impl Out for HoursMinutes {
    fn out(&self) -> String {
        format!("{{\\"hours\\":{},\\"minutes\\":{}}}", self.0, self.1)
    }
}

// `fmt_strtime_offset`: strtime's offset directive over the whole input (from the position 0), the error's text
// after strtime's contexts
struct FmtOffsetValue(jiff::tz::Offset, usize);

impl Out for FmtOffsetValue {
    fn out(&self) -> String {
        format!("{{\\"offset\\":{},\\"position\\":{}}}", self.0.out(), self.1)
    }
}

fn fmt_strtime_offset(directive: &str, input: &str, pos: i64) -> Result<FmtOffsetValue, String> {
    assert_eq!(pos, 0);
    match jiff::fmt::strtime::parse(directive, input) {
        Ok(tm) => Ok(FmtOffsetValue(tm.offset().unwrap(), input.len())),
        Err(e) => {
            let prefix = format!("strptime parsing failed: {} failed: ", directive);
            Err(e.to_string().strip_prefix(&prefix).unwrap().to_string())
        }
    }
}

fn fmt_round_minute(offset: jiff::tz::Offset) -> HoursMinutes {
    let s = jiff::fmt::temporal::DateTimePrinter::new()
        .timestamp_with_offset_to_string(&jiff::Timestamp::UNIX_EPOCH, offset);
    let tail = &s[s.len() - 5..];
    HoursMinutes(tail[0..2].parse().unwrap(), tail[3..5].parse().unwrap())
}
"""


# --- the oracle's error texts (oracle.error_of) ---

_SIMPLE_ESCAPES = {"t": 9, "n": 10, "r": 13, "'": 39, '"': 34, "\\": 92, "0": 0}


def unescape(text):
    """The bytes of jiff's escaped text (`util::escape`'s `Byte` and `Bytes`: `\\xNN`, `\\u{N}`, the simple escapes,
    any other character as itself)."""
    out, i = bytearray(), 0
    while i < len(text):
        ch = text[i]
        if ch != "\\":
            out += ch.encode()
            i += 1
        elif text[i + 1] == "x":
            out.append(int(text[i + 2 : i + 4], 16))
            i += 4
        elif text[i + 1] == "u":
            end = text.index("}", i)
            out += chr(int(text[i + 3 : end], 16)).encode()
            i = end + 1
        else:
            out.append(_SIMPLE_ESCAPES[text[i + 1]])
            i += 2
    return bytes(out)


def byte_of(text):
    """The byte of jiff's escaped byte (`escape::Byte`)."""
    (byte,) = unescape(text)
    return byte


def int_error_of(text):
    """The `fmt_int_error` of a field's cause: an invalid digit, or the field's bounds error."""
    if text.startswith("invalid digit, expected 0-9 but got "):
        return {"invalid_digit": byte_of(text[len("invalid digit, expected 0-9 but got ") :])}
    assert "is not in the required range" in text, text
    return "range"


_INTO_FULL_PREFIX = "parsed value '"
_INTO_FULL_MIDDLE = "', but unparsed input \""
_INTO_FULL_END = '" remains (expected no unparsed input)'
_FIXED = {
    "found decimal after seconds component, but did not find any digits after decimal": "fmt_missing_fractional_digits",
    "expected UTC offset, but found end of input": "fmt_offset_end_of_input",
    "parsed hour component of time zone offset, but could not find required colon separator": (
        "fmt_offset_no_colon_after_hours"
    ),
    "parsed hour component of time zone offset, but found colon after hours which is not allowed": (
        "fmt_offset_colon_after_hours"
    ),
    "parsed hour component of time zone offset, but could not find required minute component": (
        "fmt_offset_missing_minute_after_hour"
    ),
    "subminute precision for UTC numeric offset is not enabled in this context (must provide only integral minutes)": (
        "fmt_offset_subminute_precision_not_enabled"
    ),
    "parsed hour and minute components of time zone offset, but could not find required second component": (
        "fmt_offset_missing_second_after_minute"
    ),
    "subsecond precision for UTC numeric offset is not enabled in this context (must provide only integral minutes "
    "or seconds)": "fmt_offset_subsecond_precision_not_enabled",
    "due to precision loss from fractional seconds, time zone offset is rounded to a value that is out of bounds": (
        "fmt_offset_precision_loss"
    ),
}
_SIGN = {
    "expected UTC numeric offset, but found end of input": "end_of_input",
    "expected `+` or `-` sign at start of UTC numeric offset": "not_plus_or_minus",
}
# the numeric components' contexts: (context, its end of input, its parse context)
_FIELDS = [
    (
        "fmt_offset_invalid_hours",
        "failed to parse hours in UTC numeric offset: ",
        "expected two digit hour after sign, but found end of input",
        "failed to parse hours (requires a two digit integer): ",
    ),
    (
        "fmt_offset_invalid_minutes",
        "failed to parse minutes in UTC numeric offset: ",
        "expected two digit minute after hours, but found end of input",
        "failed to parse minutes (requires a two digit integer): ",
    ),
    (
        "fmt_offset_invalid_seconds",
        "failed to parse seconds in UTC numeric offset: ",
        "expected two digit second after minutes, but found end of input",
        "failed to parse seconds (requires a two digit integer): ",
    ),
]
_NO_ZULU_START = "found `"
_NO_ZULU_END = "` where a numeric UTC offset was expected (this context does not permit the Zulu offset)"


# the duration units' errors: (text pattern, variant), `{u}` a unit's singular name, `{us}` its plural
_UNIT_ERRORS = [
    ("converting {us} to seconds overflows a signed 64-bit integer", "fmt_conversion_to_seconds_failed"),
    ("failed to set value for {u} unit on span", "fmt_failed_value_set"),
    (
        "parsing calendar units ({us} in this case) in this context is not supported (perhaps try parsing into a "
        "`jiff::Span` instead)",
        "fmt_not_allowed_calendar_unit",
    ),
    ("fractional {us} are not supported", "fmt_not_allowed_fractional_unit"),
    ("accumulated duration overflowed when adding value to unit {u}", "fmt_overflow_for_unit"),
    ("accumulated duration overflowed when adding fractional value to unit {u}", "fmt_overflow_for_unit_fractional"),
    ("value for {us} is too big (or small) to fit into a signed 64-bit integer", "fmt_signed_overflow_for_unit"),
]
_OUT_OF_ORDER = (
    "found value with unit {} after unit {}, but units must be written from largest to smallest (and they can't be "
    "repeated)"
)
_UNIT_FIXED = {
    "number too big to parse into 64-bit integer": "parse_int_too_big",
    "no parsed duration components": "fmt_empty_duration",
    "failed to set nanosecond value from fractional component": "fmt_invalid_fraction_nanos",
}


def _unit_error(text):
    """The `[variant, payload]` of a duration units' error (a context's: its text, then its cause), or None."""
    head = text.split(": ", 1)[0]
    if head in _UNIT_FIXED:
        return [_UNIT_FIXED[head], None]
    for unit in UNITS:
        for pattern, variant in _UNIT_ERRORS:
            if head == pattern.format(u=unit, us=unit + "s"):
                return [variant, unit]
        for previous in UNITS:
            if head == _OUT_OF_ORDER.format(unit, previous):
                return ["fmt_out_of_order_units", {"found": unit, "previous": previous}]
    return None


def oracle_error(text):
    """The `[variant, payload]` of a shared parser error's text (fmt::Error::IntoFull, the fraction's, the offset
    parser's), or None for another error's."""
    if text.startswith(_INTO_FULL_PREFIX) and text.endswith(_INTO_FULL_END):
        unparsed = text[text.index(_INTO_FULL_MIDDLE) + len(_INTO_FULL_MIDDLE) : -len(_INTO_FULL_END)]
        return ["fmt_into_full", len(unescape(unparsed))]
    if text in _FIXED:
        return [_FIXED[text], None]
    found = _unit_error(text)
    if found is not None:
        return found
    if text.startswith("failed to parse sign in UTC numeric offset: "):
        return ["fmt_offset_invalid_sign", _SIGN[text[len("failed to parse sign in UTC numeric offset: ") :]]]
    if text.startswith("failed to parse fractional seconds in UTC numeric offset: "):
        rest = text[len("failed to parse fractional seconds in UTC numeric offset: ") :]
        assert _FIXED[rest] == "fmt_missing_fractional_digits", text
        return ["fmt_offset_invalid_seconds_fractional", None]
    for variant, context, end_of_input, parse in _FIELDS:
        if text.startswith(context):
            rest = text[len(context) :]
            if rest == end_of_input:
                return [variant, "end_of_input"]
            assert rest.startswith(parse), text
            return [variant, {"parse": int_error_of(rest[len(parse) :])}]
    if text.startswith(_NO_ZULU_START) and text.endswith(_NO_ZULU_END):
        return ["fmt_offset_unexpected_letter_offset_no_zulu", byte_of(text[len(_NO_ZULU_START) : -len(_NO_ZULU_END)])]
    return None
