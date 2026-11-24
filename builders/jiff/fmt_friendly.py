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

from .duration import SIGNED_DURATION, signed_duration_argument
from .fmt_util import NONE, OPTION_PRECISION, some
from .round import RANK, RUST_UNITS, UNIT, UNITS
from .span import FIELDS, SPAN, UNIT_OF, span
from .spec import I64_MAX, I64_MIN, Case, enum, function, option, struct
from .text import SINK, done, push

DESIGNATORS = ["verbose", "short", "compact", "human_time"]
SPACINGS = ["none", "between_units", "between_units_and_designators"]
DIRECTIONS = ["auto", "sign", "force_sign", "suffix"]
FRACTIONAL_UNITS = ["hour", "minute", "second", "millisecond", "microsecond"]

DESIGNATOR = enum("friendly_designator", *DESIGNATORS)
SPACING = enum("friendly_spacing", *SPACINGS)
DIRECTION = enum("friendly_direction", *DIRECTIONS)
FRACTIONAL_UNIT = enum("friendly_fractional_unit", *FRACTIONAL_UNITS)
OPTION_FRACTIONAL_UNIT = option(FRACTIONAL_UNIT)
DIRECTION_SIGN = enum("friendly_direction_sign", "none", ("prefix", "i32"), "suffix")

PRINTER = struct(
    "friendly_span_printer",
    ("designator", DESIGNATOR),
    ("spacing", SPACING),
    ("direction", DIRECTION),
    ("fractional", OPTION_FRACTIONAL_UNIT),
    ("comma_after_designator", "bool"),
    ("hms", "bool"),
    ("padding", OPTION_PRECISION),
    ("precision", OPTION_PRECISION),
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
    "verbose": {unit: (unit, unit + "s") for unit in UNITS},
    "short": {unit: (label, label + "s") for unit, label in zip(UNITS, _SHORT)},
    "compact": {unit: (label, label) for unit, label in zip(UNITS, _COMPACT)},
    "human_time": {unit: (label, "months" if label == "month" else label) for unit, label in zip(UNITS, _HUMAN)},
}

# the most digits jiff pads an integer to (buffer.rs MAX_INTEGER_LEN)
PADDING_MAX = 20
NANOS = 10**9


def _print(context, name, *args):
    """The statement calling the printer `name` with `args` and the sink `sink`."""
    return context.sequence(context.call(name, *args, context.parameter("sink")), context.sequence())


def _text(context, value):
    return _print(context, "text_print", context.text_constant(value))


def _printer(context, field):
    return context.get(context.parameter("printer"), field)


def _true(context):
    return context.constant(True, "bool")


def _pad(context, default):
    """The printer's padding (`default` when unset), at most `PADDING_MAX` (an i8)."""
    padding = context.fresh("padding")
    some_ = context.if_(
        context.greater(context.use(padding), context.constant_i16(PADDING_MAX)),
        context.constant_i8(PADDING_MAX),
        context.wrap(context.use(padding), "i8"),
    )
    return context.match(
        _printer(context, "padding"), [("some", some_), ("none", context.constant_i8(default))], bind=padding
    )


def _spacing(context, spaced):
    """The statement writing a space when the printer's spacing is one of `spaced`."""
    return context.match(
        _printer(context, "spacing"),
        [(spacing, push(context, "sink", " ") if spacing in spaced else context.sequence()) for spacing in SPACINGS],
    )


def _between_designators(context):
    """jiff's `between_units_and_designators` space."""
    return _spacing(context, ["between_units_and_designators"])


def _any(context, conditions):
    out = conditions[0]
    for condition in conditions[1:]:
        out = context.or_(out, condition)
    return out


# --- the printer and its options ---


@function("friendly_span_printer_new", [], PRINTER)
def friendly_span_printer_new(context):
    return context.return_(
        context.new(
            PRINTER,
            designator=context.enum(DESIGNATOR, "compact"),
            spacing=context.enum(SPACING, "between_units"),
            direction=context.enum(DIRECTION, "auto"),
            fractional=context.none(OPTION_FRACTIONAL_UNIT),
            comma_after_designator=context.constant(False, "bool"),
            hms=context.constant(False, "bool"),
            padding=context.none(OPTION_PRECISION),
            precision=context.none(OPTION_PRECISION),
            zero_unit=context.enum(UNIT, "second"),
        )
    )


def _with(context, **set_):
    """The printer parameter with the fields `set_` (thunks) replaced."""
    fields = {field: (lambda field=field: _printer(context, field)) for field in PRINTER_FIELDS}
    fields.update(set_)
    return context.new(PRINTER, **{field: value() for field, value in fields.items()})


def _setter(name, field, parameter, type_):
    @function("friendly_span_printer_" + name, [("printer", PRINTER), (parameter, type_)], PRINTER)
    def setter(context):
        return context.return_(_with(context, **{field: lambda: context.parameter(parameter)}))

    return setter


_setter("designator", "designator", "designator", DESIGNATOR)
_setter("spacing", "spacing", "spacing", SPACING)
_setter("direction", "direction", "direction", DIRECTION)
_setter("fractional", "fractional", "unit", OPTION_FRACTIONAL_UNIT)
_setter("comma_after_designator", "comma_after_designator", "yes", "bool")
_setter("hours_minutes_seconds", "hms", "yes", "bool")
_setter("zero_unit", "zero_unit", "unit", UNIT)


