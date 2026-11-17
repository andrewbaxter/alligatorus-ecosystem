"""The inarybay crate's network protocol schemas (crate_tests_build/src/network.rs), over the mirror API
(iby_mirror.py) and the helpers of inarybay_formats.py; custom code is the test module's target functions, named as
the schema refers to them (see inarybay_network_test.py: a name starting with the schema's name is a function over
that schema's model types). The crate's `boxed` (a Rust `Box` for recursive types) has no counterpart: the inner
port is connected directly (a model's named refs are already indirect)."""

from .inarybay_formats import BIG, bits_u8, flag, len16_string, len_string, uint


def sint(m, scope, id_, nbytes):
    """Big endian signed int from the next `nbytes` bytes."""
    i = scope.int(id_, BIG, True)
    m.connect(scope.serial().fixed_range(f"{id_}_bytes", nbytes).port(), i.input())
    return i.output()


def len8_bytes(m, scope, id_):
    """A u8 length prefix and raw bytes."""
    ln = uint(m, scope, f"{id_}_len", 1)
    b = scope.serial().dynamic_bytes(id_)
    m.connect(ln, b.len())
    return b.output()


def len16_bytes(m, scope, id_):
    """A u16 big endian length prefix and raw bytes."""
    ln = uint(m, scope, f"{id_}_len", 2)
    b = scope.serial().dynamic_bytes(id_)
    m.connect(ln, b.len())
    return b.output()


def other_variant(m, en, id_, variant, type_name, tag_field):
    """The default variant keeping the tag and the remaining bytes."""
    v, tag = en.default(id_, variant)
    o = v.object(f"{id_}_obj", type_name)
    v.rust_root(o.output())
    m.connect(tag.output(), o.field(tag_field))
    m.connect(v.serial().remaining_bytes(f"{id_}_data").output(), o.field("data"))


def struct_variant(en, id_, variant, tag):
    """A variant whose payload is an object named as the variant."""
    v = en.variant(id_, variant, tag)
    o = v.object(f"{id_}_obj", variant)
    v.rust_root(o.output())
    return v, o


def u16_list(m, scope, id_):
    """Big endian u16s filling the rest of the (sized) scope."""
    arr, el = scope.serial().remaining_array(id_)
    el.rust_root(uint(m, el, f"{id_}_v", 2))
    return arr.output()


def minus8(m, scope, id_, total):
    """A u16 length field minus the 8 byte header (the UDP length)."""
    c = scope.custom(id_, "u16", "minus8_read", "minus8_write")
    m.connect(total, c.input("total"))
    return c.output()


def header_words_to_options(m, scope, id_, words):
    """A header length in 32-bit words (IPv4 IHL, TCP data offset) to the length of the options after the 20 byte
    fixed header, and back."""
    c = scope.custom(id_, "u8", "words_read", "words_write")
    m.connect(words, c.input("words"))
    return c.output()


def _payload(m, scope, o, id_):
    """The rest of the scope as the layer's payload: raw bytes for the next layer's parser."""
    m.connect(scope.serial().remaining_bytes(id_).output(), o.field("payload"))


def _sized_payload(m, scope, o, id_, ln):
    """The next `ln` bytes as the layer's payload: raw bytes for the next layer's parser."""
    data, ds = scope.serial().sized(id_)
    m.connect(ln, data.len())
    ds.rust_root(ds.serial().remaining_bytes(f"{id_}_bytes").output())
    m.connect(data.output(), o.field("payload"))


def _layer(m, prefix, type_name):
    """A layer's own top level scope (its reader and writer named by `prefix`) and its object."""
    scope = m.scope(prefix, prefix=prefix)
    o = scope.object(f"{prefix}_obj", type_name)
    scope.rust_root(o.output())
    return scope, o


def _ethernet(m):
    """An Ethernet II frame: addresses, the ethertype naming the payload's protocol, the payload."""
    scope, o = _layer(m, "ethernet", "EthernetFrame")
    m.connect(scope.serial().fixed_range("dst", 6).port(), o.field("dst"))
    m.connect(scope.serial().fixed_range("src", 6).port(), o.field("src"))
    m.connect(uint(m, scope, "ethertype", 2), o.field("ethertype"))
    _payload(m, scope, o, "payload")


def _vlan(m):
    """An 802.1Q / 802.1ad tag (ethertype 0x8100 / 0x88A8): its control fields, the ethertype of what it carries,
    the payload."""
    scope, o = _layer(m, "vlan", "VlanTag")
    tci = scope.serial().fixed_range("tci", 2).msb_first()
    m.connect(bits_u8(m, scope, "pcp", tci.sub(0, 3)), o.field("pcp"))
    m.connect(flag(m, scope, "dei", tci.sub(0, 1)), o.field("dei"))
    # 12 bits crossing the byte boundary
    m.connect(bits_u8(m, scope, "vid", tci.sub(1, 4)), o.field("vid"))
    m.connect(uint(m, scope, "ethertype", 2), o.field("ethertype"))
    _payload(m, scope, o, "payload")


