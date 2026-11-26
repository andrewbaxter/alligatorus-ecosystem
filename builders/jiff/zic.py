"""zic: the IANA time zone database's source format (jiff src/tz/zic.rs, `man zic`), parsed one line at a time.

jiff's `ZicP::parse` reads a file's lines in order; the port parses one line (`zic_parse_line`), given the state
jiff's `FieldParser` carries between lines (`continuation_zone_for`: the name of the zone whose continuation line
comes next, set after a `Zone` line or a continuation line with an UNTIL field), and returns the line's entry (none
for a blank or comment line) with the state for the next line. A file's list of lines is handled outside the spec:
the line number jiff's errors are wrapped with (`line N: ...`), the end-of-data check for a missing continuation
line (`ExpectedContinuationZoneLine`), the duplicate zone and link names (`DuplicateZone`, `DuplicateLink`,
`DuplicateZoneLink`, `DuplicateLinkZone`), `LineOverflow` and `InvalidUtf8` (a text is UTF-8 already) belong to that
loop. Jiff's later stage (`Rules::new`: `InvalidRuleYear`, `FailedRule`) is the compiler's (part two).

Lines are split into fields by position (jiff collects them in a `Vec`): `zic_fields_count` runs jiff's
`parse_fields` state machine over the whole line (its errors come before any field's, as in jiff) and
`zic_field_next` finds each field of a line it accepted (a quoted field's bytes are those between its quotes). The
line kinds' parsers (`zic_parse_rule`, `zic_parse_zone_first`, `zic_parse_zone_continuation`, `zic_parse_link`) take
the line and the position after the keyword field (`R[ule]`, `Z[one]`, `L[ink]`).

Errors: each line-level jiff error is an `error` variant (`zic_<kind>`); the context chains jiff builds (`failed to
parse `Rule` line: failed to parse `ON` field: failed to parse day: ...`) are the payload enums of the field's
error (`zic_<field>_error`), one variant per way the field fails. The field parsers return an `ok`/`err` enum of
their own (`zic_parsed_<what>`), which their callers wrap in their own error. jiff panics in two places the port
returns errors instead: a `\\n` inside a line (`assert_ne!` in `parse_fields`: `zic_line_newline`) and an AT or SAVE
field ending in a non-ASCII character (`split_at` inside it: `last_char_multibyte`). `ExpectedUntilYear` is kept
(`zic_parse_until` of no field), though a zone line never asks for an UNTIL without one."""

import json

from .civil import WEEKDAY, WEEKDAYS
from .duration import SIGNED_DURATION
from .spec import I64_MAX, SPAN_HOURS_MAX, Case, enum, error, function, option, struct
from .text import TEXT, byte

# `man zic`'s 2048 bytes a line, less its terminator (jiff's `MAX_LINE_LEN`)
MAX_LINE_LENGTH = 2047

# jiff's `is_space`
SPACES = [" ", "\x0c", "\n", "\r", "\t", "\x0b"]

# --- the parsed entries (jiff's `*P` types) ---

FIELD = struct("zic_field", ("start", "i64"), ("end", "i64"), ("next", "i64"))
OPTION_FIELD = option(FIELD)

AT_SUFFIX = enum("zic_at_suffix", "wall", "standard", "universal")
SAVE_SUFFIX = enum("zic_save_suffix", "standard", "dst")
RULE_AT = struct("zic_rule_at", ("dur", SIGNED_DURATION), ("suffix", option(AT_SUFFIX)))
RULE_SAVE = struct("zic_rule_save", ("dur", SIGNED_DURATION), ("suffix", option(SAVE_SUFFIX)))
WEEKDAY_DAY = struct("zic_weekday_day", ("weekday", WEEKDAY), ("day", "i8"))
RULE_ON = enum(
    "zic_rule_on", ("day", "i8"), ("last", WEEKDAY), ("on_or_before", WEEKDAY_DAY), ("on_or_after", WEEKDAY_DAY)
)
RULE_TO = enum("zic_rule_to", "max", "only", ("year", "i16"))
# jiff's `RuleP` (`inn` is the IN month; jiff's `RuleNameP`, `RuleFromP`, `RuleInP`, `RuleLettersP` are their value)
RULE = struct(
    "zic_rule",
    ("name", TEXT),
    ("from", "i16"),
    ("to", RULE_TO),
    ("inn", "i8"),
    ("on", RULE_ON),
    ("at", RULE_AT),
    ("save", RULE_SAVE),
    ("letters", TEXT),
)
ZONE_RULES = enum("zic_zone_rules", "none", ("named", TEXT), ("save", RULE_SAVE))
FORMAT_VARIABLE = struct("zic_format_variable", ("before", TEXT), ("after", TEXT))
FORMAT_PAIR = struct("zic_format_pair", ("std", TEXT), ("dst", TEXT))
ZONE_FORMAT = enum("zic_zone_format", ("variable", FORMAT_VARIABLE), "offset", ("pair", FORMAT_PAIR), ("static", TEXT))
UNTIL_YEAR_MONTH = struct("zic_until_year_month", ("year", "i16"), ("month", "i8"))
UNTIL_YEAR_MONTH_DAY = struct("zic_until_year_month_day", ("year", "i16"), ("month", "i8"), ("day", RULE_ON))
UNTIL_YEAR_MONTH_DAY_TIME = struct(
    "zic_until_year_month_day_time", ("year", "i16"), ("month", "i8"), ("day", RULE_ON), ("duration", RULE_AT)
)
ZONE_UNTIL = enum(
    "zic_zone_until",
    ("year", "i16"),
    ("year_month", UNTIL_YEAR_MONTH),
    ("year_month_day", UNTIL_YEAR_MONTH_DAY),
    ("year_month_day_time", UNTIL_YEAR_MONTH_DAY_TIME),
)
OPTION_UNTIL = option(ZONE_UNTIL)
ZONE_FIRST = struct(
    "zic_zone_first",
    ("name", TEXT),
    ("stdoff", SIGNED_DURATION),
    ("rules", ZONE_RULES),
    ("format", ZONE_FORMAT),
    ("until", OPTION_UNTIL),
)
ZONE_CONTINUATION = struct(
    "zic_zone_continuation",
    ("stdoff", SIGNED_DURATION),
    ("rules", ZONE_RULES),
    ("format", ZONE_FORMAT),
    ("until", OPTION_UNTIL),
)
LINK = struct("zic_link", ("target", TEXT), ("name", TEXT))
ENTRY = enum("zic_entry", ("rule", RULE), ("zone", ZONE_FIRST), ("continuation", ZONE_CONTINUATION), ("link", LINK))
# the zone a continuation line is expected for (jiff's `continuation_zone_for`)
OPTION_TEXT = option(TEXT)
LINE = struct("zic_line", ("entry", option(ENTRY)), ("continuation_zone_for", OPTION_TEXT))

# --- the errors (see the module docs) ---

# `parse::i64` and its bounds check (`parse::bi64`); `invalid_digit` holds the byte
NUMBER_ERROR = enum("zic_number_error", "no_digits", ("invalid_digit", "i32"), "too_big", "range")
# `parse_duration`; of `parse::fraction`'s errors only too many digits can happen (the digits are digits)
DURATION_ERROR = enum(
    "zic_duration_error",
    "expected_time_one_hour",
    ("hour", NUMBER_ERROR),
    "expected_colon_after_hour",
    "expected_minute_after_hours",
    ("minute", NUMBER_ERROR),
    "expected_colon_after_minute",
    "expected_second_after_minutes",
    ("second", NUMBER_ERROR),
    "expected_dot_after_seconds",
    "expected_nanosecond_digits",
    "nanosecond_too_many_digits",
    "unrecognized_trailing",
)
# an AT or SAVE field (`RuleAtP`, `RuleSaveP`)
TIME_ERROR = enum("zic_time_error", "empty", ("duration", DURATION_ERROR), "unrecognized_suffix", "last_char_multibyte")
# `RuleOnP`
ON_ERROR = enum("zic_on_error", "unrecognized_day_of_week", ("day", NUMBER_ERROR), "unrecognized_format")
# `RuleNameP`
NAME_ERROR = enum("zic_rule_name_error", "empty", "begin")
# `ZoneNameP` (the component is `.` or `..`)
ZONE_NAME_ERROR = enum("zic_zone_name_error", "empty", ("component_dots", TEXT))
# `ZoneRulesP`
RULES_ERROR = enum("zic_zone_rules_error", ("save", TIME_ERROR), ("name", NAME_ERROR))
# `ZoneFormatP`'s abbreviations
FORMAT_ERROR = enum("zic_format_error", "empty_abbreviation", "invalid_abbreviation")
# `ZoneUntilP`
UNTIL_ERROR = enum(
    "zic_until_error",
    "expected_year",
    ("year", NUMBER_ERROR),
    "month",
    ("day", ON_ERROR),
    ("time", TIME_ERROR),
    "expected_nothing_after_time",
)
# `ZoneFirstP` and `ZoneContinuationP` (each fails with its own field count error)
ZONE_ERROR = enum(
    "zic_zone_error",
    "expected_first_four_fields",
    "expected_continuation_three_fields",
    ("name", ZONE_NAME_ERROR),
    ("stdoff", DURATION_ERROR),
    ("rules", RULES_ERROR),
    ("format", FORMAT_ERROR),
    ("until", UNTIL_ERROR),
)
# `RuleP` (jiff names `inn` IN's error, an unrecognized month)
RULE_ERROR = enum(
    "zic_rule_error",
    ("expected_nine_fields", "i64"),
    ("name", NAME_ERROR),
    ("from", NUMBER_ERROR),
    ("to", NUMBER_ERROR),
    "inn",
    ("on", ON_ERROR),
    ("at", TIME_ERROR),
    ("save", TIME_ERROR),
)
LINK_ERROR = enum("zic_link_error", "expected_two_fields", ("target", ZONE_NAME_ERROR), ("name", ZONE_NAME_ERROR))

error("zic_line_max_length")
error("zic_line_nul")
error("zic_line_newline")
error("zic_expected_whitespace_after_quoted_field")
error("zic_expected_close_quote")
error("zic_unrecognized_line")
error("zic_rule_line", RULE_ERROR)
error("zic_zone_first", ZONE_ERROR)
error("zic_zone_continuation", ZONE_ERROR)
error("zic_link_line", LINK_ERROR)


def _parsed(name, ok):
    """The enum `zic_parsed_<name>`: a field parser's value (`ok`) or its error (`err`)."""
    return enum("zic_parsed_" + name, ("ok", ok[0]), ("err", ok[1]))


PARSED_I64 = _parsed("i64", ("i64", NUMBER_ERROR))
PARSED_I16 = _parsed("i16", ("i16", NUMBER_ERROR))
PARSED_I8 = _parsed("i8", ("i8", NUMBER_ERROR))
PARSED_DURATION = _parsed("duration", (SIGNED_DURATION, DURATION_ERROR))
PARSED_AT = _parsed("at", (RULE_AT, TIME_ERROR))
PARSED_SAVE = _parsed("save", (RULE_SAVE, TIME_ERROR))
PARSED_ON = _parsed("on", (RULE_ON, ON_ERROR))
PARSED_TO = _parsed("to", (RULE_TO, NUMBER_ERROR))
PARSED_RULES = _parsed("zone_rules", (ZONE_RULES, RULES_ERROR))
PARSED_FORMAT = _parsed("format", (ZONE_FORMAT, FORMAT_ERROR))
PARSED_UNTIL = _parsed("until", (ZONE_UNTIL, UNTIL_ERROR))


# --- helpers ---


def _text_length(context, text):
    return context.call("text_length", text)


def _at(context, text, i):
    return context.call("text_byte", text, i)


def _substring(context, text, start, end):
    return context.call("text_slice", text, start, end)


def _text_parameter(context):
    """The parameter `text` (a field parser's text)."""
    return context.parameter("text")


def _is_space(context, value):
    """A bool: the byte `value()` is a space (jiff's `is_space`)."""
    out = None
    for ch in SPACES:
        one = context.equal(value(), byte(context, ch))
        out = one if out is None else context.or_(out, one)
    return out


def _in(context, value, low, high):
    return context.and_(
        context.greater_or_equal(value(), byte(context, low)), context.less_or_equal(value(), byte(context, high))
    )


def _is_digit(context, value):
    return _in(context, value, "0", "9")


def _is_alpha(context, value):
    return context.or_(_in(context, value, "a", "z"), _in(context, value, "A", "Z"))


def _ok_payload(context, value, on_error):
    """The `ok` payload of the `zic_parsed_*` value `value`; its `err` payload `e` leaves with `on_error(e)`."""
    name = context.fresh("payload")
    return context.match(value, [("ok", context.use(name)), ("err", on_error(context.use(name)))], bind=name)


def _return_ok(context, parsed, value):
    return context.return_(context.enum(parsed, "ok", value))


def _return_error(context, parsed, value):
    return context.return_(context.enum(parsed, "err", value))


def _abbreviates(context, text, length, name, prefix):
    """A bool: the text `text()` (of the length `length()`) starts with `prefix` and `name` starts with it (jiff's
    `field.starts_with(prefix) && name.starts_with(field)`)."""
    label = context.fresh("abbreviates")

    def no():
        return context.yield_(label, context.constant(False, "bool"))

    statements = [
        context.if_(
            context.or_(
                context.less(length(), context.constant_i64(len(prefix))),
                context.greater(length(), context.constant_i64(len(name))),
            ),
            no(),
        )
    ]
    for i, ch in enumerate(name):
        check = context.if_(context.not_equal(_at(context, text(), context.constant_i64(i)), byte(context, ch)), no())
        statements.append(
            check if i < len(prefix) else context.if_(context.less(context.constant_i64(i), length()), check)
        )
    statements.append(context.yield_(label, context.constant(True, "bool")))
    return context.block(label, *statements)


def _scan(context, label, index, end, predicate):
    """A loop moving the i64 local `index` up to `end()` while its byte (a thunk) satisfies `predicate`."""
    return context.loop(
        label,
        context.if_(context.greater_or_equal(context.use(index), end()), context.break_(label)),
        context.if_(
            context.not_(predicate(lambda: _at(context, _text_parameter(context), context.use(index)))),
            context.break_(label),
        ),
        context.set(context.use(index), context.add(context.use(index), context.constant_i64(1))),
    )


def _find_pair(context, out, length, first, second):
    """Statements setting the i64 local `out` (bound already) to the first index of the two bytes `first`, `second` in
    the parameter `text` (of the length `length()`), -1 without one."""
    label = context.fresh("find")
    i = context.fresh("i")
    return [
        context.set(context.use(out), context.constant_i64(-1)),
        context.let(i, context.constant_i64(0)),
        context.loop(
            label,
            context.if_(
                context.greater_or_equal(context.add(context.use(i), context.constant_i64(1)), length()),
                context.break_(label),
            ),
            context.if_(
                context.equal(_at(context, _text_parameter(context), context.use(i)), byte(context, first)),
                context.if_(
                    context.equal(
                        _at(context, _text_parameter(context), context.add(context.use(i), context.constant_i64(1))),
                        byte(context, second),
                    ),
                    context.sequence(context.set(context.use(out), context.use(i)), context.break_(label)),
                ),
            ),
            context.set(context.use(i), context.add(context.use(i), context.constant_i64(1))),
        ),
    ]


def _find_byte(context, out, length, wanted):
    """Statements setting the i64 local `out` (bound already) to the first index of the byte `wanted` in `text`, -1."""
    label = context.fresh("find")
    i = context.fresh("i")
    return [
        context.set(context.use(out), context.constant_i64(-1)),
        context.let(i, context.constant_i64(0)),
        context.loop(
            label,
            context.if_(context.greater_or_equal(context.use(i), length()), context.break_(label)),
            context.if_(
                context.equal(_at(context, _text_parameter(context), context.use(i)), byte(context, wanted)),
                context.sequence(context.set(context.use(out), context.use(i)), context.break_(label)),
            ),
            context.set(context.use(i), context.add(context.use(i), context.constant_i64(1))),
        ),
    ]


# --- fields (jiff's `parse_fields`) ---

WHITESPACE, UNQUOTED, QUOTED, AFTER_QUOTE = 0, 1, 2, 3


