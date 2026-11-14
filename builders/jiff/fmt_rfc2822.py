"""The RFC 2822 datetime format (jiff fmt/rfc2822.rs): `DateTimePrinter` and `DateTimeParser`, the module's
`to_string` and `parse`.

The printer's forms are fallible printers (spec.is_printer: their public form returns the printed string in the
result union `r_text`): `rfc2822_printer_print_zoned` (also `zoned_to_string` and the module's `to_string`,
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
The int fields' contexts (`ParseDay`, `ParseHour`, ...) carry the inner error (`rfc2822_int_error`: an invalid digit
or a value out of the field's range); `InvalidDate` wraps `Date::new`'s error, which is returned itself (it can only
be `date_invalid_day`), as is `Offset::to_timestamp`'s. Unparsed input after the datetime (and its comment) is the
error `fmt_into_full` (jiff's `fmt::Error::IntoFull`), its payload the count of unparsed bytes (jiff's message also
displays the parsed value, which the count recovers by parsing the prefix again).

Not ported, as jiff can't produce them on these paths: `ParseYear` (a year is two to four digits, always within the
year's range), `WhitespaceAfterTimeForObsoleteOffset` (the offset always starts at a non-whitespace byte: the time is
followed by skipped whitespace), `CommentClosingParenWithoutOpen` (the comment ends at depth zero) and the int
errors `NoDigitsFound`/`TooBig` (every int field is one to four bytes)."""

from .civil import DATETIME, TIME, WEEKDAY, WEEKDAYS
from .offset import OFFSET
from .spec import OFFSET_TOTAL_SECONDS_MAX, UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, enum, error, fn
from .spec import option, struct
from .text import SINK, TEXT, byte, done, k64, push
from .timestamp import TS
from .tz import UTC, _ts, _utc, fixed
from .zoned import EST, LORD_HOWE, NY, ZONED, zoned

PARSER = struct("rfc2822_parser", ("relaxed_weekday", "bool"))
O_WEEKDAY = option(WEEKDAY)
O_OFFSET = option(OFFSET)

# a parser step's value and the position after it
PARSED_INT = struct("rfc2822_parsed_int", ("value", "i64"), ("pos", "i64"))
PARSED_WEEKDAY = struct("rfc2822_parsed_weekday", ("weekday", O_WEEKDAY), ("pos", "i64"))
PARSED_DATETIME = struct("rfc2822_parsed_datetime", ("datetime", DATETIME), ("pos", "i64"))
PARSED_OFFSET = struct("rfc2822_parsed_offset", ("offset", OFFSET), ("pos", "i64"))
PARSED_DATETIME_OFFSET = struct(
    "rfc2822_parsed_datetime_offset", ("datetime", DATETIME), ("offset", OFFSET), ("pos", "i64")
)

# --- errors (jiff's error/fmt/rfc2822.rs `Error`) ---

# an int field's error: jiff's `ParseIntError::InvalidDigit` (the byte), or its bounds check
INT_ERROR = enum("rfc2822_int_error", ("invalid_digit", "i32"), "range")
SHORT_WEEKDAY = struct("rfc2822_short_weekday", ("got_non_digit", "i32"), ("len", "i8"))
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
# jiff's `fmt::Error::IntoFull`: input remains after the parsed value (the count of its bytes)
error("fmt_into_full", "i64")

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

PARSE_CALLS = ["text_len", "text_byte", "rfc2822_skip_whitespace"]


def k8(c, n):
    return c.k(n, "i8")


def k32(c, n):
    return c.k(n, "i32")


def _no(c):
    return c.k(False, "bool")


def _yes(c):
    return c.k(True, "bool")


# --- the parser's state: the parameter `input` and the i64 locals `pos` and `len` (the input's length) ---


def _start(c):
    """A step's first statements: `pos` from its parameter, `len` the input's."""
    return [c.let("pos", c.p("pos")), c.let("len", c.call("text_len", c.p("input")))]


def _at(c, i):
    """The byte at the position `i` (an i64 expression within the input)."""
    return c.call("text_byte", c.p("input"), i)


def _bump(c, n=1):
    return c.set(c.v("pos"), c.add(c.v("pos"), k64(c, n)))


def _left(c):
    """The count of input bytes from the position on."""
    return c.sub(c.v("len"), c.v("pos"))


def _in(c, b, lo, hi):
    """A bool: the byte `b()` lies within the ASCII characters `lo..=hi`."""
    return c.and_(c.ge(b(), byte(c, lo)), c.le(b(), byte(c, hi)))


def _is_digit(c, b):
    return _in(c, b, "0", "9")


def _is_whitespace(c, b):
    """`u8::is_ascii_whitespace`: space, tab, line feed, form feed, carriage return."""
    out = c.eq(b(), byte(c, " "))
    for ch in "\t\n\x0c\r":
        out = c.or_(out, c.eq(b(), byte(c, ch)))
    return out


def _lower(c, b):
    """`u8::to_ascii_lowercase` of the byte `b()` (an i32)."""
    return c.if_(_in(c, b, "A", "Z"), c.add(b(), k32(c, 32)), b())


def _letters_are(c, names, word):
    """A bool: the lowercased bytes, the locals `names` (one per letter), are the ASCII word `word`."""
    out = None
    for name, ch in zip(names, word):
        eq = c.eq(c.v(name), byte(c, ch))
        out = eq if out is None else c.and_(out, eq)
    return out


def _lowered(c, prefix, n):
    """Statements binding `<prefix>0..<prefix><n-1>` to the lowercased bytes from the position on (the input holds
    `n` bytes there); their names."""
    names = [prefix + str(i) for i in range(n)]
    stmts = []
    for i, name in enumerate(names):
        stmts.append(c.let(name + "_b", _at(c, c.add(c.v("pos"), k64(c, i)))))
        stmts.append(c.let(name, _lower(c, lambda name=name: c.v(name + "_b"))))
    return stmts, names


