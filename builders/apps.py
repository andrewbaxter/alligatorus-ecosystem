"""The memory tests' counted resource: an owned block from libc's malloc, marked in its first i32."""

from . import target_mb as tm


def block_marker(e, lo, b):
    """The first i32 of the owned block `b` (memory tests' counted resource: an owned `ptr(void)` from libc `c`'s
    malloc, the module binding `destructor` the sys surface, `ptr_cast` and `t_pi32` bound), read through its raw
    pointer; `lo(name)` lowers a module binding."""
    return tm.ptr_at(
        e,
        tm.conv(e, lo("ptr_cast"), tm.sys_raw(e, b, e.lower(e.fld(e.v("destructor"), "raw_key"))), lo("t_pi32")),
        e.n(0),
    )


def marked_block(e, lo, name, mark):
    """Statements: an owned block (the owned type binding `blk_own`) bound as `name`, its first i32 set to `mark`."""
    return [
        e.let(name, e.mb.as_(e.call(e.lower(e.fld(e.v("c"), "malloc")), e.n(16)), lo("blk_own"))),
        e.mb.set(block_marker(e, lo, e.v(name)), mark),
    ]
