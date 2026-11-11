"""jiff-dynamic.atz: the jiff port on the dynamic target (the one `builtins.define` builds for), so datetimes are
computed on the host at compile time.

Exports, by the spec's names (spec.py):
- every function, taking its one parameter as itself and more as a tuple
  (`date_new((2024 as short, 2 as byte, 29 as byte))`); a fallible one returns its result union;
- every struct's type (`date`, ...), a declared record: a record literal cast to it constructs one;
- every enum (`weekday`, ...): `{type, <variant>...}`, a union of payload-less variants (a constructor takes `()`);
- `e`, the error union, and `r_<ty>`, the result unions: `{type, <variant>...}`, the type and a constructor per
  variant (`ok`, `err` for a result).

The abstract prims are `byte short int long` (i8 to i64), `double` (f64) and `bool`; an i128 is the struct
`i128_limbs` (two i64 limbs: the JVM has no 128-bit integer)."""

from . import core, kit, spec

FILE = "jiff-dynamic.atz"

# The JVM has no 128-bit integer: i128 is two i64 limbs (spec.REPRS).
REPR = "limbs"
I128_LIMBS = "i128_limbs"

PRIMS = {"i8": "byte", "i16": "short", "i32": "int", "i64": "long", "f64": "double"}


class Body:
    """Op values in a function body (one stage below the module's top, where the definitions are bound)."""

    def __init__(self, e, params):
        self.e = e
        self.params = params

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def prim(self, prim):
        if prim == "bool":
            return self.e.mb.types_bool()
        if prim == "i128":
            return self.struct(I128_LIMBS)
        return self.e.mb.builtin("types", PRIMS[prim])

    def struct(self, name):
        return self.e.lower(self.e.fld(self.e.v("rb_" + name), "type"))

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self.e.lower(self.e.fld(self.e.v("ub_n_" + name), "type"))

    def option(self, ty):
        """`types.option` of `ty`, made where it's used (an option type doesn't leave the block making it)."""
        return self.e.call(self.e.mb.types_option(), kit.ty_of(self, ty))

    def option_type(self, ty):
        return self.option(ty)

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.params[name]

    def core(self):
        return self._lo("jiff")


class TopBody(Body):
    """Types at the module's top."""

    def __init__(self, e):
        super().__init__(e, {})

    def struct(self, name):
        return self.e.fld(self.e.v("rb_" + name), "type")

    def enum_type(self, name):
        return self.e.fld(self.e.v("ub_n_" + name), "type")

    def option_type(self, ty):
        return self.e.call(self.e.mb.types_option(), kit.ty_of(self, ty))


def _payload(e, top, payload):
    if payload is None:
        return e.tup()
    if payload == "e":
        return e.fld(e.v("ub_e"), "type")
    return kit.ty_of(top, payload)


def _union(e, x, top, name, variants):
    """The union `name` of the definition set: `ub_<name>` its builder, `u_<name>` its op value."""
    x.append(e.let("ub_" + name, e.call_m0(e.v("d"), "union")))
    for variant, payload in variants:
        x.append(
            e.let(
                "uv_" + name + "_" + variant,
                e.call_m(
                    e.v("ub_" + name),
                    "variant",
                    e.rec(e.p("tag", e.s(variant)), e.p("type_ref", _payload(e, top, payload))),
                ),
            )
        )
    x.append(
        e.let(
            "u_" + name,
            e.rec(
                e.p("type", e.fld(e.v("ub_" + name), "type")),
                *[e.p(variant, e.v("uv_" + name + "_" + variant)) for variant, _ in variants],
            ),
        )
    )


def module(e):
    x = [e.let("jiff", e.import_local("jiff", core.FILE)), e.let("d", e.define()), e.option_type_let()]
    top = TopBody(e)
    # Every struct is declared before any is given its fields, so a struct may hold any other.
    for s in spec.structs_for(REPR):
        x.append(e.let("rb_" + s.name, e.call_m(e.v("d"), "record", e.s(s.name))))
    for name, variants in kit.enums():
        _union(e, x, top, name, variants)
    for s in spec.structs_for(REPR):
        x.append(e.call_m(e.v("rb_" + s.name), "impl", e.rec(*[e.p(n, kit.ty_of(top, ty)) for n, ty in s.fields])))
    for name, variants in kit.unions():
        _union(e, x, top, name, variants)
    for f in spec.FNS:
        x.append(e.let("fb_" + f.name, e.def_func(e.v("d"), "jiff." + f.name)))
        x.append(e.let("fn_" + f.name, e.fld(e.v("fb_" + f.name), "func")))
    for f in spec.FNS:
        types = [kit.ty_of(top, ty) for _, ty in f.params]
        if len(f.params) == 1:
            arg = types[0]
            params = {f.params[0][0]: e.v("arg")}
        else:
            arg = e.tup(*types)
            params = {name: e.mb.field(e.v("arg"), e.n(i)) for i, (name, _) in enumerate(f.params)}
        if f.fallible:
            ret = e.fld(e.v("ub_" + spec.result_name(f.ret)), "type")
        else:
            ret = kit.ty_of(top, f.ret)
        code = kit.core_call(e, Body(e, params), f, REPR)
        x.append(e.func_impl(e.v("fb_" + f.name), arg, e.mb.opt_some_type(ret), e.mb.opt_none_type(), e.stage(code)))
    x.append(e.finish(e.v("d")))
    exports = [e.p(f.name, e.v("fn_" + f.name)) for f in spec.FNS]
    exports += [e.p(s.name, e.fld(e.v("rb_" + s.name), "type")) for s in spec.structs_for(REPR)]
    exports += [e.p(n.name, e.v("u_n_" + n.name)) for n in spec.ENUMS]
    exports += [e.p(name, e.v("u_" + name)) for name, _ in kit.unions()]
    x.append(e.ret(e.rec(*exports)))
    return x
