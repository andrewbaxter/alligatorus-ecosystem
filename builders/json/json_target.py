"""json_llvm.atz: json parsers and writers as ordinary llvm target functions. The parsing and serializing logic comes
from json.atz; this module gives it a representation.

Memory comes from libc (record_llvm.atz and vec_llvm.atz); an allocation that fails traps.

`parser({name, read, context})` yields `{type, ref, mut, new, next, event}` for a constant reader `read`, a target
function `(context) -> i32` (a dependency, a `internal_function` result or an import) returning the next byte of input
or a negative int at its end, `context` the type of the value passed to it, and a constant string `name` naming the
reader in the dependencies below:
- a parser is an owned record (record_llvm.atz): the reader's argument (`context`), the byte vecs (vec.atz) of the
  current token and of the container stack, and the state machine's registers; dropping it drops them all;
- `new(context)` yields a parser reading through `read`, the value `context` moved into it (`read` gets the record's
  `context` field: a `context` that drops is passed as its in-place use, a mutable borrow);
- `next(parser)` (`parser` the parser's mutable borrow) yields the next event: one value or structural token of the
  document, consumed through `read`, as a value of the event union `event.type`, read with `match`. The variants are
  `end` (the document is complete; every later call yields it too), `error` (an int code: 1 unexpected byte, 2
  unexpected end of input, 4 data after the document, 5 bad escape; every later call yields it too), `null`, `bool` (the
  target's boolean, `i1`), `number`, `string` and `key` (a byte slice, slice.atz, of the token's content, valid until
  the next call or the parser's drop; keys arrive before their values, strings decoded), `object_begin`, `object_end`,
  `array_begin`, `array_end`. `event` also holds the constructors, one per variant, as function values. There is no
  depth limit.
The functions `json_parser_<name>_new` and `_next` are dependencies (`function_dependency`): a module gets them when its
code first uses them, once per reader however many parsers it makes.

`writer({name, write, context})` yields `{type, ref, mut, new, into, clear, <piece>...}` for a constant sink `write`, a
target function `(context, i32) -> void` taking a byte of output, `context` the type of its first argument, and a
constant string `name` naming it:
- a writer is an owned record: the sink's argument (`context`) and the comma state;
- `new(context)` yields a writer writing through `write(writer.ctx, byte)`, the value `context` moved into it;
- `into(writer)` consumes the writer `writer` (moved: a use of its binding after is a compile error) and yields its
  `context`;
- the pieces, each taking the writer's mutable borrow first: `null(writer)`, `bool((writer, value))`, `int((writer,
  value))`, `number((writer, content))` (the raw bytes of a number, a byte slice), `string((writer, content))` and
  `key((writer, content))` (utf-8 bytes, escaped as json needs; a key ends with its colon), `object_begin(writer)`,
  `object_end(writer)`, `array_begin(writer)`, `array_end(writer)` each write one piece of compact json, with the comma
  a value needs before it; `clear(writer)` forgets the comma state so a new document may start.
The functions `json_writer_<name>_<piece>`, `_new` and `_into` are dependencies.

`read_type` and `write_type` are the function types of a reader and a sink over a plain pointer argument (`ptr(void)`,
say null for stdin and stdout), so an app defines them against the library's contract.

`bytes_parser` is the parser over the bytes of a byte vec: `{type, ref, mut, new, next, event}` as above, where
`new(t)` takes the vec's shared borrow and is a lifetime function (lifetimes.atz's `call_of`): the parser holds a
shared loan on the vec while it lives, so the vec can neither drop, move nor change before the parser drops. Its
reader keeps the vec's data pointer and length (the reader's state is a record of its own, the parser's `context`).
`vec_writer` is the writer into a byte vec it owns: `new(b)` takes the vec by move, and the json written is appended
to it; the vec comes back out of the writer by consuming it (`let b = into(w)`). The dependencies are
`json_slice_reader_read`, `json_bytes_parser_of`, `json_vec_writer_write` and the parser's and writer's own
(`json_parser_bytes_*`, `json_writer_vec_*`).
"""

from .. import target_builder

from ..core import values
from ..source_builder import entry
from ..memory import lifetimes
from ..llvm.app import lifetime_function_dependencies
from ..target_builder import (
    library_function_dependency,
    TargetLlvm,
    function_dependency,
    owner_result,
    const_argument,
    lower_wrapper,
    function_type_of,
    lower_times,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    bind_empty,
    define_empty_binding,
    aspect_interface,
    interface_call,
    body,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_none,
    codes,
    const_function,
    convert,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    error_code_value,
    graft,
    handle_methods,
    handle_type,
    has_aspect,
    has_aspect_type,
    identifier_of,
    inner_field,
    is_const,
    is_equal,
    loc,
    aspect_lookup,
    aspect_of_type,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    or_bool,
    outer,
    return_method,
    retag_values,
    self_type,
    self_value,
    staged_in,
    string_type,
    object_type,
    eval_type,
    type_aspect,
    unwrap_code_value_method,
    xx,
    xx_type,
    module_function,
    module_function_call,
)
from . import json

FILE = "json_llvm.atz"

EVENTS = json.EVENTS
SLICE_EVENTS = ["number", "string", "key"]
INT_EVENTS = ["error", "bool"]
BARE_EVENTS = [kind for kind in EVENTS if kind not in SLICE_EVENTS + INT_EVENTS]
# What the event type carries: the target's i32, the byte pointer type, the target's unit (the payload type of the
# bare variants), the tuple type `(i32 tag, ptr(u8) data, usize len, i32 value)` the event is a view of, and the
# byte slice constructor (the payload of number, string and key is a slice).
EVENT_BASE = ["i32", "bool", "pointer_u8", "unit", "event_tuple_type", "slice_type", "slice_of"]

