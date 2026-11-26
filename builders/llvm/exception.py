"""Exceptions on the llvm target, without an unwinder: a function declared to throw (`llvm.function_throws{parameters,
return_type, throws}`) returns through an aggregate, its ABI result `{ i1 threw, return_type, throws }` (`{ i1, throws
}` for a void function: `host_abi_return`), and every call of such a function reads the flag (the `excheck` instruction:
the flag and the exception value extracted from the aggregate). Inside a function, an exception in flight travels
between the compiler's landings (the cleanups of `eval.exc_dest`, a call's exception conversion, a catch) in a slot per
landing (`host_exception_slot`, keyed by the landing's label, so a transfer and its landing agree on the slot whichever
is made first):

- `llvm.throw(v)` (`type_throw`) converts `v` to the enclosing function's exception type and transfers it to the
  exception destination: a store into the landing's slot and a branch, or, past the last landing, the `throw`
  instruction;
- `exc_cleanup` lands, runs the cleanup, reloads the exception and transfers it on to the parent landing (or out);
  `cast_exception` lands, converts the callee's exception (loaded from the landing's slot: a value, not a binding,
  so an exception type that drops moves through unchanged) to the caller's and transfers it; `guarded` resolves the
  `excheck` of a call into a store to the destination's slot and a branch on the flag; `try_catch_finally` lands
  the catch's handler, moves the exception into the catch binding's slot (the clause's `slot`, the one the target's
  `initial_bind` made the binding over and handed back with it: whatever the binding's kind, a tracked owned one
  included, it starts out holding the exception, like a parameter's) and runs the arms into one join, the
  normal-path finally after it;

An exception in flight is a value moving between slots: only the catch binding owns it (it drops at the catch's end
unless moved out: rethrown, matched by move), so an exception type that drops is dropped exactly once.
- the function compile lowers what is left: an `excheck` nobody guarded (the exception leaves the function straight
  away) becomes a branch to a `throw`, and `throw` and `ret` become the ABI aggregate (`host_exceptions_expand`,
  `host_function_exits`).

Panics are not exceptions: `llvm.trap` stays a trap.
"""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    append_code,
    aspect_of,
    interface_call,
    body,
    callable_type,
    code_none,
    code_type,
    code_value_of,
    code_value_code,
    code_value_type,
    error_code_value,
    function_implementation,
    has_aspect,
    host_call,
    host_call_record,
    lowered_interface_call_no_argument,
    is_target_code,
    loc,
    aspect_of_type,
    lower_wrapper,
    lowered_object_type,
    lowered_type_instance,
    object_type,
    construct,
    ok_code_value,
    parameter_field,
    push,
    return_method,
    string_type,
    as_eresult,
    eval_type,
    unwrap_method,
    xx,
)
from . import llvm_ir


def optional_type(builder):
    return builder.call(builder.module_builder.types_option(), eval_type(builder))


def abi_of(builder, xx_, function_type):
    """Host expression: the ABI result type of the function type `function_type` (an `aspect_function`)."""
    return host_call_record(
        builder,
        "host_abi_return",
        entry("xx", xx_),
        entry(
            "return_type",
            lowered_interface_call_no_argument(
                builder, "aspect_function", "return_type", aspect_of(builder, xx_, function_type, "aspect_function")
            ),
        ),
        entry(
            "throws",
            lowered_interface_call_no_argument(
                builder, "aspect_function", "throws", aspect_of(builder, xx_, function_type, "aspect_function")
            ),
        ),
    )


def abi_result(builder, xx_, result, throws):
    return host_call_record(
        builder, "host_abi_return", entry("xx", xx_), entry("return_type", result), entry("throws", throws)
    )


def exception_slot(builder, module, label, type_):
    """Host expression: the slot (its pointer name) carrying the exception into the landing `label`."""
    return host_call_record(
        builder, "host_exception_slot", entry("module", module), entry("label", label), entry("type", type_)
    )


def throw_instruction(builder, loc_, exception):
    return llvm_ir._instruction(builder, loc_, "throw", entry("exception", exception))


