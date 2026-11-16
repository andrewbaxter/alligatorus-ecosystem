"""model-json-js.atz: model-json.atz's layer for the js target, over json-js.atz's parser and writer and a model's js
graph (themodel-js.atz): one js function per declared type writes its values as JSON and one reads them back, their
code composed by model-json.atz (the encoding, its options and its errors are its).

`build({graph, options})` (a host function) yields a codec (model-json.atz's): for every declared type `T` of the
graph a js function dependency `write_T((w, v))`, writing `v` (a `T`) through the json-js writer `w`, and `read_T((p,
ev))`, reading a `T` from the json-js parser `p` whose first event `ev` has been taken already; both throw
`error.type`, the js object `ModelJsonError` (`{code, detail}`, strings). `options` and `defaults` are
model-json.atz's; `write((codec, handle, value))` -> string and `read((codec, handle, text))` -> value are its
constant functions over this layer's codecs, for code staged into a js body declared to throw `error.type`.

The ops: json-js's payloads are strings already (`text` passes them through); integers are parsed exactly by
`BigInt` (a token with a fraction or an exponent is not an integer: `type`), range-checked as bigints and made
numbers up to 32 bits; floats by `Number` (`Math.fround` for 32 bits); numbers are written as js's `String` of them;
bytes are read through an array of numbers (`Uint8Array.from`) and written from `Array.from` of them; maps are
themodel-js's `Map`s, iterated through `Array.from` as `[key, value]` pairs.
"""

from ..eco_mb import p
from ..json import json_js
from ..target_mb import (
    errs_t,
    a,
    as_object,
    code_none,
    cv_of,
    graft,
    ok_cve,
    ret_m,
    set_func,
    staged_in,
    wrapper_data,
)
from . import model_json, themodel, themodel_js

FILE = "model-json-js.atz"

# A snippet in a constant op's body sits this deep below the module.
SNIPPET = 2


def _str(e):
    return e.mb.types_string()


def _up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def _lo(e, name):
    return e.lower(e.v(name))


def _js(e, name):
    return e.fld(e.v("js"), name)


def _jsk(e, kind, *fields):
    """A js.atz factory or declaration over a record of `fields`, at the module level."""
    return e.call(_js(e, kind), e.rec(*fields))


def _fn_t(e, params, ret, throws=None):
    fields = [p("params", e.tup(*params)), p("ret", ret)]
    if throws is not None:
        fields.append(p("throws", throws))
    return _jsk(e, "fn", *fields)


def _jt(e, name):
    """A js type in a snippet."""
    return _up(e, _js(e, name))


def _lit(e, text):
    return e.mb.as_(e.s(text), _jt(e, "string"))


def _throw(e, code, *detail):
    """Throws `error.type` from generated code; `detail` joined by js's `+` (Python strings or js strings)."""
    parts = [_lit(e, x) if isinstance(x, str) else x for x in detail]
    text = parts[0]
    for part in parts[1:]:
        text = e.mb.operator_add(text, part)
    return e.call(_jt(e, "throw"), e.mb.as_(e.rec(p("code", _lit(e, code)), p("detail", text)), _up(e, e.v("err_t"))))


def func_declare(e, name_expr, params, ty_):
    """Host code (in a function one stage below the module): js.atz's `func_declare` of a function named
    `name_expr` with the parameter names `params` and the function type `ty_`."""
    params_ = e.list_new(_str(e), *[e.s(x) for x in params])
    return e.call(e.lower(_js(e, "func_declare")), e.rec(p("name", name_expr), p("params", params_), p("ty", ty_)))


