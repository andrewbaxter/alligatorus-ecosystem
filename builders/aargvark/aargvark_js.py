"""aargvark-js.atz: aargvark.atz's layer for the js target (js-es2020.atz): the spec's types laid out as js types, and
js functions parsing a command line, splitting a typed line (aargvark-line.atz), rendering results as text
(aargvark-text.atz), and node's entry point.

`build({spec})` (a host function over a finished spec) yields `{layout, parser, parse, line, help, error, complete,
debug, debug_line, main}`:
- `layout`: the spec's types (types.py) as js types: a struct is a js object type named as it (`h_object`, its
  fields by name: a plain js object, made by converting a record literal), a union or enum a tagged union
  (`{tag, value}`; an enum's choices carry `undefined`), a list a js array, an option the tagged union of `some`
  and `none` (`undefined`), a map a js `Map` (keys compared by value: strings, numbers, bools), a string a js
  string, ints of up to 32 bits and floats numbers, 64-bit ints bigints; `layout.type(decl)` and
  `layout.type_of(vt)` give them, `layout.ctor(member)` a variant's constructor (a declaration value);
- `parser`: aargvark.atz's parser over this layer (the parse state is the js object type `<root> parse state`);
- `parse`: `(tokens, mode) -> aargvark_result` (tokens a js array of strings);
- `line`: `(text, cursor) -> aargvark_line_result`, aargvark-line.atz's split (a readline app's input);
- `help`: `(help, color) -> string`, `error`: `(command, tokens, error) -> string`, `complete`: `(candidates) ->
  string`, aargvark-text.atz's renderings (`color` a bool: ANSI styling);
- `debug`: `(result) -> string` and `debug_line`: `(line_result) -> string`, aargvark-text.atz's value text;
- `main`: `() -> <root struct>`, node's entry point, the Rust crate's `vark()`: the arguments are
  `process.argv.slice(2)`; with `AARGVARK_COMPLETE=empty|partial` the arguments after the first are completed and
  the candidates printed one per line (exit 0; any other value of the variable is an error, exit 1); otherwise they
  are parsed: the root's value is returned, help is printed to stdout (styled when stdout is a terminal and
  `NO_COLOR` is unset) and the process exits 0, an error is reported on stderr and it exits 1.
Each function is a dependency (`func_declare`), defined in a module where it is first used.

The ops: strings are js strings (`length`, `String.prototype`'s `charCodeAt`, `indexOf`, `slice`, `split` and
`startsWith` called over the string, `===`, `+`; a token's string is stored as it is); lists are read with `length`
and `at`, maps by `Array.from` of their keys and values; integers are parsed exactly by `BigInt` (the token's syntax
checked before), range-checked as bigints and made numbers up to 32 bits; floats by `Number` (`Math.fround` for 32
bits); numbers are written by `String`; `take` is the value itself (js values are references).
"""

from ..eco_mb import p
from ..model import model_json, model_json_js as mjj
from ..model.gen import map_lookup
from ..target_mb import as_object, code_none, cv_of, errs_t, graft, set_func, t
from . import aargvark, aargvark_line, aargvark_text, parser
from .syntax import MODES, T_ERROR, T_HELP, T_LINE_RESULT, T_MODE, T_RESULT, panic

FILE = "aargvark-js.atz"
JS_FILE = "js-es2020.atz"

# The String.prototype methods the ops call: binding, method, parameter types (js type names), result type.
STRING_METHODS = [
    ("s_code_at", "charCodeAt", ["string", "number"], "number"),
    ("s_index_of", "indexOf", ["string", "string"], "number"),
    ("s_slice", "slice", ["string", "number", "number"], "string"),
    ("s_split", "split", ["string", "string"], "strs_t"),
    ("s_starts_with", "startsWith", ["string", "string"], "bool"),
]


def _jty(e, name):
    """A js type at the module level: a js.atz type, or a binding of this module."""
    if name in ("number", "string", "bool", "bigint", "void"):
        return mjj._js(e, name)
    return e.v(name)


