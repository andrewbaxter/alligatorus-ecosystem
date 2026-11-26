"""Unsigned durations: Rust's `std::time::Duration` (`core::time::Duration`) as jiff's public API takes and returns
it (jiff's `UnsignedDuration`: src/duration.rs, signed_duration.rs, span.rs, timestamp.rs, zoned.rs, civil/*.rs,
tz/offset.rs, fmt/util.rs, fmt/temporal, fmt/friendly).

- `unsigned_duration{secs, nanos}`: the u64 seconds as the i64 of their bits (fmt_util.py's convention for a u64,
  `fmt_u64_prefix`) and the nanoseconds (0 to 999,999,999). There is no u64 prim: the bit pattern is the u64's one
  representation (every u64 value, those past `i64::MAX` too) in the prims every target has. The u64 operations
  (`u64_less`, `u64_add`, `u64_checked_add`, `u64_checked_sub`, `u64_divide`, `u64_remainder`, `u64_multiply`) are
  written so no intermediate leaves the i64 range: exact on js's unbounded bigints and on the native targets alike.
- Its own API, the part jiff's API builds with: `unsigned_duration_new` (its nanoseconds a u32's bits; the panic on
  overflow is `unsigned_duration_overflow`), `_zero`, `_max`, `_from_secs/_millis/_micros/_nanos` (u64 bits),
  `_as_secs`, `_subsec_millis/_micros/_nanos`, `_as_millis/_micros/_nanos` (u128 values as i128), `_is_zero`,
  `_checked_add`, `_checked_sub` (options).
- Conversions: `signed_duration_try_from_unsigned_duration` (bound `signed_duration_seconds`),
  `unsigned_duration_try_from_signed_duration` (`signed_to_unsigned_duration`), `signed_duration_unsigned_abs`,
  `unsigned_duration_try_from_span` (`span_convert_negative`, then `TryFrom<Span> for SignedDuration`'s errors),
  `span_try_from_unsigned_duration` (bound `delta_seconds`, jiff's `SpanSeconds`).
- jiff's arithmetic takes one through its internal `Duration` (duration.rs): `unsigned_duration_to_signed` is
  `Duration::to_signed` (`duration_range_unsigned` past `i64::MAX` seconds), `unsigned_duration_to_signed_negated`
  is `Duration::checked_neg` (`2^63` seconds negate to `i64::MIN`; beyond, `duration_failed_negate_unsigned`). The
  forms are `<type>_checked_add_unsigned_duration`, `_checked_sub_`, `_saturating_add_`, `_saturating_sub_` for
  timestamp, offset, date, datetime, time and zoned (jiff's `*Arithmetic`), `time_wrapping_add/sub_unsigned_duration`
  (exact, modulo a civil day), and `span_checked_add/sub_unsigned_duration` (`days_are_24_hours` as span.py's),
  `..._relative` (a `span_relative_to`) and `..._zoned` (a zoned reference).
- Formats: `fmt_duration_units_to_unsigned_duration` (and `_general`) is `DurationUnits::to_unsigned_duration`
  (`fmt_not_allowed_negative` for a negative sign; jiff's fractional overflow names the hour, as here); the temporal
  `span_printer_unsigned_duration_to_string` and `span_parser_parse_unsigned_duration`; the friendly
  `friendly_span_printer_unsigned_duration_to_string` (`friendly_print_unsigned_duration_designators`/`_hms`) and
  `friendly_span_parser_parse_unsigned_duration` (its `Failed` context dropped, as fmt_friendly_parse.py's).

Not ported: the panicking operators (`Add<UnsignedDuration>`, ...: the checked forms with the panic as an error),
serde, and `std::time::Duration`'s methods jiff doesn't use."""

from . import relative
from . import round as rounding
from .civil import DATE, DATETIME, TIME, date
from .duration import SIGNED_DURATION_MAX, SIGNED_DURATION_MIN, signed_duration_argument
from .fmt_friendly import (
    DIRECTIONS,
    FRACTIONAL_UNITS,
    PRINTER,
    _duration_arm,
    _pad,
    _print,
    _printer,
    _sign,
    printer,
)
from .fmt_temporal import SPAN_PRINTER, _int, _lower, _printer_lower
from .fmt_temporal_parse import LENGTH_LET, zicc_substitute, _TIME_UNITS_SEEN
from .fmt_util import NONE, OPTION_PRECISION, _big, _rank, some
from .offset import OFFSET, offset_argument
from .span import span
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOSECONDS_PER_CIVIL_DAY,
    NANOSECONDS_PER_SECOND,
    OFFSET_TOTAL_SECONDS_MAX,
    Case,
    error,
    function,
    option,
    struct,
)
from .text import SINK, done, push
from .time import time as civil_time
from .timestamp import TIMESTAMP, TS_MAX, TS_MIN, ts
from .zicc_lang import zicc_function
from .zoned import ZONED, ZONED_REF
from .zoned_arith import _EDGE, _NEW_YORK_FIXED, _saturated
from .zoned_relative import NEW_YORK_GAP_EVE, UTC_MAX

UNSIGNED_DURATION = struct("unsigned_duration", ("secs", "i64"), ("nanos", "i32"))
# the options the zfn sources name (`option_<ty>`)
option(UNSIGNED_DURATION)
option("i64")

# `Duration::new` overflowed its seconds (a panic in Rust)
error("unsigned_duration_overflow")
# negating an unsigned duration past `|i64::MIN|` seconds (jiff's `FailedNegateUnsignedDuration`)
error("duration_failed_negate_unsigned")
# a negative signed duration converted to an unsigned one (`SpecialBoundsError::SignedToUnsignedDuration`)
error("signed_to_unsigned_duration")
# a negative span converted to an unsigned duration (`span::Error::ConvertNegative`)
error("span_convert_negative")
# a negative duration's text parsed into an unsigned one (`fmt::util::Error::NotAllowedNegative`)
error("fmt_not_allowed_negative")

# i64::MAX and i64::MIN as zicc_lang expressions (literals are built arithmetically past 2^53)
MAX = str(I64_MAX)
MIN = "(-" + str(I64_MAX) + " - 1)"
NANOS = str(NANOSECONDS_PER_SECOND)

# --- u64 arithmetic over the i64 bit patterns ---

zicc_function(
    "u64_less(left: i64, right: i64) -> bool",
    f"// the u64 comparison `left < right`\nreturn (left ^ {MIN}) < (right ^ {MIN});",
)

zicc_function(
    "u64_add(left: i64, right: i64) -> i64",
    f"""
    // the u64 sum `left + right` (which doesn't overflow a u64): past i64::MAX, the sum less 2^64 as two halves
    if (left >= 0 && right >= 0 && left > {MAX} - right) {{ return (left + {MIN}) + (right + {MIN}); }}
    return left + right;
    """,
)

zicc_function(
    "u64_checked_add(left: i64, right: i64) -> option_i64",
    """
    // `u64::checked_add`: none past u64::MAX (`left > !right`)
    if (u64_less(-1 - right, left)) { return none(option_i64); }
    return some(option_i64, u64_add(left, right));
    """,
)

