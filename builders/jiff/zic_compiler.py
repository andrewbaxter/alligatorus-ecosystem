"""zic's compiler: the IANA time zone database's source text compiled to TZif files, a port of IANA zic.c (tzcode
2026e) as `zic -b fat` runs it (no leap seconds, no `-r` range). Dynamic-only (`KITS`): it runs where the compiler
does; the TZif bytes it makes are embedded into the other kits as data.

`zic_compile(files)` takes the source texts (as zic's file arguments, in order) and gives the output files sorted by
name: the TZif data and, for a file a Link line made, the link's target. Bodies are written in zicc_lang.py's C-like
language, function by function after zic.c (named in each), with zic.c's arrays as lists in the state `zicc_globals`.
The input is parsed by zic.c's own rules (getfields, byword, sscanf-like gethms...), not zic.py's (jiff's zic.rs
parses differently). The first error zic prints is the result (`zicc_where` locates it: input file index, line,
and the rule's when zic names one); zic's fatal file system errors have no location. The output directory is a
model (files, directories) checked as zic's syscalls would fail. Not ported (no effect on `-b fat` output): warnings,
leap seconds, the options. A Link to a directory, where zic makes a symbolic link, is the error
`zicc_link_symbolic`.

Tests: the oracle runs IANA's zic (ORACLE_DIR/tz/zic) on each case's files; zic_db.py compiles the whole database."""

import json
import os
import pathlib
import re
import subprocess
import tempfile

from .spec import Case, error, fixture_of, kit_function, list_, option, struct
from .text import TEXT
from . import zic_db
from .zicc_lang import zicc_function

KITS = ["dynamic"]

LIST_I8 = list_("i8")

# a `list(i8)` built by the compiler as a text and as bytes (the same `list(byte)` on the dynamic kit)
kit_function("zicc_list_text", [("list", LIST_I8)], "text")
kit_function("zicc_list_bytes", [("list", LIST_I8)], "bytes")


# the TZif data of the cases' expected outputs (hex), written by the oracle (`oracle_python`)
FIXTURES_FILE = pathlib.Path(__file__).resolve().parent / "zic_compiler_fixtures.json"
for _hex in json.loads(FIXTURES_FILE.read_text()):
    fixture_of(bytes.fromhex(_hex))

CASES = []

# --- the compiler's state (zic.c's globals) ---

LIST_I64 = list_("i64")
LIST_STRING = list_(LIST_I8)  # a list of strings (a string is a `list(i8)` of its bytes, no NUL)

WHERE = struct("zicc_where", ("file", "i64"), ("line", "i64"), ("rule_file", "i64"), ("rule_line", "i64"))
# zic's `struct rule` but its per-zone scratch (`r_todo`, `r_temp`: the state's lists); a zone's UNTIL rule too
RULE = struct(
    "zicc_rule",
    ("filenum", "i64"),
    ("linenum", "i64"),
    ("name", LIST_I8),
    ("loyear", "i64"),
    ("hiyear", "i64"),
    ("hiwasnum", "bool"),
    ("month", "i64"),
    ("dycode", "i64"),
    ("dayofmonth", "i64"),
    ("wday", "i64"),
    ("tod", "i64"),
    ("todisstd", "bool"),
    ("todisut", "bool"),
    ("isdst", "bool"),
    ("save", "i64"),
    ("abbrvar", LIST_I8),
)
# zic's `struct zone` but its associate()-time fields (the state's `z_*` lists); `until` indexes the state's
# `until_rules`/`until_times` (-1: no UNTIL field), `hasname` is false on a continuation line (zic's null `z_name`)
ZONE = struct(
    "zicc_zone",
    ("filenum", "i64"),
    ("linenum", "i64"),
    ("hasname", "bool"),
    ("name", LIST_I8),
    ("rule", LIST_I8),
    ("format", LIST_I8),
    ("format_specifier", "i64"),
    ("stdoff", "i64"),
    ("until", "i64"),
)
LINK = struct("zicc_link", ("filenum", "i64"), ("linenum", "i64"), ("target", LIST_I8), ("linkname", LIST_I8))
LIST_RULE = list_(RULE)
LIST_ZONE = list_(ZONE)
LIST_LINK = list_(LINK)
LIST_BOOL = list_("bool")

# `scalars`: 0 timecnt, 1 typecnt, 2 charcnt, 3 min_year, 4 max_year, 5 wantcont

struct(
    "zicc_globals",
    # zic's filenum, linenum, rfilenum, rlinenum (eats); a file number is its index in the input + 1, 0 none
    ("location", LIST_I64),
    ("scalars", LIST_I64),
    ("rules", LIST_RULE),
    ("r_todo", LIST_BOOL),
    ("r_temp", LIST_I64),
    ("zones", LIST_ZONE),
    ("until_rules", LIST_RULE),
    ("until_times", LIST_I64),
    ("z_rules_base", LIST_I64),
    ("z_nrules", LIST_I64),
    ("z_save", LIST_I64),
    ("z_isdst", LIST_BOOL),
    ("links", LIST_LINK),
    # attypes (kept between zones, as zic's array: a stale entry is read by outzone's do_extend)
    ("at_at", LIST_I64),
    ("at_type", LIST_I64),
    ("at_dontmerge", LIST_BOOL),
    # the time types (TZ_MAX_TYPES entries) and abbreviation characters (TZ_MAX_CHARS)
    ("utoffs", LIST_I64),
    ("isdsts", LIST_I64),
    ("desigidx", LIST_I64),
    ("ttisstds", LIST_BOOL),
    ("ttisuts", LIST_BOOL),
    ("chars", LIST_I64),
    # the output directory: files (name, content index into `contents`, the Link target making it or empty with
    # `file_is_link` false), live entries `file_live`; directories made
    ("file_name", LIST_STRING),
    ("file_content", LIST_I64),
    ("file_is_link", LIST_BOOL),
    ("file_target", LIST_STRING),
    ("file_live", LIST_BOOL),
    ("contents", LIST_STRING),
    ("directory_name", LIST_STRING),
)

OUTPUT = struct("zicc_output", ("name", TEXT), ("tzif", "bytes"), ("link", option(TEXT)))
list_(OUTPUT)
list_(TEXT)

for _name in [
    "unterminated_line",
    "nul_input_byte",
    "line_too_long",
    "odd_quotes",
    "too_many_fields",
    "unknown_line_type",
    "expected_continuation",
    "invalid_ut_offset",
    "invalid_saved_time",
    "invalid_time_of_day",
    "rule_fields",
    "invalid_rule_name",
    "zone_fields",
    "duplicate_zone",
    "zone_continuation_fields",
    "invalid_abbreviation_format",
    "until_not_after",
    "link_fields",
    "blank_link_target",
    "invalid_month",
    "invalid_starting_year",
    "invalid_ending_year",
    "starting_after_ending",
    "year_type",
    "invalid_day_of_month",
    "invalid_weekday",
    "empty_file_name",
    "file_name_leading_slash",
    "file_name_double_slash",
    "file_name_trailing_slash",
    "file_name_dot_component",
    "percent_s_ruleless",
    "time_overflow",
    "feb29_non_leap",
    "two_rules_same_instant",
    "cant_determine_abbreviation",
    "ut_offset_range",
    "too_many_types",
    "too_many_chars",
    "percent_z_magnitude",
    "too_many_transitions",
    "link_cycle",
    "link_self",
    "cant_create_directory",
]:
    error("zicc_" + _name, WHERE)
# zic's fatal file system errors, printed without a location
for _name in ["cant_create", "rename", "cant_link", "link_symbolic"]:
    error("zicc_" + _name)

# --- helpers: locations, overflow-checked arithmetic, strings ---

zicc_function(
    "zicc_where_of(globals: zicc_globals) -> zicc_where",
    r"""
    let rfilenum = globals.location[2];
    return zicc_where{
        file: globals.location[0] - 1, line: globals.location[1], rule_file: rfilenum == 0 ? -1 : rfilenum - 1,
        rule_line: rfilenum == 0 ? -1 : globals.location[3]
    };
    """,
)

zicc_function(
    "zicc_eats(globals: zicc_globals, fnum: i64, num: i64, rfnum: i64, rnum: i64) -> i64",
    r"""
    // zic's eats (eat: rfnum 0, rnum -1); the value is 0 (a statement)
    globals.location[0] = fnum; globals.location[1] = num; globals.location[2] = rfnum; globals.location[3] = rnum;
    return 0;
    """,
)

zicc_function(
    "zicc_oadd(globals: zicc_globals, t1: i64, t2: i64) -> i64 !",
    r"""
    if (t1 < 0 ? t2 < -9223372036854775807 - 1 - t1 : 9223372036854775807 - t1 < t2) {
        fail zicc_time_overflow(zicc_where_of(globals));
    }
    return t1 + t2;
    """,
)

zicc_function(
    "zicc_omul(globals: zicc_globals, t1: i64, t2: i64) -> i64 !",
    r"""
    let ok = t2 < 0
        ? 9223372036854775807 / t2 <= t1 && (t2 == -1 || t1 <= (-9223372036854775807 - 1) / t2)
        : t2 == 0 || ((-9223372036854775807 - 1) / t2 <= t1 && t1 <= 9223372036854775807 / t2);
    if (!ok) { fail zicc_time_overflow(zicc_where_of(globals)); }
    return t1 * t2;
    """,
)

zicc_function(
    "zicc_byte(string: list_i8, i: i64) -> i64",
    r"""
    // the byte `i` of `string` (0..255), 0 past its end (the C string's NUL)
    if (i >= len(string)) { return 0; }
    return wrap(string[i], i64) & 255;
    """,
)

zicc_function(
    "zicc_strcmp(left: list_i8, right: list_i8) -> i64",
    r"""
    // strcmp's sign: -1, 0, 1
    for scan (let i = 0; true; i = i + 1) {
        let left_byte = zicc_byte(left, i);
        let right_byte = zicc_byte(right, i);
        if (left_byte != right_byte) { return left_byte < right_byte ? -1 : 1; }
        if (left_byte == 0) { return 0; }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_strchr(string: list_i8, from: i64, character: i64) -> i64",
    r"""
    // the index of the first byte `character` at or after `from` in `string`, -1 if none
    for scan (let i = from; i < len(string); i = i + 1) {
        if (zicc_byte(string, i) == character) { return i; }
    }
    return -1;
    """,
)

zicc_function(
    "zicc_substring(string: list_i8, start: i64, end: i64) -> list_i8",
    r"""
    let result = newlist(i8);
    for copy (let i = start; i < end; i = i + 1) { push(result, string[i]); }
    return result;
    """,
)

zicc_function(
    "zicc_append(output: list_i8, string: list_i8) -> i64",
    r"""
    // appends `string` to `output`; the value is 0 (a statement)
    for copy (let i = 0; i < len(string); i = i + 1) { push(output, string[i]); }
    return 0;
    """,
)

zicc_function(
    "zicc_is_space(a: i64) -> bool",
    r"""return a == ' ' || a == '\f' || a == '\n' || a == '\r' || a == '\t' || a == '\v';""",
)

zicc_function("zicc_is_digit(c: i64) -> bool", r"""return c >= '0' && c <= '9';""")

zicc_function("zicc_is_alpha(a: i64) -> bool", r"""return (a >= 'a' && a <= 'z') || (a >= 'A' && a <= 'Z');""")

zicc_function("zicc_lowerit(a: i64) -> i64", r"""return a >= 'A' && a <= 'Z' ? a + 32 : a;""")

zicc_function(
    "zicc_ciequal(ap: list_i8, at: i64, bp: list_i8) -> bool",
    r"""
    // ap (from its byte `at`) equals bp, ignoring ASCII case
    for scan (let i = 0; true; i = i + 1) {
        if (zicc_lowerit(zicc_byte(ap, at + i)) != zicc_lowerit(zicc_byte(bp, i))) { return false; }
        if (zicc_byte(ap, at + i) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_ciprefix(abbr: list_i8, at: i64, word: list_i8) -> bool",
    r"""
    // abbr (from its byte `at`) is an initial prefix of word, ignoring ASCII case
    for scan (let i = 0; true; i = i + 1) {
        if (zicc_byte(abbr, at + i) == 0) { return true; }
        if (zicc_lowerit(zicc_byte(abbr, at + i)) != zicc_lowerit(zicc_byte(word, i))) { return false; }
    }
    return false;
    """,
)

# zic.c's lookup tables, (word, value)
MON_NAMES = [
    (month_name, i)
    for i, month_name in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ]
    )
]
WDAY_NAMES = [
    (day_name, i)
    for i, day_name in enumerate(["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"])
]
LASTS = [("last-" + day_name, i) for day_name, i in WDAY_NAMES]
LC_RULE, LC_ZONE, LC_LINK = range(3)
ZI_LINE_CODES = [("Rule", LC_RULE), ("Zone", LC_ZONE), ("Link", LC_LINK)]
YR_MINIMUM, YR_MAXIMUM, YR_ONLY = range(3)
BEGIN_YEARS = [("minimum", YR_MINIMUM)]
END_YEARS = [("maximum", YR_MAXIMUM), ("only", YR_ONLY)]


def _byword(table, words):
    """zic's byword over the table `words` (from the byte `at` of `word`): its value, -1 when none matches (no word,
    or several inexact ones)."""
    exact = "".join(f'if (zicc_ciequal(word, at, "{word}")) {{ return {value}; }}\n' for word, value in words)
    inexact = "".join(
        f'if (zicc_ciprefix(word, at, "{word}")) {{ if (found >= 0) {{ return -1; }} found = {value}; }}\n'
        for word, value in words
    )
    zicc_function(
        f"zicc_byword_{table}(word: list_i8, at: i64) -> i64", exact + "let found = -1;\n" + inexact + "return found;"
    )


_byword("mon", MON_NAMES)
_byword("wday", WDAY_NAMES)
_byword("lasts_table", LASTS)
_byword("line", ZI_LINE_CODES)
_byword("begin", BEGIN_YEARS)
_byword("end", END_YEARS)

