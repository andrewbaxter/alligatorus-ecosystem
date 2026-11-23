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


def _string_type(builder):
    return builder.module_builder.types_string()


def _ubytes_type(builder):
    return builder.list_type(builder.module_builder.builtin("types", "ubyte"))


def _themodel(builder, *path):
    return builder.field(builder.use("tm"), *path)


def _up(builder, expr):
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _function(builder, out, name, argument_type, return_type, body_, throws=False, module_throws=False):
    """A dynamic function of the set; `throws`: it declares `error.type`; `module_throws`: it is a definition
    function module code calls, throwing its set's compile errors there (`list(expr_err)`)."""
    exception_type = builder.use("err_t") if throws else errors_type(builder) if module_throws else None
    set_function(builder, out, "model_json_dynamic", name, argument_type, return_type, body_, exception_type)


def _throw(builder, code, detail):
    """Throws `error.type` from generated code; `code` a Python string, `detail` a dynamic string expression."""
    return builder.module_builder.throw_(
        builder.module_builder.as_(
            builder.record(entry("code", builder.string(code)), entry("detail", detail)),
            _up(builder, builder.use("err_t")),
        )
    )


def _dynamic_operators(builder, top):
    """The dynamic ops (`key`, `string`, `number`, `text`, `cat`, `int_text`) and the number parsers they and the
    constant ops call (a builtin's function value cannot be lifted into generated code; a module function's can)."""
    for name, builtin, primitive in [
        ("parse_long", "str_to_long", "long"),
        ("parse_ulong", "str_to_ulong", "long"),
        ("parse_double", "str_to_double", "double"),
    ]:
        _function(
            builder,
            top,
            name,
            _string_type(builder),
            builder.call(builder.module_builder.types_option(), builder.module_builder.builtin("types", primitive)),
            builder.sequence(builder.return_(builder.call(builder.eval_builtin(builtin), builder.use("arg")))),
        )
    _function(
        builder,
        top,
        "utf8",
        _string_type(builder),
        _ubytes_type(builder),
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
    writer_type = builder.field(builder.use("jd"), "writer", "type")
    for piece in ["key", "string", "number"]:
        _function(
            builder,
            top,
            piece,
            builder.tuple(writer_type, _string_type(builder)),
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
    _function(
        builder,
        top,
        "text",
        _ubytes_type(builder),
        _string_type(builder),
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
    _function(
        builder,
        top,
        "cat",
        builder.tuple(_string_type(builder), _string_type(builder)),
        _string_type(builder),
        builder.sequence(
            builder.return_(
                builder.concatenate(
                    builder.module_builder.field(builder.use("arg"), builder.number(0)),
                    builder.module_builder.field(builder.use("arg"), builder.number(1)),
                )
            )
        ),
    )
    _function(
        builder,
        top,
        "int_text",
        builder.module_builder.types_int(),
        _string_type(builder),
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


def _parse_int(builder, text):
    """Snippet: the number text `s` as the integer type `it`: parsed as a long (an unsigned long for ulong), bounded
    for the narrower types, converted by `wrap` (exact within the bounds)."""
    parse = builder.if_else(
        _lower_use(builder, "is_ulong"),
        builder.call(_up(builder, builder.use("parse_ulong")), text),
        builder.call(_up(builder, builder.use("parse_long")), text),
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
                            _lower_use(builder, "bounded"),
                            builder.if_else(
                                builder.module_builder.operator_lt(builder.use("__l"), _lower_use(builder, "lo")),
                                builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                                builder.module_builder.operator_gt(builder.use("__l"), _lower_use(builder, "hi")),
                            ),
                            builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                        ),
                        _throw(builder, "range", builder.concatenate(builder.string("number out of range: "), text)),
                    ),
                    builder.module_builder.return_to(
                        "__iv", builder.call_method(builder.use("__l"), "wrap", _lower_use(builder, "it"))
                    ),
                ),
            ),
        ),
        entry("none", _throw(builder, "type", builder.concatenate(builder.string("not an integer: "), text))),
    )


