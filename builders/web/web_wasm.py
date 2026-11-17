"""web-wasm.atz / web-llvm.atz: `build` packages a wat module (web-wasm.atz: the rendered text, `{wat, meta,
frames}`) or an llvm module rendered for the wasm32-browser configuration (web-llvm.atz: the render, `{ir, libs,
meta, frames}`) as a browser app dir: index.html, main.js, main.wasm, and their debug maps (main.js.map over
main.js.frames.json, main.wasm.map over frames.json, the module's frames). `module_build` packages it as an ES module
instead (no index.html): main.js exports `start({root, host, wasm})`, which gives the imports of the wasm module's
`host_module` from `host.imports`, instantiates the wasm at the URL `wasm`, calls `host.attach(instance)` and then
`_start(root)` with an owned handle of the element `root`.

The wat text is assembled by binaryen's `wasm-as`, whose map comes from the text's annotations. The llvm IR is
compiled and linked by the configuration's driver (wasi-libc's reactor: the loader calls `_initialize` before
anything else) with its DWARF line table, whose lines are frame indices plus one; `WASM_MAP` turns that table into
the map (a segment per row at the row's offset in the module: the code section's payload offset plus the row's
address; a row of another file, of line 0 or ending a sequence ends a range), then strips the DWARF and names the map
in the module's `sourceMappingURL` section, as wasm-as does. Needs llvm-readobj, llvm-dwarfdump, llvm-objcopy and awk
on PATH.
"""

from .. import target_mb as tm
from ..target_mb import WASM

from . import webidl_wasm
from .webidl_js import h_members, jsc
from ..target_mb import errs_t, module_must, p_, ty

HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"></head>
<body><script src="main.js"></script></body>
</html>
"""


# What the browser module exports beside the memory: the function table's name (a wat module exports it as `table`,
# wasm-ld as `__indirect_function_table`).
TABLE = {"wasm": "table", "llvm": "__indirect_function_table"}

# The llvm module's build (`sh -c`, its arguments the driver, the driver's arguments and the libraries): app.ll
# compiled and linked into linked.wasm, the line table of frames.json read into main.wasm.map, main.wasm the module
# without its DWARF and with the map's URL.
WASM_MAP = r"""set -eu
cc="$1"
shift
"$cc" -O2 "$@" app.ll -o linked.wasm
off="$(llvm-readobj --sections linked.wasm | awk '/Type: CODE/ { code = 1 } code && /Offset:/ { print $2; exit }')"
llvm-dwarfdump --debug-line linked.wasm | awk -v off="$off" '
function hex(s,    i, n) {
    n = 0
    s = tolower(substr(s, 3))
    for (i = 1; i <= length(s); i++) n = n * 16 + index("0123456789abcdef", substr(s, i, 1)) - 1
    return n
}
/^debug_line\[/ { split("", names); fi = -1 }
/^file_names\[/ { fi = $0; sub(/^file_names\[ */, "", fi); sub(/\].*/, "", fi) }
/^ +name: "/ && fi != -1 { n = $0; sub(/^ +name: "/, "", n); sub(/"$/, "", n); names[fi] = n; fi = -1 }
/^0x[0-9a-f]+ / {
    a = off + hex($1)
    if ($0 ~ / end_sequence/ || $2 == 0 || names[$4] != "frames.json") at[a] = -1
    else at[a] = $2 - 1
}
END { for (a in at) print a, at[a] }
' | sort -n -k1,1 | awk '
BEGIN { B = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"; pc = 0; pl = 0; out = "" }
function vlq(v,    s, d) {
    v = v < 0 ? -2 * v + 1 : 2 * v
    s = ""
    do { d = v % 32; v = int(v / 32); if (v > 0) d += 32; s = s substr(B, d + 1, 1) } while (v > 0)
    return s
}
{
    seg = vlq($1 - pc)
    pc = $1
    if ($2 >= 0) { seg = seg "A" vlq($2 - pl) "A"; pl = $2 }
    out = out (NR > 1 ? "," : "") seg
}
END { printf "{\"version\":3,\"sources\":[\"frames.json\"],\"names\":[],\"mappings\":\"%s\"}\n", out }
' > main.wasm.map
printf '\015main.wasm.map' > url.bin
llvm-objcopy --strip-debug --add-section=sourceMappingURL=url.bin linked.wasm main.wasm
"""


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


def _declare(e, kind, body, start_params):
    """The browser API the loader uses, declared: `fetch`, `WebAssembly.instantiateStreaming` and what its promise
    yields (the instance, the runtime's type, and its exports the loader uses, declared here on the runtime's exports
    type: `_start`, the function table, and the reactor's `_initialize` for an llvm module), and the imports
    object."""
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
            [(TABLE[kind], e.lower(e.fld(e.v("js"), "any")))],
            [("_start", _jfn(e, start_params, void))]
            + ([] if kind == WASM else [("_initialize", _jfn(e, [], void))]),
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


def _exec_files(e, body, kind):
    """Runs the assembler (wat) or the driver and `WASM_MAP` (llvm) over `arg` into `r`, the run whose dir holds
    main.wasm and main.wasm.map."""
    if kind == WASM:
        # binaryen's assembler: it turns the text's `;;@` annotations into the source map. The features are the ones
        # the wat target emits (`-all` would also enable proposals browsers reject).
        command = e.s("wasm-as")
        args = e.str_list(
            e.s("main.wat"),
            e.s("--enable-bulk-memory"),
            e.s("--enable-multivalue"),
            e.s("--enable-sign-ext"),
            e.s("--enable-mutable-globals"),
            e.s("--enable-nontrapping-float-to-int"),
            e.s("-o"),
            e.s("main.wasm"),
            e.s("--source-map"),
            e.s("main.wasm.map"),
            e.s("--source-map-url"),
            e.s("main.wasm.map"),
        )
        source = e.p("main.wat", e.call(e.mb.eval_str_utf8(), e.fld(e.v("arg"), "wat")))
    else:
        config = e.lower(e.fld(e.v("target"), "config"))
        body.append(e.let("args", e.str_list(e.s("-c"), e.s(WASM_MAP), e.s("sh"), e.fld(config, "cc"))))
        body.append(e.foreach(e.fld(config, "cc_args"), "ca", tm.push(e, e.v("args"), e.v("ca"))))
        body.append(
            e.foreach(e.fld(e.v("arg"), "libs"), "l", tm.push(e, e.v("args"), e.cat(e.s("-l"), e.v("l"))))
        )
        command = e.s("sh")
        args = e.v("args")
        source = e.p("app.ll", e.call(e.mb.eval_str_utf8(), e.fld(e.v("arg"), "ir")))
    body.append(
        e.let(
            "r",
            e.call(
                e.mb.builtin("exec"),
                e.rec(
                    e.p("command", command),
                    e.p("args", args),
                    e.p("env", e.map_new(e.mb.types_string(), e.mb.types_string())),
                    e.p("files", e.map_new(e.mb.types_string(), _bytes_t(e), source)),
                    e.p("success_codes", e.opt_none(e.list_type(e.mb.types_int()))),
                ),
            ),
        )
    )


def _assemble(e, kind, body):
    """Assembles the module (`arg`) into `wasm_bytes` and its map `wasm_map`."""
    _exec_files(e, body, kind)
    for var, name in [("wasm_bytes", "main.wasm"), ("wasm_map", "main.wasm.map")]:
        body.append(e.let(var + "_f", e.call_m(e.call_m0(e.v("r"), "dir"), "open", e.s(name))))
        body.append(
            e.let(
                var,
                e.call_m(
                    e.v(var + "_f"),
                    "read",
                    e.rec(
                        e.p("offset", e.int_of(0)),
                        e.p("len", e.fld(e.v(var + "_f"), "len")),
                    ),
                ),
            )
        )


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


def _glue(e, kind, body):
    """The module variable `imports` holding the glue of every `webidl` import the wasm module's meta names, each
    a function `define` makes, stored under the import's name."""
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
    on_import = e.if_only(e.eq(p_(e, "module"), e.s(webidl_wasm.MODULE)), assign)
    # (an llvm module's other dependencies, its externs and libraries, are the driver's)
    others = [] if kind == WASM else [e.p("extern", e.seq()), e.p("lib", e.seq())]
    on_dep = e.match_of(e.call_m0(e.fld(e.v("mk"), "dep"), "k"), "p", None, e.p("import", on_import), *others)
    # every import's glue is stored before any failure leaves: the errors of all of them are thrown together
    body.append(tm.gather_let(e, "__gic"))
    body.append(
        e.foreach(
            e.fld(e.v("arg"), "meta"),
            "m0",
            e.match_of(
                e.call_m0(e.v("m0"), "k"),
                "mk",
                None,
                e.p("dep", on_dep),
                e.p("other", e.seq()),
            ),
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
        e.p("main.wasm.map", e.v("wasm_map")),
        e.p("frames.json", e.call(e.mb.eval_str_utf8(), e.fld(e.v("arg"), "frames"))),
    ]
    return e.call(e.mb.builtin("dir"), e.map_new(e.mb.types_string(), _bytes_t(e), *entries))


def _ready(e, kind, name, params, ptys, before, start_arg):
    """The function run once the wasm module is instantiated (`r`, the instantiated source): the runtime's
    `instance` and `table` set, an llvm module's `_initialize` (the reactor's constructors), `before` (statements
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
                        e.mb.set(e.lower(e.fld(e.v("rt"), "table")), e.fld(instance, "exports", TABLE[kind])),
                        *([] if kind == WASM else [e.call(e.fld(instance, "exports", "_initialize"), e.tup())]),
                        *before,
                        e.call(e.fld(instance, "exports", "_start"), start_arg),
                    )
                ),
            ),
        ),
    )


def _arg_t(e, kind, *extra):
    """What `build` takes: the wat text with the module's meta and frames, or the llvm module's render."""
    if kind == WASM:
        fields = [
            e.p("wat", e.mb.types_string()),
            e.p("meta", e.list_type(e.fld(e.v("target"), "meta_t"))),
            e.p("frames", e.mb.types_string()),
        ]
    else:
        fields = [
            e.p("ir", e.mb.types_string()),
            e.p("libs", e.list_type(e.mb.types_string())),
            e.p("meta", e.list_type(e.fld(e.v("target"), "meta_t"))),
            e.p("frames", e.mb.types_string()),
        ]
    return e.rec(*fields, *extra)


def module(e, kind):
    top = []
    top.append(e.let("js", e.import_local("js", "js-es2020.atz")))
    if kind == WASM:
        top.append(e.let("target", e.import_local("wasm", "wat-2.0.atz")))
    else:
        top.append(e.let("target", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-js.atz")))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("build_b", e.def_func(e.v("d"), "build")))
    body = []
    _module(e, body)
    _declare(e, kind, body, [])
    _assemble(e, kind, body)
    _glue(e, kind, body)
    body.append(e.let("ready", _ready(e, kind, "ready", ["r"], [], [], e.tup())))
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
            _arg_t(e, kind),
            e.option_type_some(e.mb.builtin("types", "dir")),
            # a definition function: the js module's compile errors are thrown to the module's top level
            e.option_type_some(errs_t(e)),
            e.stage(e.mb.seq(body)),
        )
    )
    top.append(e.let("module_build_b", e.def_func(e.v("d"), "module_build")))
    mbody = []
    _module(e, mbody)
    _declare(e, kind, mbody, [e.lower(e.fld(e.v("js"), "number"))])
    _assemble(e, kind, mbody)
    _glue(e, kind, mbody)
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
                kind,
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
            _arg_t(e, kind, e.p("host_module", e.mb.types_string())),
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
                e.p("build", e.fld(e.v("build_b"), "func")),
                e.p("module_build", e.fld(e.v("module_build_b"), "func")),
            )
        )
    )
    return top
