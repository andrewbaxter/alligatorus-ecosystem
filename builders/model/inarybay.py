"""inarybay.atz: binary format schemas, a port of the Rust crate inarybay (andrewbaxter/inarybay, ca871bd): a schema
is a graph of reversible processing nodes between the serial side (bytes read or written in order) and the data
side (values of a themodel.atz model); a target generator (inarybay-<target>.atz) makes the reader and the writer of
each top-level scope from it. This module is the schema alone: pure metadata on the dynamic target.

Nodes live in scopes. `schema(())` makes a schema; `scope({schema, id, prefix, read, write})` a top-level scope
of it (a reader and/or a writer is generated for it, named by `prefix`). In a scope `s` (every id is unique in its
scope and in the scopes it can see; an id names the node in errors):
- `fixed_range({scope, id, bytes})` -> range: a run of `bytes` bytes read or written next; `subrange({scope,
  range, bytes, bits})` -> range takes the next `bytes` bytes and `bits` bits of a range (`bits` under 8), so a
  byte can hold several bit fields;
- `int({scope, id, range, big, signed})` -> node: the range as an integer (`big`: big-endian), of the narrowest
  width of 8, 16, 32 or 64 bits holding it; a range of 0 bytes and up to 8 bits is a bit field, else whole bytes;
  `bytes({scope, id, range})` -> node: the range as a fixed byte sequence; both use the range up;
- `align({scope, id, shift, alignment})`: the next read or write happens at a multiple of `alignment` from the
  scope's start, `shift` added to the offset first;
- `dynamic_bytes({scope, id, len})` -> node: bytes whose count is the earlier int node `len`;
  `delimited_bytes({scope, id, delimiter})` -> node: bytes up to the delimiter (a list of bytes, consumed);
  `remaining_bytes({scope, id})` -> node: everything to the end;
- `dynamic_array({scope, id, len})` -> {node, scope}: `len` elements, each read or written by the nested scope
  (give it a root); nodes of a nested array scope may not depend on the scopes around it;
- `bool({scope, id, serial})` over an int node (0 is false, true writes 1); `float({scope, id, range, big})` over 4
  or 8 bytes (IEEE 754); `string_utf8({scope, id, serial})` over a bytes node;
- `const_int({scope, id, serial, value})` and `const_bytes({scope, id, serial, value})`: the serial node must read
  `value` (an error otherwise) and writes it; the value is not part of the data;
- `custom({scope, id, type, serials, read, write})` -> node: a value of the themodel ref `type` made by the function
  `read` from the serial nodes' values (one argument, or a tuple of them in order) and taken apart by `write` (the
  value to the serial values, one or a tuple), both plain functions of the target;
- `object({scope, id, type})` -> node: a struct of the model (`type` its handle); `field({obj, field, serial})` gives
  one of its fields (a field handle) the node `serial`'s value (whose ref must be the field's);
- `enum_({scope, id, tag, type})` -> node: a union of the model read by the earlier node `tag`;
  `variant({enum_, id, variant, tag_value})` -> scope: the variant (a variant handle) chosen by the tag value (an
  integer), its payload the nested scope's root (a variant without a payload takes a scope with no root);
  `default({enum_, id, variant})` -> {scope, tag}: the variant taken for any other tag, `tag` a node of the tag's
  value for the nested scope to consume (so it is written back);
- `root({scope, node})`: the scope's data-side root: what the reader yields and the writer takes.

Reading is a traversal from the data root over read dependencies, writing one from the serial root over write
dependencies (each node's code once, dependencies first), as the Rust crate does; a node of an enum variant's
scope may depend on nodes of the scopes around the enum, which the generators read before the enum and write
after it. Misuse (a used-up range, an id taken, a scope without a root, a dependency from an array's scope on an
outer one) is a programming error of the schema's author and panics, as the crate's build script does.

`node_ref(node)` -> option(ref) is a node's data type (none for the serial-only nodes); `schema_text(schema)` a
description of the schema, one line per scope and one indented line per node.
"""

from ..eco_mb import p
from ..target_mb import body, ret_m
from . import themodel

FILE = "inarybay.atz"

ENDIAN_BIG = True

# The node kinds: tag -> payload record fields (name, type builder). A `node` type is `node_r`, `nodes` a list of
# them, `scope` the scope record, `onode` an option of a node, `ref` a themodel ref, `handle`/`field`/`variant`
# themodel handles, `value` a function value, `int`/`long`/`bool`/`str` primitives, `ubytes` a byte list.
KINDS = {
    "serial": [("segments", "nodes"), ("sub_segments", "nodes"), ("lifted_serial_deps", "nodes")],
    "segment": [("serial_root", "node"), ("serial_before", "onode"), ("rust", "onode")],
    "align": [("serial_before", "onode"), ("serial", "node"), ("shift", "int"), ("alignment", "int")],
    "fixed_range": [("serial_before", "onode"), ("serial", "node"), ("len_bytes", "int"), ("rust", "nodes")],
    "fixed_bytes": [("serial", "node"), ("redirect", "onode"), ("start", "int"), ("len", "int"), ("rust", "onode")],
    "int": [
        ("serial", "node"),
        ("redirect", "onode"),
        ("start_bytes", "int"),
        ("start_bits", "int"),
        ("len_bytes", "int"),
        ("len_bits", "int"),
        ("signed", "bool"),
        ("big", "bool"),
        ("bits", "int"),
        ("rust", "onode"),
    ],
    "dynamic_bytes": [
        ("serial_before", "onode"),
        ("serial", "node"),
        ("len", "node"),
        ("len_redirect", "onode"),
        ("rust", "onode"),
    ],
    "delimited_bytes": [("serial_before", "onode"), ("serial", "node"), ("delimiter", "ubytes"), ("rust", "onode")],
    "remaining_bytes": [("serial_before", "onode"), ("serial", "node"), ("rust", "onode")],
    "dynamic_array": [
        ("serial_before", "onode"),
        ("serial", "node"),
        ("len", "node"),
        ("len_redirect", "onode"),
        ("element", "scope"),
        ("rust", "onode"),
    ],
    "enum_": [
        ("serial_before", "onode"),
        ("serial", "node"),
        ("tag", "node"),
        ("tag_redirect", "onode"),
        ("type", "handle"),
        ("variants", "variants"),
        ("default", "odefault"),
        ("rust", "onode"),
        ("external_deps", "nodes"),
    ],
    "enum_dummy": [("rust", "onode"), ("signed", "bool"), ("bits", "int")],
    "const_int": [("serial", "node"), ("redirect", "onode"), ("expect", "long")],
    "const_bytes": [("serial", "node"), ("redirect", "onode"), ("expect", "ubytes")],
    "custom": [
        ("serials", "nodes"),
        ("redirects", "onodes"),
        ("type", "ref"),
        ("read", "value"),
        ("write", "value"),
        ("rust", "onode"),
    ],
    "obj": [("type", "handle"), ("fields", "nodes")],
    "obj_field": [("serial", "node"), ("redirect", "onode"), ("obj", "node"), ("field", "field")],
    "bool_": [("serial", "node"), ("redirect", "onode"), ("rust", "onode")],
    "float_": [("serial", "node"), ("redirect", "onode"), ("bits", "int"), ("big", "bool"), ("rust", "onode")],
    "string_utf8": [("serial", "node"), ("redirect", "onode"), ("rust", "onode")],
}

# Kinds whose payload has a single `rust` consumer (`set_rust` stores it, refusing a second).
SINGLE_RUST = [
    "segment",
    "fixed_bytes",
    "int",
    "dynamic_bytes",
    "delimited_bytes",
    "remaining_bytes",
    "dynamic_array",
    "enum_",
    "enum_dummy",
    "custom",
    "bool_",
    "float_",
    "string_utf8",
]


def _str(e):
    return e.mb.types_string()


def _int(e):
    return e.mb.types_int()


def _long(e):
    return e.mb.types_long()


def _bool(e):
    return e.mb.types_bool()


def _ubytes_t(e):
    return e.list_type(e.mb.builtin("types", "ubyte"))


def _unique_t(e):
    return e.mb.types_unique()


def _uniq(e):
    return e.call(e.eval_builtin("fresh_unique"), e.tup())


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("inarybay: "), *parts))


def _true(e):
    return e.mb.as_(e.b(True), _bool(e))


def _false(e):
    return e.mb.as_(e.b(False), _bool(e))


