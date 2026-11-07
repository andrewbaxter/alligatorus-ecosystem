"""The matrix kit of the llvm target: a case's checks run in a native app's `main`, and a failed check returns
its index (1-based, in the order roots.py stages them) as the exit status; passing every check returns 0."""

from ..root_mode import APP, root_mode_finish
from . import kit_native

TARGET = "llvm"

RUN = "run"

TYPES = {
    "int": ["i8", "i16", "i32", "i64"],
    "uint": ["u8", "u16", "u32", "u64"],
    "float": ["f32", "f64"],
}

BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64}

# Resources the test's processes hold alone (`at test`).
EXCLUSIVE = []

EXCLUSIONS = {}

CHECK_EXCLUSIONS = {}

GAPS = {
    "d8": "a struct holds its fields by value, and there is no forward-declared struct to point to",
    "d9": "a struct holds its fields by value, and there is no forward-declared struct to point to",
    "o1": "llvm has no interfaces",
    "d6": "llvm has no tagged union with payloads (enum-llvm has no payloads, option-llvm one variant's)",
    "x10": "no tagged union (see d6)",
    "x11": "no tagged union (see d6)",
}


def _struct(e, out, decl, body):
    fields = [
        e.call(e.fld(e.v("lib"), "field"), e.rec(e.p("name", e.s(name)), e.p("ty", ty(body))))
        for name, ty in decl.members
    ]
    out.append(
        e.let(
            "decl_t_" + decl.key,
            e.call(
                e.fld(e.v("lib"), "struct"),
                e.rec(e.p("name", e.s(decl.key)), e.p("fields", e.list_new(e.fld(e.v("lib"), "field_t"), *fields))),
            ),
        )
    )


NATIVE = kit_native.Native(
    lib="llvm-ir-22.atz",
    mod="ll",
    entry="main",
    entry_ret="i32",
    prims=TYPES["int"] + TYPES["uint"] + TYPES["float"] + ["i1", "void"],
    option_file="option-llvm.atz",
    struct=_struct,
    fail=lambda e, body, index: e.ret(e.mb.as_(e.n(index), body.ty("i32"))),
    exit_ok=lambda e, body: [e.ret(e.mb.as_(e.n(0), body.ty("i32")))],
    imports=lambda e, top: None,
    finish=lambda e: root_mode_finish(APP, e, e.v("lib"), e.v("ll")),
)


def program(e, matrix_file, decls, fns, stmts):
    return kit_native.program(NATIVE, e, matrix_file, decls, fns, stmts)