def _ipv4(m):
    """An IPv4 packet: the header (the protocol number naming the payload's protocol), the payload (the total length
    less the header) and any bytes after it (link layer padding)."""
    v, o = _layer(m, "ipv4", "Ipv4")
    s = v.serial()
    b0 = s.fixed_range("ip4_b0", 1).msb_first()
    v.const_("ip4_version", bits_u8(m, v, "ip4_version_int", b0.sub(0, 4)), 4)
    ihl = bits_u8(m, v, "ip4_ihl", b0.sub(0, 4))
    b1 = s.fixed_range("ip4_b1", 1).msb_first()
    m.connect(bits_u8(m, v, "ip4_dscp", b1.sub(0, 6)), o.field("dscp"))
    m.connect(bits_u8(m, v, "ip4_ecn", b1.sub(0, 2)), o.field("ecn"))
    total_len = uint(m, v, "ip4_total_len", 2)
    m.connect(uint(m, v, "ip4_ident", 2), o.field("ident"))
    ff = s.fixed_range("ip4_ff", 2).msb_first()
    m.connect(flag(m, v, "ip4_evil", ff.sub(0, 1)), o.field("reserved_flag"))
    m.connect(flag(m, v, "ip4_df", ff.sub(0, 1)), o.field("dont_fragment"))
    m.connect(flag(m, v, "ip4_mf", ff.sub(0, 1)), o.field("more_fragments"))
    m.connect(bits_u8(m, v, "ip4_frag", ff.sub(1, 5)), o.field("fragment_offset"))
    m.connect(uint(m, v, "ip4_ttl", 1), o.field("ttl"))
    m.connect(uint(m, v, "ip4_protocol", 1), o.field("protocol"))
    m.connect(uint(m, v, "ip4_checksum", 2), o.field("checksum"))
    m.connect(s.fixed_range("ip4_src", 4).port(), o.field("src"))
    m.connect(s.fixed_range("ip4_dst", 4).port(), o.field("dst"))
    opts_len = header_words_to_options(m, v, "ip4_opts_len", ihl)
    options, os_ = s.sized("ip4_options")
    m.connect(opts_len, options.len())
    os_.rust_root(os_.serial().remaining_bytes("ip4_options_bytes").output())
    m.connect(options.output(), o.field("options"))
    # payload length = total length - header length
    pl = v.custom("ip4_payload_len", "u16", "ip4_payload_len_read", "ip4_payload_len_write")
    m.connect(total_len, pl.input("total_len"))
    m.connect(ihl, pl.context("ihl"))
    _sized_payload(m, v, o, "ip4_payload", pl.output())
    m.connect(s.remaining_bytes("ip4_trailer").output(), o.field("trailer"))


def _ipv6(m):
    """An IPv6 packet: the fixed header (the next header number naming the payload's protocol), the payload and any
    bytes after it."""
    v, o = _layer(m, "ipv6", "Ipv6")
    s = v.serial()
    b = s.fixed_range("ip6_b", 4).msb_first()
    v.const_("ip6_version", bits_u8(m, v, "ip6_version_int", b.sub(0, 4)), 6)
    # 8 and 20 bit fields that don't start on byte boundaries
    m.connect(bits_u8(m, v, "ip6_tc", b.sub(1, 0)), o.field("traffic_class"))
    m.connect(bits_u8(m, v, "ip6_flow", b.sub(2, 4)), o.field("flow_label"))
    plen = uint(m, v, "ip6_payload_len", 2)
    m.connect(uint(m, v, "ip6_next_header", 1), o.field("next_header"))
    m.connect(uint(m, v, "ip6_hop_limit", 1), o.field("hop_limit"))
    m.connect(s.fixed_range("ip6_src", 16).port(), o.field("src"))
    m.connect(s.fixed_range("ip6_dst", 16).port(), o.field("dst"))
    _sized_payload(m, v, o, "ip6_payload", plen)
    m.connect(s.remaining_bytes("ip6_trailer").output(), o.field("trailer"))


def _arp(m):
    """An ARP message (ethertype 0x0806) and any bytes after it."""
    v, o = _layer(m, "arp", "Arp")
    s = v.serial()
    m.connect(uint(m, v, "arp_htype", 2), o.field("htype"))
    m.connect(uint(m, v, "arp_ptype", 2), o.field("ptype"))
    hlen = uint(m, v, "arp_hlen", 1)
    plen = uint(m, v, "arp_plen", 1)
    m.connect(uint(m, v, "arp_oper", 2), o.field("oper"))
    # each length drives two address fields; when writing, the two must agree
    for id_, ln in [("sender_hw", hlen), ("sender_proto", plen), ("target_hw", hlen), ("target_proto", plen)]:
        b = s.dynamic_bytes(f"arp_{id_}")
        m.connect(ln, b.len())
        m.connect(b.output(), o.field(id_))
    m.connect(s.remaining_bytes("arp_trailer").output(), o.field("trailer"))


