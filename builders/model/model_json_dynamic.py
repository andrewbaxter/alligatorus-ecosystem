"""model-json-dynamic.atz: model-json.atz's layer for the dynamic target, over json-dynamic.atz's parser and writer
and a model's dynamic graph (themodel-dynamic.atz): one function per declared type writes its values as JSON and
one reads them back, their code composed by model-json.atz (the encoding, its options and its errors are its).

`build({graph, options})` (a host function) yields a codec (model-json.atz's): a definition set of generated
functions, finished before `build` returns. For every declared type `T` of the graph it holds `write_T((w, v))`,
writing `v` (a `T`) through the json-dynamic writer `w`, and `read_T((p, ev))`, reading a `T` from the json-dynamic
parser `p` whose first event `ev` has been taken already (so readers compose without lookahead); both throw
`error.type` (`{code, detail}`). `options` and `defaults` are model-json.atz's; `write((codec, handle, value))` ->
string and `read((codec, handle, text))` -> value are its constant functions over this layer's codecs.

The ops: text crosses json-dynamic's byte payloads as UTF-8 (`text` throws `utf8` for bytes that are not);
numbers are parsed exactly (longs by `str_to_long`, unsigned by `str_to_ulong`, doubles by `str_to_double`), a value
outside its integer type's range a `range` error; maps hold boxed primitives (themodel-dynamic's `boxed`), unboxed
when read; bytes are a `list(ubyte)`.
"""

from ..eco_mb import p
from ..target_mb import (
    errs_t,
    as_object,
    graft,
    ok_cve,
    ret_m,
    set_func,
    staged_in,
    variant_is,
)
from . import model_json, themodel, themodel_dynamic

FILE = "model-json-dynamic.atz"

# Integer refs by (signed, bits): the dynamic type name and the inclusive bounds a parsed long must lie in (none
# for the 64-bit types: the parse itself bounds them).
INT_BOUNDS = {
    (True, 8): ("byte", -128, 127),
    (True, 16): ("short", -32768, 32767),
    (True, 32): ("int", -2147483648, 2147483647),
    (True, 64): ("long", None, None),
    (False, 8): ("ubyte", 0, 255),
    (False, 16): ("ushort", 0, 65535),
    (False, 32): ("uint", 0, 4294967295),
    (False, 64): ("ulong", None, None),
}

# A snippet in a constant op's body sits this deep below the module.
SNIPPET = 2


def _str(e):
    return e.mb.types_string()


def _ubytes_t(e):
    return e.list_type(e.mb.builtin("types", "ubyte"))


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def _lo(e, name):
    return e.lower(e.v(name))


def _func(e, out, name, arg_type, ret, body_, throws=False, module_throws=False):
    """A run-time function of the set; `throws`: it declares `error.type`; `module_throws`: it is a definition
    function module code calls, throwing its set's compile errors there (`list(expr_err)`)."""
    exc = e.v("err_t") if throws else errs_t(e) if module_throws else None
    set_func(e, out, "model_json_dynamic", name, arg_type, ret, body_, exc)


def _throw(e, code, detail):
    """Throws `error.type` from generated code; `code` a Python string, `detail` a dynamic string expression."""
    return e.mb.throw_(e.mb.as_(e.rec(p("code", e.s(code)), p("detail", detail)), _up(e, e.v("err_t"))))