WRITER_PIECES = {
    "null": [],
    "bool": ["value"],
    "int": ["value"],
    "number": ["content"],
    "string": ["content"],
    "key": ["content"],
    "object_begin": [],
    "object_end": [],
    "array_begin": [],
    "array_end": [],
}
WRITER_METHODS = list(WRITER_PIECES) + ["clear"]

# Stage depths, as in vec.py: the dependencies are made in the const function's host body and their bodies are
# staged there, so a body sees the host locals one lower up and module-level values two up; the setup staged in the
# caller's context also sits one below the host body.
BODY_MODULE_DEPTH = 2
BODY_HOST = 1


class _Target(TargetLlvm):
    """json's target: the sibling libraries, the null byte pointer bound in host code."""

    def imports(self, builder, out):
        super().imports(builder, out, heap=True, libraries=("slice", "vec", "record"))

    def null_let(self, builder, out, depth):
        """In host code `depth` below the module: the null byte pointer (a reference whose type must be a constant
        there) and the pointer conversion that retags it."""
        out.append(
            builder.let(
                "null_value",
                builder.call(
                    lower_times(builder, builder.field(builder.use("lib"), "reference_function"), depth),
                    builder.record(
                        entry("ref", builder.string("null")),
                        entry("type", lower_times(builder, builder.use("pointer_u8"), depth)),
                    ),
                ),
            )
        )
        out.append(builder.let("null_cast", lower_times(builder, builder.use("pointer_cast"), depth)))

    def null_pointer(self, builder, pointer_type):
        """The null byte pointer in staged code one below host code that ran `null_let`; `pointer_type` is the lowered
        pointer type."""
        return convert(
            builder,
            lower_times(builder, builder.use("null_cast"), BODY_HOST),
            lower_times(builder, builder.use("null_value"), BODY_HOST),
            pointer_type,
        )


def _variant(builder, key, type_):
    return builder.call(
        builder.eval_builtin("aspect_union_variant"),
        builder.record(
            entry("key", builder.module_builder.as_(builder.string(key), builder.module_builder.types_constkey())),
            entry("type", type_),
        ),
    )


