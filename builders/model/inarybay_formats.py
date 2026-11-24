"""The inarybay crate's real-world format schemas (crate_tests_build/src/formats.rs), over the mirror API
(inarybay_mirror.py); custom code is the test module's target functions, named as the schema refers to them (see
inarybay_formats_test.py). The crate's `boxed` (a Rust `Box` for recursive types) has no counterpart: a model's
named refs are already indirect."""

BIG = "big"
LITTLE = "little"


def unsigned_integer(mirror, scope, id_, byte_count):
    """Big endian unsigned int from the next `byte_count` bytes."""
    int_node = scope.int(id_, BIG, False)
    mirror.connect(scope.serial().fixed_range(f"{id_}_bytes", byte_count).port(), int_node.input())
    return int_node.output()


def flag(mirror, scope, id_, bits):
    """A bit field (of an MSB-first range) as a bool."""
    int_node = scope.int(f"{id_}_int", BIG, False)
    mirror.connect(bits, int_node.input())
    return scope.bool(id_, int_node.output()).output()


def bits_u8(mirror, scope, id_, bits):
    int_node = scope.int(id_, BIG, False)
    mirror.connect(bits, int_node.input())
    return int_node.output()


def length_string(mirror, scope, id_, byte_count):
    """A big endian length prefix of `byte_count` bytes and UTF-8 bytes."""
    length = unsigned_integer(mirror, scope, f"{id_}_len", byte_count)
    bytes_node = scope.serial().dynamic_bytes(f"{id_}_bytes")
    mirror.connect(length, bytes_node.len())
    return scope.string_utf8(id_, bytes_node.output()).output()


def length16_string(mirror, scope, id_):
    """A u16 big endian length prefix and UTF-8 bytes."""
    return length_string(mirror, scope, id_, 2)


def mqtt(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "MqttPacket")
    scope.rust_root(root_object.output())
    header = serial.fixed_range("hdr", 1).msb_first()
    packet_type = bits_u8(mirror, scope, "packet_type", header.sub(0, 4))
    mirror.connect(bits_u8(mirror, scope, "hdr_flags", header.sub(0, 4)), root_object.field("flags"))
    remaining = serial.varint("remaining_len", False)
    body, body_scope = serial.sized("body")
    mirror.connect(remaining.output(), body.len())
    payload = body_scope.serial().enum_("payload", "Payload")
    mirror.connect(packet_type, payload.tag())
    body_scope.rust_root(payload.output())
    connect = payload.variant("var_connect", "Connect", 1)
    object_node = connect.object("connect_obj", "Connect")
    connect.rust_root(object_node.output())
    mirror.connect(length16_string(mirror, connect, "proto_name"), object_node.field("proto_name"))
    mirror.connect(unsigned_integer(mirror, connect, "level", 1), object_node.field("level"))
    connect_flags = connect.serial().fixed_range("connect_flags", 1).msb_first()
    mirror.connect(flag(mirror, connect, "username", connect_flags.sub(0, 1)), object_node.field("username"))
    mirror.connect(flag(mirror, connect, "password", connect_flags.sub(0, 1)), object_node.field("password"))
    mirror.connect(flag(mirror, connect, "will_retain", connect_flags.sub(0, 1)), object_node.field("will_retain"))
    mirror.connect(bits_u8(mirror, connect, "will_qos", connect_flags.sub(0, 2)), object_node.field("will_qos"))
    mirror.connect(flag(mirror, connect, "will_flag", connect_flags.sub(0, 1)), object_node.field("will_flag"))
    mirror.connect(flag(mirror, connect, "clean_session", connect_flags.sub(0, 1)), object_node.field("clean_session"))
    mirror.connect(unsigned_integer(mirror, connect, "keep_alive", 2), object_node.field("keep_alive"))
    mirror.connect(length16_string(mirror, connect, "client_id"), object_node.field("client_id"))
    other, tag = payload.default("var_other", "Other")
    object_node = other.object("other_obj", "OtherPacket")
    other.rust_root(object_node.output())
    mirror.connect(tag.output(), object_node.field("packet_type"))
    mirror.connect(other.serial().remaining_bytes("other_data").output(), object_node.field("data"))
    mirror.connect(body.output(), root_object.field("payload"))


