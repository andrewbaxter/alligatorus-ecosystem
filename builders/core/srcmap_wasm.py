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

from ..eco_mb import p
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


def _i(e, x):
    return e.mb.as_(x, e.mb.types_int())


def _read(L, name):
    """Statements reading the cursor's next byte into `name`, as its unsigned value."""
    e = L.e
    return [
        L.if_(L.not_(L.lt(L.inner("pos"), L.len_(L.inner("bytes")))), L.panic("read past the end")),
        e.let(name, e.mb.operator_and(_i(e, L.get(L.inner("bytes"), L.inner("pos"))), L.int_(255))),
        e.mb.set(L.inner("pos"), L.add(L.inner("pos"), L.int_(1))),
    ]


def _leb(L, signed):
    """A LEB128 read (at most 32 bits)."""
    e, mb = L.e, L.mb
    lbl = L.label("leb")
    out = [
        L.cell("r", L.int_(0)),
        L.cell("sh", L.int_(0)),
        L.cell("last", L.int_(0)),
        mb.labeled(
            lbl,
            mb.loop(
                e.seq(
                    L.if_(mb.operator_gt(L.cv("sh"), L.int_(28)), L.panic("LEB128 over 32 bits")),
                    *_read(L, "x"),
                    L.cset(
                        "r",
                        mb.operator_or(L.cv("r"), mb.operator_shl(mb.operator_and(e.v("x"), L.int_(127)), L.cv("sh"))),
                    ),
                    L.cset("sh", L.add(L.cv("sh"), L.int_(7))),
                    L.cset("last", e.v("x")),
                    L.if_(L.lt(e.v("x"), L.int_(128)), mb.return_label(lbl)),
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
    e, mb = L.e, L.mb
    L.obj("cur", [("bytes", ("list", "byte")), ("pos", "int")], getters=["pos"])
    L.method("cur", "u8", "()", "int", lambda: [*_read(L, "x"), L.ret(e.v("x"))])
    L.method(
        "cur",
        "u16",
        "()",
        "int",
        lambda: [
            *_read(L, "x0"),
            *_read(L, "x1"),
            L.ret(mb.operator_or(e.v("x0"), mb.operator_shl(e.v("x1"), L.int_(8)))),
        ],
    )

    def u32():
        out = []
        for k in range(4):
            out += _read(L, "x" + str(k))
        value = e.v("x0")
        for k in range(1, 4):
            value = mb.operator_or(value, mb.operator_shl(e.v("x" + str(k)), L.int_(8 * k)))
        return out + [L.ret(value)]

    L.method("cur", "u32", "()", "int", u32)
    L.method("cur", "uleb", "()", "int", lambda: _leb(L, False))
    L.method("cur", "sleb", "()", "int", lambda: _leb(L, True))
    L.method("cur", "seek", "int", None, lambda: [e.mb.set(L.inner("pos"), e.v("arg"))])
    L.method(
        "cur",
        "take",
        "int",
        ("list", "byte"),
        lambda: [
            L.if_(
                L.lt(L.len_(L.inner("bytes")), L.add(L.inner("pos"), e.v("arg"))),
                L.panic("read past the end"),
            ),
            e.let("out", L.new_list("byte")),
            L.range_(e.v("arg"), "k", L.push(e.v("out"), L.get(L.inner("bytes"), L.add(L.inner("pos"), e.v("k"))))),
            e.mb.set(L.inner("pos"), L.add(L.inner("pos"), e.v("arg"))),
            L.ret(e.v("out")),
        ],
    )

    def cstr():
        lbl = L.label("cs")
        return [
            e.let("out", L.new_list("byte")),
            mb.labeled(
                lbl,
                mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.inner("pos"), L.len_(L.inner("bytes")))), L.panic("unterminated string")),
                        e.let("raw", L.get(L.inner("bytes"), L.inner("pos"))),
                        e.mb.set(L.inner("pos"), L.add(L.inner("pos"), L.int_(1))),
                        L.if_(L.eq(_i(e, e.v("raw")), L.int_(0)), mb.return_label(lbl)),
                        L.push(e.v("out"), e.v("raw")),
                    )
                ),
            ),
            L.ret(L.call("utf8", e.v("out"))),
        ]

    L.method("cur", "cstr", "()", "str", cstr)