def transfer(builder, out, destination, exception, module, loc_):
    """Statement: onto `out`, the exception value `exception` (an llvm_value) sent to the landing `destination` (an
    `option(jump_key)`): stored into the landing's slot, then the branch; past the last landing, the `throw`
    instruction."""
    return builder.match_of(
        destination,
        "__destination",
        None,
        entry(
            "some",
            builder.sequence(
                builder.let("__label", builder.call_method(module, "label_of", builder.use("__destination"))),
                push(
                    builder,
                    out,
                    llvm_ir._store_instruction(
                        builder,
                        loc_,
                        exception,
                        exception_slot(
                            builder, module, builder.use("__label"), llvm_ir._value_type_of(builder, exception)
                        ),
                    ),
                ),
                push(builder, out, llvm_ir._branch_instruction(builder, builder.use("__label"))),
            ),
        ),
        entry("none", push(builder, out, throw_instruction(builder, loc_, exception))),
    )


def _exception_type(builder, xx_):
    """Host expression: the exception type in flight in the context `xx_` (set: the compiler builds exception
    chains only inside a function with one)."""
    return builder.match_of(
        builder.field(xx_, "current_exception_type"),
        "__type",
        None,
        entry("some", builder.use("__type")),
        entry(
            "none",
            builder.module_builder.panic(
                builder.string("llvm: an exception chain in a context without an exception type")
            ),
        ),
    )


def _initial_bind(builder, xx_, loc_, type_, slot):
    """Host expression: the eresult of the binding of `type_` over the parameter slot `slot` (an `parameter_slot`; its
    own `initial_bind`)."""
    return interface_call(
        builder,
        builder.module_builder.eval_aspect_initial_bind(),
        "initial_bind",
        aspect_of_type(builder, xx_, type_, builder.module_builder.eval_aspect_initial_bind()),
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("slot", slot)),
    )


