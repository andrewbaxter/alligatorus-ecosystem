"""The matrix's module files, over the kits' tables (kits.py), for the registry (which imports no builder: this
module and kits.py hold data and the spec alone) and the test files (`python3 -m builders.matrix`, which hands
`test_files` the registry's builds: a module file per build)."""

import json

from . import spec
from .kits import KITS

# The registry entry of the case library.
LIBRARY = ("matrix.atz", "cases", ())

for _kit in KITS:
    assert not set(_kit.exclusions) & set(_kit.gaps), _kit.target
    assert set(_kit.exclusions) | set(_kit.gaps) <= set(spec.CASE_IDS), _kit.target
    for _check_name, _assignment_name in _kit.check_exclusions:
        _case = next(case_ for case_ in spec.CASES if any(check.name == _check_name for check in case_.checks))
        assert _case.id not in _kit.exclusions and _case.id not in _kit.gaps, (_kit.target, _check_name)
        _check = next(check for check in _case.checks if check.name == _check_name)
        assert _assignment_name in [
            spec.assignment_name(assignment) for assignment in spec.assignments(_kit, _check.over)
        ], (
            _kit.target,
            _check_name,
            _assignment_name,
        )


def check_assignments(kit, check):
    """The operand assignments `check` runs over on `kit`: its set's, less the kit's check exclusions."""
    return [
        assignment
        for assignment in spec.assignments(kit, check.over)
        if (check.name, spec.assignment_name(assignment)) not in kit.check_exclusions
    ]


def root_file(target, case_id):
    return "matrix-" + target + "-" + case_id + ".atz"


def bad_file(target, case_id, check_name, assignment):
    parts = [target, check_name.replace("_", "-")] + ([spec.assignment_name(assignment)] if assignment else [])
    return "matrix-" + "-".join(parts) + ".atz"


def cells():
    """(kit, case) of every case a kit runs: neither excluded nor a gap."""
    return [
        (kit, case) for kit in KITS for case in spec.CASES if case.id not in kit.exclusions and case.id not in kit.gaps
    ]


def bad_modules(kit, case):
    """(file, check name, assignment name) of a negative case's rejected modules on a kit."""
    if not case.negative:
        return []
    return [
        (bad_file(kit.target, case.id, check.name, assignment), check.name, spec.assignment_name(assignment))
        for check in case.checks
        for assignment in check_assignments(kit, check)
    ]


def entries(kits):
    """The registry entries of the cells of `kits`: per cell its root and its rejected modules."""
    out = []
    for kit, case in cells():
        if kit not in kits:
            continue
        out.append((root_file(kit.target, case.id), "roots", (kit.target, case.id)))
        for file, check_name, assignment_name in bad_modules(kit, case):
            out.append((file, "roots", (kit.target, case.id, (check_name, assignment_name))))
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
        keys = {"exclusive": kit.exclusive} if kit.exclusive else {}
        if kit.run == "run":
            keys["stdout"] = ""
        for file in files_of(root_file(kit.target, case.id)):
            out[file.removesuffix(".atz") + ".att"] = _test(file, kit.run, **keys)
        for name, _, _ in bad_modules(kit, case):
            for file in files_of(name):
                out[file.removesuffix(".atz") + ".att"] = _test(file, "build_fail")
    for kit in KITS:
        for case_id, reason in sorted(kit.gaps.items()):
            name = kit.target + "-" + case_id
            out["gap-" + name + ".att"] = _test("matrix.atz", "build", check=["sh", "gap.sh", name, reason])
    excluded = [
        f"{kit.target}-{case_id}  {reason}" for kit in KITS for case_id, reason in sorted(kit.exclusions.items())
    ] + [
        f"{kit.target}-{check_name.replace('_', '-')}-{assignment_name}  {reason}"
        for kit in KITS
        for (check_name, assignment_name), reason in sorted(kit.check_exclusions.items())
    ]
    out["excluded"] = "".join(line + "\n" for line in excluded)
    return out