def _parse_float(builder, text, narrow):
    return builder.match_of(
        builder.call(_up(builder, builder.use("parse_double")), text),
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
        entry("none", _throw(builder, "type", builder.concatenate(builder.string("not a number: "), text))),
    )


def _parse_number_body(builder):
    # the text is bound once in each snippet (its code value may carry code: grafted twice, it would run twice)
    text = builder.use("__s")
    int_chain = builder.module_builder.panic(builder.string("model-json-dynamic: no integer type has that width"))
    for (signed, bits), (type_name, low, high) in reversed(list(INT_BOUNDS.items())):
        condition = builder.if_else(
            builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
            (
                builder.field(builder.use("__r"), "signed")
                if signed
                else builder.not_(builder.field(builder.use("__r"), "signed"))
            ),
            builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        )
        bounded = low is not None
        int_chain = builder.if_else(
            condition,
            builder.sequence(
                builder.let("it", builder.module_builder.builtin("types", type_name)),
                builder.let(
                    "is_ulong",
                    builder.module_builder.as_(
                        builder.boolean(type_name == "ulong"), builder.module_builder.types_bool()
                    ),
                ),
                builder.let(
                    "bounded", builder.module_builder.as_(builder.boolean(bounded), builder.module_builder.types_bool())
                ),
                builder.let(
                    "lo",
                    builder.module_builder.as_(
                        builder.number(low if bounded else 0), builder.module_builder.types_long()
                    ),
                ),
                builder.let(
                    "hi",
                    builder.module_builder.as_(
                        builder.number(high if bounded else 0), builder.module_builder.types_long()
                    ),
                ),
                _code(
                    builder,
                    builder.module_builder.labeled(
                        "__pn",
                        builder.sequence(
                            builder.let("__s", graft(builder, builder.use("s"))),
                            builder.module_builder.return_to("__pn", _parse_int(builder, text)),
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
                        builder.module_builder.return_to("__pn", _parse_float(builder, text, bits == 32)),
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


def _operator_bodies(builder):
    """The constant ops' bodies (after their arguments are bound), by name."""

    def grafted(name):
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
                    _code(
                        builder,
                        builder.module_builder.as_(builder.field(grafted("en"), field), _lower_use(builder, "pt")),
                    ),
                ),
                _code(builder, builder.field(grafted("en"), field)),
            ),
        )

    def option(variant, payload):
        return builder.sequence(
            builder.let("et", builder.call_method(builder.use("g"), "type_of", builder.use("ref"))),
            _code(
                builder,
                builder.call_method(
                    builder.call(builder.module_builder.types_option(), _lower_use(builder, "et")), variant, payload
                ),
            ),
        )

    return {
        "num_text": _code(builder, builder.to_string(grafted("v"))),
        "parse_num": _parse_number_body(builder),
        "list_new": builder.sequence(
            builder.let("et", builder.call_method(builder.use("g"), "type_of", _part(builder, "list", "elem"))),
            _code(builder, builder.call_method(builder.list_type(_lower_use(builder, "et")), "new", builder.tuple())),
        ),
        "bytes_new": _code(builder, builder.list_new(builder.module_builder.builtin("types", "ubyte"))),
        "bytes_finish": _code(builder, grafted("b")),
        "bytes_items": _code(builder, grafted("v")),
        "map_new": builder.sequence(
            builder.let("kbt", builder.call_method(builder.use("g"), "boxed", _part(builder, "map", "key"))),
            builder.let("vbt", builder.call_method(builder.use("g"), "boxed", _part(builder, "map", "value"))),
            _code(
                builder,
                builder.call_method(
                    builder.map_type(_lower_use(builder, "kbt"), _lower_use(builder, "vbt")), "new", builder.record()
                ),
            ),
        ),
        "map_put": _code(builder, builder.call_method(grafted("m"), "put", builder.tuple(grafted("k"), grafted("v")))),
        "map_each": _code(builder, grafted("m")),
        "map_key": map_part("key"),
        "map_value": map_part("value"),
        "some": option("some", grafted("v")),
        "none": option("none", builder.tuple()),
        "variant": builder.sequence(
            *themodel_dynamic.union_statements(builder, builder.use("g"), builder.use("vr"), builder.use("pl"), "__u"),
            return_method(builder, ok_code_value(builder, builder.use("__u"))),
        ),
        "throw": _code(builder, builder.module_builder.throw_(grafted("err"))),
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
                        entry("bytes", builder.call(_up(builder, builder.use("utf8")), grafted("s"))),
                        entry("pos", builder.int_of(0)),
                    ),
                ),
            ),
        ),
    }


