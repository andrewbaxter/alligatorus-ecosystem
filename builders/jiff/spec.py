"""The jiff port's declarations, belonging to no target: its value types (structs of the abstract prims), its error
union, the result unions of its fallible functions, and its functions (signature, failure, callees, body). The core
(core.py, the jiff-core-<area>.atz modules) and every kit derive from these.

A type reference (`ty`) is a prim name (`PRIMITIVES`), a struct name, an enum name or an option of one
(`option(ty)`), or, in a dynamic-only area, a list of one (`list_(ty)`). A fallible function returns its result
union `result_<ret>`: `ok` with the value, `err` with an `error`.

Bodies live in the area modules (`AREAS`, imported in definition order), which register their structs, enums, errors
and functions with `struct`, `enum`, `error` and `fn`, and hold their test cases and oracle templates (cases.py,
oracle.py). A body generator takes the body context (core.Context) and yields the function body: a sequence of
statements that returns (`context.return_`, `context.fail`). Its cases form a test root per target (`area_of`,
table.py).

Kits (`KITS`): an area module's `KITS` names the kits that build its functions (every kit when absent). An area
whose `KITS` is `["dynamic"]` is dynamic-only: its functions run where the compiler does (zic's compilation of the
time zone database, whose output the other kits embed as data), only the dynamic kit stages them and only its test
roots are made, and only there may a type reference be a list (`list_(ty)`: dynamic `types.list`; Context's `list_*`
ops). What such an area registers (structs, enums, errors, options and lists first used there) belongs to its kits
alone (`functions_for`, `structs_for`, `enums_for`, `errors_for`, `options_for`, `results_for`, `lists_for`); a function
or declaration of another area reaching one is rejected (the closure checks at the end), never skipped."""

import calendar
import functools
import hashlib
import importlib
import sys
import time as python_time
from collections import namedtuple

# The abstract prims every kit maps to a type of its target.
PRIMITIVES = ["i8", "i16", "i32", "i64", "i128", "f64", "bool"]

# The kit types (docs/jiff.md, Text): opaque to the core, each kit's own. `text` is a run of UTF-8 bytes the core
# reads (`text_length`, `text_byte`, `text_slice`); `sink` is a byte output the core appends to (`sink_push`,
# `sink_length`); `bytes` is a run of binary data the core reads (`bytes_length`, `bytes_byte`, `bytes_text`: tzif.py),
# the target's own byte array in the public API too (no conversion: llvm `str`, js `Uint8Array`, dynamic `list(byte)`).
# A kit's public API takes and returns its target's string type where a function's own parameter or result is a
# `text` (a `text` inside a struct is the kit's own representation), and a function with a `sink` parameter (a
# printer) returns the text it printed.
KIT_TYPES = ["text", "sink", "bytes", "tzdb", "text_buffer", "bytes_buffer"]

# The owned kit types (docs/jiff.md, Ownership): `text_buffer` and `bytes_buffer` own a copy of a text's or binary
# data's bytes (jiff's `String`/`Vec<u8>`: llvm `vec(u8)`, dropped with its owner), made by
# `text_buffer_of`/`bytes_buffer_of` and read through the views `text_buffer_text`/`bytes_buffer_bytes` of a borrow of
# one (valid while the buffer lives). Where memory is managed (dynamic, js) a buffer is the text or bytes itself and
# both functions are the identity.
BUFFER_TYPES = ["text_buffer", "bytes_buffer"]

# The representations of `i128` (target-specific: `kit.REPR` names a kit's): `native`, the target's own 128-bit
# integer, whose operators work (llvm `i128`, js `bigint`); `limbs`, two i64 limbs (struct `i128_limbs`), where the
# target has none (dynamic). A function over i128 values (int128.py) has a body per representation.
REPRESENTATIONS = ["native", "limbs"]