def _cur(L, bytes_, pos):
    return L.new("cur", p("bytes", bytes_), p("pos", pos))


def _helpers(L):
    e, mb = L.e, L.mb
    L.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [L.ret(L.unwrap(e.call(e.eval_builtin("str_from_utf8"), e.v("arg")), "a name is not UTF-8"))],
    )
    L.func(
        "has_prefix",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            e.let("sb", e.call(mb.eval_str_utf8(), L.a(0))),
            e.let("pb", e.call(mb.eval_str_utf8(), L.a(1))),
            L.if_(L.lt(L.len_(e.v("sb")), L.len_(e.v("pb"))), L.ret(L.false())),
            L.range_(
                L.len_(e.v("pb")),
                "k",
                L.if_(L.ne(L.get(e.v("sb"), e.v("k")), L.get(e.v("pb"), e.v("k"))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    # the byte of a value: its low 8 bits
    L.func(
        "byte",
        "int",
        "byte",
        lambda: [
            L.ret(e.call(e.fld(e.v("arg"), "wrap"), mb.types_byte()))
        ],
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
                    e.seq(
                        e.let("d", mb.operator_and(L.cv("v"), L.int_(127))),
                        L.cset("v", mb.operator_ushr(L.cv("v"), L.int_(7))),
                        L.ifel(
                            L.eq(L.cv("v"), L.int_(0)),
                            [L.push(L.a(0), L.call("byte", e.v("d"))), mb.return_label("pu")],
                            [L.push(L.a(0), L.call("byte", mb.operator_or(e.v("d"), L.int_(128))))],
                        ),
                    )
                ),
            ),
        ],
    )


def _sections(L):
    e, mb = L.e, L.mb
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
            L.if_(L.lt(L.len_(e.v("arg")), L.int_(8)), L.panic("not a wasm module")),
            *[
                L.if_(
                    L.ne(mb.operator_and(_i(e, L.get(e.v("arg"), L.int_(k))), L.int_(255)), L.int_(b)),
                    L.panic("not a wasm module"),
                )
                for k, b in enumerate(magic)
            ],
            e.let("c", _cur(L, e.v("arg"), L.int_(8))),
            e.let("out", L.new_list("section")),
            mb.labeled(
                "secs",
                mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.g(e.v("c"), "pos"), L.len_(e.v("arg")))), mb.return_label("secs")),
                        e.let("start", L.g(e.v("c"), "pos")),
                        e.let("id", L.m(e.v("c"), "u8")),
                        e.let("size", L.m(e.v("c"), "uleb")),
                        e.let("payload", L.g(e.v("c"), "pos")),
                        e.let("end", L.add(e.v("payload"), e.v("size"))),
                        L.if_(L.lt(L.len_(e.v("arg")), e.v("end")), L.panic("a section past the end")),
                        L.cell("name", L.s("")),
                        L.if_(L.eq(e.v("id"), L.int_(0)), L.cset("name", L.call("name", e.v("c")))),
                        L.push(
                            e.v("out"),
                            L.mk(
                                "section",
                                p("id", e.v("id")),
                                p("name", L.cv("name")),
                                p("start", e.v("start")),
                                p("payload", e.v("payload")),
                                p("content", L.g(e.v("c"), "pos")),
                                p("end", e.v("end")),
                            ),
                        ),
                        L.m(e.v("c"), "seek", e.v("end")),
                    )
                ),
            ),
            L.ret(e.v("out")),
        ],
    )
    L.func("name", "cur", "str", lambda: [L.ret(L.call("utf8", L.m(e.v("arg"), "take", L.m(e.v("arg"), "uleb"))))])
    L.func(
        "find",
        ("tup", ("list", "section"), "str"),
        ("opt", "section"),
        lambda: [
            L.each(
                L.a(0),
                "s",
                L.if_(
                    L.and_(L.eq(e.fld(e.v("s"), "id"), L.int_(0)), L.eq(e.fld(e.v("s"), "name"), L.a(1))),
                    L.ret(L.some("section", e.v("s"))),
                ),
            ),
            L.ret(L.none("section")),
        ],
    )


