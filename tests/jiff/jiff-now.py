"""The check of jiff-<kit>-test-now[-<triple>].att (`at test`; $OUT holds the built app, the target is the argument:
the llvm app's triple, x86_64-unknown-linux-gnu or wasm32-unknown-wasi, or js): runs the app (builders/jiff/now_roots.py: `system_report`) under each `TZ` value of
jiff-now-expected.json (builders/jiff/now.py's NOW_TZ, its expectations from the real jiff: the second oracle) and
with `TZ` unset, in a scratch directory holding the expected file's files and links, with nothing else in the
environment, and checks its lines: `try_system` and `system` as expected, `monotonic` as the target has one (llvm,
wasm32) or not (js), `now` a timestamp between two clock reads around the run, `zoned` an instant between them with
the expected annotation (jiff's text at `zoned_at`: the zone's name, or the offset of an unnamed or POSIX zone).

An unset `TZ` reads the zone of the machine the check runs on, so its expectation is computed here (`unset_expect`)
by the port's rule (builders/jiff/now.py `system_get_force`, `system_read`): Linux reads `/etc/localtime` as jiff on
Unix does (a link whose UTF-8 target has a `zoneinfo/` names the database zone after the last one; else the file's
TZif data is an unnamed zone; else the system zone error), js looks node's `Intl` zone up in the database (else the
error), WASI has no system zone (the error). A database zone's report is the oracle's (the
expected file's `zones`, looked up ASCII case-insensitively as the database does); an unnamed zone's offsets are its
TZif data's (Python's `zoneinfo`) printed as jiff prints them."""

import calendar
import datetime
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zoneinfo

LINUX = "x86_64-unknown-linux-gnu"
WASI = "wasm32-unknown-wasi"
TARGET = sys.argv[1]
OUT = os.environ["OUT"]
EXPECTED = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "jiff-now-expected.json")))
MONOTONIC = {LINUX: "some", WASI: "some", "js": "none"}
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


def ascii_lower(text):
    return "".join(ch.lower() if "A" <= ch <= "Z" else ch for ch in text)


ZONES = {ascii_lower(name): (name, zone) for name, zone in EXPECTED["zones"].items()}
UNKNOWN = {
    "try_system": "err tz_system_failed_system_time_zone",
    "system": "Etc/Unknown",
    "annotation": annotation(EXPECTED["unknown_zoned_at"]),
}


def offset_text(seconds):
    """jiff's `Offset` display: `+00`, `±HH`, `±HH:MM` or `±HH:MM:SS`."""
    sign = "-" if seconds < 0 else "+"
    h, m, s = abs(seconds) // 3600, abs(seconds) // 60 % 60, abs(seconds) % 60
    if h == 0 and m == 0 and s == 0:
        return "+00"
    if h != 0 and m == 0 and s == 0:
        return "%s%02d" % (sign, h)
    if m != 0 and s == 0:
        return "%s%02d:%02d" % (sign, h, m)
    return "%s%02d:%02d:%02d" % (sign, h, m, s)


def offset_rounded(seconds):
    """jiff's Temporal offset annotation (`print_offset_rounded`): `±HH:MM`, the seconds rounded half up (to at most
    25:59, jiff's bound)."""
    sign = "-" if seconds < 0 else "+"
    h, m, s = abs(seconds) // 3600, abs(seconds) // 60 % 60, abs(seconds) % 60
    if s >= 30:
        h, m = (h + 1, 0) if m == 59 else (h, m + 1)
        if h > 25:
            h, m = 25, 59
    return "%s%02d:%02d" % (sign, h, m)


def db_expect(name):
    """The report of the database zone `name` (ASCII case-insensitive), None when the database has none."""
    found = ZONES.get(ascii_lower(name))
    if found is None:
        return None
    canonical, zone = found
    return {
        "try_system": "ok " + canonical + " " + zone["offsets"],
        "system": canonical,
        "annotation": annotation(zone["zoned_at"]),
    }


def unnamed_expect(data):
    """The report of the unnamed zone of the TZif `data`, None when it is no TZif data."""
    try:
        tz = zoneinfo.ZoneInfo.from_file(io.BytesIO(data))
    except ValueError:
        return None

    def offset(n):
        return int(datetime.datetime.fromtimestamp(n, tz).utcoffset().total_seconds())

    return {
        "try_system": "ok !unnamed " + " ".join(offset_text(offset(n)) for n in EXPECTED["report_seconds"]),
        "system": "!unnamed",
        "annotation": "[" + offset_rounded(offset(EXPECTED["zoned_at"])) + "]",
    }


def unset_expect():
    """The expected report of the app with `TZ` unset on this machine."""
    if TARGET == WASI:
        return UNKNOWN
    if TARGET == "js":
        intl = subprocess.run(
            [shutil.which("node"), "-e", "console.log(Intl.DateTimeFormat().resolvedOptions().timeZone)"],
            env={},
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout.strip()
        return db_expect(intl) or UNKNOWN
    path = b"/etc/localtime"
    try:
        target = os.readlink(path)
    except OSError:
        target = None
    if target is not None:
        try:
            name = target.decode("utf-8")
        except UnicodeDecodeError:
            name = None
        pos = -1 if name is None else name.rfind("zoneinfo/")
        named = None if pos < 0 else db_expect(name[pos + len("zoneinfo/") :])
        if named is not None:
            return named
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return UNKNOWN
    return unnamed_expect(data) or UNKNOWN


def command(app, scratch, value):
    """The app's command line and environment under the `TZ` bytes `value` (None: unset)."""
    env = {} if value is None else {b"TZ": value}
    if TARGET == LINUX:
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
    runs = [("unset", None, unset_expect())]
    for run in EXPECTED["runs"]:
        want = run["expect"][TARGET]
        if want is None:
            continue
        tz = run["tz"]
        value = bytes.fromhex(tz["hex"]) if "hex" in tz else tz["text"].encode()
        want = {"try_system": want["try_system"], "system": want["system"], "annotation": annotation(want["zoned_at"])}
        runs.append((run["label"], value.replace(b"{dir}", scratch.encode()), want))
    for label, value, want in runs:
        argv, env = command(app, scratch, value)
        t0 = time.time_ns()
        done = subprocess.run(argv, env=env, cwd=scratch, capture_output=True, timeout=60)
        t1 = time.time_ns()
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
            zoned is not None and floor <= zoned[0] <= t1 and zoned[1] == want["annotation"],
            label + ": zoned " + repr(got.get("zoned")),
        )

print(len(fails), "failed")
sys.exit(1 if fails else 0)
