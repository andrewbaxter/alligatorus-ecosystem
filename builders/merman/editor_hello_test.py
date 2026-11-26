"""editor_hello_test.atz: an editor on the llvm target (a browser app on wasm32), on the raw protocol of
merman_editor.atz: `_start` puts a paragraph into the pane's element and opens the document `hello.txt`; an empty
document is edited to `edited` (an undo level), whose text the paragraph shows and which is written to `out.txt`; undo
and redo of that level swap the two texts; `stop` shows `stopped` and releases the handles (the root's and the
paragraph's, owned by the state the one global holds: a static block holding an option of the owned record, none again
after `stop`). The host reads the document's text from the module's memory at `doc_ptr()` for `doc_len()` bytes and
hands bytes in at what `alloc` returns (editor_memory.atz's `memory_allocate`: the protocol's raw-buffer boundary, the
one declared sys layer for it), each buffer the module's to free (`memory_free`): a level's at once (its bytes are not
read), the document's when the text changes or at `stop` (tests/merman/editor_hello_test.att)."""

from .. import target_builder
from ..collections import record as record_lib
from ..editor import editor_memory
from ..llvm.kit import Kit
from ..root_mode import platform_let
from .merman_editor import FILE as EDITOR_FILE, build_argument

EDITED = "edited"
HOST = ["doc_open", "doc_edit", "fs_write", "log"]
TEXTS = [
    ("text_p", "p"),
    ("text_hello", "hello"),
    ("text_document_name", "hello.txt"),
    ("text_document_key", "1"),
    ("text_edited", EDITED),
    ("text_level", "L"),
    ("text_output_path", "out.txt"),
    ("text_file_done", "fs done"),
    ("text_stopped", "stopped"),
]


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("editor", builder.import_local("editor", EDITOR_FILE)))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl_llvm.atz")))
    top.append(builder.let("memory", builder.import_local("memory", editor_memory.FILE)))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
    # the option of a hook's optional text argument
    top.append(
        builder.let(
            "option_bytes",
            builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_type")),
        )
    )
    for name, interface in [("root_handle_definition", "HTMLElement"), ("paragraph_handle_definition", "Element")]:
        top.append(builder.let(name, builder.call(builder.field(use("webidl"), "handle"), builder.string(interface))))
    for binding, kind, interface, member in [
        ("host_owner_document", "get", "Node", "ownerDocument"),
        ("host_create_element", "op", "Document", "createElement"),
        ("host_append_child", "op", "Node", "appendChild"),
        ("host_set_text_content", "set", "Node", "textContent"),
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
        "function_void_type": ([], "type_void"),
        "function_allocate_type": (["type_usize"], "type_pointer_u8"),
        "function_return_pointer_type": ([], "type_pointer_u8"),
        "function_return_length_type": ([], "type_usize"),
        "function_document_type": (["type_pointer_u8", "type_usize"], "type_void"),
        "function_level_type": (["type_pointer_u8", "type_usize", "type_i32"], "type_void"),
        "function_file_type": (["type_i32", "type_i32", "type_pointer_u8", "type_usize"], "type_void"),
    }
    for name, (parameters, result) in types.items():
        top.append(builder.let(name, kit.function_type(parameters, result)))
    # `_start` takes the pane's element owned.
    top.append(builder.let("root_type", builder.field(use("root_handle_definition"), "type")))
    top.append(builder.let("function_start_type", kit.function_type(["root_type"], "type_void")))
    for name in HOST:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(use("wasm32"), "import_function"),
                    builder.record(
                        builder.entry("module", builder.field(use("editor"), "module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry("type", builder.field(builder.field(use("editor"), "function_types"), name)),
                    ),
                ),
            )
        )
    for name, text in TEXTS:
        kit.text(top, name, text)
    # the cells: the document's text (pointer and length) and the host's buffer the module owns (the delivered
    # document the text is, else null: freed when the text changes and at stop)
    top.append(
        builder.let(
            "cells_type",
            kit.struct_type(
                "cells", [("document", "type_pointer_u8"), ("length", "type_usize"), ("held", "type_pointer_u8")]
            ),
        )
    )
    kit.global_zeroed(top, "cells", "cells_type")
    # the state: the root's and the paragraph's handles, owned; the global holds an option of it
    top.append(
        builder.let(
            "state_definition",
            builder.call(
                builder.field(use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("root", use("root_type")),
                            builder.entry("paragraph", builder.field(use("paragraph_handle_definition"), "type")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("state_new", builder.field(use("state_definition"), "new")))
    top.append(
        builder.let(
            "state_option",
            builder.call(builder.field(use("option"), "type"), builder.field(use("state_definition"), "type")),
        )
    )
    top.append(
        builder.let(
            "keep_struct",
            builder.call(
                kit.llvm("record"), builder.record(builder.entry("state", builder.field(use("state_option"), "type")))
            ),
        )
    )
    top.append(
        builder.let(
            "keep_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("keep_struct")), "raw")
        )
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                kit.llvm("allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("keep")), builder.entry("type", use("keep_struct"))
                ),
            ),
        )
    )

    def cell(name):
        return kit.field(kit.global_pointer("cells"), name)

    def kept():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(kit.global_pointer("keep"), kit.lower_use("keep_raw")), "state")

    def length(text):
        return kit.number(len(text.encode()), "type_usize")

    def show(pointer, byte_count):
        """Sets the paragraph's text to the `byte_count` bytes at `pointer` (the state is set by `_start`; none
        traps)."""
        return builder.match_of(
            kept(),
            "state",
            None,
            builder.entry(
                "some",
                kit.call(
                    "host_set_text_content",
                    builder.field(use("state"), "paragraph"),
                    kit.some("option_bytes", builder.tuple(pointer, byte_count)),
                ),
            ),
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
        )

    start = builder.sequence(
        builder.let("root", builder.call(builder.field(use("root_handle"), "move"), builder.tuple())),
        # the root's document (nullable in the spec: an attached element has one; none traps)
        builder.match_of(
            kit.call("host_owner_document", use("root")),
            "document",
            None,
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let(
                        "paragraph",
                        kit.call(
                            "host_create_element",
                            use("document"),
                            kit.c_string("text_p"),
                            builder.number(1),
                            kit.none("option_bytes"),
                        ),
                    ),
                    kit.call(
                        "host_set_text_content",
                        use("paragraph"),
                        kit.some(
                            "option_bytes", builder.tuple(kit.c_string("text_hello"), builder.number(len("hello")))
                        ),
                    ),
                    kit.call("host_append_child", use("root"), use("paragraph")),
                    builder.let(
                        "state",
                        builder.call(
                            kit.lower_use("state_new"),
                            builder.record(
                                builder.entry(
                                    "root", builder.call(builder.field(use("root"), "move"), builder.tuple())
                                ),
                                builder.entry(
                                    "paragraph", builder.call(builder.field(use("paragraph"), "move"), builder.tuple())
                                ),
                            ),
                        ),
                    ),
                    kit.set(
                        kept(),
                        builder.call(
                            kit.lower_field("state_option", "some"),
                            builder.call(builder.field(use("state"), "move"), builder.tuple()),
                        ),
                    ),
                ),
            ),
        ),
        kit.call(
            "doc_open",
            kit.c_string("text_document_name"),
            length("hello.txt"),
            kit.c_string("text_document_key"),
            length("1"),
        ),
    )

    def release():
        """Frees the held host buffer (none: null, free does nothing)."""
        return builder.sequence(
            kit.library_call("memory", "memory_free", cell("held")), kit.set(cell("held"), kit.null("type_pointer_u8"))
        )

    on_doc = builder.sequence(
        release(),
        kit.set(cell("held"), use("pointer")),
        kit.set(cell("document"), use("pointer")),
        kit.set(cell("length"), use("length")),
        kit.if_(
            kit.equal(use("length"), builder.number(0)),
            kit.set(cell("document"), kit.c_string("text_edited")),
            kit.set(cell("length"), length(EDITED)),
            kit.call("doc_edit", kit.c_string("text_level"), length("L")),
        ),
        show(cell("document"), cell("length")),
        kit.call(
            "fs_write",
            kit.number(7, "type_i32"),
            kit.c_string("text_output_path"),
            length("out.txt"),
            cell("document"),
            cell("length"),
        ),
    )
    # the level's bytes are not read: freed at once
    on_level = builder.sequence(
        kit.library_call("memory", "memory_free", use("pointer")),
        release(),
        kit.set(cell("document"), kit.c_string("text_edited")),
        kit.set(
            cell("length"),
            builder.if_else(kit.equal(use("redo"), builder.number(0)), kit.number(0, "type_usize"), length(EDITED)),
        ),
        show(cell("document"), cell("length")),
    )
    stop = builder.sequence(
        show(kit.c_string("text_stopped"), length("stopped")),
        # assigning none drops the state: the handles are released
        kit.set(kept(), builder.call(kit.lower_field("state_option", "none"), builder.tuple())),
        release(),
    )
    exports = [
        ("stop", [], "function_void_type", stop),
        (
            "alloc",
            ["size"],
            "function_allocate_type",
            builder.return_(kit.library_call("memory", "memory_allocate", use("size"))),
        ),
        ("doc_ptr", [], "function_return_pointer_type", builder.return_(cell("document"))),
        ("doc_len", [], "function_return_length_type", builder.return_(cell("length"))),
        ("on_doc", ["pointer", "length"], "function_document_type", on_doc),
        ("on_level", ["pointer", "length", "redo"], "function_level_type", on_level),
        (
            "on_fs",
            ["request", "status", "pointer", "length"],
            "function_file_type",
            kit.call("log", kit.c_string("text_file_done"), length("fs done")),
        ),
    ]
    # the entry point `_start` (the platform's `main_function`), then the exports
    top.append(
        builder.call(
            builder.field(use("platform"), "main_function"),
            builder.record(
                builder.entry("module", use("llvm_module")),
                builder.entry("parameters", builder.tuple(builder.string("root_handle"))),
                builder.entry("type", use("function_start_type")),
                builder.entry("body", builder.stage(builder.sequence(start))),
            ),
        )
    )
    for name, parameters, type_name, body_ in exports:
        fields = target_builder.function_definition_fields(
            builder, use("llvm_module"), name, parameters, use(type_name), builder.sequence(body_)
        )
        top.append(builder.call(builder.field(use("wasm32"), "export_host_function"), builder.record(*fields)))
    top.append(
        builder.let(
            "render",
            target_builder.module_must(builder, builder.call_method_no_argument(use("llvm_module"), "render")),
        )
    )
    top.append(
        builder.return_(
            builder.call(
                builder.field(use("editor"), "build"),
                build_argument(builder, use("render"), "Hello", input=("txt",)),
            )
        )
    )
    return top
