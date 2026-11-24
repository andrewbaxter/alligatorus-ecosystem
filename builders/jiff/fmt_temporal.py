"""The Temporal / RFC 9557 text format (jiff src/fmt/temporal: `DateTimePrinter`, `SpanPrinter`, `Pieces`) and the
`Display` forms printing through it.

Printing:

- `datetime_printer` is jiff's `DateTimePrinter` (lowercase, separator, precision). `datetime_printer_separator`
  fails with `datetime_printer_separator_not_ascii` where jiff panics (a separator that isn't ASCII; the port's
  parameter is an i32 byte, so a value outside a `u8` is no ASCII either). A precision is jiff's `Option<u8>`, an
  `option(i16)` here: `datetime_printer_precision` fails with the bound `fmt_precision` (0 to 255) outside a `u8`.
- `datetime_printer_<x>_to_string(printer, x)` is the printer's `<x>_to_string` (its `print_<x>` writes the same text
  to a writer: not repeated). `datetime_printer_time_zone_to_string` is `time_zone_to_string`, which fails for a
  time zone that has no IANA name and is no fixed offset and no POSIX zone (an unnamed TZif zone, the system's
  read without a name: `datetime_printer_time_zone_unnamed`).
- `<x>_to_string(x)` is each type's `Display` (`{}`): Date, Time, DateTime, Timestamp, Zoned, ISOWeekDate, Pieces,
  Span and SignedDuration, and `timestamp_display_with_offset_to_string` (`Timestamp::display_with_offset`). A
  precision given through Rust's formatter (`{:.3}`) is the printer's precision (jiff passes it on, a `u8`).
  Offset's `Display` is tz.py's `offset_print`. The alternate forms (`{:#}` of Span, SignedDuration) are the
  friendly format's.
- `span_printer` is jiff's temporal `SpanPrinter` (lowercase designators): `span_printer_span_to_string`,
  `span_printer_duration_to_string` (a signed duration's); unsigned_duration.py's
  `span_printer_unsigned_duration_to_string` prints an unsigned one.

`Pieces` (pieces.rs) is the struct `pieces`: a date, an optional time, an optional `pieces_offset` (`zulu` or
`numeric(pieces_numeric_offset{offset, is_negative})`, `-00:00` being a zero offset that is negative) and an optional
`time_zone_annotation{kind, critical}` (`kind`: `named(text)` or `offset(offset)`). Accessors named as a declared
type are `<type>_get_<field>` (`pieces_get_offset`, `time_zone_annotation_get_kind`). Parsing is
fmt_temporal_parse.py's (`datetime_parser_parse_pieces`, `pieces_parse`)."""

from .civil import DATE, DATETIME, ISO_WEEK_DATE, TIME, date, iso, jiff_date
from .duration import SIGNED_DURATION, signed_duration_argument
from .fmt_util import NONE, OPTION_PRECISION, some
from .offset import OFFSET
from .span import SPAN, span
from .spec import OFFSET_TOTAL_SECONDS_MAX, UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, enum, error, function
from .spec import option, struct
from .text import SINK, TEXT, byte, done, push
from .time import _jiff_time, datetime_value
from .time import time as civil_time
from .timestamp import TIMESTAMP, ts
from .tz import KINDS_CALLS, TIME_ZONE, TZ_REF, UNKNOWN, UTC, fixed, offset_of, posix, tzif
from .tzdb import BUNDLED, DATABASE
from .tzdb import NONE as DB_NONE
from .zoned import NEW_YORK, ZONED_REF, zoned

PRINTER = struct("datetime_printer", ("lowercase", "bool"), ("separator", "i8"), ("precision", OPTION_PRECISION))
SPAN_PRINTER = struct("span_printer", ("lowercase", "bool"))

NUMERIC_OFFSET = struct("pieces_numeric_offset", ("offset", OFFSET), ("is_negative", "bool"))
PIECES_OFFSET = enum("pieces_offset", "zulu", ("numeric", NUMERIC_OFFSET))
ANNOTATION_KIND = enum("time_zone_annotation_kind", ("named", TEXT), ("offset", OFFSET))
ANNOTATION = struct("time_zone_annotation", ("kind", ANNOTATION_KIND), ("critical", "bool"))
OPTION_TIME, OPTION_PIECES_OFFSET, OPTION_ANNOTATION = option(TIME), option(PIECES_OFFSET), option(ANNOTATION)
PIECES = struct(
    "pieces",
    ("date", DATE),
    ("time", OPTION_TIME),
    ("offset", OPTION_PIECES_OFFSET),
    ("time_zone_annotation", OPTION_ANNOTATION),
)
OPTION_OFFSET, OPTION_TIME_ZONE = option(OFFSET), option(TIME_ZONE)

# jiff's `separator` panics for a byte that isn't ASCII
error("datetime_printer_separator_not_ascii")
# a time zone without an IANA name that is no fixed offset and no POSIX zone (an unnamed TZif zone: tz.py) can't be
# printed (jiff's `PrintTimeZoneFailure`)
error("datetime_printer_time_zone_unnamed")


def _print(context, name, *args):
    """The statement calling the printer `name` with `args` and the sink `sink`."""
    return context.sequence(context.call(name, *args, context.parameter("sink")), context.sequence())


def _int(context, value, width):
    """The statement printing the int `value` zero-padded to `width` digits (`write_int_pad<width>`, `write_int`)."""
    return _print(context, "text_print_int", context.wrap(value, "i64"), context.constant_i8(width))


def _text(context, value):
    return _print(context, "text_print", context.text_constant(value))


def _lower(context, lowercase, character):
    """The statement printing the ASCII letter `character`, lowercased when `lowercase()` (a thunk) holds."""
    return push(context, "sink", context.if_(lowercase(), byte(context, character.lower()), byte(context, character)))


def _printer_lower(context):
    return context.get(context.parameter("printer"), "lowercase")


def _magnitude(context, value):
    """`value()` (a thunk, an int of at most 32 bits) as a non-negative i64."""
    return context.if_(
        context.less(context.wrap(value(), "i64"), context.constant_i64(0)),
        context.negate(context.wrap(value(), "i64")),
        context.wrap(value(), "i64"),
    )


def _year(context, year):
    """Statements printing a year as Temporal does: `-00` before a negative one, its magnitude in four digits."""
    return [
        context.if_(context.less(year(), context.constant(0, "i16")), _text(context, "-00")),
        _int(context, _magnitude(context, year), 4),
    ]


# --- printers ---


@function("datetime_printer_new", [], PRINTER)
def datetime_printer_new(context):
    return context.return_(
        context.new(
            PRINTER,
            lowercase=context.constant(False, "bool"),
            separator=context.constant_i8(ord("T")),
            precision=context.none(OPTION_PRECISION),
        )
    )


def _printer(context, **set_):
    fields = {
        name: (lambda name=name: context.get(context.parameter("printer"), name))
        for name in ["lowercase", "separator", "precision"]
    }
    fields.update(set_)
    return context.new(PRINTER, **{name: field() for name, field in fields.items()})


@function("datetime_printer_lowercase", [("printer", PRINTER), ("yes", "bool")], PRINTER)
def datetime_printer_lowercase(context):
    return context.return_(_printer(context, lowercase=lambda: context.parameter("yes")))


@function("datetime_printer_separator", [("printer", PRINTER), ("ascii_char", "i32")], PRINTER, fallible=True)
def datetime_printer_separator(context):
    def ascii_char():
        return context.parameter("ascii_char")

    return context.sequence(
        context.if_(
            context.or_(
                context.less(ascii_char(), context.constant_i32(0)),
                context.greater(ascii_char(), context.constant_i32(127)),
            ),
            context.fail("datetime_printer_separator_not_ascii"),
        ),
        context.return_(_printer(context, separator=lambda: context.wrap(ascii_char(), "i8"))),
    )


@function("datetime_printer_precision", [("printer", PRINTER), ("precision", OPTION_PRECISION)], PRINTER, fallible=True)
def datetime_printer_precision(context):
    given = context.sequence(
        context.let("digits_i64", context.wrap(context.use("digits"), "i64")),
        context.check("digits_i64", "fmt_precision"),
    )
    return context.sequence(
        context.match(context.parameter("precision"), [("some", given), ("none", context.sequence())], bind="digits"),
        context.return_(_printer(context, precision=lambda: context.parameter("precision"))),
    )


@function(
    "date_to_string",
    [("date", DATE), ("sink", SINK)],
    "i64",
    calls=["text_print", "text_print_int", "sink_push", "sink_length"],
)
def date_to_string(context):
    """`Date`'s `Display` (the printer's `print_date`, which no option changes)."""
    return _dated(
        context,
        "date",
        lambda field: [
            _int(context, field("month")(), 2),
            push(context, "sink", "-"),
            _int(context, field("day")(), 2),
        ],
    )


def _dated(context, param, rest):
    """A printed date's body: the year of the parameter `param`, `-`, then the statements `rest(field)` print
    (`field(name)` a thunk of a field of the parameter)."""

    def field_of(field):
        return lambda: context.get(context.parameter(param), field)

    return context.sequence(
        *_year(context, field_of("year")), push(context, "sink", "-"), *rest(field_of), done(context, "sink")
    )


