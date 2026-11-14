"""The helpers jiff's text formats share (jiff src/fmt/buffer.rs, src/tz/offset.rs), with generic names: every
format area (fmt_temporal.py, and the others to come) builds on these rather than on its own copies.

- `fraction_print(precision, nanos, w)` is jiff's `write_fraction`: the nine digits of `nanos` (0 to 999,999,999),
  the first `min(precision, 9)` of them when a precision is given, else all but the trailing zeros (none for zero).
  A precision is jiff's `Option<u8>`: an `option(i16)` from 0 to 255 (the printers' setters check the range).
- `offset_round_to_nearest_minute(offset)` is jiff's `Offset::round_to_nearest_minute`: the magnitudes of the
  offset's hours and minutes, a minute up when its seconds are 30 or more, clamped to 25:59 when that rounds past
  jiff's largest offset.

The parsers' shared steps (jiff src/fmt/util.rs, src/fmt/offset.rs, src/util/parse.rs), each over the input text from
a position, giving the value parsed with the position after it (`fmt_parsed_*`):

- `fmt_digits(input, start, n)`: the decimal value of the `n` bytes from `start` (jiff's `parse::i64` of a split
  field), or the first byte that isn't a digit. A field's error is `fmt_int_error`: that byte, or the field's range.
- `fmt_fraction_parse` is jiff's `parse_temporal_fraction`: nothing unless a `.` or `,` follows, else one to nine
  digits as nanoseconds (`fmt_missing_fractional_digits` when none).
- `fmt_offset_parse` (and `fmt_offset_parse_optional`) is jiff's offset `Parser` with its configuration
  `fmt_offset_parser` (Zulu, required minute/second, subminute/subsecond precision, the colon); the parsed offset
  (`fmt_parsed_offset_kind`: Zulu or its numeric parts) converts with `fmt_parsed_offset_kind_to_offset`
  (`fmt_offset_precision_loss` when rounding the fraction leaves jiff's range); `fmt_offset_parse_offset` is both
  (strtime's offset directives). Errors are jiff's `fmt::offset::Error` (`fmt_offset_<kind>`): the contexts
  `InvalidSign`/`InvalidHours`/`InvalidMinutes`/`InvalidSeconds` carry their cause (`fmt_offset_sign_error`,
  `fmt_offset_field_error`); `InvalidSecondsFractional`'s cause is always the missing digits.
- `fmt_into_full` (jiff's `fmt::Error::IntoFull`) is the error of input remaining after a parsed value, its payload
  the count of the unparsed bytes."""

from .offset import OFFSET
from .spec import OFFSET_TOTAL_SECONDS_MAX, Case, enum, error, fn, option, struct
from .text import SINK, done, k64, push
from .zicc_lang import zfn

O_PRECISION = option("i16")

OFFSET_HOURS_MINUTES = struct("offset_hours_minutes", ("hours", "i8"), ("minutes", "i8"))

# the fraction's digit count (jiff's `MAX_PRECISION`)
MAX_PRECISION = 9

# --- the parsers' shared types and errors ---

O_I8 = option("i8")
O_I32 = option("i32")
# a split field's value (`fmt_digits`), and a field's error (jiff's `ParseIntError::InvalidDigit`, or its bounds)
DIGITS = enum("fmt_digits_result", ("value", "i64"), ("invalid_digit", "i32"))
INT_ERROR = enum("fmt_int_error", ("invalid_digit", "i32"), "range")
PARSED_INT = struct("fmt_parsed_int", ("value", "i64"), ("pos", "i64"))
PARSED_FRACTION = struct("fmt_parsed_fraction", ("nanos", O_I32), ("pos", "i64"))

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
    "fmt_offset_numeric", ("negative", "bool"), ("hours", "i8"), ("minutes", O_I8), ("seconds", O_I8), ("nanos", O_I32)
)
PARSED_OFFSET_KIND = enum("fmt_parsed_offset_kind", "zulu", ("numeric", OFFSET_NUMERIC))
O_PARSED_OFFSET_KIND = option(PARSED_OFFSET_KIND)
PARSED_OFFSET_NUMERIC = struct("fmt_parsed_offset_numeric", ("numeric", OFFSET_NUMERIC), ("pos", "i64"))
PARSED_OFFSET = struct("fmt_parsed_offset", ("kind", PARSED_OFFSET_KIND), ("pos", "i64"))
PARSED_OFFSET_OPTIONAL = struct("fmt_parsed_offset_optional", ("kind", O_PARSED_OFFSET_KIND), ("pos", "i64"))
PARSED_OFFSET_VALUE = struct("fmt_parsed_offset_value", ("offset", OFFSET), ("pos", "i64"))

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