@function("friendly_span_printer_padding", [("printer", PRINTER), ("digits", "i16")], PRINTER, fallible=True)
def friendly_span_printer_padding(context):
    """jiff's `padding(u8)`: the digits outside a `u8` fail with the bound `fmt_padding`."""
    return context.sequence(
        _u8_check(context, context.parameter("digits"), "fmt_padding"),
        context.return_(_with(context, padding=lambda: context.some(OPTION_PRECISION, context.parameter("digits")))),
    )


def _u8_check(context, value, bound):
    """The statements failing with the bound `bound` (a `u8`'s range) unless the i16 `value` lies within it."""
    name = context.fresh("u8_value")
    return context.sequence(context.let(name, context.wrap(value, "i64")), context.check(name, bound))


@function(
    "friendly_span_printer_precision", [("printer", PRINTER), ("precision", OPTION_PRECISION)], PRINTER, fallible=True
)
def friendly_span_printer_precision(context):
    """jiff's `precision(Option<u8>)`: a precision outside a `u8` fails with the bound `fmt_precision`."""
    checked = context.match(
        context.parameter("precision"),
        [("some", _u8_check(context, context.use("precision_digits"), "fmt_precision")), ("none", context.sequence())],
        bind="precision_digits",
    )
    return context.sequence(checked, context.return_(_with(context, precision=lambda: context.parameter("precision"))))


@function("friendly_fractional_unit_to_unit", [("unit", FRACTIONAL_UNIT)], UNIT)
def friendly_fractional_unit_to_unit(context):
    return context.match(
        context.parameter("unit"), [(unit, context.return_(context.enum(UNIT, unit))) for unit in FRACTIONAL_UNITS]
    )


# --- the designator writer ---


@function(
    "friendly_designator_print",
    [("designator", DESIGNATOR), ("unit", UNIT), ("plural", "bool"), ("sink", SINK)],
    "i64",
    calls=["text_print", "sink_length"],
)
def friendly_designator_print(context):
    """jiff's `Designators::designator`: the unit's label in the designator's table, plural when `plural`."""

    def label(designator, unit):
        singular, plural = DESIGNATOR_TEXT[designator][unit]
        if singular == plural:
            return _text(context, singular)
        return context.if_(context.parameter("plural"), _text(context, plural), _text(context, singular))

    return context.sequence(
        context.match(
            context.parameter("designator"),
            [
                (
                    designator,
                    context.match(context.parameter("unit"), [(unit, label(designator, unit)) for unit in UNITS]),
                )
                for designator in DESIGNATORS
            ],
        ),
        done(context, "sink"),
    )


@function(
    "friendly_direction_get_sign",
    [("printer", PRINTER), ("has_calendar", "bool"), ("signum", "i8")],
    DIRECTION_SIGN,
)
def friendly_direction_get_sign(context):
    """jiff's `Direction::sign`: whether a sign leads (its byte), the text ends with ` ago`, or neither."""

    def negative():
        return context.less(context.parameter("signum"), context.constant_i8(0))

    def minus():
        return context.return_(context.enum(DIRECTION_SIGN, "prefix", context.constant_i32(ord("-"))))

    def suffix():
        return context.return_(context.enum(DIRECTION_SIGN, "suffix"))

    def none():
        return context.return_(context.enum(DIRECTION_SIGN, "none"))

    def spaced():
        # spaced out, a negative span is `ago` but in the `HH:MM:SS` form without calendar units
        return context.if_(
            context.and_(_printer(context, "hms"), context.not_(context.parameter("has_calendar"))), minus(), suffix()
        )

    auto = context.match(
        _printer(context, "spacing"), [("none", minus())] + [(spacing, spaced()) for spacing in SPACINGS[1:]]
    )
    force = context.if_(
        negative(), minus(), context.return_(context.enum(DIRECTION_SIGN, "prefix", context.constant_i32(ord("+"))))
    )
    return context.match(
        _printer(context, "direction"),
        [
            ("auto", context.sequence(context.if_(negative(), auto), none())),
            ("sign", context.sequence(context.if_(negative(), minus()), none())),
            ("force_sign", force),
            ("suffix", context.sequence(context.if_(negative(), suffix()), none())),
        ],
    )


def _sign(context, has_calendar, signum, suffix):
    """The statement writing the direction's sign before the units (`suffix` false: its prefix byte) or after them
    (` ago`)."""
    sign_byte = context.fresh("sign_byte")
    sign = context.call("friendly_direction_get_sign", context.parameter("printer"), has_calendar, signum)
    prefix = push(context, "sink", context.use(sign_byte)) if not suffix else context.sequence()
    return context.match(
        sign,
        [
            ("none", context.sequence()),
            ("prefix", prefix),
            ("suffix", _text(context, " ago") if suffix else context.sequence()),
        ],
        bind=sign_byte,
    )


@function(
    "friendly_finish_preceding",
    [("printer", PRINTER), ("wrote", "bool"), ("sink", SINK)],
    "i64",
    calls=["sink_push", "sink_length"],
)
def friendly_finish_preceding(context):
    """jiff's `finish_preceding`: after a written unit, the comma (if set) and the space between units."""
    comma = context.if_(_printer(context, "comma_after_designator"), push(context, "sink", ","))
    return context.sequence(
        context.if_(
            context.parameter("wrote"),
            context.sequence(comma, _spacing(context, ["between_units", "between_units_and_designators"])),
        ),
        done(context, "sink"),
    )


