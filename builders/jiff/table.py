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
    "relative": 2,
    "posix": 3,
    "tzif": 1,
    "zic": 1,
}

AREAS = list(PARTS)

PART_CASES = 400

TARGETS = ["dynamic", "wasm", "llvm", "js"]


def root_file(target, area, part):
    return "jiff-" + target + "-test-" + area + "-" + str(part + 1) + ".atz"


def entries():
    return [(root_file(t, a, i), "roots", (t, a, i)) for t in TARGETS for a in AREAS for i in range(PARTS[a])]