# `repr`: the i128 representation the struct belongs to (only that representation's kits declare it), or None.
Struct = namedtuple("Struct", ["name", "fields", "representation"])
# `payload`: a type reference, or None (no payload).
Variant = namedtuple("Variant", ["name", "payload"])
# `params`: (name, ty); `ret`: ty; `fallible`: returns `result_<ret>`; `calls`: callee names; `gen(c)`: the body, or
# {repr: gen} for a function with a body per i128 representation (`representation_function`), or None for a kit function
# (`kit_function`: every kit writes its own body).
Function = namedtuple("Function", ["name", "parameters", "return_type", "fallible", "calls", "generator"])
# A test case: a function and its arguments (JSON values of its parameters' types: an int, a bool, an object of a
# struct's fields).
Case = namedtuple("Case", ["function", "arguments"])


def case_timestamp(second, nanosecond=0):
    """A timestamp argument as jiff-core's `Timestamp::new(second, nanosecond)` makes it: a negative second's
    subsecond is negative."""
    if second < 0 < nanosecond:
        second, nanosecond = second + 1, nanosecond - 1_000_000_000
    return {"second": second, "nanosecond": nanosecond}


def case_utc(year, month, day, hour=0, minute=0, second=0):
    """The Unix second of the UTC civil datetime."""
    return calendar.timegm((year, month, day, hour, minute, second))


def case_wall(year, month, day, hour=0, minute=0, second=0, nanosecond=0):
    """A civil datetime argument."""
    return {
        "date": {"year": year, "month": month, "day": day},
        "time": {"hour": hour, "minute": minute, "second": second, "subsec_nanosecond": nanosecond},
    }


def case_wall_of(second, nanosecond=0):
    """The civil datetime argument of the Unix second `second` (a wall clock's: a second plus an offset)."""
    return case_wall(*python_time.gmtime(second)[:6], nanosecond)


# The test fixtures, {name: bytes}: a case's argument of a `bytes` parameter names one (checks.py), and a test root
# makes each fixture it uses once (roots.py), so data kilobytes long isn't repeated per case.
FIXTURES = {}


def fixture(name, data):
    """Registers the fixture `name` (an identifier) holding the bytes `data` (at least one byte)."""
    assert name not in FIXTURES and name.isidentifier() and len(data) > 0, name
    FIXTURES[name] = bytes(data)
    return name


def fixture_of(data):
    """The fixture holding the bytes `data` (at least one byte), named by its content (`sha1_<sha1>`) and registered on
    first use: an expected `bytes` value (checks.py) is compared with one."""
    name = "sha1_" + hashlib.sha1(bytes(data)).hexdigest()
    if name not in FIXTURES:
        fixture(name, data)
    assert FIXTURES[name] == bytes(data), name
    return name


def fixture_bound(name):
    """The fixture a root binds for the fixture `name`: the first registered holding the same bytes (fixtures of one
    content are bound once)."""
    return next(other for other, data in FIXTURES.items() if data == FIXTURES[name])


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
FUNCTION_OF = {}
# (name, [variant]): a Rust enum without payloads, a union of payload-less variants on every target.
# `variants`: the variant names in order; `payloads`: {variant: payload ty or None} (a Rust enum's variants may carry
# a value: a union with payloads).
Enum = namedtuple("Enum", ["name", "variants", "payloads"])
ENUMS = []
FUNCTIONS = []


def struct(name, *fields, representation=None):
    assert representation is None or representation in REPRESENTATIONS, representation
    assert name not in STRUCT_OF, name
    STRUCT_OF[name] = Struct(name, list(fields), representation)
    STRUCTS.append(STRUCT_OF[name])
    STRUCT_AREA[name] = _registering_area(optional=True)
    return name


def structs_for(representation, kit):
    """The structs the kit `kit` (of the i128 representation `repr`) declares."""
    return [
        struct
        for struct in STRUCTS
        if (struct.representation is None or struct.representation == representation)
        and in_kit(STRUCT_AREA[struct.name], kit)
    ]


