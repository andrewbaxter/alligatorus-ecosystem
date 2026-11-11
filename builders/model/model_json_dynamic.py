"""model-json-dynamic.atz: JSON serializers and deserializers generated from a themodel.atz model for the dynamic
target, over json-dynamic.atz's parser and writer: given the model's dynamic graph (themodel-dynamic.atz), one
function per declared type writes its values as JSON and one reads them back.

`build({graph, options})` (a host function) yields a codec: a definition set of generated functions, finished
before `build` returns. For every declared type `T` of the graph it holds `write_T((w, v))`, writing `v` (a `T`)
through the json-dynamic writer `w`, and `read_T((p, ev))`, reading a `T` from the json-dynamic parser `p` whose
first event `ev` has been taken already (so readers compose without lookahead); both throw `error.type`
(`{code, detail}`: `code` names what went wrong — `json` for a malformed document, `type` for a value of another
kind, `missing` for an absent field, `unknown` for an unknown key or variant, `range` for a number outside its
type, `utf8` for text that is not UTF-8, `trailing` for data after the document, `nan` for a float without a JSON
form). On a codec `c`: `c.graph(())`, `c.options(())`, `c.writer(handle)` and `c.reader(handle)` (the generated
functions as values, `eval.value`, for a generator composing code), `c.partial(handle)` (a record type's partial:
the record of its fields as options, what a reader fills).

The constant functions `write((codec, handle, value))` -> string and `read((codec, handle, text))` -> value
serialize a value of a declared type to compact JSON text and parse one back (`codec` and `handle` constants:
lowered into the caller's code); both throw `error.type`, so a caller catches it (`try`).

The encoding, by `options` (`options({...})` makes a record of them all, `defaults(())` the defaults):
- records are objects keyed by field name; `unknown_keys`: `reject` (the default: an unknown key is an error) or
  `ignore` (its value is skipped); a missing field is an error unless its type is an option (then none);
  `omit_none`: a none field is left out when writing (default) or written as `null`;
- bool, numbers and strings are JSON's; a number's text is parsed exactly (longs by `str_to_long`, doubles by
  `str_to_double`), and a value outside its integer type's range is an error; bytes are an array of integers
  0..255;
- lists are arrays; options are the value or `null`, and an option directly inside an option is the object
  `{"element": value-or-null}` (so the two nones are told apart); maps are objects: a string key is itself, any
  other key is the compact JSON text of the key value (`{"7": ...}`, `{"{\\"a\\":1}": ...}`), parsed back as JSON;
- unions by `union`: `tagged` (the default: `{"variant": payload}`, a variant without a payload the bare string
  `"variant"`) or `adjacent` (`{tag_key: "variant", value_key: payload}`, the value key absent for a variant without
  a payload; the tag key comes first).
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    const_eval_in,
    errs_t,
    a,
    bim,
    body,
    cast_value,
    code_none,
    code_t,
    cv_no,
    cv_of,
    cve_code,
    graft,
    loc,
    lt,
    ok_cve,
    ret_m,
    set_func,
    staged_in,
    t,
    unwrap_cve_m,
    unwrap_m,
    variant_is,
    xx,
)
from . import gen, themodel, themodel_dynamic

FILE = "model-json-dynamic.atz"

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


def _ubytes_t(e):
    return e.list_type(e.mb.builtin("types", "ubyte"))


def _method(e, out, obj, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def _func(e, out, name, arg_type, ret, body_, throws=False, definition=False):
    """A runtime function of the set; `throws`: it declares `error.type`; `definition`: a definition function called
    by module-level code, throwing its compile errors there (`list(expr_err)`)."""
    set_func(
        e,
        out,
        "model_json_dynamic",
        name,
        arg_type,
        ret,
        body_,
        e.v("err_t") if throws else errs_t(e) if definition else None,
    )


# The constant functions, declared together before any body (a body captures the bindings it lowers when it is
# defined, so every function another body calls must exist by then).
CONST_FNS = [
    ("gen_write_b", "gen_write"),
    ("gen_write_variant_b", "gen_write_variant"),
    ("gen_write_ref_b", "gen_write_ref"),
    ("gen_read_b", "gen_read"),
    ("gen_read_key_b", "gen_read_key"),
    ("gen_read_key_chain_b", "gen_read_key_chain"),
    ("gen_assemble_b", "gen_assemble"),
    ("gen_read_variant_b", "gen_read_variant"),
    ("gen_read_variant_bare_b", "gen_read_variant_bare"),
    ("gen_read_ref_b", "gen_read_ref"),
    ("gen_read_tag_b", "gen_read_tag"),
    ("gen_read_tagged_b", "gen_read_tagged"),
    ("write_b", "write"),
    ("read_b", "read"),
]


def _cf_decl(e, out):
    for bind, name in CONST_FNS:
        out.append(e.let(bind, e.call_m(e.v("d"), "const_func", e.s("model_json_dynamic." + name))))


def _cf_impl(e, out, bind, name, body_):
    """The implementation of the declared constant function `bind`."""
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


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("model-json-dynamic: "), *parts))


# --- generated code pieces (expressions inside snippets, SNIPPET levels below the module) ---


def _throw(e, code, detail):
    """Throws `error.type` from generated code; `code` a Python string, `detail` a dynamic string expression."""
    return e.mb.throw_(e.mb.as_(e.rec(p("code", e.s(code)), p("detail", detail)), _up(e, e.v("err_t"))))


def _dyn(e, text):
    """A constant string as a dynamic string."""
    return e.mb.as_(e.s(text), _str(e))


def _rt(e, name, *args):
    """A call of the set's runtime function `name` from generated code."""
    return e.call(_up(e, e.v(name)), args[0] if len(args) == 1 else e.tup(*args))


def _gen(e, name, *args):
    """A call of the constant function `name` from generated code: its code is spliced where the call is."""
    return e.call(_up(e, e.fld(e.v(name + "_b"), "func")), e.tup(*args))


def _wm(e, w, method, *args):
    """A call of the writer method `method` on the grafted writer code value `w`."""
    return e.call_m(graft(e, w), method, args[0] if len(args) == 1 else e.tup(*args))


def _match_ev(e, ev, bind, fallback, *cases):
    return e.match_of(ev, bind, fallback, *cases)


def _bad_json(e, code_expr):
    return _throw(e, "json", e.cat(e.s("malformed JSON ("), e.to_str(code_expr), e.s(")")))


def _expect(e, ev_expr, variant, what):
    """Statement: the event `ev_expr` is the structural event `variant`, else an error."""
    return _match_ev(
        e,
        ev_expr,
        "__x",
        _throw(e, "type", _dyn(e, "expected " + what)),
        p(variant, e.seq()),
        p("error", _bad_json(e, e.v("__x"))),
    )