zicc_function(
    "u64_checked_sub(left: i64, right: i64) -> option_i64",
    f"""
    // `u64::checked_sub`: none below zero; a left past i64::MAX less a right that isn't goes through the excess
    // `left - 2^63`
    if (u64_less(left, right)) {{ return none(option_i64); }}
    if (left < 0 && right >= 0) {{
        let excess = (left + {MAX}) + 1;
        if (right <= excess) {{ return some(option_i64, (excess - right) + {MIN}); }}
        return some(option_i64, (excess + ({MAX} - right)) + 1);
    }}
    return some(option_i64, left - right);
    """,
)

zicc_function(
    "u64_divide(dividend: i64, divisor: i64) -> i64",
    f"""
    // the u64 quotient `dividend / divisor` (2 <= divisor <= 2^62): past i64::MAX, the dividend is 2^63 + excess and
    // 2^63 is (MAX / divisor) * divisor + MAX % divisor + 1
    if (dividend >= 0) {{ return dividend / divisor; }}
    let excess = (dividend + {MAX}) + 1;
    let remainder_sum = ({MAX} % divisor + 1) + excess % divisor;
    return ({MAX} / divisor + excess / divisor) + remainder_sum / divisor;
    """,
)

zicc_function(
    "u64_remainder(dividend: i64, divisor: i64) -> i64",
    f"""
    // the u64 remainder `dividend % divisor` (2 <= divisor <= 2^62), as `u64_divide`'s
    if (dividend >= 0) {{ return dividend % divisor; }}
    let excess = (dividend + {MAX}) + 1;
    return (({MAX} % divisor + 1) + excess % divisor) % divisor;
    """,
)

zicc_function(
    "u64_multiply(value: i64, factor: i64) -> i64",
    """
    // the u64 product `value * factor` of a non-negative i64 and a positive one (which doesn't overflow a u64): two
    // halves
    let half = (value / 2) * factor;
    return u64_add(u64_add(half, half), (value % 2) * factor);
    """,
)

# --- std::time::Duration ---

zicc_function(
    "unsigned_duration_new(secs: i64, nanos: i32) -> unsigned_duration !",
    f"""
    // `Duration::new`: the nanoseconds (a u32) past a second carried into the seconds (Rust panics on overflow)
    let nanoseconds = wrap(nanos, i64);
    if (nanoseconds < 0) {{ nanoseconds = nanoseconds + 4294967296; }}
    let seconds = secs;
    if (nanoseconds >= {NANOS}) {{
        match u64_checked_add(secs, nanoseconds / {NANOS}) as carried_seconds {{
            some => {{ seconds = carried_seconds; }},
            none => {{ fail unsigned_duration_overflow; }},
        }}
    }}
    return unsigned_duration{{secs: seconds, nanos: wrap(nanoseconds % {NANOS}, i32)}};
    """,
)

zicc_function("unsigned_duration_zero() -> unsigned_duration", "return unsigned_duration{secs: 0, nanos: 0i32};")
zicc_function(
    "unsigned_duration_max() -> unsigned_duration", "return unsigned_duration{secs: -1, nanos: 999999999i32};"
)
zicc_function(
    "unsigned_duration_from_secs(secs: i64) -> unsigned_duration", "return unsigned_duration{secs: secs, nanos: 0i32};"
)
for _unit, _per in [("millis", 1000), ("micros", 10**6), ("nanos", 10**9)]:
    zicc_function(
        f"unsigned_duration_from_{_unit}({_unit}: i64) -> unsigned_duration",
        f"// `Duration::from_{_unit}` of a u64\n"
        f"return unsigned_duration{{secs: u64_divide({_unit}, {_per}), "
        f"nanos: wrap(u64_remainder({_unit}, {_per}) * {NANOSECONDS_PER_SECOND // _per}, i32)}};",
    )
zicc_function("unsigned_duration_as_secs(duration: unsigned_duration) -> i64", "return duration.secs;")
zicc_function("unsigned_duration_subsec_nanos(duration: unsigned_duration) -> i32", "return duration.nanos;")
zicc_function("unsigned_duration_subsec_micros(duration: unsigned_duration) -> i32", "return duration.nanos / 1000i32;")
zicc_function(
    "unsigned_duration_subsec_millis(duration: unsigned_duration) -> i32", "return duration.nanos / 1000000i32;"
)
for _unit, _per in [("millis", 1000), ("micros", 10**6), ("nanos", 10**9)]:
    zicc_function(
        f"unsigned_duration_as_{_unit}(duration: unsigned_duration) -> i128",
        f"// `Duration::as_{_unit}` (a u128): the u64 seconds (an unsigned lower limb) scaled, plus the nanoseconds'\n"
        f"let scaled_seconds = i128_multiply(i128_from_parts(0, duration.secs), i128_from_i64({_per}));\n"
        f"return i128_add(scaled_seconds, "
        f"i128_from_i64(wrap(duration.nanos, i64) / {NANOSECONDS_PER_SECOND // _per}));",
    )
zicc_function(
    "unsigned_duration_is_zero(duration: unsigned_duration) -> bool",
    "return duration.secs == 0 && duration.nanos == 0i32;",
)
zicc_function(
    "unsigned_duration_checked_add(duration: unsigned_duration, rhs: unsigned_duration) -> option_unsigned_duration",
    f"""
    // `Duration::checked_add`
    match u64_checked_add(duration.secs, rhs.secs) as seconds_sum {{
        some => {{
            let secs = seconds_sum;
            let nanos = duration.nanos + rhs.nanos;
            if (nanos >= {NANOS}i32) {{
                nanos = nanos - {NANOS}i32;
                match u64_checked_add(secs, 1) as new_secs {{
                    some => {{ secs = new_secs; }},
                    none => {{ return none(option_unsigned_duration); }},
                }}
            }}
            return some(option_unsigned_duration, unsigned_duration{{secs: secs, nanos: nanos}});
        }},
        none => {{ return none(option_unsigned_duration); }},
    }}
    """,
)
zicc_function(
    "unsigned_duration_checked_sub(duration: unsigned_duration, rhs: unsigned_duration) -> option_unsigned_duration",
    f"""
    // `Duration::checked_sub`
    match u64_checked_sub(duration.secs, rhs.secs) as seconds_difference {{
        some => {{
            let secs = seconds_difference;
            let nanos = duration.nanos - rhs.nanos;
            if (nanos < 0i32) {{
                nanos = nanos + {NANOS}i32;
                match u64_checked_sub(secs, 1) as sub_secs {{
                    some => {{ secs = sub_secs; }},
                    none => {{ return none(option_unsigned_duration); }},
                }}
            }}
            return some(option_unsigned_duration, unsigned_duration{{secs: secs, nanos: nanos}});
        }},
        none => {{ return none(option_unsigned_duration); }},
    }}
    """,
)

# --- conversions ---

