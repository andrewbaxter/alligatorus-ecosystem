"""The friendly duration format's parser (jiff src/fmt/friendly/parser.rs, parser_label.rs) and the ISO-or-friendly
`FromStr` of `Span` and `SignedDuration` (jiff span.rs and signed_duration.rs `parse_iso_or_friendly`).

- `friendly_span_parser_parse_span`, `friendly_span_parser_parse_duration` are jiff's friendly
  `SpanParser::parse_span` / `parse_duration` (the parser has no options: `SpanParser::new()` is no value here);
  `parse_unsigned_duration` is unsigned_duration.py's `friendly_span_parser_parse_unsigned_duration`.
- The parse (`friendly_parse`, jiff's `SpanParser::parse`): an optional prefix sign, then units
  (`friendly_parse_duration_units`): each a value (`fmt_u64_prefix`), an optional fraction (`.`/`,`, ending the
  units), optional whitespace, a unit label (`friendly_label_find`, jiff's generated `parser_label::find`: the longest
  of jiff's labels the input starts with) and an optional comma (followed by one whitespace byte, and by another unit);
  or the `HH:MM:SS[.f]` form after a value (`friendly_parse_hms`, set by `fmt_duration_units_set_hms`, jiff's
  `DurationUnits::set_hms`: after nothing smaller than days, ending the units). Then the suffix sign: whitespace and
  an optional `ago` (`friendly_expected_one_sign` after a prefix sign). Whitespace is jiff's `is_whitespace`
  (space, `\\t`, `\\n`, `\\r`, `\\x0C`). Then the conversion (fmt_util.py's `fmt_duration_units_to_span` /
  `..._to_signed_duration`), then the unparsed input (`fmt_into_full`).
- `span_from_str`, `signed_duration_from_str` are the types' `FromStr`: empty input is `fmt_hybrid_duration_empty`, a
  lone sign `fmt_hybrid_duration_prefix` (its byte); `P`/`p` first (after an optional sign) parses as ISO 8601
  (fmt_temporal_parse.py's `span_parser_parse_span` / `span_parser_parse_duration`), anything else as friendly.

Errors: jiff's `fmt::friendly::Error` (`friendly_<kind>`), the shared parsers' (fmt_util.py) and `fmt::Error`'s
hybrid ones (`fmt_hybrid_duration_<kind>`). jiff's context `Failed` wraps every error of the friendly parse
(including the unparsed input's): the function names it, so it isn't kept."""

from .fmt_util import OPTION_I32
from .round import RANK, UNIT, UNITS
from .spec import I64_MAX, I64_MIN, Case, error, option, struct
from .zicc_lang import zicc_function

PARSED_UNIT = struct("friendly_parsed_unit", ("unit", UNIT), ("position", "i64"))
# the options the zicc_function sources name (`option_<type>`)
option(PARSED_UNIT)
struct("friendly_parsed_hms", ("minute", "i64"), ("second", "i64"), ("fraction", OPTION_I32), ("position", "i64"))

error("friendly_empty")
error("friendly_expected_colon_after_minute")
error("friendly_expected_integer_after_sign")
error("friendly_expected_minute_after_hour")
error("friendly_expected_one_more_unit_after_comma")
error("friendly_expected_one_sign")
error("friendly_expected_second_after_minute")
error("friendly_expected_unit_suffix")
error("friendly_expected_whitespace_after_comma", "i32")
error("friendly_expected_whitespace_after_comma_end_of_input")
error("fmt_out_of_order_hms", UNIT)
error("fmt_hybrid_duration_empty")
error("fmt_hybrid_duration_prefix", "i32")

# jiff's unit labels (parser_label.rs, in its order: longest first) and their units
LABELS = [
    ("milliseconds", "millisecond"),
    ("microseconds", "microsecond"),
    ("nanoseconds", "nanosecond"),
    ("millisecond", "millisecond"),
    ("microsecond", "microsecond"),
    ("nanosecond", "nanosecond"),
    ("seconds", "second"),
    ("minutes", "minute"),
    ("µsecs", "microsecond"),
    ("second", "second"),
    ("months", "month"),
    ("minute", "minute"),
    ("millis", "millisecond"),
    ("micros", "microsecond"),
    ("µsec", "microsecond"),
    ("years", "year"),
    ("weeks", "week"),
    ("usecs", "microsecond"),
    ("nsecs", "nanosecond"),
    ("nanos", "nanosecond"),
    ("msecs", "millisecond"),
    ("month", "month"),
    ("milli", "millisecond"),
    ("micro", "microsecond"),
    ("hours", "hour"),
    ("year", "year"),
    ("week", "week"),
    ("usec", "microsecond"),
    ("secs", "second"),
    ("nsec", "nanosecond"),
    ("nano", "nanosecond"),
    ("msec", "millisecond"),
    ("mins", "minute"),
    ("hour", "hour"),
    ("days", "day"),
    ("µs", "microsecond"),
    ("yrs", "year"),
    ("wks", "week"),
    ("sec", "second"),
    ("mos", "month"),
    ("min", "minute"),
    ("hrs", "hour"),
    ("day", "day"),
    ("yr", "year"),
    ("wk", "week"),
    ("us", "microsecond"),
    ("ns", "nanosecond"),
    ("ms", "millisecond"),
    ("mo", "month"),
    ("hr", "hour"),
    ("y", "year"),
    ("w", "week"),
    ("s", "second"),
    ("m", "minute"),
    ("h", "hour"),
    ("d", "day"),
]
assert all(unit in UNITS for _, unit in LABELS) and len({label for label, _ in LABELS}) == len(LABELS)
# jiff's order is the labels' by length, longest first: its first match is the longest label the input starts with
assert [len(label.encode()) for label, _ in LABELS] == sorted(
    (len(label.encode()) for label, _ in LABELS), reverse=True
)

