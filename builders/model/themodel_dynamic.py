"""themodel-dynamic.atz: a model's data structures on the dynamic target, the one `builtins.define` builds for, so
the model's data exists on the host at compile time.

`build(model)` (a host function over a finished themodel.atz model) yields a graph, the model with a target type per
declared type: records are declared record types of one definition set (`d.record`, so they may refer to each
other), unions declared unions whose variants carry the payload type (an empty record for a variant carrying
nothing); the set is finished before `build` returns. On a graph `g`:
- `g.model(())` is the model; `g.type(handle)` the target type of a declared type (a record value is made by casting
  a record literal to it, `{x: 1.5 as double, y: 2.5 as double} as T`; its fields are places; a union value is
  read with `match` over the variant names);
- `g.type_of(ref)` the target type of any ref: `bool`, `byte`..`long` and `ubyte`..`ulong` for ints by signedness
  and width, `float`/`double`, `string`, `list(ubyte)` for bytes, `list(T)`, `option(T)`, and for maps
  `map((K, V))` with K and V boxed where primitive (`types.int_box` and kin: what the dynamic target's maps hold),
  so a map's values are unboxed by `as` when read;
- `g.boxed(ref)` the boxed form of a ref's type (the type itself when it is not a primitive);
- `g.ctor(variant)` the constructor of a union variant, a value (`eval.value`) a generator calls through its
  function aspect; `g.union_of(variant)` the variant's union type.

`typeof(x)` is the constant function yielding the type of the value `x` (for naming a builtin object's type, which
no type expression names); `make((g, variant, payload))` is the constant function making a union value: `g` and `variant` are constants (a
graph and a variant handle lowered into the caller's code), `payload` the payload value (`()` for a variant without
one); the result is typed by the variant's union.
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    errs_t,
    a,
    asp_iface,
    bim,
    body,
    cast_value,
    code_none,
    const_arg,
    const_eval_in,
    const_fn,
    cv_of,
    cve_type,
    loc,
    lookup,
    lt,
    ok_cve,
    ret_m,
    set_func,
    t,
    tuple_elements,
    unwrap_cve_m,
    value_type,
    xx,
)
from . import gen, themodel

FILE = "themodel-dynamic.atz"

INT_TYPES = {(True, 8): "byte", (True, 16): "short", (True, 32): "int", (True, 64): "long"}
INT_TYPES.update({(False, 8): "ubyte", (False, 16): "ushort", (False, 32): "uint", (False, 64): "ulong"})
FLOAT_TYPES = {32: "float", 64: "double"}


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _ty(e, name):
    """A builtin type as a run-time type value (so differing arms of an `if` or `match` merge)."""
    return e.mb.as_(e.mb.builtin("types", name), e.mb.eval_type())


def _key(e, unique):
    return e.mb.as_(unique, e.mb.types_constkey())


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("themodel-dynamic: "), *parts))


def _method(e, out, obj, name, arg_type, ret, body_):
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def _func(e, out, name, arg_type, ret, body_, exc=None):
    """A function of the set, bound as `name` (its value) from `name_b`; `ret` is None for one yielding nothing,
    `exc` its exception type."""
    set_func(e, out, "themodel_dynamic", name, arg_type, ret, body_, exc)


def _tm(e, *path):
    return e.fld(e.v("tm"), *path)


def _type_map_t(e):
    return e.map_type(e.mb.types_constkey(), e.mb.eval_type())


def _value_map_t(e):
    return e.map_type(e.mb.types_constkey(), e.mb.eval_value())


def _graph_obj(e, top):
    top.append(e.let("graph", e.def_object(e.v("d"), "themodel dynamic graph")))
    top.append(
        e.object_impl(
            e.v("graph"),
            e.rec(
                p("model", _tm(e, "model", "type")),
                p("types", _type_map_t(e)),
                p("ctors", _value_map_t(e)),
                p("unions", _type_map_t(e)),
            ),
        )
    )
    _method(e, top, "graph", "model", e.tup(), _tm(e, "model", "type"), e.seq(e.ret(_in(e, "model"))))

    def lookup_in(map_name, key, what):
        return gen.map_lookup(e, _in(e, map_name), key, _panic(e, e.s(what + " is not of this graph's model")))

    _method(
        e,
        top,
        "graph",
        "type",
        _tm(e, "handle", "type"),
        e.mb.eval_type(),
        lookup_in("types", e.call_m0(e.v("arg"), "id"), "the type"),
    )
    _method(
        e,
        top,
        "graph",
        "ctor",
        _tm(e, "variant", "type"),
        e.mb.eval_value(),
        lookup_in("ctors", e.call_m0(e.v("arg"), "id"), "the variant"),
    )
    _method(
        e,
        top,
        "graph",
        "union_of",
        _tm(e, "variant", "type"),
        e.mb.eval_type(),
        lookup_in("unions", e.call_m0(e.v("arg"), "id"), "the variant"),
    )

    def of(ref):
        return e.call_m(e.v("outer"), "type_of", ref)

    def boxed(ref):
        return e.call_m(e.v("outer"), "boxed", ref)

    def int_type(table, prefix):
        """Nested ifs over the payload `__r` picking the builtin type."""
        out = _panic(e, e.s("no " + prefix + " type has that width"))
        for (signed, bits), name in reversed(list(table.items())):
            cond = e.mb.if_of(
                [
                    (
                        e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
                        e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
                    )
                ],
                e.mb.as_(e.b(False), e.mb.types_bool()),
            )
            out = e.if_else(cond, _ty(e, name + prefix), out)
        return out

    def float_type(suffix):
        out = _panic(e, e.s("no float type has that width"))
        for bits, name in reversed(list(FLOAT_TYPES.items())):
            out = e.if_else(e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)), _ty(e, name + suffix), out)
        return out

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
                    p("bool", _ty(e, "bool")),
                    p("int", int_type(INT_TYPES, "")),
                    p("float", float_type("")),
                    p("string", _ty(e, "string")),
                    p("bytes", e.mb.as_(e.list_type(e.mb.builtin("types", "ubyte")), e.mb.eval_type())),
                    p("list", e.mb.as_(e.list_type(of(e.fld(e.v("__r"), "elem"))), e.mb.eval_type())),
                    p(
                        "option",
                        e.mb.as_(e.call(e.mb.types_option(), of(e.fld(e.v("__r"), "elem"))), e.mb.eval_type()),
                    ),
                    p(
                        "map",
                        e.mb.as_(
                            e.map_type(boxed(e.fld(e.v("__r"), "key")), boxed(e.fld(e.v("__r"), "value"))),
                            e.mb.eval_type(),
                        ),
                    ),
                    p("named", e.call_m(e.v("outer"), "type", e.fld(e.v("__r"), "handle"))),
                )
            )
        ),
    )
    _method(
        e,
        top,
        "graph",
        "boxed",
        _tm(e, "ref", "type"),
        e.mb.eval_type(),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__r",
                    of(e.v("arg")),
                    p("bool", _ty(e, "bool_box")),
                    p("int", int_type(INT_TYPES, "_box")),
                    p("float", float_type("_box")),
                )
            )
        ),
    )


def _typeof(e, top):
    """`typeof(x)`: the type of the value `x` as a constant, for naming the type of a value made by a builtin
    (a definition set's builders) where no type expression exists. In a set of its own, finished first: a constant
    function is callable only once its set is finished."""
    top.append(e.let("dt", e.define()))
    const_fn(
        e,
        top,
        "typeof_b",
        "themodel_dynamic.typeof",
        body(
            e,
            ret_m(
                e,
                ok_cve(
                    e,
                    unwrap_cve_m(
                        e,
                        const_eval_in(e, xx(e), loc(e), e.stage(e.lower(cve_type(e, a(e, "argument"))))),
                    ),
                ),
            ),
        ),
        d="dt",
    )
    top.append(e.finish(e.v("dt")))


def _build(e, top):
    handle_t = e.lower(_tm(e, "handle", "type"))
    typeof = e.lower(e.fld(e.v("typeof_b"), "func"))

    def handles_of(kind):
        return e.v(kind + "hs")

    def builders_of(kind):
        return e.v(kind + "bs")

    def empty_fields():
        return e.call(e.mb.builtin("types", "record"), e.map_new(e.mb.types_constkey(), e.mb.eval_type()))

    _func(
        e,
        top,
        "build",
        _tm(e, "model", "type"),
        t(e, "graph"),
        e.seq(
            e.if_only(e.not_(e.call_m0(e.v("arg"), "finished")), _panic(e, e.s("the model is not finished"))),
            # the builders' types, from a throwaway set: lists of builders need them
            e.let("d0", e.define()),
            e.let("rb_t", e.call(typeof, e.call_m(e.v("d0"), "record", e.s("themodel-dynamic probe")))),
            e.let("ub_t", e.call(typeof, e.call_m0(e.v("d0"), "union"))),
            e.let("d2", e.define()),
            e.let("types", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.let("ctors", e.map_new(e.mb.types_constkey(), e.mb.eval_value())),
            e.let("unions", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
            e.let("rhs", e.list_new(handle_t)),
            e.let("rbs", e.list_new(e.v("rb_t"))),
            e.let("uhs", e.list_new(handle_t)),
            e.let("ubs", e.list_new(e.v("ub_t"))),
            # pass 1: every declared type gets its target type, so fields may name any of them
            e.foreach(
                e.call_m0(e.v("arg"), "handles"),
                "h",
                e.match_of(
                    e.call_m0(e.v("h"), "kind"),
                    "__k",
                    None,
                    p(
                        "record",
                        e.seq(
                            e.let("rb", e.call_m(e.v("d2"), "record", e.call_m0(e.v("h"), "name"))),
                            e.call_m(
                                e.v("types"), "put", e.tup(_key(e, e.call_m0(e.v("h"), "id")), e.fld(e.v("rb"), "type"))
                            ),
                            e.push(handles_of("r"), e.v("h")),
                            e.push(builders_of("r"), e.v("rb")),
                        ),
                    ),
                    p(
                        "union",
                        e.seq(
                            e.let("ub", e.call_m0(e.v("d2"), "union")),
                            e.call_m(
                                e.v("types"), "put", e.tup(_key(e, e.call_m0(e.v("h"), "id")), e.fld(e.v("ub"), "type"))
                            ),
                            e.push(handles_of("u"), e.v("h")),
                            e.push(builders_of("u"), e.v("ub")),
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
                        p("ctors", e.v("ctors")),
                        p("unions", e.v("unions")),
                    ),
                ),
            ),
            # pass 2: records get their fields, unions their variants
            e.let("i", e.int_of(0)),
            e.foreach(
                handles_of("r"),
                "h",
                e.seq(
                    e.let("rb", e.call_m(builders_of("r"), "get", e.v("i"))),
                    e.let("fields", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
                    e.foreach(
                        e.call_m0(e.v("h"), "fields"),
                        "f",
                        e.call_m(
                            e.v("fields"),
                            "put",
                            e.tup(
                                e.mb.as_(e.call_m0(e.v("f"), "name"), e.mb.types_constkey()),
                                e.call_m(e.v("g"), "type_of", e.call_m0(e.v("f"), "type")),
                            ),
                        ),
                    ),
                    e.call_m(e.v("rb"), "impl", e.call(e.mb.builtin("types", "record"), e.v("fields"))),
                    e.incr(e.v("i")),
                ),
            ),
            e.mb.set(e.v("i"), e.int_of(0)),
            e.foreach(
                handles_of("u"),
                "h",
                e.seq(
                    e.let("ub", e.call_m(builders_of("u"), "get", e.v("i"))),
                    e.foreach(
                        e.call_m0(e.v("h"), "variants"),
                        "v",
                        e.seq(
                            e.let(
                                "pt",
                                e.match_of(
                                    e.call_m0(e.v("v"), "payload"),
                                    "__pl",
                                    None,
                                    p("some", e.call_m(e.v("g"), "type_of", e.v("__pl"))),
                                    p("none", e.mb.as_(empty_fields(), e.mb.eval_type())),
                                ),
                            ),
                            e.let(
                                "ctor",
                                e.call_m(
                                    e.v("ub"),
                                    "variant",
                                    e.rec(
                                        p("tag", e.mb.as_(e.call_m0(e.v("v"), "name"), e.mb.types_constkey())),
                                        p("type_ref", e.v("pt")),
                                    ),
                                ),
                            ),
                            e.call_m(e.v("ctors"), "put", e.tup(_key(e, e.call_m0(e.v("v"), "id")), e.v("ctor"))),
                            e.call_m(
                                e.v("unions"),
                                "put",
                                e.tup(_key(e, e.call_m0(e.v("v"), "id")), e.fld(e.v("ub"), "type")),
                            ),
                        ),
                    ),
                    e.incr(e.v("i")),
                ),
            ),
            e.finish(e.v("d2")),
            e.ret(e.v("g")),
        ),
        # a definition function (its set's `finish` throws the set's compile errors to module code)
        exc=errs_t(e),
    )


def union_stmts(e, g, variant, payload, bind):
    """Host statements (in a constant function, `arg` its `{xx, loc, ...}`) binding `bind` to the code value of the
    union value of the variant `variant` (a variant handle) of the graph `g` over the payload code value `payload`:
    the variant's constructor called through its function aspect, the result cast to the variant's union type."""
    return [
        e.let(bind + "_ctor", e.call_m(g, "ctor", variant)),
        e.let(bind + "_fa", lookup(e, xx(e), value_type(e, e.v(bind + "_ctor")), asp_iface(e, "function"))),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_fa"), "is_some")),
            e.mb.panic(e.s("themodel-dynamic: a variant constructor is not callable")),
        ),
        e.let(
            bind + "_r",
            unwrap_cve_m(
                e,
                bim(
                    e,
                    asp_iface(e, "function"),
                    "call",
                    e.fld(e.v(bind + "_fa"), "value"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("function", cv_of(e, code_none(e, loc(e)), e.v(bind + "_ctor"))),
                        p("argument", payload),
                    ),
                ),
            ),
        ),
        e.let(
            bind,
            unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.call_m(g, "union_of", variant), e.v(bind + "_r"))),
        ),
    ]


def tuple_args(e, label, shape, specs):
    """Host statements binding the constant function's tuple argument (`shape`: the error when it is no tuple of as
    many parts as `specs`): `specs` are (bind, spec, shown) triples, a
    spec `None` taking the code value as it is (a run-time value), else a `const_arg` spec (`shown` names the part
    in its errors). Every constant part is read before any failure leaves: the errors of all of them are the
    call's."""
    out = tuple_elements(e, shape, a(e, "argument"), "__t", len(specs))
    out.append(tm.gather_let(e, "__tac"))
    for i, (bind, spec, shown) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(i))
        if spec is None:
            out.append(e.let(bind, cv))
        else:
            out.append(
                tm.part_opt(
                    e,
                    "__tac",
                    bind,
                    tm.spec_type(e, spec),
                    lambda fail, cv=cv, spec=spec, bind=bind, shown=shown: const_arg(
                        e, label, cv, spec, bind, shown, fail
                    ),
                )
            )
    out.append(tm.fail_gathered(e, "__tac", tm.fail_ret(e)))
    out += [tm.part_value(e, bind) for bind, spec, _ in specs if spec is not None]
    return out


def _make(e, top):
    """`make((g, variant, payload))`."""
    const_fn(
        e,
        top,
        "make_b",
        "themodel_dynamic.make",
        body(
            e,
            *tuple_args(
                e,
                "themodel_dynamic.make",
                "themodel_dynamic.make: the argument is (graph, variant, payload)",
                [
                    ("__g", ("obj", lt(e, "graph")), "graph"),
                    ("__v", ("obj", e.lower(_tm(e, "variant", "type"))), "variant"),
                    ("__p", None, "payload"),
                ],
            ),
            *union_stmts(e, e.v("__g"), e.v("__v"), e.v("__p"), "__u"),
            ret_m(e, ok_cve(e, e.v("__u"))),
        ),
    )


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _typeof(e, top)
    _graph_obj(e, top)
    _build(e, top)
    _make(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("graph", e.rec(p("type", t(e, "graph")))),
                p("build", e.v("build")),
                p("make", e.fld(e.v("make_b"), "func")),
                p("typeof", e.fld(e.v("typeof_b"), "func")),
            )
        )
    )
    return top
