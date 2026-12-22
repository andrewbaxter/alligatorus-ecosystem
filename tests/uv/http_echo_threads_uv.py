"""The check of http_echo_threads_uv.att (`at test`; $OUT holds the built app): starts the echo server on a free port,
opens 16 connections at once, each sending four 20 KB messages and reading each back whole, then sends SIGTERM and
expects the server to exit 0 (every task destroyed, the heap check's count balanced)."""

import concurrent.futures
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

OUT = os.environ["OUT"]
CONNECTIONS = 16
MESSAGES = 4
SIZE = 20000
failures = []


def check(condition, what):
    if not condition:
        failures.append(what)
        print("FAIL", what)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def connect(port):
    deadline = time.monotonic() + 10
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=10)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def client(port, i):
    with connect(port) as connection:
        for message_index in range(MESSAGES):
            data = bytes((i * 31 + message_index * 7 + j) % 251 for j in range(SIZE))
            connection.sendall(data)
            got = b""
            while len(got) < SIZE:
                chunk = connection.recv(SIZE - len(got))
                if not chunk:
                    return "connection %d: closed after %d of %d bytes" % (i, len(got), SIZE)
                got += chunk
            if got != data:
                return "connection %d message %d: echo differs" % (i, message_index)
    return None


port = free_port()
# the exported binary made executable (a copy: the export is a plain file)
work = tempfile.mkdtemp()
app = os.path.join(work, "app")
shutil.copy(os.path.join(OUT, "app"), app)
os.chmod(app, os.stat(app).st_mode | stat.S_IXUSR)
server = subprocess.Popen([app], env={**os.environ, "PORT": str(port)})
try:
    with connect(port):
        pass
    with concurrent.futures.ThreadPoolExecutor(max_workers=CONNECTIONS) as pool:
        for result in pool.map(lambda i: client(port, i), range(CONNECTIONS)):
            check(result is None, result or "")
finally:
    server.send_signal(signal.SIGTERM)
    try:
        status = server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        status = "timeout"
check(status == 0, "server exit status %r" % (status,))
shutil.rmtree(work)
if failures:
    sys.exit(1)
print("ALL PASS")