def tcp(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "TcpSegment")
    scope.rust_root(root_object.output())
    mirror.connect(unsigned_integer(mirror, scope, "src_port", 2), root_object.field("src_port"))
    mirror.connect(unsigned_integer(mirror, scope, "dst_port", 2), root_object.field("dst_port"))
    mirror.connect(unsigned_integer(mirror, scope, "seq", 4), root_object.field("seq"))
    mirror.connect(unsigned_integer(mirror, scope, "ack", 4), root_object.field("ack"))
    byte_12 = serial.fixed_range("b12", 1).msb_first()
    data_offset = bits_u8(mirror, scope, "data_offset", byte_12.sub(0, 4))
    mirror.connect(bits_u8(mirror, scope, "reserved", byte_12.sub(0, 4)), root_object.field("reserved"))
    flags = serial.fixed_range("flags", 1).msb_first()
    for name in ["cwr", "ece", "urg", "ack_flag", "psh", "rst", "syn", "fin"]:
        mirror.connect(flag(mirror, scope, name, flags.sub(0, 1)), root_object.field(name))
    mirror.connect(unsigned_integer(mirror, scope, "window", 2), root_object.field("window"))
    mirror.connect(unsigned_integer(mirror, scope, "checksum", 2), root_object.field("checksum"))
    mirror.connect(unsigned_integer(mirror, scope, "urgent", 2), root_object.field("urgent"))
    options_length = scope.custom("opts_len", "u8", "tcp_options_length_read", "tcp_options_length_write")
    mirror.connect(data_offset, options_length.input("data_offset"))
    options, options_scope = serial.sized("options")
    mirror.connect(options_length.output(), options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("options_bytes").output())
    mirror.connect(options.output(), root_object.field("options"))
    mirror.connect(serial.remaining_bytes("payload").output(), root_object.field("payload"))


def tree(mirror):
    node_procedure = mirror.procedure("tree_node")
    wide = node_procedure.param("wide", "bool")
    node_serial = node_procedure.serial()
    node_object = node_procedure.object("node_obj", "TreeNode")
    node_procedure.rust_root(node_object.output())
    value = node_serial.enum_("value", "Value")
    mirror.connect(wide, value.tag())
    variant = value.variant("var_wide", "Wide", True)
    variant.rust_root(unsigned_integer(mirror, variant, "wide_val", 2))
    variant = value.variant("var_narrow", "Narrow", False)
    variant.rust_root(unsigned_integer(mirror, variant, "narrow_val", 1))
    mirror.connect(value.output(), node_object.field("value"))
    count = unsigned_integer(mirror, node_procedure, "count", 1)
    children, child = node_serial.dynamic_array("children")
    mirror.connect(count, children.len())
    call = child.serial().call("child", node_procedure)
    mirror.connect(wide, call.param("wide"))
    child.rust_root(call.output())
    mirror.connect(children.output(), node_object.field("children"))
    scope = mirror.scope("root")
    root_object = scope.object("obj", "Doc")
    scope.rust_root(root_object.output())
    wide_flag = scope.bool("wide", unsigned_integer(mirror, scope, "wide_byte", 1)).output()
    mirror.connect(wide_flag, root_object.field("wide"))
    call = scope.serial().call("tree", node_procedure)
    mirror.connect(wide_flag, call.param("wide"))
    mirror.connect(call.output(), root_object.field("tree"))


def expr(mirror):
    """Not the crate's: an expression whose union holds itself (`Expr`: `Lit(u8)` or `Sum(list(Expr))`, by a tag
    byte), so themodel-llvm boxes the union (its box declared over the union's view) and a written `Sum`'s terms are
    the boxes' elements, lent as the owned union's borrow."""
    procedure = mirror.procedure("expr_node")
    tag = unsigned_integer(mirror, procedure, "tag", 1)
    value = procedure.serial().enum_("value", "Expr")
    # the root first: the calls inside the procedure take their type from it
    procedure.rust_root(value.output())
    mirror.connect(tag, value.tag())
    variant = value.variant("var_lit", "Lit", 0)
    variant.rust_root(unsigned_integer(mirror, variant, "lit_val", 1))
    variant = value.variant("var_sum", "Sum", 1)
    count = unsigned_integer(mirror, variant, "count", 1)
    terms, term = variant.serial().dynamic_array("terms")
    mirror.connect(count, terms.len())
    term.rust_root(term.serial().call("term", procedure).output())
    variant.rust_root(terms.output())
    scope = mirror.scope("root")
    root_object = scope.object("obj", "Doc")
    scope.rust_root(root_object.output())
    mirror.connect(scope.serial().call("expr", procedure).output(), root_object.field("expr"))


