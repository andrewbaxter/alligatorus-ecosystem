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

from ..eco_mb import entry
from ..json import json_js
from ..target_mb import (
    errors_type,
    argument,
    as_object,
    code_none,
    code_value_of,
    graft,
    ok_code_value,
    return_method,
    set_function,
    staged_in,
    wrapper_data,
)
from . import model_json, themodel, themodel_js

FILE = "model-json-js.atz"

# A snippet in a constant op's body sits this deep below the module.
SNIPPET = 2


def _str(builder):
    return builder.module_builder.types_string()


def _up(builder, expr):
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def _lo(builder, name):
    return builder.lower(builder.use(name))


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def _jsk(builder, kind, *fields):
    """A js.atz factory or declaration over a record of `fields`, at the module level."""
    return builder.call(_js(builder, kind), builder.record(*fields))


def _fn_t(builder, params, ret, throws=None):
    fields = [entry("params", builder.tuple(*params)), entry("ret", ret)]
    if throws is not None:
        fields.append(entry("throws", throws))
    return _jsk(builder, "fn", *fields)


def _jt(builder, name):
    """A js type in a snippet."""
    return _up(builder, _js(builder, name))


def _lit(builder, text):
    return builder.module_builder.as_(builder.string(text), _jt(builder, "string"))


def _throw(builder, code, *detail):
    """Throws `error.type` from generated code; `detail` joined by js's `+` (Python strings or js strings)."""
    parts = [_lit(builder, x) if isinstance(x, str) else x for x in detail]
    text = parts[0]
    for part in parts[1:]:
        text = builder.module_builder.operator_add(text, part)
    return builder.call(
        _jt(builder, "throw"),
        builder.module_builder.as_(
            builder.record(entry("code", _lit(builder, code)), entry("detail", text)),
            _up(builder, builder.use("err_t")),
        ),
    )


