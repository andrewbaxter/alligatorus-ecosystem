"""editor-mem.atz: raw memory for the editor protocol's buffers the ide hands over and takes back (llvm target;
dependencies): `memory_allocate(size)` is a pointer to `size` zeroed bytes (libc's `calloc`; an allocation that fails
traps), `memory_free(pointer)` frees one.

This is a declared sys layer (registry.py `SYS_IMPORTERS`), the editor protocol's raw-buffer boundary: the ide host
(merman, in JavaScript) calls the module's `alloc(size)` export, writes bytes into the module's memory at the pointer
and hands it back in a later call (`on_doc`, `on_level`, `on_fs`), so the buffer is raw across calls on the host's side
and no owned value can hold it for the host; the module side copies it into its own `bytes` and frees it at once (app.py
`host_text`). Every editor and editor test that hands raw buffers across this boundary does so through these two
functions alone; scratch memory inside a module is an owned vec or box, never this."""

from .. import target_mb
from ..llvm.kit import Kit, library

FILE = "editor-mem.atz"

EXPORTS = ["memory_allocate", "memory_free"]


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    kit.dependency(
        statements,
        "memory_allocate",
        ["size"],
        ["t_usize"],
        "t_pu8",
        kit.return_(
            kit.cast(
                target_mb.allocate_or_trap(
                    builder,
                    kit.library_call("libc", "calloc", builder.use("size"), kit.number(1, "t_usize")),
                    kit.lower_field("llvm", "ptr_to_int"),
                    kit.lower_use("t_isize"),
                    kit.trap(),
                ),
                "t_pu8",
            )
        ),
    )
    kit.dependency(
        statements,
        "memory_free",
        ["pointer"],
        ["t_pu8"],
        "t_void",
        kit.library_call("libc", "free", kit.cast(builder.use("pointer"), "t_pointer_void")),
    )
    return library(builder, statements, [], EXPORTS)
