"""Text: the UTF-8 bytes the core reads and writes through each kit's string types (docs/jiff.md, Text).

The kit functions (`spec.kit_fn`: every kit writes its own body, over its own `text` and `sink`):

    text_len(t) -> i64              the byte length of `t`
    text_byte(t, i) -> i32          the byte `i` of `t` (0 to 255; `i` lies within the text)
    text_sub(t, start, end) -> text the bytes `start` to `end` of `t` (`0 <= start <= end <= text_len(t)`)
    sink_push(w, b) -> i64          appends the byte `b` (0 to 255) to `w`; the sink's length after it
    sink_len(w) -> i64              the sink's length (the bytes appended to it, on wat and llvm the buffer's)
    text_buf_of(t) -> text_buf      an owned copy of `t`'s bytes (spec.BUF_TYPES)
    text_buf_text(b) -> text        the text of a borrowed buffer (a view while the buffer lives)
    bytes_buf_of(b) -> bytes_buf    an owned copy of binary data
    bytes_buf_bytes(b) -> bytes     the bytes of a borrowed buffer (a view while the buffer lives)

The core's own text functions build on them: `text_eq`, and the printers `text_print` (a text's bytes) and
`text_print_int` (an integer's decimal digits, zero-padded). A printer returns the sink's length when it is done
(`sink_len`); its public form returns the text it printed (spec.KIT_TYPES)."""

from .spec import I64_MAX, I64_MIN, Case, fn, kit_fn, ref_

TEXT = "text"
SINK = "sink"

kit_fn("text_len", [("t", TEXT)], "i64")
kit_fn("text_byte", [("t", TEXT), ("i", "i64")], "i32")
kit_fn("text_sub", [("t", TEXT), ("start", "i64"), ("end", "i64")], TEXT)
kit_fn("sink_push", [("w", SINK), ("b", "i32")], "i64")
kit_fn("sink_len", [("w", SINK)], "i64")
kit_fn("text_buf_of", [("t", TEXT)], "text_buf")
kit_fn("text_buf_text", [("b", ref_("text_buf"))], TEXT)
kit_fn("bytes_buf_of", [("b", "bytes")], "bytes_buf")
kit_fn("bytes_buf_bytes", [("b", ref_("bytes_buf"))], "bytes")


def byte(c, ch):
    """The byte of the ASCII character `ch` as an i32 constant."""
    return c.k(ord(ch), "i32")


def push(c, w, b):
    """The statement appending the byte `b` (an i32 expression, or an ASCII character) to the sink parameter `w` (a
    statement: the push's value, the sink's length, is dropped, so it may end a branch without an else)."""
    return c.seq(c.call("sink_push", c.p(w), byte(c, b) if isinstance(b, str) else b), c.seq())


def done(c, w):
    """A printer's return: the sink's length."""
    return c.ret(c.call("sink_len", c.p(w)))


def bytes_loop(c, label, index, end, *stmts):
    """`for <index> in <index>..end()`: the i64 local `index` (bound already) counting up to `end()` (a thunk), the
    statements `stmts` run for each."""
    return c.loop(
        label,
        c.if_(c.ge(c.v(index), end()), c.brk(label)),
        *stmts,
        c.set(c.v(index), c.add(c.v(index), c.k64(1))),
    )


@fn("text_eq", [("a", TEXT), ("b", TEXT)], "bool", calls=["text_len", "text_byte"])
def text_eq(c):
    """Rust's `==` of two strings: the same bytes."""
    return c.seq(
        c.let("n", c.call("text_len", c.p("a"))),
        c.if_(c.ne(c.v("n"), c.call("text_len", c.p("b"))), c.ret(c.k(False, "bool"))),
        c.let("i", c.k64(0)),
        bytes_loop(
            c,
            "bytes",
            "i",
            lambda: c.v("n"),
            c.if_(
                c.ne(c.call("text_byte", c.p("a"), c.v("i")), c.call("text_byte", c.p("b"), c.v("i"))),
                c.ret(c.k(False, "bool")),
            ),
        ),
        c.ret(c.k(True, "bool")),
    )


@fn("text_print", [("t", TEXT), ("w", SINK)], "i64", calls=["text_len", "text_byte", "sink_push", "sink_len"])
def text_print(c):
    """Writes the bytes of `t` (jiff's `write_str`)."""
    return c.seq(
        c.let("n", c.call("text_len", c.p("t"))),
        c.let("i", c.k64(0)),
        bytes_loop(c, "bytes", "i", lambda: c.v("n"), push(c, "w", c.call("text_byte", c.p("t"), c.v("i")))),
        done(c, "w"),
    )


@fn("text_print_int", [("n", "i64"), ("width", "i8"), ("w", SINK)], "i64", calls=["sink_push", "sink_len"])
def text_print_int(c):
    """Writes `n` in decimal: a `-` when negative, then its digits zero-padded to `width` digits (jiff's
    `write_int`, `write_int_pad2`, `write_int1`). The digits are found from the largest power of ten not above the
    magnitude, on the non-positive value (so `i64::MIN` needs no negation)."""
    v = c.v
    return c.seq(
        c.let("m", c.if_(c.lt(c.p("n"), c.k64(0)), c.p("n"), c.neg(c.p("n")))),
        c.if_(c.lt(c.p("n"), c.k64(0)), push(c, "w", "-")),
        # the digit count of the magnitude and the power of ten of its first digit
        c.let("digits", c.k64(1)),
        c.let("pow", c.k64(1)),
        c.loop(
            "count",
            c.if_(c.gt(c.div(v("m"), v("pow")), c.k64(-10)), c.brk("count")),
            c.set(v("pow"), c.mul(v("pow"), c.k64(10))),
            c.set(v("digits"), c.add(v("digits"), c.k64(1))),
        ),
        c.let("pad", c.wrap(c.p("width"), "i64")),
        bytes_loop(c, "pad", "digits", lambda: v("pad"), push(c, "w", "0")),
        c.loop(
            "digit",
            push(c, "w", c.wrap(c.sub(c.k64(ord("0")), c.rem(c.div(v("m"), v("pow")), c.k64(10))), "i32")),
            c.if_(c.eq(v("pow"), c.k64(1)), c.brk("digit")),
            c.set(v("pow"), c.div(v("pow"), c.k64(10))),
        ),
        done(c, "w"),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


TEXTS = ["", "a", "abc", "EST5EDT", "é", "日本語", 'a"b\\c', "<+0330>-3:30"]

for _t in TEXTS:
    case("text_len", _t)
    case("text_print", _t)
    for _i in range(len(_t.encode())):
        case("text_byte", _t, _i)
for _t, _a, _b in [("hello", 1, 3), ("hello", 0, 0), ("hello", 0, 5), ("hello", 5, 5), ("日本語", 3, 6), ("é", 0, 2)]:
    case("text_sub", _t, _a, _b)
for _a, _b in [("abc", "abc"), ("abc", "abd"), ("ab", "abc"), ("abc", "ab"), ("", ""), ("", "a"), ("é", "é")]:
    case("text_eq", _a, _b)
for _n, _w in [(0, 0), (0, 1), (7, 2), (59, 2), (123, 2), (167, 1), (-5, 3), (-1, 0), (42, -1), (100, 3)]:
    case("text_print_int", _n, _w)
for _n in [I64_MAX, I64_MIN, I64_MIN + 1, 10**18, -(10**18), 999999999999999999]:
    case("text_print_int", _n, 1)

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
