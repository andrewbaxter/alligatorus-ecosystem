"""json.atz: the parsing and serializing logic of json, belonging to no target.

Every export is a const function: called from inside a target function body with a record of ops, values of the
caller's target, it stages the json code over those ops in the caller's context, so the code it produces belongs
to whatever target the caller builds for. json_llvm.atz calls them once per module, inside the
functions they define, so an app gets one parser and one writer function per reader or sink; nothing here is
staged per use.

`next {ops}` stages the body of a pull parser's `next`: it consumes one value or structural token from the
reader and yields the event for it. The ops:

    int                        the target's int type
    size                       the target's size type: the lengths of and indices into byte buffers
    read                       (context) -> int: the next byte of input, or a negative int at its end
    event                      the event constructors (per-target union): end, error, null, bool, number,
                               string, key, object_begin, object_end, array_begin, array_end
    parser                     the parser's state, a value whose fields are the places below (a value without
                               code of its own: it is spliced wherever the state is touched)

    parser.context             the value passed to every read
    parser.lookahead           the lookahead byte, assignable; UNREAD before the first read
    parser.state, parser.fresh, parser.error, parser.is_key, parser.code_point, parser.low_surrogate,
    parser.hex_digit, parser.digit_count, parser.flag
                               the registers, assignable ints
    parser.data                a byte buffer (below): the current token's content
    parser.stack               a byte buffer: one byte per open container (1 object, 0 array)

A byte buffer is a value with the methods `push(byte)` (byte an int), `clear()`, `pop()`, `length() -> size`,
`at(index) -> int` (index a size) and `slice()`, the buffer's bytes as the target's payload for `number`, `string`
and `key`.

`next` returns `end` once the document is complete (and at every call after), `error(code)` when the document is
malformed (and at every call after; the codes are 1 unexpected byte, 2 unexpected end of input, 4 data after the
document, 5 bad escape), `number`, `string` and `key` with the token's bytes as a slice of `data` (valid until
the next call), `bool` with the target's boolean, and the container events. There is no depth limit: the stack
grows.

The `write_*` functions each stage one piece of json over `write` ((ctx, byte) -> (), a byte of output) and `writer`,
the writer's state, a value (without code of its own) whose fields are `context`, passed to every write, and
`pending`, an assignable int place that is 1 when a comma is due before the next value (zeroed before the first
value and never touched again by the caller):

    write_null          {write, writer}
    write_bool          {write, writer, value}       value: the target's boolean
    write_int           {write, writer, int, value}  int: the target's int type
    write_number        {write, writer, int, size, bytes}  bytes: the raw bytes of a number (a byte view:
                                                           length() -> size and at(index: size) -> int)
    write_string        {write, writer, int, size, bytes}  bytes: utf-8 bytes, escaped as json needs
    write_key           {write, writer, int, size, bytes}  an object key, with its colon
    write_object_begin, write_object_end, write_array_begin, write_array_end   {write, writer}
"""

from ..source_builder import entry
from ..target_builder import (
    Fail,
    argument,
    function_definition,
    function_implementation,
    loc_type,
    xx_type,
    aspect_interface,
    interface_call,
    body,
    const_eval_in,
    const_function,
    code_none,
    code_type,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    fail_gathered,
    fail_return,
    gather_let,
    part_option,
    part_value,
    unwrap_or,
    error_code_value,
    graft,
    loc,
    aspect_lookup,
    ok_code_value,
    return_method,
    unwrap_code_value_method,
    unwrap_method,
    xx,
)

FILE = "json.atz"

ERR_BYTE = 1
ERR_END = 2
ERR_TRAILING = 4
ERR_ESCAPE = 5

# the lookahead before the first read
UNREAD = -2

# parser states
WANT_VALUE = 0
AFTER_VALUE = 1
WANT_KEY = 2
DONE = 3
FAILED = 4

REGISTERS = [
    "lookahead",
    "state",
    "fresh",
    "error",
    "is_key",
    "code_point",
    "low_surrogate",
    "hex_digit",
    "digit_count",
    "flag",
]

EVENTS = [
    "end",
    "error",
    "null",
    "bool",
    "number",
    "string",
    "key",
    "object_begin",
    "object_end",
    "array_begin",
    "array_end",
]

NEXT_OPS = ["int", "size", "read", "event", "parser"]

WRITE_OPS = ["write", "writer"]


def _operation(builder, name):
    """The caller's op (a value in the caller's context), grafted into the generated code."""
    return graft(builder, builder.use("operation_" + name))


def _statement(builder, call):
    """A call as a statement: whatever it yields is dropped, so an op may return a value even where a value would
    be an error, such as an `if` without an `else`."""
    return builder.sequence(call, builder.sequence())