def _event_objects(builder, statements, target):
    """The event union type `json_event` over the tuple `event_tuple_type`, and its constructors `event_constructor`
    (one callable per variant)."""
    base_fields = [entry(field, eval_type(builder)) for field in EVENT_BASE]
    event_fields = [entry("kind", string_type(builder))] + base_fields
    # the interfaces' methods of the base fields, each an eval type, declared by one loop per interface
    statements.append(
        builder.let(
            "event_base_names",
            builder.list_new(builder.module_builder.types_string(), *[builder.string(field) for field in EVENT_BASE]),
        )
    )

    def base_methods(interface):
        return builder.foreach(
            builder.use("event_base_names"),
            "field_name",
            builder.call_method(
                builder.use(interface),
                "func",
                builder.record(
                    entry("name", builder.use("field_name")),
                    entry("arg", builder.tuple()),
                    entry("ret", builder.option_type_some(eval_type(builder))),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        )

    define_interface(builder, statements, "event_constructor_interface", event_fields[0])
    statements.append(base_methods("event_constructor_interface"))
    define_empty_binding(builder, statements, "json_event_binding", "json event constructor binding")
    define_object(builder, statements, "event_constructor", "json event constructor", builder.record(*event_fields))
    define_interface(builder, statements, "json_event_interface")
    statements.append(base_methods("json_event_interface"))
    define_object(builder, statements, "json_event", "json event type", builder.record(*base_fields))
    no_cast = no_cast_to(builder)

    statements.append(
        builder.implement_interface(
            builder.use("event_constructor"),
            object_type(builder, "event_constructor_interface"),
            *[entry(field, inner_field(builder, field)) for field, _ in event_fields],
        )
    )
    self_type(
        builder,
        statements,
        "event_constructor",
        builder.concatenate(builder.string("json.event."), inner_field(builder, "kind")),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast,
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "event_constructor_interface"),
                    builder.equal(
                        inner_field(builder, "kind"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "event_constructor_interface", "kind"
                        ),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("event_constructor"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "json_event_binding")),
        )
    )

    def result(tuple_code_value):
        """Ends a constructor's branch: the code value of its event tuple, which the call (`finish`) yields as an
        event."""
        return builder.module_builder.return_to("constructed", tuple_code_value)

    def finish():
        """Ends a constructor call: the tuple `event_tuple` viewed as the event type, after the callee's own code."""
        return builder.sequence(
            builder.let(
                "event",
                retag_values(
                    builder,
                    builder.use("event_tuple"),
                    construct(
                        builder, "json_event", *[entry(field, inner_field(builder, field)) for field in EVENT_BASE]
                    ),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        codes(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_code(builder, builder.use("event")),
                        ),
                        code_value_value(builder, builder.use("event")),
                    ),
                ),
            ),
        )

    def tag(kind):
        return builder.number(EVENTS.index(kind))

    def as_pt(tuple_expression):
        return builder.module_builder.as_(tuple_expression, builder.lower(inner_field(builder, "event_tuple_type")))

    def constructor(kind):
        if kind in SLICE_EVENTS:
            # The argument is a slice: a pair of a pointer and a length, read once through a binding.
            return result(
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "event",
                        builder.sequence(
                            builder.let("payload", graft(builder, argument(builder, "argument"))),
                            builder.module_builder.return_to(
                                "event",
                                as_pt(
                                    builder.tuple(
                                        tag(kind),
                                        builder.field(builder.use("payload"), "data"),
                                        builder.field(builder.use("payload"), "len"),
                                        builder.number(0),
                                    )
                                ),
                            ),
                        ),
                    ),
                )
            )
        if kind == "bool":
            return builder.sequence(
                builder.let(
                    "cast",
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            inner_field(builder, "bool"),
                            argument(builder, "argument"),
                        ),
                    ),
                ),
                result(
                    staged_in(
                        builder,
                        as_pt(
                            builder.tuple(
                                tag(kind),
                                target.null_pointer(builder, builder.lower(inner_field(builder, "pointer_u8"))),
                                builder.number(0),
                                builder.if_else(
                                    graft(builder, builder.use("cast")),
                                    builder.module_builder.as_(
                                        builder.number(1), builder.lower(inner_field(builder, "i32"))
                                    ),
                                    builder.module_builder.as_(
                                        builder.number(0), builder.lower(inner_field(builder, "i32"))
                                    ),
                                ),
                            )
                        ),
                    )
                ),
            )
        if kind in INT_EVENTS:
            return builder.sequence(
                builder.let(
                    "cast",
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            inner_field(builder, "i32"),
                            argument(builder, "argument"),
                        ),
                    ),
                ),
                result(
                    staged_in(
                        builder,
                        as_pt(
                            builder.tuple(
                                tag(kind),
                                target.null_pointer(builder, builder.lower(inner_field(builder, "pointer_u8"))),
                                builder.number(0),
                                graft(builder, builder.use("cast")),
                            )
                        ),
                    )
                ),
            )
        # a bare event: its tuple, which `bare` follows with the argument's code
        return builder.module_builder.return_to(
            "bare",
            staged_in(
                builder,
                as_pt(
                    builder.tuple(
                        tag(kind),
                        target.null_pointer(builder, builder.lower(inner_field(builder, "pointer_u8"))),
                        builder.number(0),
                        builder.number(0),
                    )
                ),
            ),
        )

    parts = []
    target.null_let(builder, parts, 1)

    def branch(kind):
        return builder.if_only(builder.equal(inner_field(builder, "kind"), builder.string(kind)), constructor(kind))

    bare_branches = [branch(kind) for kind in BARE_EVENTS]
    bare_branches.append(
        return_method(
            builder,
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(builder.string("json: unknown event "), inner_field(builder, "kind")),
            ),
        )
    )
    branches = [branch(kind) for kind in EVENTS if kind not in BARE_EVENTS]
    branches.append(builder.let("bare", builder.module_builder.labeled("bare", builder.sequence(*bare_branches))))
    branches.append(
        result(
            code_value_of(
                builder,
                codes(
                    builder,
                    code_value_code(builder, argument(builder, "argument")),
                    code_value_code(builder, builder.use("bare")),
                ),
                code_value_value(builder, builder.use("bare")),
            )
        )
    )
    parts.append(builder.let("event_tuple", builder.module_builder.labeled("constructed", builder.sequence(*branches))))
    parts.append(finish())
    statements.append(
        builder.implement_interface(
            builder.use("event_constructor"),
            builder.eval_builtin("aspect_function"),
            entry("call", body(builder, *parts)),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )

    # The event type: the tuple's aspects, except that it has no components and matches as a union.
    statements.append(
        builder.implement_interface(
            builder.use("json_event"),
            object_type(builder, "json_event_interface"),
            *[entry(field, inner_field(builder, field)) for field in EVENT_BASE],
        )
    )
    self_type(
        builder,
        statements,
        "json_event",
        builder.string("json.event"),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "json_event_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "event_tuple_type"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    is_equal(
                        builder, xx(builder), inner_field(builder, "event_tuple_type"), argument(builder, "source_type")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "event_tuple_type"),
                        code_value_value_type(builder, argument(builder, "cv")),
                    )
                ),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "json: only the event tuple can become an event"),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, argument(builder, "cv"), outer(builder)))),
        ),
        no_cast,
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "json_event_interface")),
        ),
    )

    def payload_type(kind):
        if kind in SLICE_EVENTS:
            return inner_field(builder, "slice_type")
        if kind == "bool":
            return inner_field(builder, "bool")
        if kind in INT_EVENTS:
            return inner_field(builder, "i32")
        return inner_field(builder, "unit")

    def tuple_of(base_code_value):
        return retag_values(builder, base_code_value, inner_field(builder, "event_tuple_type"))

    def variant_in(kinds):
        """Whether the variant asked (`variant_index`) is one of `kinds`."""
        conditions = [
            builder.equal(argument(builder, "variant_index"), builder.int_of(EVENTS.index(kind))) for kind in kinds
        ]
        condition = conditions[0]
        for other in conditions[1:]:
            condition = or_bool(builder, condition, other)
        return condition

    def extract(kind):
        if kind in SLICE_EVENTS:
            payload = builder.module_builder.as_(
                builder.tuple(
                    builder.module_builder.field(graft(builder, builder.use("event_tuple")), builder.number(1)),
                    builder.module_builder.field(graft(builder, builder.use("event_tuple")), builder.number(2)),
                ),
                builder.lower(inner_field(builder, "slice_of")),
            )
            return return_method(builder, builder.eresult_ok(code_value_type(builder), staged_in(builder, payload)))
        if kind == "bool":
            return return_method(
                builder,
                builder.eresult_ok(
                    code_value_type(builder),
                    staged_in(
                        builder,
                        builder.not_(
                            builder.equal(
                                builder.module_builder.field(
                                    graft(builder, builder.use("event_tuple")), builder.number(3)
                                ),
                                builder.number(0),
                            )
                        ),
                    ),
                ),
            )
        if kind in INT_EVENTS:
            return return_method(
                builder,
                builder.eresult_ok(
                    code_value_type(builder),
                    staged_in(
                        builder,
                        builder.module_builder.field(graft(builder, builder.use("event_tuple")), builder.number(3)),
                    ),
                ),
            )
        return return_method(
            builder,
            builder.eresult_ok(
                code_value_type(builder),
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "unit")),
                ),
            ),
        )

    statements.append(
        builder.implement_interface(
            builder.use("json_event"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                builder.list_new(
                    builder.module_builder.builtin("types", "aspect_union_variant"),
                    *[_variant(builder, kind, payload_type(kind)) for kind in EVENTS],
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    builder.let("event_tuple", tuple_of(argument(builder, "base"))),
                    builder.let("variant_index", argument(builder, "variant_index")),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            staged_in(
                                builder,
                                builder.equal(
                                    builder.module_builder.field(
                                        graft(builder, builder.use("event_tuple")), builder.number(0)
                                    ),
                                    builder.lower(builder.use("variant_index")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    builder.let("event_tuple", tuple_of(argument(builder, "base"))),
                    # one extraction per payload category, for any of its variants
                    *[
                        builder.if_only(variant_in(category), extract(category[0]))
                        for category in [SLICE_EVENTS, ["bool"], ["error"], BARE_EVENTS]
                    ],
                    builder.return_(error_code_value(builder, loc(builder), "json: no such event variant")),
                ),
            ),
        )
    )


def _dependency(builder, out, name, function, function_type, parameters, function_body):
    """In a const function's host body: the dependency `<name>_<fn>` with the host-level type `function_type`."""
    out.append(
        builder.let(
            function,
            function_dependency(
                builder,
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.concatenate(builder.use(name), builder.string("_" + function)),
                parameters,
                function_type,
                builder.stage(function_body),
            ),
        )
    )


def _function_type(builder, parameters, return_type, depth):
    """A function type over types `depth` below the module: at the module level (0) the const function `lib.function`
    over constants, below it the host function."""
    if depth == 0:
        return builder.call(
            builder.field(builder.use("lib"), "function"),
            builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", return_type)),
        )
    return function_type_of(builder, lower_times(builder, builder.use("lib"), depth), parameters, return_type)


# ---- byte buffers and views: what json.atz touches bytes through ----

BUFFER_FIELDS = ["vec_mut", "i32", "u8"]
BUFFER_METHODS = ["push", "clear", "pop", "length", "at", "slice"]
BUFFER_KINDS = {
    "push": ("mut", "value"),
    "clear": ("mut", "value"),
    "pop": ("mut", "value"),
    "length": ("shared", "value"),
    "at": ("inherit", "borrow"),
    "slice": ("shared", "value"),
}
VIEW_FIELDS = ["pointer_u8", "i32", "view_tuple_type"]
VIEW_METHODS = ["length", "at"]


def _buffer_types(builder, statements):
    """`json_buffer`, a byte vec's mutable borrow with json.atz's buffer methods (bytes as ints, lengths and indices
    usize), and `json_view`, a (pointer, usize length) tuple with its view methods."""
    fields = [entry(field, eval_type(builder)) for field in BUFFER_FIELDS]
    handle_type(
        builder,
        statements,
        "json_buffer",
        "json_buffer_interface",
        "json byte buffer",
        fields,
        {},
        BUFFER_METHODS,
        under="vec_mut",
        kinds=BUFFER_KINDS,
    )

    def vec():
        return self_value(builder, "vec_mut")

    def buffer_body(kind):
        if kind == "push":
            # The byte is an i32 (json.atz computes bytes as ints): a constant casts (range-checked), a runtime value
            # wraps.
            byte_argument = graft(builder, argument(builder, "argument"))
            u8 = builder.lower(builder.use("u8"))
            return builder.if_else(
                is_const(builder, xx(builder), code_value_value_type(builder, argument(builder, "argument"))),
                staged_in(
                    builder, builder.call(builder.field(vec(), "push"), builder.module_builder.as_(byte_argument, u8))
                ),
                staged_in(
                    builder,
                    builder.call(builder.field(vec(), "push"), builder.call(builder.field(byte_argument, "wrap"), u8)),
                ),
            )
        if kind == "clear":
            return builder.call(builder.field(vec(), "clear"), builder.tuple())
        if kind == "pop":
            # The vec's `len` is read-only: the last byte comes off through `pop` (its value unused).
            return builder.call(builder.field(vec(), "pop"), builder.tuple())
        if kind == "length":
            return builder.field(vec(), "len")
        if kind == "at":
            return builder.module_builder.as_(
                builder.call(builder.field(vec(), "at"), graft(builder, argument(builder, "argument"))),
                builder.lower(builder.use("i32")),
            )
        if kind == "slice":
            return builder.call(builder.field(vec(), "slice"), builder.tuple())
        raise AssertionError(kind)

    handle_methods(
        builder, statements, "json_buffer", "json_buffer_interface", fields, BUFFER_METHODS, buffer_body, host=("push",)
    )

    fields = [entry(field, eval_type(builder)) for field in VIEW_FIELDS]
    handle_type(
        builder,
        statements,
        "json_view",
        "json_view_interface",
        "json byte view",
        fields,
        {},
        VIEW_METHODS,
        under="view_tuple_type",
        kinds={"length": ("shared", "value"), "at": ("inherit", "borrow")},
    )

    def view_tuple():
        return graft(builder, builder.use("view_tuple"))

    def view_body(kind):
        if kind == "length":
            return builder.module_builder.field(view_tuple(), builder.number(1))
        if kind == "at":
            return builder.module_builder.as_(
                target_builder.pointer_at(
                    builder,
                    builder.module_builder.as_(
                        builder.module_builder.field(view_tuple(), builder.number(0)),
                        builder.lower(builder.use("pointer_u8")),
                    ),
                    graft(builder, argument(builder, "argument")),
                ),
                builder.lower(builder.use("i32")),
            )
        raise AssertionError(kind)

    handle_methods(
        builder,
        statements,
        "json_view",
        "json_view_interface",
        fields,
        VIEW_METHODS,
        view_body,
        prelude=lambda: [
            builder.let("view_tuple", retag_values(builder, builder.use("receiver"), builder.use("view_tuple_type")))
        ],
    )


# ---- the parser ----

# The state handle's fields: the parser record's mutable borrow, the byte vec's mutable borrow and the buffer view
# over it.
PLACES_FIELDS = ["record_mut", "vec_mut", "buffer"]


def _places_type(builder, statements):
    """`json_places`, the parser state json.atz's `next` touches: a handle over the parser record's mutable borrow whose
    places are the record's fields, the byte vecs viewed as buffers (`json_buffer`)."""
    places = {}
    for name in ["context"] + json.REGISTERS:
        places[name] = lambda self_as, name=name: builder.field(self_as("record_mut"), name)
    for name in ["data", "stack"]:
        places[name] = lambda self_as, name=name: builder.module_builder.as_(
            builder.module_builder.as_(
                builder.field(self_as("record_mut"), name), builder.lower(inner_field(builder, "vec_mut"))
            ),
            builder.lower(inner_field(builder, "buffer")),
        )
    handle_type(
        builder,
        statements,
        "json_places",
        "json_places_interface",
        "json parser state",
        [entry(field, eval_type(builder)) for field in PLACES_FIELDS],
        places,
        [],
        under="record_mut",
    )


def _parser_new_body(builder):
    """The parser record over the reader's argument `context` (moved in), empty buffers and the start registers."""
    module_depth = BODY_MODULE_DEPTH
    fields = [
        entry("context", builder.use("context")),
        entry("data", builder.call(lower_times(builder, builder.use("bytes_new"), module_depth), builder.tuple())),
        entry("stack", builder.call(lower_times(builder, builder.use("bytes_new"), module_depth), builder.tuple())),
    ]
    for name in json.REGISTERS:
        fields.append(
            entry(
                name,
                builder.module_builder.as_(
                    builder.number(json.UNREAD if name == "lookahead" else 0),
                    lower_times(builder, builder.use("i32"), module_depth),
                ),
            )
        )
    return builder.sequence(
        builder.return_(
            builder.call(lower_times(builder, builder.use("parser_record_new"), BODY_HOST), builder.record(*fields))
        )
    )


def _parser_next_body(builder):
    module_depth = BODY_MODULE_DEPTH
    ops = [
        entry("int", lower_times(builder, builder.use("i32"), module_depth)),
        entry("size", lower_times(builder, builder.use("usize"), module_depth)),
        entry("read", lower_times(builder, builder.use("read"), BODY_HOST)),
        entry(
            "event",
            builder.record(
                *[entry(kind, lower_times(builder, builder.use("event_" + kind), BODY_HOST)) for kind in EVENTS]
            ),
        ),
        entry(
            "parser",
            builder.module_builder.as_(builder.use("parser"), lower_times(builder, builder.use("places"), BODY_HOST)),
        ),
    ]
    return builder.sequence(
        builder.return_(
            builder.call(
                lower_times(builder, builder.field(builder.use("json"), "next"), module_depth), builder.record(*ops)
            )
        )
    )


def _callback_fields(builder, label, callback):
    """Statements of a json const function reading its argument's `fields`: `callback` (a lowering wrapper: the reader
    or the sink), `name_code_value` (a constant string) and `context_type` (the type of the callback's argument), all
    read before any failure leaves, so the errors of all are the call's."""
    errors_name = "__json_errors"

    def callback_statements(fail):
        return [
            builder.let(
                callback + "_code_value",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string(callback)), fail
                ),
            ),
            *const_argument(builder, label, builder.use(callback + "_code_value"), "wrapper", callback, fail=fail),
        ]

    def name_statements(fail):
        return [
            builder.let(
                "name_code_value",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string("name")), fail
                ),
            ),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("name_code_value")),
                        builder.module_builder.eval_aspect_string_const(),
                    )
                ),
                fail(label + ": name must be a constant string"),
            ),
        ]

    def context_statements(fail):
        return [
            builder.let(
                "context_code_value",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string("context")), fail
                ),
            ),
            *const_argument(builder, label, builder.use("context_code_value"), "type", "context_type", fail=fail),
        ]

    return [
        target_builder.gather_let(builder, errors_name),
        target_builder.part_option(
            builder, errors_name, callback, target_builder.bound_type(builder, "wrapper"), callback_statements
        ),
        target_builder.part_option(builder, errors_name, "name_code_value", code_value_type(builder), name_statements),
        target_builder.part_option(builder, errors_name, "context_type", eval_type(builder), context_statements),
        target_builder.fail_gathered(builder, errors_name, target_builder.fail_return(builder)),
        target_builder.part_value(builder, callback),
        target_builder.part_value(builder, "name_code_value"),
        target_builder.part_value(builder, "context_type"),
    ]


