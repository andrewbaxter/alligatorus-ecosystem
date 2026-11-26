"""The jiff test roots' module files, for the registry (which can't import the builders): one root per kit, area
and part (the llvm kit's roots are built for Linux and WASI, registry.py: a file per triple). An area's cases are
split into `PARTS[area]` parts in order (a root's module has a size limit: the JVM class of its root); spec.py
checks the names agree with spec.AREAS and that no part holds more than `PART_CASES` cases."""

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

# The kits (spec.KITS): the llvm kit's roots import the llvm target (registry.py), the others' (`KITS_FREE`) none.
KIT_LLVM = "llvm"
KITS_FREE = ["dynamic", "js"]
KITS = ["dynamic", KIT_LLVM, "js"]
# The now area's check apps (now_roots.py), by kit.
NOW_ROOTS = {KIT_LLVM: "jiff_llvm_test_now.atz", "js": "jiff_js_test_now.atz"}

# The kits of the areas building on fewer than all (spec.py checks they are the area modules' `KITS`): a
# dynamic-only area's roots are the dynamic target's alone.
KITS_OF = {"zic_compiler": ["dynamic"], "tzdb_compile": ["dynamic"], "now": ["llvm", "js"]}

# The root compiling the whole IANA time zone database (zic_db.py): dynamic, as zic_compiler is.
ZIC_DB_ROOT = "jiff_dynamic_test_zic_compiler_db.atz"


def kits_of(area):
    return KITS_OF.get(area, KITS)


def root_file(kit, area, part):
    return "jiff_" + kit + "_test_" + area + "_" + str(part + 1) + ".atz"


def core_entries():
    """The registry entries of the core: a module per area (core.file_of)."""
    return [("jiff_core_" + area + ".atz", "core", (area,)) for area in AREAS]


def entries(kits):
    """The registry entries of the roots of `kits` (and, with the dynamic kit, the database's root)."""
    roots = [
        (root_file(kit, area, i), "roots", (kit, area, i)) for kit in kits for area in AREAS for i in range(PARTS[area])
    ]
    zic_database = [(ZIC_DB_ROOT, "zic_db", ())] if "dynamic" in kits else []
    return [root for root in roots if root[2][0] in kits_of(root[2][1])] + zic_database