def enum(name, *variants):
    """Registers the enum `name`: each variant a name, or (name, payload ty) for one carrying a value."""
    names = [variant if isinstance(variant, str) else variant[0] for variant in variants]
    payloads = {
        variant if isinstance(variant, str) else variant[0]: None if isinstance(variant, str) else variant[1]
        for variant in variants
    }
    assert name not in ENUM_OF, name
    ENUM_OF[name] = Enum(name, names, payloads)
    ENUMS.append(ENUM_OF[name])
    ENUM_AREA[name] = _registering_area(optional=True)
    return name


def enums_for(kit):
    return [enum for enum in ENUMS if in_kit(ENUM_AREA[enum.name], kit)]


def _record_use(uses, type_):
    """Records in `uses` ({type ref: [areas]}) that the registering area uses `ty` (a use after the areas' imports,
    by a body generator, is of a type registered already)."""
    if _registering is _DONE:
        assert type_ in uses, type_
        return
    area = _registering_area(optional=True)
    if area not in uses.setdefault(type_, []):
        uses[type_].append(area)


# The value types of the option types (`option(ty)`: the type reference `option_<ty>`), the targets' own options.
OPTIONS = []

OPTION_PREFIX = "option_"


def option(type_):
    """The type reference of an option of `ty` (a prim, struct or enum), registered on first use."""
    assert not is_option(type_) and not is_list(type_), type_
    if type_ not in OPTIONS:
        OPTIONS.append(type_)
    _record_use(OPTION_AREAS, type_)
    return OPTION_PREFIX + type_


def options_for(kit):
    """The options (their value types) the kit `kit` declares: those an area of the kit uses."""
    return [type_ for type_ in OPTIONS if any(in_kit(area, kit) for area in OPTION_AREAS[type_])]


def is_option(type_):
    return type_.startswith(OPTION_PREFIX) and type_[len(OPTION_PREFIX) :] in OPTIONS


def option_inner(type_):
    assert is_option(type_), type_
    return type_[len(OPTION_PREFIX) :]


# Borrows (`ref_(ty)`: the type reference `ref_<ty>`), a function parameter's type only: jiff's `&T`, a shared
# borrow of a value of an owning type (`owns`), which the function reads (fields, `match`, passing it on to another
# borrow parameter) but never takes; a value it returns or stores is a `clone` of what it reached. An owned binding
# passes to a borrow parameter as itself (a temporary is bound first). Where memory is managed (dynamic, js) a borrow
# is the value's type.
REF_PREFIX = "ref_"


def ref_(type_):
    assert owns(type_), (type_, "a borrow of a type that owns nothing")
    return REF_PREFIX + type_


def is_ref(type_):
    return type_.startswith(REF_PREFIX) and owns(type_[len(REF_PREFIX) :])


def ref_inner(type_):
    assert is_ref(type_), type_
    return type_[len(REF_PREFIX) :]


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


def is_shared(type_):
    return type_.startswith(SHARED_PREFIX) and type_[len(SHARED_PREFIX) :] in STRUCT_OF


def shared_inner(type_):
    assert is_shared(type_), type_
    return type_[len(SHARED_PREFIX) :]


def view_of(type_):
    """The view type of a counted struct's field type `ty`: a buffer's text or bytes, an option of one an option of
    that, any other type itself (owning nothing)."""
    if type_ == "text_buffer":
        return "text"
    if type_ == "bytes_buffer":
        return "bytes"
    if is_option(type_) and option_inner(type_) in BUFFER_TYPES:
        return option(view_of(option_inner(type_)))
    assert not owns(type_), (type_, "a counted struct's field owning more than a buffer")
    return type_


def handle(name, owned, view, field=None, owned_json=lambda view_json: view_json):
    """Registers the handle `name` over the owned struct `owned` (fields of buffers and types owning nothing) read as
    the struct `view` (Handle), and its kit functions; the counted type reference."""
    owned_struct = struct_named(owned)
    if field is None:
        view_struct = struct_named(view)
        assert [name for name, _ in owned_struct.fields] == [name for name, _ in view_struct.fields], (owned, view)
        assert all(
            view_of(type_) == view_type for (_, type_), (_, view_type) in zip(owned_struct.fields, view_struct.fields)
        ), (owned, view)
    else:
        assert dict(owned_struct.fields)[field] == view and not owns(view), (owned, field, view)
    assert name not in HANDLES, name
    HANDLES[name] = Handle(name, owned, view, field, owned_json)
    type_ = shared_(owned)
    kit_function(name + "_new", [("value", owned)], type_)
    kit_function(name + "_clone", [("handle", ref_(type_))], type_)
    kit_function(name + "_view", [("handle", ref_(type_))], view)
    return type_


