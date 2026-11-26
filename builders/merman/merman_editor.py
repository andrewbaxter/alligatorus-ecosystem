"""merman_editor.atz: the `editor` marker merman opens as a pane, and the typed imports of merman's host, for an
editor on the llvm target (a browser app on wasm32, platform_browser.atz).

A module whose root export is an `editor` instance is an editor merman can run in a pane. The export declares the
editor: its `name` (what merman's menus call it), `input`, the file extensions it edits, and `output`, the export
types it views (each a type name and, optionally, the module defining the type; without one any module's type of
that name matches). Merman registers the files the user marks as editors (marking also has the language server build
them) and opens one in three ways, which decide what the editor's files and document are: the module's own editor
(the `editor` export of the module being looked at; its working directory is the module's directory), a registered
input editor (the pane edits one file of a declared extension, in that file's directory), or a registered output
editor (the pane views the export of another module, in that module's directory). The editor's `files` hold an ES
module `main.js` and the wasm `main.wasm` (and their debug maps), made by `build` from an llvm module's render
(platform_browser.atz's `module_build`, so the wasm reaches the DOM through webidl_llvm.atz's hooks) and the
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

from .. import target_builder
from ..llvm.kit import Kit

FILE = "merman_editor.atz"

MODULE = "merman"

# (name, parameter types, result type) (`pu8` is a pointer, an i32 on wasm32; a byte count is a `usize`, wasm32's u32)
IMPORTS = [
    ("fs_read", ["i32", "pointer_u8", "usize"], "void"),
    ("fs_write", ["i32", "pointer_u8", "usize", "pointer_u8", "usize"], "void"),
    ("log", ["pointer_u8", "usize"], "void"),
    ("doc_open", ["pointer_u8", "usize", "pointer_u8", "usize"], "void"),
    ("doc_edit", ["pointer_u8", "usize"], "void"),
]


# The render fields of what `build` takes: the llvm module's render (the rest is the declaration, `DECLARATION`).
RENDER_FIELDS = ["ir", "libraries", "meta", "frames"]

# The declaration fields of an `editor` and of what `build` takes.
DECLARATION = ["name", "input", "output"]


def output_type(builder):
    """The type of one `output` entry: an export type name and, optionally, the module defining the type."""
    return builder.record(
        builder.entry("name", builder.module_builder.types_string()),
        builder.entry(
            "source",
            builder.module_builder.call(builder.module_builder.types_option(), builder.module_builder.types_string()),
        ),
    )


def _declaration_type(builder, field):
    if field == "name":
        return builder.module_builder.types_string()
    if field == "input":
        return builder.list_type(builder.module_builder.types_string())
    return builder.list_type(output_type(builder))


def build_argument(builder, render, name, input=(), output=()):
    """What `build` takes for the render bound at `render`: `name`, the `input` extensions and the `output` export
    types, each `(name, source)` with `source` the defining module's file or None."""
    entries = []
    for type_name, source in output:
        entries.append(
            builder.record(
                builder.entry("name", builder.string(type_name)),
                builder.entry(
                    "source",
                    (
                        builder.option_none(builder.module_builder.types_string())
                        if source is None
                        else builder.option_some(builder.module_builder.types_string(), builder.string(source))
                    ),
                ),
            )
        )
    return builder.record(
        *[builder.entry(field, builder.field(render, field)) for field in RENDER_FIELDS],
        builder.entry("name", builder.string(name)),
        builder.entry("input", builder.string_list(*[builder.string(extension) for extension in input])),
        builder.entry("output", builder.list_new(output_type(builder), *entries)),
    )


def _render_field_type(builder, field):
    if field == "meta":
        return builder.list_type(builder.field(builder.use("llvm"), "metadata_type"))
    if field == "libraries":
        return builder.list_type(builder.module_builder.types_string())
    return builder.module_builder.types_string()


def module(builder):
    setup = []
    Kit(builder).bind(setup)
    entries = []
    for name, parameters, result_type in IMPORTS:
        parameter_types = []
        for parameter in parameters:
            parameter_types.append(builder.use("type_" + parameter))
        entries.append(
            builder.entry(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(*parameter_types)),
                        builder.entry("return_type", builder.use("type_" + result_type)),
                    ),
                ),
            )
        )
    # the host functions' types, a record an importer's dependencies can be typed by
    setup.append(builder.let("function_types", builder.record(*entries)))

    top = setup
    top.append(builder.let("web", builder.import_platform("web")))
    top.append(builder.let("definitions", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let("editor_object", builder.define_object(builder.use("definitions"), "editor")))
    top.append(
        builder.object_implementation(
            builder.use("editor_object"),
            builder.record(
                builder.entry("files", builder.module_builder.builtin("types", "dir")),
                *[builder.entry(field, _declaration_type(builder, field)) for field in DECLARATION],
            ),
        )
    )
    top.append(builder.let("build_function", builder.define_function(builder.use("definitions"), "build")))
    body = []
    body.append(
        builder.let(
            "files",
            builder.call(
                builder.lower(builder.field(builder.use("web"), "module_build")),
                builder.record(
                    *[builder.entry(field, builder.field(builder.use("arg"), field)) for field in RENDER_FIELDS],
                    builder.entry("host_module", builder.string(MODULE)),
                ),
            ),
        )
    )
    body.append(
        builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use("editor_object"), "new")),
                builder.record(
                    builder.entry("files", builder.use("files")),
                    *[builder.entry(field, builder.field(builder.use("arg"), field)) for field in DECLARATION],
                ),
            )
        )
    )
    top.append(
        builder.function_implementation(
            builder.use("build_function"),
            builder.record(
                *[builder.entry(field, _render_field_type(builder, field)) for field in RENDER_FIELDS],
                *[builder.entry(field, _declaration_type(builder, field)) for field in DECLARATION],
            ),
            builder.option_type_some(builder.field(builder.use("editor_object"), "type")),
            # a definition function: the web module it builds throws its compile errors to the module's top level
            builder.module_builder.option_some_type(target_builder.errors_type(builder)),
            builder.stage(builder.module_builder.sequence(body)),
        )
    )
    top.append(builder.finish(builder.use("definitions")))
    top.append(
        builder.return_(
            builder.record(
                builder.entry("module", builder.string(MODULE)),
                builder.entry("function_types", builder.use("function_types")),
                builder.entry("editor_type", builder.field(builder.use("editor_object"), "type")),
                builder.entry("build", builder.field(builder.use("build_function"), "func")),
            )
        )
    )
    return top
