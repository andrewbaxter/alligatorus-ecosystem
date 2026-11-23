"""The check of http-static-uv.att (`at test`; $OUT holds the built app): serves a scratch tree on a free port and
requests it over real sockets: index files, content types, HEAD (a missing file's too, bodiless), a 300 KB file whole,
a directory redirect, percent-decoding, `..` components (plain, encoded, through a subdirectory) and symbolic links
leaving the root (403), an absolute path (relative to the root: 404) and absolute-form targets (served by their path;
`https` 400), a redirect for a long path and for a path with a space (re-encoded), a control character in a path
(400), the error statuses (404, 403, 405 with `Allow`, 400, 431, a missing `Host`, a malformed version token 400, an
HTTP/2.0 version 505), a `Date` header (IMF-fixdate, the current time) on every response, keep-alive (two requests on
one connection, no `Connection: close`), pipelining (two requests sent at once), a POST with a body and one with
`Expect: 100-continue` (405 after the body is read away, the connection kept), HTTP/1.0 (`Connection: close`, then the
server closes), an idle connection dropped after the deadline, a slow download of 6 MiB lasting well past the timeout
(each write within it: whole) and a peer that stops reading dropped (the download cut), 16 concurrent downloads; the
server keeps printing `HH:MM:SS UTC` lines every second while it serves, and exits 0 on SIGTERM. A second server,
started with its stdout closed and a low descriptor limit, keeps serving after connections exhaust its descriptors.
`PORT` and `HTTP_TIMEOUT_MS` out of range (or not numbers) are a message on stdout and exit status 1."""

import concurrent.futures
import datetime
import email.utils
import os
import re
import resource
import shutil
import signal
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


