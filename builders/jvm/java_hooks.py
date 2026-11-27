"""java.atz, part four: the target's hooks (`eval.target`). Blocks are labels: an exit stores its value into the
landing's local and jumps; a landing marks its label and reads that local. Exceptions travel as `AtThrown` objects:
a guarded region is an exception table entry whose handler is the landing's label (the JVM enters it with the
exception on the stack), a transfer between landings pushes the exception and jumps, so a landing always starts
with the exception on the stack and stores it into its own local; a landing with no next landing rethrows
(`athrow`). `if`/`match` arms jump over each other and assign a result local; `loop` jumps back; `try` lays out the
body, the catch (unboxing the exception into the catch's slot) and the join."""

import functools

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    body,
    cast_value,
    code_none,
    code_type,
    code_value_no_value,
    code_value_code,
    code_value_ended,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    error_code_value,
    inner_field,
    is_target_code,
    loc,
    construct,
    ok_code_value,
    reinterpret,
    return_method,
    xx,
)
from .java_core import (
    append_code,
    class_of,
    code_of,
    java_code_value,
    fresh_local,
    host_call,
    instructions_new,
    is_java,
    load,
    store_into,
    value_type,
    width_of,
    current_module,
)
from .java_declarations import exception_transfer
from .java_types import java_bool_type


def _label_of(builder, key, module=None):
    return builder.call_method(inner_field(builder, "module") if module is None else module, "label_of", key)


def _exception_local(builder, key, module=None):
    return builder.call_method(inner_field(builder, "module") if module is None else module, "exc_local", key)


def _exit_local(builder, key, type_, module=None):
    return builder.call_method(
        inner_field(builder, "module") if module is None else module,
        "exit_local",
        builder.tuple(key, width_of(builder, xx(builder), type_)),
    )


def _arm_statements(builder, shorthands, code_value_name, fail):
    """Appends an arm's code to `arm_out` and, for a valued arm, the store of its value into the result local
    (allocated by the first valued arm, typed by it): `target_builder.arm_statements`."""
    return target_builder.arm_statements(
        builder,
        code_value_name,
        fail,
        lambda code_value: is_java(builder, xx(builder), code_value),
        lambda type_: value_type(builder, xx(builder), type_),
        lambda binding_value: [
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(builder.use("arms_state"), "res"), builder.int_of(0)),
                builder.module_builder.set(
                    builder.field(builder.use("arms_state"), "res"),
                    fresh_local(
                        builder, builder.use("module"), builder.field(builder.use("arms_state"), "type", "value")
                    ),
                ),
            ),
            load(builder, builder.use("arm_out"), binding_value),
            store_into(
                builder,
                builder.use("arm_out"),
                builder.field(builder.use("arms_state"), "res"),
                builder.field(builder.use("arms_state"), "type", "value"),
            ),
        ],
    )


def _arms_layout(builder, shorthands, *prefix, cast_conditions):
    """A structured `if`/`match` over `arms` (`{condition, body}`) and `else_arm` the statements `prefix` bind (the
    module function `java_arms`; `cast_conditions`: the conditions are converted to bool first)."""
    return body(
        builder,
        builder.let("module", current_module(builder)),
        builder.let("out", instructions_new(builder)),
        *prefix,
        builder.return_(
            target_builder.module_function_call(
                builder,
                _java_arms(builder, shorthands),
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("module", builder.use("module")),
                entry("out", builder.use("out")),
                entry("arms", builder.use("arms")),
                entry("else_arm", builder.use("else_arm")),
                entry(
                    "cast", target_builder.bool_true(builder) if cast_conditions else target_builder.bool_false(builder)
                ),
            )
        ),
    )


def _arm_type(builder):
    return builder.record(
        entry("condition", target_builder.code_value_type(builder)),
        entry("body", target_builder.code_value_type(builder)),
    )


