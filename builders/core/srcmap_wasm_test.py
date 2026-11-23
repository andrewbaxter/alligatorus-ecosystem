"""srcmap-wasm-test.atz: srcmap-wasm.atz on the dynamic target, checked as the module compiles (a failed check panics,
failing the build). The expectations come from a reference implementation here in Python.

- A synthetic module (`synthetic()`): sections of every kind the library tells apart (standard, a kept custom one,
  `.debug_*` ones), and a `.debug_line` of two units: line_strp, string and data16 forms in the entry tables, special
  opcodes, extended set_address / end_sequence / an unknown one, advance_pc, advance_line, set_file to a second file,
  set_column (an operand skipped), const_add_pc, fixed_advance_pc, a row of line 0, and rows of the second unit at
  addresses before and equal to the first unit's (ordered, the last row at an address kept). `sections`,
  `line_rows`, `mappings`, `strip` and `build` are each checked against the reference.
- A real one: hello-web's linked module (srcmap_wasm_fixture/linked.wasm, clang's DWARF 5): `build`'s map must
  equal, byte for byte, the one the replaced shell pipeline (llvm tools) wrote (srcmap_wasm_fixture/main.wasm.map), and
  its module the reference's stripping.
"""

import os

from ..eco_mb import entry
from . import srcmap_wasm

FIXTURE = os.path.join(os.path.dirname(__file__), "srcmap_wasm_fixture")
SOURCE = "frames.json"
URL = "main.wasm.map"

VLQ_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


# ---- the reference


def _uleb(b, i):
    r = sh = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 127) << sh
        sh += 7
        if x < 128:
            return r, i


def _sleb(b, i):
    r = sh = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 127) << sh
        sh += 7
        if x < 128:
            if x & 0x40:
                r -= 1 << sh
            return r, i


def enc_uleb(v):
    out = bytearray()
    while True:
        d = v & 127
        v >>= 7
        if v:
            out.append(d | 128)
        else:
            out.append(d)
            return bytes(out)


def enc_sleb(v):
    out = bytearray()
    while True:
        d = v & 127
        v >>= 7
        if (v == 0 and not d & 0x40) or (v == -1 and d & 0x40):
            out.append(d)
            return bytes(out)
        out.append(d | 128)


def ref_sections(b):
    i = 8
    out = []
    while i < len(b):
        start = i
        sid = b[i]
        size, i = _uleb(b, i + 1)
        payload = i
        name = ""
        content = payload
        if sid == 0:
            n, j = _uleb(b, i)
            name = b[j : j + n].decode()
            content = j + n
        out.append((sid, name, start, payload, content, payload + size))
        i = payload + size
    return out


def _find(secs, name):
    return [s for s in secs if s[0] == 0 and s[1] == name][0]


def _cstr(b, i):
    j = b.index(0, i)
    return b[i:j].decode(), j + 1


def _u32(b, i):
    return int.from_bytes(b[i : i + 4], "little"), i + 4