def _digits(c, out, start, n, fail):
    """Statements setting the i64 local `out` (bound already) to the decimal value of the `n` bytes (an i64
    expression thunk; all within the input) from the position `start()` (jiff's `util::parse::i64`); a byte that
    isn't a digit leaves with `fail(payload)`, the `rfc2822_int_error`."""
    i, b, label = c.fresh("i"), c.fresh("b"), c.fresh("digits")
    return [
        c.set(c.v(out), k64(c, 0)),
        c.let(i, k64(c, 0)),
        c.loop(
            label,
            c.if_(c.ge(c.v(i), n()), c.brk(label)),
            c.let(b, _at(c, c.add(start(), c.v(i)))),
            c.if_(c.not_(_is_digit(c, lambda: c.v(b))), fail(c.enum(INT_ERROR, "invalid_digit", c.v(b)))),
            c.set(c.v(out), c.add(c.mul(c.v(out), k64(c, 10)), c.wrap(c.sub(c.v(b), byte(c, "0")), "i64"))),
            c.set(c.v(i), c.add(c.v(i), k64(c, 1))),
        ),
    ]


def _field(c, out, start, n, hi, variant, lo=0):
    """Statements setting the i64 local `out` (bound already) to the int field of `n` bytes from `start()`, checked
    within `lo..=hi` (jiff's `parse::bi64`); an error leaves with the error `variant` holding the int error."""
    fail = lambda payload: c.fail(variant, payload)  # noqa: E731
    out_of_range = c.or_(c.lt(c.v(out), k64(c, lo)), c.gt(c.v(out), k64(c, hi)))
    return _digits(c, out, start, lambda: k64(c, n) if isinstance(n, int) else n(), fail) + [
        c.if_(out_of_range, fail(c.enum(INT_ERROR, "range")))
    ]


def _parsed_int(c, value, pos):
    return c.new(PARSED_INT, value=value, pos=pos)


def _skip(c, pos):
    """The position after the whitespace from `pos` on (`skip_whitespace`)."""
    return c.call("rfc2822_skip_whitespace", c.p("input"), pos)


def _whitespace_after(c, after, variant):
    """Statements moving the position past the whitespace after it, which must hold one byte at least (jiff's
    `parse_whitespace` in the context `variant`'s error, its `WhitespaceAfterTime` otherwise); `after` names the
    i64 local the position is before."""
    return [
        c.let(after, _skip(c, c.v("pos"))),
        c.if_(c.eq(c.v(after), c.v("pos")), c.fail(variant)),
        c.set(c.v("pos"), c.v(after)),
    ]


# --- the parser's steps (jiff's private `DateTimeParser` methods) ---


@fn("rfc2822_skip_whitespace", [("input", TEXT), ("pos", "i64")], "i64", calls=["text_len", "text_byte"])
def rfc2822_skip_whitespace(c):
    """`skip_whitespace`: the position after the ASCII whitespace from `pos` on (whether there was any is the
    position's change)."""
    return c.seq(
        *_start(c),
        c.loop(
            "ws",
            c.if_(c.ge(c.v("pos"), c.v("len")), c.brk("ws")),
            c.let("b", _at(c, c.v("pos"))),
            c.if_(c.not_(_is_whitespace(c, lambda: c.v("b"))), c.brk("ws")),
            _bump(c),
        ),
        c.ret(c.v("pos")),
    )


@fn("rfc2822_parse_weekday", [("input", TEXT), ("pos", "i64")], PARSED_WEEKDAY, fallible=True, calls=PARSE_CALLS)
def rfc2822_parse_weekday(c):
    """`parse_weekday` (the input holds a byte at the position): none before a digit, else a weekday abbreviation
    (any case), whitespace, a comma and whitespace."""
    letters, names = _lowered(c, "l", 3)
    weekday = c.block(
        "weekday",
        *[
            c.if_(_letters_are(c, names, w[:3]), c.yield_("weekday", c.enum(WEEKDAY, w)))
            for w in ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
        ],
        c.fail("rfc2822_invalid_weekday", c.v("b0")),
    )
    short = c.new(SHORT_WEEKDAY, got_non_digit=c.v("b0"), len=c.wrap(_left(c), "i8"))
    return c.seq(
        *_start(c),
        c.let("b0", _at(c, c.v("pos"))),
        c.if_(
            _is_digit(c, lambda: c.v("b0")),
            c.ret(c.new(PARSED_WEEKDAY, weekday=c.none(O_WEEKDAY), pos=c.v("pos"))),
        ),
        c.if_(c.lt(_left(c), k64(c, 4)), c.fail("rfc2822_too_short_weekday", short)),
        *letters,
        c.let("wd", weekday),
        c.set(c.v("pos"), _skip(c, c.add(c.v("pos"), k64(c, 3)))),
        c.if_(c.eq(c.v("pos"), c.v("len")), c.fail("rfc2822_end_of_input_comma")),
        c.let("comma", _at(c, c.v("pos"))),
        c.if_(c.ne(c.v("comma"), byte(c, ",")), c.fail("rfc2822_unexpected_byte_comma", c.v("comma"))),
        c.ret(c.new(PARSED_WEEKDAY, weekday=c.some(O_WEEKDAY, c.v("wd")), pos=_skip(c, c.add(c.v("pos"), k64(c, 1))))),
    )


