"""srcmap-wasm.atz: a linked wasm module's DWARF line table as a source map, and the module without its DWARF, on the
dynamic target (a build step's code). Bytes are `list(byte)` (signed; read as their unsigned values).

    sections(bytes) -> list(section)
                            the module's sections in order: {id, name (a custom section's, else ""), start (the
                            id byte's offset), payload (the payload's offset), content (a custom section's data
                            after its name, else the payload), end}
    line_rows((bytes, sections)) -> list(row)
                            every row of the `.debug_line` programs (DWARF 5, 32-bit, 4-byte addresses):
                            {address, file (the row's file name), line, end (an end_sequence row)}
    mappings((rows, code, file)) -> str
                            source map v3 `mappings` over one generated line of module offsets: a segment per row
                            address (`code` plus the address; the last row at an address wins, in address order),
                            mapped to line `line - 1` of the one source when the row is of `file` with a line, else a
                            one-field segment ending the range
    strip((bytes, sections, url)) -> list(byte)
                            the module without its `.debug*` custom sections and with a `sourceMappingURL` custom
                            section naming `url`
    build({wasm, source, url}) -> {wasm, map}
                            the stripped module and the source map json (`source` its one source and the line
                            table's file) of a module whose rows count from its code section's payload

A malformed module or line table, or one of another shape (DWARF64, another version, address size or more than
one operation per instruction), is the linker's fault: it panics.

The line program is a state machine over variable-length opcodes whose effects accumulate in registers, so it is
plain code over a byte cursor rather than an inarybay layout (inarybay describes fixed and length-prefixed records).
"""

from ..eco_mb import entry
from ..ormning.common import Lib
from . import srcmap

FILE = "srcmap-wasm.atz"

SECTION_CODE = 10
DEBUG_PREFIX = ".debug"
URL_SECTION = "sourceMappingURL"

# DWARF 5 constants
LNCT_PATH = 1
FORM_STRING = 0x08
FORM_LINE_STRP = 0x1F
FORM_STRP = 0x0E
FORM_UDATA = 0x0F
FORM_BLOCK = 0x09
FORM_FIXED = {0x0B: 1, 0x05: 2, 0x06: 4, 0x07: 8, 0x1E: 16}
LNS_COPY = 1
LNS_ADVANCE_PC = 2
LNS_ADVANCE_LINE = 3
LNS_SET_FILE = 4
LNS_CONST_ADD_PC = 8
LNS_FIXED_ADVANCE_PC = 9
LNE_END_SEQUENCE = 1
LNE_SET_ADDRESS = 2


def _as_int(builder, value):
    return builder.module_builder.as_(value, builder.module_builder.types_int())


def _read(library, name):
    """Statements reading the cursor's next byte into `name`, as its unsigned value."""
    builder = library.builder
    return [
        library.if_(
            library.not_(library.lt(library.inner("pos"), library.len_(library.inner("bytes")))),
            library.panic("read past the end"),
        ),
        builder.let(
            name,
            builder.module_builder.operator_and(
                _as_int(builder, library.get(library.inner("bytes"), library.inner("pos"))), library.int_(255)
            ),
        ),
        builder.module_builder.set(library.inner("pos"), library.add(library.inner("pos"), library.int_(1))),
    ]


def _read_leb128(library, signed):
    """A LEB128 read (at most 32 bits)."""
    builder, module_builder = library.builder, library.module_builder
    label = library.label("leb")
    out = [
        library.cell("r", library.int_(0)),
        library.cell("sh", library.int_(0)),
        library.cell("last", library.int_(0)),
        module_builder.labeled(
            label,
            module_builder.loop(
                builder.sequence(
                    library.if_(
                        module_builder.operator_gt(library.cv("sh"), library.int_(28)),
                        library.panic("LEB128 over 32 bits"),
                    ),
                    *_read(library, "x"),
                    library.cset(
                        "r",
                        module_builder.operator_or(
                            library.cv("r"),
                            module_builder.operator_shl(
                                module_builder.operator_and(builder.use("x"), library.int_(127)), library.cv("sh")
                            ),
                        ),
                    ),
                    library.cset("sh", library.add(library.cv("sh"), library.int_(7))),
                    library.cset("last", builder.use("x")),
                    library.if_(library.lt(builder.use("x"), library.int_(128)), module_builder.return_label(label)),
                )
            ),
        ),
    ]
    if signed:
        out.append(
            library.if_(
                library.and_(
                    library.lt(library.cv("sh"), library.int_(32)),
                    library.ne(module_builder.operator_and(library.cv("last"), library.int_(64)), library.int_(0)),
                ),
                library.cset(
                    "r",
                    module_builder.operator_or(
                        library.cv("r"), module_builder.operator_shl(library.int_(-1), library.cv("sh"))
                    ),
                ),
            )
        )
    out.append(library.ret(library.cv("r")))
    return out


