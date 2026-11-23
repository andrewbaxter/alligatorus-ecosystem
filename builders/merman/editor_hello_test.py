"""editor-hello-test.atz: an editor on the llvm target (a browser app on wasm32), on the raw protocol of
merman-editor.atz: `_start` puts a paragraph into the pane's element and opens the document `hello.txt`; an empty
document is edited to `edited` (an undo level), whose text the paragraph shows and which is written to `out.txt`; undo
and redo of that level swap the two texts; `stop` shows `stopped` and releases the handles (the root's and the
paragraph's, owned by the state the one global holds: a static block holding an option of the owned record, none again
after `stop`). The host reads the document's text from the module's memory at `doc_ptr()` for `doc_len()` bytes and
hands bytes in at what `alloc` returns (editor-mem.atz's `mem_alloc`: the protocol's raw-buffer boundary, the one
declared sys layer for it), each buffer the module's to free (`mem_free`): a level's at once (its bytes are not
read), the document's when the text changes or at `stop` (tests/merman/editor-hello-test.att)."""

from .. import target_mb as tm
from ..collections import record as record_lib
from ..editor import editor_mem
from ..llvm.kit import Kit
from ..root_mode import platform_let
from .merman_editor import FILE as EDITOR_FILE

EDITED = "edited"
HOST = ["doc_open", "doc_edit", "fs_write", "log"]
TEXTS = [
    ("s_p", "p"),
    ("s_hello", "hello"),
    ("s_doc", "hello.txt"),
    ("s_key", "1"),
    ("s_edited", EDITED),
    ("s_level", "L"),
    ("s_out", "out.txt"),
    ("s_fs", "fs done"),
    ("s_stopped", "stopped"),
]