@fn("rfc2822_parse_day", [("input", TEXT), ("pos", "i64")], PARSED_INT, fallible=True, calls=PARSE_CALLS)
def rfc2822_parse_day(c):
    """`parse_day`: one digit, or two when the second byte is one, within 1 to 31, then whitespace."""
    second_is_digit = c.if_(
        c.ge(_left(c), k64(c, 2)), _is_digit(c, lambda: _at(c, c.add(c.v("pos"), k64(c, 1)))), _no(c)
    )
    return c.seq(
        *_start(c),
        c.if_(c.eq(c.v("pos"), c.v("len")), c.fail("rfc2822_end_of_input_day")),
        c.let("digits", k64(c, 1)),
        c.if_(second_is_digit, c.set(c.v("digits"), k64(c, 2))),
        c.let("day", k64(c, 0)),
        *_field(c, "day", lambda: c.v("pos"), lambda: c.v("digits"), 31, "rfc2822_parse_day", lo=1),
        c.set(c.v("pos"), c.add(c.v("pos"), c.v("digits"))),
        *_whitespace_after(c, "after", "rfc2822_whitespace_after_day"),
        c.ret(_parsed_int(c, c.v("day"), c.v("pos"))),
    )


@fn("rfc2822_parse_month", [("input", TEXT), ("pos", "i64")], PARSED_INT, fallible=True, calls=PARSE_CALLS)
def rfc2822_parse_month(c):
    """`parse_month`: a month abbreviation (any case), then whitespace."""
    letters, names = _lowered(c, "l", 3)
    month = c.block(
        "month",
        *[c.if_(_letters_are(c, names, m), c.yield_("month", k64(c, i + 1))) for i, m in enumerate(MONTHS)],
        c.fail("rfc2822_invalid_month"),
    )
    return c.seq(
        *_start(c),
        c.if_(c.eq(c.v("pos"), c.v("len")), c.fail("rfc2822_end_of_input_month")),
        c.if_(c.lt(_left(c), k64(c, 3)), c.fail("rfc2822_too_short_month", c.wrap(_left(c), "i8"))),
        *letters,
        c.let("month", month),
        _bump(c, 3),
        *_whitespace_after(c, "after", "rfc2822_whitespace_after_month"),
        c.ret(_parsed_int(c, c.v("month"), c.v("pos"))),
    )


@fn("rfc2822_parse_year", [("input", TEXT), ("pos", "i64")], PARSED_INT, fallible=True, calls=PARSE_CALLS)
def rfc2822_parse_year(c):
    """`parse_year`: two to four digits (two below 50 are 20xx, two or three otherwise 19xx), then whitespace."""
    at_digit = c.if_(
        c.lt(c.add(c.v("pos"), c.v("digits")), c.v("len")),
        _is_digit(c, lambda: _at(c, c.add(c.v("pos"), c.v("digits")))),
        _no(c),
    )
    two, three = c.eq(c.v("digits"), k64(c, 2)), c.eq(c.v("digits"), k64(c, 3))
    return c.seq(
        *_start(c),
        c.let("digits", k64(c, 0)),
        c.loop(
            "count",
            c.if_(c.gt(c.v("digits"), k64(c, 3)), c.brk("count")),
            c.if_(c.not_(at_digit), c.brk("count")),
            c.set(c.v("digits"), c.add(c.v("digits"), k64(c, 1))),
        ),
        c.if_(c.le(c.v("digits"), k64(c, 1)), c.fail("rfc2822_too_short_year", c.wrap(c.v("digits"), "i8"))),
        c.let("year", k64(c, 0)),
        # every byte is a digit: no error
        *_digits(c, "year", lambda: c.v("pos"), lambda: c.v("digits"), lambda payload: c.seq()),
        c.if_(
            c.and_(two, c.le(c.v("year"), k64(c, 49))),
            c.set(c.v("year"), c.add(c.v("year"), k64(c, 2000))),
            c.if_(c.or_(c.eq(c.v("digits"), k64(c, 2)), three), c.set(c.v("year"), c.add(c.v("year"), k64(c, 1900)))),
        ),
        c.set(c.v("pos"), c.add(c.v("pos"), c.v("digits"))),
        *_whitespace_after(c, "after", "rfc2822_whitespace_after_year"),
        c.ret(_parsed_int(c, c.v("year"), c.v("pos"))),
    )


def _two_digits(name, hi, end_variant, parse_variant):
    """`parse_hour`, `parse_minute`, `parse_second`: two digits within `0..=hi`."""

    @fn(name, [("input", TEXT), ("pos", "i64")], PARSED_INT, fallible=True, calls=["text_len", "text_byte"])
    def gen(c):
        return c.seq(
            *_start(c),
            c.if_(c.lt(_left(c), k64(c, 2)), c.fail(end_variant)),
            c.let("value", k64(c, 0)),
            *_field(c, "value", lambda: c.v("pos"), 2, hi, parse_variant),
            c.ret(_parsed_int(c, c.v("value"), c.add(c.v("pos"), k64(c, 2)))),
        )


_two_digits("rfc2822_parse_hour", 23, "rfc2822_end_of_input_hour", "rfc2822_parse_hour")
_two_digits("rfc2822_parse_minute", 59, "rfc2822_end_of_input_minute", "rfc2822_parse_minute")
# a leap second (60) is in range: `parse_datetime` reads it as 59
_two_digits("rfc2822_parse_second", 60, "rfc2822_end_of_input_second", "rfc2822_parse_second")


@fn(
    "rfc2822_parse_time_separator",
    [("input", TEXT), ("pos", "i64")],
    "i64",
    fallible=True,
    calls=["text_len", "text_byte"],
)
def rfc2822_parse_time_separator(c):
    """`parse_time_separator`: a `:`, the position after it."""
    return c.seq(
        *_start(c),
        c.if_(c.eq(c.v("pos"), c.v("len")), c.fail("rfc2822_end_of_input_time_separator")),
        c.let("b", _at(c, c.v("pos"))),
        c.if_(c.ne(c.v("b"), byte(c, ":")), c.fail("rfc2822_unexpected_byte_time_separator", c.v("b"))),
        c.ret(c.add(c.v("pos"), k64(c, 1))),
    )


