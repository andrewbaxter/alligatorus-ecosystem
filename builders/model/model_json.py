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
graph object as a plain object, `types.object`, handed back to its ops as the constant it is), the struct types (`types`) and partials (`partials`: a struct's fields as
options, what a reader fills) by handle id, the generated `writers` and `readers` (function values: `w((writer,
value))` and `r((parser, first_event))`, both throwing), the target's `err_t` (a record type of `code` and `detail`
strings), `int_t` (the int a parser's error event carries) and `str_t` (its string). Every constant function here
takes the codec, then the layer's ops (a constant record of its functions by name: a generated body lowers the
layer's record in), then its own arguments. A writer is a value with the methods `null()`, `bool(b)`, `object_begin()`, `object_end()`, `array_begin()`,
`array_end()` and `text()`; a parser one with `next()`, yielding the events of json.atz by its variant names. The
ops, each called with one tuple:
- functions over run-time values (as the ops record's fields: callable once lowered into generated code): `key((w, s))`, `string((w, s))`, `number((w, s))` (a writer piece over a string's
  text), `text(payload)` (a string, key or number event's payload as a string), `cat((a, b))` (strings joined),
  `int_text(n)` (an `int_t` as decimal text);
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

from ..eco_mb import p
from ..target_mb import (
    a,
    bim,
    body,
    cast_value,
    code_none,
    code_t,
    const_arg,
    cv_no,
    cv_of,
    cve_code,
    graft,
    is_wrapper,
    loc,
    lt,
    ok_cve,
    ret_m,
    set_func,
    staged_in,
    t,
    tuple_elements,
    unwrap_cve_m,
    unwrap_m,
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


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _up(e, expr):
    """A module binding reached from a snippet."""
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def _lo(e, name):
    """A host binding of the constant function's body, lowered into a snippet."""
    return e.lower(e.v(name))


def _str(e):
    return e.mb.types_string()


def _method(e, out, obj, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def _func(e, out, name, arg_type, ret, body_):
    set_func(e, out, "model_json", name, arg_type, ret, body_)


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


def _cf_decl(e, out):
    for name in CONST_FNS:
        out.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s("model_json." + name))))


def _getters(e, out, obj, fields):
    for name, type_ in fields:
        _method(e, out, obj, name, e.tup(), type_, e.seq(e.ret(_in(e, name))))


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("model-json: "), *parts))


# --- generated code pieces (expressions inside snippets, SNIPPET levels below the module) ---


def _s(e, text):
    """A constant string as the target's string."""
    return e.mb.as_(e.s(text), _lo(e, "str_t"))


def _op(e, name, *args):
    """A call of the layer's op `name` from generated code: a run-time op over `args`, a constant op over the codec,
    the target and `args` (its code spliced where the call is)."""
    fn = graft(e, e.v("op_" + name))
    if name in RUNTIME_OPS:
        return e.call(fn, args[0] if len(args) == 1 else e.tup(*args))
    return e.call(fn, e.tup(_lo(e, "codec"), _lo(e, "tg"), *args))


def _detail(e, *parts):
    """A message from `parts` (Python strings, or string expressions of the target) joined by the `cat` op."""
    parts = [_s(e, x) if isinstance(x, str) else x for x in parts]
    out = parts[0]
    for part in parts[1:]:
        out = _op(e, "cat", out, part)
    return out


def _throw(e, code, *detail):
    """Throws the error type from generated code (the `throw` op: code that ends control); `code` a Python string,
    `detail` the message's parts."""
    return _op(e, "throw", e.mb.as_(e.rec(p("code", _s(e, code)), p("detail", _detail(e, *detail))), _lo(e, "err_t")))


def _gen(e, name, *args):
    """A call of this module's constant function `name` from generated code over the codec, the ops and `args`: its
    code is spliced where the call is."""
    return e.call(_up(e, e.fld(e.v(name + "_b"), "func")), e.tup(_lo(e, "codec"), graft(e, e.v("ops")), *args))


def _wm(e, w, method, *args):
    """A call of the writer method `method` on the grafted writer code value `w`."""
    return e.call_m(graft(e, w), method, args[0] if len(args) == 1 else e.tup(*args))


def _bad_json(e, code_expr):
    return _throw(e, "json", "malformed JSON (", _op(e, "int_text", code_expr), ")")


def _expect(e, ev_expr, variant, what):
    """Statement: the event `ev_expr` is the structural event `variant`, else an error."""
    return e.match_of(
        ev_expr,
        "__x",
        _throw(e, "type", "expected " + what),
        p(variant, e.seq()),
        p("error", _bad_json(e, e.v("__x"))),
    )


def _false(e):
    return e.lower(e.mb.as_(e.b(False), e.mb.types_bool()))


def _true(e):
    return e.lower(e.mb.as_(e.b(True), e.mb.types_bool()))


# --- the host side of the constant functions ---


