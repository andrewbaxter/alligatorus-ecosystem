"""themodel-llvm.atz: a model's data structures on the llvm target (llvm-ir-22.atz), over the llvm collection
libraries (vec-llvm.atz, option-llvm.atz, union-llvm.atz, map-llvm.atz).

`build(model)` is the constant function making a finished themodel.atz model's types (`model` a constant: lowered
into the caller's code) and yielding a graph (an object, a constant the caller lowers into the code it makes). Its
failing host function `build_h({xx, loc, model})` does the same where a model is a host value: in a constant
function's body that makes the model (and what needs it, as inarybay-llvm.atz's codecs do). A
struct is a declared llvm record (`record_declare`, then `record_impl` with its fields by name: a value is made by
casting a record literal to it, its fields are places; a field that drops is an owned field of the record), a union
a declared union (`union.declare` over its variant names, then `union.impl` with each variant's payload type, the
target's unit for a variant carrying nothing). Every type is declared before any is implemented, then each is
implemented after the types its fields and payloads hold by value: a type holding itself, directly or through other
types, options or lists, has no finite size without a box and is refused. Refs map to: `i1` for bools; `i8`..`i64`
and `u8`..`u64` for ints by signedness and width; `f32`/`f64` for floats; for strings and bytes the owned byte vec
(vec-llvm.atz's `type` over `u8`, text as its UTF-8 bytes); for lists the owned vec of the element; for options
option-llvm.atz's option of the element; for maps map-llvm.atz's owned map (its key type must have values.atz's
hash and eq aspects); for named refs the declared type. Collection types are made once per ref text.

On a graph `g`:
- `g.model(())` is the model; `g.type(handle)` the type of a declared type; `g.union_of(variant)` the union of a
  variant; `g.ctor(variant)` its constructor (a lowering wrapper: lowered into a body it is callable over the
  payload, `()` for a variant carrying nothing);
- `g.bytes(())` the byte vec (`vecinfo`) strings and bytes are;
- `g.type_of(ref)` the type of a ref of the model (every field's and payload's, made by `build`), `g.list(ref)` the
  `vecinfo` of a list ref (`type()` the owned vec, `own()` its adopting type, `ref()`/`mut()` its borrow types,
  `raw()` the unowned handle, `new()` the constructor), `g.option(ref)` the `optinfo` of an option ref (`type()`,
  `ref()`, `mut()`, and the constructors `some()`, `none()`, `of()`), `g.map(ref)` the `mapinfo` of a map ref
  (`type()`, `own()`, `ref()`, `mut()`, `raw()`, `new()`);
- refs the model does not have (a generator's own: a list of a field's type) are made by the host functions
  `type_of({xx, loc, graph, ref})`, `list_of(...)`, `option_of(...)` and `map_of(...)` (failing: eresults), which
  make a collection type the first time a ref needs it, in the caller's context (`xx`), and keep it in the graph.

`make((g, variant, payload))` is the constant function making a union value, as themodel-dynamic.atz's: `g` and
`variant` constants, `payload` the payload code value (`()` for a variant carrying nothing); the result is typed by
the variant's union.

A model this target cannot express (a type holding itself by value, a map whose key has no hash or eq) is a
compile error of the `build` call.
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    Fail,
    a,
    body,
    const_arg,
    const_eval_in,
    const_fn,
    fail_err,
    fail_errs,
    graft,
    hf_rec,
    lt,
    loc,
    macro_fields,
    macro_result,
    must_ok,
    ok_cve,
    set_func,
    t,
    unwrap_cve_m,
    unwrap_m,
    xx,
)
from . import gen, themodel

FILE = "themodel-llvm.atz"
LLVM_FILE = "llvm-ir-22.atz"
LIBS = [("vec", "vec-llvm.atz"), ("option", "option-llvm.atz"), ("union", "union-llvm.atz"), ("map", "map-llvm.atz")]

INT_TYPES = {(True, 8): "i8", (True, 16): "i16", (True, 32): "i32", (True, 64): "i64"}
INT_TYPES.update({(False, 8): "u8", (False, 16): "u16", (False, 32): "u32", (False, 64): "u64"})
FLOAT_TYPES = {32: "f32", 64: "f64"}

FUNCTIONS = ["type_of", "list_of", "option_of", "map_of", "implement", "build_h"]

# The collection info objects: their parts, read by accessor methods.
INFOS = {
    "vecinfo": [
        ("type", "eval_type"),
        ("own", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("raw", "eval_type"),
        ("new", "types_lower_empty"),
    ],
    "optinfo": [
        ("type", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("some", "types_lower_empty"),
        ("none", "types_lower_empty"),
        ("of", "types_lower_empty"),
    ],
    "mapinfo": [
        ("type", "eval_type"),
        ("own", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("raw", "eval_type"),
        ("new", "types_lower_empty"),
    ],
}

# The graph's maps: name, key type, value type (builder names on `e.mb`, or an info object).
GRAPH_MAPS = [
    ("types", "types_constkey", "eval_type"),
    ("unions", "types_constkey", "eval_type"),
    ("ctors", "types_constkey", "types_lower_empty"),
    ("done", "types_constkey", "types_int_box"),
    ("busy", "types_constkey", "types_int_box"),
    ("refs", "types_string", "eval_type"),
    ("lists", "types_string", "vecinfo"),
    ("options", "types_string", "optinfo"),
    ("maps", "types_string", "mapinfo"),
]


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _key(e, unique):
    return e.mb.as_(unique, e.mb.types_constkey())


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _lib(e, name):
    """An llvm-ir binding (a type, a host form), in a body."""
    return e.lower(e.fld(e.v("lib"), name))


def _ty(e, name):
    """An llvm type as a run-time type value (so differing arms of an `if` or `match` merge), in a body."""
    return e.mb.as_(_lib(e, name), e.mb.eval_type())


def _mb_t(e, name):
    """A builder type by its `e.mb` name, or an info object's type (at module level)."""
    if name in INFOS:
        return t(e, name)
    return getattr(e.mb, name)()