@fn(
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
def rfc2822_parse_datetime(c):
    """`parse_datetime`: leading whitespace, an optional weekday, the date, the time (seconds optional), checked
    against the weekday unless the parser relaxes it."""
    v = c.v
    pos = lambda name: c.get(v(name), "pos")  # noqa: E731
    value = lambda name: c.get(v(name), "value")  # noqa: E731
    sep = lambda p: c.call("rfc2822_parse_time_separator", c.p("input"), p)  # noqa: E731
    step = lambda name, p: c.call(name, c.p("input"), p)  # noqa: E731
    at_colon = c.if_(c.lt(v("pos"), v("len")), c.eq(_at(c, v("pos")), byte(c, ":")), _no(c))
    seconds = c.seq(
        c.let("s", step("rfc2822_parse_second", _skip(c, sep(v("pos"))))),
        c.set(v("second"), value("s")),
        c.set(v("pos"), pos("s")),
        *_whitespace_after(c, "after", "rfc2822_whitespace_after_time"),
    )
    mz = lambda w: c.call("weekday_to_monday_zero", w)  # noqa: E731
    pair = c.new(WEEKDAY_PAIR, parsed=v("w"), from_date=c.call("date_weekday", v("date")))
    check = c.if_(
        c.and_(
            c.not_(c.get(c.p("parser"), "relaxed_weekday")), c.ne(mz(v("w")), mz(c.call("date_weekday", v("date"))))
        ),
        c.fail("rfc2822_inconsistent_weekday", pair),
    )
    time = c.new(
        TIME,
        hour=c.wrap(value("hour"), "i8"),
        minute=c.wrap(value("minute"), "i8"),
        second=c.wrap(v("second"), "i8"),
        subsec_nanosecond=k32(c, 0),
    )
    return c.seq(
        c.let("len", c.call("text_len", c.p("input"))),
        c.if_(c.eq(v("len"), k64(c, 0)), c.fail("rfc2822_empty")),
        c.let("pos", _skip(c, k64(c, 0))),
        c.if_(c.eq(v("pos"), v("len")), c.fail("rfc2822_empty_after_whitespace")),
        c.let("wd", step("rfc2822_parse_weekday", v("pos"))),
        c.let("day", step("rfc2822_parse_day", pos("wd"))),
        c.let("month", step("rfc2822_parse_month", pos("day"))),
        c.let("year", step("rfc2822_parse_year", pos("month"))),
        c.let("hour", step("rfc2822_parse_hour", pos("year"))),
        c.let("minute", step("rfc2822_parse_minute", _skip(c, sep(_skip(c, pos("hour")))))),
        c.set(v("pos"), _skip(c, pos("minute"))),
        c.let("second", k64(c, 0)),
        c.if_(
            at_colon,
            seconds,
            c.if_(c.eq(v("pos"), pos("minute")), c.fail("rfc2822_whitespace_after_time")),
        ),
        c.if_(c.eq(v("second"), k64(c, 60)), c.set(v("second"), k64(c, 59))),
        c.let(
            "date",
            c.call("date_new", c.wrap(value("year"), "i16"), c.wrap(value("month"), "i8"), c.wrap(value("day"), "i8")),
        ),
        c.match(c.get(v("wd"), "weekday"), [("some", check), ("none", c.seq())], bind="w"),
        c.ret(c.new(PARSED_DATETIME, datetime=c.new(DATETIME, date=v("date"), time=time), pos=v("pos"))),
    )


def _offset_of(c, seconds):
    return c.new(PARSED_OFFSET, offset=c.new(OFFSET, seconds=seconds), pos=c.v("pos"))


@fn(
    "rfc2822_parse_offset_obsolete",
    [("input", TEXT), ("pos", "i64")],
    PARSED_OFFSET,
    fallible=True,
    calls=["text_len", "text_byte"],
)
def rfc2822_parse_offset_obsolete(c):
    """`parse_offset_obsolete` (the position holds a byte that isn't whitespace): up to five bytes before
    whitespace, a zone name jiff knows, a military letter (all but `j`: UTC) or three or more letters (UTC)."""
    v = c.v
    names = ["l" + str(i) for i in range(5)]
    lowered = []
    for i, name in enumerate(names):
        lowered.append(c.let(name, k32(c, 0)))
        b = lambda i=i: _at(c, c.add(v("pos"), k64(c, i)))  # noqa: E731
        lowered.append(c.if_(c.gt(v("n"), k64(c, i)), c.set(v(name), _lower(c, b))))
    at_name = c.if_(
        c.lt(c.add(v("pos"), v("n")), v("len")),
        c.not_(_is_whitespace(c, lambda: _at(c, c.add(v("pos"), v("n"))))),
        _no(c),
    )
    known = [
        c.if_(
            c.and_(c.eq(v("n"), k64(c, len(word))), _letters_are(c, names, word)),
            c.ret(_offset_of(c, k32(c, hours * 3600))),
        )
        for word, hours in OBSOLETE
    ]
    military = c.and_(
        c.eq(v("n"), k64(c, 1)),
        c.or_(_in(c, lambda: v("l0"), "a", "i"), _in(c, lambda: v("l0"), "k", "z")),
    )
    letters = []
    for i, name in enumerate(names):
        letter = _in(c, lambda name=name: v(name), "a", "z")
        letters.append(c.if_(c.and_(c.gt(v("n"), k64(c, i)), c.not_(letter)), c.set(v("alpha"), _no(c))))
    return c.seq(
        *_start(c),
        c.let("n", k64(c, 0)),
        c.loop(
            "name",
            c.if_(c.gt(v("n"), k64(c, 4)), c.brk("name")),
            c.if_(c.not_(at_name), c.brk("name")),
            c.set(v("n"), c.add(v("n"), k64(c, 1))),
        ),
        *lowered,
        c.set(v("pos"), c.add(v("pos"), v("n"))),
        *known,
        c.if_(military, c.ret(_offset_of(c, k32(c, 0)))),
        c.let("alpha", _yes(c)),
        *letters,
        c.if_(c.and_(c.ge(v("n"), k64(c, 3)), v("alpha")), c.ret(_offset_of(c, k32(c, 0)))),
        c.fail("rfc2822_invalid_obsolete_offset"),
    )


@fn(
    "rfc2822_parse_offset",
    [("input", TEXT), ("pos", "i64")],
    PARSED_OFFSET,
    fallible=True,
    calls=["text_len", "text_byte", "rfc2822_parse_offset_obsolete"],
)
def rfc2822_parse_offset(c):
    """`parse_offset`: a sign and four digits (hours within 25, minutes within 59), or an obsolete zone name."""
    v = c.v
    seconds = c.add(c.mul(v("hh"), k64(c, 3600)), c.mul(v("mm"), k64(c, 60)))
    return c.seq(
        *_start(c),
        c.if_(c.eq(v("pos"), v("len")), c.fail("rfc2822_end_of_input_offset")),
        c.let("b", _at(c, v("pos"))),
        c.let("sign", k64(c, 1)),
        c.if_(
            c.eq(v("b"), byte(c, "-")),
            c.set(v("sign"), k64(c, -1)),
            c.if_(
                c.ne(v("b"), byte(c, "+")),
                c.ret(c.call("rfc2822_parse_offset_obsolete", c.p("input"), v("pos"))),
            ),
        ),
        _bump(c),
        c.if_(c.lt(_left(c), k64(c, 4)), c.fail("rfc2822_too_short_offset")),
        c.let("hh", k64(c, 0)),
        *_field(c, "hh", lambda: v("pos"), 2, 25, "rfc2822_parse_offset_hour"),
        c.let("mm", k64(c, 0)),
        *_field(c, "mm", lambda: c.add(v("pos"), k64(c, 2)), 2, 59, "rfc2822_parse_offset_minute"),
        _bump(c, 4),
        c.ret(_offset_of(c, c.wrap(c.mul(v("sign"), seconds), "i32"))),
    )


@fn("rfc2822_skip_comment", [("input", TEXT), ("pos", "i64")], "i64", fallible=True, calls=PARSE_CALLS)
def rfc2822_skip_comment(c):
    """`skip_comment`: a parenthesized comment (nested, `\\` escaping the next byte) and the whitespace after it,
    if one starts at the position."""
    v = c.v
    opens = c.if_(c.lt(v("pos"), v("len")), c.eq(_at(c, v("pos")), byte(c, "(")), _no(c))
    step = c.if_(
        v("escape"),
        c.set(v("escape"), _no(c)),
        c.if_(
            c.eq(v("b"), byte(c, "\\")),
            c.set(v("escape"), _yes(c)),
            c.if_(
                c.eq(v("b"), byte(c, ")")),
                c.seq(
                    c.set(v("depth"), c.sub(v("depth"), k64(c, 1))),
                    c.if_(c.eq(v("depth"), k64(c, 0)), c.brk("comment")),
                ),
                c.if_(
                    c.eq(v("b"), byte(c, "(")),
                    c.seq(
                        c.if_(c.eq(v("depth"), k64(c, DEPTH_MAX)), c.fail("rfc2822_comment_too_many_nested_parens")),
                        c.set(v("depth"), c.add(v("depth"), k64(c, 1))),
                    ),
                ),
            ),
        ),
    )
    return c.seq(
        *_start(c),
        c.if_(c.not_(opens), c.ret(v("pos"))),
        _bump(c),
        c.let("depth", k64(c, 1)),
        c.let("escape", _no(c)),
        c.loop(
            "comment",
            c.if_(c.ge(v("pos"), v("len")), c.brk("comment")),
            c.let("b", _at(c, v("pos"))),
            _bump(c),
            step,
        ),
        c.if_(c.gt(v("depth"), k64(c, 0)), c.fail("rfc2822_comment_opening_paren_without_close")),
        c.ret(_skip(c, v("pos"))),
    )


@fn(
    "rfc2822_parse_datetime_offset",
    [("parser", PARSER), ("input", TEXT)],
    PARSED_DATETIME_OFFSET,
    fallible=True,
    calls=[
        "text_len",
        "rfc2822_skip_whitespace",
        "rfc2822_parse_datetime",
        "rfc2822_parse_offset",
        "rfc2822_skip_comment",
    ],
)
def rfc2822_parse_datetime_offset(c):
    """`parse_datetime_offset`: the datetime, the offset, whitespace and a comment."""
    v = c.v
    return c.seq(
        c.let("len", c.call("text_len", c.p("input"))),
        c.let("dt", c.call("rfc2822_parse_datetime", c.p("parser"), c.p("input"))),
        c.let("off", c.call("rfc2822_parse_offset", c.p("input"), c.get(v("dt"), "pos"))),
        c.let("pos", _skip(c, c.get(v("off"), "pos"))),
        c.if_(c.lt(v("pos"), v("len")), c.set(v("pos"), c.call("rfc2822_skip_comment", c.p("input"), v("pos")))),
        c.ret(
            c.new(
                PARSED_DATETIME_OFFSET,
                datetime=c.get(v("dt"), "datetime"),
                offset=c.get(v("off"), "offset"),
                pos=v("pos"),
            )
        ),
    )


# --- the parser (jiff's `DateTimeParser`) ---


@fn("rfc2822_parser_new", [], PARSER)
def rfc2822_parser_new(c):
    return c.ret(c.new(PARSER, relaxed_weekday=_no(c)))


@fn("rfc2822_parser_relaxed_weekday", [("parser", PARSER), ("yes", "bool")], PARSER)
def rfc2822_parser_relaxed_weekday(c):
    """Whether a weekday inconsistent with the date is accepted."""
    return c.ret(c.new(PARSER, relaxed_weekday=c.p("yes")))


def _into_full(c):
    """The unparsed input after the parsed value is an error (`Parsed::into_full`)."""
    left = c.sub(c.call("text_len", c.p("input")), c.get(c.v("r"), "pos"))
    return c.if_(c.ne(left, k64(c, 0)), c.fail("fmt_into_full", left))


@fn(
    "rfc2822_parser_parse_zoned",
    [("parser", PARSER), ("input", TEXT)],
    ZONED,
    fallible=True,
    calls=["text_len", "rfc2822_parse_datetime_offset", "offset_to_timestamp", "timestamp_to_zoned", "time_zone_fixed"],
)
def rfc2822_parser_parse_zoned(c):
    """`DateTimeParser::parse_zoned`: the zoned datetime in the fixed zone of the parsed offset."""
    r = lambda f: c.get(c.v("r"), f)  # noqa: E731
    return c.seq(
        c.let("r", c.call("rfc2822_parse_datetime_offset", c.p("parser"), c.p("input"))),
        c.let("ts", c.call("offset_to_timestamp", r("offset"), r("datetime"))),
        c.let("zdt", c.call("timestamp_to_zoned", c.v("ts"), c.call("time_zone_fixed", r("offset")))),
        _into_full(c),
        c.ret(c.v("zdt")),
    )


@fn(
    "rfc2822_parser_parse_timestamp",
    [("parser", PARSER), ("input", TEXT)],
    TS,
    fallible=True,
    calls=["text_len", "rfc2822_parse_datetime_offset", "offset_to_timestamp"],
)
def rfc2822_parser_parse_timestamp(c):
    """`DateTimeParser::parse_timestamp`."""
    r = lambda f: c.get(c.v("r"), f)  # noqa: E731
    return c.seq(
        c.let("r", c.call("rfc2822_parse_datetime_offset", c.p("parser"), c.p("input"))),
        c.let("ts", c.call("offset_to_timestamp", r("offset"), r("datetime"))),
        _into_full(c),
        c.ret(c.v("ts")),
    )


@fn(
    "rfc2822_parse", [("input", TEXT)], ZONED, fallible=True, calls=["rfc2822_parser_new", "rfc2822_parser_parse_zoned"]
)
def rfc2822_parse(c):
    """The module's `parse`: the default parser's `parse_zoned`."""
    return c.ret(c.call("rfc2822_parser_parse_zoned", c.call("rfc2822_parser_new"), c.p("input")))


# --- the printer (jiff's `DateTimePrinter`) ---

PRINT_CALLS = ["sink_push", "sink_len", "text_print_int", "date_weekday"]


def _print_int(c, value, width):
    """The statement printing the int `value` zero-padded to `width` digits."""
    return c.seq(c.call("text_print_int", c.wrap(value, "i64"), k8(c, width), c.p("w")), c.seq())


def _print_str(c, s):
    return c.seq(*[push(c, "w", ch) for ch in s])


def _print_civil(c, day_width):
    """The statements printing the datetime parameter's weekday, day (`day_width` digits at least), month, year
    and time and the space after them; a negative year is an error."""
    dt = lambda *f: c.get(c.p("datetime"), *f)  # noqa: E731
    weekday = c.match(c.call("date_weekday", dt("date")), [(w, _print_str(c, w[:3].capitalize())) for w in WEEKDAYS])
    month = [
        c.if_(c.eq(dt("date", "month"), k8(c, i + 1)), _print_str(c, m.capitalize())) for i, m in enumerate(MONTHS)
    ]
    return [
        c.if_(c.lt(dt("date", "year"), c.k(0, "i16")), c.fail("rfc2822_negative_year")),
        weekday,
        _print_str(c, ", "),
        _print_int(c, dt("date", "day"), day_width),
        push(c, "w", " "),
        *month,
        push(c, "w", " "),
        _print_int(c, dt("date", "year"), 4),
        push(c, "w", " "),
        _print_int(c, dt("time", "hour"), 2),
        push(c, "w", ":"),
        _print_int(c, dt("time", "minute"), 2),
        push(c, "w", ":"),
        _print_int(c, dt("time", "second"), 2),
        push(c, "w", " "),
    ]


@fn(
    "rfc2822_print_civil_with_offset",
    [("datetime", DATETIME), ("offset", O_OFFSET), ("w", SINK)],
    "i64",
    fallible=True,
    calls=PRINT_CALLS,
)
def rfc2822_print_civil_with_offset(c):
    """`print_civil_with_offset`: the datetime, then the offset's sign and its hours and minutes rounded to the
    nearest minute (`Offset::round_to_nearest_minute`, clamped to 25:59), or `-0000` without one."""
    v = c.v
    round_up = c.if_(
        c.eq(v("m"), k64(c, 59)),
        c.seq(
            c.set(v("h"), c.add(v("h"), k64(c, 1))),
            c.set(v("m"), k64(c, 0)),
            c.if_(c.gt(v("h"), k64(c, 25)), c.seq(c.set(v("h"), k64(c, 25)), c.set(v("m"), k64(c, 59)))),
        ),
        c.set(v("m"), c.add(v("m"), k64(c, 1))),
    )
    with_offset = c.seq(
        c.let("s", c.wrap(c.get(v("o"), "seconds"), "i64")),
        c.if_(c.lt(v("s"), k64(c, 0)), push(c, "w", "-"), push(c, "w", "+")),
        c.let("total", c.if_(c.lt(v("s"), k64(c, 0)), c.neg(v("s")), v("s"))),
        c.let("h", c.div(v("total"), k64(c, 3600))),
        c.let("m", c.rem(c.div(v("total"), k64(c, 60)), k64(c, 60))),
        c.if_(c.ge(c.rem(v("total"), k64(c, 60)), k64(c, 30)), round_up),
        _print_int(c, v("h"), 2),
        _print_int(c, v("m"), 2),
    )
    return c.seq(
        *_print_civil(c, 1),
        c.match(c.p("offset"), [("some", with_offset), ("none", _print_str(c, "-0000"))], bind="o"),
        done(c, "w"),
    )


@fn("rfc2822_print_civil_always_utc", [("datetime", DATETIME), ("w", SINK)], "i64", fallible=True, calls=PRINT_CALLS)
def rfc2822_print_civil_always_utc(c):
    """`print_civil_always_utc` (RFC 9110): the datetime (the day two digits), then `GMT`."""
    return c.seq(*_print_civil(c, 2), _print_str(c, "GMT"), done(c, "w"))


@fn(
    "rfc2822_printer_print_zoned",
    [("zoned", ZONED), ("w", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_with_offset"],
)
def rfc2822_printer_print_zoned(c):
    """`DateTimePrinter::print_zoned` (and `zoned_to_string`): the zoned datetime's civil datetime and offset."""
    z = lambda f: c.get(c.p("zoned"), f)  # noqa: E731
    return c.ret(c.call("rfc2822_print_civil_with_offset", z("datetime"), c.some(O_OFFSET, z("offset")), c.p("w")))


@fn(
    "rfc2822_printer_print_timestamp",
    [("timestamp", TS), ("w", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_with_offset", "offset_to_datetime", "offset_utc"],
)
def rfc2822_printer_print_timestamp(c):
    """`DateTimePrinter::print_timestamp` (and `timestamp_to_string`): the civil datetime in UTC and `-0000` (no
    offset is known)."""
    dt = c.call("offset_to_datetime", c.call("offset_utc"), c.p("timestamp"))
    return c.ret(c.call("rfc2822_print_civil_with_offset", dt, c.none(O_OFFSET), c.p("w")))


@fn(
    "rfc2822_printer_print_timestamp_rfc9110",
    [("timestamp", TS), ("w", SINK)],
    "i64",
    fallible=True,
    calls=["rfc2822_print_civil_always_utc", "offset_to_datetime", "offset_utc"],
)
def rfc2822_printer_print_timestamp_rfc9110(c):
    """`DateTimePrinter::print_timestamp_rfc9110` (and `timestamp_to_rfc9110_string`): RFC 9110's form."""
    dt = c.call("offset_to_datetime", c.call("offset_utc"), c.p("timestamp"))
    return c.ret(c.call("rfc2822_print_civil_always_utc", dt, c.p("w")))


@fn("rfc2822_to_string", [("zoned", ZONED), ("w", SINK)], "i64", fallible=True, calls=["rfc2822_printer_print_zoned"])
def rfc2822_to_string(c):
    """The module's `to_string`: the default printer's `print_zoned`."""
    return c.ret(c.call("rfc2822_printer_print_zoned", c.p("zoned"), c.p("w")))


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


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
]
for _s in PARSE_OK + PARSE_ERR:
    case("rfc2822_parser_parse_zoned", STRICT, _s)
    case("rfc2822_parser_parse_timestamp", STRICT, _s)
for _s in PARSE_OK[:12] + PARSE_ERR[80:]:
    case("rfc2822_parse", _s)
# a relaxed parser takes an inconsistent weekday (any other error stays)
for _s in [BASE, "Thu, 10 Jan 2024 05:34:45 -0500", "Sun, 10 Jan 2024 05:34 EST", "Mon, 29 Feb 2023 05:34:45 -0500"]:
    case("rfc2822_parser_parse_zoned", RELAXED, _s)
    case("rfc2822_parser_parse_timestamp", RELAXED, _s)


def _offsets():
    """Offsets of the rounding paths: whole minutes, seconds below and at 30, 59 minutes rounding to the hour, the
    limit clamped to 25:59, negative ones (a negative offset rounding to zero keeps its `-`)."""
    out = [0, 3600, -18000, 19800, 5 * 3600 + 30 * 60 + 29, 5 * 3600 + 30 * 60 + 30, 5 * 3600 + 59 * 60 + 30]
    out += [-(5 * 3600 + 59 * 60 + 30), 59, -59, 29, -29, 30, -30, 25 * 3600 + 59 * 60 + 29]
    return out + [OFFSET_TOTAL_SECONDS_MAX, -OFFSET_TOTAL_SECONDS_MAX, 25 * 3600 + 59 * 60]


YEAR0 = -62167219200
STAMPS = [
    _ts(0),
    _ts(_utc(2024, 7, 13, 15, 9, 59), 789_000_000),
    _ts(_utc(2024, 1, 10, 5, 34, 45)),
    _ts(_utc(2024, 2, 9, 0, 0, 0)),
    _ts(_utc(1999, 12, 31, 23, 59, 59)),
    _ts(YEAR0),
    _ts(YEAR0 - 1),
    _ts(YEAR0 - 86400 * 400),
    _ts(UNIX_EPOCH_SECONDS_MIN),
    _ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999),
    _ts(-1, -1),
]
for _i in range(12):
    STAMPS.append(_ts(_utc(2023, _i + 1, 1 + 2 * _i, _i, 5 * _i, _i)))
for _i in range(7):
    STAMPS.append(_ts(_utc(2025, 3, 2 + _i, 23, 59, 59)))
for _t in STAMPS:
    case("rfc2822_printer_print_timestamp", _t)
    case("rfc2822_printer_print_timestamp_rfc9110", _t)
for _o in _offsets():
    for _t in [STAMPS[1], STAMPS[5], STAMPS[8], STAMPS[9]]:
        case("rfc2822_printer_print_zoned", zoned(_t, fixed(_o) if _o != 0 else UTC))
for _tz in [NY, LORD_HOWE, EST]:
    for _t in STAMPS[:5] + STAMPS[11:14]:
        case("rfc2822_printer_print_zoned", zoned(_t, _tz))
for _t in STAMPS[:5]:
    case("rfc2822_to_string", zoned(_t, NY))
case("rfc2822_to_string", zoned(_ts(YEAR0 - 1), UTC))
case("rfc2822_to_string", zoned(_ts(YEAR0), fixed(-60)))
case("rfc2822_to_string", zoned(_ts(YEAR0 + 59), fixed(-60)))
case("rfc2822_to_string", zoned(_ts(UNIX_EPOCH_SECONDS_MIN), fixed(OFFSET_TOTAL_SECONDS_MAX)))

# --- the oracle (oracle.py) ---

_R = "jiff::fmt::rfc2822::"
_PRINT = "{{{{ let mut s = String::new(); " + _R + "DateTimePrinter::new().{0}(&{1}, &mut s).map(|_| s) }}}}"

ORACLE = {
    "rfc2822_parser_new": "RpOut(" + _R + "DateTimeParser::new())",
    "rfc2822_parser_relaxed_weekday": "RpOut({RP0}.relaxed_weekday({a1}))",
    "rfc2822_parser_parse_zoned": "rfc2822_zoned({RP0}.parse_zoned({a1}))",
    "rfc2822_parser_parse_timestamp": "{RP0}.parse_timestamp({a1})",
    "rfc2822_parse": "rfc2822_zoned(" + _R + "parse({a0}))",
    "rfc2822_printer_print_zoned": _PRINT.format("print_zoned", "{ZD0}"),
    "rfc2822_printer_print_timestamp": _PRINT.format("print_timestamp", "{T0}"),
    "rfc2822_printer_print_timestamp_rfc9110": _PRINT.format("print_timestamp_rfc9110", "{T0}"),
    "rfc2822_to_string": _R + "to_string(&{ZD0})",
}

ORACLE_ARGS = {
    PARSER: (
        "RP",
        lambda p: _R + "DateTimeParser::new().relaxed_weekday(" + ("true" if p["relaxed_weekday"] else "false") + ")",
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
}
_WEEKDAY_START = "expected day at beginning of RFC 2822 datetime since first non-whitespace byte, `"
_SIMPLE_ESCAPES = {"t": 9, "n": 10, "r": 13, "'": 39, '"': 34, "\\": 92, "0": 0}


def _unescape(text):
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


def _byte_of(text):
    (b,) = _unescape(text)
    return b


def _int_error(text):
    if text.startswith("invalid digit, expected 0-9 but got "):
        return {"invalid_digit": _byte_of(text[len("invalid digit, expected 0-9 but got ") :])}
    assert "is not in the required range" in text, text
    return "range"


_INTO_FULL_PREFIX = "parsed value '"
_INTO_FULL_MIDDLE = "', but unparsed input \""
_INTO_FULL_END = '" remains (expected no unparsed input)'


def oracle_error(text):
    """The `[variant, payload]` of an RFC 2822 error's text, or None for another error's."""
    from .oracle import error_of

    if text.startswith(_INTO_FULL_PREFIX) and text.endswith(_INTO_FULL_END):
        unparsed = text[text.index(_INTO_FULL_MIDDLE) + len(_INTO_FULL_MIDDLE) : -len(_INTO_FULL_END)]
        return ["fmt_into_full", len(_unescape(unparsed))]
    prefixes = [p for p in _FAILED if text.startswith(p)]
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
            return [variant, _int_error(text[len(prefix) :])]
    if text.startswith(_WEEKDAY_START):
        first, rest = text[len(_WEEKDAY_START) :].split("`, is not a digit, but ", 1)
        if rest.startswith("given string is too short (length is "):
            n = int(rest[len("given string is too short (length is ") : -1])
            return ["rfc2822_too_short_weekday", {"got_non_digit": _byte_of(first), "len": n}]
        assert rest == "did not recognize a valid weekday abbreviation", rest
        return ["rfc2822_invalid_weekday", _byte_of(first)]
    found = _fixed_payload(text)
    if found is not None:
        return found
    # an error of another area inside the parse (`Offset::to_timestamp`)
    return error_of(text)


def _fixed_payload(text):
    """The errors with a payload in their text (but the weekday's and the int fields')."""
    m = _between(text, "found parsed weekday of `", "`, but parsed datetime has weekday `", "`")
    if m is not None:
        return ["rfc2822_inconsistent_weekday", {"parsed": m[0].lower(), "from_date": m[1].lower()}]
    m = _between(text, "expected abbreviated month name, but remaining input is too short (remaining bytes is ", ")")
    if m is not None:
        return ["rfc2822_too_short_month", int(m[0])]
    m = _between(text, "expected at least two ASCII digits for parsing a year, but only found ", "")
    if m is not None:
        return ["rfc2822_too_short_year", int(m[0])]
    m = _between(text, "expected comma after parsed weekday in RFC 2822 datetime, but found `", "` instead")
    if m is not None:
        return ["rfc2822_unexpected_byte_comma", _byte_of(m[0])]
    m = _between(text, "expected time separator of `:`, but found `", "`")
    if m is not None:
        return ["rfc2822_unexpected_byte_time_separator", _byte_of(m[0])]
    return None


def _between(text, *parts):
    """The fields of `text` between the literal `parts` (the first its prefix, the last its suffix), or None."""
    if not text.startswith(parts[0]) or not text.endswith(parts[-1]):
        return None
    rest = text[len(parts[0]) : len(text) - len(parts[-1])]
    fields = []
    for sep in parts[1:-1]:
        if sep not in rest:
            return None
        field, rest = rest.split(sep, 1)
        fields.append(field)
    return fields + [rest]
