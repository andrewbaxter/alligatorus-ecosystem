"""The jiff port's declarations, belonging to no target: its value types (structs of the abstract prims), its error
union, the result unions of its fallible functions, and its functions (signature, failure, callees, body). The core
(core.py, the jiff-core-<area>.atz modules) and every kit derive from these.

A type reference (`ty`) is a prim name (`PRIMS`), a struct name, an enum name or an option of one
(`option(ty)`). A fallible function returns its result union `r_<ret>`: `ok` with the value, `err` with an
`error`.

Bodies live in the area modules (`AREAS`, imported in definition order), which register their structs, enums, errors
and functions with `struct`, `enum`, `error` and `fn`, and hold their test cases and oracle templates (cases.py,
oracle.py). A body generator takes the body context (core.Ctx) and yields the function body: a sequence of
statements that returns (`c.ret`, `c.fail`). Its cases form a test root per target (`area_of`, table.py)."""

import sys
from collections import namedtuple

# The abstract prims every kit maps to a type of its target.
PRIMS = ["i8", "i16", "i32", "i64", "i128", "f64", "bool"]

# The kit types (docs/jiff.md, Text): opaque to the core, each kit's own. `text` is a run of UTF-8 bytes the core
# reads (`text_len`, `text_byte`, `text_sub`); `sink` is a byte output the core appends to (`sink_push`, `sink_len`);
# `bytes` is a run of binary data the core reads (`bytes_len`, `bytes_byte`, `bytes_text`: tzif.py), the target's own
# byte array in the public API too (no conversion: wat/llvm `str`, js `Uint8Array`, dynamic `list(byte)`).
# A kit's public API takes and returns its target's string type where a function's own parameter or result is a
# `text` (a `text` inside a struct is the kit's own representation), and a function with a `sink` parameter (a
# printer) returns the text it printed.
KIT_TYPES = ["text", "sink", "bytes"]

# The representations of `i128` (target-specific: `kit.REPR` names a kit's): `native`, the target's own 128-bit
# integer, whose operators work (llvm `i128`, js `bigint`); `limbs`, two i64 limbs (struct `i128_limbs`), where the
# target has none (wat, dynamic). A function over i128 values (int128.py) has a body per representation.
REPRS = ["native", "limbs"]

# `repr`: the i128 representation the struct belongs to (only that representation's kits declare it), or None.
Struct = namedtuple("Struct", ["name", "fields", "repr"])
# `payload`: a type reference, or None (no payload).
Variant = namedtuple("Variant", ["name", "payload"])
# `params`: (name, ty); `ret`: ty; `fallible`: returns `r_<ret>`; `calls`: callee names; `gen(c)`: the body, or
# {repr: gen} for a function with a body per i128 representation (`repr_fn`), or None for a kit function
# (`kit_fn`: every kit writes its own body).
Fn = namedtuple("Fn", ["name", "params", "ret", "fallible", "calls", "gen"])
# A test case: a function and its arguments (JSON values of its parameters' types: an int, a bool, an object of a
# struct's fields).
Case = namedtuple("Case", ["fn", "args"])

# The test fixtures, {name: bytes}: a case's argument of a `bytes` parameter names one (checks.py), and a test root
# makes each fixture it uses once (roots.py), so data kilobytes long isn't repeated per case.
FIXTURES = {}


def fixture(name, data):
    """Registers the fixture `name` (an identifier) holding the bytes `data` (at least one byte)."""
    assert name not in FIXTURES and name.isidentifier() and len(data) > 0, name
    FIXTURES[name] = bytes(data)
    return name


STRUCTS = []
# (name, [variant]): a Rust enum without payloads, a union of payload-less variants on every target.
# `variants`: the variant names in order; `payloads`: {variant: payload ty or None} (a Rust enum's variants may carry
# a value: a union with payloads).
Enum = namedtuple("Enum", ["name", "variants", "payloads"])
ENUMS = []
FNS = []


