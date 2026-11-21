"""platform-browser.atz: the browser's platform layer, over the llvm target built for wasm32 and its wasm32 extension
(llvm-wasm32.atz). `main_fn({mod, params, ty, body})` is the app's entry point, `_start`, exported to the host (the
loader calls it once the module is instantiated). `build` packages an llvm module rendered for the browser (the
render, `{ir, libs, meta, frames}`) as a browser app dir: index.html, main.js, main.wasm, and their debug maps
(main.js.map over main.js.frames.json, main.wasm.map over frames.json, the module's frames). `module_build` packages
it as an ES module instead (no index.html): main.js exports `start({root, host, wasm})`, which gives the imports of
the wasm module's `host_module` from `host.imports`, instantiates the wasm at the URL `wasm`, calls
`host.attach(instance)` and then `_start(root)` with an owned handle of the element `root`.

The build builds the browser's C runtime (crt-browser.atz: the C library's core, libc-core.atz, with no import; its
`crt/build.sh`) and compiles the llvm module's IR, both under the triple and its data layout, with the host's `clang`
for `wasm32-unknown-unknown` (`CC`: the C runtime's files are freestanding, `-nostdinc`, so the wrapper's host
headers are never searched), and links them with `wasm-ld` itself (the host clang's wrapper would hand the link the
host's dynamic linker) and compiler-rt's wasm32 builtins (musl's `strtod` scans in `long double`, which wasm32's is
f128, whose arithmetic is compiler-rt's). The builtins archive is the WASI driver's (`RUNTIME_DRIVER`,
`wasm32-unknown-wasi-clang`, the driver platform-wasi.atz compiles with, which carries compiler-rt for wasm32 in its
resource dir: `-print-file-name` yields the archive's path), so the build reads nothing from the environment but
PATH: the builtins have no system dependence, so the archive built for WASI serves the browser. The heap check's
layer (platform-browser-heapcheck.atz, the test layer of every browser app but the production ones: the `heapcheck`
variant) links crt-browser-heapcheck.atz instead, whose `heap_live()` export counts the app's live heap blocks, and
compiles the IR through `opt -O2` with the heap functions disabled as library functions and `llc` (as
platform-linux-heapcheck.atz does: knowing them, the optimizer deletes an allocation nothing reads, and the leak with
it). The module has no entry (the loader calls `__wasm_call_ctors`, the static constructors wasm-ld gathers, then
`_start`); its imports are the host's alone (the `webidl` ones), the function table exported
(`__indirect_function_table`: the host calls callbacks through it). A library the render declares (`libs`) reaches
the link as `-l` with no search path: the browser has no host library, so a module declaring one fails to link.

The whole module is one ABI, LLVM's wasm multivalue ABI (`MV_ABI`, `experimental-mv`, the only ABI under which LLVM
lowers an aggregate return to multivalue): the app's IR, the C runtime's llvm code (crt.ll through `llc
-target-abi`) and its C (musl and dlmalloc through clang's cc1 option `-target-abi`, `-Xclang`) are all compiled
under it, so an aggregate crosses any boundary inside the module the same way, and an export to the host (a webidl
hook's option pair) returns several wasm results, an iterable in JS, instead of writing it to linear memory through
a pointer. compiler-rt's builtins are the one object set not compiled here; every function of the archive takes and
yields scalars (integers, floats, pointers: an `i128` or `f128` passes as a pair of `i64`, by the multivalue
feature's lowering, the same under both ABIs), so the ABI name does not reach them. The module keeps its DWARF line
table, whose lines are frame indices plus one; srcmap-wasm.atz then turns that table into the map (a segment per row
at the row's offset in the module: the code section's payload offset plus the row's address; a row of another file,
of line 0 or ending a sequence ends a range), strips the DWARF and names the map in the module's `sourceMappingURL`
section, in the build step itself.
"""

from .. import target_mb as tm
from ..platform import driver
from ..core import srcmap_wasm
from . import crt_browser, webidl_hooks
from .webidl_js import h_members, jsc
from ..target_mb import a, errs_t, module_must, p_, str_, ty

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

# The compiler driver (see the module's doc) and the target.
CC = "clang"
TARGET = ["--target=wasm32-unknown-unknown", "-O2"]
# The heap functions the heap check's optimizer does not know as library functions.
HEAP_FNS = ["malloc", "calloc", "realloc", "free"]

