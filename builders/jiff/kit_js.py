"""jiff-js.atz: the jiff port on the js target. Every int is a `bigint`, js's exact integer (its `/` truncates, as
Rust's does; `wrap` between ints is the identity); the bool is js's. A struct is a `js.record` (declared, then given
its fields; a record literal converts to it), a union a `js.tagged` with a `js.variant` constructor per variant (one
without a payload takes `undefined`).

Exports, by the spec's names (spec.py): every function (a function dependency, declared then
implemented, taking its parameters as a tuple, one as itself; a fallible one returns its result union), every
struct's type, every enum (`{type, <variant>...}`, payload-less variants), `e` and the result unions `r_<ty>`
(`{type, <variant>...}`)."""

from ..eco_mb import p
from . import core, kit, spec

FILE = "jiff-js.atz"

# A bigint is unbounded: it is the i128 too (spec.REPRS).
REPR = "native"


def _js(e, name):
    return e.fld(e.v("js"), name)


def prim_name(prim):
    """js's type of an abstract prim: its bool, `number` for the float, `bigint` for every int."""
    return {"bool": "bool", "f64": "number"}.get(prim, "bigint")


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, e, f):
        self.e = e
        self.f = f

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def prim(self, prim):
        return self.e.lower(_js(self.e, prim_name(prim)))

    def struct(self, name):
        return self._lo("s_" + name)

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self._lo("ut_n_" + name)

    def option(self, ty):
        return self._lo("u_o_" + ty)

    def option_type(self, ty):
        return self._lo("ut_o_" + ty)

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.e.v(name)

    def core(self):
        return self._lo("jiff")


class TopBody:
    def __init__(self, e):
        self.e = e

    def prim(self, prim):
        return _js(self.e, prim_name(prim))

    def struct(self, name):
        return self.e.v("s_" + name)

    def enum_type(self, name):
        return self.e.v("ut_n_" + name)

    def option_type(self, ty):
        return self.e.v("ut_o_" + ty)


def _fn_t(e, params, ret):
    return e.call(_js(e, "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def _union(e, x, tb, name, variants):
    """The js.tagged union `name`: `ut_<name>` its type, `u_<name>` its op value."""
    payloads = []
    for variant, payload in variants:
        if payload is None:
            ty = _js(e, "undefined")
        elif payload == "e":
            ty = e.v("ut_e")
        else:
            ty = kit.ty_of(tb, payload)
        payloads.append(p(variant, ty))
    x.append(e.let("ut_" + name, e.call(_js(e, "tagged"), e.rec(*payloads))))
    ctors = [
        p(variant, e.call(_js(e, "variant"), e.rec(p("ty", e.v("ut_" + name)), p("key", e.s(variant)))))
        for variant, _ in variants
    ]
    x.append(e.let("u_" + name, e.rec(p("type", e.v("ut_" + name)), *ctors)))


def module(e):
    tb = TopBody(e)
    x = [e.let("jiff", e.import_local("jiff", core.FILE)), e.let("js", e.import_local("js", "js-es2020.atz"))]
    for s in spec.structs_for(REPR):
        x.append(e.let("s_" + s.name, e.call(_js(e, "record_declare"), e.rec(p("name", e.s("Jiff_" + s.name))))))
    for name, variants in kit.enums():
        _union(e, x, tb, name, variants)
    # an option is the js.tagged union of `some` and `none`
    for ty in spec.OPTIONS:
        _union(e, x, tb, "o_" + ty, [("some", ty), ("none", None)])
    for s in spec.structs_for(REPR):
        fields = e.rec(*[p(n, kit.ty_of(tb, ty)) for n, ty in s.fields])
        x.append(e.call(_js(e, "record_impl"), e.rec(p("rec", e.v("s_" + s.name)), p("fields", fields))))
    for name, variants in kit.unions():
        _union(e, x, tb, name, variants)
    for f in spec.FNS:
        ret = e.v("ut_" + spec.result_name(f.ret)) if f.fallible else kit.ty_of(tb, f.ret)
        x.append(
            e.let(
                "fn_" + f.name,
                e.call(
                    _js(e, "func_declare"),
                    e.rec(
                        p("name", e.s("jiff_" + f.name)),
                        p("params", e.tup(*[e.s(n) for n, _ in f.params])),
                        p("ty", _fn_t(e, [kit.ty_of(tb, ty) for _, ty in f.params], ret)),
                    ),
                ),
            )
        )
    for f in spec.FNS:
        code = e.seq(e.ret(kit.core_call(e, Body(e, f), f, REPR)))
        x.append(
            e.let(
                "fn_" + f.name,
                e.call(_js(e, "func_impl"), e.rec(p("dep", e.v("fn_" + f.name)), p("body", e.stage(code)))),
            )
        )
    exports = [e.p(f.name, e.v("fn_" + f.name)) for f in spec.FNS]
    exports += [p(s.name, e.v("s_" + s.name)) for s in spec.structs_for(REPR)]
    exports += [p(n.name, e.v("u_n_" + n.name)) for n in spec.ENUMS]
    exports += [p(name, e.v("u_" + name)) for name, _ in kit.unions()]
    exports += [p("o_" + ty, e.v("u_o_" + ty)) for ty in spec.OPTIONS]
    x.append(e.ret(e.rec(*exports)))
    return x
