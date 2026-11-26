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
string, or the error `text_invalid_utf8`); texts compare by the kit's `text_equal` (a text not UTF-8 differs). A
printer's case has no argument for its sink: the root's `sink()` is the target's buffer argument (None where the
exported form has no sink parameter) and the expected value is the printed text.

A list (dynamic-only: spec.list_) is a JSON array (the root's `list_type(ty)` makes its type); a `bytes` value is a
fixture's name (spec.FIXTURES), compared with tz.py's `bytes_equal`.

A value of a type owning something (spec.owns) is made by its kit functions (an owned buffer's `*_buffer_of`, a counted
struct's handle `new` of the owned struct's JSON value, `Handle.owned_json`), passed to a borrow parameter as a binding
(spec.ref_), and compared through a borrow (the root's `borrow(ty, x)`, the value itself where memory is managed), a
counted struct by its handle's view (whose JSON value the expected one is).

A root's body gives `primitive(primitive)`, `struct(name)`, `union(name)`, `function(name)` (op values, as kit.py),
`fail(index)` (a statement ending the run), `borrow(ty, x)` and the text forms above."""

import itertools

from .. import target_builder
from . import spec


def _i128(builder, body, value):
    """The i128 `value`, made by the kit's `i128_from_parts` (an i128 is opaque but to its functions)."""
    high = value >> 64
    low = value & (2**64 - 1)
    if low >= 2**63:
        low -= 2**64
    parts = builder.tuple(
        target_builder.integer_constant(builder, high, lambda: body.primitive("i64")),
        target_builder.integer_constant(builder, low, lambda: body.primitive("i64")),
    )
    return builder.call(body.function("i128_from_parts"), parts)


def const(builder, body, type_, value):
    """The constant `value` (a JSON value) of the type reference `ty`."""
    if type_ == "i128":
        return _i128(builder, body, value)
    if type_ == "text":
        return body.text(value)
    if type_ == "bytes":
        # a fixture's name (spec.FIXTURES): the root binds each fixture it uses once
        return body.fixture(value)
    if type_ in spec.BUFFER_TYPES:
        # an owned buffer (spec.BUFFER_TYPES): a copy of the text or fixture
        if type_ == "text_buffer":
            return builder.call(body.function("text_buffer_of"), body.string(value))
        return builder.call(body.function("bytes_buffer_of"), body.fixture(value))
    if spec.is_ref(type_):
        # a borrow argument: the value (case_statement binds it first)
        return const(builder, body, spec.ref_inner(type_), value)
    if spec.is_shared(type_):
        # a counted struct: its handle's `new` of the owned struct, whose JSON value the handle makes of the view's
        handle = spec.handle_of(type_)
        return builder.call(
            body.function(handle.name + "_new"), const(builder, body, handle.owned, handle.owned_json(value))
        )
    if type_ == "tzdb":
        # the bundled database (tzdb.py), the only one: the kit's `tzdb_bundled`
        return body.tzdb()
    if type_ == "bool":
        return builder.module_builder.as_(builder.boolean(value), body.primitive("bool"))
    if type_ == "f64":
        return builder.module_builder.as_(builder.number(float(value)), body.primitive("f64"))
    if spec.is_primitive(type_):
        return target_builder.integer_constant(builder, value, lambda: body.primitive(type_))
    if spec.is_list(type_):
        inner = spec.list_inner(type_)
        elements = [const(builder, body, inner, element) for element in value]
        return builder.call_method(body.list_type(inner), "new", builder.tuple(*elements))
    if spec.is_option(type_):
        option = body.option(spec.option_inner(type_))
        if "some" in value:
            return builder.call(
                builder.field(option, "some"), const(builder, body, spec.option_inner(type_), value["some"])
            )
        return builder.call(builder.field(option, "none"), builder.tuple())
    if spec.is_enum(type_):
        # a payload-less variant is its name; one with a payload `{variant: payload}`
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        payload_type = spec.enum_named(type_).payloads[variant]
        arg = builder.tuple() if payload_type is None else const(builder, body, payload_type, payload)
        return builder.module_builder.as_(
            builder.call(builder.field(body.union(type_), variant), arg), builder.field(body.union(type_), "type")
        )
    struct = spec.struct_named(type_)
    return builder.module_builder.as_(
        builder.record(
            *[builder.entry(name, const(builder, body, field_type, value[name])) for name, field_type in struct.fields]
        ),
        body.struct(type_),
    )


def _differs(builder, body, numbers, type_, got, value, public=False):
    """A bool: the value `got()` (a thunk making an expression without effects) differs from the expected `value`
    (`public`: a text is the target's string, a printer's result, else the kit's `text`). `numbers`
    numbers the payload bindings made (the case's: a root's names depend on its cases alone)."""
    if type_ == "text":
        if public:
            return builder.not_(builder.call(body.function("text_equal"), builder.tuple(got(), body.string(value))))
        name = "__string_" + str(next(numbers))
        same = builder.not_(
            builder.call(body.function("text_equal"), builder.tuple(builder.use(name), body.string(value)))
        )
        return builder.match_of(
            body.text_out(got()),
            name,
            None,
            builder.entry("ok", same),
            builder.entry("err", builder.module_builder.as_(builder.boolean(True), body.primitive("bool"))),
        )
    if type_ == "i128":
        return builder.not_(
            builder.call(body.function("i128_equal"), builder.tuple(got(), _i128(builder, body, value)))
        )
    if spec.is_shared(type_):
        # a counted struct (a borrow of one: `got` is reached through `body.borrow`): its view, as expected
        handle = spec.handle_of(type_)
        name = "__view_" + str(next(numbers))
        view = builder.call(body.function(handle.name + "_view"), got())
        differs = _differs(builder, body, numbers, handle.view, lambda: builder.use(name), value)
        return builder.module_builder.labeled(
            name, builder.sequence(builder.let(name, view), builder.module_builder.return_to(name, differs))
        )
    if type_ == "bytes":
        # a fixture's name (`const`): the same bytes (tz.py's `bytes_equal`)
        return builder.not_(builder.call(body.function("bytes_equal"), builder.tuple(got(), body.fixture(value))))
    if spec.is_list(type_):
        # the length first: an element is read only from a list long enough
        inner = spec.list_inner(type_)
        length_differs = builder.module_builder.operator_ne(
            builder.call_method(builder.field(got(), "len"), "wrap", body.primitive("i64")),
            const(builder, body, "i64", len(value)),
        )
        out = builder.module_builder.as_(builder.boolean(False), body.primitive("bool"))
        for i in reversed(range(len(value))):
            differs = _differs(
                builder,
                body,
                numbers,
                inner,
                lambda i=i: builder.call_method(got(), "get", const(builder, body, "i32", i)),
                value[i],
            )
            out = builder.if_else(
                differs, builder.module_builder.as_(builder.boolean(True), body.primitive("bool")), out
            )
        return builder.if_else(
            length_differs, builder.module_builder.as_(builder.boolean(True), body.primitive("bool")), out
        )
    if spec.is_primitive(type_):
        return builder.module_builder.operator_ne(got(), const(builder, body, type_, value))
    if spec.is_enum(type_):
        name = "__enum_payload_" + str(next(numbers))
        enum = spec.enum_named(type_)
        variant, payload = (value, None) if isinstance(value, str) else next(iter(value.items()))
        if enum.payloads[variant] is not None:
            arm = _differs(builder, body, numbers, enum.payloads[variant], lambda: builder.use(name), payload)
        else:
            arm = builder.module_builder.as_(builder.boolean(False), body.primitive("bool"))
        # every other variant differs: the fallback
        return builder.match_of(
            got(),
            name,
            builder.module_builder.as_(builder.boolean(True), body.primitive("bool")),
            builder.entry(variant, arm),
        )
    if spec.is_option(type_):
        name = "__option_" + str(next(numbers))
        if "some" in value:
            some = _differs(builder, body, numbers, spec.option_inner(type_), lambda: builder.use(name), value["some"])
            none = builder.module_builder.as_(builder.boolean(True), body.primitive("bool"))
        else:
            some = builder.module_builder.as_(builder.boolean(True), body.primitive("bool"))
            none = builder.module_builder.as_(builder.boolean(False), body.primitive("bool"))
        return builder.match_of(got(), name, None, builder.entry("some", some), builder.entry("none", none))
    struct = spec.struct_named(type_)
    out = None
    for field_name, field_type in struct.fields:
        differs = _differs(
            builder,
            body,
            numbers,
            field_type,
            lambda field_name=field_name: builder.field(got(), field_name),
            value[field_name],
        )
        out = differs if out is None else builder.module_builder.operator_or(out, differs)
    return out


def _check_error(builder, body, numbers, index, name, want):
    """Statements checking the error local `name` against the expected `[variant, payload]`: the expected variant's
    arm checks the payload, any other variant fails (the match's fallback, so a check's size doesn't grow with the
    error union)."""
    variant, payload = want
    declaration = spec.error_named(variant)
    if declaration.payload is None:
        arm = builder.sequence()
    else:
        arm = builder.if_only(
            _differs(builder, body, numbers, declaration.payload, lambda: builder.use(name + "_payload"), payload),
            body.fail(index),
        )
    return builder.match_of(
        builder.use(name), name + "_payload", body.fail(index), builder.entry(declaration.name, arm)
    )


def case_statement(builder, body, index, case, expected):
    """The statement of the case `case` (index `index`), expecting the JSON value `expected`."""
    # the payload bindings are numbered per case: a root's names depend on its cases alone
    numbers = itertools.count(1)
    function = spec.function_named(case.function)
    values = iter(case.arguments)
    name = "case_" + str(index)
    # a borrow argument is a binding (spec.ref_): the case's arguments of the borrowed types are bound first
    lets = []
    arguments = []
    for _, type_ in function.parameters:
        if type_ == "sink":
            sink = body.sink()
            if sink is not None:
                arguments.append(sink)
        elif type_ == "text":
            arguments.append(body.string(next(values)))
        elif spec.is_ref(type_):
            arg = name + "_argument_" + str(len(lets) + 1)
            lets.append(builder.let(arg, const(builder, body, type_, next(values))))
            arguments.append(builder.use(arg))
        else:
            arguments.append(const(builder, body, type_, next(values)))
    assert next(values, None) is None, case
    call = builder.call(
        body.function(function.name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )
    return_type = "text" if spec.is_printer(function) else function.return_type
    public = spec.is_printer(function)

    def check(got, want):
        """The statement failing the case unless the binding `got` is `want`: a value owning something is compared
        through a borrow of it (`body.borrow`), so reading it never moves a part of it out."""
        if not spec.owns(return_type):
            return builder.if_only(
                _differs(builder, body, numbers, return_type, lambda: builder.use(got), want, public=public),
                body.fail(index),
            )
        differs = _differs(builder, body, numbers, return_type, lambda: builder.use(got + "_borrow"), want)
        return builder.sequence(
            builder.let(got + "_borrow", body.borrow(return_type, builder.use(got))),
            builder.if_only(differs, body.fail(index)),
        )

    if not function.fallible:
        return builder.sequence(*lets, builder.let(name, call), check(name, expected))
    if "ok" in expected:
        ok_arm = check(name + "_value", expected["ok"])
        error_arm = body.fail(index)
    else:
        ok_arm = body.fail(index)
        error_arm = _check_error(builder, body, numbers, index, name + "_value", expected["err"])
    return builder.sequence(
        *lets,
        builder.match_of(call, name + "_value", None, builder.entry("ok", ok_arm), builder.entry("err", error_arm))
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


def utf8_statement(builder, body, index, fixture):
    """The statement of the `text_to_string` check (index `index`) of the fixture `fx`."""
    data = spec.FIXTURES[fixture]
    integer = lambda value: target_builder.integer_constant(builder, value, lambda: body.primitive("i64"))  # noqa: E731
    text = builder.call(
        body.function("bytes_text"), builder.tuple(body.fixture(fixture), integer(0), integer(len(data)))
    )
    name = "utf8_" + str(index) + "_value"
    try:
        want = data.decode("utf-8")
    except UnicodeDecodeError:
        want = None
    if want is None:
        error_arm = _check_error(builder, body, itertools.count(1), index, name, ["text_invalid_utf8", None])
        ok_arm = body.fail(index)
    else:
        same = builder.call(body.function("text_equal"), builder.tuple(builder.use(name), body.string(want)))
        ok_arm, error_arm = builder.if_only(builder.not_(same), body.fail(index)), body.fail(index)
    return builder.match_of(
        body.text_out(text), name, None, builder.entry("ok", ok_arm), builder.entry("err", error_arm)
    )