def _lmb_t(e, name):
    """`_mb_t` in a body."""
    if name in INFOS:
        return lt(e, name)
    return getattr(e.mb, name)()


def _method(e, out, obj, name, arg_type, ret, body_):
    out.append(e.method_impl(e.v(obj), name, arg_type, e.option_type_some(ret), e.stage(body_)))


def _ff(e):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(lambda msg: fail_err(e, loc(e), msg), lambda errs: fail_errs(e, errs), True)


def _macro(e, label, fn_mod, arg, bind, fields, values=()):
    """In a failing host function taking `{xx, loc, ...}`: binds `bind_<field>`/`bind_<value>` from the record the
    library's constant function `fn_mod` yields for the staged argument `arg`, run in the caller's context."""
    return [
        e.let(bind + "_cv", must_ok(e, macro_result(e, fn_mod, arg))),
        *macro_fields(e, label, bind, fields, values, fail=_ff(e)),
    ]


def _infos(e, top):
    for obj, parts in INFOS.items():
        gen.parts_object(e, top, obj, "themodel-llvm " + obj, parts)


def _graph_obj(e, top):
    top.append(e.let("graph", e.def_object(e.v("d"), "themodel-llvm graph")))
    top.append(
        e.object_impl(
            e.v("graph"),
            e.rec(
                p("model", _tm(e, "model", "type")),
                p("bytes", t(e, "vecinfo")),
                *[p(n, e.map_type(getattr(e.mb, k)(), _mb_t(e, v))) for n, k, v in GRAPH_MAPS],
            ),
        )
    )
    _method(e, top, "graph", "model", e.tup(), _tm(e, "model", "type"), e.seq(e.ret(_in(e, "model"))))
    _method(e, top, "graph", "bytes", e.tup(), t(e, "vecinfo"), e.seq(e.ret(_in(e, "bytes"))))
    # the maps, for the set's host functions (an object's fields are its own)
    for n, k, v in GRAPH_MAPS:
        _method(
            e, top, "graph", "m_" + n, e.tup(), e.map_type(getattr(e.mb, k)(), _mb_t(e, v)), e.seq(e.ret(_in(e, n)))
        )

    def lookup_in(map_name, key, what):
        return gen.map_lookup(
            e, _in(e, map_name), key, e.mb.panic(e.s("themodel-llvm: " + what + " is not of this graph's model"))
        )

    for name, arg, map_name, ret, what in [
        ("type", _tm(e, "handle", "type"), "types", e.mb.eval_type(), "the type"),
        ("union_of", _tm(e, "variant", "type"), "unions", e.mb.eval_type(), "the variant"),
        ("ctor", _tm(e, "variant", "type"), "ctors", e.mb.types_lower_empty(), "the variant"),
    ]:
        _method(e, top, "graph", name, arg, ret, lookup_in(map_name, e.call_m0(e.v("arg"), "id"), what))
    # the types of the model's own refs (every one made by `build`), by ref text
    for name, map_name, ret in [
        ("type_of", "refs", e.mb.eval_type()),
        ("list", "lists", t(e, "vecinfo")),
        ("option", "options", t(e, "optinfo")),
        ("map", "maps", t(e, "mapinfo")),
    ]:
        _method(
            e,
            top,
            "graph",
            name,
            _tm(e, "ref", "type"),
            ret,
            e.seq(
                e.let("__t", e.call(e.lower(_tm(e, "ref_text")), e.v("arg"))),
                e.if_only(
                    e.not_(e.call_m(_in(e, map_name), "has", e.v("__t"))),
                    e.mb.panic(
                        e.cat(
                            e.s("themodel-llvm: "),
                            e.v("__t"),
                            e.s(" is no ref of this graph's model (the host function " + name + "_of makes others)"),
                        )
                    ),
                ),
                e.ret(e.call_m(_in(e, map_name), "get", e.v("__t"))),
            ),
        )