def _cursor(library):
    """`cur`: a read position in a byte list."""
    builder, module_builder = library.builder, library.module_builder
    library.obj("cur", [("bytes", ("list", "byte")), ("pos", "int")], getters=["pos"])
    library.method("cur", "u8", "()", "int", lambda: [*_read(library, "x"), library.ret(builder.use("x"))])
    library.method(
        "cur",
        "u16",
        "()",
        "int",
        lambda: [
            *_read(library, "x0"),
            *_read(library, "x1"),
            library.ret(
                module_builder.operator_or(
                    builder.use("x0"), module_builder.operator_shl(builder.use("x1"), library.int_(8))
                )
            ),
        ],
    )

    def u32():
        out = []
        for i in range(4):
            out += _read(library, "x" + str(i))
        value = builder.use("x0")
        for i in range(1, 4):
            value = module_builder.operator_or(
                value, module_builder.operator_shl(builder.use("x" + str(i)), library.int_(8 * i))
            )
        return out + [library.ret(value)]

    library.method("cur", "u32", "()", "int", u32)
    library.method("cur", "uleb", "()", "int", lambda: _read_leb128(library, False))
    library.method("cur", "sleb", "()", "int", lambda: _read_leb128(library, True))
    library.method(
        "cur", "seek", "int", None, lambda: [builder.module_builder.set(library.inner("pos"), builder.use("arg"))]
    )
    library.method(
        "cur",
        "take",
        "int",
        ("list", "byte"),
        lambda: [
            library.if_(
                library.lt(library.len_(library.inner("bytes")), library.add(library.inner("pos"), builder.use("arg"))),
                library.panic("read past the end"),
            ),
            builder.let("out", library.new_list("byte")),
            library.range_(
                builder.use("arg"),
                "k",
                library.push(
                    builder.use("out"),
                    library.get(library.inner("bytes"), library.add(library.inner("pos"), builder.use("k"))),
                ),
            ),
            builder.module_builder.set(library.inner("pos"), library.add(library.inner("pos"), builder.use("arg"))),
            library.ret(builder.use("out")),
        ],
    )

    def c_string():
        label = library.label("cs")
        return [
            builder.let("out", library.new_list("byte")),
            module_builder.labeled(
                label,
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.inner("pos"), library.len_(library.inner("bytes")))),
                            library.panic("unterminated string"),
                        ),
                        builder.let("raw", library.get(library.inner("bytes"), library.inner("pos"))),
                        builder.module_builder.set(
                            library.inner("pos"), library.add(library.inner("pos"), library.int_(1))
                        ),
                        library.if_(
                            library.eq(_as_int(builder, builder.use("raw")), library.int_(0)),
                            module_builder.return_label(label),
                        ),
                        library.push(builder.use("out"), builder.use("raw")),
                    )
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
        ]

    library.method("cur", "cstr", "()", "str", c_string)


def _new_cursor(library, bytes_, pos):
    return library.new("cur", entry("bytes", bytes_), entry("pos", pos))