def struct(name, *fields, repr=None):
    assert repr is None or repr in REPRS, repr
    STRUCTS.append(Struct(name, list(fields), repr))
    return name


def structs_for(repr):
    """The structs a kit of the i128 representation `repr` declares."""
    return [s for s in STRUCTS if s.repr is None or s.repr == repr]


def enum(name, *variants):
    """Registers the enum `name`: each variant a name, or (name, payload ty) for one carrying a value."""
    names = [v if isinstance(v, str) else v[0] for v in variants]
    payloads = {v if isinstance(v, str) else v[0]: None if isinstance(v, str) else v[1] for v in variants}
    ENUMS.append(Enum(name, names, payloads))
    return name


# The value types of the option types (`option(ty)`: the type reference `option_<ty>`), the targets' own options.
OPTIONS = []

OPTION_PREFIX = "option_"


def option(ty):
    """The type reference of an option of `ty` (a prim, struct or enum), registered on first use."""
    assert not is_option(ty), ty
    if ty not in OPTIONS:
        OPTIONS.append(ty)
    return OPTION_PREFIX + ty


def is_option(ty):
    return ty.startswith(OPTION_PREFIX) and ty[len(OPTION_PREFIX) :] in OPTIONS


def option_inner(ty):
    assert is_option(ty), ty
    return ty[len(OPTION_PREFIX) :]


def is_enum(ty):
    return ty in [n.name for n in ENUMS]


def enum_named(name):
    (n,) = [n for n in ENUMS if n.name == name]
    return n


# {function name: the area registering it}
AREA_OF = {}


def _registering_area():
    """The area module whose top level is running (the module importing as the function registers: a helper of
    another area's module may make the registration)."""
    frame = sys._getframe(1)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if frame.f_code.co_name == "<module>" and name.startswith(__package__ + ".") and name != __name__:
            return name.rsplit(".", 1)[1]
        frame = frame.f_back
    raise AssertionError("a function registered outside an area module's import")


def repr_fn(name, params, ret, gens, calls=()):
    """Registers the function `name` with a body per i128 representation (`gens`: {repr: gen})."""
    assert sorted(gens) == sorted(REPRS), name
    assert all(f.name != name for f in FNS), name
    FNS.append(Fn(name, list(params), ret, False, list(calls), dict(gens)))
    AREA_OF[name] = _registering_area()


def kit_fn(name, params, ret):
    """Registers the kit function `name` (over the kit types, KIT_TYPES): no core body, each kit writes its own."""
    assert all(f.name != name for f in FNS), name
    FNS.append(Fn(name, list(params), ret, False, [], None))
    AREA_OF[name] = _registering_area()


def is_kit_fn(f):
    return f.gen is None


def is_kit_type(ty):
    return ty in KIT_TYPES


def is_printer(f):
    """A function printing to a `sink` parameter (its public form returns the text it printed)."""
    return any(ty == "sink" for _, ty in f.params)


def gens_of(f):
    """{repr: gen} of the function `f`: one body for every representation, or its own per representation."""
    return f.gen if isinstance(f.gen, dict) else {repr: f.gen for repr in REPRS}


def fn(name, params, ret, fallible=False, calls=()):
    """Registers the decorated body generator as the function `name`."""

    def register(gen):
        assert all(f.name != name for f in FNS), name
        FNS.append(Fn(name, list(params), ret, fallible, list(calls), gen))
        AREA_OF[name] = _registering_area()
        return gen

    return register


# --- bounds: jiff-core's `define_bounds!` table (bounds.rs), (name, prim, min, max) ---

NANOS_PER_SEC = 1_000_000_000
SECS_PER_MIN = 60
SECS_PER_HOUR = 3600
SECS_PER_CIVIL_DAY = 86400
SECS_PER_CIVIL_WEEK = 7 * SECS_PER_CIVIL_DAY
NANOS_PER_CIVIL_DAY = SECS_PER_CIVIL_DAY * NANOS_PER_SEC
NANOS_PER_MICRO = 1000
MICROS_PER_MILLI = 1000
MILLIS_PER_SEC = 1000