def _gmap(e, g, name):
    """The graph `g`'s map `name` (in a host function body)."""
    return e.call_m0(g, "m_" + name)


def _ref_args(e, ref):
    return [p("xx", xx(e)), p("loc", loc(e)), p("graph", a(e, "graph")), p("ref", ref)]


def _ref_fns(e, top):
    """The failing host functions `type_of`, `list_of`, `option_of`, `map_of` (over `{xx, loc, graph, ref}`) and
    `implement({xx, loc, graph, handle})`, which implements a declared type after the types it holds by value."""
    arg_t = e.rec(
        p("xx", tm.xx_t(e)),
        p("loc", tm.loc_t(e)),
        p("graph", t(e, "graph")),
        p("ref", _tm(e, "ref", "type")),
    )
    g = a(e, "graph")
    text = e.call(e.lower(_tm(e, "ref_text")), a(e, "ref"))

    def cached(map_name, compute):
        """The cached entry of the ref's text in `map_name`, else `compute` (statements binding `__new`) stored."""
        return e.seq(
            e.let("__t", text),
            e.if_only(
                e.call_m(_gmap(e, g, map_name), "has", e.v("__t")),
                e.ret(e.call_m(_gmap(e, g, map_name), "get", e.v("__t"))),
            ),
            *compute,
            e.call_m(_gmap(e, g, map_name), "put", e.tup(e.v("__t"), e.v("__new"))),
            e.ret(e.v("__new")),
        )

    def part(name, fields):
        """The ref's view as the variant `name`, its payload bound to `__p` (any other variant is a bug of the
        caller)."""
        return e.let(
            "__p",
            e.match_of(
                e.call_m0(a(e, "ref"), "view"),
                "__r",
                e.mb.panic(e.cat(e.s("themodel-llvm: not a " + name + " ref: "), text)),
                p(name, e.rec(*[p(f, e.fld(e.v("__r"), f)) for f in fields])),
            ),
        )

    def sub(ref):
        """The type of the ref `ref` (a recursive call: a named ref implements its type first)."""
        return hf_rec(e, "type_of", *_ref_args(e, ref))

    # list_of: the vec of the element
    set_func(
        e,
        top,
        "themodel_llvm",
        "list_of",
        arg_t,
        t(e, "vecinfo"),
        cached(
            "lists",
            [
                part("list", ["elem"]),
                e.let("__et", sub(e.fld(e.v("__p"), "elem"))),
                *_macro(
                    e,
                    "themodel-llvm",
                    e.fld(e.v("vec"), "type"),
                    e.lower(e.v("__et")),
                    "vt",
                    ["type", "own", "ref", "mut", "raw"],
                    ["new"],
                ),
                e.let(
                    "__new",
                    e.call(
                        e.lower(e.fld(e.v("vecinfo"), "new")),
                        e.rec(
                            p("type", e.v("vt_type")),
                            p("own", e.v("vt_own")),
                            p("ref", e.v("vt_ref")),
                            p("mut", e.v("vt_mut")),
                            p("raw", e.v("vt_raw")),
                            p("new", tm.wrapper_data(e, e.v("vt_new"))),
                        ),
                    ),
                ),
            ],
        ),
        fails=True,
        declare=False,
    )
    set_func(
        e,
        top,
        "themodel_llvm",
        "option_of",
        arg_t,
        t(e, "optinfo"),
        cached(
            "options",
            [
                part("option", ["elem"]),
                e.let("__et", sub(e.fld(e.v("__p"), "elem"))),
                *_macro(
                    e,
                    "themodel-llvm",
                    e.fld(e.v("option"), "type"),
                    e.lower(e.v("__et")),
                    "ot",
                    ["type", "ref", "mut"],
                    ["some", "none", "of"],
                ),
                e.let(
                    "__new",
                    e.call(
                        e.lower(e.fld(e.v("optinfo"), "new")),
                        e.rec(
                            p("type", e.v("ot_type")),
                            p("ref", e.v("ot_ref")),
                            p("mut", e.v("ot_mut")),
                            *[p(c, tm.wrapper_data(e, e.v("ot_" + c))) for c in ["some", "none", "of"]],
                        ),
                    ),
                ),
            ],
        ),
        fails=True,
        declare=False,
    )
    set_func(
        e,
        top,
        "themodel_llvm",
        "map_of",
        arg_t,
        t(e, "mapinfo"),
        cached(
            "maps",
            [
                part("map", ["key", "value"]),
                e.let("__kt", sub(e.fld(e.v("__p"), "key"))),
                e.let("__vt", sub(e.fld(e.v("__p"), "value"))),
                *_macro(
                    e,
                    "themodel-llvm",
                    e.fld(e.v("map"), "type"),
                    e.tup(e.lower(e.v("__kt")), e.lower(e.v("__vt"))),
                    "mt",
                    ["type", "own", "ref", "mut", "raw"],
                    ["new"],
                ),
                e.let(
                    "__new",
                    e.call(
                        e.lower(e.fld(e.v("mapinfo"), "new")),
                        e.rec(
                            p("type", e.v("mt_type")),
                            p("own", e.v("mt_own")),
                            p("ref", e.v("mt_ref")),
                            p("mut", e.v("mt_mut")),
                            p("raw", e.v("mt_raw")),
                            p("new", tm.wrapper_data(e, e.v("mt_new"))),
                        ),
                    ),
                ),
            ],
        ),
        fails=True,
        declare=False,
    )

    def int_type():
        return e.mb.if_of(
            [
                (
                    tm.and_b(
                        e,
                        e.eq(e.fld(e.v("__r"), "signed"), e.mb.as_(e.b(signed), e.mb.types_bool())),
                        e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                    ),
                    _ty(e, name),
                )
                for (signed, bits), name in INT_TYPES.items()
            ],
            e.mb.panic(e.s("themodel-llvm: an int ref of a width the model does not have")),
        )

    def float_type():
        return e.if_else(e.eq(e.fld(e.v("__r"), "bits"), e.int_of(32)), _ty(e, "f32"), _ty(e, "f64"))

    set_func(
        e,
        top,
        "themodel_llvm",
        "type_of",
        arg_t,
        e.mb.eval_type(),
        cached(
            "refs",
            [
                e.let(
                    "__new",
                    e.match_of(
                        e.call_m0(a(e, "ref"), "view"),
                        "__r",
                        None,
                        p("bool", _ty(e, "i1")),
                        p("int", int_type()),
                        p("float", float_type()),
                        p("string", e.call_m0(e.call_m0(g, "bytes"), "type")),
                        p("bytes", e.call_m0(e.call_m0(g, "bytes"), "type")),
                        p("list", e.call_m0(hf_rec(e, "list_of", *_ref_args(e, a(e, "ref"))), "type")),
                        p("option", e.call_m0(hf_rec(e, "option_of", *_ref_args(e, a(e, "ref"))), "type")),
                        p("map", e.call_m0(hf_rec(e, "map_of", *_ref_args(e, a(e, "ref"))), "type")),
                        p(
                            "named",
                            e.seq(
                                e.let(
                                    "__i",
                                    hf_rec(
                                        e,
                                        "implement",
                                        p("xx", xx(e)),
                                        p("loc", loc(e)),
                                        p("graph", g),
                                        p("handle", e.fld(e.v("__r"), "handle")),
                                    ),
                                ),
                                e.ret(e.call_m(g, "type", e.fld(e.v("__r"), "handle"))),
                            ),
                        ),
                    ),
                )
            ],
        ),
        fails=True,
        declare=False,
    )
    _implement(e, top)