def take_fields(builder, out, code_value, names, prefix):
    """Binds `<prefix><name>` to the code value of each named field of the record code value `code_value`."""
    out.append(
        builder.let(
            prefix + "_record_aspect",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "record")
            ),
        )
    )
    out.append(
        builder.if_only(
            builder.not_(builder.field(builder.use(prefix + "_record_aspect"), "is_some")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    "json: the " + prefix.rstrip("_") + " argument must be a record",
                ),
            ),
        )
    )
    out.append(
        builder.let(
            prefix + "_fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use(prefix + "_record_aspect"), "value"),
                builder.record(
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("value", code_value_value(builder, code_value)),
                ),
            ),
        )
    )
    # every field is taken before any failure leaves: the errors of all of them are the call's
    errors_name = prefix + "_error_collector"
    out.append(gather_let(builder, errors_name))
    for name in names:
        out.append(
            part_option(
                builder,
                errors_name,
                prefix + name,
                code_value_type(builder),
                lambda fail, name=name: [
                    builder.let(
                        prefix + name,
                        unwrap_or(
                            builder,
                            builder.call_method(builder.use(prefix + "_fields"), "get", builder.string(name)),
                            fail,
                        ),
                    )
                ],
            )
        )
    out.append(fail_gathered(builder, errors_name, fail_return(builder)))
    out.extend(part_value(builder, prefix + name) for name in names)


def _operations_type(builder):
    """The ops a const function takes (`operations_take`): the code of its argument and of each op, in order
    (`codes`), and each op's value, code-free (`values`, in the order of the names asked)."""
    return builder.record(
        entry("codes", builder.list_type(code_type(builder))),
        entry("values", builder.list_type(code_value_type(builder))),
    )


def _const_argument_type(builder):
    """The argument of a const function's body (`arg`): the caller's context, the call's location, the argument."""
    return builder.record(
        entry("xx", xx_type(builder)),
        entry("loc", loc_type(builder)),
        entry("argument", code_value_type(builder)),
    )


def _operations_functions(builder, top, qualifier):
    """Appends to `top` the dynamic functions of `ops_module`'s const functions: `operations_take{xx, loc, argument,
    names}` takes the fields `names` of the argument record (every field is taken before any failure leaves: the errors
    of all of them are the call's), `operations_result{xx, loc, codes, result}` is the call's result, the staged body's
    `result` after the codes `codes` (the argument's and the ops')."""
    result_type = builder.call(builder.module_builder.types_eresult(), _operations_type(builder))
    fail = Fail(
        lambda message: return_method(
            builder, builder.eresult_error(_operations_type(builder), loc(builder), builder.string(message))
        ),
        lambda errors: return_method(builder, builder.eresult_errors(_operations_type(builder), errors)),
        True,
    )
    function_definition(
        builder,
        top,
        qualifier,
        "operations_take",
        builder.record(
            entry("arg", _const_argument_type(builder)),
            entry("names", builder.use("names_type")),
        ),
        result_type,
    )
    function_implementation(
        builder,
        top,
        "operations_take",
        body(
            builder,
            # the names asked, then `arg` the calling const function's own argument (`xx`, `loc`, `argument`)
            builder.let("names", argument(builder, "names")),
            builder.let("arg", argument(builder, "arg")),
            builder.let("codes", builder.list_new(code_type(builder))),
            builder.let("values", builder.list_new(code_value_type(builder))),
            builder.let("argument_value", argument(builder, "argument")),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
                fail.message("json: the argument has no value"),
            ),
            builder.push(builder.use("codes"), code_value_code(builder, builder.use("argument_value"))),
            builder.let(
                "record_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argument_value")),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                fail.message("json: the operation argument must be a record"),
            ),
            builder.let(
                "fields",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("record_aspect"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, builder.use("argument_value"))),
                    ),
                ),
            ),
            gather_let(builder, "errors"),
            builder.foreach(
                builder.use("names"),
                "name",
                builder.match_eresult(
                    builder.call_method(builder.use("fields"), "get", builder.use("name")),
                    "operation_taken",
                    builder.sequence(
                        builder.push(builder.use("codes"), code_value_code(builder, builder.use("operation_taken"))),
                        builder.push(
                            builder.use("values"),
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                code_value_value(builder, builder.use("operation_taken")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.use("operation_taken"),
                        "error",
                        builder.push(builder.use("errors"), builder.use("error")),
                    ),
                ),
            ),
            fail_gathered(builder, "errors", fail),
            return_method(
                builder,
                builder.eresult_ok(
                    _operations_type(builder),
                    builder.record(entry("codes", builder.use("codes")), entry("values", builder.use("values"))),
                ),
            ),
        ),
    )
    function_definition(
        builder,
        top,
        qualifier,
        "operations_result",
        builder.record(
            entry("arg", _const_argument_type(builder)),
            entry("codes", builder.list_type(code_type(builder))),
            entry("result", builder.call(builder.module_builder.types_eresult(), code_value_type(builder))),
        ),
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
    )
    function_implementation(
        builder,
        top,
        "operations_result",
        body(
            builder,
            builder.let("codes", argument(builder, "codes")),
            builder.let("staged", argument(builder, "result")),
            # `arg` the calling const function's own argument (`xx`, `loc`, `argument`)
            builder.let("arg", argument(builder, "arg")),
            builder.let("result", unwrap_code_value_method(builder, builder.use("staged"))),
            builder.push(builder.use("codes"), code_value_code(builder, builder.use("result"))),
            builder.let(
                "code",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_target(),
                        "seq",
                        builder.field(xx(builder), "target"),
                        builder.record(
                            builder.entry("loc", loc(builder)), builder.entry("entries", builder.use("codes"))
                        ),
                    ),
                    builder.module_builder.types_code_value(),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    builder.if_else(
                        code_value_has_value(builder, builder.use("result")),
                        code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("result"))),
                        code_value_no_value(builder, builder.use("code")),
                    ),
                ),
            ),
        ),
    )


