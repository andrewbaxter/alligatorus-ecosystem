"""editor-hello-test-llvm.atz: an editor on the llvm target (a browser app on wasm32), on the raw protocol of
merman-editor-llvm.atz: `_start` puts a paragraph into the pane's element and opens the document `hello.txt`; an empty
document is edited to `edited` (an undo level), whose text the paragraph shows and which is written to `out.txt`; undo
and redo of that level swap the two texts; `stop` shows `stopped` and releases the handles (the root's and the
paragraph's, owned by the state the one global holds: a static block holding an option of the owned record, none again
after `stop`). The host reads the document's text from the module's memory at `doc_ptr()` for `doc_len()` bytes and
hands bytes in at what `alloc` returns (libc's malloc), each buffer the module's to free: a level's at once (its bytes
are not read), the document's when the text changes or at `stop` (tests/merman/editor-hello-test-llvm.att)."""

from .. import target_mb as tm
from ..collections import record as record_lib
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


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    v = e.v
    top.append(e.let("m", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz")))
    top.append(platform_let(e))
    top.append(e.let("editor", e.import_local("editor", EDITOR_FILE)))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-llvm.atz")))
    top.append(e.let("libc", e.import_local("libc", "libc-core.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("record", e.import_local("record", record_lib.FILE)))
    # the option of a hook's optional text argument
    top.append(e.let("opt_bytes", e.call(e.fld(v("option"), "type"), e.fld(v("webidl"), "bytes_t"))))
    for name, iface in [("root_h", "HTMLElement"), ("p_h", "Element")]:
        top.append(e.let(name, e.call(e.fld(v("webidl"), "handle"), e.s(iface))))
    for bind, kind, iface, member in [
        ("h_owner", "get", "Node", "ownerDocument"),
        ("h_create", "op", "Document", "createElement"),
        ("h_append", "op", "Node", "appendChild"),
        ("h_text", "set", "Node", "textContent"),
    ]:
        top.append(
            e.let(bind, e.call(e.fld(v("webidl"), kind), e.rec(e.p("iface", e.s(iface)), e.p("member", e.s(member)))))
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
        top.append(e.let(name, k.fn_t(params, ret)))
    # `_start` takes the pane's element owned.
    top.append(e.let("t_root", e.fld(v("root_h"), "type")))
    top.append(e.let("start_t", k.fn_t(["t_root"], "t_void")))
    for name in HOST:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(v("wasm32"), "import_fn"),
                    e.rec(
                        e.p("module", e.fld(v("editor"), "module")),
                        e.p("name", e.s(name)),
                        e.p("ty", e.fld(e.fld(v("editor"), "fn_types"), name)),
                    ),
                ),
            )
        )
    for name, text in TEXTS:
        k.text(top, name, text)
    # the cells: the document's text (pointer and length) and the host's buffer the module owns (the delivered
    # document the text is, else null: freed when the text changes and at stop)
    top.append(e.let("t_cells", k.struct_t("cells", [("doc", "t_pu8"), ("len", "t_usize"), ("held", "t_pu8")])))
    k.global_(top, "cells", "t_cells")
    # the state: the root's and the paragraph's handles, owned; the global holds an option of it
    top.append(
        e.let(
            "st_r",
            e.call(
                e.fld(v("record"), "type"),
                e.rec(e.p("fields", e.rec(e.p("root", v("t_root")), e.p("para", e.fld(v("p_h"), "type"))))),
            ),
        )
    )
    top.append(e.let("st_new", e.fld(v("st_r"), "new")))
    top.append(e.let("st_opt", e.call(e.fld(v("option"), "type"), e.fld(v("st_r"), "type"))))
    top.append(e.let("keep_s", e.call(k.llvm("record"), e.rec(e.p("st", e.fld(v("st_opt"), "type"))))))
    top.append(e.let("keep_raw", e.fld(e.call(e.fld(v("record"), "over"), v("keep_s")), "raw")))
    top.append(e.let("keep", e.call(k.llvm("alloc_dep"), e.rec(e.p("name", e.s("keep")), e.p("ty", v("keep_s"))))))

    def cell(name):
        return k.fld(k.gptr("cells"), name)

    def kept():
        """The global's place: the option of the state."""
        return e.fld(e.mb.as_(k.gptr("keep"), k.lo("keep_raw")), "st")

    def length(text):
        return k.num(len(text.encode()), "t_usize")

    def show(ptr, len_):
        """Sets the paragraph's text to the `len_` bytes at `ptr` (the state is set by `_start`; none traps)."""
        return e.match_of(
            kept(),
            "st",
            None,
            e.p("some", k.call("h_text", e.fld(v("st"), "para"), k.some("opt_bytes", e.tup(ptr, len_)))),
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
        )

    start = e.seq(
        e.let("root", e.call(e.fld(v("r"), "move"), e.tup())),
        # the root's document (nullable in the spec: an attached element has one; none traps)
        e.match_of(
            k.call("h_owner", v("root")),
            "doc",
            None,
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
            e.p(
                "some",
                e.seq(
                    e.let("para", k.call("h_create", v("doc"), k.cstr("s_p"), e.n(1), k.none("opt_bytes"))),
                    k.call("h_text", v("para"), k.some("opt_bytes", e.tup(k.cstr("s_hello"), e.n(len("hello"))))),
                    k.call("h_append", v("root"), v("para")),
                    e.let(
                        "st",
                        e.call(
                            k.lo("st_new"),
                            e.rec(
                                e.p("root", e.call(e.fld(v("root"), "move"), e.tup())),
                                e.p("para", e.call(e.fld(v("para"), "move"), e.tup())),
                            ),
                        ),
                    ),
                    k.set(kept(), e.call(k.lof("st_opt", "some"), e.call(e.fld(v("st"), "move"), e.tup()))),
                ),
            ),
        ),
        k.call("doc_open", k.cstr("s_doc"), length("hello.txt"), k.cstr("s_key"), length("1")),
    )

    def release():
        """Frees the held host buffer (none: null, free does nothing)."""
        return e.seq(k.lib("libc", "free", k.cast(cell("held"), "t_pv")), k.set(cell("held"), k.null("t_pu8")))

    on_doc = e.seq(
        release(),
        k.set(cell("held"), v("ptr")),
        k.set(cell("doc"), v("ptr")),
        k.set(cell("len"), v("len")),
        k.if_(
            k.eq(v("len"), e.n(0)),
            k.set(cell("doc"), k.cstr("s_edited")),
            k.set(cell("len"), length(EDITED)),
            k.call("doc_edit", k.cstr("s_level"), length("L")),
        ),
        show(cell("doc"), cell("len")),
        k.call("fs_write", k.num(7, "t_i32"), k.cstr("s_out"), length("out.txt"), cell("doc"), cell("len")),
    )
    # the level's bytes are not read: freed at once
    on_level = e.seq(
        k.lib("libc", "free", k.cast(v("ptr"), "t_pv")),
        release(),
        k.set(cell("doc"), k.cstr("s_edited")),
        k.set(cell("len"), e.if_else(k.eq(v("redo"), e.n(0)), k.num(0, "t_usize"), length(EDITED))),
        show(cell("doc"), cell("len")),
    )
    stop = e.seq(
        show(k.cstr("s_stopped"), length("stopped")),
        # assigning none drops the state: the handles are released
        k.set(kept(), e.call(k.lof("st_opt", "none"), e.tup())),
        release(),
    )
    alloc = tm.alloc_or_trap(
        e,
        k.lib("libc", "malloc", v("n")),
        k.lof("llvm", "ptr_to_int"),
        k.lo("t_isize"),
        e.call(k.lof("llvm", "trap"), e.tup()),
    )
    exports = [
        ("stop", [], "void_t", stop),
        ("alloc", ["n"], "alloc_t", e.ret(k.cast(alloc, "t_pu8"))),
        ("doc_ptr", [], "ret_ptr_t", e.ret(cell("doc"))),
        ("doc_len", [], "ret_len_t", e.ret(cell("len"))),
        ("on_doc", ["ptr", "len"], "doc_t", on_doc),
        ("on_level", ["ptr", "len", "redo"], "level_t", on_level),
        ("on_fs", ["req", "status", "ptr", "len"], "fs_t", k.call("log", k.cstr("s_fs"), length("fs done"))),
    ]
    # the entry point `_start` (the platform's `main_fn`), then the exports
    top.append(
        e.call(
            e.fld(v("platform"), "main_fn"),
            e.rec(
                e.p("mod", v("m")),
                e.p("params", e.tup(e.s("r"))),
                e.p("ty", v("start_t")),
                e.p("body", e.stage(e.seq(start))),
            ),
        )
    )
    for name, params, ty_, body_ in exports:
        fields = tm.fn_def_fields(e, v("m"), name, params, v(ty_), e.seq(body_))
        top.append(e.call(e.fld(v("wasm32"), "export_host_fn"), e.rec(*fields)))
    top.append(e.ret(e.call(e.fld(v("editor"), "build"), tm.module_must(e, e.call_m0(v("m"), "render")))))
    return top