def handle_of(type_):
    """The handle whose counted type is `ty`."""
    (handle_,) = [handle_ for handle_ in HANDLES.values() if shared_(handle_.owned) == type_]
    return handle_


def owns(type_):
    """Whether values of the type reference `ty` own something (a buffer or a counted value, held directly or through
    structs, enum payloads and options): such a value is moved, borrowed (`ref_`) or cloned, never copied."""
    if type_ in BUFFER_TYPES or is_shared(type_):
        return True
    if is_option(type_):
        return owns(option_inner(type_))
    if is_enum(type_):
        return any(type_ is not None and owns(type_) for type_ in enum_named(type_).payloads.values())
    if type_ in STRUCT_OF:
        return any(owns(type_) for _, type_ in STRUCT_OF[type_].fields)
    return False


# The value types of the list types (`list_(ty)`: the type reference `list_<ty>`), dynamic-only (see the module docs).
LISTS = []

LIST_PREFIX = "list_"


def list_(type_):
    """The type reference of a list of `ty` (a prim, kit type, struct, enum or list), registered on first use."""
    if type_ not in LISTS:
        LISTS.append(type_)
    _record_use(LIST_AREAS, type_)
    return LIST_PREFIX + type_


def is_list(type_):
    return type_.startswith(LIST_PREFIX) and type_[len(LIST_PREFIX) :] in LISTS


def list_inner(type_):
    assert is_list(type_), type_
    return type_[len(LIST_PREFIX) :]


def lists_for(kit):
    return [type_ for type_ in LISTS if any(in_kit(area, kit) for area in LIST_AREAS[type_])]


def is_enum(type_):
    return type_ in ENUM_OF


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


def _register_function(function):
    assert function.name not in FUNCTION_OF, function.name
    FUNCTION_OF[function.name] = function
    FUNCTIONS.append(function)
    AREA_OF[function.name] = _registering_area()


def representation_function(name, parameters, return_type, gens, calls=()):
    """Registers the function `name` with a body per i128 representation (`gens`: {repr: gen})."""
    assert sorted(gens) == sorted(REPRESENTATIONS), name
    _register_function(Function(name, list(parameters), return_type, False, list(calls), dict(gens)))


def kit_function(name, parameters, return_type):
    """Registers the kit function `name` (over the kit types, KIT_TYPES): no core body, each kit writes its own."""
    _register_function(Function(name, list(parameters), return_type, False, [], None))


def functions_for(kit):
    """The functions the kit `kit` builds (those of its areas)."""
    return [function for function in FUNCTIONS if in_kit(AREA_OF[function.name], kit)]


def is_kit_function(function):
    return function.generator is None


def is_kit_type(type_):
    return type_ in KIT_TYPES


def is_printer(function):
    """A function printing to a `sink` parameter (its public form returns the text it printed)."""
    return any(type_ == "sink" for _, type_ in function.parameters)


# The result union of a fallible printer's public form (no core function's: a fallible function returns no text):
# `ok` with the printed text as the target's string, `err` with an error (kit.unions; each kit's string type).
PRINTER_RESULT = "result_text"


def fallible_printers(kit):
    """The fallible printers the kit `kit` builds (their public form returns `PRINTER_RESULT`)."""
    return [function for function in functions_for(kit) if is_printer(function) and function.fallible]


def generators_of(function):
    """{repr: gen} of the function `f`: one body for every representation, or its own per representation."""
    return (
        function.generator
        if isinstance(function.generator, dict)
        else {representation: function.generator for representation in REPRESENTATIONS}
    )