zicc_function(
    "zicc_byword_lasts(word: list_i8) -> i64",
    r"""
    // a word starting with "last" followed by a non-'-' is a weekday name after the "last"
    if (zicc_ciprefix("last", 0, word) && zicc_byte(word, 4) != 0 && zicc_byte(word, 4) != '-') {
        return zicc_byword_wday(word, 4);
    }
    return zicc_byword_lasts_table(word, 0);
    """,
)

# --- sscanf's number conversions (glibc: leading white space, a sign, decimal digits; the value saturates as
# strtol's; `%d` stores the long's low 32 bits) ---

zicc_function(
    "zicc_scan_end(string: list_i8, at: i64) -> i64",
    r"""
    // the index after the number sscanf's %ld reads from the byte `at` of `string`, -1 when it reads none
    let i = at;
    while white_space (i < len(string) && zicc_is_space(zicc_byte(string, i))) { i = i + 1; }
    if (zicc_byte(string, i) == '+' || zicc_byte(string, i) == '-') { i = i + 1; }
    if (!zicc_is_digit(zicc_byte(string, i))) { return -1; }
    while digits (zicc_is_digit(zicc_byte(string, i))) { i = i + 1; }
    return i;
    """,
)

zicc_function(
    "zicc_scan_value(string: list_i8, at: i64) -> i64",
    r"""
    // the value of the number sscanf's %ld reads from the byte `at` of `string` (one is there): saturated
    let i = at;
    while white_space (zicc_is_space(zicc_byte(string, i))) { i = i + 1; }
    let negative = zicc_byte(string, i) == '-';
    if (zicc_byte(string, i) == '+' || negative) { i = i + 1; }
    // accumulated negatively: the magnitude of the minimum is one more than the maximum's
    let value = 0;
    let saturated = false;
    while digits (zicc_is_digit(zicc_byte(string, i))) {
        let digit = zicc_byte(string, i) - '0';
        if (!saturated) {
            if (value < (-9223372036854775807 - 1 + digit) / 10) {
                saturated = true;
            } else {
                value = value * 10 - digit;
            }
        }
        i = i + 1;
    }
    if (saturated) { return negative ? -9223372036854775807 - 1 : 9223372036854775807; }
    if (negative) { return value; }
    if (value == -9223372036854775807 - 1) { return 9223372036854775807; }
    return -value;
    """,
)

zicc_function(
    "zicc_scan_int(string: list_i8, at: i64) -> i64",
    r"""return wrap(wrap(zicc_scan_value(string, at), i32), i64);""",
)

# gethms's `msgid`: 0 invalid UT offset, 1 invalid saved time, 2 invalid time of day

zicc_function(
    "zicc_gethms(globals: zicc_globals, string: list_i8, msgid: i64) -> i64 !",
    r"""
    // h, -h, hh:mm, -hh:mm, hh:mm:ss, -hh:mm:ss (seconds with a fraction) as seconds; `msgid` names the error
    if (len(string) == 0) { return 0; }
    let position = 0;
    let sign = 1;
    if (zicc_byte(string, 0) == '-') { sign = -1; position = 1; }
    let hh = 0; let mm = 0; let ss = 0; let tenths = 0;
    let hhx = 0; let mmx = 0; let ssx = 0; let xr = '0';
    // sscanf(string, "%ld%c%d%c%d%c%1d%*[0]%c%*[0123456789]%c", ...)'s count
    let count = block scan {
        let end = zicc_scan_end(string, position);
        if (end < 0) { yield scan 0; }
        hh = zicc_scan_value(string, position); position = end;
        if (position >= len(string)) { yield scan 1; }
        hhx = zicc_byte(string, position); position = position + 1;
        end = zicc_scan_end(string, position);
        if (end < 0) { yield scan 2; }
        mm = zicc_scan_int(string, position); position = end;
        if (position >= len(string)) { yield scan 3; }
        mmx = zicc_byte(string, position); position = position + 1;
        end = zicc_scan_end(string, position);
        if (end < 0) { yield scan 4; }
        ss = zicc_scan_int(string, position); position = end;
        if (position >= len(string)) { yield scan 5; }
        ssx = zicc_byte(string, position); position = position + 1;
        while white_space (position < len(string) && zicc_is_space(zicc_byte(string, position))) {
            position = position + 1;
        }
        if (!zicc_is_digit(zicc_byte(string, position))) { yield scan 6; }
        tenths = zicc_byte(string, position) - '0'; position = position + 1;
        if (zicc_byte(string, position) != '0') { yield scan 7; }
        while zeros (zicc_byte(string, position) == '0') { position = position + 1; }
        if (position >= len(string)) { yield scan 7; }
        xr = zicc_byte(string, position); position = position + 1;
        if (!zicc_is_digit(zicc_byte(string, position))) { yield scan 8; }
        while digits (zicc_is_digit(zicc_byte(string, position))) { position = position + 1; }
        if (position >= len(string)) { yield scan 8; }
        yield scan 9;
    };
    let ok = count == 1 || count == 3 || count == 5 || count == 7 || count == 8;
    if (count == 8) { ok = zicc_is_digit(xr); }
    if (count >= 7) { ok = ok && ssx == '.'; }
    if (count >= 5) { ok = ok && mmx == ':'; }
    if (count >= 3) { ok = ok && hhx == ':'; }
    if (!ok || hh < 0 || mm < 0 || mm >= 60 || ss < 0 || ss > 60) {
        if (msgid == 0) { fail zicc_invalid_ut_offset(zicc_where_of(globals)); }
        if (msgid == 1) { fail zicc_invalid_saved_time(zicc_where_of(globals)); }
        fail zicc_invalid_time_of_day(zicc_where_of(globals));
    }
    // round to even
    if (5 + ((ss ^ 1) & (xr == '0' ? 1 : 0)) <= tenths) { ss = ss + 1; }
    let r = zicc_oadd(globals, zicc_omul(globals, hh, sign * 3600), sign * (mm * 60 + ss));
    // 4 * r fits
    let discarded = zicc_omul(globals, r, 4);
    return r;
    """,
)

zicc_function(
    "zicc_save_dst(field: list_i8) -> i64",
    r"""
    // getsave's suffix: 'd' 1, 's' 0, else -1
    let fieldlen = len(field);
    if (fieldlen == 0) { return -1; }
    let suffix = zicc_byte(field, fieldlen - 1);
    return suffix == 'd' ? 1 : suffix == 's' ? 0 : -1;
    """,
)

zicc_function(
    "zicc_getsave(globals: zicc_globals, field: list_i8) -> i64 !",
    r"""
    // getsave's save (its isdst: zicc_save_dst, else the save is nonzero)
    let fieldlen = len(field);
    return zicc_gethms(globals, zicc_save_dst(field) >= 0 ? zicc_substring(field, 0, fieldlen - 1) : field, 1);
    """,
)

# --- reading the input (infile and the line parsers) ---

# a rule's `dycode`: 0 DC_DOM, 1 DC_DOWGEQ, 2 DC_DOWLEQ; zic_t's limits are the bodies' literals

zicc_function(
    "zicc_len_months(leap: bool, month: i64) -> i64",
    r"""
    // len_months[leap][month]
    if (month == 1) { return leap ? 29 : 28; }
    return month == 3 || month == 5 || month == 8 || month == 10 ? 30 : 31;
    """,
)

zicc_function(
    "zicc_scans_whole(string: list_i8) -> bool",
    r"""
    // sscanf(string, "%ld%c", ...) == 1: a number and nothing after it
    return zicc_scan_end(string, 0) == len(string);
    """,
)

zicc_function(
    "zicc_getfields(globals: zicc_globals, line: list_i8) -> list_list_i8 !",
    r"""
    // the line's fields: white space separated, '#' starts a comment, quotes group (and are removed), a field
    // "-" is the empty string
    let array = newlist(list_i8);
    let cp = 0;
    loop fields {
        while white_space (zicc_is_space(zicc_byte(line, cp))) { cp = cp + 1; }
        if (zicc_byte(line, cp) == 0 || zicc_byte(line, cp) == '#') { break fields; }
        let field = newlist(i8);
        loop characters {
            let character = zicc_byte(line, cp);
            cp = cp + 1;
            if (character != '"') {
                push(field, wrap(character, i8));
            } else {
                loop quoted {
                    let quoted_character = zicc_byte(line, cp);
                    cp = cp + 1;
                    if (quoted_character == '"') { break quoted; }
                    if (quoted_character == 0) { fail zicc_odd_quotes(zicc_where_of(globals)); }
                    push(field, wrap(quoted_character, i8));
                }
            }
            let next = zicc_byte(line, cp);
            if (next == 0 || next == '#' || zicc_is_space(next)) { break characters; }
        }
        if (zicc_is_space(zicc_byte(line, cp))) { cp = cp + 1; }
        if (len(array) == 10) { fail zicc_too_many_fields(zicc_where_of(globals)); }
        if (len(field) == 1 && zicc_byte(field, 0) == '-') { push(array, newlist(i8)); } else { push(array, field); }
    }
    return array;
    """,
)

zicc_function(
    "zicc_componentcheck(globals: zicc_globals, name: list_i8, component: i64, end: i64) -> i64 !",
    r"""
    if (end == component) {
        if (len(name) == 0) { fail zicc_empty_file_name(zicc_where_of(globals)); }
        if (component == 0) { fail zicc_file_name_leading_slash(zicc_where_of(globals)); }
        if (end < len(name)) { fail zicc_file_name_double_slash(zicc_where_of(globals)); }
        fail zicc_file_name_trailing_slash(zicc_where_of(globals));
    }
    if (end - component <= 2 && zicc_byte(name, component) == '.' && zicc_byte(name, end - 1) == '.') {
        fail zicc_file_name_dot_component(zicc_where_of(globals));
    }
    return 0;
    """,
)

zicc_function(
    "zicc_namecheck(globals: zicc_globals, name: list_i8) -> i64 !",
    r"""
    let component = 0;
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_byte(name, i) == '/') {
            zicc_componentcheck(globals, name, component, i);
            component = i + 1;
        }
    }
    zicc_componentcheck(globals, name, component, len(name));
    return 0;
    """,
)

zicc_function("zicc_isleap(year: i64) -> bool", r"""return year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);""")

zicc_function(
    "zicc_rpytime(globals: zicc_globals, month: i64, dycode: i64, dayofmonth: i64, wday: i64, tod: i64, "
    "wantedy: i64) -> i64 !",
    r"""
    // the rule's time in the year `wantedy`, in seconds since 1970-01-01 00:00 local time
    let m = 0;
    let y = 1970;
    let yrem = wantedy % 400 - y % 400;
    let dayoff = zicc_omul(globals, wantedy / 400 - y / 400 + yrem / 400 - (yrem % 400 < 0 ? 1 : 0), 146097);
    let reduced_year = y + (yrem + 800) % 400;
    while years (reduced_year != y) {
        dayoff = zicc_oadd(globals, dayoff, zicc_isleap(y) ? 366 : 365);
        y = y + 1;
    }
    while months (m != month) {
        dayoff = zicc_oadd(globals, dayoff, zicc_len_months(zicc_isleap(y), m));
        m = m + 1;
    }
    let i = dayofmonth;
    if (m == 1 && i == 29 && !zicc_isleap(y)) {
        if (dycode == 2) { i = i - 1; } else { fail zicc_feb29_non_leap(zicc_where_of(globals)); }
    }
    i = i - 1;
    dayoff = zicc_oadd(globals, dayoff, i);
    if (dycode == 1 || dycode == 2) {
        let weekday = (4 + dayoff % 7 + 7) % 7;
        while wdays (weekday != wday) {
            if (dycode == 1) {
                dayoff = zicc_oadd(globals, dayoff, 1);
                weekday = weekday + 1;
                if (weekday >= 7) { weekday = 0; }
            } else {
                dayoff = zicc_oadd(globals, dayoff, -1);
                weekday = weekday - 1;
                if (weekday < 0) { weekday = 6; }
            }
        }
    }
    let t = zicc_omul(globals, dayoff, 86400);
    return zicc_oadd(globals, t, tod);
    """,
)

