"""The jiff test roots' module files, for the registry (which can't import the builders): one root per target and
area. `AREAS` are spec.AREAS's names (spec.py checks they agree)."""

AREAS = ["int128", "civil", "time", "duration", "offset", "timestamp", "round", "span"]

TARGETS = ["dynamic", "wasm", "llvm", "js"]


def root_file(target, area):
    return "jiff-" + target + "-test-" + area + ".atz"


def entries():
    return [(root_file(t, a), "roots", (t, a)) for t in TARGETS for a in AREAS]