def _java_arms(builder, shorthands):
    """The module function: the structured arms `arms` and `else_arm` onto `out` (at labels of `module`): each
    condition's code (converted to bool when `cast`), its load and a jump over the arm when false; a valued arm stores
    into the result local and jumps to the end."""

    def arms():
        return body(
            builder,
            builder.let("module", argument(builder, "module")),
            builder.let("out", argument(builder, "out")),
            builder.let("arms", argument(builder, "arms")),
            builder.let("else_arm", argument(builder, "else_arm")),
            target_builder.arms_state(builder, entry("res", builder.int_of(-1))),
            builder.let("end", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
            target_builder.gather_let(builder, "__arm_errors"),
            builder.foreach(
                builder.use("arms"),
                "branch",
                builder.sequence(
                    builder.let("next", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
                    builder.module_builder.labeled(
                        "__arm_condition",
                        builder.sequence(
                            builder.let(
                                "arm_condition",
                                builder.if_else(
                                    argument(builder, "cast"),
                                    target_builder.unwrap_or(
                                        builder,
                                        cast_value(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            java_bool_type(builder),
                                            builder.field(builder.use("branch"), "condition"),
                                        ),
                                        target_builder.fail_collect(
                                            builder,
                                            "__arm_errors",
                                            builder.module_builder.return_label("__arm_condition"),
                                        ),
                                    ),
                                    builder.field(builder.use("branch"), "condition"),
                                ),
                            ),
                            append_code(
                                builder, builder.use("out"), code_value_code(builder, builder.use("arm_condition"))
                            ),
                            load(builder, builder.use("out"), builder.use("arm_condition")),
                            target_builder.push(
                                builder, builder.use("out"), shorthands.jump("ifeq", builder.use("next"))
                            ),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__arm_body",
                        builder.sequence(
                            builder.let("arm_out", builder.use("out")),
                            builder.let("arm_body", builder.field(builder.use("branch"), "body")),
                            _arm_statements(
                                builder,
                                shorthands,
                                "arm_body",
                                target_builder.fail_collect(
                                    builder, "__arm_errors", builder.module_builder.return_label("__arm_body")
                                ),
                            ),
                            builder.if_only(
                                builder.not_(code_value_ended(builder, builder.use("arm_body"))),
                                target_builder.push(
                                    builder, builder.use("out"), shorthands.jump("goto", builder.use("end"))
                                ),
                            ),
                        ),
                    ),
                    target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("next"))),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("else_arm"), "is_some"),
                builder.module_builder.labeled(
                    "__arm_else",
                    builder.sequence(
                        builder.let("arm_out", builder.use("out")),
                        builder.let("arm_body", builder.field(builder.use("else_arm"), "value")),
                        _arm_statements(
                            builder,
                            shorthands,
                            "arm_body",
                            target_builder.fail_collect(
                                builder, "__arm_errors", builder.module_builder.return_label("__arm_else")
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(builder, "__arm_errors", target_builder.fail_return(builder)),
            builder.if_only(
                builder.not_(builder.field(builder.use("else_arm"), "is_some")), target_builder.arms_no_else(builder)
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("arms_state"), "ended")),
                target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("end"))),
            ),
            *target_builder.arms_finish(builder, code_of(builder, builder.use("out")), "if"),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        builder.field(builder.use("arms_state"), "type", "value"),
                        shorthands.operand("local", index=builder.field(builder.use("arms_state"), "res")),
                    ),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_arms",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("module", functools.partial(target_builder.object_type, builder, "java_module")),
            ("out", lambda: builder.list_type(builder.use("java_instruction_type"))),
            ("arms", lambda: builder.list_type(_arm_type(builder))),
            (
                "else_arm",
                lambda: builder.call(builder.module_builder.types_option(), target_builder.code_value_type(builder)),
            ),
            ("cast", functools.partial(target_builder.bool_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), target_builder.code_value_type(builder)),
        arms,
    )


def if_hook(builder, shorthands):
    return target_builder.if_arms(
        builder,
        lambda builder, *prefix, cast_conditions: _arms_layout(
            builder, shorthands, *prefix, cast_conditions=cast_conditions
        ),
    )


def match_hook(builder, shorthands):
    return target_builder.match_arms(
        builder,
        lambda builder, *prefix, cast_conditions: _arms_layout(
            builder, shorthands, *prefix, cast_conditions=cast_conditions
        ),
        "java",
    )


def exception_hooks(builder, shorthands):
    option_code_type = builder.call(builder.module_builder.types_option(), code_type(builder))
    return [
        entry(
            "jump",
            builder.eresult_ok(
                code_type(builder),
                code_of(
                    builder,
                    builder.list_new(
                        builder.lower(builder.use("java_instruction_type")),
                        shorthands.jump("goto", _label_of(builder, argument(builder, "dest"))),
                    ),
                ),
            ),
        ),
        entry(
            "guarded",
            body(
                builder,
                builder.let("inner_instructions", host_call(builder, "host_instructions", argument(builder, "inner"))),
                builder.if_only(
                    builder.equal(builder.field(builder.use("inner_instructions"), "len"), builder.int_of(0)),
                    return_method(builder, builder.eresult_ok(code_type(builder), argument(builder, "inner"))),
                ),
                builder.let("module", inner_field(builder, "module")),
                builder.let("start_label", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
                builder.let("end_label", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
                builder.let("out", instructions_new(builder)),
                builder.call_method(builder.use("module"), "dest_used", argument(builder, "dest")),
                target_builder.push(
                    builder,
                    builder.use("out"),
                    shorthands.symbolic_instruction(
                        "guard",
                        start=builder.use("start_label"),
                        end=builder.use("end_label"),
                        handler=_label_of(builder, argument(builder, "dest")),
                        dest=argument(builder, "dest"),
                    ),
                ),
                target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("start_label"))),
                builder.foreach(
                    builder.use("inner_instructions"),
                    "instruction",
                    target_builder.push(builder, builder.use("out"), builder.use("instruction")),
                ),
                target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("end_label"))),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        # the landing of a call's exception: the callee's exception (its class caught), converted to the caller's,
        # moves on; identical classes need no code (the call is guarded straight to the next landing)
        entry(
            "cast_exception",
            body(
                builder,
                builder.let("module", inner_field(builder, "module")),
                builder.let("exception_local", _exception_local(builder, argument(builder, "key"))),
                builder.let(
                    "exception_code_value",
                    java_code_value(
                        builder,
                        code_none(builder, loc(builder)),
                        argument(builder, "callee_exc"),
                        shorthands.operand("local", index=builder.use("exception_local")),
                        True,
                    ),
                ),
                builder.let(
                    "code_value",
                    builder.match_eresult(
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "caller_exc"),
                            builder.use("exception_code_value"),
                        ),
                        "__result_value",
                        builder.use("__result_value"),
                        return_method(builder, builder.eresult_errors(option_code_type, builder.use("__result_value"))),
                    ),
                ),
                builder.if_only(
                    builder.not_(is_target_code(builder, code_value_code(builder, builder.use("code_value")))),
                    return_method(
                        builder, builder.eresult_ok(option_code_type, builder.option_none(code_type(builder)))
                    ),
                ),
                builder.call_method(
                    builder.use("module"),
                    "landing_classes",
                    builder.record(
                        entry("key", argument(builder, "key")),
                        entry("class", class_of(builder, xx(builder), argument(builder, "callee_exc"))),
                    ),
                ),
                builder.let("out", instructions_new(builder)),
                target_builder.push(
                    builder, builder.use("out"), shorthands.mark(_label_of(builder, argument(builder, "key")))
                ),
                target_builder.push(
                    builder, builder.use("out"), shorthands.local("astore", builder.use("exception_local"))
                ),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
                load(builder, builder.use("out"), builder.use("code_value")),
                exception_transfer(
                    builder, shorthands, builder.use("out"), argument(builder, "next"), builder.use("module")
                ),
                builder.return_(
                    builder.eresult_ok(
                        option_code_type, builder.option_some(code_type(builder), code_of(builder, builder.use("out")))
                    )
                ),
            ),
        ),
        # an unwinding cleanup: its landing, the drops, then on to the parent landing (or out of the function)
        entry(
            "exc_cleanup",
            body(
                builder,
                builder.let("module", inner_field(builder, "module")),
                builder.call_method(
                    builder.use("module"),
                    "landing_parents",
                    builder.record(
                        entry("key", argument(builder, "key")), entry("parent", argument(builder, "parent"))
                    ),
                ),
                builder.let("key_label", _label_of(builder, argument(builder, "key"))),
                builder.let("exception_local", _exception_local(builder, argument(builder, "key"))),
                builder.let("out", instructions_new(builder)),
                target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("key_label"))),
                target_builder.push(
                    builder, builder.use("out"), shorthands.local("astore", builder.use("exception_local"))
                ),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                target_builder.push(
                    builder, builder.use("out"), shorthands.local("aload", builder.use("exception_local"))
                ),
                exception_transfer(
                    builder, shorthands, builder.use("out"), argument(builder, "parent"), builder.use("module")
                ),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        # a cleanup on a block exit's way out: a carried value moves on to the next landing's local
        entry(
            "exit_trampoline",
            body(
                builder,
                builder.let("module", inner_field(builder, "module")),
                builder.let("out", instructions_new(builder)),
                target_builder.push(
                    builder, builder.use("out"), shorthands.mark(_label_of(builder, argument(builder, "key")))
                ),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                builder.if_only(
                    builder.field(argument(builder, "argument"), "is_some"),
                    builder.sequence(
                        builder.let("argument_type", builder.field(argument(builder, "argument"), "value")),
                        target_builder.push(
                            builder,
                            builder.use("out"),
                            shorthands.symbolic_instruction(
                                "local",
                                opcode=load_opcode(builder, builder.use("argument_type")),
                                index=_exit_local(builder, argument(builder, "key"), builder.use("argument_type")),
                            ),
                        ),
                        store_into(
                            builder,
                            builder.use("out"),
                            _exit_local(builder, argument(builder, "next"), builder.use("argument_type")),
                            builder.use("argument_type"),
                        ),
                    ),
                ),
                target_builder.push(
                    builder, builder.use("out"), shorthands.jump("goto", _label_of(builder, argument(builder, "next")))
                ),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        entry(
            "initial_bind",
            body(
                builder,
                builder.let(
                    "binding",
                    construct(
                        builder,
                        "java_binding",
                        entry("index", fresh_local(builder, inner_field(builder, "module"), argument(builder, "type"))),
                        entry("type", argument(builder, "type")),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(
                                entry("binding", builder.use("binding")), entry("slot", builder.use("binding"))
                            ),
                        ),
                    )
                ),
            ),
        ),
        entry("try_catch_finally", try_hook(builder, shorthands)),
    ]