zicc_function(
    "zicc_rulesub(globals: zicc_globals, name: list_i8, save: i64, isdst: bool, abbrvar: list_i8, loyearp: list_i8, "
    "hiyearp: list_i8, typep: list_i8, monthp: list_i8, dayp: list_i8, timep: list_i8) -> zicc_rule !",
    r"""
    // a rule of the current line (rulesub: the fields after the name, but SAVE and LETTERS, given)
    let month = zicc_byword_mon(monthp, 0);
    if (month < 0) { fail zicc_invalid_month(zicc_where_of(globals)); }
    let todisstd = false;
    let todisut = false;
    let dp = timep;
    if (len(dp) != 0) {
        let suffix = zicc_lowerit(zicc_byte(dp, len(dp) - 1));
        if (suffix == 's') { todisstd = true; todisut = false; dp = zicc_substring(timep, 0, len(timep) - 1); }
        else if (suffix == 'w') { todisstd = false; todisut = false; dp = zicc_substring(timep, 0, len(timep) - 1); }
        else if (suffix == 'g' || suffix == 'u' || suffix == 'z') {
            todisstd = true; todisut = true; dp = zicc_substring(timep, 0, len(timep) - 1);
        }
    }
    let tod = zicc_gethms(globals, dp, 2);
    let loyear = 1900;
    if (zicc_byword_begin(loyearp, 0) < 0) {
        if (!zicc_scans_whole(loyearp)) { fail zicc_invalid_starting_year(zicc_where_of(globals)); }
        loyear = zicc_scan_value(loyearp, 0);
    }
    let lp = zicc_byword_end(hiyearp, 0);
    let hiwasnum = lp < 0;
    let hiyear = loyear;
    if (lp == 1) { hiyear = 9223372036854775807; }
    if (hiwasnum) {
        if (!zicc_scans_whole(hiyearp)) { fail zicc_invalid_ending_year(zicc_where_of(globals)); }
        hiyear = zicc_scan_value(hiyearp, 0);
    }
    if (loyear > hiyear) { fail zicc_starting_after_ending(zicc_where_of(globals)); }
    if (len(typep) != 0) { fail zicc_year_type(zicc_where_of(globals)); }
    let dycode = 0;
    let wday = 0;
    let dayofmonth = 0;
    let lasts_value = zicc_byword_lasts(dayp);
    if (lasts_value >= 0) {
        dycode = 2;
        wday = lasts_value;
        dayofmonth = zicc_len_months(true, month);
    } else {
        let ep = zicc_strchr(dayp, 0, '<');
        if (ep >= 0) { dycode = 2; } else {
            ep = zicc_strchr(dayp, 0, '>');
            if (ep >= 0) { dycode = 1; } else { ep = 0; dycode = 0; }
        }
        let number_at = ep;
        if (dycode != 0) {
            if (zicc_byte(dayp, ep + 1) != '=') { fail zicc_invalid_day_of_month(zicc_where_of(globals)); }
            wday = zicc_byword_wday(zicc_substring(dayp, 0, ep), 0);
            if (wday < 0) { fail zicc_invalid_weekday(zicc_where_of(globals)); }
            number_at = ep + 2;
        }
        let rest = zicc_substring(dayp, number_at, len(dayp));
        if (!zicc_scans_whole(rest)) { fail zicc_invalid_day_of_month(zicc_where_of(globals)); }
        dayofmonth = zicc_scan_int(rest, 0);
        if (dayofmonth <= 0 || dayofmonth > zicc_len_months(true, month)) {
            fail zicc_invalid_day_of_month(zicc_where_of(globals));
        }
    }
    return zicc_rule{
        filenum: globals.location[0], linenum: globals.location[1], name: name, loyear: loyear, hiyear: hiyear,
        hiwasnum: hiwasnum, month: month, dycode: dycode, dayofmonth: dayofmonth, wday: wday, tod: tod,
        todisstd: todisstd, todisut: todisut, isdst: isdst, save: save, abbrvar: abbrvar,
    };
    """,
)

zicc_function(
    "zicc_inrule(globals: zicc_globals, fields: list_list_i8) -> i64 !",
    r"""
    if (len(fields) != 10) { fail zicc_rule_fields(zicc_where_of(globals)); }
    let first = zicc_byte(fields[1], 0);
    if (first == 0 || zicc_is_space(first) || first == '+' || first == '-' || zicc_is_digit(first)) {
        fail zicc_invalid_rule_name(zicc_where_of(globals));
    }
    let save = zicc_getsave(globals, fields[8]);
    let dst = zicc_save_dst(fields[8]);
    let isdst = dst < 0 ? save != 0 : dst == 1;
    push(globals.rules,
        zicc_rulesub(globals, fields[1], save, isdst, fields[9], fields[2], fields[3], fields[4], fields[5], fields[6],
            fields[7]));
    push(globals.r_todo, false);
    push(globals.r_temp, 0);
    return 0;
    """,
)

zicc_function(
    "zicc_inzsub(globals: zicc_globals, fields: list_list_i8, iscont: bool) -> bool !",
    r"""
    // a zone line's fields after its name (from `field_base`); true when an UNTIL field asks for a continuation line
    let field_base = iscont ? 0 : 2;
    if (!iscont) { zicc_namecheck(globals, fields[1]); }
    let stdoff = zicc_gethms(globals, fields[field_base], 0);
    let format_field = fields[field_base + 2];
    let cp = zicc_strchr(format_field, 0, '%');
    let specifier = 0;
    if (cp >= 0) {
        let conversion = zicc_byte(format_field, cp + 1);
        if ((conversion != 's' && conversion != 'z') || zicc_strchr(format_field, cp + 1, '%') >= 0
            || zicc_strchr(format_field, 0, '/') >= 0) {
            fail zicc_invalid_abbreviation_format(zicc_where_of(globals));
        }
        specifier = conversion;
    }
    let nfields = len(fields);
    let hasuntil = nfields > field_base + 3;
    let until = -1;
    if (hasuntil) {
        push(globals.until_rules, zicc_rulesub(
            globals, newlist(i8), 0, false, newlist(i8), fields[field_base + 3], "only", newlist(i8),
            nfields > field_base + 4 ? fields[field_base + 4] : "Jan",
            nfields > field_base + 5 ? fields[field_base + 5] : "1",
            nfields > field_base + 6 ? fields[field_base + 6] : "0"));
        until = len(globals.until_rules) - 1;
        let untilyear = globals.until_rules[until].loyear;
        push(globals.until_times, zicc_rpytime(globals, globals.until_rules[until].month,
            globals.until_rules[until].dycode, globals.until_rules[until].dayofmonth, globals.until_rules[until].wday,
            globals.until_rules[until].tod, untilyear));
        let nzones = len(globals.zones);
        if (iscont && nzones > 0
            && globals.until_times[globals.zones[nzones - 1].until] >= globals.until_times[until]) {
            fail zicc_until_not_after(zicc_where_of(globals));
        }
    }
    // %z is kept as %s in the format (the specifier remembers it)
    let format = zicc_substring(format_field, 0, len(format_field));
    if (specifier == 'z') { format[cp + 1] = wrap('s', i8); }
    push(globals.zones, zicc_zone{
        filenum: globals.location[0], linenum: globals.location[1], hasname: !iscont,
            name: iscont ? newlist(i8) : fields[1],
        rule: fields[field_base + 1], format: format, format_specifier: specifier, stdoff: stdoff, until: until,
    });
    push(globals.z_rules_base, 0);
    push(globals.z_nrules, 0);
    push(globals.z_save, 0);
    push(globals.z_isdst, false);
    return hasuntil;
    """,
)

zicc_function(
    "zicc_inzone(globals: zicc_globals, fields: list_list_i8) -> bool !",
    r"""
    let nfields = len(fields);
    if (nfields < 5 || nfields > 9) { fail zicc_zone_fields(zicc_where_of(globals)); }
    for duplicates (let i = 0; i < len(globals.zones); i = i + 1) {
        if (globals.zones[i].hasname && zicc_strcmp(globals.zones[i].name, fields[1]) == 0) {
            fail zicc_duplicate_zone(zicc_where_of(globals));
        }
    }
    return zicc_inzsub(globals, fields, false);
    """,
)

zicc_function(
    "zicc_inzcont(globals: zicc_globals, fields: list_list_i8) -> bool !",
    r"""
    let nfields = len(fields);
    if (nfields < 3 || nfields > 7) { fail zicc_zone_continuation_fields(zicc_where_of(globals)); }
    return zicc_inzsub(globals, fields, true);
    """,
)

zicc_function(
    "zicc_inlink(globals: zicc_globals, fields: list_list_i8) -> i64 !",
    r"""
    if (len(fields) != 3) { fail zicc_link_fields(zicc_where_of(globals)); }
    if (len(fields[1]) == 0) { fail zicc_blank_link_target(zicc_where_of(globals)); }
    zicc_namecheck(globals, fields[1]);
    zicc_namecheck(globals, fields[2]);
    push(globals.links,
        zicc_link{filenum: globals.location[0], linenum: globals.location[1], target: fields[1], linkname: fields[2]});
    return 0;
    """,
)

zicc_function(
    "zicc_infile(globals: zicc_globals, content: text, fnum: i64) -> i64 !",
    r"""
    let length = text_length(content);
    let position = 0;
    let wantcont = false;
    for lines (let num = 1; true; num = num + 1) {
        zicc_eats(globals, fnum, num, 0, -1);
        if (position >= length) { break lines; }
        // inputline: the buffer holds 2048 bytes with the NUL
        let line = newlist(i8);
        loop read {
            if (position >= length) { fail zicc_unterminated_line(zicc_where_of(globals)); }
            let character = wrap(text_byte(content, position), i64);
            position = position + 1;
            if (character == '\n') { break read; }
            if (character == 0) { fail zicc_nul_input_byte(zicc_where_of(globals)); }
            push(line, wrap(character, i8));
            if (len(line) == 2048) { fail zicc_line_too_long(zicc_where_of(globals)); }
        }
        let fields = zicc_getfields(globals, line);
        if (len(fields) == 0) { continue lines; }
        if (wantcont) {
            wantcont = zicc_inzcont(globals, fields);
        } else {
            let lp = zicc_byword_line(fields[0], 0);
            if (lp < 0) { fail zicc_unknown_line_type(zicc_where_of(globals)); }
            if (lp == 0) { zicc_inrule(globals, fields); wantcont = false; }
            if (lp == 1) { wantcont = zicc_inzone(globals, fields); }
            if (lp == 2) { zicc_inlink(globals, fields); wantcont = false; }
        }
    }
    if (wantcont) { fail zicc_expected_continuation(zicc_where_of(globals)); }
    return 0;
    """,
)

# --- sorting (glibc's qsort is a merge sort: stable) and associate ---

zicc_function(
    "zicc_compare(globals: zicc_globals, kind: i64, a: i64, b: i64) -> i64",
    r"""
    // the qsort comparison `kind` of the entries `a` and `b`: rcomp, qsort_linkcmp, atcomp, or the output files' names
    if (kind == 0) { return zicc_strcmp(globals.rules[a].name, globals.rules[b].name); }
    if (kind == 1) {
        let result = zicc_strcmp(globals.links[a].linkname, globals.links[b].linkname);
        if (result != 0) { return result; }
        if (globals.links[a].filenum != globals.links[b].filenum) {
            return globals.links[a].filenum < globals.links[b].filenum ? -1 : 1;
        }
        return globals.links[a].linenum < globals.links[b].linenum
            ? -1
            : globals.links[a].linenum > globals.links[b].linenum ? 1 : 0;
    }
    if (kind == 3) { return zicc_strcmp(globals.file_name[a], globals.file_name[b]); }
    return globals.at_at[a] < globals.at_at[b] ? -1 : globals.at_at[a] > globals.at_at[b] ? 1 : 0;
    """,
)

zicc_function(
    "zicc_merge_sort(globals: zicc_globals, kind: i64, count: i64) -> list_i64",
    r"""
    // the order of the entries 0..scalars-1 by the comparison `kind`, stable (a bottom-up merge sort)
    let first = newlist(i64);
    let second = newlist(i64);
    for init (let i = 0; i < count; i = i + 1) { push(first, i); push(second, i); }
    let flip = false;
    for widths (let width = 1; width < count; width = width * 2) {
        let source = flip ? second : first;
        let destination = flip ? first : second;
        for runs (let low = 0; low < count; low = low + 2 * width) {
            let middle = low + width < count ? low + width : count;
            let high = low + 2 * width < count ? low + 2 * width : count;
            let i = low;
            let j = middle;
            for merge (let position = low; position < high; position = position + 1) {
                if (i < middle && (j >= high || zicc_compare(globals, kind, source[i], source[j]) <= 0)) {
                    destination[position] = source[i];
                    i = i + 1;
                } else {
                    destination[position] = source[j];
                    j = j + 1;
                }
            }
        }
        flip = !flip;
    }
    return flip ? second : first;
    """,
)

zicc_function(
    "zicc_associate(globals: zicc_globals) -> i64 !",
    r"""
    let nrules = len(globals.rules);
    if (nrules > 1) {
        let order = zicc_merge_sort(globals, 0, nrules);
        let copy = newlist(zicc_rule);
        for permute (let i = 0; i < nrules; i = i + 1) { push(copy, globals.rules[order[i]]); }
        for copy_back (let i = 0; i < nrules; i = i + 1) { globals.rules[i] = copy[i]; }
    }
    let nzones = len(globals.zones);
    let out = 0;
    for groups (let base = 0; base < nrules; base = out) {
        out = base + 1;
        while same (out < nrules && zicc_strcmp(globals.rules[base].name, globals.rules[out].name) == 0) {
            out = out + 1;
        }
        for zones (let i = 0; i < nzones; i = i + 1) {
            if (zicc_strcmp(globals.zones[i].rule, globals.rules[base].name) == 0) {
                globals.z_rules_base[i] = base;
                globals.z_nrules[i] = out - base;
            }
        }
    }
    for ruleless (let i = 0; i < nzones; i = i + 1) {
        if (globals.z_nrules[i] == 0) {
            // maybe a local standard time offset
            zicc_eats(globals, globals.zones[i].filenum, globals.zones[i].linenum, 0, -1);
            let save = zicc_getsave(globals, globals.zones[i].rule);
            let dst = zicc_save_dst(globals.zones[i].rule);
            globals.z_save[i] = save;
            globals.z_isdst[i] = dst < 0 ? save != 0 : dst == 1;
            if (globals.zones[i].format_specifier == 's') { fail zicc_percent_s_ruleless(zicc_where_of(globals)); }
        }
    }
    return 0;
    """,
)

# --- abbreviations and the TZ string (doabbr, stringzone) ---

zicc_function(
    "zicc_push_decimal(output: list_i8, value: i64) -> i64",
    r"""
    // appends sprintf's "%d" of `value` (0 or more); the value is 0 (a statement)
    if (value >= 10) { zicc_push_decimal(output, value / 10); }
    push(output, wrap('0' + value % 10, i8));
    return 0;
    """,
)

zicc_function(
    "zicc_abbroffset(globals: zicc_globals, offset: i64) -> list_i8 !",
    r"""
    // %z's expansion of the UT offset
    if (!(-360000 < offset && offset < 360000)) { fail zicc_percent_z_magnitude(zicc_where_of(globals)); }
    let magnitude = offset < 0 ? -offset : offset;
    let seconds = magnitude % 60;
    let minutes = magnitude / 60 % 60;
    let hours = magnitude / 3600;
    let result = newlist(i8);
    push(result, wrap(offset < 0 ? '-' : '+', i8));
    push(result, wrap('0' + hours / 10, i8));
    push(result, wrap('0' + hours % 10, i8));
    if (minutes != 0 || seconds != 0) {
        push(result, wrap('0' + minutes / 10, i8));
        push(result, wrap('0' + minutes % 10, i8));
        if (seconds != 0) {
            push(result, wrap('0' + seconds / 10, i8));
            push(result, wrap('0' + seconds % 10, i8));
        }
    }
    return result;
    """,
)