def ops_module(builder, qualifier, entries, extra=None, functions=None, aliases=None):
    """A module of const functions staging code over a record of ops (json.atz's pattern, shared by matrix.atz and
    jiff.atz): `entries` are (name, op names, code thunk); each const function `<qual>.<name>` binds `operation_<op>` to
    its argument's fields (`operations_take`), then the statements `extra[name]()` makes for an entry `extra` names
    (json's `next` binds its event fields), and stages `code()` in the caller's context, its result the code of the
    argument, the ops and the staged body (`operations_result`). `functions(top)` appends the module's own functions
    (json's `write_escaped`), which the const functions' statements call. The module yields them by name, and each name
    of `aliases` (alias -> entry name) as its entry's const function."""
    extra = {} if extra is None else extra
    top = [
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        builder.let("names_type", builder.list_type(builder.module_builder.types_string())),
        builder.let(
            "result_code_value", builder.call(builder.module_builder.types_eresult(), code_value_type(builder))
        ),
    ]
    _operations_functions(builder, top, qualifier)
    if functions is not None:
        functions(top)
    # each distinct list of op names, made once: `operation_names_<ops>`
    names_of = {}
    for _, ops, _ in entries:
        if tuple(ops) not in names_of:
            names_of[tuple(ops)] = "operation_names_" + "_".join(ops)
            top.append(
                builder.let(
                    names_of[tuple(ops)],
                    builder.call_method(
                        builder.use("names_type"),
                        "new",
                        builder.module_builder.tuple_of(*[builder.string(op) for op in ops]),
                    ),
                )
            )
    for name, ops, code in entries:
        taken = [
            builder.let(
                "operation_" + op,
                builder.call_method(builder.field(builder.use("__operations"), "values"), "get", builder.int_of(i)),
            )
            for i, op in enumerate(ops)
        ]
        if name in extra:
            taken.extend(extra[name]())
        staged = const_eval_in(builder, xx(builder), loc(builder), builder.stage(code()))
        const_function(
            builder,
            top,
            name + "_definition",
            qualifier + "." + name,
            body(
                builder,
                builder.match_eresult(
                    builder.call(
                        builder.lower(builder.use("operations_take")),
                        builder.record(
                            entry("arg", builder.use("arg")),
                            entry("names", builder.lower_use(names_of[tuple(ops)])),
                        ),
                    ),
                    "__operations",
                    builder.sequence(
                        *taken,
                        return_method(
                            builder,
                            builder.call(
                                builder.lower(builder.use("operations_result")),
                                builder.record(
                                    entry("arg", builder.use("arg")),
                                    entry("codes", builder.field(builder.use("__operations"), "codes")),
                                    entry("result", staged),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        builder.call_method(
                            builder.lower_use("result_code_value"), "errs", builder.use("__operations")
                        ),
                    ),
                ),
            ),
        )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                *[
                    builder.entry(name, builder.field(builder.use(name + "_definition"), "func"))
                    for name, _, _ in entries
                ],
                *[
                    builder.entry(alias, builder.field(builder.use(name + "_definition"), "func"))
                    for alias, name in (aliases or {}).items()
                ],
            )
        )
    )
    return top


# --- generated code helpers ---


def _register(builder, name):
    """A field of the parser's state: a register, the reader's argument or a vec."""
    return builder.field(_operation(builder, "parser"), name)


def _current_byte(builder):
    return _register(builder, "lookahead")


def _is_byte(builder, byte):
    return builder.equal(_current_byte(builder), builder.number(ord(byte)))


def _is_not_byte(builder, byte):
    return builder.module_builder.operator_ne(_current_byte(builder), builder.number(ord(byte)))


def _between(builder, value, low, high, then):
    """`then` when low <= value <= high."""
    return builder.if_only(
        builder.module_builder.operator_ge(value, builder.number(low)),
        builder.if_only(builder.module_builder.operator_le(value, builder.number(high)), then),
    )


def _set_register(builder, name, value):
    return builder.module_builder.set(_register(builder, name), value)


def _next(builder):
    """Advances the lookahead byte."""
    return _set_register(builder, "lookahead", builder.call(_operation(builder, "read"), _register(builder, "context")))


def _loop(builder, label, *statements):
    return builder.module_builder.labeled(label, builder.module_builder.loop(builder.sequence(*statements)))


def _break(builder, label):
    return builder.module_builder.return_label(label)


def _event(builder, name, *arguments):
    """An event, made through the caller's constructor."""
    return builder.call(
        graft(builder, builder.use("event_" + name)), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )


def _yield(builder, name, *arguments):
    """Ends `next` with the event."""
    return builder.module_builder.return_to("next", _event(builder, name, *arguments))


def _fail(builder, code=None):
    """Stops parsing with an error: an unexpected byte or end of input (`unexpected`, which tells them apart) unless
    `code` is given. `next` ends with the failure after its main loop (`_next_body`)."""
    if code is None:
        return _break(builder, "unexpected")
    return builder.sequence(_set_register(builder, "error", builder.number(code)), _break(builder, "failed"))


def _vec_call(builder, name, method, *arguments):
    """A call of the vec method as a statement."""
    return _statement(
        builder,
        builder.call(
            builder.field(_register(builder, name), method),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        ),
    )


def _push(builder, byte):
    """Appends `byte` (an int) to the data."""
    return _vec_call(builder, "data", "push", byte)


def _stack_length(builder):
    return builder.call(builder.field(_register(builder, "stack"), "length"), builder.tuple())


def _stack_top(builder):
    """The kind of the innermost container."""
    return builder.call(
        builder.field(_register(builder, "stack"), "at"),
        builder.module_builder.operator_sub(_stack_length(builder), _size(builder, 1)),
    )


def _stack_pop(builder):
    return _vec_call(builder, "stack", "pop", builder.tuple())


def _data_slice(builder):
    return builder.call(builder.field(_register(builder, "data"), "slice"), builder.tuple())


def _skip_whitespace(builder):
    checks = []
    for whitespace in " \t\n\r":
        checks.append((_is_byte(builder, whitespace), _next(builder)))
    return _loop(builder, "whitespace", builder.module_builder.if_of(checks, _break(builder, "whitespace")))


def _expect_literal(builder, text, then):
    """The rest of a literal whose first byte is the lookahead, then `then` with the lookahead past it."""
    statements = []
    for character in text[1:]:
        statements.append(_next(builder))
        statements.append(
            builder.if_only(
                builder.module_builder.operator_ne(_current_byte(builder), builder.number(ord(character))),
                _fail(builder),
            )
        )
    statements.append(_next(builder))
    statements.append(_set_register(builder, "state", builder.number(AFTER_VALUE)))
    statements.append(then)
    return builder.sequence(*statements)


def _digits(builder, label):
    """Collects digits while the lookahead is one."""
    return _loop(
        builder,
        label,
        builder.if_only(
            builder.module_builder.operator_lt(_current_byte(builder), builder.number(ord("0"))), _break(builder, label)
        ),
        builder.if_only(
            builder.module_builder.operator_gt(_current_byte(builder), builder.number(ord("9"))), _break(builder, label)
        ),
        _push(builder, _current_byte(builder)),
        _next(builder),
    )


def _require_digit(builder):
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_lt(_current_byte(builder), builder.number(ord("0"))), _fail(builder)
        ),
        builder.if_only(
            builder.module_builder.operator_gt(_current_byte(builder), builder.number(ord("9"))), _fail(builder)
        ),
    )


def _number(builder):
    return builder.sequence(
        _vec_call(builder, "data", "clear", builder.tuple()),
        builder.if_only(
            _is_byte(builder, "-"), builder.sequence(_push(builder, _current_byte(builder)), _next(builder))
        ),
        _require_digit(builder),
        builder.if_else(
            _is_byte(builder, "0"),
            builder.sequence(_push(builder, _current_byte(builder)), _next(builder)),
            _digits(builder, "integer_digits"),
        ),
        builder.if_only(
            _is_byte(builder, "."),
            builder.sequence(
                _push(builder, _current_byte(builder)),
                _next(builder),
                _require_digit(builder),
                _digits(builder, "fraction_digits"),
            ),
        ),
        _set_register(builder, "flag", builder.number(0)),
        builder.if_only(_is_byte(builder, "e"), _set_register(builder, "flag", builder.number(1))),
        builder.if_only(_is_byte(builder, "E"), _set_register(builder, "flag", builder.number(1))),
        builder.if_only(
            builder.equal(_register(builder, "flag"), builder.number(1)),
            builder.sequence(
                _push(builder, _current_byte(builder)),
                _next(builder),
                _set_register(builder, "flag", builder.number(0)),
                builder.if_only(_is_byte(builder, "+"), _set_register(builder, "flag", builder.number(1))),
                builder.if_only(_is_byte(builder, "-"), _set_register(builder, "flag", builder.number(1))),
                builder.if_only(
                    builder.equal(_register(builder, "flag"), builder.number(1)),
                    builder.sequence(_push(builder, _current_byte(builder)), _next(builder)),
                ),
                _require_digit(builder),
                _digits(builder, "exponent_digits"),
            ),
        ),
        _set_register(builder, "state", builder.number(AFTER_VALUE)),
        _yield(builder, "number", _data_slice(builder)),
    )


