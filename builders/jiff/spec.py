"""The jiff port's declarations, belonging to no target: its value types (structs of the abstract prims), its error
union, the result unions of its fallible functions, and its functions (signature, failure, callees, body). The core
(core.py, the jiff-core-<area>.atz modules) and every kit derive from these.

A type reference (`ty`) is a prim name (`PRIMS`), a struct name, an enum name or an option of one
(`option(ty)`), or, in a dynamic-only area, a list of one (`list_(ty)`). A fallible function returns its result
union `r_<ret>`: `ok` with the value, `err` with an `error`.

Bodies live in the area modules (`AREAS`, imported in definition order), which register their structs, enums, errors
and functions with `struct`, `enum`, `error` and `fn`, and hold their test cases and oracle templates (cases.py,
oracle.py). A body generator takes the body context (core.Ctx) and yields the function body: a sequence of
statements that returns (`c.ret`, `c.fail`). Its cases form a test root per target (`area_of`, table.py).

Kits (`KITS`): an area module's `KITS` names the kits that build its functions (every kit when absent). An area
whose `KITS` is `["dynamic"]` is dynamic-only: its functions run where the compiler does (zic's compilation of the
time zone database, whose output the other kits embed as data), only the dynamic kit stages them and only its test
roots are made, and only there may a type reference be a list (`list_(ty)`: dynamic `types.list`; Ctx's `list_*`
ops). What such an area registers (structs, enums, errors, options and lists first used there) belongs to its kits
alone (`fns_for`, `structs_for`, `enums_for`, `errors_for`, `options_for`, `results_for`, `lists_for`); a function
or declaration of another area reaching one is rejected (the closure checks at the end), never skipped."""

import calendar
import functools
import hashlib
import importlib
import sys
import time as pytime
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
KIT_TYPES = ["text", "sink", "bytes", "tzdb", "text_buf", "bytes_buf"]

# The owned kit types (docs/jiff.md, Ownership): `text_buf` and `bytes_buf` own a copy of a text's or binary data's
# bytes (jiff's `String`/`Vec<u8>`: llvm `vec(u8)`, dropped with its owner), made by `text_buf_of`/`bytes_buf_of` and
# read through the views `text_buf_text`/`bytes_buf_bytes` of a borrow of one (valid while the buffer lives). Where
# memory is managed (dynamic, js) a buffer is the text or bytes itself and both functions are the identity.
BUF_TYPES = ["text_buf", "bytes_buf"]

# The representations of `i128` (target-specific: `kit.REPR` names a kit's): `native`, the target's own 128-bit
# integer, whose operators work (llvm `i128`, js `bigint`); `limbs`, two i64 limbs (struct `i128_limbs`), where the
# target has none (dynamic). A function over i128 values (int128.py) has a body per representation.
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


def case_ts(second, nanosecond=0):
    """A timestamp argument as jiff-core's `Timestamp::new(second, nanosecond)` makes it: a negative second's
    subsecond is negative."""
    if second < 0 < nanosecond:
        second, nanosecond = second + 1, nanosecond - 1_000_000_000
    return {"second": second, "nanosecond": nanosecond}


def case_utc(y, mo, d, h=0, mi=0, s=0):
    """The Unix second of the UTC civil datetime."""
    return calendar.timegm((y, mo, d, h, mi, s))


def case_wall(y, mo, d, h=0, mi=0, s=0, ns=0):
    """A civil datetime argument."""
    return {
        "date": {"year": y, "month": mo, "day": d},
        "time": {"hour": h, "minute": mi, "second": s, "subsec_nanosecond": ns},
    }


def case_wall_of(second, ns=0):
    """The civil datetime argument of the Unix second `second` (a wall clock's: a second plus an offset)."""
    return case_wall(*pytime.gmtime(second)[:6], ns)


# The test fixtures, {name: bytes}: a case's argument of a `bytes` parameter names one (checks.py), and a test root
# makes each fixture it uses once (roots.py), so data kilobytes long isn't repeated per case.
FIXTURES = {}


def fixture(name, data):
    """Registers the fixture `name` (an identifier) holding the bytes `data` (at least one byte)."""
    assert name not in FIXTURES and name.isidentifier() and len(data) > 0, name
    FIXTURES[name] = bytes(data)
    return name