zicc_function(
    "zicc_doabbr(globals: zicc_globals, format: list_i8, format_specifier: i64, stdoff: i64, letters_kind: i64, "
    "letters: list_i8, isdst: bool, save: i64, doquotes: bool) -> list_i8 !",
    r"""
    // the abbreviation of the format; the letters are null (`letters_kind` 0: "%s"), disabled (1: no abbreviation,
    // empty) or `letters` (2)
    let abbr = newlist(i8);
    let slash = zicc_strchr(format, 0, '/');
    if (slash < 0) {
        let letters_text = letters;
        if (format_specifier == 'z') { letters_text = zicc_abbroffset(globals, stdoff + save); }
        else if (letters_kind == 0) { letters_text = "%s"; }
        else if (letters_kind == 1) { return abbr; }
        // sprintf(abbr, format, letters): the format has at most one %, a %s
        for format_scan (let i = 0; i < len(format); i = i + 1) {
            if (zicc_byte(format, i) == '%') {
                zicc_append(abbr, letters_text);
                i = i + 1;
            } else {
                push(abbr, format[i]);
            }
        }
    } else if (isdst) {
        zicc_append(abbr, zicc_substring(format, slash + 1, len(format)));
    } else {
        zicc_append(abbr, zicc_substring(format, 0, slash));
    }
    if (!doquotes) { return abbr; }
    let cp = 0;
    while alpha (zicc_is_alpha(zicc_byte(abbr, cp))) { cp = cp + 1; }
    if (len(abbr) > 0 && cp == len(abbr)) { return abbr; }
    let quoted = "<";
    zicc_append(quoted, abbr);
    push(quoted, wrap('>', i8));
    return quoted;
    """,
)

zicc_function(
    "zicc_stringoffset(result: list_i8, offset: i64) -> bool",
    r"""
    // appends the TZ string offset; false when it is a week or more (the TZ string is then dropped)
    let magnitude = offset < 0 ? -offset : offset;
    let seconds = magnitude % 60;
    let minutes = magnitude / 60 % 60;
    let hours = magnitude / 3600;
    if (hours >= 168) { return false; }
    if (offset < 0) { push(result, wrap('-', i8)); }
    zicc_push_decimal(result, hours);
    if (minutes != 0 || seconds != 0) {
        push(result, wrap(':', i8));
        zicc_push_decimal(result, minutes / 10);
        zicc_push_decimal(result, minutes % 10);
        if (seconds != 0) {
            push(result, wrap(':', i8));
            zicc_push_decimal(result, seconds / 10);
            zicc_push_decimal(result, seconds % 10);
        }
    }
    return true;
    """,
)

zicc_function(
    "zicc_stringrule(result: list_i8, month: i64, dycode: i64, dayofmonth: i64, rule_wday: i64, rule_tod: i64, "
    "todisut: bool, todisstd: bool, isdst: bool, save: i64, stdoff: i64) -> i64",
    r"""
    // appends the TZ string rule; its compatibility year, -1 when there is none
    let tod = rule_tod;
    let compat = 0;
    if (dycode == 0) {
        if (dayofmonth == 29 && month == 1) { return -1; }
        let total = 0;
        for months (let month_index = 0; month_index < month; month_index = month_index + 1) {
            total = total + zicc_len_months(false, month_index);
        }
        if (month <= 1) { zicc_push_decimal(result, total + dayofmonth - 1); }
        else { push(result, wrap('J', i8)); zicc_push_decimal(result, total + dayofmonth); }
    } else {
        let wday = rule_wday;
        let week = 0;
        if (dycode == 1) {
            let wdayoff = (dayofmonth - 1) % 7;
            if (wdayoff != 0) { compat = 2013; }
            wday = wday - wdayoff;
            tod = tod + wdayoff * 86400;
            week = 1 + (dayofmonth - 1) / 7;
        } else if (dayofmonth == zicc_len_months(true, month)) {
            week = 5;
        } else {
            let wdayoff = dayofmonth % 7;
            if (wdayoff != 0) { compat = 2013; }
            wday = wday - wdayoff;
            tod = tod + wdayoff * 86400;
            week = dayofmonth / 7;
        }
        if (wday < 0) { wday = wday + 7; }
        push(result, wrap('M', i8));
        zicc_push_decimal(result, month + 1);
        push(result, wrap('.', i8));
        zicc_push_decimal(result, week);
        push(result, wrap('.', i8));
        zicc_push_decimal(result, wday);
    }
    if (todisut) { tod = tod + stdoff; }
    if (todisstd && !isdst) { tod = tod + save; }
    if (tod != 7200) {
        push(result, wrap('/', i8));
        if (!zicc_stringoffset(result, tod)) { return -1; }
        if (tod < 0) {
            if (compat < 2013) { compat = 2013; }
        } else if (86400 <= tod) {
            if (compat < 1994) { compat = 1994; }
        }
    }
    return compat;
    """,
)

zicc_function(
    "zicc_rule_cmp(globals: zicc_globals, a: i64, b: i64) -> i64",
    r"""
    // rule_cmp of the rules a and b (-1: null)
    if (a < 0) { return b < 0 ? 0 : -1; }
    if (b < 0) { return 1; }
    if (globals.rules[a].hiyear != globals.rules[b].hiyear) {
        return globals.rules[a].hiyear < globals.rules[b].hiyear ? -1 : 1;
    }
    if (globals.rules[a].hiyear == 9223372036854775807) { return 0; }
    if (globals.rules[a].month != globals.rules[b].month) { return globals.rules[a].month - globals.rules[b].month; }
    return globals.rules[a].dayofmonth - globals.rules[b].dayofmonth;
    """,
)

zicc_function(
    "zicc_stringzone(globals: zicc_globals, result: list_list_i8, zone_first: i64, zonecount: i64) -> i64 !",
    r"""
    // the proleptic TZ string of the zone (result[0]: empty when there is none) and its compatibility year, negative
    // when there is none
    result[0] = newlist(i8);
    let zone = zone_first + zonecount - 1;
    let nrules = globals.z_nrules[zone];
    let base = globals.z_rules_base[zone];
    let laststd = -1;
    let lastdst = -1;
    for last (let i = 0; i < nrules; i = i + 1) {
        let rp = base + i;
        let cmp = zicc_rule_cmp(globals, globals.rules[rp].isdst ? lastdst : laststd, rp);
        if (cmp < 0) {
            if (globals.rules[rp].isdst) { lastdst = rp; } else { laststd = rp; }
        } else if (cmp == 0) {
            return -1;
        }
    }
    let dstcmp = nrules != 0 ? zicc_rule_cmp(globals, lastdst, laststd) : globals.z_isdst[zone] ? 1 : -1;
    // the std and dst rules (a list of none or one; null letters: `*_null`) and zones (format, specifier, offset)
    let std_rules = newlist(zicc_rule);
    let dst_rules = newlist(zicc_rule);
    if (laststd >= 0) { push(std_rules, globals.rules[laststd]); }
    if (lastdst >= 0) { push(dst_rules, globals.rules[lastdst]); }
    let std_null = laststd < 0;
    let dst_null = lastdst < 0;
    let std_format = globals.zones[zone].format;
    let std_specifier = globals.zones[zone].format_specifier;
    let std_stdoff = globals.zones[zone].stdoff;
    let dst_format = globals.zones[zone].format;
    let dst_specifier = globals.zones[zone].format_specifier;
    let dst_stdoff = globals.zones[zone].stdoff;
    if (dstcmp < 0) {
        // standard time all year
        dst_rules = newlist(zicc_rule);
    } else if (0 < dstcmp) {
        // DST all year: a fake zone with negative DST for the typical positive one
        let save = lastdst >= 0 ? globals.rules[lastdst].save : globals.z_save[zone];
        if (0 <= save) {
            std_stdoff = globals.zones[zone].stdoff + 2 * save;
            std_format = "XXX";
            std_specifier = 0;
            dst_stdoff = std_stdoff;
        }
        let dst_save = save < 0 ? save : -save;
        let dst_letters = lastdst >= 0 ? globals.rules[lastdst].abbrvar : newlist(i8);
        let std_letters = save < 0 && laststd >= 0 ? globals.rules[laststd].abbrvar : newlist(i8);
        std_null = !(save < 0 && laststd >= 0);
        dst_null = lastdst < 0;
        dst_rules = newlist(zicc_rule);
        push(dst_rules, zicc_rule{
            filenum: 0, linenum: 0, name: newlist(i8), loyear: 0, hiyear: 0, hiwasnum: false, month: 0, dycode: 0,
            dayofmonth: 1, wday: 0, tod: 0, todisstd: false, todisut: false, isdst: true, save: dst_save,
            abbrvar: dst_letters,
        });
        std_rules = newlist(zicc_rule);
        push(std_rules, zicc_rule{
            filenum: 0, linenum: 0, name: newlist(i8), loyear: 0, hiyear: 0, hiwasnum: false, month: 11, dycode: 0,
            dayofmonth: 31, wday: 0, tod: 86400 + dst_save, todisstd: false, todisut: false, isdst: false, save: 0,
            abbrvar: std_letters,
        });
    }
    let zone_string = zicc_doabbr(globals, std_format, std_specifier, std_stdoff,
        len(std_rules) > 0 && !std_null ? 2 : 0, len(std_rules) > 0 ? std_rules[0].abbrvar : newlist(i8), false, 0,
        true);
    if (!zicc_stringoffset(zone_string, -std_stdoff)) { return -1; }
    if (len(dst_rules) == 0) { result[0] = zone_string; return 0; }
    let compat = 0;
    zicc_append(zone_string,
        zicc_doabbr(globals, dst_format, dst_specifier, dst_stdoff, dst_null ? 0 : 2, dst_rules[0].abbrvar,
            dst_rules[0].isdst, dst_rules[0].save, true));
    if (dst_rules[0].save != 3600) {
        if (!zicc_stringoffset(zone_string, -(dst_stdoff + dst_rules[0].save))) { return -1; }
    }
    push(zone_string, wrap(',', i8));
    let c = zicc_stringrule(zone_string, dst_rules[0].month, dst_rules[0].dycode, dst_rules[0].dayofmonth,
        dst_rules[0].wday, dst_rules[0].tod, dst_rules[0].todisut, dst_rules[0].todisstd, dst_rules[0].isdst,
        dst_rules[0].save, std_stdoff);
    if (c < 0) { return -1; }
    if (compat < c) { compat = c; }
    push(zone_string, wrap(',', i8));
    c = zicc_stringrule(zone_string, std_rules[0].month, std_rules[0].dycode, std_rules[0].dayofmonth,
        std_rules[0].wday, std_rules[0].tod, std_rules[0].todisut, std_rules[0].todisstd, std_rules[0].isdst,
        dst_rules[0].save, std_stdoff);
    if (c < 0) { return -1; }
    if (compat < c) { compat = c; }
    result[0] = zone_string;
    return compat;
    """,
)

# --- time types and transitions (addabbr, addtype, addtt) ---

zicc_function(
    "zicc_memory_equal(chs: list_i64, at: i64, string: list_i8, from: i64, count: i64) -> bool",
    r"""
    for compare (let offset = 0; offset < count; offset = offset + 1) {
        if (chs[at + offset] != zicc_byte(string, from + offset)) { return false; }
    }
    return true;
    """,
)

zicc_function(
    "zicc_chars_string(chs: list_i64, at: i64) -> list_i8",
    r"""
    // the NUL-terminated abbreviation at `at` of the characters `chs`
    let result = newlist(i8);
    for copy (let i = at; chs[i] != 0; i = i + 1) { push(result, wrap(chs[i], i8)); }
    return result;
    """,
)

zicc_function(
    "zicc_addabbr(globals: zicc_globals, chs: list_i64, counts: list_i64, count_index: i64, abbr: list_i8) -> i64 !",
    r"""
    // the index of `abbr` in the characters `chs` (counts[count_index] of them: NUL-terminated abbreviations, none a
    // suffix of another), inserted when it isn't there (replacing an abbreviation that is its suffix)
    let nchs = counts[count_index];
    let alen = len(abbr);
    let nchs_incr = alen + 1;
    let i = 0;
    while scan (i < nchs) {
        let clen = 0;
        while abbreviation (chs[i + clen] != 0) { clen = clen + 1; }
        if (alen <= clen) {
            let isuff = i + (clen - alen);
            if (zicc_memory_equal(chs, isuff, abbr, 0, alen)) { return isuff; }
        } else if (zicc_memory_equal(chs, i, abbr, alen - clen, clen)) {
            nchs_incr = alen - clen;
            break scan;
        }
        i = i + clen + 1;
    }
    if (256 < nchs + nchs_incr) { fail zicc_too_many_chars(zicc_where_of(globals)); }
    for move (let offset = nchs - i - 1; offset >= 0; offset = offset - 1) {
        chs[i + nchs_incr + offset] = chs[i + offset];
    }
    for copy (let offset = 0; offset < nchs_incr; offset = offset + 1) { chs[i + offset] = zicc_byte(abbr, offset); }
    counts[count_index] = nchs + nchs_incr;
    return i;
    """,
)