def _record_of(builder, label, bind, fields):
    """Host statements binding `bind_<type|ref|mut|new|take>` to record_llvm.atz's owned record over `fields` (pairs
    of a field name and a host expression of its type), made in the caller's context."""
    return target_builder.macro_types(
        builder,
        label,
        builder.field(builder.use("record"), "type"),
        builder.record(
            entry("fields", builder.record(*[entry(field, builder.lower(type_name)) for field, type_name in fields]))
        ),
        bind,
        ["type", "ref", "mut"],
        ["new", "take"],
    )


def _argument_fields(builder, label, shape):
    """Host statements binding `fields` to the const function's argument record's fields (`shape` names them in the
    errors)."""
    return [
        builder.let("argument_code_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_code_value"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        builder.let(
            "record_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("argument_code_value")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument must be " + shape)),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("record_aspect"), "value"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("value", code_value_value(builder, builder.use("argument_code_value"))),
                ),
            ),
        ),
    ]


def _name_of(builder, prefix):
    """Host statement binding `name` to `prefix` and the identifier of the constant string `name_code_value` (the module
    function `name_identifier`)."""

    def name_identifier():
        return body(
            builder,
            builder.return_(
                identifier_of(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_string_const(),
                        "get",
                        aspect_of_type(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, argument(builder, "name")),
                            builder.module_builder.eval_aspect_string_const(),
                        ),
                        code_value_value(builder, argument(builder, "name")),
                    ),
                )
            ),
        )

    function = module_function(
        builder,
        "name_identifier",
        [("xx", lambda: xx_type(builder)), ("name", lambda: code_value_type(builder))],
        lambda: string_type(builder),
        name_identifier,
    )
    return builder.let(
        "name",
        builder.concatenate(
            builder.string(prefix),
            module_function_call(
                builder, function, entry("xx", xx(builder)), entry("name", builder.use("name_code_value"))
            ),
        ),
    )


