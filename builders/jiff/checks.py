"""The statements of a jiff test root, shared by the kits' roots (roots.py): every case (cases.py) calls its function
with constant arguments and compares the result with the oracle's expected one (expected.json), reporting the
case's index (1-based) through the root's `fail` when they differ.

An expected value is a JSON value of the function's return type (an int, a float, a bool, an enum's variant name or
`{variant: payload}` for a variant carrying one, an object of a struct's fields, an option's `{"some": value}` or
`{"none": null}`);
a fallible function's is `{"ok": value}` or `{"err": [variant, payload]}` (payload null without one).

A root's body gives `prim(prim)`, `struct(name)`, `union(name)`, `fn(name)` (op values, as kit.py) and
`fail(index)` (a statement ending the run)."""

from . import core, spec

# the number of payload bindings made in the current case (`_differs`)
_N = 0


def _i128(e, body, value):
    """The i128 `value`, made by the kit's `i128_from_parts` (an i128 is opaque but to its functions)."""
    hi = value >> 64
    lo = value & (2**64 - 1)
    if lo >= 2**63:
        lo -= 2**64
    parts = e.tup(core.int_const(e, hi, lambda: body.prim("i64")), core.int_const(e, lo, lambda: body.prim("i64")))
    return e.call(body.fn("i128_from_parts"), parts)


def const(e, body, ty, value):
    """The constant `value` (a JSON value) of the type reference `ty`."""
    if ty == "i128":
        return _i128(e, body, value)
    if ty == "bool":
        return e.mb.as_(e.b(value), body.prim("bool"))
    if ty == "f64":
        return e.mb.as_(e.n(float(value)), body.prim("f64"))
    if spec.is_prim(ty):
        return core.int_const(e, value, lambda: body.prim(ty))
    if spec.is_option(ty):
        o = body.option(spec.option_inner(ty))
        if "some" in value:
            return e.call(e.fld(o, "some"), const(e, body, spec.option_inner(ty), value["some"]))
        return e.call(e.fld(o, "none"), e.tup())
    if spec.is_enum(ty):
        # a payload-less variant is its name; one with a payload `{variant: payload}`
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        payload_ty = spec.enum_named(ty).payloads[variant]
        arg = e.tup() if payload_ty is None else const(e, body, payload_ty, payload)
        return e.mb.as_(e.call(e.fld(body.union(ty), variant), arg), e.fld(body.union(ty), "type"))
    s = spec.struct_named(ty)
    return e.mb.as_(e.rec(*[e.p(n, const(e, body, fty, value[n])) for n, fty in s.fields]), body.struct(ty))


def _differs(e, body, ty, got, value):
    """A bool: the value `got()` (a thunk making an expression without effects) differs from the expected `value`."""
    global _N
    if ty == "i128":
        return e.not_(e.call(body.fn("i128_eq"), e.tup(got(), _i128(e, body, value))))
    if spec.is_prim(ty):
        return e.mb.operator_ne(got(), const(e, body, ty, value))
    if spec.is_enum(ty):
        _N += 1
        name = "__n" + str(_N)
        n = spec.enum_named(ty)
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        arms = []
        for v in n.variants:
            if v == variant and n.payloads[v] is not None:
                arms.append(e.p(v, _differs(e, body, n.payloads[v], lambda: e.v(name), payload)))
            else:
                arms.append(e.p(v, e.mb.as_(e.b(v != variant), body.prim("bool"))))
        return e.match_of(got(), name, None, *arms)
    if spec.is_option(ty):
        _N += 1
        name = "__o" + str(_N)
        if "some" in value:
            some = _differs(e, body, spec.option_inner(ty), lambda: e.v(name), value["some"])
            none = e.mb.as_(e.b(True), body.prim("bool"))
        else:
            some = e.mb.as_(e.b(True), body.prim("bool"))
            none = e.mb.as_(e.b(False), body.prim("bool"))
        return e.match_of(got(), name, None, e.p("some", some), e.p("none", none))
    s = spec.struct_named(ty)
    out = None
    for n, fty in s.fields:
        d = _differs(e, body, fty, lambda n=n: e.fld(got(), n), value[n])
        out = d if out is None else e.mb.operator_or(out, d)
    return out


def _payload_ty(variant):
    (v,) = [v for v in spec.ERROR if v.name == variant]
    return v.payload


def _check_err(e, body, index, name, want):
    """Statements checking the error local `name` against the expected `[variant, payload]`."""
    variant, payload = want
    arms = []
    for v in spec.ERROR:
        if v.name != variant:
            arms.append(e.p(v.name, body.fail(index)))
        elif v.payload is None:
            arms.append(e.p(v.name, e.seq()))
        else:
            arms.append(
                e.p(
                    v.name,
                    e.if_only(_differs(e, body, v.payload, lambda: e.v(name + "_p"), payload), body.fail(index)),
                )
            )
    return e.match_of(e.v(name), name + "_p", None, *arms)


def case_stmt(e, body, index, case, expected):
    """The statement of the case `case` (index `index`), expecting the JSON value `expected`."""
    global _N
    # the payload bindings are numbered per case: a root's names depend on its cases alone
    _N = 0
    f = spec.fn_named(case.fn)
    args = [const(e, body, ty, case.args[i]) for i, (_, ty) in enumerate(f.params)]
    call = e.call(body.fn(f.name), args[0] if len(args) == 1 else e.tup(*args))
    name = "c" + str(index)
    if not f.fallible:
        return e.seq(
            e.let(name, call),
            e.if_only(_differs(e, body, f.ret, lambda: e.v(name), expected), body.fail(index)),
        )
    if "ok" in expected:
        ok = e.if_only(_differs(e, body, f.ret, lambda: e.v(name + "_v"), expected["ok"]), body.fail(index))
        err = body.fail(index)
    else:
        ok = body.fail(index)
        err = _check_err(e, body, index, name + "_v", expected["err"])
    return e.match_of(call, name + "_v", None, e.p("ok", ok), e.p("err", err))
