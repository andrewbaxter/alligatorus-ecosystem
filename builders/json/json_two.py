"""json-two-libc.atz: an llvm app parsing two documents at once through one parser definition (built for Linux
and WASI: json-two-libc-x86_64-unknown-linux-gnu.atz, json-two-libc-wasm32-unknown-wasi.atz).

Two parsers read two embedded documents (each copied into a byte vec) through json-llvm.atz's `bytes_parser`,
their `next` calls interleaved, and two writers (`vec_writer`) collect compact json into the byte vecs they own; the
app then takes the vecs out of the writers (`into`, consuming them) and prints them, one document per line. The
module holds one `next` for the parser and one of each writer piece, shared by both parsers and both writers.
"""

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import fn_const_type, int_as

PIECES = [
    "null",
    "bool",
    "int",
    "number",
    "string",
    "key",
    "object_begin",
    "object_end",
    "array_begin",
    "array_end",
]
# ERR_<step> builds one step that must fail to compile: a parser carried out of the block holding its text
# (`parser_escape`: the text drops while the parser's loan on it lives), the text changed while a parser over it lives
# (`text_mut`), a byte vec used after it moved into a writer (`writer_moved`), and a writer used after `into` consumed
# it (`writer_into`).
ERR_STEPS = ["parser_escape", "text_mut", "writer_moved", "writer_into"]
DOCS = ['{"a": [1, 2, 3], "b": "x"}', '[true, null, {"k": "v"}, -5.5e1]']


def _lo(e, name):
    return e.lower(e.v(name))


def _byte(e, b):
    """The i32 (or constant) `b` as a u8: a constant casts (range-checked), a runtime value wraps."""
    return int_as(e, b, _lo(e, "t_u8"))


def _json_lets(e, top, lib_file, vec_file, slice_file, t_u8):
    """The parser over a byte vec and the writer into one, the byte vec type and the byte slice constructor."""
    top.append(e.let("json", e.import_local("json", lib_file)))
    top.append(e.let("vec", e.import_local("vec", vec_file)))
    top.append(e.let("slice", e.import_local("slice", slice_file)))
    top.append(e.let("bytes", e.call(e.fld(e.v("vec"), "type"), e.v(t_u8))))
    top.append(e.let("bytes_new", e.fld(e.v("bytes"), "new")))
    top.append(e.let("bytes_of", e.fld(e.call(e.fld(e.v("slice"), "type"), e.v(t_u8)), "of")))
    for f in ["new", "next"]:
        top.append(e.let("jp_" + f, e.fld(e.fld(e.v("json"), "bytes_parser"), f)))
    for f in ["new", "into"] + PIECES:
        top.append(e.let("jw_" + f, e.fld(e.fld(e.v("json"), "vec_writer"), f)))


def _err_step(e, err, doc):
    """The step of ERR_STEPS `err` (must fail to compile) over the document `doc` (a (pointer, length) pair)."""

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def text(name):
        return [
            e.let(name, call("bytes_new", e.tup())),
            e.call(e.fld(e.v(name), "extend"), e.mb.as_(e.tup(*doc), _lo(e, "bytes_of"))),
        ]

    if err == "parser_escape":
        return e.let(
            "pe",
            e.mb.labeled("lb", e.seq(*text("t"), e.mb.return_to("lb", call("jp_new", e.v("t"))))),
        )
    if err == "text_mut":
        return e.seq(*text("t"), e.let("pt", call("jp_new", e.v("t"))), e.call(e.fld(e.v("t"), "clear"), e.tup()))
    if err == "writer_moved":
        return e.seq(
            e.let("b", call("bytes_new", e.tup())),
            e.let("wb", call("jw_new", e.v("b"))),
            e.call(e.fld(e.v("b"), "clear"), e.tup()),
        )
    if err == "writer_into":
        return e.seq(
            e.let("wb", call("jw_new", call("bytes_new", e.tup()))),
            e.let("b", call("jw_into", e.v("wb"))),
            call("jw_null", e.v("wb")),
        )
    raise AssertionError(err)