def _declarations(e, top):
    string, number, bigint = (mjj._js(e, n) for n in ["string", "number", "bigint"])
    top.append(e.let("strs_t", mjj._jsk(e, "array", p("elem", string))))
    for bind, method, params, ret in STRING_METHODS:
        ty_ = mjj._fn_t(e, [_jty(e, x) for x in params], _jty(e, ret))
        top.append(
            e.let(bind, mjj._jsk(e, "global_fn", p("name", e.s("String.prototype." + method + ".call")), p("ty", ty_)))
        )
    undefined, bool_ = mjj._js(e, "undefined"), mjj._js(e, "bool")
    for bind, members in [
        ("env_t", [("set", string), ("unset", undefined)]),
        ("tty_t", [("tty", bool_), ("unset", undefined)]),
    ]:
        top.append(e.let(bind, mjj._jsk(e, "union", *[p(k, ty_) for k, ty_ in members])))
    for bind, name, ty_ in [
        ("argv_from", "process.argv.slice", mjj._fn_t(e, [number], e.v("strs_t"))),
        ("tokens_from", "Array.prototype.slice.call", mjj._fn_t(e, [e.v("strs_t"), number], e.v("strs_t"))),
        ("env_complete", "process.env.AARGVARK_COMPLETE", e.v("env_t")),
        ("env_no_color", "process.env.NO_COLOR", e.v("env_t")),
        ("out_tty", "process.stdout.isTTY", e.v("tty_t")),
        ("out_write", "process.stdout.write", mjj._fn_t(e, [string], bool_)),
        ("err_write", "process.stderr.write", mjj._fn_t(e, [string], bool_)),
        ("exit", "process.exit", mjj._fn_t(e, [number], mjj._js(e, "void"))),
        ("big_of", "BigInt", mjj._fn_t(e, [string], bigint)),
        ("num_of", "Number", mjj._fn_t(e, [string], number)),
        ("num_of_big", "Number", mjj._fn_t(e, [bigint], number)),
        ("num_text", "String", mjj._fn_t(e, [number], string)),
        ("big_text", "String", mjj._fn_t(e, [bigint], string)),
        ("fround", "Math.fround", mjj._fn_t(e, [number], number)),
    ]:
        top.append(e.let(bind, mjj._jsk(e, "global_fn", p("name", e.s(name)), p("ty", ty_))))


# --- the layout: the spec's types as js types ---


def _jsh(e, name, *fields):
    """js.atz's host form `name` over a record of `fields`, in a host body one stage below the module."""
    return e.call(e.lower(mjj._js(e, name)), e.rec(*fields))


def _keyed(e, key, ty_):
    return e.rec(p("key", e.mb.as_(key, e.mb.types_constkey())), p("ty", ty_))


def _keyed_t(e):
    return e.rec(p("key", e.mb.types_constkey()), p("ty", e.mb.eval_type()))


def _named_t(e):
    return e.rec(p("name", e.mb.types_string()), p("ty", e.mb.eval_type()))


def _fn_h(e, params, ret):
    return _jsh(
        e,
        "h_fn",
        p("params", e.list_new(e.mb.eval_type(), *params)),
        p("ret", ret),
        p("throws", e.opt_none(e.mb.eval_type())),
    )


# A map's pieces: its `Map` type, its entry (the js pair `[key, value]`, a record of the key at 0 and the value at
# 1), and the declarations making one (`new Map()`) and listing its entries (`Array.from`, in insertion order).
MAPS = [("type", "eval_type"), ("entry", "eval_type"), ("new", "eval_value"), ("entries", "eval_value")]


