"""json-two.atz: an llvm app parsing two documents at once through one parser definition (built for Linux
and WASI: json-two-x86_64-unknown-linux-gnu.atz, json-two-wasm32-unknown-wasi.atz).

Two parsers read two embedded documents (each copied into a byte vec) through json-llvm.atz's `bytes_parser`,
their `next` calls interleaved, and two writers (`vec_writer`) collect compact json into the byte vecs they own; the
app then takes the vecs out of the writers (`into`, consuming them) and prints them, one document per line. The
module holds one `next` for the parser and one of each writer piece, shared by both parsers and both writers.
"""

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import function_const_type, int_as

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
ERROR_STEPS = ["parser_escape", "text_mut", "writer_moved", "writer_into"]
DOCS = ['{"a": [1, 2, 3], "b": "x"}', '[true, null, {"k": "v"}, -5.5e1]']


def _lowered(builder, name):
    return builder.lower(builder.use(name))


def _byte(builder, byte):
    """The i32 (or constant) `byte` as a u8: a constant casts (range-checked), a runtime value wraps."""
    return int_as(builder, byte, _lowered(builder, "t_u8"))


def _json_bindings(builder, top, lib_file, vec_file, slice_file, u8_type):
    """The parser over a byte vec and the writer into one, the byte vec type and the byte slice constructor."""
    top.append(builder.let("json", builder.import_local("json", lib_file)))
    top.append(builder.let("vec", builder.import_local("vec", vec_file)))
    top.append(builder.let("slice", builder.import_local("slice", slice_file)))
    top.append(builder.let("bytes", builder.call(builder.field(builder.use("vec"), "type"), builder.use(u8_type))))
    top.append(builder.let("bytes_new", builder.field(builder.use("bytes"), "new")))
    top.append(
        builder.let(
            "bytes_of",
            builder.field(builder.call(builder.field(builder.use("slice"), "type"), builder.use(u8_type)), "of"),
        )
    )
    for member in ["new", "next"]:
        top.append(
            builder.let("jp_" + member, builder.field(builder.field(builder.use("json"), "bytes_parser"), member))
        )
    for member in ["new", "into"] + PIECES:
        top.append(builder.let("jw_" + member, builder.field(builder.field(builder.use("json"), "vec_writer"), member)))


