"""json-two-libc.atz: an llvm app parsing two documents at once through one parser definition (json-two-wasm32.atz
runs it as a WASI command).

Two parsers read two embedded documents through json-llvm.atz's slice reader, their `next` calls
interleaved, and two writers collect compact json into two byte vecs through its vec sink; the app then prints
the vecs, one document per line. The module holds one `next` for the reader and one of each writer piece for the
sink, shared by both parsers and both writers.
"""

from .. import target_mb as tm
from ..memory import destructor
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import fn_const_type, int_as

DOCS = ['{"a": [1, 2, 3], "b": "x"}', '[true, null, {"k": "v"}, -5.5e1]']


def _lo(e, name):
    return e.lower(e.v(name))


def _byte(e, b):
    """The i32 (or constant) `b` as a u8: a constant casts (range-checked), a runtime value wraps."""
    return int_as(e, b, _lo(e, "t_u8"))


def _json_lets(e, top, lib_file, vec_file, t_u8):
    """The parser over the slice reader, the writer over the vec sink, and the byte vec type."""
    top.append(e.let("json", e.import_local("json", lib_file)))
    # the writers keep their buffers' raw pointers (sys: until a writer holds a loan on its buffer)
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    top.append(e.let("vec", e.import_local("vec", vec_file)))
    top.append(e.let("bytes", e.call(e.fld(e.v("vec"), "type"), e.v(t_u8))))
    for f in ["type", "new"]:
        top.append(e.let("bytes_" + f, e.fld(e.v("bytes"), f)))
    top.append(e.let("sr", e.fld(e.v("json"), "slice_reader")))
    for f in ["read", "new", "free"]:
        top.append(e.let("sr_" + f, e.fld(e.v("sr"), f)))
    top.append(e.let("vw_write", e.fld(e.fld(e.v("json"), "vec_writer"), "write")))
    top.append(
        e.let(
            "jp",
            e.call(
                e.fld(e.v("json"), "parser"),
                e.rec(e.p("name", e.s("slice")), e.p("read", e.v("sr_read"))),
            ),
        )
    )
    for f in ["type", "new"]:
        top.append(e.let("jp_" + f, e.fld(e.v("jp"), f)))
    top.append(
        e.let(
            "jw",
            e.call(
                e.fld(e.v("json"), "writer"),
                e.rec(e.p("name", e.s("vec")), e.p("write", e.v("vw_write"))),
            ),
        )
    )
    for f in ["type", "new"]:
        top.append(e.let("jw_" + f, e.fld(e.v("jw"), f)))


def _body(e, docs, write_byte, t_i32):
    """The interleaved parse of the two documents into two vecs, then the vecs to stdout."""

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def step(i):
        """One event of document `i` into its writer; `done<i>` set at the end (an error is reported there too)."""
        w = f"w{i}"

        def piece(name, *args):
            return e.p(name, method(w, name, *args) if args else method(w, name, e.tup()))

        return e.match_of(
            method(f"p{i}", "next", e.tup()),
            "ev",
            None,
            e.p("end", e.mb.set(e.v(f"done{i}"), e.n(1))),
            e.p(
                "error",
                e.seq(
                    method(w, "int", e.mb.operator_sub(e.n(0), e.v("ev"))),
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
            e.let("j", e.mb.as_(e.n(0), _lo(e, t_i32))),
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

    parts = []
    for i, (doc_ptr, doc_len) in enumerate(docs):
        parts.append(e.let(f"r{i}", e.call(_lo(e, "sr_new"), e.tup(doc_ptr, doc_len))))
        parts.append(e.let(f"p{i}", e.call(_lo(e, "jp_new"), e.v(f"r{i}"))))
        parts.append(e.let(f"v{i}p", e.call(_lo(e, "bytes_new"), e.tup())))
        # the writer keeps the buffer's raw pointer; the buffer's binding outlives it
        parts.append(
            e.let(
                f"w{i}",
                e.call(
                    _lo(e, "jw_new"),
                    tm.sys_raw(e, e.v(f"v{i}p"), e.lower(e.fld(e.v("destructor"), "raw_key"))),
                ),
            )
        )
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
    parts.append(print_vec(0))
    parts.append(print_vec(1))
    for i in range(len(docs)):
        parts.append(e.call(_lo(e, "sr_free"), e.v(f"r{i}")))
    return e.seq(*parts)


def module(e, mode=APP):
    setup = []
    setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    setup.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    for prim in ["i32", "u8", "void"]:
        setup.append(e.let("t_" + prim, e.fld(e.v("llvm"), prim)))
    setup.append(e.let("main_fn_t", fn_const_type(e, "llvm", [], "t_i32")))
    top = setup
    for i, doc in enumerate(DOCS):
        top.append(e.let(f"doc{i}", e.call_m(e.v("ll"), "cstr", e.s(doc))))
    _json_lets(e, top, "json-llvm.atz", "vec-llvm.atz", "t_u8")

    def write_byte(b):
        return e.seq(e.call(e.lower(e.fld(e.v("c"), "putchar")), b), e.seq())

    docs = [(_lo(e, f"doc{i}"), e.n(len(doc.encode()))) for i, doc in enumerate(DOCS)]
    body = e.seq(_body(e, docs, write_byte, "t_i32"), e.ret(e.n(0)))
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