zicc_function(
    "zicc_addtype(globals: zicc_globals, utoff: i64, abbr: list_i8, isdst: i64, ttisstd: bool, ttisut: bool) -> i64 !",
    r"""
    if (!(-2147483647 <= utoff && utoff <= 2147483647)) { fail zicc_ut_offset_range(zicc_where_of(globals)); }
    let typecnt = globals.scalars[1];
    let charcnt0 = globals.scalars[2];
    let j = zicc_addabbr(globals, globals.chars, globals.scalars, 2, abbr);
    if (charcnt0 < globals.scalars[2]) {
        // indexes no earlier than the insertion move with it
        for shift (let i = 0; i < typecnt; i = i + 1) {
            if (j <= globals.desigidx[i]) { globals.desigidx[i] = globals.desigidx[i] + globals.scalars[2] - charcnt0; }
        }
    } else {
        for find (let i = 0; i < typecnt; i = i + 1) {
            if (utoff == globals.utoffs[i] && isdst == globals.isdsts[i] && j == globals.desigidx[i]
                && ttisstd == globals.ttisstds[i] && ttisut == globals.ttisuts[i]) {
                return i;
            }
        }
    }
    if (typecnt >= 256) { fail zicc_too_many_types(zicc_where_of(globals)); }
    globals.scalars[1] = typecnt + 1;
    globals.utoffs[typecnt] = utoff;
    globals.isdsts[typecnt] = isdst;
    globals.ttisstds[typecnt] = ttisstd;
    globals.ttisuts[typecnt] = ttisut;
    globals.desigidx[typecnt] = j;
    return typecnt;
    """,
)

zicc_function(
    "zicc_addtt(globals: zicc_globals, starttime: i64, type: i64) -> i64",
    r"""
    let timecnt = globals.scalars[0];
    if (timecnt == len(globals.at_at)) {
        push(globals.at_at, starttime); push(globals.at_type, type); push(globals.at_dontmerge, false);
    } else {
        globals.at_at[timecnt] = starttime; globals.at_type[timecnt] = type; globals.at_dontmerge[timecnt] = false;
    }
    globals.scalars[0] = timecnt + 1;
    return 0;
    """,
)

# --- outzone ---

# outzone's scalars shared by its parts (a list `state`)
# 0 starttime, 1 startttisstd, 2 startttisut, 3 defaulttype, 4 min_year, 5 max_year, 6 max_year0, 7 save, 8 startoff,
# 9 usestart, 10 ktime

zicc_function(
    "zicc_pick(globals: zicc_globals, state: list_i64, zone: i64) -> i64 !",
    r"""
    // the rule (of those to do) taking effect earliest in the year: its index in the zone's rules (state[10],
    // ktime: the time), -1 when none
    let base = globals.z_rules_base[zone];
    let stdoff = globals.zones[zone].stdoff;
    let k = -1;
    let ktime = 0;
    for rules (let j = 0; j < globals.z_nrules[zone]; j = j + 1) {
        let rule = base + j;
        if (!globals.r_todo[rule]) { continue rules; }
        zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum, globals.rules[rule].filenum,
            globals.rules[rule].linenum);
        let offset = globals.rules[rule].todisut ? 0 : stdoff;
        if (!globals.rules[rule].todisstd) { offset = offset + state[7]; }
        let jtime = zicc_oadd(globals, globals.r_temp[rule], -offset);
        if (k < 0 || jtime < ktime) {
            k = j;
            ktime = jtime;
        } else if (jtime == ktime) {
            zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum,
                globals.rules[base + k].filenum, globals.rules[base + k].linenum);
            fail zicc_two_rules_same_instant(zicc_where_of(globals));
        }
    }
    state[10] = ktime;
    return k;
    """,
)

zicc_function(
    "zicc_rule_abbr(globals: zicc_globals, zone: i64, rule: i64) -> list_i8 !",
    r"""
    // doabbr of the zone `zone` with the rule `rule`'s letters, isdst and save
    return zicc_doabbr(globals, globals.zones[zone].format, globals.zones[zone].format_specifier,
        globals.zones[zone].stdoff, 2, globals.rules[rule].abbrvar, globals.rules[rule].isdst,
        globals.rules[rule].save, false);
    """,
)

zicc_function(
    "zicc_outzone_years(globals: zicc_globals, state: list_i64, startbuf: list_list_i8, zone: i64, "
    "useuntil: bool) -> i64 !",
    r"""
    // the transitions of the zone line `zone`'s rules
    let base = globals.z_rules_base[zone];
    let nrules = globals.z_nrules[zone];
    let stdoff = globals.zones[zone].stdoff;
    let try_next_year = true;
    let next_year = 0;
    for years (let year = state[4]; try_next_year; year = next_year) {
        if (useuntil && year > globals.until_rules[globals.zones[zone].until].hiyear) { break years; }
        try_next_year = false;
        next_year = state[5];
        for mark (let j = 0; j < nrules; j = j + 1) {
            let rule = base + j;
            zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum, globals.rules[rule].filenum,
                globals.rules[rule].linenum);
            // the earliest year after `year` in which some rule <= j applies
            if (year < globals.rules[rule].hiyear) {
                let next = year + 1 > globals.rules[rule].loyear ? year + 1 : globals.rules[rule].loyear;
                if (next <= next_year) { next_year = next; try_next_year = true; }
            }
            let todo = year >= globals.rules[rule].loyear && year <= globals.rules[rule].hiyear;
            if (todo) {
                let time = zicc_rpytime(globals, globals.rules[rule].month, globals.rules[rule].dycode,
                    globals.rules[rule].dayofmonth, globals.rules[rule].wday, globals.rules[rule].tod, year);
                globals.r_temp[rule] = time;
                todo = time < 2147483648 || year <= state[6];
            }
            globals.r_todo[rule] = todo;
        }
        loop pick {
            let untiltime = 0;
            if (useuntil) {
                let until = globals.zones[zone].until;
                untiltime = globals.until_times[until];
                if (!globals.until_rules[until].todisut) { untiltime = zicc_oadd(globals, untiltime, -stdoff); }
                if (!globals.until_rules[until].todisstd) { untiltime = zicc_oadd(globals, untiltime, -state[7]); }
            }
            let k = zicc_pick(globals, state, zone);
            if (k < 0) { break pick; }
            let ktime = state[10];
            let rp = base + k;
            globals.r_todo[rp] = false;
            if (useuntil && ktime >= untiltime) {
                if (len(startbuf[0]) == 0 && stdoff + globals.rules[rp].save == state[8]) {
                    startbuf[0] = zicc_rule_abbr(globals, zone, rp);
                }
                break pick;
            }
            state[7] = globals.rules[rp].save;
            if (state[9] == 1 && ktime == state[0]) { state[9] = 0; }
            if (state[9] == 1 && ktime < state[0]) {
                // before the start: only the start's offset and abbreviation
                state[8] = stdoff + state[7];
                startbuf[0] = zicc_rule_abbr(globals, zone, rp);
            } else {
                if (state[9] == 1 && len(startbuf[0]) == 0 && state[8] == stdoff + state[7]) {
                    startbuf[0] = zicc_rule_abbr(globals, zone, rp);
                }
                zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum, globals.rules[rp].filenum,
                    globals.rules[rp].linenum);
                let ab = zicc_rule_abbr(globals, zone, rp);
                let type = zicc_addtype(globals, stdoff + globals.rules[rp].save, ab, globals.rules[rp].isdst ? 1 : 0,
                    globals.rules[rp].todisstd, globals.rules[rp].todisut);
                if (state[3] < 0 && !globals.rules[rp].isdst) { state[3] = type; }
                zicc_addtt(globals, ktime, type);
            }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_outzone_line(globals: zicc_globals, state: list_i64, startbuf: list_list_i8, zone_first: i64, i: i64, "
    "zonecount: i64) -> i64 !",
    r"""
    // the transitions and types of the zone's line i
    let zone = zone_first + i;
    state[7] = 0;
    let usestart = i > 0 && globals.until_times[globals.zones[zone - 1].until] > (-9223372036854775807 - 1);
    let useuntil = i < zonecount - 1;
    let stdoff = globals.zones[zone].stdoff;
    state[8] = stdoff;
    if (useuntil && globals.until_times[globals.zones[zone].until] <= (-9223372036854775807 - 1)) { return 0; }
    zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum, 0, -1);
    startbuf[0] = newlist(i8);
    state[9] = usestart ? 1 : 0;
    if (globals.z_nrules[zone] == 0) {
        state[7] = globals.z_save[zone];
        startbuf[0] = zicc_doabbr(globals, globals.zones[zone].format, globals.zones[zone].format_specifier, stdoff, 0,
            newlist(i8), globals.z_isdst[zone], state[7], false);
        let type = zicc_addtype(globals, stdoff + state[7], startbuf[0], globals.z_isdst[zone] ? 1 : 0, state[1] == 1,
            state[2] == 1);
        if (state[9] == 1) {
            zicc_addtt(globals, state[0], type);
            state[9] = 0;
        } else {
            state[3] = type;
        }
    } else {
        zicc_outzone_years(globals, state, startbuf, zone, useuntil);
    }
    if (state[9] == 1) {
        let isdst = state[8] != stdoff;
        if (len(startbuf[0]) == 0) {
            startbuf[0] = zicc_doabbr(globals, globals.zones[zone].format, globals.zones[zone].format_specifier,
                stdoff, 1, newlist(i8), isdst, state[7], false);
        }
        zicc_eats(globals, globals.zones[zone].filenum, globals.zones[zone].linenum, 0, -1);
        if (len(startbuf[0]) == 0) { fail zicc_cant_determine_abbreviation(zicc_where_of(globals)); }
        let type = zicc_addtype(globals, state[8], startbuf[0], isdst ? 1 : 0, state[1] == 1, state[2] == 1);
        if (state[3] < 0 && !isdst) { state[3] = type; }
        zicc_addtt(globals, state[0], type);
    }
    if (useuntil) {
        // the next line's start time
        let until = globals.zones[zone].until;
        state[1] = globals.until_rules[until].todisstd ? 1 : 0;
        state[2] = globals.until_rules[until].todisut ? 1 : 0;
        state[0] = globals.until_times[until];
        if (state[1] == 0) { state[0] = zicc_oadd(globals, state[0], -state[7]); }
        if (state[2] == 0) { state[0] = zicc_oadd(globals, state[0], -stdoff); }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_outzone(globals: zicc_globals, zone_first: i64, zonecount: i64) -> list_i8 !",
    r"""
    // the TZif data of the zone of the lines zone_first..zone_first+zonecount
    globals.scalars[0] = 0; globals.scalars[1] = 0; globals.scalars[2] = 0;
    let state = newlist(i64);
    for init (let i = 0; i < 11; i = i + 1) { push(state, 0); }
    state[3] = -1;
    state[4] = 1970;
    state[5] = 1970;
    for minmax (let i = 0; i < zonecount; i = i + 1) {
        let zone = zone_first + i;
        if (i < zonecount - 1) { zicc_updateminmax(state, globals.until_rules[globals.zones[zone].until].loyear); }
        for rules (let j = 0; j < globals.z_nrules[zone]; j = j + 1) {
            let rule = globals.z_rules_base[zone] + j;
            zicc_updateminmax(state, globals.rules[rule].loyear);
            if (globals.rules[rule].hiwasnum) { zicc_updateminmax(state, globals.rules[rule].hiyear); }
        }
    }
    let result = newlist(list_i8);
    push(result, newlist(i8));
    let compat = zicc_stringzone(globals, result, zone_first, zonecount);
    let version = compat < 2013 ? '2' : '3';
    let do_extend = compat < 0;
    if (do_extend) {
        if (state[4] >= (-9223372036854775807 - 1) + 402) {
            state[4] = state[4] - 402;
        } else {
            state[4] = (-9223372036854775807 - 1);
        }
        if (state[5] <= 9223372036854775807 - 402) {
            state[5] = state[5] + 402;
        } else {
            state[5] = 9223372036854775807;
        }
    }
    // redundant_time is the minimum (no -R)
    let rmax = (-9223372036854775807 - 1) / (86400 * 365) + 1970 + 1;
    if (state[5] < rmax) { state[5] = rmax; }
    state[6] = state[5];
    // bloat: 1900 through 2038 at least
    if (state[4] > 1900) { state[4] = 1900; }
    if (state[5] < 2038) { state[5] = 2038; }
    let startbuf = newlist(list_i8);
    push(startbuf, newlist(i8));
    for lines (let i = 0; i < zonecount; i = i + 1) {
        zicc_outzone_line(globals, state, startbuf, zone_first, i, zonecount);
    }
    if (state[3] < 0) { state[3] = 0; }
    if (do_extend) {
        // a redundant transition at the end of the 400 years when none is near it
        let timecnt = globals.scalars[0];
        let hasat = len(globals.at_at) > 0;
        let last = 0;
        for latest (let i = 1; i < timecnt; i = i + 1) { if (globals.at_at[i] > globals.at_at[last]) { last = i; } }
        if (!hasat || globals.at_at[last] < zicc_rpytime(globals, 0, 0, 1, 0, 0, state[5] - 1)) {
            zicc_addtt(globals, zicc_rpytime(globals, 0, 0, 1, 0, 0, state[5] + 1),
                hasat ? globals.at_type[last] : state[3]);
            globals.at_dontmerge[globals.scalars[0] - 1] = true;
        }
    }
    return zicc_writezone(globals, globals.zones[zone_first].name, result[0], version, state[3]);
    """,
)

zicc_function(
    "zicc_updateminmax(state: list_i64, x: i64) -> i64",
    r"""
    if (state[4] > x) { state[4] = x; }
    if (state[5] < x) { state[5] = x; }
    return 0;
    """,
)

# --- writezone (-b fat) ---

zicc_function(
    "zicc_put(output: list_i8, value: i64, count: i64) -> i64",
    r"""
    // appends the low `count` bytes of `value`, big-endian; the value is 0 (a statement)
    for bytes (let byte_index = count - 1; byte_index >= 0; byte_index = byte_index - 1) {
        push(output, wrap((value >> (8 * byte_index)) & 255, i8));
    }
    return 0;
    """,
)

