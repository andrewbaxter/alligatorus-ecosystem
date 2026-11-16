"""The jiff test roots' module files, for the registry (which can't import the builders): one root per target, area
and part. An area's cases are split into `PARTS[area]` parts in order (a root's module has a size limit: the JVM
class of its root); spec.py checks the names agree with spec.AREAS and that no part holds more than `PART_CASES`
cases."""

# the areas (spec.AREAS's names) and their parts
PARTS = {
    "int128": 2,
    "text": 1,
    "civil": 3,
    "time": 1,
    "duration": 1,
    "offset": 1,
    "timestamp": 1,
    "round": 2,
    "span": 2,
    "relative": 3,
    "posix": 3,
    "tzif": 3,
    "zic": 2,
    "tz": 6,
    "zoned": 4,
    "zoned_arith": 8,
    "zoned_relative": 5,
    "zic_compiler": 1,
    "tzdb": 3,
    "tzdb_compile": 0,
    "fmt_util": 1,
    "fmt_temporal": 3,
    "fmt_rfc2822": 2,
    "fmt_temporal_parse": 5,
    "fmt_strtime": 4,
    "fmt_strtime_parse": 2,
    "fmt_friendly": 4,
    "fmt_friendly_parse": 3,
    "unsigned_duration": 5,
    "series": 6,
    "system": 1,
    "now": 0,
}

AREAS = list(PARTS)

PART_CASES = 400

TARGETS = ["dynamic", "wasm", "llvm", "js"]

# The targets of the areas building on fewer than all (spec.py checks they are the area modules' `KITS`): a
# dynamic-only area's roots are the dynamic target's alone.
TARGETS_OF = {"zic_compiler": ["dynamic"], "tzdb_compile": ["dynamic"], "now": ["wasm", "llvm", "js"]}

# The root compiling the whole IANA time zone database (zic_db.py): dynamic, as zic_compiler is.
ZIC_DB_ROOT = "jiff-dynamic-test-zic_compiler-db.atz"


def targets_of(area):
    return TARGETS_OF.get(area, TARGETS)


def root_file(target, area, part):
    return "jiff-" + target + "-test-" + area + "-" + str(part + 1) + ".atz"


def core_entries():
    """The registry entries of the core: a module per area (core.file_of)."""
    return [("jiff-core-" + a + ".atz", "core", (a,)) for a in AREAS]


def entries():
    roots = [(root_file(t, a, i), "roots", (t, a, i)) for t in TARGETS for a in AREAS for i in range(PARTS[a])]
    return [r for r in roots if r[2][0] in targets_of(r[2][1])] + [(ZIC_DB_ROOT, "zic_db", ())]