def lowheap(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Line")
    scope.rust_root(root_object.output())
    line = serial.delimited_bytes("line_bytes", b"\r\n")
    mirror.connect(scope.string_utf8("line", line.output()).output(), root_object.field("line"))
    mirror.connect(serial.remaining_bytes("rest").output(), root_object.field("rest"))


def ipv4(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Ipv4Packet")
    scope.rust_root(root_object.output())
    byte_0 = serial.fixed_range("b0", 1).msb_first()
    version = bits_u8(mirror, scope, "version", byte_0.sub(0, 4))
    scope.const_("version_check", version, 4)
    ihl = bits_u8(mirror, scope, "ihl", byte_0.sub(0, 4))
    mirror.connect(unsigned_integer(mirror, scope, "dscp_ecn", 1), root_object.field("dscp_ecn"))
    mirror.connect(unsigned_integer(mirror, scope, "total_len", 2), root_object.field("total_len"))
    mirror.connect(unsigned_integer(mirror, scope, "ident", 2), root_object.field("ident"))
    flags_fragment = serial.fixed_range("flags_frag", 2).msb_first()
    mirror.connect(bits_u8(mirror, scope, "flags", flags_fragment.sub(0, 3)), root_object.field("flags"))
    fragment = scope.int("frag_offset", BIG, False)
    mirror.connect(flags_fragment.sub(0, 13), fragment.input())
    mirror.connect(fragment.output(), root_object.field("frag_offset"))
    mirror.connect(unsigned_integer(mirror, scope, "ttl", 1), root_object.field("ttl"))
    mirror.connect(unsigned_integer(mirror, scope, "protocol", 1), root_object.field("protocol"))
    mirror.connect(unsigned_integer(mirror, scope, "checksum", 2), root_object.field("checksum"))
    mirror.connect(serial.fixed_range("src", 4).port(), root_object.field("src"))
    mirror.connect(serial.fixed_range("dst", 4).port(), root_object.field("dst"))
    options_length = scope.custom("opts_len", "u8", "tcp_options_length_read", "tcp_options_length_write")
    mirror.connect(ihl, options_length.input("ihl"))
    options, options_scope = serial.sized("options")
    mirror.connect(options_length.output(), options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("options_bytes").output())
    mirror.connect(options.output(), root_object.field("options"))
    mirror.connect(serial.remaining_bytes("payload").output(), root_object.field("payload"))


PNG_SIGNATURE = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])


def _png_body(mirror, data_scope, kind):
    """A chunk's body: IHDR parsed, any other chunk kept raw with its kind."""
    body = data_scope.serial().enum_("body", "ChunkBody")
    mirror.connect(kind, body.tag())
    data_scope.rust_root(body.output())
    ihdr = body.variant("var_ihdr", "Ihdr", b"IHDR")
    object_node = ihdr.object("ihdr_obj", "Ihdr")
    ihdr.rust_root(object_node.output())
    mirror.connect(unsigned_integer(mirror, ihdr, "width", 4), object_node.field("width"))
    mirror.connect(unsigned_integer(mirror, ihdr, "height", 4), object_node.field("height"))
    for name in ["bit_depth", "color_type", "compression", "filter", "interlace"]:
        mirror.connect(unsigned_integer(mirror, ihdr, name, 1), object_node.field(name))
    other, tag = body.default("var_other", "Other")
    object_node = other.object("other_obj", "OtherChunk")
    other.rust_root(object_node.output())
    mirror.connect(tag.output(), object_node.field("kind"))
    mirror.connect(other.serial().remaining_bytes("other_data").output(), object_node.field("data"))