def fixture_of(data):
    """The fixture holding the bytes `data` (at least one byte), named by its content (`h<sha1>`) and registered on
    first use: an expected `bytes` value (checks.py) is compared with one."""
    name = "h" + hashlib.sha1(bytes(data)).hexdigest()
    if name not in FIXTURES:
        fixture(name, data)
    assert FIXTURES[name] == bytes(data), name
    return name


# The kits (table.KITS), each building the functions of the areas whose `KITS` names it.
KITS = ["dynamic", "llvm", "js"]
# The kits of a dynamic-only area.
DYNAMIC_ONLY = ["dynamic"]


def kits_of_area(area):
    """The kits building the area `area`'s functions (its module's `KITS`, every kit when absent); None (spec.py's
    own declarations) is every kit's."""
    if area is None:
        return KITS
    return _KITS_OF[area]


# {area: its kits}, as each area's import ends (spec's import loop)
_KITS_OF = {}


def in_kit(area, kit):
    return kit in kits_of_area(area)


# {name: registering area (None for spec.py's own)} of the structs, enums and errors; {type ref: [areas]} of the
# options and lists (registered on first use, by any area).
STRUCT_AREA = {}
ENUM_AREA = {}
ERROR_AREA = {}
OPTION_AREAS = {}
LIST_AREAS = {}

STRUCTS = []
# {name: declaration} of the structs, enums, error variants and functions (each registration adds its own)
STRUCT_OF = {}
ENUM_OF = {}
ERROR_OF = {}
FN_OF = {}
# (name, [variant]): a Rust enum without payloads, a union of payload-less variants on every target.
# `variants`: the variant names in order; `payloads`: {variant: payload ty or None} (a Rust enum's variants may carry
# a value: a union with payloads).
Enum = namedtuple("Enum", ["name", "variants", "payloads"])
ENUMS = []
FNS = []


def struct(name, *fields, repr=None):
    assert repr is None or repr in REPRS, repr
    assert name not in STRUCT_OF, name
    STRUCT_OF[name] = Struct(name, list(fields), repr)
    STRUCTS.append(STRUCT_OF[name])
    STRUCT_AREA[name] = _registering_area(optional=True)
    return name


def structs_for(repr, kit):
    """The structs the kit `kit` (of the i128 representation `repr`) declares."""
    return [s for s in STRUCTS if (s.repr is None or s.repr == repr) and in_kit(STRUCT_AREA[s.name], kit)]


def enum(name, *variants):
    """Registers the enum `name`: each variant a name, or (name, payload ty) for one carrying a value."""
    names = [v if isinstance(v, str) else v[0] for v in variants]
    payloads = {v if isinstance(v, str) else v[0]: None if isinstance(v, str) else v[1] for v in variants}
    assert name not in ENUM_OF, name
    ENUM_OF[name] = Enum(name, names, payloads)
    ENUMS.append(ENUM_OF[name])
    ENUM_AREA[name] = _registering_area(optional=True)
    return name


def enums_for(kit):
    return [n for n in ENUMS if in_kit(ENUM_AREA[n.name], kit)]


def _record_use(uses, ty):
    """Records in `uses` ({type ref: [areas]}) that the registering area uses `ty` (a use after the areas' imports,
    by a body generator, is of a type registered already)."""
    if _registering is _DONE:
        assert ty in uses, ty
        return
    area = _registering_area(optional=True)
    if area not in uses.setdefault(ty, []):
        uses[ty].append(area)


# The value types of the option types (`option(ty)`: the type reference `option_<ty>`), the targets' own options.
OPTIONS = []

OPTION_PREFIX = "option_"


def option(ty):
    """The type reference of an option of `ty` (a prim, struct or enum), registered on first use."""
    assert not is_option(ty) and not is_list(ty), ty
    if ty not in OPTIONS:
        OPTIONS.append(ty)
    _record_use(OPTION_AREAS, ty)
    return OPTION_PREFIX + ty


def options_for(kit):
    """The options (their value types) the kit `kit` declares: those an area of the kit uses."""
    return [ty for ty in OPTIONS if any(in_kit(a, kit) for a in OPTION_AREAS[ty])]


def is_option(ty):
    return ty.startswith(OPTION_PREFIX) and ty[len(OPTION_PREFIX) :] in OPTIONS


