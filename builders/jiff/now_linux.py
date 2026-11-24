"""jiff-now-linux.atz: the now area on Linux (now_native.py), through glibc: the clocks are `clock_gettime`
(`CLOCK_REALTIME`, `CLOCK_MONOTONIC`) into a heap `timespec` (an owned 16-byte vec: the target's structs have no zero
to bind one on the stack); the platform's zone is the file `/etc/localtime`; a link is `readlink` into a buffer
doubling from 256 bytes until the target fits (Rust's `fs::read_link`), its first bytes copied out."""

from ..source_builder import entry
from ..target_builder import pointer_at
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
            "jiff_c_string_localtime",
            builder.call(
                builder.field(builder.use("library"), "c_string_dependency"),
                builder.record(
                    entry("name", builder.string("jiff_c_string_localtime")),
                    entry("text", builder.string("/etc/localtime")),
                ),
            ),
        )
    )


def _bodies(code):
    builder = code.builder

    def clock(clock_id, wrap):
        def field(index):
            return pointer_at(builder, code.cast(code.data("timespec"), "type_i64_pointer"), builder.number(index))

        def timespec():
            reading = code.union(
                "enum_system_clock_reading", "timespec", _system_time(code, field(0), code.wrap(field(1), "i32"))
            )
            return code.block(
                *code.fresh_bytes("timespec", code.number(16, "usize")),
                code.libc(
                    "clock_gettime", code.number(clock_id, "i32"), code.cast(code.data("timespec"), "type_void_pointer")
                ),
                code.leave(wrap(reading)),
            )

        return timespec

    def zone_default():
        return code.block(
            code.leave(
                code.union("enum_system_zone_default_kind", "path", code.text_dependency("jiff_c_string_localtime"))
            )
        )

    def read_link():
        def link_length():
            return code.count(builder.use("link_length"))

        return code.block(
            *now_native.c_string_path(code, "c_path"),
            builder.let("capacity", code.number(LINK_CAPACITY, "usize")),
            builder.let("buffer", builder.call(code.lower_use("byte_vector_new"), builder.tuple())),
            builder.let("link_length", code.number(0, "isize")),
            code.loop(
                "link",
                builder.call_method(builder.use("buffer"), "zeroed", builder.use("capacity")),
                builder.module_builder.set(
                    builder.use("link_length"),
                    code.libc("readlink", code.data("c_path"), code.data("buffer"), builder.use("capacity")),
                ),
                code.if_(
                    code.less(builder.use("link_length"), code.number(0, "isize")),
                    code.leave(code.none("bytes_buffer")),
                ),
                code.if_(code.less(link_length(), builder.use("capacity")), code.break_("link")),
                builder.module_builder.set(
                    builder.use("capacity"), code.add(builder.use("capacity"), builder.use("capacity"))
                ),
            ),
            *code.head("buffer", link_length()),
            code.leave(code.some("bytes_buffer", builder.use("out"))),
        )

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda reading: reading),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda reading: code.some("system_clock_reading", reading)),
        "system_zone_default": zone_default,
        "system_read_link": read_link,
    }


def module(builder):
    return now_native.module(builder, now_native.Platform(now_native.Libc(0, 0o2000000, 4), _imports, _bodies))
