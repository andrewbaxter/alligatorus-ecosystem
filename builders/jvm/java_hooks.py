"""java.atz, part four: the target's hooks (`eval.target`). Blocks are labels: an exit stores its value into the
landing's local and jumps; a landing marks its label and reads that local. Exceptions travel as `AtThrown` objects:
a guarded region is an exception table entry whose handler is the landing's label (the JVM enters it with the
exception on the stack), a transfer between landings pushes the exception and jumps, so a landing always starts
with the exception on the stack and stores it into its own local; a landing with no next landing rethrows
(`athrow`). `if`/`match` arms jump over each other and assign a result local; `loop` jumps back; `try` lays out the
body, the catch (unboxing the exception into the catch's slot) and the join."""

from .. import target_builder as tm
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
    cv_of_val,
    fresh_local,
    hf,
    insts_new,
    is_java,
    load,
    store_into,
    value_ty,
    width_of,
    xmod,
)
from .java_decls import exc_transfer
from .java_types import bool_t


def _lbl(builder, key, mod=None):
    return builder.call_method(inner_field(builder, "mod") if mod is None else mod, "label_of", key)


def _exc_local(builder, key, mod=None):
    return builder.call_method(inner_field(builder, "mod") if mod is None else mod, "exc_local", key)


def _exit_local(builder, key, typ, mod=None):
    return builder.call_method(
        inner_field(builder, "mod") if mod is None else mod,
        "exit_local",
        builder.tuple(key, width_of(builder, xx(builder), typ)),
    )


def _arm_stmts(builder, j, cv_var, fail):
    """Appends an arm's code to `bo` and, for a valued arm, the store of its value into the result local (allocated
    by the first valued arm, typed by it): `tm.arm_stmts`."""
    return tm.arm_stmts(
        builder,
        cv_var,
        fail,
        lambda cv: is_java(builder, xx(builder), cv),
        lambda ty_: value_ty(builder, xx(builder), ty_),
        lambda bv: [
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(builder.use("st"), "res"), builder.int_of(0)),
                builder.module_builder.set(
                    builder.field(builder.use("st"), "res"),
                    fresh_local(builder, builder.use("mod"), builder.field(builder.use("st"), "ty", "value")),
                ),
            ),
            load(builder, builder.use("bo"), bv),
            store_into(
                builder,
                builder.use("bo"),
                builder.field(builder.use("st"), "res"),
                builder.field(builder.use("st"), "ty", "value"),
            ),
        ],
    )


