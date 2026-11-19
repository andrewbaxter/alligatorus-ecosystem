"""The inarybay crate's real-world format schemas (crate_tests_build/src/formats.rs), over the mirror API
(iby_mirror.py); custom code is the test module's target functions, named as the schema refers to them (see
inarybay_formats_test.py). The crate's `boxed` (a Rust `Box` for recursive types) has no counterpart: a model's
named refs are already indirect."""

BIG = "big"
LITTLE = "little"


def uint(m, scope, id_, nbytes):
    """Big endian unsigned int from the next `nbytes` bytes."""
    i = scope.int(id_, BIG, False)
    m.connect(scope.serial().fixed_range(f"{id_}_bytes", nbytes).port(), i.input())
    return i.output()


def flag(m, scope, id_, bits):
    """A bit field (of an MSB-first range) as a bool."""
    i = scope.int(f"{id_}_int", BIG, False)
    m.connect(bits, i.input())
    return scope.bool(id_, i.output()).output()


def bits_u8(m, scope, id_, bits):
    i = scope.int(id_, BIG, False)
    m.connect(bits, i.input())
    return i.output()


def len_string(m, scope, id_, nbytes):
    """A big endian length prefix of `nbytes` bytes and UTF-8 bytes."""
    ln = uint(m, scope, f"{id_}_len", nbytes)
    b = scope.serial().dynamic_bytes(f"{id_}_bytes")
    m.connect(ln, b.len())
    return scope.string_utf8(id_, b.output()).output()


def len16_string(m, scope, id_):
    """A u16 big endian length prefix and UTF-8 bytes."""
    return len_string(m, scope, id_, 2)


def mqtt(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "MqttPacket")
    scope.rust_root(obj.output())
    hdr = serial.fixed_range("hdr", 1).msb_first()
    packet_type = bits_u8(m, scope, "packet_type", hdr.sub(0, 4))
    m.connect(bits_u8(m, scope, "hdr_flags", hdr.sub(0, 4)), obj.field("flags"))
    remaining = serial.varint("remaining_len", False)
    body, body_scope = serial.sized("body")
    m.connect(remaining.output(), body.len())
    payload = body_scope.serial().enum_("payload", "Payload")
    m.connect(packet_type, payload.tag())
    body_scope.rust_root(payload.output())
    c = payload.variant("var_connect", "Connect", 1)
    o = c.object("connect_obj", "Connect")
    c.rust_root(o.output())
    m.connect(len16_string(m, c, "proto_name"), o.field("proto_name"))
    m.connect(uint(m, c, "level", 1), o.field("level"))
    cf = c.serial().fixed_range("connect_flags", 1).msb_first()
    m.connect(flag(m, c, "username", cf.sub(0, 1)), o.field("username"))
    m.connect(flag(m, c, "password", cf.sub(0, 1)), o.field("password"))
    m.connect(flag(m, c, "will_retain", cf.sub(0, 1)), o.field("will_retain"))
    m.connect(bits_u8(m, c, "will_qos", cf.sub(0, 2)), o.field("will_qos"))
    m.connect(flag(m, c, "will_flag", cf.sub(0, 1)), o.field("will_flag"))
    m.connect(flag(m, c, "clean_session", cf.sub(0, 1)), o.field("clean_session"))
    m.connect(uint(m, c, "keep_alive", 2), o.field("keep_alive"))
    m.connect(len16_string(m, c, "client_id"), o.field("client_id"))
    other, tag = payload.default("var_other", "Other")
    o = other.object("other_obj", "OtherPacket")
    other.rust_root(o.output())
    m.connect(tag.output(), o.field("packet_type"))
    m.connect(other.serial().remaining_bytes("other_data").output(), o.field("data"))
    m.connect(body.output(), obj.field("payload"))