def _helpers(library):
    builder, module_builder = library.builder, library.module_builder
    library.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            library.ret(
                library.unwrap(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "a name is not UTF-8"
                )
            )
        ],
    )
    library.func(
        "has_prefix",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("sb", builder.call(module_builder.eval_str_utf8(), library.a(0))),
            builder.let("pb", builder.call(module_builder.eval_str_utf8(), library.a(1))),
            library.if_(
                library.lt(library.len_(builder.use("sb")), library.len_(builder.use("pb"))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(builder.use("pb")),
                "k",
                library.if_(
                    library.ne(
                        library.get(builder.use("sb"), builder.use("k")),
                        library.get(builder.use("pb"), builder.use("k")),
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    # the byte of a value: its low 8 bits
    library.func(
        "byte",
        "int",
        "byte",
        lambda: [library.ret(builder.call(builder.field(builder.use("arg"), "wrap"), module_builder.types_byte()))],
    )
    library.func(
        "put_uleb",
        ("tup", ("list", "byte"), "int"),
        None,
        lambda: [
            library.cell("v", library.a(1)),
            module_builder.labeled(
                "pu",
                module_builder.loop(
                    builder.sequence(
                        builder.let("d", module_builder.operator_and(library.cv("v"), library.int_(127))),
                        library.cset("v", module_builder.operator_ushr(library.cv("v"), library.int_(7))),
                        library.ifel(
                            library.eq(library.cv("v"), library.int_(0)),
                            [
                                library.push(library.a(0), library.call("byte", builder.use("d"))),
                                module_builder.return_label("pu"),
                            ],
                            [
                                library.push(
                                    library.a(0),
                                    library.call(
                                        "byte", module_builder.operator_or(builder.use("d"), library.int_(128))
                                    ),
                                )
                            ],
                        ),
                    )
                ),
            ),
        ],
    )


def _sections(library):
    builder, module_builder = library.builder, library.module_builder
    library.record(
        "section",
        [("id", "int"), ("name", "str"), ("start", "int"), ("payload", "int"), ("content", "int"), ("end", "int")],
    )
    magic = [0x00, 0x61, 0x73, 0x6D, 0x01, 0x00, 0x00, 0x00]
    library.func(
        "sections",
        ("list", "byte"),
        ("list", "section"),
        lambda: [
            library.if_(
                library.lt(library.len_(builder.use("arg")), library.int_(8)), library.panic("not a wasm module")
            ),
            *[
                library.if_(
                    library.ne(
                        module_builder.operator_and(
                            _as_int(builder, library.get(builder.use("arg"), library.int_(i))), library.int_(255)
                        ),
                        library.int_(magic_byte),
                    ),
                    library.panic("not a wasm module"),
                )
                for i, magic_byte in enumerate(magic)
            ],
            builder.let("c", _new_cursor(library, builder.use("arg"), library.int_(8))),
            builder.let("out", library.new_list("section")),
            module_builder.labeled(
                "secs",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.lt(library.g(builder.use("c"), "pos"), library.len_(builder.use("arg")))
                            ),
                            module_builder.return_label("secs"),
                        ),
                        builder.let("start", library.g(builder.use("c"), "pos")),
                        builder.let("id", library.m(builder.use("c"), "u8")),
                        builder.let("size", library.m(builder.use("c"), "uleb")),
                        builder.let("payload", library.g(builder.use("c"), "pos")),
                        builder.let("end", library.add(builder.use("payload"), builder.use("size"))),
                        library.if_(
                            library.lt(library.len_(builder.use("arg")), builder.use("end")),
                            library.panic("a section past the end"),
                        ),
                        library.cell("name", library.s("")),
                        library.if_(
                            library.eq(builder.use("id"), library.int_(0)),
                            library.cset("name", library.call("name", builder.use("c"))),
                        ),
                        library.push(
                            builder.use("out"),
                            library.mk(
                                "section",
                                entry("id", builder.use("id")),
                                entry("name", library.cv("name")),
                                entry("start", builder.use("start")),
                                entry("payload", builder.use("payload")),
                                entry("content", library.g(builder.use("c"), "pos")),
                                entry("end", builder.use("end")),
                            ),
                        ),
                        library.m(builder.use("c"), "seek", builder.use("end")),
                    )
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
    library.func(
        "name",
        "cur",
        "str",
        lambda: [
            library.ret(
                library.call("utf8", library.m(builder.use("arg"), "take", library.m(builder.use("arg"), "uleb")))
            )
        ],
    )
    library.func(
        "find",
        ("tup", ("list", "section"), "str"),
        ("opt", "section"),
        lambda: [
            library.each(
                library.a(0),
                "s",
                library.if_(
                    library.and_(
                        library.eq(builder.field(builder.use("s"), "id"), library.int_(0)),
                        library.eq(builder.field(builder.use("s"), "name"), library.a(1)),
                    ),
                    library.ret(library.some("section", builder.use("s"))),
                ),
            ),
            library.ret(library.none("section")),
        ],
    )


def _forms(library):
    """Reading the attribute forms of the line table header's entries: `form_str((c, form, bytes, sections))` a
    string-valued one, `form_skip((c, form))` any other."""
    builder = library.builder

    def string_section(name):
        return library.unwrap(
            library.call("find", builder.tuple(library.a(3), library.s(name))), "no " + name + " section"
        )

    def in_section(name):
        return [
            builder.let("sec", string_section(name)),
            builder.let("off", library.m(library.a(0), "u32")),
            library.ret(
                library.m(
                    _new_cursor(
                        library,
                        library.a(2),
                        library.add(builder.field(builder.use("sec"), "content"), builder.use("off")),
                    ),
                    "cstr",
                )
            ),
        ]

    library.func(
        "form_str",
        ("tup", "cur", "int", ("list", "byte"), ("list", "section")),
        "str",
        lambda: [
            library.if_(
                library.eq(library.a(1), library.int_(FORM_STRING)), library.ret(library.m(library.a(0), "cstr"))
            ),
            library.if_(library.eq(library.a(1), library.int_(FORM_LINE_STRP)), *in_section(".debug_line_str")),
            library.if_(library.eq(library.a(1), library.int_(FORM_STRP)), *in_section(".debug_str")),
            library.panic("unsupported string form ", library.to_s(library.a(1))),
        ],
    )
    library.func(
        "form_skip",
        ("tup", "cur", "int"),
        None,
        lambda: [
            library.if_(
                library.eq(library.a(1), library.int_(FORM_STRING)),
                library.drop(library.m(library.a(0), "cstr")),
                library.ret0(),
            ),
            library.if_(
                library.eq(library.a(1), library.int_(FORM_UDATA)),
                library.drop(library.m(library.a(0), "uleb")),
                library.ret0(),
            ),
            library.if_(
                library.eq(library.a(1), library.int_(FORM_BLOCK)),
                library.drop(library.m(library.a(0), "take", library.m(library.a(0), "uleb"))),
                library.ret0(),
            ),
            *[
                library.if_(
                    library.eq(library.a(1), library.int_(form)),
                    library.drop(library.m(library.a(0), "take", library.int_(size))),
                    library.ret0(),
                )
                for form, size in sorted({**FORM_FIXED, FORM_LINE_STRP: 4, FORM_STRP: 4}.items())
            ],
            library.panic("unsupported form ", library.to_s(library.a(1))),
        ],
    )
    # the entries of a directory or file table: each one's path (DW_LNCT_path)
    library.func(
        "entries",
        ("tup", "cur", ("list", "byte"), ("list", "section")),
        ("list", "str"),
        lambda: [
            builder.let("c", library.a(0)),
            builder.let("kinds", library.new_list("int")),
            builder.let("forms", library.new_list("int")),
            # (a range's count is evaluated each round: the counts are read first)
            builder.let("nformats", library.m(builder.use("c"), "u8")),
            library.range_(
                builder.use("nformats"),
                "k",
                library.push(builder.use("kinds"), library.m(builder.use("c"), "uleb")),
                library.push(builder.use("forms"), library.m(builder.use("c"), "uleb")),
            ),
            builder.let("out", library.new_list("str")),
            builder.let("nentries", library.m(builder.use("c"), "uleb")),
            library.range_(
                builder.use("nentries"),
                "n",
                library.cell("path", library.none("str")),
                library.range_(
                    library.len_(builder.use("kinds")),
                    "f",
                    builder.let("form", library.get(builder.use("forms"), builder.use("f"))),
                    library.ifel(
                        library.eq(library.get(builder.use("kinds"), builder.use("f")), library.int_(LNCT_PATH)),
                        [
                            library.cset(
                                "path",
                                library.some(
                                    "str",
                                    library.call(
                                        "form_str",
                                        builder.tuple(
                                            builder.use("c"), builder.use("form"), library.a(1), library.a(2)
                                        ),
                                    ),
                                ),
                            )
                        ],
                        [library.call("form_skip", builder.tuple(builder.use("c"), builder.use("form")))],
                    ),
                ),
                library.push(
                    builder.use("out"), library.unwrap(library.cv("path"), "a line table entry without a path")
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )


def _line_rows(library):
    builder, module_builder = library.builder, library.module_builder
    library.record("row", [("address", "int"), ("file", "str"), ("line", "int"), ("end", "bool")])

    def read_u8(name):
        return builder.let(name, library.m(builder.use("c"), "u8"))

    def emit(end):
        return [
            library.if_(
                library.not_(library.lt(library.cv("file"), library.len_(builder.use("files")))),
                library.panic(
                    "a row of file ",
                    library.to_s(library.cv("file")),
                    " of ",
                    library.to_s(library.len_(builder.use("files"))),
                ),
            ),
            library.push(
                builder.use("rows"),
                library.mk(
                    "row",
                    entry("address", library.cv("addr")),
                    entry("file", library.get(builder.use("files"), library.cv("file"))),
                    entry("line", library.cv("line")),
                    entry("end", library.true() if end else library.false()),
                ),
            ),
        ]

    def reset():
        return [
            library.cset("addr", library.int_(0)),
            library.cset("file", library.int_(1)),
            library.cset("line", library.int_(1)),
        ]

    def opcode_is(opcode):
        return library.eq(builder.use("op"), library.int_(opcode))

    def program():
        """The opcodes of one unit's program, until its end."""
        special = [
            builder.let("adj", library.sub(builder.use("op"), builder.use("opcode_base"))),
            library.cset(
                "addr",
                library.add(
                    library.cv("addr"),
                    module_builder.operator_mul(
                        module_builder.operator_div(builder.use("adj"), builder.use("line_range")),
                        builder.use("min_inst"),
                    ),
                ),
            ),
            library.cset(
                "line",
                library.add(
                    library.cv("line"),
                    library.add(
                        builder.use("line_base"),
                        module_builder.operator_mod(builder.use("adj"), builder.use("line_range")),
                    ),
                ),
            ),
            *emit(False),
        ]
        extended = [
            builder.let("elen", library.m(builder.use("c"), "uleb")),
            builder.let("eend", library.add(library.g(builder.use("c"), "pos"), builder.use("elen"))),
            builder.let("sub", library.m(builder.use("c"), "u8")),
            library.if_(library.eq(builder.use("sub"), library.int_(LNE_END_SEQUENCE)), *emit(True), *reset()),
            library.if_(
                library.eq(builder.use("sub"), library.int_(LNE_SET_ADDRESS)),
                library.cset("addr", library.m(builder.use("c"), "u32")),
            ),
            library.m(builder.use("c"), "seek", builder.use("eend")),
        ]
        standard = [
            library.if_(opcode_is(LNS_COPY), *emit(False), module_builder.return_label("op")),
            library.if_(
                opcode_is(LNS_ADVANCE_PC),
                library.cset(
                    "addr",
                    library.add(
                        library.cv("addr"),
                        module_builder.operator_mul(library.m(builder.use("c"), "uleb"), builder.use("min_inst")),
                    ),
                ),
                module_builder.return_label("op"),
            ),
            library.if_(
                opcode_is(LNS_ADVANCE_LINE),
                library.cset("line", library.add(library.cv("line"), library.m(builder.use("c"), "sleb"))),
                module_builder.return_label("op"),
            ),
            library.if_(
                opcode_is(LNS_SET_FILE),
                library.cset("file", library.m(builder.use("c"), "uleb")),
                module_builder.return_label("op"),
            ),
            library.if_(
                opcode_is(LNS_CONST_ADD_PC),
                library.cset(
                    "addr",
                    library.add(
                        library.cv("addr"),
                        module_builder.operator_mul(
                            module_builder.operator_div(
                                library.sub(library.int_(255), builder.use("opcode_base")), builder.use("line_range")
                            ),
                            builder.use("min_inst"),
                        ),
                    ),
                ),
                module_builder.return_label("op"),
            ),
            library.if_(
                opcode_is(LNS_FIXED_ADVANCE_PC),
                library.cset("addr", library.add(library.cv("addr"), library.m(builder.use("c"), "u16"))),
                module_builder.return_label("op"),
            ),
            # any other standard opcode: its operands (ULEB128s) skipped
            library.range_(
                library.get(builder.use("std_lens"), library.sub(builder.use("op"), library.int_(1))),
                "sk",
                library.drop(library.m(builder.use("c"), "uleb")),
            ),
        ]
        return module_builder.labeled(
            "prog",
            module_builder.loop(
                builder.sequence(
                    library.if_(
                        library.not_(library.lt(library.g(builder.use("c"), "pos"), builder.use("unit_end"))),
                        module_builder.return_label("prog"),
                    ),
                    read_u8("op"),
                    module_builder.labeled(
                        "op",
                        builder.sequence(
                            library.if_(
                                library.not_(library.lt(builder.use("op"), builder.use("opcode_base"))),
                                *special,
                                module_builder.return_label("op"),
                            ),
                            library.if_(
                                library.eq(builder.use("op"), library.int_(0)),
                                *extended,
                                module_builder.return_label("op"),
                            ),
                            *standard,
                        ),
                    ),
                )
            ),
        )

    def unit():
        return [
            builder.let("unit_len", library.m(builder.use("c"), "u32")),
            library.if_(library.eq(builder.use("unit_len"), library.int_(-1)), library.panic("a DWARF64 line table")),
            builder.let("unit_end", library.add(library.g(builder.use("c"), "pos"), builder.use("unit_len"))),
            builder.let("version", library.m(builder.use("c"), "u16")),
            library.if_(
                library.ne(builder.use("version"), library.int_(5)),
                library.panic("a line table of version ", library.to_s(builder.use("version"))),
            ),
            read_u8("address_size"),
            library.if_(
                library.ne(builder.use("address_size"), library.int_(4)),
                library.panic("a line table with addresses not 4 bytes"),
            ),
            read_u8("seg_size"),
            builder.let("header_len", library.m(builder.use("c"), "u32")),
            builder.let("prog_start", library.add(library.g(builder.use("c"), "pos"), builder.use("header_len"))),
            read_u8("min_inst"),
            read_u8("max_ops"),
            library.if_(
                library.ne(builder.use("max_ops"), library.int_(1)), library.panic("a line table of VLIW instructions")
            ),
            read_u8("default_is_stmt"),
            read_u8("line_base_u"),
            builder.let(
                "line_base",
                library.cond(
                    library.lt(builder.use("line_base_u"), library.int_(128)),
                    builder.use("line_base_u"),
                    library.sub(builder.use("line_base_u"), library.int_(256)),
                ),
            ),
            read_u8("line_range"),
            read_u8("opcode_base"),
            builder.let("std_lens", library.new_list("int")),
            library.range_(
                library.sub(builder.use("opcode_base"), library.int_(1)),
                "k",
                library.push(builder.use("std_lens"), library.m(builder.use("c"), "u8")),
            ),
            library.drop(library.call("entries", builder.tuple(builder.use("c"), library.a(0), library.a(1)))),
            builder.let("files", library.call("entries", builder.tuple(builder.use("c"), library.a(0), library.a(1)))),
            library.m(builder.use("c"), "seek", builder.use("prog_start")),
            library.cell("addr", library.int_(0)),
            library.cell("file", library.int_(1)),
            library.cell("line", library.int_(1)),
            program(),
            library.m(builder.use("c"), "seek", builder.use("unit_end")),
        ]

    library.func(
        "line_rows",
        ("tup", ("list", "byte"), ("list", "section")),
        ("list", "row"),
        lambda: [
            builder.let(
                "sec",
                library.unwrap(
                    library.call("find", builder.tuple(library.a(1), library.s(".debug_line"))),
                    "no .debug_line section",
                ),
            ),
            builder.let("c", _new_cursor(library, library.a(0), builder.field(builder.use("sec"), "content"))),
            builder.let("rows", library.new_list("row")),
            module_builder.labeled(
                "units",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.lt(library.g(builder.use("c"), "pos"), builder.field(builder.use("sec"), "end"))
                            ),
                            module_builder.return_label("units"),
                        ),
                        *unit(),
                    )
                ),
            ),
            library.ret(builder.use("rows")),
        ],
    )


def _order(library):
    """`order(keys)`: the indices of `keys` in ascending key order, equal keys in index order (a bottom-up merge
    sort)."""
    builder, module_builder = library.builder, library.module_builder

    def key(name):
        return library.get(builder.use("arg"), library.get(library.cv("src"), library.cv(name)))

    def minimum(left, right):
        return library.cond(library.lt(left, right), left, right)

    library.func(
        "order",
        ("list", "int"),
        ("list", "int"),
        lambda: [
            builder.let("n", library.len_(builder.use("arg"))),
            library.cell("src", library.new_list("int")),
            library.range_(builder.use("n"), "k", library.push(library.cv("src"), builder.use("k"))),
            library.cell("w", library.int_(1)),
            module_builder.labeled(
                "widths",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.cv("w"), builder.use("n"))),
                            module_builder.return_label("widths"),
                        ),
                        builder.let("dst", library.new_list("int")),
                        library.cell("lo", library.int_(0)),
                        module_builder.labeled(
                            "runs",
                            module_builder.loop(
                                builder.sequence(
                                    library.if_(
                                        library.not_(library.lt(library.cv("lo"), builder.use("n"))),
                                        module_builder.return_label("runs"),
                                    ),
                                    builder.let(
                                        "mid", minimum(library.add(library.cv("lo"), library.cv("w")), builder.use("n"))
                                    ),
                                    builder.let(
                                        "hi",
                                        minimum(
                                            library.add(
                                                library.cv("lo"),
                                                module_builder.operator_mul(library.cv("w"), library.int_(2)),
                                            ),
                                            builder.use("n"),
                                        ),
                                    ),
                                    library.cell("i", library.cv("lo")),
                                    library.cell("j", builder.use("mid")),
                                    module_builder.labeled(
                                        "merge",
                                        module_builder.loop(
                                            builder.sequence(
                                                library.if_(
                                                    library.not_(
                                                        library.or_(
                                                            library.lt(library.cv("i"), builder.use("mid")),
                                                            library.lt(library.cv("j"), builder.use("hi")),
                                                        )
                                                    ),
                                                    module_builder.return_label("merge"),
                                                ),
                                                library.ifel(
                                                    library.and_(
                                                        library.lt(library.cv("i"), builder.use("mid")),
                                                        library.or_(
                                                            library.not_(
                                                                library.lt(library.cv("j"), builder.use("hi"))
                                                            ),
                                                            module_builder.operator_le(key("i"), key("j")),
                                                        ),
                                                    ),
                                                    [
                                                        library.push(
                                                            builder.use("dst"),
                                                            library.get(library.cv("src"), library.cv("i")),
                                                        ),
                                                        library.cset(
                                                            "i", library.add(library.cv("i"), library.int_(1))
                                                        ),
                                                    ],
                                                    [
                                                        library.push(
                                                            builder.use("dst"),
                                                            library.get(library.cv("src"), library.cv("j")),
                                                        ),
                                                        library.cset(
                                                            "j", library.add(library.cv("j"), library.int_(1))
                                                        ),
                                                    ],
                                                ),
                                            )
                                        ),
                                    ),
                                    library.cset("lo", builder.use("hi")),
                                )
                            ),
                        ),
                        library.cset("src", builder.use("dst")),
                        library.cset("w", module_builder.operator_mul(library.cv("w"), library.int_(2))),
                    )
                ),
            ),
            library.ret(library.cv("src")),
        ],
    )


