"""Coroutines on the llvm target: `llvm.coro_fn{mod, name, params, ty, body}` compiles the body once, like any
function, then splits its instruction list at every `suspend` into a state machine over a frame:

- `suspend` (`llvm.suspend`, a callable) is one instruction in the body's list, numbered (its state); `await` (an
  `await_t` value a `coro_fn` result carries) is a loop at the call site resuming the awaited frame until it
  completes, suspending in between;
- the frame struct (`<sym>.frame`) holds `state` (i32), the parameters' slots, every other slot of the function
  live across a suspension (accessed in two blocks, the second reachable from the first through a suspension, or
  mentioned other than as a load/store address: its address escapes, so its liveness is not the name's), every
  register defined in one block and used in another reachable from it through a suspension (stored at its
  definition, reloaded at each use outside its block) or read by the drop glue below, and the result; the other
  slots are the `resume` function's own allocas;
- `<sym>.init(ptr frame, params...)` stores the parameters into their frame slots and the state 0;
- `<sym>.new(params...) -> frame` is a frame by value, `init`ed: a frame never resumed holds only its parameters
  and its state, so it moves freely (a binding of it, a parameter, the heap); once resumed it may address itself
  (an escaped slot), so it stays where it is until it is finished or destroyed;
- `<sym>.resume(ptr frame) -> i1` addresses every frame field, dispatches on the state to the label after the
  matching suspension (0: the start; -1 or -2: finished, true at once; anything else: a trap), and runs the body with
  each suspension storing its number and returning false, each return storing the result, the state -1 and
  returning true, and each throw (the body's exception, see exc.py) storing the state -2 and raising. `resume`
  throws what the coroutine's type declares;
- `<sym>.destroy(ptr frame)` drops what a frame suspended at state `n` holds: the live bindings at that suspension
  (the parameters at state 0), whose drop code (the glue, the compiler's `eval.drop_scope`) was compiled where the
  suspension was, from the scope there: every entry and pending operand, each binding forked first so the body's own
  tracking stands; it then sets the state -2. A finished frame needs nothing. The glue runs no `finally` block: a
  destroy is a drop, not an exit of the body;
- `<sym>.result(ptr frame) -> ret` moves the result out of a frame at state -1 (a trap otherwise): the frame is
  then at -2, so a result is read once.

`llvm.coro_dep{name, params, ty, body}` is the same coroutine as dependencies, for a library: the body compiles at
the definition into a builder of its own, and each of the five functions is a function dependency over the unit
`<symbol>.<part>` (its cell), so a module using any of them links it, as a `func_dep` (`dep_defs`). An aggregate
parameter's part places (addresses over its slot, made with the parameter stores) are made again in `resume` and
`destroy`, whose bodies and glue use them; `init` alone holds the stores.

The split is done here, not by LLVM's coroutine passes (`llvm.coro.*`): the frame is a named struct type a caller
sizes at compile time (`alloc_dep` over `frame_t`), and `destroy` runs the compiler's drop glue per suspension,
which the passes' frame (opaque size, no per-state destroy) does not express.

Nothing schedules anything: a frame and a resume function are the primitive an executor is built on. The frame is
the executor's: `init` assumes a fresh or finished frame (a suspended one must be destroyed first, since its live
bindings are dropped by nothing else), and a frame an `await` loop (`lawait_t`) waits on through a pointer is not the
awaiter's: destroying the awaiter drops the awaiter's bindings, not that frame, which its owner destroys. A frame a
`call` awaits in place (`lawait_in_t`, in a binding of the caller's) is the caller's: each suspension of that await
(`lsuspend_in_t`) has the frame's `destroy` first in its glue, so destroying the caller there destroys the frame,
with whatever it awaits in place in turn, before the caller's own bindings (which it may borrow) drop.
"""

from .. import target_mb
from ..eco_mb import entry
from ..target_mb import (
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
from . import exc
from . import llvm_ir

# The const functions `type_defs` defines (`<name>_b`), exported by the module.
CONST_FUNCTIONS = ["await_fn"]

FRAME = "%fr"
# `new`'s own frame (its one alloca).
NEW_FRAME = "%fnew"


def integer_type(builder):
    return builder.module_builder.types_int()


STATE_DONE = "-1"
STATE_GONE = "-2"


def _llvm_value_type(builder):
    return lowered_object_type(builder, "lval")


def _option_llvm_value_type(builder):
    """The type `option(lval)` at the definition level (the type object, not lowered)."""
    return builder.call(builder.module_builder.types_option(), object_type(builder, "lval"))


def _references_of(builder, value, out):
    """Statement: the register `lv` names (its ssa name, or the pointer it lives at) pushed onto `out`."""
    return builder.match_of(
        builder.call_method(value, "source", builder.tuple()),
        "s",
        None,
        entry("ssa", push(builder, out, builder.use("s"))),
        entry("mem", push(builder, out, builder.use("s"))),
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
    """The split's readers of one instruction: `h_coro_mems` (the names it loads from or stores to), `h_coro_escapes`
    (the names it reads any other way: a slot among them has its address taken), `h_coro_uses` (both), `h_coro_def`
    (the typed register it defines, as the instruction carries it) and `h_coro_subst` (the instruction with its
    operand registers renamed through a map)."""
    instruction_type = object_type(builder, "linst")
    names_type = builder.list_type(string_type(builder))
    llvm_ir._function_definition(builder, statements, "h_coro_mems", instruction_type, names_type)
    llvm_ir._function_definition(builder, statements, "h_coro_escapes", instruction_type, names_type)
    llvm_ir._function_definition(builder, statements, "h_coro_uses", instruction_type, names_type)
    llvm_ir._function_definition(builder, statements, "h_coro_def", instruction_type, _option_llvm_value_type(builder))
    llvm_ir._function_definition(
        builder,
        statements,
        "h_coro_subst",
        builder.record(
            entry("inst", instruction_type), entry("map", builder.map_type(string_type(builder), string_type(builder)))
        ),
        instruction_type,
    )
    out = builder.use("out")

    def references(value):
        return _references_of(builder, value, out)

    function_implementation(
        builder,
        statements,
        "h_coro_mems",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("arg"), "k", builder.tuple()),
                "p",
                builder.sequence(),
                entry("load", push(builder, out, parameter_field(builder, "ptr"))),
                entry("store", push(builder, out, parameter_field(builder, "ptr"))),
            ),
            builder.return_(out),
        ),
    )
    function_implementation(
        builder,
        statements,
        "h_coro_escapes",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("arg"), "k", builder.tuple()),
                "p",
                None,
                entry("label", builder.sequence()),
                entry("br", builder.sequence()),
                entry("condbr", references(parameter_field(builder, "cond"))),
                entry("switch", references(parameter_field(builder, "val"))),
                entry(
                    "binop",
                    builder.sequence(
                        references(parameter_field(builder, "a")), references(parameter_field(builder, "b"))
                    ),
                ),
                entry(
                    "cmp",
                    builder.sequence(
                        references(parameter_field(builder, "a")), references(parameter_field(builder, "b"))
                    ),
                ),
                entry("unop", references(parameter_field(builder, "a"))),
                entry("conv", references(parameter_field(builder, "a"))),
                entry("load", builder.sequence()),
                entry("store", references(parameter_field(builder, "val"))),
                entry(
                    "gep",
                    builder.sequence(
                        push(builder, out, parameter_field(builder, "ptr")),
                        builder.foreach(parameter_field(builder, "idx"), "ix", references(builder.use("ix"))),
                    ),
                ),
                entry(
                    "insv",
                    builder.sequence(
                        _option_references_of(builder, parameter_field(builder, "agg"), out, "ag"),
                        references(parameter_field(builder, "val")),
                    ),
                ),
                entry("extv", references(parameter_field(builder, "agg"))),
                entry(
                    "call",
                    builder.sequence(
                        references(parameter_field(builder, "fn")),
                        builder.foreach(parameter_field(builder, "args"), "ca", references(builder.use("ca"))),
                    ),
                ),
                entry("fpc", builder.foreach(parameter_field(builder, "args"), "fa", references(builder.use("fa")))),
                entry("asm", builder.foreach(parameter_field(builder, "args"), "aa", references(builder.use("aa")))),
                entry("ret", _option_references_of(builder, parameter_field(builder, "val"), out, "rv")),
                entry("trap", builder.sequence()),
                entry("meta", builder.sequence()),
                entry("suspend", builder.sequence()),
                entry("throw", references(parameter_field(builder, "exc"))),
                entry(
                    "excheck",
                    builder.sequence(
                        references(parameter_field(builder, "flag")), references(parameter_field(builder, "exc"))
                    ),
                ),
            ),
            builder.return_(out),
        ),
    )
    function_implementation(
        builder,
        statements,
        "h_coro_uses",
        body(
            builder,
            builder.let("out", host_call(builder, "h_coro_mems", builder.use("arg"))),
            builder.foreach(
                host_call(builder, "h_coro_escapes", builder.use("arg")), "en", push(builder, out, builder.use("en"))
            ),
            builder.return_(out),
        ),
    )
    none = builder.option_none(_llvm_value_type(builder))
    some = builder.option_some(_llvm_value_type(builder), parameter_field(builder, "res"))
    function_implementation(
        builder,
        statements,
        "h_coro_def",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call_method(builder.use("arg"), "k", builder.tuple()),
                    "p",
                    None,
                    entry("label", none),
                    entry("br", none),
                    entry("condbr", none),
                    entry("switch", none),
                    entry("store", none),
                    entry("ret", none),
                    entry("trap", none),
                    entry("meta", none),
                    entry("suspend", none),
                    entry("throw", none),
                    entry("excheck", none),
                    entry("binop", some),
                    entry("cmp", some),
                    entry("unop", some),
                    entry("conv", some),
                    entry("load", some),
                    entry("gep", some),
                    entry("insv", some),
                    entry("extv", some),
                    entry("fpc", some),
                    entry("call", parameter_field(builder, "res")),
                    entry("asm", parameter_field(builder, "res")),
                )
            ),
        ),
    )
    mapping = argument(builder, "map")

    def substitute_reference(register):
        return builder.if_else(
            builder.call_method(mapping, "has", register), builder.call_method(mapping, "get", register), register
        )

    def substitute_value(value):
        return construct(
            builder,
            "lval",
            entry("ty", llvm_ir._value_type_of(builder, value)),
            entry(
                "source",
                builder.match_of(
                    builder.call_method(value, "source", builder.tuple()),
                    "s",
                    None,
                    entry("ssa", builder.call(builder.lower_use("ls_ssa"), substitute_reference(builder.use("s")))),
                    entry("mem", builder.call(builder.lower_use("ls_mem"), substitute_reference(builder.use("s")))),
                    entry("comps", builder.module_builder.panic(builder.string("llvm: composite not materialized"))),
                    entry(
                        "slot",
                        builder.module_builder.panic(
                            builder.string("llvm: a composite part read before its binding adopts its slot")
                        ),
                    ),
                ),
            ),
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
            builder, builder.call_method(argument(builder, "inst"), "loc", builder.tuple()), tag, *fields
        )

    function_implementation(
        builder,
        statements,
        "h_coro_subst",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call_method(argument(builder, "inst"), "k", builder.tuple()),
                    "p",
                    None,
                    entry("label", argument(builder, "inst")),
                    entry("br", argument(builder, "inst")),
                    entry(
                        "condbr",
                        rebuilt(
                            "condbr",
                            entry("cond", substitute_value(parameter_field(builder, "cond"))),
                            entry("t", parameter_field(builder, "t")),
                            entry("f", parameter_field(builder, "f")),
                        ),
                    ),
                    entry(
                        "switch",
                        rebuilt(
                            "switch",
                            entry("val", substitute_value(parameter_field(builder, "val"))),
                            entry("default", parameter_field(builder, "default")),
                            entry("cases", parameter_field(builder, "cases")),
                        ),
                    ),
                    entry(
                        "binop",
                        rebuilt(
                            "binop",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", substitute_value(parameter_field(builder, "a"))),
                            entry("b", substitute_value(parameter_field(builder, "b"))),
                        ),
                    ),
                    entry(
                        "cmp",
                        rebuilt(
                            "cmp",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", substitute_value(parameter_field(builder, "a"))),
                            entry("b", substitute_value(parameter_field(builder, "b"))),
                        ),
                    ),
                    entry(
                        "unop",
                        rebuilt(
                            "unop",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", substitute_value(parameter_field(builder, "a"))),
                        ),
                    ),
                    entry(
                        "conv",
                        rebuilt(
                            "conv",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", substitute_value(parameter_field(builder, "a"))),
                            entry("to", parameter_field(builder, "to")),
                        ),
                    ),
                    entry(
                        "load",
                        rebuilt(
                            "load",
                            entry("res", parameter_field(builder, "res")),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                        ),
                    ),
                    entry(
                        "store",
                        rebuilt(
                            "store",
                            entry("val", substitute_value(parameter_field(builder, "val"))),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                        ),
                    ),
                    entry(
                        "gep",
                        rebuilt(
                            "gep",
                            entry("res", parameter_field(builder, "res")),
                            entry("base", parameter_field(builder, "base")),
                            entry("ptr", substitute_reference(parameter_field(builder, "ptr"))),
                            entry(
                                "idx",
                                mapped(
                                    builder,
                                    "gi",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "idx"),
                                    "ix",
                                    substitute_value,
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "insv",
                        rebuilt(
                            "insv",
                            entry("res", parameter_field(builder, "res")),
                            entry("ty", parameter_field(builder, "ty")),
                            entry("agg", substitute_option(parameter_field(builder, "agg"), "ag")),
                            entry("val", substitute_value(parameter_field(builder, "val"))),
                            entry("idx", parameter_field(builder, "idx")),
                        ),
                    ),
                    entry(
                        "extv",
                        rebuilt(
                            "extv",
                            entry("res", parameter_field(builder, "res")),
                            entry("agg", substitute_value(parameter_field(builder, "agg"))),
                            entry("idx", parameter_field(builder, "idx")),
                        ),
                    ),
                    entry(
                        "call",
                        rebuilt(
                            "call",
                            entry("res", parameter_field(builder, "res")),
                            entry("fn", substitute_value(parameter_field(builder, "fn"))),
                            entry(
                                "args",
                                mapped(
                                    builder,
                                    "ca",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "args"),
                                    "cx",
                                    substitute_value,
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "fpc",
                        rebuilt(
                            "fpc",
                            entry("res", parameter_field(builder, "res")),
                            entry("name", parameter_field(builder, "name")),
                            entry("ret", parameter_field(builder, "ret")),
                            entry(
                                "args",
                                mapped(
                                    builder,
                                    "fa",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "args"),
                                    "fx",
                                    substitute_value,
                                ),
                            ),
                            entry("meta", parameter_field(builder, "meta")),
                        ),
                    ),
                    entry(
                        "asm",
                        rebuilt(
                            "asm",
                            entry("res", parameter_field(builder, "res")),
                            entry("ret", parameter_field(builder, "ret")),
                            entry("callee", parameter_field(builder, "callee")),
                            entry(
                                "args",
                                mapped(
                                    builder,
                                    "aa",
                                    _llvm_value_type(builder),
                                    parameter_field(builder, "args"),
                                    "ax",
                                    substitute_value,
                                ),
                            ),
                            entry("indirect", parameter_field(builder, "indirect")),
                        ),
                    ),
                    entry(
                        "ret", rebuilt("ret", entry("val", substitute_option(parameter_field(builder, "val"), "rv")))
                    ),
                    entry("trap", argument(builder, "inst")),
                    entry("meta", argument(builder, "inst")),
                    entry("suspend", argument(builder, "inst")),
                    entry("throw", rebuilt("throw", entry("exc", substitute_value(parameter_field(builder, "exc"))))),
                    entry(
                        "excheck",
                        rebuilt(
                            "excheck",
                            entry("flag", substitute_value(parameter_field(builder, "flag"))),
                            entry("exc", substitute_value(parameter_field(builder, "exc"))),
                        ),
                    ),
                )
            ),
        ),
    )


