"""model-json.atz: the target-neutral core of model-json, JSON serializers and deserializers generated from a
themodel.atz model. A target layer (model-json-<target>.atz) makes the codec: the generated functions, one writer
and one reader per declared type, whose bodies call this module's constant functions; those compose the code at
the body's compile time, for the body's target, over the layer's ops.

The encoding, by `options` (`options({...})` makes a record of them all, `defaults(())` the defaults):
- structs are objects keyed by field name; `unknown_keys`: `reject` (the default: an unknown key is an error) or
  `ignore` (its value is skipped); a missing field is an error unless its type is an option (then none);
  `omit_none`: a none field is left out when writing (default) or written as `null`;
- bool, numbers and strings are JSON's; a number's text is parsed exactly, and a value outside its integer type's
  range is an error; bytes are an array of integers 0..255;
- lists are arrays; options are the value or `null`, and an option directly inside an option is the object
  `{"element": value-or-null}` (so the two nones are told apart); maps are objects: a string key is itself, any
  other key is the compact JSON text of the key value (`{"7": ...}`, `{"{\\"a\\":1}": ...}`), parsed back as JSON;
- unions by `union`: `tagged` (the default: `{"variant": payload}`, a variant without a payload the bare string
  `"variant"`) or `adjacent` (`{tag_key: "variant", value_key: payload}`, the value key absent for a variant without
  a payload; the tag key comes first).
Errors are thrown as the layer's error type, `{code, detail}`: `code` names what went wrong — `json` for a malformed
document, `type` for a value of another kind, `missing` for an absent field, `unknown` for an unknown key or
variant, `range` for a number outside its type, `utf8` for text that is not UTF-8, `trailing` for data after the
document, `nan` for a float without a JSON form.

The codec (`codec.new({...})`, made by a layer's `build`) holds the model, the options, `target` (the layer's own
graph object as a plain object, `types.object`, handed back to its ops as the constant it is), the struct types
(`types`) and partials (`partials`: a struct's fields as options, what a reader fills) by handle id, the generated
`writers` and `readers` (function values: `w((writer, value))` and `r((parser, first_event))`, both throwing), the
target's `err_t` (a record type of `code` and `detail` strings), `int_t` (the int a parser's error event carries) and
`str_t` (its string). Every constant function here takes the codec, then the layer's ops (a constant record of its
functions by name: a generated body lowers the layer's record in), then its own arguments. A writer is a value with the
methods `null()`, `bool(b)`, `object_begin()`, `object_end()`, `array_begin()`, `array_end()` and `text()`; a parser one
with `next()`, yielding the events of json.atz by its variant names. The ops, each called with one tuple:
- functions over run-time values (as the ops record's fields: callable once lowered into generated code): `key((w, s))`,
  `string((w, s))`, `number((w, s))` (a writer piece over a string's text), `text(payload)` (a string, key or number
  event's payload as a string), `cat((a, b))` (strings joined), `int_text(n)` (an `int_t` as decimal text);
- constant functions over `(codec, target, ...)`, composing code: `num_text(ref, v)` (a number of the int or float
  ref as JSON number text), `parse_num(ref, s)` (number text as a value of the ref, throwing `type` or `range`),
  `list_new(ref)` (an empty list of the list ref, which has `push` and is iterated by `foreach`), `bytes_new()`,
  `bytes_finish(b)` (bytes from what was pushed onto `bytes_new`'s value: ints 0..255 as `parse_num` makes them for
  the 8-bit unsigned ref) and `bytes_items(v)` (the bytes as an iterable of such ints), `map_new(ref)`,
  `map_put(ref, m, k, v)`, `map_each(ref, m)` (an iterable of the entries), `map_key(ref, en)`, `map_value(ref, en)`,
  `some(ref, v)` and `none(ref)` (an option of the ref's type), `variant(variant, payload)` (a union value),
  `writer_new()` and `parser_of(s)` (a parser over a string), `throw(err)` (the code throwing the error value: it
  ends control).

`write((codec, ops, handle, value))` -> string and `read((codec, ops, handle, text))` -> value serialize a value of a
declared type to compact JSON text and parse one back (`codec`, `ops` and `handle` constants: lowered into the
caller's code); a layer offers them without the ops.
"""

from ..eco_mb import entry
from ..target_mb import (
    argument,
    interface_call,
    body,
    cast_value,
    code_none,
    code_type,
    const_argument,
    code_value_no_value,
    code_value_of,
    code_value_code,
    graft,
    is_wrapper,
    loc,
    lowered_object_type,
    ok_code_value,
    record_target,
    return_method,
    set_function,
    staged_in,
    object_type,
    tuple_elements,
    unwrap_code_value_method,
    unwrap_method,
    variant_is,
    wrapper_data,
    xx,
)
from ..json import json
from . import gen, themodel
from .gen import cf_impl

FILE = "model-json.atz"

# The module's constant functions and the depth a snippet made in one of their bodies sits at below the module.
SNIPPET = 2

ERROR_CODES = ["json", "type", "missing", "unknown", "range", "utf8", "trailing", "nan"]

UNION_TAGGED = "tagged"
UNION_ADJACENT = "adjacent"
UNKNOWN_REJECT = "reject"
UNKNOWN_IGNORE = "ignore"

OPTION_FIELDS = [
    ("union", "str"),
    ("tag_key", "str"),
    ("value_key", "str"),
    ("unknown_keys", "str"),
    ("omit_none", "bool"),
]
DEFAULTS = {
    "union": UNION_TAGGED,
    "tag_key": "tag",
    "value_key": "value",
    "unknown_keys": UNKNOWN_REJECT,
    "omit_none": True,
}

# The ops a layer gives: run-time functions, and constant functions over (codec, target, ...).
RUNTIME_OPS = ["key", "string", "number", "text", "cat", "int_text"]
CONST_OPS = {
    "num_text": ["ref", "v"],
    "parse_num": ["ref", "s"],
    "list_new": ["ref"],
    "bytes_new": [],
    "bytes_finish": ["b"],
    "bytes_items": ["v"],
    "map_new": ["ref"],
    "map_put": ["ref", "m", "k", "v"],
    "map_each": ["ref", "m"],
    "map_key": ["ref", "en"],
    "map_value": ["ref", "en"],
    "some": ["ref", "v"],
    "none": ["ref"],
    "variant": ["vr", "pl"],
    "writer_new": [],
    "parser_of": ["s"],
    "throw": ["err"],
}
# The constant ops' arguments that are model pieces (constants, by their themodel kind); the rest are code values.
OP_PIECES = {"ref": "ref", "vr": "variant"}

# The codec's type fields.
CODEC_TYPES = ["err_t", "int_t", "str_t"]


def _in(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _tm(builder, *path):
    return builder.field(builder.use("tm"), *path)


def _up(builder, expr):
    """A module binding reached from a snippet."""
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def _lo(builder, name):
    """A host binding of the constant function's body, lowered into a snippet."""
    return builder.lower(builder.use(name))


def _str(builder):
    return builder.module_builder.types_string()


def _method(builder, out, obj, name, arg_type, ret, body_):
    ret_type = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
    out.append(
        builder.method_implementation(
            builder.use(obj), name, arg_type, ret_type, builder.module_builder.option_none_type(), builder.stage(body_)
        )
    )


def _func(builder, out, name, arg_type, ret, body_):
    set_function(builder, out, "model_json", name, arg_type, ret, body_)


# The constant functions, declared together before any body (a body captures the bindings it lowers when it is
# defined, so every function another body calls must exist by then).
CONST_FNS = [
    "gen_write",
    "gen_write_variant",
    "gen_write_ref",
    "gen_read",
    "gen_read_key",
    "gen_read_key_chain",
    "gen_assemble",
    "gen_read_variant",
    "gen_read_variant_bare",
    "gen_read_ref",
    "gen_read_tag",
    "gen_read_tagged",
    "gen_skip",
    "gen_expect_end",
    "write",
    "read",
]


def _cf_decl(builder, out):
    for name in CONST_FNS:
        out.append(
            builder.let(
                name + "_b", builder.call_method(builder.use("d"), "const_func", builder.string("model_json." + name))
            )
        )


def _getters(builder, out, obj, fields):
    for name, type_ in fields:
        _method(builder, out, obj, name, builder.tuple(), type_, builder.sequence(builder.return_(_in(builder, name))))


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("model-json: "), *parts))