def _arms_layout(builder, j, *pre, cast_conditions):
    """A structured `if`/`match` over `arms` (`{condition, body}`) and `els`: each condition's code, its load and a
    jump over the arm when false; a valued arm stores into the result local and jumps to the end."""
    return body(
        builder,
        builder.let("mod", xmod(builder)),
        builder.let("out", insts_new(builder)),
        *pre,
        tm.arms_state(builder, entry("res", builder.int_of(-1))),
        builder.let("end", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
        tm.gather_let(builder, "__arc"),
        builder.foreach(
            builder.use("arms"),
            "br",
            builder.sequence(
                builder.let("next", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
                builder.module_builder.labeled(
                    "__acl",
                    builder.sequence(
                        (
                            builder.let(
                                "c",
                                tm.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        bool_t(builder),
                                        builder.field(builder.use("br"), "condition"),
                                    ),
                                    tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__acl")),
                                ),
                            )
                            if cast_conditions
                            else builder.let("c", builder.field(builder.use("br"), "condition"))
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("c"))),
                        load(builder, builder.use("out"), builder.use("c")),
                        tm.push(builder, builder.use("out"), j.jump("ifeq", builder.use("next"))),
                    ),
                ),
                builder.module_builder.labeled(
                    "__abl",
                    builder.sequence(
                        builder.let("bo", builder.use("out")),
                        builder.let("b", builder.field(builder.use("br"), "body")),
                        _arm_stmts(
                            builder,
                            j,
                            "b",
                            tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__abl")),
                        ),
                        builder.if_only(
                            builder.not_(code_value_ended(builder, builder.use("b"))),
                            tm.push(builder, builder.use("out"), j.jump("goto", builder.use("end"))),
                        ),
                    ),
                ),
                tm.push(builder, builder.use("out"), j.mark(builder.use("next"))),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("els"), "is_some"),
            builder.module_builder.labeled(
                "__ael",
                builder.sequence(
                    builder.let("bo", builder.use("out")),
                    builder.let("b", builder.field(builder.use("els"), "value")),
                    _arm_stmts(
                        builder, j, "b", tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__ael"))
                    ),
                ),
            ),
        ),
        tm.fail_gathered(builder, "__arc", tm.fail_return(builder)),
        builder.if_only(builder.not_(builder.field(builder.use("els"), "is_some")), tm.arms_no_else(builder)),
        builder.if_only(
            builder.not_(builder.field(builder.use("st"), "ended")),
            tm.push(builder, builder.use("out"), j.mark(builder.use("end"))),
        ),
        *tm.arms_finish(builder, code_of(builder, builder.use("out")), "if"),
        builder.return_(
            ok_code_value(
                builder,
                cv_of_val(
                    builder,
                    code_of(builder, builder.use("out")),
                    builder.field(builder.use("st"), "ty", "value"),
                    j.src("local", index=builder.field(builder.use("st"), "res")),
                ),
            )
        ),
    )


def if_hook(builder, j):
    return tm.if_arms(
        builder, lambda builder, *pre, cast_conditions: _arms_layout(builder, j, *pre, cast_conditions=cast_conditions)
    )


def match_hook(builder, j):
    return tm.match_arms(
        builder,
        lambda builder, *pre, cast_conditions: _arms_layout(builder, j, *pre, cast_conditions=cast_conditions),
        "java",
    )


