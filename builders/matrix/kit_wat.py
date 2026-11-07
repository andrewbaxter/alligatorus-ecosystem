"""The matrix kit of the wat target: a case's checks run in a wasi app's `_start`, and a failed check exits with
its index (1-based, in the order roots.py stages them) through `proc_exit`; passing every check exits 0. A struct
is a `wasm.record` (named multi-value, made by casting a record literal)."""

from . import kit_native

TARGET = "wat"

RUN = "run"

TYPES = {
    "int": ["i8", "i16", "i32", "i64"],
    "uint": ["u8", "u16", "u32", "u64"],
    "float": ["f32", "f64"],
}

BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64, "f32": 32, "f64": 64}

# Resources the test's processes hold alone (`at test`).
EXCLUSIVE = []

EXCLUSIONS = {}

CHECK_EXCLUSIONS = {}

GAPS = {
    "d8": "a record holds its fields by value, so a record holding an option of itself would be infinite: a self-reference needs a pointer or an owned handle, which the case's value form (`ON.some(node)`) has no place for",
    "d9": "a record holds its fields by value, so a record holding an option of itself would be infinite: a self-reference needs a pointer or an owned handle, which the case's value form (`ON.some(node)`) has no place for",
    "o1": "iface-wasm calls methods on the value (`x.m(...)`) with owned self types, not through the interface (`S.m(x)`)",
}


def _imports(e, top):
    top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    top.append(
        e.let(
            "proc_exit",
            e.call(
                e.fld(e.v("lib"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("proc_exit")),
                    e.p("ty", e.fld(e.v("wasi"), "proc_exit_t")),
                ),
            ),
        )
    )


NATIVE = kit_native.Native(
    lib="wat-2.0.atz",
    mod="m",
    entry="_start",
    entry_ret="void",
    prims=TYPES["int"] + TYPES["uint"] + TYPES["float"] + ["i1", "void"],
    union_file="union-wasm.atz",
    option_file="option-wasm.atz",
    fail=lambda e, body, index: e.call(body._lo("proc_exit"), e.mb.as_(e.n(index), body.ty("u32"))),
    exit_ok=lambda e, body: [],
    imports=_imports,
    finish=lambda e: e.ret(e.call(e.fld(e.v("lib"), "build"), e.call_m0(e.v("m"), "render"))),
)


def program(e, matrix_file, decls, fns, stmts):
    return kit_native.program(NATIVE, e, matrix_file, decls, fns, stmts)
