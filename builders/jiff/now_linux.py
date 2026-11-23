"""jiff-now-linux.atz: the now area on Linux (now_native.py), through glibc: the clocks are `clock_gettime`
(`CLOCK_REALTIME`, `CLOCK_MONOTONIC`) into a heap `timespec` (an owned 16-byte vec: the target's structs have no zero
to bind one on the stack); the platform's zone is the file `/etc/localtime`; a link is `readlink` into a buffer
doubling from 256 bytes until the target fits (Rust's `fs::read_link`), its first bytes copied out."""

from ..eco_mb import entry
from ..target_mb import pointer_at
from . import now_native

CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1
# Rust's `fs::read_link`'s first buffer
LINK_CAPACITY = 256


def _system_time(code, seconds, nanoseconds):
    return code.builder.module_builder.as_(
        code.builder.record(entry("seconds", seconds), entry("nanoseconds", nanoseconds)),
        code.body.struct("system_time"),
    )


def _imports(builder, statements):
    statements.append(
        builder.let(
            "jiff_c_localtime",
            builder.call(
                builder.field(builder.use("lib"), "cstr_dep"),
                builder.record(
                    entry("name", builder.string("jiff_c_localtime")), entry("text", builder.string("/etc/localtime"))
                ),
            ),
        )
    )


def _bodies(code):
    builder = code.builder

    def clock(clock_id, wrap):
        def field(index):
            return pointer_at(builder, code.cast(code.data("ts"), "t_i64_p"), builder.number(index))

        def timespec():
            reading = code.union(
                "n_system_clock_reading", "timespec", _system_time(code, field(0), code.wrap(field(1), "i32"))
            )
            return code.block(
                *code.fresh_bytes("ts", code.number(16, "usize")),
                code.libc("clock_gettime", code.number(clock_id, "i32"), code.cast(code.data("ts"), "t_pv")),
                code.leave(wrap(reading)),
            )

        return timespec

    def zone_default():
        return code.block(
            code.leave(code.union("n_system_zone_default_kind", "path", code.text_dependency("jiff_c_localtime")))
        )

    def read_link():
        def got():
            return code.count(builder.use("got"))

        return code.block(
            *now_native.c_string_path(code, "cp"),
            builder.let("cap", code.number(LINK_CAPACITY, "usize")),
            builder.let("buf", builder.call(code.lower_use("bytes_new"), builder.tuple())),
            builder.let("got", code.number(0, "isize")),
            code.loop(
                "link",
                builder.call_method(builder.use("buf"), "zeroed", builder.use("cap")),
                builder.module_builder.set(
                    builder.use("got"), code.libc("readlink", code.data("cp"), code.data("buf"), builder.use("cap"))
                ),
                code.if_(code.less(builder.use("got"), code.number(0, "isize")), code.leave(code.none("bytes_buf"))),
                code.if_(code.less(got(), builder.use("cap")), code.break_("link")),
                builder.module_builder.set(builder.use("cap"), code.add(builder.use("cap"), builder.use("cap"))),
            ),
            *code.head("buf", got()),
            code.leave(code.some("bytes_buf", builder.use("out"))),
        )

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda reading: reading),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda reading: code.some("system_clock_reading", reading)),
        "system_zone_default": zone_default,
        "system_read_link": read_link,
    }


def module(builder):
    return now_native.module(builder, now_native.Platform(now_native.Libc(0, 0o2000000, 4), _imports, _bodies))