# --- the host side of the constant functions ---


def _args(e, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` are (name, spec) pairs, a spec
    `None` taking the code value as it is (a run-time value), else a `const_arg` spec."""
    return themodel_dynamic.tuple_args(
        e, label, label + ": the argument has another shape", [(name, spec, name) for name, spec in specs]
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


def _graph(e):
    return e.call_m0(e.v("codec"), "graph")


def _opt(e, name):
    return e.fld(e.call_m0(e.v("codec"), "options"), name)


def _ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def _key_bytes(e, bind, name_expr):
    """Host statement binding `bind` to the UTF-8 bytes of the string `name_expr`, a constant for a snippet."""
    return e.let(bind, e.call(e.lower(e.v("utf8")), name_expr))


# --- writing ---


def _gen_write(e, top):
    """`gen_write((codec, handle, w, v))`: the code writing the declared type's value `v` through `w`."""
    _cf_impl(
        e,
        top,
        "gen_write_b",
        "model_json_dynamic.gen_write",
        body(
            e,
            *_args(e, "gen_write", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("w", None), ("v", None)]),
            e.let("codes", e.list_new(code_t(e))),
            e.match_of(
                e.call_m0(e.v("h"), "kind"),
                "__k",
                None,
                p("record", e.seq(*_write_record(e))),
                p("union", e.seq(*_write_union(e))),
                p("undefined", _panic(e, e.s("type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))),
            ),
            _ret_code(e, _seq_codes(e, e.v("codes"))),
        ),
    )


def _write_record(e):
    """Host statements pushing the record's field writes onto `codes`: the braces and every field are staged before
    any failure leaves, so the errors of all of them are the write's."""
    fail = tm.fail_collect(e, "__wrc", e.mb.return_label("__wrf"))

    def staged(expr, fail_=fail):
        return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail_)

    def brace(label, which):
        fail_ = tm.fail_collect(e, "__wrc", e.mb.return_label(label))
        return e.mb.labeled(label, e.seq(_push_code(e, "codes", staged(_wm(e, e.v("w"), which), fail_))))

    field_value = staged(e.mb.field(graft(e, e.v("v")), _lo(e, "fname")))
    plain = e.seq(
        _push_code(e, "codes", staged(_wm(e, e.v("w"), "key", _lo(e, "kb")))),
        _push_code(
            e,
            "codes",
            staged(
                _gen(
                    e,
                    "gen_write_ref",
                    _lo(e, "codec"),
                    _lo(e, "fref"),
                    graft(e, e.v("w")),
                    graft(e, e.v("fv")),
                    e.lower(e.mb.as_(e.b(False), e.mb.types_bool())),
                ),
            ),
        ),
    )
    # a none field left out: the write happens inside the match's `some` arm
    omitted = _push_code(
        e,
        "codes",
        staged(
            e.match_of(
                graft(e, e.v("fv")),
                "__pl",
                None,
                p(
                    "some",
                    e.seq(
                        _wm(e, e.v("w"), "key", _lo(e, "kb")),
                        _gen(
                            e,
                            "gen_write_ref",
                            _lo(e, "codec"),
                            _lo(e, "elem"),
                            graft(e, e.v("w")),
                            e.v("__pl"),
                            e.lower(e.mb.as_(e.b(True), e.mb.types_bool())),
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
        ),
    )
    return [
        tm.gather_let(e, "__wrc"),
        brace("__wrb", "object_begin"),
        e.foreach(
            e.call_m0(e.v("h"), "fields"),
            "f",
            e.mb.labeled(
                "__wrf",
                e.seq(
                    e.let("fname", e.call_m0(e.v("f"), "name")),
                    _key_bytes(e, "kb", e.v("fname")),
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
        ),
        brace("__wre", "object_end"),
        tm.fail_gathered(e, "__wrc", tm.fail_ret(e)),
    ]


def _write_union(e):
    """Host statements pushing the union's write onto `codes`: a chain of matches, one variant each, the last
    falling through to nothing (every variant is matched before)."""
    arm = _gen(e, "gen_write_variant", _lo(e, "codec"), _lo(e, "vr"), graft(e, e.v("w")), e.v("__pl"))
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

    def payload_write(nested):
        return _gen(
            e,
            "gen_write_ref",
            _lo(e, "codec"),
            _lo(e, "pref"),
            graft(e, e.v("w")),
            graft(e, e.v("pl")),
            e.lower(e.mb.as_(e.b(nested), e.mb.types_bool())),
        )

    tagged_payload = staged_in(
        e,
        e.seq(
            _wm(e, e.v("w"), "object_begin"),
            _wm(e, e.v("w"), "key", _lo(e, "nb")),
            payload_write(False),
            _wm(e, e.v("w"), "object_end"),
        ),
    )
    tagged_bare = staged_in(e, _wm(e, e.v("w"), "string", _lo(e, "nb")))
    adjacent_payload = staged_in(
        e,
        e.seq(
            _wm(e, e.v("w"), "object_begin"),
            _wm(e, e.v("w"), "key", _lo(e, "tkb")),
            _wm(e, e.v("w"), "string", _lo(e, "nb")),
            _wm(e, e.v("w"), "key", _lo(e, "vkb")),
            payload_write(False),
            _wm(e, e.v("w"), "object_end"),
        ),
    )
    adjacent_bare = staged_in(
        e,
        e.seq(
            _wm(e, e.v("w"), "object_begin"),
            _wm(e, e.v("w"), "key", _lo(e, "tkb")),
            _wm(e, e.v("w"), "string", _lo(e, "nb")),
            _wm(e, e.v("w"), "object_end"),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_write_variant_b",
        "model_json_dynamic.gen_write_variant",
        body(
            e,
            *_args(
                e,
                "gen_write_variant",
                [("codec", _codec_spec(e)), ("vr", _tm_spec(e, "variant")), ("w", None), ("pl", None)],
            ),
            _key_bytes(e, "nb", e.call_m0(e.v("vr"), "name")),
            _key_bytes(e, "tkb", _opt(e, "tag_key")),
            _key_bytes(e, "vkb", _opt(e, "value_key")),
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
    utf8 = lambda s: _rt(e, "utf8", s)

    def number():
        return _wm(e, w, "number", utf8(e.to_str(v)))

    float_write = e.seq(
        e.if_only(
            e.mb.operator_ne(e.mb.operator_sub(v, v), e.mb.operator_sub(v, v)),
            _throw(e, "nan", _dyn(e, "a float without a JSON form")),
        ),
        number(),
    )
    bytes_write = e.seq(
        _wm(e, w, "array_begin"),
        e.foreach(v, "__b", _wm(e, w, "int", e.mb.as_(e.v("__b"), e.mb.types_int()))),
        _wm(e, w, "array_end"),
    )
    elem_write = lambda value, ref_bind: _gen(
        e,
        "gen_write_ref",
        _lo(e, "codec"),
        _lo(e, ref_bind),
        graft(e, w),
        value,
        e.lower(e.mb.as_(e.b(False), e.mb.types_bool())),
    )
    list_write = e.seq(
        _wm(e, w, "array_begin"), e.foreach(v, "__x", elem_write(e.v("__x"), "elem")), _wm(e, w, "array_end")
    )

    def map_write(key_write, unboxed_value):
        return e.seq(
            _wm(e, w, "object_begin"),
            e.foreach(v, "__en", e.seq(key_write, elem_write(unboxed_value, "vref"))),
            _wm(e, w, "object_end"),
        )

    en_key = e.fld(e.v("__en"), "key")
    en_value = e.fld(e.v("__en"), "value")
    string_key = _wm(e, w, "key", utf8(en_key))

    def other_key(unboxed_key):
        return e.seq(
            e.let("__kw", e.call(_up(e, e.fld(e.v("jd"), "writer", "new")), e.tup())),
            _gen(
                e,
                "gen_write_ref",
                _lo(e, "codec"),
                _lo(e, "kref"),
                e.v("__kw"),
                unboxed_key,
                e.lower(e.mb.as_(e.b(False), e.mb.types_bool())),
            ),
            _wm(e, w, "key", utf8(e.call_m0(e.v("__kw"), "text"))),
        )

    def boxed_as(value, bind):
        return e.mb.as_(value, _lo(e, bind))

    option_write = e.match_of(
        v,
        "__pl",
        None,
        p(
            "some",
            _gen(
                e,
                "gen_write_ref",
                _lo(e, "codec"),
                _lo(e, "elem"),
                graft(e, w),
                e.v("__pl"),
                e.lower(e.mb.as_(e.b(True), e.mb.types_bool())),
            ),
        ),
        p("none", _wm(e, w, "null")),
    )
    nested_option_write = e.seq(
        _wm(e, w, "object_begin"),
        _wm(e, w, "key", _lo(e, "eb")),
        e.match_of(
            v,
            "__pl",
            None,
            p(
                "some",
                _gen(
                    e,
                    "gen_write_ref",
                    _lo(e, "codec"),
                    _lo(e, "elem"),
                    graft(e, w),
                    e.v("__pl"),
                    e.lower(e.mb.as_(e.b(True), e.mb.types_bool())),
                ),
            ),
            p("none", _wm(e, w, "null")),
        ),
        _wm(e, w, "object_end"),
    )
    named_write = e.call(graft(e, e.v("fn")), e.tup(graft(e, w), v))

    def code(expr):
        return _ret_code(e, staged_in(e, expr))

    def map_case():
        """The four map shapes: string or other key, primitive (boxed in the map) or other value."""
        key_prim = variant_is(e, e.call_m0(e.v("kref"), "view"), "bool", "int", "float")
        value_prim = variant_is(e, e.call_m0(e.v("vref"), "view"), "bool", "int", "float")
        return e.seq(
            e.let("kref", e.fld(e.v("__r"), "key")),
            e.let("vref", e.fld(e.v("__r"), "value")),
            e.let("kt", e.call_m(_graph(e), "type_of", e.v("kref"))),
            e.let("vt", e.call_m(_graph(e), "type_of", e.v("vref"))),
            e.let("kprim", key_prim),
            e.let("vprim", value_prim),
            e.let("kstr", variant_is(e, e.call_m0(e.v("kref"), "view"), "string")),
            # the key: a string as it is, else the key value's JSON text; the value unboxed when primitive
            e.if_else(
                e.v("vprim"),
                e.if_else(
                    e.v("kstr"),
                    code(map_write(string_key, boxed_as(en_value, "vt"))),
                    e.if_else(
                        e.v("kprim"),
                        code(map_write(other_key(boxed_as(en_key, "kt")), boxed_as(en_value, "vt"))),
                        code(map_write(other_key(en_key), boxed_as(en_value, "vt"))),
                    ),
                ),
                e.if_else(
                    e.v("kstr"),
                    code(map_write(string_key, en_value)),
                    e.if_else(
                        e.v("kprim"),
                        code(map_write(other_key(boxed_as(en_key, "kt")), en_value)),
                        code(map_write(other_key(en_key), en_value)),
                    ),
                ),
            ),
        )

    _cf_impl(
        e,
        top,
        "gen_write_ref_b",
        "model_json_dynamic.gen_write_ref",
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
                p("int", code(number())),
                p("float", code(float_write)),
                p("string", code(_wm(e, w, "string", utf8(v)))),
                p("bytes", code(bytes_write)),
                p("list", e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), code(list_write))),
                p("map", map_case()),
                p(
                    "option",
                    e.seq(
                        e.let("elem", e.fld(e.v("__r"), "elem")),
                        _key_bytes(e, "eb", e.s("element")),
                        e.if_else(e.v("nested"), code(nested_option_write), code(option_write)),
                    ),
                ),
                p(
                    "named",
                    e.seq(
                        e.let(
                            "fn",
                            cv_of(
                                e, code_none(e, loc(e)), e.call_m(e.v("codec"), "writer", e.fld(e.v("__r"), "handle"))
                            ),
                        ),
                        code(named_write),
                    ),
                ),
            ),
        ),
    )


# --- reading ---


def _gen_read(e, top):
    """`gen_read((codec, handle, p, ev))`: the code value of the declared type's value read from `p`, `ev` its
    first event."""
    _cf_impl(
        e,
        top,
        "gen_read_b",
        "model_json_dynamic.gen_read",
        body(
            e,
            *_args(e, "gen_read", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("p", None), ("ev", None)]),
            e.match_of(
                e.call_m0(e.v("h"), "kind"),
                "__k",
                None,
                p("record", e.seq(*_read_record(e))),
                p("union", e.seq(*_read_union(e))),
                p("undefined", _panic(e, e.s("type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))),
            ),
        ),
    )


def _read_record(e):
    """Host statements returning the record read: its partial made with every field none, the keys read into it
    by `gen_read_key`, the record assembled by `gen_assemble`."""
    pv = graft(e, e.v("p"))
    return [
        e.let("partial_t", e.call_m(e.v("codec"), "partial", e.v("h"))),
        e.let("nones", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        # every field's none is staged before any failure leaves: the errors of all of them are the read's
        tm.gather_let(e, "__rnc"),
        e.foreach(
            e.call_m0(e.v("h"), "fields"),
            "f",
            e.mb.labeled(
                "__rnf",
                e.seq(
                    e.let("ft", e.call_m(_graph(e), "type_of", e.call_m0(e.v("f"), "type"))),
                    e.call_m(
                        e.v("nones"),
                        "put",
                        e.tup(
                            e.mb.as_(e.call_m0(e.v("f"), "name"), e.mb.types_constkey()),
                            e.eresult_ok(
                                e.mb.types_cve(),
                                tm.unwrap_or(
                                    e,
                                    const_eval_in(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.stage(e.call_m(e.call(e.mb.types_option(), _lo(e, "ft")), "none", e.tup())),
                                    ),
                                    tm.fail_collect(e, "__rnc", e.mb.return_label("__rnf")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "__rnc", tm.fail_ret(e)),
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
                _match_ev(
                    e,
                    graft(e, e.v("ev")),
                    "__x",
                    _throw(e, "type", _dyn(e, "expected an object")),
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
                                            e.let("__e2", e.call_m0(pv, "next")),
                                            _match_ev(
                                                e,
                                                e.v("__e2"),
                                                "__kb",
                                                _throw(e, "type", _dyn(e, "expected a key")),
                                                p(
                                                    "key",
                                                    _gen(
                                                        e,
                                                        "gen_read_key",
                                                        _lo(e, "codec"),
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
                                    _gen(e, "gen_assemble", _lo(e, "codec"), _lo(e, "h"), e.v("__part")),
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
    """`gen_read_key((codec, handle, p, part, kb))`: the code taking the value of the key `kb` (its bytes) into
    the partial `part`: the key's text bound, then `gen_read_key_chain((codec, handle, p, part, k))` over it, a
    chain over the fields, the unknown key rejected or skipped."""
    _cf_impl(
        e,
        top,
        "gen_read_key_b",
        "model_json_dynamic.gen_read_key",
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
                        e.let("__k", _rt(e, "text", graft(e, e.v("kb")))),
                        _gen(
                            e,
                            "gen_read_key_chain",
                            _lo(e, "codec"),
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
    unknown_reject = _throw(e, "unknown", e.cat(e.s("unknown key "), graft(e, e.v("k"))))
    unknown_ignore = e.seq(e.let("__e2", e.call_m0(pv, "next")), _rt(e, "skip", pv, e.v("__e2")))
    set_field = e.seq(
        e.let("__e2", e.call_m0(pv, "next")),
        e.mb.set(
            e.mb.field(graft(e, e.v("part")), _lo(e, "fname")),
            e.call_m(
                e.call(e.mb.types_option(), _lo(e, "ft")),
                "some",
                _gen(
                    e,
                    "gen_read_ref",
                    _lo(e, "codec"),
                    _lo(e, "fref"),
                    pv,
                    e.v("__e2"),
                    e.lower(e.mb.as_(e.b(False), e.mb.types_bool())),
                ),
            ),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_read_key_chain_b",
        "model_json_dynamic.gen_read_key_chain",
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
                    e.let("ft", e.call_m(_graph(e), "type_of", e.v("fref"))),
                    e.call_m(
                        e.v("rest"),
                        "set",
                        e.tup(
                            e.int_of(0),
                            staged_in(
                                e,
                                e.if_else(
                                    e.eq(graft(e, e.v("k")), _lo(e, "fname")),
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
    """`gen_assemble((codec, handle, part))`: the code value of the record made from its partial: a field left
    none is an error, unless its type is an option (then none). Every field is staged before any failure leaves,
    so the errors of all of them are the call's."""
    fail = tm.fail_collect(e, "__gac", e.mb.return_label("__gaf"))

    def staged(expr):
        return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail)

    field = e.mb.field(graft(e, e.v("part")), _lo(e, "fname"))
    required = e.match_of(
        field,
        "__pl",
        None,
        p("some", e.v("__pl")),
        p("none", _throw(e, "missing", e.cat(e.s("missing field "), _lo(e, "fname")))),
    )
    optional = e.match_of(
        field,
        "__pl",
        None,
        p("some", e.v("__pl")),
        p("none", e.call_m(e.call(e.mb.types_option(), _lo(e, "et")), "none", e.tup())),
    )
    _cf_impl(
        e,
        top,
        "gen_assemble_b",
        "model_json_dynamic.gen_assemble",
        body(
            e,
            *_args(e, "gen_assemble", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("part", None)]),
            e.let("fields", e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            e.let("codes", e.list_new(code_t(e))),
            tm.gather_let(e, "__gac"),
            e.foreach(
                e.call_m0(e.v("h"), "fields"),
                "f",
                e.mb.labeled(
                    "__gaf",
                    e.seq(
                        e.let("fname", e.call_m0(e.v("f"), "name")),
                        e.let(
                            "fv",
                            e.match_of(
                                e.call_m0(e.call_m0(e.v("f"), "type"), "view"),
                                "__r",
                                staged(required),
                                p(
                                    "option",
                                    e.mb.labeled(
                                        "__o",
                                        e.seq(
                                            e.let("et", e.call_m(_graph(e), "type_of", e.fld(e.v("__r"), "elem"))),
                                            e.mb.return_to("__o", staged(optional)),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.call_m(
                            e.v("fields"),
                            "put",
                            e.tup(
                                e.mb.as_(e.v("fname"), e.mb.types_constkey()),
                                e.eresult_ok(e.mb.types_cve(), e.v("fv")),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(e, "__gac", tm.fail_ret(e)),
            _ret_code(
                e,
                unwrap_cve_m(
                    e,
                    cast_value(
                        e,
                        xx(e),
                        loc(e),
                        e.call_m(_graph(e), "type", e.v("h")),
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
    by_name = lambda name_expr: _gen(e, "gen_read_tag", _lo(e, "codec"), _lo(e, "h"), name_expr)
    by_name_payload = lambda name_expr, ev_expr: _gen(
        e, "gen_read_tagged", _lo(e, "codec"), _lo(e, "h"), pv, name_expr, ev_expr
    )
    expect_end = _expect(e, e.call_m0(pv, "next"), "object_end", "the end of the object")
    tagged = _match_ev(
        e,
        graft(e, e.v("ev")),
        "__x",
        _throw(e, "type", _dyn(e, "expected a variant")),
        p(
            "string",
            e.mb.labeled(
                "__nm",
                e.seq(e.let("__name", _rt(e, "text", e.v("__x"))), e.mb.return_to("__nm", by_name(e.v("__name")))),
            ),
        ),
        p(
            "object_begin",
            e.mb.labeled(
                "__un",
                e.seq(
                    e.let("__e2", e.call_m0(pv, "next")),
                    _match_ev(
                        e,
                        e.v("__e2"),
                        "__kb",
                        _throw(e, "type", _dyn(e, "expected a variant key")),
                        p(
                            "key",
                            e.seq(
                                e.let("__name", _rt(e, "text", e.v("__kb"))),
                                e.let("__e3", e.call_m0(pv, "next")),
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
    adjacent = _match_ev(
        e,
        graft(e, e.v("ev")),
        "__x",
        _throw(e, "type", _dyn(e, "expected a variant object")),
        p(
            "object_begin",
            e.mb.labeled(
                "__un",
                e.seq(
                    e.let("__e2", e.call_m0(pv, "next")),
                    _match_ev(
                        e,
                        e.v("__e2"),
                        "__kb",
                        _throw(e, "type", _dyn(e, "expected the tag key")),
                        p(
                            "key",
                            e.seq(
                                e.if_only(
                                    e.not_(e.eq(_rt(e, "text", e.v("__kb")), _lo(e, "tag_key"))),
                                    _throw(e, "type", _dyn(e, "expected the tag key first")),
                                ),
                                e.let("__e3", e.call_m0(pv, "next")),
                                e.let(
                                    "__name",
                                    _match_ev(
                                        e,
                                        e.v("__e3"),
                                        "__nb",
                                        _throw(e, "type", _dyn(e, "expected the variant name")),
                                        p("string", _rt(e, "text", e.v("__nb"))),
                                        p("error", _bad_json(e, e.v("__nb"))),
                                    ),
                                ),
                                e.let("__e4", e.call_m0(pv, "next")),
                                _match_ev(
                                    e,
                                    e.v("__e4"),
                                    "__vb",
                                    _throw(e, "type", _dyn(e, "expected the value key or the end of the object")),
                                    p("object_end", e.mb.return_to("__un", by_name(e.v("__name")))),
                                    p(
                                        "key",
                                        e.seq(
                                            e.if_only(
                                                e.not_(e.eq(_rt(e, "text", e.v("__vb")), _lo(e, "value_key"))),
                                                _throw(e, "type", _dyn(e, "expected the value key")),
                                            ),
                                            e.let("__e5", e.call_m0(pv, "next")),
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
        arm = _gen(e, "gen_read_variant", _lo(e, "codec"), _lo(e, "vr"), graft(e, e.v("p")), graft(e, e.v("ev")))
    else:
        arm = _gen(e, "gen_read_variant_bare", _lo(e, "codec"), _lo(e, "vr"))
    _cf_impl(
        e,
        top,
        name + "_b",
        "model_json_dynamic." + name,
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
                                    e.eq(graft(e, e.v("name")), _lo(e, "vname")),
                                    arm,
                                    _throw(e, "unknown", e.cat(e.s("unknown variant "), graft(e, e.v("name")))),
                                ),
                            ),
                            staged_in(
                                e,
                                e.if_else(
                                    e.eq(graft(e, e.v("name")), _lo(e, "vname")),
                                    arm,
                                    graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                                ),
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


def _gen_read_variant(e, top):
    """`gen_read_variant((codec, variant, p, ev))`: the union value of the variant over its payload read from `p`
    (a variant without a payload takes `null`), and `gen_read_variant_bare((codec, variant))`: the union value of a
    variant without a payload (a variant with one is an error here)."""
    payload = e.match_of(
        e.call_m0(e.v("vr"), "payload"),
        "pref",
        None,
        p(
            "some",
            staged_in(
                e,
                _gen(
                    e,
                    "gen_read_ref",
                    _lo(e, "codec"),
                    _lo(e, "pref"),
                    graft(e, e.v("p")),
                    graft(e, e.v("ev")),
                    e.lower(e.mb.as_(e.b(False), e.mb.types_bool())),
                ),
            ),
        ),
        p(
            "none",
            staged_in(
                e,
                _match_ev(
                    e,
                    graft(e, e.v("ev")),
                    "__x",
                    _throw(e, "type", _dyn(e, "expected null for a variant without a payload")),
                    p("null", e.tup()),
                    p("error", _bad_json(e, e.v("__x"))),
                ),
            ),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_read_variant_b",
        "model_json_dynamic.gen_read_variant",
        body(
            e,
            *_args(
                e,
                "gen_read_variant",
                [("codec", _codec_spec(e)), ("vr", _tm_spec(e, "variant")), ("p", None), ("ev", None)],
            ),
            e.let("pl", payload),
            *themodel_dynamic.union_stmts(e, _graph(e), e.v("vr"), e.v("pl"), "__u"),
            _ret_code(e, e.v("__u")),
        ),
    )
    _cf_impl(
        e,
        top,
        "gen_read_variant_bare_b",
        "model_json_dynamic.gen_read_variant_bare",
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
                    _ret_code(
                        e,
                        staged_in(
                            e, _throw(e, "type", e.cat(e.s("variant "), _lo(e, "vname"), e.s(" takes a payload")))
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
            e.let("pl", staged_in(e, e.tup())),
            *themodel_dynamic.union_stmts(e, _graph(e), e.v("vr"), e.v("pl"), "__u"),
            _ret_code(e, e.v("__u")),
        ),
    )


def _gen_read_ref(e, top):
    """`gen_read_ref((codec, ref, p, ev, nested))`: the code value of a value of any ref read from `p`, `ev` its
    first event."""
    pv = graft(e, e.v("p"))
    ev = graft(e, e.v("ev"))
    text = lambda b: _rt(e, "text", b)
    false = e.lower(e.mb.as_(e.b(False), e.mb.types_bool()))

    def read_ref(ref_bind, ev_expr, nested=false):
        return _gen(e, "gen_read_ref", _lo(e, "codec"), _lo(e, ref_bind), pv, ev_expr, nested)

    def scalar(variant, what, value_of):
        return _match_ev(
            e,
            ev,
            "__x",
            _throw(e, "type", _dyn(e, "expected " + what)),
            p(variant, value_of(e.v("__x"))),
            p("error", _bad_json(e, e.v("__x"))),
        )

    # integers: the token parsed as a long (or an unsigned long for ulong), bounded for the narrower types,
    # converted by `wrap` (exact within the bounds)
    def int_value(token):
        parse = e.if_else(
            _lo(e, "is_ulong"),
            e.call(_up(e, e.v("parse_ulong")), text(token)),
            e.call(_up(e, e.v("parse_long")), text(token)),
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
                            _throw(e, "range", e.cat(e.s("number out of range: "), e.to_str(e.v("__l")))),
                        ),
                        e.mb.return_to("__iv", e.call_m(e.v("__l"), "wrap", _lo(e, "it"))),
                    ),
                ),
            ),
            p("none", _throw(e, "type", e.cat(e.s("not an integer: "), text(token)))),
        )

    def float_value(narrow):
        """The token as a double, narrowed to float when `narrow`."""

        def of(token):
            d = e.v("__d")
            return e.match_of(
                e.call(_up(e, e.v("parse_double")), text(token)),
                "__d",
                None,
                p("some", e.call_m(d, "to_float", e.lower(e.types_float())) if narrow else d),
                p("none", _throw(e, "type", e.cat(e.s("not a number: "), text(token)))),
            )

        return of

    def array_loop(push_elem):
        """`[...]` into `__out`: `push_elem(ev_expr)` the statement taking one element."""
        return e.mb.labeled(
            "__arr",
            e.mb.loop(
                e.seq(
                    e.let("__e2", e.call_m0(pv, "next")),
                    _match_ev(
                        e,
                        e.v("__e2"),
                        "__x",
                        push_elem(e.v("__e2")),
                        p("array_end", e.mb.return_label("__arr")),
                        p("error", _bad_json(e, e.v("__x"))),
                        p("end", _throw(e, "json", _dyn(e, "unexpected end of input"))),
                    ),
                )
            ),
        )

    byte_value = e.match_of(
        e.call(_up(e, e.v("parse_long")), text(e.v("__nb"))),
        "__n",
        None,
        p(
            "some",
            e.mb.labeled(
                "__bv",
                e.seq(
                    e.let("__l", e.v("__n")),
                    e.if_only(
                        e.if_else(
                            e.mb.operator_lt(e.v("__l"), e.mb.as_(e.n(0), e.mb.types_long())),
                            e.mb.as_(e.b(True), e.mb.types_bool()),
                            e.mb.operator_gt(e.v("__l"), e.mb.as_(e.n(255), e.mb.types_long())),
                        ),
                        _throw(e, "range", e.cat(e.s("not a byte: "), e.to_str(e.v("__l")))),
                    ),
                    e.mb.return_to("__bv", e.call_m(e.v("__l"), "wrap", _lo(e, "ubyte_t"))),
                ),
            ),
        ),
        p("none", _throw(e, "type", e.cat(e.s("not a byte: "), text(e.v("__nb"))))),
    )
    bytes_read = scalar(
        "array_begin",
        "an array of bytes",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__out", e.list_new(_lo(e, "ubyte_t"))),
                array_loop(
                    lambda e2: _match_ev(
                        e,
                        e2,
                        "__nb",
                        _throw(e, "type", _dyn(e, "expected a byte")),
                        p("number", e.push(e.v("__out"), byte_value)),
                    )
                ),
                e.mb.return_to("__v", e.v("__out")),
            ),
        ),
    )
    list_read = scalar(
        "array_begin",
        "an array",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__out", e.call_m(e.list_type(_lo(e, "et")), "new", e.tup())),
                array_loop(lambda e2: e.push(e.v("__out"), read_ref("elem", e2))),
                e.mb.return_to("__v", e.v("__out")),
            ),
        ),
    )

    def key_value(k):
        """The map key from its text: the text for a string key, else the key value parsed from it as JSON."""
        return e.if_else(
            _lo(e, "kstr"),
            k,
            e.mb.labeled(
                "__kv",
                e.seq(
                    e.let(
                        "__r2",
                        e.call(
                            _up(e, e.fld(e.v("jd"), "reader", "new")),
                            e.rec(p("bytes", _rt(e, "utf8", k)), p("pos", e.int_of(0))),
                        ),
                    ),
                    e.let("__p2", e.call(_up(e, e.fld(e.v("jd"), "parser", "new")), e.v("__r2"))),
                    e.let("__e4", e.call_m0(e.v("__p2"), "next")),
                    e.let(
                        "__kval",
                        _gen(e, "gen_read_ref", _lo(e, "codec"), _lo(e, "kref"), e.v("__p2"), e.v("__e4"), false),
                    ),
                    _rt(e, "expect_end", e.v("__p2")),
                    e.mb.return_to("__kv", e.v("__kval")),
                ),
            ),
        )

    map_read = scalar(
        "object_begin",
        "an object",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__out", e.call_m(e.map_type(_lo(e, "kbt"), _lo(e, "vbt")), "new", e.rec())),
                e.mb.labeled(
                    "__obj",
                    e.mb.loop(
                        e.seq(
                            e.let("__e2", e.call_m0(pv, "next")),
                            _match_ev(
                                e,
                                e.v("__e2"),
                                "__kb",
                                _throw(e, "type", _dyn(e, "expected a key")),
                                p(
                                    "key",
                                    e.seq(
                                        e.let("__k", text(e.v("__kb"))),
                                        e.let("__e3", e.call_m0(pv, "next")),
                                        e.let("__mv", read_ref("vref", e.v("__e3"))),
                                        e.call_m(e.v("__out"), "put", e.tup(key_value(e.v("__k")), e.v("__mv"))),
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
    true = e.lower(e.mb.as_(e.b(True), e.mb.types_bool()))
    option_t = e.call(e.mb.types_option(), _lo(e, "et"))
    option_read = _match_ev(
        e,
        ev,
        "__x",
        e.call_m(option_t, "some", read_ref("elem", ev, true)),
        p("null", e.call_m(option_t, "none", e.tup())),
        p("error", _bad_json(e, e.v("__x"))),
    )
    nested_option_read = scalar(
        "object_begin",
        "the element object of a nested option",
        lambda _x: e.mb.labeled(
            "__v",
            e.seq(
                e.let("__e2", e.call_m0(pv, "next")),
                _match_ev(
                    e,
                    e.v("__e2"),
                    "__kb",
                    _throw(e, "type", _dyn(e, "expected the element key")),
                    p(
                        "key",
                        e.if_only(
                            e.not_(e.eq(text(e.v("__kb")), e.s("element"))),
                            _throw(e, "type", _dyn(e, "expected the element key")),
                        ),
                    ),
                    p("error", _bad_json(e, e.v("__kb"))),
                ),
                e.let("__e3", e.call_m0(pv, "next")),
                e.let(
                    "__ov",
                    _match_ev(
                        e,
                        e.v("__e3"),
                        "__x",
                        e.call_m(option_t, "some", read_ref("elem", e.v("__e3"), true)),
                        p("null", e.call_m(option_t, "none", e.tup())),
                        p("error", _bad_json(e, e.v("__x"))),
                    ),
                ),
                _expect(e, e.call_m0(pv, "next"), "object_end", "the end of the element object"),
                e.mb.return_to("__v", e.v("__ov")),
            ),
        ),
    )
    named_read = e.call(graft(e, e.v("fn")), e.tup(pv, ev))

    def code(expr):
        return _ret_code(e, staged_in(e, expr))

    def int_case():
        """Binds the bounds of the integer type from the ref and reads."""
        chain = _panic(e, e.s("no integer type has that width"))
        for (signed, bits), (tname, lo, hi) in reversed(list(INT_BOUNDS.items())):
            cond = e.if_else(
                e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
                e.mb.as_(e.b(False), e.mb.types_bool()),
            )
            bounded = lo is not None
            chain = e.if_else(
                cond,
                e.seq(
                    e.let("it", e.mb.builtin("types", tname)),
                    e.let("is_ulong", e.mb.as_(e.b(tname == "ulong"), e.mb.types_bool())),
                    e.let("bounded", e.mb.as_(e.b(bounded), e.mb.types_bool())),
                    e.let("lo", e.mb.as_(e.n(lo if bounded else 0), e.mb.types_long())),
                    e.let("hi", e.mb.as_(e.n(hi if bounded else 0), e.mb.types_long())),
                    code(scalar("number", "an integer", int_value)),
                ),
                chain,
            )
        return chain

    def float_case():
        chain = _panic(e, e.s("no float type has that width"))
        for bits in [64, 32]:
            chain = e.if_else(
                e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                code(scalar("number", "a number", float_value(bits == 32))),
                chain,
            )
        return chain

    _cf_impl(
        e,
        top,
        "gen_read_ref_b",
        "model_json_dynamic.gen_read_ref",
        body(
            e,
            *_args(
                e,
                "gen_read_ref",
                [("codec", _codec_spec(e)), ("ref", _tm_spec(e, "ref")), ("p", None), ("ev", None), ("nested", "bool")],
            ),
            e.let("ubyte_t", e.mb.builtin("types", "ubyte")),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__r",
                None,
                p("bool", code(scalar("bool", "a boolean", lambda x: x))),
                p("int", int_case()),
                p("float", float_case()),
                p("string", code(scalar("string", "a string", text))),
                p("bytes", code(bytes_read)),
                p(
                    "list",
                    e.seq(
                        e.let("elem", e.fld(e.v("__r"), "elem")),
                        e.let("et", e.call_m(_graph(e), "type_of", e.v("elem"))),
                        code(list_read),
                    ),
                ),
                p(
                    "map",
                    e.seq(
                        e.let("kref", e.fld(e.v("__r"), "key")),
                        e.let("vref", e.fld(e.v("__r"), "value")),
                        e.let("kbt", e.call_m(_graph(e), "boxed", e.v("kref"))),
                        e.let("vbt", e.call_m(_graph(e), "boxed", e.v("vref"))),
                        e.let("kstr", variant_is(e, e.call_m0(e.v("kref"), "view"), "string")),
                        code(map_read),
                    ),
                ),
                p(
                    "option",
                    e.seq(
                        e.let("elem", e.fld(e.v("__r"), "elem")),
                        e.let("et", e.call_m(_graph(e), "type_of", e.v("elem"))),
                        e.if_else(e.v("nested"), code(nested_option_read), code(option_read)),
                    ),
                ),
                p(
                    "named",
                    e.seq(
                        e.let(
                            "fn",
                            cv_of(
                                e, code_none(e, loc(e)), e.call_m(e.v("codec"), "reader", e.fld(e.v("__r"), "handle"))
                            ),
                        ),
                        code(named_read),
                    ),
                ),
            ),
        ),
    )


# --- runtime helpers, the codec and the build ---


def _runtime(e, top):
    """The runtime functions generated code calls: `utf8`, `text`, `skip`, `expect_end`, and the number parsers
    `parse_long`, `parse_ulong`, `parse_double` over the host's (a builtin's function value cannot be lifted into
    generated code; a module function's can)."""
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
    err_t = e.lower(e.v("err_t"))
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
                                e.rec(p("code", e.s("utf8")), p("detail", e.cat(e.s("text that is not UTF-8")))), err_t
                            )
                        ),
                    ),
                )
            ),
        ),
        throws=True,
    )
    pv = e.mb.field(e.v("arg"), e.n(0))

    def throw(code, text):
        return e.mb.throw_(e.mb.as_(e.rec(p("code", e.s(code)), p("detail", e.cat(e.s(text)))), err_t))

    def bad(code_expr):
        return e.mb.throw_(
            e.mb.as_(
                e.rec(
                    p("code", e.s("json")), p("detail", e.cat(e.s("malformed JSON ("), e.to_str(code_expr), e.s(")")))
                ),
                err_t,
            )
        )

    deeper = e.mb.set(e.v("__depth"), e.mb.operator_add(e.v("__depth"), e.int_of(1)))
    shallower = e.seq(
        e.mb.set(e.v("__depth"), e.mb.operator_sub(e.v("__depth"), e.int_of(1))),
        e.if_only(e.eq(e.v("__depth"), e.int_of(0)), e.mb.return_label("__skip")),
    )
    container = e.seq(
        e.let("__depth", e.int_of(1)),
        e.mb.labeled(
            "__skip",
            e.mb.loop(
                e.seq(
                    e.let("__e2", e.call_m0(pv, "next")),
                    e.match_of(
                        e.v("__e2"),
                        "__x",
                        e.seq(),
                        p("object_begin", deeper),
                        p("array_begin", deeper),
                        p("object_end", shallower),
                        p("array_end", shallower),
                        p("end", throw("json", "unexpected end of input")),
                        p("error", bad(e.v("__x"))),
                    ),
                )
            ),
        ),
    )
    _func(
        e,
        top,
        "skip",
        e.tup(e.fld(e.v("jd"), "parser", "type"), e.fld(e.v("jd"), "event", "type")),
        None,
        e.match_of(
            e.mb.field(e.v("arg"), e.n(1)),
            "__x",
            e.seq(),
            p("object_begin", container),
            p("array_begin", container),
            p("end", throw("json", "unexpected end of input")),
            p("error", bad(e.v("__x"))),
        ),
        throws=True,
    )
    # the parser reports data after the document as its error 4: `trailing` here
    _func(
        e,
        top,
        "expect_end",
        e.fld(e.v("jd"), "parser", "type"),
        None,
        e.match_of(
            e.call_m0(e.v("arg"), "next"),
            "__x",
            throw("trailing", "data after the document"),
            p("end", e.seq()),
            p(
                "error",
                e.if_else(e.eq(e.v("__x"), e.int_of(4)), throw("trailing", "data after the document"), bad(e.v("__x"))),
            ),
        ),
        throws=True,
    )


def _options(e, top):
    """The options record type and `options`/`defaults`."""
    fields = [p(name, e.mb.types_bool() if spec == "bool" else _str(e)) for name, spec in OPTION_FIELDS]
    top.append(e.let("options_r", e.call_m(e.v("d"), "record", e.s("model-json options"))))
    top.append(e.call_m(e.v("options_r"), "impl", e.rec(*fields)))
    top.append(e.let("options_t", e.fld(e.v("options_r"), "type")))
    _func(
        e,
        top,
        "options",
        e.rec(*fields),
        e.v("options_t"),
        e.seq(
            e.if_only(
                e.not_(
                    e.if_else(
                        e.eq(e.fld(e.v("arg"), "union"), e.s(UNION_TAGGED)),
                        e.mb.as_(e.b(True), e.mb.types_bool()),
                        e.eq(e.fld(e.v("arg"), "union"), e.s(UNION_ADJACENT)),
                    )
                ),
                _panic(e, e.s("the union option is tagged or adjacent, not "), e.fld(e.v("arg"), "union")),
            ),
            e.if_only(
                e.not_(
                    e.if_else(
                        e.eq(e.fld(e.v("arg"), "unknown_keys"), e.s(UNKNOWN_REJECT)),
                        e.mb.as_(e.b(True), e.mb.types_bool()),
                        e.eq(e.fld(e.v("arg"), "unknown_keys"), e.s(UNKNOWN_IGNORE)),
                    )
                ),
                _panic(e, e.s("the unknown_keys option is reject or ignore, not "), e.fld(e.v("arg"), "unknown_keys")),
            ),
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


def _codec_obj(e, top):
    value_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_value())
    type_map_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    top.append(e.let("codec", e.def_object(e.v("d"), "model-json codec")))
    top.append(
        e.object_impl(
            e.v("codec"),
            e.rec(
                p("graph", e.fld(e.v("tmd"), "graph", "type")),
                p("options", e.v("options_t")),
                p("writers", value_map_t),
                p("readers", value_map_t),
                p("partials", type_map_t),
            ),
        )
    )
    _getters(e, top, "codec", [("graph", e.fld(e.v("tmd"), "graph", "type")), ("options", e.v("options_t"))])

    def lookup_in(map_name, what):
        return gen.map_lookup(
            e, _in(e, map_name), e.call_m0(e.v("arg"), "id"), _panic(e, e.s(what + " is not of this codec's model"))
        )

    _method(e, top, "codec", "writer", _tm(e, "handle", "type"), e.mb.eval_value(), lookup_in("writers", "the type"))
    _method(e, top, "codec", "reader", _tm(e, "handle", "type"), e.mb.eval_value(), lookup_in("readers", "the type"))
    _method(e, top, "codec", "partial", _tm(e, "handle", "type"), e.mb.eval_type(), lookup_in("partials", "the type"))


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

    def key_of(h):
        return e.mb.as_(e.call_m0(h, "id"), e.mb.types_constkey())

    def gen_body(name, *extra):
        """A generated function's body over the codec, the handle and the parameters."""
        return gen.gen_body(e, name, e.lower(e.v("h")), *extra)

    _func(
        e,
        top,
        "build",
        e.rec(p("graph", e.fld(e.v("tmd"), "graph", "type")), p("options", e.v("options_t"))),
        t(e, "codec"),
        e.seq(
            e.let("g", e.fld(e.v("arg"), "graph")),
            e.let("model", e.call_m0(e.v("g"), "model")),
            e.let("d0", e.define()),
            e.let("fb_t", e.call(typeof, e.call_m(e.v("d0"), "func", e.s("model-json probe")))),
            e.let("dc", e.define()),
            e.let("writers", e.call_m(value_map_t, "new", e.rec())),
            e.let("readers", e.call_m(value_map_t, "new", e.rec())),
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
                    e.push(e.v("hs"), e.v("h")),
                    e.push(e.v("wbs"), e.v("wb")),
                    e.push(e.v("rbs"), e.v("rb")),
                    e.match_of(
                        e.call_m0(e.v("h"), "kind"),
                        "__k",
                        e.seq(),
                        p(
                            "record",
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
                    e.lower(e.fld(e.v("codec"), "new")),
                    e.rec(
                        p("graph", e.v("g")),
                        p("options", e.fld(e.v("arg"), "options")),
                        p("writers", e.v("writers")),
                        p("readers", e.v("readers")),
                        p("partials", e.v("partials")),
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
                            p(
                                "impl_body",
                                gen_body("gen_write", e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))),
                            ),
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
                            p(
                                "impl_body",
                                gen_body("gen_read", e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))),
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


def _write_read(e, top):
    """`write((codec, handle, value))` and `read((codec, handle, text))`."""
    _cf_impl(
        e,
        top,
        "write_b",
        "model_json_dynamic.write",
        body(
            e,
            *_args(
                e, "model_json_dynamic.write", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("v", None)]
            ),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "writer", e.v("h")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__w",
                        e.seq(
                            e.let("__wr", e.call(_up(e, e.fld(e.v("jd"), "writer", "new")), e.tup())),
                            e.call(graft(e, e.v("fn")), e.tup(e.v("__wr"), graft(e, e.v("v")))),
                            e.mb.return_to("__w", e.call_m0(e.v("__wr"), "text")),
                        ),
                    ),
                ),
            ),
        ),
    )
    _cf_impl(
        e,
        top,
        "read_b",
        "model_json_dynamic.read",
        body(
            e,
            *_args(
                e, "model_json_dynamic.read", [("codec", _codec_spec(e)), ("h", _tm_spec(e, "handle")), ("text", None)]
            ),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "reader", e.v("h")))),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__r",
                        e.seq(
                            e.let(
                                "__rd",
                                e.call(
                                    _up(e, e.fld(e.v("jd"), "reader", "new")),
                                    e.rec(p("bytes", _rt(e, "utf8", graft(e, e.v("text")))), p("pos", e.int_of(0))),
                                ),
                            ),
                            e.let("__p", e.call(_up(e, e.fld(e.v("jd"), "parser", "new")), e.v("__rd"))),
                            e.let("__ev", e.call_m0(e.v("__p"), "next")),
                            e.let("__v", e.call(graft(e, e.v("fn")), e.tup(e.v("__p"), e.v("__ev")))),
                            _rt(e, "expect_end", e.v("__p")),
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
    top.append(e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)))
    top.append(e.let("jd", e.import_local("jd", "json-dynamic.atz")))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("err_r", e.call_m(e.v("d"), "record", e.s("model-json error"))))
    top.append(e.call_m(e.v("err_r"), "impl", e.rec(p("code", _str(e)), p("detail", _str(e)))))
    top.append(e.let("err_t", e.fld(e.v("err_r"), "type")))
    _options(e, top)
    _runtime(e, top)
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
    _build(e, top)
    _write_read(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("codec", e.rec(p("type", t(e, "codec")))),
                p("error", e.rec(p("type", e.v("err_t")))),
                p("options", e.v("options")),
                p("defaults", e.v("defaults")),
                p("build", e.v("build")),
                p("write", e.fld(e.v("write_b"), "func")),
                p("read", e.fld(e.v("read_b"), "func")),
            )
        )
    )
    return top
