"""The RFC 2822 datetime format (jiff fmt/rfc2822.rs): `DateTimePrinter` and `DateTimeParser`, the module's
`to_string` and `parse`.

The printer's forms are fallible printers (spec.is_printer: their public form returns the printed string in the
result union `result_text`): `rfc2822_printer_print_zoned` (also `zoned_to_string` and the module's `to_string`,
`rfc2822_to_string`), `rfc2822_printer_print_timestamp` (`timestamp_to_string`) and
`rfc2822_printer_print_timestamp_rfc9110` (`timestamp_to_rfc9110_string`); a negative year is an error. The printer
has no configuration (jiff's `DateTimePrinter::new()` is the only one), so its forms take no printer value.

The parser is the struct `rfc2822_parser` (jiff's `DateTimeParser`, its `relaxed_weekday` option):
`rfc2822_parser_new`, `rfc2822_parser_relaxed_weekday`, `rfc2822_parser_parse_zoned` and
`rfc2822_parser_parse_timestamp`; `rfc2822_parse` is the module's `parse` (the default parser's `parse_zoned`). Its
steps are jiff's private methods over the input's bytes, each taking the position and giving the value parsed with
the position after it (`rfc2822_parsed_*`).

Errors: jiff's `fmt::rfc2822::Error`, a variant each (`rfc2822_<kind>`, payloads as jiff's fields). The contexts
`FailedZoned`/`FailedTimestamp` wrap every error of the parse but the unparsed input's: the function names them.
The int fields' contexts (`ParseDay`, `ParseHour`, ...) carry the inner error (fmt_util.py's `fmt_int_error`: an
invalid digit or a value out of the field's range; the fields are read with fmt_util.py's `fmt_digits`, jiff's
`parse::bi64` as every format reads them); `InvalidDate` wraps `Date::new`'s error, which is returned itself (it can
only be `date_invalid_day`), as is `Offset::to_timestamp`'s. Unparsed input after the datetime (and its comment) is the
error `fmt_into_full` (fmt_util.py; jiff's `fmt::Error::IntoFull`), its payload the count of unparsed bytes (jiff's
message also displays the parsed value, which the count recovers by parsing the prefix again).

`rfc2822_parse_year` (`ParseYear`) is on jiff's path but no input reaches it: a year is two to four bytes counted as
digits, always within the year's range. Not ported, as jiff can't produce them and the port has no check where they
sit: `WhitespaceAfterTimeForObsoleteOffset` (the offset always starts at a non-whitespace byte: the time is
followed by skipped whitespace), `CommentClosingParenWithoutOpen` (the comment ends at depth zero) and the int
errors `NoDigitsFound`/`TooBig` (every int field is one to four bytes)."""

from .civil import DATETIME, TIME, WEEKDAY, WEEKDAYS
from .fmt_util import INT_ERROR, byte_of, int_error_of
from .offset import OFFSET
from .spec import OFFSET_TOTAL_SECONDS_MAX, UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, error, function
from .spec import case_timestamp, case_utc
from .spec import option, struct
from .text import SINK, TEXT, byte, done, push
from .timestamp import TIMESTAMP
from .tz import UTC, fixed
from .zoned import EST, LORD_HOWE, NEW_YORK, ZONED, ZONED_REF, zoned

PARSER = struct("rfc2822_parser", ("relaxed_weekday", "bool"))
OPTION_WEEKDAY = option(WEEKDAY)
OPTION_OFFSET = option(OFFSET)

# a parser step's value and the position after it
PARSED_INT = struct("rfc2822_parsed_int", ("value", "i64"), ("position", "i64"))
PARSED_WEEKDAY = struct("rfc2822_parsed_weekday", ("weekday", OPTION_WEEKDAY), ("position", "i64"))
PARSED_DATETIME = struct("rfc2822_parsed_datetime", ("datetime", DATETIME), ("position", "i64"))
PARSED_OFFSET = struct("rfc2822_parsed_offset", ("offset", OFFSET), ("position", "i64"))
PARSED_DATETIME_OFFSET = struct(
    "rfc2822_parsed_datetime_offset", ("datetime", DATETIME), ("offset", OFFSET), ("position", "i64")
)

# --- errors (jiff's error/fmt/rfc2822.rs `Error`) ---

SHORT_WEEKDAY = struct("rfc2822_short_weekday", ("got_non_digit", "i32"), ("length", "i8"))
WEEKDAY_PAIR = struct("rfc2822_weekday_pair", ("parsed", WEEKDAY), ("from_date", WEEKDAY))

error("rfc2822_comment_opening_paren_without_close")
error("rfc2822_comment_too_many_nested_parens")
error("rfc2822_empty")
error("rfc2822_empty_after_whitespace")
error("rfc2822_end_of_input_comma")
error("rfc2822_end_of_input_day")
error("rfc2822_end_of_input_hour")
error("rfc2822_end_of_input_minute")
error("rfc2822_end_of_input_month")
error("rfc2822_end_of_input_offset")
error("rfc2822_end_of_input_second")
error("rfc2822_end_of_input_time_separator")
error("rfc2822_inconsistent_weekday", WEEKDAY_PAIR)
error("rfc2822_invalid_month")
error("rfc2822_invalid_obsolete_offset")
error("rfc2822_invalid_weekday", "i32")
error("rfc2822_negative_year")
error("rfc2822_parse_day", INT_ERROR)
error("rfc2822_parse_hour", INT_ERROR)
error("rfc2822_parse_minute", INT_ERROR)
error("rfc2822_parse_offset_hour", INT_ERROR)
error("rfc2822_parse_offset_minute", INT_ERROR)
error("rfc2822_parse_second", INT_ERROR)
error("rfc2822_parse_year", INT_ERROR)
error("rfc2822_too_short_month", "i8")
error("rfc2822_too_short_offset")
error("rfc2822_too_short_weekday", SHORT_WEEKDAY)
error("rfc2822_too_short_year", "i8")
error("rfc2822_unexpected_byte_comma", "i32")
error("rfc2822_unexpected_byte_time_separator", "i32")
error("rfc2822_whitespace_after_day")
error("rfc2822_whitespace_after_month")
error("rfc2822_whitespace_after_time")
error("rfc2822_whitespace_after_year")

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# the obsolete zone names jiff knows, and their offsets in hours
OBSOLETE = [
    ("ut", 0),
    ("gmt", 0),
    ("z", 0),
    ("est", -5),
    ("edt", -4),
    ("cst", -6),
    ("cdt", -5),
    ("mst", -7),
    ("mdt", -6),
    ("pst", -8),
    ("pdt", -7),
]
# u8's maximum: a comment's nesting depth beyond it is an error
DEPTH_MAX = 255

PARSE_CALLS = ["text_length", "text_byte", "rfc2822_skip_whitespace"]


def _no(context):
    return context.constant(False, "bool")


def _yes(context):
    return context.constant(True, "bool")


# --- the parser's state: the parameter `input` and the i64 locals `position` and `length` (the input's length) ---


def _start(context):
    """A step's first statements: `position` from its parameter, `length` the input's."""
    return [
        context.let("position", context.parameter("position")),
        context.let("length", context.call("text_length", context.parameter("input"))),
    ]


def _at(context, i):
    """The byte at the position `i` (an i64 expression within the input)."""
    return context.call("text_byte", context.parameter("input"), i)


def _bump(context, count=1):
    return context.set(context.use("position"), context.add(context.use("position"), context.constant_i64(count)))


def _left(context):
    """The count of input bytes from the position on."""
    return context.subtract(context.use("length"), context.use("position"))


def _in(context, value, low, high):
    """A bool: the byte `value()` lies within the ASCII characters `low..=high`."""
    return context.and_(
        context.greater_or_equal(value(), byte(context, low)), context.less_or_equal(value(), byte(context, high))
    )


def _is_digit(context, value):
    return _in(context, value, "0", "9")


def _is_whitespace(context, value):
    """`u8::is_ascii_whitespace`: space, tab, line feed, form feed, carriage return."""
    out = context.equal(value(), byte(context, " "))
    for character in "\t\n\x0c\r":
        out = context.or_(out, context.equal(value(), byte(context, character)))
    return out


def _lower(context, value):
    """`u8::to_ascii_lowercase` of the byte `value()` (an i32)."""
    return context.if_(_in(context, value, "A", "Z"), context.add(value(), context.constant_i32(32)), value())