def tcp(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "TcpSegment")
    scope.rust_root(obj.output())
    m.connect(uint(m, scope, "src_port", 2), obj.field("src_port"))
    m.connect(uint(m, scope, "dst_port", 2), obj.field("dst_port"))
    m.connect(uint(m, scope, "seq", 4), obj.field("seq"))
    m.connect(uint(m, scope, "ack", 4), obj.field("ack"))
    b12 = serial.fixed_range("b12", 1).msb_first()
    data_offset = bits_u8(m, scope, "data_offset", b12.sub(0, 4))
    m.connect(bits_u8(m, scope, "reserved", b12.sub(0, 4)), obj.field("reserved"))
    fl = serial.fixed_range("flags", 1).msb_first()
    for name in ["cwr", "ece", "urg", "ack_flag", "psh", "rst", "syn", "fin"]:
        m.connect(flag(m, scope, name, fl.sub(0, 1)), obj.field(name))
    m.connect(uint(m, scope, "window", 2), obj.field("window"))
    m.connect(uint(m, scope, "checksum", 2), obj.field("checksum"))
    m.connect(uint(m, scope, "urgent", 2), obj.field("urgent"))
    opts_len = scope.custom("opts_len", "u8", "tcp_opts_len_read", "tcp_opts_len_write")
    m.connect(data_offset, opts_len.input("data_offset"))
    options, options_scope = serial.sized("options")
    m.connect(opts_len.output(), options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("options_bytes").output())
    m.connect(options.output(), obj.field("options"))
    m.connect(serial.remaining_bytes("payload").output(), obj.field("payload"))


def tree(m):
    node_proc = m.procedure("tree_node")
    wide = node_proc.param("wide", "bool")
    ns = node_proc.serial()
    no = node_proc.object("node_obj", "TreeNode")
    node_proc.rust_root(no.output())
    value = ns.enum_("value", "Value")
    m.connect(wide, value.tag())
    v = value.variant("var_wide", "Wide", True)
    v.rust_root(uint(m, v, "wide_val", 2))
    v = value.variant("var_narrow", "Narrow", False)
    v.rust_root(uint(m, v, "narrow_val", 1))
    m.connect(value.output(), no.field("value"))
    count = uint(m, node_proc, "count", 1)
    children, child = ns.dynamic_array("children")
    m.connect(count, children.len())
    call = child.serial().call("child", node_proc)
    m.connect(wide, call.param("wide"))
    child.rust_root(call.output())
    m.connect(children.output(), no.field("children"))
    scope = m.scope("root")
    obj = scope.object("obj", "Doc")
    scope.rust_root(obj.output())
    w = scope.bool("wide", uint(m, scope, "wide_byte", 1)).output()
    m.connect(w, obj.field("wide"))
    call = scope.serial().call("tree", node_proc)
    m.connect(w, call.param("wide"))
    m.connect(call.output(), obj.field("tree"))


def expr(m):
    """Not the crate's: an expression whose union holds itself (`Expr`: `Lit(u8)` or `Sum(list(Expr))`, by a tag
    byte), so themodel-llvm boxes the union (its box declared over the union's view) and a written `Sum`'s terms are
    the boxes' elements, lent as the owned union's borrow."""
    proc = m.procedure("expr_node")
    tag = uint(m, proc, "tag", 1)
    value = proc.serial().enum_("value", "Expr")
    # the root first: the calls inside the procedure take their type from it
    proc.rust_root(value.output())
    m.connect(tag, value.tag())
    v = value.variant("var_lit", "Lit", 0)
    v.rust_root(uint(m, v, "lit_val", 1))
    v = value.variant("var_sum", "Sum", 1)
    count = uint(m, v, "count", 1)
    terms, term = v.serial().dynamic_array("terms")
    m.connect(count, terms.len())
    term.rust_root(term.serial().call("term", proc).output())
    v.rust_root(terms.output())
    scope = m.scope("root")
    obj = scope.object("obj", "Doc")
    scope.rust_root(obj.output())
    m.connect(scope.serial().call("expr", proc).output(), obj.field("expr"))


