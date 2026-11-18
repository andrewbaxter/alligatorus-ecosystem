"""The ecosystem's projects: each a directory under `builders/` (a Python package) and under `code/` (its modules).
Every entry is (module file, builder module, extra builder args); `resolve` finds a file's project, so a module
importing another names only the file.

A module importing the llvm target (llvm-ir-22.atz), directly or through a library, is built for one of the target's
triples (llvm/llvm_triple.py): `PROJECTS` holds the modules of x86_64 (TRIPLE_X86_64) and the modules importing no
llvm target, `PROJECTS_OF_TRIPLE` those of each other triple. A library built for several triples (a portable one:
built only on the target and the C contract both libcs have) is named by its x86_64 name, which is the file a
builder imports: built for another triple `<t>` its file is `<x86_64 stem>-<t>.atz` (`file_in`: `vec-llvm.atz`,
`vec-llvm-wasm32.atz`; the target itself `llvm-ir-22-wasm32.atz`), also when it has no x86_64 build (the editor's
libraries: `editor-types-wasm32.atz`), and a module built for a triple imports the libraries of that triple
(`resolve`). A module of one triple only (a triple extension, a platform layer, an app) is named freely.

An app runs on a platform (`PLATFORM_OF`: linux on x86_64, a test app there linux with a heap balance check, a WASI
command or a browser module on wasm32): its platform layer (`PLATFORM_FILES`, what `EcoMb.import_platform` imports)
owns the C entry point and how the app is built and run; every other module is built for its triple alone."""

from .jiff import table as jiff_table
from .matrix import table as matrix_table
from .model import iby_llvm_cases
from .ormning import sqlite_db_spec
from .root_mode import APP, IR

# The llvm target's triples (llvm/llvm_triple.py `TRIPLES`).
TRIPLE_X86_64 = "x86_64"
TRIPLE_WASM32 = "wasm32"

# The platforms an app runs on, and their platform layers (imported by their x86_64 name: `resolve`).
PLATFORM_LINUX = "linux"
# The test apps' linux platform: linux's with a heap balance check (platform/linux_heapcheck.py).
PLATFORM_LINUX_HEAPCHECK = "linux-heapcheck"
PLATFORM_WASI = "wasi"
PLATFORM_BROWSER = "browser"
PLATFORM_FILES = {
    PLATFORM_LINUX: "platform-linux.atz",
    PLATFORM_LINUX_HEAPCHECK: "platform-linux-heapcheck.atz",
    PLATFORM_WASI: "platform-wasi.atz",
    PLATFORM_BROWSER: "web-llvm.atz",
}


# The sys-only modules: the memory implementation whose records add, to the public surface (lifetimes.atz,
# destructor.atz), making owned types over raw values, adopting, the `raw`/`forget` keys and the borrow internals.
SYS_FILES = {"lifetimes-sys.atz", "destructor-sys.atz"}
# The builders (project, module) that may import them: the public surfaces themselves, the memory and container
# libraries (their own allocation behind owning constructors), the FFI layers (the targets, libc, libuv, sqlite,
# sockets, PipeWire, WebIDL) and the tests of those.
SYS_IMPORTERS = (
    {
        ("memory", m)
        for m in [
            "lifetimes",
            "destructor",
            "box",
            "box_test",
            "lifetimes_test",
            "destructor_test",
            "borrow_ref_test",
            "owned_returns",
            "loans_test",
            "leveled_test",
            "leveled_loop_llvm",
            "tracker_body_llvm",
        ]
    }
    | {
        ("collections", m)
        for m in [
            "vec",
            "closure",
            "union_test",
            "hashmap",
            "idmap",
            "option",
            "union",
            "record",
            "iface",
            "iface_tagged",
            "closure_test",
            "iface_test",
            "owned_test",
            "owned_tree_test",
            "hashmap_test",
            "orec_test",
            "option_test",
            "record_test",
            "iface_tagged_test",
        ]
    }
    | {
        ("llvm", "scratch"),
        ("llvm", "llvm_coro_test"),
        ("llvm", "llvm_coro_dep_test"),
        ("llvm", "llvm_exc_test"),
        ("javascript", "js_exc_test"),
        ("web", "webidl_hooks"),
        ("pipewire", "pipewire"),
        ("uv", "executor"),
        ("sqlite", "sqlite_rarray"),
        ("sqlite", "sqlite"),
        ("net", "socket"),
        # a read zone keeps views into a byte vec whose ownership it gives up (now_native.py `kept`)
        ("jiff", "now_linux"),
        ("jiff", "now_wasi"),
        # its boxes are owned types over its own heap blocks (destructor.owned_of)
        ("model", "themodel_llvm"),
    }
)