def _udp(m):
    """A UDP datagram (IP protocol 17): ports, checksum, the payload (the length less the 8 byte header)."""
    v, o = _layer(m, "udp", "Udp")
    m.connect(uint(m, v, "udp_src", 2), o.field("src_port"))
    m.connect(uint(m, v, "udp_dst", 2), o.field("dst_port"))
    ln = uint(m, v, "udp_len", 2)
    m.connect(uint(m, v, "udp_checksum", 2), o.field("checksum"))
    _sized_payload(m, v, o, "udp_data", minus8(m, v, "udp_data_len", ln))


def _tcp(m):
    """A TCP segment (IP protocol 6): the header, its options (sized by the data offset), the payload."""
    v, o = _layer(m, "tcp", "Tcp")
    s = v.serial()
    m.connect(uint(m, v, "tcp_src", 2), o.field("src_port"))
    m.connect(uint(m, v, "tcp_dst", 2), o.field("dst_port"))
    m.connect(uint(m, v, "tcp_seq", 4), o.field("seq"))
    m.connect(uint(m, v, "tcp_ack", 4), o.field("ack"))
    b12 = s.fixed_range("tcp_b12", 1).msb_first()
    data_offset = bits_u8(m, v, "tcp_data_offset", b12.sub(0, 4))
    m.connect(bits_u8(m, v, "tcp_reserved", b12.sub(0, 4)), o.field("reserved"))
    m.connect(uint(m, v, "tcp_flags", 1), o.field("flags"))
    m.connect(uint(m, v, "tcp_window", 2), o.field("window"))
    m.connect(uint(m, v, "tcp_checksum", 2), o.field("checksum"))
    m.connect(uint(m, v, "tcp_urgent", 2), o.field("urgent"))
    opts_len = header_words_to_options(m, v, "tcp_opts_len", data_offset)
    options, os_ = s.sized("tcp_options")
    m.connect(opts_len, options.len())
    os_.rust_root(os_.serial().remaining_bytes("tcp_options_bytes").output())
    m.connect(options.output(), o.field("options"))
    _payload(m, v, o, "tcp_payload")


def _icmp(m):
    """An ICMP message (IP protocol 1)."""
    v, o = _layer(m, "icmp", "Icmp")
    m.connect(uint(m, v, "icmp_type", 1), o.field("icmp_type"))
    m.connect(uint(m, v, "icmp_code", 1), o.field("code"))
    m.connect(uint(m, v, "icmp_checksum", 2), o.field("checksum"))
    m.connect(v.serial().fixed_range("icmp_rest", 4).port(), o.field("rest_of_header"))
    m.connect(v.serial().remaining_bytes("icmp_data").output(), o.field("data"))


def ethernet(m):
    """The link, network and transport layers, each its own top level scope (reader and writer named by its
    prefix: ethernet, vlan, ipv4, ipv6, arp, udp, tcp, icmp). A layer parses its own header and keeps its payload as
    raw bytes, with the number naming the payload's protocol (ethertype, protocol, next header) as a field: the
    caller picks the next layer's parser. (The crate's test schema nests them all into one graph, the transport
    layer duplicated under IPv4 and IPv6 and VLAN tags a recursive procedure.)"""
    for layer in [_ethernet, _vlan, _ipv4, _ipv6, _arp, _udp, _tcp, _icmp]:
        layer(m)


def _dns_name_procedure(m):
    name = m.procedure("dns_name")
    b0 = name.serial().fixed_range("b0", 1).msb_first()
    kind = bits_u8(m, name, "kind", b0.sub(0, 2))
    val = bits_u8(m, name, "val", b0.sub(0, 6))
    en = name.serial().enum_("name", "Name")
    m.connect(kind, en.tag())
    name.rust_root(en.output())
    v = en.variant("var_labels", "Labels", 0)
    le = v.serial().enum_("label", "Label")
    m.connect(val, le.tag())
    v.rust_root(le.output())
    le.variant_unit("End", 0)
    ps, tag = le.default("var_part", "Part")
    po = ps.object("part_obj", "Part")
    ps.rust_root(po.output())
    tb = ps.serial().dynamic_bytes("text_bytes")
    m.connect(tag.output(), tb.len())
    m.connect(ps.string_utf8("text", tb.output()).output(), po.field("text"))
    nxt = ps.serial().call("next", name)
    m.connect(nxt.output(), po.field("next"))
    v = en.variant("var_pointer", "Pointer", 3)
    lo = uint(m, v, "lo", 1)
    off = v.custom("offset", "u16", "dns_pointer_read", "dns_pointer_write")
    m.connect(val, off.input("hi"))
    m.connect(lo, off.input("lo"))
    v.rust_root(off.output())
    return name