def _error_step(builder, error_step, doc):
    """The step of ERR_STEPS `error_step` (must fail to compile) over the document `doc` (a (pointer, length) pair)."""

    def call(name, *arguments):
        return builder.call(_lowered(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def text(name):
        return [
            builder.let(name, call("bytes_new", builder.tuple())),
            builder.call(
                builder.field(builder.use(name), "extend"),
                builder.module_builder.as_(builder.tuple(*doc), _lowered(builder, "bytes_of")),
            ),
        ]

    if error_step == "parser_escape":
        return builder.let(
            "pe",
            builder.module_builder.labeled(
                "lb",
                builder.sequence(*text("t"), builder.module_builder.return_to("lb", call("jp_new", builder.use("t")))),
            ),
        )
    if error_step == "text_mut":
        return builder.sequence(
            *text("t"),
            builder.let("pt", call("jp_new", builder.use("t"))),
            builder.call(builder.field(builder.use("t"), "clear"), builder.tuple()),
        )
    if error_step == "writer_moved":
        return builder.sequence(
            builder.let("b", call("bytes_new", builder.tuple())),
            builder.let("wb", call("jw_new", builder.use("b"))),
            builder.call(builder.field(builder.use("b"), "clear"), builder.tuple()),
        )
    if error_step == "writer_into":
        return builder.sequence(
            builder.let("wb", call("jw_new", call("bytes_new", builder.tuple()))),
            builder.let("b", call("jw_into", builder.use("wb"))),
            call("jw_null", builder.use("wb")),
        )
    raise AssertionError(error_step)


def _body(builder, docs, write_byte, i32_type, error_step=None):
    """The interleaved parse of the two documents into two vecs, then the vecs to stdout; with `error_step`, the error
    step first."""

    def method(value, name, *arguments):
        return builder.call(
            builder.field(builder.use(value), name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def call(name, *arguments):
        return builder.call(_lowered(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def step(i):
        """One event of document `i` into its writer; `done<i>` set at the end (an error is reported there too)."""
        writer_name = f"w{i}"

        def piece(name, *arguments):
            return builder.entry(name, call("jw_" + name, builder.use(writer_name), *arguments))

        return builder.match_of(
            call("jp_next", builder.use(f"p{i}")),
            "ev",
            None,
            builder.entry("end", builder.module_builder.set(builder.use(f"done{i}"), builder.number(1))),
            builder.entry(
                "error",
                builder.sequence(
                    call(
                        "jw_int",
                        builder.use(writer_name),
                        builder.module_builder.operator_sub(builder.number(0), builder.use("ev")),
                    ),
                    builder.module_builder.set(builder.use(f"done{i}"), builder.number(1)),
                ),
            ),
            piece("null"),
            piece("bool", builder.use("ev")),
            piece("number", builder.use("ev")),
            piece("string", builder.use("ev")),
            piece("key", builder.use("ev")),
            piece("object_begin"),
            piece("object_end"),
            piece("array_begin"),
            piece("array_end"),
        )

    def print_vec(i):
        return builder.sequence(
            builder.let("n", builder.field(builder.use(f"v{i}p"), "len")),
            builder.let("j", builder.module_builder.as_(builder.number(0), _lowered(builder, "t_usize"))),
            builder.module_builder.labeled(
                "out",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(builder.use("j"), builder.use("n")),
                            builder.module_builder.return_label("out"),
                        ),
                        write_byte(
                            builder.module_builder.as_(
                                method(f"v{i}p", "at", builder.use("j")), _lowered(builder, i32_type)
                            )
                        ),
                        builder.module_builder.set(
                            builder.use("j"), builder.module_builder.operator_add(builder.use("j"), builder.number(1))
                        ),
                    )
                ),
            ),
            write_byte(builder.number(ord("\n"))),
        )

    parts = [] if error_step is None else [_error_step(builder, error_step, docs[0])]
    for i, (document_pointer, document_length) in enumerate(docs):
        # the document copied into a byte vec the parser borrows (shared) while it lives
        parts.append(builder.let(f"r{i}", call("bytes_new", builder.tuple())))
        parts.append(
            method(
                f"r{i}",
                "extend",
                builder.module_builder.as_(
                    builder.tuple(document_pointer, document_length), _lowered(builder, "bytes_of")
                ),
            )
        )
        parts.append(builder.let(f"p{i}", call("jp_new", builder.use(f"r{i}"))))
        # the writer owns the byte vec it writes into until `into` takes it back at the end
        parts.append(builder.let(f"w{i}", call("jw_new", call("bytes_new", builder.tuple()))))
        parts.append(
            builder.let(f"done{i}", builder.module_builder.as_(builder.number(0), _lowered(builder, i32_type)))
        )
    parts.append(
        builder.module_builder.labeled(
            "both",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_ge(
                            builder.module_builder.operator_add(builder.use("done0"), builder.use("done1")),
                            builder.number(2),
                        ),
                        builder.module_builder.return_label("both"),
                    ),
                    step(0),
                    step(1),
                )
            ),
        )
    )
    for i in range(len(docs)):
        parts.append(builder.let(f"v{i}p", call("jw_into", builder.use(f"w{i}"))))
    parts.append(print_vec(0))
    parts.append(print_vec(1))
    return builder.sequence(*parts)


def module(builder, mode=APP):
    setup = []
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    for prim in ["i32", "usize", "u8", "void"]:
        setup.append(builder.let("t_" + prim, builder.field(builder.use("llvm"), prim)))
    setup.append(builder.let("main_fn_t", function_const_type(builder, "llvm", [], "t_i32")))
    top = setup
    for i, doc in enumerate(DOCS):
        top.append(builder.let(f"doc{i}", builder.call_method(builder.use("ll"), "cstr", builder.string(doc))))
    _json_bindings(builder, top, "json-llvm.atz", "vec-llvm.atz", "slice-llvm.atz", "t_u8")

    def write_byte(byte):
        return builder.sequence(
            builder.call(builder.lower(builder.field(builder.use("c"), "putchar")), byte), builder.sequence()
        )

    docs = [(_lowered(builder, f"doc{i}"), builder.number(len(doc.encode()))) for i, doc in enumerate(DOCS)]
    error_step = mode[4:] if mode.startswith("err_") else None
    if error_step is not None:
        mode = APP
    body = builder.sequence(_body(builder, docs, write_byte, "t_i32", error_step), builder.return_(builder.number(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("ll")))
    return top
