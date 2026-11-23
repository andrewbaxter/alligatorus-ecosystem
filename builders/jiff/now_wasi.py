"""jiff-now-wasi.atz: the now area under WASI preview 1 (now_native.py), through wasi-libc: the clocks are WASI's
`clock_time_get` (realtime, monotonic; precision 1, as Rust's std asks; wasi-libc's `clockid_t` is no integer: the
import is llvm-wasm32.atz's, typed by wasi-0.1.atz), its unsigned 64-bit nanoseconds into a heap cell; there
is no platform zone and no link (jiff's fallback `sys`). A file is opened under the preopened directories
(wasi-libc's `open`, as Rust's `fs::read` there); wasi-libc's `O_RDONLY` is `O_READ` (0x04000000), its `O_CLOEXEC`
0, its `EINTR` WASI's errno `intr`."""

from ..eco_mb import entry
from ..target_mb import pointer_at
from . import now_native

CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1


def _imports(builder, x):
    x.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
    x.append(builder.let("wasi", builder.import_local("wasi", "wasi-0.1.atz")))
    imported = builder.record(
        entry("module", builder.field(builder.use("wasi"), "module")),
        entry("name", builder.string("clock_time_get")),
        entry("ty", builder.field(builder.use("wasi"), "clock_time_get_t")),
    )
    x.append(
        builder.let("wasi_clock_time_get", builder.call(builder.field(builder.use("wasm32"), "import_fn"), imported))
    )


def _bodies(k):
    builder = k.builder

    def clock(clock_id, wrap):
        def nanos():
            cell = pointer_at(builder, k.cast(k.data("ns"), "t_u64_p"), builder.number(0))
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


def module(builder):
    return now_native.module(builder, now_native.Platform(now_native.Libc(0x04000000, 0, 27), _imports, _bodies))