def dns_full(m):
    """A DNS message with all four sections, compression pointers (kept as offsets, not followed) and typed
    A/AAAA/CNAME/NS/MX/TXT records."""
    name = _dns_name_procedure(m)
    rr = m.procedure("dns_rr")
    o = rr.object("rr_obj", "Record")
    rr.rust_root(o.output())
    m.connect(rr.serial().call("rr_name", name).output(), o.field("name"))
    rtype = uint(m, rr, "rtype", 2)
    m.connect(uint(m, rr, "rclass", 2), o.field("class"))
    m.connect(uint(m, rr, "ttl", 4), o.field("ttl"))
    rdlen = uint(m, rr, "rdlen", 2)
    rd, rds = rr.serial().sized("rdata")
    m.connect(rdlen, rd.len())
    en = rds.serial().enum_("rdata_enum", "RData")
    m.connect(rtype, en.tag())
    rds.rust_root(en.output())
    v = en.variant("var_a", "A", 1)
    v.rust_root(v.serial().fixed_range("a_addr", 4).port())
    v = en.variant("var_aaaa", "Aaaa", 28)
    v.rust_root(v.serial().fixed_range("aaaa_addr", 16).port())
    v = en.variant("var_cname", "Cname", 5)
    v.rust_root(v.serial().call("cname_target", name).output())
    v = en.variant("var_ns", "Ns", 2)
    v.rust_root(v.serial().call("ns_target", name).output())
    v, mo = struct_variant(en, "var_mx", "Mx", 15)
    m.connect(uint(m, v, "mx_pref", 2), mo.field("preference"))
    m.connect(v.serial().call("mx_exchange", name).output(), mo.field("exchange"))
    v = en.variant("var_txt", "Txt", 16)
    arr, el = v.serial().remaining_array("txt_strings")
    el.rust_root(len_string(m, el, "txt_string", 1))
    v.rust_root(arr.output())
    other_variant(m, en, "var_other_rr", "Other", "OtherRData", "rtype")
    m.connect(rd.output(), o.field("data"))
    scope = m.scope("root")
    serial = scope.serial()
    msg = scope.object("msg", "Message")
    scope.rust_root(msg.output())
    m.connect(uint(m, scope, "id", 2), msg.field("id"))
    flags = serial.fixed_range("flags", 2).msb_first()
    m.connect(flag(m, scope, "qr", flags.sub(0, 1)), msg.field("qr"))
    m.connect(bits_u8(m, scope, "opcode", flags.sub(0, 4)), msg.field("opcode"))
    for f in ["aa", "tc", "rd", "ra"]:
        m.connect(flag(m, scope, f, flags.sub(0, 1)), msg.field(f))
    m.connect(bits_u8(m, scope, "z", flags.sub(0, 3)), msg.field("z"))
    m.connect(bits_u8(m, scope, "rcode", flags.sub(0, 4)), msg.field("rcode"))
    counts = [uint(m, scope, n, 2) for n in ["qdcount", "ancount", "nscount", "arcount"]]
    questions, q = serial.dynamic_array("questions")
    m.connect(counts[0], questions.len())
    qo = q.object("q_obj", "Question")
    q.rust_root(qo.output())
    m.connect(q.serial().call("qname", name).output(), qo.field("name"))
    m.connect(uint(m, q, "qtype", 2), qo.field("qtype"))
    m.connect(uint(m, q, "qclass", 2), qo.field("qclass"))
    m.connect(questions.output(), msg.field("questions"))
    for i, section in enumerate(["answers", "authority", "additional"]):
        arr, el = serial.dynamic_array(section)
        m.connect(counts[i + 1], arr.len())
        el.rust_root(el.serial().call(f"{section}_rr", rr).output())
        m.connect(arr.output(), msg.field(section))


def dns_name(m):
    """Not a crate schema: dns_full's name procedure read from the start of the input, for following compression
    pointers as the crate's test does with `gen_dns_full::dns_name_read` (its generated procedure reader) over the
    message from the pointer's offset."""
    name = _dns_name_procedure(m)
    scope = m.scope("root")
    scope.rust_root(scope.serial().call("name", name).output())


def ntp(m):
    """An NTPv4 packet (RFC 5905), extension fields and MAC kept raw."""
    scope = m.scope("root")
    o = scope.object("pkt", "NtpPacket")
    scope.rust_root(o.output())
    b0 = scope.serial().fixed_range("b0", 1).msb_first()
    m.connect(bits_u8(m, scope, "li", b0.sub(0, 2)), o.field("leap"))
    m.connect(bits_u8(m, scope, "vn", b0.sub(0, 3)), o.field("version"))
    m.connect(bits_u8(m, scope, "mode", b0.sub(0, 3)), o.field("mode"))
    m.connect(uint(m, scope, "stratum", 1), o.field("stratum"))
    m.connect(sint(m, scope, "poll", 1), o.field("poll"))
    m.connect(sint(m, scope, "precision", 1), o.field("precision"))
    m.connect(uint(m, scope, "root_delay", 4), o.field("root_delay"))
    m.connect(uint(m, scope, "root_dispersion", 4), o.field("root_dispersion"))
    m.connect(scope.serial().fixed_range("ref_id", 4).port(), o.field("ref_id"))
    for ts in ["ref_ts", "orig_ts", "recv_ts", "xmit_ts"]:
        m.connect(uint(m, scope, ts, 8), o.field(ts))
    m.connect(scope.serial().remaining_bytes("extensions").output(), o.field("extensions"))