def load_opcode(builder, type_):
    return target_builder.host_call_record(builder, "host_load_opcode", entry("xx", xx(builder)), entry("type", type_))


def try_hook(builder, shorthands):
    catch_ = argument(builder, "catch")
    return body(
        builder,
        builder.let("module", inner_field(builder, "module")),
        builder.let("join", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
        target_builder.arms_state(builder, entry("res", builder.int_of(-1))),
        builder.let("arm_out", instructions_new(builder)),
        builder.let("try_body", argument(builder, "body")),
        target_builder.gather_let(builder, "__try_errors"),
        builder.module_builder.labeled(
            "__try_body",
            _arm_statements(
                builder,
                shorthands,
                "try_body",
                target_builder.fail_collect(builder, "__try_errors", builder.module_builder.return_label("__try_body")),
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, argument(builder, "body"))),
            target_builder.push(builder, builder.use("arm_out"), shorthands.jump("goto", builder.use("join"))),
        ),
        # the catch landing: only when some guard transfers to it (an unreached handler is dead code); the exception
        # (its class the catch slot's) is stored straight into the slot
        builder.if_only(
            target_builder.and_bool(
                builder,
                builder.field(catch_, "is_some"),
                builder.call_method(
                    builder.use("module"), "dest_is_used", builder.field(argument(builder, "catch_handler"), "value")
                ),
            ),
            builder.module_builder.labeled(
                "__try_catch",
                builder.sequence(
                    builder.let("catch_case", builder.field(catch_, "value")),
                    builder.let("handler_key", builder.field(argument(builder, "catch_handler"), "value")),
                    builder.let("handler_label", _label_of(builder, builder.use("handler_key"))),
                    builder.let(
                        "slot", reinterpret(builder, builder.field(builder.use("catch_case"), "slot"), "java_binding")
                    ),
                    builder.call_method(
                        builder.use("module"),
                        "landing_classes",
                        builder.record(
                            entry("key", builder.use("handler_key")),
                            entry(
                                "class",
                                class_of(
                                    builder,
                                    xx(builder),
                                    builder.call_method(builder.use("slot"), "type", builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                    target_builder.push(builder, builder.use("arm_out"), shorthands.mark(builder.use("handler_label"))),
                    store_into(
                        builder,
                        builder.use("arm_out"),
                        builder.call_method(builder.use("slot"), "index", builder.tuple()),
                        builder.call_method(builder.use("slot"), "type", builder.tuple()),
                    ),
                    builder.let("catch_body", builder.field(builder.use("catch_case"), "body")),
                    _arm_statements(
                        builder,
                        shorthands,
                        "catch_body",
                        target_builder.fail_collect(
                            builder, "__try_errors", builder.module_builder.return_label("__try_catch")
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("catch_body"))),
                        target_builder.push(
                            builder, builder.use("arm_out"), shorthands.jump("goto", builder.use("join"))
                        ),
                    ),
                ),
            ),
        ),
        target_builder.fail_gathered(builder, "__try_errors", target_builder.fail_return(builder)),
        builder.if_only(
            builder.not_(builder.field(builder.use("arms_state"), "ended")),
            target_builder.push(builder, builder.use("arm_out"), shorthands.mark(builder.use("join"))),
        ),
        builder.if_only(
            builder.field(argument(builder, "finally_normal"), "is_some"),
            append_code(builder, builder.use("arm_out"), builder.field(argument(builder, "finally_normal"), "value")),
        ),
        *target_builder.arms_finish(builder, code_of(builder, builder.use("arm_out")), "try"),
        builder.return_(
            ok_code_value(
                builder,
                java_code_value(
                    builder,
                    code_of(builder, builder.use("arm_out")),
                    builder.field(builder.use("arms_state"), "type", "value"),
                    shorthands.operand("local", index=builder.field(builder.use("arms_state"), "res")),
                ),
            )
        ),
    )


def target_implementation(builder, statements, shorthands):
    """The `java_target` object's implementation of `eval.target`."""
    statements.append(
        builder.implement_interface(
            builder.use("java_target"),
            builder.module_builder.eval_target(),
            *exception_hooks(builder, shorthands),
            entry(
                "seq",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    builder.let("seen_state", builder.record(entry("seen", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "entry_code",
                        builder.sequence(
                            append_code(builder, builder.use("out"), builder.use("entry_code")),
                            builder.if_only(
                                is_target_code(builder, builder.use("entry_code")),
                                builder.module_builder.set(
                                    builder.field(builder.use("seen_state"), "seen"), builder.int_of(1)
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("seen_state"), "seen"), builder.int_of(1)),
                                code_of(builder, builder.use("out")),
                                code_none(builder, loc(builder)),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "land",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    target_builder.push(
                        builder, builder.use("out"), shorthands.mark(_label_of(builder, argument(builder, "dest")))
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                code_value_type(builder),
                                code_value_no_value(builder, code_of(builder, builder.use("out"))),
                            ),
                        ),
                    ),
                    builder.let("argument_type", builder.field(argument(builder, "argument"), "value")),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("argument_type"),
                                shorthands.operand(
                                    "local",
                                    index=_exit_local(builder, argument(builder, "dest"), builder.use("argument_type")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            *target_builder.structural_exits(builder),
            target_builder.exit_value_hook(
                builder,
                lambda code_value: is_java(builder, xx(builder), code_value),
                lambda code_value: target_builder.unwrap_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        aspect_call(
                            builder, xx(builder), code_value_value_type(builder, code_value), "aspect_java_type", "base"
                        ),
                        code_value,
                    ),
                    builder.module_builder.types_exit_value(),
                ),
            ),
            entry(
                "exit",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    builder.if_only(
                        builder.field(argument(builder, "argument"), "is_some"),
                        builder.sequence(
                            builder.let("argument_type", builder.field(argument(builder, "argument"), "value")),
                            builder.let(
                                "code_value",
                                target_builder.unwrap_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("argument_type"),
                                        argument(builder, "value"),
                                    ),
                                    code_type(builder),
                                ),
                            ),
                            append_code(
                                builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))
                            ),
                            load(builder, builder.use("out"), builder.use("code_value")),
                            store_into(
                                builder,
                                builder.use("out"),
                                _exit_local(builder, argument(builder, "dest"), builder.use("argument_type")),
                                builder.use("argument_type"),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
                    ),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.jump("goto", _label_of(builder, argument(builder, "dest"))),
                    ),
                    builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
                ),
            ),
            entry("drop", target_builder.target_drop_body(builder)),
            # a function-level return passes through: the block exit carries the value to its landing, and `func_of`
            # returns it
            entry("return_function", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
            entry(
                "stage",
                body(
                    builder,
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__lowered_value",
                        builder.if_only(
                            target_builder.or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__lowered_value"))),
                                builder.not_(code_value_has_value(builder, builder.use("__lowered_value"))),
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder, loc(builder), "java target: a nested stage may lower constants only"
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        argument(builder, "graft_values"),
                        "__graft_value",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "java target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__lowered_values", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__lowered_value",
                        target_builder.push(
                            builder,
                            builder.use("__lowered_values"),
                            code_value_value(builder, builder.use("__lowered_value")),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    entry("loc", loc(builder)),
                                    entry("tree", argument(builder, "tree")),
                                    entry("lowers", builder.use("__lowered_values")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "condition",
                body(
                    builder,
                    builder.return_(
                        cast_value(builder, xx(builder), loc(builder), java_bool_type(builder), argument(builder, "cv"))
                    ),
                ),
            ),
            entry("if", if_hook(builder, shorthands)),
            entry(
                "loop",
                body(
                    builder,
                    builder.let("module", inner_field(builder, "module")),
                    builder.let("top", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
                    builder.let("out", instructions_new(builder)),
                    target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("top"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, argument(builder, "body"))),
                        target_builder.push(builder, builder.use("out"), shorthands.jump("goto", builder.use("top"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"), code_of(builder, builder.use("out"))
                            ),
                        )
                    ),
                ),
            ),
            entry("match", match_hook(builder, shorthands)),
        )
    )
