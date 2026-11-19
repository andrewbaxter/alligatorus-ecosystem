"""The check of http-test.att (`at test`; $OUT holds the built app): runs the app's server and client against real
sockets. A Python HTTP server (HTTP/1.0 responses with a Content-Length) serves a 1000 byte file for the app's
client to fetch (`peer done 0`); the app's own client reports `client done 0`. Raw requests to the app's server
check keep-alive and pipelining, bodies by length and chunked (with trailers), HEAD, 204, HTTP/1.0 closing, a
malformed head (400) and an oversized one (431, the connection closed), and an idle connection dropped at the
deadline; the server exits 0 on SIGTERM."""

import os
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
TIMEOUT_MS = 1500
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Conn:
    """A client connection reading responses through one buffer (pipelined responses arrive together)."""

    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buf = b""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.s.close()

    def sendall(self, data):
        self.s.sendall(data)

    def _more(self, what):
        chunk = self.s.recv(65536)
        if not chunk:
            raise EOFError("connection closed %s: %r" % (what, self.buf))
        self.buf += chunk

    def need(self, n):
        while len(self.buf) < n:
            self._more("inside a body")
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def line(self):
        while b"\r\n" not in self.buf:
            self._more("inside a line")
        out, _, self.buf = self.buf.partition(b"\r\n")
        return out

    def response(self, head_only=False):
        """One response: (status, headers, body); the body by Content-Length or chunked (none for HEAD)."""
        while b"\r\n\r\n" not in self.buf:
            self._more("before a head")
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        if head_only or status in (204, 304):
            return status, headers, b""
        if headers.get("transfer-encoding") == "chunked":
            body = b""
            while True:
                size = int(self.line().split(b";")[0], 16)
                if size == 0:
                    while self.line() != b"":
                        pass
                    break
                body += self.need(size)
                self.need(2)
            return status, headers, body
        return status, headers, self.need(int(headers.get("content-length", "0")))

    def closed(self):
        """Whether the peer closed the connection (nothing more to read)."""
        try:
            return self.buf == b"" and self.s.recv(100) == b""
        except (ConnectionResetError, socket.timeout):
            return True


def connect(port):
    return Conn(port)


root = tempfile.mkdtemp(prefix="http-test-")
app = root + "-app"
shutil.copy(os.path.join(OUT, "app"), app)
os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
with open(os.path.join(root, "data.bin"), "wb") as f:
    f.write(bytes(i % 251 for i in range(1000)))