def module(builder):
    top = []
    k = Kit(builder)
    k.bind(top)
    v = builder.use
    top.append(builder.let("m", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("editor", builder.import_local("editor", EDITOR_FILE)))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
    # the option of a hook's optional text argument
    top.append(
        builder.let(
            "opt_bytes", builder.call(builder.field(v("option"), "type"), builder.field(v("webidl"), "bytes_t"))
        )
    )
    for name, iface in [("root_h", "HTMLElement"), ("p_h", "Element")]:
        top.append(builder.let(name, builder.call(builder.field(v("webidl"), "handle"), builder.string(iface))))
    for bind, kind, iface, member in [
        ("h_owner", "get", "Node", "ownerDocument"),
        ("h_create", "op", "Document", "createElement"),
        ("h_append", "op", "Node", "appendChild"),
        ("h_text", "set", "Node", "textContent"),
    ]:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(v("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(iface)), builder.entry("member", builder.string(member))
                    ),
                ),
            )
        )
    types = {
        "void_t": ([], "t_void"),
        "alloc_t": (["t_usize"], "t_pu8"),
        "ret_ptr_t": ([], "t_pu8"),
        "ret_len_t": ([], "t_usize"),
        "doc_t": (["t_pu8", "t_usize"], "t_void"),
        "level_t": (["t_pu8", "t_usize", "t_i32"], "t_void"),
        "fs_t": (["t_i32", "t_i32", "t_pu8", "t_usize"], "t_void"),
    }
    for name, (params, ret) in types.items():
        top.append(builder.let(name, k.fn_t(params, ret)))
    # `_start` takes the pane's element owned.
    top.append(builder.let("t_root", builder.field(v("root_h"), "type")))
    top.append(builder.let("start_t", k.fn_t(["t_root"], "t_void")))
    for name in HOST:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(v("wasm32"), "import_fn"),
                    builder.record(
                        builder.entry("module", builder.field(v("editor"), "module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry("ty", builder.field(builder.field(v("editor"), "fn_types"), name)),
                    ),
                ),
            )
        )
    for name, text in TEXTS:
        k.text(top, name, text)
    # the cells: the document's text (pointer and length) and the host's buffer the module owns (the delivered
    # document the text is, else null: freed when the text changes and at stop)
    top.append(builder.let("t_cells", k.struct_t("cells", [("doc", "t_pu8"), ("len", "t_usize"), ("held", "t_pu8")])))
    k.global_(top, "cells", "t_cells")
    # the state: the root's and the paragraph's handles, owned; the global holds an option of it
    top.append(
        builder.let(
            "st_r",
            builder.call(
                builder.field(v("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("root", v("t_root")), builder.entry("para", builder.field(v("p_h"), "type"))
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("st_new", builder.field(v("st_r"), "new")))
    top.append(
        builder.let("st_opt", builder.call(builder.field(v("option"), "type"), builder.field(v("st_r"), "type")))
    )
    top.append(
        builder.let(
            "keep_s",
            builder.call(k.llvm("record"), builder.record(builder.entry("st", builder.field(v("st_opt"), "type")))),
        )
    )
    top.append(
        builder.let("keep_raw", builder.field(builder.call(builder.field(v("record"), "over"), v("keep_s")), "raw"))
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                k.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("keep")), builder.entry("ty", v("keep_s"))),
            ),
        )
    )

    def cell(name):
        return k.fld(k.gptr("cells"), name)

    def kept():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(k.gptr("keep"), k.lo("keep_raw")), "st")

    def length(text):
        return k.num(len(text.encode()), "t_usize")

    def show(ptr, len_):
        """Sets the paragraph's text to the `len_` bytes at `ptr` (the state is set by `_start`; none traps)."""
        return builder.match_of(
            kept(),
            "st",
            None,
            builder.entry(
                "some", k.call("h_text", builder.field(v("st"), "para"), k.some("opt_bytes", builder.tuple(ptr, len_)))
            ),
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
        )

    start = builder.sequence(
        builder.let("root", builder.call(builder.field(v("r"), "move"), builder.tuple())),
        # the root's document (nullable in the spec: an attached element has one; none traps)
        builder.match_of(
            k.call("h_owner", v("root")),
            "doc",
            None,
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let(
                        "para", k.call("h_create", v("doc"), k.cstr("s_p"), builder.number(1), k.none("opt_bytes"))
                    ),
                    k.call(
                        "h_text",
                        v("para"),
                        k.some("opt_bytes", builder.tuple(k.cstr("s_hello"), builder.number(len("hello")))),
                    ),
                    k.call("h_append", v("root"), v("para")),
                    builder.let(
                        "st",
                        builder.call(
                            k.lo("st_new"),
                            builder.record(
                                builder.entry("root", builder.call(builder.field(v("root"), "move"), builder.tuple())),
                                builder.entry("para", builder.call(builder.field(v("para"), "move"), builder.tuple())),
                            ),
                        ),
                    ),
                    k.set(
                        kept(),
                        builder.call(
                            k.lof("st_opt", "some"), builder.call(builder.field(v("st"), "move"), builder.tuple())
                        ),
                    ),
                ),
            ),
        ),
        k.call("doc_open", k.cstr("s_doc"), length("hello.txt"), k.cstr("s_key"), length("1")),
    )

    def release():
        """Frees the held host buffer (none: null, free does nothing)."""
        return builder.sequence(k.lib("mem", "mem_free", cell("held")), k.set(cell("held"), k.null("t_pu8")))

    on_doc = builder.sequence(
        release(),
        k.set(cell("held"), v("ptr")),
        k.set(cell("doc"), v("ptr")),
        k.set(cell("len"), v("len")),
        k.if_(
            k.eq(v("len"), builder.number(0)),
            k.set(cell("doc"), k.cstr("s_edited")),
            k.set(cell("len"), length(EDITED)),
            k.call("doc_edit", k.cstr("s_level"), length("L")),
        ),
        show(cell("doc"), cell("len")),
        k.call("fs_write", k.num(7, "t_i32"), k.cstr("s_out"), length("out.txt"), cell("doc"), cell("len")),
    )
    # the level's bytes are not read: freed at once
    on_level = builder.sequence(
        k.lib("mem", "mem_free", v("ptr")),
        release(),
        k.set(cell("doc"), k.cstr("s_edited")),
        k.set(cell("len"), builder.if_else(k.eq(v("redo"), builder.number(0)), k.num(0, "t_usize"), length(EDITED))),
        show(cell("doc"), cell("len")),
    )
    stop = builder.sequence(
        show(k.cstr("s_stopped"), length("stopped")),
        # assigning none drops the state: the handles are released
        k.set(kept(), builder.call(k.lof("st_opt", "none"), builder.tuple())),
        release(),
    )
    exports = [
        ("stop", [], "void_t", stop),
        ("alloc", ["n"], "alloc_t", builder.return_(k.lib("mem", "mem_alloc", v("n")))),
        ("doc_ptr", [], "ret_ptr_t", builder.return_(cell("doc"))),
        ("doc_len", [], "ret_len_t", builder.return_(cell("len"))),
        ("on_doc", ["ptr", "len"], "doc_t", on_doc),
        ("on_level", ["ptr", "len", "redo"], "level_t", on_level),
        ("on_fs", ["req", "status", "ptr", "len"], "fs_t", k.call("log", k.cstr("s_fs"), length("fs done"))),
    ]
    # the entry point `_start` (the platform's `main_fn`), then the exports
    top.append(
        builder.call(
            builder.field(v("platform"), "main_fn"),
            builder.record(
                builder.entry("mod", v("m")),
                builder.entry("params", builder.tuple(builder.string("r"))),
                builder.entry("ty", v("start_t")),
                builder.entry("body", builder.stage(builder.sequence(start))),
            ),
        )
    )
    for name, params, ty_, body_ in exports:
        fields = tm.function_definition_fields(builder, v("m"), name, params, v(ty_), builder.sequence(body_))
        top.append(builder.call(builder.field(v("wasm32"), "export_host_fn"), builder.record(*fields)))
    top.append(
        builder.return_(
            builder.call(
                builder.field(v("editor"), "build"),
                tm.module_must(builder, builder.call_method_no_argument(v("m"), "render")),
            )
        )
    )
    return top