WHITESPACE = [" ", "\t", "\n", "\r", "\x0c"]


def _whitespace(byte):
    """A zicc_lang bool: the byte `byte` is jiff's `is_whitespace`."""
    return "(" + " || ".join(f"{byte} == {ord(character)}" for character in WHITESPACE) + ")"


def _byte(byte):
    """The zicc_lang literal of the byte `byte` (a char literal when printable ASCII)."""
    return f"'{chr(byte)}'" if 0x61 <= byte <= 0x7A else str(byte)


def _trie():
    """jiff's labels as a trie of their UTF-8 bytes: {byte: (unit or None, children)}."""
    root = {}
    for label, unit in LABELS:
        node = root
        label_bytes = label.encode()
        for i, byte in enumerate(label_bytes):
            if byte not in node:
                node[byte] = [None, {}]
            if i == len(label_bytes) - 1:
                node[byte][0] = unit
            node = node[byte][1]
    return root


def _trie_code(node, depth):
    """zicc_lang statements matching the trie `node` at the byte `start + depth` (a label's end sets `label_length`,
    `found`: a longer label, deeper, overrides)."""
    arms = []
    for byte, (unit, children) in node.items():
        body = ""
        if unit is not None:
            body += f"label_length = {depth + 1}; found = unit::{unit}; "
        if children:
            body += _trie_code(children, depth + 1)
        arms.append(f"if (byte_{depth} == {_byte(byte)}) {{ {body}}}")
    return (
        f"if (start + {depth} < length) {{ let byte_{depth} = text_byte(input, start + {depth}); "
        f"{' else '.join(arms)} }} "
    )


zicc_function(
    "friendly_label_find(input: text, start: i64) -> option_friendly_parsed_unit",
    f"""
    // jiff's `parser_label::find`: the longest label at `start`, its unit and the position after it
    let length = text_length(input);
    let label_length = 0;
    let found = unit::nanosecond;
    {_trie_code(_trie(), 0)}
    if (label_length == 0) {{ return none(option_friendly_parsed_unit); }}
    return some(option_friendly_parsed_unit, friendly_parsed_unit{{unit: found, position: start + label_length}});
    """,
)

zicc_function(
    "fmt_duration_units_set_hms(units: fmt_duration_units, hours: i64, minutes: i64, seconds: i64, "
    "fraction: option_i32) -> fmt_duration_units !",
    f"""
    // `DurationUnits::set_hms`: after nothing smaller than days, the hours, minutes and seconds, then the fraction
    match units.min as smallest {{
        some => {{ if (unit_rank(smallest) <= {RANK["hour"]}i8) {{ fail fmt_out_of_order_hms(smallest); }} }},
        none => {{ }},
    }}
    let updated = fmt_duration_units_set_unit_value(units, unit::hour, hours);
    updated = fmt_duration_units_set_unit_value(updated, unit::minute, minutes);
    updated = fmt_duration_units_set_unit_value(updated, unit::second, seconds);
    match fraction as nanoseconds {{
        some => {{ return fmt_duration_units_set_fraction(updated, nanoseconds); }},
        none => {{ return updated; }},
    }}
    """,
)

zicc_function(
    "friendly_parse_hms(input: text, start: i64) -> friendly_parsed_hms !",
    """
    // `parse_hms` (after the hour and its `:`): the minute, `:`, the second and an optional fraction
    let length = text_length(input);
    let minute_prefix = fmt_u64_prefix(input, start);
    let minute = 0;
    match minute_prefix.value as minute_value {
        none => { fail friendly_expected_minute_after_hour; },
        some => { minute = minute_value; },
    }
    if (minute_prefix.position >= length || text_byte(input, minute_prefix.position) != ':') {
        fail friendly_expected_colon_after_minute;
    }
    let second_prefix = fmt_u64_prefix(input, minute_prefix.position + 1);
    let second = 0;
    match second_prefix.value as second_value {
        none => { fail friendly_expected_second_after_minute; },
        some => { second = second_value; },
    }
    let parsed_fraction = fmt_fraction_parse(input, second_prefix.position);
    return friendly_parsed_hms{
        minute: minute, second: second, fraction: parsed_fraction.nanos, position: parsed_fraction.position
    };
    """,
)