# The library the link takes after the module, compiler-rt's wasm32 builtins, and the driver whose resource dir has
# it (the module's doc).
RUNTIME_LIB = "libclang_rt.builtins-wasm32.a"
RUNTIME_DRIVER = "wasm32-unknown-wasi-clang"

# The entry point the loader calls.
ENTRY = "_start"

# The ABI the module is compiled under (the module's doc): LLVM's wasm multivalue ABI.
MV_ABI = "experimental-mv"

# The build (`sh -c`, its arguments the driver, then the link's libraries; the target in the environment): the C
# runtime's objects (crt/build.sh, under the ABI), app.ll's object, then them linked into linked.wasm with the
# builtins archive the runtime driver names. The app's IR compiled by the driver (the ABI through `-Xclang`, a cc1
# option), or (the heap check) by `opt` and `llc`.
APP_CC = f'"$cc" $TARGET -Xclang -target-abi -Xclang {MV_ABI} -c app.ll -o app.o'
APP_HEAPCHECK = (
    "opt -O2 " + " ".join("-disable-builtin=" + f for f in HEAP_FNS) + " app.ll -o app.bc\n"
    f"llc -O2 -filetype=obj -target-abi={MV_ABI} app.bc -o app.o"
)
LINK = f"""set -eu
cc="$1"
shift
sh crt/build.sh "$cc" {MV_ABI} $TARGET
{{app}}
rt="$({RUNTIME_DRIVER} -print-file-name={RUNTIME_LIB})"
wasm-ld --no-entry --export-table --export=__wasm_call_ctors app.o crt/obj/*.o "$@" "$rt" -o linked.wasm
"""

# The linked module's map, named in it by its sourceMappingURL, and the map's one source (the frame sidecar).
MAP = "main.wasm.map"
FRAMES = "frames.json"


def _bytes_t(e):
    return e.call(e.mb.types_array(), e.mb.types_byte())


def _jfn(e, params, ret):
    """A function type over host type values (`js.h_fn`: the runtime's types are not constants here)."""
    return jsc(
        e,
        "h_fn",
        e.p("params", e.list_new(ty(e), *params)),
        e.p("ret", ret),
        e.p("throws", e.opt_none(ty(e))),
    )


def _declare(e, body, start_params):
    """The browser API the loader uses, declared: `fetch`, `WebAssembly.instantiateStreaming` and what its promise
    yields (the instance, the runtime's type, and its exports the loader uses, declared here on the runtime's exports
    type: `_start`, the function table, and the static constructors `__wasm_call_ctors`), and the imports object."""
    objects = [
        ("response_p", "Promise<Response>"),
        ("source_t", "WebAssembly.WebAssemblyInstantiatedSource"),
        ("done_p", "Promise<undefined>"),
        ("source_p", "Promise<WebAssembly.WebAssemblyInstantiatedSource>"),
        ("webidl_t", "Imports.webidl"),
        ("imports_t", "Imports"),
    ]
    for name, js_name in objects:
        body.append(e.let(name, jsc(e, "object", e.p("name", e.s(js_name)))))
    for name in ["exports_t", "instance_t"]:
        body.append(e.let(name, e.fld(e.v("rt"), name)))
    string = e.lower(e.fld(e.v("js"), "string"))
    void = e.lower(e.fld(e.v("js"), "void"))
    for obj, fields, methods in [
        (
            "exports_t",
            [(TABLE, e.lower(e.fld(e.v("js"), "any")))],
            [("_start", _jfn(e, start_params, void)), ("__wasm_call_ctors", _jfn(e, [], void))],
        ),
        ("source_t", [("instance", e.v("instance_t"))], []),
        (
            "source_p",
            [],
            [("then", _jfn(e, [_jfn(e, [e.v("source_t")], void)], e.v("done_p")))],
        ),
        ("imports_t", [("webidl", e.v("webidl_t"))], []),
    ]:
        body.append(h_members(e, e.v(obj), fields, methods))
    for g, js_name, ty_ in [
        (
            "WebAssembly_instantiate",
            "WebAssembly.instantiateStreaming",
            _jfn(e, [e.v("response_p"), e.v("imports_t")], e.v("source_p")),
        ),
        ("fetch", "fetch", _jfn(e, [string], e.v("response_p"))),
    ]:
        body.append(e.let(g, jsc(e, "global_fn", e.p("name", e.s(js_name)), e.p("ty", ty_))))