def host_definitions(builder, statements):
    """The host functions: `host_abi_return`, `host_exception_slot`, `host_guard` (an `excheck` resolved to a landing),
    `host_exceptions_expand` (the unguarded ones to `throw`s) and `host_function_exits` (`ret`/`throw` to the ABI
    aggregate)."""
    instruction_type = object_type(builder, "instruction")
    instructions_type = builder.list_type(instruction_type)
    i1 = llvm_ir._integer_type(builder, "i1")
    llvm_ir._function_definition(
        builder,
        statements,
        "host_abi_return",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("return_type", eval_type(builder)),
            entry("throws", optional_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "host_abi_return",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "throws"), "is_some")),
                return_method(builder, argument(builder, "return_type")),
            ),
            builder.let("elements", builder.list_new(eval_type(builder), i1)),
            builder.if_only(
                builder.not_(
                    has_aspect(builder, argument(builder, "xx"), argument(builder, "return_type"), "aspect_void")
                ),
                push(builder, builder.use("elements"), argument(builder, "return_type")),
            ),
            push(builder, builder.use("elements"), builder.field(argument(builder, "throws"), "value")),
            builder.let("keys", builder.list_new(builder.module_builder.types_constkey())),
            target_builder.count_let(builder, "key_index"),
            builder.foreach(
                builder.use("elements"),
                "_",
                builder.sequence(
                    push(
                        builder,
                        builder.use("keys"),
                        target_builder.index_key(builder, builder.field(builder.use("key_index"), "value")),
                    ),
                    builder.increment(builder.field(builder.use("key_index"), "value")),
                ),
            ),
            builder.return_(
                llvm_ir._composite_type(
                    builder, builder.use("elements"), builder.use("keys"), llvm_ir._held_new(builder)
                )
            ),
        ),
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "host_exception_slot",
        builder.record(
            entry("module", llvm_ir._llvm_module_type(builder)),
            entry("label", string_type(builder)),
            entry("type", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "host_exception_slot",
        body(
            builder,
            builder.let("slots", builder.call_method(argument(builder, "module"), "exception_slots", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("slots"), "has", argument(builder, "label")),
                return_method(builder, builder.call_method(builder.use("slots"), "get", argument(builder, "label"))),
            ),
            builder.let("slot", builder.call_method(argument(builder, "module"), "slot", argument(builder, "type"))),
            builder.call_method(
                builder.use("slots"), "put", builder.tuple(argument(builder, "label"), builder.use("slot"))
            ),
            builder.return_(builder.use("slot")),
        ),
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "host_guard",
        builder.record(
            entry("module", llvm_ir._llvm_module_type(builder)),
            entry("insts", instructions_type),
            entry("label", string_type(builder)),
        ),
        instructions_type,
    )
    function_implementation(
        builder,
        statements,
        "host_guard",
        body(
            builder,
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.foreach(
                argument(builder, "insts"),
                "instruction",
                builder.match_of(
                    builder.call_method(builder.use("instruction"), "kind", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("instruction")),
                    entry(
                        "exception_check",
                        builder.sequence(
                            builder.let("label_continue", llvm_ir._fresh_label(builder, argument(builder, "module"))),
                            builder.let("exception_value", parameter_field(builder, "exception")),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "store",
                                    entry("value", builder.use("exception_value")),
                                    entry(
                                        "pointer",
                                        exception_slot(
                                            builder,
                                            argument(builder, "module"),
                                            argument(builder, "label"),
                                            llvm_ir._value_type_of(builder, builder.use("exception_value")),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "br_conditional",
                                    entry("condition", parameter_field(builder, "flag")),
                                    entry("label_true", argument(builder, "label")),
                                    entry("label_false", builder.use("label_continue")),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._label_instruction(builder, builder.use("label_continue")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "host_exceptions_expand",
        builder.record(entry("module", llvm_ir._llvm_module_type(builder)), entry("insts", instructions_type)),
        instructions_type,
    )
    function_implementation(
        builder,
        statements,
        "host_exceptions_expand",
        body(
            builder,
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.foreach(
                argument(builder, "insts"),
                "instruction",
                builder.match_of(
                    builder.call_method(builder.use("instruction"), "kind", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("instruction")),
                    entry(
                        "exception_check",
                        builder.sequence(
                            builder.let("label_throw", llvm_ir._fresh_label(builder, argument(builder, "module"))),
                            builder.let("label_continue", llvm_ir._fresh_label(builder, argument(builder, "module"))),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "br_conditional",
                                    entry("condition", parameter_field(builder, "flag")),
                                    entry("label_true", builder.use("label_throw")),
                                    entry("label_false", builder.use("label_continue")),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._label_instruction(builder, builder.use("label_throw")),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                construct(
                                    builder,
                                    "instruction",
                                    entry(
                                        "kind",
                                        builder.call(
                                            builder.lower_use("instruction_throw"),
                                            builder.record(entry("exception", parameter_field(builder, "exception"))),
                                        ),
                                    ),
                                    entry(
                                        "loc", builder.call_method(builder.use("instruction"), "loc", builder.tuple())
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._label_instruction(builder, builder.use("label_continue")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # `host_function_exits{module, loc, insts, abi, throws, is_void}`: with `throws`, every `ret` returns `{0, value,
    # undef}` and every `throw` `{1, undef, exception}` (the value at 1, the exception last) of the aggregate `abi`;
    # without, the instructions stand (a `throw` cannot occur: the body had no exception type to throw along).
    llvm_ir._function_definition(
        builder,
        statements,
        "host_function_exits",
        builder.record(
            entry("module", llvm_ir._llvm_module_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("insts", instructions_type),
            entry("abi", eval_type(builder)),
            entry("throws", optional_type(builder)),
            entry("is_void", builder.module_builder.types_bool()),
        ),
        instructions_type,
    )

    def insertvalue(result, aggregate_option, value, index):
        return llvm_ir._instruction(
            builder,
            argument(builder, "loc"),
            "insertvalue",
            entry("result", aggregate_value(result)),
            entry("type", argument(builder, "abi")),
            entry("aggregate", aggregate_option),
            entry("value", value),
            entry("index", index),
        )

    def aggregate_value(register):
        return llvm_ir._llvm_value_new(builder, argument(builder, "abi"), register)

    def exit_statements(flag, part_option, index):
        """Statements pushing the aggregate `{flag, [part at index]}` and its `ret` onto `out`."""
        return builder.sequence(
            builder.let("aggregate_flag", llvm_ir._fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                insertvalue(
                    builder.use("aggregate_flag"),
                    builder.option_none(lowered_object_type(builder, "llvm_value")),
                    llvm_ir._llvm_value_new(builder, i1, builder.string(flag)),
                    builder.int_of(0),
                ),
            ),
            # (`flag`: `false` for a return, `true` for a throw)
            builder.match_of(
                part_option,
                "part_value",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("aggregate_part", llvm_ir._fresh(builder, argument(builder, "module"))),
                        push(
                            builder,
                            builder.use("out"),
                            insertvalue(
                                builder.use("aggregate_part"),
                                builder.option_some(
                                    lowered_object_type(builder, "llvm_value"),
                                    aggregate_value(builder.use("aggregate_flag")),
                                ),
                                builder.use("part_value"),
                                index,
                            ),
                        ),
                        push(
                            builder,
                            builder.use("out"),
                            llvm_ir._instruction(
                                builder,
                                argument(builder, "loc"),
                                "ret",
                                entry(
                                    "value",
                                    builder.option_some(
                                        lowered_object_type(builder, "llvm_value"),
                                        aggregate_value(builder.use("aggregate_part")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                entry(
                    "none",
                    push(
                        builder,
                        builder.use("out"),
                        llvm_ir._instruction(
                            builder,
                            argument(builder, "loc"),
                            "ret",
                            entry(
                                "value",
                                builder.option_some(
                                    lowered_object_type(builder, "llvm_value"),
                                    aggregate_value(builder.use("aggregate_flag")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

    function_implementation(
        builder,
        statements,
        "host_function_exits",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "throws"), "is_some")),
                return_method(builder, argument(builder, "insts")),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.let(
                "exception_index", builder.if_else(argument(builder, "is_void"), builder.int_of(1), builder.int_of(2))
            ),
            builder.foreach(
                argument(builder, "insts"),
                "instruction",
                builder.match_of(
                    builder.call_method(builder.use("instruction"), "kind", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("instruction")),
                    entry("ret", exit_statements("false", parameter_field(builder, "value"), builder.int_of(1))),
                    entry(
                        "throw",
                        exit_statements(
                            "true",
                            builder.option_some(
                                lowered_object_type(builder, "llvm_value"), parameter_field(builder, "exception")
                            ),
                            builder.use("exception_index"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )


def type_definitions(builder, statements):
    """`type_throw`: its call raises its argument, converted to the enclosing function's exception type, along the
    exception destination."""
    callable_type(
        builder,
        statements,
        "type_throw",
        builder.string("throw"),
        [],
        None,
        "binding_empty_value",
        [
            builder.let("module", llvm_ir._current_module(builder)),
            # the argument's conversion (to the enclosing function's exception type) and the exception destination
            # are both taken before any failure leaves
            *target_builder.deferred_method(
                builder,
                builder.module_builder.types_code_value(),
                (
                    "exception_value",
                    builder.match_of(
                        builder.field(xx(builder), "current_exception_type"),
                        "__type",
                        None,
                        entry(
                            "some",
                            as_eresult(
                                builder,
                                llvm_ir._operand(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("module"),
                                    builder.use("__type"),
                                    argument(builder, "argument"),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        entry(
                            "none",
                            error_code_value(
                                builder, loc(builder), "llvm throw: the enclosing function declares no exception type"
                            ),
                        ),
                    ),
                ),
                (
                    "destination",
                    builder.call(
                        builder.eval_builtin("exc_dest"),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                    ),
                ),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("exception_value"))),
            transfer(
                builder,
                builder.use("out"),
                builder.use("destination"),
                llvm_ir._llvm_value_of(builder, builder.use("exception_value")),
                builder.use("module"),
                loc(builder),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    builder.call(
                        builder.eval_builtin("code_value_control_ended"), llvm_ir._code_of(builder, builder.use("out"))
                    ),
                )
            ),
        ],
    )


def target_hooks(builder):
    """The exception hooks of `llvm_target` (see the module docstring)."""
    optional_code_type = builder.call(builder.module_builder.types_option(), code_type(builder))
    module = llvm_ir._inner_module(builder)

    def label_of(key):
        return builder.call_method(module, "label_of", key)

    return [
        entry(
            "initial_bind",
            body(
                builder,
                # a fresh slot, handed back with the binding the type's `initial_bind` made over it (the catch's
                # `try_catch_finally` stores the exception into it)
                builder.let(
                    "parameter_slot",
                    construct(
                        builder,
                        "parameter_slot",
                        entry("type", argument(builder, "type")),
                        entry("ptr", builder.call_method(module, "slot", argument(builder, "type"))),
                        entry("parts", builder.list_new(target_builder.lowered_object_type(builder, "parameter_slot"))),
                    ),
                ),
                builder.let(
                    "binding",
                    unwrap_method(
                        builder,
                        _initial_bind(
                            builder, xx(builder), loc(builder), argument(builder, "type"), builder.use("parameter_slot")
                        ),
                        builder.module_builder.types_initial_bind_result(),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(
                                entry("binding", builder.use("binding")), entry("slot", builder.use("parameter_slot"))
                            ),
                        ),
                    )
                ),
            ),
        ),
        entry(
            "cast_exception",
            body(
                builder,
                builder.let("label", label_of(argument(builder, "key"))),
                builder.let(
                    "slot", exception_slot(builder, module, builder.use("label"), argument(builder, "callee_exc"))
                ),
                # the callee's exception as a value (a load of the slot, emitted only with a conversion), converted
                builder.let("register", llvm_ir._fresh(builder, module)),
                builder.let(
                    "cast",
                    unwrap_method(
                        builder,
                        builder.call(
                            builder.eval_builtin("cast_value"),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("type", argument(builder, "caller_exc")),
                                entry(
                                    "cv",
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        llvm_ir._llvm_value_new(
                                            builder, argument(builder, "callee_exc"), builder.use("register")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        optional_code_type,
                    ),
                ),
                # A conversion without code only changes the static type (the llvm value is the same): no block,
                # so the core guards the call straight to `next`, or not at all when there is no `next`.
                builder.if_only(
                    builder.not_(is_target_code(builder, code_value_code(builder, builder.use("cast")))),
                    return_method(
                        builder, builder.eresult_ok(optional_code_type, builder.option_none(code_type(builder)))
                    ),
                ),
                builder.let("out", llvm_ir._instructions_new(builder)),
                push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("label"))),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder,
                        loc(builder),
                        builder.use("register"),
                        argument(builder, "callee_exc"),
                        builder.use("slot"),
                    ),
                ),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("cast"))),
                transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "next"),
                    llvm_ir._llvm_value_of(builder, builder.use("cast")),
                    module,
                    loc(builder),
                ),
                builder.return_(
                    builder.eresult_ok(
                        optional_code_type,
                        builder.option_some(code_type(builder), llvm_ir._code_of(builder, builder.use("out"))),
                    )
                ),
            ),
        ),
        entry(
            "exc_cleanup",
            body(
                builder,
                builder.let("exception_type", _exception_type(builder, xx(builder))),
                builder.let("label", label_of(argument(builder, "key"))),
                builder.let("out", llvm_ir._instructions_new(builder)),
                push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("label"))),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                builder.let("register", llvm_ir._fresh(builder, module)),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder,
                        loc(builder),
                        builder.use("register"),
                        builder.use("exception_type"),
                        exception_slot(builder, module, builder.use("label"), builder.use("exception_type")),
                    ),
                ),
                transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "parent"),
                    llvm_ir._llvm_value_new(builder, builder.use("exception_type"), builder.use("register")),
                    module,
                    loc(builder),
                ),
                builder.return_(builder.eresult_ok(code_type(builder), llvm_ir._code_of(builder, builder.use("out")))),
            ),
        ),
        entry(
            "guarded",
            body(
                builder,
                builder.return_(
                    builder.eresult_ok(
                        code_type(builder),
                        llvm_ir._code_of(
                            builder,
                            host_call_record(
                                builder,
                                "host_guard",
                                entry("module", module),
                                entry("insts", host_call(builder, "host_instructions", argument(builder, "inner"))),
                                entry("label", label_of(argument(builder, "dest"))),
                            ),
                        ),
                    )
                ),
            ),
        ),
        entry(
            "try_catch_finally",
            body(
                builder,
                builder.let("module", module),
                builder.let("out", llvm_ir._instructions_new(builder)),
                builder.let("end", llvm_ir._fresh_label(builder, builder.use("module"))),
                target_builder.arms_state(builder, entry("slot", builder.string_constant(""))),
                # the body's and the catch's results are both checked before any failure leaves
                target_builder.gather_let(builder, "__try_collected"),
                builder.module_builder.labeled(
                    "__try_body",
                    builder.sequence(
                        builder.let("branch_result", argument(builder, "body")),
                        llvm_ir._if_branch_statements(
                            builder,
                            "branch_result",
                            target_builder.fail_collect(
                                builder, "__try_collected", builder.module_builder.return_label("__try_body")
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    argument(builder, "catch"),
                    "clause",
                    None,
                    entry("none", builder.sequence()),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "__try_catch",
                            builder.sequence(
                                builder.let(
                                    "label", label_of(builder.field(argument(builder, "catch_handler"), "value"))
                                ),
                                builder.let("exception_type", builder.field(builder.use("clause"), "exc_type")),
                                push(
                                    builder,
                                    builder.use("out"),
                                    llvm_ir._label_instruction(builder, builder.use("label")),
                                ),
                                builder.let("register", llvm_ir._fresh(builder, builder.use("module"))),
                                push(
                                    builder,
                                    builder.use("out"),
                                    llvm_ir._load_instruction(
                                        builder,
                                        loc(builder),
                                        builder.use("register"),
                                        builder.use("exception_type"),
                                        exception_slot(
                                            builder,
                                            builder.use("module"),
                                            builder.use("label"),
                                            builder.use("exception_type"),
                                        ),
                                    ),
                                ),
                                # the catch binding's slot (made by `initial_bind`)
                                builder.let(
                                    "binding_pointer",
                                    builder.call_method(
                                        builder.call(
                                            builder.module_builder.must_reinterpret(),
                                            builder.tuple(
                                                builder.field(builder.use("clause"), "slot"),
                                                lowered_object_type(builder, "parameter_slot"),
                                            ),
                                        ),
                                        "ptr",
                                        builder.tuple(),
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use("out"),
                                    llvm_ir._store_instruction(
                                        builder,
                                        loc(builder),
                                        llvm_ir._llvm_value_new(
                                            builder, builder.use("exception_type"), builder.use("register")
                                        ),
                                        builder.use("binding_pointer"),
                                    ),
                                ),
                                builder.let("branch_result", builder.field(builder.use("clause"), "body")),
                                llvm_ir._if_branch_statements(
                                    builder,
                                    "branch_result",
                                    target_builder.fail_collect(
                                        builder, "__try_collected", builder.module_builder.return_label("__try_catch")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                target_builder.fail_gathered(builder, "__try_collected", target_builder.fail_return(builder)),
                builder.if_only(
                    builder.field(builder.use("arms_state"), "ended"),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                llvm_ir._code_of(builder, builder.use("out")),
                            ),
                        ),
                    ),
                ),
                push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("end"))),
                builder.match_of(
                    argument(builder, "finally_normal"),
                    "finally_code",
                    None,
                    entry("some", append_code(builder, builder.use("out"), builder.use("finally_code"))),
                    entry("none", builder.sequence()),
                ),
                *target_builder.arms_finish(builder, llvm_ir._code_of(builder, builder.use("out")), "try"),
                builder.let("result_register", llvm_ir._fresh(builder, builder.use("module"))),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder,
                        loc(builder),
                        builder.use("result_register"),
                        builder.field(builder.use("arms_state"), "type", "value"),
                        builder.field(builder.use("arms_state"), "slot"),
                    ),
                ),
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            llvm_ir._code_of(builder, builder.use("out")),
                            llvm_ir._llvm_value_new(
                                builder,
                                builder.field(builder.use("arms_state"), "type", "value"),
                                builder.use("result_register"),
                            ),
                        ),
                    )
                ),
            ),
        ),
    ]


def host_level_definitions(builder, statements, exported):
    """`llvm.throw`: the throw callable's lowering wrapper (`function_throws` is a type factory, exported with
    `function`)."""
    exported.append("throw")
    statements.append(
        builder.let("throw", lower_wrapper(builder, lowered_type_instance(builder, "type_throw", builder.tuple())))
    )
