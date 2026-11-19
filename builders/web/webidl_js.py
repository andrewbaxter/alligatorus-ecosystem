"""webidl-js.atz: the JS side of WebIDL bindings, built on the js target (js-es2020.atz): the runtime (a handle table
with a free list, string and byte views over the wasm memory, the variables `instance` and `table` the loader
assigns: the wasm instance and its function table, whose export name is the target's) and, per webidl import of a wasm
module, the function implementing it. `runtime({mod})` declares the runtime in the js module and yields its values and
types (`rt_t`); `define({mod, name, rt})` yields the function (a declared value, `js.gen_fn`'s) for the import `name`:
`release` (frees a handle), an intrinsic (webidl.atz's `INTRINSICS`), or a spec member by its signature
(`webidl.sig_name`).

A member hook's body depends on the signature (how many parameters, what each converts to), so it is not a staged
expression but a generator (`wjhook`, a callable type): called by `js.gen_fn` with the parameters as one tuple code
value, it composes the body from fixed-shape staged pieces with the dynamic parts grafted in (the argument list is a
tuple code value the target builds from a host list, converted to an `any` array). The receiver and the member are
reached through `Reflect` (`get`, `set`, `apply`, `construct`) on `any` values: the spec is the type information, the
glue only converts at the boundary (a handle to its table entry, pointer and length to a string or a byte view, a
flag and a value to a nullable or optional argument, a result to a handle, a number or a bigint). A callback hook
(`wjcbhook`) takes the owned callback's `(call, object, destroy)` triple, resolves the wasm function in the table and
binds a typed trampoline (`wjtramp`, another generated function) to it and to a cell holding the object pointer with
`Function.prototype.bind.call`, so the JS side holds a plain function without the glue needing closures; the handle's
slot keeps the destroy and the cell, and releasing the handle marks the cell released and calls the destroy (the
handle owns the closure). The JS function may outlive its handle (a listener never removed): called after the
release, the trampoline reads the released cell and throws a JS Error (`js.panic`'s `Panic$`) instead of reaching
the destroyed closure. A handle argument the signature types as an interface (a typed listener's event) is checked
first (`cb_arg`: the interface's prototype on its chain): any other value, e.g. a synthetic `dispatchEvent` of a plain
`Event` under `pointerdown`, throws a TypeError and the call never reaches wasm.
"""

from .. import target_mb as tm

from ..core import errs, values
from ..eco_mb import p
from ..target_mb import (
    const_eval_in,
    a,
    and_b,
    body,
    callable_type,
    code_none,
    code_t,
    composite_parts,
    cv_no,
    cv_of,
    cve_code,
    cve_value,
    def_empty_binding,
    graft,
    loc,
    ok_cve,
    or_b,
    push,
    ret_m,
    staged_in,
    ty,
    unwrap_cve_m,
    unwrap_m,
    variant_is,
    xx,
)
from ..javascript.js import fn_t
from .webidl import INTRINSICS

# The runtime's values (`js.func_fn`/`var_fn`/`global_fn` results: declared values) and types a hook refers to.
RT_VALUES = [
    "h_new",
    "h_new_cb",
    "cb_obj",
    "cb_arg",
    "h_get",
    "h_free",
    "str",
    "bytes",
    "handles",
    "free_handles",
    "encoder",
    "instance",
    "table",
    "reflect_get",
    "reflect_set",
    "reflect_apply",
    "reflect_construct",
    "global_this",
]
RT_TYPES = ["instance_t", "exports_t", "anys_t", "numbers_t", "typeerror_t"]


def jsc(e, kind, *fields):
    """A call of the js definition const function `kind` (from a staged body; `js` the js target bound)."""
    return e.call(e.lower(e.fld(e.v("js"), kind)), e.rec(*fields))


def _jt(e, name):
    """A js type or value (`js.<name>`) in a staged body."""
    return e.lower(e.fld(e.v("js"), name))


def _fn_t(e, params, ret, throws=None):
    return fn_t(e, e.lower(e.v("js")), params, ret, throws)


def _hfn_t(e, params, ret, throws):
    """A function type from a host list of parameter types; `throws`: an option of a type."""
    return jsc(e, "h_fn", e.p("params", params), e.p("ret", ret), e.p("throws", throws))


def _obj(e, name):
    """A nominal object type named `name` (a constant); object types are identified by their name."""
    return jsc(e, "object", e.p("name", e.s(name)))


def member_t(e):
    return e.rec(e.p("name", e.mb.types_string()), e.p("ty", ty(e)))


def members_of(e, pairs):
    """A host list of `{name, ty}` from `(name, type)` pairs (names are host strings)."""
    return e.list_new(member_t(e), *[e.rec(e.p("name", e.s(k)), e.p("ty", v)) for k, v in pairs])


def h_members(e, obj, fields, methods):
    """The members `fields`/`methods` (pairs) declared on the object type `obj` (`js.h_members`: the types may be
    computed)."""
    return jsc(
        e,
        "h_members",
        e.p("object", obj),
        e.p("fields", members_of(e, fields)),
        e.p("methods", members_of(e, methods)),
    )


def _members(e, obj, fields, methods):
    return h_members(e, obj, fields, methods)


def _global(e, name, ty_):
    return jsc(e, "global_fn", e.p("name", e.s(name)), e.p("ty", ty_))


def _var(e, name, ty_):
    return jsc(e, "var_fn", e.p("mod", e.v("m")), e.p("name", e.s(name)), e.p("ty", ty_))


def _func(e, name, params, ty_, body_):
    """A function compiled into the module `m` from the staged body `body_` (a js expression over the parameters)."""
    return jsc(e, "func_fn", *tm.fn_def_fields(e, e.v("m"), name, params, ty_, body_))


def _rt_t(e):
    """What `runtime` yields: the runtime's declared values (lowering wrappers) and the nominal types other modules
    extend (`exports_t`: platform-browser.atz declares `_start` on it) or use."""
    return e.rec(
        *[e.p(n, e.mb.eval_value()) for n in RT_VALUES],
        *[e.p(n, ty(e)) for n in RT_TYPES],
    )


def _rt(e, field):
    return e.fld(e.fld(e.v("arg"), "rt"), field)


def _sig(e, field):
    return e.call_m(e.v("sig"), field, e.tup())


def _some_loc(e):
    """A location for a generated function: this module's (the glue has no source of its own)."""
    return e.call(e.eval_builtin("expr_loc"), e.stage(e.seq()))


def _member_name(e, sig):
    """The member a member hook names (`base`, the overload index split off); the other kinds never read one."""
    return e.match_of(
        e.call_m(sig, "base", e.tup()),
        "__b",
        None,
        e.p("some", e.v("__b")),
        e.p("none", e.mb.panic(e.s("webidl-js: a member hook without a member"))),
    )


# ---- the runtime --------------------------------------------------------------------------------------------------


