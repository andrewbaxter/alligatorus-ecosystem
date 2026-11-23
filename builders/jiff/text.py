"""Text: the UTF-8 bytes the core reads and writes through each kit's string types (docs/jiff.md, Text).

The kit functions (`spec.kit_function`: every kit writes its own body, over its own `text` and `sink`):

    text_len(t) -> i64              the byte length of `t`
    text_byte(t, i) -> i32          the byte `i` of `t` (0 to 255; `i` lies within the text)
    text_sub(t, start, end) -> text the bytes `start` to `end` of `t` (`0 <= start <= end <= text_len(t)`)
    sink_push(w, b) -> i64          appends the byte `b` (0 to 255) to `w`; the sink's length after it
    sink_len(w) -> i64              the sink's length (the bytes appended to it, on llvm the buffer's)
    text_buf_of(t) -> text_buf      an owned copy of `t`'s bytes (spec.BUFFER_TYPES)
    text_buf_text(b) -> text        the text of a borrowed buffer (a view while the buffer lives)
    bytes_buf_of(b) -> bytes_buf    an owned copy of binary data
    bytes_buf_bytes(b) -> bytes     the bytes of a borrowed buffer (a view while the buffer lives)

The core's own text functions build on them: `text_eq`, and the printers `text_print` (a text's bytes) and
`text_print_int` (an integer's decimal digits, zero-padded). A printer returns the sink's length when it is done
(`sink_len`); its public form returns the text it printed (spec.KIT_TYPES)."""

from .spec import I64_MAX, I64_MIN, Case, function, kit_function, ref_

TEXT = "text"
SINK = "sink"

kit_function("text_len", [("t", TEXT)], "i64")
kit_function("text_byte", [("t", TEXT), ("i", "i64")], "i32")
kit_function("text_sub", [("t", TEXT), ("start", "i64"), ("end", "i64")], TEXT)
kit_function("sink_push", [("w", SINK), ("b", "i32")], "i64")
kit_function("sink_len", [("w", SINK)], "i64")
kit_function("text_buf_of", [("t", TEXT)], "text_buf")
kit_function("text_buf_text", [("b", ref_("text_buf"))], TEXT)
kit_function("bytes_buf_of", [("b", "bytes")], "bytes_buf")
kit_function("bytes_buf_bytes", [("b", ref_("bytes_buf"))], "bytes")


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
    return context.return_(context.call("sink_len", context.parameter(sink)))


def bytes_loop(context, label, index, end, *statements):
    """`for <index> in <index>..end()`: the i64 local `index` (bound already) counting up to `end()` (a thunk), the
    statements `statements` run for each."""
    return context.loop(
        label,
        context.if_(context.greater_or_equal(context.use(index), end()), context.break_(label)),
        *statements,
        context.set(context.use(index), context.add(context.use(index), context.constant_i64(1))),
    )


@function("text_eq", [("a", TEXT), ("b", TEXT)], "bool", calls=["text_len", "text_byte"])
def text_eq(context):
    """Rust's `==` of two strings: the same bytes."""
    return context.sequence(
        context.let("n", context.call("text_len", context.parameter("a"))),
        context.if_(
            context.not_equal(context.use("n"), context.call("text_len", context.parameter("b"))),
            context.return_(context.constant(False, "bool")),
        ),
        context.let("i", context.constant_i64(0)),
        bytes_loop(
            context,
            "bytes",
            "i",
            lambda: context.use("n"),
            context.if_(
                context.not_equal(
                    context.call("text_byte", context.parameter("a"), context.use("i")),
                    context.call("text_byte", context.parameter("b"), context.use("i")),
                ),
                context.return_(context.constant(False, "bool")),
            ),
        ),
        context.return_(context.constant(True, "bool")),
    )


@function("text_print", [("t", TEXT), ("w", SINK)], "i64", calls=["text_len", "text_byte", "sink_push", "sink_len"])
def text_print(context):
    """Writes the bytes of `t` (jiff's `write_str`)."""
    return context.sequence(
        context.let("n", context.call("text_len", context.parameter("t"))),
        context.let("i", context.constant_i64(0)),
        bytes_loop(
            context,
            "bytes",
            "i",
            lambda: context.use("n"),
            push(context, "w", context.call("text_byte", context.parameter("t"), context.use("i"))),
        ),
        done(context, "w"),
    )


@function("text_print_int", [("n", "i64"), ("width", "i8"), ("w", SINK)], "i64", calls=["sink_push", "sink_len"])
def text_print_int(context):
    """Writes `n` in decimal: a `-` when negative, then its digits zero-padded to `width` digits (jiff's
    `write_int`, `write_int_pad2`, `write_int1`). The digits are found from the largest power of ten not above the
    magnitude, on the non-positive value (so `i64::MIN` needs no negation)."""
    use = context.use
    return context.sequence(
        context.let(
            "m",
            context.if_(
                context.less(context.parameter("n"), context.constant_i64(0)),
                context.parameter("n"),
                context.negate(context.parameter("n")),
            ),
        ),
        context.if_(context.less(context.parameter("n"), context.constant_i64(0)), push(context, "w", "-")),
        # the digit count of the magnitude and the power of ten of its first digit
        context.let("digits", context.constant_i64(1)),
        context.let("pow", context.constant_i64(1)),
        context.loop(
            "count",
            context.if_(
                context.greater(context.divide(use("m"), use("pow")), context.constant_i64(-10)),
                context.break_("count"),
            ),
            context.set(use("pow"), context.multiply(use("pow"), context.constant_i64(10))),
            context.set(use("digits"), context.add(use("digits"), context.constant_i64(1))),
        ),
        context.let("pad", context.wrap(context.parameter("width"), "i64")),
        bytes_loop(context, "pad", "digits", lambda: use("pad"), push(context, "w", "0")),
        context.loop(
            "digit",
            push(
                context,
                "w",
                context.wrap(
                    context.subtract(
                        context.constant_i64(ord("0")),
                        context.remainder(context.divide(use("m"), use("pow")), context.constant_i64(10)),
                    ),
                    "i32",
                ),
            ),
            context.if_(context.equal(use("pow"), context.constant_i64(1)), context.break_("digit")),
            context.set(use("pow"), context.divide(use("pow"), context.constant_i64(10))),
        ),
        done(context, "w"),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


TEXTS = ["", "a", "abc", "EST5EDT", "é", "日本語", 'a"b\\c', "<+0330>-3:30"]

for _text in TEXTS:
    case("text_len", _text)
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
    case("text_sub", _text, _start, _end)
for _left, _right in [("abc", "abc"), ("abc", "abd"), ("ab", "abc"), ("abc", "ab"), ("", ""), ("", "a"), ("é", "é")]:
    case("text_eq", _left, _right)
for _number, _width in [(0, 0), (0, 1), (7, 2), (59, 2), (123, 2), (167, 1), (-5, 3), (-1, 0), (42, -1), (100, 3)]:
    case("text_print_int", _number, _width)
for _number in [I64_MAX, I64_MIN, I64_MIN + 1, 10**18, -(10**18), 999999999999999999]:
    case("text_print_int", _number, 1)

# --- the oracle (oracle.py) ---

ORACLE = {
    "text_len": "{a0}.len() as i64",
    "text_byte": "{a0}.as_bytes()[{a1}] as i32",
    "text_sub": "&{a0}[{a1}..{a2}]",
    "text_eq": "{a0} == {a1}",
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
