"""model_json.atz: the target-neutral core of model_json, JSON serializers and deserializers generated from a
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
`writers` and `readers` (function values: `writer_function((writer, value))` and `reader_function((parser,
first_event))`, both throwing), the target's `error_type` (a record type of `code` and `detail` strings), `int_type`
(the int a parser's error event carries) and `string_type` (its string). Every constant function here takes the codec,
then the layer's ops (a constant record of its functions by name: a generated body lowers the layer's record in), then
its own arguments. A writer is a value with the methods `null()`, `bool(b)`, `object_begin()`, `object_end()`,
`array_begin()`, `array_end()` and `text()`; a parser one
with `next()`, yielding the events of json.atz by its variant names. The ops, each called with one tuple:
- functions over dynamic values (as the ops record's fields: callable once lowered into generated code): `key((writer,
  text))`, `string((writer, text))`, `number((writer, text))` (a writer piece over a string's text), `text(payload)` (a
  string, key or number event's payload as a string), `concatenate((a, b))` (strings joined), `int_text(n)` (an
  `int_type` as decimal text);
- constant functions over `(codec, target, ...)`, composing code: `number_text(ref, value)` (a number of the int or
  float ref as JSON number text), `parse_number(ref, text)` (number text as a value of the ref, throwing `type` or
  `range`), `list_new(ref)` (an empty list of the list ref, which has `push` and is iterated by `foreach`),
  `bytes_new()`, `bytes_finish(bytes)` (bytes from what was pushed onto `bytes_new`'s value: ints 0..255 as
  `parse_number` makes them for the 8-bit unsigned ref) and `bytes_items(value)` (the bytes as an iterable of such
  ints), `map_new(ref)`, `map_put(ref, map, key, value)`, `map_each(ref, map)` (an iterable of the entries),
  `map_key(ref, entry)`, `map_value(ref, entry)`, `some(ref, value)` and `none(ref)` (an option of the ref's type),
  `variant(variant, payload)` (a union value), `writer_new()` and `parser_of(text)` (a parser over a string),
  `throw(error_value)` (the code throwing the error value: it ends control).

`write((codec, ops, handle, value))` -> string and `read((codec, ops, handle, text))` -> value serialize a value of a
declared type to compact JSON text and parse one back (`codec`, `ops` and `handle` constants: lowered into the
caller's code); a layer offers them without the ops.
"""

import functools

from ..source_builder import entry
from ..target_builder import (
    argument,
    code_value_type,
    fail_eresult,
    fail_return,
    module_function,
    module_function_call,
    string_type,
    unwrap_or,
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
    ok_code_value,
    record_target,
    return_method,
    set_function,
    staged_in,
    object_type,
    unwrap_code_value_method,
    unwrap_method,
    variant_is,
    wrapper_data,
    xx,
)
from ..json import json
from . import gen, themodel
from .gen import constant_function_implementation

FILE = "model_json.atz"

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

# The ops a layer gives: dynamic functions, and constant functions over (codec, target, ...).
DYNAMIC_OPERATORS = ["key", "string", "number", "text", "concatenate", "int_text"]
CONSTANT_OPERATORS = {
    "number_text": ["ref", "value"],
    "parse_number": ["ref", "text"],
    "list_new": ["ref"],
    "bytes_new": [],
    "bytes_finish": ["bytes"],
    "bytes_items": ["value"],
    "map_new": ["ref"],
    "map_put": ["ref", "map", "key", "value"],
    "map_each": ["ref", "map"],
    "map_key": ["ref", "entry"],
    "map_value": ["ref", "entry"],
    "some": ["ref", "value"],
    "none": ["ref"],
    "variant": ["variant_handle", "payload"],
    "writer_new": [],
    "parser_of": ["text"],
    "throw": ["error_value"],
}
# The constant ops' arguments that are model pieces (constants, by their themodel kind); the rest are code values.
OPERATOR_PIECES = {"ref": "ref", "variant_handle": "variant"}

# The codec's type fields.
CODEC_TYPES = ["error_type", "int_type", "string_type"]


def _in(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _themodel(builder, *path):
    return builder.field(builder.use("themodel"), *path)


def _up(builder, expr):
    """A module binding reached from a snippet."""
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def _lower_use(builder, name):
    """A host binding of the constant function's body, lowered into a snippet."""
    return builder.lower(builder.use(name))


def _string_type(builder):
    return builder.module_builder.types_string()


def _method(builder, out, object_name, name, argument_type, return_type, body_):
    return_option_type = (
        builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
    )
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            return_option_type,
            builder.module_builder.option_none_type(),
            builder.stage(body_),
        )
    )


def _function(builder, out, name, argument_type, return_type, body_):
    set_function(builder, out, "model_json", name, argument_type, return_type, body_)


# The constant functions, declared together before any body (a body captures the bindings it lowers when it is
# defined, so every function another body calls must exist by then).
CONSTANT_FUNCTIONS = [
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


def _declare_constant_functions(builder, out):
    for name in CONSTANT_FUNCTIONS:
        out.append(
            builder.let(
                name + "_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string("model_json." + name)),
            )
        )


def _getters(builder, out, object_name, fields):
    for name, type_ in fields:
        _method(
            builder,
            out,
            object_name,
            name,
            builder.tuple(),
            type_,
            builder.sequence(builder.return_(_in(builder, name))),
        )


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("model_json: "), *parts))


# --- generated code pieces (expressions inside snippets, SNIPPET levels below the module) ---


def _target_string(builder, text):
    """A constant string as the target's string."""
    return builder.module_builder.as_(builder.string(text), _lower_use(builder, "string_type"))


def _operator(builder, name, *args):
    """A call of the layer's op `name` from generated code: a dynamic op over `args`, a constant op over the codec,
    the target and `args` (its code spliced where the call is)."""
    function = graft(builder, builder.use("operator_" + name))
    if name in DYNAMIC_OPERATORS:
        return builder.call(function, args[0] if len(args) == 1 else builder.tuple(*args))
    return builder.call(
        function, builder.tuple(_lower_use(builder, "codec"), _lower_use(builder, "target_graph"), *args)
    )


def _detail(builder, *parts):
    """A message from `parts` (Python strings, or string expressions of the target) joined by the `concatenate` op."""
    parts = [_target_string(builder, part) if isinstance(part, str) else part for part in parts]
    out = parts[0]
    for part in parts[1:]:
        out = _operator(builder, "concatenate", out, part)
    return out


def _throw(builder, code, *detail):
    """Throws the error type from generated code (the `throw` op: code that ends control); `code` a Python string,
    `detail` the message's parts."""
    return _operator(
        builder,
        "throw",
        builder.module_builder.as_(
            builder.record(entry("code", _target_string(builder, code)), entry("detail", _detail(builder, *detail))),
            _lower_use(builder, "error_type"),
        ),
    )


def _constant_call(builder, name, *args):
    """A call of this module's constant function `name` from generated code over the codec, the ops and `args`: its
    code is spliced where the call is."""
    return builder.call(
        _up(builder, builder.field(builder.use(name + "_definition"), "func")),
        builder.tuple(_lower_use(builder, "codec"), graft(builder, builder.use("ops")), *args),
    )


def _writer_method(builder, writer, method, *args):
    """A call of the writer method `method` on the grafted writer code value `writer`."""
    return builder.call_method(graft(builder, writer), method, args[0] if len(args) == 1 else builder.tuple(*args))


def _bad_json(builder, code_expr):
    return _throw(builder, "json", "malformed JSON (", _operator(builder, "int_text", code_expr), ")")


def _expect(builder, event_expr, variant, what):
    """Statement: the event `event_expr` is the structural event `variant`, else an error."""
    return builder.match_of(
        event_expr,
        "__other",
        _throw(builder, "type", "expected " + what),
        entry(variant, builder.sequence()),
        entry("error", _bad_json(builder, builder.use("__other"))),
    )


def _false(builder):
    return builder.lower(builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()))


def _true(builder):
    return builder.lower(builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()))