def function(name, parameters, return_type, fallible=False, calls=()):
    """Registers the decorated body generator as the function `name`."""

    def register(generator):
        _register_function(Function(name, list(parameters), return_type, fallible, list(calls), generator))
        return generator

    return register


# --- bounds: jiff-core's `define_bounds!` table (bounds.rs), (name, prim, min, max) ---

NANOSECONDS_PER_SECOND = 1_000_000_000
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
SECONDS_PER_CIVIL_DAY = 86400
SECONDS_PER_CIVIL_WEEK = 7 * SECONDS_PER_CIVIL_DAY
NANOSECONDS_PER_CIVIL_DAY = SECONDS_PER_CIVIL_DAY * NANOSECONDS_PER_SECOND
MICROSECONDS_PER_MILLISECOND = 1000
MILLISECONDS_PER_SECOND = 1000

I32_MIN = -(2**31)
I32_MAX = 2**31 - 1
I64_MIN = -(2**63)
I64_MAX = 2**63 - 1

YEAR_MIN = -9999
YEAR_MAX = 9999
OFFSET_TOTAL_SECONDS_MAX = 25 * SECONDS_PER_HOUR + 59 * 60 + 59
UNIX_EPOCH_SECONDS_MIN = -377705116800 + OFFSET_TOTAL_SECONDS_MAX
UNIX_EPOCH_SECONDS_MAX = 253402300799 - OFFSET_TOTAL_SECONDS_MAX