def _declarations(builder, top):
    """The error type, the platform functions the ops call, and the run-time ops (js function dependencies)."""
    string, number, bigint, void = (_js(builder, n) for n in ["string", "number", "bigint", "void"])
    top.append(builder.let("err_t", _jsk(builder, "object", entry("name", builder.string("ModelJsonError")))))
    top.append(
        _jsk(
            builder,
            "members",
            entry("object", builder.use("err_t")),
            entry("fields", builder.record(entry("code", string), entry("detail", string))),
            entry("methods", builder.record()),
        )
    )
    top.append(builder.let("syntax_t", _jsk(builder, "object", entry("name", builder.string("SyntaxError")))))
    top.append(
        _jsk(
            builder,
            "members",
            entry("object", builder.use("syntax_t")),
            entry("fields", builder.record()),
            entry("methods", builder.record()),
        )
    )
    top.append(builder.let("nums_t", _jsk(builder, "array", entry("elem", number))))
    u8 = builder.field(builder.use("js"), "uint8array", "type")
    for bind, name, ty_ in [
        ("big_of", "BigInt", _fn_t(builder, [string], bigint, builder.use("syntax_t"))),
        ("num_of", "Number", _fn_t(builder, [string], number)),
        ("num_of_big", "Number", _fn_t(builder, [bigint], number)),
        ("fround", "Math.fround", _fn_t(builder, [number], number)),
        ("num_text", "String", _fn_t(builder, [number], string)),
        ("big_text", "String", _fn_t(builder, [bigint], string)),
        ("u8_from", "Uint8Array.from", _fn_t(builder, [builder.use("nums_t")], u8)),
        ("nums_from", "Array.from", _fn_t(builder, [u8], builder.use("nums_t"))),
    ]:
        top.append(builder.let(bind, _jsk(builder, "global_fn", entry("name", builder.string(name)), entry("ty", ty_))))
    writer_t = builder.field(builder.use("jj"), "writer", "type")

    def dep(name, params, ty_, body_):
        top.append(
            builder.let(
                "rt_" + name,
                _jsk(
                    builder,
                    "func_declare",
                    entry("name", builder.string("model_json_" + name)),
                    entry("params", builder.tuple(*[builder.string(x) for x in params])),
                    entry("ty", ty_),
                ),
            )
        )
        top.append(
            builder.let(
                "rt_" + name,
                _jsk(
                    builder, "func_impl", entry("dep", builder.use("rt_" + name)), entry("body", builder.stage(body_))
                ),
            )
        )

    for piece in ["key", "string", "number"]:
        dep(
            piece,
            ["w", "s"],
            _fn_t(builder, [writer_t, string], void),
            builder.call(builder.field(builder.use("w"), piece), builder.use("s")),
        )
    dep("text", ["s"], _fn_t(builder, [string], string), builder.sequence(builder.return_(builder.use("s"))))
    dep(
        "cat",
        ["a", "b"],
        _fn_t(builder, [string, string], string),
        builder.sequence(builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b")))),
    )
    dep(
        "int_text",
        ["n"],
        _fn_t(builder, [number], string),
        builder.sequence(builder.return_(builder.call(builder.lower(builder.use("num_text")), builder.use("n")))),
    )


# --- the constant ops ---


def _code(builder, expr):
    return return_method(builder, ok_code_value(builder, staged_in(builder, expr)))


def _view(builder):
    return builder.call_method_no_argument(builder.use("ref"), "view")


def _loc(builder):
    return argument(builder, "loc")


def _bigint(builder, n):
    return builder.module_builder.as_(builder.number(n), _jt(builder, "bigint"))


def _int_bounds(builder, signed, bits):
    """The bounds of an integer type as bigint expressions (made exactly: a literal is a double)."""
    one = _bigint(builder, 1)
    top = builder.module_builder.operator_shl(one, _bigint(builder, bits - 1 if signed else bits))
    if signed:
        return builder.module_builder.operator_sub(_bigint(builder, 0), top), builder.module_builder.operator_sub(
            top, one
        )
    return _bigint(builder, 0), builder.module_builder.operator_sub(top, one)


def _parse_int(builder, signed, bits):
    """Snippet: the number text bound as `__s` as an integer of the width: a bigint by `BigInt` (its failure: not an
    integer), bounded, made a number below 64 bits."""
    lo, hi = _int_bounds(builder, signed, bits)
    big = builder.module_builder.try_catch_finally(
        builder.call(_up(builder, builder.use("big_of")), builder.use("__s")),
        (
            "__se",
            _up(builder, builder.use("syntax_t")),
            _throw(builder, "type", "not an integer: ", builder.use("__s")),
        ),
        None,
    )
    return builder.sequence(
        builder.let("__b", big),
        builder.if_only(
            builder.if_else(
                builder.module_builder.operator_lt(builder.use("__b"), lo),
                builder.module_builder.as_(builder.boolean(True), _jt(builder, "bool")),
                builder.module_builder.operator_gt(builder.use("__b"), hi),
            ),
            _throw(builder, "range", "number out of range: ", builder.use("__s")),
        ),
        builder.module_builder.return_to(
            "__pn",
            (
                builder.use("__b")
                if bits == 64
                else builder.call(_up(builder, builder.use("num_of_big")), builder.use("__b"))
            ),
        ),
    )


def _parse_num_body(builder):
    """The number text, bound once in each snippet (its code value may carry code: grafted twice, it would run
    twice), as the int or float ref's value."""

    def snippet(stmts):
        return _code(
            builder,
            builder.module_builder.labeled(
                "__pn", builder.sequence(builder.let("__s", graft(builder, builder.use("s"))), stmts)
            ),
        )

    int_chain = builder.module_builder.panic(builder.string("model-json-js: no integer type has that width"))
    for signed in [True, False]:
        for bits in [8, 16, 32, 64]:
            cond = builder.if_else(
                builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
                (
                    builder.field(builder.use("__r"), "signed")
                    if signed
                    else builder.not_(builder.field(builder.use("__r"), "signed"))
                ),
                builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
            )
            int_chain = builder.if_else(cond, snippet(_parse_int(builder, signed, bits)), int_chain)
    number = builder.call(_up(builder, builder.use("num_of")), builder.use("__s"))
    float_chain = builder.if_else(
        builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(32)),
        snippet(builder.module_builder.return_to("__pn", builder.call(_up(builder, builder.use("fround")), number))),
        snippet(builder.module_builder.return_to("__pn", number)),
    )
    return builder.match_of(
        _view(builder),
        "__r",
        builder.module_builder.panic(builder.string("model-json-js: parse_num of a ref that is not a number")),
        entry("int", int_chain),
        entry("float", float_chain),
    )