zicc_function(
    "friendly_parse_duration_units(input: text, start: i64, first: i64) -> temporal_parsed_duration_units !",
    f"""
    // `parse_duration_units` from the first unit's value (`first`, ending at `start`)
    let length = text_length(input);
    let position = start;
    let duration_units = fmt_duration_units_new();
    let value = first;
    let after_comma = true;
    loop units {{
        if (position < length && text_byte(input, position) == ':') {{
            let parsed_hms = friendly_parse_hms(input, position + 1);
            position = parsed_hms.position;
            duration_units = fmt_duration_units_set_hms(
                duration_units, value, parsed_hms.minute, parsed_hms.second, parsed_hms.fraction
            );
            break units;
        }}
        let fraction = none(option_i32);
        if (position < length && (text_byte(input, position) == '.' || text_byte(input, position) == ',')) {{
            let parsed_fraction = fmt_fraction_parse(input, position);
            position = parsed_fraction.position;
            fraction = parsed_fraction.nanos;
        }}
        while label_space (position < length && {_whitespace("text_byte(input, position)")})
            {{ position = position + 1; }}
        let label_unit = unit::nanosecond;
        match friendly_label_find(input, position) as found {{
            none => {{ fail friendly_expected_unit_suffix; }},
            some => {{
                label_unit = found.unit;
                position = found.position;
            }},
        }}
        if (position < length && text_byte(input, position) == ',') {{
            // `parse_optional_comma`: the comma and one whitespace byte
            if (position + 1 >= length) {{ fail friendly_expected_whitespace_after_comma_end_of_input; }}
            let after = text_byte(input, position + 1);
            if (!{_whitespace("after")}) {{ fail friendly_expected_whitespace_after_comma(after); }}
            position = position + 2;
            after_comma = false;
        }}
        duration_units = fmt_duration_units_set_unit_value(duration_units, label_unit, value);
        match fraction as nanoseconds {{
            some => {{
                duration_units = fmt_duration_units_set_fraction(duration_units, nanoseconds);
                break units;
            }},
            none => {{ }},
        }}
        // the whitespace before another value (kept when none follows)
        let value_start = position;
        while value_space (value_start < length && {_whitespace("text_byte(input, value_start)")}) {{
            value_start = value_start + 1;
        }}
        let next = fmt_u64_prefix(input, value_start);
        match next.value as next_value {{
            none => {{ break units; }},
            some => {{
                value = next_value;
                position = next.position;
                after_comma = true;
            }},
        }}
    }}
    if (!after_comma) {{ fail friendly_expected_one_more_unit_after_comma; }}
    return temporal_parsed_duration_units{{units: duration_units, position: position}};
    """,
)

zicc_function(
    "friendly_parse(input: text) -> temporal_parsed_duration_units !",
    f"""
    // `SpanParser::parse`: a prefix sign, the units, then a suffix sign (whitespace and an optional `ago`); the units
    // with their sign and the position after them
    let length = text_length(input);
    if (length == 0) {{ fail friendly_empty; }}
    let position = 0;
    let prefix = 0i8;
    if (text_byte(input, 0) == '+') {{
        prefix = 1i8;
        position = 1;
    }} else if (text_byte(input, 0) == '-') {{
        prefix = -1i8;
        position = 1;
    }}
    let first = fmt_u64_prefix(input, position);
    let value = 0;
    match first.value as first_value {{
        none => {{ fail friendly_expected_integer_after_sign; }},
        some => {{ value = first_value; }},
    }}
    let parsed = friendly_parse_duration_units(input, first.position, value);
    position = parsed.position;
    let sign = prefix == 0i8 ? 1i8 : prefix;
    if (position < length && {_whitespace("text_byte(input, position)")}) {{
        // `parse_suffix_sign`
        position = position + 1;
        while suffix_space (position < length && {_whitespace("text_byte(input, position)")})
            {{ position = position + 1; }}
        if (position + 3 <= length && text_byte(input, position) == 'a' && text_byte(input, position + 1) == 'g'
            && text_byte(input, position + 2) == 'o') {{
            if (prefix != 0i8) {{ fail friendly_expected_one_sign; }}
            sign = -1i8;
            position = position + 3;
        }}
    }}
    return temporal_parsed_duration_units{{units: fmt_duration_units_set_sign(parsed.units, sign), position: position}};
    """,
)

zicc_function(
    "friendly_span_parser_parse_span(input: text) -> span !",
    """
    // `SpanParser::parse_span`: the parse, the span, then the unparsed input
    let parsed = friendly_parse(input);
    let converted = fmt_duration_units_to_span(parsed.units);
    if (parsed.position != text_length(input)) { fail fmt_into_full(text_length(input) - parsed.position); }
    return converted;
    """,
)