def dhcp(m):
    """DHCPv4 (RFC 2131): the fixed BOOTP header, the magic cookie and options as a list ended by the End option,
    some typed."""
    scope = m.scope("root")
    serial = scope.serial()
    o = scope.object("msg", "DhcpMessage")
    scope.rust_root(o.output())
    for f, n in [("op", 1), ("htype", 1), ("hlen", 1), ("hops", 1), ("xid", 4), ("secs", 2)]:
        m.connect(uint(m, scope, f, n), o.field(f))
    flags = serial.fixed_range("flags", 2).msb_first()
    m.connect(flag(m, scope, "broadcast", flags.sub(0, 1)), o.field("broadcast"))
    # 15 bits crossing the byte boundary
    m.connect(bits_u8(m, scope, "flags_reserved", flags.sub(1, 7)), o.field("flags_reserved"))
    for f, n in [
        ("ciaddr", 4),
        ("yiaddr", 4),
        ("siaddr", 4),
        ("giaddr", 4),
        ("chaddr", 16),
        ("sname", 64),
        ("file", 128),
    ]:
        m.connect(serial.fixed_range(f, n).port(), o.field(f))
    scope.const_("cookie", serial.fixed_range("cookie_bytes", 4).port(), bytes([0x63, 0x82, 0x53, 0x63]))
    options, el = serial.array_until("options")
    code = uint(m, el, "code", 1)
    en = el.serial().enum_("opt", "DhcpOption")
    m.connect(code, en.tag())
    el.rust_root(en.output())
    en.variant_unit("Pad", 0)
    en.variant_unit("End", 255)

    # options with a typed body: a length, then a body that must fill it
    def sized_variant(id_, name, tag, body_root):
        v = en.variant(id_, name, tag)
        ln = uint(m, v, f"{id_}_len", 1)
        body, bs = v.serial().sized(f"{id_}_body")
        m.connect(ln, body.len())
        bs.rust_root(body_root(bs))
        v.rust_root(body.output())

    sized_variant("var_msg_type", "MessageType", 53, lambda bs: uint(m, bs, "msg_type", 1))
    sized_variant("var_requested_ip", "RequestedIp", 50, lambda bs: bs.serial().fixed_range("requested_ip", 4).port())
    sized_variant(
        "var_hostname",
        "Hostname",
        12,
        lambda bs: bs.string_utf8("hostname", bs.serial().remaining_bytes("hostname_bytes").output()).output(),
    )
    sized_variant("var_params", "ParameterRequestList", 55, lambda bs: bs.serial().remaining_bytes("params").output())
    v, tag = en.default("var_other_opt", "Other")
    oo = v.object("other_opt_obj", "OtherOption")
    v.rust_root(oo.output())
    m.connect(tag.output(), oo.field("code"))
    m.connect(len8_bytes(m, v, "other_opt_data"), oo.field("data"))
    is_end = el.derive("is_end", "bool", "dhcp_is_end")
    m.connect(en.output(), is_end.input("opt"))
    m.connect(is_end.output(), options.stop())
    m.connect(options.output(), o.field("options"))
    m.connect(serial.remaining_bytes("padding").output(), o.field("padding"))


def _client_hello(m, c, co):
    """The ClientHello body (after the handshake header)."""
    cs = c.serial()
    m.connect(uint(m, c, "ch_version", 2), co.field("version"))
    m.connect(cs.fixed_range("ch_random", 32).port(), co.field("random"))
    m.connect(len8_bytes(m, c, "ch_session_id"), co.field("session_id"))
    clen = uint(m, c, "ch_ciphers_len", 2)
    ciphers, cps = cs.sized("ch_ciphers")
    m.connect(clen, ciphers.len())
    cps.rust_root(u16_list(m, cps, "cipher"))
    m.connect(ciphers.output(), co.field("cipher_suites"))
    m.connect(len8_bytes(m, c, "ch_compression"), co.field("compression_methods"))
    elen = uint(m, c, "ch_ext_len", 2)
    exts, es = cs.sized("ch_extensions")
    m.connect(elen, exts.len())
    arr, ext = es.serial().remaining_array("ext_list")
    etype = uint(m, ext, "ext_type", 2)
    edlen = uint(m, ext, "ext_len", 2)
    ed, eds = ext.serial().sized("ext_data")
    m.connect(edlen, ed.len())
    ee = eds.serial().enum_("ext", "Extension")
    m.connect(etype, ee.tag())
    eds.rust_root(ee.output())
    v = ee.variant("var_sni", "ServerName", 0)
    llen = uint(m, v, "sni_list_len", 2)
    lst, ls = v.serial().sized("sni_list")
    m.connect(llen, lst.len())
    names, n = ls.serial().remaining_array("sni_names")
    no = n.object("sni_obj", "ServerName")
    n.rust_root(no.output())
    m.connect(uint(m, n, "sni_type", 1), no.field("name_type"))
    m.connect(len16_string(m, n, "sni_name"), no.field("name"))
    ls.rust_root(names.output())
    v.rust_root(lst.output())
    v = ee.variant("var_versions", "SupportedVersions", 43)
    vlen = uint(m, v, "versions_len", 1)
    lst, ls = v.serial().sized("versions")
    m.connect(vlen, lst.len())
    ls.rust_root(u16_list(m, ls, "version"))
    v.rust_root(lst.output())
    v = ee.variant("var_groups", "SupportedGroups", 10)
    glen = uint(m, v, "groups_len", 2)
    lst, ls = v.serial().sized("groups")
    m.connect(glen, lst.len())
    ls.rust_root(u16_list(m, ls, "group"))
    v.rust_root(lst.output())
    other_variant(m, ee, "var_other_ext", "Other", "OtherExtension", "ext_type")
    ext.rust_root(ed.output())
    es.rust_root(arr.output())
    m.connect(exts.output(), co.field("extensions"))


