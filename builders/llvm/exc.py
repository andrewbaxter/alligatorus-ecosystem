"""Exceptions on the llvm target, without an unwinder: a function declared to throw (`llvm.fn_throws{params, ret,
throws}`) returns through an aggregate, its ABI result `{ i1 threw, ret, throws }` (`{ i1, throws }` for a void
function: `h_abi_ret`), and every call of such a function reads the flag (the `excheck` instruction: the flag and
the exception value extracted from the aggregate). Inside a function, an exception in flight travels between the
compiler's landings (the cleanups of `eval.exc_dest`, a call's exception conversion, a catch) in a slot per landing
(`h_exc_slot`, keyed by the landing's label, so a transfer and its landing agree on the slot whichever is made first):

- `llvm.throw(v)` (`lthrow_t`) converts `v` to the enclosing function's exception type and transfers it to the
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
  away) becomes a branch to a `throw`, and `throw` and `ret` become the ABI aggregate (`h_exc_lower`, `h_fn_exits`).

Panics are not exceptions: `llvm.trap` stays a trap.
"""

from .. import target_mb
from ..eco_mb import entry
from ..target_mb import (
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
    """Host expression: the ABI result type of the function type `fn_ty` (an `lfn`)."""
    return host_call_record(
        builder,
        "h_abi_ret",
        entry("xx", xx_),
        entry(
            "ret",
            lowered_interface_call_no_argument(builder, "lfn", "ret", aspect_of(builder, xx_, function_type, "lfn")),
        ),
        entry(
            "throws",
            lowered_interface_call_no_argument(builder, "lfn", "throws", aspect_of(builder, xx_, function_type, "lfn")),
        ),
    )


def abi_result(builder, xx_, result, throws):
    return host_call_record(builder, "h_abi_ret", entry("xx", xx_), entry("ret", result), entry("throws", throws))


def exception_slot(builder, module, label, type_):
    """Host expression: the slot (its pointer name) carrying the exception into the landing `label`."""
    return host_call_record(builder, "h_exc_slot", entry("mod", module), entry("label", label), entry("ty", type_))


def throw_instruction(builder, loc_, exception):
    return llvm_ir._instruction(builder, loc_, "throw", entry("exc", exception))


def transfer(builder, out, destination, exception, module, loc_):
    """Statement: onto `out`, the exception value `exc` (an lval) sent to the landing `dest` (an `option(jump_key)`):
    stored into the landing's slot, then the branch; past the last landing, the `throw` instruction."""
    return builder.match_of(
        destination,
        "__d",
        None,
        entry(
            "some",
            builder.sequence(
                builder.let("__lbl", builder.call_method(module, "label_of", builder.use("__d"))),
                push(
                    builder,
                    out,
                    llvm_ir._store_instruction(
                        builder,
                        loc_,
                        exception,
                        exception_slot(
                            builder, module, builder.use("__lbl"), llvm_ir._value_type_of(builder, exception)
                        ),
                    ),
                ),
                push(builder, out, llvm_ir._branch_instruction(builder, builder.use("__lbl"))),
            ),
        ),
        entry("none", push(builder, out, throw_instruction(builder, loc_, exception))),
    )


def _exception_type(builder, xx_):
    """Host expression: the exception type in flight in the context `xx_` (set: the compiler builds exception
    chains only inside a function with one)."""
    return builder.match_of(
        builder.field(xx_, "current_exception_type"),
        "__t",
        None,
        entry("some", builder.use("__t")),
        entry(
            "none",
            builder.module_builder.panic(
                builder.string("llvm: an exception chain in a context without an exception type")
            ),
        ),
    )


def _initial_bind(builder, xx_, loc_, type_, slot):
    """Host expression: the eresult of the binding of `type_` over the parameter slot `slot` (an `lparam`; its own
    `initial_bind`)."""
    return interface_call(
        builder,
        builder.module_builder.eval_aspect_initial_bind(),
        "initial_bind",
        aspect_of_type(builder, xx_, type_, builder.module_builder.eval_aspect_initial_bind()),
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("slot", slot)),
    )