def _parser_const_function(builder, statements, target):
    _places_type(builder, statements)
    label = "json.parser"
    parts = [
        *_argument_fields(builder, label, "{name, read, ctx}"),
        # The reader is called from the next dependency, so it must be a constant callable (a dependency, a function
        # or an import): a lowering wrapper.
        *_callback_fields(builder, label, "read"),
        _name_of(builder, "json_parser_"),
    ]
    for name in EVENT_BASE + ["pointer_void", "void"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    target.null_let(builder, parts, 1)
    parts.append(
        builder.let(
            "event_type",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("json_event"), "new")),
                    builder.record(*[entry(field, builder.use(field)) for field in EVENT_BASE]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    for kind in EVENTS:
        parts.append(
            builder.let(
                "event_" + kind,
                lower_wrapper(
                    builder,
                    builder.call(
                        builder.lower(builder.field(builder.use("event_constructor"), "new")),
                        builder.record(
                            entry("kind", builder.string(kind)),
                            *[entry(field, builder.use(field)) for field in EVENT_BASE],
                        ),
                    ),
                ),
            )
        )
    # The parser: a record owning the reader's argument and the two byte vecs, with the registers.
    parts.append(builder.let("bytes_type", builder.lower(builder.use("bytes_type"))))
    parts += _record_of(
        builder,
        label,
        "parser_record",
        [
            ("context", builder.use("context_type")),
            ("data", builder.use("bytes_type")),
            ("stack", builder.use("bytes_type")),
        ]
        + [(name, builder.use("i32")) for name in json.REGISTERS],
    )
    for name in ["bytes_mut", "u8"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    parts.append(
        builder.let(
            "buffer",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("json_buffer"), "new")),
                    builder.record(
                        entry("vec_mut", builder.use("bytes_mut")),
                        entry("i32", builder.use("i32")),
                        entry("u8", builder.use("u8")),
                    ),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.let(
            "places",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("json_places"), "new")),
                    builder.record(
                        entry("record_mut", builder.use("parser_record_mut")),
                        entry("vec_mut", builder.use("bytes_mut")),
                        entry("buffer", builder.use("buffer")),
                    ),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.let(
            "new_type", _function_type(builder, [builder.use("context_type")], builder.use("parser_record_type"), 1)
        )
    )
    parts.append(
        builder.let(
            "next_type", _function_type(builder, [builder.use("parser_record_mut")], builder.use("event_type"), 1)
        )
    )
    _dependency(builder, parts, "name", "new", builder.use("new_type"), ["context"], _parser_new_body(builder))
    _dependency(builder, parts, "name", "next", builder.use("next_type"), ["parser"], _parser_next_body(builder))
    parts.append(
        target_builder.const_result(
            builder,
            *[(field, builder.use("parser_record_" + field)) for field in ["type", "ref", "mut"]],
            ("new", builder.use("new")),
            ("next", builder.use("next")),
            (
                "event",
                [("type", builder.use("event_type"))] + [(kind, builder.use("event_" + kind)) for kind in EVENTS],
            ),
        )
    )
    const_function(
        builder,
        statements,
        "parser_definition",
        label,
        body(builder, *parts),
        result=owner_result(
            ("new", "wrapper"),
            ("next", "wrapper"),
            (
                "event",
                ("record", [("type", "type")] + [(kind, "wrapper") for kind in EVENTS]),
            ),
        ),
        argument_spec=("record", [("name", "string"), ("read", "wrapper"), ("context", "type")]),
    )


# ---- the writer ----


def _writer_piece_body(builder, piece):
    module_depth = BODY_MODULE_DEPTH
    if piece == "clear":
        return builder.module_builder.set(
            builder.field(builder.use("writer"), "pending"),
            builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("i32"), module_depth)),
        )
    ops = [
        entry("write", lower_times(builder, builder.use("write"), BODY_HOST)),
        entry("writer", builder.use("writer")),
    ]
    parameters = WRITER_PIECES[piece]
    if piece != "bool" and parameters:
        ops.append(entry("int", lower_times(builder, builder.use("i32"), module_depth)))
    if parameters == ["content"]:
        ops.append(entry("size", lower_times(builder, builder.use("usize"), module_depth)))
    if parameters == ["value"]:
        ops.append(entry("value", builder.use("value")))
    if parameters != ["content"]:
        return builder.call(
            lower_times(builder, builder.field(builder.use("json"), "write_" + piece), module_depth),
            builder.record(*ops),
        )
    # The view is bound first: json.atz splices `bytes` wherever it touches the bytes, so it must carry no code.
    ops.append(entry("bytes", builder.use("content_view")))
    call = builder.call(
        lower_times(builder, builder.field(builder.use("json"), "write_" + piece), module_depth), builder.record(*ops)
    )
    return builder.sequence(
        builder.let(
            "content_view",
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.tuple(
                        builder.field(builder.use("content"), "data"), builder.field(builder.use("content"), "len")
                    ),
                    lower_times(builder, builder.use("view_tuple_type"), module_depth),
                ),
                lower_times(builder, builder.use("view"), BODY_HOST),
            ),
        ),
        call,
    )