def _exec_files(e, body, triple, heapcheck):
    """Runs `LINK` over `arg` and the C runtime (`crt`) into `r`, the run whose dir holds linked.wasm."""
    link = LINK.format(app=APP_HEAPCHECK if heapcheck else APP_CC)
    body.append(e.let("args", e.str_list(e.s("-c"), e.s(link), e.s("sh"), e.s(CC))))
    body.append(e.foreach(e.fld(e.v("arg"), "libs"), "l", tm.push(e, e.v("args"), e.cat(e.s("-l"), e.v("l")))))
    body.append(
        e.let(
            "files",
            e.map_new(
                e.mb.types_string(),
                _bytes_t(e),
                e.p(
                    "app.ll",
                    e.call(e.mb.eval_str_utf8(), driver.ir_of(e, triple, DATA_LAYOUT, e.fld(e.v("arg"), "ir"))),
                ),
                e.p(
                    "crt/crt.ll",
                    e.call(
                        e.mb.eval_str_utf8(), driver.ir_of(e, triple, DATA_LAYOUT, e.lower(e.fld(e.v("crt"), "ir")))
                    ),
                ),
            ),
        )
    )
    body.append(
        e.foreach(
            e.lower(e.fld(e.v("crt"), "files")),
            "f",
            e.call_m(
                e.v("files"),
                "put",
                e.tup(e.fld(e.v("f"), "key"), e.fld(e.v("f"), "value")),
            ),
        )
    )
    body.append(
        e.let(
            "r",
            e.call(
                e.mb.builtin("exec"),
                e.rec(
                    e.p("command", e.s("sh")),
                    e.p("args", e.v("args")),
                    e.p(
                        "env",
                        e.map_new(
                            e.mb.types_string(),
                            e.mb.types_string(),
                            e.p("TARGET", e.s(" ".join(TARGET))),
                        ),
                    ),
                    e.p("files", e.v("files")),
                    e.p("success_codes", e.opt_none(e.list_type(e.mb.types_int()))),
                ),
            ),
        )
    )


def _assemble(e, body, triple, heapcheck):
    """Assembles the module (`arg`) into `wasm_bytes` and its map `wasm_map`: the linked module read back and handed
    to srcmap-wasm.atz."""
    _exec_files(e, body, triple, heapcheck)
    body.append(e.let("linked_f", e.call_m(e.call_m0(e.v("r"), "dir"), "open", e.s("linked.wasm"))))
    linked = e.call_m(
        e.v("linked_f"),
        "read",
        e.rec(e.p("offset", e.int_of(0)), e.p("len", e.fld(e.v("linked_f"), "len"))),
    )
    sw = e.v("srcmap_wasm")
    body.append(
        e.let(
            "built",
            e.call(
                e.lower(e.fld(sw, "build")),
                e.mb.as_(
                    e.rec(
                        e.p("wasm", e.mb.as_(linked, e.list_type(e.mb.types_byte()))),
                        e.p("source", e.s(FRAMES)),
                        e.p("url", e.s(MAP)),
                    ),
                    e.lower(e.fld(sw, "input_t")),
                ),
            ),
        )
    )
    body.append(e.let("wasm_bytes", e.mb.as_(e.fld(e.v("built"), "wasm"), _bytes_t(e))))
    body.append(e.let("wasm_map", e.call(e.mb.eval_str_utf8(), e.fld(e.v("built"), "map"))))


def _module(e, body):
    """The js module `m` with the webidl runtime `rt`."""
    body.append(e.let("m", e.call(e.lower(e.fld(e.v("js"), "new")), e.tup())))
    body.append(
        e.let(
            "rt",
            e.call(e.lower(e.fld(e.v("webidl"), "runtime")), e.rec(e.p("mod", e.v("m")))),
        )
    )


def _set_key(e, obj, key, value):
    """A statement in the js module `m`, as the eresult of its run: `obj[key] = value` for the host string `key` (an
    import name is not an identifier path: `Reflect.set`, the runtime's, over the `any` values)."""
    return e.call_m(
        e.v("m"),
        "run",
        e.stage(
            e.seq(
                e.call(
                    e.lower(e.fld(e.v("rt"), "reflect_set")),
                    e.tup(
                        e.mb.as_(obj, e.lower(e.v("any"))),
                        e.mb.as_(e.lower(key), e.lower(e.v("string"))),
                        e.mb.as_(value, e.lower(e.v("any"))),
                    ),
                ),
                e.seq(),
            )
        ),
    )


