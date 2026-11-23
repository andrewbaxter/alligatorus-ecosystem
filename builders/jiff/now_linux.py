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


def _system_time(k, seconds, nanoseconds):
    return k.builder.module_builder.as_(
        k.builder.record(entry("seconds", seconds), entry("nanoseconds", nanoseconds)), k.body.struct("system_time")
    )


def _imports(builder, x):
    x.append(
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


def _bodies(k):
    builder = k.builder

    def clock(clock_id, wrap):
        def field(i):
            return pointer_at(builder, k.cast(k.data("ts"), "t_i64_p"), builder.number(i))

        def timespec():
            reading = k.union("n_system_clock_reading", "timespec", _system_time(k, field(0), k.wrap(field(1), "i32")))
            return k.block(
                *k.fresh_bytes("ts", k.n(16, "usize")),
                k.libc("clock_gettime", k.n(clock_id, "i32"), k.cast(k.data("ts"), "t_pv")),
                k.leave(wrap(reading)),
            )

        return timespec

    def zone_default():
        return k.block(k.leave(k.union("n_system_zone_default_kind", "path", k.text_dep("jiff_c_localtime"))))

    def read_link():
        got = lambda: k.count(builder.use("got"))  # noqa: E731
        return k.block(
            *now_native.c_path(k, "cp"),
            builder.let("cap", k.n(LINK_CAPACITY, "usize")),
            builder.let("buf", builder.call(k.lo("bytes_new"), builder.tuple())),
            builder.let("got", k.n(0, "isize")),
            k.loop(
                "link",
                builder.call_method(builder.use("buf"), "zeroed", builder.use("cap")),
                builder.module_builder.set(
                    builder.use("got"), k.libc("readlink", k.data("cp"), k.data("buf"), builder.use("cap"))
                ),
                k.if_(k.lt(builder.use("got"), k.n(0, "isize")), k.leave(k.none("bytes_buf"))),
                k.if_(k.lt(got(), builder.use("cap")), k.brk("link")),
                builder.module_builder.set(builder.use("cap"), k.add(builder.use("cap"), builder.use("cap"))),
            ),
            *k.head("buf", got()),
            k.leave(k.some("bytes_buf", builder.use("out"))),
        )

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda r: r),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda r: k.some("system_clock_reading", r)),
        "system_zone_default": zone_default,
        "system_read_link": read_link,
    }


def module(builder):
    return now_native.module(builder, now_native.Platform(now_native.Libc(0, 0o2000000, 4), _imports, _bodies))