@function("zic_fields_count", [("line", TEXT)], "i64", fallible=True, calls=["text_length", "text_byte"])
def zic_fields_count(context):
    """The number of fields of `line` (jiff's `parse_fields`: its length and NUL checks first, then its state
    machine over the bytes: a field's special bytes are ASCII, so bytes stand for jiff's chars)."""
    use = context.use
    line = lambda: context.parameter("line")  # noqa: E731
    current = lambda: use("current_byte")  # noqa: E731

    def state_is(state):
        return context.equal(use("state"), context.constant_i32(state))

    def to(state):
        return context.set(use("state"), context.constant_i32(state))

    count_up = context.set(use("count"), context.add(use("count"), context.constant_i64(1)))
    in_whitespace = context.if_(
        context.not_(_is_space(context, current)),
        context.if_(
            context.equal(current(), byte(context, "#")),
            context.return_(use("count")),
            context.if_(context.equal(current(), byte(context, '"')), to(QUOTED), to(UNQUOTED)),
        ),
    )
    in_unquoted = context.if_(
        _is_space(context, current),
        context.sequence(context.set(use("count"), context.add(use("count"), context.constant_i64(1))), to(WHITESPACE)),
        context.if_(
            context.equal(current(), byte(context, "#")),
            context.return_(context.add(use("count"), context.constant_i64(1))),
        ),
    )
    in_quoted = context.if_(context.equal(current(), byte(context, '"')), context.sequence(count_up, to(AFTER_QUOTE)))
    after_quote = context.sequence(
        context.if_(
            context.not_(_is_space(context, current)), context.fail("zic_expected_whitespace_after_quoted_field")
        ),
        to(WHITESPACE),
    )
    return context.sequence(
        context.let("length", _text_length(context, line())),
        context.if_(
            context.greater(use("length"), context.constant_i64(MAX_LINE_LENGTH)), context.fail("zic_line_max_length")
        ),
        context.let("i", context.constant_i64(0)),
        context.loop(
            "nul",
            context.if_(context.greater_or_equal(use("i"), use("length")), context.break_("nul")),
            context.if_(
                context.equal(_at(context, line(), use("i")), context.constant_i32(0)), context.fail("zic_line_nul")
            ),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        context.set(use("i"), context.constant_i64(0)),
        context.let("state", context.constant_i32(WHITESPACE)),
        context.let("count", context.constant_i64(0)),
        context.let("current_byte", context.constant_i32(0)),
        context.loop(
            "scan",
            context.if_(context.greater_or_equal(use("i"), use("length")), context.break_("scan")),
            context.set(use("current_byte"), _at(context, line(), use("i"))),
            context.if_(context.equal(current(), byte(context, "\n")), context.fail("zic_line_newline")),
            context.if_(
                state_is(WHITESPACE),
                in_whitespace,
                context.if_(state_is(UNQUOTED), in_unquoted, context.if_(state_is(QUOTED), in_quoted, after_quote)),
            ),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        context.if_(state_is(UNQUOTED), context.return_(context.add(use("count"), context.constant_i64(1)))),
        context.if_(state_is(QUOTED), context.fail("zic_expected_close_quote")),
        context.return_(use("count")),
    )


@function("zic_field_next", [("line", TEXT), ("position", "i64")], OPTION_FIELD, calls=["text_length", "text_byte"])
def zic_field_next(context):
    """The first field of `line` (a line `zic_fields_count` accepts) from the position `position` (at a field's end or
    the line's start), none when no more: a quoted field's bytes are those between its quotes, its `next` past the
    closing quote; an unquoted one ends at a space, a `#` or the end of the line."""
    use = context.use
    line = lambda: context.parameter("line")  # noqa: E731
    at = lambda i: _at(context, line(), i)  # noqa: E731

    def field(start, end, next_):
        return context.return_(context.some(OPTION_FIELD, context.new(FIELD, start=start, end=end, next=next_)))

    quoted = context.sequence(
        context.set(use("end"), context.add(use("start"), context.constant_i64(1))),
        context.loop(
            "quoted",
            context.if_(context.equal(at(use("end")), byte(context, '"')), context.break_("quoted")),
            context.set(use("end"), context.add(use("end"), context.constant_i64(1))),
        ),
        field(
            context.add(use("start"), context.constant_i64(1)),
            use("end"),
            context.add(use("end"), context.constant_i64(1)),
        ),
    )
    return context.sequence(
        context.let("length", _text_length(context, line())),
        context.let("start", context.parameter("position")),
        context.loop(
            "spaces",
            context.if_(
                context.greater_or_equal(use("start"), use("length")), context.return_(context.none(OPTION_FIELD))
            ),
            context.if_(context.not_(_is_space(context, lambda: at(use("start")))), context.break_("spaces")),
            context.set(use("start"), context.add(use("start"), context.constant_i64(1))),
        ),
        context.if_(context.equal(at(use("start")), byte(context, "#")), context.return_(context.none(OPTION_FIELD))),
        context.let("end", use("start")),
        context.if_(context.equal(at(use("start")), byte(context, '"')), quoted),
        context.loop(
            "unquoted",
            context.if_(context.greater_or_equal(use("end"), use("length")), context.break_("unquoted")),
            context.if_(_is_space(context, lambda: at(use("end"))), context.break_("unquoted")),
            context.if_(context.equal(at(use("end")), byte(context, "#")), context.break_("unquoted")),
            context.set(use("end"), context.add(use("end"), context.constant_i64(1))),
        ),
        field(use("start"), use("end"), use("end")),
    )


# --- numbers (jiff's `parse::i64`, `parse::bi64`) ---


@function("zic_parse_int", [("text", TEXT), ("start", "i64"), ("end", "i64")], PARSED_I64, calls=["text_byte"])
def zic_parse_int(context):
    """The decimal number of the bytes `start..end` of `text` (jiff's `parse::i64`: no digits, a byte not a digit, or
    beyond `i64::MAX`)."""
    use = context.use

    def error(variant, payload=None):
        return _return_error(context, PARSED_I64, context.enum(NUMBER_ERROR, variant, payload))

    return context.sequence(
        context.if_(context.equal(context.parameter("start"), context.parameter("end")), error("no_digits")),
        context.let("number", context.constant_i64(0)),
        context.let("i", context.parameter("start")),
        context.let("current_byte", context.constant_i32(0)),
        context.let("digit", context.constant_i64(0)),
        context.loop(
            "digits",
            context.if_(context.greater_or_equal(use("i"), context.parameter("end")), context.break_("digits")),
            context.set(use("current_byte"), _at(context, _text_parameter(context), use("i"))),
            context.if_(
                context.not_(_is_digit(context, lambda: use("current_byte"))),
                error("invalid_digit", use("current_byte")),
            ),
            context.set(use("digit"), context.wrap(context.subtract(use("current_byte"), byte(context, "0")), "i64")),
            # `checked_mul(10)` then `checked_add(digit)`
            context.if_(
                context.greater(
                    use("number"),
                    context.divide(
                        context.subtract(context.constant_i64(I64_MAX), use("digit")), context.constant_i64(10)
                    ),
                ),
                error("too_big"),
            ),
            context.set(
                use("number"), context.add(context.multiply(use("number"), context.constant_i64(10)), use("digit"))
            ),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        _return_ok(context, PARSED_I64, use("number")),
    )


def _bounded(context, start, end, low, high, on_error):
    """The number of the bytes `start()..end()` of `text` within `low..=high` (jiff's `parse::bi64`), an i64; a number
    error leaves with `on_error(number error)`."""
    name = context.fresh("number")
    value = _ok_payload(context, context.call("zic_parse_int", _text_parameter(context), start(), end()), on_error)
    return [
        context.let(name, value),
        context.if_(
            context.or_(
                context.less(context.use(name), context.constant_i64(low)),
                context.greater(context.use(name), context.constant_i64(high)),
            ),
            on_error(context.enum(NUMBER_ERROR, "range")),
        ),
    ], name


@function("zic_parse_year", [("text", TEXT)], PARSED_I16, calls=["text_length", "text_byte", "zic_parse_int"])
def zic_parse_year(context):
    """jiff's `parse_year`: an optional `-`, then a year within -9999..=9999."""
    use = context.use
    statements, year = _bounded(
        context,
        lambda: use("start"),
        lambda: use("length"),
        -9999,
        9999,
        lambda builder: _return_error(context, PARSED_I16, builder),
    )
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.let("start", context.constant_i64(0)),
        context.let("sign", context.constant_i64(1)),
        context.if_(
            context.greater(use("length"), context.constant_i64(0)),
            context.if_(
                context.equal(_at(context, _text_parameter(context), context.constant_i64(0)), byte(context, "-")),
                context.sequence(
                    context.set(use("start"), context.constant_i64(1)),
                    context.set(use("sign"), context.constant_i64(-1)),
                ),
            ),
        ),
        *statements,
        _return_ok(context, PARSED_I16, context.wrap(context.multiply(use("sign"), use(year)), "i16")),
    )


@function("zic_parse_day", [("text", TEXT)], PARSED_I8, calls=["text_length", "zic_parse_int"])
def zic_parse_day(context):
    """jiff's `parse_day`: a day within 1..=31."""
    statements, day = _bounded(
        context,
        lambda: context.constant_i64(0),
        lambda: _text_length(context, _text_parameter(context)),
        1,
        31,
        lambda builder: _return_error(context, PARSED_I8, builder),
    )
    return context.sequence(*statements, _return_ok(context, PARSED_I8, context.wrap(context.use(day), "i8")))


# --- names of months and weekdays ---

MONTHS = [
    ("January", "Ja"),
    ("February", "F"),
    ("March", "Mar"),
    ("April", "Ap"),
    ("May", "May"),
    ("June", "Jun"),
    ("July", "Jul"),
    ("August", "Au"),
    ("September", "S"),
    ("October", "O"),
    ("November", "N"),
    ("December", "D"),
]

WEEKDAY_PREFIXES = ["M", "Tu", "W", "Th", "F", "Sa", "Su"]


def _named(context, option_type, names):
    """The body choosing among `names` ((name, prefix, value thunk)): the value of the first name `text` abbreviates
    (to at least its prefix), none for none of them."""
    length = lambda: context.use("length")  # noqa: E731
    checks = [
        context.if_(
            _abbreviates(context, lambda: _text_parameter(context), length, name, prefix),
            context.return_(context.some(option_type, value())),
        )
        for name, prefix, value in names
    ]
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        *checks,
        context.return_(context.none(option_type)),
    )


@function("zic_parse_month", [("text", TEXT)], option("i8"), calls=["text_length", "text_byte"])
def zic_parse_month(context):
    """jiff's `RuleInP`: a month's name, abbreviated to at least its prefix (none for no month's)."""
    return _named(
        context,
        option("i8"),
        [
            (month_name, prefix, lambda i=i: context.constant(i + 1, "i8"))
            for i, (month_name, prefix) in enumerate(MONTHS)
        ],
    )


@function("zic_parse_weekday", [("text", TEXT)], option(WEEKDAY), calls=["text_length", "text_byte"])
def zic_parse_weekday(context):
    """jiff's `parse_weekday`: a weekday's name, abbreviated to at least its prefix."""
    names = [
        (weekday.capitalize(), prefix, lambda weekday=weekday: context.enum(WEEKDAY, weekday))
        for weekday, prefix in zip(WEEKDAYS, WEEKDAY_PREFIXES)
    ]
    return _named(context, option(WEEKDAY), names)


# --- the ON field (jiff's `RuleOnP`) ---


@function(
    "zic_parse_on",
    [("text", TEXT)],
    PARSED_ON,
    calls=["text_length", "text_byte", "text_slice", "zic_parse_weekday", "zic_parse_day"],
)
def zic_parse_on(context):
    """A day of the month: `lastSun`, `Sun<=25`, `Sun>=8` or a day (`5`); the day isn't checked against a month."""
    use = context.use
    length = lambda: use("length")  # noqa: E731

    def error(variant, payload=None):
        return _return_error(context, PARSED_ON, context.enum(ON_ERROR, variant, payload))

    def weekday(start, end):
        name = context.fresh("weekday")
        return context.match(
            context.call("zic_parse_weekday", _substring(context, _text_parameter(context), start, end)),
            [("some", context.use(name)), ("none", error("unrecognized_day_of_week"))],
            bind=name,
        )

    def day(text):
        return _ok_payload(context, context.call("zic_parse_day", text), lambda builder: error("day", builder))

    def relative(variant):
        """`<weekday><op><day>` with the operator at `operator_index`."""
        return context.sequence(
            context.let("weekday", weekday(context.constant_i64(0), use("operator_index"))),
            context.let(
                "day",
                day(
                    _substring(
                        context,
                        _text_parameter(context),
                        context.add(use("operator_index"), context.constant_i64(2)),
                        length(),
                    )
                ),
            ),
            _return_ok(
                context,
                PARSED_ON,
                context.enum(RULE_ON, variant, context.new(WEEKDAY_DAY, weekday=use("weekday"), day=use("day"))),
            ),
        )

    last = context.block(
        "last",
        context.if_(
            context.less(length(), context.constant_i64(4)), context.yield_("last", context.constant(False, "bool"))
        ),
        *[
            context.if_(
                context.not_equal(_at(context, _text_parameter(context), context.constant_i64(i)), byte(context, ch)),
                context.yield_("last", context.constant(False, "bool")),
            )
            for i, ch in enumerate("last")
        ],
        context.yield_("last", context.constant(True, "bool")),
    )
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.if_(
            last,
            _return_ok(context, PARSED_ON, context.enum(RULE_ON, "last", weekday(context.constant_i64(4), length()))),
        ),
        context.let("operator_index", context.constant_i64(0)),
        *_find_pair(context, "operator_index", length, "<", "="),
        context.if_(context.greater_or_equal(use("operator_index"), context.constant_i64(0)), relative("on_or_before")),
        *_find_pair(context, "operator_index", length, ">", "="),
        context.if_(context.greater_or_equal(use("operator_index"), context.constant_i64(0)), relative("on_or_after")),
        context.let("i", context.constant_i64(0)),
        _scan(context, "digits", "i", length, lambda value: _is_digit(context, value)),
        context.if_(
            context.equal(use("i"), length()),
            _return_ok(context, PARSED_ON, context.enum(RULE_ON, "day", day(_text_parameter(context)))),
        ),
        error("unrecognized_format"),
    )


# --- times (jiff's `parse_duration`, `RuleAtP`, `RuleSaveP`) ---


@function("zic_parse_duration", [("text", TEXT)], PARSED_DURATION, calls=["text_length", "text_byte", "zic_parse_int"])
def zic_parse_duration(context):
    """`[-]H+[:M+[:S+[.N+]]]` (a lone `-` is zero): hours within jiff's span hours, minutes and seconds within
    0..=59, at most nine fraction digits."""
    use = context.use
    length = lambda: use("length")  # noqa: E731

    def error(variant, payload=None):
        return _return_error(context, PARSED_DURATION, context.enum(DURATION_ERROR, variant, payload))

    def done():
        return _return_ok(
            context,
            PARSED_DURATION,
            context.new(SIGNED_DURATION, secs=use("seconds"), nanos=context.constant(0, "i32")),
        )

    def component(missing, variant, high, scale):
        """The digits at `position` (`missing` without any) as the component `variant`, within `0..=high`, added to
        `seconds` times `scale`; returns when the text ends after it."""
        statements, value = _bounded(
            context,
            lambda: use("position"),
            lambda: use("digits_end"),
            0,
            high,
            lambda builder: error(variant, builder),
        )
        return [
            context.set(use("digits_end"), use("position")),
            _scan(context, context.fresh("digits"), "digits_end", length, lambda value: _is_digit(context, value)),
            context.if_(context.equal(use("digits_end"), use("position")), error(missing)),
            *statements,
            context.set(
                use("seconds"),
                context.add(
                    use("seconds"),
                    context.multiply(context.multiply(use("sign"), use(value)), context.constant_i64(scale)),
                ),
            ),
            context.set(use("position"), use("digits_end")),
            context.if_(context.equal(use("position"), length()), done()),
        ]

    def separator(ch, variant):
        return [
            context.if_(
                context.not_equal(_at(context, _text_parameter(context), use("position")), byte(context, ch)),
                error(variant),
            ),
            context.set(use("position"), context.add(use("position"), context.constant_i64(1))),
        ]

    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.let("sign", context.constant_i64(1)),
        context.let("position", context.constant_i64(0)),
        context.let("digits_end", context.constant_i64(0)),
        context.let("seconds", context.constant_i64(0)),
        context.if_(
            context.greater(length(), context.constant_i64(0)),
            context.if_(
                context.equal(_at(context, _text_parameter(context), context.constant_i64(0)), byte(context, "-")),
                context.sequence(
                    context.if_(context.equal(length(), context.constant_i64(1)), done()),
                    context.set(use("sign"), context.constant_i64(-1)),
                    context.set(use("position"), context.constant_i64(1)),
                ),
            ),
        ),
        *component("expected_time_one_hour", "hour", SPAN_HOURS_MAX, 3600),
        *separator(":", "expected_colon_after_hour"),
        *component("expected_minute_after_hours", "minute", 59, 60),
        *separator(":", "expected_colon_after_minute"),
        *component("expected_second_after_minutes", "second", 59, 1),
        *separator(".", "expected_dot_after_seconds"),
        context.set(use("digits_end"), use("position")),
        _scan(context, "fraction", "digits_end", length, lambda value: _is_digit(context, value)),
        context.if_(context.equal(use("digits_end"), use("position")), error("expected_nanosecond_digits")),
        context.if_(
            context.greater(context.subtract(use("digits_end"), use("position")), context.constant_i64(9)),
            error("nanosecond_too_many_digits"),
        ),
        # `parse::fraction`: the digits, padded to nine
        context.let("nanoseconds", context.constant_i64(0)),
        context.let("digit_index", context.constant_i64(0)),
        context.loop(
            "fraction_value",
            context.if_(
                context.greater_or_equal(use("digit_index"), context.constant_i64(9)), context.break_("fraction_value")
            ),
            context.set(use("nanoseconds"), context.multiply(use("nanoseconds"), context.constant_i64(10))),
            context.if_(
                context.less(context.add(use("position"), use("digit_index")), use("digits_end")),
                context.set(
                    use("nanoseconds"),
                    context.add(
                        use("nanoseconds"),
                        context.wrap(
                            context.subtract(
                                _at(
                                    context, _text_parameter(context), context.add(use("position"), use("digit_index"))
                                ),
                                byte(context, "0"),
                            ),
                            "i64",
                        ),
                    ),
                ),
            ),
            context.set(use("digit_index"), context.add(use("digit_index"), context.constant_i64(1))),
        ),
        context.if_(context.not_equal(use("digits_end"), length()), error("unrecognized_trailing")),
        _return_ok(
            context,
            PARSED_DURATION,
            context.new(
                SIGNED_DURATION,
                secs=use("seconds"),
                nanos=context.wrap(context.multiply(use("sign"), use("nanoseconds")), "i32"),
            ),
        ),
    )


def _time_function(name, parsed, struct_, suffix_enum, suffixes):
    """The function `name` parsing an AT or SAVE field: a duration and an optional one-letter suffix
    (`suffixes`: (letter, variant))."""

    @function(name, [("text", TEXT)], parsed, calls=["text_length", "text_byte", "text_slice", "zic_parse_duration"])
    def gen(context):
        use = context.use

        def error(variant, payload=None):
            return _return_error(context, parsed, context.enum(TIME_ERROR, variant, payload))

        def duration(text):
            return _ok_payload(
                context, context.call("zic_parse_duration", text), lambda builder: error("duration", builder)
            )

        option_suffix = option(suffix_enum)
        suffix = context.block(
            "suffix",
            *[
                context.if_(
                    context.equal(use("last"), byte(context, ch)),
                    context.yield_("suffix", context.enum(suffix_enum, variant)),
                )
                for ch, variant in suffixes
            ],
            error("unrecognized_suffix"),
        )
        with_suffix = context.sequence(
            context.let(
                "duration",
                duration(
                    _substring(
                        context,
                        _text_parameter(context),
                        context.constant_i64(0),
                        context.subtract(use("length"), context.constant_i64(1)),
                    )
                ),
            ),
            context.let("suffix_value", suffix),
            _return_ok(
                context,
                parsed,
                context.new(struct_, dur=use("duration"), suffix=context.some(option_suffix, use("suffix_value"))),
            ),
        )
        return context.sequence(
            context.let("length", _text_length(context, _text_parameter(context))),
            context.if_(context.equal(use("length"), context.constant_i64(0)), error("empty")),
            context.let(
                "last", _at(context, _text_parameter(context), context.subtract(use("length"), context.constant_i64(1)))
            ),
            # jiff's `split_at(len - 1)` panics inside a character: a last byte beyond ASCII
            context.if_(
                context.greater_or_equal(use("last"), context.constant_i32(0x80)), error("last_char_multibyte")
            ),
            context.if_(_is_alpha(context, lambda: use("last")), with_suffix),
            _return_ok(
                context,
                parsed,
                context.new(struct_, dur=duration(_text_parameter(context)), suffix=context.none(option_suffix)),
            ),
        )