def zfield(out, n, lo, hi, eoi, fail):
    """zicc_lang statements over the locals `input`, `len` and `p` (the position): the i64 local `out` (bound here)
    set to the `n`-digit field from `p`, checked within `lo..=hi`, then `p` past it (jiff's `parse::split` then
    `parse::bi64`). The input too short leaves with the statement `eoi`; a bad digit or the range with
    `fail(int_error)` (a statement of the `fmt_int_error` expression)."""
    d = "d_" + out
    return f"""
    if (p + {n} > len) {{ {eoi} }}
    let {out} = 0;
    match fmt_digits(input, p, {n}) as {d} {{
        value => {{ {out} = {d}; }},
        invalid_digit => {{ {fail(f"fmt_int_error::invalid_digit({d})")} }},
    }}
    if ({out} < {lo} || {out} > {hi}) {{ {fail("fmt_int_error::range")} }}
    p = p + {n};
    """


def zis_digit(b):
    return f"({b} >= '0' && {b} <= '9')"


zfn(
    "fmt_digits(input: text, start: i64, n: i64) -> fmt_digits_result",
    f"""
    // jiff's `parse::i64` of the `n` bytes from `start` (all within the input): the first non-digit is the error
    let v = 0;
    for digits (let i = 0; i < n; i = i + 1) {{
        let b = text_byte(input, start + i);
        if (!{zis_digit("b")}) {{ return fmt_digits_result::invalid_digit(b); }}
        v = v * 10 + wrap(b - '0', i64);
    }}
    return fmt_digits_result::value(v);
    """,
)

zfn(
    "fmt_fraction_parse(input: text, pos: i64) -> fmt_parsed_fraction !",
    f"""
    // jiff's `parse_temporal_fraction`: a `.` or `,`, then up to nine digits (at least one) as nanoseconds
    let len = text_len(input);
    if (pos >= len) {{ return fmt_parsed_fraction{{nanos: none(option_i32), pos: pos}}; }}
    let b = text_byte(input, pos);
    if (b != '.' && b != ',') {{ return fmt_parsed_fraction{{nanos: none(option_i32), pos: pos}}; }}
    let start = pos + 1;
    let p = start;
    while digits (p - start <= 8 && p < len && {zis_digit("text_byte(input, p)")}) {{ p = p + 1; }}
    if (p == start) {{ fail fmt_missing_fractional_digits; }}
    let v = 0;
    for value (let i = start; i < p; i = i + 1) {{ v = v * 10 + wrap(text_byte(input, i) - '0', i64); }}
    for pad (let k = p - start; k < {MAX_PRECISION}; k = k + 1) {{ v = v * 10; }}
    return fmt_parsed_fraction{{nanos: some(option_i32, wrap(v, i32)), pos: p}};
    """,
)


def _offset_field(out, bound_lo, bound_hi, variant):
    return zfield(
        out,
        2,
        bound_lo,
        bound_hi,
        f"fail {variant}(fmt_offset_field_error::end_of_input);",
        lambda e: f"fail {variant}(fmt_offset_field_error::parse({e}));",
    )


def zseparator(has):
    """zicc_lang statements binding the bool `has`: whether another component follows (jiff's `parse_separator`s of
    offsets and times: basic (the bool local `extended` false), two digits; extended, a colon, skipped)."""
    return f"""
    let {has} = false;
    if (extended) {{
        if (p < len && text_byte(input, p) == ':') {{ {has} = true; p = p + 1; }}
    }} else {{
        {has} = p + 2 <= len && {zis_digit("text_byte(input, p)")} && {zis_digit("text_byte(input, p + 1)")};
    }}
    """


_NUMERIC = (
    "return fmt_parsed_offset_numeric{numeric: fmt_offset_numeric{negative: negative, hours: wrap(hours, i8), "
    "minutes: minutes, seconds: seconds, nanos: nanos}, pos: p};"
)