def _mappings(library):
    builder = library.builder

    def vlq(value):
        return builder.call(builder.lower(builder.field(builder.use("srcmap"), "vlq")), value)

    library.func(
        "mappings",
        ("tup", ("list", "row"), "int", "str"),
        "str",
        lambda: [
            builder.let("keys", library.new_list("int")),
            builder.let("vals", library.new_list("int")),
            library.each(
                library.a(0),
                "r",
                library.push(
                    builder.use("keys"), library.add(library.a(1), builder.field(builder.use("r"), "address"))
                ),
                library.push(
                    builder.use("vals"),
                    library.cond(
                        library.or_(
                            builder.field(builder.use("r"), "end"),
                            library.eq(builder.field(builder.use("r"), "line"), library.int_(0)),
                            library.not_(library.eq(builder.field(builder.use("r"), "file"), library.a(2))),
                        ),
                        library.int_(-1),
                        library.sub(builder.field(builder.use("r"), "line"), library.int_(1)),
                    ),
                ),
            ),
            builder.let("ord", library.call("order", builder.use("keys"))),
            builder.let("segs", library.new_list("str")),
            library.cell("pc", library.int_(0)),
            library.cell("pl", library.int_(0)),
            library.range_(
                library.len_(builder.use("ord")),
                "k",
                builder.let("at", library.get(builder.use("ord"), builder.use("k"))),
                builder.let("a", library.get(builder.use("keys"), builder.use("at"))),
                # the last row at an address is the one kept: the next in order has another address
                library.if_(
                    library.or_(
                        library.eq(library.add(builder.use("k"), library.int_(1)), library.len_(builder.use("ord"))),
                        library.ne(
                            library.get(
                                builder.use("keys"),
                                library.get(builder.use("ord"), library.add(builder.use("k"), library.int_(1))),
                            ),
                            builder.use("a"),
                        ),
                    ),
                    builder.let("v", library.get(builder.use("vals"), builder.use("at"))),
                    builder.let("col", vlq(library.sub(builder.use("a"), library.cv("pc")))),
                    library.cset("pc", builder.use("a")),
                    library.ifel(
                        library.lt(builder.use("v"), library.int_(0)),
                        [library.push(builder.use("segs"), builder.use("col"))],
                        [
                            library.push(
                                builder.use("segs"),
                                library.cat(
                                    builder.use("col"), "A", vlq(library.sub(builder.use("v"), library.cv("pl"))), "A"
                                ),
                            ),
                            library.cset("pl", builder.use("v")),
                        ],
                    ),
                ),
            ),
            library.ret(library.join(builder.use("segs"), ",")),
        ],
    )


