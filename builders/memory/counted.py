"""The memory tests' counted resource: a heap block from libc's `malloc` adopted as the test's own owned block type,
whose destroy frees it (escape_test, landing_test, reborrow_test) or counts into a cell (option_test, hashmap_test),
and whose first i32 is a mark the tests read and assign through borrows. The adoption of a malloc'd pointer
(`v as own`) is the sys surface's (destructor_sys.atz): this module is the one place the memory and collection tests
do it, and they are registry.py `SYS_IMPORTERS` for it. Every helper is a staged expression or statement in a test
module binding `libc`, `destructor` (destructor_sys.atz), `block_own` (the test's adopting type over `ptr(void)`),
`pointer_cast` and `type_pointer_i32`; `lower_use(name)` lowers a module binding."""

from .. import target_builder

# The block's size: room for the mark and whatever a test adds.
SIZE = 16


def malloc_block(builder, lower_use):
    """The raw pointer of a new block (`SIZE` bytes from libc's `malloc`): a resource nothing owns yet."""
    return builder.call(builder.lower(builder.field(builder.use("libc"), "malloc")), builder.number(SIZE))


def adopt_block(builder, lower_use, pointer):
    """The raw block pointer `pointer` as the test's owned block (`block_own`): the destroy runs when the owner
    drops."""
    return builder.module_builder.as_(pointer, lower_use("block_own"))


def owned_block(builder, lower_use):
    """A new owned block: `malloc_block` adopted."""
    return adopt_block(builder, lower_use, malloc_block(builder, lower_use))


def block_marker(builder, lower_use, block):
    """The first i32 of the owned block `block` (an owner or a borrow of it), read through its raw pointer
    (destructor_sys's `raw` key): a place, read and assigned."""
    return target_builder.pointer_at(
        builder,
        target_builder.convert(
            builder,
            lower_use("pointer_cast"),
            target_builder.sys_raw(builder, block, builder.lower(builder.field(builder.use("destructor"), "raw_key"))),
            lower_use("type_pointer_i32"),
        ),
        builder.number(0),
    )


def marked_block(builder, lower_use, name, mark):
    """Statements: an owned block bound as `name`, its first i32 set to `mark`."""
    return [
        builder.let(name, owned_block(builder, lower_use)),
        builder.module_builder.set(block_marker(builder, lower_use, builder.use(name)), mark),
    ]