def _server_hello(m, c, co):
    """The ServerHello body (after the handshake header): supported_versions holds one selected version rather than
    a list, key_share one share."""
    cs = c.serial()
    m.connect(uint(m, c, "sh_version", 2), co.field("version"))
    m.connect(cs.fixed_range("sh_random", 32).port(), co.field("random"))
    m.connect(len8_bytes(m, c, "sh_session_id"), co.field("session_id"))
    m.connect(uint(m, c, "sh_cipher", 2), co.field("cipher_suite"))
    m.connect(uint(m, c, "sh_compression", 1), co.field("compression_method"))
    elen = uint(m, c, "sh_ext_len", 2)
    exts, es = cs.sized("sh_extensions")
    m.connect(elen, exts.len())
    arr, ext = es.serial().remaining_array("sh_ext_list")
    etype = uint(m, ext, "sh_ext_type", 2)
    edlen = uint(m, ext, "sh_ext_len", 2)
    ed, eds = ext.serial().sized("sh_ext_data")
    m.connect(edlen, ed.len())
    ee = eds.serial().enum_("sh_ext", "ServerExtension")
    m.connect(etype, ee.tag())
    eds.rust_root(ee.output())
    v = ee.variant("var_selected_version", "SelectedVersion", 43)
    v.rust_root(uint(m, v, "selected_version", 2))
    v, ko = struct_variant(ee, "var_key_share", "KeyShare", 51)
    m.connect(uint(m, v, "ks_group", 2), ko.field("group"))
    m.connect(len16_bytes(m, v, "ks_key"), ko.field("key_exchange"))
    other_variant(m, ee, "var_other_sh_ext", "Other", "OtherExtension", "ext_type")
    ext.rust_root(ed.output())
    es.rust_root(arr.output())
    m.connect(exts.output(), co.field("extensions"))


def tls(m):
    """A TLS record carrying a handshake message, ClientHello and its common extensions typed."""
    scope = m.scope("root")
    serial = scope.serial()
    o = scope.object("record", "TlsRecord")
    scope.rust_root(o.output())
    ctype = uint(m, scope, "content_type", 1)
    m.connect(uint(m, scope, "record_version", 2), o.field("version"))
    ln = uint(m, scope, "record_len", 2)
    frag, fs = serial.sized("fragment")
    m.connect(ln, frag.len())
    en = fs.serial().enum_("content", "Content")
    m.connect(ctype, en.tag())
    fs.rust_root(en.output())
    v = en.variant("var_handshake", "Handshake", 22)
    htype = uint(m, v, "hs_type", 1)
    hlen = uint(m, v, "hs_len", 3)
    body, bs = v.serial().sized("hs_body")
    m.connect(hlen, body.len())
    he = bs.serial().enum_("hs", "Handshake")
    m.connect(htype, he.tag())
    bs.rust_root(he.output())
    c, co = struct_variant(he, "var_client_hello", "ClientHello", 1)
    _client_hello(m, c, co)
    other_variant(m, he, "var_other_hs", "Other", "OtherHandshake", "hs_type")
    v.rust_root(body.output())
    other_variant(m, en, "var_other_content", "Other", "OtherContent", "content_type")
    m.connect(frag.output(), o.field("content"))


def http2(m):
    """The start of an HTTP/2 connection: the client preface, then frames to the end."""
    scope = m.scope("root")
    serial = scope.serial()
    o = scope.object("conn", "H2Stream")
    scope.rust_root(o.output())
    preface = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
    scope.const_("preface", serial.fixed_range("preface_bytes", len(preface)).port(), preface)
    frames, f = serial.remaining_array("frames")
    fo = f.object("frame_obj", "Frame")
    f.rust_root(fo.output())
    ln = uint(m, f, "len", 3)
    ftype = uint(m, f, "ftype", 1)
    m.connect(uint(m, f, "flags", 1), fo.field("flags"))
    sid = f.serial().fixed_range("stream", 4).msb_first()
    m.connect(flag(m, f, "reserved", sid.sub(0, 1)), fo.field("reserved"))
    # 31 bits
    m.connect(bits_u8(m, f, "stream_id", sid.sub(3, 7)), fo.field("stream_id"))
    payload, ps = f.serial().sized("payload")
    m.connect(ln, payload.len())
    en = ps.serial().enum_("body", "FrameBody")
    m.connect(ftype, en.tag())
    ps.rust_root(en.output())
    v = en.variant("var_data", "Data", 0)
    v.rust_root(v.serial().remaining_bytes("data").output())
    v = en.variant("var_settings", "Settings", 4)
    arr, s = v.serial().remaining_array("settings")
    so = s.object("setting_obj", "Setting")
    s.rust_root(so.output())
    m.connect(uint(m, s, "setting_id", 2), so.field("id"))
    m.connect(uint(m, s, "setting_value", 4), so.field("value"))
    v.rust_root(arr.output())
    v = en.variant("var_ping", "Ping", 6)
    v.rust_root(v.serial().fixed_range("ping_data", 8).port())
    v, wo = struct_variant(en, "var_window_update", "WindowUpdate", 8)
    w = v.serial().fixed_range("wu", 4).msb_first()
    m.connect(flag(m, v, "wu_reserved", w.sub(0, 1)), wo.field("reserved"))
    m.connect(bits_u8(m, v, "increment", w.sub(3, 7)), wo.field("increment"))
    other_variant(m, en, "var_other_frame", "Other", "OtherFrame", "frame_type")
    m.connect(payload.output(), fo.field("body"))
    m.connect(frames.output(), o.field("frames"))


