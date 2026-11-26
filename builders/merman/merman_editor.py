"""merman-editor.atz: the `editor` marker merman opens as a pane, and the typed imports of merman's host, for an
editor on the llvm target (a browser app on wasm32, platform-browser.atz).

A module whose root export is an `editor` instance is an editor merman can run in a pane. The export declares the
editor: its `name` (what merman's menus call it), `input`, the file extensions it edits, and `output`, the export
types it views (each a type name and, optionally, the module defining the type; without one any module's type of
that name matches). Merman registers the editors among its roots (the modules the user marked for the language
server to build) and opens one in three ways, which decide what the editor's files and document are: the module's
own editor (the `editor` export of the module being looked at; its working directory is the module's directory), a
registered input editor (the pane edits one file of a declared extension, in that file's directory), or a registered
output editor (the pane views the export of another module, in that module's directory). The editor's `files` hold
an ES module `main.js` and the wasm `main.wasm` (and their debug maps), made by `build` from an llvm module's render
(platform-browser.atz's `module_build`, so the wasm reaches the DOM through webidl-llvm.atz's hooks) and the
declaration. The pane imports `main.js` and starts it with an element: the wasm's `_start(root)` gets an owned
handle of that element and builds the editor inside it; before the pane loads a new build (of the editor, or of the
export it views), and when it closes, it calls the wasm's `stop()`, after which the editor must have released
everything it holds outside `root` (listeners on other targets, animation frames, timers).

The imports below come from the module `merman` (pointers are byte offsets into the module's exported memory):
`fs_read(req, path)` and `fs_write(req, path, bytes)` take a file name in the working directory above (for an
output editor, `fs_read` takes a `/`-separated path within the viewed export instead, and `fs_write` fails: an
export is read only) and answer with `on_fs(req, status, ptr, len)` (status 0 ok, 1 failed, 2 no memory), the host
writing file bytes at what `alloc(len) -> ptr` returns first; `log(text)` writes to the console. File requests
complete by callback because every server round trip in the browser is asynchronous. After a write the host has the
language servers build what changed at once.

A document is a file the editor serializes itself, kept in the ide's undo history. `doc_open(name, key)` opens the
document: the file named `name` in the working directory, except for an input editor, whose document is the file
the pane was opened on whatever `name` it gives (the pane, not the editor, knows which file that is); the undo tag
is made of the editor's module and `key` (the editor's format version), and the contents arrive by
`on_doc(ptr, len)`. The editor exposes the document
through `doc_ptr() -> ptr` and `doc_len() -> len`, called in that order (`doc_ptr` takes the copy the host reads,
`doc_len` is its length); after `doc_edit(level)`, where `level` is whatever the editor
needs to undo or redo that change, the host records the level and reads the new contents from there. Undo and redo
hand a level back through `on_level(ptr, len, redo)`, after which the host reads the contents again. A change to
the file from outside arrives as another `on_doc`.
"""

from .. import target_mb as tm
from ..llvm.kit import Kit

FILE = "merman-editor.atz"

MODULE = "merman"

# (name, parameter types, result type) (`pu8` is a pointer, an i32 on wasm32; a byte count is a `usize`, wasm32's u32)
IMPORTS = [
    ("fs_read", ["i32", "pu8", "usize"], "void"),
    ("fs_write", ["i32", "pu8", "usize", "pu8", "usize"], "void"),
    ("log", ["pu8", "usize"], "void"),
    ("doc_open", ["pu8", "usize", "pu8", "usize"], "void"),
    ("doc_edit", ["pu8", "usize"], "void"),
]


# The render fields of what `build` takes: the llvm module's render (the rest is the declaration, `DECLARATION`).
RENDER_FIELDS = ["ir", "libs", "meta", "frames"]

# The declaration fields of an `editor` and of what `build` takes.
DECLARATION = ["name", "input", "output"]


def output_t(e):
    """The type of one `output` entry: an export type name and, optionally, the module defining the type."""
    return e.rec(
        e.p("name", e.mb.types_string()),
        e.p("source", e.mb.call(e.mb.types_option(), e.mb.types_string())),
    )


def _declaration_t(e, field):
    if field == "name":
        return e.mb.types_string()
    if field == "input":
        return e.list_type(e.mb.types_string())
    return e.list_type(output_t(e))


def build_arg(e, render, name, input=(), output=()):
    """What `build` takes for the render bound at `render`: `name`, the `input` extensions and the `output` export
    types, each `(name, source)` with `source` the defining module's file or None."""
    entries = []
    for type_name, source in output:
        entries.append(
            e.rec(
                e.p("name", e.s(type_name)),
                e.p(
                    "source",
                    e.opt_none(e.mb.types_string()) if source is None else e.opt_some(e.mb.types_string(), e.s(source)),
                ),
            )
        )
    return e.rec(
        *[e.p(f, e.fld(render, f)) for f in RENDER_FIELDS],
        e.p("name", e.s(name)),
        e.p("input", e.str_list(*[e.s(ext) for ext in input])),
        e.p("output", e.list_new(output_t(e), *entries)),
    )


def _render_field_t(e, field):
    if field == "meta":
        return e.list_type(e.fld(e.v("llvm"), "meta_t"))
    if field == "libs":
        return e.list_type(e.mb.types_string())
    return e.mb.types_string()


def module(e):
    setup = []
    Kit(e).bind(setup)
    entries = []
    for name, params, ret in IMPORTS:
        param_types = []
        for param in params:
            param_types.append(e.v("t_" + param))
        entries.append(
            e.p(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(e.p("params", e.tup(*param_types)), e.p("ret", e.v("t_" + ret))),
                ),
            )
        )
    # the host functions' types, a record an importer's dependencies can be typed by
    setup.append(e.let("fn_types", e.rec(*entries)))

    top = setup
    top.append(e.let("web", e.import_platform("web")))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("editor_o", e.def_object(e.v("d"), "editor")))
    top.append(
        e.object_impl(
            e.v("editor_o"),
            e.rec(
                e.p("files", e.mb.builtin("types", "dir")),
                *[e.p(f, _declaration_t(e, f)) for f in DECLARATION],
            ),
        )
    )
    top.append(e.let("build_b", e.def_func(e.v("d"), "build")))
    body = []
    body.append(
        e.let(
            "files",
            e.call(
                e.lower(e.fld(e.v("web"), "module_build")),
                e.rec(
                    *[e.p(f, e.fld(e.v("arg"), f)) for f in RENDER_FIELDS],
                    e.p("host_module", e.s(MODULE)),
                ),
            ),
        )
    )
    body.append(
        e.ret(
            e.call(
                e.lower(e.fld(e.v("editor_o"), "new")),
                e.rec(e.p("files", e.v("files")), *[e.p(f, e.fld(e.v("arg"), f)) for f in DECLARATION]),
            )
        )
    )
    top.append(
        e.func_impl(
            e.v("build_b"),
            e.rec(
                *[e.p(f, _render_field_t(e, f)) for f in RENDER_FIELDS],
                *[e.p(f, _declaration_t(e, f)) for f in DECLARATION],
            ),
            e.option_type_some(e.fld(e.v("editor_o"), "type")),
            # a definition function: the web module it builds throws its compile errors to the module's top level
            e.mb.opt_some_type(tm.errs_t(e)),
            e.stage(e.mb.seq(body)),
        )
    )
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                e.p("module", e.s(MODULE)),
                e.p("fn_types", e.v("fn_types")),
                e.p("editor_t", e.fld(e.v("editor_o"), "type")),
                e.p("build", e.fld(e.v("build_b"), "func")),
            )
        )
    )
    return top
