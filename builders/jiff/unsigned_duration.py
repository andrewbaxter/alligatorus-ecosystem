"""Unsigned durations: Rust's `std::time::Duration` (`core::time::Duration`) as jiff's public API takes and returns
it (jiff's `UnsignedDuration`: src/duration.rs, signed_duration.rs, span.rs, timestamp.rs, zoned.rs, civil/*.rs,
tz/offset.rs, fmt/util.rs, fmt/temporal, fmt/friendly).

- `unsigned_duration{secs, nanos}`: the u64 seconds as the i64 of their bits (fmt_util.py's convention for a u64,
  `fmt_u64_prefix`) and the nanoseconds (0 to 999,999,999). There is no u64 prim: the bit pattern is the u64's one
  representation (every u64 value, those past `i64::MAX` too) in the prims every target has. The u64 operations
  (`u64_lt`, `u64_add`, `u64_checked_add`, `u64_checked_sub`, `u64_div`, `u64_rem`, `u64_mul`) are written so no
  intermediate leaves the i64 range: exact on js's unbounded bigints and on the native targets alike.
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

from . import relative as rel
from . import round as r
from .civil import DATE, DATETIME, TIME, date
from .duration import SD_MAX, SD_MIN, sd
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
from .fmt_temporal_parse import LEN, Z, _TIME_UNITS_SEEN
from .fmt_util import NONE, O_PRECISION, _big, _rank, some
from .offset import OFFSET, off
from .span import span
from .spec import (
    I64_MAX,
    I64_MIN,
    NANOS_PER_CIVIL_DAY,
    NANOS_PER_SEC,
    OFFSET_TOTAL_SECONDS_MAX,
    Case,
    error,
    fn,
    option,
    struct,
)
from .text import SINK, done, push
from .time import time as civil_time
from .timestamp import TS, TS_MAX, TS_MIN, ts
from .zicc_lang import zfn
from .zoned import ZONED, ZONED_REF
from .zoned_arith import _EDGE, _NY_FIXED, _saturated
from .zoned_relative import NY_GAP_EVE, UTC_MAX

UD = struct("unsigned_duration", ("secs", "i64"), ("nanos", "i32"))
# the options the zfn sources name (`option_<ty>`)
option(UD)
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
NANOS = str(NANOS_PER_SEC)

# --- u64 arithmetic over the i64 bit patterns ---

zfn("u64_lt(a: i64, b: i64) -> bool", f"// the u64 comparison `a < b`\nreturn (a ^ {MIN}) < (b ^ {MIN});")

zfn(
    "u64_add(a: i64, b: i64) -> i64",
    f"""
    // the u64 sum `a + b` (which doesn't overflow a u64): past i64::MAX, the sum less 2^64 as two halves
    if (a >= 0 && b >= 0 && a > {MAX} - b) {{ return (a + {MIN}) + (b + {MIN}); }}
    return a + b;
    """,
)

zfn(
    "u64_checked_add(a: i64, b: i64) -> option_i64",
    """
    // `u64::checked_add`: none past u64::MAX (`a > !b`)
    if (u64_lt(-1 - b, a)) { return none(option_i64); }
    return some(option_i64, u64_add(a, b));
    """,
)

zfn(
    "u64_checked_sub(a: i64, b: i64) -> option_i64",
    f"""
    // `u64::checked_sub`: none below zero; a past i64::MAX less one that isn't goes through `a - 2^63`
    if (u64_lt(a, b)) {{ return none(option_i64); }}
    if (a < 0 && b >= 0) {{
        let r0 = (a + {MAX}) + 1;
        if (b <= r0) {{ return some(option_i64, (r0 - b) + {MIN}); }}
        return some(option_i64, (r0 + ({MAX} - b)) + 1);
    }}
    return some(option_i64, a - b);
    """,
)

zfn(
    "u64_div(x: i64, k: i64) -> i64",
    f"""
    // the u64 quotient `x / k` (2 <= k <= 2^62): past i64::MAX, x is 2^63 + r0 and 2^63 is (MAX / k) * k + MAX % k + 1
    if (x >= 0) {{ return x / k; }}
    let r0 = (x + {MAX}) + 1;
    let t = ({MAX} % k + 1) + r0 % k;
    return ({MAX} / k + r0 / k) + t / k;
    """,
)

zfn(
    "u64_rem(x: i64, k: i64) -> i64",
    f"""
    // the u64 remainder `x % k` (2 <= k <= 2^62), as `u64_div`'s
    if (x >= 0) {{ return x % k; }}
    let r0 = (x + {MAX}) + 1;
    return (({MAX} % k + 1) + r0 % k) % k;
    """,
)

zfn(
    "u64_mul(x: i64, k: i64) -> i64",
    """
    // the u64 product `x * k` of a non-negative i64 and a positive one (which doesn't overflow a u64): two halves
    let half = (x / 2) * k;
    return u64_add(u64_add(half, half), (x % 2) * k);
    """,
)

# --- std::time::Duration ---

zfn(
    "unsigned_duration_new(secs: i64, nanos: i32) -> unsigned_duration !",
    f"""
    // `Duration::new`: the nanoseconds (a u32) past a second carried into the seconds (Rust panics on overflow)
    let n = wrap(nanos, i64);
    if (n < 0) {{ n = n + 4294967296; }}
    let s = secs;
    if (n >= {NANOS}) {{
        match u64_checked_add(secs, n / {NANOS}) as v {{
            some => {{ s = v; }},
            none => {{ fail unsigned_duration_overflow; }},
        }}
    }}
    return unsigned_duration{{secs: s, nanos: wrap(n % {NANOS}, i32)}};
    """,
)

zfn("unsigned_duration_zero() -> unsigned_duration", "return unsigned_duration{secs: 0, nanos: 0i32};")
zfn("unsigned_duration_max() -> unsigned_duration", "return unsigned_duration{secs: -1, nanos: 999999999i32};")
zfn("unsigned_duration_from_secs(secs: i64) -> unsigned_duration", "return unsigned_duration{secs: secs, nanos: 0i32};")
for _unit, _per in [("millis", 1000), ("micros", 10**6), ("nanos", 10**9)]:
    zfn(
        f"unsigned_duration_from_{_unit}({_unit}: i64) -> unsigned_duration",
        f"// `Duration::from_{_unit}` of a u64\n"
        f"return unsigned_duration{{secs: u64_div({_unit}, {_per}), "
        f"nanos: wrap(u64_rem({_unit}, {_per}) * {NANOS_PER_SEC // _per}, i32)}};",
    )
zfn("unsigned_duration_as_secs(duration: unsigned_duration) -> i64", "return duration.secs;")
zfn("unsigned_duration_subsec_nanos(duration: unsigned_duration) -> i32", "return duration.nanos;")
zfn("unsigned_duration_subsec_micros(duration: unsigned_duration) -> i32", "return duration.nanos / 1000i32;")
zfn("unsigned_duration_subsec_millis(duration: unsigned_duration) -> i32", "return duration.nanos / 1000000i32;")
for _unit, _per in [("millis", 1000), ("micros", 10**6), ("nanos", 10**9)]:
    zfn(
        f"unsigned_duration_as_{_unit}(duration: unsigned_duration) -> i128",
        f"// `Duration::as_{_unit}` (a u128): the u64 seconds (an unsigned lower limb) scaled, plus the nanoseconds'\n"
        f"let secs = i128_mul(i128_from_parts(0, duration.secs), i128_from_i64({_per}));\n"
        f"return i128_add(secs, i128_from_i64(wrap(duration.nanos, i64) / {NANOS_PER_SEC // _per}));",
    )
zfn(
    "unsigned_duration_is_zero(duration: unsigned_duration) -> bool",
    "return duration.secs == 0 && duration.nanos == 0i32;",
)
zfn(
    "unsigned_duration_checked_add(duration: unsigned_duration, rhs: unsigned_duration) -> option_unsigned_duration",
    f"""
    // `Duration::checked_add`
    match u64_checked_add(duration.secs, rhs.secs) as s {{
        some => {{
            let secs = s;
            let nanos = duration.nanos + rhs.nanos;
            if (nanos >= {NANOS}i32) {{
                nanos = nanos - {NANOS}i32;
                match u64_checked_add(secs, 1) as t {{
                    some => {{ secs = t; }},
                    none => {{ return none(option_unsigned_duration); }},
                }}
            }}
            return some(option_unsigned_duration, unsigned_duration{{secs: secs, nanos: nanos}});
        }},
        none => {{ return none(option_unsigned_duration); }},
    }}
    """,
)
zfn(
    "unsigned_duration_checked_sub(duration: unsigned_duration, rhs: unsigned_duration) -> option_unsigned_duration",
    f"""
    // `Duration::checked_sub`
    match u64_checked_sub(duration.secs, rhs.secs) as s {{
        some => {{
            let secs = s;
            let nanos = duration.nanos - rhs.nanos;
            if (nanos < 0i32) {{
                nanos = nanos + {NANOS}i32;
                match u64_checked_sub(secs, 1) as t {{
                    some => {{ secs = t; }},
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

zfn(
    "signed_duration_try_from_unsigned_duration(duration: unsigned_duration) -> signed_duration !",
    """
    // `TryFrom<Duration> for SignedDuration`: the seconds within an i64
    if (duration.secs < 0) { fail bounds(bound::signed_duration_seconds); }
    return signed_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zfn(
    "unsigned_duration_try_from_signed_duration(duration: signed_duration) -> unsigned_duration !",
    """
    // `TryFrom<SignedDuration> for Duration`: neither part negative
    if (duration.secs < 0 || duration.nanos < 0i32) { fail signed_to_unsigned_duration; }
    return unsigned_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zfn(
    "signed_duration_unsigned_abs(duration: signed_duration) -> unsigned_duration",
    f"""
    // `SignedDuration::unsigned_abs` (`i64::MIN`'s magnitude 2^63 has its own bits)
    let secs = duration.secs;
    if (secs < 0 && secs != {MIN}) {{ secs = -secs; }}
    let nanos = duration.nanos < 0i32 ? -duration.nanos : duration.nanos;
    return unsigned_duration{{secs: secs, nanos: nanos}};
    """,
)
zfn(
    "unsigned_duration_try_from_span(span: span) -> unsigned_duration !",
    """
    // `TryFrom<Span> for Duration`: not negative, then through a signed duration
    if (span_is_negative(span)) { fail span_convert_negative; }
    return unsigned_duration_try_from_signed_duration(span_to_signed_duration(span));
    """,
)
zfn(
    "span_try_from_unsigned_duration(duration: unsigned_duration) -> span !",
    """
    // `TryFrom<Duration> for Span`: a signed duration's (its failure as the span's seconds bound), then the span's
    if (duration.secs < 0) { fail bounds(bound::delta_seconds); }
    return span_try_from_signed_duration(signed_duration{secs: duration.secs, nanos: duration.nanos});
    """,
)
zfn(
    "unsigned_duration_to_signed(duration: unsigned_duration) -> signed_duration !",
    """
    // jiff's `Duration::to_signed` of an unsigned duration
    if (duration.secs < 0) { fail duration_range_unsigned; }
    return signed_duration{secs: duration.secs, nanos: duration.nanos};
    """,
)
zfn(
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


def _arith(t, ty, param_ty, add, sat, sat_min, sat_max):
    """`<t>_checked_add_unsigned_duration` and its sub and saturating forms over the type's signed duration forms
    `add` (checked) and `sat` (saturating): jiff's `*Arithmetic` of `Duration::Unsigned` (the saturating forms give
    the type's maximum when the duration has no signed one, and its minimum when its negation has none), taking the
    parameter `t` of the type `param_ty` (`ty`, or a borrow of it: spec.ref_)."""
    (min_calls, make_min), (max_calls, make_max) = rel._saturate(sat_min), rel._saturate(sat_max)
    params = [(t, param_ty), ("duration", UD)]
    for op, conv in [("add", TO_SIGNED), ("sub", NEGATED)]:

        @fn(t + "_checked_" + op + "_unsigned_duration", params, ty, fallible=True, calls=[conv, add])
        def checked(c, conv=conv):
            return c.ret(c.call(add, c.p(t), c.call(conv, c.p("duration"))))

    for op, conv, calls, make in [("add", TO_SIGNED, max_calls, make_max), ("sub", NEGATED, min_calls, make_min)]:

        @fn(t + "_saturating_" + op + "_unsigned_duration", params, ty, calls=list(dict.fromkeys([conv, sat] + calls)))
        def saturating(c, conv=conv, make=make):
            converted = r.call_result(c, conv, c.p("duration"))
            arms = [("ok", c.ret(c.call(sat, c.p(t), c.v("__u")))), ("err", c.ret(make(c)))]
            return c.match(converted, arms, bind="__u")


_arith("timestamp", TS, TS, "timestamp_checked_add", "timestamp_saturating_add", "timestamp_min", "timestamp_max")
_arith("offset", OFFSET, OFFSET, "offset_checked_add", "offset_saturating_add", "offset_min", "offset_max")
for _t, _ty in [("date", DATE), ("datetime", DATETIME), ("time", TIME)]:
    _arith(_t, _ty, _ty, _t + "_checked_add_duration", _t + "_saturating_add_duration", _t + "_min", _t + "_max")
_arith(
    "zoned",
    ZONED,
    ZONED_REF,
    "zoned_checked_add_duration",
    "zoned_saturating_add_duration",
    _saturated("timestamp_min"),
    _saturated("timestamp_max"),
)

zfn(
    "time_wrapping_add_unsigned_duration(time: time, duration: unsigned_duration) -> time",
    f"""
    // `Time::wrapping_add_unsigned_duration`: (the time's nanoseconds + the duration's) modulo a civil day, the
    // seconds reduced modulo a day first
    let start = time_to_nanosecond(time);
    let secs = u64_rem(duration.secs, 86400);
    return time_nanosecond_to_time((start + secs * {NANOS} + wrap(duration.nanos, i64)) % {NANOS_PER_CIVIL_DAY});
    """,
)
zfn(
    "time_wrapping_sub_unsigned_duration(time: time, duration: unsigned_duration) -> time",
    f"""
    // `Time::wrapping_sub_unsigned_duration`: the duration modulo a civil day subtracted, then `rem_euclid`
    let secs = u64_rem(duration.secs, 86400);
    let d = (secs * {NANOS} + wrap(duration.nanos, i64)) % {NANOS_PER_CIVIL_DAY};
    let end = time_to_nanosecond(time) - d;
    if (end < 0) {{ end = end + {NANOS_PER_CIVIL_DAY}; }}
    return time_nanosecond_to_time(end);
    """,
)

# span arithmetic (jiff's `SpanArithmetic` of `Duration::Unsigned`): (suffix, the reference's parameter)
for _suffix, _ref in [("", "days_are_24_hours: bool"), ("_relative", "relative: span_relative_to")]:
    _ref_name = _ref.split(":")[0]
    for _op, _conv in [("add", TO_SIGNED), ("sub", NEGATED)]:
        zfn(
            f"span_checked_{_op}_unsigned_duration{_suffix}(span: span, duration: unsigned_duration, {_ref}) -> span !",
            f"return span_checked_add_duration{_suffix}(span, {_conv}(duration), {_ref_name});",
        )
for _op, _conv in [("add", TO_SIGNED), ("sub", NEGATED)]:
    zfn(
        f"span_checked_{_op}_unsigned_duration_zoned(span: span, duration: unsigned_duration, relative: ref_zoned)"
        " -> span !",
        f"return span_checked_add_duration_zoned(span, {_conv}(duration), relative);",
    )

# --- formats: duration units (fmt_util.py's `fmt_duration_units`) ---

_TIME_UNITS = ["hour", "minute", "second", "millisecond", "microsecond", "nanosecond"]
_MAX_HOUR, _MAX_MINUTE = (2**64 - 1) // 3600, (2**64 - 1) // 60


def _ud_unit(u, make):
    """`to_unsigned_duration_general`'s step for the unit `u`: its duration (`make(value)`) added to `d`."""
    made = make.replace("@", f"units.v_{u}")
    return f"""
    if (units.v_{u} != 0) {{
        match unsigned_duration_checked_add({made}, d) as z_{u} {{
            some => {{ d = z_{u}; }},
            none => {{ fail fmt_overflow_for_unit(unit::{u}); }},
        }}
    }}"""


def _ud_scaled(u, limit, per):
    """The step of the hour or minute: past `limit` (u64::MAX over the unit's seconds) an overflow, else its seconds."""
    return f"""
    if (units.v_{u} != 0 && u64_lt({limit}, units.v_{u})) {{ fail fmt_overflow_for_unit(unit::{u}); }}""" + _ud_unit(
        u, f"unsigned_duration_from_secs(u64_mul(@, {per}))"
    )


zfn(
    "fmt_duration_units_to_unsigned_duration_general(units: fmt_duration_units) -> unsigned_duration !",
    f"""
    // `DurationUnits::to_unsigned_duration_general`: not negative, no unit above hours; each unit's value, then the
    // fraction's magnitude, added
    if (units.sign < 0i8) {{ fail fmt_not_allowed_negative; }}
    let range = fmt_duration_units_min_max(units);
    if (unit_rank(range.largest) > {_rank("hour")}) {{ fail fmt_not_allowed_calendar_unit(range.largest); }}
    let d = unsigned_duration_zero();
    {_ud_scaled("hour", _MAX_HOUR, 3600)}
    {_ud_scaled("minute", _MAX_MINUTE, 60)}
    {_ud_unit("second", "unsigned_duration_from_secs(@)")}
    {_ud_unit("millisecond", "unsigned_duration_from_millis(@)")}
    {_ud_unit("microsecond", "unsigned_duration_from_micros(@)")}
    {_ud_unit("nanosecond", "unsigned_duration_from_nanos(@)")}
    match fmt_duration_units_get_fraction(units) as f {{
        some => {{
            let fd = signed_duration_unsigned_abs(fmt_fractional_duration(range.smallest, f));
            match unsigned_duration_checked_add(d, fd) as sum {{
                some => {{ d = sum; }},
                none => {{ fail fmt_overflow_for_unit_fractional(unit::hour); }},
            }}
        }},
        none => {{ }},
    }}
    return d;
    """,
)

zfn(
    "fmt_duration_units_to_unsigned_duration(units: fmt_duration_units) -> unsigned_duration !",
    "// `DurationUnits::to_unsigned_duration`: units of an hour or smaller, each at most 999 (no fraction, not\n"
    "// negative), summed; else the general\n"
    "let has_fraction = match units.fraction as f { some => true, none => false };\n"
    + f"let big_max = match units.max as m {{ some => unit_rank(m) > {_rank('hour')}, none => true }};\n"
    + "let general = has_fraction || big_max || units.sign < 0i8\n"
    + "".join("    || " + _big("v_" + u, 999) + "\n" for u in _TIME_UNITS)
    + ";\n"
    + """
    if (general) { return fmt_duration_units_to_unsigned_duration_general(units); }
    let secs = units.v_hour * 3600 + units.v_minute * 60 + units.v_second;
    let nanos = units.v_millisecond * 1000000 + units.v_microsecond * 1000 + units.v_nanosecond;
    return unsigned_duration{secs: secs, nanos: wrap(nanos, i32)};
    """,
)

# --- formats: parsers ---

zfn(
    "span_parser_parse_unsigned_duration(input: text) -> unsigned_duration !",
    Z(
        """
        // temporal `SpanParser::parse_unsigned_duration`: as `parse_duration` (a sign, `P`, `T`/`t`, time units),
        // the unsigned duration, then the unparsed input
        @LEN@
        let start = temporal_parse_duration_start(input);
        let p = start.pos;
        if (p >= len || (text_byte(input, p) != 'T' && text_byte(input, p) != 't')) {
            fail temporal_expected_time_designator;
        }
        let tu = temporal_parse_time_units(input, p + 1, fmt_duration_units_new());
        @TIME_UNITS@
        let d = fmt_duration_units_to_unsigned_duration(fmt_duration_units_set_sign(tu.units, wrap(start.value, i8)));
        if (tu.pos != len) { fail fmt_into_full(len - tu.pos); }
        return d;
        """,
        LEN=LEN,
        TIME_UNITS=_TIME_UNITS_SEEN,
    ),
)

zfn(
    "friendly_span_parser_parse_unsigned_duration(input: text) -> unsigned_duration !",
    """
    // friendly `SpanParser::parse_unsigned_duration`: the parse, the unsigned duration, then the unparsed input
    let r = friendly_parse(input);
    let d = fmt_duration_units_to_unsigned_duration(r.units);
    if (r.pos != text_len(input)) { fail fmt_into_full(text_len(input) - r.pos); }
    return d;
    """,
)

# --- formats: printers ---


def _magnitude(c):
    """Statements binding fmt_friendly.py's magnitude locals (`ns`, `h`, `mi`, `s`, `ns64`) of the u64 seconds."""
    v = c.v
    return [
        c.let("ns", c.get(c.p("duration"), "nanos")),
        c.let("h", c.call("u64_div", c.get(c.p("duration"), "secs"), c.k64(3600))),
        c.let("r", c.call("u64_rem", c.get(c.p("duration"), "secs"), c.k64(3600))),
        c.let("mi", c.div(v("r"), c.k64(60))),
        c.let("s", c.rem(v("r"), c.k64(60))),
        c.let("ns64", c.wrap(v("ns"), "i64")),
    ]


@fn(
    "friendly_print_unsigned_duration_designators",
    [("printer", PRINTER), ("duration", UD), ("w", SINK)],
    "i64",
    calls=[
        "u64_div",
        "u64_rem",
        "friendly_direction_get_sign",
        "friendly_write_unit",
        "friendly_write_zero",
        "friendly_write_fractional",
        "friendly_fraction_must_write",
        "sink_push",
        "sink_len",
    ],
)
def friendly_print_unsigned_duration_designators(c):
    """jiff's `print_unsigned_duration_designators`: the prefix sign of a positive duration, the units as a signed
    duration's (`print_duration_designators`), zero when none was written (no suffix)."""
    return c.seq(
        *_magnitude(c),
        c.let("wrote", c.k(False, "bool")),
        _sign(c, c.k(False, "bool"), c.k(1, "i8"), False),
        c.match(
            _printer(c, "fractional"),
            [
                ("some", c.match(c.v("fu"), [(u, _duration_arm(c, u)) for u in FRACTIONAL_UNITS])),
                ("none", _duration_arm(c, None)),
            ],
            bind="fu",
        ),
        c.if_(c.not_(c.v("wrote")), _print(c, "friendly_write_zero", c.p("printer"))),
        done(c, "w"),
    )


@fn(
    "friendly_print_unsigned_duration_hms",
    [("printer", PRINTER), ("duration", UD), ("w", SINK)],
    "i64",
    calls=["u64_div", "u64_rem", "text_print_int", "friendly_fraction_print", "sink_push", "sink_len"],
)
def friendly_print_unsigned_duration_hms(c):
    """jiff's `print_unsigned_duration_hms`: `+` with `force_sign`, then `HH:MM:SS` and the fraction."""
    v = c.v
    force = c.match(
        _printer(c, "direction"), [(d, push(c, "w", "+") if d == "force_sign" else c.seq()) for d in DIRECTIONS]
    )
    return c.seq(
        *_magnitude(c),
        force,
        c.let("pad", _pad(c, 2)),
        _print(c, "text_print_int", v("h"), v("pad")),
        push(c, "w", ":"),
        _print(c, "text_print_int", v("mi"), v("pad")),
        push(c, "w", ":"),
        _print(c, "friendly_fraction_print", v("pad"), _printer(c, "precision"), v("s"), v("ns")),
        done(c, "w"),
    )


@fn(
    "friendly_span_printer_unsigned_duration_to_string",
    [("printer", PRINTER), ("duration", UD), ("w", SINK)],
    "i64",
    calls=["friendly_print_unsigned_duration_hms", "friendly_print_unsigned_duration_designators"],
)
def friendly_span_printer_unsigned_duration_to_string(c):
    args = lambda: (c.p("printer"), c.p("duration"), c.p("w"))  # noqa: E731
    return c.if_(
        _printer(c, "hms"),
        c.ret(c.call("friendly_print_unsigned_duration_hms", *args())),
        c.ret(c.call("friendly_print_unsigned_duration_designators", *args())),
    )


@fn(
    "span_printer_unsigned_duration_to_string",
    [("printer", SPAN_PRINTER), ("duration", UD), ("w", SINK)],
    "i64",
    calls=["u64_div", "u64_rem", "text_print_int", "fraction_print", "sink_push", "sink_len"],
)
def span_printer_unsigned_duration_to_string(c):
    """jiff's temporal `print_unsigned_duration`: `PT`, the hours and minutes (when the duration is a minute or more,
    each when nonzero) and the seconds (when there are no hours or minutes, or they or the nanoseconds are nonzero)."""
    v = c.v
    secs = lambda: c.get(c.p("duration"), "secs")  # noqa: E731
    lower = lambda: _printer_lower(c)  # noqa: E731
    big = c.seq(
        c.let("h", c.call("u64_div", secs(), c.k64(3600))),
        c.let("r", c.call("u64_rem", secs(), c.k64(3600))),
        c.let("mi", c.div(v("r"), c.k64(60))),
        c.set(v("s"), c.rem(v("r"), c.k64(60))),
        c.if_(c.ne(v("h"), c.k64(0)), c.seq(_int(c, v("h"), 1), _lower(c, lower, "H"))),
        c.if_(c.ne(v("mi"), c.k64(0)), c.seq(_int(c, v("mi"), 1), _lower(c, lower, "M"))),
    )
    seconds = c.seq(
        _int(c, v("s"), 1),
        c.if_(
            c.ne(v("ns"), c.k(0, "i32")),
            c.seq(push(c, "w", "."), _print(c, "fraction_print", c.none(O_PRECISION), v("ns"))),
        ),
        _lower(c, lower, "S"),
    )
    return c.seq(
        c.let("ns", c.get(c.p("duration"), "nanos")),
        push(c, "w", "P"),
        push(c, "w", "T"),
        c.let("s", secs()),
        c.let("big", c.or_(c.lt(secs(), c.k64(0)), c.ge(secs(), c.k64(60)))),
        c.if_(v("big"), big),
        c.if_(c.or_(c.not_(v("big")), c.or_(c.ne(v("s"), c.k64(0)), c.ne(v("ns"), c.k(0, "i32")))), seconds),
        done(c, "w"),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


def u64(n):
    """The u64 `n` as the i64 of its bits."""
    assert 0 <= n < 2**64, n
    return n - 2**64 if n > I64_MAX else n


def ud(secs, nanos=0):
    return {"secs": u64(secs), "nanos": nanos}


U64_MAX = 2**64 - 1
UD_MAX = ud(U64_MAX, 999_999_999)
DURATIONS = [
    ud(0),
    ud(0, 1),
    ud(1, 500_000_000),
    ud(59, 999_999_999),
    ud(60),
    ud(3661, 1_001_001),
    ud(86400 * 2 + 5),
    ud(I64_MAX, 999_999_999),
    ud(2**63),
    ud(2**63, 999_999_999),
    ud(2**63 + 1),
    ud(U64_MAX),
    UD_MAX,
]
# u64 values around the i64 boundary
U64S = [0, 1, 999, 1000, 123_456_789_012, I64_MAX - 1, I64_MAX, 2**63, 2**63 + 999, 2**64 - 1000, U64_MAX - 1, U64_MAX]

# the u64 helpers (Rust's u64 operations)
for _a in U64S:
    for _b in [0, 1, I64_MAX, 2**63, U64_MAX]:
        case("u64_lt", u64(_a), u64(_b))
        case("u64_checked_add", u64(_a), u64(_b))
        case("u64_checked_sub", u64(_a), u64(_b))
        if _a + _b < 2**64:
            case("u64_add", u64(_a), u64(_b))
    for _k in [2, 60, 3600, 86400, 10**9, 2**62]:
        case("u64_div", u64(_a), _k)
        case("u64_rem", u64(_a), _k)
for _x, _k in [(0, 3600), (5, 3600), (2**62, 3), (U64_MAX // 3600, 3600), (U64_MAX // 60, 60), (I64_MAX // 2 + 1, 2)]:
    case("u64_mul", _x, _k)

# std::time::Duration
for _s, _n in [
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
    case("unsigned_duration_new", u64(_s), _n - 2**32 if _n >= 2**31 else _n)
case("unsigned_duration_zero")
case("unsigned_duration_max")
for _x in U64S:
    for _unit in ["secs", "millis", "micros", "nanos"]:
        case("unsigned_duration_from_" + _unit, u64(_x))
for _d in DURATIONS:
    for _name in ["as_secs", "subsec_nanos", "subsec_micros", "subsec_millis", "as_millis", "as_micros", "as_nanos"]:
        case("unsigned_duration_" + _name, _d)
    case("unsigned_duration_is_zero", _d)
for _a, _b in [
    (ud(1, 500_000_000), ud(2, 600_000_000)),
    (ud(U64_MAX - 1, 999_999_999), ud(0, 1)),
    (UD_MAX, ud(0, 1)),
    (ud(I64_MAX), ud(1)),
    (ud(2**62), ud(2**62)),
    (ud(2**63 + 5), ud(2**62)),
    (ud(2**63), ud(2**63)),
    (ud(I64_MAX, 999_999_999), ud(0, 1)),
    (ud(U64_MAX), ud(1)),
    (ud(0), ud(0)),
]:
    case("unsigned_duration_checked_add", _a, _b)
    case("unsigned_duration_checked_add", _b, _a)
for _a, _b in [
    (ud(5), ud(6)),
    (ud(2**63), ud(1)),
    (ud(2**63, 1), ud(0, 2)),
    (ud(U64_MAX), ud(I64_MAX, 1)),
    (ud(0, 5), ud(0, 6)),
    (ud(1, 5), ud(0, 6)),
    (ud(2**63 + 1), ud(2)),
    (ud(U64_MAX), ud(0, 1)),
    (ud(2**63), ud(2**63)),
    (UD_MAX, ud(U64_MAX)),
    (ud(I64_MAX), ud(2**63)),
]:
    case("unsigned_duration_checked_sub", _a, _b)

# conversions
for _d in DURATIONS:
    case("signed_duration_try_from_unsigned_duration", _d)
    case("span_try_from_unsigned_duration", _d)
for _d in [ud(631_107_417_600), ud(631_107_417_601), ud(631_107_417_600, 999_999_999)]:
    case("span_try_from_unsigned_duration", _d)
for _s in [sd(0), sd(5, 1), sd(-5), sd(0, -1), sd(-5, -1), SD_MAX, SD_MIN, sd(0, 999_999_999), sd(I64_MIN)]:
    case("unsigned_duration_try_from_signed_duration", _s)
    case("signed_duration_unsigned_abs", _s)
for _sp in [
    span(),
    span(hours=1, minutes=2, seconds=3, milliseconds=4, microseconds=5, nanoseconds=6),
    span(seconds=-1),
    span(nanoseconds=-1),
    span(days=1),
    span(months=1, hours=1),
    span(hours=175307616, minutes=10518456960, seconds=631107417600, nanoseconds=I64_MAX),
]:
    case("unsigned_duration_try_from_span", _sp)

# arithmetic: the forms over each type's extremes and a value between, with durations at the signed limits
ARITH_DURATIONS = [ud(0), ud(86400, 1), ud(I64_MAX, 999_999_999), ud(2**63), ud(2**63, 5), ud(2**63 + 1), UD_MAX]
_OFF_MAX = OFFSET_TOTAL_SECONDS_MAX
for _t, _values in [
    ("timestamp", [ts(1_700_000_000, 5), TS_MAX, TS_MIN]),
    ("offset", [off(0), off(_OFF_MAX), off(-_OFF_MAX)]),
    ("date", [date(2024, 1, 31), date(9999, 12, 31), date(-9999, 1, 1)]),
    ("datetime", [rel.DT_A, rel.DT_MAX, rel.DT_MIN]),
    ("time", [civil_time(12, 0, 0, 0), civil_time(23, 59, 59, 999_999_999), civil_time(0, 0, 0, 0)]),
    ("zoned", [_NY_FIXED[1], _EDGE[0], _EDGE[1]]),
]:
    for _v in _values:
        for _d in ARITH_DURATIONS + ([ud(1)] if _t == "offset" else []):
            for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
                case(_t + "_" + _name + "_unsigned_duration", _v, _d)
            if _t == "time":
                case("time_wrapping_add_unsigned_duration", _v, _d)
                case("time_wrapping_sub_unsigned_duration", _v, _d)
for _v in [civil_time(23, 59, 59, 999_999_999), civil_time(0, 0, 0, 1)]:
    for _d in [ud(1), ud(0, 2), ud(86399, 999_999_999), ud(2**63 + 86399, 999_999_999)]:
        case("time_wrapping_add_unsigned_duration", _v, _d)
        case("time_wrapping_sub_unsigned_duration", _v, _d)
SPAN_ARITH = [
    (span(hours=1), ud(1800)),
    (span(days=1), ud(3600, 1)),
    (span(months=1), ud(86400)),
    (span(seconds=1), ud(I64_MAX, 999_999_999)),
    (span(), ud(631_107_417_600)),
    (span(seconds=1), ud(2**63)),
    (span(seconds=1), ud(2**63, 5)),
    (span(seconds=1), ud(2**63 + 1)),
]
for _sp, _d in SPAN_ARITH:
    for _op in ["add", "sub"]:
        for _d24 in [False, True]:
            case("span_checked_" + _op + "_unsigned_duration", _sp, _d, _d24)
        for _r in [rel.REL_A, rel.D24, rel.REL_NEAR_MAX]:
            case("span_checked_" + _op + "_unsigned_duration_relative", _sp, _d, _r)
        for _r in [NY_GAP_EVE, UTC_MAX]:
            case("span_checked_" + _op + "_unsigned_duration_zoned", _sp, _d, _r)

# the temporal printer (jiff's own tests' durations too) and parser
_PRINTED = [ud(_s, _n) for _s in [0, 1, 59, 60, 61, 3600, 3660, 3661] for _n in [0, 1]]
for _d in _PRINTED + DURATIONS:
    case("span_printer_unsigned_duration_to_string", {"lowercase": False}, _d)
for _d in DURATIONS:
    case("span_printer_unsigned_duration_to_string", {"lowercase": True}, _d)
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
for _i in TEMPORAL_INPUTS:
    case("span_parser_parse_unsigned_duration", _i)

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
] + [printer(fractional=some(_u), designator="human_time") for _u in FRACTIONAL_UNITS]
for _p in _FRIENDLY_PRINTERS:
    for _d in DURATIONS:
        case("friendly_span_printer_unsigned_duration_to_string", _p, _d)
for _pr in [NONE, some(0), some(2), some(255)]:
    for _u in [NONE] + [some(_u) for _u in FRACTIONAL_UNITS]:
        _p = printer(fractional=_u, precision=_pr, designator="verbose")
        for _d in [ud(0), ud(5400), ud(3661, 1_001_001), UD_MAX]:
            case("friendly_span_printer_unsigned_duration_to_string", _p, _d)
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
for _i in FRIENDLY_INPUTS:
    case("friendly_span_parser_parse_unsigned_duration", _i)

# --- the oracle (oracle.py) ---

UDT = "std::time::Duration"
FF = "jiff::fmt::friendly::"
FT = "jiff::fmt::temporal::"


def _rust_u64(i):
    return "(({}i64) as u64)".format("{a" + str(i) + "}")


ORACLE = {
    "u64_lt": "{U64_0} < {U64_1}".replace("{U64_0}", _rust_u64(0)).replace("{U64_1}", _rust_u64(1)),
    "u64_add": "{X}.wrapping_add({Y}) as i64",
    "u64_checked_add": "{X}.checked_add({Y}).map(|v| v as i64)",
    "u64_checked_sub": "{X}.checked_sub({Y}).map(|v| v as i64)",
    "u64_div": "({X} / {a1}u64) as i64",
    "u64_rem": "({X} % {a1}u64) as i64",
    "u64_mul": "({X} * {a1}u64) as i64",
    "unsigned_duration_new": "ud_catch(|| " + UDT + "::new({X}, ({a1}i32) as u32))",
    "unsigned_duration_zero": UDT + "::ZERO",
    "unsigned_duration_max": UDT + "::MAX",
    "unsigned_duration_as_secs": "{UD0}.as_secs() as i64",
    "unsigned_duration_subsec_nanos": "{UD0}.subsec_nanos() as i32",
    "unsigned_duration_subsec_micros": "{UD0}.subsec_micros() as i32",
    "unsigned_duration_subsec_millis": "{UD0}.subsec_millis() as i32",
    "unsigned_duration_is_zero": "{UD0}.is_zero()",
    "unsigned_duration_checked_add": "{UD0}.checked_add({UD1})",
    "unsigned_duration_checked_sub": "{UD0}.checked_sub({UD1})",
    "signed_duration_try_from_unsigned_duration": "jiff::SignedDuration::try_from({UD0})",
    "unsigned_duration_try_from_signed_duration": UDT + "::try_from({S0})",
    "signed_duration_unsigned_abs": "{S0}.unsigned_abs()",
    "unsigned_duration_try_from_span": UDT + "::try_from({SP0})",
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
    "span_parser_parse_unsigned_duration": FT + "SpanParser::new().parse_unsigned_duration({a0})",
    "friendly_span_printer_unsigned_duration_to_string": "{FSP0}.unsigned_duration_to_string(&{UD1})",
    "friendly_span_parser_parse_unsigned_duration": FF + "SpanParser::new().parse_unsigned_duration({a0})",
}
for _unit in ["secs", "millis", "micros", "nanos"]:
    ORACLE["unsigned_duration_from_" + _unit] = UDT + "::from_" + _unit + "({X})"
for _unit in ["millis", "micros", "nanos"]:
    ORACLE["unsigned_duration_as_" + _unit] = "{UD0}.as_" + _unit + "() as i128"
for _t, _arg in [
    ("timestamp", "T"),
    ("offset", "O"),
    ("date", "D"),
    ("datetime", "DT"),
    ("time", "T"),
    ("zoned", "ZD"),
]:
    for _name in ["checked_add", "checked_sub", "saturating_add", "saturating_sub"]:
        _unwrap = ".unwrap()" if _t == "timestamp" and _name.startswith("saturating") else ""
        ORACLE[_t + "_" + _name + "_unsigned_duration"] = "{" + _arg + "0}." + _name + "({UD1})" + _unwrap
for _k in list(ORACLE):
    ORACLE[_k] = ORACLE[_k].replace("{X}", _rust_u64(0)).replace("{Y}", _rust_u64(1))

ORACLE_ARGS = {UD: ("UD", UDT + "::new(({secs}i64) as u64, {nanos})")}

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
