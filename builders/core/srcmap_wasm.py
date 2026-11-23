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


def _i(builder, x):
    return builder.module_builder.as_(x, builder.module_builder.types_int())


def _read(L, name):
    """Statements reading the cursor's next byte into `name`, as its unsigned value."""
    builder = L.builder
    return [
        L.if_(L.not_(L.lt(L.inner("pos"), L.len_(L.inner("bytes")))), L.panic("read past the end")),
        builder.let(
            name, builder.module_builder.operator_and(_i(builder, L.get(L.inner("bytes"), L.inner("pos"))), L.int_(255))
        ),
        builder.module_builder.set(L.inner("pos"), L.add(L.inner("pos"), L.int_(1))),
    ]


def _leb(L, signed):
    """A LEB128 read (at most 32 bits)."""
    builder, mb = L.builder, L.module_builder
    lbl = L.label("leb")
    out = [
        L.cell("r", L.int_(0)),
        L.cell("sh", L.int_(0)),
        L.cell("last", L.int_(0)),
        mb.labeled(
            lbl,
            mb.loop(
                builder.sequence(
                    L.if_(mb.operator_gt(L.cv("sh"), L.int_(28)), L.panic("LEB128 over 32 bits")),
                    *_read(L, "x"),
                    L.cset(
                        "r",
                        mb.operator_or(
                            L.cv("r"), mb.operator_shl(mb.operator_and(builder.use("x"), L.int_(127)), L.cv("sh"))
                        ),
                    ),
                    L.cset("sh", L.add(L.cv("sh"), L.int_(7))),
                    L.cset("last", builder.use("x")),
                    L.if_(L.lt(builder.use("x"), L.int_(128)), mb.return_label(lbl)),
                )
            ),
        ),
    ]
    if signed:
        out.append(
            L.if_(
                L.and_(
                    L.lt(L.cv("sh"), L.int_(32)),
                    L.ne(mb.operator_and(L.cv("last"), L.int_(64)), L.int_(0)),
                ),
                L.cset("r", mb.operator_or(L.cv("r"), mb.operator_shl(L.int_(-1), L.cv("sh")))),
            )
        )
    out.append(L.ret(L.cv("r")))
    return out


