"""Builds every root module and runs the app cases under tests/cases with `at run`.

    python3 -m tests            (run from the ecosystem root)
    python3 -m tests --build    also build every code/<project>/*.atz first
    python3 -m tests GROUP ...  only these case groups

A case group is a directory tests/cases/GROUP holding cases; its optional `apps` file (one code/ module per line, as
`<project>/<file>.atz`: the apps the group's cases run against) and, per case NAME, NAME.in (stdin), NAME.out
(the stdout the app must produce) and optionally NAME.status (the exit status it must end with, 0 when
absent). A case with a NAME.app file runs only on the module that file names, instead of the group's apps. A
group may instead (or also) hold:

- `build-fails`: modules that must fail to build, one per line, optionally followed (after two spaces) by a note for
  humans on why (not checked: any build failure passes). They are left out of the `--build` pass.
- `runs`: modules whose `at run` must exit 0.
- `builds`: modules whose `at build` must succeed (modules whose checks run as they compile).
- `gaps`: one line per check a target can't express yet, a name and after two spaces the reason, each a failure.

The compiler is the `at` command on PATH, or the one `AT` names.
"""

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CASES = ROOT / "tests" / "cases"
CODE = ROOT / "code"


def _at():
    return os.environ.get("AT", "at")


def _lines(path):
    if not path.exists():
        return []
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def _noted(path):
    """The entries of a list file whose lines are a name and, after two spaces, an optional note: (name, note)."""
    entries = []
    for line in _lines(path):
        name, _, note = line.partition("  ")
        entries.append((name, note.strip()))
    return entries


def _build_fails(group_dir):
    """The modules of the group's `build-fails` file."""
    return [app for app, _ in _noted(group_dir / "build-fails")]


LISTS = ["apps", "build-fails", "runs", "builds", "gaps"]


def _groups():
    """Every directory under tests/cases holding cases (`*.in`) or one of the list files."""
    return sorted(
        p.name for p in CASES.iterdir() if p.is_dir() and (any(p.glob("*.in")) or any((p / f).exists() for f in LISTS))
    )


def _is_log(line):
    """A compile log line `at` writes around its output."""
    return line.startswith(("compile ", "pull ", "dirty", "cache", "log "))


def _exits_zero(name, args):
    """Runs `at <args>`: True when it exits 0, else prints its output (without the logs)."""
    r = subprocess.run([_at()] + args, capture_output=True, text=True)
    if r.returncode == 0:
        print(f"ok   {name}")
        sys.stdout.flush()
        return True
    out = [line for line in (r.stdout + r.stderr).strip().splitlines() if not _is_log(line)]
    print(f"FAIL {name}: status {r.returncode}")
    print("  " + "\n  ".join(out))
    sys.stdout.flush()
    return False


def build_roots(skip):
    """Builds every root module but those in `skip`; a module that fails to build fails the run."""
    failed = []
    for path in sorted(CODE.glob("*/*.atz")):
        name = path.relative_to(CODE).as_posix()
        if name in skip:
            continue
        print(f"build: {name}", flush=True)
        r = subprocess.run([_at(), "build", str(path)], capture_output=True, text=True)
        if r.returncode != 0:
            failed.append(name)
            print(r.stdout, end="")
            print(r.stderr, end="", file=sys.stderr)
            print(f"FAIL build: {name}", flush=True)
    return failed


def run_group(group):
    failed = []
    group_dir = CASES / group
    for app in _build_fails(group_dir):
        name = f"{group}: {app} must fail to build"
        r = subprocess.run([_at(), "build", str(CODE / app)], capture_output=True, text=True)
        if r.returncode == 0:
            failed.append(name)
            print(f"FAIL {name}")
        else:
            print(f"ok   {name}")
        sys.stdout.flush()
    for app in _lines(group_dir / "runs"):
        name = f"{group}: {app} runs"
        if not _exits_zero(name, ["run", str(CODE / app)]):
            failed.append(name)
    for app in _lines(group_dir / "builds"):
        name = f"{group}: {app} builds"
        if not _exits_zero(name, ["build", str(CODE / app)]):
            failed.append(name)
    for gap, reason in _noted(group_dir / "gaps"):
        failed.append(f"{group}: gap {gap}")
        print(f"FAIL {group}: gap {gap}: {reason}")
    apps = _lines(group_dir / "apps")
    for case in sorted(p.stem for p in group_dir.glob("*.in")):
        app_path = group_dir / (case + ".app")
        for app in _lines(app_path) if app_path.exists() else apps:
            name = f"{group}/{case} on {app}"
            stdin = (group_dir / (case + ".in")).read_bytes()
            want_out = (group_dir / (case + ".out")).read_bytes()
            status_path = group_dir / (case + ".status")
            want_status = int(status_path.read_text().strip()) if status_path.exists() else 0
            r = subprocess.run([_at(), "run", str(CODE / app)], input=stdin, capture_output=True)
            if r.returncode != want_status or r.stdout != want_out:
                failed.append(name)
                print(f"FAIL {name}: status {r.returncode} (want {want_status})")
                print(f"  stdout: {r.stdout!r}")
                print(f"  want:   {want_out!r}")
                if r.returncode != want_status:
                    print("  stderr: " + r.stderr.decode(errors="replace").strip().replace("\n", "\n          "))
            else:
                print(f"ok   {name}")
            sys.stdout.flush()
    return failed


def main():
    parser = argparse.ArgumentParser(prog="tests")
    parser.add_argument("--build", action="store_true", help="build every root module first")
    parser.add_argument("groups", nargs="*")
    args = parser.parse_args()
    all_groups = _groups()
    unknown = [g for g in args.groups if g not in all_groups]
    if unknown:
        parser.error("unknown case group(s): " + ", ".join(unknown))
    failed = []
    if args.build:
        skip = {app for g in all_groups for app in _build_fails(CASES / g)}
        failed.extend("build " + f for f in build_roots(skip))
    for group in args.groups or all_groups:
        failed.extend(run_group(group))
    if failed:
        print(f"{len(failed)} failed:")
        for f in failed:
            print("  " + f)
        sys.exit(1)
    print("all passed")