def _forms(L):
    """Reading the attribute forms of the line table header's entries: `form_str((c, form, bytes, sections))` a
    string-valued one, `form_skip((c, form))` any other."""
    e = L.e

    def str_section(name):
        return L.unwrap(L.call("find", e.tup(L.a(3), L.s(name))), "no " + name + " section")

    def in_section(name):
        return [
            e.let("sec", str_section(name)),
            e.let("off", L.m(L.a(0), "u32")),
            L.ret(L.m(_cur(L, L.a(2), L.add(e.fld(e.v("sec"), "content"), e.v("off"))), "cstr")),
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
            e.let("c", L.a(0)),
            e.let("kinds", L.new_list("int")),
            e.let("forms", L.new_list("int")),
            # (a range's count is evaluated each round: the counts are read first)
            e.let("nformats", L.m(e.v("c"), "u8")),
            L.range_(
                e.v("nformats"),
                "k",
                L.push(e.v("kinds"), L.m(e.v("c"), "uleb")),
                L.push(e.v("forms"), L.m(e.v("c"), "uleb")),
            ),
            e.let("out", L.new_list("str")),
            e.let("nentries", L.m(e.v("c"), "uleb")),
            L.range_(
                e.v("nentries"),
                "n",
                L.cell("path", L.none("str")),
                L.range_(
                    L.len_(e.v("kinds")),
                    "f",
                    e.let("form", L.get(e.v("forms"), e.v("f"))),
                    L.ifel(
                        L.eq(L.get(e.v("kinds"), e.v("f")), L.int_(LNCT_PATH)),
                        [
                            L.cset(
                                "path",
                                L.some("str", L.call("form_str", e.tup(e.v("c"), e.v("form"), L.a(1), L.a(2)))),
                            )
                        ],
                        [L.call("form_skip", e.tup(e.v("c"), e.v("form")))],
                    ),
                ),
                L.push(e.v("out"), L.unwrap(L.cv("path"), "a line table entry without a path")),
            ),
            L.ret(e.v("out")),
        ],
    )


