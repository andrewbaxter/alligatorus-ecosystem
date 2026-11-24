"""The ecosystem's projects: each a directory under `builders/` (a Python package) and under `code/` (its modules).
A module is registered by its name (the file other modules import it by: `resolve`, so an import names only the
name) with its builder module, extra builder arguments and the builds it has.

A build is what a module importing the llvm target (llvm-ir-22.atz), directly or through another module, is compiled
for, one of:

- an architecture (`ARCH_*`, llvm/llvm_arch.py): the module is portable on it, written against the target, its
  architecture's extension (llvm-x86_64.atz, llvm-wasm32.atz) and the C runtime's core (libc-core.atz) alone, so a
  module of any platform on that architecture imports it (`LIBS`: each library lists its architectures);
- a target triple (`TRIPLE_*`): the module is one platform's (`OF_TRIPLE`): it uses what only that platform has (its
  platform layer, `PLATFORMS`, an app's C entry point and build, a test app's the triple's test layer when it has one,
  `PLATFORMS_TEST`: Linux's, WASI's and the browser's with a heap balance check; the hosted C library libc-hosted.atz,
  WASI's or the browser host's imports), and imports the modules of its triple and of its triple's architecture
  (`ARCH_OF`).

A module importing no llvm target has no build (`FREE`): any module imports it. A module with one build is its name's
file; one with several (a library portable on both architectures, a test app run on two platforms, the hosted C
library of Linux and WASI) has a file per build, its name suffixed by the build (`vec-llvm-x86_64.atz`,
`vec-llvm-wasm32.atz`; `box-test-x86_64-unknown-linux-gnu.atz`, `box-test-wasm32-unknown-wasi.atz`), and a module
importing it gets the build its own build may import. An import of a module with no build the importer may import
(a portable library importing a platform's module, a browser module importing libc-hosted.atz, a module of one
architecture importing a library of the other only) fails the generation, naming both. A sys-only module
(`SYS_FILES`) is imported by the builders `SYS_IMPORTERS` admits alone (`EcoMb.source_local`).

An app of a triple (an entry whose builder ends it through root_mode.py) runs on its triple's test layer
(`PLATFORMS_TEST`) unless its entry's fourth column is `PRODUCTION`: a production app runs on the triple's platform
layer (`PLATFORMS`), with no check of the run (`platform_of`).

This module imports data alone (the tables of the jiff, matrix, model and ormning projects import no builder): the
builders import it (source_builder.py), and a builder's import of it must not come back here."""

from .jiff import table as jiff_table
from .matrix import kits as matrix_kits
from .matrix import table as matrix_table
from .model import inarybay_llvm_cases
from .ormning import sqlite_db_spec

# How an llvm app module ends (root_mode.py `root_mode_finish`, the mode argument of the builders taking one): build an
# app, or log the rendered IR (the `-ir` modules, checked by tests/tools/ir-lines.sh).
APP = "app"
IR = "ir"
# The fourth column of a production app's entry (`platform_of`).
PRODUCTION = "production"

# The llvm target's architectures (llvm/llvm_arch.py).
ARCH_X86_64 = "x86_64"
ARCH_WASM32 = "wasm32"

# The target triples of the platforms, and the architecture of each.
TRIPLE_LINUX = "x86_64-unknown-linux-gnu"
TRIPLE_WASI = "wasm32-unknown-wasi"
TRIPLE_BROWSER = "wasm32-unknown-unknown"
ARCH_OF = {TRIPLE_LINUX: ARCH_X86_64, TRIPLE_WASI: ARCH_WASM32, TRIPLE_BROWSER: ARCH_WASM32}

# The platform layer of each triple, (project, name, builder module): the module an app of the triple imports
# (`EcoMb.import_platform`, `platform_of`), which owns its C entry point, its link and how it runs. Its builder takes
# the triple.
PLATFORMS = {
    TRIPLE_LINUX: ("platform", "platform-linux.atz", "linux"),
    TRIPLE_WASI: ("platform", "platform-wasi.atz", "wasi"),
    TRIPLE_BROWSER: ("web", "platform-browser.atz", "platform_browser"),
}
# The test platform layer of a triple, (project, name, builder module): its platform layer with a check of the run
# (platform-linux-heapcheck.atz, platform-wasi-heapcheck.atz, platform-browser-heapcheck.atz: a heap balance check),
# the layer of every app of the triple but the production apps (`PRODUCTION`). Its builder takes the triple.
PLATFORMS_TEST = {
    TRIPLE_LINUX: ("platform", "platform-linux-heapcheck.atz", "linux_heap_check"),
    TRIPLE_WASI: ("platform", "platform-wasi-heapcheck.atz", "wasi_heap_check"),
    TRIPLE_BROWSER: ("web", "platform-browser-heapcheck.atz", "platform_browser_heap_check"),
}

# The sys-only modules: the memory implementation whose records add, to the public surface (lifetimes.atz,
# destructor.atz), making owned types over raw values, adopting, the `raw`/`forget` keys and the borrow internals;
# and vec's implementation (vec-llvm-sys.atz), which adds the key of a vec's raw storage (`data_key`).
SYS_FILES = {"lifetimes-sys.atz", "destructor-sys.atz", "vec-llvm-sys.atz"}
# The builders (project, module) that may import them: the public surfaces themselves, the memory and container
# libraries (their own allocation behind owning constructors), the FFI layers (the targets, libc, libuv, sqlite,
# sockets, PipeWire, WebIDL) and the tests of those.
SYS_IMPORTERS = (
    {
        ("memory", module)
        for module in [
            "lifetimes",
            "destructor",
            "readonly",
            "box",
            "box_test",
            "raw_place_test",
            "lifetimes_test",
            "destructor_test",
            "borrow_ref_test",
            "borrow_ref_dynamic_test",
            "js_borrow_ref_test",
            "escape_test",
            "landing_test",
            "reborrow_test",
            "owned_returns",
            "loans_test",
            "receiver_test_library",
            "leveled_test",
            "leveled_loop_llvm",
            "tracker_body_llvm",
        ]
    }
    | {
        ("collections", module)
        for module in [
            "vec",
            "closure",
            "union_test",
            "hashmap",
            "idmap",
            "option",
            "union",
            "record",
            "interface",
            "interface_tagged",
            "closure_test",
            "interface_test",
            "owned_test",
            "owned_tree_test",
            "hashmap_test",
            "owned_record_test",
            "option_test",
            "record_test",
            "interface_tagged_test",
        ]
    }
    | {
        ("llvm", "scratch"),
        ("llvm", "llvm_coroutine_test"),
        ("llvm", "llvm_coroutine_dependency_test"),
        ("llvm", "llvm_exception_test"),
        ("javascript", "js_exception_test"),
        ("web", "webidl_hooks"),
        ("pipewire", "pipewire"),
        ("uv", "executor"),
        # the executor's cancellation test: libc's `pipe` fills descriptor pairs in vec storage through vec's `data_key`
        ("uv", "executor_cancel_test"),
        ("sqlite", "sqlite_rarray"),
        ("sqlite", "sqlite"),
        ("net", "socket"),
        # the codec's serialization layer: it writes wire bytes into byte vec storage through its support library's
        # C-contract functions (`inarybay_copy`, the integer and varint puts, the UTF-8 check), so it reads vec's
        # `data_key`
        ("model", "inarybay_llvm"),
        # the library's test app: its sink check overwrites a buffer under a suspended write, which no borrow allows,
        # through vec's `data_key`
        ("http", "test_app"),
        ("platform", "heap_leak_test"),
        # the now layers' platform calls (clock_gettime, readlink, read, WASI clock_time_get) fill byte vec storage
        # through vec's `data_key`
        ("jiff", "now_linux"),
        ("jiff", "now_wasi"),
        # the editor protocol's raw-buffer boundary (editor_memory.py: buffers the ide host fills across calls),
        # declared here as the one place the editors hand raw memory to a host; it imports no sys-only module
        ("editor", "editor_memory"),
        # the editor's web hooks copy a host string's bytes into a byte vec's storage (`read_string`) through vec's
        # `data_key`
        ("editor", "editor_ui"),
    }
)

