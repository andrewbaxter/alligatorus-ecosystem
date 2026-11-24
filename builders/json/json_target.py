"""json-llvm.atz: json parsers and writers as ordinary llvm target functions. The parsing and serializing logic comes
from json.atz; this module gives it a representation.

Memory comes from libc (record-llvm.atz and vec-llvm.atz); an allocation that fails traps.

`parser({name, read, ctx})` yields `{type, ref, mut, new, next, event}` for a constant reader `read`, a target
function `(ctx) -> i32` (a dependency, a `func_fn` result or an import) returning the next byte of input or a negative
int at its end, `ctx` the type of the value passed to it, and a constant string `name` naming the reader in the
dependencies below:
- a parser is an owned record (record-llvm.atz): the reader's argument (`ctx`), the byte vecs (vec.atz) of the
  current token and of the container stack, and the state machine's registers; dropping it drops them all;
- `new(c)` yields a parser reading through `read`, the value `c` moved into it (`read` gets the record's `ctx`
  field: a `ctx` that drops is passed as its in-place use, a mutable borrow);
- `next(p)` (`p` the parser's mutable borrow) yields the next event: one value or structural token of the document,
  consumed through `read`, as a value of the event union `event.type`, read with `match`. The variants are `end` (the
  document is complete; every later call yields it too), `error` (an int code: 1 unexpected byte, 2 unexpected end of
  input, 4 data after the document, 5 bad escape; every later call yields it too), `null`, `bool` (the target's
  boolean, `i1`), `number`, `string` and `key` (a byte slice, slice.atz, of the token's content, valid until the next
  call or the parser's drop; keys arrive before their values, strings decoded), `object_begin`, `object_end`,
  `array_begin`, `array_end`. `event` also holds the constructors, one per variant, as function values. There is no
  depth limit.
The functions `json_parser_<name>_new` and `_next` are dependencies (`func_dep`): a module gets them when its code
first uses them, once per reader however many parsers it makes.

`writer({name, write, ctx})` yields `{type, ref, mut, new, into, clear, <piece>...}` for a constant sink `write`, a
target function `(ctx, i32) -> void` taking a byte of output, `ctx` the type of its first argument, and a constant
string `name` naming it:
- a writer is an owned record: the sink's argument (`ctx`) and the comma state;
- `new(c)` yields a writer writing through `write(w.ctx, b)`, the value `c` moved into it;
- `into(w)` consumes the writer `w` (moved: a use of its binding after is a compile error) and yields its `ctx`;
- the pieces, each taking the writer's mutable borrow first: `null(w)`, `bool((w, v))`, `int((w, v))`,
  `number((w, s))` (the raw bytes of a number, a byte slice), `string((w, s))` and `key((w, s))` (utf-8 bytes, escaped
  as json needs; a key ends with its colon), `object_begin(w)`, `object_end(w)`, `array_begin(w)`, `array_end(w)` each
  write one piece of compact json, with the comma a value needs before it; `clear(w)` forgets the comma state so a
  new document may start.
The functions `json_writer_<name>_<piece>`, `_new` and `_into` are dependencies.

`read_t` and `write_t` are the function types of a reader and a sink over a plain pointer argument (`ptr(void)`, say
null for stdin and stdout), so an app defines them against the library's contract.

`bytes_parser` is the parser over the bytes of a byte vec: `{type, ref, mut, new, next, event}` as above, where
`new(t)` takes the vec's shared borrow and is a lifetime function (lifetimes.atz's `call_of`): the parser holds a
shared loan on the vec while it lives, so the vec can neither drop, move nor change before the parser drops. Its
reader keeps the vec's data pointer and length (the reader's state is a record of its own, the parser's `ctx`).
`vec_writer` is the writer into a byte vec it owns: `new(b)` takes the vec by move, and the json written is appended
to it; the vec comes back out of the writer by consuming it (`let b = into(w)`). The dependencies are
`json_slice_reader_read`, `json_bytes_parser_of`, `json_vec_writer_write` and the parser's and writer's own
(`json_parser_bytes_*`, `json_writer_vec_*`).
"""

from .. import target_mb as tm

from ..core import values
from ..eco_mb import entry
from ..memory import lifetimes
from ..llvm.app import lifetime_func_deps
from ..target_mb import (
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
)
from . import json

