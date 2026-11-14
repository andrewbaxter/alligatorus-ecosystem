"""The friendly duration format (jiff src/fmt/friendly): the printer, `SpanPrinter` (printer.rs).

- `friendly_span_printer` is jiff's friendly `SpanPrinter`: its designators (`friendly_designator`: verbose, short,
  compact, human_time), spacing (`friendly_spacing`), direction (`friendly_direction`), fractional unit (an option of
  `friendly_fractional_unit`), comma after designators, the `HH:MM:SS` form (`hms`), padding, precision and the unit
  of zero. Each setter is `friendly_span_printer_<option>` (`hours_minutes_seconds` sets `hms`). The padding and the
  precision are jiff's `u8`s, i16s here: `friendly_span_printer_padding` fails with the bound `fmt_padding` and
  `friendly_span_printer_precision` with `fmt_precision` outside a `u8`. `friendly_fractional_unit_to_unit` is
  jiff's `From<FractionalUnit> for Unit`.
- `friendly_span_printer_span_to_string`, `friendly_span_printer_duration_to_string` print a span and a signed
  duration (its `print_span`, `print_duration` write the same text to a writer: not repeated); unsigned_duration.py's
  `friendly_span_printer_unsigned_duration_to_string` prints an unsigned one.
- `span_display_alternate_to_string`, `signed_duration_display_alternate_to_string` are the types' alternate
  `Display` (`{:#}`): the default printer's text. (Their `Debug`, the default printer's text too, isn't repeated;
  SignedDuration's alternate `Debug` is no friendly format.)

jiff's `DesignatorWriter` is the printing function's local `wrote` (a unit was written) and the printers
`friendly_finish_preceding`, `friendly_write_unit`, `friendly_write_fractional` and `friendly_write_zero`; its
direction sign is `friendly_direction_get_sign`'s (`none`, `prefix(byte)` or `suffix`, the ` ago`). A fraction (jiff's
`FractionalPrinter`) is an integer and nanoseconds, printed by `friendly_fraction_print`. A signed duration's
magnitude is kept negated (never positive), so `i64::MIN` seconds need no negation."""

from .duration import SD, sd
from .fmt_util import NONE, O_PRECISION, some
from .round import RANK, RUST_UNITS, UNIT, UNITS
from .span import FIELDS, SPAN, UNIT_OF, span
from .spec import I64_MAX, I64_MIN, Case, enum, fn, option, struct
from .text import SINK, done, k64, push

DESIGNATORS = ["verbose", "short", "compact", "human_time"]
SPACINGS = ["none", "between_units", "between_units_and_designators"]
DIRECTIONS = ["auto", "sign", "force_sign", "suffix"]
FRACTIONAL_UNITS = ["hour", "minute", "second", "millisecond", "microsecond"]

DESIGNATOR = enum("friendly_designator", *DESIGNATORS)
SPACING = enum("friendly_spacing", *SPACINGS)
DIRECTION = enum("friendly_direction", *DIRECTIONS)
FRACTIONAL_UNIT = enum("friendly_fractional_unit", *FRACTIONAL_UNITS)
O_FRACTIONAL_UNIT = option(FRACTIONAL_UNIT)
DIRECTION_SIGN = enum("friendly_direction_sign", "none", ("prefix", "i32"), "suffix")

PRINTER = struct(
    "friendly_span_printer",
    ("designator", DESIGNATOR),
    ("spacing", SPACING),
    ("direction", DIRECTION),
    ("fractional", O_FRACTIONAL_UNIT),
    ("comma_after_designator", "bool"),
    ("hms", "bool"),
    ("padding", O_PRECISION),
    ("precision", O_PRECISION),
    ("zero_unit", UNIT),
)
PRINTER_FIELDS = [
    "designator",
    "spacing",
    "direction",
    "fractional",
    "comma_after_designator",
    "hms",
    "padding",
    "precision",
    "zero_unit",
]

# jiff's `Designators` tables, (singular, plural) by unit (jiff's order, nanosecond first: round.UNITS)
_SHORT = ["nsec", "µsec", "msec", "sec", "min", "hr", "day", "wk", "mo", "yr"]
_COMPACT = ["ns", "µs", "ms", "s", "m", "h", "d", "w", "mo", "y"]
_HUMAN = ["ns", "us", "ms", "s", "m", "h", "d", "w", "month", "y"]
DESIGNATOR_TEXT = {
    "verbose": {u: (u, u + "s") for u in UNITS},
    "short": {u: (s, s + "s") for u, s in zip(UNITS, _SHORT)},
    "compact": {u: (s, s) for u, s in zip(UNITS, _COMPACT)},
    "human_time": {u: (s, "months" if s == "month" else s) for u, s in zip(UNITS, _HUMAN)},
}

# the most digits jiff pads an integer to (buffer.rs MAX_INTEGER_LEN)
PADDING_MAX = 20
NANOS = 10**9


def k8(c, n):
    return c.k(n, "i8")


def k16(c, n):
    return c.k(n, "i16")


def k32(c, n):
    return c.k(n, "i32")


def _print(c, name, *args):
    """The statement calling the printer `name` with `args` and the sink `w`."""
    return c.seq(c.call(name, *args, c.p("w")), c.seq())


def _text(c, value):
    return _print(c, "text_print", c.text_k(value))


def _printer(c, field):
    return c.get(c.p("printer"), field)


def _true(c):
    return c.k(True, "bool")


def _pad(c, default):
    """The printer's padding (`default` when unset), at most `PADDING_MAX` (an i8)."""
    b = c.fresh("pd")
    some_ = c.if_(c.gt(c.v(b), k16(c, PADDING_MAX)), k8(c, PADDING_MAX), c.wrap(c.v(b), "i8"))
    return c.match(_printer(c, "padding"), [("some", some_), ("none", k8(c, default))], bind=b)


def _spacing(c, spaced):
    """The statement writing a space when the printer's spacing is one of `spaced`."""
    return c.match(_printer(c, "spacing"), [(s, push(c, "w", " ") if s in spaced else c.seq()) for s in SPACINGS])


