"""jiff-now-linux.atz: the now area on Linux (now_native.py), through glibc: the clocks are `clock_gettime`
(`CLOCK_REALTIME`, `CLOCK_MONOTONIC`) into a heap `timespec` (an owned 16-byte vec: the target's structs have no zero
to bind one on the stack); the platform's zone is the file `/etc/localtime`; a link is `readlink` into a buffer
doubling from 256 bytes until the target fits (Rust's `fs::read_link`), its first bytes copied out."""

from ..eco_mb import p
from ..target_mb import ptr_at
from . import now_native

CLOCK_REALTIME = 0
CLOCK_MONOTONIC = 1
# Rust's `fs::read_link`'s first buffer
LINK_CAPACITY = 256


def _system_time(k, seconds, nanoseconds):
    return k.e.mb.as_(k.e.rec(p("seconds", seconds), p("nanoseconds", nanoseconds)), k.body.struct("system_time"))


def _imports(e, x):
    x.append(
        e.let(
            "jiff_c_localtime",
            e.call(
                e.fld(e.v("lib"), "cstr_dep"),
                e.rec(p("name", e.s("jiff_c_localtime")), p("text", e.s("/etc/localtime"))),
            ),
        )
    )


def _bodies(k):
    e = k.e

    def clock(clock_id, wrap):
        def field(i):
            return ptr_at(e, k.cast(k.data("ts"), "t_i64_p"), e.n(i))

        def timespec():
            reading = k.union("n_system_clock_reading", "timespec", _system_time(k, field(0), k.wrap(field(1), "i32")))
            return k.block(
                *k.fresh_bytes("ts", k.n(16, "i32")),
                k.libc("clock_gettime", k.n(clock_id, "i32"), k.cast(k.data("ts"), "t_pv")),
                k.leave(wrap(reading)),
            )

        return timespec

    def zone_default():
        return k.block(k.leave(k.union("n_system_zone_default_kind", "path", k.text_dep("jiff_c_localtime"))))

    def read_link():
        got = lambda: k.wrap(e.v("got"), "i32")  # noqa: E731
        return k.block(
            *now_native.c_path(k, "cp"),
            e.let("cap", k.n(LINK_CAPACITY, "i32")),
            e.let("buf", e.call(k.lo("bytes_new"), e.tup())),
            e.let("got", k.n(0, "isize")),
            k.loop(
                "link",
                e.call_m(e.v("buf"), "zeroed", e.v("cap")),
                e.mb.set(e.v("got"), k.libc("readlink", k.data("cp"), k.data("buf"), k.wrap(e.v("cap"), "usize"))),
                k.if_(k.lt(e.v("got"), k.n(0, "isize")), k.leave(k.none("bytes_buf"))),
                k.if_(k.lt(got(), e.v("cap")), k.brk("link")),
                e.mb.set(e.v("cap"), k.add(e.v("cap"), e.v("cap"))),
            ),
            *k.head("buf", got()),
            k.leave(k.some("bytes_buf", e.v("out"))),
        )

    return {
        "system_clock": clock(CLOCK_REALTIME, lambda r: r),
        "system_monotonic": clock(CLOCK_MONOTONIC, lambda r: k.some("system_clock_reading", r)),
        "system_zone_default": zone_default,
        "system_read_link": read_link,
    }


def module(e):
    return now_native.module(e, now_native.Platform(now_native.Libc(0, 0o2000000, 4), _imports, _bodies))