FILE = "json-llvm.atz"

EVENTS = json.EVENTS
SLICE_EVENTS = ["number", "string", "key"]
INT_EVENTS = ["error", "bool"]
# What the event type carries: the target's i32, the byte pointer type, the target's unit (the payload type of the
# bare variants), the tuple type `(i32 tag, ptr(u8) data, usize len, i32 value)` the event is a view of, and the
# byte slice constructor (the payload of number, string and key is a slice).
EVENT_BASE = ["i32", "bool", "pu8", "unit", "pt", "slice_t", "slice_of"]

WRITER_PIECES = {
    "null": [],
    "bool": ["v"],
    "int": ["v"],
    "number": ["s"],
    "string": ["s"],
    "key": ["s"],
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
        super().imports(builder, out, heap=True, libs=("slice", "vec", "record"))

    def null_let(self, builder, out, depth):
        """In host code `depth` below the module: the null byte pointer (a reference whose type must be a constant
        there) and the pointer conversion that retags it."""
        out.append(
            builder.let(
                "null_v",
                builder.call(
                    lower_times(builder, builder.field(builder.use("lib"), "ref_fn"), depth),
                    builder.record(
                        entry("ref", builder.string("null")),
                        entry("ty", lower_times(builder, builder.use("pu8"), depth)),
                    ),
                ),
            )
        )
        out.append(builder.let("null_cast", lower_times(builder, builder.use("ptr_cast"), depth)))

    def null_pointer(self, builder, pointer_type):
        """The null byte pointer in staged code one below host code that ran `null_let`; `pointer_type` is the lowered
        pointer type."""
        return convert(
            builder,
            lower_times(builder, builder.use("null_cast"), BODY_HOST),
            lower_times(builder, builder.use("null_v"), BODY_HOST),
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
    """The event union type `evt` over the tuple `pt`, and its constructors `evc` (one callable per variant)."""
    base_fields = [entry(field, eval_type(builder)) for field in EVENT_BASE]
    event_fields = [entry("kind", string_type(builder))] + base_fields
    define_interface(builder, statements, "evc_m", *event_fields)
    define_empty_binding(builder, statements, "jsonebinding", "json event constructor binding")
    define_object(builder, statements, "evc", "json event constructor", builder.record(*event_fields))
    define_interface(builder, statements, "evt_m", *base_fields)
    define_object(builder, statements, "evt", "json event type", builder.record(*base_fields))
    no_cast = no_cast_to(builder)

    statements.append(
        builder.implement_interface(
            builder.use("evc"),
            object_type(builder, "evc_m"),
            *[entry(field, inner_field(builder, field)) for field, _ in event_fields],
        )
    )
    self_type(
        builder,
        statements,
        "evc",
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "evc_m"),
                    builder.equal(
                        inner_field(builder, "kind"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "evc_m", "kind"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("evc"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "jsonebinding")),
        )
    )

    def result(tuple_code_value):
        """Ends a constructor call: the tuple `tuple_code_value` viewed as the event type, after the callee's own
        code."""
        return builder.sequence(
            builder.let("tv", tuple_code_value),
            builder.let(
                "ev",
                retag_values(
                    builder,
                    builder.use("tv"),
                    construct(builder, "evt", *[entry(field, inner_field(builder, field)) for field in EVENT_BASE]),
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
                            code_value_code(builder, builder.use("ev")),
                        ),
                        code_value_value(builder, builder.use("ev")),
                    ),
                ),
            ),
        )

    def tag(kind):
        return builder.number(EVENTS.index(kind))

    def as_pt(tuple_expression):
        return builder.module_builder.as_(tuple_expression, builder.lower(inner_field(builder, "pt")))

    def constructor(kind):
        if kind in SLICE_EVENTS:
            # The argument is a slice: a pair of a pointer and a length, read once through a binding.
            return result(
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "ev",
                        builder.sequence(
                            builder.let("s", graft(builder, argument(builder, "argument"))),
                            builder.module_builder.return_to(
                                "ev",
                                as_pt(
                                    builder.tuple(
                                        tag(kind),
                                        builder.field(builder.use("s"), "data"),
                                        builder.field(builder.use("s"), "len"),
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
                    "c",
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
                                target.null_pointer(builder, builder.lower(inner_field(builder, "pu8"))),
                                builder.number(0),
                                builder.if_else(
                                    graft(builder, builder.use("c")),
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
                    "c",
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
                                target.null_pointer(builder, builder.lower(inner_field(builder, "pu8"))),
                                builder.number(0),
                                graft(builder, builder.use("c")),
                            )
                        ),
                    )
                ),
            )
        return builder.sequence(
            builder.let(
                "z",
                staged_in(
                    builder,
                    as_pt(
                        builder.tuple(
                            tag(kind),
                            target.null_pointer(builder, builder.lower(inner_field(builder, "pu8"))),
                            builder.number(0),
                            builder.number(0),
                        )
                    ),
                ),
            ),
            result(
                code_value_of(
                    builder,
                    codes(
                        builder,
                        code_value_code(builder, argument(builder, "argument")),
                        code_value_code(builder, builder.use("z")),
                    ),
                    code_value_value(builder, builder.use("z")),
                )
            ),
        )

    parts = []
    target.null_let(builder, parts, 1)
    for kind in EVENTS:
        parts.append(
            builder.if_only(builder.equal(inner_field(builder, "kind"), builder.string(kind)), constructor(kind))
        )
    parts.append(
        builder.return_(
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(builder.string("json: unknown event "), inner_field(builder, "kind")),
            )
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("evc"),
            builder.eval_builtin("aspect_function"),
            entry("call", body(builder, *parts)),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )

    # The event type: the tuple's aspects, except that it has no components and matches as a union.
    statements.append(
        builder.implement_interface(
            builder.use("evt"),
            object_type(builder, "evt_m"),
            *[entry(field, inner_field(builder, field)) for field in EVENT_BASE],
        )
    )
    self_type(
        builder,
        statements,
        "evt",
        builder.string("json.event"),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "evt_m_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "pt"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    is_equal(builder, xx(builder), inner_field(builder, "pt"), argument(builder, "source_type")),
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
                        inner_field(builder, "pt"),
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
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "evt_m"))),
    )

    def payload_type(kind):
        if kind in SLICE_EVENTS:
            return inner_field(builder, "slice_t")
        if kind == "bool":
            return inner_field(builder, "bool")
        if kind in INT_EVENTS:
            return inner_field(builder, "i32")
        return inner_field(builder, "unit")

    def tuple_of(base_code_value):
        return retag_values(builder, base_code_value, inner_field(builder, "pt"))

    def extract(kind):
        if kind in SLICE_EVENTS:
            payload = builder.module_builder.as_(
                builder.tuple(
                    builder.module_builder.field(graft(builder, builder.use("tv")), builder.number(1)),
                    builder.module_builder.field(graft(builder, builder.use("tv")), builder.number(2)),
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
                                builder.module_builder.field(graft(builder, builder.use("tv")), builder.number(3)),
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
                        builder, builder.module_builder.field(graft(builder, builder.use("tv")), builder.number(3))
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
            builder.use("evt"),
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
                    builder.let("tv", tuple_of(argument(builder, "base"))),
                    builder.let("vi", argument(builder, "variant_index")),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            staged_in(
                                builder,
                                builder.equal(
                                    builder.module_builder.field(graft(builder, builder.use("tv")), builder.number(0)),
                                    builder.lower(builder.use("vi")),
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
                    builder.let("tv", tuple_of(argument(builder, "base"))),
                    *[
                        builder.if_only(
                            builder.equal(argument(builder, "variant_index"), builder.int_of(i)), extract(kind)
                        )
                        for i, kind in enumerate(EVENTS)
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
                builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                builder.concatenate(builder.use(name), builder.string("_" + function)),
                parameters,
                function_type,
                builder.stage(function_body),
            ),
        )
    )


def _function_type(builder, parameters, return_type, depth):
    """A function type over types `depth` below the module: at the module level (0) the const function `lib.fn` over
    constants, below it the host function."""
    if depth == 0:
        return builder.call(
            builder.field(builder.use("lib"), "fn"),
            builder.record(entry("params", builder.tuple(*parameters)), entry("ret", return_type)),
        )
    return function_type_of(builder, lower_times(builder, builder.use("lib"), depth), parameters, return_type)


# ---- byte buffers and views: what json.atz touches bytes through ----

BUFFER_FIELDS = ["bm", "i32", "u8"]
BUFFER_METHODS = ["push", "clear", "pop", "len", "at", "slice"]
BUFFER_KINDS = {
    "push": ("mut", "value"),
    "clear": ("mut", "value"),
    "pop": ("mut", "value"),
    "len": ("shared", "value"),
    "at": ("inherit", "borrow"),
    "slice": ("shared", "value"),
}
VIEW_FIELDS = ["pu8", "i32", "pt2"]
VIEW_METHODS = ["len", "at"]


def _buffer_types(builder, statements):
    """`jbuf`, a byte vec's mutable borrow with json.atz's buffer methods (bytes as ints, lengths and indices
    usize), and `jview`, a (pointer, usize length) tuple with its view methods."""
    fields = [entry(field, eval_type(builder)) for field in BUFFER_FIELDS]
    handle_type(
        builder,
        statements,
        "jbuf",
        "jbuf_m",
        "json byte buffer",
        fields,
        {},
        BUFFER_METHODS,
        under="bm",
        kinds=BUFFER_KINDS,
    )

    def vec():
        return self_value(builder, "bm")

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
        if kind == "len":
            return builder.field(vec(), "len")
        if kind == "at":
            return builder.module_builder.as_(
                builder.call(builder.field(vec(), "at"), graft(builder, argument(builder, "argument"))),
                builder.lower(builder.use("i32")),
            )
        if kind == "slice":
            return builder.call(builder.field(vec(), "slice"), builder.tuple())
        raise AssertionError(kind)

    handle_methods(builder, statements, "jbuf", "jbuf_m", fields, BUFFER_METHODS, buffer_body, host=("push",))

    fields = [entry(field, eval_type(builder)) for field in VIEW_FIELDS]
    handle_type(
        builder,
        statements,
        "jview",
        "jview_m",
        "json byte view",
        fields,
        {},
        VIEW_METHODS,
        under="pt2",
        kinds={"len": ("shared", "value"), "at": ("inherit", "borrow")},
    )

    def view_tuple():
        return graft(builder, builder.use("tv"))

    def view_body(kind):
        if kind == "len":
            return builder.module_builder.field(view_tuple(), builder.number(1))
        if kind == "at":
            return builder.module_builder.as_(
                tm.pointer_at(
                    builder,
                    builder.module_builder.as_(
                        builder.module_builder.field(view_tuple(), builder.number(0)), builder.lower(builder.use("pu8"))
                    ),
                    graft(builder, argument(builder, "argument")),
                ),
                builder.lower(builder.use("i32")),
            )
        raise AssertionError(kind)

    handle_methods(
        builder,
        statements,
        "jview",
        "jview_m",
        fields,
        VIEW_METHODS,
        view_body,
        prelude=lambda: [builder.let("tv", retag_values(builder, builder.use("recv"), builder.use("pt2")))],
    )


# ---- the parser ----

# The state handle's fields: the parser record's mutable borrow, the byte vec's mutable borrow and the buffer view
# over it.
PLACES_FIELDS = ["rm", "bm", "buf"]


def _places_type(builder, statements):
    """`jpt`, the parser state json.atz's `next` touches: a handle over the parser record's mutable borrow whose
    places are the record's fields, the byte vecs viewed as buffers (`jbuf`)."""
    places = {}
    for name in ["ctx"] + json.REGISTERS:
        places[name] = lambda self_as, name=name: builder.field(self_as("rm"), name)
    for name in ["data", "stack"]:
        places[name] = lambda self_as, name=name: builder.module_builder.as_(
            builder.module_builder.as_(builder.field(self_as("rm"), name), builder.lower(inner_field(builder, "bm"))),
            builder.lower(inner_field(builder, "buf")),
        )
    handle_type(
        builder,
        statements,
        "jpt",
        "jpt_m",
        "json parser state",
        [entry(field, eval_type(builder)) for field in PLACES_FIELDS],
        places,
        [],
        under="rm",
    )


def _parser_new_body(builder):
    """The parser record over the reader's argument `ctx` (moved in), empty buffers and the start registers."""
    module_depth = BODY_MODULE_DEPTH
    fields = [
        entry("ctx", builder.use("ctx")),
        entry("data", builder.call(lower_times(builder, builder.use("bytes_new"), module_depth), builder.tuple())),
        entry("stack", builder.call(lower_times(builder, builder.use("bytes_new"), module_depth), builder.tuple())),
    ]
    for name in json.REGISTERS:
        fields.append(
            entry(
                name,
                builder.module_builder.as_(
                    builder.number(json.UNREAD if name == "c" else 0),
                    lower_times(builder, builder.use("i32"), module_depth),
                ),
            )
        )
    return builder.sequence(
        builder.return_(builder.call(lower_times(builder, builder.use("prec_new"), BODY_HOST), builder.record(*fields)))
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
                *[entry(kind, lower_times(builder, builder.use("ev_" + kind), BODY_HOST)) for kind in EVENTS]
            ),
        ),
        entry(
            "p", builder.module_builder.as_(builder.use("p"), lower_times(builder, builder.use("places"), BODY_HOST))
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
    or the sink), `namecv` (a constant string) and `ctx_t` (the type of the callback's argument), all read before any
    failure leaves, so the errors of all are the call's."""
    errors_name = "__jec"

    def callback_statements(fail):
        return [
            builder.let(
                callback + "cv",
                tm.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string(callback)), fail
                ),
            ),
            *const_argument(builder, label, builder.use(callback + "cv"), "wrapper", callback, fail=fail),
        ]

    def name_statements(fail):
        return [
            builder.let(
                "namecv",
                tm.unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("name")), fail),
            ),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("namecv")),
                        builder.module_builder.eval_aspect_string_const(),
                    )
                ),
                fail(label + ": name must be a constant string"),
            ),
        ]

    def context_statements(fail):
        return [
            builder.let(
                "ctxcv",
                tm.unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("ctx")), fail),
            ),
            *const_argument(builder, label, builder.use("ctxcv"), "type", "ctx_t", fail=fail),
        ]

    return [
        tm.gather_let(builder, errors_name),
        tm.part_option(builder, errors_name, callback, tm.bound_type(builder, "wrapper"), callback_statements),
        tm.part_option(builder, errors_name, "namecv", code_value_type(builder), name_statements),
        tm.part_option(builder, errors_name, "ctx_t", eval_type(builder), context_statements),
        tm.fail_gathered(builder, errors_name, tm.fail_return(builder)),
        tm.part_value(builder, callback),
        tm.part_value(builder, "namecv"),
        tm.part_value(builder, "ctx_t"),
    ]


