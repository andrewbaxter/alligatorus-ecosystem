"""Text: the UTF-8 bytes the core reads and writes through each kit's string types (docs/jiff.md, Text).

The kit functions (`spec.kit_function`: every kit writes its own body, over its own `text` and `sink`):

    text_length(text) -> i64                  the byte length of `text`
    text_byte(text, index) -> i32             the byte `index` of `text` (0 to 255; `index` lies within the text)
    text_slice(text, start, end) -> text      the bytes `start` to `end` of `text` (`0 <= start <= end <=
                                              text_length(text)`)
    sink_push(sink, byte) -> i64              appends the byte `byte` (0 to 255) to `sink`; the sink's length after it
    sink_length(sink) -> i64                  the sink's length (the bytes appended to it, on llvm the buffer's)
    text_buffer_of(text) -> text_buffer       an owned copy of `text`'s bytes (spec.BUFFER_TYPES)
    text_buffer_text(buffer) -> text          the text of a borrowed buffer (a view while the buffer lives)
    bytes_buffer_of(bytes) -> bytes_buffer    an owned copy of binary data
    bytes_buffer_bytes(buffer) -> bytes       the bytes of a borrowed buffer (a view while the buffer lives)

The core's own text functions build on them: `text_equal`, and the printers `text_print` (a text's bytes) and
`text_print_int` (an integer's decimal digits, zero-padded). A printer returns the sink's length when it is done
(`sink_length`); its public form returns the text it printed (spec.KIT_TYPES)."""

from .spec import I64_MAX, I64_MIN, Case, function, kit_function, ref_

TEXT = "text"
SINK = "sink"

kit_function("text_length", [("text", TEXT)], "i64")
kit_function("text_byte", [("text", TEXT), ("index", "i64")], "i32")
kit_function("text_slice", [("text", TEXT), ("start", "i64"), ("end", "i64")], TEXT)
kit_function("sink_push", [("sink", SINK), ("byte", "i32")], "i64")
kit_function("sink_length", [("sink", SINK)], "i64")
kit_function("text_buffer_of", [("text", TEXT)], "text_buffer")
kit_function("text_buffer_text", [("buffer", ref_("text_buffer"))], TEXT)
kit_function("bytes_buffer_of", [("bytes", "bytes")], "bytes_buffer")
kit_function("bytes_buffer_bytes", [("buffer", ref_("bytes_buffer"))], "bytes")


def byte(context, character):
    """The byte of the ASCII character `character` as an i32 constant."""
    return context.constant(ord(character), "i32")


def push(context, sink, value):
    """The statement appending the byte `value` (an i32 expression, or an ASCII character) to the sink parameter
    `sink` (a statement: the push's value, the sink's length, is dropped, so it may end a branch without an else)."""
    return context.sequence(
        context.call("sink_push", context.parameter(sink), byte(context, value) if isinstance(value, str) else value),
        context.sequence(),
    )


def done(context, sink):
    """A printer's return: the sink's length."""
    return context.return_(context.call("sink_length", context.parameter(sink)))


def bytes_loop(context, label, index, end, *statements):
    """`for <index> in <index>..end()`: the i64 local `index` (bound already) counting up to `end()` (a thunk), the
    statements `statements` run for each."""
    return context.loop(
        label,
        context.if_(context.greater_or_equal(context.use(index), end()), context.break_(label)),
        *statements,
        context.set(context.use(index), context.add(context.use(index), context.constant_i64(1))),
    )


@function("text_equal", [("left", TEXT), ("right", TEXT)], "bool", calls=["text_length", "text_byte"])
def text_equal(context):
    """Rust's `==` of two strings: the same bytes."""
    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("left"))),
        context.if_(
            context.not_equal(context.use("length"), context.call("text_length", context.parameter("right"))),
            context.return_(context.constant(False, "bool")),
        ),
        context.let("i", context.constant_i64(0)),
        bytes_loop(
            context,
            "bytes",
            "i",
            lambda: context.use("length"),
            context.if_(
                context.not_equal(
                    context.call("text_byte", context.parameter("left"), context.use("i")),
                    context.call("text_byte", context.parameter("right"), context.use("i")),
                ),
                context.return_(context.constant(False, "bool")),
            ),
        ),
        context.return_(context.constant(True, "bool")),
    )


@function(
    "text_print",
    [("text", TEXT), ("sink", SINK)],
    "i64",
    calls=["text_length", "text_byte", "sink_push", "sink_length"],
)
def text_print(context):
    """Writes the bytes of `text` (jiff's `write_str`)."""
    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("text"))),
        context.let("i", context.constant_i64(0)),
        bytes_loop(
            context,
            "bytes",
            "i",
            lambda: context.use("length"),
            push(context, "sink", context.call("text_byte", context.parameter("text"), context.use("i"))),
        ),
        done(context, "sink"),
    )