class Peer:
    """A client connection reading responses one at a time, what arrives beyond one kept for the next."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.data = b""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.sock.close()

    def send(self, raw):
        self.sock.sendall(raw)

    def _fill(self, what):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise EOFError("closed inside %s: %r" % (what, self.data))
        self.data += chunk

    def response(self, head_only=False):
        """The next response: (status, headers dict, body); the body is read by its `Content-Length` (none for a HEAD
        or a 1xx), so the connection may serve another request."""
        while b"\r\n\r\n" not in self.data:
            self._fill("the head")
        head, _, self.data = self.data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        length = 0 if head_only or status < 200 else int(headers.get("content-length", "0"))
        while len(self.data) < length:
            self._fill("the body")
        body, self.data = self.data[:length], self.data[length:]
        return status, headers, body

    def closes(self):
        """Whether the server ends the connection (nothing more arrives but its end)."""
        try:
            return self.data == b"" and self.sock.recv(100) == b""
        except socket.timeout:
            return False


def request(port, raw, head_only=False):
    """The response to the raw request bytes on a fresh connection: (status, headers dict, body)."""
    with Peer(port) as s:
        s.send(raw)
        return s.response(head_only)


def get(port, path, method="GET"):
    return request(port, ("%s %s HTTP/1.1\r\nHost: localhost\r\n\r\n" % (method, path)).encode(), method == "HEAD")


root = tempfile.mkdtemp(prefix="http-static-")
app = root + "-app"
shutil.copy(os.path.join(OUT, "app"), app)
os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
index = b"<!doctype html><title>hi</title>\n"
text = b"plain text\n"
big = os.urandom(300 * 1024)
# past the socket buffers (tcp_wmem's maximum is 4 MiB): the server's writes wait on the reader
slow = os.urandom(6 * 1024 * 1024)
SLOW_RCVBUF = 4096
# the pace of the slow download: 6 MiB in about 3 s, a third of a 4 MiB send buffer (tcp_wmem's maximum) in 0.7 s
SLOW_RATE = 2 * 1000 * 1000
with open(os.path.join(root, "index.html"), "wb") as f:
    f.write(index)
with open(os.path.join(root, "a.txt"), "wb") as f:
    f.write(text)
with open(os.path.join(root, "big.bin"), "wb") as f:
    f.write(big)
with open(os.path.join(root, "slow.bin"), "wb") as f:
    f.write(slow)
with open(os.path.join(root, "space name.txt"), "wb") as f:
    f.write(b"spaced\n")
with open(os.path.join(root, "a..b.txt"), "wb") as f:
    f.write(b"dots\n")
os.symlink("a.txt", os.path.join(root, "link.txt"))
outside = root + "-outside"
os.mkdir(outside)
with open(os.path.join(outside, "f.txt"), "wb") as f:
    f.write(b"secret\n")
os.symlink(os.path.join(outside, "f.txt"), os.path.join(root, "escape.txt"))
os.symlink(outside, os.path.join(root, "outdir"))
os.mkdir(os.path.join(root, "sub"))
with open(os.path.join(root, "sub", "index.html"), "wb") as f:
    f.write(b"sub index\n")
with open(os.path.join(root, "sub", "style.css"), "wb") as f:
    f.write(b"body{}\n")
os.mkdir(os.path.join(root, "sp ace"))
with open(os.path.join(root, "sp ace", "index.html"), "wb") as f:
    f.write(b"spaced index\n")

port = free_port()
TIMEOUT_MS = 1000
proc = subprocess.Popen(
    [app], cwd=root, env={**os.environ, "PORT": str(port), "HTTP_TIMEOUT_MS": str(TIMEOUT_MS)}, stdout=subprocess.PIPE
)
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
    check("connection" not in h, "an HTTP/1.1 response keeps the connection: %r" % h.get("connection"))
    # the Date: an IMF-fixdate saying now
    date = h.get("date", "")
    check(
        re.fullmatch(
            r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d\d (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} "
            r"\d\d:\d\d:\d\d GMT",
            date,
        )
        is not None,
        "the Date is an IMF-fixdate: %r" % date,
    )
    if re.fullmatch(r".*GMT", date):
        skew = abs(
            (email.utils.parsedate_to_datetime(date) - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
        )
        check(skew < 5, "the Date says now: %r (%.0fs off)" % (date, skew))
    check("date" in get(port, "/missing")[1], "an error response has a Date")

    st, h, b = get(port, "/a.txt")
    check(st == 200 and b == text and h.get("content-type") == "text/plain; charset=utf-8", "GET /a.txt")

    st, h, b = get(port, "/a.txt", "HEAD")
    check(st == 200 and b == b"" and h.get("content-length") == str(len(text)), "HEAD /a.txt")
    with Peer(port) as s:
        s.send(b"HEAD /a.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        st, h, b = s.response(True)
        check(st == 200 and s.closes(), "a HEAD response is the head alone")
    st, h, b = get(port, "/missing", "HEAD")
    check(st == 404 and b == b"" and h.get("content-length") == "14", "HEAD of a missing file: %d %r" % (st, h))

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
    st, h, b = get(port, "/sp%20ace")
    check(st == 301 and h.get("location") == "/sp%20ace/", "a redirect re-encodes the path: %r" % h.get("location"))
    check(get(port, "/sp%20ace/")[0] == 200, "the re-encoded redirect resolves")
    st, h, b = get(port, "/sub%0d%0aX-Injected:%201")
    check(st == 400 and "x-injected" not in h, "a control character in the path is 400: %d" % st)

    st, h, b = get(port, "/a..b.txt")
    check(st == 200 and b == b"dots\n", "dots inside a name are no component")
    st, h, b = get(port, "/link.txt")
    check(st == 200 and b == text, "a link inside the root")
    check(get(port, "/escape.txt")[0] == 403, "a link leaving the root is 403")
    check(get(port, "/outdir/f.txt")[0] == 403, "a directory link leaving the root is 403")
    check(get(port, "/sub/..")[0] == 403, "a trailing dotdot is 403")
    check(get(port, "/sub/%2e%2e/%2e%2e/etc/passwd")[0] == 403, "an encoded dotdot through a subdirectory is 403")
    check(get(port, "/..%2f..%2fetc/passwd")[0] == 403, "an encoded slash before dotdot is 403")
    check(get(port, "/etc/passwd")[0] == 404, "an absolute path is relative to the root")
    st, h, b = get(port, "http://localhost/a.txt")
    check(st == 200 and b == text, "an absolute-form target is served by its path: %d" % st)
    st, h, b = get(port, "HTTP://localhost:%d" % port)
    check(st == 200 and b == index, "an absolute-form target of an authority alone is the root: %d" % st)
    st, h, b = get(port, "http://localhost?x=1")
    check(st == 200 and b == index, "an absolute-form target of an authority and a query is the root: %d" % st)
    check(get(port, "https://localhost/a.txt")[0] == 400, "an absolute-form target with another scheme is 400")
    check(get(port, "http:/a.txt")[0] == 400, "a target that is no path and no absolute-form is 400")
    long_path = "/sub" + "/." * 1500
    st, h, b = get(port, long_path)
    check(st == 301 and h.get("location") == long_path + "/" and b == b"", "a long redirect is whole")

    check(get(port, "/missing")[0] == 404, "missing is 404")
    check(get(port, "/sub/missing/")[0] == 404, "missing index is 404")
    check(get(port, "/../etc/passwd")[0] == 403, "dotdot is 403")
    check(get(port, "/%2e%2e/etc/passwd")[0] == 403, "encoded dotdot is 403")
    check(get(port, "/x%00")[0] == 400, "NUL escape is 400")
    check(get(port, "/x%zz")[0] == 400, "bad escape is 400")
    st, h, b = get(port, "/", "POST")
    check(st == 405 and h.get("allow") == "GET, HEAD", "POST is 405 with Allow: %d %r" % (st, h.get("allow")))
    check(get(port, "nopath")[0] == 400, "relative path is 400")
    check(request(port, b"garbage\r\n\r\n")[0] == 400, "garbage is 400")
    check(request(port, b"GET /a.txt HTTP/1.1x\r\nHost: x\r\n\r\n")[0] == 400, "a malformed version token is 400")
    with Peer(port) as s:
        s.send(b"GET /a.txt HTTP/2.0\r\nHost: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 505 and b == b"505 HTTP Version Not Supported\n" and s.closes(), "HTTP/2.0 is 505 and closes")
    check(request(port, b"GET /a.txt HTTP/1.1\r\n\r\n")[0] == 400, "a missing Host is 400")
    with Peer(port) as s:
        s.send(b"GET /" + b"a" * 9000 + b" HTTP/1.1\r\n\r\n")
        st, h, b = s.response()
        check(st == 431 and h.get("connection") == "close" and s.closes(), "oversized head is 431 and closes")

    # Keep-alive: two requests on one connection; pipelining: two sent at once.
    with Peer(port) as s:
        s.send(b"GET /a.txt HTTP/1.1\r\nHost: x\r\n\r\n")
        first = s.response()
        s.send(b"GET /sub/style.css HTTP/1.1\r\nHost: x\r\n\r\n")
        second = s.response()
        check(first[0] == 200 and first[2] == text and second[0] == 200 and second[2] == b"body{}\n", "keep-alive")
        s.send(b"GET /a.txt HTTP/1.1\r\nHost: x\r\n\r\nGET /missing HTTP/1.1\r\nHost: x\r\n\r\n")
        p1 = s.response()
        p2 = s.response()
        check(p1[0] == 200 and p1[2] == text and p2[0] == 404, "pipelined requests: %d %d" % (p1[0], p2[0]))
        s.send(b"GET /a.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and h.get("connection") == "close" and s.closes(), "Connection: close is honored")

    # A POST with a body: 405 once the body is read away, the connection kept; with Expect, the 100 first.
    with Peer(port) as s:
        s.send(b"POST /a.txt HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\nhello")
        st, h, b = s.response()
        check(st == 405 and h.get("allow") == "GET, HEAD" and b == b"405 Method Not Allowed\n", "POST with a body")
        s.send(b"GET /a.txt HTTP/1.1\r\nHost: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b == text, "the connection serves after the POST")
        s.send(b"POST /a.txt HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nExpect: 100-continue\r\n\r\n")
        st, h, b = s.response()
        check(st == 100, "Expect gets 100 Continue: %d" % st)
        s.send(b"abc")
        st, h, b = s.response()
        check(st == 405, "the expected body is read away, then 405: %d" % st)
        s.send(b"GET /a.txt HTTP/1.1\r\nHost: x\r\n\r\n")
        check(s.response()[0] == 200, "the connection serves after the expected body")

    # HTTP/1.0: the response says close, then the server closes.
    with Peer(port) as s:
        s.send(b"GET /a.txt HTTP/1.0\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b == text and h.get("connection") == "close" and s.closes(), "HTTP/1.0 closes")

    # A request head split over several packets.
    with Peer(port) as s:
        for part in [b"GET /a", b".txt HTTP/1.1\r\n", b"Host: x\r\n", b"\r\n"]:
            s.send(part)
            time.sleep(0.05)
        st, h, b = s.response()
    check(st == 200 and b == text, "head over several packets")

    # An idle connection is dropped once the deadline passes.
    with Peer(port) as s:
        t0 = time.monotonic()
        idle = s.sock.recv(100)
        waited = time.monotonic() - t0
    check(idle == b"" and TIMEOUT_MS / 1000 * 0.8 < waited < TIMEOUT_MS / 1000 * 4, "idle dropped: %.2fs" % waited)

    # A client that leaves mid-download does not stop the server.
    with Peer(port) as s:
        s.send(b"GET /big.bin HTTP/1.1\r\nHost: x\r\n\r\n")
        s.sock.recv(100)

    # A slow download: the reader, its receive buffer small, takes the body at a steady pace (SLOW_RATE bytes per
    # second) for far longer than the timeout in all. The server's send buffer fills and the kernel reports it
    # writable again only once about a third of it has drained, so the pace must keep that wait well inside the
    # timeout: each of the server's writes then completes within its own deadline and the file arrives whole.
    def slow_socket():
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SLOW_RCVBUF)
        sock.settimeout(10)
        sock.connect(("127.0.0.1", port))
        return sock

    with slow_socket() as sock:
        sock.sendall(b"GET /slow.bin HTTP/1.1\r\nHost: x\r\n\r\n")
        data = b""
        while b"\r\n\r\n" not in data:
            data += sock.recv(65536)
        head, _, data = data.partition(b"\r\n\r\n")
        t0 = time.monotonic()
        while len(data) < len(slow):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
            due = t0 + len(data) / SLOW_RATE
            now = time.monotonic()
            if due > now:
                time.sleep(due - now)
        took = time.monotonic() - t0
    check(head.startswith(b"HTTP/1.1 200"), "the slow download starts: %r" % head[:40])
    check(data == slow and took > 2 * TIMEOUT_MS / 1000, "the slow download is whole past the timeout: %.1fs" % took)

    # A peer that stops reading is dropped once a write waits past the timeout: the download is cut.
    with slow_socket() as sock:
        sock.sendall(b"GET /slow.bin HTTP/1.1\r\nHost: x\r\n\r\n")
        time.sleep(3 * TIMEOUT_MS / 1000)
        data = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        except (ConnectionResetError, socket.timeout):
            pass
    check(0 < len(data) < len(slow) + 200, "a peer that stops reading is cut: %d bytes" % len(data))

    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        results = list(pool.map(lambda _: get(port, "/big.bin"), range(16)))
    check(all(r[0] == 200 and r[2] == big for r in results), "16 concurrent downloads")

    time.sleep(3.5)
    ticks = [ln for ln in lines if re.fullmatch(r"\d\d:\d\d:\d\d UTC\n", ln)]
    check(len(ticks) >= 3, "the time prints every second: %r" % lines[-6:])
    check(len(ticks) == len(lines) - 1, "stdout holds only the listening line and times: %r" % lines)
    check(proc.poll() is None, "the server still runs")
    proc.send_signal(signal.SIGTERM)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        code = None
    check(code == 0, "SIGTERM stops the server with 0: %r" % code)

    # PORT and HTTP_TIMEOUT_MS out of range: a message, exit status 1.
    for env, message in [
        ({"PORT": "0"}, "PORT must be a number from 1 to 65535\n"),
        ({"PORT": "70000"}, "PORT must be a number from 1 to 65535\n"),
        ({"PORT": "80a"}, "PORT must be a number from 1 to 65535\n"),
        ({"PORT": str(port), "HTTP_TIMEOUT_MS": "0"}, "HTTP_TIMEOUT_MS must be a number from 1 to 86400000\n"),
        ({"PORT": str(port), "HTTP_TIMEOUT_MS": "86400001"}, "HTTP_TIMEOUT_MS must be a number from 1 to 86400000\n"),
    ]:
        bad = subprocess.run([app], cwd=root, env={**os.environ, **env}, stdout=subprocess.PIPE, timeout=10)
        check(
            bad.returncode == 1 and bad.stdout.decode() == message,
            "%r exits 1 with a message: %r %r" % (env, bad.returncode, bad.stdout),
        )

    # Closed stdout, few descriptors: connections beyond the limit are dropped, the server keeps serving.
    port2 = free_port()

    def limited():
        os.close(1)
        resource.setrlimit(resource.RLIMIT_NOFILE, (40, 40))

    proc2 = subprocess.Popen([app], cwd=root, env={**os.environ, "PORT": str(port2)}, preexec_fn=limited)
    try:
        deadline = time.monotonic() + 10
        up = False
        while not up and time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port2), timeout=1).close()
                up = True
            except OSError:
                time.sleep(0.05)
        check(up, "the limited server listens")
        held = []
        for _ in range(80):
            try:
                held.append(socket.create_connection(("127.0.0.1", port2), timeout=2))
            except OSError:
                pass
        time.sleep(0.5)
        for c in held:
            c.close()
        time.sleep(0.5)
        served = 0
        for _ in range(5):
            try:
                st, h, b = get(port2, "/a.txt")
                served += st == 200 and b == text
            except OSError:
                pass
        check(served == 5, "the limited server serves after exhaustion: %d of 5" % served)
        check(proc2.poll() is None, "the limited server still runs")
        proc2.send_signal(signal.SIGTERM)
        try:
            code2 = proc2.wait(10)
        except subprocess.TimeoutExpired:
            code2 = None
        check(code2 == 0, "SIGTERM stops the limited server with 0: %r" % code2)
    finally:
        proc2.kill()
        proc2.wait()
finally:
    proc.kill()
    proc.wait()
    shutil.rmtree(root)
    shutil.rmtree(outside)
    os.remove(app)

if fails:
    print("%d checks failed" % len(fails))
    sys.exit(1)
print("ok")