zicc_function(
    "signed_duration_try_from_unsigned_duration(duration: unsigned_duration) -> signed_duration !",
    """
    // `TryFrom<Duration> for SignedDuration`: the seconds within an i64
    if (duration.secs < 0) { fail bounds(bound::signed_duration_seconds); }
    return signed_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zicc_function(
    "unsigned_duration_try_from_signed_duration(duration: signed_duration) -> unsigned_duration !",
    """
    // `TryFrom<SignedDuration> for Duration`: neither part negative
    if (duration.secs < 0 || duration.nanos < 0i32) { fail signed_to_unsigned_duration; }
    return unsigned_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zicc_function(
    "signed_duration_unsigned_abs(duration: signed_duration) -> unsigned_duration",
    f"""
    // `SignedDuration::unsigned_abs` (`i64::MIN`'s magnitude 2^63 has its own bits)
    let secs = duration.secs;
    if (secs < 0 && secs != {MIN}) {{ secs = -secs; }}
    let nanos = duration.nanos < 0i32 ? -duration.nanos : duration.nanos;
    return unsigned_duration{{secs: secs, nanos: nanos}};
    """,
)
zicc_function(
    "unsigned_duration_try_from_span(span: span) -> unsigned_duration !",
    """
    // `TryFrom<Span> for Duration`: not negative, then through a signed duration
    if (span_is_negative(span)) { fail span_convert_negative; }
    return unsigned_duration_try_from_signed_duration(span_to_signed_duration(span));
    """,
)
zicc_function(
    "span_try_from_unsigned_duration(duration: unsigned_duration) -> span !",
    """
    // `TryFrom<Duration> for Span`: a signed duration's (its failure as the span's seconds bound), then the span's
    if (duration.secs < 0) { fail bounds(bound::delta_seconds); }
    return span_try_from_signed_duration(signed_duration{secs: duration.secs, nanos: duration.nanos});
    """,
)
zicc_function(
    "unsigned_duration_to_signed(duration: unsigned_duration) -> signed_duration !",
    """
    // jiff's `Duration::to_signed` of an unsigned duration
    if (duration.secs < 0) { fail duration_range_unsigned; }
    return signed_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zicc_function(
    "unsigned_duration_to_signed_negated(duration: unsigned_duration) -> signed_duration !",
    f"""
    // jiff's `Duration::checked_neg` of an unsigned duration: |i64::MIN| seconds negate to i64::MIN
    if (duration.secs == {MIN}) {{ return signed_duration{{secs: duration.secs, nanos: -duration.nanos}}; }}
    if (duration.secs < 0) {{ fail duration_failed_negate_unsigned; }}
    return signed_duration{{secs: -duration.secs, nanos: -duration.nanos}};
    """,
)

# --- arithmetic ---

TO_SIGNED, NEGATED = "unsigned_duration_to_signed", "unsigned_duration_to_signed_negated"


def _arithmetic(type_name, type_, parameter_type, checked_add, saturating_add, saturating_min, saturating_max):
    """`<type_name>_checked_add_unsigned_duration` and its sub and saturating forms over the type's signed duration
    forms `checked_add` (checked) and `saturating_add` (saturating): jiff's `*Arithmetic` of `Duration::Unsigned`
    (the saturating forms give the type's maximum when the duration has no signed one, and its minimum when its
    negation has none), taking the parameter `type_name` of the type `parameter_type` (`type_`, or a borrow of it:
    spec.ref_)."""
    min_calls, make_min = relative._saturate(saturating_min)
    max_calls, make_max = relative._saturate(saturating_max)
    parameters = [(type_name, parameter_type), ("duration", UNSIGNED_DURATION)]
    for operation, conversion in [("add", TO_SIGNED), ("sub", NEGATED)]:

        @function(
            type_name + "_checked_" + operation + "_unsigned_duration",
            parameters,
            type_,
            fallible=True,
            calls=[conversion, checked_add],
        )
        def checked(context, conversion=conversion):
            return context.return_(
                context.call(
                    checked_add, context.parameter(type_name), context.call(conversion, context.parameter("duration"))
                )
            )

    for operation, conversion, calls, make in [
        ("add", TO_SIGNED, max_calls, make_max),
        ("sub", NEGATED, min_calls, make_min),
    ]:

        @function(
            type_name + "_saturating_" + operation + "_unsigned_duration",
            parameters,
            type_,
            calls=list(dict.fromkeys([conversion, saturating_add] + calls)),
        )
        def saturating(context, conversion=conversion, make=make):
            converted = rounding.call_result(context, conversion, context.parameter("duration"))
            arms = [
                (
                    "ok",
                    context.return_(
                        context.call(saturating_add, context.parameter(type_name), context.use("__signed_duration"))
                    ),
                ),
                ("err", context.return_(make(context))),
            ]
            return context.match(converted, arms, bind="__signed_duration")


_arithmetic(
    "timestamp",
    TIMESTAMP,
    TIMESTAMP,
    "timestamp_checked_add",
    "timestamp_saturating_add",
    "timestamp_min",
    "timestamp_max",
)
_arithmetic("offset", OFFSET, OFFSET, "offset_checked_add", "offset_saturating_add", "offset_min", "offset_max")
for _type_name, _type in [("date", DATE), ("datetime", DATETIME), ("time", TIME)]:
    _arithmetic(
        _type_name,
        _type,
        _type,
        _type_name + "_checked_add_duration",
        _type_name + "_saturating_add_duration",
        _type_name + "_min",
        _type_name + "_max",
    )
_arithmetic(
    "zoned",
    ZONED,
    ZONED_REF,
    "zoned_checked_add_duration",
    "zoned_saturating_add_duration",
    _saturated("timestamp_min"),
    _saturated("timestamp_max"),
)

zicc_function(
    "time_wrapping_add_unsigned_duration(time: time, duration: unsigned_duration) -> time",
    f"""
    // `Time::wrapping_add_unsigned_duration`: (the time's nanoseconds + the duration's) modulo a civil day, the
    // seconds reduced modulo a day first
    let start = time_to_nanosecond(time);
    let day_seconds = u64_remainder(duration.secs, 86400);
    return time_nanosecond_to_time(
        (start + day_seconds * {NANOS} + wrap(duration.nanos, i64)) % {NANOSECONDS_PER_CIVIL_DAY}
    );
    """,
)
zicc_function(
    "time_wrapping_sub_unsigned_duration(time: time, duration: unsigned_duration) -> time",
    f"""
    // `Time::wrapping_sub_unsigned_duration`: the duration modulo a civil day subtracted, then `rem_euclid`
    let day_seconds = u64_remainder(duration.secs, 86400);
    let day_nanoseconds = (day_seconds * {NANOS} + wrap(duration.nanos, i64)) % {NANOSECONDS_PER_CIVIL_DAY};
    let end = time_to_nanosecond(time) - day_nanoseconds;
    if (end < 0) {{ end = end + {NANOSECONDS_PER_CIVIL_DAY}; }}
    return time_nanosecond_to_time(end);
    """,
)

# span arithmetic (jiff's `SpanArithmetic` of `Duration::Unsigned`): (suffix, the reference's parameter)
for _suffix, _reference in [("", "days_are_24_hours: bool"), ("_relative", "relative: span_relative_to")]:
    _reference_name = _reference.split(":")[0]
    for _operation, _conversion in [("add", TO_SIGNED), ("sub", NEGATED)]:
        zicc_function(
            f"span_checked_{_operation}_unsigned_duration{_suffix}"
            f"(span: span, duration: unsigned_duration, {_reference}) -> span !",
            f"return span_checked_add_duration{_suffix}(span, {_conversion}(duration), {_reference_name});",
        )
for _operation, _conversion in [("add", TO_SIGNED), ("sub", NEGATED)]:
    zicc_function(
        f"span_checked_{_operation}_unsigned_duration_zoned"
        "(span: span, duration: unsigned_duration, relative: ref_zoned) -> span !",
        f"return span_checked_add_duration_zoned(span, {_conversion}(duration), relative);",
    )

# --- formats: duration units (fmt_util.py's `fmt_duration_units`) ---

_TIME_UNITS = ["hour", "minute", "second", "millisecond", "microsecond", "nanosecond"]
_MAX_HOUR, _MAX_MINUTE = (2**64 - 1) // 3600, (2**64 - 1) // 60


def _unsigned_duration_unit(unit, make):
    """`to_unsigned_duration_general`'s step for the unit `unit`: its duration (`make(value)`) added to `total`."""
    made = make.replace("@", f"units.value_{unit}")
    return f"""
    if (units.value_{unit} != 0) {{
        match unsigned_duration_checked_add({made}, total) as total_{unit} {{
            some => {{ total = total_{unit}; }},
            none => {{ fail fmt_overflow_for_unit(unit::{unit}); }},
        }}
    }}"""


def _unsigned_duration_scaled(unit, limit, per):
    """The step of the hour or minute: past `limit` (u64::MAX over the unit's seconds) an overflow, else its seconds."""
    step = _unsigned_duration_unit(unit, f"unsigned_duration_from_secs(u64_multiply(@, {per}))")
    return f"""
    if (units.value_{unit} != 0 && u64_less({limit}, units.value_{unit})) {{
        fail fmt_overflow_for_unit(unit::{unit});
    }}""" + step


zicc_function(
    "fmt_duration_units_to_unsigned_duration_general(units: fmt_duration_units) -> unsigned_duration !",
    f"""
    // `DurationUnits::to_unsigned_duration_general`: not negative, no unit above hours; each unit's value, then the
    // fraction's magnitude, added
    if (units.sign < 0i8) {{ fail fmt_not_allowed_negative; }}
    let range = fmt_duration_units_min_max(units);
    if (unit_rank(range.largest) > {_rank("hour")}) {{ fail fmt_not_allowed_calendar_unit(range.largest); }}
    let total = unsigned_duration_zero();
    {_unsigned_duration_scaled("hour", _MAX_HOUR, 3600)}
    {_unsigned_duration_scaled("minute", _MAX_MINUTE, 60)}
    {_unsigned_duration_unit("second", "unsigned_duration_from_secs(@)")}
    {_unsigned_duration_unit("millisecond", "unsigned_duration_from_millis(@)")}
    {_unsigned_duration_unit("microsecond", "unsigned_duration_from_micros(@)")}
    {_unsigned_duration_unit("nanosecond", "unsigned_duration_from_nanos(@)")}
    match fmt_duration_units_get_fraction(units) as fraction {{
        some => {{
            let fraction_duration = signed_duration_unsigned_abs(fmt_fractional_duration(range.smallest, fraction));
            match unsigned_duration_checked_add(total, fraction_duration) as sum {{
                some => {{ total = sum; }},
                none => {{ fail fmt_overflow_for_unit_fractional(unit::hour); }},
            }}
        }},
        none => {{ }},
    }}
    return total;
    """,
)

zicc_function(
    "fmt_duration_units_to_unsigned_duration(units: fmt_duration_units) -> unsigned_duration !",
    "// `DurationUnits::to_unsigned_duration`: units of an hour or smaller, each at most 999 (no fraction, not\n"
    "// negative), summed; else the general\n"
    "let has_fraction = match units.fraction as fraction { some => true, none => false };\n"
    + f"let max_above_hour = match units.max as max_unit {{ some => unit_rank(max_unit) > {_rank('hour')}, "
    + "none => true };\n"
    + "let general = has_fraction || max_above_hour || units.sign < 0i8\n"
    + "".join("    || " + _big("value_" + unit, 999) + "\n" for unit in _TIME_UNITS)
    + ";\n"
    + """
    if (general) { return fmt_duration_units_to_unsigned_duration_general(units); }
    let seconds = units.value_hour * 3600 + units.value_minute * 60 + units.value_second;
    let nanoseconds = units.value_millisecond * 1000000 + units.value_microsecond * 1000 + units.value_nanosecond;
    return unsigned_duration{secs: seconds, nanos: wrap(nanoseconds, i32)};
    """,
)

# --- formats: parsers ---

zicc_function(
    "span_parser_parse_unsigned_duration(input: text) -> unsigned_duration !",
    zicc_substitute(
        """
        // temporal `SpanParser::parse_unsigned_duration`: as `parse_duration` (a sign, `P`, `T`/`t`, time units),
        // the unsigned duration, then the unparsed input
        @LEN@
        let start = temporal_parse_duration_start(input);
        let position = start.position;
        if (position >= length || (text_byte(input, position) != 'T' && text_byte(input, position) != 't')) {
            fail temporal_expected_time_designator;
        }
        let time_units = temporal_parse_time_units(input, position + 1, fmt_duration_units_new());
        @TIME_UNITS@
        let duration = fmt_duration_units_to_unsigned_duration(
            fmt_duration_units_set_sign(time_units.units, wrap(start.value, i8))
        );
        if (time_units.position != length) { fail fmt_into_full(length - time_units.position); }
        return duration;
        """,
        LEN=LENGTH_LET,
        TIME_UNITS=_TIME_UNITS_SEEN,
    ),
)

zicc_function(
    "friendly_span_parser_parse_unsigned_duration(input: text) -> unsigned_duration !",
    """
    // friendly `SpanParser::parse_unsigned_duration`: the parse, the unsigned duration, then the unparsed input
    let parsed = friendly_parse(input);
    let duration = fmt_duration_units_to_unsigned_duration(parsed.units);
    if (parsed.position != text_length(input)) { fail fmt_into_full(text_length(input) - parsed.position); }
    return duration;
    """,
)

# --- formats: printers ---


def _magnitude(context):
    """Statements binding fmt_friendly.py's magnitude locals (`nanoseconds`, `hours`, `minutes`, `seconds`,
    `nanoseconds_i64`) of the u64 seconds."""
    use = context.use
    return [
        context.let("nanoseconds", context.get(context.parameter("duration"), "nanos")),
        context.let(
            "hours",
            context.call("u64_divide", context.get(context.parameter("duration"), "secs"), context.constant_i64(3600)),
        ),
        context.let(
            "seconds_within_hour",
            context.call(
                "u64_remainder", context.get(context.parameter("duration"), "secs"), context.constant_i64(3600)
            ),
        ),
        context.let("minutes", context.divide(use("seconds_within_hour"), context.constant_i64(60))),
        context.let("seconds", context.remainder(use("seconds_within_hour"), context.constant_i64(60))),
        context.let("nanoseconds_i64", context.wrap(use("nanoseconds"), "i64")),
    ]


@function(
    "friendly_print_unsigned_duration_designators",
    [("printer", PRINTER), ("duration", UNSIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=[
        "u64_divide",
        "u64_remainder",
        "friendly_direction_get_sign",
        "friendly_write_unit",
        "friendly_write_zero",
        "friendly_write_fractional",
        "friendly_fraction_must_write",
        "sink_push",
        "sink_length",
    ],
)
def friendly_print_unsigned_duration_designators(context):
    """jiff's `print_unsigned_duration_designators`: the prefix sign of a positive duration, the units as a signed
    duration's (`print_duration_designators`), zero when none was written (no suffix)."""
    return context.sequence(
        *_magnitude(context),
        context.let("wrote", context.constant(False, "bool")),
        _sign(context, context.constant(False, "bool"), context.constant(1, "i8"), False),
        context.match(
            _printer(context, "fractional"),
            [
                (
                    "some",
                    context.match(
                        context.use("fractional_unit"),
                        [(unit, _duration_arm(context, unit)) for unit in FRACTIONAL_UNITS],
                    ),
                ),
                ("none", _duration_arm(context, None)),
            ],
            bind="fractional_unit",
        ),
        context.if_(
            context.not_(context.use("wrote")), _print(context, "friendly_write_zero", context.parameter("printer"))
        ),
        done(context, "sink"),
    )


@function(
    "friendly_print_unsigned_duration_hms",
    [("printer", PRINTER), ("duration", UNSIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["u64_divide", "u64_remainder", "text_print_int", "friendly_fraction_print", "sink_push", "sink_length"],
)
def friendly_print_unsigned_duration_hms(context):
    """jiff's `print_unsigned_duration_hms`: `+` with `force_sign`, then `HH:MM:SS` and the fraction."""
    use = context.use
    force = context.match(
        _printer(context, "direction"),
        [
            (direction, push(context, "sink", "+") if direction == "force_sign" else context.sequence())
            for direction in DIRECTIONS
        ],
    )
    return context.sequence(
        *_magnitude(context),
        force,
        context.let("padding", _pad(context, 2)),
        _print(context, "text_print_int", use("hours"), use("padding")),
        push(context, "sink", ":"),
        _print(context, "text_print_int", use("minutes"), use("padding")),
        push(context, "sink", ":"),
        _print(
            context,
            "friendly_fraction_print",
            use("padding"),
            _printer(context, "precision"),
            use("seconds"),
            use("nanoseconds"),
        ),
        done(context, "sink"),
    )


@function(
    "friendly_span_printer_unsigned_duration_to_string",
    [("printer", PRINTER), ("duration", UNSIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["friendly_print_unsigned_duration_hms", "friendly_print_unsigned_duration_designators"],
)
def friendly_span_printer_unsigned_duration_to_string(context):
    def arguments():
        return (context.parameter("printer"), context.parameter("duration"), context.parameter("sink"))

    return context.if_(
        _printer(context, "hms"),
        context.return_(context.call("friendly_print_unsigned_duration_hms", *arguments())),
        context.return_(context.call("friendly_print_unsigned_duration_designators", *arguments())),
    )


@function(
    "span_printer_unsigned_duration_to_string",
    [("printer", SPAN_PRINTER), ("duration", UNSIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["u64_divide", "u64_remainder", "text_print_int", "fraction_print", "sink_push", "sink_length"],
)
def span_printer_unsigned_duration_to_string(context):
    """jiff's temporal `print_unsigned_duration`: `PT`, the hours and minutes (when the duration is a minute or more,
    each when nonzero) and the seconds (when there are no hours or minutes, or they or the nanoseconds are nonzero)."""
    use = context.use

    def duration_seconds():
        return context.get(context.parameter("duration"), "secs")

    def lower():
        return _printer_lower(context)

    big = context.sequence(
        context.let("hours", context.call("u64_divide", duration_seconds(), context.constant_i64(3600))),
        context.let(
            "seconds_within_hour", context.call("u64_remainder", duration_seconds(), context.constant_i64(3600))
        ),
        context.let("minutes", context.divide(use("seconds_within_hour"), context.constant_i64(60))),
        context.set(use("seconds"), context.remainder(use("seconds_within_hour"), context.constant_i64(60))),
        context.if_(
            context.not_equal(use("hours"), context.constant_i64(0)),
            context.sequence(_int(context, use("hours"), 1), _lower(context, lower, "H")),
        ),
        context.if_(
            context.not_equal(use("minutes"), context.constant_i64(0)),
            context.sequence(_int(context, use("minutes"), 1), _lower(context, lower, "M")),
        ),
    )
    seconds = context.sequence(
        _int(context, use("seconds"), 1),
        context.if_(
            context.not_equal(use("nanoseconds"), context.constant(0, "i32")),
            context.sequence(
                push(context, "sink", "."),
                _print(context, "fraction_print", context.none(OPTION_PRECISION), use("nanoseconds")),
            ),
        ),
        _lower(context, lower, "S"),
    )
    return context.sequence(
        context.let("nanoseconds", context.get(context.parameter("duration"), "nanos")),
        push(context, "sink", "P"),
        push(context, "sink", "T"),
        context.let("seconds", duration_seconds()),
        context.let(
            "minute_or_more",
            context.or_(
                context.less(duration_seconds(), context.constant_i64(0)),
                context.greater_or_equal(duration_seconds(), context.constant_i64(60)),
            ),
        ),
        context.if_(use("minute_or_more"), big),
        context.if_(
            context.or_(
                context.not_(use("minute_or_more")),
                context.or_(
                    context.not_equal(use("seconds"), context.constant_i64(0)),
                    context.not_equal(use("nanoseconds"), context.constant(0, "i32")),
                ),
            ),
            seconds,
        ),
        done(context, "sink"),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


def u64(value):
    """The u64 `n` as the i64 of its bits."""
    assert 0 <= value < 2**64, value
    return value - 2**64 if value > I64_MAX else value


def unsigned_duration_argument(secs, nanos=0):
    return {"secs": u64(secs), "nanos": nanos}


U64_MAX = 2**64 - 1
UNSIGNED_DURATION_MAX = unsigned_duration_argument(U64_MAX, 999_999_999)
DURATIONS = [
    unsigned_duration_argument(0),
    unsigned_duration_argument(0, 1),
    unsigned_duration_argument(1, 500_000_000),
    unsigned_duration_argument(59, 999_999_999),
    unsigned_duration_argument(60),
    unsigned_duration_argument(3661, 1_001_001),
    unsigned_duration_argument(86400 * 2 + 5),
    unsigned_duration_argument(I64_MAX, 999_999_999),
    unsigned_duration_argument(2**63),
    unsigned_duration_argument(2**63, 999_999_999),
    unsigned_duration_argument(2**63 + 1),
    unsigned_duration_argument(U64_MAX),
    UNSIGNED_DURATION_MAX,
]
# u64 values around the i64 boundary
U64_VALUES = [
    0,
    1,
    999,
    1000,
    123_456_789_012,
    I64_MAX - 1,
    I64_MAX,
    2**63,
    2**63 + 999,
    2**64 - 1000,
    U64_MAX - 1,
    U64_MAX,
]

# the u64 helpers (Rust's u64 operations)
for _left in U64_VALUES:
    for _right in [0, 1, I64_MAX, 2**63, U64_MAX]:
        case("u64_less", u64(_left), u64(_right))
        case("u64_checked_add", u64(_left), u64(_right))
        case("u64_checked_sub", u64(_left), u64(_right))
        if _left + _right < 2**64:
            case("u64_add", u64(_left), u64(_right))
    for _divisor in [2, 60, 3600, 86400, 10**9, 2**62]:
        case("u64_divide", u64(_left), _divisor)
        case("u64_remainder", u64(_left), _divisor)
for _amount, _divisor in [
    (0, 3600),
    (5, 3600),
    (2**62, 3),
    (U64_MAX // 3600, 3600),
    (U64_MAX // 60, 60),
    (I64_MAX // 2 + 1, 2),
]:
    case("u64_multiply", _amount, _divisor)

# std::time::Duration
for _seconds, _nanoseconds in [
    (0, 0),
    (5, 999_999_999),
    (5, 10**9),
    (5, 2**32 - 1),
    (I64_MAX, 10**9),
    (U64_MAX, 999_999_999),
    (U64_MAX, 10**9),
    (U64_MAX - 4, 2**32 - 1),
    (U64_MAX - 3, 2**32 - 1),
]:
    case("unsigned_duration_new", u64(_seconds), _nanoseconds - 2**32 if _nanoseconds >= 2**31 else _nanoseconds)
case("unsigned_duration_zero")
case("unsigned_duration_max")
for _amount in U64_VALUES:
    for _unit in ["secs", "millis", "micros", "nanos"]:
        case("unsigned_duration_from_" + _unit, u64(_amount))
for _duration in DURATIONS:
    for _name in ["as_secs", "subsec_nanos", "subsec_micros", "subsec_millis", "as_millis", "as_micros", "as_nanos"]:
        case("unsigned_duration_" + _name, _duration)
    case("unsigned_duration_is_zero", _duration)
for _left, _right in [
    (unsigned_duration_argument(1, 500_000_000), unsigned_duration_argument(2, 600_000_000)),
    (unsigned_duration_argument(U64_MAX - 1, 999_999_999), unsigned_duration_argument(0, 1)),
    (UNSIGNED_DURATION_MAX, unsigned_duration_argument(0, 1)),
    (unsigned_duration_argument(I64_MAX), unsigned_duration_argument(1)),
    (unsigned_duration_argument(2**62), unsigned_duration_argument(2**62)),
    (unsigned_duration_argument(2**63 + 5), unsigned_duration_argument(2**62)),
    (unsigned_duration_argument(2**63), unsigned_duration_argument(2**63)),
    (unsigned_duration_argument(I64_MAX, 999_999_999), unsigned_duration_argument(0, 1)),
    (unsigned_duration_argument(U64_MAX), unsigned_duration_argument(1)),
    (unsigned_duration_argument(0), unsigned_duration_argument(0)),
]:
    case("unsigned_duration_checked_add", _left, _right)
    case("unsigned_duration_checked_add", _right, _left)
for _left, _right in [
    (unsigned_duration_argument(5), unsigned_duration_argument(6)),
    (unsigned_duration_argument(2**63), unsigned_duration_argument(1)),
    (unsigned_duration_argument(2**63, 1), unsigned_duration_argument(0, 2)),
    (unsigned_duration_argument(U64_MAX), unsigned_duration_argument(I64_MAX, 1)),
    (unsigned_duration_argument(0, 5), unsigned_duration_argument(0, 6)),
    (unsigned_duration_argument(1, 5), unsigned_duration_argument(0, 6)),
    (unsigned_duration_argument(2**63 + 1), unsigned_duration_argument(2)),
    (unsigned_duration_argument(U64_MAX), unsigned_duration_argument(0, 1)),
    (unsigned_duration_argument(2**63), unsigned_duration_argument(2**63)),
    (UNSIGNED_DURATION_MAX, unsigned_duration_argument(U64_MAX)),
    (unsigned_duration_argument(I64_MAX), unsigned_duration_argument(2**63)),
]:
    case("unsigned_duration_checked_sub", _left, _right)

# conversions
for _duration in DURATIONS:
    case("signed_duration_try_from_unsigned_duration", _duration)
    case("span_try_from_unsigned_duration", _duration)
for _duration in [
    unsigned_duration_argument(631_107_417_600),
    unsigned_duration_argument(631_107_417_601),
    unsigned_duration_argument(631_107_417_600, 999_999_999),
]:
    case("span_try_from_unsigned_duration", _duration)
for _signed_duration in [
    signed_duration_argument(0),
    signed_duration_argument(5, 1),
    signed_duration_argument(-5),
    signed_duration_argument(0, -1),
    signed_duration_argument(-5, -1),
    SIGNED_DURATION_MAX,
    SIGNED_DURATION_MIN,
    signed_duration_argument(0, 999_999_999),
    signed_duration_argument(I64_MIN),
]:
    case("unsigned_duration_try_from_signed_duration", _signed_duration)
    case("signed_duration_unsigned_abs", _signed_duration)
for _span in [
    span(),
    span(hours=1, minutes=2, seconds=3, milliseconds=4, microseconds=5, nanoseconds=6),
    span(seconds=-1),
    span(nanoseconds=-1),
    span(days=1),
    span(months=1, hours=1),
    span(hours=175307616, minutes=10518456960, seconds=631107417600, nanoseconds=I64_MAX),
]:
    case("unsigned_duration_try_from_span", _span)

# arithmetic: the forms over each type's extremes and a value between, with durations at the signed limits
ARITHMETIC_DURATIONS = [
    unsigned_duration_argument(0),
    unsigned_duration_argument(86400, 1),
    unsigned_duration_argument(I64_MAX, 999_999_999),
    unsigned_duration_argument(2**63),
    unsigned_duration_argument(2**63, 5),
    unsigned_duration_argument(2**63 + 1),
    UNSIGNED_DURATION_MAX,
]
_OFFSET_MAX = OFFSET_TOTAL_SECONDS_MAX
for _type_name, _values in [
    ("timestamp", [ts(1_700_000_000, 5), TS_MAX, TS_MIN]),
    ("offset", [offset_argument(0), offset_argument(_OFFSET_MAX), offset_argument(-_OFFSET_MAX)]),
    ("date", [date(2024, 1, 31), date(9999, 12, 31), date(-9999, 1, 1)]),
    ("datetime", [relative.DATETIME_A, relative.DATETIME_MAX, relative.DATETIME_MIN]),
    ("time", [civil_time(12, 0, 0, 0), civil_time(23, 59, 59, 999_999_999), civil_time(0, 0, 0, 0)]),
    ("zoned", [_NEW_YORK_FIXED[1], _EDGE[0], _EDGE[1]]),
]:
    for _value in _values:
        for _duration in ARITHMETIC_DURATIONS + ([unsigned_duration_argument(1)] if _type_name == "offset" else []):
            for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
                case(_type_name + "_" + _name + "_unsigned_duration", _value, _duration)
            if _type_name == "time":
                case("time_wrapping_add_unsigned_duration", _value, _duration)
                case("time_wrapping_sub_unsigned_duration", _value, _duration)
for _value in [civil_time(23, 59, 59, 999_999_999), civil_time(0, 0, 0, 1)]:
    for _duration in [
        unsigned_duration_argument(1),
        unsigned_duration_argument(0, 2),
        unsigned_duration_argument(86399, 999_999_999),
        unsigned_duration_argument(2**63 + 86399, 999_999_999),
    ]:
        case("time_wrapping_add_unsigned_duration", _value, _duration)
        case("time_wrapping_sub_unsigned_duration", _value, _duration)
SPAN_ARITHMETIC = [
    (span(hours=1), unsigned_duration_argument(1800)),
    (span(days=1), unsigned_duration_argument(3600, 1)),
    (span(months=1), unsigned_duration_argument(86400)),
    (span(seconds=1), unsigned_duration_argument(I64_MAX, 999_999_999)),
    (span(), unsigned_duration_argument(631_107_417_600)),
    (span(seconds=1), unsigned_duration_argument(2**63)),
    (span(seconds=1), unsigned_duration_argument(2**63, 5)),
    (span(seconds=1), unsigned_duration_argument(2**63 + 1)),
]
for _span, _duration in SPAN_ARITHMETIC:
    for _operation in ["add", "sub"]:
        for _days_are_24_hours in [False, True]:
            case("span_checked_" + _operation + "_unsigned_duration", _span, _duration, _days_are_24_hours)
        for _relative in [relative.RELATIVE_TO_A, relative.DAYS_ARE_24_HOURS, relative.RELATIVE_TO_NEAR_MAX]:
            case("span_checked_" + _operation + "_unsigned_duration_relative", _span, _duration, _relative)
        for _relative in [NEW_YORK_GAP_EVE, UTC_MAX]:
            case("span_checked_" + _operation + "_unsigned_duration_zoned", _span, _duration, _relative)

# the temporal printer (jiff's own tests' durations too) and parser
_PRINTED = [
    unsigned_duration_argument(_seconds, _nanoseconds)
    for _seconds in [0, 1, 59, 60, 61, 3600, 3660, 3661]
    for _nanoseconds in [0, 1]
]
for _duration in _PRINTED + DURATIONS:
    case("span_printer_unsigned_duration_to_string", {"lowercase": False}, _duration)
for _duration in DURATIONS:
    case("span_printer_unsigned_duration_to_string", {"lowercase": True}, _duration)
TEMPORAL_INPUTS = [
    "PT0S",
    "PT0.000000001S",
    "PT1M0.000000001S",
    "PT1H1M1S",
    "pt1h2m3.5s",
    "+PT1S",
    "-PT1S",
    "-PT0S",
    "PT0.5H",
    "PT1.5M",
    "PT1,25S",
    "PT5124095576030431H15.999999999S",
    "PT5124095576030431H16S",
    "PT5124095576030432H",
    "PT18446744073709551615S",
    "PT18446744073709551615.999999999S",
    "PT18446744073709551616S",
    "PT307445734561825860M15S",
    "PT307445734561825861M",
    "P1D",
    "P1DT1H",
    "PT",
    "PT1H ",
    "PT1S1M",
    "",
    "1h",
]
for _input in TEMPORAL_INPUTS:
    case("span_parser_parse_unsigned_duration", _input)

# the friendly printer and parser
_FRIENDLY_PRINTERS = [
    printer(),
    printer(designator="verbose", spacing="between_units_and_designators"),
    printer(designator="short", direction="force_sign", comma_after_designator=True),
    printer(direction="suffix", zero_unit="day"),
    printer(direction="sign", spacing="none", padding=some(3)),
    printer(hms=True),
    printer(hms=True, direction="force_sign", padding=some(5), precision=some(3)),
    printer(hms=True, direction="suffix", precision=some(0)),
] + [printer(fractional=some(_unit), designator="human_time") for _unit in FRACTIONAL_UNITS]
for _friendly_printer in _FRIENDLY_PRINTERS:
    for _duration in DURATIONS:
        case("friendly_span_printer_unsigned_duration_to_string", _friendly_printer, _duration)
for _precision in [NONE, some(0), some(2), some(255)]:
    for _fractional in [NONE] + [some(_unit) for _unit in FRACTIONAL_UNITS]:
        _friendly_printer = printer(fractional=_fractional, precision=_precision, designator="verbose")
        for _duration in [
            unsigned_duration_argument(0),
            unsigned_duration_argument(5400),
            unsigned_duration_argument(3661, 1_001_001),
            UNSIGNED_DURATION_MAX,
        ]:
            case("friendly_span_printer_unsigned_duration_to_string", _friendly_printer, _duration)
FRIENDLY_INPUTS = [
    "1 hour, 2 minutes, 3 seconds",
    "01:02:03",
    "999:999:999",
    "+1hr",
    "18446744073709551615s",
    "18446744073709551616s",
    "-1s",
    "1s ago",
    "-0s",
    "0s ago",
    "-00:00:01",
    "1.5hrs",
    "1.5mins",
    "1.5secs",
    "1.5msecs",
    "1.5µsecs",
    "1h 1.5mins",
    "1m 1.5secs",
    "1s 1.5msecs",
    "1ms 1.5µsecs",
    "1s2000ms",
    "175307617 hours",
    "10518456961 minutes",
    "631107417601 seconds",
    "631107417600001 milliseconds",
    "631107417600000001 microseconds",
    "9223372036854775807 nanoseconds",
    "18446744073709551615 nanoseconds",
    "18446744073709551615 micros",
    "18446744073709551615 millis",
    "5124095576030431hours",
    "5124095576030432hours",
    "307445734561825860minutes",
    "307445734561825861minutes",
    "18446744073709551615seconds",
    "18446744073709551615s 999ms 999us 999ns",
    "18446744073709551615s 1000ms",
    "18446744073709551615s 0.5ms",
    "5124095576030431h 15.5s",
    "5124095576030431h 15m",
    "5124095576030431.5h",
    "18446744073709551615:00:00",
    "5124095576030431:00:15.999999999",
    "5124095576030431:00:16",
    "1 day",
    "1y 1h",
    "1.5 nanos",
    "",
    " ",
    "5",
    "a",
    "2 minutes 1 hour",
    "1 hour 1 minut",
    "2 minutes,",
    "2 minutes, ",
    "1hago",
    "+1 hour 1 minute ago",
    "05:",
    "05:06",
]
for _input in FRIENDLY_INPUTS:
    case("friendly_span_parser_parse_unsigned_duration", _input)

# --- the oracle (oracle.py) ---

RUST_UNSIGNED_DURATION = "std::time::Duration"
RUST_FRIENDLY = "jiff::fmt::friendly::"
RUST_TEMPORAL = "jiff::fmt::temporal::"


def _rust_u64(index):
    return "(({}i64) as u64)".format("{a" + str(index) + "}")


ORACLE = {
    "u64_less": "{U64_0} < {U64_1}".replace("{U64_0}", _rust_u64(0)).replace("{U64_1}", _rust_u64(1)),
    "u64_add": "{X}.wrapping_add({Y}) as i64",
    "u64_checked_add": "{X}.checked_add({Y}).map(|v| v as i64)",
    "u64_checked_sub": "{X}.checked_sub({Y}).map(|v| v as i64)",
    "u64_divide": "({X} / {a1}u64) as i64",
    "u64_remainder": "({X} % {a1}u64) as i64",
    "u64_multiply": "({X} * {a1}u64) as i64",
    "unsigned_duration_new": "ud_catch(|| " + RUST_UNSIGNED_DURATION + "::new({X}, ({a1}i32) as u32))",
    "unsigned_duration_zero": RUST_UNSIGNED_DURATION + "::ZERO",
    "unsigned_duration_max": RUST_UNSIGNED_DURATION + "::MAX",
    "unsigned_duration_as_secs": "{UD0}.as_secs() as i64",
    "unsigned_duration_subsec_nanos": "{UD0}.subsec_nanos() as i32",
    "unsigned_duration_subsec_micros": "{UD0}.subsec_micros() as i32",
    "unsigned_duration_subsec_millis": "{UD0}.subsec_millis() as i32",
    "unsigned_duration_is_zero": "{UD0}.is_zero()",
    "unsigned_duration_checked_add": "{UD0}.checked_add({UD1})",
    "unsigned_duration_checked_sub": "{UD0}.checked_sub({UD1})",
    "signed_duration_try_from_unsigned_duration": "jiff::SignedDuration::try_from({UD0})",
    "unsigned_duration_try_from_signed_duration": RUST_UNSIGNED_DURATION + "::try_from({S0})",
    "signed_duration_unsigned_abs": "{S0}.unsigned_abs()",
    "unsigned_duration_try_from_span": RUST_UNSIGNED_DURATION + "::try_from({SP0})",
    "span_try_from_unsigned_duration": "jiff::Span::try_from({UD0})",
    "time_wrapping_add_unsigned_duration": "{T0}.wrapping_add({UD1})",
    "time_wrapping_sub_unsigned_duration": "{T0}.wrapping_sub({UD1})",
    "span_checked_add_unsigned_duration": "flat(sd_catch(|| sp_add({SP0}, {UD1}, {a2}, false)))",
    "span_checked_sub_unsigned_duration": "flat(sd_catch(|| sp_add({SP0}, {UD1}, {a2}, true)))",
    "span_checked_add_unsigned_duration_relative": "flat(sd_catch(|| {SP0}.checked_add(ud_rel({UD1}, {R2}))))",
    "span_checked_sub_unsigned_duration_relative": "flat(sd_catch(|| {SP0}.checked_sub(ud_rel({UD1}, {R2}))))",
    "span_checked_add_unsigned_duration_zoned": "zr_catch(|| {SP0}.checked_add(({UD1}, &{ZD2})))",
    "span_checked_sub_unsigned_duration_zoned": "zr_catch(|| {SP0}.checked_sub(({UD1}, &{ZD2})))",
    "span_printer_unsigned_duration_to_string": "{SPP0}.unsigned_duration_to_string(&{UD1})",
    "span_parser_parse_unsigned_duration": RUST_TEMPORAL + "SpanParser::new().parse_unsigned_duration({a0})",
    "friendly_span_printer_unsigned_duration_to_string": "{FSP0}.unsigned_duration_to_string(&{UD1})",
    "friendly_span_parser_parse_unsigned_duration": RUST_FRIENDLY + "SpanParser::new().parse_unsigned_duration({a0})",
}
for _unit in ["secs", "millis", "micros", "nanos"]:
    ORACLE["unsigned_duration_from_" + _unit] = RUST_UNSIGNED_DURATION + "::from_" + _unit + "({X})"
for _unit in ["millis", "micros", "nanos"]:
    ORACLE["unsigned_duration_as_" + _unit] = "{UD0}.as_" + _unit + "() as i128"
for _type_name, _argument_prefix in [
    ("timestamp", "T"),
    ("offset", "O"),
    ("date", "D"),
    ("datetime", "DT"),
    ("time", "T"),
    ("zoned", "ZD"),
]:
    for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
        _unwrap = ".unwrap()" if _type_name == "timestamp" and _name.startswith("saturating") else ""
        ORACLE[_type_name + "_" + _name + "_unsigned_duration"] = (
            "{" + _argument_prefix + "0}." + _name + "({UD1})" + _unwrap
        )
for _key in list(ORACLE):
    ORACLE[_key] = ORACLE[_key].replace("{X}", _rust_u64(0)).replace("{Y}", _rust_u64(1))

ORACLE_ARGS = {UNSIGNED_DURATION: ("UD", RUST_UNSIGNED_DURATION + "::new(({secs}i64) as u64, {nanos})")}

ORACLE_ENUM_ARGS = {}

# `ud_catch`: a panic as the `unsigned_duration_overflow` error (oracle_error); `ud_rel`: span.py's arithmetic
# reference of an unsigned duration
ORACLE_OUT = """
impl Out for std::time::Duration {
    fn out(&self) -> String {
        format!("{{\\"secs\\":{},\\"nanos\\":{}}}", self.as_secs() as i64, self.subsec_nanos())
    }
}

const UD_OVERFLOW: &str = "jiff-port: unsigned duration overflow";

fn ud_catch<T>(f: impl FnOnce() -> T + std::panic::UnwindSafe) -> Result<T, &'static str> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f).map_err(|_| UD_OVERFLOW);
    let _ = std::panic::take_hook();
    r
}

fn ud_rel(d: std::time::Duration, r: Rel) -> jiff::SpanArithmetic<'static> {
    match r {
        Rel::Civil(dt) => jiff::SpanArithmetic::from((d, dt)),
        Rel::D24 => jiff::SpanArithmetic::from(d).days_are_24_hours(),
    }
}
"""

_ERRORS = {
    "jiff-port: unsigned duration overflow": "unsigned_duration_overflow",
    "failed to negate unsigned duration": "duration_failed_negate_unsigned",
    "negative signed durations cannot be converted to an unsigned duration": "signed_to_unsigned_duration",
    "cannot convert negative span to unsigned `std::time::Duration`": "span_convert_negative",
    "cannot parse negative duration into unsigned `std::time::Duration`": "fmt_not_allowed_negative",
}


def oracle_error(text):
    """The `[variant, payload]` of an unsigned duration error's text (a context's text leads its cause's), or None for
    another error's."""
    for prefix, variant in _ERRORS.items():
        if text == prefix or text.startswith(prefix + ": "):
            return [variant, None]
    return None