zicc_function(
    "zicc_writezone(globals: zicc_globals, name: list_i8, string: list_i8, version: i64, "
    "defaulttype: i64) -> list_i8 !",
    r"""
    // the TZif data of the transitions and types made (both passes: the 32-bit data and the 64-bit data)
    let timecnt = globals.scalars[0];
    if (timecnt > 1) {
        let order = zicc_merge_sort(globals, 2, timecnt);
        let sorted_at = newlist(i64);
        let sorted_type = newlist(i64);
        let sorted_dontmerge = newlist(bool);
        for permute (let i = 0; i < timecnt; i = i + 1) {
            push(sorted_at, globals.at_at[order[i]]);
            push(sorted_type, globals.at_type[order[i]]);
            push(sorted_dontmerge, globals.at_dontmerge[order[i]]);
        }
        for copy_back (let i = 0; i < timecnt; i = i + 1) {
            globals.at_at[i] = sorted_at[i];
            globals.at_type[i] = sorted_type[i];
            globals.at_dontmerge[i] = sorted_dontmerge[i];
        }
    }
    // optimize: skip transitions whose local time isn't later, merge those to the same timekeeping
    let toi = 0;
    for optimize (let fromi = 0; fromi < timecnt; fromi = fromi + 1) {
        if (toi != 0) {
            let type2 = toi == 1 ? 0 : globals.at_type[toi - 2];
            if (globals.at_at[fromi] + globals.utoffs[globals.at_type[toi - 1]]
                <= globals.at_at[toi - 1] + globals.utoffs[type2]) {
                if (globals.at_type[fromi] == type2) {
                    toi = toi - 1;
                } else {
                    globals.at_type[toi - 1] = globals.at_type[fromi];
                }
                continue optimize;
            }
        }
        let previous_type = globals.at_type[toi == 0 ? 0 : toi - 1];
        let type = globals.at_type[fromi];
        if (toi == 0 || globals.at_dontmerge[fromi] || globals.utoffs[previous_type] != globals.utoffs[type]
            || globals.isdsts[previous_type] != globals.isdsts[type]
            || globals.desigidx[previous_type] != globals.desigidx[type]) {
            globals.at_at[toi] = globals.at_at[fromi];
            globals.at_dontmerge[toi] = globals.at_dontmerge[fromi];
            globals.at_type[toi] = globals.at_type[fromi];
            toi = toi + 1;
        }
    }
    timecnt = toi;
    globals.scalars[0] = timecnt;
    let ats = newlist(i64);
    let types = newlist(i64);
    for transfer (let i = 0; i < timecnt; i = i + 1) { push(ats, globals.at_at[i]); push(types, globals.at_type[i]); }
    // limitrange to 32 bits (the 64-bit range is everything: no -r)
    let range32_defaulttype = defaulttype;
    let range32_base = 0;
    let range32_count = timecnt;
    while low (range32_count > 0 && ats[range32_base] < -2147483648) {
        range32_defaulttype = types[range32_base];
        range32_count = range32_count - 1;
        range32_base = range32_base + 1;
    }
    while high (range32_count > 0 && 2147483647 + 1 < ats[range32_base + range32_count - 1]) {
        range32_count = range32_count - 1;
    }
    zicc_file_system_open(globals, name);
    let data = newlist(i8);
    zicc_write_pass(globals, data, ats, types, 1, range32_base, range32_count, range32_defaulttype, defaulttype,
        version);
    zicc_write_pass(globals, data, ats, types, 2, 0, timecnt, defaulttype, defaulttype, version);
    push(data, wrap('\n', i8));
    zicc_append(data, string);
    push(data, wrap('\n', i8));
    return data;
    """,
)

zicc_function(
    "zicc_write_pass(globals: zicc_globals, data: list_i8, ats: list_i64, types: list_i64, pass: i64, thistimei: i64, "
    "thistimecnt: i64, rangedefault: i64, r64default: i64, version: i64) -> i64 !",
    r"""
    // appends the header and data block of the pass (1: 32-bit, 2: 64-bit); no -r: locut and hicut are false
    if (pass == 1 && (thistimecnt >> 31 >> 1) != 0) { fail zicc_too_many_transitions(zicc_where_of(globals)); }
    let thisdefaulttype = rangedefault;
    let thistimelim = thistimei + thistimecnt;
    let omittype = newlist(bool);
    let typemap = newlist(i64);
    for init (let i = 0; i < 256; i = i + 1) { push(omittype, true); push(typemap, -1); }
    let pretranstype = -1;
    if (pass == 1 && thistimei != 0 && !(thistimecnt != 0 && ats[thistimei] == (-9223372036854775807 - 1))) {
        pretranstype = thisdefaulttype;
        omittype[pretranstype] = false;
    }
    // the 32-bit data's default type is the indefinite past's
    if (pass == 1) { thisdefaulttype = r64default; }
    omittype[thisdefaulttype] = false;
    for used (let i = thistimei; i < thistimelim; i = i + 1) { omittype[types[i]] = false; }
    let old0 = 0;
    while first (omittype[old0]) { old0 = old0 + 1; }
    // for pre-2011 systems: a copy of the most recently used type when the last written one differs
    let hidst = -1;
    let histd = -1;
    let mrudst = -1;
    let mrustd = -1;
    if (0 <= pretranstype) {
        if (globals.isdsts[pretranstype] != 0) { mrudst = pretranstype; } else { mrustd = pretranstype; }
    }
    for mru (let i = thistimei; i < thistimelim; i = i + 1) {
        if (globals.isdsts[types[i]] != 0) { mrudst = types[i]; } else { mrustd = types[i]; }
    }
    for high (let i = old0; i < globals.scalars[1]; i = i + 1) {
        let h = i == old0 ? thisdefaulttype : i == thisdefaulttype ? old0 : i;
        if (!omittype[h]) {
            if (globals.isdsts[h] != 0) { hidst = i; } else { histd = i; }
        }
    }
    if (hidst >= 0 && mrudst >= 0 && hidst != mrudst && globals.utoffs[hidst] != globals.utoffs[mrudst]) {
        globals.isdsts[mrudst] = -1;
        let type = zicc_addtype(globals, globals.utoffs[mrudst],
            zicc_chars_string(globals.chars, globals.desigidx[mrudst]), 1, globals.ttisstds[mrudst],
            globals.ttisuts[mrudst]);
        globals.isdsts[mrudst] = 1;
        omittype[type] = false;
    }
    if (histd >= 0 && mrustd >= 0 && histd != mrustd && globals.utoffs[histd] != globals.utoffs[mrustd]) {
        globals.isdsts[mrustd] = -1;
        let type = zicc_addtype(globals, globals.utoffs[mrustd],
            zicc_chars_string(globals.chars, globals.desigidx[mrustd]), 0, globals.ttisstds[mrustd],
            globals.ttisuts[mrustd]);
        globals.isdsts[mrustd] = 0;
        omittype[type] = false;
    }
    let typecnt = globals.scalars[1];
    let thistypecnt = 0;
    for map (let i = old0; i < typecnt; i = i + 1) {
        if (!omittype[i]) {
            typemap[i == old0 ? thisdefaulttype : i == thisdefaulttype ? old0 : i] = thistypecnt;
            thistypecnt = thistypecnt + 1;
        }
    }
    let thischars = newlist(i64);
    let indmap = newlist(i64);
    for zero (let i = 0; i < 256; i = i + 1) { push(thischars, 0); push(indmap, -1); }
    let thischarcnt_counter = newlist(i64);
    push(thischarcnt_counter, 0);
    let stdcnt = 0;
    let utcnt = 0;
    for characters (let i = old0; i < typecnt; i = i + 1) {
        if (!omittype[i]) {
            if (globals.ttisstds[i]) { stdcnt = thistypecnt; }
            if (globals.ttisuts[i]) { utcnt = thistypecnt; }
            zicc_addabbr(globals, thischars, thischarcnt_counter, 0,
                zicc_chars_string(globals.chars, globals.desigidx[i]));
        }
    }
    for indexes (let i = old0; i < typecnt; i = i + 1) {
        if (!omittype[i] && indmap[globals.desigidx[i]] < 0) {
            indmap[globals.desigidx[i]] = zicc_addabbr(globals, thischars, thischarcnt_counter, 0,
                zicc_chars_string(globals.chars, globals.desigidx[i]));
        }
    }
    let thischarcnt = thischarcnt_counter[0];
    zicc_append(data, "TZif");
    push(data, wrap(version, i8));
    for reserved (let i = 0; i < 15; i = i + 1) { push(data, 0i8); }
    zicc_put(data, utcnt, 4);
    zicc_put(data, stdcnt, 4);
    zicc_put(data, 0, 4);
    zicc_put(data, (0 <= pretranstype ? 1 : 0) + thistimecnt, 4);
    zicc_put(data, thistypecnt, 4);
    zicc_put(data, thischarcnt, 4);
    let width = pass == 1 ? 4 : 8;
    if (0 <= pretranstype) { zicc_put(data, pass == 1 ? -2147483648 : (-9223372036854775807 - 1), width); }
    for times (let i = thistimei; i < thistimelim; i = i + 1) { zicc_put(data, ats[i], width); }
    if (0 <= pretranstype) { push(data, wrap(typemap[pretranstype], i8)); }
    for ttypes (let i = thistimei; i < thistimelim; i = i + 1) { push(data, wrap(typemap[types[i]], i8)); }
    for ttinfo (let i = old0; i < typecnt; i = i + 1) {
        let h = i == old0 ? thisdefaulttype : i == thisdefaulttype ? old0 : i;
        if (!omittype[h]) {
            zicc_put(data, globals.utoffs[h], 4);
            push(data, wrap(globals.isdsts[h], i8));
            push(data, wrap(indmap[globals.desigidx[h]], i8));
        }
    }
    for abbreviations (let i = 0; i < thischarcnt; i = i + 1) { push(data, wrap(thischars[i], i8)); }
    if (stdcnt != 0) {
        for stds (let i = old0; i < typecnt; i = i + 1) {
            if (!omittype[i]) { push(data, globals.ttisstds[i] ? 1i8 : 0i8); }
        }
    }
    if (utcnt != 0) {
        for uts (let i = old0; i < typecnt; i = i + 1) {
            if (!omittype[i]) { push(data, globals.ttisuts[i] ? 1i8 : 0i8); }
        }
    }
    return 0;
    """,
)

# --- the output directory (open_outfile, rename_dest, mkdirs, dolink) ---

zicc_function(
    "zicc_file_system_file(globals: zicc_globals, name: list_i8) -> i64",
    r"""
    // the live file `name`, -1 when there is none
    for scan (let i = 0; i < len(globals.file_name); i = i + 1) {
        if (globals.file_live[i] && zicc_strcmp(globals.file_name[i], name) == 0) { return i; }
    }
    return -1;
    """,
)

