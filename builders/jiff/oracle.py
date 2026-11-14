"""The oracle: every case (cases.py) evaluated by the real crates (jiff 0.2.38, jiff-core 0.1.2), written as the
expected results (expected.json, in case order; checks.py says their shape).

    python3 -m builders.jiff.oracle DIR [--check]

writes a cargo project into DIR (on disk: it builds there, offline, from the cargo registry), runs it and writes
expected.json; `--check` exits 1 if expected.json differs instead. The program prints one line per case: the value
(`v <json>`), or the error's text (`e <text>`), which `error_of` maps to the error union's variant.

An area whose oracle is no Rust crate defines `oracle_python(cases, directory)` instead (zic_compiler.py: the
reference zic): it evaluates the area's cases (working in DIR) and returns their expected values in order and the
generated files it also derives ({path: text}, written or, with `--check`, compared as expected.json is)."""

import argparse
import json
import pathlib
import re
import subprocess
import sys

from . import spec
from . import (
    fmt_friendly_parse,
    fmt_rfc2822,
    fmt_temporal,
    fmt_temporal_parse,
    fmt_util,
    fmt_strtime,
    fmt_strtime_parse,
    posix,
    relative,
    round as round_,
    span,
    tz,
    tzdb,
    tzif,
    unsigned_duration,
    zic,
    zoned,
    zoned_arith,
    zoned_relative,
)  # noqa: E402  (after spec, which imports the areas in order)
from .cases import CASES

EXPECTED = pathlib.Path(__file__).resolve().parent / "expected.json"

CARGO_TOML = """[package]
name = "jiff-oracle"
version = "0.1.0"
edition = "2021"

[dependencies]
jiff = { version = "=0.2.38", default-features = false, features = ["std", "alloc", "tzdb-bundle-always", "tz-system"] }
jiff-core = { version = "=0.1.2", default-features = false, features = ["std"] }
"""

# The Rust expression of each function over the case's arguments `a0`, `a1`, ... (str.format fields: a struct
# argument's fields by name, `{a0[year]}`, and its Rust value by the area's ORACLE_ARGS prefix, `{D0}`: a template
# over the struct's fields, or a function of the argument's JSON value giving the Rust value).
FNS = {name: expr for area in spec.AREAS for name, expr in getattr(area, "ORACLE", {}).items()}
STRUCT_ARGS = {name: arg for area in spec.AREAS for name, arg in getattr(area, "ORACLE_ARGS", {}).items()}
# one Rust rendering per type: an area renders a type no other area does
assert len(STRUCT_ARGS) == sum(len(getattr(area, "ORACLE_ARGS", {})) for area in spec.AREAS), "ORACLE_ARGS overlap"
ENUM_ARGS = {name: arg for area in spec.AREAS for name, arg in getattr(area, "ORACLE_ENUM_ARGS", {}).items()}
assert len(ENUM_ARGS) == sum(
    len(getattr(area, "ORACLE_ENUM_ARGS", {})) for area in spec.AREAS
), "ORACLE_ENUM_ARGS overlap"

PRELUDE = """use std::fmt::Display;

trait Out {
    fn out(&self) -> String;
}

macro_rules! out_int {
    ($($t:ty),*) => { $(impl Out for $t { fn out(&self) -> String { self.to_string() } })* };
}
out_int!(i8, i16, i32, i64, i128, bool);

impl Out for f64 {
    fn out(&self) -> String {
        format!("{:?}", self)
    }
}

impl<T: Out> Out for Option<T> {
    fn out(&self) -> String {
        match self {
            Some(v) => format!("{{\\"some\\":{}}}", v.out()),
            None => "{\\"none\\":null}".to_string(),
        }
    }
}

{OUTS}
fn value<T: Out>(v: T) {
    println!("v {}", v.out());
}

fn result<T: Out, E: Display>(r: Result<T, E>) {
    match r {
        Ok(v) => println!("v {}", v.out()),
        Err(e) => println!("e {}", e.to_string().replace('\\n', "\\\\n")),
    }
}

fn main() {
"""