def _letters_are(context, names, word):
    """A bool: the lowercased bytes, the locals `names` (one per letter), are the ASCII word `word`."""
    out = None
    for name, character in zip(names, word):
        equal = context.equal(context.use(name), byte(context, character))
        out = equal if out is None else context.and_(out, equal)
    return out


def _lowered(context, prefix, count):
    """Statements binding `<prefix>0..<prefix><count-1>` to the lowercased bytes from the position on (the input holds
    `count` bytes there); their names."""
    names = [prefix + str(i) for i in range(count)]
    statements = []
    for i, name in enumerate(names):
        statements.append(
            context.let(name + "_byte", _at(context, context.add(context.use("position"), context.constant_i64(i))))
        )
        statements.append(context.let(name, _lower(context, lambda name=name: context.use(name + "_byte"))))
    return statements, names


def _digits(context, out, start, count, fail):
    """Statements setting the i64 local `out` (bound already) to the decimal value of the `count` bytes (an i64
    expression thunk; all within the input) from the position `start()` (jiff's `util::parse::i64`, fmt_util.py's
    `fmt_digits`); a byte that isn't a digit leaves with `fail(payload)`, the `fmt_int_error`."""
    digits = context.fresh("digits")
    return [
        context.match(
            context.call("fmt_digits", context.parameter("input"), start(), count()),
            [
                ("value", context.set(context.use(out), context.use(digits))),
                ("invalid_digit", fail(context.enum(INT_ERROR, "invalid_digit", context.use(digits)))),
            ],
            bind=digits,
        )
    ]


def _field(context, out, start, count, high, variant, low=0):
    """Statements setting the i64 local `out` (bound already) to the int field of `count` bytes from `start()`, checked
    within `low..=high` (jiff's `parse::bi64`); an error leaves with the error `variant` holding the int error."""

    def fail(payload):
        return context.fail(variant, payload)

    out_of_range = context.or_(
        context.less(context.use(out), context.constant_i64(low)),
        context.greater(context.use(out), context.constant_i64(high)),
    )
    return _digits(
        context, out, start, lambda: context.constant_i64(count) if isinstance(count, int) else count(), fail
    ) + [context.if_(out_of_range, fail(context.enum(INT_ERROR, "range")))]


def _parsed_int(context, value, position):
    return context.new(PARSED_INT, value=value, position=position)


def _skip(context, position):
    """The position after the whitespace from `position` on (`skip_whitespace`)."""
    return context.call("rfc2822_skip_whitespace", context.parameter("input"), position)


def _whitespace_after(context, after, variant):
    """Statements moving the position past the whitespace after it, which must hold one byte at least (jiff's
    `parse_whitespace` in the context `variant`'s error, its `WhitespaceAfterTime` otherwise); `after` names the
    i64 local the position is before."""
    return [
        context.let(after, _skip(context, context.use("position"))),
        context.if_(context.equal(context.use(after), context.use("position")), context.fail(variant)),
        context.set(context.use("position"), context.use(after)),
    ]


# --- the parser's steps (jiff's private `DateTimeParser` methods) ---


@function("rfc2822_skip_whitespace", [("input", TEXT), ("position", "i64")], "i64", calls=["text_length", "text_byte"])
def rfc2822_skip_whitespace(context):
    """`skip_whitespace`: the position after the ASCII whitespace from `position` on (whether there was any is the
    position's change)."""
    return context.sequence(
        *_start(context),
        context.loop(
            "whitespace",
            context.if_(
                context.greater_or_equal(context.use("position"), context.use("length")), context.break_("whitespace")
            ),
            context.let("byte", _at(context, context.use("position"))),
            context.if_(
                context.not_(_is_whitespace(context, lambda: context.use("byte"))), context.break_("whitespace")
            ),
            _bump(context),
        ),
        context.return_(context.use("position")),
    )


@function(
    "rfc2822_parse_weekday", [("input", TEXT), ("position", "i64")], PARSED_WEEKDAY, fallible=True, calls=PARSE_CALLS
)
def rfc2822_parse_weekday(context):
    """`parse_weekday` (the input holds a byte at the position): none before a digit, else a weekday abbreviation
    (any case), whitespace, a comma and whitespace."""
    letters, names = _lowered(context, "letter_", 3)
    weekday = context.block(
        "weekday",
        *[
            context.if_(
                _letters_are(context, names, weekday_name[:3]),
                context.yield_("weekday", context.enum(WEEKDAY, weekday_name)),
            )
            for weekday_name in ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
        ],
        context.fail("rfc2822_invalid_weekday", context.use("first_byte")),
    )
    short = context.new(
        SHORT_WEEKDAY, got_non_digit=context.use("first_byte"), length=context.wrap(_left(context), "i8")
    )
    return context.sequence(
        *_start(context),
        context.let("first_byte", _at(context, context.use("position"))),
        context.if_(
            _is_digit(context, lambda: context.use("first_byte")),
            context.return_(
                context.new(PARSED_WEEKDAY, weekday=context.none(OPTION_WEEKDAY), position=context.use("position"))
            ),
        ),
        context.if_(
            context.less(_left(context), context.constant_i64(4)), context.fail("rfc2822_too_short_weekday", short)
        ),
        *letters,
        context.let("found_weekday", weekday),
        context.set(
            context.use("position"), _skip(context, context.add(context.use("position"), context.constant_i64(3)))
        ),
        context.if_(
            context.equal(context.use("position"), context.use("length")), context.fail("rfc2822_end_of_input_comma")
        ),
        context.let("comma", _at(context, context.use("position"))),
        context.if_(
            context.not_equal(context.use("comma"), byte(context, ",")),
            context.fail("rfc2822_unexpected_byte_comma", context.use("comma")),
        ),
        context.return_(
            context.new(
                PARSED_WEEKDAY,
                weekday=context.some(OPTION_WEEKDAY, context.use("found_weekday")),
                position=_skip(context, context.add(context.use("position"), context.constant_i64(1))),
            )
        ),
    )


@function(
    "rfc2822_parse_day",
    [("input", TEXT), ("position", "i64")],
    PARSED_INT,
    fallible=True,
    calls=PARSE_CALLS + ["fmt_digits"],
)
def rfc2822_parse_day(context):
    """`parse_day`: one digit, or two when the second byte is one, within 1 to 31, then whitespace."""
    second_is_digit = context.if_(
        context.greater_or_equal(_left(context), context.constant_i64(2)),
        _is_digit(context, lambda: _at(context, context.add(context.use("position"), context.constant_i64(1)))),
        _no(context),
    )
    return context.sequence(
        *_start(context),
        context.if_(
            context.equal(context.use("position"), context.use("length")), context.fail("rfc2822_end_of_input_day")
        ),
        context.let("digits", context.constant_i64(1)),
        context.if_(second_is_digit, context.set(context.use("digits"), context.constant_i64(2))),
        context.let("day", context.constant_i64(0)),
        *_field(
            context,
            "day",
            lambda: context.use("position"),
            lambda: context.use("digits"),
            31,
            "rfc2822_parse_day",
            low=1,
        ),
        context.set(context.use("position"), context.add(context.use("position"), context.use("digits"))),
        *_whitespace_after(context, "after", "rfc2822_whitespace_after_day"),
        context.return_(_parsed_int(context, context.use("day"), context.use("position"))),
    )


@function("rfc2822_parse_month", [("input", TEXT), ("position", "i64")], PARSED_INT, fallible=True, calls=PARSE_CALLS)
def rfc2822_parse_month(context):
    """`parse_month`: a month abbreviation (any case), then whitespace."""
    letters, names = _lowered(context, "letter_", 3)
    month = context.block(
        "month",
        *[
            context.if_(_letters_are(context, names, month_name), context.yield_("month", context.constant_i64(i + 1)))
            for i, month_name in enumerate(MONTHS)
        ],
        context.fail("rfc2822_invalid_month"),
    )
    return context.sequence(
        *_start(context),
        context.if_(
            context.equal(context.use("position"), context.use("length")), context.fail("rfc2822_end_of_input_month")
        ),
        context.if_(
            context.less(_left(context), context.constant_i64(3)),
            context.fail("rfc2822_too_short_month", context.wrap(_left(context), "i8")),
        ),
        *letters,
        context.let("month", month),
        _bump(context, 3),
        *_whitespace_after(context, "after", "rfc2822_whitespace_after_month"),
        context.return_(_parsed_int(context, context.use("month"), context.use("position"))),
    )


