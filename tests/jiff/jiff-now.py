"""The check of jiff-<target>-test-now.att (`at test`; $OUT holds the built app, the target is the argument: llvm,
wasm or js): runs the app (builders/jiff/now_roots.py: `system_report`) under each `TZ` value of
jiff-now-expected.json (builders/jiff/now.py's NOW_TZ, its expectations from the real jiff: the second oracle) in a
scratch directory holding the expected file's files and links, with nothing else in the environment, and checks
its lines: `try_system` and `system` as expected, `monotonic` as the target has one (llvm, wasm) or not (js),
`now` a timestamp between two clock reads around the run, `zoned` an instant between them with the expected
annotation (jiff's text at `zoned_at`: the zone's name, or the offset of an unnamed or POSIX zone)."""

import calendar
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

TARGET = sys.argv[1]
OUT = os.environ["OUT"]
EXPECTED = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "jiff-now-expected.json")))
MONOTONIC = {"llvm": "some", "wasm": "some", "js": "none"}
# an instant as jiff prints it: date, time, optional fraction, offset (`Z` for UTC), then the annotation
INSTANT = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d(?::\d\d)?)(.*)$")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def instant(text):
    """The nanoseconds since the Unix epoch of `text` and the rest after its offset, or None."""
    m = INSTANT.match(text)
    if m is None:
        return None
    y, mo, d, h, mi, s = (int(g) for g in m.groups()[:6])
    nanos = int((m.group(7) or "").ljust(9, "0"))
    offset = 0
    if m.group(8) != "Z":
        sign = -1 if m.group(8)[0] == "-" else 1
        parts = [int(p) for p in m.group(8)[1:].split(":")]
        offset = sign * (parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0))
    seconds = calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) - offset
    return seconds * 1_000_000_000 + nanos, m.group(9)


def annotation(zoned):
    return instant(zoned)[1]


def command(app, scratch, value):
    """The app's command line and environment under the `TZ` bytes `value` (None: unset)."""
    env = {} if value is None else {b"TZ": value}
    if TARGET == "llvm":
        return [app], env
    if TARGET == "js":
        return [shutil.which("node"), app], env
    # wasmtime passes the guest no environment and no directory unless asked: the scratch directory at its own path
    argv = [shutil.which("wasmtime"), "--dir", scratch]
    if value is not None:
        argv += ["--env", "TZ=" + value.decode()]
    return argv + [app], {}


with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as scratch:
    scratch = os.path.realpath(scratch)
    app = os.path.join(scratch, "app")
    shutil.copy(os.path.join(OUT, "app"), app)
    os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
    for rel, fixture in EXPECTED["files"].items():
        os.makedirs(os.path.dirname(os.path.join(scratch, rel)), exist_ok=True)
        with open(os.path.join(scratch, rel), "wb") as f:
            f.write(bytes.fromhex(EXPECTED["fixtures"][fixture]))
    for rel, target in EXPECTED["links"].items():
        os.symlink(target, os.path.join(scratch, rel))
    for run in EXPECTED["runs"]:
        want = run["expect"][TARGET]
        if want is None:
            continue
        tz = run["tz"]
        value = None if tz is None else bytes.fromhex(tz["hex"]) if "hex" in tz else tz["text"].encode()
        if value is not None:
            value = value.replace(b"{dir}", scratch.encode())
        argv, env = command(app, scratch, value)
        t0 = time.time_ns()
        done = subprocess.run(argv, env=env, cwd=scratch, capture_output=True, timeout=60)
        t1 = time.time_ns()
        label = run["label"]
        check(
            done.returncode == 0, label + ": exit " + str(done.returncode) + " " + done.stderr.decode(errors="replace")
        )
        lines = done.stdout.decode(errors="replace").split("\n")
        check(len(lines) == 6 and lines[5] == "", label + ": lines " + repr(lines))
        if len(lines) != 6:
            continue
        got = dict(line.split(" ", 1) for line in lines[:5])
        check(got.get("try_system") == want["try_system"], label + ": try_system " + repr(got.get("try_system")))
        check(got.get("system") == want["system"], label + ": system " + repr(got.get("system")))
        check(got.get("monotonic") == MONOTONIC[TARGET], label + ": monotonic " + repr(got.get("monotonic")))
        now = instant(got.get("now", ""))
        # js's clock has milliseconds: the reads around the run are truncated to them
        floor = t0 - t0 % 1_000_000 if TARGET == "js" else t0
        check(now is not None and now[1] == "" and floor <= now[0] <= t1, label + ": now " + repr(got.get("now")))
        zoned = instant(got.get("zoned", ""))
        check(
            zoned is not None and floor <= zoned[0] <= t1 and zoned[1] == annotation(want["zoned_at"]),
            label + ": zoned " + repr(got.get("zoned")),
        )

print(len(fails), "failed")
sys.exit(1 if fails else 0)