def _layout(e, top):
    """The layout object: the js type of each declared type and of each variant's constructor by id, and the map
    pieces made so far by the value type's text."""
    vt_t = e.fld(e.v("ag"), "vt", "type")
    top.append(e.let("mapparts_r", e.call_m(e.v("d"), "record", e.s("aargvark js map"))))
    top.append(e.call_m(e.v("mapparts_r"), "impl", e.rec(*[p(n, getattr(e.mb, k)()) for n, k in MAPS])))
    mapparts_t = e.fld(e.v("mapparts_r"), "type")
    top.append(e.let("layout", e.def_object(e.v("d"), "aargvark js layout")))
    type_map = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    top.append(
        e.object_impl(
            e.v("layout"),
            e.rec(
                p("types", type_map),
                p("variants", type_map),
                p("maps", e.map_type(e.mb.types_constkey(), mapparts_t)),
            ),
        )
    )

    def m(name, arg_t, ret, body_):
        parser.method(e, top, "layout", name, arg_t, ret, body_)

    inner = lambda name: e.fld(e.v("inner"), name)
    for name, map_name, arg_t, what in [
        ("type", "types", e.fld(e.v("ag"), "decl", "type"), "the type"),
        ("variant_type", "variants", e.fld(e.v("ag"), "member", "type"), "the variant"),
    ]:
        m(
            name,
            arg_t,
            e.mb.eval_type(),
            map_lookup(e, inner(map_name), e.call_m0(e.v("arg"), "id"), panic(e, e.s(what + " is not of this layout"))),
        )
    m(
        "ctor",
        e.fld(e.v("ag"), "member", "type"),
        e.mb.eval_value(),
        e.seq(e.ret(e.call(e.mb.eval_lower_empty(), e.call_m(e.v("outer"), "variant_type", e.v("arg"))))),
    )
    of = lambda ref: e.call_m(e.v("outer"), "type_of", ref)
    js_t = lambda name: e.mb.as_(e.lower(mjj._js(e, name)), e.mb.eval_type())
    m(
        "type_of",
        vt_t,
        e.mb.eval_type(),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__r",
                    None,
                    p("bool", js_t("bool")),
                    p("string", js_t("string")),
                    p("int", e.if_else(e.eq(e.fld(e.v("__r"), "bits"), e.int_of(64)), js_t("bigint"), js_t("number"))),
                    p("float", js_t("number")),
                    p("list", _jsh(e, "h_array", p("elem", of(e.fld(e.v("__r"), "elem"))))),
                    p(
                        "option",
                        _jsh(
                            e,
                            "h_tagged",
                            p(
                                "variants",
                                e.list_new(
                                    _keyed_t(e),
                                    _keyed(e, e.s("some"), of(e.fld(e.v("__r"), "elem"))),
                                    _keyed(e, e.s("none"), js_t("undefined")),
                                ),
                            ),
                        ),
                    ),
                    p("map", e.fld(e.call_m(e.v("outer"), "map", e.v("arg")), "type")),
                    p("named", e.call_m(e.v("outer"), "type", e.fld(e.v("__r"), "decl"))),
                )
            )
        ),
    )
    text = e.call(e.lower(e.fld(e.v("ag"), "vt_text")), e.v("arg"))
    part = lambda name: e.match_of(
        e.call_m0(e.v("arg"), "view"),
        "__r",
        panic(e, e.s("not a map: "), e.v("__text")),
        p("map", of(e.fld(e.v("__r"), name))),
    )
    global_fn = lambda name, ty_: _jsh(e, "global_fn", p("name", e.s(name)), p("ty", ty_))
    m(
        "map",
        vt_t,
        mapparts_t,
        parser.body(
            e,
            e.let("__text", text),
            e.let("__k", e.mb.as_(e.v("__text"), e.mb.types_constkey())),
            e.if_only(
                e.call_m(inner("maps"), "has", e.v("__k")), parser.ret_m(e, e.call_m(inner("maps"), "get", e.v("__k")))
            ),
            e.let("__kt", part("key")),
            e.let("__vt", part("value")),
            e.let("__mt", _jsh(e, "h_object", p("name", e.s("Map")))),
            e.let("__me", _jsh(e, "h_record_declare", p("name", e.s("Map entry")))),
            _jsh(
                e,
                "h_record_impl",
                p("rec", e.v("__me")),
                p("fields", e.list_new(_keyed_t(e), _keyed(e, e.n(0), e.v("__kt")), _keyed(e, e.n(1), e.v("__vt")))),
            ),
            _jsh(
                e,
                "h_members",
                p("object", e.v("__mt")),
                p("fields", e.list_new(_named_t(e), e.rec(p("name", e.s("size")), p("ty", js_t("number"))))),
                p(
                    "methods",
                    e.list_new(
                        _named_t(e),
                        e.rec(p("name", e.s("set")), p("ty", _fn_h(e, [e.v("__kt"), e.v("__vt")], e.v("__mt")))),
                        e.rec(p("name", e.s("has")), p("ty", _fn_h(e, [e.v("__kt")], js_t("bool")))),
                    ),
                ),
            ),
            e.let(
                "__mp",
                e.mb.as_(
                    e.rec(
                        p(
                            "type",
                            e.v("__mt"),
                        ),
                        p(
                            "new",
                            global_fn(
                                "Map",
                                _jsh(
                                    e,
                                    "h_ctor",
                                    p("params", e.list_new(e.mb.eval_type())),
                                    p("ret", e.v("__mt")),
                                    p("throws", e.opt_none(e.mb.eval_type())),
                                ),
                            ),
                        ),
                        p("entry", e.v("__me")),
                        p(
                            "entries",
                            global_fn(
                                "Array.from", _fn_h(e, [e.v("__mt")], _jsh(e, "h_array", p("elem", e.v("__me"))))
                            ),
                        ),
                    ),
                    e.lower(mapparts_t),
                ),
            ),
            e.call_m(inner("maps"), "put", e.tup(e.v("__k"), e.v("__mp"))),
            parser.ret_m(e, e.v("__mp")),
        ),
    )
    m("types_map", e.tup(), type_map, e.seq(e.ret(inner("types"))))
    m("variants_map", e.tup(), type_map, e.seq(e.ret(inner("variants"))))


