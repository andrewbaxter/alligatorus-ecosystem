"""zic's compiler: the IANA time zone database's source text compiled to TZif files, a port of IANA zic.c (tzcode
2026e) as `zic -b fat` runs it (no leap seconds, no `-r` range). Dynamic-only (`KITS`): it runs where the compiler
does; the TZif bytes it makes are embedded into the other kits as data.

`zic_compile(files)` takes the source texts (as zic's file arguments, in order) and gives the output files sorted by
name: the TZif data and, for a file a Link line made, the link's target. Bodies are written in zicc_lang.py's C-like
language, function by function after zic.c (named in each), with zic.c's arrays as lists in the state `zicc_g`.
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
kit_function("zicc_list_text", [("l", LIST_I8)], "text")
kit_function("zicc_list_bytes", [("l", LIST_I8)], "bytes")


# the TZif data of the cases' expected outputs (hex), written by the oracle (`oracle_python`)
FIXTURES_FILE = pathlib.Path(__file__).resolve().parent / "zic_compiler_fixtures.json"
for _hex in json.loads(FIXTURES_FILE.read_text()):
    fixture_of(bytes.fromhex(_hex))

CASES = []

# --- the compiler's state (zic.c's globals) ---

LIST_I64 = list_("i64")
LIST_STRING = list_(LIST_I8)  # a list of strings (a string is a `list(i8)` of its bytes, no NUL)

WHERE = struct("zicc_where", ("file", "i64"), ("line", "i64"), ("rfile", "i64"), ("rline", "i64"))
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
# `untils`/`untiltimes` (-1: no UNTIL field), `hasname` is false on a continuation line (zic's null `z_name`)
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

# `n`'s scalars: 0 timecnt, 1 typecnt, 2 charcnt, 3 min_year, 4 max_year, 5 wantcont

struct(
    "zicc_g",
    # zic's filenum, linenum, rfilenum, rlinenum (eats); a file number is its index in the input + 1, 0 none
    ("loc", LIST_I64),
    ("n", LIST_I64),
    ("rules", LIST_RULE),
    ("r_todo", LIST_BOOL),
    ("r_temp", LIST_I64),
    ("zones", LIST_ZONE),
    ("untils", LIST_RULE),
    ("untiltimes", LIST_I64),
    ("z_rbase", LIST_I64),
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
    # `f_islink` false), live entries `f_live`; directories made
    ("f_name", LIST_STRING),
    ("f_content", LIST_I64),
    ("f_islink", LIST_BOOL),
    ("f_target", LIST_STRING),
    ("f_live", LIST_BOOL),
    ("contents", LIST_STRING),
    ("d_name", LIST_STRING),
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
    "zicc_where_of(g: zicc_g) -> zicc_where",
    r"""
    let rf = g.loc[2];
    return zicc_where{file: g.loc[0] - 1, line: g.loc[1], rfile: rf == 0 ? -1 : rf - 1, rline: rf == 0 ? -1 : g.loc[3]};
    """,
)

zicc_function(
    "zicc_eats(g: zicc_g, f: i64, l: i64, rf: i64, rl: i64) -> i64",
    r"""
    // zic's eats (eat: rf 0, rl -1); the value is 0 (a statement)
    g.loc[0] = f; g.loc[1] = l; g.loc[2] = rf; g.loc[3] = rl;
    return 0;
    """,
)

zicc_function(
    "zicc_oadd(g: zicc_g, a: i64, b: i64) -> i64 !",
    r"""
    if (a < 0 ? b < -9223372036854775807 - 1 - a : 9223372036854775807 - a < b) {
        fail zicc_time_overflow(zicc_where_of(g));
    }
    return a + b;
    """,
)

zicc_function(
    "zicc_omul(g: zicc_g, a: i64, b: i64) -> i64 !",
    r"""
    let ok = b < 0
        ? 9223372036854775807 / b <= a && (b == -1 || a <= (-9223372036854775807 - 1) / b)
        : b == 0 || ((-9223372036854775807 - 1) / b <= a && a <= 9223372036854775807 / b);
    if (!ok) { fail zicc_time_overflow(zicc_where_of(g)); }
    return a * b;
    """,
)

zicc_function(
    "zicc_ch(s: list_i8, i: i64) -> i64",
    r"""
    // the byte `i` of `s` (0..255), 0 past its end (the C string's NUL)
    if (i >= len(s)) { return 0; }
    return wrap(s[i], i64) & 255;
    """,
)

zicc_function(
    "zicc_strcmp(a: list_i8, b: list_i8) -> i64",
    r"""
    // strcmp's sign: -1, 0, 1
    for scan (let i = 0; true; i = i + 1) {
        let x = zicc_ch(a, i);
        let y = zicc_ch(b, i);
        if (x != y) { return x < y ? -1 : 1; }
        if (x == 0) { return 0; }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_strchr(s: list_i8, from: i64, c: i64) -> i64",
    r"""
    // the index of the first byte `c` at or after `from` in `s`, -1 if none
    for scan (let i = from; i < len(s); i = i + 1) {
        if (zicc_ch(s, i) == c) { return i; }
    }
    return -1;
    """,
)

zicc_function(
    "zicc_sub(s: list_i8, start: i64, end: i64) -> list_i8",
    r"""
    let out = newlist(i8);
    for copy (let i = start; i < end; i = i + 1) { push(out, s[i]); }
    return out;
    """,
)

zicc_function(
    "zicc_append(out: list_i8, s: list_i8) -> i64",
    r"""
    // appends `s` to `out`; the value is 0 (a statement)
    for copy (let i = 0; i < len(s); i = i + 1) { push(out, s[i]); }
    return 0;
    """,
)

zicc_function(
    "zicc_is_space(c: i64) -> bool",
    r"""return c == ' ' || c == '\f' || c == '\n' || c == '\r' || c == '\t' || c == '\v';""",
)

zicc_function("zicc_is_digit(c: i64) -> bool", r"""return c >= '0' && c <= '9';""")

zicc_function("zicc_is_alpha(c: i64) -> bool", r"""return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');""")

zicc_function("zicc_lowerit(c: i64) -> i64", r"""return c >= 'A' && c <= 'Z' ? c + 32 : c;""")