def ref_rows(b, secs):
    line = _find(secs, ".debug_line")
    rows = []
    i = line[4]
    while i < line[5]:
        unit_len, i = _u32(b, i)
        unit_end = i + unit_len
        i += 4  # version, address size, segment selector size
        header_len, i = _u32(b, i)
        prog = i + header_len
        min_inst = b[i]
        i += 3
        line_base = b[i] - 256 if b[i] >= 128 else b[i]
        line_range = b[i + 1]
        opcode_base = b[i + 2]
        i += 3
        std_lens = list(b[i : i + opcode_base - 1])
        i += opcode_base - 1

        def form(f, i):
            if f == 0x08:
                return _cstr(b, i)
            if f in (0x1F, 0x0E):
                off, i = _u32(b, i)
                sec = _find(secs, ".debug_line_str" if f == 0x1F else ".debug_str")
                return _cstr(b, sec[4] + off)[0], i
            if f == 0x0F:
                return _uleb(b, i)
            if f == 0x09:
                n, i = _uleb(b, i)
                return None, i + n
            return None, i + srcmap_wasm.FORM_FIXED[f]

        def entries(i):
            formats = []
            count = b[i]
            i += 1
            for _ in range(count):
                kind, i = _uleb(b, i)
                f, i = _uleb(b, i)
                formats.append((kind, f))
            n, i = _uleb(b, i)
            out = []
            for _ in range(n):
                for kind, f in formats:
                    v, i = form(f, i)
                    if kind == srcmap_wasm.LNCT_PATH:
                        out.append(v)
            return out, i

        _, i = entries(i)
        files, i = entries(i)
        i = prog
        st = {"addr": 0, "file": 1, "line": 1}

        def emit(end):
            rows.append((st["addr"], files[st["file"]], st["line"], end))

        while i < unit_end:
            op = b[i]
            i += 1
            if op >= opcode_base:
                adj = op - opcode_base
                st["addr"] += (adj // line_range) * min_inst
                st["line"] += line_base + adj % line_range
                emit(False)
            elif op == 0:
                n, i = _uleb(b, i)
                ext_end = i + n
                sub = b[i]
                if sub == 1:
                    emit(True)
                    st.update(addr=0, file=1, line=1)
                elif sub == 2:
                    st["addr"] = _u32(b, i + 1)[0]
                i = ext_end
            elif op == 1:
                emit(False)
            elif op == 2:
                v, i = _uleb(b, i)
                st["addr"] += v * min_inst
            elif op == 3:
                v, i = _sleb(b, i)
                st["line"] += v
            elif op == 4:
                st["file"], i = _uleb(b, i)
            elif op == 8:
                st["addr"] += ((255 - opcode_base) // line_range) * min_inst
            elif op == 9:
                st["addr"] += b[i] | b[i + 1] << 8
                i += 2
            else:
                for _ in range(std_lens[op - 1]):
                    _, i = _uleb(b, i)
        i = unit_end
    return rows


def _vlq(v):
    v = -2 * v + 1 if v < 0 else 2 * v
    s = ""
    while True:
        d = v % 32
        v //= 32
        if v > 0:
            d += 32
        s += VLQ_ALPHABET[d]
        if v == 0:
            return s


def ref_mappings(rows, code, file):
    """As the shell pipeline the library replaced: the last row at an address wins, then address order."""
    at = {}
    for addr, f, line, end in rows:
        at[code + addr] = -1 if end or line == 0 or f != file else line - 1
    segs = []
    pc = pl = 0
    for a in sorted(at):
        seg = _vlq(a - pc)
        pc = a
        if at[a] >= 0:
            seg += "A" + _vlq(at[a] - pl) + "A"
            pl = at[a]
        segs.append(seg)
    return ",".join(segs)


def ref_strip(b, secs, url):
    out = bytearray(b[:8])
    for s in secs:
        if not (s[0] == 0 and s[1].startswith(srcmap_wasm.DEBUG_PREFIX)):
            out += b[s[2] : s[5]]
    name = srcmap_wasm.URL_SECTION.encode()
    u = url.encode()
    payload = enc_uleb(len(name)) + name + enc_uleb(len(u)) + u
    return bytes(out + b"\0" + enc_uleb(len(payload)) + payload)


def ref_map(b):
    secs = ref_sections(b)
    code = [s for s in secs if s[0] == srcmap_wasm.SECTION_CODE][0][3]
    return '{"version":3,"sources":["%s"],"names":[],"mappings":"%s"}\n' % (
        SOURCE,
        ref_mappings(ref_rows(b, secs), code, SOURCE),
    )


# ---- the synthetic module


def _section(sid, payload):
    return bytes([sid]) + enc_uleb(len(payload)) + payload


def _custom(name, payload):
    n = name.encode()
    return _section(0, enc_uleb(len(n)) + n + payload)


def _unit(file_table, program):
    """A DWARF 5 line table unit: one directory (a string), the file table `file_table` (its entry formats, count and
    entries), `program`."""
    header = bytes([1, 1, 1, (-5) & 255, 14, 13]) + bytes([0, 1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 1])
    header += bytes([1]) + enc_uleb(1) + enc_uleb(0x08)
    header += enc_uleb(1) + b"/src\0" + file_table
    body = (5).to_bytes(2, "little") + bytes([4, 0]) + len(header).to_bytes(4, "little") + header + program
    return len(body).to_bytes(4, "little") + body


def _files_line_strp(line_strs, files):
    """A file table of paths through `.debug_line_str` (appended to `line_strs`), each with a directory index (udata)
    and an MD5 (data16)."""
    out = bytes([3]) + enc_uleb(1) + enc_uleb(0x1F) + enc_uleb(2) + enc_uleb(0x0F) + enc_uleb(5) + enc_uleb(0x1E)
    out += enc_uleb(len(files))
    for name in files:
        out += len(line_strs).to_bytes(4, "little") + enc_uleb(0) + bytes(range(16))
        line_strs.extend(name.encode() + b"\0")
    return out


def _files_string(files):
    """A file table of string paths, each with a directory index (data1)."""
    out = bytes([2]) + enc_uleb(1) + enc_uleb(0x08) + enc_uleb(2) + enc_uleb(0x0B) + enc_uleb(len(files))
    for name in files:
        out += name.encode() + b"\0" + bytes([0])
    return out


def _set_address(a):
    return bytes([0]) + enc_uleb(5) + bytes([2]) + a.to_bytes(4, "little")


END_SEQUENCE = bytes([0, 1, 1])


def _special(addr_adv, line_adv):
    return bytes([(line_adv + 5) + 14 * addr_adv + 13])


def synthetic():
    line_strs = bytearray()
    unit1 = _unit(
        _files_line_strp(line_strs, [SOURCE, "other.c"]),
        _set_address(0x10)
        + bytes([4])
        + enc_uleb(0)  # set_file 0
        + bytes([3])
        + enc_sleb(4)  # advance_line to 5
        + bytes([1])  # copy
        + _special(3, 2)
        + _special(0, -1)
        + bytes([5])
        + enc_uleb(7)  # set_column (skipped)
        + bytes([8])  # const_add_pc
        + _special(1, 0)
        + bytes([9])
        + (0x123).to_bytes(2, "little")  # fixed_advance_pc
        + bytes([3])
        + enc_sleb(-6)  # line 0
        + bytes([1])
        + bytes([3])
        + enc_sleb(30)
        + bytes([2])
        + enc_uleb(200)  # advance_pc
        + bytes([1])
        + bytes([4])
        + enc_uleb(1)  # the other file
        + _special(2, 1)
        + bytes([0])
        + enc_uleb(2)
        + bytes([0x80, 9])  # an unknown extended opcode
        + bytes([4])
        + enc_uleb(0)
        + _special(4, 3)
        + END_SEQUENCE,
    )
    unit2 = _unit(
        _files_string([SOURCE]),
        _set_address(0x4)
        + bytes([4])
        + enc_uleb(0)
        + bytes([3])
        + enc_sleb(1000)
        + bytes([1])
        + _special(0xC, -2)  # the first unit's first row's address
        + bytes([2])
        + enc_uleb(0x2000)
        + bytes([1])
        + END_SEQUENCE,
    )
    module = b"\0asm\1\0\0\0"
    module += _section(1, bytes([1, 0x60, 0, 0]))
    module += _section(3, bytes([1, 0]))
    module += _section(10, bytes(range(40)))
    module += _custom(".debug_info", bytes([1, 2, 3]))
    module += _custom(".debug_line", unit1 + unit2)
    module += _custom(".debug_line_str", bytes(line_strs))
    module += _custom("producers", bytes([0]))
    return module


# ---- the checks


def _byte_list(builder, data):
    return builder.list_new(
        builder.module_builder.types_byte(),
        *[
            builder.module_builder.as_(builder.number(b - 256 if b > 127 else b), builder.module_builder.types_byte())
            for b in data
        ],
    )


def _render_sections(secs):
    return ";".join("%d,%s,%d,%d,%d,%d" % s for s in secs)


def _render_rows(rows):
    return ";".join("%d,%s,%d,%s" % (a, f, line, "e" if end else "-") for a, f, line, end in rows)


def module(builder):
    mb = builder.module_builder
    byte_t = mb.types_byte()
    int_t = mb.types_int()

    def bytes_t():
        return builder.list_type(byte_t)

    def check(what, got, want):
        return builder.if_only(
            builder.not_(builder.equal(got, want)),
            mb.panic(builder.concatenate(builder.string("srcmap-wasm-test: " + what + ": "), got)),
        )

    def check_bytes(what, got, want):
        """`got` (a byte list) equal to the byte list `want`."""
        return builder.sequence(
            builder.let("__g", got),
            builder.let("__w", want),
            check(
                what + " length",
                builder.to_string(builder.field(builder.use("__g"), "len")),
                builder.to_string(builder.field(builder.use("__w"), "len")),
            ),
            builder.let("__i", builder.record(entry("v", builder.int_of(0)))),
            builder.foreach(
                builder.use("__w"),
                "__b",
                builder.sequence(
                    builder.let(
                        "__x", builder.call_method(builder.use("__g"), "get", builder.field(builder.use("__i"), "v"))
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(mb.as_(builder.use("__x"), int_t), mb.as_(builder.use("__b"), int_t))
                        ),
                        mb.panic(
                            builder.concatenate(
                                builder.string("srcmap-wasm-test: " + what + " differs at "),
                                builder.to_string(builder.field(builder.use("__i"), "v")),
                            )
                        ),
                    ),
                    mb.set(
                        builder.field(builder.use("__i"), "v"),
                        mb.operator_add(builder.field(builder.use("__i"), "v"), builder.int_of(1)),
                    ),
                ),
            ),
        )

    def render_sections(x):
        return [
            builder.let("__rs", builder.list_new(mb.types_string())),
            builder.foreach(
                x,
                "s",
                builder.push(
                    builder.use("__rs"),
                    builder.concatenate(
                        builder.to_string(builder.field(builder.use("s"), "id")),
                        builder.string(","),
                        builder.field(builder.use("s"), "name"),
                        *[
                            x
                            for f in ["start", "payload", "content", "end"]
                            for x in (builder.string(","), builder.to_string(builder.field(builder.use("s"), f)))
                        ],
                    ),
                ),
            ),
        ]

    def render_rows(x):
        return [
            builder.let("__rr", builder.list_new(mb.types_string())),
            builder.foreach(
                x,
                "r",
                builder.push(
                    builder.use("__rr"),
                    builder.concatenate(
                        builder.to_string(builder.field(builder.use("r"), "address")),
                        builder.string(","),
                        builder.field(builder.use("r"), "file"),
                        builder.string(","),
                        builder.to_string(builder.field(builder.use("r"), "line")),
                        builder.string(","),
                        builder.if_else(
                            builder.field(builder.use("r"), "end"),
                            builder.string_constant("e"),
                            builder.string_constant("-"),
                        ),
                    ),
                ),
            ),
        ]

    def lib(name):
        return builder.field(builder.use("sw"), name)

    syn = synthetic()
    syn_secs = ref_sections(syn)
    syn_rows = ref_rows(syn, syn_secs)
    syn_code = [s for s in syn_secs if s[0] == srcmap_wasm.SECTION_CODE][0][3]
    real = open(os.path.join(FIXTURE, "linked.wasm"), "rb").read()
    real_map = open(os.path.join(FIXTURE, "main.wasm.map")).read()
    assert ref_map(real) == real_map, "the reference disagrees with the old pipeline's map"
    assert len(syn_rows) == 13 and len({r[0] for r in syn_rows}) < len(syn_rows)

    x = [
        builder.let("sw", builder.import_local("srcmap_wasm", srcmap_wasm.FILE)),
        builder.let("syn", _byte_list(builder, syn)),
        builder.let("secs", builder.call(lib("sections"), builder.use("syn"))),
        *render_sections(builder.use("secs")),
        check("sections", builder.join(builder.use("__rs"), ";"), builder.string(_render_sections(syn_secs))),
        builder.let("rows", builder.call(lib("line_rows"), builder.tuple(builder.use("syn"), builder.use("secs")))),
        *render_rows(builder.use("rows")),
        check("line_rows", builder.join(builder.use("__rr"), ";"), builder.string(_render_rows(syn_rows))),
        check(
            "mappings",
            builder.call(
                lib("mappings"), builder.tuple(builder.use("rows"), builder.int_of(syn_code), builder.string(SOURCE))
            ),
            builder.string(ref_mappings(syn_rows, syn_code, SOURCE)),
        ),
        check_bytes(
            "strip",
            builder.call(lib("strip"), builder.tuple(builder.use("syn"), builder.use("secs"), builder.string(URL))),
            _byte_list(builder, ref_strip(syn, syn_secs, URL)),
        ),
        builder.let(
            "built",
            builder.call(
                lib("build"),
                builder.module_builder.as_(
                    builder.record(
                        entry("wasm", builder.use("syn")),
                        entry("source", builder.string(SOURCE)),
                        entry("url", builder.string(URL)),
                    ),
                    lib("input_t"),
                ),
            ),
        ),
        check("synthetic map", builder.field(builder.use("built"), "map"), builder.string(ref_map(syn))),
        builder.let(
            "real",
            builder.call(
                lib("build"),
                builder.module_builder.as_(
                    builder.record(
                        entry("wasm", _byte_list(builder, real)),
                        entry("source", builder.string(SOURCE)),
                        entry("url", builder.string(URL)),
                    ),
                    lib("input_t"),
                ),
            ),
        ),
        check("real map", builder.field(builder.use("real"), "map"), builder.string(real_map)),
        check_bytes(
            "real wasm",
            builder.field(builder.use("real"), "wasm"),
            _byte_list(builder, ref_strip(real, ref_sections(real), URL)),
        ),
    ]
    return x
