"""The matrix's kits and module files, for the registry (which can't import the case builders) and the test lists
(`python3 -m builders.matrix`)."""

from . import kit_dynamic, kit_glsl, kit_js, kit_llvm, kit_wat, spec

KITS = [kit_dynamic, kit_wat, kit_llvm, kit_js, kit_glsl]

for _kit in KITS:
    assert not set(_kit.EXCLUSIONS) & set(_kit.GAPS), _kit.TARGET
    assert set(_kit.EXCLUSIONS) | set(_kit.GAPS) <= set(spec.CASE_IDS), _kit.TARGET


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
        for a in spec.assignments(kit.TYPES, check.over)
    ]


def entries():
    """The registry entries: the case library, then per cell its root and its rejected modules."""
    out = [("matrix.atz", "cases", ())]
    for kit, case in cells():
        out.append((root_file(kit.TARGET, case.id), "roots", (kit.TARGET, case.id)))
        for file, check_name, assignment_name in bad_modules(kit, case):
            out.append((file, "roots", (kit.TARGET, case.id, (check_name, assignment_name))))
    return out


def test_lists():
    """tests/cases/matrix's list files: name -> lines."""
    builds = []
    runs = []
    fails = []
    for kit, case in cells():
        (builds if kit.RUN == "build" else runs).append("matrix/" + root_file(kit.TARGET, case.id))
        fails.extend(f"matrix/{file}  {case.id}: {case.title}" for file, _, _ in bad_modules(kit, case))
    gaps = [f"{kit.TARGET}-{case_id}  {reason}" for kit in KITS for case_id, reason in sorted(kit.GAPS.items())]
    excluded = [
        f"{kit.TARGET}-{case_id}  {reason}" for kit in KITS for case_id, reason in sorted(kit.EXCLUSIONS.items())
    ]
    return {"builds": builds, "runs": runs, "build-fails": fails, "gaps": gaps, "excluded": excluded}