def tls_records(m):
    """The TLS record layer: records to the end, fragments kept raw (whether one is plaintext depends on the
    handshake state, so the handshake layer is read separately with `tls_handshake`)."""
    scope = m.scope("root")
    o = scope.object("stream", "RecordStream")
    scope.rust_root(o.output())
    records, r = scope.serial().remaining_array("records")
    ro = r.object("record_obj", "Record")
    r.rust_root(ro.output())
    m.connect(uint(m, r, "content_type", 1), ro.field("content_type"))
    m.connect(uint(m, r, "version", 2), ro.field("version"))
    m.connect(len16_bytes(m, r, "fragment"), ro.field("fragment"))
    m.connect(records.output(), o.field("records"))


def tls_handshake(m):
    """The TLS handshake layer: handshake messages to the end (the concatenated plaintext fragments of handshake
    records); Certificate in the TLS 1.2 layout."""
    scope = m.scope("root")
    o = scope.object("hs_stream", "HandshakeStream")
    scope.rust_root(o.output())
    msgs, mm = scope.serial().remaining_array("messages")
    htype = uint(m, mm, "hs_type", 1)
    hlen = uint(m, mm, "hs_len", 3)
    body, bs = mm.serial().sized("hs_body")
    m.connect(hlen, body.len())
    he = bs.serial().enum_("hs", "Message")
    m.connect(htype, he.tag())
    bs.rust_root(he.output())
    c, co = struct_variant(he, "var_client_hello", "ClientHello", 1)
    _client_hello(m, c, co)
    c, co = struct_variant(he, "var_server_hello", "ServerHello", 2)
    _server_hello(m, c, co)
    v = he.variant("var_certificate", "Certificate", 11)
    clen = uint(m, v, "certs_len", 3)
    certs, cs = v.serial().sized("certs")
    m.connect(clen, certs.len())
    arr, cert = cs.serial().remaining_array("cert_list")
    dlen = uint(m, cert, "cert_len", 3)
    der = cert.serial().dynamic_bytes("cert_der")
    m.connect(dlen, der.len())
    cert.rust_root(der.output())
    cs.rust_root(arr.output())
    v.rust_root(certs.output())
    he.variant_unit("ServerHelloDone", 14)
    other_variant(m, he, "var_other_hs", "Other", "OtherMessage", "hs_type")
    mm.rust_root(body.output())
    m.connect(msgs.output(), o.field("messages"))


def _delimited_string(m, scope, id_, delimiter):
    b = scope.serial().delimited_bytes(f"{id_}_bytes", delimiter)
    return scope.string_utf8(id_, b.output()).output()


def header_lines(m, scope, id_, presented=True):
    """HTTP header lines up to and including the blank line ending them, as a list of `Header`: the first byte of a
    line is read as the enum tag (`\\r` for the blank line) and, for a header, put back onto the front of the name.
    The node functions are `header_name_read/write`, `header_value_read/write`, the mirror's `<name>_line_is_end`
    and, when `presented`, `<name>_headers_read/write` presenting the lines as just the headers (else the lines are
    the output, the end line last: http/proto.py's on the llvm target)."""
    lines, el = scope.serial().array_until(f"{id_}_lines")
    first = uint(m, el, f"{id_}_first", 1)
    en = el.serial().enum_(f"{id_}_line", "HeaderLine")
    m.connect(first, en.tag())
    el.rust_root(en.output())
    v = en.variant(f"{id_}_var_end", "End", ord("\r"))
    v.const_(f"{id_}_end_lf", v.serial().fixed_range(f"{id_}_end_lf_bytes", 1).port(), b"\n")
    eo = v.object(f"{id_}_end_obj", "EndOfHeaders")
    v.rust_root(eo.output())
    v, tag = en.default(f"{id_}_var_field", "Field")
    ho = v.object(f"{id_}_header_obj", "Header")
    v.rust_root(ho.output())
    rest = v.serial().delimited_bytes(f"{id_}_name_rest", b":")
    name = v.custom(f"{id_}_name", "String", "header_name_read", "header_name_write")
    m.connect(tag.output(), name.input("first"))
    m.connect(rest.output(), name.input("rest"))
    m.connect(name.output(), ho.field("name"))
    raw_value = v.serial().delimited_bytes(f"{id_}_value_raw", b"\r\n")
    value = v.custom(f"{id_}_value", "String", "header_value_read", "header_value_write")
    m.connect(raw_value.output(), value.input("raw"))
    m.connect(value.output(), ho.field("value"))
    is_end = el.derive(f"{id_}_is_end", "bool", f"{m.name}_line_is_end")
    m.connect(en.output(), is_end.input("line"))
    m.connect(is_end.output(), lines.stop())
    if not presented:
        return lines.output()
    # the lines presented as just the headers
    headers = scope.custom(id_, "Vec<Header>", f"{m.name}_headers_read", f"{m.name}_headers_write")
    m.connect(lines.output(), headers.input("lines"))
    return headers.output()