# --- the host side of the constant functions ---


def _code_values_type(builder):
    return builder.list_type(code_value_type(builder))


def _code_values_result(builder):
    return builder.call(builder.module_builder.types_eresult(), _code_values_type(builder))


def _object_type(builder, kind):
    """The host type of a constant function's object argument of `kind` (`_object_specification`): the codec, or a
    themodel.atz object (`handle`, `variant`, `ref`)."""
    return object_type(builder, "codec") if kind == "codec" else _themodel(builder, kind, "type")


OPERATORS = DYNAMIC_OPERATORS + list(CONSTANT_OPERATORS)


def _operators_of(builder):
    """The module function `operators_of{xx, loc, ops}`: the code values of the fields `OPERATORS` of the layer's ops
    record `ops`, in order (every field is taken before a failure leaves)."""

    def function_body():
        out = []
        json.take_fields(
            builder,
            out,
            argument(builder, "ops"),
            OPERATORS,
            "operator_",
            fail_eresult(builder, _code_values_type(builder), loc(builder)),
        )
        return body(
            builder,
            *out,
            return_method(
                builder,
                builder.eresult_ok(
                    _code_values_type(builder),
                    builder.list_new(
                        code_value_type(builder), *[builder.use("operator_" + name) for name in OPERATORS]
                    ),
                ),
            ),
        )

    return module_function(
        builder,
        "operators_of",
        [*gen.context_fields(builder), ("ops", functools.partial(code_value_type, builder))],
        functools.partial(_code_values_result, builder),
        function_body,
    )


def _arguments(builder, label, specs):
    """Host statements binding the constant function's tuple argument (`arguments_tuple`): `specs` are (name, spec)
    pairs, a spec `None` taking the code value as it is (a dynamic value), else a `const_arg` spec. A `codec` first
    (`codec_of`) is followed by the layer's ops record (every constant function's second argument): it binds
    `target_graph` (the layer's graph) and the codec's types, and every op as `operator_<name>` (`operators_of`), for
    the snippets."""
    if specs[0][0] == "codec":
        specs = [specs[0], ("ops", None), *specs[1:]]
    context = [entry("xx", xx(builder)), entry("loc", loc(builder))]
    out = [gen.arguments_of(builder, label + ": the argument has another shape", len(specs))]
    for i, (name, spec) in enumerate(specs):
        code_value = builder.call_method(builder.use("__tuple"), "get", builder.int_of(i))
        if spec is None:
            out.append(builder.let(name, code_value))
        elif spec[0] == "model_object":
            out.append(
                gen.argument_let(
                    builder, label, name, name, "object", code_value, lambda kind=spec[1]: _object_type(builder, kind)
                )
            )
        else:
            out += const_argument(builder, label, code_value, spec, name, name)
        if name == "codec":
            out.append(builder.let("target_graph", builder.call_method_no_argument(builder.use("codec"), "target")))
            for type_name in CODEC_TYPES:
                out.append(builder.let(type_name, builder.call_method_no_argument(builder.use("codec"), type_name)))
        if name == "ops":
            # the ops, code values of the record's fields (constants: grafted where they are called)
            out.append(
                builder.let(
                    "__operators",
                    unwrap_or(
                        builder,
                        module_function_call(
                            builder, _operators_of(builder), *context, entry("ops", builder.use("ops"))
                        ),
                        fail_return(builder),
                    ),
                )
            )
            out += [
                builder.let(
                    "operator_" + operator, builder.call_method(builder.use("__operators"), "get", builder.int_of(j))
                )
                for j, operator in enumerate(OPERATORS)
            ]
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


def _codec_specification(builder):
    """The codec argument's spec, an `_arguments` spec of its own: the constant object (`object_of_<name>`)."""
    return ("model_object", "codec")


def _themodel_specification(builder, kind):
    return ("model_object", kind)


def _sequence_codes(builder, list_expr):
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


def _push_code(builder, list_name, code_value):
    return builder.push(builder.use(list_name), code_value_code(builder, code_value))


def _option(builder, name):
    return builder.field(builder.call_method_no_argument(builder.use("codec"), "options"), name)


def _return_code(builder, code_value):
    return return_method(builder, ok_code_value(builder, code_value))


def _write_ref(builder, ref_bind, writer, value, nested=False):
    """Generated code writing `value` of the ref bound as `ref_bind` through `writer` (grafted or a snippet binding)."""
    return _constant_call(
        builder,
        "gen_write_ref",
        _lower_use(builder, ref_bind),
        writer,
        value,
        _true(builder) if nested else _false(builder),
    )


# --- writing ---


def _generate_write(builder, top):
    """`gen_write((codec, handle, writer, value))`: the code writing the declared type's value `value` through
    `writer`."""
    constant_function_implementation(
        builder,
        top,
        "gen_write",
        body(
            builder,
            *_arguments(
                builder,
                "gen_write",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("writer", None),
                    ("value", None),
                ],
            ),
            builder.let("codes", builder.list_new(code_type(builder))),
            builder.match_of(
                builder.call_method_no_argument(builder.use("handle"), "kind"),
                "__k",
                None,
                entry("struct", builder.sequence(*_write_struct(builder))),
                entry("union", builder.sequence(*_write_union(builder))),
                entry(
                    "undefined",
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.use("handle"), "name"),
                        builder.string(" is not defined"),
                    ),
                ),
            ),
            _return_code(builder, _sequence_codes(builder, builder.use("codes"))),
        ),
    )