def _declarations(e, top):
    """The error type, the platform functions the ops call, and the run-time ops (js function dependencies)."""
    string, number, bigint, void = (_js(e, n) for n in ["string", "number", "bigint", "void"])
    top.append(e.let("err_t", _jsk(e, "object", p("name", e.s("ModelJsonError")))))
    top.append(
        _jsk(
            e,
            "members",
            p("object", e.v("err_t")),
            p("fields", e.rec(p("code", string), p("detail", string))),
            p("methods", e.rec()),
        )
    )
    top.append(e.let("syntax_t", _jsk(e, "object", p("name", e.s("SyntaxError")))))
    top.append(_jsk(e, "members", p("object", e.v("syntax_t")), p("fields", e.rec()), p("methods", e.rec())))
    top.append(e.let("nums_t", _jsk(e, "array", p("elem", number))))
    u8 = e.fld(e.v("js"), "uint8array", "type")
    for bind, name, ty_ in [
        ("big_of", "BigInt", _fn_t(e, [string], bigint, e.v("syntax_t"))),
        ("num_of", "Number", _fn_t(e, [string], number)),
        ("num_of_big", "Number", _fn_t(e, [bigint], number)),
        ("fround", "Math.fround", _fn_t(e, [number], number)),
        ("num_text", "String", _fn_t(e, [number], string)),
        ("big_text", "String", _fn_t(e, [bigint], string)),
        ("u8_from", "Uint8Array.from", _fn_t(e, [e.v("nums_t")], u8)),
        ("nums_from", "Array.from", _fn_t(e, [u8], e.v("nums_t"))),
    ]:
        top.append(e.let(bind, _jsk(e, "global_fn", p("name", e.s(name)), p("ty", ty_))))
    writer_t = e.fld(e.v("jj"), "writer", "type")

    def dep(name, params, ty_, body_):
        top.append(
            e.let(
                "rt_" + name,
                _jsk(
                    e,
                    "func_declare",
                    p("name", e.s("model_json_" + name)),
                    p("params", e.tup(*[e.s(x) for x in params])),
                    p("ty", ty_),
                ),
            )
        )
        top.append(e.let("rt_" + name, _jsk(e, "func_impl", p("dep", e.v("rt_" + name)), p("body", e.stage(body_)))))

    for piece in ["key", "string", "number"]:
        dep(piece, ["w", "s"], _fn_t(e, [writer_t, string], void), e.call(e.fld(e.v("w"), piece), e.v("s")))
    dep("text", ["s"], _fn_t(e, [string], string), e.seq(e.ret(e.v("s"))))
    dep("cat", ["a", "b"], _fn_t(e, [string, string], string), e.seq(e.ret(e.mb.operator_add(e.v("a"), e.v("b")))))
    dep("int_text", ["n"], _fn_t(e, [number], string), e.seq(e.ret(e.call(e.lower(e.v("num_text")), e.v("n")))))


# --- the constant ops ---


def _code(e, expr):
    return ret_m(e, ok_cve(e, staged_in(e, expr)))


def _view(e):
    return e.call_m0(e.v("ref"), "view")


def _loc(e):
    return a(e, "loc")


def _bigint(e, n):
    return e.mb.as_(e.n(n), _jt(e, "bigint"))


def _int_bounds(e, signed, bits):
    """The bounds of an integer type as bigint expressions (made exactly: a literal is a double)."""
    one = _bigint(e, 1)
    top = e.mb.operator_shl(one, _bigint(e, bits - 1 if signed else bits))
    if signed:
        return e.mb.operator_sub(_bigint(e, 0), top), e.mb.operator_sub(top, one)
    return _bigint(e, 0), e.mb.operator_sub(top, one)


def _parse_int(e, signed, bits):
    """Snippet: the number text bound as `__s` as an integer of the width: a bigint by `BigInt` (its failure: not an
    integer), bounded, made a number below 64 bits."""
    lo, hi = _int_bounds(e, signed, bits)
    big = e.mb.try_catch_finally(
        e.call(_up(e, e.v("big_of")), e.v("__s")),
        ("__se", _up(e, e.v("syntax_t")), _throw(e, "type", "not an integer: ", e.v("__s"))),
        None,
    )
    return e.seq(
        e.let("__b", big),
        e.if_only(
            e.if_else(
                e.mb.operator_lt(e.v("__b"), lo),
                e.mb.as_(e.b(True), _jt(e, "bool")),
                e.mb.operator_gt(e.v("__b"), hi),
            ),
            _throw(e, "range", "number out of range: ", e.v("__s")),
        ),
        e.mb.return_to("__pn", e.v("__b") if bits == 64 else e.call(_up(e, e.v("num_of_big")), e.v("__b"))),
    )