PROJECTS = {
    "ormning": [
        ("good-ormning-sqlite.atz", "sqlite", ()),
        ("good-ormning-sqlite-test.atz", "sqlite_test", ()),
        *sqlite_db_spec.registry_entries(),
        ("good-ormning-pg.atz", "pg", ()),
        ("good-ormning-pg-test.atz", "pg_test", ()),
        ("good-ormning-mariadb.atz", "mariadb", ()),
        ("good-ormning-mariadb-test.atz", "mariadb_test", ()),
    ],
    "matrix": matrix_table.entries(),
    "wasm": [
        ("math-llvm.atz", "math_llvm", ()),
        ("math-test-llvm.atz", "math_test_llvm", ()),
        ("text-llvm.atz", "text_llvm", ()),
        ("text-test-llvm.atz", "text_test_llvm", ()),
        ("float-test-llvm.atz", "float_test_llvm", ()),
        ("random-llvm.atz", "random", ()),
        ("random-test-llvm.atz", "random_test", ()),
        ("wat-float-test.atz", "wat_float_test", ()),
        ("wat-multi-test.atz", "wat_multi_test", ()),
        ("wat-record-test.atz", "wat_record_test", ()),
        ("struct-test-wasm.atz", "struct_test", ("wasm",)),
        ("struct-test-ir.atz", "struct_test", ("llvm",)),
        ("struct-decl-test-wasm.atz", "struct_decl_test", ("wasm",)),
        ("struct-decl-test-ir.atz", "struct_decl_test", ("llvm",)),
        ("struct-decl-err.atz", "struct_decl_test", ("err",)),
        ("wat-table-test.atz", "wat_table_test", ()),
        ("wat-ret-err.atz", "wat_ret_test", ()),
        ("alloc-dep-err-float.atz", "alloc_dep_err", ("float",)),
        ("alloc-dep-err-str.atz", "alloc_dep_err", ("str",)),
        ("wat-2.0.atz", "wat", ()),
    ],
    "wasi": [
        ("wasi-0.1.atz", "wasi", ("wasm",)),
        ("wasi-0.1-llvm.atz", "wasi", ("llvm",)),
        ("hello-wasi.atz", "hello_wasi", ("app",)),
        ("hello-wasi-wat.atz", "hello_wasi", ("wat",)),
    ],
    "llvm": [
        ("llvm-ir-22.atz", "llvm_ir", ()),
        ("llvm-x86_64.atz", "llvm_x86_64", ()),
        ("llvm-triple-x86_64.atz", "llvm_triple", (TRIPLE_X86_64,)),
        ("llvm-record-test.atz", "llvm_record_test", ()),
        ("llvm-coro-test.atz", "llvm_coro_test", ()),
        ("llvm-coro-test-ir.atz", "llvm_coro_test", (IR,)),
        ("llvm-coro-dep-lib.atz", "llvm_coro_dep_test", ("lib",)),
        ("llvm-coro-dep-test.atz", "llvm_coro_dep_test", ("app",)),
        ("llvm-exc-test.atz", "llvm_exc_test", ()),
        ("llvm-exc-test-ir.atz", "llvm_exc_test", (IR,)),
        ("llvm-exc-test-err-thrown-use.atz", "llvm_exc_test", ("err_thrown_use",)),
        ("llvm-data-test.atz", "llvm_data_test", ()),
        ("f80-test.atz", "f80_test", ()),
        ("f80-test-ir.atz", "f80_test", (IR,)),
        ("f80-test-err-plain.atz", "f80_test", ("err_plain",)),
        ("f80-test-err-core.atz", "f80_test", ("err_core",)),
        ("llvm-strict-ref-test.atz", "llvm_strict_ref_test", ()),
        ("llvm-strict-ref-test-ir.atz", "llvm_strict_ref_test", (IR,)),
        ("llvm-i128-test.atz", "llvm_i128_test", ()),
    ],
    "net": [
        ("socket-raw.atz", "socket_raw", ()),
        ("socket.atz", "socket", ()),
        ("socket-test.atz", "socket_test", ()),
    ],
    "postgres": [
        ("postgres-proto.atz", "proto", ()),
        ("postgres.atz", "client", ()),
        ("postgres-test.atz", "client_test", ()),
    ],
    "http": [
        ("http-proto.atz", "proto", ()),
        ("http.atz", "http", ()),
        ("http-test.atz", "test_app", ()),
    ],
    "libc": [("libc-2.42.atz", "libc", ()), ("libc-linux.atz", "libc_linux", ())],
    "platform": [
        ("platform-linux.atz", "linux", ()),
        ("platform-linux-heapcheck.atz", "linux_heapcheck", ()),
        ("heap-balance-test.atz", "heap_balance_test", ()),
        ("heap-balance-test-leak.atz", "heap_balance_test", (True,)),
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
        ("executor-uv-test-err-ret.atz", "executor_test", ("err_ret",)),
        ("executor-uv-test-err-throw.atz", "executor_test", ("err_throw",)),
        ("executor-uv-test-err-pending.atz", "executor_test", ("err_pending",)),
        ("executor-uv-cancel-test.atz", "executor_cancel_test", ()),
        ("executor-uv-cancel-test-err-pending-stream.atz", "executor_cancel_test", ("err_pending_stream",)),
        ("http-static-uv.atz", "http_static", ()),
    ],
    "javascript": [
        ("js-es2020.atz", "js", ()),
        ("js-srcmap-test.atz", "js_srcmap_test", ()),
        ("js-loop-test.atz", "js_loop_test", ()),
        ("js-types-test.atz", "js_types_test", ()),
        ("js-data-test.atz", "js_data_test", ()),
        ("js-exc-test.atz", "js_exc_test", ()),
        ("js-decls-test.atz", "js_decls_test", ("decls",)),
        ("js-decls-app-test.atz", "js_decls_test", ("app",)),
        ("js-fail-member.atz", "js_fail_test", ("member",)),
        ("js-fail-arg.atz", "js_fail_test", ("arg",)),
        ("js-fail-union.atz", "js_fail_test", ("union",)),
        ("js-fail-cond.atz", "js_fail_test", ("cond",)),
        ("js-fail-untyped.atz", "js_fail_test", ("untyped",)),
        ("js-fail-throw.atz", "js_fail_test", ("throw",)),
        ("js-fail-data.atz", "js_fail_test", ("data",)),
        ("js-const-test.atz", "js_const_test", ("lib",)),
        ("js-const-app-test.atz", "js_const_test", ("app",)),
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
        ("css-test.atz", "css_test", ("app",)),
        ("css-test-err-value.atz", "css_test", ("err_value",)),
        ("css-test-err-prop.atz", "css_test", ("err_prop",)),
        ("css-test-err-ident.atz", "css_test", ("err_ident",)),
        ("css-test-err-unit.atz", "css_test", ("err_unit",)),
        ("css-test-err-range.atz", "css_test", ("err_range",)),
        ("css-test-err-prose.atz", "css_test", ("err_prose",)),
        ("css-test-err-urange.atz", "css_test", ("err_urange",)),
        ("css-test-err-at.atz", "css_test", ("err_at",)),
        ("css-test-err-desc.atz", "css_test", ("err_desc",)),
    ],
    "pipewire": [
        ("spa-pod-1.6.atz", "spa_pod", ()),
        ("pipewire-1.6.atz", "pipewire", ()),
    ],
    "synth": [
        ("synth-midi-sine.atz", "synth", (APP,)),
        ("synth-midi-sine-ir.atz", "synth", (IR,)),
    ],
    "editor": [
        ("editor-canvas-shaders.atz", "editor_canvas_shaders", ()),
    ],
    "core": [
        ("meta.atz", "meta", ()),
        ("srcmap.atz", "srcmap", ()),
        ("srcmap-wasm.atz", "srcmap_wasm", ()),
        ("srcmap-wasm-test.atz", "srcmap_wasm_test", ()),
        ("values.atz", "values", ()),
        ("elem-view.atz", "elem_view", ()),
        ("errs.atz", "errs", ()),
        ("errs-test.atz", "errs_test", ()),
        ("errs-test-err-throw.atz", "errs_test", ("err_throw",)),
        ("values-test.atz", "values_test", ("llvm",)),
        ("values-test-ir.atz", "values_test", ("llvm", IR)),
        ("values-test-wasm.atz", "values_test", ("wasm",)),
        ("recursion-test.atz", "recursion_test", ("llvm",)),
        ("recursion-test-wasm.atz", "recursion_test", ("wasm",)),
        ("const-big-lib.atz", "const_big", ("lib",)),
        ("const-big-test.atz", "const_big", ("test",)),
        ("const-kinds-lib.atz", "const_big", ("kinds_lib",)),
        ("const-kinds-test.atz", "const_big", ("kinds_test",)),
    ],
    "memory": [
        ("lifetimes-sys.atz", "lifetimes", ("sys",)),
        ("lifetimes.atz", "lifetimes", ()),
        ("destructor-sys.atz", "destructor", ("sys",)),
        ("lifetimes-test.atz", "lifetimes_test", ("app",)),
        ("lifetimes-test-err.atz", "lifetimes_test", ("err",)),
        ("destructor.atz", "destructor", ()),
        ("destructor-test.atz", "destructor_test", ("app",)),
        ("destructor-test-err.atz", "destructor_test", ("err",)),
        ("destructor-test-err-loan.atz", "destructor_test", ("err_loan",)),
        ("destructor-test-err-borrow.atz", "destructor_test", ("err_borrow",)),
        ("destructor-test-err-move.atz", "destructor_test", ("err_move",)),
        ("destructor-test-err-plain.atz", "destructor_test", ("err_plain",)),
        ("readonly.atz", "readonly", ()),
        ("readonly-test.atz", "readonly_test", ("app",)),
        ("readonly-test-err-ro.atz", "readonly_test", ("err_ro",)),
        ("readonly-test-err-sealed.atz", "readonly_test", ("err_sealed",)),
        ("leveled-test.atz", "leveled_test", (APP,)),
        ("leveled-test-err-drop.atz", "leveled_test", ("err_drop",)),
        ("leveled-test-err-level.atz", "leveled_test", ("err_level",)),
        ("leveled-loop-test-llvm.atz", "leveled_loop_llvm", ("inline",)),
        ("leveled-struct-test-err-floor-llvm.atz", "leveled_loop_llvm", ("err_struct_floor",)),
        ("leveled-arr-test-err-floor-llvm.atz", "leveled_loop_llvm", ("err_arr_floor",)),
        ("leveled-test-err-set-llvm.atz", "leveled_loop_llvm", ("err_set",)),
        ("loans-test.atz", "loans_test", ()),
        ("loans-test-err-move.atz", "loans_test", ("err_move",)),
        ("loans-test-err-set.atz", "loans_test", ("err_set",)),
        ("loans-test-err-mut.atz", "loans_test", ("err_mut",)),
        ("loans-test-err-read.atz", "loans_test", ("err_read",)),
        ("loans-test-err-pass.atz", "loans_test", ("err_pass",)),
        ("loans-test-err-typed.atz", "loans_test", ("err_typed",)),
        ("loans-test-err-moved.atz", "loans_test", ("err_moved",)),
        ("loans-test-err-branch.atz", "loans_test", ("err_branch",)),
        ("loans-test-err-escape.atz", "loans_test", ("err_escape",)),
        ("loans-test-err-escape-borrow.atz", "loans_test", ("err_escape_borrow",)),
        ("loans-test-err-wrap-set.atz", "loans_test", ("err_wrap_set",)),
        ("loans-test-err-wrap-take.atz", "loans_test", ("err_wrap_take",)),
        ("loans-test-err-wrap-bound.atz", "loans_test", ("err_wrap_bound",)),
        ("public-test.atz", "public_test", (APP,)),
        ("public-test-err-adopt.atz", "public_test", ("err_adopt",)),
        ("public-test-err-type.atz", "public_test", ("err_type",)),
        ("public-test-err-raw.atz", "public_test", ("err_raw",)),
        ("public-test-err-forget.atz", "public_test", ("err_forget",)),
        ("tracker-body-test-llvm.atz", "tracker_body_llvm", ("loop",)),
        ("tracker-body-test-err-llvm.atz", "tracker_body_llvm", ("err_borrow",)),
        ("owned-returns-test-llvm.atz", "owned_returns", ()),
        ("defer.atz", "defer", ()),
        ("defer-test-wasm.atz", "defer_test", ("wasm",)),
        ("defer-test.atz", "defer_test", ("llvm",)),
        ("box-llvm.atz", "box", ("box",)),
        ("view-test-lib-llvm.atz", "view_test_lib", ()),
        ("shared-llvm.atz", "box", ("shared",)),
        ("cell-llvm.atz", "box", ("cell",)),
        ("borrow-ref-test.atz", "borrow_ref_test", ()),
        ("box-test.atz", "box_test", ()),
        ("box-test-err-borrow-elem.atz", "box_test", ("borrow_elem",)),
        ("box-test-err-shared-set.atz", "box_test", ("shared_set",)),
        ("box-test-err-ref-set.atz", "box_test", ("ref_set",)),
        ("box-test-err-reader-set.atz", "box_test", ("reader_set",)),
        ("box-test-err-guard-move.atz", "box_test", ("guard_move",)),
        ("box-trap-rw.atz", "box_test", ("rw",)),
        ("box-trap-wr.atz", "box_test", ("wr",)),
        ("box-trap-ww.atz", "box_test", ("ww",)),
    ],
    "model": [
        ("themodel.atz", "themodel", ()),
        ("themodel-test.atz", "themodel_test", ()),
        ("themodel-dynamic.atz", "themodel_dynamic", ()),
        ("themodel-dynamic-test.atz", "themodel_dynamic_test", ()),
        ("themodel-js.atz", "themodel_js", ()),
        ("themodel-js-test.atz", "themodel_js_test", ()),
        ("themodel-llvm.atz", "themodel_llvm", ()),
        ("themodel-llvm-test.atz", "themodel_llvm_test", ()),
        ("model-json.atz", "model_json", ()),
        ("model-json-dynamic.atz", "model_json_dynamic", ()),
        ("model-json-js.atz", "model_json_js", ()),
        ("model-json-js-test.atz", "model_json_js_test", ()),
        ("model-json-dynamic-test.atz", "model_json_dynamic_test", ()),
        ("inarybay.atz", "inarybay", ()),
        ("inarybay-test.atz", "inarybay_test", ()),
        ("inarybay-dynamic.atz", "inarybay_dynamic", ()),
        ("inarybay-dynamic-test.atz", "inarybay_dynamic_test", ()),
        ("inarybay-llvm.atz", "inarybay_llvm", ()),
        ("inarybay-llvm-test-setup.atz", "inarybay_llvm_test", ("setup",)),
        ("inarybay-llvm-test.atz", "inarybay_llvm_test", ("test",)),
        *iby_llvm_cases.FORMATS.entries(),
        *iby_llvm_cases.NETWORK.entries(),
        ("inarybay-formats-test.atz", "inarybay_formats_test", ()),
        ("inarybay-network-test.atz", "inarybay_network_test", ()),
        ("inarybay-unit-ok.atz", "inarybay_unit", ("ok",)),
        ("inarybay-unit-type-mismatch.atz", "inarybay_unit", ("type_mismatch",)),
        (
            "inarybay-unit-constraint-mismatch.atz",
            "inarybay_unit",
            ("constraint_mismatch",),
        ),
        (
            "inarybay-unit-unresolved-output.atz",
            "inarybay_unit",
            ("unresolved_output",),
        ),
        (
            "inarybay-unit-cross-array-boundary.atz",
            "inarybay_unit",
            ("cross_array_boundary",),
        ),
        (
            "inarybay-unit-unconnected-field.atz",
            "inarybay_unit",
            ("unconnected_field",),
        ),
        (
            "inarybay-unit-overlapping-range.atz",
            "inarybay_unit",
            ("overlapping_range",),
        ),
        (
            "inarybay-unit-value-escapes-one-variant.atz",
            "inarybay_unit",
            ("value_escapes_one_variant",),
        ),
        (
            "inarybay-unit-default-tag-unconsumed.atz",
            "inarybay_unit",
            ("default_tag_unconsumed",),
        ),
        (
            "inarybay-unit-param-outside-procedure.atz",
            "inarybay_unit",
            ("param_outside_procedure",),
        ),
        (
            "inarybay-unit-procedure-captures-outer-value.atz",
            "inarybay_unit",
            ("procedure_captures_outer_value",),
        ),
    ],
    "jiff": [
        *jiff_table.core_entries(),
        ("jiff-dynamic-build.atz", "kit_dynamic", ("build",)),
        ("jiff-tzdb.atz", "tzdb_module", ()),
        ("jiff-dynamic.atz", "kit_dynamic", ("full",)),
        ("jiff-llvm.atz", "kit_native", ()),
        ("jiff-js.atz", "kit_js", ()),
        ("jiff-dynamic-bench-tzdb-1.atz", "bench_tzdb", (1,)),
        ("jiff-dynamic-bench-tzdb-2001.atz", "bench_tzdb", (2001,)),
        ("jiff-dynamic-bench-tzdb-20001.atz", "bench_tzdb", (20001,)),
        *jiff_table.entries(jiff_table.TARGETS_NATIVE),
        ("jiff-now-linux.atz", "now_linux", ()),
        ("jiff-llvm-test-now.atz", "now_roots", ("llvm", "jiff-now-linux.atz")),
        ("jiff-js-test-now.atz", "now_roots", ("js", "jiff-js.atz")),
    ],
    "json": [
        ("json.atz", "json", ()),
        ("json-llvm.atz", "json_target", ()),
        ("json-echo-libc.atz", "json_echo", ()),
        ("json-echo-libc-ir.atz", "json_echo", (IR,)),
        ("json-two-libc.atz", "json_two", ()),
        ("json-two-libc-ir.atz", "json_two", (IR,)),
        ("json-two-libc-err-parser-escape.atz", "json_two", ("err_parser_escape",)),
        ("json-two-libc-err-text-mut.atz", "json_two", ("err_text_mut",)),
        ("json-two-libc-err-writer-moved.atz", "json_two", ("err_writer_moved",)),
        ("json-dynamic.atz", "json_dynamic", ()),
        ("json-js.atz", "json_js", ()),
        ("json-js-test.atz", "json_js_test", ()),
        ("json-echo-dynamic.atz", "json_echo_dynamic", ()),
    ],
    "collections": [
        ("orec-test.atz", "orec_test", ()),
        ("orec-test-err-ouse.atz", "orec_test", ("err_ouse",)),
        ("orec-test-err-pm2.atz", "orec_test", ("err_pm2",)),
        ("orec-test-err-fmv2.atz", "orec_test", ("err_fmv2",)),
        ("orec-test-err-fmvbr1.atz", "orec_test", ("err_fmvbr1",)),
        ("orec-test-err-fmvw.atz", "orec_test", ("err_fmvw",)),
        ("orec-test-err-bwmv.atz", "orec_test", ("err_bwmv",)),
        ("orec-test-err-bpmv.atz", "orec_test", ("err_bpmv",)),
        ("orec-test-err-pmw.atz", "orec_test", ("err_pmw",)),
        ("orec-test-err-br1.atz", "orec_test", ("err_br1",)),
        ("orec-test-err-umuse.atz", "orec_test", ("err_umuse",)),
        ("orec-test-err-vbind.atz", "orec_test", ("err_vbind",)),
        ("orec-test-err-lftwo.atz", "orec_test", ("err_lftwo",)),
        ("orec-test-err-lfset.atz", "orec_test", ("err_lfset",)),
        ("orec-test-err-lfbad.atz", "orec_test", ("err_lfbad",)),
        ("orec-test-err-lfnest2.atz", "orec_test", ("err_lfnest2",)),
        ("orec-test-err-lftwoin2.atz", "orec_test", ("err_lftwoin2",)),
        ("orec-test-err-lfrefmut.atz", "orec_test", ("err_lfrefmut",)),
        ("orec-test-err-lfchain.atz", "orec_test", ("err_lfchain",)),
        ("orec-test-err-ptmp.atz", "orec_test", ("err_ptmp",)),
        ("orec-test-err-ubwmv.atz", "orec_test", ("err_ubwmv",)),
        ("orec-test-err-ubfmv.atz", "orec_test", ("err_ubfmv",)),
        ("slice-llvm.atz", "slice", ()),
        ("option-llvm.atz", "option", ()),
        ("vec-llvm.atz", "vec", ()),
        ("vec-test.atz", "vec_test", ("app",)),
        ("vec-test-err-cast.atz", "vec_test", ("err_cast",)),
        ("vec-test-err-temp.atz", "vec_test", ("err_temp",)),
        ("vec-trap.atz", "vec_trap_test", ()),
        ("tuple-test-wasm.atz", "tuple_test", ("wasm",)),
        ("tuple-test.atz", "tuple_test", ("llvm",)),
        ("option-test.atz", "option_test", ()),
        ("union-llvm.atz", "union", ()),
        ("iface-tagged-llvm.atz", "iface_tagged", ()),
        ("iface-tagged-test.atz", "iface_tagged_test", ()),
        ("union-test.atz", "union_test", ()),
        ("union-test-err-dropbr.atz", "union_test", ("err_drop_borrowed",)),
        ("union-test-err-dropuse.atz", "union_test", ("err_drop_use",)),
        ("union-test-err-ifmoved.atz", "union_test", ("err_if_moved",)),
        ("union-test-err-takemoved.atz", "union_test", ("err_take_moved",)),
        ("union-test-err-brmoved.atz", "union_test", ("err_borrow_moved",)),
        ("enum-llvm.atz", "enumeration", ()),
        ("enum-test.atz", "enum_test", ()),
        ("enum-test-err.atz", "enum_test", ("err",)),
        ("enum-test-err-set.atz", "enum_test", ("err_set",)),
        ("handle-llvm.atz", "handle", ()),
        ("handle-test.atz", "handle_test", ()),
        ("handle-test-err.atz", "handle_test", ("err",)),
        ("bool-test-wasm.atz", "bool_test", ("wasm",)),
        ("bool-test.atz", "bool_test", ("llvm",)),
        ("map-llvm.atz", "hashmap", (True,)),
        ("set-llvm.atz", "hashmap", (False,)),
        ("idmap-llvm.atz", "idmap", ()),
        ("idmap-test-llvm.atz", "idmap_test", ()),
        ("hashmap-test.atz", "hashmap_test", ()),
        ("owned-test.atz", "owned_test", ()),
        ("owned-tree-test.atz", "owned_tree_test", ()),
        ("owned-test-ir.atz", "owned_test", ("ir",)),
        ("owned-test-err-alias.atz", "owned_test", ("err_alias",)),
        ("owned-test-err-temp.atz", "owned_test", ("err_temp",)),
        ("owned-test-err-recv.atz", "owned_test", ("err_recv",)),
        ("iface-llvm.atz", "iface", ()),
        ("iface-test.atz", "iface_test", ()),
        ("record-llvm.atz", "record", ()),
        ("record-test.atz", "record_test", ()),
        ("closure-llvm.atz", "closure", ()),
        ("closure-test.atz", "closure_test", ()),
        ("closure-test-err-cb-binding.atz", "closure_test", ("err_cb_binding",)),
        ("closure-test-err-cb-ref.atz", "closure_test", ("err_cb_ref",)),
    ],
}