peer_port = free_port()
peer = subprocess.Popen(
    [sys.executable, "-m", "http.server", str(peer_port), "--bind", "127.0.0.1", "--directory", root],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
deadline = time.monotonic() + 10
while time.monotonic() < deadline:
    try:
        socket.create_connection(("127.0.0.1", peer_port), timeout=1).close()
        break
    except OSError:
        time.sleep(0.05)

proc = subprocess.Popen(
    [app],
    cwd=root,
    env={**os.environ, "PEER_PORT": str(peer_port), "HTTP_TIMEOUT_MS": str(TIMEOUT_MS)},
    stdout=subprocess.PIPE,
)
lines = []
listening = threading.Event()
done = threading.Event()


def pump():
    for line in proc.stdout:
        lines.append(line.decode())
        if line.startswith(b"listening on"):
            listening.set()
        if line.startswith(b"peer done"):
            done.set()


threading.Thread(target=pump, daemon=True).start()
try:
    check(listening.wait(10), "the server prints listening")
    port = int(lines[0].split()[-1]) if lines else 0

    # keep-alive: two requests on one connection, then pipelined ones
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b == b"hello\n" and h.get("content-length") == "6", "GET /hello: %r %r" % (st, b))
        s.sendall(b"GET /missing HTTP/1.1\r\nHost: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 404 and b == b"not found\n", "second request on the connection: %r" % st)
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n\r\nGET /nobody HTTP/1.1\r\nHost: x\r\n\r\n")
        st1, _, b1 = s.response()
        st2, h2, b2 = s.response()
        check(st1 == 200 and b1 == b"hello\n" and st2 == 204 and b2 == b"", "pipelined requests: %r %r" % (st1, st2))
        check("content-length" not in h2, "204 has no length")

    # a body by length, echoed chunked
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\nX-Note:  spaced  \r\n\r\nhello")
        st, h, b = s.response()
        check(st == 200 and h.get("transfer-encoding") == "chunked", "echo is chunked: %r %r" % (st, h))
        check(
            b == b"POST /echo\nHost: x\nContent-Length: 5\nX-Note: spaced\nhello",
            "echo of a body by length (header values trimmed): %r" % b,
        )
        # a chunked body with an extension and trailers, on the same connection
        s.sendall(
            b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"3;ext=1\r\nabc\r\n2\r\nde\r\n0\r\nExpires: never\r\n\r\n"
        )
        st, h, b = s.response()
        check(b == b"POST /echo\nHost: x\nTransfer-Encoding: chunked\nabcde", "echo of a chunked body: %r" % b)
        # a chunked body split over packets
        for part in [
            b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n4\r\n",
            b"wx",
            b"yz\r\n0\r\n",
            b"\r\n",
        ]:
            s.sendall(part)
            time.sleep(0.05)
        st, h, b = s.response()
        check(b.endswith(b"\nwxyz"), "echo of a chunked body over several packets: %r" % b)

    # HEAD, then GET on the same connection
    with connect(port) as s:
        s.sendall(b"HEAD /hello HTTP/1.1\r\nHost: x\r\n\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st, h, b = s.response(head_only=True)
        check(st == 200 and h.get("content-length") == "6", "HEAD head: %r %r" % (st, h))
        st, h, b = s.response()
        check(st == 200 and b == b"hello\n", "GET after HEAD: %r %r" % (st, b))

    # HTTP/1.0: answered, then closed
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.0\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b == b"hello\n", "HTTP/1.0 request")
        check(s.closed(), "HTTP/1.0 connection closed")
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nConnection: close\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and s.closed(), "Connection: close honoured")

    # refused heads
    with connect(port) as s:
        s.sendall(b"garbage\r\n\r\n")
        st, h, b = s.response()
        check(st == 400 and s.closed(), "garbage is 400 and closed: %r" % st)
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nBad Name: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 400, "a header name with a space is 400: %r" % st)
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nX: " + b"a" * 20000 + b"\r\n\r\n")
        st, h, b = s.response()
        check(st == 431 and s.closed(), "an oversized head is 431 and closed: %r" % st)
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nContent-Length: abc\r\n\r\n")
        st, h, b = s.response()
        check(st == 400, "a bad Content-Length is 400: %r" % st)

    # an idle connection is dropped at the deadline
    with connect(port) as s:
        t0 = time.monotonic()
        idle = s.s.recv(100)
        waited = time.monotonic() - t0
    check(idle == b"" and TIMEOUT_MS / 1000 * 0.8 < waited < TIMEOUT_MS / 1000 * 4, "idle dropped: %.2fs" % waited)

    check(done.wait(30), "the client finishes")
    client_lines = [line for line in lines if line.startswith(("client", "peer", "check failed"))]
    check("client done 0\n" in lines, "the client's checks pass: %r" % client_lines)
    check("peer done 0\n" in lines, "the client's checks against the peer pass: %r" % client_lines)
    check(proc.poll() is None, "the server still runs")
    proc.send_signal(signal.SIGTERM)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        code = None
    check(code == 0, "SIGTERM stops the server with 0: %r" % code)
finally:
    proc.kill()
    proc.wait()
    peer.kill()
    peer.wait()
    shutil.rmtree(root)
    os.remove(app)

if fails:
    print("%d checks failed" % len(fails))
    sys.exit(1)
print("ok")
