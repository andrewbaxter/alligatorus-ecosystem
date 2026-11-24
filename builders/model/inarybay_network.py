"""The inarybay crate's network protocol schemas (crate_tests_build/src/network.rs), over the mirror API
(inarybay_mirror.py) and the helpers of inarybay_formats.py; custom code is the test module's target functions, named as
the schema refers to them (see inarybay_network_test.py: a name starting with the schema's name is a function over
that schema's model types). The crate's `boxed` (a Rust `Box` for recursive types) has no counterpart: the inner
port is connected directly (a model's named refs are already indirect)."""

from .inarybay_formats import BIG, bits_u8, flag, length16_string, length_string, unsigned_integer


def signed_int(mirror, scope, id_, byte_count):
    """Big endian signed int from the next `byte_count` bytes."""
    int_node = scope.int(id_, BIG, True)
    mirror.connect(scope.serial().fixed_range(f"{id_}_bytes", byte_count).port(), int_node.input())
    return int_node.output()


def length8_bytes(mirror, scope, id_):
    """A u8 length prefix and raw bytes."""
    length = unsigned_integer(mirror, scope, f"{id_}_len", 1)
    bytes_node = scope.serial().dynamic_bytes(id_)
    mirror.connect(length, bytes_node.len())
    return bytes_node.output()


def length16_bytes(mirror, scope, id_):
    """A u16 big endian length prefix and raw bytes."""
    length = unsigned_integer(mirror, scope, f"{id_}_len", 2)
    bytes_node = scope.serial().dynamic_bytes(id_)
    mirror.connect(length, bytes_node.len())
    return bytes_node.output()


def other_variant(mirror, enum_node, id_, variant, type_name, tag_field):
    """The default variant keeping the tag and the remaining bytes."""
    variant_scope, tag = enum_node.default(id_, variant)
    object_node = variant_scope.object(f"{id_}_obj", type_name)
    variant_scope.rust_root(object_node.output())
    mirror.connect(tag.output(), object_node.field(tag_field))
    mirror.connect(variant_scope.serial().remaining_bytes(f"{id_}_data").output(), object_node.field("data"))


def struct_variant(enum_node, id_, variant, tag):
    """A variant whose payload is an object named as the variant."""
    variant_scope = enum_node.variant(id_, variant, tag)
    object_node = variant_scope.object(f"{id_}_obj", variant)
    variant_scope.rust_root(object_node.output())
    return variant_scope, object_node


def u16_list(mirror, scope, id_):
    """Big endian u16s filling the rest of the (sized) scope."""
    array, element = scope.serial().remaining_array(id_)
    element.rust_root(unsigned_integer(mirror, element, f"{id_}_v", 2))
    return array.output()


def minus8(mirror, scope, id_, total):
    """A u16 length field minus the 8 byte header (the UDP length)."""
    custom_node = scope.custom(id_, "u16", "minus8_read", "minus8_write")
    mirror.connect(total, custom_node.input("total"))
    return custom_node.output()


def header_words_to_options(mirror, scope, id_, words):
    """A header length in 32-bit words (IPv4 IHL, TCP data offset) to the length of the options after the 20 byte
    fixed header, and back."""
    custom_node = scope.custom(id_, "u8", "words_read", "words_write")
    mirror.connect(words, custom_node.input("words"))
    return custom_node.output()


def _payload(mirror, scope, object_node, id_):
    """The rest of the scope as the layer's payload: raw bytes for the next layer's parser."""
    mirror.connect(scope.serial().remaining_bytes(id_).output(), object_node.field("payload"))


def _sized_payload(mirror, scope, object_node, id_, length):
    """The next `length` bytes as the layer's payload: raw bytes for the next layer's parser."""
    data, data_scope = scope.serial().sized(id_)
    mirror.connect(length, data.len())
    data_scope.rust_root(data_scope.serial().remaining_bytes(f"{id_}_bytes").output())
    mirror.connect(data.output(), object_node.field("payload"))


def _layer(mirror, prefix, type_name):
    """A layer's own top level scope (its reader and writer named by `prefix`) and its object."""
    scope = mirror.scope(prefix, prefix=prefix)
    object_node = scope.object(f"{prefix}_obj", type_name)
    scope.rust_root(object_node.output())
    return scope, object_node


def _ethernet(mirror):
    """An Ethernet II frame: addresses, the ethertype naming the payload's protocol, the payload."""
    scope, object_node = _layer(mirror, "ethernet", "EthernetFrame")
    mirror.connect(scope.serial().fixed_range("dst", 6).port(), object_node.field("dst"))
    mirror.connect(scope.serial().fixed_range("src", 6).port(), object_node.field("src"))
    mirror.connect(unsigned_integer(mirror, scope, "ethertype", 2), object_node.field("ethertype"))
    _payload(mirror, scope, object_node, "payload")


def _vlan(mirror):
    """An 802.1Q / 802.1ad tag (ethertype 0x8100 / 0x88A8): its control fields, the ethertype of what it carries,
    the payload."""
    scope, object_node = _layer(mirror, "vlan", "VlanTag")
    tci = scope.serial().fixed_range("tci", 2).msb_first()
    mirror.connect(bits_u8(mirror, scope, "pcp", tci.sub(0, 3)), object_node.field("pcp"))
    mirror.connect(flag(mirror, scope, "dei", tci.sub(0, 1)), object_node.field("dei"))
    # 12 bits crossing the byte boundary
    mirror.connect(bits_u8(mirror, scope, "vid", tci.sub(1, 4)), object_node.field("vid"))
    mirror.connect(unsigned_integer(mirror, scope, "ethertype", 2), object_node.field("ethertype"))
    _payload(mirror, scope, object_node, "payload")


