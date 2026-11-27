"""The ecosystem's projects: each a directory under `builders/` (a Python package) and under `code/` (its modules).
A module is registered by its name (the file other modules import it by: `resolve`, so an import names only the
name) with its builder module, extra builder arguments and the builds it has.

A build is what a module importing the llvm target (llvm_ir_22.atz), directly or through another module, is compiled
for, one of:

- an architecture (`ARCH_*`, llvm/llvm_arch.py): the module is portable on it, written against the target, its
  architecture's extension (llvm_x86_64.atz, llvm_wasm32.atz) and the C runtime's core (libc_core.atz) alone, so a
  module of any platform on that architecture imports it (`LIBS`: each library lists its architectures);
- a target triple (`TRIPLE_*`): the module is one platform's (`OF_TRIPLE`): it uses what only that platform has (its
  platform layer, `PLATFORMS`, an app's C entry point and build, a test app's the triple's test layer when it has one,
  `PLATFORMS_TEST`: Linux's, WASI's and the browser's with a heap balance check; the hosted C library libc_hosted.atz,
  WASI's or the browser host's imports), and imports the modules of its triple and of its triple's architecture
  (`ARCH_OF`).

A module importing no llvm target has no build (`FREE`): any module imports it. A module with one build is its name's
file; one with several (a library portable on both architectures, a test app run on two platforms, the hosted C
library of Linux and WASI) has a file per build, its name suffixed by the build (`vec_llvm_x86_64.atz`,
`vec_llvm_wasm32.atz`; `box_test_x86_64_unknown_linux_gnu.atz`, `box_test_wasm32_unknown_wasi.atz`), and a module
importing it gets the build its own build may import. An import of a module with no build the importer may import
(a portable library importing a platform's module, a browser module importing libc_hosted.atz, a module of one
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
from .ormning import pg_db_spec, sqlite_db_spec

# How an llvm app module ends (root_mode.py `root_mode_finish`, the mode argument of the builders taking one): build an
# app, or log the rendered IR (the `-ir` modules, checked by tests/tools/ir_lines.sh).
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
    TRIPLE_LINUX: ("platform", "platform_linux.atz", "linux"),
    TRIPLE_WASI: ("platform", "platform_wasi.atz", "wasi"),
    TRIPLE_BROWSER: ("web", "platform_browser.atz", "platform_browser"),
}
# The test platform layer of a triple, (project, name, builder module): its platform layer with a check of the run
# (platform_linux_heap_check.atz, platform_wasi_heap_check.atz, platform_browser_heap_check.atz: a heap balance check),
# the layer of every app of the triple but the production apps (`PRODUCTION`). Its builder takes the triple.
PLATFORMS_TEST = {
    TRIPLE_LINUX: ("platform", "platform_linux_heap_check.atz", "linux_heap_check"),
    TRIPLE_WASI: ("platform", "platform_wasi_heap_check.atz", "wasi_heap_check"),
    TRIPLE_BROWSER: ("web", "platform_browser_heap_check.atz", "platform_browser_heap_check"),
}

# The sys-only modules: the memory implementation whose records add, to the public surface (lifetimes.atz,
# destructor.atz), making owned types over raw values, adopting, the `raw`/`forget` keys and the borrow internals;
# and vec's implementation (vec_llvm_sys.atz), which adds the key of a vec's raw storage (`data_key`).
SYS_FILES = {"lifetimes_sys.atz", "destructor_sys.atz", "vec_llvm_sys.atz"}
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
            "thread_aspects_test",
            "static",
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
        ("llvm", "coroutine_dynamic"),
        ("llvm", "llvm_coroutine_test"),
        ("llvm", "llvm_coroutine_dependency_test"),
        ("llvm", "llvm_exception_test"),
        ("javascript", "js_exception_test"),
        ("web", "webidl_hooks"),
        ("pipewire", "pipewire"),
        ("uv", "executor"),
        # box.py's mutex variant (an owned type over a raw block, as the other box variants)
        ("uv", "mutex"),
        # the executor's escape probes own heap blocks through destructor_sys's `type`
        ("uv", "executor_test"),
        # the executor's cancellation test: libc's `pipe` fills descriptor pairs in vec storage through vec's `data_key`
        ("uv", "executor_cancel_test"),
        ("uv", "coroutine_dynamic_test"),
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
    "compress": [
        ("crc32.atz", "crc32", ()),
        ("inflate.atz", "inflate", ()),
        ("inflate_test.atz", "inflate_test", ()),
        ("zip_reader.atz", "zip_reader", ()),
        ("zip_reader_test.atz", "zip_reader_test", ()),
    ],
    "jvm": [
        ("jvm_class_file.atz", "class_file", ()),
        ("jvm_class_file_test.atz", "class_file_test", ()),
        ("jvm_jar.atz", "jar", ()),
        ("jvm_jar_test.atz", "jar_test", ()),
        ("jvm_assembler.atz", "assembler", ()),
        ("jvm_assembler_test.atz", "assembler_test", ()),
        ("jvm_assembler_fail_limit.atz", "assembler_fail_test", ("limit",)),
        ("jvm_assembler_fail_unmarked.atz", "assembler_fail_test", ("unmarked",)),
        ("jvm_assembler_fail_dead.atz", "assembler_fail_test", ("dead",)),
        ("java_types.atz", "java", ("types",)),
        ("java.atz", "java", ()),
        ("java_test.atz", "java_test", ()),
        ("java_jar_test.atz", "java_jar_test", ("run",)),
        ("java_jar_app_test.atz", "java_jar_test", ("app",)),
        ("java_jar_fail_overload.atz", "java_jar_test", ("overload",)),
        ("java_jar_fail_protected.atz", "java_jar_test", ("protected",)),
        ("java_jar_fail_duplicate.atz", "java_jar_test", ("duplicate",)),
    ],
    "ormning": [
        ("good_ormning_sqlite.atz", "sqlite", ()),
        ("good_ormning_sqlite_test.atz", "sqlite_test", ()),
        ("good_ormning_pg.atz", "pg", ()),
        ("good_ormning_pg_test.atz", "pg_test", ()),
        ("good_ormning_mariadb.atz", "mariadb", ()),
        ("good_ormning_mariadb_test.atz", "mariadb_test", ()),
    ],
    "javascript": [
        ("js_es2020_types.atz", "js", ("types",)),
        ("js_es2020_host.atz", "js", ("host",)),
        ("js_es2020.atz", "js", ()),
        ("js_source_map_test.atz", "js_source_map_test", ()),
        ("js_loop_test.atz", "js_loop_test", ()),
        ("js_types_test.atz", "js_types_test", ()),
        ("js_reference_test.atz", "js_reference_test", ("test",)),
        ("js_fail_reference.atz", "js_reference_test", ("fail",)),
        ("js_data_test.atz", "js_data_test", ()),
        ("js_exception_test.atz", "js_exception_test", ()),
        ("js_declarations_test.atz", "js_declarations_test", ("declarations",)),
        ("js_declarations_app_test.atz", "js_declarations_test", (APP,)),
        ("js_fail_member.atz", "js_fail_test", ("member",)),
        ("js_fail_argument.atz", "js_fail_test", ("argument",)),
        ("js_fail_union.atz", "js_fail_test", ("union",)),
        ("js_fail_condition.atz", "js_fail_test", ("condition",)),
        ("js_fail_untyped.atz", "js_fail_test", ("untyped",)),
        ("js_fail_throw.atz", "js_fail_test", ("throw",)),
        ("js_fail_data.atz", "js_fail_test", ("data",)),
        ("js_const_test.atz", "js_const_test", ("library",)),
        ("js_const_app_test.atz", "js_const_test", (APP,)),
    ],
    "glsl": [
        ("glsl_es_3_00_types.atz", "glsl", ("types",)),
        ("glsl_es_3_00_host.atz", "glsl", ("host",)),
        ("glsl_es_3_00.atz", "glsl", ()),
    ],
    "web": [
        ("webidl_types.atz", "webidl", ("types",)),
        ("webidl_host.atz", "webidl", ("host",)),
        ("webidl.atz", "webidl", ()),
        ("webidl_js.atz", "webidl_js", ()),
    ],
    "css": [
        ("css_definitions.atz", "css", ("definitions",)),
        ("css.atz", "css", ()),
        ("css_classes.atz", "css_classes", ()),
        ("css_test.atz", "css_test", (APP,)),
        ("css_test_error_value.atz", "css_test", ("error_value",)),
        ("css_test_error_property.atz", "css_test", ("error_property",)),
        ("css_test_error_identifier.atz", "css_test", ("error_identifier",)),
        ("css_test_error_unit.atz", "css_test", ("error_unit",)),
        ("css_test_error_range.atz", "css_test", ("error_range",)),
        ("css_test_error_prose.atz", "css_test", ("error_prose",)),
        ("css_test_error_unicode_range.atz", "css_test", ("error_unicode_range",)),
        ("css_test_error_at.atz", "css_test", ("error_at",)),
        ("css_test_error_description.atz", "css_test", ("error_description",)),
    ],
    "pipewire": [
        ("spa_pod_1_6.atz", "spa_pod", ()),
    ],
    "editor": [
        ("editor_canvas_shaders.atz", "editor_canvas_shaders", ()),
    ],
    "core": [
        ("meta.atz", "meta", ()),
        ("source_map.atz", "source_map", ()),
        ("source_map_wasm.atz", "source_map_wasm", ()),
        ("source_map_wasm_test.atz", "source_map_wasm_test", ()),
        ("values.atz", "values", ()),
        ("elem_view.atz", "elem_view", ()),
        ("errs.atz", "errs", ()),
        ("errs_test.atz", "errs_test", ()),
        ("errs_test_error_throw.atz", "errs_test", ("error_throw",)),
        ("reference_test_library.atz", "reference_test", ("library",)),
        ("const_big_library.atz", "const_big", ("library",)),
        ("const_big_test.atz", "const_big", ("test",)),
        ("const_kinds_library.atz", "const_big", ("kinds_library",)),
        ("const_kinds_test.atz", "const_big", ("kinds_test",)),
    ],
    "memory": [
        ("lifetimes_sys.atz", "lifetimes", ("sys",)),
        ("lifetimes.atz", "lifetimes", ()),
        ("destructor_sys.atz", "destructor", ("sys",)),
        ("destructor.atz", "destructor", ()),
        ("readonly.atz", "readonly", ()),
        ("borrow_ref_test_dynamic.atz", "borrow_ref_dynamic_test", ("test",)),
        ("borrow_ref_test_dynamic_field.atz", "borrow_ref_dynamic_test", ("field",)),
        ("borrow_ref_test_dynamic_error_bind.atz", "borrow_ref_dynamic_test", ("error_bind",)),
        ("borrow_ref_test_dynamic_error_pass.atz", "borrow_ref_dynamic_test", ("error_pass",)),
        ("borrow_ref_test_dynamic_error_return.atz", "borrow_ref_dynamic_test", ("error_return",)),
        ("borrow_ref_test_dynamic_error_swap.atz", "borrow_ref_dynamic_test", ("error_swap",)),
        ("borrow_ref_test_dynamic_error_part.atz", "borrow_ref_dynamic_test", ("error_part",)),
        ("borrow_ref_test_dynamic_error_set.atz", "borrow_ref_dynamic_test", ("error_set",)),
        ("js_borrow_ref_test.atz", "js_borrow_ref_test", ("test",)),
        ("js_borrow_ref_test_error_bind.atz", "js_borrow_ref_test", ("error_bind",)),
        ("js_borrow_ref_test_error_pass.atz", "js_borrow_ref_test", ("error_pass",)),
        ("js_borrow_ref_test_error_return.atz", "js_borrow_ref_test", ("error_return",)),
        ("js_borrow_ref_test_error_part.atz", "js_borrow_ref_test", ("error_part",)),
        ("js_borrow_ref_test_error_set.atz", "js_borrow_ref_test", ("error_set",)),
        ("js_borrow_ref_test_error_swap.atz", "js_borrow_ref_test", ("error_swap",)),
        ("js_borrow_ref_test_gen_library.atz", "js_borrow_ref_test", ("generator_library",)),
        ("js_borrow_ref_test_gen.atz", "js_borrow_ref_test", ("generated",)),
        ("js_borrow_ref_test_error_generated.atz", "js_borrow_ref_test", ("error_generated",)),
    ],
    "model": [
        ("themodel.atz", "themodel", ()),
        ("themodel_test.atz", "themodel_test", ()),
        ("themodel_dynamic.atz", "themodel_dynamic", ()),
        ("themodel_dynamic_test.atz", "themodel_dynamic_test", ()),
        ("themodel_js.atz", "themodel_js", ()),
        ("themodel_js_test.atz", "themodel_js_test", ()),
        ("model_json.atz", "model_json", ()),
        ("model_json_dynamic.atz", "model_json_dynamic", ()),
        ("model_json_js.atz", "model_json_js", ()),
        ("model_json_js_test.atz", "model_json_js_test", ()),
        ("model_json_dynamic_test.atz", "model_json_dynamic_test", ()),
        ("inarybay.atz", "inarybay", ()),
        ("inarybay_test.atz", "inarybay_test", ()),
        ("inarybay_dynamic.atz", "inarybay_dynamic", ()),
        ("inarybay_dynamic_test.atz", "inarybay_dynamic_test", ()),
        ("inarybay_formats_test_setup.atz", "inarybay_formats_test", ("setup",)),
        ("inarybay_formats_test.atz", "inarybay_formats_test", ("test",)),
        ("inarybay_network_test_setup.atz", "inarybay_network_test", ("setup",)),
        ("inarybay_network_test.atz", "inarybay_network_test", ("test",)),
        ("inarybay_unit_ok.atz", "inarybay_unit", ("ok",)),
        ("inarybay_unit_type_mismatch.atz", "inarybay_unit", ("type_mismatch",)),
        ("inarybay_unit_constraint_mismatch.atz", "inarybay_unit", ("constraint_mismatch",)),
        ("inarybay_unit_unresolved_output.atz", "inarybay_unit", ("unresolved_output",)),
        ("inarybay_unit_cross_array_boundary.atz", "inarybay_unit", ("cross_array_boundary",)),
        ("inarybay_unit_unconnected_field.atz", "inarybay_unit", ("unconnected_field",)),
        ("inarybay_unit_overlapping_range.atz", "inarybay_unit", ("overlapping_range",)),
        ("inarybay_unit_value_escapes_one_variant.atz", "inarybay_unit", ("value_escapes_one_variant",)),
        ("inarybay_unit_default_tag_unconsumed.atz", "inarybay_unit", ("default_tag_unconsumed",)),
        ("inarybay_unit_param_outside_procedure.atz", "inarybay_unit", ("parameter_outside_procedure",)),
        ("inarybay_unit_procedure_captures_outer_value.atz", "inarybay_unit", ("procedure_captures_outer_value",)),
    ],
    "jiff": [
        *jiff_table.core_entries(),
        ("jiff_dynamic_build.atz", "kit_dynamic", ("build",)),
        ("jiff_tzdb.atz", "tzdb_module", ()),
        ("jiff_dynamic.atz", "kit_dynamic", ("full",)),
        ("jiff_js.atz", "kit_js", ()),
        ("jiff_dynamic_bench_tzdb_1.atz", "bench_tzdb", (1,)),
        ("jiff_dynamic_bench_tzdb_2001.atz", "bench_tzdb", (2001,)),
        ("jiff_dynamic_bench_tzdb_20001.atz", "bench_tzdb", (20001,)),
        *jiff_table.entries(jiff_table.KITS_FREE),
        (jiff_table.NOW_ROOTS["js"], "now_roots", ("js",)),
    ],
    "json": [
        ("json.atz", "json", ()),
        ("json_dynamic.atz", "json_dynamic", ()),
        ("json_js.atz", "json_js", ()),
        ("json_js_test.atz", "json_js_test", ()),
    ],
}

# The llvm libraries portable on architectures, by project: (name, builder module, arguments, architectures).
LIBS = {
    "llvm": [
        ("llvm_ir_22.atz", "llvm_ir", (), (ARCH_X86_64, ARCH_WASM32)),
        ("llvm_ir_22_types.atz", "llvm_ir", ("types",), (ARCH_X86_64, ARCH_WASM32)),
        ("llvm_arch.atz", "llvm_arch", (), (ARCH_X86_64, ARCH_WASM32)),
        ("llvm_x86_64.atz", "llvm_x86_64", (), (ARCH_X86_64,)),
        ("llvm_wasm32.atz", "llvm_wasm32", (), (ARCH_WASM32,)),
        ("coroutine_dynamic_llvm.atz", "coroutine_dynamic", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "libc": [("libc_core.atz", "libc_core", (), (ARCH_X86_64, ARCH_WASM32))],
    "numeric": [
        ("math_llvm.atz", "math_llvm", (), (ARCH_X86_64, ARCH_WASM32)),
        ("text_llvm.atz", "text_llvm", (), (ARCH_X86_64, ARCH_WASM32)),
        ("random_llvm.atz", "random", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "memory": [
        ("box_llvm.atz", "box", ("box",), (ARCH_X86_64, ARCH_WASM32)),
        ("shared_llvm.atz", "box", ("shared",), (ARCH_X86_64, ARCH_WASM32)),
        ("cell_llvm.atz", "box", ("cell",), (ARCH_X86_64, ARCH_WASM32)),
        ("shared_atomic_llvm.atz", "box", ("shared_atomic",), (ARCH_X86_64, ARCH_WASM32)),
        ("static_llvm.atz", "static", (), (ARCH_X86_64, ARCH_WASM32)),
        ("view_test_library_llvm.atz", "view_test_lib", (), (ARCH_X86_64, ARCH_WASM32)),
        ("receiver_test_library_llvm.atz", "receiver_test_library", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "jiff": [
        ("jiff_llvm.atz", "kit_native", (), (ARCH_X86_64, ARCH_WASM32)),
        ("jiff_llvm_setup_1.atz", "kit_native_setup", (0,), (ARCH_X86_64, ARCH_WASM32)),
        ("jiff_llvm_setup_2.atz", "kit_native_setup", (1,), (ARCH_X86_64, ARCH_WASM32)),
        ("jiff_llvm_setup_3.atz", "kit_native_setup", (2,), (ARCH_X86_64, ARCH_WASM32)),
        ("jiff_llvm_setup_4.atz", "kit_native_setup", (3,), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "json": [
        ("json_llvm_core.atz", "json_target", ("core",), (ARCH_X86_64, ARCH_WASM32)),
        ("json_llvm.atz", "json_target", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "collections": [
        ("slice_llvm.atz", "slice", (), (ARCH_X86_64, ARCH_WASM32)),
        ("option_llvm.atz", "option", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vec_llvm.atz", "vec", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vec_llvm_sys.atz", "vec", ("sys",), (ARCH_X86_64, ARCH_WASM32)),
        ("union_llvm.atz", "union", (), (ARCH_X86_64, ARCH_WASM32)),
        ("interface_tagged_llvm.atz", "interface_tagged", (), (ARCH_X86_64, ARCH_WASM32)),
        ("enum_llvm.atz", "enumeration", (), (ARCH_X86_64, ARCH_WASM32)),
        ("handle_llvm.atz", "handle", (), (ARCH_X86_64, ARCH_WASM32)),
        ("map_llvm.atz", "hashmap", (True,), (ARCH_X86_64, ARCH_WASM32)),
        ("set_llvm.atz", "hashmap", (False,), (ARCH_X86_64, ARCH_WASM32)),
        ("idmap_llvm.atz", "idmap", (), (ARCH_X86_64, ARCH_WASM32)),
        ("interface_llvm.atz", "interface", (), (ARCH_X86_64, ARCH_WASM32)),
        ("record_llvm.atz", "record", (), (ARCH_X86_64, ARCH_WASM32)),
        ("closure_llvm.atz", "closure", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
    "editor": [
        ("editor_types.atz", "editor_types", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor_memory.atz", "editor_memory", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor_json.atz", "editor_json", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor_state.atz", "editor_state", (), (ARCH_X86_64, ARCH_WASM32)),
        ("vector_spline.atz", "vector_spline", (), (ARCH_X86_64, ARCH_WASM32)),
        ("editor_fit.atz", "editor_fit", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster_color.atz", "raster_color", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster_tiles.atz", "raster_tiles", (), (ARCH_X86_64, ARCH_WASM32)),
        ("raster_brush.atz", "raster_brush", (), (ARCH_X86_64, ARCH_WASM32)),
        ("image_png.atz", "image_png", (), (ARCH_X86_64, ARCH_WASM32)),
    ],
}

# The allocation routes of the heap balance check's leaking controls (platform/heap_leak_test.py), one app each.
HEAP_LEAK_ROUTES = ["vec", "box", "shared", "record", "option", "json", "executor", "libc", "uv"]

# The heap balance check's own apps (platform/heap_balance_test.py), built for Linux and WASI (C programs ending
# through `exit`; a browser test reads the count at an end point of its own).
HEAP_BALANCE_APPS = [
    ("heap_balance_test.atz", "heap_balance_test", ("balanced",)),
    ("heap_balance_test_exit.atz", "heap_balance_test", ("exit",)),
    ("heap_balance_test_leak.atz", "heap_balance_test", ("leak",)),
    ("heap_balance_test_exit_leak.atz", "heap_balance_test", ("exit_leak",)),
]

# The test apps of both hosted triples (Linux and WASI; a file per triple), by project: the llvm target's own
# features, the numeric libraries', the memory run tests and lints, the container coverage, json's, the model's and
# jiff's llvm kit's.
LLVM_TESTS = [
    ("struct_test.atz", "struct_test", ()),
    ("struct_declaration_test.atz", "struct_declaration_test", ()),
    ("struct_tail_dynamic_library.atz", "struct_tail_dynamic_test", ("library",)),
    ("struct_tail_dynamic_test.atz", "struct_tail_dynamic_test", ("app",)),
    ("llvm_record_test.atz", "llvm_record_test", ()),
    ("llvm_coroutine_test.atz", "llvm_coroutine_test", ()),
    ("llvm_coroutine_test_ir.atz", "llvm_coroutine_test", (IR,)),
    ("llvm_coroutine_dependency_library.atz", "llvm_coroutine_dependency_test", ("library",)),
    ("llvm_coroutine_dependency_test.atz", "llvm_coroutine_dependency_test", (APP,)),
    ("llvm_exception_test.atz", "llvm_exception_test", ()),
    ("llvm_exception_test_ir.atz", "llvm_exception_test", (IR,)),
    ("llvm_data_test.atz", "llvm_data_test", ()),
    ("llvm_strict_ref_test.atz", "llvm_strict_ref_test", ()),
    ("llvm_strict_ref_test_ir.atz", "llvm_strict_ref_test", (IR,)),
    ("llvm_i128_test.atz", "llvm_i128_test", ()),
]
NUMERIC_TESTS = [
    ("math_test.atz", "math_test_llvm", ()),
    ("text_test.atz", "text_test_llvm", ()),
    ("float_test.atz", "float_test_llvm", ()),
    ("random_test.atz", "random_test", ()),
]
COLLECTIONS_COVERAGE = [
    ("coverage_" + library + ".atz", "coverage_test", (library,))
    for library in ["vec", "slice", "option", "idmap", "map", "set", "record", "box", "shared", "cell"]
]
JSON_TESTS = [
    ("json_echo.atz", "json_echo", ()),
    ("json_echo_ir.atz", "json_echo", (IR,)),
    ("json_two.atz", "json_two", ()),
    ("json_two_ir.atz", "json_two", (IR,)),
    ("coverage_json.atz", "coverage_test", ()),
]
MODEL_TESTS = [
    ("themodel_llvm.atz", "themodel_llvm", ()),
    ("themodel_llvm_test.atz", "themodel_llvm_test", ()),
    ("inarybay_llvm.atz", "inarybay_llvm", ()),
    ("inarybay_llvm_test_setup.atz", "inarybay_llvm_test", ("setup",)),
    ("inarybay_llvm_test.atz", "inarybay_llvm_test", ("test",)),
    ("record_target_test.atz", "record_target_test", ()),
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
    "ormning": [
        *sqlite_db_spec.registry_entries(),
        *pg_db_spec.registry_entries(),
        ("good_ormning_pg_uv.atz", "pg_uv", ()),
        ("good_ormning_pg_uv_test.atz", "pg_uv_test", ()),
    ],
    "matrix": matrix_table.entries(matrix_kits.KITS_LLVM),
    "numeric": NUMERIC_TESTS,
    "llvm": [
        *LLVM_TESTS,
        ("struct_declaration_error.atz", "struct_declaration_test", ("error",)),
        ("llvm_exception_test_error_thrown_use.atz", "llvm_exception_test", ("error_thrown_use",)),
        ("llvm_coroutine_test_error_rebind.atz", "llvm_coroutine_test", ("error_rebind",)),
        ("llvm_coroutine_test_error_pass.atz", "llvm_coroutine_test", ("error_pass",)),
        ("llvm_coroutine_test_error_temporary.atz", "llvm_coroutine_test", ("error_temporary",)),
        ("f80_test.atz", "f80_test", ()),
        ("f80_test_ir.atz", "f80_test", (IR,)),
        ("f80_test_error_plain.atz", "f80_test", ("error_plain",)),
        ("f80_test_error_core.atz", "f80_test", ("error_core",)),
        ("llvm_atomic_test.atz", "llvm_atomic_test", ()),
        ("llvm_atomic_test_ir.atz", "llvm_atomic_test", (IR,)),
    ],
    "net": [
        ("socket_raw.atz", "socket_raw", ()),
        ("socket.atz", "socket", ()),
        ("socket_test.atz", "socket_test", ()),
    ],
    "postgres": [
        ("postgres_protocol.atz", "protocol", ()),
        ("postgres.atz", "client", ()),
        ("postgres_test.atz", "client_test", ()),
        ("postgres_uv.atz", "client_uv", ()),
        ("postgres_uv_test.atz", "client_uv_test", ()),
    ],
    "http": [
        ("http_protocol.atz", "protocol", ()),
        ("http.atz", "http", ()),
        ("http_instrumented.atz", "http", (True,)),
        ("http_test.atz", "test_app", ()),
        ("http_test_instrumented.atz", "test_app", (APP, True)),
        ("coverage_http.atz", "coverage_test", ()),
    ],
    "libc": [("libc_hosted.atz", "libc", ()), ("libc_linux.atz", "libc_linux", ())],
    "platform": [
        *HEAP_BALANCE_APPS,
        *[("heap_leak_test_" + route + ".atz", "heap_leak_test", (route,)) for route in HEAP_LEAK_ROUTES],
    ],
    "sqlite": [
        ("sqlite_raw_3_51.atz", "sqlite_raw", ()),
        ("sqlite_3_51.atz", "sqlite", ()),
        ("sqlite_rarray_3_51.atz", "sqlite_rarray", ()),
        ("sqlite_test.atz", "sqlite_test", ()),
        ("sqlite_rarray_test.atz", "sqlite_rarray_test", ()),
        ("sqlite_trap_before.atz", "sqlite_test", ("before",)),
        ("sqlite_trap_done.atz", "sqlite_test", ("done",)),
        ("sqlite_trap_index.atz", "sqlite_test", ("index",)),
        ("sqlite_trap_name.atz", "sqlite_test", ("name",)),
    ],
    "uv": [
        ("libuv_1_52.atz", "libuv", ()),
        ("mutex_uv.atz", "mutex", ()),
        ("executor_uv_core.atz", "executor_core", ()),
        ("executor_uv.atz", "executor", ()),
        ("executor_uv_test.atz", "executor_test", ()),
        ("executor_uv_test_error_return.atz", "executor_test", ("error_return",)),
        ("executor_uv_test_error_throw.atz", "executor_test", ("error_throw",)),
        ("executor_uv_test_error_pending.atz", "executor_test", ("error_pending",)),
        ("executor_uv_test_error_borrow.atz", "executor_test", ("error_borrow",)),
        ("executor_uv_test_error_leveled.atz", "executor_test", ("error_leveled",)),
        ("executor_uv_test_error_loaned.atz", "executor_test", ("error_loaned",)),
        ("executor_uv_cancel_test.atz", "executor_cancel_test", ()),
        ("executor_uv_cancel_test_error_pending_stream.atz", "executor_cancel_test", ("error_pending_stream",)),
        ("executor_uv_destroy_test.atz", "executor_destroy_test", ()),
        ("coroutine_dynamic_uv_test.atz", "coroutine_dynamic_test", ()),
        ("coroutine_dynamic_uv_test_error_borrow.atz", "coroutine_dynamic_test", ("error_borrow",)),
        ("executor_uv_threads_test.atz", "executor_threads_test", ()),
        ("executor_uv_threads_test_error_raw.atz", "executor_threads_test", ("error_raw",)),
        ("executor_uv_threads_test_error_shared.atz", "executor_threads_test", ("error_shared",)),
        ("executor_uv_threads_test_error_borrow.atz", "executor_threads_test", ("error_borrow",)),
        ("executor_uv_threads_test_error_slice.atz", "executor_threads_test", ("error_slice",)),
        ("executor_uv_threads_test_error_channel_raw.atz", "executor_threads_test", ("error_channel_raw",)),
        ("executor_uv_threads_test_error_arc_raw.atz", "executor_threads_test", ("error_arc_raw",)),
        ("executor_uv_threads_test_error_arc_sender.atz", "executor_threads_test", ("error_arc_sender",)),
        ("executor_uv_threads_test_error_join_throws.atz", "executor_threads_test", ("error_join_throws",)),
        ("executor_uv_threads_test_error_join_void.atz", "executor_threads_test", ("error_join_void",)),
        ("executor_uv_threads_test_error_join_raw.atz", "executor_threads_test", ("error_join_raw",)),
        ("executor_uv_threads_test_error_task_stream.atz", "executor_threads_test", ("error_task_stream",)),
        ("executor_uv_threads_test_error_guard.atz", "executor_threads_test", ("error_guard",)),
        ("executor_uv_threads_test_error_guard_temporary.atz", "executor_threads_test", ("error_guard_temporary",)),
        ("executor_uv_threads_test_error_static.atz", "executor_threads_test", ("error_static",)),
        ("http_static_uv.atz", "http_static", (), PRODUCTION),
        ("http_echo_threads_uv.atz", "http_echo_threads", ()),
    ],
    "pipewire": [
        ("pipewire_1_6.atz", "pipewire", ()),
    ],
    "synth": [
        ("synth_midi_sine.atz", "synth", (APP,), PRODUCTION),
        ("synth_midi_sine_ir.atz", "synth", (IR,)),
    ],
    "core": [
        ("values_test.atz", "values_test", ()),
        ("values_test_ir.atz", "values_test", (IR,)),
        ("reference_test.atz", "reference_test", (APP,)),
        ("recursion_test.atz", "recursion_test", ()),
    ],
    "memory": [
        ("lifetimes_test.atz", "lifetimes_test", (APP,)),
        ("lifetimes_test_error.atz", "lifetimes_test", ("error",)),
        ("lifetimes_test_error_reassign.atz", "lifetimes_test", ("error_reassign",)),
        ("lifetimes_test_error_return.atz", "lifetimes_test", ("error_return",)),
        ("destructor_test.atz", "destructor_test", (APP,)),
        ("destructor_test_error.atz", "destructor_test", ("error",)),
        ("destructor_test_error_loan.atz", "destructor_test", ("error_loan",)),
        ("destructor_test_error_borrow.atz", "destructor_test", ("error_borrow",)),
        ("destructor_test_error_move.atz", "destructor_test", ("error_move",)),
        ("destructor_test_error_merge.atz", "destructor_test", ("error_merge",)),
        ("destructor_test_error_plain.atz", "destructor_test", ("error_plain",)),
        ("readonly_test.atz", "readonly_test", (APP,)),
        ("readonly_test_error_readonly.atz", "readonly_test", ("error_readonly",)),
        ("readonly_test_error_sealed.atz", "readonly_test", ("error_sealed",)),
        ("leveled_test.atz", "leveled_test", (APP,)),
        ("leveled_test_error_drop.atz", "leveled_test", ("error_drop",)),
        ("leveled_test_error_level.atz", "leveled_test", ("error_level",)),
        ("leveled_test_error_return.atz", "leveled_test", ("error_return",)),
        ("leveled_test_error_carry.atz", "leveled_test", ("error_carry",)),
        ("leveled_test_error_frame.atz", "leveled_test", ("error_frame",)),
        ("leveled_test_land.atz", "leveled_test", ("land",)),
        ("leveled_test_error_land.atz", "leveled_test", ("error_land",)),
        ("leveled_test_readonly.atz", "leveled_test", ("readonly",)),
        ("leveled_test_error_readonly_drop.atz", "leveled_test", ("error_readonly_drop",)),
        ("leveled_test_error_part_drop.atz", "leveled_test", ("error_part_drop",)),
        ("leveled_loop_test.atz", "leveled_loop_llvm", ("inline",)),
        ("leveled_struct_test_error_struct_floor.atz", "leveled_loop_llvm", ("error_struct_floor",)),
        ("leveled_arr_test_error_array_floor.atz", "leveled_loop_llvm", ("error_array_floor",)),
        ("leveled_test_error_set.atz", "leveled_loop_llvm", ("error_set",)),
        ("loans_test.atz", "loans_test", ()),
        ("receiver_test.atz", "receiver_test", (APP,)),
        ("receiver_test_error.atz", "receiver_test", ("error",)),
        ("receiver_test_error_borrow.atz", "receiver_test", ("error_borrow",)),
        ("loans_test_error_move.atz", "loans_test", ("error_move",)),
        ("loans_test_error_set.atz", "loans_test", ("error_set",)),
        ("loans_test_error_mut.atz", "loans_test", ("error_mut",)),
        ("loans_test_error_read.atz", "loans_test", ("error_read",)),
        ("loans_test_error_pass.atz", "loans_test", ("error_pass",)),
        ("loans_test_error_typed.atz", "loans_test", ("error_typed",)),
        ("loans_test_error_moved.atz", "loans_test", ("error_moved",)),
        ("loans_test_error_branch.atz", "loans_test", ("error_branch",)),
        ("loans_test_error_escape.atz", "loans_test", ("error_escape",)),
        ("loans_test_error_escape_borrow.atz", "loans_test", ("error_escape_borrow",)),
        ("loans_test_error_wrap_set.atz", "loans_test", ("error_wrap_set",)),
        ("loans_test_error_wrap_take.atz", "loans_test", ("error_wrap_take",)),
        ("loans_test_error_wrap_bound.atz", "loans_test", ("error_wrap_bound",)),
        ("loans_test_error_overlap.atz", "loans_test", ("error_overlap",)),
        ("loans_test_error_twice.atz", "loans_test", ("error_twice",)),
        ("public_test.atz", "public_test", (APP,)),
        ("public_test_error_adopt.atz", "public_test", ("error_adopt",)),
        ("public_test_error_type.atz", "public_test", ("error_type",)),
        ("public_test_error_raw.atz", "public_test", ("error_raw",)),
        ("public_test_error_forget.atz", "public_test", ("error_forget",)),
        ("thread_aspects_test.atz", "thread_aspects_test", ()),
        ("tracker_body_test.atz", "tracker_body_llvm", ("loop",)),
        ("tracker_body_test_error_borrow.atz", "tracker_body_llvm", ("error_borrow",)),
        ("owned_returns_test.atz", "owned_returns", ()),
        ("borrow_ref_test.atz", "borrow_ref_test", ()),
        ("reborrow_test.atz", "reborrow_test", ()),
        ("reborrow_test_error_new.atz", "reborrow_test", ("error_new",)),
        ("reborrow_test_error_init.atz", "reborrow_test", ("error_init",)),
        ("reborrow_test_error_owned_new.atz", "reborrow_test", ("error_owned_new",)),
        ("reborrow_test_error_twice_held.atz", "reborrow_test", ("error_twice_held",)),
        ("reborrow_test_error_twice_held_plain.atz", "reborrow_test", ("error_twice_held_plain",)),
        ("reborrow_test_error_ref_mut.atz", "reborrow_test", ("error_ref_mut",)),
        ("reborrow_test_error_field_twice.atz", "reborrow_test", ("error_field_twice",)),
        ("reborrow_test_error_cast_move.atz", "reborrow_test", ("error_cast_move",)),
        ("reborrow_test_error_cast_mut_use.atz", "reborrow_test", ("error_cast_mut_use",)),
        ("reborrow_test_error_cast_mut_ref.atz", "reborrow_test", ("error_cast_mut_ref",)),
        ("reborrow_test_error_borrow_cast_mut_use.atz", "reborrow_test", ("error_borrow_cast_mut_use",)),
        ("reborrow_test_error_borrow_cast_mut_ref.atz", "reborrow_test", ("error_borrow_cast_mut_ref",)),
        ("reborrow_test_error_land_mut_use.atz", "reborrow_test", ("error_land_mut_use",)),
        ("local_test.atz", "local_test", ()),
        ("local_test_error_twice.atz", "local_test", ("error_twice",)),
        ("local_test_error_outlive.atz", "local_test", ("error_outlive",)),
        ("local_test_error_plain_mut.atz", "local_test", ("error_plain_mut",)),
        ("local_test_error_plain_ref.atz", "local_test", ("error_plain_ref",)),
        ("local_test_error_plain_record.atz", "local_test", ("error_plain_record",)),
        ("local_test_error_plain_field.atz", "local_test", ("error_plain_field",)),
        ("local_test_error_plain_parameter.atz", "local_test", ("error_plain_parameter",)),
        ("escape_test.atz", "escape_test", ()),
        ("escape_test_error_return_local_ref.atz", "escape_test", ("error_return_local_ref",)),
        ("escape_test_error_return_local_mut.atz", "escape_test", ("error_return_local_mut",)),
        ("escape_test_error_return_owned_ref.atz", "escape_test", ("error_return_owned_ref",)),
        ("escape_test_error_return_owned_mut.atz", "escape_test", ("error_return_owned_mut",)),
        ("escape_test_error_return_field.atz", "escape_test", ("error_return_field",)),
        ("escape_test_error_return_through_owned.atz", "escape_test", ("error_return_through_owned",)),
        ("escape_test_error_return_through_parameter.atz", "escape_test", ("error_return_through_parameter",)),
        ("escape_test_error_block_local.atz", "escape_test", ("error_block_local",)),
        ("escape_test_error_block_owned.atz", "escape_test", ("error_block_owned",)),
        ("escape_test_error_block_field.atz", "escape_test", ("error_block_field",)),
        ("escape_test_error_block_through_owned.atz", "escape_test", ("error_block_through_owned",)),
        ("landing_test.atz", "landing_test", ()),
        ("landing_test_error_if_move_first.atz", "landing_test", ("error_if_move_first",)),
        ("landing_test_error_if_move_second.atz", "landing_test", ("error_if_move_second",)),
        ("landing_test_error_land_move_second.atz", "landing_test", ("error_land_move_second",)),
        ("landing_test_error_twice_set.atz", "landing_test", ("error_twice_set",)),
        ("landing_test_error_same_set.atz", "landing_test", ("error_same_set",)),
        ("landing_test_error_declaration_move_second.atz", "landing_test", ("error_declaration_move_second",)),
        ("landing_test_error_declaration_mut_move_second.atz", "landing_test", ("error_declaration_mut_move_second",)),
        ("landing_test_error_finally_inner.atz", "landing_test", ("error_finally_inner",)),
        ("landing_test_error_catch_inner.atz", "landing_test", ("error_catch_inner",)),
        ("box_test.atz", "box_test", ()),
        ("box_test_error_borrow_elem.atz", "box_test", ("borrow_element",)),
        ("box_test_error_shared_set.atz", "box_test", ("shared_set",)),
        ("box_test_error_ref_set.atz", "box_test", ("ref_set",)),
        ("box_test_error_reader_set.atz", "box_test", ("reader_set",)),
        ("box_test_error_guard_move.atz", "box_test", ("guard_move",)),
        ("box_trap_read_write.atz", "box_test", ("read_write",)),
        ("box_trap_write_read.atz", "box_test", ("write_read",)),
        ("box_trap_write_write.atz", "box_test", ("write_write",)),
        ("raw_place_test.atz", "raw_place_test", ()),
        ("raw_place_test_error_own.atz", "raw_place_test", ("own",)),
        ("raw_place_test_error_option.atz", "raw_place_test", ("option",)),
        ("raw_place_test_error_record.atz", "raw_place_test", ("record",)),
        ("raw_place_test_error_field.atz", "raw_place_test", ("field",)),
        ("raw_place_test_error_read_own.atz", "raw_place_test", ("read_own",)),
        ("raw_place_test_error_read_option.atz", "raw_place_test", ("read_option",)),
        ("raw_place_test_error_read_record.atz", "raw_place_test", ("read_record",)),
        ("raw_place_test_error_read_field.atz", "raw_place_test", ("read_field",)),
        ("raw_place_test_error_discard_own.atz", "raw_place_test", ("discard_own",)),
    ],
    "model": MODEL_TESTS,
    "jiff": [
        *JIFF_LLVM_TESTS,
        ("jiff_now_linux.atz", "now_linux", ()),
    ],
    "json": [
        *JSON_TESTS,
        ("json_echo_dynamic.atz", "json_echo_dynamic", ()),
        ("json_two_error_parser_escape.atz", "json_two", ("error_parser_escape",)),
        ("json_two_error_text_mut.atz", "json_two", ("error_text_mut",)),
        ("json_two_error_writer_moved.atz", "json_two", ("error_writer_moved",)),
        ("json_two_error_writer_into.atz", "json_two", ("error_writer_into",)),
    ],
    "collections": [
        *COLLECTIONS_COVERAGE,
        ("owned_record_test.atz", "owned_record_test", ()),
        ("owned_record_test_error_use_after_move.atz", "owned_record_test", ("error_use_after_move",)),
        ("owned_record_test_error_field_move_twice.atz", "owned_record_test", ("error_field_move_twice",)),
        ("owned_record_test_error_option_move_twice.atz", "owned_record_test", ("error_option_move_twice",)),
        ("owned_record_test_error_option_move_one_branch.atz", "owned_record_test", ("error_option_move_one_branch",)),
        ("owned_record_test_error_option_move_whole_use.atz", "owned_record_test", ("error_option_move_whole_use",)),
        ("owned_record_test_error_whole_borrow_move.atz", "owned_record_test", ("error_whole_borrow_move",)),
        (
            "owned_record_test_error_borrowed_parameter_move.atz",
            "owned_record_test",
            ("error_borrowed_parameter_move",),
        ),
        ("owned_record_test_error_field_move_whole_use.atz", "owned_record_test", ("error_field_move_whole_use",)),
        ("owned_record_test_error_field_move_one_branch.atz", "owned_record_test", ("error_field_move_one_branch",)),
        ("owned_record_test_error_union_move_use.atz", "owned_record_test", ("error_union_move_use",)),
        ("owned_record_test_error_vec_element_bind.atz", "owned_record_test", ("error_vec_element_bind",)),
        ("owned_record_test_error_lifetime_two_mutable.atz", "owned_record_test", ("error_lifetime_two_mutable",)),
        ("owned_record_test_error_lifetime_owner_set.atz", "owned_record_test", ("error_lifetime_owner_set",)),
        (
            "owned_record_test_error_lifetime_local_returned.atz",
            "owned_record_test",
            ("error_lifetime_local_returned",),
        ),
        ("owned_record_test_error_lifetime_nested_use.atz", "owned_record_test", ("error_lifetime_nested_use",)),
        (
            "owned_record_test_error_lifetime_two_inputs_set.atz",
            "owned_record_test",
            ("error_lifetime_two_inputs_set",),
        ),
        (
            "owned_record_test_error_lifetime_shared_as_mutable.atz",
            "owned_record_test",
            ("error_lifetime_shared_as_mutable",),
        ),
        ("owned_record_test_error_lifetime_chain_use.atz", "owned_record_test", ("error_lifetime_chain_use",)),
        (
            "owned_record_test_error_temporary_to_borrow_parameter.atz",
            "owned_record_test",
            ("error_temporary_to_borrow_parameter",),
        ),
        (
            "owned_record_test_error_union_whole_borrow_move.atz",
            "owned_record_test",
            ("error_union_whole_borrow_move",),
        ),
        (
            "owned_record_test_error_union_borrow_field_move.atz",
            "owned_record_test",
            ("error_union_borrow_field_move",),
        ),
        ("owned_record_test_error_payload_borrow_move.atz", "owned_record_test", ("error_payload_borrow_move",)),
        (
            "owned_record_test_error_payload_borrow_field_move.atz",
            "owned_record_test",
            ("error_payload_borrow_field_move",),
        ),
        ("owned_record_test_error_payload_borrow_push.atz", "owned_record_test", ("error_payload_borrow_push",)),
        ("owned_record_test_error_payload_borrow_remove.atz", "owned_record_test", ("error_payload_borrow_remove",)),
        (
            "owned_record_test_error_payload_borrow_vec_move.atz",
            "owned_record_test",
            ("error_payload_borrow_vec_move",),
        ),
        ("owned_record_test_error_payload_shared_set.atz", "owned_record_test", ("error_payload_shared_set",)),
        ("vec_test.atz", "vec_test", (APP,)),
        ("vec_test_error_cast.atz", "vec_test", ("error_cast",)),
        ("vec_test_error_set.atz", "vec_test", ("error_set",)),
        ("vec_trap.atz", "vec_trap_test", ()),
        ("vec_usize_test.atz", "vec_usize_test", (APP,)),
        ("vec_usize_trap_at.atz", "vec_usize_test", ("at_max",)),
        ("vec_usize_trap_sub.atz", "vec_usize_test", ("sub_max",)),
        ("vec_usize_trap_zeroed.atz", "vec_usize_test", ("zeroed_max",)),
        ("vec_usize_error_i32.atz", "vec_usize_test", ("error_i32",)),
        ("tuple_test.atz", "tuple_test", ()),
        ("option_test.atz", "option_test", ()),
        ("interface_tagged_test.atz", "interface_tagged_test", ()),
        ("union_test.atz", "union_test", ()),
        ("union_test_error_drop_borrowed.atz", "union_test", ("error_drop_borrowed",)),
        ("union_test_error_drop_use.atz", "union_test", ("error_drop_use",)),
        ("union_test_error_if_moved.atz", "union_test", ("error_if_moved",)),
        ("union_test_error_take_moved.atz", "union_test", ("error_take_moved",)),
        ("union_test_error_borrow_moved.atz", "union_test", ("error_borrow_moved",)),
        ("union_test_error_yield_drop.atz", "union_test", ("error_yield_drop",)),
        ("union_test_error_yield_move.atz", "union_test", ("error_yield_move",)),
        ("union_test_error_cast_move.atz", "union_test", ("error_cast_move",)),
        ("enum_test.atz", "enum_test", ()),
        ("enum_test_error.atz", "enum_test", ("error",)),
        ("enum_test_error_set.atz", "enum_test", ("error_set",)),
        ("handle_test.atz", "handle_test", ()),
        ("handle_test_error.atz", "handle_test", ("error",)),
        ("bool_test.atz", "bool_test", ()),
        ("idmap_test.atz", "idmap_test", ()),
        ("hashmap_test.atz", "hashmap_test", ()),
        ("owned_test.atz", "owned_test", ()),
        ("owned_tree_test.atz", "owned_tree_test", ()),
        ("owned_test_ir.atz", "owned_test", (IR,)),
        ("owned_test_error_alias.atz", "owned_test", ("error_alias",)),
        ("owned_test_error_temporary.atz", "owned_test", ("error_temporary",)),
        ("owned_test_error_receiver.atz", "owned_test", ("error_receiver",)),
        ("interface_test.atz", "interface_test", ()),
        ("record_test.atz", "record_test", ()),
        ("record_test_error_take_use.atz", "record_test", ("take_use",)),
        ("closure_test.atz", "closure_test", ()),
        ("closure_test_error_callback_binding.atz", "closure_test", ("error_callback_binding",)),
        ("closure_test_error_callback_ref.atz", "closure_test", ("error_callback_ref",)),
    ],
}

WASI = {
    "libc": [("libc_hosted.atz", "libc", ())],
    "matrix": matrix_table.entries(matrix_kits.KITS_LLVM),
    "platform": HEAP_BALANCE_APPS,
    "wasi": [("wasi_0_1.atz", "wasi", ())],
    "wasm32": [
        ("hello_wasm32.atz", "hello", ()),
    ],
    "llvm": [
        *LLVM_TESTS,
        ("llvm_wasm32_test.atz", "llvm_wasm32_test", ()),
    ],
    "core": [
        ("values_test.atz", "values_test", ()),
        ("values_test_ir.atz", "values_test", (IR,)),
        ("reference_test.atz", "reference_test", (APP,)),
        ("recursion_test.atz", "recursion_test", ()),
    ],
    "memory": [
        ("box_test.atz", "box_test", ()),
        ("box_trap_read_write.atz", "box_test", ("read_write",)),
        ("box_trap_write_read.atz", "box_test", ("write_read",)),
        ("box_trap_write_write.atz", "box_test", ("write_write",)),
        ("borrow_ref_test.atz", "borrow_ref_test", ()),
        ("loans_test.atz", "loans_test", ()),
        ("leveled_test.atz", "leveled_test", (APP,)),
        ("leveled_test_land.atz", "leveled_test", ("land",)),
        ("leveled_loop_test.atz", "leveled_loop_llvm", ("inline",)),
        ("destructor_test.atz", "destructor_test", (APP,)),
        ("destructor_test_error.atz", "destructor_test", ("error",)),
        ("destructor_test_error_loan.atz", "destructor_test", ("error_loan",)),
        ("destructor_test_error_borrow.atz", "destructor_test", ("error_borrow",)),
        ("destructor_test_error_move.atz", "destructor_test", ("error_move",)),
        ("destructor_test_error_merge.atz", "destructor_test", ("error_merge",)),
        ("destructor_test_error_plain.atz", "destructor_test", ("error_plain",)),
        ("owned_returns_test.atz", "owned_returns", ()),
        ("lifetimes_test.atz", "lifetimes_test", (APP,)),
        ("readonly_test.atz", "readonly_test", (APP,)),
        ("receiver_test.atz", "receiver_test", (APP,)),
        ("reborrow_test.atz", "reborrow_test", ()),
        ("local_test.atz", "local_test", ()),
        ("escape_test.atz", "escape_test", ()),
        ("landing_test.atz", "landing_test", ()),
        ("raw_place_test.atz", "raw_place_test", ()),
        ("public_test.atz", "public_test", (APP,)),
        ("tracker_body_test.atz", "tracker_body_llvm", ("loop",)),
    ],
    "collections": [
        *COLLECTIONS_COVERAGE,
        ("owned_tree_test.atz", "owned_tree_test", ()),
        ("owned_test_ir.atz", "owned_test", (IR,)),
        ("tuple_test.atz", "tuple_test", ()),
        ("bool_test.atz", "bool_test", ()),
        ("vec_test.atz", "vec_test", (APP,)),
        ("vec_usize_test.atz", "vec_usize_test", (APP,)),
        ("vec_usize_trap_at.atz", "vec_usize_test", ("at_max",)),
        ("vec_usize_trap_sub.atz", "vec_usize_test", ("sub_max",)),
        ("vec_usize_trap_zeroed.atz", "vec_usize_test", ("zeroed_max",)),
        ("vec_usize_error_i32.atz", "vec_usize_test", ("error_i32",)),
        ("vec_trap.atz", "vec_trap_test", ()),
        ("option_test.atz", "option_test", ()),
        ("enum_test.atz", "enum_test", ()),
        ("enum_test_error.atz", "enum_test", ("error",)),
        ("enum_test_error_set.atz", "enum_test", ("error_set",)),
        ("handle_test.atz", "handle_test", ()),
        ("handle_test_error.atz", "handle_test", ("error",)),
        ("interface_test.atz", "interface_test", ()),
        ("closure_test.atz", "closure_test", ()),
        ("hashmap_test.atz", "hashmap_test", ()),
        ("interface_tagged_test.atz", "interface_tagged_test", ()),
        ("owned_record_test.atz", "owned_record_test", ()),
        ("owned_test.atz", "owned_test", ()),
        ("record_test.atz", "record_test", ()),
        ("union_test.atz", "union_test", ()),
        ("idmap_test.atz", "idmap_test", ()),
    ],
    "numeric": NUMERIC_TESTS,
    "json": JSON_TESTS,
    "model": MODEL_TESTS,
    "editor": [
        ("editor_math_test.atz", "editor_math_test", ()),
        ("editor_json_test.atz", "editor_json_test", ()),
        ("editor_state_test.atz", "editor_state_test", ()),
        ("vector_spline_test.atz", "vector_spline_test", ()),
        ("editor_fit_test.atz", "editor_fit_test", ()),
        ("raster_test.atz", "raster_test", ()),
    ],
    "jiff": [
        *JIFF_LLVM_TESTS,
        ("jiff_now_wasi.atz", "now_wasi", ()),
    ],
}

BROWSER = {
    "editor": [
        ("editor_ui.atz", "editor_ui", ()),
        ("editor_canvas.atz", "editor_canvas", ()),
        ("editor_layers.atz", "editor_layers", ()),
        ("editor_record.atz", "editor_record", ()),
        ("editor_smooth.atz", "editor_smooth", ()),
        ("editor_spline.atz", "editor_spline", ()),
        ("editor_raster.atz", "editor_raster", ()),
        ("editor_ui_test.atz", "editor_ui_test", ()),
        ("editor_canvas_test.atz", "editor_canvas_test", ()),
        ("editor_layers_test.atz", "editor_layers_test", ()),
        ("calligraphy.atz", "calligraphy", ()),
    ],
    "merman": [
        ("merman_editor.atz", "merman_editor", ()),
        ("editor_hello_test.atz", "editor_hello_test", ()),
        ("stylus_recorder.atz", "stylus_recorder", ()),
    ],
    "web": [
        ("crt_browser.atz", "crt_browser", ()),
        ("crt_browser_heap_check.atz", "crt_browser_heap_check", ()),
        ("webidl_llvm_types.atz", "webidl_hooks", ("types",)),
        ("webidl_llvm.atz", "webidl_hooks", ()),
        ("webgl_uniforms.atz", "webgl_uniforms", ()),
        ("hello_web.atz", "hello_web", ()),
        ("webidl_events_test_closure.atz", "webidl_events_test", ()),
        ("webidl_events_test_error_pair.atz", "webidl_events_test", ("error_pair",)),
        ("webidl_events_test_error_i32.atz", "webidl_events_test", ("error_i32",)),
        ("webidl_events_test_error_adopt.atz", "webidl_events_test", ("error_adopt",)),
        ("webidl_events_test_error_downcast.atz", "webidl_events_test", ("error_downcast",)),
        ("webidl_events_test_error_outlive.atz", "webidl_events_test", ("error_outlive",)),
        ("webidl_events_test_error_outlive_bound.atz", "webidl_events_test", ("error_outlive_bound",)),
        ("webidl_events_test_error_return.atz", "webidl_events_test", ("error_return",)),
        ("webidl_events_test_error_listener_type.atz", "webidl_events_test", ("error_listener_type",)),
        ("web_wiggle.atz", "web_wiggle", ()),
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
    return name.removesuffix(".atz") + "_" + build.replace("-", "_") + ".atz"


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
