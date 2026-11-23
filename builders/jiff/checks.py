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

A value of a type owning something (spec.owns) is made by its kit functions (an owned buffer's `*_buf_of`, a counted
struct's handle `new` of the owned struct's JSON value, `Handle.owned_json`), passed to a borrow parameter as a binding
(spec.ref_), and compared through a borrow (the root's `borrow(ty, x)`, the value itself where memory is managed), a
counted struct by its handle's view (whose JSON value the expected one is).

A root's body gives `prim(prim)`, `struct(name)`, `union(name)`, `fn(name)` (op values, as kit.py),
`fail(index)` (a statement ending the run), `borrow(ty, x)` and the text forms above."""

import itertools

from .. import target_mb as tm
from . import spec


def _i128(builder, body, value):
    """The i128 `value`, made by the kit's `i128_from_parts` (an i128 is opaque but to its functions)."""
    hi = value >> 64
    lo = value & (2**64 - 1)
    if lo >= 2**63:
        lo -= 2**64
    parts = builder.tuple(
        tm.int_const(builder, hi, lambda: body.prim("i64")), tm.int_const(builder, lo, lambda: body.prim("i64"))
    )
    return builder.call(body.fn("i128_from_parts"), parts)


def const(builder, body, ty, value):
    """The constant `value` (a JSON value) of the type reference `ty`."""
    if ty == "i128":
        return _i128(builder, body, value)
    if ty == "text":
        return body.text(value)
    if ty == "bytes":
        # a fixture's name (spec.FIXTURES): the root binds each fixture it uses once
        return body.fixture(value)
    if ty in spec.BUF_TYPES:
        # an owned buffer (spec.BUF_TYPES): a copy of the text or fixture
        if ty == "text_buf":
            return builder.call(body.fn("text_buf_of"), body.string(value))
        return builder.call(body.fn("bytes_buf_of"), body.fixture(value))
    if spec.is_ref(ty):
        # a borrow argument: the value (case_stmt binds it first)
        return const(builder, body, spec.ref_inner(ty), value)
    if spec.is_shared(ty):
        # a counted struct: its handle's `new` of the owned struct, whose JSON value the handle makes of the view's
        h = spec.handle_of(ty)
        return builder.call(body.fn(h.name + "_new"), const(builder, body, h.owned, h.owned_json(value)))
    if ty == "tzdb":
        # the bundled database (tzdb.py), the only one: the kit's `tzdb_bundled`
        return body.tzdb()
    if ty == "bool":
        return builder.module_builder.as_(builder.boolean(value), body.prim("bool"))
    if ty == "f64":
        return builder.module_builder.as_(builder.number(float(value)), body.prim("f64"))
    if spec.is_prim(ty):
        return tm.int_const(builder, value, lambda: body.prim(ty))
    if spec.is_list(ty):
        inner = spec.list_inner(ty)
        elems = [const(builder, body, inner, v) for v in value]
        return builder.call_method(body.list_type(inner), "new", builder.tuple(*elems))
    if spec.is_option(ty):
        o = body.option(spec.option_inner(ty))
        if "some" in value:
            return builder.call(builder.field(o, "some"), const(builder, body, spec.option_inner(ty), value["some"]))
        return builder.call(builder.field(o, "none"), builder.tuple())
    if spec.is_enum(ty):
        # a payload-less variant is its name; one with a payload `{variant: payload}`
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        payload_ty = spec.enum_named(ty).payloads[variant]
        arg = builder.tuple() if payload_ty is None else const(builder, body, payload_ty, payload)
        return builder.module_builder.as_(
            builder.call(builder.field(body.union(ty), variant), arg), builder.field(body.union(ty), "type")
        )
    s = spec.struct_named(ty)
    return builder.module_builder.as_(
        builder.record(*[builder.entry(n, const(builder, body, fty, value[n])) for n, fty in s.fields]), body.struct(ty)
    )


def _differs(builder, body, numbers, ty, got, value, public=False):
    """A bool: the value `got()` (a thunk making an expression without effects) differs from the expected `value`
    (`public`: a text is the target's string, a printer's result, else the kit's `text`). `numbers`
    numbers the payload bindings made (the case's: a root's names depend on its cases alone)."""
    if ty == "text":
        if public:
            return builder.not_(builder.call(body.fn("text_eq"), builder.tuple(got(), body.string(value))))
        name = "__t" + str(next(numbers))
        same = builder.not_(builder.call(body.fn("text_eq"), builder.tuple(builder.use(name), body.string(value))))
        return builder.match_of(
            body.text_out(got()),
            name,
            None,
            builder.entry("ok", same),
            builder.entry("err", builder.module_builder.as_(builder.boolean(True), body.prim("bool"))),
        )
    if ty == "i128":
        return builder.not_(builder.call(body.fn("i128_eq"), builder.tuple(got(), _i128(builder, body, value))))
    if spec.is_shared(ty):
        # a counted struct (a borrow of one: `got` is reached through `body.borrow`): its view, as expected
        h = spec.handle_of(ty)
        name = "__h" + str(next(numbers))
        view = builder.call(body.fn(h.name + "_view"), got())
        d = _differs(builder, body, numbers, h.view, lambda: builder.use(name), value)
        return builder.module_builder.labeled(
            name, builder.sequence(builder.let(name, view), builder.module_builder.return_to(name, d))
        )
    if ty == "bytes":
        # a fixture's name (`const`): the same bytes (tz.py's `bytes_eq`)
        return builder.not_(builder.call(body.fn("bytes_eq"), builder.tuple(got(), body.fixture(value))))
    if spec.is_list(ty):
        # the length first: an element is read only from a list long enough
        inner = spec.list_inner(ty)
        n = builder.module_builder.operator_ne(
            builder.call_method(builder.field(got(), "len"), "wrap", body.prim("i64")),
            const(builder, body, "i64", len(value)),
        )
        out = builder.module_builder.as_(builder.boolean(False), body.prim("bool"))
        for i in reversed(range(len(value))):
            d = _differs(
                builder,
                body,
                numbers,
                inner,
                lambda i=i: builder.call_method(got(), "get", const(builder, body, "i32", i)),
                value[i],
            )
            out = builder.if_else(d, builder.module_builder.as_(builder.boolean(True), body.prim("bool")), out)
        return builder.if_else(n, builder.module_builder.as_(builder.boolean(True), body.prim("bool")), out)
    if spec.is_prim(ty):
        return builder.module_builder.operator_ne(got(), const(builder, body, ty, value))
    if spec.is_enum(ty):
        name = "__n" + str(next(numbers))
        n = spec.enum_named(ty)
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        if n.payloads[variant] is not None:
            arm = _differs(builder, body, numbers, n.payloads[variant], lambda: builder.use(name), payload)
        else:
            arm = builder.module_builder.as_(builder.boolean(False), body.prim("bool"))
        # every other variant differs: the fallback
        return builder.match_of(
            got(),
            name,
            builder.module_builder.as_(builder.boolean(True), body.prim("bool")),
            builder.entry(variant, arm),
        )
    if spec.is_option(ty):
        name = "__o" + str(next(numbers))
        if "some" in value:
            some = _differs(builder, body, numbers, spec.option_inner(ty), lambda: builder.use(name), value["some"])
            none = builder.module_builder.as_(builder.boolean(True), body.prim("bool"))
        else:
            some = builder.module_builder.as_(builder.boolean(True), body.prim("bool"))
            none = builder.module_builder.as_(builder.boolean(False), body.prim("bool"))
        return builder.match_of(got(), name, None, builder.entry("some", some), builder.entry("none", none))
    s = spec.struct_named(ty)
    out = None
    for n, fty in s.fields:
        d = _differs(builder, body, numbers, fty, lambda n=n: builder.field(got(), n), value[n])
        out = d if out is None else builder.module_builder.operator_or(out, d)
    return out


def _check_err(builder, body, numbers, index, name, want):
    """Statements checking the error local `name` against the expected `[variant, payload]`: the expected variant's
    arm checks the payload, any other variant fails (the match's fallback, so a check's size doesn't grow with the
    error union)."""
    variant, payload = want
    v = spec.error_named(variant)
    if v.payload is None:
        arm = builder.sequence()
    else:
        arm = builder.if_only(
            _differs(builder, body, numbers, v.payload, lambda: builder.use(name + "_p"), payload), body.fail(index)
        )
    return builder.match_of(builder.use(name), name + "_p", body.fail(index), builder.entry(v.name, arm))


def case_stmt(builder, body, index, case, expected):
    """The statement of the case `case` (index `index`), expecting the JSON value `expected`."""
    # the payload bindings are numbered per case: a root's names depend on its cases alone
    numbers = itertools.count(1)
    f = spec.fn_named(case.fn)
    values = iter(case.args)
    name = "c" + str(index)
    # a borrow argument is a binding (spec.ref_): the case's arguments of the borrowed types are bound first
    lets = []
    args = []
    for _, ty in f.params:
        if ty == "sink":
            sink = body.sink()
            if sink is not None:
                args.append(sink)
        elif ty == "text":
            args.append(body.string(next(values)))
        elif spec.is_ref(ty):
            arg = name + "_a" + str(len(lets) + 1)
            lets.append(builder.let(arg, const(builder, body, ty, next(values))))
            args.append(builder.use(arg))
        else:
            args.append(const(builder, body, ty, next(values)))
    assert next(values, None) is None, case
    call = builder.call(body.fn(f.name), args[0] if len(args) == 1 else builder.tuple(*args))
    ret = "text" if spec.is_printer(f) else f.ret
    public = spec.is_printer(f)

    def check(got, want):
        """The statement failing the case unless the binding `got` is `want`: a value owning something is compared
        through a borrow of it (`body.borrow`), so reading it never moves a part of it out."""
        if not spec.owns(ret):
            return builder.if_only(
                _differs(builder, body, numbers, ret, lambda: builder.use(got), want, public=public), body.fail(index)
            )
        differs = _differs(builder, body, numbers, ret, lambda: builder.use(got + "_b"), want)
        return builder.sequence(
            builder.let(got + "_b", body.borrow(ret, builder.use(got))), builder.if_only(differs, body.fail(index))
        )

    if not f.fallible:
        return builder.sequence(*lets, builder.let(name, call), check(name, expected))
    if "ok" in expected:
        ok = check(name + "_v", expected["ok"])
        err = body.fail(index)
    else:
        ok = body.fail(index)
        err = _check_err(builder, body, numbers, index, name + "_v", expected["err"])
    return builder.sequence(
        *lets, builder.match_of(call, name + "_v", None, builder.entry("ok", ok), builder.entry("err", err))
    )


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


def utf8_stmt(builder, body, index, fx):
    """The statement of the `text_to_string` check (index `index`) of the fixture `fx`."""
    data = spec.FIXTURES[fx]
    n = lambda value: tm.int_const(builder, value, lambda: body.prim("i64"))  # noqa: E731
    text = builder.call(body.fn("bytes_text"), builder.tuple(body.fixture(fx), n(0), n(len(data))))
    name = "u" + str(index) + "_v"
    try:
        want = data.decode("utf-8")
    except UnicodeDecodeError:
        want = None
    if want is None:
        err = _check_err(builder, body, itertools.count(1), index, name, ["text_invalid_utf8", None])
        ok = body.fail(index)
    else:
        same = builder.call(body.fn("text_eq"), builder.tuple(builder.use(name), body.string(want)))
        ok, err = builder.if_only(builder.not_(same), body.fail(index)), body.fail(index)
    return builder.match_of(body.text_out(text), name, None, builder.entry("ok", ok), builder.entry("err", err))