def _parse_num_body(e):
    """The number text, bound once in each snippet (its code value may carry code: grafted twice, it would run
    twice), as the int or float ref's value."""

    def snippet(stmts):
        return _code(e, e.mb.labeled("__pn", e.seq(e.let("__s", graft(e, e.v("s"))), stmts)))

    int_chain = e.mb.panic(e.s("model-json-js: no integer type has that width"))
    for signed in [True, False]:
        for bits in [8, 16, 32, 64]:
            cond = e.if_else(
                e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
                e.mb.as_(e.b(False), e.mb.types_bool()),
            )
            int_chain = e.if_else(cond, snippet(_parse_int(e, signed, bits)), int_chain)
    number = e.call(_up(e, e.v("num_of")), e.v("__s"))
    float_chain = e.if_else(
        e.eq(e.fld(e.v("__r"), "bits"), e.int_of(32)),
        snippet(e.mb.return_to("__pn", e.call(_up(e, e.v("fround")), number))),
        snippet(e.mb.return_to("__pn", number)),
    )
    return e.match_of(
        _view(e),
        "__r",
        e.mb.panic(e.s("model-json-js: parse_num of a ref that is not a number")),
        p("int", int_chain),
        p("float", float_chain),
    )


def _num_text_body(e):
    big = e.match_of(
        _view(e),
        "__r",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        p("int", e.eq(e.fld(e.v("__r"), "bits"), e.int_of(64))),
    )
    return e.if_else(
        big,
        _code(e, e.call(_up(e, e.v("big_text")), graft(e, e.v("v")))),
        _code(e, e.call(_up(e, e.v("num_text")), graft(e, e.v("v")))),
    )


def _call_value(e, value, *args):
    """Host statements returning the code calling the callable `eval.value` `value` (an empty value of a callable
    js type) over the code values `args`."""
    return [
        e.let("__fn", cv_of(e, code_none(e, _loc(e)), value)),
        _code(e, e.call(graft(e, e.v("__fn")), args[0] if len(args) == 1 else e.tup(*args))),
    ]


def _declared(e, wrapper):
    """The callable value of a declaration's lowering wrapper (`global_fn`'s result): the empty value of its type."""
    return e.call(e.eval_builtin("value_empty"), e.fld(wrapper_data(e, wrapper), "type"))


def _variant_call(e, ty_, key, arg):
    """Host statements returning the code of the tagged union `ty_`'s variant `key` made over `arg`."""
    vt = e.call(e.lower(_js(e, "h_variant")), e.rec(p("ty", ty_), p("key", e.mb.as_(e.s(key), e.mb.types_constkey()))))
    return _call_value(e, e.call(e.eval_builtin("value_empty"), vt), arg)


def _option_t(e):
    """The js option type of the ref `ref`'s type: the tagged union of `some` and `none` (`undefined`)."""

    def entry(key, ty_):
        return e.rec(p("key", e.mb.as_(e.s(key), e.mb.types_constkey())), p("ty", ty_))

    return e.call(
        e.lower(_js(e, "h_tagged")),
        e.rec(
            p(
                "variants",
                e.list_new(
                    e.rec(p("key", e.mb.types_constkey()), p("ty", e.mb.eval_type())),
                    entry("some", e.call_m(e.v("g"), "type_of", e.v("ref"))),
                    entry("none", e.mb.as_(e.lower(_js(e, "undefined")), e.mb.eval_type())),
                ),
            )
        ),
    )