zicc_function(
    "friendly_span_parser_parse_duration(input: text) -> signed_duration !",
    """
    // `SpanParser::parse_duration`: the parse, the signed duration, then the unparsed input
    let parsed = friendly_parse(input);
    let converted = fmt_duration_units_to_signed_duration(parsed.units);
    if (parsed.position != text_length(input)) { fail fmt_into_full(text_length(input) - parsed.position); }
    return converted;
    """,
)

_HYBRID = """
    // `parse_iso_or_friendly`: ISO 8601 when `P`/`p` comes first (after an optional sign), else friendly
    let length = text_length(input);
    if (length == 0) { fail fmt_hybrid_duration_empty; }
    let first = text_byte(input, 0);
    if (first == '+' || first == '-') {
        if (length == 1) { fail fmt_hybrid_duration_prefix(first); }
        first = text_byte(input, 1);
    }
    if (first == 'P' || first == 'p') { return @ISO@(input); }
    return @FRIENDLY@(input);
"""

zicc_function(
    "span_from_str(input: text) -> span !",
    _HYBRID.replace("@ISO@", "span_parser_parse_span").replace("@FRIENDLY@", "friendly_span_parser_parse_span"),
)

zicc_function(
    "signed_duration_from_str(input: text) -> signed_duration !",
    _HYBRID.replace("@ISO@", "span_parser_parse_duration").replace("@FRIENDLY@", "friendly_span_parser_parse_duration"),
)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

