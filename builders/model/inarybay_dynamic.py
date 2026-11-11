"""inarybay-dynamic.atz: readers and writers generated from an inarybay.atz schema for the dynamic target, over the
model's dynamic data structures (themodel-dynamic.atz).

`build({schema, graph})` (a host function; `graph` the dynamic graph of the model the schema's objects and enums
name) yields a codec: a definition set of generated functions, finished before `build` returns. For every
top-level scope with `read`, `read_<prefix>(reader)` reads the scope's root from a `reader` (below) and yields its
value; with `write`, `write_<prefix>((writer, value))` writes it. Both throw `error.type` (`{code, detail}`: `eof`
for input ending early, `magic` for a const that did not match, `tag` for an enum tag no variant takes, `utf8`
for text that is not UTF-8, `range` for a value that does not fit its serial width).

`reader.new({bytes, pos})` reads a `list(ubyte)` (`r.read(n)` -> option of the bytes, none at the end; `r.read_all(())`;
`r.read_delimited(delim)`), `writer.new({out})` collects one (`w.write(bytes)`, `w.bytes(())`). The constant
functions `read((codec, prefix, bytes))` -> value and `write((codec, prefix, value))` -> bytes run the reader or
writer of the top-level scope with the prefix `prefix` over a byte list (`codec` a constant: lowered into the
caller's code; the prefix a constant string); both throw `error.type`.

Generation follows the crate: reading is a traversal from the data root (and the consts, and every serial
segment, so padding is consumed) over read dependencies, writing one from the serial root over write
dependencies, each node's code emitted once after its dependencies'. Each scope's run has a state record (a
declared record of the codec's set) with one option field per node that has a value (the serial segments'
bytes, the ranges' bytes, the data values) and the scope's byte offset; a nested scope's state names its parent's
(an enum variant's nodes may use the nodes around the enum). Ints are assembled from their range's bytes by
endianness and width (a bit field from its byte), sign-extended when signed; floats are the IEEE 754 bits of
their bytes; alignment pads to the next multiple of the alignment from the scope's start (none when already
aligned); a zero-length dynamic byte run is empty.
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    errs_t,
    a,
    body,
    cast_value,
    code_none,
    code_t,
    const_eval_in,
    cve_t,
    cv_no,
    cv_of,
    cve_code,
    graft,
    loc,
    lt,
    must_ok,
    ok_cve,
    ret_m,
    set_func,
    staged_in,
    t,
    unwrap_cve_m,
    unwrap_m,
    xx,
)
from . import gen, inarybay, themodel, themodel_dynamic

FILE = "inarybay-dynamic.atz"

SNIPPET = 2

# The node kinds whose state field holds bytes (`list(ubyte)`), and those holding a data value typed by the
# node's ref (`inarybay.node_ref`).
BYTE_KINDS = ["segment", "fixed_range"]
VALUE_KINDS = [
    "int",
    "fixed_bytes",
    "dynamic_bytes",
    "delimited_bytes",
    "remaining_bytes",
    "dynamic_array",
    "enum_",
    "enum_dummy",
    "custom",
    "obj",
    "bool_",
    "float_",
    "string_utf8",
]

CONST_FNS = [
    ("gen_state_init_b", "gen_state_init"),
    ("gen_read_scope_b", "gen_read_scope"),
    ("gen_write_scope_b", "gen_write_scope"),
    ("gen_read_node_b", "gen_read_node"),
    ("gen_write_node_b", "gen_write_node"),
    ("gen_read_top_b", "gen_read_top"),
    ("gen_write_top_b", "gen_write_top"),
    ("read_b", "read"),
    ("write_b", "write"),
]


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _ib(e, *path):
    return e.fld(e.v("ib"), *path)


def _up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def _lo(e, name):
    return e.lower(e.v(name))


def _str(e):
    return e.mb.types_string()


def _int(e):
    return e.mb.types_int()


def _long(e):
    return e.mb.types_long()


def _bool(e):
    return e.mb.types_bool()


def _ubyte(e):
    return e.mb.builtin("types", "ubyte")


def _ubytes_t(e):
    return e.list_type(_ubyte(e))


def _true(e):
    return e.mb.as_(e.b(True), _bool(e))


def _false(e):
    return e.mb.as_(e.b(False), _bool(e))


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("inarybay-dynamic: "), *parts))


def _method(e, out, obj, name, arg_type, ret, body_, throws=False):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


# The runtime helpers declared before any body (bodies capture the functions they lower when defined).
DECLARED = ["visit_read", "visit_write", "state_for", "node_value", "set_node", "collect_states", "build"]


def _func(e, out, name, arg_type, ret, body_, throws=False, fails=False, definition=False):
    """A runtime function of the set (declared ahead when in `DECLARED`); `throws`: it declares `error.type` (a
    data error of the generated code's runtime); `fails`: it returns its compile errors (`set_func`); `definition`:
    a definition function called by module-level code, throwing its compile errors there (`list(expr_err)`)."""
    set_func(
        e,
        out,
        "inarybay_dynamic",
        name,
        arg_type,
        ret,
        body_,
        e.v("err_t") if throws else errs_t(e) if definition else None,
        name not in DECLARED,
        fails=fails,
    )


def _cf_decl(e, out):
    for bind, name in CONST_FNS:
        out.append(e.let(bind, e.call_m(e.v("d"), "const_func", e.s("inarybay_dynamic." + name))))


def _cf_impl(e, out, bind, body_):
    out.append(
        e.call_m(
            e.v(bind),
            "impl",
            e.rec(
                p("impl_body", e.stage(body_)),
                p("exception_type", e.mb.opt_none_type()),
                p("description", e.opt_none(_str(e))),
            ),
        )
    )


def _getters(e, out, obj, fields):
    for name, type_ in fields:
        _method(e, out, obj, name, e.tup(), type_, e.seq(e.ret(_in(e, name))))


# --- generated code pieces ---


def _throw(e, code, detail):
    return e.mb.throw_(e.mb.as_(e.rec(p("code", e.s(code)), p("detail", detail)), _up(e, e.v("err_t"))))


def _dyn(e, text):
    return e.mb.as_(e.s(text), _str(e))


def _rt(e, name, *args):
    """A call of the set's runtime function `name` from generated code."""
    return e.call(_up(e, e.v(name)), args[0] if len(args) == 1 else e.tup(*args))


def _gen(e, name, *args):
    return e.call(_up(e, e.fld(e.v(name + "_b"), "func")), e.tup(*args))


def _unwrap_field(e, base, name_expr, what):
    """The value of the option field `name_expr` (a constant key) of the state value `base`; none is a bug of the
    traversal order."""
    return e.match_of(
        e.mb.field(base, name_expr),
        "__v",
        None,
        p("some", e.v("__v")),
        p("none", _panic(e, e.s("the node "), what, e.s(" was used before it was evaluated"))),
    )


# --- host side ---


def _args(e, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` are (name, spec) pairs, a spec
    `None` taking the code value as it is (a run-time value), `"scope"`/`"node"` a schema scope or node by its
    key (looked up on the codec, bound as `codec` before), else a `const_arg` spec."""
    out = themodel_dynamic.tuple_args(
        e,
        label,
        label + ": the argument has another shape",
        [(name + "_key", "key", name) if spec in ("scope", "node") else (name, spec, name) for name, spec in specs],
    )
    for name, spec in specs:
        if spec in ("scope", "node"):
            out.append(e.let(name, e.call_m(e.v("codec"), spec + "_by", e.v(name + "_key"))))
    return out


def _lo_key(e, var):
    """A scope or node host binding lowered into a snippet as its key."""
    return e.lower(e.mb.as_(e.fld(e.v(var), "uid"), e.mb.types_constkey()))


def _codec_spec(e):
    return ("obj", lt(e, "codec"))


def _ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def _seq_codes(e, list_expr):
    return cv_no(
        e,
        unwrap_m(
            e,
            e.pipe(
                e.fld(xx(e), "target"),
                e.fld(e.mb.eval_target(), "seq"),
                e.rec(p("loc", loc(e)), p("entries", list_expr)),
            ),
            e.mb.types_cve(),
        ),
    )


def _push_code(e, list_name, cv):
    return e.push(e.v(list_name), cve_code(e, cv))


def _kind(e, node, bind, fallback, *cases):
    return e.match_of(e.fld(node, "kind"), bind, fallback, *cases)


def _key(e, s):
    return e.mb.as_(s, e.mb.types_constkey())


def _graph(e):
    return e.call_m0(e.v("codec"), "graph")


def _node_ref(e, node):
    """Host: the node's ref (panics without one)."""
    return e.match_of(
        e.call(e.lower(_ib(e, "node_ref")), node),
        "__nr",
        None,
        p("some", e.v("__nr")),
        p("none", _panic(e, e.s("the node "), e.fld(node, "id"), e.s(" has no data type"))),
    )


def _dep(e, primary, redirect):
    """Host: a dependency through its redirect when it has one (the crate's RedirectRef::dep)."""
    return e.match_of(redirect, "__rd", None, p("some", e.v("__rd")), p("none", primary))


def _push_dep_opt(e, list_name, opt):
    return e.match_of(opt, "__d", None, p("some", e.push(e.v(list_name), e.v("__d"))), p("none", e.seq()))


def _read_deps(e, top):
    """`read_deps(node)` -> list(node) and `write_deps(node)`, the crate's gather_read_deps / gather_write_deps."""
    node_t = _ib(e, "node_type")
    k = e.v("__k")

    def deps(kind_cases):
        return e.seq(
            e.let("__out", e.call_m(e.list_type(e.lower(node_t)), "new", e.tup())),
            _kind(e, e.v("arg"), "__k", e.seq(), *kind_cases),
            e.ret(e.v("__out")),
        )

    def push(x):
        return e.push(e.v("__out"), x)

    def push_opt(x):
        return _push_dep_opt(e, "__out", x)

    def push_all(xs):
        return e.foreach(xs, "__x", push(e.v("__x")))

    serial_red = _dep(e, e.fld(k, "serial"), e.fld(k, "redirect"))
    len_red = _dep(e, e.fld(k, "len"), e.fld(k, "len_redirect"))
    _func(
        e,
        top,
        "read_deps",
        node_t,
        e.list_type(node_t),
        deps(
            [
                p("segment", e.seq(push(e.fld(k, "serial_root")), push_opt(e.fld(k, "serial_before")))),
                p("align", e.seq(push_opt(e.fld(k, "serial_before")), push(e.fld(k, "serial")))),
                p("fixed_range", e.seq(push(e.fld(k, "serial")), push_opt(e.fld(k, "serial_before")))),
                p("fixed_bytes", push(serial_red)),
                p("int", push(serial_red)),
                p("dynamic_bytes", e.seq(push_opt(e.fld(k, "serial_before")), push(len_red), push(e.fld(k, "serial")))),
                p("delimited_bytes", e.seq(push_opt(e.fld(k, "serial_before")), push(e.fld(k, "serial")))),
                p("remaining_bytes", e.seq(push_opt(e.fld(k, "serial_before")), push(e.fld(k, "serial")))),
                p("dynamic_array", e.seq(push_opt(e.fld(k, "serial_before")), push(len_red), push(e.fld(k, "serial")))),
                p(
                    "enum_",
                    e.seq(
                        push_opt(e.fld(k, "serial_before")),
                        push(_dep(e, e.fld(k, "tag"), e.fld(k, "tag_redirect"))),
                        push(e.fld(k, "serial")),
                        push_all(e.fld(k, "external_deps")),
                    ),
                ),
                p("const_int", push(serial_red)),
                p("const_bytes", push(serial_red)),
                p(
                    "custom",
                    e.seq(
                        e.let("__i", e.int_of(0)),
                        e.foreach(
                            e.fld(k, "serials"),
                            "__s",
                            e.seq(
                                push(_dep(e, e.v("__s"), e.call_m(e.fld(k, "redirects"), "get", e.v("__i")))),
                                e.incr(e.v("__i")),
                            ),
                        ),
                    ),
                ),
                p("obj", push_all(e.fld(k, "fields"))),
                p("obj_field", push(serial_red)),
                p("bool_", push(serial_red)),
                p("float_", push(serial_red)),
                p("string_utf8", push(serial_red)),
            ]
        ),
    )
    _func(
        e,
        top,
        "write_deps",
        node_t,
        e.list_type(node_t),
        deps(
            [
                p("serial", e.seq(push_all(e.fld(k, "segments")), push_all(e.fld(k, "lifted_serial_deps")))),
                p("segment", e.seq(push_opt(e.fld(k, "serial_before")), push_opt(e.fld(k, "rust")))),
                p("align", push_opt(e.fld(k, "serial_before"))),
                p("fixed_range", push_all(e.fld(k, "rust"))),
                *[p(tag, push_opt(e.fld(k, "rust"))) for tag in VALUE_KINDS if tag not in ("obj",)],
                p("obj_field", push(e.fld(k, "obj"))),
            ]
        ),
    )


def _io(e, top):
    """The reader and writer objects and the byte helpers."""
    err_t = e.lower(e.v("err_t"))

    def throw(code, text):
        return e.mb.throw_(e.mb.as_(e.rec(p("code", e.s(code)), p("detail", e.cat(e.s(text)))), err_t))

    # the reader and the writer are objects: a record passed to a function arrives as a copy, so a position kept
    # in one would not advance for the caller; a method mutates the object itself
    top.append(e.let("reader", e.def_object(e.v("d"), "inarybay reader")))
    top.append(e.object_impl(e.v("reader"), e.rec(p("bytes", _ubytes_t(e)), p("pos", _int(e)))))
    opt_bytes = e.call(e.mb.types_option(), _ubytes_t(e))
    # read(n): the next n bytes, or none when fewer remain
    _method(
        e,
        top,
        "reader",
        "read",
        _int(e),
        opt_bytes,
        body(
            e,
            e.if_only(
                e.mb.operator_gt(e.mb.operator_add(_in(e, "pos"), e.v("arg")), e.fld(_in(e, "bytes"), "len")),
                ret_m(e, e.call_m(e.call(e.mb.types_option(), _ubytes_t(e)), "none", e.tup())),
            ),
            e.let("__out", e.list_new(_ubyte(e))),
            e.let("__i", e.int_of(0)),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(e.v("__i"), e.v("arg")), e.mb.return_label("__l")),
                        e.push(
                            e.v("__out"), e.call_m(_in(e, "bytes"), "get", e.mb.operator_add(_in(e, "pos"), e.v("__i")))
                        ),
                        e.incr(e.v("__i")),
                    )
                ),
            ),
            e.mb.set(_in(e, "pos"), e.mb.operator_add(_in(e, "pos"), e.v("arg"))),
            ret_m(e, e.call_m(e.call(e.mb.types_option(), _ubytes_t(e)), "some", e.v("__out"))),
        ),
    )
    _method(
        e,
        top,
        "reader",
        "read_all",
        e.tup(),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(_in(e, "pos"), e.fld(_in(e, "bytes"), "len")), e.mb.return_label("__l")
                        ),
                        e.push(e.v("__out"), e.call_m(_in(e, "bytes"), "get", _in(e, "pos"))),
                        e.incr(_in(e, "pos")),
                    )
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # read_delimited(delim): the bytes up to the delimiter (consumed); at the end of input without it, all that
    # was read (as the crate's runtime)
    _method(
        e,
        top,
        "reader",
        "read_delimited",
        _ubytes_t(e),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.let("__n", e.fld(e.v("arg"), "len")),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(_in(e, "pos"), e.fld(_in(e, "bytes"), "len")), e.mb.return_label("__l")
                        ),
                        e.let("__match", _true(e)),
                        e.let("__j", e.int_of(0)),
                        e.mb.labeled(
                            "__m",
                            e.mb.loop(
                                e.seq(
                                    e.if_only(e.mb.operator_ge(e.v("__j"), e.v("__n")), e.mb.return_label("__m")),
                                    e.if_only(
                                        e.mb.operator_ge(
                                            e.mb.operator_add(_in(e, "pos"), e.v("__j")), e.fld(_in(e, "bytes"), "len")
                                        ),
                                        e.seq(e.mb.set(e.v("__match"), _false(e)), e.mb.return_label("__m")),
                                    ),
                                    e.if_only(
                                        e.not_(
                                            e.eq(
                                                e.call_m(
                                                    _in(e, "bytes"), "get", e.mb.operator_add(_in(e, "pos"), e.v("__j"))
                                                ),
                                                e.call_m(e.v("arg"), "get", e.v("__j")),
                                            )
                                        ),
                                        e.seq(e.mb.set(e.v("__match"), _false(e)), e.mb.return_label("__m")),
                                    ),
                                    e.incr(e.v("__j")),
                                )
                            ),
                        ),
                        e.if_only(
                            e.v("__match"),
                            e.seq(
                                e.mb.set(_in(e, "pos"), e.mb.operator_add(_in(e, "pos"), e.v("__n"))),
                                e.mb.return_label("__l"),
                            ),
                        ),
                        e.push(e.v("__out"), e.call_m(_in(e, "bytes"), "get", _in(e, "pos"))),
                        e.incr(_in(e, "pos")),
                    )
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    top.append(e.let("writer", e.def_object(e.v("d"), "inarybay writer")))
    top.append(e.object_impl(e.v("writer"), e.rec(p("out", _ubytes_t(e)))))
    _method(
        e, top, "writer", "write", _ubytes_t(e), None, e.foreach(e.v("arg"), "__b", e.push(_in(e, "out"), e.v("__b")))
    )
    _method(e, top, "writer", "bytes", e.tup(), _ubytes_t(e), e.seq(e.ret(_in(e, "out"))))
    # byte helpers
    _func(
        e,
        top,
        "zeros",
        _int(e),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.let("__i", e.int_of(0)),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(e.v("__i"), e.v("arg")), e.mb.return_label("__l")),
                        e.push(e.v("__out"), e.mb.as_(e.n(0), _ubyte(e))),
                        e.incr(e.v("__i")),
                    )
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # sublist((bytes, start, len))
    _func(
        e,
        top,
        "sublist",
        e.tup(_ubytes_t(e), _int(e), _int(e)),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.let("__i", e.int_of(0)),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(e.v("__i"), e.mb.field(e.v("arg"), e.n(2))), e.mb.return_label("__l")
                        ),
                        e.push(
                            e.v("__out"),
                            e.call_m(
                                e.mb.field(e.v("arg"), e.n(0)),
                                "get",
                                e.mb.operator_add(e.mb.field(e.v("arg"), e.n(1)), e.v("__i")),
                            ),
                        ),
                        e.incr(e.v("__i")),
                    )
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # copy_into((dest, start, src)): src's bytes into dest from start
    _func(
        e,
        top,
        "copy_into",
        e.tup(_ubytes_t(e), _int(e), _ubytes_t(e)),
        None,
        e.seq(
            e.let("__i", e.int_of(0)),
            e.foreach(
                e.mb.field(e.v("arg"), e.n(2)),
                "__b",
                e.seq(
                    e.call_m(
                        e.mb.field(e.v("arg"), e.n(0)),
                        "set",
                        e.tup(e.mb.operator_add(e.mb.field(e.v("arg"), e.n(1)), e.v("__i")), e.v("__b")),
                    ),
                    e.incr(e.v("__i")),
                ),
            ),
        ),
    )
    _func(
        e,
        top,
        "concat",
        e.tup(_ubytes_t(e), _ubytes_t(e)),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.foreach(e.mb.field(e.v("arg"), e.n(0)), "__b", e.push(e.v("__out"), e.v("__b"))),
            e.foreach(e.mb.field(e.v("arg"), e.n(1)), "__b", e.push(e.v("__out"), e.v("__b"))),
            e.ret(e.v("__out")),
        ),
    )
    _func(
        e,
        top,
        "bytes_eq",
        e.tup(_ubytes_t(e), _ubytes_t(e)),
        _bool(e),
        body(
            e,
            e.if_only(
                e.not_(
                    e.eq(e.fld(e.mb.field(e.v("arg"), e.n(0)), "len"), e.fld(e.mb.field(e.v("arg"), e.n(1)), "len"))
                ),
                ret_m(e, _false(e)),
            ),
            e.let("__i", e.int_of(0)),
            e.foreach(
                e.mb.field(e.v("arg"), e.n(0)),
                "__b",
                e.seq(
                    e.if_only(
                        e.not_(e.eq(e.v("__b"), e.call_m(e.mb.field(e.v("arg"), e.n(1)), "get", e.v("__i")))),
                        ret_m(e, _false(e)),
                    ),
                    e.incr(e.v("__i")),
                ),
            ),
            ret_m(e, _true(e)),
        ),
    )
    # int_from_bytes((bytes, start, len, big, signed)) -> long: the integer of `len` whole bytes from `start`
    _func(
        e,
        top,
        "int_from_bytes",
        e.tup(_ubytes_t(e), _int(e), _int(e), _bool(e), _bool(e)),
        _long(e),
        e.seq(
            e.let("__bytes", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__start", e.mb.field(e.v("arg"), e.n(1))),
            e.let("__len", e.mb.field(e.v("arg"), e.n(2))),
            e.let("__big", e.mb.field(e.v("arg"), e.n(3))),
            e.let("__v", e.mb.as_(e.n(0), _long(e))),
            e.let("__i", e.int_of(0)),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(e.v("__i"), e.v("__len")), e.mb.return_label("__l")),
                        # the byte at position i in significance order: big-endian the first byte is the most
                        # significant, little-endian the last
                        e.let(
                            "__at",
                            e.if_else(
                                e.v("__big"),
                                e.mb.operator_add(e.v("__start"), e.v("__i")),
                                e.mb.operator_sub(
                                    e.mb.operator_add(e.v("__start"), e.v("__len")),
                                    e.mb.operator_add(e.v("__i"), e.int_of(1)),
                                ),
                            ),
                        ),
                        e.mb.set(
                            e.v("__v"),
                            e.mb.operator_or(
                                e.mb.operator_shl(e.v("__v"), e.mb.as_(e.n(8), _long(e))),
                                e.call_m(e.call_m(e.v("__bytes"), "get", e.v("__at")), "wrap", _long(e)),
                            ),
                        ),
                        e.incr(e.v("__i")),
                    )
                ),
            ),
            # sign extension for a signed value narrower than 64 bits
            e.if_only(
                e.if_else(e.mb.field(e.v("arg"), e.n(4)), e.mb.operator_lt(e.v("__len"), e.int_of(8)), _false(e)),
                e.seq(
                    e.let(
                        "__sign",
                        e.mb.operator_shl(
                            e.mb.as_(e.n(1), _long(e)),
                            e.mb.operator_sub(
                                e.mb.operator_mul(e.call_m(e.v("__len"), "wrap", _long(e)), e.mb.as_(e.n(8), _long(e))),
                                e.mb.as_(e.n(1), _long(e)),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.mb.operator_and(e.v("__v"), e.v("__sign")), e.mb.as_(e.n(0), _long(e)))),
                        e.mb.set(
                            e.v("__v"),
                            e.mb.operator_sub(e.v("__v"), e.mb.operator_shl(e.v("__sign"), e.mb.as_(e.n(1), _long(e)))),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__v")),
        ),
    )
    # int_to_bytes((dest, start, len, big, value)): the low `len` bytes of `value` into dest
    _func(
        e,
        top,
        "int_to_bytes",
        e.tup(_ubytes_t(e), _int(e), _int(e), _bool(e), _long(e)),
        None,
        e.seq(
            e.let("__dest", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__start", e.mb.field(e.v("arg"), e.n(1))),
            e.let("__len", e.mb.field(e.v("arg"), e.n(2))),
            e.let("__big", e.mb.field(e.v("arg"), e.n(3))),
            e.let("__v", e.mb.field(e.v("arg"), e.n(4))),
            e.let("__i", e.int_of(0)),
            e.mb.labeled(
                "__l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(e.v("__i"), e.v("__len")), e.mb.return_label("__l")),
                        # byte i counted from the least significant
                        e.let(
                            "__at",
                            e.if_else(
                                e.v("__big"),
                                e.mb.operator_sub(
                                    e.mb.operator_add(e.v("__start"), e.v("__len")),
                                    e.mb.operator_add(e.v("__i"), e.int_of(1)),
                                ),
                                e.mb.operator_add(e.v("__start"), e.v("__i")),
                            ),
                        ),
                        e.call_m(
                            e.v("__dest"),
                            "set",
                            e.tup(
                                e.v("__at"),
                                e.call_m(
                                    e.mb.operator_and(e.v("__v"), e.mb.as_(e.n(255), _long(e))), "wrap", _ubyte(e)
                                ),
                            ),
                        ),
                        e.mb.set(e.v("__v"), e.mb.operator_ushr(e.v("__v"), e.mb.as_(e.n(8), _long(e)))),
                        e.incr(e.v("__i")),
                    )
                ),
            ),
        ),
    )
    # bits_from_byte((bytes, at, start_bits, len_bits)) -> long
    _func(
        e,
        top,
        "bits_from_byte",
        e.tup(_ubytes_t(e), _int(e), _int(e), _int(e)),
        _long(e),
        e.seq(
            e.let(
                "__b",
                e.call_m(
                    e.call_m(e.mb.field(e.v("arg"), e.n(0)), "get", e.mb.field(e.v("arg"), e.n(1))), "wrap", _long(e)
                ),
            ),
            e.let(
                "__mask",
                e.mb.operator_sub(
                    e.mb.operator_shl(
                        e.mb.as_(e.n(1), _long(e)), e.call_m(e.mb.field(e.v("arg"), e.n(3)), "wrap", _long(e))
                    ),
                    e.mb.as_(e.n(1), _long(e)),
                ),
            ),
            e.ret(
                e.mb.operator_and(
                    e.mb.operator_ushr(e.v("__b"), e.call_m(e.mb.field(e.v("arg"), e.n(2)), "wrap", _long(e))),
                    e.v("__mask"),
                )
            ),
        ),
    )
    # bits_to_byte((dest, at, start_bits, len_bits, value)): ors the value's low bits into the byte
    _func(
        e,
        top,
        "bits_to_byte",
        e.tup(_ubytes_t(e), _int(e), _int(e), _int(e), _long(e)),
        None,
        e.seq(
            e.let(
                "__mask",
                e.mb.operator_sub(
                    e.mb.operator_shl(
                        e.mb.as_(e.n(1), _long(e)), e.call_m(e.mb.field(e.v("arg"), e.n(3)), "wrap", _long(e))
                    ),
                    e.mb.as_(e.n(1), _long(e)),
                ),
            ),
            e.let(
                "__bits",
                e.mb.operator_shl(
                    e.mb.operator_and(e.mb.field(e.v("arg"), e.n(4)), e.v("__mask")),
                    e.call_m(e.mb.field(e.v("arg"), e.n(2)), "wrap", _long(e)),
                ),
            ),
            e.let(
                "__old",
                e.call_m(
                    e.call_m(e.mb.field(e.v("arg"), e.n(0)), "get", e.mb.field(e.v("arg"), e.n(1))), "wrap", _long(e)
                ),
            ),
            e.call_m(
                e.mb.field(e.v("arg"), e.n(0)),
                "set",
                e.tup(
                    e.mb.field(e.v("arg"), e.n(1)),
                    e.call_m(e.mb.operator_or(e.v("__old"), e.v("__bits")), "wrap", _ubyte(e)),
                ),
            ),
        ),
    )
    _func(
        e,
        top,
        "utf8",
        _str(e),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(_ubyte(e))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "__sb",
                e.push(e.v("__out"), e.call_m(e.v("__sb"), "wrap", _ubyte(e))),
            ),
            e.ret(e.v("__out")),
        ),
    )
    _func(
        e,
        top,
        "text",
        _ubytes_t(e),
        _str(e),
        e.seq(
            e.let("__signed", e.list_new(e.mb.types_byte())),
            e.foreach(e.v("arg"), "__b", e.push(e.v("__signed"), e.call_m(e.v("__b"), "wrap", e.mb.types_byte()))),
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__signed")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", throw("utf8", "text that is not UTF-8")),
                )
            ),
        ),
        throws=True,
    )
    for name, builtin, in_t, out_t in [
        ("double_from_bits", "double_from_bits", _long(e), e.types_double()),
        ("double_to_bits", "double_to_bits", e.types_double(), _long(e)),
        ("float_from_bits", "float_from_bits", _int(e), e.types_float()),
        ("float_to_bits", "float_to_bits", e.types_float(), _int(e)),
    ]:
        _func(e, top, name, in_t, out_t, e.seq(e.ret(e.call(e.eval_builtin(builtin), e.v("arg")))))


# --- the codec and its states ---


def _codec_obj(e, top):
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    top.append(e.let("codec", e.def_object(e.v("d"), "inarybay codec")))
    top.append(
        e.object_impl(
            e.v("codec"),
            e.rec(
                p("schema", _ib(e, "schema_type")),
                p("graph", e.fld(e.v("tmd"), "graph", "type")),
                p("readers", value_map_t),
                p("writers", value_map_t),
                p("states", type_map_t),
                p("scopes", e.map_type(e.mb.types_constkey(), _ib(e, "scope_type"))),
                p("nodes", e.map_type(e.mb.types_constkey(), _ib(e, "node_type"))),
            ),
        )
    )
    _getters(e, top, "codec", [("schema", _ib(e, "schema_type")), ("graph", e.fld(e.v("tmd"), "graph", "type"))])
    # scopes and nodes by their uid (as a constkey): what generated code names them by (a record does not lift
    # into code; a key does)
    _method(
        e,
        top,
        "codec",
        "scope_by",
        e.mb.types_constkey(),
        _ib(e, "scope_type"),
        e.seq(e.ret(e.call_m(_in(e, "scopes"), "get", e.v("arg")))),
    )
    _method(
        e,
        top,
        "codec",
        "node_by",
        e.mb.types_constkey(),
        _ib(e, "node_type"),
        e.seq(e.ret(e.call_m(_in(e, "nodes"), "get", e.v("arg")))),
    )
    _method(
        e,
        top,
        "codec",
        "scopes_map",
        e.tup(),
        e.map_type(e.mb.types_constkey(), _ib(e, "scope_type")),
        e.seq(e.ret(_in(e, "scopes"))),
    )
    _method(
        e,
        top,
        "codec",
        "nodes_map",
        e.tup(),
        e.map_type(e.mb.types_constkey(), _ib(e, "node_type")),
        e.seq(e.ret(_in(e, "nodes"))),
    )

    def lookup_in(map_name, key, what):
        return gen.map_lookup(e, _in(e, map_name), key, _panic(e, e.s(what + " is not of this codec")))

    _method(e, top, "codec", "reader", _str(e), e.mb.eval_value(), lookup_in("readers", e.v("arg"), "the prefix"))
    _method(e, top, "codec", "writer", _str(e), e.mb.eval_value(), lookup_in("writers", e.v("arg"), "the prefix"))
    _method(
        e,
        top,
        "codec",
        "state",
        _ib(e, "scope_type"),
        e.mb.eval_type(),
        lookup_in("states", e.fld(e.v("arg"), "uid"), "the scope"),
    )
    _method(e, top, "codec", "states_map", e.tup(), type_map_t, e.seq(e.ret(_in(e, "states"))))
    _method(e, top, "codec", "readers_map", e.tup(), value_map_t, e.seq(e.ret(_in(e, "readers"))))
    _method(e, top, "codec", "writers_map", e.tup(), value_map_t, e.seq(e.ret(_in(e, "writers"))))


def _state_field_type(e, top):
    """`state_field_type((codec, node))` -> option(type): the type of a node's state field: bytes, the node's
    data type, or none for a node without a value."""
    _func(
        e,
        top,
        "state_field_type",
        e.tup(t(e, "codec"), _ib(e, "node_type")),
        e.call(e.mb.types_option(), e.mb.eval_type()),
        e.seq(
            e.let("__c", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__n", e.mb.field(e.v("arg"), e.n(1))),
            e.let("__ot", e.call(e.mb.types_option(), e.mb.eval_type())),
            e.ret(
                _kind(
                    e,
                    e.v("__n"),
                    "__k",
                    e.call_m(e.v("__ot"), "none", e.tup()),
                    *[
                        p(tag, e.call_m(e.v("__ot"), "some", e.mb.as_(_ubytes_t(e), e.mb.eval_type())))
                        for tag in BYTE_KINDS
                    ],
                    *[
                        p(
                            tag,
                            e.call_m(
                                e.v("__ot"),
                                "some",
                                e.call_m(e.call_m0(e.v("__c"), "graph"), "type_of", _node_ref(e, e.v("__n"))),
                            ),
                        )
                        for tag in VALUE_KINDS
                    ],
                )
            ),
        ),
    )


def _traversals(e, top):
    """`visit_read((node, seen, order, pres))` and `visit_write(...)`: the crate's traversals as host functions
    appending the nodes to `order` after their dependencies (`pres` a parallel list of false here: the write
    traversal's pre-write entries, true, are pushed by `gen_write_scope` before it runs)."""
    node_t = _ib(e, "node_type")
    seen_t = e.map_type(e.mb.types_constkey(), e.mb.builtin("types", "bool_box"))
    for name, deps, pre in [("visit_read", "read_deps", False), ("visit_write", "write_deps", True)]:
        n = e.mb.field(e.v("arg"), e.n(0))
        seen = e.mb.field(e.v("arg"), e.n(1))
        order = e.mb.field(e.v("arg"), e.n(2))
        pres = e.mb.field(e.v("arg"), e.n(3))
        _func(
            e,
            top,
            name,
            e.tup(node_t, seen_t, e.list_type(node_t), e.list_type(_bool(e))),
            None,
            e.mb.labeled(
                "__visit",
                e.seq(
                    e.let("__k", _key(e, e.fld(n, "uid"))),
                    e.if_only(e.call_m(seen, "has", e.v("__k")), e.mb.return_label("__visit")),
                    e.call_m(seen, "put", e.tup(e.v("__k"), _true(e))),
                    e.foreach(
                        e.call(e.lower(e.v(deps)), n),
                        "__d",
                        e.call(e.lower(e.v(name)), e.tup(e.v("__d"), seen, order, pres)),
                    ),
                    e.push(order, n),
                    e.push(pres, _false(e)),
                ),
            ),
        )


def _host_staged(e, expr):
    """`staged_in` for a failing runtime helper (`_func(..., fails=True)`): its compile errors leave the helper."""
    return must_ok(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def _state_access(e, top):
    """The host helpers over state values in generated code, each taking `{xx, loc, ...}`: `state_for` (the state
    of the scope a node belongs to, reached from the current scope's state through `parent`), `node_value` (a
    node's value, its option field unwrapped), `set_node` (the code storing a value in a node's field)."""
    node_t = _ib(e, "node_type")
    scope_t = _ib(e, "scope_type")
    cve_t = e.mb.types_cve()
    ctx = [p("xx", e.mb.builtin("types", "expr_context")), p("loc", e.mb.builtin("types", "qexpr_id"))]

    def arg(name):
        return e.fld(e.v("arg"), name)

    _func(
        e,
        top,
        "state_for",
        e.rec(*ctx, p("scope", scope_t), p("node", node_t), p("st", cve_t)),
        cve_t,
        e.seq(
            e.let("__cvs", e.list_new(cve_t, arg("st"))),
            e.let("__at", arg("scope")),
            e.let("__target", e.fld(arg("node"), "scope", "uid")),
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
                                    e.call_m(
                                        e.v("__cvs"),
                                        "set",
                                        e.tup(
                                            e.int_of(0),
                                            _host_staged(
                                                e,
                                                e.match_of(
                                                    e.mb.field(
                                                        graft(e, e.call_m(e.v("__cvs"), "get", e.int_of(0))),
                                                        e.s("parent"),
                                                    ),
                                                    "__ps",
                                                    None,
                                                    p("some", e.v("__ps")),
                                                    p(
                                                        "none",
                                                        _panic(e, e.s("a nested scope's state without its parent")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    e.mb.set(e.v("__at"), e.fld(e.v("__esc"), "parent")),
                                ),
                            ),
                            p(
                                "none",
                                _panic(
                                    e,
                                    e.s("the node "),
                                    e.fld(arg("node"), "id"),
                                    e.s(" is not in a scope the code can see"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            e.ret(e.call_m(e.v("__cvs"), "get", e.int_of(0))),
        ),
        fails=True,
    )
    _func(
        e,
        top,
        "node_value",
        e.rec(*ctx, p("scope", scope_t), p("node", node_t), p("st", cve_t)),
        cve_t,
        e.seq(
            e.let("__sc", e.call(e.lower(e.v("state_for")), e.v("arg"))),
            e.let("__id", e.fld(arg("node"), "id")),
            e.ret(_host_staged(e, _unwrap_field(e, graft(e, e.v("__sc")), _lo(e, "__id"), _lo(e, "__id")))),
        ),
        fails=True,
    )
    _func(
        e,
        top,
        "set_node",
        e.rec(
            *ctx, p("codec", t(e, "codec")), p("scope", scope_t), p("node", node_t), p("st", cve_t), p("value", cve_t)
        ),
        cve_t,
        e.seq(
            e.let(
                "__sc",
                e.call(e.lower(e.v("state_for")), e.rec(*[p(k, arg(k)) for k in ["xx", "loc", "scope", "node", "st"]])),
            ),
            e.let("__id", e.fld(arg("node"), "id")),
            e.let(
                "__ft",
                e.match_of(
                    e.call(e.lower(e.v("state_field_type")), e.tup(arg("codec"), arg("node"))),
                    "__t",
                    None,
                    p("some", e.v("__t")),
                    p("none", _panic(e, e.s("the node "), e.fld(arg("node"), "id"), e.s(" holds no value"))),
                ),
            ),
            e.ret(
                _host_staged(
                    e,
                    e.mb.set(
                        e.mb.field(graft(e, e.v("__sc")), _lo(e, "__id")),
                        e.call_m(e.call(e.mb.types_option(), _lo(e, "__ft")), "some", graft(e, arg("value"))),
                    ),
                )
            ),
        ),
        fails=True,
    )


# --- generation ---


def _ctx_rec(e, scope, node, st, codec=None, value=None):
    """The record a state helper takes, in a constant function's body."""
    fields = [p("xx", xx(e)), p("loc", loc(e)), p("scope", scope), p("node", node), p("st", st)]
    if codec is not None:
        fields.insert(2, p("codec", codec))
    if value is not None:
        fields.append(p("value", value))
    return e.rec(*fields)


def _helpers(e):
    """Host lets binding the lowered state helpers once, at the top of a node-generating body: a `lower` nested in
    a graft inside a stage would bind to that stage, so grafted expressions use these locals."""
    return [
        e.let("nv", e.lower(e.v("node_value"))),
        e.let("sv", e.lower(e.v("set_node"))),
        e.let("sf", e.lower(e.v("state_for"))),
    ]


def _val(e, node):
    """Host: the cve of `node`'s value in the current scope (`scope`, `st` bound)."""
    return unwrap_cve_m(e, e.call(e.v("nv"), _ctx_rec(e, e.v("scope"), node, e.v("st"))))


def _setv_er(e, node, value_cv):
    """Host: the code storing `value_cv` in `node`'s field, an eresult."""
    return e.call(e.v("sv"), _ctx_rec(e, e.v("scope"), node, e.v("st"), codec=e.v("codec"), value=value_cv))


def _setv(e, node, value_cv):
    """Host: the code storing `value_cv` in `node`'s field."""
    return unwrap_cve_m(e, _setv_er(e, node, value_cv))


def _set_in(e, st_var, id_var, type_var, value_expr):
    """In a snippet: stores `value_expr` in the node field `id_var` of the state cve bound as `st_var` (host
    lets made before the snippet: a nested host snippet inside a stage would bind its lowers to the stage)."""
    return e.mb.set(
        e.mb.field(graft(e, e.v(st_var)), _lo(e, id_var)),
        e.call_m(e.call(e.mb.types_option(), _lo(e, type_var)), "some", value_expr),
    )


def _state_cv(e, node):
    """Host: the cve of the state holding `node`'s field, from the current scope's `st`."""
    return unwrap_cve_m(e, e.call(e.v("sf"), _ctx_rec(e, e.v("scope"), node, e.v("st"))))


def _node_type(e, node):
    """Host: a node's state field type (the data type)."""
    return e.match_of(
        e.call(e.lower(e.v("state_field_type")), e.tup(e.v("codec"), node)),
        "__t",
        None,
        p("some", e.v("__t")),
        p("none", _panic(e, e.s("the node "), e.fld(node, "id"), e.s(" holds no value"))),
    )


def _staged_or(e, expr, fail):
    """Host: the code value of the staged `expr` (in the caller's context); its errors leave by `fail`."""
    return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail)


def _const_none(e, elem_type_var, fail):
    """Host: the cve of the `none` of the option over the type bound as `elem_type_var` (its errors leave by `fail`).
    Every field of a state's initial record is a constant like this one (and the offset the constant 0), so the cast
    to the state type materializes them all as run-time values; a record mixing run-time and constant fields would
    keep the constants held, and a read of one would fold at compile time."""
    return _staged_or(e, e.call_m(e.call(e.mb.types_option(), _lo(e, elem_type_var)), "none", e.tup()), fail)


def _gen_state_init(e, top):
    """`gen_state_init((codec, scope))`: the code value of a fresh state of the scope: every node field none, the
    offset 0, the parent none (a variant scope's arm sets it). Every field is staged before any failure leaves, so
    the errors of all of them are the call's."""

    def put(label, key, value):
        """The statement putting the field `key` of the code value `value(fail)` (its errors gathered, leaving the
        block `label`)."""
        fail = tm.fail_collect(e, "__sic", e.mb.return_label(label))
        return e.mb.labeled(
            label,
            e.seq(e.call_m(e.v("fields"), "put", e.tup(key, e.eresult_ok(e.mb.types_cve(), value(fail))))),
        )

    _cf_impl(
        e,
        top,
        "gen_state_init_b",
        body(
            e,
            *_args(e, "gen_state_init", [("codec", _codec_spec(e)), ("scope", "scope")]),
            e.let("fields", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            tm.gather_let(e, "__sic"),
            put("__si_off", _key(e, e.s("offset")), lambda fail: _staged_or(e, e.n(0), fail)),
            e.match_of(
                e.fld(e.v("scope"), "escape"),
                "__esc",
                None,
                p(
                    "some",
                    e.seq(
                        e.let("pst", e.call_m(e.v("codec"), "state", e.fld(e.v("__esc"), "parent"))),
                        put("__si_par", _key(e, e.s("parent")), lambda fail: _const_none(e, "pst", fail)),
                    ),
                ),
                p("none", e.seq()),
            ),
            e.foreach(
                e.fld(e.v("scope"), "nodes"),
                "n",
                e.seq(
                    e.match_of(
                        e.call(e.lower(e.v("state_field_type")), e.tup(e.v("codec"), e.v("n"))),
                        "ft",
                        None,
                        p(
                            "some",
                            put("__si_node", _key(e, e.fld(e.v("n"), "id")), lambda fail: _const_none(e, "ft", fail)),
                        ),
                        p("none", e.seq()),
                    ),
                    _kind(
                        e,
                        e.v("n"),
                        "__ck",
                        e.seq(),
                        p(
                            "custom",
                            e.if_only(
                                e.mb.operator_gt(e.fld(e.fld(e.v("__ck"), "serials"), "len"), e.int_of(1)),
                                e.seq(
                                    e.let("pt", _parts_type(e, e.fld(e.v("__ck"), "serials"))),
                                    put(
                                        "__si_parts",
                                        _key(e, e.cat(e.fld(e.v("n"), "id"), e.s("__parts"))),
                                        lambda fail: _const_none(e, "pt", fail),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(e, "__sic", tm.fail_ret(e)),
            _ret_code(
                e,
                unwrap_cve_m(
                    e,
                    cast_value(
                        e,
                        xx(e),
                        loc(e),
                        e.call_m(e.v("codec"), "state", e.v("scope")),
                        cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
                    ),
                ),
            ),
        ),
    )


def _gen_scopes(e, top):
    """`gen_read_scope((codec, scope, r, st))` and `gen_write_scope((codec, scope, w, st))`: the scope's nodes'
    code in traversal order."""
    node_t = e.lower(_ib(e, "node_type"))
    for name, visit, roots, node_fn, io in [
        ("gen_read_scope", "visit_read", "read", "gen_read_node", "r"),
        ("gen_write_scope", "visit_write", "write", "gen_write_node", "w"),
    ]:
        seen = e.map_new(e.mb.types_constkey(), e.mb.builtin("types", "bool_box"))
        if roots == "read":
            root_stmts = [
                e.match_of(
                    e.fld(e.v("scope"), "root"),
                    "__r",
                    None,
                    p("some", e.call(e.lower(e.v(visit)), e.tup(e.v("__r"), e.v("seen"), e.v("order"), e.v("pres")))),
                    p("none", e.seq()),
                ),
                e.foreach(
                    e.fld(e.v("scope"), "extra_roots"),
                    "__x",
                    e.call(e.lower(e.v(visit)), e.tup(e.v("__x"), e.v("seen"), e.v("order"), e.v("pres"))),
                ),
                e.foreach(
                    e.fld(_sroot_kind(e, e.v("scope")), "sub_segments"),
                    "__x",
                    e.call(e.lower(e.v(visit)), e.tup(e.v("__x"), e.v("seen"), e.v("order"), e.v("pres"))),
                ),
            ]
        else:
            # every fixed range's buffer is allocated first: a node of an enum variant's scope may write into a
            # range of this scope, and the enum's write precedes the range's own in the traversal (the crate
            # allocates at the range's first visit, which can come after the enum's code)
            root_stmts = [
                e.foreach(
                    e.fld(e.v("scope"), "nodes"),
                    "__x",
                    _kind(
                        e,
                        e.v("__x"),
                        "__fk",
                        e.seq(),
                        p("fixed_range", e.seq(e.push(e.v("order"), e.v("__x")), e.push(e.v("pres"), _true(e)))),
                    ),
                ),
                e.foreach(
                    e.fld(e.v("scope"), "serial_extra_roots"),
                    "__x",
                    e.call(e.lower(e.v(visit)), e.tup(e.v("__x"), e.v("seen"), e.v("order"), e.v("pres"))),
                ),
                e.call(e.lower(e.v(visit)), e.tup(_sroot(e, e.v("scope")), e.v("seen"), e.v("order"), e.v("pres"))),
            ]
        _cf_impl(
            e,
            top,
            name + "_b",
            body(
                e,
                *_args(e, name, [("codec", _codec_spec(e)), ("scope", "scope"), (io, None), ("st", None)]),
                e.let("seen", seen),
                e.let("order", e.call_m(e.list_type(node_t), "new", e.tup())),
                e.let("pres", e.list_new(_bool(e))),
                *root_stmts,
                e.let("codes", e.list_new(code_t(e))),
                e.let("i", e.int_of(0)),
                # every node's code is staged before any failure leaves: the errors of all of them are the scope's
                tm.gather_let(e, "__gsc"),
                e.foreach(
                    e.v("order"),
                    "n",
                    e.seq(
                        e.let("pre", e.call_m(e.v("pres"), "get", e.v("i"))),
                        e.mb.labeled(
                            "__gsn",
                            e.seq(
                                _push_code(
                                    e,
                                    "codes",
                                    _staged_or(
                                        e,
                                        _gen(
                                            e,
                                            node_fn,
                                            _lo(e, "codec"),
                                            _lo_key(e, "scope"),
                                            _lo_key(e, "n"),
                                            graft(e, e.v(io)),
                                            graft(e, e.v("st")),
                                            *([_lo(e, "pre")] if roots == "write" else []),
                                        ),
                                        tm.fail_collect(e, "__gsc", e.mb.return_label("__gsn")),
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.v("i")),
                    ),
                ),
                tm.fail_gathered(e, "__gsc", tm.fail_ret(e)),
                _ret_code(e, _seq_codes(e, e.v("codes"))),
            ),
        )


def _sroot(e, scope):
    return e.match_of(
        e.fld(scope, "serial_root"),
        "__sr",
        None,
        p("some", e.v("__sr")),
        p("none", _panic(e, e.s("a scope without a serial root"))),
    )


def _sroot_kind(e, scope):
    return _kind(e, _sroot(e, scope), "__sk", _panic(e, e.s("not a serial root")), p("serial", e.v("__sk")))


def _rt_call(e, name, *args):
    """A call of a runtime helper from generated code (its function lowered from the module)."""
    return _rt(e, name, *args)


def _gen_read_node(e, top):
    """`gen_read_node((codec, scope, node, r, st))`: one node's read code."""
    k = e.v("__k")
    r = graft(e, e.v("r"))
    st = graft(e, e.v("st"))
    offset = e.mb.field(st, e.s("offset"))
    nothing = staged_in(e, e.seq())

    def val(node):
        return graft(e, _val(e, node))

    def setv_stmt(node, value_expr):
        """Host: the code storing the snippet value `value_expr` (an expression over grafts) in `node`."""
        return _setv(e, node, staged_in(e, value_expr))

    def code(cv):
        return _ret_code(e, cv)

    def snippet(expr):
        return staged_in(e, expr)

    def read_n(n_expr):
        return e.match_of(
            e.call_m(r, "read", n_expr),
            "__rb",
            None,
            p("some", e.v("__rb")),
            p("none", _throw(e, "eof", _dyn(e, "the input ended early"))),
        )

    def bump(n_expr):
        return e.mb.set(offset, e.mb.operator_add(offset, n_expr))

    def wrap(expr, type_bind):
        return e.call_m(expr, "wrap", _lo(e, type_bind))

    align_pad = e.mb.operator_mod(
        e.mb.operator_sub(_lo(e, "al"), e.mb.operator_mod(e.mb.operator_add(offset, _lo(e, "sh")), _lo(e, "al"))),
        _lo(e, "al"),
    )
    int_read = e.if_else(
        _lo(e, "bitfield"),
        _rt_call(e, "bits_from_byte", val(e.fld(k, "serial")), _lo(e, "sb"), _lo(e, "si"), _lo(e, "li")),
        _rt_call(
            e, "int_from_bytes", val(e.fld(k, "serial")), _lo(e, "sb"), _lo(e, "lb"), _lo(e, "big"), _lo(e, "signed")
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_read_node_b",
        body(
            e,
            *_args(
                e,
                "gen_read_node",
                [("codec", _codec_spec(e)), ("scope", "scope"), ("node", "node"), ("r", None), ("st", None)],
            ),
            e.let("g", e.call_m0(e.v("codec"), "graph")),
            e.let("nid", e.fld(e.v("node"), "id")),
            e.let("int_t", _int(e)),
            *_helpers(e),
            _kind(
                e,
                e.v("node"),
                "__k",
                code(nothing),
                p(
                    "align",
                    e.seq(
                        e.let("al", e.fld(k, "alignment")),
                        e.let("sh", e.fld(k, "shift")),
                        code(snippet(e.seq(e.let("__pad", align_pad), read_n(e.v("__pad")), bump(e.v("__pad"))))),
                    ),
                ),
                p(
                    "fixed_range",
                    e.seq(
                        e.let("ln", e.fld(k, "len_bytes")),
                        e.let(
                            "__bytes",
                            snippet(
                                e.mb.labeled(
                                    "__b",
                                    e.seq(
                                        e.let("__v", read_n(_lo(e, "ln"))),
                                        bump(_lo(e, "ln")),
                                        e.mb.return_to("__b", e.v("__v")),
                                    ),
                                )
                            ),
                        ),
                        code(_setv(e, e.v("node"), e.v("__bytes"))),
                    ),
                ),
                p(
                    "fixed_bytes",
                    e.seq(
                        e.let("start", e.fld(k, "start")),
                        e.let("ln", e.fld(k, "len")),
                        code(
                            setv_stmt(
                                e.v("node"),
                                _rt_call(e, "sublist", val(e.fld(k, "serial")), _lo(e, "start"), _lo(e, "ln")),
                            )
                        ),
                    ),
                ),
                p(
                    "int",
                    e.seq(
                        e.let("bitfield", e.eq(e.fld(k, "len_bytes"), e.int_of(0))),
                        e.let("sb", e.fld(k, "start_bytes")),
                        e.let("si", e.fld(k, "start_bits")),
                        e.let("lb", e.fld(k, "len_bytes")),
                        e.let("li", e.fld(k, "len_bits")),
                        e.let("big", e.fld(k, "big")),
                        e.let("signed", e.fld(k, "signed")),
                        e.let("it", _node_type(e, e.v("node"))),
                        code(setv_stmt(e.v("node"), wrap(int_read, "it"))),
                    ),
                ),
                p(
                    "dynamic_bytes",
                    code(
                        setv_stmt(
                            e.v("node"),
                            e.mb.labeled(
                                "__b",
                                e.seq(
                                    e.let("__n", wrap(val(e.fld(k, "len")), "int_t")),
                                    e.let("__v", read_n(e.v("__n"))),
                                    bump(e.v("__n")),
                                    e.mb.return_to("__b", e.v("__v")),
                                ),
                            ),
                        )
                    ),
                ),
                p(
                    "delimited_bytes",
                    e.seq(
                        e.let("delim", e.fld(k, "delimiter")),
                        code(
                            setv_stmt(
                                e.v("node"),
                                e.mb.labeled(
                                    "__b",
                                    e.seq(
                                        e.let("__v", e.call_m(r, "read_delimited", _lo(e, "delim"))),
                                        bump(
                                            e.mb.operator_add(e.fld(e.v("__v"), "len"), e.fld(_lo(e, "delim"), "len"))
                                        ),
                                        e.mb.return_to("__b", e.v("__v")),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                p(
                    "remaining_bytes",
                    code(
                        setv_stmt(
                            e.v("node"),
                            e.mb.labeled(
                                "__b",
                                e.seq(
                                    e.let("__v", e.call_m(r, "read_all", e.tup())),
                                    bump(e.fld(e.v("__v"), "len")),
                                    e.mb.return_to("__b", e.v("__v")),
                                ),
                            ),
                        )
                    ),
                ),
                p(
                    "dynamic_array",
                    e.seq(
                        e.let("elem", e.fld(k, "element")),
                        e.let("eroot", _unwrap_host(e, e.fld(e.v("elem"), "root"), "an array's scope has no root")),
                        e.let("erid", e.fld(e.v("eroot"), "id")),
                        e.let("et", e.call_m(e.v("g"), "type_of", _node_ref(e, e.v("eroot")))),
                        e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "elem")))),
                        code(
                            setv_stmt(
                                e.v("node"),
                                e.mb.labeled(
                                    "__arr",
                                    e.seq(
                                        e.let("__out", e.call_m(e.list_type(_lo(e, "et")), "new", e.tup())),
                                        e.let("__n", wrap(val(e.fld(k, "len")), "int_t")),
                                        e.let("__i", e.int_of(0)),
                                        e.mb.labeled(
                                            "__l",
                                            e.mb.loop(
                                                e.seq(
                                                    e.if_only(
                                                        e.mb.operator_ge(e.v("__i"), e.v("__n")),
                                                        e.mb.return_label("__l"),
                                                    ),
                                                    e.let("__st2", graft(e, e.v("init"))),
                                                    _gen(
                                                        e,
                                                        "gen_read_scope",
                                                        _lo(e, "codec"),
                                                        _lo_key(e, "elem"),
                                                        r,
                                                        e.v("__st2"),
                                                    ),
                                                    e.push(
                                                        e.v("__out"),
                                                        _unwrap_field(e, e.v("__st2"), _lo(e, "erid"), _lo(e, "erid")),
                                                    ),
                                                    e.incr(e.v("__i")),
                                                )
                                            ),
                                        ),
                                        e.mb.return_to("__arr", e.v("__out")),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                p("enum_", e.seq(*_read_enum(e))),
                p(
                    "const_int",
                    e.seq(
                        e.let("expect", e.fld(k, "expect")),
                        e.let("it", _node_type(e, e.fld(k, "serial"))),
                        code(
                            snippet(
                                e.if_only(
                                    e.not_(e.eq(val(e.fld(k, "serial")), e.mb.as_(_lo(e, "expect"), _lo(e, "it")))),
                                    _throw(e, "magic", e.cat(e.s("magic value mismatch at "), _lo(e, "nid"))),
                                )
                            )
                        ),
                    ),
                ),
                p(
                    "const_bytes",
                    e.seq(
                        e.let("expect", e.fld(k, "expect")),
                        code(
                            snippet(
                                e.if_only(
                                    e.not_(_rt_call(e, "bytes_eq", val(e.fld(k, "serial")), _lo(e, "expect"))),
                                    _throw(e, "magic", e.cat(e.s("magic value mismatch at "), _lo(e, "nid"))),
                                )
                            )
                        ),
                    ),
                ),
                p("custom", e.seq(*_read_custom(e))),
                p("obj", e.seq(*_read_obj(e))),
                p(
                    "bool_",
                    e.seq(
                        e.let("it", _node_type(e, e.fld(k, "serial"))),
                        code(
                            setv_stmt(
                                e.v("node"), e.mb.operator_ne(val(e.fld(k, "serial")), e.mb.as_(e.n(0), _lo(e, "it")))
                            )
                        ),
                    ),
                ),
                p(
                    "float_",
                    e.seq(
                        e.let("big", e.fld(k, "big")),
                        e.let("wide", e.eq(e.fld(k, "bits"), e.int_of(64))),
                        e.let("ln", e.mb.operator_div(e.fld(k, "bits"), e.int_of(8))),
                        e.let(
                            "__bits",
                            snippet(
                                _rt_call(
                                    e,
                                    "int_from_bytes",
                                    val(e.fld(k, "serial")),
                                    e.int_of(0),
                                    _lo(e, "ln"),
                                    _lo(e, "big"),
                                    e.mb.as_(e.b(False), _bool(e)),
                                )
                            ),
                        ),
                        e.if_else(
                            e.v("wide"),
                            code(setv_stmt(e.v("node"), _rt_call(e, "double_from_bits", graft(e, e.v("__bits"))))),
                            code(
                                setv_stmt(
                                    e.v("node"),
                                    _rt_call(
                                        e, "float_from_bits", e.call_m(graft(e, e.v("__bits")), "wrap", _lo(e, "int_t"))
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
                p("string_utf8", code(setv_stmt(e.v("node"), _rt_call(e, "text", val(e.fld(k, "serial")))))),
            ),
        ),
    )


def _unwrap_host(e, opt, what):
    return e.match_of(opt, "__o", None, p("some", e.v("__o")), p("none", _panic(e, e.s(what))))


def _read_enum(e):
    """Host statements (in gen_read_node, `__k` the enum payload) returning the enum's read code."""
    k = e.v("__k")
    r = graft(e, e.v("r"))
    make = _up(e, e.fld(e.v("tmd"), "make"))
    tag = graft(e, _val(e, e.fld(k, "tag")))

    def payload_expr():
        """The variant scope's root value (`()` without a root) as the union's payload."""
        return e.if_else(
            _lo(e, "has_root"),
            _unwrap_field(e, e.v("__st2"), _lo(e, "rid"), _lo(e, "rid")),
            e.tup(),
        )

    def store():
        """In the level's snippet: the union of the variant `vh` over the payload read into `__st2`, stored."""
        return _set_in(e, "nsc", "nid", "nt", e.call(make, e.tup(_lo(e, "g"), _lo(e, "vh"), payload_expr())))

    return [
        e.let("tt", _node_type(e, e.fld(k, "tag"))),
        e.let("pst", e.call_m(e.v("codec"), "state", e.v("scope"))),
        e.let("nsc", _state_cv(e, e.v("node"))),
        e.let("nt", _node_type(e, e.v("node"))),
        e.let("rest", e.list_new(e.mb.types_cve())),
        # the end of the chain: the default variant, or the error
        e.match_of(
            e.fld(k, "default"),
            "__d",
            None,
            p(
                "some",
                e.seq(
                    e.let("vs", e.fld(e.v("__d"), "element")),
                    e.let("vh", e.fld(e.v("__d"), "variant")),
                    e.let("did", e.fld(e.fld(e.v("__d"), "tag"), "id")),
                    *_variant_lets(e),
                    e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "vs")))),
                    e.push(
                        e.v("rest"),
                        staged_in(
                            e,
                            e.seq(
                                e.let("__st2", graft(e, e.v("init"))),
                                e.mb.set(
                                    e.mb.field(e.v("__st2"), e.s("parent")),
                                    e.call_m(e.call(e.mb.types_option(), _lo(e, "pst")), "some", graft(e, e.v("st"))),
                                ),
                                # the dummy tag node takes the tag value
                                e.mb.set(
                                    e.mb.field(e.v("__st2"), _lo(e, "did")),
                                    e.call_m(e.call(e.mb.types_option(), _lo(e, "tt")), "some", tag),
                                ),
                                _gen(e, "gen_read_scope", _lo(e, "codec"), _lo_key(e, "vs"), r, e.v("__st2")),
                                store(),
                            ),
                        ),
                    ),
                ),
            ),
            p(
                "none",
                e.push(
                    e.v("rest"), staged_in(e, _throw(e, "tag", e.cat(e.s("unknown variant tag at "), _lo(e, "nid"))))
                ),
            ),
        ),
        e.foreach(
            e.fld(k, "variants"),
            "vr",
            e.seq(
                e.let("vs", e.fld(e.v("vr"), "element")),
                e.let("vh", e.fld(e.v("vr"), "variant")),
                e.let("tv", e.fld(e.v("vr"), "tag_value")),
                *_variant_lets(e),
                e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "vs")))),
                e.call_m(
                    e.v("rest"),
                    "set",
                    e.tup(
                        e.int_of(0),
                        staged_in(
                            e,
                            e.if_else(
                                e.eq(tag, e.mb.as_(_lo(e, "tv"), _lo(e, "tt"))),
                                e.seq(
                                    e.let("__st2", graft(e, e.v("init"))),
                                    e.mb.set(
                                        e.mb.field(e.v("__st2"), e.s("parent")),
                                        e.call_m(
                                            e.call(e.mb.types_option(), _lo(e, "pst")), "some", graft(e, e.v("st"))
                                        ),
                                    ),
                                    _gen(e, "gen_read_scope", _lo(e, "codec"), _lo_key(e, "vs"), r, e.v("__st2")),
                                    store(),
                                ),
                                graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _ret_code(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
    ]


def _variant_lets(e):
    """Host lets for a variant scope `vs`: `has_root` and `rid` (the root's id, "" without one)."""
    return [
        e.let(
            "has_root",
            e.match_of(e.fld(e.v("vs"), "root"), "__r", None, p("some", _true(e)), p("none", _false(e))),
        ),
        e.let(
            "rid",
            e.match_of(
                e.fld(e.v("vs"), "root"), "__r", None, p("some", e.fld(e.v("__r"), "id")), p("none", e.cat(e.s("")))
            ),
        ),
    ]


def _read_custom(e):
    """Host statements returning a custom node's read code: `read` applied to the serial values (one, or a tuple
    of them)."""
    k = e.v("__k")
    return [
        e.let("fn", cv_of(e, code_none(e, loc(e)), e.fld(k, "read"))),
        e.let("n", e.fld(e.fld(k, "serials"), "len")),
        e.let(
            "argcv",
            e.if_else(
                e.eq(e.v("n"), e.int_of(1)),
                _val(e, e.call_m(e.fld(k, "serials"), "get", e.int_of(0))),
                _tuple_of_values(e, e.fld(k, "serials")),
            ),
        ),
        _ret_code(e, _setv(e, e.v("node"), staged_in(e, e.call(graft(e, e.v("fn")), graft(e, e.v("argcv")))))),
    ]


def _tuple_of_values(e, nodes):
    """Host: the cve of the tuple of the nodes' values (a record value keyed 0..n-1 over their cves, their codes
    sequenced)."""
    return e.mb.labeled(
        "__tv",
        e.seq(
            e.let("__parts", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            e.let("__codes", e.list_new(code_t(e))),
            e.let("__i", e.int_of(0)),
            e.foreach(
                nodes,
                "__s",
                e.seq(
                    e.let("__cv", _val(e, e.v("__s"))),
                    e.push(e.v("__codes"), cve_code(e, e.v("__cv"))),
                    e.call_m(
                        e.v("__parts"),
                        "put",
                        e.tup(
                            e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("__i"), "wrap", _long(e))),
                            e.eresult_ok(e.mb.types_cve(), e.v("__cv")),
                        ),
                    ),
                    e.incr(e.v("__i")),
                ),
            ),
            e.mb.return_to(
                "__tv",
                cv_of(
                    e,
                    cve_code(e, _seq_codes(e, e.v("__codes"))),
                    e.call(e.eval_builtin("record_value"), e.v("__parts")),
                ),
            ),
        ),
    )


def _read_obj(e):
    """Host statements returning an object node's read code: the record made from its fields' serial values."""
    k = e.v("__k")
    return [
        e.let("fields", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        e.foreach(
            e.fld(k, "fields"),
            "f",
            e.seq(
                e.let("fk", _kind(e, e.v("f"), "__fk", _panic(e, e.s("not a field")), p("obj_field", e.v("__fk")))),
                e.call_m(
                    e.v("fields"),
                    "put",
                    e.tup(
                        _key(e, e.call_m0(e.fld(e.v("fk"), "field"), "name")),
                        e.eresult_ok(e.mb.types_cve(), _val(e, e.fld(e.v("fk"), "serial"))),
                    ),
                ),
            ),
        ),
        e.let(
            "rec",
            unwrap_cve_m(
                e,
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    e.call_m(e.v("g"), "type", e.fld(k, "type")),
                    cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
                ),
            ),
        ),
        _ret_code(e, _setv(e, e.v("node"), e.v("rec"))),
    ]


def _gen_write_node(e, top):
    """`gen_write_node((codec, scope, node, w, st, pre))`: one node's write code (`pre`: a fixed range's
    allocation, before its users write into it)."""
    k = e.v("__k")
    w = graft(e, e.v("w"))
    st = graft(e, e.v("st"))
    offset = e.mb.field(st, e.s("offset"))
    nothing = staged_in(e, e.seq())

    def val(node):
        return graft(e, _val(e, node))

    def setv_stmt(node, value_expr):
        return _setv(e, node, staged_in(e, value_expr))

    def code(cv):
        return _ret_code(e, cv)

    def snippet(expr):
        return staged_in(e, expr)

    def wrap(expr, type_bind):
        return e.call_m(expr, "wrap", _lo(e, type_bind))

    def len_part(c):
        """The length part (`__ln`, of the expr_err list `c`) of a dynamic write: the value's length stored in the
        length node."""
        return tm.part_opt(
            e,
            c,
            "__ln",
            cve_t(e),
            lambda fail: [
                e.let(
                    "__ln",
                    tm.unwrap_or(
                        e,
                        _setv_er(e, e.fld(k, "len"), _staged_or(e, wrap(e.fld(val(e.v("node")), "len"), "lt"), fail)),
                        fail,
                    ),
                )
            ],
        )

    # a dynamic array's bytes: each element written by its scope into a fresh element state (`init`)
    array_bytes = e.mb.labeled(
        "__arr",
        e.seq(
            e.let("__buf", e.list_new(_ubyte(e))),
            e.foreach(
                val(e.v("node")),
                "__x",
                e.seq(
                    e.let("__st2", graft(e, e.v("init"))),
                    e.mb.set(
                        e.mb.field(e.v("__st2"), _lo(e, "erid")),
                        e.call_m(
                            e.call(e.mb.types_option(), _lo(e, "et")), "some", e.v("__x")
                        ),
                    ),
                    e.let(
                        "__w2",
                        e.call(
                            _up(e, e.fld(e.v("writer"), "new")),
                            e.rec(p("out", e.list_new(_ubyte(e)))),
                        ),
                    ),
                    _gen(
                        e,
                        "gen_write_scope",
                        _lo(e, "codec"),
                        _lo_key(e, "elem"),
                        e.v("__w2"),
                        e.v("__st2"),
                    ),
                    e.foreach(
                        e.call_m0(e.v("__w2"), "bytes"),
                        "__b",
                        e.push(e.v("__buf"), e.v("__b")),
                    ),
                ),
            ),
            e.mb.return_to("__arr", e.v("__buf")),
        ),
    )

    align_pad = e.mb.operator_mod(
        e.mb.operator_sub(_lo(e, "al"), e.mb.operator_mod(e.mb.operator_add(offset, _lo(e, "sh")), _lo(e, "al"))),
        _lo(e, "al"),
    )
    segment_write = e.seq(
        e.let("__b", val(e.v("node"))),
        e.call_m(w, "write", e.v("__b")),
        e.mb.set(offset, e.mb.operator_add(offset, e.fld(e.v("__b"), "len"))),
    )
    align_write = e.seq(
        e.let("__pad", align_pad),
        e.if_only(
            e.mb.operator_gt(e.v("__pad"), e.int_of(0)),
            e.seq(
                e.call_m(w, "write", _rt_call(e, "zeros", e.v("__pad"))),
                e.mb.set(offset, e.mb.operator_add(offset, e.v("__pad"))),
            ),
        ),
    )
    long_of = lambda expr: e.call_m(expr, "wrap", _lo(e, "long_t"))
    int_write = e.if_else(
        _lo(e, "bitfield"),
        _rt_call(
            e,
            "bits_to_byte",
            val(e.fld(k, "serial")),
            _lo(e, "sb"),
            _lo(e, "si"),
            _lo(e, "li"),
            long_of(val(e.v("node"))),
        ),
        _rt_call(
            e,
            "int_to_bytes",
            val(e.fld(k, "serial")),
            _lo(e, "sb"),
            _lo(e, "lb"),
            _lo(e, "big"),
            long_of(val(e.v("node"))),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_write_node_b",
        body(
            e,
            *_args(
                e,
                "gen_write_node",
                [
                    ("codec", _codec_spec(e)),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("w", None),
                    ("st", None),
                    ("pre", "bool"),
                ],
            ),
            e.let("g", e.call_m0(e.v("codec"), "graph")),
            e.let("nid", e.fld(e.v("node"), "id")),
            e.let("int_t", _int(e)),
            e.let("long_t", _long(e)),
            *_helpers(e),
            e.if_only(
                e.v("pre"),
                _kind(
                    e,
                    e.v("node"),
                    "__k",
                    _panic(e, e.s("a pre-write entry that is not a fixed range")),
                    p(
                        "fixed_range",
                        e.seq(
                            e.let("ln", e.fld(k, "len_bytes")),
                            code(setv_stmt(e.v("node"), _rt_call(e, "zeros", _lo(e, "ln")))),
                        ),
                    ),
                ),
            ),
            _kind(
                e,
                e.v("node"),
                "__k",
                code(nothing),
                p(
                    "segment",
                    e.match_of(
                        e.fld(k, "rust"),
                        "__rn",
                        code(snippet(segment_write)),
                        p(
                            "some",
                            _kind(
                                e,
                                e.v("__rn"),
                                "__rk",
                                code(snippet(segment_write)),
                                p(
                                    "align",
                                    e.seq(
                                        e.let("al", e.fld(e.v("__rk"), "alignment")),
                                        e.let("sh", e.fld(e.v("__rk"), "shift")),
                                        code(snippet(align_write)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                p("fixed_range", code(_setv(e, e.fld(k, "serial"), _val(e, e.v("node"))))),
                p(
                    "fixed_bytes",
                    e.seq(
                        e.let("start", e.fld(k, "start")),
                        code(
                            snippet(
                                _rt_call(e, "copy_into", val(e.fld(k, "serial")), _lo(e, "start"), val(e.v("node")))
                            )
                        ),
                    ),
                ),
                p(
                    "int",
                    e.seq(
                        e.let("bitfield", e.eq(e.fld(k, "len_bytes"), e.int_of(0))),
                        e.let("sb", e.fld(k, "start_bytes")),
                        e.let("si", e.fld(k, "start_bits")),
                        e.let("lb", e.fld(k, "len_bytes")),
                        e.let("li", e.fld(k, "len_bits")),
                        e.let("big", e.fld(k, "big")),
                        code(snippet(int_write)),
                    ),
                ),
                p(
                    "dynamic_bytes",
                    e.seq(
                        e.let("lt", _node_type(e, e.fld(k, "len"))),
                        # the length and the segment are independent: the errors of both are the write's
                        tm.gather_let(e, "__dbc"),
                        len_part("__dbc"),
                        tm.part_opt(
                            e,
                            "__dbc",
                            "__seg",
                            cve_t(e),
                            lambda fail: [
                                e.let(
                                    "__seg", tm.unwrap_or(e, _setv_er(e, e.fld(k, "serial"), _val(e, e.v("node"))), fail)
                                )
                            ],
                        ),
                        tm.fail_gathered(e, "__dbc", tm.fail_ret(e)),
                        tm.part_value(e, "__ln"),
                        tm.part_value(e, "__seg"),
                        code(_codes2(e, e.v("__ln"), e.v("__seg"))),
                    ),
                ),
                p(
                    "delimited_bytes",
                    e.seq(
                        e.let("delim", e.fld(k, "delimiter")),
                        code(setv_stmt(e.fld(k, "serial"), _rt_call(e, "concat", val(e.v("node")), _lo(e, "delim")))),
                    ),
                ),
                p("remaining_bytes", code(_setv(e, e.fld(k, "serial"), _val(e, e.v("node"))))),
                p(
                    "dynamic_array",
                    e.seq(
                        e.let("lt", _node_type(e, e.fld(k, "len"))),
                        e.let("elem", e.fld(k, "element")),
                        e.let("eroot", _unwrap_host(e, e.fld(e.v("elem"), "root"), "an array's scope has no root")),
                        e.let("erid", e.fld(e.v("eroot"), "id")),
                        e.let("et", e.call_m(e.v("g"), "type_of", _node_ref(e, e.v("eroot")))),
                        # the length and the segment (over the element state) are independent: the errors of both
                        # are the write's
                        tm.gather_let(e, "__dac"),
                        tm.part_opt(
                            e,
                            "__dac",
                            "init",
                            cve_t(e),
                            lambda fail: [
                                e.let(
                                    "init",
                                    _staged_or(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "elem")), fail),
                                )
                            ],
                        ),
                        len_part("__dac"),
                        tm.part_opt(
                            e,
                            "__dac",
                            "__seg",
                            cve_t(e),
                            lambda fail: [
                                # a failed element state is reported by its own part
                                e.if_only(
                                    e.not_(e.fld(e.v("init_o"), "is_some")),
                                    fail.errs(e.list_new(e.mb.builtin("types", "expr_err"))),
                                ),
                                e.let("init", e.fld(e.v("init_o"), "value")),
                                e.let(
                                    "__seg",
                                    tm.unwrap_or(
                                        e,
                                        _setv_er(
                                            e,
                                            e.fld(k, "serial"),
                                            _staged_or(
                                                e,
                                                array_bytes,
                                                fail,
                                            ),
                                        ),
                                        fail,
                                    ),
                                ),
                            ],
                        ),
                        tm.fail_gathered(e, "__dac", tm.fail_ret(e)),
                        tm.part_value(e, "__ln"),
                        tm.part_value(e, "__seg"),
                        code(_codes2(e, e.v("__ln"), e.v("__seg"))),
                    ),
                ),
                p("enum_", e.seq(*_write_enum(e))),
                p(
                    "const_int",
                    e.seq(
                        e.let("expect", e.fld(k, "expect")),
                        e.let("it", _node_type(e, e.fld(k, "serial"))),
                        code(setv_stmt(e.fld(k, "serial"), e.mb.as_(_lo(e, "expect"), _lo(e, "it")))),
                    ),
                ),
                p(
                    "const_bytes",
                    e.seq(e.let("expect", e.fld(k, "expect")), code(setv_stmt(e.fld(k, "serial"), _lo(e, "expect")))),
                ),
                p("custom", e.seq(*_write_custom(e))),
                p(
                    "obj_field",
                    e.seq(
                        e.let("fname", e.call_m0(e.fld(k, "field"), "name")),
                        code(setv_stmt(e.fld(k, "serial"), e.mb.field(val(e.fld(k, "obj")), _lo(e, "fname")))),
                    ),
                ),
                p(
                    "bool_",
                    e.seq(
                        e.let("it", _node_type(e, e.fld(k, "serial"))),
                        code(
                            setv_stmt(
                                e.fld(k, "serial"),
                                e.if_else(
                                    val(e.v("node")), e.mb.as_(e.n(1), _lo(e, "it")), e.mb.as_(e.n(0), _lo(e, "it"))
                                ),
                            )
                        ),
                    ),
                ),
                p(
                    "float_",
                    e.seq(
                        e.let("big", e.fld(k, "big")),
                        e.let("wide", e.eq(e.fld(k, "bits"), e.int_of(64))),
                        e.let("ln", e.mb.operator_div(e.fld(k, "bits"), e.int_of(8))),
                        e.let(
                            "__bits",
                            e.if_else(
                                e.v("wide"),
                                snippet(_rt_call(e, "double_to_bits", val(e.v("node")))),
                                snippet(
                                    e.call_m(_rt_call(e, "float_to_bits", val(e.v("node"))), "wrap", _lo(e, "long_t"))
                                ),
                            ),
                        ),
                        code(
                            setv_stmt(
                                e.fld(k, "serial"),
                                e.mb.labeled(
                                    "__fb",
                                    e.seq(
                                        e.let("__buf", _rt_call(e, "zeros", _lo(e, "ln"))),
                                        _rt_call(
                                            e,
                                            "int_to_bytes",
                                            e.v("__buf"),
                                            e.int_of(0),
                                            _lo(e, "ln"),
                                            _lo(e, "big"),
                                            graft(e, e.v("__bits")),
                                        ),
                                        e.mb.return_to("__fb", e.v("__buf")),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                p("string_utf8", code(setv_stmt(e.fld(k, "serial"), _rt_call(e, "utf8", val(e.v("node")))))),
            ),
        ),
    )


def _codes2(e, a_, b_):
    return cv_no(
        e,
        unwrap_m(
            e,
            e.pipe(
                e.fld(xx(e), "target"),
                e.fld(e.mb.eval_target(), "seq"),
                e.rec(p("loc", loc(e)), p("entries", e.list_new(code_t(e), cve_code(e, a_), cve_code(e, b_)))),
            ),
            e.mb.types_cve(),
        ),
    )


def _write_enum(e):
    """Host statements returning the enum's write code: a chain of matches over the union value, each variant's
    arm running its scope into a fresh writer whose bytes become the segment, the tag set after."""
    k = e.v("__k")

    def arm(set_tag_stmt):
        """The arm over the payload binding `__pl`."""
        return e.seq(
            e.let("__st2", graft(e, e.v("init"))),
            e.mb.set(
                e.mb.field(e.v("__st2"), e.s("parent")),
                e.call_m(e.call(e.mb.types_option(), _lo(e, "pst")), "some", graft(e, e.v("st"))),
            ),
            e.if_only(
                _lo(e, "has_root"),
                e.mb.set(
                    e.mb.field(e.v("__st2"), _lo(e, "rid")),
                    e.call_m(e.call(e.mb.types_option(), _lo(e, "rt")), "some", e.v("__pl")),
                ),
            ),
            e.let("__w2", e.call(_up(e, e.fld(e.v("writer"), "new")), e.rec(p("out", e.list_new(_ubyte(e)))))),
            _gen(e, "gen_write_scope", _lo(e, "codec"), _lo_key(e, "vs"), e.v("__w2"), e.v("__st2")),
            _set_in(e, "segsc", "segid", "segt", e.call_m0(e.v("__w2"), "bytes")),
            set_tag_stmt,
        )

    return [
        e.let("tt", _node_type(e, e.fld(k, "tag"))),
        e.let("pst", e.call_m(e.v("codec"), "state", e.v("scope"))),
        e.let("segsc", _state_cv(e, e.fld(k, "serial"))),
        e.let("segid", e.fld(e.fld(k, "serial"), "id")),
        e.let("segt", _node_type(e, e.fld(k, "serial"))),
        e.let("tagsc", _state_cv(e, e.fld(k, "tag"))),
        e.let("tagid", e.fld(e.fld(k, "tag"), "id")),
        e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, e.seq()))),
        e.match_of(
            e.fld(k, "default"),
            "__d",
            None,
            p(
                "some",
                e.seq(
                    e.let("vs", e.fld(e.v("__d"), "element")),
                    e.let("vh", e.fld(e.v("__d"), "variant")),
                    e.let("vname", e.call_m0(e.v("vh"), "name")),
                    e.let("did", e.fld(e.fld(e.v("__d"), "tag"), "id")),
                    *_variant_lets(e),
                    e.let("rt", _root_type(e)),
                    e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "vs")))),
                    e.call_m(
                        e.v("rest"),
                        "set",
                        e.tup(
                            e.int_of(0),
                            staged_in(
                                e,
                                e.mb.match_of(
                                    graft(e, _val(e, e.v("node"))),
                                    e.s("__pl"),
                                    [
                                        (
                                            _lo(e, "vname"),
                                            arm(
                                                _set_in(
                                                    e,
                                                    "tagsc",
                                                    "tagid",
                                                    "tt",
                                                    _unwrap_field(e, e.v("__st2"), _lo(e, "did"), _lo(e, "did")),
                                                )
                                            ),
                                        )
                                    ],
                                    graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("none", e.seq()),
        ),
        e.foreach(
            e.fld(k, "variants"),
            "vr",
            e.seq(
                e.let("vs", e.fld(e.v("vr"), "element")),
                e.let("vh", e.fld(e.v("vr"), "variant")),
                e.let("vname", e.call_m0(e.v("vh"), "name")),
                e.let("tv", e.fld(e.v("vr"), "tag_value")),
                *_variant_lets(e),
                e.let("rt", _root_type(e)),
                e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "vs")))),
                e.call_m(
                    e.v("rest"),
                    "set",
                    e.tup(
                        e.int_of(0),
                        staged_in(
                            e,
                            e.mb.match_of(
                                graft(e, _val(e, e.v("node"))),
                                e.s("__pl"),
                                [
                                    (
                                        _lo(e, "vname"),
                                        arm(_set_in(e, "tagsc", "tagid", "tt", e.mb.as_(_lo(e, "tv"), _lo(e, "tt")))),
                                    )
                                ],
                                graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _ret_code(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
    ]


def _root_type(e):
    """Host: the variant scope `vs`'s root type (the tag's type stands in without a root: unused then)."""
    return e.mb.labeled(
        "__rt",
        e.seq(
            e.mb.return_to(
                "__rt",
                e.match_of(
                    e.fld(e.v("vs"), "root"),
                    "__r",
                    None,
                    p("some", e.call_m(e.v("g"), "type_of", _node_ref(e, e.v("__r")))),
                    p("none", e.v("tt")),
                ),
            )
        ),
    )


def _write_custom(e):
    """Host statements returning a custom node's write code: `write` applied to the value; its result is one
    serial's value, or a tuple of them stored first in the node's parts field (`<id>__parts`), each serial then
    taking its element. The result and the state are staged before either's failure leaves, and every serial before
    any of theirs, so the errors of all of them are the write's."""
    k = e.v("__k")
    serial_fail = tm.fail_collect(e, "__wcs", e.mb.return_label("__wcl"))
    return [
        e.let("fn", cv_of(e, code_none(e, loc(e)), e.fld(k, "write"))),
        e.let("n", e.fld(e.fld(k, "serials"), "len")),
        tm.gather_let(e, "__wcc"),
        tm.part_opt(
            e,
            "__wcc",
            "__res",
            cve_t(e),
            lambda fail: [
                e.let("__res", _staged_or(e, e.call(graft(e, e.v("fn")), graft(e, _val(e, e.v("node")))), fail))
            ],
        ),
        e.if_else(
            e.eq(e.v("n"), e.int_of(1)),
            e.seq(
                tm.fail_gathered(e, "__wcc", tm.fail_ret(e)),
                tm.part_value(e, "__res"),
                _ret_code(e, _setv(e, e.call_m(e.fld(k, "serials"), "get", e.int_of(0)), e.v("__res"))),
            ),
            e.seq(
                e.let("codes", e.list_new(code_t(e))),
                e.let("pid", e.cat(e.fld(e.v("node"), "id"), e.s("__parts"))),
                e.let("pt", _parts_type(e, e.fld(k, "serials"))),
                tm.part_opt(
                    e,
                    "__wcc",
                    "__sc",
                    cve_t(e),
                    lambda fail: [
                        e.let(
                            "__sc",
                            tm.unwrap_or(e, e.call(e.v("sf"), _ctx_rec(e, e.v("scope"), e.v("node"), e.v("st"))), fail),
                        )
                    ],
                ),
                tm.fail_gathered(e, "__wcc", tm.fail_ret(e)),
                tm.part_value(e, "__res"),
                tm.part_value(e, "__sc"),
                _push_code(
                    e,
                    "codes",
                    staged_in(
                        e,
                        e.mb.set(
                            e.mb.field(graft(e, e.v("__sc")), _lo(e, "pid")),
                            e.call_m(e.call(e.mb.types_option(), _lo(e, "pt")), "some", graft(e, e.v("__res"))),
                        ),
                    ),
                ),
                e.let("__i", e.int_of(0)),
                tm.gather_let(e, "__wcs"),
                e.foreach(
                    e.fld(k, "serials"),
                    "__s",
                    e.seq(
                        e.mb.labeled(
                            "__wcl",
                            e.seq(
                                _push_code(
                                    e,
                                    "codes",
                                    tm.unwrap_or(
                                        e,
                                        _setv_er(
                                            e,
                                            e.v("__s"),
                                            _staged_or(
                                                e,
                                                e.mb.field(
                                                    _unwrap_field(
                                                        e, graft(e, e.v("__sc")), _lo(e, "pid"), _lo(e, "pid")
                                                    ),
                                                    _lo(e, "__i"),
                                                ),
                                                serial_fail,
                                            ),
                                        ),
                                        serial_fail,
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.v("__i")),
                    ),
                ),
                tm.fail_gathered(e, "__wcs", tm.fail_ret(e)),
                _ret_code(e, _seq_codes(e, e.v("codes"))),
            ),
        ),
    ]


def _parts_type(e, serials):
    """Host: the tuple type of the serial nodes' data types (a record keyed 0..n-1)."""
    return e.mb.labeled(
        "__pt",
        e.seq(
            e.let("__m", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.let("__j", e.int_of(0)),
            e.foreach(
                serials,
                "__s",
                e.seq(
                    e.call_m(
                        e.v("__m"),
                        "put",
                        e.tup(
                            e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("__j"), "wrap", _long(e))),
                            e.call_m(e.call_m0(e.v("codec"), "graph"), "type_of", _node_ref(e, e.v("__s"))),
                        ),
                    ),
                    e.incr(e.v("__j")),
                ),
            ),
            e.mb.return_to("__pt", e.call(e.mb.builtin("types", "record"), e.v("__m"))),
        ),
    )


def _gen_tops(e, top):
    """`gen_read_top((codec, scope, r))` -> the root value read, and `gen_write_top((codec, scope, w, v))`."""
    _cf_impl(
        e,
        top,
        "gen_read_top_b",
        body(
            e,
            *_args(e, "gen_read_top", [("codec", _codec_spec(e)), ("scope", "scope"), ("r", None)]),
            e.let("root", _unwrap_host(e, e.fld(e.v("scope"), "root"), "the scope has no root")),
            e.let("rid", e.fld(e.v("root"), "id")),
            e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "scope")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__top",
                        e.seq(
                            e.let("__st", graft(e, e.v("init"))),
                            _gen(
                                e,
                                "gen_read_scope",
                                _lo(e, "codec"),
                                _lo_key(e, "scope"),
                                graft(e, e.v("r")),
                                e.v("__st"),
                            ),
                            e.mb.return_to("__top", _unwrap_field(e, e.v("__st"), _lo(e, "rid"), _lo(e, "rid"))),
                        ),
                    ),
                ),
            ),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_write_top_b",
        body(
            e,
            *_args(e, "gen_write_top", [("codec", _codec_spec(e)), ("scope", "scope"), ("w", None), ("v", None)]),
            e.let("root", _unwrap_host(e, e.fld(e.v("scope"), "root"), "the scope has no root")),
            e.let("rid", e.fld(e.v("root"), "id")),
            e.let("rt", e.call_m(e.call_m0(e.v("codec"), "graph"), "type_of", _node_ref(e, e.v("root")))),
            e.let("init", staged_in(e, _gen(e, "gen_state_init", _lo(e, "codec"), _lo_key(e, "scope")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.seq(
                        e.let("__st", graft(e, e.v("init"))),
                        e.mb.set(
                            e.mb.field(e.v("__st"), _lo(e, "rid")),
                            e.call_m(e.call(e.mb.types_option(), _lo(e, "rt")), "some", graft(e, e.v("v"))),
                        ),
                        _gen(
                            e, "gen_write_scope", _lo(e, "codec"), _lo_key(e, "scope"), graft(e, e.v("w")), e.v("__st")
                        ),
                    ),
                ),
            ),
        ),
    )


def _build(e, top):
    """`build({schema, graph})`."""
    typeof = e.lower(e.fld(e.v("tmd"), "typeof"))
    err_t = e.lower(e.v("err_t"))
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    scope_t = _ib(e, "scope_type")

    def gen_body(name, *extra):
        return gen.gen_body(e, name, _lo_key(e, "s"), *extra)

    # collect_states((codec, scope, parent, out)): an entry per scope (this one, then its nested scopes: arrays'
    # elements, which see no parent, and enum variants, whose parent is this scope) with its state fields, the
    # parent's field added by `build` once the parent's record exists
    entry_t = e.fld(e.v("entry_r"), "type")
    opt_scope_t = e.call(e.mb.types_option(), scope_t)
    rec_stmts = lambda scope, parent: e.call(
        e.lower(e.v("collect_states")), e.tup(e.v("__c"), scope, parent, e.mb.field(e.v("arg"), e.n(3)))
    )
    _func(
        e,
        top,
        "collect_states",
        e.tup(t(e, "codec"), scope_t, opt_scope_t, e.list_type(entry_t)),
        None,
        e.seq(
            e.let("__c", e.mb.field(e.v("arg"), e.n(0))),
            e.let("__s", e.mb.field(e.v("arg"), e.n(1))),
            e.call_m(e.call_m0(e.v("__c"), "scopes_map"), "put", e.tup(_key(e, e.fld(e.v("__s"), "uid")), e.v("__s"))),
            e.foreach(
                e.fld(e.v("__s"), "nodes"),
                "__rn",
                e.call_m(
                    e.call_m0(e.v("__c"), "nodes_map"), "put", e.tup(_key(e, e.fld(e.v("__rn"), "uid")), e.v("__rn"))
                ),
            ),
            e.let("__sr", _sroot(e, e.v("__s"))),
            e.call_m(e.call_m0(e.v("__c"), "nodes_map"), "put", e.tup(_key(e, e.fld(e.v("__sr"), "uid")), e.v("__sr"))),
            e.let("__fields", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.call_m(e.v("__fields"), "put", e.tup(_key(e, e.s("offset")), e.mb.as_(_int(e), e.mb.eval_type()))),
            e.foreach(
                e.fld(e.v("__s"), "nodes"),
                "__n",
                e.match_of(
                    e.call(e.lower(e.v("state_field_type")), e.tup(e.v("__c"), e.v("__n"))),
                    "__ft",
                    None,
                    p(
                        "some",
                        e.call_m(
                            e.v("__fields"),
                            "put",
                            e.tup(
                                _key(e, e.fld(e.v("__n"), "id")),
                                e.mb.as_(e.call(e.mb.types_option(), e.v("__ft")), e.mb.eval_type()),
                            ),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            e.foreach(
                e.fld(e.v("__s"), "nodes"),
                "__n",
                _kind(
                    e,
                    e.v("__n"),
                    "__ck",
                    e.seq(),
                    p(
                        "custom",
                        e.if_only(
                            e.mb.operator_gt(e.fld(e.fld(e.v("__ck"), "serials"), "len"), e.int_of(1)),
                            e.seq(
                                e.let("__pm", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                                e.let("__j", e.int_of(0)),
                                e.foreach(
                                    e.fld(e.v("__ck"), "serials"),
                                    "__ps",
                                    e.seq(
                                        e.call_m(
                                            e.v("__pm"),
                                            "put",
                                            e.tup(
                                                e.call(
                                                    e.eval_builtin("constkey_int"),
                                                    e.call_m(e.v("__j"), "wrap", _long(e)),
                                                ),
                                                e.call_m(
                                                    e.call_m0(e.v("__c"), "graph"),
                                                    "type_of",
                                                    _node_ref(e, e.v("__ps")),
                                                ),
                                            ),
                                        ),
                                        e.incr(e.v("__j")),
                                    ),
                                ),
                                e.call_m(
                                    e.v("__fields"),
                                    "put",
                                    e.tup(
                                        _key(e, e.cat(e.fld(e.v("__n"), "id"), e.s("__parts"))),
                                        e.mb.as_(
                                            e.call(
                                                e.mb.types_option(),
                                                e.call(e.mb.builtin("types", "record"), e.v("__pm")),
                                            ),
                                            e.mb.eval_type(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.push(
                e.mb.field(e.v("arg"), e.n(3)),
                e.mb.as_(
                    e.rec(
                        p("scope", e.v("__s")),
                        p("parent", e.mb.field(e.v("arg"), e.n(2))),
                        p("fields", e.v("__fields")),
                    ),
                    e.lower(entry_t),
                ),
            ),
            e.foreach(
                e.fld(e.v("__s"), "nodes"),
                "__n",
                _kind(
                    e,
                    e.v("__n"),
                    "__k",
                    e.seq(),
                    p(
                        "dynamic_array",
                        rec_stmts(e.fld(e.v("__k"), "element"), e.call_m(e.lower(opt_scope_t), "none", e.tup())),
                    ),
                    p(
                        "enum_",
                        e.seq(
                            e.foreach(
                                e.fld(e.v("__k"), "variants"),
                                "__v",
                                rec_stmts(
                                    e.fld(e.v("__v"), "element"), e.call_m(e.lower(opt_scope_t), "some", e.v("__s"))
                                ),
                            ),
                            e.match_of(
                                e.fld(e.v("__k"), "default"),
                                "__d",
                                None,
                                p(
                                    "some",
                                    rec_stmts(
                                        e.fld(e.v("__d"), "element"), e.call_m(e.lower(opt_scope_t), "some", e.v("__s"))
                                    ),
                                ),
                                p("none", e.seq()),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    _func(
        e,
        top,
        "build",
        e.rec(p("schema", _ib(e, "schema_type")), p("graph", e.fld(e.v("tmd"), "graph", "type"))),
        t(e, "codec"),
        e.seq(
            e.let("d0", e.define()),
            e.let("fb_t", e.call(typeof, e.call_m(e.v("d0"), "func", e.s("inarybay probe")))),
            e.let("dc", e.define()),
            e.let(
                "c",
                e.call(
                    e.lower(e.fld(e.v("codec"), "new")),
                    e.rec(
                        p("schema", e.fld(e.v("arg"), "schema")),
                        p("graph", e.fld(e.v("arg"), "graph")),
                        p("readers", e.call_m(value_map_t, "new", e.rec())),
                        p("writers", e.call_m(value_map_t, "new", e.rec())),
                        p("states", e.call_m(type_map_t, "new", e.rec())),
                        p(
                            "scopes",
                            e.call_m(e.map_type(e.mb.types_constkey(), e.lower(_ib(e, "scope_type"))), "new", e.rec()),
                        ),
                        p(
                            "nodes",
                            e.call_m(e.map_type(e.mb.types_constkey(), e.lower(_ib(e, "node_type"))), "new", e.rec()),
                        ),
                    ),
                ),
            ),
            e.let("tops", e.call_m(e.list_type(e.lower(_ib(e, "scope_type"))), "new", e.tup())),
            e.let("rbs", e.list_new(e.v("fb_t"))),
            e.let("wbs", e.list_new(e.v("fb_t"))),
            e.let("entries", e.call_m(e.list_type(e.lower(entry_t)), "new", e.tup())),
            e.foreach(
                e.fld(e.fld(e.v("arg"), "schema"), "scopes"),
                "s",
                e.call(
                    e.lower(e.v("collect_states")),
                    e.tup(e.v("c"), e.v("s"), e.call_m(e.lower(opt_scope_t), "none", e.tup()), e.v("entries")),
                ),
            ),
            # the state records, parents before their nested scopes (the collection order)
            e.foreach(
                e.v("entries"),
                "en",
                e.seq(
                    e.match_of(
                        e.fld(e.v("en"), "parent"),
                        "__ps",
                        None,
                        p(
                            "some",
                            e.call_m(
                                e.fld(e.v("en"), "fields"),
                                "put",
                                e.tup(
                                    _key(e, e.s("parent")),
                                    e.mb.as_(
                                        e.call(e.mb.types_option(), e.call_m(e.v("c"), "state", e.v("__ps"))),
                                        e.mb.eval_type(),
                                    ),
                                ),
                            ),
                        ),
                        p("none", e.seq()),
                    ),
                    e.let(
                        "rb",
                        e.call_m(e.v("dc"), "record", e.cat(e.fld(e.fld(e.v("en"), "scope"), "id"), e.s(" state"))),
                    ),
                    e.call_m(e.v("rb"), "impl", e.call(e.mb.builtin("types", "record"), e.fld(e.v("en"), "fields"))),
                    e.call_m(
                        e.call_m0(e.v("c"), "states_map"),
                        "put",
                        e.tup(_key(e, e.fld(e.fld(e.v("en"), "scope"), "uid")), e.fld(e.v("rb"), "type")),
                    ),
                ),
            ),
            e.foreach(
                e.fld(e.fld(e.v("arg"), "schema"), "scopes"),
                "s",
                e.seq(
                    e.let("cfg", _unwrap_host(e, e.fld(e.v("s"), "config"), "a top scope without a config")),
                    e.let("rb", e.call_m(e.v("dc"), "func", e.cat(e.s("read_"), e.fld(e.v("cfg"), "prefix")))),
                    e.let("wb", e.call_m(e.v("dc"), "func", e.cat(e.s("write_"), e.fld(e.v("cfg"), "prefix")))),
                    e.call_m(
                        e.call_m0(e.v("c"), "readers_map"),
                        "put",
                        e.tup(_key(e, e.fld(e.v("cfg"), "prefix")), e.fld(e.v("rb"), "func")),
                    ),
                    e.call_m(
                        e.call_m0(e.v("c"), "writers_map"),
                        "put",
                        e.tup(_key(e, e.fld(e.v("cfg"), "prefix")), e.fld(e.v("wb"), "func")),
                    ),
                    e.push(e.v("tops"), e.v("s")),
                    e.push(e.v("rbs"), e.v("rb")),
                    e.push(e.v("wbs"), e.v("wb")),
                ),
            ),
            e.let("i", e.int_of(0)),
            e.foreach(
                e.v("tops"),
                "s",
                e.seq(
                    e.let("root", _unwrap_host(e, e.fld(e.v("s"), "root"), "a top scope without a root")),
                    e.let("rt", e.call_m(e.fld(e.v("arg"), "graph"), "type_of", _node_ref(e, e.v("root")))),
                    e.call_m(
                        e.call_m(e.v("rbs"), "get", e.v("i")),
                        "impl",
                        e.rec(
                            p("arg", e.lower(t(e, "reader"))),
                            p("ret", e.option_type_lowered_some(e.v("rt"))),
                            p("impl_body", gen_body("gen_read_top", e.v("arg"))),
                            p("exception_type", e.mb.opt_some_type(err_t)),
                            p("description", e.opt_none(_str(e))),
                        ),
                    ),
                    e.call_m(
                        e.call_m(e.v("wbs"), "get", e.v("i")),
                        "impl",
                        e.rec(
                            p("arg", e.tup(e.lower(t(e, "writer")), e.v("rt"))),
                            p("ret", e.option_type_lowered_none()),
                            p(
                                "impl_body",
                                gen_body(
                                    "gen_write_top", e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))
                                ),
                            ),
                            p("exception_type", e.mb.opt_some_type(err_t)),
                            p("description", e.opt_none(_str(e))),
                        ),
                    ),
                    e.incr(e.v("i")),
                ),
            ),
            e.finish(e.v("dc")),
            e.ret(e.v("c")),
        ),
        definition=True,
    )


def _read_write(e, top):
    """`read((codec, scope, bytes))` and `write((codec, scope, value))`."""
    _cf_impl(
        e,
        top,
        "read_b",
        body(
            e,
            *_args(e, "inarybay_dynamic.read", [("codec", _codec_spec(e)), ("prefix", "str"), ("bytes", None)]),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "reader", e.v("prefix")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.call(
                        graft(e, e.v("fn")),
                        e.call(
                            _up(e, e.fld(e.v("reader"), "new")),
                            e.rec(p("bytes", graft(e, e.v("bytes"))), p("pos", e.int_of(0))),
                        ),
                    ),
                ),
            ),
        ),
    )
    _cf_impl(
        e,
        top,
        "write_b",
        body(
            e,
            *_args(e, "inarybay_dynamic.write", [("codec", _codec_spec(e)), ("prefix", "str"), ("v", None)]),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "writer", e.v("prefix")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__w",
                        e.seq(
                            e.let(
                                "__wr",
                                e.call(_up(e, e.fld(e.v("writer"), "new")), e.rec(p("out", e.list_new(_ubyte(e))))),
                            ),
                            e.call(graft(e, e.v("fn")), e.tup(e.v("__wr"), graft(e, e.v("v")))),
                            e.mb.return_to("__w", e.call_m0(e.v("__wr"), "bytes")),
                        ),
                    ),
                ),
            ),
        ),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)))
    top.append(e.let("ib", e.import_local("ib", inarybay.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("err_r", e.call_m(e.v("d"), "record", e.s("inarybay error"))))
    top.append(e.call_m(e.v("err_r"), "impl", e.rec(p("code", _str(e)), p("detail", _str(e)))))
    top.append(e.let("err_t", e.fld(e.v("err_r"), "type")))
    # a state entry: a scope, its parent scope and its state fields (collected before the records are made)
    top.append(e.let("entry_r", e.call_m(e.v("d"), "record", e.s("inarybay state entry"))))
    _io(e, top)
    _codec_obj(e, top)
    top.append(
        e.call_m(
            e.v("entry_r"),
            "impl",
            e.rec(
                p("scope", _ib(e, "scope_type")),
                p("parent", e.call(e.mb.types_option(), _ib(e, "scope_type"))),
                p("fields", e.map_type(e.mb.types_constkey(), e.mb.eval_type())),
            ),
        )
    )
    _read_deps(e, top)
    _state_field_type(e, top)
    # the runtime helpers are declared before the bodies that lower them
    for name in DECLARED:
        top.append(e.let(name + "_b", e.def_func(e.v("d"), "inarybay_dynamic." + name)))
        top.append(e.let(name, e.fld(e.v(name + "_b"), "func")))
    _cf_decl(e, top)
    _traversals(e, top)
    _state_access(e, top)
    _gen_state_init(e, top)
    _gen_scopes(e, top)
    _gen_read_node(e, top)
    _gen_write_node(e, top)
    _gen_tops(e, top)
    _build(e, top)
    _read_write(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("codec", e.rec(p("type", t(e, "codec")))),
                p("error", e.rec(p("type", e.v("err_t")))),
                p("reader", e.rec(p("type", t(e, "reader")), p("new", e.fld(e.v("reader"), "new")))),
                p("writer", e.rec(p("type", t(e, "writer")), p("new", e.fld(e.v("writer"), "new")))),
                p("build", e.v("build")),
                p("read", e.fld(e.v("read_b"), "func")),
                p("write", e.fld(e.v("write_b"), "func")),
            )
        )
    )
    return top