def _hex4(builder, label, into):
    """Reads four hex digits into `into`."""
    return builder.sequence(
        _set_register(builder, into, builder.number(0)),
        _set_register(builder, "digit_count", builder.number(0)),
        _loop(
            builder,
            label,
            builder.if_only(
                builder.module_builder.operator_ge(_register(builder, "digit_count"), builder.number(4)),
                _break(builder, label),
            ),
            _next(builder),
            _set_register(builder, "hex_digit", builder.number(-1)),
            _between(
                builder,
                _current_byte(builder),
                ord("0"),
                ord("9"),
                _set_register(
                    builder,
                    "hex_digit",
                    builder.module_builder.operator_sub(_current_byte(builder), _integer(builder, ord("0"))),
                ),
            ),
            _between(
                builder,
                _current_byte(builder),
                ord("a"),
                ord("f"),
                _set_register(
                    builder,
                    "hex_digit",
                    builder.module_builder.operator_sub(_current_byte(builder), _integer(builder, ord("a") - 10)),
                ),
            ),
            _between(
                builder,
                _current_byte(builder),
                ord("A"),
                ord("F"),
                _set_register(
                    builder,
                    "hex_digit",
                    builder.module_builder.operator_sub(_current_byte(builder), _integer(builder, ord("A") - 10)),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(_register(builder, "hex_digit"), builder.number(0)),
                _fail(builder, ERR_ESCAPE),
            ),
            _set_register(
                builder,
                into,
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(_register(builder, into), _integer(builder, 16)),
                    _register(builder, "hex_digit"),
                ),
            ),
            _set_register(
                builder,
                "digit_count",
                builder.module_builder.operator_add(_register(builder, "digit_count"), _integer(builder, 1)),
            ),
        ),
    )


def _utf8(builder):
    """Appends the utf-8 encoding of code point `cp` to the data."""
    code_point = _register(builder, "code_point")

    def part(shift, mask, add):
        # the bits by shift and mask: the int ops every target has with integer meaning (js's `/` divides as floats)
        return _push(
            builder,
            builder.module_builder.operator_add(
                _integer(builder, add),
                builder.module_builder.operator_and(
                    builder.module_builder.operator_shr(code_point, _integer(builder, shift)),
                    _integer(builder, mask - 1),
                ),
            ),
        )

    return builder.module_builder.if_of(
        [
            (builder.module_builder.operator_lt(code_point, builder.number(0x80)), _push(builder, code_point)),
            (
                builder.module_builder.operator_lt(code_point, builder.number(0x800)),
                builder.sequence(part(6, 0x20, 0xC0), part(0, 0x40, 0x80)),
            ),
            (
                builder.module_builder.operator_lt(code_point, builder.number(0x10000)),
                builder.sequence(part(12, 0x10, 0xE0), part(6, 0x40, 0x80), part(0, 0x40, 0x80)),
            ),
        ],
        builder.sequence(
            part(18, 0x08, 0xF0),
            part(12, 0x40, 0x80),
            part(6, 0x40, 0x80),
            part(0, 0x40, 0x80),
        ),
    )


def _escape(builder):
    """An escape sequence; the lookahead is the byte after the backslash."""
    simple = []
    for character, out in [
        ('"', '"'),
        ("\\", "\\"),
        ("/", "/"),
        ("b", "\b"),
        ("f", "\f"),
        ("n", "\n"),
        ("r", "\r"),
        ("t", "\t"),
    ]:
        simple.append((_is_byte(builder, character), _push(builder, builder.number(ord(out)))))
    unicode = builder.sequence(
        _hex4(builder, "hex_high", "code_point"),
        _between(builder, _register(builder, "code_point"), 0xDC00, 0xDFFF, _fail(builder, ERR_ESCAPE)),
        _between(
            builder,
            _register(builder, "code_point"),
            0xD800,
            0xDBFF,
            builder.sequence(
                _next(builder),
                builder.if_only(_is_not_byte(builder, "\\"), _fail(builder, ERR_ESCAPE)),
                _next(builder),
                builder.if_only(_is_not_byte(builder, "u"), _fail(builder, ERR_ESCAPE)),
                _hex4(builder, "hex_low", "low_surrogate"),
                builder.if_only(
                    builder.module_builder.operator_lt(_register(builder, "low_surrogate"), builder.number(0xDC00)),
                    _fail(builder, ERR_ESCAPE),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(_register(builder, "low_surrogate"), builder.number(0xDFFF)),
                    _fail(builder, ERR_ESCAPE),
                ),
                _set_register(
                    builder,
                    "code_point",
                    builder.module_builder.operator_add(
                        _integer(builder, 0x10000),
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_mul(
                                builder.module_builder.operator_sub(
                                    _register(builder, "code_point"), _integer(builder, 0xD800)
                                ),
                                _integer(builder, 0x400),
                            ),
                            builder.module_builder.operator_sub(
                                _register(builder, "low_surrogate"), _integer(builder, 0xDC00)
                            ),
                        ),
                    ),
                ),
            ),
        ),
        _utf8(builder),
    )
    return builder.module_builder.if_of(simple + [(_is_byte(builder, "u"), unicode)], _fail(builder, ERR_ESCAPE))