# --- generated code pieces (expressions inside snippets, SNIPPET levels below the module) ---


def _s(builder, text):
    """A constant string as the target's string."""
    return builder.module_builder.as_(builder.string(text), _lo(builder, "str_t"))


def _op(builder, name, *args):
    """A call of the layer's op `name` from generated code: a run-time op over `args`, a constant op over the codec,
    the target and `args` (its code spliced where the call is)."""
    fn = graft(builder, builder.use("op_" + name))
    if name in RUNTIME_OPS:
        return builder.call(fn, args[0] if len(args) == 1 else builder.tuple(*args))
    return builder.call(fn, builder.tuple(_lo(builder, "codec"), _lo(builder, "tg"), *args))


def _detail(builder, *parts):
    """A message from `parts` (Python strings, or string expressions of the target) joined by the `cat` op."""
    parts = [_s(builder, x) if isinstance(x, str) else x for x in parts]
    out = parts[0]
    for part in parts[1:]:
        out = _op(builder, "cat", out, part)
    return out


def _throw(builder, code, *detail):
    """Throws the error type from generated code (the `throw` op: code that ends control); `code` a Python string,
    `detail` the message's parts."""
    return _op(
        builder,
        "throw",
        builder.module_builder.as_(
            builder.record(entry("code", _s(builder, code)), entry("detail", _detail(builder, *detail))),
            _lo(builder, "err_t"),
        ),
    )


def _gen(builder, name, *args):
    """A call of this module's constant function `name` from generated code over the codec, the ops and `args`: its
    code is spliced where the call is."""
    return builder.call(
        _up(builder, builder.field(builder.use(name + "_b"), "func")),
        builder.tuple(_lo(builder, "codec"), graft(builder, builder.use("ops")), *args),
    )


def _wm(builder, w, method, *args):
    """A call of the writer method `method` on the grafted writer code value `w`."""
    return builder.call_method(graft(builder, w), method, args[0] if len(args) == 1 else builder.tuple(*args))


def _bad_json(builder, code_expr):
    return _throw(builder, "json", "malformed JSON (", _op(builder, "int_text", code_expr), ")")


def _expect(builder, ev_expr, variant, what):
    """Statement: the event `ev_expr` is the structural event `variant`, else an error."""
    return builder.match_of(
        ev_expr,
        "__x",
        _throw(builder, "type", "expected " + what),
        entry(variant, builder.sequence()),
        entry("error", _bad_json(builder, builder.use("__x"))),
    )


def _false(builder):
    return builder.lower(builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()))


def _true(builder):
    return builder.lower(builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()))


# --- the host side of the constant functions ---