def _op_bodies(e):
    """The constant ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(e, e.v(name))

    def mapinfo():
        return e.call_m(e.v("g"), "map", e.v("ref"))

    return {
        "num_text": _num_text_body(e),
        "parse_num": _parse_num_body(e),
        "list_new": e.seq(
            e.let("lt", e.call_m(e.v("g"), "type_of", e.v("ref"))), _code(e, e.mb.as_(e.tup(), _lo(e, "lt")))
        ),
        "bytes_new": _code(e, e.mb.as_(e.tup(), _up(e, e.v("nums_t")))),
        "bytes_finish": _code(e, e.call(_up(e, e.v("u8_from")), v("b"))),
        "bytes_items": _code(e, e.call(_up(e, e.v("nums_from")), v("v"))),
        "map_new": e.seq(*_call_value(e, _declared(e, e.call_m0(mapinfo(), "new")), e.tup())),
        "map_put": _code(e, e.call(e.fld(v("m"), "set"), e.tup(v("k"), v("v")))),
        "map_each": e.seq(*_call_value(e, _declared(e, e.call_m0(mapinfo(), "entries")), v("m"))),
        "map_key": _code(e, e.mb.field(v("en"), e.n(0))),
        "map_value": _code(e, e.mb.field(v("en"), e.n(1))),
        "some": e.seq(*_variant_call(e, _option_t(e), "some", v("v"))),
        "none": e.seq(*_variant_call(e, _option_t(e), "none", e.tup())),
        "variant": e.seq(
            *_call_value(
                e, e.call(e.eval_builtin("value_empty"), e.call_m(e.v("g"), "variant_type", e.v("vr"))), v("pl")
            )
        ),
        "throw": _code(e, e.call(_jt(e, "throw"), v("err"))),
        "writer_new": _code(e, e.call(_up(e, e.fld(e.v("jj"), "writer", "new")), e.tup())),
        "parser_of": _code(e, e.call(_up(e, e.fld(e.v("jj"), "parser", "new")), v("s"))),
    }


def _build(e, top):
    """`build({graph, options})`: the js function dependencies, declared, the codec made over them, then their
    bodies given."""
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    options_t = e.fld(e.v("mj"), "options_type")

    def jsh(name, *fields):
        return e.call(e.lower(_js(e, name)), e.rec(*fields))

    def jty(name):
        return e.mb.as_(e.lower(_js(e, name)), e.mb.eval_type())

    def fn_t(params, ret):
        return jsh(
            "h_fn",
            p("params", e.list_new(e.mb.eval_type(), *params)),
            p("ret", ret),
            p("throws", e.opt_some(e.mb.eval_type(), e.mb.as_(e.lower(e.v("err_t")), e.mb.eval_type()))),
        )

    def key_of(h):
        return e.mb.as_(e.call_m0(h, "id"), e.mb.types_constkey())

    def declare(prefix, params, ty_):
        return func_declare(e, e.cat(e.s(prefix), e.call_m0(e.v("h"), "name")), params, ty_)

    writer_t = e.mb.as_(e.lower(e.fld(e.v("jj"), "writer", "type")), e.mb.eval_type())
    parser_t = e.mb.as_(e.lower(e.fld(e.v("jj"), "parser", "type")), e.mb.eval_type())
    event_t = e.mb.as_(e.lower(e.fld(e.v("jj"), "event", "type")), e.mb.eval_type())
    undefined = jty("undefined")
    entry_t = e.rec(p("key", e.mb.types_constkey()), p("ty", e.mb.eval_type()))
    member_t = e.rec(p("name", _str(e)), p("ty", e.mb.eval_type()))

    def option_of(ty_):
        return jsh(
            "h_tagged",
            p(
                "variants",
                e.list_new(
                    entry_t,
                    e.rec(p("key", e.mb.as_(e.s("some"), e.mb.types_constkey())), p("ty", ty_)),
                    e.rec(p("key", e.mb.as_(e.s("none"), e.mb.types_constkey())), p("ty", undefined)),
                ),
            ),
        )

    set_func(
        e,
        top,
        "model_json_js",
        "build",
        e.rec(p("graph", e.fld(e.v("tmj"), "graph", "type")), p("options", options_t)),
        e.fld(e.v("mj"), "codec", "type"),
        e.seq(
            e.let("g", e.fld(e.v("arg"), "graph")),
            e.let("model", e.call_m0(e.v("g"), "model")),
            e.let("writers", e.call_m(value_map_t, "new", e.rec())),
            e.let("readers", e.call_m(value_map_t, "new", e.rec())),
            e.let("types", e.call_m(type_map_t, "new", e.rec())),
            e.let("partials", e.call_m(type_map_t, "new", e.rec())),
            # pass 1: a writer and a reader per declared type, declared, in the codec before any body compiles
            e.foreach(
                e.call_m0(e.v("model"), "handles"),
                "h",
                e.seq(
                    e.let("ht", e.call_m(e.v("g"), "type", e.v("h"))),
                    e.call_m(
                        e.v("writers"),
                        "put",
                        e.tup(
                            key_of(e.v("h")), declare("write_", ["w", "v"], fn_t([writer_t, e.v("ht")], jty("void")))
                        ),
                    ),
                    e.call_m(
                        e.v("readers"),
                        "put",
                        e.tup(key_of(e.v("h")), declare("read_", ["p", "ev"], fn_t([parser_t, event_t], e.v("ht")))),
                    ),
                    e.call_m(e.v("types"), "put", e.tup(key_of(e.v("h")), e.v("ht"))),
                    e.match_of(
                        e.call_m0(e.v("h"), "kind"),
                        "__k",
                        e.seq(),
                        p(
                            "struct",
                            e.seq(
                                e.let(
                                    "pt",
                                    jsh("h_object", p("name", e.cat(e.call_m0(e.v("h"), "name"), e.s(" partial")))),
                                ),
                                e.let("pfs", e.list_new(member_t)),
                                e.foreach(
                                    e.call_m0(e.v("h"), "fields"),
                                    "f",
                                    e.push(
                                        e.v("pfs"),
                                        e.rec(
                                            p("name", e.call_m0(e.v("f"), "name")),
                                            p(
                                                "ty",
                                                option_of(e.call_m(e.v("g"), "type_of", e.call_m0(e.v("f"), "type"))),
                                            ),
                                        ),
                                    ),
                                ),
                                jsh(
                                    "h_members",
                                    p("object", e.v("pt")),
                                    p("fields", e.v("pfs")),
                                    p("methods", e.list_new(member_t)),
                                ),
                                e.call_m(e.v("partials"), "put", e.tup(key_of(e.v("h")), e.v("pt"))),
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
                        p("err_t", e.mb.as_(e.lower(e.v("err_t")), e.mb.eval_type())),
                        p("int_t", jty("number")),
                        p("str_t", jty("string")),
                    ),
                ),
            ),
            # pass 2: the bodies
            e.foreach(
                e.call_m0(e.v("model"), "handles"),
                "h",
                e.seq(
                    jsh(
                        "func_impl",
                        p("dep", e.call_m(e.v("writers"), "get", key_of(e.v("h")))),
                        p("body", model_json.gen_body(e, "gen_write", e.v("w"), e.v("v"))),
                    ),
                    jsh(
                        "func_impl",
                        p("dep", e.call_m(e.v("readers"), "get", key_of(e.v("h")))),
                        p("body", model_json.gen_body(e, "gen_read", e.v("p"), e.v("ev"))),
                    ),
                ),
            ),
            e.ret(e.v("c")),
        ),
        # a definition function: module code calls it, and its set's errors are thrown there
        exc=errs_t(e),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tmj", e.import_local("tmj", themodel_js.FILE)))
    top.append(e.let("js", e.import_local("js", themodel_js.JS_FILE)))
    top.append(e.let("jj", e.import_local("jj", json_js.FILE)))
    top.append(e.let("mj", e.import_local("mj", model_json.FILE)))
    _declarations(e, top)
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    model_json.const_ops(e, top, "model_json_js", e.lower(e.fld(e.v("tmj"), "graph", "type")), _op_bodies(e))
    model_json.ops_record(e, top, lambda name: e.v("rt_" + name))
    _build(e, top)
    model_json.layer_write_read(e, top, "model_json_js")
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
