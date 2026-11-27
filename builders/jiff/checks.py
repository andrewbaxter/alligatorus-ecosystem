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

import collections
import itertools
import json

from .. import target_builder
from . import spec

# The size (expression nodes) from which a constant value a root's cases build more than once is made once (`Values`).
VALUE_NODES = 20


def _nodes(expression):
    """The expression nodes of `expression` (a node is a dict with an `id`)."""
    if isinstance(expression, dict):
        return ("id" in expression) + sum(_nodes(value) for value in expression.values())
    if isinstance(expression, list):
        return sum(_nodes(value) for value in expression)
    return 0


class Repeats:
    """The expressions a root makes more than once (of `VALUE_NODES` nodes or more), each made once by the root and read
    by name (`<prefix>_<i>`): the constant values its cases build (`const`) and its comparisons of results with their
    expected values (`_differs`). First every expression is made once to count them (`count_values`), each `made`
    inside another recorded as its part, then `plan` names those counted more than once (a part of an expression
    made once counts once there); from then on `made` defines a named one where it is first made and reads it."""

    def __init__(self, prefix):
        self._prefix = prefix
        # key -> the keys made directly inside it (in its first making)
        self._parts = {}
        self._sizes = {}
        self._roots = collections.Counter()
        self._stack = []
        # key -> name, once counted (`plan`)
        self._names = None
        self._defined = set()

    def plan(self):
        wholes = collections.defaultdict(list)
        for key, parts in self._parts.items():
            for part in parts:
                wholes[part].append(key)
        counted = {}

        def named(key):
            return times(key) >= 2 and self._sizes[key] >= VALUE_NODES

        def times(key):
            if key not in counted:
                counted[key] = self._roots[key] + sum(1 if named(whole) else times(whole) for whole in wholes[key])
            return counted[key]

        names = [key for key in self._parts if named(key)]
        self._names = {key: self._prefix + "_" + str(i) for i, key in enumerate(names)}

    def restart(self):
        """Makes the named expressions anew: each is defined again where it is first made (a root emitting its cases
        twice: roots.DynamicBody)."""
        self._defined = set()

    def made(self, key, make, define, use):
        """The expression `make()` of the key `key`, or (named) `use(name)`, `define(name)` making it first."""
        if self._names is None:
            if self._stack and self._stack[-1] is not None:
                self._parts[self._stack[-1]].append(key)
            elif not self._stack:
                self._roots[key] += 1
            first = key not in self._parts
            if first:
                self._parts[key] = []
            self._stack.append(key if first else None)
            out = make()
            self._stack.pop()
            if first:
                self._sizes[key] = _nodes(out)
            return out
        if key not in self._names:
            return make()
        name = self._names[key]
        if key not in self._defined:
            self._defined.add(key)
            define(name)
        return use(name)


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
    """The constant `value` (a JSON value) of the type reference `ty` (made once when the root's cases build it more
    than once, `Values`)."""
    if spec.is_ref(type_):
        # a borrow argument: the value (case_statement binds it first)
        return const(builder, body, spec.ref_inner(type_), value)
    return body.values.made(
        (type_, json.dumps(value, sort_keys=True)),
        lambda: _made(builder, body, type_, value),
        lambda name: body.value_define(name, type_, lambda made_in: _made(builder, made_in, type_, value)),
        lambda name: body.value_use(name, type_),
    )


def _made(builder, body, type_, value):
    if type_ == "i128":
        return _i128(builder, body, value)
    if type_ == "text":
        return body.text(value)
    if type_ == "bytes":
        # a fixture's name (spec.FIXTURES): the root binds each fixture it uses once
        return body.fixture(spec.fixture_bound(value))
    if type_ in spec.BUFFER_TYPES:
        # an owned buffer (spec.BUFFER_TYPES): a copy of the text or fixture
        if type_ == "text_buffer":
            return builder.call(body.function("text_buffer_of"), body.string(value))
        return builder.call(body.function("bytes_buffer_of"), body.fixture(spec.fixture_bound(value)))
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
    numbers the payload bindings made (the case's or the check function's: a root's names depend on its cases
    alone). A comparison the root makes more than once (`Repeats`) is its check function `check_define(name, ty,
    public, make)` (`make(body, got)`: the comparison in the function's body `body` of its parameter `got()`), called
    through `check_use(name, got)`."""

    def make(function_body, parameter):
        return _compared(builder, function_body, itertools.count(1), type_, parameter, value, public)

    return body.checks.made(
        (type_, public, json.dumps(value, sort_keys=True)),
        lambda: _compared(builder, body, numbers, type_, got, value, public),
        lambda name: body.check_define(name, type_, public, make),
        lambda name: body.check_use(name, got()),
    )


def _compared(builder, body, numbers, type_, got, value, public):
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
        return builder.not_(
            builder.call(body.function("bytes_equal"), builder.tuple(got(), body.fixture(spec.fixture_bound(value))))
        )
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


def _arguments(builder, body, name, case):
    """The lets and the arguments of the call of the case `case` named `name`: a borrow argument is a binding
    (spec.ref_), the case's arguments of the borrowed types bound first."""
    function = spec.function_named(case.function)
    values = iter(case.arguments)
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
            argument = name + "_argument_" + str(len(lets) + 1)
            lets.append(builder.let(argument, const(builder, body, type_, next(values))))
            arguments.append(builder.use(argument))
        else:
            arguments.append(const(builder, body, type_, next(values)))
    assert next(values, None) is None, case
    return lets, arguments


def _checked(case, expected):
    """The checked type reference, whether it is public (a printer's text) and the expected value of the result of
    the case `case` expecting `expected`, or None (a fallible function's error)."""
    function = spec.function_named(case.function)
    return_type = "text" if spec.is_printer(function) else function.return_type
    if function.fallible:
        if "ok" not in expected:
            return None
        expected = expected["ok"]
    return return_type, spec.is_printer(function) and not spec.owns(return_type), expected


def count_values(builder, body, cases):
    """Counts the constant values the cases `cases` ((case, expected)) build (`Values`) and the comparisons they make
    (`Checks`), before their statements are made."""
    for case, expected in cases:
        _arguments(builder, body, "", case)
        checked = _checked(case, expected)
        if checked is not None:
            type_, public, want = checked
            _differs(builder, body, itertools.count(1), type_, lambda: builder.use("got"), want, public)
    body.values.plan()
    body.checks.plan()


def case_statement(builder, body, index, case, expected):
    """The statement of the case `case` (index `index`), expecting the JSON value `expected`."""
    # the payload bindings are numbered per case: a root's names depend on its cases alone
    numbers = itertools.count(1)
    function = spec.function_named(case.function)
    name = "case_" + str(index)
    lets, arguments = _arguments(builder, body, name, case)
    call = builder.call(
        body.function(function.name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )
    return_type = "text" if spec.is_printer(function) else function.return_type
    public = spec.is_printer(function)

    def check(got, want):
        """The statement failing the case unless the binding `got` is `want`: a value owning something is compared
        through a borrow of it (`body.borrow`), so reading it never moves a part of it out."""
        if not spec.owns(return_type):
            differs = _differs(builder, body, numbers, return_type, lambda: builder.use(got), want, public=public)
            return builder.if_only(differs, body.fail(index))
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
        body.function("bytes_text"),
        builder.tuple(body.fixture(spec.fixture_bound(fixture)), integer(0), integer(len(data))),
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