def _cursor(L):
    """`cur`: a read position in a byte list."""
    builder, mb = L.builder, L.module_builder
    L.obj("cur", [("bytes", ("list", "byte")), ("pos", "int")], getters=["pos"])
    L.method("cur", "u8", "()", "int", lambda: [*_read(L, "x"), L.ret(builder.use("x"))])
    L.method(
        "cur",
        "u16",
        "()",
        "int",
        lambda: [
            *_read(L, "x0"),
            *_read(L, "x1"),
            L.ret(mb.operator_or(builder.use("x0"), mb.operator_shl(builder.use("x1"), L.int_(8)))),
        ],
    )

    def u32():
        out = []
        for k in range(4):
            out += _read(L, "x" + str(k))
        value = builder.use("x0")
        for k in range(1, 4):
            value = mb.operator_or(value, mb.operator_shl(builder.use("x" + str(k)), L.int_(8 * k)))
        return out + [L.ret(value)]

    L.method("cur", "u32", "()", "int", u32)
    L.method("cur", "uleb", "()", "int", lambda: _leb(L, False))
    L.method("cur", "sleb", "()", "int", lambda: _leb(L, True))
    L.method("cur", "seek", "int", None, lambda: [builder.module_builder.set(L.inner("pos"), builder.use("arg"))])
    L.method(
        "cur",
        "take",
        "int",
        ("list", "byte"),
        lambda: [
            L.if_(
                L.lt(L.len_(L.inner("bytes")), L.add(L.inner("pos"), builder.use("arg"))),
                L.panic("read past the end"),
            ),
            builder.let("out", L.new_list("byte")),
            L.range_(
                builder.use("arg"),
                "k",
                L.push(builder.use("out"), L.get(L.inner("bytes"), L.add(L.inner("pos"), builder.use("k")))),
            ),
            builder.module_builder.set(L.inner("pos"), L.add(L.inner("pos"), builder.use("arg"))),
            L.ret(builder.use("out")),
        ],
    )

    def cstr():
        lbl = L.label("cs")
        return [
            builder.let("out", L.new_list("byte")),
            mb.labeled(
                lbl,
                mb.loop(
                    builder.sequence(
                        L.if_(L.not_(L.lt(L.inner("pos"), L.len_(L.inner("bytes")))), L.panic("unterminated string")),
                        builder.let("raw", L.get(L.inner("bytes"), L.inner("pos"))),
                        builder.module_builder.set(L.inner("pos"), L.add(L.inner("pos"), L.int_(1))),
                        L.if_(L.eq(_i(builder, builder.use("raw")), L.int_(0)), mb.return_label(lbl)),
                        L.push(builder.use("out"), builder.use("raw")),
                    )
                ),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ]

    L.method("cur", "cstr", "()", "str", cstr)


def _cur(L, bytes_, pos):
    return L.new("cur", entry("bytes", bytes_), entry("pos", pos))


def _helpers(L):
    builder, mb = L.builder, L.module_builder
    L.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            L.ret(
                L.unwrap(builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "a name is not UTF-8")
            )
        ],
    )
    L.func(
        "has_prefix",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("sb", builder.call(mb.eval_str_utf8(), L.a(0))),
            builder.let("pb", builder.call(mb.eval_str_utf8(), L.a(1))),
            L.if_(L.lt(L.len_(builder.use("sb")), L.len_(builder.use("pb"))), L.ret(L.false())),
            L.range_(
                L.len_(builder.use("pb")),
                "k",
                L.if_(
                    L.ne(L.get(builder.use("sb"), builder.use("k")), L.get(builder.use("pb"), builder.use("k"))),
                    L.ret(L.false()),
                ),
            ),
            L.ret(L.true()),
        ],
    )
    # the byte of a value: its low 8 bits
    L.func(
        "byte",
        "int",
        "byte",
        lambda: [L.ret(builder.call(builder.field(builder.use("arg"), "wrap"), mb.types_byte()))],
    )
    L.func(
        "put_uleb",
        ("tup", ("list", "byte"), "int"),
        None,
        lambda: [
            L.cell("v", L.a(1)),
            mb.labeled(
                "pu",
                mb.loop(
                    builder.sequence(
                        builder.let("d", mb.operator_and(L.cv("v"), L.int_(127))),
                        L.cset("v", mb.operator_ushr(L.cv("v"), L.int_(7))),
                        L.ifel(
                            L.eq(L.cv("v"), L.int_(0)),
                            [L.push(L.a(0), L.call("byte", builder.use("d"))), mb.return_label("pu")],
                            [L.push(L.a(0), L.call("byte", mb.operator_or(builder.use("d"), L.int_(128))))],
                        ),
                    )
                ),
            ),
        ],
    )


