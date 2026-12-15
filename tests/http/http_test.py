"""The check of http_test.att and http_test_instrumented.att (`at test`; $OUT holds the built app, the argument says
which: `full` or `cost`): runs the app's server (and client) against real sockets.

`full` (http_test.atz, over the plain http.atz): a Python peer serves the app's client `/data.bin` (1000 bytes,
HTTP/1.0 with a Content-Length), `/close` (a body running until it closes), `/nosp` (a status line without the space
before an empty reason), status lines the app refuses (`/bad-digits`, `/low-status`, `/reason-unspaced`), `/early` (a
102, then the 200), `/notmod` (a 304 declaring a length), `/expect` (100 Continue once the head with `Expect` arrived,
then the chunked body read, then 200), `/te-gzip-chunked` and `/te-gzip` (`Transfer-Encoding` with a coding before
`chunked`, and without `chunked`: until close) and `/sink` (an 8 MiB body, chunked or by length, through a small
receive buffer, read only once the app prints `sink pending`: its write suspended with the rest copied and its buffer
overwritten; 200 when every byte is the pattern, twice): `peer done 0`; the app's own client reports `client done 0`
and `errors done 0` (its failures checked by error kind). Raw requests to the app's server check keep-alive and
pipelining, empty lines before a request line, `Connection` lists, bodies by length (larger than the app's buffer too:
the rest discarded) and chunked (with trailers, an extension after whitespace), `Expect: 100-continue` (the 100 before
the body is sent; `/reject`'s 417 instead, the connection closed), HEAD, 204, HTTP/1.0 closing, heads split over
packets and refusals (400 and the connection closed): garbage, a header name with a space, a bad, duplicate-differing
or listed Content-Length (one of 20 digits or over the u64 range among them; 19 digits and the u64 maximum are
accepted, the body then stalled), Content-Length with Transfer-Encoding, `chunked` twice or not last, an HTTP/1.0
request with Transfer-Encoding, an HTTP/1.1 request without `Host` or any with two, a `Host` value that is no
host[:port] (valid ones accepted), CR or LF in the request line, a malformed version token, malformed chunk sizes and
a chunk line over the buffer; a well-formed version other than 1.x is 505, a coding before `chunked` 501, an oversized
head 431; an idle connection, a body stalled past the deadline and one cut by EOF are dropped without the server
failing.

`cost` (http_test_instrumented.atz, the server alone over http.atz's library_instrumented): a long head arriving a byte at a
time is parsed once (the server's `/cost`). Either server exits 0 on SIGTERM (its heap balanced: the test platform
layer's check)."""

import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import socketserver
import threading
import time

OUT = os.environ["OUT"]
# what the app is: "full" (http_test.atz: the server and the client) or "cost" (http_test_instrumented.atz: the server
# alone, with `/cost`)
MODE = sys.argv[1]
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
        if head_only or status in (204, 304) or status < 200:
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


