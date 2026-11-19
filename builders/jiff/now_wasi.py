"""jiff-now-wasi.atz: the now area under WASI preview 1 (now_native.py), through wasi-libc: the clocks are WASI's
`clock_time_get` (realtime, monotonic; precision 1, as Rust's std asks; wasi-libc's `clockid_t` is no integer: the
import is llvm-wasm32.atz's, typed by wasi-0.1-llvm.atz), its unsigned 64-bit nanoseconds into a heap cell; there
is no platform zone and no link (jiff's fallback `sys`). A file is opened under the preopened directories
(wasi-libc's `open`, as Rust's `fs::read` there); wasi-libc's `O_RDONLY` is `O_READ` (0x04000000), its `O_CLOEXEC`
0, its `EINTR` WASI's errno `intr`."""

from ..eco_mb import p
from ..target_mb import ptr_at
from . import now_native

CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1


def _imports(e, x):
    x.append(e.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz")))
    x.append(e.let("wasi", e.import_local("wasi", "wasi-0.1-llvm.atz")))
    imported = e.rec(
        p("module", e.fld(e.v("wasi"), "module")),
        p("name", e.s("clock_time_get")),
        p("ty", e.fld(e.v("wasi"), "clock_time_get_t")),
    )
    x.append(e.let("wasi_clock_time_get", e.call(e.fld(e.v("wasm32"), "import_fn"), imported)))


def _bodies(k):
    e = k.e

    def clock(clock_id, wrap):
        def nanos():
            cell = ptr_at(e, k.cast(k.data("ns"), "t_u64_p"), e.n(0))
            reading = k.union("n_system_clock_reading", "nanos", k.wrap(cell, "i64"))
            return k.block(
                *k.fresh_bytes("ns", k.n(8, "usize")),
                k.call("wasi_clock_time_get", k.n(clock_id, "u32"), k.n(1, "u64"), k.cast(k.data("ns"), "t_u64_p")),
                k.leave(wrap(reading)),
            )

        return nanos

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda r: r),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda r: k.some("system_clock_reading", r)),
        "system_zone_default": lambda: k.block(k.leave(k.union("n_system_zone_default_kind", "none"))),
        "system_read_link": lambda: k.block(k.leave(k.none("bytes_buf"))),
    }


def module(e):
    return now_native.module(e, now_native.Platform(now_native.Libc(0x04000000, 0, 27), _imports, _bodies))