def _args(e, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` are (name, spec) pairs, a spec
    `None` taking the code value as it is (a run-time value), else a `const_arg` spec. A `codec` first is followed by
    the layer's ops record (every constant function's second argument): it binds `tg` (the layer's graph) and the
    codec's types, and every op as `op_<name>`, for the snippets."""
    if specs[0][0] == "codec":
        specs = [specs[0], ("ops", None), *specs[1:]]
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", len(specs))
    for i, (name, spec) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(i))
        if spec is None:
            out.append(e.let(name, cv))
        else:
            out += const_arg(e, label, cv, spec, name, name)
        if name == "codec":
            out.append(e.let("tg", e.call_m0(e.v("codec"), "target")))
            for tname in CODEC_TYPES:
                out.append(e.let(tname, e.call_m0(e.v("codec"), tname)))
        if name == "ops":
            # the ops, code values of the record's fields (constants: grafted where they are called)
            json.take_fields(e, out, e.v("ops"), RUNTIME_OPS + list(CONST_OPS), "op_")
    return out


def _callee(e, bind, value):
    """Host statement binding `bind` to the code value calling the generated function `value` (an `eval.value`): a
    lowering wrapper (a declaration, as a js layer's functions are) is the empty value of its callable type, any
    other function value itself."""
    return e.let(
        bind,
        cv_of(
            e,
            code_none(e, loc(e)),
            e.if_else(
                is_wrapper(e, xx(e), value),
                e.call(e.eval_builtin("value_empty"), e.fld(wrapper_data(e, value), "type")),
                value,
            ),
        ),
    )


def _codec_spec(e):
    return ("obj", lt(e, "codec"))


def _tm_spec(e, kind):
    return ("obj", e.lower(_tm(e, kind, "type")))


def _seq_codes(e, list_expr):
    """The code value sequencing the codes in the host list `list_expr`."""
    return cv_no(
        e,
        unwrap_m(
            e,
            bim(
                e,
                e.mb.eval_target(),
                "seq",
                e.fld(xx(e), "target"),
                e.rec(p("loc", loc(e)), p("entries", list_expr)),
            ),
            e.mb.types_cve(),
        ),
    )


def _push_code(e, list_name, cv):
    return e.push(e.v(list_name), cve_code(e, cv))


def _opt(e, name):
    return e.fld(e.call_m0(e.v("codec"), "options"), name)


def _ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def _write_ref(e, ref_bind, w, value, nested=False):
    """Generated code writing `value` of the ref bound as `ref_bind` through `w` (grafted or a snippet binding)."""
    return _gen(e, "gen_write_ref", _lo(e, ref_bind), w, value, _true(e) if nested else _false(e))


# --- writing ---


def _gen_write(e, top):
    """`gen_write((codec, handle, w, v))`: the code writing the declared type's value `v` through `w`."""
    cf_impl(
        e,
        top,
        "gen_write",
        body(
            e,
            *_args(e, "gen_write", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("w", None), ("v", None)]),
            e.let("codes", e.list_new(code_t(e))),
            e.match_of(
                e.call_m0(e.v("h"), "kind"),
                "__k",
                None,
                p("struct", e.seq(*_write_struct(e))),
                p("union", e.seq(*_write_union(e))),
                p("undefined", _panic(e, e.s("type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))),
            ),
            _ret_code(e, _seq_codes(e, e.v("codes"))),
        ),
    )


def _write_struct(e):
    """Host statements pushing the struct's field writes onto `codes`."""
    field_value = staged_in(e, e.mb.field(graft(e, e.v("v")), _lo(e, "fname")))
    plain = e.seq(
        _push_code(e, "codes", staged_in(e, _op(e, "key", graft(e, e.v("w")), _s_lo(e, "fname")))),
        _push_code(e, "codes", staged_in(e, _write_ref(e, "fref", graft(e, e.v("w")), graft(e, e.v("fv"))))),
    )
    # a none field left out: the write happens inside the match's `some` arm
    omitted = _push_code(
        e,
        "codes",
        staged_in(
            e,
            e.match_of(
                graft(e, e.v("fv")),
                "__pl",
                None,
                p(
                    "some",
                    e.seq(
                        _op(e, "key", graft(e, e.v("w")), _s_lo(e, "fname")),
                        _write_ref(e, "elem", graft(e, e.v("w")), e.v("__pl"), nested=True),
                    ),
                ),
                p("none", e.seq()),
            ),
        ),
    )
    return [
        _push_code(e, "codes", staged_in(e, _wm(e, e.v("w"), "object_begin", e.tup()))),
        e.foreach(
            e.call_m0(e.v("h"), "fields"),
            "f",
            e.seq(
                e.let("fname", e.call_m0(e.v("f"), "name")),
                e.let("fref", e.call_m0(e.v("f"), "type")),
                e.let("fv", field_value),
                e.match_of(
                    e.call_m0(e.v("fref"), "view"),
                    "__r",
                    plain,
                    p(
                        "option",
                        e.if_else(
                            _opt(e, "omit_none"), e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), omitted), plain
                        ),
                    ),
                ),
            ),
        ),
        _push_code(e, "codes", staged_in(e, _wm(e, e.v("w"), "object_end", e.tup()))),
    ]


def _s_lo(e, name):
    """The host string bound as `name`, lowered into a snippet as the target's string."""
    return e.mb.as_(_lo(e, name), _lo(e, "str_t"))


def _write_union(e):
    """Host statements pushing the union's write onto `codes`: a chain of matches, one variant each, the last
    falling through to nothing (every variant is matched before)."""
    arm = _gen(e, "gen_write_variant", _lo(e, "vr"), graft(e, e.v("w")), e.v("__pl"))
    return [
        e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, e.seq()))),
        e.foreach(
            e.call_m0(e.v("h"), "variants"),
            "vr",
            e.seq(
                e.let("vname", e.call_m0(e.v("vr"), "name")),
                e.call_m(
                    e.v("rest"),
                    "set",
                    e.tup(
                        e.int_of(0),
                        staged_in(
                            e,
                            e.mb.match_of(
                                graft(e, e.v("v")),
                                e.s("__pl"),
                                [(_lo(e, "vname"), arm)],
                                graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _push_code(e, "codes", e.call_m(e.v("rest"), "get", e.int_of(0))),
    ]


def _gen_write_variant(e, top):
    """`gen_write_variant((codec, variant, w, pl))`: the code writing one variant with its payload `pl` (the unit
    for a variant without one), by the union option."""
    w = e.v("w")

    def payload_write():
        return _write_ref(e, "pref", graft(e, w), graft(e, e.v("pl")))

    tagged_payload = staged_in(
        e,
        e.seq(
            _wm(e, w, "object_begin", e.tup()),
            _op(e, "key", graft(e, w), _s_lo(e, "vname")),
            payload_write(),
            _wm(e, w, "object_end", e.tup()),
        ),
    )
    tagged_bare = staged_in(e, _op(e, "string", graft(e, w), _s_lo(e, "vname")))

    def adjacent(*rest):
        return staged_in(
            e,
            e.seq(
                _wm(e, w, "object_begin", e.tup()),
                _op(e, "key", graft(e, w), _s_lo(e, "tag_key")),
                _op(e, "string", graft(e, w), _s_lo(e, "vname")),
                *rest,
                _wm(e, w, "object_end", e.tup()),
            ),
        )

    adjacent_payload = adjacent(_op(e, "key", graft(e, w), _s_lo(e, "value_key")), payload_write())
    adjacent_bare = adjacent()
    cf_impl(
        e,
        top,
        "gen_write_variant",
        body(
            e,
            *_args(
                e,
                "gen_write_variant",
                [("codec", _codec_spec(e)), ("vr", _tm_spec(e, "variant")), ("w", None), ("pl", None)],
            ),
            e.let("vname", e.call_m0(e.v("vr"), "name")),
            e.let("tag_key", _opt(e, "tag_key")),
            e.let("value_key", _opt(e, "value_key")),
            e.let("tagged", e.eq(_opt(e, "union"), e.s(UNION_TAGGED))),
            _ret_code(
                e,
                e.match_of(
                    e.call_m0(e.v("vr"), "payload"),
                    "pref",
                    None,
                    p("some", e.if_else(e.v("tagged"), tagged_payload, adjacent_payload)),
                    p("none", e.if_else(e.v("tagged"), tagged_bare, adjacent_bare)),
                ),
            ),
        ),
    )


def _gen_write_ref(e, top):
    """`gen_write_ref((codec, ref, w, v, nested))`: the code writing a value of any ref; `nested`: the ref is an
    option directly inside an option (its JSON form is the `element` object)."""
    w = e.v("w")
    v = graft(e, e.v("v"))

    def number(value, ref_bind="ref"):
        return _op(e, "number", graft(e, w), _op(e, "num_text", _lo(e, ref_bind), value))

    float_write = e.seq(
        e.if_only(
            e.mb.operator_ne(e.mb.operator_sub(v, v), e.mb.operator_sub(v, v)),
            _throw(e, "nan", "a float without a JSON form"),
        ),
        number(v),
    )
    bytes_write = e.seq(
        _wm(e, w, "array_begin", e.tup()),
        e.foreach(_op(e, "bytes_items", v), "__b", number(e.v("__b"), "u8")),
        _wm(e, w, "array_end", e.tup()),
    )
    list_write = e.seq(
        _wm(e, w, "array_begin", e.tup()),
        e.foreach(v, "__x", _write_ref(e, "elem", graft(e, w), e.v("__x"))),
        _wm(e, w, "array_end", e.tup()),
    )

    def map_write(key_write):
        return e.seq(
            _wm(e, w, "object_begin", e.tup()),
            e.foreach(
                _op(e, "map_each", _lo(e, "ref"), v),
                "__en",
                e.seq(key_write, _write_ref(e, "vref", graft(e, w), _op(e, "map_value", _lo(e, "ref"), e.v("__en")))),
            ),
            _wm(e, w, "object_end", e.tup()),
        )

    en_key = _op(e, "map_key", _lo(e, "ref"), e.v("__en"))
    string_key = _op(e, "key", graft(e, w), en_key)
    other_key = e.seq(
        e.let("__kw", _op(e, "writer_new")),
        _write_ref(e, "kref", e.v("__kw"), en_key),
        _op(e, "key", graft(e, w), e.call_m(e.v("__kw"), "text", e.tup())),
    )

    def option_write():
        return e.match_of(
            v,
            "__pl",
            None,
            p("some", _write_ref(e, "elem", graft(e, w), e.v("__pl"), nested=True)),
            p("none", _wm(e, w, "null", e.tup())),
        )

    nested_option_write = e.seq(
        _wm(e, w, "object_begin", e.tup()),
        _op(e, "key", graft(e, w), _s(e, "element")),
        option_write(),
        _wm(e, w, "object_end", e.tup()),
    )
    named_write = e.call(graft(e, e.v("fn")), e.tup(graft(e, w), v))

    def code(expr):
        return _ret_code(e, staged_in(e, expr))

    cf_impl(
        e,
        top,
        "gen_write_ref",
        body(
            e,
            *_args(
                e,
                "gen_write_ref",
                [("codec", _codec_spec(e)), ("ref", _tm_spec(e, "ref")), ("w", None), ("v", None), ("nested", "bool")],
            ),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__r",
                None,
                p("bool", code(_wm(e, w, "bool", v))),
                p("int", code(number(v))),
                p("float", code(float_write)),
                p("string", code(_op(e, "string", graft(e, w), v))),
                p("bytes", e.seq(*_u8_ref(e), code(bytes_write))),
                p("list", e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), code(list_write))),
                p(
                    "map",
                    e.seq(
                        e.let("kref", e.fld(e.v("__r"), "key")),
                        e.let("vref", e.fld(e.v("__r"), "value")),
                        e.if_else(
                            variant_is(e, e.call_m0(e.v("kref"), "view"), "string"),
                            code(map_write(string_key)),
                            code(map_write(other_key)),
                        ),
                    ),
                ),
                p(
                    "option",
                    e.seq(
                        e.let("elem", e.fld(e.v("__r"), "elem")),
                        e.if_else(e.v("nested"), code(nested_option_write), code(option_write())),
                    ),
                ),
                p(
                    "named",
                    e.seq(
                        _callee(e, "fn", e.call_m(e.v("codec"), "writer", e.fld(e.v("__r"), "handle"))),
                        code(named_write),
                    ),
                ),
            ),
        ),
    )


def _u8_ref(e):
    """Host statements binding `u8`, the ref of a byte (an unsigned 8-bit int): what bytes hold."""
    return [
        e.let(
            "u8",
            e.call(
                e.lower(_tm(e, "ref", "int")),
                e.rec(p("signed", e.mb.as_(e.b(False), e.mb.types_bool())), p("bits", e.int_of(8))),
            ),
        )
    ]


# --- reading ---


def _gen_read(e, top):
    """`gen_read((codec, handle, p, ev))`: the code value of the declared type's value read from `p`, `ev` its
    first event."""
    cf_impl(
        e,
        top,
        "gen_read",
        body(
            e,
            *_args(e, "gen_read", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("p", None), ("ev", None)]),
            e.match_of(
                e.call_m0(e.v("h"), "kind"),
                "__k",
                None,
                p("struct", e.seq(*_read_struct(e))),
                p("union", e.seq(*_read_union(e))),
                p("undefined", _panic(e, e.s("type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))),
            ),
        ),
    )


def _next(e, pv):
    return e.call_m(pv, "next", e.tup())


def _read_struct(e):
    """Host statements returning the struct read: its partial made with every field none, the keys read into it
    by `gen_read_key`, the struct assembled by `gen_assemble`."""
    pv = graft(e, e.v("p"))
    return [
        e.let("partial_t", e.call_m(e.v("codec"), "partial", e.v("h"))),
        e.let("nones", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        e.foreach(
            e.call_m0(e.v("h"), "fields"),
            "f",
            e.seq(
                e.let("fref", e.call_m0(e.v("f"), "type")),
                e.call_m(
                    e.v("nones"),
                    "put",
                    e.tup(
                        e.mb.as_(e.call_m0(e.v("f"), "name"), e.mb.types_constkey()),
                        e.eresult_ok(e.mb.types_cve(), staged_in(e, _op(e, "none", _lo(e, "fref")))),
                    ),
                ),
            ),
        ),
        e.let(
            "partial",
            unwrap_cve_m(
                e,
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    e.v("partial_t"),
                    cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("nones"))),
                ),
            ),
        ),
        _ret_code(
            e,
            staged_in(
                e,
                e.match_of(
                    graft(e, e.v("ev")),
                    "__x",
                    _throw(e, "type", "expected an object"),
                    p(
                        "object_begin",
                        e.mb.labeled(
                            "__rec",
                            e.seq(
                                e.let("__part", graft(e, e.v("partial"))),
                                e.mb.labeled(
                                    "__keys",
                                    e.mb.loop(
                                        e.seq(
                                            e.let("__e2", _next(e, pv)),
                                            e.match_of(
                                                e.v("__e2"),
                                                "__kb",
                                                _throw(e, "type", "expected a key"),
                                                p(
                                                    "key",
                                                    _gen(
                                                        e,
                                                        "gen_read_key",
                                                        _lo(e, "h"),
                                                        pv,
                                                        e.v("__part"),
                                                        e.v("__kb"),
                                                    ),
                                                ),
                                                p("object_end", e.mb.return_label("__keys")),
                                                p("error", _bad_json(e, e.v("__kb"))),
                                            ),
                                        )
                                    ),
                                ),
                                e.mb.return_to(
                                    "__rec",
                                    _gen(e, "gen_assemble", _lo(e, "h"), e.v("__part")),
                                ),
                            ),
                        ),
                    ),
                    p("error", _bad_json(e, e.v("__x"))),
                ),
            ),
        ),
    ]


def _gen_read_key(e, top):
    """`gen_read_key((codec, handle, p, part, kb))`: the code taking the value of the key `kb` (its payload) into
    the partial `part`: the key's text bound, then `gen_read_key_chain((codec, handle, p, part, k))` over it, a
    chain over the fields, the unknown key rejected or skipped."""
    cf_impl(
        e,
        top,
        "gen_read_key",
        body(
            e,
            *_args(
                e,
                "gen_read_key",
                [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("p", None), ("part", None), ("kb", None)],
            ),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.seq(
                        e.let("__k", _op(e, "text", graft(e, e.v("kb")))),
                        _gen(
                            e,
                            "gen_read_key_chain",
                            _lo(e, "h"),
                            graft(e, e.v("p")),
                            graft(e, e.v("part")),
                            e.v("__k"),
                        ),
                    ),
                ),
            ),
        ),
    )
    pv = graft(e, e.v("p"))
    unknown_reject = _throw(e, "unknown", "unknown key ", graft(e, e.v("k")))
    unknown_ignore = e.seq(e.let("__e2", _next(e, pv)), _gen(e, "gen_skip", pv, e.v("__e2")))
    set_field = e.seq(
        e.let("__e2", _next(e, pv)),
        e.mb.set(
            e.mb.field(graft(e, e.v("part")), _lo(e, "fname")),
            _op(
                e,
                "some",
                _lo(e, "fref"),
                _gen(e, "gen_read_ref", _lo(e, "fref"), pv, e.v("__e2"), _false(e)),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_read_key_chain",
        body(
            e,
            *_args(
                e,
                "gen_read_key_chain",
                [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("p", None), ("part", None), ("k", None)],
            ),
            e.let("reject", e.eq(_opt(e, "unknown_keys"), e.s(UNKNOWN_REJECT))),
            # the chain is built from its end: the unknown key's handling, then each field wrapped around it
            e.let(
                "rest",
                e.list_new(
                    e.mb.types_cve(),
                    e.if_else(e.v("reject"), staged_in(e, unknown_reject), staged_in(e, unknown_ignore)),
                ),
            ),
            e.foreach(
                e.call_m0(e.v("h"), "fields"),
                "f",
                e.seq(
                    e.let("fname", e.call_m0(e.v("f"), "name")),
                    e.let("fref", e.call_m0(e.v("f"), "type")),
                    e.call_m(
                        e.v("rest"),
                        "set",
                        e.tup(
                            e.int_of(0),
                            staged_in(
                                e,
                                e.if_else(
                                    e.eq(graft(e, e.v("k")), _s_lo(e, "fname")),
                                    set_field,
                                    graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            _ret_code(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
        ),
    )


def _gen_assemble(e, top):
    """`gen_assemble((codec, handle, part))`: the code value of the struct made from its partial: a field left
    none is an error, unless its type is an option (then none)."""
    field = e.mb.field(graft(e, e.v("part")), _lo(e, "fname"))
    required = e.match_of(
        field,
        "__pl",
        None,
        p("some", e.v("__pl")),
        p("none", _throw(e, "missing", "missing field ", _s_lo(e, "fname"))),
    )
    optional = e.match_of(
        field,
        "__pl",
        None,
        p("some", e.v("__pl")),
        p("none", _op(e, "none", _lo(e, "elem"))),
    )
    cf_impl(
        e,
        top,
        "gen_assemble",
        body(
            e,
            *_args(e, "gen_assemble", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("part", None)]),
            e.let("fields", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            e.foreach(
                e.call_m0(e.v("h"), "fields"),
                "f",
                e.seq(
                    e.let("fname", e.call_m0(e.v("f"), "name")),
                    e.let(
                        "fv",
                        e.match_of(
                            e.call_m0(e.call_m0(e.v("f"), "type"), "view"),
                            "__r",
                            staged_in(e, required),
                            p(
                                "option",
                                e.mb.labeled(
                                    "__o",
                                    e.seq(
                                        e.let("elem", e.fld(e.v("__r"), "elem")),
                                        e.mb.return_to("__o", staged_in(e, optional)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.call_m(
                        e.v("fields"),
                        "put",
                        e.tup(e.mb.as_(e.v("fname"), e.mb.types_constkey()), e.eresult_ok(e.mb.types_cve(), e.v("fv"))),
                    ),
                ),
            ),
            _ret_code(
                e,
                unwrap_cve_m(
                    e,
                    cast_value(
                        e,
                        xx(e),
                        loc(e),
                        e.call_m(e.v("codec"), "type", e.v("h")),
                        cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
                    ),
                ),
            ),
        ),
    )


def _read_union(e):
    """Host statements returning the union read: by the union option, a bare string (a variant without a payload)
    or an object with the variant's key (tagged), or an object with the tag key then the value key (adjacent); the
    variant chains are `gen_read_tag` (a name alone) and `gen_read_tagged` (a name and the payload's first
    event)."""
    pv = graft(e, e.v("p"))
    by_name = lambda name_expr: _gen(e, "gen_read_tag", _lo(e, "h"), name_expr)
    by_name_payload = lambda name_expr, ev_expr: _gen(e, "gen_read_tagged", _lo(e, "h"), pv, name_expr, ev_expr)
    expect_end = _expect(e, _next(e, pv), "object_end", "the end of the object")
    text = lambda x: _op(e, "text", x)
    tagged = e.match_of(
        graft(e, e.v("ev")),
        "__x",
        _throw(e, "type", "expected a variant"),
        p(
            "string",
            e.mb.labeled(
                "__nm",
                e.seq(e.let("__name", text(e.v("__x"))), e.mb.return_to("__nm", by_name(e.v("__name")))),
            ),
        ),
        p(
            "object_begin",
            e.mb.labeled(
                "__un",
                e.seq(
                    e.let("__e2", _next(e, pv)),
                    e.match_of(
                        e.v("__e2"),
                        "__kb",
                        _throw(e, "type", "expected a variant key"),
                        p(
                            "key",
                            e.seq(
                                e.let("__name", text(e.v("__kb"))),
                                e.let("__e3", _next(e, pv)),
                                e.let("__val", by_name_payload(e.v("__name"), e.v("__e3"))),
                                expect_end,
                                e.mb.return_to("__un", e.v("__val")),
                            ),
                        ),
                        p("error", _bad_json(e, e.v("__kb"))),
                    ),
                ),
            ),
        ),
        p("error", _bad_json(e, e.v("__x"))),
    )
    # adjacent: `{tag_key: "name"}` then either the end (no payload) or `value_key: payload` then the end
    adjacent = e.match_of(
        graft(e, e.v("ev")),
        "__x",
        _throw(e, "type", "expected a variant object"),
        p(
            "object_begin",
            e.mb.labeled(
                "__un",
                e.seq(
                    e.let("__e2", _next(e, pv)),
                    e.match_of(
                        e.v("__e2"),
                        "__kb",
                        _throw(e, "type", "expected the tag key"),
                        p(
                            "key",
                            e.seq(
                                e.if_only(
                                    e.not_(e.eq(text(e.v("__kb")), _s_lo(e, "tag_key"))),
                                    _throw(e, "type", "expected the tag key first"),
                                ),
                                e.let("__e3", _next(e, pv)),
                                e.let(
                                    "__name",
                                    e.match_of(
                                        e.v("__e3"),
                                        "__nb",
                                        _throw(e, "type", "expected the variant name"),
                                        p("string", text(e.v("__nb"))),
                                        p("error", _bad_json(e, e.v("__nb"))),
                                    ),
                                ),
                                e.let("__e4", _next(e, pv)),
                                e.match_of(
                                    e.v("__e4"),
                                    "__vb",
                                    _throw(e, "type", "expected the value key or the end of the object"),
                                    p("object_end", e.mb.return_to("__un", by_name(e.v("__name")))),
                                    p(
                                        "key",
                                        e.seq(
                                            e.if_only(
                                                e.not_(e.eq(text(e.v("__vb")), _s_lo(e, "value_key"))),
                                                _throw(e, "type", "expected the value key"),
                                            ),
                                            e.let("__e5", _next(e, pv)),
                                            e.let("__val", by_name_payload(e.v("__name"), e.v("__e5"))),
                                            expect_end,
                                            e.mb.return_to("__un", e.v("__val")),
                                        ),
                                    ),
                                    p("error", _bad_json(e, e.v("__vb"))),
                                ),
                            ),
                        ),
                        p("error", _bad_json(e, e.v("__kb"))),
                    ),
                ),
            ),
        ),
        p("error", _bad_json(e, e.v("__x"))),
    )
    return [
        e.let("tag_key", _opt(e, "tag_key")),
        e.let("value_key", _opt(e, "value_key")),
        e.if_else(
            e.eq(_opt(e, "union"), e.s(UNION_TAGGED)),
            _ret_code(e, staged_in(e, tagged)),
            _ret_code(e, staged_in(e, adjacent)),
        ),
    ]


def _variant_chain(e, top, name, with_payload):
    """The constant function `name` over (codec, handle, [p,] name_text[, ev]): a chain over the variants by name,
    each arm the variant's value (with its payload read from `p` starting at `ev` when `with_payload`), an unknown
    name an error."""
    specs = [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle"))]
    if with_payload:
        specs.append(("p", None))
    specs.append(("name", None))
    if with_payload:
        specs.append(("ev", None))
    if with_payload:
        arm = _gen(e, "gen_read_variant", _lo(e, "vr"), graft(e, e.v("p")), graft(e, e.v("ev")))
    else:
        arm = _gen(e, "gen_read_variant_bare", _lo(e, "vr"))
    matches = e.eq(graft(e, e.v("name")), _s_lo(e, "vname"))
    cf_impl(
        e,
        top,
        name,
        body(
            e,
            *_args(e, name, specs),
            # the chain from its end: the last variant's level ends in the error itself (a grafted code value that
            # ends control has no value for the `if` to merge), the others fall through to the level made before
            e.let("rest", e.list_new(e.mb.types_cve())),
            e.foreach(
                e.call_m0(e.v("h"), "variants"),
                "vr",
                e.seq(
                    e.let("vname", e.call_m0(e.v("vr"), "name")),
                    e.let(
                        "level",
                        e.if_else(
                            e.eq(e.fld(e.v("rest"), "len"), e.int_of(0)),
                            staged_in(
                                e,
                                e.if_else(
                                    matches, arm, _throw(e, "unknown", "unknown variant ", graft(e, e.v("name")))
                                ),
                            ),
                            staged_in(
                                e,
                                e.if_else(matches, arm, graft(e, e.call_m(e.v("rest"), "get", e.int_of(0)))),
                            ),
                        ),
                    ),
                    e.if_else(
                        e.eq(e.fld(e.v("rest"), "len"), e.int_of(0)),
                        e.push(e.v("rest"), e.v("level")),
                        e.call_m(e.v("rest"), "set", e.tup(e.int_of(0), e.v("level"))),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.fld(e.v("rest"), "len"), e.int_of(0)),
                _panic(e, e.s("union "), e.call_m0(e.v("h"), "name"), e.s(" has no variants")),
            ),
            _ret_code(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
        ),
    )


def _variant_value(e, payload):
    """Host statements returning the union value of the variant `vr` over the payload code value `payload`."""
    return [
        e.let("__pl", payload),
        _ret_code(
            e,
            staged_in(e, _op(e, "variant", _lo(e, "vr"), graft(e, e.v("__pl")))),
        ),
    ]


def _gen_read_variant(e, top):
    """`gen_read_variant((codec, variant, p, ev))`: the union value of the variant over its payload read from `p`
    (a variant without a payload takes `null`), and `gen_read_variant_bare((codec, variant))`: the union value of a
    variant without a payload (a variant with one is an error here)."""
    with_payload = _variant_value(
        e,
        staged_in(
            e,
            _gen(e, "gen_read_ref", _lo(e, "pref"), graft(e, e.v("p")), graft(e, e.v("ev")), _false(e)),
        ),
    )
    # a variant without a payload takes `null`: checked as a statement, the variant made over `()`
    bare = _ret_code(
        e,
        staged_in(
            e,
            e.mb.labeled(
                "__vn",
                e.seq(
                    e.match_of(
                        graft(e, e.v("ev")),
                        "__x",
                        _throw(e, "type", "expected null for a variant without a payload"),
                        p("null", e.seq()),
                        p("error", _bad_json(e, e.v("__x"))),
                    ),
                    e.mb.return_to("__vn", _op(e, "variant", _lo(e, "vr"), e.tup())),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_read_variant",
        body(
            e,
            *_args(
                e,
                "gen_read_variant",
                [("codec", _codec_spec(e)), ("vr", _tm_spec(e, "variant")), ("p", None), ("ev", None)],
            ),
            e.match_of(
                e.call_m0(e.v("vr"), "payload"),
                "pref",
                None,
                p("some", e.seq(*with_payload)),
                p("none", bare),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_read_variant_bare",
        body(
            e,
            *_args(e, "gen_read_variant_bare", [("codec", _codec_spec(e)), ("vr", _tm_spec(e, "variant"))]),
            e.let("vname", e.call_m0(e.v("vr"), "name")),
            # a variant with a payload cannot be bare: the arm is the error itself (its code ends control)
            e.match_of(
                e.call_m0(e.v("vr"), "payload"),
                "pref",
                None,
                p(
                    "some",
                    _ret_code(e, staged_in(e, _throw(e, "type", "variant ", _s_lo(e, "vname"), " takes a payload"))),
                ),
                p("none", e.seq()),
            ),
            _ret_code(e, staged_in(e, _op(e, "variant", _lo(e, "vr"), e.tup()))),
        ),
    )


def _gen_read_ref(e, top):
    """`gen_read_ref((codec, ref, p, ev, nested))`: the code value of a value of any ref read from `p`, `ev` its
    first event."""
    pv = graft(e, e.v("p"))
    ev = graft(e, e.v("ev"))
    text = lambda b: _op(e, "text", b)

    def read_ref(ref_bind, ev_expr, nested=False):
        return _gen(e, "gen_read_ref", _lo(e, ref_bind), pv, ev_expr, _true(e) if nested else _false(e))

    def scalar(variant, what, value_of):
        return e.match_of(
            ev,
            "__x",
            _throw(e, "type", "expected " + what),
            p(variant, value_of(e.v("__x"))),
            p("error", _bad_json(e, e.v("__x"))),
        )

    def array_loop(push_elem):
        """`[...]`: `push_elem(ev_expr)` the statement taking one element."""
        return e.mb.labeled(
            "__arr",
            e.mb.loop(
                e.seq(
                    e.let("__e2", _next(e, pv)),
                    e.match_of(
                        e.v("__e2"),
                        "__x",
                        push_elem(e.v("__e2")),
                        p("array_end", e.mb.return_label("__arr")),
                        p("error", _bad_json(e, e.v("__x"))),
                        p("end", _throw(e, "json", "unexpected end of input")),
                    ),
                )
            ),
        )

    number = scalar("number", "a number", lambda x: _op(e, "parse_num", _lo(e, "ref"), text(x)))
    bytes_read = scalar(
        "array_begin",
        "an array of bytes",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__out", _op(e, "bytes_new")),
                array_loop(
                    lambda e2: e.match_of(
                        e2,
                        "__nb",
                        _throw(e, "type", "expected a byte"),
                        p("number", e.push(e.v("__out"), _op(e, "parse_num", _lo(e, "u8"), text(e.v("__nb"))))),
                    )
                ),
                e.mb.return_to("__v", _op(e, "bytes_finish", e.v("__out"))),
            ),
        ),
    )
    list_read = scalar(
        "array_begin",
        "an array",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__out", _op(e, "list_new", _lo(e, "ref"))),
                array_loop(lambda e2: e.push(e.v("__out"), read_ref("elem", e2))),
                e.mb.return_to("__v", e.v("__out")),
            ),
        ),
    )
    # the map key from its text: a string key as it is, else the key value parsed from it as JSON
    string_key = lambda k: k
    other_key = lambda k: e.mb.labeled(
        "__kv",
        e.seq(
            e.let("__p2", _op(e, "parser_of", k)),
            e.let("__e4", _next(e, e.v("__p2"))),
            e.let("__kval", _gen(e, "gen_read_ref", _lo(e, "kref"), e.v("__p2"), e.v("__e4"), _false(e))),
            _gen(e, "gen_expect_end", e.v("__p2")),
            e.mb.return_to("__kv", e.v("__kval")),
        ),
    )

    def map_read(key_value):
        return scalar(
            "object_begin",
            "an object",
            lambda _x: e.mb.labeled(
                "__v",
                e.seq(
                    e.let("__out", _op(e, "map_new", _lo(e, "ref"))),
                    e.mb.labeled(
                        "__obj",
                        e.mb.loop(
                            e.seq(
                                e.let("__e2", _next(e, pv)),
                                e.match_of(
                                    e.v("__e2"),
                                    "__kb",
                                    _throw(e, "type", "expected a key"),
                                    p(
                                        "key",
                                        e.seq(
                                            e.let("__k", text(e.v("__kb"))),
                                            e.let("__e3", _next(e, pv)),
                                            e.let("__mv", read_ref("vref", e.v("__e3"))),
                                            _op(
                                                e,
                                                "map_put",
                                                _lo(e, "ref"),
                                                e.v("__out"),
                                                key_value(e.v("__k")),
                                                e.v("__mv"),
                                            ),
                                        ),
                                    ),
                                    p("object_end", e.mb.return_label("__obj")),
                                    p("error", _bad_json(e, e.v("__kb"))),
                                ),
                            )
                        ),
                    ),
                    e.mb.return_to("__v", e.v("__out")),
                ),
            ),
        )

    option_read = e.match_of(
        ev,
        "__x",
        _op(e, "some", _lo(e, "elem"), read_ref("elem", ev, True)),
        p("null", _op(e, "none", _lo(e, "elem"))),
        p("error", _bad_json(e, e.v("__x"))),
    )
    nested_option_read = scalar(
        "object_begin",
        "the element object of a nested option",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__e2", _next(e, pv)),
                e.match_of(
                    e.v("__e2"),
                    "__kb",
                    _throw(e, "type", "expected the element key"),
                    p(
                        "key",
                        e.if_only(
                            e.not_(e.eq(text(e.v("__kb")), _s(e, "element"))),
                            _throw(e, "type", "expected the element key"),
                        ),
                    ),
                    p("error", _bad_json(e, e.v("__kb"))),
                ),
                e.let("__e3", _next(e, pv)),
                e.let(
                    "__ov",
                    e.match_of(
                        e.v("__e3"),
                        "__x",
                        _op(e, "some", _lo(e, "elem"), read_ref("elem", e.v("__e3"), True)),
                        p("null", _op(e, "none", _lo(e, "elem"))),
                        p("error", _bad_json(e, e.v("__x"))),
                    ),
                ),
                _expect(e, _next(e, pv), "object_end", "the end of the element object"),
                e.mb.return_to("__v", e.v("__ov")),
            ),
        ),
    )
    named_read = e.call(graft(e, e.v("fn")), e.tup(pv, ev))

    def code(expr):
        return _ret_code(e, staged_in(e, expr))

    cf_impl(
        e,
        top,
        "gen_read_ref",
        body(
            e,
            *_args(
                e,
                "gen_read_ref",
                [("codec", _codec_spec(e)), ("ref", _tm_spec(e, "ref")), ("p", None), ("ev", None), ("nested", "bool")],
            ),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__r",
                None,
                p("bool", code(scalar("bool", "a boolean", lambda x: x))),
                p("int", code(number)),
                p("float", code(number)),
                p("string", code(scalar("string", "a string", text))),
                p("bytes", e.seq(*_u8_ref(e), code(bytes_read))),
                p("list", e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), code(list_read))),
                p(
                    "map",
                    e.seq(
                        e.let("kref", e.fld(e.v("__r"), "key")),
                        e.let("vref", e.fld(e.v("__r"), "value")),
                        e.if_else(
                            variant_is(e, e.call_m0(e.v("kref"), "view"), "string"),
                            code(map_read(string_key)),
                            code(map_read(other_key)),
                        ),
                    ),
                ),
                p(
                    "option",
                    e.seq(
                        e.let("elem", e.fld(e.v("__r"), "elem")),
                        e.if_else(e.v("nested"), code(nested_option_read), code(option_read)),
                    ),
                ),
                p(
                    "named",
                    e.seq(
                        _callee(e, "fn", e.call_m(e.v("codec"), "reader", e.fld(e.v("__r"), "handle"))),
                        code(named_read),
                    ),
                ),
            ),
        ),
    )


def _gen_skip(e, top):
    """`gen_skip((codec, p, ev))`: the code skipping the value whose first event `ev` was taken (a container to its
    end), and `gen_expect_end((codec, p))`: the code requiring the document to be complete (the parser reports data
    after it as its error 4: `trailing` here)."""
    pv = graft(e, e.v("p"))

    def n(value):
        return e.mb.as_(e.n(value), _lo(e, "int_t"))

    deeper = e.mb.set(e.v("__depth"), e.mb.operator_add(e.v("__depth"), n(1)))
    shallower = e.seq(
        e.mb.set(e.v("__depth"), e.mb.operator_sub(e.v("__depth"), n(1))),
        e.if_only(e.eq(e.v("__depth"), n(0)), e.mb.return_label("__skip")),
    )
    container = e.seq(
        e.let("__depth", n(1)),
        e.mb.labeled(
            "__skip",
            e.mb.loop(
                e.seq(
                    e.let("__e2", _next(e, pv)),
                    e.match_of(
                        e.v("__e2"),
                        "__x",
                        e.seq(),
                        p("object_begin", deeper),
                        p("array_begin", deeper),
                        p("object_end", shallower),
                        p("array_end", shallower),
                        p("end", _throw(e, "json", "unexpected end of input")),
                        p("error", _bad_json(e, e.v("__x"))),
                    ),
                )
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_skip",
        body(
            e,
            *_args(e, "gen_skip", [("codec", _codec_spec(e)), ("p", None), ("ev", None)]),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.match_of(
                        graft(e, e.v("ev")),
                        "__x",
                        e.seq(),
                        p("object_begin", container),
                        p("array_begin", container),
                        p("end", _throw(e, "json", "unexpected end of input")),
                        p("error", _bad_json(e, e.v("__x"))),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_expect_end",
        body(
            e,
            *_args(e, "gen_expect_end", [("codec", _codec_spec(e)), ("p", None)]),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.match_of(
                        _next(e, pv),
                        "__x",
                        _throw(e, "trailing", "data after the document"),
                        p("end", e.seq()),
                        p(
                            "error",
                            e.if_else(
                                e.eq(e.v("__x"), n(4)),
                                _throw(e, "trailing", "data after the document"),
                                _bad_json(e, e.v("__x")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


# --- what the layers share (builder helpers: each layer module calls them over its own names) ---


def op_args(e, layer, name, graph_t):
    """Host statements binding a layer's constant op `name`'s arguments: `codec` (the core's, bound as `mj` in the
    layer), `g` (the layer's graph, of the host type `graph_t`), then the op's own (model pieces as constants, the
    rest as code values)."""
    return core_op_args(
        e,
        layer + "." + name,
        ("codec", lambda: e.lower(e.fld(e.v("mj"), "codec", "type"))),
        graph_t,
        CONST_OPS[name],
        OP_PIECES,
    )


def core_op_args(e, label, core, graph_t, specs, pieces):
    """Host statements binding the arguments of a layer's constant op over a core's object (a generator over
    themodel): `core`, (binding, a function making the host type) of the first (the core's object), `g` (the layer's graph, of the host
    type `graph_t`), then the names `specs`: those in `pieces` model pieces (constants, by their themodel kind), the
    rest code values."""
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", 2 + len(specs))
    out += const_arg(e, label, e.call_m(e.v("__t"), "get", e.int_of(0)), ("obj", core[1]()), core[0])
    out += const_arg(e, label, e.call_m(e.v("__t"), "get", e.int_of(1)), ("obj", graph_t), "g")
    for i, arg in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(2 + i))
        if arg in pieces:
            out += const_arg(e, label, cv, ("obj", e.lower(_tm(e, pieces[arg], "type"))), arg)
        else:
            out.append(e.let(arg, cv))
    return out


def const_ops(e, top, layer, graph_t, bodies):
    """A layer's constant ops in its set `d`: declared together, then each implemented over `op_args` and its body
    in `bodies` (by name)."""
    for name in CONST_OPS:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s(layer + "." + name))))
    for name in CONST_OPS:
        cf_impl(e, top, name, body(e, *op_args(e, layer, name, graph_t), bodies[name]))


def ops_record(e, top, runtime):
    """The layer's ops record `ops`, the functions model-json.atz's constant functions take by name: its run-time
    ops (`runtime(name)`, a module binding) and its constant ops."""
    ops = [p(name, runtime(name)) for name in RUNTIME_OPS]
    ops += [p(name, e.fld(e.v(name + "_b"), "func")) for name in CONST_OPS]
    top.append(e.let("ops", e.rec(*ops)))


def ops_lowered(e, depth, names=None):
    """The layer's ops record lowered `depth` stages into code: a record of each op lowered on its own (a js
    declaration is a lowering wrapper, callable only once lowered itself; a lowered record would hold wrappers).
    `names`: the ops' names (model-json's by default)."""

    def lowered(name):
        expr = e.fld(e.v("ops"), name)
        for _ in range(depth):
            expr = e.lower(expr)
        return expr

    return e.rec(*[p(name, lowered(name)) for name in (RUNTIME_OPS + list(CONST_OPS) if names is None else names)])


def gen_body(e, name, *params):
    """A generated function's body (in a layer's `build`, the codec bound as `c` and the handle as `h`): this
    module's constant function `name` over the codec, the layer's ops, the handle and `params` (the code is made
    when the body compiles)."""
    return e.stage(
        e.call(
            e.lower(e.lower(e.fld(e.v("mj"), name))),
            e.tup(e.lower(e.v("c")), ops_lowered(e, 2), e.lower(e.v("h")), *params),
        )
    )


def layer_write_read(e, top, layer):
    """A layer's `write((codec, handle, value))` and `read((codec, handle, text))`: this module's, over the layer's
    ops."""
    for name in ["write", "read"]:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s(layer + "." + name))))
        cf_impl(
            e,
            top,
            name,
            body(
                e,
                *tuple_elements(
                    e, layer + "." + name + ": the argument is (codec, handle, value)", a(e, "argument"), "__t", 3
                ),
                _ret_code(
                    e,
                    staged_in(
                        e,
                        e.call(
                            _up(e, e.fld(e.v("mj"), name)),
                            e.tup(
                                graft(e, e.call_m(e.v("__t"), "get", e.int_of(0))),
                                ops_lowered(e, SNIPPET),
                                graft(e, e.call_m(e.v("__t"), "get", e.int_of(1))),
                                graft(e, e.call_m(e.v("__t"), "get", e.int_of(2))),
                            ),
                        ),
                    ),
                ),
            ),
        )


# --- the codec, the options, and the top-level write and read ---


def _options(e, top):
    """The options record type and `options`/`defaults`."""
    fields = [p(name, e.mb.types_bool() if spec == "bool" else _str(e)) for name, spec in OPTION_FIELDS]
    top.append(e.let("options_r", e.call_m(e.v("d"), "record", e.s("model-json options"))))
    top.append(e.call_m(e.v("options_r"), "impl", e.rec(*fields)))
    top.append(e.let("options_t", e.fld(e.v("options_r"), "type")))

    def one_of(name, a_, b_):
        return e.if_only(
            e.not_(
                e.if_else(
                    e.eq(e.fld(e.v("arg"), name), e.s(a_)),
                    e.mb.as_(e.b(True), e.mb.types_bool()),
                    e.eq(e.fld(e.v("arg"), name), e.s(b_)),
                )
            ),
            _panic(e, e.s("the " + name + " option is " + a_ + " or " + b_ + ", not "), e.fld(e.v("arg"), name)),
        )

    _func(
        e,
        top,
        "options",
        e.rec(*fields),
        e.v("options_t"),
        e.seq(
            one_of("union", UNION_TAGGED, UNION_ADJACENT),
            one_of("unknown_keys", UNKNOWN_REJECT, UNKNOWN_IGNORE),
            e.ret(
                e.mb.as_(
                    e.rec(*[p(name, e.fld(e.v("arg"), name)) for name, _ in OPTION_FIELDS]), e.lower(e.v("options_t"))
                )
            ),
        ),
    )
    _func(
        e,
        top,
        "defaults",
        e.tup(),
        e.v("options_t"),
        e.seq(
            e.ret(
                e.call(
                    e.lower(e.v("options")),
                    e.rec(
                        *[
                            p(
                                name,
                                (
                                    e.mb.as_(e.b(DEFAULTS[name]), e.mb.types_bool())
                                    if spec == "bool"
                                    else e.s(DEFAULTS[name])
                                ),
                            )
                            for name, spec in OPTION_FIELDS
                        ]
                    ),
                )
            )
        ),
    )


def codec_fields(e):
    """The codec's fields: (name, type)."""
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    return [
        ("model", _tm(e, "model", "type")),
        ("options", e.v("options_t")),
        ("target", e.mb.builtin("types", "object")),
        ("types", type_map_t),
        ("partials", type_map_t),
        ("writers", value_map_t),
        ("readers", value_map_t),
        *[(name, e.mb.eval_type()) for name in CODEC_TYPES],
    ]


def _codec_obj(e, top):
    top.append(e.let("codec", e.def_object(e.v("d"), "model-json codec")))
    top.append(e.object_impl(e.v("codec"), e.rec(*[p(n, t_) for n, t_ in codec_fields(e)])))
    _getters(
        e,
        top,
        "codec",
        [("model", _tm(e, "model", "type")), ("options", e.v("options_t")), ("target", e.mb.builtin("types", "object"))]
        + [(name, e.mb.eval_type()) for name in CODEC_TYPES],
    )

    def lookup_in(map_name, what):
        return gen.map_lookup(
            e, _in(e, map_name), e.call_m0(e.v("arg"), "id"), _panic(e, e.s(what + " is not of this codec's model"))
        )

    for name, map_name, ret in [
        ("writer", "writers", e.mb.eval_value()),
        ("reader", "readers", e.mb.eval_value()),
        ("type", "types", e.mb.eval_type()),
        ("partial", "partials", e.mb.eval_type()),
    ]:
        _method(e, top, "codec", name, _tm(e, "handle", "type"), ret, lookup_in(map_name, "the type"))


def _write_read(e, top):
    """`write((codec, handle, value))` and `read((codec, handle, text))`."""
    cf_impl(
        e,
        top,
        "write",
        body(
            e,
            *_args(e, "model_json.write", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("v", None)]),
            _callee(e, "fn", e.call_m(e.v("codec"), "writer", e.v("h"))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__w",
                        e.seq(
                            e.let("__wr", _op(e, "writer_new")),
                            e.call(graft(e, e.v("fn")), e.tup(e.v("__wr"), graft(e, e.v("v")))),
                            e.mb.return_to("__w", e.call_m(e.v("__wr"), "text", e.tup())),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "read",
        body(
            e,
            *_args(e, "model_json.read", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("text", None)]),
            _callee(e, "fn", e.call_m(e.v("codec"), "reader", e.v("h"))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__r",
                        e.seq(
                            e.let("__p", _op(e, "parser_of", graft(e, e.v("text")))),
                            e.let("__ev", _next(e, e.v("__p"))),
                            e.let("__v", e.call(graft(e, e.v("fn")), e.tup(e.v("__p"), e.v("__ev")))),
                            _gen(e, "gen_expect_end", e.v("__p")),
                            e.mb.return_to("__r", e.v("__v")),
                        ),
                    ),
                ),
            ),
        ),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _options(e, top)
    _codec_obj(e, top)
    _cf_decl(e, top)
    _gen_write(e, top)
    _gen_write_variant(e, top)
    _gen_write_ref(e, top)
    _gen_read(e, top)
    _gen_read_key(e, top)
    _gen_assemble(e, top)
    _variant_chain(e, top, "gen_read_tag", False)
    _variant_chain(e, top, "gen_read_tagged", True)
    _gen_read_variant(e, top)
    _gen_read_ref(e, top)
    _gen_skip(e, top)
    _write_read(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("codec", e.rec(p("type", t(e, "codec")), p("new", e.fld(e.v("codec"), "new")))),
                p("options_type", e.v("options_t")),
                p("options", e.v("options")),
                p("defaults", e.v("defaults")),
                p("gen_write", e.fld(e.v("gen_write_b"), "func")),
                p("gen_read", e.fld(e.v("gen_read_b"), "func")),
                p("write", e.fld(e.v("write_b"), "func")),
                p("read", e.fld(e.v("read_b"), "func")),
            )
        )
    )
    return top