def _args(builder, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` are (name, spec) pairs, a spec
    `None` taking the code value as it is (a run-time value), else a `const_arg` spec. A `codec` first is followed by
    the layer's ops record (every constant function's second argument): it binds `tg` (the layer's graph) and the
    codec's types, and every op as `op_<name>`, for the snippets."""
    if specs[0][0] == "codec":
        specs = [specs[0], ("ops", None), *specs[1:]]
    out = tuple_elements(
        builder, label + ": the argument has another shape", argument(builder, "argument"), "__t", len(specs)
    )
    for i, (name, spec) in enumerate(specs):
        cv = builder.call_method(builder.use("__t"), "get", builder.int_of(i))
        if spec is None:
            out.append(builder.let(name, cv))
        else:
            out += const_argument(builder, label, cv, spec, name, name)
        if name == "codec":
            out.append(builder.let("tg", builder.call_method_no_argument(builder.use("codec"), "target")))
            for tname in CODEC_TYPES:
                out.append(builder.let(tname, builder.call_method_no_argument(builder.use("codec"), tname)))
        if name == "ops":
            # the ops, code values of the record's fields (constants: grafted where they are called)
            json.take_fields(builder, out, builder.use("ops"), RUNTIME_OPS + list(CONST_OPS), "op_")
    return out


def _callee(builder, bind, value):
    """Host statement binding `bind` to the code value calling the generated function `value` (an `eval.value`): a
    lowering wrapper (a declaration, as a js layer's functions are) is the empty value of its callable type, any
    other function value itself."""
    return builder.let(
        bind,
        code_value_of(
            builder,
            code_none(builder, loc(builder)),
            builder.if_else(
                is_wrapper(builder, xx(builder), value),
                builder.call(builder.eval_builtin("value_empty"), builder.field(wrapper_data(builder, value), "type")),
                value,
            ),
        ),
    )


def _codec_spec(builder):
    return ("obj", lowered_object_type(builder, "codec"))


def _tm_spec(builder, kind):
    return ("obj", builder.lower(_tm(builder, kind, "type")))


def _seq_codes(builder, list_expr):
    """The code value sequencing the codes in the host list `list_expr`."""
    return code_value_no_value(
        builder,
        unwrap_method(
            builder,
            interface_call(
                builder,
                builder.module_builder.eval_target(),
                "seq",
                builder.field(xx(builder), "target"),
                builder.record(entry("loc", loc(builder)), entry("entries", list_expr)),
            ),
            builder.module_builder.types_code_value(),
        ),
    )


def _push_code(builder, list_name, cv):
    return builder.push(builder.use(list_name), code_value_code(builder, cv))


def _opt(builder, name):
    return builder.field(builder.call_method_no_argument(builder.use("codec"), "options"), name)


def _ret_code(builder, cv):
    return return_method(builder, ok_code_value(builder, cv))


def _write_ref(builder, ref_bind, w, value, nested=False):
    """Generated code writing `value` of the ref bound as `ref_bind` through `w` (grafted or a snippet binding)."""
    return _gen(
        builder, "gen_write_ref", _lo(builder, ref_bind), w, value, _true(builder) if nested else _false(builder)
    )


# --- writing ---


def _gen_write(builder, top):
    """`gen_write((codec, handle, w, v))`: the code writing the declared type's value `v` through `w`."""
    cf_impl(
        builder,
        top,
        "gen_write",
        body(
            builder,
            *_args(
                builder,
                "gen_write",
                [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle")), ("w", None), ("v", None)],
            ),
            builder.let("codes", builder.list_new(code_type(builder))),
            builder.match_of(
                builder.call_method_no_argument(builder.use("h"), "kind"),
                "__k",
                None,
                entry("struct", builder.sequence(*_write_struct(builder))),
                entry("union", builder.sequence(*_write_union(builder))),
                entry(
                    "undefined",
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.use("h"), "name"),
                        builder.string(" is not defined"),
                    ),
                ),
            ),
            _ret_code(builder, _seq_codes(builder, builder.use("codes"))),
        ),
    )


def _write_struct(builder):
    """Host statements pushing the struct's field writes onto `codes`."""
    field_value = staged_in(
        builder, builder.module_builder.field(graft(builder, builder.use("v")), _lo(builder, "fname"))
    )
    plain = builder.sequence(
        _push_code(
            builder,
            "codes",
            staged_in(builder, _op(builder, "key", graft(builder, builder.use("w")), _s_lo(builder, "fname"))),
        ),
        _push_code(
            builder,
            "codes",
            staged_in(
                builder,
                _write_ref(builder, "fref", graft(builder, builder.use("w")), graft(builder, builder.use("fv"))),
            ),
        ),
    )
    # a none field left out: the write happens inside the match's `some` arm
    omitted = _push_code(
        builder,
        "codes",
        staged_in(
            builder,
            builder.match_of(
                graft(builder, builder.use("fv")),
                "__pl",
                None,
                entry(
                    "some",
                    builder.sequence(
                        _op(builder, "key", graft(builder, builder.use("w")), _s_lo(builder, "fname")),
                        _write_ref(builder, "elem", graft(builder, builder.use("w")), builder.use("__pl"), nested=True),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
    )
    return [
        _push_code(
            builder, "codes", staged_in(builder, _wm(builder, builder.use("w"), "object_begin", builder.tuple()))
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("h"), "fields"),
            "f",
            builder.sequence(
                builder.let("fname", builder.call_method_no_argument(builder.use("f"), "name")),
                builder.let("fref", builder.call_method_no_argument(builder.use("f"), "type")),
                builder.let("fv", field_value),
                builder.match_of(
                    builder.call_method_no_argument(builder.use("fref"), "view"),
                    "__r",
                    plain,
                    entry(
                        "option",
                        builder.if_else(
                            _opt(builder, "omit_none"),
                            builder.sequence(builder.let("elem", builder.field(builder.use("__r"), "elem")), omitted),
                            plain,
                        ),
                    ),
                ),
            ),
        ),
        _push_code(builder, "codes", staged_in(builder, _wm(builder, builder.use("w"), "object_end", builder.tuple()))),
    ]


def _s_lo(builder, name):
    """The host string bound as `name`, lowered into a snippet as the target's string."""
    return builder.module_builder.as_(_lo(builder, name), _lo(builder, "str_t"))


def _write_union(builder):
    """Host statements pushing the union's write onto `codes`: a chain of matches, one variant each, the last
    falling through to nothing (every variant is matched before)."""
    arm = _gen(builder, "gen_write_variant", _lo(builder, "vr"), graft(builder, builder.use("w")), builder.use("__pl"))
    return [
        builder.let(
            "rest", builder.list_new(builder.module_builder.types_code_value(), staged_in(builder, builder.sequence()))
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("h"), "variants"),
            "vr",
            builder.sequence(
                builder.let("vname", builder.call_method_no_argument(builder.use("vr"), "name")),
                builder.call_method(
                    builder.use("rest"),
                    "set",
                    builder.tuple(
                        builder.int_of(0),
                        staged_in(
                            builder,
                            builder.module_builder.match_of(
                                graft(builder, builder.use("v")),
                                builder.string("__pl"),
                                [(_lo(builder, "vname"), arm)],
                                graft(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _push_code(builder, "codes", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
    ]


def _gen_write_variant(builder, top):
    """`gen_write_variant((codec, variant, w, pl))`: the code writing one variant with its payload `pl` (the unit
    for a variant without one), by the union option."""
    w = builder.use("w")

    def payload_write():
        return _write_ref(builder, "pref", graft(builder, w), graft(builder, builder.use("pl")))

    tagged_payload = staged_in(
        builder,
        builder.sequence(
            _wm(builder, w, "object_begin", builder.tuple()),
            _op(builder, "key", graft(builder, w), _s_lo(builder, "vname")),
            payload_write(),
            _wm(builder, w, "object_end", builder.tuple()),
        ),
    )
    tagged_bare = staged_in(builder, _op(builder, "string", graft(builder, w), _s_lo(builder, "vname")))

    def adjacent(*rest):
        return staged_in(
            builder,
            builder.sequence(
                _wm(builder, w, "object_begin", builder.tuple()),
                _op(builder, "key", graft(builder, w), _s_lo(builder, "tag_key")),
                _op(builder, "string", graft(builder, w), _s_lo(builder, "vname")),
                *rest,
                _wm(builder, w, "object_end", builder.tuple()),
            ),
        )

    adjacent_payload = adjacent(_op(builder, "key", graft(builder, w), _s_lo(builder, "value_key")), payload_write())
    adjacent_bare = adjacent()
    cf_impl(
        builder,
        top,
        "gen_write_variant",
        body(
            builder,
            *_args(
                builder,
                "gen_write_variant",
                [("codec", _codec_spec(builder)), ("vr", _tm_spec(builder, "variant")), ("w", None), ("pl", None)],
            ),
            builder.let("vname", builder.call_method_no_argument(builder.use("vr"), "name")),
            builder.let("tag_key", _opt(builder, "tag_key")),
            builder.let("value_key", _opt(builder, "value_key")),
            builder.let("tagged", builder.equal(_opt(builder, "union"), builder.string(UNION_TAGGED))),
            _ret_code(
                builder,
                builder.match_of(
                    builder.call_method_no_argument(builder.use("vr"), "payload"),
                    "pref",
                    None,
                    entry("some", builder.if_else(builder.use("tagged"), tagged_payload, adjacent_payload)),
                    entry("none", builder.if_else(builder.use("tagged"), tagged_bare, adjacent_bare)),
                ),
            ),
        ),
    )


def _gen_write_ref(builder, top):
    """`gen_write_ref((codec, ref, w, v, nested))`: the code writing a value of any ref; `nested`: the ref is an
    option directly inside an option (its JSON form is the `element` object)."""
    w = builder.use("w")
    v = graft(builder, builder.use("v"))

    def number(value, ref_bind="ref"):
        return _op(builder, "number", graft(builder, w), _op(builder, "num_text", _lo(builder, ref_bind), value))

    float_write = builder.sequence(
        builder.if_only(
            builder.module_builder.operator_ne(
                builder.module_builder.operator_sub(v, v), builder.module_builder.operator_sub(v, v)
            ),
            _throw(builder, "nan", "a float without a JSON form"),
        ),
        number(v),
    )
    bytes_write = builder.sequence(
        _wm(builder, w, "array_begin", builder.tuple()),
        builder.foreach(_op(builder, "bytes_items", v), "__b", number(builder.use("__b"), "u8")),
        _wm(builder, w, "array_end", builder.tuple()),
    )
    list_write = builder.sequence(
        _wm(builder, w, "array_begin", builder.tuple()),
        builder.foreach(v, "__x", _write_ref(builder, "elem", graft(builder, w), builder.use("__x"))),
        _wm(builder, w, "array_end", builder.tuple()),
    )

    def map_write(key_write):
        return builder.sequence(
            _wm(builder, w, "object_begin", builder.tuple()),
            builder.foreach(
                _op(builder, "map_each", _lo(builder, "ref"), v),
                "__en",
                builder.sequence(
                    key_write,
                    _write_ref(
                        builder,
                        "vref",
                        graft(builder, w),
                        _op(builder, "map_value", _lo(builder, "ref"), builder.use("__en")),
                    ),
                ),
            ),
            _wm(builder, w, "object_end", builder.tuple()),
        )

    en_key = _op(builder, "map_key", _lo(builder, "ref"), builder.use("__en"))
    string_key = _op(builder, "key", graft(builder, w), en_key)
    other_key = builder.sequence(
        builder.let("__kw", _op(builder, "writer_new")),
        _write_ref(builder, "kref", builder.use("__kw"), en_key),
        _op(builder, "key", graft(builder, w), builder.call_method(builder.use("__kw"), "text", builder.tuple())),
    )

    def option_write():
        return builder.match_of(
            v,
            "__pl",
            None,
            entry("some", _write_ref(builder, "elem", graft(builder, w), builder.use("__pl"), nested=True)),
            entry("none", _wm(builder, w, "null", builder.tuple())),
        )

    nested_option_write = builder.sequence(
        _wm(builder, w, "object_begin", builder.tuple()),
        _op(builder, "key", graft(builder, w), _s(builder, "element")),
        option_write(),
        _wm(builder, w, "object_end", builder.tuple()),
    )
    named_write = builder.call(graft(builder, builder.use("fn")), builder.tuple(graft(builder, w), v))

    def code(expr):
        return _ret_code(builder, staged_in(builder, expr))

    cf_impl(
        builder,
        top,
        "gen_write_ref",
        body(
            builder,
            *_args(
                builder,
                "gen_write_ref",
                [
                    ("codec", _codec_spec(builder)),
                    ("ref", _tm_spec(builder, "ref")),
                    ("w", None),
                    ("v", None),
                    ("nested", "bool"),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__r",
                None,
                entry("bool", code(_wm(builder, w, "bool", v))),
                entry("int", code(number(v))),
                entry("float", code(float_write)),
                entry("string", code(_op(builder, "string", graft(builder, w), v))),
                entry("bytes", builder.sequence(*_u8_ref(builder), code(bytes_write))),
                entry(
                    "list",
                    builder.sequence(builder.let("elem", builder.field(builder.use("__r"), "elem")), code(list_write)),
                ),
                entry(
                    "map",
                    builder.sequence(
                        builder.let("kref", builder.field(builder.use("__r"), "key")),
                        builder.let("vref", builder.field(builder.use("__r"), "value")),
                        builder.if_else(
                            variant_is(builder, builder.call_method_no_argument(builder.use("kref"), "view"), "string"),
                            code(map_write(string_key)),
                            code(map_write(other_key)),
                        ),
                    ),
                ),
                entry(
                    "option",
                    builder.sequence(
                        builder.let("elem", builder.field(builder.use("__r"), "elem")),
                        builder.if_else(builder.use("nested"), code(nested_option_write), code(option_write())),
                    ),
                ),
                entry(
                    "named",
                    builder.sequence(
                        _callee(
                            builder,
                            "fn",
                            builder.call_method(
                                builder.use("codec"), "writer", builder.field(builder.use("__r"), "handle")
                            ),
                        ),
                        code(named_write),
                    ),
                ),
            ),
        ),
    )


def _u8_ref(builder):
    """Host statements binding `u8`, the ref of a byte (an unsigned 8-bit int): what bytes hold."""
    return [
        builder.let(
            "u8",
            builder.call(
                builder.lower(_tm(builder, "ref", "int")),
                builder.record(
                    entry(
                        "signed",
                        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                    ),
                    entry("bits", builder.int_of(8)),
                ),
            ),
        )
    ]


# --- reading ---


def _gen_read(builder, top):
    """`gen_read((codec, handle, p, ev))`: the code value of the declared type's value read from `p`, `ev` its
    first event."""
    cf_impl(
        builder,
        top,
        "gen_read",
        body(
            builder,
            *_args(
                builder,
                "gen_read",
                [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle")), ("p", None), ("ev", None)],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("h"), "kind"),
                "__k",
                None,
                entry("struct", builder.sequence(*_read_struct(builder))),
                entry("union", builder.sequence(*_read_union(builder))),
                entry(
                    "undefined",
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.use("h"), "name"),
                        builder.string(" is not defined"),
                    ),
                ),
            ),
        ),
    )


def _next(builder, pv):
    return builder.call_method(pv, "next", builder.tuple())


def _read_struct(builder):
    """Host statements returning the struct read: its partial made with every field none, the keys read into it
    by `gen_read_key`, the struct assembled by `gen_assemble`."""
    pv = graft(builder, builder.use("p"))
    return [
        builder.let("partial_t", builder.call_method(builder.use("codec"), "partial", builder.use("h"))),
        builder.let(
            "nones",
            builder.map_new(
                builder.module_builder.types_constkey(),
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
            ),
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("h"), "fields"),
            "f",
            builder.sequence(
                builder.let("fref", builder.call_method_no_argument(builder.use("f"), "type")),
                builder.call_method(
                    builder.use("nones"),
                    "put",
                    builder.tuple(
                        builder.module_builder.as_(
                            builder.call_method_no_argument(builder.use("f"), "name"),
                            builder.module_builder.types_constkey(),
                        ),
                        builder.eresult_ok(
                            builder.module_builder.types_code_value(),
                            staged_in(builder, _op(builder, "none", _lo(builder, "fref"))),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "partial",
            unwrap_code_value_method(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.use("partial_t"),
                    record_target(builder, builder.use("nones")),
                ),
            ),
        ),
        _ret_code(
            builder,
            staged_in(
                builder,
                builder.match_of(
                    graft(builder, builder.use("ev")),
                    "__x",
                    _throw(builder, "type", "expected an object"),
                    entry(
                        "object_begin",
                        builder.module_builder.labeled(
                            "__rec",
                            builder.sequence(
                                builder.let("__part", graft(builder, builder.use("partial"))),
                                builder.module_builder.labeled(
                                    "__keys",
                                    builder.module_builder.loop(
                                        builder.sequence(
                                            builder.let("__e2", _next(builder, pv)),
                                            builder.match_of(
                                                builder.use("__e2"),
                                                "__kb",
                                                _throw(builder, "type", "expected a key"),
                                                entry(
                                                    "key",
                                                    _gen(
                                                        builder,
                                                        "gen_read_key",
                                                        _lo(builder, "h"),
                                                        pv,
                                                        builder.use("__part"),
                                                        builder.use("__kb"),
                                                    ),
                                                ),
                                                entry("object_end", builder.module_builder.return_label("__keys")),
                                                entry("error", _bad_json(builder, builder.use("__kb"))),
                                            ),
                                        )
                                    ),
                                ),
                                builder.module_builder.return_to(
                                    "__rec",
                                    _gen(builder, "gen_assemble", _lo(builder, "h"), builder.use("__part")),
                                ),
                            ),
                        ),
                    ),
                    entry("error", _bad_json(builder, builder.use("__x"))),
                ),
            ),
        ),
    ]


def _gen_read_key(builder, top):
    """`gen_read_key((codec, handle, p, part, kb))`: the code taking the value of the key `kb` (its payload) into
    the partial `part`: the key's text bound, then `gen_read_key_chain((codec, handle, p, part, k))` over it, a
    chain over the fields, the unknown key rejected or skipped."""
    cf_impl(
        builder,
        top,
        "gen_read_key",
        body(
            builder,
            *_args(
                builder,
                "gen_read_key",
                [
                    ("codec", _codec_spec(builder)),
                    ("h", _tm_spec(builder, "handle")),
                    ("p", None),
                    ("part", None),
                    ("kb", None),
                ],
            ),
            _ret_code(
                builder,
                staged_in(
                    builder,
                    builder.sequence(
                        builder.let("__k", _op(builder, "text", graft(builder, builder.use("kb")))),
                        _gen(
                            builder,
                            "gen_read_key_chain",
                            _lo(builder, "h"),
                            graft(builder, builder.use("p")),
                            graft(builder, builder.use("part")),
                            builder.use("__k"),
                        ),
                    ),
                ),
            ),
        ),
    )
    pv = graft(builder, builder.use("p"))
    unknown_reject = _throw(builder, "unknown", "unknown key ", graft(builder, builder.use("k")))
    unknown_ignore = builder.sequence(
        builder.let("__e2", _next(builder, pv)), _gen(builder, "gen_skip", pv, builder.use("__e2"))
    )
    set_field = builder.sequence(
        builder.let("__e2", _next(builder, pv)),
        builder.module_builder.set(
            builder.module_builder.field(graft(builder, builder.use("part")), _lo(builder, "fname")),
            _op(
                builder,
                "some",
                _lo(builder, "fref"),
                _gen(builder, "gen_read_ref", _lo(builder, "fref"), pv, builder.use("__e2"), _false(builder)),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_read_key_chain",
        body(
            builder,
            *_args(
                builder,
                "gen_read_key_chain",
                [
                    ("codec", _codec_spec(builder)),
                    ("h", _tm_spec(builder, "handle")),
                    ("p", None),
                    ("part", None),
                    ("k", None),
                ],
            ),
            builder.let("reject", builder.equal(_opt(builder, "unknown_keys"), builder.string(UNKNOWN_REJECT))),
            # the chain is built from its end: the unknown key's handling, then each field wrapped around it
            builder.let(
                "rest",
                builder.list_new(
                    builder.module_builder.types_code_value(),
                    builder.if_else(
                        builder.use("reject"), staged_in(builder, unknown_reject), staged_in(builder, unknown_ignore)
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method_no_argument(builder.use("h"), "fields"),
                "f",
                builder.sequence(
                    builder.let("fname", builder.call_method_no_argument(builder.use("f"), "name")),
                    builder.let("fref", builder.call_method_no_argument(builder.use("f"), "type")),
                    builder.call_method(
                        builder.use("rest"),
                        "set",
                        builder.tuple(
                            builder.int_of(0),
                            staged_in(
                                builder,
                                builder.if_else(
                                    builder.equal(graft(builder, builder.use("k")), _s_lo(builder, "fname")),
                                    set_field,
                                    graft(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            _ret_code(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        ),
    )


def _gen_assemble(builder, top):
    """`gen_assemble((codec, handle, part))`: the code value of the struct made from its partial: a field left
    none is an error, unless its type is an option (then none)."""
    field = builder.module_builder.field(graft(builder, builder.use("part")), _lo(builder, "fname"))
    required = builder.match_of(
        field,
        "__pl",
        None,
        entry("some", builder.use("__pl")),
        entry("none", _throw(builder, "missing", "missing field ", _s_lo(builder, "fname"))),
    )
    optional = builder.match_of(
        field,
        "__pl",
        None,
        entry("some", builder.use("__pl")),
        entry("none", _op(builder, "none", _lo(builder, "elem"))),
    )
    cf_impl(
        builder,
        top,
        "gen_assemble",
        body(
            builder,
            *_args(
                builder,
                "gen_assemble",
                [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle")), ("part", None)],
            ),
            builder.let(
                "fields",
                builder.map_new(
                    builder.module_builder.types_constkey(),
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            builder.foreach(
                builder.call_method_no_argument(builder.use("h"), "fields"),
                "f",
                builder.sequence(
                    builder.let("fname", builder.call_method_no_argument(builder.use("f"), "name")),
                    builder.let(
                        "fv",
                        builder.match_of(
                            builder.call_method_no_argument(
                                builder.call_method_no_argument(builder.use("f"), "type"), "view"
                            ),
                            "__r",
                            staged_in(builder, required),
                            entry(
                                "option",
                                builder.module_builder.labeled(
                                    "__o",
                                    builder.sequence(
                                        builder.let("elem", builder.field(builder.use("__r"), "elem")),
                                        builder.module_builder.return_to("__o", staged_in(builder, optional)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("fields"),
                        "put",
                        builder.tuple(
                            builder.module_builder.as_(builder.use("fname"), builder.module_builder.types_constkey()),
                            builder.eresult_ok(builder.module_builder.types_code_value(), builder.use("fv")),
                        ),
                    ),
                ),
            ),
            _ret_code(
                builder,
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.call_method(builder.use("codec"), "type", builder.use("h")),
                        record_target(builder, builder.use("fields")),
                    ),
                ),
            ),
        ),
    )


def _read_union(builder):
    """Host statements returning the union read: by the union option, a bare string (a variant without a payload)
    or an object with the variant's key (tagged), or an object with the tag key then the value key (adjacent); the
    variant chains are `gen_read_tag` (a name alone) and `gen_read_tagged` (a name and the payload's first
    event)."""
    pv = graft(builder, builder.use("p"))

    def by_name(name_expr):
        return _gen(builder, "gen_read_tag", _lo(builder, "h"), name_expr)

    def by_name_payload(name_expr, ev_expr):
        return _gen(builder, "gen_read_tagged", _lo(builder, "h"), pv, name_expr, ev_expr)

    expect_end = _expect(builder, _next(builder, pv), "object_end", "the end of the object")

    def text(x):
        return _op(builder, "text", x)

    tagged = builder.match_of(
        graft(builder, builder.use("ev")),
        "__x",
        _throw(builder, "type", "expected a variant"),
        entry(
            "string",
            builder.module_builder.labeled(
                "__nm",
                builder.sequence(
                    builder.let("__name", text(builder.use("__x"))),
                    builder.module_builder.return_to("__nm", by_name(builder.use("__name"))),
                ),
            ),
        ),
        entry(
            "object_begin",
            builder.module_builder.labeled(
                "__un",
                builder.sequence(
                    builder.let("__e2", _next(builder, pv)),
                    builder.match_of(
                        builder.use("__e2"),
                        "__kb",
                        _throw(builder, "type", "expected a variant key"),
                        entry(
                            "key",
                            builder.sequence(
                                builder.let("__name", text(builder.use("__kb"))),
                                builder.let("__e3", _next(builder, pv)),
                                builder.let("__val", by_name_payload(builder.use("__name"), builder.use("__e3"))),
                                expect_end,
                                builder.module_builder.return_to("__un", builder.use("__val")),
                            ),
                        ),
                        entry("error", _bad_json(builder, builder.use("__kb"))),
                    ),
                ),
            ),
        ),
        entry("error", _bad_json(builder, builder.use("__x"))),
    )
    # adjacent: `{tag_key: "name"}` then either the end (no payload) or `value_key: payload` then the end
    adjacent = builder.match_of(
        graft(builder, builder.use("ev")),
        "__x",
        _throw(builder, "type", "expected a variant object"),
        entry(
            "object_begin",
            builder.module_builder.labeled(
                "__un",
                builder.sequence(
                    builder.let("__e2", _next(builder, pv)),
                    builder.match_of(
                        builder.use("__e2"),
                        "__kb",
                        _throw(builder, "type", "expected the tag key"),
                        entry(
                            "key",
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(builder.equal(text(builder.use("__kb")), _s_lo(builder, "tag_key"))),
                                    _throw(builder, "type", "expected the tag key first"),
                                ),
                                builder.let("__e3", _next(builder, pv)),
                                builder.let(
                                    "__name",
                                    builder.match_of(
                                        builder.use("__e3"),
                                        "__nb",
                                        _throw(builder, "type", "expected the variant name"),
                                        entry("string", text(builder.use("__nb"))),
                                        entry("error", _bad_json(builder, builder.use("__nb"))),
                                    ),
                                ),
                                builder.let("__e4", _next(builder, pv)),
                                builder.match_of(
                                    builder.use("__e4"),
                                    "__vb",
                                    _throw(builder, "type", "expected the value key or the end of the object"),
                                    entry(
                                        "object_end",
                                        builder.module_builder.return_to("__un", by_name(builder.use("__name"))),
                                    ),
                                    entry(
                                        "key",
                                        builder.sequence(
                                            builder.if_only(
                                                builder.not_(
                                                    builder.equal(
                                                        text(builder.use("__vb")), _s_lo(builder, "value_key")
                                                    )
                                                ),
                                                _throw(builder, "type", "expected the value key"),
                                            ),
                                            builder.let("__e5", _next(builder, pv)),
                                            builder.let(
                                                "__val", by_name_payload(builder.use("__name"), builder.use("__e5"))
                                            ),
                                            expect_end,
                                            builder.module_builder.return_to("__un", builder.use("__val")),
                                        ),
                                    ),
                                    entry("error", _bad_json(builder, builder.use("__vb"))),
                                ),
                            ),
                        ),
                        entry("error", _bad_json(builder, builder.use("__kb"))),
                    ),
                ),
            ),
        ),
        entry("error", _bad_json(builder, builder.use("__x"))),
    )
    return [
        builder.let("tag_key", _opt(builder, "tag_key")),
        builder.let("value_key", _opt(builder, "value_key")),
        builder.if_else(
            builder.equal(_opt(builder, "union"), builder.string(UNION_TAGGED)),
            _ret_code(builder, staged_in(builder, tagged)),
            _ret_code(builder, staged_in(builder, adjacent)),
        ),
    ]


def _variant_chain(builder, top, name, with_payload):
    """The constant function `name` over (codec, handle, [p,] name_text[, ev]): a chain over the variants by name,
    each arm the variant's value (with its payload read from `p` starting at `ev` when `with_payload`), an unknown
    name an error."""
    specs = [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle"))]
    if with_payload:
        specs.append(("p", None))
    specs.append(("name", None))
    if with_payload:
        specs.append(("ev", None))
    if with_payload:
        arm = _gen(
            builder,
            "gen_read_variant",
            _lo(builder, "vr"),
            graft(builder, builder.use("p")),
            graft(builder, builder.use("ev")),
        )
    else:
        arm = _gen(builder, "gen_read_variant_bare", _lo(builder, "vr"))
    matches = builder.equal(graft(builder, builder.use("name")), _s_lo(builder, "vname"))
    cf_impl(
        builder,
        top,
        name,
        body(
            builder,
            *_args(builder, name, specs),
            # the chain from its end: the last variant's level ends in the error itself (a grafted code value that
            # ends control has no value for the `if` to merge), the others fall through to the level made before
            builder.let("rest", builder.list_new(builder.module_builder.types_code_value())),
            builder.foreach(
                builder.call_method_no_argument(builder.use("h"), "variants"),
                "vr",
                builder.sequence(
                    builder.let("vname", builder.call_method_no_argument(builder.use("vr"), "name")),
                    builder.let(
                        "level",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("rest"), "len"), builder.int_of(0)),
                            staged_in(
                                builder,
                                builder.if_else(
                                    matches,
                                    arm,
                                    _throw(builder, "unknown", "unknown variant ", graft(builder, builder.use("name"))),
                                ),
                            ),
                            staged_in(
                                builder,
                                builder.if_else(
                                    matches,
                                    arm,
                                    graft(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
                                ),
                            ),
                        ),
                    ),
                    builder.if_else(
                        builder.equal(builder.field(builder.use("rest"), "len"), builder.int_of(0)),
                        builder.push(builder.use("rest"), builder.use("level")),
                        builder.call_method(
                            builder.use("rest"), "set", builder.tuple(builder.int_of(0), builder.use("level"))
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("rest"), "len"), builder.int_of(0)),
                _panic(
                    builder,
                    builder.string("union "),
                    builder.call_method_no_argument(builder.use("h"), "name"),
                    builder.string(" has no variants"),
                ),
            ),
            _ret_code(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        ),
    )


def _variant_value(builder, payload):
    """Host statements returning the union value of the variant `vr` over the payload code value `payload`."""
    return [
        builder.let("__pl", payload),
        _ret_code(
            builder,
            staged_in(builder, _op(builder, "variant", _lo(builder, "vr"), graft(builder, builder.use("__pl")))),
        ),
    ]


def _gen_read_variant(builder, top):
    """`gen_read_variant((codec, variant, p, ev))`: the union value of the variant over its payload read from `p`
    (a variant without a payload takes `null`), and `gen_read_variant_bare((codec, variant))`: the union value of a
    variant without a payload (a variant with one is an error here)."""
    with_payload = _variant_value(
        builder,
        staged_in(
            builder,
            _gen(
                builder,
                "gen_read_ref",
                _lo(builder, "pref"),
                graft(builder, builder.use("p")),
                graft(builder, builder.use("ev")),
                _false(builder),
            ),
        ),
    )
    # a variant without a payload takes `null`: checked as a statement, the variant made over `()`
    bare = _ret_code(
        builder,
        staged_in(
            builder,
            builder.module_builder.labeled(
                "__vn",
                builder.sequence(
                    builder.match_of(
                        graft(builder, builder.use("ev")),
                        "__x",
                        _throw(builder, "type", "expected null for a variant without a payload"),
                        entry("null", builder.sequence()),
                        entry("error", _bad_json(builder, builder.use("__x"))),
                    ),
                    builder.module_builder.return_to(
                        "__vn", _op(builder, "variant", _lo(builder, "vr"), builder.tuple())
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_read_variant",
        body(
            builder,
            *_args(
                builder,
                "gen_read_variant",
                [("codec", _codec_spec(builder)), ("vr", _tm_spec(builder, "variant")), ("p", None), ("ev", None)],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("vr"), "payload"),
                "pref",
                None,
                entry("some", builder.sequence(*with_payload)),
                entry("none", bare),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_read_variant_bare",
        body(
            builder,
            *_args(
                builder,
                "gen_read_variant_bare",
                [("codec", _codec_spec(builder)), ("vr", _tm_spec(builder, "variant"))],
            ),
            builder.let("vname", builder.call_method_no_argument(builder.use("vr"), "name")),
            # a variant with a payload cannot be bare: the arm is the error itself (its code ends control)
            builder.match_of(
                builder.call_method_no_argument(builder.use("vr"), "payload"),
                "pref",
                None,
                entry(
                    "some",
                    _ret_code(
                        builder,
                        staged_in(
                            builder, _throw(builder, "type", "variant ", _s_lo(builder, "vname"), " takes a payload")
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            _ret_code(builder, staged_in(builder, _op(builder, "variant", _lo(builder, "vr"), builder.tuple()))),
        ),
    )


def _gen_read_ref(builder, top):
    """`gen_read_ref((codec, ref, p, ev, nested))`: the code value of a value of any ref read from `p`, `ev` its
    first event."""
    pv = graft(builder, builder.use("p"))
    ev = graft(builder, builder.use("ev"))

    def text(b):
        return _op(builder, "text", b)

    def read_ref(ref_bind, ev_expr, nested=False):
        return _gen(
            builder, "gen_read_ref", _lo(builder, ref_bind), pv, ev_expr, _true(builder) if nested else _false(builder)
        )

    def scalar(variant, what, value_of):
        return builder.match_of(
            ev,
            "__x",
            _throw(builder, "type", "expected " + what),
            entry(variant, value_of(builder.use("__x"))),
            entry("error", _bad_json(builder, builder.use("__x"))),
        )

    def array_loop(push_elem):
        """`[...]`: `push_elem(ev_expr)` the statement taking one element."""
        return builder.module_builder.labeled(
            "__arr",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let("__e2", _next(builder, pv)),
                    builder.match_of(
                        builder.use("__e2"),
                        "__x",
                        push_elem(builder.use("__e2")),
                        entry("array_end", builder.module_builder.return_label("__arr")),
                        entry("error", _bad_json(builder, builder.use("__x"))),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                    ),
                )
            ),
        )

    number = scalar("number", "a number", lambda x: _op(builder, "parse_num", _lo(builder, "ref"), text(x)))
    bytes_read = scalar(
        "array_begin",
        "an array of bytes",
        lambda _x: builder.module_builder.labeled(
            "__v",
            builder.sequence(
                builder.let("__out", _op(builder, "bytes_new")),
                array_loop(
                    lambda e2: builder.match_of(
                        e2,
                        "__nb",
                        _throw(builder, "type", "expected a byte"),
                        entry(
                            "number",
                            builder.push(
                                builder.use("__out"),
                                _op(builder, "parse_num", _lo(builder, "u8"), text(builder.use("__nb"))),
                            ),
                        ),
                    )
                ),
                builder.module_builder.return_to("__v", _op(builder, "bytes_finish", builder.use("__out"))),
            ),
        ),
    )
    list_read = scalar(
        "array_begin",
        "an array",
        lambda _x: builder.module_builder.labeled(
            "__v",
            builder.sequence(
                builder.let("__out", _op(builder, "list_new", _lo(builder, "ref"))),
                array_loop(lambda e2: builder.push(builder.use("__out"), read_ref("elem", e2))),
                builder.module_builder.return_to("__v", builder.use("__out")),
            ),
        ),
    )

    # the map key from its text: a string key as it is, else the key value parsed from it as JSON
    def string_key(k):
        return k

    def other_key(k):
        return builder.module_builder.labeled(
            "__kv",
            builder.sequence(
                builder.let("__p2", _op(builder, "parser_of", k)),
                builder.let("__e4", _next(builder, builder.use("__p2"))),
                builder.let(
                    "__kval",
                    _gen(
                        builder,
                        "gen_read_ref",
                        _lo(builder, "kref"),
                        builder.use("__p2"),
                        builder.use("__e4"),
                        _false(builder),
                    ),
                ),
                _gen(builder, "gen_expect_end", builder.use("__p2")),
                builder.module_builder.return_to("__kv", builder.use("__kval")),
            ),
        )

    def map_read(key_value):
        return scalar(
            "object_begin",
            "an object",
            lambda _x: builder.module_builder.labeled(
                "__v",
                builder.sequence(
                    builder.let("__out", _op(builder, "map_new", _lo(builder, "ref"))),
                    builder.module_builder.labeled(
                        "__obj",
                        builder.module_builder.loop(
                            builder.sequence(
                                builder.let("__e2", _next(builder, pv)),
                                builder.match_of(
                                    builder.use("__e2"),
                                    "__kb",
                                    _throw(builder, "type", "expected a key"),
                                    entry(
                                        "key",
                                        builder.sequence(
                                            builder.let("__k", text(builder.use("__kb"))),
                                            builder.let("__e3", _next(builder, pv)),
                                            builder.let("__mv", read_ref("vref", builder.use("__e3"))),
                                            _op(
                                                builder,
                                                "map_put",
                                                _lo(builder, "ref"),
                                                builder.use("__out"),
                                                key_value(builder.use("__k")),
                                                builder.use("__mv"),
                                            ),
                                        ),
                                    ),
                                    entry("object_end", builder.module_builder.return_label("__obj")),
                                    entry("error", _bad_json(builder, builder.use("__kb"))),
                                ),
                            )
                        ),
                    ),
                    builder.module_builder.return_to("__v", builder.use("__out")),
                ),
            ),
        )

    option_read = builder.match_of(
        ev,
        "__x",
        _op(builder, "some", _lo(builder, "elem"), read_ref("elem", ev, True)),
        entry("null", _op(builder, "none", _lo(builder, "elem"))),
        entry("error", _bad_json(builder, builder.use("__x"))),
    )
    nested_option_read = scalar(
        "object_begin",
        "the element object of a nested option",
        lambda _x: builder.module_builder.labeled(
            "__v",
            builder.sequence(
                builder.let("__e2", _next(builder, pv)),
                builder.match_of(
                    builder.use("__e2"),
                    "__kb",
                    _throw(builder, "type", "expected the element key"),
                    entry(
                        "key",
                        builder.if_only(
                            builder.not_(builder.equal(text(builder.use("__kb")), _s(builder, "element"))),
                            _throw(builder, "type", "expected the element key"),
                        ),
                    ),
                    entry("error", _bad_json(builder, builder.use("__kb"))),
                ),
                builder.let("__e3", _next(builder, pv)),
                builder.let(
                    "__ov",
                    builder.match_of(
                        builder.use("__e3"),
                        "__x",
                        _op(builder, "some", _lo(builder, "elem"), read_ref("elem", builder.use("__e3"), True)),
                        entry("null", _op(builder, "none", _lo(builder, "elem"))),
                        entry("error", _bad_json(builder, builder.use("__x"))),
                    ),
                ),
                _expect(builder, _next(builder, pv), "object_end", "the end of the element object"),
                builder.module_builder.return_to("__v", builder.use("__ov")),
            ),
        ),
    )
    named_read = builder.call(graft(builder, builder.use("fn")), builder.tuple(pv, ev))

    def code(expr):
        return _ret_code(builder, staged_in(builder, expr))

    cf_impl(
        builder,
        top,
        "gen_read_ref",
        body(
            builder,
            *_args(
                builder,
                "gen_read_ref",
                [
                    ("codec", _codec_spec(builder)),
                    ("ref", _tm_spec(builder, "ref")),
                    ("p", None),
                    ("ev", None),
                    ("nested", "bool"),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__r",
                None,
                entry("bool", code(scalar("bool", "a boolean", lambda x: x))),
                entry("int", code(number)),
                entry("float", code(number)),
                entry("string", code(scalar("string", "a string", text))),
                entry("bytes", builder.sequence(*_u8_ref(builder), code(bytes_read))),
                entry(
                    "list",
                    builder.sequence(builder.let("elem", builder.field(builder.use("__r"), "elem")), code(list_read)),
                ),
                entry(
                    "map",
                    builder.sequence(
                        builder.let("kref", builder.field(builder.use("__r"), "key")),
                        builder.let("vref", builder.field(builder.use("__r"), "value")),
                        builder.if_else(
                            variant_is(builder, builder.call_method_no_argument(builder.use("kref"), "view"), "string"),
                            code(map_read(string_key)),
                            code(map_read(other_key)),
                        ),
                    ),
                ),
                entry(
                    "option",
                    builder.sequence(
                        builder.let("elem", builder.field(builder.use("__r"), "elem")),
                        builder.if_else(builder.use("nested"), code(nested_option_read), code(option_read)),
                    ),
                ),
                entry(
                    "named",
                    builder.sequence(
                        _callee(
                            builder,
                            "fn",
                            builder.call_method(
                                builder.use("codec"), "reader", builder.field(builder.use("__r"), "handle")
                            ),
                        ),
                        code(named_read),
                    ),
                ),
            ),
        ),
    )


def _gen_skip(builder, top):
    """`gen_skip((codec, p, ev))`: the code skipping the value whose first event `ev` was taken (a container to its
    end), and `gen_expect_end((codec, p))`: the code requiring the document to be complete (the parser reports data
    after it as its error 4: `trailing` here)."""
    pv = graft(builder, builder.use("p"))

    def n(value):
        return builder.module_builder.as_(builder.number(value), _lo(builder, "int_t"))

    deeper = builder.module_builder.set(
        builder.use("__depth"), builder.module_builder.operator_add(builder.use("__depth"), n(1))
    )
    shallower = builder.sequence(
        builder.module_builder.set(
            builder.use("__depth"), builder.module_builder.operator_sub(builder.use("__depth"), n(1))
        ),
        builder.if_only(builder.equal(builder.use("__depth"), n(0)), builder.module_builder.return_label("__skip")),
    )
    container = builder.sequence(
        builder.let("__depth", n(1)),
        builder.module_builder.labeled(
            "__skip",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let("__e2", _next(builder, pv)),
                    builder.match_of(
                        builder.use("__e2"),
                        "__x",
                        builder.sequence(),
                        entry("object_begin", deeper),
                        entry("array_begin", deeper),
                        entry("object_end", shallower),
                        entry("array_end", shallower),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                        entry("error", _bad_json(builder, builder.use("__x"))),
                    ),
                )
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_skip",
        body(
            builder,
            *_args(builder, "gen_skip", [("codec", _codec_spec(builder)), ("p", None), ("ev", None)]),
            _ret_code(
                builder,
                staged_in(
                    builder,
                    builder.match_of(
                        graft(builder, builder.use("ev")),
                        "__x",
                        builder.sequence(),
                        entry("object_begin", container),
                        entry("array_begin", container),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                        entry("error", _bad_json(builder, builder.use("__x"))),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_expect_end",
        body(
            builder,
            *_args(builder, "gen_expect_end", [("codec", _codec_spec(builder)), ("p", None)]),
            _ret_code(
                builder,
                staged_in(
                    builder,
                    builder.match_of(
                        _next(builder, pv),
                        "__x",
                        _throw(builder, "trailing", "data after the document"),
                        entry("end", builder.sequence()),
                        entry(
                            "error",
                            builder.if_else(
                                builder.equal(builder.use("__x"), n(4)),
                                _throw(builder, "trailing", "data after the document"),
                                _bad_json(builder, builder.use("__x")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


# --- what the layers share (builder helpers: each layer module calls them over its own names) ---


def op_args(builder, layer, name, graph_t):
    """Host statements binding a layer's constant op `name`'s arguments: `codec` (the core's, bound as `mj` in the
    layer), `g` (the layer's graph, of the host type `graph_t`), then the op's own (model pieces as constants, the
    rest as code values)."""
    specs = CONST_OPS[name]
    label = layer + "." + name
    out = tuple_elements(
        builder, label + ": the argument has another shape", argument(builder, "argument"), "__t", 2 + len(specs)
    )
    out += const_argument(
        builder,
        label,
        builder.call_method(builder.use("__t"), "get", builder.int_of(0)),
        ("obj", builder.lower(builder.field(builder.use("mj"), "codec", "type"))),
        "codec",
    )
    out += const_argument(
        builder, label, builder.call_method(builder.use("__t"), "get", builder.int_of(1)), ("obj", graph_t), "g"
    )
    for i, arg in enumerate(specs):
        cv = builder.call_method(builder.use("__t"), "get", builder.int_of(2 + i))
        if arg in OP_PIECES:
            out += const_argument(builder, label, cv, ("obj", builder.lower(_tm(builder, OP_PIECES[arg], "type"))), arg)
        else:
            out.append(builder.let(arg, cv))
    return out


def const_ops(builder, top, layer, graph_t, bodies):
    """A layer's constant ops in its set `d`: declared together, then each implemented over `op_args` and its body
    in `bodies` (by name)."""
    for name in CONST_OPS:
        top.append(
            builder.let(
                name + "_b", builder.call_method(builder.use("d"), "const_func", builder.string(layer + "." + name))
            )
        )
    for name in CONST_OPS:
        cf_impl(builder, top, name, body(builder, *op_args(builder, layer, name, graph_t), bodies[name]))


def ops_record(builder, top, runtime):
    """The layer's ops record `ops`, the functions model-json.atz's constant functions take by name: its run-time
    ops (`runtime(name)`, a module binding) and its constant ops."""
    ops = [entry(name, runtime(name)) for name in RUNTIME_OPS]
    ops += [entry(name, builder.field(builder.use(name + "_b"), "func")) for name in CONST_OPS]
    top.append(builder.let("ops", builder.record(*ops)))


def ops_lowered(builder, depth):
    """The layer's ops record lowered `depth` stages into code: a record of each op lowered on its own (a js
    declaration is a lowering wrapper, callable only once lowered itself; a lowered record would hold wrappers)."""

    def lowered(name):
        expr = builder.field(builder.use("ops"), name)
        for _ in range(depth):
            expr = builder.lower(expr)
        return expr

    return builder.record(*[entry(name, lowered(name)) for name in RUNTIME_OPS + list(CONST_OPS)])


def gen_body(builder, name, *params):
    """A generated function's body (in a layer's `build`, the codec bound as `c` and the handle as `h`): this
    module's constant function `name` over the codec, the layer's ops, the handle and `params` (the code is made
    when the body compiles)."""
    return builder.stage(
        builder.call(
            builder.lower(builder.lower(builder.field(builder.use("mj"), name))),
            builder.tuple(
                builder.lower(builder.use("c")), ops_lowered(builder, 2), builder.lower(builder.use("h")), *params
            ),
        )
    )


def layer_write_read(builder, top, layer):
    """A layer's `write((codec, handle, value))` and `read((codec, handle, text))`: this module's, over the layer's
    ops."""
    for name in ["write", "read"]:
        top.append(
            builder.let(
                name + "_b", builder.call_method(builder.use("d"), "const_func", builder.string(layer + "." + name))
            )
        )
        cf_impl(
            builder,
            top,
            name,
            body(
                builder,
                *tuple_elements(
                    builder,
                    layer + "." + name + ": the argument is (codec, handle, value)",
                    argument(builder, "argument"),
                    "__t",
                    3,
                ),
                _ret_code(
                    builder,
                    staged_in(
                        builder,
                        builder.call(
                            _up(builder, builder.field(builder.use("mj"), name)),
                            builder.tuple(
                                graft(builder, builder.call_method(builder.use("__t"), "get", builder.int_of(0))),
                                ops_lowered(builder, SNIPPET),
                                graft(builder, builder.call_method(builder.use("__t"), "get", builder.int_of(1))),
                                graft(builder, builder.call_method(builder.use("__t"), "get", builder.int_of(2))),
                            ),
                        ),
                    ),
                ),
            ),
        )


# --- the codec, the options, and the top-level write and read ---


def _options(builder, top):
    """The options record type and `options`/`defaults`."""
    fields = [
        entry(name, builder.module_builder.types_bool() if spec == "bool" else _str(builder))
        for name, spec in OPTION_FIELDS
    ]
    top.append(
        builder.let("options_r", builder.call_method(builder.use("d"), "record", builder.string("model-json options")))
    )
    top.append(builder.call_method(builder.use("options_r"), "impl", builder.record(*fields)))
    top.append(builder.let("options_t", builder.field(builder.use("options_r"), "type")))

    def one_of(name, a_, b_):
        return builder.if_only(
            builder.not_(
                builder.if_else(
                    builder.equal(builder.field(builder.use("arg"), name), builder.string(a_)),
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.equal(builder.field(builder.use("arg"), name), builder.string(b_)),
                )
            ),
            _panic(
                builder,
                builder.string("the " + name + " option is " + a_ + " or " + b_ + ", not "),
                builder.field(builder.use("arg"), name),
            ),
        )

    _func(
        builder,
        top,
        "options",
        builder.record(*fields),
        builder.use("options_t"),
        builder.sequence(
            one_of("union", UNION_TAGGED, UNION_ADJACENT),
            one_of("unknown_keys", UNKNOWN_REJECT, UNKNOWN_IGNORE),
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        *[entry(name, builder.field(builder.use("arg"), name)) for name, _ in OPTION_FIELDS]
                    ),
                    builder.lower(builder.use("options_t")),
                )
            ),
        ),
    )
    _func(
        builder,
        top,
        "defaults",
        builder.tuple(),
        builder.use("options_t"),
        builder.sequence(
            builder.return_(
                builder.call(
                    builder.lower(builder.use("options")),
                    builder.record(
                        *[
                            entry(
                                name,
                                (
                                    builder.module_builder.as_(
                                        builder.boolean(DEFAULTS[name]), builder.module_builder.types_bool()
                                    )
                                    if spec == "bool"
                                    else builder.string(DEFAULTS[name])
                                ),
                            )
                            for name, spec in OPTION_FIELDS
                        ]
                    ),
                )
            )
        ),
    )


def codec_fields(builder):
    """The codec's fields: (name, type)."""
    value_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
    type_map_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    return [
        ("model", _tm(builder, "model", "type")),
        ("options", builder.use("options_t")),
        ("target", builder.module_builder.builtin("types", "object")),
        ("types", type_map_t),
        ("partials", type_map_t),
        ("writers", value_map_t),
        ("readers", value_map_t),
        *[(name, builder.module_builder.eval_type()) for name in CODEC_TYPES],
    ]


def _codec_obj(builder, top):
    top.append(builder.let("codec", builder.define_object(builder.use("d"), "model-json codec")))
    top.append(
        builder.object_implementation(
            builder.use("codec"), builder.record(*[entry(n, t_) for n, t_ in codec_fields(builder)])
        )
    )
    _getters(
        builder,
        top,
        "codec",
        [
            ("model", _tm(builder, "model", "type")),
            ("options", builder.use("options_t")),
            ("target", builder.module_builder.builtin("types", "object")),
        ]
        + [(name, builder.module_builder.eval_type()) for name in CODEC_TYPES],
    )

    def lookup_in(map_name, what):
        return gen.map_lookup(
            builder,
            _in(builder, map_name),
            builder.call_method_no_argument(builder.use("arg"), "id"),
            _panic(builder, builder.string(what + " is not of this codec's model")),
        )

    for name, map_name, ret in [
        ("writer", "writers", builder.module_builder.eval_value()),
        ("reader", "readers", builder.module_builder.eval_value()),
        ("type", "types", builder.module_builder.eval_type()),
        ("partial", "partials", builder.module_builder.eval_type()),
    ]:
        _method(builder, top, "codec", name, _tm(builder, "handle", "type"), ret, lookup_in(map_name, "the type"))


def _write_read(builder, top):
    """`write((codec, handle, value))` and `read((codec, handle, text))`."""
    cf_impl(
        builder,
        top,
        "write",
        body(
            builder,
            *_args(
                builder,
                "model_json.write",
                [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle")), ("v", None)],
            ),
            _callee(builder, "fn", builder.call_method(builder.use("codec"), "writer", builder.use("h"))),
            _ret_code(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "__w",
                        builder.sequence(
                            builder.let("__wr", _op(builder, "writer_new")),
                            builder.call(
                                graft(builder, builder.use("fn")),
                                builder.tuple(builder.use("__wr"), graft(builder, builder.use("v"))),
                            ),
                            builder.module_builder.return_to(
                                "__w", builder.call_method(builder.use("__wr"), "text", builder.tuple())
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "read",
        body(
            builder,
            *_args(
                builder,
                "model_json.read",
                [("codec", _codec_spec(builder)), ("h", _tm_spec(builder, "handle")), ("text", None)],
            ),
            _callee(builder, "fn", builder.call_method(builder.use("codec"), "reader", builder.use("h"))),
            _ret_code(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "__r",
                        builder.sequence(
                            builder.let("__p", _op(builder, "parser_of", graft(builder, builder.use("text")))),
                            builder.let("__ev", _next(builder, builder.use("__p"))),
                            builder.let(
                                "__v",
                                builder.call(
                                    graft(builder, builder.use("fn")),
                                    builder.tuple(builder.use("__p"), builder.use("__ev")),
                                ),
                            ),
                            _gen(builder, "gen_expect_end", builder.use("__p")),
                            builder.module_builder.return_to("__r", builder.use("__v")),
                        ),
                    ),
                ),
            ),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    _options(builder, top)
    _codec_obj(builder, top)
    _cf_decl(builder, top)
    _gen_write(builder, top)
    _gen_write_variant(builder, top)
    _gen_write_ref(builder, top)
    _gen_read(builder, top)
    _gen_read_key(builder, top)
    _gen_assemble(builder, top)
    _variant_chain(builder, top, "gen_read_tag", False)
    _variant_chain(builder, top, "gen_read_tagged", True)
    _gen_read_variant(builder, top)
    _gen_read_ref(builder, top)
    _gen_skip(builder, top)
    _write_read(builder, top)
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry(
                    "codec",
                    builder.record(
                        entry("type", object_type(builder, "codec")),
                        entry("new", builder.field(builder.use("codec"), "new")),
                    ),
                ),
                entry("options_type", builder.use("options_t")),
                entry("options", builder.use("options")),
                entry("defaults", builder.use("defaults")),
                entry("gen_write", builder.field(builder.use("gen_write_b"), "func")),
                entry("gen_read", builder.field(builder.use("gen_read_b"), "func")),
                entry("write", builder.field(builder.use("write_b"), "func")),
                entry("read", builder.field(builder.use("read_b"), "func")),
            )
        )
    )
    return top