def _method(e, out, obj, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def _rt(e, name):
    """A record type, in a body."""
    return e.lower(e.fld(e.v(name + "_r"), "type"))


def _mk(e, name, *fields):
    """A record value of the declared record `name`, in a body."""
    return e.mb.as_(e.rec(*fields), _rt(e, name))


def _opt_t(e, name):
    return e.call(e.mb.types_option(), _rt(e, name))


def _some(e, name, value):
    return e.call_m(_opt_t(e, name), "some", value)


def _none(e, name):
    return e.call_m(_opt_t(e, name), "none", e.tup())


def _list_t(e, name):
    return e.list_type(_rt(e, name))


def _new_list(e, name, *elems):
    return e.call_m(_list_t(e, name), "new", e.tup(*elems))


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _kind(e, tag, *fields):
    """A node kind value of the variant `tag` over its payload record, in a body."""
    return e.mb.as_(e.call(e.lower(e.v("kv_" + tag)), _mk(e, "k_" + tag, *fields)), e.lower(e.v("kind_t")))


# --- the declared records ---


def _field_type(e, spec, lowered):
    """The type of a payload field by its spec, at the module level (`lowered` False) or in a body."""
    lo = e.lower if lowered else (lambda x: x)

    def r(name):
        return lo(e.fld(e.v(name + "_r"), "type"))

    if spec == "node":
        return r("node")
    if spec == "onode":
        return e.call(e.mb.types_option(), r("node"))
    if spec == "nodes":
        return e.list_type(r("node"))
    if spec == "onodes":
        return e.list_type(e.call(e.mb.types_option(), r("node")))
    if spec == "scope":
        return r("scope")
    if spec == "variants":
        return e.list_type(r("variant"))
    if spec == "odefault":
        return e.call(e.mb.types_option(), r("default"))
    if spec == "ref":
        return lo(_tm(e, "ref", "type"))
    if spec == "handle":
        return lo(_tm(e, "handle", "type"))
    if spec == "field":
        return lo(_tm(e, "field", "type"))
    if spec == "value":
        return e.mb.eval_value()
    if spec == "int":
        return _int(e)
    if spec == "long":
        return _long(e)
    if spec == "bool":
        return _bool(e)
    if spec == "str":
        return _str(e)
    if spec == "ubytes":
        return _ubytes_t(e)
    raise ValueError(spec)


def _records(e, top):
    """Declares every record (so any may name any), then gives them their fields."""
    names = ["schema", "config", "scope", "escape", "node", "range", "alloc", "variant", "default"] + [
        "k_" + tag for tag in KINDS
    ]
    for name in names:
        top.append(e.let(name + "_r", e.call_m(e.v("d"), "record", e.s("inarybay " + name))))
    top.append(e.let("kind_u", e.call_m0(e.v("d"), "union")))
    top.append(e.let("kind_t", e.fld(e.v("kind_u"), "type")))
    top.append(e.let("alloc_u", e.call_m0(e.v("d"), "union")))
    top.append(e.let("alloc_t", e.fld(e.v("alloc_u"), "type")))

    def impl(name, *fields):
        top.append(e.call_m(e.v(name + "_r"), "impl", e.rec(*fields)))

    def r(name):
        return e.fld(e.v(name + "_r"), "type")

    def opt(name):
        return e.call(e.mb.types_option(), r(name))

    def lst(name):
        return e.list_type(r(name))

    impl(
        "schema", p("uid", _unique_t(e)), p("scopes", lst("scope")), p("objects", lst("node")), p("enums", lst("node"))
    )
    impl("config", p("prefix", _str(e)), p("read", _bool(e)), p("write", _bool(e)))
    impl(
        "scope",
        p("id", _str(e)),
        p("uid", _unique_t(e)),
        p("schema", r("schema")),
        p("config", opt("config")),
        p("serial_root", opt("node")),
        p("root", opt("node")),
        p("extra_roots", lst("node")),
        p("serial_extra_roots", lst("node")),
        p("escape", opt("escape")),
        p("has_external_deps", _bool(e)),
        p("level_ids", e.list_type(_str(e))),
        p("nodes", lst("node")),
    )
    impl("escape", p("enum_", r("node")), p("variant", _str(e)), p("parent", r("scope")))
    impl("node", p("id", _str(e)), p("uid", _unique_t(e)), p("scope", r("scope")), p("kind", e.v("kind_t")))
    # a range: its fixed-range node and its allocation cell (shared by the subranges taken of it)
    impl("range", p("serial", r("node")), p("alloc", r("alloc")))
    impl("alloc", p("state", e.v("alloc_t")))
    impl("variant", p("variant", _tm(e, "variant", "type")), p("tag_value", _long(e)), p("element", r("scope")))
    impl("default", p("variant", _tm(e, "variant", "type")), p("tag", r("node")), p("element", r("scope")))
    for tag, fields in KINDS.items():
        impl("k_" + tag, *[p(name, _field_type(e, spec, False)) for name, spec in fields])
        top.append(
            e.let(
                "kv_" + tag,
                e.call_m(e.v("kind_u"), "variant", e.rec(p("tag", e.s(tag)), p("type_ref", r("k_" + tag)))),
            )
        )
    # the allocation states: unset (start, avail), local to a scope, or split by an enum's variants
    bv = [p("start_bytes", _int(e)), p("start_bits", _int(e)), p("avail_bytes", _int(e)), p("avail_bits", _int(e))]
    for tag, fields in [
        ("unset", bv),
        ("local", [p("scope_uid", _unique_t(e))] + bv),
        ("enum_", [p("enum_name", _str(e)), p("variants", e.map_type(_str(e), r("alloc")))] + bv),
    ]:
        top.append(e.let("a_" + tag + "_r", e.call_m(e.v("d"), "record", e.s("inarybay alloc " + tag))))
        impl("a_" + tag, *fields)
        top.append(
            e.let(
                "av_" + tag,
                e.call_m(e.v("alloc_u"), "variant", e.rec(p("tag", e.s(tag)), p("type_ref", r("a_" + tag)))),
            )
        )


# --- functions ---


def _func(e, out, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.func_impl(e.v(name + "_b"), arg_type, ret_type, e.option_type_none(), e.stage(body_)))


def _fn(e, name):
    return e.lower(e.fld(e.v(name + "_b"), "func"))


def _call(e, name, *args):
    return e.call(_fn(e, name), args[0] if len(args) == 1 else e.tup(*args))


def _arg(e, *fields):
    return e.fld(e.v("arg"), *fields)


def _unwrap(e, opt, what):
    """The value of the option `opt`; none panics with `what` (an invariant of the graph)."""
    return e.match_of(opt, "__o", None, p("some", e.v("__o")), p("none", _panic(e, e.s(what))))


def _node(e, id_, scope, kind):
    """A node record of `kind` in `scope`."""
    return _mk(e, "node", p("id", id_), p("uid", _uniq(e)), p("scope", scope), p("kind", kind))


def _same(e, a_, b_):
    """Whether two nodes are the same (by uid)."""
    return e.eq(e.fld(a_, "uid"), e.fld(b_, "uid"))


def _match_kind(e, node, bind, fallback, *cases):
    return e.match_of(e.fld(node, "kind"), bind, fallback, *cases)


def _set_rust(e, top):
    """`set_rust((serial, rust))`: the data-side node consuming a serial node; a serial node with one consumer refuses
    a second, a fixed range collects them."""
    cases = []
    for tag in SINGLE_RUST:
        cases.append(
            p(
                tag,
                e.seq(
                    e.match_of(
                        e.fld(e.v("__k"), "rust"),
                        "__r",
                        None,
                        p(
                            "some",
                            e.if_only(
                                e.not_(_same(e, e.v("__r"), e.mb.field(e.v("arg"), e.n(1)))),
                                _panic(
                                    e,
                                    e.s("the serial end of "),
                                    e.fld(e.mb.field(e.v("arg"), e.n(0)), "id"),
                                    e.s(" is already connected to "),
                                    e.fld(e.v("__r"), "id"),
                                ),
                            ),
                        ),
                        p("none", e.seq()),
                    ),
                    e.mb.set(e.fld(e.v("__k"), "rust"), _some(e, "node", e.mb.field(e.v("arg"), e.n(1)))),
                ),
            )
        )
    cases.append(p("fixed_range", e.push(e.fld(e.v("__k"), "rust"), e.mb.field(e.v("arg"), e.n(1)))))
    # the enum dummy's scope then has an external dependency (as the crate marks it)
    dummy_index = SINGLE_RUST.index("enum_dummy")
    cases[dummy_index] = p(
        "enum_dummy",
        e.seq(
            cases[dummy_index][1],
            e.mb.set(e.fld(e.mb.field(e.v("arg"), e.n(0)), "scope", "has_external_deps"), _true(e)),
        ),
    )
    _func(
        e,
        top,
        "set_rust",
        e.tup(t_node(e), t_node(e)),
        None,
        _match_kind(
            e,
            e.mb.field(e.v("arg"), e.n(0)),
            "__k",
            _panic(e, e.s("node "), e.fld(e.mb.field(e.v("arg"), e.n(0)), "id"), e.s(" has no data side")),
            *cases,
        ),
    )


def t_node(e):
    return e.fld(e.v("node_r"), "type")


def t_scope(e):
    return e.fld(e.v("scope_r"), "type")


def t_range(e):
    return e.fld(e.v("range_r"), "type")


def t_list(e, name):
    """A list of the declared record `name`, at the module level (a signature)."""
    return e.list_type(e.fld(e.v(name + "_r"), "type"))


def _bvec_fns(e, top):
    """Byte-and-bit lengths as (bytes, bits) tuples of ints: `bv_add`, `bv_sub`, `bv_gt` (as the crate's BVec)."""
    a0 = e.mb.field(e.mb.field(e.v("arg"), e.n(0)), e.n(0))
    a1 = e.mb.field(e.mb.field(e.v("arg"), e.n(0)), e.n(1))
    b0 = e.mb.field(e.mb.field(e.v("arg"), e.n(1)), e.n(0))
    b1 = e.mb.field(e.mb.field(e.v("arg"), e.n(1)), e.n(1))
    pair = e.tup(_int(e), _int(e))
    _func(
        e,
        top,
        "bv_add",
        e.tup(pair, pair),
        pair,
        e.seq(
            e.let("__bits", e.mb.operator_add(a1, b1)),
            e.ret(
                e.tup(
                    e.mb.operator_add(e.mb.operator_add(a0, b0), e.mb.operator_div(e.v("__bits"), e.int_of(8))),
                    e.mb.operator_mod(e.v("__bits"), e.int_of(8)),
                )
            ),
        ),
    )
    _func(
        e,
        top,
        "bv_sub",
        e.tup(pair, pair),
        pair,
        e.seq(
            e.let("__avail_bits", a1),
            e.let("__avail_bytes", a0),
            e.let("__bits", b1),
            e.if_only(
                e.mb.operator_gt(e.v("__bits"), e.v("__avail_bits")),
                e.seq(
                    e.mb.set(e.v("__avail_bytes"), e.mb.operator_sub(e.v("__avail_bytes"), e.int_of(1))),
                    e.mb.set(e.v("__bits"), e.mb.operator_sub(e.v("__bits"), e.v("__avail_bits"))),
                    e.mb.set(e.v("__avail_bits"), e.int_of(8)),
                ),
            ),
            e.ret(
                e.tup(
                    e.mb.operator_sub(e.v("__avail_bytes"), b0),
                    e.mb.operator_sub(e.v("__avail_bits"), e.v("__bits")),
                )
            ),
        ),
    )
    _func(
        e,
        top,
        "bv_gt",
        e.tup(pair, pair),
        _bool(e),
        e.seq(
            e.ret(
                e.if_else(
                    e.mb.operator_gt(a0, b0),
                    _true(e),
                    e.if_else(e.eq(a0, b0), e.mb.operator_gt(a1, b1), _false(e)),
                )
            )
        ),
    )


def _scope_fns(e, top):
    """`take_id`, `seg`, `ancestry`, `lift_connect`, `range_take`: the scope machinery."""
    # take_id((scope, id)): the id is new in the scope and every scope it escapes to
    _func(
        e,
        top,
        "take_id",
        e.tup(t_scope(e), _str(e)),
        None,
        e.seq(
            e.let("__at", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__id", e.mb.field(e.v("arg"), e.n(1))),
            e.mb.labeled(
                "__up",
                e.mb.loop(
                    e.seq(
                        e.foreach(
                            e.fld(e.v("__at"), "level_ids"),
                            "__x",
                            e.if_only(
                                e.eq(e.v("__x"), e.v("__id")),
                                _panic(
                                    e,
                                    e.s("the id "),
                                    e.v("__id"),
                                    e.s(" is already used in scope "),
                                    e.fld(e.v("__at"), "id"),
                                ),
                            ),
                        ),
                        e.match_of(
                            e.fld(e.v("__at"), "escape"),
                            "__esc",
                            None,
                            p("some", e.mb.set(e.v("__at"), e.fld(e.v("__esc"), "parent"))),
                            p("none", e.mb.return_label("__up")),
                        ),
                    )
                ),
            ),
            e.push(e.fld(e.mb.field(e.v("arg"), e.n(0)), "level_ids"), e.v("__id")),
        ),
    )
    # seg((scope, id)): a new serial segment node, after the scope's last
    _func(
        e,
        top,
        "seg",
        e.tup(t_scope(e), _str(e)),
        t_node(e),
        e.seq(
            e.let("__s", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__id", e.cat(e.mb.field(e.v("arg"), e.n(1)), e.s("__serial_seg"))),
            _call(e, "take_id", e.v("__s"), e.v("__id")),
            e.let("__root", _sroot(e, e.v("__s"))),
            e.let("__segs", _serial_field(e, e.v("__root"), "segments")),
            e.let(
                "__before",
                e.if_else(
                    e.eq(e.fld(e.v("__segs"), "len"), e.int_of(0)),
                    _none(e, "node"),
                    _some(
                        e,
                        "node",
                        e.call_m(e.v("__segs"), "get", e.mb.operator_sub(e.fld(e.v("__segs"), "len"), e.int_of(1))),
                    ),
                ),
            ),
            e.let(
                "__n",
                _node(
                    e,
                    e.v("__id"),
                    e.v("__s"),
                    _kind(
                        e,
                        "segment",
                        p("serial_root", e.v("__root")),
                        p("serial_before", e.v("__before")),
                        p("rust", _none(e, "node")),
                    ),
                ),
            ),
            e.push(e.v("__segs"), e.v("__n")),
            e.push(e.fld(e.v("__s"), "nodes"), e.v("__n")),
            e.ret(e.v("__n")),
        ),
    )
    # last_sub(scope): the scope's last sub segment, an option
    _func(
        e,
        top,
        "last_sub",
        t_scope(e),
        e.call(e.mb.types_option(), t_node(e)),
        e.seq(
            e.let("__subs", _serial_field(e, _sroot(e, e.v("arg")), "sub_segments")),
            e.ret(
                e.if_else(
                    e.eq(e.fld(e.v("__subs"), "len"), e.int_of(0)),
                    _none(e, "node"),
                    _some(
                        e,
                        "node",
                        e.call_m(e.v("__subs"), "get", e.mb.operator_sub(e.fld(e.v("__subs"), "len"), e.int_of(1))),
                    ),
                )
            ),
        ),
    )
    # ancestry((scope, serial)): the enum escapes from `scope` up to the serial node's scope, outermost first
    _func(
        e,
        top,
        "ancestry",
        e.tup(t_scope(e), t_node(e)),
        t_list(e, "escape"),
        e.seq(
            e.let("__out", _new_list(e, "escape")),
            e.let("__at", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__target", e.fld(e.mb.field(e.v("arg"), e.n(1)), "scope", "uid")),
            e.mb.labeled(
                "__up",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.eq(e.fld(e.v("__at"), "uid"), e.v("__target")), e.mb.return_label("__up")),
                        e.match_of(
                            e.fld(e.v("__at"), "escape"),
                            "__esc",
                            None,
                            p(
                                "some",
                                e.seq(
                                    e.push(e.v("__out"), e.v("__esc")),
                                    e.mb.set(e.v("__at"), e.fld(e.v("__esc"), "parent")),
                                ),
                            ),
                            p(
                                "none",
                                _panic(
                                    e,
                                    e.s("the serial dependency "),
                                    e.fld(e.mb.field(e.v("arg"), e.n(1)), "id"),
                                    e.s(
                                        " is not of any containing scope; an array's scope cannot depend on the scopes around it"
                                    ),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            # outermost first
            e.let("__rev", _new_list(e, "escape")),
            e.let("__i", e.fld(e.v("__out"), "len")),
            e.mb.labeled(
                "__r",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.eq(e.v("__i"), e.int_of(0)), e.mb.return_label("__r")),
                        e.mb.set(e.v("__i"), e.mb.operator_sub(e.v("__i"), e.int_of(1))),
                        e.push(e.v("__rev"), e.call_m(e.v("__out"), "get", e.v("__i"))),
                    )
                ),
            ),
            e.ret(e.v("__rev")),
        ),
    )
    # lift_connect((scope, ancestry, serial, rust)) -> option(node): connects the data node `rust` to its serial
    # dependency `serial`, through the enum levels between them (the crate's lift_connect: the enum reads the
    # serial node as an external dependency, the levels' serial roots lift it); yields the redirect for `rust`'s
    # dependency resolution (none when the scopes are the same)
    _func(
        e,
        top,
        "lift_connect",
        e.tup(t_scope(e), t_list(e, "escape"), t_node(e), t_node(e)),
        e.call(e.mb.types_option(), t_node(e)),
        body(
            e,
            e.let("__scope", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__anc", e.mb.field(e.v("arg"), e.n(1))),
            e.let("__serial", e.mb.field(e.v("arg"), e.n(2))),
            e.let("__rust", e.mb.field(e.v("arg"), e.n(3))),
            e.if_only(
                e.eq(e.fld(e.v("__anc"), "len"), e.int_of(0)),
                e.seq(_call(e, "set_rust", e.v("__serial"), e.v("__rust")), ret_m(e, _none(e, "node"))),
            ),
            e.let("__i", e.int_of(0)),
            e.foreach(
                e.v("__anc"),
                "__lvl",
                e.seq(
                    e.let("__en", e.fld(e.v("__lvl"), "enum_")),
                    e.if_else(
                        e.eq(e.v("__i"), e.int_of(0)),
                        e.seq(
                            # 1A, 1B: the outermost enum reads the serial node
                            _call(e, "set_rust", e.v("__serial"), e.v("__en")),
                            e.push(_enum_field(e, e.v("__en"), "external_deps"), e.v("__serial")),
                        ),
                        e.seq(
                            # 2A, 2B, 4: the level's serial root lifts the enum, the enum depends on that root
                            e.let("__lroot", _sroot(e, e.fld(e.v("__lvl"), "parent"))),
                            e.push(_serial_field(e, e.v("__lroot"), "lifted_serial_deps"), e.v("__en")),
                            e.push(_enum_field(e, e.v("__en"), "external_deps"), e.v("__lroot")),
                            e.mb.set(e.fld(e.v("__lvl"), "parent", "has_external_deps"), _true(e)),
                        ),
                    ),
                    e.incr(e.v("__i")),
                ),
            ),
            # 4, 3A
            e.mb.set(e.fld(e.v("__rust"), "scope", "has_external_deps"), _true(e)),
            e.push(_serial_field(e, _sroot(e, e.v("__scope")), "lifted_serial_deps"), e.v("__rust")),
            # 3B: the redirect
            ret_m(e, _some(e, "node", _sroot(e, e.v("__scope")))),
        ),
    )
    _range_take(e, top)


def _sroot(e, scope):
    """The scope's serial root node."""
    return _unwrap(e, e.fld(scope, "serial_root"), "a scope without a serial root")


def _serial_field(e, node, field):
    """A field of a serial root node's payload."""
    return e.fld(_match_kind(e, node, "__sk", _panic(e, e.s("not a serial root")), p("serial", e.v("__sk"))), field)


def _enum_field(e, node, field):
    return e.fld(_match_kind(e, node, "__ek", _panic(e, e.s("not an enum")), p("enum_", e.v("__ek"))), field)


def _range_take(e, top):
    """`range_take((scope, range, ancestry, using))` -> (start_bytes, start_bits, avail_bytes, avail_bits): takes
    part of a range for the scope: with `using` (bytes, bits) some, a subrange of that length (the start moves on,
    the range must hold it); with none, all that is left (the range is used up). The allocation is traced through
    the enum levels between the range's scope and this one: a level unset becomes an enum allocation split by
    variant (each variant starting from the same template), a level owned by another scope or enum is an error, as
    the crate's modify_range."""
    pair = e.tup(_int(e), _int(e))
    quad = e.tup(_int(e), _int(e), _int(e), _int(e))

    def bv(prefix):
        return e.tup(e.fld(e.v("__a"), prefix + "_bytes"), e.fld(e.v("__a"), prefix + "_bits"))

    def set_state(level, value):
        return e.mb.set(e.fld(level, "state"), e.mb.as_(value, e.lower(e.v("alloc_t"))))

    def unset_of(start, avail):
        return e.call(
            e.lower(e.v("av_unset")),
            _mk(
                e,
                "a_unset",
                p("start_bytes", e.mb.field(start, e.n(0))),
                p("start_bits", e.mb.field(start, e.n(1))),
                p("avail_bytes", e.mb.field(avail, e.n(0))),
                p("avail_bits", e.mb.field(avail, e.n(1))),
            ),
        )

    def take(level_state_bind, start, avail):
        """The statements of the final level: take from (start, avail), store the rest as local. The lengths are
        kept as separate ints (a tuple local is not assignable)."""
        sb, si, ab, ai = e.v("__sb"), e.v("__si"), e.v("__ab"), e.v("__ai")

        def assign(pair_expr, b_, i_):
            return e.seq(
                e.let("__t", pair_expr),
                e.mb.set(b_, e.mb.field(e.v("__t"), e.n(0))),
                e.mb.set(i_, e.mb.field(e.v("__t"), e.n(1))),
            )

        return e.seq(
            e.let("__sb", e.mb.field(start, e.n(0))),
            e.let("__si", e.mb.field(start, e.n(1))),
            e.let("__ab", e.mb.field(avail, e.n(0))),
            e.let("__ai", e.mb.field(avail, e.n(1))),
            e.let("__ob", e.int_of(0)),
            e.let("__oi", e.int_of(0)),
            e.match_of(
                e.mb.field(e.v("arg"), e.n(3)),
                "__using",
                None,
                p(
                    "some",
                    e.seq(
                        e.if_only(
                            _call(e, "bv_gt", e.v("__using"), e.tup(ab, ai)),
                            _panic(e, e.s("the range has less available than the subrange consumes")),
                        ),
                        e.mb.set(e.v("__ob"), e.mb.field(e.v("__using"), e.n(0))),
                        e.mb.set(e.v("__oi"), e.mb.field(e.v("__using"), e.n(1))),
                        e.let("__out", e.tup(sb, si, e.v("__ob"), e.v("__oi"))),
                        assign(_call(e, "bv_add", e.tup(sb, si), e.v("__using")), sb, si),
                        assign(_call(e, "bv_sub", e.tup(ab, ai), e.v("__using")), ab, ai),
                        e.mb.set(e.v("__ob"), e.mb.field(e.v("__out"), e.n(0))),
                    ),
                ),
                p(
                    "none",
                    e.seq(
                        e.if_only(
                            e.if_else(e.eq(ab, e.int_of(0)), e.eq(ai, e.int_of(0)), _false(e)),
                            _panic(e, e.s("the range has no space available")),
                        ),
                        e.mb.set(e.v("__ob"), ab),
                        e.mb.set(e.v("__oi"), ai),
                        e.mb.set(ab, e.int_of(0)),
                        e.mb.set(ai, e.int_of(0)),
                    ),
                ),
            ),
            set_state(
                e.v(level_state_bind),
                e.call(
                    e.lower(e.v("av_local")),
                    _mk(
                        e,
                        "a_local",
                        p("scope_uid", e.fld(e.mb.field(e.v("arg"), e.n(0)), "uid")),
                        p("start_bytes", sb),
                        p("start_bits", si),
                        p("avail_bytes", ab),
                        p("avail_bits", ai),
                    ),
                ),
            ),
            ret_m(e, e.tup(e.mb.field(start, e.n(0)), e.mb.field(start, e.n(1)), e.v("__ob"), e.v("__oi"))),
        )

    _func(
        e,
        top,
        "range_take",
        e.tup(t_scope(e), t_range(e), t_list(e, "escape"), e.call(e.mb.types_option(), pair)),
        quad,
        body(
            e,
            e.let("__level", e.fld(e.mb.field(e.v("arg"), e.n(1)), "alloc")),
            e.foreach(
                e.mb.field(e.v("arg"), e.n(2)),
                "__lvl",
                e.seq(
                    e.let("__ename", e.call_m0(_enum_field(e, e.fld(e.v("__lvl"), "enum_"), "type"), "name")),
                    e.let("__vname", e.fld(e.v("__lvl"), "variant")),
                    e.match_of(
                        e.fld(e.v("__level"), "state"),
                        "__a",
                        None,
                        p(
                            "unset",
                            e.seq(
                                # this level becomes the enum's split, with the variant's own cell from the template
                                e.let(
                                    "__vcell",
                                    _mk(
                                        e,
                                        "alloc",
                                        p(
                                            "state",
                                            e.mb.as_(unset_of(bv("start"), bv("avail")), e.lower(e.v("alloc_t"))),
                                        ),
                                    ),
                                ),
                                e.let("__vars", e.map_new(_str(e), _rt(e, "alloc"))),
                                e.call_m(e.v("__vars"), "put", e.tup(e.v("__vname"), e.v("__vcell"))),
                                set_state(
                                    e.v("__level"),
                                    e.call(
                                        e.lower(e.v("av_enum_")),
                                        _mk(
                                            e,
                                            "a_enum_",
                                            p("enum_name", e.v("__ename")),
                                            p("variants", e.v("__vars")),
                                            p("start_bytes", e.fld(e.v("__a"), "start_bytes")),
                                            p("start_bits", e.fld(e.v("__a"), "start_bits")),
                                            p("avail_bytes", e.fld(e.v("__a"), "avail_bytes")),
                                            p("avail_bits", e.fld(e.v("__a"), "avail_bits")),
                                        ),
                                    ),
                                ),
                                e.mb.set(e.v("__level"), e.v("__vcell")),
                            ),
                        ),
                        p("local", _panic(e, e.s("the range is already used by something else in this scope"))),
                        p(
                            "enum_",
                            e.seq(
                                e.if_only(
                                    e.not_(e.eq(e.fld(e.v("__a"), "enum_name"), e.v("__ename"))),
                                    _panic(
                                        e,
                                        e.s("the range is already used by another enum that is not an ancestor: "),
                                        e.fld(e.v("__a"), "enum_name"),
                                    ),
                                ),
                                e.if_only(
                                    e.call_m(e.fld(e.v("__a"), "variants"), "has", e.v("__vname")),
                                    _panic(e, e.s("the range is already split for the variant "), e.v("__vname")),
                                ),
                                e.let(
                                    "__vcell",
                                    _mk(
                                        e,
                                        "alloc",
                                        p(
                                            "state",
                                            e.mb.as_(unset_of(bv("start"), bv("avail")), e.lower(e.v("alloc_t"))),
                                        ),
                                    ),
                                ),
                                e.call_m(e.fld(e.v("__a"), "variants"), "put", e.tup(e.v("__vname"), e.v("__vcell"))),
                                e.mb.set(e.v("__level"), e.v("__vcell")),
                            ),
                        ),
                    ),
                ),
            ),
            e.match_of(
                e.fld(e.v("__level"), "state"),
                "__a",
                None,
                p("unset", take("__level", bv("start"), bv("avail"))),
                p(
                    "local",
                    e.seq(
                        e.if_only(
                            e.not_(e.eq(e.fld(e.v("__a"), "scope_uid"), e.fld(e.mb.field(e.v("arg"), e.n(0)), "uid"))),
                            _panic(e, e.s("the range is already used by something else in another scope")),
                        ),
                        take("__level", bv("start"), bv("avail")),
                    ),
                ),
                p("enum_", _panic(e, e.s("the range is already used by the enum "), e.fld(e.v("__a"), "enum_name"))),
            ),
        ),
    )


def _builders(e, top):
    """The schema-building functions."""
    scope_t = t_scope(e)
    node_t = t_node(e)
    range_t = t_range(e)

    def arg(name):
        return e.fld(e.v("arg"), name)

    def new_node(id_, scope, kind, bind="__n"):
        return [
            _call(e, "take_id", scope, id_),
            e.let(bind, _node(e, id_, scope, kind)),
            e.push(e.fld(scope, "nodes"), e.v(bind)),
        ]

    _func(
        e,
        top,
        "schema",
        e.tup(),
        e.fld(e.v("schema_r"), "type"),
        e.seq(
            e.ret(
                _mk(
                    e,
                    "schema",
                    p("uid", _uniq(e)),
                    p("scopes", _new_list(e, "scope")),
                    p("objects", _new_list(e, "node")),
                    p("enums", _new_list(e, "node")),
                )
            )
        ),
    )
    # new_scope((schema, id, config)): a scope, then its serial root (each names the other)
    new_scope_body = e.seq(
        e.let("__id", e.mb.field(e.v("arg"), e.n(1))),
        e.let("__sid", e.cat(e.v("__id"), e.s("__serial"))),
        e.let(
            "__s",
            _mk(
                e,
                "scope",
                p("id", e.v("__id")),
                p("uid", _uniq(e)),
                p("schema", e.mb.field(e.v("arg"), e.n(0))),
                p("config", e.mb.field(e.v("arg"), e.n(2))),
                p("serial_root", _none(e, "node")),
                p("root", _none(e, "node")),
                p("extra_roots", _new_list(e, "node")),
                p("serial_extra_roots", _new_list(e, "node")),
                p("escape", _none(e, "escape")),
                p("has_external_deps", _false(e)),
                p("level_ids", e.list_new(_str(e))),
                p("nodes", _new_list(e, "node")),
            ),
        ),
        e.mb.set(
            e.fld(e.v("__s"), "serial_root"),
            _some(
                e,
                "node",
                _node(
                    e,
                    e.v("__sid"),
                    e.v("__s"),
                    _kind(
                        e,
                        "serial",
                        p("segments", _new_list(e, "node")),
                        p("sub_segments", _new_list(e, "node")),
                        p("lifted_serial_deps", _new_list(e, "node")),
                    ),
                ),
            ),
        ),
        _call(e, "take_id", e.v("__s"), e.v("__id")),
        _call(e, "take_id", e.v("__s"), e.v("__sid")),
        e.ret(e.v("__s")),
    )
    _func(
        e,
        top,
        "new_scope",
        e.tup(e.fld(e.v("schema_r"), "type"), _str(e), e.call(e.mb.types_option(), e.fld(e.v("config_r"), "type"))),
        scope_t,
        new_scope_body,
    )
    _func(
        e,
        top,
        "scope",
        e.rec(
            p("schema", e.fld(e.v("schema_r"), "type")),
            p("id", _str(e)),
            p("prefix", _str(e)),
            p("read", _bool(e)),
            p("write", _bool(e)),
        ),
        scope_t,
        e.seq(
            e.foreach(
                e.fld(arg("schema"), "scopes"),
                "__o",
                e.match_of(
                    e.fld(e.v("__o"), "config"),
                    "__c",
                    None,
                    p(
                        "some",
                        e.if_only(
                            e.eq(e.fld(e.v("__c"), "prefix"), arg("prefix")),
                            _panic(e, e.s("the prefix of the top level scope "), arg("id"), e.s(" is not unique")),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            e.let(
                "__s",
                _call(
                    e,
                    "new_scope",
                    arg("schema"),
                    arg("id"),
                    _some(
                        e,
                        "config",
                        _mk(e, "config", p("prefix", arg("prefix")), p("read", arg("read")), p("write", arg("write"))),
                    ),
                ),
            ),
            e.push(e.fld(arg("schema"), "scopes"), e.v("__s")),
            e.ret(e.v("__s")),
        ),
    )
    # fixed_range((scope, id, bytes)) -> range
    _func(
        e,
        top,
        "fixed_range",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("bytes", _int(e))),
        range_t,
        e.seq(
            e.let("__seg", _call(e, "seg", arg("scope"), arg("id"))),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "fixed_range",
                    p("serial_before", _call(e, "last_sub", arg("scope"))),
                    p("serial", e.v("__seg")),
                    p("len_bytes", arg("bytes")),
                    p("rust", _new_list(e, "node")),
                ),
            ),
            _call(e, "set_rust", e.v("__seg"), e.v("__n")),
            e.push(_serial_field(e, _sroot(e, arg("scope")), "sub_segments"), e.v("__n")),
            e.ret(
                _mk(
                    e,
                    "range",
                    p("serial", e.v("__n")),
                    p(
                        "alloc",
                        _mk(
                            e,
                            "alloc",
                            p(
                                "state",
                                e.mb.as_(
                                    e.call(
                                        e.lower(e.v("av_unset")),
                                        _mk(
                                            e,
                                            "a_unset",
                                            p("start_bytes", e.int_of(0)),
                                            p("start_bits", e.int_of(0)),
                                            p("avail_bytes", arg("bytes")),
                                            p("avail_bits", e.int_of(0)),
                                        ),
                                    ),
                                    e.lower(e.v("alloc_t")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    pair = e.tup(_int(e), _int(e))
    _func(
        e,
        top,
        "subrange",
        e.rec(p("scope", scope_t), p("range", range_t), p("bytes", _int(e)), p("bits", _int(e))),
        range_t,
        e.seq(
            e.if_only(
                e.mb.operator_gt(arg("bits"), e.int_of(7)),
                _panic(e, e.s("the bits of a subrange are in excess of its bytes (under 8)")),
            ),
            e.let("__anc", _call(e, "ancestry", arg("scope"), e.fld(arg("range"), "serial"))),
            e.let(
                "__q",
                _call(
                    e,
                    "range_take",
                    arg("scope"),
                    arg("range"),
                    e.v("__anc"),
                    e.call_m(e.call(e.mb.types_option(), pair), "some", e.tup(arg("bytes"), arg("bits"))),
                ),
            ),
            e.ret(
                _mk(
                    e,
                    "range",
                    p("serial", e.fld(arg("range"), "serial")),
                    p(
                        "alloc",
                        _mk(
                            e,
                            "alloc",
                            p(
                                "state",
                                e.mb.as_(
                                    e.call(
                                        e.lower(e.v("av_unset")),
                                        _mk(
                                            e,
                                            "a_unset",
                                            p("start_bytes", e.mb.field(e.v("__q"), e.n(0))),
                                            p("start_bits", e.mb.field(e.v("__q"), e.n(1))),
                                            p("avail_bytes", e.mb.field(e.v("__q"), e.n(2))),
                                            p("avail_bits", e.mb.field(e.v("__q"), e.n(3))),
                                        ),
                                    ),
                                    e.lower(e.v("alloc_t")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    def take_all(bind="__q"):
        """Statements taking the rest of `arg.range` for `arg.scope` as `bind` and its ancestry as `__anc`."""
        return [
            e.let("__anc", _call(e, "ancestry", arg("scope"), e.fld(arg("range"), "serial"))),
            e.let(
                bind,
                _call(
                    e,
                    "range_take",
                    arg("scope"),
                    arg("range"),
                    e.v("__anc"),
                    e.call_m(e.call(e.mb.types_option(), pair), "none", e.tup()),
                ),
            ),
        ]

    def connect(serial, node, tag, redirect_field):
        """Statements connecting `node` (of kind `tag`) to `serial` through the ancestry `__anc`, storing the
        redirect in the payload's `redirect_field`."""
        return [
            e.let("__redir", _call(e, "lift_connect", arg("scope"), e.v("__anc"), serial, node)),
            e.let("__payload", _match_kind(e, node, "__kk", _panic(e, e.s("kind")), p(tag, e.v("__kk")))),
            e.mb.set(e.fld(e.v("__payload"), redirect_field), e.v("__redir")),
        ]

    _func(
        e,
        top,
        "bytes",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("range", range_t)),
        node_t,
        e.seq(
            *take_all(),
            e.if_only(
                e.not_(e.eq(e.mb.field(e.v("__q"), e.n(1)), e.int_of(0))),
                _panic(e, e.s("bytes must be byte-aligned but the range has a bit offset")),
            ),
            e.if_only(
                e.not_(e.eq(e.mb.field(e.v("__q"), e.n(3)), e.int_of(0))),
                _panic(e, e.s("bytes must be whole bytes but the range has a bit length")),
            ),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "fixed_bytes",
                    p("serial", e.fld(arg("range"), "serial")),
                    p("redirect", _none(e, "node")),
                    p("start", e.mb.field(e.v("__q"), e.n(0))),
                    p("len", e.mb.field(e.v("__q"), e.n(2))),
                    p("rust", _none(e, "node")),
                ),
            ),
            *connect(e.fld(arg("range"), "serial"), e.v("__n"), "fixed_bytes", "redirect"),
            e.ret(e.v("__n")),
        ),
    )
    # the narrowest integer width holding the range
    width = e.mb.operator_add(
        e.mb.operator_mul(e.mb.field(e.v("__q"), e.n(2)), e.int_of(8)), e.mb.field(e.v("__q"), e.n(3))
    )
    _func(
        e,
        top,
        "int",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("range", range_t), p("big", _bool(e)), p("signed", _bool(e))),
        node_t,
        e.seq(
            *take_all(),
            e.let("__w", width),
            e.let(
                "__bits",
                e.if_else(
                    e.mb.operator_le(e.v("__w"), e.int_of(8)),
                    e.int_of(8),
                    e.if_else(
                        e.mb.operator_le(e.v("__w"), e.int_of(16)),
                        e.int_of(16),
                        e.if_else(
                            e.mb.operator_le(e.v("__w"), e.int_of(32)),
                            e.int_of(32),
                            e.if_else(e.mb.operator_le(e.v("__w"), e.int_of(64)), e.int_of(64), e.int_of(0)),
                        ),
                    ),
                ),
            ),
            e.if_only(e.eq(e.v("__bits"), e.int_of(0)), _panic(e, e.s("an integer wider than 64 bits: "), arg("id"))),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "int",
                    p("serial", e.fld(arg("range"), "serial")),
                    p("redirect", _none(e, "node")),
                    p("start_bytes", e.mb.field(e.v("__q"), e.n(0))),
                    p("start_bits", e.mb.field(e.v("__q"), e.n(1))),
                    p("len_bytes", e.mb.field(e.v("__q"), e.n(2))),
                    p("len_bits", e.mb.field(e.v("__q"), e.n(3))),
                    p("signed", arg("signed")),
                    p("big", arg("big")),
                    p("bits", e.v("__bits")),
                    p("rust", _none(e, "node")),
                ),
            ),
            *connect(e.fld(arg("range"), "serial"), e.v("__n"), "int", "redirect"),
            e.ret(e.v("__n")),
        ),
    )
    _func(
        e,
        top,
        "align",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("shift", _int(e)), p("alignment", _int(e))),
        None,
        e.seq(
            e.if_only(e.mb.operator_lt(arg("alignment"), e.int_of(1)), _panic(e, e.s("the alignment is at least 1"))),
            e.let("__seg", _call(e, "seg", arg("scope"), arg("id"))),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "align",
                    p("serial_before", _call(e, "last_sub", arg("scope"))),
                    p("serial", e.v("__seg")),
                    p("shift", arg("shift")),
                    p("alignment", arg("alignment")),
                ),
            ),
            _call(e, "set_rust", e.v("__seg"), e.v("__n")),
            e.push(_serial_field(e, _sroot(e, arg("scope")), "sub_segments"), e.v("__n")),
        ),
    )

    def with_len(name, kind_tag, extra_fields, extra_stmts=()):
        """A node over a segment whose length is the int node `arg.len` (dynamic bytes and arrays)."""
        _func(
            e,
            top,
            name,
            e.rec(p("scope", scope_t), p("id", _str(e)), p("len", node_t)),
            node_t if name == "dynamic_bytes" else e.rec(p("node", node_t), p("scope", scope_t)),
            e.seq(
                _check_int(e, arg("len"), "the length of " + name),
                e.let("__seg", _call(e, "seg", arg("scope"), arg("id"))),
                *extra_stmts,
                *new_node(
                    arg("id"),
                    arg("scope"),
                    _kind(
                        e,
                        kind_tag,
                        p("serial_before", _call(e, "last_sub", arg("scope"))),
                        p("serial", e.v("__seg")),
                        p("len", arg("len")),
                        p("len_redirect", _none(e, "node")),
                        *extra_fields,
                        p("rust", _none(e, "node")),
                    ),
                ),
                e.push(_serial_field(e, _sroot(e, arg("scope")), "sub_segments"), e.v("__n")),
                e.let("__anc", _call(e, "ancestry", arg("scope"), arg("len"))),
                *connect(arg("len"), e.v("__n"), kind_tag, "len_redirect"),
                e.ret(
                    e.v("__n") if name == "dynamic_bytes" else e.rec(p("node", e.v("__n")), p("scope", e.v("__inner")))
                ),
            ),
        )

    with_len("dynamic_bytes", "dynamic_bytes", [])
    with_len(
        "dynamic_array",
        "dynamic_array",
        [p("element", e.v("__inner"))],
        [
            e.let(
                "__inner",
                _call(
                    e, "new_scope", e.fld(arg("scope"), "schema"), e.cat(arg("id"), e.s("__scope")), _none(e, "config")
                ),
            )
        ],
    )

    def suffix(name, kind_tag, extra_fields, extra_arg=()):
        _func(
            e,
            top,
            name,
            e.rec(p("scope", scope_t), p("id", _str(e)), *extra_arg),
            node_t,
            e.seq(
                e.let("__seg", _call(e, "seg", arg("scope"), arg("id"))),
                *new_node(
                    arg("id"),
                    arg("scope"),
                    _kind(
                        e,
                        kind_tag,
                        p("serial_before", _call(e, "last_sub", arg("scope"))),
                        p("serial", e.v("__seg")),
                        *extra_fields,
                        p("rust", _none(e, "node")),
                    ),
                ),
                e.push(_serial_field(e, _sroot(e, arg("scope")), "sub_segments"), e.v("__n")),
                _call(e, "set_rust", e.v("__seg"), e.v("__n")),
                e.ret(e.v("__n")),
            ),
        )

    suffix("delimited_bytes", "delimited_bytes", [p("delimiter", arg("delimiter"))], [p("delimiter", _ubytes_t(e))])
    suffix("remaining_bytes", "remaining_bytes", [])

    def over_serial(name, kind_tag, check, extra_fields, extra_arg=(), const=False):
        """A data node over one serial node `arg.serial` (bool, string, consts); a const is a data-side root of
        its own (the reader checks it, the writer feeds it)."""
        _func(
            e,
            top,
            name,
            e.rec(p("scope", scope_t), p("id", _str(e)), p("serial", node_t), *extra_arg),
            node_t,
            e.seq(
                check,
                *new_node(
                    arg("id"),
                    arg("scope"),
                    _kind(e, kind_tag, p("serial", arg("serial")), p("redirect", _none(e, "node")), *extra_fields),
                ),
                *([e.push(e.fld(arg("scope"), "extra_roots"), e.v("__n"))] if const else []),
                e.let("__anc", _call(e, "ancestry", arg("scope"), arg("serial"))),
                *connect(arg("serial"), e.v("__n"), kind_tag, "redirect"),
                e.ret(e.v("__n")),
            ),
        )

    over_serial("bool", "bool_", _check_int(e, arg("serial"), "a bool"), [p("rust", _none(e, "node"))])
    over_serial("string_utf8", "string_utf8", _check_bytes(e, arg("serial"), "a string"), [p("rust", _none(e, "node"))])
    over_serial(
        "const_int",
        "const_int",
        _check_int(e, arg("serial"), "an int const"),
        [p("expect", arg("value"))],
        [p("value", _long(e))],
        const=True,
    )
    over_serial(
        "const_bytes",
        "const_bytes",
        _check_bytes(e, arg("serial"), "a bytes const"),
        [p("expect", arg("value"))],
        [p("value", _ubytes_t(e))],
        const=True,
    )
    _func(
        e,
        top,
        "float",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("range", range_t), p("big", _bool(e))),
        node_t,
        e.seq(
            e.let(
                "__b",
                _call(
                    e,
                    "bytes",
                    e.rec(
                        p("scope", arg("scope")), p("id", e.cat(arg("id"), e.s("__bytes"))), p("range", arg("range"))
                    ),
                ),
            ),
            e.let(
                "__len",
                e.fld(
                    _match_kind(e, e.v("__b"), "__bk", _panic(e, e.s("bytes")), p("fixed_bytes", e.v("__bk"))), "len"
                ),
            ),
            e.if_only(
                e.not_(e.if_else(e.eq(e.v("__len"), e.int_of(4)), _true(e), e.eq(e.v("__len"), e.int_of(8)))),
                _panic(e, e.s("a float is 4 or 8 bytes, not "), e.to_str(e.v("__len"))),
            ),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "float_",
                    p("serial", e.v("__b")),
                    p("redirect", _none(e, "node")),
                    p("bits", e.mb.operator_mul(e.v("__len"), e.int_of(8))),
                    p("big", arg("big")),
                    p("rust", _none(e, "node")),
                ),
            ),
            e.let("__anc", _call(e, "ancestry", arg("scope"), e.v("__b"))),
            *connect(e.v("__b"), e.v("__n"), "float_", "redirect"),
            e.ret(e.v("__n")),
        ),
    )
    _func(
        e,
        top,
        "custom",
        e.rec(
            p("scope", scope_t),
            p("id", _str(e)),
            p("type", _tm(e, "ref", "type")),
            p("serials", e.list_type(node_t)),
            p("read", e.mb.eval_value()),
            p("write", e.mb.eval_value()),
        ),
        node_t,
        e.seq(
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "custom",
                    p("serials", arg("serials")),
                    p("redirects", e.call_m(e.list_type(e.call(e.mb.types_option(), _rt(e, "node"))), "new", e.tup())),
                    p("type", arg("type")),
                    p("read", arg("read")),
                    p("write", arg("write")),
                    p("rust", _none(e, "node")),
                ),
            ),
            e.foreach(
                arg("serials"),
                "__s",
                e.seq(
                    e.let("__anc", _call(e, "ancestry", arg("scope"), e.v("__s"))),
                    e.push(
                        e.fld(
                            _match_kind(e, e.v("__n"), "__ck", _panic(e, e.s("custom")), p("custom", e.v("__ck"))),
                            "redirects",
                        ),
                        _call(e, "lift_connect", arg("scope"), e.v("__anc"), e.v("__s"), e.v("__n")),
                    ),
                ),
            ),
            e.ret(e.v("__n")),
        ),
    )
    _func(
        e,
        top,
        "object",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("type", _tm(e, "handle", "type"))),
        node_t,
        e.seq(
            e.match_of(
                e.call_m0(arg("type"), "kind"),
                "__hk",
                _panic(e, e.s("an object's type is a struct of the model: "), e.call_m0(arg("type"), "name")),
                p("struct", e.seq()),
            ),
            *new_node(
                arg("id"), arg("scope"), _kind(e, "obj", p("type", arg("type")), p("fields", _new_list(e, "node")))
            ),
            e.push(e.fld(arg("scope"), "schema", "objects"), e.v("__n")),
            e.ret(e.v("__n")),
        ),
    )
    _func(
        e,
        top,
        "field",
        e.rec(p("obj", node_t), p("field", _tm(e, "field", "type")), p("serial", node_t)),
        None,
        e.seq(
            e.let(
                "__ok", _match_kind(e, arg("obj"), "__k", _panic(e, e.s("field: not an object")), p("obj", e.v("__k")))
            ),
            e.let("__scope", e.fld(arg("obj"), "scope")),
            e.let("__id", e.cat(e.fld(arg("obj"), "id"), e.s("__"), e.call_m0(arg("field"), "name"))),
            e.foreach(
                e.fld(e.v("__ok"), "fields"),
                "__f",
                e.if_only(
                    e.eq(
                        e.call_m0(
                            e.fld(
                                _match_kind(
                                    e, e.v("__f"), "__fk", _panic(e, e.s("field")), p("obj_field", e.v("__fk"))
                                ),
                                "field",
                            ),
                            "id",
                        ),
                        e.call_m0(arg("field"), "id"),
                    ),
                    _panic(
                        e,
                        e.s("the field "),
                        e.call_m0(arg("field"), "name"),
                        e.s(" of "),
                        e.fld(arg("obj"), "id"),
                        e.s(" is already given"),
                    ),
                ),
            ),
            _call(e, "take_id", e.v("__scope"), e.v("__id")),
            e.let(
                "__n",
                _node(
                    e,
                    e.v("__id"),
                    e.v("__scope"),
                    _kind(
                        e,
                        "obj_field",
                        p("serial", arg("serial")),
                        p("redirect", _none(e, "node")),
                        p("obj", arg("obj")),
                        p("field", arg("field")),
                    ),
                ),
            ),
            e.push(e.fld(e.v("__scope"), "nodes"), e.v("__n")),
            e.push(e.fld(e.v("__ok"), "fields"), e.v("__n")),
            e.let("__anc", _call(e, "ancestry", e.v("__scope"), arg("serial"))),
            e.let("__redir", _call(e, "lift_connect", e.v("__scope"), e.v("__anc"), arg("serial"), e.v("__n"))),
            e.let("__payload", _match_kind(e, e.v("__n"), "__kk", _panic(e, e.s("kind")), p("obj_field", e.v("__kk")))),
            e.mb.set(e.fld(e.v("__payload"), "redirect"), e.v("__redir")),
        ),
    )
    _func(
        e,
        top,
        "enum_",
        e.rec(p("scope", scope_t), p("id", _str(e)), p("tag", node_t), p("type", _tm(e, "handle", "type"))),
        node_t,
        e.seq(
            e.match_of(
                e.call_m0(arg("type"), "kind"),
                "__hk",
                _panic(e, e.s("an enum's type is a union of the model: "), e.call_m0(arg("type"), "name")),
                p("union", e.seq()),
            ),
            _check_int(e, arg("tag"), "an enum's tag"),
            e.let("__seg", _call(e, "seg", arg("scope"), arg("id"))),
            *new_node(
                arg("id"),
                arg("scope"),
                _kind(
                    e,
                    "enum_",
                    p("serial_before", _call(e, "last_sub", arg("scope"))),
                    p("serial", e.v("__seg")),
                    p("tag", arg("tag")),
                    p("tag_redirect", _none(e, "node")),
                    p("type", arg("type")),
                    p("variants", _new_list(e, "variant")),
                    p("default", _none(e, "default")),
                    p("rust", _none(e, "node")),
                    p("external_deps", _new_list(e, "node")),
                ),
            ),
            e.push(_serial_field(e, _sroot(e, arg("scope")), "sub_segments"), e.v("__n")),
            e.push(e.fld(arg("scope"), "schema", "enums"), e.v("__n")),
            e.let("__anc", _call(e, "ancestry", arg("scope"), arg("tag"))),
            *connect(arg("tag"), e.v("__n"), "enum_", "tag_redirect"),
            e.ret(e.v("__n")),
        ),
    )

    def variant_scope(id_, enum_node, vname):
        """Statements binding `__el`, a new scope escaping to the enum's scope as the variant `vname`."""
        return [
            e.let("__el", _call(e, "new_scope", e.fld(enum_node, "scope", "schema"), id_, _none(e, "config"))),
            e.mb.set(
                e.fld(e.v("__el"), "escape"),
                _some(
                    e,
                    "escape",
                    _mk(
                        e, "escape", p("enum_", enum_node), p("variant", vname), p("parent", e.fld(enum_node, "scope"))
                    ),
                ),
            ),
        ]

    _func(
        e,
        top,
        "variant",
        e.rec(p("enum_", node_t), p("id", _str(e)), p("variant", _tm(e, "variant", "type")), p("tag_value", _long(e))),
        scope_t,
        e.seq(
            e.let(
                "__ek",
                _match_kind(e, arg("enum_"), "__k", _panic(e, e.s("variant: not an enum")), p("enum_", e.v("__k"))),
            ),
            _check_variant(e, e.fld(e.v("__ek"), "type"), arg("variant")),
            *variant_scope(arg("id"), arg("enum_"), e.call_m0(arg("variant"), "name")),
            e.push(
                e.fld(e.v("__ek"), "variants"),
                _mk(
                    e,
                    "variant",
                    p("variant", arg("variant")),
                    p("tag_value", arg("tag_value")),
                    p("element", e.v("__el")),
                ),
            ),
            e.ret(e.v("__el")),
        ),
    )
    _func(
        e,
        top,
        "default",
        e.rec(p("enum_", node_t), p("id", _str(e)), p("variant", _tm(e, "variant", "type"))),
        e.rec(p("scope", scope_t), p("tag", node_t)),
        e.seq(
            e.let(
                "__ek",
                _match_kind(e, arg("enum_"), "__k", _panic(e, e.s("default: not an enum")), p("enum_", e.v("__k"))),
            ),
            _check_variant(e, e.fld(e.v("__ek"), "type"), arg("variant")),
            e.match_of(
                e.fld(e.v("__ek"), "default"),
                "__d",
                None,
                p("some", _panic(e, e.s("the default variant is already set"))),
                p("none", e.seq()),
            ),
            *variant_scope(arg("id"), arg("enum_"), e.call_m0(arg("variant"), "name")),
            e.let(
                "__tk", _match_kind(e, e.fld(e.v("__ek"), "tag"), "__t", _panic(e, e.s("tag")), p("int", e.v("__t")))
            ),
            e.let("__did", e.cat(arg("id"), e.s("__tag"))),
            _call(e, "take_id", e.v("__el"), e.v("__did")),
            e.let(
                "__dummy",
                _node(
                    e,
                    e.v("__did"),
                    e.v("__el"),
                    _kind(
                        e,
                        "enum_dummy",
                        p("rust", _none(e, "node")),
                        p("signed", e.fld(e.v("__tk"), "signed")),
                        p("bits", e.fld(e.v("__tk"), "bits")),
                    ),
                ),
            ),
            e.push(e.fld(e.v("__el"), "nodes"), e.v("__dummy")),
            e.push(e.fld(e.v("__el"), "serial_extra_roots"), e.v("__dummy")),
            e.mb.set(
                e.fld(e.v("__ek"), "default"),
                _some(
                    e,
                    "default",
                    _mk(
                        e, "default", p("variant", arg("variant")), p("tag", e.v("__dummy")), p("element", e.v("__el"))
                    ),
                ),
            ),
            e.ret(e.rec(p("scope", e.v("__el")), p("tag", e.v("__dummy")))),
        ),
    )
    _func(
        e,
        top,
        "root",
        e.rec(p("scope", scope_t), p("node", node_t)),
        None,
        e.seq(
            e.match_of(
                e.fld(arg("scope"), "root"),
                "__r",
                None,
                p(
                    "some",
                    _panic(
                        e,
                        e.s("a root has already been defined for the scope "),
                        e.fld(arg("scope"), "id"),
                        e.s(": "),
                        e.fld(e.v("__r"), "id"),
                    ),
                ),
                p("none", e.seq()),
            ),
            e.mb.set(e.fld(arg("scope"), "root"), _some(e, "node", arg("node"))),
        ),
    )


def _check_int(e, node, what):
    return _match_kind(e, node, "__ck", _panic(e, e.s(what + " must be an int node")), p("int", e.seq()))


def _check_bytes(e, node, what):
    return _match_kind(
        e,
        node,
        "__ck",
        _panic(e, e.s(what + " must be a bytes node")),
        p("fixed_bytes", e.seq()),
        p("dynamic_bytes", e.seq()),
        p("delimited_bytes", e.seq()),
        p("remaining_bytes", e.seq()),
    )


def _check_variant(e, handle, variant):
    """The variant handle is one of the union handle's."""
    return e.seq(
        e.let("__found", _false(e)),
        e.foreach(
            e.call_m0(handle, "variants"),
            "__v",
            e.if_only(e.eq(e.call_m0(e.v("__v"), "id"), e.call_m0(variant, "id")), e.mb.set(e.v("__found"), _true(e))),
        ),
        e.if_only(
            e.not_(e.v("__found")),
            _panic(
                e,
                e.s("the variant "),
                e.call_m0(variant, "name"),
                e.s(" is not of the union "),
                e.call_m0(handle, "name"),
            ),
        ),
    )


def _node_ref(e, top):
    """`node_ref(node)` -> option(ref): a node's data type."""
    ref = e.lower(_tm(e, "ref"))
    opt_ref = e.call(e.mb.types_option(), e.lower(_tm(e, "ref", "type")))
    opt_ref_sig = e.call(e.mb.types_option(), _tm(e, "ref", "type"))

    def some(value):
        return e.call_m(opt_ref, "some", value)

    def int_ref(signed, bits):
        return e.call(e.fld(ref, "int"), e.rec(p("signed", signed), p("bits", bits)))

    def elem_ref(scope):
        return _call(e, "root_ref", scope)

    _func(
        e,
        top,
        "node_ref",
        t_node(e),
        opt_ref_sig,
        e.seq(
            e.ret(
                _match_kind(
                    e,
                    e.v("arg"),
                    "__k",
                    e.call_m(opt_ref, "none", e.tup()),
                    p("int", some(int_ref(e.fld(e.v("__k"), "signed"), e.fld(e.v("__k"), "bits")))),
                    p("enum_dummy", some(int_ref(e.fld(e.v("__k"), "signed"), e.fld(e.v("__k"), "bits")))),
                    p("fixed_bytes", some(e.call(e.fld(ref, "bytes"), e.tup()))),
                    p("dynamic_bytes", some(e.call(e.fld(ref, "bytes"), e.tup()))),
                    p("delimited_bytes", some(e.call(e.fld(ref, "bytes"), e.tup()))),
                    p("remaining_bytes", some(e.call(e.fld(ref, "bytes"), e.tup()))),
                    p("dynamic_array", some(e.call(e.fld(ref, "list"), elem_ref(e.fld(e.v("__k"), "element"))))),
                    p("enum_", some(e.call(e.fld(ref, "named"), e.fld(e.v("__k"), "type")))),
                    p("obj", some(e.call(e.fld(ref, "named"), e.fld(e.v("__k"), "type")))),
                    p("custom", some(e.fld(e.v("__k"), "type"))),
                    p("bool_", some(e.call(e.fld(ref, "bool"), e.tup()))),
                    p("float_", some(e.call(e.fld(ref, "float"), e.rec(p("bits", e.fld(e.v("__k"), "bits")))))),
                    p("string_utf8", some(e.call(e.fld(ref, "string"), e.tup()))),
                )
            )
        ),
    )
    # root_ref(scope) -> ref: the ref of the scope's root (panics without one)
    _func(
        e,
        top,
        "root_ref",
        t_scope(e),
        _tm(e, "ref", "type"),
        e.seq(
            e.let("__root", _unwrap(e, e.fld(e.v("arg"), "root"), "the scope has no root")),
            e.ret(_unwrap(e, _call(e, "node_ref", e.v("__root")), "the root has no data type")),
        ),
    )


def _text(e, top):
    """`schema_text(schema)`."""
    _func(
        e,
        top,
        "schema_text",
        e.fld(e.v("schema_r"), "type"),
        _str(e),
        e.seq(
            e.let("__lines", e.list_new(_str(e))),
            e.foreach(e.fld(e.v("arg"), "scopes"), "__s", _call(e, "scope_text", e.v("__s"), e.v("__lines"), e.s(""))),
            e.ret(e.join(e.v("__lines"), "\n")),
        ),
    )
    ref_text = lambda r: e.call(e.lower(_tm(e, "ref_text")), r)

    def kind_text(tag):
        return e.cat(e.s(tag))

    _func(
        e,
        top,
        "scope_text",
        e.tup(t_scope(e), e.list_type(_str(e)), _str(e)),
        None,
        e.seq(
            e.let("__s", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__lines", e.mb.field(e.v("arg"), e.n(1))),
            e.let("__ind", e.mb.field(e.v("arg"), e.n(2))),
            e.push(
                e.v("__lines"),
                e.cat(
                    e.v("__ind"),
                    e.s("scope "),
                    e.fld(e.v("__s"), "id"),
                    e.match_of(
                        e.fld(e.v("__s"), "root"),
                        "__r",
                        None,
                        p("some", e.cat(e.s(" root "), e.fld(e.v("__r"), "id"))),
                        p("none", e.cat(e.s(""))),
                    ),
                ),
            ),
            e.foreach(
                e.fld(e.v("__s"), "nodes"),
                "__n",
                e.seq(
                    e.push(
                        e.v("__lines"),
                        e.cat(
                            e.v("__ind"),
                            e.s("  "),
                            e.fld(e.v("__n"), "id"),
                            e.s(": "),
                            _match_kind(e, e.v("__n"), "__k", None, *[p(tag, kind_text(tag)) for tag in KINDS]),
                            e.match_of(
                                _call(e, "node_ref", e.v("__n")),
                                "__r",
                                None,
                                p("some", e.cat(e.s(" -> "), ref_text(e.v("__r")))),
                                p("none", e.cat(e.s(""))),
                            ),
                        ),
                    ),
                    _match_kind(
                        e,
                        e.v("__n"),
                        "__k",
                        e.seq(),
                        p(
                            "dynamic_array",
                            _call(
                                e,
                                "scope_text",
                                e.fld(e.v("__k"), "element"),
                                e.v("__lines"),
                                e.cat(e.v("__ind"), e.s("    ")),
                            ),
                        ),
                        p(
                            "enum_",
                            e.seq(
                                e.foreach(
                                    e.fld(e.v("__k"), "variants"),
                                    "__v",
                                    _call(
                                        e,
                                        "scope_text",
                                        e.fld(e.v("__v"), "element"),
                                        e.v("__lines"),
                                        e.cat(e.v("__ind"), e.s("    ")),
                                    ),
                                ),
                                e.match_of(
                                    e.fld(e.v("__k"), "default"),
                                    "__d",
                                    None,
                                    p(
                                        "some",
                                        _call(
                                            e,
                                            "scope_text",
                                            e.fld(e.v("__d"), "element"),
                                            e.v("__lines"),
                                            e.cat(e.v("__ind"), e.s("    ")),
                                        ),
                                    ),
                                    p("none", e.seq()),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


FUNCTIONS = [
    "set_rust",
    "bv_add",
    "bv_sub",
    "bv_gt",
    "take_id",
    "seg",
    "last_sub",
    "ancestry",
    "lift_connect",
    "range_take",
    "schema",
    "new_scope",
    "scope",
    "fixed_range",
    "subrange",
    "bytes",
    "int",
    "align",
    "dynamic_bytes",
    "dynamic_array",
    "delimited_bytes",
    "remaining_bytes",
    "bool",
    "string_utf8",
    "const_int",
    "const_bytes",
    "float",
    "custom",
    "object",
    "field",
    "enum_",
    "variant",
    "default",
    "root",
    "node_ref",
    "root_ref",
    "schema_text",
    "scope_text",
]

EXPORTED = [
    "schema",
    "scope",
    "fixed_range",
    "subrange",
    "bytes",
    "int",
    "align",
    "dynamic_bytes",
    "dynamic_array",
    "delimited_bytes",
    "remaining_bytes",
    "bool",
    "string_utf8",
    "const_int",
    "const_bytes",
    "float",
    "custom",
    "object",
    "field",
    "enum_",
    "variant",
    "default",
    "root",
    "node_ref",
    "root_ref",
    "schema_text",
]


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _records(e, top)
    # every function is declared before any body (bodies capture the functions they lower when defined)
    for name in FUNCTIONS:
        top.append(e.let(name + "_b", e.def_func(e.v("d"), "inarybay." + name)))
    _set_rust(e, top)
    _bvec_fns(e, top)
    _scope_fns(e, top)
    _builders(e, top)
    _node_ref(e, top)
    _text(e, top)
    top.append(e.finish(e.v("d")))
    exports = [p(name, e.fld(e.v(name + "_b"), "func")) for name in EXPORTED]
    exports.append(p("kinds", e.rec(p("type", e.v("kind_t")))))
    for name in ["schema", "scope", "node", "range"]:
        exports.append(p(name + "_type", e.fld(e.v(name + "_r"), "type")))
    top.append(e.ret(e.rec(*exports)))
    return top