def file_in(file, triple):
    """The file of the library named `file` (its x86_64 name) built for `triple`."""
    if triple == TRIPLE_X86_64:
        return file
    return file.removesuffix(".atz") + "-" + triple + ".atz"


# The libraries built for wasm32 (by their x86_64 name), by project.
_LIBS_WASM32 = {
    "llvm": [("llvm-ir-22.atz", "llvm_ir", ())],
    "collections": [
        ("closure-llvm.atz", "closure", ()),
        ("enum-llvm.atz", "enumeration", ()),
        ("handle-llvm.atz", "handle", ()),
        ("idmap-llvm.atz", "idmap", ()),
        ("iface-llvm.atz", "iface", ()),
        ("iface-tagged-llvm.atz", "iface_tagged", ()),
        ("map-llvm.atz", "hashmap", (True,)),
        ("option-llvm.atz", "option", ()),
        ("record-llvm.atz", "record", ()),
        ("set-llvm.atz", "hashmap", (False,)),
        ("slice-llvm.atz", "slice", ()),
        ("union-llvm.atz", "union", ()),
        ("vec-llvm.atz", "vec", ()),
    ],
    "editor": [
        ("editor-types.atz", "editor_types", ()),
        ("editor-mem.atz", "editor_mem", ()),
        ("editor-json.atz", "editor_json", ()),
        ("editor-state.atz", "editor_state", ()),
        ("vector-spline.atz", "vector_spline", ()),
        ("editor-fit.atz", "editor_fit", ()),
        ("raster-color.atz", "raster_color", ()),
        ("raster-tiles.atz", "raster_tiles", ()),
        ("raster-brush.atz", "raster_brush", ()),
        ("image-png.atz", "image_png", ()),
        ("editor-ui.atz", "editor_ui", ()),
        ("editor-canvas.atz", "editor_canvas", ()),
        ("editor-layers.atz", "editor_layers", ()),
        ("editor-record.atz", "editor_record", ()),
        ("editor-smooth.atz", "editor_smooth", ()),
        ("editor-spline.atz", "editor_spline", ()),
        ("editor-raster.atz", "editor_raster", ()),
    ],
    "jiff": [("jiff-llvm.atz", "kit_native", ())],
    "json": [("json-llvm.atz", "json_target", ())],
    "libc": [("libc-2.42.atz", "libc", ())],
    "memory": [
        ("shared-llvm.atz", "box", ("shared",)),
        ("cell-llvm.atz", "box", ("cell",)),
        ("box-llvm.atz", "box", ("box",)),
        ("view-test-lib-llvm.atz", "view_test_lib", ()),
    ],
    "merman": [("merman-editor-llvm.atz", "merman_editor", ())],
    "wasi": [("wasi-0.1-llvm.atz", "wasi", ("llvm",))],
    "wasm": [
        ("math-llvm.atz", "math_llvm", ()),
        ("text-llvm.atz", "text_llvm", ()),
        ("random-llvm.atz", "random", ()),
    ],
    "web": [
        ("webidl-llvm.atz", "webidl_hooks", ()),
        ("web-llvm.atz", "web_app", ()),
        ("webgl-uniforms.atz", "webgl_uniforms", ()),
    ],
}