def lowheap(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Line")
    scope.rust_root(obj.output())
    line = serial.delimited_bytes("line_bytes", b"\r\n")
    m.connect(scope.string_utf8("line", line.output()).output(), obj.field("line"))
    m.connect(serial.remaining_bytes("rest").output(), obj.field("rest"))


def ipv4(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Ipv4Packet")
    scope.rust_root(obj.output())
    b0 = serial.fixed_range("b0", 1).msb_first()
    version = bits_u8(m, scope, "version", b0.sub(0, 4))
    scope.const_("version_check", version, 4)
    ihl = bits_u8(m, scope, "ihl", b0.sub(0, 4))
    m.connect(uint(m, scope, "dscp_ecn", 1), obj.field("dscp_ecn"))
    m.connect(uint(m, scope, "total_len", 2), obj.field("total_len"))
    m.connect(uint(m, scope, "ident", 2), obj.field("ident"))
    ff = serial.fixed_range("flags_frag", 2).msb_first()
    m.connect(bits_u8(m, scope, "flags", ff.sub(0, 3)), obj.field("flags"))
    frag = scope.int("frag_offset", BIG, False)
    m.connect(ff.sub(0, 13), frag.input())
    m.connect(frag.output(), obj.field("frag_offset"))
    m.connect(uint(m, scope, "ttl", 1), obj.field("ttl"))
    m.connect(uint(m, scope, "protocol", 1), obj.field("protocol"))
    m.connect(uint(m, scope, "checksum", 2), obj.field("checksum"))
    m.connect(serial.fixed_range("src", 4).port(), obj.field("src"))
    m.connect(serial.fixed_range("dst", 4).port(), obj.field("dst"))
    opts_len = scope.custom("opts_len", "u8", "tcp_opts_len_read", "tcp_opts_len_write")
    m.connect(ihl, opts_len.input("ihl"))
    options, options_scope = serial.sized("options")
    m.connect(opts_len.output(), options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("options_bytes").output())
    m.connect(options.output(), obj.field("options"))
    m.connect(serial.remaining_bytes("payload").output(), obj.field("payload"))


PNG_SIG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])


def _png_body(m, data_scope, kind):
    """A chunk's body: IHDR parsed, any other chunk kept raw with its kind."""
    body = data_scope.serial().enum_("body", "ChunkBody")
    m.connect(kind, body.tag())
    data_scope.rust_root(body.output())
    ihdr = body.variant("var_ihdr", "Ihdr", b"IHDR")
    o = ihdr.object("ihdr_obj", "Ihdr")
    ihdr.rust_root(o.output())
    m.connect(uint(m, ihdr, "width", 4), o.field("width"))
    m.connect(uint(m, ihdr, "height", 4), o.field("height"))
    for name in ["bit_depth", "color_type", "compression", "filter", "interlace"]:
        m.connect(uint(m, ihdr, name, 1), o.field(name))
    other, tag = body.default("var_other", "Other")
    o = other.object("other_obj", "OtherChunk")
    other.rust_root(o.output())
    m.connect(tag.output(), o.field("kind"))
    m.connect(other.serial().remaining_bytes("other_data").output(), o.field("data"))