@function(
    "rfc2822_parse_year",
    [("input", TEXT), ("position", "i64")],
    PARSED_INT,
    fallible=True,
    calls=PARSE_CALLS + ["fmt_digits"],
)
def rfc2822_parse_year(context):
    """`parse_year`: two to four digits (two below 50 are 20xx, two or three otherwise 19xx), then whitespace."""
    at_digit = context.if_(
        context.less(context.add(context.use("position"), context.use("digits")), context.use("length")),
        _is_digit(context, lambda: _at(context, context.add(context.use("position"), context.use("digits")))),
        _no(context),
    )
    two, three = context.equal(context.use("digits"), context.constant_i64(2)), context.equal(
        context.use("digits"), context.constant_i64(3)
    )
    return context.sequence(
        *_start(context),
        context.let("digits", context.constant_i64(0)),
        context.loop(
            "count",
            context.if_(context.greater(context.use("digits"), context.constant_i64(3)), context.break_("count")),
            context.if_(context.not_(at_digit), context.break_("count")),
            context.set(context.use("digits"), context.add(context.use("digits"), context.constant_i64(1))),
        ),
        context.if_(
            context.less_or_equal(context.use("digits"), context.constant_i64(1)),
            context.fail("rfc2822_too_short_year", context.wrap(context.use("digits"), "i8")),
        ),
        context.let("year", context.constant_i64(0)),
        # every byte is a digit and the year's range holds every two to four digits: jiff's `ParseYear` can't occur
        *_digits(
            context,
            "year",
            lambda: context.use("position"),
            lambda: context.use("digits"),
            lambda builder: context.fail("rfc2822_parse_year", builder),
        ),
        context.if_(
            context.and_(two, context.less_or_equal(context.use("year"), context.constant_i64(49))),
            context.set(context.use("year"), context.add(context.use("year"), context.constant_i64(2000))),
            context.if_(
                context.or_(context.equal(context.use("digits"), context.constant_i64(2)), three),
                context.set(context.use("year"), context.add(context.use("year"), context.constant_i64(1900))),
            ),
        ),
        context.set(context.use("position"), context.add(context.use("position"), context.use("digits"))),
        *_whitespace_after(context, "after", "rfc2822_whitespace_after_year"),
        context.return_(_parsed_int(context, context.use("year"), context.use("position"))),
    )


def _two_digits(name, hi, end_variant, parse_variant):
    """`parse_hour`, `parse_minute`, `parse_second`: two digits within `0..=hi`."""

    @function(
        name,
        [("input", TEXT), ("position", "i64")],
        PARSED_INT,
        fallible=True,
        calls=["text_length", "fmt_digits"],
    )
    def gen(context):
        return context.sequence(
            *_start(context),
            context.if_(context.less(_left(context), context.constant_i64(2)), context.fail(end_variant)),
            context.let("value", context.constant_i64(0)),
            *_field(context, "value", lambda: context.use("position"), 2, hi, parse_variant),
            context.return_(
                _parsed_int(
                    context, context.use("value"), context.add(context.use("position"), context.constant_i64(2))
                )
            ),
        )


_two_digits("rfc2822_parse_hour", 23, "rfc2822_end_of_input_hour", "rfc2822_parse_hour")
_two_digits("rfc2822_parse_minute", 59, "rfc2822_end_of_input_minute", "rfc2822_parse_minute")
# a leap second (60) is in range: `parse_datetime` reads it as 59
_two_digits("rfc2822_parse_second", 60, "rfc2822_end_of_input_second", "rfc2822_parse_second")


@function(
    "rfc2822_parse_time_separator",
    [("input", TEXT), ("position", "i64")],
    "i64",
    fallible=True,
    calls=["text_length", "text_byte"],
)
def rfc2822_parse_time_separator(context):
    """`parse_time_separator`: a `:`, the position after it."""
    return context.sequence(
        *_start(context),
        context.if_(
            context.equal(context.use("position"), context.use("length")),
            context.fail("rfc2822_end_of_input_time_separator"),
        ),
        context.let("byte", _at(context, context.use("position"))),
        context.if_(
            context.not_equal(context.use("byte"), byte(context, ":")),
            context.fail("rfc2822_unexpected_byte_time_separator", context.use("byte")),
        ),
        context.return_(context.add(context.use("position"), context.constant_i64(1))),
    )


@function(
    "rfc2822_parse_datetime",
    [("parser", PARSER), ("input", TEXT)],
    PARSED_DATETIME,
    fallible=True,
    calls=PARSE_CALLS
    + [
        "rfc2822_parse_weekday",
        "rfc2822_parse_day",
        "rfc2822_parse_month",
        "rfc2822_parse_year",
        "rfc2822_parse_hour",
        "rfc2822_parse_minute",
        "rfc2822_parse_second",
        "rfc2822_parse_time_separator",
        "date_new",
        "date_weekday",
        "weekday_to_monday_zero",
    ],
)
def rfc2822_parse_datetime(context):
    """`parse_datetime`: leading whitespace, an optional weekday, the date, the time (seconds optional), checked
    against the weekday unless the parser relaxes it."""
    use = context.use

    def position_of(name):
        return context.get(use(name), "position")

    def value(name):
        return context.get(use(name), "value")

    def separator(position):
        return context.call("rfc2822_parse_time_separator", context.parameter("input"), position)

    def step(name, position):
        return context.call(name, context.parameter("input"), position)

    at_colon = context.if_(
        context.less(use("position"), use("length")),
        context.equal(_at(context, use("position")), byte(context, ":")),
        _no(context),
    )
    seconds = context.sequence(
        context.let("parsed_second", step("rfc2822_parse_second", _skip(context, separator(use("position"))))),
        context.set(use("second"), value("parsed_second")),
        context.set(use("position"), position_of("parsed_second")),
        *_whitespace_after(context, "after", "rfc2822_whitespace_after_time"),
    )

    def monday_zero(weekday):
        return context.call("weekday_to_monday_zero", weekday)

    pair = context.new(WEEKDAY_PAIR, parsed=use("weekday"), from_date=context.call("date_weekday", use("date")))
    check = context.if_(
        context.and_(
            context.not_(context.get(context.parameter("parser"), "relaxed_weekday")),
            context.not_equal(monday_zero(use("weekday")), monday_zero(context.call("date_weekday", use("date")))),
        ),
        context.fail("rfc2822_inconsistent_weekday", pair),
    )
    time = context.new(
        TIME,
        hour=context.wrap(value("hour"), "i8"),
        minute=context.wrap(value("minute"), "i8"),
        second=context.wrap(use("second"), "i8"),
        subsec_nanosecond=context.constant_i32(0),
    )
    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("input"))),
        context.if_(context.equal(use("length"), context.constant_i64(0)), context.fail("rfc2822_empty")),
        context.let("position", _skip(context, context.constant_i64(0))),
        context.if_(context.equal(use("position"), use("length")), context.fail("rfc2822_empty_after_whitespace")),
        context.let("parsed_weekday", step("rfc2822_parse_weekday", use("position"))),
        context.let("day", step("rfc2822_parse_day", position_of("parsed_weekday"))),
        context.let("month", step("rfc2822_parse_month", position_of("day"))),
        context.let("year", step("rfc2822_parse_year", position_of("month"))),
        context.let("hour", step("rfc2822_parse_hour", position_of("year"))),
        context.let(
            "minute", step("rfc2822_parse_minute", _skip(context, separator(_skip(context, position_of("hour")))))
        ),
        context.set(use("position"), _skip(context, position_of("minute"))),
        context.let("second", context.constant_i64(0)),
        context.if_(
            at_colon,
            seconds,
            context.if_(
                context.equal(use("position"), position_of("minute")), context.fail("rfc2822_whitespace_after_time")
            ),
        ),
        context.if_(
            context.equal(use("second"), context.constant_i64(60)), context.set(use("second"), context.constant_i64(59))
        ),
        context.let(
            "date",
            context.call(
                "date_new",
                context.wrap(value("year"), "i16"),
                context.wrap(value("month"), "i8"),
                context.wrap(value("day"), "i8"),
            ),
        ),
        context.match(
            context.get(use("parsed_weekday"), "weekday"),
            [("some", check), ("none", context.sequence())],
            bind="weekday",
        ),
        context.return_(
            context.new(
                PARSED_DATETIME, datetime=context.new(DATETIME, date=use("date"), time=time), position=use("position")
            )
        ),
    )