def option_inner(ty):
    assert is_option(ty), ty
    return ty[len(OPTION_PREFIX) :]


# Borrows (`ref_(ty)`: the type reference `ref_<ty>`), a function parameter's type only: jiff's `&T`, a shared
# borrow of a value of an owning type (`owns`), which the function reads (fields, `match`, passing it on to another
# borrow parameter) but never takes; a value it returns or stores is a `clone` of what it reached. An owned binding
# passes to a borrow parameter as itself (a temporary is bound first). Where memory is managed (dynamic, js) a borrow
# is the value's type.
REF_PREFIX = "ref_"


def ref_(ty):
    assert owns(ty), (ty, "a borrow of a type that owns nothing")
    return REF_PREFIX + ty


def is_ref(ty):
    return ty.startswith(REF_PREFIX) and owns(ty[len(REF_PREFIX) :])


def ref_inner(ty):
    assert is_ref(ty), ty
    return ty[len(REF_PREFIX) :]


# Counted values (`shared_(struct)`: the type reference `shared_<struct>`): jiff's `Arc<T>` of an owned struct, made
# by the handle's `<handle>_new` (moving the struct in), counted once more by `<handle>_clone` (of a borrow) and read
# through `<handle>_view` (of a borrow), the kit functions `handle` registers. Where memory is managed (dynamic, js) a
# counted value is the struct itself.
SHARED_PREFIX = "shared_"
# {handle name: Handle}
HANDLES = {}
# `view`: the struct `<handle>_view` yields: the owned struct's fields, each buffer as its view (`view_of`), or
# (`field`) the owned struct's field `field` (owning nothing) alone. `owned_json(v)`: the owned struct's JSON value
# (a test argument's: checks.py) of the view's JSON value `v` (the expected values compare views).
Handle = namedtuple("Handle", ["name", "owned", "view", "field", "owned_json"])


def shared_(struct_name):
    assert struct_name in STRUCT_OF, struct_name
    return SHARED_PREFIX + struct_name


def is_shared(ty):
    return ty.startswith(SHARED_PREFIX) and ty[len(SHARED_PREFIX) :] in STRUCT_OF


def shared_inner(ty):
    assert is_shared(ty), ty
    return ty[len(SHARED_PREFIX) :]


def view_of(ty):
    """The view type of a counted struct's field type `ty`: a buffer's text or bytes, an option of one an option of
    that, any other type itself (owning nothing)."""
    if ty == "text_buf":
        return "text"
    if ty == "bytes_buf":
        return "bytes"
    if is_option(ty) and option_inner(ty) in BUF_TYPES:
        return option(view_of(option_inner(ty)))
    assert not owns(ty), (ty, "a counted struct's field owning more than a buffer")
    return ty


def handle(name, owned, view, field=None, owned_json=lambda v: v):
    """Registers the handle `name` over the owned struct `owned` (fields of buffers and types owning nothing) read as
    the struct `view` (Handle), and its kit functions; the counted type reference."""
    o = struct_named(owned)
    if field is None:
        v = struct_named(view)
        assert [n for n, _ in o.fields] == [n for n, _ in v.fields], (owned, view)
        assert all(view_of(t) == vt for (_, t), (_, vt) in zip(o.fields, v.fields)), (owned, view)
    else:
        assert dict(o.fields)[field] == view and not owns(view), (owned, field, view)
    assert name not in HANDLES, name
    HANDLES[name] = Handle(name, owned, view, field, owned_json)
    ty = shared_(owned)
    kit_fn(name + "_new", [("value", owned)], ty)
    kit_fn(name + "_clone", [("h", ref_(ty))], ty)
    kit_fn(name + "_view", [("h", ref_(ty))], view)
    return ty


def handle_of(ty):
    """The handle whose counted type is `ty`."""
    (h,) = [h for h in HANDLES.values() if shared_(h.owned) == ty]
    return h


def owns(ty):
    """Whether values of the type reference `ty` own something (a buffer or a counted value, held directly or through
    structs, enum payloads and options): such a value is moved, borrowed (`ref_`) or cloned, never copied."""
    if ty in BUF_TYPES or is_shared(ty):
        return True
    if is_option(ty):
        return owns(option_inner(ty))
    if is_enum(ty):
        return any(t is not None and owns(t) for t in enum_named(ty).payloads.values())
    if ty in STRUCT_OF:
        return any(owns(t) for _, t in STRUCT_OF[ty].fields)
    return False


