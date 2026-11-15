"""The statements of a jiff test root, shared by the kits' roots (roots.py): every case (cases.py) calls its function
with constant arguments and compares the result with the oracle's expected one (expected.json), reporting the
case's index (1-based) through the root's `fail` when they differ.

An expected value is a JSON value of the function's return type (an int, a float, a bool, an enum's variant name or
`{variant: payload}` for a variant carrying one, an object of a struct's fields, an option's `{"some": value}` or
`{"none": null}`);
a fallible function's is `{"ok": value}` or `{"err": [variant, payload]}` (payload null without one).

A text (spec.KIT_TYPES) is a JSON string: the root's `string(value)` is the target's string of it (what a kit's
exported function takes, and a printer's returns), `text(value)` the kit's `text` of it (what a struct holds and a
function returns) and `text_out(x)` the kit's `text_to_string` of a kit `text` (the result union of the target's
string, or the error `text_invalid_utf8`); texts compare by the kit's `text_eq` (a text not UTF-8 differs). A
printer's case has no argument for its sink: the root's `sink()` is the target's buffer argument (None where the
exported form has no sink parameter) and the expected value is the printed text.

A list (dynamic-only: spec.list_) is a JSON array (the root's `list_type(ty)` makes its type); a `bytes` value is a
fixture's name (spec.FIXTURES), compared with tz.py's `bytes_eq`.

A root's body gives `prim(prim)`, `struct(name)`, `union(name)`, `fn(name)` (op values, as kit.py),
`fail(index)` (a statement ending the run) and the text forms above."""

import itertools

from . import core, spec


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
    if ty == "text":
        return body.text(value)
    if ty == "bytes":
        # a fixture's name (spec.FIXTURES): the root binds each fixture it uses once
        return body.fixture(value)
    if ty == "tzdb":
        # the bundled database (tzdb.py), the only one: the kit's `tzdb_bundled`
        return body.tzdb()
    if ty == "bool":
        return e.mb.as_(e.b(value), body.prim("bool"))
    if ty == "f64":
        return e.mb.as_(e.n(float(value)), body.prim("f64"))
    if spec.is_prim(ty):
        return core.int_const(e, value, lambda: body.prim(ty))
    if spec.is_list(ty):
        inner = spec.list_inner(ty)
        elems = [const(e, body, inner, v) for v in value]
        return e.call_m(body.list_type(inner), "new", e.tup(*elems))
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


def _differs(e, body, numbers, ty, got, value, public=False):
    """A bool: the value `got()` (a thunk making an expression without effects) differs from the expected `value`
    (`public`: a text is the target's string, a printer's result, else the kit's `text`). `numbers`
    numbers the payload bindings made (the case's: a root's names depend on its cases alone)."""
    if ty == "text":
        if public:
            return e.not_(e.call(body.fn("text_eq"), e.tup(got(), body.string(value))))
        name = "__t" + str(next(numbers))
        same = e.not_(e.call(body.fn("text_eq"), e.tup(e.v(name), body.string(value))))
        return e.match_of(
            body.text_out(got()), name, None, e.p("ok", same), e.p("err", e.mb.as_(e.b(True), body.prim("bool")))
        )
    if ty == "i128":
        return e.not_(e.call(body.fn("i128_eq"), e.tup(got(), _i128(e, body, value))))
    if ty == "bytes":
        # a fixture's name (`const`): the same bytes (tz.py's `bytes_eq`)
        return e.not_(e.call(body.fn("bytes_eq"), e.tup(got(), body.fixture(value))))
    if spec.is_list(ty):
        # the length first: an element is read only from a list long enough
        inner = spec.list_inner(ty)
        n = e.mb.operator_ne(e.call_m(e.fld(got(), "len"), "wrap", body.prim("i64")), const(e, body, "i64", len(value)))
        out = e.mb.as_(e.b(False), body.prim("bool"))
        for i in reversed(range(len(value))):
            d = _differs(
                e, body, numbers, inner, lambda i=i: e.call_m(got(), "get", const(e, body, "i32", i)), value[i]
            )
            out = e.if_else(d, e.mb.as_(e.b(True), body.prim("bool")), out)
        return e.if_else(n, e.mb.as_(e.b(True), body.prim("bool")), out)
    if spec.is_prim(ty):
        return e.mb.operator_ne(got(), const(e, body, ty, value))
    if spec.is_enum(ty):
        name = "__n" + str(next(numbers))
        n = spec.enum_named(ty)
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        if n.payloads[variant] is not None:
            arm = _differs(e, body, numbers, n.payloads[variant], lambda: e.v(name), payload)
        else:
            arm = e.mb.as_(e.b(False), body.prim("bool"))
        # every other variant differs: the fallback
        return e.match_of(got(), name, e.mb.as_(e.b(True), body.prim("bool")), e.p(variant, arm))
    if spec.is_option(ty):
        name = "__o" + str(next(numbers))
        if "some" in value:
            some = _differs(e, body, numbers, spec.option_inner(ty), lambda: e.v(name), value["some"])
            none = e.mb.as_(e.b(True), body.prim("bool"))
        else:
            some = e.mb.as_(e.b(True), body.prim("bool"))
            none = e.mb.as_(e.b(False), body.prim("bool"))
        return e.match_of(got(), name, None, e.p("some", some), e.p("none", none))
    s = spec.struct_named(ty)
    out = None
    for n, fty in s.fields:
        d = _differs(e, body, numbers, fty, lambda n=n: e.fld(got(), n), value[n])
        out = d if out is None else e.mb.operator_or(out, d)
    return out