def _implement(e, top):
    """`implement({xx, loc, graph, handle})`: implements the declared type `handle` (once) after every type its fields
    or payloads hold by value; a type reached again while it is being implemented holds itself and is refused."""
    g = a(e, "graph")
    h = a(e, "handle")
    hid = _key(e, e.call_m0(h, "id"))
    true_ = e.mb.as_(e.int_of(1), e.mb.types_int_box())

    def of(ref):
        return hf_rec(e, "type_of", p("xx", xx(e)), p("loc", loc(e)), p("graph", g), p("ref", ref))

    def key_stage(name):
        """A variant name as a staged constant string."""
        return e.stage(e.lower(name))

    struct_impl = [
        e.let("__fs", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
        e.foreach(
            e.call_m0(h, "fields"),
            "__f",
            e.call_m(
                e.v("__fs"),
                "put",
                e.tup(_key(e, e.call_m0(e.v("__f"), "name")), of(e.call_m0(e.v("__f"), "type"))),
            ),
        ),
        e.call(_lib(e, "h_record_impl"), e.rec(p("rec", e.call_m(g, "type", h)), p("fields", e.v("__fs")))),
    ]
    union_impl = [
        e.let("__pe", e.list_new(e.mb.builtin("types", "expr_record_entry"))),
        e.foreach(
            e.call_m0(h, "variants"),
            "__v",
            e.seq(
                e.let(
                    "__pt",
                    e.match_of(
                        e.call_m0(e.v("__v"), "payload"),
                        "__pr",
                        None,
                        p("some", of(e.v("__pr"))),
                        p("none", _ty(e, "unit")),
                    ),
                ),
                e.push(
                    e.v("__pe"),
                    e.call(
                        e.eval_builtin("expr_record_entry"),
                        e.rec(
                            p("key", key_stage(e.call_m0(e.v("__v"), "name"))),
                            p("value", e.stage(e.lower(e.v("__pt")))),
                        ),
                    ),
                ),
            ),
        ),
        e.let(
            "__pcv",
            must_ok(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(e.eval_builtin("expr_record"), e.rec(p("loc", loc(e)), p("entries", e.v("__pe")))),
                ),
            ),
        ),
        *_macro(
            e,
            "themodel-llvm",
            e.fld(e.v("union"), "impl"),
            e.rec(p("union", e.lower(e.call_m(g, "type", h))), p("payloads", graft(e, e.v("__pcv")))),
            "ui",
            ["type"],
        ),
        e.let("__mk", must_ok(e, e.call_m(e.v("ui_f"), "get", e.s("make")))),
        *const_arg(e, "themodel-llvm", e.v("__mk"), ("keyed", "wrapper"), "ui_make", "make", _ff(e)),
        # the union's type replaces its declared view (an owned union over it when a payload drops)
        e.call_m(_gmap(e, g, "types"), "put", e.tup(hid, e.v("ui_type"))),
        e.foreach(
            e.call_m0(h, "variants"),
            "__v",
            e.seq(
                e.let("__vk", _key(e, e.call_m0(e.v("__v"), "id"))),
                e.call_m(_gmap(e, g, "unions"), "put", e.tup(e.v("__vk"), e.v("ui_type"))),
                e.call_m(
                    _gmap(e, g, "ctors"),
                    "put",
                    e.tup(e.v("__vk"), e.call_m(e.v("ui_make"), "get", _key(e, e.call_m0(e.v("__v"), "name")))),
                ),
            ),
        ),
    ]
    set_func(
        e,
        top,
        "themodel_llvm",
        "implement",
        e.rec(
            p("xx", tm.xx_t(e)),
            p("loc", tm.loc_t(e)),
            p("graph", t(e, "graph")),
            p("handle", _tm(e, "handle", "type")),
        ),
        e.tup(),
        e.seq(
            e.if_only(e.call_m(_gmap(e, g, "done"), "has", hid), e.ret(e.tup())),
            e.if_only(
                e.call_m(_gmap(e, g, "busy"), "has", hid),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("themodel-llvm: the type "),
                        e.call_m0(h, "name"),
                        e.s(
                            " holds itself by value (through its fields, payloads, options or lists): it has no finite"
                        ),
                        e.s(" size on llvm without a box"),
                    ),
                ),
            ),
            e.call_m(_gmap(e, g, "busy"), "put", e.tup(hid, true_)),
            e.match_of(
                e.call_m0(h, "kind"),
                "__kd",
                None,
                p("struct", e.seq(*struct_impl)),
                p("union", e.seq(*union_impl)),
                p("undefined", e.mb.panic(e.s("themodel-llvm: an undefined type in a finished model"))),
            ),
            e.call_m(_gmap(e, g, "done"), "put", e.tup(hid, true_)),
            e.ret(e.tup()),
        ),
        fails=True,
        declare=False,
    )