def _line_rows(L):
    e, mb = L.e, L.mb
    L.record("row", [("address", "int"), ("file", "str"), ("line", "int"), ("end", "bool")])

    def u8(name):
        return e.let(name, L.m(e.v("c"), "u8"))

    def emit(end):
        return [
            L.if_(
                L.not_(L.lt(L.cv("file"), L.len_(e.v("files")))),
                L.panic("a row of file ", L.to_s(L.cv("file")), " of ", L.to_s(L.len_(e.v("files")))),
            ),
            L.push(
                e.v("rows"),
                L.mk(
                    "row",
                    p("address", L.cv("addr")),
                    p("file", L.get(e.v("files"), L.cv("file"))),
                    p("line", L.cv("line")),
                    p("end", L.true() if end else L.false()),
                ),
            ),
        ]

    def reset():
        return [L.cset("addr", L.int_(0)), L.cset("file", L.int_(1)), L.cset("line", L.int_(1))]

    def op_is(n):
        return L.eq(e.v("op"), L.int_(n))

    def program():
        """The opcodes of one unit's program, until its end."""
        special = [
            e.let("adj", L.sub(e.v("op"), e.v("opcode_base"))),
            L.cset(
                "addr",
                L.add(
                    L.cv("addr"),
                    mb.operator_mul(mb.operator_div(e.v("adj"), e.v("line_range")), e.v("min_inst")),
                ),
            ),
            L.cset(
                "line",
                L.add(L.cv("line"), L.add(e.v("line_base"), mb.operator_mod(e.v("adj"), e.v("line_range")))),
            ),
            *emit(False),
        ]
        extended = [
            e.let("elen", L.m(e.v("c"), "uleb")),
            e.let("eend", L.add(L.g(e.v("c"), "pos"), e.v("elen"))),
            e.let("sub", L.m(e.v("c"), "u8")),
            L.if_(L.eq(e.v("sub"), L.int_(LNE_END_SEQUENCE)), *emit(True), *reset()),
            L.if_(L.eq(e.v("sub"), L.int_(LNE_SET_ADDRESS)), L.cset("addr", L.m(e.v("c"), "u32"))),
            L.m(e.v("c"), "seek", e.v("eend")),
        ]
        standard = [
            L.if_(op_is(LNS_COPY), *emit(False), mb.return_label("op")),
            L.if_(
                op_is(LNS_ADVANCE_PC),
                L.cset("addr", L.add(L.cv("addr"), mb.operator_mul(L.m(e.v("c"), "uleb"), e.v("min_inst")))),
                mb.return_label("op"),
            ),
            L.if_(
                op_is(LNS_ADVANCE_LINE),
                L.cset("line", L.add(L.cv("line"), L.m(e.v("c"), "sleb"))),
                mb.return_label("op"),
            ),
            L.if_(op_is(LNS_SET_FILE), L.cset("file", L.m(e.v("c"), "uleb")), mb.return_label("op")),
            L.if_(
                op_is(LNS_CONST_ADD_PC),
                L.cset(
                    "addr",
                    L.add(
                        L.cv("addr"),
                        mb.operator_mul(
                            mb.operator_div(L.sub(L.int_(255), e.v("opcode_base")), e.v("line_range")),
                            e.v("min_inst"),
                        ),
                    ),
                ),
                mb.return_label("op"),
            ),
            L.if_(
                op_is(LNS_FIXED_ADVANCE_PC),
                L.cset("addr", L.add(L.cv("addr"), L.m(e.v("c"), "u16"))),
                mb.return_label("op"),
            ),
            # any other standard opcode: its operands (ULEB128s) skipped
            L.range_(L.get(e.v("std_lens"), L.sub(e.v("op"), L.int_(1))), "sk", L.drop(L.m(e.v("c"), "uleb"))),
        ]
        return mb.labeled(
            "prog",
            mb.loop(
                e.seq(
                    L.if_(L.not_(L.lt(L.g(e.v("c"), "pos"), e.v("unit_end"))), mb.return_label("prog")),
                    u8("op"),
                    mb.labeled(
                        "op",
                        e.seq(
                            L.if_(L.not_(L.lt(e.v("op"), e.v("opcode_base"))), *special, mb.return_label("op")),
                            L.if_(L.eq(e.v("op"), L.int_(0)), *extended, mb.return_label("op")),
                            *standard,
                        ),
                    ),
                )
            ),
        )

    def unit():
        return [
            e.let("unit_len", L.m(e.v("c"), "u32")),
            L.if_(L.eq(e.v("unit_len"), L.int_(-1)), L.panic("a DWARF64 line table")),
            e.let("unit_end", L.add(L.g(e.v("c"), "pos"), e.v("unit_len"))),
            e.let("version", L.m(e.v("c"), "u16")),
            L.if_(L.ne(e.v("version"), L.int_(5)), L.panic("a line table of version ", L.to_s(e.v("version")))),
            u8("address_size"),
            L.if_(L.ne(e.v("address_size"), L.int_(4)), L.panic("a line table with addresses not 4 bytes")),
            u8("seg_size"),
            e.let("header_len", L.m(e.v("c"), "u32")),
            e.let("prog_start", L.add(L.g(e.v("c"), "pos"), e.v("header_len"))),
            u8("min_inst"),
            u8("max_ops"),
            L.if_(L.ne(e.v("max_ops"), L.int_(1)), L.panic("a line table of VLIW instructions")),
            u8("default_is_stmt"),
            u8("line_base_u"),
            e.let(
                "line_base",
                L.cond(
                    L.lt(e.v("line_base_u"), L.int_(128)),
                    e.v("line_base_u"),
                    L.sub(e.v("line_base_u"), L.int_(256)),
                ),
            ),
            u8("line_range"),
            u8("opcode_base"),
            e.let("std_lens", L.new_list("int")),
            L.range_(L.sub(e.v("opcode_base"), L.int_(1)), "k", L.push(e.v("std_lens"), L.m(e.v("c"), "u8"))),
            L.drop(L.call("entries", e.tup(e.v("c"), L.a(0), L.a(1)))),
            e.let("files", L.call("entries", e.tup(e.v("c"), L.a(0), L.a(1)))),
            L.m(e.v("c"), "seek", e.v("prog_start")),
            L.cell("addr", L.int_(0)),
            L.cell("file", L.int_(1)),
            L.cell("line", L.int_(1)),
            program(),
            L.m(e.v("c"), "seek", e.v("unit_end")),
        ]

    L.func(
        "line_rows",
        ("tup", ("list", "byte"), ("list", "section")),
        ("list", "row"),
        lambda: [
            e.let("sec", L.unwrap(L.call("find", e.tup(L.a(1), L.s(".debug_line"))), "no .debug_line section")),
            e.let("c", _cur(L, L.a(0), e.fld(e.v("sec"), "content"))),
            e.let("rows", L.new_list("row")),
            mb.labeled(
                "units",
                mb.loop(
                    e.seq(
                        L.if_(
                            L.not_(L.lt(L.g(e.v("c"), "pos"), e.fld(e.v("sec"), "end"))),
                            mb.return_label("units"),
                        ),
                        *unit(),
                    )
                ),
            ),
            L.ret(e.v("rows")),
        ],
    )