def _glue(e, body):
    """The module variable `imports` holding the glue of every `webidl` import the wasm module's meta names
    (llvm-wasm32.atz `host_imports`), each a function `define` makes, stored under the import's name."""
    body.append(
        e.let(
            "imports_n",
            e.call_m(e.call_m0(e.v("m"), "m"), "variable", e.s("imports")),
        )
    )
    body.append(
        e.let(
            "imports",
            jsc(
                e,
                "global_fn",
                e.p("name", e.v("imports_n")),
                e.p("ty", e.v("imports_t")),
            ),
        )
    )
    body.append(e.let("any", e.lower(e.fld(e.v("js"), "any"))))
    body.append(e.let("string", e.lower(e.fld(e.v("js"), "string"))))
    body.append(
        tm.module_must(
            e,
            e.call_m(
                e.v("m"),
                "run",
                e.stage(e.mb.set(e.lower(e.v("imports")), e.rec(e.p("webidl", e.rec())))),
            ),
        )
    )
    assign = e.seq(
        e.let(
            "hook",
            e.call(
                e.lower(e.fld(e.v("webidl"), "define")),
                e.rec(
                    e.p("mod", e.v("m")),
                    e.p("name", p_(e, "name")),
                    e.p("rt", e.v("rt")),
                ),
            ),
        ),
        e.match_er(
            _set_key(
                e,
                e.fld(e.lower(e.v("imports")), "webidl"),
                p_(e, "name"),
                e.lower(e.v("hook")),
            ),
            "__r",
            e.seq(),
            e.foreach(e.v("__r"), "__ce", e.push(e.v("__gic"), e.v("__ce"))),
        ),
    )
    # every import's glue is stored before any failure leaves: the errors of all of them are thrown together
    body.append(tm.gather_let(e, "__gic"))
    body.append(
        e.foreach(
            e.call(e.lower(e.fld(e.v("wasm32"), "host_imports")), e.fld(e.v("arg"), "meta")),
            "p",
            e.if_only(e.eq(p_(e, "module"), e.s(webidl_hooks.MODULE)), assign),
        )
    )
    body.append(e.if_only(e.not_(e.eq(e.fld(e.v("__gic"), "len"), e.int_of(0))), e.mb.throw_(e.v("__gic"))))


def _dir(e, html):
    """The output dir: the js module (`out`, rendered), the wasm module and their maps, and `index.html` when `html`."""
    entries = []
    if html:
        entries.append(e.p("index.html", e.call(e.mb.eval_str_utf8(), e.s(HTML))))
    entries += [
        e.p(
            "main.js",
            e.call(
                e.mb.eval_str_utf8(),
                e.cat(e.fld(e.v("out"), "js"), e.s("//# sourceMappingURL=main.js.map\n")),
            ),
        ),
        e.p("main.js.map", e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "map"))),
        e.p(
            "main.js.frames.json",
            e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "frames")),
        ),
        e.p("main.wasm", e.v("wasm_bytes")),
        e.p(MAP, e.v("wasm_map")),
        e.p(FRAMES, e.call(e.mb.eval_str_utf8(), e.fld(e.v("arg"), "frames"))),
    ]
    return e.call(e.mb.builtin("dir"), e.map_new(e.mb.types_string(), _bytes_t(e), *entries))


def _ready(e, name, params, ptys, before, start_arg):
    """The function run once the wasm module is instantiated (`r`, the instantiated source): the runtime's
    `instance` and `table` set, the module's `__wasm_call_ctors` (its static constructors), `before` (statements
    over the parameters), then `_start` with `start_arg`.
    """
    void = e.lower(e.fld(e.v("js"), "void"))
    instance = e.lower(e.fld(e.v("rt"), "instance"))
    return e.call(
        e.lower(e.fld(e.v("js"), "func_fn")),
        e.rec(
            e.p("mod", e.v("m")),
            e.p("name", e.s(name)),
            e.p("params", e.tup(*[e.s(pn) for pn in params])),
            e.p("ty", _jfn(e, ptys + [e.v("source_t")], void)),
            e.p(
                "body",
                e.stage(
                    e.seq(
                        e.mb.set(instance, e.fld(e.v("r"), "instance")),
                        e.mb.set(e.lower(e.fld(e.v("rt"), "table")), e.fld(instance, "exports", TABLE)),
                        e.call(e.fld(instance, "exports", "__wasm_call_ctors"), e.tup()),
                        *before,
                        e.call(e.fld(instance, "exports", "_start"), start_arg),
                    )
                ),
            ),
        ),
    )