CLOSE_BODY = b"until the peer closes\n"
# the length of the head sent a byte at a time (the app's buffer holds 16384)
COST_HEAD = 16000
DATA = bytes(i % 251 for i in range(1000))
# what the app writes to `/sink` (test_app.SINK_LEN bytes, byte i is i % 251) and the peer's receive buffer while it
# reads it: the peer reads a body only once the app prints `sink pending` (its write suspended with the rest copied,
# its buffer overwritten), released per line to the peer through `sink_pending`
SINK_LEN = 8 * 1024 * 1024 + 1
SINK = bytes(i % 251 for i in range(251)) * (SINK_LEN // 251) + bytes(i % 251 for i in range(SINK_LEN % 251))
SINK_RCVBUF = 4096
sink_pending = threading.Semaphore(0)
# what each `/sink` request ended as: whether its body was the pattern
sinks = []
# what the `/expect` request did: the head alone arrived with its expectation, then the body after the 100
expects = []


def tcp_wmem_max():
    """The most a TCP socket's send buffer grows to (net.ipv4.tcp_wmem's maximum)."""
    with open("/proc/sys/net/ipv4/tcp_wmem") as f:
        return int(f.read().split()[2])


STATUS_LINES = {
    b"/bad-digits": b"HTTP/1.1 2x0 OK",
    b"/low-status": b"HTTP/1.1 099 Low",
    b"/reason-unspaced": b"HTTP/1.1 200OK",
}


class Peer(socketserver.BaseRequestHandler):
    """The peer the app's client fetches from: one request per connection, then the connection closed."""

    # `buf` is a bytearray: appending and taking from its front are amortized constant, so an 8 MiB body read in
    # small pieces stays well inside the app's deadline
    def more(self):
        chunk = self.request.recv(65536)
        if not chunk:
            raise EOFError("the app closed inside a request")
        self.buf += chunk

    def need(self, n):
        while len(self.buf) < n:
            self.more()
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def line(self):
        while b"\r\n" not in self.buf:
            self.more()
        at = self.buf.index(b"\r\n")
        out = bytes(self.buf[:at])
        del self.buf[: at + 2]
        return out

    def chunked(self):
        """A chunked body read whole (no trailers)."""
        parts = []
        while True:
            size = int(self.line(), 16)
            if size == 0:
                self.line()
                break
            parts.append(self.need(size))
            self.need(2)
        return b"".join(parts)

    def sink(self, head):
        """The body of a `/sink` request, read once the app's `sink pending` arrived, and whether it is the
        pattern."""
        if not sink_pending.acquire(timeout=30):
            sinks.append("no sink pending")
            return b"HTTP/1.1 500 Wrong\r\nContent-Length: 0\r\n\r\n"
        if b"transfer-encoding: chunked" in head.lower():
            body = self.chunked()
        else:
            body = self.need(SINK_LEN)
        sinks.append(body == SINK)
        return b"HTTP/1.1 %s\r\nContent-Length: 0\r\n\r\n" % (b"200 OK" if body == SINK else b"500 Wrong")

    def handle(self):
        self.buf = bytearray()
        while b"\r\n\r\n" not in self.buf:
            chunk = self.request.recv(65536)
            if not chunk:
                return
            self.buf += chunk
        at = self.buf.index(b"\r\n\r\n")
        head = bytes(self.buf[:at])
        del self.buf[: at + 4]
        target = head.split(b" ")[1]
        if target == b"/sink":
            out = self.sink(head)
        elif target in STATUS_LINES:
            out = STATUS_LINES[target] + b"\r\nContent-Length: 0\r\n\r\n"
        elif target == b"/data.bin":
            out = b"HTTP/1.0 200 OK\r\nContent-Length: %d\r\n\r\n" % len(DATA) + DATA
        elif target == b"/close":
            out = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n" + CLOSE_BODY
        elif target == b"/nosp":
            out = b"HTTP/1.1 200\r\nContent-Length: 2\r\n\r\nok"
        elif target == b"/early":
            out = b"HTTP/1.1 102 Processing\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
        elif target == b"/notmod":
            out = b"HTTP/1.1 304 Not Modified\r\nContent-Length: 5\r\n\r\n"
        elif target == b"/expect":
            # the body must not have been sent before the 100: nothing is buffered past the head
            expects.append(b"expect: 100-continue" in head.lower() and self.buf == bytearray())
            self.request.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            expects.append(self.chunked() == b"abc")
            out = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
        elif target == b"/te-gzip-chunked":
            out = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip, chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"
        elif target == b"/te-gzip":
            out = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\nabc"
        else:
            out = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"
        self.request.sendall(out)


class PeerServer(socketserver.ThreadingTCPServer):
    """The peer's listener, its receive buffer small (what accepted connections inherit), so a large body the app
    writes does not fit the socket buffers at once."""

    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SINK_RCVBUF)
        super().server_bind()


def refused(port, data, what, pause=0.0, status=400):
    """`data` (bytes, or a list of parts sent `pause` apart) is answered `status` and the connection closed."""
    with connect(port) as s:
        for part in data if isinstance(data, list) else [data]:
            s.sendall(part)
            time.sleep(pause)
        try:
            st, h, b = s.response()
        except (EOFError, ConnectionResetError) as err:
            check(False, "%s: no response (%r)" % (what, err))
            return
        check(st == status and s.closed(), "%s is %d and closed: %r" % (what, status, st))


def dropped(port, data, what, eof):
    """`data` (a head and part of its body) gets no response; the connection is dropped (at the deadline, or at
    once when `eof` shuts the write side)."""
    with connect(port) as s:
        s.sendall(data)
        if eof:
            s.s.shutdown(socket.SHUT_WR)
        t0 = time.monotonic()
        try:
            got = s.s.recv(100)
        except ConnectionResetError:
            got = b""
        waited = time.monotonic() - t0
    check(got == b"", "%s: no response: %r" % (what, got))
    limit = 0.8 * TIMEOUT_MS / 1000 if eof else TIMEOUT_MS / 1000 * 4
    check(
        waited < limit if eof else TIMEOUT_MS / 1000 * 0.8 < waited < limit, "%s: dropped after %.2fs" % (what, waited)
    )


