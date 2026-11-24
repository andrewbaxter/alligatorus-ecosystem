"""source_map_wasm.atz: a linked wasm module's DWARF line table as a source map, and the module without its DWARF, on
the dynamic target (a build step's code). Bytes are `list(byte)` (signed; read as their unsigned values).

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

from ..source_builder import entry
from ..ormning.common import Library
from . import source_map

FILE = "source_map_wasm.atz"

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
            library.not_(library.less(library.inner("position"), library.length(library.inner("bytes")))),
            library.panic("read past the end"),
        ),
        builder.let(
            name,
            builder.module_builder.operator_and(
                _as_int(builder, library.get(library.inner("bytes"), library.inner("position"))), library.int_(255)
            ),
        ),
        builder.module_builder.set(library.inner("position"), library.add(library.inner("position"), library.int_(1))),
    ]


def _read_leb128(library, signed):
    """A LEB128 read (at most 32 bits)."""
    builder, module_builder = library.builder, library.module_builder
    label = library.label("leb128")
    out = [
        library.cell("result", library.int_(0)),
        library.cell("shift", library.int_(0)),
        library.cell("last", library.int_(0)),
        module_builder.labeled(
            label,
            module_builder.loop(
                builder.sequence(
                    library.if_(
                        module_builder.operator_gt(library.cell_value("shift"), library.int_(28)),
                        library.panic("LEB128 over 32 bits"),
                    ),
                    *_read(library, "byte"),
                    library.cell_set(
                        "result",
                        module_builder.operator_or(
                            library.cell_value("result"),
                            module_builder.operator_shl(
                                module_builder.operator_and(builder.use("byte"), library.int_(127)),
                                library.cell_value("shift"),
                            ),
                        ),
                    ),
                    library.cell_set("shift", library.add(library.cell_value("shift"), library.int_(7))),
                    library.cell_set("last", builder.use("byte")),
                    library.if_(
                        library.less(builder.use("byte"), library.int_(128)), module_builder.return_label(label)
                    ),
                )
            ),
        ),
    ]
    if signed:
        out.append(
            library.if_(
                library.and_(
                    library.less(library.cell_value("shift"), library.int_(32)),
                    library.not_equal(
                        module_builder.operator_and(library.cell_value("last"), library.int_(64)), library.int_(0)
                    ),
                ),
                library.cell_set(
                    "result",
                    module_builder.operator_or(
                        library.cell_value("result"),
                        module_builder.operator_shl(library.int_(-1), library.cell_value("shift")),
                    ),
                ),
            )
        )
    out.append(library.return_value(library.cell_value("result")))
    return out


def _cursor(library):
    """`cursor`: a read position in a byte list."""
    builder, module_builder = library.builder, library.module_builder
    library.object("cursor", [("bytes", ("list", "byte")), ("position", "int")], getters=["position"])
    library.method(
        "cursor", "u8", "()", "int", lambda: [*_read(library, "byte"), library.return_value(builder.use("byte"))]
    )
    library.method(
        "cursor",
        "u16",
        "()",
        "int",
        lambda: [
            *_read(library, "byte_0"),
            *_read(library, "byte_1"),
            library.return_value(
                module_builder.operator_or(
                    builder.use("byte_0"), module_builder.operator_shl(builder.use("byte_1"), library.int_(8))
                )
            ),
        ],
    )

    def u32():
        out = []
        for i in range(4):
            out += _read(library, "byte_" + str(i))
        value = builder.use("byte_0")
        for i in range(1, 4):
            value = module_builder.operator_or(
                value, module_builder.operator_shl(builder.use("byte_" + str(i)), library.int_(8 * i))
            )
        return out + [library.return_value(value)]

    library.method("cursor", "u32", "()", "int", u32)
    library.method("cursor", "uleb", "()", "int", lambda: _read_leb128(library, False))
    library.method("cursor", "sleb", "()", "int", lambda: _read_leb128(library, True))
    library.method(
        "cursor",
        "seek",
        "int",
        None,
        lambda: [builder.module_builder.set(library.inner("position"), builder.use("arg"))],
    )
    library.method(
        "cursor",
        "take",
        "int",
        ("list", "byte"),
        lambda: [
            library.if_(
                library.less(
                    library.length(library.inner("bytes")), library.add(library.inner("position"), builder.use("arg"))
                ),
                library.panic("read past the end"),
            ),
            builder.let("out", library.new_list("byte")),
            library.range_(
                builder.use("arg"),
                "i",
                library.push(
                    builder.use("out"),
                    library.get(library.inner("bytes"), library.add(library.inner("position"), builder.use("i"))),
                ),
            ),
            builder.module_builder.set(
                library.inner("position"), library.add(library.inner("position"), builder.use("arg"))
            ),
            library.return_value(builder.use("out")),
        ],
    )

    def c_string():
        label = library.label("c_string")
        return [
            builder.let("out", library.new_list("byte")),
            module_builder.labeled(
                label,
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.less(library.inner("position"), library.length(library.inner("bytes")))
                            ),
                            library.panic("unterminated string"),
                        ),
                        builder.let("raw", library.get(library.inner("bytes"), library.inner("position"))),
                        builder.module_builder.set(
                            library.inner("position"), library.add(library.inner("position"), library.int_(1))
                        ),
                        library.if_(
                            library.equal(_as_int(builder, builder.use("raw")), library.int_(0)),
                            module_builder.return_label(label),
                        ),
                        library.push(builder.use("out"), builder.use("raw")),
                    )
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ]

    library.method("cursor", "c_string", "()", "str", c_string)


def _new_cursor(library, bytes_, pos):
    return library.new("cursor", entry("bytes", bytes_), entry("position", pos))


def _helpers(library):
    builder, module_builder = library.builder, library.module_builder
    library.function(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            library.return_value(
                library.unwrap(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "a name is not UTF-8"
                )
            )
        ],
    )
    library.function(
        "has_prefix",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("string_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(0))),
            builder.let("prefix_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(1))),
            library.if_(
                library.less(library.length(builder.use("string_bytes")), library.length(builder.use("prefix_bytes"))),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(builder.use("prefix_bytes")),
                "i",
                library.if_(
                    library.not_equal(
                        library.get(builder.use("string_bytes"), builder.use("i")),
                        library.get(builder.use("prefix_bytes"), builder.use("i")),
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    # the byte of a value: its low 8 bits
    library.function(
        "byte",
        "int",
        "byte",
        lambda: [
            library.return_value(builder.call(builder.field(builder.use("arg"), "wrap"), module_builder.types_byte()))
        ],
    )
    library.function(
        "put_uleb",
        ("tup", ("list", "byte"), "int"),
        None,
        lambda: [
            library.cell("remaining", library.argument_element(1)),
            module_builder.labeled(
                "put",
                module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "digit", module_builder.operator_and(library.cell_value("remaining"), library.int_(127))
                        ),
                        library.cell_set(
                            "remaining", module_builder.operator_ushr(library.cell_value("remaining"), library.int_(7))
                        ),
                        library.if_else(
                            library.equal(library.cell_value("remaining"), library.int_(0)),
                            [
                                library.push(library.argument_element(0), library.call("byte", builder.use("digit"))),
                                module_builder.return_label("put"),
                            ],
                            [
                                library.push(
                                    library.argument_element(0),
                                    library.call(
                                        "byte", module_builder.operator_or(builder.use("digit"), library.int_(128))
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
    library.function(
        "sections",
        ("list", "byte"),
        ("list", "section"),
        lambda: [
            library.if_(
                library.less(library.length(builder.use("arg")), library.int_(8)), library.panic("not a wasm module")
            ),
            *[
                library.if_(
                    library.not_equal(
                        module_builder.operator_and(
                            _as_int(builder, library.get(builder.use("arg"), library.int_(i))), library.int_(255)
                        ),
                        library.int_(magic_byte),
                    ),
                    library.panic("not a wasm module"),
                )
                for i, magic_byte in enumerate(magic)
            ],
            builder.let("cursor", _new_cursor(library, builder.use("arg"), library.int_(8))),
            builder.let("out", library.new_list("section")),
            module_builder.labeled(
                "sections",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.less(
                                    library.accessor(builder.use("cursor"), "position"),
                                    library.length(builder.use("arg")),
                                )
                            ),
                            module_builder.return_label("sections"),
                        ),
                        builder.let("start", library.accessor(builder.use("cursor"), "position")),
                        builder.let("id", library.call_method(builder.use("cursor"), "u8")),
                        builder.let("size", library.call_method(builder.use("cursor"), "uleb")),
                        builder.let("payload", library.accessor(builder.use("cursor"), "position")),
                        builder.let("end", library.add(builder.use("payload"), builder.use("size"))),
                        library.if_(
                            library.less(library.length(builder.use("arg")), builder.use("end")),
                            library.panic("a section past the end"),
                        ),
                        library.cell("name", library.string("")),
                        library.if_(
                            library.equal(builder.use("id"), library.int_(0)),
                            library.cell_set("name", library.call("name", builder.use("cursor"))),
                        ),
                        library.push(
                            builder.use("out"),
                            library.make_record(
                                "section",
                                entry("id", builder.use("id")),
                                entry("name", library.cell_value("name")),
                                entry("start", builder.use("start")),
                                entry("payload", builder.use("payload")),
                                entry("content", library.accessor(builder.use("cursor"), "position")),
                                entry("end", builder.use("end")),
                            ),
                        ),
                        library.call_method(builder.use("cursor"), "seek", builder.use("end")),
                    )
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )
    library.function(
        "name",
        "cursor",
        "str",
        lambda: [
            library.return_value(
                library.call(
                    "utf8",
                    library.call_method(builder.use("arg"), "take", library.call_method(builder.use("arg"), "uleb")),
                )
            )
        ],
    )
    library.function(
        "find",
        ("tup", ("list", "section"), "str"),
        ("opt", "section"),
        lambda: [
            library.each(
                library.argument_element(0),
                "section",
                library.if_(
                    library.and_(
                        library.equal(builder.field(builder.use("section"), "id"), library.int_(0)),
                        library.equal(builder.field(builder.use("section"), "name"), library.argument_element(1)),
                    ),
                    library.return_value(library.some("section", builder.use("section"))),
                ),
            ),
            library.return_value(library.none("section")),
        ],
    )


def _forms(library):
    """Reading the attribute forms of the line table header's entries: `form_string((cursor, form, bytes, sections))`
    a string-valued one, `form_skip((cursor, form))` any other."""
    builder = library.builder

    def string_section(name):
        return library.unwrap(
            library.call("find", builder.tuple(library.argument_element(3), library.string(name))),
            "no " + name + " section",
        )

    def in_section(name):
        return [
            builder.let("section", string_section(name)),
            builder.let("offset", library.call_method(library.argument_element(0), "u32")),
            library.return_value(
                library.call_method(
                    _new_cursor(
                        library,
                        library.argument_element(2),
                        library.add(builder.field(builder.use("section"), "content"), builder.use("offset")),
                    ),
                    "c_string",
                )
            ),
        ]

    library.function(
        "form_string",
        ("tup", "cursor", "int", ("list", "byte"), ("list", "section")),
        "str",
        lambda: [
            library.if_(
                library.equal(library.argument_element(1), library.int_(FORM_STRING)),
                library.return_value(library.call_method(library.argument_element(0), "c_string")),
            ),
            library.if_(
                library.equal(library.argument_element(1), library.int_(FORM_LINE_STRP)), *in_section(".debug_line_str")
            ),
            library.if_(library.equal(library.argument_element(1), library.int_(FORM_STRP)), *in_section(".debug_str")),
            library.panic("unsupported string form ", library.to_string(library.argument_element(1))),
        ],
    )
    library.function(
        "form_skip",
        ("tup", "cursor", "int"),
        None,
        lambda: [
            library.if_(
                library.equal(library.argument_element(1), library.int_(FORM_STRING)),
                library.drop(library.call_method(library.argument_element(0), "c_string")),
                library.return_nothing(),
            ),
            library.if_(
                library.equal(library.argument_element(1), library.int_(FORM_UDATA)),
                library.drop(library.call_method(library.argument_element(0), "uleb")),
                library.return_nothing(),
            ),
            library.if_(
                library.equal(library.argument_element(1), library.int_(FORM_BLOCK)),
                library.drop(
                    library.call_method(
                        library.argument_element(0), "take", library.call_method(library.argument_element(0), "uleb")
                    )
                ),
                library.return_nothing(),
            ),
            *[
                library.if_(
                    library.equal(library.argument_element(1), library.int_(form)),
                    library.drop(library.call_method(library.argument_element(0), "take", library.int_(size))),
                    library.return_nothing(),
                )
                for form, size in sorted({**FORM_FIXED, FORM_LINE_STRP: 4, FORM_STRP: 4}.items())
            ],
            library.panic("unsupported form ", library.to_string(library.argument_element(1))),
        ],
    )
    # the entries of a directory or file table: each one's path (DW_LNCT_path)
    library.function(
        "entries",
        ("tup", "cursor", ("list", "byte"), ("list", "section")),
        ("list", "str"),
        lambda: [
            builder.let("cursor", library.argument_element(0)),
            builder.let("kinds", library.new_list("int")),
            builder.let("forms", library.new_list("int")),
            # (a range's count is evaluated each round: the counts are read first)
            builder.let("format_count", library.call_method(builder.use("cursor"), "u8")),
            library.range_(
                builder.use("format_count"),
                "i",
                library.push(builder.use("kinds"), library.call_method(builder.use("cursor"), "uleb")),
                library.push(builder.use("forms"), library.call_method(builder.use("cursor"), "uleb")),
            ),
            builder.let("out", library.new_list("str")),
            builder.let("entry_count", library.call_method(builder.use("cursor"), "uleb")),
            library.range_(
                builder.use("entry_count"),
                "entry_index",
                library.cell("path", library.none("str")),
                library.range_(
                    library.length(builder.use("kinds")),
                    "format_index",
                    builder.let("form", library.get(builder.use("forms"), builder.use("format_index"))),
                    library.if_else(
                        library.equal(
                            library.get(builder.use("kinds"), builder.use("format_index")), library.int_(LNCT_PATH)
                        ),
                        [
                            library.cell_set(
                                "path",
                                library.some(
                                    "str",
                                    library.call(
                                        "form_string",
                                        builder.tuple(
                                            builder.use("cursor"),
                                            builder.use("form"),
                                            library.argument_element(1),
                                            library.argument_element(2),
                                        ),
                                    ),
                                ),
                            )
                        ],
                        [library.call("form_skip", builder.tuple(builder.use("cursor"), builder.use("form")))],
                    ),
                ),
                library.push(
                    builder.use("out"), library.unwrap(library.cell_value("path"), "a line table entry without a path")
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )


def _line_rows(library):
    builder, module_builder = library.builder, library.module_builder
    library.record("row", [("address", "int"), ("file", "str"), ("line", "int"), ("end", "bool")])

    def read_u8(name):
        return builder.let(name, library.call_method(builder.use("cursor"), "u8"))

    def emit(end):
        return [
            library.if_(
                library.not_(library.less(library.cell_value("file"), library.length(builder.use("files")))),
                library.panic(
                    "a row of file ",
                    library.to_string(library.cell_value("file")),
                    " of ",
                    library.to_string(library.length(builder.use("files"))),
                ),
            ),
            library.push(
                builder.use("rows"),
                library.make_record(
                    "row",
                    entry("address", library.cell_value("address")),
                    entry("file", library.get(builder.use("files"), library.cell_value("file"))),
                    entry("line", library.cell_value("line")),
                    entry("end", library.true() if end else library.false()),
                ),
            ),
        ]

    def reset():
        return [
            library.cell_set("address", library.int_(0)),
            library.cell_set("file", library.int_(1)),
            library.cell_set("line", library.int_(1)),
        ]

    def opcode_is(opcode):
        return library.equal(builder.use("opcode"), library.int_(opcode))

    def program():
        """The opcodes of one unit's program, until its end."""
        special = [
            builder.let("adjusted", library.sub(builder.use("opcode"), builder.use("opcode_base"))),
            library.cell_set(
                "address",
                library.add(
                    library.cell_value("address"),
                    module_builder.operator_mul(
                        module_builder.operator_div(builder.use("adjusted"), builder.use("line_range")),
                        builder.use("minimum_instruction_length"),
                    ),
                ),
            ),
            library.cell_set(
                "line",
                library.add(
                    library.cell_value("line"),
                    library.add(
                        builder.use("line_base"),
                        module_builder.operator_mod(builder.use("adjusted"), builder.use("line_range")),
                    ),
                ),
            ),
            *emit(False),
        ]
        extended = [
            builder.let("extended_length", library.call_method(builder.use("cursor"), "uleb")),
            builder.let(
                "extended_end",
                library.add(library.accessor(builder.use("cursor"), "position"), builder.use("extended_length")),
            ),
            builder.let("extended_opcode", library.call_method(builder.use("cursor"), "u8")),
            library.if_(
                library.equal(builder.use("extended_opcode"), library.int_(LNE_END_SEQUENCE)), *emit(True), *reset()
            ),
            library.if_(
                library.equal(builder.use("extended_opcode"), library.int_(LNE_SET_ADDRESS)),
                library.cell_set("address", library.call_method(builder.use("cursor"), "u32")),
            ),
            library.call_method(builder.use("cursor"), "seek", builder.use("extended_end")),
        ]
        standard = [
            library.if_(opcode_is(LNS_COPY), *emit(False), module_builder.return_label("opcode")),
            library.if_(
                opcode_is(LNS_ADVANCE_PC),
                library.cell_set(
                    "address",
                    library.add(
                        library.cell_value("address"),
                        module_builder.operator_mul(
                            library.call_method(builder.use("cursor"), "uleb"),
                            builder.use("minimum_instruction_length"),
                        ),
                    ),
                ),
                module_builder.return_label("opcode"),
            ),
            library.if_(
                opcode_is(LNS_ADVANCE_LINE),
                library.cell_set(
                    "line", library.add(library.cell_value("line"), library.call_method(builder.use("cursor"), "sleb"))
                ),
                module_builder.return_label("opcode"),
            ),
            library.if_(
                opcode_is(LNS_SET_FILE),
                library.cell_set("file", library.call_method(builder.use("cursor"), "uleb")),
                module_builder.return_label("opcode"),
            ),
            library.if_(
                opcode_is(LNS_CONST_ADD_PC),
                library.cell_set(
                    "address",
                    library.add(
                        library.cell_value("address"),
                        module_builder.operator_mul(
                            module_builder.operator_div(
                                library.sub(library.int_(255), builder.use("opcode_base")), builder.use("line_range")
                            ),
                            builder.use("minimum_instruction_length"),
                        ),
                    ),
                ),
                module_builder.return_label("opcode"),
            ),
            library.if_(
                opcode_is(LNS_FIXED_ADVANCE_PC),
                library.cell_set(
                    "address",
                    library.add(library.cell_value("address"), library.call_method(builder.use("cursor"), "u16")),
                ),
                module_builder.return_label("opcode"),
            ),
            # any other standard opcode: its operands (ULEB128s) skipped
            library.range_(
                library.get(builder.use("standard_lengths"), library.sub(builder.use("opcode"), library.int_(1))),
                "operand",
                library.drop(library.call_method(builder.use("cursor"), "uleb")),
            ),
        ]
        return module_builder.labeled(
            "program",
            module_builder.loop(
                builder.sequence(
                    library.if_(
                        library.not_(
                            library.less(library.accessor(builder.use("cursor"), "position"), builder.use("unit_end"))
                        ),
                        module_builder.return_label("program"),
                    ),
                    read_u8("opcode"),
                    module_builder.labeled(
                        "opcode",
                        builder.sequence(
                            library.if_(
                                library.not_(library.less(builder.use("opcode"), builder.use("opcode_base"))),
                                *special,
                                module_builder.return_label("opcode"),
                            ),
                            library.if_(
                                library.equal(builder.use("opcode"), library.int_(0)),
                                *extended,
                                module_builder.return_label("opcode"),
                            ),
                            *standard,
                        ),
                    ),
                )
            ),
        )

    def unit():
        return [
            builder.let("unit_length", library.call_method(builder.use("cursor"), "u32")),
            library.if_(
                library.equal(builder.use("unit_length"), library.int_(-1)), library.panic("a DWARF64 line table")
            ),
            builder.let(
                "unit_end", library.add(library.accessor(builder.use("cursor"), "position"), builder.use("unit_length"))
            ),
            builder.let("version", library.call_method(builder.use("cursor"), "u16")),
            library.if_(
                library.not_equal(builder.use("version"), library.int_(5)),
                library.panic("a line table of version ", library.to_string(builder.use("version"))),
            ),
            read_u8("address_size"),
            library.if_(
                library.not_equal(builder.use("address_size"), library.int_(4)),
                library.panic("a line table with addresses not 4 bytes"),
            ),
            read_u8("segment_selector_size"),
            builder.let("header_length", library.call_method(builder.use("cursor"), "u32")),
            builder.let(
                "program_start",
                library.add(library.accessor(builder.use("cursor"), "position"), builder.use("header_length")),
            ),
            read_u8("minimum_instruction_length"),
            read_u8("maximum_operations_per_instruction"),
            library.if_(
                library.not_equal(builder.use("maximum_operations_per_instruction"), library.int_(1)),
                library.panic("a line table of VLIW instructions"),
            ),
            read_u8("default_is_stmt"),
            read_u8("line_base_unsigned"),
            builder.let(
                "line_base",
                library.if_value(
                    library.less(builder.use("line_base_unsigned"), library.int_(128)),
                    builder.use("line_base_unsigned"),
                    library.sub(builder.use("line_base_unsigned"), library.int_(256)),
                ),
            ),
            read_u8("line_range"),
            read_u8("opcode_base"),
            builder.let("standard_lengths", library.new_list("int")),
            library.range_(
                library.sub(builder.use("opcode_base"), library.int_(1)),
                "i",
                library.push(builder.use("standard_lengths"), library.call_method(builder.use("cursor"), "u8")),
            ),
            library.drop(
                library.call(
                    "entries",
                    builder.tuple(builder.use("cursor"), library.argument_element(0), library.argument_element(1)),
                )
            ),
            builder.let(
                "files",
                library.call(
                    "entries",
                    builder.tuple(builder.use("cursor"), library.argument_element(0), library.argument_element(1)),
                ),
            ),
            library.call_method(builder.use("cursor"), "seek", builder.use("program_start")),
            library.cell("address", library.int_(0)),
            library.cell("file", library.int_(1)),
            library.cell("line", library.int_(1)),
            program(),
            library.call_method(builder.use("cursor"), "seek", builder.use("unit_end")),
        ]

    library.function(
        "line_rows",
        ("tup", ("list", "byte"), ("list", "section")),
        ("list", "row"),
        lambda: [
            builder.let(
                "section",
                library.unwrap(
                    library.call("find", builder.tuple(library.argument_element(1), library.string(".debug_line"))),
                    "no .debug_line section",
                ),
            ),
            builder.let(
                "cursor",
                _new_cursor(library, library.argument_element(0), builder.field(builder.use("section"), "content")),
            ),
            builder.let("rows", library.new_list("row")),
            module_builder.labeled(
                "units",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(
                                library.less(
                                    library.accessor(builder.use("cursor"), "position"),
                                    builder.field(builder.use("section"), "end"),
                                )
                            ),
                            module_builder.return_label("units"),
                        ),
                        *unit(),
                    )
                ),
            ),
            library.return_value(builder.use("rows")),
        ],
    )