zicc_function(
    "zicc_ciequal(a: list_i8, at: i64, b: list_i8) -> bool",
    r"""
    // a (from its byte `at`) equals b, ignoring ASCII case
    for scan (let i = 0; true; i = i + 1) {
        if (zicc_lowerit(zicc_ch(a, at + i)) != zicc_lowerit(zicc_ch(b, i))) { return false; }
        if (zicc_ch(a, at + i) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_ciprefix(abbr: list_i8, at: i64, word: list_i8) -> bool",
    r"""
    // abbr (from its byte `at`) is an initial prefix of word, ignoring ASCII case
    for scan (let i = 0; true; i = i + 1) {
        if (zicc_ch(abbr, at + i) == 0) { return true; }
        if (zicc_lowerit(zicc_ch(abbr, at + i)) != zicc_lowerit(zicc_ch(word, i))) { return false; }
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
    """zic's byword over the table `words` (from the byte `at` of `w`): its value, -1 when none matches (no word,
    or several inexact ones)."""
    exact = "".join(f'if (zicc_ciequal(w, at, "{word}")) {{ return {value}; }}\n' for word, value in words)
    inexact = "".join(
        f'if (zicc_ciprefix(w, at, "{word}")) {{ if (found >= 0) {{ return -1; }} found = {value}; }}\n'
        for word, value in words
    )
    zicc_function(
        f"zicc_byword_{table}(w: list_i8, at: i64) -> i64", exact + "let found = -1;\n" + inexact + "return found;"
    )


_byword("mon", MON_NAMES)
_byword("wday", WDAY_NAMES)
_byword("lasts_table", LASTS)
_byword("line", ZI_LINE_CODES)
_byword("begin", BEGIN_YEARS)
_byword("end", END_YEARS)

zicc_function(
    "zicc_byword_lasts(w: list_i8) -> i64",
    r"""
    // a word starting with "last" followed by a non-'-' is a weekday name after the "last"
    if (zicc_ciprefix("last", 0, w) && zicc_ch(w, 4) != 0 && zicc_ch(w, 4) != '-') { return zicc_byword_wday(w, 4); }
    return zicc_byword_lasts_table(w, 0);
    """,
)

# --- sscanf's number conversions (glibc: leading white space, a sign, decimal digits; the value saturates as
# strtol's; `%d` stores the long's low 32 bits) ---

zicc_function(
    "zicc_scan_end(s: list_i8, at: i64) -> i64",
    r"""
    // the index after the number sscanf's %ld reads from the byte `at` of `s`, -1 when it reads none
    let i = at;
    while ws (i < len(s) && zicc_is_space(zicc_ch(s, i))) { i = i + 1; }
    if (zicc_ch(s, i) == '+' || zicc_ch(s, i) == '-') { i = i + 1; }
    if (!zicc_is_digit(zicc_ch(s, i))) { return -1; }
    while digits (zicc_is_digit(zicc_ch(s, i))) { i = i + 1; }
    return i;
    """,
)

zicc_function(
    "zicc_scan_value(s: list_i8, at: i64) -> i64",
    r"""
    // the value of the number sscanf's %ld reads from the byte `at` of `s` (one is there): saturated
    let i = at;
    while ws (zicc_is_space(zicc_ch(s, i))) { i = i + 1; }
    let neg = zicc_ch(s, i) == '-';
    if (zicc_ch(s, i) == '+' || neg) { i = i + 1; }
    // accumulated negatively: the magnitude of the minimum is one more than the maximum's
    let v = 0;
    let sat = false;
    while digits (zicc_is_digit(zicc_ch(s, i))) {
        let d = zicc_ch(s, i) - '0';
        if (!sat) {
            if (v < (-9223372036854775807 - 1 + d) / 10) { sat = true; } else { v = v * 10 - d; }
        }
        i = i + 1;
    }
    if (sat) { return neg ? -9223372036854775807 - 1 : 9223372036854775807; }
    if (neg) { return v; }
    if (v == -9223372036854775807 - 1) { return 9223372036854775807; }
    return -v;
    """,
)

zicc_function(
    "zicc_scan_int(s: list_i8, at: i64) -> i64",
    r"""return wrap(wrap(zicc_scan_value(s, at), i32), i64);""",
)

# gethms's `msg`: 0 invalid UT offset, 1 invalid saved time, 2 invalid time of day

zicc_function(
    "zicc_gethms(g: zicc_g, s: list_i8, msg: i64) -> i64 !",
    r"""
    // h, -h, hh:mm, -hh:mm, hh:mm:ss, -hh:mm:ss (seconds with a fraction) as seconds; `msg` names the error
    if (len(s) == 0) { return 0; }
    let at = 0;
    let sign = 1;
    if (zicc_ch(s, 0) == '-') { sign = -1; at = 1; }
    let hh = 0; let mm = 0; let ss = 0; let tenths = 0;
    let hhx = 0; let mmx = 0; let ssx = 0; let xr = '0';
    // sscanf(string, "%ld%c%d%c%d%c%1d%*[0]%c%*[0123456789]%c", ...)'s count
    let count = block scan {
        let e = zicc_scan_end(s, at);
        if (e < 0) { yield scan 0; }
        hh = zicc_scan_value(s, at); at = e;
        if (at >= len(s)) { yield scan 1; }
        hhx = zicc_ch(s, at); at = at + 1;
        e = zicc_scan_end(s, at);
        if (e < 0) { yield scan 2; }
        mm = zicc_scan_int(s, at); at = e;
        if (at >= len(s)) { yield scan 3; }
        mmx = zicc_ch(s, at); at = at + 1;
        e = zicc_scan_end(s, at);
        if (e < 0) { yield scan 4; }
        ss = zicc_scan_int(s, at); at = e;
        if (at >= len(s)) { yield scan 5; }
        ssx = zicc_ch(s, at); at = at + 1;
        while ws (at < len(s) && zicc_is_space(zicc_ch(s, at))) { at = at + 1; }
        if (!zicc_is_digit(zicc_ch(s, at))) { yield scan 6; }
        tenths = zicc_ch(s, at) - '0'; at = at + 1;
        if (zicc_ch(s, at) != '0') { yield scan 7; }
        while zeros (zicc_ch(s, at) == '0') { at = at + 1; }
        if (at >= len(s)) { yield scan 7; }
        xr = zicc_ch(s, at); at = at + 1;
        if (!zicc_is_digit(zicc_ch(s, at))) { yield scan 8; }
        while digits (zicc_is_digit(zicc_ch(s, at))) { at = at + 1; }
        if (at >= len(s)) { yield scan 8; }
        yield scan 9;
    };
    let ok = count == 1 || count == 3 || count == 5 || count == 7 || count == 8;
    if (count == 8) { ok = zicc_is_digit(xr); }
    if (count >= 7) { ok = ok && ssx == '.'; }
    if (count >= 5) { ok = ok && mmx == ':'; }
    if (count >= 3) { ok = ok && hhx == ':'; }
    if (!ok || hh < 0 || mm < 0 || mm >= 60 || ss < 0 || ss > 60) {
        if (msg == 0) { fail zicc_invalid_ut_offset(zicc_where_of(g)); }
        if (msg == 1) { fail zicc_invalid_saved_time(zicc_where_of(g)); }
        fail zicc_invalid_time_of_day(zicc_where_of(g));
    }
    // round to even
    if (5 + ((ss ^ 1) & (xr == '0' ? 1 : 0)) <= tenths) { ss = ss + 1; }
    let r = zicc_oadd(g, zicc_omul(g, hh, sign * 3600), sign * (mm * 60 + ss));
    // 4 * r fits
    let x = zicc_omul(g, r, 4);
    return r;
    """,
)

zicc_function(
    "zicc_save_dst(field: list_i8) -> i64",
    r"""
    // getsave's suffix: 'd' 1, 's' 0, else -1
    let n = len(field);
    if (n == 0) { return -1; }
    let c = zicc_ch(field, n - 1);
    return c == 'd' ? 1 : c == 's' ? 0 : -1;
    """,
)

zicc_function(
    "zicc_getsave(g: zicc_g, field: list_i8) -> i64 !",
    r"""
    // getsave's save (its isdst: zicc_save_dst, else the save is nonzero)
    let n = len(field);
    return zicc_gethms(g, zicc_save_dst(field) >= 0 ? zicc_sub(field, 0, n - 1) : field, 1);
    """,
)

# --- reading the input (infile and the line parsers) ---

# a rule's `dycode`: 0 DC_DOM, 1 DC_DOWGEQ, 2 DC_DOWLEQ; zic_t's limits are the bodies' literals

zicc_function(
    "zicc_len_month(leap: bool, m: i64) -> i64",
    r"""
    // len_months[leap][m]
    if (m == 1) { return leap ? 29 : 28; }
    return m == 3 || m == 5 || m == 8 || m == 10 ? 30 : 31;
    """,
)

zicc_function(
    "zicc_scans_whole(s: list_i8) -> bool",
    r"""
    // sscanf(s, "%ld%c", ...) == 1: a number and nothing after it
    return zicc_scan_end(s, 0) == len(s);
    """,
)

zicc_function(
    "zicc_getfields(g: zicc_g, line: list_i8) -> list_list_i8 !",
    r"""
    // the line's fields: white space separated, '#' starts a comment, quotes group (and are removed), a field
    // "-" is the empty string
    let out = newlist(list_i8);
    let cp = 0;
    loop fields {
        while ws (zicc_is_space(zicc_ch(line, cp))) { cp = cp + 1; }
        if (zicc_ch(line, cp) == 0 || zicc_ch(line, cp) == '#') { break fields; }
        let d = newlist(i8);
        loop chars {
            let c0 = zicc_ch(line, cp);
            cp = cp + 1;
            if (c0 != '"') {
                push(d, wrap(c0, i8));
            } else {
                loop quoted {
                    let c1 = zicc_ch(line, cp);
                    cp = cp + 1;
                    if (c1 == '"') { break quoted; }
                    if (c1 == 0) { fail zicc_odd_quotes(zicc_where_of(g)); }
                    push(d, wrap(c1, i8));
                }
            }
            let nx = zicc_ch(line, cp);
            if (nx == 0 || nx == '#' || zicc_is_space(nx)) { break chars; }
        }
        if (zicc_is_space(zicc_ch(line, cp))) { cp = cp + 1; }
        if (len(out) == 10) { fail zicc_too_many_fields(zicc_where_of(g)); }
        if (len(d) == 1 && zicc_ch(d, 0) == '-') { push(out, newlist(i8)); } else { push(out, d); }
    }
    return out;
    """,
)

zicc_function(
    "zicc_componentcheck(g: zicc_g, name: list_i8, component: i64, end: i64) -> i64 !",
    r"""
    if (end == component) {
        if (len(name) == 0) { fail zicc_empty_file_name(zicc_where_of(g)); }
        if (component == 0) { fail zicc_file_name_leading_slash(zicc_where_of(g)); }
        if (end < len(name)) { fail zicc_file_name_double_slash(zicc_where_of(g)); }
        fail zicc_file_name_trailing_slash(zicc_where_of(g));
    }
    if (end - component <= 2 && zicc_ch(name, component) == '.' && zicc_ch(name, end - 1) == '.') {
        fail zicc_file_name_dot_component(zicc_where_of(g));
    }
    return 0;
    """,
)

zicc_function(
    "zicc_namecheck(g: zicc_g, name: list_i8) -> i64 !",
    r"""
    let component = 0;
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_ch(name, i) == '/') {
            zicc_componentcheck(g, name, component, i);
            component = i + 1;
        }
    }
    zicc_componentcheck(g, name, component, len(name));
    return 0;
    """,
)

zicc_function("zicc_isleap(y: i64) -> bool", r"""return y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);""")

zicc_function(
    "zicc_rpytime(g: zicc_g, month: i64, dycode: i64, dom: i64, wday: i64, tod: i64, wantedy: i64) -> i64 !",
    r"""
    // the rule's time in the year `wantedy`, in seconds since 1970-01-01 00:00 local time
    let m = 0;
    let y = 1970;
    let yrem = wantedy % 400 - y % 400;
    let dayoff = zicc_omul(g, wantedy / 400 - y / 400 + yrem / 400 - (yrem % 400 < 0 ? 1 : 0), 146097);
    let wy = y + (yrem + 800) % 400;
    while years (wy != y) {
        dayoff = zicc_oadd(g, dayoff, zicc_isleap(y) ? 366 : 365);
        y = y + 1;
    }
    while months (m != month) {
        dayoff = zicc_oadd(g, dayoff, zicc_len_month(zicc_isleap(y), m));
        m = m + 1;
    }
    let i = dom;
    if (m == 1 && i == 29 && !zicc_isleap(y)) {
        if (dycode == 2) { i = i - 1; } else { fail zicc_feb29_non_leap(zicc_where_of(g)); }
    }
    i = i - 1;
    dayoff = zicc_oadd(g, dayoff, i);
    if (dycode == 1 || dycode == 2) {
        let wd = (4 + dayoff % 7 + 7) % 7;
        while wdays (wd != wday) {
            if (dycode == 1) {
                dayoff = zicc_oadd(g, dayoff, 1);
                wd = wd + 1;
                if (wd >= 7) { wd = 0; }
            } else {
                dayoff = zicc_oadd(g, dayoff, -1);
                wd = wd - 1;
                if (wd < 0) { wd = 6; }
            }
        }
    }
    let t = zicc_omul(g, dayoff, 86400);
    return zicc_oadd(g, t, tod);
    """,
)

zicc_function(
    "zicc_rulesub(g: zicc_g, name: list_i8, save: i64, isdst: bool, abbrvar: list_i8, loyearp: list_i8, "
    "hiyearp: list_i8, typep: list_i8, monthp: list_i8, dayp: list_i8, timep: list_i8) -> zicc_rule !",
    r"""
    // a rule of the current line (rulesub: the fields after the name, but SAVE and LETTERS, given)
    let month = zicc_byword_mon(monthp, 0);
    if (month < 0) { fail zicc_invalid_month(zicc_where_of(g)); }
    let todisstd = false;
    let todisut = false;
    let dp = timep;
    if (len(dp) != 0) {
        let e = zicc_lowerit(zicc_ch(dp, len(dp) - 1));
        if (e == 's') { todisstd = true; todisut = false; dp = zicc_sub(timep, 0, len(timep) - 1); }
        else if (e == 'w') { todisstd = false; todisut = false; dp = zicc_sub(timep, 0, len(timep) - 1); }
        else if (e == 'g' || e == 'u' || e == 'z') {
            todisstd = true; todisut = true; dp = zicc_sub(timep, 0, len(timep) - 1);
        }
    }
    let tod = zicc_gethms(g, dp, 2);
    let loyear = 1900;
    if (zicc_byword_begin(loyearp, 0) < 0) {
        if (!zicc_scans_whole(loyearp)) { fail zicc_invalid_starting_year(zicc_where_of(g)); }
        loyear = zicc_scan_value(loyearp, 0);
    }
    let lp = zicc_byword_end(hiyearp, 0);
    let hiwasnum = lp < 0;
    let hiyear = loyear;
    if (lp == 1) { hiyear = 9223372036854775807; }
    if (hiwasnum) {
        if (!zicc_scans_whole(hiyearp)) { fail zicc_invalid_ending_year(zicc_where_of(g)); }
        hiyear = zicc_scan_value(hiyearp, 0);
    }
    if (loyear > hiyear) { fail zicc_starting_after_ending(zicc_where_of(g)); }
    if (len(typep) != 0) { fail zicc_year_type(zicc_where_of(g)); }
    let dycode = 0;
    let wday = 0;
    let dom = 0;
    let lw = zicc_byword_lasts(dayp);
    if (lw >= 0) {
        dycode = 2;
        wday = lw;
        dom = zicc_len_month(true, month);
    } else {
        let ep = zicc_strchr(dayp, 0, '<');
        if (ep >= 0) { dycode = 2; } else {
            ep = zicc_strchr(dayp, 0, '>');
            if (ep >= 0) { dycode = 1; } else { ep = 0; dycode = 0; }
        }
        let numat = ep;
        if (dycode != 0) {
            if (zicc_ch(dayp, ep + 1) != '=') { fail zicc_invalid_day_of_month(zicc_where_of(g)); }
            wday = zicc_byword_wday(zicc_sub(dayp, 0, ep), 0);
            if (wday < 0) { fail zicc_invalid_weekday(zicc_where_of(g)); }
            numat = ep + 2;
        }
        let rest = zicc_sub(dayp, numat, len(dayp));
        if (!zicc_scans_whole(rest)) { fail zicc_invalid_day_of_month(zicc_where_of(g)); }
        dom = zicc_scan_int(rest, 0);
        if (dom <= 0 || dom > zicc_len_month(true, month)) { fail zicc_invalid_day_of_month(zicc_where_of(g)); }
    }
    return zicc_rule{
        filenum: g.loc[0], linenum: g.loc[1], name: name, loyear: loyear, hiyear: hiyear, hiwasnum: hiwasnum,
        month: month, dycode: dycode, dayofmonth: dom, wday: wday, tod: tod, todisstd: todisstd, todisut: todisut,
        isdst: isdst, save: save, abbrvar: abbrvar,
    };
    """,
)

zicc_function(
    "zicc_inrule(g: zicc_g, f: list_list_i8) -> i64 !",
    r"""
    if (len(f) != 10) { fail zicc_rule_fields(zicc_where_of(g)); }
    let c = zicc_ch(f[1], 0);
    if (c == 0 || zicc_is_space(c) || c == '+' || c == '-' || zicc_is_digit(c)) {
        fail zicc_invalid_rule_name(zicc_where_of(g));
    }
    let save = zicc_getsave(g, f[8]);
    let dst = zicc_save_dst(f[8]);
    let isdst = dst < 0 ? save != 0 : dst == 1;
    push(g.rules, zicc_rulesub(g, f[1], save, isdst, f[9], f[2], f[3], f[4], f[5], f[6], f[7]));
    push(g.r_todo, false);
    push(g.r_temp, 0);
    return 0;
    """,
)

zicc_function(
    "zicc_inzsub(g: zicc_g, f: list_list_i8, iscont: bool) -> bool !",
    r"""
    // a zone line's fields after its name (from `o`); true when an UNTIL field asks for a continuation line
    let o = iscont ? 0 : 2;
    if (!iscont) { zicc_namecheck(g, f[1]); }
    let stdoff = zicc_gethms(g, f[o], 0);
    let fmt = f[o + 2];
    let cp = zicc_strchr(fmt, 0, '%');
    let spec = 0;
    if (cp >= 0) {
        let c1 = zicc_ch(fmt, cp + 1);
        if ((c1 != 's' && c1 != 'z') || zicc_strchr(fmt, cp + 1, '%') >= 0 || zicc_strchr(fmt, 0, '/') >= 0) {
            fail zicc_invalid_abbreviation_format(zicc_where_of(g));
        }
        spec = c1;
    }
    let nf = len(f);
    let hasuntil = nf > o + 3;
    let until = -1;
    if (hasuntil) {
        push(g.untils, zicc_rulesub(
            g, newlist(i8), 0, false, newlist(i8), f[o + 3], "only", newlist(i8),
            nf > o + 4 ? f[o + 4] : "Jan", nf > o + 5 ? f[o + 5] : "1", nf > o + 6 ? f[o + 6] : "0"));
        until = len(g.untils) - 1;
        let u = g.untils[until].loyear;
        push(g.untiltimes, zicc_rpytime(g, g.untils[until].month, g.untils[until].dycode,
            g.untils[until].dayofmonth, g.untils[until].wday, g.untils[until].tod, u));
        let nz = len(g.zones);
        if (iscont && nz > 0 && g.untiltimes[g.zones[nz - 1].until] >= g.untiltimes[until]) {
            fail zicc_until_not_after(zicc_where_of(g));
        }
    }
    // %z is kept as %s in the format (the specifier remembers it)
    let format = zicc_sub(fmt, 0, len(fmt));
    if (spec == 'z') { format[cp + 1] = wrap('s', i8); }
    push(g.zones, zicc_zone{
        filenum: g.loc[0], linenum: g.loc[1], hasname: !iscont, name: iscont ? newlist(i8) : f[1],
        rule: f[o + 1], format: format, format_specifier: spec, stdoff: stdoff, until: until,
    });
    push(g.z_rbase, 0);
    push(g.z_nrules, 0);
    push(g.z_save, 0);
    push(g.z_isdst, false);
    return hasuntil;
    """,
)

zicc_function(
    "zicc_inzone(g: zicc_g, f: list_list_i8) -> bool !",
    r"""
    let nf = len(f);
    if (nf < 5 || nf > 9) { fail zicc_zone_fields(zicc_where_of(g)); }
    for dup (let i = 0; i < len(g.zones); i = i + 1) {
        if (g.zones[i].hasname && zicc_strcmp(g.zones[i].name, f[1]) == 0) {
            fail zicc_duplicate_zone(zicc_where_of(g));
        }
    }
    return zicc_inzsub(g, f, false);
    """,
)

zicc_function(
    "zicc_inzcont(g: zicc_g, f: list_list_i8) -> bool !",
    r"""
    let nf = len(f);
    if (nf < 3 || nf > 7) { fail zicc_zone_continuation_fields(zicc_where_of(g)); }
    return zicc_inzsub(g, f, true);
    """,
)

zicc_function(
    "zicc_inlink(g: zicc_g, f: list_list_i8) -> i64 !",
    r"""
    if (len(f) != 3) { fail zicc_link_fields(zicc_where_of(g)); }
    if (len(f[1]) == 0) { fail zicc_blank_link_target(zicc_where_of(g)); }
    zicc_namecheck(g, f[1]);
    zicc_namecheck(g, f[2]);
    push(g.links, zicc_link{filenum: g.loc[0], linenum: g.loc[1], target: f[1], linkname: f[2]});
    return 0;
    """,
)

zicc_function(
    "zicc_infile(g: zicc_g, t: text, fnum: i64) -> i64 !",
    r"""
    let n = text_len(t);
    let pos = 0;
    let wantcont = false;
    for lines (let num = 1; true; num = num + 1) {
        zicc_eats(g, fnum, num, 0, -1);
        if (pos >= n) { break lines; }
        // inputline: the buffer holds 2048 bytes with the NUL
        let line = newlist(i8);
        loop read {
            if (pos >= n) { fail zicc_unterminated_line(zicc_where_of(g)); }
            let ch = wrap(text_byte(t, pos), i64);
            pos = pos + 1;
            if (ch == '\n') { break read; }
            if (ch == 0) { fail zicc_nul_input_byte(zicc_where_of(g)); }
            push(line, wrap(ch, i8));
            if (len(line) == 2048) { fail zicc_line_too_long(zicc_where_of(g)); }
        }
        let f = zicc_getfields(g, line);
        if (len(f) == 0) { continue lines; }
        if (wantcont) {
            wantcont = zicc_inzcont(g, f);
        } else {
            let lp = zicc_byword_line(f[0], 0);
            if (lp < 0) { fail zicc_unknown_line_type(zicc_where_of(g)); }
            if (lp == 0) { zicc_inrule(g, f); wantcont = false; }
            if (lp == 1) { wantcont = zicc_inzone(g, f); }
            if (lp == 2) { zicc_inlink(g, f); wantcont = false; }
        }
    }
    if (wantcont) { fail zicc_expected_continuation(zicc_where_of(g)); }
    return 0;
    """,
)

# --- sorting (glibc's qsort is a merge sort: stable) and associate ---

zicc_function(
    "zicc_cmp(g: zicc_g, kind: i64, a: i64, b: i64) -> i64",
    r"""
    // the qsort comparison `kind` of the entries a and b: rcomp, qsort_linkcmp, atcomp, or the output files' names
    if (kind == 0) { return zicc_strcmp(g.rules[a].name, g.rules[b].name); }
    if (kind == 1) {
        let c = zicc_strcmp(g.links[a].linkname, g.links[b].linkname);
        if (c != 0) { return c; }
        if (g.links[a].filenum != g.links[b].filenum) { return g.links[a].filenum < g.links[b].filenum ? -1 : 1; }
        return g.links[a].linenum < g.links[b].linenum ? -1 : g.links[a].linenum > g.links[b].linenum ? 1 : 0;
    }
    if (kind == 3) { return zicc_strcmp(g.f_name[a], g.f_name[b]); }
    return g.at_at[a] < g.at_at[b] ? -1 : g.at_at[a] > g.at_at[b] ? 1 : 0;
    """,
)

zicc_function(
    "zicc_msort(g: zicc_g, kind: i64, n: i64) -> list_i64",
    r"""
    // the order of the entries 0..n-1 by the comparison `kind`, stable (a bottom-up merge sort)
    let a = newlist(i64);
    let b = newlist(i64);
    for init (let i = 0; i < n; i = i + 1) { push(a, i); push(b, i); }
    let flip = false;
    for widths (let w = 1; w < n; w = w * 2) {
        let src = flip ? b : a;
        let dst = flip ? a : b;
        for runs (let lo = 0; lo < n; lo = lo + 2 * w) {
            let mid = lo + w < n ? lo + w : n;
            let hi = lo + 2 * w < n ? lo + 2 * w : n;
            let i = lo;
            let j = mid;
            for merge (let k = lo; k < hi; k = k + 1) {
                if (i < mid && (j >= hi || zicc_cmp(g, kind, src[i], src[j]) <= 0)) {
                    dst[k] = src[i];
                    i = i + 1;
                } else {
                    dst[k] = src[j];
                    j = j + 1;
                }
            }
        }
        flip = !flip;
    }
    return flip ? b : a;
    """,
)

zicc_function(
    "zicc_associate(g: zicc_g) -> i64 !",
    r"""
    let nr = len(g.rules);
    if (nr > 1) {
        let p = zicc_msort(g, 0, nr);
        let copy = newlist(zicc_rule);
        for perm (let i = 0; i < nr; i = i + 1) { push(copy, g.rules[p[i]]); }
        for back (let i = 0; i < nr; i = i + 1) { g.rules[i] = copy[i]; }
    }
    let nz = len(g.zones);
    let out = 0;
    for groups (let base = 0; base < nr; base = out) {
        out = base + 1;
        while same (out < nr && zicc_strcmp(g.rules[base].name, g.rules[out].name) == 0) { out = out + 1; }
        for zones (let i = 0; i < nz; i = i + 1) {
            if (zicc_strcmp(g.zones[i].rule, g.rules[base].name) == 0) {
                g.z_rbase[i] = base;
                g.z_nrules[i] = out - base;
            }
        }
    }
    for ruleless (let i = 0; i < nz; i = i + 1) {
        if (g.z_nrules[i] == 0) {
            // maybe a local standard time offset
            zicc_eats(g, g.zones[i].filenum, g.zones[i].linenum, 0, -1);
            let save = zicc_getsave(g, g.zones[i].rule);
            let dst = zicc_save_dst(g.zones[i].rule);
            g.z_save[i] = save;
            g.z_isdst[i] = dst < 0 ? save != 0 : dst == 1;
            if (g.zones[i].format_specifier == 's') { fail zicc_percent_s_ruleless(zicc_where_of(g)); }
        }
    }
    return 0;
    """,
)

# --- abbreviations and the TZ string (doabbr, stringzone) ---

zicc_function(
    "zicc_push_dec(out: list_i8, v: i64) -> i64",
    r"""
    // appends sprintf's "%d" of v (0 or more); the value is 0 (a statement)
    if (v >= 10) { zicc_push_dec(out, v / 10); }
    push(out, wrap('0' + v % 10, i8));
    return 0;
    """,
)

zicc_function(
    "zicc_abbroffset(g: zicc_g, offset: i64) -> list_i8 !",
    r"""
    // %z's expansion of the UT offset
    if (!(-360000 < offset && offset < 360000)) { fail zicc_percent_z_magnitude(zicc_where_of(g)); }
    let a = offset < 0 ? -offset : offset;
    let seconds = a % 60;
    let minutes = a / 60 % 60;
    let hours = a / 3600;
    let out = newlist(i8);
    push(out, wrap(offset < 0 ? '-' : '+', i8));
    push(out, wrap('0' + hours / 10, i8));
    push(out, wrap('0' + hours % 10, i8));
    if (minutes != 0 || seconds != 0) {
        push(out, wrap('0' + minutes / 10, i8));
        push(out, wrap('0' + minutes % 10, i8));
        if (seconds != 0) {
            push(out, wrap('0' + seconds / 10, i8));
            push(out, wrap('0' + seconds % 10, i8));
        }
    }
    return out;
    """,
)

zicc_function(
    "zicc_doabbr(g: zicc_g, format: list_i8, spec: i64, stdoff: i64, lkind: i64, letters: list_i8, isdst: bool, "
    "save: i64, doquotes: bool) -> list_i8 !",
    r"""
    // the abbreviation of the format; the letters are null (lkind 0: "%s"), disabled (1: no abbreviation, empty)
    // or `letters` (2)
    let abbr = newlist(i8);
    let slash = zicc_strchr(format, 0, '/');
    if (slash < 0) {
        let l = letters;
        if (spec == 'z') { l = zicc_abbroffset(g, stdoff + save); }
        else if (lkind == 0) { l = "%s"; }
        else if (lkind == 1) { return abbr; }
        // sprintf(abbr, format, letters): the format has at most one %, a %s
        for fmt (let i = 0; i < len(format); i = i + 1) {
            if (zicc_ch(format, i) == '%') {
                zicc_append(abbr, l);
                i = i + 1;
            } else {
                push(abbr, format[i]);
            }
        }
    } else if (isdst) {
        zicc_append(abbr, zicc_sub(format, slash + 1, len(format)));
    } else {
        zicc_append(abbr, zicc_sub(format, 0, slash));
    }
    if (!doquotes) { return abbr; }
    let cp = 0;
    while alpha (zicc_is_alpha(zicc_ch(abbr, cp))) { cp = cp + 1; }
    if (len(abbr) > 0 && cp == len(abbr)) { return abbr; }
    let quoted = "<";
    zicc_append(quoted, abbr);
    push(quoted, wrap('>', i8));
    return quoted;
    """,
)

zicc_function(
    "zicc_stringoffset(out: list_i8, offset: i64) -> bool",
    r"""
    // appends the TZ string offset; false when it is a week or more (the TZ string is then dropped)
    let o = offset < 0 ? -offset : offset;
    let seconds = o % 60;
    let minutes = o / 60 % 60;
    let hours = o / 3600;
    if (hours >= 168) { return false; }
    if (offset < 0) { push(out, wrap('-', i8)); }
    zicc_push_dec(out, hours);
    if (minutes != 0 || seconds != 0) {
        push(out, wrap(':', i8));
        zicc_push_dec(out, minutes / 10);
        zicc_push_dec(out, minutes % 10);
        if (seconds != 0) {
            push(out, wrap(':', i8));
            zicc_push_dec(out, seconds / 10);
            zicc_push_dec(out, seconds % 10);
        }
    }
    return true;
    """,
)

zicc_function(
    "zicc_stringrule(out: list_i8, month: i64, dycode: i64, dom: i64, wday0: i64, tod0: i64, todisut: bool, "
    "todisstd: bool, isdst: bool, save: i64, stdoff: i64) -> i64",
    r"""
    // appends the TZ string rule; its compatibility year, -1 when there is none
    let tod = tod0;
    let compat = 0;
    if (dycode == 0) {
        if (dom == 29 && month == 1) { return -1; }
        let total = 0;
        for months (let m = 0; m < month; m = m + 1) { total = total + zicc_len_month(false, m); }
        if (month <= 1) { zicc_push_dec(out, total + dom - 1); }
        else { push(out, wrap('J', i8)); zicc_push_dec(out, total + dom); }
    } else {
        let wday = wday0;
        let week = 0;
        if (dycode == 1) {
            let wdayoff = (dom - 1) % 7;
            if (wdayoff != 0) { compat = 2013; }
            wday = wday - wdayoff;
            tod = tod + wdayoff * 86400;
            week = 1 + (dom - 1) / 7;
        } else if (dom == zicc_len_month(true, month)) {
            week = 5;
        } else {
            let wdayoff = dom % 7;
            if (wdayoff != 0) { compat = 2013; }
            wday = wday - wdayoff;
            tod = tod + wdayoff * 86400;
            week = dom / 7;
        }
        if (wday < 0) { wday = wday + 7; }
        push(out, wrap('M', i8));
        zicc_push_dec(out, month + 1);
        push(out, wrap('.', i8));
        zicc_push_dec(out, week);
        push(out, wrap('.', i8));
        zicc_push_dec(out, wday);
    }
    if (todisut) { tod = tod + stdoff; }
    if (todisstd && !isdst) { tod = tod + save; }
    if (tod != 7200) {
        push(out, wrap('/', i8));
        if (!zicc_stringoffset(out, tod)) { return -1; }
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
    "zicc_rule_cmp(g: zicc_g, a: i64, b: i64) -> i64",
    r"""
    // rule_cmp of the rules a and b (-1: null)
    if (a < 0) { return b < 0 ? 0 : -1; }
    if (b < 0) { return 1; }
    if (g.rules[a].hiyear != g.rules[b].hiyear) { return g.rules[a].hiyear < g.rules[b].hiyear ? -1 : 1; }
    if (g.rules[a].hiyear == 9223372036854775807) { return 0; }
    if (g.rules[a].month != g.rules[b].month) { return g.rules[a].month - g.rules[b].month; }
    return g.rules[a].dayofmonth - g.rules[b].dayofmonth;
    """,
)

zicc_function(
    "zicc_stringzone(g: zicc_g, res: list_list_i8, zi: i64, cnt: i64) -> i64 !",
    r"""
    // the proleptic TZ string of the zone (res[0]: empty when there is none) and its compatibility year, negative
    // when there is none
    res[0] = newlist(i8);
    let z = zi + cnt - 1;
    let nr = g.z_nrules[z];
    let base = g.z_rbase[z];
    let laststd = -1;
    let lastdst = -1;
    for last (let i = 0; i < nr; i = i + 1) {
        let r = base + i;
        let cmp = zicc_rule_cmp(g, g.rules[r].isdst ? lastdst : laststd, r);
        if (cmp < 0) {
            if (g.rules[r].isdst) { lastdst = r; } else { laststd = r; }
        } else if (cmp == 0) {
            return -1;
        }
    }
    let dstcmp = nr != 0 ? zicc_rule_cmp(g, lastdst, laststd) : g.z_isdst[z] ? 1 : -1;
    // the std and dst rules (a list of none or one; null letters: `*null`) and zones (format, specifier, offset)
    let sr = newlist(zicc_rule);
    let dr = newlist(zicc_rule);
    if (laststd >= 0) { push(sr, g.rules[laststd]); }
    if (lastdst >= 0) { push(dr, g.rules[lastdst]); }
    let snull = laststd < 0;
    let dnull = lastdst < 0;
    let sfmt = g.zones[z].format;
    let sspec = g.zones[z].format_specifier;
    let sstdoff = g.zones[z].stdoff;
    let dfmt = g.zones[z].format;
    let dspec = g.zones[z].format_specifier;
    let dstdoff = g.zones[z].stdoff;
    if (dstcmp < 0) {
        // standard time all year
        dr = newlist(zicc_rule);
    } else if (0 < dstcmp) {
        // DST all year: a fake zone with negative DST for the typical positive one
        let save = lastdst >= 0 ? g.rules[lastdst].save : g.z_save[z];
        if (0 <= save) {
            sstdoff = g.zones[z].stdoff + 2 * save;
            sfmt = "XXX";
            sspec = 0;
            dstdoff = sstdoff;
        }
        let dsave = save < 0 ? save : -save;
        let dletters = lastdst >= 0 ? g.rules[lastdst].abbrvar : newlist(i8);
        let sletters = save < 0 && laststd >= 0 ? g.rules[laststd].abbrvar : newlist(i8);
        snull = !(save < 0 && laststd >= 0);
        dnull = lastdst < 0;
        dr = newlist(zicc_rule);
        push(dr, zicc_rule{
            filenum: 0, linenum: 0, name: newlist(i8), loyear: 0, hiyear: 0, hiwasnum: false, month: 0, dycode: 0,
            dayofmonth: 1, wday: 0, tod: 0, todisstd: false, todisut: false, isdst: true, save: dsave,
            abbrvar: dletters,
        });
        sr = newlist(zicc_rule);
        push(sr, zicc_rule{
            filenum: 0, linenum: 0, name: newlist(i8), loyear: 0, hiyear: 0, hiwasnum: false, month: 11, dycode: 0,
            dayofmonth: 31, wday: 0, tod: 86400 + dsave, todisstd: false, todisut: false, isdst: false, save: 0,
            abbrvar: sletters,
        });
    }
    let out = zicc_doabbr(g, sfmt, sspec, sstdoff, len(sr) > 0 && !snull ? 2 : 0,
        len(sr) > 0 ? sr[0].abbrvar : newlist(i8), false, 0, true);
    if (!zicc_stringoffset(out, -sstdoff)) { return -1; }
    if (len(dr) == 0) { res[0] = out; return 0; }
    let compat = 0;
    zicc_append(out, zicc_doabbr(g, dfmt, dspec, dstdoff, dnull ? 0 : 2, dr[0].abbrvar, dr[0].isdst, dr[0].save, true));
    if (dr[0].save != 3600) {
        if (!zicc_stringoffset(out, -(dstdoff + dr[0].save))) { return -1; }
    }
    push(out, wrap(',', i8));
    let c = zicc_stringrule(out, dr[0].month, dr[0].dycode, dr[0].dayofmonth, dr[0].wday, dr[0].tod,
        dr[0].todisut, dr[0].todisstd, dr[0].isdst, dr[0].save, sstdoff);
    if (c < 0) { return -1; }
    if (compat < c) { compat = c; }
    push(out, wrap(',', i8));
    c = zicc_stringrule(out, sr[0].month, sr[0].dycode, sr[0].dayofmonth, sr[0].wday, sr[0].tod,
        sr[0].todisut, sr[0].todisstd, sr[0].isdst, dr[0].save, sstdoff);
    if (c < 0) { return -1; }
    if (compat < c) { compat = c; }
    res[0] = out;
    return compat;
    """,
)

# --- time types and transitions (addabbr, addtype, addtt) ---

zicc_function(
    "zicc_memeq(chs: list_i64, at: i64, s: list_i8, from: i64, n: i64) -> bool",
    r"""
    for cmp (let k = 0; k < n; k = k + 1) {
        if (chs[at + k] != zicc_ch(s, from + k)) { return false; }
    }
    return true;
    """,
)

zicc_function(
    "zicc_chars_str(chs: list_i64, at: i64) -> list_i8",
    r"""
    // the NUL-terminated abbreviation at `at` of the characters `chs`
    let out = newlist(i8);
    for copy (let i = at; chs[i] != 0; i = i + 1) { push(out, wrap(chs[i], i8)); }
    return out;
    """,
)

zicc_function(
    "zicc_addabbr(g: zicc_g, chs: list_i64, cnt: list_i64, ci: i64, abbr: list_i8) -> i64 !",
    r"""
    // the index of `abbr` in the characters `chs` (cnt[ci] of them: NUL-terminated abbreviations, none a suffix of
    // another), inserted when it isn't there (replacing an abbreviation that is its suffix)
    let nchs = cnt[ci];
    let alen = len(abbr);
    let incr = alen + 1;
    let i = 0;
    while scan (i < nchs) {
        let clen = 0;
        while str (chs[i + clen] != 0) { clen = clen + 1; }
        if (alen <= clen) {
            let isuff = i + (clen - alen);
            if (zicc_memeq(chs, isuff, abbr, 0, alen)) { return isuff; }
        } else if (zicc_memeq(chs, i, abbr, alen - clen, clen)) {
            incr = alen - clen;
            break scan;
        }
        i = i + clen + 1;
    }
    if (256 < nchs + incr) { fail zicc_too_many_chars(zicc_where_of(g)); }
    for move (let k = nchs - i - 1; k >= 0; k = k - 1) { chs[i + incr + k] = chs[i + k]; }
    for copy (let k = 0; k < incr; k = k + 1) { chs[i + k] = zicc_ch(abbr, k); }
    cnt[ci] = nchs + incr;
    return i;
    """,
)

zicc_function(
    "zicc_addtype(g: zicc_g, utoff: i64, abbr: list_i8, isdst: i64, ttisstd: bool, ttisut: bool) -> i64 !",
    r"""
    if (!(-2147483647 <= utoff && utoff <= 2147483647)) { fail zicc_ut_offset_range(zicc_where_of(g)); }
    let typecnt = g.n[1];
    let charcnt0 = g.n[2];
    let j = zicc_addabbr(g, g.chars, g.n, 2, abbr);
    if (charcnt0 < g.n[2]) {
        // indexes no earlier than the insertion move with it
        for shift (let i = 0; i < typecnt; i = i + 1) {
            if (j <= g.desigidx[i]) { g.desigidx[i] = g.desigidx[i] + g.n[2] - charcnt0; }
        }
    } else {
        for find (let i = 0; i < typecnt; i = i + 1) {
            if (utoff == g.utoffs[i] && isdst == g.isdsts[i] && j == g.desigidx[i] && ttisstd == g.ttisstds[i]
                && ttisut == g.ttisuts[i]) {
                return i;
            }
        }
    }
    if (typecnt >= 256) { fail zicc_too_many_types(zicc_where_of(g)); }
    g.n[1] = typecnt + 1;
    g.utoffs[typecnt] = utoff;
    g.isdsts[typecnt] = isdst;
    g.ttisstds[typecnt] = ttisstd;
    g.ttisuts[typecnt] = ttisut;
    g.desigidx[typecnt] = j;
    return typecnt;
    """,
)

zicc_function(
    "zicc_addtt(g: zicc_g, at: i64, ty: i64) -> i64",
    r"""
    let i = g.n[0];
    if (i == len(g.at_at)) {
        push(g.at_at, at); push(g.at_type, ty); push(g.at_dontmerge, false);
    } else {
        g.at_at[i] = at; g.at_type[i] = ty; g.at_dontmerge[i] = false;
    }
    g.n[0] = i + 1;
    return 0;
    """,
)

# --- outzone ---

# outzone's scalars shared by its parts (a list `o`)
# 0 starttime, 1 startttisstd, 2 startttisut, 3 defaulttype, 4 min_year, 5 max_year, 6 max_year0, 7 save, 8 startoff,
# 9 usestart, 10 ktime

zicc_function(
    "zicc_pick(g: zicc_g, o: list_i64, z: i64) -> i64 !",
    r"""
    // the rule (of those to do) taking effect earliest in the year: its index in the zone's rules (o[ktime]: the
    // time), -1 when none
    let base = g.z_rbase[z];
    let stdoff = g.zones[z].stdoff;
    let k = -1;
    let ktime = 0;
    for rules (let j = 0; j < g.z_nrules[z]; j = j + 1) {
        let r = base + j;
        if (!g.r_todo[r]) { continue rules; }
        zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, g.rules[r].filenum, g.rules[r].linenum);
        let offset = g.rules[r].todisut ? 0 : stdoff;
        if (!g.rules[r].todisstd) { offset = offset + o[7]; }
        let jtime = zicc_oadd(g, g.r_temp[r], -offset);
        if (k < 0 || jtime < ktime) {
            k = j;
            ktime = jtime;
        } else if (jtime == ktime) {
            zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, g.rules[base + k].filenum, g.rules[base + k].linenum);
            fail zicc_two_rules_same_instant(zicc_where_of(g));
        }
    }
    o[10] = ktime;
    return k;
    """,
)

zicc_function(
    "zicc_rule_abbr(g: zicc_g, z: i64, r: i64) -> list_i8 !",
    r"""
    // doabbr of the zone z with the rule r's letters, isdst and save
    return zicc_doabbr(g, g.zones[z].format, g.zones[z].format_specifier, g.zones[z].stdoff, 2, g.rules[r].abbrvar,
        g.rules[r].isdst, g.rules[r].save, false);
    """,
)

zicc_function(
    "zicc_outzone_years(g: zicc_g, o: list_i64, sb: list_list_i8, z: i64, useuntil: bool) -> i64 !",
    r"""
    // the transitions of the zone line z's rules
    let base = g.z_rbase[z];
    let nr = g.z_nrules[z];
    let stdoff = g.zones[z].stdoff;
    let try_next_year = true;
    let next_year = 0;
    for years (let year = o[4]; try_next_year; year = next_year) {
        if (useuntil && year > g.untils[g.zones[z].until].hiyear) { break years; }
        try_next_year = false;
        next_year = o[5];
        for mark (let j = 0; j < nr; j = j + 1) {
            let r = base + j;
            zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, g.rules[r].filenum, g.rules[r].linenum);
            // the earliest year after `year` in which some rule <= j applies
            if (year < g.rules[r].hiyear) {
                let next = year + 1 > g.rules[r].loyear ? year + 1 : g.rules[r].loyear;
                if (next <= next_year) { next_year = next; try_next_year = true; }
            }
            let todo = year >= g.rules[r].loyear && year <= g.rules[r].hiyear;
            if (todo) {
                let t = zicc_rpytime(g, g.rules[r].month, g.rules[r].dycode, g.rules[r].dayofmonth, g.rules[r].wday,
                    g.rules[r].tod, year);
                g.r_temp[r] = t;
                todo = t < 2147483648 || year <= o[6];
            }
            g.r_todo[r] = todo;
        }
        loop pick {
            let untiltime = 0;
            if (useuntil) {
                let u = g.zones[z].until;
                untiltime = g.untiltimes[u];
                if (!g.untils[u].todisut) { untiltime = zicc_oadd(g, untiltime, -stdoff); }
                if (!g.untils[u].todisstd) { untiltime = zicc_oadd(g, untiltime, -o[7]); }
            }
            let k = zicc_pick(g, o, z);
            if (k < 0) { break pick; }
            let ktime = o[10];
            let rp = base + k;
            g.r_todo[rp] = false;
            if (useuntil && ktime >= untiltime) {
                if (len(sb[0]) == 0 && stdoff + g.rules[rp].save == o[8]) { sb[0] = zicc_rule_abbr(g, z, rp); }
                break pick;
            }
            o[7] = g.rules[rp].save;
            if (o[9] == 1 && ktime == o[0]) { o[9] = 0; }
            if (o[9] == 1 && ktime < o[0]) {
                // before the start: only the start's offset and abbreviation
                o[8] = stdoff + o[7];
                sb[0] = zicc_rule_abbr(g, z, rp);
            } else {
                if (o[9] == 1 && len(sb[0]) == 0 && o[8] == stdoff + o[7]) { sb[0] = zicc_rule_abbr(g, z, rp); }
                zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, g.rules[rp].filenum, g.rules[rp].linenum);
                let ab = zicc_rule_abbr(g, z, rp);
                let ty = zicc_addtype(g, stdoff + g.rules[rp].save, ab, g.rules[rp].isdst ? 1 : 0,
                    g.rules[rp].todisstd, g.rules[rp].todisut);
                if (o[3] < 0 && !g.rules[rp].isdst) { o[3] = ty; }
                zicc_addtt(g, ktime, ty);
            }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_outzone_line(g: zicc_g, o: list_i64, sb: list_list_i8, zi: i64, i: i64, cnt: i64) -> i64 !",
    r"""
    // the transitions and types of the zone's line i
    let z = zi + i;
    o[7] = 0;
    let usestart = i > 0 && g.untiltimes[g.zones[z - 1].until] > (-9223372036854775807 - 1);
    let useuntil = i < cnt - 1;
    let stdoff = g.zones[z].stdoff;
    o[8] = stdoff;
    if (useuntil && g.untiltimes[g.zones[z].until] <= (-9223372036854775807 - 1)) { return 0; }
    zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, 0, -1);
    sb[0] = newlist(i8);
    o[9] = usestart ? 1 : 0;
    if (g.z_nrules[z] == 0) {
        o[7] = g.z_save[z];
        sb[0] = zicc_doabbr(g, g.zones[z].format, g.zones[z].format_specifier, stdoff, 0, newlist(i8), g.z_isdst[z],
            o[7], false);
        let ty = zicc_addtype(g, stdoff + o[7], sb[0], g.z_isdst[z] ? 1 : 0, o[1] == 1, o[2] == 1);
        if (o[9] == 1) {
            zicc_addtt(g, o[0], ty);
            o[9] = 0;
        } else {
            o[3] = ty;
        }
    } else {
        zicc_outzone_years(g, o, sb, z, useuntil);
    }
    if (o[9] == 1) {
        let isdst = o[8] != stdoff;
        if (len(sb[0]) == 0) {
            sb[0] = zicc_doabbr(g, g.zones[z].format, g.zones[z].format_specifier, stdoff, 1, newlist(i8), isdst,
                o[7], false);
        }
        zicc_eats(g, g.zones[z].filenum, g.zones[z].linenum, 0, -1);
        if (len(sb[0]) == 0) { fail zicc_cant_determine_abbreviation(zicc_where_of(g)); }
        let ty = zicc_addtype(g, o[8], sb[0], isdst ? 1 : 0, o[1] == 1, o[2] == 1);
        if (o[3] < 0 && !isdst) { o[3] = ty; }
        zicc_addtt(g, o[0], ty);
    }
    if (useuntil) {
        // the next line's start time
        let u = g.zones[z].until;
        o[1] = g.untils[u].todisstd ? 1 : 0;
        o[2] = g.untils[u].todisut ? 1 : 0;
        o[0] = g.untiltimes[u];
        if (o[1] == 0) { o[0] = zicc_oadd(g, o[0], -o[7]); }
        if (o[2] == 0) { o[0] = zicc_oadd(g, o[0], -stdoff); }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_outzone(g: zicc_g, zi: i64, cnt: i64) -> list_i8 !",
    r"""
    // the TZif data of the zone of the lines zi..zi+cnt
    g.n[0] = 0; g.n[1] = 0; g.n[2] = 0;
    let o = newlist(i64);
    for init (let i = 0; i < 11; i = i + 1) { push(o, 0); }
    o[3] = -1;
    o[4] = 1970;
    o[5] = 1970;
    for minmax (let i = 0; i < cnt; i = i + 1) {
        let z = zi + i;
        if (i < cnt - 1) { zicc_updateminmax(o, g.untils[g.zones[z].until].loyear); }
        for rules (let j = 0; j < g.z_nrules[z]; j = j + 1) {
            let r = g.z_rbase[z] + j;
            zicc_updateminmax(o, g.rules[r].loyear);
            if (g.rules[r].hiwasnum) { zicc_updateminmax(o, g.rules[r].hiyear); }
        }
    }
    let res = newlist(list_i8);
    push(res, newlist(i8));
    let compat = zicc_stringzone(g, res, zi, cnt);
    let version = compat < 2013 ? '2' : '3';
    let do_extend = compat < 0;
    if (do_extend) {
        if (o[4] >= (-9223372036854775807 - 1) + 402) { o[4] = o[4] - 402; } else { o[4] = (-9223372036854775807 - 1); }
        if (o[5] <= 9223372036854775807 - 402) { o[5] = o[5] + 402; } else { o[5] = 9223372036854775807; }
    }
    // redundant_time is the minimum (no -R)
    let rmax = (-9223372036854775807 - 1) / (86400 * 365) + 1970 + 1;
    if (o[5] < rmax) { o[5] = rmax; }
    o[6] = o[5];
    // bloat: 1900 through 2038 at least
    if (o[4] > 1900) { o[4] = 1900; }
    if (o[5] < 2038) { o[5] = 2038; }
    let sb = newlist(list_i8);
    push(sb, newlist(i8));
    for lines (let i = 0; i < cnt; i = i + 1) { zicc_outzone_line(g, o, sb, zi, i, cnt); }
    if (o[3] < 0) { o[3] = 0; }
    if (do_extend) {
        // a redundant transition at the end of the 400 years when none is near it
        let tc = g.n[0];
        let hasat = len(g.at_at) > 0;
        let last = 0;
        for latest (let i = 1; i < tc; i = i + 1) { if (g.at_at[i] > g.at_at[last]) { last = i; } }
        if (!hasat || g.at_at[last] < zicc_rpytime(g, 0, 0, 1, 0, 0, o[5] - 1)) {
            zicc_addtt(g, zicc_rpytime(g, 0, 0, 1, 0, 0, o[5] + 1), hasat ? g.at_type[last] : o[3]);
            g.at_dontmerge[g.n[0] - 1] = true;
        }
    }
    return zicc_writezone(g, g.zones[zi].name, res[0], version, o[3]);
    """,
)

zicc_function(
    "zicc_updateminmax(o: list_i64, x: i64) -> i64",
    r"""
    if (o[4] > x) { o[4] = x; }
    if (o[5] < x) { o[5] = x; }
    return 0;
    """,
)

# --- writezone (-b fat) ---

zicc_function(
    "zicc_put(out: list_i8, v: i64, n: i64) -> i64",
    r"""
    // appends the low n bytes of v, big-endian; the value is 0 (a statement)
    for bytes (let k = n - 1; k >= 0; k = k - 1) { push(out, wrap((v >> (8 * k)) & 255, i8)); }
    return 0;
    """,
)

zicc_function(
    "zicc_writezone(g: zicc_g, name: list_i8, tzstr: list_i8, version: i64, defaulttype: i64) -> list_i8 !",
    r"""
    // the TZif data of the transitions and types made (both passes: the 32-bit data and the 64-bit data)
    let tc = g.n[0];
    if (tc > 1) {
        let p = zicc_msort(g, 2, tc);
        let at = newlist(i64);
        let ty = newlist(i64);
        let dm = newlist(bool);
        for perm (let i = 0; i < tc; i = i + 1) {
            push(at, g.at_at[p[i]]); push(ty, g.at_type[p[i]]); push(dm, g.at_dontmerge[p[i]]);
        }
        for back (let i = 0; i < tc; i = i + 1) {
            g.at_at[i] = at[i]; g.at_type[i] = ty[i]; g.at_dontmerge[i] = dm[i];
        }
    }
    // optimize: skip transitions whose local time isn't later, merge those to the same timekeeping
    let toi = 0;
    for from (let fromi = 0; fromi < tc; fromi = fromi + 1) {
        if (toi != 0) {
            let type2 = toi == 1 ? 0 : g.at_type[toi - 2];
            if (g.at_at[fromi] + g.utoffs[g.at_type[toi - 1]] <= g.at_at[toi - 1] + g.utoffs[type2]) {
                if (g.at_type[fromi] == type2) { toi = toi - 1; } else { g.at_type[toi - 1] = g.at_type[fromi]; }
                continue from;
            }
        }
        let a = g.at_type[toi == 0 ? 0 : toi - 1];
        let b = g.at_type[fromi];
        if (toi == 0 || g.at_dontmerge[fromi] || g.utoffs[a] != g.utoffs[b] || g.isdsts[a] != g.isdsts[b]
            || g.desigidx[a] != g.desigidx[b]) {
            g.at_at[toi] = g.at_at[fromi];
            g.at_dontmerge[toi] = g.at_dontmerge[fromi];
            g.at_type[toi] = g.at_type[fromi];
            toi = toi + 1;
        }
    }
    tc = toi;
    g.n[0] = tc;
    let ats = newlist(i64);
    let types = newlist(i64);
    for transfer (let i = 0; i < tc; i = i + 1) { push(ats, g.at_at[i]); push(types, g.at_type[i]); }
    // limitrange to 32 bits (the 64-bit range is everything: no -r)
    let r32default = defaulttype;
    let r32base = 0;
    let r32count = tc;
    while lo (r32count > 0 && ats[r32base] < -2147483648) {
        r32default = types[r32base];
        r32count = r32count - 1;
        r32base = r32base + 1;
    }
    while hi (r32count > 0 && 2147483647 + 1 < ats[r32base + r32count - 1]) { r32count = r32count - 1; }
    zicc_fs_open(g, name);
    let out = newlist(i8);
    zicc_writepass(g, out, ats, types, 1, r32base, r32count, r32default, defaulttype, version);
    zicc_writepass(g, out, ats, types, 2, 0, tc, defaulttype, defaulttype, version);
    push(out, wrap('\n', i8));
    zicc_append(out, tzstr);
    push(out, wrap('\n', i8));
    return out;
    """,
)

zicc_function(
    "zicc_writepass(g: zicc_g, out: list_i8, ats: list_i64, types: list_i64, pass: i64, thistimei: i64, "
    "thistimecnt: i64, rangedefault: i64, r64default: i64, version: i64) -> i64 !",
    r"""
    // appends the header and data block of the pass (1: 32-bit, 2: 64-bit); no -r: locut and hicut are false
    if (pass == 1 && (thistimecnt >> 31 >> 1) != 0) { fail zicc_too_many_transitions(zicc_where_of(g)); }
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
        if (g.isdsts[pretranstype] != 0) { mrudst = pretranstype; } else { mrustd = pretranstype; }
    }
    for mru (let i = thistimei; i < thistimelim; i = i + 1) {
        if (g.isdsts[types[i]] != 0) { mrudst = types[i]; } else { mrustd = types[i]; }
    }
    for hi (let i = old0; i < g.n[1]; i = i + 1) {
        let h = i == old0 ? thisdefaulttype : i == thisdefaulttype ? old0 : i;
        if (!omittype[h]) {
            if (g.isdsts[h] != 0) { hidst = i; } else { histd = i; }
        }
    }
    if (hidst >= 0 && mrudst >= 0 && hidst != mrudst && g.utoffs[hidst] != g.utoffs[mrudst]) {
        g.isdsts[mrudst] = -1;
        let ty = zicc_addtype(g, g.utoffs[mrudst], zicc_chars_str(g.chars, g.desigidx[mrudst]), 1,
            g.ttisstds[mrudst], g.ttisuts[mrudst]);
        g.isdsts[mrudst] = 1;
        omittype[ty] = false;
    }
    if (histd >= 0 && mrustd >= 0 && histd != mrustd && g.utoffs[histd] != g.utoffs[mrustd]) {
        g.isdsts[mrustd] = -1;
        let ty = zicc_addtype(g, g.utoffs[mrustd], zicc_chars_str(g.chars, g.desigidx[mrustd]), 0,
            g.ttisstds[mrustd], g.ttisuts[mrustd]);
        g.isdsts[mrustd] = 0;
        omittype[ty] = false;
    }
    let typecnt = g.n[1];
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
    let cc = newlist(i64);
    push(cc, 0);
    let stdcnt = 0;
    let utcnt = 0;
    for chars (let i = old0; i < typecnt; i = i + 1) {
        if (!omittype[i]) {
            if (g.ttisstds[i]) { stdcnt = thistypecnt; }
            if (g.ttisuts[i]) { utcnt = thistypecnt; }
            zicc_addabbr(g, thischars, cc, 0, zicc_chars_str(g.chars, g.desigidx[i]));
        }
    }
    for ind (let i = old0; i < typecnt; i = i + 1) {
        if (!omittype[i] && indmap[g.desigidx[i]] < 0) {
            indmap[g.desigidx[i]] = zicc_addabbr(g, thischars, cc, 0, zicc_chars_str(g.chars, g.desigidx[i]));
        }
    }
    let thischarcnt = cc[0];
    zicc_append(out, "TZif");
    push(out, wrap(version, i8));
    for reserved (let i = 0; i < 15; i = i + 1) { push(out, 0i8); }
    zicc_put(out, utcnt, 4);
    zicc_put(out, stdcnt, 4);
    zicc_put(out, 0, 4);
    zicc_put(out, (0 <= pretranstype ? 1 : 0) + thistimecnt, 4);
    zicc_put(out, thistypecnt, 4);
    zicc_put(out, thischarcnt, 4);
    let width = pass == 1 ? 4 : 8;
    if (0 <= pretranstype) { zicc_put(out, pass == 1 ? -2147483648 : (-9223372036854775807 - 1), width); }
    for times (let i = thistimei; i < thistimelim; i = i + 1) { zicc_put(out, ats[i], width); }
    if (0 <= pretranstype) { push(out, wrap(typemap[pretranstype], i8)); }
    for ttypes (let i = thistimei; i < thistimelim; i = i + 1) { push(out, wrap(typemap[types[i]], i8)); }
    for ttinfo (let i = old0; i < typecnt; i = i + 1) {
        let h = i == old0 ? thisdefaulttype : i == thisdefaulttype ? old0 : i;
        if (!omittype[h]) {
            zicc_put(out, g.utoffs[h], 4);
            push(out, wrap(g.isdsts[h], i8));
            push(out, wrap(indmap[g.desigidx[h]], i8));
        }
    }
    for abbrs (let i = 0; i < thischarcnt; i = i + 1) { push(out, wrap(thischars[i], i8)); }
    if (stdcnt != 0) {
        for stds (let i = old0; i < typecnt; i = i + 1) { if (!omittype[i]) { push(out, g.ttisstds[i] ? 1i8 : 0i8); } }
    }
    if (utcnt != 0) {
        for uts (let i = old0; i < typecnt; i = i + 1) { if (!omittype[i]) { push(out, g.ttisuts[i] ? 1i8 : 0i8); } }
    }
    return 0;
    """,
)

# --- the output directory (open_outfile, rename_dest, mkdirs, dolink) ---

zicc_function(
    "zicc_fs_file(g: zicc_g, name: list_i8) -> i64",
    r"""
    // the live file `name`, -1 when there is none
    for scan (let i = 0; i < len(g.f_name); i = i + 1) {
        if (g.f_live[i] && zicc_strcmp(g.f_name[i], name) == 0) { return i; }
    }
    return -1;
    """,
)

zicc_function(
    "zicc_fs_isdir(g: zicc_g, name: list_i8) -> bool",
    r"""
    for scan (let i = 0; i < len(g.d_name); i = i + 1) {
        if (zicc_strcmp(g.d_name[i], name) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_fs_resolve(g: zicc_g, name: list_i8) -> i64",
    r"""
    // the lookup of `name`'s parent directories: 0 all exist, 1 one is missing (ENOENT), 2 one is a file (ENOTDIR)
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_ch(name, i) == '/') {
            let prefix = zicc_sub(name, 0, i);
            if (zicc_fs_file(g, prefix) >= 0) { return 2; }
            if (!zicc_fs_isdir(g, prefix)) { return 1; }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_fs_mkdirs(g: zicc_g, name: list_i8) -> i64 !",
    r"""
    // mkdirs of name's ancestors: an existing one is no trouble, one under a file is
    let underfile = false;
    for scan (let i = 0; i < len(name); i = i + 1) {
        if (zicc_ch(name, i) == '/') {
            let prefix = zicc_sub(name, 0, i);
            if (underfile) { fail zicc_cant_create_directory(zicc_where_of(g)); }
            if (zicc_fs_file(g, prefix) >= 0) { underfile = true; }
            else if (!zicc_fs_isdir(g, prefix)) { push(g.d_name, prefix); }
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_fs_open(g: zicc_g, name: list_i8) -> i64 !",
    r"""
    // open_outfile's checks (a parent that is a file); makes the missing parents
    let r = zicc_fs_resolve(g, name);
    if (r == 2) { fail zicc_cant_create; }
    if (r == 1) { zicc_fs_mkdirs(g, name); }
    return 0;
    """,
)

zicc_function(
    "zicc_fs_place(g: zicc_g, name: list_i8, content: i64, islink: bool, target: list_i8) -> i64 !",
    r"""
    // the file `name` (its parents exist) with the content: created, or replacing a file (rename_dest); a
    // directory there fails the rename
    if (zicc_fs_isdir(g, name)) { fail zicc_rename; }
    let f = zicc_fs_file(g, name);
    if (f >= 0) { g.f_live[f] = false; }
    push(g.f_name, name);
    push(g.f_content, content);
    push(g.f_islink, islink);
    push(g.f_target, target);
    push(g.f_live, true);
    return 0;
    """,
)

zicc_function(
    "zicc_dolink(g: zicc_g, target: list_i8, linkname: list_i8) -> i64 !",
    r"""
    // linkat(target, linkname): the target's lookup first, then the link name's
    let made = false;
    loop tries {
        let rt = zicc_fs_resolve(g, target);
        if (rt == 2) { fail zicc_cant_link; }
        let tf = rt == 0 ? zicc_fs_file(g, target) : -1;
        let tdir = rt == 0 && zicc_fs_isdir(g, target);
        let rl = zicc_fs_resolve(g, linkname);
        if ((tf < 0 && !tdir) || rl == 1) {
            // ENOENT: the link name's parents are made once, then it fails
            if (made) { fail zicc_cant_link; }
            zicc_fs_mkdirs(g, linkname);
            made = true;
        } else {
            if (rl == 2) { fail zicc_cant_link; }
            // an existing link name: a temporary link renamed over it
            if (zicc_fs_isdir(g, linkname)) { fail zicc_rename; }
            // a directory can't be hard linked: zic makes a symbolic link
            if (tdir) { fail zicc_link_symbolic; }
            zicc_fs_place(g, linkname, g.f_content[tf], true, target);
            return 0;
        }
    }
    """,
)

# --- links and the whole run ---

zicc_function(
    "zicc_find_link(g: zicc_g, arr: list_i64, from: i64, to: i64, name: list_i8) -> bool",
    r"""
    // a link named `name` among arr[from..to] (zic's bsearch over that sorted range)
    for scan (let i = from; i < to; i = i + 1) {
        if (zicc_strcmp(g.links[arr[i]].linkname, name) == 0) { return true; }
    }
    return false;
    """,
)

zicc_function(
    "zicc_make_links(g: zicc_g) -> i64 !",
    r"""
    let n = len(g.links);
    let p = zicc_msort(g, 1, n);
    // each link superseded by a later one of the same name is ignored
    let arr = newlist(i64);
    for dedup (let i = 0; i < n; i = i + 1) {
        if (i + 1 < n && zicc_strcmp(g.links[p[i]].linkname, g.links[p[i + 1]].linkname) == 0) { continue dedup; }
        push(arr, p[i]);
    }
    let nlinks = len(arr);
    let pass_size = nlinks;
    let j = nlinks;
    let nalinks = nlinks;
    for make (let i = 0; i < nalinks; i = i + 1) {
        let l = arr[i];
        zicc_eats(g, g.links[l].filenum, g.links[l].linenum, 0, -1);
        if (i == j) {
            if (nalinks - i == pass_size) { fail zicc_link_cycle(zicc_where_of(g)); }
            j = nalinks;
            pass_size = nalinks - i;
        }
        if (zicc_strcmp(g.links[l].target, g.links[l].linkname) == 0) { fail zicc_link_self(zicc_where_of(g)); }
        // made unless its target is a link not made yet (then it is copied to the end)
        let target = g.links[l].target;
        if (zicc_find_link(g, arr, i + 1, j, target) || zicc_find_link(g, arr, j, nalinks, target)) {
            push(arr, l);
            nalinks = nalinks + 1;
        } else {
            zicc_dolink(g, g.links[l].target, g.links[l].linkname);
        }
    }
    return 0;
    """,
)

zicc_function(
    "zicc_run(g: zicc_g, files: list_text) -> list_zicc_output !",
    r"""
    for init (let i = 0; i < 256; i = i + 1) {
        push(g.utoffs, 0); push(g.isdsts, 0); push(g.desigidx, 0); push(g.ttisstds, false); push(g.ttisuts, false);
        push(g.chars, 0);
    }
    for init2 (let i = 0; i < 6; i = i + 1) { push(g.n, 0); }
    for init3 (let i = 0; i < 4; i = i + 1) { push(g.loc, 0); }
    for read (let k = 0; k < len(files); k = k + 1) { zicc_infile(g, files[k], k + 1); }
    zicc_associate(g);
    let nz = len(g.zones);
    let j = 0;
    for zones (let i = 0; i < nz; i = j) {
        j = i + 1;
        while cont (j < nz && !g.zones[j].hasname) { j = j + 1; }
        let content = zicc_outzone(g, i, j - i);
        push(g.contents, content);
        zicc_fs_place(g, g.zones[i].name, len(g.contents) - 1, false, newlist(i8));
    }
    zicc_make_links(g);
    // the live files by name (dead ones are skipped)
    let sorted = zicc_msort(g, 3, len(g.f_name));
    let out = newlist(zicc_output);
    for emit (let i = 0; i < len(sorted); i = i + 1) {
        let f = sorted[i];
        if (!g.f_live[f]) { continue emit; }
        push(out, zicc_output{
            name: zicc_list_text(g.f_name[f]),
            tzif: zicc_list_bytes(g.contents[g.f_content[f]]),
            link: g.f_islink[f] ? some(option_text, zicc_list_text(g.f_target[f])) : none(option_text),
        });
    }
    return out;
    """,
)

zicc_function(
    "zic_compile(files: list_text) -> list_zicc_output !",
    r"""
    // `zic -b fat` of the source files: the output files (TZif data, a link's target) sorted by name
    return zicc_run(zicc_g{
        loc: newlist(i64), n: newlist(i64), rules: newlist(zicc_rule), r_todo: newlist(bool), r_temp: newlist(i64),
        zones: newlist(zicc_zone), untils: newlist(zicc_rule), untiltimes: newlist(i64), z_rbase: newlist(i64),
        z_nrules: newlist(i64), z_save: newlist(i64), z_isdst: newlist(bool), links: newlist(zicc_link),
        at_at: newlist(i64), at_type: newlist(i64), at_dontmerge: newlist(bool), utoffs: newlist(i64),
        isdsts: newlist(i64), desigidx: newlist(i64), ttisstds: newlist(bool), ttisuts: newlist(bool),
        chars: newlist(i64), f_name: newlist(list_i8), f_content: newlist(i64), f_islink: newlist(bool),
        f_target: newlist(list_i8), f_live: newlist(bool), contents: newlist(list_i8), d_name: newlist(list_i8),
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
            {"file": int(match.group(1)), "line": int(match.group(2)), "rfile": rule_file, "rline": rule_line},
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