zfn(
    "fmt_offset_parse_numeric(parser: fmt_offset_parser, input: text, pos: i64) -> fmt_parsed_offset_numeric !",
    f"""
    // jiff's `Parser::parse_numeric`
    let len = text_len(input);
    let p = pos;
    if (p >= len) {{ fail fmt_offset_invalid_sign(fmt_offset_sign_error::end_of_input); }}
    let sign = text_byte(input, p);
    if (sign != '+' && sign != '-') {{ fail fmt_offset_invalid_sign(fmt_offset_sign_error::not_plus_or_minus); }}
    let negative = sign == '-';
    p = p + 1;
    {_offset_field("hours", -25, 25, "fmt_offset_invalid_hours")}
    let extended = false;
    match parser.colon as colon {{
        optional => {{ extended = p < len && text_byte(input, p) == ':'; }},
        required => {{
            if (p < len && text_byte(input, p) != ':') {{ fail fmt_offset_no_colon_after_hours; }}
            extended = true;
        }},
        absent => {{
            if (p < len && text_byte(input, p) == ':') {{ fail fmt_offset_colon_after_hours; }}
        }},
    }}
    let minutes = none(option_i8);
    let seconds = none(option_i8);
    let nanos = none(option_i32);
    {zseparator("has_minutes")}
    if (!has_minutes) {{
        if (parser.require_minute || (parser.subminute && parser.require_second)) {{
            fail fmt_offset_missing_minute_after_hour;
        }}
        {_NUMERIC}
    }}
    {_offset_field("mins", -59, 59, "fmt_offset_invalid_minutes")}
    minutes = some(option_i8, wrap(mins, i8));
    if (!parser.subminute) {{
        if (p < len && text_byte(input, p) == ':') {{ fail fmt_offset_subminute_precision_not_enabled; }}
        {_NUMERIC}
    }}
    {zseparator("has_seconds")}
    if (!has_seconds) {{
        if (parser.require_second) {{ fail fmt_offset_missing_second_after_minute; }}
        {_NUMERIC}
    }}
    {_offset_field("secs", -59, 59, "fmt_offset_invalid_seconds")}
    seconds = some(option_i8, wrap(secs, i8));
    if (!parser.subsecond) {{
        if (p < len && (text_byte(input, p) == '.' || text_byte(input, p) == ',')) {{
            fail fmt_offset_subsecond_precision_not_enabled;
        }}
        {_NUMERIC}
    }}
    let f = ctx(fmt_offset_invalid_seconds_fractional, fmt_fraction_parse(input, p));
    nanos = f.nanos;
    p = f.pos;
    {_NUMERIC}
    """,
)

zfn(
    "fmt_offset_parse(parser: fmt_offset_parser, input: text, pos: i64) -> fmt_parsed_offset !",
    """
    // jiff's offset `Parser::parse`: `Z`/`z` (when the parser allows it) or a numeric offset
    let len = text_len(input);
    if (pos >= len) { fail fmt_offset_end_of_input; }
    let b = text_byte(input, pos);
    if (b == 'Z' || b == 'z') {
        if (!parser.zulu) { fail fmt_offset_unexpected_letter_offset_no_zulu(b); }
        return fmt_parsed_offset{kind: fmt_parsed_offset_kind::zulu, pos: pos + 1};
    }
    let n = fmt_offset_parse_numeric(parser, input, pos);
    return fmt_parsed_offset{kind: fmt_parsed_offset_kind::numeric(n.numeric), pos: n.pos};
    """,
)

zfn(
    "fmt_offset_parse_optional(parser: fmt_offset_parser, input: text, pos: i64) -> fmt_parsed_offset_optional !",
    """
    // jiff's `Parser::parse_optional`: an offset only when a `Z`, `z`, `+` or `-` follows
    let absent = fmt_parsed_offset_optional{kind: none(option_fmt_parsed_offset_kind), pos: pos};
    if (pos >= text_len(input)) { return absent; }
    let b = text_byte(input, pos);
    if (b != 'Z' && b != 'z' && b != '+' && b != '-') { return absent; }
    let r = fmt_offset_parse(parser, input, pos);
    return fmt_parsed_offset_optional{kind: some(option_fmt_parsed_offset_kind, r.kind), pos: r.pos};
    """,
)