def _num_text_body(builder):
    big = builder.match_of(
        _view(builder),
        "__r",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        entry("int", builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(64))),
    )
    return builder.if_else(
        big,
        _code(builder, builder.call(_up(builder, builder.use("big_text")), graft(builder, builder.use("v")))),
        _code(builder, builder.call(_up(builder, builder.use("num_text")), graft(builder, builder.use("v")))),
    )


def _call_value(builder, value, *args):
    """Host statements returning the code calling the callable `eval.value` `value` (an empty value of a callable
    js type) over the code values `args`."""
    return [
        builder.let("__fn", code_value_of(builder, code_none(builder, _loc(builder)), value)),
        _code(
            builder,
            builder.call(graft(builder, builder.use("__fn")), args[0] if len(args) == 1 else builder.tuple(*args)),
        ),
    ]


def _declared(builder, wrapper):
    """The callable value of a declaration's lowering wrapper (`global_fn`'s result): the empty value of its type."""
    return builder.call(builder.eval_builtin("value_empty"), builder.field(wrapper_data(builder, wrapper), "type"))


def _variant_call(builder, ty_, key, arg):
    """Host statements returning the code of the tagged union `ty_`'s variant `key` made over `arg`."""
    vt = builder.call(
        builder.lower(_js(builder, "h_variant")),
        builder.record(
            entry("ty", ty_),
            entry("key", builder.module_builder.as_(builder.string(key), builder.module_builder.types_constkey())),
        ),
    )
    return _call_value(builder, builder.call(builder.eval_builtin("value_empty"), vt), arg)


def _option_t(builder):
    """The js option type of the ref `ref`'s type: the tagged union of `some` and `none` (`undefined`)."""

    def option_variant(key, ty_):
        return builder.record(
            entry("key", builder.module_builder.as_(builder.string(key), builder.module_builder.types_constkey())),
            entry("ty", ty_),
        )

    return builder.call(
        builder.lower(_js(builder, "h_tagged")),
        builder.record(
            entry(
                "variants",
                builder.list_new(
                    builder.record(
                        entry("key", builder.module_builder.types_constkey()),
                        entry("ty", builder.module_builder.eval_type()),
                    ),
                    option_variant("some", builder.call_method(builder.use("g"), "type_of", builder.use("ref"))),
                    option_variant(
                        "none",
                        builder.module_builder.as_(
                            builder.lower(_js(builder, "undefined")), builder.module_builder.eval_type()
                        ),
                    ),
                ),
            )
        ),
    )