zicc_function(
    "zicc_file_system_is_directory(globals: zicc_globals, name: list_i8) -> bool",
    r"""
    for scan (let i = 0; i < len(globals.directory_name); i = i + 1) {
        if (zicc_strcmp(globals.directory_name[i], name) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_file_system_resolve(globals: zicc_globals, name: list_i8) -> i64",
    r"""
    // the lookup of `name`'s parent directories: 0 all exist, 1 one is missing (ENOENT), 2 one is a file (ENOTDIR)
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_byte(name, i) == '/') {
            let prefix = zicc_substring(name, 0, i);
            if (zicc_file_system_file(globals, prefix) >= 0) { return 2; }
            if (!zicc_file_system_is_directory(globals, prefix)) { return 1; }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_file_system_mkdirs(globals: zicc_globals, name: list_i8) -> i64 !",
    r"""
    // mkdirs of name's ancestors: an existing one is no trouble, one under a file is
    let under_file = false;
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_byte(name, i) == '/') {
            let prefix = zicc_substring(name, 0, i);
            if (under_file) { fail zicc_cant_create_directory(zicc_where_of(globals)); }
            if (zicc_file_system_file(globals, prefix) >= 0) { under_file = true; }
            else if (!zicc_file_system_is_directory(globals, prefix)) { push(globals.directory_name, prefix); }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_file_system_open(globals: zicc_globals, name: list_i8) -> i64 !",
    r"""
    // open_outfile's checks (a parent that is a file); makes the missing parents
    let lookup = zicc_file_system_resolve(globals, name);
    if (lookup == 2) { fail zicc_cant_create; }
    if (lookup == 1) { zicc_file_system_mkdirs(globals, name); }
    return 0;
    """,
)

zicc_function(
    "zicc_file_system_place(globals: zicc_globals, name: list_i8, content: i64, islink: bool, "
    "target: list_i8) -> i64 !",
    r"""
    // the file `name` (its parents exist) with the content: created, or replacing a file (rename_dest); a
    // directory there fails the rename
    if (zicc_file_system_is_directory(globals, name)) { fail zicc_rename; }
    let file = zicc_file_system_file(globals, name);
    if (file >= 0) { globals.file_live[file] = false; }
    push(globals.file_name, name);
    push(globals.file_content, content);
    push(globals.file_is_link, islink);
    push(globals.file_target, target);
    push(globals.file_live, true);
    return 0;
    """,
)

zicc_function(
    "zicc_dolink(globals: zicc_globals, target: list_i8, linkname: list_i8) -> i64 !",
    r"""
    // linkat(target, linkname): the target's lookup first, then the link name's
    let linkdirs_made = false;
    loop tries {
        let target_lookup = zicc_file_system_resolve(globals, target);
        if (target_lookup == 2) { fail zicc_cant_link; }
        let target_file = target_lookup == 0 ? zicc_file_system_file(globals, target) : -1;
        let target_is_directory = target_lookup == 0 && zicc_file_system_is_directory(globals, target);
        let linkname_lookup = zicc_file_system_resolve(globals, linkname);
        if ((target_file < 0 && !target_is_directory) || linkname_lookup == 1) {
            // ENOENT: the link name's parents are made once, then it fails
            if (linkdirs_made) { fail zicc_cant_link; }
            zicc_file_system_mkdirs(globals, linkname);
            linkdirs_made = true;
        } else {
            if (linkname_lookup == 2) { fail zicc_cant_link; }
            // an existing link name: a temporary link renamed over it
            if (zicc_file_system_is_directory(globals, linkname)) { fail zicc_rename; }
            // a directory can't be hard linked: zic makes a symbolic link
            if (target_is_directory) { fail zicc_link_symbolic; }
            zicc_file_system_place(globals, linkname, globals.file_content[target_file], true, target);
            return 0;
        }
    }
    """,
)

# --- links and the whole run ---

zicc_function(
    "zicc_find_link(globals: zicc_globals, sorted_links: list_i64, from: i64, to: i64, name: list_i8) -> bool",
    r"""
    // a link named `name` among sorted_links[from..to] (zic's bsearch over that sorted range)
    for scan (let i = from; i < to; i = i + 1) {
        if (zicc_strcmp(globals.links[sorted_links[i]].linkname, name) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_make_links(globals: zicc_globals) -> i64 !",
    r"""
    let count = len(globals.links);
    let order = zicc_merge_sort(globals, 1, count);
    // each link superseded by a later one of the same name is ignored
    let sorted_links = newlist(i64);
    for dedup (let i = 0; i < count; i = i + 1) {
        if (i + 1 < count && zicc_strcmp(globals.links[order[i]].linkname, globals.links[order[i + 1]].linkname) == 0) {
            continue dedup;
        }
        push(sorted_links, order[i]);
    }
    let nlinks = len(sorted_links);
    let pass_size = nlinks;
    let j = nlinks;
    let nalinks = nlinks;
    for make (let i = 0; i < nalinks; i = i + 1) {
        let link = sorted_links[i];
        zicc_eats(globals, globals.links[link].filenum, globals.links[link].linenum, 0, -1);
        if (i == j) {
            if (nalinks - i == pass_size) { fail zicc_link_cycle(zicc_where_of(globals)); }
            j = nalinks;
            pass_size = nalinks - i;
        }
        if (zicc_strcmp(globals.links[link].target, globals.links[link].linkname) == 0) {
            fail zicc_link_self(zicc_where_of(globals));
        }
        // made unless its target is a link not made yet (then it is copied to the end)
        let target = globals.links[link].target;
        if (zicc_find_link(globals, sorted_links, i + 1, j, target)
            || zicc_find_link(globals, sorted_links, j, nalinks, target)) {
            push(sorted_links, link);
            nalinks = nalinks + 1;
        } else {
            zicc_dolink(globals, globals.links[link].target, globals.links[link].linkname);
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_run(globals: zicc_globals, files: list_text) -> list_zicc_output !",
    r"""
    for init_types (let i = 0; i < 256; i = i + 1) {
        push(globals.utoffs, 0); push(globals.isdsts, 0); push(globals.desigidx, 0);
        push(globals.ttisstds, false); push(globals.ttisuts, false); push(globals.chars, 0);
    }
    for init_scalars (let i = 0; i < 6; i = i + 1) { push(globals.scalars, 0); }
    for init_location (let i = 0; i < 4; i = i + 1) { push(globals.location, 0); }
    for read (let file_index = 0; file_index < len(files); file_index = file_index + 1) {
        zicc_infile(globals, files[file_index], file_index + 1);
    }
    zicc_associate(globals);
    let nzones = len(globals.zones);
    let j = 0;
    for zones (let i = 0; i < nzones; i = j) {
        j = i + 1;
        while continuation (j < nzones && !globals.zones[j].hasname) { j = j + 1; }
        let content = zicc_outzone(globals, i, j - i);
        push(globals.contents, content);
        zicc_file_system_place(globals, globals.zones[i].name, len(globals.contents) - 1, false, newlist(i8));
    }
    zicc_make_links(globals);
    // the live files by name (dead ones are skipped)
    let sorted = zicc_merge_sort(globals, 3, len(globals.file_name));
    let outputs = newlist(zicc_output);
    for emit (let i = 0; i < len(sorted); i = i + 1) {
        let file = sorted[i];
        if (!globals.file_live[file]) { continue emit; }
        push(outputs, zicc_output{
            name: zicc_list_text(globals.file_name[file]),
            tzif: zicc_list_bytes(globals.contents[globals.file_content[file]]),
            link: globals.file_is_link[file]
                ? some(option_text, zicc_list_text(globals.file_target[file]))
                : none(option_text),
        });
    }
    return outputs;
    """,
)

zicc_function(
    "zic_compile(files: list_text) -> list_zicc_output !",
    r"""
    // `zic -b fat` of the source files: the output files (TZif data, a link's target) sorted by name
    return zicc_run(zicc_globals{
        location: newlist(i64), scalars: newlist(i64), rules: newlist(zicc_rule), r_todo: newlist(bool),
        r_temp: newlist(i64), zones: newlist(zicc_zone), until_rules: newlist(zicc_rule), until_times: newlist(i64),
        z_rules_base: newlist(i64),
        z_nrules: newlist(i64), z_save: newlist(i64), z_isdst: newlist(bool), links: newlist(zicc_link),
        at_at: newlist(i64), at_type: newlist(i64), at_dontmerge: newlist(bool), utoffs: newlist(i64),
        isdsts: newlist(i64), desigidx: newlist(i64), ttisstds: newlist(bool), ttisuts: newlist(bool),
        chars: newlist(i64), file_name: newlist(list_i8), file_content: newlist(i64), file_is_link: newlist(bool),
        file_target: newlist(list_i8), file_live: newlist(bool), contents: newlist(list_i8),
        directory_name: newlist(list_i8),
    }, files);
    """,
)

# --- tests: the oracle is IANA's zic (ORACLE_DIR/tz/zic, tzcode 2026e) run per case ---

# zic's error messages (the first line of its standard error that isn't a warning) and their variants
ORACLE_ERRORS = [
    (r"unterminated line", "unterminated_line"),
    (r"NUL input byte", "nul_input_byte"),
    (r"line too long", "line_too_long"),
    (r"Odd number of quotation marks", "odd_quotes"),
    (r"Too many input fields", "too_many_fields"),
    (r"input line of unknown type", "unknown_line_type"),
    (r"expected continuation line not found", "expected_continuation"),
    (r".*: invalid UT offset", "invalid_ut_offset"),
    (r".*: invalid saved time", "invalid_saved_time"),
    (r".*: invalid time of day", "invalid_time_of_day"),
    (r"wrong number of fields on Rule line", "rule_fields"),
    (r'Invalid rule name ".*"', "invalid_rule_name"),
    (r"wrong number of fields on Zone line", "zone_fields"),
    (r"duplicate zone name .*", "duplicate_zone"),
    (r"wrong number of fields on Zone continuation line", "zone_continuation_fields"),
    (r"invalid abbreviation format", "invalid_abbreviation_format"),
    (r"Zone continuation line end time is not after end time of previous line", "until_not_after"),
    (r"wrong number of fields on Link line", "link_fields"),
    (r"blank TARGET field on Link line", "blank_link_target"),
    (r"invalid month name", "invalid_month"),
    (r"invalid starting year", "invalid_starting_year"),
    (r"invalid ending year", "invalid_ending_year"),
    (r"starting year greater than ending year", "starting_after_ending"),
    (r'year type ".*" is unsupported; use "-" instead', "year_type"),
    (r"invalid day of month", "invalid_day_of_month"),
    (r"invalid weekday name", "invalid_weekday"),
    (r"empty file name", "empty_file_name"),
    (r"file name '.*' begins with '/'", "file_name_leading_slash"),
    (r"file name '.*' contains '//'", "file_name_double_slash"),
    (r"file name '.*' ends with '/'", "file_name_trailing_slash"),
    (r"file name '.*' contains '\.\.?' component", "file_name_dot_component"),
    (r"%s in ruleless zone", "percent_s_ruleless"),
    (r"time overflow", "time_overflow"),
    (r"use of 2/29 in non leap-year", "feb29_non_leap"),
    (r"two rules for same instant", "two_rules_same_instant"),
    (r"can't determine time zone abbreviation to use just after until time", "cant_determine_abbreviation"),
    (r"UT offset out of range", "ut_offset_range"),
    (r"too many local time types", "too_many_types"),
    (r"too many, or too long, time zone abbreviations", "too_many_chars"),
    (r"%z UT offset magnitude exceeds 99:59:59", "percent_z_magnitude"),
    (r"too many transition times", "too_many_transitions"),
    (r'"Link .*" is part of a link cycle', "link_cycle"),
    (r"link .* targets itself", "link_self"),
    (r".*: Can't create directory .*", "cant_create_directory"),
]
ORACLE_FATAL = [
    (r"Can't create .*", "cant_create"),
    (r"rename to .*", "rename"),
    (r"Can't link .*", "cant_link"),
]
_LOCATION = re.compile(r'"f(\d+)", line (\d+): (.*?)(?: \(rule from "f(\d+)", line (\d+)\))?')


def oracle_error(line):
    """The expected `[variant, payload]` of zic's error line."""
    match = _LOCATION.fullmatch(line)
    if match:
        (variant,) = [variant_name for pattern, variant_name in ORACLE_ERRORS if re.fullmatch(pattern, match.group(3))]
        rule_file = -1 if match.group(4) is None else int(match.group(4))
        rule_line = -1 if match.group(5) is None else int(match.group(5))
        return [
            "zicc_" + variant,
            {"file": int(match.group(1)), "line": int(match.group(2)), "rule_file": rule_file, "rule_line": rule_line},
        ]
    message = line.split(": ", 1)[1]
    (variant,) = [variant_name for pattern, variant_name in ORACLE_FATAL if re.fullmatch(pattern, message)]
    return ["zicc_" + variant, None]


def _fields(line):
    """zic's getfields of a line (quotes group and are removed, `#` starts a comment, `-` is the empty field)."""
    out = []
    position = 0
    while True:
        while position < len(line) and line[position] in " \f\n\r\t\v":
            position += 1
        if position == len(line) or line[position] == "#":
            return out
        field = ""
        while True:
            if line[position] == '"':
                end = line.index('"', position + 1)
                field += line[position + 1 : end]
                position = end + 1
            else:
                field += line[position]
                position += 1
            if position == len(line) or line[position] == "#" or line[position] in " \f\n\r\t\v":
                break
        out.append("" if field == "-" else field)


def _links(files):
    """{link name: target} of the files' Link lines (the last of a name wins, as zic's make_links)."""
    out = {}
    for text in files:
        for line in text.split("\n"):
            fields = _fields(line)
            if len(fields) == 3 and fields[0] and "link".startswith(fields[0].lower()):
                out[fields[2]] = fields[1]
    return out


def _run_zic(zic, temporary_directory, files):
    """zic's output for the source texts `files` (written to `temporary_directory` as f0, f1, ..): `{"err": [variant,
    payload]}` or `{"ok": [[name, link target or None, TZif hex], ..]}` sorted by name."""
    names = []
    for i, text in enumerate(files):
        (pathlib.Path(temporary_directory) / f"f{i}").write_bytes(text.encode())
        names.append(f"f{i}")
    done = subprocess.run([str(zic), "-b", "fat", "-d", "out", *names], cwd=temporary_directory, capture_output=True)
    if done.returncode != 0:
        lines = [
            message_line
            for message_line in done.stderr.decode().splitlines()
            if not message_line.startswith("warning: ")
        ]
        return {"err": oracle_error(lines[0])}
    out = pathlib.Path(temporary_directory) / "out"
    # a Link to a directory: zic makes a symbolic link, which zic_compile refuses (zicc_link_symbolic)
    if any(path.is_symlink() for path in out.rglob("*")):
        return {"err": ["zicc_link_symbolic", None]}
    links = _links(files)
    found = []
    for path in out.rglob("*"):
        if path.is_file():
            name = str(path.relative_to(out))
            link = links.get(name)
            if link is not None:
                assert os.stat(path).st_ino == os.stat(out / link).st_ino, (name, link)
            found.append((name.encode(), name, link, path.read_bytes().hex()))
    return {"ok": [[name, link, tzif_hex] for _, name, link, tzif_hex in sorted(found)]}


def oracle_python(cases, directory):
    zic = pathlib.Path(directory).resolve() / "tz" / "zic"
    values, fixtures = [], {}
    for case_ in cases:
        (files,) = case_.arguments
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temporary_directory:
            got = _run_zic(zic, temporary_directory, files)
        if "ok" in got:
            got = {
                "ok": [
                    {
                        "name": name,
                        "tzif": _fixture(tzif_hex, fixtures),
                        "link": {"none": None} if link is None else {"some": link},
                    }
                    for name, link, tzif_hex in got["ok"]
                ]
            }
        values.append(got)
    # the whole database (zic_db.py), from the oracle's tz checkout (eggert/tz at zic_db.TZ_COMMIT)
    sources = [(pathlib.Path(directory) / "tz" / file_name).read_text() for file_name in zic_db.TZ_FILES]
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as temporary_directory:
        database = _run_zic(zic, temporary_directory, sources)
    return values, {
        zic_db.EXPECTED: json.dumps(database["ok"], indent=0) + "\n",
        FIXTURES_FILE: json.dumps(sorted(fixtures.values()), indent=0) + "\n",
    }


def _fixture(hex_, fixtures):
    """An expected `bytes` value is a fixture's name (checks.py): the TZif bytes the oracle's zic made (hex), recorded
    in FIXTURES_FILE and registered on import (`fixture_of` names one by its content)."""
    fixtures[hex_] = hex_
    return fixture_of(bytes.fromhex(hex_))


def case(*files):
    CASES.append(Case("zic_compile", [list(files)]))


case("Zone Etc/UTC 0 - UTC\nLink Etc/UTC UTC\n")
case(
    "Rule US 1918 1919 - Mar lastSun 2:00 1:00 D\n"
    "Rule US 1918 1919 - Oct lastSun 2:00 0 S\n"
    "Rule US 1967 2006 - Oct lastSun 2:00 0 S\n"
    "Rule US 1967 1973 - Apr lastSun 2:00 1:00 D\n"
    "Rule US 1987 2006 - Apr Sun>=1 2:00 1:00 D\n"
    "Rule US 2007 max - Mar Sun>=8 2:00 1:00 D\n"
    "Rule US 2007 max - Nov Sun>=1 2:00 0 S\n"
    "Zone America/Test -4:56:02 - LMT 1883 Nov 18 17:00u\n"
    "\t-5:00 US E%sT 1920\n"
    "\t-5:00 - EST 1967\n"
    "\t-5:00 US E%sT\n"
)
case("Zone Fixed 5:30 - +0530\nZone Sl -3 - -03/-02 1990\n -3 1:00 -03/-02\n", "Link Fixed a/b/c\nLink a/b/c d\n")
case("Zone X 0 - %z 2000 Mar 5 3:00s\n 1:30 - %z\n")
case("Zone X 0 - X\nRule R 2000 only - Feb 29 0 0 -\n")
case("Zone X 0 - X")
case("Zone X 0 - X\n", "Bogus line\n")
case("Zone X 1:60 - X\n")
case("Rule R 2000 1999 - Jan 1 0 0 -\nZone X 0 R X\n")
case("Zone X 0 - E%sT\n")
case("Zone X 0 - X\nZone X 0 - Y\n")
case("Zone X 0 - X\nLink X X\n")
case("Zone a/b 0 - X\nZone a 0 - Y\n")
case("Rule R 2000 max - Jan 1 0 1 D\nRule R 2000 max - Jan 1 0 0 S\nZone X 0 R X%s\n")
case('Zone X 0 - "X\n')
# AT suffixes w/s/u/g/z
case(
    "Rule R 1990 1995 - Mar lastSun 2:00s 1:00 S\nRule R 1990 1995 - Sep lastSun 1:00u 0 -\n"
    "Rule R 1996 2000 - Mar lastSun 1:00g 1:00 S\nRule R 1996 2000 - Oct lastSun 1:00z 0 -\n"
    "Rule R 2001 max - Mar lastSun 2:00w 1:00 S\nRule R 2001 max - Oct lastSun 3:00 0 -\n"
    "Zone Europe/T 1:00 R CE%sT\n"
)
# negative SAVE (Eire), non-hour SAVE (Lord Howe), double summer time with Sun<=25 and Sat>=1
case(
    "Rule Eire 1971 only - Oct 31 2:00u -1:00 -\nRule Eire 1972 1980 - Mar Sun>=16 2:00u 0 -\n"
    "Rule Eire 1972 1980 - Oct Sun>=23 2:00u -1:00 -\nRule Eire 1981 max - Mar lastSun 1:00u 0 -\n"
    "Rule Eire 1981 max - Oct lastSun 1:00u -1:00 -\n"
    "Zone Europe/D -0:25:21 - LMT 1880 Aug 2\n -0:25:21 - DMT 1916 May 21 2:00s\n 1:00 Eire IST/GMT\n"
)
case(
    "Rule LH 1981 1984 - Oct lastSun 2:00 1:00 -\nRule LH 1982 1985 - Mar Sun>=1 2:00 0 -\n"
    "Rule LH 1985 only - Oct lastSun 2:00 0:30 -\nRule LH 1986 1989 - Mar Sun>=15 2:00 0 -\n"
    "Rule LH 2008 max - Apr Sun>=1 2:00 0 -\nRule LH 2008 max - Oct Sun>=1 2:00 0:30 -\n"
    "Zone Australia/L 10:36:20 - LMT 1895 Feb\n 10:00 - AEST 1981 Mar\n 10:30 LH +1030/+1130 1985 Jul\n"
    " 10:30 LH +1030/+11\n"
)
case(
    "Rule GB 1941 only - May Sun>=2 1:00s 2:00 BDST\nRule GB 1941 only - Aug Sun<=25 1:00s 1:00 BST\n"
    "Rule GB 1942 1943 - Apr Sat>=1 1:00s 2:00 BDST\nRule GB 1942 only - Aug Sun>=8 1:00s 1:00 BST\n"
    "Rule GB 1944 only - Dec 31 24:00 0 GMT\nZone Europe/G 0 GB %s 1945\n 0 - GMT\n"
)
# every UNTIL form
case(
    "Zone U 1 - A 1990\n 2 - B 1991 Jun\n 3 - C 1992 Jul 4\n 4 - D 1993 Aug 5 6:07\n 5 - E 1994 Sep lastSun 1:00u\n"
    " 6 - F 1995 Oct Sun>=8 0:30s\n 7 - G 1996 Nov Mon<=20 25:00\n 8 - H\n"
)
# a fixed SAVE in the RULES column, permanent DST (fixed, and all-year rules: stringzone's fake zone)
case("Zone S 1 1:00 X/Y 2000\n 1 0:30 Z 2010\n 1 - W\n")
case("Zone P 1 1:00 PDT\n")
case("Rule P 2000 max - Jan 1 0 1:00 D\nRule P 2000 max - Dec 31 24:00 0 S\nZone P 1 P X%sT\n")
# minimum/maximum/only and their abbreviations
case(
    "Rule R min 1900 - Apr 1 0 1 D\nRule R mi 1900 - Oct 1 0 0 S\nRule R 1950 o - May 1 0 1 D\n"
    "Rule R 1950 on - Sep 1 0 0 S\nRule R 2050 ma - Jun 1 0 1 D\nRule R 2050 maximum - Aug 1 0 0 S\n"
    "Zone M 1 R M%sT\n"
)
# no POSIX TZ string (rules only in the future), far past and future
case("Rule F 2040 2045 - Mar 1 0 1 D\nRule F 2040 2045 - Oct 1 0 0 S\nZone F 2 F F%sT\n")
case("Zone F -12 - A -1000000 Jan\n 0 - B 1000000\n 3 - C\n")
case("Zone F 0 - A 1800\n 1 - B 3000 Jan 1 0:00u\n 2 - C\n")
# %z offsets, fractional seconds (rounding half to even)
case("Zone Z -3:30 - %z 1950\n 5:45 - %z 1960\n -0:00:30 - %z 1970\n 10:30:15 - %z 1980\n -1 - %z\n")
case("Zone G 0:00:00.5 - A 1900\n 0:00:01.5 - B 1910\n 0:00:00.51 - C 1920\n 0:00:02.500001 - D 1930\n 1:2:3.49 - E\n")
# quotes, comments, case-insensitive keyword prefixes
case("Zone Q 0 - A 2000\n 1 - B\n")
case("Zone Q 0 - A 2000 # comment\n 1 - B\n")
case("Zone Q 0 - A\n# whole line\n\n")
case("ZONE Q 0 - A\n")
case("zo Q 0 - A\n")
case('Zone Q 0 - "A b"\n')
case('Zone Q 0 - "A"\n')
case('Zone Q 0 "-" A\n')
case('Zone Q 0 - "A""B"\n')
case('Zone "Q" 0 - "A"\n')
case('Zone "Q" 0 - A\n')
case('Zone Q "1:00" - A\n')
case('Zone "Q" "1:00" - A\n')
case('Zone Q 0 - A\nli Q a"b"\n')
case('ZONE "Q" 0 - "A b" 2000 # comment\n\t "1:00" - B\nzo Q2 0 - C\n# whole line\n\nli Q a"b"\n')
# links: to a link (deferred), replacing a zone, a name linked twice, into an existing directory
case("Zone a 0 - A\nZone b 1 - B\nLink c d\nLink a c\nLink a b\nLink b e\nLink a e\nZone x/y 0 - X\nLink a x/z\n")
# rules of one name in two files (stable order), a rule at a zone line's start, many transitions
case("Rule R 2000 max - Mar lastSun 2:00 1:00 D\n", "Rule R 2000 max - Oct lastSun 2:00 0 S\nZone T 1 R T%s\n")
case("Rule R 1990 only - Jan 1 0 1:00 D\nZone T 0 - A 1990\n 0 R B%s\n")
case("Rule M 1800 max - Mar 1 0 1 D\nRule M 1800 max - Oct 1 0 0 S\nZone M 0 M M%s 2100\n 0 - S\n")

# EU rules: UNTIL in wall/standard/UT time during DST, zones sharing rules, a link to one
EU_RULES = (
    "Rule EU 1977 1980 - Apr Sun>=1 1:00u 1:00 S\nRule EU 1977 only - Sep lastSun 1:00u 0 -\n"
    "Rule EU 1978 only - Oct 1 1:00u 0 -\nRule EU 1979 1995 - Sep lastSun 1:00u 0 -\n"
    "Rule EU 1981 max - Mar lastSun 1:00u 1:00 S\nRule EU 1996 max - Oct lastSun 1:00u 0 -\n"
)
case(EU_RULES + "Zone X 1 EU CE%sT 2000 Jul 1\n 2 - X 2001 Jul 1 2:00s\n 1 EU CE%sT 2002 Jul 1 2:00u\n 1 EU CE%sT\n")
case(EU_RULES + "Zone A 1 EU CE%sT\nZone B 2 EU EE%sT\nZone C 0 EU WE%sT\nLink A D\n")
# weekday rules crossing a month end, times past 24:00 and negative (POSIX TZ string extensions)
case("Rule R 2000 max - Mar Sun>=30 2:00 1 D\nRule R 2000 max - Oct Mon<=1 2:00 0 S\nZone X 1 R X%s\n")
case("Rule R 2000 max - Apr 1 25:00 1 D\nRule R 2000 max - Oct 1 -1:00 0 S\nZone X 1 R X%s\n")
# TZ string abbreviations needing <> quotes, -00, negative DST (Morocco), negative and fractional offsets
case("Rule R 2000 max - Apr 1 0 1 D\nRule R 2000 max - Oct 1 0 0 S\nZone X 5:30 R <+0530>%s\n")
case("Rule R 2000 max - Apr 1 0 1 +06\nRule R 2000 max - Oct 1 0 0 +05\nZone X 5 R %s\n")
case("Zone Factory 0 - -00\n")
case("Rule M 2010 max - Mar lastSun 2:00 0 -\nRule M 2010 max - Oct lastSun 3:00 -1:00 -\nZone X 1 M +01/+00\n")
case("Rule R 2000 max - Apr 1 0 1 D\nRule R 2000 max - Oct 1 0 0 S\nZone X -25 R X%s\n")
case("Zone X 24:59:59 - A 2000\n -24:59:59 - B\n")
case("Rule R 2000 max - Apr 1 0 -1 D\nRule R 2000 max - Oct 1 0 -2 S\nZone X 3 R X%s\n")
case("Rule R 2020 max - Jan 1 0 0:30 D\nZone X 0 R X%s\n")
# rules at the epoch and at zone line boundaries, a rule set ending before the zone's last line
case("Rule R 1970 only - Jan 1 0 1 D\nZone X 0 - A 1970\n 0 R B%s 1971\n 0 - C\n")
case("Rule R 2000 only - Jan 1 0 1 D\nRule R 2005 only - Jan 1 0 0 S\nZone X 0 R X%s 2003\n 1 R Y%s\n")
# rules starting at 2038 (beyond the 32-bit data), before 1901, transitions at the 32-bit limits
case("Rule R 2038 max - Mar 1 0 1 D\nRule R 2038 max - Oct 1 0 0 S\nZone X 1 R X%s\n")
case("Rule R 1900 1910 - Mar 1 0 1 D\nRule R 1900 1910 - Oct 1 0 0 S\nZone X 1 R X%s\n")
case(
    "Zone X 0 - A 1901 Dec 13 20:45:51u\n 1 - B 1901 Dec 13 20:45:53u\n 2 - C 2038 Jan 19 3:14:07u\n"
    " 3 - D 2038 Jan 19 3:14:09u\n 4 - E\n"
)

# one case per error
case("Zone X 0 - X\x00\n")
case("#" + "a" * 2050 + "\n")
case("Zone X 0 - X 1 2 3 4 5 6 7 8 9\n")
case("Zone X 0 - X 2000\n")
case("Rule R 2000 only - Jan 1 0 x D\nZone X 0 R X\n")
case("Rule R 2000 only - Jan 1 x 1 D\nZone X 0 R X\n")
case("Rule R 2000\n")
case("Rule 1R 2000 only - Jan 1 0 1 D\n")
case("Zone X 0\n")
case("Zone X 0 - X 2000\n 0\n")
case("Zone X 0 - %x\n")
case("Zone X 0 - X 2000\n 0 - Y 1999\n 0 - Z\n")
case("Zone X 0 - X\nLink X\n")
case('Zone X 0 - X\nLink "" Y\n')
case("Rule R 2000 only - Foo 1 0 1 D\n")
case("Rule R x only - Jan 1 0 1 D\n")
case("Rule R 2000 x - Jan 1 0 1 D\n")
case("Rule R 2000 only x Jan 1 0 1 D\n")
case("Rule R 2000 only - Jan 32 0 1 D\n")
case("Rule R 2000 only - Jan Foo>=1 0 1 D\n")
case('Zone "" 0 - X\n')
case("Zone /X 0 - X\n")
case("Zone a//b 0 - X\n")
case("Zone a/ 0 - X\n")
case("Zone a/../b 0 - X\n")
case("Zone X 0 - X 9999999999999999\n 0 - Y\n")
case("Zone X 0 - X 2001 Feb 29\n 0 - Y\n")
case("Rule R 2000 only - Jun 1 0 1 D\nZone X 0 - X 1990\n 0 R X%s\n")
case("Zone X 600000 - X\n")
case(
    "Zone X 0 - A 1800\n"
    + "".join(f" 0:{i // 60:02d}:{i % 60:02d} - A {1800 + i}\n" for i in range(1, 260))
    + " 0 - B\n"
)
case("Zone X 0 - A 1800\n" + "".join(f" 0 - A{i:03d} {1800 + i}\n" for i in range(1, 80)) + " 0 - B\n")
case("Zone X 100 - %z\n")
case("Zone X 0 - X\nLink a b\nLink b a\n")
case("Zone a 0 - X\nLink nonexist a/b/c\n")
case("Zone a 0 - X\nZone a/b 0 - Y\n")
case("Zone a 0 - X\nLink a/b c\n")
case("Link nonexist b\n")
case("Zone a/b 0 - X\nLink a c\n")
