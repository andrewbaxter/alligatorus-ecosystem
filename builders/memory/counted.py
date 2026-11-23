"""The memory tests' counted resource: a heap block from libc's `malloc` adopted as the test's own owned block type,
whose destroy frees it (escape-test, landing-test, reborrow-test) or counts into a cell (option-test, hashmap-test),
and whose first i32 is a mark the tests read and assign through borrows. The adoption of a malloc'd pointer
(`v as own`) is the sys surface's (destructor-sys.atz): this module is the one place the memory and collection tests
do it, and they are registry.py `SYS_IMPORTERS` for it. Every helper is a staged expression or statement in a test
module binding `c` (libc), `destructor` (destructor-sys.atz), `blk_own` (the test's adopting type over `ptr(void)`),
`ptr_cast` and `t_pi32`; `lo(name)` lowers a module binding."""

from .. import target_mb as tm

# The block's size: room for the mark and whatever a test adds.
SIZE = 16


def malloc_block(e, lo):
    """The raw pointer of a new block (`SIZE` bytes from libc's `malloc`): a resource nothing owns yet."""
    return e.call(e.lower(e.fld(e.v("c"), "malloc")), e.n(SIZE))


def adopt_block(e, lo, ptr):
    """The raw block pointer `ptr` as the test's owned block (`blk_own`): the destroy runs when the owner drops."""
    return e.mb.as_(ptr, lo("blk_own"))


def owned_block(e, lo):
    """A new owned block: `malloc_block` adopted."""
    return adopt_block(e, lo, malloc_block(e, lo))


def block_marker(e, lo, b):
    """The first i32 of the owned block `b` (an owner or a borrow of it), read through its raw pointer
    (destructor-sys's `raw` key): a place, read and assigned."""
    return tm.ptr_at(
        e,
        tm.conv(e, lo("ptr_cast"), tm.sys_raw(e, b, e.lower(e.fld(e.v("destructor"), "raw_key"))), lo("t_pi32")),
        e.n(0),
    )


def marked_block(e, lo, name, mark):
    """Statements: an owned block bound as `name`, its first i32 set to `mark`."""
    return [e.let(name, owned_block(e, lo)), e.mb.set(block_marker(e, lo, e.v(name)), mark)]