def _build(e, top):
    """`build(model)`: the graph (every type declared, then each implemented), a constant."""
    g = e.v("__g")

    def key_stage(name):
        return e.stage(e.lower(name))

    set_func(
        e,
        top,
        "themodel_llvm",
        "build_h",
        e.rec(p("xx", tm.xx_t(e)), p("loc", tm.loc_t(e)), p("model", _tm(e, "model", "type"))),
        t(e, "graph"),
        e.seq(
            e.if_only(
                e.not_(e.call_m0(a(e, "model"), "finished")),
                e.mb.panic(e.s("themodel-llvm: the model is not finished")),
            ),
            # the byte vec strings and bytes are
            e.let("__u8", _lib(e, "u8")),
            *_macro(
                e,
                "themodel-llvm",
                e.fld(e.v("vec"), "type"),
                e.lower(e.v("__u8")),
                "bv",
                ["type", "own", "ref", "mut", "raw"],
                ["new"],
            ),
            e.let(
                "__g",
                e.call(
                    e.lower(e.fld(e.v("graph"), "new")),
                    e.rec(
                        p("model", a(e, "model")),
                        p(
                            "bytes",
                            e.call(
                                e.lower(e.fld(e.v("vecinfo"), "new")),
                                e.rec(
                                    p("type", e.v("bv_type")),
                                    p("own", e.v("bv_own")),
                                    p("ref", e.v("bv_ref")),
                                    p("mut", e.v("bv_mut")),
                                    p("raw", e.v("bv_raw")),
                                    p("new", tm.wrapper_data(e, e.v("bv_new"))),
                                ),
                            ),
                        ),
                        *[p(n, e.map_new(getattr(e.mb, k)(), _lmb_t(e, v))) for n, k, v in GRAPH_MAPS],
                    ),
                ),
            ),
            # pass 1: every declared type gets its declaration, so fields and payloads may name any of them
            e.foreach(
                e.call_m0(a(e, "model"), "handles"),
                "h",
                e.seq(
                    e.let("__hk", _key(e, e.call_m0(e.v("h"), "id"))),
                    e.match_of(
                        e.call_m0(e.v("h"), "kind"),
                        "__k",
                        None,
                        p(
                            "struct",
                            e.call_m(
                                _gmap(e, g, "types"),
                                "put",
                                e.tup(e.v("__hk"), e.call(_lib(e, "h_record_declare"), e.call_m0(e.v("h"), "name"))),
                            ),
                        ),
                        p(
                            "union",
                            e.seq(
                                e.let("__cells", e.list_new(e.mb.types_expr())),
                                e.foreach(
                                    e.call_m0(e.v("h"), "variants"),
                                    "__v",
                                    e.push(e.v("__cells"), key_stage(e.call_m0(e.v("__v"), "name"))),
                                ),
                                e.let(
                                    "__ncv",
                                    must_ok(
                                        e,
                                        const_eval_in(
                                            e,
                                            xx(e),
                                            loc(e),
                                            e.call(
                                                e.eval_builtin("expr_tuple"),
                                                e.rec(p("loc", loc(e)), p("elements", e.v("__cells"))),
                                            ),
                                        ),
                                    ),
                                ),
                                *_macro(
                                    e,
                                    "themodel-llvm",
                                    e.fld(e.v("union"), "declare"),
                                    graft(e, e.v("__ncv")),
                                    "ud",
                                    ["raw"],
                                ),
                                e.call_m(_gmap(e, g, "types"), "put", e.tup(e.v("__hk"), e.v("ud_raw"))),
                            ),
                        ),
                        p(
                            "undefined",
                            e.mb.panic(
                                e.cat(e.s("themodel-llvm: type "), e.call_m0(e.v("h"), "name"), e.s(" is not defined"))
                            ),
                        ),
                    ),
                ),
            ),
            # pass 2: each type implemented after the types it holds by value
            e.foreach(
                e.call_m0(a(e, "model"), "handles"),
                "h",
                e.let(
                    "__i",
                    hf_rec(e, "implement", p("xx", xx(e)), p("loc", loc(e)), p("graph", g), p("handle", e.v("h"))),
                ),
            ),
            e.ret(g),
        ),
        fails=True,
        declare=False,
    )
    const_fn(
        e,
        top,
        "build_b",
        "themodel_llvm.build",
        body(
            e,
            *const_arg(e, "themodel_llvm.build", a(e, "argument"), ("obj", e.lower(_tm(e, "model", "type"))), "__m"),
            e.let(
                "__gr",
                unwrap_m(
                    e,
                    hf_rec(e, "build_h", p("xx", xx(e)), p("loc", loc(e)), p("model", e.v("__m"))),
                    e.mb.types_cve(),
                ),
            ),
            e.ret(ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("__gr"))))))),
        ),
    )