zfn(
    "fmt_offset_numeric_to_offset(numeric: fmt_offset_numeric) -> offset !",
    f"""
    // jiff's `Numeric::to_offset`: a fraction of half a second or more rounds up
    let s = wrap(numeric.hours, i64) * 3600;
    match numeric.minutes as m {{ some => {{ s = s + wrap(m, i64) * 60; }}, none => {{ }} }}
    match numeric.seconds as x {{ some => {{ s = s + wrap(x, i64); }}, none => {{ }} }}
    match numeric.nanos as n {{ some => {{ if (n >= 500000000i32) {{ s = s + 1; }} }}, none => {{ }} }}
    if (numeric.negative) {{ s = -s; }}
    if (s < -{OFFSET_TOTAL_SECONDS_MAX} || s > {OFFSET_TOTAL_SECONDS_MAX}) {{ fail fmt_offset_precision_loss; }}
    return offset{{seconds: wrap(s, i32)}};
    """,
)

zfn(
    "fmt_parsed_offset_kind_to_offset(kind: fmt_parsed_offset_kind) -> offset !",
    """
    // jiff's `ParsedOffset::to_offset`
    return match kind as k { zulu => offset{seconds: 0i32}, numeric => fmt_offset_numeric_to_offset(k) };
    """,
)

zfn(
    "fmt_offset_parse_offset(parser: fmt_offset_parser, input: text, pos: i64) -> fmt_parsed_offset_value !",
    """
    // an offset parsed and converted (strtime's offset directives)
    let r = fmt_offset_parse(parser, input, pos);
    return fmt_parsed_offset_value{offset: fmt_parsed_offset_kind_to_offset(r.kind), pos: r.pos};
    """,
)


@fn(
    "fraction_print",
    [("precision", O_PRECISION), ("nanos", "i32"), ("w", SINK)],
    "i64",
    calls=["sink_push", "sink_len"],
)
def fraction_print(c):
    v = c.v
    trim = c.loop(
        "trim",
        c.if_(c.or_(c.eq(v("end"), k64(c, 0)), c.ne(c.rem(v("m"), k64(c, 10)), k64(c, 0))), c.brk("trim")),
        c.set(v("m"), c.div(v("m"), k64(c, 10))),
        c.set(v("end"), c.sub(v("end"), k64(c, 1))),
    )
    given = c.if_(c.lt(c.wrap(v("p"), "i64"), k64(c, MAX_PRECISION)), c.set(v("end"), c.wrap(v("p"), "i64")))
    return c.seq(
        c.let("n", c.wrap(c.p("nanos"), "i64")),
        c.let("m", c.wrap(c.p("nanos"), "i64")),
        c.let("end", k64(c, MAX_PRECISION)),
        c.match(c.p("precision"), [("some", given), ("none", trim)], bind="p"),
        c.let("pow", k64(c, 10 ** (MAX_PRECISION - 1))),
        c.let("i", k64(c, 0)),
        c.loop(
            "digits",
            c.if_(c.ge(v("i"), v("end")), c.brk("digits")),
            push(c, "w", c.wrap(c.add(k64(c, ord("0")), c.rem(c.div(v("n"), v("pow")), k64(c, 10))), "i32")),
            c.set(v("pow"), c.div(v("pow"), k64(c, 10))),
            c.set(v("i"), c.add(v("i"), k64(c, 1))),
        ),
        done(c, "w"),
    )