# The value types of the list types (`list_(ty)`: the type reference `list_<ty>`), dynamic-only (see the module docs).
LISTS = []

LIST_PREFIX = "list_"


def list_(ty):
    """The type reference of a list of `ty` (a prim, kit type, struct, enum or list), registered on first use."""
    if ty not in LISTS:
        LISTS.append(ty)
    _record_use(LIST_AREAS, ty)
    return LIST_PREFIX + ty


def is_list(ty):
    return ty.startswith(LIST_PREFIX) and ty[len(LIST_PREFIX) :] in LISTS


def list_inner(ty):
    assert is_list(ty), ty
    return ty[len(LIST_PREFIX) :]


def lists_for(kit):
    return [ty for ty in LISTS if any(in_kit(a, kit) for a in LIST_AREAS[ty])]


def is_enum(ty):
    return ty in ENUM_OF


def enum_named(name):
    return ENUM_OF[name]


# {function name: the area registering it}
AREA_OF = {}


# The area whose import is running (spec's import loop sets it around each area's import: a helper of another
# area's module may make the registration): None during spec.py's own declarations, `_DONE` after the imports.
_DONE = object()
_registering = None


def _registering_area(optional=False):
    """The area registering a declaration now (`_registering`). `optional`: None when it is spec.py's own."""
    assert _registering is not _DONE, "a declaration registered after the areas' imports"
    assert optional or _registering is not None, "a function registered outside an area module's import"
    return _registering


def _register_fn(f):
    assert f.name not in FN_OF, f.name
    FN_OF[f.name] = f
    FNS.append(f)
    AREA_OF[f.name] = _registering_area()


def repr_fn(name, params, ret, gens, calls=()):
    """Registers the function `name` with a body per i128 representation (`gens`: {repr: gen})."""
    assert sorted(gens) == sorted(REPRS), name
    _register_fn(Fn(name, list(params), ret, False, list(calls), dict(gens)))


def kit_fn(name, params, ret):
    """Registers the kit function `name` (over the kit types, KIT_TYPES): no core body, each kit writes its own."""
    _register_fn(Fn(name, list(params), ret, False, [], None))


def fns_for(kit):
    """The functions the kit `kit` builds (those of its areas)."""
    return [f for f in FNS if in_kit(AREA_OF[f.name], kit)]


def is_kit_fn(f):
    return f.gen is None


def is_kit_type(ty):
    return ty in KIT_TYPES


def is_printer(f):
    """A function printing to a `sink` parameter (its public form returns the text it printed)."""
    return any(ty == "sink" for _, ty in f.params)


# The result union of a fallible printer's public form (no core function's: a fallible function returns no text):
# `ok` with the printed text as the target's string, `err` with an error (kit.unions; each kit's string type).
PRINTER_RESULT = "r_text"


def fallible_printers(kit):
    """The fallible printers the kit `kit` builds (their public form returns `PRINTER_RESULT`)."""
    return [f for f in fns_for(kit) if is_printer(f) and f.fallible]


def gens_of(f):
    """{repr: gen} of the function `f`: one body for every representation, or its own per representation."""
    return f.gen if isinstance(f.gen, dict) else {repr: f.gen for repr in REPRS}


def fn(name, params, ret, fallible=False, calls=()):
    """Registers the decorated body generator as the function `name`."""

    def register(gen):
        _register_fn(Fn(name, list(params), ret, fallible, list(calls), gen))
        return gen

    return register


# --- bounds: jiff-core's `define_bounds!` table (bounds.rs), (name, prim, min, max) ---

NANOS_PER_SEC = 1_000_000_000
SECS_PER_MIN = 60
SECS_PER_HOUR = 3600
SECS_PER_CIVIL_DAY = 86400
SECS_PER_CIVIL_WEEK = 7 * SECS_PER_CIVIL_DAY
NANOS_PER_CIVIL_DAY = SECS_PER_CIVIL_DAY * NANOS_PER_SEC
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
    # a printer's precision (jiff's `u8`: fmt_temporal.py)
    Bound("fmt_precision", "i16", 0, 255, "precision"),
    # jiff's `WeekNum` (util/b.rs): a Sunday or Monday based week number (fmt_strtime.py)
    Bound("week_num", "i8", 0, 53, "week-number"),
    # a friendly span printer's padding (jiff's `u8`: fmt_friendly.py)
    Bound("fmt_padding", "i16", 0, 255, "padding"),
]