def _string(builder):
    """A string whose opening quote is the lookahead; `is_key` says whether it is an object key."""
    return builder.sequence(
        _vec_call(builder, "data", "clear", builder.tuple()),
        _loop(
            builder,
            "string_content",
            _next(builder),
            builder.if_only(
                builder.module_builder.operator_lt(_current_byte(builder), builder.number(0)), _fail(builder)
            ),
            builder.if_only(_is_byte(builder, '"'), _break(builder, "string_content")),
            builder.module_builder.if_of(
                [
                    (_is_byte(builder, "\\"), builder.sequence(_next(builder), _escape(builder))),
                    (builder.module_builder.operator_lt(_current_byte(builder), builder.number(0x20)), _fail(builder)),
                ],
                _push(builder, _current_byte(builder)),
            ),
        ),
        _next(builder),
        builder.if_else(
            builder.equal(_register(builder, "is_key"), builder.number(1)),
            builder.sequence(
                _skip_whitespace(builder),
                builder.if_only(_is_not_byte(builder, ":"), _fail(builder)),
                _next(builder),
                _set_register(builder, "state", builder.number(WANT_VALUE)),
                _yield(builder, "key", _data_slice(builder)),
            ),
            builder.sequence(
                _set_register(builder, "state", builder.number(AFTER_VALUE)),
                _yield(builder, "string", _data_slice(builder)),
            ),
        ),
    )


def _open(builder, kind, state, begin):
    """Enters an object (kind 1) or array (kind 0) whose opening bracket is the lookahead."""
    return builder.sequence(
        _vec_call(builder, "stack", "push", builder.number(kind)),
        _next(builder),
        _set_register(builder, "state", builder.number(state)),
        _set_register(builder, "fresh", builder.number(1)),
        _yield(builder, begin),
    )


def _close(builder, end):
    """Leaves the innermost container, whose closing bracket is the lookahead."""
    return builder.sequence(
        _stack_pop(builder),
        _next(builder),
        _set_register(builder, "state", builder.number(AFTER_VALUE)),
        _yield(builder, end),
    )


def _value(builder):
    """A value whose first byte is the lookahead (a key when the state wants one), or the end of a container just
    opened."""
    return builder.sequence(
        _set_register(
            builder,
            "is_key",
            builder.if_else(
                builder.equal(_register(builder, "state"), builder.number(WANT_KEY)),
                _integer(builder, 1),
                _integer(builder, 0),
            ),
        ),
        builder.if_only(
            builder.equal(_register(builder, "fresh"), builder.number(1)),
            builder.sequence(
                _set_register(builder, "fresh", builder.number(0)),
                builder.if_only(
                    builder.equal(_register(builder, "is_key"), builder.number(1)),
                    builder.if_only(_is_byte(builder, "}"), _close(builder, "object_end")),
                ),
                builder.if_only(
                    builder.equal(_register(builder, "is_key"), builder.number(0)),
                    builder.if_only(_is_byte(builder, "]"), _close(builder, "array_end")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(_register(builder, "is_key"), builder.number(1)),
            builder.if_only(_is_not_byte(builder, '"'), _fail(builder)),
        ),
        builder.module_builder.if_of(
            [
                (_is_byte(builder, '"'), _string(builder)),
                (_is_byte(builder, "{"), _open(builder, 1, WANT_KEY, "object_begin")),
                (_is_byte(builder, "["), _open(builder, 0, WANT_VALUE, "array_begin")),
                (
                    _is_byte(builder, "t"),
                    _expect_literal(builder, "true", _yield(builder, "bool", builder.boolean(True))),
                ),
                (
                    _is_byte(builder, "f"),
                    _expect_literal(builder, "false", _yield(builder, "bool", builder.boolean(False))),
                ),
                (_is_byte(builder, "n"), _expect_literal(builder, "null", _yield(builder, "null"))),
            ],
            # a number: a minus sign or a digit first
            builder.sequence(builder.if_only(_is_not_byte(builder, "-"), _require_digit(builder)), _number(builder)),
        ),
    )


def _after_value(builder):
    """A comma (then the next value), the end of the enclosing container, or the end of the document."""
    return builder.sequence(
        builder.if_only(
            builder.equal(_stack_length(builder), builder.number(0)),
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_ge(_current_byte(builder), builder.number(0)),
                    _fail(builder, ERR_TRAILING),
                ),
                _set_register(builder, "state", builder.number(DONE)),
                _yield(builder, "end"),
            ),
        ),
        builder.module_builder.if_of(
            [
                (
                    _is_byte(builder, ","),
                    builder.sequence(
                        _next(builder),
                        _set_register(
                            builder,
                            "state",
                            builder.module_builder.operator_mul(_stack_top(builder), _integer(builder, WANT_KEY)),
                        ),
                    ),
                ),
                (
                    _is_byte(builder, "}"),
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ne(_stack_top(builder), builder.number(1)), _fail(builder)
                        ),
                        _close(builder, "object_end"),
                    ),
                ),
                (
                    _is_byte(builder, "]"),
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ne(_stack_top(builder), builder.number(0)), _fail(builder)
                        ),
                        _close(builder, "array_end"),
                    ),
                ),
            ],
            _fail(builder),
        ),
    )