def _ipv4(mirror):
    """An IPv4 packet: the header (the protocol number naming the payload's protocol), the payload (the total length
    less the header) and any bytes after it (link layer padding)."""
    layer_scope, object_node = _layer(mirror, "ipv4", "Ipv4")
    serial = layer_scope.serial()
    byte_0 = serial.fixed_range("ip4_b0", 1).msb_first()
    layer_scope.const_("ip4_version", bits_u8(mirror, layer_scope, "ip4_version_int", byte_0.sub(0, 4)), 4)
    ihl = bits_u8(mirror, layer_scope, "ip4_ihl", byte_0.sub(0, 4))
    byte_1 = serial.fixed_range("ip4_b1", 1).msb_first()
    mirror.connect(bits_u8(mirror, layer_scope, "ip4_dscp", byte_1.sub(0, 6)), object_node.field("dscp"))
    mirror.connect(bits_u8(mirror, layer_scope, "ip4_ecn", byte_1.sub(0, 2)), object_node.field("ecn"))
    total_length = unsigned_integer(mirror, layer_scope, "ip4_total_len", 2)
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip4_ident", 2), object_node.field("ident"))
    flags_fragment = serial.fixed_range("ip4_ff", 2).msb_first()
    mirror.connect(flag(mirror, layer_scope, "ip4_evil", flags_fragment.sub(0, 1)), object_node.field("reserved_flag"))
    mirror.connect(flag(mirror, layer_scope, "ip4_df", flags_fragment.sub(0, 1)), object_node.field("dont_fragment"))
    mirror.connect(flag(mirror, layer_scope, "ip4_mf", flags_fragment.sub(0, 1)), object_node.field("more_fragments"))
    mirror.connect(
        bits_u8(mirror, layer_scope, "ip4_frag", flags_fragment.sub(1, 5)), object_node.field("fragment_offset")
    )
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip4_ttl", 1), object_node.field("ttl"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip4_protocol", 1), object_node.field("protocol"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip4_checksum", 2), object_node.field("checksum"))
    mirror.connect(serial.fixed_range("ip4_src", 4).port(), object_node.field("src"))
    mirror.connect(serial.fixed_range("ip4_dst", 4).port(), object_node.field("dst"))
    options_length = header_words_to_options(mirror, layer_scope, "ip4_opts_len", ihl)
    options, options_scope = serial.sized("ip4_options")
    mirror.connect(options_length, options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("ip4_options_bytes").output())
    mirror.connect(options.output(), object_node.field("options"))
    # payload length = total length - header length
    payload_length = layer_scope.custom("ip4_payload_len", "u16", "ip4_payload_length_read", "ip4_payload_length_write")
    mirror.connect(total_length, payload_length.input("total_len"))
    mirror.connect(ihl, payload_length.context("ihl"))
    _sized_payload(mirror, layer_scope, object_node, "ip4_payload", payload_length.output())
    mirror.connect(serial.remaining_bytes("ip4_trailer").output(), object_node.field("trailer"))


def _ipv6(mirror):
    """An IPv6 packet: the fixed header (the next header number naming the payload's protocol), the payload and any
    bytes after it."""
    layer_scope, object_node = _layer(mirror, "ipv6", "Ipv6")
    serial = layer_scope.serial()
    bytes_node = serial.fixed_range("ip6_b", 4).msb_first()
    layer_scope.const_("ip6_version", bits_u8(mirror, layer_scope, "ip6_version_int", bytes_node.sub(0, 4)), 6)
    # 8 and 20 bit fields that don't start on byte boundaries
    mirror.connect(bits_u8(mirror, layer_scope, "ip6_tc", bytes_node.sub(1, 0)), object_node.field("traffic_class"))
    mirror.connect(bits_u8(mirror, layer_scope, "ip6_flow", bytes_node.sub(2, 4)), object_node.field("flow_label"))
    payload_length = unsigned_integer(mirror, layer_scope, "ip6_payload_len", 2)
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip6_next_header", 1), object_node.field("next_header"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "ip6_hop_limit", 1), object_node.field("hop_limit"))
    mirror.connect(serial.fixed_range("ip6_src", 16).port(), object_node.field("src"))
    mirror.connect(serial.fixed_range("ip6_dst", 16).port(), object_node.field("dst"))
    _sized_payload(mirror, layer_scope, object_node, "ip6_payload", payload_length)
    mirror.connect(serial.remaining_bytes("ip6_trailer").output(), object_node.field("trailer"))


def _arp(mirror):
    """An ARP message (ethertype 0x0806) and any bytes after it."""
    layer_scope, object_node = _layer(mirror, "arp", "Arp")
    serial = layer_scope.serial()
    mirror.connect(unsigned_integer(mirror, layer_scope, "arp_htype", 2), object_node.field("htype"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "arp_ptype", 2), object_node.field("ptype"))
    hardware_length = unsigned_integer(mirror, layer_scope, "arp_hlen", 1)
    protocol_length = unsigned_integer(mirror, layer_scope, "arp_plen", 1)
    mirror.connect(unsigned_integer(mirror, layer_scope, "arp_oper", 2), object_node.field("oper"))
    # each length drives two address fields; when writing, the two must agree
    for id_, length in [
        ("sender_hw", hardware_length),
        ("sender_proto", protocol_length),
        ("target_hw", hardware_length),
        ("target_proto", protocol_length),
    ]:
        bytes_node = serial.dynamic_bytes(f"arp_{id_}")
        mirror.connect(length, bytes_node.len())
        mirror.connect(bytes_node.output(), object_node.field(id_))
    mirror.connect(serial.remaining_bytes("arp_trailer").output(), object_node.field("trailer"))


def _udp(mirror):
    """A UDP datagram (IP protocol 17): ports, checksum, the payload (the length less the 8 byte header)."""
    layer_scope, object_node = _layer(mirror, "udp", "Udp")
    mirror.connect(unsigned_integer(mirror, layer_scope, "udp_src", 2), object_node.field("src_port"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "udp_dst", 2), object_node.field("dst_port"))
    length = unsigned_integer(mirror, layer_scope, "udp_len", 2)
    mirror.connect(unsigned_integer(mirror, layer_scope, "udp_checksum", 2), object_node.field("checksum"))
    _sized_payload(mirror, layer_scope, object_node, "udp_data", minus8(mirror, layer_scope, "udp_data_len", length))


def _tcp(mirror):
    """A TCP segment (IP protocol 6): the header, its options (sized by the data offset), the payload."""
    layer_scope, object_node = _layer(mirror, "tcp", "Tcp")
    serial = layer_scope.serial()
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_src", 2), object_node.field("src_port"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_dst", 2), object_node.field("dst_port"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_seq", 4), object_node.field("seq"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_ack", 4), object_node.field("ack"))
    byte_12 = serial.fixed_range("tcp_b12", 1).msb_first()
    data_offset = bits_u8(mirror, layer_scope, "tcp_data_offset", byte_12.sub(0, 4))
    mirror.connect(bits_u8(mirror, layer_scope, "tcp_reserved", byte_12.sub(0, 4)), object_node.field("reserved"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_flags", 1), object_node.field("flags"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_window", 2), object_node.field("window"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_checksum", 2), object_node.field("checksum"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "tcp_urgent", 2), object_node.field("urgent"))
    options_length = header_words_to_options(mirror, layer_scope, "tcp_opts_len", data_offset)
    options, options_scope = serial.sized("tcp_options")
    mirror.connect(options_length, options.len())
    options_scope.rust_root(options_scope.serial().remaining_bytes("tcp_options_bytes").output())
    mirror.connect(options.output(), object_node.field("options"))
    _payload(mirror, layer_scope, object_node, "tcp_payload")


def _icmp(mirror):
    """An ICMP message (IP protocol 1)."""
    layer_scope, object_node = _layer(mirror, "icmp", "Icmp")
    mirror.connect(unsigned_integer(mirror, layer_scope, "icmp_type", 1), object_node.field("icmp_type"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "icmp_code", 1), object_node.field("code"))
    mirror.connect(unsigned_integer(mirror, layer_scope, "icmp_checksum", 2), object_node.field("checksum"))
    mirror.connect(layer_scope.serial().fixed_range("icmp_rest", 4).port(), object_node.field("rest_of_header"))
    mirror.connect(layer_scope.serial().remaining_bytes("icmp_data").output(), object_node.field("data"))


def ethernet(mirror):
    """The link, network and transport layers, each its own top level scope (reader and writer named by its
    prefix: ethernet, vlan, ipv4, ipv6, arp, udp, tcp, icmp). A layer parses its own header and keeps its payload as
    raw bytes, with the number naming the payload's protocol (ethertype, protocol, next header) as a field: the
    caller picks the next layer's parser. (The crate's test schema nests them all into one graph, the transport
    layer duplicated under IPv4 and IPv6 and VLAN tags a recursive procedure.)"""
    for layer in [_ethernet, _vlan, _ipv4, _ipv6, _arp, _udp, _tcp, _icmp]:
        layer(mirror)


def _dns_name_procedure(mirror):
    name = mirror.procedure("dns_name")
    byte_0 = name.serial().fixed_range("b0", 1).msb_first()
    kind = bits_u8(mirror, name, "kind", byte_0.sub(0, 2))
    value = bits_u8(mirror, name, "val", byte_0.sub(0, 6))
    enum_node = name.serial().enum_("name", "Name")
    mirror.connect(kind, enum_node.tag())
    name.rust_root(enum_node.output())
    variant_scope = enum_node.variant("var_labels", "Labels", 0)
    label_enum = variant_scope.serial().enum_("label", "Label")
    mirror.connect(value, label_enum.tag())
    variant_scope.rust_root(label_enum.output())
    label_enum.variant_unit("End", 0)
    part_scope, tag = label_enum.default("var_part", "Part")
    part_object = part_scope.object("part_obj", "Part")
    part_scope.rust_root(part_object.output())
    text_bytes = part_scope.serial().dynamic_bytes("text_bytes")
    mirror.connect(tag.output(), text_bytes.len())
    mirror.connect(part_scope.string_utf8("text", text_bytes.output()).output(), part_object.field("text"))
    next_call = part_scope.serial().call("next", name)
    mirror.connect(next_call.output(), part_object.field("next"))
    variant_scope = enum_node.variant("var_pointer", "Pointer", 3)
    low = unsigned_integer(mirror, variant_scope, "lo", 1)
    offset = variant_scope.custom("offset", "u16", "dns_pointer_read", "dns_pointer_write")
    mirror.connect(value, offset.input("hi"))
    mirror.connect(low, offset.input("lo"))
    variant_scope.rust_root(offset.output())
    return name


def dns_full(mirror):
    """A DNS message with all four sections, compression pointers (kept as offsets, not followed) and typed
    A/AAAA/CNAME/NS/MX/TXT records."""
    name = _dns_name_procedure(mirror)
    record_procedure = mirror.procedure("dns_rr")
    object_node = record_procedure.object("rr_obj", "Record")
    record_procedure.rust_root(object_node.output())
    mirror.connect(record_procedure.serial().call("rr_name", name).output(), object_node.field("name"))
    record_type = unsigned_integer(mirror, record_procedure, "rtype", 2)
    mirror.connect(unsigned_integer(mirror, record_procedure, "rclass", 2), object_node.field("class"))
    mirror.connect(unsigned_integer(mirror, record_procedure, "ttl", 4), object_node.field("ttl"))
    record_data_length = unsigned_integer(mirror, record_procedure, "rdlen", 2)
    record_data, record_data_scope = record_procedure.serial().sized("rdata")
    mirror.connect(record_data_length, record_data.len())
    enum_node = record_data_scope.serial().enum_("rdata_enum", "RData")
    mirror.connect(record_type, enum_node.tag())
    record_data_scope.rust_root(enum_node.output())
    variant_scope = enum_node.variant("var_a", "A", 1)
    variant_scope.rust_root(variant_scope.serial().fixed_range("a_addr", 4).port())
    variant_scope = enum_node.variant("var_aaaa", "Aaaa", 28)
    variant_scope.rust_root(variant_scope.serial().fixed_range("aaaa_addr", 16).port())
    variant_scope = enum_node.variant("var_cname", "Cname", 5)
    variant_scope.rust_root(variant_scope.serial().call("cname_target", name).output())
    variant_scope = enum_node.variant("var_ns", "Ns", 2)
    variant_scope.rust_root(variant_scope.serial().call("ns_target", name).output())
    variant_scope, mx_object = struct_variant(enum_node, "var_mx", "Mx", 15)
    mirror.connect(unsigned_integer(mirror, variant_scope, "mx_pref", 2), mx_object.field("preference"))
    mirror.connect(variant_scope.serial().call("mx_exchange", name).output(), mx_object.field("exchange"))
    variant_scope = enum_node.variant("var_txt", "Txt", 16)
    array, element = variant_scope.serial().remaining_array("txt_strings")
    element.rust_root(length_string(mirror, element, "txt_string", 1))
    variant_scope.rust_root(array.output())
    other_variant(mirror, enum_node, "var_other_rr", "Other", "OtherRData", "rtype")
    mirror.connect(record_data.output(), object_node.field("data"))
    scope = mirror.scope("root")
    serial = scope.serial()
    message = scope.object("msg", "Message")
    scope.rust_root(message.output())
    mirror.connect(unsigned_integer(mirror, scope, "id", 2), message.field("id"))
    flags = serial.fixed_range("flags", 2).msb_first()
    mirror.connect(flag(mirror, scope, "qr", flags.sub(0, 1)), message.field("qr"))
    mirror.connect(bits_u8(mirror, scope, "opcode", flags.sub(0, 4)), message.field("opcode"))
    for flag_name in ["aa", "tc", "rd", "ra"]:
        mirror.connect(flag(mirror, scope, flag_name, flags.sub(0, 1)), message.field(flag_name))
    mirror.connect(bits_u8(mirror, scope, "z", flags.sub(0, 3)), message.field("z"))
    mirror.connect(bits_u8(mirror, scope, "rcode", flags.sub(0, 4)), message.field("rcode"))
    counts = [
        unsigned_integer(mirror, scope, count_name, 2) for count_name in ["qdcount", "ancount", "nscount", "arcount"]
    ]
    questions, question = serial.dynamic_array("questions")
    mirror.connect(counts[0], questions.len())
    question_object = question.object("q_obj", "Question")
    question.rust_root(question_object.output())
    mirror.connect(question.serial().call("qname", name).output(), question_object.field("name"))
    mirror.connect(unsigned_integer(mirror, question, "qtype", 2), question_object.field("qtype"))
    mirror.connect(unsigned_integer(mirror, question, "qclass", 2), question_object.field("qclass"))
    mirror.connect(questions.output(), message.field("questions"))
    for i, section in enumerate(["answers", "authority", "additional"]):
        array, element = serial.dynamic_array(section)
        mirror.connect(counts[i + 1], array.len())
        element.rust_root(element.serial().call(f"{section}_rr", record_procedure).output())
        mirror.connect(array.output(), message.field(section))


def dns_name(mirror):
    """Not a crate schema: dns_full's name procedure read from the start of the input, for following compression
    pointers as the crate's test does with `gen_dns_full::dns_name_read` (its generated procedure reader) over the
    message from the pointer's offset."""
    name = _dns_name_procedure(mirror)
    scope = mirror.scope("root")
    scope.rust_root(scope.serial().call("name", name).output())


def ntp(mirror):
    """An NTPv4 packet (RFC 5905), extension fields and MAC kept raw."""
    scope = mirror.scope("root")
    object_node = scope.object("pkt", "NtpPacket")
    scope.rust_root(object_node.output())
    byte_0 = scope.serial().fixed_range("b0", 1).msb_first()
    mirror.connect(bits_u8(mirror, scope, "li", byte_0.sub(0, 2)), object_node.field("leap"))
    mirror.connect(bits_u8(mirror, scope, "vn", byte_0.sub(0, 3)), object_node.field("version"))
    mirror.connect(bits_u8(mirror, scope, "mode", byte_0.sub(0, 3)), object_node.field("mode"))
    mirror.connect(unsigned_integer(mirror, scope, "stratum", 1), object_node.field("stratum"))
    mirror.connect(signed_int(mirror, scope, "poll", 1), object_node.field("poll"))
    mirror.connect(signed_int(mirror, scope, "precision", 1), object_node.field("precision"))
    mirror.connect(unsigned_integer(mirror, scope, "root_delay", 4), object_node.field("root_delay"))
    mirror.connect(unsigned_integer(mirror, scope, "root_dispersion", 4), object_node.field("root_dispersion"))
    mirror.connect(scope.serial().fixed_range("ref_id", 4).port(), object_node.field("ref_id"))
    for timestamp in ["ref_ts", "orig_ts", "recv_ts", "xmit_ts"]:
        mirror.connect(unsigned_integer(mirror, scope, timestamp, 8), object_node.field(timestamp))
    mirror.connect(scope.serial().remaining_bytes("extensions").output(), object_node.field("extensions"))


def dhcp(mirror):
    """DHCPv4 (RFC 2131): the fixed BOOTP header, the magic cookie and options as a list ended by the End option,
    some typed."""
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("msg", "DhcpMessage")
    scope.rust_root(object_node.output())
    for field_name, byte_count in [("op", 1), ("htype", 1), ("hlen", 1), ("hops", 1), ("xid", 4), ("secs", 2)]:
        mirror.connect(unsigned_integer(mirror, scope, field_name, byte_count), object_node.field(field_name))
    flags = serial.fixed_range("flags", 2).msb_first()
    mirror.connect(flag(mirror, scope, "broadcast", flags.sub(0, 1)), object_node.field("broadcast"))
    # 15 bits crossing the byte boundary
    mirror.connect(bits_u8(mirror, scope, "flags_reserved", flags.sub(1, 7)), object_node.field("flags_reserved"))
    for field_name, byte_count in [
        ("ciaddr", 4),
        ("yiaddr", 4),
        ("siaddr", 4),
        ("giaddr", 4),
        ("chaddr", 16),
        ("sname", 64),
        ("file", 128),
    ]:
        mirror.connect(serial.fixed_range(field_name, byte_count).port(), object_node.field(field_name))
    scope.const_("cookie", serial.fixed_range("cookie_bytes", 4).port(), bytes([0x63, 0x82, 0x53, 0x63]))
    options, element = serial.array_until("options")
    code = unsigned_integer(mirror, element, "code", 1)
    enum_node = element.serial().enum_("opt", "DhcpOption")
    mirror.connect(code, enum_node.tag())
    element.rust_root(enum_node.output())
    enum_node.variant_unit("Pad", 0)
    enum_node.variant_unit("End", 255)

    # options with a typed body: a length, then a body that must fill it
    def sized_variant(id_, name, tag, body_root):
        variant_scope = enum_node.variant(id_, name, tag)
        length = unsigned_integer(mirror, variant_scope, f"{id_}_len", 1)
        body, body_scope = variant_scope.serial().sized(f"{id_}_body")
        mirror.connect(length, body.len())
        body_scope.rust_root(body_root(body_scope))
        variant_scope.rust_root(body.output())

    sized_variant(
        "var_msg_type", "MessageType", 53, lambda body_scope: unsigned_integer(mirror, body_scope, "msg_type", 1)
    )
    sized_variant(
        "var_requested_ip",
        "RequestedIp",
        50,
        lambda body_scope: body_scope.serial().fixed_range("requested_ip", 4).port(),
    )
    sized_variant(
        "var_hostname",
        "Hostname",
        12,
        lambda body_scope: body_scope.string_utf8(
            "hostname", body_scope.serial().remaining_bytes("hostname_bytes").output()
        ).output(),
    )
    sized_variant(
        "var_params",
        "ParameterRequestList",
        55,
        lambda body_scope: body_scope.serial().remaining_bytes("parameters").output(),
    )
    variant_scope, tag = enum_node.default("var_other_opt", "Other")
    other_object = variant_scope.object("other_opt_obj", "OtherOption")
    variant_scope.rust_root(other_object.output())
    mirror.connect(tag.output(), other_object.field("code"))
    mirror.connect(length8_bytes(mirror, variant_scope, "other_opt_data"), other_object.field("data"))
    is_end = element.derive("is_end", "bool", "dhcp_is_end")
    mirror.connect(enum_node.output(), is_end.input("opt"))
    mirror.connect(is_end.output(), options.stop())
    mirror.connect(options.output(), object_node.field("options"))
    mirror.connect(serial.remaining_bytes("padding").output(), object_node.field("padding"))


def _client_hello(mirror, hello_scope, hello_object):
    """The ClientHello body (after the handshake header)."""
    hello_serial = hello_scope.serial()
    mirror.connect(unsigned_integer(mirror, hello_scope, "ch_version", 2), hello_object.field("version"))
    mirror.connect(hello_serial.fixed_range("ch_random", 32).port(), hello_object.field("random"))
    mirror.connect(length8_bytes(mirror, hello_scope, "ch_session_id"), hello_object.field("session_id"))
    ciphers_length = unsigned_integer(mirror, hello_scope, "ch_ciphers_len", 2)
    ciphers, ciphers_scope = hello_serial.sized("ch_ciphers")
    mirror.connect(ciphers_length, ciphers.len())
    ciphers_scope.rust_root(u16_list(mirror, ciphers_scope, "cipher"))
    mirror.connect(ciphers.output(), hello_object.field("cipher_suites"))
    mirror.connect(length8_bytes(mirror, hello_scope, "ch_compression"), hello_object.field("compression_methods"))
    extensions_length = unsigned_integer(mirror, hello_scope, "ch_ext_len", 2)
    extensions, extensions_scope = hello_serial.sized("ch_extensions")
    mirror.connect(extensions_length, extensions.len())
    array, extension = extensions_scope.serial().remaining_array("ext_list")
    extension_type = unsigned_integer(mirror, extension, "ext_type", 2)
    extension_data_length = unsigned_integer(mirror, extension, "ext_len", 2)
    extension_data, extension_data_scope = extension.serial().sized("ext_data")
    mirror.connect(extension_data_length, extension_data.len())
    extension_enum = extension_data_scope.serial().enum_("ext", "Extension")
    mirror.connect(extension_type, extension_enum.tag())
    extension_data_scope.rust_root(extension_enum.output())
    variant_scope = extension_enum.variant("var_sni", "ServerName", 0)
    list_length = unsigned_integer(mirror, variant_scope, "sni_list_len", 2)
    list_node, list_scope = variant_scope.serial().sized("sni_list")
    mirror.connect(list_length, list_node.len())
    names, name_scope = list_scope.serial().remaining_array("sni_names")
    name_object = name_scope.object("sni_obj", "ServerName")
    name_scope.rust_root(name_object.output())
    mirror.connect(unsigned_integer(mirror, name_scope, "sni_type", 1), name_object.field("name_type"))
    mirror.connect(length16_string(mirror, name_scope, "sni_name"), name_object.field("name"))
    list_scope.rust_root(names.output())
    variant_scope.rust_root(list_node.output())
    variant_scope = extension_enum.variant("var_versions", "SupportedVersions", 43)
    versions_length = unsigned_integer(mirror, variant_scope, "versions_len", 1)
    list_node, list_scope = variant_scope.serial().sized("versions")
    mirror.connect(versions_length, list_node.len())
    list_scope.rust_root(u16_list(mirror, list_scope, "version"))
    variant_scope.rust_root(list_node.output())
    variant_scope = extension_enum.variant("var_groups", "SupportedGroups", 10)
    groups_length = unsigned_integer(mirror, variant_scope, "groups_len", 2)
    list_node, list_scope = variant_scope.serial().sized("groups")
    mirror.connect(groups_length, list_node.len())
    list_scope.rust_root(u16_list(mirror, list_scope, "group"))
    variant_scope.rust_root(list_node.output())
    other_variant(mirror, extension_enum, "var_other_ext", "Other", "OtherExtension", "ext_type")
    extension.rust_root(extension_data.output())
    extensions_scope.rust_root(array.output())
    mirror.connect(extensions.output(), hello_object.field("extensions"))


def _server_hello(mirror, hello_scope, hello_object):
    """The ServerHello body (after the handshake header): supported_versions holds one selected version rather than
    a list, key_share one share."""
    hello_serial = hello_scope.serial()
    mirror.connect(unsigned_integer(mirror, hello_scope, "sh_version", 2), hello_object.field("version"))
    mirror.connect(hello_serial.fixed_range("sh_random", 32).port(), hello_object.field("random"))
    mirror.connect(length8_bytes(mirror, hello_scope, "sh_session_id"), hello_object.field("session_id"))
    mirror.connect(unsigned_integer(mirror, hello_scope, "sh_cipher", 2), hello_object.field("cipher_suite"))
    mirror.connect(unsigned_integer(mirror, hello_scope, "sh_compression", 1), hello_object.field("compression_method"))
    extensions_length = unsigned_integer(mirror, hello_scope, "sh_ext_len", 2)
    extensions, extensions_scope = hello_serial.sized("sh_extensions")
    mirror.connect(extensions_length, extensions.len())
    array, extension = extensions_scope.serial().remaining_array("sh_ext_list")
    extension_type = unsigned_integer(mirror, extension, "sh_ext_type", 2)
    extension_data_length = unsigned_integer(mirror, extension, "sh_ext_len", 2)
    extension_data, extension_data_scope = extension.serial().sized("sh_ext_data")
    mirror.connect(extension_data_length, extension_data.len())
    extension_enum = extension_data_scope.serial().enum_("sh_ext", "ServerExtension")
    mirror.connect(extension_type, extension_enum.tag())
    extension_data_scope.rust_root(extension_enum.output())
    variant_scope = extension_enum.variant("var_selected_version", "SelectedVersion", 43)
    variant_scope.rust_root(unsigned_integer(mirror, variant_scope, "selected_version", 2))
    variant_scope, key_share_object = struct_variant(extension_enum, "var_key_share", "KeyShare", 51)
    mirror.connect(unsigned_integer(mirror, variant_scope, "ks_group", 2), key_share_object.field("group"))
    mirror.connect(length16_bytes(mirror, variant_scope, "ks_key"), key_share_object.field("key_exchange"))
    other_variant(mirror, extension_enum, "var_other_sh_ext", "Other", "OtherExtension", "ext_type")
    extension.rust_root(extension_data.output())
    extensions_scope.rust_root(array.output())
    mirror.connect(extensions.output(), hello_object.field("extensions"))


def tls(mirror):
    """A TLS record carrying a handshake message, ClientHello and its common extensions typed."""
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("record", "TlsRecord")
    scope.rust_root(object_node.output())
    content_type = unsigned_integer(mirror, scope, "content_type", 1)
    mirror.connect(unsigned_integer(mirror, scope, "record_version", 2), object_node.field("version"))
    length = unsigned_integer(mirror, scope, "record_len", 2)
    fragment, fragment_scope = serial.sized("fragment")
    mirror.connect(length, fragment.len())
    enum_node = fragment_scope.serial().enum_("content", "Content")
    mirror.connect(content_type, enum_node.tag())
    fragment_scope.rust_root(enum_node.output())
    variant_scope = enum_node.variant("var_handshake", "Handshake", 22)
    handshake_type = unsigned_integer(mirror, variant_scope, "hs_type", 1)
    handshake_length = unsigned_integer(mirror, variant_scope, "hs_len", 3)
    body, body_scope = variant_scope.serial().sized("hs_body")
    mirror.connect(handshake_length, body.len())
    handshake_enum = body_scope.serial().enum_("hs", "Handshake")
    mirror.connect(handshake_type, handshake_enum.tag())
    body_scope.rust_root(handshake_enum.output())
    hello_scope, hello_object = struct_variant(handshake_enum, "var_client_hello", "ClientHello", 1)
    _client_hello(mirror, hello_scope, hello_object)
    other_variant(mirror, handshake_enum, "var_other_hs", "Other", "OtherHandshake", "hs_type")
    variant_scope.rust_root(body.output())
    other_variant(mirror, enum_node, "var_other_content", "Other", "OtherContent", "content_type")
    mirror.connect(fragment.output(), object_node.field("content"))


def http2(mirror):
    """The start of an HTTP/2 connection: the client preface, then frames to the end."""
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("conn", "H2Stream")
    scope.rust_root(object_node.output())
    preface = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
    scope.const_("preface", serial.fixed_range("preface_bytes", len(preface)).port(), preface)
    frames, frame = serial.remaining_array("frames")
    frame_object = frame.object("frame_obj", "Frame")
    frame.rust_root(frame_object.output())
    length = unsigned_integer(mirror, frame, "len", 3)
    frame_type = unsigned_integer(mirror, frame, "ftype", 1)
    mirror.connect(unsigned_integer(mirror, frame, "flags", 1), frame_object.field("flags"))
    stream_range = frame.serial().fixed_range("stream", 4).msb_first()
    mirror.connect(flag(mirror, frame, "reserved", stream_range.sub(0, 1)), frame_object.field("reserved"))
    # 31 bits
    mirror.connect(bits_u8(mirror, frame, "stream_id", stream_range.sub(3, 7)), frame_object.field("stream_id"))
    payload, payload_scope = frame.serial().sized("payload")
    mirror.connect(length, payload.len())
    enum_node = payload_scope.serial().enum_("body", "FrameBody")
    mirror.connect(frame_type, enum_node.tag())
    payload_scope.rust_root(enum_node.output())
    variant_scope = enum_node.variant("var_data", "Data", 0)
    variant_scope.rust_root(variant_scope.serial().remaining_bytes("data").output())
    variant_scope = enum_node.variant("var_settings", "Settings", 4)
    array, setting = variant_scope.serial().remaining_array("settings")
    setting_object = setting.object("setting_obj", "Setting")
    setting.rust_root(setting_object.output())
    mirror.connect(unsigned_integer(mirror, setting, "setting_id", 2), setting_object.field("id"))
    mirror.connect(unsigned_integer(mirror, setting, "setting_value", 4), setting_object.field("value"))
    variant_scope.rust_root(array.output())
    variant_scope = enum_node.variant("var_ping", "Ping", 6)
    variant_scope.rust_root(variant_scope.serial().fixed_range("ping_data", 8).port())
    variant_scope, window_update_object = struct_variant(enum_node, "var_window_update", "WindowUpdate", 8)
    window_update_range = variant_scope.serial().fixed_range("wu", 4).msb_first()
    mirror.connect(
        flag(mirror, variant_scope, "wu_reserved", window_update_range.sub(0, 1)),
        window_update_object.field("reserved"),
    )
    mirror.connect(
        bits_u8(mirror, variant_scope, "increment", window_update_range.sub(3, 7)),
        window_update_object.field("increment"),
    )
    other_variant(mirror, enum_node, "var_other_frame", "Other", "OtherFrame", "frame_type")
    mirror.connect(payload.output(), frame_object.field("body"))
    mirror.connect(frames.output(), object_node.field("frames"))


def tls_records(mirror):
    """The TLS record layer: records to the end, fragments kept raw (whether one is plaintext depends on the
    handshake state, so the handshake layer is read separately with `tls_handshake`)."""
    scope = mirror.scope("root")
    object_node = scope.object("stream", "RecordStream")
    scope.rust_root(object_node.output())
    records, record = scope.serial().remaining_array("records")
    record_object = record.object("record_obj", "Record")
    record.rust_root(record_object.output())
    mirror.connect(unsigned_integer(mirror, record, "content_type", 1), record_object.field("content_type"))
    mirror.connect(unsigned_integer(mirror, record, "version", 2), record_object.field("version"))
    mirror.connect(length16_bytes(mirror, record, "fragment"), record_object.field("fragment"))
    mirror.connect(records.output(), object_node.field("records"))


def tls_handshake(mirror):
    """The TLS handshake layer: handshake messages to the end (the concatenated plaintext fragments of handshake
    records); Certificate in the TLS 1.2 layout."""
    scope = mirror.scope("root")
    object_node = scope.object("hs_stream", "HandshakeStream")
    scope.rust_root(object_node.output())
    messages, message = scope.serial().remaining_array("messages")
    handshake_type = unsigned_integer(mirror, message, "hs_type", 1)
    handshake_length = unsigned_integer(mirror, message, "hs_len", 3)
    body, body_scope = message.serial().sized("hs_body")
    mirror.connect(handshake_length, body.len())
    handshake_enum = body_scope.serial().enum_("hs", "Message")
    mirror.connect(handshake_type, handshake_enum.tag())
    body_scope.rust_root(handshake_enum.output())
    hello_scope, hello_object = struct_variant(handshake_enum, "var_client_hello", "ClientHello", 1)
    _client_hello(mirror, hello_scope, hello_object)
    hello_scope, hello_object = struct_variant(handshake_enum, "var_server_hello", "ServerHello", 2)
    _server_hello(mirror, hello_scope, hello_object)
    variant_scope = handshake_enum.variant("var_certificate", "Certificate", 11)
    certificates_length = unsigned_integer(mirror, variant_scope, "certs_len", 3)
    certificates, certificates_scope = variant_scope.serial().sized("certs")
    mirror.connect(certificates_length, certificates.len())
    array, cert = certificates_scope.serial().remaining_array("cert_list")
    der_length = unsigned_integer(mirror, cert, "cert_len", 3)
    der_bytes = cert.serial().dynamic_bytes("cert_der")
    mirror.connect(der_length, der_bytes.len())
    cert.rust_root(der_bytes.output())
    certificates_scope.rust_root(array.output())
    variant_scope.rust_root(certificates.output())
    handshake_enum.variant_unit("ServerHelloDone", 14)
    other_variant(mirror, handshake_enum, "var_other_hs", "Other", "OtherMessage", "hs_type")
    message.rust_root(body.output())
    mirror.connect(messages.output(), object_node.field("messages"))


def _delimited_string(mirror, scope, id_, delimiter):
    bytes_node = scope.serial().delimited_bytes(f"{id_}_bytes", delimiter)
    return scope.string_utf8(id_, bytes_node.output()).output()


def header_lines(mirror, scope, id_):
    """HTTP header lines up to and including the blank line ending them, as a list of `Header`: the first byte of a
    line is read as the enum tag (`\\r` for the blank line) and, for a header, put back onto the front of the name.
    The node functions are `header_name_read/write`, `header_value_read/write`, the mirror's `<name>_line_is_end`
    and `<name>_headers_read/write` presenting the lines as just the headers (reading, the lines are the function's
    own: it moves the headers out and drops the end line; writing, it makes the lines of the headers lent to it and
    adds the end line)."""
    lines, element = scope.serial().array_until(f"{id_}_lines")
    first = unsigned_integer(mirror, element, f"{id_}_first", 1)
    enum_node = element.serial().enum_(f"{id_}_line", "HeaderLine")
    mirror.connect(first, enum_node.tag())
    element.rust_root(enum_node.output())
    variant_scope = enum_node.variant(f"{id_}_var_end", "End", ord("\r"))
    variant_scope.const_(f"{id_}_end_lf", variant_scope.serial().fixed_range(f"{id_}_end_lf_bytes", 1).port(), b"\n")
    end_object = variant_scope.object(f"{id_}_end_obj", "EndOfHeaders")
    variant_scope.rust_root(end_object.output())
    variant_scope, tag = enum_node.default(f"{id_}_var_field", "Field")
    header_object = variant_scope.object(f"{id_}_header_obj", "Header")
    variant_scope.rust_root(header_object.output())
    rest = variant_scope.serial().delimited_bytes(f"{id_}_name_rest", b":")
    name = variant_scope.custom(f"{id_}_name", "String", "header_name_read", "header_name_write")
    mirror.connect(tag.output(), name.input("first"))
    mirror.connect(rest.output(), name.input("rest"))
    mirror.connect(name.output(), header_object.field("name"))
    raw_value = variant_scope.serial().delimited_bytes(f"{id_}_value_raw", b"\r\n")
    value = variant_scope.custom(f"{id_}_value", "String", "header_value_read", "header_value_write")
    mirror.connect(raw_value.output(), value.input("raw"))
    mirror.connect(value.output(), header_object.field("value"))
    is_end = element.derive(f"{id_}_is_end", "bool", f"{mirror.name}_line_is_end")
    mirror.connect(enum_node.output(), is_end.input("line"))
    mirror.connect(is_end.output(), lines.stop())
    # the lines presented as just the headers
    headers = scope.custom(id_, "Vec<Header>", f"{mirror.name}_headers_read", f"{mirror.name}_headers_write")
    mirror.connect(lines.output(), headers.input("lines"))
    return headers.output()


def _http_body(mirror, scope, headers, request):
    """The message body framed per RFC 9112: chunked if Transfer-Encoding says so, else Content-Length bytes, else
    (responses) to the end or (requests) nothing; the framing is derived from the headers."""
    mode = scope.derive("body_mode", "u8", f"{mirror.name}_body_mode")
    mirror.connect(headers, mode.input("headers"))
    enum_node = scope.serial().enum_("body", "Body")
    mirror.connect(mode.output(), enum_node.tag())
    if request:
        enum_node.variant_unit("None", 0)
    else:
        variant_scope = enum_node.variant("var_until_close", "UntilClose", 0)
        variant_scope.rust_root(variant_scope.serial().remaining_bytes("close_body").output())
    variant_scope = enum_node.variant("var_length", "Length", 1)
    length = variant_scope.derive("content_length", "u64", f"{mirror.name}_content_length")
    mirror.connect(headers, length.input("headers"))
    body = variant_scope.serial().dynamic_bytes("length_body")
    mirror.connect(length.output(), body.len())
    variant_scope.rust_root(body.output())
    variant_scope, chunked_object = struct_variant(enum_node, "var_chunked", "Chunked", 2)
    chunks, chunk = variant_scope.serial().array_until("chunks")
    size_line = chunk.serial().delimited_bytes("chunk_size_line", b"\r\n")
    size = chunk.custom("chunk_size", "u64", "chunk_size_read", "chunk_size_write")
    mirror.connect(size_line.output(), size.input("line"))
    # RFC 9112: data and its CRLF follow only non-zero sizes; the last chunk is just "0" CRLF, then the trailers
    has_data = chunk.derive("chunk_has_data", "bool", "chunk_has_data")
    mirror.connect(size.output(), has_data.input("size"))
    data, data_scope = chunk.serial().option("chunk")
    mirror.connect(has_data.output(), data.present())
    bytes_node = data_scope.serial().dynamic_bytes("chunk_data")
    mirror.connect(size.output(), bytes_node.len())
    data_scope.const_("chunk_crlf", data_scope.serial().fixed_range("chunk_crlf_bytes", 2).port(), b"\r\n")
    data_scope.rust_root(bytes_node.output())
    chunk.rust_root(data.output())
    # when writing, the size comes from the data (zero for the terminator)
    size_of = chunk.computed("chunk_size_of", "chunk_size_of_check", "chunk_size_of_compute")
    mirror.connect(data.output(), size_of.context("chunk"))
    mirror.connect(size.output(), size_of.input("size"))
    last = chunk.derive("chunk_last", "bool", "chunk_last")
    mirror.connect(size.output(), last.input("size"))
    mirror.connect(last.output(), chunks.stop())
    # the terminating chunk is framing, not data
    data_chunks = variant_scope.custom("data_chunks", "Vec<Vec<u8>>", "data_chunks_read", "data_chunks_write")
    mirror.connect(chunks.output(), data_chunks.input("chunks"))
    mirror.connect(data_chunks.output(), chunked_object.field("chunks"))
    mirror.connect(header_lines(mirror, variant_scope, "trailers"), chunked_object.field("trailers"))
    return enum_node.output()


def http_request(mirror):
    """An HTTP/1.x request."""
    scope = mirror.scope("root")
    object_node = scope.object("req", "Request")
    scope.rust_root(object_node.output())
    mirror.connect(_delimited_string(mirror, scope, "method", b" "), object_node.field("method"))
    mirror.connect(_delimited_string(mirror, scope, "target", b" "), object_node.field("target"))
    mirror.connect(_delimited_string(mirror, scope, "version", b"\r\n"), object_node.field("version"))
    headers = header_lines(mirror, scope, "headers")
    mirror.connect(headers, object_node.field("headers"))
    mirror.connect(_http_body(mirror, scope, headers, True), object_node.field("body"))


def http_response(mirror):
    """An HTTP/1.x response."""
    scope = mirror.scope("root")
    object_node = scope.object("resp", "Response")
    scope.rust_root(object_node.output())
    mirror.connect(_delimited_string(mirror, scope, "version", b" "), object_node.field("version"))
    status_raw = scope.serial().delimited_bytes("status_raw", b" ")
    status = scope.custom("status", "u16", "status_read", "status_write")
    mirror.connect(status_raw.output(), status.input("raw"))
    mirror.connect(status.output(), object_node.field("status"))
    mirror.connect(_delimited_string(mirror, scope, "reason", b"\r\n"), object_node.field("reason"))
    headers = header_lines(mirror, scope, "headers")
    mirror.connect(headers, object_node.field("headers"))
    mirror.connect(_http_body(mirror, scope, headers, False), object_node.field("body"))


CASES = {
    "ethernet": ethernet,
    "ntp": ntp,
    "dhcp": dhcp,
    "tls": tls,
    "http2": http2,
    "tls_records": tls_records,
    "tls_handshake": tls_handshake,
    "dns_full": dns_full,
    "dns_name": dns_name,
    "http_request": http_request,
    "http_response": http_response,
}