# round trips: texts jiff's printers write (fmt_friendly.py's and fmt_temporal.py's printer cases), parsed back
PRINTED_SPANS = [
    "0seconds",
    "+2years1month3weeks15days7hours26minutes24seconds123milliseconds456microseconds789nanoseconds",
    "-1year 1month 1week 1day 1hour 1minute 1second 1millisecond 1microsecond 1nanosecond",
    "1 year 1 month 1 week 1 day 1 hour 1 minute 1 second 1 millisecond 1 microsecond 1 nanosecond ago",
    "0secs",
    "+2yrs1mo3wks15days7hrs26mins24secs123msecs456µsecs789nsecs",
    "-1yr 1mo 1wk 1day 1hr 1min 1sec 1msec 1µsec 1nsec",
    "1 yr 1 mo 1 wk 1 day 1 hr 1 min 1 sec 1 msec 1 µsec 1 nsec ago",
    "0s",
    "+2y1mo3w15d7h26m24s123ms456µs789ns",
    "-1y 1mo 1w 1d 1h 1m 1s 1ms 1µs 1ns",
    "1 y 1 mo 1 w 1 d 1 h 1 m 1 s 1 ms 1 µs 1 ns ago",
    "2y1month3w15d7h26m24s123ms456us789ns",
    "2y 1month 3w 15d 7h 26m 24s 123ms 456us 789ns",
    "2 y 1 month 3 w 15 d 7 h 26 m 24 s 123 ms 456 us 789 ns",
    "1hour 1minute 1second 1millisecond 1microsecond 1nanosecond",
    "1hr 1min 1sec 1msec 1µsec 1nsec",
    "1h 1m 1s 1ms 1µs 1ns",
    "1h 1m 1s 1ms 1us 1ns",
    "1s",
    "2y 1mo 3w 15d 7.440034293h",
    "0hours",
    "2y 1mo 3w 15d 7.44h",
    "0m",
    "0minutes",
    "1h 30.00m",
    "1h 30.000000000m",
    "2years 1month 3weeks 15days 7hours 26minutes 24seconds",
    "1.50s",
    "1.500000000s",
    "0milliseconds",
    "1h 30m 0.00ms",
    "2y 1mo 3w 15d 7h 26m 24s 123.456789000ms",
    "0µs",
    "0.00µs",
    "1s 0.00µs",
    "1s 500ms 0.000000000µs",
    "1yr ago",
    "2wks",
    "0.000000277hrs",
    "2562047.788015215hrs",
    "19998yrs 239976mos 1043497wks 7304484days 879100127.788015215hrs ago",
    "1hr 1.01668335mins",
    "0.000000016mins",
    "153722867.28091293mins",
    "19998yrs 239976mos 1043497wks 7304484days 175307616hrs 42227550707.28091293mins ago",
    "1hr 1min 1.001001001secs",
    "3.500001999secs",
    "1271438207236.854775807secs",
    "2yrs 1mo 3wks 15days 7hrs 26mins 24secs 123.456789msecs",
    "1msec",
    "9223372036854.775807msecs",
    "0µsecs",
    "1hr 1min 1sec 1msec 1.001µsecs",
    "9223372036854775.807µsecs",
    "2y1mo3w15d 07:26:24.123456789",
    "+2y1mo3w15d 07:26:24.123456789",
    "2y 1mo 3w 15d 07:26:24.123456789",
    "2 y 1 mo 3 w 15 d 07:26:24.123456789",
    "2years, 1month, 3weeks, 15days, 07:26:24.123456789",
    "-123:0:1.000000001",
    "00002years, 00001month, 00003weeks, 00015days, 00007:00026:00024.123",
    "-00000000000000000123:00000000000000000000:00000000000000000001.000000001",
    "19998years, 239976months, 1043497weeks, 7304484days, 175307616:10518456960:1902545624836.8",
    "2w 00:00:00",
    "00:00:00.001",
    "-00:00:01.5",
    "19998y 239976mo 1043497w 7304484d 175307616:10518456960:1902545624836.854775807",
    (
        "00000000000000000002y 00000000000000000001mo 00000000000000000003w 00000000000000000015d "
        "00000000000000000007h 00000000000000000026m 00000000000000000024s 00000000000000000123ms "
        "00000000000000000456µs 00000000000000000789ns"
    ),
    "3h",
    "1 y, 1 mo, 1 w, 1 d, 1 h, 1 m, 1 s, 1 ms, 1 µs, 1 ns ago",
    "0days",
    "1y",
    "90m",
    "5h 30m ago",
    "631107417600000ms 631107417600000000µs 9223372036854775807ns",
    "1 year ago",
    "90 minutes",
    "1500 milliseconds 2000001 microseconds 999 nanoseconds",
    "175307616 hours 10518456960 minutes 631107417600 seconds",
    "1y ago",
    "2y 1mo 3w 15d 7h 26m 24s 123ms 456µs 789ns",
    "1y 1mo 1w 1d 1h 1m 1s 1ms 1µs 1ns ago",
    "1d 1ns ago",
    "2w",
    "1s 500ms",
    "1ms",
    "1µs 1ns",
    "1500ms 2000001µs 999ns",
    "1s 500000000ns ago",
    "9223372036854775807ns",
    "175307616h 10518456960m 631107417600s",
    (
        "19998y 239976mo 1043497w 7304484d 175307616h 10518456960m 631107417600s 631107417600000ms "
        "631107417600000000µs 9223372036854775807ns"
    ),
    (
        "19998y 239976mo 1043497w 7304484d 175307616h 10518456960m 631107417600s 631107417600000ms "
        "631107417600000000µs 9223372036854775807ns ago"
    ),
]
PRINTED_DURATIONS = [
    "2hours3minutes4seconds5milliseconds6microseconds7nanoseconds",
    "2hours 3minutes 4seconds 5milliseconds 6microseconds 7nanoseconds",
    "-1 second",
    "+2hrs3mins4secs5msecs6µsecs7nsecs",
    "2 hrs 3 mins 4 secs 5 msecs 6 µsecs 7 nsecs",
    "2h3m4s5ms6µs7ns",
    "2h 3m 4s 5ms 6µs 7ns",
    "-1 s",
    "2h 3m 4s 5ms 6us 7ns",
    "1hour 1minute 1second 1millisecond 1microsecond 1nanosecond",
    "1h 1m 1s 1ms 1µs 1ns",
    "0s",
    "1hour 30minutes",
    "1.5h",
    "2hours",
    "2.05h",
    "1.500000000h",
    "0.016666666m ago",
    "0.00m",
    "0.01m ago",
    "0.025000000m",
    "1second",
    "1.50s",
    "1.500000000s",
    "0milliseconds",
    "1h 30m 0.00ms",
    "2h 3m 4s 5.006007000ms",
    "0µs",
    "0.00µs",
    "1s 0.00µs ago",
    "1s 500ms 0.000000000µs",
    "0.000277777hrs ago",
    "1.016944722hrs",
    "0.000416666hrs",
    "2562047788015215.502499999hrs ago",
    "0.016666666mins",
    "1min",
    "48hrs 0.083333333mins",
    "1.504166666mins ago",
    "2562047788015215hrs 30.116666666mins",
    "0.000000001secs ago",
    "2hrs 3mins 4.005006007secs",
    "1min 30.25secs ago",
    "2562047788015215hrs 30mins 7secs",
    "59secs 999.999999msecs",
    "1sec 500msecs",
    "2562047788015215hrs 30mins 8secs 999.999999msecs ago",
    "59secs 999msecs 999.999µsecs",
    "1.5µsecs",
    "00:00:00",
    "01:01:01.001001001 ago",
    "-2562047788015215:30:8.999999999",
    "0:0:0",
    "00000000000000000002:00000000000000000003:00000000000000000004.005006007",
    "-2562047788015215:30:08.9",
    "-00:00:00.000000001",
    "01:01:01.001001001",
    "01:30:00",
    "2562047788015215:30:07",
    (
        "00000000000000000002h 00000000000000000003m 00000000000000000004s 00000000000000000005ms "
        "00000000000000000006µs 00000000000000000007ns"
    ),
    "2 h, 3 m, 4 s, 5 ms, 6 µs, 7 ns",
    "0weeks",
    "1ns",
    "1h",
    "1m 30s 250ms ago",
    "0 seconds",
    "59 seconds 999 milliseconds 999 microseconds 999 nanoseconds",
    "1 hour 1 minute 1 second 1 millisecond 1 microsecond 1 nanosecond ago",
    "1 hour 30 minutes",
    "2562047788015215 hours 30 minutes 8 seconds ago",
    "1s",
    "1s ago",
    "1ns ago",
    "59s 999ms 999µs 999ns",
    "1m",
    "1h 1m 1s 1ms 1µs 1ns ago",
    "48h 5s",
    "1s 500ms",
    "1µs 500ns",
    "1h 30m",
    "2562047788015215h 30m 7s 999ms 999µs 999ns",
    "2562047788015215h 30m 8s 999ms 999µs 999ns ago",
    "2562047788015215h 30m 8s ago",
    "2562047788015215h 30m 7s",
]
ISO_SPANS = [
    "PT0S",
    "P1Y",
    "-P19998Y2M3W4D",
    "P1DT2H",
    "PT5H",
    "-PT90M",
    "PT59S",
    "PT0.001S",
    "PT3.500001999S",
    "-PT1.5S",
    "PT9223372036.854775807S",
    "PT1893322252800S",
    "P1Y2M3W4DT5H6M7.008009S",
    "P2YT3S",
    "P1WT1S",
    "-PT0.001S",
    "PT0s",
    "P1y",
    "-P19998y2m3w4d",
    "P1dT2h",
    "PT5h",
    "-PT90m",
    "PT59s",
    "PT0.001s",
    "PT3.500001999s",
    "-PT1.5s",
    "PT9223372036.854775807s",
    "PT1893322252800s",
    "P1y2m3w4dT5h6m7.008009s",
    "P2yT3s",
    "P1wT1s",
    "-PT0.001s",
]
ISO_DURATIONS = [
    "PT0S",
    "PT1S",
    "PT59.999999999S",
    "PT1M",
    "PT1M1.000000005S",
    "PT1H",
    "PT1H1M",
    "-PT1H1.1S",
    "-PT0.000000001S",
    "PT0.000001S",
    "-PT2562047788015215H30M8.999999999S",
    "PT2562047788015215H30M7.999999999S",
    "-PT2562047788015215H30M8S",
    "PT9600H0.00000012S",
    "PT0s",
    "PT1s",
    "PT59.999999999s",
    "PT1m",
    "PT1m1.000000005s",
    "PT1h",
    "PT1h1m",
    "-PT1h1.1s",
    "-PT0.000000001s",
    "PT0.000001s",
    "-PT2562047788015215h30m8.999999999s",
    "PT2562047788015215h30m7.999999999s",
    "-PT2562047788015215h30m8s",
    "PT9600h0.00000012s",
]

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