def _build(builder, top):
    """`build({graph, options})`."""
    handle_type = builder.lower(_themodel(builder, "handle", "type"))
    typeof = builder.lower(builder.field(builder.use("tmd"), "typeof"))
    writer_type = builder.lower(builder.field(builder.use("jd"), "writer", "type"))
    parser_type = builder.lower(builder.field(builder.use("jd"), "parser", "type"))
    event_type = builder.lower(builder.field(builder.use("jd"), "event", "type"))
    error_type = builder.lower(builder.use("err_t"))
    value_map_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
    type_map_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    options_type = builder.field(builder.use("mj"), "options_type")

    def key_of(handle):
        return builder.module_builder.as_(
            builder.call_method_no_argument(handle, "id"), builder.module_builder.types_constkey()
        )

    def argument_pair():
        return [
            builder.module_builder.field(builder.use("arg"), builder.number(0)),
            builder.module_builder.field(builder.use("arg"), builder.number(1)),
        ]

    _function(
        builder,
        top,
        "build",
        builder.record(
            entry("graph", builder.field(builder.use("tmd"), "graph", "type")), entry("options", options_type)
        ),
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
            builder.let("writers", builder.call_method(value_map_type, "new", builder.record())),
            builder.let("readers", builder.call_method(value_map_type, "new", builder.record())),
            builder.let("types", builder.call_method(type_map_type, "new", builder.record())),
            builder.let("partials", builder.call_method(type_map_type, "new", builder.record())),
            builder.let("hs", builder.list_new(handle_type)),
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
                        entry("err_t", builder.module_builder.as_(error_type, builder.module_builder.eval_type())),
                        entry(
                            "int_t",
                            builder.module_builder.as_(
                                builder.module_builder.types_int(), builder.module_builder.eval_type()
                            ),
                        ),
                        entry(
                            "str_t",
                            builder.module_builder.as_(_string_type(builder), builder.module_builder.eval_type()),
                        ),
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
                            entry("arg", builder.tuple(writer_type, builder.use("ht"))),
                            entry("ret", builder.option_type_lowered_none()),
                            entry("impl_body", model_json.generated_body(builder, "gen_write", *argument_pair())),
                            entry("exception_type", builder.module_builder.option_some_type(error_type)),
                            entry("description", builder.option_none(_string_type(builder))),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method(builder.use("rbs"), "get", builder.use("i")),
                        "impl",
                        builder.record(
                            entry("arg", builder.tuple(parser_type, event_type)),
                            entry("ret", builder.option_type_lowered_some(builder.use("ht"))),
                            entry("impl_body", model_json.generated_body(builder, "gen_read", *argument_pair())),
                            entry("exception_type", builder.module_builder.option_some_type(error_type)),
                            entry("description", builder.option_none(_string_type(builder))),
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
            builder.use("err_r"),
            "impl",
            builder.record(entry("code", _string_type(builder)), entry("detail", _string_type(builder))),
        )
    )
    top.append(builder.let("err_t", builder.field(builder.use("err_r"), "type")))
    _dynamic_operators(builder, top)
    model_json.constant_operators(
        builder,
        top,
        "model_json_dynamic",
        builder.lower(builder.field(builder.use("tmd"), "graph", "type")),
        _operator_bodies(builder),
    )
    model_json.operators_record(builder, top, builder.use)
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