def _arg_t(e, *extra):
    """What `build` takes: the llvm module's render."""
    return e.rec(
        e.p("ir", e.mb.types_string()),
        e.p("libs", e.list_type(e.mb.types_string())),
        e.p("meta", e.list_type(e.fld(e.v("target"), "meta_t"))),
        e.p("frames", e.mb.types_string()),
        *extra,
    )


def module(e, triple, heapcheck=False):
    top = []
    top.append(e.let("js", e.import_local("js", "js-es2020.atz")))
    top.append(e.let("target", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz")))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-js.atz")))
    top.append(e.let("srcmap_wasm", e.import_local("srcmap_wasm", srcmap_wasm.FILE)))
    top.append(e.let("crt", e.import_local("crt", crt_browser.FILE_HEAPCHECK if heapcheck else crt_browser.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    fn_fields = [
        e.p("mod", e.fld(e.v("target"), "mod_t")),
        e.p("params", e.list_type(str_(e))),
        e.p("ty", ty(e)),
        e.p("body", e.mb.types_expr()),
    ]
    tm.fn_def(e, top, "web", "main_fn", e.rec(*fn_fields), e.mb.eval_value())
    tm.fn_module_throws(e, "main_fn")
    tm.fn_impl(
        e,
        top,
        "main_fn",
        tm.body(
            e,
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("wasm32"), "export_host_fn")),
                    e.rec(
                        e.p("mod", a(e, "mod")),
                        e.p("name", e.s(ENTRY)),
                        *[e.p(k, a(e, k)) for k, _ in fn_fields[1:]],
                    ),
                )
            ),
        ),
    )
    top.append(e.let("build_b", e.def_func(e.v("d"), "build")))
    body = []
    _module(e, body)
    _declare(e, body, [])
    _assemble(e, body, triple, heapcheck)
    _glue(e, body)
    body.append(e.let("ready", _ready(e, "ready", ["r"], [], [], e.tup())))
    body.append(
        tm.module_must(
            e,
            e.call_m(
                e.v("m"),
                "run",
                e.stage(
                    e.call(
                        e.fld(
                            e.call(
                                e.lower(e.v("WebAssembly_instantiate")),
                                e.tup(
                                    e.call(e.lower(e.v("fetch")), e.s("main.wasm")),
                                    e.lower(e.v("imports")),
                                ),
                            ),
                            "then",
                        ),
                        e.lower(e.v("ready")),
                    )
                ),
            ),
        )
    )
    body.append(
        e.let(
            "out",
            tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("main.js.frames.json"))))),
        )
    )
    body.append(e.ret(_dir(e, True)))
    top.append(
        e.func_impl(
            e.v("build_b"),
            _arg_t(e),
            e.option_type_some(e.mb.builtin("types", "dir")),
            # a definition function: the js module's compile errors are thrown to the module's top level
            e.option_type_some(errs_t(e)),
            e.stage(e.mb.seq(body)),
        )
    )
    top.append(e.let("module_build_b", e.def_func(e.v("d"), "module_build")))
    mbody = []
    _module(e, mbody)
    _declare(e, mbody, [e.lower(e.fld(e.v("js"), "number"))])
    _assemble(e, mbody, triple, heapcheck)
    _glue(e, mbody)
    # `start({root, host, wasm})`: `host.imports` become the imports of the module `host_module`, the wasm at the
    # URL `wasm` is instantiated, then `ready` (bound to the options: `host.attach(instance)`, then `_start` with an
    # owned handle of `root`) runs; the promise settles once `_start` returns.
    string = e.lower(e.fld(e.v("js"), "string"))
    void = e.lower(e.fld(e.v("js"), "void"))
    mbody.append(e.let("null_t", e.lower(e.fld(e.v("js"), "null"))))
    mbody.append(e.let("host_t", jsc(e, "object", e.p("name", e.s("StartHost")))))
    mbody.append(e.let("opts_t", jsc(e, "object", e.p("name", e.s("StartOptions")))))
    for obj, fields, methods in [
        (
            "host_t",
            [("imports", e.v("any"))],
            [("attach", _jfn(e, [e.v("instance_t")], void))],
        ),
        (
            "opts_t",
            [("root", e.v("any")), ("host", e.v("host_t")), ("wasm", string)],
            [],
        ),
    ]:
        mbody.append(h_members(e, e.v(obj), fields, methods))
    instance = e.lower(e.fld(e.v("rt"), "instance"))
    mbody.append(
        e.let(
            "ready",
            _ready(
                e,
                "ready",
                ["opts", "r"],
                [e.v("opts_t")],
                [
                    e.seq(e.call(e.fld(e.v("opts"), "host", "attach"), instance), e.seq()),
                ],
                e.call(e.lower(e.fld(e.v("rt"), "h_new")), e.fld(e.v("opts"), "root")),
            ),
        )
    )
    mbody.append(
        e.let(
            "ready_t",
            _jfn(e, [e.v("opts_t"), e.v("source_t")], void),
        )
    )
    mbody.append(
        e.let(
            "bind_call",
            jsc(
                e,
                "global_fn",
                e.p("name", e.s("Function.prototype.bind.call")),
                e.p(
                    "ty",
                    _jfn(
                        e,
                        [
                            e.v("ready_t"),
                            e.v("null_t"),
                            e.v("opts_t"),
                        ],
                        _jfn(e, [e.v("source_t")], void),
                    ),
                ),
            ),
        )
    )
    mbody.append(
        e.let(
            "start_n",
            module_must(
                e,
                e.call_m(
                    e.call_m0(e.v("m"), "m"),
                    "func",
                    e.rec(
                        e.p("name", e.s("start")),
                        e.p("params", e.str_list(e.s("opts"))),
                        e.p("ty", _jfn(e, [e.v("opts_t")], e.v("done_p"))),
                        e.p(
                            "body",
                            e.stage(
                                e.mb.labeled(
                                    "f",
                                    e.seq(
                                        e.seq(
                                            e.call(
                                                e.lower(e.fld(e.v("rt"), "reflect_set")),
                                                e.tup(
                                                    e.mb.as_(
                                                        e.lower(e.v("imports")),
                                                        e.lower(e.v("any")),
                                                    ),
                                                    e.mb.as_(
                                                        e.lower(
                                                            e.fld(
                                                                e.v("arg"),
                                                                "host_module",
                                                            )
                                                        ),
                                                        e.lower(e.v("string")),
                                                    ),
                                                    e.fld(e.v("opts"), "host", "imports"),
                                                ),
                                            ),
                                            e.seq(),
                                        ),
                                        e.mb.return_to(
                                            "f",
                                            e.call(
                                                e.fld(
                                                    e.call(
                                                        e.lower(e.v("WebAssembly_instantiate")),
                                                        e.tup(
                                                            e.call(
                                                                e.lower(e.v("fetch")),
                                                                e.fld(e.v("opts"), "wasm"),
                                                            ),
                                                            e.lower(e.v("imports")),
                                                        ),
                                                    ),
                                                    "then",
                                                ),
                                                e.call(
                                                    e.lower(e.v("bind_call")),
                                                    e.tup(
                                                        e.lower(e.v("ready")),
                                                        e.mb.as_(
                                                            e.tup(),
                                                            e.lower(e.v("null_t")),
                                                        ),
                                                        e.v("opts"),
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
    mbody.append(
        e.call_m(
            e.v("m"),
            "export",
            e.rec(e.p("name", e.v("start_n")), e.p("as", e.s("start"))),
        )
    )
    mbody.append(
        e.let(
            "out",
            tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("main.js.frames.json"))))),
        )
    )
    mbody.append(e.ret(_dir(e, False)))
    top.append(
        e.func_impl(
            e.v("module_build_b"),
            _arg_t(e, e.p("host_module", e.mb.types_string())),
            e.option_type_some(e.mb.builtin("types", "dir")),
            # the js module's compile errors (the `start` function's) are thrown to the module's top level
            e.option_type_some(errs_t(e)),
            e.stage(e.mb.seq(mbody)),
        )
    )
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                e.p("main_fn", e.v("main_fn")),
                e.p("build", e.fld(e.v("build_b"), "func")),
                e.p("module_build", e.fld(e.v("module_build_b"), "func")),
            )
        )
    )
    return top