# The modules of wasm32 only: its target parameters, its extension, the WASI platform layer and WASI's parts of
# libraries.
_ONLY_WASM32 = {
    "llvm": [
        ("llvm-triple-wasm32.atz", "llvm_triple", (TRIPLE_WASM32,)),
        ("llvm-wasm32.atz", "llvm_wasm32", ()),
    ],
    "platform": [("platform-wasi.atz", "wasi", ())],
    "jiff": [("jiff-now-wasi.atz", "now_wasi", ())],
}

# The apps of each wasm32 platform, by project.
_APPS_WASI = {
    "wasm32": [("hello-wasm32.atz", "hello", ())],
    "memory": [
        ("box-test-wasm32.atz", "box_test", ()),
        ("box-trap-rw-wasm32.atz", "box_test", ("rw",)),
        ("box-trap-wr-wasm32.atz", "box_test", ("wr",)),
        ("box-trap-ww-wasm32.atz", "box_test", ("ww",)),
        ("borrow-ref-test-wasm32.atz", "borrow_ref_test", ()),
        ("loans-test-wasm32.atz", "loans_test", ()),
        ("leveled-test-wasm32.atz", "leveled_test", (APP,)),
    ],
    "collections": [
        ("vec-test-wasm32.atz", "vec_test", (APP,)),
        ("closure-test-wasm32.atz", "closure_test", ()),
        ("hashmap-test-wasm32.atz", "hashmap_test", ()),
        ("iface-tagged-test-wasm32.atz", "iface_tagged_test", ()),
        ("orec-test-wasm32.atz", "orec_test", ()),
        ("owned-test-wasm32.atz", "owned_test", ()),
        ("record-test-wasm32.atz", "record_test", ()),
        ("union-test-wasm32.atz", "union_test", ()),
        ("idmap-test-wasm32.atz", "idmap_test", ()),
    ],
    "wasm": [
        ("text-test-wasm32.atz", "text_test_llvm", ()),
        ("float-test-wasm32.atz", "float_test_llvm", ()),
        ("math-test-wasm32.atz", "math_test_llvm", ()),
        ("random-test-wasm32.atz", "random_test", ()),
    ],
    "json": [
        ("json-echo-wasm32.atz", "json_echo", ()),
        ("json-two-wasm32.atz", "json_two", ()),
    ],
    "editor": [
        ("editor-math-test.atz", "editor_math_test", ()),
        ("editor-json-test.atz", "editor_json_test", ()),
        ("editor-state-test.atz", "editor_state_test", ()),
        ("vector-spline-test.atz", "vector_spline_test", ()),
        ("editor-fit-test.atz", "editor_fit_test", ()),
        ("raster-test.atz", "raster_test", ()),
    ],
    "jiff": [
        *jiff_table.entries([jiff_table.TARGET_WASM32]),
        ("jiff-wasm32-test-now.atz", "now_roots", ("wasm32", "jiff-now-wasi.atz")),
    ],
}

