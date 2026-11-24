"""jiff-now-wasi.atz: the now area under WASI preview 1 (now_native.py), through wasi-libc: the clocks are WASI's
`clock_time_get` (realtime, monotonic; precision 1, as Rust's std asks; wasi-libc's `clockid_t` is no integer: the
import is llvm-wasm32.atz's, typed by wasi-0.1.atz), its unsigned 64-bit nanoseconds into a heap cell; there
is no platform zone and no link (jiff's fallback `sys`). A file is opened under the preopened directories
(wasi-libc's `open`, as Rust's `fs::read` there); wasi-libc's `O_RDONLY` is `O_READ` (0x04000000), its `O_CLOEXEC`
0, its `EINTR` WASI's errno `intr`."""

from ..source_builder import entry
from ..target_builder import pointer_at
from . import now_native

CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1


def _imports(builder, statements):
    statements.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
    statements.append(builder.let("wasi", builder.import_local("wasi", "wasi-0.1.atz")))
    imported = builder.record(
        entry("module", builder.field(builder.use("wasi"), "module")),
        entry("name", builder.string("clock_time_get")),
        entry("type", builder.field(builder.use("wasi"), "clock_time_get_type")),
    )
    statements.append(
        builder.let(
            "wasi_clock_time_get", builder.call(builder.field(builder.use("wasm32"), "import_function"), imported)
        )
    )


def _bodies(code):
    builder = code.builder

    def clock(clock_id, wrap):
        def nanos():
            cell = pointer_at(builder, code.cast(code.data("nanoseconds"), "type_u64_pointer"), builder.number(0))
            reading = code.union("enum_system_clock_reading", "nanos", code.wrap(cell, "i64"))
            return code.block(
                *code.fresh_bytes("nanoseconds", code.number(8, "usize")),
                code.call(
                    "wasi_clock_time_get",
                    code.number(clock_id, "u32"),
                    code.number(1, "u64"),
                    code.cast(code.data("nanoseconds"), "type_u64_pointer"),
                ),
                code.leave(wrap(reading)),
            )

        return nanos

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda reading: reading),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda reading: code.some("system_clock_reading", reading)),
        "system_zone_default": lambda: code.block(code.leave(code.union("enum_system_zone_default_kind", "none"))),
        "system_read_link": lambda: code.block(code.leave(code.none("bytes_buffer"))),
    }


def module(builder):
    return now_native.module(builder, now_native.Platform(now_native.Libc(0x04000000, 0, 27), _imports, _bodies))