@function(
    "iso_week_date_to_string",
    [("iso_week_date", ISO_WEEK_DATE), ("sink", SINK)],
    "i64",
    calls=["text_print", "text_print_int", "weekday_to_monday_one", "sink_push", "sink_length"],
)
def iso_week_date_to_string(context):
    """`ISOWeekDate`'s `Display` (the default printer's `print_iso_week_date`)."""

    def weekday(field):
        return context.call("weekday_to_monday_one", field("weekday")())

    return _dated(
        context,
        "iso_week_date",
        lambda field: [
            push(context, "sink", "W"),
            _int(context, field("week")(), 2),
            push(context, "sink", "-"),
            _int(context, weekday(field), 1),
        ],
    )


@function(
    "datetime_printer_date_to_string",
    [("printer", PRINTER), ("date", DATE), ("sink", SINK)],
    "i64",
    calls=["date_to_string"],
)
def datetime_printer_date_to_string(context):
    return context.return_(context.call("date_to_string", context.parameter("date"), context.parameter("sink")))


@function(
    "datetime_printer_time_to_string",
    [("printer", PRINTER), ("time", TIME), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_length"],
)
def datetime_printer_time_to_string(context):
    def time_field(field):
        return context.get(context.parameter("time"), field)

    def precision():
        return context.get(context.parameter("printer"), "precision")

    fraction = context.match(
        precision(),
        [
            ("some", context.greater(context.use("digits"), context.constant(0, "i16"))),
            ("none", context.not_equal(time_field("subsec_nanosecond"), context.constant_i32(0))),
        ],
        bind="digits",
    )
    return context.sequence(
        _int(context, time_field("hour"), 2),
        push(context, "sink", ":"),
        _int(context, time_field("minute"), 2),
        push(context, "sink", ":"),
        _int(context, time_field("second"), 2),
        context.if_(
            fraction,
            context.sequence(
                push(context, "sink", "."),
                _print(context, "fraction_print", precision(), time_field("subsec_nanosecond")),
            ),
        ),
        done(context, "sink"),
    )


@function(
    "datetime_printer_datetime_to_string",
    [("printer", PRINTER), ("datetime", DATETIME), ("sink", SINK)],
    "i64",
    calls=["date_to_string", "datetime_printer_time_to_string", "sink_push", "sink_length"],
)
def datetime_printer_datetime_to_string(context):
    def separator():
        return context.use("separator")

    upper = context.and_(
        context.greater_or_equal(separator(), context.constant_i32(ord("A"))),
        context.less_or_equal(separator(), context.constant_i32(ord("Z"))),
    )
    return context.sequence(
        _print(context, "date_to_string", context.get(context.parameter("datetime"), "date")),
        context.let("separator", context.wrap(context.get(context.parameter("printer"), "separator"), "i32")),
        context.if_(
            context.and_(_printer_lower(context), upper),
            context.set(separator(), context.add(separator(), context.constant_i32(32))),
        ),
        push(context, "sink", separator()),
        _print(
            context,
            "datetime_printer_time_to_string",
            context.parameter("printer"),
            context.get(context.parameter("datetime"), "time"),
        ),
        done(context, "sink"),
    )


@function(
    "offset_print_rounded",
    [("offset", OFFSET), ("sink", SINK)],
    "i64",
    calls=["offset_round_to_nearest_minute", "text_print_int", "sink_push", "sink_length"],
)
def offset_print_rounded(context):
    """jiff's `print_offset_rounded`: `+hh:mm` (`-` for a negative offset), rounded to the nearest minute."""

    def hours_minutes(field):
        return context.get(context.use("hours_minutes"), field)

    return context.sequence(
        context.if_(
            context.less(context.get(context.parameter("offset"), "seconds"), context.constant_i32(0)),
            push(context, "sink", "-"),
            push(context, "sink", "+"),
        ),
        context.let("hours_minutes", context.call("offset_round_to_nearest_minute", context.parameter("offset"))),
        _int(context, hours_minutes("hours"), 2),
        push(context, "sink", ":"),
        _int(context, hours_minutes("minutes"), 2),
        done(context, "sink"),
    )


@function(
    "offset_print_full_precision",
    [("offset", OFFSET), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "sink_push", "sink_length"],
)
def offset_print_full_precision(context):
    """jiff's `print_offset_full_precision`: `+hh:mm`, then `:ss` when the seconds aren't zero."""

    def seconds():
        return context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")

    def magnitude(value):
        return context.if_(context.less(value(), context.constant_i64(0)), context.negate(value()), value())

    return context.sequence(
        context.if_(
            context.less(seconds(), context.constant_i64(0)), push(context, "sink", "-"), push(context, "sink", "+")
        ),
        _int(context, magnitude(lambda: context.divide(seconds(), context.constant_i64(3600))), 2),
        push(context, "sink", ":"),
        _int(
            context,
            magnitude(
                lambda: context.remainder(context.divide(seconds(), context.constant_i64(60)), context.constant_i64(60))
            ),
            2,
        ),
        context.let("seconds", magnitude(lambda: context.remainder(seconds(), context.constant_i64(60)))),
        context.if_(
            context.greater(context.use("seconds"), context.constant_i64(0)),
            context.sequence(push(context, "sink", ":"), _int(context, context.use("seconds"), 2)),
        ),
        done(context, "sink"),
    )


@function(
    "datetime_printer_timestamp_to_string",
    [("printer", PRINTER), ("timestamp", TIMESTAMP), ("sink", SINK)],
    "i64",
    calls=["offset_to_datetime", "datetime_printer_datetime_to_string", "sink_push", "sink_length"],
)
def datetime_printer_timestamp_to_string(context):
    utc = context.new(OFFSET, seconds=context.constant_i32(0))
    return context.sequence(
        context.let("datetime", context.call("offset_to_datetime", utc, context.parameter("timestamp"))),
        _print(context, "datetime_printer_datetime_to_string", context.parameter("printer"), context.use("datetime")),
        _lower(context, lambda: _printer_lower(context), "Z"),
        done(context, "sink"),
    )


@function(
    "datetime_printer_timestamp_with_offset_to_string",
    [("printer", PRINTER), ("timestamp", TIMESTAMP), ("offset", OFFSET), ("sink", SINK)],
    "i64",
    calls=["offset_to_datetime", "datetime_printer_datetime_to_string", "offset_print_rounded"],
)
def datetime_printer_timestamp_with_offset_to_string(context):
    return context.sequence(
        context.let(
            "datetime", context.call("offset_to_datetime", context.parameter("offset"), context.parameter("timestamp"))
        ),
        _print(context, "datetime_printer_datetime_to_string", context.parameter("printer"), context.use("datetime")),
        context.return_(context.call("offset_print_rounded", context.parameter("offset"), context.parameter("sink"))),
    )


@function(
    "datetime_printer_zoned_to_string",
    [("printer", PRINTER), ("zoned", ZONED_REF), ("sink", SINK)],
    "i64",
    calls=[
        "datetime_printer_datetime_to_string",
        "time_zone_is_unknown",
        "time_zone_iana_name",
        "text_print",
        "offset_print_rounded",
        "sink_push",
        "sink_length",
    ],
)
def datetime_printer_zoned_to_string(context):
    def zoned_field(field):
        return context.get(context.parameter("zoned"), field)

    annotated = context.sequence(
        _print(context, "offset_print_rounded", zoned_field("offset")),
        push(context, "sink", "["),
        context.match(
            context.call("time_zone_iana_name", zoned_field("time_zone")),
            [
                ("some", _print(context, "text_print", context.use("name"))),
                ("none", _print(context, "offset_print_rounded", zoned_field("offset"))),
            ],
            bind="name",
        ),
        push(context, "sink", "]"),
    )
    return context.sequence(
        _print(context, "datetime_printer_datetime_to_string", context.parameter("printer"), zoned_field("datetime")),
        context.if_(
            context.call("time_zone_is_unknown", zoned_field("time_zone")), _text(context, "Z[Etc/Unknown]"), annotated
        ),
        done(context, "sink"),
    )


@function(
    "datetime_printer_time_zone_to_string",
    [("printer", PRINTER), ("tz", TZ_REF), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["text_print", "offset_print_full_precision", "posix_tz_to_string", "sink_length", *KINDS_CALLS],
)
def datetime_printer_time_zone_to_string(context):
    """jiff's `print_time_zone`: the IANA name (`UTC`, a TZif zone's), `Etc/Unknown`, a fixed offset in full
    precision, or the POSIX time zone; an unnamed TZif zone fails."""
    return context.sequence(
        context.match(
            context.parameter("tz"),
            [
                ("utc", _text(context, "UTC")),
                ("unknown", _text(context, "Etc/Unknown")),
                ("fixed", _print(context, "offset_print_full_precision", context.use("zone"))),
                ("posix", _print(context, "posix_tz_to_string", context.call("posix_zone_view", context.use("zone")))),
                (
                    "tzif",
                    context.match(
                        context.get(context.call("tzif_zone_view", context.use("zone")), "name"),
                        [
                            ("some", _print(context, "text_print", context.use("name"))),
                            ("none", context.fail("datetime_printer_time_zone_unnamed")),
                        ],
                        bind="name",
                    ),
                ),
            ],
            bind="zone",
        ),
        done(context, "sink"),
    )


def _pieces_offset(context, pieces_offset):
    """The statement printing the pieces offset `pieces_offset` (jiff's `print_pieces_offset`)."""

    def numeric_field(*fields):
        return context.get(context.use("numeric"), *fields)

    numeric = context.if_(
        context.and_(
            context.equal(numeric_field("offset", "seconds"), context.constant_i32(0)), numeric_field("is_negative")
        ),
        _text(context, "-00:00"),
        _print(context, "offset_print_rounded", numeric_field("offset")),
    )
    return context.match(
        pieces_offset,
        [("zulu", _lower(context, lambda: _printer_lower(context), "Z")), ("numeric", numeric)],
        bind="numeric",
    )


@function(
    "datetime_printer_pieces_to_string",
    [("printer", PRINTER), ("pieces", PIECES), ("sink", SINK)],
    "i64",
    calls=[
        "datetime_printer_datetime_to_string",
        "date_to_string",
        "offset_print_rounded",
        "text_print",
        "sink_push",
        "sink_length",
    ],
)
def datetime_printer_pieces_to_string(context):
    def pieces_field(field):
        return context.get(context.parameter("pieces"), field)

    def midnight():
        return context.new(
            TIME,
            hour=context.constant_i8(0),
            minute=context.constant_i8(0),
            second=context.constant_i8(0),
            subsec_nanosecond=context.constant_i32(0),
        )

    def datetime(time):
        datetime_value = context.new(DATETIME, date=pieces_field("date"), time=time)
        return _print(context, "datetime_printer_datetime_to_string", context.parameter("printer"), datetime_value)

    with_time = context.sequence(
        datetime(context.use("time")),
        context.match(
            pieces_field("offset"),
            [("some", _pieces_offset(context, context.use("pieces_offset"))), ("none", context.sequence())],
            bind="pieces_offset",
        ),
    )
    without_time = context.match(
        pieces_field("offset"),
        [
            ("some", context.sequence(datetime(midnight()), _pieces_offset(context, context.use("pieces_offset")))),
            ("none", _print(context, "date_to_string", pieces_field("date"))),
        ],
        bind="pieces_offset",
    )
    kind = context.match(
        context.get(context.use("annotation"), "kind"),
        [
            ("named", _print(context, "text_print", context.use("annotation_value"))),
            ("offset", _print(context, "offset_print_rounded", context.use("annotation_value"))),
        ],
        bind="annotation_value",
    )
    annotation = context.sequence(
        push(context, "sink", "["),
        context.if_(context.get(context.use("annotation"), "critical"), push(context, "sink", "!")),
        kind,
        push(context, "sink", "]"),
    )
    return context.sequence(
        context.match(pieces_field("time"), [("some", with_time), ("none", without_time)], bind="time"),
        context.match(
            pieces_field("time_zone_annotation"),
            [("some", annotation), ("none", context.sequence())],
            bind="annotation",
        ),
        done(context, "sink"),
    )


# the Display forms over the default printer (`DateTimePrinter::new()`)


def _display(name, param, type_, printer_function, extra=()):
    parameters = [(param, type_)] + list(extra)

    @function(name, parameters + [("sink", SINK)], "i64", calls=["datetime_printer_new", printer_function])
    def gen(context):
        args = [context.parameter(name) for name, _ in parameters]
        return context.return_(
            context.call(printer_function, context.call("datetime_printer_new"), *args, context.parameter("sink"))
        )


_display("time_to_string", "time", TIME, "datetime_printer_time_to_string")
_display("datetime_to_string", "datetime", DATETIME, "datetime_printer_datetime_to_string")
_display("timestamp_to_string", "timestamp", TIMESTAMP, "datetime_printer_timestamp_to_string")
_display(
    "timestamp_display_with_offset_to_string",
    "timestamp",
    TIMESTAMP,
    "datetime_printer_timestamp_with_offset_to_string",
    [("offset", OFFSET)],
)
_display("zoned_to_string", "zoned", ZONED_REF, "datetime_printer_zoned_to_string")
_display("pieces_to_string", "pieces", PIECES, "datetime_printer_pieces_to_string")


# --- the span printer ---


@function("span_printer_new", [], SPAN_PRINTER)
def span_printer_new(context):
    return context.return_(context.new(SPAN_PRINTER, lowercase=context.constant(False, "bool")))


@function("span_printer_lowercase", [("printer", SPAN_PRINTER), ("yes", "bool")], SPAN_PRINTER)
def span_printer_lowercase(context):
    return context.return_(context.new(SPAN_PRINTER, lowercase=context.parameter("yes")))


CALENDAR = [("years", "Y"), ("months", "M"), ("weeks", "W"), ("days", "D")]
CLOCK = [("hours", "H"), ("minutes", "M")]
SUBSECOND = ["milliseconds", "microseconds", "nanoseconds"]
TIME_UNITS = ["hours", "minutes", "seconds"] + SUBSECOND


def _any(context, conditions):
    out = conditions[0]
    for condition in conditions[1:]:
        out = context.or_(out, condition)
    return out


@function(
    "span_printer_span_to_string",
    [("printer", SPAN_PRINTER), ("span", SPAN), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_length"],
)
def span_printer_span_to_string(context):
    """jiff's temporal `print_span`: each nonzero unit with its designator, `PT0S` for a zero span; with subsecond
    units the seconds are their sum (whole seconds, then the nanoseconds as a fraction)."""
    use = context.use

    def field(name):
        return context.wrap(context.get(context.parameter("span"), name), "i64")

    def nonzero(name):
        return context.not_equal(field(name), context.constant_i64(0))

    def lower():
        return _printer_lower(context)

    def unit(name, designator):
        return context.if_(
            nonzero(name), context.sequence(_int(context, field(name), 1), _lower(context, lower, designator))
        )

    total = context.add(
        context.add(
            context.add(field("seconds"), context.divide(field("milliseconds"), context.constant_i64(1000))),
            context.divide(field("microseconds"), context.constant_i64(10**6)),
        ),
        context.divide(field("nanoseconds"), context.constant_i64(10**9)),
    )
    sub = context.add(
        context.add(
            context.multiply(
                context.remainder(field("milliseconds"), context.constant_i64(1000)), context.constant_i64(10**6)
            ),
            context.multiply(
                context.remainder(field("microseconds"), context.constant_i64(10**6)), context.constant_i64(1000)
            ),
        ),
        context.remainder(field("nanoseconds"), context.constant_i64(10**9)),
    )
    subsecond = context.sequence(
        context.let("seconds", total),
        context.let("fraction_nanoseconds", sub),
        context.set(
            use("seconds"),
            context.add(use("seconds"), context.divide(use("fraction_nanoseconds"), context.constant_i64(10**9))),
        ),
        context.set(
            use("fraction_nanoseconds"), context.remainder(use("fraction_nanoseconds"), context.constant_i64(10**9))
        ),
        _int(context, use("seconds"), 1),
        context.if_(
            context.not_equal(use("fraction_nanoseconds"), context.constant_i64(0)),
            context.sequence(
                push(context, "sink", "."),
                _print(
                    context,
                    "fraction_print",
                    context.none(OPTION_PRECISION),
                    context.wrap(use("fraction_nanoseconds"), "i32"),
                ),
            ),
        ),
        _lower(context, lower, "S"),
    )
    no_time = context.sequence(
        context.if_(
            context.not_(_any(context, [nonzero(unit_name) for unit_name, _ in CALENDAR])),
            context.sequence(push(context, "sink", "T"), push(context, "sink", "0"), _lower(context, lower, "S")),
        ),
        done(context, "sink"),
    )
    return context.sequence(
        context.if_(
            context.less(context.get(context.parameter("span"), "sign"), context.constant_i8(0)),
            push(context, "sink", "-"),
        ),
        push(context, "sink", "P"),
        *[unit(unit_name, designator) for unit_name, designator in CALENDAR],
        context.if_(context.not_(_any(context, [nonzero(unit_name) for unit_name in TIME_UNITS])), no_time),
        push(context, "sink", "T"),
        *[unit(unit_name, designator) for unit_name, designator in CLOCK],
        context.if_(
            _any(context, [nonzero(unit_name) for unit_name in SUBSECOND]),
            subsecond,
            context.if_(
                nonzero("seconds"), context.sequence(_int(context, field("seconds"), 1), _lower(context, lower, "S"))
            ),
        ),
        done(context, "sink"),
    )


@function(
    "span_printer_duration_to_string",
    [("printer", SPAN_PRINTER), ("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_length"],
)
def span_printer_duration_to_string(context):
    """jiff's temporal `print_signed_duration`: `-` when negative, then `PT`, the hours and minutes (when the
    magnitude is a minute or more, each when nonzero) and the seconds. The magnitude is kept negated
    (`negated_seconds`, never positive), so `i64::MIN` seconds need no negation."""
    use = context.use

    def secs():
        return context.get(context.parameter("duration"), "secs")

    def lower():
        return _printer_lower(context)

    big = context.sequence(
        context.set(use("at_least_a_minute"), context.constant(True, "bool")),
        context.let("hours", context.negate(context.divide(use("negated_seconds"), context.constant_i64(3600)))),
        context.let("remainder_seconds", context.remainder(use("negated_seconds"), context.constant_i64(3600))),
        context.let("minutes", context.negate(context.divide(use("remainder_seconds"), context.constant_i64(60)))),
        context.set(use("negated_seconds"), context.remainder(use("remainder_seconds"), context.constant_i64(60))),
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
        _int(context, context.negate(use("negated_seconds")), 1),
        context.if_(
            context.not_equal(use("nanoseconds"), context.constant_i32(0)),
            context.sequence(
                push(context, "sink", "."),
                _print(context, "fraction_print", context.none(OPTION_PRECISION), use("nanoseconds")),
            ),
        ),
        _lower(context, lower, "S"),
    )
    return context.sequence(
        context.let("nanoseconds", context.get(context.parameter("duration"), "nanos")),
        context.if_(
            context.or_(
                context.less(secs(), context.constant_i64(0)), context.less(use("nanoseconds"), context.constant_i32(0))
            ),
            push(context, "sink", "-"),
        ),
        context.if_(
            context.less(use("nanoseconds"), context.constant_i32(0)),
            context.set(use("nanoseconds"), context.negate(use("nanoseconds"))),
        ),
        push(context, "sink", "P"),
        push(context, "sink", "T"),
        context.let(
            "negated_seconds",
            context.if_(context.greater(secs(), context.constant_i64(0)), context.negate(secs()), secs()),
        ),
        context.let("at_least_a_minute", context.constant(False, "bool")),
        context.if_(context.less_or_equal(use("negated_seconds"), context.constant_i64(-60)), big),
        context.if_(
            context.or_(
                context.not_(use("at_least_a_minute")),
                context.or_(
                    context.not_equal(use("negated_seconds"), context.constant_i64(0)),
                    context.not_equal(use("nanoseconds"), context.constant_i32(0)),
                ),
            ),
            seconds,
        ),
        done(context, "sink"),
    )


@function(
    "span_to_string", [("span", SPAN), ("sink", SINK)], "i64", calls=["span_printer_new", "span_printer_span_to_string"]
)
def span_to_string(context):
    return context.return_(
        context.call(
            "span_printer_span_to_string",
            context.call("span_printer_new"),
            context.parameter("span"),
            context.parameter("sink"),
        )
    )


@function(
    "signed_duration_to_string",
    [("duration", SIGNED_DURATION), ("sink", SINK)],
    "i64",
    calls=["span_printer_new", "span_printer_duration_to_string"],
)
def signed_duration_to_string(context):
    return context.return_(
        context.call(
            "span_printer_duration_to_string",
            context.call("span_printer_new"),
            context.parameter("duration"),
            context.parameter("sink"),
        )
    )


# --- pieces ---


def _pieces(context, date_, time_=None, offset_=None, annotation=None):
    return context.new(
        PIECES,
        date=date_,
        time=context.none(OPTION_TIME) if time_ is None else time_,
        offset=context.none(OPTION_PIECES_OFFSET) if offset_ is None else offset_,
        time_zone_annotation=context.none(OPTION_ANNOTATION) if annotation is None else annotation,
    )


def _with(context, **set_):
    """The parameter `pieces` with the fields `set_` (thunks) replaced."""
    names = ["date", "time", "offset", "time_zone_annotation"]
    fields = {name: (lambda name=name: context.get(context.parameter("pieces"), name)) for name in names}
    fields.update(set_)
    return context.new(PIECES, **{name: field() for name, field in fields.items()})


def _numeric(context, offset):
    """The `pieces_offset` of the offset `offset()` (`PiecesOffset::from(Offset)`)."""
    negative = context.less(context.get(offset(), "seconds"), context.constant_i32(0))
    return context.enum(PIECES_OFFSET, "numeric", context.new(NUMERIC_OFFSET, offset=offset(), is_negative=negative))


def _annotation(context, kind):
    return context.new(ANNOTATION, kind=kind, critical=context.constant(False, "bool"))


@function("pieces_from_date", [("date", DATE)], PIECES)
def pieces_from_date(context):
    return context.return_(_pieces(context, context.parameter("date")))


@function("pieces_from_datetime", [("datetime", DATETIME)], PIECES)
def pieces_from_datetime(context):
    def datetime_field(field):
        return context.get(context.parameter("datetime"), field)

    return context.return_(
        _pieces(context, datetime_field("date"), time_=context.some(OPTION_TIME, datetime_field("time")))
    )


@function("pieces_from_timestamp", [("timestamp", TIMESTAMP)], PIECES, calls=["offset_to_datetime"])
def pieces_from_timestamp(context):
    return _pieces_at(
        context, context.new(OFFSET, seconds=context.constant_i32(0)), context.enum(PIECES_OFFSET, "zulu")
    )


def _pieces_at(context, offset, pieces_offset):
    """The pieces of the parameter `timestamp`'s datetime at `offset`, with the pieces offset `pieces_offset`."""

    def datetime_field(field):
        return context.get(context.use("datetime"), field)

    option_offset = context.some(OPTION_PIECES_OFFSET, pieces_offset)
    return context.sequence(
        context.let("datetime", context.call("offset_to_datetime", offset, context.parameter("timestamp"))),
        context.return_(
            _pieces(
                context,
                datetime_field("date"),
                time_=context.some(OPTION_TIME, datetime_field("time")),
                offset_=option_offset,
            )
        ),
    )


@function(
    "pieces_from_timestamp_offset", [("timestamp", TIMESTAMP), ("offset", OFFSET)], PIECES, calls=["offset_to_datetime"]
)
def pieces_from_timestamp_offset(context):
    """`Pieces::from((Timestamp, Offset))`."""
    return _pieces_at(context, context.parameter("offset"), _numeric(context, lambda: context.parameter("offset")))


@function("pieces_from_zoned", [("zoned", ZONED_REF)], PIECES, calls=["time_zone_iana_name"])
def pieces_from_zoned(context):
    """`Pieces::from(&Zoned)`: the datetime, the offset, and the zone's IANA name, else its offset, annotated."""

    def zoned_field(*fields):
        return context.get(context.parameter("zoned"), *fields)

    kind = context.match(
        context.call("time_zone_iana_name", zoned_field("time_zone")),
        [
            ("some", context.enum(ANNOTATION_KIND, "named", context.use("name"))),
            ("none", context.enum(ANNOTATION_KIND, "offset", zoned_field("offset"))),
        ],
        bind="name",
    )
    return context.return_(
        _pieces(
            context,
            zoned_field("datetime", "date"),
            time_=context.some(OPTION_TIME, zoned_field("datetime", "time")),
            offset_=context.some(OPTION_PIECES_OFFSET, _numeric(context, lambda: zoned_field("offset"))),
            annotation=context.some(OPTION_ANNOTATION, _annotation(context, kind)),
        )
    )


def _getter(name, return_type, param, type_, field):
    @function(name, [(param, type_)], return_type)
    def gen(context):
        return context.return_(context.get(context.parameter(param), field))


_getter("pieces_date", DATE, "pieces", PIECES, "date")
_getter("pieces_time", OPTION_TIME, "pieces", PIECES, "time")
_getter("pieces_get_offset", OPTION_PIECES_OFFSET, "pieces", PIECES, "offset")
_getter("pieces_time_zone_annotation", OPTION_ANNOTATION, "pieces", PIECES, "time_zone_annotation")
_getter("pieces_numeric_offset_offset", OFFSET, "offset", NUMERIC_OFFSET, "offset")
_getter("pieces_numeric_offset_is_negative", "bool", "offset", NUMERIC_OFFSET, "is_negative")
_getter("time_zone_annotation_get_kind", ANNOTATION_KIND, "annotation", ANNOTATION, "kind")
_getter("time_zone_annotation_is_critical", "bool", "annotation", ANNOTATION, "critical")


@function("pieces_offset_to_numeric_offset", [("offset", PIECES_OFFSET)], OFFSET)
def pieces_offset_to_numeric_offset(context):
    """`PiecesOffset::to_numeric_offset`: UTC for Zulu (and `-00:00` is zero)."""
    return context.return_(
        context.match(
            context.parameter("offset"),
            [
                ("zulu", context.new(OFFSET, seconds=context.constant_i32(0))),
                ("numeric", context.get(context.use("numeric"), "offset")),
            ],
            bind="numeric",
        )
    )


@function("pieces_to_numeric_offset", [("pieces", PIECES)], OPTION_OFFSET, calls=["pieces_offset_to_numeric_offset"])
def pieces_to_numeric_offset(context):
    return context.return_(
        context.match(
            context.get(context.parameter("pieces"), "offset"),
            [
                (
                    "some",
                    context.some(
                        OPTION_OFFSET, context.call("pieces_offset_to_numeric_offset", context.use("pieces_offset"))
                    ),
                ),
                ("none", context.none(OPTION_OFFSET)),
            ],
            bind="pieces_offset",
        )
    )


@function("pieces_with_date", [("pieces", PIECES), ("date", DATE)], PIECES)
def pieces_with_date(context):
    return context.return_(_with(context, date=lambda: context.parameter("date")))


@function("pieces_with_time", [("pieces", PIECES), ("time", TIME)], PIECES)
def pieces_with_time(context):
    return context.return_(_with(context, time=lambda: context.some(OPTION_TIME, context.parameter("time"))))


@function("pieces_with_offset", [("pieces", PIECES), ("offset", PIECES_OFFSET)], PIECES)
def pieces_with_offset(context):
    """`with_offset` of a `PiecesOffset` (an `Offset` or a `PiecesNumericOffset` converts with
    `pieces_offset_from_offset`, `pieces_offset_from_numeric`)."""
    return context.return_(
        _with(context, offset=lambda: context.some(OPTION_PIECES_OFFSET, context.parameter("offset")))
    )


@function("pieces_with_time_zone_annotation", [("pieces", PIECES), ("annotation", ANNOTATION)], PIECES)
def pieces_with_time_zone_annotation(context):
    return context.return_(
        _with(context, time_zone_annotation=lambda: context.some(OPTION_ANNOTATION, context.parameter("annotation")))
    )


@function("pieces_with_time_zone_name", [("pieces", PIECES), ("name", TEXT)], PIECES)
def pieces_with_time_zone_name(context):
    def named():
        return context.some(
            OPTION_ANNOTATION, _annotation(context, context.enum(ANNOTATION_KIND, "named", context.parameter("name")))
        )

    return context.return_(_with(context, time_zone_annotation=named))


@function("pieces_with_time_zone_offset", [("pieces", PIECES), ("offset", OFFSET)], PIECES)
def pieces_with_time_zone_offset(context):
    def kind():
        return context.enum(ANNOTATION_KIND, "offset", context.parameter("offset"))

    return context.return_(
        _with(context, time_zone_annotation=lambda: context.some(OPTION_ANNOTATION, _annotation(context, kind())))
    )


@function("pieces_offset_from_offset", [("offset", OFFSET)], PIECES_OFFSET)
def pieces_offset_from_offset(context):
    return context.return_(_numeric(context, lambda: context.parameter("offset")))


@function("pieces_offset_from_numeric", [("offset", NUMERIC_OFFSET)], PIECES_OFFSET)
def pieces_offset_from_numeric(context):
    return context.return_(context.enum(PIECES_OFFSET, "numeric", context.parameter("offset")))


@function("pieces_numeric_offset_from_offset", [("offset", OFFSET)], NUMERIC_OFFSET)
def pieces_numeric_offset_from_offset(context):
    negative = context.less(context.get(context.parameter("offset"), "seconds"), context.constant_i32(0))
    return context.return_(context.new(NUMERIC_OFFSET, offset=context.parameter("offset"), is_negative=negative))


@function("pieces_numeric_offset_with_negative_zero", [("offset", NUMERIC_OFFSET)], NUMERIC_OFFSET)
def pieces_numeric_offset_with_negative_zero(context):
    return context.return_(
        context.new(
            NUMERIC_OFFSET,
            offset=context.get(context.parameter("offset"), "offset"),
            is_negative=context.constant(True, "bool"),
        )
    )


@function("time_zone_annotation_kind_from_name", [("name", TEXT)], ANNOTATION_KIND)
def time_zone_annotation_kind_from_name(context):
    return context.return_(context.enum(ANNOTATION_KIND, "named", context.parameter("name")))


@function("time_zone_annotation_kind_from_offset", [("offset", OFFSET)], ANNOTATION_KIND)
def time_zone_annotation_kind_from_offset(context):
    return context.return_(context.enum(ANNOTATION_KIND, "offset", context.parameter("offset")))


@function("time_zone_annotation_from_name", [("name", TEXT)], ANNOTATION)
def time_zone_annotation_from_name(context):
    return context.return_(_annotation(context, context.enum(ANNOTATION_KIND, "named", context.parameter("name"))))


@function("time_zone_annotation_from_offset", [("offset", OFFSET)], ANNOTATION)
def time_zone_annotation_from_offset(context):
    return context.return_(_annotation(context, context.enum(ANNOTATION_KIND, "offset", context.parameter("offset"))))


@function(
    "time_zone_annotation_to_time_zone_with",
    [("annotation", ANNOTATION), ("db", DATABASE)],
    TIME_ZONE,
    fallible=True,
    calls=["time_zone_database_get", "time_zone_fixed"],
)
def time_zone_annotation_to_time_zone_with(context):
    """A named annotation's zone in the database (its error as it is), an offset's fixed zone (the critical flag
    plays no part, as in jiff)."""
    return context.match(
        context.get(context.parameter("annotation"), "kind"),
        [
            (
                "named",
                context.return_(
                    context.call("time_zone_database_get", context.parameter("db"), context.use("annotation_value"))
                ),
            ),
            ("offset", context.return_(context.call("time_zone_fixed", context.use("annotation_value")))),
        ],
        bind="annotation_value",
    )


@function(
    "time_zone_annotation_to_time_zone",
    [("annotation", ANNOTATION)],
    TIME_ZONE,
    fallible=True,
    calls=["tz_db", "time_zone_annotation_to_time_zone_with"],
)
def time_zone_annotation_to_time_zone(context):
    return context.return_(
        context.call("time_zone_annotation_to_time_zone_with", context.parameter("annotation"), context.call("tz_db"))
    )


@function(
    "pieces_to_time_zone_with",
    [("pieces", PIECES), ("db", DATABASE)],
    OPTION_TIME_ZONE,
    fallible=True,
    calls=["time_zone_annotation_to_time_zone_with"],
)
def pieces_to_time_zone_with(context):
    found = context.return_(
        context.some(
            OPTION_TIME_ZONE,
            context.call("time_zone_annotation_to_time_zone_with", context.use("annotation"), context.parameter("db")),
        )
    )
    return context.match(
        context.get(context.parameter("pieces"), "time_zone_annotation"),
        [("some", found), ("none", context.return_(context.none(OPTION_TIME_ZONE)))],
        bind="annotation",
    )


@function(
    "pieces_to_time_zone",
    [("pieces", PIECES)],
    OPTION_TIME_ZONE,
    fallible=True,
    calls=["tz_db", "pieces_to_time_zone_with"],
)
def pieces_to_time_zone(context):
    return context.return_(context.call("pieces_to_time_zone_with", context.parameter("pieces"), context.call("tz_db")))


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


OFFSET_SECONDS_MAX = OFFSET_TOTAL_SECONDS_MAX


def printer(lowercase=False, separator=ord("T"), precision=NONE):
    return {"lowercase": lowercase, "separator": separator, "precision": precision}


DEFAULT = printer()
PRINTERS = [
    DEFAULT,
    printer(lowercase=True),
    printer(separator=ord(" ")),
    printer(lowercase=True, separator=ord("X")),
    printer(separator=ord("t")),
    printer(precision=some(0)),
    printer(precision=some(3)),
    printer(lowercase=True, precision=some(9)),
    printer(precision=some(255)),
]
FEW = [DEFAULT, printer(lowercase=True, separator=ord("~"), precision=some(2))]

for _printer_case in [DEFAULT, printer(lowercase=True, separator=0, precision=some(7))]:
    case("datetime_printer_lowercase", _printer_case, True)
    case("datetime_printer_lowercase", _printer_case, False)
    for _separator in [0, ord("T"), ord(" "), ord("t"), 127, 128, 200, 255, -1, 256]:
        case("datetime_printer_separator", _printer_case, _separator)
    for _precision in [NONE, some(0), some(9), some(10), some(255), some(256), some(-1), some(-32768)]:
        case("datetime_printer_precision", _printer_case, _precision)
case("datetime_printer_new")

DATES = [date(2024, 3, 9), date(-9999, 1, 1), date(-1, 12, 31), date(0, 1, 1), date(9999, 12, 31), date(5, 6, 7)]
TIMES = [
    civil_time(0, 0, 0, 0),
    civil_time(23, 59, 59, 999_999_999),
    civil_time(1, 2, 3, 100),
    civil_time(12, 0, 0, 500_000_000),
    civil_time(0, 0, 0, 1),
    civil_time(9, 8, 7, 123_456_000),
]
for _date in DATES:
    case("date_to_string", _date)
    case("datetime_printer_date_to_string", FEW[1], _date)
for _time in TIMES:
    case("time_to_string", _time)
    for _printer_case in PRINTERS:
        case("datetime_printer_time_to_string", _printer_case, _time)
_DATETIMES = [datetime_value(_date, _time) for _date, _time in zip(DATES, TIMES)]
for _datetime in _DATETIMES:
    case("datetime_to_string", _datetime)
    for _printer_case in PRINTERS:
        case("datetime_printer_datetime_to_string", _printer_case, _datetime)
for _iso_week_date in [iso(2024, 1, "monday"), iso(-9999, 1, "monday"), iso(-1, 52, "sunday"), iso(9999, 52, "friday")]:
    case("iso_week_date_to_string", _iso_week_date)
    case("iso_week_date_to_string", dict(_iso_week_date, week=_iso_week_date["week"] % 9 + 1, weekday="wednesday"))

TS_MIN, TS_MAX = ts(UNIX_EPOCH_SECONDS_MIN), ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999)
STAMPS = [TS_MIN, TS_MAX, ts(0), ts(0, -1), ts(1_700_000_000, 123_000_000), ts(-86_400 * 365 * 30, -5)]
OFFSETS = [
    0,
    19800,
    -18000,
    30,
    29,
    -29,
    -30,
    19830,
    -OFFSET_SECONDS_MAX,
    OFFSET_SECONDS_MAX,
    45 * 60 + 59 * 60 + 30,
    -1,
    3599 + 60,
]
for _timestamp in STAMPS:
    case("timestamp_to_string", _timestamp)
    for _printer_case in PRINTERS:
        case("datetime_printer_timestamp_to_string", _printer_case, _timestamp)
for _timestamp in STAMPS[2:]:
    for _offset in OFFSETS:
        case("timestamp_display_with_offset_to_string", _timestamp, offset_of(_offset))
for _timestamp, _offset in [(TS_MIN, OFFSET_SECONDS_MAX), (TS_MAX, -OFFSET_SECONDS_MAX), (STAMPS[4], 19830)]:
    case("timestamp_display_with_offset_to_string", _timestamp, offset_of(_offset))
    for _printer_case in PRINTERS:
        case("datetime_printer_timestamp_with_offset_to_string", _printer_case, _timestamp, offset_of(_offset))

for _offset in OFFSETS:
    case("offset_print_rounded", offset_of(_offset))
    # a time zone's fixed offset is never zero (`time_zone_fixed`): the oracle prints one through it
    if _offset != 0:
        case("offset_print_full_precision", offset_of(_offset))

ZONES = [
    UTC,
    UNKNOWN,
    fixed(19800),
    fixed(-OFFSET_SECONDS_MAX),
    fixed(OFFSET_SECONDS_MAX),
    fixed(45),
    fixed(-61),
    posix("EST5EDT,M3.2.0,M11.1.0"),
    posix("<+0330>-3:30"),
    posix("AEST-10AEDT,M10.1.0,M4.1.0/3"),
    posix("<-03>3<-02>,M3.5.0/-2,M10.5.0/-1"),
    NEW_YORK,
    tzif("fat_lord_howe", "Australia/Lord_Howe"),
    tzif("fat_new_york", ""),
    tzif("fat_new_york", "Not/A_Real+Name"),
    # unnamed (tz.py): no time zone text, the offset as the annotation
    tzif("fat_new_york", None),
]
for _time_zone in ZONES:
    case("datetime_printer_time_zone_to_string", DEFAULT, _time_zone)
    for _timestamp in [ts(0), ts(1_700_000_000, 5)]:
        case("zoned_to_string", zoned(_timestamp, _time_zone))
for _time_zone in [UTC, UNKNOWN, fixed(-61), NEW_YORK]:
    # the range limits (Python's zoneinfo can't place them in a TZif zone)
    for _timestamp in [TS_MIN, TS_MAX] if _time_zone != NEW_YORK else []:
        case("zoned_to_string", zoned(_timestamp, _time_zone))
    for _printer_case in PRINTERS:
        case("datetime_printer_zoned_to_string", _printer_case, zoned(ts(1_700_000_000, 120_000_000), _time_zone))


def pieces(date, time=None, offset=None, annotation=None):
    def optional(value):
        return NONE if value is None else some(value)

    return {
        "date": date,
        "time": optional(time),
        "offset": optional(offset),
        "time_zone_annotation": optional(annotation),
    }


def numeric(seconds, negative=None):
    return {"numeric": {"offset": offset_of(seconds), "is_negative": seconds < 0 if negative is None else negative}}


def named(name, critical=False):
    return {"kind": {"named": name}, "critical": critical}


def offset_annotation(seconds, critical=False):
    return {"kind": {"offset": offset_of(seconds)}, "critical": critical}


ZULU = "zulu"
_DATE, _TIME = date(2024, 6, 15), civil_time(7, 0, 0, 0)
PIECES_CASES = [
    pieces(_DATE),
    pieces(date(-5, 1, 2)),
    pieces(_DATE, _TIME),
    pieces(_DATE, civil_time(7, 0, 0, 1500)),
    pieces(_DATE, _TIME, ZULU),
    pieces(_DATE, None, ZULU),
    pieces(_DATE, None, numeric(-18000)),
    pieces(_DATE, _TIME, numeric(0)),
    pieces(_DATE, _TIME, numeric(0, True)),
    pieces(_DATE, _TIME, numeric(3600, True)),
    pieces(_DATE, _TIME, numeric(19830)),
    pieces(_DATE, _TIME, numeric(-OFFSET_SECONDS_MAX)),
    pieces(_DATE, None, None, named("America/New_York")),
    pieces(_DATE, _TIME, numeric(-14400), named("America/New_York")),
    pieces(_DATE, _TIME, numeric(-14400), named("America/New_York", True)),
    pieces(_DATE, _TIME, ZULU, offset_annotation(19800)),
    pieces(_DATE, _TIME, ZULU, offset_annotation(19800, True)),
    pieces(_DATE, _TIME, None, offset_annotation(-29)),
    pieces(_DATE, _TIME, None, offset_annotation(OFFSET_SECONDS_MAX)),
    pieces(_DATE, None, None, named("")),
    pieces(_DATE, None, numeric(0, True), named("日本/東京")),
]
for _pieces_case in PIECES_CASES:
    case("pieces_to_string", _pieces_case)
    for _printer_case in [printer(lowercase=True, separator=ord(" ")), printer(precision=some(4))]:
        case("datetime_printer_pieces_to_string", _printer_case, _pieces_case)
    for _getter_name in ["pieces_date", "pieces_time", "pieces_get_offset", "pieces_time_zone_annotation"]:
        case(_getter_name, _pieces_case)
    case("pieces_to_numeric_offset", _pieces_case)
for _date in DATES[:3]:
    case("pieces_from_date", _date)
for _datetime in _DATETIMES[:3]:
    case("pieces_from_datetime", _datetime)
for _timestamp in STAMPS:
    case("pieces_from_timestamp", _timestamp)
    case("pieces_from_timestamp_offset", _timestamp, offset_of(-18030))
for _timestamp, _offset in [(ts(0), 0), (ts(0), 1), (ts(0, -1), OFFSET_SECONDS_MAX), (ts(1_700_000_000), -1)]:
    case("pieces_from_timestamp_offset", _timestamp, offset_of(_offset))
for _time_zone in [UTC, UNKNOWN, fixed(19800), fixed(-61), posix("EST5EDT,M3.2.0,M11.1.0"), NEW_YORK]:
    case("pieces_from_zoned", zoned(ts(1_700_000_000, 7), _time_zone))
for _pieces_case in PIECES_CASES[:3] + PIECES_CASES[12:14]:
    case("pieces_with_date", _pieces_case, date(-9999, 1, 1))
    case("pieces_with_time", _pieces_case, civil_time(23, 59, 59, 999_999_999))
    for _pieces_offset_case in [ZULU, numeric(0, True), numeric(-61)]:
        case("pieces_with_offset", _pieces_case, _pieces_offset_case)
    case("pieces_with_time_zone_annotation", _pieces_case, offset_annotation(3600, True))
    case("pieces_with_time_zone_name", _pieces_case, "Europe/London")
    case("pieces_with_time_zone_offset", _pieces_case, offset_of(-34200))
for _pieces_offset_case in [ZULU, numeric(0), numeric(0, True), numeric(-61), numeric(OFFSET_SECONDS_MAX)]:
    case("pieces_offset_to_numeric_offset", _pieces_offset_case)
for _seconds in [0, -1, 19800, -OFFSET_SECONDS_MAX]:
    case("pieces_offset_from_offset", offset_of(_seconds))
    case("pieces_numeric_offset_from_offset", offset_of(_seconds))
    for _negative in [True, False] if _seconds >= 0 else [True]:
        _numeric_offset = numeric(_seconds, _negative)["numeric"]
        case("pieces_offset_from_numeric", _numeric_offset)
        case("pieces_numeric_offset_offset", _numeric_offset)
        case("pieces_numeric_offset_is_negative", _numeric_offset)
        case("pieces_numeric_offset_with_negative_zero", _numeric_offset)
_ANNOTATIONS = [named("America/New_York"), named("UTC", True), offset_annotation(-18000), offset_annotation(60, True)]
for _annotation_case in _ANNOTATIONS:
    case("time_zone_annotation_get_kind", _annotation_case)
    case("time_zone_annotation_is_critical", _annotation_case)
for _name in ["America/New_York", "", "x/y"]:
    case("time_zone_annotation_kind_from_name", _name)
    case("time_zone_annotation_from_name", _name)
for _seconds in [0, -18000, OFFSET_SECONDS_MAX]:
    case("time_zone_annotation_kind_from_offset", offset_of(_seconds))
    case("time_zone_annotation_from_offset", offset_of(_seconds))
# the names are among tzdb.py's lookups (its oracle's fat data)
_LOOKUP = ["America/New_York", "us/pacific", "UTC", "Etc/Unknown", "Mars/Olympus_Mons", ""]
for _name in _LOOKUP:
    case("time_zone_annotation_to_time_zone", named(_name))
    # a critical one is parsed in the oracle (`fmt_critical`): an empty name is no annotation there
    case("time_zone_annotation_to_time_zone_with", named(_name, _name != ""), BUNDLED)
    case("time_zone_annotation_to_time_zone_with", named(_name), DB_NONE)
    case("pieces_to_time_zone", pieces(_DATE, None, None, named(_name)))
    case("pieces_to_time_zone_with", pieces(_DATE, _TIME, ZULU, named(_name)), DB_NONE)
for _seconds in [0, 19800, -OFFSET_SECONDS_MAX]:
    case("time_zone_annotation_to_time_zone", offset_annotation(_seconds))
    case("time_zone_annotation_to_time_zone_with", offset_annotation(_seconds), DB_NONE)
    case("pieces_to_time_zone_with", pieces(_DATE, None, None, offset_annotation(_seconds)), BUNDLED)
for _pieces_case in PIECES_CASES[:3]:
    case("pieces_to_time_zone", _pieces_case)
    case("pieces_to_time_zone_with", _pieces_case, DB_NONE)

case("span_printer_new")
for _span_printer in [{"lowercase": False}, {"lowercase": True}]:
    case("span_printer_lowercase", _span_printer, True)
    case("span_printer_lowercase", _span_printer, False)
SPANS = [
    span(),
    span(years=1),
    span(years=-19998, months=-2, weeks=-3, days=-4),
    span(days=1, hours=2),
    span(hours=5),
    span(minutes=-90),
    span(seconds=59),
    span(seconds=0, milliseconds=1),
    span(milliseconds=1500, microseconds=2_000_001, nanoseconds=999),
    span(seconds=-1, nanoseconds=-500_000_000),
    span(nanoseconds=9_223_372_036_854_775_807),
    span(seconds=631_107_417_600, milliseconds=631_107_417_600_000, microseconds=631_107_417_600_000_000),
    span(years=1, months=2, weeks=3, days=4, hours=5, minutes=6, seconds=7, milliseconds=8, microseconds=9),
    span(years=2, seconds=3),
    span(weeks=1, nanoseconds=1_000_000_000),
    span(microseconds=-1000),
]
for _span in SPANS:
    case("span_to_string", _span)
    case("span_printer_span_to_string", {"lowercase": True}, _span)
DURATIONS = [
    signed_duration_argument(0),
    signed_duration_argument(1),
    signed_duration_argument(59, 999_999_999),
    signed_duration_argument(60),
    signed_duration_argument(61, 5),
    signed_duration_argument(3600),
    signed_duration_argument(3660),
    signed_duration_argument(-3601, -100_000_000),
    signed_duration_argument(0, -1),
    signed_duration_argument(0, 1_000),
    signed_duration_argument(-9_223_372_036_854_775_807 - 1, -999_999_999),
    signed_duration_argument(9_223_372_036_854_775_807, 999_999_999),
    signed_duration_argument(-9_223_372_036_854_775_807 - 1),
    signed_duration_argument(86_400 * 400, 120),
]
for _signed_duration in DURATIONS:
    case("signed_duration_to_string", _signed_duration)
    case("span_printer_duration_to_string", {"lowercase": True}, _signed_duration)

# --- the oracle (oracle.py) ---

RUST_TEMPORAL = "jiff::fmt::temporal::"


def _rust_printer(printer):
    out = RUST_TEMPORAL + "DateTimePrinter::new()"
    if printer["lowercase"]:
        out += ".lowercase(true)"
    if printer["separator"] != ord("T"):
        out += ".separator({}u8)".format(printer["separator"])
    if "some" in printer["precision"]:
        out += ".precision(Some({}u8))".format(printer["precision"]["some"])
    return out


def _rust_span_printer(printer):
    return RUST_TEMPORAL + "SpanPrinter::new()" + (".lowercase(true)" if printer["lowercase"] else "")


def _rust_offset(offset):
    return "jiff::tz::Offset::from_seconds({}).unwrap()".format(offset["seconds"])


def _rust_numeric(numeric):
    return "fmt_pno({}, {})".format(numeric["offset"]["seconds"], "true" if numeric["is_negative"] else "false")


def _rust_pieces_offset(pieces_offset):
    if pieces_offset == ZULU:
        return RUST_TEMPORAL + "PiecesOffset::Zulu"
    return RUST_TEMPORAL + "PiecesOffset::from({})".format(_rust_numeric(pieces_offset["numeric"]))


def _annotation_text(annotation):
    """The annotation as RFC 9557 writes it (a critical one is parsed from it: jiff makes one no other way)."""
    kind = annotation["kind"]
    if "named" in kind:
        return "[!" + kind["named"] + "]"
    seconds = kind["offset"]["seconds"]
    assert seconds % 60 == 0, annotation
    return "[!{}{:02}:{:02}]".format("-" if seconds < 0 else "+", abs(seconds) // 3600, abs(seconds) // 60 % 60)


def _rust_annotation(annotation):
    from .oracle import rust_string

    if annotation["critical"]:
        return "fmt_critical({})".format(rust_string(_annotation_text(annotation)))
    kind = annotation["kind"]
    if "named" in kind:
        return RUST_TEMPORAL + "TimeZoneAnnotation::from({})".format(rust_string(kind["named"]))
    return RUST_TEMPORAL + "TimeZoneAnnotation::from({})".format(_rust_offset(kind["offset"]))


def _rust_kind(kind):
    from .oracle import rust_string

    if "named" in kind:
        return RUST_TEMPORAL + "TimeZoneAnnotationKind::from({})".format(rust_string(kind["named"]))
    return RUST_TEMPORAL + "TimeZoneAnnotationKind::from({})".format(_rust_offset(kind["offset"]))


def _rust_pieces(pieces):
    out = RUST_TEMPORAL + "Pieces::from({})".format(jiff_date(pieces["date"]))
    if "some" in pieces["time"]:
        out += ".with_time({})".format(_jiff_time(pieces["time"]["some"]))
    if "some" in pieces["offset"]:
        out += ".with_offset({})".format(_rust_pieces_offset(pieces["offset"]["some"]))
    if "some" in pieces["time_zone_annotation"]:
        out += ".with_time_zone_annotation({})".format(_rust_annotation(pieces["time_zone_annotation"]["some"]))
    return out


ORACLE = {
    "datetime_printer_new": "PrOut(" + RUST_TEMPORAL + "DateTimePrinter::new())",
    "datetime_printer_lowercase": "PrOut({PR0}.lowercase({a1}))",
    "datetime_printer_separator": "fmt_separator({PR0}, {a1})",
    "datetime_printer_precision": "fmt_precision({PR0}, {OP1})",
    "date_to_string": "{D0}.to_string()",
    "iso_week_date_to_string": "{I0}.to_string()",
    "datetime_printer_date_to_string": "{PR0}.date_to_string(&{D1})",
    "datetime_printer_time_to_string": "{PR0}.time_to_string(&{T1})",
    "datetime_printer_datetime_to_string": "{PR0}.datetime_to_string(&{DT1})",
    "offset_print_rounded": "fmt_offset_rounded({O0})",
    "offset_print_full_precision": "fmt_offset_full({O0})",
    "datetime_printer_timestamp_to_string": "{PR0}.timestamp_to_string(&{T1})",
    "datetime_printer_timestamp_with_offset_to_string": "{PR0}.timestamp_with_offset_to_string(&{T1}, {O2})",
    "datetime_printer_zoned_to_string": "{PR0}.zoned_to_string(&{ZD1})",
    "datetime_printer_time_zone_to_string": "{PR0}.time_zone_to_string(&{TZ1})",
    "datetime_printer_pieces_to_string": "{PR0}.pieces_to_string(&{PC1})",
    "time_to_string": "{T0}.to_string()",
    "datetime_to_string": "{DT0}.to_string()",
    "timestamp_to_string": "{T0}.to_string()",
    "timestamp_display_with_offset_to_string": "{T0}.display_with_offset({O1}).to_string()",
    "zoned_to_string": "{ZD0}.to_string()",
    "pieces_to_string": "{PC0}.to_string()",
    "span_printer_new": "SppOut(" + RUST_TEMPORAL + "SpanPrinter::new())",
    "span_printer_lowercase": "SppOut({SPP0}.lowercase({a1}))",
    "span_printer_span_to_string": "{SPP0}.span_to_string(&{SP1})",
    "span_printer_duration_to_string": "{SPP0}.duration_to_string(&{S1})",
    "span_to_string": "{SP0}.to_string()",
    "signed_duration_to_string": "{S0}.to_string()",
    "pieces_from_date": RUST_TEMPORAL + "Pieces::from({D0})",
    "pieces_from_datetime": RUST_TEMPORAL + "Pieces::from({DT0})",
    "pieces_from_timestamp": RUST_TEMPORAL + "Pieces::from({T0})",
    "pieces_from_timestamp_offset": RUST_TEMPORAL + "Pieces::from(({T0}, {O1}))",
    "pieces_from_zoned": RUST_TEMPORAL + "Pieces::from(&{ZD0})",
    "pieces_date": "{PC0}.date()",
    "pieces_time": "{PC0}.time()",
    "pieces_get_offset": "{PC0}.offset()",
    "pieces_time_zone_annotation": "{PC0}.time_zone_annotation().cloned()",
    "pieces_to_numeric_offset": "{PC0}.to_numeric_offset()",
    "pieces_with_date": "{PC0}.with_date({D1})",
    "pieces_with_time": "{PC0}.with_time({T1})",
    "pieces_with_offset": "{PC0}.with_offset({PO1})",
    "pieces_with_time_zone_annotation": "{PC0}.with_time_zone_annotation({TA1})",
    "pieces_with_time_zone_name": "{PC0}.with_time_zone_name({a1})",
    "pieces_with_time_zone_offset": "{PC0}.with_time_zone_offset({O1})",
    "pieces_offset_to_numeric_offset": "{PO0}.to_numeric_offset()",
    "pieces_offset_from_offset": RUST_TEMPORAL + "PiecesOffset::from({O0})",
    "pieces_offset_from_numeric": RUST_TEMPORAL + "PiecesOffset::from({PN0})",
    "pieces_numeric_offset_from_offset": RUST_TEMPORAL + "PiecesNumericOffset::from({O0})",
    "pieces_numeric_offset_offset": "{PN0}.offset()",
    "pieces_numeric_offset_is_negative": "{PN0}.is_negative()",
    "pieces_numeric_offset_with_negative_zero": "{PN0}.with_negative_zero()",
    "time_zone_annotation_get_kind": "{TA0}.kind().clone()",
    "time_zone_annotation_is_critical": "{TA0}.is_critical()",
    "time_zone_annotation_kind_from_name": RUST_TEMPORAL + "TimeZoneAnnotationKind::from({a0})",
    "time_zone_annotation_kind_from_offset": RUST_TEMPORAL + "TimeZoneAnnotationKind::from({O0})",
    "time_zone_annotation_from_name": RUST_TEMPORAL + "TimeZoneAnnotation::from({a0})",
    "time_zone_annotation_from_offset": RUST_TEMPORAL + "TimeZoneAnnotation::from({O0})",
    "time_zone_annotation_to_time_zone": "{TA0}.to_time_zone().map(fmt_tz)",
    "time_zone_annotation_to_time_zone_with": "{TA0}.to_time_zone_with(&{DB1}).map(fmt_tz)",
    "pieces_to_time_zone": "{PC0}.to_time_zone().map(|t| t.map(fmt_tz))",
    "pieces_to_time_zone_with": "{PC0}.to_time_zone_with(&{DB1}).map(|t| t.map(fmt_tz))",
}

ORACLE_ARGS = {
    PRINTER: ("PR", _rust_printer),
    SPAN_PRINTER: ("SPP", _rust_span_printer),
    PIECES: ("PC", _rust_pieces),
    PIECES_OFFSET: ("PO", _rust_pieces_offset),
    NUMERIC_OFFSET: ("PN", _rust_numeric),
    ANNOTATION: ("TA", _rust_annotation),
    ANNOTATION_KIND: ("TK", _rust_kind),
}

ORACLE_ENUM_ARGS = {}

SEPARATOR_NOT_ASCII = "jiff-port: RFC3339 separator must be ASCII"
# jiff's `PrintTimeZoneFailure`
TIME_ZONE_UNNAMED = (
    "time zones without IANA identifiers that aren't either fixed offsets or a POSIX time zone can't be serialized "
    "(this typically occurs when this is a system time zone derived from `/etc/localtime` on Unix systems that "
    "isn't symlinked to an entry in `/usr/share/zoneinfo`)"
)

# `PrOut`, `SppOut`: a printer as its JSON (jiff gives its options only through `Debug`); `fmt_separator`,
# `fmt_precision`: the setters over the port's wider parameters (a value outside a `u8` fails as the port's does,
# jiff's panic as the error `SEPARATOR_NOT_ASCII`); `fmt_offset_rounded`, `fmt_offset_full`: the offset printing of
# a timestamp's and a time zone's; `fmt_pno`: a numeric offset with its sign; `fmt_critical`: a critical
# annotation, parsed; `fmt_tz`: a found zone as its JSON (tzdb.py's fat data for a named one); the pieces types'
# JSON.
ORACLE_OUT = (
    """
fn fmt_debug_field<'a>(debug: &'a str, name: &str) -> &'a str {
    let start = debug.find(name).unwrap() + name.len() + 2;
    let rest = &debug[start..];
    &rest[..rest.find(|c: char| c == ',' || c == ' ').unwrap()]
}

struct PrOut(jiff::fmt::temporal::DateTimePrinter);

impl Out for PrOut {
    fn out(&self) -> String {
        let debug = format!("{:?}", self.0);
        let precision = fmt_debug_field(&debug, "precision");
        let precision = match precision.strip_prefix("Some(") {
            Some(p) => format!("{{\\"some\\":{}}}", p.strip_suffix(')').unwrap()),
            None => {
                assert_eq!(precision, "None");
                "{\\"none\\":null}".to_string()
            }
        };
        format!(
            "{{\\"lowercase\\":{},\\"separator\\":{},\\"precision\\":{}}}",
            fmt_debug_field(&debug, "lowercase"),
            fmt_debug_field(&debug, "separator"),
            precision
        )
    }
}

struct SppOut(jiff::fmt::temporal::SpanPrinter);

impl Out for SppOut {
    fn out(&self) -> String {
        let debug = format!("{:?}", self.0);
        let lowercase = debug.contains("115");
        assert!(lowercase || debug.contains("83"));
        format!("{{\\"lowercase\\":{}}}", lowercase)
    }
}

const SEPARATOR_NOT_ASCII: &str = \""""
    + SEPARATOR_NOT_ASCII
    + """\";

fn fmt_separator(p: jiff::fmt::temporal::DateTimePrinter, ch: i32) -> Result<PrOut, &'static str> {
    let ch = u8::try_from(ch).map_err(|_| SEPARATOR_NOT_ASCII)?;
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(move || PrOut(p.separator(ch))).map_err(|_| SEPARATOR_NOT_ASCII);
    let _ = std::panic::take_hook();
    r
}

fn fmt_precision(p: jiff::fmt::temporal::DateTimePrinter, precision: Option<i64>) -> Result<PrOut, String> {
    match precision {
        Some(v) if !(0..=255).contains(&v) => {
            Err("parameter 'precision' is not in the required range of 0..=255".to_string())
        }
        _ => Ok(PrOut(p.precision(precision.map(|v| v as u8)))),
    }
}

fn fmt_offset_rounded(offset: jiff::tz::Offset) -> String {
    let s = jiff::fmt::temporal::DateTimePrinter::new()
        .timestamp_with_offset_to_string(&jiff::Timestamp::UNIX_EPOCH, offset);
    s[19..].to_string()
}

fn fmt_offset_full(offset: jiff::tz::Offset) -> String {
    let tz = jiff::tz::TimeZone::fixed(offset);
    assert!(tz.iana_name().is_none());
    jiff::fmt::temporal::DateTimePrinter::new().time_zone_to_string(&tz).unwrap()
}

fn fmt_pno(seconds: i32, negative: bool) -> jiff::fmt::temporal::PiecesNumericOffset {
    let n = jiff::fmt::temporal::PiecesNumericOffset::from(jiff::tz::Offset::from_seconds(seconds).unwrap());
    if negative && !n.is_negative() {
        return n.with_negative_zero();
    }
    assert_eq!(n.is_negative(), negative);
    n
}

fn fmt_critical(text: &str) -> jiff::fmt::temporal::TimeZoneAnnotation<'static> {
    let input = format!("2000-01-01{}", text);
    let pieces = jiff::fmt::temporal::Pieces::parse(&input).unwrap();
    let ann = pieces.time_zone_annotation().unwrap().clone().into_owned();
    assert!(ann.is_critical());
    ann
}

fn fmt_tz(tz: jiff::tz::TimeZone) -> TzOut {
    match tz.iana_name() {
        Some(name) if tz != jiff::tz::TimeZone::UTC => tzdb_get(jiff::tz::db(), name).unwrap(),
        _ => TzOut(tz_simple(&tz)),
    }
}

impl Out for jiff::fmt::temporal::PiecesNumericOffset {
    fn out(&self) -> String {
        format!("{{\\"offset\\":{},\\"is_negative\\":{}}}", self.offset().out(), self.is_negative())
    }
}

impl Out for jiff::fmt::temporal::PiecesOffset {
    fn out(&self) -> String {
        match self {
            jiff::fmt::temporal::PiecesOffset::Zulu => "\\"zulu\\"".to_string(),
            jiff::fmt::temporal::PiecesOffset::Numeric(n) => format!("{{\\"numeric\\":{}}}", n.out()),
            _ => unreachable!(),
        }
    }
}

impl Out for jiff::fmt::temporal::TimeZoneAnnotationKind<'_> {
    fn out(&self) -> String {
        match self {
            jiff::fmt::temporal::TimeZoneAnnotationKind::Named(n) => {
                format!("{{\\"named\\":{}}}", text_json(n.as_str()))
            }
            jiff::fmt::temporal::TimeZoneAnnotationKind::Offset(o) => format!("{{\\"offset\\":{}}}", o.out()),
            _ => unreachable!(),
        }
    }
}

impl Out for jiff::fmt::temporal::TimeZoneAnnotation<'_> {
    fn out(&self) -> String {
        format!("{{\\"kind\\":{},\\"critical\\":{}}}", self.kind().out(), self.is_critical())
    }
}

impl Out for jiff::fmt::temporal::Pieces<'_> {
    fn out(&self) -> String {
        format!(
            "{{\\"date\\":{},\\"time\\":{},\\"offset\\":{},\\"time_zone_annotation\\":{}}}",
            self.date().out(),
            self.time().out(),
            self.offset().out(),
            self.time_zone_annotation().cloned().out()
        )
    }
}
"""
)


def oracle_error(text):
    """The `[variant, payload]` of a printer's error text, or None for another error's."""
    if text == SEPARATOR_NOT_ASCII:
        return ["datetime_printer_separator_not_ascii", None]
    if text == TIME_ZONE_UNNAMED:
        return ["datetime_printer_time_zone_unnamed", None]
    return None
