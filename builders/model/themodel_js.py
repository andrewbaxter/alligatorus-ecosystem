"""themodel-js.atz: a model's data structures on the js target (js-es2020.atz).

`build(model)` (a host function over a finished themodel.atz model) yields a graph, the model with a js type per
declared type, made with js.atz's host type forms: a struct is a declared js object type (`js.object` named as the
type, its fields the struct's, by name: a value is a plain js object `{x: 1.5, y: 2.5}`, made by converting a record
literal to it, its fields places), a union a declared tagged union (`js.tagged_declare` then `js.tagged_impl`, the
variants keyed by name; a variant without a payload carries `undefined`), so structs and unions may contain each
other and themselves. On a graph `g`:
- `g.model(())` is the model; `g.type(handle)` the js type of a declared type;
- `g.type_of(ref)` the js type of any ref: `bool`; `number` for ints of up to 32 bits and floats, `bigint` for
  64-bit ints (js's two numbers); `string`; `bytes`, js.atz's `uint8array`; `js.array` of the element for lists; the tagged union of
  `some` and `none` (`undefined`) for options; and for maps a js `Map` (`g.map(ref)`);
- `g.map(ref)` the map of a map ref: `type()`, `entry()`, `new()`, `entries()` (an object), `type` a declared `Map` object type (one per map
  ref text: `m.size`, `m.get(k)` the untagged union of `some` (the value) and `none` (`undefined`), `m.set((k, v))`,
  `m.has(k)`, `m.delete(k)`), `new` its constructor (`new Map()`, a declaration value), `entries` the function
  `Array.from` over it (its entries as an array of `entry`, a record of the key at 0 and the value at 1: the js
  pair `[k, v]`); map keys must be bools, ints, floats or strings (a js Map compares any other key by identity, not
  by value: such a model is refused);
- `g.ctor(variant)` the constructor of a union variant (a declaration value: lowered into a body it is callable over
  the payload, `()` for a variant without one), `g.variant_type(variant)` its callable type, `g.union_of(variant)`
  the variant's union type.

`make((g, variant, payload))` is the constant function making a union value, as themodel-dynamic.atz's: `g` and `variant` constants,
`payload` the payload code value; the result is typed by the variant's union.

A model this target cannot express (a map keyed by anything but a bool, int, float or string) panics in `build`, as
the model's own misuse does.
"""

from ..eco_mb import p
from ..target_mb import (
    a,
    asp_iface,
    bim,
    body,
    code_none,
    const_arg,
    const_fn,
    cv_of,
    lookup,
    loc,
    lt,
    ret_m,
    set_func,
    t,
    tuple_elements,
    xx,
)
from . import gen, themodel

FILE = "themodel-js.atz"
JS_FILE = "js-es2020.atz"


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _key(e, unique):
    return e.mb.as_(unique, e.mb.types_constkey())


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("themodel-js: "), *parts))


def _js(e, name):
    """A js.atz binding (a type or a host function), in a body."""
    return e.lower(e.fld(e.v("js"), name))


def _jt(e, name):
    """A js.atz type as a run-time type value (so differing arms of an `if` or `match` merge), in a body."""
    return e.mb.as_(_js(e, name), e.mb.eval_type())


def _jsc(e, name, *fields):
    """A call of js.atz's host function `name` over a record of `fields`, in a body."""
    return e.call(_js(e, name), e.rec(*fields))