_APPS_BROWSER = {
    "editor": [
        ("editor-ui-test.atz", "editor_ui_test", ()),
        ("editor-canvas-test.atz", "editor_canvas_test", ()),
        ("editor-layers-test.atz", "editor_layers_test", ()),
        ("calligraphy.atz", "calligraphy", ()),
    ],
    "merman": [
        ("editor-hello-test-llvm.atz", "editor_hello_test_llvm", ()),
        ("stylus-recorder.atz", "stylus_recorder", ()),
    ],
    "web": [
        ("hello-web-llvm.atz", "hello_web", ()),
        ("webidl-events-test-closure-llvm.atz", "webidl_events_test_llvm", ()),
        ("webidl-events-test-err-pair-llvm.atz", "webidl_events_test_llvm", ("err_pair",)),
        ("webidl-events-test-err-i32-llvm.atz", "webidl_events_test_llvm", ("err_i32",)),
        ("webidl-events-test-err-adopt-llvm.atz", "webidl_events_test_llvm", ("err_adopt",)),
        ("webidl-events-test-err-downcast-llvm.atz", "webidl_events_test_llvm", ("err_downcast",)),
        ("webidl-events-test-err-outlive-llvm.atz", "webidl_events_test_llvm", ("err_outlive",)),
        ("webidl-events-test-err-listener-type-llvm.atz", "webidl_events_test_llvm", ("err_listener_type",)),
        ("web-wiggle.atz", "web_wiggle", ()),
    ],
}