_time_function(
    "zic_parse_at",
    PARSED_AT,
    RULE_AT,
    AT_SUFFIX,
    [("w", "wall"), ("s", "standard"), ("u", "universal"), ("g", "universal"), ("z", "universal")],
)
_time_function("zic_parse_save", PARSED_SAVE, RULE_SAVE, SAVE_SUFFIX, [("s", "standard"), ("d", "dst")])


# --- names, rules, formats ---


@function("zic_check_rule_name", [("text", TEXT)], option(NAME_ERROR), calls=["text_length", "text_byte"])
def zic_check_rule_name(context):
    """jiff's `RuleNameP`: the error of a rule name (empty, or starting with a digit, `+` or `-`), none for a good
    one."""
    one = option(NAME_ERROR)
    current = lambda: _at(context, _text_parameter(context), context.constant_i64(0))  # noqa: E731
    return context.sequence(
        context.if_(
            context.equal(_text_length(context, _text_parameter(context)), context.constant_i64(0)),
            context.return_(context.some(one, context.enum(NAME_ERROR, "empty"))),
        ),
        context.if_(
            context.or_(
                _is_digit(context, current),
                context.or_(context.equal(current(), byte(context, "+")), context.equal(current(), byte(context, "-"))),
            ),
            context.return_(context.some(one, context.enum(NAME_ERROR, "begin"))),
        ),
        context.return_(context.none(one)),
    )


@function(
    "zic_check_zone_name", [("text", TEXT)], option(ZONE_NAME_ERROR), calls=["text_length", "text_byte", "text_slice"]
)
def zic_check_zone_name(context):
    """jiff's `ZoneNameP`: the error of a zone name (empty, or a `/`-separated component `.` or `..`), none for a
    good one."""
    use = context.use
    one = option(ZONE_NAME_ERROR)
    at = lambda i: _at(context, _text_parameter(context), i)  # noqa: E731
    size = lambda: context.subtract(use("i"), use("component_start"))  # noqa: E731
    dot = lambda i: context.equal(at(i), byte(context, "."))  # noqa: E731
    dots = context.if_(
        context.equal(size(), context.constant_i64(1)),
        dot(use("component_start")),
        context.if_(
            context.equal(size(), context.constant_i64(2)),
            context.if_(
                dot(use("component_start")),
                dot(context.add(use("component_start"), context.constant_i64(1))),
                context.constant(False, "bool"),
            ),
            context.constant(False, "bool"),
        ),
    )
    bad = context.return_(
        context.some(
            one,
            context.enum(
                ZONE_NAME_ERROR,
                "component_dots",
                _substring(context, _text_parameter(context), use("component_start"), use("i")),
            ),
        )
    )
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.if_(
            context.equal(use("length"), context.constant_i64(0)),
            context.return_(context.some(one, context.enum(ZONE_NAME_ERROR, "empty"))),
        ),
        context.let("component_start", context.constant_i64(0)),
        context.let("i", context.constant_i64(0)),
        context.loop(
            "components",
            context.if_(
                context.if_(
                    context.equal(use("i"), use("length")),
                    context.constant(True, "bool"),
                    context.equal(at(use("i")), byte(context, "/")),
                ),
                context.sequence(
                    context.if_(dots, bad),
                    context.if_(context.equal(use("i"), use("length")), context.break_("components")),
                    context.set(use("component_start"), context.add(use("i"), context.constant_i64(1))),
                ),
            ),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        context.return_(context.none(one)),
    )


@function(
    "zic_parse_zone_rules",
    [("text", TEXT)],
    PARSED_RULES,
    calls=["text_length", "text_byte", "zic_parse_save", "zic_check_rule_name"],
)
def zic_parse_zone_rules(context):
    """jiff's `ZoneRulesP`: `-` (none), a SAVE (starting with `-` or a digit) or a rule name."""
    use = context.use

    def error(variant, payload):
        return _return_error(context, PARSED_RULES, context.enum(RULES_ERROR, variant, payload))

    current = lambda: _at(context, _text_parameter(context), context.constant_i64(0))  # noqa: E731
    save = context.sequence(
        context.if_(
            context.and_(
                context.equal(use("length"), context.constant_i64(1)), context.equal(current(), byte(context, "-"))
            ),
            _return_ok(context, PARSED_RULES, context.enum(ZONE_RULES, "none")),
        ),
        context.let(
            "save",
            _ok_payload(
                context,
                context.call("zic_parse_save", _text_parameter(context)),
                lambda builder: error("save", builder),
            ),
        ),
        _return_ok(context, PARSED_RULES, context.enum(ZONE_RULES, "save", use("save"))),
    )
    is_save = context.if_(
        context.equal(use("length"), context.constant_i64(0)),
        context.constant(False, "bool"),
        context.or_(context.equal(current(), byte(context, "-")), _is_digit(context, current)),
    )
    name = context.fresh("error")
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.if_(is_save, save),
        context.match(
            context.call("zic_check_rule_name", _text_parameter(context)),
            [
                ("some", error("name", context.use(name))),
                (
                    "none",
                    _return_ok(context, PARSED_RULES, context.enum(ZONE_RULES, "named", _text_parameter(context))),
                ),
            ],
            bind=name,
        ),
    )


@function(
    "zic_check_abbreviation",
    [("text", TEXT), ("start", "i64"), ("end", "i64")],
    option(FORMAT_ERROR),
    calls=["text_byte"],
)
def zic_check_abbreviation(context):
    """jiff's `check_abbrev` of the bytes `start..end` of `text`: not empty, only `+`, `-` and ASCII alphanumerics."""
    use = context.use
    one = option(FORMAT_ERROR)
    current = lambda: use("current_byte")  # noqa: E731
    good = context.or_(
        context.or_(_is_alpha(context, current), _is_digit(context, current)),
        context.or_(context.equal(current(), byte(context, "+")), context.equal(current(), byte(context, "-"))),
    )
    return context.sequence(
        context.if_(
            context.equal(context.parameter("start"), context.parameter("end")),
            context.return_(context.some(one, context.enum(FORMAT_ERROR, "empty_abbreviation"))),
        ),
        context.let("i", context.parameter("start")),
        context.let("current_byte", context.constant_i32(0)),
        context.loop(
            "bytes",
            context.if_(context.greater_or_equal(use("i"), context.parameter("end")), context.break_("bytes")),
            context.set(use("current_byte"), _at(context, _text_parameter(context), use("i"))),
            context.if_(
                context.not_(good),
                context.return_(context.some(one, context.enum(FORMAT_ERROR, "invalid_abbreviation"))),
            ),
            context.set(use("i"), context.add(use("i"), context.constant_i64(1))),
        ),
        context.return_(context.none(one)),
    )


@function(
    "zic_parse_format",
    [("text", TEXT)],
    PARSED_FORMAT,
    calls=["text_length", "text_byte", "text_slice", "zic_check_abbreviation"],
)
def zic_parse_format(context):
    """jiff's `ZoneFormatP`: `%z`, `<before>%s<after>`, `<std>/<dst>` or a fixed abbreviation."""
    use = context.use
    length = lambda: use("length")  # noqa: E731

    def check(start, end):
        name = context.fresh("error")
        return context.match(
            context.call("zic_check_abbreviation", _text_parameter(context), start, end),
            [("some", _return_error(context, PARSED_FORMAT, context.use(name))), ("none", context.sequence())],
            bind=name,
        )

    def split(width, variant, struct_, first_field, second_field):
        return context.if_(
            context.greater_or_equal(use("separator_index"), context.constant_i64(0)),
            context.sequence(
                check(context.constant_i64(0), use("separator_index")),
                check(context.add(use("separator_index"), context.constant_i64(width)), length()),
                _return_ok(
                    context,
                    PARSED_FORMAT,
                    context.enum(
                        ZONE_FORMAT,
                        variant,
                        context.new(
                            struct_,
                            **{
                                first_field: _substring(
                                    context, _text_parameter(context), context.constant_i64(0), use("separator_index")
                                ),
                                second_field: _substring(
                                    context,
                                    _text_parameter(context),
                                    context.add(use("separator_index"), context.constant_i64(width)),
                                    length(),
                                ),
                            },
                        ),
                    ),
                ),
            ),
        )

    is_offset = context.if_(
        context.equal(length(), context.constant_i64(2)),
        context.if_(
            context.equal(_at(context, _text_parameter(context), context.constant_i64(0)), byte(context, "%")),
            context.equal(_at(context, _text_parameter(context), context.constant_i64(1)), byte(context, "z")),
            context.constant(False, "bool"),
        ),
        context.constant(False, "bool"),
    )
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.if_(is_offset, _return_ok(context, PARSED_FORMAT, context.enum(ZONE_FORMAT, "offset"))),
        context.let("separator_index", context.constant_i64(0)),
        *_find_pair(context, "separator_index", length, "%", "s"),
        split(2, "variable", FORMAT_VARIABLE, "before", "after"),
        *_find_byte(context, "separator_index", length, "/"),
        split(1, "pair", FORMAT_PAIR, "std", "dst"),
        check(context.constant_i64(0), length()),
        _return_ok(context, PARSED_FORMAT, context.enum(ZONE_FORMAT, "static", _text_parameter(context))),
    )


@function("zic_parse_rule_to", [("text", TEXT)], PARSED_TO, calls=["text_length", "text_byte", "zic_parse_year"])
def zic_parse_rule_to(context):
    """jiff's `RuleToP`: `max[imum]`, `o[nly]` or a year."""
    length = lambda: context.use("length")  # noqa: E731
    return context.sequence(
        context.let("length", _text_length(context, _text_parameter(context))),
        context.if_(
            _abbreviates(context, lambda: _text_parameter(context), length, "maximum", "m"),
            _return_ok(context, PARSED_TO, context.enum(RULE_TO, "max")),
        ),
        context.if_(
            _abbreviates(context, lambda: _text_parameter(context), length, "only", "o"),
            _return_ok(context, PARSED_TO, context.enum(RULE_TO, "only")),
        ),
        context.let(
            "year",
            _ok_payload(
                context,
                context.call("zic_parse_year", _text_parameter(context)),
                lambda builder: _return_error(context, PARSED_TO, builder),
            ),
        ),
        _return_ok(context, PARSED_TO, context.enum(RULE_TO, "year", context.use("year"))),
    )


# --- lines ---


def _line_parameter(context):
    return context.parameter("line")


def _text(context, field):
    """The text of the field local `field` (a `zic_field`) of the parameter `line`."""
    return _substring(
        context,
        _line_parameter(context),
        context.get(context.use(field), "start"),
        context.get(context.use(field), "end"),
    )


def _fields(context, names, position, missing, body):
    """Binds the fields `names` (`zic_field` locals) one after the other from the position `position()` of `line`, then
    `body()`; `missing(k)` when the line has only `k` of them."""

    def bind_from(i, at):
        if i == len(names):
            return body()
        return context.match(
            context.call("zic_field_next", _line_parameter(context), at()),
            [("some", bind_from(i + 1, lambda: context.get(context.use(names[i]), "next"))), ("none", missing(i))],
            bind=names[i],
        )

    return bind_from(0, position)


@function(
    "zic_parse_until",
    [("line", TEXT), ("position", "i64")],
    PARSED_UNTIL,
    calls=["text_slice", "zic_field_next", "zic_parse_year", "zic_parse_month", "zic_parse_on", "zic_parse_at"],
)
def zic_parse_until(context):
    """jiff's `ZoneUntilP`: the UNTIL fields of `line` from `position`: a year, then optionally a month, a day and a
    time, nothing after."""
    use = context.use

    def error(variant, payload=None):
        return _return_error(context, PARSED_UNTIL, context.enum(UNTIL_ERROR, variant, payload))

    def ok(variant, value):
        return _return_ok(context, PARSED_UNTIL, context.enum(ZONE_UNTIL, variant, value))

    def next_(field, name, then, none):
        """Binds the next field after `field` to `name`, then `then`; `none` when there is none."""
        return context.match(
            context.call("zic_field_next", _line_parameter(context), context.get(use(field), "next")),
            [("some", then), ("none", none)],
            bind=name,
        )

    month = context.fresh("month")
    time = context.sequence(
        context.let(
            "time",
            _ok_payload(
                context,
                context.call("zic_parse_at", _text(context, "time_field")),
                lambda builder: error("time", builder),
            ),
        ),
        next_(
            "time_field",
            "extra_field",
            error("expected_nothing_after_time"),
            ok(
                "year_month_day_time",
                context.new(
                    UNTIL_YEAR_MONTH_DAY_TIME,
                    year=use("year"),
                    month=use("month"),
                    day=use("day"),
                    duration=use("time"),
                ),
            ),
        ),
    )
    day = context.sequence(
        context.let(
            "day",
            _ok_payload(
                context,
                context.call("zic_parse_on", _text(context, "day_field")),
                lambda builder: error("day", builder),
            ),
        ),
        next_(
            "day_field",
            "time_field",
            time,
            ok(
                "year_month_day",
                context.new(UNTIL_YEAR_MONTH_DAY, year=use("year"), month=use("month"), day=use("day")),
            ),
        ),
    )
    month_ = context.sequence(
        context.let(
            "month",
            context.match(
                context.call("zic_parse_month", _text(context, "month_field")),
                [("some", use(month)), ("none", error("month"))],
                bind=month,
            ),
        ),
        next_(
            "month_field",
            "day_field",
            day,
            ok("year_month", context.new(UNTIL_YEAR_MONTH, year=use("year"), month=use("month"))),
        ),
    )
    year = context.sequence(
        context.let(
            "year",
            _ok_payload(
                context,
                context.call("zic_parse_year", _text(context, "year_field")),
                lambda builder: error("year", builder),
            ),
        ),
        next_("year_field", "month_field", month_, ok("year", use("year"))),
    )
    return context.match(
        context.call("zic_field_next", _line_parameter(context), context.parameter("position")),
        [("some", year), ("none", error("expected_year"))],
        bind="year_field",
    )


@function(
    "zic_parse_rule",
    [("line", TEXT), ("position", "i64")],
    RULE,
    fallible=True,
    calls=[
        "text_byte",
        "text_slice",
        "zic_field_next",
        "zic_check_rule_name",
        "zic_parse_year",
        "zic_parse_rule_to",
        "zic_parse_month",
        "zic_parse_on",
        "zic_parse_at",
        "zic_parse_save",
    ],
)
def zic_parse_rule(context):
    """jiff's `RuleP`: the nine fields of a `Rule` line after its keyword (from `position`): NAME FROM TO - IN ON AT
    SAVE LETTER/S (the fourth is reserved, ignored); fails with `zic_rule_line`."""
    use = context.use
    names = [
        "name_field",
        "from_field",
        "to_field",
        "reserved_field",
        "in_field",
        "on_field",
        "at_field",
        "save_field",
        "letters_field",
    ]

    def fail(variant, payload=None):
        return context.fail("zic_rule_line", context.enum(RULE_ERROR, variant, payload))

    def field(name, gen, variant):
        return _ok_payload(context, context.call(gen, _text(context, name)), lambda builder: fail(variant, builder))

    def more():
        """Ten fields or more: their number."""
        return context.sequence(
            context.let("field_count", context.constant_i64(9)),
            context.let("next_position", context.get(use("letters_field"), "next")),
            context.loop(
                "count",
                context.match(
                    context.call("zic_field_next", _line_parameter(context), use("next_position")),
                    [
                        (
                            "some",
                            context.sequence(
                                context.set(
                                    use("field_count"), context.add(use("field_count"), context.constant_i64(1))
                                ),
                                context.set(use("next_position"), context.get(use("extra_field"), "next")),
                            ),
                        ),
                        ("none", context.break_("count")),
                    ],
                    bind="extra_field",
                ),
            ),
            fail("expected_nine_fields", use("field_count")),
        )

    def body():
        letters_dash = context.if_(
            context.equal(
                context.get(use("letters_field"), "end"),
                context.add(context.get(use("letters_field"), "start"), context.constant_i64(1)),
            ),
            context.equal(
                _at(context, _line_parameter(context), context.get(use("letters_field"), "start")), byte(context, "-")
            ),
            context.constant(False, "bool"),
        )
        name_error = context.fresh("error")
        month = context.fresh("month")
        rule = context.new(
            RULE,
            name=_text(context, "name_field"),
            **{"from": use("from")},
            to=use("to"),
            inn=use("inn"),
            on=use("on"),
            at=use("at"),
            save=use("save"),
            letters=context.if_(
                letters_dash,
                _substring(context, _line_parameter(context), context.constant_i64(0), context.constant_i64(0)),
                _text(context, "letters_field"),
            ),
        )
        return context.match(
            context.call("zic_field_next", _line_parameter(context), context.get(use("letters_field"), "next")),
            [
                ("some", more()),
                (
                    "none",
                    context.sequence(
                        context.match(
                            context.call("zic_check_rule_name", _text(context, "name_field")),
                            [("some", fail("name", use(name_error))), ("none", context.sequence())],
                            bind=name_error,
                        ),
                        context.let("from", field("from_field", "zic_parse_year", "from")),
                        context.let("to", field("to_field", "zic_parse_rule_to", "to")),
                        context.let(
                            "inn",
                            context.match(
                                context.call("zic_parse_month", _text(context, "in_field")),
                                [("some", use(month)), ("none", fail("inn"))],
                                bind=month,
                            ),
                        ),
                        context.let("on", field("on_field", "zic_parse_on", "on")),
                        context.let("at", field("at_field", "zic_parse_at", "at")),
                        context.let("save", field("save_field", "zic_parse_save", "save")),
                        context.return_(rule),
                    ),
                ),
            ],
            bind="extra_field",
        )

    return _fields(
        context,
        names,
        lambda: context.parameter("position"),
        lambda count: fail("expected_nine_fields", context.constant_i64(count)),
        body,
    )


