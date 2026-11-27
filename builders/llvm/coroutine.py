"""Coroutines on the llvm target: `llvm.coroutine_function{module, name, parameters, type, body}` compiles the body
once, like any function, then splits its instruction list at every `suspend` into a state machine over a frame:

- `suspend` (`llvm.suspend`, a callable) is one instruction in the body's list, numbered (its state); `await` (an
  `type_await` value a `coroutine_function` result carries) is a loop at the call site resuming the awaited frame until
  it completes, suspending in between;
- the frame struct (`<symbol>.frame`) holds `state` (i32), the parameters' slots, every other slot of the function live
  across a suspension (accessed in two blocks, the second reachable from the first through a suspension, or mentioned
  other than as a load/store address: its address escapes, so its liveness is not the name's), every register defined in
  one block and used in another reachable from it through a suspension (stored at its definition, reloaded at each use
  outside its block) or read by the drop glue below, and the result; the other slots are the `resume` function's own
  allocas;
- `<symbol>.init(ptr frame, parameters...)` stores the parameters into their frame slots and the state 0;
- a frame is never a register value: `new(parameters...)` (the `type_coroutine_new` value a coroutine's result carries,
  no function of its own) makes a fresh slot of the frame type in the calling function and `init`s it there, and what it
  yields is that place (an unbound slot: a binding adopts it, `addr_of` is its address), so a frame moves only as memory
  (an executor copies the bytes of a frame never resumed into its heap task; once resumed a frame may address itself
  through an escaped slot, so it stays where it is until it is finished or destroyed). Passing, returning, loading or
  storing a whole frame would make the optimizer unpack it leaf by leaf (SROA, then InstCombine superlinear on the
  insertvalue chains: minutes to hours on a large app), so the frame type refuses it: the frame is llvm_ir's
  `type_frame` (a struct-shaped type of its own, `_frame_type`), whose values a binding adopts from `new`'s slot and a
  reference addresses, and nothing else takes: every path into a register (`h_ssa`, `h_operand`: a rebinding, an
  argument, a return, an assignment, a composite part or an aggregate holding a frame) is a compile error
  (`_frame_refuse`), as is a function parameter of the frame type (no parameter binding) and a `new(...)` temporary used
  as a value (bound or addressed, or refused the same way);
- `<symbol>.resume(ptr frame) -> i1` addresses every frame field, dispatches on the state to the label after the
  matching suspension (0: the start; -1 or -2: finished, true at once; anything else: a trap), and runs the body with
  each suspension storing its number and returning false, each return storing the result, the state -1 and returning
  true, and each throw (the body's exception, see exception.py) storing the state -2 and raising. `resume` throws what
  the coroutine's type declares;
- `<symbol>.destroy(ptr frame)` drops what a frame suspended at state `n` holds: the live bindings at that suspension
  (the parameters at state 0), whose drop code (the glue, the compiler's `eval.drop_scope`) was compiled where the
  suspension was, from the scope there: every entry and pending operand, each binding forked first so the body's own
  tracking stands; it then sets the state -2. A finished frame needs nothing. The glue runs no `finally` block: a
  destroy is a drop, not an exit of the body;
- `<symbol>.result(ptr frame) -> ret` moves the result out of a frame at state -1 (a trap otherwise): the frame is then
  at -2, so a result is read once.

`llvm.coroutine_dependency{name, parameters, type, body}` is the same coroutine as dependencies, for a library: the body
compiles at the definition into a builder of its own, and each of the four functions is a function dependency over the
unit `<symbol>.<part>` (its cell), so a module using any of them links it, as a `function_dependency`
(`dependency_definitions`). An aggregate parameter's part places (addresses over its slot, made with the parameter
stores) are made again in `resume` and `destroy`, whose bodies and glue use them; `init` alone holds the stores.

The split is done here, not by LLVM's coroutine passes (`llvm.coro.*`): the frame is a named struct type a caller sizes
at compile time (`allocation_dependency` over `frame_type`), and `destroy` runs the compiler's drop glue per suspension,
which the passes' frame (opaque size, no per-state destroy) does not express.

Nothing schedules anything: a frame and a resume function are the primitive an executor is built on. The frame is the
executor's: `init` assumes a fresh or finished frame (a suspended one must be destroyed first, since its live bindings
are dropped by nothing else), and a frame an `await` loop (`type_await`) waits on through a pointer is not the
awaiter's: destroying the awaiter drops the awaiter's bindings, not that frame, which its owner destroys. A frame a
`call` awaits in place (`type_await_in`, in a binding of the caller's) is the caller's: each suspension of that await
(`type_suspend_in`) has the frame's `destroy` first in its glue, so destroying the caller there destroys the frame, with
whatever it awaits in place in turn, before the caller's own bindings (which it may borrow) drop.
"""

import functools

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    and_bool,
    append_code,
    aspect_of,
    aspect_interface,
    interface_call,
    body,
    bool_type,
    callable_type,
    code_none,
    const_eval_in,
    const_function,
    count_let,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_value_type,
    code_value_value,
    error_code_value,
    function_implementation,
    graft,
    has_aspect,
    host_call,
    host_call_record,
    lowered_interface_call_no_argument,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    lower_wrapper,
    lowered_object_type,
    lowered_type_instance,
    mapped,
    construct,
    construct_with,
    function_module_throws,
    module_must,
    ok_code_value,
    or_bool,
    outer,
    parameter_field,
    push,
    return_method,
    string_type,
    object_type,
    to_string,
    eval_type,
    unwrap_code_value_method,
    xx,
)
from . import exception
from . import llvm_ir

# The const functions `type_definitions` defines (`<name>_definition`), exported by the module.
CONST_FUNCTIONS = ["await_function"]

FRAME = "%fr"


def integer_type(builder):
    return builder.module_builder.types_int()


STATE_DONE = "-1"
STATE_GONE = "-2"


def _llvm_value_type(builder):
    return lowered_object_type(builder, "llvm_value")


def _option_llvm_value_type(builder):
    """The type `option(llvm_value)` at the definition level (the type object, not lowered)."""
    return builder.call(builder.module_builder.types_option(), object_type(builder, "llvm_value"))


def _references_of(builder, value, out):
    """Statement: the register `value` names (its ssa name, or the pointer it lives at) pushed onto `out`."""
    return builder.match_of(
        builder.call_method(value, "source", builder.tuple()),
        "payload",
        None,
        entry("ssa", push(builder, out, builder.use("payload"))),
        entry("memory", push(builder, out, builder.use("payload"))),
        entry("comps", builder.module_builder.panic(builder.string("llvm: composite not materialized"))),
        entry(
            "slot",
            builder.module_builder.panic(
                builder.string("llvm: a composite part read before its binding adopts its slot")
            ),
        ),
    )


def _option_references_of(builder, value_option, out, variable):
    return builder.match_of(
        value_option,
        variable,
        None,
        entry("some", _references_of(builder, builder.use(variable), out)),
        entry("none", builder.sequence()),
    )