# every label, attached and spaced, as a span and a signed duration (calendar units fail there), then followed by
# another byte (a label is a prefix: the rest is unparsed, or another label's)
for _label, _ in LABELS:
    case("friendly_span_parser_parse_span", "3" + _label)
    case("friendly_span_parser_parse_span", "2 " + _label + "x")
    case("friendly_span_parser_parse_duration", "7 " + _label)

# the parse's paths and errors, each as a span and a signed duration
_I64_MAX_TEXT = str(I64_MAX)
_I64_MIN_TEXT = str(I64_MIN)
INPUTS = [
    # empty, signs without values, no value
    "",
    "+",
    "-",
    " 1 day",
    "+ 1 day",
    "- 1 day",
    "day",
    "P1D",
    "++1 day",
    # a value without (or with an unknown) label
    "5",
    "+5",
    "5 ",
    "5 x",
    "5 Years",
    "5 YEARS",
    "5 µ",
    "5µx",
    # the units, labels long and short, signs
    "5 years",
    "5 years 4 months",
    "5 years 4 months 3 hours",
    "5y4mo3h",
    "5y 4mo 3h",
    "1y1mo1w1d1h1m1s1ms1us1ns",
    "1 year 1 month 1 week 1 day 1 hour 1 minute 1 second 1 millisecond 1 microsecond 1 nanosecond",
    "1yr 2mos 3wks 4days 5hrs 6mins 7secs 8msecs 9usecs 10nsecs",
    "1h 2m 3s 4ms 5µs 6ns",
    "+1h 2m 3s",
    "-1h 2m 3s",
    "1mo",
    "1mon",
    "1m",
    "1 minutesx",
    "1 milli 2 micro 3 nano",
    "0 seconds",
    "-0 seconds",
    "0s ago",
    "00000000000000000000001s",
    "000000000000000000001s",
    # whitespace between value and label, between units
    "1  day",
    "1\tday\t2\thours",
    "1\nday\r\n2\x0chours",
    "1 day  2 hours",
    "1 day 2",
    "1 day x",
    # the suffix sign
    "1 day ago",
    "1 day  ago",
    "1 day\tago",
    "1 day\n\tago",
    "1d 2h 3m 4s ago",
    "-1 day ago",
    "+1 day ago",
    "1 day ago ago",
    "1 day agox",
    "1 dayago",
    "1 day ag",
    "1 day ",
    "1 day  ",
    "1 day Ago",
    # commas
    "5 years, 4 months, 3 hours",
    "1d, 2h, 3m, 4s ago",
    "1 hour, 2 minutes",
    "1 hour,  2 minutes",
    "1 hour,\t2 minutes",
    "1 hour,\n2 minutes",
    "1 hour,",
    "1 hour,x",
    "1 hour,2 minutes",
    "1 hour, ",
    "1 hour,  ",
    "1 hour, ago",
    "1 hour , 2 minutes",
    "1h, 2m,",
    "1h, 2m, ",
    "1,000 seconds",
    "1,5 hours",
    # fractions
    "1.5 hours",
    "1.5hours",
    "1.5 minutes",
    "1.5 seconds",
    "1.5 milliseconds",
    "1.5 microseconds",
    "1.5 nanoseconds",
    "1.5 days",
    "1.5 weeks",
    "1.5 years",
    "1. hours",
    "1.x hours",
    "1.5",
    "1.5 hours 2 minutes",
    "1.5 hours, 3 min",
    "1.123456789 seconds",
    "1.1234567891 seconds",
    "0.000000001s",
    "1 hour 1.25 minutes",
    "1 day 1.000000001 hours",
    "-1.5 hours",
    "1.5 hours ago",
    # units out of order, repeated
    "1 hour 1 hour",
    "1 minute 1 hour",
    "1 day 1 week",
    "1h1h",
    "1ns 1ns",
    # the `HH:MM:SS` form
    "01:02:03",
    "1:2:3",
    "5 days 01:02:03",
    "5 days, 01:02:03",
    "1 week 1 day 01:02:03",
    "1 month 01:02:03",
    "1 year 01:02:03",
    "1 hour 01:02:03",
    "1 minute 01:02:03",
    "1 second 01:02:03",
    "-1 day 12:30:00",
    "1 day 1:02:03 ago",
    "+1:02:03 ago",
    "1:02:03.5",
    "1:02:03,123456789",
    "1:02:03.",
    "1:02:03.x",
    "1:02:03.1234567891",
    "1:02:03 ago",
    "-1:02:03",
    "1:02:03 1 day",
    "1:02:03 1 hour",
    "1:02:03x",
    "1:",
    "1:2",
    "1:2:",
    "1:x",
    "1:2x",
    "1::3",
    "1 :2:3",
    "100:200:300",
    "0:0:0",
    "1:2:3:4",
    "175307616:00:00",
    "175307617:00:00",
    "2562047788015215:30:07.999999999",
    "2562047788015215:30:08",
    # the units' ranges, u64 overflow
    "19998 years",
    "19999 years",
    "-19998 years",
    "-19999 years",
    "239976 months",
    "239977 months",
    "1043497 weeks",
    "1043498 weeks",
    "7304484 days",
    "7304485 days",
    "175307616 hours",
    "175307617 hours",
    "10518456960 minutes",
    "10518456961 minutes",
    "631107417600 seconds",
    "631107417601 seconds",
    "631107417600000 milliseconds",
    "631107417600001 milliseconds",
    "631107417600000000 microseconds",
    "631107417600000001 microseconds",
    _I64_MAX_TEXT + " nanoseconds",
    str(I64_MAX + 1) + " nanoseconds",
    _I64_MIN_TEXT + " nanoseconds",
    _I64_MAX_TEXT + " seconds",
    str(I64_MAX + 1) + " seconds",
    _I64_MIN_TEXT + " seconds",
    "-" + str(I64_MAX + 2) + " seconds",
    _I64_MIN_TEXT + ".999999999 seconds",
    _I64_MAX_TEXT + ".999999999 seconds",
    _I64_MAX_TEXT + " seconds 1 nanosecond",
    _I64_MIN_TEXT + " seconds 999999999 nanoseconds",
    str(2**64 - 1) + " ns",
    str(2**64) + " ns",
    "99999999999999999999999 ns",
    "2562047788015215 hours",
    "2562047788015216 hours",
    "-2562047788015215 hours",
    "153722867280912930 minutes",
    "153722867280912931 minutes",
    "2562047788015215.5 hours",
    "175307616 hours 10518456960 minutes 631107417600 seconds",
    "175307617 hours 1 nanosecond",
    "175307616.5 hours",
    "10518456961.5 minutes",
    "19998 years 239976 months 1043497 weeks 7304484 days",
    "-19998y 239976mo 1043497w 7304484d 175307616h 10518456960m 631107417600s",
    "1 day " + _I64_MAX_TEXT + " nanoseconds",
]
for _input in INPUTS:
    case("friendly_span_parser_parse_span", _input)
    case("friendly_span_parser_parse_duration", _input)