def exc_hooks(builder, j):
    opt_code_t = builder.call(builder.module_builder.types_option(), code_type(builder))
    return [
        entry(
            "jump",
            builder.eresult_ok(
                code_type(builder),
                code_of(
                    builder,
                    builder.list_new(
                        builder.lower(builder.use("vinsn_t")), j.jump("goto", _lbl(builder, argument(builder, "dest")))
                    ),
                ),
            ),
        ),
        entry(
            "guarded",
            body(
                builder,
                builder.let("ins", hf(builder, "host_instructions", argument(builder, "inner"))),
                builder.if_only(
                    builder.equal(builder.field(builder.use("ins"), "len"), builder.int_of(0)),
                    return_method(builder, builder.eresult_ok(code_type(builder), argument(builder, "inner"))),
                ),
                builder.let("mod", inner_field(builder, "mod")),
                builder.let("s", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
                builder.let("en", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
                builder.let("out", insts_new(builder)),
                builder.call_method(builder.use("mod"), "dest_used", argument(builder, "dest")),
                tm.push(
                    builder,
                    builder.use("out"),
                    j.insn(
                        "guard",
                        start=builder.use("s"),
                        end=builder.use("en"),
                        handler=_lbl(builder, argument(builder, "dest")),
                        dest=argument(builder, "dest"),
                    ),
                ),
                tm.push(builder, builder.use("out"), j.mark(builder.use("s"))),
                builder.foreach(builder.use("ins"), "i0", tm.push(builder, builder.use("out"), builder.use("i0"))),
                tm.push(builder, builder.use("out"), j.mark(builder.use("en"))),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        # the landing of a call's exception: the callee's exception (its class caught), converted to the caller's,
        # moves on; identical classes need no code (the call is guarded straight to the next landing)
        entry(
            "cast_exception",
            body(
                builder,
                builder.let("mod", inner_field(builder, "mod")),
                builder.let("xl", _exc_local(builder, argument(builder, "key"))),
                builder.let(
                    "cvv",
                    cv_of_val(
                        builder,
                        code_none(builder, loc(builder)),
                        argument(builder, "callee_exc"),
                        j.src("local", index=builder.use("xl")),
                        True,
                    ),
                ),
                builder.let(
                    "v",
                    builder.match_eresult(
                        cast_value(
                            builder, xx(builder), loc(builder), argument(builder, "caller_exc"), builder.use("cvv")
                        ),
                        "__r",
                        builder.use("__r"),
                        return_method(builder, builder.eresult_errors(opt_code_t, builder.use("__r"))),
                    ),
                ),
                builder.if_only(
                    builder.not_(is_target_code(builder, code_value_code(builder, builder.use("v")))),
                    return_method(builder, builder.eresult_ok(opt_code_t, builder.option_none(code_type(builder)))),
                ),
                builder.call_method(
                    builder.use("mod"),
                    "land_cls",
                    builder.record(
                        entry("key", argument(builder, "key")),
                        entry("cls", class_of(builder, xx(builder), argument(builder, "callee_exc"))),
                    ),
                ),
                builder.let("out", insts_new(builder)),
                tm.push(builder, builder.use("out"), j.mark(_lbl(builder, argument(builder, "key")))),
                tm.push(builder, builder.use("out"), j.local("astore", builder.use("xl"))),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                load(builder, builder.use("out"), builder.use("v")),
                exc_transfer(builder, j, builder.use("out"), argument(builder, "next"), builder.use("mod")),
                builder.return_(
                    builder.eresult_ok(
                        opt_code_t, builder.option_some(code_type(builder), code_of(builder, builder.use("out")))
                    )
                ),
            ),
        ),
        # an unwinding cleanup: its landing, the drops, then on to the parent landing (or out of the function)
        entry(
            "exc_cleanup",
            body(
                builder,
                builder.let("mod", inner_field(builder, "mod")),
                builder.call_method(
                    builder.use("mod"),
                    "land_parent",
                    builder.record(
                        entry("key", argument(builder, "key")), entry("parent", argument(builder, "parent"))
                    ),
                ),
                builder.let("k", _lbl(builder, argument(builder, "key"))),
                builder.let("xl", _exc_local(builder, argument(builder, "key"))),
                builder.let("out", insts_new(builder)),
                tm.push(builder, builder.use("out"), j.mark(builder.use("k"))),
                tm.push(builder, builder.use("out"), j.local("astore", builder.use("xl"))),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                tm.push(builder, builder.use("out"), j.local("aload", builder.use("xl"))),
                exc_transfer(builder, j, builder.use("out"), argument(builder, "parent"), builder.use("mod")),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        # a cleanup on a block exit's way out: a carried value moves on to the next landing's local
        entry(
            "exit_trampoline",
            body(
                builder,
                builder.let("mod", inner_field(builder, "mod")),
                builder.let("out", insts_new(builder)),
                tm.push(builder, builder.use("out"), j.mark(_lbl(builder, argument(builder, "key")))),
                append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                builder.if_only(
                    builder.field(argument(builder, "argument"), "is_some"),
                    builder.sequence(
                        builder.let("at", builder.field(argument(builder, "argument"), "value")),
                        tm.push(
                            builder,
                            builder.use("out"),
                            j.insn(
                                "local",
                                opcode=hf_rec_load(builder, builder.use("at")),
                                index=_exit_local(builder, argument(builder, "key"), builder.use("at")),
                            ),
                        ),
                        store_into(
                            builder,
                            builder.use("out"),
                            _exit_local(builder, argument(builder, "next"), builder.use("at")),
                            builder.use("at"),
                        ),
                    ),
                ),
                tm.push(builder, builder.use("out"), j.jump("goto", _lbl(builder, argument(builder, "next")))),
                builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
            ),
        ),
        entry(
            "initial_bind",
            body(
                builder,
                builder.let(
                    "jb",
                    construct(
                        builder,
                        "vbinding",
                        entry("index", fresh_local(builder, inner_field(builder, "mod"), argument(builder, "type"))),
                        entry("ty", argument(builder, "type")),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(entry("binding", builder.use("jb")), entry("slot", builder.use("jb"))),
                        ),
                    )
                ),
            ),
        ),
        entry("try_catch_finally", try_hook(builder, j)),
    ]


def hf_rec_load(builder, typ):
    return tm.host_call_record(builder, "h_load_op", entry("xx", xx(builder)), entry("ty", typ))


def try_hook(builder, j):
    catch_ = argument(builder, "catch")
    return body(
        builder,
        builder.let("mod", inner_field(builder, "mod")),
        builder.let("join", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
        tm.arms_state(builder, entry("res", builder.int_of(-1))),
        builder.let("bo", insts_new(builder)),
        builder.let("b", argument(builder, "body")),
        tm.gather_let(builder, "__trc"),
        builder.module_builder.labeled(
            "__tbl",
            _arm_stmts(
                builder, j, "b", tm.fail_collect(builder, "__trc", builder.module_builder.return_label("__tbl"))
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, argument(builder, "body"))),
            tm.push(builder, builder.use("bo"), j.jump("goto", builder.use("join"))),
        ),
        # the catch landing: only when some guard transfers to it (an unreached handler is dead code); the exception
        # (its class the catch slot's) is stored straight into the slot
        builder.if_only(
            tm.and_bool(
                builder,
                builder.field(catch_, "is_some"),
                builder.call_method(
                    builder.use("mod"), "dest_is_used", builder.field(argument(builder, "catch_handler"), "value")
                ),
            ),
            builder.module_builder.labeled(
                "__tcl",
                builder.sequence(
                    builder.let("cc", builder.field(catch_, "value")),
                    builder.let("hk", builder.field(argument(builder, "catch_handler"), "value")),
                    builder.let("h", _lbl(builder, builder.use("hk"))),
                    builder.let("slot", reinterpret(builder, builder.field(builder.use("cc"), "slot"), "vbinding")),
                    builder.call_method(
                        builder.use("mod"),
                        "land_cls",
                        builder.record(
                            entry("key", builder.use("hk")),
                            entry(
                                "cls",
                                class_of(
                                    builder,
                                    xx(builder),
                                    builder.call_method(builder.use("slot"), "ty", builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                    tm.push(builder, builder.use("bo"), j.mark(builder.use("h"))),
                    store_into(
                        builder,
                        builder.use("bo"),
                        builder.call_method(builder.use("slot"), "index", builder.tuple()),
                        builder.call_method(builder.use("slot"), "ty", builder.tuple()),
                    ),
                    builder.let("cb", builder.field(builder.use("cc"), "body")),
                    _arm_stmts(
                        builder,
                        j,
                        "cb",
                        tm.fail_collect(builder, "__trc", builder.module_builder.return_label("__tcl")),
                    ),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("cb"))),
                        tm.push(builder, builder.use("bo"), j.jump("goto", builder.use("join"))),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(builder, "__trc", tm.fail_return(builder)),
        builder.if_only(
            builder.not_(builder.field(builder.use("st"), "ended")),
            tm.push(builder, builder.use("bo"), j.mark(builder.use("join"))),
        ),
        builder.if_only(
            builder.field(argument(builder, "finally_normal"), "is_some"),
            append_code(builder, builder.use("bo"), builder.field(argument(builder, "finally_normal"), "value")),
        ),
        *tm.arms_finish(builder, code_of(builder, builder.use("bo")), "try"),
        builder.return_(
            ok_code_value(
                builder,
                cv_of_val(
                    builder,
                    code_of(builder, builder.use("bo")),
                    builder.field(builder.use("st"), "ty", "value"),
                    j.src("local", index=builder.field(builder.use("st"), "res")),
                ),
            )
        ),
    )


def target_impl(builder, x, j):
    """The `vtarget` object's implementation of `eval.target`."""
    x.append(
        builder.implement_interface(
            builder.use("vtarget"),
            builder.module_builder.eval_target(),
            *exc_hooks(builder, j),
            entry(
                "seq",
                body(
                    builder,
                    builder.let("out", insts_new(builder)),
                    builder.let("st", builder.record(entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "en",
                        builder.sequence(
                            append_code(builder, builder.use("out"), builder.use("en")),
                            builder.if_only(
                                is_target_code(builder, builder.use("en")),
                                builder.module_builder.set(builder.field(builder.use("st"), "any"), builder.int_of(1)),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("st"), "any"), builder.int_of(1)),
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
                    builder.let("out", insts_new(builder)),
                    tm.push(builder, builder.use("out"), j.mark(_lbl(builder, argument(builder, "dest")))),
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
                    builder.let("at", builder.field(argument(builder, "argument"), "value")),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            cv_of_val(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("at"),
                                j.src(
                                    "local", index=_exit_local(builder, argument(builder, "dest"), builder.use("at"))
                                ),
                            ),
                        )
                    ),
                ),
            ),
            *tm.structural_exits(builder),
            tm.exit_value_hook(
                builder,
                lambda cv: is_java(builder, xx(builder), cv),
                lambda cv: tm.unwrap_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        aspect_call(builder, xx(builder), code_value_value_type(builder, cv), "vtype_m", "base"),
                        cv,
                    ),
                    builder.module_builder.types_exit_value(),
                ),
            ),
            entry(
                "exit",
                body(
                    builder,
                    builder.let("out", insts_new(builder)),
                    builder.if_only(
                        builder.field(argument(builder, "argument"), "is_some"),
                        builder.sequence(
                            builder.let("at", builder.field(argument(builder, "argument"), "value")),
                            builder.let(
                                "v",
                                tm.unwrap_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("at"),
                                        argument(builder, "value"),
                                    ),
                                    code_type(builder),
                                ),
                            ),
                            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                            load(builder, builder.use("out"), builder.use("v")),
                            store_into(
                                builder,
                                builder.use("out"),
                                _exit_local(builder, argument(builder, "dest"), builder.use("at")),
                                builder.use("at"),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
                    ),
                    tm.push(builder, builder.use("out"), j.jump("goto", _lbl(builder, argument(builder, "dest")))),
                    builder.return_(builder.eresult_ok(code_type(builder), code_of(builder, builder.use("out")))),
                ),
            ),
            entry("drop", tm.target_drop_body(builder)),
            # a function-level return passes through: the block exit carries the value to its landing, and `func_of`
            # returns it
            entry("return_function", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
            entry(
                "stage",
                body(
                    builder,
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__l",
                        builder.if_only(
                            tm.or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__l"))),
                                builder.not_(code_value_has_value(builder, builder.use("__l"))),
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
                        "__g",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "java target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__ls", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__l",
                        tm.push(builder, builder.use("__ls"), code_value_value(builder, builder.use("__l"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    entry("loc", loc(builder)),
                                    entry("tree", argument(builder, "tree")),
                                    entry("lowers", builder.use("__ls")),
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
                        cast_value(builder, xx(builder), loc(builder), bool_t(builder), argument(builder, "cv"))
                    ),
                ),
            ),
            entry("if", if_hook(builder, j)),
            entry(
                "loop",
                body(
                    builder,
                    builder.let("mod", inner_field(builder, "mod")),
                    builder.let("top", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
                    builder.let("out", insts_new(builder)),
                    tm.push(builder, builder.use("out"), j.mark(builder.use("top"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, argument(builder, "body"))),
                        tm.push(builder, builder.use("out"), j.jump("goto", builder.use("top"))),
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
            entry("match", match_hook(builder, j)),
        )
    )