@function(
    "text_print_int", [("integer", "i64"), ("width", "i8"), ("sink", SINK)], "i64", calls=["sink_push", "sink_length"]
)
def text_print_int(context):
    """Writes `integer` in decimal: a `-` when negative, then its digits zero-padded to `width` digits (jiff's
    `write_int`, `write_int_pad2`, `write_int1`). The digits are found from the largest power of ten not above the
    magnitude, on the non-positive value (so `i64::MIN` needs no negation)."""
    use = context.use
    return context.sequence(
        context.let(
            "non_positive",
            context.if_(
                context.less(context.parameter("integer"), context.constant_i64(0)),
                context.parameter("integer"),
                context.negate(context.parameter("integer")),
            ),
        ),
        context.if_(context.less(context.parameter("integer"), context.constant_i64(0)), push(context, "sink", "-")),
        # the digit count of the magnitude and the power of ten of its first digit
        context.let("digits", context.constant_i64(1)),
        context.let("power", context.constant_i64(1)),
        context.loop(
            "count",
            context.if_(
                context.greater(context.divide(use("non_positive"), use("power")), context.constant_i64(-10)),
                context.break_("count"),
            ),
            context.set(use("power"), context.multiply(use("power"), context.constant_i64(10))),
            context.set(use("digits"), context.add(use("digits"), context.constant_i64(1))),
        ),
        context.let("minimum_digits", context.wrap(context.parameter("width"), "i64")),
        bytes_loop(context, "pad", "digits", lambda: use("minimum_digits"), push(context, "sink", "0")),
        context.loop(
            "digit",
            push(
                context,
                "sink",
                context.wrap(
                    context.subtract(
                        context.constant_i64(ord("0")),
                        context.remainder(context.divide(use("non_positive"), use("power")), context.constant_i64(10)),
                    ),
                    "i32",
                ),
            ),
            context.if_(context.equal(use("power"), context.constant_i64(1)), context.break_("digit")),
            context.set(use("power"), context.divide(use("power"), context.constant_i64(10))),
        ),
        done(context, "sink"),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


TEXTS = ["", "a", "abc", "EST5EDT", "é", "日本語", 'a"b\\c', "<+0330>-3:30"]

for _text in TEXTS:
    case("text_length", _text)
    case("text_print", _text)
    for _index in range(len(_text.encode())):
        case("text_byte", _text, _index)
for _text, _start, _end in [
    ("hello", 1, 3),
    ("hello", 0, 0),
    ("hello", 0, 5),
    ("hello", 5, 5),
    ("日本語", 3, 6),
    ("é", 0, 2),
]:
    case("text_slice", _text, _start, _end)
for _left, _right in [("abc", "abc"), ("abc", "abd"), ("ab", "abc"), ("abc", "ab"), ("", ""), ("", "a"), ("é", "é")]:
    case("text_equal", _left, _right)
for _number, _width in [(0, 0), (0, 1), (7, 2), (59, 2), (123, 2), (167, 1), (-5, 3), (-1, 0), (42, -1), (100, 3)]:
    case("text_print_int", _number, _width)
for _number in [I64_MAX, I64_MIN, I64_MIN + 1, 10**18, -(10**18), 999999999999999999]:
    case("text_print_int", _number, 1)

# --- the oracle (oracle.py) ---

ORACLE = {
    "text_length": "{a0}.len() as i64",
    "text_byte": "{a0}.as_bytes()[{a1}] as i32",
    "text_slice": "&{a0}[{a1}..{a2}]",
    "text_equal": "{a0} == {a1}",
    "text_print": "{a0}.to_string()",
    "text_print_int": "text_int({a0}i64, {a1})",
}

ORACLE_ARGS = {}

ORACLE_ENUM_ARGS = {}

# `Out` of a text (a JSON string) and `text_int`, `text_print_int` as Rust's formatting gives it.
ORACLE_OUT = """
fn text_json(s: &str) -> String {
    let mut out = String::from("\\"");
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\\\\""),
            '\\\\' => out.push_str("\\\\\\\\"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

impl Out for &str {
    fn out(&self) -> String {
        text_json(self)
    }
}

impl Out for String {
    fn out(&self) -> String {
        text_json(self)
    }
}

fn text_int(n: i64, width: i8) -> String {
    let digits = format!("{:0w$}", n.unsigned_abs(), w = width.max(0) as usize);
    if n < 0 { format!("-{}", digits) } else { digits }
}
"""