def suspend_instruction(builder, loc_, state_number):
    return construct(
        builder,
        "linst",
        entry("k", builder.call(builder.lower_use("li_suspend"), builder.record(entry("n", state_number)))),
        entry("loc", builder.option_some(target_mb.loc_type(builder), loc_)),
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
    return [builder.let("glue0", unwrap(glue_of(builder, builder.use("ctx"), builder.use("loc"))))]


def callee_function_type(builder, callee):
    """Host expression: the function type of the callable type `callee`, a declared function (a global naming its
    symbol) or a function dependency."""
    return builder.if_else(
        has_aspect(builder, xx(builder), callee, "lfdep_m"),
        aspect_call(builder, xx(builder), callee, "lfdep_m", "ty"),
        aspect_call(builder, xx(builder), callee, "lgtype_m", "base"),
    )


def type_definitions(builder, statements):
    """`lsuspend_t` (its call takes the drop glue of the scope there, numbers the suspension and is the `suspend`
    instruction, no value), `lsuspend_in_t{destroy}` (the suspension of an await in place: its call on the awaited
    frame's pointer is a suspension whose glue destroys that frame first) and `lawait_t{resume, result}` (over the two
    function types naming a coroutine's `resume` and `result` symbols, equal to another `await` over the same two:
    its call on a frame pointer resumes that frame until it completes, suspending after each step, then yields its
    result; it throws what `resume` throws)."""

    def grafted_value(name):
        return graft(builder, code_value_of(builder, code_none(builder, loc(builder)), builder.use(name)))

    def suspension(instructions, glue):
        """Host statements of a suspension's call: the instructions `pre` (a host list) then the `suspend`
        instruction, numbered, with `glue` (a code) its drop glue."""
        return [
            builder.let("mod", llvm_ir._current_module(builder)),
            builder.let("n", builder.call_method(builder.use("mod"), "fresh_n", builder.tuple())),
            builder.call_method(
                builder.call_method(builder.use("mod"), "suspends", builder.tuple()),
                "put",
                builder.tuple(to_string(builder, builder.use("n")), glue),
            ),
            push(builder, instructions, suspend_instruction(builder, loc(builder), builder.use("n"))),
            builder.return_(
                ok_code_value(builder, code_value_no_value(builder, llvm_ir._code_of(builder, instructions)))
            ),
        ]

    callable_type(
        builder,
        statements,
        "lsuspend_t",
        builder.string("suspend"),
        [],
        None,
        "lebinding",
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
        "lsuspend_in_t",
        builder.string("suspend in an await in place"),
        [("destroy", eval_type(builder))],
        lambda other: is_equal(
            builder,
            xx(builder),
            inner_field(builder, "destroy"),
            aspect_call(builder, xx(builder), other, "lsuspend_in_t_m", "destroy"),
        ),
        "lebinding",
        [
            builder.let("destroy_v", _empty(builder, inner_field(builder, "destroy"))),
            builder.let(
                "fr_v",
                code_value_of(
                    builder, code_none(builder, loc(builder)), code_value_value(builder, argument(builder, "argument"))
                ),
            ),
            builder.let(
                "dcall",
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(builder.call(grafted_value("destroy_v"), graft(builder, builder.use("fr_v")))),
                    ),
                ),
            ),
            builder.let("gout", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("gout"), code_value_code(builder, builder.use("dcall"))),
            append_code(
                builder,
                builder.use("gout"),
                unwrap_code_value_method(builder, glue_of(builder, xx(builder), loc(builder))),
            ),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            *suspension(builder.use("out"), llvm_ir._code_of(builder, builder.use("gout"))),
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
                aspect_call(builder, xx(builder), other, "lawait_t_m", "resume"),
            ),
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "result"),
                aspect_call(builder, xx(builder), other, "lawait_t_m", "result"),
            ),
        )

    def values_aspect(name):
        return builder.lower(builder.field(builder.use("values"), name))

    def throws_of(resume):
        return lowered_interface_call_no_argument(
            builder, "lfn", "throws", aspect_of(builder, xx(builder), callee_function_type(builder, resume), "lfn")
        )

    def await_loop(frame, suspend_argument):
        """Host statement: the staged loop resuming the frame at the pointer `frame` (a host variable holding a code
        value; grafted, so never an expression of host code) until it completes,
        suspending after each step (`suspend_v` called on `suspend_arg`, a staged expression over the pointer `fr`),
        then its result (`resume_v`, `result_v`, `suspend_v` bound)."""
        return builder.return_(
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.sequence(
                        builder.let("fr", graft(builder, frame)),
                        builder.module_builder.labeled(
                            "aw",
                            builder.module_builder.loop(
                                builder.sequence(
                                    builder.if_only(
                                        builder.call(grafted_value("resume_v"), builder.use("fr")),
                                        builder.module_builder.return_label("aw"),
                                    ),
                                    builder.call(grafted_value("suspend_v"), suspend_argument),
                                )
                            ),
                        ),
                        builder.return_(builder.call(grafted_value("result_v"), builder.use("fr"))),
                    )
                ),
            )
        )

    def await_values(suspend):
        """Host statements binding `resume_v`, `result_v` and `suspend_v` (the empty value of the suspension type
        `suspend`, a host expression)."""
        return [
            builder.let("resume_v", empty(inner_field(builder, "resume"))),
            builder.let("result_v", empty(inner_field(builder, "result"))),
            builder.let("suspend_v", empty(builder.module_builder.as_(suspend, eval_type(builder)))),
        ]

    callable_type(
        builder,
        statements,
        "lawait_t",
        builder.string("await"),
        [("resume", eval_type(builder)), ("result", eval_type(builder))],
        same_await,
        "lebinding",
        [
            *await_values(construct_with(builder, "lsuspend_t", builder.tuple())),
            await_loop(argument(builder, "argument"), builder.tuple()),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `lawait_in_t{resume, result, destroy}`: the same await of a frame given as its place (a binding of the frame by
    # value, in memory), what a coroutine's `call` awaits the frame it makes with. The frame is the awaiter's: its
    # suspensions (`lsuspend_in_t`) destroy it with the awaiter, which a destroy of the awaiter reaches there.
    callable_type(
        builder,
        statements,
        "lawait_in_t",
        builder.string("await in place"),
        [("resume", eval_type(builder)), ("result", eval_type(builder)), ("destroy", eval_type(builder))],
        lambda other: and_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "resume"),
                aspect_call(builder, xx(builder), other, "lawait_in_t_m", "resume"),
            ),
            and_bool(
                builder,
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "result"),
                    aspect_call(builder, xx(builder), other, "lawait_in_t_m", "result"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "destroy"),
                    aspect_call(builder, xx(builder), other, "lawait_in_t_m", "destroy"),
                ),
            ),
        ),
        "lebinding",
        [
            builder.let("lv", llvm_ir._llvm_value_of(builder, argument(builder, "argument"))),
            builder.if_only(
                builder.not_(llvm_ir._value_is_memory(builder, builder.use("lv"))),
                return_method(
                    builder, error_code_value(builder, loc(builder), "await in place: the frame is not in memory")
                ),
            ),
            builder.let(
                "fp_t",
                builder.call_method(
                    lowered_interface_call_no_argument(
                        builder,
                        "lfn",
                        "params",
                        aspect_of(
                            builder, xx(builder), callee_function_type(builder, inner_field(builder, "resume")), "lfn"
                        ),
                    ),
                    "get",
                    builder.int_of(0),
                ),
            ),
            builder.let(
                "fp",
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "argument")),
                    llvm_ir._llvm_value_new(
                        builder, builder.use("fp_t"), llvm_ir._value_memory(builder, builder.use("lv"))
                    ),
                ),
            ),
            *await_values(construct(builder, "lsuspend_in_t", entry("destroy", inner_field(builder, "destroy")))),
            await_loop(builder.use("fp"), builder.use("fr")),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `lcall_t{new, resume, result, destroy}`: a coroutine's `call`, the coroutine awaited in place on the call's
    # argument (as Rust's `f(args).await`): a frame made by `new` in a binding of the caller's, awaited there
    # (`lawait_in_t`), its result. The arguments convert to the parameters at `new` as a call's do, so a borrow passed
    # is reborrowed for the call, and the call lasts until the await completes: the caller, suspended meanwhile, has its
    # borrow back after it. The frame never leaves the call, so nothing it holds outlives it: a destroy of the caller
    # while the await is suspended destroys the frame first (`lsuspend_in_t`).
    callable_type(
        builder,
        statements,
        "lcall_t",
        builder.string("awaited call"),
        [
            ("new", eval_type(builder)),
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
                    inner_field(builder, "new"),
                    aspect_call(builder, xx(builder), other, "lcall_t_m", "new"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "destroy"),
                    aspect_call(builder, xx(builder), other, "lcall_t_m", "destroy"),
                ),
            ),
            and_bool(
                builder,
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "resume"),
                    aspect_call(builder, xx(builder), other, "lcall_t_m", "resume"),
                ),
                is_equal(
                    builder,
                    xx(builder),
                    inner_field(builder, "result"),
                    aspect_call(builder, xx(builder), other, "lcall_t_m", "result"),
                ),
            ),
        ),
        "lebinding",
        [
            builder.let("new_v", empty(inner_field(builder, "new"))),
            builder.let(
                "here_v",
                empty(
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "lawait_in_t",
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
                            "__cw",
                            builder.sequence(
                                builder.let(
                                    "__cf",
                                    builder.call(grafted_value("new_v"), graft(builder, argument(builder, "argument"))),
                                ),
                                builder.module_builder.return_to(
                                    "__cw", builder.call(grafted_value("here_v"), builder.use("__cf"))
                                ),
                            ),
                        )
                    ),
                )
            ),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `lco_in_t{fn}`: a coroutine's `new` or `init` (`fn`), refusing what a reference parameter would keep in the frame
    # of the caller's: a reference the borrow checker tracks (values.atz's `escape_i` refuses) or the address of a
    # place (an argument that is no reference: a local, a part of one). A frame by value can be spawned or stored,
    # outliving what it borrows; `call` lends a borrow for the await instead. A reference without a root (a raw
    # handle as a borrow) is kept as it is.
    callable_type(
        builder,
        statements,
        "lco_in_t",
        builder.string("coroutine frame constructor"),
        [("fn", eval_type(builder))],
        lambda other: is_equal(
            builder,
            xx(builder),
            inner_field(builder, "fn"),
            aspect_call(builder, xx(builder), other, "lco_in_t_m", "fn"),
        ),
        "lebinding",
        [
            builder.let(
                "ps",
                lowered_interface_call_no_argument(
                    builder,
                    "lfn",
                    "params",
                    aspect_of(builder, xx(builder), callee_function_type(builder, inner_field(builder, "fn")), "lfn"),
                ),
            ),
            builder.let("elems", builder.list_new(target_mb.code_value_type(builder))),
            builder.if_else(
                builder.equal(builder.field(builder.use("ps"), "len"), builder.int_of(1)),
                builder.push(builder.use("elems"), argument(builder, "argument")),
                builder.sequence(
                    builder.let(
                        "tk", target_mb.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "argument"))
                    ),
                    builder.if_only(
                        builder.field(builder.use("tk"), "is_some"),
                        builder.foreach(
                            builder.field(builder.use("tk"), "value"),
                            "er",
                            builder.match_eresult(
                                builder.use("er"),
                                "__ep",
                                builder.push(builder.use("elems"), builder.use("__ep")),
                                builder.sequence(),
                            ),
                        ),
                    ),
                ),
            ),
            target_mb.gather_let(builder, "__esc"),
            count_let(builder, "ei"),
            builder.foreach(
                builder.use("elems"),
                "ec",
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("ei"), "v"), builder.field(builder.use("ps"), "len")
                            ),
                            and_bool(
                                builder,
                                code_value_has_value(builder, builder.use("ec")),
                                target_mb.has_aspect_type(
                                    builder,
                                    xx(builder),
                                    builder.call_method(
                                        builder.use("ps"), "get", builder.field(builder.use("ei"), "v")
                                    ),
                                    values_aspect("under_i"),
                                ),
                            ),
                        ),
                        builder.if_else(
                            target_mb.has_aspect_type(
                                builder,
                                xx(builder),
                                code_value_value_type(builder, builder.use("ec")),
                                values_aspect("escape_i"),
                            ),
                            builder.match_eresult(
                                interface_call(
                                    builder,
                                    values_aspect("escape_i"),
                                    "escape",
                                    target_mb.aspect_of_type(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("ec")),
                                        values_aspect("escape_i"),
                                    ),
                                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                                ),
                                "__eo",
                                builder.sequence(),
                                builder.foreach(
                                    builder.use("__eo"), "__ee", builder.push(builder.use("__esc"), builder.use("__ee"))
                                ),
                            ),
                            # not a reference: the parameter would take the address of the caller's place
                            builder.if_only(
                                builder.not_(
                                    target_mb.has_aspect_type(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("ec")),
                                        values_aspect("under_i"),
                                    )
                                ),
                                builder.sequence(
                                    *target_mb.error_push(
                                        builder,
                                        "__esc",
                                        builder.concatenate(
                                            builder.string(
                                                "borrow: a coroutine frame made by new or init can be spawned or"
                                                " stored, so it cannot hold the address of the caller's "
                                            ),
                                            target_mb.type_description(
                                                builder, code_value_value_type(builder, builder.use("ec"))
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
                    builder.increment(builder.field(builder.use("ei"), "v")),
                ),
            ),
            target_mb.fail_gathered(builder, "__esc", target_mb.fail_return(builder)),
            builder.let("fn_v", empty(inner_field(builder, "fn"))),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(builder.call(grafted_value("fn_v"), graft(builder, argument(builder, "argument")))),
                )
            ),
        ],
    )

    await_function_definition(builder, statements)