def png(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Png")
    scope.rust_root(root_object.output())
    scope.const_("sig", serial.fixed_range("sig_bytes", 8).port(), PNG_SIGNATURE)
    chunks, chunk = serial.remaining_array("chunks")
    chunk_serial = chunk.serial()
    chunk_obj = chunk.object("chunk_obj", "Chunk")
    chunk.rust_root(chunk_obj.output())
    length = unsigned_integer(mirror, chunk, "chunk_len", 4)
    kind = chunk_serial.fixed_range("kind_bytes", 4).port()
    data, data_scope = chunk_serial.sized("data")
    mirror.connect(length, data.len())
    _png_body(mirror, data_scope, kind)
    mirror.connect(data.output(), chunk_obj.field("body"))
    mirror.connect(unsigned_integer(mirror, chunk, "crc", 4), chunk_obj.field("crc"))
    mirror.connect(chunks.output(), root_object.field("chunks"))


def dns(mirror):
    name_procedure = mirror.procedure("dns_name")
    name_serial = name_procedure.serial()
    label_length = unsigned_integer(mirror, name_procedure, "label_len", 1)
    label = name_serial.enum_("label", "Name")
    mirror.connect(label_length, label.tag())
    # set before the recursive call so the call's output is typed
    name_procedure.rust_root(label.output())
    label.variant_unit("End", 0)
    part, tag = label.default("var_part", "Part")
    part_object = part.object("part_obj", "Label")
    part.rust_root(part_object.output())
    text_bytes = part.serial().dynamic_bytes("text_bytes")
    mirror.connect(tag.output(), text_bytes.len())
    mirror.connect(part.string_utf8("text", text_bytes.output()).output(), part_object.field("text"))
    next_call = part.serial().call("next", name_procedure)
    mirror.connect(next_call.output(), part_object.field("next"))

    scope = mirror.scope("root")
    serial = scope.serial()
    message = scope.object("msg", "DnsMessage")
    scope.rust_root(message.output())
    mirror.connect(unsigned_integer(mirror, scope, "id", 2), message.field("id"))
    flags = serial.fixed_range("flags", 2).msb_first()
    mirror.connect(flag(mirror, scope, "qr", flags.sub(0, 1)), message.field("qr"))
    mirror.connect(bits_u8(mirror, scope, "opcode", flags.sub(0, 4)), message.field("opcode"))
    for name in ["aa", "tc", "rd", "ra"]:
        mirror.connect(flag(mirror, scope, name, flags.sub(0, 1)), message.field(name))
    mirror.connect(bits_u8(mirror, scope, "z", flags.sub(0, 3)), message.field("z"))
    mirror.connect(bits_u8(mirror, scope, "rcode", flags.sub(0, 4)), message.field("rcode"))
    qdcount = unsigned_integer(mirror, scope, "qdcount", 2)
    for name in ["ancount", "nscount", "arcount"]:
        mirror.connect(unsigned_integer(mirror, scope, name, 2), message.field(name))
    questions, question = serial.dynamic_array("questions")
    mirror.connect(qdcount, questions.len())
    question_object = question.object("q_obj", "Question")
    question.rust_root(question_object.output())
    mirror.connect(question.serial().call("name", name_procedure).output(), question_object.field("name"))
    mirror.connect(unsigned_integer(mirror, question, "qtype", 2), question_object.field("qtype"))
    mirror.connect(unsigned_integer(mirror, question, "qclass", 2), question_object.field("qclass"))
    mirror.connect(questions.output(), message.field("questions"))
    mirror.connect(serial.remaining_bytes("rest").output(), message.field("rest"))

    # Not in the crate's schema: its dns_name_standalone test calls the procedure's generated functions directly;
    # here a procedure is reached only through a top-level scope, so one (prefix `name`) is just the call.
    standalone = mirror.scope("name_root", prefix="name")
    standalone.rust_root(standalone.serial().call("name", name_procedure).output())


def websocket(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Frame")
    scope.rust_root(root_object.output())
    byte_0 = serial.fixed_range("b0", 1).msb_first()
    mirror.connect(flag(mirror, scope, "fin", byte_0.sub(0, 1)), root_object.field("fin"))
    mirror.connect(bits_u8(mirror, scope, "rsv", byte_0.sub(0, 3)), root_object.field("rsv"))
    mirror.connect(bits_u8(mirror, scope, "opcode", byte_0.sub(0, 4)), root_object.field("opcode"))
    byte_1 = serial.fixed_range("b1", 1).msb_first()
    masked = flag(mirror, scope, "masked", byte_1.sub(0, 1))
    length_7 = bits_u8(mirror, scope, "len7", byte_1.sub(0, 7))
    extended_length = serial.enum_("ext_len", "ExtLen")
    mirror.connect(length_7, extended_length.tag())
    # each variant produces the payload length (a single outer value with three producers, one per path)
    length_sources = []
    variant = extended_length.variant("var_u16", "U16", 126)
    object_node = variant.object("u16_obj", "ExtU16")
    variant.rust_root(object_node.output())
    widen = variant.custom("u16_widen", "u64", "websocket_u16_widen_read", "websocket_u16_widen_write")
    mirror.connect(unsigned_integer(mirror, variant, "len16", 2), widen.input("narrow"))
    length_sources.append(widen.output())
    variant = extended_length.variant("var_u64", "U64", 127)
    object_node = variant.object("u64_obj", "ExtU64")
    variant.rust_root(object_node.output())
    length_sources.append(unsigned_integer(mirror, variant, "len64", 8))
    variant, tag = extended_length.default("var_small", "Small")
    object_node = variant.object("small_obj", "ExtSmall")
    variant.rust_root(object_node.output())
    widen = variant.custom("small_widen", "u64", "websocket_small_widen_read", "websocket_small_widen_write")
    mirror.connect(tag.output(), widen.input("narrow"))
    length_sources.append(widen.output())
    mirror.connect(extended_length.output(), root_object.field("ext"))
    mask, mask_scope = serial.option("mask")
    mirror.connect(masked, mask.present())
    mask_scope.rust_root(mask_scope.serial().fixed_range("key", 4).port())
    mirror.connect(mask.output(), root_object.field("mask"))
    payload = serial.dynamic_bytes("payload")
    for source in length_sources:
        mirror.connect(source, payload.len())
    mirror.connect(payload.output(), root_object.field("payload"))


def png_crc(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Png")
    scope.rust_root(root_object.output())
    scope.const_("sig", serial.fixed_range("sig_bytes", 8).port(), PNG_SIGNATURE)
    chunks, chunk = serial.remaining_array("chunks")
    chunk_serial = chunk.serial()
    length = unsigned_integer(mirror, chunk, "chunk_len", 4)
    body_cap, body_scope = chunk_serial.captured("body_cap")
    body_serial = body_scope.serial()
    kind = body_serial.fixed_range("kind_bytes", 4).port()
    data, data_scope = body_serial.sized("data")
    mirror.connect(length, data.len())
    _png_body(mirror, data_scope, kind)
    body_scope.rust_root(data.output())
    # the chunk's value is just the body; the CRC is checked and derived
    chunk.rust_root(body_cap.output())
    crc = unsigned_integer(mirror, chunk, "crc", 4)
    crc_check = chunk.computed("crc_check", "png_crc_check", "png_crc_compute")
    mirror.connect(body_cap.bytes(), crc_check.context("bytes"))
    mirror.connect(crc, crc_check.input("crc"))
    mirror.connect(chunks.output(), root_object.field("chunks"))


def labels(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Name")
    scope.rust_root(root_object.output())
    labels_, label = serial.array_until("labels")
    length = unsigned_integer(mirror, label, "label_len", 1)
    enum_node = label.serial().enum_("label", "Label")
    mirror.connect(length, enum_node.tag())
    label.rust_root(enum_node.output())
    enum_node.variant_unit("End", 0)
    part, tag = enum_node.default("var_part", "Part")
    bytes_node = part.serial().dynamic_bytes("text_bytes")
    mirror.connect(tag.output(), bytes_node.len())
    part.rust_root(part.string_utf8("text", bytes_node.output()).output())
    is_end = label.derive("is_end", "bool", "labels_is_end")
    mirror.connect(enum_node.output(), is_end.input("label"))
    mirror.connect(is_end.output(), labels_.stop())
    mirror.connect(labels_.output(), root_object.field("labels"))


def table(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Table")
    scope.rust_root(root_object.output())
    count = unsigned_integer(mirror, scope, "count", 1)
    entries, entry = serial.dynamic_array("entries")
    mirror.connect(count, entries.len())
    entry_object = entry.object("entry_obj", "Entry")
    entry.rust_root(entry_object.output())
    offset = unsigned_integer(mirror, entry, "offset", 4)
    mirror.connect(offset, entry_object.field("offset"))
    data, data_scope = entry.serial().at("data")
    mirror.connect(offset, data.pos())
    data_scope.rust_root(length16_string(mirror, data_scope, "text"))
    mirror.connect(data.output(), entry_object.field("text"))
    mirror.connect(entries.output(), root_object.field("entries"))
    # everything after the table that isn't reached through an offset
    mirror.connect(serial.remaining_bytes("rest").output(), root_object.field("rest"))


def trailer(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Trailer")
    scope.rust_root(root_object.output())
    footer, footer_scope = serial.at_end("footer")
    mirror.connect(scope.derive("footer_dist", "u64", "trailer_footer_distance").output(), footer.pos())
    footer_scope.const_("footer_magic", footer_scope.serial().fixed_range("footer_magic_bytes", 2).port(), b"FT")
    body_length = unsigned_integer(mirror, footer_scope, "body_len", 2)
    footer_scope.rust_root(unsigned_integer(mirror, footer_scope, "version", 1))
    mirror.connect(footer.output(), root_object.field("version"))
    body = serial.dynamic_bytes("body")
    mirror.connect(body_length, body.len())
    mirror.connect(body.output(), root_object.field("body"))
    section_length = unsigned_integer(mirror, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    mirror.connect(section_length, section.len())
    section_object = section_scope.object("section_obj", "Section")
    section_scope.rust_root(section_object.output())
    section_trailer, trailer_scope = section_scope.serial().at_end("section_trailer")
    mirror.connect(
        section_scope.derive("section_trailer_dist", "u64", "trailer_section_distance").output(), section_trailer.pos()
    )
    data_length = unsigned_integer(mirror, trailer_scope, "data_len", 1)
    trailer_scope.rust_root(unsigned_integer(mirror, trailer_scope, "check", 2))
    mirror.connect(section_trailer.output(), section_object.field("check"))
    data = section_scope.serial().dynamic_bytes("data")
    mirror.connect(data_length, data.len())
    mirror.connect(data.output(), section_object.field("data"))
    mirror.connect(section.output(), root_object.field("section"))


def sized_at(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "SizedAt")
    scope.rust_root(root_object.output())
    mirror.connect(unsigned_integer(mirror, scope, "pad", 1), root_object.field("pad"))
    section_length = unsigned_integer(mirror, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    mirror.connect(section_length, section.len())
    section_object = section_scope.object("section_obj", "Section")
    section_scope.rust_root(section_object.output())
    first, first_scope = section_scope.serial().at("first")
    mirror.connect(section_scope.derive("first_pos", "u64", "sized_at_first_position").output(), first.pos())
    first_scope.rust_root(unsigned_integer(mirror, first_scope, "first_value", 1))
    mirror.connect(first.output(), section_object.field("first"))
    mirror.connect(section_scope.serial().remaining_bytes("rest").output(), section_object.field("rest"))
    mirror.connect(section.output(), root_object.field("section"))


def sized_scan(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "SizedScan")
    scope.rust_root(root_object.output())
    section_length = unsigned_integer(mirror, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    mirror.connect(section_length, section.len())
    section_object = section_scope.object("section_obj", "Section")
    section_scope.rust_root(section_object.output())
    mirror.connect(unsigned_integer(mirror, section_scope, "lead", 1), section_object.field("lead"))
    found, found_scope = section_scope.serial().scan_back("found", b"END", 10)
    found_scope.rust_root(unsigned_integer(mirror, found_scope, "value", 1))
    mirror.connect(found.output(), section_object.field("value"))
    mirror.connect(section.output(), root_object.field("section"))
    mirror.connect(unsigned_integer(mirror, scope, "after", 1), root_object.field("after"))


def uint_little_endian(mirror, scope, id_, byte_count):
    """Little endian unsigned int from the next `byte_count` bytes."""
    int_node = scope.int(id_, LITTLE, False)
    mirror.connect(scope.serial().fixed_range(f"{id_}_bytes", byte_count).port(), int_node.input())
    return int_node.output()


def zip_bytes(mirror, scope, id_, length):
    """Bytes whose length is a field read earlier."""
    bytes_node = scope.serial().dynamic_bytes(id_)
    mirror.connect(length, bytes_node.len())
    return bytes_node.output()


def zip_(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Zip")
    scope.rust_root(root_object.output())

    # end of central directory
    eocd, eocd_scope = serial.scan_back("eocd", b"PK\x05\x06", 22 + 65535)
    object_node = eocd_scope.object("eocd_obj", "Eocd")
    eocd_scope.rust_root(object_node.output())
    mirror.connect(uint_little_endian(mirror, eocd_scope, "disk", 2), object_node.field("disk"))
    mirror.connect(uint_little_endian(mirror, eocd_scope, "cd_disk", 2), object_node.field("cd_disk"))
    mirror.connect(uint_little_endian(mirror, eocd_scope, "disk_entries", 2), object_node.field("disk_entries"))
    entry_count = uint_little_endian(mirror, eocd_scope, "entry_count", 2)
    central_directory_size = uint_little_endian(mirror, eocd_scope, "cd_size", 4)
    central_directory_offset = uint_little_endian(mirror, eocd_scope, "cd_offset", 4)
    comment_length = uint_little_endian(mirror, eocd_scope, "comment_len", 2)
    mirror.connect(zip_bytes(mirror, eocd_scope, "comment", comment_length), object_node.field("comment"))
    mirror.connect(eocd.output(), root_object.field("eocd"))
    mirror.connect(central_directory_offset, root_object.field("cd_offset"))
    mirror.connect(central_directory_size, root_object.field("cd_size"))

    # central directory
    central_directory, central_directory_scope = serial.at("cd")
    mirror.connect(central_directory_offset, central_directory.pos())
    entries, entry = central_directory_scope.serial().dynamic_array("entries")
    mirror.connect(entry_count, entries.len())
    object_node = entry.object("entry_obj", "Entry")
    entry.rust_root(object_node.output())
    entry.const_("cd_sig", entry.serial().fixed_range("cd_sig_bytes", 4).port(), b"PK\x01\x02")
    mirror.connect(entry.serial().fixed_range("versions", 4).port(), object_node.field("versions"))
    mirror.connect(uint_little_endian(mirror, entry, "flags", 2), object_node.field("flags"))
    mirror.connect(uint_little_endian(mirror, entry, "method", 2), object_node.field("method"))
    mirror.connect(entry.serial().fixed_range("modified", 4).port(), object_node.field("modified"))
    mirror.connect(uint_little_endian(mirror, entry, "crc", 4), object_node.field("crc"))
    compressed_size = uint_little_endian(mirror, entry, "compressed_size", 4)
    mirror.connect(uint_little_endian(mirror, entry, "size", 4), object_node.field("size"))
    name_length = uint_little_endian(mirror, entry, "name_len", 2)
    extra_length = uint_little_endian(mirror, entry, "extra_len", 2)
    comment_length = uint_little_endian(mirror, entry, "comment_len", 2)
    mirror.connect(entry.serial().fixed_range("attrs", 8).port(), object_node.field("attrs"))
    local_offset = uint_little_endian(mirror, entry, "local_offset", 4)
    mirror.connect(local_offset, object_node.field("local_offset"))
    mirror.connect(zip_bytes(mirror, entry, "name", name_length), object_node.field("name"))
    mirror.connect(zip_bytes(mirror, entry, "extra", extra_length), object_node.field("extra"))
    mirror.connect(zip_bytes(mirror, entry, "comment", comment_length), object_node.field("comment"))

    # local header and data
    local, local_scope = entry.serial().at("local")
    mirror.connect(local_offset, local.pos())
    local_object = local_scope.object("local_obj", "Local")
    local_scope.rust_root(local_object.output())
    local_scope.const_("local_sig", local_scope.serial().fixed_range("local_sig_bytes", 4).port(), b"PK\x03\x04")
    # version, flags, method, time, date, crc, sizes: duplicated from the central directory (or zero, with a data
    # descriptor)
    mirror.connect(local_scope.serial().fixed_range("header", 22).port(), local_object.field("header"))
    name_length = uint_little_endian(mirror, local_scope, "local_name_len", 2)
    extra_length = uint_little_endian(mirror, local_scope, "local_extra_len", 2)
    mirror.connect(zip_bytes(mirror, local_scope, "local_name", name_length), local_object.field("name"))
    mirror.connect(zip_bytes(mirror, local_scope, "local_extra", extra_length), local_object.field("extra"))
    # the size comes from the central directory, which is authoritative
    mirror.connect(zip_bytes(mirror, local_scope, "data", compressed_size), local_object.field("data"))
    mirror.connect(local.output(), object_node.field("local"))
    central_directory_scope.rust_root(entries.output())
    mirror.connect(central_directory.output(), root_object.field("entries"))


def bench_message(mirror):
    """The crate's shared/bench_msg.rs schema."""
    scope = mirror.scope("root")
    serial = scope.serial()
    root_object = scope.object("obj", "Msg")
    scope.rust_root(root_object.output())
    magic = scope.int("magic", LITTLE, False)
    mirror.connect(serial.fixed_range("magic_bytes", 4).port(), magic.input())
    scope.const_("magic_check", magic.output(), 0x4D53474E)
    version = scope.int("version", LITTLE, False)
    mirror.connect(serial.fixed_range("version_bytes", 2).port(), version.input())
    mirror.connect(version.output(), root_object.field("version"))
    flags = serial.fixed_range("flags", 1)
    for name, bits in [("compressed", 1), ("priority", 3), ("kind", 4)]:
        int_node = scope.int(name, LITTLE, False)
        mirror.connect(flags.sub(0, bits), int_node.input())
        mirror.connect(int_node.output(), root_object.field(name))
    body_length = scope.int("body_len", LITTLE, False)
    mirror.connect(serial.fixed_range("body_len_bytes", 4).port(), body_length.input())
    body = serial.dynamic_bytes("body")
    mirror.connect(body_length.output(), body.len())
    mirror.connect(body.output(), root_object.field("body"))
    count = scope.int("count", LITTLE, False)
    mirror.connect(serial.fixed_range("count_bytes", 2).port(), count.input())
    records, record_scope = serial.dynamic_array("records")
    mirror.connect(count.output(), records.len())
    record_serial = record_scope.serial()
    record_object = record_scope.object("rec_obj", "Record")
    record_scope.rust_root(record_object.output())
    id_ = record_scope.int("id", LITTLE, False)
    mirror.connect(record_serial.fixed_range("id_bytes", 4).port(), id_.input())
    mirror.connect(id_.output(), record_object.field("id"))
    tag = record_scope.int("tag", LITTLE, False)
    mirror.connect(record_serial.fixed_range("tag_bytes", 1).port(), tag.input())
    enum_node = record_serial.enum_("payload", "Payload")
    mirror.connect(tag.output(), enum_node.tag())
    variant = enum_node.variant("var_point", "Point", 0)
    object_node = variant.object("point_obj", "Point")
    variant.rust_root(object_node.output())
    for name in ["x", "y"]:
        int_node = variant.int(name, LITTLE, True)
        mirror.connect(variant.serial().fixed_range(f"{name}_bytes", 4).port(), int_node.input())
        mirror.connect(int_node.output(), object_node.field(name))
    variant = enum_node.variant("var_label", "Label", 1)
    object_node = variant.object("label_obj", "Label")
    variant.rust_root(object_node.output())
    length = variant.int("label_len", LITTLE, False)
    mirror.connect(variant.serial().fixed_range("label_len_bytes", 1).port(), length.input())
    bytes_node = variant.serial().dynamic_bytes("label_bytes")
    mirror.connect(length.output(), bytes_node.len())
    mirror.connect(variant.string_utf8("text", bytes_node.output()).output(), object_node.field("text"))
    mirror.connect(enum_node.output(), record_object.field("payload"))
    mirror.connect(records.output(), root_object.field("records"))


CASES = {
    "mqtt": mqtt,
    "tcp": tcp,
    "tree": tree,
    "expr": expr,
    "lowheap": lowheap,
    "ipv4": ipv4,
    "png": png,
    "dns": dns,
    "websocket": websocket,
    "png_crc": png_crc,
    "labels": labels,
    "table": table,
    "trailer": trailer,
    "sized_at": sized_at,
    "zip": zip_,
    "sized_scan": sized_scan,
    "bench_msg": bench_message,
}