def _runtime(e, top):
    """The run-time ops (`key`, `string`, `number`, `text`, `cat`, `int_text`) and the number parsers they and the
    constant ops call (a builtin's function value cannot be lifted into generated code; a module function's can)."""
    for name, builtin, prim in [
        ("parse_long", "str_to_long", "long"),
        ("parse_ulong", "str_to_ulong", "long"),
        ("parse_double", "str_to_double", "double"),
    ]:
        _func(
            e,
            top,
            name,
            _str(e),
            e.call(e.mb.types_option(), e.mb.builtin("types", prim)),
            e.seq(e.ret(e.call(e.eval_builtin(builtin), e.v("arg")))),
        )
    _func(
        e,
        top,
        "utf8",
        _str(e),
        _ubytes_t(e),
        e.seq(
            e.let("__out", e.list_new(e.mb.builtin("types", "ubyte"))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "__sb",
                e.push(e.v("__out"), e.call_m(e.v("__sb"), "wrap", e.mb.builtin("types", "ubyte"))),
            ),
            e.ret(e.v("__out")),
        ),
    )
    writer_t = e.fld(e.v("jd"), "writer", "type")
    for piece in ["key", "string", "number"]:
        _func(
            e,
            top,
            piece,
            e.tup(writer_t, _str(e)),
            None,
            e.call_m(
                e.mb.field(e.v("arg"), e.n(0)), piece, e.call(e.lower(e.v("utf8")), e.mb.field(e.v("arg"), e.n(1)))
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
                    p(
                        "none",
                        e.mb.throw_(
                            e.mb.as_(
                                e.rec(p("code", e.s("utf8")), p("detail", e.cat(e.s("text that is not UTF-8")))),
                                e.lower(e.v("err_t")),
                            )
                        ),
                    ),
                )
            ),
        ),
        throws=True,
    )
    _func(
        e,
        top,
        "cat",
        e.tup(_str(e), _str(e)),
        _str(e),
        e.seq(e.ret(e.cat(e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))))),
    )
    _func(e, top, "int_text", e.mb.types_int(), _str(e), e.seq(e.ret(e.to_str(e.v("arg")))))


# --- the constant ops ---


def _code(e, expr):
    return ret_m(e, ok_cve(e, staged_in(e, expr)))


def _view(e):
    return e.call_m0(e.v("ref"), "view")


def _part(e, kind, field):
    """The ref's `field` part (a list's `elem`, a map's `key` or `value`), the ref being a `kind`."""
    return e.match_of(
        _view(e),
        "__r",
        e.mb.panic(e.s("model-json-dynamic: the op's ref is not a " + kind)),
        p(kind, e.fld(e.v("__r"), field)),
    )


def _parse_int(e, s):
    """Snippet: the number text `s` as the integer type `it`: parsed as a long (an unsigned long for ulong), bounded
    for the narrower types, converted by `wrap` (exact within the bounds)."""
    parse = e.if_else(
        _lo(e, "is_ulong"),
        e.call(_up(e, e.v("parse_ulong")), s),
        e.call(_up(e, e.v("parse_long")), s),
    )
    return e.match_of(
        parse,
        "__n",
        None,
        p(
            "some",
            e.mb.labeled(
                "__iv",
                e.seq(
                    e.let("__l", e.v("__n")),
                    e.if_only(
                        e.if_else(
                            _lo(e, "bounded"),
                            e.if_else(
                                e.mb.operator_lt(e.v("__l"), _lo(e, "lo")),
                                e.mb.as_(e.b(True), e.mb.types_bool()),
                                e.mb.operator_gt(e.v("__l"), _lo(e, "hi")),
                            ),
                            e.mb.as_(e.b(False), e.mb.types_bool()),
                        ),
                        _throw(e, "range", e.cat(e.s("number out of range: "), s)),
                    ),
                    e.mb.return_to("__iv", e.call_m(e.v("__l"), "wrap", _lo(e, "it"))),
                ),
            ),
        ),
        p("none", _throw(e, "type", e.cat(e.s("not an integer: "), s))),
    )


def _parse_float(e, s, narrow):
    return e.match_of(
        e.call(_up(e, e.v("parse_double")), s),
        "__d",
        None,
        p("some", e.call_m(e.v("__d"), "to_float", e.lower(e.types_float())) if narrow else e.v("__d")),
        p("none", _throw(e, "type", e.cat(e.s("not a number: "), s))),
    )