def rust_str(text):
    """The Rust string literal of `text`."""
    out = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 0x20:
            out.append("\\u{%x}" % ord(ch))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _rust_args(f, args):
    """The template fields of a case's arguments (a printer's case has none for its sink)."""
    fields = {}
    params = [(n, ty) for n, ty in f.params if ty != "sink"]
    assert len(params) == len(args), (f.name, args)
    for i, ((_, ty), arg) in enumerate(zip(params, args)):
        # a bool as Rust's literal, a text as a string literal
        if ty == "bool":
            fields["a" + str(i)] = "true" if arg else "false"
        elif ty == "text":
            fields["a" + str(i)] = rust_str(arg)
        else:
            fields["a" + str(i)] = arg
        if ty in STRUCT_ARGS:
            prefix, template = STRUCT_ARGS[ty]
            fields[prefix + str(i)] = template(arg) if callable(template) else template.format(**arg)
        if ty in ENUM_ARGS:
            prefix, names = ENUM_ARGS[ty]
            fields[prefix + str(i)] = names[arg]
    return fields


def _python_area(c):
    """The area module of the case `c` if its oracle is Python's (`oracle_python`), else None."""
    area = [a for a in spec.AREAS if a.__name__.rsplit(".", 1)[1] == spec.area_of(spec.fn_named(c.fn))][0]
    return area if hasattr(area, "oracle_python") else None


def _rust_cases():
    return [c for c in CASES if _python_area(c) is None]


def main_rs():
    lines = [PRELUDE.replace("{OUTS}", "".join(getattr(area, "ORACLE_OUT", "") for area in spec.AREAS))]
    for c in _rust_cases():
        f = spec.fn_named(c.fn)
        expr = FNS[c.fn]
        lines.append("    " + ("result" if f.fallible else "value") + "(" + expr.format(**_rust_args(f, c.args)) + ");")
    lines.append("}")
    return "\n".join(lines) + "\n"


_BOUNDS_RE = re.compile(r"parameter '([^']*)' is not in the required range of (-?\d+)\.\.=(-?\d+)")
_INVALID_DAY_RE = re.compile(r"parameter 'day' for `(-?\d+)-(\d+)` is invalid")
_TIME_WITH_RE = re.compile(r"cannot set both `TimeWith::(millisecond|microsecond|nanosecond)` and `TimeWith::subsec")
_INVALID_DOY_RE = re.compile(r"number of days for `(-?\d+)` is invalid")
_CONVERT_DT_RE = re.compile(r"converting datetime with time zone offset `([^`]*)` to timestamp overflowed")
# jiff's context errors (their text leads the chain, before any bounds error they wrap), by their text
_CONTEXT_ERRORS = [
    ("jiff-port: signed duration overflow", "signed_duration_overflow"),
    ("adding duration overflowed timestamp", "timestamp_overflow_add_duration"),
    ("unsigned duration exceeds Jiff's limits", "duration_range_unsigned"),
    ("adding signed duration to time zone offset overflowed", "offset_overflow_add_signed_duration"),
    ("signed duration overflows time zone offset", "offset_overflow_signed_duration"),
    ("could not convert non-finite floating point seconds", "signed_duration_convert_non_finite"),
    ("parameter 'floating point seconds' is not in the required range", "signed_duration_float_out_of_range"),
]


def _offset_of(text):
    """The `offset` struct of an offset as jiff displays it (`+00`, `-05`, `+05:30`, `-25:59:59`)."""
    sign = -1 if text[0] == "-" else 1
    parts = [int(p) for p in text[1:].split(":")] + [0, 0]
    return {"seconds": sign * (parts[0] * 3600 + parts[1] * 60 + parts[2])}