# The modules importing no llvm target, by project: (name, builder module, arguments).
FREE = {
    "matrix": [matrix_table.LIBRARY, *matrix_table.entries(matrix_kits.KITS_FREE)],
    "ormning": [
        ("good-ormning-sqlite.atz", "sqlite", ()),
        ("good-ormning-sqlite-test.atz", "sqlite_test", ()),
        ("good-ormning-pg.atz", "pg", ()),
        ("good-ormning-pg-test.atz", "pg_test", ()),
        ("good-ormning-mariadb.atz", "mariadb", ()),
        ("good-ormning-mariadb-test.atz", "mariadb_test", ()),
    ],
    "javascript": [
        ("js-es2020.atz", "js", ()),
        ("js-srcmap-test.atz", "js_source_map_test", ()),
        ("js-loop-test.atz", "js_loop_test", ()),
        ("js-types-test.atz", "js_types_test", ()),
        ("js-reference-test.atz", "js_reference_test", ("test",)),
        ("js-fail-reference.atz", "js_reference_test", ("fail",)),
        ("js-data-test.atz", "js_data_test", ()),
        ("js-exc-test.atz", "js_exception_test", ()),
        ("js-decls-test.atz", "js_declarations_test", ("declarations",)),
        ("js-decls-app-test.atz", "js_declarations_test", (APP,)),
        ("js-fail-member.atz", "js_fail_test", ("member",)),
        ("js-fail-arg.atz", "js_fail_test", ("argument",)),
        ("js-fail-union.atz", "js_fail_test", ("union",)),
        ("js-fail-cond.atz", "js_fail_test", ("condition",)),
        ("js-fail-untyped.atz", "js_fail_test", ("untyped",)),
        ("js-fail-throw.atz", "js_fail_test", ("throw",)),
        ("js-fail-data.atz", "js_fail_test", ("data",)),
        ("js-const-test.atz", "js_const_test", ("library",)),
        ("js-const-app-test.atz", "js_const_test", (APP,)),
    ],
    "glsl": [
        ("glsl-es-3.00.atz", "glsl", ()),
    ],
    "web": [
        ("webidl.atz", "webidl", ()),
        ("webidl-js.atz", "webidl_js", ()),
    ],
    "css": [
        ("css.atz", "css", ()),
        ("css-classes.atz", "css_classes", ()),
        ("css-test.atz", "css_test", (APP,)),
        ("css-test-err-value.atz", "css_test", ("error_value",)),
        ("css-test-err-prop.atz", "css_test", ("error_property",)),
        ("css-test-err-ident.atz", "css_test", ("error_identifier",)),
        ("css-test-err-unit.atz", "css_test", ("error_unit",)),
        ("css-test-err-range.atz", "css_test", ("error_range",)),
        ("css-test-err-prose.atz", "css_test", ("error_prose",)),
        ("css-test-err-urange.atz", "css_test", ("error_unicode_range",)),
        ("css-test-err-at.atz", "css_test", ("error_at",)),
        ("css-test-err-desc.atz", "css_test", ("error_description",)),
    ],
    "pipewire": [
        ("spa-pod-1.6.atz", "spa_pod", ()),
    ],
    "editor": [
        ("editor-canvas-shaders.atz", "editor_canvas_shaders", ()),
    ],
    "core": [
        ("meta.atz", "meta", ()),
        ("srcmap.atz", "source_map", ()),
        ("srcmap-wasm.atz", "source_map_wasm", ()),
        ("srcmap-wasm-test.atz", "source_map_wasm_test", ()),
        ("values.atz", "values", ()),
        ("elem-view.atz", "elem_view", ()),
        ("errs.atz", "errs", ()),
        ("errs-test.atz", "errs_test", ()),
        ("errs-test-err-throw.atz", "errs_test", ("error_throw",)),
        ("reference-test-lib.atz", "reference_test", ("library",)),
        ("const-big-lib.atz", "const_big", ("library",)),
        ("const-big-test.atz", "const_big", ("test",)),
        ("const-kinds-lib.atz", "const_big", ("kinds_library",)),
        ("const-kinds-test.atz", "const_big", ("kinds_test",)),
    ],
    "memory": [
        ("lifetimes-sys.atz", "lifetimes", ("sys",)),
        ("lifetimes.atz", "lifetimes", ()),
        ("destructor-sys.atz", "destructor", ("sys",)),
        ("destructor.atz", "destructor", ()),
        ("readonly.atz", "readonly", ()),
        ("borrow-ref-test-dynamic.atz", "borrow_ref_dynamic_test", ("test",)),
        ("borrow-ref-test-dynamic-field.atz", "borrow_ref_dynamic_test", ("field",)),
        ("borrow-ref-test-dynamic-err-bind.atz", "borrow_ref_dynamic_test", ("error_bind",)),
        ("borrow-ref-test-dynamic-err-pass.atz", "borrow_ref_dynamic_test", ("error_pass",)),
        ("borrow-ref-test-dynamic-err-ret.atz", "borrow_ref_dynamic_test", ("error_return",)),
        ("borrow-ref-test-dynamic-err-swap.atz", "borrow_ref_dynamic_test", ("error_swap",)),
        ("borrow-ref-test-dynamic-err-part.atz", "borrow_ref_dynamic_test", ("error_part",)),
        ("borrow-ref-test-dynamic-err-set.atz", "borrow_ref_dynamic_test", ("error_set",)),
        ("js-borrow-ref-test.atz", "js_borrow_ref_test", ("test",)),
        ("js-borrow-ref-test-err-bind.atz", "js_borrow_ref_test", ("error_bind",)),
        ("js-borrow-ref-test-err-pass.atz", "js_borrow_ref_test", ("error_pass",)),
        ("js-borrow-ref-test-err-ret.atz", "js_borrow_ref_test", ("error_return",)),
        ("js-borrow-ref-test-err-part.atz", "js_borrow_ref_test", ("error_part",)),
        ("js-borrow-ref-test-err-set.atz", "js_borrow_ref_test", ("error_set",)),
        ("js-borrow-ref-test-err-swap.atz", "js_borrow_ref_test", ("error_swap",)),
        ("js-borrow-ref-test-gen-lib.atz", "js_borrow_ref_test", ("generator_library",)),
        ("js-borrow-ref-test-gen.atz", "js_borrow_ref_test", ("generated",)),
        ("js-borrow-ref-test-err-gen.atz", "js_borrow_ref_test", ("error_generated",)),
    ],
    "model": [
        ("themodel.atz", "themodel", ()),
        ("themodel-test.atz", "themodel_test", ()),
        ("themodel-dynamic.atz", "themodel_dynamic", ()),
        ("themodel-dynamic-test.atz", "themodel_dynamic_test", ()),
        ("themodel-js.atz", "themodel_js", ()),
        ("themodel-js-test.atz", "themodel_js_test", ()),
        ("model-json.atz", "model_json", ()),
        ("model-json-dynamic.atz", "model_json_dynamic", ()),
        ("model-json-js.atz", "model_json_js", ()),
        ("model-json-js-test.atz", "model_json_js_test", ()),
        ("model-json-dynamic-test.atz", "model_json_dynamic_test", ()),
        ("inarybay.atz", "inarybay", ()),
        ("inarybay-test.atz", "inarybay_test", ()),
        ("inarybay-dynamic.atz", "inarybay_dynamic", ()),
        ("inarybay-dynamic-test.atz", "inarybay_dynamic_test", ()),
        ("inarybay-formats-test.atz", "inarybay_formats_test", ()),
        ("inarybay-network-test.atz", "inarybay_network_test", ()),
        ("inarybay-unit-ok.atz", "inarybay_unit", ("ok",)),
        ("inarybay-unit-type-mismatch.atz", "inarybay_unit", ("type_mismatch",)),
        ("inarybay-unit-constraint-mismatch.atz", "inarybay_unit", ("constraint_mismatch",)),
        ("inarybay-unit-unresolved-output.atz", "inarybay_unit", ("unresolved_output",)),
        ("inarybay-unit-cross-array-boundary.atz", "inarybay_unit", ("cross_array_boundary",)),
        ("inarybay-unit-unconnected-field.atz", "inarybay_unit", ("unconnected_field",)),
        ("inarybay-unit-overlapping-range.atz", "inarybay_unit", ("overlapping_range",)),
        ("inarybay-unit-value-escapes-one-variant.atz", "inarybay_unit", ("value_escapes_one_variant",)),
        ("inarybay-unit-default-tag-unconsumed.atz", "inarybay_unit", ("default_tag_unconsumed",)),
        ("inarybay-unit-param-outside-procedure.atz", "inarybay_unit", ("parameter_outside_procedure",)),
        ("inarybay-unit-procedure-captures-outer-value.atz", "inarybay_unit", ("procedure_captures_outer_value",)),
    ],
    "jiff": [
        *jiff_table.core_entries(),
        ("jiff-dynamic-build.atz", "kit_dynamic", ("build",)),
        ("jiff-tzdb.atz", "tzdb_module", ()),
        ("jiff-dynamic.atz", "kit_dynamic", ("full",)),
        ("jiff-js.atz", "kit_js", ()),
        ("jiff-dynamic-bench-tzdb-1.atz", "bench_tzdb", (1,)),
        ("jiff-dynamic-bench-tzdb-2001.atz", "bench_tzdb", (2001,)),
        ("jiff-dynamic-bench-tzdb-20001.atz", "bench_tzdb", (20001,)),
        *jiff_table.entries(jiff_table.KITS_FREE),
        (jiff_table.NOW_ROOTS["js"], "now_roots", ("js",)),
    ],
    "json": [
        ("json.atz", "json", ()),
        ("json-dynamic.atz", "json_dynamic", ()),
        ("json-js.atz", "json_js", ()),
        ("json-js-test.atz", "json_js_test", ()),
    ],
}