def _method(e, out, obj, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def _func(e, out, name, arg_type, ret, body_):
    set_func(e, out, "themodel_js", name, arg_type, ret, body_)


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _type_map_t(e):
    return e.map_type(e.mb.types_constkey(), e.mb.eval_type())


def _entry(e, key, ty_):
    """A `{key, ty}` entry of js.atz's host forms."""
    return e.rec(p("key", e.mb.as_(key, e.mb.types_constkey())), p("ty", ty_))


def _member(e, name, ty_):
    return e.rec(p("name", e.s(name)), p("ty", ty_))


def _fn(e, params, ret):
    """A js function type over host types, in a body."""
    return _jsc(
        e,
        "h_fn",
        p("params", e.list_new(e.mb.eval_type(), *params)),
        p("ret", ret),
        p("throws", e.opt_none(e.mb.eval_type())),
    )


MAP_PARTS = [("type", "eval_type"), ("entry", "eval_type"), ("new", "eval_value"), ("entries", "eval_value")]


def _map_obj(e, top):
    """The map info: an object (so it lifts into the code a generator makes), its parts read by accessor methods."""
    top.append(e.let("mapinfo", e.def_object(e.v("d"), "themodel-js map")))
    top.append(e.object_impl(e.v("mapinfo"), e.rec(*[p(n, getattr(e.mb, t_)()) for n, t_ in MAP_PARTS])))
    for n, t_ in MAP_PARTS:
        _method(e, top, "mapinfo", n, e.tup(), getattr(e.mb, t_)(), e.seq(e.ret(_in(e, n))))


def _new_map(e, key_t, value_t):
    """Host statements binding `__mi` to a new map info over the js types `key_t` and `value_t`."""
    undefined = _js(e, "undefined")
    return [
        e.let("__mt", _jsc(e, "h_object", p("name", e.s("Map")))),
        e.let("__me", _jsc(e, "h_record_declare", p("name", e.s("Map entry")))),
        _jsc(
            e,
            "h_record_impl",
            p("rec", e.v("__me")),
            p("fields", e.list_new(_entry_t(e), _entry(e, e.n(0), key_t), _entry(e, e.n(1), value_t))),
        ),
        e.let(
            "__got",
            _jsc(
                e,
                "h_union",
                p(
                    "variants",
                    e.list_new(_entry_t(e), _entry(e, e.s("some"), value_t), _entry(e, e.s("none"), undefined)),
                ),
            ),
        ),
        _jsc(
            e,
            "h_members",
            p("object", e.v("__mt")),
            p("fields", e.list_new(_member_t(e), _member(e, "size", _js(e, "number")))),
            p(
                "methods",
                e.list_new(
                    _member_t(e),
                    _member(e, "get", _fn(e, [key_t], e.v("__got"))),
                    _member(e, "set", _fn(e, [key_t, value_t], e.v("__mt"))),
                    _member(e, "has", _fn(e, [key_t], _js(e, "bool"))),
                    _member(e, "delete", _fn(e, [key_t], _js(e, "bool"))),
                ),
            ),
        ),
        e.let(
            "__mi",
            e.call(
                e.lower(e.fld(e.v("mapinfo"), "new")),
                e.rec(
                    p("type", e.v("__mt")),
                    p("entry", e.v("__me")),
                    p(
                        "new",
                        _jsc(
                            e,
                            "global_fn",
                            p("name", e.s("Map")),
                            p(
                                "ty",
                                _jsc(
                                    e,
                                    "h_ctor",
                                    p("params", e.list_new(e.mb.eval_type())),
                                    p("ret", e.v("__mt")),
                                    p("throws", e.opt_none(e.mb.eval_type())),
                                ),
                            ),
                        ),
                    ),
                    p(
                        "entries",
                        _jsc(
                            e,
                            "global_fn",
                            p("name", e.s("Array.from")),
                            p("ty", _fn(e, [e.v("__mt")], _jsc(e, "h_array", p("elem", e.v("__me"))))),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _entry_t(e):
    return e.rec(p("key", e.mb.types_constkey()), p("ty", e.mb.eval_type()))


def _member_t(e):
    return e.rec(p("name", e.mb.types_string()), p("ty", e.mb.eval_type()))


def _graph_obj(e, top):
    top.append(e.let("graph", e.def_object(e.v("d"), "themodel js graph")))
    top.append(
        e.object_impl(
            e.v("graph"),
            e.rec(
                p("model", _tm(e, "model", "type")),
                p("types", _type_map_t(e)),
                p("variants", _type_map_t(e)),
                p("unions", _type_map_t(e)),
                p("maps", e.map_type(e.mb.types_string(), t(e, "mapinfo"))),
            ),
        )
    )
    _method(e, top, "graph", "model", e.tup(), _tm(e, "model", "type"), e.seq(e.ret(_in(e, "model"))))

    def lookup_in(map_name, key, what):
        return gen.map_lookup(e, _in(e, map_name), key, _panic(e, e.s(what + " is not of this graph's model")))

    for name, arg, map_name, what in [
        ("type", _tm(e, "handle", "type"), "types", "the type"),
        ("variant_type", _tm(e, "variant", "type"), "variants", "the variant"),
        ("union_of", _tm(e, "variant", "type"), "unions", "the variant"),
    ]:
        _method(e, top, "graph", name, arg, e.mb.eval_type(), lookup_in(map_name, e.call_m0(e.v("arg"), "id"), what))
    _method(
        e,
        top,
        "graph",
        "ctor",
        _tm(e, "variant", "type"),
        e.mb.eval_value(),
        e.seq(
            e.ret(
                e.call(e.mb.eval_lower_empty(), e.call_m(e.v("outer"), "variant_type", e.v("arg"))),
            )
        ),
    )

    def of(ref):
        return e.call_m(e.v("outer"), "type_of", ref)

    def int_type():
        return e.if_else(e.eq(e.fld(e.v("__r"), "bits"), e.int_of(64)), _jt(e, "bigint"), _jt(e, "number"))

    _method(
        e,
        top,
        "graph",
        "type_of",
        _tm(e, "ref", "type"),
        e.mb.eval_type(),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__r",
                    None,
                    p("bool", _jt(e, "bool")),
                    p("int", int_type()),
                    p("float", _jt(e, "number")),
                    p("string", _jt(e, "string")),
                    p("bytes", e.mb.as_(e.lower(e.v("u8_t")), e.mb.eval_type())),
                    p("list", _jsc(e, "h_array", p("elem", of(e.fld(e.v("__r"), "elem"))))),
                    p(
                        "option",
                        _jsc(
                            e,
                            "h_tagged",
                            p(
                                "variants",
                                e.list_new(
                                    _entry_t(e),
                                    _entry(e, e.s("some"), of(e.fld(e.v("__r"), "elem"))),
                                    _entry(e, e.s("none"), _js(e, "undefined")),
                                ),
                            ),
                        ),
                    ),
                    p("map", e.call_m0(e.call_m(e.v("outer"), "map", e.v("arg")), "type")),
                    p("named", e.call_m(e.v("outer"), "type", e.fld(e.v("__r"), "handle"))),
                )
            )
        ),
    )
    key_ok = e.match_of(
        e.call_m0(e.v("__kref"), "view"),
        "__kr",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        *[p(tag, e.mb.as_(e.b(True), e.mb.types_bool())) for tag in ["bool", "int", "float", "string"]],
    )
    _method(
        e,
        top,
        "graph",
        "map",
        _tm(e, "ref", "type"),
        t(e, "mapinfo"),
        e.seq(
            e.let("__text", e.call(e.lower(_tm(e, "ref_text")), e.v("arg"))),
            e.if_only(
                e.call_m(_in(e, "maps"), "has", e.v("__text")), e.ret(e.call_m(_in(e, "maps"), "get", e.v("__text")))
            ),
            e.ret(e.call_m(e.v("outer"), "map_new", e.v("arg"))),
        ),
    )

    def part(name):
        """The map ref's key or value ref (`name`)."""
        return e.match_of(
            e.call_m0(e.v("arg"), "view"),
            "__r",
            _panic(e, e.s("not a map: "), e.v("__text")),
            p("map", e.fld(e.v("__r"), name)),
        )

    _method(
        e,
        top,
        "graph",
        "map_new",
        _tm(e, "ref", "type"),
        t(e, "mapinfo"),
        e.seq(
            e.let("__text", e.call(e.lower(_tm(e, "ref_text")), e.v("arg"))),
            e.let("__kref", part("key")),
            e.let("__vref", part("value")),
            e.if_only(
                e.not_(key_ok),
                _panic(
                    e,
                    e.s("a js Map compares keys that are not bools, ints, floats or strings by identity: "),
                    e.v("__text"),
                ),
            ),
            *_new_map(e, of(e.v("__kref")), of(e.v("__vref"))),
            e.call_m(_in(e, "maps"), "put", e.tup(e.v("__text"), e.v("__mi"))),
            e.ret(e.v("__mi")),
        ),
    )


def _build(e, top):
    handle_t = e.lower(_tm(e, "handle", "type"))
    _func(
        e,
        top,
        "build",
        _tm(e, "model", "type"),
        t(e, "graph"),
        e.seq(
            e.if_only(e.not_(e.call_m0(e.v("arg"), "finished")), _panic(e, e.s("the model is not finished"))),
            e.let("types", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.let("shs", e.list_new(handle_t)),
            e.let("uhs", e.list_new(handle_t)),
            # pass 1: every declared type gets its js type, so fields and variants may name any of them
            e.foreach(
                e.call_m0(e.v("arg"), "handles"),
                "h",
                e.match_of(
                    e.call_m0(e.v("h"), "kind"),
                    "__k",
                    None,
                    p(
                        "struct",
                        e.seq(
                            e.call_m(
                                e.v("types"),
                                "put",
                                e.tup(
                                    _key(e, e.call_m0(e.v("h"), "id")),
                                    _jsc(e, "h_object", p("name", e.call_m0(e.v("h"), "name"))),
                                ),
                            ),
                            e.push(e.v("shs"), e.v("h")),
                        ),
                    ),
                    p(
                        "union",
                        e.seq(
                            e.call_m(
                                e.v("types"),
                                "put",
                                e.tup(
                                    _key(e, e.call_m0(e.v("h"), "id")),
                                    _jsc(e, "h_tagged_declare", p("name", e.call_m0(e.v("h"), "name"))),
                                ),
                            ),
                            e.push(e.v("uhs"), e.v("h")),
                        ),
                    ),
                    p("undefined", _panic(e, e.s("type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))),
                ),
            ),
            e.let(
                "g",
                e.call(
                    e.lower(e.fld(e.v("graph"), "new")),
                    e.rec(
                        p("model", e.v("arg")),
                        p("types", e.v("types")),
                        p("variants", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                        p("unions", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                        p("maps", e.map_new(e.mb.types_string(), lt(e, "mapinfo"))),
                    ),
                ),
            ),
            # pass 2: structs get their fields, unions their variants (and then their constructors)
            e.foreach(
                e.v("shs"),
                "h",
                e.seq(
                    e.let("fields", e.list_new(_member_t(e))),
                    e.foreach(
                        e.call_m0(e.v("h"), "fields"),
                        "f",
                        e.push(
                            e.v("fields"),
                            e.rec(
                                p("name", e.call_m0(e.v("f"), "name")),
                                p("ty", e.call_m(e.v("g"), "type_of", e.call_m0(e.v("f"), "type"))),
                            ),
                        ),
                    ),
                    _jsc(
                        e,
                        "h_members",
                        p("object", e.call_m(e.v("g"), "type", e.v("h"))),
                        p("fields", e.v("fields")),
                        p("methods", e.list_new(_member_t(e))),
                    ),
                ),
            ),
            e.foreach(
                e.v("uhs"),
                "h",
                e.seq(
                    e.let("ut", e.call_m(e.v("g"), "type", e.v("h"))),
                    e.let("vs", e.list_new(_entry_t(e))),
                    e.foreach(
                        e.call_m0(e.v("h"), "variants"),
                        "v",
                        e.push(
                            e.v("vs"),
                            _entry(
                                e,
                                e.call_m0(e.v("v"), "name"),
                                e.match_of(
                                    e.call_m0(e.v("v"), "payload"),
                                    "__pl",
                                    None,
                                    p("some", e.call_m(e.v("g"), "type_of", e.v("__pl"))),
                                    p("none", _jt(e, "undefined")),
                                ),
                            ),
                        ),
                    ),
                    _jsc(e, "h_tagged_impl", p("ty", e.v("ut")), p("variants", e.v("vs"))),
                    e.foreach(
                        e.call_m0(e.v("h"), "variants"),
                        "v",
                        e.seq(
                            e.let("vk", _key(e, e.call_m0(e.v("v"), "id"))),
                            e.call_m(
                                _gin(e, "variants"),
                                "put",
                                e.tup(
                                    e.v("vk"),
                                    _jsc(
                                        e,
                                        "h_variant",
                                        p("ty", e.v("ut")),
                                        p("key", e.mb.as_(e.call_m0(e.v("v"), "name"), e.mb.types_constkey())),
                                    ),
                                ),
                            ),
                            e.call_m(_gin(e, "unions"), "put", e.tup(e.v("vk"), e.v("ut"))),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("g")),
        ),
    )


def _gin(e, name):
    """The graph `g`'s map `name`, read through its accessor."""
    return e.call_m0(e.v("g"), name + "_map")


def _accessors(e, top):
    """Accessors of the graph's maps, for `build` (which fills them once the graph exists)."""
    for name in ["variants", "unions"]:
        _method(e, top, "graph", name + "_map", e.tup(), _type_map_t(e), e.seq(e.ret(_in(e, name))))


def _make(e, top):
    """`make((g, variant, payload))`: the variant's constructor type called through its function aspect over an
    empty value of it."""
    const_fn(
        e,
        top,
        "make_b",
        "themodel_js.make",
        body(
            e,
            *tuple_elements(
                e, "themodel_js.make: the argument is (graph, variant, payload)", a(e, "argument"), "__t", 3
            ),
            *const_arg(
                e,
                "themodel_js.make",
                e.call_m(e.v("__t"), "get", e.int_of(0)),
                ("obj", lt(e, "graph")),
                "__g",
                "graph",
            ),
            *const_arg(
                e,
                "themodel_js.make",
                e.call_m(e.v("__t"), "get", e.int_of(1)),
                ("obj", e.lower(_tm(e, "variant", "type"))),
                "__v",
                "variant",
            ),
            e.let("__vt", e.call_m(e.v("__g"), "variant_type", e.v("__v"))),
            e.let("__fa", lookup(e, xx(e), e.v("__vt"), asp_iface(e, "function"))),
            e.if_only(
                e.not_(e.fld(e.v("__fa"), "is_some")),
                e.mb.panic(e.s("themodel-js: a variant constructor is not callable")),
            ),
            ret_m(
                e,
                bim(
                    e,
                    asp_iface(e, "function"),
                    "call",
                    e.fld(e.v("__fa"), "value"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "function",
                            cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("value_empty"), e.v("__vt"))),
                        ),
                        p("argument", e.call_m(e.v("__t"), "get", e.int_of(2))),
                    ),
                ),
            ),
        ),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("js", e.import_local("js", JS_FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("u8_t", e.fld(e.v("js"), "uint8array", "type")))
    _map_obj(e, top)
    _graph_obj(e, top)
    _accessors(e, top)
    _build(e, top)
    _make(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("graph", e.rec(p("type", t(e, "graph")))),
                p("build", e.v("build")),
                p("make", e.fld(e.v("make_b"), "func")),
            )
        )
    )
    return top