def _order(L):
    """`order(keys)`: the indices of `keys` in ascending key order, equal keys in index order (a bottom-up merge
    sort)."""
    e, mb = L.e, L.mb

    def key(name):
        return L.get(e.v("arg"), L.get(L.cv("src"), L.cv(name)))

    def min_(a, b):
        return L.cond(L.lt(a, b), a, b)

    L.func(
        "order",
        ("list", "int"),
        ("list", "int"),
        lambda: [
            e.let("n", L.len_(e.v("arg"))),
            L.cell("src", L.new_list("int")),
            L.range_(e.v("n"), "k", L.push(L.cv("src"), e.v("k"))),
            L.cell("w", L.int_(1)),
            mb.labeled(
                "widths",
                mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.cv("w"), e.v("n"))), mb.return_label("widths")),
                        e.let("dst", L.new_list("int")),
                        L.cell("lo", L.int_(0)),
                        mb.labeled(
                            "runs",
                            mb.loop(
                                e.seq(
                                    L.if_(L.not_(L.lt(L.cv("lo"), e.v("n"))), mb.return_label("runs")),
                                    e.let("mid", min_(L.add(L.cv("lo"), L.cv("w")), e.v("n"))),
                                    e.let(
                                        "hi",
                                        min_(L.add(L.cv("lo"), mb.operator_mul(L.cv("w"), L.int_(2))), e.v("n")),
                                    ),
                                    L.cell("i", L.cv("lo")),
                                    L.cell("j", e.v("mid")),
                                    mb.labeled(
                                        "merge",
                                        mb.loop(
                                            e.seq(
                                                L.if_(
                                                    L.not_(
                                                        L.or_(L.lt(L.cv("i"), e.v("mid")), L.lt(L.cv("j"), e.v("hi")))
                                                    ),
                                                    mb.return_label("merge"),
                                                ),
                                                L.ifel(
                                                    L.and_(
                                                        L.lt(L.cv("i"), e.v("mid")),
                                                        L.or_(
                                                            L.not_(L.lt(L.cv("j"), e.v("hi"))),
                                                            mb.operator_le(key("i"), key("j")),
                                                        ),
                                                    ),
                                                    [
                                                        L.push(e.v("dst"), L.get(L.cv("src"), L.cv("i"))),
                                                        L.cset("i", L.add(L.cv("i"), L.int_(1))),
                                                    ],
                                                    [
                                                        L.push(e.v("dst"), L.get(L.cv("src"), L.cv("j"))),
                                                        L.cset("j", L.add(L.cv("j"), L.int_(1))),
                                                    ],
                                                ),
                                            )
                                        ),
                                    ),
                                    L.cset("lo", e.v("hi")),
                                )
                            ),
                        ),
                        L.cset("src", e.v("dst")),
                        L.cset("w", mb.operator_mul(L.cv("w"), L.int_(2))),
                    )
                ),
            ),
            L.ret(L.cv("src")),
        ],
    )