def _body(e, docs, write_byte, t_i32, err=None):
    """The interleaved parse of the two documents into two vecs, then the vecs to stdout; with `err`, the error step
    first."""

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def step(i):
        """One event of document `i` into its writer; `done<i>` set at the end (an error is reported there too)."""
        w = f"w{i}"

        def piece(name, *args):
            return e.p(name, call("jw_" + name, e.v(w), *args))

        return e.match_of(
            call("jp_next", e.v(f"p{i}")),
            "ev",
            None,
            e.p("end", e.mb.set(e.v(f"done{i}"), e.n(1))),
            e.p(
                "error",
                e.seq(
                    call("jw_int", e.v(w), e.mb.operator_sub(e.n(0), e.v("ev"))),
                    e.mb.set(e.v(f"done{i}"), e.n(1)),
                ),
            ),
            piece("null"),
            piece("bool", e.v("ev")),
            piece("number", e.v("ev")),
            piece("string", e.v("ev")),
            piece("key", e.v("ev")),
            piece("object_begin"),
            piece("object_end"),
            piece("array_begin"),
            piece("array_end"),
        )

    def print_vec(i):
        return e.seq(
            e.let("n", e.fld(e.v(f"v{i}p"), "len")),
            e.let("j", e.mb.as_(e.n(0), _lo(e, "t_usize"))),
            e.mb.labeled(
                "out",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(e.v("j"), e.v("n")),
                            e.mb.return_label("out"),
                        ),
                        write_byte(e.mb.as_(method(f"v{i}p", "at", e.v("j")), _lo(e, t_i32))),
                        e.mb.set(e.v("j"), e.mb.operator_add(e.v("j"), e.n(1))),
                    )
                ),
            ),
            write_byte(e.n(ord("\n"))),
        )

    parts = [] if err is None else [_err_step(e, err, docs[0])]
    for i, (doc_ptr, doc_len) in enumerate(docs):
        # the document copied into a byte vec the parser borrows (shared) while it lives
        parts.append(e.let(f"r{i}", call("bytes_new", e.tup())))
        parts.append(method(f"r{i}", "extend", e.mb.as_(e.tup(doc_ptr, doc_len), _lo(e, "bytes_of"))))
        parts.append(e.let(f"p{i}", call("jp_new", e.v(f"r{i}"))))
        # the writer owns the byte vec it writes into until `into` takes it back at the end
        parts.append(e.let(f"w{i}", call("jw_new", call("bytes_new", e.tup()))))
        parts.append(e.let(f"done{i}", e.mb.as_(e.n(0), _lo(e, t_i32))))
    parts.append(
        e.mb.labeled(
            "both",
            e.mb.loop(
                e.seq(
                    e.if_only(
                        e.mb.operator_ge(e.mb.operator_add(e.v("done0"), e.v("done1")), e.n(2)),
                        e.mb.return_label("both"),
                    ),
                    step(0),
                    step(1),
                )
            ),
        )
    )
    for i in range(len(docs)):
        parts.append(e.let(f"v{i}p", call("jw_into", e.v(f"w{i}"))))
    parts.append(print_vec(0))
    parts.append(print_vec(1))
    return e.seq(*parts)


def module(e, mode=APP):
    setup = []
    setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    setup.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    for prim in ["i32", "usize", "u8", "void"]:
        setup.append(e.let("t_" + prim, e.fld(e.v("llvm"), prim)))
    setup.append(e.let("main_fn_t", fn_const_type(e, "llvm", [], "t_i32")))
    top = setup
    for i, doc in enumerate(DOCS):
        top.append(e.let(f"doc{i}", e.call_m(e.v("ll"), "cstr", e.s(doc))))
    _json_lets(e, top, "json-llvm.atz", "vec-llvm.atz", "slice-llvm.atz", "t_u8")

    def write_byte(b):
        return e.seq(e.call(e.lower(e.fld(e.v("c"), "putchar")), b), e.seq())

    docs = [(_lo(e, f"doc{i}"), e.n(len(doc.encode()))) for i, doc in enumerate(DOCS)]
    err = mode[4:] if mode.startswith("err_") else None
    if err is not None:
        mode = APP
    body = e.seq(_body(e, docs, write_byte, "t_i32", err), e.ret(e.n(0)))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, e.v("platform"), e.v("ll")))
    return top