def _write_struct(builder):
    """Host statements pushing the struct's field writes onto `codes`."""
    field_value = staged_in(
        builder, builder.module_builder.field(graft(builder, builder.use("value")), _lower_use(builder, "field_name"))
    )
    plain = builder.sequence(
        _push_code(
            builder,
            "codes",
            staged_in(
                builder,
                _operator(
                    builder,
                    "key",
                    graft(builder, builder.use("writer")),
                    _target_string_lower_use(builder, "field_name"),
                ),
            ),
        ),
        _push_code(
            builder,
            "codes",
            staged_in(
                builder,
                _write_ref(
                    builder,
                    "field_ref",
                    graft(builder, builder.use("writer")),
                    graft(builder, builder.use("field_value")),
                ),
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
                graft(builder, builder.use("field_value")),
                "__payload",
                None,
                entry(
                    "some",
                    builder.sequence(
                        _operator(
                            builder,
                            "key",
                            graft(builder, builder.use("writer")),
                            _target_string_lower_use(builder, "field_name"),
                        ),
                        _write_ref(
                            builder,
                            "element",
                            graft(builder, builder.use("writer")),
                            builder.use("__payload"),
                            nested=True,
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
    )
    return [
        _push_code(
            builder,
            "codes",
            staged_in(builder, _writer_method(builder, builder.use("writer"), "object_begin", builder.tuple())),
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("handle"), "fields"),
            "field",
            builder.sequence(
                builder.let("field_name", builder.call_method_no_argument(builder.use("field"), "name")),
                builder.let("field_ref", builder.call_method_no_argument(builder.use("field"), "type")),
                builder.let("field_value", field_value),
                builder.match_of(
                    builder.call_method_no_argument(builder.use("field_ref"), "view"),
                    "__view",
                    plain,
                    entry(
                        "option",
                        builder.if_else(
                            _option(builder, "omit_none"),
                            builder.sequence(
                                builder.let("element", builder.field(builder.use("__view"), "element")), omitted
                            ),
                            plain,
                        ),
                    ),
                ),
            ),
        ),
        _push_code(
            builder,
            "codes",
            staged_in(builder, _writer_method(builder, builder.use("writer"), "object_end", builder.tuple())),
        ),
    ]


def _target_string_lower_use(builder, name):
    """The host string bound as `name`, lowered into a snippet as the target's string."""
    return builder.module_builder.as_(_lower_use(builder, name), _lower_use(builder, "string_type"))


def _write_union(builder):
    """Host statements pushing the union's write onto `codes`: a chain of matches, one variant each, the last
    falling through to nothing (every variant is matched before)."""
    arm = _constant_call(
        builder,
        "gen_write_variant",
        _lower_use(builder, "variant_handle"),
        graft(builder, builder.use("writer")),
        builder.use("__payload"),
    )
    return [
        builder.let(
            "rest", builder.list_new(builder.module_builder.types_code_value(), staged_in(builder, builder.sequence()))
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("handle"), "variants"),
            "variant_handle",
            builder.sequence(
                builder.let("variant_name", builder.call_method_no_argument(builder.use("variant_handle"), "name")),
                builder.call_method(
                    builder.use("rest"),
                    "set",
                    builder.tuple(
                        builder.int_of(0),
                        staged_in(
                            builder,
                            builder.module_builder.match_of(
                                graft(builder, builder.use("value")),
                                builder.string("__payload"),
                                [(_lower_use(builder, "variant_name"), arm)],
                                graft(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _push_code(builder, "codes", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
    ]


def _generate_write_variant(builder, top):
    """`gen_write_variant((codec, variant, writer, payload))`: the code writing one variant with its payload `payload`
    (the unit for a variant without one), by the union option."""
    writer = builder.use("writer")

    def payload_write():
        return _write_ref(builder, "payload_ref", graft(builder, writer), graft(builder, builder.use("payload")))

    tagged_payload = staged_in(
        builder,
        builder.sequence(
            _writer_method(builder, writer, "object_begin", builder.tuple()),
            _operator(builder, "key", graft(builder, writer), _target_string_lower_use(builder, "variant_name")),
            payload_write(),
            _writer_method(builder, writer, "object_end", builder.tuple()),
        ),
    )
    tagged_bare = staged_in(
        builder, _operator(builder, "string", graft(builder, writer), _target_string_lower_use(builder, "variant_name"))
    )

    def adjacent(*rest):
        return staged_in(
            builder,
            builder.sequence(
                _writer_method(builder, writer, "object_begin", builder.tuple()),
                _operator(builder, "key", graft(builder, writer), _target_string_lower_use(builder, "tag_key")),
                _operator(builder, "string", graft(builder, writer), _target_string_lower_use(builder, "variant_name")),
                *rest,
                _writer_method(builder, writer, "object_end", builder.tuple()),
            ),
        )

    adjacent_payload = adjacent(
        _operator(builder, "key", graft(builder, writer), _target_string_lower_use(builder, "value_key")),
        payload_write(),
    )
    adjacent_bare = adjacent()
    constant_function_implementation(
        builder,
        top,
        "gen_write_variant",
        body(
            builder,
            *_arguments(
                builder,
                "gen_write_variant",
                [
                    ("codec", _codec_specification(builder)),
                    ("variant_handle", _themodel_specification(builder, "variant")),
                    ("writer", None),
                    ("payload", None),
                ],
            ),
            builder.let("variant_name", builder.call_method_no_argument(builder.use("variant_handle"), "name")),
            builder.let("tag_key", _option(builder, "tag_key")),
            builder.let("value_key", _option(builder, "value_key")),
            builder.let("tagged", builder.equal(_option(builder, "union"), builder.string(UNION_TAGGED))),
            _return_code(
                builder,
                builder.match_of(
                    builder.call_method_no_argument(builder.use("variant_handle"), "payload"),
                    "payload_ref",
                    None,
                    entry("some", builder.if_else(builder.use("tagged"), tagged_payload, adjacent_payload)),
                    entry("none", builder.if_else(builder.use("tagged"), tagged_bare, adjacent_bare)),
                ),
            ),
        ),
    )


def _generate_write_ref(builder, top):
    """`gen_write_ref((codec, ref, writer, value, nested))`: the code writing a value of any ref; `nested`: the ref is
    an option directly inside an option (its JSON form is the `element` object)."""
    writer = builder.use("writer")
    value = graft(builder, builder.use("value"))

    def number(value, ref_bind="ref"):
        return _operator(
            builder,
            "number",
            graft(builder, writer),
            _operator(builder, "number_text", _lower_use(builder, ref_bind), value),
        )

    float_write = builder.sequence(
        builder.if_only(
            builder.module_builder.operator_ne(
                builder.module_builder.operator_sub(value, value), builder.module_builder.operator_sub(value, value)
            ),
            _throw(builder, "nan", "a float without a JSON form"),
        ),
        number(value),
    )
    bytes_write = builder.sequence(
        _writer_method(builder, writer, "array_begin", builder.tuple()),
        builder.foreach(_operator(builder, "bytes_items", value), "__byte", number(builder.use("__byte"), "u8")),
        _writer_method(builder, writer, "array_end", builder.tuple()),
    )
    list_write = builder.sequence(
        _writer_method(builder, writer, "array_begin", builder.tuple()),
        builder.foreach(
            value, "__other", _write_ref(builder, "element", graft(builder, writer), builder.use("__other"))
        ),
        _writer_method(builder, writer, "array_end", builder.tuple()),
    )

    def map_write(key_write):
        return builder.sequence(
            _writer_method(builder, writer, "object_begin", builder.tuple()),
            builder.foreach(
                _operator(builder, "map_each", _lower_use(builder, "ref"), value),
                "__entry",
                builder.sequence(
                    key_write,
                    _write_ref(
                        builder,
                        "value_ref",
                        graft(builder, writer),
                        _operator(builder, "map_value", _lower_use(builder, "ref"), builder.use("__entry")),
                    ),
                ),
            ),
            _writer_method(builder, writer, "object_end", builder.tuple()),
        )

    entry_key = _operator(builder, "map_key", _lower_use(builder, "ref"), builder.use("__entry"))
    string_key = _operator(builder, "key", graft(builder, writer), entry_key)
    other_key = builder.sequence(
        builder.let("__key_writer", _operator(builder, "writer_new")),
        _write_ref(builder, "key_ref", builder.use("__key_writer"), entry_key),
        _operator(
            builder,
            "key",
            graft(builder, writer),
            builder.call_method(builder.use("__key_writer"), "text", builder.tuple()),
        ),
    )

    def option_write():
        return builder.match_of(
            value,
            "__payload",
            None,
            entry(
                "some", _write_ref(builder, "element", graft(builder, writer), builder.use("__payload"), nested=True)
            ),
            entry("none", _writer_method(builder, writer, "null", builder.tuple())),
        )

    nested_option_write = builder.sequence(
        _writer_method(builder, writer, "object_begin", builder.tuple()),
        _operator(builder, "key", graft(builder, writer), _target_string(builder, "element")),
        option_write(),
        _writer_method(builder, writer, "object_end", builder.tuple()),
    )
    named_write = builder.call(graft(builder, builder.use("fn")), builder.tuple(graft(builder, writer), value))

    def code(expr):
        return _return_code(builder, staged_in(builder, expr))

    constant_function_implementation(
        builder,
        top,
        "gen_write_ref",
        body(
            builder,
            *_arguments(
                builder,
                "gen_write_ref",
                [
                    ("codec", _codec_specification(builder)),
                    ("ref", _themodel_specification(builder, "ref")),
                    ("writer", None),
                    ("value", None),
                    ("nested", "bool"),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__view",
                None,
                entry("bool", code(_writer_method(builder, writer, "bool", value))),
                entry("int", code(number(value))),
                entry("float", code(float_write)),
                entry("string", code(_operator(builder, "string", graft(builder, writer), value))),
                entry("bytes", builder.sequence(*_u8_ref(builder), code(bytes_write))),
                entry(
                    "list",
                    builder.sequence(
                        builder.let("element", builder.field(builder.use("__view"), "element")), code(list_write)
                    ),
                ),
                entry(
                    "map",
                    builder.sequence(
                        builder.let("key_ref", builder.field(builder.use("__view"), "key")),
                        builder.let("value_ref", builder.field(builder.use("__view"), "value")),
                        builder.if_else(
                            variant_is(
                                builder, builder.call_method_no_argument(builder.use("key_ref"), "view"), "string"
                            ),
                            code(map_write(string_key)),
                            code(map_write(other_key)),
                        ),
                    ),
                ),
                entry(
                    "option",
                    builder.sequence(
                        builder.let("element", builder.field(builder.use("__view"), "element")),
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
                                builder.use("codec"), "writer", builder.field(builder.use("__view"), "handle")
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
                builder.lower(_themodel(builder, "ref", "int")),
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


def _generate_read(builder, top):
    """`gen_read((codec, handle, parser, event))`: the code value of the declared type's value read from `parser`,
    `event` its first event."""
    constant_function_implementation(
        builder,
        top,
        "gen_read",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("parser", None),
                    ("event", None),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("handle"), "kind"),
                "__k",
                None,
                entry("struct", builder.sequence(*_read_struct(builder))),
                entry("union", builder.sequence(*_read_union(builder))),
                entry(
                    "undefined",
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.use("handle"), "name"),
                        builder.string(" is not defined"),
                    ),
                ),
            ),
        ),
    )


def _next(builder, parser):
    return builder.call_method(parser, "next", builder.tuple())


def _read_struct(builder):
    """Host statements returning the struct read: its partial made with every field none, the keys read into it
    by `gen_read_key`, the struct assembled by `gen_assemble`."""
    parser = graft(builder, builder.use("parser"))
    return [
        builder.let("partial_type", builder.call_method(builder.use("codec"), "partial", builder.use("handle"))),
        builder.let(
            "absent_fields",
            builder.map_new(
                builder.module_builder.types_constkey(),
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
            ),
        ),
        builder.foreach(
            builder.call_method_no_argument(builder.use("handle"), "fields"),
            "field",
            builder.sequence(
                builder.let("field_ref", builder.call_method_no_argument(builder.use("field"), "type")),
                builder.call_method(
                    builder.use("absent_fields"),
                    "put",
                    builder.tuple(
                        builder.module_builder.as_(
                            builder.call_method_no_argument(builder.use("field"), "name"),
                            builder.module_builder.types_constkey(),
                        ),
                        builder.eresult_ok(
                            builder.module_builder.types_code_value(),
                            staged_in(builder, _operator(builder, "none", _lower_use(builder, "field_ref"))),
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
                    builder.use("partial_type"),
                    record_target(builder, builder.use("absent_fields")),
                ),
            ),
        ),
        _return_code(
            builder,
            staged_in(
                builder,
                builder.match_of(
                    graft(builder, builder.use("event")),
                    "__other",
                    _throw(builder, "type", "expected an object"),
                    entry(
                        "object_begin",
                        builder.module_builder.labeled(
                            "__record",
                            builder.sequence(
                                builder.let("__part", graft(builder, builder.use("partial"))),
                                builder.module_builder.labeled(
                                    "__keys",
                                    builder.module_builder.loop(
                                        builder.sequence(
                                            builder.let("__event_2", _next(builder, parser)),
                                            builder.match_of(
                                                builder.use("__event_2"),
                                                "__key_event",
                                                _throw(builder, "type", "expected a key"),
                                                entry(
                                                    "key",
                                                    _constant_call(
                                                        builder,
                                                        "gen_read_key",
                                                        _lower_use(builder, "handle"),
                                                        parser,
                                                        builder.use("__part"),
                                                        builder.use("__key_event"),
                                                    ),
                                                ),
                                                entry("object_end", builder.module_builder.return_label("__keys")),
                                                entry("error", _bad_json(builder, builder.use("__key_event"))),
                                            ),
                                        )
                                    ),
                                ),
                                builder.module_builder.return_to(
                                    "__record",
                                    _constant_call(
                                        builder, "gen_assemble", _lower_use(builder, "handle"), builder.use("__part")
                                    ),
                                ),
                            ),
                        ),
                    ),
                    entry("error", _bad_json(builder, builder.use("__other"))),
                ),
            ),
        ),
    ]


def _generate_read_key(builder, top):
    """`gen_read_key((codec, handle, parser, part, key_text))`: the code taking the value of the key `key_text` (its
    payload) into the partial `part`: the key's text bound, then `gen_read_key_chain((codec, handle, parser, part,
    key))` over it, a chain over the fields, the unknown key rejected or skipped."""
    constant_function_implementation(
        builder,
        top,
        "gen_read_key",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read_key",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("parser", None),
                    ("part", None),
                    ("key_text", None),
                ],
            ),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.sequence(
                        builder.let("__k", _operator(builder, "text", graft(builder, builder.use("key_text")))),
                        _constant_call(
                            builder,
                            "gen_read_key_chain",
                            _lower_use(builder, "handle"),
                            graft(builder, builder.use("parser")),
                            graft(builder, builder.use("part")),
                            builder.use("__k"),
                        ),
                    ),
                ),
            ),
        ),
    )
    parser = graft(builder, builder.use("parser"))
    unknown_reject = _throw(builder, "unknown", "unknown key ", graft(builder, builder.use("key")))
    unknown_ignore = builder.sequence(
        builder.let("__event_2", _next(builder, parser)),
        _constant_call(builder, "gen_skip", parser, builder.use("__event_2")),
    )
    set_field = builder.sequence(
        builder.let("__event_2", _next(builder, parser)),
        builder.module_builder.set(
            builder.module_builder.field(graft(builder, builder.use("part")), _lower_use(builder, "field_name")),
            _operator(
                builder,
                "some",
                _lower_use(builder, "field_ref"),
                _constant_call(
                    builder,
                    "gen_read_ref",
                    _lower_use(builder, "field_ref"),
                    parser,
                    builder.use("__event_2"),
                    _false(builder),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_read_key_chain",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read_key_chain",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("parser", None),
                    ("part", None),
                    ("key", None),
                ],
            ),
            builder.let("reject", builder.equal(_option(builder, "unknown_keys"), builder.string(UNKNOWN_REJECT))),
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
                builder.call_method_no_argument(builder.use("handle"), "fields"),
                "field",
                builder.sequence(
                    builder.let("field_name", builder.call_method_no_argument(builder.use("field"), "name")),
                    builder.let("field_ref", builder.call_method_no_argument(builder.use("field"), "type")),
                    builder.call_method(
                        builder.use("rest"),
                        "set",
                        builder.tuple(
                            builder.int_of(0),
                            staged_in(
                                builder,
                                builder.if_else(
                                    builder.equal(
                                        graft(builder, builder.use("key")),
                                        _target_string_lower_use(builder, "field_name"),
                                    ),
                                    set_field,
                                    graft(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            _return_code(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        ),
    )


def _generate_assemble(builder, top):
    """`gen_assemble((codec, handle, part))`: the code value of the struct made from its partial: a field left
    none is an error, unless its type is an option (then none)."""
    field = builder.module_builder.field(graft(builder, builder.use("part")), _lower_use(builder, "field_name"))
    required = builder.match_of(
        field,
        "__payload",
        None,
        entry("some", builder.use("__payload")),
        entry("none", _throw(builder, "missing", "missing field ", _target_string_lower_use(builder, "field_name"))),
    )
    optional = builder.match_of(
        field,
        "__payload",
        None,
        entry("some", builder.use("__payload")),
        entry("none", _operator(builder, "none", _lower_use(builder, "element"))),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_assemble",
        body(
            builder,
            *_arguments(
                builder,
                "gen_assemble",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("part", None),
                ],
            ),
            builder.let(
                "fields",
                builder.map_new(
                    builder.module_builder.types_constkey(),
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            builder.foreach(
                builder.call_method_no_argument(builder.use("handle"), "fields"),
                "field",
                builder.sequence(
                    builder.let("field_name", builder.call_method_no_argument(builder.use("field"), "name")),
                    builder.let(
                        "field_value",
                        builder.match_of(
                            builder.call_method_no_argument(
                                builder.call_method_no_argument(builder.use("field"), "type"), "view"
                            ),
                            "__view",
                            staged_in(builder, required),
                            entry(
                                "option",
                                builder.module_builder.labeled(
                                    "__option",
                                    builder.sequence(
                                        builder.let("element", builder.field(builder.use("__view"), "element")),
                                        builder.module_builder.return_to("__option", staged_in(builder, optional)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("fields"),
                        "put",
                        builder.tuple(
                            builder.module_builder.as_(
                                builder.use("field_name"), builder.module_builder.types_constkey()
                            ),
                            builder.eresult_ok(builder.module_builder.types_code_value(), builder.use("field_value")),
                        ),
                    ),
                ),
            ),
            _return_code(
                builder,
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.call_method(builder.use("codec"), "type", builder.use("handle")),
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
    parser = graft(builder, builder.use("parser"))

    def by_name(name_expr):
        return _constant_call(builder, "gen_read_tag", _lower_use(builder, "handle"), name_expr)

    def by_name_payload(name_expr, event_expr):
        return _constant_call(builder, "gen_read_tagged", _lower_use(builder, "handle"), parser, name_expr, event_expr)

    expect_end = _expect(builder, _next(builder, parser), "object_end", "the end of the object")

    def text(payload):
        return _operator(builder, "text", payload)

    tagged = builder.match_of(
        graft(builder, builder.use("event")),
        "__other",
        _throw(builder, "type", "expected a variant"),
        entry(
            "string",
            builder.module_builder.labeled(
                "__by_name",
                builder.sequence(
                    builder.let("__name", text(builder.use("__other"))),
                    builder.module_builder.return_to("__by_name", by_name(builder.use("__name"))),
                ),
            ),
        ),
        entry(
            "object_begin",
            builder.module_builder.labeled(
                "__union",
                builder.sequence(
                    builder.let("__event_2", _next(builder, parser)),
                    builder.match_of(
                        builder.use("__event_2"),
                        "__key_event",
                        _throw(builder, "type", "expected a variant key"),
                        entry(
                            "key",
                            builder.sequence(
                                builder.let("__name", text(builder.use("__key_event"))),
                                builder.let("__event_3", _next(builder, parser)),
                                builder.let(
                                    "__variant_value", by_name_payload(builder.use("__name"), builder.use("__event_3"))
                                ),
                                expect_end,
                                builder.module_builder.return_to("__union", builder.use("__variant_value")),
                            ),
                        ),
                        entry("error", _bad_json(builder, builder.use("__key_event"))),
                    ),
                ),
            ),
        ),
        entry("error", _bad_json(builder, builder.use("__other"))),
    )
    # adjacent: `{tag_key: "name"}` then either the end (no payload) or `value_key: payload` then the end
    adjacent = builder.match_of(
        graft(builder, builder.use("event")),
        "__other",
        _throw(builder, "type", "expected a variant object"),
        entry(
            "object_begin",
            builder.module_builder.labeled(
                "__union",
                builder.sequence(
                    builder.let("__event_2", _next(builder, parser)),
                    builder.match_of(
                        builder.use("__event_2"),
                        "__key_event",
                        _throw(builder, "type", "expected the tag key"),
                        entry(
                            "key",
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(
                                        builder.equal(
                                            text(builder.use("__key_event")),
                                            _target_string_lower_use(builder, "tag_key"),
                                        )
                                    ),
                                    _throw(builder, "type", "expected the tag key first"),
                                ),
                                builder.let("__event_3", _next(builder, parser)),
                                builder.let(
                                    "__name",
                                    builder.match_of(
                                        builder.use("__event_3"),
                                        "__number_event",
                                        _throw(builder, "type", "expected the variant name"),
                                        entry("string", text(builder.use("__number_event"))),
                                        entry("error", _bad_json(builder, builder.use("__number_event"))),
                                    ),
                                ),
                                builder.let("__event_4", _next(builder, parser)),
                                builder.match_of(
                                    builder.use("__event_4"),
                                    "__value_event",
                                    _throw(builder, "type", "expected the value key or the end of the object"),
                                    entry(
                                        "object_end",
                                        builder.module_builder.return_to("__union", by_name(builder.use("__name"))),
                                    ),
                                    entry(
                                        "key",
                                        builder.sequence(
                                            builder.if_only(
                                                builder.not_(
                                                    builder.equal(
                                                        text(builder.use("__value_event")),
                                                        _target_string_lower_use(builder, "value_key"),
                                                    )
                                                ),
                                                _throw(builder, "type", "expected the value key"),
                                            ),
                                            builder.let("__event_5", _next(builder, parser)),
                                            builder.let(
                                                "__variant_value",
                                                by_name_payload(builder.use("__name"), builder.use("__event_5")),
                                            ),
                                            expect_end,
                                            builder.module_builder.return_to("__union", builder.use("__variant_value")),
                                        ),
                                    ),
                                    entry("error", _bad_json(builder, builder.use("__value_event"))),
                                ),
                            ),
                        ),
                        entry("error", _bad_json(builder, builder.use("__key_event"))),
                    ),
                ),
            ),
        ),
        entry("error", _bad_json(builder, builder.use("__other"))),
    )
    return [
        builder.let("tag_key", _option(builder, "tag_key")),
        builder.let("value_key", _option(builder, "value_key")),
        builder.if_else(
            builder.equal(_option(builder, "union"), builder.string(UNION_TAGGED)),
            _return_code(builder, staged_in(builder, tagged)),
            _return_code(builder, staged_in(builder, adjacent)),
        ),
    ]


def _variant_chain(builder, top, name, with_payload):
    """The constant function `name` over (codec, handle, [p,] name_text[, ev]): a chain over the variants by name,
    each arm the variant's value (with its payload read from `parser` starting at `event` when `with_payload`), an
    unknown name an error."""
    specs = [("codec", _codec_specification(builder)), ("handle", _themodel_specification(builder, "handle"))]
    if with_payload:
        specs.append(("parser", None))
    specs.append(("name", None))
    if with_payload:
        specs.append(("event", None))
    if with_payload:
        arm = _constant_call(
            builder,
            "gen_read_variant",
            _lower_use(builder, "variant_handle"),
            graft(builder, builder.use("parser")),
            graft(builder, builder.use("event")),
        )
    else:
        arm = _constant_call(builder, "gen_read_variant_bare", _lower_use(builder, "variant_handle"))
    matches = builder.equal(graft(builder, builder.use("name")), _target_string_lower_use(builder, "variant_name"))
    constant_function_implementation(
        builder,
        top,
        name,
        body(
            builder,
            *_arguments(builder, name, specs),
            # the chain from its end: the last variant's level ends in the error itself (a grafted code value that
            # ends control has no value for the `if` to merge), the others fall through to the level made before
            builder.let("rest", builder.list_new(builder.module_builder.types_code_value())),
            builder.foreach(
                builder.call_method_no_argument(builder.use("handle"), "variants"),
                "variant_handle",
                builder.sequence(
                    builder.let("variant_name", builder.call_method_no_argument(builder.use("variant_handle"), "name")),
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
                    builder.call_method_no_argument(builder.use("handle"), "name"),
                    builder.string(" has no variants"),
                ),
            ),
            _return_code(builder, builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        ),
    )


def _variant_value(builder, payload):
    """Host statements returning the union value of the variant `variant_handle` over the payload code value
    `payload`."""
    return [
        builder.let("__payload", payload),
        _return_code(
            builder,
            staged_in(
                builder,
                _operator(
                    builder, "variant", _lower_use(builder, "variant_handle"), graft(builder, builder.use("__payload"))
                ),
            ),
        ),
    ]


def _generate_read_variant(builder, top):
    """`gen_read_variant((codec, variant, parser, event))`: the union value of the variant over its payload read from
    `parser` (a variant without a payload takes `null`), and `gen_read_variant_bare((codec, variant))`: the union value
    of a variant without a payload (a variant with one is an error here)."""
    with_payload = _variant_value(
        builder,
        staged_in(
            builder,
            _constant_call(
                builder,
                "gen_read_ref",
                _lower_use(builder, "payload_ref"),
                graft(builder, builder.use("parser")),
                graft(builder, builder.use("event")),
                _false(builder),
            ),
        ),
    )
    # a variant without a payload takes `null`: checked as a statement, the variant made over `()`
    bare = _return_code(
        builder,
        staged_in(
            builder,
            builder.module_builder.labeled(
                "__bare_variant",
                builder.sequence(
                    builder.match_of(
                        graft(builder, builder.use("event")),
                        "__other",
                        _throw(builder, "type", "expected null for a variant without a payload"),
                        entry("null", builder.sequence()),
                        entry("error", _bad_json(builder, builder.use("__other"))),
                    ),
                    builder.module_builder.return_to(
                        "__bare_variant",
                        _operator(builder, "variant", _lower_use(builder, "variant_handle"), builder.tuple()),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_read_variant",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read_variant",
                [
                    ("codec", _codec_specification(builder)),
                    ("variant_handle", _themodel_specification(builder, "variant")),
                    ("parser", None),
                    ("event", None),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("variant_handle"), "payload"),
                "payload_ref",
                None,
                entry("some", builder.sequence(*with_payload)),
                entry("none", bare),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_read_variant_bare",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read_variant_bare",
                [
                    ("codec", _codec_specification(builder)),
                    ("variant_handle", _themodel_specification(builder, "variant")),
                ],
            ),
            builder.let("variant_name", builder.call_method_no_argument(builder.use("variant_handle"), "name")),
            # a variant with a payload cannot be bare: the arm is the error itself (its code ends control)
            builder.match_of(
                builder.call_method_no_argument(builder.use("variant_handle"), "payload"),
                "payload_ref",
                None,
                entry(
                    "some",
                    _return_code(
                        builder,
                        staged_in(
                            builder,
                            _throw(
                                builder,
                                "type",
                                "variant ",
                                _target_string_lower_use(builder, "variant_name"),
                                " takes a payload",
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            _return_code(
                builder,
                staged_in(
                    builder, _operator(builder, "variant", _lower_use(builder, "variant_handle"), builder.tuple())
                ),
            ),
        ),
    )


def _generate_read_ref(builder, top):
    """`gen_read_ref((codec, ref, parser, event, nested))`: the code value of a value of any ref read from `parser`,
    `event` its first event."""
    parser = graft(builder, builder.use("parser"))
    event = graft(builder, builder.use("event"))

    def text(payload):
        return _operator(builder, "text", payload)

    def read_ref(ref_bind, event_expr, nested=False):
        return _constant_call(
            builder,
            "gen_read_ref",
            _lower_use(builder, ref_bind),
            parser,
            event_expr,
            _true(builder) if nested else _false(builder),
        )

    def scalar(variant, what, value_of):
        return builder.match_of(
            event,
            "__other",
            _throw(builder, "type", "expected " + what),
            entry(variant, value_of(builder.use("__other"))),
            entry("error", _bad_json(builder, builder.use("__other"))),
        )

    def array_loop(push_element):
        """`[...]`: `push_element(event_expr)` the statement taking one element."""
        return builder.module_builder.labeled(
            "__array",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let("__event_2", _next(builder, parser)),
                    builder.match_of(
                        builder.use("__event_2"),
                        "__other",
                        push_element(builder.use("__event_2")),
                        entry("array_end", builder.module_builder.return_label("__array")),
                        entry("error", _bad_json(builder, builder.use("__other"))),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                    ),
                )
            ),
        )

    number = scalar(
        "number",
        "a number",
        lambda payload: _operator(builder, "parse_number", _lower_use(builder, "ref"), text(payload)),
    )
    bytes_read = scalar(
        "array_begin",
        "an array of bytes",
        lambda _payload: builder.module_builder.labeled(
            "__value",
            builder.sequence(
                builder.let("__out", _operator(builder, "bytes_new")),
                array_loop(
                    lambda next_event: builder.match_of(
                        next_event,
                        "__number_event",
                        _throw(builder, "type", "expected a byte"),
                        entry(
                            "number",
                            builder.push(
                                builder.use("__out"),
                                _operator(
                                    builder,
                                    "parse_number",
                                    _lower_use(builder, "u8"),
                                    text(builder.use("__number_event")),
                                ),
                            ),
                        ),
                    )
                ),
                builder.module_builder.return_to("__value", _operator(builder, "bytes_finish", builder.use("__out"))),
            ),
        ),
    )
    list_read = scalar(
        "array_begin",
        "an array",
        lambda _payload: builder.module_builder.labeled(
            "__value",
            builder.sequence(
                builder.let("__out", _operator(builder, "list_new", _lower_use(builder, "ref"))),
                array_loop(lambda next_event: builder.push(builder.use("__out"), read_ref("element", next_event))),
                builder.module_builder.return_to("__value", builder.use("__out")),
            ),
        ),
    )

    # the map key from its text: a string key as it is, else the key value parsed from it as JSON
    def string_key(key):
        return key

    def other_key(key):
        return builder.module_builder.labeled(
            "__map_key",
            builder.sequence(
                builder.let("__key_parser", _operator(builder, "parser_of", key)),
                builder.let("__event_4", _next(builder, builder.use("__key_parser"))),
                builder.let(
                    "__key_value",
                    _constant_call(
                        builder,
                        "gen_read_ref",
                        _lower_use(builder, "key_ref"),
                        builder.use("__key_parser"),
                        builder.use("__event_4"),
                        _false(builder),
                    ),
                ),
                _constant_call(builder, "gen_expect_end", builder.use("__key_parser")),
                builder.module_builder.return_to("__map_key", builder.use("__key_value")),
            ),
        )

    def map_read(key_value):
        return scalar(
            "object_begin",
            "an object",
            lambda _payload: builder.module_builder.labeled(
                "__value",
                builder.sequence(
                    builder.let("__out", _operator(builder, "map_new", _lower_use(builder, "ref"))),
                    builder.module_builder.labeled(
                        "__object",
                        builder.module_builder.loop(
                            builder.sequence(
                                builder.let("__event_2", _next(builder, parser)),
                                builder.match_of(
                                    builder.use("__event_2"),
                                    "__key_event",
                                    _throw(builder, "type", "expected a key"),
                                    entry(
                                        "key",
                                        builder.sequence(
                                            builder.let("__k", text(builder.use("__key_event"))),
                                            builder.let("__event_3", _next(builder, parser)),
                                            builder.let("__map_value", read_ref("value_ref", builder.use("__event_3"))),
                                            _operator(
                                                builder,
                                                "map_put",
                                                _lower_use(builder, "ref"),
                                                builder.use("__out"),
                                                key_value(builder.use("__k")),
                                                builder.use("__map_value"),
                                            ),
                                        ),
                                    ),
                                    entry("object_end", builder.module_builder.return_label("__object")),
                                    entry("error", _bad_json(builder, builder.use("__key_event"))),
                                ),
                            )
                        ),
                    ),
                    builder.module_builder.return_to("__value", builder.use("__out")),
                ),
            ),
        )

    option_read = builder.match_of(
        event,
        "__other",
        _operator(builder, "some", _lower_use(builder, "element"), read_ref("element", event, True)),
        entry("null", _operator(builder, "none", _lower_use(builder, "element"))),
        entry("error", _bad_json(builder, builder.use("__other"))),
    )
    nested_option_read = scalar(
        "object_begin",
        "the element object of a nested option",
        lambda _payload: builder.module_builder.labeled(
            "__value",
            builder.sequence(
                builder.let("__event_2", _next(builder, parser)),
                builder.match_of(
                    builder.use("__event_2"),
                    "__key_event",
                    _throw(builder, "type", "expected the element key"),
                    entry(
                        "key",
                        builder.if_only(
                            builder.not_(
                                builder.equal(text(builder.use("__key_event")), _target_string(builder, "element"))
                            ),
                            _throw(builder, "type", "expected the element key"),
                        ),
                    ),
                    entry("error", _bad_json(builder, builder.use("__key_event"))),
                ),
                builder.let("__event_3", _next(builder, parser)),
                builder.let(
                    "__option_value",
                    builder.match_of(
                        builder.use("__event_3"),
                        "__other",
                        _operator(
                            builder,
                            "some",
                            _lower_use(builder, "element"),
                            read_ref("element", builder.use("__event_3"), True),
                        ),
                        entry("null", _operator(builder, "none", _lower_use(builder, "element"))),
                        entry("error", _bad_json(builder, builder.use("__other"))),
                    ),
                ),
                _expect(builder, _next(builder, parser), "object_end", "the end of the element object"),
                builder.module_builder.return_to("__value", builder.use("__option_value")),
            ),
        ),
    )
    named_read = builder.call(graft(builder, builder.use("fn")), builder.tuple(parser, event))

    def code(expr):
        return _return_code(builder, staged_in(builder, expr))

    constant_function_implementation(
        builder,
        top,
        "gen_read_ref",
        body(
            builder,
            *_arguments(
                builder,
                "gen_read_ref",
                [
                    ("codec", _codec_specification(builder)),
                    ("ref", _themodel_specification(builder, "ref")),
                    ("parser", None),
                    ("event", None),
                    ("nested", "bool"),
                ],
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__view",
                None,
                entry("bool", code(scalar("bool", "a boolean", lambda payload: payload))),
                entry("int", code(number)),
                entry("float", code(number)),
                entry("string", code(scalar("string", "a string", text))),
                entry("bytes", builder.sequence(*_u8_ref(builder), code(bytes_read))),
                entry(
                    "list",
                    builder.sequence(
                        builder.let("element", builder.field(builder.use("__view"), "element")), code(list_read)
                    ),
                ),
                entry(
                    "map",
                    builder.sequence(
                        builder.let("key_ref", builder.field(builder.use("__view"), "key")),
                        builder.let("value_ref", builder.field(builder.use("__view"), "value")),
                        builder.if_else(
                            variant_is(
                                builder, builder.call_method_no_argument(builder.use("key_ref"), "view"), "string"
                            ),
                            code(map_read(string_key)),
                            code(map_read(other_key)),
                        ),
                    ),
                ),
                entry(
                    "option",
                    builder.sequence(
                        builder.let("element", builder.field(builder.use("__view"), "element")),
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
                                builder.use("codec"), "reader", builder.field(builder.use("__view"), "handle")
                            ),
                        ),
                        code(named_read),
                    ),
                ),
            ),
        ),
    )


def _generate_skip(builder, top):
    """`gen_skip((codec, parser, event))`: the code skipping the value whose first event `event` was taken (a container
    to its end), and `gen_expect_end((codec, parser))`: the code requiring the document to be complete (the parser
    reports data after it as its error 4: `trailing` here)."""
    parser = graft(builder, builder.use("parser"))

    def int_literal(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "int_type"))

    deeper = builder.module_builder.set(
        builder.use("__depth"), builder.module_builder.operator_add(builder.use("__depth"), int_literal(1))
    )
    shallower = builder.sequence(
        builder.module_builder.set(
            builder.use("__depth"), builder.module_builder.operator_sub(builder.use("__depth"), int_literal(1))
        ),
        builder.if_only(
            builder.equal(builder.use("__depth"), int_literal(0)), builder.module_builder.return_label("__skip")
        ),
    )
    container = builder.sequence(
        builder.let("__depth", int_literal(1)),
        builder.module_builder.labeled(
            "__skip",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let("__event_2", _next(builder, parser)),
                    builder.match_of(
                        builder.use("__event_2"),
                        "__other",
                        builder.sequence(),
                        entry("object_begin", deeper),
                        entry("array_begin", deeper),
                        entry("object_end", shallower),
                        entry("array_end", shallower),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                        entry("error", _bad_json(builder, builder.use("__other"))),
                    ),
                )
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_skip",
        body(
            builder,
            *_arguments(
                builder, "gen_skip", [("codec", _codec_specification(builder)), ("parser", None), ("event", None)]
            ),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.match_of(
                        graft(builder, builder.use("event")),
                        "__other",
                        builder.sequence(),
                        entry("object_begin", container),
                        entry("array_begin", container),
                        entry("end", _throw(builder, "json", "unexpected end of input")),
                        entry("error", _bad_json(builder, builder.use("__other"))),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "gen_expect_end",
        body(
            builder,
            *_arguments(builder, "gen_expect_end", [("codec", _codec_specification(builder)), ("parser", None)]),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.match_of(
                        _next(builder, parser),
                        "__other",
                        _throw(builder, "trailing", "data after the document"),
                        entry("end", builder.sequence()),
                        entry(
                            "error",
                            builder.if_else(
                                builder.equal(builder.use("__other"), int_literal(4)),
                                _throw(builder, "trailing", "data after the document"),
                                _bad_json(builder, builder.use("__other")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


# --- what the layers share (builder helpers: each layer module calls them over its own names) ---


def operator_arguments(builder, layer, name, graph_type):
    """Host statements binding a layer's constant op `name`'s arguments: `codec` (the core's, bound as `model_json` in
    the layer), `graph` (the layer's graph, of the host type `graph_type()`, unlowered), then the op's own (model
    pieces as constants, the rest as code values)."""
    specs = CONSTANT_OPERATORS[name]
    label = layer + "." + name

    def element(i):
        return builder.call_method(builder.use("__tuple"), "get", builder.int_of(i))

    out = [
        gen.arguments_of(builder, label + ": the argument has another shape", 2 + len(specs)),
        gen.argument_let(
            builder,
            label,
            "codec",
            "codec",
            "object",
            element(0),
            lambda: builder.field(builder.use("model_json"), "codec", "type"),
        ),
        gen.argument_let(builder, label, "graph", "graph", "object", element(1), graph_type),
    ]
    for i, argument_name in enumerate(specs):
        if argument_name in OPERATOR_PIECES:
            out.append(
                gen.argument_let(
                    builder,
                    label,
                    argument_name,
                    argument_name,
                    "object",
                    element(2 + i),
                    lambda argument_name=argument_name: _themodel(builder, OPERATOR_PIECES[argument_name], "type"),
                )
            )
        else:
            out.append(builder.let(argument_name, element(2 + i)))
    return out


def constant_operators(builder, top, layer, graph_type, bodies):
    """A layer's constant ops in its set `definer`: declared together, then each implemented over `operator_arguments`
    and its body in `bodies` (by name)."""
    for name in CONSTANT_OPERATORS:
        top.append(
            builder.let(
                name + "_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string(layer + "." + name)),
            )
        )
    for name in CONSTANT_OPERATORS:
        constant_function_implementation(
            builder, top, name, body(builder, *operator_arguments(builder, layer, name, graph_type), bodies[name])
        )


def operators_record(builder, top, dynamic_operator):
    """The layer's ops record `ops`, the functions model_json.atz's constant functions take by name: its dynamic
    ops (`dynamic_operator(name)`, a module binding) and its constant ops."""
    operators = [entry(name, dynamic_operator(name)) for name in DYNAMIC_OPERATORS]
    operators += [entry(name, builder.field(builder.use(name + "_definition"), "func")) for name in CONSTANT_OPERATORS]
    top.append(builder.let("ops", builder.record(*operators)))


def operators_lowered(builder, depth):
    """The layer's ops record lowered `depth` stages into code: a record of each op lowered on its own (a js
    declaration is a lowering wrapper, callable only once lowered itself; a lowered record would hold wrappers)."""

    def lowered(name):
        expr = builder.field(builder.use("ops"), name)
        for _ in range(depth):
            expr = builder.lower(expr)
        return expr

    return builder.record(*[entry(name, lowered(name)) for name in DYNAMIC_OPERATORS + list(CONSTANT_OPERATORS)])


def generated_body(builder, name, *parameters):
    """A generated function's body (in a layer's `build`, the codec bound as `new_codec` and the handle as `handle`):
    this module's constant function `name` over the codec, the layer's ops, the handle and `parameters` (the code is
    made when the body compiles)."""
    return builder.stage(
        builder.call(
            builder.lower(builder.lower(builder.field(builder.use("model_json"), name))),
            builder.tuple(
                builder.lower(builder.use("new_codec")),
                operators_lowered(builder, 2),
                builder.lower(builder.use("handle")),
                *parameters,
            ),
        )
    )


def _layer_write_read(builder):
    """The module function `layer_write_read{xx, loc, argument, function, label}`: the code value calling the core's
    `write`/`read` (the code value `function`) over the codec, the layer's ops, the handle and the value or text (the
    constant function argument `argument`, else the error `label`)."""

    def element(i):
        return graft(builder, builder.call_method(builder.use("__tuple"), "get", builder.int_of(i)))

    def function_body():
        return body(
            builder,
            gen.arguments_of(builder, argument(builder, "label"), 3),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.call(
                        graft(builder, argument(builder, "function")),
                        builder.tuple(element(0), operators_lowered(builder, SNIPPET), element(1), element(2)),
                    ),
                ),
            ),
        )

    return module_function(
        builder,
        "layer_write_read",
        [
            *gen.context_fields(builder),
            ("argument", functools.partial(code_value_type, builder)),
            ("function", functools.partial(code_value_type, builder)),
            ("label", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        function_body,
    )


def layer_write_read(builder, top, layer):
    """A layer's `write((codec, handle, value))` and `read((codec, handle, text))`: this module's, over the layer's
    ops (`layer_write_read`)."""
    for name in ["write", "read"]:
        top.append(
            builder.let(
                name + "_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string(layer + "." + name)),
            )
        )
        constant_function_implementation(
            builder,
            top,
            name,
            body(
                builder,
                return_method(
                    builder,
                    module_function_call(
                        builder,
                        _layer_write_read(builder),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", argument(builder, "argument")),
                        entry(
                            "function",
                            staged_in(builder, _up(builder, builder.field(builder.use("model_json"), name))),
                        ),
                        entry("label", builder.string(layer + "." + name + ": the argument is (codec, handle, value)")),
                    ),
                ),
            ),
        )


# --- the codec, the options, and the top-level write and read ---


def _options(builder, top):
    """The options record type and `options`/`defaults`."""
    fields = [
        entry(name, builder.module_builder.types_bool() if spec == "bool" else _string_type(builder))
        for name, spec in OPTION_FIELDS
    ]
    top.append(
        builder.let(
            "options_record",
            builder.call_method(builder.use("definer"), "record", builder.string("model_json options")),
        )
    )
    top.append(builder.call_method(builder.use("options_record"), "impl", builder.record(*fields)))
    top.append(builder.let("options_record_type", builder.field(builder.use("options_record"), "type")))

    def one_of(name, first, second):
        return builder.if_only(
            builder.not_(
                builder.if_else(
                    builder.equal(builder.field(builder.use("arg"), name), builder.string(first)),
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.equal(builder.field(builder.use("arg"), name), builder.string(second)),
                )
            ),
            _panic(
                builder,
                builder.string("the " + name + " option is " + first + " or " + second + ", not "),
                builder.field(builder.use("arg"), name),
            ),
        )

    _function(
        builder,
        top,
        "options",
        builder.record(*fields),
        builder.use("options_record_type"),
        builder.sequence(
            one_of("union", UNION_TAGGED, UNION_ADJACENT),
            one_of("unknown_keys", UNKNOWN_REJECT, UNKNOWN_IGNORE),
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        *[entry(name, builder.field(builder.use("arg"), name)) for name, _ in OPTION_FIELDS]
                    ),
                    builder.lower(builder.use("options_record_type")),
                )
            ),
        ),
    )
    _function(
        builder,
        top,
        "defaults",
        builder.tuple(),
        builder.use("options_record_type"),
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
    value_map_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
    type_map_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    return [
        ("model", _themodel(builder, "model", "type")),
        ("options", builder.use("options_record_type")),
        ("target", builder.module_builder.builtin("types", "object")),
        ("types", type_map_type),
        ("partials", type_map_type),
        ("writers", value_map_type),
        ("readers", value_map_type),
        *[(name, builder.module_builder.eval_type()) for name in CODEC_TYPES],
    ]


def _codec_object(builder, top):
    top.append(builder.let("codec", builder.define_object(builder.use("definer"), "model_json codec")))
    top.append(
        builder.object_implementation(
            builder.use("codec"), builder.record(*[entry(name, type_) for name, type_ in codec_fields(builder)])
        )
    )
    _getters(
        builder,
        top,
        "codec",
        [
            ("model", _themodel(builder, "model", "type")),
            ("options", builder.use("options_record_type")),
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

    for name, map_name, return_type in [
        ("writer", "writers", builder.module_builder.eval_value()),
        ("reader", "readers", builder.module_builder.eval_value()),
        ("type", "types", builder.module_builder.eval_type()),
        ("partial", "partials", builder.module_builder.eval_type()),
    ]:
        _method(
            builder,
            top,
            "codec",
            name,
            _themodel(builder, "handle", "type"),
            return_type,
            lookup_in(map_name, "the type"),
        )


def _write_read(builder, top):
    """`write((codec, handle, value))` and `read((codec, handle, text))`."""
    constant_function_implementation(
        builder,
        top,
        "write",
        body(
            builder,
            *_arguments(
                builder,
                "model_json.write",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("value", None),
                ],
            ),
            _callee(builder, "fn", builder.call_method(builder.use("codec"), "writer", builder.use("handle"))),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "__written",
                        builder.sequence(
                            builder.let("__writer", _operator(builder, "writer_new")),
                            builder.call(
                                graft(builder, builder.use("fn")),
                                builder.tuple(builder.use("__writer"), graft(builder, builder.use("value"))),
                            ),
                            builder.module_builder.return_to(
                                "__written", builder.call_method(builder.use("__writer"), "text", builder.tuple())
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "read",
        body(
            builder,
            *_arguments(
                builder,
                "model_json.read",
                [
                    ("codec", _codec_specification(builder)),
                    ("handle", _themodel_specification(builder, "handle")),
                    ("text", None),
                ],
            ),
            _callee(builder, "fn", builder.call_method(builder.use("codec"), "reader", builder.use("handle"))),
            _return_code(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "__view",
                        builder.sequence(
                            builder.let(
                                "__parser", _operator(builder, "parser_of", graft(builder, builder.use("text")))
                            ),
                            builder.let("__event", _next(builder, builder.use("__parser"))),
                            builder.let(
                                "__value",
                                builder.call(
                                    graft(builder, builder.use("fn")),
                                    builder.tuple(builder.use("__parser"), builder.use("__event")),
                                ),
                            ),
                            _constant_call(builder, "gen_expect_end", builder.use("__parser")),
                            builder.module_builder.return_to("__view", builder.use("__value")),
                        ),
                    ),
                ),
            ),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    _options(builder, top)
    _codec_object(builder, top)
    _declare_constant_functions(builder, top)
    _generate_write(builder, top)
    _generate_write_variant(builder, top)
    _generate_write_ref(builder, top)
    _generate_read(builder, top)
    _generate_read_key(builder, top)
    _generate_assemble(builder, top)
    _variant_chain(builder, top, "gen_read_tag", False)
    _variant_chain(builder, top, "gen_read_tagged", True)
    _generate_read_variant(builder, top)
    _generate_read_ref(builder, top)
    _generate_skip(builder, top)
    _write_read(builder, top)
    top.append(builder.finish(builder.use("definer")))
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
                entry("options_type", builder.use("options_record_type")),
                entry("options", builder.use("options")),
                entry("defaults", builder.use("defaults")),
                entry("gen_write", builder.field(builder.use("gen_write_definition"), "func")),
                entry("gen_read", builder.field(builder.use("gen_read_definition"), "func")),
                entry("write", builder.field(builder.use("write_definition"), "func")),
                entry("read", builder.field(builder.use("read_definition"), "func")),
            )
        )
    )
    return top
