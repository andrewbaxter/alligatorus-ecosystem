"""The memory tests' counted resource: a heap block from libc's `malloc` adopted as the test's own owned block type,
whose destroy frees it (escape-test, landing-test, reborrow-test) or counts into a cell (option-test, hashmap-test),
and whose first i32 is a mark the tests read and assign through borrows. The adoption of a malloc'd pointer
(`v as own`) is the sys surface's (destructor-sys.atz): this module is the one place the memory and collection tests
do it, and they are registry.py `SYS_IMPORTERS` for it. Every helper is a staged expression or statement in a test
module binding `c` (libc), `destructor` (destructor-sys.atz), `blk_own` (the test's adopting type over `ptr(void)`),
`ptr_cast` and `t_pi32`; `lo(name)` lowers a module binding."""

from .. import target_mb

# The block's size: room for the mark and whatever a test adds.
SIZE = 16


def malloc_block(builder, lo):
    """The raw pointer of a new block (`SIZE` bytes from libc's `malloc`): a resource nothing owns yet."""
    return builder.call(builder.lower(builder.field(builder.use("c"), "malloc")), builder.number(SIZE))


def adopt_block(builder, lo, ptr):
    """The raw block pointer `ptr` as the test's owned block (`blk_own`): the destroy runs when the owner drops."""
    return builder.module_builder.as_(ptr, lo("blk_own"))


def owned_block(builder, lo):
    """A new owned block: `malloc_block` adopted."""
    return adopt_block(builder, lo, malloc_block(builder, lo))


def block_marker(builder, lo, b):
    """The first i32 of the owned block `b` (an owner or a borrow of it), read through its raw pointer
    (destructor-sys's `raw` key): a place, read and assigned."""
    return target_mb.pointer_at(
        builder,
        target_mb.convert(
            builder,
            lo("ptr_cast"),
            target_mb.sys_raw(builder, b, builder.lower(builder.field(builder.use("destructor"), "raw_key"))),
            lo("t_pi32"),
        ),
        builder.number(0),
    )


def marked_block(builder, lo, name, mark):
    """Statements: an owned block bound as `name`, its first i32 set to `mark`."""
    return [
        builder.let(name, owned_block(builder, lo)),
        builder.module_builder.set(block_marker(builder, lo, builder.use(name)), mark),
    ]