def host_definitions(builder, statements):
    """The split's readers of one instruction: `host_coroutine_memory_names` (the names it loads from or stores to),
    `host_coroutine_escapes` (the names it reads any other way: a slot among them has its address taken),
    `host_coroutine_uses` (both), `host_coroutine_definition` (the typed register it defines, as the instruction carries
    it) and `host_coroutine_substitute` (the instruction with its operand registers renamed through a map)."""
    instruction_type = object_type(builder, "instruction")
    names_type = builder.list_type(string_type(builder))
    llvm_ir._function_definition(builder, statements, "host_coroutine_memory_names", instruction_type, names_type)
    llvm_ir._function_definition(builder, statements, "host_coroutine_escapes", instruction_type, names_type)
    llvm_ir._function_definition(builder, statements, "host_coroutine_uses", instruction_type, names_type)
    llvm_ir._function_definition(
        builder, statements, "host_coroutine_definition", instruction_type, _option_llvm_value_type(builder)
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "host_coroutine_substitute",
        builder.record(
            entry("instruction", instruction_type),
            entry("mapping", builder.map_type(string_type(builder), string_type(builder))),
        ),
        instruction_type,
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "host_coroutine_substitute_value",
        builder.record(
            entry("value", object_type(builder, "llvm_value")),
            entry("mapping", builder.map_type(string_type(builder), string_type(builder))),
        ),
        object_type(builder, "llvm_value"),
    )
    out = builder.use("out")

    def references(value):
        return _references_of(builder, value, out)

    function_implementation(
        builder,
        statements,
        "host_coroutine_memory_names",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("arg"), "kind", builder.tuple()),
                "p",
                builder.sequence(),
                entry("load", push(builder, out, parameter_field(builder, "pointer"))),
                entry("store", push(builder, out, parameter_field(builder, "pointer"))),
                entry("atomic_load", push(builder, out, parameter_field(builder, "ptr"))),
                entry("atomic_store", push(builder, out, parameter_field(builder, "ptr"))),
                entry("atomicrmw", push(builder, out, parameter_field(builder, "ptr"))),
                entry("cmpxchg", push(builder, out, parameter_field(builder, "ptr"))),
            ),
            builder.return_(out),
        ),
    )
    function_implementation(
        builder,
        statements,
        "host_coroutine_escapes",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("arg"), "kind", builder.tuple()),
                "p",
                None,
                entry("label", builder.sequence()),
                entry("br", builder.sequence()),
                entry("br_conditional", references(parameter_field(builder, "condition"))),
                entry("switch", references(parameter_field(builder, "value"))),
                entry(
                    "binary_operator",
                    builder.sequence(
                        references(parameter_field(builder, "left")), references(parameter_field(builder, "right"))
                    ),
                ),
                entry(
                    "compare",
                    builder.sequence(
                        references(parameter_field(builder, "left")), references(parameter_field(builder, "right"))
                    ),
                ),
                entry("unary_operator", references(parameter_field(builder, "operand"))),
                entry("convert", references(parameter_field(builder, "operand"))),
                entry("load", builder.sequence()),
                entry("store", references(parameter_field(builder, "value"))),
                entry("atomic_load", builder.sequence()),
                entry("atomic_store", references(parameter_field(builder, "value"))),
                entry("atomicrmw", references(parameter_field(builder, "value"))),
                entry(
                    "cmpxchg",
                    builder.sequence(
                        references(parameter_field(builder, "compare")), references(parameter_field(builder, "new"))
                    ),
                ),
                entry("fence", builder.sequence()),
                entry(
                    "getelementptr",
                    builder.sequence(
                        push(builder, out, parameter_field(builder, "pointer")),
                        builder.foreach(
                            parameter_field(builder, "indices"), "index_value", references(builder.use("index_value"))
                        ),
                    ),
                ),
                entry(
                    "insertvalue",
                    builder.sequence(
                        _option_references_of(builder, parameter_field(builder, "aggregate"), out, "aggregate"),
                        references(parameter_field(builder, "value")),
                    ),
                ),
                entry("extractvalue", references(parameter_field(builder, "aggregate"))),
                entry(
                    "call",
                    builder.sequence(
                        references(parameter_field(builder, "function")),
                        builder.foreach(
                            parameter_field(builder, "arguments"),
                            "call_argument",
                            references(builder.use("call_argument")),
                        ),
                    ),
                ),
                entry(
                    "float_constrained",
                    builder.foreach(
                        parameter_field(builder, "arguments"),
                        "float_argument",
                        references(builder.use("float_argument")),
                    ),
                ),
                entry(
                    "asm",
                    builder.foreach(
                        parameter_field(builder, "arguments"), "asm_argument", references(builder.use("asm_argument"))
                    ),
                ),
                entry("ret", _option_references_of(builder, parameter_field(builder, "value"), out, "return_value")),
                entry("trap", builder.sequence()),
                entry("metadata", builder.sequence()),
                entry("suspend", builder.sequence()),
                entry("throw", references(parameter_field(builder, "exception"))),
                entry(
                    "exception_check",
                    builder.sequence(
                        references(parameter_field(builder, "flag")), references(parameter_field(builder, "exception"))
                    ),
                ),
            ),
            builder.return_(out),
        ),
    )
    function_implementation(
        builder,
        statements,
        "host_coroutine_uses",
        body(
            builder,
            builder.let("out", host_call(builder, "host_coroutine_memory_names", builder.use("arg"))),
            builder.foreach(
                host_call(builder, "host_coroutine_escapes", builder.use("arg")),
                "escaped_name",
                push(builder, out, builder.use("escaped_name")),
            ),
            builder.return_(out),
        ),
    )
    none = builder.option_none(_llvm_value_type(builder))
    some = builder.option_some(_llvm_value_type(builder), parameter_field(builder, "result"))
    function_implementation(
        builder,
        statements,
        "host_coroutine_definition",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call_method(builder.use("arg"), "kind", builder.tuple()),
                    "p",
                    None,
                    entry("label", none),
                    entry("br", none),
                    entry("br_conditional", none),
                    entry("switch", none),
                    entry("store", none),
                    entry("atomic_store", none),
                    entry("fence", none),
                    entry("atomic_load", some),
                    entry("atomicrmw", some),
                    entry("cmpxchg", some),
                    entry("ret", none),
                    entry("trap", none),
                    entry("metadata", none),
                    entry("suspend", none),
                    entry("throw", none),
                    entry("exception_check", none),
                    entry("binary_operator", some),
                    entry("compare", some),
                    entry("unary_operator", some),
                    entry("convert", some),
                    entry("load", some),
                    entry("getelementptr", some),
                    entry("insertvalue", some),
                    entry("extractvalue", some),
                    entry("float_constrained", some),
                    entry("call", parameter_field(builder, "result")),
                    entry("asm", parameter_field(builder, "result")),
                )
            ),
        ),
    )
    mapping = argument(builder, "mapping")

    def substitute_reference(register):
        return builder.if_else(
            builder.call_method(mapping, "has", register), builder.call_method(mapping, "get", register), register
        )

    def substitute_value(value):
        return host_call_record(
            builder, "host_coroutine_substitute_value", entry("value", value), entry("mapping", mapping)
        )

    def substituted_value(value):
        return construct(
            builder,
            "llvm_value",
            entry("type", llvm_ir._value_type_of(builder, value)),
            entry(
                "source",
                builder.match_of(
                    builder.call_method(value, "source", builder.tuple()),
                    "payload",
                    None,
                    entry(
                        "ssa",
                        builder.call(builder.lower_use("source_ssa"), substitute_reference(builder.use("payload"))),
                    ),
                    entry(
                        "memory",
                        builder.call(builder.lower_use("source_memory"), substitute_reference(builder.use("payload"))),
                    ),
                    entry("comps", builder.module_builder.panic(builder.string("llvm: composite not materialized"))),
                    entry(
                        "slot",
                        builder.module_builder.panic(
                            builder.string("llvm: a composite part read before its binding adopts its slot")
                        ),
                    ),
                ),
            ),
            entry("raw_place", builder.call_method(value, "raw_place", builder.tuple())),
        )

    def substitute_option(value_option, variable):
        return builder.match_of(
            value_option,
            variable,
            None,
            entry("some", builder.option_some(_llvm_value_type(builder), substitute_value(builder.use(variable)))),
            entry("none", builder.option_none(_llvm_value_type(builder))),
        )

    def rebuilt(tag, *fields):
        return llvm_ir._instruction_at(
            builder, builder.call_method(argument(builder, "instruction"), "loc", builder.tuple()), tag, *fields
        )

    function_implementation(
        builder,
        statements,
        "host_coroutine_substitute_value",
        body(builder, builder.return_(substituted_value(argument(builder, "value")))),
    )
    function_implementation(
        builder,
        statements,
        "host_coroutine_substitute",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call_method(argument(builder, "instruction"), "kind", builder.tuple()),
                    "p",
                    None,
                    entry("label", argument(builder, "instruction")),
                    entry("br", argument(builder, "instruction")),
                    entry(
                        "br_conditional",
                        rebuilt(
                            "br_conditional",
                            entry("condition", substitute_value(parameter_field(builder, "condition"))),
                            entry("label_true", parameter_field(builder, "label_true")),
                            entry("label_false", parameter_field(builder, "label_false")),
                        ),
                    ),
                    entry(
                        "switch",
                        rebuilt(
                            "switch",
                            entry("value", substitute_value(parameter_field(builder, "value"))),
                            entry("default", parameter_field(builder, "default")),
                            entry("cases", parameter_field(builder, "cases")),
                        ),
                    ),
                    entry(
                        "binary_operator",
                        rebuilt(
                            "binary_operator",
                            entry("result", parameter_field(builder, "result")),
                            entry("operator", parameter_field(builder, "operator")),
                            entry("left", substitute_value(parameter_field(builder, "left"))),
                            entry("right", substitute_value(parameter_field(builder, "right"))),
                        ),
                    ),
                    entry(
                        "compare",
                        rebuilt(
                            "compare",
                            entry("result", parameter_field(builder, "result")),
                            entry("operator", parameter_field(builder, "operator")),
                            entry("left", substitute_value(parameter_field(builder, "left"))),
                            entry("right", substitute_value(parameter_field(builder, "right"))),
                        ),
                    ),
                    entry(
                        "unary_operator",
                        rebuilt(
                            "unary_operator",
                            entry("result", parameter_field(builder, "result")),
                            entry("operator", parameter_field(builder, "operator")),
                            entry("operand", substitute_value(parameter_field(builder, "operand"))),
                        ),
                    ),
                    entry(
                        "convert",
                        rebuilt(
                            "convert",
                            entry("result", parameter_field(builder, "result")),
                            entry("operator", parameter_field(builder, "operator")),
                            entry("operand", substitute_value(parameter_field(builder, "operand"))),
                            entry("to", parameter_field(builder, "to")),
                        ),
                    ),
                    entry(
                        "atomic_load",
                        rebuilt(
                            "atomic_load",
                            entry("result", parameter_field(builder, "result")),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                            entry("ordering", parameter_field(builder, "ordering")),
                            entry("align", parameter_field(builder, "align")),
                        ),
                    ),
                    entry(
                        "atomic_store",
                        rebuilt(
                            "atomic_store",
                            entry("value", substitute_value(parameter_field(builder, "value"))),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                            entry("ordering", parameter_field(builder, "ordering")),
                            entry("align", parameter_field(builder, "align")),
                        ),
                    ),
                    entry(
                        "atomicrmw",
                        rebuilt(
                            "atomicrmw",
                            entry("result", parameter_field(builder, "result")),
                            entry("op", parameter_field(builder, "op")),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                            entry("value", substitute_value(parameter_field(builder, "value"))),
                            entry("ordering", parameter_field(builder, "ordering")),
                            entry("align", parameter_field(builder, "align")),
                        ),
                    ),
                    entry(
                        "cmpxchg",
                        rebuilt(
                            "cmpxchg",
                            entry("result", parameter_field(builder, "result")),
                            entry("aggregate", parameter_field(builder, "aggregate")),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                            entry("compare", substitute_value(parameter_field(builder, "compare"))),
                            entry("new", substitute_value(parameter_field(builder, "new"))),
                            entry("success", parameter_field(builder, "success")),
                            entry("failure", parameter_field(builder, "failure")),
                            entry("align", parameter_field(builder, "align")),
                        ),
                    ),
                    entry("fence", argument(builder, "instruction")),
                    entry(
                        "load",
                        rebuilt(
                            "load",
                            entry("result", parameter_field(builder, "result")),
                            entry("pointer", substitute_reference(parameter_field(builder, "pointer"))),
                        ),
                    ),
                    entry(
                        "store",
                        rebuilt(
                            "store",
                            entry("value", substitute_value(parameter_field(builder, "value"))),
                            entry("pointer", substitute_reference(parameter_field(builder, "pointer"))),
                        ),
                    ),
                    entry(
                        "getelementptr",
                        rebuilt(
                            "getelementptr",
                            entry("result", parameter_field(builder, "result")),
                            entry("base", parameter_field(builder, "base")),
                            entry("pointer", substitute_reference(parameter_field(builder, "pointer"))),
                            entry(
                                "indices",
                                mapped(
                                    builder,
                                    "indices",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "indices"),
                                    "index_value",
                                    substitute_value,
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "insertvalue",
                        rebuilt(
                            "insertvalue",
                            entry("result", parameter_field(builder, "result")),
                            entry("type", parameter_field(builder, "type")),
                            entry("aggregate", substitute_option(parameter_field(builder, "aggregate"), "aggregate")),
                            entry("value", substitute_value(parameter_field(builder, "value"))),
                            entry("index", parameter_field(builder, "index")),
                        ),
                    ),
                    entry(
                        "extractvalue",
                        rebuilt(
                            "extractvalue",
                            entry("result", parameter_field(builder, "result")),
                            entry("aggregate", substitute_value(parameter_field(builder, "aggregate"))),
                            entry("index", parameter_field(builder, "index")),
                        ),
                    ),
                    entry(
                        "call",
                        rebuilt(
                            "call",
                            entry("result", parameter_field(builder, "result")),
                            entry("function", substitute_value(parameter_field(builder, "function"))),
                            entry(
                                "arguments",
                                mapped(
                                    builder,
                                    "call_arguments",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "arguments"),
                                    "call_argument",
                                    substitute_value,
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "float_constrained",
                        rebuilt(
                            "float_constrained",
                            entry("result", parameter_field(builder, "result")),
                            entry("name", parameter_field(builder, "name")),
                            entry("return_type", parameter_field(builder, "return_type")),
                            entry(
                                "arguments",
                                mapped(
                                    builder,
                                    "float_arguments",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "arguments"),
                                    "float_argument",
                                    substitute_value,
                                ),
                            ),
                            entry("metadata", parameter_field(builder, "metadata")),
                        ),
                    ),
                    entry(
                        "asm",
                        rebuilt(
                            "asm",
                            entry("result", parameter_field(builder, "result")),
                            entry("return_type", parameter_field(builder, "return_type")),
                            entry("callee", parameter_field(builder, "callee")),
                            entry(
                                "arguments",
                                mapped(
                                    builder,
                                    "asm_arguments",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "arguments"),
                                    "asm_argument",
                                    substitute_value,
                                ),
                            ),
                            entry("indirect", parameter_field(builder, "indirect")),
                        ),
                    ),
                    entry(
                        "ret",
                        rebuilt(
                            "ret", entry("value", substitute_option(parameter_field(builder, "value"), "return_value"))
                        ),
                    ),
                    entry("trap", argument(builder, "instruction")),
                    entry("metadata", argument(builder, "instruction")),
                    entry("suspend", argument(builder, "instruction")),
                    entry(
                        "throw",
                        rebuilt("throw", entry("exception", substitute_value(parameter_field(builder, "exception")))),
                    ),
                    entry(
                        "exception_check",
                        rebuilt(
                            "exception_check",
                            entry("flag", substitute_value(parameter_field(builder, "flag"))),
                            entry("exception", substitute_value(parameter_field(builder, "exception"))),
                        ),
                    ),
                )
            ),
        ),
    )


def suspend_instruction(builder, loc_, state_number):
    return construct(
        builder,
        "instruction",
        entry(
            "kind", builder.call(builder.lower_use("instruction_suspend"), builder.record(entry("state", state_number)))
        ),
        entry("loc", builder.option_some(target_builder.loc_type(builder), loc_)),
    )


def _empty(builder, type_):
    """Host expression: the empty value of `type_`, what lowering its wrapper into a body yields."""
    return builder.call(builder.eval_builtin("value_empty"), type_)


def glue_of(builder, xx_, loc_):
    """Host expression: the drop glue of the scope of `xx_` (an `eresult(code)`): the compiler's `eval.drop_scope`,
    every live entry (forked, so the body's own tracking stands) and pending operand dropped, innermost first, no
    `finally` block."""
    return builder.call(
        builder.eval_builtin("drop_scope"),
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("fork", builder.boolean(True))),
    )


def pre_body(builder, unwrap):
    """Statements of the function compile before a coroutine body compiles: `glue0`, the drop glue of the start
    (the parameters)."""
    return [builder.let("glue0", unwrap(glue_of(builder, builder.use("body_context"), builder.use("loc"))))]


def callee_function_type(builder, callee):
    """Host expression: the function type of the callable type `callee`, a declared function (a global naming its
    symbol) or a function dependency."""
    return builder.if_else(
        has_aspect(builder, xx(builder), callee, "type_function_dependency_interface"),
        aspect_call(builder, xx(builder), callee, "type_function_dependency_interface", "type"),
        aspect_call(builder, xx(builder), callee, "aspect_global", "base"),
    )


