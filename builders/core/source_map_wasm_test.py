"""source_map_wasm_test.atz: source_map_wasm.atz on the dynamic target, checked as the module compiles (a failed check
panics, failing the build). The expectations come from a reference implementation here in Python.

- A synthetic module (`synthetic()`): sections of every kind the library tells apart (standard, a kept custom one,
  `.debug_*` ones), and a `.debug_line` of two units: line_strp, string and data16 forms in the entry tables, special
  opcodes, extended set_address / end_sequence / an unknown one, advance_pc, advance_line, set_file to a second file,
  set_column (an operand skipped), const_add_pc, fixed_advance_pc, a row of line 0, and rows of the second unit at
  addresses before and equal to the first unit's (ordered, the last row at an address kept). `sections`,
  `line_rows`, `mappings`, `strip` and `build` are each checked against the reference.
- A real one: hello_web's linked module (srcmap_wasm_fixture/linked.wasm, clang's DWARF 5): `build`'s map must
  equal, byte for byte, the one the replaced shell pipeline (llvm tools) wrote (srcmap_wasm_fixture/main.wasm.map), and
  its module the reference's stripping.
"""

import os

from ..source_builder import entry
from . import source_map_wasm

FIXTURE = os.path.join(os.path.dirname(__file__), "srcmap_wasm_fixture")
SOURCE = "frames.json"
URL = "main.wasm.map"

VLQ_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


# ---- the reference


def _read_uleb(data, i):
    result = shift = 0
    while True:
        byte = data[i]
        i += 1
        result |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return result, i


def _read_sleb(data, i):
    result = shift = 0
    while True:
        byte = data[i]
        i += 1
        result |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            if byte & 0x40:
                result -= 1 << shift
            return result, i


def encode_uleb(value):
    out = bytearray()
    while True:
        digit = value & 127
        value >>= 7
        if value:
            out.append(digit | 128)
        else:
            out.append(digit)
            return bytes(out)


def encode_sleb(value):
    out = bytearray()
    while True:
        digit = value & 127
        value >>= 7
        if (value == 0 and not digit & 0x40) or (value == -1 and digit & 0x40):
            out.append(digit)
            return bytes(out)
        out.append(digit | 128)


def reference_sections(data):
    i = 8
    out = []
    while i < len(data):
        start = i
        section_id = data[i]
        size, i = _read_uleb(data, i + 1)
        payload = i
        name = ""
        content = payload
        if section_id == 0:
            name_length, name_start = _read_uleb(data, i)
            name = data[name_start : name_start + name_length].decode()
            content = name_start + name_length
        out.append((section_id, name, start, payload, content, payload + size))
        i = payload + size
    return out


def _find(sections, name):
    return [section for section in sections if section[0] == 0 and section[1] == name][0]


def _c_string(data, i):
    end = data.index(0, i)
    return data[i:end].decode(), end + 1


def _read_u32(data, i):
    return int.from_bytes(data[i : i + 4], "little"), i + 4