# the hybrid `FromStr`: its own errors, the choice of parser and each parser's errors through it
HYBRID_INPUTS = [
    "",
    "+",
    "-",
    "P",
    "p",
    "+P",
    "-p",
    "P1D",
    "p1d",
    "+P1D",
    "-P1D",
    "PT1H",
    "pt1h30m",
    "-PT1.5S",
    "P1Y2M3W4DT5H6M7.008S",
    "PT0S",
    "P0D",
    "Pfoo",
    "P1D ago",
    "PT9223372036854775807S",
    "-PT9223372036854775808S",
    "+x",
    "-+1 day",
    "++1d",
    "x",
    " ",
    " P1D",
    "1 day",
    "+1 day",
    "-1 day",
    "1 day ago",
    "-1 day ago",
    "1 dayP",
    "1h",
    "01:02:03",
    "1 hour,",
    "1.5 days",
    "19999 years",
    _I64_MIN_TEXT + " seconds",
    str(2**64) + " ns",
]
for _input in HYBRID_INPUTS:
    case("span_from_str", _input)
    case("signed_duration_from_str", _input)

for _text in PRINTED_SPANS:
    case("friendly_span_parser_parse_span", _text)
    case("span_from_str", _text)
for _text in PRINTED_DURATIONS:
    case("friendly_span_parser_parse_duration", _text)
    case("signed_duration_from_str", _text)