def type_definitions(builder, statements):
    """`type_suspend` (its call takes the drop glue of the scope there, numbers the suspension and is the `suspend`
    instruction, no value), `type_suspend_in{destroy}` (the suspension of an await in place: its call on the awaited
    frame's pointer is a suspension whose glue destroys that frame first) and `type_await{resume, result}` (over the two
    function types naming a coroutine's `resume` and `result` symbols, equal to another `await` over the same two:
    its call on a frame pointer resumes that frame until it completes, suspending after each step, then yields its
    result; it throws what `resume` throws)."""

    def grafted_value(name):
        return graft(builder, code_value_of(builder, code_none(builder, loc(builder)), builder.use(name)))

    def suspension(instructions, glue):
        """Host statements of a suspension's call: the live scope checked (values.atz's `suspend_check`: a binding
        that may not stay live across a suspension, a mutex guard, is refused), then the instructions `instructions` (a
        host
        list) and the `suspend` instruction, numbered, with `glue` (a code) its drop glue."""
        return [
            target_builder.unwrap_method(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "suspend_check")),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                ),
                builder.module_builder.types_code_value(),
            ),
            builder.let("module", llvm_ir._current_module(builder)),
            builder.let("state_number", builder.call_method(builder.use("module"), "fresh_number", builder.tuple())),
            builder.call_method(
                builder.call_method(builder.use("module"), "suspends", builder.tuple()),
                "put",
                builder.tuple(to_string(builder, builder.use("state_number")), glue),
            ),
            push(builder, instructions, suspend_instruction(builder, loc(builder), builder.use("state_number"))),
            builder.return_(
                ok_code_value(builder, code_value_no_value(builder, llvm_ir._code_of(builder, instructions)))
            ),
        ]

    callable_type(
        builder,
        statements,
        "type_suspend",
        builder.string("suspend"),
        [],
        None,
        "binding_empty_value",
        [
            builder.let("out", llvm_ir._instructions_new(builder)),
            *suspension(
                builder.use("out"), unwrap_code_value_method(builder, glue_of(builder, xx(builder), loc(builder)))
            ),
        ],
    )
    # The awaited frame is destroyed before the awaiter's bindings drop: it may borrow them (a `call` lends its
    # arguments for the await).
    callable_type(
        builder,
        statements,
        "type_suspend_in",
        builder.string("suspend in an await in place"),
        [("destroy", eval_type(builder))],
        lambda other: is_equal(
            builder,
            xx(builder),
            inner_field(builder, "destroy"),
            aspect_call(builder, xx(builder), other, "type_suspend_in_interface", "destroy"),
        ),
        "binding_empty_value",
        [
            builder.let("destroy_value", _empty(builder, inner_field(builder, "destroy"))),
            builder.let(
                "frame_value",
                code_value_of(
                    builder, code_none(builder, loc(builder)), code_value_value(builder, argument(builder, "argument"))
                ),
            ),
            builder.let(
                "destroy_call",
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            builder.call(grafted_value("destroy_value"), graft(builder, builder.use("frame_value")))
                        ),
                    ),
                ),
            ),
            builder.let("glue_instructions", llvm_ir._instructions_new(builder)),
            append_code(
                builder, builder.use("glue_instructions"), code_value_code(builder, builder.use("destroy_call"))
            ),
            append_code(
                builder,
                builder.use("glue_instructions"),
                unwrap_code_value_method(builder, glue_of(builder, xx(builder), loc(builder))),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            *suspension(builder.use("out"), llvm_ir._code_of(builder, builder.use("glue_instructions"))),
        ],
    )

    def empty(type_):
        return _empty(builder, type_)

    def same_await(other):
        return and_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "resume"),
                aspect_call(builder, xx(builder), other, "type_await_interface", "resume"),
            ),
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "result"),
                aspect_call(builder, xx(builder), other, "type_await_interface", "result"),
            ),
        )

    def values_aspect(name):
        return builder.lower(builder.field(builder.use("values"), name))

    def throws_of(resume):
        return lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "throws",
            aspect_of(builder, xx(builder), callee_function_type(builder, resume), "aspect_function"),
        )

    def await_loop(frame, suspend_argument):
        """Host statement: the staged loop resuming the frame at the pointer `frame` (a host variable holding a code
        value; grafted, so never an expression of host code) until it completes,
        suspending after each step (`suspend_value` called on `suspend_argument`, a staged expression over the pointer
        `frame`), then its result (`resume_value`, `result_value`, `suspend_value` bound)."""
        return builder.return_(
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.sequence(
                        builder.let("frame", graft(builder, frame)),
                        builder.module_builder.labeled(
                            "await_loop",
                            builder.module_builder.loop(
                                builder.sequence(
                                    builder.if_only(
                                        builder.call(grafted_value("resume_value"), builder.use("frame")),
                                        builder.module_builder.return_label("await_loop"),
                                    ),
                                    builder.call(grafted_value("suspend_value"), suspend_argument),
                                )
                            ),
                        ),
                        builder.return_(builder.call(grafted_value("result_value"), builder.use("frame"))),
                    )
                ),
            )
        )

    def await_values(suspend):
        """Host statements binding `resume_value`, `result_value` and `suspend_value` (the empty value of the suspension
        type `suspend`, a host expression)."""
        return [
            builder.let("resume_value", empty(inner_field(builder, "resume"))),
            builder.let("result_value", empty(inner_field(builder, "result"))),
            builder.let("suspend_value", empty(builder.module_builder.as_(suspend, eval_type(builder)))),
        ]

    callable_type(
        builder,
        statements,
        "type_await",
        builder.string("await"),
        [("resume", eval_type(builder)), ("result", eval_type(builder))],
        same_await,
        "binding_empty_value",
        [
            *await_values(construct_with(builder, "type_suspend", builder.tuple())),
            await_loop(argument(builder, "argument"), builder.tuple()),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `type_await_in{resume, result, destroy}`: the same await of a frame given as its place (a binding of the frame by
    # value, in memory), what a coroutine's `call` awaits the frame it makes with. The frame is the awaiter's: its
    # suspensions (`type_suspend_in`) destroy it with the awaiter, which a destroy of the awaiter reaches there.
    callable_type(
        builder,
        statements,
        "type_await_in",
        builder.string("await in place"),
        [("resume", eval_type(builder)), ("result", eval_type(builder)), ("destroy", eval_type(builder))],
        lambda other: and_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "resume"),
                aspect_call(builder, xx(builder), other, "type_await_in_interface", "resume"),
            ),
            and_bool(
                builder,
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "result"),
                    aspect_call(builder, xx(builder), other, "type_await_in_interface", "result"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "destroy"),
                    aspect_call(builder, xx(builder), other, "type_await_in_interface", "destroy"),
                ),
            ),
        ),
        "binding_empty_value",
        [
            builder.let("frame_place", llvm_ir._llvm_value_of(builder, argument(builder, "argument"))),
            builder.if_only(
                builder.not_(llvm_ir._value_is_memory(builder, builder.use("frame_place"))),
                return_method(
                    builder, error_code_value(builder, loc(builder), "await in place: the frame is not in memory")
                ),
            ),
            builder.let(
                "frame_pointer_type",
                builder.call_method(
                    lowered_interface_call_no_argument(
                        builder,
                        "aspect_function",
                        "parameters",
                        aspect_of(
                            builder,
                            xx(builder),
                            callee_function_type(builder, inner_field(builder, "resume")),
                            "aspect_function",
                        ),
                    ),
                    "get",
                    builder.int_of(0),
                ),
            ),
            builder.let(
                "frame_pointer",
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "argument")),
                    llvm_ir._llvm_value_new(
                        builder,
                        builder.use("frame_pointer_type"),
                        llvm_ir._value_memory(builder, builder.use("frame_place")),
                    ),
                ),
            ),
            *await_values(construct(builder, "type_suspend_in", entry("destroy", inner_field(builder, "destroy")))),
            await_loop(builder.use("frame_pointer"), builder.use("frame")),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )

    def frame_arguments_body():
        """The module function `coroutine_frame_arguments`: the call's arguments as code values: the argument itself
        when the callee takes `single_count` parameters (`parameter_types`), else its tuple's parts."""
        return body(
            builder,
            builder.let("parameter_types", argument(builder, "parameter_types")),
            builder.let("elements", builder.list_new(target_builder.code_value_type(builder))),
            builder.if_else(
                builder.equal(builder.field(builder.use("parameter_types"), "len"), argument(builder, "single_count")),
                builder.push(builder.use("elements"), argument(builder, "argument")),
                builder.sequence(
                    builder.let(
                        "tuple_parts",
                        target_builder.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "argument")),
                    ),
                    builder.if_only(
                        builder.field(builder.use("tuple_parts"), "is_some"),
                        builder.foreach(
                            builder.field(builder.use("tuple_parts"), "value"),
                            "part_result",
                            builder.match_eresult(
                                builder.use("part_result"),
                                "__part",
                                builder.push(builder.use("elements"), builder.use("__part")),
                                builder.sequence(),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("elements")),
        )

    def frame_argument_statements(callee, single_count):
        """Host statements binding `parameter_types` (the parameters of the callable type `callee`, a host expression)
        and `elements` (the call's arguments as code values: the argument itself when the callee takes `single_count`
        parameters, else its tuple's parts)."""
        return [
            builder.let(
                "parameter_types",
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function",
                    "parameters",
                    aspect_of(builder, xx(builder), callee_function_type(builder, callee), "aspect_function"),
                ),
            ),
            builder.let(
                "elements",
                target_builder.module_function_call(
                    builder,
                    target_builder.module_function(
                        builder,
                        "coroutine_frame_arguments",
                        [
                            ("xx", functools.partial(target_builder.xx_type, builder)),
                            ("loc", functools.partial(target_builder.loc_type, builder)),
                            ("argument", functools.partial(target_builder.code_value_type, builder)),
                            ("parameter_types", lambda: builder.list_type(target_builder.eval_type(builder))),
                            ("single_count", functools.partial(target_builder.int_type, builder)),
                        ],
                        lambda: builder.list_type(target_builder.code_value_type(builder)),
                        frame_arguments_body,
                    ),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("argument", argument(builder, "argument")),
                    entry("parameter_types", builder.use("parameter_types")),
                    entry("single_count", builder.int_of(single_count)),
                ),
            ),
        ]

    def escape_errors_body():
        """The module function `coroutine_escape_errors`: the errors of `escape_check_statements`."""
        return body(
            builder,
            builder.let("elements", argument(builder, "elements")),
            builder.let("parameter_types", argument(builder, "parameter_types")),
            target_builder.gather_let(builder, "__escape_errors"),
            count_let(builder, "element_index"),
            builder.foreach(
                builder.use("elements"),
                "element",
                builder.sequence(
                    builder.let(
                        "parameter_index",
                        builder.module_builder.operator_add(
                            builder.field(builder.use("element_index"), "value"), argument(builder, "offset")
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.module_builder.operator_lt(
                                builder.use("parameter_index"), builder.field(builder.use("parameter_types"), "len")
                            ),
                            and_bool(
                                builder,
                                code_value_has_value(builder, builder.use("element")),
                                target_builder.has_aspect_type(
                                    builder,
                                    xx(builder),
                                    builder.call_method(
                                        builder.use("parameter_types"), "get", builder.use("parameter_index")
                                    ),
                                    values_aspect("under_aspect"),
                                ),
                            ),
                        ),
                        builder.if_else(
                            target_builder.has_aspect_type(
                                builder,
                                xx(builder),
                                code_value_value_type(builder, builder.use("element")),
                                values_aspect("escape_aspect"),
                            ),
                            builder.match_eresult(
                                interface_call(
                                    builder,
                                    values_aspect("escape_aspect"),
                                    "escape",
                                    target_builder.aspect_of_type(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("element")),
                                        values_aspect("escape_aspect"),
                                    ),
                                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                                ),
                                "__escapes",
                                builder.sequence(),
                                builder.foreach(
                                    builder.use("__escapes"),
                                    "__escape",
                                    builder.push(builder.use("__escape_errors"), builder.use("__escape")),
                                ),
                            ),
                            # not a reference: the parameter would take the address of the caller's place
                            builder.if_only(
                                builder.not_(
                                    target_builder.has_aspect_type(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("element")),
                                        values_aspect("under_aspect"),
                                    )
                                ),
                                builder.sequence(
                                    *target_builder.error_push(
                                        builder,
                                        "__escape_errors",
                                        builder.concatenate(
                                            builder.string(
                                                "borrow: a coroutine frame made by new or init can be spawned or"
                                                " stored, so it cannot hold the address of the caller's "
                                            ),
                                            target_builder.type_description(
                                                builder, code_value_value_type(builder, builder.use("element"))
                                            ),
                                            builder.string(
                                                ": await the coroutine in place (its call), which lends it for the"
                                                " await"
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("element_index"), "value")),
                ),
            ),
            builder.return_(builder.use("__escape_errors")),
        )

    def escape_check_statements(offset):
        """Host statements refusing (the gathered errors `__escape_errors`) an argument in `elements` that a reference
        parameter of `parameter_types` (one with values.atz's `under_aspect`: a borrow type; element `i` converts to
        parameter `i + offset`) would keep in the frame while it refers to the caller's places: (a) a reference the
        borrow checker tracks (values.atz's `escape_aspect` refuses: nothing bounds how long the frame holds its root),
        or (b) an argument that is no reference (no `under_aspect`: an owned binding, which the call's conversion to the
        parameter borrows; a plain value converts to no borrow type at all), whose address the frame would hold. A
        reference without a root (a raw handle as a borrow: lifetimes_sys's `unchecked`) is kept as it is, and a raw
        pointer parameter (`pointer(T)`, no `under_aspect`) is not a reference the check sees: a pointer is the unsafe
        hatch of the sys layers, for `new` and `init` as for every other call."""
        return [
            builder.let(
                "__escape_errors",
                target_builder.module_function_call(
                    builder,
                    target_builder.module_function(
                        builder,
                        "coroutine_escape_errors",
                        [
                            ("xx", functools.partial(target_builder.xx_type, builder)),
                            ("loc", functools.partial(target_builder.loc_type, builder)),
                            ("elements", lambda: builder.list_type(target_builder.code_value_type(builder))),
                            ("parameter_types", lambda: builder.list_type(eval_type(builder))),
                            ("offset", functools.partial(target_builder.int_type, builder)),
                        ],
                        functools.partial(target_builder.errors_type, builder),
                        escape_errors_body,
                    ),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("elements", builder.use("elements")),
                    entry("parameter_types", builder.use("parameter_types")),
                    entry("offset", builder.int_of(offset)),
                ),
            ),
            target_builder.fail_gathered(builder, "__escape_errors", target_builder.fail_return(builder)),
        ]

    def made_type():
        """The record `coroutine_new_frame` yields: the frame made, its pointer type and its slot."""
        return builder.record(
            entry("frame", target_builder.code_value_type(builder)),
            entry("frame_pointer_type", eval_type(builder)),
            entry("slot", target_builder.string_type(builder)),
        )

    def new_frame_body():
        """The body of `coroutine_new_frame` (`new_frame_statements`)."""
        tuple_code = builder.if_else(
            builder.equal(builder.field(builder.use("parameter_types"), "len"), builder.int_of(2)),
            code_none(builder, loc(builder)),
            code_value_code(builder, argument(builder, "argument")),
        )
        return body(
            builder,
            builder.let("parameter_types", argument(builder, "parameter_types")),
            builder.let("elements", argument(builder, "elements")),
            builder.let(
                "frame_pointer_type", builder.call_method(builder.use("parameter_types"), "get", builder.int_of(0))
            ),
            builder.let(
                "frame_type",
                aspect_call(builder, xx(builder), builder.use("frame_pointer_type"), "aspect_pointer", "pointee"),
            ),
            builder.let(
                "slot",
                builder.call_method(
                    llvm_ir._current_module_in(builder, made_type()), "slot", builder.use("frame_type")
                ),
            ),
            builder.let(
                "init_elements",
                builder.list_new(
                    target_builder.code_value_type(builder),
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        llvm_ir._llvm_value_new(builder, builder.use("frame_pointer_type"), builder.use("slot")),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("elements"),
                "argument_element",
                builder.push(builder.use("init_elements"), builder.use("argument_element")),
            ),
            builder.let("init_element_types", builder.list_new(eval_type(builder))),
            builder.let("init_element_keys", builder.list_new(builder.module_builder.types_constkey())),
            count_let(builder, "new_argument_index"),
            builder.foreach(
                builder.use("init_elements"),
                "init_element",
                builder.sequence(
                    builder.push(
                        builder.use("init_element_types"), code_value_value_type(builder, builder.use("init_element"))
                    ),
                    builder.push(
                        builder.use("init_element_keys"),
                        target_builder.index_key(builder, builder.field(builder.use("new_argument_index"), "value")),
                    ),
                    builder.increment(builder.field(builder.use("new_argument_index"), "value")),
                ),
            ),
            builder.let(
                "init_tuple_type",
                llvm_ir._composite_type(
                    builder,
                    builder.use("init_element_types"),
                    builder.use("init_element_keys"),
                    llvm_ir._held_new(builder),
                ),
            ),
            builder.let("init_value", empty(argument(builder, "init"))),
            # a callee of one parameter takes its argument itself (a coroutine without parameters: the pointer
            # alone, carrying the argument's code), any other the tuple
            builder.let(
                "init_tuple",
                builder.if_else(
                    builder.equal(builder.field(builder.use("parameter_types"), "len"), builder.int_of(1)),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "argument")),
                        llvm_ir._llvm_value_new(builder, builder.use("frame_pointer_type"), builder.use("slot")),
                    ),
                    code_value_of(
                        builder,
                        tuple_code,
                        llvm_ir._llvm_value_components(
                            builder, builder.use("init_tuple_type"), builder.use("init_elements")
                        ),
                    ),
                ),
            ),
            builder.let(
                "init_call",
                target_builder.unwrap_method(
                    builder,
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            builder.call(grafted_value("init_value"), graft(builder, builder.use("init_tuple")))
                        ),
                    ),
                    made_type(),
                ),
            ),
            builder.let(
                "__new_frame",
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("init_call")),
                    llvm_ir._llvm_value_slot(builder, builder.use("frame_type"), builder.use("slot")),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    made_type(),
                    builder.record(
                        entry("frame", builder.use("__new_frame")),
                        entry("frame_pointer_type", builder.use("frame_pointer_type")),
                        entry("slot", builder.use("slot")),
                    ),
                )
            ),
        )

    def new_frame_statements(init_type):
        """Host statements (after `frame_argument_statements(_, 2)`: `parameter_types` are `init`'s parameters,
        `elements` the coroutine's arguments) binding `__new_frame` to the frame made: a fresh slot of the frame type
        (the pointee of `init`'s first parameter) in the current function, `init` (the callable type `init_type`) called
        on its address and the arguments (a tuple the call converts to the parameters as any call does: a borrow passed
        is reborrowed, the argument borrows held for the call), and the value that slot (unbound: a binding adopts it,
        `addr_of` is its address; a frame is never a register value, see the module docstring). Inside a coroutine body
        the slot's address escapes into the call, so the split keeps it in the parent frame. Made by the module function
        `coroutine_new_frame`, which also yields the frame's pointer type and slot (bound as `frame_pointer_type`,
        `slot`)."""
        return [
            builder.let(
                "__new_frame_made",
                target_builder.unwrap_code_value_method(
                    builder,
                    target_builder.module_function_call(
                        builder,
                        target_builder.module_function(
                            builder,
                            "coroutine_new_frame",
                            [
                                ("xx", functools.partial(target_builder.xx_type, builder)),
                                ("loc", functools.partial(target_builder.loc_type, builder)),
                                ("argument", functools.partial(target_builder.code_value_type, builder)),
                                ("parameter_types", lambda: builder.list_type(eval_type(builder))),
                                ("elements", lambda: builder.list_type(target_builder.code_value_type(builder))),
                                ("init", functools.partial(eval_type, builder)),
                            ],
                            lambda: builder.call(builder.module_builder.types_eresult(), made_type()),
                            new_frame_body,
                        ),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", argument(builder, "argument")),
                        entry("parameter_types", builder.use("parameter_types")),
                        entry("elements", builder.use("elements")),
                        entry("init", init_type),
                    ),
                ),
            ),
            builder.let("__new_frame", builder.field(builder.use("__new_frame_made"), "frame")),
            builder.let("frame_pointer_type", builder.field(builder.use("__new_frame_made"), "frame_pointer_type")),
            builder.let("slot", builder.field(builder.use("__new_frame_made"), "slot")),
        ]

    # `type_call{init, resume, result, destroy}`: a coroutine's `call`, the coroutine awaited in place on the call's
    # argument (as Rust's `f(args).await`): a frame made in a binding of the caller's (`new_frame_statements` over
    # `init`, unchecked: the call lends), awaited there (`type_await_in`), its result. The arguments convert to the
    # parameters at `init` as a call's do, so a borrow passed is reborrowed for the call, and the call lasts until the
    # await completes: the caller, suspended meanwhile, has its borrow back after it. The frame never leaves the call,
    # so nothing it holds outlives it: a destroy of the caller while the await is suspended destroys the frame first
    # (`type_suspend_in`).
    callable_type(
        builder,
        statements,
        "type_call",
        builder.string("awaited call"),
        [
            ("init", eval_type(builder)),
            ("resume", eval_type(builder)),
            ("result", eval_type(builder)),
            ("destroy", eval_type(builder)),
        ],
        lambda other: and_bool(
            builder,
            and_bool(
                builder,
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "init"),
                    aspect_call(builder, xx(builder), other, "type_call_interface", "init"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "destroy"),
                    aspect_call(builder, xx(builder), other, "type_call_interface", "destroy"),
                ),
            ),
            and_bool(
                builder,
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "resume"),
                    aspect_call(builder, xx(builder), other, "type_call_interface", "resume"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "result"),
                    aspect_call(builder, xx(builder), other, "type_call_interface", "result"),
                ),
            ),
        ),
        "binding_empty_value",
        [
            *frame_argument_statements(inner_field(builder, "init"), 2),
            *new_frame_statements(inner_field(builder, "init")),
            builder.let(
                "await_here_value",
                empty(
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "type_await_in",
                            entry("resume", inner_field(builder, "resume")),
                            entry("result", inner_field(builder, "result")),
                            entry("destroy", inner_field(builder, "destroy")),
                        ),
                        eval_type(builder),
                    )
                ),
            ),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.module_builder.labeled(
                            "__call_await",
                            builder.sequence(
                                builder.let("__call_frame", graft(builder, builder.use("__new_frame"))),
                                builder.module_builder.return_to(
                                    "__call_await",
                                    builder.call(grafted_value("await_here_value"), builder.use("__call_frame")),
                                ),
                            ),
                        )
                    ),
                )
            ),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `type_coroutine_in{function}`: a coroutine's `init` (`function`), refusing what a reference parameter would keep
    # in the frame of the caller's (`escape_check_statements`): a frame can be spawned or stored, outliving what it
    # borrows; `call` lends a borrow for the await instead.
    callable_type(
        builder,
        statements,
        "type_coroutine_in",
        builder.string("coroutine frame init"),
        [("function", eval_type(builder))],
        lambda other: is_equal(
            builder,
            xx(builder),
            inner_field(builder, "function"),
            aspect_call(builder, xx(builder), other, "type_coroutine_in_interface", "function"),
        ),
        "binding_empty_value",
        [
            *frame_argument_statements(inner_field(builder, "function"), 1),
            *escape_check_statements(0),
            builder.let("function_value", empty(inner_field(builder, "function"))),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.call(grafted_value("function_value"), graft(builder, argument(builder, "argument")))
                    ),
                )
            ),
        ],
    )
    # `type_coroutine_new{function}`: a coroutine's `new` over its `init` (`function`): the same check on the
    # coroutine's arguments (element `i` is `init`'s parameter `i + 1`, after the frame pointer), then the frame made in
    # a fresh slot of the calling function (`new_frame_statements`), the value being that place.
    callable_type(
        builder,
        statements,
        "type_coroutine_new",
        builder.string("coroutine frame constructor"),
        [("function", eval_type(builder))],
        lambda other: is_equal(
            builder,
            xx(builder),
            inner_field(builder, "function"),
            aspect_call(builder, xx(builder), other, "type_coroutine_new_interface", "function"),
        ),
        "binding_empty_value",
        [
            *frame_argument_statements(inner_field(builder, "function"), 2),
            *escape_check_statements(1),
            *new_frame_statements(inner_field(builder, "function")),
            builder.return_(ok_code_value(builder, builder.use("__new_frame"))),
        ],
    )
    # `type_coroutine_box{function, dependency}`: the boxing of a coroutine (coroutine_dynamic_llvm.atz,
    # `host_coroutine_box`): the frame made in a fresh slot of the calling function over the coroutine's `init`
    # (`function`, the function a checked `type_coroutine_in` holds; the arguments convert at `init` as a call's do),
    # then `dependency` (a function over the frame's pointer: the block allocation moving the bytes) called on the
    # slot's address; its value. No escape check (`escape_check_statements`): the box's call is a lifetime function
    # (lifetimes.atz's `call_of`) whose owned result holds a loan on every argument borrowed for the call, and both
    # halves of the check are borrows the call makes: (a) a tracked reference argument is reborrowed into the parameter,
    # (b) an owned binding passed to a reference parameter is borrowed by the conversion; either loan moves to the
    # dynamic value, which cannot outlive its roots. What the check does not see for `new` and `init` it does not see
    # here either: a raw pointer parameter (no `under_aspect`) is the sys layers' unsafe hatch, bounded by nothing.
    callable_type(
        builder,
        statements,
        "type_coroutine_box",
        builder.string("coroutine box"),
        [("function", eval_type(builder)), ("dependency", eval_type(builder))],
        lambda other: and_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "function"),
                aspect_call(builder, xx(builder), other, "type_coroutine_box_interface", "function"),
            ),
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "dependency"),
                aspect_call(builder, xx(builder), other, "type_coroutine_box_interface", "dependency"),
            ),
        ),
        "binding_empty_value",
        [
            *frame_argument_statements(inner_field(builder, "function"), 2),
            *new_frame_statements(inner_field(builder, "function")),
            builder.let("dependency_value", empty(inner_field(builder, "dependency"))),
            builder.let(
                "__frame_pointer",
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("__new_frame")),
                    llvm_ir._llvm_value_new(builder, builder.use("frame_pointer_type"), builder.use("slot")),
                ),
            ),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.call(grafted_value("dependency_value"), graft(builder, builder.use("__frame_pointer")))
                    ),
                )
            ),
        ],
    )

    await_function_definition(builder, statements)