def _writer_new_body(builder):
    """The writer record over the sink's argument `context` (moved in), no comma due."""
    return builder.sequence(
        builder.return_(
            builder.call(
                lower_times(builder, builder.use("writer_record_new"), BODY_HOST),
                builder.record(
                    entry("context", builder.use("context")),
                    entry(
                        "pending",
                        builder.module_builder.as_(
                            builder.number(0), lower_times(builder, builder.use("i32"), BODY_MODULE_DEPTH)
                        ),
                    ),
                ),
            )
        )
    )


def _writer_const_function(builder, statements, target):
    label = "json.writer"
    parts = [
        *_argument_fields(builder, label, "{name, write, ctx}"),
        *_callback_fields(builder, label, "write"),
        _name_of(builder, "json_writer_"),
    ]
    for name in ["pointer_void", "pointer_u8", "i32", "bool", "void", "view_tuple_type", "slice_type"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    # The writer: a record owning the sink's argument, with the comma state.
    parts += _record_of(
        builder, label, "writer_record", [("context", builder.use("context_type")), ("pending", builder.use("i32"))]
    )
    parts.append(
        builder.let(
            "view",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("json_view"), "new")),
                    builder.record(*[entry(field, builder.use(field)) for field in VIEW_FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    piece_types = {
        0: [],
        "value": [builder.use("i32")],
        "boolean": [builder.use("bool")],
        "content": [builder.use("slice_type")],
    }
    _dependency(
        builder,
        parts,
        "name",
        "new",
        _function_type(builder, [builder.use("context_type")], builder.use("writer_record_type"), 1),
        ["context"],
        _writer_new_body(builder),
    )
    # the sink's argument back out of the writer, consuming it (record_llvm.atz's `take`)
    _dependency(
        builder,
        parts,
        "name",
        "into",
        _function_type(builder, [builder.use("writer_record_type")], builder.use("context_type"), 1),
        ["writer"],
        builder.sequence(
            builder.return_(
                builder.call(
                    lower_times(builder, builder.use("writer_record_take"), BODY_HOST),
                    builder.tuple(builder.use("writer"), builder.string("context")),
                )
            )
        ),
    )
    for piece in WRITER_METHODS:
        parameters = WRITER_PIECES.get(piece, [])
        kind = "boolean" if piece == "bool" else (parameters[0] if parameters else 0)
        _dependency(
            builder,
            parts,
            "name",
            piece,
            _function_type(builder, [builder.use("writer_record_mut")] + piece_types[kind], builder.use("void"), 1),
            ["writer"] + parameters,
            _writer_piece_body(builder, piece),
        )
    parts.append(
        target_builder.const_result(
            builder,
            *[(field, builder.use("writer_record_" + field)) for field in ["type", "ref", "mut"]],
            ("new", builder.use("new")),
            ("into", builder.use("into")),
            *[(method, builder.use(method)) for method in WRITER_METHODS],
        )
    )
    const_function(
        builder,
        statements,
        "writer_definition",
        label,
        body(builder, *parts),
        result=owner_result(
            ("new", "wrapper"), ("into", "wrapper"), *[(method, "wrapper") for method in WRITER_METHODS]
        ),
        argument_spec=("record", [("name", "string"), ("write", "wrapper"), ("context", "type")]),
    )


# ---- a parser over a byte vec and a writer into one ----


# What the inner module (the definitions) yields to the outer one.
CORE_FILE = "json_llvm_core.atz"

# What json_llvm_core.atz exports to json_llvm.atz.
CORE_EXPORTS = [
    "parser",
    "writer",
    "read_type",
    "write_type",
    "usize",
    "bytes_type",
    "bytes_ref",
    "source_type",
    "source_new",
    "json_slice_reader_read",
    "json_vec_writer_write",
]


def _readers(builder, statements):
    """The slice reader's state (a record) and the slice reader and vec sink dependencies (their bodies see the
    module one up)."""
    module_depth = 1

    def dependency(name, function_type, parameters, function_body):
        library_function_dependency(
            builder, statements, "lib", name, parameters, builder.use(function_type), function_body
        )

    # the slice reader's state: the bytes' pointer, their length and the position read up to
    statements.append(
        builder.let(
            "source",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("data", builder.use("pointer_u8")),
                            entry("length", builder.use("usize")),
                            entry("position", builder.use("usize")),
                        ),
                    )
                ),
            ),
        )
    )
    for field in ["type", "mut", "new"]:
        statements.append(builder.let("source_" + field, builder.field(builder.use("source"), field)))
    statements.append(
        builder.let(
            "slice_reader_read_type", _function_type(builder, [builder.use("source_mut")], builder.use("i32"), 0)
        )
    )
    statements.append(
        builder.let(
            "vec_writer_write_type",
            _function_type(builder, [builder.use("bytes_mut"), builder.use("i32")], builder.use("void"), 0),
        )
    )
    dependency(
        "json_slice_reader_read",
        "slice_reader_read_type",
        ["reader"],
        builder.sequence(
            builder.let(
                "byte",
                builder.module_builder.as_(builder.number(-1), lower_times(builder, builder.use("i32"), module_depth)),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(
                    builder.field(builder.use("reader"), "position"), builder.field(builder.use("reader"), "length")
                ),
                builder.sequence(
                    builder.module_builder.set(
                        builder.use("byte"),
                        builder.module_builder.as_(
                            target_builder.pointer_at(
                                builder,
                                builder.field(builder.use("reader"), "data"),
                                builder.field(builder.use("reader"), "position"),
                            ),
                            lower_times(builder, builder.use("i32"), module_depth),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("reader"), "position"),
                        builder.module_builder.operator_add(
                            builder.field(builder.use("reader"), "position"), builder.number(1)
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("byte")),
        ),
    )
    dependency(
        "json_vec_writer_write",
        "vec_writer_write_type",
        ["destination", "byte"],
        builder.call(
            builder.field(builder.use("destination"), "push"),
            builder.call(
                builder.field(builder.use("byte"), "wrap"), lower_times(builder, builder.use("u8"), module_depth)
            ),
        ),
    )


def _over_bytes(builder, statements):
    """In the outer module (the inner one's exports bound): the parser over the slice reader with its lifetime function
    over a byte vec's shared borrow, and the writer into a byte vec."""
    statements.append(
        builder.let(
            "slice_parser",
            builder.call(
                builder.use("parser"),
                builder.record(
                    entry("name", builder.string("bytes")),
                    entry("read", builder.use("json_slice_reader_read")),
                    entry("context", builder.use("source_type")),
                ),
            ),
        )
    )
    for field in ["type", "new"]:
        statements.append(builder.let("slice_parser_" + field, builder.field(builder.use("slice_parser"), field)))
    # the parser over a byte vec's shared borrow: the result holds the loan, so the vec outlives the parser and stays
    # unchanged while it reads
    statements.extend(
        lifetime_function_dependencies(
            builder,
            builder.use("lib"),
            builder.use("lifetimes"),
            "json_bytes_parser_of",
            ["text"],
            ["bytes_ref"],
            "slice_parser_type",
            builder.sequence(
                builder.return_(
                    builder.call(
                        builder.lower(builder.use("slice_parser_new")),
                        builder.call(
                            builder.lower(builder.use("source_new")),
                            builder.record(
                                entry(
                                    "data",
                                    builder.field(
                                        builder.call(builder.field(builder.use("text"), "slice"), builder.tuple()),
                                        "data",
                                    ),
                                ),
                                entry("length", builder.field(builder.use("text"), "len")),
                                entry(
                                    "position",
                                    builder.module_builder.as_(builder.number(0), builder.lower(builder.use("usize"))),
                                ),
                            ),
                        ),
                    )
                )
            ),
        )
    )
    statements.append(
        builder.let(
            "bytes_parser",
            builder.record(
                *[
                    entry(field, builder.field(builder.use("slice_parser"), field))
                    for field in ["type", "ref", "mut", "next", "event"]
                ],
                entry("new", builder.use("json_bytes_parser_of")),
            ),
        )
    )
    statements.append(
        builder.let(
            "vec_writer",
            builder.call(
                builder.use("writer"),
                builder.record(
                    entry("name", builder.string("vec")),
                    entry("write", builder.use("json_vec_writer_write")),
                    entry("context", builder.use("bytes_type")),
                ),
            ),
        )
    )


def module(builder, part=None):
    """json_llvm.atz; with `part` "core", json_llvm_core.atz: the parser and writer const functions and the readers,
    which json_llvm.atz imports and calls on its own readers and sinks, as an importer would."""
    if part is None:
        return _over_module(builder)
    assert part == "core", part
    target = _Target()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("json", builder.import_local("json", json.FILE)))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    for prim in ["i32", "usize", "u8", "void", "unit"]:
        statements.append(builder.let(prim, builder.field(builder.use("lib"), prim)))
    statements.append(builder.let("bool", builder.field(builder.use("lib"), "i1")))
    statements.append(
        builder.let("pointer_void", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("void")))
    )
    statements.append(
        builder.let("pointer_u8", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("u8")))
    )
    statements.append(builder.let("pointer_cast", builder.field(builder.use("lib"), "pointer_cast")))
    statements.append(
        builder.let(
            "event_tuple_type",
            builder.call(
                builder.field(builder.use("lib"), "tuple"),
                builder.tuple(builder.use("i32"), builder.use("pointer_u8"), builder.use("usize"), builder.use("i32")),
            ),
        )
    )
    statements.append(
        builder.let(
            "view_tuple_type",
            builder.call(
                builder.field(builder.use("lib"), "tuple"),
                builder.tuple(builder.use("pointer_u8"), builder.use("usize")),
            ),
        )
    )
    statements.append(
        builder.let("read_type", _function_type(builder, [builder.use("pointer_void")], builder.use("i32"), 0))
    )
    statements.append(
        builder.let(
            "write_type",
            _function_type(builder, [builder.use("pointer_void"), builder.use("i32")], builder.use("void"), 0),
        )
    )
    statements.append(builder.let("bytes", builder.call(builder.field(builder.use("vec"), "type"), builder.use("u8"))))
    for field in ["type", "ref", "mut", "new"]:
        statements.append(builder.let("bytes_" + field, builder.field(builder.use("bytes"), field)))
    statements.append(
        builder.let("slice_info", builder.call(builder.field(builder.use("slice"), "type"), builder.use("u8")))
    )
    statements.append(builder.let("slice_type", builder.field(builder.use("slice_info"), "type")))
    statements.append(builder.let("slice_of", builder.field(builder.use("slice_info"), "of")))
    _event_objects(builder, statements, target)
    _buffer_types(builder, statements)
    _parser_const_function(builder, statements, target)
    _writer_const_function(builder, statements, target)
    statements.append(builder.finish(builder.use("definer")))
    _readers(builder, statements)
    statements.append(builder.let("parser", builder.field(builder.use("parser_definition"), "func")))
    statements.append(builder.let("writer", builder.field(builder.use("writer_definition"), "func")))
    statements.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in CORE_EXPORTS])))
    return statements


def _over_module(builder):
    statements = [
        builder.let("lib", builder.import_local("llvm", "llvm_ir_22.atz")),
        builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE)),
        builder.let("core", builder.import_local("json_llvm_core", CORE_FILE)),
    ]
    for name in CORE_EXPORTS:
        statements.append(builder.let(name, builder.field(builder.use("core"), name)))
    _over_bytes(builder, statements)
    # every dependency the module's own parsers and writers made compiles (llvm.atz's `dependencies_check`)
    statements.append(builder.call(builder.field(builder.use("lib"), "dependencies_check"), builder.tuple()))
    statements.append(
        builder.return_(
            builder.record(
                *[
                    entry(name, builder.use(name))
                    for name in ["parser", "writer", "read_type", "write_type", "bytes_parser", "vec_writer"]
                ]
            )
        )
    )
    return statements