def _runtime(e):
    """The host statements of `runtime({mod})`."""
    rt = []
    rt.append(e.let("m", e.fld(e.v("arg"), "mod")))
    for name in [
        "any",
        "number",
        "bigint",
        "bool",
        "string",
        "void",
        "null",
        "undefined",
    ]:
        rt.append(e.let(name + "_t", _jt(e, name)))
    rt.append(e.let("throw_v", _jt(e, "throw")))
    rt.append(e.let("panic_v", _jt(e, "panic")))
    for name, js_name in [
        ("u8array_t", "Uint8Array"),
        ("buffer_t", "ArrayBuffer"),
        ("memory_t", "WebAssembly.Memory"),
        ("exports_t", "WebAssembly.Exports"),
        ("instance_t", "WebAssembly.Instance"),
        ("decoder_t", "TextDecoder"),
        ("encoder_t", "TextEncoder"),
        ("marker_t", "Object"),
        ("typeerror_t", "TypeError"),
    ]:
        rt.append(e.let(name, _obj(e, js_name)))
    rt.append(e.let("anys_t", jsc(e, "array", e.p("elem", e.v("any_t")))))
    rt.append(e.let("numbers_t", jsc(e, "array", e.p("elem", e.v("number_t")))))
    # a callback's cell: one number, the object pointer its trampoline is called with, -1 once the handle is released
    rt.append(e.let("cells_t", jsc(e, "array", e.p("elem", e.v("numbers_t")))))
    number, string, void = e.v("number_t"), e.v("string_t"), e.v("void_t")
    for obj, fields, methods in [
        ("u8array_t", [("length", number)], []),
        ("memory_t", [("buffer", e.v("buffer_t"))], []),
        ("exports_t", [("memory", e.v("memory_t"))], []),
        ("instance_t", [("exports", e.v("exports_t"))], []),
        ("decoder_t", [], [("decode", _fn_t(e, [e.v("u8array_t")], string))]),
        (
            "encoder_t",
            [],
            [
                ("encode", _fn_t(e, [string], e.v("u8array_t"))),
                ("encodeInto", _fn_t(e, [string, e.v("u8array_t")], e.v("any_t"))),
            ],
        ),
    ]:
        rt.append(_members(e, e.v(obj), fields, methods))
    # The function table viewed with `get` typed by a callback's destroy (`fn(object)`).
    rt.append(e.let("dtable_t", _obj(e, "WebAssembly.Table/destroy")))
    rt.append(
        _members(e, e.v("dtable_t"), [], [("get", _fn_t(e, [number], _fn_t(e, [number], void)))]),
    )
    # The module variables: the table of objects (handles index it), its free slots, per slot the table index of the
    # destroy its release calls (-1: none) and the callback's cell holding the object it is called on (a callback's
    # handle owns its closure: webidl-llvm.atz), the freed-slot marker, the wasm instance and its function table
    # (assigned by the loader once instantiated: the table's export name is the target's), the string coders.
    for g, ty_ in [
        ("handles", "anys_t"),
        ("free_handles", "numbers_t"),
        ("drop_fns", "numbers_t"),
        ("drop_cells", "cells_t"),
        ("freed", "any_t"),
        ("instance", "instance_t"),
        ("table", "any_t"),
        ("decoder", "decoder_t"),
        ("encoder", "encoder_t"),
    ]:
        rt.append(e.let(g, _var(e, g, e.v(ty_))))
    for g, js_name, params, ret in [
        ("Anys", "Array", [], "anys_t"),
        ("Numbers", "Array", [], "numbers_t"),
        ("Cells", "Array", [], "cells_t"),
        ("Marker", "Object", [], "marker_t"),
        ("TextDecoder", "TextDecoder", [], "decoder_t"),
        ("TextEncoder", "TextEncoder", [], "encoder_t"),
        ("Uint8Array", "Uint8Array", ["buffer_t", "number_t", "number_t"], "u8array_t"),
        ("TypeError", "TypeError", ["string_t"], "typeerror_t"),
    ]:
        rt.append(
            e.let(
                g,
                _global(
                    e,
                    js_name,
                    jsc(
                        e,
                        "ctor",
                        e.p("params", e.tup(*[e.v(pt) for pt in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    any_ = e.v("any_t")
    for g, js_name, ty_ in [
        ("String", "String", _fn_t(e, [number], string)),
        ("reflect_get", "Reflect.get", _fn_t(e, [any_, string], any_)),
        ("reflect_set", "Reflect.set", _fn_t(e, [any_, string, any_], e.v("bool_t"))),
        ("reflect_apply", "Reflect.apply", _fn_t(e, [any_, any_, e.v("anys_t")], any_)),
        (
            "reflect_construct",
            "Reflect.construct",
            _fn_t(e, [any_, e.v("anys_t")], any_),
        ),
        ("global_this", "globalThis", any_),
        # a trampoline bound to its wasm function and its cell (`h_new_cb`)
        ("bind_cb", "Function.prototype.bind.call", _fn_t(e, [any_, e.v("null_t"), any_, e.v("numbers_t")], any_)),
    ]:
        rt.append(e.let(g, _global(e, js_name, ty_)))

    def L(name):
        return e.lower(e.v(name))

    rt.append(
        tm.module_must(
            e,
            e.call_m(
                e.v("m"),
                "run",
                e.stage(
                    e.seq(
                        e.mb.set(L("handles"), e.call(L("Anys"), e.tup())),
                        e.mb.set(L("free_handles"), e.call(L("Numbers"), e.tup())),
                        e.mb.set(L("drop_fns"), e.call(L("Numbers"), e.tup())),
                        e.mb.set(L("drop_cells"), e.call(L("Cells"), e.tup())),
                        # The marker a freed slot holds (distinct from every value a handle can hold, `undefined`
                        # included), so a use or a second free of a freed handle throws instead of reading a stale slot.
                        e.mb.set(L("freed"), e.mb.as_(e.call(L("Marker"), e.tup()), L("any_t"))),
                        e.mb.set(L("decoder"), e.call(L("TextDecoder"), e.tup())),
                        e.mb.set(L("encoder"), e.call(L("TextEncoder"), e.tup())),
                    )
                ),
            ),
        )
    )

    def lit(text):
        return e.mb.as_(e.s(text), L("string_t"))

    def not_live(what):
        """`h` is out of the table or freed: throw."""
        return e.if_only(
            or_b(
                e,
                e.mb.operator_ge(e.v("h"), e.fld(L("handles"), "length")),
                e.mb.operator_eq(e.call(e.fld(L("handles"), "at"), e.v("h")), L("freed")),
            ),
            e.call(
                L("throw_v"),
                e.mb.operator_add(
                    e.mb.operator_add(lit("webidl: handle "), e.call(L("String"), e.v("h"))),
                    lit(what),
                ),
            ),
        )

    throws = string
    rt.append(
        e.let(
            "h_new",
            _func(
                e,
                "h_new",
                ["o"],
                _fn_t(e, [any_], number),
                e.mb.labeled(
                    "f",
                    e.seq(
                        e.if_only(
                            e.mb.operator_gt(e.fld(L("free_handles"), "length"), e.n(0)),
                            e.seq(
                                e.let(
                                    "i",
                                    e.call(e.fld(L("free_handles"), "pop"), e.tup()),
                                ),
                                e.mb.set(e.call(e.fld(L("handles"), "at"), e.v("i")), e.v("o")),
                                e.mb.set(e.call(e.fld(L("drop_fns"), "at"), e.v("i")), e.n(-1)),
                                e.mb.return_to("f", e.v("i")),
                            ),
                        ),
                        e.let("n", e.fld(L("handles"), "length")),
                        e.seq(e.call(e.fld(L("handles"), "push"), e.v("o")), e.seq()),
                        e.seq(e.call(e.fld(L("drop_fns"), "push"), e.n(-1)), e.seq()),
                        e.seq(e.call(e.fld(L("drop_cells"), "push"), e.call(L("Numbers"), e.tup())), e.seq()),
                        e.mb.return_to("f", e.v("n")),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "h_get",
            _func(
                e,
                "h_get",
                ["h"],
                _fn_t(e, [number], any_, throws),
                e.mb.labeled(
                    "f",
                    e.seq(
                        not_live(" is not live"),
                        e.mb.return_to("f", e.call(e.fld(L("handles"), "at"), e.v("h"))),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "h_free",
            _func(
                e,
                "h_free",
                ["h"],
                _fn_t(e, [number], void, throws),
                e.seq(
                    not_live(" freed twice"),
                    e.let("d", e.call(e.fld(L("drop_fns"), "at"), e.v("h"))),
                    e.mb.set(e.call(e.fld(L("handles"), "at"), e.v("h")), L("freed")),
                    e.mb.set(e.call(e.fld(L("drop_fns"), "at"), e.v("h")), e.n(-1)),
                    e.seq(e.call(e.fld(L("free_handles"), "push"), e.v("h")), e.seq()),
                    # a callback's handle: its cell is marked released (the JS function, wherever it is still held,
                    # panics when called from then on), then its closure is destroyed, after the slot is free
                    e.if_only(
                        e.mb.operator_ge(e.v("d"), e.n(0)),
                        e.seq(
                            e.let("c", e.call(e.fld(L("drop_cells"), "at"), e.v("h"))),
                            e.let("o", e.call(e.fld(e.v("c"), "at"), e.n(0))),
                            e.mb.set(e.call(e.fld(e.v("c"), "at"), e.n(0)), e.n(-1)),
                            e.call(
                                e.call(
                                    e.fld(
                                        _any_cast(e, e.mb.as_(L("table"), L("any_t")), L("dtable_t")),
                                        "get",
                                    ),
                                    e.v("d"),
                                ),
                                e.v("o"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "h_new_cb",
            _func(
                e,
                "h_new_cb",
                ["t", "w", "d", "obj"],
                _fn_t(e, [any_, any_, number, number], number),
                e.mb.labeled(
                    "fn",
                    e.seq(
                        e.let("c", e.call(L("Numbers"), e.tup())),
                        e.seq(e.call(e.fld(e.v("c"), "push"), e.v("obj")), e.seq()),
                        e.let(
                            "h",
                            e.call(
                                L("h_new"),
                                e.call(
                                    L("bind_cb"), e.tup(e.v("t"), e.mb.as_(e.tup(), L("null_t")), e.v("w"), e.v("c"))
                                ),
                            ),
                        ),
                        e.mb.set(e.call(e.fld(L("drop_fns"), "at"), e.v("h")), e.v("d")),
                        e.mb.set(e.call(e.fld(L("drop_cells"), "at"), e.v("h")), e.v("c")),
                        e.mb.return_to("fn", e.v("h")),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "cb_obj",
            _func(
                e,
                "cb_obj",
                ["c"],
                _fn_t(e, [e.v("numbers_t")], number),
                e.mb.labeled(
                    "fn",
                    e.seq(
                        e.let("o", e.call(e.fld(e.v("c"), "at"), e.n(0))),
                        # released: the closure is gone, the call never reaches wasm (a JS Error, `Panic$`)
                        e.if_only(
                            e.mb.operator_lt(e.v("o"), e.n(0)),
                            e.call(L("panic_v"), lit("webidl: a callback called after its handle was released")),
                        ),
                        e.mb.return_to("fn", e.v("o")),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "bytes",
            _func(
                e,
                "bytes",
                ["ptr", "len"],
                _fn_t(e, [number, number], e.v("u8array_t")),
                e.call(
                    L("Uint8Array"),
                    e.tup(
                        e.fld(L("instance"), "exports", "memory", "buffer"),
                        e.v("ptr"),
                        e.v("len"),
                    ),
                ),
            ),
        )
    )
    rt.append(
        e.let(
            "str",
            _func(
                e,
                "str",
                ["ptr", "len"],
                _fn_t(e, [number, number], string),
                e.call(
                    e.fld(L("decoder"), "decode"),
                    e.call(L("bytes"), e.tup(e.v("ptr"), e.v("len"))),
                ),
            ),
        )
    )

    # A callback's handle argument typed as an interface (a listener's event: webidl.atz types it by the event's
    # static interface), `cb_arg(o, iface)`: the JS value `o` when it is one (the interface's prototype on its
    # prototype chain, what `instanceof` tests), else a TypeError thrown before the call reaches wasm (a synthetic
    # event dispatched under a type whose spec interface it does not implement).
    def proto(base, name):
        return e.call(L("reflect_get"), e.tup(e.call(L("reflect_get"), e.tup(base, name)), lit("prototype")))

    rt.append(
        e.let(
            "cb_arg",
            _func(
                e,
                "cb_arg",
                ["o", "iface"],
                _fn_t(e, [any_, string], any_, e.v("typeerror_t")),
                e.mb.labeled(
                    "fn",
                    e.seq(
                        e.let("cargs", e.call(L("Anys"), e.tup())),
                        e.seq(e.call(e.fld(e.v("cargs"), "push"), e.v("o")), e.seq()),
                        e.if_only(
                            e.not_(
                                _any_cast(
                                    e,
                                    e.call(
                                        L("reflect_apply"),
                                        e.tup(
                                            e.call(
                                                L("reflect_get"),
                                                e.tup(proto(L("global_this"), lit("Object")), lit("isPrototypeOf")),
                                            ),
                                            proto(L("global_this"), e.v("iface")),
                                            e.v("cargs"),
                                        ),
                                    ),
                                    L("bool_t"),
                                )
                            ),
                            e.call(
                                L("throw_v"),
                                e.call(
                                    L("TypeError"),
                                    e.mb.operator_add(lit("webidl: a callback's argument is not a "), e.v("iface")),
                                ),
                            ),
                        ),
                        e.mb.return_to("fn", e.v("o")),
                    ),
                ),
            ),
        )
    )
    rt.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in RT_VALUES + RT_TYPES])))
    return rt


# ---- `define`: release and the intrinsics (fixed shapes) ----------------------------------------------------------


def _any_cast(e, value, to):
    """In a js body: `value` (an `any`) viewed as the js type `to` (a host value, lowered)."""
    return e.call(
        e.lower(e.lower(e.fld(e.v("js"), "any_cast"))),
        e.rec(e.p("value", value), e.p("to", to)),
    )


def _intrinsic_defs(e):
    """The intrinsics as fixed-shape functions: `(name, params, param types, ret, body)` over the runtime `rt`
    (lowered into the body as `R`) and the js types (`T`)."""

    def R(name):
        return e.lower(_rt(e, name))

    def T(name):
        return e.lower(e.v(name + "_t"))

    def h_get(h):
        return e.call(R("h_get"), h)

    def h_new(v):
        return e.call(R("h_new"), v)

    def string_of(h):
        return _any_cast(e, h_get(h), T("string"))

    def seq_of(h):
        return _any_cast(e, h_get(h), e.lower(_rt(e, "anys_t")))

    number = e.v("number_t")
    void = e.v("void_t")
    h, i, ptr, len_, x, y = (e.v(n) for n in ["h", "i", "ptr", "len", "x", "y"])
    defs = [
        ("handle_dup", ["h"], [number], number, h_new(h_get(h))),
        (
            "handle_count",
            [],
            [],
            number,
            e.mb.operator_sub(e.fld(R("handles"), "length"), e.fld(R("free_handles"), "length")),
        ),
        (
            "string_len",
            ["h"],
            [number],
            number,
            e.fld(e.call(e.fld(R("encoder"), "encode"), string_of(h)), "length"),
        ),
        (
            "string_copy",
            ["h", "ptr", "len"],
            [number, number, number],
            void,
            e.seq(
                e.call(
                    e.fld(R("encoder"), "encodeInto"),
                    e.tup(string_of(h), e.call(R("bytes"), e.tup(ptr, len_))),
                ),
                e.seq(),
            ),
        ),
        ("seq_len", ["h"], [number], number, e.fld(seq_of(h), "length")),
        (
            "seq_get",
            ["h", "i"],
            [number, number],
            number,
            h_new(e.call(e.fld(seq_of(h), "at"), i)),
        ),
    ]
    for name, js_name, params in [
        ("sin", "Math.sin", ["x"]),
        ("cos", "Math.cos", ["x"]),
        ("atan2", "Math.atan2", ["y", "x"]),
        ("exp", "Math.exp", ["x"]),
        ("log", "Math.log", ["x"]),
        ("pow", "Math.pow", ["x", "y"]),
    ]:
        args = [e.v(pn) for pn in params]
        defs.append(
            (
                name,
                params,
                [number] * len(params),
                number,
                e.call(
                    e.lower(_global(e, js_name, _fn_t(e, [number] * len(params), number))),
                    args[0] if len(args) == 1 else e.tup(*args),
                ),
            )
        )
    assert [d[0] for d in defs] == list(INTRINSICS), "webidl-js intrinsics differ from INTRINSICS"
    for name, params, _, _, _ in defs:
        assert len(params) == sum(2 if kind == "str" else 1 for kind in INTRINSICS[name][0]), name
    return defs


# ---- the generators: a hook's body from its parameters ------------------------------------------------------------


_BLOCKS = [0]


def _block(e, stmts, value):
    """A valued block: `stmts` then `value` returned from it (a sequence yields no value by itself)."""
    _BLOCKS[0] += 1
    label = "b" + str(_BLOCKS[0])
    return e.mb.labeled(label, e.seq(*stmts, e.mb.return_to(label, value)))


def _take(e, var, fail):
    """Host statements binding `var` to the next parameter code value (`els`, at `pi`); its errors leave by
    `fail`."""
    return [
        e.let(var, tm.unwrap_or(e, e.call_m(e.v("els"), "get", tm.index_key(e, e.fld(e.v("pi"), "v"))), fail)),
        e.incr(e.fld(e.v("pi"), "v")),
    ]


def _val(e, cv):
    """The value of `cv` without its code (a variable reference: spliced as many times as needed; the code is
    emitted once by whoever took the code value)."""
    return cv_of(e, code_none(e, loc(e)), cve_value(e, cv))


def _emit(e, cv):
    """Host statement: the code of `cv` into the body's codes (`codes`)."""
    return push(e, e.v("codes"), cve_code(e, cv))


def _codes(e):
    """The body's codes as one code."""
    return unwrap_m(
        e,
        tm.bim(
            e,
            e.mb.eval_target(),
            "seq",
            e.fld(xx(e), "target"),
            e.rec(p("loc", loc(e)), p("entries", e.v("codes"))),
        ),
        e.mb.types_cve(),
    )


def _tuple_cv(e, items):
    """The tuple code value of the list `items` (eresult(cve)s), the target's: its record keyed 0..n-1."""
    return e.mb.labeled(
        "__tc",
        e.seq(
            e.let("__tp", tm.parts_new(e)),
            e.let("__ti", e.rec(p("v", e.int_of(0)))),
            e.foreach(
                items,
                "__te",
                e.seq(
                    e.call_m(e.v("__tp"), "put", e.tup(tm.index_key(e, e.fld(e.v("__ti"), "v")), e.v("__te"))),
                    e.incr(e.fld(e.v("__ti"), "v")),
                ),
            ),
            e.mb.return_to(
                "__tc",
                tm.bim(
                    e,
                    e.mb.eval_target(),
                    "record",
                    e.fld(xx(e), "target"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("code", code_none(e, loc(e))),
                        p("fields", e.v("__tp")),
                    ),
                ),
            ),
        ),
    )


def _gen_lets(e):
    """Host statements opening a generator's body: the parameter code values (`els`, `pi`), the codes, the js
    types (`<name>_t`, host values lowered into the staged pieces)."""
    out = [
        e.let("els", composite_parts(e, a(e, "argument"), "record")),
        e.let("pi", e.rec(p("v", e.int_of(0)))),
        e.let("codes", e.list_new(code_t(e))),
    ]
    for name in ["any", "number", "bigint", "bool", "string", "null", "undefined"]:
        out.append(e.let(name + "_t", e.lower(e.fld(e.v("js"), name))))
    return out


def _R(e, name):
    """In a generator's staged piece: the runtime value `name`."""
    return e.lower(e.fld(in_rt(e), name))


def in_rt(e):
    return tm.in_(e, "rt")


def _T(e, name):
    """In a generator's staged piece: the js type `name` (a `_gen_lets` let)."""
    return e.lower(e.v(name + "_t"))


def _as_any(e, value):
    return e.mb.as_(value, _T(e, "any"))


def _lit(e, host_str):
    """In a generator's staged piece: the host string `host_str` as a js string literal."""
    return e.mb.as_(e.lower(host_str), _T(e, "string"))


def _nullish(e, name):
    """In a staged piece: `null`/`undefined` as an `any`."""
    return _as_any(e, e.mb.as_(e.tup(), _T(e, name)))


def _arg_conversions(e, args_list, items):
    """Host statements converting the hook's argument parameters (the signature's `args_list`) to the JS argument
    values, each pushed to `items` (eresult(cve)s of `any`): a handle to its object, a string or buffer from its
    pointer and length, a bool from its flag, a bigint to a number; an optional or nullable one from its presence
    flag and the value, `undefined`/`null` when absent. Every argument is converted before any failure leaves, so
    the errors of all of them are the hook's: a failed one skips the rest of its parameters (`pi` past all of
    them)."""

    def flag(cond):
        return e.if_else(cond, e.int_of(1), e.int_of(0))

    # the failed argument's parameters are skipped: the presence flags, then two for a string or buffer, else one
    fail = tm.fail_collect(
        e,
        "__acc",
        e.seq(
            e.mb.set(
                e.fld(e.v("pi"), "v"),
                e.mb.operator_add(
                    e.v("pi0"),
                    e.mb.operator_add(
                        e.mb.operator_add(flag(e.v("optional")), flag(e.v("nullable"))),
                        e.if_else(variant_is(e, e.v("ak"), "str", "buf"), e.int_of(2), e.int_of(1)),
                    ),
                ),
            ),
            e.mb.return_label("__acl"),
        ),
    )

    def staged(expr):
        return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail)

    return [
        tm.gather_let(e, "__acc"),
        e.foreach(
            args_list,
            "ap",
            e.seq(
                e.let("ak", e.call_m(e.v("ap"), "kind", e.tup())),
                e.let("optional", e.call_m(e.v("ap"), "optional", e.tup())),
                e.let("nullable", e.call_m(e.v("ap"), "nullable", e.tup())),
                e.let("pi0", e.fld(e.v("pi"), "v")),
                e.mb.labeled(
                    "__acl",
                    e.seq(
                        e.let("of", e.rec(p("v", e.opt_none(e.mb.types_cve())))),
                        e.let("nf", e.rec(p("v", e.opt_none(e.mb.types_cve())))),
                        e.if_only(
                            e.v("optional"),
                            e.seq(
                                *_take(e, "o", fail),
                                e.mb.set(
                                    e.fld(e.v("of"), "v"),
                                    e.opt_some(e.mb.types_cve(), e.v("o")),
                                ),
                            ),
                        ),
                        e.if_only(
                            e.v("nullable"),
                            e.seq(
                                *_take(e, "n", fail),
                                e.mb.set(
                                    e.fld(e.v("nf"), "v"),
                                    e.opt_some(e.mb.types_cve(), e.v("n")),
                                ),
                            ),
                        ),
                        e.let(
                            "x",
                            e.if_else(
                                variant_is(e, e.v("ak"), "str", "buf"),
                                _block(
                                    e,
                                    [*_take(e, "ap_", fail), *_take(e, "al", fail)],
                                    e.if_else(
                                        variant_is(e, e.v("ak"), "str"),
                                        staged(
                                            _as_any(
                                                e,
                                                e.call(
                                                    _R(e, "str"),
                                                    e.tup(
                                                        graft(e, e.v("ap_")),
                                                        graft(e, e.v("al")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        staged(
                                            _as_any(
                                                e,
                                                e.call(
                                                    _R(e, "bytes"),
                                                    e.tup(
                                                        graft(e, e.v("ap_")),
                                                        graft(e, e.v("al")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                _block(
                                    e,
                                    _take(e, "av", fail),
                                    e.if_else(
                                        variant_is(e, e.v("ak"), "handle"),
                                        staged(e.call(_R(e, "h_get"), graft(e, e.v("av")))),
                                        e.if_else(
                                            variant_is(e, e.v("ak"), "bool"),
                                            staged(
                                                _as_any(
                                                    e,
                                                    e.mb.operator_ne(graft(e, e.v("av")), e.n(0)),
                                                ),
                                            ),
                                            e.if_else(
                                                variant_is(e, e.v("ak"), "i64", "u64"),
                                                staged(
                                                    _as_any(
                                                        e,
                                                        e.call(
                                                            e.fld(graft(e, e.v("av")), "to_float"),
                                                            _T(e, "number"),
                                                        ),
                                                    ),
                                                ),
                                                staged(_as_any(e, graft(e, e.v("av")))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.let(
                            "xn",
                            e.match_of(
                                e.fld(e.v("nf"), "v"),
                                "n",
                                None,
                                p("none", e.v("x")),
                                p(
                                    "some",
                                    staged(
                                        e.if_else(
                                            e.mb.operator_ne(graft(e, e.v("n")), e.n(0)),
                                            graft(e, e.v("x")),
                                            _nullish(e, "null"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.let(
                            "xo",
                            e.match_of(
                                e.fld(e.v("of"), "v"),
                                "o",
                                None,
                                p("none", e.v("xn")),
                                p(
                                    "some",
                                    staged(
                                        e.if_else(
                                            e.mb.operator_ne(graft(e, e.v("o")), e.n(0)),
                                            graft(e, e.v("xn")),
                                            _nullish(e, "undefined"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        push(e, items, ok_cve(e, e.v("xo"))),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "__acc", tm.fail_ret(e)),
    ]


def _args_items(e, args_list):
    """Host statements binding `items` to the converted argument values (eresult(cve)s of `any`, in order) and
    `targs` to their tuple code value."""
    return [
        e.let("items", e.list_new(e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        *_arg_conversions(e, args_list, e.v("items")),
        e.let("targs", _tuple_cv(e, e.v("items"))),
    ]


def _result(e, rk, r):
    """Host statements binding `rx` to the option of the converted result (`r`, an `any`): none for void; a handle
    or string as a new handle; a bool as 0/1; a bigint from the number; else the number.
    """

    def conv(expr):
        return e.opt_some(e.mb.types_cve(), staged_in(e, expr))

    return [
        e.let(
            "rx",
            e.if_else(
                variant_is(e, rk, "void"),
                e.opt_none(e.mb.types_cve()),
                e.if_else(
                    variant_is(e, rk, "handle", "str"),
                    conv(e.call(_R(e, "h_new"), graft(e, r))),
                    e.if_else(
                        variant_is(e, rk, "bool"),
                        conv(
                            e.if_else(
                                _any_cast(e, graft(e, r), _T(e, "bool")),
                                e.mb.as_(e.n(1), _T(e, "number")),
                                e.mb.as_(e.n(0), _T(e, "number")),
                            )
                        ),
                        e.if_else(
                            variant_is(e, rk, "i64", "u64"),
                            conv(
                                e.call(
                                    e.fld(
                                        _any_cast(e, graft(e, r), _T(e, "number")),
                                        "trunc",
                                    ),
                                    _T(e, "bigint"),
                                )
                            ),
                            conv(_any_cast(e, graft(e, r), _T(e, "number"))),
                        ),
                    ),
                ),
            ),
        )
    ]


def _finish(e, rk, ret_out, r):
    """Host statements ending a hook body over the result `r` (an `any` code value, already emitted; none for a
    setter): the body's code value, valued with the converted result, or for a nullable result (`ret_out`) with
    the pair `[0, zero]`/`[1, value]` of the option's representation (a multi-value return).
    """
    big = variant_is(e, rk, "i64", "u64")
    return [
        *_result(e, rk, r),
        e.let("ret_arr_t", tm.in_(e, "ret_t")),
        ret_m(
            e,
            ok_cve(
                e,
                e.if_else(
                    ret_out,
                    e.match_of(
                        e.v("rx"),
                        "rxv",
                        None,
                        p("none", e.mb.panic(e.s("webidl-js: nullable void result"))),
                        p(
                            "some",
                            _block(
                                e,
                                [
                                    e.let(
                                        "pair",
                                        staged_in(
                                            e,
                                            e.if_else(
                                                or_b(
                                                    e,
                                                    e.mb.operator_eq(graft(e, r), _nullish(e, "null")),
                                                    e.mb.operator_eq(
                                                        graft(e, r),
                                                        _nullish(e, "undefined"),
                                                    ),
                                                ),
                                                e.mb.as_(
                                                    e.tup(
                                                        e.mb.as_(e.n(0), _T(e, "number")),
                                                        e.if_else(
                                                            e.lower(big),
                                                            e.mb.as_(e.n(0), _T(e, "bigint")),
                                                            e.mb.as_(e.n(0), _T(e, "number")),
                                                        ),
                                                    ),
                                                    e.lower(e.v("ret_arr_t")),
                                                ),
                                                e.mb.as_(
                                                    e.tup(
                                                        e.mb.as_(e.n(1), _T(e, "number")),
                                                        graft(e, e.v("rxv")),
                                                    ),
                                                    e.lower(e.v("ret_arr_t")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    _emit(e, e.v("pair")),
                                ],
                                cv_of(e, _codes(e), cve_value(e, e.v("pair"))),
                            ),
                        ),
                    ),
                    e.match_of(
                        e.v("rx"),
                        "rxv",
                        None,
                        p("none", cv_no(e, _codes(e))),
                        p(
                            "some",
                            _block(
                                e,
                                [_emit(e, e.v("rxv"))],
                                cv_of(e, _codes(e), cve_value(e, e.v("rxv"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _hook_gen(e, x):
    """`wjhook`: the body of a member hook (an operation, a getter, a setter, a constructor, the global, a cast) from
    its parameters: the receiver (the handle's object, or the interface's constructor on `globalThis`), the arguments
    converted into an `any` array, the member reached and called, set or constructed through `Reflect` (a cast or a
    borrow cast tests the interface's prototype against its argument's), the result converted."""
    sig = tm.in_(e, "sig")

    def S(field):
        return e.call_m(sig, field, e.tup())

    def reflect(name, *args):
        return e.call(_R(e, name), e.tup(*args))

    def is_proto():
        """In the js body (a cast's: the receiver is `globalThis`): whether the interface's prototype is on the
        argument's prototype chain (`Object.prototype.isPrototypeOf`, what `instanceof` tests), an `any`."""
        return reflect(
            "reflect_apply",
            reflect(
                "reflect_get",
                reflect(
                    "reflect_get",
                    reflect("reflect_get", graft(e, e.v("recv_v")), _lit(e, e.s("Object"))),
                    _lit(e, e.s("prototype")),
                ),
                _lit(e, e.s("isPrototypeOf")),
            ),
            reflect(
                "reflect_get",
                reflect("reflect_get", graft(e, e.v("recv_v")), _lit(e, S("iface"))),
                _lit(e, e.s("prototype")),
            ),
            graft(e, e.v("args_v")),
        )

    callable_type(
        e,
        x,
        "wjhook",
        e.cat(e.s("webidl-js hook "), tm.in_(e, "name")),
        [
            p("sig", e.fld(e.v("webidl"), "isig_t")),
            p("rt", _rt_t(e)),
            p("ret_t", ty(e)),
            p("name", tm.str_(e)),
        ],
        lambda other: e.eq(tm.in_(e, "name"), tm.acc(e, xx(e), other, "wjhook_m", "name")),
        "wjebinding",
        [
            *_gen_lets(e),
            e.let("kind", S("kind")),
            # the receiver: the handle's object, or the interface's constructor
            e.let(
                "recv",
                e.if_else(
                    S("self"),
                    _block(
                        e,
                        _take(e, "self_", tm.fail_ret(e)),
                        staged_in(e, e.call(_R(e, "h_get"), graft(e, e.v("self_")))),
                    ),
                    e.if_else(
                        variant_is(e, e.v("kind"), "ctor"),
                        staged_in(
                            e,
                            reflect("reflect_get", _R(e, "global_this"), _lit(e, S("iface"))),
                        ),
                        staged_in(e, _R(e, "global_this")),
                    ),
                ),
            ),
            _emit(e, e.v("recv")),
            e.let("recv_v", _val(e, e.v("recv"))),
            *_args_items(e, S("args")),
            # the arguments: a setter's one value; else the `any` array a `Reflect` call takes
            e.let(
                "args",
                e.if_else(
                    variant_is(e, e.v("kind"), "set"),
                    unwrap_cve_m(e, e.call_m(e.v("items"), "get", e.int_of(0))),
                    staged_in(
                        e,
                        e.mb.as_(graft(e, e.v("targs")), e.lower(e.fld(in_rt(e), "anys_t"))),
                    ),
                ),
            ),
            _emit(e, e.v("args")),
            e.let("args_v", _val(e, e.v("args"))),
            e.let("r_opt", e.rec(p("v", e.opt_none(e.mb.types_cve())))),
            e.if_only(
                variant_is(e, e.v("kind"), "op"),
                e.mb.set(
                    e.fld(e.v("r_opt"), "v"),
                    e.opt_some(
                        e.mb.types_cve(),
                        staged_in(
                            e,
                            reflect(
                                "reflect_apply",
                                reflect(
                                    "reflect_get",
                                    graft(e, e.v("recv_v")),
                                    _lit(e, _member_name(e, sig)),
                                ),
                                graft(e, e.v("recv_v")),
                                graft(e, e.v("args_v")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, e.v("kind"), "get"),
                e.mb.set(
                    e.fld(e.v("r_opt"), "v"),
                    e.opt_some(
                        e.mb.types_cve(),
                        staged_in(
                            e,
                            reflect(
                                "reflect_get",
                                graft(e, e.v("recv_v")),
                                _lit(e, _member_name(e, sig)),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, e.v("kind"), "set"),
                e.seq(
                    e.let(
                        "setr",
                        staged_in(
                            e,
                            e.seq(
                                reflect(
                                    "reflect_set",
                                    graft(e, e.v("recv_v")),
                                    _lit(e, _member_name(e, sig)),
                                    graft(e, e.v("args_v")),
                                ),
                                e.seq(),
                            ),
                        ),
                    ),
                    _emit(e, e.v("setr")),
                ),
            ),
            e.if_only(
                variant_is(e, e.v("kind"), "ctor"),
                e.mb.set(
                    e.fld(e.v("r_opt"), "v"),
                    e.opt_some(
                        e.mb.types_cve(),
                        staged_in(
                            e,
                            reflect(
                                "reflect_construct",
                                graft(e, e.v("recv_v")),
                                graft(e, e.v("args_v")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, e.v("kind"), "global"),
                e.mb.set(
                    e.fld(e.v("r_opt"), "v"),
                    e.opt_some(e.mb.types_cve(), e.v("recv_v")),
                ),
            ),
            # a cast (the receiver is `globalThis`): the argument when the interface's prototype is on its prototype
            # chain (`Object.prototype.isPrototypeOf`, what `instanceof` tests), else null; a borrow cast: that test
            e.if_only(
                variant_is(e, e.v("kind"), "cast"),
                e.mb.set(
                    e.fld(e.v("r_opt"), "v"),
                    e.opt_some(
                        e.mb.types_cve(),
                        staged_in(
                            e,
                            e.if_else(
                                _any_cast(e, is_proto(), _T(e, "bool")),
                                e.call(e.fld(graft(e, e.v("args_v")), "at"), e.mb.as_(e.n(0), _T(e, "number"))),
                                _nullish(e, "null"),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, e.v("kind"), "cast_ref"),
                e.mb.set(e.fld(e.v("r_opt"), "v"), e.opt_some(e.mb.types_cve(), staged_in(e, is_proto()))),
            ),
            e.match_of(
                e.fld(e.v("r_opt"), "v"),
                "r",
                None,
                p("none", ret_m(e, ok_cve(e, cv_no(e, _codes(e))))),
                p(
                    "some",
                    e.seq(
                        _emit(e, e.v("r")),
                        e.let("r_v", _val(e, e.v("r"))),
                        *_finish(e, S("ret_kind"), S("ret_out"), e.v("r_v")),
                    ),
                ),
            ),
        ],
    )


def _cb_hook_gen(e, x):
    """`wjcbhook`: the body of a callback hook from its three parameters, the owned callback's `(call, object,
    destroy)` triple: the trampoline (`tramp`, a generated function) and the wasm function at the call's table index
    to `h_new_cb`, which binds the trampoline to the function and a cell holding the object pointer and makes the
    bound function a new handle owning the closure (its release marks the cell released, then calls the destroy on
    the object)."""
    callable_type(
        e,
        x,
        "wjcbhook",
        e.cat(e.s("webidl-js callback hook "), tm.in_(e, "name")),
        [
            p("rt", _rt_t(e)),
            p("tramp", e.mb.eval_value()),
            p("table_t", ty(e)),
            p("name", tm.str_(e)),
        ],
        lambda other: e.eq(tm.in_(e, "name"), tm.acc(e, xx(e), other, "wjcbhook_m", "name")),
        "wjebinding",
        [
            *_gen_lets(e),
            # the parameters are all taken before any failure leaves: the errors of all of them are the hook's
            e.let("a0_p", e.call_m(e.v("els"), "get", tm.index_key(e, e.fld(e.v("pi"), "v")))),
            e.incr(e.fld(e.v("pi"), "v")),
            e.let("a1_p", e.call_m(e.v("els"), "get", tm.index_key(e, e.fld(e.v("pi"), "v")))),
            e.incr(e.fld(e.v("pi"), "v")),
            e.let("a2_p", e.call_m(e.v("els"), "get", tm.index_key(e, e.fld(e.v("pi"), "v")))),
            e.incr(e.fld(e.v("pi"), "v")),
            *tm.deferred_m(e, tm.cve_t(e), ("a0", e.v("a0_p")), ("a1", e.v("a1_p")), ("a2", e.v("a2_p")), c="__cbh"),
            e.let(
                "cb",
                staged_in(
                    e,
                    e.call(
                        _R(e, "h_new_cb"),
                        e.tup(
                            _as_any(e, e.lower(tm.in_(e, "tramp"))),
                            _as_any(
                                e,
                                e.call(
                                    e.fld(
                                        _any_cast(
                                            e,
                                            _as_any(e, _R(e, "table")),
                                            e.lower(tm.in_(e, "table_t")),
                                        ),
                                        "get",
                                    ),
                                    graft(e, e.v("a0")),
                                ),
                            ),
                            graft(e, e.v("a2")),
                            graft(e, e.v("a1")),
                        ),
                    ),
                ),
            ),
            _emit(e, e.v("cb")),
            ret_m(e, ok_cve(e, cv_of(e, _codes(e), cve_value(e, e.v("cb"))))),
        ],
    )


def _tramp_gen(e, x):
    """`wjtramp`: the body of a callback trampoline from its parameters, the wasm function `f`, the callback's cell
    (`obj`: its object pointer, read by `cb_obj`, which throws a JS Error once the handle is released) and the
    callback's JS arguments: each argument converted to what the wasm function takes (a handle or a string
    as a new handle, a bool as 0/1, a number as a bigint; an optional or nullable one as its presence flag then the
    value or its zero), the function applied (`Reflect.apply`, its result an `any`), the result converted back
    (`cb_ret`: nothing, a bool, a number from the bigint, the number)."""
    sig = tm.in_(e, "sig")

    def S(field):
        return e.call_m(sig, field, e.tup())

    def zero(ck):
        return e.if_else(
            e.lower(variant_is(e, ck, "i64", "u64")),
            _as_any(e, e.mb.as_(e.n(0), _T(e, "bigint"))),
            _as_any(e, e.mb.as_(e.n(0), _T(e, "number"))),
        )

    def conv(ck, v):
        """The JS value `v` (its own type) as what the wasm function takes, an `any` (a handle the signature types
        as an interface checked to be one first: `cb_arg`, `iface` the argument's interface or "")."""
        return e.if_else(
            e.lower(variant_is(e, ck, "handle", "str")),
            _as_any(
                e,
                e.call(
                    _R(e, "h_new"),
                    e.if_else(
                        e.lower(e.not_(e.eq(e.v("iface"), e.s("")))),
                        e.call(_R(e, "cb_arg"), e.tup(_as_any(e, v), _lit(e, e.v("iface")))),
                        _as_any(e, v),
                    ),
                ),
            ),
            e.if_else(
                e.lower(variant_is(e, ck, "bool")),
                _as_any(
                    e,
                    e.if_else(
                        v,
                        e.mb.as_(e.n(1), _T(e, "number")),
                        e.mb.as_(e.n(0), _T(e, "number")),
                    ),
                ),
                e.if_else(
                    e.lower(variant_is(e, ck, "i64", "u64")),
                    _as_any(e, e.call(e.fld(v, "trunc"), _T(e, "bigint"))),
                    _as_any(e, v),
                ),
            ),
        )

    callable_type(
        e,
        x,
        "wjtramp",
        e.cat(e.s("webidl-js callback trampoline "), tm.in_(e, "name")),
        [
            p("sig", e.fld(e.v("webidl"), "isig_t")),
            p("rt", _rt_t(e)),
            p("name", tm.str_(e)),
        ],
        lambda other: e.eq(tm.in_(e, "name"), tm.acc(e, xx(e), other, "wjtramp_m", "name")),
        "wjebinding",
        [
            *_gen_lets(e),
            *_take(e, "f", tm.fail_ret(e)),
            *_take(e, "obj", tm.fail_ret(e)),
            e.let("items", e.list_new(e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            # the object pointer out of the callback's cell (`cb_obj` panics once the handle is released)
            push(
                e,
                e.v("items"),
                ok_cve(e, staged_in(e, _as_any(e, e.call(_R(e, "cb_obj"), graft(e, e.v("obj")))))),
            ),
            e.foreach(
                S("cb_args"),
                "cp",
                e.seq(
                    e.let("ck", e.call_m(e.v("cp"), "kind", e.tup())),
                    e.let("optional", e.call_m(e.v("cp"), "optional", e.tup())),
                    e.let("nullable", e.call_m(e.v("cp"), "nullable", e.tup())),
                    e.let("absent_able", or_b(e, e.v("optional"), e.v("nullable"))),
                    e.let(
                        "iface",
                        e.match_of(
                            e.call_m(e.v("cp"), "iface", e.tup()),
                            "__i",
                            None,
                            p("some", e.v("__i")),
                            p("none", e.dstr("")),
                        ),
                    ),
                    *_take(e, "c", tm.fail_ret(e)),
                    # the presence flags: by the nullish member the value holds
                    e.if_only(
                        e.v("optional"),
                        push(
                            e,
                            e.v("items"),
                            ok_cve(
                                e,
                                staged_in(
                                    e,
                                    e.match_of(
                                        graft(e, e.v("c")),
                                        "v",
                                        _as_any(e, e.mb.as_(e.n(1), _T(e, "number"))),
                                        p(
                                            "u",
                                            _as_any(e, e.mb.as_(e.n(0), _T(e, "number"))),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.v("nullable"),
                        push(
                            e,
                            e.v("items"),
                            ok_cve(
                                e,
                                staged_in(
                                    e,
                                    e.match_of(
                                        graft(e, e.v("c")),
                                        "v",
                                        _as_any(e, e.mb.as_(e.n(1), _T(e, "number"))),
                                        p(
                                            "n",
                                            _as_any(e, e.mb.as_(e.n(0), _T(e, "number"))),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    push(
                        e,
                        e.v("items"),
                        ok_cve(
                            e,
                            e.if_else(
                                e.v("absent_able"),
                                staged_in(
                                    e,
                                    e.match_of(
                                        graft(e, e.v("c")),
                                        "v",
                                        zero(e.v("ck")),
                                        p("v", conv(e.v("ck"), e.v("v"))),
                                    ),
                                ),
                                staged_in(e, conv(e.v("ck"), graft(e, e.v("c")))),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("targs", _tuple_cv(e, e.v("items"))),
            e.let(
                "r",
                staged_in(
                    e,
                    e.call(
                        _R(e, "reflect_apply"),
                        e.tup(
                            _as_any(e, graft(e, e.v("f"))),
                            _nullish(e, "undefined"),
                            e.mb.as_(
                                graft(e, e.v("targs")),
                                e.lower(e.fld(in_rt(e), "anys_t")),
                            ),
                        ),
                    ),
                ),
            ),
            _emit(e, e.v("r")),
            e.let("r_v", _val(e, e.v("r"))),
            e.let("crk", S("cb_ret")),
            e.let(
                "rx",
                e.if_else(
                    variant_is(e, e.v("crk"), "void"),
                    e.opt_none(e.mb.types_cve()),
                    e.opt_some(
                        e.mb.types_cve(),
                        e.if_else(
                            variant_is(e, e.v("crk"), "bool"),
                            staged_in(
                                e,
                                e.mb.operator_ne(
                                    _any_cast(e, graft(e, e.v("r_v")), _T(e, "number")),
                                    e.n(0),
                                ),
                            ),
                            e.if_else(
                                variant_is(e, e.v("crk"), "i64", "u64"),
                                staged_in(
                                    e,
                                    e.call(
                                        e.fld(
                                            _any_cast(e, graft(e, e.v("r_v")), _T(e, "bigint")),
                                            "to_float",
                                        ),
                                        _T(e, "number"),
                                    ),
                                ),
                                staged_in(
                                    e,
                                    _any_cast(e, graft(e, e.v("r_v")), _T(e, "number")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    e.match_of(
                        e.v("rx"),
                        "rxv",
                        None,
                        p("none", cv_no(e, _codes(e))),
                        p(
                            "some",
                            _block(
                                e,
                                [_emit(e, e.v("rxv"))],
                                cv_of(e, _codes(e), cve_value(e, e.v("rxv"))),
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )


# ---- `define` -----------------------------------------------------------------------------------------------------


def _js_types(e, kind, side):
    """The js type an abi kind is at the wasm boundary (`side` "wasm": a wasm parameter or result as the js engine
    passes it: numbers, bigints for 64-bit integers) or in JS (`side` "js": what a callback receives or returns: a
    handle or string as `any`, a bool, a bigint, a number). A host expression over the kind value `kind`.
    """
    big = variant_is(e, kind, "i64", "u64")

    def T(name):
        return e.mb.as_(e.v(name + "_t"), ty(e))

    if side == "wasm":
        return e.if_else(
            variant_is(e, kind, "void"),
            T("void"),
            e.if_else(big, T("bigint"), T("number")),
        )
    return e.if_else(
        variant_is(e, kind, "void"),
        T("void"),
        e.if_else(
            variant_is(e, kind, "handle", "str"),
            T("any"),
            e.if_else(
                variant_is(e, kind, "bool"),
                T("bool"),
                e.if_else(big, T("bigint"), T("number")),
            ),
        ),
    )


def _absent_able_t(e, base, optional, nullable):
    """The JS type of a callback argument that may be absent: a union of its type with `undefined` (optional) and
    `null` (nullable); the members are named `v`, `u`, `n` (the trampoline matches on them).
    """

    def union(*pairs):
        return jsc(
            e,
            "h_union",
            e.p(
                "variants",
                e.list_new(
                    e.rec(e.p("key", e.mb.types_constkey()), e.p("ty", ty(e))),
                    *[e.rec(e.p("key", e.mb.as_(e.s(k), e.mb.types_constkey())), e.p("ty", v)) for k, v in pairs],
                ),
            ),
        )

    u, n = ("u", e.v("undefined_t")), ("n", e.v("null_t"))
    return e.if_else(
        and_b(e, optional, nullable),
        union(("v", base), u, n),
        e.if_else(
            optional,
            union(("v", base), u),
            e.if_else(nullable, union(("v", base), n), e.mb.as_(base, ty(e))),
        ),
    )


def _hook_params(e):
    """Host statements binding `params` (names) and `ptys` (wasm-side js types) of a member hook's parameters: the
    receiver's handle, then per argument its presence flags and the value (a string or buffer: pointer and
    length)."""
    return [
        e.let("params", e.list_new(e.mb.types_string())),
        e.let("ptys", e.list_new(ty(e))),
        e.if_only(
            _sig(e, "self"),
            e.seq(
                e.push(e.v("params"), e.dstr("self")),
                e.push(e.v("ptys"), e.v("number_t")),
            ),
        ),
        e.let("i", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            _sig(e, "args"),
            "ap",
            e.seq(
                e.let("n", tm.to_str(e, e.fld(e.v("i"), "v"))),
                e.incr(e.fld(e.v("i"), "v")),
                e.let("ak", e.call_m(e.v("ap"), "kind", e.tup())),
                *[
                    e.if_only(
                        e.call_m(e.v("ap"), flag, e.tup()),
                        e.seq(
                            e.push(e.v("params"), e.cat(e.s(prefix), e.v("n"))),
                            e.push(e.v("ptys"), e.v("number_t")),
                        ),
                    )
                    for flag, prefix in [("optional", "o"), ("nullable", "n")]
                ],
                e.if_else(
                    variant_is(e, e.v("ak"), "str", "buf"),
                    e.seq(
                        e.push(e.v("params"), e.cat(e.s("a"), e.v("n"), e.s("p"))),
                        e.push(e.v("ptys"), e.v("number_t")),
                        e.push(e.v("params"), e.cat(e.s("a"), e.v("n"), e.s("l"))),
                        e.push(e.v("ptys"), e.v("number_t")),
                    ),
                    e.seq(
                        e.push(e.v("params"), e.cat(e.s("a"), e.v("n"))),
                        e.push(e.v("ptys"), _js_types(e, e.v("ak"), "wasm")),
                    ),
                ),
            ),
        ),
    ]


def _hook_ret_t(e):
    """Host statements binding `ret_t`, the hook's return type: the wasm-side type of the result kind, in a pair
    array (the tag, then the value) for a nullable result."""
    rk = _sig(e, "ret_kind")
    return [
        e.let("rbase", _js_types(e, rk, "wasm")),
        e.let(
            "ret_t",
            e.if_else(
                _sig(e, "ret_out"),
                e.if_else(
                    variant_is(e, rk, "i64", "u64"),
                    e.mb.as_(
                        jsc(
                            e,
                            "array",
                            e.p(
                                "elem",
                                jsc(
                                    e,
                                    "union",
                                    e.p("n", e.v("number_t")),
                                    e.p("b", e.v("bigint_t")),
                                ),
                            ),
                        ),
                        ty(e),
                    ),
                    e.mb.as_(jsc(e, "array", e.p("elem", e.v("number_t"))), ty(e)),
                ),
                e.if_else(
                    variant_is(e, rk, "handle", "str", "bool"),
                    e.mb.as_(e.v("number_t"), ty(e)),
                    e.v("rbase"),
                ),
            ),
        ),
    ]


def _gen_fn(e, name, params, ty_, gen_obj):
    """A generated function in the module `m`: `gen_obj` (a generator type object) called with the parameters."""
    return jsc(
        e,
        "gen_fn",
        e.p("mod", e.v("m")),
        e.p("name", name),
        e.p("params", params),
        e.p("ty", ty_),
        e.p("loc", _some_loc(e)),
        e.p("gen", e.call(e.eval_builtin("value_empty"), e.mb.as_(gen_obj, ty(e)))),
    )


def _define(e):
    """The host statements of `define({mod, name, rt})`."""
    define = []
    define.append(e.let("m", e.fld(e.v("arg"), "mod")))
    for name in [
        "any",
        "number",
        "bigint",
        "bool",
        "string",
        "void",
        "null",
        "undefined",
    ]:
        define.append(e.let(name + "_t", _jt(e, name)))
    number, string = e.v("number_t"), e.v("string_t")
    throws = string
    throws_o = e.opt_some(ty(e), string)
    # `release` is not a spec member: it frees the handle table slot.
    define.append(
        e.if_only(
            e.eq(e.fld(e.v("arg"), "name"), e.s("release")),
            ret_m(
                e,
                _func(
                    e,
                    "wi_release",
                    ["h"],
                    _fn_t(e, [number], e.v("void_t"), throws),
                    e.call(e.lower(_rt(e, "h_free")), e.v("h")),
                ),
            ),
        )
    )
    for name, params, ptys, ret, body_ in _intrinsic_defs(e):
        define.append(
            e.if_only(
                e.eq(e.fld(e.v("arg"), "name"), e.s(name)),
                ret_m(
                    e,
                    _func(e, "wi_" + name, params, _fn_t(e, ptys, ret, throws), body_),
                ),
            )
        )
    define.append(
        e.let(
            "sig",
            e.call(
                e.lower(e.fld(e.v("webidl"), "sig_name")),
                e.rec(
                    e.p("table", e.lower(e.fld(e.v("webidl"), "spec"))),
                    e.p("name", e.fld(e.v("arg"), "name")),
                ),
            ),
        )
    )
    define.append(e.if_only(e.not_(_sig(e, "ok")), e.mb.panic(e.cat(e.s("webidl-js: "), _sig(e, "err")))))
    define.append(e.let("kind", _sig(e, "kind")))
    define.append(e.let("fname", e.cat(e.s("wi_"), e.fld(e.v("arg"), "name"))))
    # A callback hook: the trampoline over the callback's signature (the wasm function and the callback's cell
    # first), the table's `get` typed with the wasm function's type, then the hook over the triple.
    cb = []
    cb.append(e.let("cparams", e.list_new(e.mb.types_string(), e.s("f"), e.s("obj"))))
    cb.append(e.let("ctys", e.list_new(ty(e))))
    cb.append(e.let("wtys", e.list_new(ty(e), number)))
    cb.append(e.let("jtys", e.list_new(ty(e))))
    cb.append(e.let("ci", e.rec(e.p("v", e.int_of(0)))))
    cb.append(
        e.foreach(
            _sig(e, "cb_args"),
            "cp",
            e.seq(
                e.let("ck", e.call_m(e.v("cp"), "kind", e.tup())),
                e.let("optional", e.call_m(e.v("cp"), "optional", e.tup())),
                e.let("nullable", e.call_m(e.v("cp"), "nullable", e.tup())),
                e.if_only(
                    variant_is(e, e.v("ck"), "buf"),
                    e.mb.panic(
                        e.cat(
                            e.s("webidl-js: buffer callback arguments are not supported: "),
                            e.fld(e.v("arg"), "name"),
                        )
                    ),
                ),
                e.push(e.v("cparams"), e.cat(e.s("c"), tm.to_str(e, e.fld(e.v("ci"), "v")))),
                e.incr(e.fld(e.v("ci"), "v")),
                *[e.if_only(e.v(flag), e.push(e.v("wtys"), number)) for flag in ["optional", "nullable"]],
                e.push(e.v("wtys"), _js_types(e, e.v("ck"), "wasm")),
                e.let("jt", _js_types(e, e.v("ck"), "js")),
                e.push(
                    e.v("jtys"),
                    _absent_able_t(e, e.v("jt"), e.v("optional"), e.v("nullable")),
                ),
            ),
        )
    )
    cb.append(e.let("crk", _sig(e, "cb_ret")))
    cb.append(
        e.if_only(
            variant_is(e, e.v("crk"), "handle", "str", "buf"),
            e.mb.panic(
                e.cat(
                    e.s("webidl-js: callback result kind is not supported: "),
                    e.fld(e.v("arg"), "name"),
                )
            ),
        )
    )
    cb.append(
        e.let(
            "cbfn_t",
            _hfn_t(e, e.v("wtys"), _js_types(e, e.v("crk"), "wasm"), e.opt_none(ty(e))),
        )
    )
    cb.append(
        e.let(
            "cb_ret_t",
            e.if_else(
                variant_is(e, e.v("crk"), "i64", "u64"),
                e.mb.as_(number, ty(e)),
                _js_types(e, e.v("crk"), "js"),
            ),
        )
    )
    cb.append(e.let("cb_t", _hfn_t(e, e.v("jtys"), e.v("cb_ret_t"), e.opt_none(ty(e)))))
    cb.append(e.let("ttys", e.list_new(ty(e), e.v("cbfn_t"), e.fld(e.fld(e.v("arg"), "rt"), "numbers_t"))))
    cb.append(e.foreach(e.v("jtys"), "jt", e.push(e.v("ttys"), e.v("jt"))))
    # the trampoline throws a TypeError for an argument that is not its interface (`cb_arg`)
    cb.append(
        e.let(
            "tramp_t",
            _hfn_t(e, e.v("ttys"), e.v("cb_ret_t"), e.opt_some(ty(e), e.fld(e.fld(e.v("arg"), "rt"), "typeerror_t"))),
        )
    )
    cb.append(
        e.let(
            "tramp",
            _gen_fn(
                e,
                e.cat(e.s("cb_"), e.fld(e.v("arg"), "name")),
                e.v("cparams"),
                e.v("tramp_t"),
                tm.mk(
                    e,
                    "wjtramp",
                    e.p("sig", e.v("sig")),
                    e.p("rt", e.fld(e.v("arg"), "rt")),
                    e.p("name", e.fld(e.v("arg"), "name")),
                ),
            ),
        )
    )
    # the table viewed with `get` typed by this hook's function type: an object type of its own (object types are
    # identified by their name: one per hook)
    cb.append(
        e.let(
            "table_t",
            jsc(
                e,
                "h_object",
                e.p("name", e.cat(e.s("WebAssembly.Table/"), e.fld(e.v("arg"), "name"))),
            ),
        )
    )
    cb.append(
        _members(
            e,
            e.v("table_t"),
            [],
            [
                (
                    "get",
                    _hfn_t(e, e.list_new(ty(e), number), e.v("cbfn_t"), e.opt_none(ty(e))),
                )
            ],
        )
    )
    cb.append(
        ret_m(
            e,
            _gen_fn(
                e,
                e.v("fname"),
                e.list_new(e.mb.types_string(), e.s("a0"), e.s("a1"), e.s("a2")),
                _fn_t(e, [number, number, number], number, throws),
                tm.mk(
                    e,
                    "wjcbhook",
                    e.p("rt", e.fld(e.v("arg"), "rt")),
                    e.p("tramp", e.v("tramp")),
                    e.p("table_t", e.v("table_t")),
                    e.p("name", e.fld(e.v("arg"), "name")),
                ),
            ),
        )
    )
    define.append(e.if_only(variant_is(e, e.v("kind"), "callback"), e.seq(*cb)))
    # A member hook.
    define += _hook_params(e)
    define += _hook_ret_t(e)
    define.append(
        e.ret(
            _gen_fn(
                e,
                e.v("fname"),
                e.v("params"),
                _hfn_t(e, e.v("ptys"), e.v("ret_t"), throws_o),
                tm.mk(
                    e,
                    "wjhook",
                    e.p("sig", e.v("sig")),
                    e.p("rt", e.fld(e.v("arg"), "rt")),
                    e.p("ret_t", e.v("ret_t")),
                    e.p("name", e.fld(e.v("arg"), "name")),
                ),
            )
        )
    )
    return define


def module(e):
    top = []
    top.append(e.let("js", e.import_local("js", "js-es2020.atz")))
    top.append(e.let("webidl", e.import_local("webidl", "webidl.atz")))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("errs", e.import_local("errs", errs.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    def_empty_binding(e, top, "wjebinding", "webidl-js generator binding")
    _hook_gen(e, top)
    _cb_hook_gen(e, top)
    _tramp_gen(e, top)

    top.append(e.let("runtime_b", e.def_func(e.v("d"), "runtime")))
    top.append(
        e.func_impl(
            e.v("runtime_b"),
            e.rec(e.p("mod", e.fld(e.v("js"), "mod_t"))),
            e.option_type_some(_rt_t(e)),
            # a definition function: its statements' compile errors are thrown to the module's top level
            e.mb.opt_some_type(tm.errs_t(e)),
            e.stage(e.mb.seq(_runtime(e))),
        )
    )
    top.append(e.let("define_b", e.def_func(e.v("d"), "define")))
    top.append(
        e.func_impl(
            e.v("define_b"),
            e.rec(
                e.p("mod", e.fld(e.v("js"), "mod_t")),
                e.p("name", e.mb.types_string()),
                e.p("rt", _rt_t(e)),
            ),
            e.option_type_some(e.mb.eval_value()),
            # a definition function: the member functions it compiles throw their compile errors to module code
            e.mb.opt_some_type(tm.errs_t(e)),
            e.stage(body(e, *_define(e))),
        )
    )
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                e.p("runtime", e.fld(e.v("runtime_b"), "func")),
                e.p("define", e.fld(e.v("define_b"), "func")),
                e.p("rt_t", _rt_t(e)),
            )
        )
    )
    return top