def _offset_of(context, seconds):
    return context.new(PARSED_OFFSET, offset=context.new(OFFSET, seconds=seconds), position=context.use("position"))


@function(
    "rfc2822_parse_offset_obsolete",
    [("input", TEXT), ("position", "i64")],
    PARSED_OFFSET,
    fallible=True,
    calls=["text_length", "text_byte"],
)
def rfc2822_parse_offset_obsolete(context):
    """`parse_offset_obsolete` (the position holds a byte that isn't whitespace): up to five bytes before
    whitespace, a zone name jiff knows, a military letter (all but `j`: UTC) or three or more letters (UTC)."""
    use = context.use
    names = ["letter_" + str(i) for i in range(5)]
    lowered = []
    for i, name in enumerate(names):
        lowered.append(context.let(name, context.constant_i32(0)))

        def byte_at(i=i):
            return _at(context, context.add(use("position"), context.constant_i64(i)))

        lowered.append(
            context.if_(
                context.greater(use("name_length"), context.constant_i64(i)),
                context.set(use(name), _lower(context, byte_at)),
            )
        )
    at_name = context.if_(
        context.less(context.add(use("position"), use("name_length")), use("length")),
        context.not_(_is_whitespace(context, lambda: _at(context, context.add(use("position"), use("name_length"))))),
        _no(context),
    )
    known = [
        context.if_(
            context.and_(
                context.equal(use("name_length"), context.constant_i64(len(word))), _letters_are(context, names, word)
            ),
            context.return_(_offset_of(context, context.constant_i32(hours * 3600))),
        )
        for word, hours in OBSOLETE
    ]
    military = context.and_(
        context.equal(use("name_length"), context.constant_i64(1)),
        context.or_(_in(context, lambda: use("letter_0"), "a", "i"), _in(context, lambda: use("letter_0"), "k", "z")),
    )
    letters = []
    for i, name in enumerate(names):
        letter = _in(context, lambda name=name: use(name), "a", "z")
        letters.append(
            context.if_(
                context.and_(context.greater(use("name_length"), context.constant_i64(i)), context.not_(letter)),
                context.set(use("all_letters"), _no(context)),
            )
        )
    return context.sequence(
        *_start(context),
        context.let("name_length", context.constant_i64(0)),
        context.loop(
            "name",
            context.if_(context.greater(use("name_length"), context.constant_i64(4)), context.break_("name")),
            context.if_(context.not_(at_name), context.break_("name")),
            context.set(use("name_length"), context.add(use("name_length"), context.constant_i64(1))),
        ),
        *lowered,
        context.set(use("position"), context.add(use("position"), use("name_length"))),
        *known,
        context.if_(military, context.return_(_offset_of(context, context.constant_i32(0)))),
        context.let("all_letters", _yes(context)),
        *letters,
        context.if_(
            context.and_(context.greater_or_equal(use("name_length"), context.constant_i64(3)), use("all_letters")),
            context.return_(_offset_of(context, context.constant_i32(0))),
        ),
        context.fail("rfc2822_invalid_obsolete_offset"),
    )


@function(
    "rfc2822_parse_offset",
    [("input", TEXT), ("position", "i64")],
    PARSED_OFFSET,
    fallible=True,
    calls=["text_length", "text_byte", "fmt_digits", "rfc2822_parse_offset_obsolete"],
)
def rfc2822_parse_offset(context):
    """`parse_offset`: a sign and four digits (hours within 25, minutes within 59), or an obsolete zone name."""
    use = context.use
    seconds = context.add(
        context.multiply(use("hours"), context.constant_i64(3600)),
        context.multiply(use("minutes"), context.constant_i64(60)),
    )
    return context.sequence(
        *_start(context),
        context.if_(context.equal(use("position"), use("length")), context.fail("rfc2822_end_of_input_offset")),
        context.let("byte", _at(context, use("position"))),
        context.let("sign", context.constant_i64(1)),
        context.if_(
            context.equal(use("byte"), byte(context, "-")),
            context.set(use("sign"), context.constant_i64(-1)),
            context.if_(
                context.not_equal(use("byte"), byte(context, "+")),
                context.return_(
                    context.call("rfc2822_parse_offset_obsolete", context.parameter("input"), use("position"))
                ),
            ),
        ),
        _bump(context),
        context.if_(context.less(_left(context), context.constant_i64(4)), context.fail("rfc2822_too_short_offset")),
        context.let("hours", context.constant_i64(0)),
        *_field(context, "hours", lambda: use("position"), 2, 25, "rfc2822_parse_offset_hour"),
        context.let("minutes", context.constant_i64(0)),
        *_field(
            context,
            "minutes",
            lambda: context.add(use("position"), context.constant_i64(2)),
            2,
            59,
            "rfc2822_parse_offset_minute",
        ),
        _bump(context, 4),
        context.return_(_offset_of(context, context.wrap(context.multiply(use("sign"), seconds), "i32"))),
    )


@function("rfc2822_skip_comment", [("input", TEXT), ("position", "i64")], "i64", fallible=True, calls=PARSE_CALLS)
def rfc2822_skip_comment(context):
    """`skip_comment`: a parenthesized comment (nested, `\\` escaping the next byte) and the whitespace after it,
    if one starts at the position."""
    use = context.use
    opens = context.if_(
        context.less(use("position"), use("length")),
        context.equal(_at(context, use("position")), byte(context, "(")),
        _no(context),
    )
    step = context.if_(
        use("escape"),
        context.set(use("escape"), _no(context)),
        context.if_(
            context.equal(use("byte"), byte(context, "\\")),
            context.set(use("escape"), _yes(context)),
            context.if_(
                context.equal(use("byte"), byte(context, ")")),
                context.sequence(
                    context.set(use("depth"), context.subtract(use("depth"), context.constant_i64(1))),
                    context.if_(context.equal(use("depth"), context.constant_i64(0)), context.break_("comment")),
                ),
                context.if_(
                    context.equal(use("byte"), byte(context, "(")),
                    context.sequence(
                        context.if_(
                            context.equal(use("depth"), context.constant_i64(DEPTH_MAX)),
                            context.fail("rfc2822_comment_too_many_nested_parens"),
                        ),
                        context.set(use("depth"), context.add(use("depth"), context.constant_i64(1))),
                    ),
                ),
            ),
        ),
    )
    return context.sequence(
        *_start(context),
        context.if_(context.not_(opens), context.return_(use("position"))),
        _bump(context),
        context.let("depth", context.constant_i64(1)),
        context.let("escape", _no(context)),
        context.loop(
            "comment",
            context.if_(context.greater_or_equal(use("position"), use("length")), context.break_("comment")),
            context.let("byte", _at(context, use("position"))),
            _bump(context),
            step,
        ),
        context.if_(
            context.greater(use("depth"), context.constant_i64(0)),
            context.fail("rfc2822_comment_opening_paren_without_close"),
        ),
        context.return_(_skip(context, use("position"))),
    )


@function(
    "rfc2822_parse_datetime_offset",
    [("parser", PARSER), ("input", TEXT)],
    PARSED_DATETIME_OFFSET,
    fallible=True,
    calls=[
        "text_length",
        "rfc2822_skip_whitespace",
        "rfc2822_parse_datetime",
        "rfc2822_parse_offset",
        "rfc2822_skip_comment",
    ],
)
def rfc2822_parse_datetime_offset(context):
    """`parse_datetime_offset`: the datetime, the offset, whitespace and a comment."""
    use = context.use
    return context.sequence(
        context.let("length", context.call("text_length", context.parameter("input"))),
        context.let(
            "parsed_datetime",
            context.call("rfc2822_parse_datetime", context.parameter("parser"), context.parameter("input")),
        ),
        context.let(
            "parsed_offset",
            context.call(
                "rfc2822_parse_offset", context.parameter("input"), context.get(use("parsed_datetime"), "position")
            ),
        ),
        context.let("position", _skip(context, context.get(use("parsed_offset"), "position"))),
        context.if_(
            context.less(use("position"), use("length")),
            context.set(
                use("position"), context.call("rfc2822_skip_comment", context.parameter("input"), use("position"))
            ),
        ),
        context.return_(
            context.new(
                PARSED_DATETIME_OFFSET,
                datetime=context.get(use("parsed_datetime"), "datetime"),
                offset=context.get(use("parsed_offset"), "offset"),
                position=use("position"),
            )
        ),
    )