BOUND = {b.name: b for b in BOUNDS}
# The bounds' enum, a variant per bound by its name (the `bounds` error's payload: a bound's identity, not its
# position in `BOUNDS`).
BOUND_ENUM = enum("bound", *[b.name for b in BOUNDS])


# --- the error union ---

struct("date_ym", ("year", "i16"), ("month", "i8"))

ERROR = []


def error(name, payload=None):
    """Registers the error union's variant `name` (an area module's own errors, in definition order)."""
    assert name not in ERROR_OF, name
    ERROR_OF[name] = Variant(name, payload)
    ERROR.append(ERROR_OF[name])
    ERROR_AREA[name] = _registering_area(optional=True)


def errors_for(kit):
    """The error union's variants on the kit `kit`."""
    return [v for v in ERROR if in_kit(ERROR_AREA[v.name], kit)]


# a quantity outside its bound; the payload is the bound (`BOUND_ENUM`)
error("bounds", BOUND_ENUM)
# a day past the end of the month
error("date_invalid_day", "date_ym")
# a day of year past the end of the year (the year)
error("date_invalid_day_of_year", "i16")
# Unix timestamp nanoseconds out of range
error("unix_epoch_nanoseconds")
# a text that is not UTF-8, converted to the target's string (the kits' `text_to_string`)
error("text_invalid_utf8")


@functools.cache
def results():
    """The result unions' value types: one per distinct return type of a fallible function, in definition order
    (after the areas' imports: every function is registered)."""
    assert _registering is _DONE
    out = []
    for f in FNS:
        if f.fallible and f.ret not in out:
            out.append(f.ret)
    return out


@functools.cache
def results_for(kit):
    """The result unions' value types on the kit `kit` (those of its functions), in definition order (after the
    areas' imports)."""
    assert _registering is _DONE
    out = []
    for f in fns_for(kit):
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
    return FN_OF[name]


def is_prim(ty):
    return ty in PRIMS


def struct_named(name):
    return STRUCT_OF[name]


def error_named(name):
    """The error union's variant `name`."""
    return ERROR_OF[name]


def types_used():
    """Every type reference a declaration uses, checked against the declared structs."""
    refs = [ty for s in STRUCTS for _, ty in s.fields]
    refs += [v.payload for v in ERROR if v.payload is not None]
    refs += [ty for n in ENUMS for ty in n.payloads.values() if ty is not None]
    refs += [ty for f in FNS for _, ty in f.params] + [f.ret for f in FNS]
    for ty in refs:
        inner = ty
        while is_option(inner) or is_list(inner) or is_ref(inner) or is_shared(inner):
            if is_ref(inner):
                inner = ref_inner(inner)
            elif is_shared(inner):
                inner = shared_inner(inner)
            else:
                inner = option_inner(inner) if is_option(inner) else list_inner(inner)
        assert is_prim(inner) or is_kit_type(inner) or is_enum(inner) or inner in STRUCT_OF, ty
    return refs


def _kit_has(kit, ty):
    """Whether the type reference `ty` exists on the kit `kit`."""
    if is_prim(ty) or is_kit_type(ty):
        return True
    if is_ref(ty):
        return _kit_has(kit, ref_inner(ty))
    if is_shared(ty):
        return _kit_has(kit, shared_inner(ty))
    if is_option(ty):
        return option_inner(ty) in options_for(kit) and _kit_has(kit, option_inner(ty))
    if is_list(ty):
        return kit == "dynamic" and list_inner(ty) in lists_for(kit) and _kit_has(kit, list_inner(ty))
    if is_enum(ty):
        return in_kit(ENUM_AREA[ty], kit)
    return in_kit(STRUCT_AREA[ty], kit)