@fn("offset_round_to_nearest_minute", [("offset", OFFSET)], OFFSET_HOURS_MINUTES)
def offset_round_to_nearest_minute(c):
    v = c.v
    hm = lambda: c.new(OFFSET_HOURS_MINUTES, hours=c.wrap(v("h"), "i8"), minutes=c.wrap(v("m"), "i8"))  # noqa: E731
    return c.seq(
        c.let("total", c.wrap(c.get(c.p("offset"), "seconds"), "i64")),
        c.if_(c.lt(v("total"), k64(c, 0)), c.set(v("total"), c.neg(v("total")))),
        c.let("h", c.div(v("total"), k64(c, 3600))),
        c.let("m", c.rem(c.div(v("total"), k64(c, 60)), k64(c, 60))),
        c.if_(c.lt(c.rem(v("total"), k64(c, 60)), k64(c, 30)), c.ret(hm())),
        c.if_(
            c.eq(v("m"), k64(c, 59)),
            c.seq(
                c.set(v("h"), c.add(v("h"), k64(c, 1))),
                c.set(v("m"), k64(c, 0)),
                c.if_(c.gt(v("h"), k64(c, 25)), c.seq(c.set(v("h"), k64(c, 25)), c.set(v("m"), k64(c, 59)))),
            ),
            c.set(v("m"), c.add(v("m"), k64(c, 1))),
        ),
        c.ret(hm()),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


def some(p):
    return {"some": p}


NONE = {"none": None}

for _n in [0, 1, 10, 100_000_000, 123_456_789, 120_000_000, 999_999_999, 5_000, 900_000_001]:
    for _p in [NONE, some(0), some(1), some(3), some(6), some(8), some(9), some(10), some(255)]:
        case("fraction_print", _p, _n)
for _s in [0, 29, 30, 59, 60, 89, 90, 3599, 3570, 19800, 19829, 19830, -29, -30, -3570, -19830]:
    case("offset_round_to_nearest_minute", {"seconds": _s})
for _s in [25 * 3600 + 59 * 60 + 29, 25 * 3600 + 59 * 60 + 30, 25 * 3600 + 59 * 60 + 59, 25 * 3600 + 58 * 60 + 59]:
    case("offset_round_to_nearest_minute", {"seconds": _s})
    case("offset_round_to_nearest_minute", {"seconds": -_s})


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
for _f, _inputs in _OFFSET_INPUTS.items():
    for _s in _inputs:
        case("fmt_offset_parse_offset", STRTIME_OFFSETS[_f], _s, 0)

# --- the oracle (oracle.py) ---


def rust_precision(p):
    """An `option(i16)` (a precision) as a Rust `Option` of an integer literal (its type inferred by the helper taking
    it: the oracle's precision helpers check it is a `u8`, as the port's setter does)."""
    return "Some({})".format(p["some"]) if "some" in p else "None"


ORACLE = {
    "fraction_print": "fmt_fraction({OP0}, {a1})",
    "offset_round_to_nearest_minute": "fmt_round_minute({O0})",
    "fmt_offset_parse_offset": "fmt_strtime_offset({OFP0}, {a1}, {a2})",
}


def _rust_offset_parser(parser):
    """An offset parser as the strtime directive of its configuration (a Rust string literal)."""
    (directive,) = [d for d, p in STRTIME_OFFSETS.items() if p == parser]
    return '"' + directive + '"'


ORACLE_ARGS = {O_PRECISION: ("OP", rust_precision), OFFSET_PARSER: ("OFP", _rust_offset_parser)}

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
        format!("{{\\"offset\\":{},\\"pos\\":{}}}", self.0.out(), self.1)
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
    (b,) = unescape(text)
    return b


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


def oracle_error(text):
    """The `[variant, payload]` of a shared parser error's text (fmt::Error::IntoFull, the fraction's, the offset
    parser's), or None for another error's."""
    if text.startswith(_INTO_FULL_PREFIX) and text.endswith(_INTO_FULL_END):
        unparsed = text[text.index(_INTO_FULL_MIDDLE) + len(_INTO_FULL_MIDDLE) : -len(_INTO_FULL_END)]
        return ["fmt_into_full", len(unescape(unparsed))]
    if text in _FIXED:
        return [_FIXED[text], None]
    if text.startswith("failed to parse sign in UTC numeric offset: "):
        return ["fmt_offset_invalid_sign", _SIGN[text[len("failed to parse sign in UTC numeric offset: ") :]]]
    if text.startswith("failed to parse fractional seconds in UTC numeric offset: "):
        rest = text[len("failed to parse fractional seconds in UTC numeric offset: ") :]
        assert _FIXED[rest] == "fmt_missing_fractional_digits", text
        return ["fmt_offset_invalid_seconds_fractional", None]
    for variant, context, eoi, parse in _FIELDS:
        if text.startswith(context):
            rest = text[len(context) :]
            if rest == eoi:
                return [variant, "end_of_input"]
            assert rest.startswith(parse), text
            return [variant, {"parse": int_error_of(rest[len(parse) :])}]
    if text.startswith(_NO_ZULU_START) and text.endswith(_NO_ZULU_END):
        return ["fmt_offset_unexpected_letter_offset_no_zulu", byte_of(text[len(_NO_ZULU_START) : -len(_NO_ZULU_END)])]
    return None