# --- the parser (jiff's `DateTimeParser`) ---


@function("rfc2822_parser_new", [], PARSER)
def rfc2822_parser_new(context):
    return context.return_(context.new(PARSER, relaxed_weekday=_no(context)))


@function("rfc2822_parser_relaxed_weekday", [("parser", PARSER), ("yes", "bool")], PARSER)
def rfc2822_parser_relaxed_weekday(context):
    """Whether a weekday inconsistent with the date is accepted."""
    return context.return_(context.new(PARSER, relaxed_weekday=context.parameter("yes")))


def _into_full(context):
    """The unparsed input after the parsed value is an error (`Parsed::into_full`)."""
    return context.sequence(
        context.let(
            "unparsed",
            context.subtract(
                context.call("text_length", context.parameter("input")), context.get(context.use("parsed"), "position")
            ),
        ),
        context.if_(
            context.not_equal(context.use("unparsed"), context.constant_i64(0)),
            context.fail("fmt_into_full", context.use("unparsed")),
        ),
    )


@function(
    "rfc2822_parser_parse_zoned",
    [("parser", PARSER), ("input", TEXT)],
    ZONED,
    fallible=True,
    calls=[
        "text_length",
        "rfc2822_parse_datetime_offset",
        "offset_to_timestamp",
        "timestamp_to_zoned",
        "time_zone_fixed",
    ],
)
def rfc2822_parser_parse_zoned(context):
    """`DateTimeParser::parse_zoned`: the zoned datetime in the fixed zone of the parsed offset."""

    def parsed_field(field):
        return context.get(context.use("parsed"), field)

    return context.sequence(
        context.let(
            "parsed",
            context.call("rfc2822_parse_datetime_offset", context.parameter("parser"), context.parameter("input")),
        ),
        context.let("timestamp", context.call("offset_to_timestamp", parsed_field("offset"), parsed_field("datetime"))),
        context.let(
            "zoned",
            context.call(
                "timestamp_to_zoned", context.use("timestamp"), context.call("time_zone_fixed", parsed_field("offset"))
            ),
        ),
        _into_full(context),
        context.return_(context.use("zoned")),
    )


@function(
    "rfc2822_parser_parse_timestamp",
    [("parser", PARSER), ("input", TEXT)],
    TIMESTAMP,
    fallible=True,
    calls=["text_length", "rfc2822_parse_datetime_offset", "offset_to_timestamp"],
)
def rfc2822_parser_parse_timestamp(context):
    """`DateTimeParser::parse_timestamp`."""

    def parsed_field(field):
        return context.get(context.use("parsed"), field)

    return context.sequence(
        context.let(
            "parsed",
            context.call("rfc2822_parse_datetime_offset", context.parameter("parser"), context.parameter("input")),
        ),
        context.let("timestamp", context.call("offset_to_timestamp", parsed_field("offset"), parsed_field("datetime"))),
        _into_full(context),
        context.return_(context.use("timestamp")),
    )


@function(
    "rfc2822_parse", [("input", TEXT)], ZONED, fallible=True, calls=["rfc2822_parser_new", "rfc2822_parser_parse_zoned"]
)
def rfc2822_parse(context):
    """The module's `parse`: the default parser's `parse_zoned`."""
    return context.return_(
        context.call("rfc2822_parser_parse_zoned", context.call("rfc2822_parser_new"), context.parameter("input"))
    )


# --- the printer (jiff's `DateTimePrinter`) ---

PRINT_CALLS = ["sink_push", "sink_length", "text_print_int", "date_weekday"]


def _print_int(context, value, width):
    """The statement printing the int `value` zero-padded to `width` digits."""
    return context.sequence(
        context.call(
            "text_print_int", context.wrap(value, "i64"), context.constant_i8(width), context.parameter("sink")
        ),
        context.sequence(),
    )


def _print_str(context, text):
    return context.sequence(*[push(context, "sink", character) for character in text])