def _http_body(m, scope, headers, request):
    """The message body framed per RFC 9112: chunked if Transfer-Encoding says so, else Content-Length bytes, else
    (responses) to the end or (requests) nothing; the framing is derived from the headers."""
    mode = scope.derive("body_mode", "u8", f"{m.name}_body_mode")
    m.connect(headers, mode.input("headers"))
    en = scope.serial().enum_("body", "Body")
    m.connect(mode.output(), en.tag())
    if request:
        en.variant_unit("None", 0)
    else:
        v = en.variant("var_until_close", "UntilClose", 0)
        v.rust_root(v.serial().remaining_bytes("close_body").output())
    v = en.variant("var_length", "Length", 1)
    ln = v.derive("content_length", "u64", f"{m.name}_content_length")
    m.connect(headers, ln.input("headers"))
    body = v.serial().dynamic_bytes("length_body")
    m.connect(ln.output(), body.len())
    v.rust_root(body.output())
    v, co = struct_variant(en, "var_chunked", "Chunked", 2)
    chunks, c = v.serial().array_until("chunks")
    size_line = c.serial().delimited_bytes("chunk_size_line", b"\r\n")
    size = c.custom("chunk_size", "u64", "chunk_size_read", "chunk_size_write")
    m.connect(size_line.output(), size.input("line"))
    # RFC 9112: data and its CRLF follow only non-zero sizes; the last chunk is just "0" CRLF, then the trailers
    has_data = c.derive("chunk_has_data", "bool", "chunk_has_data")
    m.connect(size.output(), has_data.input("size"))
    data, ds = c.serial().option("chunk")
    m.connect(has_data.output(), data.present())
    b = ds.serial().dynamic_bytes("chunk_data")
    m.connect(size.output(), b.len())
    ds.const_("chunk_crlf", ds.serial().fixed_range("chunk_crlf_bytes", 2).port(), b"\r\n")
    ds.rust_root(b.output())
    c.rust_root(data.output())
    # when writing, the size comes from the data (zero for the terminator)
    size_of = c.computed("chunk_size_of", "chunk_size_of_check", "chunk_size_of_compute")
    m.connect(data.output(), size_of.context("chunk"))
    m.connect(size.output(), size_of.input("size"))
    last = c.derive("chunk_last", "bool", "chunk_last")
    m.connect(size.output(), last.input("size"))
    m.connect(last.output(), chunks.stop())
    # the terminating chunk is framing, not data
    data_chunks = v.custom("data_chunks", "Vec<Vec<u8>>", "data_chunks_read", "data_chunks_write")
    m.connect(chunks.output(), data_chunks.input("chunks"))
    m.connect(data_chunks.output(), co.field("chunks"))
    m.connect(header_lines(m, v, "trailers"), co.field("trailers"))
    return en.output()


def http_request(m):
    """An HTTP/1.x request."""
    scope = m.scope("root")
    o = scope.object("req", "Request")
    scope.rust_root(o.output())
    m.connect(_delimited_string(m, scope, "method", b" "), o.field("method"))
    m.connect(_delimited_string(m, scope, "target", b" "), o.field("target"))
    m.connect(_delimited_string(m, scope, "version", b"\r\n"), o.field("version"))
    headers = header_lines(m, scope, "headers")
    m.connect(headers, o.field("headers"))
    m.connect(_http_body(m, scope, headers, True), o.field("body"))


def http_response(m):
    """An HTTP/1.x response."""
    scope = m.scope("root")
    o = scope.object("resp", "Response")
    scope.rust_root(o.output())
    m.connect(_delimited_string(m, scope, "version", b" "), o.field("version"))
    status_raw = scope.serial().delimited_bytes("status_raw", b" ")
    status = scope.custom("status", "u16", "status_read", "status_write")
    m.connect(status_raw.output(), status.input("raw"))
    m.connect(status.output(), o.field("status"))
    m.connect(_delimited_string(m, scope, "reason", b"\r\n"), o.field("reason"))
    headers = header_lines(m, scope, "headers")
    m.connect(headers, o.field("headers"))
    m.connect(_http_body(m, scope, headers, False), o.field("body"))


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