def _op_bodies(builder):
    """The constant ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(builder, builder.use(name))

    def mapinfo():
        return builder.call_method(builder.use("g"), "map", builder.use("ref"))

    return {
        "num_text": _num_text_body(builder),
        "parse_num": _parse_num_body(builder),
        "list_new": builder.sequence(
            builder.let("lt", builder.call_method(builder.use("g"), "type_of", builder.use("ref"))),
            _code(builder, builder.module_builder.as_(builder.tuple(), _lo(builder, "lt"))),
        ),
        "bytes_new": _code(builder, builder.module_builder.as_(builder.tuple(), _up(builder, builder.use("nums_t")))),
        "bytes_finish": _code(builder, builder.call(_up(builder, builder.use("u8_from")), v("b"))),
        "bytes_items": _code(builder, builder.call(_up(builder, builder.use("nums_from")), v("v"))),
        "map_new": builder.sequence(
            *_call_value(
                builder, _declared(builder, builder.call_method_no_argument(mapinfo(), "new")), builder.tuple()
            )
        ),
        "map_put": _code(builder, builder.call(builder.field(v("m"), "set"), builder.tuple(v("k"), v("v")))),
        "map_each": builder.sequence(
            *_call_value(builder, _declared(builder, builder.call_method_no_argument(mapinfo(), "entries")), v("m"))
        ),
        "map_key": _code(builder, builder.module_builder.field(v("en"), builder.number(0))),
        "map_value": _code(builder, builder.module_builder.field(v("en"), builder.number(1))),
        "some": builder.sequence(*_variant_call(builder, _option_t(builder), "some", v("v"))),
        "none": builder.sequence(*_variant_call(builder, _option_t(builder), "none", builder.tuple())),
        "variant": builder.sequence(
            *_call_value(
                builder,
                builder.call(
                    builder.eval_builtin("value_empty"),
                    builder.call_method(builder.use("g"), "variant_type", builder.use("vr")),
                ),
                v("pl"),
            )
        ),
        "throw": _code(builder, builder.call(_jt(builder, "throw"), v("err"))),
        "writer_new": _code(
            builder, builder.call(_up(builder, builder.field(builder.use("jj"), "writer", "new")), builder.tuple())
        ),
        "parser_of": _code(
            builder, builder.call(_up(builder, builder.field(builder.use("jj"), "parser", "new")), v("s"))
        ),
    }


def _build(builder, top):
    """`build({graph, options})`: the js function dependencies, declared, the codec made over them, then their
    bodies given."""
    value_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
    type_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    options_t = builder.field(builder.use("mj"), "options_type")

    def jsh(name, *fields):
        return builder.call(builder.lower(_js(builder, name)), builder.record(*fields))

    def jty(name):
        return builder.module_builder.as_(builder.lower(_js(builder, name)), builder.module_builder.eval_type())

    def fn_t(params, ret):
        return jsh(
            "h_fn",
            entry("params", builder.list_new(builder.module_builder.eval_type(), *params)),
            entry("ret", ret),
            entry(
                "throws",
                builder.option_some(
                    builder.module_builder.eval_type(),
                    builder.module_builder.as_(builder.lower(builder.use("err_t")), builder.module_builder.eval_type()),
                ),
            ),
        )

    def key_of(h):
        return builder.module_builder.as_(
            builder.call_method_no_argument(h, "id"), builder.module_builder.types_constkey()
        )

    def declare(prefix, params, ty_):
        return jsh(
            "func_declare",
            entry(
                "name",
                builder.concatenate(builder.string(prefix), builder.call_method_no_argument(builder.use("h"), "name")),
            ),
            entry("params", builder.list_new(_str(builder), *[builder.string(x) for x in params])),
            entry("ty", ty_),
        )

    writer_t = builder.module_builder.as_(
        builder.lower(builder.field(builder.use("jj"), "writer", "type")), builder.module_builder.eval_type()
    )
    parser_t = builder.module_builder.as_(
        builder.lower(builder.field(builder.use("jj"), "parser", "type")), builder.module_builder.eval_type()
    )
    event_t = builder.module_builder.as_(
        builder.lower(builder.field(builder.use("jj"), "event", "type")), builder.module_builder.eval_type()
    )
    undefined = jty("undefined")
    entry_t = builder.record(
        entry("key", builder.module_builder.types_constkey()), entry("ty", builder.module_builder.eval_type())
    )
    member_t = builder.record(entry("name", _str(builder)), entry("ty", builder.module_builder.eval_type()))

    def option_of(ty_):
        return jsh(
            "h_tagged",
            entry(
                "variants",
                builder.list_new(
                    entry_t,
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(builder.string("some"), builder.module_builder.types_constkey()),
                        ),
                        entry("ty", ty_),
                    ),
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(builder.string("none"), builder.module_builder.types_constkey()),
                        ),
                        entry("ty", undefined),
                    ),
                ),
            ),
        )

    set_function(
        builder,
        top,
        "model_json_js",
        "build",
        builder.record(entry("graph", builder.field(builder.use("tmj"), "graph", "type")), entry("options", options_t)),
        builder.field(builder.use("mj"), "codec", "type"),
        builder.sequence(
            builder.let("g", builder.field(builder.use("arg"), "graph")),
            builder.let("model", builder.call_method_no_argument(builder.use("g"), "model")),
            builder.let("writers", builder.call_method(value_map_t, "new", builder.record())),
            builder.let("readers", builder.call_method(value_map_t, "new", builder.record())),
            builder.let("types", builder.call_method(type_map_t, "new", builder.record())),
            builder.let("partials", builder.call_method(type_map_t, "new", builder.record())),
            # pass 1: a writer and a reader per declared type, declared, in the codec before any body compiles
            builder.foreach(
                builder.call_method_no_argument(builder.use("model"), "handles"),
                "h",
                builder.sequence(
                    builder.let("ht", builder.call_method(builder.use("g"), "type", builder.use("h"))),
                    builder.call_method(
                        builder.use("writers"),
                        "put",
                        builder.tuple(
                            key_of(builder.use("h")),
                            declare("write_", ["w", "v"], fn_t([writer_t, builder.use("ht")], jty("void"))),
                        ),
                    ),
                    builder.call_method(
                        builder.use("readers"),
                        "put",
                        builder.tuple(
                            key_of(builder.use("h")),
                            declare("read_", ["p", "ev"], fn_t([parser_t, event_t], builder.use("ht"))),
                        ),
                    ),
                    builder.call_method(
                        builder.use("types"), "put", builder.tuple(key_of(builder.use("h")), builder.use("ht"))
                    ),
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("h"), "kind"),
                        "__k",
                        builder.sequence(),
                        entry(
                            "struct",
                            builder.sequence(
                                builder.let(
                                    "pt",
                                    jsh(
                                        "h_object",
                                        entry(
                                            "name",
                                            builder.concatenate(
                                                builder.call_method_no_argument(builder.use("h"), "name"),
                                                builder.string(" partial"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("pfs", builder.list_new(member_t)),
                                builder.foreach(
                                    builder.call_method_no_argument(builder.use("h"), "fields"),
                                    "f",
                                    builder.push(
                                        builder.use("pfs"),
                                        builder.record(
                                            entry("name", builder.call_method_no_argument(builder.use("f"), "name")),
                                            entry(
                                                "ty",
                                                option_of(
                                                    builder.call_method(
                                                        builder.use("g"),
                                                        "type_of",
                                                        builder.call_method_no_argument(builder.use("f"), "type"),
                                                    )
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                jsh(
                                    "h_members",
                                    entry("object", builder.use("pt")),
                                    entry("fields", builder.use("pfs")),
                                    entry("methods", builder.list_new(member_t)),
                                ),
                                builder.call_method(
                                    builder.use("partials"),
                                    "put",
                                    builder.tuple(key_of(builder.use("h")), builder.use("pt")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "c",
                builder.call(
                    builder.lower(builder.field(builder.use("mj"), "codec", "new")),
                    builder.record(
                        entry("model", builder.use("model")),
                        entry("options", builder.field(builder.use("arg"), "options")),
                        entry("target", as_object(builder, builder.use("g"))),
                        entry("types", builder.use("types")),
                        entry("partials", builder.use("partials")),
                        entry("writers", builder.use("writers")),
                        entry("readers", builder.use("readers")),
                        entry(
                            "err_t",
                            builder.module_builder.as_(
                                builder.lower(builder.use("err_t")), builder.module_builder.eval_type()
                            ),
                        ),
                        entry("int_t", jty("number")),
                        entry("str_t", jty("string")),
                    ),
                ),
            ),
            # pass 2: the bodies
            builder.foreach(
                builder.call_method_no_argument(builder.use("model"), "handles"),
                "h",
                builder.sequence(
                    jsh(
                        "func_impl",
                        entry("dep", builder.call_method(builder.use("writers"), "get", key_of(builder.use("h")))),
                        entry("body", model_json.gen_body(builder, "gen_write", builder.use("w"), builder.use("v"))),
                    ),
                    jsh(
                        "func_impl",
                        entry("dep", builder.call_method(builder.use("readers"), "get", key_of(builder.use("h")))),
                        entry("body", model_json.gen_body(builder, "gen_read", builder.use("p"), builder.use("ev"))),
                    ),
                ),
            ),
            builder.return_(builder.use("c")),
        ),
        # a definition function: module code calls it, and its set's errors are thrown there
        exception_type=errors_type(builder),
    )


def module(builder):
    top = []
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)))
    top.append(builder.let("js", builder.import_local("js", themodel_js.JS_FILE)))
    top.append(builder.let("jj", builder.import_local("jj", json_js.FILE)))
    top.append(builder.let("mj", builder.import_local("mj", model_json.FILE)))
    _declarations(builder, top)
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    model_json.const_ops(
        builder,
        top,
        "model_json_js",
        builder.lower(builder.field(builder.use("tmj"), "graph", "type")),
        _op_bodies(builder),
    )
    model_json.ops_record(builder, top, lambda name: builder.use("rt_" + name))
    _build(builder, top)
    model_json.layer_write_read(builder, top, "model_json_js")
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry("error", builder.record(entry("type", builder.use("err_t")))),
                entry("options", builder.field(builder.use("mj"), "options")),
                entry("defaults", builder.field(builder.use("mj"), "defaults")),
                entry("build", builder.use("build")),
                entry("write", builder.field(builder.use("write_b"), "func")),
                entry("read", builder.field(builder.use("read_b"), "func")),
            )
        )
    )
    return top