def reference_rows(data, sections):
    line_section = _find(sections, ".debug_line")
    rows = []
    i = line_section[4]
    while i < line_section[5]:
        unit_length, i = _read_u32(data, i)
        unit_end = i + unit_length
        i += 4  # version, address size, segment selector size
        header_length, i = _read_u32(data, i)
        program_start = i + header_length
        minimum_instruction_length = data[i]
        i += 3
        line_base = data[i] - 256 if data[i] >= 128 else data[i]
        line_range = data[i + 1]
        opcode_base = data[i + 2]
        i += 3
        standard_lengths = list(data[i : i + opcode_base - 1])
        i += opcode_base - 1

        def read_form(form_code, i):
            if form_code == 0x08:
                return _c_string(data, i)
            if form_code in (0x1F, 0x0E):
                offset, i = _read_u32(data, i)
                section = _find(sections, ".debug_line_str" if form_code == 0x1F else ".debug_str")
                return _c_string(data, section[4] + offset)[0], i
            if form_code == 0x0F:
                return _read_uleb(data, i)
            if form_code == 0x09:
                length, i = _read_uleb(data, i)
                return None, i + length
            return None, i + source_map_wasm.FORM_FIXED[form_code]

        def entries(i):
            formats = []
            count = data[i]
            i += 1
            for _ in range(count):
                kind, i = _read_uleb(data, i)
                form_code, i = _read_uleb(data, i)
                formats.append((kind, form_code))
            entry_count, i = _read_uleb(data, i)
            out = []
            for _ in range(entry_count):
                for kind, form_code in formats:
                    value, i = read_form(form_code, i)
                    if kind == source_map_wasm.LNCT_PATH:
                        out.append(value)
            return out, i

        _, i = entries(i)
        files, i = entries(i)
        i = program_start
        state = {"address": 0, "file": 1, "line": 1}

        def emit(end):
            rows.append((state["address"], files[state["file"]], state["line"], end))

        while i < unit_end:
            opcode = data[i]
            i += 1
            if opcode >= opcode_base:
                adjusted = opcode - opcode_base
                state["address"] += (adjusted // line_range) * minimum_instruction_length
                state["line"] += line_base + adjusted % line_range
                emit(False)
            elif opcode == 0:
                extended_length, i = _read_uleb(data, i)
                extended_end = i + extended_length
                extended_opcode = data[i]
                if extended_opcode == 1:
                    emit(True)
                    state.update(address=0, file=1, line=1)
                elif extended_opcode == 2:
                    state["address"] = _read_u32(data, i + 1)[0]
                i = extended_end
            elif opcode == 1:
                emit(False)
            elif opcode == 2:
                value, i = _read_uleb(data, i)
                state["address"] += value * minimum_instruction_length
            elif opcode == 3:
                value, i = _read_sleb(data, i)
                state["line"] += value
            elif opcode == 4:
                state["file"], i = _read_uleb(data, i)
            elif opcode == 8:
                state["address"] += ((255 - opcode_base) // line_range) * minimum_instruction_length
            elif opcode == 9:
                state["address"] += data[i] | data[i + 1] << 8
                i += 2
            else:
                for _ in range(standard_lengths[opcode - 1]):
                    _, i = _read_uleb(data, i)
        i = unit_end
    return rows


def _vlq(value):
    value = -2 * value + 1 if value < 0 else 2 * value
    text = ""
    while True:
        digit = value % 32
        value //= 32
        if value > 0:
            digit += 32
        text += VLQ_ALPHABET[digit]
        if value == 0:
            return text


def reference_mappings(rows, code, file):
    """As the shell pipeline the library replaced: the last row at an address wins, then address order."""
    line_at = {}
    for row_address, row_file, line, end in rows:
        line_at[code + row_address] = -1 if end or line == 0 or row_file != file else line - 1
    segments = []
    previous_address = previous_line = 0
    for address in sorted(line_at):
        segment = _vlq(address - previous_address)
        previous_address = address
        if line_at[address] >= 0:
            segment += "A" + _vlq(line_at[address] - previous_line) + "A"
            previous_line = line_at[address]
        segments.append(segment)
    return ",".join(segments)


def reference_strip(data, sections, url):
    out = bytearray(data[:8])
    for section in sections:
        if not (section[0] == 0 and section[1].startswith(source_map_wasm.DEBUG_PREFIX)):
            out += data[section[2] : section[5]]
    name = source_map_wasm.URL_SECTION.encode()
    url_bytes = url.encode()
    payload = encode_uleb(len(name)) + name + encode_uleb(len(url_bytes)) + url_bytes
    return bytes(out + b"\0" + encode_uleb(len(payload)) + payload)


def reference_map(data):
    sections = reference_sections(data)
    code = [section for section in sections if section[0] == source_map_wasm.SECTION_CODE][0][3]
    return '{"version":3,"sources":["%s"],"names":[],"mappings":"%s"}\n' % (
        SOURCE,
        reference_mappings(reference_rows(data, sections), code, SOURCE),
    )


# ---- the synthetic module


def _section(section_id, payload):
    return bytes([section_id]) + encode_uleb(len(payload)) + payload


def _custom(name, payload):
    name_bytes = name.encode()
    return _section(0, encode_uleb(len(name_bytes)) + name_bytes + payload)


def _unit(file_table, program):
    """A DWARF 5 line table unit: one directory (a string), the file table `file_table` (its entry formats, count and
    entries), `program`."""
    header = bytes([1, 1, 1, (-5) & 255, 14, 13]) + bytes([0, 1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 1])
    header += bytes([1]) + encode_uleb(1) + encode_uleb(0x08)
    header += encode_uleb(1) + b"/src\0" + file_table
    body = (5).to_bytes(2, "little") + bytes([4, 0]) + len(header).to_bytes(4, "little") + header + program
    return len(body).to_bytes(4, "little") + body


def _files_line_strp(line_strings, files):
    """A file table of paths through `.debug_line_str` (appended to `line_strs`), each with a directory index (udata)
    and an MD5 (data16)."""
    out = (
        bytes([3])
        + encode_uleb(1)
        + encode_uleb(0x1F)
        + encode_uleb(2)
        + encode_uleb(0x0F)
        + encode_uleb(5)
        + encode_uleb(0x1E)
    )
    out += encode_uleb(len(files))
    for name in files:
        out += len(line_strings).to_bytes(4, "little") + encode_uleb(0) + bytes(range(16))
        line_strings.extend(name.encode() + b"\0")
    return out


def _files_string(files):
    """A file table of string paths, each with a directory index (data1)."""
    out = bytes([2]) + encode_uleb(1) + encode_uleb(0x08) + encode_uleb(2) + encode_uleb(0x0B) + encode_uleb(len(files))
    for name in files:
        out += name.encode() + b"\0" + bytes([0])
    return out


def _set_address(address):
    return bytes([0]) + encode_uleb(5) + bytes([2]) + address.to_bytes(4, "little")


END_SEQUENCE = bytes([0, 1, 1])


def _special(address_advance, line_advance):
    return bytes([(line_advance + 5) + 14 * address_advance + 13])


def synthetic():
    line_strings = bytearray()
    unit1 = _unit(
        _files_line_strp(line_strings, [SOURCE, "other.c"]),
        _set_address(0x10)
        + bytes([4])
        + encode_uleb(0)  # set_file 0
        + bytes([3])
        + encode_sleb(4)  # advance_line to 5
        + bytes([1])  # copy
        + _special(3, 2)
        + _special(0, -1)
        + bytes([5])
        + encode_uleb(7)  # set_column (skipped)
        + bytes([8])  # const_add_pc
        + _special(1, 0)
        + bytes([9])
        + (0x123).to_bytes(2, "little")  # fixed_advance_pc
        + bytes([3])
        + encode_sleb(-6)  # line 0
        + bytes([1])
        + bytes([3])
        + encode_sleb(30)
        + bytes([2])
        + encode_uleb(200)  # advance_pc
        + bytes([1])
        + bytes([4])
        + encode_uleb(1)  # the other file
        + _special(2, 1)
        + bytes([0])
        + encode_uleb(2)
        + bytes([0x80, 9])  # an unknown extended opcode
        + bytes([4])
        + encode_uleb(0)
        + _special(4, 3)
        + END_SEQUENCE,
    )
    unit2 = _unit(
        _files_string([SOURCE]),
        _set_address(0x4)
        + bytes([4])
        + encode_uleb(0)
        + bytes([3])
        + encode_sleb(1000)
        + bytes([1])
        + _special(0xC, -2)  # the first unit's first row's address
        + bytes([2])
        + encode_uleb(0x2000)
        + bytes([1])
        + END_SEQUENCE,
    )
    module = b"\0asm\1\0\0\0"
    module += _section(1, bytes([1, 0x60, 0, 0]))
    module += _section(3, bytes([1, 0]))
    module += _section(10, bytes(range(40)))
    module += _custom(".debug_info", bytes([1, 2, 3]))
    module += _custom(".debug_line", unit1 + unit2)
    module += _custom(".debug_line_str", bytes(line_strings))
    module += _custom("producers", bytes([0]))
    return module


# ---- the checks


def _byte_list(builder, data):
    return builder.list_new(
        builder.module_builder.types_byte(),
        *[
            builder.module_builder.as_(
                builder.number(byte - 256 if byte > 127 else byte), builder.module_builder.types_byte()
            )
            for byte in data
        ],
    )


def _render_sections(sections):
    return ";".join("%d,%s,%d,%d,%d,%d" % section for section in sections)


def _render_rows(rows):
    return ";".join("%d,%s,%d,%s" % (address, file, line, "e" if end else "-") for address, file, line, end in rows)


def module(builder):
    module_builder = builder.module_builder
    byte_type = module_builder.types_byte()
    int_type = module_builder.types_int()

    def bytes_type():
        return builder.list_type(byte_type)

    def check(what, got, want):
        return builder.if_only(
            builder.not_(builder.equal(got, want)),
            module_builder.panic(builder.concatenate(builder.string("source_map_wasm_test: " + what + ": "), got)),
        )

    def check_bytes(what, got, want):
        """`got` (a byte list) equal to the byte list `want`."""
        return builder.sequence(
            builder.let("__got", got),
            builder.let("__want", want),
            check(
                what + " length",
                builder.to_string(builder.field(builder.use("__got"), "len")),
                builder.to_string(builder.field(builder.use("__want"), "len")),
            ),
            builder.let("__index", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.use("__want"),
                "__byte",
                builder.sequence(
                    builder.let(
                        "__got_byte",
                        builder.call_method(
                            builder.use("__got"), "get", builder.field(builder.use("__index"), "value")
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                module_builder.as_(builder.use("__got_byte"), int_type),
                                module_builder.as_(builder.use("__byte"), int_type),
                            )
                        ),
                        module_builder.panic(
                            builder.concatenate(
                                builder.string("source_map_wasm_test: " + what + " differs at "),
                                builder.to_string(builder.field(builder.use("__index"), "value")),
                            )
                        ),
                    ),
                    module_builder.set(
                        builder.field(builder.use("__index"), "value"),
                        module_builder.operator_add(builder.field(builder.use("__index"), "value"), builder.int_of(1)),
                    ),
                ),
            ),
        )

    def render_sections(sections):
        return [
            builder.let("__rendered_sections", builder.list_new(module_builder.types_string())),
            builder.foreach(
                sections,
                "section",
                builder.push(
                    builder.use("__rendered_sections"),
                    builder.concatenate(
                        builder.to_string(builder.field(builder.use("section"), "id")),
                        builder.string(","),
                        builder.field(builder.use("section"), "name"),
                        *[
                            part
                            for field in ["start", "payload", "content", "end"]
                            for part in (
                                builder.string(","),
                                builder.to_string(builder.field(builder.use("section"), field)),
                            )
                        ],
                    ),
                ),
            ),
        ]

    def render_rows(rows):
        return [
            builder.let("__rendered_rows", builder.list_new(module_builder.types_string())),
            builder.foreach(
                rows,
                "row",
                builder.push(
                    builder.use("__rendered_rows"),
                    builder.concatenate(
                        builder.to_string(builder.field(builder.use("row"), "address")),
                        builder.string(","),
                        builder.field(builder.use("row"), "file"),
                        builder.string(","),
                        builder.to_string(builder.field(builder.use("row"), "line")),
                        builder.string(","),
                        builder.if_else(
                            builder.field(builder.use("row"), "end"),
                            builder.string_constant("e"),
                            builder.string_constant("-"),
                        ),
                    ),
                ),
            ),
        ]

    def exported(name):
        return builder.field(builder.use("srcmap_wasm"), name)

    synthetic_bytes = synthetic()
    synthetic_sections = reference_sections(synthetic_bytes)
    synthetic_rows = reference_rows(synthetic_bytes, synthetic_sections)
    synthetic_code = [section for section in synthetic_sections if section[0] == source_map_wasm.SECTION_CODE][0][3]
    real = open(os.path.join(FIXTURE, "linked.wasm"), "rb").read()
    real_map = open(os.path.join(FIXTURE, "main.wasm.map")).read()
    assert reference_map(real) == real_map, "the reference disagrees with the old pipeline's map"
    assert len(synthetic_rows) == 13 and len({row[0] for row in synthetic_rows}) < len(synthetic_rows)

    top = [
        builder.let("srcmap_wasm", builder.import_local("srcmap_wasm", source_map_wasm.FILE)),
        builder.let("synthetic", _byte_list(builder, synthetic_bytes)),
        builder.let("sections", builder.call(exported("sections"), builder.use("synthetic"))),
        *render_sections(builder.use("sections")),
        check(
            "sections",
            builder.join(builder.use("__rendered_sections"), ";"),
            builder.string(_render_sections(synthetic_sections)),
        ),
        builder.let(
            "rows",
            builder.call(exported("line_rows"), builder.tuple(builder.use("synthetic"), builder.use("sections"))),
        ),
        *render_rows(builder.use("rows")),
        check(
            "line_rows", builder.join(builder.use("__rendered_rows"), ";"), builder.string(_render_rows(synthetic_rows))
        ),
        check(
            "mappings",
            builder.call(
                exported("mappings"),
                builder.tuple(builder.use("rows"), builder.int_of(synthetic_code), builder.string(SOURCE)),
            ),
            builder.string(reference_mappings(synthetic_rows, synthetic_code, SOURCE)),
        ),
        check_bytes(
            "strip",
            builder.call(
                exported("strip"), builder.tuple(builder.use("synthetic"), builder.use("sections"), builder.string(URL))
            ),
            _byte_list(builder, reference_strip(synthetic_bytes, synthetic_sections, URL)),
        ),
        builder.let(
            "built",
            builder.call(
                exported("build"),
                builder.module_builder.as_(
                    builder.record(
                        entry("wasm", builder.use("synthetic")),
                        entry("source", builder.string(SOURCE)),
                        entry("url", builder.string(URL)),
                    ),
                    exported("input_type"),
                ),
            ),
        ),
        check(
            "synthetic map", builder.field(builder.use("built"), "map"), builder.string(reference_map(synthetic_bytes))
        ),
        builder.let(
            "real",
            builder.call(
                exported("build"),
                builder.module_builder.as_(
                    builder.record(
                        entry("wasm", _byte_list(builder, real)),
                        entry("source", builder.string(SOURCE)),
                        entry("url", builder.string(URL)),
                    ),
                    exported("input_type"),
                ),
            ),
        ),
        check("real map", builder.field(builder.use("real"), "map"), builder.string(real_map)),
        check_bytes(
            "real wasm",
            builder.field(builder.use("real"), "wasm"),
            _byte_list(builder, reference_strip(real, reference_sections(real), URL)),
        ),
    ]
    return top