def await_function_definition(builder, statements):
    """`llvm.await_fn{resume, result}`: the `await` of any pair of functions (declared functions or function
    dependencies) over one pointer, `resume(ptr) -> i1`
    (true once complete) and `result(ptr) -> T` (read once complete), what a coroutine's `await` is over its own
    two: anything driven by polling (an executor's pending operation) is awaited like a coroutine frame. The
    functions' code (a dependency's) comes along with the value."""
    name = "llvm.await_fn"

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
                            builder, xx(builder), code_value_value_type(builder, builder.use(binding)), "lfdep_m"
                        ),
                        and_bool(
                            builder,
                            has_aspect(
                                builder, xx(builder), code_value_value_type(builder, builder.use(binding)), "lgtype_m"
                            ),
                            has_aspect(
                                builder,
                                xx(builder),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, builder.use(binding)),
                                    "lgtype_m",
                                    "base",
                                ),
                                "lfn",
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
        "await_fn_b",
        name,
        body(
            builder,
            builder.let("argv", argument(builder, "argument")),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use("argv"))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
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
                    builder.field(builder.use("rk"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value_value(builder, builder.use("argv"))),
                    ),
                ),
            ),
            *field_code_value("resume_cv", "resume"),
            *field_code_value("result_cv", "result"),
            builder.let("out", llvm_ir._instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("resume_cv"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result_cv"))),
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
                                    "lawait_t",
                                    entry("resume", code_value_value_type(builder, builder.use("resume_cv"))),
                                    entry("result", code_value_value_type(builder, builder.use("result_cv"))),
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
    """`coro_at`'s result: the frame type, the four functions' symbols and their types."""
    return builder.record(
        entry("frame_t", eval_type(builder)),
        entry("init", string_type(builder)),
        entry("resume", string_type(builder)),
        entry("destroy", string_type(builder)),
        entry("result", string_type(builder)),
        entry("init_t", eval_type(builder)),
        entry("resume_t", eval_type(builder)),
        entry("destroy_t", eval_type(builder)),
        entry("result_t", eval_type(builder)),
        entry("new", string_type(builder)),
        entry("new_t", eval_type(builder)),
        entry("throws", bool_type(builder)),
        entry("returns", bool_type(builder)),
    )


def function_type(builder, parameters, result, throws):
    return construct(
        builder,
        "lt_fn",
        entry("params", parameters),
        entry("ret", result),
        entry("varargs", builder.boolean(False)),
        entry("throws", throws),
    )


def split_tail(builder, ok_type):
    """`coro_at`'s end (after the body compile: `out` its instructions, `pre` the parameter stores, `sig` the
    parameter signature, `sstart` the first slot index, `glue0` the start's drop glue, `throws` the coroutine's
    exception type, `suspends` the drop glue by suspension): the frame type, the functions defined."""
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
        """The address of the frame field `idx` (of type `pointee`) as the register `res`."""
        return llvm_ir._instruction(
            builder,
            loc_,
            "gep",
            entry(
                "res",
                llvm_ir._llvm_value_new(builder, construct(builder, "lt_ptr", entry("pointee", pointee)), register),
            ),
            entry("base", builder.use("frame_t")),
            entry("ptr", builder.string(FRAME)),
            entry("idx", builder.list_new(llvm_value_type, value_i32(builder.string("0")), value_i32(index))),
        )

    def store(value, pointer):
        return llvm_ir._store_instruction(builder, loc_, value, pointer)

    def load(register, type_, pointer):
        return llvm_ir._load_instruction(builder, loc_, register, type_, pointer)

    def return_instruction(value_option):
        return llvm_ir._instruction(builder, loc_, "ret", entry("val", value_option))

    def return_void():
        return return_instruction(builder.option_none(llvm_value_type))

    def return_boolean(text):
        return return_instruction(builder.option_some(llvm_value_type, value_i1(builder.string(text))))

    def compare_equal(register, left, right):
        return llvm_ir._instruction(
            builder,
            loc_,
            "cmp",
            entry("res", value_i1(register)),
            entry("op", builder.string("icmp eq")),
            entry("a", left),
            entry("b", right),
        )

    def branch_conditional(condition, true_label, false_label):
        return llvm_ir._instruction_bare(
            builder, "condbr", entry("cond", condition), entry("t", true_label), entry("f", false_label)
        )

    def case(number, label_):
        return builder.record(entry("n", number), entry("label", label_))

    def switch(value, default, cases):
        return llvm_ir._instruction_bare(
            builder, "switch", entry("val", value), entry("default", default), entry("cases", cases)
        )

    def label(name):
        return llvm_ir._label_instruction(builder, name)

    def trap():
        return construct(
            builder,
            "linst",
            entry("k", builder.call(builder.lower_use("li_trap"), builder.tuple())),
            entry("loc", builder.option_some(target_mb.loc_type(builder), loc_)),
        )

    def uses(instruction):
        return host_call(builder, "h_coro_uses", instruction)

    def memory_names(instruction):
        return host_call(builder, "h_coro_mems", instruction)

    def escapes(instruction):
        return host_call(builder, "h_coro_escapes", instruction)

    def definition_of(instruction):
        return host_call(builder, "h_coro_def", instruction)

    def substitute(instruction, mapping):
        return host_call_record(builder, "h_coro_subst", entry("inst", instruction), entry("map", mapping))

    def field(key, type_):
        return construct(
            builder,
            "lfield",
            entry("key", builder.module_builder.as_(key, builder.module_builder.types_constkey())),
            entry("ty", type_),
        )

    def kind(instruction):
        return builder.call_method(instruction, "k", builder.tuple())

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
        return builder.field(builder.use(name), "v")

    def list_get(items, index):
        return builder.call_method(items, "get", index)

    def list_length(items):
        return builder.field(items, "len")

    def fresh():
        return llvm_ir._fresh(builder, llvm_module)

    def fresh_label():
        return llvm_ir._fresh_label(builder, llvm_module)

    def suspend_number(match_name):
        """The state number of the `suspend` instruction matched as `q`."""
        return to_string(builder, builder.field(builder.use(match_name), "n"))

    def glue_instructions(state_text):
        return host_call(builder, "h_insts", map_get(builder.use("suspends"), state_text))

    def for_range(label_, counter_name, bound, *statements):
        """Statements: `stmts` for `i_name` (a counter) from 0 below `n_expr`."""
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
        """Statement: the block `b` appended to the list of `name` in the map `lst_name` (made on first use)."""
        return builder.sequence(
            builder.if_only(
                builder.not_(map_has(builder.use(map_name), name)),
                map_put(builder.use(map_name), name, builder.list_new(integer_type(builder))),
            ),
            push(builder, map_get(builder.use(map_name), name), block),
        )

    def edge(from_block, to_label):
        return builder.sequence(
            push(builder, builder.use("efrom"), from_block), push(builder, builder.use("eto"), to_label)
        )

    def define(name, result, signature, instructions, allocas):
        return builder.call_method(
            llvm_module,
            "define_fn",
            builder.record(
                entry("name", name),
                entry("ret", result),
                entry("sig", signature),
                entry("insts", instructions),
                entry("allocas", allocas),
                entry("loc", loc_),
                entry("public", builder.boolean(False)),
                entry("attrs", builder.string_constant("")),
            ),
        )

    def prologue(output, suffix):
        """Statements: onto `rout`, the frame field addresses (a slot's under its own name, so the body and the
        glue stand; `stp<sfx>` the state's, `rsp<sfx>` the result's, `stv<sfx>` the state loaded, `fp<sfx>` a
        field's address by name)."""
        field_pointers, state_pointer, result_pointer, state_value = (
            "fp" + suffix,
            "stp" + suffix,
            "rsp" + suffix,
            "stv" + suffix,
        )
        return [
            builder.let(field_pointers, builder.map_new(string_type(builder), string_type(builder))),
            builder.foreach(
                builder.use("fidx"),
                "fe",
                builder.sequence(
                    builder.let("fk", builder.field(builder.use("fe"), "key")),
                    builder.let(
                        "fv",
                        to_string(
                            builder,
                            builder.module_builder.as_(
                                builder.field(builder.use("fe"), "value"), builder.module_builder.types_int()
                            ),
                        ),
                    ),
                    builder.if_else(
                        map_has(builder.use("def_ty"), builder.use("fk")),
                        builder.sequence(
                            builder.let("g", fresh()),
                            push(
                                builder,
                                output,
                                frame_field_address(
                                    builder.use("g"), builder.use("fv"), map_get(builder.use("fty"), builder.use("fk"))
                                ),
                            ),
                            map_put(builder.use(field_pointers), builder.use("fk"), builder.use("g")),
                        ),
                        builder.sequence(
                            push(
                                builder,
                                output,
                                frame_field_address(
                                    builder.use("fk"), builder.use("fv"), map_get(builder.use("fty"), builder.use("fk"))
                                ),
                            ),
                            map_put(builder.use(field_pointers), builder.use("fk"), builder.use("fk")),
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
                        to_string(builder, counter("ridx")),
                        builder.use("fret"),
                    ),
                ),
            ),
            builder.let(state_value, fresh()),
            push(builder, output, load(builder.use(state_value), i32, builder.use(state_pointer))),
        ]

    def parameter_places(output, suffix):
        """Statements: onto `rout`, the registers the parameter stores (`pre`) define: the places of an aggregate
        parameter's parts, addresses over its slot (which the prologue gives under its own name), that the body and
        the glue use; `init` alone holds the stores."""
        return [
            builder.foreach(
                builder.use("pre"),
                "pp" + suffix,
                builder.if_only(
                    builder.field(definition_of(builder.use("pp" + suffix)), "is_some"),
                    push(builder, output, builder.use("pp" + suffix)),
                ),
            )
        ]

    def dispatch(output, state_value, label_finished, label_start, labels, label_trap, suffix):
        """Statements: onto `rout`, the switch on the state `stv`: -1 and -2 to `lfinished`, 0 to `lstart`, each
        suspension's number to its label in `labels`, anything else to `ltrap`."""
        cases = "cases" + suffix
        return [
            builder.let(
                cases,
                builder.list_new(
                    builder.record(entry("n", string_type(builder)), entry("label", string_type(builder)))
                ),
            ),
            push(builder, builder.use(cases), case(builder.string(STATE_DONE), label_finished)),
            push(builder, builder.use(cases), case(builder.string(STATE_GONE), label_finished)),
            push(builder, builder.use(cases), case(builder.string("0"), label_start)),
            builder.foreach(
                builder.use("sus"),
                "sn" + suffix,
                push(
                    builder,
                    builder.use(cases),
                    case(builder.use("sn" + suffix), map_get(labels, builder.use("sn" + suffix))),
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
        # The function's slots from `sstart` (the parameters' first).
        builder.let("slot_ty", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("slot_names", builder.list_new(string_type(builder))),
        builder.let("pslots", builder.list_new(string_type(builder))),
        count_let(builder, "si"),
        builder.foreach(
            inner_field(builder, "slots"),
            "s0",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_ge(counter("si"), counter("sstart")),
                    builder.sequence(
                        builder.let("sn", builder.call_method(builder.use("s0"), "name", builder.tuple())),
                        push(builder, builder.use("slot_names"), builder.use("sn")),
                        map_put(
                            builder.use("slot_ty"),
                            builder.use("sn"),
                            builder.call_method(builder.use("s0"), "ty", builder.tuple()),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(
                                builder.module_builder.operator_sub(counter("si"), counter("sstart")),
                                builder.field(argument(builder, "params"), "len"),
                            ),
                            push(builder, builder.use("pslots"), builder.use("sn")),
                        ),
                    ),
                ),
                builder.increment(counter("si")),
            ),
        ),
        # One pass over the body: the block of each instruction (a label or a suspension opens one; `iblk`), the
        # control-flow edges (`efrom`/`eto` by label, `ffrom` a fall-through into the next block, `sfrom` a
        # suspension into the next block), the registers defined (typed, by block: `def_ty`/`def_blk`) and their
        # use blocks (`use_blks`), the slots' access blocks (`mem_blks`) and those whose address escapes
        # (`escaped`), and per suspension the registers (`glue_regs`) and slots (`glue_slots`) its glue reads.
        builder.let("def_ty", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("def_blk", builder.map_new(string_type(builder), integer_box)),
        builder.let("use_blks", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let("mem_blks", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let("escaped", builder.map_new(string_type(builder), integer_box)),
        builder.let("glue_regs", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
        builder.let("glue_slots", builder.map_new(string_type(builder), integer_box)),
        builder.let("iblk", builder.list_new(integer_type(builder))),
        builder.let("lbl_blk", builder.map_new(string_type(builder), integer_box)),
        builder.let("efrom", builder.list_new(integer_type(builder))),
        builder.let("eto", builder.list_new(string_type(builder))),
        builder.let("ffrom", builder.list_new(integer_type(builder))),
        builder.let("sfrom", builder.list_new(integer_type(builder))),
        count_let(builder, "blk"),
        builder.let("open", builder.record(entry("v", builder.int_of(1)))),
        builder.let("sus", builder.list_new(string_type(builder))),
        builder.foreach(
            out,
            "i0",
            builder.sequence(
                builder.match_of(
                    kind(builder.use("i0")),
                    "q",
                    builder.sequence(),
                    entry(
                        "label",
                        builder.sequence(
                            builder.if_only(
                                builder.equal(counter("open"), builder.int_of(1)),
                                push(builder, builder.use("ffrom"), counter("blk")),
                            ),
                            builder.increment(counter("blk")),
                            map_put(builder.use("lbl_blk"), builder.field(builder.use("q"), "name"), counter("blk")),
                            builder.module_builder.set(counter("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                push(builder, builder.use("iblk"), counter("blk")),
                builder.foreach(
                    escapes(builder.use("i0")),
                    "u",
                    builder.if_else(
                        map_has(builder.use("def_blk"), builder.use("u")),
                        push_block("use_blks", builder.use("u"), counter("blk")),
                        builder.if_only(
                            map_has(builder.use("slot_ty"), builder.use("u")),
                            mark(builder.use("escaped"), builder.use("u")),
                        ),
                    ),
                ),
                builder.foreach(
                    memory_names(builder.use("i0")),
                    "mu",
                    builder.if_else(
                        map_has(builder.use("def_blk"), builder.use("mu")),
                        push_block("use_blks", builder.use("mu"), counter("blk")),
                        builder.if_only(
                            map_has(builder.use("slot_ty"), builder.use("mu")),
                            push_block("mem_blks", builder.use("mu"), counter("blk")),
                        ),
                    ),
                ),
                builder.match_of(
                    kind(builder.use("i0")),
                    "q",
                    builder.sequence(),
                    entry(
                        "br",
                        builder.sequence(
                            edge(counter("blk"), builder.field(builder.use("q"), "name")),
                            builder.module_builder.set(counter("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "condbr",
                        builder.sequence(
                            edge(counter("blk"), builder.field(builder.use("q"), "t")),
                            edge(counter("blk"), builder.field(builder.use("q"), "f")),
                            builder.module_builder.set(counter("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "switch",
                        builder.sequence(
                            edge(counter("blk"), builder.field(builder.use("q"), "default")),
                            builder.foreach(
                                builder.field(builder.use("q"), "cases"),
                                "sc",
                                edge(counter("blk"), builder.field(builder.use("sc"), "label")),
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
                            builder.let("n", suspend_number("q")),
                            push(builder, builder.use("sus"), builder.use("n")),
                            map_put(builder.use("glue_regs"), builder.use("n"), builder.list_new(string_type(builder))),
                            builder.let("glue_seen", builder.map_new(string_type(builder), integer_box)),
                            builder.foreach(
                                glue_instructions(builder.use("n")),
                                "gi",
                                builder.sequence(
                                    builder.foreach(
                                        uses(builder.use("gi")),
                                        "gu",
                                        builder.if_else(
                                            map_has(builder.use("def_blk"), builder.use("gu")),
                                            builder.if_only(
                                                builder.not_(map_has(builder.use("glue_seen"), builder.use("gu"))),
                                                builder.sequence(
                                                    mark(builder.use("glue_seen"), builder.use("gu")),
                                                    push(
                                                        builder,
                                                        map_get(builder.use("glue_regs"), builder.use("n")),
                                                        builder.use("gu"),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                map_has(builder.use("slot_ty"), builder.use("gu")),
                                                mark(builder.use("glue_slots"), builder.use("gu")),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        escapes(builder.use("gi")),
                                        "ge",
                                        builder.if_only(
                                            map_has(builder.use("slot_ty"), builder.use("ge")),
                                            mark(builder.use("escaped"), builder.use("ge")),
                                        ),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("sfrom"), counter("blk")),
                            builder.increment(counter("blk")),
                            builder.module_builder.set(counter("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.let("d0", definition_of(builder.use("i0"))),
                builder.if_only(
                    builder.field(builder.use("d0"), "is_some"),
                    builder.sequence(
                        builder.let("dr", llvm_ir._value_reference(builder, builder.field(builder.use("d0"), "value"))),
                        map_put(
                            builder.use("def_ty"),
                            builder.use("dr"),
                            llvm_ir._value_type_of(builder, builder.field(builder.use("d0"), "value")),
                        ),
                        map_put(builder.use("def_blk"), builder.use("dr"), counter("blk")),
                    ),
                ),
            ),
        ),
        builder.let("nblk", builder.module_builder.operator_add(counter("blk"), builder.int_of(1))),
        # The successors of each block (`succ`), and those through a suspension (`ssucc`).
        builder.let("succ", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        builder.let("ssucc", builder.map_new(string_type(builder), builder.list_type(integer_type(builder)))),
        *for_range(
            "rb",
            "bi",
            builder.use("nblk"),
            map_put(builder.use("succ"), block_key(counter("bi")), builder.list_new(integer_type(builder))),
            map_put(builder.use("ssucc"), block_key(counter("bi")), builder.list_new(integer_type(builder))),
        ),
        *for_range(
            "re",
            "ei",
            list_length(builder.use("efrom")),
            push(
                builder,
                map_get(builder.use("succ"), block_key(list_get(builder.use("efrom"), counter("ei")))),
                map_get_integer(builder.use("lbl_blk"), list_get(builder.use("eto"), counter("ei"))),
            ),
        ),
        builder.foreach(
            builder.use("ffrom"),
            "fb",
            push(
                builder,
                map_get(builder.use("succ"), block_key(builder.use("fb"))),
                builder.module_builder.operator_add(builder.use("fb"), builder.int_of(1)),
            ),
        ),
        builder.foreach(
            builder.use("sfrom"),
            "sb",
            push(
                builder,
                map_get(builder.use("ssucc"), block_key(builder.use("sb"))),
                builder.module_builder.operator_add(builder.use("sb"), builder.int_of(1)),
            ),
        ),
        # `sreach`: by block, the blocks reachable from it through at least one suspension (a search over
        # (block, suspended) states).
        builder.let(
            "sreach", builder.map_new(string_type(builder), builder.map_type(string_type(builder), integer_box))
        ),
        *for_range(
            "rd",
            "di",
            builder.use("nblk"),
            builder.let("reach", builder.map_new(string_type(builder), integer_box)),
            builder.let("vis", builder.map_new(string_type(builder), integer_box)),
            builder.let("wb", builder.list_new(integer_type(builder))),
            builder.let("wf", builder.list_new(integer_type(builder))),
            builder.foreach(
                map_get(builder.use("succ"), block_key(counter("di"))),
                "s1",
                builder.sequence(
                    push(builder, builder.use("wb"), builder.use("s1")),
                    push(builder, builder.use("wf"), builder.int_of(0)),
                ),
            ),
            builder.foreach(
                map_get(builder.use("ssucc"), block_key(counter("di"))),
                "s2",
                builder.sequence(
                    push(builder, builder.use("wb"), builder.use("s2")),
                    push(builder, builder.use("wf"), builder.int_of(1)),
                ),
            ),
            *for_range(
                "rw",
                "wi",
                list_length(builder.use("wb")),
                builder.let("b", list_get(builder.use("wb"), counter("wi"))),
                builder.let("f", list_get(builder.use("wf"), counter("wi"))),
                builder.let(
                    "vk",
                    builder.concatenate(
                        block_key(builder.use("b")), builder.string(":"), to_string(builder, builder.use("f"))
                    ),
                ),
                builder.if_only(
                    builder.not_(map_has(builder.use("vis"), builder.use("vk"))),
                    builder.sequence(
                        mark(builder.use("vis"), builder.use("vk")),
                        builder.if_only(
                            builder.equal(builder.use("f"), builder.int_of(1)),
                            mark(builder.use("reach"), block_key(builder.use("b"))),
                        ),
                        builder.foreach(
                            map_get(builder.use("succ"), block_key(builder.use("b"))),
                            "s3",
                            builder.sequence(
                                push(builder, builder.use("wb"), builder.use("s3")),
                                push(builder, builder.use("wf"), builder.use("f")),
                            ),
                        ),
                        builder.foreach(
                            map_get(builder.use("ssucc"), block_key(builder.use("b"))),
                            "s4",
                            builder.sequence(
                                push(builder, builder.use("wb"), builder.use("s4")),
                                push(builder, builder.use("wf"), builder.int_of(1)),
                            ),
                        ),
                    ),
                ),
            ),
            map_put(builder.use("sreach"), block_key(counter("di")), builder.use("reach")),
        ),
        # The registers kept in the frame (`cross`): used in another block reachable from the definition's through
        # a suspension (a use in the definition's own block follows the definition on a straight line, whichever
        # way the block was entered), or read by drop glue.
        builder.let("cross", builder.map_new(string_type(builder), integer_box)),
        builder.foreach(
            builder.use("def_blk"),
            "de",
            builder.sequence(
                builder.let("dn", builder.field(builder.use("de"), "key")),
                builder.let(
                    "db",
                    builder.module_builder.as_(
                        builder.field(builder.use("de"), "value"), builder.module_builder.types_int()
                    ),
                ),
                builder.let("dreach", map_get(builder.use("sreach"), block_key(builder.use("db")))),
                builder.if_only(
                    map_has(builder.use("use_blks"), builder.use("dn")),
                    builder.foreach(
                        map_get(builder.use("use_blks"), builder.use("dn")),
                        "ub",
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.not_(builder.equal(builder.use("ub"), builder.use("db"))),
                                map_has(builder.use("dreach"), block_key(builder.use("ub"))),
                            ),
                            mark(builder.use("cross"), builder.use("dn")),
                        ),
                    ),
                ),
            ),
        ),
        builder.foreach(
            builder.use("glue_regs"),
            "gre",
            builder.foreach(
                builder.field(builder.use("gre"), "value"), "gr", mark(builder.use("cross"), builder.use("gr"))
            ),
        ),
        # The start's glue (the parameters' drops, `destroy` at state 0) reads slots too, as each suspension's does.
        builder.foreach(
            host_call(builder, "h_insts", builder.use("glue0")),
            "g0",
            builder.sequence(
                builder.foreach(
                    uses(builder.use("g0")),
                    "g0u",
                    builder.if_only(
                        map_has(builder.use("slot_ty"), builder.use("g0u")),
                        mark(builder.use("glue_slots"), builder.use("g0u")),
                    ),
                ),
                builder.foreach(
                    escapes(builder.use("g0")),
                    "g0e",
                    builder.if_only(
                        map_has(builder.use("slot_ty"), builder.use("g0e")),
                        mark(builder.use("escaped"), builder.use("g0e")),
                    ),
                ),
            ),
        ),
        # The slots kept in the frame (`fslots`): the parameters', those accessed in a block reachable from another
        # access's through a suspension, those whose address escapes, those the glue (any state's) reads.
        builder.let("fslots", builder.map_new(string_type(builder), integer_box)),
        builder.foreach(builder.use("pslots"), "ps0", mark(builder.use("fslots"), builder.use("ps0"))),
        builder.foreach(
            builder.use("escaped"), "es", mark(builder.use("fslots"), builder.field(builder.use("es"), "key"))
        ),
        builder.foreach(
            builder.use("glue_slots"), "gs", mark(builder.use("fslots"), builder.field(builder.use("gs"), "key"))
        ),
        builder.foreach(
            builder.use("mem_blks"),
            "me",
            builder.sequence(
                builder.let("mn", builder.field(builder.use("me"), "key")),
                builder.foreach(
                    builder.field(builder.use("me"), "value"),
                    "ma",
                    builder.foreach(
                        builder.field(builder.use("me"), "value"),
                        "mb",
                        builder.if_only(
                            map_has(
                                map_get(builder.use("sreach"), block_key(builder.use("ma"))),
                                block_key(builder.use("mb")),
                            ),
                            mark(builder.use("fslots"), builder.use("mn")),
                        ),
                    ),
                ),
            ),
        ),
        # The frame: state, the frame slots (the parameters' first), the registers kept across, the result;
        # `fidx` the field index by slot or register name. The other slots are `resume`'s allocas.
        builder.let("fields", builder.list_new(lowered_object_type(builder, "lfield"))),
        push(builder, builder.use("fields"), field(builder.string("state"), i32)),
        builder.let("fidx", builder.map_new(string_type(builder), integer_box)),
        builder.let("fty", builder.map_new(string_type(builder), eval_type(builder))),
        count_let(builder, "fi"),
        builder.increment(counter("fi")),
        builder.let("rallocas", builder.list_new(lowered_object_type(builder, "lalloca"))),
        builder.foreach(
            builder.use("slot_names"),
            "sn1",
            builder.if_else(
                map_has(builder.use("fslots"), builder.use("sn1")),
                builder.sequence(
                    push(
                        builder,
                        builder.use("fields"),
                        field(builder.use("sn1"), map_get(builder.use("slot_ty"), builder.use("sn1"))),
                    ),
                    map_put(builder.use("fidx"), builder.use("sn1"), counter("fi")),
                    map_put(
                        builder.use("fty"), builder.use("sn1"), map_get(builder.use("slot_ty"), builder.use("sn1"))
                    ),
                    builder.increment(counter("fi")),
                ),
                push(
                    builder,
                    builder.use("rallocas"),
                    construct(
                        builder,
                        "lalloca",
                        entry("name", builder.use("sn1")),
                        entry("ty", map_get(builder.use("slot_ty"), builder.use("sn1"))),
                    ),
                ),
            ),
        ),
        builder.foreach(
            builder.use("cross"),
            "ce",
            builder.sequence(
                builder.let("cr", builder.field(builder.use("ce"), "key")),
                push(
                    builder,
                    builder.use("fields"),
                    field(builder.use("cr"), map_get(builder.use("def_ty"), builder.use("cr"))),
                ),
                map_put(builder.use("fidx"), builder.use("cr"), counter("fi")),
                map_put(builder.use("fty"), builder.use("cr"), map_get(builder.use("def_ty"), builder.use("cr"))),
                builder.increment(counter("fi")),
            ),
        ),
        count_let(builder, "ridx"),
        builder.if_only(
            builder.not_(builder.use("is_void")),
            builder.sequence(
                builder.module_builder.set(counter("ridx"), counter("fi")),
                push(builder, builder.use("fields"), field(builder.string("result"), builder.use("fret"))),
                builder.increment(counter("fi")),
            ),
        ),
        builder.let(
            "frame_t",
            construct(
                builder,
                "lt_struct",
                entry("name", builder.concatenate(builder.use("fname"), builder.string(".frame"))),
                entry("fields", builder.use("fields")),
                entry("tail", builder.option_none(lowered_object_type(builder, "ltail"))),
            ),
        ),
        builder.let("fr_ptr_t", construct(builder, "lt_ptr", entry("pointee", builder.use("frame_t")))),
        # The label after each suspension, by its state number.
        builder.let("rl", builder.map_new(string_type(builder), string_type(builder))),
        builder.foreach(builder.use("sus"), "sn0", map_put(builder.use("rl"), builder.use("sn0"), fresh_label())),
        # resume: the field addresses, the dispatch, the body.
        builder.let("rout", llvm_ir._instructions_new(builder)),
        *prologue(builder.use("rout"), ""),
        *parameter_places(builder.use("rout"), "r"),
        builder.let("ldone", fresh_label()),
        builder.let("l0", fresh_label()),
        builder.let("ltrap", fresh_label()),
        *dispatch(
            builder.use("rout"),
            "stv",
            builder.use("ldone"),
            builder.use("l0"),
            builder.use("rl"),
            builder.use("ltrap"),
            "r",
        ),
        push(builder, builder.use("rout"), label(builder.use("ldone"))),
        push(builder, builder.use("rout"), return_boolean("true")),
        push(builder, builder.use("rout"), label(builder.use("l0"))),
        count_let(builder, "ii"),
        builder.foreach(
            out,
            "i1x",
            builder.sequence(
                builder.let("cb", list_get(builder.use("iblk"), counter("ii"))),
                builder.increment(counter("ii")),
                # A register kept in the frame is stored after its definition and reloaded before each use outside
                # its definition's block.
                builder.let("sm", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    uses(builder.use("i1x")),
                    "u2",
                    builder.if_only(
                        and_bool(
                            builder,
                            map_has(builder.use("cross"), builder.use("u2")),
                            builder.not_(
                                builder.equal(
                                    map_get_integer(builder.use("def_blk"), builder.use("u2")), builder.use("cb")
                                )
                            ),
                        ),
                        builder.if_only(
                            builder.not_(map_has(builder.use("sm"), builder.use("u2"))),
                            builder.sequence(
                                builder.let("ld", fresh()),
                                push(
                                    builder,
                                    builder.use("rout"),
                                    load(
                                        builder.use("ld"),
                                        map_get(builder.use("def_ty"), builder.use("u2")),
                                        map_get(builder.use("fp"), builder.use("u2")),
                                    ),
                                ),
                                map_put(builder.use("sm"), builder.use("u2"), builder.use("ld")),
                            ),
                        ),
                    ),
                ),
                builder.let("i2", substitute(builder.use("i1x"), builder.use("sm"))),
                builder.match_of(
                    kind(builder.use("i2")),
                    "q",
                    builder.sequence(
                        push(builder, builder.use("rout"), builder.use("i2")),
                        builder.let("d2", definition_of(builder.use("i2"))),
                        builder.if_only(
                            builder.field(builder.use("d2"), "is_some"),
                            builder.sequence(
                                builder.let(
                                    "d2r", llvm_ir._value_reference(builder, builder.field(builder.use("d2"), "value"))
                                ),
                                builder.if_only(
                                    map_has(builder.use("cross"), builder.use("d2r")),
                                    push(
                                        builder,
                                        builder.use("rout"),
                                        store(
                                            builder.field(builder.use("d2"), "value"),
                                            map_get(builder.use("fp"), builder.use("d2r")),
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
                                builder, builder.use("rout"), store(value_i32(suspend_number("q")), builder.use("stp"))
                            ),
                            push(builder, builder.use("rout"), return_boolean("false")),
                            push(builder, builder.use("rout"), label(map_get(builder.use("rl"), suspend_number("q")))),
                        ),
                    ),
                    entry(
                        "ret",
                        builder.sequence(
                            builder.if_only(
                                builder.field(builder.use("q"), "val", "is_some"),
                                push(
                                    builder,
                                    builder.use("rout"),
                                    store(
                                        builder.field(builder.use("q"), "val", "value"),
                                        builder.field(builder.use("rsp"), "value"),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("rout"),
                                store(value_i32(builder.string(STATE_DONE)), builder.use("stp")),
                            ),
                            push(builder, builder.use("rout"), return_boolean("true")),
                        ),
                    ),
                    # The body's exception leaves through `resume`: the frame is finished without a result.
                    entry(
                        "throw",
                        builder.sequence(
                            push(
                                builder,
                                builder.use("rout"),
                                store(value_i32(builder.string(STATE_GONE)), builder.use("stp")),
                            ),
                            push(builder, builder.use("rout"), builder.use("i2")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "resume_t",
            function_type(
                builder, builder.list_new(eval_type(builder), builder.use("fr_ptr_t")), i1, builder.use("throws")
            ),
        ),
        builder.let("resume_abi", exc.abi_result(builder, builder.use("ctx"), i1, builder.use("throws"))),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".resume")),
            builder.use("resume_abi"),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            host_call_record(
                builder,
                "h_fn_exits",
                entry("mod", llvm_module),
                entry("loc", loc_),
                entry("insts", builder.use("rout")),
                entry("abi", builder.use("resume_abi")),
                entry("throws", builder.use("throws")),
                entry("is_void", builder.boolean(False)),
            ),
            builder.use("rallocas"),
        ),
        # destroy: the dispatch on the state to that suspension's drop glue (the start's: the parameters'), the
        # registers the glue reads loaded there, then the state -2; a finished frame needs nothing.
        builder.let("dout", llvm_ir._instructions_new(builder)),
        *prologue(builder.use("dout"), "d"),
        *parameter_places(builder.use("dout"), "d"),
        builder.let("lnothing", fresh_label()),
        builder.let("l0d", fresh_label()),
        builder.let("ltrapd", fresh_label()),
        builder.let("dl", builder.map_new(string_type(builder), string_type(builder))),
        builder.foreach(builder.use("sus"), "sn2", map_put(builder.use("dl"), builder.use("sn2"), fresh_label())),
        *dispatch(
            builder.use("dout"),
            "stvd",
            builder.use("lnothing"),
            builder.use("l0d"),
            builder.use("dl"),
            builder.use("ltrapd"),
            "d",
        ),
        push(builder, builder.use("dout"), label(builder.use("lnothing"))),
        push(builder, builder.use("dout"), return_void()),
        push(builder, builder.use("dout"), label(builder.use("l0d"))),
        append_code(builder, builder.use("dout"), builder.use("glue0")),
        push(builder, builder.use("dout"), store(value_i32(builder.string(STATE_GONE)), builder.use("stpd"))),
        push(builder, builder.use("dout"), return_void()),
        builder.foreach(
            builder.use("sus"),
            "sn4",
            builder.sequence(
                push(builder, builder.use("dout"), label(map_get(builder.use("dl"), builder.use("sn4")))),
                builder.let("gm", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    map_get(builder.use("glue_regs"), builder.use("sn4")),
                    "gr2",
                    builder.sequence(
                        builder.let("gl", fresh()),
                        push(
                            builder,
                            builder.use("dout"),
                            load(
                                builder.use("gl"),
                                map_get(builder.use("def_ty"), builder.use("gr2")),
                                map_get(builder.use("fpd"), builder.use("gr2")),
                            ),
                        ),
                        map_put(builder.use("gm"), builder.use("gr2"), builder.use("gl")),
                    ),
                ),
                builder.foreach(
                    glue_instructions(builder.use("sn4")),
                    "gi2",
                    push(builder, builder.use("dout"), substitute(builder.use("gi2"), builder.use("gm"))),
                ),
                push(builder, builder.use("dout"), store(value_i32(builder.string(STATE_GONE)), builder.use("stpd"))),
                push(builder, builder.use("dout"), return_void()),
            ),
        ),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".destroy")),
            construct_with(builder, "lt_void", builder.tuple()),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            builder.use("dout"),
            builder.list_new(lowered_object_type(builder, "lalloca")),
        ),
        # init: the parameters into their frame slots, the state 0.
        builder.let("iout", llvm_ir._instructions_new(builder)),
        builder.foreach(
            builder.use("pslots"),
            "ps",
            push(
                builder,
                builder.use("iout"),
                frame_field_address(
                    builder.use("ps"),
                    to_string(builder, map_get_integer(builder.use("fidx"), builder.use("ps"))),
                    map_get(builder.use("fty"), builder.use("ps")),
                ),
            ),
        ),
        builder.foreach(builder.use("pre"), "p0", push(builder, builder.use("iout"), builder.use("p0"))),
        builder.let("stp2", fresh()),
        push(builder, builder.use("iout"), frame_field_address(builder.use("stp2"), builder.string("0"), i32)),
        push(builder, builder.use("iout"), store(value_i32(builder.string("0")), builder.use("stp2"))),
        push(builder, builder.use("iout"), return_void()),
        builder.let("isig", builder.list_new(string_type(builder), builder.string("ptr " + FRAME))),
        builder.foreach(builder.use("sig"), "sg", push(builder, builder.use("isig"), builder.use("sg"))),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".init")),
            construct_with(builder, "lt_void", builder.tuple()),
            builder.use("isig"),
            builder.use("iout"),
            builder.list_new(lowered_object_type(builder, "lalloca")),
        ),
        # result: the result of a frame at state -1 moved out (the state -2 after); any other state is a trap.
        builder.let("qout", llvm_ir._instructions_new(builder)),
        builder.let("qsp", fresh()),
        push(builder, builder.use("qout"), frame_field_address(builder.use("qsp"), builder.string("0"), i32)),
        builder.let("qst", fresh()),
        push(builder, builder.use("qout"), load(builder.use("qst"), i32, builder.use("qsp"))),
        builder.let("qc", fresh()),
        push(
            builder,
            builder.use("qout"),
            compare_equal(builder.use("qc"), value_i32(builder.use("qst")), value_i32(builder.string(STATE_DONE))),
        ),
        builder.let("lq", fresh_label()),
        builder.let("lqt", fresh_label()),
        push(
            builder,
            builder.use("qout"),
            branch_conditional(value_i1(builder.use("qc")), builder.use("lq"), builder.use("lqt")),
        ),
        push(builder, builder.use("qout"), label(builder.use("lqt"))),
        push(builder, builder.use("qout"), trap()),
        push(builder, builder.use("qout"), label(builder.use("lq"))),
        push(builder, builder.use("qout"), store(value_i32(builder.string(STATE_GONE)), builder.use("qsp"))),
        builder.if_else(
            builder.use("is_void"),
            push(builder, builder.use("qout"), return_void()),
            builder.sequence(
                builder.let("rp", fresh()),
                push(
                    builder,
                    builder.use("qout"),
                    frame_field_address(builder.use("rp"), to_string(builder, counter("ridx")), builder.use("fret")),
                ),
                builder.let("rv", fresh()),
                push(builder, builder.use("qout"), load(builder.use("rv"), builder.use("fret"), builder.use("rp"))),
                push(
                    builder,
                    builder.use("qout"),
                    return_instruction(
                        builder.option_some(
                            llvm_value_type, llvm_ir._llvm_value_new(builder, builder.use("fret"), builder.use("rv"))
                        )
                    ),
                ),
            ),
        ),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".result")),
            builder.use("fret"),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            builder.use("qout"),
            builder.list_new(lowered_object_type(builder, "lalloca")),
        ),
        builder.let("iparams", builder.list_new(eval_type(builder), builder.use("fr_ptr_t"))),
        builder.foreach(builder.use("ptypes"), "pt", push(builder, builder.use("iparams"), builder.use("pt"))),
        builder.let(
            "init_ft",
            function_type(
                builder,
                builder.use("iparams"),
                construct_with(builder, "lt_void", builder.tuple()),
                builder.option_none(eval_type(builder)),
            ),
        ),
        # new: a frame by value, `init`ed from the parameters in a stack frame of its own (a frame never resumed
        # moves freely: it holds the parameters and the state 0, nothing addressing itself).
        builder.let("nout", llvm_ir._instructions_new(builder)),
        builder.let(
            "nargs",
            builder.list_new(
                llvm_value_type, llvm_ir._llvm_value_new(builder, builder.use("fr_ptr_t"), builder.string(NEW_FRAME))
            ),
        ),
        count_let(builder, "ni"),
        builder.foreach(
            builder.use("ptypes"),
            "pt2",
            builder.sequence(
                push(
                    builder,
                    builder.use("nargs"),
                    llvm_ir._llvm_value_new(
                        builder,
                        builder.use("pt2"),
                        builder.concatenate(
                            builder.string("%a"), to_string(builder, builder.field(builder.use("ni"), "v"))
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("ni"), "v")),
            ),
        ),
        push(
            builder,
            builder.use("nout"),
            llvm_ir._instruction(
                builder,
                loc_,
                "call",
                entry("res", builder.option_none(llvm_value_type)),
                entry(
                    "fn",
                    llvm_ir._llvm_value_new(
                        builder,
                        builder.use("init_ft"),
                        builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".init")),
                    ),
                ),
                entry("args", builder.use("nargs")),
            ),
        ),
        builder.let("nv", fresh()),
        push(builder, builder.use("nout"), load(builder.use("nv"), builder.use("frame_t"), builder.string(NEW_FRAME))),
        push(
            builder,
            builder.use("nout"),
            return_instruction(
                builder.option_some(
                    llvm_value_type, llvm_ir._llvm_value_new(builder, builder.use("frame_t"), builder.use("nv"))
                )
            ),
        ),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".new")),
            builder.use("frame_t"),
            builder.use("sig"),
            builder.use("nout"),
            builder.list_new(
                lowered_object_type(builder, "lalloca"),
                construct(
                    builder, "lalloca", entry("name", builder.string(NEW_FRAME)), entry("ty", builder.use("frame_t"))
                ),
            ),
        ),
        builder.return_(
            builder.eresult_ok(
                ok_type,
                builder.record(
                    entry("frame_t", builder.use("frame_t")),
                    entry(
                        "init", builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".init"))
                    ),
                    entry(
                        "resume",
                        builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".resume")),
                    ),
                    entry(
                        "destroy",
                        builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".destroy")),
                    ),
                    entry(
                        "result",
                        builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".result")),
                    ),
                    entry("init_t", builder.use("init_ft")),
                    entry("resume_t", builder.use("resume_t")),
                    entry(
                        "destroy_t",
                        function_type(
                            builder,
                            builder.list_new(eval_type(builder), builder.use("fr_ptr_t")),
                            construct_with(builder, "lt_void", builder.tuple()),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry(
                        "result_t",
                        function_type(
                            builder,
                            builder.list_new(eval_type(builder), builder.use("fr_ptr_t")),
                            builder.use("fret"),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry(
                        "new", builder.concatenate(builder.string("@"), builder.use("fname"), builder.string(".new"))
                    ),
                    entry(
                        "new_t",
                        function_type(
                            builder,
                            builder.use("ptypes"),
                            builder.use("frame_t"),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry("throws", builder.field(builder.use("throws"), "is_some")),
                    entry("returns", builder.not_(builder.use("is_void"))),
                ),
            )
        ),
    ]


# The functions a coroutine splits into, each a dependency of its own under `<sym>.<part>`.
DEPENDENCY_PARTS = ["init", "resume", "destroy", "result", "new"]
# The parts storing their arguments in a frame (`lco_in_t`: no tracked borrow is kept there).
CHECKED_PARTS = ["init", "new"]


def coroutine_result_type(builder):
    """What `coro_fn` and `coro_dep` yield: the frame type, the five functions, the `await`, whether the coroutine
    throws and returns, where its body is."""
    return builder.record(
        entry("frame_t", eval_type(builder)),
        *[entry(part, builder.module_builder.eval_value()) for part in DEPENDENCY_PARTS],
        entry("await", builder.module_builder.eval_value()),
        entry("call", builder.module_builder.eval_value()),
        entry("throws", bool_type(builder)),
        entry("returns", bool_type(builder)),
        entry("loc", target_mb.loc_type(builder)),
    )


def dependency_definitions(builder, statements):
    """`c_coro_dep{name, params, ty, body, sip}` (exported as `llvm.coro_dep`): a coroutine as dependencies, what a
    library module defines where an application's module defines a `coro_fn`. The body compiles at the definition
    into a builder of the dependency's identity (`sip` the module's SipHash cell, as `func_dep`), split as `coro_at`
    splits it; each of its five functions is a function dependency (`lfdep`) over its own cell holding that unit,
    named `<symbol>.<part>` (the symbol the identity's, `sym_of`), so a module using any of them (a spawn, an
    await, a frame allocation) links that unit and, through its needs, the frame type. The result is `coro_fn`'s
    record (`co_result_t`); the body's compile errors are the module's (`fn_module_throws`)."""
    llvm_ir._function_definition(
        builder,
        statements,
        "c_coro_dep",
        builder.record(
            entry("name", string_type(builder)),
            entry("params", builder.list_type(string_type(builder))),
            entry("ty", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
            entry("sip", object_type(builder, "lcell")),
            entry("fails", object_type(builder, "lfails")),
        ),
        coroutine_result_type(builder),
    )
    target_mb.function_module_throws(builder, "c_coro_dep")

    def part_symbol(part):
        return builder.concatenate(builder.use("sym"), builder.string("." + part))

    def part_name(part):
        return builder.concatenate(argument(builder, "name"), builder.string("." + part))

    def dependency_of(part, parameters):
        """Statements binding `d_<part>` to the dependency type over the unit `<sym>.<part>` and `v_<part>` to its
        value."""
        identity_name = "cid_" + part
        cell_name = "cell_" + part
        return [
            builder.let(identity_name, target_mb.fresh_unique(builder)),
            builder.let(cell_name, target_mb.cell_new(builder, "lcell", builder.use(identity_name), part_name(part))),
            builder.foreach(
                builder.use("fs"),
                "u_" + part,
                builder.if_else(
                    builder.equal(
                        builder.call_method(builder.use("u_" + part), "sym", builder.tuple()), part_symbol(part)
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use(cell_name),
                            "set_unit",
                            target_mb.object_value(builder, "lfunc", builder.use("u_" + part)),
                        ),
                        builder.sequence(),
                    ),
                    builder.sequence(),
                ),
            ),
            builder.let(
                "d_" + part,
                construct(
                    builder,
                    "lfdep",
                    entry("id", builder.use(identity_name)),
                    entry("name", part_name(part)),
                    entry("sym", part_symbol(part)),
                    entry("params", parameters),
                    entry("ty", builder.field(builder.use("r"), part + "_t")),
                    entry("strict", builder.boolean(False)),
                    entry("cell", builder.use(cell_name)),
                    entry("sip", argument(builder, "sip")),
                    entry("fails", argument(builder, "fails")),
                ),
            ),
            builder.let("v_" + part, lower_wrapper(builder, builder.use("d_" + part))),
        ]

    function_implementation(
        builder,
        statements,
        "c_coro_dep",
        body(
            builder,
            builder.let("fid", target_mb.fresh_unique(builder)),
            *llvm_ir._llvm_module_new_statements(builder, builder.use("fid"), argument(builder, "sip")),
            builder.let("sym", target_mb.symbol_of(builder, argument(builder, "name"), builder.use("fid"))),
            builder.let(
                "r",
                module_must(
                    builder,
                    builder.call_method(
                        builder.use("m"),
                        "coro_at",
                        builder.record(
                            entry("sym", builder.use("sym")),
                            *[entry(f, argument(builder, f)) for f in ["name", "params", "ty", "body"]],
                        ),
                    ),
                ),
            ),
            builder.let("fs", builder.call_method(builder.use("m"), "funcs", builder.tuple())),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("fs"), "len"), builder.int_of(len(DEPENDENCY_PARTS)))
                ),
                builder.module_builder.panic(builder.string("c_coro_dep: a coroutine's builder holds its five units")),
            ),
            builder.let("fr_params", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.let("init_params", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.foreach(
                argument(builder, "params"), "pn", push(builder, builder.use("init_params"), builder.use("pn"))
            ),
            *dependency_of("init", builder.use("init_params")),
            *dependency_of("resume", builder.use("fr_params")),
            *dependency_of("destroy", builder.use("fr_params")),
            *dependency_of("result", builder.use("fr_params")),
            *dependency_of("new", argument(builder, "params")),
            builder.return_(
                builder.record(
                    entry("frame_t", builder.field(builder.use("r"), "frame_t")),
                    *[
                        (
                            entry(
                                part,
                                lower_wrapper(
                                    builder, construct(builder, "lco_in_t", entry("fn", builder.use("d_" + part)))
                                ),
                            )
                            if part in CHECKED_PARTS
                            else entry(part, builder.use("v_" + part))
                        )
                        for part in DEPENDENCY_PARTS
                    ],
                    entry(
                        "await",
                        lower_wrapper(
                            builder,
                            construct(
                                builder,
                                "lawait_t",
                                entry("resume", builder.use("d_resume")),
                                entry("result", builder.use("d_result")),
                            ),
                        ),
                    ),
                    entry(
                        "call",
                        lower_wrapper(
                            builder,
                            construct(
                                builder,
                                "lcall_t",
                                entry("new", builder.use("d_new")),
                                entry("resume", builder.use("d_resume")),
                                entry("result", builder.use("d_result")),
                                entry("destroy", builder.use("d_destroy")),
                            ),
                        ),
                    ),
                    entry("throws", builder.field(builder.use("r"), "throws")),
                    entry("returns", builder.field(builder.use("r"), "returns")),
                    entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                )
            ),
        ),
    )


def outer_stage_definitions(builder, statements, exported, module_type):
    """`llvm.suspend` and `llvm.coro_fn{mod, name, params, ty, body}` → `{frame_t, init, resume, destroy, result,
    await, new, throws, returns, loc}` (see the module docstring); `await` is the `await_t` value other coroutine
    bodies await this one with; `throws` and `returns` say whether its type throws and has a result, `loc` is where
    its body is (what a library checking a coroutine it takes reports errors at)."""
    exported.append("suspend")
    statements.append(
        builder.let("suspend", lower_wrapper(builder, lowered_type_instance(builder, "lsuspend_t", builder.tuple())))
    )
    target_mb.function_definition(
        builder,
        statements,
        "llvm",
        "coro_fn",
        builder.record(
            entry("mod", module_type),
            entry("name", string_type(builder)),
            entry("params", builder.list_type(string_type(builder))),
            entry("ty", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
        ),
        coroutine_result_type(builder),
    )
    function_module_throws(builder, "coro_fn")
    exported.append("coro_fn")
    llvm_module = builder.use("m")

    def global_type(reference, base):
        """Host expression: the global type naming the constant symbol `ref` of `base`."""
        return builder.module_builder.as_(
            builder.call(
                builder.field(builder.lower_use("k"), "lt_global_new"),
                builder.record(entry("ref", reference), entry("base", base), entry("mem", builder.boolean(False))),
            ),
            eval_type(builder),
        )

    def coroutine_in(function_name):
        """Host expression: the checked `new`/`init` over the global `fn` (`lco_in_t`)."""
        return lower_wrapper(
            builder,
            builder.call(
                builder.field(builder.lower_use("k"), "lco_in_t_new"),
                builder.record(entry("fn", builder.use(function_name))),
            ),
        )

    function_implementation(
        builder,
        statements,
        "coro_fn",
        body(
            builder,
            builder.let("m", builder.call_method(argument(builder, "mod"), "m", builder.tuple())),
            # the coroutine's functions compile into a builder of their own; the units join the module's
            builder.let("cid", builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())),
            builder.let("b", builder.call_method(llvm_module, "child", builder.use("cid"))),
            builder.let(
                "r",
                module_must(
                    builder,
                    builder.call_method(
                        builder.use("b"),
                        "coro_at",
                        builder.record(
                            entry("sym", builder.call_method(builder.use("b"), "mint", argument(builder, "name"))),
                            *[entry(f, argument(builder, f)) for f in ["name", "params", "ty", "body"]],
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("b"), "funcs", builder.tuple()),
                "u0",
                builder.push(builder.call_method(llvm_module, "funcs", builder.tuple()), builder.use("u0")),
            ),
            builder.let(
                "init_g",
                global_type(builder.field(builder.use("r"), "init"), builder.field(builder.use("r"), "init_t")),
            ),
            builder.let(
                "resume_g",
                global_type(builder.field(builder.use("r"), "resume"), builder.field(builder.use("r"), "resume_t")),
            ),
            builder.let(
                "destroy_g",
                global_type(builder.field(builder.use("r"), "destroy"), builder.field(builder.use("r"), "destroy_t")),
            ),
            builder.let(
                "result_g",
                global_type(builder.field(builder.use("r"), "result"), builder.field(builder.use("r"), "result_t")),
            ),
            builder.let(
                "new_g", global_type(builder.field(builder.use("r"), "new"), builder.field(builder.use("r"), "new_t"))
            ),
            builder.return_(
                builder.record(
                    entry("frame_t", builder.field(builder.use("r"), "frame_t")),
                    entry("init", coroutine_in("init_g")),
                    entry("resume", builder.call(builder.module_builder.eval_lower_empty(), builder.use("resume_g"))),
                    entry("destroy", builder.call(builder.module_builder.eval_lower_empty(), builder.use("destroy_g"))),
                    entry("result", builder.call(builder.module_builder.eval_lower_empty(), builder.use("result_g"))),
                    entry("new", coroutine_in("new_g")),
                    entry("throws", builder.field(builder.use("r"), "throws")),
                    entry("returns", builder.field(builder.use("r"), "returns")),
                    entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                    entry(
                        "await",
                        lower_wrapper(
                            builder,
                            builder.call(
                                builder.field(builder.lower_use("k"), "lawait_t_new"),
                                builder.record(
                                    entry("resume", builder.use("resume_g")), entry("result", builder.use("result_g"))
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "call",
                        lower_wrapper(
                            builder,
                            builder.call(
                                builder.field(builder.lower_use("k"), "lcall_t_new"),
                                builder.record(
                                    entry("new", builder.use("new_g")),
                                    entry("resume", builder.use("resume_g")),
                                    entry("result", builder.use("result_g")),
                                    entry("destroy", builder.use("destroy_g")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