def _strip(library):
    builder, module_builder = library.builder, library.module_builder

    def copy(destination, source):
        return library.each(source, "cb", library.push(destination, builder.use("cb")))

    library.func(
        "strip",
        ("tup", ("list", "byte"), ("list", "section"), "str"),
        ("list", "byte"),
        lambda: [
            builder.let("out", library.new_list("byte")),
            library.range_(
                library.int_(8), "k", library.push(builder.use("out"), library.get(library.a(0), builder.use("k")))
            ),
            library.each(
                library.a(1),
                "s",
                library.if_(
                    library.not_(
                        library.and_(
                            library.eq(builder.field(builder.use("s"), "id"), library.int_(0)),
                            library.call(
                                "has_prefix",
                                builder.tuple(builder.field(builder.use("s"), "name"), library.s(DEBUG_PREFIX)),
                            ),
                        )
                    ),
                    library.range_(
                        library.sub(builder.field(builder.use("s"), "end"), builder.field(builder.use("s"), "start")),
                        "k",
                        library.push(
                            builder.use("out"),
                            library.get(
                                library.a(0), library.add(builder.field(builder.use("s"), "start"), builder.use("k"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("nb", builder.call(module_builder.eval_str_utf8(), library.s(URL_SECTION))),
            builder.let("ub", builder.call(module_builder.eval_str_utf8(), library.a(2))),
            builder.let("payload", library.new_list("byte")),
            library.call("put_uleb", builder.tuple(builder.use("payload"), library.len_(builder.use("nb")))),
            copy(builder.use("payload"), builder.use("nb")),
            library.call("put_uleb", builder.tuple(builder.use("payload"), library.len_(builder.use("ub")))),
            copy(builder.use("payload"), builder.use("ub")),
            library.push(builder.use("out"), library.call("byte", library.int_(0))),
            library.call("put_uleb", builder.tuple(builder.use("out"), library.len_(builder.use("payload")))),
            copy(builder.use("out"), builder.use("payload")),
            library.ret(builder.use("out")),
        ],
    )


def _build(library):
    builder = library.builder
    library.record("input", [("wasm", ("list", "byte")), ("source", "str"), ("url", "str")])
    library.record("built", [("wasm", ("list", "byte")), ("map", "str")])
    library.func(
        "code",
        ("list", "section"),
        "int",
        lambda: [
            library.each(
                builder.use("arg"),
                "s",
                library.if_(
                    library.eq(builder.field(builder.use("s"), "id"), library.int_(SECTION_CODE)),
                    library.ret(builder.field(builder.use("s"), "payload")),
                ),
            ),
            library.panic("no code section"),
        ],
    )
    library.func(
        "build",
        "input",
        "built",
        lambda: [
            builder.let("secs", library.call("sections", library.arg("wasm"))),
            builder.let(
                "m",
                library.call(
                    "mappings",
                    builder.tuple(
                        library.call("line_rows", builder.tuple(library.arg("wasm"), builder.use("secs"))),
                        library.call("code", builder.use("secs")),
                        library.arg("source"),
                    ),
                ),
            ),
            library.ret(
                library.mk(
                    "built",
                    entry(
                        "wasm",
                        library.call(
                            "strip", builder.tuple(library.arg("wasm"), builder.use("secs"), library.arg("url"))
                        ),
                    ),
                    entry(
                        "map",
                        library.cat(
                            '{"version":3,"sources":[',
                            builder.call(builder.eval_builtin("str_to_json"), library.arg("source")),
                            '],"names":[],"mappings":"',
                            builder.use("m"),
                            '"}\n',
                        ),
                    ),
                )
            ),
        ],
    )


EXPORTS = ["byte", "sections", "line_rows", "mappings", "strip", "build"]


def module(builder):
    library = Lib(builder, "srcmap_wasm")
    _cursor(library)
    _helpers(library)
    _sections(library)
    _forms(library)
    _line_rows(library)
    _order(library)
    _mappings(library)
    _strip(library)
    _build(library)
    top = [builder.let("srcmap", builder.import_local("srcmap", srcmap.FILE))]
    top += library.emit()
    top.append(
        builder.return_(
            builder.record(
                entry("input_t", builder.field(builder.use("R_input"), "type")),
                *[entry(name, builder.field(builder.use("F_" + name), "func")) for name in EXPORTS],
            )
        )
    )
    return top
