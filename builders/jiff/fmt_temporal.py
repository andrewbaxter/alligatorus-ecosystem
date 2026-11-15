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
from .duration import SD, sd
from .fmt_util import NONE, O_PRECISION, some
from .offset import OFFSET
from .span import SPAN, span
from .spec import OFFSET_TOTAL_SECONDS_MAX, UNIX_EPOCH_SECONDS_MAX, UNIX_EPOCH_SECONDS_MIN, Case, enum, error, fn
from .spec import option, struct
from .text import SINK, TEXT, byte, done, k64, push
from .time import _jiff_time, dt
from .time import time as civil_time
from .timestamp import TS, ts
from .tz import TIME_ZONE, UNKNOWN, UTC, fixed, off, posix, tzif
from .tzdb import BUNDLED, DATABASE
from .tzdb import NONE as DB_NONE
from .zoned import NY, ZONED, zoned

PRINTER = struct("datetime_printer", ("lowercase", "bool"), ("separator", "i8"), ("precision", O_PRECISION))
SPAN_PRINTER = struct("span_printer", ("lowercase", "bool"))

NUMERIC_OFFSET = struct("pieces_numeric_offset", ("offset", OFFSET), ("is_negative", "bool"))
PIECES_OFFSET = enum("pieces_offset", "zulu", ("numeric", NUMERIC_OFFSET))
ANNOTATION_KIND = enum("time_zone_annotation_kind", ("named", TEXT), ("offset", OFFSET))
ANNOTATION = struct("time_zone_annotation", ("kind", ANNOTATION_KIND), ("critical", "bool"))
O_TIME, O_PIECES_OFFSET, O_ANNOTATION = option(TIME), option(PIECES_OFFSET), option(ANNOTATION)
PIECES = struct(
    "pieces", ("date", DATE), ("time", O_TIME), ("offset", O_PIECES_OFFSET), ("time_zone_annotation", O_ANNOTATION)
)
O_OFFSET, O_TIME_ZONE = option(OFFSET), option(TIME_ZONE)

# jiff's `separator` panics for a byte that isn't ASCII
error("datetime_printer_separator_not_ascii")
# a time zone without an IANA name that is no fixed offset and no POSIX zone (an unnamed TZif zone: tz.py) can't be
# printed (jiff's `PrintTimeZoneFailure`)
error("datetime_printer_time_zone_unnamed")


def k8(c, n):
    return c.k(n, "i8")


def k32(c, n):
    return c.k(n, "i32")


def _print(c, name, *args):
    """The statement calling the printer `name` with `args` and the sink `w`."""
    return c.seq(c.call(name, *args, c.p("w")), c.seq())


def _int(c, n, width):
    """The statement printing the int `n` zero-padded to `width` digits (`write_int_pad<width>`, `write_int`)."""
    return _print(c, "text_print_int", c.wrap(n, "i64"), k8(c, width))


def _text(c, value):
    return _print(c, "text_print", c.text_k(value))


def _lower(c, lowercase, ch):
    """The statement printing the ASCII letter `ch`, lowercased when `lowercase()` (a thunk) holds."""
    return push(c, "w", c.if_(lowercase(), byte(c, ch.lower()), byte(c, ch)))


def _printer_lower(c):
    return c.get(c.p("printer"), "lowercase")


def _magnitude(c, x):
    """`x()` (a thunk, an int of at most 32 bits) as a non-negative i64."""
    return c.if_(c.lt(c.wrap(x(), "i64"), k64(c, 0)), c.neg(c.wrap(x(), "i64")), c.wrap(x(), "i64"))


def _year(c, year):
    """Statements printing a year as Temporal does: `-00` before a negative one, its magnitude in four digits."""
    return [c.if_(c.lt(year(), c.k(0, "i16")), _text(c, "-00")), _int(c, _magnitude(c, year), 4)]


# --- printers ---


@fn("datetime_printer_new", [], PRINTER)
def datetime_printer_new(c):
    return c.ret(c.new(PRINTER, lowercase=c.k(False, "bool"), separator=k8(c, ord("T")), precision=c.none(O_PRECISION)))


def _printer(c, **set_):
    fields = {n: (lambda n=n: c.get(c.p("printer"), n)) for n in ["lowercase", "separator", "precision"]}
    fields.update(set_)
    return c.new(PRINTER, **{n: f() for n, f in fields.items()})


@fn("datetime_printer_lowercase", [("printer", PRINTER), ("yes", "bool")], PRINTER)
def datetime_printer_lowercase(c):
    return c.ret(_printer(c, lowercase=lambda: c.p("yes")))


@fn("datetime_printer_separator", [("printer", PRINTER), ("ascii_char", "i32")], PRINTER, fallible=True)
def datetime_printer_separator(c):
    ch = lambda: c.p("ascii_char")  # noqa: E731
    return c.seq(
        c.if_(c.or_(c.lt(ch(), k32(c, 0)), c.gt(ch(), k32(c, 127))), c.fail("datetime_printer_separator_not_ascii")),
        c.ret(_printer(c, separator=lambda: c.wrap(ch(), "i8"))),
    )


@fn("datetime_printer_precision", [("printer", PRINTER), ("precision", O_PRECISION)], PRINTER, fallible=True)
def datetime_printer_precision(c):
    given = c.seq(c.let("p64", c.wrap(c.v("p"), "i64")), c.check("p64", "fmt_precision"))
    return c.seq(
        c.match(c.p("precision"), [("some", given), ("none", c.seq())], bind="p"),
        c.ret(_printer(c, precision=lambda: c.p("precision"))),
    )


@fn(
    "date_to_string",
    [("date", DATE), ("w", SINK)],
    "i64",
    calls=["text_print", "text_print_int", "sink_push", "sink_len"],
)
def date_to_string(c):
    """`Date`'s `Display` (the printer's `print_date`, which no option changes)."""
    return _dated(c, "date", lambda d: [_int(c, d("month")(), 2), push(c, "w", "-"), _int(c, d("day")(), 2)])


def _dated(c, param, rest):
    """A printed date's body: the year of the parameter `param`, `-`, then the statements `rest(field)` print
    (`field(name)` a thunk of a field of the parameter)."""
    d = lambda f: lambda: c.get(c.p(param), f)  # noqa: E731
    return c.seq(*_year(c, d("year")), push(c, "w", "-"), *rest(d), done(c, "w"))


@fn(
    "iso_week_date_to_string",
    [("iso_week_date", ISO_WEEK_DATE), ("w", SINK)],
    "i64",
    calls=["text_print", "text_print_int", "weekday_to_monday_one", "sink_push", "sink_len"],
)
def iso_week_date_to_string(c):
    """`ISOWeekDate`'s `Display` (the default printer's `print_iso_week_date`)."""
    weekday = lambda d: c.call("weekday_to_monday_one", d("weekday")())  # noqa: E731
    return _dated(
        c,
        "iso_week_date",
        lambda d: [push(c, "w", "W"), _int(c, d("week")(), 2), push(c, "w", "-"), _int(c, weekday(d), 1)],
    )