def full(port):
    """The checks of http_test.atz: the raw requests, then what its client reports."""
    # the sink bodies cannot sit in the socket buffers whole: the app's send buffer at its largest and the peer's
    # receive buffer (the kernel doubles what is set, and admits about as much again) hold less
    check(SINK_LEN > tcp_wmem_max() + 4 * SINK_RCVBUF, "the sink body exceeds the socket buffers")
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

    # empty lines before a request line are dropped (RFC 9112 2.2)
    with connect(port) as s:
        s.sendall(b"\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n\r\n\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st1, _, b1 = s.response()
        st2, _, b2 = s.response()
        check(st1 == 200 and b1 == b"hello\n" and st2 == 200 and b2 == b"hello\n", "leading CRLFs: %r %r" % (st1, st2))

    # Expect: 100-continue: the 100 comes before the body is sent, once; the body then echoed
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: 5\r\n\r\n")
        first, second = s.line(), s.line()
        check(first == b"HTTP/1.1 100 Continue" and second == b"", "100 Continue first: %r %r" % (first, second))
        s.sendall(b"hello")
        st, h, b = s.response()
        check(st == 200 and b.endswith(b"\nhello"), "the body after the 100 is echoed: %r %r" % (st, b))
        # a request without the expectation on the same connection gets no 100
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\nhi")
        st, h, b = s.response()
        check(st == 200 and b.endswith(b"\nhi"), "no 100 without Expect: %r %r" % (st, b))
    # the final response instead of the 100: 417, the connection closed without the body
    with connect(port) as s:
        s.sendall(b"POST /reject HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: 5\r\n\r\n")
        st, h, b = s.response()
        check(st == 417 and h.get("connection") == "close" and s.closed(), "417 instead of 100, closed: %r" % st)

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
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and s.closed(), "Connection: close honoured")

    # refused heads
    with connect(port) as s:
        s.sendall(b"garbage\r\n\r\n")
        st, h, b = s.response()
        check(st == 400 and s.closed(), "garbage is 400 and closed: %r" % st)
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nBad Name: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 400, "a header name with a space is 400: %r" % st)
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nX: " + b"a" * 20000 + b"\r\n\r\n")
        st, h, b = s.response()
        check(st == 431 and s.closed(), "an oversized head is 431 and closed: %r" % st)
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n")
        st, h, b = s.response()
        check(st == 400, "a bad Content-Length is 400: %r" % st)

    # a body larger than the app's buffer: the rest discarded, the connection serving the next request
    with connect(port) as s:
        big = 100000
        s.sendall(b"POST /hello HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % big + b"z" * big)
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st1, _, b1 = s.response()
        st2, _, b2 = s.response()
        check(
            st1 == 200 and b1 == b"hello\n" and st2 == 200 and b2 == b"hello\n",
            "body past the buffer: %r %r" % (st1, st2),
        )
    # a chunked body past the buffer, discarded too
    with connect(port) as s:
        chunk = b"y" * 30000
        s.sendall(
            b"POST /hello HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
            + (b"%x\r\n" % len(chunk) + chunk + b"\r\n") * 4
            + b"0\r\n\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n"
        )
        st1, _, _ = s.response()
        st2, _, b2 = s.response()
        check(st1 == 200 and st2 == 200 and b2 == b"hello\n", "chunked body past the buffer: %r %r" % (st1, st2))

    # Content-Length: the same number repeated (a list, or two headers) is one length
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 3, 3\r\nContent-Length: 3\r\n\r\nabc")
        st, h, b = s.response()
        check(st == 200 and b.endswith(b"\nabc"), "a repeated equal Content-Length: %r %r" % (st, b))
    refused(
        port,
        b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nContent-Length: 4\r\n\r\nabcd",
        "differing Content-Lengths",
    )
    refused(
        port, b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 3, 4\r\n\r\nabcd", "a differing Content-Length list"
    )
    refused(port, b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: +3\r\n\r\nabc", "a signed Content-Length")
    # any digit count fitting a u64 is a length (the body then stalls: dropped at the deadline); past the u64 range
    # or 20 digits is refused
    for length in [b"1000000000000000000", b"18446744073709551615"]:
        dropped(
            port,
            b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: " + length + b"\r\n\r\nabc",
            "a Content-Length of %d digits" % len(length),
            False,
        )
    for length in [b"18446744073709551616", b"100000000000000000000"]:
        refused(
            port,
            b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: " + length + b"\r\n\r\nabc",
            "a Content-Length past the u64 range (%d digits)" % len(length),
        )
    refused(
        port,
        b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
        "Content-Length with Transfer-Encoding",
    )
    # a coding the library does not decode is 501 (RFC 9112 7); chunked twice, or not last, cannot frame a body
    refused(
        port,
        b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n",
        "a coding before chunked",
        status=501,
    )
    refused(
        port, b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked, chunked\r\n\r\n0\r\n\r\n", "chunked twice"
    )
    refused(
        port, b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked, gzip\r\n\r\n0\r\n\r\n", "chunked not last"
    )
    refused(port, b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: gzip\r\n\r\nabc", "a coding without chunked")
    # an HTTP/1.0 recipient cannot frame a Transfer-Encoding (RFC 9112 6.1)
    refused(
        port,
        b"POST /echo HTTP/1.0\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
        "HTTP/1.0 with Transfer-Encoding",
    )
    # Host (RFC 9112 3.2): exactly one in HTTP/1.1, at most one in HTTP/1.0
    refused(port, b"GET /hello HTTP/1.1\r\n\r\n", "an HTTP/1.1 request without Host")
    refused(port, b"GET /hello HTTP/1.1\r\nHost: x\r\nHost: y\r\n\r\n", "two Host headers")
    refused(port, b"GET /hello HTTP/1.0\r\nHost: x\r\nHost: x\r\n\r\n", "two Host headers in HTTP/1.0")
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nhOsT: x\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b == b"hello\n", "Host matched case-insensitively: %r" % st)
    # the Host value: a uri-host with an optional port (RFC 9112 3.2): a reg-name, an IP-literal, a port, an empty port
    for host in [b"example.com:8080", b"[::1]", b"[::1]:80", b"x:", b"a-b.c_d~e%41", b""]:
        with connect(port) as s:
            s.sendall(b"GET /hello HTTP/1.1\r\nHost: " + host + b"\r\n\r\n")
            st, h, b = s.response()
            check(st == 200 and b == b"hello\n", "Host %r is valid: %r" % (host, st))
    for host in [b"bad host", b"[zz]", b"x:8o", b"a/b", b"[::1", b"x@y", b"x:1:2"]:
        refused(port, b"GET /hello HTTP/1.1\r\nHost: " + host + b"\r\n\r\n", "Host %r" % host)
    # CR or LF inside the request line, bad versions
    refused(port, b"G\rET /hello HTTP/1.1\r\nHost: x\r\n\r\n", "CR in the method")
    refused(port, b"GET /hel\nlo HTTP/1.1\r\nHost: x\r\n\r\n", "LF in the target")
    refused(port, b"GET /hel\rlo HTTP/1.1\r\nHost: x\r\n\r\n", "CR in the target")
    refused(port, b"GET /hello HTTP/1.1\rX\r\nHost: x\r\n\r\n", "CR in the version")
    refused(port, b"GET /hello X-Bad: a\r\nb HTTP/1.1\r\nHost: x\r\n\r\n", "a header in the request line")
    # a malformed version token is 400; a well-formed version other than 1.x is 505 (RFC 9110 15.6.6)
    for version in [b"http/1.1", b"HTTP/1.1x", b"HTTP/1.", b"HTTP/11", b"HTTP/1.1.1", b"HTTP/x.1"]:
        refused(port, b"GET /hello " + version + b"\r\nHost: x\r\n\r\n", "version %r" % version)
    for version in [b"HTTP/2.0", b"HTTP/0.9", b"HTTP/3.1"]:
        refused(port, b"GET /hello " + version + b"\r\nHost: x\r\n\r\n", "version %r" % version, status=505)
    refused(port, b"GET /hello HTTP/1.1\r\nHost: x\r\nX: a\rb\r\n\r\n", "a bare CR in a header value")
    # chunk sizes: whitespace before an extension is allowed, nothing else after the digits
    with connect(port) as s:
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n3 ;a=b\r\nabc\r\n0\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and b.endswith(b"\nabc"), "a chunk size with whitespace before its extension: %r %r" % (st, b))
    for size in [b"zz", b"3 4", b"", b"3 ", b"-3", b"1" * 17, b"0x3"]:
        refused(
            port,
            b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n" + size + b"\r\nabc\r\n0\r\n\r\n",
            "chunk size %r" % size,
        )
    # a chunk line over the buffer (its extension) is malformed (400), not an oversized head
    refused(
        port,
        b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n3;ext="
        + b"e" * 20000
        + b"\r\nabc\r\n0\r\n\r\n",
        "a chunk line over the buffer",
    )

    # Connection: a comma list of tokens, case-insensitive
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nConnection: keep-alive, Close\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and s.closed(), "Connection: keep-alive, Close closes")
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nConnection: foo\r\nConnection: bar ,close\r\n\r\n")
        st, h, b = s.response()
        check(st == 200 and s.closed(), "close in a second Connection header closes")
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.0\r\nConnection: foo, Keep-Alive\r\n\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st1, _, _ = s.response()
        st2, _, b2 = s.response()
        check(st1 == 200 and st2 == 200 and b2 == b"hello\n", "HTTP/1.0 with Keep-Alive in a list stays open")
    with connect(port) as s:
        s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\nConnection: closed\r\n\r\nGET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
        st1, _, _ = s.response()
        st2, _, _ = s.response()
        check(st1 == 200 and st2 == 200, "Connection: closed is not close")

    # a head split over packets, inside its request line and a header
    with connect(port) as s:
        for part in [b"GE", b"T /hel", b"lo HTTP/1", b".1\r\nHo", b"st: x\r", b"\n", b"\r\n"]:
            s.sendall(part)
            time.sleep(0.05)
        st, h, b = s.response()
        check(st == 200 and b == b"hello\n", "a head over several packets: %r" % st)

    # a body stalled past the deadline, and one cut by the peer's EOF: dropped, the server running on
    dropped(port, b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 10\r\n\r\nabc", "a stalled body", False)
    dropped(port, b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 10\r\n\r\nabc", "a body cut by EOF", True)
    dropped(
        port, b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nab", "a chunk cut by EOF", True
    )

    # an idle connection is dropped at the deadline
    with connect(port) as s:
        t0 = time.monotonic()
        idle = s.s.recv(100)
        waited = time.monotonic() - t0
    check(idle == b"" and TIMEOUT_MS / 1000 * 0.8 < waited < TIMEOUT_MS / 1000 * 4, "idle dropped: %.2fs" % waited)

    check(done.wait(30), "the client finishes")
    client_lines = [line for line in lines if line.startswith(("client", "peer", "errors", "check failed"))]
    check("client done 0\n" in lines, "the client's checks pass: %r" % client_lines)
    check("peer done 0\n" in lines, "the client's checks against the peer pass: %r" % client_lines)
    check("errors done 0\n" in lines, "the client's failures have their kinds: %r" % client_lines)
    check(sinks == [True, True], "the sink bodies arrived whole, from the write's copy: %r" % sinks)
    check(expects == [True, True], "the expecting request sent its body after the 100: %r" % expects)


def cost(port):
    """The check of http_test_instrumented.atz (the server alone): what parsing a slow sender's head costs."""
    # a long head arriving a byte at a time (in at least 250 separate sends): parsed once, each position searched for
    # the terminator at most once (the server's `x-cost`: codec runs, positions searched), whatever the reads were
    pad = b"X-Pad: " + b"p" * (COST_HEAD - 64) + b"\r\n"
    head = b"GET /cost HTTP/1.1\r\nHost: x\r\n" + pad + b"\r\n"
    with connect(port) as s:
        s.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for i in range(len(head)):
            s.sendall(head[i : i + 1])
            if i % 64 == 63:
                time.sleep(0.001)
        st, h, b = s.response()
        cost = [int(x) for x in h.get("x-cost", "-1 -1").split()]
        check(
            st == 200 and cost[0] == 1 and 0 <= cost[1] <= len(head),
            "a %d-byte head a byte at a time: one parse, at most one look per byte: %r %r" % (len(head), st, cost),
        )


root = tempfile.mkdtemp(prefix="http-test-")
app = root + "-app"
shutil.copy(os.path.join(OUT, "app"), app)
os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
peer = PeerServer(("127.0.0.1", 0), Peer)
peer_port = peer.server_address[1]
threading.Thread(target=peer.serve_forever, daemon=True).start()
dead_port = free_port()

proc = subprocess.Popen(
    [app],
    cwd=root,
    env={**os.environ, "PEER_PORT": str(peer_port), "DEAD_PORT": str(dead_port), "HTTP_TIMEOUT_MS": str(TIMEOUT_MS)},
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
        if line.startswith(b"errors done"):
            done.set()
        if line == b"sink pending\n":
            sink_pending.release()


threading.Thread(target=pump, daemon=True).start()
try:
    check(listening.wait(10), "the server prints listening")
    port = int(lines[0].split()[-1]) if lines else 0
    if MODE == "cost":
        cost(port)
    else:
        full(port)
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
    peer.shutdown()
    shutil.rmtree(root)
    os.remove(app)

if fails:
    print("%d checks failed" % len(fails))
    sys.exit(1)
print("ok")