def host_definitions(builder, statements):
    """The host functions: `h_abi_ret`, `h_exc_slot`, `h_guard` (an `excheck` resolved to a landing), `h_exc_lower`
    (the unguarded ones to `throw`s) and `h_fn_exits` (`ret`/`throw` to the ABI aggregate)."""
    instruction_type = object_type(builder, "linst")
    instructions_type = builder.list_type(instruction_type)
    i1 = llvm_ir._integer_type(builder, "i1")
    llvm_ir._function_definition(
        builder,
        statements,
        "h_abi_ret",
        builder.record(
            entry("xx", target_mb.xx_type(builder)),
            entry("ret", eval_type(builder)),
            entry("throws", optional_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "h_abi_ret",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "throws"), "is_some")),
                return_method(builder, argument(builder, "ret")),
            ),
            builder.let("elems", builder.list_new(eval_type(builder), i1)),
            builder.if_only(
                builder.not_(has_aspect(builder, argument(builder, "xx"), argument(builder, "ret"), "lvoid")),
                push(builder, builder.use("elems"), argument(builder, "ret")),
            ),
            push(builder, builder.use("elems"), builder.field(argument(builder, "throws"), "value")),
            builder.let("keys", builder.list_new(builder.module_builder.types_constkey())),
            target_mb.count_let(builder, "ki"),
            builder.foreach(
                builder.use("elems"),
                "_",
                builder.sequence(
                    push(
                        builder,
                        builder.use("keys"),
                        target_mb.index_key(builder, builder.field(builder.use("ki"), "v")),
                    ),
                    builder.increment(builder.field(builder.use("ki"), "v")),
                ),
            ),
            builder.return_(
                llvm_ir._composite_type(builder, builder.use("elems"), builder.use("keys"), llvm_ir._held_new(builder))
            ),
        ),
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "h_exc_slot",
        builder.record(
            entry("mod", llvm_ir._llvm_module_type(builder)),
            entry("label", string_type(builder)),
            entry("ty", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "h_exc_slot",
        body(
            builder,
            builder.let("slots", builder.call_method(argument(builder, "mod"), "exc_slots", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("slots"), "has", argument(builder, "label")),
                return_method(builder, builder.call_method(builder.use("slots"), "get", argument(builder, "label"))),
            ),
            builder.let("s", builder.call_method(argument(builder, "mod"), "slot", argument(builder, "ty"))),
            builder.call_method(
                builder.use("slots"), "put", builder.tuple(argument(builder, "label"), builder.use("s"))
            ),
            builder.return_(builder.use("s")),
        ),
    )
    llvm_ir._function_definition(
        builder,
        statements,
        "h_guard",
        builder.record(
            entry("mod", llvm_ir._llvm_module_type(builder)),
            entry("insts", instructions_type),
            entry("label", string_type(builder)),
        ),
        instructions_type,
    )
    function_implementation(
        builder,
        statements,
        "h_guard",
        body(
            builder,
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.foreach(
                argument(builder, "insts"),
                "i0",
                builder.match_of(
                    builder.call_method(builder.use("i0"), "k", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("i0")),
                    entry(
                        "excheck",
                        builder.sequence(
                            builder.let("lc", llvm_ir._fresh_label(builder, argument(builder, "mod"))),
                            builder.let("exc", parameter_field(builder, "exc")),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "store",
                                    entry("val", builder.use("exc")),
                                    entry(
                                        "ptr",
                                        exception_slot(
                                            builder,
                                            argument(builder, "mod"),
                                            argument(builder, "label"),
                                            llvm_ir._value_type_of(builder, builder.use("exc")),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "condbr",
                                    entry("cond", parameter_field(builder, "flag")),
                                    entry("t", argument(builder, "label")),
                                    entry("f", builder.use("lc")),
                                ),
                            ),
                            push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("lc"))),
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
        "h_exc_lower",
        builder.record(entry("mod", llvm_ir._llvm_module_type(builder)), entry("insts", instructions_type)),
        instructions_type,
    )
    function_implementation(
        builder,
        statements,
        "h_exc_lower",
        body(
            builder,
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.foreach(
                argument(builder, "insts"),
                "i0",
                builder.match_of(
                    builder.call_method(builder.use("i0"), "k", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("i0")),
                    entry(
                        "excheck",
                        builder.sequence(
                            builder.let("lt_", llvm_ir._fresh_label(builder, argument(builder, "mod"))),
                            builder.let("lc", llvm_ir._fresh_label(builder, argument(builder, "mod"))),
                            push(
                                builder,
                                builder.use("out"),
                                llvm_ir._instruction_bare(
                                    builder,
                                    "condbr",
                                    entry("cond", parameter_field(builder, "flag")),
                                    entry("t", builder.use("lt_")),
                                    entry("f", builder.use("lc")),
                                ),
                            ),
                            push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("lt_"))),
                            push(
                                builder,
                                builder.use("out"),
                                construct(
                                    builder,
                                    "linst",
                                    entry(
                                        "k",
                                        builder.call(
                                            builder.lower_use("li_throw"),
                                            builder.record(entry("exc", parameter_field(builder, "exc"))),
                                        ),
                                    ),
                                    entry("loc", builder.call_method(builder.use("i0"), "loc", builder.tuple())),
                                ),
                            ),
                            push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("lc"))),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # `h_fn_exits{mod, loc, insts, abi, throws, is_void}`: with `throws`, every `ret` returns `{0, value, undef}` and
    # every `throw` `{1, undef, exception}` (the value at 1, the exception last) of the aggregate `abi`; without,
    # the instructions stand (a `throw` cannot occur: the body had no exception type to throw along).
    llvm_ir._function_definition(
        builder,
        statements,
        "h_fn_exits",
        builder.record(
            entry("mod", llvm_ir._llvm_module_type(builder)),
            entry("loc", target_mb.loc_type(builder)),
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
            "insv",
            entry("res", aggregate_value(result)),
            entry("ty", argument(builder, "abi")),
            entry("agg", aggregate_option),
            entry("val", value),
            entry("idx", index),
        )

    def aggregate_value(register):
        return llvm_ir._llvm_value_new(builder, argument(builder, "abi"), register)

    def exit_statements(flag, part_option, index):
        """Statements pushing the aggregate `{flag, [part at idx]}` and its `ret` onto `out`."""
        return builder.sequence(
            builder.let("r0", llvm_ir._fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                insertvalue(
                    builder.use("r0"),
                    builder.option_none(lowered_object_type(builder, "lval")),
                    llvm_ir._llvm_value_new(builder, i1, builder.string(flag)),
                    builder.int_of(0),
                ),
            ),
            # (`flag`: `false` for a return, `true` for a throw)
            builder.match_of(
                part_option,
                "pv",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("r1", llvm_ir._fresh(builder, argument(builder, "mod"))),
                        push(
                            builder,
                            builder.use("out"),
                            insertvalue(
                                builder.use("r1"),
                                builder.option_some(
                                    lowered_object_type(builder, "lval"), aggregate_value(builder.use("r0"))
                                ),
                                builder.use("pv"),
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
                                    "val",
                                    builder.option_some(
                                        lowered_object_type(builder, "lval"), aggregate_value(builder.use("r1"))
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
                                "val",
                                builder.option_some(
                                    lowered_object_type(builder, "lval"), aggregate_value(builder.use("r0"))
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
        "h_fn_exits",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "throws"), "is_some")),
                return_method(builder, argument(builder, "insts")),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            builder.let("exc_idx", builder.if_else(argument(builder, "is_void"), builder.int_of(1), builder.int_of(2))),
            builder.foreach(
                argument(builder, "insts"),
                "i0",
                builder.match_of(
                    builder.call_method(builder.use("i0"), "k", builder.tuple()),
                    "p",
                    push(builder, builder.use("out"), builder.use("i0")),
                    entry("ret", exit_statements("false", parameter_field(builder, "val"), builder.int_of(1))),
                    entry(
                        "throw",
                        exit_statements(
                            "true",
                            builder.option_some(lowered_object_type(builder, "lval"), parameter_field(builder, "exc")),
                            builder.use("exc_idx"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )


def type_definitions(builder, statements):
    """`lthrow_t`: its call raises its argument, converted to the enclosing function's exception type, along the
    exception destination."""
    callable_type(
        builder,
        statements,
        "lthrow_t",
        builder.string("throw"),
        [],
        None,
        "lebinding",
        [
            builder.let("mod", llvm_ir._current_module(builder)),
            # the argument's conversion (to the enclosing function's exception type) and the exception destination
            # are both taken before any failure leaves
            *target_mb.deferred_method(
                builder,
                builder.module_builder.types_code_value(),
                (
                    "v",
                    builder.match_of(
                        builder.field(xx(builder), "current_exception_type"),
                        "__t",
                        None,
                        entry(
                            "some",
                            as_eresult(
                                builder,
                                llvm_ir._operand(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("mod"),
                                    builder.use("__t"),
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
                    "dest",
                    builder.call(
                        builder.eval_builtin("exc_dest"),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                    ),
                ),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            transfer(
                builder,
                builder.use("out"),
                builder.use("dest"),
                llvm_ir._llvm_value_of(builder, builder.use("v")),
                builder.use("mod"),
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
    """The exception hooks of `ltarget` (see the module docstring)."""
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
                    "ps",
                    construct(
                        builder,
                        "lparam",
                        entry("ty", argument(builder, "type")),
                        entry("ptr", builder.call_method(module, "slot", argument(builder, "type"))),
                        entry("parts", builder.list_new(target_mb.lowered_object_type(builder, "lparam"))),
                    ),
                ),
                builder.let(
                    "b",
                    unwrap_method(
                        builder,
                        _initial_bind(builder, xx(builder), loc(builder), argument(builder, "type"), builder.use("ps")),
                        builder.module_builder.types_initial_bind_result(),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(entry("binding", builder.use("b")), entry("slot", builder.use("ps"))),
                        ),
                    )
                ),
            ),
        ),
        entry(
            "cast_exception",
            body(
                builder,
                builder.let("k", label_of(argument(builder, "key"))),
                builder.let("s", exception_slot(builder, module, builder.use("k"), argument(builder, "callee_exc"))),
                # the callee's exception as a value (a load of the slot, emitted only with a conversion), converted
                builder.let("r", llvm_ir._fresh(builder, module)),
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
                                            builder, argument(builder, "callee_exc"), builder.use("r")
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
                push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("k"))),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder, loc(builder), builder.use("r"), argument(builder, "callee_exc"), builder.use("s")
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
                builder.let("t", _exception_type(builder, xx(builder))),
                builder.let("k", label_of(argument(builder, "key"))),
                builder.let("out", llvm_ir._instructions_new(builder)),
                push(builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("k"))),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                builder.let("r", llvm_ir._fresh(builder, module)),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder,
                        loc(builder),
                        builder.use("r"),
                        builder.use("t"),
                        exception_slot(builder, module, builder.use("k"), builder.use("t")),
                    ),
                ),
                transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "parent"),
                    llvm_ir._llvm_value_new(builder, builder.use("t"), builder.use("r")),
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
                                "h_guard",
                                entry("mod", module),
                                entry("insts", host_call(builder, "h_insts", argument(builder, "inner"))),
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
                builder.let("mod", module),
                builder.let("out", llvm_ir._instructions_new(builder)),
                builder.let("end", llvm_ir._fresh_label(builder, builder.use("mod"))),
                target_mb.arms_state(builder, entry("slot", builder.string_constant(""))),
                # the body's and the catch's results are both checked before any failure leaves
                target_mb.gather_let(builder, "__trc"),
                builder.module_builder.labeled(
                    "__trb",
                    builder.sequence(
                        builder.let("b", argument(builder, "body")),
                        llvm_ir._if_branch_statements(
                            builder,
                            "b",
                            target_mb.fail_collect(builder, "__trc", builder.module_builder.return_label("__trb")),
                        ),
                    ),
                ),
                builder.match_of(
                    argument(builder, "catch"),
                    "c",
                    None,
                    entry("none", builder.sequence()),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "__trk",
                            builder.sequence(
                                builder.let("k", label_of(builder.field(argument(builder, "catch_handler"), "value"))),
                                builder.let("t", builder.field(builder.use("c"), "exc_type")),
                                push(
                                    builder, builder.use("out"), llvm_ir._label_instruction(builder, builder.use("k"))
                                ),
                                builder.let("r", llvm_ir._fresh(builder, builder.use("mod"))),
                                push(
                                    builder,
                                    builder.use("out"),
                                    llvm_ir._load_instruction(
                                        builder,
                                        loc(builder),
                                        builder.use("r"),
                                        builder.use("t"),
                                        exception_slot(builder, builder.use("mod"), builder.use("k"), builder.use("t")),
                                    ),
                                ),
                                # the catch binding's slot (made by `initial_bind`)
                                builder.let(
                                    "bptr",
                                    builder.call_method(
                                        builder.call(
                                            builder.module_builder.must_reinterpret(),
                                            builder.tuple(
                                                builder.field(builder.use("c"), "slot"),
                                                lowered_object_type(builder, "lparam"),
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
                                        llvm_ir._llvm_value_new(builder, builder.use("t"), builder.use("r")),
                                        builder.use("bptr"),
                                    ),
                                ),
                                builder.let("b", builder.field(builder.use("c"), "body")),
                                llvm_ir._if_branch_statements(
                                    builder,
                                    "b",
                                    target_mb.fail_collect(
                                        builder, "__trc", builder.module_builder.return_label("__trk")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                target_mb.fail_gathered(builder, "__trc", target_mb.fail_return(builder)),
                builder.if_only(
                    builder.field(builder.use("st"), "ended"),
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
                    "f",
                    None,
                    entry("some", append_code(builder, builder.use("out"), builder.use("f"))),
                    entry("none", builder.sequence()),
                ),
                *target_mb.arms_finish(builder, llvm_ir._code_of(builder, builder.use("out")), "try"),
                builder.let("rv", llvm_ir._fresh(builder, builder.use("mod"))),
                push(
                    builder,
                    builder.use("out"),
                    llvm_ir._load_instruction(
                        builder,
                        loc(builder),
                        builder.use("rv"),
                        builder.field(builder.use("st"), "ty", "value"),
                        builder.field(builder.use("st"), "slot"),
                    ),
                ),
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            llvm_ir._code_of(builder, builder.use("out")),
                            llvm_ir._llvm_value_new(
                                builder, builder.field(builder.use("st"), "ty", "value"), builder.use("rv")
                            ),
                        ),
                    )
                ),
            ),
        ),
    ]


def host_level_definitions(builder, statements, exported):
    """`llvm.throw`: the throw callable's lowering wrapper (`fn_throws` is a type factory, exported with `fn`)."""
    exported.append("throw")
    statements.append(
        builder.let("throw", lower_wrapper(builder, lowered_type_instance(builder, "lthrow_t", builder.tuple())))
    )