def png(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Png")
    scope.rust_root(obj.output())
    scope.const_("sig", serial.fixed_range("sig_bytes", 8).port(), PNG_SIG)
    chunks, chunk = serial.remaining_array("chunks")
    cs = chunk.serial()
    chunk_obj = chunk.object("chunk_obj", "Chunk")
    chunk.rust_root(chunk_obj.output())
    ln = uint(m, chunk, "chunk_len", 4)
    kind = cs.fixed_range("kind_bytes", 4).port()
    data, data_scope = cs.sized("data")
    m.connect(ln, data.len())
    _png_body(m, data_scope, kind)
    m.connect(data.output(), chunk_obj.field("body"))
    m.connect(uint(m, chunk, "crc", 4), chunk_obj.field("crc"))
    m.connect(chunks.output(), obj.field("chunks"))


def dns(m):
    name_proc = m.procedure("dns_name")
    ns = name_proc.serial()
    label_len = uint(m, name_proc, "label_len", 1)
    label = ns.enum_("label", "Name")
    m.connect(label_len, label.tag())
    # set before the recursive call so the call's output is typed
    name_proc.rust_root(label.output())
    label.variant_unit("End", 0)
    part, tag = label.default("var_part", "Part")
    po = part.object("part_obj", "Label")
    part.rust_root(po.output())
    text_bytes = part.serial().dynamic_bytes("text_bytes")
    m.connect(tag.output(), text_bytes.len())
    m.connect(part.string_utf8("text", text_bytes.output()).output(), po.field("text"))
    nxt = part.serial().call("next", name_proc)
    m.connect(nxt.output(), po.field("next"))

    scope = m.scope("root")
    serial = scope.serial()
    msg = scope.object("msg", "DnsMessage")
    scope.rust_root(msg.output())
    m.connect(uint(m, scope, "id", 2), msg.field("id"))
    fl = serial.fixed_range("flags", 2).msb_first()
    m.connect(flag(m, scope, "qr", fl.sub(0, 1)), msg.field("qr"))
    m.connect(bits_u8(m, scope, "opcode", fl.sub(0, 4)), msg.field("opcode"))
    for name in ["aa", "tc", "rd", "ra"]:
        m.connect(flag(m, scope, name, fl.sub(0, 1)), msg.field(name))
    m.connect(bits_u8(m, scope, "z", fl.sub(0, 3)), msg.field("z"))
    m.connect(bits_u8(m, scope, "rcode", fl.sub(0, 4)), msg.field("rcode"))
    qdcount = uint(m, scope, "qdcount", 2)
    for name in ["ancount", "nscount", "arcount"]:
        m.connect(uint(m, scope, name, 2), msg.field(name))
    questions, q = serial.dynamic_array("questions")
    m.connect(qdcount, questions.len())
    qo = q.object("q_obj", "Question")
    q.rust_root(qo.output())
    m.connect(q.serial().call("name", name_proc).output(), qo.field("name"))
    m.connect(uint(m, q, "qtype", 2), qo.field("qtype"))
    m.connect(uint(m, q, "qclass", 2), qo.field("qclass"))
    m.connect(questions.output(), msg.field("questions"))
    m.connect(serial.remaining_bytes("rest").output(), msg.field("rest"))

    # Not in the crate's schema: its dns_name_standalone test calls the procedure's generated functions directly;
    # here a procedure is reached only through a top-level scope, so one (prefix `name`) is just the call.
    standalone = m.scope("name_root", prefix="name")
    standalone.rust_root(standalone.serial().call("name", name_proc).output())


def websocket(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Frame")
    scope.rust_root(obj.output())
    b0 = serial.fixed_range("b0", 1).msb_first()
    m.connect(flag(m, scope, "fin", b0.sub(0, 1)), obj.field("fin"))
    m.connect(bits_u8(m, scope, "rsv", b0.sub(0, 3)), obj.field("rsv"))
    m.connect(bits_u8(m, scope, "opcode", b0.sub(0, 4)), obj.field("opcode"))
    b1 = serial.fixed_range("b1", 1).msb_first()
    masked = flag(m, scope, "masked", b1.sub(0, 1))
    len7 = bits_u8(m, scope, "len7", b1.sub(0, 7))
    ext = serial.enum_("ext_len", "ExtLen")
    m.connect(len7, ext.tag())
    # each variant produces the payload length (a single outer value with three producers, one per path)
    len_sources = []
    v = ext.variant("var_u16", "U16", 126)
    o = v.object("u16_obj", "ExtU16")
    v.rust_root(o.output())
    widen = v.custom("u16_widen", "u64", "ws_u16_widen_read", "ws_u16_widen_write")
    m.connect(uint(m, v, "len16", 2), widen.input("narrow"))
    len_sources.append(widen.output())
    v = ext.variant("var_u64", "U64", 127)
    o = v.object("u64_obj", "ExtU64")
    v.rust_root(o.output())
    len_sources.append(uint(m, v, "len64", 8))
    v, tag = ext.default("var_small", "Small")
    o = v.object("small_obj", "ExtSmall")
    v.rust_root(o.output())
    widen = v.custom("small_widen", "u64", "ws_small_widen_read", "ws_small_widen_write")
    m.connect(tag.output(), widen.input("narrow"))
    len_sources.append(widen.output())
    m.connect(ext.output(), obj.field("ext"))
    mask, mask_scope = serial.option("mask")
    m.connect(masked, mask.present())
    mask_scope.rust_root(mask_scope.serial().fixed_range("key", 4).port())
    m.connect(mask.output(), obj.field("mask"))
    payload = serial.dynamic_bytes("payload")
    for src in len_sources:
        m.connect(src, payload.len())
    m.connect(payload.output(), obj.field("payload"))


def png_crc(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Png")
    scope.rust_root(obj.output())
    scope.const_("sig", serial.fixed_range("sig_bytes", 8).port(), PNG_SIG)
    chunks, chunk = serial.remaining_array("chunks")
    cs = chunk.serial()
    ln = uint(m, chunk, "chunk_len", 4)
    body_cap, body_scope = cs.captured("body_cap")
    bs = body_scope.serial()
    kind = bs.fixed_range("kind_bytes", 4).port()
    data, data_scope = bs.sized("data")
    m.connect(ln, data.len())
    _png_body(m, data_scope, kind)
    body_scope.rust_root(data.output())
    # the chunk's value is just the body; the CRC is checked and derived
    chunk.rust_root(body_cap.output())
    crc = uint(m, chunk, "crc", 4)
    crc_check = chunk.computed("crc_check", "png_crc_check", "png_crc_compute")
    m.connect(body_cap.bytes(), crc_check.context("bytes"))
    m.connect(crc, crc_check.input("crc"))
    m.connect(chunks.output(), obj.field("chunks"))


def labels(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Name")
    scope.rust_root(obj.output())
    labels_, label = serial.array_until("labels")
    ln = uint(m, label, "label_len", 1)
    en = label.serial().enum_("label", "Label")
    m.connect(ln, en.tag())
    label.rust_root(en.output())
    en.variant_unit("End", 0)
    part, tag = en.default("var_part", "Part")
    b = part.serial().dynamic_bytes("text_bytes")
    m.connect(tag.output(), b.len())
    part.rust_root(part.string_utf8("text", b.output()).output())
    is_end = label.derive("is_end", "bool", "labels_is_end")
    m.connect(en.output(), is_end.input("label"))
    m.connect(is_end.output(), labels_.stop())
    m.connect(labels_.output(), obj.field("labels"))


def table(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Table")
    scope.rust_root(obj.output())
    count = uint(m, scope, "count", 1)
    entries, entry = serial.dynamic_array("entries")
    m.connect(count, entries.len())
    eo = entry.object("entry_obj", "Entry")
    entry.rust_root(eo.output())
    offset = uint(m, entry, "offset", 4)
    m.connect(offset, eo.field("offset"))
    data, data_scope = entry.serial().at("data")
    m.connect(offset, data.pos())
    data_scope.rust_root(len16_string(m, data_scope, "text"))
    m.connect(data.output(), eo.field("text"))
    m.connect(entries.output(), obj.field("entries"))
    # everything after the table that isn't reached through an offset
    m.connect(serial.remaining_bytes("rest").output(), obj.field("rest"))


def trailer(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Trailer")
    scope.rust_root(obj.output())
    footer, footer_scope = serial.at_end("footer")
    m.connect(scope.derive("footer_dist", "u64", "trailer_footer_dist").output(), footer.pos())
    footer_scope.const_("footer_magic", footer_scope.serial().fixed_range("footer_magic_bytes", 2).port(), b"FT")
    body_len = uint(m, footer_scope, "body_len", 2)
    footer_scope.rust_root(uint(m, footer_scope, "version", 1))
    m.connect(footer.output(), obj.field("version"))
    body = serial.dynamic_bytes("body")
    m.connect(body_len, body.len())
    m.connect(body.output(), obj.field("body"))
    section_len = uint(m, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    m.connect(section_len, section.len())
    so = section_scope.object("section_obj", "Section")
    section_scope.rust_root(so.output())
    tr, trailer_scope = section_scope.serial().at_end("section_trailer")
    m.connect(section_scope.derive("section_trailer_dist", "u64", "trailer_section_dist").output(), tr.pos())
    data_len = uint(m, trailer_scope, "data_len", 1)
    trailer_scope.rust_root(uint(m, trailer_scope, "check", 2))
    m.connect(tr.output(), so.field("check"))
    data = section_scope.serial().dynamic_bytes("data")
    m.connect(data_len, data.len())
    m.connect(data.output(), so.field("data"))
    m.connect(section.output(), obj.field("section"))


def sized_at(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "SizedAt")
    scope.rust_root(obj.output())
    m.connect(uint(m, scope, "pad", 1), obj.field("pad"))
    section_len = uint(m, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    m.connect(section_len, section.len())
    so = section_scope.object("section_obj", "Section")
    section_scope.rust_root(so.output())
    first, first_scope = section_scope.serial().at("first")
    m.connect(section_scope.derive("first_pos", "u64", "sized_at_first_pos").output(), first.pos())
    first_scope.rust_root(uint(m, first_scope, "first_value", 1))
    m.connect(first.output(), so.field("first"))
    m.connect(section_scope.serial().remaining_bytes("rest").output(), so.field("rest"))
    m.connect(section.output(), obj.field("section"))


def sized_scan(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "SizedScan")
    scope.rust_root(obj.output())
    section_len = uint(m, scope, "section_len", 1)
    section, section_scope = serial.sized("section")
    m.connect(section_len, section.len())
    so = section_scope.object("section_obj", "Section")
    section_scope.rust_root(so.output())
    m.connect(uint(m, section_scope, "lead", 1), so.field("lead"))
    found, found_scope = section_scope.serial().scan_back("found", b"END", 10)
    found_scope.rust_root(uint(m, found_scope, "value", 1))
    m.connect(found.output(), so.field("value"))
    m.connect(section.output(), obj.field("section"))
    m.connect(uint(m, scope, "after", 1), obj.field("after"))


def uint_le(m, scope, id_, nbytes):
    """Little endian unsigned int from the next `nbytes` bytes."""
    i = scope.int(id_, LITTLE, False)
    m.connect(scope.serial().fixed_range(f"{id_}_bytes", nbytes).port(), i.input())
    return i.output()


def zip_bytes(m, scope, id_, ln):
    """Bytes whose length is a field read earlier."""
    b = scope.serial().dynamic_bytes(id_)
    m.connect(ln, b.len())
    return b.output()


def zip_(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Zip")
    scope.rust_root(obj.output())

    # end of central directory
    eocd, eocd_scope = serial.scan_back("eocd", b"PK\x05\x06", 22 + 65535)
    eo = eocd_scope.object("eocd_obj", "Eocd")
    eocd_scope.rust_root(eo.output())
    m.connect(uint_le(m, eocd_scope, "disk", 2), eo.field("disk"))
    m.connect(uint_le(m, eocd_scope, "cd_disk", 2), eo.field("cd_disk"))
    m.connect(uint_le(m, eocd_scope, "disk_entries", 2), eo.field("disk_entries"))
    entry_count = uint_le(m, eocd_scope, "entry_count", 2)
    cd_size = uint_le(m, eocd_scope, "cd_size", 4)
    cd_offset = uint_le(m, eocd_scope, "cd_offset", 4)
    comment_len = uint_le(m, eocd_scope, "comment_len", 2)
    m.connect(zip_bytes(m, eocd_scope, "comment", comment_len), eo.field("comment"))
    m.connect(eocd.output(), obj.field("eocd"))
    m.connect(cd_offset, obj.field("cd_offset"))
    m.connect(cd_size, obj.field("cd_size"))

    # central directory
    cd, cd_scope = serial.at("cd")
    m.connect(cd_offset, cd.pos())
    entries, entry = cd_scope.serial().dynamic_array("entries")
    m.connect(entry_count, entries.len())
    eo = entry.object("entry_obj", "Entry")
    entry.rust_root(eo.output())
    entry.const_("cd_sig", entry.serial().fixed_range("cd_sig_bytes", 4).port(), b"PK\x01\x02")
    m.connect(entry.serial().fixed_range("versions", 4).port(), eo.field("versions"))
    m.connect(uint_le(m, entry, "flags", 2), eo.field("flags"))
    m.connect(uint_le(m, entry, "method", 2), eo.field("method"))
    m.connect(entry.serial().fixed_range("modified", 4).port(), eo.field("modified"))
    m.connect(uint_le(m, entry, "crc", 4), eo.field("crc"))
    compressed_size = uint_le(m, entry, "compressed_size", 4)
    m.connect(uint_le(m, entry, "size", 4), eo.field("size"))
    name_len = uint_le(m, entry, "name_len", 2)
    extra_len = uint_le(m, entry, "extra_len", 2)
    comment_len = uint_le(m, entry, "comment_len", 2)
    m.connect(entry.serial().fixed_range("attrs", 8).port(), eo.field("attrs"))
    local_offset = uint_le(m, entry, "local_offset", 4)
    m.connect(local_offset, eo.field("local_offset"))
    m.connect(zip_bytes(m, entry, "name", name_len), eo.field("name"))
    m.connect(zip_bytes(m, entry, "extra", extra_len), eo.field("extra"))
    m.connect(zip_bytes(m, entry, "comment", comment_len), eo.field("comment"))

    # local header and data
    local, local_scope = entry.serial().at("local")
    m.connect(local_offset, local.pos())
    lo = local_scope.object("local_obj", "Local")
    local_scope.rust_root(lo.output())
    local_scope.const_("local_sig", local_scope.serial().fixed_range("local_sig_bytes", 4).port(), b"PK\x03\x04")
    # version, flags, method, time, date, crc, sizes: duplicated from the central directory (or zero, with a data
    # descriptor)
    m.connect(local_scope.serial().fixed_range("header", 22).port(), lo.field("header"))
    name_len = uint_le(m, local_scope, "local_name_len", 2)
    extra_len = uint_le(m, local_scope, "local_extra_len", 2)
    m.connect(zip_bytes(m, local_scope, "local_name", name_len), lo.field("name"))
    m.connect(zip_bytes(m, local_scope, "local_extra", extra_len), lo.field("extra"))
    # the size comes from the central directory, which is authoritative
    m.connect(zip_bytes(m, local_scope, "data", compressed_size), lo.field("data"))
    m.connect(local.output(), eo.field("local"))
    cd_scope.rust_root(entries.output())
    m.connect(cd.output(), obj.field("entries"))


def bench_msg(m):
    """The crate's shared/bench_msg.rs schema."""
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "Msg")
    scope.rust_root(obj.output())
    magic = scope.int("magic", LITTLE, False)
    m.connect(serial.fixed_range("magic_bytes", 4).port(), magic.input())
    scope.const_("magic_check", magic.output(), 0x4D53474E)
    version = scope.int("version", LITTLE, False)
    m.connect(serial.fixed_range("version_bytes", 2).port(), version.input())
    m.connect(version.output(), obj.field("version"))
    fl = serial.fixed_range("flags", 1)
    for name, bits in [("compressed", 1), ("priority", 3), ("kind", 4)]:
        i = scope.int(name, LITTLE, False)
        m.connect(fl.sub(0, bits), i.input())
        m.connect(i.output(), obj.field(name))
    body_len = scope.int("body_len", LITTLE, False)
    m.connect(serial.fixed_range("body_len_bytes", 4).port(), body_len.input())
    body = serial.dynamic_bytes("body")
    m.connect(body_len.output(), body.len())
    m.connect(body.output(), obj.field("body"))
    count = scope.int("count", LITTLE, False)
    m.connect(serial.fixed_range("count_bytes", 2).port(), count.input())
    records, rec = serial.dynamic_array("records")
    m.connect(count.output(), records.len())
    rs = rec.serial()
    ro = rec.object("rec_obj", "Record")
    rec.rust_root(ro.output())
    id_ = rec.int("id", LITTLE, False)
    m.connect(rs.fixed_range("id_bytes", 4).port(), id_.input())
    m.connect(id_.output(), ro.field("id"))
    tag = rec.int("tag", LITTLE, False)
    m.connect(rs.fixed_range("tag_bytes", 1).port(), tag.input())
    en = rs.enum_("payload", "Payload")
    m.connect(tag.output(), en.tag())
    v = en.variant("var_point", "Point", 0)
    o = v.object("point_obj", "Point")
    v.rust_root(o.output())
    for name in ["x", "y"]:
        i = v.int(name, LITTLE, True)
        m.connect(v.serial().fixed_range(f"{name}_bytes", 4).port(), i.input())
        m.connect(i.output(), o.field(name))
    v = en.variant("var_label", "Label", 1)
    o = v.object("label_obj", "Label")
    v.rust_root(o.output())
    ln = v.int("label_len", LITTLE, False)
    m.connect(v.serial().fixed_range("label_len_bytes", 1).port(), ln.input())
    b = v.serial().dynamic_bytes("label_bytes")
    m.connect(ln.output(), b.len())
    m.connect(v.string_utf8("text", b.output()).output(), o.field("text"))
    m.connect(en.output(), ro.field("payload"))
    m.connect(records.output(), obj.field("records"))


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
    "bench_msg": bench_msg,
}
