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

# The kits (spec.KITS).
KITS = ["dynamic", "llvm", "js"]
# The test roots' targets: each kit's, and wasm32, the llvm kit's roots built for wasm32 on WASI (a command run by
# wasmtime: registry.py lists them there, `TARGETS_NATIVE` the others).
TARGET_WASM32 = "wasm32"
TARGET_LLVM = "llvm"
TARGETS_NATIVE = ["dynamic", TARGET_LLVM, "js"]
# The targets whose roots import no llvm target (registry.py).
TARGETS_FREE = ["dynamic", "js"]
TARGETS = [*TARGETS_NATIVE, TARGET_WASM32]
KIT_OF_TARGET = {"dynamic": "dynamic", "llvm": "llvm", "wasm32": "llvm", "js": "js"}

# The kits of the areas building on fewer than all (spec.py checks they are the area modules' `KITS`): a
# dynamic-only area's roots are the dynamic target's alone.
KITS_OF = {"zic_compiler": ["dynamic"], "tzdb_compile": ["dynamic"], "now": ["llvm", "js"]}

# The root compiling the whole IANA time zone database (zic_db.py): dynamic, as zic_compiler is.
ZIC_DB_ROOT = "jiff-dynamic-test-zic_compiler-db.atz"


def kits_of(area):
    return KITS_OF.get(area, KITS)


def targets_of(area):
    return [t for t in TARGETS if KIT_OF_TARGET[t] in kits_of(area)]


def root_file(target, area, part):
    return "jiff-" + target + "-test-" + area + "-" + str(part + 1) + ".atz"


def core_entries():
    """The registry entries of the core: a module per area (core.file_of)."""
    return [("jiff-core-" + a + ".atz", "core", (a,)) for a in AREAS]


def entries(targets):
    """The registry entries of the roots of `targets` (and, with the dynamic target, the database's root)."""
    roots = [(root_file(t, a, i), "roots", (t, a, i)) for t in targets for a in AREAS for i in range(PARTS[a])]
    zic_db = [(ZIC_DB_ROOT, "zic_db", ())] if "dynamic" in targets else []
    return [r for r in roots if r[2][0] in targets_of(r[2][1])] + zic_db