def _between_designators(c):
    """jiff's `between_units_and_designators` space."""
    return _spacing(c, ["between_units_and_designators"])


def _any(c, conds):
    out = conds[0]
    for x in conds[1:]:
        out = c.or_(out, x)
    return out


# --- the printer and its options ---


@fn("friendly_span_printer_new", [], PRINTER)
def friendly_span_printer_new(c):
    return c.ret(
        c.new(
            PRINTER,
            designator=c.enum(DESIGNATOR, "compact"),
            spacing=c.enum(SPACING, "between_units"),
            direction=c.enum(DIRECTION, "auto"),
            fractional=c.none(O_FRACTIONAL_UNIT),
            comma_after_designator=c.k(False, "bool"),
            hms=c.k(False, "bool"),
            padding=c.none(O_PRECISION),
            precision=c.none(O_PRECISION),
            zero_unit=c.enum(UNIT, "second"),
        )
    )


def _with(c, **set_):
    """The printer parameter with the fields `set_` (thunks) replaced."""
    fields = {n: (lambda n=n: _printer(c, n)) for n in PRINTER_FIELDS}
    fields.update(set_)
    return c.new(PRINTER, **{n: f() for n, f in fields.items()})


def _setter(name, field, param, ty):
    @fn("friendly_span_printer_" + name, [("printer", PRINTER), (param, ty)], PRINTER)
    def setter(c):
        return c.ret(_with(c, **{field: lambda: c.p(param)}))

    return setter


_setter("designator", "designator", "designator", DESIGNATOR)
_setter("spacing", "spacing", "spacing", SPACING)
_setter("direction", "direction", "direction", DIRECTION)
_setter("fractional", "fractional", "unit", O_FRACTIONAL_UNIT)
_setter("comma_after_designator", "comma_after_designator", "yes", "bool")
_setter("hours_minutes_seconds", "hms", "yes", "bool")
_setter("zero_unit", "zero_unit", "unit", UNIT)


@fn("friendly_span_printer_padding", [("printer", PRINTER), ("digits", "i16")], PRINTER, fallible=True)
def friendly_span_printer_padding(c):
    """jiff's `padding(u8)`: the digits outside a `u8` fail with the bound `fmt_padding`."""
    return c.seq(
        _u8_check(c, c.p("digits"), "fmt_padding"),
        c.ret(_with(c, padding=lambda: c.some(O_PRECISION, c.p("digits")))),
    )


def _u8_check(c, value, bound):
    """The statements failing with the bound `bound` (a `u8`'s range) unless the i16 `value` lies within it."""
    name = c.fresh("u8")
    return c.seq(c.let(name, c.wrap(value, "i64")), c.check(name, bound))


@fn("friendly_span_printer_precision", [("printer", PRINTER), ("precision", O_PRECISION)], PRINTER, fallible=True)
def friendly_span_printer_precision(c):
    """jiff's `precision(Option<u8>)`: a precision outside a `u8` fails with the bound `fmt_precision`."""
    checked = c.match(
        c.p("precision"), [("some", _u8_check(c, c.v("p"), "fmt_precision")), ("none", c.seq())], bind="p"
    )
    return c.seq(checked, c.ret(_with(c, precision=lambda: c.p("precision"))))


@fn("friendly_fractional_unit_to_unit", [("unit", FRACTIONAL_UNIT)], UNIT)
def friendly_fractional_unit_to_unit(c):
    return c.match(c.p("unit"), [(u, c.ret(c.enum(UNIT, u))) for u in FRACTIONAL_UNITS])


# --- the designator writer ---


@fn(
    "friendly_designator_print",
    [("designator", DESIGNATOR), ("unit", UNIT), ("plural", "bool"), ("w", SINK)],
    "i64",
    calls=["text_print", "sink_len"],
)
def friendly_designator_print(c):
    """jiff's `Designators::designator`: the unit's label in the designator's table, plural when `plural`."""

    def label(d, u):
        singular, plural = DESIGNATOR_TEXT[d][u]
        if singular == plural:
            return _text(c, singular)
        return c.if_(c.p("plural"), _text(c, plural), _text(c, singular))

    return c.seq(
        c.match(c.p("designator"), [(d, c.match(c.p("unit"), [(u, label(d, u)) for u in UNITS])) for d in DESIGNATORS]),
        done(c, "w"),
    )


@fn(
    "friendly_direction_get_sign",
    [("printer", PRINTER), ("has_calendar", "bool"), ("signum", "i8")],
    DIRECTION_SIGN,
)
def friendly_direction_get_sign(c):
    """jiff's `Direction::sign`: whether a sign leads (its byte), the text ends with ` ago`, or neither."""
    neg = lambda: c.lt(c.p("signum"), k8(c, 0))  # noqa: E731
    minus = lambda: c.ret(c.enum(DIRECTION_SIGN, "prefix", k32(c, ord("-"))))  # noqa: E731
    suffix = lambda: c.ret(c.enum(DIRECTION_SIGN, "suffix"))  # noqa: E731
    none = lambda: c.ret(c.enum(DIRECTION_SIGN, "none"))  # noqa: E731

    def spaced():
        # spaced out, a negative span is `ago` but in the `HH:MM:SS` form without calendar units
        return c.if_(c.and_(_printer(c, "hms"), c.not_(c.p("has_calendar"))), minus(), suffix())

    auto = c.match(_printer(c, "spacing"), [("none", minus())] + [(s, spaced()) for s in SPACINGS[1:]])
    force = c.if_(neg(), minus(), c.ret(c.enum(DIRECTION_SIGN, "prefix", k32(c, ord("+")))))
    return c.match(
        _printer(c, "direction"),
        [
            ("auto", c.seq(c.if_(neg(), auto), none())),
            ("sign", c.seq(c.if_(neg(), minus()), none())),
            ("force_sign", force),
            ("suffix", c.seq(c.if_(neg(), suffix()), none())),
        ],
    )