def _sections(L):
    builder, mb = L.builder, L.module_builder
    L.record(
        "section",
        [("id", "int"), ("name", "str"), ("start", "int"), ("payload", "int"), ("content", "int"), ("end", "int")],
    )
    magic = [0x00, 0x61, 0x73, 0x6D, 0x01, 0x00, 0x00, 0x00]
    L.func(
        "sections",
        ("list", "byte"),
        ("list", "section"),
        lambda: [
            L.if_(L.lt(L.len_(builder.use("arg")), L.int_(8)), L.panic("not a wasm module")),
            *[
                L.if_(
                    L.ne(mb.operator_and(_i(builder, L.get(builder.use("arg"), L.int_(k))), L.int_(255)), L.int_(b)),
                    L.panic("not a wasm module"),
                )
                for k, b in enumerate(magic)
            ],
            builder.let("c", _cur(L, builder.use("arg"), L.int_(8))),
            builder.let("out", L.new_list("section")),
            mb.labeled(
                "secs",
                mb.loop(
                    builder.sequence(
                        L.if_(
                            L.not_(L.lt(L.g(builder.use("c"), "pos"), L.len_(builder.use("arg")))),
                            mb.return_label("secs"),
                        ),
                        builder.let("start", L.g(builder.use("c"), "pos")),
                        builder.let("id", L.m(builder.use("c"), "u8")),
                        builder.let("size", L.m(builder.use("c"), "uleb")),
                        builder.let("payload", L.g(builder.use("c"), "pos")),
                        builder.let("end", L.add(builder.use("payload"), builder.use("size"))),
                        L.if_(L.lt(L.len_(builder.use("arg")), builder.use("end")), L.panic("a section past the end")),
                        L.cell("name", L.s("")),
                        L.if_(L.eq(builder.use("id"), L.int_(0)), L.cset("name", L.call("name", builder.use("c")))),
                        L.push(
                            builder.use("out"),
                            L.mk(
                                "section",
                                entry("id", builder.use("id")),
                                entry("name", L.cv("name")),
                                entry("start", builder.use("start")),
                                entry("payload", builder.use("payload")),
                                entry("content", L.g(builder.use("c"), "pos")),
                                entry("end", builder.use("end")),
                            ),
                        ),
                        L.m(builder.use("c"), "seek", builder.use("end")),
                    )
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )
    L.func(
        "name",
        "cur",
        "str",
        lambda: [L.ret(L.call("utf8", L.m(builder.use("arg"), "take", L.m(builder.use("arg"), "uleb"))))],
    )
    L.func(
        "find",
        ("tup", ("list", "section"), "str"),
        ("opt", "section"),
        lambda: [
            L.each(
                L.a(0),
                "s",
                L.if_(
                    L.and_(
                        L.eq(builder.field(builder.use("s"), "id"), L.int_(0)),
                        L.eq(builder.field(builder.use("s"), "name"), L.a(1)),
                    ),
                    L.ret(L.some("section", builder.use("s"))),
                ),
            ),
            L.ret(L.none("section")),
        ],
    )


def _forms(L):
    """Reading the attribute forms of the line table header's entries: `form_str((c, form, bytes, sections))` a
    string-valued one, `form_skip((c, form))` any other."""
    builder = L.builder

    def str_section(name):
        return L.unwrap(L.call("find", builder.tuple(L.a(3), L.s(name))), "no " + name + " section")

    def in_section(name):
        return [
            builder.let("sec", str_section(name)),
            builder.let("off", L.m(L.a(0), "u32")),
            L.ret(
                L.m(_cur(L, L.a(2), L.add(builder.field(builder.use("sec"), "content"), builder.use("off"))), "cstr")
            ),
        ]

    L.func(
        "form_str",
        ("tup", "cur", "int", ("list", "byte"), ("list", "section")),
        "str",
        lambda: [
            L.if_(L.eq(L.a(1), L.int_(FORM_STRING)), L.ret(L.m(L.a(0), "cstr"))),
            L.if_(L.eq(L.a(1), L.int_(FORM_LINE_STRP)), *in_section(".debug_line_str")),
            L.if_(L.eq(L.a(1), L.int_(FORM_STRP)), *in_section(".debug_str")),
            L.panic("unsupported string form ", L.to_s(L.a(1))),
        ],
    )
    L.func(
        "form_skip",
        ("tup", "cur", "int"),
        None,
        lambda: [
            L.if_(L.eq(L.a(1), L.int_(FORM_STRING)), L.drop(L.m(L.a(0), "cstr")), L.ret0()),
            L.if_(L.eq(L.a(1), L.int_(FORM_UDATA)), L.drop(L.m(L.a(0), "uleb")), L.ret0()),
            L.if_(
                L.eq(L.a(1), L.int_(FORM_BLOCK)),
                L.drop(L.m(L.a(0), "take", L.m(L.a(0), "uleb"))),
                L.ret0(),
            ),
            *[
                L.if_(L.eq(L.a(1), L.int_(form)), L.drop(L.m(L.a(0), "take", L.int_(n))), L.ret0())
                for form, n in sorted({**FORM_FIXED, FORM_LINE_STRP: 4, FORM_STRP: 4}.items())
            ],
            L.panic("unsupported form ", L.to_s(L.a(1))),
        ],
    )
    # the entries of a directory or file table: each one's path (DW_LNCT_path)
    L.func(
        "entries",
        ("tup", "cur", ("list", "byte"), ("list", "section")),
        ("list", "str"),
        lambda: [
            builder.let("c", L.a(0)),
            builder.let("kinds", L.new_list("int")),
            builder.let("forms", L.new_list("int")),
            # (a range's count is evaluated each round: the counts are read first)
            builder.let("nformats", L.m(builder.use("c"), "u8")),
            L.range_(
                builder.use("nformats"),
                "k",
                L.push(builder.use("kinds"), L.m(builder.use("c"), "uleb")),
                L.push(builder.use("forms"), L.m(builder.use("c"), "uleb")),
            ),
            builder.let("out", L.new_list("str")),
            builder.let("nentries", L.m(builder.use("c"), "uleb")),
            L.range_(
                builder.use("nentries"),
                "n",
                L.cell("path", L.none("str")),
                L.range_(
                    L.len_(builder.use("kinds")),
                    "f",
                    builder.let("form", L.get(builder.use("forms"), builder.use("f"))),
                    L.ifel(
                        L.eq(L.get(builder.use("kinds"), builder.use("f")), L.int_(LNCT_PATH)),
                        [
                            L.cset(
                                "path",
                                L.some(
                                    "str",
                                    L.call(
                                        "form_str", builder.tuple(builder.use("c"), builder.use("form"), L.a(1), L.a(2))
                                    ),
                                ),
                            )
                        ],
                        [L.call("form_skip", builder.tuple(builder.use("c"), builder.use("form")))],
                    ),
                ),
                L.push(builder.use("out"), L.unwrap(L.cv("path"), "a line table entry without a path")),
            ),
            L.ret(builder.use("out")),
        ],
    )


def _line_rows(L):
    builder, mb = L.builder, L.module_builder
    L.record("row", [("address", "int"), ("file", "str"), ("line", "int"), ("end", "bool")])

    def u8(name):
        return builder.let(name, L.m(builder.use("c"), "u8"))

    def emit(end):
        return [
            L.if_(
                L.not_(L.lt(L.cv("file"), L.len_(builder.use("files")))),
                L.panic("a row of file ", L.to_s(L.cv("file")), " of ", L.to_s(L.len_(builder.use("files")))),
            ),
            L.push(
                builder.use("rows"),
                L.mk(
                    "row",
                    entry("address", L.cv("addr")),
                    entry("file", L.get(builder.use("files"), L.cv("file"))),
                    entry("line", L.cv("line")),
                    entry("end", L.true() if end else L.false()),
                ),
            ),
        ]

    def reset():
        return [L.cset("addr", L.int_(0)), L.cset("file", L.int_(1)), L.cset("line", L.int_(1))]

    def op_is(n):
        return L.eq(builder.use("op"), L.int_(n))

    def program():
        """The opcodes of one unit's program, until its end."""
        special = [
            builder.let("adj", L.sub(builder.use("op"), builder.use("opcode_base"))),
            L.cset(
                "addr",
                L.add(
                    L.cv("addr"),
                    mb.operator_mul(
                        mb.operator_div(builder.use("adj"), builder.use("line_range")), builder.use("min_inst")
                    ),
                ),
            ),
            L.cset(
                "line",
                L.add(
                    L.cv("line"),
                    L.add(builder.use("line_base"), mb.operator_mod(builder.use("adj"), builder.use("line_range"))),
                ),
            ),
            *emit(False),
        ]
        extended = [
            builder.let("elen", L.m(builder.use("c"), "uleb")),
            builder.let("eend", L.add(L.g(builder.use("c"), "pos"), builder.use("elen"))),
            builder.let("sub", L.m(builder.use("c"), "u8")),
            L.if_(L.eq(builder.use("sub"), L.int_(LNE_END_SEQUENCE)), *emit(True), *reset()),
            L.if_(L.eq(builder.use("sub"), L.int_(LNE_SET_ADDRESS)), L.cset("addr", L.m(builder.use("c"), "u32"))),
            L.m(builder.use("c"), "seek", builder.use("eend")),
        ]
        standard = [
            L.if_(op_is(LNS_COPY), *emit(False), mb.return_label("op")),
            L.if_(
                op_is(LNS_ADVANCE_PC),
                L.cset(
                    "addr", L.add(L.cv("addr"), mb.operator_mul(L.m(builder.use("c"), "uleb"), builder.use("min_inst")))
                ),
                mb.return_label("op"),
            ),
            L.if_(
                op_is(LNS_ADVANCE_LINE),
                L.cset("line", L.add(L.cv("line"), L.m(builder.use("c"), "sleb"))),
                mb.return_label("op"),
            ),
            L.if_(op_is(LNS_SET_FILE), L.cset("file", L.m(builder.use("c"), "uleb")), mb.return_label("op")),
            L.if_(
                op_is(LNS_CONST_ADD_PC),
                L.cset(
                    "addr",
                    L.add(
                        L.cv("addr"),
                        mb.operator_mul(
                            mb.operator_div(L.sub(L.int_(255), builder.use("opcode_base")), builder.use("line_range")),
                            builder.use("min_inst"),
                        ),
                    ),
                ),
                mb.return_label("op"),
            ),
            L.if_(
                op_is(LNS_FIXED_ADVANCE_PC),
                L.cset("addr", L.add(L.cv("addr"), L.m(builder.use("c"), "u16"))),
                mb.return_label("op"),
            ),
            # any other standard opcode: its operands (ULEB128s) skipped
            L.range_(
                L.get(builder.use("std_lens"), L.sub(builder.use("op"), L.int_(1))),
                "sk",
                L.drop(L.m(builder.use("c"), "uleb")),
            ),
        ]
        return mb.labeled(
            "prog",
            mb.loop(
                builder.sequence(
                    L.if_(L.not_(L.lt(L.g(builder.use("c"), "pos"), builder.use("unit_end"))), mb.return_label("prog")),
                    u8("op"),
                    mb.labeled(
                        "op",
                        builder.sequence(
                            L.if_(
                                L.not_(L.lt(builder.use("op"), builder.use("opcode_base"))),
                                *special,
                                mb.return_label("op"),
                            ),
                            L.if_(L.eq(builder.use("op"), L.int_(0)), *extended, mb.return_label("op")),
                            *standard,
                        ),
                    ),
                )
            ),
        )

    def unit():
        return [
            builder.let("unit_len", L.m(builder.use("c"), "u32")),
            L.if_(L.eq(builder.use("unit_len"), L.int_(-1)), L.panic("a DWARF64 line table")),
            builder.let("unit_end", L.add(L.g(builder.use("c"), "pos"), builder.use("unit_len"))),
            builder.let("version", L.m(builder.use("c"), "u16")),
            L.if_(
                L.ne(builder.use("version"), L.int_(5)),
                L.panic("a line table of version ", L.to_s(builder.use("version"))),
            ),
            u8("address_size"),
            L.if_(L.ne(builder.use("address_size"), L.int_(4)), L.panic("a line table with addresses not 4 bytes")),
            u8("seg_size"),
            builder.let("header_len", L.m(builder.use("c"), "u32")),
            builder.let("prog_start", L.add(L.g(builder.use("c"), "pos"), builder.use("header_len"))),
            u8("min_inst"),
            u8("max_ops"),
            L.if_(L.ne(builder.use("max_ops"), L.int_(1)), L.panic("a line table of VLIW instructions")),
            u8("default_is_stmt"),
            u8("line_base_u"),
            builder.let(
                "line_base",
                L.cond(
                    L.lt(builder.use("line_base_u"), L.int_(128)),
                    builder.use("line_base_u"),
                    L.sub(builder.use("line_base_u"), L.int_(256)),
                ),
            ),
            u8("line_range"),
            u8("opcode_base"),
            builder.let("std_lens", L.new_list("int")),
            L.range_(
                L.sub(builder.use("opcode_base"), L.int_(1)),
                "k",
                L.push(builder.use("std_lens"), L.m(builder.use("c"), "u8")),
            ),
            L.drop(L.call("entries", builder.tuple(builder.use("c"), L.a(0), L.a(1)))),
            builder.let("files", L.call("entries", builder.tuple(builder.use("c"), L.a(0), L.a(1)))),
            L.m(builder.use("c"), "seek", builder.use("prog_start")),
            L.cell("addr", L.int_(0)),
            L.cell("file", L.int_(1)),
            L.cell("line", L.int_(1)),
            program(),
            L.m(builder.use("c"), "seek", builder.use("unit_end")),
        ]

    L.func(
        "line_rows",
        ("tup", ("list", "byte"), ("list", "section")),
        ("list", "row"),
        lambda: [
            builder.let(
                "sec", L.unwrap(L.call("find", builder.tuple(L.a(1), L.s(".debug_line"))), "no .debug_line section")
            ),
            builder.let("c", _cur(L, L.a(0), builder.field(builder.use("sec"), "content"))),
            builder.let("rows", L.new_list("row")),
            mb.labeled(
                "units",
                mb.loop(
                    builder.sequence(
                        L.if_(
                            L.not_(L.lt(L.g(builder.use("c"), "pos"), builder.field(builder.use("sec"), "end"))),
                            mb.return_label("units"),
                        ),
                        *unit(),
                    )
                ),
            ),
            L.ret(builder.use("rows")),
        ],
    )


def _order(L):
    """`order(keys)`: the indices of `keys` in ascending key order, equal keys in index order (a bottom-up merge
    sort)."""
    builder, mb = L.builder, L.module_builder

    def key(name):
        return L.get(builder.use("arg"), L.get(L.cv("src"), L.cv(name)))

    def min_(a, b):
        return L.cond(L.lt(a, b), a, b)

    L.func(
        "order",
        ("list", "int"),
        ("list", "int"),
        lambda: [
            builder.let("n", L.len_(builder.use("arg"))),
            L.cell("src", L.new_list("int")),
            L.range_(builder.use("n"), "k", L.push(L.cv("src"), builder.use("k"))),
            L.cell("w", L.int_(1)),
            mb.labeled(
                "widths",
                mb.loop(
                    builder.sequence(
                        L.if_(L.not_(L.lt(L.cv("w"), builder.use("n"))), mb.return_label("widths")),
                        builder.let("dst", L.new_list("int")),
                        L.cell("lo", L.int_(0)),
                        mb.labeled(
                            "runs",
                            mb.loop(
                                builder.sequence(
                                    L.if_(L.not_(L.lt(L.cv("lo"), builder.use("n"))), mb.return_label("runs")),
                                    builder.let("mid", min_(L.add(L.cv("lo"), L.cv("w")), builder.use("n"))),
                                    builder.let(
                                        "hi",
                                        min_(
                                            L.add(L.cv("lo"), mb.operator_mul(L.cv("w"), L.int_(2))), builder.use("n")
                                        ),
                                    ),
                                    L.cell("i", L.cv("lo")),
                                    L.cell("j", builder.use("mid")),
                                    mb.labeled(
                                        "merge",
                                        mb.loop(
                                            builder.sequence(
                                                L.if_(
                                                    L.not_(
                                                        L.or_(
                                                            L.lt(L.cv("i"), builder.use("mid")),
                                                            L.lt(L.cv("j"), builder.use("hi")),
                                                        )
                                                    ),
                                                    mb.return_label("merge"),
                                                ),
                                                L.ifel(
                                                    L.and_(
                                                        L.lt(L.cv("i"), builder.use("mid")),
                                                        L.or_(
                                                            L.not_(L.lt(L.cv("j"), builder.use("hi"))),
                                                            mb.operator_le(key("i"), key("j")),
                                                        ),
                                                    ),
                                                    [
                                                        L.push(builder.use("dst"), L.get(L.cv("src"), L.cv("i"))),
                                                        L.cset("i", L.add(L.cv("i"), L.int_(1))),
                                                    ],
                                                    [
                                                        L.push(builder.use("dst"), L.get(L.cv("src"), L.cv("j"))),
                                                        L.cset("j", L.add(L.cv("j"), L.int_(1))),
                                                    ],
                                                ),
                                            )
                                        ),
                                    ),
                                    L.cset("lo", builder.use("hi")),
                                )
                            ),
                        ),
                        L.cset("src", builder.use("dst")),
                        L.cset("w", mb.operator_mul(L.cv("w"), L.int_(2))),
                    )
                ),
            ),
            L.ret(L.cv("src")),
        ],
    )


def _mappings(L):
    builder = L.builder

    def vlq(x):
        return builder.call(builder.lower(builder.field(builder.use("srcmap"), "vlq")), x)

    L.func(
        "mappings",
        ("tup", ("list", "row"), "int", "str"),
        "str",
        lambda: [
            builder.let("keys", L.new_list("int")),
            builder.let("vals", L.new_list("int")),
            L.each(
                L.a(0),
                "r",
                L.push(builder.use("keys"), L.add(L.a(1), builder.field(builder.use("r"), "address"))),
                L.push(
                    builder.use("vals"),
                    L.cond(
                        L.or_(
                            builder.field(builder.use("r"), "end"),
                            L.eq(builder.field(builder.use("r"), "line"), L.int_(0)),
                            L.not_(L.eq(builder.field(builder.use("r"), "file"), L.a(2))),
                        ),
                        L.int_(-1),
                        L.sub(builder.field(builder.use("r"), "line"), L.int_(1)),
                    ),
                ),
            ),
            builder.let("ord", L.call("order", builder.use("keys"))),
            builder.let("segs", L.new_list("str")),
            L.cell("pc", L.int_(0)),
            L.cell("pl", L.int_(0)),
            L.range_(
                L.len_(builder.use("ord")),
                "k",
                builder.let("at", L.get(builder.use("ord"), builder.use("k"))),
                builder.let("a", L.get(builder.use("keys"), builder.use("at"))),
                # the last row at an address is the one kept: the next in order has another address
                L.if_(
                    L.or_(
                        L.eq(L.add(builder.use("k"), L.int_(1)), L.len_(builder.use("ord"))),
                        L.ne(
                            L.get(builder.use("keys"), L.get(builder.use("ord"), L.add(builder.use("k"), L.int_(1)))),
                            builder.use("a"),
                        ),
                    ),
                    builder.let("v", L.get(builder.use("vals"), builder.use("at"))),
                    builder.let("col", vlq(L.sub(builder.use("a"), L.cv("pc")))),
                    L.cset("pc", builder.use("a")),
                    L.ifel(
                        L.lt(builder.use("v"), L.int_(0)),
                        [L.push(builder.use("segs"), builder.use("col"))],
                        [
                            L.push(
                                builder.use("segs"),
                                L.cat(builder.use("col"), "A", vlq(L.sub(builder.use("v"), L.cv("pl"))), "A"),
                            ),
                            L.cset("pl", builder.use("v")),
                        ],
                    ),
                ),
            ),
            L.ret(L.join(builder.use("segs"), ",")),
        ],
    )


def _strip(L):
    builder, mb = L.builder, L.module_builder

    def copy(dst, src):
        return L.each(src, "cb", L.push(dst, builder.use("cb")))

    L.func(
        "strip",
        ("tup", ("list", "byte"), ("list", "section"), "str"),
        ("list", "byte"),
        lambda: [
            builder.let("out", L.new_list("byte")),
            L.range_(L.int_(8), "k", L.push(builder.use("out"), L.get(L.a(0), builder.use("k")))),
            L.each(
                L.a(1),
                "s",
                L.if_(
                    L.not_(
                        L.and_(
                            L.eq(builder.field(builder.use("s"), "id"), L.int_(0)),
                            L.call(
                                "has_prefix", builder.tuple(builder.field(builder.use("s"), "name"), L.s(DEBUG_PREFIX))
                            ),
                        )
                    ),
                    L.range_(
                        L.sub(builder.field(builder.use("s"), "end"), builder.field(builder.use("s"), "start")),
                        "k",
                        L.push(
                            builder.use("out"),
                            L.get(L.a(0), L.add(builder.field(builder.use("s"), "start"), builder.use("k"))),
                        ),
                    ),
                ),
            ),
            builder.let("nb", builder.call(mb.eval_str_utf8(), L.s(URL_SECTION))),
            builder.let("ub", builder.call(mb.eval_str_utf8(), L.a(2))),
            builder.let("payload", L.new_list("byte")),
            L.call("put_uleb", builder.tuple(builder.use("payload"), L.len_(builder.use("nb")))),
            copy(builder.use("payload"), builder.use("nb")),
            L.call("put_uleb", builder.tuple(builder.use("payload"), L.len_(builder.use("ub")))),
            copy(builder.use("payload"), builder.use("ub")),
            L.push(builder.use("out"), L.call("byte", L.int_(0))),
            L.call("put_uleb", builder.tuple(builder.use("out"), L.len_(builder.use("payload")))),
            copy(builder.use("out"), builder.use("payload")),
            L.ret(builder.use("out")),
        ],
    )


def _build(L):
    builder = L.builder
    L.record("input", [("wasm", ("list", "byte")), ("source", "str"), ("url", "str")])
    L.record("built", [("wasm", ("list", "byte")), ("map", "str")])
    L.func(
        "code",
        ("list", "section"),
        "int",
        lambda: [
            L.each(
                builder.use("arg"),
                "s",
                L.if_(
                    L.eq(builder.field(builder.use("s"), "id"), L.int_(SECTION_CODE)),
                    L.ret(builder.field(builder.use("s"), "payload")),
                ),
            ),
            L.panic("no code section"),
        ],
    )
    L.func(
        "build",
        "input",
        "built",
        lambda: [
            builder.let("secs", L.call("sections", L.arg("wasm"))),
            builder.let(
                "m",
                L.call(
                    "mappings",
                    builder.tuple(
                        L.call("line_rows", builder.tuple(L.arg("wasm"), builder.use("secs"))),
                        L.call("code", builder.use("secs")),
                        L.arg("source"),
                    ),
                ),
            ),
            L.ret(
                L.mk(
                    "built",
                    entry("wasm", L.call("strip", builder.tuple(L.arg("wasm"), builder.use("secs"), L.arg("url")))),
                    entry(
                        "map",
                        L.cat(
                            '{"version":3,"sources":[',
                            builder.call(builder.eval_builtin("str_to_json"), L.arg("source")),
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
    L = Lib(builder, "srcmap_wasm")
    _cursor(L)
    _helpers(L)
    _sections(L)
    _forms(L)
    _line_rows(L)
    _order(L)
    _mappings(L)
    _strip(L)
    _build(L)
    top = [builder.let("srcmap", builder.import_local("srcmap", srcmap.FILE))]
    top += L.emit()
    top.append(
        builder.return_(
            builder.record(
                entry("input_t", builder.field(builder.use("R_input"), "type")),
                *[entry(name, builder.field(builder.use("F_" + name), "func")) for name in EXPORTS],
            )
        )
    )
    return top