def _zone_function(name, struct_, top, missing, with_name):
    """The function `name` parsing a zone line's fields from `position` (`with_name`: a first line, NAME first) into
    `struct_`, failing with the error variant `top` (`missing`: its field count error)."""
    fields = (["name_field"] if with_name else []) + ["stdoff_field", "rules_field", "format_field"]
    calls = ["text_slice", "zic_field_next", "zic_parse_duration", "zic_parse_zone_rules", "zic_parse_format"]
    calls += ["zic_parse_until"] + (["zic_check_zone_name"] if with_name else [])

    @function(name, [("line", TEXT), ("position", "i64")], struct_, fallible=True, calls=calls)
    def gen(context):
        use = context.use

        def fail(variant, payload=None):
            return context.fail(top, context.enum(ZONE_ERROR, variant, payload))

        def field(field_name, gen_name, variant):
            return _ok_payload(
                context, context.call(gen_name, _text(context, field_name)), lambda builder: fail(variant, builder)
            )

        def body():
            until = context.fresh("until")
            name_error = context.fresh("error")
            named = {"name": _text(context, "name_field")} if with_name else {}
            check_name = [
                context.match(
                    context.call("zic_check_zone_name", _text(context, "name_field")),
                    [("some", fail("name", use(name_error))), ("none", context.sequence())],
                    bind=name_error,
                )
                for _ in range(1 if with_name else 0)
            ]
            parsed_until = _ok_payload(
                context,
                context.call("zic_parse_until", _line_parameter(context), context.get(use("format_field"), "next")),
                lambda builder: fail("until", builder),
            )
            return context.sequence(
                *check_name,
                context.let("stdoff", field("stdoff_field", "zic_parse_duration", "stdoff")),
                context.let("rules", field("rules_field", "zic_parse_zone_rules", "rules")),
                context.let("format", field("format_field", "zic_parse_format", "format")),
                context.let(
                    "until",
                    context.match(
                        context.call(
                            "zic_field_next", _line_parameter(context), context.get(use("format_field"), "next")
                        ),
                        [("some", context.some(OPTION_UNTIL, parsed_until)), ("none", context.none(OPTION_UNTIL))],
                        bind=until,
                    ),
                ),
                context.return_(
                    context.new(
                        struct_,
                        **named,
                        stdoff=use("stdoff"),
                        rules=use("rules"),
                        format=use("format"),
                        until=use("until"),
                    )
                ),
            )

        return _fields(context, fields, lambda: context.parameter("position"), lambda count: fail(missing), body)


_zone_function("zic_parse_zone_first", ZONE_FIRST, "zic_zone_first", "expected_first_four_fields", True)
_zone_function(
    "zic_parse_zone_continuation",
    ZONE_CONTINUATION,
    "zic_zone_continuation",
    "expected_continuation_three_fields",
    False,
)


@function(
    "zic_parse_link",
    [("line", TEXT), ("position", "i64")],
    LINK,
    fallible=True,
    calls=["text_slice", "zic_field_next", "zic_check_zone_name"],
)
def zic_parse_link(context):
    """jiff's `LinkP`: exactly two fields after the keyword (from `position`), TARGET and LINK-NAME."""
    use = context.use

    def fail(variant, payload=None):
        return context.fail("zic_link_line", context.enum(LINK_ERROR, variant, payload))

    def check(field, variant):
        name = context.fresh("error")
        return context.match(
            context.call("zic_check_zone_name", _text(context, field)),
            [("some", fail(variant, use(name))), ("none", context.sequence())],
            bind=name,
        )

    def body():
        return context.match(
            context.call("zic_field_next", _line_parameter(context), context.get(use("name_field"), "next")),
            [
                ("some", fail("expected_two_fields")),
                (
                    "none",
                    context.sequence(
                        check("target_field", "target"),
                        check("name_field", "name"),
                        context.return_(
                            context.new(LINK, target=_text(context, "target_field"), name=_text(context, "name_field"))
                        ),
                    ),
                ),
            ],
            bind="extra_field",
        )

    return _fields(
        context,
        ["target_field", "name_field"],
        lambda: context.parameter("position"),
        lambda count: fail("expected_two_fields"),
        body,
    )