def _order(library):
    """`order(keys)`: the indices of `keys` in ascending key order, equal keys in index order (a bottom-up merge
    sort)."""
    builder, module_builder = library.builder, library.module_builder

    def key(name):
        return library.get(builder.use("arg"), library.get(library.cell_value("source"), library.cell_value(name)))

    def minimum(left, right):
        return library.if_value(library.less(left, right), left, right)

    library.function(
        "order",
        ("list", "int"),
        ("list", "int"),
        lambda: [
            builder.let("count", library.length(builder.use("arg"))),
            library.cell("source", library.new_list("int")),
            library.range_(
                builder.use("count"), "index", library.push(library.cell_value("source"), builder.use("index"))
            ),
            library.cell("width", library.int_(1)),
            module_builder.labeled(
                "widths",
                module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.less(library.cell_value("width"), builder.use("count"))),
                            module_builder.return_label("widths"),
                        ),
                        builder.let("destination", library.new_list("int")),
                        library.cell("low", library.int_(0)),
                        module_builder.labeled(
                            "runs",
                            module_builder.loop(
                                builder.sequence(
                                    library.if_(
                                        library.not_(library.less(library.cell_value("low"), builder.use("count"))),
                                        module_builder.return_label("runs"),
                                    ),
                                    builder.let(
                                        "middle",
                                        minimum(
                                            library.add(library.cell_value("low"), library.cell_value("width")),
                                            builder.use("count"),
                                        ),
                                    ),
                                    builder.let(
                                        "high",
                                        minimum(
                                            library.add(
                                                library.cell_value("low"),
                                                module_builder.operator_mul(
                                                    library.cell_value("width"), library.int_(2)
                                                ),
                                            ),
                                            builder.use("count"),
                                        ),
                                    ),
                                    library.cell("i", library.cell_value("low")),
                                    library.cell("j", builder.use("middle")),
                                    module_builder.labeled(
                                        "merge",
                                        module_builder.loop(
                                            builder.sequence(
                                                library.if_(
                                                    library.not_(
                                                        library.or_(
                                                            library.less(
                                                                library.cell_value("i"), builder.use("middle")
                                                            ),
                                                            library.less(library.cell_value("j"), builder.use("high")),
                                                        )
                                                    ),
                                                    module_builder.return_label("merge"),
                                                ),
                                                library.if_else(
                                                    library.and_(
                                                        library.less(library.cell_value("i"), builder.use("middle")),
                                                        library.or_(
                                                            library.not_(
                                                                library.less(
                                                                    library.cell_value("j"), builder.use("high")
                                                                )
                                                            ),
                                                            module_builder.operator_le(key("i"), key("j")),
                                                        ),
                                                    ),
                                                    [
                                                        library.push(
                                                            builder.use("destination"),
                                                            library.get(
                                                                library.cell_value("source"), library.cell_value("i")
                                                            ),
                                                        ),
                                                        library.cell_set(
                                                            "i", library.add(library.cell_value("i"), library.int_(1))
                                                        ),
                                                    ],
                                                    [
                                                        library.push(
                                                            builder.use("destination"),
                                                            library.get(
                                                                library.cell_value("source"), library.cell_value("j")
                                                            ),
                                                        ),
                                                        library.cell_set(
                                                            "j", library.add(library.cell_value("j"), library.int_(1))
                                                        ),
                                                    ],
                                                ),
                                            )
                                        ),
                                    ),
                                    library.cell_set("low", builder.use("high")),
                                )
                            ),
                        ),
                        library.cell_set("source", builder.use("destination")),
                        library.cell_set(
                            "width", module_builder.operator_mul(library.cell_value("width"), library.int_(2))
                        ),
                    )
                ),
            ),
            library.return_value(library.cell_value("source")),
        ],
    )