def _next_multiple_of(value, multiple):
    return -(-value // multiple) * multiple


DELTA_SECONDS_MAX = _next_multiple_of(
    (UNIX_EPOCH_SECONDS_MAX - UNIX_EPOCH_SECONDS_MIN + 1) + OFFSET_TOTAL_SECONDS_MAX + SECONDS_PER_CIVIL_DAY,
    SECONDS_PER_CIVIL_DAY,
)
SPAN_MINUTES_MAX = DELTA_SECONDS_MAX // SECONDS_PER_MINUTE
SPAN_HOURS_MAX = SPAN_MINUTES_MAX // 60
SPAN_DAYS_MAX = SPAN_HOURS_MAX // 24
UNIX_EPOCH_MILLIS_MIN = UNIX_EPOCH_SECONDS_MIN * MILLISECONDS_PER_SECOND
UNIX_EPOCH_MILLIS_MAX = UNIX_EPOCH_SECONDS_MAX * MILLISECONDS_PER_SECOND

# `what`: the quantity as jiff's error messages name it.
Bound = namedtuple("Bound", ["name", "primitive", "min", "max", "what"])

BOUNDS = [
    Bound("civil_day_nanosecond", "i64", 0, NANOSECONDS_PER_CIVIL_DAY - 1, "nanoseconds (in one civil day)"),
    Bound("civil_day_second", "i32", 0, SECONDS_PER_CIVIL_DAY - 1, "seconds (in one civil day)"),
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
        -(DELTA_SECONDS_MAX // SECONDS_PER_CIVIL_WEEK),
        DELTA_SECONDS_MAX // SECONDS_PER_CIVIL_WEEK,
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
    Bound("subsec_nanosecond", "i32", 0, NANOSECONDS_PER_SECOND - 1, "subsecond nanosecond"),
    Bound(
        "signed_subsec_nanosecond",
        "i32",
        -(NANOSECONDS_PER_SECOND - 1),
        NANOSECONDS_PER_SECOND - 1,
        "subsecond nanosecond",
    ),
    Bound("timestamp_arithmetic_nanosecond", "i32", I32_MIN, I32_MAX, "nanosecond"),
    Bound(
        "unix_epoch_days",
        "i32",
        (UNIX_EPOCH_SECONDS_MIN - OFFSET_TOTAL_SECONDS_MAX) // SECONDS_PER_CIVIL_DAY,
        (UNIX_EPOCH_SECONDS_MAX + OFFSET_TOTAL_SECONDS_MAX) // SECONDS_PER_CIVIL_DAY,
        "Unix epoch days",
    ),
    Bound(
        "unix_epoch_milliseconds", "i64", UNIX_EPOCH_MILLIS_MIN, UNIX_EPOCH_MILLIS_MAX, "Unix timestamp milliseconds"
    ),
    Bound(
        "unix_epoch_microseconds",
        "i64",
        UNIX_EPOCH_MILLIS_MIN * MICROSECONDS_PER_MILLISECOND,
        UNIX_EPOCH_MILLIS_MAX * MICROSECONDS_PER_MILLISECOND,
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

BOUND = {bound.name: bound for bound in BOUNDS}
# The bounds' enum, a variant per bound by its name (the `bounds` error's payload: a bound's identity, not its
# position in `BOUNDS`).
BOUND_ENUM = enum("bound", *[bound.name for bound in BOUNDS])


# --- the error union ---

struct("date_year_month", ("year", "i16"), ("month", "i8"))

ERROR = []


def error(name, payload=None):
    """Registers the error union's variant `name` (an area module's own errors, in definition order)."""
    assert name not in ERROR_OF, name
    ERROR_OF[name] = Variant(name, payload)
    ERROR.append(ERROR_OF[name])
    ERROR_AREA[name] = _registering_area(optional=True)


def errors_for(kit):
    """The error union's variants on the kit `kit`."""
    return [variant for variant in ERROR if in_kit(ERROR_AREA[variant.name], kit)]


# a quantity outside its bound; the payload is the bound (`BOUND_ENUM`)
error("bounds", BOUND_ENUM)
# a day past the end of the month
error("date_invalid_day", "date_year_month")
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
    for function in FUNCTIONS:
        if function.fallible and function.return_type not in out:
            out.append(function.return_type)
    return out


@functools.cache
def results_for(kit):
    """The result unions' value types on the kit `kit` (those of its functions), in definition order (after the
    areas' imports)."""
    assert _registering is _DONE
    out = []
    for function in functions_for(kit):
        if function.fallible and function.return_type not in out:
            out.append(function.return_type)
    return out


def result_name(type_):
    return "result_" + type_


def area_of(function):
    """The area (`civil`, `time`, ...) whose import registered the function `f`: its cases form that area's test
    roots."""
    return AREA_OF[function.name]


def function_named(name):
    return FUNCTION_OF[name]


def is_primitive(type_):
    return type_ in PRIMITIVES


def struct_named(name):
    return STRUCT_OF[name]


def error_named(name):
    """The error union's variant `name`."""
    return ERROR_OF[name]


def types_used():
    """Every type reference a declaration uses, checked against the declared structs."""
    refs = [type_ for struct in STRUCTS for _, type_ in struct.fields]
    refs += [variant.payload for variant in ERROR if variant.payload is not None]
    refs += [type_ for enum in ENUMS for type_ in enum.payloads.values() if type_ is not None]
    refs += [type_ for function in FUNCTIONS for _, type_ in function.parameters] + [
        function.return_type for function in FUNCTIONS
    ]
    for type_ in refs:
        inner = type_
        while is_option(inner) or is_list(inner) or is_ref(inner) or is_shared(inner):
            if is_ref(inner):
                inner = ref_inner(inner)
            elif is_shared(inner):
                inner = shared_inner(inner)
            else:
                inner = option_inner(inner) if is_option(inner) else list_inner(inner)
        assert is_primitive(inner) or is_kit_type(inner) or is_enum(inner) or inner in STRUCT_OF, type_
    return refs


def _kit_has(kit, type_):
    """Whether the type reference `ty` exists on the kit `kit`."""
    if is_primitive(type_) or is_kit_type(type_):
        return True
    if is_ref(type_):
        return _kit_has(kit, ref_inner(type_))
    if is_shared(type_):
        return _kit_has(kit, shared_inner(type_))
    if is_option(type_):
        return option_inner(type_) in options_for(kit) and _kit_has(kit, option_inner(type_))
    if is_list(type_):
        return kit == "dynamic" and list_inner(type_) in lists_for(kit) and _kit_has(kit, list_inner(type_))
    if is_enum(type_):
        return in_kit(ENUM_AREA[type_], kit)
    return in_kit(STRUCT_AREA[type_], kit)


def check_kits():
    """Every kit's declarations are closed: what a kit builds or declares reaches only what it has (a function of
    another area using a dynamic-only one is rejected here, not skipped by the kits), and a list type is only ever
    the dynamic kit's."""
    for kit in KITS:
        names = {function.name for function in functions_for(kit)}
        for function in functions_for(kit):
            for callee in function.calls:
                assert callee in names, (kit, function.name, "calls", callee, "which the kit doesn't build")
            for type_ in [type_ for _, type_ in function.parameters] + [function.return_type]:
                assert _kit_has(kit, type_), (kit, function.name, "uses", type_, "which the kit doesn't have")
        for struct in STRUCTS:
            if in_kit(STRUCT_AREA[struct.name], kit):
                for _, type_ in struct.fields:
                    assert _kit_has(kit, type_), (kit, struct.name, "holds", type_, "which the kit doesn't have")
        for enum in enums_for(kit):
            for type_ in enum.payloads.values():
                assert type_ is None or _kit_has(kit, type_), (
                    kit,
                    enum.name,
                    "carries",
                    type_,
                    "which the kit doesn't have",
                )
        for variant in errors_for(kit):
            assert variant.payload is None or _kit_has(kit, variant.payload), (
                kit,
                variant.name,
                "carries",
                variant.payload,
            )
    for type_, areas in LIST_AREAS.items():
        assert all(kits_of_area(area) == DYNAMIC_ONLY for area in areas), (
            "a list outside a dynamic-only area",
            type_,
            areas,
        )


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
    assert all(kit in KITS for kit in _KITS_OF[_name]), (_name, _KITS_OF[_name])
_registering = _DONE

from . import table  # noqa: E402

assert [area.__name__.rsplit(".", 1)[1] for area in AREAS] == table.AREAS
assert KITS == table.KITS
# the registry's test roots (table.py can't import the areas) are made for the kits of each area
for _area in AREAS:
    _name = _area.__name__.rsplit(".", 1)[1]
    assert table.kits_of(_name) == kits_of_area(_name), (_name, "table.KITS_OF differs from the area's KITS")
# every part of an area's test roots within its size (the roots group cases by their function's area)
for _name, _parts in table.PARTS.items():
    _count = sum(1 for _area_module in AREAS for case in _area_module.CASES if AREA_OF[case.function] == _name)
    # an area without cases (tested through another's) has no parts
    assert _count == 0 if _parts == 0 else -(-_count // _parts) <= table.PART_CASES, (
        _name,
        _count,
        "cases: raise table.PARTS",
    )

types_used()
check_kits()
# one export namespace: every struct, enum and function name (and the unions'), each once
_names = (
    [struct.name for struct in STRUCTS]
    + [enum.name for enum in ENUMS]
    + [function.name for function in FUNCTIONS]
    + ["error"]
    + [result_name(type_) for type_ in results()]
    + ([PRINTER_RESULT] if any(is_printer(function) and function.fallible for function in FUNCTIONS) else [])
)
assert len(_names) == len(set(_names)), sorted({name for name in _names if _names.count(name) > 1})
for _function in FUNCTIONS:
    for _callee in _function.calls:
        function_named(_callee)
    # a sink and a borrow are only ever parameters
    held = [_function.return_type] + [type_ for struct in STRUCTS for _, type_ in struct.fields]
    held += [type_ for enum in ENUMS for type_ in enum.payloads.values() if type_ is not None] + OPTIONS + LISTS
    assert all(type_ != "sink" and not is_ref(type_) for type_ in held), _function.name
    # a printer returns the sink's length (an i64): its public form returns the printed text (a fallible one's in
    # the result union PRINTER_RESULT)
    assert not is_printer(_function) or _function.return_type == "i64", _function.name
    # a fallible function's result union holds no text (its public form would need a result union of the string)
    assert not (_function.fallible and _function.return_type == "text"), _function.name