def check_kits():
    """Every kit's declarations are closed: what a kit builds or declares reaches only what it has (a function of
    another area using a dynamic-only one is rejected here, not skipped by the kits), and a list type is only ever
    the dynamic kit's."""
    for kit in KITS:
        fns = {f.name for f in fns_for(kit)}
        for f in fns_for(kit):
            for callee in f.calls:
                assert callee in fns, (kit, f.name, "calls", callee, "which the kit doesn't build")
            for ty in [t for _, t in f.params] + [f.ret]:
                assert _kit_has(kit, ty), (kit, f.name, "uses", ty, "which the kit doesn't have")
        for s in STRUCTS:
            if in_kit(STRUCT_AREA[s.name], kit):
                for _, ty in s.fields:
                    assert _kit_has(kit, ty), (kit, s.name, "holds", ty, "which the kit doesn't have")
        for n in enums_for(kit):
            for ty in n.payloads.values():
                assert ty is None or _kit_has(kit, ty), (kit, n.name, "carries", ty, "which the kit doesn't have")
        for v in errors_for(kit):
            assert v.payload is None or _kit_has(kit, v.payload), (kit, v.name, "carries", v.payload)
    for ty, areas in LIST_AREAS.items():
        assert all(kits_of_area(a) == DYNAMIC_ONLY for a in areas), ("a list outside a dynamic-only area", ty, areas)


# The area modules, in definition order: each registers its declarations as its import runs, as the area
# `_registering` (an area module is first imported here, in its turn).
AREAS = []
for _name in [
    "int128",
    "text",
    "civil",
    "time",
    "duration",
    "offset",
    "timestamp",
    "round",
    "span",
    "relative",
    "posix",
    "tzif",
    "zic",
    "tz",
    "zoned",
    "zoned_arith",
    "zoned_relative",
    "zic_compiler",
    "tzdb",
    "tzdb_compile",
    "fmt_util",
    "fmt_temporal",
    "fmt_rfc2822",
    "fmt_temporal_parse",
    "fmt_strtime",
    "fmt_strtime_parse",
    "fmt_friendly",
    "fmt_friendly_parse",
    "unsigned_duration",
    "series",
    "system",
    "now",
]:
    assert __package__ + "." + _name not in sys.modules, (_name, "imported before its turn")
    _registering = _name
    AREAS.append(importlib.import_module("." + _name, __package__))
    _KITS_OF[_name] = getattr(AREAS[-1], "KITS", KITS)
    assert all(k in KITS for k in _KITS_OF[_name]), (_name, _KITS_OF[_name])
_registering = _DONE

from . import table  # noqa: E402

assert [a.__name__.rsplit(".", 1)[1] for a in AREAS] == table.AREAS
assert KITS == table.KITS
# the registry's test roots (table.py can't import the areas) are made for the kits of each area
for _a in AREAS:
    _name = _a.__name__.rsplit(".", 1)[1]
    assert table.kits_of(_name) == kits_of_area(_name), (_name, "table.KITS_OF differs from the area's KITS")
# every part of an area's test roots within its size (the roots group cases by their function's area)
for _name, _parts in table.PARTS.items():
    _n = sum(1 for _a in AREAS for c in _a.CASES if AREA_OF[c.fn] == _name)
    # an area without cases (tested through another's) has no parts
    assert _n == 0 if _parts == 0 else -(-_n // _parts) <= table.PART_CASES, (_name, _n, "cases: raise table.PARTS")

types_used()
check_kits()
# one export namespace: every struct, enum and function name (and the unions'), each once
_names = (
    [s.name for s in STRUCTS]
    + [n.name for n in ENUMS]
    + [f.name for f in FNS]
    + ["e"]
    + [result_name(t) for t in results()]
    + ([PRINTER_RESULT] if any(is_printer(f) and f.fallible for f in FNS) else [])
)
assert len(_names) == len(set(_names)), sorted({n for n in _names if _names.count(n) > 1})
for _f in FNS:
    for _callee in _f.calls:
        fn_named(_callee)
    # a sink and a borrow are only ever parameters
    held = [_f.ret] + [t for s in STRUCTS for _, t in s.fields]
    held += [t for n in ENUMS for t in n.payloads.values() if t is not None] + OPTIONS + LISTS
    assert all(ty != "sink" and not is_ref(ty) for ty in held), _f.name
    # a printer returns the sink's length (an i64): its public form returns the printed text (a fallible one's in
    # the result union PRINTER_RESULT)
    assert not is_printer(_f) or _f.ret == "i64", _f.name
    # a fallible function's result union holds no text (its public form would need a result union of the string)
    assert not (_f.fallible and _f.ret == "text"), _f.name