def _record_of(builder, label, bind, fields):
    """Host statements binding `bind_<type|ref|mut|new|take>` to record-llvm.atz's owned record over `fields` (pairs
    of a field name and a host expression of its type), made in the caller's context."""
    return tm.macro_types(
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
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        builder.let(
            "rk",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("argv")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("rk"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument must be " + shape)),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("rk"), "value"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("value", code_value_value(builder, builder.use("argv"))),
                ),
            ),
        ),
    ]


def _name_of(builder, prefix):
    """Host statement binding `name` to `prefix` and the identifier of the constant string `namecv`."""
    return builder.let(
        "name",
        builder.concatenate(
            builder.string(prefix),
            identifier_of(
                builder,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    aspect_of_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("namecv")),
                        builder.module_builder.eval_aspect_string_const(),
                    ),
                    code_value_value(builder, builder.use("namecv")),
                ),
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
    for name in EVENT_BASE + ["pv", "void"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    target.null_let(builder, parts, 1)
    parts.append(
        builder.let(
            "event_t",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("evt"), "new")),
                    builder.record(*[entry(field, builder.use(field)) for field in EVENT_BASE]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    for kind in EVENTS:
        parts.append(
            builder.let(
                "ev_" + kind,
                lower_wrapper(
                    builder,
                    builder.call(
                        builder.lower(builder.field(builder.use("evc"), "new")),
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
        "prec",
        [("ctx", builder.use("ctx_t")), ("data", builder.use("bytes_type")), ("stack", builder.use("bytes_type"))]
        + [(name, builder.use("i32")) for name in json.REGISTERS],
    )
    for name in ["bytes_mut", "u8"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    parts.append(
        builder.let(
            "buf",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("jbuf"), "new")),
                    builder.record(
                        entry("bm", builder.use("bytes_mut")),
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
                    builder.lower(builder.field(builder.use("jpt"), "new")),
                    builder.record(
                        entry("rm", builder.use("prec_mut")),
                        entry("bm", builder.use("bytes_mut")),
                        entry("buf", builder.use("buf")),
                    ),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(builder.let("new_t", _function_type(builder, [builder.use("ctx_t")], builder.use("prec_type"), 1)))
    parts.append(builder.let("next_t", _function_type(builder, [builder.use("prec_mut")], builder.use("event_t"), 1)))
    _dependency(builder, parts, "name", "new", builder.use("new_t"), ["ctx"], _parser_new_body(builder))
    _dependency(builder, parts, "name", "next", builder.use("next_t"), ["p"], _parser_next_body(builder))
    parts.append(
        tm.const_result(
            builder,
            *[(field, builder.use("prec_" + field)) for field in ["type", "ref", "mut"]],
            ("new", builder.use("new")),
            ("next", builder.use("next")),
            (
                "event",
                [("type", builder.use("event_t"))] + [(kind, builder.use("ev_" + kind)) for kind in EVENTS],
            ),
        )
    )
    const_function(
        builder,
        statements,
        "parser_b",
        label,
        body(builder, *parts),
        result=owner_result(
            ("new", "wrapper"),
            ("next", "wrapper"),
            (
                "event",
                ("rec", [("type", "type")] + [(kind, "wrapper") for kind in EVENTS]),
            ),
        ),
        arg=("rec", [("name", "str"), ("read", "wrapper"), ("ctx", "type")]),
    )


# ---- the writer ----


def _writer_piece_body(builder, piece):
    module_depth = BODY_MODULE_DEPTH
    if piece == "clear":
        return builder.module_builder.set(
            builder.field(builder.use("w"), "pending"),
            builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("i32"), module_depth)),
        )
    ops = [
        entry("write", lower_times(builder, builder.use("write"), BODY_HOST)),
        entry("w", builder.use("w")),
    ]
    parameters = WRITER_PIECES[piece]
    if piece != "bool" and parameters:
        ops.append(entry("int", lower_times(builder, builder.use("i32"), module_depth)))
    if parameters == ["s"]:
        ops.append(entry("size", lower_times(builder, builder.use("usize"), module_depth)))
    if parameters == ["v"]:
        ops.append(entry("value", builder.use("v")))
    if parameters != ["s"]:
        return builder.call(
            lower_times(builder, builder.field(builder.use("json"), "write_" + piece), module_depth),
            builder.record(*ops),
        )
    # The view is bound first: json.atz splices `s` wherever it touches the bytes, so it must carry no code.
    ops.append(entry("s", builder.use("sv")))
    call = builder.call(
        lower_times(builder, builder.field(builder.use("json"), "write_" + piece), module_depth), builder.record(*ops)
    )
    return builder.sequence(
        builder.let(
            "sv",
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.tuple(builder.field(builder.use("s"), "data"), builder.field(builder.use("s"), "len")),
                    lower_times(builder, builder.use("pt2"), module_depth),
                ),
                lower_times(builder, builder.use("view"), BODY_HOST),
            ),
        ),
        call,
    )


def _writer_new_body(builder):
    """The writer record over the sink's argument `ctx` (moved in), no comma due."""
    return builder.sequence(
        builder.return_(
            builder.call(
                lower_times(builder, builder.use("wrec_new"), BODY_HOST),
                builder.record(
                    entry("ctx", builder.use("ctx")),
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
    for name in ["pv", "pu8", "i32", "bool", "void", "pt2", "slice_t"]:
        parts.append(builder.let(name, builder.lower(builder.use(name))))
    # The writer: a record owning the sink's argument, with the comma state.
    parts += _record_of(builder, label, "wrec", [("ctx", builder.use("ctx_t")), ("pending", builder.use("i32"))])
    parts.append(
        builder.let(
            "view",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("jview"), "new")),
                    builder.record(*[entry(field, builder.use(field)) for field in VIEW_FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    piece_types = {
        0: [],
        "v": [builder.use("i32")],
        "b": [builder.use("bool")],
        "s": [builder.use("slice_t")],
    }
    _dependency(
        builder,
        parts,
        "name",
        "new",
        _function_type(builder, [builder.use("ctx_t")], builder.use("wrec_type"), 1),
        ["ctx"],
        _writer_new_body(builder),
    )
    # the sink's argument back out of the writer, consuming it (record-llvm.atz's `take`)
    _dependency(
        builder,
        parts,
        "name",
        "into",
        _function_type(builder, [builder.use("wrec_type")], builder.use("ctx_t"), 1),
        ["w"],
        builder.sequence(
            builder.return_(
                builder.call(
                    lower_times(builder, builder.use("wrec_take"), BODY_HOST),
                    builder.tuple(builder.use("w"), builder.string("ctx")),
                )
            )
        ),
    )
    for piece in WRITER_METHODS:
        parameters = WRITER_PIECES.get(piece, [])
        kind = "b" if piece == "bool" else (parameters[0] if parameters else 0)
        _dependency(
            builder,
            parts,
            "name",
            piece,
            _function_type(builder, [builder.use("wrec_mut")] + piece_types[kind], builder.use("void"), 1),
            ["w"] + parameters,
            _writer_piece_body(builder, piece),
        )
    parts.append(
        tm.const_result(
            builder,
            *[(field, builder.use("wrec_" + field)) for field in ["type", "ref", "mut"]],
            ("new", builder.use("new")),
            ("into", builder.use("into")),
            *[(method, builder.use(method)) for method in WRITER_METHODS],
        )
    )
    const_function(
        builder,
        statements,
        "writer_b",
        label,
        body(builder, *parts),
        result=owner_result(
            ("new", "wrapper"), ("into", "wrapper"), *[(method, "wrapper") for method in WRITER_METHODS]
        ),
        arg=("rec", [("name", "str"), ("write", "wrapper"), ("ctx", "type")]),
    )


# ---- a parser over a byte vec and a writer into one ----


# What the inner module (the definitions) yields to the outer one.
INNER_EXPORTS = [
    "lib",
    "lifetimes",
    "parser",
    "writer",
    "read_t",
    "write_t",
    "usize",
    "bytes_type",
    "bytes_ref",
    "src_type",
    "src_new",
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
            "src",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("data", builder.use("pu8")),
                            entry("len", builder.use("usize")),
                            entry("pos", builder.use("usize")),
                        ),
                    )
                ),
            ),
        )
    )
    for field in ["type", "mut", "new"]:
        statements.append(builder.let("src_" + field, builder.field(builder.use("src"), field)))
    statements.append(
        builder.let("sr_read_t", _function_type(builder, [builder.use("src_mut")], builder.use("i32"), 0))
    )
    statements.append(
        builder.let(
            "vw_write_t",
            _function_type(builder, [builder.use("bytes_mut"), builder.use("i32")], builder.use("void"), 0),
        )
    )
    dependency(
        "json_slice_reader_read",
        "sr_read_t",
        ["r"],
        builder.sequence(
            builder.let(
                "b",
                builder.module_builder.as_(builder.number(-1), lower_times(builder, builder.use("i32"), module_depth)),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(
                    builder.field(builder.use("r"), "pos"), builder.field(builder.use("r"), "len")
                ),
                builder.sequence(
                    builder.module_builder.set(
                        builder.use("b"),
                        builder.module_builder.as_(
                            tm.pointer_at(
                                builder, builder.field(builder.use("r"), "data"), builder.field(builder.use("r"), "pos")
                            ),
                            lower_times(builder, builder.use("i32"), module_depth),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("r"), "pos"),
                        builder.module_builder.operator_add(builder.field(builder.use("r"), "pos"), builder.number(1)),
                    ),
                ),
            ),
            builder.return_(builder.use("b")),
        ),
    )
    dependency(
        "json_vec_writer_write",
        "vw_write_t",
        ["v", "b"],
        builder.call(
            builder.field(builder.use("v"), "push"),
            builder.call(
                builder.field(builder.use("b"), "wrap"), lower_times(builder, builder.use("u8"), module_depth)
            ),
        ),
    )


def _over_bytes(builder, statements):
    """In the outer module (the inner one's exports bound): the parser over the slice reader with its lifetime function
    over a byte vec's shared borrow, and the writer into a byte vec."""
    statements.append(
        builder.let(
            "bp",
            builder.call(
                builder.use("parser"),
                builder.record(
                    entry("name", builder.string("bytes")),
                    entry("read", builder.use("json_slice_reader_read")),
                    entry("ctx", builder.use("src_type")),
                ),
            ),
        )
    )
    for field in ["type", "new"]:
        statements.append(builder.let("bp_" + field, builder.field(builder.use("bp"), field)))
    # the parser over a byte vec's shared borrow: the result holds the loan, so the vec outlives the parser and stays
    # unchanged while it reads
    statements.extend(
        lifetime_func_deps(
            builder,
            builder.use("lib"),
            builder.use("lifetimes"),
            "json_bytes_parser_of",
            ["text"],
            ["bytes_ref"],
            "bp_type",
            builder.sequence(
                builder.return_(
                    builder.call(
                        builder.lower(builder.use("bp_new")),
                        builder.call(
                            builder.lower(builder.use("src_new")),
                            builder.record(
                                entry(
                                    "data",
                                    builder.field(
                                        builder.call(builder.field(builder.use("text"), "slice"), builder.tuple()),
                                        "data",
                                    ),
                                ),
                                entry("len", builder.field(builder.use("text"), "len")),
                                entry(
                                    "pos",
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
                    entry(field, builder.field(builder.use("bp"), field))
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
                    entry("ctx", builder.use("bytes_type")),
                ),
            ),
        )
    )


def module(builder):
    target = _Target()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("json", builder.import_local("json", json.FILE)))
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    for prim in ["i32", "usize", "u8", "void", "unit"]:
        statements.append(builder.let(prim, builder.field(builder.use("lib"), prim)))
    statements.append(builder.let("bool", builder.field(builder.use("lib"), "i1")))
    statements.append(builder.let("pv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("void"))))
    statements.append(builder.let("pu8", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("u8"))))
    statements.append(builder.let("ptr_cast", builder.field(builder.use("lib"), "ptr_cast")))
    statements.append(
        builder.let(
            "pt",
            builder.call(
                builder.field(builder.use("lib"), "tuple"),
                builder.tuple(builder.use("i32"), builder.use("pu8"), builder.use("usize"), builder.use("i32")),
            ),
        )
    )
    statements.append(
        builder.let(
            "pt2",
            builder.call(
                builder.field(builder.use("lib"), "tuple"), builder.tuple(builder.use("pu8"), builder.use("usize"))
            ),
        )
    )
    statements.append(builder.let("read_t", _function_type(builder, [builder.use("pv")], builder.use("i32"), 0)))
    statements.append(
        builder.let("write_t", _function_type(builder, [builder.use("pv"), builder.use("i32")], builder.use("void"), 0))
    )
    statements.append(builder.let("bytes", builder.call(builder.field(builder.use("vec"), "type"), builder.use("u8"))))
    for field in ["type", "ref", "mut", "new"]:
        statements.append(builder.let("bytes_" + field, builder.field(builder.use("bytes"), field)))
    statements.append(
        builder.let("slice_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("u8")))
    )
    statements.append(builder.let("slice_t", builder.field(builder.use("slice_r"), "type")))
    statements.append(builder.let("slice_of", builder.field(builder.use("slice_r"), "of")))
    _event_objects(builder, statements, target)
    _buffer_types(builder, statements)
    _parser_const_function(builder, statements, target)
    _writer_const_function(builder, statements, target)
    statements.append(builder.finish(builder.use("d")))
    _readers(builder, statements)
    statements.append(builder.let("parser", builder.field(builder.use("parser_b"), "func")))
    statements.append(builder.let("writer", builder.field(builder.use("writer_b"), "func")))
    statements.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in INNER_EXPORTS])))
    # The const functions are called on the module's own readers and sinks one stage later, as an importer would.
    outer_statements = [builder.let("k1", builder.lower(builder.module_builder.sequence(statements)))]
    for name in INNER_EXPORTS:
        outer_statements.append(builder.let(name, builder.field(builder.use("k1"), name)))
    _over_bytes(builder, outer_statements)
    # every dependency the module's own parsers and writers made compiles (llvm.atz's `deps_check`)
    outer_statements.append(builder.call(builder.field(builder.use("lib"), "deps_check"), builder.tuple()))
    outer_statements.append(
        builder.return_(
            builder.record(
                *[
                    entry(name, builder.use(name))
                    for name in ["parser", "writer", "read_t", "write_t", "bytes_parser", "vec_writer"]
                ]
            )
        )
    )
    return outer_statements