@function(
    "zic_parse_line",
    [("continuation_zone_for", OPTION_TEXT), ("line", TEXT)],
    LINE,
    fallible=True,
    calls=[
        "text_byte",
        "text_slice",
        "zic_fields_count",
        "zic_field_next",
        "zic_parse_rule",
        "zic_parse_zone_first",
        "zic_parse_zone_continuation",
        "zic_parse_link",
    ],
)
def zic_parse_line(context):
    """jiff's `ZicP::parse_one` of one line (`FieldParser::read_next_fields` first): the line's entry, none for a
    line without fields, and the zone a continuation line is expected for next (`continuation_zone_for`, the state
    jiff's parser keeps between lines: with it, the line is that zone's continuation line, whatever it holds)."""
    use = context.use
    option_entry = option(ENTRY)

    def line_of(entry, state):
        return context.return_(context.new(LINE, entry=entry, continuation_zone_for=state))

    def until_state(zone, name):
        """The state after a zone line: its zone's name (`name()`) when it has an UNTIL."""
        until = context.fresh("until")
        return context.match(
            context.get(use(zone), "until"),
            [("some", context.some(OPTION_TEXT, name())), ("none", context.none(OPTION_TEXT))],
            bind=until,
        )

    def kind(keyword, prefix):
        return _abbreviates(
            context, lambda: _text(context, "first_field"), lambda: use("first_length"), keyword, prefix
        )

    after = lambda: context.get(use("first_field"), "next")  # noqa: E731
    rule = context.sequence(
        context.let("rule", context.call("zic_parse_rule", _line_parameter(context), after())),
        line_of(context.some(option_entry, context.enum(ENTRY, "rule", use("rule"))), context.none(OPTION_TEXT)),
    )
    zone = context.sequence(
        context.let("zone", context.call("zic_parse_zone_first", _line_parameter(context), after())),
        line_of(
            context.some(option_entry, context.enum(ENTRY, "zone", use("zone"))),
            until_state("zone", lambda: context.get(use("zone"), "name")),
        ),
    )
    link = context.sequence(
        context.let("link", context.call("zic_parse_link", _line_parameter(context), after())),
        line_of(context.some(option_entry, context.enum(ENTRY, "link", use("link"))), context.none(OPTION_TEXT)),
    )
    first = context.sequence(
        context.let(
            "first_length",
            context.subtract(context.get(use("first_field"), "end"), context.get(use("first_field"), "start")),
        ),
        context.if_(kind("Rule", "R"), rule),
        context.if_(kind("Zone", "Z"), zone),
        context.if_(kind("Link", "L"), link),
        context.fail("zic_unrecognized_line"),
    )
    continuation = context.sequence(
        context.let(
            "continuation",
            context.call("zic_parse_zone_continuation", _line_parameter(context), context.constant_i64(0)),
        ),
        line_of(
            context.some(option_entry, context.enum(ENTRY, "continuation", use("continuation"))),
            until_state("continuation", lambda: use("zone_name")),
        ),
    )
    return context.sequence(
        # the line's own errors come first (jiff splits it into fields before parsing any)
        context.sequence(context.call("zic_fields_count", _line_parameter(context)), context.sequence()),
        context.match(
            context.call("zic_field_next", _line_parameter(context), context.constant_i64(0)),
            [
                (
                    "some",
                    context.match(
                        context.parameter("continuation_zone_for"),
                        [("some", continuation), ("none", first)],
                        bind="zone_name",
                    ),
                ),
                ("none", line_of(context.none(option_entry), context.parameter("continuation_zone_for"))),
            ],
            bind="first_field",
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *arguments):
    CASES.append(Case(function_name, list(arguments)))


def _split(line):
    """(start, end, next) byte offsets of the fields of the valid line `line` (jiff's `parse_fields`, for writing
    cases: the oracle computes the results)."""
    data = line.encode()
    out, i = [], 0
    spaces = [ord(ch) for ch in SPACES]
    while True:
        while i < len(data) and data[i] in spaces:
            i += 1
        if i == len(data) or data[i] == ord("#"):
            return out
        if data[i] == ord('"'):
            j = data.index(b'"', i + 1)
            out.append((i + 1, j, j + 1))
            i = j + 1
            continue
        j = i
        while j < len(data) and data[j] not in spaces and data[j] != ord("#"):
            j += 1
        out.append((i, j, j))
        i = j


def _after_first(line):
    """The position after the first field of `line` (its keyword)."""
    return _split(line)[0][2]


FIELD_LINES = [
    "",
    "# foo bar baz",
    "a",
    "foo",
    "foo#foo",
    '""',
    '"foo"',
    "foo bar",
    " \x0c\t\x0b     foo  \t   bar   ",
    '"foo " " baz"',
    'foo "" "bar baz" quux',
    'foo"bar baz"quux',
    "Rule\tUS\t1967\t2006\t-\tOct\tlastSun\t2:00\t0\tS",
    "Zone America/New_York -4:56:02 - LMT 1883 Nov 18 17:00u # comment",
    'Link "Europe/Zurich" Europe/Vaduz',
    'a "#" b # c',
    'é "é ü" ü',
    "a\r",
    "  # only a comment\x0c",
]

for _line in FIELD_LINES:
    case("zic_fields_count", _line)
    _position = 0
    for _start, _end, _next in _split(_line):
        case("zic_field_next", _line, _position)
        _position = _next
    case("zic_field_next", _line, _position)
for _line in [
    '"foo"bar',
    '"a"#',
    '"foo',
    'a "b',
    "foo\x00",
    "\x00",
    "a\nb",
    '"a\nb"',
    "a # \n",
    "#\n",
    "a" * MAX_LINE_LENGTH,
    "a" * (MAX_LINE_LENGTH + 1),
    "a\x00" + "a" * MAX_LINE_LENGTH,
    '"x" \t"y"',
    '"x""y"',
]:
    case("zic_fields_count", _line)

for _case_text, _case_start, _case_end in [
    ("123", 0, 3),
    ("", 0, 0),
    ("12a", 0, 3),
    ("9223372036854775807", 0, 19),
    ("9223372036854775808", 0, 19),
    ("99999999999999999999", 0, 20),
    ("x12y", 1, 3),
    ("0", 0, 1),
    ("-1", 0, 2),
    ("1 2", 0, 3),
    ("é", 0, 2),
    ("007", 0, 3),
]:
    case("zic_parse_int", _case_text, _case_start, _case_end)

for _case_text in [
    "0",
    "1",
    "-1",
    "2025",
    "9999",
    "-9999",
    "-10000",
    "10000",
    "+2025",
    " 2025",
    "2025 ",
    "",
    "-",
    "--1",
]:
    case("zic_parse_year", _case_text)
for _case_text in ["9999999999999999999999999999", "1x", "0001", "-0", "1883", "max"]:
    case("zic_parse_year", _case_text)
for _case_text in [
    "1",
    "2",
    "20",
    "30",
    "31",
    "01",
    "00000001",
    "0000000000000000000001",
    "",
    "0",
    "00",
    "32",
    "032",
    "x",
]:
    case("zic_parse_day", _case_text)
case("zic_parse_day", "99999999999999999999")

for _name, _prefix in MONTHS:
    for _case_text in sorted({_prefix, _name, _name[: len(_prefix) + 1]}):
        case("zic_parse_month", _case_text)
for _case_text in ["J", "Januaryy", "JJanuary", "JaJanuary", "", "Ma", "Ju", "jan", "Sept", "Dec ", "M"]:
    case("zic_parse_month", _case_text)
for _weekday, _prefix in zip(WEEKDAYS, WEEKDAY_PREFIXES):
    for _case_text in sorted({_prefix, _weekday.capitalize(), _weekday.capitalize()[:3]}):
        case("zic_parse_weekday", _case_text)
for _case_text in ["S", "Sundayy", "SSunday", "SuSunday", "T", "", "sun", "Mondays"]:
    case("zic_parse_weekday", _case_text)

ON_TEXTS = ["5", "05", "31", "lastSu", "lastSun", "lastSund", "lastSunda", "lastSunday", "lastMon", "lastFri"]
ON_TEXTS += ["Sun<=25", "Sunday<=25", "Sun>=8", "Sunday>=8", "Fri<=1", "Sat>=31", "Mon>=1", "Thu>=22"]
ON_TEXTS += ["0", "00000", "00000000000000000000000000", "32", "lastS", "lastSSunday", "lastSuSunday", "lastSundayy"]
ON_TEXTS += ["lastZ", "last", "S<=25", "Sun<=0", "Sun<=32", "S>=25", "Sun>=0", "Sun>=32", "abc", "Sun<25", "Sun>25"]
ON_TEXTS += ["Sun < 25", "Sun > 25", "Sun <= 25", "Sun >= 25", "", "Sun<=", "<=5", "Sun<=5>=3", "Sun>=8<=3"]
ON_TEXTS += ["lastSun<=5", "1é", "Sun>=x", "las"]
for _case_text in ON_TEXTS:
    case("zic_parse_on", _case_text)

DURATIONS = ["-", "0", "-0", "1", "1:1", "1:1:1", "1:1:1.1", "1:1:1.123456789", "0:1:0", "0:0:1", "0:0:0.000000001"]
DURATIONS += ["0:0:0.000000000", "-1", "-1:1", "-1:1:1", "-1:1:1.1", "-1:1:1.123456789", "-0:1:0", "-0:0:1"]
DURATIONS += ["-0:0:0.000000001", "", " ", "a", "999999999999999", "1:", "1:a", "1:60", "1:01:", "1:01:60"]
DURATIONS += ["1:01:59.", "1:01:59.0000000001", "1:01:59.0000000000", "1:01:59.000000001a", "1:01:59.000000001 "]
DURATIONS += ["1::59", "1::.1", "::", "+1", "175307616", "175307617", "175307616:01", "175307616:00:01"]
DURATIONS += ["175307616:00:00.999999999", "-175307616", "-175307617", "-175307616:01", "-175307616:00:01"]
DURATIONS += ["-175307616:00:00.999999999", "2:00", "0:34:08", "0:29:45.50", "-5:00", "-4:56:02", "24:00", "1.5"]
DURATIONS += ["1:5:3:2", "1:99", "1:999999999999999999999", "99999999999999999999", "1:00:999999999999999999999"]
DURATIONS += ["--1", "-:30", "0:30"]
for _case_text in DURATIONS:
    case("zic_parse_duration", _case_text)

for _case_text in ["5", "5w", "-5w", "-", "-s", "", "w", "2:00", "2:00s", "1:00u", "1:00g", "1:00z", "2:00x", "2:00W"]:
    case("zic_parse_at", _case_text)
for _case_text in ["2é", "é", "0:00", "24:00", "2:00 ", "1:00uu", "-1:30s", "25:00u", "1:2:3.5u", "x1", "1x"]:
    case("zic_parse_at", _case_text)
for _case_text in ["5", "5s", "-5s", "-", "-s", "", "s", "1:00", "1:00d", "0", "0:30", "-1:00", "2:00s", "1d", "1:00x"]:
    case("zic_parse_save", _case_text)
for _case_text in ["1:00w", "0é", "1:00S", "1:00ds", "d"]:
    case("zic_parse_save", _case_text)

for _case_text in ["US", "U571", "U+-1", "U!$%&'()*,/:;<=>?@[\\]^`{|}~S", "", "+U", "-U", "0U", "9U", "EU", "é"]:
    case("zic_check_rule_name", _case_text)
for _case_text in [
    "foo",
    "foo/.../bar",
    "foo bar",
    "",
    "foo/./bar",
    "foo/../bar",
    ".",
    "..",
    "a/.",
    "../a",
    "a//b",
    "/",
]:
    case("zic_check_zone_name", _case_text)
for _case_text in ["America/New_York", "Etc/GMT+5", "a/..b", ".a/b"]:
    case("zic_check_zone_name", _case_text)
for _case_text in [
    "-",
    "foo",
    "5",
    "-5",
    "-1d",
    "",
    "-foo",
    "+foo",
    "+5",
    "US",
    "1:00",
    "0:30",
    "-1:00s",
    "2:00x",
    "-s",
]:
    case("zic_parse_zone_rules", _case_text)
for _case_text, _case_start, _case_end in [
    ("EST", 0, 3),
    ("", 0, 0),
    ("A&Z", 0, 3),
    ("E%sT", 0, 1),
    ("E%sT", 3, 4),
    ("E%sT", 1, 1),
    ("+05", 0, 3),
    ("é", 0, 2),
    ("a b", 0, 3),
    ("AB/CD", 3, 5),
    ("az09AZ+-", 0, 8),
]:
    case("zic_check_abbreviation", _case_text, _case_start, _case_end)
FORMATS = ["E%sT", "AB%sXYZ", "%z", "EST/EDT", "+EST/-EDT", "GMT", "", "%s", "A%s", "%sZ", "A/B/C", "A&Z"]
FORMATS += ["A&B/YZ", "AB/Y&Z", "A&%sZ", "A%s&Z", "AB%zYZ", "CE%sT", "LMT", "GMT/BST", "-03", "+0530", "E%sT/X"]
FORMATS += ["A%z", "%s%s", "%", "%Z", "a%sb%sc", "/", "A/", "%z%s", "é"]
for _case_text in FORMATS:
    case("zic_parse_format", _case_text)
for _case_text in ["2025", "9999", "-9999", "o", "only", "m", "max", "maximum", "10000", "-10000", "oonly", "ononly"]:
    case("zic_parse_rule_to", _case_text)
for _case_text in [
    "onlyy",
    "only ",
    "mmaximum",
    "mamaximum",
    "maxmaximum",
    "maximumm",
    "maximum ",
    "",
    "-1",
    "minimum",
]:
    case("zic_parse_rule_to", _case_text)

UNTILS = ["2025", "9999", "-9999", "2025 Jan", "2025 Jan 5", "2025 Jan lastSun", "2025 Jan lastSun -"]
UNTILS += ["2025 Jan lastSun 5", "2025 Jan lastSun -5", "2025 Jan lastSun 1:1:1.000000001", "2025 Jan lastSun 5u"]
UNTILS += ["", "10000", "-10000", "2025 J", "2025 Z", "2025 Jan lastS", "2025 Jan 0", "2025 Jan 32"]
UNTILS += ["2025 Jan lastSun w", "2025 Jan lastSun 1:1:1.0000000001", "1853 Jul 16", "1894 Jun", "1981"]
UNTILS += ["1973 Apr 29 2:00", "1883 Nov 18 17:00u", "1918 Mar 31 2:00s", "1973 Apr 29 2:00 w", "x", "  # c"]
UNTILS += ["2025 Jan Sun>=8 2:00 # comment", '"2025" "Jan"', "2025 Jan 1 2:00 x y"]
for _case_text in UNTILS:
    case("zic_parse_until", _case_text, 0)
for _line in ["EST 1973 Apr", "C%sT 2007 Mar Sun>=8 2:00", "LMT", "EST 1973 X"]:
    case("zic_parse_until", _line, _after_first(_line))

RULES = [
    "US 1967 2006 - Oct lastSun 2:00 0 S",
    "US 1967 1973 - Apr lastSun 2:00 1:00 D",
    "US 1967 1973 - Apr lastSun 2:00w 1:00d D",
    "Swiss 1941 1942 - May Mon>=1 1:00 1:00 S",
    "EU 1977 only - Sep lastSun 1:00u 0 -",
    "EU 1981 max - Mar lastSun 1:00u 1:00 S",
    "NYC 1920 only - Mar lastSun 2:00 1:00 D",
    "Morocco 2087 only - May 11 2:00 0 -",
    "Eire 1971 o - O 31 2:00u -1:00 -",
    "Namibia 1994 2017 - Sep Sun>=1 2:00 0 CAT",
    "Arg 2008 2009 - Oct Sun>=15 0:00 1:00 -",
    "Troll 2005 max - Mar lastSun 1:00u 2:00 +02",
    'US 1967 2006 - Oct lastSun 2:00 0 "S"',
    "US 1967 1973 - Apr lastSun 2:00w 1:00d D E",
    "US 1967 1973 - Apr lastSun 2:00w 1:00d",
    "",
    "US",
    "US 1967 1973 - Apr lastSun 2:00w 1:00d D E F G",
    "1US 1967 1973 - Apr lastSun 2:00 1:00 D",
    '"" 1967 1973 - Apr lastSun 2:00 1:00 D',
    "US x1967 1973 - Apr lastSun 2:00 1:00 D",
    "US 10000 1973 - Apr lastSun 2:00 1:00 D",
    "US 1967 mx - Apr lastSun 2:00 1:00 D",
    "US 1967 1973 - Apl lastSun 2:00 1:00 D",
    "US 1967 1973 - Apr lastSnu 2:00 1:00 D",
    "US 1967 1973 - Apr Sun>=32 2:00 1:00 D",
    "US 1967 1973 - Apr first 2:00 1:00 D",
    "US 1967 1973 - Apr lastSun 2:00q 1:00 D",
    "US 1967 1973 - Apr lastSun 2:60 1:00 D",
    'US 1967 1973 - Apr lastSun "" 1:00 D',
    "US 1967 1973 - Apr lastSun 2:00é 1:00 D",
    "US 1967 1973 - Apr lastSun 2:00 1:00w D",
    'US 1967 1973 - Apr lastSun 2:00 "" D',
    "US 1967 1973 - Apr lastSun 2:00 1:0:0:0 D",
    "US 1967 1973 - Apr lastSun 2:00 1:00 -",
    "US 1973 1967 - Apr lastSun 2:00 1:00 D",
    "1US x1967 1973 - Apl lastSun 2:00q 1:00w D",
]
for _line in RULES:
    case("zic_parse_rule", _line, 0)
for _line in ["Rule US 1967 2006 - Oct lastSun 2:00 0 S", "R EU 1981 max - Mar lastSun 1:00u 1:00 S # c", "Rule x"]:
    case("zic_parse_rule", _line, _after_first(_line))

ZONES = [
    "America/Menominee -5:00 - EST",
    "America/Menominee -5:00 - EST 1973 Apr 29 2:00",
    "Europe/Zurich 0:34:08 - LMT 1853 Jul 16",
    "America/New_York -4:56:02 - LMT 1883 Nov 18 17:00u",
    "Europe/London -0:01:15 - LMT 1847 Dec 1",
    "Asia/Kolkata 5:53:28 - LMT 1854 Jun 28",
    "Etc/UTC 0 - UTC",
    "Antarctica/Troll 0 - -00 2005 Feb 12",
    "America/Sao_Paulo -3:06:28 - LMT 1914",
    "Australia/Lord_Howe 10:36:20 - LMT 1895 Feb",
    "Pacific/Kiritimati -10:29:20 - LMT 1901",
    "Europe/Dublin -0:25:21 - LMT 1880 Aug 2",
    "Africa/Casablanca -0:30:20 - LMT 1913 Oct 26",
    "EST5EDT -5:00 US E%sT",
    "Asia/Tehran 3:25:44 - LMT 1916",
    "America/Menominee -5:00 - EST 1973 Apr 29 2:00 w",
    "America/Menominee -5:00 -",
    "",
    "America/Menominee",
    '"" -5:00 - EST',
    "America/../Menominee -5:00 - EST",
    "America/Menominee x5:00 - EST",
    "America/Menominee -5:00 +US EST",
    "America/Menominee -5:00 1:00x EST",
    "America/Menominee -5:00 - E&T",
    "America/Menominee -5:00 - E%sT/",
    'America/Menominee -5:00 - ""',
    "America/Menominee -5:00 - EST 10000",
    "America/Menominee -5:00 - EST 1973 Apl",
    "America/Menominee -5:00 - EST 1973 Apr 0",
    "America/Menominee -5:00 - EST 1973 Apr 29 2:00q",
    "America/Menominee -5:00 - EST 1973 Apr 29 25",
    "America/Menominee 1:00 EU CE%sT",
    "America/Menominee 1:00 1:00 CEST 1981 Mar lastSun 1:00u",
    "America/Menominee 1:00 1:00d %z",
    "America/Menominee 1:00 1:00 GMT/BST",
    "./x 0 - UTC",
    "a/b/.. 0 - UTC",
]
for _line in ZONES:
    case("zic_parse_zone_first", _line, 0)
for _line in ["Zone America/Menominee -5:00 - EST", "Z Europe/Zurich 0:34:08 - LMT 1853 Jul 16 # x", "Zone x 0 -"]:
    case("zic_parse_zone_first", _line, _after_first(_line))

CONTINUATIONS = [
    "-5:00 - EST",
    "-5:00 - EST 1973 Apr 29 2:00",
    "-6:00 US C%sT",
    "0:29:45.50 - BMT 1894 Jun",
    "1:00 Swiss CE%sT 1981",
    "1:00 EU CE%sT",
    "-5:00 NYC E%sT 1942",
    "0 Troll %z",
    "5:30 - IST",
    "-3:00 Brazil -03/-02",
    "1:00 1:00 IST 1971 Oct 31 2:00u",
    "0 - GMT 1916 May 21 2:00s",
    "",
    "-5",
    "-5 -",
    "-5 - EST 1973 Apr 29 2:00 w",
    "x - EST",
    "-5:00 -foo EST",
    "-5:00 - A/B/C",
    "-5:00 - EST x",
    "-5:00 - EST 1973 Apr lastSnu",
    "-5:00 - EST 1973 Apr 29 2:00é",
    "\t\t\t-5:00\t-\tEST",
]
for _line in CONTINUATIONS:
    case("zic_parse_zone_continuation", _line, 0)

LINKS = ["Greenwich G_M_T", "Europe/Zurich Europe/Vaduz", "Etc/UTC Etc/Universal", "America/New_York US/Eastern"]
LINKS += ["Greenwich", "Greenwich G_M_T foo", '"" G_M_T', 'Greenwich ""', "a/./b c", "a b/..", "", "a/./b ../c"]
for _line in LINKS:
    case("zic_parse_link", _line, 0)
for _line in ["Link Europe/Zurich Europe/Vaduz", "L Etc/UTC UTC # alias", "Li a"]:
    case("zic_parse_link", _line, _after_first(_line))

# representative lines of the IANA sources (2026e: africa, northamerica, europe, backward, ...), whole
LINES = [
    "# tzdb data for North and South America and environs",
    "",
    "   ",
    "Rule\tUS\t1918\t1919\t-\tMar\tlastSun\t2:00\t1:00\tD",
    "Rule\tUS\t1942\tonly\t-\tFeb\t9\t2:00\t1:00\tW # War",
    "Rule\tUS\t1945\tonly\t-\tAug\t14\t23:00u\t1:00\tP # Peace",
    "Rule\tUS\t2007\tmax\t-\tMar\tSun>=8\t2:00\t1:00\tD",
    "Rule\tUS\t2007\tmax\t-\tNov\tSun>=1\t2:00\t0\tS",
    "Rule\tEU\t1981\tmax\t-\tMar\tlastSun\t 1:00u\t1:00\tS",
    "Rule\tMorocco\t2087\tonly\t-\tMay\t11\t2:00\t0\t-",
    "Rule\tEire\t1971\tonly\t-\tOct\t31\t 2:00u\t-1:00\t-",
    "Rule\tTroll\t2005\tmax\t-\tMar\tlastSun\t1:00u\t2:00\t+02",
    "Rule\tLH\t2008\tmax\t-\tApr\tSun>=1\t2:00\t0\t-",
    "Rule\tLH\t2008\tmax\t-\tOct\tSun>=1\t2:00\t0:30\t-",
    "Zone America/New_York\t-4:56:02 -\tLMT\t1883 Nov 18 17:00u",
    "Zone\tEurope/London\t-0:01:15 -\tLMT\t1847 Dec  1",
    "Zone\tEtc/UTC\t\t0\t-\tUTC",
    "Zone Asia/Kolkata\t5:53:28 -\tLMT\t1854 Jun 28 # Kolkata",
    "Zone Australia/Lord_Howe 10:36:20 -\tLMT\t1895 Feb",
    "Link\tEtc/UTC\t\t\t\tEtc/Universal",
    "Link\tAmerica/New_York\tUS/Eastern",
    "Link\tEurope/Zurich\tEurope/Vaduz",
    "Ru US 1967 2006 - Oct lastSun 2:00 0 S",
    "Zo Etc/GMT+5 -5 - -05",
    "L Etc/UTC UTC",
    "R x 2000 o - Ja 1 0 0 -",
    "Rules US 1967 2006 - Oct lastSun 2:00 0 S",
    "rule US 1967 2006 - Oct lastSun 2:00 0 S",
    "Zones Etc/UTC 0 - UTC",
    "Lin Etc/UTC UTC",
    "Links Etc/UTC UTC",
    "-5:00 - EST",
    '"Rule" US 1967 2006 - Oct lastSun 2:00 0 S',
    "Rule US 1967 2006 - Oct lastSun 2:00 0",
    "Rule US x 2006 - Oct lastSun 2:00 0 S",
    "Zone Etc/UTC 0 -",
    "Zone Etc/UTC 0 - U&C",
    "Zone Etc/UTC 0 - UTC 1970 Jan 1 0 x",
    "Link Etc/UTC",
    "Link a/.. b",
    '"Zone" "a"',
    '"Zone"x',
    '"Zone',
    "Zone\x00",
    "Zone\nx",
    "Zone " + "a" * MAX_LINE_LENGTH,
]
for _line in LINES:
    case("zic_parse_line", {"none": None}, _line)
CONTINUING = [
    "\t\t\t-5:00\tUS\tE%sT\t1920",
    "\t\t\t-5:00\tNYC\tE%sT",
    "-6:00 US C%sT",
    "1:00 Swiss CE%sT 1981",
    "                0:29:45.50  -      BMT     1894 Jun",
    "",
    "# a comment between continuation lines",
    "Rule US 1967 2006 - Oct lastSun 2:00 0 S",
    "Link Etc/UTC UTC",
    "Zone Etc/UTC 0 - UTC",
    "-5:00 -",
    "-5:00 - EST 2000 x",
    "-5:00 - EST 2000 Jan 1 0 w",
    "x - EST",
    '"a',
]
for _line in CONTINUING:
    case("zic_parse_line", {"some": "America/New_York"}, _line)
case("zic_parse_line", {"some": ""}, "0 - UTC 2000")
case("zic_parse_line", {"some": "Europe/Zürich"}, "0 - UTC 2000")

# --- the oracle (oracle.py) ---

# jiff's zic is test-only (`#[cfg(test)] mod zic`), so the oracle holds a copy of its parser (ORACLE_OUT, `mod
# zic`): jiff's types, `FromStr`s, `parse_year`, `parse_duration`, `parse_day`, `parse_weekday`, `parse_fields`
# and `ZicP::parse_one`'s dispatch, with jiff's `Error` as its chain of kinds (outermost first). The copy differs
# from jiff only where the port does: `parse_fields` returns an error for a `\n` (jiff asserts), `RuleAtP` and
# `RuleSaveP` split their suffix off with a checked `split_at`, `check_abbrev` is a module function, and
# `parse_line` returns the line's entry (jiff's `ZicP` maps keep them; their duplicate checks are the file
# loop's). `self_check` runs jiff's own tests of the copied parts (zic.rs `mod tests`) once. The copy's results
# print as JSON of the spec's types; an error of a fallible function as `jiff-port zic: [variant, payload]`
# (`oracle_error`), decoded from its chain (`line_err`, ...).

ORACLE_PREFIX = "jiff-port zic: "


ORACLE = {
    "zic_fields_count": "zic::fields_count({a0})",
    "zic_field_next": "zic::field_next({a0}, {a1})",
    "zic_parse_int": "zic::parsed_int({a0}, {a1}, {a2})",
    "zic_parse_year": "zic::parsed_year({a0})",
    "zic_parse_day": "zic::parsed_day({a0})",
    "zic_parse_month": "zic::parsed_month({a0})",
    "zic_parse_weekday": "zic::parsed_weekday({a0})",
    "zic_parse_on": "zic::parsed_on({a0})",
    "zic_parse_duration": "zic::parsed_duration({a0})",
    "zic_parse_at": "zic::parsed_at({a0})",
    "zic_parse_save": "zic::parsed_save({a0})",
    "zic_check_rule_name": "zic::checked_rule_name({a0})",
    "zic_check_zone_name": "zic::checked_zone_name({a0})",
    "zic_parse_zone_rules": "zic::parsed_zone_rules({a0})",
    "zic_check_abbreviation": "zic::checked_abbreviation({a0}, {a1}, {a2})",
    "zic_parse_format": "zic::parsed_format({a0})",
    "zic_parse_rule_to": "zic::parsed_rule_to({a0})",
    "zic_parse_until": "zic::parsed_until({a0}, {a1})",
    "zic_parse_rule": "zic::rule_line({a0}, {a1})",
    "zic_parse_zone_first": "zic::zone_first_line({a0}, {a1})",
    "zic_parse_zone_continuation": "zic::zone_continuation_line({a0}, {a1})",
    "zic_parse_link": "zic::link_line({a0}, {a1})",
    "zic_parse_line": "zic::parse_line(({OP0} as Option<String>).as_deref(), {a1})",
}

# the state (an option of a text) is rendered by fmt_strtime.py's option arguments (`OP`)
ORACLE_ARGS = {}

ORACLE_ENUM_ARGS = {}


def oracle_error(text):
    """The `[variant, payload]` of the oracle's zic error text (`jiff-port zic: <json>`), or None for another's."""
    if text.startswith(ORACLE_PREFIX):
        return json.loads(text[len(ORACLE_PREFIX) :])
    return None


ORACLE_OUT = r"""
mod zic {
    #![allow(dead_code)]

    use core::str::FromStr;

    use jiff::{civil::Weekday, SignedDuration};
    use jiff_core::bounds::{Bounds, Sign};

    use super::{text_json, Out};

    // --- jiff's `Error` (error/mod.rs): a chain of kinds, the outermost first ---

    #[derive(Clone, Debug)]
    pub enum K {
        Zic(E),
        ParseInt(ParseIntError),
        ParseFraction(ParseFractionError),
        // a bounds error (`B::WHAT`)
        Bounds(&'static str),
        // the port's errors where jiff panics
        Port(&'static str),
    }

    #[derive(Clone, Debug)]
    pub struct Error {
        pub chain: Vec<K>,
    }

    impl From<E> for Error {
        fn from(e: E) -> Error {
            Error { chain: vec![K::Zic(e)] }
        }
    }

    impl From<ParseIntError> for Error {
        fn from(e: ParseIntError) -> Error {
            Error { chain: vec![K::ParseInt(e)] }
        }
    }

    impl From<ParseFractionError> for Error {
        fn from(e: ParseFractionError) -> Error {
            Error { chain: vec![K::ParseFraction(e)] }
        }
    }

    impl Error {
        fn context(mut self, consequent: E) -> Error {
            self.chain.insert(0, K::Zic(consequent));
            self
        }
    }

    trait ErrorContext<T> {
        fn context(self, consequent: E) -> Result<T, Error>;
    }

    impl<T, X: Into<Error>> ErrorContext<T> for Result<T, X> {
        fn context(self, consequent: E) -> Result<T, Error> {
            self.map_err(|err| err.into().context(consequent))
        }
    }

    // --- error/util.rs, error/tz/zic.rs ---

    #[derive(Clone, Debug)]
    pub enum ParseIntError {
        NoDigitsFound,
        InvalidDigit(u8),
        TooBig,
    }

    #[derive(Clone, Debug)]
    pub enum ParseFractionError {
        NoDigitsFound,
        TooManyDigits,
        InvalidDigit(u8),
        TooBig,
    }

    const MAX_PRECISION: usize = 9;

    pub const MAX_LINE_LEN: usize = 2047;

    #[derive(Clone, Debug)]
    pub enum E {
        DuplicateLink { name: Box<str> },
        DuplicateLinkZone { name: Box<str> },
        DuplicateZone { name: Box<str> },
        DuplicateZoneLink { name: Box<str> },
        ExpectedCloseQuote,
        ExpectedColonAfterHour,
        ExpectedColonAfterMinute,
        ExpectedContinuationZoneThreeFields,
        ExpectedContinuationZoneLine { name: Box<str> },
        ExpectedDotAfterSeconds,
        ExpectedFirstZoneFourFields,
        ExpectedLinkTwoFields,
        ExpectedMinuteAfterHours,
        ExpectedNameBegin,
        ExpectedNanosecondDigits,
        ExpectedNonEmptyAbbreviation,
        ExpectedNonEmptyAt,
        ExpectedNonEmptyName,
        ExpectedNonEmptySave,
        ExpectedNonEmptyZoneName,
        ExpectedNothingAfterTime,
        ExpectedRuleNineFields { got: usize },
        ExpectedSecondAfterMinutes,
        ExpectedTimeOneHour,
        ExpectedUntilYear,
        ExpectedWhitespaceAfterQuotedField,
        ExpectedZoneNameComponentNoDots { component: Box<str> },
        FailedContinuationZone,
        FailedLinkLine,
        FailedParseDay,
        FailedParseFieldAt,
        FailedParseFieldFormat,
        FailedParseFieldFrom,
        FailedParseFieldIn,
        FailedParseFieldLetters,
        FailedParseFieldLinkName,
        FailedParseFieldLinkTarget,
        FailedParseFieldName,
        FailedParseFieldOn,
        FailedParseFieldRules,
        FailedParseFieldSave,
        FailedParseFieldStdOff,
        FailedParseFieldTo,
        FailedParseFieldUntil,
        FailedParseHour,
        FailedParseMinute,
        FailedParseMonth,
        FailedParseNanosecond,
        FailedParseSecond,
        FailedParseTimeDuration,
        FailedParseYear,
        FailedRule { name: Box<str> },
        FailedRuleLine,
        FailedZoneFirst,
        Line { number: usize },
        LineMaxLength,
        LineNul,
        LineOverflow,
        InvalidAbbreviation,
        InvalidRuleYear { start: i16, end: i16 },
        InvalidUtf8,
        UnrecognizedAtTimeSuffix,
        UnrecognizedDayOfMonthFormat,
        UnrecognizedDayOfWeek,
        UnrecognizedMonthName,
        UnrecognizedSaveTimeSuffix,
        UnrecognizedTrailingTimeDuration,
        UnrecognizedZicLine,
    }

    // --- util/parse.rs ---

    mod parse {
        use super::{Bounds, Error, ParseFractionError, ParseIntError, K, MAX_PRECISION};

        pub fn i64(bytes: &[u8]) -> Result<i64, ParseIntError> {
            if bytes.is_empty() {
                return Err(ParseIntError::NoDigitsFound);
            }
            let mut n: i64 = 0;
            for &byte in bytes {
                if !(b'0' <= byte && byte <= b'9') {
                    return Err(ParseIntError::InvalidDigit(byte));
                }
                let digit = i64::from(byte - b'0');
                n = n.checked_mul(10).and_then(|n| n.checked_add(digit)).ok_or(ParseIntError::TooBig)?;
            }
            Ok(n)
        }

        pub fn bi64<B: Bounds>(bytes: &[u8]) -> Result<B::Primitive, Error> {
            let n = self::i64(bytes)?;
            B::check(n).map_err(|_| Error { chain: vec![K::Bounds(B::WHAT)] })
        }

        pub fn fraction(bytes: &[u8]) -> Result<u32, ParseFractionError> {
            if bytes.is_empty() {
                return Err(ParseFractionError::NoDigitsFound);
            } else if bytes.len() > MAX_PRECISION {
                return Err(ParseFractionError::TooManyDigits);
            }
            let mut n: u32 = 0;
            for &byte in bytes {
                let digit = match byte.checked_sub(b'0') {
                    None => return Err(ParseFractionError::InvalidDigit(byte)),
                    Some(digit) if digit > 9 => return Err(ParseFractionError::InvalidDigit(byte)),
                    Some(digit) => u32::from(digit),
                };
                n = n.checked_mul(10).and_then(|n| n.checked_add(digit)).ok_or_else(|| ParseFractionError::TooBig)?;
            }
            for _ in bytes.len()..MAX_PRECISION {
                n = n.checked_mul(10).ok_or_else(|| ParseFractionError::TooBig)?;
            }
            Ok(n)
        }
    }

    // --- util/b.rs (jiff's own `SpanHours`; the rest are jiff-core's) ---

    mod b {
        pub use jiff_core::bounds::{Day, Minute, Second, Year};

        pub struct SpanHours(());

        const SPAN_HOURS_MAX: i32 = (jiff_core::bounds::DeltaSeconds::MAX / 60 / 60) as i32;

        impl jiff_core::bounds::Bounds for SpanHours {
            const WHAT: &'static str = "hours";
            const MIN: i32 = -SPAN_HOURS_MAX;
            const MAX: i32 = SPAN_HOURS_MAX;
            type Primitive = i32;
            type Error = ();
            fn error() {}
        }
    }

    // --- tz/zic.rs ---

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct RuleP {
        pub name: RuleNameP,
        pub from: RuleFromP,
        pub to: RuleToP,
        pub inn: RuleInP,
        pub on: RuleOnP,
        pub at: RuleAtP,
        pub save: RuleSaveP,
        pub letters: RuleLettersP,
    }

    impl RuleP {
        pub fn parse(fields: &[&str]) -> Result<RuleP, Error> {
            if fields.len() != 9 {
                return Err(Error::from(E::ExpectedRuleNineFields { got: fields.len() }));
            }
            let (name_field, fields) = (fields[0], &fields[1..]);
            let (from_field, fields) = (fields[0], &fields[1..]);
            let (to_field, fields) = (fields[0], &fields[1..]);
            let (_reserved_field, fields) = (fields[0], &fields[1..]);
            let (in_field, fields) = (fields[0], &fields[1..]);
            let (on_field, fields) = (fields[0], &fields[1..]);
            let (at_field, fields) = (fields[0], &fields[1..]);
            let (save_field, fields) = (fields[0], &fields[1..]);
            let letters_field = fields[0];

            let name = name_field.parse::<RuleNameP>().context(E::FailedParseFieldName)?;
            let from = from_field.parse::<RuleFromP>().context(E::FailedParseFieldFrom)?;
            let to = to_field.parse::<RuleToP>().context(E::FailedParseFieldTo)?;
            let inn = in_field.parse::<RuleInP>().context(E::FailedParseFieldIn)?;
            let on = on_field.parse::<RuleOnP>().context(E::FailedParseFieldOn)?;
            let at = at_field.parse::<RuleAtP>().context(E::FailedParseFieldAt)?;
            let save = save_field.parse::<RuleSaveP>().context(E::FailedParseFieldSave)?;
            let letters = letters_field.parse::<RuleLettersP>().context(E::FailedParseFieldLetters)?;

            Ok(RuleP { name, from, to, inn, on, at, save, letters })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct ZoneFirstP {
        pub name: ZoneNameP,
        pub stdoff: ZoneStdoffP,
        pub rules: ZoneRulesP,
        pub format: ZoneFormatP,
        pub until: Option<ZoneUntilP>,
    }

    impl ZoneFirstP {
        pub fn parse(fields: &[&str]) -> Result<ZoneFirstP, Error> {
            if fields.len() < 4 {
                return Err(Error::from(E::ExpectedFirstZoneFourFields));
            }
            let (name_field, fields) = (fields[0], &fields[1..]);
            let (stdoff_field, fields) = (fields[0], &fields[1..]);
            let (rules_field, fields) = (fields[0], &fields[1..]);
            let (format_field, fields) = (fields[0], &fields[1..]);
            let name = name_field.parse::<ZoneNameP>().context(E::FailedParseFieldName)?;
            let stdoff = stdoff_field.parse::<ZoneStdoffP>().context(E::FailedParseFieldStdOff)?;
            let rules = rules_field.parse::<ZoneRulesP>().context(E::FailedParseFieldRules)?;
            let format = format_field.parse::<ZoneFormatP>().context(E::FailedParseFieldFormat)?;
            let until = if fields.is_empty() {
                None
            } else {
                Some(ZoneUntilP::parse(fields).context(E::FailedParseFieldUntil)?)
            };
            Ok(ZoneFirstP { name, stdoff, rules, format, until })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct ZoneContinuationP {
        pub stdoff: ZoneStdoffP,
        pub rules: ZoneRulesP,
        pub format: ZoneFormatP,
        pub until: Option<ZoneUntilP>,
    }

    impl ZoneContinuationP {
        pub fn parse(fields: &[&str]) -> Result<ZoneContinuationP, Error> {
            if fields.len() < 3 {
                return Err(Error::from(E::ExpectedContinuationZoneThreeFields));
            }
            let (stdoff_field, fields) = (fields[0], &fields[1..]);
            let (rules_field, fields) = (fields[0], &fields[1..]);
            let (format_field, fields) = (fields[0], &fields[1..]);
            let stdoff = stdoff_field.parse::<ZoneStdoffP>().context(E::FailedParseFieldStdOff)?;
            let rules = rules_field.parse::<ZoneRulesP>().context(E::FailedParseFieldRules)?;
            let format = format_field.parse::<ZoneFormatP>().context(E::FailedParseFieldFormat)?;
            let until = if fields.is_empty() {
                None
            } else {
                Some(ZoneUntilP::parse(fields).context(E::FailedParseFieldUntil)?)
            };
            Ok(ZoneContinuationP { stdoff, rules, format, until })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct LinkP {
        pub target: ZoneNameP,
        pub name: ZoneNameP,
    }

    impl LinkP {
        pub fn parse(fields: &[&str]) -> Result<LinkP, Error> {
            if fields.len() != 2 {
                return Err(Error::from(E::ExpectedLinkTwoFields));
            }
            let target = fields[0].parse::<ZoneNameP>().context(E::FailedParseFieldLinkTarget)?;
            let name = fields[1].parse::<ZoneNameP>().context(E::FailedParseFieldLinkName)?;
            Ok(LinkP { target, name })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct RuleNameP {
        pub name: String,
    }

    impl FromStr for RuleNameP {
        type Err = Error;

        fn from_str(name: &str) -> Result<RuleNameP, Error> {
            if name.is_empty() {
                Err(Error::from(E::ExpectedNonEmptyName))
            } else if name.starts_with(|ch| matches!(ch, '0'..='9' | '+' | '-')) {
                Err(Error::from(E::ExpectedNameBegin))
            } else {
                Ok(RuleNameP { name: name.to_string() })
            }
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub struct RuleFromP {
        pub year: i16,
    }

    impl FromStr for RuleFromP {
        type Err = Error;

        fn from_str(from: &str) -> Result<RuleFromP, Error> {
            let year = parse_year(from).context(E::FailedParseFieldFrom)?;
            Ok(RuleFromP { year })
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub enum RuleToP {
        Max,
        Only,
        Year { year: i16 },
    }

    impl FromStr for RuleToP {
        type Err = Error;

        fn from_str(to: &str) -> Result<RuleToP, Error> {
            if to.starts_with("m") && "maximum".starts_with(to) {
                Ok(RuleToP::Max)
            } else if to.starts_with("o") && "only".starts_with(to) {
                Ok(RuleToP::Only)
            } else {
                let year = parse_year(to).context(E::FailedParseFieldTo)?;
                Ok(RuleToP::Year { year })
            }
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub struct RuleInP {
        pub month: i8,
    }

    impl FromStr for RuleInP {
        type Err = Error;

        fn from_str(field: &str) -> Result<RuleInP, Error> {
            static MONTH_PREFIXES: &[(i8, &str, &str)] = &[
                (1, "January", "Ja"),
                (2, "February", "F"),
                (3, "March", "Mar"),
                (4, "April", "Ap"),
                (5, "May", "May"),
                (6, "June", "Jun"),
                (7, "July", "Jul"),
                (8, "August", "Au"),
                (9, "September", "S"),
                (10, "October", "O"),
                (11, "November", "N"),
                (12, "December", "D"),
            ];
            for &(month, name, prefix) in MONTH_PREFIXES {
                if field.starts_with(prefix) && name.starts_with(field) {
                    return Ok(RuleInP { month });
                }
            }
            Err(Error::from(E::UnrecognizedMonthName))
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub enum RuleOnP {
        Day { day: i8 },
        Last { weekday: Weekday },
        OnOrBefore { weekday: Weekday, day: i8 },
        OnOrAfter { weekday: Weekday, day: i8 },
    }

    impl FromStr for RuleOnP {
        type Err = Error;

        fn from_str(field: &str) -> Result<RuleOnP, Error> {
            if field.starts_with("last") {
                let weekday = parse_weekday(&field[4..])?;
                Ok(RuleOnP::Last { weekday })
            } else if let Some(i) = field.find("<=") {
                let weekday = parse_weekday(&field[..i])?;
                let day = parse_day(&field[i + 2..])?;
                Ok(RuleOnP::OnOrBefore { weekday, day })
            } else if let Some(i) = field.find(">=") {
                let weekday = parse_weekday(&field[..i])?;
                let day = parse_day(&field[i + 2..])?;
                Ok(RuleOnP::OnOrAfter { weekday, day })
            } else if field.chars().all(|ch| ch.is_ascii_digit()) {
                let day = parse_day(field)?;
                Ok(RuleOnP::Day { day })
            } else {
                Err(Error::from(E::UnrecognizedDayOfMonthFormat))
            }
        }
    }

    // the port: jiff's `split_at(len - 1)` panics when the last character isn't one byte
    fn split_last(s: &str) -> Result<(&str, &str), Error> {
        if !s.is_char_boundary(s.len() - 1) {
            return Err(Error { chain: vec![K::Port("last_char_multibyte")] });
        }
        Ok(s.split_at(s.len() - 1))
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub struct RuleAtP {
        pub dur: SignedDuration,
        pub suffix: Option<RuleAtSuffixP>,
    }

    impl FromStr for RuleAtP {
        type Err = Error;

        fn from_str(at: &str) -> Result<RuleAtP, Error> {
            if at.is_empty() {
                return Err(Error::from(E::ExpectedNonEmptyAt));
            }
            let (span_string, suffix_string) = split_last(at)?;
            if suffix_string.chars().all(|ch| ch.is_ascii_alphabetic()) {
                let span = parse_duration(span_string)?;
                let suffix = suffix_string.parse()?;
                Ok(RuleAtP { dur: span, suffix: Some(suffix) })
            } else {
                let span = parse_duration(at)?;
                Ok(RuleAtP { dur: span, suffix: None })
            }
        }
    }

    #[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
    pub enum RuleAtSuffixP {
        #[default]
        Wall,
        Standard,
        Universal,
    }

    impl FromStr for RuleAtSuffixP {
        type Err = Error;

        fn from_str(suffix: &str) -> Result<RuleAtSuffixP, Error> {
            match suffix {
                "w" => Ok(RuleAtSuffixP::Wall),
                "s" => Ok(RuleAtSuffixP::Standard),
                "u" | "g" | "z" => Ok(RuleAtSuffixP::Universal),
                _ => Err(Error::from(E::UnrecognizedAtTimeSuffix)),
            }
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub struct RuleSaveP {
        pub dur: SignedDuration,
        pub suffix: Option<RuleSaveSuffixP>,
    }

    impl FromStr for RuleSaveP {
        type Err = Error;

        fn from_str(at: &str) -> Result<RuleSaveP, Error> {
            if at.is_empty() {
                return Err(Error::from(E::ExpectedNonEmptySave));
            }
            let (span_string, suffix_string) = split_last(at)?;
            if suffix_string.chars().all(|ch| ch.is_ascii_alphabetic()) {
                let span = parse_duration(span_string)?;
                let suffix = suffix_string.parse()?;
                Ok(RuleSaveP { dur: span, suffix: Some(suffix) })
            } else {
                let span = parse_duration(at)?;
                Ok(RuleSaveP { dur: span, suffix: None })
            }
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub enum RuleSaveSuffixP {
        Standard,
        Dst,
    }

    impl FromStr for RuleSaveSuffixP {
        type Err = Error;

        fn from_str(suffix: &str) -> Result<RuleSaveSuffixP, Error> {
            match suffix {
                "s" => Ok(RuleSaveSuffixP::Standard),
                "d" => Ok(RuleSaveSuffixP::Dst),
                _ => Err(Error::from(E::UnrecognizedSaveTimeSuffix)),
            }
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct RuleLettersP {
        pub part: String,
    }

    impl FromStr for RuleLettersP {
        type Err = Error;

        fn from_str(letters: &str) -> Result<RuleLettersP, Error> {
            let part = if letters == "-" { String::new() } else { letters.to_string() };
            Ok(RuleLettersP { part })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct ZoneNameP {
        pub name: String,
    }

    impl FromStr for ZoneNameP {
        type Err = Error;

        fn from_str(name: &str) -> Result<ZoneNameP, Error> {
            if name.is_empty() {
                return Err(Error::from(E::ExpectedNonEmptyZoneName));
            }
            for component in name.split('/') {
                if component == "." || component == ".." {
                    return Err(Error::from(E::ExpectedZoneNameComponentNoDots { component: component.into() }));
                }
            }
            Ok(ZoneNameP { name: name.to_string() })
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub struct ZoneStdoffP {
        pub dur: SignedDuration,
    }

    impl FromStr for ZoneStdoffP {
        type Err = Error;

        fn from_str(stdoff: &str) -> Result<ZoneStdoffP, Error> {
            let dur = parse_duration(stdoff)?;
            Ok(ZoneStdoffP { dur })
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub enum ZoneRulesP {
        None,
        Named(RuleNameP),
        Save(RuleSaveP),
    }

    impl FromStr for ZoneRulesP {
        type Err = Error;

        fn from_str(rules: &str) -> Result<ZoneRulesP, Error> {
            if rules.starts_with(|ch: char| ch == '-' || ch.is_ascii_digit()) {
                if rules == "-" {
                    Ok(ZoneRulesP::None)
                } else {
                    Ok(ZoneRulesP::Save(rules.parse()?))
                }
            } else {
                Ok(ZoneRulesP::Named(rules.parse()?))
            }
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub enum ZoneFormatP {
        Variable { before: String, after: String },
        Offset,
        Pair { std: String, dst: String },
        Static { format: String },
    }

    pub fn check_abbrev(abbrev: &str) -> Result<String, Error> {
        if abbrev.is_empty() {
            return Err(Error::from(E::ExpectedNonEmptyAbbreviation));
        }
        let is_ok = |ch| matches!(ch, '+'|'-'|'0'..='9'|'A'..='Z'|'a'..='z');
        if !abbrev.chars().all(is_ok) {
            return Err(Error::from(E::InvalidAbbreviation));
        }
        Ok(abbrev.to_string())
    }

    impl FromStr for ZoneFormatP {
        type Err = Error;

        fn from_str(format: &str) -> Result<ZoneFormatP, Error> {
            if format == "%z" {
                Ok(ZoneFormatP::Offset)
            } else if let Some((before, after)) = format.split_once("%s") {
                Ok(ZoneFormatP::Variable { before: check_abbrev(before)?, after: check_abbrev(after)? })
            } else if let Some((std, dst)) = format.split_once("/") {
                Ok(ZoneFormatP::Pair { std: check_abbrev(std)?, dst: check_abbrev(dst)? })
            } else {
                Ok(ZoneFormatP::Static { format: check_abbrev(format)? })
            }
        }
    }

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub enum ZoneUntilP {
        Year { year: i16 },
        YearMonth { year: i16, month: RuleInP },
        YearMonthDay { year: i16, month: RuleInP, day: RuleOnP },
        YearMonthDayTime { year: i16, month: RuleInP, day: RuleOnP, duration: RuleAtP },
    }

    impl ZoneUntilP {
        pub fn parse(fields: &[&str]) -> Result<ZoneUntilP, Error> {
            if fields.is_empty() {
                return Err(Error::from(E::ExpectedUntilYear));
            }

            let (year_field, fields) = (fields[0], &fields[1..]);
            let year = parse_year(year_field).context(E::FailedParseYear)?;
            if fields.is_empty() {
                return Ok(ZoneUntilP::Year { year });
            }

            let (month_field, fields) = (fields[0], &fields[1..]);
            let month = month_field.parse::<RuleInP>().context(E::FailedParseMonth)?;
            if fields.is_empty() {
                return Ok(ZoneUntilP::YearMonth { year, month });
            }

            let (day_field, fields) = (fields[0], &fields[1..]);
            let day = day_field.parse::<RuleOnP>().context(E::FailedParseDay)?;
            if fields.is_empty() {
                return Ok(ZoneUntilP::YearMonthDay { year, month, day });
            }

            let (duration_field, fields) = (fields[0], &fields[1..]);
            let duration = duration_field.parse::<RuleAtP>().context(E::FailedParseTimeDuration)?;
            if !fields.is_empty() {
                return Err(Error::from(E::ExpectedNothingAfterTime));
            }
            Ok(ZoneUntilP::YearMonthDayTime { year, month, day, duration })
        }
    }

    pub fn parse_year(year: &str) -> Result<i16, Error> {
        let (sign, rest) = if year.starts_with("-") { (Sign::Negative, &year[1..]) } else { (Sign::Positive, year) };
        let year = parse::bi64::<b::Year>(rest.as_bytes()).context(E::FailedParseYear)?;
        Ok(sign * year)
    }

    pub fn parse_duration(span: &str) -> Result<SignedDuration, Error> {
        let rest = span;
        let (sign, rest) = if rest.starts_with("-") {
            if span.len() == 1 {
                return Ok(SignedDuration::ZERO);
            }
            (Sign::Negative, &rest[1..])
        } else {
            (Sign::Positive, rest)
        };
        let mut dur = SignedDuration::ZERO;

        let hour_len = rest.chars().take_while(|c| c.is_ascii_digit()).count();
        let (hour_digits, rest) = rest.split_at(hour_len);
        if hour_digits.is_empty() {
            return Err(Error::from(E::ExpectedTimeOneHour));
        }
        let hours = parse::bi64::<b::SpanHours>(hour_digits.as_bytes()).context(E::FailedParseHour)?;
        dur += SignedDuration::from_hours(sign * i64::from(hours));
        if rest.is_empty() {
            return Ok(dur);
        }

        if !rest.starts_with(":") {
            return Err(Error::from(E::ExpectedColonAfterHour));
        }
        let rest = &rest[1..];
        let minute_len = rest.chars().take_while(|c| c.is_ascii_digit()).count();
        let (minute_digits, rest) = rest.split_at(minute_len);
        if minute_digits.is_empty() {
            return Err(Error::from(E::ExpectedMinuteAfterHours));
        }
        let minutes = parse::bi64::<b::Minute>(minute_digits.as_bytes()).context(E::FailedParseMinute)?;
        dur += SignedDuration::from_mins(sign * i64::from(minutes));
        if rest.is_empty() {
            return Ok(dur);
        }

        if !rest.starts_with(":") {
            return Err(Error::from(E::ExpectedColonAfterMinute));
        }
        let rest = &rest[1..];
        let second_len = rest.chars().take_while(|c| c.is_ascii_digit()).count();
        let (second_digits, rest) = rest.split_at(second_len);
        if second_digits.is_empty() {
            return Err(Error::from(E::ExpectedSecondAfterMinutes));
        }
        let seconds = parse::bi64::<b::Second>(second_digits.as_bytes()).context(E::FailedParseSecond)?;
        dur += SignedDuration::from_secs(sign * i64::from(seconds));
        if rest.is_empty() {
            return Ok(dur);
        }

        if !rest.starts_with(".") {
            return Err(Error::from(E::ExpectedDotAfterSeconds));
        }
        let rest = &rest[1..];
        let nanosecond_len = rest.chars().take_while(|c| c.is_ascii_digit()).count();
        let (nanosecond_digits, rest) = rest.split_at(nanosecond_len);
        if nanosecond_digits.is_empty() {
            return Err(Error::from(E::ExpectedNanosecondDigits));
        }
        let nanoseconds = parse::fraction(nanosecond_digits.as_bytes()).context(E::FailedParseNanosecond)?;
        dur += SignedDuration::from_nanos(sign * i64::from(nanoseconds));

        if !rest.is_empty() {
            return Err(Error::from(E::UnrecognizedTrailingTimeDuration));
        }
        Ok(dur)
    }

    pub fn parse_day(string: &str) -> Result<i8, Error> {
        parse::bi64::<b::Day>(string.as_bytes()).context(E::FailedParseDay)
    }

    pub fn parse_weekday(string: &str) -> Result<Weekday, Error> {
        static WEEKDAY_PREFIXES: &[(Weekday, &str, &str)] = &[
            (Weekday::Monday, "Monday", "M"),
            (Weekday::Tuesday, "Tuesday", "Tu"),
            (Weekday::Wednesday, "Wednesday", "W"),
            (Weekday::Thursday, "Thursday", "Th"),
            (Weekday::Friday, "Friday", "F"),
            (Weekday::Saturday, "Saturday", "Sa"),
            (Weekday::Sunday, "Sunday", "Su"),
        ];
        for &(weekday, name, prefix) in WEEKDAY_PREFIXES {
            if string.starts_with(prefix) && name.starts_with(string) {
                return Ok(weekday);
            }
        }
        Err(Error::from(E::UnrecognizedDayOfWeek))
    }

    pub fn parse_fields<'a>(line: &'a str, fields: &mut Vec<&'a str>) -> Result<(), Error> {
        fn is_space(ch: char) -> bool {
            matches!(ch, ' ' | '\x0C' | '\n' | '\r' | '\t' | '\x0B')
        }

        enum State {
            Whitespace,
            InUnquote,
            InQuote,
            AfterQuote,
        }

        fields.clear();
        if line.len() > MAX_LINE_LEN {
            return Err(Error::from(E::LineMaxLength));
        }
        if line.contains('\x00') {
            return Err(Error::from(E::LineNul));
        }
        let mut state = State::Whitespace;
        let mut start = 0;
        for (i, ch) in line.char_indices() {
            // the port: jiff asserts `ch != '\n'`
            if ch == '\n' {
                return Err(Error { chain: vec![K::Port("newline")] });
            }
            state = match state {
                State::Whitespace => {
                    if is_space(ch) {
                        State::Whitespace
                    } else if ch == '#' {
                        return Ok(());
                    } else if ch == '"' {
                        start = i + ch.len_utf8();
                        State::InQuote
                    } else {
                        start = i;
                        State::InUnquote
                    }
                }
                State::InUnquote => {
                    if is_space(ch) {
                        fields.push(&line[start..i]);
                        State::Whitespace
                    } else if ch == '#' {
                        fields.push(&line[start..i]);
                        return Ok(());
                    } else {
                        State::InUnquote
                    }
                }
                State::InQuote => {
                    if ch == '"' {
                        fields.push(&line[start..i]);
                        State::AfterQuote
                    } else {
                        State::InQuote
                    }
                }
                State::AfterQuote => {
                    if !is_space(ch) {
                        return Err(Error::from(E::ExpectedWhitespaceAfterQuotedField));
                    }
                    State::Whitespace
                }
            };
        }
        match state {
            State::Whitespace | State::AfterQuote => {}
            State::InUnquote => {
                fields.push(&line[start..]);
            }
            State::InQuote => {
                return Err(Error::from(E::ExpectedCloseQuote));
            }
        }
        Ok(())
    }

    // `ZicP::parse_one`'s dispatch, the line's entry returned (and the state, `continuation_zone_for`, after it)
    pub enum Entry {
        Rule(RuleP),
        Zone(ZoneFirstP),
        Continuation(ZoneContinuationP),
        Link(LinkP),
    }

    fn parse_one(fields: &[&str], continuation_zone_for: &mut Option<String>) -> Result<Entry, Error> {
        assert!(!fields.is_empty());

        if let Some(name) = continuation_zone_for.take() {
            let zone = ZoneContinuationP::parse(fields).context(E::FailedContinuationZone)?;
            if zone.until.is_some() {
                *continuation_zone_for = Some(name);
            }
            return Ok(Entry::Continuation(zone));
        }

        let (first, rest) = (&fields[0], &fields[1..]);
        if first.starts_with("R") && "Rule".starts_with(first) {
            let rule = RuleP::parse(rest).context(E::FailedRuleLine)?;
            Ok(Entry::Rule(rule))
        } else if first.starts_with("Z") && "Zone".starts_with(first) {
            let first = ZoneFirstP::parse(rest).context(E::FailedZoneFirst)?;
            if first.until.is_some() {
                *continuation_zone_for = Some(first.name.name.clone());
            }
            Ok(Entry::Zone(first))
        } else if first.starts_with("L") && "Link".starts_with(first) {
            let link = LinkP::parse(rest).context(E::FailedLinkLine)?;
            Ok(Entry::Link(link))
        } else {
            Err(Error::from(E::UnrecognizedZicLine).context(E::Line { number: 1 }))
        }
    }

    // --- jiff's tests of the copied parts (zic.rs `mod tests`), run once ---

    fn fields_of(line: &str) -> Vec<&str> {
        let mut fields = vec![];
        parse_fields(line, &mut fields).unwrap();
        fields
    }

    fn self_check() {
        let rule = RuleP::parse(&["US", "1967", "1973", "-", "Apr", "lastSun", "2:00w", "1:00d", "D"]).unwrap();
        assert_eq!(rule.name.name, "US");
        assert_eq!(rule.from.year, 1967);
        assert_eq!(rule.to, RuleToP::Year { year: 1973 });
        assert_eq!(rule.inn.month, 4);
        assert_eq!(rule.on, RuleOnP::Last { weekday: Weekday::Sunday });
        assert_eq!(rule.at, RuleAtP { dur: SignedDuration::from_secs(7200), suffix: Some(RuleAtSuffixP::Wall) });
        assert_eq!(rule.save, RuleSaveP { dur: SignedDuration::from_secs(3600), suffix: Some(RuleSaveSuffixP::Dst) });
        assert_eq!(rule.letters.part, "D");
        assert!(RuleP::parse(&["US", "1967", "1973", "-", "Apr", "lastSun", "2:00w", "1:00d", "D", "E"]).is_err());
        let zone = ZoneFirstP::parse(&["America/Menominee", "-5:00", "-", "EST", "1973", "Apr", "29", "2:00"]).unwrap();
        assert_eq!(zone.stdoff.dur, SignedDuration::from_secs(-18000));
        assert_eq!(zone.rules, ZoneRulesP::None);
        assert_eq!(zone.format, ZoneFormatP::Static { format: "EST".to_string() });
        assert_eq!(
            zone.until,
            Some(ZoneUntilP::YearMonthDayTime {
                year: 1973,
                month: RuleInP { month: 4 },
                day: RuleOnP::Day { day: 29 },
                duration: RuleAtP { dur: SignedDuration::from_secs(7200), suffix: None },
            })
        );
        assert!(ZoneContinuationP::parse(&["-5", "-"]).is_err());
        assert!(ZoneContinuationP::parse(&["-5", "-", "EST", "1973", "Apr", "29", "2:00", "w"]).is_err());
        let link = LinkP::parse(&["Greenwich", "G_M_T"]).unwrap();
        assert_eq!((link.target.name.as_str(), link.name.name.as_str()), ("Greenwich", "G_M_T"));
        assert!(LinkP::parse(&["Greenwich", ""]).is_err());
        let tos = [("only", RuleToP::Only), ("o", RuleToP::Only), ("m", RuleToP::Max), ("maximum", RuleToP::Max)];
        for (to, want) in tos {
            assert_eq!(to.parse::<RuleToP>().unwrap(), want);
        }
        for bad in ["oonly", "onlyy", "only ", "mmaximum", "maximumm", "10000"] {
            assert!(bad.parse::<RuleToP>().is_err());
        }
        assert_eq!("Sun>=8".parse::<RuleOnP>().unwrap(), RuleOnP::OnOrAfter { weekday: Weekday::Sunday, day: 8 });
        assert_eq!("Sunday<=25".parse::<RuleOnP>().unwrap(), RuleOnP::OnOrBefore { weekday: Weekday::Sunday, day: 25 });
        assert_eq!(
            parse_duration("-1:1:1.123456789").unwrap(),
            -SignedDuration::new(3661, 123_456_789)
        );
        assert_eq!(parse_duration("175307616").unwrap(), SignedDuration::from_hours(175307616));
        assert!(parse_duration("175307617").is_err());
        assert!(parse_duration("1:01:59.0000000001").is_err());
        assert_eq!(
            "AB%sXYZ".parse::<ZoneFormatP>().unwrap(),
            ZoneFormatP::Variable { before: "AB".to_string(), after: "XYZ".to_string() }
        );
        assert!("A/B/C".parse::<ZoneFormatP>().is_err());
        assert_eq!(fields_of(" \x0C\t\x0B     foo  \t   bar   "), vec!["foo", "bar"]);
        assert_eq!(fields_of("foo \"\" \"bar baz\" quux"), vec!["foo", "", "bar baz", "quux"]);
        assert_eq!(fields_of("foo#foo"), vec!["foo"]);
        assert!(parse_fields("\"foo\"bar", &mut vec![]).is_err());
        // `man zic`'s examples (jiff's `parse_zic_man1`, `parse_zic_man2`), line by line
        let man = "
         # Rule  NAME  FROM  TO    -  IN   ON       AT    SAVE  LETTER/S
         Rule    Swiss 1941  1942  -  May  Mon>=1   1:00  1:00  S
         Rule    EU    1977  only  -  Sep  lastSun  1:00u 0     -
         Rule    EU    1981  max   -  Mar  lastSun  1:00u 1:00  S
         Zone    Europe/Zurich  0:34:08     -      LMT     1853 Jul 16
                                0:29:45.50  -      BMT     1894 Jun
                                1:00        Swiss  CE%sT   1981
                                1:00        EU     CE%sT
         Link    Europe/Zurich  Europe/Vaduz
         Zone    America/Menominee  -5:00   -      EST     1973 Apr 29 2:00
                 -6:00              US      C%sT
        ";
        let mut state = None;
        let mut kinds = vec![];
        for line in man.lines() {
            let fields = fields_of(line);
            if fields.is_empty() {
                continue;
            }
            kinds.push(match parse_one(&fields, &mut state).unwrap() {
                Entry::Rule(r) => format!("R{}", r.name.name),
                Entry::Zone(z) => format!("Z{}", z.name.name),
                Entry::Continuation(z) => format!("C{}", z.stdoff.dur.as_secs()),
                Entry::Link(l) => format!("L{}", l.name.name),
            });
        }
        assert_eq!(
            kinds,
            vec![
                "RSwiss", "REU", "REU", "ZEurope/Zurich", "C1785", "C3600", "C3600", "LEurope/Vaduz",
                "ZAmerica/Menominee", "C-21600"
            ]
        );
        assert!(state.is_none());
    }

    static CHECK: std::sync::Once = std::sync::Once::new();

    // --- the cases' functions ---

    pub struct J(pub String);

    impl Out for J {
        fn out(&self) -> String {
            self.0.clone()
        }
    }

    // a fallible function's error: its `[variant, payload]` (oracle_error)
    pub struct ZErr(String);

    impl std::fmt::Display for ZErr {
        fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            write!(f, "jiff-port zic: {}", self.0)
        }
    }

    fn ok(value: String) -> J {
        J(format!("{{\"ok\":{}}}", value))
    }

    fn err(value: String) -> J {
        J(format!("{{\"err\":{}}}", value))
    }

    fn q(s: &str) -> String {
        format!("\"{}\"", s)
    }

    fn one(variant: &str, payload: String) -> String {
        format!("{{\"{}\":{}}}", variant, payload)
    }

    fn bad(c: &[K]) -> ! {
        panic!("zic oracle: unexpected error chain {:?}", c)
    }

    fn number(c: &[K]) -> String {
        match c {
            [K::ParseInt(ParseIntError::NoDigitsFound)] => q("no_digits"),
            [K::ParseInt(ParseIntError::InvalidDigit(b))] => one("invalid_digit", b.to_string()),
            [K::ParseInt(ParseIntError::TooBig)] => q("too_big"),
            [K::Bounds(_)] => q("range"),
            _ => bad(c),
        }
    }

    fn year(c: &[K]) -> String {
        match c {
            [K::Zic(E::FailedParseYear), rest @ ..] => number(rest),
            _ => bad(c),
        }
    }

    fn duration(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedTimeOneHour)] => q("expected_time_one_hour"),
            [K::Zic(E::FailedParseHour), rest @ ..] => one("hour", number(rest)),
            [K::Zic(E::ExpectedColonAfterHour)] => q("expected_colon_after_hour"),
            [K::Zic(E::ExpectedMinuteAfterHours)] => q("expected_minute_after_hours"),
            [K::Zic(E::FailedParseMinute), rest @ ..] => one("minute", number(rest)),
            [K::Zic(E::ExpectedColonAfterMinute)] => q("expected_colon_after_minute"),
            [K::Zic(E::ExpectedSecondAfterMinutes)] => q("expected_second_after_minutes"),
            [K::Zic(E::FailedParseSecond), rest @ ..] => one("second", number(rest)),
            [K::Zic(E::ExpectedDotAfterSeconds)] => q("expected_dot_after_seconds"),
            [K::Zic(E::ExpectedNanosecondDigits)] => q("expected_nanosecond_digits"),
            [K::Zic(E::FailedParseNanosecond), K::ParseFraction(ParseFractionError::TooManyDigits)] => {
                q("nanosecond_too_many_digits")
            }
            [K::Zic(E::UnrecognizedTrailingTimeDuration)] => q("unrecognized_trailing"),
            _ => bad(c),
        }
    }

    fn time(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedNonEmptyAt)] | [K::Zic(E::ExpectedNonEmptySave)] => q("empty"),
            [K::Zic(E::UnrecognizedAtTimeSuffix)] | [K::Zic(E::UnrecognizedSaveTimeSuffix)] => {
                q("unrecognized_suffix")
            }
            [K::Port("last_char_multibyte")] => q("last_char_multibyte"),
            _ => one("duration", duration(c)),
        }
    }

    fn on(c: &[K]) -> String {
        match c {
            [K::Zic(E::UnrecognizedDayOfWeek)] => q("unrecognized_day_of_week"),
            [K::Zic(E::FailedParseDay), rest @ ..] => one("day", number(rest)),
            [K::Zic(E::UnrecognizedDayOfMonthFormat)] => q("unrecognized_format"),
            _ => bad(c),
        }
    }

    fn rule_name(c: &[K]) -> Option<String> {
        match c {
            [K::Zic(E::ExpectedNonEmptyName)] => Some(q("empty")),
            [K::Zic(E::ExpectedNameBegin)] => Some(q("begin")),
            _ => None,
        }
    }

    fn zone_name(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedNonEmptyZoneName)] => q("empty"),
            [K::Zic(E::ExpectedZoneNameComponentNoDots { component })] => {
                one("component_dots", text_json(component))
            }
            _ => bad(c),
        }
    }

    fn zone_rules(c: &[K]) -> String {
        match rule_name(c) {
            Some(e) => one("name", e),
            None => one("save", time(c)),
        }
    }

    fn format_(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedNonEmptyAbbreviation)] => q("empty_abbreviation"),
            [K::Zic(E::InvalidAbbreviation)] => q("invalid_abbreviation"),
            _ => bad(c),
        }
    }

    fn until(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedUntilYear)] => q("expected_year"),
            [K::Zic(E::FailedParseYear), rest @ ..] => one("year", year(rest)),
            [K::Zic(E::FailedParseMonth), K::Zic(E::UnrecognizedMonthName)] => q("month"),
            [K::Zic(E::FailedParseDay), rest @ ..] => one("day", on(rest)),
            [K::Zic(E::FailedParseTimeDuration), rest @ ..] => one("time", time(rest)),
            [K::Zic(E::ExpectedNothingAfterTime)] => q("expected_nothing_after_time"),
            _ => bad(c),
        }
    }

    fn zone(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedFirstZoneFourFields)] => q("expected_first_four_fields"),
            [K::Zic(E::ExpectedContinuationZoneThreeFields)] => q("expected_continuation_three_fields"),
            [K::Zic(E::FailedParseFieldName), rest @ ..] => one("name", zone_name(rest)),
            [K::Zic(E::FailedParseFieldStdOff), rest @ ..] => one("stdoff", duration(rest)),
            [K::Zic(E::FailedParseFieldRules), rest @ ..] => one("rules", zone_rules(rest)),
            [K::Zic(E::FailedParseFieldFormat), rest @ ..] => one("format", format_(rest)),
            [K::Zic(E::FailedParseFieldUntil), rest @ ..] => one("until", until(rest)),
            _ => bad(c),
        }
    }

    fn rule(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedRuleNineFields { got })] => one("expected_nine_fields", got.to_string()),
            [K::Zic(E::FailedParseFieldName), rest @ ..] => one("name", rule_name(rest).unwrap_or_else(|| bad(rest))),
            [K::Zic(E::FailedParseFieldFrom), K::Zic(E::FailedParseFieldFrom), rest @ ..] => one("from", year(rest)),
            [K::Zic(E::FailedParseFieldTo), K::Zic(E::FailedParseFieldTo), rest @ ..] => one("to", year(rest)),
            [K::Zic(E::FailedParseFieldIn), K::Zic(E::UnrecognizedMonthName)] => q("inn"),
            [K::Zic(E::FailedParseFieldOn), rest @ ..] => one("on", on(rest)),
            [K::Zic(E::FailedParseFieldAt), rest @ ..] => one("at", time(rest)),
            [K::Zic(E::FailedParseFieldSave), rest @ ..] => one("save", time(rest)),
            _ => bad(c),
        }
    }

    fn link(c: &[K]) -> String {
        match c {
            [K::Zic(E::ExpectedLinkTwoFields)] => q("expected_two_fields"),
            [K::Zic(E::FailedParseFieldLinkTarget), rest @ ..] => one("target", zone_name(rest)),
            [K::Zic(E::FailedParseFieldLinkName), rest @ ..] => one("name", zone_name(rest)),
            _ => bad(c),
        }
    }

    // a line's error, past jiff's `line N` contexts
    fn line_err(e: Error) -> ZErr {
        let mut c: &[K] = &e.chain;
        while let [K::Zic(E::Line { .. }), rest @ ..] = c {
            c = rest;
        }
        let (variant, payload) = match c {
            [K::Zic(E::LineMaxLength)] => ("zic_line_max_length", "null".to_string()),
            [K::Zic(E::LineNul)] => ("zic_line_nul", "null".to_string()),
            [K::Port("newline")] => ("zic_line_newline", "null".to_string()),
            [K::Zic(E::ExpectedWhitespaceAfterQuotedField)] => {
                ("zic_expected_whitespace_after_quoted_field", "null".to_string())
            }
            [K::Zic(E::ExpectedCloseQuote)] => ("zic_expected_close_quote", "null".to_string()),
            [K::Zic(E::UnrecognizedZicLine)] => ("zic_unrecognized_line", "null".to_string()),
            [K::Zic(E::FailedRuleLine), rest @ ..] => ("zic_rule_line", rule(rest)),
            [K::Zic(E::FailedZoneFirst), rest @ ..] => ("zic_zone_first", zone(rest)),
            [K::Zic(E::FailedContinuationZone), rest @ ..] => ("zic_zone_continuation", zone(rest)),
            [K::Zic(E::FailedLinkLine), rest @ ..] => ("zic_link_line", link(rest)),
            _ => bad(c),
        };
        ZErr(format!("[\"{}\",{}]", variant, payload))
    }

    // --- JSON of the parsed values ---

    fn json_at(at: &RuleAtP) -> String {
        let suffix = at.suffix.map(|s| {
            J(q(match s {
                RuleAtSuffixP::Wall => "wall",
                RuleAtSuffixP::Standard => "standard",
                RuleAtSuffixP::Universal => "universal",
            }))
        });
        format!("{{\"dur\":{},\"suffix\":{}}}", at.dur.out(), suffix.out())
    }

    fn json_save(save: &RuleSaveP) -> String {
        let suffix = save.suffix.map(|s| {
            J(q(match s {
                RuleSaveSuffixP::Standard => "standard",
                RuleSaveSuffixP::Dst => "dst",
            }))
        });
        format!("{{\"dur\":{},\"suffix\":{}}}", save.dur.out(), suffix.out())
    }

    fn json_weekday_day(weekday: Weekday, day: i8) -> String {
        format!("{{\"weekday\":{},\"day\":{}}}", weekday.out(), day)
    }

    fn json_on(on_: &RuleOnP) -> String {
        match *on_ {
            RuleOnP::Day { day } => one("day", day.to_string()),
            RuleOnP::Last { weekday } => one("last", weekday.out()),
            RuleOnP::OnOrBefore { weekday, day } => one("on_or_before", json_weekday_day(weekday, day)),
            RuleOnP::OnOrAfter { weekday, day } => one("on_or_after", json_weekday_day(weekday, day)),
        }
    }

    fn json_to(to: &RuleToP) -> String {
        match *to {
            RuleToP::Max => q("max"),
            RuleToP::Only => q("only"),
            RuleToP::Year { year } => one("year", year.to_string()),
        }
    }

    fn json_rules(rules: &ZoneRulesP) -> String {
        match rules {
            ZoneRulesP::None => q("none"),
            ZoneRulesP::Named(name) => one("named", text_json(&name.name)),
            ZoneRulesP::Save(save) => one("save", json_save(save)),
        }
    }

    fn json_format(format: &ZoneFormatP) -> String {
        match format {
            ZoneFormatP::Variable { before, after } => one(
                "variable",
                format!("{{\"before\":{},\"after\":{}}}", text_json(before), text_json(after)),
            ),
            ZoneFormatP::Offset => q("offset"),
            ZoneFormatP::Pair { std, dst } => {
                one("pair", format!("{{\"std\":{},\"dst\":{}}}", text_json(std), text_json(dst)))
            }
            ZoneFormatP::Static { format } => one("static", text_json(format)),
        }
    }

    fn json_until(until: &ZoneUntilP) -> String {
        match until {
            ZoneUntilP::Year { year } => one("year", year.to_string()),
            ZoneUntilP::YearMonth { year, month } => {
                one("year_month", format!("{{\"year\":{},\"month\":{}}}", year, month.month))
            }
            ZoneUntilP::YearMonthDay { year, month, day } => one(
                "year_month_day",
                format!("{{\"year\":{},\"month\":{},\"day\":{}}}", year, month.month, json_on(day)),
            ),
            ZoneUntilP::YearMonthDayTime { year, month, day, duration } => one(
                "year_month_day_time",
                format!(
                    "{{\"year\":{},\"month\":{},\"day\":{},\"duration\":{}}}",
                    year,
                    month.month,
                    json_on(day),
                    json_at(duration)
                ),
            ),
        }
    }

    fn json_ountil(until: &Option<ZoneUntilP>) -> String {
        until.as_ref().map(|u| J(json_until(u))).out()
    }

    fn json_rule(r: &RuleP) -> String {
        format!(
            "{{\"name\":{},\"from\":{},\"to\":{},\"inn\":{},\"on\":{},\"at\":{},\"save\":{},\"letters\":{}}}",
            text_json(&r.name.name),
            r.from.year,
            json_to(&r.to),
            r.inn.month,
            json_on(&r.on),
            json_at(&r.at),
            json_save(&r.save),
            text_json(&r.letters.part)
        )
    }

    fn json_zone_first(z: &ZoneFirstP) -> String {
        format!(
            "{{\"name\":{},\"stdoff\":{},\"rules\":{},\"format\":{},\"until\":{}}}",
            text_json(&z.name.name),
            z.stdoff.dur.out(),
            json_rules(&z.rules),
            json_format(&z.format),
            json_ountil(&z.until)
        )
    }

    fn json_zone_continuation(z: &ZoneContinuationP) -> String {
        format!(
            "{{\"stdoff\":{},\"rules\":{},\"format\":{},\"until\":{}}}",
            z.stdoff.dur.out(),
            json_rules(&z.rules),
            json_format(&z.format),
            json_ountil(&z.until)
        )
    }

    fn json_link(l: &LinkP) -> String {
        format!("{{\"target\":{},\"name\":{}}}", text_json(&l.target.name), text_json(&l.name.name))
    }

    fn json_entry(e: &Entry) -> String {
        match e {
            Entry::Rule(r) => one("rule", json_rule(r)),
            Entry::Zone(z) => one("zone", json_zone_first(z)),
            Entry::Continuation(z) => one("continuation", json_zone_continuation(z)),
            Entry::Link(l) => one("link", json_link(l)),
        }
    }

    fn parsed<T>(r: Result<T, Error>, value: impl Fn(&T) -> String, error: impl Fn(&[K]) -> String) -> J {
        match r {
            Ok(v) => ok(value(&v)),
            Err(e) => err(error(&e.chain)),
        }
    }

    pub fn fields_count(line: &str) -> Result<i64, ZErr> {
        let mut fields = vec![];
        parse_fields(line, &mut fields).map_err(line_err)?;
        Ok(fields.len() as i64)
    }

    // the field after `pos` (0 or a field's `next`): its bytes' range (a quoted field's between its quotes)
    pub fn field_next(line: &str, pos: i64) -> Option<J> {
        let base = line.as_ptr() as usize;
        for f in fields_of(line) {
            let start = f.as_ptr() as usize - base;
            let quoted = start > 0 && line.as_bytes()[start - 1] == b'"';
            let opening = start - usize::from(quoted);
            if opening as i64 >= pos {
                let end = start + f.len();
                let next = end + usize::from(quoted);
                return Some(J(format!("{{\"start\":{},\"end\":{},\"next\":{}}}", start, end, next)));
            }
        }
        None
    }

    pub fn parsed_int(t: &str, start: i64, end: i64) -> J {
        let r = parse::i64(&t.as_bytes()[start as usize..end as usize]).map_err(Error::from);
        parsed(r, |n| n.to_string(), number)
    }

    pub fn parsed_year(t: &str) -> J {
        parsed(parse_year(t), |y| y.to_string(), year)
    }

    pub fn parsed_day(t: &str) -> J {
        let r = parse_day(t);
        parsed(r, |d| d.to_string(), |c| match c {
            [K::Zic(E::FailedParseDay), rest @ ..] => number(rest),
            _ => bad(c),
        })
    }

    pub fn parsed_month(t: &str) -> Option<i8> {
        t.parse::<RuleInP>().ok().map(|m| m.month)
    }

    pub fn parsed_weekday(t: &str) -> Option<Weekday> {
        parse_weekday(t).ok()
    }

    pub fn parsed_on(t: &str) -> J {
        parsed(t.parse::<RuleOnP>(), json_on, on)
    }

    pub fn parsed_duration(t: &str) -> J {
        parsed(t.parse::<ZoneStdoffP>(), |d| d.dur.out(), duration)
    }

    pub fn parsed_at(t: &str) -> J {
        parsed(t.parse::<RuleAtP>(), json_at, time)
    }

    pub fn parsed_save(t: &str) -> J {
        parsed(t.parse::<RuleSaveP>(), json_save, time)
    }

    pub fn checked_rule_name(t: &str) -> Option<J> {
        t.parse::<RuleNameP>().err().map(|e| J(rule_name(&e.chain).unwrap_or_else(|| bad(&e.chain))))
    }

    pub fn checked_zone_name(t: &str) -> Option<J> {
        t.parse::<ZoneNameP>().err().map(|e| J(zone_name(&e.chain)))
    }

    pub fn parsed_zone_rules(t: &str) -> J {
        parsed(t.parse::<ZoneRulesP>(), json_rules, zone_rules)
    }

    pub fn checked_abbreviation(t: &str, start: i64, end: i64) -> Option<J> {
        check_abbrev(&t[start as usize..end as usize]).err().map(|e| J(format_(&e.chain)))
    }

    pub fn parsed_format(t: &str) -> J {
        parsed(t.parse::<ZoneFormatP>(), json_format, format_)
    }

    pub fn parsed_rule_to(t: &str) -> J {
        parsed(t.parse::<RuleToP>(), json_to, |c| match c {
            [K::Zic(E::FailedParseFieldTo), rest @ ..] => year(rest),
            _ => bad(c),
        })
    }

    pub fn parsed_until(line: &str, pos: i64) -> J {
        parsed(ZoneUntilP::parse(&fields_of(&line[pos as usize..])), json_until, until)
    }

    pub fn rule_line(line: &str, pos: i64) -> Result<J, ZErr> {
        let r = RuleP::parse(&fields_of(&line[pos as usize..])).context(E::FailedRuleLine);
        r.map(|r| J(json_rule(&r))).map_err(line_err)
    }

    pub fn zone_first_line(line: &str, pos: i64) -> Result<J, ZErr> {
        let r = ZoneFirstP::parse(&fields_of(&line[pos as usize..])).context(E::FailedZoneFirst);
        r.map(|z| J(json_zone_first(&z))).map_err(line_err)
    }

    pub fn zone_continuation_line(line: &str, pos: i64) -> Result<J, ZErr> {
        let r = ZoneContinuationP::parse(&fields_of(&line[pos as usize..])).context(E::FailedContinuationZone);
        r.map(|z| J(json_zone_continuation(&z))).map_err(line_err)
    }

    pub fn link_line(line: &str, pos: i64) -> Result<J, ZErr> {
        let r = LinkP::parse(&fields_of(&line[pos as usize..])).context(E::FailedLinkLine);
        r.map(|l| J(json_link(&l))).map_err(line_err)
    }

    // `FieldParser::read_next_fields` (its `line N` context) and `ZicP::parse_one` of one line
    pub fn parse_line(continuation_zone_for: Option<&str>, line: &str) -> Result<J, ZErr> {
        CHECK.call_once(self_check);
        let mut state = continuation_zone_for.map(|s| s.to_string());
        let mut fields = vec![];
        parse_fields(line, &mut fields).context(E::Line { number: 1 }).map_err(line_err)?;
        let entry = if fields.is_empty() {
            None
        } else {
            Some(J(json_entry(&parse_one(&fields, &mut state).map_err(line_err)?)))
        };
        let state = state.as_deref().map(|s| J(text_json(s)));
        Ok(J(format!("{{\"entry\":{},\"continuation_zone_for\":{}}}", entry.out(), state.out())))
    }
}
"""