def _next_body(builder):
    return builder.module_builder.labeled(
        "next",
        builder.sequence(
            builder.if_only(
                builder.equal(_register(builder, "state"), builder.number(FAILED)),
                _yield(builder, "error", _register(builder, "error")),
            ),
            builder.if_only(builder.equal(_register(builder, "state"), builder.number(DONE)), _yield(builder, "end")),
            builder.if_only(builder.equal(_current_byte(builder), builder.number(UNREAD)), _next(builder)),
            # the main loop leaves only by a yield or a failure (`_fail`)
            builder.module_builder.labeled(
                "failed",
                builder.sequence(
                    builder.module_builder.labeled(
                        "unexpected",
                        _loop(
                            builder,
                            "main",
                            _skip_whitespace(builder),
                            builder.if_else(
                                builder.equal(_register(builder, "state"), builder.number(AFTER_VALUE)),
                                _after_value(builder),
                                _value(builder),
                            ),
                        ),
                    ),
                    builder.if_else(
                        builder.module_builder.operator_lt(_current_byte(builder), builder.number(0)),
                        _set_register(builder, "error", builder.number(ERR_END)),
                        _set_register(builder, "error", builder.number(ERR_BYTE)),
                    ),
                ),
            ),
            _set_register(builder, "state", builder.number(FAILED)),
            _yield(builder, "error", _register(builder, "error")),
        ),
    )


# --- serializer ---


def _writer_field(builder, name):
    """A field of the writer's state."""
    return builder.field(_operation(builder, "writer"), name)


def _write_byte(builder, byte):
    return _statement(
        builder,
        builder.call(
            _operation(builder, "write"), builder.tuple(_writer_field(builder, "context"), builder.number(ord(byte)))
        ),
    )


def _write_value(builder, value):
    """Writes `value`, an int."""
    return _statement(
        builder, builder.call(_operation(builder, "write"), builder.tuple(_writer_field(builder, "context"), value))
    )


def _write_text(builder, text):
    return builder.sequence(*[_write_byte(builder, character) for character in text])


def _separator(builder):
    """A comma when a value precedes the one being written."""
    return builder.if_only(
        builder.equal(_writer_field(builder, "pending"), builder.number(1)), _write_byte(builder, ",")
    )


def _pending(builder, value):
    return builder.module_builder.set(_writer_field(builder, "pending"), builder.number(value))


def _write_literal(builder, text):
    return builder.sequence(_separator(builder), _write_text(builder, text), _pending(builder, 1))


def _write_boolean(builder):
    return builder.sequence(
        _separator(builder),
        builder.if_else(_operation(builder, "value"), _write_text(builder, "true"), _write_text(builder, "false")),
        _pending(builder, 1),
    )


def _integer(builder, value):
    """A number literal as the target's int."""
    return builder.module_builder.as_(builder.number(value), _operation(builder, "int"))


def _size(builder, value):
    """A number literal as the target's size."""
    return builder.module_builder.as_(builder.number(value), _operation(builder, "size"))


def _write_int(builder):
    """The decimal digits of `value`, most significant first, found by a power of ten below it: by integer division,
    so for a target whose int divides as integers (a js number does not: a js writer writes its numbers' own text)."""
    return builder.sequence(
        _separator(builder),
        builder.let("magnitude", _operation(builder, "value")),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("magnitude"), builder.number(0)),
            builder.sequence(
                _write_byte(builder, "-"),
                builder.module_builder.set(
                    builder.use("magnitude"),
                    builder.module_builder.operator_sub(_integer(builder, 0), builder.use("magnitude")),
                ),
            ),
        ),
        builder.let("power", _integer(builder, 1)),
        _loop(
            builder,
            "scale",
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.use("power"),
                    builder.module_builder.operator_div(builder.use("magnitude"), _integer(builder, 10)),
                ),
                _break(builder, "scale"),
            ),
            builder.module_builder.set(
                builder.use("power"), builder.module_builder.operator_mul(builder.use("power"), _integer(builder, 10))
            ),
        ),
        _loop(
            builder,
            "digits",
            builder.if_only(builder.equal(builder.use("power"), builder.number(0)), _break(builder, "digits")),
            _write_value(
                builder,
                builder.module_builder.operator_add(
                    _integer(builder, ord("0")),
                    builder.module_builder.operator_mod(
                        builder.module_builder.operator_div(builder.use("magnitude"), builder.use("power")),
                        _integer(builder, 10),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.use("power"), builder.module_builder.operator_div(builder.use("power"), _integer(builder, 10))
            ),
        ),
        _pending(builder, 1),
    )


def _hex_digit(builder, value):
    return builder.if_else(
        builder.module_builder.operator_lt(value, builder.number(10)),
        builder.module_builder.operator_add(value, _integer(builder, ord("0"))),
        builder.module_builder.operator_add(value, _integer(builder, ord("a") - 10)),
    )


def _escaped_byte(builder, byte):
    simple = []
    for character, out in [
        ('"', '\\"'),
        ("\\", "\\\\"),
        ("\n", "\\n"),
        ("\r", "\\r"),
        ("\t", "\\t"),
        ("\b", "\\b"),
        ("\f", "\\f"),
    ]:
        simple.append((builder.equal(byte, builder.number(ord(character))), _write_text(builder, out)))
    control = builder.sequence(
        _write_text(builder, "\\u00"),
        _write_value(builder, _hex_digit(builder, builder.module_builder.operator_shr(byte, _integer(builder, 4)))),
        _write_value(builder, _hex_digit(builder, builder.module_builder.operator_and(byte, _integer(builder, 15)))),
    )
    return builder.module_builder.if_of(
        simple + [(builder.module_builder.operator_lt(byte, builder.number(0x20)), control)],
        _write_value(builder, byte),
    )


def _each_byte(builder, label, then):
    """`then` for each byte `byte` of the slice `bytes`."""
    return builder.sequence(
        builder.let("length", builder.call(builder.field(_operation(builder, "bytes"), "length"), builder.tuple())),
        builder.let("i", _size(builder, 0)),
        _loop(
            builder,
            label,
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("i"), builder.use("length")), _break(builder, label)
            ),
            builder.let("byte", builder.call(builder.field(_operation(builder, "bytes"), "at"), builder.use("i"))),
            then,
            builder.module_builder.set(
                builder.use("i"), builder.module_builder.operator_add(builder.use("i"), _size(builder, 1))
            ),
        ),
    )