def _mappings(L):
    e, mb = L.e, L.mb

    def vlq(x):
        return e.call(e.lower(e.fld(e.v("srcmap"), "vlq")), x)

    L.func(
        "mappings",
        ("tup", ("list", "row"), "int", "str"),
        "str",
        lambda: [
            e.let("keys", L.new_list("int")),
            e.let("vals", L.new_list("int")),
            L.each(
                L.a(0),
                "r",
                L.push(e.v("keys"), L.add(L.a(1), e.fld(e.v("r"), "address"))),
                L.push(
                    e.v("vals"),
                    L.cond(
                        L.or_(
                            e.fld(e.v("r"), "end"),
                            L.eq(e.fld(e.v("r"), "line"), L.int_(0)),
                            L.not_(L.eq(e.fld(e.v("r"), "file"), L.a(2))),
                        ),
                        L.int_(-1),
                        L.sub(e.fld(e.v("r"), "line"), L.int_(1)),
                    ),
                ),
            ),
            e.let("ord", L.call("order", e.v("keys"))),
            e.let("segs", L.new_list("str")),
            L.cell("pc", L.int_(0)),
            L.cell("pl", L.int_(0)),
            L.range_(
                L.len_(e.v("ord")),
                "k",
                e.let("at", L.get(e.v("ord"), e.v("k"))),
                e.let("a", L.get(e.v("keys"), e.v("at"))),
                # the last row at an address is the one kept: the next in order has another address
                L.if_(
                    L.or_(
                        L.eq(L.add(e.v("k"), L.int_(1)), L.len_(e.v("ord"))),
                        L.ne(L.get(e.v("keys"), L.get(e.v("ord"), L.add(e.v("k"), L.int_(1)))), e.v("a")),
                    ),
                    e.let("v", L.get(e.v("vals"), e.v("at"))),
                    e.let("col", vlq(L.sub(e.v("a"), L.cv("pc")))),
                    L.cset("pc", e.v("a")),
                    L.ifel(
                        L.lt(e.v("v"), L.int_(0)),
                        [L.push(e.v("segs"), e.v("col"))],
                        [
                            L.push(e.v("segs"), L.cat(e.v("col"), "A", vlq(L.sub(e.v("v"), L.cv("pl"))), "A")),
                            L.cset("pl", e.v("v")),
                        ],
                    ),
                ),
            ),
            L.ret(L.join(e.v("segs"), ",")),
        ],
    )


