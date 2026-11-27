"""platform_browser.atz: the browser's platform layer, over the llvm target built for wasm32 and its wasm32 extension
(llvm_wasm32.atz). `main_function({module, parameters, type, body})` is the app's entry point, `_start`, exported to the
host (the loader calls it once the module is instantiated). `build` packages an llvm module rendered for the browser
(the render, `{ir, libraries, meta, frames}`) as a browser app dir: index.html, main.js, main.wasm, and their debug maps
(main.js.map over main.js.frames.json, main.wasm.map over frames.json, the module's frames). `module_build` packages it
as an ES module instead (no index.html): main.js exports `start({root, host, wasm})`, which gives the imports of the
wasm module's `host_module` from `host.imports`, instantiates the wasm at the URL `wasm`, calls `host.attach(instance)`
and then `_start(root)` with an owned handle of the element `root`.

The build builds the browser's C runtime (crt_browser.atz: the C library's core, libc_core.atz, with no import; its
`crt/build.sh`) and compiles the llvm module's IR, both under the triple and its data layout, with the host's `clang`
for `wasm32-unknown-unknown` (`CC`: the C runtime's files are freestanding, `-nostdinc`, so the wrapper's host
headers are never searched), and links them with `wasm-ld` itself (the host clang's wrapper would hand the link the
host's dynamic linker). The link takes nothing from outside the build: the C runtime includes compiler-rt's
builtins (musl's `strtod` scans in `long double`, which wasm32's is f128, whose arithmetic is theirs; `i128`
arithmetic too), compiled from pinned sources (compiler_rt.py) rather than linked from the toolchain's archive, so
the shipped module depends on no library path of the environment. The layer is composed (`layer`: the C runtime
linked and the compile of the app's IR are its arguments): the heap check's layer (platform_browser_heap_check.atz,
platform_browser_heap_check.py) links crt_browser_heap_check.atz instead and compiles the IR through `opt` and `llc`.
The module has no entry (the loader calls `__wasm_call_ctors`, the static constructors wasm-ld gathers, then
`_start`); its imports are the host's alone (the `webidl` ones), the function table exported
(`__indirect_function_table`: the host calls callbacks through it). A library the render declares (`libraries`) reaches
the link as `-l` with no search path: the browser has no host library, so a module declaring one fails to link.

The whole module is one ABI, LLVM's wasm multivalue ABI (`MULTIVALUE_ABI`, `experimental-mv`, the only ABI under which
LLVM lowers an aggregate return to multivalue): the app's IR, the C runtime's llvm code (crt.ll through `llc
-target-abi`) and its C (musl and dlmalloc through clang's cc1 option `-target-abi`, `-Xclang`) are all compiled
under it, so an aggregate crosses any boundary inside the module the same way, and an export to the host (a webidl
hook's option pair) returns several wasm results, an iterable in JS, instead of writing it to linear memory through
a pointer. The ABI reaches 128-bit scalars too: an `i128` or `f128` result (the compiler-rt builtins LLVM and musl
call) is a pair of `i64` results under it, written through a pointer under the default ABI, which is why the
toolchain's compiler-rt archive (compiled under the default one) is not linked and the builtins are compiled here
with the rest. The module keeps its DWARF line
table, whose lines are frame indices plus one; source_map_wasm.atz then turns that table into the map (a segment per row
at the row's offset in the module: the code section's payload offset plus the row's address; a row of another file,
of line 0 or ending a sequence ends a range), strips the DWARF and names the map in the module's `sourceMappingURL`
section, in the build step itself.
"""

from .. import target_builder
from ..platform import driver
from ..core import source_map_wasm
from ..llvm.llvm_ir import render_type
from . import crt_browser, webidl_hooks
from .webidl_js import host_members, js_constant_call
from ..target_builder import argument, errors_type, module_must, parameter_field, string_type, eval_type

HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"></head>
<body><script src="main.js"></script></body>
</html>
"""


# What the browser module exports beside the memory: the function table's name (wasm-ld's).
TABLE = "__indirect_function_table"

# The triple's data layout (clang's for wasm32-unknown-unknown).
DATA_LAYOUT = "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20"

# The compiler driver (see the module's doc).
CC = "clang"

# The entry point the loader calls.
ENTRY = "_start"

# The ABI the module is compiled under (the module's doc): LLVM's wasm multivalue ABI.
MULTIVALUE_ABI = "experimental-mv"

# The build (`sh -c`, its arguments the driver, then the link's libraries; the target, `_target`, in the
# environment): the C runtime's objects (crt/build.sh, under the ABI), app.ll's object (`{app}`: the layer's compile
# of the app's IR, `APP_COMPILE` by the driver, the ABI through `-Xclang`, a cc1 option), then them linked into
# linked.wasm.
APP_COMPILE = f'"$cc" $TARGET -Xclang -target-abi -Xclang {MULTIVALUE_ABI} -c app.ll -o app.o'
LINK = f"""set -eu
cc="$1"
shift
sh crt/build.sh "$cc" {MULTIVALUE_ABI} $TARGET
{{app}}
wasm-ld --no-entry --export-table --export=__wasm_call_ctors app.o crt/obj/*.o "$@" -o linked.wasm
"""

# The linked module's map, named in it by its sourceMappingURL, and the map's one source (the frame sidecar).
MAP = "main.wasm.map"
FRAMES = "frames.json"


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _js_function_type(builder, parameters, return_type):
    """A function type over host type values (`js.host_function`: the dynamic types are not constants here)."""
    return js_constant_call(
        builder,
        "host_function",
        builder.entry("parameters", builder.list_new(eval_type(builder), *parameters)),
        builder.entry("return_type", return_type),
        builder.entry("throws", builder.option_none(eval_type(builder))),
    )


def _declare(builder, body, start_type):
    """The browser API the loader uses, declared: `fetch`, `WebAssembly.instantiateStreaming` and what its promise
    yields (the instance, the webidl dynamic support's type, and its exports the loader uses, declared here on the
    webidl dynamic support's exports type: `_start`, the function table, and the static constructors
    `__wasm_call_ctors`), and the imports object."""
    objects = [
        ("response_promise", "Promise<Response>"),
        ("source_type", "WebAssembly.WebAssemblyInstantiatedSource"),
        ("done_promise", "Promise<undefined>"),
        ("source_promise", "Promise<WebAssembly.WebAssemblyInstantiatedSource>"),
        ("webidl_type", "Imports.webidl"),
        ("imports_type", "Imports"),
    ]
    for name, js_name in objects:
        body.append(
            builder.let(name, js_constant_call(builder, "object", builder.entry("name", builder.string(js_name))))
        )
    for name in ["exports_type", "instance_type"]:
        body.append(builder.let(name, builder.field(builder.use("webidl_dynamic"), name)))
    string = builder.lower(builder.field(builder.use("js"), "string"))
    void = builder.lower(builder.field(builder.use("js"), "void"))
    for object_name, fields, methods in [
        (
            "exports_type",
            [(TABLE, builder.lower(builder.field(builder.use("js"), "any")))],
            [
                ("_start", start_type),
                ("__wasm_call_ctors", _js_function_type(builder, [], void)),
            ],
        ),
        ("source_type", [("instance", builder.use("instance_type"))], []),
        (
            "source_promise",
            [],
            [
                (
                    "then",
                    _js_function_type(
                        builder,
                        [_js_function_type(builder, [builder.use("source_type")], void)],
                        builder.use("done_promise"),
                    ),
                )
            ],
        ),
        ("imports_type", [("webidl", builder.use("webidl_type"))], []),
    ]:
        body.append(host_members(builder, builder.use(object_name), fields, methods))
    for global_name, js_name, type_ in [
        (
            "WebAssembly_instantiate",
            "WebAssembly.instantiateStreaming",
            _js_function_type(
                builder, [builder.use("response_promise"), builder.use("imports_type")], builder.use("source_promise")
            ),
        ),
        ("fetch", "fetch", _js_function_type(builder, [string], builder.use("response_promise"))),
    ]:
        body.append(
            builder.let(
                global_name,
                js_constant_call(
                    builder,
                    "global_function",
                    builder.entry("name", builder.string(js_name)),
                    builder.entry("type", type_),
                ),
            )
        )


def _target(triple):
    """The driver's target arguments (the `TARGET` of `LINK` and crt/build.sh)."""
    return ["--target=" + triple, "-O2"]


def _run_link(builder, body, triple, app_compile):
    """Runs `LINK` (the app's IR compiled by `app_compile`) over `arg` and the C runtime (`crt`) into `run`, the run
    whose dir holds linked.wasm."""
    link = LINK.format(app=app_compile)
    body.append(
        builder.let(
            "arguments",
            builder.string_list(builder.string("-c"), builder.string(link), builder.string("sh"), builder.string(CC)),
        )
    )
    body.append(
        builder.foreach(
            builder.field(builder.use("arg"), "libraries"),
            "library",
            target_builder.push(
                builder, builder.use("arguments"), builder.concatenate(builder.string("-l"), builder.use("library"))
            ),
        )
    )
    body.append(
        builder.let(
            "files",
            builder.map_new(
                builder.module_builder.types_string(),
                _bytes_type(builder),
                builder.entry(
                    "app.ll",
                    builder.call(
                        builder.module_builder.eval_str_utf8(),
                        driver.ir_of(builder, triple, DATA_LAYOUT, builder.field(builder.use("arg"), "ir")),
                    ),
                ),
                builder.entry(
                    "crt/crt.ll",
                    builder.call(
                        builder.module_builder.eval_str_utf8(),
                        driver.ir_of(
                            builder, triple, DATA_LAYOUT, builder.lower(builder.field(builder.use("crt"), "ir"))
                        ),
                    ),
                ),
            ),
        )
    )
    body.append(
        builder.foreach(
            builder.lower(builder.field(builder.use("crt"), "files")),
            "file",
            builder.call_method(
                builder.use("files"),
                "put",
                builder.tuple(builder.field(builder.use("file"), "key"), builder.field(builder.use("file"), "value")),
            ),
        )
    )
    body.append(
        builder.let(
            "run",
            builder.call(
                builder.module_builder.builtin("exec"),
                builder.record(
                    builder.entry("command", builder.string("sh")),
                    builder.entry("args", builder.use("arguments")),
                    builder.entry(
                        "env",
                        builder.map_new(
                            builder.module_builder.types_string(),
                            builder.module_builder.types_string(),
                            builder.entry("TARGET", builder.string(" ".join(_target(triple)))),
                        ),
                    ),
                    builder.entry("files", builder.use("files")),
                    builder.entry(
                        "success_codes", builder.option_none(builder.list_type(builder.module_builder.types_int()))
                    ),
                ),
            ),
        )
    )


def _assemble(builder, body, triple, app_compile):
    """Assembles the module (`arg`) into `wasm_bytes` and its map `wasm_map`: the linked module read back and handed
    to source_map_wasm.atz."""
    _run_link(builder, body, triple, app_compile)
    body.append(
        builder.let(
            "linked_file",
            builder.call_method(
                builder.call_method_no_argument(builder.use("run"), "dir"), "open", builder.string("linked.wasm")
            ),
        )
    )
    linked = builder.call_method(
        builder.use("linked_file"),
        "read",
        builder.record(
            builder.entry("offset", builder.int_of(0)),
            builder.entry("len", builder.field(builder.use("linked_file"), "len")),
        ),
    )
    srcmap_module = builder.use("srcmap_wasm")
    body.append(
        builder.let(
            "built",
            builder.call(
                builder.lower(builder.field(srcmap_module, "build")),
                builder.module_builder.as_(
                    builder.record(
                        builder.entry(
                            "wasm",
                            builder.module_builder.as_(linked, builder.list_type(builder.module_builder.types_byte())),
                        ),
                        builder.entry("source", builder.string(FRAMES)),
                        builder.entry("url", builder.string(MAP)),
                    ),
                    builder.lower(builder.field(srcmap_module, "input_type")),
                ),
            ),
        )
    )
    body.append(
        builder.let(
            "wasm_bytes", builder.module_builder.as_(builder.field(builder.use("built"), "wasm"), _bytes_type(builder))
        )
    )
    body.append(
        builder.let(
            "wasm_map", builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("built"), "map"))
        )
    )


def _module(builder, body):
    """The js module `js_module` with the webidl dynamic support `webidl_dynamic`."""
    body.append(
        builder.let("js_module", builder.call(builder.lower(builder.field(builder.use("js"), "new")), builder.tuple()))
    )
    body.append(
        builder.let(
            "webidl_dynamic",
            builder.call(
                builder.lower(builder.field(builder.use("webidl"), "dynamic")),
                builder.record(builder.entry("module", builder.use("js_module"))),
            ),
        )
    )


def _set_key(builder, object, key, value):
    """A statement in the js module `js_module`, as the eresult of its run: `object[key] = value` for the host string
    `key` (an import name is not an identifier path: `Reflect.set`, the dynamic support's, over the `any` values)."""
    return builder.call_method(
        builder.use("js_module"),
        "run",
        builder.stage(
            builder.sequence(
                builder.call(
                    builder.lower(builder.field(builder.use("webidl_dynamic"), "reflect_set")),
                    builder.tuple(
                        builder.module_builder.as_(object, builder.lower(builder.use("any"))),
                        builder.module_builder.as_(builder.lower(key), builder.lower(builder.use("string"))),
                        builder.module_builder.as_(value, builder.lower(builder.use("any"))),
                    ),
                ),
                builder.sequence(),
            )
        ),
    )


def _glue(builder, body):
    """The module variable `imports` holding the glue of every `webidl` import the wasm module's meta names
    (llvm_wasm32.atz `host_imports`), each a function `define` makes, stored under the import's name."""
    body.append(
        builder.let(
            "imports_name",
            builder.call_method(
                builder.call_method_no_argument(builder.use("js_module"), "module"),
                "variable",
                builder.string("imports"),
            ),
        )
    )
    body.append(
        builder.let(
            "imports",
            js_constant_call(
                builder,
                "global_function",
                builder.entry("name", builder.use("imports_name")),
                builder.entry("type", builder.use("imports_type")),
            ),
        )
    )
    body.append(builder.let("any", builder.lower(builder.field(builder.use("js"), "any"))))
    body.append(builder.let("string", builder.lower(builder.field(builder.use("js"), "string"))))
    body.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "run",
                builder.stage(
                    builder.module_builder.set(
                        builder.lower(builder.use("imports")), builder.record(builder.entry("webidl", builder.record()))
                    )
                ),
            ),
        )
    )
    assign = builder.sequence(
        builder.let(
            "hook",
            builder.call(
                builder.lower(builder.field(builder.use("webidl"), "define")),
                builder.record(
                    builder.entry("module", builder.use("js_module")),
                    builder.entry("name", parameter_field(builder, "name")),
                    builder.entry("dynamic", builder.use("webidl_dynamic")),
                ),
            ),
        ),
        builder.match_eresult(
            _set_key(
                builder,
                builder.field(builder.lower(builder.use("imports")), "webidl"),
                parameter_field(builder, "name"),
                builder.lower(builder.use("hook")),
            ),
            "__result",
            builder.sequence(),
            builder.foreach(
                builder.use("__result"), "__error", builder.push(builder.use("__glue_errors"), builder.use("__error"))
            ),
        ),
    )
    # every import's glue is stored before any failure leaves: the errors of all of them are thrown together
    body.append(target_builder.gather_let(builder, "__glue_errors"))
    body.append(
        builder.foreach(
            builder.call(
                builder.lower(builder.field(builder.use("wasm32"), "host_imports")),
                builder.field(builder.use("arg"), "meta"),
            ),
            "p",
            builder.if_only(
                builder.equal(parameter_field(builder, "module"), builder.string(webidl_hooks.MODULE)), assign
            ),
        )
    )
    body.append(
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("__glue_errors"), "len"), builder.int_of(0))),
            builder.module_builder.throw_(builder.use("__glue_errors")),
        )
    )


def _render(builder):
    """Binds `out` to the js module rendered (its frames file named for `_dir`)."""
    return builder.let(
        "out",
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "render",
                builder.record(builder.entry("frames", builder.string("main.js.frames.json"))),
            ),
        ),
    )


def _dir(builder, html):
    """The output dir: the js module (`out`, rendered), the wasm module and their maps, and `index.html` when `html`."""
    entries = []
    if html:
        entries.append(
            builder.entry("index.html", builder.call(builder.module_builder.eval_str_utf8(), builder.string(HTML)))
        )
    entries += [
        builder.entry(
            "main.js",
            builder.call(
                builder.module_builder.eval_str_utf8(),
                builder.concatenate(
                    builder.field(builder.use("out"), "js"), builder.string("//# sourceMappingURL=main.js.map\n")
                ),
            ),
        ),
        builder.entry(
            "main.js.map",
            builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "map")),
        ),
        builder.entry(
            "main.js.frames.json",
            builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "frames")),
        ),
        builder.entry("main.wasm", builder.use("wasm_bytes")),
        builder.entry(MAP, builder.use("wasm_map")),
        builder.entry(
            FRAMES, builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("arg"), "frames"))
        ),
    ]
    return builder.call(
        builder.module_builder.builtin("dir"),
        builder.map_new(builder.module_builder.types_string(), _bytes_type(builder), *entries),
    )


def _ready(builder, name, parameters, parameter_types, before, start_argument):
    """The function run once the wasm module is instantiated (`source`, the instantiated source): the webidl dynamic
    support's `instance` and `table` set, the module's `__wasm_call_ctors` (its static constructors), `before`
    (statements over the parameters), then `_start` with `start_arg`.
    """
    void = builder.lower(builder.field(builder.use("js"), "void"))
    instance = builder.lower(builder.field(builder.use("webidl_dynamic"), "instance"))
    return builder.call(
        builder.lower(builder.field(builder.use("js"), "internal_function")),
        builder.record(
            builder.entry("module", builder.use("js_module")),
            builder.entry("name", builder.string(name)),
            builder.entry(
                "parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])
            ),
            builder.entry("type", _js_function_type(builder, parameter_types + [builder.use("source_type")], void)),
            builder.entry(
                "body",
                builder.stage(
                    builder.sequence(
                        builder.module_builder.set(instance, builder.field(builder.use("source"), "instance")),
                        builder.module_builder.set(
                            builder.lower(builder.field(builder.use("webidl_dynamic"), "table")),
                            builder.field(instance, "exports", TABLE),
                        ),
                        builder.call(builder.field(instance, "exports", "__wasm_call_ctors"), builder.tuple()),
                        *before,
                        builder.call(builder.field(instance, "exports", "_start"), start_argument),
                    )
                ),
            ),
        ),
    )


def _argument_type(builder, *extra):
    """What `build` takes: the llvm module's render (and the fields `extra`)."""
    return render_type(builder, builder.field(builder.use("target"), "metadata_type"), *extra)


def layer(builder, triple, crt_file, app_compile):
    """The layer linking the C runtime `crt_file` (crt_browser.atz or the heap check's), the app's IR compiled by
    the build.sh line `app_compile` (`APP_COMPILE`)."""
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("target", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl_js.atz")))
    top.append(builder.let("srcmap_wasm", builder.import_local("srcmap_wasm", source_map_wasm.FILE)))
    top.append(builder.let("crt", builder.import_local("crt", crt_file)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    function_fields = [
        builder.entry("module", builder.field(builder.use("target"), "module_type")),
        builder.entry("parameters", builder.list_type(string_type(builder))),
        builder.entry("type", eval_type(builder)),
        builder.entry("body", builder.module_builder.types_expr()),
    ]
    target_builder.function_definition(
        builder, top, "web", "main_function", builder.record(*function_fields), builder.module_builder.eval_value()
    )
    target_builder.function_module_throws(builder, "main_function")
    target_builder.function_implementation(
        builder,
        top,
        "main_function",
        target_builder.body(
            builder,
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("wasm32"), "export_host_function")),
                    builder.record(
                        builder.entry("module", argument(builder, "module")),
                        builder.entry("name", builder.string(ENTRY)),
                        *[builder.entry(key, argument(builder, key)) for key, _ in function_fields[1:]],
                    ),
                )
            ),
        ),
    )
    # `build` and `module_build` are `browser_build` (`host_module`: some for `module_build`)
    top.append(
        builder.let("browser_build_definition", builder.define_function(builder.use("definer"), "browser_build"))
    )
    body = []
    _module(builder, body)
    body.append(builder.let("is_module", builder.field(builder.use("arg"), "host_module", "is_some")))
    _declare(
        builder,
        body,
        builder.if_else(
            builder.use("is_module"),
            _js_function_type(
                builder,
                [builder.lower(builder.field(builder.use("js"), "number"))],
                builder.lower(builder.field(builder.use("js"), "void")),
            ),
            _js_function_type(builder, [], builder.lower(builder.field(builder.use("js"), "void"))),
        ),
    )
    _assemble(builder, body, triple, app_compile)
    _glue(builder, body)
    build_tail = []
    build_tail.append(builder.let("ready", _ready(builder, "ready", ["source"], [], [], builder.tuple())))
    build_tail.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "run",
                builder.stage(
                    builder.call(
                        builder.field(
                            builder.call(
                                builder.lower(builder.use("WebAssembly_instantiate")),
                                builder.tuple(
                                    builder.call(builder.lower(builder.use("fetch")), builder.string("main.wasm")),
                                    builder.lower(builder.use("imports")),
                                ),
                            ),
                            "then",
                        ),
                        builder.lower(builder.use("ready")),
                    )
                ),
            ),
        )
    )
    build_tail.append(_render(builder))
    build_tail.append(builder.return_(_dir(builder, True)))
    module_tail = []
    # `start({root, host, wasm})`: `host.imports` become the imports of the module `host_module`, the wasm at the
    # URL `wasm` is instantiated, then `ready` (bound to the options: `host.attach(instance)`, then `_start` with an
    # owned handle of `root`) runs; the promise settles once `_start` returns.
    string = builder.lower(builder.field(builder.use("js"), "string"))
    void = builder.lower(builder.field(builder.use("js"), "void"))
    module_tail.append(builder.let("null_type", builder.lower(builder.field(builder.use("js"), "null"))))
    module_tail.append(
        builder.let(
            "host_type", js_constant_call(builder, "object", builder.entry("name", builder.string("StartHost")))
        )
    )
    module_tail.append(
        builder.let(
            "options_type", js_constant_call(builder, "object", builder.entry("name", builder.string("StartOptions")))
        )
    )
    for object_name, fields, methods in [
        (
            "host_type",
            [("imports", builder.use("any"))],
            [("attach", _js_function_type(builder, [builder.use("instance_type")], void))],
        ),
        (
            "options_type",
            [("root", builder.use("any")), ("host", builder.use("host_type")), ("wasm", string)],
            [],
        ),
    ]:
        module_tail.append(host_members(builder, builder.use(object_name), fields, methods))
    instance = builder.lower(builder.field(builder.use("webidl_dynamic"), "instance"))
    module_tail.append(
        builder.let(
            "ready",
            _ready(
                builder,
                "ready",
                ["options", "source"],
                [builder.use("options_type")],
                [
                    builder.sequence(
                        builder.call(builder.field(builder.use("options"), "host", "attach"), instance),
                        builder.sequence(),
                    ),
                ],
                builder.call(
                    builder.lower(builder.field(builder.use("webidl_dynamic"), "handle_new")),
                    builder.field(builder.use("options"), "root"),
                ),
            ),
        )
    )
    module_tail.append(
        builder.let(
            "ready_type",
            _js_function_type(builder, [builder.use("options_type"), builder.use("source_type")], void),
        )
    )
    module_tail.append(
        builder.let(
            "bind_call",
            js_constant_call(
                builder,
                "global_function",
                builder.entry("name", builder.string("Function.prototype.bind.call")),
                builder.entry(
                    "type",
                    _js_function_type(
                        builder,
                        [
                            builder.use("ready_type"),
                            builder.use("null_type"),
                            builder.use("options_type"),
                        ],
                        _js_function_type(builder, [builder.use("source_type")], void),
                    ),
                ),
            ),
        )
    )
    module_tail.append(
        builder.let(
            "start_name",
            module_must(
                builder,
                builder.call_method(
                    builder.call_method_no_argument(builder.use("js_module"), "module"),
                    "function",
                    builder.record(
                        builder.entry("name", builder.string("start")),
                        builder.entry("parameters", builder.string_list(builder.string("options"))),
                        builder.entry(
                            "type",
                            _js_function_type(builder, [builder.use("options_type")], builder.use("done_promise")),
                        ),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.module_builder.labeled(
                                    "start_body",
                                    builder.sequence(
                                        builder.sequence(
                                            builder.call(
                                                builder.lower(
                                                    builder.field(builder.use("webidl_dynamic"), "reflect_set")
                                                ),
                                                builder.tuple(
                                                    builder.module_builder.as_(
                                                        builder.lower(builder.use("imports")),
                                                        builder.lower(builder.use("any")),
                                                    ),
                                                    builder.module_builder.as_(
                                                        builder.lower(
                                                            builder.field(
                                                                builder.use("arg"),
                                                                "host_module",
                                                                "value",
                                                            )
                                                        ),
                                                        builder.lower(builder.use("string")),
                                                    ),
                                                    builder.field(builder.use("options"), "host", "imports"),
                                                ),
                                            ),
                                            builder.sequence(),
                                        ),
                                        builder.module_builder.return_to(
                                            "start_body",
                                            builder.call(
                                                builder.field(
                                                    builder.call(
                                                        builder.lower(builder.use("WebAssembly_instantiate")),
                                                        builder.tuple(
                                                            builder.call(
                                                                builder.lower(builder.use("fetch")),
                                                                builder.field(builder.use("options"), "wasm"),
                                                            ),
                                                            builder.lower(builder.use("imports")),
                                                        ),
                                                    ),
                                                    "then",
                                                ),
                                                builder.call(
                                                    builder.lower(builder.use("bind_call")),
                                                    builder.tuple(
                                                        builder.lower(builder.use("ready")),
                                                        builder.module_builder.as_(
                                                            builder.tuple(),
                                                            builder.lower(builder.use("null_type")),
                                                        ),
                                                        builder.use("options"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    module_tail.append(
        builder.call_method(
            builder.use("js_module"),
            "export",
            builder.record(
                builder.entry("name", builder.use("start_name")), builder.entry("as", builder.string("start"))
            ),
        )
    )
    module_tail.append(_render(builder))
    module_tail.append(builder.return_(_dir(builder, False)))
    body.append(
        builder.return_(
            builder.if_else(
                builder.use("is_module"),
                builder.module_builder.sequence(module_tail),
                builder.module_builder.sequence(build_tail),
            )
        )
    )
    top.append(
        builder.function_implementation(
            builder.use("browser_build_definition"),
            _argument_type(
                builder,
                builder.entry(
                    "host_module",
                    builder.call(builder.module_builder.types_option(), builder.module_builder.types_string()),
                ),
            ),
            builder.option_type_some(builder.module_builder.builtin("types", "dir")),
            # a definition function: the js module's compile errors are thrown to the module's top level
            builder.option_type_some(errors_type(builder)),
            builder.stage(builder.module_builder.sequence(body)),
        )
    )
    for name, extra, host_module in [
        ("build", [], builder.option_none(builder.module_builder.types_string())),
        (
            "module_build",
            [builder.entry("host_module", builder.module_builder.types_string())],
            builder.option_some(
                builder.module_builder.types_string(), builder.field(builder.use("arg"), "host_module")
            ),
        ),
    ]:
        top.append(builder.let(name + "_definition", builder.define_function(builder.use("definer"), name)))
        top.append(
            builder.function_implementation(
                builder.use(name + "_definition"),
                _argument_type(builder, *extra),
                builder.option_type_some(builder.module_builder.builtin("types", "dir")),
                builder.option_type_some(errors_type(builder)),
                builder.stage(
                    builder.sequence(
                        builder.return_(
                            builder.call(
                                builder.lower(builder.field(builder.use("browser_build_definition"), "func")),
                                builder.record(
                                    *[
                                        builder.entry(field, builder.field(builder.use("arg"), field))
                                        for field in ["ir", "libraries", "meta", "frames"]
                                    ],
                                    builder.entry("host_module", host_module),
                                ),
                            )
                        )
                    )
                ),
            )
        )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                builder.entry("main_function", builder.use("main_function")),
                builder.entry("build", builder.field(builder.use("build_definition"), "func")),
                builder.entry("module_build", builder.field(builder.use("module_build_definition"), "func")),
            )
        )
    )
    return top


def module(builder, triple):
    return layer(builder, triple, crt_browser.FILE, APP_COMPILE)
