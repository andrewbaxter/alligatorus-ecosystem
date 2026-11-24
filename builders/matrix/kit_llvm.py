"""The matrix kit of the llvm target: a case's checks run in a native app's `main` (its platform's `main_function`), and
a failed check returns its index (1-based, in the order roots.py stages them) as the exit status; passing every check
returns 0. A struct is an `llvm.record` (a named aggregate value, made by casting a record literal); an interface an
`interface_tagged_llvm` interface (kit_native)."""

from ..root_mode import APP, platform_let, root_mode_finish
from . import kit_native, kits

NATIVE = kit_native.Native(
    library_file="llvm_ir_22.atz",
    module_binding="llvm_module",
    entry=lambda builder, fields: builder.call(
        builder.field(builder.use("platform"), "main_function"), builder.record(*fields)
    ),
    entry_return="i32",
    primitives=kits.LLVM.types["int"] + kits.LLVM.types["uint"] + kits.LLVM.types["float"] + ["i1", "void"],
    libraries={"option": "option_llvm.atz", "union": "union_llvm.atz", "interface": "interface_tagged_llvm.atz"},
    fail=lambda builder, body, index: builder.return_(
        builder.module_builder.as_(builder.number(index), body.type_("i32"))
    ),
    exit_ok=lambda builder, body: [builder.return_(builder.module_builder.as_(builder.number(0), body.type_("i32")))],
    imports=lambda builder, top: top.append(platform_let(builder)),
    finish=lambda builder: root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")),
)


def program(builder, matrix_file, declarations, functions, statements):
    return kit_native.program(NATIVE, builder, matrix_file, declarations, functions, statements)