def _check_err(e, body, numbers, index, name, want):
    """Statements checking the error local `name` against the expected `[variant, payload]`: the expected variant's
    arm checks the payload, any other variant fails (the match's fallback, so a check's size doesn't grow with the
    error union)."""
    variant, payload = want
    v = spec.error_named(variant)
    if v.payload is None:
        arm = e.seq()
    else:
        arm = e.if_only(_differs(e, body, numbers, v.payload, lambda: e.v(name + "_p"), payload), body.fail(index))
    return e.match_of(e.v(name), name + "_p", body.fail(index), e.p(v.name, arm))


def case_stmt(e, body, index, case, expected):
    """The statement of the case `case` (index `index`), expecting the JSON value `expected`."""
    # the payload bindings are numbered per case: a root's names depend on its cases alone
    numbers = itertools.count(1)
    f = spec.fn_named(case.fn)
    values = iter(case.args)
    args = []
    for _, ty in f.params:
        if ty == "sink":
            sink = body.sink()
            if sink is not None:
                args.append(sink)
        elif ty == "text":
            args.append(body.string(next(values)))
        else:
            args.append(const(e, body, ty, next(values)))
    assert next(values, None) is None, case
    call = e.call(body.fn(f.name), args[0] if len(args) == 1 else e.tup(*args))
    name = "c" + str(index)
    ret = "text" if spec.is_printer(f) else f.ret
    public = spec.is_printer(f)
    if not f.fallible:
        return e.seq(
            e.let(name, call),
            e.if_only(_differs(e, body, numbers, ret, lambda: e.v(name), expected, public=public), body.fail(index)),
        )
    if "ok" in expected:
        ok = e.if_only(
            _differs(e, body, numbers, ret, lambda: e.v(name + "_v"), expected["ok"], public=public), body.fail(index)
        )
        err = body.fail(index)
    else:
        ok = body.fail(index)
        err = _check_err(e, body, numbers, index, name + "_v", expected["err"])
    return e.match_of(call, name + "_v", None, e.p("ok", ok), e.p("err", err))


# The kits' `text_to_string` checks, after the cases of the root UTF8_ROOT (numbered on from them): each fixture's
# bytes as a text (`bytes_text`) converted, the string when they are UTF-8 (Rust's `str::from_utf8`, which Python's
# strict decoding agrees with: no overlong forms, surrogates or code points past U+10FFFF), else the error
# `text_invalid_utf8`.
UTF8_ROOT = ("text", 0)
UTF8_BYTES = [
    b"abc",
    "é日本語".encode(),
    "\U0001f600\U0010ffff\ud7ff\ue000".encode(),
    b"\xc3",
    b"\xa9",
    b"a\xe6\x97",
    b"\xc0\xaf",
    b"\xe0\x80\xaf",
    b"\xed\xa0\x80",
    b"\xf4\x90\x80\x80",
    b"\xf8\x88\x80\x80\x80",
    b"\xff",
]
UTF8_FIXTURES = [spec.fixture_of(data) for data in UTF8_BYTES]


def utf8_stmt(e, body, index, fx):
    """The statement of the `text_to_string` check (index `index`) of the fixture `fx`."""
    data = spec.FIXTURES[fx]
    n = lambda value: core.int_const(e, value, lambda: body.prim("i64"))  # noqa: E731
    text = e.call(body.fn("bytes_text"), e.tup(body.fixture(fx), n(0), n(len(data))))
    name = "u" + str(index) + "_v"
    try:
        want = data.decode("utf-8")
    except UnicodeDecodeError:
        want = None
    if want is None:
        err = _check_err(e, body, itertools.count(1), index, name, ["text_invalid_utf8", None])
        ok = body.fail(index)
    else:
        same = e.call(body.fn("text_eq"), e.tup(e.v(name), body.string(want)))
        ok, err = e.if_only(e.not_(same), body.fail(index)), body.fail(index)
    return e.match_of(body.text_out(text), name, None, e.p("ok", ok), e.p("err", err))