# The llvm libraries portable on architectures, by project: (name, builder module, arguments, architectures).
LIBS = {
    "llvm": [
        ("llvm-ir-22.atz", "llvm_ir", (), (ARCH_X86_64, ARCH_WASM32)),
        ("llvm-arch.atz", "llvm_arch", (), (ARCH_X86_64, ARCH_WASM32)),
        ("llvm-x86_64.atz", "llvm_x86_64", (), (ARCH_X86_64,)),
        ("llvm-wasm32.atz", "llvm_wasm32", (), (ARCH_WASM32,)),
    ],
    "libc": [("libc-core.atz", "libc_core", (), (ARCH_X86_64, ARCH_WASM32))],
    "numeric": [
        ("math-llvm.atz", "math_llvm", (), (ARCH_X86_64, ARCH_WASM32)),
        ("text-llvm.atz", "text_llvm", (), (ARCH_X86_64, ARCH_WASM32)),
        ("random-llvm.atz", "random", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "memory": [
        ("box-llvm.atz", "box", ("box",), (ARCH_X86_64, ARCH_WASM32)),
        ("shared-llvm.atz", "box", ("shared",), (ARCH_X86_64, ARCH_WASM32)),
        ("cell-llvm.atz", "box", ("cell",), (ARCH_X86_64, ARCH_WASM32)),
        ("view-test-lib-llvm.atz", "view_test_lib", (), (ARCH_X86_64, ARCH_WASM32)),
        ("recv-test-lib-llvm.atz", "receiver_test_library", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "jiff": [
        ("jiff-llvm.atz", "kit_native", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "json": [
        ("json-llvm.atz", "json_target", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "collections": [
        ("slice-llvm.atz", "slice", (), (ARCH_X86_64, ARCH_WASM32)),
        ("option-llvm.atz", "option", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vec-llvm.atz", "vec", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vec-llvm-sys.atz", "vec", ("sys",), (ARCH_X86_64, ARCH_WASM32)),
        ("union-llvm.atz", "union", (), (ARCH_X86_64, ARCH_WASM32)),
        ("iface-tagged-llvm.atz", "interface_tagged", (), (ARCH_X86_64, ARCH_WASM32)),
        ("enum-llvm.atz", "enumeration", (), (ARCH_X86_64, ARCH_WASM32)),
        ("handle-llvm.atz", "handle", (), (ARCH_X86_64, ARCH_WASM32)),
        ("map-llvm.atz", "hashmap", (True,), (ARCH_X86_64, ARCH_WASM32)),
        ("set-llvm.atz", "hashmap", (False,), (ARCH_X86_64, ARCH_WASM32)),
        ("idmap-llvm.atz", "idmap", (), (ARCH_X86_64, ARCH_WASM32)),
        ("iface-llvm.atz", "interface", (), (ARCH_X86_64, ARCH_WASM32)),
        ("record-llvm.atz", "record", (), (ARCH_X86_64, ARCH_WASM32)),
        ("closure-llvm.atz", "closure", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "editor": [
        ("editor-types.atz", "editor_types", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor-mem.atz", "editor_memory", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor-json.atz", "editor_json", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor-state.atz", "editor_state", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vector-spline.atz", "vector_spline", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor-fit.atz", "editor_fit", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster-color.atz", "raster_color", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster-tiles.atz", "raster_tiles", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster-brush.atz", "raster_brush", (), (ARCH_X86_64, ARCH_WASM32)),
        ("image-png.atz", "image_png", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
}

# The allocation routes of the heap balance check's leaking controls (platform/heap_leak_test.py), one app each.
HEAP_LEAK_ROUTES = ["vec", "box", "shared", "record", "option", "json", "executor", "libc", "uv"]

# The heap balance check's own apps (platform/heap_balance_test.py), built for Linux and WASI (C programs ending
# through `exit`; a browser test reads the count at an end point of its own).
HEAP_BALANCE_APPS = [
    ("heap-balance-test.atz", "heap_balance_test", ("balanced",)),
    ("heap-balance-test-exit.atz", "heap_balance_test", ("exit",)),
    ("heap-balance-test-leak.atz", "heap_balance_test", ("leak",)),
    ("heap-balance-test-exit-leak.atz", "heap_balance_test", ("exit_leak",)),
]

# The test apps of both hosted triples (Linux and WASI; a file per triple), by project: the llvm target's own
# features, the numeric libraries', the memory run tests and lints, the container coverage, json's, the model's and
# jiff's llvm kit's.
LLVM_TESTS = [
    ("struct-test.atz", "struct_test", ()),
    ("struct-decl-test.atz", "struct_declaration_test", ()),
    ("llvm-record-test.atz", "llvm_record_test", ()),
    ("llvm-coro-test.atz", "llvm_coroutine_test", ()),
    ("llvm-coro-test-ir.atz", "llvm_coroutine_test", (IR,)),
    ("llvm-coro-dep-lib.atz", "llvm_coroutine_dependency_test", ("library",)),
    ("llvm-coro-dep-test.atz", "llvm_coroutine_dependency_test", (APP,)),
    ("llvm-exc-test.atz", "llvm_exception_test", ()),
    ("llvm-exc-test-ir.atz", "llvm_exception_test", (IR,)),
    ("llvm-data-test.atz", "llvm_data_test", ()),
    ("llvm-strict-ref-test.atz", "llvm_strict_ref_test", ()),
    ("llvm-strict-ref-test-ir.atz", "llvm_strict_ref_test", (IR,)),
    ("llvm-i128-test.atz", "llvm_i128_test", ()),
]
NUMERIC_TESTS = [
    ("math-test.atz", "math_test_llvm", ()),
    ("text-test.atz", "text_test_llvm", ()),
    ("float-test.atz", "float_test_llvm", ()),
    ("random-test.atz", "random_test", ()),
]
COLLECTIONS_COVERAGE = [
    ("coverage-" + library + ".atz", "coverage_test", (library,))
    for library in ["vec", "slice", "option", "idmap", "map", "set", "record", "box", "shared", "cell"]
]
JSON_TESTS = [
    ("json-echo.atz", "json_echo", ()),
    ("json-echo-ir.atz", "json_echo", (IR,)),
    ("json-two.atz", "json_two", ()),
    ("json-two-ir.atz", "json_two", (IR,)),
    ("coverage-json.atz", "coverage_test", ()),
]
MODEL_TESTS = [
    ("themodel-llvm.atz", "themodel_llvm", ()),
    ("themodel-llvm-test.atz", "themodel_llvm_test", ()),
    ("inarybay-llvm.atz", "inarybay_llvm", ()),
    ("inarybay-llvm-test-setup.atz", "inarybay_llvm_test", ("setup",)),
    ("inarybay-llvm-test.atz", "inarybay_llvm_test", ("test",)),
    ("record-target-test.atz", "record_target_test", ()),
    *inarybay_llvm_cases.FORMATS.entries(),
    *inarybay_llvm_cases.NETWORK.entries(),
]
JIFF_LLVM_TESTS = [
    *jiff_table.entries([jiff_table.KIT_LLVM]),
    (jiff_table.NOW_ROOTS[jiff_table.KIT_LLVM], "now_roots", (jiff_table.KIT_LLVM,)),
]

# The modules of each triple, by project: (name, builder module, arguments), a production app's with `PRODUCTION`
# fourth.
LINUX = {
    "ormning": sqlite_db_spec.registry_entries(),
    "matrix": matrix_table.entries(matrix_kits.KITS_LLVM),
    "numeric": NUMERIC_TESTS,
    "llvm": [
        *LLVM_TESTS,
        ("struct-decl-err.atz", "struct_declaration_test", ("error",)),
        ("llvm-exc-test-err-thrown-use.atz", "llvm_exception_test", ("error_thrown_use",)),
        ("f80-test.atz", "f80_test", ()),
        ("f80-test-ir.atz", "f80_test", (IR,)),
        ("f80-test-err-plain.atz", "f80_test", ("error_plain",)),
        ("f80-test-err-core.atz", "f80_test", ("error_core",)),
    ],
    "net": [
        ("socket-raw.atz", "socket_raw", ()),
        ("socket.atz", "socket", ()),
        ("socket-test.atz", "socket_test", ()),
    ],
    "postgres": [
        ("postgres-proto.atz", "protocol", ()),
        ("postgres.atz", "client", ()),
        ("postgres-test.atz", "client_test", ()),
    ],
    "http": [
        ("http-proto.atz", "protocol", ()),
        ("http.atz", "http", ()),
        ("http-instrumented.atz", "http", (True,)),
        ("http-test.atz", "test_app", ()),
        ("http-test-instrumented.atz", "test_app", (APP, True)),
        ("coverage-http.atz", "coverage_test", ()),
    ],
    "libc": [("libc-hosted.atz", "libc", ()), ("libc-linux.atz", "libc_linux", ())],
    "platform": [
        *HEAP_BALANCE_APPS,
        *[("heap-leak-test-" + route + ".atz", "heap_leak_test", (route,)) for route in HEAP_LEAK_ROUTES],
    ],
    "sqlite": [
        ("sqlite-raw-3.51.atz", "sqlite_raw", ()),
        ("sqlite-3.51.atz", "sqlite", ()),
        ("sqlite-rarray-3.51.atz", "sqlite_rarray", ()),
        ("sqlite-test.atz", "sqlite_test", ()),
        ("sqlite-rarray-test.atz", "sqlite_rarray_test", ()),
        ("sqlite-trap-before.atz", "sqlite_test", ("before",)),
        ("sqlite-trap-done.atz", "sqlite_test", ("done",)),
        ("sqlite-trap-index.atz", "sqlite_test", ("index",)),
        ("sqlite-trap-name.atz", "sqlite_test", ("name",)),
    ],
    "uv": [
        ("libuv-1.52.atz", "libuv", ()),
        ("executor-uv.atz", "executor", ()),
        ("executor-uv-test.atz", "executor_test", ()),
        ("executor-uv-test-err-ret.atz", "executor_test", ("error_return",)),
        ("executor-uv-test-err-throw.atz", "executor_test", ("error_throw",)),
        ("executor-uv-test-err-pending.atz", "executor_test", ("error_pending",)),
        ("executor-uv-test-err-borrow.atz", "executor_test", ("error_borrow",)),
        ("executor-uv-cancel-test.atz", "executor_cancel_test", ()),
        ("executor-uv-cancel-test-err-pending-stream.atz", "executor_cancel_test", ("error_pending_stream",)),
        ("executor-uv-destroy-test.atz", "executor_destroy_test", ()),
        ("http-static-uv.atz", "http_static", (), PRODUCTION),
    ],
    "pipewire": [
        ("pipewire-1.6.atz", "pipewire", ()),
    ],
    "synth": [
        ("synth-midi-sine.atz", "synth", (APP,), PRODUCTION),
        ("synth-midi-sine-ir.atz", "synth", (IR,)),
    ],
    "core": [
        ("values-test.atz", "values_test", ()),
        ("values-test-ir.atz", "values_test", (IR,)),
        ("reference-test.atz", "reference_test", (APP,)),
        ("recursion-test.atz", "recursion_test", ()),
    ],
    "memory": [
        ("lifetimes-test.atz", "lifetimes_test", (APP,)),
        ("lifetimes-test-err.atz", "lifetimes_test", ("error",)),
        ("lifetimes-test-err-reassign.atz", "lifetimes_test", ("error_reassign",)),
        ("lifetimes-test-err-return.atz", "lifetimes_test", ("error_return",)),
        ("destructor-test.atz", "destructor_test", (APP,)),
        ("destructor-test-err.atz", "destructor_test", ("error",)),
        ("destructor-test-err-loan.atz", "destructor_test", ("error_loan",)),
        ("destructor-test-err-borrow.atz", "destructor_test", ("error_borrow",)),
        ("destructor-test-err-move.atz", "destructor_test", ("error_move",)),
        ("destructor-test-err-plain.atz", "destructor_test", ("error_plain",)),
        ("readonly-test.atz", "readonly_test", (APP,)),
        ("readonly-test-err-ro.atz", "readonly_test", ("error_readonly",)),
        ("readonly-test-err-sealed.atz", "readonly_test", ("error_sealed",)),
        ("leveled-test.atz", "leveled_test", (APP,)),
        ("leveled-test-err-drop.atz", "leveled_test", ("error_drop",)),
        ("leveled-test-err-level.atz", "leveled_test", ("error_level",)),
        ("leveled-test-err-return.atz", "leveled_test", ("error_return",)),
        ("leveled-test-err-carry.atz", "leveled_test", ("error_carry",)),
        ("leveled-test-err-frame.atz", "leveled_test", ("error_frame",)),
        ("leveled-test-land.atz", "leveled_test", ("land",)),
        ("leveled-test-err-land.atz", "leveled_test", ("error_land",)),
        ("leveled-test-ro.atz", "leveled_test", ("readonly",)),
        ("leveled-test-err-ro-drop.atz", "leveled_test", ("error_readonly_drop",)),
        ("leveled-test-err-part-drop.atz", "leveled_test", ("error_part_drop",)),
        ("leveled-loop-test.atz", "leveled_loop_llvm", ("inline",)),
        ("leveled-struct-test-err-floor.atz", "leveled_loop_llvm", ("error_struct_floor",)),
        ("leveled-arr-test-err-floor.atz", "leveled_loop_llvm", ("error_array_floor",)),
        ("leveled-test-err-set.atz", "leveled_loop_llvm", ("error_set",)),
        ("loans-test.atz", "loans_test", ()),
        ("recv-test.atz", "receiver_test", (APP,)),
        ("recv-test-err.atz", "receiver_test", ("error",)),
        ("recv-test-err-borrow.atz", "receiver_test", ("error_borrow",)),
        ("loans-test-err-move.atz", "loans_test", ("error_move",)),
        ("loans-test-err-set.atz", "loans_test", ("error_set",)),
        ("loans-test-err-mut.atz", "loans_test", ("error_mut",)),
        ("loans-test-err-read.atz", "loans_test", ("error_read",)),
        ("loans-test-err-pass.atz", "loans_test", ("error_pass",)),
        ("loans-test-err-typed.atz", "loans_test", ("error_typed",)),
        ("loans-test-err-moved.atz", "loans_test", ("error_moved",)),
        ("loans-test-err-branch.atz", "loans_test", ("error_branch",)),
        ("loans-test-err-escape.atz", "loans_test", ("error_escape",)),
        ("loans-test-err-escape-borrow.atz", "loans_test", ("error_escape_borrow",)),
        ("loans-test-err-wrap-set.atz", "loans_test", ("error_wrap_set",)),
        ("loans-test-err-wrap-take.atz", "loans_test", ("error_wrap_take",)),
        ("loans-test-err-wrap-bound.atz", "loans_test", ("error_wrap_bound",)),
        ("loans-test-err-overlap.atz", "loans_test", ("error_overlap",)),
        ("loans-test-err-twice.atz", "loans_test", ("error_twice",)),
        ("public-test.atz", "public_test", (APP,)),
        ("public-test-err-adopt.atz", "public_test", ("error_adopt",)),
        ("public-test-err-type.atz", "public_test", ("error_type",)),
        ("public-test-err-raw.atz", "public_test", ("error_raw",)),
        ("public-test-err-forget.atz", "public_test", ("error_forget",)),
        ("tracker-body-test.atz", "tracker_body_llvm", ("loop",)),
        ("tracker-body-test-err.atz", "tracker_body_llvm", ("error_borrow",)),
        ("owned-returns-test.atz", "owned_returns", ()),
        ("borrow-ref-test.atz", "borrow_ref_test", ()),
        ("reborrow-test.atz", "reborrow_test", ()),
        ("reborrow-test-err-new.atz", "reborrow_test", ("error_new",)),
        ("reborrow-test-err-init.atz", "reborrow_test", ("error_init",)),
        ("reborrow-test-err-owned-new.atz", "reborrow_test", ("error_owned_new",)),
        ("reborrow-test-err-twice-held.atz", "reborrow_test", ("error_twice_held",)),
        ("reborrow-test-err-twice-held-plain.atz", "reborrow_test", ("error_twice_held_plain",)),
        ("reborrow-test-err-ref-mut.atz", "reborrow_test", ("error_ref_mut",)),
        ("reborrow-test-err-field-twice.atz", "reborrow_test", ("error_field_twice",)),
        ("reborrow-test-err-cast-move.atz", "reborrow_test", ("error_cast_move",)),
        ("reborrow-test-err-cast-mut-use.atz", "reborrow_test", ("error_cast_mut_use",)),
        ("reborrow-test-err-cast-mut-ref.atz", "reborrow_test", ("error_cast_mut_ref",)),
        ("reborrow-test-err-bcast-mut-use.atz", "reborrow_test", ("error_borrow_cast_mut_use",)),
        ("reborrow-test-err-bcast-mut-ref.atz", "reborrow_test", ("error_borrow_cast_mut_ref",)),
        ("reborrow-test-err-land-mut-use.atz", "reborrow_test", ("error_land_mut_use",)),
        ("local-test.atz", "local_test", ()),
        ("local-test-err-twice.atz", "local_test", ("error_twice",)),
        ("local-test-err-outlive.atz", "local_test", ("error_outlive",)),
        ("local-test-err-plain-mut.atz", "local_test", ("error_plain_mut",)),
        ("local-test-err-plain-ref.atz", "local_test", ("error_plain_ref",)),
        ("local-test-err-plain-record.atz", "local_test", ("error_plain_record",)),
        ("local-test-err-plain-field.atz", "local_test", ("error_plain_field",)),
        ("local-test-err-plain-param.atz", "local_test", ("error_plain_parameter",)),
        ("escape-test.atz", "escape_test", ()),
        ("escape-test-err-ret-local-ref.atz", "escape_test", ("error_return_local_ref",)),
        ("escape-test-err-ret-local-mut.atz", "escape_test", ("error_return_local_mut",)),
        ("escape-test-err-ret-owned-ref.atz", "escape_test", ("error_return_owned_ref",)),
        ("escape-test-err-ret-owned-mut.atz", "escape_test", ("error_return_owned_mut",)),
        ("escape-test-err-ret-field.atz", "escape_test", ("error_return_field",)),
        ("escape-test-err-ret-through-owned.atz", "escape_test", ("error_return_through_owned",)),
        ("escape-test-err-ret-through-param.atz", "escape_test", ("error_return_through_parameter",)),
        ("escape-test-err-block-local.atz", "escape_test", ("error_block_local",)),
        ("escape-test-err-block-owned.atz", "escape_test", ("error_block_owned",)),
        ("escape-test-err-block-field.atz", "escape_test", ("error_block_field",)),
        ("escape-test-err-block-through-owned.atz", "escape_test", ("error_block_through_owned",)),
        ("landing-test.atz", "landing_test", ()),
        ("landing-test-err-if-move-a.atz", "landing_test", ("error_if_move_first",)),
        ("landing-test-err-if-move-b.atz", "landing_test", ("error_if_move_second",)),
        ("landing-test-err-land-move-b.atz", "landing_test", ("error_land_move_second",)),
        ("landing-test-err-twice-set.atz", "landing_test", ("error_twice_set",)),
        ("landing-test-err-same-set.atz", "landing_test", ("error_same_set",)),
        ("landing-test-err-decl-move-b.atz", "landing_test", ("error_declaration_move_second",)),
        ("landing-test-err-decl-mut-move-b.atz", "landing_test", ("error_declaration_mut_move_second",)),
        ("landing-test-err-fin-inner.atz", "landing_test", ("error_finally_inner",)),
        ("landing-test-err-catch-inner.atz", "landing_test", ("error_catch_inner",)),
        ("box-test.atz", "box_test", ()),
        ("box-test-err-borrow-elem.atz", "box_test", ("borrow_element",)),
        ("box-test-err-shared-set.atz", "box_test", ("shared_set",)),
        ("box-test-err-ref-set.atz", "box_test", ("ref_set",)),
        ("box-test-err-reader-set.atz", "box_test", ("reader_set",)),
        ("box-test-err-guard-move.atz", "box_test", ("guard_move",)),
        ("box-trap-rw.atz", "box_test", ("read_write",)),
        ("box-trap-wr.atz", "box_test", ("write_read",)),
        ("box-trap-ww.atz", "box_test", ("write_write",)),
        ("raw-place-test.atz", "raw_place_test", ()),
        ("raw-place-test-err-own.atz", "raw_place_test", ("own",)),
        ("raw-place-test-err-option.atz", "raw_place_test", ("option",)),
        ("raw-place-test-err-record.atz", "raw_place_test", ("record",)),
        ("raw-place-test-err-field.atz", "raw_place_test", ("field",)),
    ],
    "model": MODEL_TESTS,
    "jiff": [
        *JIFF_LLVM_TESTS,
        ("jiff-now-linux.atz", "now_linux", ()),
    ],
    "json": [
        *JSON_TESTS,
        ("json-echo-dynamic.atz", "json_echo_dynamic", ()),
        ("json-two-err-parser-escape.atz", "json_two", ("error_parser_escape",)),
        ("json-two-err-text-mut.atz", "json_two", ("error_text_mut",)),
        ("json-two-err-writer-moved.atz", "json_two", ("error_writer_moved",)),
        ("json-two-err-writer-into.atz", "json_two", ("error_writer_into",)),
    ],
    "collections": [
        *COLLECTIONS_COVERAGE,
        ("orec-test.atz", "owned_record_test", ()),
        ("orec-test-err-ouse.atz", "owned_record_test", ("error_use_after_move",)),
        ("orec-test-err-pm2.atz", "owned_record_test", ("error_field_move_twice",)),
        ("orec-test-err-fmv2.atz", "owned_record_test", ("error_option_move_twice",)),
        ("orec-test-err-fmvbr1.atz", "owned_record_test", ("error_option_move_one_branch",)),
        ("orec-test-err-fmvw.atz", "owned_record_test", ("error_option_move_whole_use",)),
        ("orec-test-err-bwmv.atz", "owned_record_test", ("error_whole_borrow_move",)),
        ("orec-test-err-bpmv.atz", "owned_record_test", ("error_borrowed_parameter_move",)),
        ("orec-test-err-pmw.atz", "owned_record_test", ("error_field_move_whole_use",)),
        ("orec-test-err-br1.atz", "owned_record_test", ("error_field_move_one_branch",)),
        ("orec-test-err-umuse.atz", "owned_record_test", ("error_union_move_use",)),
        ("orec-test-err-vbind.atz", "owned_record_test", ("error_vec_element_bind",)),
        ("orec-test-err-lftwo.atz", "owned_record_test", ("error_lifetime_two_mutable",)),
        ("orec-test-err-lfset.atz", "owned_record_test", ("error_lifetime_owner_set",)),
        ("orec-test-err-lfbad.atz", "owned_record_test", ("error_lifetime_local_returned",)),
        ("orec-test-err-lfnest2.atz", "owned_record_test", ("error_lifetime_nested_use",)),
        ("orec-test-err-lftwoin2.atz", "owned_record_test", ("error_lifetime_two_inputs_set",)),
        ("orec-test-err-lfrefmut.atz", "owned_record_test", ("error_lifetime_shared_as_mutable",)),
        ("orec-test-err-lfchain.atz", "owned_record_test", ("error_lifetime_chain_use",)),
        ("orec-test-err-ptmp.atz", "owned_record_test", ("error_temporary_to_borrow_parameter",)),
        ("orec-test-err-ubwmv.atz", "owned_record_test", ("error_union_whole_borrow_move",)),
        ("orec-test-err-ubfmv.atz", "owned_record_test", ("error_union_borrow_field_move",)),
        ("orec-test-err-upmv.atz", "owned_record_test", ("error_payload_borrow_move",)),
        ("orec-test-err-upfmv.atz", "owned_record_test", ("error_payload_borrow_field_move",)),
        ("orec-test-err-uppush.atz", "owned_record_test", ("error_payload_borrow_push",)),
        ("orec-test-err-uprm.atz", "owned_record_test", ("error_payload_borrow_remove",)),
        ("orec-test-err-upout.atz", "owned_record_test", ("error_payload_borrow_vec_move",)),
        ("orec-test-err-upshset.atz", "owned_record_test", ("error_payload_shared_set",)),
        ("vec-test.atz", "vec_test", (APP,)),
        ("vec-test-err-cast.atz", "vec_test", ("error_cast",)),
        ("vec-test-err-set.atz", "vec_test", ("error_set",)),
        ("vec-trap.atz", "vec_trap_test", ()),
        ("vec-usize-test.atz", "vec_usize_test", (APP,)),
        ("vec-usize-trap-at.atz", "vec_usize_test", ("at_max",)),
        ("vec-usize-trap-sub.atz", "vec_usize_test", ("sub_max",)),
        ("vec-usize-trap-zeroed.atz", "vec_usize_test", ("zeroed_max",)),
        ("vec-usize-err-i32.atz", "vec_usize_test", ("error_i32",)),
        ("tuple-test.atz", "tuple_test", ()),
        ("option-test.atz", "option_test", ()),
        ("iface-tagged-test.atz", "interface_tagged_test", ()),
        ("union-test.atz", "union_test", ()),
        ("union-test-err-dropbr.atz", "union_test", ("error_drop_borrowed",)),
        ("union-test-err-dropuse.atz", "union_test", ("error_drop_use",)),
        ("union-test-err-ifmoved.atz", "union_test", ("error_if_moved",)),
        ("union-test-err-takemoved.atz", "union_test", ("error_take_moved",)),
        ("union-test-err-brmoved.atz", "union_test", ("error_borrow_moved",)),
        ("union-test-err-yield-drop.atz", "union_test", ("error_yield_drop",)),
        ("union-test-err-yield-move.atz", "union_test", ("error_yield_move",)),
        ("union-test-err-cast-move.atz", "union_test", ("error_cast_move",)),
        ("enum-test.atz", "enum_test", ()),
        ("enum-test-err.atz", "enum_test", ("error",)),
        ("enum-test-err-set.atz", "enum_test", ("error_set",)),
        ("handle-test.atz", "handle_test", ()),
        ("handle-test-err.atz", "handle_test", ("error",)),
        ("bool-test.atz", "bool_test", ()),
        ("idmap-test.atz", "idmap_test", ()),
        ("hashmap-test.atz", "hashmap_test", ()),
        ("owned-test.atz", "owned_test", ()),
        ("owned-tree-test.atz", "owned_tree_test", ()),
        ("owned-test-ir.atz", "owned_test", (IR,)),
        ("owned-test-err-alias.atz", "owned_test", ("error_alias",)),
        ("owned-test-err-temp.atz", "owned_test", ("error_temporary",)),
        ("owned-test-err-recv.atz", "owned_test", ("error_receiver",)),
        ("iface-test.atz", "interface_test", ()),
        ("record-test.atz", "record_test", ()),
        ("record-test-err-take-use.atz", "record_test", ("take_use",)),
        ("closure-test.atz", "closure_test", ()),
        ("closure-test-err-cb-binding.atz", "closure_test", ("error_callback_binding",)),
        ("closure-test-err-cb-ref.atz", "closure_test", ("error_callback_ref",)),
    ],
}

WASI = {
    "libc": [("libc-hosted.atz", "libc", ())],
    "matrix": matrix_table.entries(matrix_kits.KITS_LLVM),
    "platform": HEAP_BALANCE_APPS,
    "wasi": [("wasi-0.1.atz", "wasi", ())],
    "wasm32": [
        ("hello-wasm32.atz", "hello", ()),
    ],
    "llvm": [
        *LLVM_TESTS,
        ("llvm-wasm32-test.atz", "llvm_wasm32_test", ()),
    ],
    "core": [
        ("values-test.atz", "values_test", ()),
        ("values-test-ir.atz", "values_test", (IR,)),
        ("reference-test.atz", "reference_test", (APP,)),
        ("recursion-test.atz", "recursion_test", ()),
    ],
    "memory": [
        ("box-test.atz", "box_test", ()),
        ("box-trap-rw.atz", "box_test", ("read_write",)),
        ("box-trap-wr.atz", "box_test", ("write_read",)),
        ("box-trap-ww.atz", "box_test", ("write_write",)),
        ("borrow-ref-test.atz", "borrow_ref_test", ()),
        ("loans-test.atz", "loans_test", ()),
        ("leveled-test.atz", "leveled_test", (APP,)),
        ("leveled-test-land.atz", "leveled_test", ("land",)),
        ("leveled-loop-test.atz", "leveled_loop_llvm", ("inline",)),
        ("destructor-test.atz", "destructor_test", (APP,)),
        ("destructor-test-err.atz", "destructor_test", ("error",)),
        ("destructor-test-err-loan.atz", "destructor_test", ("error_loan",)),
        ("destructor-test-err-borrow.atz", "destructor_test", ("error_borrow",)),
        ("destructor-test-err-move.atz", "destructor_test", ("error_move",)),
        ("destructor-test-err-plain.atz", "destructor_test", ("error_plain",)),
        ("owned-returns-test.atz", "owned_returns", ()),
        ("lifetimes-test.atz", "lifetimes_test", (APP,)),
        ("readonly-test.atz", "readonly_test", (APP,)),
        ("recv-test.atz", "receiver_test", (APP,)),
        ("reborrow-test.atz", "reborrow_test", ()),
        ("local-test.atz", "local_test", ()),
        ("escape-test.atz", "escape_test", ()),
        ("landing-test.atz", "landing_test", ()),
        ("raw-place-test.atz", "raw_place_test", ()),
        ("public-test.atz", "public_test", (APP,)),
        ("tracker-body-test.atz", "tracker_body_llvm", ("loop",)),
    ],
    "collections": [
        *COLLECTIONS_COVERAGE,
        ("owned-tree-test.atz", "owned_tree_test", ()),
        ("owned-test-ir.atz", "owned_test", (IR,)),
        ("tuple-test.atz", "tuple_test", ()),
        ("bool-test.atz", "bool_test", ()),
        ("vec-test.atz", "vec_test", (APP,)),
        ("vec-usize-test.atz", "vec_usize_test", (APP,)),
        ("vec-usize-trap-at.atz", "vec_usize_test", ("at_max",)),
        ("vec-usize-trap-sub.atz", "vec_usize_test", ("sub_max",)),
        ("vec-usize-trap-zeroed.atz", "vec_usize_test", ("zeroed_max",)),
        ("vec-usize-err-i32.atz", "vec_usize_test", ("error_i32",)),
        ("vec-trap.atz", "vec_trap_test", ()),
        ("option-test.atz", "option_test", ()),
        ("enum-test.atz", "enum_test", ()),
        ("enum-test-err.atz", "enum_test", ("error",)),
        ("enum-test-err-set.atz", "enum_test", ("error_set",)),
        ("handle-test.atz", "handle_test", ()),
        ("handle-test-err.atz", "handle_test", ("error",)),
        ("iface-test.atz", "interface_test", ()),
        ("closure-test.atz", "closure_test", ()),
        ("hashmap-test.atz", "hashmap_test", ()),
        ("iface-tagged-test.atz", "interface_tagged_test", ()),
        ("orec-test.atz", "owned_record_test", ()),
        ("owned-test.atz", "owned_test", ()),
        ("record-test.atz", "record_test", ()),
        ("union-test.atz", "union_test", ()),
        ("idmap-test.atz", "idmap_test", ()),
    ],
    "numeric": NUMERIC_TESTS,
    "json": JSON_TESTS,
    "model": MODEL_TESTS,
    "editor": [
        ("editor-math-test.atz", "editor_math_test", ()),
        ("editor-json-test.atz", "editor_json_test", ()),
        ("editor-state-test.atz", "editor_state_test", ()),
        ("vector-spline-test.atz", "vector_spline_test", ()),
        ("editor-fit-test.atz", "editor_fit_test", ()),
        ("raster-test.atz", "raster_test", ()),
    ],
    "jiff": [
        *JIFF_LLVM_TESTS,
        ("jiff-now-wasi.atz", "now_wasi", ()),
    ],
}

BROWSER = {
    "editor": [
        ("editor-ui.atz", "editor_ui", ()),
        ("editor-canvas.atz", "editor_canvas", ()),
        ("editor-layers.atz", "editor_layers", ()),
        ("editor-record.atz", "editor_record", ()),
        ("editor-smooth.atz", "editor_smooth", ()),
        ("editor-spline.atz", "editor_spline", ()),
        ("editor-raster.atz", "editor_raster", ()),
        ("editor-ui-test.atz", "editor_ui_test", ()),
        ("editor-canvas-test.atz", "editor_canvas_test", ()),
        ("editor-layers-test.atz", "editor_layers_test", ()),
        ("calligraphy.atz", "calligraphy", ()),
    ],
    "merman": [
        ("merman-editor.atz", "merman_editor", ()),
        ("editor-hello-test.atz", "editor_hello_test", ()),
        ("stylus-recorder.atz", "stylus_recorder", ()),
    ],
    "web": [
        ("crt-browser.atz", "crt_browser", ()),
        ("crt-browser-heapcheck.atz", "crt_browser_heap_check", ()),
        ("webidl-llvm.atz", "webidl_hooks", ()),
        ("webgl-uniforms.atz", "webgl_uniforms", ()),
        ("hello-web.atz", "hello_web", ()),
        ("webidl-events-test-closure.atz", "webidl_events_test", ()),
        ("webidl-events-test-err-pair.atz", "webidl_events_test", ("error_pair",)),
        ("webidl-events-test-err-i32.atz", "webidl_events_test", ("error_i32",)),
        ("webidl-events-test-err-adopt.atz", "webidl_events_test", ("error_adopt",)),
        ("webidl-events-test-err-downcast.atz", "webidl_events_test", ("error_downcast",)),
        ("webidl-events-test-err-outlive.atz", "webidl_events_test", ("error_outlive",)),
        ("webidl-events-test-err-outlive-bound.atz", "webidl_events_test", ("error_outlive_bound",)),
        ("webidl-events-test-err-return.atz", "webidl_events_test", ("error_return",)),
        ("webidl-events-test-err-listener-type.atz", "webidl_events_test", ("error_listener_type",)),
        ("web-wiggle.atz", "web_wiggle", ()),
    ],
}

OF_TRIPLE = {TRIPLE_LINUX: LINUX, TRIPLE_WASI: WASI, TRIPLE_BROWSER: BROWSER}


def _entries():
    """Every (project, name, builder module, arguments, builds) entry: the builds of a name registered under several
    triples merged (its builder, arguments and project agree); and the names of the production apps."""
    out = {}
    production = set()

    def add(project, name, builder, arguments, builds):
        if name in out:
            known = out[name]
            assert known[:3] == (project, builder, arguments), "the module " + name + " registered twice"
            out[name] = (*known[:3], known[3] + builds)
        else:
            out[name] = (project, builder, arguments, builds)

    for project, items in FREE.items():
        for name, builder, arguments in items:
            add(project, name, builder, arguments, ())
    for project, items in LIBS.items():
        for name, builder, arguments, architectures in items:
            add(project, name, builder, arguments, architectures)
    for platforms in [PLATFORMS, PLATFORMS_TEST]:
        for triple, (project, name, builder) in platforms.items():
            add(project, name, builder, (triple,), (triple,))
    for triple, projects in OF_TRIPLE.items():
        for project, items in projects.items():
            for name, builder, arguments, *layer in items:
                assert layer in ([], [PRODUCTION]), (name, layer)
                if layer:
                    production.add(name)
                add(project, name, builder, arguments, (triple,))
    return out, production


_ENTRIES, _PRODUCTION = _entries()


def builds_of(name):
    """The builds of the registered module `name` (empty: it has none)."""
    return _ENTRIES[name][3]


def file_of(name, build):
    """The file of the build `build` of the module `name`."""
    builds = builds_of(name)
    if len(builds) <= 1:
        return name
    return name.removesuffix(".atz") + "-" + build + ".atz"


def modules():
    """All (project, file, builder module, arguments, build, name) entries, a module with no build once with build
    None."""
    out = []
    for name, (project, builder, arguments, builds) in _ENTRIES.items():
        for build in builds or (None,):
            out.append((project, file_of(name, build) if build else name, builder, arguments, build, name))
    return out


assert len({file for _, file, _, _, _, _ in modules()}) == len(modules()), "two modules have one file"


def platform_of(name, triple):
    """The name of the platform layer the app `name` of the triple `triple` runs on: its triple's test layer
    (`PLATFORMS_TEST`) unless it is a production app (`PRODUCTION`) or the triple has none, else its triple's."""
    if triple in PLATFORMS_TEST and name not in _PRODUCTION:
        return PLATFORMS_TEST[triple][1]
    return PLATFORMS[triple][1]


def resolve(name, build):
    """The (project, file) of the registered module a module of the build `build` (None: no build) imports as
    `name`: its build `build`, else its build for `build`'s architecture; None when `name` is not registered. An
    import of a module with neither raises ValueError."""
    if name not in _ENTRIES:
        return None
    project, _, _, builds = _ENTRIES[name]
    if not builds:
        return project, name
    for candidate in [build, ARCH_OF.get(build)]:
        if candidate is not None and candidate in builds:
            return project, file_of(name, candidate)
    raise ValueError(
        "a module "
        + ("importing no llvm target" if build is None else "built for " + build)
        + " imports "
        + name
        + ", which is built for "
        + ", ".join(builds)
        + " only"
    )
