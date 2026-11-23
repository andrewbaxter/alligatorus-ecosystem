"""The matrix kit of the llvm target: a case's checks run in a native app's `main` (its platform's `main_fn`), and a
failed check returns its index (1-based, in the order roots.py stages them) as the exit status; passing every check
returns 0. A struct is an `llvm.record` (a named aggregate value, made by casting a record literal); an interface an
`iface-tagged-llvm` interface (kit_native)."""

from ..root_mode import APP, platform_let, root_mode_finish
from . import kit_native, kits

NATIVE = kit_native.Native(
    lib="llvm-ir-22.atz",
    mod="ll",
    entry=lambda e, fields: e.call(e.fld(e.v("platform"), "main_fn"), e.rec(*fields)),
    entry_ret="i32",
    prims=kits.LLVM.types["int"] + kits.LLVM.types["uint"] + kits.LLVM.types["float"] + ["i1", "void"],
    libraries={"option": "option-llvm.atz", "union": "union-llvm.atz", "iface": "iface-tagged-llvm.atz"},
    fail=lambda e, body, index: e.ret(e.mb.as_(e.n(index), body.ty("i32"))),
    exit_ok=lambda e, body: [e.ret(e.mb.as_(e.n(0), body.ty("i32")))],
    imports=lambda e, top: top.append(platform_let(e)),
    finish=lambda e: root_mode_finish(APP, e, e.v("platform"), e.v("ll")),
)


def program(e, matrix_file, decls, fns, stmts):
    return kit_native.program(NATIVE, e, matrix_file, decls, fns, stmts)