def _make(e, top):
    """`make((g, variant, payload))`: the variant's constructor called over the payload, typed by its union."""
    label = "themodel_llvm.make"
    const_fn(
        e,
        top,
        "make_b",
        label,
        body(
            e,
            *tm.tuple_elements(e, label + ": the argument is (graph, variant, payload)", a(e, "argument"), "__t", 3),
            *const_arg(e, label, e.call_m(e.v("__t"), "get", e.int_of(0)), ("obj", lt(e, "graph")), "__g", "graph"),
            *const_arg(
                e,
                label,
                e.call_m(e.v("__t"), "get", e.int_of(1)),
                ("obj", e.lower(_tm(e, "variant", "type"))),
                "__v",
                "variant",
            ),
            e.let("__p", e.call_m(e.v("__t"), "get", e.int_of(2))),
            e.let("__ctor", e.call_m(e.v("__g"), "ctor", e.v("__v"))),
            e.let("__ut", e.call_m(e.v("__g"), "union_of", e.v("__v"))),
            e.ret(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(e.mb.as_(e.call(e.lower(e.v("__ctor")), graft(e, e.v("__p"))), e.lower(e.v("__ut")))),
                )
            ),
        ),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("lib", e.import_local("llvm", LLVM_FILE)))
    for name, file_ in LIBS:
        top.append(e.let(name, e.import_local(name, file_)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _infos(e, top)
    _graph_obj(e, top)
    # every function is declared before any body (bodies capture the functions they lower when defined)
    for name in FUNCTIONS:
        top.append(e.let(name + "_b", e.def_func(e.v("d"), "themodel_llvm." + name)))
        top.append(e.let(name, e.fld(e.v(name + "_b"), "func")))
    _ref_fns(e, top)
    _build(e, top)
    _make(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("graph", e.rec(p("type", t(e, "graph")))),
                p("build", e.fld(e.v("build_b"), "func")),
                p("build_h", e.v("build_h")),
                p("make", e.fld(e.v("make_b"), "func")),
                *[p(n, e.v(n)) for n in ["type_of", "list_of", "option_of", "map_of"]],
                *[p(obj, e.rec(p("type", t(e, obj)))) for obj in INFOS],
            )
        )
    )
    return top