@function(
    "rfc2822_print_civil",
    [("datetime", DATETIME), ("day_width", "i8"), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=PRINT_CALLS,
)
def rfc2822_print_civil(context):
    """Prints the datetime's weekday, day (`day_width` digits at least), month, year and time and the space after
    them; a negative year is an error."""

    def datetime_field(*fields):
        return context.get(context.parameter("datetime"), *fields)

    weekday = context.match(
        context.call("date_weekday", datetime_field("date")),
        [(weekday_name, _print_str(context, weekday_name[:3].capitalize())) for weekday_name in WEEKDAYS],
    )
    month = [
        context.if_(
            context.equal(datetime_field("date", "month"), context.constant_i8(i + 1)),
            _print_str(context, month_name.capitalize()),
        )
        for i, month_name in enumerate(MONTHS)
    ]
    return context.sequence(
        context.if_(
            context.less(datetime_field("date", "year"), context.constant(0, "i16")),
            context.fail("rfc2822_negative_year"),
        ),
        weekday,
        _print_str(context, ", "),
        context.call(
            "text_print_int",
            context.wrap(datetime_field("date", "day"), "i64"),
            context.parameter("day_width"),
            context.parameter("sink"),
        ),
        push(context, "sink", " "),
        *month,
        push(context, "sink", " "),
        _print_int(context, datetime_field("date", "year"), 4),
        push(context, "sink", " "),
        _print_int(context, datetime_field("time", "hour"), 2),
        push(context, "sink", ":"),
        _print_int(context, datetime_field("time", "minute"), 2),
        push(context, "sink", ":"),
        _print_int(context, datetime_field("time", "second"), 2),
        push(context, "sink", " "),
        done(context, "sink"),
    )


def _print_civil(context, day_width):
    """The statement printing the datetime parameter (`rfc2822_print_civil`, the day `day_width` digits at least)."""
    return context.sequence(
        context.call(
            "rfc2822_print_civil",
            context.parameter("datetime"),
            context.constant_i8(day_width),
            context.parameter("sink"),
        ),
        context.sequence(),
    )


@function(
    "rfc2822_print_civil_with_offset",
    [("datetime", DATETIME), ("offset", OPTION_OFFSET), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["sink_push", "text_print_int", "sink_length", "rfc2822_print_civil", "offset_round_to_nearest_minute"],
)
def rfc2822_print_civil_with_offset(context):
    """`print_civil_with_offset`: the datetime, then the offset's sign and its hours and minutes rounded to the
    nearest minute (`Offset::round_to_nearest_minute`, fmt_util.py's), or `-0000` without one."""

    def hours_minutes(field):
        return context.get(context.use("rounded"), field)

    with_offset = context.sequence(
        context.if_(
            context.less(context.get(context.use("given_offset"), "seconds"), context.constant_i32(0)),
            push(context, "sink", "-"),
            push(context, "sink", "+"),
        ),
        context.let("rounded", context.call("offset_round_to_nearest_minute", context.use("given_offset"))),
        _print_int(context, hours_minutes("hours"), 2),
        _print_int(context, hours_minutes("minutes"), 2),
    )
    return context.sequence(
        _print_civil(context, 1),
        context.match(
            context.parameter("offset"),
            [("some", with_offset), ("none", _print_str(context, "-0000"))],
            bind="given_offset",
        ),
        done(context, "sink"),
    )


@function(
    "rfc2822_print_civil_always_utc",
    [("datetime", DATETIME), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["sink_push", "sink_length", "rfc2822_print_civil"],
)
def rfc2822_print_civil_always_utc(context):
    """`print_civil_always_utc` (RFC 9110): the datetime (the day two digits), then `GMT`."""
    return context.sequence(_print_civil(context, 2), _print_str(context, "GMT"), done(context, "sink"))


@function(
    "rfc2822_printer_print_zoned",
    [("zoned", ZONED_REF), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_with_offset"],
)
def rfc2822_printer_print_zoned(context):
    """`DateTimePrinter::print_zoned` (and `zoned_to_string`): the zoned datetime's civil datetime and offset."""

    def zoned_field(field):
        return context.get(context.parameter("zoned"), field)

    return context.return_(
        context.call(
            "rfc2822_print_civil_with_offset",
            zoned_field("datetime"),
            context.some(OPTION_OFFSET, zoned_field("offset")),
            context.parameter("sink"),
        )
    )


@function(
    "rfc2822_printer_print_timestamp",
    [("timestamp", TIMESTAMP), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_with_offset", "offset_to_datetime", "offset_utc"],
)
def rfc2822_printer_print_timestamp(context):
    """`DateTimePrinter::print_timestamp` (and `timestamp_to_string`): the civil datetime in UTC and `-0000` (no
    offset is known)."""
    datetime = context.call("offset_to_datetime", context.call("offset_utc"), context.parameter("timestamp"))
    return context.return_(
        context.call(
            "rfc2822_print_civil_with_offset", datetime, context.none(OPTION_OFFSET), context.parameter("sink")
        )
    )


@function(
    "rfc2822_printer_print_timestamp_rfc9110",
    [("timestamp", TIMESTAMP), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_always_utc", "offset_to_datetime", "offset_utc"],
)
def rfc2822_printer_print_timestamp_rfc9110(context):
    """`DateTimePrinter::print_timestamp_rfc9110` (and `timestamp_to_rfc9110_string`): RFC 9110's form."""
    datetime = context.call("offset_to_datetime", context.call("offset_utc"), context.parameter("timestamp"))
    return context.return_(context.call("rfc2822_print_civil_always_utc", datetime, context.parameter("sink")))


@function(
    "rfc2822_to_string",
    [("zoned", ZONED_REF), ("sink", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_printer_print_zoned"],
)
def rfc2822_to_string(context):
    """The module's `to_string`: the default printer's `print_zoned`."""
    return context.return_(
        context.call("rfc2822_printer_print_zoned", context.parameter("zoned"), context.parameter("sink"))
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


STRICT = {"relaxed_weekday": False}
RELAXED = {"relaxed_weekday": True}

case("rfc2822_parser_new")
for _yes_ in [True, False]:
    case("rfc2822_parser_relaxed_weekday", STRICT, _yes_)
    case("rfc2822_parser_relaxed_weekday", RELAXED, _yes_)

BASE = "Wed, 10 Jan 2024 05:34:45 -0500"
# jiff's own tests (rfc2822.rs), then every path of each step and its errors
PARSE_OK = [
    BASE,
    "Tue, 9 Jan 2024 05:34:45 -0500",
    "Tue, 09 Jan 2024 05:34:45 -0500",
    "10 Jan 2024 05:34:45 -0500",
    "10 Jan 2024 05:34 -0500",
    "10 Jan 2024 05:34:45 +0500",
    "Thu, 29 Feb 2024 05:34 -0500",
    "10 Jan 2024 05:34:60 -0500",
    # obsolete zones (any case), military letters, unknown alphabetic names
    "Wed, 10 Jan 2024 05:34:45 UT",
    "Wed, 10 Jan 2024 05:34:45 gmt",
    "Wed, 10 Jan 2024 05:34:45 GMT",
    "Wed, 10 Jan 2024 05:34:45 Z",
    "Wed, 10 Jan 2024 05:34:45 z",
    "Wed, 10 Jan 2024 05:34:45 EST",
    "Wed, 10 Jan 2024 05:34:45 EDT",
    "Wed, 10 Jan 2024 05:34:45 CST",
    "Wed, 10 Jan 2024 05:34:45 CDT",
    "Wed, 10 Jan 2024 05:34:45 mst",
    "Wed, 10 Jan 2024 05:34:45 mdt",
    "Wed, 10 Jan 2024 05:34:45 pst",
    "Wed, 10 Jan 2024 05:34:45 pdt",
    "Wed, 10 Jan 2024 05:34:45 PdT",
    "Wed, 10 Jan 2024 05:34:45 A",
    "Wed, 10 Jan 2024 05:34:45 i",
    "Wed, 10 Jan 2024 05:34:45 K",
    "Wed, 10 Jan 2024 05:34:45 y",
    "Wed, 10 Jan 2024 05:34:45 XXX",
    "Wed, 10 Jan 2024 05:34:45 ABCDE",
    "Wed, 10 Jan 2024 05:34:45 abcd",
    "Wed, 10 Jan 2024 05:34:45 FUCK",
    "Wed, 10 Jan 2024 05:34MST",
    "Wed, 10 Jan 2024 05:34 EST",
    # comments
    "Wed, 10 Jan 2024 05:34:45 -0500 (wat)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (w(a)t)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (w\\(a\\)t)",
    "Wed, 10 Jan 2024 05:34:45 -0500 ()",
    "Wed, 10 Jan 2024 05:34:45 -0500 (a\\)b)  ",
    "Wed, 10 Jan 2024 05:34:45 -0500(x)",
    "Wed, 10 Jan 2024 05:34:45 EST (Eastern)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (" + "(" * 254 + ")" * 255,
    # whitespace (folding)
    "Wed, 10 Jan 2024 05:34:45 -0500 ",
    "Wed    ,     10 Jan 2024 05:34:45 -0500",
    "Wed    ,10 Jan 2024 05:34:45 -0500",
    "Wed,10 Jan 2024 05:34:45 -0500",
    "Wed, 10 Jan 2024 05   :34:  45 -0500",
    "Wed, 10 Jan 2024 05 :  34 :   45 -0500",
    "Wed, 10 Jan 2024 05:  34 :45 -0500",
    "Wed, 10 \t   Jan \n\r\n\n 2024       05:34:45    -0500",
    " \t\r\n\x0cWed, 10 Jan 2024 05:34:45 -0500",
    "Wed, 10 Jan 2024 05:34:45 -0500\x0c",
    # weekdays and months in any case
    "sun, 7 Jan 2024 05:34:45 -0500",
    "MON, 8 jan 2024 05:34:45 -0500",
    "Fri, 31 MAY 2024 00:00:00 +0000",
    "Sat, 15 Jun 2024 07:00:00 +1000",
    "Thu, 1 Feb 2024 23:59:59 +0100",
    "Fri, 1 Mar 2024 12:00:00 -0000",
    "Mon, 1 Apr 2024 12:00:00 +0000",
    "Mon, 1 Jul 2024 12:00:00 +0000",
    "Thu, 1 Aug 2024 12:00:00 +0000",
    "Sun, 1 Sep 2024 12:00:00 +0000",
    "Tue, 1 Oct 2024 12:00:00 +0000",
    "Fri, 1 Nov 2024 12:00:00 +0000",
    "Sun, 1 Dec 2024 12:00:00 +0000",
    # years: two digits (below 50: 20xx), three digits (19xx), four
    "1 Jan 49 00:00 +0000",
    "1 Jan 50 00:00 +0000",
    "1 Jan 00 00:00 +0000",
    "1 Jan 99 00:00 +0000",
    "1 Jan 100 00:00 +0000",
    "1 Jan 999 00:00 +0000",
    "1 Jan 0000 00:00 +0000",
    "1 Jan 1900 00:00 +0000",
    "31 Dec 9999 23:59:59 +0000",
    "31 Dec 9999 23:59:59 +2559",
    "1 Jan 0000 00:00 -2559",
    "1 Jan 0000 00:00:00 +2559",
    # offsets at their limits, a negative zero
    "Thu, 25 Dec 2025 17:00:00 +2559",
    "Thu, 25 Dec 2025 17:00:00 -2559",
    "Thu, 25 Dec 2025 17:00:00 -0000",
    "Thu, 25 Dec 2025 17:00:00 +0059",
    "Thu, 25 Dec 2025 17:00:00 -0130",
    "Thu, 25 Dec 2025 17:00:00 -2500",
    "Thu, 25 Dec 2025 17:00:00 +2500",
    "Thu, 25 Dec 2025 00:00:00 +0000",
    "Thu, 25 Dec 2025 23:59:60 +0000",
]
PARSE_ERR = [
    "",
    " ",
    " \t\n",
    "Wed",
    "Wat",
    "Wed ",
    "Wed, ",
    "Wat, ",
    "Xed, 10 Jan 2024 05:34:45 -0500",
    "\x01ed, 10 Jan 2024 05:34:45 -0500",
    "\xe9d, 10 Jan 2024 05:34:45 -0500",
    "'",
    "a",
    "ab",
    "Wed   ,",
    "Wed   ,   ",
    "Wed, 1",
    "Wed, 10",
    "Wed  10 Jan 2024 05:34:45 -0500",
    "Wed;",
    "Wed, x0 Jan 2024 05:34:45 -0500",
    "Wed, 0 Jan 2024 05:34:45 -0500",
    "Wed, 00 Jan 2024 05:34:45 -0500",
    "Tue, 32 Jun 2024 05:34:45 -0500",
    "Wed, 99 Jan 2024 05:34:45 -0500",
    "Wed, 100 Jan 2024 05:34:45 -0500",
    "Wed, 10Jan 2024 05:34:45 -0500",
    "Wed, 10 J",
    "Wed, 10 Ja",
    "Wed, 10 Jan",
    "Wed, 10 Wat",
    "Wed, 10 Janu 2024 05:34:45 -0500",
    "Wed, 10 Jan 2",
    "Wed, 10 Jan x024 05:34:45 -0500",
    "Wed, 10 Jan 2024",
    "Wed, 10 Jan 20245 05:34:45 -0500",
    "Wed, 10 Jan 2024 05",
    "Wed, 10 Jan 2024 0",
    "Wed, 10 Jan 2024 053",
    "Wed, 10 Jan 2024 x5:34:45 -0500",
    "Wed, 10 Jan 2024 0x:34:45 -0500",
    "Wed, 10 Jan 2024 24:00:00 -0500",
    "Sun, 30 Jun 2024 24:00:00 -0500",
    "Wed, 10 Jan 2024 05 ",
    "Wed, 10 Jan 2024 05:",
    "Wed, 10 Jan 2024 05:3",
    "Wed, 10 Jan 2024 05:3x:45 -0500",
    "Wed, 10 Jan 2024 05:60:45 -0500",
    "Wed, 10 Jan 2024 05:34",
    "Wed, 10 Jan 2024 05:34-0500",
    "Wed, 10 Jan 2024 05:34:",
    "Wed, 10 Jan 2024 05:34:4",
    "Wed, 10 Jan 2024 05:34:4x -0500",
    "Wed, 10 Jan 2024 05:34:61 -0500",
    "Wed, 10 Jan 2024 05:34:45",
    "Wed, 10 Jan 2024 05:34:45 ",
    "Wed, 10 Jan 2024 05:34:45-0500",
    "Wed, 10 Jan 2024 05:34:45 +",
    "Wed, 10 Jan 2024 05:34:45 -050",
    "Wed, 10 Jan 2024 05:34:45 -x500",
    "Wed, 10 Jan 2024 05:34:45 -2600",
    "Wed, 10 Jan 2024 05:34:45 -9900",
    "Wed, 10 Jan 2024 05:34:45 -05x0",
    "Wed, 10 Jan 2024 05:34:45 -0560",
    "Wed, 10 Jan 2024 05:34:45 -05000",
    "Wed, 10 Jan 2024 05:34:45 J",
    "Wed, 10 Jan 2024 05:34:45 j",
    "Wed, 10 Jan 2024 05:34:45 AB",
    "Wed, 10 Jan 2024 05:34:45 E5T",
    "Wed, 10 Jan 2024 05:34:45 1",
    "Wed, 10 Jan 2024 05:34:45 ABCDEF",
    "Wed, 10 Jan 2024 05:34:45 ESTX",
    "Wed, 10 Jan 2024 05:34:45 EST x",
    "Wed, 10 Jan 2024 05:34:45 -0500 x",
    "Wed, 10 Jan 2024 05:34:45 -0500 (wat) x",
    "Wed, 10 Jan 2024 05:34:45 -0500 (wa)t)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (",
    "Wed, 10 Jan 2024 05:34:45 -0500 (  ",
    "Wed, 10 Jan 2024 05:34:45 -0500 (w",
    "Wed, 10 Jan 2024 05:34:45 -0500 (wa(t)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (\\)",
    "Wed, 10 Jan 2024 05:34:45 -0500 (\xe9)\xe9",
    "Wed, 10 Jan 2024 05:34:45 -0500 \t\"q'\\",
    "Wed, 10 Jan 2024 05:34:45 -0500 (" + "(" * 255 + ")" * 256,
    # the date and the weekday
    "Wed, 29 Feb 2023 05:34:45 -0500",
    "Mon, 31 Jun 2024 05:34:45 -0500",
    "Thu, 10 Jan 2024 05:34:45 -0500",
    "Sun, 10 Jan 2024 05:34:45 -0500",
    "Fri, 29 Feb 2000 05:34:45 -0500",
    # beyond the timestamp's range
    "Fri, 31 Dec 9999 23:59:59 -0001",
    "31 Dec 9999 23:59:59 -2559",
    "31 Dec 9999 23:00 EST",
    # the input ending after the day's whitespace
    "Wed, 10 ",
]
for _input in PARSE_OK + PARSE_ERR:
    case("rfc2822_parser_parse_zoned", STRICT, _input)
    case("rfc2822_parser_parse_timestamp", STRICT, _input)
for _input in PARSE_OK[:12] + PARSE_ERR[80:]:
    case("rfc2822_parse", _input)
# a relaxed parser takes an inconsistent weekday (any other error stays)
for _input in [
    BASE,
    "Thu, 10 Jan 2024 05:34:45 -0500",
    "Sun, 10 Jan 2024 05:34 EST",
    "Mon, 29 Feb 2023 05:34:45 -0500",
]:
    case("rfc2822_parser_parse_zoned", RELAXED, _input)
    case("rfc2822_parser_parse_timestamp", RELAXED, _input)


def _offsets():
    """Offsets of the rounding paths: whole minutes, seconds below and at 30, 59 minutes rounding to the hour, the
    limit clamped to 25:59, negative ones (a negative offset rounding to zero keeps its `-`)."""
    out = [0, 3600, -18000, 19800, 5 * 3600 + 30 * 60 + 29, 5 * 3600 + 30 * 60 + 30, 5 * 3600 + 59 * 60 + 30]
    out += [-(5 * 3600 + 59 * 60 + 30), 59, -59, 29, -29, 30, -30, 25 * 3600 + 59 * 60 + 29]
    return out + [OFFSET_TOTAL_SECONDS_MAX, -OFFSET_TOTAL_SECONDS_MAX, 25 * 3600 + 59 * 60]


YEAR0 = -62167219200
STAMPS = [
    case_timestamp(0),
    case_timestamp(case_utc(2024, 7, 13, 15, 9, 59), 789_000_000),
    case_timestamp(case_utc(2024, 1, 10, 5, 34, 45)),
    case_timestamp(case_utc(2024, 2, 9, 0, 0, 0)),
    case_timestamp(case_utc(1999, 12, 31, 23, 59, 59)),
    case_timestamp(YEAR0),
    case_timestamp(YEAR0 - 1),
    case_timestamp(YEAR0 - 86400 * 400),
    case_timestamp(UNIX_EPOCH_SECONDS_MIN),
    case_timestamp(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    case_timestamp(-1, -1),
]
for _i in range(12):
    STAMPS.append(case_timestamp(case_utc(2023, _i + 1, 1 + 2 * _i, _i, 5 * _i, _i)))
for _i in range(7):
    STAMPS.append(case_timestamp(case_utc(2025, 3, 2 + _i, 23, 59, 59)))
for _timestamp in STAMPS:
    case("rfc2822_printer_print_timestamp", _timestamp)
    case("rfc2822_printer_print_timestamp_rfc9110", _timestamp)
for _offset in _offsets():
    for _timestamp in [STAMPS[1], STAMPS[5], STAMPS[8], STAMPS[9]]:
        case("rfc2822_printer_print_zoned", zoned(_timestamp, fixed(_offset) if _offset != 0 else UTC))
for _tz in [NEW_YORK, LORD_HOWE, EST]:
    for _timestamp in STAMPS[:5] + STAMPS[11:14]:
        case("rfc2822_printer_print_zoned", zoned(_timestamp, _tz))
for _timestamp in STAMPS[:5]:
    case("rfc2822_to_string", zoned(_timestamp, NEW_YORK))
case("rfc2822_to_string", zoned(case_timestamp(YEAR0 - 1), UTC))
case("rfc2822_to_string", zoned(case_timestamp(YEAR0), fixed(-60)))
case("rfc2822_to_string", zoned(case_timestamp(YEAR0 + 59), fixed(-60)))
case("rfc2822_to_string", zoned(case_timestamp(UNIX_EPOCH_SECONDS_MIN), fixed(OFFSET_TOTAL_SECONDS_MAX)))

# --- the oracle (oracle.py) ---

_RUST_MODULE = "jiff::fmt::rfc2822::"
_PRINT = "{{{{ let mut s = String::new(); " + _RUST_MODULE + "DateTimePrinter::new().{0}(&{1}, &mut s).map(|_| s) }}}}"

ORACLE = {
    "rfc2822_parser_new": "RpOut(" + _RUST_MODULE + "DateTimeParser::new())",
    "rfc2822_parser_relaxed_weekday": "RpOut({RP0}.relaxed_weekday({a1}))",
    "rfc2822_parser_parse_zoned": "rfc2822_zoned({RP0}.parse_zoned({a1}))",
    "rfc2822_parser_parse_timestamp": "{RP0}.parse_timestamp({a1})",
    "rfc2822_parse": "rfc2822_zoned(" + _RUST_MODULE + "parse({a0}))",
    "rfc2822_printer_print_zoned": _PRINT.format("print_zoned", "{ZD0}"),
    "rfc2822_printer_print_timestamp": _PRINT.format("print_timestamp", "{T0}"),
    "rfc2822_printer_print_timestamp_rfc9110": _PRINT.format("print_timestamp_rfc9110", "{T0}"),
    "rfc2822_to_string": _RUST_MODULE + "to_string(&{ZD0})",
}

ORACLE_ARGS = {
    PARSER: (
        "RP",
        lambda parser: _RUST_MODULE
        + "DateTimeParser::new().relaxed_weekday("
        + ("true" if parser["relaxed_weekday"] else "false")
        + ")",
    ),
}

ORACLE_ENUM_ARGS = {}

# `RpOut`: a parser as its struct (jiff's `DateTimeParser` shows its option in `Debug` alone); `rfc2822_zoned`: a
# parsed zoned datetime, its fixed time zone registered (zoned.py's `reg_tz`) as the port makes it (UTC for zero).
ORACLE_OUT = r"""
struct RpOut(jiff::fmt::rfc2822::DateTimeParser);

impl Out for RpOut {
    fn out(&self) -> String {
        let relaxed = format!("{:?}", self.0).contains("relaxed_weekday: true");
        format!("{{\"relaxed_weekday\":{}}}", relaxed)
    }
}

fn rfc2822_zoned(r: Result<jiff::Zoned, jiff::Error>) -> Result<jiff::Zoned, jiff::Error> {
    if let Ok(z) = &r {
        let s = z.offset().seconds();
        let json = if s == 0 { "\"utc\"".to_string() } else { format!("{{\"fixed\":{{\"seconds\":{}}}}}", s) };
        reg_tz(z.time_zone().clone(), &json);
    }
    r
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

_FAILED = [
    "failed to parse RFC 2822 datetime into Jiff zoned datetime: ",
    "failed to parse RFC 2822 datetime into Jiff timestamp: ",
]
_FIXED = {
    "found opening parenthesis in comment with no matching closing parenthesis": (
        "rfc2822_comment_opening_paren_without_close"
    ),
    "found too many nested parenthesis in comment": "rfc2822_comment_too_many_nested_parens",
    "expected RFC 2822 datetime, but got empty string": "rfc2822_empty",
    "expected RFC 2822 datetime, but got empty string after trimming leading whitespace": (
        "rfc2822_empty_after_whitespace"
    ),
    "expected comma after parsed weekday in RFC 2822 datetime, but found end of input instead": (
        "rfc2822_end_of_input_comma"
    ),
    "expected numeric day, but found end of input": "rfc2822_end_of_input_day",
    "expected two digit hour, but found end of input": "rfc2822_end_of_input_hour",
    "expected two digit minute, but found end of input": "rfc2822_end_of_input_minute",
    "expected abbreviated month name, but found end of input": "rfc2822_end_of_input_month",
    "expected sign for time zone offset, (or a legacy time zone name abbreviation), but found end of input": (
        "rfc2822_end_of_input_offset"
    ),
    "expected two digit second, but found end of input": "rfc2822_end_of_input_second",
    "expected time separator of `:`, but found end of input": "rfc2822_end_of_input_time_separator",
    "expected abbreviated month name, but did not recognize a valid abbreviated month name": "rfc2822_invalid_month",
    "expected obsolete RFC 2822 time zone abbreviation, but did not recognize a valid abbreviation": (
        "rfc2822_invalid_obsolete_offset"
    ),
    "datetime has negative year, which cannot be formatted with RFC 2822": "rfc2822_negative_year",
    "expected at least four digits for time zone offset after sign, but found fewer than four bytes remaining": (
        "rfc2822_too_short_offset"
    ),
    "expected whitespace after parsing time: expected at least one whitespace character (space or tab), but found "
    "none": "rfc2822_whitespace_after_time",
}
# contexts wrapping `parse_whitespace`'s error
_WHITESPACE = {
    "expected whitespace after parsing day: ": "rfc2822_whitespace_after_day",
    "expected whitespace after parsing abbreviated month name: ": "rfc2822_whitespace_after_month",
    "expected whitespace after parsing year: ": "rfc2822_whitespace_after_year",
}
# the int fields' contexts
_INT = {
    "failed to parse day: ": "rfc2822_parse_day",
    "failed to parse hour (expects a two digit integer): ": "rfc2822_parse_hour",
    "failed to parse minute (expects a two digit integer): ": "rfc2822_parse_minute",
    "failed to parse second (expects a two digit integer): ": "rfc2822_parse_second",
    "failed to parse hours from time zone offset: ": "rfc2822_parse_offset_hour",
    "failed to parse minutes from time zone offset: ": "rfc2822_parse_offset_minute",
    "failed to parse year (expects a two, three or four digit integer): ": "rfc2822_parse_year",
}
_WEEKDAY_START = "expected day at beginning of RFC 2822 datetime since first non-whitespace byte, `"


def oracle_error(text):
    """The `[variant, payload]` of an RFC 2822 error's text, or None for another error's."""
    from .oracle import error_of

    prefixes = [prefix for prefix in _FAILED if text.startswith(prefix)]
    if prefixes:
        text = text[len(prefixes[0]) :]
    elif text not in _FIXED:
        # not the parser's (whose errors all lie in a `Failed*` context): the printer's error, or another area's
        return None
    if text in _FIXED:
        return [_FIXED[text], None]
    if text.startswith("invalid date: "):
        return error_of(text[len("invalid date: ") :])
    for prefix, variant in _WHITESPACE.items():
        if text.startswith(prefix):
            return [variant, None]
    for prefix, variant in _INT.items():
        if text.startswith(prefix):
            return [variant, int_error_of(text[len(prefix) :])]
    if text.startswith(_WEEKDAY_START):
        first, rest = text[len(_WEEKDAY_START) :].split("`, is not a digit, but ", 1)
        if rest.startswith("given string is too short (length is "):
            length = int(rest[len("given string is too short (length is ") : -1])
            return ["rfc2822_too_short_weekday", {"got_non_digit": byte_of(first), "length": length}]
        assert rest == "did not recognize a valid weekday abbreviation", rest
        return ["rfc2822_invalid_weekday", byte_of(first)]
    found = _fixed_payload(text)
    if found is not None:
        return found
    # an error of another area inside the parse (`Offset::to_timestamp`)
    return error_of(text)


def _fixed_payload(text):
    """The errors with a payload in their text (but the weekday's and the int fields')."""
    found = _between(text, "found parsed weekday of `", "`, but parsed datetime has weekday `", "`")
    if found is not None:
        return ["rfc2822_inconsistent_weekday", {"parsed": found[0].lower(), "from_date": found[1].lower()}]
    found = _between(
        text, "expected abbreviated month name, but remaining input is too short (remaining bytes is ", ")"
    )
    if found is not None:
        return ["rfc2822_too_short_month", int(found[0])]
    found = _between(text, "expected at least two ASCII digits for parsing a year, but only found ", "")
    if found is not None:
        return ["rfc2822_too_short_year", int(found[0])]
    found = _between(text, "expected comma after parsed weekday in RFC 2822 datetime, but found `", "` instead")
    if found is not None:
        return ["rfc2822_unexpected_byte_comma", byte_of(found[0])]
    found = _between(text, "expected time separator of `:`, but found `", "`")
    if found is not None:
        return ["rfc2822_unexpected_byte_time_separator", byte_of(found[0])]
    return None


def _between(text, *parts):
    """The fields of `text` between the literal `parts` (the first its prefix, the last its suffix), or None."""
    if not text.startswith(parts[0]) or not text.endswith(parts[-1]):
        return None
    rest = text[len(parts[0]) : len(text) - len(parts[-1])]
    fields = []
    for separator in parts[1:-1]:
        if separator not in rest:
            return None
        field, rest = rest.split(separator, 1)
        fields.append(field)
    return fields + [rest]