def error_of(text):
    """The `[variant, payload]` of jiff's error text (an area's own `oracle_error` first: zoned.py, whose time zone
    context wraps the others'; fmt_rfc2822.py, whose parse contexts wrap others' errors; tzif.py, whose footer errors
    wrap posix.py's; relative.py, whose context chains wrap errors round.py's and span.py's patterns match; then
    round.py, span.py, posix.py, zic.py, tz.py, tzdb.py)."""
    for area in [
        unsigned_duration,
        fmt_friendly_parse,
        fmt_strtime_parse,
        fmt_temporal_parse,
        fmt_util,
        fmt_strtime,
        fmt_rfc2822,
        fmt_temporal,
        zoned,
        zoned_arith,
        zoned_relative,
        tzif,
        relative,
        round_,
        span,
        posix,
        zic,
        tz,
        tzdb,
    ]:
        found = area.oracle_error(text)
        if found is not None:
            return found
    m = _CONVERT_DT_RE.match(text)
    if m:
        return ["offset_convert_datetime_to_timestamp", _offset_of(m.group(1))]
    # an area's own error texts by prefix (`ORACLE_ERRORS`: system.py)
    for prefix, variant in _CONTEXT_ERRORS + [x for area in spec.AREAS for x in getattr(area, "ORACLE_ERRORS", [])]:
        if text.startswith(prefix):
            return [variant, None]
    m = _INVALID_DAY_RE.search(text)
    if m:
        return ["date_invalid_day", {"year": int(m.group(1)), "month": int(m.group(2))}]
    m = _INVALID_DOY_RE.search(text)
    if m:
        return ["date_invalid_day_of_year", int(m.group(1))]
    m = _TIME_WITH_RE.search(text)
    if m:
        return ["time_with_" + m.group(1), None]
    if "parameter 'Unix timestamp nanoseconds'" in text:
        return ["unix_epoch_nanoseconds", None]
    m = _BOUNDS_RE.search(text)
    if m:
        what, lo, hi = m.group(1), int(m.group(2)), int(m.group(3))
        found = [b for b in spec.BOUNDS if (b.what, b.min, b.max) == (what, lo, hi)]
        assert len(found) == 1, (text, found)
        return ["bounds", spec.bound_id(found[0].name)]
    raise ValueError("oracle: unknown error text: " + text)


def expected(output):
    """The expected values of the Rust-evaluated cases (`_rust_cases`), from the program's output."""
    out = []
    # one line per case (`\n` only: an error text may hold another line break, a `\x0b` of a time zone name)
    lines = output.rstrip("\n").split("\n")
    cases = _rust_cases()
    assert len(lines) == len(cases), (len(lines), len(cases))
    for c, line in zip(cases, lines):
        kind, text = line.split(" ", 1)
        f = spec.fn_named(c.fn)
        if kind == "v":
            value = json.loads(text)
            out.append({"ok": value} if f.fallible else value)
        else:
            assert f.fallible, (c, text)
            out.append({"err": error_of(text)})
    return out


def run(directory):
    d = pathlib.Path(directory)
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "Cargo.toml").write_text(CARGO_TOML)
    (d / "src" / "main.rs").write_text(main_rs())
    env_target = str(d / "target")
    done = subprocess.run(
        ["cargo", "run", "--offline", "-q"],
        cwd=d,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "CARGO_TARGET_DIR": env_target},
    )
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise SystemExit("oracle: cargo failed")
    rust = iter(expected(done.stdout))
    # the Python-evaluated areas' cases, by area, then every case's value in case order
    python, files = {}, {}
    for area in spec.AREAS:
        if hasattr(area, "oracle_python"):
            values, extra = area.oracle_python([c for c in CASES if _python_area(c) is area], d)
            python[area] = iter(values)
            files.update(extra)
    out = [next(python[_python_area(c)]) if _python_area(c) is not None else next(rust) for c in CASES]
    assert next(rust, None) is None and all(next(v, None) is None for v in python.values())
    return out, files


def main():
    parser = argparse.ArgumentParser(prog="builders.jiff.oracle")
    parser.add_argument("dir")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    values, files = run(args.dir)
    files = {EXPECTED: json.dumps(values, indent=0) + "\n", **{pathlib.Path(k): v for k, v in files.items()}}
    if args.check:
        differs = [path for path, text in files.items() if not path.exists() or path.read_text() != text]
        for path in differs:
            print("differs: " + str(path), file=sys.stderr)
        if differs:
            sys.exit(1)
        return
    for path, text in files.items():
        path.write_text(text)


if __name__ == "__main__":
    main()


def load():
    """The expected results, in case order."""
    return json.loads(EXPECTED.read_text())