def _mappings(library):
    builder = library.builder

    def vlq(value):
        return builder.call(builder.lower(builder.field(builder.use("srcmap"), "vlq")), value)

    library.function(
        "mappings",
        ("tup", ("list", "row"), "int", "str"),
        "str",
        lambda: [
            builder.let("keys", library.new_list("int")),
            builder.let("values", library.new_list("int")),
            library.each(
                library.argument_element(0),
                "row",
                library.push(
                    builder.use("keys"),
                    library.add(library.argument_element(1), builder.field(builder.use("row"), "address")),
                ),
                library.push(
                    builder.use("values"),
                    library.if_value(
                        library.or_(
                            builder.field(builder.use("row"), "end"),
                            library.equal(builder.field(builder.use("row"), "line"), library.int_(0)),
                            library.not_(
                                library.equal(builder.field(builder.use("row"), "file"), library.argument_element(2))
                            ),
                        ),
                        library.int_(-1),
                        library.sub(builder.field(builder.use("row"), "line"), library.int_(1)),
                    ),
                ),
            ),
            builder.let("sorted_indices", library.call("order", builder.use("keys"))),
            builder.let("segments", library.new_list("str")),
            library.cell("previous_address", library.int_(0)),
            library.cell("previous_line", library.int_(0)),
            library.range_(
                library.length(builder.use("sorted_indices")),
                "i",
                builder.let("at", library.get(builder.use("sorted_indices"), builder.use("i"))),
                builder.let("address", library.get(builder.use("keys"), builder.use("at"))),
                # the last row at an address is the one kept: the next in order has another address
                library.if_(
                    library.or_(
                        library.equal(
                            library.add(builder.use("i"), library.int_(1)),
                            library.length(builder.use("sorted_indices")),
                        ),
                        library.not_equal(
                            library.get(
                                builder.use("keys"),
                                library.get(
                                    builder.use("sorted_indices"), library.add(builder.use("i"), library.int_(1))
                                ),
                            ),
                            builder.use("address"),
                        ),
                    ),
                    builder.let("value", library.get(builder.use("values"), builder.use("at"))),
                    builder.let(
                        "column", vlq(library.sub(builder.use("address"), library.cell_value("previous_address")))
                    ),
                    library.cell_set("previous_address", builder.use("address")),
                    library.if_else(
                        library.less(builder.use("value"), library.int_(0)),
                        [library.push(builder.use("segments"), builder.use("column"))],
                        [
                            library.push(
                                builder.use("segments"),
                                library.concatenate(
                                    builder.use("column"),
                                    "A",
                                    vlq(library.sub(builder.use("value"), library.cell_value("previous_line"))),
                                    "A",
                                ),
                            ),
                            library.cell_set("previous_line", builder.use("value")),
                        ],
                    ),
                ),
            ),
            library.return_value(library.join(builder.use("segments"), ",")),
        ],
    )