for _text in ISO_SPANS:
    case("span_from_str", _text)
for _text in ISO_DURATIONS:
    case("signed_duration_from_str", _text)

# --- the oracle (oracle.py) ---

RUST_FRIENDLY = "jiff::fmt::friendly::"

ORACLE = {
    "friendly_span_parser_parse_span": RUST_FRIENDLY + "SpanParser::new().parse_span({a0})",
    "friendly_span_parser_parse_duration": RUST_FRIENDLY + "SpanParser::new().parse_duration({a0})",
    "span_from_str": "{a0}.parse::<jiff::Span>()",
    "signed_duration_from_str": "{a0}.parse::<jiff::SignedDuration>()",
}

# --- the oracle's error texts (oracle.error_of) ---

_FAILED = 'failed to parse input in the "friendly" duration format: '
_HOURS_MINUTES_SECONDS = "when parsing the `HH:MM:SS` format, "
_FIXED = {
    "an empty string is not valid": "friendly_empty",
    _HOURS_MINUTES_SECONDS + "expected to parse `:` following minute": "friendly_expected_colon_after_minute",
    "expected duration to start with a unit value (a decimal integer) after an optional sign, but no integer was "
    "found": "friendly_expected_integer_after_sign",
    _HOURS_MINUTES_SECONDS + "expected to parse minute following hour": "friendly_expected_minute_after_hour",
    "found comma at the end of duration, but a comma indicates at least one more unit follows": (
        "friendly_expected_one_more_unit_after_comma"
    ),
    "expected to find either a prefix sign (+/-) or a suffix sign (`ago`), but found both": (
        "friendly_expected_one_sign"
    ),
    _HOURS_MINUTES_SECONDS + "expected to parse second following minute": "friendly_expected_second_after_minute",
    "expected to find unit designator suffix (e.g., `years` or `secs`) after parsing integer": (
        "friendly_expected_unit_suffix"
    ),
    "expected whitespace after comma, but found end of input": "friendly_expected_whitespace_after_comma_end_of_input",
    'an empty string is not a valid duration in either the ISO 8601 format or Jiff\'s "friendly" format': (
        "fmt_hybrid_duration_empty"
    ),
}
_COMMA_BYTE = ("expected whitespace after comma, but found `", "`")
_HYBRID_PREFIX = (
    "found nothing after sign `",
    '`, which is not a valid duration in either the ISO 8601 format or Jiff\'s "friendly" format',
)
_OUT_OF_ORDER_HOURS_MINUTES_SECONDS = (
    "found `HH:MM:SS` after unit {}, but `HH:MM:SS` can only appear after years, months, weeks or days"
)


def oracle_error(text):
    """The `[variant, payload]` of a friendly parse error's text (its `Failed` context dropped: the cause's), of a
    hybrid `FromStr`'s own, or None for another error's."""
    from .fmt_util import byte_of
    from .oracle import error_of

    if text.startswith(_FAILED):
        return error_of(text[len(_FAILED) :])
    if text in _FIXED:
        return [_FIXED[text], None]
    for (prefix, suffix), variant in [
        (_COMMA_BYTE, "friendly_expected_whitespace_after_comma"),
        (_HYBRID_PREFIX, "fmt_hybrid_duration_prefix"),
    ]:
        if text.startswith(prefix) and text.endswith(suffix):
            return [variant, byte_of(text[len(prefix) : -len(suffix)])]
    for unit in UNITS:
        if text == _OUT_OF_ORDER_HOURS_MINUTES_SECONDS.format(unit):
            return ["fmt_out_of_order_hms", unit]
    return None
