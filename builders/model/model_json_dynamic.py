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

from ..eco_mb import entry
from ..target_mb import (
    errors_type,
    as_object,
    graft,
    ok_code_value,
    return_method,
    set_function,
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


def _str(builder):
    return builder.module_builder.types_string()


def _ubytes_t(builder):
    return builder.list_type(builder.module_builder.builtin("types", "ubyte"))


def _tm(builder, *path):
    return builder.field(builder.use("tm"), *path)


def _up(builder, expr):
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def _lo(builder, name):
    return builder.lower(builder.use(name))


def _func(builder, out, name, arg_type, ret, body_, throws=False, module_throws=False):
    """A run-time function of the set; `throws`: it declares `error.type`; `module_throws`: it is a definition
    function module code calls, throwing its set's compile errors there (`list(expr_err)`)."""
    exc = builder.use("err_t") if throws else errors_type(builder) if module_throws else None
    set_function(builder, out, "model_json_dynamic", name, arg_type, ret, body_, exc)


def _throw(builder, code, detail):
    """Throws `error.type` from generated code; `code` a Python string, `detail` a dynamic string expression."""
    return builder.module_builder.throw_(
        builder.module_builder.as_(
            builder.record(entry("code", builder.string(code)), entry("detail", detail)),
            _up(builder, builder.use("err_t")),
        )
    )


def _runtime(builder, top):
    """The run-time ops (`key`, `string`, `number`, `text`, `cat`, `int_text`) and the number parsers they and the
    constant ops call (a builtin's function value cannot be lifted into generated code; a module function's can)."""
    for name, builtin, prim in [
        ("parse_long", "str_to_long", "long"),
        ("parse_ulong", "str_to_ulong", "long"),
        ("parse_double", "str_to_double", "double"),
    ]:
        _func(
            builder,
            top,
            name,
            _str(builder),
            builder.call(builder.module_builder.types_option(), builder.module_builder.builtin("types", prim)),
            builder.sequence(builder.return_(builder.call(builder.eval_builtin(builtin), builder.use("arg")))),
        )
    _func(
        builder,
        top,
        "utf8",
        _str(builder),
        _ubytes_t(builder),
        builder.sequence(
            builder.let("__out", builder.list_new(builder.module_builder.builtin("types", "ubyte"))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "__sb",
                builder.push(
                    builder.use("__out"),
                    builder.call_method(builder.use("__sb"), "wrap", builder.module_builder.builtin("types", "ubyte")),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    writer_t = builder.field(builder.use("jd"), "writer", "type")
    for piece in ["key", "string", "number"]:
        _func(
            builder,
            top,
            piece,
            builder.tuple(writer_t, _str(builder)),
            None,
            builder.call_method(
                builder.module_builder.field(builder.use("arg"), builder.number(0)),
                piece,
                builder.call(
                    builder.lower(builder.use("utf8")),
                    builder.module_builder.field(builder.use("arg"), builder.number(1)),
                ),
            ),
        )
    _func(
        builder,
        top,
        "text",
        _ubytes_t(builder),
        _str(builder),
        builder.sequence(
            builder.let("__signed", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use("arg"),
                "__b",
                builder.push(
                    builder.use("__signed"),
                    builder.call_method(builder.use("__b"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__signed")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
                    entry(
                        "none",
                        builder.module_builder.throw_(
                            builder.module_builder.as_(
                                builder.record(
                                    entry("code", builder.string("utf8")),
                                    entry("detail", builder.concatenate(builder.string("text that is not UTF-8"))),
                                ),
                                builder.lower(builder.use("err_t")),
                            )
                        ),
                    ),
                )
            ),
        ),
        throws=True,
    )
    _func(
        builder,
        top,
        "cat",
        builder.tuple(_str(builder), _str(builder)),
        _str(builder),
        builder.sequence(
            builder.return_(
                builder.concatenate(
                    builder.module_builder.field(builder.use("arg"), builder.number(0)),
                    builder.module_builder.field(builder.use("arg"), builder.number(1)),
                )
            )
        ),
    )
    _func(
        builder,
        top,
        "int_text",
        builder.module_builder.types_int(),
        _str(builder),
        builder.sequence(builder.return_(builder.to_string(builder.use("arg")))),
    )


# --- the constant ops ---


def _code(builder, expr):
    return return_method(builder, ok_code_value(builder, staged_in(builder, expr)))


def _view(builder):
    return builder.call_method_no_argument(builder.use("ref"), "view")


def _part(builder, kind, field):
    """The ref's `field` part (a list's `elem`, a map's `key` or `value`), the ref being a `kind`."""
    return builder.match_of(
        _view(builder),
        "__r",
        builder.module_builder.panic(builder.string("model-json-dynamic: the op's ref is not a " + kind)),
        entry(kind, builder.field(builder.use("__r"), field)),
    )


def _parse_int(builder, s):
    """Snippet: the number text `s` as the integer type `it`: parsed as a long (an unsigned long for ulong), bounded
    for the narrower types, converted by `wrap` (exact within the bounds)."""
    parse = builder.if_else(
        _lo(builder, "is_ulong"),
        builder.call(_up(builder, builder.use("parse_ulong")), s),
        builder.call(_up(builder, builder.use("parse_long")), s),
    )
    return builder.match_of(
        parse,
        "__n",
        None,
        entry(
            "some",
            builder.module_builder.labeled(
                "__iv",
                builder.sequence(
                    builder.let("__l", builder.use("__n")),
                    builder.if_only(
                        builder.if_else(
                            _lo(builder, "bounded"),
                            builder.if_else(
                                builder.module_builder.operator_lt(builder.use("__l"), _lo(builder, "lo")),
                                builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                                builder.module_builder.operator_gt(builder.use("__l"), _lo(builder, "hi")),
                            ),
                            builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                        ),
                        _throw(builder, "range", builder.concatenate(builder.string("number out of range: "), s)),
                    ),
                    builder.module_builder.return_to(
                        "__iv", builder.call_method(builder.use("__l"), "wrap", _lo(builder, "it"))
                    ),
                ),
            ),
        ),
        entry("none", _throw(builder, "type", builder.concatenate(builder.string("not an integer: "), s))),
    )


def _parse_float(builder, s, narrow):
    return builder.match_of(
        builder.call(_up(builder, builder.use("parse_double")), s),
        "__d",
        None,
        entry(
            "some",
            (
                builder.call_method(builder.use("__d"), "to_float", builder.lower(builder.types_float()))
                if narrow
                else builder.use("__d")
            ),
        ),
        entry("none", _throw(builder, "type", builder.concatenate(builder.string("not a number: "), s))),
    )


def _parse_num_body(builder):
    # the text is bound once in each snippet (its code value may carry code: grafted twice, it would run twice)
    s = builder.use("__s")
    int_chain = builder.module_builder.panic(builder.string("model-json-dynamic: no integer type has that width"))
    for (signed, bits), (tname, lo, hi) in reversed(list(INT_BOUNDS.items())):
        cond = builder.if_else(
            builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
            (
                builder.field(builder.use("__r"), "signed")
                if signed
                else builder.not_(builder.field(builder.use("__r"), "signed"))
            ),
            builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        )
        bounded = lo is not None
        int_chain = builder.if_else(
            cond,
            builder.sequence(
                builder.let("it", builder.module_builder.builtin("types", tname)),
                builder.let(
                    "is_ulong",
                    builder.module_builder.as_(builder.boolean(tname == "ulong"), builder.module_builder.types_bool()),
                ),
                builder.let(
                    "bounded", builder.module_builder.as_(builder.boolean(bounded), builder.module_builder.types_bool())
                ),
                builder.let(
                    "lo",
                    builder.module_builder.as_(
                        builder.number(lo if bounded else 0), builder.module_builder.types_long()
                    ),
                ),
                builder.let(
                    "hi",
                    builder.module_builder.as_(
                        builder.number(hi if bounded else 0), builder.module_builder.types_long()
                    ),
                ),
                _code(
                    builder,
                    builder.module_builder.labeled(
                        "__pn",
                        builder.sequence(
                            builder.let("__s", graft(builder, builder.use("s"))),
                            builder.module_builder.return_to("__pn", _parse_int(builder, s)),
                        ),
                    ),
                ),
            ),
            int_chain,
        )
    float_chain = builder.module_builder.panic(builder.string("model-json-dynamic: no float type has that width"))
    for bits in [64, 32]:
        float_chain = builder.if_else(
            builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
            _code(
                builder,
                builder.module_builder.labeled(
                    "__pn",
                    builder.sequence(
                        builder.let("__s", graft(builder, builder.use("s"))),
                        builder.module_builder.return_to("__pn", _parse_float(builder, s, bits == 32)),
                    ),
                ),
            ),
            float_chain,
        )
    return builder.match_of(
        _view(builder),
        "__r",
        builder.module_builder.panic(builder.string("model-json-dynamic: parse_num of a ref that is not a number")),
        entry("int", int_chain),
        entry("float", float_chain),
    )


def _op_bodies(builder):
    """The constant ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(builder, builder.use(name))

    def map_part(field):
        """An entry's key or value, unboxed (`as` its dynamic type) when the ref's part is a primitive."""
        return builder.sequence(
            builder.let("pref", _part(builder, "map", field)),
            builder.if_else(
                variant_is(
                    builder, builder.call_method_no_argument(builder.use("pref"), "view"), "bool", "int", "float"
                ),
                builder.sequence(
                    builder.let("pt", builder.call_method(builder.use("g"), "type_of", builder.use("pref"))),
                    _code(builder, builder.module_builder.as_(builder.field(v("en"), field), _lo(builder, "pt"))),
                ),
                _code(builder, builder.field(v("en"), field)),
            ),
        )

    def option(variant, arg):
        return builder.sequence(
            builder.let("et", builder.call_method(builder.use("g"), "type_of", builder.use("ref"))),
            _code(
                builder,
                builder.call_method(
                    builder.call(builder.module_builder.types_option(), _lo(builder, "et")), variant, arg
                ),
            ),
        )

    return {
        "num_text": _code(builder, builder.to_string(v("v"))),
        "parse_num": _parse_num_body(builder),
        "list_new": builder.sequence(
            builder.let("et", builder.call_method(builder.use("g"), "type_of", _part(builder, "list", "elem"))),
            _code(builder, builder.call_method(builder.list_type(_lo(builder, "et")), "new", builder.tuple())),
        ),
        "bytes_new": _code(builder, builder.list_new(builder.module_builder.builtin("types", "ubyte"))),
        "bytes_finish": _code(builder, v("b")),
        "bytes_items": _code(builder, v("v")),
        "map_new": builder.sequence(
            builder.let("kbt", builder.call_method(builder.use("g"), "boxed", _part(builder, "map", "key"))),
            builder.let("vbt", builder.call_method(builder.use("g"), "boxed", _part(builder, "map", "value"))),
            _code(
                builder,
                builder.call_method(
                    builder.map_type(_lo(builder, "kbt"), _lo(builder, "vbt")), "new", builder.record()
                ),
            ),
        ),
        "map_put": _code(builder, builder.call_method(v("m"), "put", builder.tuple(v("k"), v("v")))),
        "map_each": _code(builder, v("m")),
        "map_key": map_part("key"),
        "map_value": map_part("value"),
        "some": option("some", v("v")),
        "none": option("none", builder.tuple()),
        "variant": builder.sequence(
            *themodel_dynamic.union_statements(builder, builder.use("g"), builder.use("vr"), builder.use("pl"), "__u"),
            return_method(builder, ok_code_value(builder, builder.use("__u"))),
        ),
        "throw": _code(builder, builder.module_builder.throw_(v("err"))),
        "writer_new": _code(
            builder, builder.call(_up(builder, builder.field(builder.use("jd"), "writer", "new")), builder.tuple())
        ),
        "parser_of": _code(
            builder,
            builder.call(
                _up(builder, builder.field(builder.use("jd"), "parser", "new")),
                builder.call(
                    _up(builder, builder.field(builder.use("jd"), "reader", "new")),
                    builder.record(
                        entry("bytes", builder.call(_up(builder, builder.use("utf8")), v("s"))),
                        entry("pos", builder.int_of(0)),
                    ),
                ),
            ),
        ),
    }


def _build(builder, top):
    """`build({graph, options})`."""
    handle_t = builder.lower(_tm(builder, "handle", "type"))
    typeof = builder.lower(builder.field(builder.use("tmd"), "typeof"))
    writer_t = builder.lower(builder.field(builder.use("jd"), "writer", "type"))
    parser_t = builder.lower(builder.field(builder.use("jd"), "parser", "type"))
    event_t = builder.lower(builder.field(builder.use("jd"), "event", "type"))
    err_t = builder.lower(builder.use("err_t"))
    value_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
    type_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    options_t = builder.field(builder.use("mj"), "options_type")

    def key_of(h):
        return builder.module_builder.as_(
            builder.call_method_no_argument(h, "id"), builder.module_builder.types_constkey()
        )

    def args2():
        return [
            builder.module_builder.field(builder.use("arg"), builder.number(0)),
            builder.module_builder.field(builder.use("arg"), builder.number(1)),
        ]

    _func(
        builder,
        top,
        "build",
        builder.record(entry("graph", builder.field(builder.use("tmd"), "graph", "type")), entry("options", options_t)),
        builder.field(builder.use("mj"), "codec", "type"),
        builder.sequence(
            builder.let("g", builder.field(builder.use("arg"), "graph")),
            builder.let("model", builder.call_method_no_argument(builder.use("g"), "model")),
            builder.let("d0", builder.define()),
            builder.let(
                "fb_t",
                builder.call(
                    typeof, builder.call_method(builder.use("d0"), "func", builder.string("model-json probe"))
                ),
            ),
            builder.let("dc", builder.define()),
            builder.let("writers", builder.call_method(value_map_t, "new", builder.record())),
            builder.let("readers", builder.call_method(value_map_t, "new", builder.record())),
            builder.let("types", builder.call_method(type_map_t, "new", builder.record())),
            builder.let("partials", builder.call_method(type_map_t, "new", builder.record())),
            builder.let("hs", builder.list_new(handle_t)),
            builder.let("wbs", builder.list_new(builder.use("fb_t"))),
            builder.let("rbs", builder.list_new(builder.use("fb_t"))),
            # pass 1: a writer and a reader per declared type, their values in the codec before any body compiles
            builder.foreach(
                builder.call_method_no_argument(builder.use("model"), "handles"),
                "h",
                builder.sequence(
                    builder.let(
                        "wb",
                        builder.call_method(
                            builder.use("dc"),
                            "func",
                            builder.concatenate(
                                builder.string("write_"), builder.call_method_no_argument(builder.use("h"), "name")
                            ),
                        ),
                    ),
                    builder.let(
                        "rb",
                        builder.call_method(
                            builder.use("dc"),
                            "func",
                            builder.concatenate(
                                builder.string("read_"), builder.call_method_no_argument(builder.use("h"), "name")
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("writers"),
                        "put",
                        builder.tuple(key_of(builder.use("h")), builder.field(builder.use("wb"), "func")),
                    ),
                    builder.call_method(
                        builder.use("readers"),
                        "put",
                        builder.tuple(key_of(builder.use("h")), builder.field(builder.use("rb"), "func")),
                    ),
                    builder.call_method(
                        builder.use("types"),
                        "put",
                        builder.tuple(
                            key_of(builder.use("h")), builder.call_method(builder.use("g"), "type", builder.use("h"))
                        ),
                    ),
                    builder.push(builder.use("hs"), builder.use("h")),
                    builder.push(builder.use("wbs"), builder.use("wb")),
                    builder.push(builder.use("rbs"), builder.use("rb")),
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("h"), "kind"),
                        "__k",
                        builder.sequence(),
                        entry(
                            "struct",
                            builder.sequence(
                                builder.let(
                                    "pr",
                                    builder.call_method(
                                        builder.use("dc"),
                                        "record",
                                        builder.concatenate(
                                            builder.call_method_no_argument(builder.use("h"), "name"),
                                            builder.string(" partial"),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "pfs",
                                    builder.map_new(
                                        builder.module_builder.types_constkey(), builder.module_builder.eval_type()
                                    ),
                                ),
                                builder.foreach(
                                    builder.call_method_no_argument(builder.use("h"), "fields"),
                                    "f",
                                    builder.call_method(
                                        builder.use("pfs"),
                                        "put",
                                        builder.tuple(
                                            builder.module_builder.as_(
                                                builder.call_method_no_argument(builder.use("f"), "name"),
                                                builder.module_builder.types_constkey(),
                                            ),
                                            builder.module_builder.as_(
                                                builder.call(
                                                    builder.module_builder.types_option(),
                                                    builder.call_method(
                                                        builder.use("g"),
                                                        "type_of",
                                                        builder.call_method_no_argument(builder.use("f"), "type"),
                                                    ),
                                                ),
                                                builder.module_builder.eval_type(),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.call_method(
                                    builder.use("pr"),
                                    "impl",
                                    builder.call(builder.module_builder.builtin("types", "record"), builder.use("pfs")),
                                ),
                                builder.call_method(
                                    builder.use("partials"),
                                    "put",
                                    builder.tuple(key_of(builder.use("h")), builder.field(builder.use("pr"), "type")),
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
                        entry("err_t", builder.module_builder.as_(err_t, builder.module_builder.eval_type())),
                        entry(
                            "int_t",
                            builder.module_builder.as_(
                                builder.module_builder.types_int(), builder.module_builder.eval_type()
                            ),
                        ),
                        entry("str_t", builder.module_builder.as_(_str(builder), builder.module_builder.eval_type())),
                    ),
                ),
            ),
            # pass 2: the bodies
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                builder.use("hs"),
                "h",
                builder.sequence(
                    builder.let("ht", builder.call_method(builder.use("g"), "type", builder.use("h"))),
                    builder.call_method(
                        builder.call_method(builder.use("wbs"), "get", builder.use("i")),
                        "impl",
                        builder.record(
                            entry("arg", builder.tuple(writer_t, builder.use("ht"))),
                            entry("ret", builder.option_type_lowered_none()),
                            entry("impl_body", model_json.gen_body(builder, "gen_write", *args2())),
                            entry("exception_type", builder.module_builder.option_some_type(err_t)),
                            entry("description", builder.option_none(_str(builder))),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method(builder.use("rbs"), "get", builder.use("i")),
                        "impl",
                        builder.record(
                            entry("arg", builder.tuple(parser_t, event_t)),
                            entry("ret", builder.option_type_lowered_some(builder.use("ht"))),
                            entry("impl_body", model_json.gen_body(builder, "gen_read", *args2())),
                            entry("exception_type", builder.module_builder.option_some_type(err_t)),
                            entry("description", builder.option_none(_str(builder))),
                        ),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.finish(builder.use("dc")),
            builder.return_(builder.use("c")),
        ),
        module_throws=True,
    )


def module(builder):
    top = []
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)))
    top.append(builder.let("jd", builder.import_local("jd", "json-dynamic.atz")))
    top.append(builder.let("mj", builder.import_local("mj", model_json.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    top.append(
        builder.let("err_r", builder.call_method(builder.use("d"), "record", builder.string("model-json error")))
    )
    top.append(
        builder.call_method(
            builder.use("err_r"), "impl", builder.record(entry("code", _str(builder)), entry("detail", _str(builder)))
        )
    )
    top.append(builder.let("err_t", builder.field(builder.use("err_r"), "type")))
    _runtime(builder, top)
    model_json.const_ops(
        builder,
        top,
        "model_json_dynamic",
        builder.lower(builder.field(builder.use("tmd"), "graph", "type")),
        _op_bodies(builder),
    )
    model_json.ops_record(builder, top, builder.use)
    _build(builder, top)
    model_json.layer_write_read(builder, top, "model_json_dynamic")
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