def _layout_new(e, top):
    """`layout_new(decls)`: every declared type's js type made first (so members may name any of them), then the
    structs' fields and the unions' and enums' variants given, and each variant's constructor type recorded."""
    lay = e.v("__lay")
    js_t = lambda name: e.mb.as_(e.lower(mjj._js(e, name)), e.mb.eval_type())
    key = lambda x: e.mb.as_(e.call_m0(x, "id"), e.mb.types_constkey())
    set_func(
        e,
        top,
        "aargvark_js",
        "layout_new",
        e.list_type(e.fld(e.v("ag"), "decl", "type")),
        t(e, "layout"),
        e.seq(
            e.let("__types", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.foreach(
                e.v("arg"),
                "__d",
                e.call_m(
                    e.v("__types"),
                    "put",
                    e.tup(
                        key(e.v("__d")),
                        e.match_of(
                            e.call_m0(e.v("__d"), "kind"),
                            "__k",
                            _jsh(e, "h_tagged_declare", p("name", e.call_m0(e.v("__d"), "name"))),
                            p("struct", _jsh(e, "h_object", p("name", e.call_m0(e.v("__d"), "name")))),
                        ),
                    ),
                ),
            ),
            e.let(
                "__lay",
                e.call(
                    e.lower(e.fld(e.v("layout"), "new")),
                    e.rec(
                        p("types", e.v("__types")),
                        p("variants", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                        p("maps", e.map_new(e.mb.types_constkey(), e.lower(e.fld(e.v("mapparts_r"), "type")))),
                    ),
                ),
            ),
            e.foreach(
                e.v("arg"),
                "__d",
                e.seq(
                    e.let("__dt", e.call_m(lay, "type", e.v("__d"))),
                    e.match_of(
                        e.call_m0(e.v("__d"), "kind"),
                        "__k",
                        e.seq(
                            e.let("__vs", e.list_new(_keyed_t(e))),
                            e.foreach(
                                e.call_m0(e.v("__d"), "members"),
                                "__m",
                                e.push(
                                    e.v("__vs"),
                                    _keyed(
                                        e,
                                        e.call_m0(e.v("__m"), "name"),
                                        e.match_of(
                                            e.call_m0(e.v("__m"), "payload"),
                                            "__pl",
                                            None,
                                            p("some", e.call_m(lay, "type_of", e.v("__pl"))),
                                            p("none", js_t("undefined")),
                                        ),
                                    ),
                                ),
                            ),
                            _jsh(e, "h_tagged_impl", p("ty", e.v("__dt")), p("variants", e.v("__vs"))),
                            e.foreach(
                                e.call_m0(e.v("__d"), "members"),
                                "__m",
                                e.call_m(
                                    e.call_m0(lay, "variants_map"),
                                    "put",
                                    e.tup(
                                        key(e.v("__m")),
                                        _jsh(
                                            e,
                                            "h_variant",
                                            p("ty", e.v("__dt")),
                                            p("key", e.mb.as_(e.call_m0(e.v("__m"), "name"), e.mb.types_constkey())),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        p(
                            "struct",
                            e.seq(
                                e.let("__fs", e.list_new(_named_t(e))),
                                e.foreach(
                                    e.call_m0(e.v("__d"), "members"),
                                    "__m",
                                    e.push(
                                        e.v("__fs"),
                                        e.rec(
                                            p("name", e.call_m0(e.v("__m"), "name")),
                                            p("ty", e.call_m(lay, "type_of", e.call_m0(e.v("__m"), "type"))),
                                        ),
                                    ),
                                ),
                                _jsh(
                                    e,
                                    "h_members",
                                    p("object", e.v("__dt")),
                                    p("fields", e.v("__fs")),
                                    p("methods", e.list_new(_named_t(e))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(lay),
        ),
        exc=errs_t(e),
    )


# --- the ops ---


def _op_bodies(e):
    """The ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(e, e.v(name))

    def code(expr):
        return mjj._code(e, expr)

    def method(bind, *args_):
        values = [v(x) for x in args_]
        return code(e.call(mjj._up(e, e.v(bind)), values[0] if len(values) == 1 else e.tup(*values)))

    def mapparts(name):
        return e.fld(e.call_m(e.v("g"), "map", e.v("ref")), name)

    def entry_at(component):
        return e.seq(
            e.let("__fn", cv_of(e, code_none(e, mjj._loc(e)), mjj._declared(e, mapparts("entries")))),
            code(e.mb.field(e.call_m(e.call(graft(e, e.v("__fn")), v("m")), "at", v("i")), e.n(component))),
        )

    is64 = e.match_of(
        mjj._view(e),
        "__r",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        p("int", e.eq(e.fld(e.v("__r"), "bits"), e.int_of(64))),
    )
    return {
        "str": code(e.mb.as_(e.lower(e.v("text")), mjj._jt(e, "string"))),
        "str_len": code(e.fld(v("s"), "length")),
        "code_at": method("s_code_at", "s", "i"),
        "index_of": method("s_index_of", "s", "x"),
        "slice": method("s_slice", "s", "from", "to"),
        "split": method("s_split", "s", "x"),
        "starts_with": method("s_starts_with", "s", "x"),
        "str_eq": code(e.eq(v("s"), v("x"))),
        "cat": code(e.mb.operator_add(v("s"), v("x"))),
        "str_value": code(v("s")),
        "list_new": e.seq(
            e.let("__lt", e.call_m(e.v("g"), "type_of", e.v("ref"))), code(e.mb.as_(e.tup(), e.lower(e.v("__lt"))))
        ),
        "list_len": code(e.fld(v("l"), "length")),
        "list_at": code(e.call_m(v("l"), "at", v("i"))),
        "map_new": e.seq(*mjj._call_value(e, mjj._declared(e, mapparts("new")), e.tup())),
        "map_put": code(parser.stmt(e, e.call(e.fld(v("m"), "set"), e.tup(v("k"), v("v"))))),
        "map_has": code(e.call(e.fld(v("m"), "has"), v("k"))),
        "map_len": code(e.fld(v("m"), "size")),
        "map_key_at": entry_at(0),
        "map_value_at": entry_at(1),
        "parse_int": _parse_int_body(e),
        "parse_float": _parse_float_body(e),
        "num_text": e.if_else(is64, method("big_text", "v"), method("num_text", "v")),
        "some": e.seq(*mjj._variant_call(e, mjj._option_t(e), "some", v("v"))),
        "none": e.seq(*mjj._variant_call(e, mjj._option_t(e), "none", e.tup())),
        "variant": e.seq(
            *mjj._call_value(
                e, e.call(e.eval_builtin("value_empty"), e.call_m(e.v("g"), "variant_type", e.v("vr"))), v("pl")
            )
        ),
        "take": code(v("v")),
        "borrow": code(v("v")),
    }


def _ops(e, top):
    parser.layer_ops(e, top, "aargvark_js", _op_bodies(e))


# The functions `build` yields, by name (each bound `<name>_dep` there).
EXPORTED_FNS = ["parse", "line", "help", "error", "complete", "debug", "debug_line", "main"]


def _option_fns(e):
    """Host statements binding `__somef` and `__nonef`, the code values of the ref's option constructors."""
    out = []
    for key in ["some", "none"]:
        vt = e.call(
            e.lower(mjj._js(e, "h_variant")),
            e.rec(p("ty", mjj._option_t(e)), p("key", e.mb.as_(e.s(key), e.mb.types_constkey()))),
        )
        out.append(
            e.let("__" + key + "f", cv_of(e, code_none(e, mjj._loc(e)), e.call(e.eval_builtin("value_empty"), vt)))
        )
    return out


def _parse_int_body(e):
    """The integer of the ref's width in the token `s` (its syntax checked): an option, none when out of range."""

    def snippet(signed, bits):
        lo_, hi = mjj._int_bounds(e, signed, bits)
        b = e.v("__b")
        value = b if bits == 64 else e.call(mjj._up(e, e.v("num_of_big")), b)
        return mjj._code(
            e,
            e.mb.labeled(
                "__pi",
                e.seq(
                    e.let("__b", e.call(mjj._up(e, e.v("big_of")), graft(e, e.v("s")))),
                    e.if_only(
                        e.if_else(
                            e.mb.operator_lt(b, lo_), e.mb.as_(e.b(True), mjj._jt(e, "bool")), e.mb.operator_gt(b, hi)
                        ),
                        e.mb.return_to("__pi", e.call(graft(e, e.v("__nonef")), e.tup())),
                    ),
                    e.mb.return_to("__pi", e.call(graft(e, e.v("__somef")), value)),
                ),
            ),
        )

    chain = e.mb.panic(e.s("aargvark-js: no integer type has that width"))
    for signed in [True, False]:
        for bits in [8, 16, 32, 64]:
            cond = e.if_else(
                e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
                e.mb.as_(e.b(False), e.mb.types_bool()),
            )
            chain = e.if_else(cond, snippet(signed, bits), chain)
    return e.seq(
        *_option_fns(e),
        e.match_of(
            mjj._view(e), "__r", e.mb.panic(e.s("aargvark-js: parse_int of a ref that is not an int")), p("int", chain)
        ),
    )


def _parse_float_body(e):
    number = e.call(mjj._up(e, e.v("num_of")), graft(e, e.v("s")))
    return e.seq(
        *_option_fns(e),
        e.match_of(
            mjj._view(e),
            "__r",
            e.mb.panic(e.s("aargvark-js: parse_float of a ref that is not a float")),
            p(
                "float",
                e.if_else(
                    e.eq(e.fld(e.v("__r"), "bits"), e.int_of(32)),
                    mjj._code(e, e.call(graft(e, e.v("__somef")), e.call(mjj._up(e, e.v("fround")), number))),
                    mjj._code(e, e.call(graft(e, e.v("__somef")), number)),
                ),
            ),
        ),
    )


def _node_main(e):
    """The node entry point's body: the Rust crate's `vark()`. With `AARGVARK_COMPLETE` (`empty` or `partial`) the
    arguments after the first are completed and the candidates printed, exit 0; else they are parsed: the value is
    returned, help printed to stdout (styled when stdout is a terminal and `NO_COLOR` is unset) with exit 0, an error
    reported on stderr with exit 1. A `panic` follows each exit: `process.exit` does not return."""

    def mod(name):
        return e.lower(e.lower(e.v(name)))

    def loc(name):
        return e.lower(e.v(name))

    def s(text):
        return e.mb.as_(e.s(text), e.lower(e.lower(mjj._js(e, "string"))))

    def num(n):
        return e.mb.as_(e.n(n), e.lower(e.lower(mjj._js(e, "number"))))

    def write(stream, text):
        return parser.stmt(e, e.call(mod(stream), text))

    def exit_(code):
        return e.seq(e.call(mod("exit"), num(code)), e.call(mjj._jt(e, "panic"), s("aargvark: process.exit returned")))

    def mode(name):
        return e.call(loc("mode_" + name + "_c"), e.tup())

    false_ = e.mb.as_(e.b(False), e.lower(e.lower(mjj._js(e, "bool"))))
    color = e.match_of(
        mod("out_tty"),
        "__tty",
        None,
        p("tty", e.match_of(mod("env_no_color"), "__nc", None, p("set", false_), p("unset", e.v("__tty")))),
        p("unset", false_),
    )
    complete = e.seq(
        e.let(
            "__mode",
            e.if_else(
                e.eq(e.v("__m"), s("empty")),
                mode("complete_empty"),
                e.if_else(
                    e.eq(e.v("__m"), s("partial")),
                    mode("complete_partial"),
                    e.seq(write("err_write", s("Invalid value for AARGVARK_COMPLETE\n")), exit_(1)),
                ),
            ),
        ),
        e.let("__toks", e.mb.as_(e.call(mod("tokens_from"), e.tup(e.v("__args"), num(1))), loc("tokens_t"))),
        e.match_of(
            e.call(loc("parse_dep"), e.tup(e.v("__toks"), e.v("__mode"))),
            "__c",
            e.seq(),
            p("complete", write("out_write", e.call(loc("complete_dep"), e.v("__c")))),
        ),
        exit_(0),
    )
    run = e.match_of(
        e.call(loc("parse_dep"), e.tup(e.v("__args"), mode("run"))),
        "__r",
        None,
        p("value", e.mb.return_to("__nm", e.v("__r"))),
        p("help", e.seq(write("out_write", e.call(loc("help_dep"), e.tup(e.v("__r"), e.v("__color")))), exit_(0))),
        p(
            "error",
            e.seq(
                write(
                    "err_write",
                    e.call(
                        loc("error_dep"),
                        e.tup(
                            e.mb.as_(loc("root_name"), e.lower(e.lower(mjj._js(e, "string")))),
                            e.v("__args"),
                            e.v("__r"),
                        ),
                    ),
                ),
                exit_(1),
            ),
        ),
        p("complete", e.call(mjj._jt(e, "panic"), s("aargvark: a run parse completed"))),
    )
    return e.mb.labeled(
        "__nm",
        e.seq(
            e.let("__args", e.mb.as_(e.call(mod("argv_from"), num(2)), loc("tokens_t"))),
            e.let("__color", color),
            e.match_of(mod("env_complete"), "__m", None, p("set", complete), p("unset", run)),
        ),
    )


def _build(e, top):
    """`build({spec})`: the layout, the parse state's type, the parser, and the functions (declared, then their
    bodies given: the core's constant functions compose them)."""
    sp = e.v("sp")
    lay = e.v("lay")

    def jty(name):
        return e.mb.as_(e.lower(mjj._js(e, name)), e.mb.eval_type())

    def decl_type(name):
        return e.call_m(lay, "type", e.call_m(sp, "fixed", e.s(name)))

    def declare(prefix, params, ty_):
        return mjj.func_declare(e, e.cat(e.s(prefix), e.call_m0(e.call_m0(sp, "root"), "name")), params, ty_)

    def core_call(fn_expr, *params):
        return e.call(
            e.lower(e.lower(fn_expr)),
            e.tup(e.lower(e.v("pr")), model_json.ops_lowered(e, 2, list(parser.OPS)), *params),
        )

    def vt(tag, *args_):
        return e.call(e.lower(e.fld(e.v("ag"), "vt", tag)), args_[0] if args_ else e.tup())

    def fn_t(params, ret):
        return _fn_h(e, params, ret)

    def dep(name, prefix, params, ty_, body_):
        return [
            e.let(name + "_dep", declare(prefix, params, ty_)),
            _jsh(e, "func_impl", p("dep", e.v(name + "_dep")), p("body", body_)),
        ]

    member_t = _named_t(e)
    bodies = {
        "parse": e.stage(core_call(e.fld(e.v("ag"), "gen_parse"), e.v("tokens"), e.v("mode"))),
        "line": e.stage(core_call(e.fld(e.v("al"), "gen_line"), e.v("text"), e.v("cursor"))),
        "help": e.stage(core_call(e.fld(e.v("atx"), "gen_help_text"), e.v("help"), e.v("color"))),
        "error": e.stage(core_call(e.fld(e.v("atx"), "gen_error_text"), e.v("command"), e.v("tokens"), e.v("error"))),
        "complete": e.stage(core_call(e.fld(e.v("atx"), "gen_complete_text"), e.v("candidates"))),
        "debug": e.stage(core_call(e.fld(e.v("atx"), "gen_debug"), e.lower(e.v("result_ref")), e.v("value"))),
        "debug_line": e.stage(core_call(e.fld(e.v("atx"), "gen_debug"), e.lower(e.v("line_ref")), e.v("value"))),
        "main": e.stage(_node_main(e)),
    }
    set_func(
        e,
        top,
        "aargvark_js",
        "build",
        e.rec(p("spec", e.fld(e.v("ag"), "spec", "type"))),
        e.rec(
            p("layout", t(e, "layout")),
            p("parser", e.fld(e.v("ag"), "parser", "type")),
            *[p(name, e.mb.eval_value()) for name in EXPORTED_FNS],
        ),
        e.seq(
            e.let("sp", e.fld(e.v("arg"), "spec")),
            e.let("lay", e.call(e.lower(e.v("layout_new")), e.call_m0(sp, "decls"))),
            e.let(
                "state_t",
                _jsh(e, "h_object", p("name", e.cat(e.call_m0(e.call_m0(sp, "root"), "name"), e.s(" parse state")))),
            ),
            e.let("fields", e.list_new(member_t)),
            e.foreach(
                e.call_m0(sp, "state"),
                "__sf",
                e.push(
                    e.v("fields"),
                    e.rec(
                        p("name", e.fld(e.v("__sf"), "key")),
                        p("ty", e.call_m(lay, "type_of", e.fld(e.v("__sf"), "ref"))),
                    ),
                ),
            ),
            _jsh(
                e,
                "h_members",
                p("object", e.v("state_t")),
                p("fields", e.v("fields")),
                p("methods", e.list_new(member_t)),
            ),
            e.let(
                "pr",
                e.call(
                    e.lower(e.fld(e.v("ag"), "parser", "new")),
                    e.rec(
                        p("spec", sp),
                        p("target", as_object(e, lay)),
                        p("types", e.call_m0(lay, "types_map")),
                        p("state_t", e.mb.as_(e.v("state_t"), e.mb.eval_type())),
                        p("int_t", jty("number")),
                        p("str_t", jty("string")),
                        p("bool_t", jty("bool")),
                    ),
                ),
            ),
            e.let("tokens_t", e.call_m(lay, "type_of", vt("list", vt("string")))),
            e.let("result_ref", vt("named", e.call_m(sp, "fixed", e.s(T_RESULT)))),
            e.let("line_ref", vt("named", e.call_m(sp, "fixed", e.s(T_LINE_RESULT)))),
            e.let("root_name", e.call_m0(e.call_m0(sp, "root"), "name")),
            *[
                e.let(
                    "mode_" + m + "_c",
                    e.call_m(lay, "ctor", parser.variant_named(e, e.call_m(sp, "fixed", e.s(T_MODE)), m)),
                )
                for m in MODES
            ],
            *dep(
                "parse",
                "aargvark_parse_",
                ["tokens", "mode"],
                fn_t([e.v("tokens_t"), decl_type(T_MODE)], decl_type(T_RESULT)),
                bodies["parse"],
            ),
            *dep(
                "line",
                "aargvark_line_",
                ["text", "cursor"],
                fn_t([jty("string"), jty("number")], decl_type(T_LINE_RESULT)),
                bodies["line"],
            ),
            *dep(
                "help",
                "aargvark_help_text_",
                ["help", "color"],
                fn_t([decl_type(T_HELP), jty("bool")], jty("string")),
                bodies["help"],
            ),
            *dep(
                "error",
                "aargvark_error_text_",
                ["command", "tokens", "error"],
                fn_t([jty("string"), e.v("tokens_t"), decl_type(T_ERROR)], jty("string")),
                bodies["error"],
            ),
            *dep(
                "complete",
                "aargvark_complete_text_",
                ["candidates"],
                fn_t([e.v("tokens_t")], jty("string")),
                bodies["complete"],
            ),
            *dep("debug", "aargvark_debug_", ["value"], fn_t([decl_type(T_RESULT)], jty("string")), bodies["debug"]),
            *dep(
                "debug_line",
                "aargvark_debug_line_",
                ["value"],
                fn_t([decl_type(T_LINE_RESULT)], jty("string")),
                bodies["debug_line"],
            ),
            *dep(
                "main",
                "aargvark_node_main_",
                [],
                fn_t([], e.call_m(lay, "type", e.call_m(sp, "struct", e.call_m0(sp, "root")))),
                bodies["main"],
            ),
            e.ret(
                e.rec(p("layout", lay), p("parser", e.v("pr")), *[p(name, e.v(name + "_dep")) for name in EXPORTED_FNS])
            ),
        ),
        exc=errs_t(e),
    )


def module(e):
    top = [
        e.let("js", e.import_local("js", JS_FILE)),
        e.let("ag", e.import_local("ag", aargvark.FILE)),
        e.let("al", e.import_local("al", aargvark_line.FILE)),
        e.let("atx", e.import_local("atx", aargvark_text.FILE)),
    ]
    _declarations(e, top)
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _layout(e, top)
    _layout_new(e, top)
    _ops(e, top)
    _build(e, top)
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("build", e.v("build")))))
    return top