def _sign(c, has_calendar, signum, suffix):
    """The statement writing the direction's sign before the units (`suffix` false: its prefix byte) or after them
    (` ago`)."""
    b = c.fresh("sg")
    sign = c.call("friendly_direction_get_sign", c.p("printer"), has_calendar, signum)
    pre = push(c, "w", c.v(b)) if not suffix else c.seq()
    return c.match(
        sign, [("none", c.seq()), ("prefix", pre), ("suffix", _text(c, " ago") if suffix else c.seq())], bind=b
    )


@fn(
    "friendly_finish_preceding",
    [("printer", PRINTER), ("wrote", "bool"), ("w", SINK)],
    "i64",
    calls=["sink_push", "sink_len"],
)
def friendly_finish_preceding(c):
    """jiff's `finish_preceding`: after a written unit, the comma (if set) and the space between units."""
    comma = c.if_(_printer(c, "comma_after_designator"), push(c, "w", ","))
    return c.seq(
        c.if_(c.p("wrote"), c.seq(comma, _spacing(c, ["between_units", "between_units_and_designators"]))),
        done(c, "w"),
    )


@fn(
    "friendly_write_unit",
    [("printer", PRINTER), ("wrote", "bool"), ("unit", UNIT), ("value", "i64"), ("w", SINK)],
    "i64",
    calls=["friendly_finish_preceding", "text_print_int", "friendly_designator_print", "sink_push", "sink_len"],
)
def friendly_write_unit(c):
    """jiff's `DesignatorWriter::write` of a nonzero value (the caller skips a zero and records the unit written)."""
    return c.seq(
        _print(c, "friendly_finish_preceding", c.p("printer"), c.p("wrote")),
        _print(c, "text_print_int", c.p("value"), _pad(c, 0)),
        _between_designators(c),
        _print(c, "friendly_designator_print", _printer(c, "designator"), c.p("unit"), c.ne(c.p("value"), k64(c, 1))),
        done(c, "w"),
    )


