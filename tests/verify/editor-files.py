"""Builds an editor module (its root export an `editor`) and writes the editor's files into a directory, read the way
merman reads them: `ExportRead` requests to `at serve` (run in an empty directory, so it compiles nothing itself) for
the compile `at build` stored.

    python3 -I tests/verify/editor-files.py MODULE.atz OUTDIR

The compiler is the `at` command on PATH, or the one `AT` names. Exits 1 when the build fails (printing its errors)."""

import base64
import json
import os
import pathlib
import subprocess
import sys
import tempfile

FILES = ["main.js", "main.js.map", "main.js.frames.json", "main.wasm", "main.wasm.map", "frames.json"]


def main():
    module = pathlib.Path(sys.argv[1]).resolve()
    out = pathlib.Path(sys.argv[2])
    at = os.environ.get("AT", "at")
    r = subprocess.run([at, "build", str(module)], capture_output=True, text=True)
    if r.returncode != 0:
        for line in (r.stdout + r.stderr).splitlines():
            if line.startswith('{"errors"'):
                print(line)
        sys.exit(1)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as empty:
        serve = subprocess.Popen(
            [at, "serve"],
            cwd=empty,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for i, name in enumerate(FILES):
            req = {
                "id": i + 1,
                "req": {
                    "export_read": {
                        "source": {"local": {"path": str(module)}},
                        "import_state": 0,
                        "path": ["files", name],
                    }
                },
            }
            serve.stdin.write(json.dumps(req) + "\n")
            serve.stdin.flush()
            while True:
                msg = json.loads(serve.stdout.readline())
                if "res" in msg and msg["res"]["id"] == i + 1:
                    break
            res = msg["res"]["res"]
            if "export_read" not in res:
                print(f"{name}: {res}")
                serve.kill()
                sys.exit(1)
            (out / name).write_bytes(base64.b64decode(res["export_read"]["bytes_base64"]))
        serve.stdin.close()
        serve.wait()


main()