def await_function_definition(builder, statements):
    """`llvm.await_function{resume, result}`: the `await` of any pair of functions (declared functions or function
    dependencies) over one pointer, `resume(ptr) -> i1`
    (true once complete) and `result(ptr) -> T` (read once complete), what a coroutine's `await` is over its own
    two: anything driven by polling (an executor's pending operation) is awaited like a coroutine frame. The
    functions' code (a dependency's) comes along with the value."""
    name = "llvm.await_function"

    def field_code_value(binding, key):
        return [
            builder.let(
                binding,
                unwrap_code_value_method(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string(key))
                ),
            ),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use(binding))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": " + key + " has no value")),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        has_aspect(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use(binding)),
                            "type_function_dependency_interface",
                        ),
                        and_bool(
                            builder,
                            has_aspect(
                                builder,
                                xx(builder),
                                code_value_value_type(builder, builder.use(binding)),
                                "aspect_global",
                            ),
                            has_aspect(
                                builder,
                                xx(builder),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, builder.use(binding)),
                                    "aspect_global",
                                    "base",
                                ),
                                "aspect_function",
                            ),
                        ),
                    )
                ),
                return_method(
                    builder, error_code_value(builder, loc(builder), name + ": " + key + " must be a function")
                ),
            ),
        ]

    const_function(
        builder,
        statements,
        "await_function_definition",
        name,
        body(
            builder,
            builder.let("argument_value", argument(builder, "argument")),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
            ),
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
                return_method(
                    builder, error_code_value(builder, loc(builder), name + ": argument must be {resume, result}")
                ),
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
                        entry("value", code_value_value(builder, builder.use("argument_value"))),
                    ),
                ),
            ),
            *field_code_value("resume_code_value", "resume"),
            *field_code_value("result_code_value", "result"),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("resume_code_value"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result_code_value"))),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        llvm_ir._code_of(builder, builder.use("out")),
                        _empty(
                            builder,
                            builder.module_builder.as_(
                                construct(
                                    builder,
                                    "type_await",
                                    entry("resume", code_value_value_type(builder, builder.use("resume_code_value"))),
                                    entry("result", code_value_value_type(builder, builder.use("result_code_value"))),
                                ),
                                eval_type(builder),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def result_type(builder):
    """`coroutine_at`'s result: the frame type, the four functions' symbols and their types."""
    return builder.record(
        entry("frame_type", eval_type(builder)),
        entry("init", string_type(builder)),
        entry("resume", string_type(builder)),
        entry("destroy", string_type(builder)),
        entry("result", string_type(builder)),
        entry("init_type", eval_type(builder)),
        entry("resume_type", eval_type(builder)),
        entry("destroy_type", eval_type(builder)),
        entry("result_type", eval_type(builder)),
        entry("throws", bool_type(builder)),
        entry("returns", bool_type(builder)),
        entry("parameters", builder.list_type(eval_type(builder))),
        entry("return_type", eval_type(builder)),
    )


def function_type(builder, parameters, result, throws):
    return construct(
        builder,
        "type_function",
        entry("parameters", parameters),
        entry("return_type", result),
        entry("variadic", builder.boolean(False)),
        entry("throws", throws),
    )


def split_tail(builder, ok_type):
    """`coroutine_at`'s end (after the body compile: `out` its instructions, `prelude_instructions` the parameter
    stores, `signature` the parameter signature, `slot_start` the first slot index, `glue0` the start's drop glue,
    `throws` the
    coroutine's exception type, `suspends` the drop glue by suspension): the frame type, the functions defined."""
    loc_ = builder.use("loc")
    i32 = builder.use("i32")
    i1 = builder.use("i1")
    llvm_module = outer(builder)
    llvm_value_type = _llvm_value_type(builder)
    integer_box = builder.module_builder.types_int_box()

    def value_i32(register):
        return llvm_ir._llvm_value_new(builder, i32, register)

    def value_i1(register):
        return llvm_ir._llvm_value_new(builder, i1, register)

    def frame_field_address(register, index, pointee):
        """The address of the frame field `index` (of type `pointee`) as the register `register`."""
        return llvm_ir._instruction(
            builder,
            loc_,
            "getelementptr",
            entry(
                "result",
                llvm_ir._llvm_value_new(
                    builder, construct(builder, "type_pointer", entry("pointee", pointee)), register
                ),
            ),
            entry("base", builder.use("frame_type")),
            entry("pointer", builder.string(FRAME)),
            entry("indices", builder.list_new(llvm_value_type, value_i32(builder.string("0")), value_i32(index))),
        )

    def store(value, pointer):
        return llvm_ir._store_instruction(builder, loc_, value, pointer)

    def load(register, type_, pointer):
        return llvm_ir._load_instruction(builder, loc_, register, type_, pointer)

    def return_instruction(value_option):
        return llvm_ir._instruction(builder, loc_, "ret", entry("value", value_option))

    def return_void():
        return return_instruction(builder.option_none(llvm_value_type))

    def return_boolean(text):
        return return_instruction(builder.option_some(llvm_value_type, value_i1(builder.string(text))))

    def compare_equal(register, left, right):
        return llvm_ir._instruction(
            builder,
            loc_,
            "compare",
            entry("result", value_i1(register)),
            entry("operator", builder.string("icmp eq")),
            entry("left", left),
            entry("right", right),
        )

    def branch_conditional(condition, true_label, false_label):
        return llvm_ir._instruction_bare(
            builder,
            "br_conditional",
            entry("condition", condition),
            entry("label_true", true_label),
            entry("label_false", false_label),
        )

    def case(number, label_):
        return builder.record(entry("value", number), entry("label", label_))

    def switch(value, default, cases):
        return llvm_ir._instruction_bare(
            builder, "switch", entry("value", value), entry("default", default), entry("cases", cases)
        )

    def label(name):
        return llvm_ir._label_instruction(builder, name)

    def trap():
        return construct(
            builder,
            "instruction",
            entry("kind", builder.call(builder.lower_use("instruction_trap"), builder.tuple())),
            entry("loc", builder.option_some(target_builder.loc_type(builder), loc_)),
        )

    def uses(instruction):
        return host_call(builder, "host_coroutine_uses", instruction)

    def memory_names(instruction):
        return host_call(builder, "host_coroutine_memory_names", instruction)

    def escapes(instruction):
        return host_call(builder, "host_coroutine_escapes", instruction)

    def definition_of(instruction):
        return host_call(builder, "host_coroutine_definition", instruction)

    def substitute(instruction, mapping):
        return host_call_record(
            builder, "host_coroutine_substitute", entry("instruction", instruction), entry("mapping", mapping)
        )

    def field(key, type_):
        return construct(
            builder,
            "llvm_field",
            entry("key", builder.module_builder.as_(key, builder.module_builder.types_constkey())),
            entry("type", type_),
        )

    def kind(instruction):
        return builder.call_method(instruction, "kind", builder.tuple())

    def map_get_integer(mapping, key):
        return builder.module_builder.as_(builder.call_method(mapping, "get", key), builder.module_builder.types_int())

    def map_put(mapping, key, value):
        return builder.call_method(mapping, "put", builder.tuple(key, value))

    def map_has(mapping, key):
        return builder.call_method(mapping, "has", key)

    def map_get(mapping, key):
        return builder.call_method(mapping, "get", key)

    def mark(mapping, key):
        return map_put(mapping, key, builder.int_of(0))

    def counter(name):
        return builder.field(builder.use(name), "value")

    def list_get(items, index):
        return builder.call_method(items, "get", index)

    def list_length(items):
        return builder.field(items, "len")

    def fresh():
        return llvm_ir._fresh(builder, llvm_module)

    def fresh_label():
        return llvm_ir._fresh_label(builder, llvm_module)

    def suspend_number(match_name):
        """The state number of the `suspend` instruction matched as `match_name`."""
        return to_string(builder, builder.field(builder.use(match_name), "state"))

    def glue_instructions(state_text):
        return host_call(builder, "host_instructions", map_get(builder.use("suspends"), state_text))

    def for_range(label_, counter_name, bound, *statements):
        """Statements: `statements` for `counter_name` (a counter) from 0 below `bound`."""
        return [
            count_let(builder, counter_name),
            builder.module_builder.labeled(
                label_,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(counter(counter_name), bound),
                            builder.module_builder.return_label(label_),
                        ),
                        *statements,
                        builder.increment(counter(counter_name)),
                    )
                ),
            ),
        ]

    def block_key(block):
        return to_string(builder, block)

    def push_block(map_name, name, block):
        """Statement: the block `block` appended to the list of `name` in the map `map_name` (made on first use)."""
        return builder.sequence(
            builder.if_only(
                builder.not_(map_has(builder.use(map_name), name)),
                map_put(builder.use(map_name), name, builder.list_new(integer_type(builder))),
            ),
            push(builder, map_get(builder.use(map_name), name), block),
        )

    def edge(from_block, to_label):
        return builder.sequence(
            push(builder, builder.use("edge_from"), from_block), push(builder, builder.use("edge_to"), to_label)
        )

    def define(name, result, signature, instructions, allocas):
        return builder.call_method(
            llvm_module,
            "define_function",
            builder.record(
                entry("name", name),
                entry("return_type", result),
                entry("signature", signature),
                entry("insts", instructions),
                entry("allocas", allocas),
                entry("loc", loc_),
                entry("public", builder.boolean(False)),
                entry("attributes", builder.string_constant("")),
            ),
        )

    def prologue(output, suffix):
        """Statements: onto `output`, the frame field addresses (a slot's under its own name, so the body and the
        glue stand; `state_pointer<sfx>` the state's, `result_pointer<sfx>` the result's, `state_value<sfx>` the state
        loaded, `field_pointers<sfx>` a field's address by name)."""
        field_pointers, state_pointer, result_pointer, state_value = (
            "field_pointers" + suffix,
            "state_pointer" + suffix,
            "result_pointer" + suffix,
            "state_value" + suffix,
        )
        return [
            builder.let(field_pointers, builder.map_new(string_type(builder), string_type(builder))),
            builder.foreach(
                builder.use("field_indexes"),
                "field_entry",
                builder.sequence(
                    builder.let("field_key", builder.field(builder.use("field_entry"), "key")),
                    builder.let(
                        "field_index_text",
                        to_string(
                            builder,
                            builder.module_builder.as_(
                                builder.field(builder.use("field_entry"), "value"), builder.module_builder.types_int()
                            ),
                        ),
                    ),
                    builder.if_else(
                        map_has(builder.use("definition_types"), builder.use("field_key")),
                        builder.sequence(
                            builder.let("field_address", fresh()),
                            push(
                                builder,
                                output,
                                frame_field_address(
                                    builder.use("field_address"),
                                    builder.use("field_index_text"),
                                    map_get(builder.use("field_types"), builder.use("field_key")),
                                ),
                            ),
                            map_put(
                                builder.use(field_pointers), builder.use("field_key"), builder.use("field_address")
                            ),
                        ),
                        builder.sequence(
                            push(
                                builder,
                                output,
                                frame_field_address(
                                    builder.use("field_key"),
                                    builder.use("field_index_text"),
                                    map_get(builder.use("field_types"), builder.use("field_key")),
                                ),
                            ),
                            map_put(builder.use(field_pointers), builder.use("field_key"), builder.use("field_key")),
                        ),
                    ),
                ),
            ),
            builder.let(state_pointer, fresh()),
            push(builder, output, frame_field_address(builder.use(state_pointer), builder.string("0"), i32)),
            builder.let(
                result_pointer,
                builder.if_else(
                    builder.use("is_void"),
                    builder.option_none(string_type(builder)),
                    builder.option_some(string_type(builder), fresh()),
                ),
            ),
            builder.if_only(
                builder.field(builder.use(result_pointer), "is_some"),
                push(
                    builder,
                    output,
                    frame_field_address(
                        builder.field(builder.use(result_pointer), "value"),
                        to_string(builder, counter("result_index")),
                        builder.use("function_result_type"),
                    ),
                ),
            ),
            builder.let(state_value, fresh()),
            push(builder, output, load(builder.use(state_value), i32, builder.use(state_pointer))),
        ]

    def parameter_places(output, suffix):
        """Statements: onto `output`, the registers the parameter stores (`prelude_instructions`) define: the places of
        an aggregate parameter's parts, addresses over its slot (which the prologue gives under its own name), that the
        body and the glue use; `init` alone holds the stores."""
        return [
            builder.foreach(
                builder.use("prelude_instructions"),
                "parameter_place" + suffix,
                builder.if_only(
                    builder.field(definition_of(builder.use("parameter_place" + suffix)), "is_some"),
                    push(builder, output, builder.use("parameter_place" + suffix)),
                ),
            )
        ]

    def dispatch(output, state_value, label_finished, label_start, labels, label_trap, suffix):
        """Statements: onto `output`, the switch on the state `state_value`: -1 and -2 to `label_finished`, 0 to
        `label_start`, each suspension's number to its label in `labels`, anything else to `label_trap`."""
        cases = "cases" + suffix
        return [
            builder.let(
                cases,
                builder.list_new(
                    builder.record(entry("value", string_type(builder)), entry("label", string_type(builder)))
                ),
            ),
            push(builder, builder.use(cases), case(builder.string(STATE_DONE), label_finished)),
            push(builder, builder.use(cases), case(builder.string(STATE_GONE), label_finished)),
            push(builder, builder.use(cases), case(builder.string("0"), label_start)),
            builder.foreach(
                builder.use("suspensions"),
                "state_number" + suffix,
                push(
                    builder,
                    builder.use(cases),
                    case(builder.use("state_number" + suffix), map_get(labels, builder.use("state_number" + suffix))),
                ),
            ),
            push(builder, output, switch(value_i32(builder.use(state_value)), label_trap, builder.use(cases))),
            push(builder, output, label(label_trap)),
            push(builder, output, trap()),
        ]

    out = builder.use("out")
    return [
        builder.let("i32", llvm_ir._integer_type(builder, "i32")),
        builder.let("i1", llvm_ir._integer_type(builder, "i1")),
        # The function's slots from `slot_start` (the parameters' first).
        builder.let("slot_types", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("slot_names", builder.list_new(string_type(builder))),
        builder.let("parameter_slots", builder.list_new(string_type(builder))),
        count_let(builder, "slot_index"),
        builder.foreach(
            inner_field(builder, "slots"),
            "slot_entry",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_ge(counter("slot_index"), counter("slot_start")),
                    builder.sequence(
                        builder.let(
                            "slot_name", builder.call_method(builder.use("slot_entry"), "name", builder.tuple())
                        ),
                        push(builder, builder.use("slot_names"), builder.use("slot_name")),
                        map_put(
                            builder.use("slot_types"),
                            builder.use("slot_name"),
                            builder.call_method(builder.use("slot_entry"), "type", builder.tuple()),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(
                                builder.module_builder.operator_sub(counter("slot_index"), counter("slot_start")),
                                builder.field(argument(builder, "parameters"), "len"),
                            ),
                            push(builder, builder.use("parameter_slots"), builder.use("slot_name")),
                        ),
                    ),
                ),
                builder.increment(counter("slot_index")),
            ),
        ),
        # One pass over the body: the block of each instruction (a label or a suspension opens one;
        # `instruction_blocks`), the control-flow edges (`edge_from`/`edge_to` by label, `fall_from` a fall-through into
        # the next block, `suspend_from` a suspension into the next block), the registers defined (typed, by block:
        # `definition_types`/`definition_blocks`) and their use blocks (`use_blocks`), the slots' access blocks
        # (`memory_blocks`) and those whose address escapes (`escaped`), and per suspension the registers
        # (`glue_registers`) and slots (`glue_slots`) its glue reads.
        builder.let("definition_types", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("definition_blocks", builder.map_new(string_type(builder), integer_box)),
        builder.let("use_blocks", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let("memory_blocks", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let("escaped", builder.map_new(string_type(builder), integer_box)),
        builder.let("glue_registers", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
        builder.let("glue_slots", builder.map_new(string_type(builder), integer_box)),
        builder.let("instruction_blocks", builder.list_new(integer_type(builder))),
        builder.let("label_blocks", builder.map_new(string_type(builder), integer_box)),
        builder.let("edge_from", builder.list_new(integer_type(builder))),
        builder.let("edge_to", builder.list_new(string_type(builder))),
        builder.let("fall_from", builder.list_new(integer_type(builder))),
        builder.let("suspend_from", builder.list_new(integer_type(builder))),
        count_let(builder, "block"),
        builder.let("open", builder.record(entry("value", builder.int_of(1)))),
        builder.let("suspensions", builder.list_new(string_type(builder))),
        builder.foreach(
            out,
            "scanned_instruction",
            builder.sequence(
                builder.match_of(
                    kind(builder.use("scanned_instruction")),
                    "payload",
                    builder.sequence(),
                    entry(
                        "label",
                        builder.sequence(
                            builder.if_only(
                                builder.equal(counter("open"), builder.int_of(1)),
                                push(builder, builder.use("fall_from"), counter("block")),
                            ),
                            builder.increment(counter("block")),
                            map_put(
                                builder.use("label_blocks"),
                                builder.field(builder.use("payload"), "name"),
                                counter("block"),
                            ),
                            builder.module_builder.set(counter("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                push(builder, builder.use("instruction_blocks"), counter("block")),
                builder.foreach(
                    escapes(builder.use("scanned_instruction")),
                    "escaped_name",
                    builder.if_else(
                        map_has(builder.use("definition_blocks"), builder.use("escaped_name")),
                        push_block("use_blocks", builder.use("escaped_name"), counter("block")),
                        builder.if_only(
                            map_has(builder.use("slot_types"), builder.use("escaped_name")),
                            mark(builder.use("escaped"), builder.use("escaped_name")),
                        ),
                    ),
                ),
                builder.foreach(
                    memory_names(builder.use("scanned_instruction")),
                    "memory_name",
                    builder.if_else(
                        map_has(builder.use("definition_blocks"), builder.use("memory_name")),
                        push_block("use_blocks", builder.use("memory_name"), counter("block")),
                        builder.if_only(
                            map_has(builder.use("slot_types"), builder.use("memory_name")),
                            push_block("memory_blocks", builder.use("memory_name"), counter("block")),
                        ),
                    ),
                ),
                builder.match_of(
                    kind(builder.use("scanned_instruction")),
                    "payload",
                    builder.sequence(),
                    entry(
                        "br",
                        builder.sequence(
                            edge(counter("block"), builder.field(builder.use("payload"), "name")),
                            builder.module_builder.set(counter("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "br_conditional",
                        builder.sequence(
                            edge(counter("block"), builder.field(builder.use("payload"), "label_true")),
                            edge(counter("block"), builder.field(builder.use("payload"), "label_false")),
                            builder.module_builder.set(counter("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "switch",
                        builder.sequence(
                            edge(counter("block"), builder.field(builder.use("payload"), "default")),
                            builder.foreach(
                                builder.field(builder.use("payload"), "cases"),
                                "sc",
                                edge(counter("block"), builder.field(builder.use("sc"), "label")),
                            ),
                            builder.module_builder.set(counter("open"), builder.int_of(0)),
                        ),
                    ),
                    entry("ret", builder.module_builder.set(counter("open"), builder.int_of(0))),
                    entry("throw", builder.module_builder.set(counter("open"), builder.int_of(0))),
                    entry("trap", builder.module_builder.set(counter("open"), builder.int_of(0))),
                    entry(
                        "suspend",
                        builder.sequence(
                            builder.let("state_number", suspend_number("payload")),
                            push(builder, builder.use("suspensions"), builder.use("state_number")),
                            map_put(
                                builder.use("glue_registers"),
                                builder.use("state_number"),
                                builder.list_new(string_type(builder)),
                            ),
                            builder.let("glue_seen", builder.map_new(string_type(builder), integer_box)),
                            builder.foreach(
                                glue_instructions(builder.use("state_number")),
                                "glue_instruction",
                                builder.sequence(
                                    builder.foreach(
                                        uses(builder.use("glue_instruction")),
                                        "glue_use",
                                        builder.if_else(
                                            map_has(builder.use("definition_blocks"), builder.use("glue_use")),
                                            builder.if_only(
                                                builder.not_(
                                                    map_has(builder.use("glue_seen"), builder.use("glue_use"))
                                                ),
                                                builder.sequence(
                                                    mark(builder.use("glue_seen"), builder.use("glue_use")),
                                                    push(
                                                        builder,
                                                        map_get(
                                                            builder.use("glue_registers"), builder.use("state_number")
                                                        ),
                                                        builder.use("glue_use"),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                map_has(builder.use("slot_types"), builder.use("glue_use")),
                                                mark(builder.use("glue_slots"), builder.use("glue_use")),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        escapes(builder.use("glue_instruction")),
                                        "glue_escape",
                                        builder.if_only(
                                            map_has(builder.use("slot_types"), builder.use("glue_escape")),
                                            mark(builder.use("escaped"), builder.use("glue_escape")),
                                        ),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("suspend_from"), counter("block")),
                            builder.increment(counter("block")),
                            builder.module_builder.set(counter("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.let("definition", definition_of(builder.use("scanned_instruction"))),
                builder.if_only(
                    builder.field(builder.use("definition"), "is_some"),
                    builder.sequence(
                        builder.let(
                            "definition_register",
                            llvm_ir._value_reference(builder, builder.field(builder.use("definition"), "value")),
                        ),
                        map_put(
                            builder.use("definition_types"),
                            builder.use("definition_register"),
                            llvm_ir._value_type_of(builder, builder.field(builder.use("definition"), "value")),
                        ),
                        map_put(builder.use("definition_blocks"), builder.use("definition_register"), counter("block")),
                    ),
                ),
            ),
        ),
        builder.let("block_count", builder.module_builder.operator_add(counter("block"), builder.int_of(1))),
        # The successors of each block (`successors`), and those through a suspension (`suspend_successors`).
        builder.let("successors", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let(
            "suspend_successors", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))
        ),
        *for_range(
            "successors_loop",
            "block_index",
            builder.use("block_count"),
            map_put(
                builder.use("successors"), block_key(counter("block_index")), builder.list_new(integer_type(builder))
            ),
            map_put(
                builder.use("suspend_successors"),
                block_key(counter("block_index")),
                builder.list_new(integer_type(builder)),
            ),
        ),
        *for_range(
            "edges_loop",
            "edge_index",
            list_length(builder.use("edge_from")),
            push(
                builder,
                map_get(
                    builder.use("successors"), block_key(list_get(builder.use("edge_from"), counter("edge_index")))
                ),
                map_get_integer(builder.use("label_blocks"), list_get(builder.use("edge_to"), counter("edge_index"))),
            ),
        ),
        builder.foreach(
            builder.use("fall_from"),
            "fall_block",
            push(
                builder,
                map_get(builder.use("successors"), block_key(builder.use("fall_block"))),
                builder.module_builder.operator_add(builder.use("fall_block"), builder.int_of(1)),
            ),
        ),
        builder.foreach(
            builder.use("suspend_from"),
            "suspend_block",
            push(
                builder,
                map_get(builder.use("suspend_successors"), block_key(builder.use("suspend_block"))),
                builder.module_builder.operator_add(builder.use("suspend_block"), builder.int_of(1)),
            ),
        ),
        # `suspend_reach`: by block, the blocks reachable from it through at least one suspension (a search over
        # (block, suspended) states).
        builder.let(
            "suspend_reach", builder.map_new(string_type(builder), builder.map_type(string_type(builder), integer_box))
        ),
        *for_range(
            "reach_loop",
            "start_block",
            builder.use("block_count"),
            builder.let("reach", builder.map_new(string_type(builder), integer_box)),
            builder.let("visited", builder.map_new(string_type(builder), integer_box)),
            builder.let("work_blocks", builder.list_new(integer_type(builder))),
            builder.let("work_suspended", builder.list_new(integer_type(builder))),
            builder.foreach(
                map_get(builder.use("successors"), block_key(counter("start_block"))),
                "successor",
                builder.sequence(
                    push(builder, builder.use("work_blocks"), builder.use("successor")),
                    push(builder, builder.use("work_suspended"), builder.int_of(0)),
                ),
            ),
            builder.foreach(
                map_get(builder.use("suspend_successors"), block_key(counter("start_block"))),
                "suspend_successor",
                builder.sequence(
                    push(builder, builder.use("work_blocks"), builder.use("suspend_successor")),
                    push(builder, builder.use("work_suspended"), builder.int_of(1)),
                ),
            ),
            *for_range(
                "work_loop",
                "work_index",
                list_length(builder.use("work_blocks")),
                builder.let("work_block", list_get(builder.use("work_blocks"), counter("work_index"))),
                builder.let("work_flag", list_get(builder.use("work_suspended"), counter("work_index"))),
                builder.let(
                    "visited_key",
                    builder.concatenate(
                        block_key(builder.use("work_block")),
                        builder.string(":"),
                        to_string(builder, builder.use("work_flag")),
                    ),
                ),
                builder.if_only(
                    builder.not_(map_has(builder.use("visited"), builder.use("visited_key"))),
                    builder.sequence(
                        mark(builder.use("visited"), builder.use("visited_key")),
                        builder.if_only(
                            builder.equal(builder.use("work_flag"), builder.int_of(1)),
                            mark(builder.use("reach"), block_key(builder.use("work_block"))),
                        ),
                        builder.foreach(
                            map_get(builder.use("successors"), block_key(builder.use("work_block"))),
                            "next_successor",
                            builder.sequence(
                                push(builder, builder.use("work_blocks"), builder.use("next_successor")),
                                push(builder, builder.use("work_suspended"), builder.use("work_flag")),
                            ),
                        ),
                        builder.foreach(
                            map_get(builder.use("suspend_successors"), block_key(builder.use("work_block"))),
                            "next_suspend_successor",
                            builder.sequence(
                                push(builder, builder.use("work_blocks"), builder.use("next_suspend_successor")),
                                push(builder, builder.use("work_suspended"), builder.int_of(1)),
                            ),
                        ),
                    ),
                ),
            ),
            map_put(builder.use("suspend_reach"), block_key(counter("start_block")), builder.use("reach")),
        ),
        # The registers kept in the frame (`cross`): used in another block reachable from the definition's through
        # a suspension (a use in the definition's own block follows the definition on a straight line, whichever
        # way the block was entered), or read by drop glue.
        builder.let("cross", builder.map_new(string_type(builder), integer_box)),
        builder.foreach(
            builder.use("definition_blocks"),
            "definition_entry",
            builder.sequence(
                builder.let("definition_name", builder.field(builder.use("definition_entry"), "key")),
                builder.let(
                    "definition_block",
                    builder.module_builder.as_(
                        builder.field(builder.use("definition_entry"), "value"), builder.module_builder.types_int()
                    ),
                ),
                builder.let(
                    "definition_reach",
                    map_get(builder.use("suspend_reach"), block_key(builder.use("definition_block"))),
                ),
                builder.if_only(
                    map_has(builder.use("use_blocks"), builder.use("definition_name")),
                    builder.foreach(
                        map_get(builder.use("use_blocks"), builder.use("definition_name")),
                        "use_block",
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.not_(builder.equal(builder.use("use_block"), builder.use("definition_block"))),
                                map_has(builder.use("definition_reach"), block_key(builder.use("use_block"))),
                            ),
                            mark(builder.use("cross"), builder.use("definition_name")),
                        ),
                    ),
                ),
            ),
        ),
        builder.foreach(
            builder.use("glue_registers"),
            "glue_entry",
            builder.foreach(
                builder.field(builder.use("glue_entry"), "value"),
                "glue_register",
                mark(builder.use("cross"), builder.use("glue_register")),
            ),
        ),
        # The start's glue (the parameters' drops, `destroy` at state 0) reads slots too, as each suspension's does.
        builder.foreach(
            host_call(builder, "host_instructions", builder.use("glue0")),
            "start_glue_instruction",
            builder.sequence(
                builder.foreach(
                    uses(builder.use("start_glue_instruction")),
                    "start_glue_use",
                    builder.if_only(
                        map_has(builder.use("slot_types"), builder.use("start_glue_use")),
                        mark(builder.use("glue_slots"), builder.use("start_glue_use")),
                    ),
                ),
                builder.foreach(
                    escapes(builder.use("start_glue_instruction")),
                    "start_glue_escape",
                    builder.if_only(
                        map_has(builder.use("slot_types"), builder.use("start_glue_escape")),
                        mark(builder.use("escaped"), builder.use("start_glue_escape")),
                    ),
                ),
            ),
        ),
        # The slots kept in the frame (`frame_slots`): the parameters', those accessed in a block reachable from another
        # access's through a suspension, those whose address escapes, those the glue (any state's) reads.
        builder.let("frame_slots", builder.map_new(string_type(builder), integer_box)),
        builder.foreach(
            builder.use("parameter_slots"),
            "parameter_slot",
            mark(builder.use("frame_slots"), builder.use("parameter_slot")),
        ),
        builder.foreach(
            builder.use("escaped"),
            "escaped_entry",
            mark(builder.use("frame_slots"), builder.field(builder.use("escaped_entry"), "key")),
        ),
        builder.foreach(
            builder.use("glue_slots"),
            "glue_slot_entry",
            mark(builder.use("frame_slots"), builder.field(builder.use("glue_slot_entry"), "key")),
        ),
        builder.foreach(
            builder.use("memory_blocks"),
            "memory_entry",
            builder.sequence(
                builder.let("memory_name", builder.field(builder.use("memory_entry"), "key")),
                builder.foreach(
                    builder.field(builder.use("memory_entry"), "value"),
                    "access_block",
                    builder.foreach(
                        builder.field(builder.use("memory_entry"), "value"),
                        "other_access_block",
                        builder.if_only(
                            map_has(
                                map_get(builder.use("suspend_reach"), block_key(builder.use("access_block"))),
                                block_key(builder.use("other_access_block")),
                            ),
                            mark(builder.use("frame_slots"), builder.use("memory_name")),
                        ),
                    ),
                ),
            ),
        ),
        # The frame: state, the frame slots (the parameters' first), the registers kept across, the result;
        # `field_indexes` the field index by slot or register name. The other slots are `resume`'s allocas.
        builder.let("fields", builder.list_new(lowered_object_type(builder, "llvm_field"))),
        push(builder, builder.use("fields"), field(builder.string("state"), i32)),
        builder.let("field_indexes", builder.map_new(string_type(builder), integer_box)),
        builder.let("field_types", builder.map_new(string_type(builder), eval_type(builder))),
        count_let(builder, "field_index"),
        builder.increment(counter("field_index")),
        builder.let("resume_allocas", builder.list_new(lowered_object_type(builder, "function_slot"))),
        builder.foreach(
            builder.use("slot_names"),
            "slot_name",
            builder.if_else(
                map_has(builder.use("frame_slots"), builder.use("slot_name")),
                builder.sequence(
                    push(
                        builder,
                        builder.use("fields"),
                        field(builder.use("slot_name"), map_get(builder.use("slot_types"), builder.use("slot_name"))),
                    ),
                    map_put(builder.use("field_indexes"), builder.use("slot_name"), counter("field_index")),
                    map_put(
                        builder.use("field_types"),
                        builder.use("slot_name"),
                        map_get(builder.use("slot_types"), builder.use("slot_name")),
                    ),
                    builder.increment(counter("field_index")),
                ),
                push(
                    builder,
                    builder.use("resume_allocas"),
                    construct(
                        builder,
                        "function_slot",
                        entry("name", builder.use("slot_name")),
                        entry("type", map_get(builder.use("slot_types"), builder.use("slot_name"))),
                    ),
                ),
            ),
        ),
        builder.foreach(
            builder.use("cross"),
            "cross_entry",
            builder.sequence(
                builder.let("cross_register", builder.field(builder.use("cross_entry"), "key")),
                push(
                    builder,
                    builder.use("fields"),
                    field(
                        builder.use("cross_register"),
                        map_get(builder.use("definition_types"), builder.use("cross_register")),
                    ),
                ),
                map_put(builder.use("field_indexes"), builder.use("cross_register"), counter("field_index")),
                map_put(
                    builder.use("field_types"),
                    builder.use("cross_register"),
                    map_get(builder.use("definition_types"), builder.use("cross_register")),
                ),
                builder.increment(counter("field_index")),
            ),
        ),
        count_let(builder, "result_index"),
        builder.if_only(
            builder.not_(builder.use("is_void")),
            builder.sequence(
                builder.module_builder.set(counter("result_index"), counter("field_index")),
                push(
                    builder, builder.use("fields"), field(builder.string("result"), builder.use("function_result_type"))
                ),
                builder.increment(counter("field_index")),
            ),
        ),
        builder.let(
            "frame_type",
            construct(
                builder,
                "type_frame",
                entry("name", builder.concatenate(builder.use("function_name"), builder.string(".frame"))),
                entry("fields", builder.use("fields")),
            ),
        ),
        builder.let(
            "frame_pointer_type", construct(builder, "type_pointer", entry("pointee", builder.use("frame_type")))
        ),
        # The label after each suspension, by its state number.
        builder.let("resume_labels", builder.map_new(string_type(builder), string_type(builder))),
        builder.foreach(
            builder.use("suspensions"),
            "state_number",
            map_put(builder.use("resume_labels"), builder.use("state_number"), fresh_label()),
        ),
        # resume: the field addresses, the dispatch, the body.
        builder.let("resume_instructions", llvm_ir._instructions_new(builder)),
        *prologue(builder.use("resume_instructions"), ""),
        *parameter_places(builder.use("resume_instructions"), "_resume"),
        builder.let("label_finished", fresh_label()),
        builder.let("label_start", fresh_label()),
        builder.let("label_trap", fresh_label()),
        *dispatch(
            builder.use("resume_instructions"),
            "state_value",
            builder.use("label_finished"),
            builder.use("label_start"),
            builder.use("resume_labels"),
            builder.use("label_trap"),
            "_resume",
        ),
        push(builder, builder.use("resume_instructions"), label(builder.use("label_finished"))),
        push(builder, builder.use("resume_instructions"), return_boolean("true")),
        push(builder, builder.use("resume_instructions"), label(builder.use("label_start"))),
        count_let(builder, "instruction_index"),
        builder.foreach(
            out,
            "body_instruction",
            builder.sequence(
                builder.let("current_block", list_get(builder.use("instruction_blocks"), counter("instruction_index"))),
                builder.increment(counter("instruction_index")),
                # A register kept in the frame is stored after its definition and reloaded before each use outside
                # its definition's block.
                builder.let("reloads", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    uses(builder.use("body_instruction")),
                    "used_name",
                    builder.if_only(
                        and_bool(
                            builder,
                            map_has(builder.use("cross"), builder.use("used_name")),
                            builder.not_(
                                builder.equal(
                                    map_get_integer(builder.use("definition_blocks"), builder.use("used_name")),
                                    builder.use("current_block"),
                                )
                            ),
                        ),
                        builder.if_only(
                            builder.not_(map_has(builder.use("reloads"), builder.use("used_name"))),
                            builder.sequence(
                                builder.let("reload", fresh()),
                                push(
                                    builder,
                                    builder.use("resume_instructions"),
                                    load(
                                        builder.use("reload"),
                                        map_get(builder.use("definition_types"), builder.use("used_name")),
                                        map_get(builder.use("field_pointers"), builder.use("used_name")),
                                    ),
                                ),
                                map_put(builder.use("reloads"), builder.use("used_name"), builder.use("reload")),
                            ),
                        ),
                    ),
                ),
                builder.let("renamed_instruction", substitute(builder.use("body_instruction"), builder.use("reloads"))),
                builder.match_of(
                    kind(builder.use("renamed_instruction")),
                    "payload",
                    builder.sequence(
                        push(builder, builder.use("resume_instructions"), builder.use("renamed_instruction")),
                        builder.let("renamed_definition", definition_of(builder.use("renamed_instruction"))),
                        builder.if_only(
                            builder.field(builder.use("renamed_definition"), "is_some"),
                            builder.sequence(
                                builder.let(
                                    "renamed_register",
                                    llvm_ir._value_reference(
                                        builder, builder.field(builder.use("renamed_definition"), "value")
                                    ),
                                ),
                                builder.if_only(
                                    map_has(builder.use("cross"), builder.use("renamed_register")),
                                    push(
                                        builder,
                                        builder.use("resume_instructions"),
                                        store(
                                            builder.field(builder.use("renamed_definition"), "value"),
                                            map_get(builder.use("field_pointers"), builder.use("renamed_register")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "suspend",
                        builder.sequence(
                            push(
                                builder,
                                builder.use("resume_instructions"),
                                store(value_i32(suspend_number("payload")), builder.use("state_pointer")),
                            ),
                            push(builder, builder.use("resume_instructions"), return_boolean("false")),
                            push(
                                builder,
                                builder.use("resume_instructions"),
                                label(map_get(builder.use("resume_labels"), suspend_number("payload"))),
                            ),
                        ),
                    ),
                    entry(
                        "ret",
                        builder.sequence(
                            builder.if_only(
                                builder.field(builder.use("payload"), "value", "is_some"),
                                push(
                                    builder,
                                    builder.use("resume_instructions"),
                                    store(
                                        builder.field(builder.use("payload"), "value", "value"),
                                        builder.field(builder.use("result_pointer"), "value"),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("resume_instructions"),
                                store(value_i32(builder.string(STATE_DONE)), builder.use("state_pointer")),
                            ),
                            push(builder, builder.use("resume_instructions"), return_boolean("true")),
                        ),
                    ),
                    # The body's exception leaves through `resume`: the frame is finished without a result.
                    entry(
                        "throw",
                        builder.sequence(
                            push(
                                builder,
                                builder.use("resume_instructions"),
                                store(value_i32(builder.string(STATE_GONE)), builder.use("state_pointer")),
                            ),
                            push(builder, builder.use("resume_instructions"), builder.use("renamed_instruction")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "resume_type",
            function_type(
                builder,
                builder.list_new(eval_type(builder), builder.use("frame_pointer_type")),
                i1,
                builder.use("throws"),
            ),
        ),
        builder.let(
            "resume_abi", exception.abi_result(builder, builder.use("body_context"), i1, builder.use("throws"))
        ),
        define(
            builder.concatenate(builder.use("function_name"), builder.string(".resume")),
            builder.use("resume_abi"),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            host_call_record(
                builder,
                "host_function_exits",
                entry("module", llvm_module),
                entry("loc", loc_),
                entry("insts", builder.use("resume_instructions")),
                entry("abi", builder.use("resume_abi")),
                entry("throws", builder.use("throws")),
                entry("is_void", builder.boolean(False)),
            ),
            builder.use("resume_allocas"),
        ),
        # destroy: the dispatch on the state to that suspension's drop glue (the start's: the parameters'), the
        # registers the glue reads loaded there, then the state -2; a finished frame needs nothing.
        builder.let("destroy_instructions", llvm_ir._instructions_new(builder)),
        *prologue(builder.use("destroy_instructions"), "_destroy"),
        *parameter_places(builder.use("destroy_instructions"), "_destroy"),
        builder.let("label_nothing", fresh_label()),
        builder.let("label_start_destroy", fresh_label()),
        builder.let("label_trap_destroy", fresh_label()),
        builder.let("destroy_labels", builder.map_new(string_type(builder), string_type(builder))),
        builder.foreach(
            builder.use("suspensions"),
            "state_number",
            map_put(builder.use("destroy_labels"), builder.use("state_number"), fresh_label()),
        ),
        *dispatch(
            builder.use("destroy_instructions"),
            "state_value_destroy",
            builder.use("label_nothing"),
            builder.use("label_start_destroy"),
            builder.use("destroy_labels"),
            builder.use("label_trap_destroy"),
            "_destroy",
        ),
        push(builder, builder.use("destroy_instructions"), label(builder.use("label_nothing"))),
        push(builder, builder.use("destroy_instructions"), return_void()),
        push(builder, builder.use("destroy_instructions"), label(builder.use("label_start_destroy"))),
        append_code(builder, builder.use("destroy_instructions"), builder.use("glue0")),
        push(
            builder,
            builder.use("destroy_instructions"),
            store(value_i32(builder.string(STATE_GONE)), builder.use("state_pointer_destroy")),
        ),
        push(builder, builder.use("destroy_instructions"), return_void()),
        builder.foreach(
            builder.use("suspensions"),
            "state_number",
            builder.sequence(
                push(
                    builder,
                    builder.use("destroy_instructions"),
                    label(map_get(builder.use("destroy_labels"), builder.use("state_number"))),
                ),
                builder.let("glue_reloads", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    map_get(builder.use("glue_registers"), builder.use("state_number")),
                    "glue_register",
                    builder.sequence(
                        builder.let("glue_reload", fresh()),
                        push(
                            builder,
                            builder.use("destroy_instructions"),
                            load(
                                builder.use("glue_reload"),
                                map_get(builder.use("definition_types"), builder.use("glue_register")),
                                map_get(builder.use("field_pointers_destroy"), builder.use("glue_register")),
                            ),
                        ),
                        map_put(builder.use("glue_reloads"), builder.use("glue_register"), builder.use("glue_reload")),
                    ),
                ),
                builder.foreach(
                    glue_instructions(builder.use("state_number")),
                    "glue_instruction",
                    push(
                        builder,
                        builder.use("destroy_instructions"),
                        substitute(builder.use("glue_instruction"), builder.use("glue_reloads")),
                    ),
                ),
                push(
                    builder,
                    builder.use("destroy_instructions"),
                    store(value_i32(builder.string(STATE_GONE)), builder.use("state_pointer_destroy")),
                ),
                push(builder, builder.use("destroy_instructions"), return_void()),
            ),
        ),
        define(
            builder.concatenate(builder.use("function_name"), builder.string(".destroy")),
            construct_with(builder, "type_void", builder.tuple()),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            builder.use("destroy_instructions"),
            builder.list_new(lowered_object_type(builder, "function_slot")),
        ),
        # init: the parameters into their frame slots, the state 0.
        builder.let("init_instructions", llvm_ir._instructions_new(builder)),
        builder.foreach(
            builder.use("parameter_slots"),
            "parameter_slot",
            push(
                builder,
                builder.use("init_instructions"),
                frame_field_address(
                    builder.use("parameter_slot"),
                    to_string(builder, map_get_integer(builder.use("field_indexes"), builder.use("parameter_slot"))),
                    map_get(builder.use("field_types"), builder.use("parameter_slot")),
                ),
            ),
        ),
        builder.foreach(
            builder.use("prelude_instructions"),
            "parameter_store",
            push(builder, builder.use("init_instructions"), builder.use("parameter_store")),
        ),
        builder.let("init_state_pointer", fresh()),
        push(
            builder,
            builder.use("init_instructions"),
            frame_field_address(builder.use("init_state_pointer"), builder.string("0"), i32),
        ),
        push(
            builder,
            builder.use("init_instructions"),
            store(value_i32(builder.string("0")), builder.use("init_state_pointer")),
        ),
        push(builder, builder.use("init_instructions"), return_void()),
        builder.let("init_signature", builder.list_new(string_type(builder), builder.string("ptr " + FRAME))),
        builder.foreach(
            builder.use("signature"),
            "signature_entry",
            push(builder, builder.use("init_signature"), builder.use("signature_entry")),
        ),
        define(
            builder.concatenate(builder.use("function_name"), builder.string(".init")),
            construct_with(builder, "type_void", builder.tuple()),
            builder.use("init_signature"),
            builder.use("init_instructions"),
            builder.list_new(lowered_object_type(builder, "function_slot")),
        ),
        # result: the result of a frame at state -1 moved out (the state -2 after); any other state is a trap.
        builder.let("result_instructions", llvm_ir._instructions_new(builder)),
        builder.let("result_state_pointer", fresh()),
        push(
            builder,
            builder.use("result_instructions"),
            frame_field_address(builder.use("result_state_pointer"), builder.string("0"), i32),
        ),
        builder.let("result_state", fresh()),
        push(
            builder,
            builder.use("result_instructions"),
            load(builder.use("result_state"), i32, builder.use("result_state_pointer")),
        ),
        builder.let("result_is_finished", fresh()),
        push(
            builder,
            builder.use("result_instructions"),
            compare_equal(
                builder.use("result_is_finished"),
                value_i32(builder.use("result_state")),
                value_i32(builder.string(STATE_DONE)),
            ),
        ),
        builder.let("label_result", fresh_label()),
        builder.let("label_result_trap", fresh_label()),
        push(
            builder,
            builder.use("result_instructions"),
            branch_conditional(
                value_i1(builder.use("result_is_finished")),
                builder.use("label_result"),
                builder.use("label_result_trap"),
            ),
        ),
        push(builder, builder.use("result_instructions"), label(builder.use("label_result_trap"))),
        push(builder, builder.use("result_instructions"), trap()),
        push(builder, builder.use("result_instructions"), label(builder.use("label_result"))),
        push(
            builder,
            builder.use("result_instructions"),
            store(value_i32(builder.string(STATE_GONE)), builder.use("result_state_pointer")),
        ),
        builder.if_else(
            builder.use("is_void"),
            push(builder, builder.use("result_instructions"), return_void()),
            builder.sequence(
                builder.let("result_address", fresh()),
                push(
                    builder,
                    builder.use("result_instructions"),
                    frame_field_address(
                        builder.use("result_address"),
                        to_string(builder, counter("result_index")),
                        builder.use("function_result_type"),
                    ),
                ),
                builder.let("result_value", fresh()),
                push(
                    builder,
                    builder.use("result_instructions"),
                    load(
                        builder.use("result_value"), builder.use("function_result_type"), builder.use("result_address")
                    ),
                ),
                push(
                    builder,
                    builder.use("result_instructions"),
                    return_instruction(
                        builder.option_some(
                            llvm_value_type,
                            llvm_ir._llvm_value_new(
                                builder, builder.use("function_result_type"), builder.use("result_value")
                            ),
                        )
                    ),
                ),
            ),
        ),
        define(
            builder.concatenate(builder.use("function_name"), builder.string(".result")),
            builder.use("function_result_type"),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            builder.use("result_instructions"),
            builder.list_new(lowered_object_type(builder, "function_slot")),
        ),
        builder.let("init_parameters", builder.list_new(eval_type(builder), builder.use("frame_pointer_type"))),
        builder.foreach(
            builder.use("parameter_types"),
            "parameter_type",
            push(builder, builder.use("init_parameters"), builder.use("parameter_type")),
        ),
        builder.let(
            "init_function_type",
            function_type(
                builder,
                builder.use("init_parameters"),
                construct_with(builder, "type_void", builder.tuple()),
                builder.option_none(eval_type(builder)),
            ),
        ),
        builder.return_(
            builder.eresult_ok(
                ok_type,
                builder.record(
                    entry("frame_type", builder.use("frame_type")),
                    entry(
                        "init",
                        builder.concatenate(builder.string("@"), builder.use("function_name"), builder.string(".init")),
                    ),
                    entry(
                        "resume",
                        builder.concatenate(
                            builder.string("@"), builder.use("function_name"), builder.string(".resume")
                        ),
                    ),
                    entry(
                        "destroy",
                        builder.concatenate(
                            builder.string("@"), builder.use("function_name"), builder.string(".destroy")
                        ),
                    ),
                    entry(
                        "result",
                        builder.concatenate(
                            builder.string("@"), builder.use("function_name"), builder.string(".result")
                        ),
                    ),
                    entry("init_type", builder.use("init_function_type")),
                    entry("resume_type", builder.use("resume_type")),
                    entry(
                        "destroy_type",
                        function_type(
                            builder,
                            builder.list_new(eval_type(builder), builder.use("frame_pointer_type")),
                            construct_with(builder, "type_void", builder.tuple()),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry(
                        "result_type",
                        function_type(
                            builder,
                            builder.list_new(eval_type(builder), builder.use("frame_pointer_type")),
                            builder.use("function_result_type"),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry("throws", builder.field(builder.use("throws"), "is_some")),
                    entry("returns", builder.not_(builder.use("is_void"))),
                    entry("parameters", builder.use("parameter_types")),
                    entry("return_type", builder.use("function_result_type")),
                ),
            )
        ),
    ]


# The functions a coroutine splits into, each a dependency of its own under `<symbol>.<part>`.
DEPENDENCY_PARTS = ["init", "resume", "destroy", "result"]


def coroutine_result_type(builder):
    """What `coroutine_function` and `coroutine_dependency` yield: the frame type, the four functions (`init` checked:
    `type_coroutine_in`), `new` (the frame constructor over `init`: `type_coroutine_new`), the `await`, the `call`, the
    coroutine's declared function `type` (its parameters, result and exception: what a library taking a coroutine
    reads, `llvm.host_function_parts`) and its declared parameter types `parameters` and result type `return_type` (the
    language-level types of its `type`: what a library
    checking what a frame holds asks about, never the frame struct's own parts), whether it throws and returns, where
    its body is."""
    return builder.record(
        entry("frame_type", eval_type(builder)),
        *[entry(part, builder.module_builder.eval_value()) for part in DEPENDENCY_PARTS],
        entry("new", builder.module_builder.eval_value()),
        entry("await", builder.module_builder.eval_value()),
        entry("call", builder.module_builder.eval_value()),
        entry("type", eval_type(builder)),
        entry("throws", bool_type(builder)),
        entry("returns", bool_type(builder)),
        entry("parameters", builder.list_type(eval_type(builder))),
        entry("return_type", eval_type(builder)),
        entry("loc", target_builder.loc_type(builder)),
    )


def dependency_definitions(builder, statements):
    """`c_coroutine_dependency{name, parameters, type, body, siphash_cell, fails}` (exported as
    `llvm.coroutine_dependency`): a coroutine as dependencies, what a library module defines where an application's
    module defines a `coroutine_function`. The body compiles at the definition into a builder of the dependency's
    identity (`siphash_cell` the module's SipHash cell, as `function_dependency`), split as `coroutine_at` splits it;
    each of its four functions is a function dependency over its own cell holding that unit, named `<symbol>.<part>`
    (the symbol the identity's), so a module using any of them (a spawn, an await, a frame allocation) links that unit
    and, through its needs, the frame type. The result is `coroutine_function`'s record (`coroutine_result_type`); the
    body's compile errors are the module's (`function_module_throws`)."""
    llvm_ir._function_definition(
        builder,
        statements,
        "c_coroutine_dependency",
        builder.record(
            entry("name", string_type(builder)),
            entry("parameters", builder.list_type(string_type(builder))),
            entry("type", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
            entry("siphash_cell", object_type(builder, "dependency_cell")),
            entry("fails", object_type(builder, "failed_dependencies")),
        ),
        coroutine_result_type(builder),
    )
    target_builder.function_module_throws(builder, "c_coroutine_dependency")

    def part_symbol(part):
        return builder.concatenate(builder.use("symbol"), builder.string("." + part))

    def part_name(part):
        return builder.concatenate(argument(builder, "name"), builder.string("." + part))

    def dependency_of(part, parameters):
        """Statements binding `dependency_<part>` to the dependency type over the unit `<symbol>.<part>` and
        `value_<part>` to its value."""
        identity_name = "identity_" + part
        cell_name = "cell_" + part
        return [
            builder.let(identity_name, target_builder.fresh_unique(builder)),
            builder.let(
                cell_name,
                target_builder.cell_new(builder, "dependency_cell", builder.use(identity_name), part_name(part)),
            ),
            builder.foreach(
                builder.use("units"),
                "unit_" + part,
                builder.if_else(
                    builder.equal(
                        builder.call_method(builder.use("unit_" + part), "symbol", builder.tuple()), part_symbol(part)
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use(cell_name),
                            "set_unit",
                            target_builder.object_value(builder, "compiled_function", builder.use("unit_" + part)),
                        ),
                        builder.sequence(),
                    ),
                    builder.sequence(),
                ),
            ),
            builder.let(
                "dependency_" + part,
                construct(
                    builder,
                    "type_function_dependency",
                    entry("id", builder.use(identity_name)),
                    entry("name", part_name(part)),
                    entry("symbol", part_symbol(part)),
                    entry("parameters", parameters),
                    entry("type", builder.field(builder.use("split"), part + "_type")),
                    entry("strict", builder.boolean(False)),
                    entry("cell", builder.use(cell_name)),
                    entry("siphash_cell", argument(builder, "siphash_cell")),
                    entry("fails", argument(builder, "fails")),
                ),
            ),
            builder.let("value_" + part, lower_wrapper(builder, builder.use("dependency_" + part))),
        ]

    function_implementation(
        builder,
        statements,
        "c_coroutine_dependency",
        body(
            builder,
            builder.let("function_identity", target_builder.fresh_unique(builder)),
            builder.let(
                "new_module",
                llvm_ir._llvm_module_new(builder, builder.use("function_identity"), argument(builder, "siphash_cell")),
            ),
            builder.let(
                "symbol", target_builder.symbol_of(builder, argument(builder, "name"), builder.use("function_identity"))
            ),
            builder.let(
                "split",
                module_must(
                    builder,
                    builder.call_method(
                        builder.use("new_module"),
                        "coroutine_at",
                        builder.record(
                            entry("symbol", builder.use("symbol")),
                            *[
                                entry(field_name, argument(builder, field_name))
                                for field_name in ["name", "parameters", "type", "body"]
                            ],
                        ),
                    ),
                ),
            ),
            builder.let("units", builder.call_method(builder.use("new_module"), "funcs", builder.tuple())),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("units"), "len"), builder.int_of(len(DEPENDENCY_PARTS)))
                ),
                builder.module_builder.panic(builder.string("c_coro_dep: a coroutine's builder holds its four units")),
            ),
            builder.let("frame_parameters", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.let("init_parameters", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                push(builder, builder.use("init_parameters"), builder.use("parameter_name")),
            ),
            *dependency_of("init", builder.use("init_parameters")),
            *dependency_of("resume", builder.use("frame_parameters")),
            *dependency_of("destroy", builder.use("frame_parameters")),
            *dependency_of("result", builder.use("frame_parameters")),
            builder.return_(
                builder.record(
                    entry("frame_type", builder.field(builder.use("split"), "frame_type")),
                    entry(
                        "init",
                        lower_wrapper(
                            builder,
                            construct(builder, "type_coroutine_in", entry("function", builder.use("dependency_init"))),
                        ),
                    ),
                    *[entry(part, builder.use("value_" + part)) for part in DEPENDENCY_PARTS if part != "init"],
                    entry(
                        "new",
                        lower_wrapper(
                            builder,
                            construct(builder, "type_coroutine_new", entry("function", builder.use("dependency_init"))),
                        ),
                    ),
                    entry(
                        "await",
                        lower_wrapper(
                            builder,
                            construct(
                                builder,
                                "type_await",
                                entry("resume", builder.use("dependency_resume")),
                                entry("result", builder.use("dependency_result")),
                            ),
                        ),
                    ),
                    entry(
                        "call",
                        lower_wrapper(
                            builder,
                            construct(
                                builder,
                                "type_call",
                                entry("init", builder.use("dependency_init")),
                                entry("resume", builder.use("dependency_resume")),
                                entry("result", builder.use("dependency_result")),
                                entry("destroy", builder.use("dependency_destroy")),
                            ),
                        ),
                    ),
                    entry("type", argument(builder, "type")),
                    entry("throws", builder.field(builder.use("split"), "throws")),
                    entry("returns", builder.field(builder.use("split"), "returns")),
                    entry("parameters", builder.field(builder.use("split"), "parameters")),
                    entry("return_type", builder.field(builder.use("split"), "return_type")),
                    entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                )
            ),
        ),
    )


def outer_stage_definitions(builder, statements, exported, module_type):
    """`llvm.suspend` and `llvm.coroutine_function{module, name, parameters, type, body}` → `{frame_type, init,
    resume, destroy, result, await, call, new, type, throws, returns, parameters, return_type, loc}` (see the module
    docstring); `await` is the `type_await` value other coroutine bodies await this one with; `type` is the declared
    function type, `parameters` and `return_type` its
    declared parameter and result types, `throws` and `returns` say whether it throws and has a result, `loc` is where
    its body is (what a library checking a coroutine it takes reports errors at)."""
    exported.append("suspend")
    statements.append(
        builder.let("suspend", lower_wrapper(builder, lowered_type_instance(builder, "type_suspend", builder.tuple())))
    )
    target_builder.function_definition(
        builder,
        statements,
        "llvm",
        "coroutine_function",
        builder.record(
            entry("module", module_type),
            entry("name", string_type(builder)),
            entry("parameters", builder.list_type(string_type(builder))),
            entry("type", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
        ),
        coroutine_result_type(builder),
    )
    function_module_throws(builder, "coroutine_function")
    exported.append("coroutine_function")
    llvm_module = builder.use("calling_module")

    def global_type(reference, base):
        """Host expression: the global type naming the constant symbol `ref` of `base`."""
        return builder.module_builder.as_(
            builder.call(
                builder.field(builder.lower_use("type_stage"), "type_global_new"),
                builder.record(entry("ref", reference), entry("base", base), entry("mem", builder.boolean(False))),
            ),
            eval_type(builder),
        )

    def coroutine_in(object_name, function_name):
        """Host expression: the checked `init` (`type_coroutine_in`) or the frame constructor `new`
        (`type_coroutine_new`) over the global `function_name`, `init`'s."""
        return lower_wrapper(
            builder,
            builder.call(
                builder.field(builder.lower_use("type_stage"), object_name + "_new"),
                builder.record(entry("function", builder.use(function_name))),
            ),
        )

    function_implementation(
        builder,
        statements,
        "coroutine_function",
        body(
            builder,
            builder.let("calling_module", builder.call_method(argument(builder, "module"), "module", builder.tuple())),
            # the coroutine's functions compile into a builder of their own; the units join the module's
            builder.let("child_identity", builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())),
            builder.let("child_builder", builder.call_method(llvm_module, "child", builder.use("child_identity"))),
            builder.let(
                "split",
                module_must(
                    builder,
                    builder.call_method(
                        builder.use("child_builder"),
                        "coroutine_at",
                        builder.record(
                            entry(
                                "symbol",
                                builder.call_method(builder.use("child_builder"), "mint", argument(builder, "name")),
                            ),
                            *[
                                entry(field_name, argument(builder, field_name))
                                for field_name in ["name", "parameters", "type", "body"]
                            ],
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("child_builder"), "funcs", builder.tuple()),
                "unit",
                builder.push(builder.call_method(llvm_module, "funcs", builder.tuple()), builder.use("unit")),
            ),
            builder.let(
                "init_global",
                global_type(
                    builder.field(builder.use("split"), "init"), builder.field(builder.use("split"), "init_type")
                ),
            ),
            builder.let(
                "resume_global",
                global_type(
                    builder.field(builder.use("split"), "resume"), builder.field(builder.use("split"), "resume_type")
                ),
            ),
            builder.let(
                "destroy_global",
                global_type(
                    builder.field(builder.use("split"), "destroy"), builder.field(builder.use("split"), "destroy_type")
                ),
            ),
            builder.let(
                "result_global",
                global_type(
                    builder.field(builder.use("split"), "result"), builder.field(builder.use("split"), "result_type")
                ),
            ),
            builder.return_(
                builder.record(
                    entry("frame_type", builder.field(builder.use("split"), "frame_type")),
                    entry("init", coroutine_in("type_coroutine_in", "init_global")),
                    entry(
                        "resume", builder.call(builder.module_builder.eval_lower_empty(), builder.use("resume_global"))
                    ),
                    entry(
                        "destroy",
                        builder.call(builder.module_builder.eval_lower_empty(), builder.use("destroy_global")),
                    ),
                    entry(
                        "result", builder.call(builder.module_builder.eval_lower_empty(), builder.use("result_global"))
                    ),
                    entry("new", coroutine_in("type_coroutine_new", "init_global")),
                    entry("type", argument(builder, "type")),
                    entry("throws", builder.field(builder.use("split"), "throws")),
                    entry("returns", builder.field(builder.use("split"), "returns")),
                    entry("parameters", builder.field(builder.use("split"), "parameters")),
                    entry("return_type", builder.field(builder.use("split"), "return_type")),
                    entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                    entry(
                        "await",
                        lower_wrapper(
                            builder,
                            builder.call(
                                builder.field(builder.lower_use("type_stage"), "type_await_new"),
                                builder.record(
                                    entry("resume", builder.use("resume_global")),
                                    entry("result", builder.use("result_global")),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "call",
                        lower_wrapper(
                            builder,
                            builder.call(
                                builder.field(builder.lower_use("type_stage"), "type_call_new"),
                                builder.record(
                                    entry("init", builder.use("init_global")),
                                    entry("resume", builder.use("resume_global")),
                                    entry("result", builder.use("result_global")),
                                    entry("destroy", builder.use("destroy_global")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