@function(
    "friendly_write_unit",
    [("printer", PRINTER), ("wrote", "bool"), ("unit", UNIT), ("value", "i64"), ("sink", SINK)],
    "i64",
    calls=["friendly_finish_preceding", "text_print_int", "friendly_designator_print", "sink_push", "sink_length"],
)
def friendly_write_unit(context):
    """jiff's `DesignatorWriter::write` of a nonzero value (the caller skips a zero and records the unit written)."""
    return context.sequence(
        _print(context, "friendly_finish_preceding", context.parameter("printer"), context.parameter("wrote")),
        _print(context, "text_print_int", context.parameter("value"), _pad(context, 0)),
        _between_designators(context),
        _print(
            context,
            "friendly_designator_print",
            _printer(context, "designator"),
            context.parameter("unit"),
            context.not_equal(context.parameter("value"), context.constant_i64(1)),
        ),
        done(context, "sink"),
    )


@function(
    "friendly_fraction_print",
    [("padding", "i8"), ("precision", OPTION_PRECISION), ("integer", "i64"), ("fraction", "i32"), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_length"],
)
def friendly_fraction_print(context):
    """jiff's `FractionalPrinter::print`: the integer padded, then `.` and the fraction's digits when the precision
    asks for digits (unset: when the fraction is nonzero)."""

    def digits():
        return context.sequence(
            push(context, "sink", "."),
            _print(context, "fraction_print", context.parameter("precision"), context.parameter("fraction")),
        )

    return context.sequence(
        _print(context, "text_print_int", context.parameter("integer"), context.parameter("padding")),
        context.match(
            context.parameter("precision"),
            [
                (
                    "some",
                    context.if_(context.greater(context.use("precision_digits"), context.constant_i16(0)), digits()),
                ),
                (
                    "none",
                    context.if_(context.not_equal(context.parameter("fraction"), context.constant_i32(0)), digits()),
                ),
            ],
            bind="precision_digits",
        ),
        done(context, "sink"),
    )


@function("friendly_fraction_must_write", [("printer", PRINTER), ("integer", "i64"), ("fraction", "i32")], "bool")
def friendly_fraction_must_write(context):
    """jiff's `must_write_digits`: a nonzero fraction, or a fixed precision above zero."""

    def nonzero():
        return context.or_(
            context.not_equal(context.parameter("integer"), context.constant_i64(0)),
            context.not_equal(context.parameter("fraction"), context.constant_i32(0)),
        )

    return context.match(
        _printer(context, "precision"),
        [
            (
                "some",
                context.return_(
                    context.or_(nonzero(), context.greater(context.use("precision_digits"), context.constant_i16(0)))
                ),
            ),
            ("none", context.return_(nonzero())),
        ],
        bind="precision_digits",
    )


@function(
    "friendly_write_fractional",
    [
        ("printer", PRINTER),
        ("wrote", "bool"),
        ("unit", FRACTIONAL_UNIT),
        ("integer", "i64"),
        ("fraction", "i32"),
        ("sink", SINK),
    ],
    "i64",
    calls=[
        "friendly_finish_preceding",
        "friendly_fraction_print",
        "friendly_designator_print",
        "friendly_fractional_unit_to_unit",
        "sink_push",
        "sink_length",
    ],
)
def friendly_write_fractional(context):
    """jiff's `write_fractional_duration` of a fraction to write (`friendly_fraction_must_write`): plural unless the
    integer is one and the fraction is zero or hidden (a precision of zero)."""
    zero_precision = context.match(
        _printer(context, "precision"),
        [
            ("some", context.equal(context.use("precision_digits"), context.constant_i16(0))),
            ("none", context.constant(False, "bool")),
        ],
        bind="precision_digits",
    )
    plural = context.or_(
        context.not_equal(context.parameter("integer"), context.constant_i64(1)),
        context.and_(
            context.not_equal(context.parameter("fraction"), context.constant_i32(0)), context.not_(zero_precision)
        ),
    )
    unit = context.call("friendly_fractional_unit_to_unit", context.parameter("unit"))
    return context.sequence(
        _print(context, "friendly_finish_preceding", context.parameter("printer"), context.parameter("wrote")),
        _print(
            context,
            "friendly_fraction_print",
            _pad(context, 0),
            _printer(context, "precision"),
            context.parameter("integer"),
            context.parameter("fraction"),
        ),
        _between_designators(context),
        _print(context, "friendly_designator_print", _printer(context, "designator"), unit, plural),
        done(context, "sink"),
    )


@function(
    "friendly_write_zero",
    [("printer", PRINTER), ("sink", SINK)],
    "i64",
    calls=[
        "text_print_int",
        "friendly_designator_print",
        "friendly_fractional_unit_to_unit",
        "sink_push",
        "sink_length",
    ],
)
def friendly_write_zero(context):
    """jiff's `maybe_write_zero` when no unit was written: `0` in the fractional unit (when set) or the zero unit."""

    def label(unit):
        return _print(context, "friendly_designator_print", _printer(context, "designator"), unit, _true(context))

    unit = context.call("friendly_fractional_unit_to_unit", context.use("fractional_unit"))
    return context.sequence(
        _print(context, "text_print_int", context.constant_i64(0), _pad(context, 0)),
        _between_designators(context),
        context.match(
            _printer(context, "fractional"),
            [("some", label(unit)), ("none", label(_printer(context, "zero_unit")))],
            bind="fractional_unit",
        ),
        done(context, "sink"),
    )


def _write(context, unit, value):
    """The statement writing the nonzero i64 `value()` (a thunk) of the unit `unit`, recording it in `wrote`."""
    write = _print(
        context,
        "friendly_write_unit",
        context.parameter("printer"),
        context.use("wrote"),
        context.enum(UNIT, unit),
        value(),
    )
    return context.if_(
        context.not_equal(value(), context.constant_i64(0)),
        context.sequence(write, context.set(context.use("wrote"), _true(context))),
    )


def _write_fraction(context, unit, integer, fraction):
    """The statement writing the fraction (`integer()` an i64, `fraction()` an i32) of the fractional unit `unit`
    when it must be written, recording it in `wrote`."""
    write = _print(
        context,
        "friendly_write_fractional",
        context.parameter("printer"),
        context.use("wrote"),
        context.enum(FRACTIONAL_UNIT, unit),
        context.use("integer_part"),
        context.use("fraction_part"),
    )
    must = context.call(
        "friendly_fraction_must_write",
        context.parameter("printer"),
        context.use("integer_part"),
        context.use("fraction_part"),
    )
    return context.sequence(
        context.let("integer_part", integer()),
        context.let("fraction_part", fraction()),
        context.if_(must, context.sequence(write, context.set(context.use("wrote"), _true(context)))),
    )


def _zero_and_suffix(context, signum):
    """The statements ending a designator form: zero when no unit was written, then the sign's suffix."""
    return [
        context.if_(
            context.not_(context.use("wrote")), _print(context, "friendly_write_zero", context.parameter("printer"))
        ),
        _sign(context, context.constant(False, "bool"), signum(), True),
    ]


def _from_duration(context, unit, secs, nanos):
    """jiff's `FractionalPrinter::from_duration` of the duration `secs()` (an i64 of whole seconds, not negative)
    and `nanos()` (an i64 below a second): its (integer, fraction) thunks in the fractional unit `unit`."""

    def constant(number):
        return context.constant_i64(number)

    per = {"hour": 3600, "minute": 60}
    if unit in per:
        return (
            lambda: context.divide(secs(), constant(per[unit])),
            lambda: context.wrap(
                context.divide(
                    context.add(
                        context.multiply(context.remainder(secs(), constant(per[unit])), constant(NANOS)), nanos()
                    ),
                    constant(per[unit]),
                ),
                "i32",
            ),
        )
    if unit == "second":
        return secs, lambda: context.wrap(nanos(), "i32")
    scale = {"millisecond": 1000, "microsecond": 10**6}[unit]
    return (
        lambda: context.add(
            context.multiply(secs(), constant(scale)), context.divide(nanos(), constant(NANOS // scale))
        ),
        lambda: context.wrap(
            context.multiply(context.remainder(nanos(), constant(NANOS // scale)), constant(scale)), "i32"
        ),
    )


# --- spans ---

# the span's time units below a day as (field, seconds per unit) for whole seconds and (field, nanoseconds per unit)
# for the rest
_SPAN_SECONDS = {"hours": 3600, "minutes": 60, "seconds": 1}
_SPAN_SUBSEC = {"milliseconds": 10**6, "microseconds": 1000, "nanoseconds": 1}


def _span_duration(context, fields):
    """Statements binding `seconds` and `nanoseconds` (i64s) to the duration of the span's units `fields` (magnitudes:
    jiff's `to_invariant_duration().unsigned_abs()` of a span of those units, all below a day)."""

    def field(number):
        return context.wrap(context.get(context.parameter("span"), number), "i64")

    def constant(number):
        return context.constant_i64(number)

    secs, nanos = constant(0), constant(0)
    for name in fields:
        if name in _SPAN_SECONDS:
            secs = context.add(secs, context.multiply(field(name), constant(_SPAN_SECONDS[name])))
        else:
            per = NANOS // _SPAN_SUBSEC[name]
            secs = context.add(secs, context.divide(field(name), constant(per)))
            nanos = context.add(
                nanos, context.multiply(context.remainder(field(name), constant(per)), constant(_SPAN_SUBSEC[name]))
            )
    return [
        context.let("nanoseconds", nanos),
        context.let("seconds", context.add(secs, context.divide(context.use("nanoseconds"), constant(NANOS)))),
        context.set(context.use("nanoseconds"), context.remainder(context.use("nanoseconds"), constant(NANOS))),
    ]


def _span_field(context, name):
    return lambda: context.wrap(context.get(context.parameter("span"), name), "i64")


def _span_sign(context):
    return context.get(context.parameter("span"), "sign")


CALENDAR = ["years", "months", "weeks", "days"]
SPAN_CALLS = [
    "friendly_direction_get_sign",
    "friendly_write_unit",
    "friendly_write_zero",
    "friendly_write_fractional",
    "friendly_fraction_must_write",
    "text_print",
    "sink_push",
    "sink_length",
]


@function(
    "friendly_print_span_designators",
    [("printer", PRINTER), ("span", SPAN), ("sink", SINK)],
    "i64",
    calls=SPAN_CALLS + ["unit_rank", "friendly_fractional_unit_to_unit"],
)
def friendly_print_span_designators(context):
    """jiff's `print_span_designators`: each nonzero unit with its designator; with a fractional unit, the units
    below it are its fraction (their duration), the units above it written as they are."""

    def arm(unit):
        lower = [name for name, _, _ in FIELDS if RANK[UNIT_OF[name]] <= RANK[unit]]
        integer, fraction = _from_duration(
            context, unit, lambda: context.use("seconds"), lambda: context.use("nanoseconds")
        )
        return context.sequence(*_span_duration(context, lower), _write_fraction(context, unit, integer, fraction))

    above = context.add(
        context.call("unit_rank", context.call("friendly_fractional_unit_to_unit", context.use("fractional_unit"))),
        context.constant_i8(1),
    )
    return context.sequence(
        context.let("wrote", context.constant(False, "bool")),
        _sign(context, context.constant(False, "bool"), _span_sign(context), False),
        # the rank of the smallest unit written as it is
        context.let(
            "split",
            context.match(
                _printer(context, "fractional"),
                [("some", above), ("none", context.constant_i8(0))],
                bind="fractional_unit",
            ),
        ),
        *[
            context.if_(
                context.greater_or_equal(context.constant_i8(RANK[UNIT_OF[name]]), context.use("split")),
                _write(context, UNIT_OF[name], _span_field(context, name)),
            )
            for name, _, _ in FIELDS
        ],
        context.match(
            _printer(context, "fractional"),
            [
                (
                    "some",
                    context.match(context.use("fractional_unit"), [(unit, arm(unit)) for unit in FRACTIONAL_UNITS]),
                ),
                ("none", context.sequence()),
            ],
            bind="fractional_unit",
        ),
        *_zero_and_suffix(context, lambda: _span_sign(context)),
        done(context, "sink"),
    )


@function(
    "friendly_print_span_hms",
    [("printer", PRINTER), ("span", SPAN), ("sink", SINK)],
    "i64",
    calls=SPAN_CALLS[:2] + ["friendly_finish_preceding", "text_print_int", "friendly_fraction_print"] + SPAN_CALLS[5:],
)
def friendly_print_span_hms(context):
    """jiff's `print_span_hms`: the calendar units with their designators (then a space, even without spacing),
    then `HH:MM:SS` (padded to two digits unless the padding is set), the seconds' fraction being the sub-second
    units'."""

    def has_calendar():
        return _any(
            context, [context.not_equal(_span_field(context, name)(), context.constant_i64(0)) for name in CALENDAR]
        )

    calendar = context.sequence(
        *[_write(context, UNIT_OF[name], _span_field(context, name)) for name in CALENDAR],
        _print(context, "friendly_finish_preceding", context.parameter("printer"), context.use("wrote")),
        context.match(
            _printer(context, "spacing"),
            [
                (spacing, push(context, "sink", " ") if spacing == "none" else context.sequence())
                for spacing in SPACINGS
            ],
        ),
    )
    return context.sequence(
        context.let("wrote", context.constant(False, "bool")),
        _sign(context, has_calendar(), _span_sign(context), False),
        context.if_(has_calendar(), calendar),
        context.let("padding", _pad(context, 2)),
        _print(context, "text_print_int", _span_field(context, "hours")(), context.use("padding")),
        push(context, "sink", ":"),
        _print(context, "text_print_int", _span_field(context, "minutes")(), context.use("padding")),
        push(context, "sink", ":"),
        *_span_duration(context, ["seconds", "milliseconds", "microseconds", "nanoseconds"]),
        _print(
            context,
            "friendly_fraction_print",
            context.use("padding"),
            _printer(context, "precision"),
            context.use("seconds"),
            context.wrap(context.use("nanoseconds"), "i32"),
        ),
        _sign(context, has_calendar(), _span_sign(context), True),
        done(context, "sink"),
    )


@function(
    "friendly_span_printer_span_to_string",
    [("printer", PRINTER), ("span", SPAN), ("sink", SINK)],
    "i64",
    calls=["friendly_print_span_hms", "friendly_print_span_designators"],
)
def friendly_span_printer_span_to_string(context):
    return _hms_or_designators(context, "span")


def _hms_or_designators(context, kind):
    """The printer's `HH:MM:SS` form (`hms`) or its designators of the parameter `kind` (`span`, `duration`)."""

    def arguments():
        return (context.parameter("printer"), context.parameter(kind), context.parameter("sink"))

    return context.if_(
        _printer(context, "hms"),
        context.return_(context.call("friendly_print_" + kind + "_hms", *arguments())),
        context.return_(context.call("friendly_print_" + kind + "_designators", *arguments())),
    )


# --- signed durations ---


def _magnitude(context):
    """Statements binding the duration's magnitude: `nanoseconds` (an i32, not negative), `hours`, `minutes`,
    `seconds` (i64s: its hours, the minutes and seconds left), from `negative_seconds` (the seconds negated, never
    positive)."""

    def secs():
        return context.get(context.parameter("duration"), "secs")

    use = context.use
    return [
        context.let("nanoseconds", context.get(context.parameter("duration"), "nanos")),
        context.if_(
            context.less(use("nanoseconds"), context.constant_i32(0)),
            context.set(use("nanoseconds"), context.negate(use("nanoseconds"))),
        ),
        context.let(
            "negative_seconds",
            context.if_(context.greater(secs(), context.constant_i64(0)), context.negate(secs()), secs()),
        ),
        context.let("hours", context.negate(context.divide(use("negative_seconds"), context.constant_i64(3600)))),
        context.let(
            "negative_seconds_within_hour", context.remainder(use("negative_seconds"), context.constant_i64(3600))
        ),
        context.let(
            "minutes", context.negate(context.divide(use("negative_seconds_within_hour"), context.constant_i64(60)))
        ),
        context.let(
            "seconds", context.negate(context.remainder(use("negative_seconds_within_hour"), context.constant_i64(60)))
        ),
        context.let("nanoseconds_i64", context.wrap(use("nanoseconds"), "i64")),
    ]


def _duration_arm(context, unit):
    """The statements of `print_duration_designators` for the fractional unit `unit` (None: no fraction)."""
    use = context.use

    def constant(number):
        return context.constant_i64(number)

    def local(name):
        return lambda: use(name)

    milliseconds, microseconds = (lambda: context.divide(use("nanoseconds_i64"), constant(10**6))), (
        lambda: context.divide(context.remainder(use("nanoseconds_i64"), constant(10**6)), constant(1000))
    )
    whole = [
        ("hour", local("hours")),
        ("minute", local("minutes")),
        ("second", local("seconds")),
        ("millisecond", milliseconds),
    ]
    if unit is None:
        units = whole + [
            ("microsecond", microseconds),
            ("nanosecond", lambda: context.remainder(use("nanoseconds_i64"), constant(1000))),
        ]
        return context.sequence(*[_write(context, unit, value) for unit, value in units])
    # the units above the fractional one, written as they are
    above = {"hour": 0, "minute": 1, "second": 2, "millisecond": 3, "microsecond": 4}[unit]
    fractions = {
        "hour": (
            local("hours"),
            lambda: context.add(
                context.multiply(
                    context.add(context.multiply(use("minutes"), constant(60)), use("seconds")), constant(NANOS)
                ),
                use("nanoseconds_i64"),
            ),
            3600,
        ),
        "minute": (
            local("minutes"),
            lambda: context.add(context.multiply(use("seconds"), constant(NANOS)), use("nanoseconds_i64")),
            60,
        ),
        "second": (local("seconds"), local("nanoseconds_i64"), 1),
        "millisecond": (
            milliseconds,
            lambda: context.multiply(context.remainder(use("nanoseconds_i64"), constant(10**6)), constant(1000)),
            1,
        ),
        "microsecond": (
            microseconds,
            lambda: context.multiply(context.remainder(use("nanoseconds_i64"), constant(1000)), constant(10**6)),
            1,
        ),
    }
    integer, nanos, per = fractions[unit]

    def fraction():
        return context.wrap(context.divide(nanos(), constant(per)), "i32")

    return context.sequence(
        *[_write(context, unit, value) for unit, value in whole[:above]],
        _write_fraction(context, unit, integer, fraction),
    )


@function(
    "friendly_print_duration_designators",
    [("printer", PRINTER), ("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=SPAN_CALLS + ["signed_duration_signum"],
)
def friendly_print_duration_designators(context):
    """jiff's `print_signed_duration_designators`: hours down to nanoseconds, each when nonzero; with a fractional
    unit, the rest below it as its fraction."""

    def signum():
        return context.call("signed_duration_signum", context.parameter("duration"))

    return context.sequence(
        *_magnitude(context),
        context.let("wrote", context.constant(False, "bool")),
        _sign(context, context.constant(False, "bool"), signum(), False),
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
        *_zero_and_suffix(context, signum),
        done(context, "sink"),
    )


@function(
    "friendly_print_duration_hms",
    [("printer", PRINTER), ("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "friendly_fraction_print", "text_print", "sink_push", "sink_length"],
)
def friendly_print_duration_hms(context):
    """jiff's `print_signed_duration_hms`: `-` before a negative duration (unless the direction is `suffix`, which
    writes ` ago` after it), `+` before any other with `force_sign`, then `HH:MM:SS` and the fraction."""
    use = context.use
    secs = context.get(context.parameter("duration"), "secs")
    negative = context.or_(
        context.less(secs, context.constant_i64(0)),
        context.less(context.get(context.parameter("duration"), "nanos"), context.constant_i32(0)),
    )

    def direction(arms):
        return context.match(
            _printer(context, "direction"), [(name, arms.get(name, context.sequence())) for name in DIRECTIONS]
        )

    minus = direction({name: push(context, "sink", "-") for name in DIRECTIONS if name != "suffix"})
    return context.sequence(
        context.let("negative", negative),
        *_magnitude(context),
        context.if_(use("negative"), minus, direction({"force_sign": push(context, "sink", "+")})),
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
        context.if_(use("negative"), direction({"suffix": _text(context, " ago")})),
        done(context, "sink"),
    )


@function(
    "friendly_span_printer_duration_to_string",
    [("printer", PRINTER), ("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["friendly_print_duration_hms", "friendly_print_duration_designators"],
)
def friendly_span_printer_duration_to_string(context):
    return _hms_or_designators(context, "duration")


# --- the alternate `Display` forms ---


@function(
    "span_display_alternate_to_string",
    [("span", SPAN), ("sink", SINK)],
    "i64",
    calls=["friendly_span_printer_new", "friendly_span_printer_span_to_string"],
)
def span_display_alternate_to_string(context):
    printer = context.call("friendly_span_printer_new")
    return context.return_(
        context.call(
            "friendly_span_printer_span_to_string", printer, context.parameter("span"), context.parameter("sink")
        )
    )


@function(
    "signed_duration_display_alternate_to_string",
    [("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["friendly_span_printer_new", "friendly_span_printer_duration_to_string"],
)
def signed_duration_display_alternate_to_string(context):
    printer = context.call("friendly_span_printer_new")
    return context.return_(
        context.call(
            "friendly_span_printer_duration_to_string",
            printer,
            context.parameter("duration"),
            context.parameter("sink"),
        )
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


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
ONES_NEGATIVE = span(**{name: -1 for name, _, _ in FIELDS})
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
SPAN_MIN = span(**{name: -value for name, value in _MAX.items()})
TIME_ONLY = span(hours=1, minutes=1, seconds=1, milliseconds=1, microseconds=1, nanoseconds=1)
SUBSEC = span(seconds=1, milliseconds=500)
SPANS = [
    span(),
    span(years=1),
    span(years=-1),
    ALL,
    ONES_NEGATIVE,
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
SIGNED_DURATION_ALL = signed_duration_argument(2 * 3600 + 3 * 60 + 4, 5_006_007)
DURATIONS = [
    signed_duration_argument(0),
    signed_duration_argument(1),
    signed_duration_argument(-1),
    signed_duration_argument(0, 1),
    signed_duration_argument(0, -1),
    signed_duration_argument(59, 999_999_999),
    signed_duration_argument(60),
    signed_duration_argument(3600),
    signed_duration_argument(3661, 1_001_001),
    signed_duration_argument(-3661, -1_001_001),
    SIGNED_DURATION_ALL,
    signed_duration_argument(86400 * 2 + 5),
    signed_duration_argument(1, 500_000_000),
    signed_duration_argument(0, 1500),
    signed_duration_argument(5400),
    signed_duration_argument(-90, -250_000_000),
    signed_duration_argument(I64_MAX, 999_999_999),
    signed_duration_argument(I64_MIN, -999_999_999),
    signed_duration_argument(I64_MIN),
    signed_duration_argument(I64_MAX),
]


def _print_cases(printer_argument, spans, durations):
    for span_argument in spans:
        case("friendly_span_printer_span_to_string", printer_argument, span_argument)
    for duration in durations:
        case("friendly_span_printer_duration_to_string", printer_argument, duration)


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
for _printer_argument in _BASES:
    for _designator in DESIGNATORS:
        case("friendly_span_printer_designator", _printer_argument, _designator)
    for _spacing_name in SPACINGS:
        case("friendly_span_printer_spacing", _printer_argument, _spacing_name)
    for _direction in DIRECTIONS:
        case("friendly_span_printer_direction", _printer_argument, _direction)
    for _fractional in [NONE] + [some(unit) for unit in FRACTIONAL_UNITS]:
        case("friendly_span_printer_fractional", _printer_argument, _fractional)
    for _yes in [True, False]:
        case("friendly_span_printer_comma_after_designator", _printer_argument, _yes)
        case("friendly_span_printer_hours_minutes_seconds", _printer_argument, _yes)
    for _digits in [0, 1, 20, 21, 255, 256, -1, -32768, 32767]:
        case("friendly_span_printer_padding", _printer_argument, _digits)
    for _precision in [NONE, some(0), some(9), some(10), some(255), some(256), some(-1)]:
        case("friendly_span_printer_precision", _printer_argument, _precision)
for _unit in UNITS:
    case("friendly_span_printer_zero_unit", DEFAULT, _unit)
for _unit in FRACTIONAL_UNITS:
    case("friendly_fractional_unit_to_unit", _unit)

# every designator, spacing and direction together
for _designator in DESIGNATORS:
    for _spacing_name in SPACINGS:
        for _direction in DIRECTIONS:
            _print_cases(
                printer(designator=_designator, spacing=_spacing_name, direction=_direction),
                [span(), ALL, ONES_NEGATIVE],
                [SIGNED_DURATION_ALL, signed_duration_argument(-1)],
            )
# every unit's label, singular and plural, on each designator
for _designator in DESIGNATORS:
    _print_cases(
        printer(designator=_designator),
        [TIME_ONLY, span(years=1, months=1, weeks=1, days=1), SUBSEC],
        [signed_duration_argument(3661, 1_001_001)],
    )
    _print_cases(
        printer(designator=_designator, spacing="none"),
        [span(years=2, months=2, weeks=2, days=2)],
        [signed_duration_argument(7322, 2_002_002)],
    )
# the fractional units and the precision
for _fractional in [NONE] + [some(unit) for unit in FRACTIONAL_UNITS]:
    for _precision in [NONE, some(0), some(2), some(9), some(255)]:
        _printer_argument = printer(
            fractional=_fractional, precision=_precision, designator="verbose" if _precision == some(0) else "compact"
        )
        _print_cases(
            _printer_argument,
            [span(), ALL, span(hours=1, minutes=30), SUBSEC, span(seconds=1)],
            [
                signed_duration_argument(0),
                SIGNED_DURATION_ALL,
                signed_duration_argument(5400),
                signed_duration_argument(1, 500_000_000),
                signed_duration_argument(-1),
            ],
        )
for _unit in FRACTIONAL_UNITS:
    _printer_argument = printer(fractional=some(_unit), designator="short")
    _print_cases(_printer_argument, SPANS, DURATIONS)
# the `HH:MM:SS` form
for _spacing_name in SPACINGS:
    for _direction in DIRECTIONS:
        _printer_argument = printer(hms=True, spacing=_spacing_name, direction=_direction)
        _print_cases(
            _printer_argument,
            [ALL, ONES_NEGATIVE, span(minutes=-90), span()],
            [signed_duration_argument(-3661, -1_001_001), signed_duration_argument(0), SIGNED_DURATION_ALL],
        )
for _padding, _precision in [
    (NONE, NONE),
    (some(0), NONE),
    (some(1), some(0)),
    (some(5), some(3)),
    (some(20), some(9)),
    (some(21), some(255)),
    (some(255), NONE),
    (NONE, some(1)),
]:
    _printer_argument = printer(
        hms=True, padding=_padding, precision=_precision, designator="verbose", comma_after_designator=True
    )
    _print_cases(
        _printer_argument,
        [ALL, span(hours=-123, seconds=-1, nanoseconds=-1), SPAN_MAX],
        [SIGNED_DURATION_ALL, signed_duration_argument(I64_MIN, -999_999_999), signed_duration_argument(0, 1)],
    )
_print_cases(printer(hms=True), SPANS, DURATIONS)
# padding, commas and the zero unit in the designator form
for _padding in [some(0), some(2), some(20), some(255)]:
    _print_cases(
        printer(padding=_padding), [ALL, span()], [SIGNED_DURATION_ALL, signed_duration_argument(I64_MIN, -999_999_999)]
    )
for _spacing_name in SPACINGS:
    _print_cases(
        printer(comma_after_designator=True, spacing=_spacing_name),
        [ALL, ONES_NEGATIVE, span(hours=3)],
        [SIGNED_DURATION_ALL],
    )
for _unit in UNITS:
    _print_cases(printer(zero_unit=_unit, designator="verbose"), [span()], [signed_duration_argument(0)])
    _print_cases(
        printer(zero_unit=_unit, fractional=some("millisecond"), padding=some(2)),
        [span()],
        [signed_duration_argument(0)],
    )
# every span and duration, the default printer and the verbose one
for _printer_argument in [DEFAULT, printer(designator="verbose", spacing="between_units_and_designators")]:
    _print_cases(_printer_argument, SPANS, DURATIONS)
for _span in SPANS:
    case("span_display_alternate_to_string", _span)
for _duration in DURATIONS:
    case("signed_duration_display_alternate_to_string", _duration)

# --- the oracle (oracle.py) ---

RUST_FRIENDLY = "jiff::fmt::friendly::"


def _camel(name):
    return "".join(part.capitalize() for part in name.split("_"))


def _rust_enum(rust_type, names):
    return {name: RUST_FRIENDLY + rust_type + "::" + _camel(name) for name in names}


RUST_DESIGNATORS = _rust_enum("Designator", DESIGNATORS)
RUST_SPACINGS = _rust_enum("Spacing", SPACINGS)
RUST_DIRECTIONS = _rust_enum("Direction", DIRECTIONS)
RUST_FRACTIONAL_UNITS = _rust_enum("FractionalUnit", FRACTIONAL_UNITS)


def _rust_fractional(unit):
    return "Some({})".format(RUST_FRACTIONAL_UNITS[unit["some"]]) if "some" in unit else "None"


def _rust_printer(printer_argument):
    out = RUST_FRIENDLY + "SpanPrinter::new()"
    out += ".designator({})".format(RUST_DESIGNATORS[printer_argument["designator"]])
    out += ".spacing({})".format(RUST_SPACINGS[printer_argument["spacing"]])
    out += ".direction({})".format(RUST_DIRECTIONS[printer_argument["direction"]])
    out += ".fractional({})".format(_rust_fractional(printer_argument["fractional"]))
    out += ".comma_after_designator({})".format("true" if printer_argument["comma_after_designator"] else "false")
    out += ".hours_minutes_seconds({})".format("true" if printer_argument["hms"] else "false")
    if "some" in printer_argument["padding"]:
        out += ".padding({}u8)".format(printer_argument["padding"]["some"])
    if "some" in printer_argument["precision"]:
        out += ".precision(Some({}u8))".format(printer_argument["precision"]["some"])
    return out + ".zero_unit(jiff::Unit::{})".format(RUST_UNITS[printer_argument["zero_unit"]])


ORACLE = {
    "friendly_span_printer_new": "FspOut(" + RUST_FRIENDLY + "SpanPrinter::new())",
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

ORACLE_ARGS = {PRINTER: ("FSP", _rust_printer), OPTION_FRACTIONAL_UNIT: ("OFU", _rust_fractional)}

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