def _write_number(builder):
    return builder.sequence(
        _separator(builder),
        _each_byte(builder, "raw", _write_value(builder, builder.use("byte"))),
        _pending(builder, 1),
    )


STRING_OPS = WRITE_OPS + ["int", "size", "bytes"]


def _write_escaped_function(builder, top):
    """`write_escaped{xx, loc, values}`: the code of a quoted, escaped string (after a comma when one is due) over the
    values of `STRING_OPS` in order, staged in `xx`; `write_string` and `write_key` follow it with their own ends."""
    function_definition(
        builder,
        top,
        "json",
        "write_escaped",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("values", builder.list_type(code_value_type(builder))),
        ),
        builder.use("result_code_value"),
    )
    function_implementation(
        builder,
        top,
        "write_escaped",
        body(
            builder,
            *[
                builder.let(
                    "operation_" + op, builder.call_method(argument(builder, "values"), "get", builder.int_of(i))
                )
                for i, op in enumerate(STRING_OPS)
            ],
            return_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.sequence(
                            _separator(builder),
                            _write_byte(builder, '"'),
                            _each_byte(builder, "escaped", _escaped_byte(builder, builder.use("byte"))),
                            _write_byte(builder, '"'),
                        )
                    ),
                ),
            ),
        ),
    )


def _write_escaped(builder):
    """Binds `escaped`, the code `write_escaped` makes over the const function's ops."""
    return [
        builder.let(
            "escaped",
            unwrap_code_value_method(
                builder,
                builder.call(
                    builder.lower(builder.use("write_escaped")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("values", builder.field(builder.use("__operations"), "values")),
                    ),
                ),
            ),
        )
    ]


def _write_string(builder, is_key):
    return builder.sequence(
        graft(builder, builder.use("escaped")),
        builder.sequence(_write_byte(builder, ":"), _pending(builder, 0)) if is_key else _pending(builder, 1),
    )


def _next_event_fields(builder):
    """`next`'s event constructors: `event_<event>` for each field of the `event` op."""
    out = []
    take_fields(builder, out, builder.use("operation_event"), EVENTS, "event_")
    return out


def module(builder):
    entries = [
        ("next", NEXT_OPS, lambda: _next_body(builder)),
        ("write_null", WRITE_OPS, lambda: _write_literal(builder, "null")),
        ("write_bool", WRITE_OPS + ["value"], lambda: _write_boolean(builder)),
        ("write_int", WRITE_OPS + ["int", "value"], lambda: _write_int(builder)),
        ("write_number", STRING_OPS, lambda: _write_number(builder)),
        ("write_string", STRING_OPS, lambda: _write_string(builder, False)),
        ("write_key", STRING_OPS, lambda: _write_string(builder, True)),
        (
            "write_object_begin",
            WRITE_OPS,
            lambda: builder.sequence(_separator(builder), _write_byte(builder, "{"), _pending(builder, 0)),
        ),
        ("write_object_end", WRITE_OPS, lambda: builder.sequence(_write_byte(builder, "}"), _pending(builder, 1))),
        (
            "write_array_begin",
            WRITE_OPS,
            lambda: builder.sequence(_separator(builder), _write_byte(builder, "["), _pending(builder, 0)),
        ),
        ("write_array_end", WRITE_OPS, lambda: builder.sequence(_write_byte(builder, "]"), _pending(builder, 1))),
    ]
    return ops_module(
        builder,
        "json",
        entries,
        extra={
            "next": lambda: _next_event_fields(builder),
            "write_string": lambda: _write_escaped(builder),
            "write_key": lambda: _write_escaped(builder),
        },
        functions=lambda top: _write_escaped_function(builder, top),
    )