I32_MIN = -(2**31)
I32_MAX = 2**31 - 1
I64_MIN = -(2**63)
I64_MAX = 2**63 - 1

YEAR_MIN = -9999
YEAR_MAX = 9999
OFFSET_TOTAL_SECONDS_MAX = 25 * SECS_PER_HOUR + 59 * 60 + 59
UNIX_EPOCH_SECONDS_MIN = -377705116800 + OFFSET_TOTAL_SECONDS_MAX
UNIX_EPOCH_SECONDS_MAX = 253402300799 - OFFSET_TOTAL_SECONDS_MAX


def _next_multiple_of(n, m):
    return -(-n // m) * m


DELTA_SECONDS_MAX = _next_multiple_of(
    (UNIX_EPOCH_SECONDS_MAX - UNIX_EPOCH_SECONDS_MIN + 1) + OFFSET_TOTAL_SECONDS_MAX + SECS_PER_CIVIL_DAY,
    SECS_PER_CIVIL_DAY,
)
SPAN_MINUTES_MAX = DELTA_SECONDS_MAX // SECS_PER_MIN
SPAN_HOURS_MAX = SPAN_MINUTES_MAX // 60
SPAN_DAYS_MAX = SPAN_HOURS_MAX // 24
UNIX_EPOCH_MILLIS_MIN = UNIX_EPOCH_SECONDS_MIN * MILLIS_PER_SEC
UNIX_EPOCH_MILLIS_MAX = UNIX_EPOCH_SECONDS_MAX * MILLIS_PER_SEC

# `what`: the quantity as jiff's error messages name it.
Bound = namedtuple("Bound", ["name", "prim", "min", "max", "what"])

BOUNDS = [
    Bound("civil_day_nanosecond", "i64", 0, NANOS_PER_CIVIL_DAY - 1, "nanoseconds (in one civil day)"),
    Bound("civil_day_second", "i32", 0, SECS_PER_CIVIL_DAY - 1, "seconds (in one civil day)"),
    Bound("day", "i8", 1, 31, "day"),
    Bound("day_of_year", "i16", 1, 366, "day-of-year"),
    Bound("day_of_year_no_leap", "i16", 1, 365, "day-of-year (skipping Feb 29)"),
    Bound("delta_seconds", "i64", -DELTA_SECONDS_MAX, DELTA_SECONDS_MAX, "seconds"),
    Bound("hour", "i8", 0, 23, "hour"),
    Bound("iso_week", "i8", 1, 53, "iso-week"),
    Bound("iso_year", "i16", YEAR_MIN, YEAR_MAX, "iso-year"),
    Bound("microsecond", "i16", 0, 999, "microsecond"),
    Bound("millisecond", "i16", 0, 999, "millisecond"),
    Bound("minute", "i8", 0, 59, "minute"),
    Bound("month", "i8", 1, 12, "month"),
    Bound("nanosecond", "i16", 0, 999, "nanosecond"),
    Bound(
        "nth_weekday",
        "i32",
        -(DELTA_SECONDS_MAX // SECS_PER_CIVIL_WEEK),
        DELTA_SECONDS_MAX // SECS_PER_CIVIL_WEEK,
        "nth weekday",
    ),
    Bound("nth_weekday_of_month", "i8", -5, 5, "nth weekday of month"),
    Bound("offset_hours", "i8", -25, 25, "time zone offset hours"),
    Bound("offset_minutes", "i8", -59, 59, "time zone offset minutes"),
    Bound("offset_seconds", "i8", -59, 59, "time zone offset seconds"),
    Bound(
        "offset_total_seconds",
        "i32",
        -OFFSET_TOTAL_SECONDS_MAX,
        OFFSET_TOTAL_SECONDS_MAX,
        "time zone offset total seconds",
    ),
    Bound("second", "i8", 0, 59, "second"),
    Bound("subsec_nanosecond", "i32", 0, NANOS_PER_SEC - 1, "subsecond nanosecond"),
    Bound("signed_subsec_nanosecond", "i32", -(NANOS_PER_SEC - 1), NANOS_PER_SEC - 1, "subsecond nanosecond"),
    Bound("timestamp_arithmetic_nanosecond", "i32", I32_MIN, I32_MAX, "nanosecond"),
    Bound(
        "unix_epoch_days",
        "i32",
        (UNIX_EPOCH_SECONDS_MIN - OFFSET_TOTAL_SECONDS_MAX) // SECS_PER_CIVIL_DAY,
        (UNIX_EPOCH_SECONDS_MAX + OFFSET_TOTAL_SECONDS_MAX) // SECS_PER_CIVIL_DAY,
        "Unix epoch days",
    ),
    Bound(
        "unix_epoch_milliseconds", "i64", UNIX_EPOCH_MILLIS_MIN, UNIX_EPOCH_MILLIS_MAX, "Unix timestamp milliseconds"
    ),
    Bound(
        "unix_epoch_microseconds",
        "i64",
        UNIX_EPOCH_MILLIS_MIN * MICROS_PER_MILLI,
        UNIX_EPOCH_MILLIS_MAX * MICROS_PER_MILLI,
        "Unix timestamp microseconds",
    ),
    Bound("unix_epoch_seconds", "i64", UNIX_EPOCH_SECONDS_MIN, UNIX_EPOCH_SECONDS_MAX, "Unix timestamp seconds"),
    Bound("weekday_monday_zero", "i8", 0, 6, "weekday (Monday 0-indexed)"),
    Bound("weekday_monday_one", "i8", 1, 7, "weekday (Monday 1-indexed)"),
    Bound("weekday_sunday_zero", "i8", 0, 6, "weekday (Sunday 0-indexed)"),
    Bound("weekday_sunday_one", "i8", 1, 7, "weekday (Sunday 1-indexed)"),
    Bound("year", "i16", YEAR_MIN, YEAR_MAX, "year"),
    Bound("year_ce", "i16", 1, YEAR_MAX, "CE year"),
    Bound("year_bce", "i16", 1, YEAR_MAX + 1, "BCE year"),
    # jiff's own bounds (util/b.rs) of a span's units, of its multiple and of a signed duration's seconds; a span's
    # seconds are `delta_seconds`
    Bound("span_years", "i16", -(2 * YEAR_MAX), 2 * YEAR_MAX, "years"),
    Bound("span_months", "i32", -(2 * YEAR_MAX * 12), 2 * YEAR_MAX * 12, "months"),
    Bound("span_weeks", "i32", -(SPAN_DAYS_MAX // 7), SPAN_DAYS_MAX // 7, "weeks"),
    Bound("span_days", "i32", -SPAN_DAYS_MAX, SPAN_DAYS_MAX, "days"),
    Bound("span_hours", "i32", -SPAN_HOURS_MAX, SPAN_HOURS_MAX, "hours"),
    Bound("span_minutes", "i64", -SPAN_MINUTES_MAX, SPAN_MINUTES_MAX, "minutes"),
    Bound("span_milliseconds", "i64", -DELTA_SECONDS_MAX * 1000, DELTA_SECONDS_MAX * 1000, "milliseconds"),
    Bound("span_microseconds", "i64", -DELTA_SECONDS_MAX * 10**6, DELTA_SECONDS_MAX * 10**6, "microseconds"),
    Bound("span_nanoseconds", "i64", I64_MIN + 1, I64_MAX, "nanoseconds"),
    Bound("span_multiple", "i64", I64_MIN + 1, I64_MAX, "span multiple"),
    Bound("signed_duration_seconds", "i64", I64_MIN, I64_MAX, "signed duration seconds"),
]

BOUND = {b.name: b for b in BOUNDS}


def bound_id(name):
    """The `bounds` error's payload naming the bound `name`: its index in `BOUNDS`."""
    return [b.name for b in BOUNDS].index(name)


# --- the error union ---

struct("date_ym", ("year", "i16"), ("month", "i8"))

ERROR = []


def error(name, payload=None):
    """Registers the error union's variant `name` (an area module's own errors, in definition order)."""
    assert all(v.name != name for v in ERROR), name
    ERROR.append(Variant(name, payload))


# a quantity outside its bound; the payload is the bound (`bound_id`)
error("bounds", "i8")
# a day past the end of the month
error("date_invalid_day", "date_ym")
# a day of year past the end of the year (the year)
error("date_invalid_day_of_year", "i16")
# Unix timestamp nanoseconds out of range
error("unix_epoch_nanoseconds")


def results():
    """The result unions' value types: one per distinct return type of a fallible function, in definition order."""
    out = []
    for f in FNS:
        if f.fallible and f.ret not in out:
            out.append(f.ret)
    return out


def result_name(ty):
    return "r_" + ty


def area_of(f):
    """The area (`civil`, `time`, ...) whose import registered the function `f`: its cases form that area's test
    roots."""
    return AREA_OF[f.name]


def fn_named(name):
    (f,) = [f for f in FNS if f.name == name]
    return f


def is_prim(ty):
    return ty in PRIMS


def struct_named(name):
    (s,) = [s for s in STRUCTS if s.name == name]
    return s


def types_used():
    """Every type reference a declaration uses, checked against the declared structs."""
    refs = [ty for s in STRUCTS for _, ty in s.fields]
    refs += [v.payload for v in ERROR if v.payload is not None]
    refs += [ty for n in ENUMS for ty in n.payloads.values() if ty is not None]
    refs += [ty for f in FNS for _, ty in f.params] + [f.ret for f in FNS]
    for ty in refs:
        inner = option_inner(ty) if is_option(ty) else ty
        assert is_prim(inner) or is_kit_type(inner) or is_enum(inner) or inner in [s.name for s in STRUCTS], ty
    return refs


# The area modules, in definition order (each registers its declarations when imported).
from . import (  # noqa: E402
    int128,
    text,
    civil,
    time,
    duration,
    offset,
    timestamp,
    round,
    span,
    relative,
    posix,
    tzif,
    zic,
    tz,
)

AREAS = [int128, text, civil, time, duration, offset, timestamp, round, span, relative, posix, tzif, zic, tz]

from . import table  # noqa: E402

assert [a.__name__.rsplit(".", 1)[1] for a in AREAS] == table.AREAS
# every part of an area's test roots within its size (the roots group cases by their function's area)
for _name, _parts in table.PARTS.items():
    _n = sum(1 for _a in AREAS for c in _a.CASES if AREA_OF[c.fn] == _name)
    assert -(-_n // _parts) <= table.PART_CASES, (_name, _n, "cases: raise table.PARTS")

types_used()
# one export namespace: every struct, enum and function name (and the unions'), each once
_names = (
    [s.name for s in STRUCTS]
    + [n.name for n in ENUMS]
    + [f.name for f in FNS]
    + ["e"]
    + [result_name(t) for t in results()]
)
assert len(_names) == len(set(_names)), sorted({n for n in _names if _names.count(n) > 1})
for _f in FNS:
    for _callee in _f.calls:
        fn_named(_callee)
    # a sink is only ever a parameter
    assert all(ty != "sink" for ty in [_f.ret] + [t for s in STRUCTS for _, t in s.fields]), _f.name
    # a printer returns the sink's length (an i64) and can't fail: its public form returns the printed text
    assert not is_printer(_f) or (_f.ret == "i64" and not _f.fallible), _f.name
    # a fallible function's result union holds no text (its public form would need a result union of the string)
    assert not (_f.fallible and _f.ret == "text"), _f.name
