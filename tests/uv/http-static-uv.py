"""The check of http-static-uv.att (`at test`; $OUT holds the built app): serves a scratch tree on a free port and
requests it over real sockets: index files, content types, HEAD, a 300 KB file whole, a directory redirect,
percent-decoding, the error statuses (404, 403, 405, 400, 431), 16 concurrent downloads; the server keeps
printing `HH:MM:SS UTC` lines every second while it serves."""

import concurrent.futures
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

OUT = os.environ["OUT"]
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def request(port, raw):
    """The raw response to the raw request bytes: (status, headers dict, body)."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(raw)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    headers = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        headers[k.strip().lower()] = v.strip()
    return status, headers, body


def get(port, path, method="GET"):
    return request(port, ("%s %s HTTP/1.1\r\nHost: localhost\r\n\r\n" % (method, path)).encode())


root = tempfile.mkdtemp(prefix="http-static-")
app = root + "-app"
shutil.copy(os.path.join(OUT, "app"), app)
os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
index = b"<!doctype html><title>hi</title>\n"
text = b"plain text\n"
big = os.urandom(300 * 1024)
with open(os.path.join(root, "index.html"), "wb") as f:
    f.write(index)
with open(os.path.join(root, "a.txt"), "wb") as f:
    f.write(text)
with open(os.path.join(root, "big.bin"), "wb") as f:
    f.write(big)
with open(os.path.join(root, "space name.txt"), "wb") as f:
    f.write(b"spaced\n")
os.mkdir(os.path.join(root, "sub"))
with open(os.path.join(root, "sub", "index.html"), "wb") as f:
    f.write(b"sub index\n")
with open(os.path.join(root, "sub", "style.css"), "wb") as f:
    f.write(b"body{}\n")

port = free_port()
proc = subprocess.Popen([app], cwd=root, env={**os.environ, "PORT": str(port)}, stdout=subprocess.PIPE)
lines = []
listening = threading.Event()


def pump():
    for line in proc.stdout:
        lines.append(line.decode())
        if line.startswith(b"listening on"):
            listening.set()


threading.Thread(target=pump, daemon=True).start()
try:
    check(listening.wait(10), "the server prints listening")
    check(lines and lines[0] == "listening on %d\n" % port, "listening line names the port: %r" % lines[:1])

    st, h, b = get(port, "/")
    check(st == 200 and b == index, "GET / serves index.html")
    check(h.get("content-type") == "text/html; charset=utf-8", "index content type: %r" % h.get("content-type"))
    check(h.get("content-length") == str(len(index)), "index length")
    check(h.get("connection") == "close", "connection close")

    st, h, b = get(port, "/a.txt")
    check(st == 200 and b == text and h.get("content-type") == "text/plain; charset=utf-8", "GET /a.txt")

    st, h, b = get(port, "/a.txt", "HEAD")
    check(st == 200 and b == b"" and h.get("content-length") == str(len(text)), "HEAD /a.txt")

    st, h, b = get(port, "/big.bin?x=1")
    check(st == 200 and b == big and h.get("content-type") == "application/octet-stream", "GET /big.bin whole")

    st, h, b = get(port, "/sub")
    check(st == 301 and h.get("location") == "/sub/", "directory redirect: %d %r" % (st, h.get("location")))
    st, h, b = get(port, "/sub/")
    check(st == 200 and b == b"sub index\n", "GET /sub/ index")
    st, h, b = get(port, "/sub/style.css")
    check(st == 200 and h.get("content-type") == "text/css; charset=utf-8", "GET /sub/style.css")

    st, h, b = get(port, "/space%20name.txt")
    check(st == 200 and b == b"spaced\n", "percent-decoded path")

    check(get(port, "/missing")[0] == 404, "missing is 404")
    check(get(port, "/sub/missing/")[0] == 404, "missing index is 404")
    check(get(port, "/../etc/passwd")[0] == 403, "dotdot is 403")
    check(get(port, "/%2e%2e/etc/passwd")[0] == 403, "encoded dotdot is 403")
    check(get(port, "/x%00")[0] == 400, "NUL escape is 400")
    check(get(port, "/x%zz")[0] == 400, "bad escape is 400")
    check(get(port, "/", "POST")[0] == 405, "POST is 405")
    check(get(port, "nopath")[0] == 400, "relative path is 400")
    check(request(port, b"garbage\r\n\r\n")[0] == 400, "garbage is 400")
    check(request(port, b"GET /" + b"a" * 9000 + b" HTTP/1.1\r\n\r\n")[0] == 431, "oversized head is 431")

    # A request head split over several packets.
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        for part in [b"GET /a", b".txt HTTP/1.1\r\n", b"Host: x\r\n", b"\r\n"]:
            s.sendall(part)
            time.sleep(0.05)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    check(data.startswith(b"HTTP/1.1 200 OK") and data.endswith(text), "head over several packets")

    # A client that leaves mid-download does not stop the server.
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(b"GET /big.bin HTTP/1.1\r\n\r\n")
        s.recv(100)

    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        results = list(pool.map(lambda _: get(port, "/big.bin"), range(16)))
    check(all(r[0] == 200 and r[2] == big for r in results), "16 concurrent downloads")

    time.sleep(3.5)
    ticks = [l for l in lines if re.fullmatch(r"\d\d:\d\d:\d\d UTC\n", l)]
    check(len(ticks) >= 3, "the time prints every second: %r" % lines[-6:])
    check(len(ticks) == len(lines) - 1, "stdout holds only the listening line and times: %r" % lines)
    check(proc.poll() is None, "the server still runs")
finally:
    proc.kill()
    proc.wait()
    shutil.rmtree(root)
    os.remove(app)

if fails:
    print("%d checks failed" % len(fails))
    sys.exit(1)
print("ok")
