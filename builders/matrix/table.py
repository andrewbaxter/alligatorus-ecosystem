"""The matrix's kits and module files, for the registry (which can't import the case builders) and the test files
(`python3 -m builders.matrix`, which hands `test_files` the registry's builds: a module file per build)."""

import json

from . import kit_dynamic, kit_glsl, kit_js, kit_llvm, spec

KITS = [kit_dynamic, kit_llvm, kit_js, kit_glsl]
# The kits whose roots import the llvm target (apps of Linux and WASI, registry.py: a root file per triple) and those
# whose roots import no llvm target.
KITS_LLVM = [kit_llvm]
KITS_FREE = [kit for kit in KITS if kit not in KITS_LLVM]

# The registry entry of the case library.
LIBRARY = ("matrix.atz", "cases", ())

for _kit in KITS:
    assert not set(_kit.EXCLUSIONS) & set(_kit.GAPS), _kit.TARGET
    assert set(_kit.EXCLUSIONS) | set(_kit.GAPS) <= set(spec.CASE_IDS), _kit.TARGET
    for _check_name, _assignment_name in _kit.CHECK_EXCLUSIONS:
        _case = next(c for c in spec.CASES if any(ch.name == _check_name for ch in c.checks))
        assert _case.id not in _kit.EXCLUSIONS and _case.id not in _kit.GAPS, (_kit.TARGET, _check_name)
        _check = next(ch for ch in _case.checks if ch.name == _check_name)
        assert _assignment_name in [spec.assignment_name(a) for a in spec.assignments(_kit, _check.over)], (
            _kit.TARGET,
            _check_name,
            _assignment_name,
        )


def check_assignments(kit, check):
    """The op assignments `check` runs over on `kit`: its set's, less the kit's check exclusions."""
    return [
        a
        for a in spec.assignments(kit, check.over)
        if (check.name, spec.assignment_name(a)) not in kit.CHECK_EXCLUSIONS
    ]


def root_file(target, case_id):
    return "matrix-" + target + "-" + case_id + ".atz"


def bad_file(target, case_id, check_name, assignment):
    parts = [target, check_name.replace("_", "-")] + ([spec.assignment_name(assignment)] if assignment else [])
    return "matrix-" + "-".join(parts) + ".atz"


def cells():
    """(kit, case) of every case a kit runs: neither excluded nor a gap."""
    return [
        (kit, case) for kit in KITS for case in spec.CASES if case.id not in kit.EXCLUSIONS and case.id not in kit.GAPS
    ]


def bad_modules(kit, case):
    """(file, check name, assignment name) of a negative case's rejected modules on a kit."""
    if not case.negative:
        return []
    return [
        (bad_file(kit.TARGET, case.id, check.name, a), check.name, spec.assignment_name(a))
        for check in case.checks
        for a in check_assignments(kit, check)
    ]


def entries(kits):
    """The registry entries of the cells of `kits`: per cell its root and its rejected modules."""
    out = []
    for kit, case in cells():
        if kit not in kits:
            continue
        out.append((root_file(kit.TARGET, case.id), "roots", (kit.TARGET, case.id)))
        for file, check_name, assignment_name in bad_modules(kit, case):
            out.append((file, "roots", (kit.TARGET, case.id, (check_name, assignment_name))))
    return out


def _module(file):
    return "../../code/matrix/" + file


def _test(module, mode, **keys):
    return json.dumps({"module": _module(module), "mode": mode, **keys}, indent=2) + "\n"


def test_files(files_of):
    """tests/matrix's files: name -> text. A cell's root is a test that runs (exiting 0, printing nothing) or
    builds, each rejected module one that must fail to build, and each gap a check (gap.sh) failing with its
    reason; `excluded` lists the exclusions (cases, then checks on one assignment), for the reader. `files_of(name)`
    gives a registered module's files, one per build (registry.py: an llvm kit's root per triple), a test each."""
    out = {}
    for kit, case in cells():
        keys = {"exclusive": kit.EXCLUSIVE} if kit.EXCLUSIVE else {}
        if kit.RUN == "run":
            keys["stdout"] = ""
        for file in files_of(root_file(kit.TARGET, case.id)):
            out[file.removesuffix(".atz") + ".att"] = _test(file, kit.RUN, **keys)
        for name, _, _ in bad_modules(kit, case):
            for file in files_of(name):
                out[file.removesuffix(".atz") + ".att"] = _test(file, "build_fail")
    for kit in KITS:
        for case_id, reason in sorted(kit.GAPS.items()):
            name = kit.TARGET + "-" + case_id
            out["gap-" + name + ".att"] = _test("matrix.atz", "build", check=["sh", "gap.sh", name, reason])
    excluded = [
        f"{kit.TARGET}-{case_id}  {reason}" for kit in KITS for case_id, reason in sorted(kit.EXCLUSIONS.items())
    ] + [
        f"{kit.TARGET}-{check_name.replace('_', '-')}-{assignment_name}  {reason}"
        for kit in KITS
        for (check_name, assignment_name), reason in sorted(kit.CHECK_EXCLUSIONS.items())
    ]
    out["excluded"] = "".join(line + "\n" for line in excluded)
    return out
