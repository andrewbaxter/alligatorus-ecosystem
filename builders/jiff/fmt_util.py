"""The helpers jiff's text formats share (jiff src/fmt/buffer.rs, src/tz/offset.rs), with generic names: every
format area (fmt_temporal.py, and the others to come) builds on these rather than on its own copies.

- `fraction_print(precision, nanos, w)` is jiff's `write_fraction`: the nine digits of `nanos` (0 to 999,999,999),
  the first `min(precision, 9)` of them when a precision is given, else all but the trailing zeros (none for zero).
  A precision is jiff's `Option<u8>`: an `option(i16)` from 0 to 255 (the printers' setters check the range).
- `offset_round_to_nearest_minute(offset)` is jiff's `Offset::round_to_nearest_minute`: the magnitudes of the
  offset's hours and minutes, a minute up when its seconds are 30 or more, clamped to 25:59 when that rounds past
  jiff's largest offset."""

from .offset import OFFSET
from .spec import Case, fn, option, struct
from .text import SINK, done, k64, push

O_PRECISION = option("i16")

OFFSET_HOURS_MINUTES = struct("offset_hours_minutes", ("hours", "i8"), ("minutes", "i8"))

# the fraction's digit count (jiff's `MAX_PRECISION`)
MAX_PRECISION = 9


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

# --- the oracle (oracle.py) ---


def rust_precision(p):
    """A precision as a Rust `Option<i64>` (the oracle's helpers check it is a `u8`, as the port's setter does)."""
    return "Some({}i64)".format(p["some"]) if "some" in p else "None"


ORACLE = {
    "fraction_print": "fmt_fraction({PRC0}, {a1})",
    "offset_round_to_nearest_minute": "fmt_round_minute({O0})",
}

ORACLE_ARGS = {O_PRECISION: ("PRC", rust_precision)}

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

fn fmt_round_minute(offset: jiff::tz::Offset) -> HoursMinutes {
    let s = jiff::fmt::temporal::DateTimePrinter::new()
        .timestamp_with_offset_to_string(&jiff::Timestamp::UNIX_EPOCH, offset);
    let tail = &s[s.len() - 5..];
    HoursMinutes(tail[0..2].parse().unwrap(), tail[3..5].parse().unwrap())
}
"""