def _merged(*tables):
    out = {}
    for table in tables:
        for project, items in table.items():
            out.setdefault(project, []).extend(items)
    return out


# {triple: {project: entries}}: the modules of each triple but x86_64.
PROJECTS_OF_TRIPLE = {
    TRIPLE_WASM32: _merged(
        {project: [(file_in(f, TRIPLE_WASM32), s, a) for f, s, a in libs] for project, libs in _LIBS_WASM32.items()},
        _ONLY_WASM32,
        _APPS_WASI,
        _APPS_BROWSER,
    ),
}

# The platform of each app (by file) that is not linux's.
_PLATFORM_OF = {
    **{f: PLATFORM_WASI for items in _APPS_WASI.values() for f, _, _ in items},
    **{f: PLATFORM_BROWSER for items in _APPS_BROWSER.values() for f, _, _ in items},
}


# The x86_64 apps that are not tests: they run on linux's production layer; every other x86_64 module (the test apps,
# and the libraries, which import no platform) is the heap-checking test layer's.
_APPS_LINUX = {"synth-midi-sine.atz", "http-static-uv.atz"}


def modules():
    """All (project, file, builder module, args, triple, platform) entries: a module of x86_64 is linux's when it is a
    production app (`_APPS_LINUX`), the heap-checking test layer's otherwise, a wasm32 app its platform's, a wasm32
    library none's."""
    native = [
        (p, f, s, a, TRIPLE_X86_64, PLATFORM_LINUX if f in _APPS_LINUX else PLATFORM_LINUX_HEAPCHECK)
        for p, items in PROJECTS.items()
        for f, s, a in items
    ]
    return native + [
        (p, f, s, a, t, _PLATFORM_OF.get(f))
        for t, projects in PROJECTS_OF_TRIPLE.items()
        for p, items in projects.items()
        for f, s, a in items
    ]


_PROJECT_OF = {f: p for p, f, _, _, _, _ in modules()}
assert len(_PROJECT_OF) == len(modules()), "a module file registered twice"

# The x86_64 names of the libraries built for a triple but x86_64.
_LIBS_TRIPLED = {f for items in _LIBS_WASM32.values() for f, _, _ in items}


def resolve(file, triple):
    """The (project, file) of the registered module a module built for `triple` imports as `file`: a library built
    for a triple but x86_64 by its x86_64 name, its build for `triple` (KeyError when it has none), any other
    registered module by its file; None when `file` is not registered."""
    if file in _LIBS_TRIPLED:
        resolved = file_in(file, triple)
        return _PROJECT_OF[resolved], resolved
    if file not in _PROJECT_OF:
        return None
    return _PROJECT_OF[file], file