@fn(
    "friendly_fraction_print",
    [("padding", "i8"), ("precision", O_PRECISION), ("integer", "i64"), ("fraction", "i32"), ("w", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_len"],
)
def friendly_fraction_print(c):
    """jiff's `FractionalPrinter::print`: the integer padded, then `.` and the fraction's digits when the precision
    asks for digits (unset: when the fraction is nonzero)."""

    def digits():
        return c.seq(push(c, "w", "."), _print(c, "fraction_print", c.p("precision"), c.p("fraction")))

    return c.seq(
        _print(c, "text_print_int", c.p("integer"), c.p("padding")),
        c.match(
            c.p("precision"),
            [
                ("some", c.if_(c.gt(c.v("p"), k16(c, 0)), digits())),
                ("none", c.if_(c.ne(c.p("fraction"), k32(c, 0)), digits())),
            ],
            bind="p",
        ),
        done(c, "w"),
    )


@fn("friendly_fraction_must_write", [("printer", PRINTER), ("integer", "i64"), ("fraction", "i32")], "bool")
def friendly_fraction_must_write(c):
    """jiff's `must_write_digits`: a nonzero fraction, or a fixed precision above zero."""
    nonzero = lambda: c.or_(c.ne(c.p("integer"), k64(c, 0)), c.ne(c.p("fraction"), k32(c, 0)))  # noqa: E731
    return c.match(
        _printer(c, "precision"),
        [("some", c.ret(c.or_(nonzero(), c.gt(c.v("p"), k16(c, 0))))), ("none", c.ret(nonzero()))],
        bind="p",
    )


@fn(
    "friendly_write_fractional",
    [
        ("printer", PRINTER),
        ("wrote", "bool"),
        ("unit", FRACTIONAL_UNIT),
        ("integer", "i64"),
        ("fraction", "i32"),
        ("w", SINK),
    ],
    "i64",
    calls=[
        "friendly_finish_preceding",
        "friendly_fraction_print",
        "friendly_designator_print",
        "friendly_fractional_unit_to_unit",
        "sink_push",
        "sink_len",
    ],
)
def friendly_write_fractional(c):
    """jiff's `write_fractional_duration` of a fraction to write (`friendly_fraction_must_write`): plural unless the
    integer is one and the fraction is zero or hidden (a precision of zero)."""
    zero_precision = c.match(
        _printer(c, "precision"), [("some", c.eq(c.v("p"), k16(c, 0))), ("none", c.k(False, "bool"))], bind="p"
    )
    plural = c.or_(c.ne(c.p("integer"), k64(c, 1)), c.and_(c.ne(c.p("fraction"), k32(c, 0)), c.not_(zero_precision)))
    unit = c.call("friendly_fractional_unit_to_unit", c.p("unit"))
    return c.seq(
        _print(c, "friendly_finish_preceding", c.p("printer"), c.p("wrote")),
        _print(c, "friendly_fraction_print", _pad(c, 0), _printer(c, "precision"), c.p("integer"), c.p("fraction")),
        _between_designators(c),
        _print(c, "friendly_designator_print", _printer(c, "designator"), unit, plural),
        done(c, "w"),
    )


@fn(
    "friendly_write_zero",
    [("printer", PRINTER), ("w", SINK)],
    "i64",
    calls=["text_print_int", "friendly_designator_print", "friendly_fractional_unit_to_unit", "sink_push", "sink_len"],
)
def friendly_write_zero(c):
    """jiff's `maybe_write_zero` when no unit was written: `0` in the fractional unit (when set) or the zero unit."""

    def label(unit):
        return _print(c, "friendly_designator_print", _printer(c, "designator"), unit, _true(c))

    unit = c.call("friendly_fractional_unit_to_unit", c.v("u"))
    return c.seq(
        _print(c, "text_print_int", k64(c, 0), _pad(c, 0)),
        _between_designators(c),
        c.match(
            _printer(c, "fractional"), [("some", label(unit)), ("none", label(_printer(c, "zero_unit")))], bind="u"
        ),
        done(c, "w"),
    )


def _write(c, unit, value):
    """The statement writing the nonzero i64 `value()` (a thunk) of the unit `unit`, recording it in `wrote`."""
    write = _print(c, "friendly_write_unit", c.p("printer"), c.v("wrote"), c.enum(UNIT, unit), value())
    return c.if_(c.ne(value(), k64(c, 0)), c.seq(write, c.set(c.v("wrote"), _true(c))))


def _write_fraction(c, unit, integer, fraction):
    """The statement writing the fraction (`integer()` an i64, `fraction()` an i32) of the fractional unit `unit`
    when it must be written, recording it in `wrote`."""
    write = _print(
        c,
        "friendly_write_fractional",
        c.p("printer"),
        c.v("wrote"),
        c.enum(FRACTIONAL_UNIT, unit),
        c.v("fi"),
        c.v("ff"),
    )
    must = c.call("friendly_fraction_must_write", c.p("printer"), c.v("fi"), c.v("ff"))
    return c.seq(
        c.let("fi", integer()), c.let("ff", fraction()), c.if_(must, c.seq(write, c.set(c.v("wrote"), _true(c))))
    )


def _zero_and_suffix(c, signum):
    """The statements ending a designator form: zero when no unit was written, then the sign's suffix."""
    return [
        c.if_(c.not_(c.v("wrote")), _print(c, "friendly_write_zero", c.p("printer"))),
        _sign(c, c.k(False, "bool"), signum(), True),
    ]


def _from_duration(c, unit, secs, nanos):
    """jiff's `FractionalPrinter::from_duration` of the duration `secs()` (an i64 of whole seconds, not negative)
    and `nanos()` (an i64 below a second): its (integer, fraction) thunks in the fractional unit `unit`."""
    k = lambda n: k64(c, n)  # noqa: E731
    per = {"hour": 3600, "minute": 60}
    if unit in per:
        return (
            lambda: c.div(secs(), k(per[unit])),
            lambda: c.wrap(c.div(c.add(c.mul(c.rem(secs(), k(per[unit])), k(NANOS)), nanos()), k(per[unit])), "i32"),
        )
    if unit == "second":
        return secs, lambda: c.wrap(nanos(), "i32")
    scale = {"millisecond": 1000, "microsecond": 10**6}[unit]
    return (
        lambda: c.add(c.mul(secs(), k(scale)), c.div(nanos(), k(NANOS // scale))),
        lambda: c.wrap(c.mul(c.rem(nanos(), k(NANOS // scale)), k(scale)), "i32"),
    )


# --- spans ---

# the span's time units below a day as (field, seconds per unit) for whole seconds and (field, nanoseconds per unit)
# for the rest
_SPAN_SECS = {"hours": 3600, "minutes": 60, "seconds": 1}
_SPAN_SUBSEC = {"milliseconds": 10**6, "microseconds": 1000, "nanoseconds": 1}


def _span_duration(c, fields):
    """Statements binding `secs` and `nanos` (i64s) to the duration of the span's units `fields` (magnitudes:
    jiff's `to_invariant_duration().unsigned_abs()` of a span of those units, all below a day)."""
    f = lambda n: c.wrap(c.get(c.p("span"), n), "i64")  # noqa: E731
    k = lambda n: k64(c, n)  # noqa: E731
    secs, nanos = k(0), k(0)
    for name in fields:
        if name in _SPAN_SECS:
            secs = c.add(secs, c.mul(f(name), k(_SPAN_SECS[name])))
        else:
            per = NANOS // _SPAN_SUBSEC[name]
            secs = c.add(secs, c.div(f(name), k(per)))
            nanos = c.add(nanos, c.mul(c.rem(f(name), k(per)), k(_SPAN_SUBSEC[name])))
    return [
        c.let("nanos", nanos),
        c.let("secs", c.add(secs, c.div(c.v("nanos"), k(NANOS)))),
        c.set(c.v("nanos"), c.rem(c.v("nanos"), k(NANOS))),
    ]


def _span_field(c, name):
    return lambda: c.wrap(c.get(c.p("span"), name), "i64")


def _span_sign(c):
    return c.get(c.p("span"), "sign")


CALENDAR = ["years", "months", "weeks", "days"]
SPAN_CALLS = [
    "friendly_direction_get_sign",
    "friendly_write_unit",
    "friendly_write_zero",
    "friendly_write_fractional",
    "friendly_fraction_must_write",
    "text_print",
    "sink_push",
    "sink_len",
]


@fn(
    "friendly_print_span_designators",
    [("printer", PRINTER), ("span", SPAN), ("w", SINK)],
    "i64",
    calls=SPAN_CALLS + ["unit_rank", "friendly_fractional_unit_to_unit"],
)
def friendly_print_span_designators(c):
    """jiff's `print_span_designators`: each nonzero unit with its designator; with a fractional unit, the units
    below it are its fraction (their duration), the units above it written as they are."""

    def arm(u):
        lower = [name for name, _, _ in FIELDS if RANK[UNIT_OF[name]] <= RANK[u]]
        integer, fraction = _from_duration(c, u, lambda: c.v("secs"), lambda: c.v("nanos"))
        return c.seq(*_span_duration(c, lower), _write_fraction(c, u, integer, fraction))

    above = c.add(c.call("unit_rank", c.call("friendly_fractional_unit_to_unit", c.v("u"))), k8(c, 1))
    return c.seq(
        c.let("wrote", c.k(False, "bool")),
        _sign(c, c.k(False, "bool"), _span_sign(c), False),
        # the rank of the smallest unit written as it is
        c.let("split", c.match(_printer(c, "fractional"), [("some", above), ("none", k8(c, 0))], bind="u")),
        *[
            c.if_(c.ge(k8(c, RANK[UNIT_OF[name]]), c.v("split")), _write(c, UNIT_OF[name], _span_field(c, name)))
            for name, _, _ in FIELDS
        ],
        c.match(
            _printer(c, "fractional"),
            [("some", c.match(c.v("fu"), [(u, arm(u)) for u in FRACTIONAL_UNITS])), ("none", c.seq())],
            bind="fu",
        ),
        *_zero_and_suffix(c, lambda: _span_sign(c)),
        done(c, "w"),
    )


@fn(
    "friendly_print_span_hms",
    [("printer", PRINTER), ("span", SPAN), ("w", SINK)],
    "i64",
    calls=SPAN_CALLS[:2] + ["friendly_finish_preceding", "text_print_int", "friendly_fraction_print"] + SPAN_CALLS[5:],
)
def friendly_print_span_hms(c):
    """jiff's `print_span_hms`: the calendar units with their designators (then a space, even without spacing),
    then `HH:MM:SS` (padded to two digits unless the padding is set), the seconds' fraction being the sub-second
    units'."""
    has_calendar = lambda: _any(c, [c.ne(_span_field(c, n)(), k64(c, 0)) for n in CALENDAR])  # noqa: E731
    calendar = c.seq(
        *[_write(c, UNIT_OF[n], _span_field(c, n)) for n in CALENDAR],
        _print(c, "friendly_finish_preceding", c.p("printer"), c.v("wrote")),
        c.match(_printer(c, "spacing"), [(s, push(c, "w", " ") if s == "none" else c.seq()) for s in SPACINGS]),
    )
    return c.seq(
        c.let("wrote", c.k(False, "bool")),
        _sign(c, has_calendar(), _span_sign(c), False),
        c.if_(has_calendar(), calendar),
        c.let("pad", _pad(c, 2)),
        _print(c, "text_print_int", _span_field(c, "hours")(), c.v("pad")),
        push(c, "w", ":"),
        _print(c, "text_print_int", _span_field(c, "minutes")(), c.v("pad")),
        push(c, "w", ":"),
        *_span_duration(c, ["seconds", "milliseconds", "microseconds", "nanoseconds"]),
        _print(
            c, "friendly_fraction_print", c.v("pad"), _printer(c, "precision"), c.v("secs"), c.wrap(c.v("nanos"), "i32")
        ),
        _sign(c, has_calendar(), _span_sign(c), True),
        done(c, "w"),
    )


@fn(
    "friendly_span_printer_span_to_string",
    [("printer", PRINTER), ("span", SPAN), ("w", SINK)],
    "i64",
    calls=["friendly_print_span_hms", "friendly_print_span_designators"],
)
def friendly_span_printer_span_to_string(c):
    return _hms_or_designators(c, "span")


def _hms_or_designators(c, kind):
    """The printer's `HH:MM:SS` form (`hms`) or its designators of the parameter `kind` (`span`, `duration`)."""
    args = lambda: (c.p("printer"), c.p(kind), c.p("w"))  # noqa: E731
    return c.if_(
        _printer(c, "hms"),
        c.ret(c.call("friendly_print_" + kind + "_hms", *args())),
        c.ret(c.call("friendly_print_" + kind + "_designators", *args())),
    )


# --- signed durations ---


def _magnitude(c):
    """Statements binding the duration's magnitude: `ns` (an i32, not negative), `h`, `mi`, `s` (i64s: its hours,
    the minutes and seconds left), from `m` (the seconds negated, never positive)."""
    secs = lambda: c.get(c.p("duration"), "secs")  # noqa: E731
    v = c.v
    return [
        c.let("ns", c.get(c.p("duration"), "nanos")),
        c.if_(c.lt(v("ns"), k32(c, 0)), c.set(v("ns"), c.neg(v("ns")))),
        c.let("m", c.if_(c.gt(secs(), k64(c, 0)), c.neg(secs()), secs())),
        c.let("h", c.neg(c.div(v("m"), k64(c, 3600)))),
        c.let("r", c.rem(v("m"), k64(c, 3600))),
        c.let("mi", c.neg(c.div(v("r"), k64(c, 60)))),
        c.let("s", c.neg(c.rem(v("r"), k64(c, 60)))),
        c.let("ns64", c.wrap(v("ns"), "i64")),
    ]


def _duration_arm(c, unit):
    """The statements of `print_duration_designators` for the fractional unit `unit` (None: no fraction)."""
    v = c.v
    k = lambda n: k64(c, n)  # noqa: E731
    lit = lambda name: (lambda: v(name))  # noqa: E731
    ms, us = (lambda: c.div(v("ns64"), k(10**6))), (lambda: c.div(c.rem(v("ns64"), k(10**6)), k(1000)))
    whole = [("hour", lit("h")), ("minute", lit("mi")), ("second", lit("s")), ("millisecond", ms)]
    if unit is None:
        units = whole + [("microsecond", us), ("nanosecond", lambda: c.rem(v("ns64"), k(1000)))]
        return c.seq(*[_write(c, u, x) for u, x in units])
    # the units above the fractional one, written as they are
    above = {"hour": 0, "minute": 1, "second": 2, "millisecond": 3, "microsecond": 4}[unit]
    fractions = {
        "hour": (lit("h"), lambda: c.add(c.mul(c.add(c.mul(v("mi"), k(60)), v("s")), k(NANOS)), v("ns64")), 3600),
        "minute": (lit("mi"), lambda: c.add(c.mul(v("s"), k(NANOS)), v("ns64")), 60),
        "second": (lit("s"), lit("ns64"), 1),
        "millisecond": (ms, lambda: c.mul(c.rem(v("ns64"), k(10**6)), k(1000)), 1),
        "microsecond": (us, lambda: c.mul(c.rem(v("ns64"), k(1000)), k(10**6)), 1),
    }
    integer, nanos, per = fractions[unit]
    fraction = lambda: c.wrap(c.div(nanos(), k(per)), "i32")  # noqa: E731
    return c.seq(*[_write(c, u, x) for u, x in whole[:above]], _write_fraction(c, unit, integer, fraction))


@fn(
    "friendly_print_duration_designators",
    [("printer", PRINTER), ("duration", SD), ("w", SINK)],
    "i64",
    calls=SPAN_CALLS + ["signed_duration_signum"],
)
def friendly_print_duration_designators(c):
    """jiff's `print_signed_duration_designators`: hours down to nanoseconds, each when nonzero; with a fractional
    unit, the rest below it as its fraction."""
    signum = lambda: c.call("signed_duration_signum", c.p("duration"))  # noqa: E731
    return c.seq(
        *_magnitude(c),
        c.let("wrote", c.k(False, "bool")),
        _sign(c, c.k(False, "bool"), signum(), False),
        c.match(
            _printer(c, "fractional"),
            [
                ("some", c.match(c.v("fu"), [(u, _duration_arm(c, u)) for u in FRACTIONAL_UNITS])),
                ("none", _duration_arm(c, None)),
            ],
            bind="fu",
        ),
        *_zero_and_suffix(c, signum),
        done(c, "w"),
    )


@fn(
    "friendly_print_duration_hms",
    [("printer", PRINTER), ("duration", SD), ("w", SINK)],
    "i64",
    calls=["text_print_int", "friendly_fraction_print", "text_print", "sink_push", "sink_len"],
)
def friendly_print_duration_hms(c):
    """jiff's `print_signed_duration_hms`: `-` before a negative duration (unless the direction is `suffix`, which
    writes ` ago` after it), `+` before any other with `force_sign`, then `HH:MM:SS` and the fraction."""
    v = c.v
    secs = c.get(c.p("duration"), "secs")
    neg = c.or_(c.lt(secs, k64(c, 0)), c.lt(c.get(c.p("duration"), "nanos"), k32(c, 0)))

    def direction(arms):
        return c.match(_printer(c, "direction"), [(d, arms.get(d, c.seq())) for d in DIRECTIONS])

    minus = direction({d: push(c, "w", "-") for d in DIRECTIONS if d != "suffix"})
    return c.seq(
        c.let("neg", neg),
        *_magnitude(c),
        c.if_(v("neg"), minus, direction({"force_sign": push(c, "w", "+")})),
        c.let("pad", _pad(c, 2)),
        _print(c, "text_print_int", v("h"), v("pad")),
        push(c, "w", ":"),
        _print(c, "text_print_int", v("mi"), v("pad")),
        push(c, "w", ":"),
        _print(c, "friendly_fraction_print", v("pad"), _printer(c, "precision"), v("s"), v("ns")),
        c.if_(v("neg"), direction({"suffix": _text(c, " ago")})),
        done(c, "w"),
    )


@fn(
    "friendly_span_printer_duration_to_string",
    [("printer", PRINTER), ("duration", SD), ("w", SINK)],
    "i64",
    calls=["friendly_print_duration_hms", "friendly_print_duration_designators"],
)
def friendly_span_printer_duration_to_string(c):
    return _hms_or_designators(c, "duration")


# --- the alternate `Display` forms ---


@fn(
    "span_display_alternate_to_string",
    [("span", SPAN), ("w", SINK)],
    "i64",
    calls=["friendly_span_printer_new", "friendly_span_printer_span_to_string"],
)
def span_display_alternate_to_string(c):
    printer = c.call("friendly_span_printer_new")
    return c.ret(c.call("friendly_span_printer_span_to_string", printer, c.p("span"), c.p("w")))


@fn(
    "signed_duration_display_alternate_to_string",
    [("duration", SD), ("w", SINK)],
    "i64",
    calls=["friendly_span_printer_new", "friendly_span_printer_duration_to_string"],
)
def signed_duration_display_alternate_to_string(c):
    printer = c.call("friendly_span_printer_new")
    return c.ret(c.call("friendly_span_printer_duration_to_string", printer, c.p("duration"), c.p("w")))


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


def printer(**set_):
    """A printer argument: jiff's default with the options `set_`."""
    out = {
        "designator": "compact",
        "spacing": "between_units",
        "direction": "auto",
        "fractional": NONE,
        "comma_after_designator": False,
        "hms": False,
        "padding": NONE,
        "precision": NONE,
        "zero_unit": "second",
    }
    assert set(set_) <= set(out), set_
    out.update(set_)
    return out


DEFAULT = printer()
ALL = span(
    years=2,
    months=1,
    weeks=3,
    days=15,
    hours=7,
    minutes=26,
    seconds=24,
    milliseconds=123,
    microseconds=456,
    nanoseconds=789,
)
ONES_NEG = span(**{n: -1 for n, _, _ in FIELDS})
_MAX = {
    "years": 19998,
    "months": 239976,
    "weeks": 1043497,
    "days": 7304484,
    "hours": 175307616,
    "minutes": 10518456960,
    "seconds": 631107417600,
    "milliseconds": 631107417600000,
    "microseconds": 631107417600000000,
    "nanoseconds": I64_MAX,
}
SPAN_MAX = span(**_MAX)
SPAN_MIN = span(**{n: -x for n, x in _MAX.items()})
TIME_ONLY = span(hours=1, minutes=1, seconds=1, milliseconds=1, microseconds=1, nanoseconds=1)
SUBSEC = span(seconds=1, milliseconds=500)
SPANS = [
    span(),
    span(years=1),
    span(years=-1),
    ALL,
    ONES_NEG,
    span(days=-1, nanoseconds=-1),
    span(weeks=2),
    TIME_ONLY,
    span(minutes=90),
    SUBSEC,
    span(milliseconds=1),
    span(microseconds=1, nanoseconds=1),
    span(milliseconds=1500, microseconds=2_000_001, nanoseconds=999),
    span(hours=-5, minutes=-30),
    span(seconds=-1, nanoseconds=-500_000_000),
    span(nanoseconds=I64_MAX),
    span(hours=175307616, minutes=10518456960, seconds=631107417600),
    span(milliseconds=631107417600000, microseconds=631107417600000000, nanoseconds=I64_MAX),
    SPAN_MAX,
    SPAN_MIN,
]
SD_ALL = sd(2 * 3600 + 3 * 60 + 4, 5_006_007)
DURATIONS = [
    sd(0),
    sd(1),
    sd(-1),
    sd(0, 1),
    sd(0, -1),
    sd(59, 999_999_999),
    sd(60),
    sd(3600),
    sd(3661, 1_001_001),
    sd(-3661, -1_001_001),
    SD_ALL,
    sd(86400 * 2 + 5),
    sd(1, 500_000_000),
    sd(0, 1500),
    sd(5400),
    sd(-90, -250_000_000),
    sd(I64_MAX, 999_999_999),
    sd(I64_MIN, -999_999_999),
    sd(I64_MIN),
    sd(I64_MAX),
]
FEW_SPANS = [span(), ALL, ONES_NEG, span(seconds=-1, nanoseconds=-500_000_000), SPAN_MIN]
FEW_DURATIONS = [sd(0), SD_ALL, sd(-3661, -1_001_001), sd(-1), sd(I64_MIN, -999_999_999)]


def _print_cases(p, spans, durations):
    for s in spans:
        case("friendly_span_printer_span_to_string", p, s)
    for d in durations:
        case("friendly_span_printer_duration_to_string", p, d)


# the printer's options
case("friendly_span_printer_new")
_BASES = [
    DEFAULT,
    printer(
        designator="verbose",
        spacing="none",
        direction="suffix",
        fractional=some("minute"),
        comma_after_designator=True,
        hms=True,
        padding=some(3),
        precision=some(2),
        zero_unit="day",
    ),
]
for _p in _BASES:
    for _d in DESIGNATORS:
        case("friendly_span_printer_designator", _p, _d)
    for _s in SPACINGS:
        case("friendly_span_printer_spacing", _p, _s)
    for _d in DIRECTIONS:
        case("friendly_span_printer_direction", _p, _d)
    for _u in [NONE] + [some(u) for u in FRACTIONAL_UNITS]:
        case("friendly_span_printer_fractional", _p, _u)
    for _y in [True, False]:
        case("friendly_span_printer_comma_after_designator", _p, _y)
        case("friendly_span_printer_hours_minutes_seconds", _p, _y)
    for _n in [0, 1, 20, 21, 255, 256, -1, -32768, 32767]:
        case("friendly_span_printer_padding", _p, _n)
    for _pr in [NONE, some(0), some(9), some(10), some(255), some(256), some(-1)]:
        case("friendly_span_printer_precision", _p, _pr)
for _u in UNITS:
    case("friendly_span_printer_zero_unit", DEFAULT, _u)
for _u in FRACTIONAL_UNITS:
    case("friendly_fractional_unit_to_unit", _u)

# every designator, spacing and direction together
for _d in DESIGNATORS:
    for _s in SPACINGS:
        for _dr in DIRECTIONS:
            _print_cases(printer(designator=_d, spacing=_s, direction=_dr), [span(), ALL, ONES_NEG], [SD_ALL, sd(-1)])
# every unit's label, singular and plural, on each designator
for _d in DESIGNATORS:
    _print_cases(
        printer(designator=_d), [TIME_ONLY, span(years=1, months=1, weeks=1, days=1), SUBSEC], [sd(3661, 1_001_001)]
    )
    _print_cases(
        printer(designator=_d, spacing="none"), [span(years=2, months=2, weeks=2, days=2)], [sd(7322, 2_002_002)]
    )
# the fractional units and the precision
for _u in [NONE] + [some(u) for u in FRACTIONAL_UNITS]:
    for _pr in [NONE, some(0), some(2), some(9), some(255)]:
        _p = printer(fractional=_u, precision=_pr, designator="verbose" if _pr == some(0) else "compact")
        _print_cases(
            _p,
            [span(), ALL, span(hours=1, minutes=30), SUBSEC, span(seconds=1)],
            [sd(0), SD_ALL, sd(5400), sd(1, 500_000_000), sd(-1)],
        )
for _u in FRACTIONAL_UNITS:
    _p = printer(fractional=some(_u), designator="short")
    _print_cases(_p, SPANS, DURATIONS)
# the `HH:MM:SS` form
for _s in SPACINGS:
    for _dr in DIRECTIONS:
        _p = printer(hms=True, spacing=_s, direction=_dr)
        _print_cases(_p, [ALL, ONES_NEG, span(minutes=-90), span()], [sd(-3661, -1_001_001), sd(0), SD_ALL])
for _pd, _pr in [
    (NONE, NONE),
    (some(0), NONE),
    (some(1), some(0)),
    (some(5), some(3)),
    (some(20), some(9)),
    (some(21), some(255)),
    (some(255), NONE),
    (NONE, some(1)),
]:
    _p = printer(hms=True, padding=_pd, precision=_pr, designator="verbose", comma_after_designator=True)
    _print_cases(
        _p, [ALL, span(hours=-123, seconds=-1, nanoseconds=-1), SPAN_MAX], [SD_ALL, sd(I64_MIN, -999_999_999), sd(0, 1)]
    )
_print_cases(printer(hms=True), SPANS, DURATIONS)
# padding, commas and the zero unit in the designator form
for _pd in [some(0), some(2), some(20), some(255)]:
    _print_cases(printer(padding=_pd), [ALL, span()], [SD_ALL, sd(I64_MIN, -999_999_999)])
for _s in SPACINGS:
    _print_cases(printer(comma_after_designator=True, spacing=_s), [ALL, ONES_NEG, span(hours=3)], [SD_ALL])
for _u in UNITS:
    _print_cases(printer(zero_unit=_u, designator="verbose"), [span()], [sd(0)])
    _print_cases(printer(zero_unit=_u, fractional=some("millisecond"), padding=some(2)), [span()], [sd(0)])
# every span and duration, the default printer and the verbose one
for _p in [DEFAULT, printer(designator="verbose", spacing="between_units_and_designators")]:
    _print_cases(_p, SPANS, DURATIONS)
for _s in SPANS:
    case("span_display_alternate_to_string", _s)
for _d in DURATIONS:
    case("signed_duration_display_alternate_to_string", _d)

# --- the oracle (oracle.py) ---

FF = "jiff::fmt::friendly::"


def _camel(name):
    return "".join(p.capitalize() for p in name.split("_"))


def _rust_enum(rust_type, names):
    return {n: FF + rust_type + "::" + _camel(n) for n in names}


RUST_DESIGNATORS = _rust_enum("Designator", DESIGNATORS)
RUST_SPACINGS = _rust_enum("Spacing", SPACINGS)
RUST_DIRECTIONS = _rust_enum("Direction", DIRECTIONS)
RUST_FRACTIONAL_UNITS = _rust_enum("FractionalUnit", FRACTIONAL_UNITS)


def _rust_fractional(u):
    return "Some({})".format(RUST_FRACTIONAL_UNITS[u["some"]]) if "some" in u else "None"


def _rust_printer(p):
    out = FF + "SpanPrinter::new()"
    out += ".designator({})".format(RUST_DESIGNATORS[p["designator"]])
    out += ".spacing({})".format(RUST_SPACINGS[p["spacing"]])
    out += ".direction({})".format(RUST_DIRECTIONS[p["direction"]])
    out += ".fractional({})".format(_rust_fractional(p["fractional"]))
    out += ".comma_after_designator({})".format("true" if p["comma_after_designator"] else "false")
    out += ".hours_minutes_seconds({})".format("true" if p["hms"] else "false")
    if "some" in p["padding"]:
        out += ".padding({}u8)".format(p["padding"]["some"])
    if "some" in p["precision"]:
        out += ".precision(Some({}u8))".format(p["precision"]["some"])
    return out + ".zero_unit(jiff::Unit::{})".format(RUST_UNITS[p["zero_unit"]])


ORACLE = {
    "friendly_span_printer_new": "FspOut(" + FF + "SpanPrinter::new())",
    "friendly_span_printer_designator": "FspOut({FSP0}.designator({FDS1}))",
    "friendly_span_printer_spacing": "FspOut({FSP0}.spacing({FSC1}))",
    "friendly_span_printer_direction": "FspOut({FSP0}.direction({FDR1}))",
    "friendly_span_printer_fractional": "FspOut({FSP0}.fractional({OFU1}))",
    "friendly_span_printer_comma_after_designator": "FspOut({FSP0}.comma_after_designator({a1}))",
    "friendly_span_printer_hours_minutes_seconds": "FspOut({FSP0}.hours_minutes_seconds({a1}))",
    "friendly_span_printer_padding": "fmt_friendly_padding({FSP0}, {a1})",
    "friendly_span_printer_precision": "fmt_friendly_precision({FSP0}, {OP1})",
    "friendly_span_printer_zero_unit": "FspOut({FSP0}.zero_unit(jiff::Unit::{U1}))",
    "friendly_fractional_unit_to_unit": "jiff::Unit::from({FFU0})",
    "friendly_span_printer_span_to_string": "{FSP0}.span_to_string(&{SP1})",
    "friendly_span_printer_duration_to_string": "{FSP0}.duration_to_string(&{S1})",
    "span_display_alternate_to_string": 'format!("{{:#}}", {SP0})',
    "signed_duration_display_alternate_to_string": 'format!("{{:#}}", {S0})',
}

ORACLE_ARGS = {PRINTER: ("FSP", _rust_printer), O_FRACTIONAL_UNIT: ("OFU", _rust_fractional)}

ORACLE_ENUM_ARGS = {
    DESIGNATOR: ("FDS", RUST_DESIGNATORS),
    SPACING: ("FSC", RUST_SPACINGS),
    DIRECTION: ("FDR", RUST_DIRECTIONS),
    FRACTIONAL_UNIT: ("FFU", RUST_FRACTIONAL_UNITS),
}

# `FspOut`: a printer as its JSON (jiff gives its options only through `Debug`: its designator table names the
# designator); `fmt_friendly_padding`, `fmt_friendly_precision`: the setters over the port's wider parameters (a
# value outside a `u8` fails as the port's does).
ORACLE_OUT = """
struct FspOut(jiff::fmt::friendly::SpanPrinter);

fn fmt_friendly_option(debug: &str, name: &str, quoted: bool) -> String {
    let field = fmt_debug_field(debug, name);
    match field.strip_prefix("Some(") {
        Some(p) => {
            let p = p.strip_suffix(')').unwrap();
            if quoted {
                format!("{{\\"some\\":\\"{}\\"}}", snake(p))
            } else {
                format!("{{\\"some\\":{}}}", p)
            }
        }
        None => {
            assert_eq!(field, "None");
            "{\\"none\\":null}".to_string()
        }
    }
}

impl Out for FspOut {
    fn out(&self) -> String {
        let debug = format!("{:?}", self.0);
        let designator = if debug.contains("\\"nanosecond\\"") {
            "verbose"
        } else if debug.contains("\\"nsec\\"") {
            "short"
        } else if debug.contains("\\"µs\\"") {
            "compact"
        } else {
            assert!(debug.contains("\\"us\\""));
            "human_time"
        };
        format!(
            "{{\\"designator\\":\\"{}\\",\\"spacing\\":\\"{}\\",\\"direction\\":\\"{}\\",\\"fractional\\":{},\\"comma_after_designator\\":{},\\"hms\\":{},\\"padding\\":{},\\"precision\\":{},\\"zero_unit\\":\\"{}\\"}}",
            designator,
            snake(fmt_debug_field(&debug, "spacing")),
            snake(fmt_debug_field(&debug, "direction")),
            fmt_friendly_option(&debug, "fractional", true),
            fmt_debug_field(&debug, "comma_after_designator"),
            fmt_debug_field(&debug, "hms"),
            fmt_friendly_option(&debug, "padding", false),
            fmt_friendly_option(&debug, "precision", false),
            snake(fmt_debug_field(&debug, "zero_unit")),
        )
    }
}

fn fmt_friendly_padding(p: jiff::fmt::friendly::SpanPrinter, digits: i64) -> Result<FspOut, String> {
    match u8::try_from(digits) {
        Ok(d) => Ok(FspOut(p.padding(d))),
        Err(_) => Err("parameter 'padding' is not in the required range of 0..=255".to_string()),
    }
}

fn fmt_friendly_precision(p: jiff::fmt::friendly::SpanPrinter, precision: Option<i64>) -> Result<FspOut, String> {
    match precision {
        Some(v) if !(0..=255).contains(&v) => {
            Err("parameter 'precision' is not in the required range of 0..=255".to_string())
        }
        _ => Ok(FspOut(p.precision(precision.map(|v| v as u8)))),
    }
}
"""
