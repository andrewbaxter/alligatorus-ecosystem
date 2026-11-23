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
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("m", builder.call(kit.llvm("new"), builder.tuple())))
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
            "opt_bytes", builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_t"))
        )
    )
    for name, interface in [("root_h", "HTMLElement"), ("p_h", "Element")]:
        top.append(builder.let(name, builder.call(builder.field(use("webidl"), "handle"), builder.string(interface))))
    for binding, kind, interface, member in [
        ("h_owner", "get", "Node", "ownerDocument"),
        ("h_create", "op", "Document", "createElement"),
        ("h_append", "op", "Node", "appendChild"),
        ("h_text", "set", "Node", "textContent"),
    ]:
        top.append(
            builder.let(
                binding,
                builder.call(
                    builder.field(use("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(interface)),
                        builder.entry("member", builder.string(member)),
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
    for name, (parameters, result) in types.items():
        top.append(builder.let(name, kit.fn_t(parameters, result)))
    # `_start` takes the pane's element owned.
    top.append(builder.let("t_root", builder.field(use("root_h"), "type")))
    top.append(builder.let("start_t", kit.fn_t(["t_root"], "t_void")))
    for name in HOST:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(use("wasm32"), "import_fn"),
                    builder.record(
                        builder.entry("module", builder.field(use("editor"), "module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry("ty", builder.field(builder.field(use("editor"), "fn_types"), name)),
                    ),
                ),
            )
        )
    for name, text in TEXTS:
        kit.text(top, name, text)
    # the cells: the document's text (pointer and length) and the host's buffer the module owns (the delivered
    # document the text is, else null: freed when the text changes and at stop)
    top.append(builder.let("t_cells", kit.struct_t("cells", [("doc", "t_pu8"), ("len", "t_usize"), ("held", "t_pu8")])))
    kit.global_(top, "cells", "t_cells")
    # the state: the root's and the paragraph's handles, owned; the global holds an option of it
    top.append(
        builder.let(
            "st_r",
            builder.call(
                builder.field(use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("root", use("t_root")),
                            builder.entry("para", builder.field(use("p_h"), "type")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("st_new", builder.field(use("st_r"), "new")))
    top.append(
        builder.let("st_opt", builder.call(builder.field(use("option"), "type"), builder.field(use("st_r"), "type")))
    )
    top.append(
        builder.let(
            "keep_s",
            builder.call(kit.llvm("record"), builder.record(builder.entry("st", builder.field(use("st_opt"), "type")))),
        )
    )
    top.append(
        builder.let("keep_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("keep_s")), "raw"))
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                kit.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("keep")), builder.entry("ty", use("keep_s"))),
            ),
        )
    )

    def cell(name):
        return kit.fld(kit.gptr("cells"), name)

    def kept():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(kit.gptr("keep"), kit.lo("keep_raw")), "st")

    def length(text):
        return kit.num(len(text.encode()), "t_usize")

    def show(pointer, byte_count):
        """Sets the paragraph's text to the `len_` bytes at `ptr` (the state is set by `_start`; none traps)."""
        return builder.match_of(
            kept(),
            "st",
            None,
            builder.entry(
                "some",
                kit.call(
                    "h_text",
                    builder.field(use("st"), "para"),
                    kit.some("opt_bytes", builder.tuple(pointer, byte_count)),
                ),
            ),
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
        )

    start = builder.sequence(
        builder.let("root", builder.call(builder.field(use("r"), "move"), builder.tuple())),
        # the root's document (nullable in the spec: an attached element has one; none traps)
        builder.match_of(
            kit.call("h_owner", use("root")),
            "doc",
            None,
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let(
                        "para",
                        kit.call("h_create", use("doc"), kit.cstr("s_p"), builder.number(1), kit.none("opt_bytes")),
                    ),
                    kit.call(
                        "h_text",
                        use("para"),
                        kit.some("opt_bytes", builder.tuple(kit.cstr("s_hello"), builder.number(len("hello")))),
                    ),
                    kit.call("h_append", use("root"), use("para")),
                    builder.let(
                        "st",
                        builder.call(
                            kit.lo("st_new"),
                            builder.record(
                                builder.entry(
                                    "root", builder.call(builder.field(use("root"), "move"), builder.tuple())
                                ),
                                builder.entry(
                                    "para", builder.call(builder.field(use("para"), "move"), builder.tuple())
                                ),
                            ),
                        ),
                    ),
                    kit.set(
                        kept(),
                        builder.call(
                            kit.lof("st_opt", "some"), builder.call(builder.field(use("st"), "move"), builder.tuple())
                        ),
                    ),
                ),
            ),
        ),
        kit.call("doc_open", kit.cstr("s_doc"), length("hello.txt"), kit.cstr("s_key"), length("1")),
    )

    def release():
        """Frees the held host buffer (none: null, free does nothing)."""
        return builder.sequence(kit.lib("mem", "mem_free", cell("held")), kit.set(cell("held"), kit.null("t_pu8")))

    on_doc = builder.sequence(
        release(),
        kit.set(cell("held"), use("ptr")),
        kit.set(cell("doc"), use("ptr")),
        kit.set(cell("len"), use("len")),
        kit.if_(
            kit.eq(use("len"), builder.number(0)),
            kit.set(cell("doc"), kit.cstr("s_edited")),
            kit.set(cell("len"), length(EDITED)),
            kit.call("doc_edit", kit.cstr("s_level"), length("L")),
        ),
        show(cell("doc"), cell("len")),
        kit.call("fs_write", kit.num(7, "t_i32"), kit.cstr("s_out"), length("out.txt"), cell("doc"), cell("len")),
    )
    # the level's bytes are not read: freed at once
    on_level = builder.sequence(
        kit.lib("mem", "mem_free", use("ptr")),
        release(),
        kit.set(cell("doc"), kit.cstr("s_edited")),
        kit.set(
            cell("len"), builder.if_else(kit.eq(use("redo"), builder.number(0)), kit.num(0, "t_usize"), length(EDITED))
        ),
        show(cell("doc"), cell("len")),
    )
    stop = builder.sequence(
        show(kit.cstr("s_stopped"), length("stopped")),
        # assigning none drops the state: the handles are released
        kit.set(kept(), builder.call(kit.lof("st_opt", "none"), builder.tuple())),
        release(),
    )
    exports = [
        ("stop", [], "void_t", stop),
        ("alloc", ["n"], "alloc_t", builder.return_(kit.lib("mem", "mem_alloc", use("n")))),
        ("doc_ptr", [], "ret_ptr_t", builder.return_(cell("doc"))),
        ("doc_len", [], "ret_len_t", builder.return_(cell("len"))),
        ("on_doc", ["ptr", "len"], "doc_t", on_doc),
        ("on_level", ["ptr", "len", "redo"], "level_t", on_level),
        ("on_fs", ["req", "status", "ptr", "len"], "fs_t", kit.call("log", kit.cstr("s_fs"), length("fs done"))),
    ]
    # the entry point `_start` (the platform's `main_fn`), then the exports
    top.append(
        builder.call(
            builder.field(use("platform"), "main_fn"),
            builder.record(
                builder.entry("mod", use("m")),
                builder.entry("params", builder.tuple(builder.string("r"))),
                builder.entry("ty", use("start_t")),
                builder.entry("body", builder.stage(builder.sequence(start))),
            ),
        )
    )
    for name, parameters, type_name, body_ in exports:
        fields = tm.function_definition_fields(
            builder, use("m"), name, parameters, use(type_name), builder.sequence(body_)
        )
        top.append(builder.call(builder.field(use("wasm32"), "export_host_fn"), builder.record(*fields)))
    top.append(
        builder.return_(
            builder.call(
                builder.field(use("editor"), "build"),
                tm.module_must(builder, builder.call_method_no_argument(use("m"), "render")),
            )
        )
    )
    return top