def _strip(L):
    e, mb = L.e, L.mb

    def copy(dst, src):
        return L.each(src, "cb", L.push(dst, e.v("cb")))

    L.func(
        "strip",
        ("tup", ("list", "byte"), ("list", "section"), "str"),
        ("list", "byte"),
        lambda: [
            e.let("out", L.new_list("byte")),
            L.range_(L.int_(8), "k", L.push(e.v("out"), L.get(L.a(0), e.v("k")))),
            L.each(
                L.a(1),
                "s",
                L.if_(
                    L.not_(
                        L.and_(
                            L.eq(e.fld(e.v("s"), "id"), L.int_(0)),
                            L.call("has_prefix", e.tup(e.fld(e.v("s"), "name"), L.s(DEBUG_PREFIX))),
                        )
                    ),
                    L.range_(
                        L.sub(e.fld(e.v("s"), "end"), e.fld(e.v("s"), "start")),
                        "k",
                        L.push(e.v("out"), L.get(L.a(0), L.add(e.fld(e.v("s"), "start"), e.v("k")))),
                    ),
                ),
            ),
            e.let("nb", e.call(mb.eval_str_utf8(), L.s(URL_SECTION))),
            e.let("ub", e.call(mb.eval_str_utf8(), L.a(2))),
            e.let("payload", L.new_list("byte")),
            L.call("put_uleb", e.tup(e.v("payload"), L.len_(e.v("nb")))),
            copy(e.v("payload"), e.v("nb")),
            L.call("put_uleb", e.tup(e.v("payload"), L.len_(e.v("ub")))),
            copy(e.v("payload"), e.v("ub")),
            L.push(e.v("out"), L.call("byte", L.int_(0))),
            L.call("put_uleb", e.tup(e.v("out"), L.len_(e.v("payload")))),
            copy(e.v("out"), e.v("payload")),
            L.ret(e.v("out")),
        ],
    )


def _build(L):
    e = L.e
    L.record("input", [("wasm", ("list", "byte")), ("source", "str"), ("url", "str")])
    L.record("built", [("wasm", ("list", "byte")), ("map", "str")])
    L.func(
        "code",
        ("list", "section"),
        "int",
        lambda: [
            L.each(
                e.v("arg"),
                "s",
                L.if_(L.eq(e.fld(e.v("s"), "id"), L.int_(SECTION_CODE)), L.ret(e.fld(e.v("s"), "payload"))),
            ),
            L.panic("no code section"),
        ],
    )
    L.func(
        "build",
        "input",
        "built",
        lambda: [
            e.let("secs", L.call("sections", L.arg("wasm"))),
            e.let(
                "m",
                L.call(
                    "mappings",
                    e.tup(
                        L.call("line_rows", e.tup(L.arg("wasm"), e.v("secs"))),
                        L.call("code", e.v("secs")),
                        L.arg("source"),
                    ),
                ),
            ),
            L.ret(
                L.mk(
                    "built",
                    p("wasm", L.call("strip", e.tup(L.arg("wasm"), e.v("secs"), L.arg("url")))),
                    p(
                        "map",
                        L.cat(
                            '{"version":3,"sources":[',
                            e.call(e.eval_builtin("str_to_json"), L.arg("source")),
                            '],"names":[],"mappings":"',
                            e.v("m"),
                            '"}\n',
                        ),
                    ),
                )
            ),
        ],
    )


EXPORTS = ["byte", "sections", "line_rows", "mappings", "strip", "build"]


def module(e):
    L = Lib(e, "srcmap_wasm")
    _cursor(L)
    _helpers(L)
    _sections(L)
    _forms(L)
    _line_rows(L)
    _order(L)
    _mappings(L)
    _strip(L)
    _build(L)
    top = [e.let("srcmap", e.import_local("srcmap", srcmap.FILE))]
    top += L.emit()
    top.append(
        e.ret(
            e.rec(
                p("input_t", e.fld(e.v("R_input"), "type")),
                *[p(name, e.fld(e.v("F_" + name), "func")) for name in EXPORTS],
            )
        )
    )
    return top