def _strip(library):
    builder, module_builder = library.builder, library.module_builder

    def copy(destination, source):
        return library.each(source, "copied_byte", library.push(destination, builder.use("copied_byte")))

    library.function(
        "strip",
        ("tup", ("list", "byte"), ("list", "section"), "str"),
        ("list", "byte"),
        lambda: [
            builder.let("out", library.new_list("byte")),
            library.range_(
                library.int_(8),
                "i",
                library.push(builder.use("out"), library.get(library.argument_element(0), builder.use("i"))),
            ),
            library.each(
                library.argument_element(1),
                "section",
                library.if_(
                    library.not_(
                        library.and_(
                            library.equal(builder.field(builder.use("section"), "id"), library.int_(0)),
                            library.call(
                                "has_prefix",
                                builder.tuple(
                                    builder.field(builder.use("section"), "name"), library.string(DEBUG_PREFIX)
                                ),
                            ),
                        )
                    ),
                    library.range_(
                        library.sub(
                            builder.field(builder.use("section"), "end"), builder.field(builder.use("section"), "start")
                        ),
                        "i",
                        library.push(
                            builder.use("out"),
                            library.get(
                                library.argument_element(0),
                                library.add(builder.field(builder.use("section"), "start"), builder.use("i")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("name_bytes", builder.call(module_builder.eval_str_utf8(), library.string(URL_SECTION))),
            builder.let("url_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(2))),
            builder.let("payload", library.new_list("byte")),
            library.call("put_uleb", builder.tuple(builder.use("payload"), library.length(builder.use("name_bytes")))),
            copy(builder.use("payload"), builder.use("name_bytes")),
            library.call("put_uleb", builder.tuple(builder.use("payload"), library.length(builder.use("url_bytes")))),
            copy(builder.use("payload"), builder.use("url_bytes")),
            library.push(builder.use("out"), library.call("byte", library.int_(0))),
            library.call("put_uleb", builder.tuple(builder.use("out"), library.length(builder.use("payload")))),
            copy(builder.use("out"), builder.use("payload")),
            library.return_value(builder.use("out")),
        ],
    )


def _build(library):
    builder = library.builder
    library.record("input", [("wasm", ("list", "byte")), ("source", "str"), ("url", "str")])
    library.record("built", [("wasm", ("list", "byte")), ("map", "str")])
    library.function(
        "code",
        ("list", "section"),
        "int",
        lambda: [
            library.each(
                builder.use("arg"),
                "section",
                library.if_(
                    library.equal(builder.field(builder.use("section"), "id"), library.int_(SECTION_CODE)),
                    library.return_value(builder.field(builder.use("section"), "payload")),
                ),
            ),
            library.panic("no code section"),
        ],
    )
    library.function(
        "build",
        "input",
        "built",
        lambda: [
            builder.let("sections", library.call("sections", library.arg("wasm"))),
            builder.let(
                "source_mappings",
                library.call(
                    "mappings",
                    builder.tuple(
                        library.call("line_rows", builder.tuple(library.arg("wasm"), builder.use("sections"))),
                        library.call("code", builder.use("sections")),
                        library.arg("source"),
                    ),
                ),
            ),
            library.return_value(
                library.make_record(
                    "built",
                    entry(
                        "wasm",
                        library.call(
                            "strip", builder.tuple(library.arg("wasm"), builder.use("sections"), library.arg("url"))
                        ),
                    ),
                    entry(
                        "map",
                        library.concatenate(
                            '{"version":3,"sources":[',
                            builder.call(builder.eval_builtin("str_to_json"), library.arg("source")),
                            '],"names":[],"mappings":"',
                            builder.use("source_mappings"),
                            '"}\n',
                        ),
                    ),
                )
            ),
        ],
    )


EXPORTS = ["byte", "sections", "line_rows", "mappings", "strip", "build"]


def module(builder):
    library = Library(builder, "srcmap_wasm")
    _cursor(library)
    _helpers(library)
    _sections(library)
    _forms(library)
    _line_rows(library)
    _order(library)
    _mappings(library)
    _strip(library)
    _build(library)
    top = [builder.let("srcmap", builder.import_local("srcmap", source_map.FILE))]
    top += library.emit()
    top.append(
        builder.return_(
            builder.record(
                entry("input_type", builder.field(builder.use("record_input"), "type")),
                *[entry(name, builder.field(builder.use("function_" + name), "func")) for name in EXPORTS],
            )
        )
    )
    return top