def _parse_num_body(e):
    # the text is bound once in each snippet (its code value may carry code: grafted twice, it would run twice)
    s = e.v("__s")
    int_chain = e.mb.panic(e.s("model-json-dynamic: no integer type has that width"))
    for (signed, bits), (tname, lo, hi) in reversed(list(INT_BOUNDS.items())):
        cond = e.if_else(
            e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
            e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
            e.mb.as_(e.b(False), e.mb.types_bool()),
        )
        bounded = lo is not None
        int_chain = e.if_else(
            cond,
            e.seq(
                e.let("it", e.mb.builtin("types", tname)),
                e.let("is_ulong", e.mb.as_(e.b(tname == "ulong"), e.mb.types_bool())),
                e.let("bounded", e.mb.as_(e.b(bounded), e.mb.types_bool())),
                e.let("lo", e.mb.as_(e.n(lo if bounded else 0), e.mb.types_long())),
                e.let("hi", e.mb.as_(e.n(hi if bounded else 0), e.mb.types_long())),
                _code(
                    e,
                    e.mb.labeled(
                        "__pn", e.seq(e.let("__s", graft(e, e.v("s"))), e.mb.return_to("__pn", _parse_int(e, s)))
                    ),
                ),
            ),
            int_chain,
        )
    float_chain = e.mb.panic(e.s("model-json-dynamic: no float type has that width"))
    for bits in [64, 32]:
        float_chain = e.if_else(
            e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
            _code(
                e,
                e.mb.labeled(
                    "__pn",
                    e.seq(e.let("__s", graft(e, e.v("s"))), e.mb.return_to("__pn", _parse_float(e, s, bits == 32))),
                ),
            ),
            float_chain,
        )
    return e.match_of(
        _view(e),
        "__r",
        e.mb.panic(e.s("model-json-dynamic: parse_num of a ref that is not a number")),
        p("int", int_chain),
        p("float", float_chain),
    )