@fn(
    "datetime_printer_date_to_string",
    [("printer", PRINTER), ("date", DATE), ("w", SINK)],
    "i64",
    calls=["date_to_string"],
)
def datetime_printer_date_to_string(c):
    return c.ret(c.call("date_to_string", c.p("date"), c.p("w")))


@fn(
    "datetime_printer_time_to_string",
    [("printer", PRINTER), ("time", TIME), ("w", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_len"],
)
def datetime_printer_time_to_string(c):
    t = lambda f: c.get(c.p("time"), f)  # noqa: E731
    precision = lambda: c.get(c.p("printer"), "precision")  # noqa: E731
    fraction = c.match(
        precision(),
        [("some", c.gt(c.v("p"), c.k(0, "i16"))), ("none", c.ne(t("subsec_nanosecond"), k32(c, 0)))],
        bind="p",
    )
    return c.seq(
        _int(c, t("hour"), 2),
        push(c, "w", ":"),
        _int(c, t("minute"), 2),
        push(c, "w", ":"),
        _int(c, t("second"), 2),
        c.if_(fraction, c.seq(push(c, "w", "."), _print(c, "fraction_print", precision(), t("subsec_nanosecond")))),
        done(c, "w"),
    )


@fn(
    "datetime_printer_datetime_to_string",
    [("printer", PRINTER), ("datetime", DATETIME), ("w", SINK)],
    "i64",
    calls=["date_to_string", "datetime_printer_time_to_string", "sink_push", "sink_len"],
)
def datetime_printer_datetime_to_string(c):
    sep = lambda: c.v("sep")  # noqa: E731
    upper = c.and_(c.ge(sep(), k32(c, ord("A"))), c.le(sep(), k32(c, ord("Z"))))
    return c.seq(
        _print(c, "date_to_string", c.get(c.p("datetime"), "date")),
        c.let("sep", c.wrap(c.get(c.p("printer"), "separator"), "i32")),
        c.if_(c.and_(_printer_lower(c), upper), c.set(sep(), c.add(sep(), k32(c, 32)))),
        push(c, "w", sep()),
        _print(c, "datetime_printer_time_to_string", c.p("printer"), c.get(c.p("datetime"), "time")),
        done(c, "w"),
    )


@fn(
    "offset_print_rounded",
    [("offset", OFFSET), ("w", SINK)],
    "i64",
    calls=["offset_round_to_nearest_minute", "text_print_int", "sink_push", "sink_len"],
)
def offset_print_rounded(c):
    """jiff's `print_offset_rounded`: `+hh:mm` (`-` for a negative offset), rounded to the nearest minute."""
    hm = lambda f: c.get(c.v("hm"), f)  # noqa: E731
    return c.seq(
        c.if_(c.lt(c.get(c.p("offset"), "seconds"), k32(c, 0)), push(c, "w", "-"), push(c, "w", "+")),
        c.let("hm", c.call("offset_round_to_nearest_minute", c.p("offset"))),
        _int(c, hm("hours"), 2),
        push(c, "w", ":"),
        _int(c, hm("minutes"), 2),
        done(c, "w"),
    )


@fn(
    "offset_print_full_precision",
    [("offset", OFFSET), ("w", SINK)],
    "i64",
    calls=["text_print_int", "sink_push", "sink_len"],
)
def offset_print_full_precision(c):
    """jiff's `print_offset_full_precision`: `+hh:mm`, then `:ss` when the seconds aren't zero."""
    s = lambda: c.wrap(c.get(c.p("offset"), "seconds"), "i64")  # noqa: E731
    mag = lambda x: c.if_(c.lt(x(), k64(c, 0)), c.neg(x()), x())  # noqa: E731
    return c.seq(
        c.if_(c.lt(s(), k64(c, 0)), push(c, "w", "-"), push(c, "w", "+")),
        _int(c, mag(lambda: c.div(s(), k64(c, 3600))), 2),
        push(c, "w", ":"),
        _int(c, mag(lambda: c.rem(c.div(s(), k64(c, 60)), k64(c, 60))), 2),
        c.let("sec", mag(lambda: c.rem(s(), k64(c, 60)))),
        c.if_(c.gt(c.v("sec"), k64(c, 0)), c.seq(push(c, "w", ":"), _int(c, c.v("sec"), 2))),
        done(c, "w"),
    )


@fn(
    "datetime_printer_timestamp_to_string",
    [("printer", PRINTER), ("timestamp", TS), ("w", SINK)],
    "i64",
    calls=["offset_to_datetime", "datetime_printer_datetime_to_string", "sink_push", "sink_len"],
)
def datetime_printer_timestamp_to_string(c):
    utc = c.new(OFFSET, seconds=k32(c, 0))
    return c.seq(
        c.let("dt", c.call("offset_to_datetime", utc, c.p("timestamp"))),
        _print(c, "datetime_printer_datetime_to_string", c.p("printer"), c.v("dt")),
        _lower(c, lambda: _printer_lower(c), "Z"),
        done(c, "w"),
    )


@fn(
    "datetime_printer_timestamp_with_offset_to_string",
    [("printer", PRINTER), ("timestamp", TS), ("offset", OFFSET), ("w", SINK)],
    "i64",
    calls=["offset_to_datetime", "datetime_printer_datetime_to_string", "offset_print_rounded"],
)
def datetime_printer_timestamp_with_offset_to_string(c):
    return c.seq(
        c.let("dt", c.call("offset_to_datetime", c.p("offset"), c.p("timestamp"))),
        _print(c, "datetime_printer_datetime_to_string", c.p("printer"), c.v("dt")),
        c.ret(c.call("offset_print_rounded", c.p("offset"), c.p("w"))),
    )


@fn(
    "datetime_printer_zoned_to_string",
    [("printer", PRINTER), ("zoned", ZONED), ("w", SINK)],
    "i64",
    calls=[
        "datetime_printer_datetime_to_string",
        "time_zone_is_unknown",
        "time_zone_iana_name",
        "text_print",
        "offset_print_rounded",
        "sink_push",
        "sink_len",
    ],
)
def datetime_printer_zoned_to_string(c):
    z = lambda f: c.get(c.p("zoned"), f)  # noqa: E731
    annotated = c.seq(
        _print(c, "offset_print_rounded", z("offset")),
        push(c, "w", "["),
        c.match(
            c.call("time_zone_iana_name", z("time_zone")),
            [("some", _print(c, "text_print", c.v("name"))), ("none", _print(c, "offset_print_rounded", z("offset")))],
            bind="name",
        ),
        push(c, "w", "]"),
    )
    return c.seq(
        _print(c, "datetime_printer_datetime_to_string", c.p("printer"), z("datetime")),
        c.if_(c.call("time_zone_is_unknown", z("time_zone")), _text(c, "Z[Etc/Unknown]"), annotated),
        done(c, "w"),
    )


@fn(
    "datetime_printer_time_zone_to_string",
    [("printer", PRINTER), ("tz", TIME_ZONE), ("w", SINK)],
    "i64",
    fallible=True,
    calls=["text_print", "offset_print_full_precision", "posix_tz_to_string", "sink_len"],
)
def datetime_printer_time_zone_to_string(c):
    """jiff's `print_time_zone`: the IANA name (`UTC`, a TZif zone's), `Etc/Unknown`, a fixed offset in full
    precision, or the POSIX time zone; an unnamed TZif zone fails."""
    return c.seq(
        c.match(
            c.p("tz"),
            [
                ("utc", _text(c, "UTC")),
                ("unknown", _text(c, "Etc/Unknown")),
                ("fixed", _print(c, "offset_print_full_precision", c.v("k"))),
                ("posix", _print(c, "posix_tz_to_string", c.v("k"))),
                (
                    "tzif",
                    c.match(
                        c.get(c.v("k"), "name"),
                        [
                            ("some", _print(c, "text_print", c.v("name"))),
                            ("none", c.fail("datetime_printer_time_zone_unnamed")),
                        ],
                        bind="name",
                    ),
                ),
            ],
            bind="k",
        ),
        done(c, "w"),
    )


def _pieces_offset(c, po):
    """The statement printing the pieces offset `po` (jiff's `print_pieces_offset`)."""
    n = lambda *f: c.get(c.v("n"), *f)  # noqa: E731
    numeric = c.if_(
        c.and_(c.eq(n("offset", "seconds"), k32(c, 0)), n("is_negative")),
        _text(c, "-00:00"),
        _print(c, "offset_print_rounded", n("offset")),
    )
    return c.match(po, [("zulu", _lower(c, lambda: _printer_lower(c), "Z")), ("numeric", numeric)], bind="n")


@fn(
    "datetime_printer_pieces_to_string",
    [("printer", PRINTER), ("pieces", PIECES), ("w", SINK)],
    "i64",
    calls=[
        "datetime_printer_datetime_to_string",
        "date_to_string",
        "offset_print_rounded",
        "text_print",
        "sink_push",
        "sink_len",
    ],
)
def datetime_printer_pieces_to_string(c):
    p = lambda f: c.get(c.p("pieces"), f)  # noqa: E731
    midnight = lambda: c.new(  # noqa: E731
        TIME, hour=k8(c, 0), minute=k8(c, 0), second=k8(c, 0), subsec_nanosecond=k32(c, 0)
    )

    def datetime(time):
        dt_ = c.new(DATETIME, date=p("date"), time=time)
        return _print(c, "datetime_printer_datetime_to_string", c.p("printer"), dt_)

    with_time = c.seq(
        datetime(c.v("t")),
        c.match(p("offset"), [("some", _pieces_offset(c, c.v("o"))), ("none", c.seq())], bind="o"),
    )
    without_time = c.match(
        p("offset"),
        [
            ("some", c.seq(datetime(midnight()), _pieces_offset(c, c.v("o")))),
            ("none", _print(c, "date_to_string", p("date"))),
        ],
        bind="o",
    )
    kind = c.match(
        c.get(c.v("a"), "kind"),
        [("named", _print(c, "text_print", c.v("k"))), ("offset", _print(c, "offset_print_rounded", c.v("k")))],
        bind="k",
    )
    annotation = c.seq(
        push(c, "w", "["),
        c.if_(c.get(c.v("a"), "critical"), push(c, "w", "!")),
        kind,
        push(c, "w", "]"),
    )
    return c.seq(
        c.match(p("time"), [("some", with_time), ("none", without_time)], bind="t"),
        c.match(p("time_zone_annotation"), [("some", annotation), ("none", c.seq())], bind="a"),
        done(c, "w"),
    )


# the Display forms over the default printer (`DateTimePrinter::new()`)


def _display(name, param, ty, printer_fn, extra=()):
    params = [(param, ty)] + list(extra)

    @fn(name, params + [("w", SINK)], "i64", calls=["datetime_printer_new", printer_fn])
    def gen(c):
        args = [c.p(n) for n, _ in params]
        return c.ret(c.call(printer_fn, c.call("datetime_printer_new"), *args, c.p("w")))


_display("time_to_string", "time", TIME, "datetime_printer_time_to_string")
_display("datetime_to_string", "datetime", DATETIME, "datetime_printer_datetime_to_string")
_display("timestamp_to_string", "timestamp", TS, "datetime_printer_timestamp_to_string")
_display(
    "timestamp_display_with_offset_to_string",
    "timestamp",
    TS,
    "datetime_printer_timestamp_with_offset_to_string",
    [("offset", OFFSET)],
)
_display("zoned_to_string", "zoned", ZONED, "datetime_printer_zoned_to_string")
_display("pieces_to_string", "pieces", PIECES, "datetime_printer_pieces_to_string")


# --- the span printer ---


@fn("span_printer_new", [], SPAN_PRINTER)
def span_printer_new(c):
    return c.ret(c.new(SPAN_PRINTER, lowercase=c.k(False, "bool")))


@fn("span_printer_lowercase", [("printer", SPAN_PRINTER), ("yes", "bool")], SPAN_PRINTER)
def span_printer_lowercase(c):
    return c.ret(c.new(SPAN_PRINTER, lowercase=c.p("yes")))


CALENDAR = [("years", "Y"), ("months", "M"), ("weeks", "W"), ("days", "D")]
CLOCK = [("hours", "H"), ("minutes", "M")]
SUBSECOND = ["milliseconds", "microseconds", "nanoseconds"]
TIME_UNITS = ["hours", "minutes", "seconds"] + SUBSECOND


def _any(c, conds):
    out = conds[0]
    for x in conds[1:]:
        out = c.or_(out, x)
    return out


@fn(
    "span_printer_span_to_string",
    [("printer", SPAN_PRINTER), ("span", SPAN), ("w", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_len"],
)
def span_printer_span_to_string(c):
    """jiff's temporal `print_span`: each nonzero unit with its designator, `PT0S` for a zero span; with subsecond
    units the seconds are their sum (whole seconds, then the nanoseconds as a fraction)."""
    v = c.v
    f = lambda n: c.wrap(c.get(c.p("span"), n), "i64")  # noqa: E731
    nz = lambda n: c.ne(f(n), k64(c, 0))  # noqa: E731
    lower = lambda: _printer_lower(c)  # noqa: E731

    def unit(name, ch):
        return c.if_(nz(name), c.seq(_int(c, f(name), 1), _lower(c, lower, ch)))

    total = c.add(
        c.add(c.add(f("seconds"), c.div(f("milliseconds"), k64(c, 1000))), c.div(f("microseconds"), k64(c, 10**6))),
        c.div(f("nanoseconds"), k64(c, 10**9)),
    )
    sub = c.add(
        c.add(
            c.mul(c.rem(f("milliseconds"), k64(c, 1000)), k64(c, 10**6)),
            c.mul(c.rem(f("microseconds"), k64(c, 10**6)), k64(c, 1000)),
        ),
        c.rem(f("nanoseconds"), k64(c, 10**9)),
    )
    subsecond = c.seq(
        c.let("secs", total),
        c.let("sub", sub),
        c.set(v("secs"), c.add(v("secs"), c.div(v("sub"), k64(c, 10**9)))),
        c.set(v("sub"), c.rem(v("sub"), k64(c, 10**9))),
        _int(c, v("secs"), 1),
        c.if_(
            c.ne(v("sub"), k64(c, 0)),
            c.seq(push(c, "w", "."), _print(c, "fraction_print", c.none(O_PRECISION), c.wrap(v("sub"), "i32"))),
        ),
        _lower(c, lower, "S"),
    )
    no_time = c.seq(
        c.if_(
            c.not_(_any(c, [nz(n) for n, _ in CALENDAR])),
            c.seq(push(c, "w", "T"), push(c, "w", "0"), _lower(c, lower, "S")),
        ),
        done(c, "w"),
    )
    return c.seq(
        c.if_(c.lt(c.get(c.p("span"), "sign"), k8(c, 0)), push(c, "w", "-")),
        push(c, "w", "P"),
        *[unit(n, ch) for n, ch in CALENDAR],
        c.if_(c.not_(_any(c, [nz(n) for n in TIME_UNITS])), no_time),
        push(c, "w", "T"),
        *[unit(n, ch) for n, ch in CLOCK],
        c.if_(
            _any(c, [nz(n) for n in SUBSECOND]),
            subsecond,
            c.if_(nz("seconds"), c.seq(_int(c, f("seconds"), 1), _lower(c, lower, "S"))),
        ),
        done(c, "w"),
    )


@fn(
    "span_printer_duration_to_string",
    [("printer", SPAN_PRINTER), ("duration", SD), ("w", SINK)],
    "i64",
    calls=["text_print_int", "fraction_print", "sink_push", "sink_len"],
)
def span_printer_duration_to_string(c):
    """jiff's temporal `print_signed_duration`: `-` when negative, then `PT`, the hours and minutes (when the
    magnitude is a minute or more, each when nonzero) and the seconds. The magnitude is kept negated (`m`, never
    positive), so `i64::MIN` seconds need no negation."""
    v = c.v
    secs = lambda: c.get(c.p("duration"), "secs")  # noqa: E731
    lower = lambda: _printer_lower(c)  # noqa: E731
    big = c.seq(
        c.set(v("big"), c.k(True, "bool")),
        c.let("h", c.neg(c.div(v("m"), k64(c, 3600)))),
        c.let("r", c.rem(v("m"), k64(c, 3600))),
        c.let("mi", c.neg(c.div(v("r"), k64(c, 60)))),
        c.set(v("m"), c.rem(v("r"), k64(c, 60))),
        c.if_(c.ne(v("h"), k64(c, 0)), c.seq(_int(c, v("h"), 1), _lower(c, lower, "H"))),
        c.if_(c.ne(v("mi"), k64(c, 0)), c.seq(_int(c, v("mi"), 1), _lower(c, lower, "M"))),
    )
    seconds = c.seq(
        _int(c, c.neg(v("m")), 1),
        c.if_(
            c.ne(v("ns"), k32(c, 0)),
            c.seq(push(c, "w", "."), _print(c, "fraction_print", c.none(O_PRECISION), v("ns"))),
        ),
        _lower(c, lower, "S"),
    )
    return c.seq(
        c.let("ns", c.get(c.p("duration"), "nanos")),
        c.if_(c.or_(c.lt(secs(), k64(c, 0)), c.lt(v("ns"), k32(c, 0))), push(c, "w", "-")),
        c.if_(c.lt(v("ns"), k32(c, 0)), c.set(v("ns"), c.neg(v("ns")))),
        push(c, "w", "P"),
        push(c, "w", "T"),
        c.let("m", c.if_(c.gt(secs(), k64(c, 0)), c.neg(secs()), secs())),
        c.let("big", c.k(False, "bool")),
        c.if_(c.le(v("m"), k64(c, -60)), big),
        c.if_(c.or_(c.not_(v("big")), c.or_(c.ne(v("m"), k64(c, 0)), c.ne(v("ns"), k32(c, 0)))), seconds),
        done(c, "w"),
    )


@fn("span_to_string", [("span", SPAN), ("w", SINK)], "i64", calls=["span_printer_new", "span_printer_span_to_string"])
def span_to_string(c):
    return c.ret(c.call("span_printer_span_to_string", c.call("span_printer_new"), c.p("span"), c.p("w")))


@fn(
    "signed_duration_to_string",
    [("duration", SD), ("w", SINK)],
    "i64",
    calls=["span_printer_new", "span_printer_duration_to_string"],
)
def signed_duration_to_string(c):
    return c.ret(c.call("span_printer_duration_to_string", c.call("span_printer_new"), c.p("duration"), c.p("w")))


# --- pieces ---


def _pieces(c, date_, time_=None, offset_=None, annotation=None):
    return c.new(
        PIECES,
        date=date_,
        time=c.none(O_TIME) if time_ is None else time_,
        offset=c.none(O_PIECES_OFFSET) if offset_ is None else offset_,
        time_zone_annotation=c.none(O_ANNOTATION) if annotation is None else annotation,
    )


def _with(c, **set_):
    """The parameter `pieces` with the fields `set_` (thunks) replaced."""
    names = ["date", "time", "offset", "time_zone_annotation"]
    fields = {n: (lambda n=n: c.get(c.p("pieces"), n)) for n in names}
    fields.update(set_)
    return c.new(PIECES, **{n: f() for n, f in fields.items()})


def _numeric(c, offset):
    """The `pieces_offset` of the offset `offset()` (`PiecesOffset::from(Offset)`)."""
    neg = c.lt(c.get(offset(), "seconds"), k32(c, 0))
    return c.enum(PIECES_OFFSET, "numeric", c.new(NUMERIC_OFFSET, offset=offset(), is_negative=neg))


def _annotation(c, kind):
    return c.new(ANNOTATION, kind=kind, critical=c.k(False, "bool"))


@fn("pieces_from_date", [("date", DATE)], PIECES)
def pieces_from_date(c):
    return c.ret(_pieces(c, c.p("date")))


@fn("pieces_from_datetime", [("datetime", DATETIME)], PIECES)
def pieces_from_datetime(c):
    dt_ = lambda f: c.get(c.p("datetime"), f)  # noqa: E731
    return c.ret(_pieces(c, dt_("date"), time_=c.some(O_TIME, dt_("time"))))


@fn("pieces_from_timestamp", [("timestamp", TS)], PIECES, calls=["offset_to_datetime"])
def pieces_from_timestamp(c):
    return _pieces_at(c, c.new(OFFSET, seconds=k32(c, 0)), c.enum(PIECES_OFFSET, "zulu"))


def _pieces_at(c, offset, pieces_offset):
    """The pieces of the parameter `timestamp`'s datetime at `offset`, with the pieces offset `pieces_offset`."""
    dt_ = lambda f: c.get(c.v("dt"), f)  # noqa: E731
    o = c.some(O_PIECES_OFFSET, pieces_offset)
    return c.seq(
        c.let("dt", c.call("offset_to_datetime", offset, c.p("timestamp"))),
        c.ret(_pieces(c, dt_("date"), time_=c.some(O_TIME, dt_("time")), offset_=o)),
    )


@fn("pieces_from_timestamp_offset", [("timestamp", TS), ("offset", OFFSET)], PIECES, calls=["offset_to_datetime"])
def pieces_from_timestamp_offset(c):
    """`Pieces::from((Timestamp, Offset))`."""
    return _pieces_at(c, c.p("offset"), _numeric(c, lambda: c.p("offset")))


@fn("pieces_from_zoned", [("zoned", ZONED)], PIECES, calls=["time_zone_iana_name"])
def pieces_from_zoned(c):
    """`Pieces::from(&Zoned)`: the datetime, the offset, and the zone's IANA name, else its offset, annotated."""
    z = lambda *f: c.get(c.p("zoned"), *f)  # noqa: E731
    kind = c.match(
        c.call("time_zone_iana_name", z("time_zone")),
        [
            ("some", c.enum(ANNOTATION_KIND, "named", c.v("name"))),
            ("none", c.enum(ANNOTATION_KIND, "offset", z("offset"))),
        ],
        bind="name",
    )
    return c.ret(
        _pieces(
            c,
            z("datetime", "date"),
            time_=c.some(O_TIME, z("datetime", "time")),
            offset_=c.some(O_PIECES_OFFSET, _numeric(c, lambda: z("offset"))),
            annotation=c.some(O_ANNOTATION, _annotation(c, kind)),
        )
    )


def _getter(name, ret, param, ty, field):
    @fn(name, [(param, ty)], ret)
    def gen(c):
        return c.ret(c.get(c.p(param), field))


_getter("pieces_date", DATE, "pieces", PIECES, "date")
_getter("pieces_time", O_TIME, "pieces", PIECES, "time")
_getter("pieces_get_offset", O_PIECES_OFFSET, "pieces", PIECES, "offset")
_getter("pieces_time_zone_annotation", O_ANNOTATION, "pieces", PIECES, "time_zone_annotation")
_getter("pieces_numeric_offset_offset", OFFSET, "offset", NUMERIC_OFFSET, "offset")
_getter("pieces_numeric_offset_is_negative", "bool", "offset", NUMERIC_OFFSET, "is_negative")
_getter("time_zone_annotation_get_kind", ANNOTATION_KIND, "annotation", ANNOTATION, "kind")
_getter("time_zone_annotation_is_critical", "bool", "annotation", ANNOTATION, "critical")


@fn("pieces_offset_to_numeric_offset", [("offset", PIECES_OFFSET)], OFFSET)
def pieces_offset_to_numeric_offset(c):
    """`PiecesOffset::to_numeric_offset`: UTC for Zulu (and `-00:00` is zero)."""
    return c.ret(
        c.match(
            c.p("offset"),
            [("zulu", c.new(OFFSET, seconds=k32(c, 0))), ("numeric", c.get(c.v("n"), "offset"))],
            bind="n",
        )
    )


@fn("pieces_to_numeric_offset", [("pieces", PIECES)], O_OFFSET, calls=["pieces_offset_to_numeric_offset"])
def pieces_to_numeric_offset(c):
    return c.ret(
        c.match(
            c.get(c.p("pieces"), "offset"),
            [
                ("some", c.some(O_OFFSET, c.call("pieces_offset_to_numeric_offset", c.v("o")))),
                ("none", c.none(O_OFFSET)),
            ],
            bind="o",
        )
    )


@fn("pieces_with_date", [("pieces", PIECES), ("date", DATE)], PIECES)
def pieces_with_date(c):
    return c.ret(_with(c, date=lambda: c.p("date")))


@fn("pieces_with_time", [("pieces", PIECES), ("time", TIME)], PIECES)
def pieces_with_time(c):
    return c.ret(_with(c, time=lambda: c.some(O_TIME, c.p("time"))))


@fn("pieces_with_offset", [("pieces", PIECES), ("offset", PIECES_OFFSET)], PIECES)
def pieces_with_offset(c):
    """`with_offset` of a `PiecesOffset` (an `Offset` or a `PiecesNumericOffset` converts with
    `pieces_offset_from_offset`, `pieces_offset_from_numeric`)."""
    return c.ret(_with(c, offset=lambda: c.some(O_PIECES_OFFSET, c.p("offset"))))


@fn("pieces_with_time_zone_annotation", [("pieces", PIECES), ("annotation", ANNOTATION)], PIECES)
def pieces_with_time_zone_annotation(c):
    return c.ret(_with(c, time_zone_annotation=lambda: c.some(O_ANNOTATION, c.p("annotation"))))


@fn("pieces_with_time_zone_name", [("pieces", PIECES), ("name", TEXT)], PIECES)
def pieces_with_time_zone_name(c):
    named = lambda: c.some(O_ANNOTATION, _annotation(c, c.enum(ANNOTATION_KIND, "named", c.p("name"))))  # noqa: E731
    return c.ret(_with(c, time_zone_annotation=named))


@fn("pieces_with_time_zone_offset", [("pieces", PIECES), ("offset", OFFSET)], PIECES)
def pieces_with_time_zone_offset(c):
    kind = lambda: c.enum(ANNOTATION_KIND, "offset", c.p("offset"))  # noqa: E731
    return c.ret(_with(c, time_zone_annotation=lambda: c.some(O_ANNOTATION, _annotation(c, kind()))))


@fn("pieces_offset_from_offset", [("offset", OFFSET)], PIECES_OFFSET)
def pieces_offset_from_offset(c):
    return c.ret(_numeric(c, lambda: c.p("offset")))


@fn("pieces_offset_from_numeric", [("offset", NUMERIC_OFFSET)], PIECES_OFFSET)
def pieces_offset_from_numeric(c):
    return c.ret(c.enum(PIECES_OFFSET, "numeric", c.p("offset")))


@fn("pieces_numeric_offset_from_offset", [("offset", OFFSET)], NUMERIC_OFFSET)
def pieces_numeric_offset_from_offset(c):
    neg = c.lt(c.get(c.p("offset"), "seconds"), k32(c, 0))
    return c.ret(c.new(NUMERIC_OFFSET, offset=c.p("offset"), is_negative=neg))


@fn("pieces_numeric_offset_with_negative_zero", [("offset", NUMERIC_OFFSET)], NUMERIC_OFFSET)
def pieces_numeric_offset_with_negative_zero(c):
    return c.ret(c.new(NUMERIC_OFFSET, offset=c.get(c.p("offset"), "offset"), is_negative=c.k(True, "bool")))


@fn("time_zone_annotation_kind_from_name", [("name", TEXT)], ANNOTATION_KIND)
def time_zone_annotation_kind_from_name(c):
    return c.ret(c.enum(ANNOTATION_KIND, "named", c.p("name")))


@fn("time_zone_annotation_kind_from_offset", [("offset", OFFSET)], ANNOTATION_KIND)
def time_zone_annotation_kind_from_offset(c):
    return c.ret(c.enum(ANNOTATION_KIND, "offset", c.p("offset")))


@fn("time_zone_annotation_from_name", [("name", TEXT)], ANNOTATION)
def time_zone_annotation_from_name(c):
    return c.ret(_annotation(c, c.enum(ANNOTATION_KIND, "named", c.p("name"))))


@fn("time_zone_annotation_from_offset", [("offset", OFFSET)], ANNOTATION)
def time_zone_annotation_from_offset(c):
    return c.ret(_annotation(c, c.enum(ANNOTATION_KIND, "offset", c.p("offset"))))


@fn(
    "time_zone_annotation_to_time_zone_with",
    [("annotation", ANNOTATION), ("db", DATABASE)],
    TIME_ZONE,
    fallible=True,
    calls=["time_zone_database_get", "time_zone_fixed"],
)
def time_zone_annotation_to_time_zone_with(c):
    """A named annotation's zone in the database (its error as it is), an offset's fixed zone (the critical flag
    plays no part, as in jiff)."""
    return c.match(
        c.get(c.p("annotation"), "kind"),
        [
            ("named", c.ret(c.call("time_zone_database_get", c.p("db"), c.v("k")))),
            ("offset", c.ret(c.call("time_zone_fixed", c.v("k")))),
        ],
        bind="k",
    )


@fn(
    "time_zone_annotation_to_time_zone",
    [("annotation", ANNOTATION)],
    TIME_ZONE,
    fallible=True,
    calls=["tz_db", "time_zone_annotation_to_time_zone_with"],
)
def time_zone_annotation_to_time_zone(c):
    return c.ret(c.call("time_zone_annotation_to_time_zone_with", c.p("annotation"), c.call("tz_db")))


@fn(
    "pieces_to_time_zone_with",
    [("pieces", PIECES), ("db", DATABASE)],
    O_TIME_ZONE,
    fallible=True,
    calls=["time_zone_annotation_to_time_zone_with"],
)
def pieces_to_time_zone_with(c):
    found = c.ret(c.some(O_TIME_ZONE, c.call("time_zone_annotation_to_time_zone_with", c.v("a"), c.p("db"))))
    return c.match(
        c.get(c.p("pieces"), "time_zone_annotation"), [("some", found), ("none", c.ret(c.none(O_TIME_ZONE)))], bind="a"
    )


@fn(
    "pieces_to_time_zone", [("pieces", PIECES)], O_TIME_ZONE, fallible=True, calls=["tz_db", "pieces_to_time_zone_with"]
)
def pieces_to_time_zone(c):
    return c.ret(c.call("pieces_to_time_zone_with", c.p("pieces"), c.call("tz_db")))


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn_, *args):
    CASES.append(Case(fn_, list(args)))


M = OFFSET_TOTAL_SECONDS_MAX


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

for _p in [DEFAULT, printer(lowercase=True, separator=0, precision=some(7))]:
    case("datetime_printer_lowercase", _p, True)
    case("datetime_printer_lowercase", _p, False)
    for _ch in [0, ord("T"), ord(" "), ord("t"), 127, 128, 200, 255, -1, 256]:
        case("datetime_printer_separator", _p, _ch)
    for _pr in [NONE, some(0), some(9), some(10), some(255), some(256), some(-1), some(-32768)]:
        case("datetime_printer_precision", _p, _pr)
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
for _d in DATES:
    case("date_to_string", _d)
    case("datetime_printer_date_to_string", FEW[1], _d)
for _t in TIMES:
    case("time_to_string", _t)
    for _p in PRINTERS:
        case("datetime_printer_time_to_string", _p, _t)
_DTS = [dt(_d, _t) for _d, _t in zip(DATES, TIMES)]
for _dt in _DTS:
    case("datetime_to_string", _dt)
    for _p in PRINTERS:
        case("datetime_printer_datetime_to_string", _p, _dt)
for _i in [iso(2024, 1, "monday"), iso(-9999, 1, "monday"), iso(-1, 52, "sunday"), iso(9999, 52, "friday")]:
    case("iso_week_date_to_string", _i)
    case("iso_week_date_to_string", dict(_i, week=_i["week"] % 9 + 1, weekday="wednesday"))

TS_MIN, TS_MAX = ts(UNIX_EPOCH_SECONDS_MIN), ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999)
STAMPS = [TS_MIN, TS_MAX, ts(0), ts(0, -1), ts(1_700_000_000, 123_000_000), ts(-86_400 * 365 * 30, -5)]
OFFSETS = [0, 19800, -18000, 30, 29, -29, -30, 19830, -M, M, 45 * 60 + 59 * 60 + 30, -1, 3599 + 60]
for _t in STAMPS:
    case("timestamp_to_string", _t)
    for _p in PRINTERS:
        case("datetime_printer_timestamp_to_string", _p, _t)
for _t in STAMPS[2:]:
    for _o in OFFSETS:
        case("timestamp_display_with_offset_to_string", _t, off(_o))
for _t, _o in [(TS_MIN, M), (TS_MAX, -M), (STAMPS[4], 19830)]:
    case("timestamp_display_with_offset_to_string", _t, off(_o))
    for _p in PRINTERS:
        case("datetime_printer_timestamp_with_offset_to_string", _p, _t, off(_o))

for _o in OFFSETS:
    case("offset_print_rounded", off(_o))
    # a time zone's fixed offset is never zero (`time_zone_fixed`): the oracle prints one through it
    if _o != 0:
        case("offset_print_full_precision", off(_o))

ZONES = [
    UTC,
    UNKNOWN,
    fixed(19800),
    fixed(-M),
    fixed(M),
    fixed(45),
    fixed(-61),
    posix("EST5EDT,M3.2.0,M11.1.0"),
    posix("<+0330>-3:30"),
    posix("AEST-10AEDT,M10.1.0,M4.1.0/3"),
    posix("<-03>3<-02>,M3.5.0/-2,M10.5.0/-1"),
    NY,
    tzif("fat_lord_howe", "Australia/Lord_Howe"),
    tzif("fat_new_york", ""),
    tzif("fat_new_york", "Not/A_Real+Name"),
    # unnamed (tz.py): no time zone text, the offset as the annotation
    tzif("fat_new_york", None),
]
for _tz in ZONES:
    case("datetime_printer_time_zone_to_string", DEFAULT, _tz)
    for _t in [ts(0), ts(1_700_000_000, 5)]:
        case("zoned_to_string", zoned(_t, _tz))
for _tz in [UTC, UNKNOWN, fixed(-61), NY]:
    # the range limits (Python's zoneinfo can't place them in a TZif zone)
    for _t in [TS_MIN, TS_MAX] if _tz != NY else []:
        case("zoned_to_string", zoned(_t, _tz))
    for _p in PRINTERS:
        case("datetime_printer_zoned_to_string", _p, zoned(ts(1_700_000_000, 120_000_000), _tz))


def pieces(d, t=None, o=None, a=None):
    opt = lambda x: NONE if x is None else some(x)  # noqa: E731
    return {"date": d, "time": opt(t), "offset": opt(o), "time_zone_annotation": opt(a)}


def numeric(seconds, negative=None):
    return {"numeric": {"offset": off(seconds), "is_negative": seconds < 0 if negative is None else negative}}


def named(name, critical=False):
    return {"kind": {"named": name}, "critical": critical}


def offset_annotation(seconds, critical=False):
    return {"kind": {"offset": off(seconds)}, "critical": critical}


ZULU = "zulu"
_D, _T = date(2024, 6, 15), civil_time(7, 0, 0, 0)
PIECES_CASES = [
    pieces(_D),
    pieces(date(-5, 1, 2)),
    pieces(_D, _T),
    pieces(_D, civil_time(7, 0, 0, 1500)),
    pieces(_D, _T, ZULU),
    pieces(_D, None, ZULU),
    pieces(_D, None, numeric(-18000)),
    pieces(_D, _T, numeric(0)),
    pieces(_D, _T, numeric(0, True)),
    pieces(_D, _T, numeric(3600, True)),
    pieces(_D, _T, numeric(19830)),
    pieces(_D, _T, numeric(-M)),
    pieces(_D, None, None, named("America/New_York")),
    pieces(_D, _T, numeric(-14400), named("America/New_York")),
    pieces(_D, _T, numeric(-14400), named("America/New_York", True)),
    pieces(_D, _T, ZULU, offset_annotation(19800)),
    pieces(_D, _T, ZULU, offset_annotation(19800, True)),
    pieces(_D, _T, None, offset_annotation(-29)),
    pieces(_D, _T, None, offset_annotation(M)),
    pieces(_D, None, None, named("")),
    pieces(_D, None, numeric(0, True), named("日本/東京")),
]
for _pc in PIECES_CASES:
    case("pieces_to_string", _pc)
    for _p in [printer(lowercase=True, separator=ord(" ")), printer(precision=some(4))]:
        case("datetime_printer_pieces_to_string", _p, _pc)
    for _g in ["pieces_date", "pieces_time", "pieces_get_offset", "pieces_time_zone_annotation"]:
        case(_g, _pc)
    case("pieces_to_numeric_offset", _pc)
for _d in DATES[:3]:
    case("pieces_from_date", _d)
for _dt in _DTS[:3]:
    case("pieces_from_datetime", _dt)
for _t in STAMPS:
    case("pieces_from_timestamp", _t)
    case("pieces_from_timestamp_offset", _t, off(-18030))
for _t, _o in [(ts(0), 0), (ts(0), 1), (ts(0, -1), M), (ts(1_700_000_000), -1)]:
    case("pieces_from_timestamp_offset", _t, off(_o))
for _tz in [UTC, UNKNOWN, fixed(19800), fixed(-61), posix("EST5EDT,M3.2.0,M11.1.0"), NY]:
    case("pieces_from_zoned", zoned(ts(1_700_000_000, 7), _tz))
for _pc in PIECES_CASES[:3] + PIECES_CASES[12:14]:
    case("pieces_with_date", _pc, date(-9999, 1, 1))
    case("pieces_with_time", _pc, civil_time(23, 59, 59, 999_999_999))
    for _po in [ZULU, numeric(0, True), numeric(-61)]:
        case("pieces_with_offset", _pc, _po)
    case("pieces_with_time_zone_annotation", _pc, offset_annotation(3600, True))
    case("pieces_with_time_zone_name", _pc, "Europe/London")
    case("pieces_with_time_zone_offset", _pc, off(-34200))
for _po in [ZULU, numeric(0), numeric(0, True), numeric(-61), numeric(M)]:
    case("pieces_offset_to_numeric_offset", _po)
for _s in [0, -1, 19800, -M]:
    case("pieces_offset_from_offset", off(_s))
    case("pieces_numeric_offset_from_offset", off(_s))
    for _neg in [True, False] if _s >= 0 else [True]:
        _n = numeric(_s, _neg)["numeric"]
        case("pieces_offset_from_numeric", _n)
        case("pieces_numeric_offset_offset", _n)
        case("pieces_numeric_offset_is_negative", _n)
        case("pieces_numeric_offset_with_negative_zero", _n)
_ANNOTATIONS = [named("America/New_York"), named("UTC", True), offset_annotation(-18000), offset_annotation(60, True)]
for _a in _ANNOTATIONS:
    case("time_zone_annotation_get_kind", _a)
    case("time_zone_annotation_is_critical", _a)
for _name in ["America/New_York", "", "x/y"]:
    case("time_zone_annotation_kind_from_name", _name)
    case("time_zone_annotation_from_name", _name)
for _s in [0, -18000, M]:
    case("time_zone_annotation_kind_from_offset", off(_s))
    case("time_zone_annotation_from_offset", off(_s))
# the names are among tzdb.py's lookups (its oracle's fat data)
_LOOKUP = ["America/New_York", "us/pacific", "UTC", "Etc/Unknown", "Mars/Olympus_Mons", ""]
for _name in _LOOKUP:
    case("time_zone_annotation_to_time_zone", named(_name))
    # a critical one is parsed in the oracle (`fmt_critical`): an empty name is no annotation there
    case("time_zone_annotation_to_time_zone_with", named(_name, _name != ""), BUNDLED)
    case("time_zone_annotation_to_time_zone_with", named(_name), DB_NONE)
    case("pieces_to_time_zone", pieces(_D, None, None, named(_name)))
    case("pieces_to_time_zone_with", pieces(_D, _T, ZULU, named(_name)), DB_NONE)
for _s in [0, 19800, -M]:
    case("time_zone_annotation_to_time_zone", offset_annotation(_s))
    case("time_zone_annotation_to_time_zone_with", offset_annotation(_s), DB_NONE)
    case("pieces_to_time_zone_with", pieces(_D, None, None, offset_annotation(_s)), BUNDLED)
for _pc in PIECES_CASES[:3]:
    case("pieces_to_time_zone", _pc)
    case("pieces_to_time_zone_with", _pc, DB_NONE)

case("span_printer_new")
for _sp in [{"lowercase": False}, {"lowercase": True}]:
    case("span_printer_lowercase", _sp, True)
    case("span_printer_lowercase", _sp, False)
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
for _sp in SPANS:
    case("span_to_string", _sp)
    case("span_printer_span_to_string", {"lowercase": True}, _sp)
DURATIONS = [
    sd(0),
    sd(1),
    sd(59, 999_999_999),
    sd(60),
    sd(61, 5),
    sd(3600),
    sd(3660),
    sd(-3601, -100_000_000),
    sd(0, -1),
    sd(0, 1_000),
    sd(-9_223_372_036_854_775_807 - 1, -999_999_999),
    sd(9_223_372_036_854_775_807, 999_999_999),
    sd(-9_223_372_036_854_775_807 - 1),
    sd(86_400 * 400, 120),
]
for _sd in DURATIONS:
    case("signed_duration_to_string", _sd)
    case("span_printer_duration_to_string", {"lowercase": True}, _sd)

# --- the oracle (oracle.py) ---

FT = "jiff::fmt::temporal::"


def _rust_printer(p):
    out = FT + "DateTimePrinter::new()"
    if p["lowercase"]:
        out += ".lowercase(true)"
    if p["separator"] != ord("T"):
        out += ".separator({}u8)".format(p["separator"])
    if "some" in p["precision"]:
        out += ".precision(Some({}u8))".format(p["precision"]["some"])
    return out


def _rust_span_printer(p):
    return FT + "SpanPrinter::new()" + (".lowercase(true)" if p["lowercase"] else "")


def _rust_offset(o):
    return "jiff::tz::Offset::from_seconds({}).unwrap()".format(o["seconds"])


def _rust_numeric(n):
    return "fmt_pno({}, {})".format(n["offset"]["seconds"], "true" if n["is_negative"] else "false")


def _rust_pieces_offset(po):
    if po == ZULU:
        return FT + "PiecesOffset::Zulu"
    return FT + "PiecesOffset::from({})".format(_rust_numeric(po["numeric"]))


def _annotation_text(a):
    """The annotation as RFC 9557 writes it (a critical one is parsed from it: jiff makes one no other way)."""
    k = a["kind"]
    if "named" in k:
        return "[!" + k["named"] + "]"
    s = k["offset"]["seconds"]
    assert s % 60 == 0, a
    return "[!{}{:02}:{:02}]".format("-" if s < 0 else "+", abs(s) // 3600, abs(s) // 60 % 60)


def _rust_annotation(a):
    from .oracle import rust_str

    if a["critical"]:
        return "fmt_critical({})".format(rust_str(_annotation_text(a)))
    k = a["kind"]
    if "named" in k:
        return FT + "TimeZoneAnnotation::from({})".format(rust_str(k["named"]))
    return FT + "TimeZoneAnnotation::from({})".format(_rust_offset(k["offset"]))


def _rust_kind(k):
    from .oracle import rust_str

    if "named" in k:
        return FT + "TimeZoneAnnotationKind::from({})".format(rust_str(k["named"]))
    return FT + "TimeZoneAnnotationKind::from({})".format(_rust_offset(k["offset"]))


def _rust_pieces(p):
    out = FT + "Pieces::from({})".format(jiff_date(p["date"]))
    if "some" in p["time"]:
        out += ".with_time({})".format(_jiff_time(p["time"]["some"]))
    if "some" in p["offset"]:
        out += ".with_offset({})".format(_rust_pieces_offset(p["offset"]["some"]))
    if "some" in p["time_zone_annotation"]:
        out += ".with_time_zone_annotation({})".format(_rust_annotation(p["time_zone_annotation"]["some"]))
    return out


ORACLE = {
    "datetime_printer_new": "PrOut(" + FT + "DateTimePrinter::new())",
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
    "span_printer_new": "SppOut(" + FT + "SpanPrinter::new())",
    "span_printer_lowercase": "SppOut({SPP0}.lowercase({a1}))",
    "span_printer_span_to_string": "{SPP0}.span_to_string(&{SP1})",
    "span_printer_duration_to_string": "{SPP0}.duration_to_string(&{S1})",
    "span_to_string": "{SP0}.to_string()",
    "signed_duration_to_string": "{S0}.to_string()",
    "pieces_from_date": FT + "Pieces::from({D0})",
    "pieces_from_datetime": FT + "Pieces::from({DT0})",
    "pieces_from_timestamp": FT + "Pieces::from({T0})",
    "pieces_from_timestamp_offset": FT + "Pieces::from(({T0}, {O1}))",
    "pieces_from_zoned": FT + "Pieces::from(&{ZD0})",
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
    "pieces_offset_from_offset": FT + "PiecesOffset::from({O0})",
    "pieces_offset_from_numeric": FT + "PiecesOffset::from({PN0})",
    "pieces_numeric_offset_from_offset": FT + "PiecesNumericOffset::from({O0})",
    "pieces_numeric_offset_offset": "{PN0}.offset()",
    "pieces_numeric_offset_is_negative": "{PN0}.is_negative()",
    "pieces_numeric_offset_with_negative_zero": "{PN0}.with_negative_zero()",
    "time_zone_annotation_get_kind": "{TA0}.kind().clone()",
    "time_zone_annotation_is_critical": "{TA0}.is_critical()",
    "time_zone_annotation_kind_from_name": FT + "TimeZoneAnnotationKind::from({a0})",
    "time_zone_annotation_kind_from_offset": FT + "TimeZoneAnnotationKind::from({O0})",
    "time_zone_annotation_from_name": FT + "TimeZoneAnnotation::from({a0})",
    "time_zone_annotation_from_offset": FT + "TimeZoneAnnotation::from({O0})",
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
