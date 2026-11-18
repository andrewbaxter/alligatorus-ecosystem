"""The matrix kit of the wat target: a case's checks run in a wasi app's `_start`, and a failed check exits with
its index (1-based, in the order roots.py stages them) through `proc_exit`; passing every check exits 0. A struct
is a `wasm.record` (named multi-value, made by casting a record literal).
The wat target has no libraries (the option, union and interface libraries are llvm's): the cases declaring those
kinds are excluded."""

from . import kit_native, spec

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

EXCLUSIONS = {
    **kit_native.library_exclusions(
        spec.CASES, "the wat target has no option, union or interface library (they are the llvm target's)"
    ),
    "d8": kit_native.HEAP,
    "d9": kit_native.HEAP,
}

CHECK_EXCLUSIONS = {}

GAPS = {}


def _finish(e):
    from .. import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    return e.ret(e.call(e.fld(e.v("lib"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render"))))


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
    entry=lambda e, fields: e.call(
        e.fld(e.v("lib"), "export_fn"), e.rec(fields[0], e.p("name", e.s("_start")), *fields[1:])
    ),
    entry_ret="void",
    prims=TYPES["int"] + TYPES["uint"] + TYPES["float"] + ["i1", "void"],
    libraries={},
    fail=lambda e, body, index: e.call(body._lo("proc_exit"), e.mb.as_(e.n(index), body.ty("u32"))),
    exit_ok=lambda e, body: [],
    imports=_imports,
    finish=lambda e: _finish(e),
)


def program(e, matrix_file, decls, fns, stmts):
    return kit_native.program(NATIVE, e, matrix_file, decls, fns, stmts)