def _op_bodies(e):
    """The constant ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(e, e.v(name))

    def map_part(field):
        """An entry's key or value, unboxed (`as` its dynamic type) when the ref's part is a primitive."""
        return e.seq(
            e.let("pref", _part(e, "map", field)),
            e.if_else(
                variant_is(e, e.call_m0(e.v("pref"), "view"), "bool", "int", "float"),
                e.seq(
                    e.let("pt", e.call_m(e.v("g"), "type_of", e.v("pref"))),
                    _code(e, e.mb.as_(e.fld(v("en"), field), _lo(e, "pt"))),
                ),
                _code(e, e.fld(v("en"), field)),
            ),
        )

    def option(variant, arg):
        return e.seq(
            e.let("et", e.call_m(e.v("g"), "type_of", e.v("ref"))),
            _code(e, e.call_m(e.call(e.mb.types_option(), _lo(e, "et")), variant, arg)),
        )

    return {
        "num_text": _code(e, e.to_str(v("v"))),
        "parse_num": _parse_num_body(e),
        "list_new": e.seq(
            e.let("et", e.call_m(e.v("g"), "type_of", _part(e, "list", "elem"))),
            _code(e, e.call_m(e.list_type(_lo(e, "et")), "new", e.tup())),
        ),
        "bytes_new": _code(e, e.list_new(e.mb.builtin("types", "ubyte"))),
        "bytes_finish": _code(e, v("b")),
        "bytes_items": _code(e, v("v")),
        "map_new": e.seq(
            e.let("kbt", e.call_m(e.v("g"), "boxed", _part(e, "map", "key"))),
            e.let("vbt", e.call_m(e.v("g"), "boxed", _part(e, "map", "value"))),
            _code(e, e.call_m(e.map_type(_lo(e, "kbt"), _lo(e, "vbt")), "new", e.rec())),
        ),
        "map_put": _code(e, e.call_m(v("m"), "put", e.tup(v("k"), v("v")))),
        "map_each": _code(e, v("m")),
        "map_key": map_part("key"),
        "map_value": map_part("value"),
        "some": option("some", v("v")),
        "none": option("none", e.tup()),
        "variant": e.seq(
            *themodel_dynamic.union_stmts(e, e.v("g"), e.v("vr"), e.v("pl"), "__u"),
            ret_m(e, ok_cve(e, e.v("__u"))),
        ),
        "throw": _code(e, e.mb.throw_(v("err"))),
        "writer_new": _code(e, e.call(_up(e, e.fld(e.v("jd"), "writer", "new")), e.tup())),
        "parser_of": _code(
            e,
            e.call(
                _up(e, e.fld(e.v("jd"), "parser", "new")),
                e.call(
                    _up(e, e.fld(e.v("jd"), "reader", "new")),
                    e.rec(p("bytes", e.call(_up(e, e.v("utf8")), v("s"))), p("pos", e.int_of(0))),
                ),
            ),
        ),
    }


def _build(e, top):
    """`build({graph, options})`."""
    handle_t = e.lower(_tm(e, "handle", "type"))
    typeof = e.lower(e.fld(e.v("tmd"), "typeof"))
    writer_t = e.lower(e.fld(e.v("jd"), "writer", "type"))
    parser_t = e.lower(e.fld(e.v("jd"), "parser", "type"))
    event_t = e.lower(e.fld(e.v("jd"), "event", "type"))
    err_t = e.lower(e.v("err_t"))
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    options_t = e.fld(e.v("mj"), "options_type")

    def key_of(h):
        return e.mb.as_(e.call_m0(h, "id"), e.mb.types_constkey())

    def args2():
        return [e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))]

    _func(
        e,
        top,
        "build",
        e.rec(p("graph", e.fld(e.v("tmd"), "graph", "type")), p("options", options_t)),
        e.fld(e.v("mj"), "codec", "type"),
        e.seq(
            e.let("g", e.fld(e.v("arg"), "graph")),
            e.let("model", e.call_m0(e.v("g"), "model")),
            e.let("d0", e.define()),
            e.let("fb_t", e.call(typeof, e.call_m(e.v("d0"), "func", e.s("model-json probe")))),
            e.let("dc", e.define()),
            e.let("writers", e.call_m(value_map_t, "new", e.rec())),
            e.let("readers", e.call_m(value_map_t, "new", e.rec())),
            e.let("types", e.call_m(type_map_t, "new", e.rec())),
            e.let("partials", e.call_m(type_map_t, "new", e.rec())),
            e.let("hs", e.list_new(handle_t)),
            e.let("wbs", e.list_new(e.v("fb_t"))),
            e.let("rbs", e.list_new(e.v("fb_t"))),
            # pass 1: a writer and a reader per declared type, their values in the codec before any body compiles
            e.foreach(
                e.call_m0(e.v("model"), "handles"),
                "h",
                e.seq(
                    e.let("wb", e.call_m(e.v("dc"), "func", e.cat(e.s("write_"), e.call_m0(e.v("h"), "name")))),
                    e.let("rb", e.call_m(e.v("dc"), "func", e.cat(e.s("read_"), e.call_m0(e.v("h"), "name")))),
                    e.call_m(e.v("writers"), "put", e.tup(key_of(e.v("h")), e.fld(e.v("wb"), "func"))),
                    e.call_m(e.v("readers"), "put", e.tup(key_of(e.v("h")), e.fld(e.v("rb"), "func"))),
                    e.call_m(e.v("types"), "put", e.tup(key_of(e.v("h")), e.call_m(e.v("g"), "type", e.v("h")))),
                    e.push(e.v("hs"), e.v("h")),
                    e.push(e.v("wbs"), e.v("wb")),
                    e.push(e.v("rbs"), e.v("rb")),
                    e.match_of(
                        e.call_m0(e.v("h"), "kind"),
                        "__k",
                        e.seq(),
                        p(
                            "struct",
                            e.seq(
                                e.let(
                                    "pr",
                                    e.call_m(e.v("dc"), "record", e.cat(e.call_m0(e.v("h"), "name"), e.s(" partial"))),
                                ),
                                e.let("pfs", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                                e.foreach(
                                    e.call_m0(e.v("h"), "fields"),
                                    "f",
                                    e.call_m(
                                        e.v("pfs"),
                                        "put",
                                        e.tup(
                                            e.mb.as_(e.call_m0(e.v("f"), "name"), e.mb.types_constkey()),
                                            e.mb.as_(
                                                e.call(
                                                    e.mb.types_option(),
                                                    e.call_m(e.v("g"), "type_of", e.call_m0(e.v("f"), "type")),
                                                ),
                                                e.mb.eval_type(),
                                            ),
                                        ),
                                    ),
                                ),
                                e.call_m(e.v("pr"), "impl", e.call(e.mb.builtin("types", "record"), e.v("pfs"))),
                                e.call_m(e.v("partials"), "put", e.tup(key_of(e.v("h")), e.fld(e.v("pr"), "type"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.let(
                "c",
                e.call(
                    e.lower(e.fld(e.v("mj"), "codec", "new")),
                    e.rec(
                        p("model", e.v("model")),
                        p("options", e.fld(e.v("arg"), "options")),
                        p("target", as_object(e, e.v("g"))),
                        p("types", e.v("types")),
                        p("partials", e.v("partials")),
                        p("writers", e.v("writers")),
                        p("readers", e.v("readers")),
                        p("err_t", e.mb.as_(err_t, e.mb.eval_type())),
                        p("int_t", e.mb.as_(e.mb.types_int(), e.mb.eval_type())),
                        p("str_t", e.mb.as_(_str(e), e.mb.eval_type())),
                    ),
                ),
            ),
            # pass 2: the bodies
            e.let("i", e.int_of(0)),
            e.foreach(
                e.v("hs"),
                "h",
                e.seq(
                    e.let("ht", e.call_m(e.v("g"), "type", e.v("h"))),
                    e.call_m(
                        e.call_m(e.v("wbs"), "get", e.v("i")),
                        "impl",
                        e.rec(
                            p("arg", e.tup(writer_t, e.v("ht"))),
                            p("ret", e.option_type_lowered_none()),
                            p("impl_body", model_json.gen_body(e, "gen_write", *args2())),
                            p("exception_type", e.mb.opt_some_type(err_t)),
                            p("description", e.opt_none(_str(e))),
                        ),
                    ),
                    e.call_m(
                        e.call_m(e.v("rbs"), "get", e.v("i")),
                        "impl",
                        e.rec(
                            p("arg", e.tup(parser_t, event_t)),
                            p("ret", e.option_type_lowered_some(e.v("ht"))),
                            p("impl_body", model_json.gen_body(e, "gen_read", *args2())),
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
        module_throws=True,
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)))
    top.append(e.let("jd", e.import_local("jd", "json-dynamic.atz")))
    top.append(e.let("mj", e.import_local("mj", model_json.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("err_r", e.call_m(e.v("d"), "record", e.s("model-json error"))))
    top.append(e.call_m(e.v("err_r"), "impl", e.rec(p("code", _str(e)), p("detail", _str(e)))))
    top.append(e.let("err_t", e.fld(e.v("err_r"), "type")))
    _runtime(e, top)
    model_json.const_ops(e, top, "model_json_dynamic", e.lower(e.fld(e.v("tmd"), "graph", "type")), _op_bodies(e))
    model_json.ops_record(e, top, e.v)
    _build(e, top)
    model_json.layer_write_read(e, top, "model_json_dynamic")
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("error", e.rec(p("type", e.v("err_t")))),
                p("options", e.fld(e.v("mj"), "options")),
                p("defaults", e.fld(e.v("mj"), "defaults")),
                p("build", e.v("build")),
                p("write", e.fld(e.v("write_b"), "func")),
                p("read", e.fld(e.v("read_b"), "func")),
            )
        )
    )
    return top
