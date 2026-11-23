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
from . import llvm_ir as li

# The const functions `type_defs` defines (`<name>_b`), exported by the module.
CONST_FNS = ["await_fn"]

FRAME = "%fr"
# `new`'s own frame (its one alloca).
NEW_FRAME = "%fnew"


def int_t_(builder):
    return builder.module_builder.types_int()


STATE_DONE = "-1"
STATE_GONE = "-2"


def _lval_t(builder):
    return lowered_object_type(builder, "lval")


def _opt_lval_t(builder):
    """The type `option(lval)` at the definition level (the type object, not lowered)."""
    return builder.call(builder.module_builder.types_option(), object_type(builder, "lval"))


def _refs_of(builder, lv, out):
    """Statement: the register `lv` names (its ssa name, or the pointer it lives at) pushed onto `out`."""
    return builder.match_of(
        builder.call_method(lv, "source", builder.tuple()),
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


def _opt_refs_of(builder, lv_opt, out, var):
    return builder.match_of(
        lv_opt, var, None, entry("some", _refs_of(builder, builder.use(var), out)), entry("none", builder.sequence())
    )


def h_defs(builder, x):
    """The split's readers of one instruction: `h_coro_mems` (the names it loads from or stores to), `h_coro_escapes`
    (the names it reads any other way: a slot among them has its address taken), `h_coro_uses` (both), `h_coro_def`
    (the typed register it defines, as the instruction carries it) and `h_coro_subst` (the instruction with its
    operand registers renamed through a map)."""
    inst_t = object_type(builder, "linst")
    names_t = builder.list_type(string_type(builder))
    li._fn_def(builder, x, "h_coro_mems", inst_t, names_t)
    li._fn_def(builder, x, "h_coro_escapes", inst_t, names_t)
    li._fn_def(builder, x, "h_coro_uses", inst_t, names_t)
    li._fn_def(builder, x, "h_coro_def", inst_t, _opt_lval_t(builder))
    li._fn_def(
        builder,
        x,
        "h_coro_subst",
        builder.record(
            entry("inst", inst_t), entry("map", builder.map_type(string_type(builder), string_type(builder)))
        ),
        inst_t,
    )
    out = builder.use("out")

    def refs(lv):
        return _refs_of(builder, lv, out)

    function_implementation(
        builder,
        x,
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
        x,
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
                entry("condbr", refs(parameter_field(builder, "cond"))),
                entry("switch", refs(parameter_field(builder, "val"))),
                entry(
                    "binop", builder.sequence(refs(parameter_field(builder, "a")), refs(parameter_field(builder, "b")))
                ),
                entry(
                    "cmp", builder.sequence(refs(parameter_field(builder, "a")), refs(parameter_field(builder, "b")))
                ),
                entry("unop", refs(parameter_field(builder, "a"))),
                entry("conv", refs(parameter_field(builder, "a"))),
                entry("load", builder.sequence()),
                entry("store", refs(parameter_field(builder, "val"))),
                entry(
                    "gep",
                    builder.sequence(
                        push(builder, out, parameter_field(builder, "ptr")),
                        builder.foreach(parameter_field(builder, "idx"), "ix", refs(builder.use("ix"))),
                    ),
                ),
                entry(
                    "insv",
                    builder.sequence(
                        _opt_refs_of(builder, parameter_field(builder, "agg"), out, "ag"),
                        refs(parameter_field(builder, "val")),
                    ),
                ),
                entry("extv", refs(parameter_field(builder, "agg"))),
                entry(
                    "call",
                    builder.sequence(
                        refs(parameter_field(builder, "fn")),
                        builder.foreach(parameter_field(builder, "args"), "ca", refs(builder.use("ca"))),
                    ),
                ),
                entry("fpc", builder.foreach(parameter_field(builder, "args"), "fa", refs(builder.use("fa")))),
                entry("asm", builder.foreach(parameter_field(builder, "args"), "aa", refs(builder.use("aa")))),
                entry("ret", _opt_refs_of(builder, parameter_field(builder, "val"), out, "rv")),
                entry("trap", builder.sequence()),
                entry("meta", builder.sequence()),
                entry("suspend", builder.sequence()),
                entry("throw", refs(parameter_field(builder, "exc"))),
                entry(
                    "excheck",
                    builder.sequence(refs(parameter_field(builder, "flag")), refs(parameter_field(builder, "exc"))),
                ),
            ),
            builder.return_(out),
        ),
    )
    function_implementation(
        builder,
        x,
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
    none = builder.option_none(_lval_t(builder))
    some = builder.option_some(_lval_t(builder), parameter_field(builder, "res"))
    function_implementation(
        builder,
        x,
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
    m = argument(builder, "map")

    def sub_ref(r):
        return builder.if_else(builder.call_method(m, "has", r), builder.call_method(m, "get", r), r)

    def sub_lv(lv):
        return construct(
            builder,
            "lval",
            entry("ty", li._lv_ty(builder, lv)),
            entry(
                "source",
                builder.match_of(
                    builder.call_method(lv, "source", builder.tuple()),
                    "s",
                    None,
                    entry("ssa", builder.call(builder.lower_use("ls_ssa"), sub_ref(builder.use("s")))),
                    entry("mem", builder.call(builder.lower_use("ls_mem"), sub_ref(builder.use("s")))),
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

    def sub_opt(lv_opt, var):
        return builder.match_of(
            lv_opt,
            var,
            None,
            entry("some", builder.option_some(_lval_t(builder), sub_lv(builder.use(var)))),
            entry("none", builder.option_none(_lval_t(builder))),
        )

    def rebuilt(tag, *fields):
        return li._inst_at(
            builder, builder.call_method(argument(builder, "inst"), "loc", builder.tuple()), tag, *fields
        )

    function_implementation(
        builder,
        x,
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
                            entry("cond", sub_lv(parameter_field(builder, "cond"))),
                            entry("t", parameter_field(builder, "t")),
                            entry("f", parameter_field(builder, "f")),
                        ),
                    ),
                    entry(
                        "switch",
                        rebuilt(
                            "switch",
                            entry("val", sub_lv(parameter_field(builder, "val"))),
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
                            entry("a", sub_lv(parameter_field(builder, "a"))),
                            entry("b", sub_lv(parameter_field(builder, "b"))),
                        ),
                    ),
                    entry(
                        "cmp",
                        rebuilt(
                            "cmp",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", sub_lv(parameter_field(builder, "a"))),
                            entry("b", sub_lv(parameter_field(builder, "b"))),
                        ),
                    ),
                    entry(
                        "unop",
                        rebuilt(
                            "unop",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", sub_lv(parameter_field(builder, "a"))),
                        ),
                    ),
                    entry(
                        "conv",
                        rebuilt(
                            "conv",
                            entry("res", parameter_field(builder, "res")),
                            entry("op", parameter_field(builder, "op")),
                            entry("a", sub_lv(parameter_field(builder, "a"))),
                            entry("to", parameter_field(builder, "to")),
                        ),
                    ),
                    entry(
                        "load",
                        rebuilt(
                            "load",
                            entry("res", parameter_field(builder, "res")),
                            entry("ptr", sub_ref(parameter_field(builder, "ptr"))),
                        ),
                    ),
                    entry(
                        "store",
                        rebuilt(
                            "store",
                            entry("val", sub_lv(parameter_field(builder, "val"))),
                            entry("ptr", sub_ref(parameter_field(builder, "ptr"))),
                        ),
                    ),
                    entry(
                        "gep",
                        rebuilt(
                            "gep",
                            entry("res", parameter_field(builder, "res")),
                            entry("base", parameter_field(builder, "base")),
                            entry("ptr", sub_ref(parameter_field(builder, "ptr"))),
                            entry(
                                "idx",
                                mapped(builder, "gi", _lval_t(builder), parameter_field(builder, "idx"), "ix", sub_lv),
                            ),
                        ),
                    ),
                    entry(
                        "insv",
                        rebuilt(
                            "insv",
                            entry("res", parameter_field(builder, "res")),
                            entry("ty", parameter_field(builder, "ty")),
                            entry("agg", sub_opt(parameter_field(builder, "agg"), "ag")),
                            entry("val", sub_lv(parameter_field(builder, "val"))),
                            entry("idx", parameter_field(builder, "idx")),
                        ),
                    ),
                    entry(
                        "extv",
                        rebuilt(
                            "extv",
                            entry("res", parameter_field(builder, "res")),
                            entry("agg", sub_lv(parameter_field(builder, "agg"))),
                            entry("idx", parameter_field(builder, "idx")),
                        ),
                    ),
                    entry(
                        "call",
                        rebuilt(
                            "call",
                            entry("res", parameter_field(builder, "res")),
                            entry("fn", sub_lv(parameter_field(builder, "fn"))),
                            entry(
                                "args",
                                mapped(builder, "ca", _lval_t(builder), parameter_field(builder, "args"), "cx", sub_lv),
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
                                mapped(builder, "fa", _lval_t(builder), parameter_field(builder, "args"), "fx", sub_lv),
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
                                mapped(builder, "aa", _lval_t(builder), parameter_field(builder, "args"), "ax", sub_lv),
                            ),
                            entry("indirect", parameter_field(builder, "indirect")),
                        ),
                    ),
                    entry("ret", rebuilt("ret", entry("val", sub_opt(parameter_field(builder, "val"), "rv")))),
                    entry("trap", argument(builder, "inst")),
                    entry("meta", argument(builder, "inst")),
                    entry("suspend", argument(builder, "inst")),
                    entry("throw", rebuilt("throw", entry("exc", sub_lv(parameter_field(builder, "exc"))))),
                    entry(
                        "excheck",
                        rebuilt(
                            "excheck",
                            entry("flag", sub_lv(parameter_field(builder, "flag"))),
                            entry("exc", sub_lv(parameter_field(builder, "exc"))),
                        ),
                    ),
                )
            ),
        ),
    )


def suspend_inst(builder, loc_, n):
    return construct(
        builder,
        "linst",
        entry("k", builder.call(builder.lower_use("li_suspend"), builder.record(entry("n", n)))),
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


def callee_fn_t(builder, callee):
    """Host expression: the function type of the callable type `callee`, a declared function (a global naming its
    symbol) or a function dependency."""
    return builder.if_else(
        has_aspect(builder, xx(builder), callee, "lfdep_m"),
        aspect_call(builder, xx(builder), callee, "lfdep_m", "ty"),
        aspect_call(builder, xx(builder), callee, "lgtype_m", "base"),
    )


def type_defs(builder, x):
    """`lsuspend_t` (its call takes the drop glue of the scope there, numbers the suspension and is the `suspend`
    instruction, no value), `lsuspend_in_t{destroy}` (the suspension of an await in place: its call on the awaited
    frame's pointer is a suspension whose glue destroys that frame first) and `lawait_t{resume, result}` (over the two
    function types naming a coroutine's `resume` and `result` symbols, equal to another `await` over the same two:
    its call on a frame pointer resumes that frame until it completes, suspending after each step, then yields its
    result; it throws what `resume` throws)."""

    def gv(name):
        return graft(builder, code_value_of(builder, code_none(builder, loc(builder)), builder.use(name)))

    def suspension(pre, glue):
        """Host statements of a suspension's call: the instructions `pre` (a host list) then the `suspend`
        instruction, numbered, with `glue` (a code) its drop glue."""
        return [
            builder.let("mod", li._xmod(builder)),
            builder.let("n", builder.call_method(builder.use("mod"), "fresh_n", builder.tuple())),
            builder.call_method(
                builder.call_method(builder.use("mod"), "suspends", builder.tuple()),
                "put",
                builder.tuple(to_string(builder, builder.use("n")), glue),
            ),
            push(builder, pre, suspend_inst(builder, loc(builder), builder.use("n"))),
            builder.return_(ok_code_value(builder, code_value_no_value(builder, li._code_of(builder, pre)))),
        ]

    callable_type(
        builder,
        x,
        "lsuspend_t",
        builder.string("suspend"),
        [],
        None,
        "lebinding",
        [
            builder.let("out", li._insts_new(builder)),
            *suspension(
                builder.use("out"), unwrap_code_value_method(builder, glue_of(builder, xx(builder), loc(builder)))
            ),
        ],
    )
    # The awaited frame is destroyed before the awaiter's bindings drop: it may borrow them (a `call` lends its
    # arguments for the await).
    callable_type(
        builder,
        x,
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
                        builder.stage(builder.call(gv("destroy_v"), graft(builder, builder.use("fr_v")))),
                    ),
                ),
            ),
            builder.let("gout", li._insts_new(builder)),
            append_code(builder, builder.use("gout"), code_value_code(builder, builder.use("dcall"))),
            append_code(
                builder,
                builder.use("gout"),
                unwrap_code_value_method(builder, glue_of(builder, xx(builder), loc(builder))),
            ),
            builder.let("out", li._insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            *suspension(builder.use("out"), li._code_of(builder, builder.use("gout"))),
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

    def values_i(name):
        return builder.lower(builder.field(builder.use("values"), name))

    def throws_of(resume):
        return lowered_interface_call_no_argument(
            builder, "lfn", "throws", aspect_of(builder, xx(builder), callee_fn_t(builder, resume), "lfn")
        )

    def await_loop(frame, suspend_arg):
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
                                        builder.call(gv("resume_v"), builder.use("fr")),
                                        builder.module_builder.return_label("aw"),
                                    ),
                                    builder.call(gv("suspend_v"), suspend_arg),
                                )
                            ),
                        ),
                        builder.return_(builder.call(gv("result_v"), builder.use("fr"))),
                    )
                ),
            )
        )

    def await_vals(suspend):
        """Host statements binding `resume_v`, `result_v` and `suspend_v` (the empty value of the suspension type
        `suspend`, a host expression)."""
        return [
            builder.let("resume_v", empty(inner_field(builder, "resume"))),
            builder.let("result_v", empty(inner_field(builder, "result"))),
            builder.let("suspend_v", empty(builder.module_builder.as_(suspend, eval_type(builder)))),
        ]

    callable_type(
        builder,
        x,
        "lawait_t",
        builder.string("await"),
        [("resume", eval_type(builder)), ("result", eval_type(builder))],
        same_await,
        "lebinding",
        [
            *await_vals(construct_with(builder, "lsuspend_t", builder.tuple())),
            await_loop(argument(builder, "argument"), builder.tuple()),
        ],
        exception_type=throws_of(inner_field(builder, "resume")),
    )
    # `lawait_in_t{resume, result, destroy}`: the same await of a frame given as its place (a binding of the frame by
    # value, in memory), what a coroutine's `call` awaits the frame it makes with. The frame is the awaiter's: its
    # suspensions (`lsuspend_in_t`) destroy it with the awaiter, which a destroy of the awaiter reaches there.
    callable_type(
        builder,
        x,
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
            builder.let("lv", li._lval_of(builder, argument(builder, "argument"))),
            builder.if_only(
                builder.not_(li._lv_is_mem(builder, builder.use("lv"))),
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
                        aspect_of(builder, xx(builder), callee_fn_t(builder, inner_field(builder, "resume")), "lfn"),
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
                    li._lval_new(builder, builder.use("fp_t"), li._lv_mem(builder, builder.use("lv"))),
                ),
            ),
            *await_vals(construct(builder, "lsuspend_in_t", entry("destroy", inner_field(builder, "destroy")))),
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
        x,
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
                                    "__cf", builder.call(gv("new_v"), graft(builder, argument(builder, "argument")))
                                ),
                                builder.module_builder.return_to(
                                    "__cw", builder.call(gv("here_v"), builder.use("__cf"))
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
        x,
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
                    aspect_of(builder, xx(builder), callee_fn_t(builder, inner_field(builder, "fn")), "lfn"),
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
                                    values_i("under_i"),
                                ),
                            ),
                        ),
                        builder.if_else(
                            target_mb.has_aspect_type(
                                builder,
                                xx(builder),
                                code_value_value_type(builder, builder.use("ec")),
                                values_i("escape_i"),
                            ),
                            builder.match_eresult(
                                interface_call(
                                    builder,
                                    values_i("escape_i"),
                                    "escape",
                                    target_mb.aspect_of_type(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("ec")),
                                        values_i("escape_i"),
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
                                        values_i("under_i"),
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
                    builder.stage(builder.call(gv("fn_v"), graft(builder, argument(builder, "argument")))),
                )
            ),
        ],
    )

    await_fn_def(builder, x)


def await_fn_def(builder, x):
    """`llvm.await_fn{resume, result}`: the `await` of any pair of functions (declared functions or function
    dependencies) over one pointer, `resume(ptr) -> i1`
    (true once complete) and `result(ptr) -> T` (read once complete), what a coroutine's `await` is over its own
    two: anything driven by polling (an executor's pending operation) is awaited like a coroutine frame. The
    functions' code (a dependency's) comes along with the value."""
    name = "llvm.await_fn"

    def field_cv(bind, key):
        return [
            builder.let(
                bind,
                unwrap_code_value_method(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string(key))
                ),
            ),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use(bind))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": " + key + " has no value")),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        has_aspect(builder, xx(builder), code_value_value_type(builder, builder.use(bind)), "lfdep_m"),
                        and_bool(
                            builder,
                            has_aspect(
                                builder, xx(builder), code_value_value_type(builder, builder.use(bind)), "lgtype_m"
                            ),
                            has_aspect(
                                builder,
                                xx(builder),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, builder.use(bind)),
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
        x,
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
            *field_cv("resume_cv", "resume"),
            *field_cv("result_cv", "result"),
            builder.let("out", li._insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("resume_cv"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result_cv"))),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        li._code_of(builder, builder.use("out")),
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


def result_t(builder):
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


def fn_t(builder, params, ret, throws):
    return construct(
        builder,
        "lt_fn",
        entry("params", params),
        entry("ret", ret),
        entry("varargs", builder.boolean(False)),
        entry("throws", throws),
    )


def split_tail(builder, rt):
    """`coro_at`'s end (after the body compile: `out` its instructions, `pre` the parameter stores, `sig` the
    parameter signature, `sstart` the first slot index, `glue0` the start's drop glue, `throws` the coroutine's
    exception type, `suspends` the drop glue by suspension): the frame type, the functions defined."""
    loc_ = builder.use("loc")
    i32 = builder.use("i32")
    i1 = builder.use("i1")
    m = outer(builder)
    lval_t = _lval_t(builder)
    int_box = builder.module_builder.types_int_box()

    def lvi32(s):
        return li._lval_new(builder, i32, s)

    def lvi1(s):
        return li._lval_new(builder, i1, s)

    def gep(res, idx, pointee):
        """The address of the frame field `idx` (of type `pointee`) as the register `res`."""
        return li._inst(
            builder,
            loc_,
            "gep",
            entry("res", li._lval_new(builder, construct(builder, "lt_ptr", entry("pointee", pointee)), res)),
            entry("base", builder.use("frame_t")),
            entry("ptr", builder.string(FRAME)),
            entry("idx", builder.list_new(lval_t, lvi32(builder.string("0")), lvi32(idx))),
        )

    def store(val, ptr):
        return li._store_inst(builder, loc_, val, ptr)

    def load(res, ty_, ptr):
        return li._load_inst(builder, loc_, res, ty_, ptr)

    def ret_i(val_opt):
        return li._inst(builder, loc_, "ret", entry("val", val_opt))

    def ret_void():
        return ret_i(builder.option_none(lval_t))

    def ret_bool(s):
        return ret_i(builder.option_some(lval_t, lvi1(builder.string(s))))

    def cmp_eq(res, a_, b_):
        return li._inst(
            builder,
            loc_,
            "cmp",
            entry("res", lvi1(res)),
            entry("op", builder.string("icmp eq")),
            entry("a", a_),
            entry("b", b_),
        )

    def condbr(c, t_, f_):
        return li._inst_bare(builder, "condbr", entry("cond", c), entry("t", t_), entry("f", f_))

    def case(n, label_):
        return builder.record(entry("n", n), entry("label", label_))

    def switch(val, default, cases):
        return li._inst_bare(builder, "switch", entry("val", val), entry("default", default), entry("cases", cases))

    def label(name):
        return li._label_inst(builder, name)

    def trap():
        return construct(
            builder,
            "linst",
            entry("k", builder.call(builder.lower_use("li_trap"), builder.tuple())),
            entry("loc", builder.option_some(target_mb.loc_type(builder), loc_)),
        )

    def uses(i):
        return host_call(builder, "h_coro_uses", i)

    def mems(i):
        return host_call(builder, "h_coro_mems", i)

    def escapes(i):
        return host_call(builder, "h_coro_escapes", i)

    def def_of(i):
        return host_call(builder, "h_coro_def", i)

    def subst(i, mp):
        return host_call_record(builder, "h_coro_subst", entry("inst", i), entry("map", mp))

    def field(k, ty_):
        return construct(
            builder,
            "lfield",
            entry("key", builder.module_builder.as_(k, builder.module_builder.types_constkey())),
            entry("ty", ty_),
        )

    def kind(inst):
        return builder.call_method(inst, "k", builder.tuple())

    def mget_int(mp, k):
        return builder.module_builder.as_(builder.call_method(mp, "get", k), builder.module_builder.types_int())

    def mput(mp, k, v):
        return builder.call_method(mp, "put", builder.tuple(k, v))

    def mhas(mp, k):
        return builder.call_method(mp, "has", k)

    def mget(mp, k):
        return builder.call_method(mp, "get", k)

    def mark(mp, k):
        return mput(mp, k, builder.int_of(0))

    def cnt(name):
        return builder.field(builder.use(name), "v")

    def lget(lst, i):
        return builder.call_method(lst, "get", i)

    def llen(lst):
        return builder.field(lst, "len")

    def fresh():
        return li._fresh(builder, m)

    def fresh_label():
        return li._fresh_label(builder, m)

    def sus_n(q):
        """The state number of the `suspend` instruction matched as `q`."""
        return to_string(builder, builder.field(builder.use(q), "n"))

    def glue_insts(n_str):
        return host_call(builder, "h_insts", mget(builder.use("suspends"), n_str))

    def for_range(label_, i_name, n_expr, *stmts):
        """Statements: `stmts` for `i_name` (a counter) from 0 below `n_expr`."""
        return [
            count_let(builder, i_name),
            builder.module_builder.labeled(
                label_,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(cnt(i_name), n_expr),
                            builder.module_builder.return_label(label_),
                        ),
                        *stmts,
                        builder.increment(cnt(i_name)),
                    )
                ),
            ),
        ]

    def blk_key(b):
        return to_string(builder, b)

    def push_blk(lst_name, name, b):
        """Statement: the block `b` appended to the list of `name` in the map `lst_name` (made on first use)."""
        return builder.sequence(
            builder.if_only(
                builder.not_(mhas(builder.use(lst_name), name)),
                mput(builder.use(lst_name), name, builder.list_new(int_t_(builder))),
            ),
            push(builder, mget(builder.use(lst_name), name), b),
        )

    def edge(from_b, to_lbl):
        return builder.sequence(push(builder, builder.use("efrom"), from_b), push(builder, builder.use("eto"), to_lbl))

    def define(name, ret, sig, insts, allocas):
        return builder.call_method(
            m,
            "define_fn",
            builder.record(
                entry("name", name),
                entry("ret", ret),
                entry("sig", sig),
                entry("insts", insts),
                entry("allocas", allocas),
                entry("loc", loc_),
                entry("public", builder.boolean(False)),
                entry("attrs", builder.string_constant("")),
            ),
        )

    def prologue(rout, sfx):
        """Statements: onto `rout`, the frame field addresses (a slot's under its own name, so the body and the
        glue stand; `stp<sfx>` the state's, `rsp<sfx>` the result's, `stv<sfx>` the state loaded, `fp<sfx>` a
        field's address by name)."""
        fp, stp, rsp, stv = "fp" + sfx, "stp" + sfx, "rsp" + sfx, "stv" + sfx
        return [
            builder.let(fp, builder.map_new(string_type(builder), string_type(builder))),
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
                        mhas(builder.use("def_ty"), builder.use("fk")),
                        builder.sequence(
                            builder.let("g", fresh()),
                            push(
                                builder,
                                rout,
                                gep(builder.use("g"), builder.use("fv"), mget(builder.use("fty"), builder.use("fk"))),
                            ),
                            mput(builder.use(fp), builder.use("fk"), builder.use("g")),
                        ),
                        builder.sequence(
                            push(
                                builder,
                                rout,
                                gep(builder.use("fk"), builder.use("fv"), mget(builder.use("fty"), builder.use("fk"))),
                            ),
                            mput(builder.use(fp), builder.use("fk"), builder.use("fk")),
                        ),
                    ),
                ),
            ),
            builder.let(stp, fresh()),
            push(builder, rout, gep(builder.use(stp), builder.string("0"), i32)),
            builder.let(
                rsp,
                builder.if_else(
                    builder.use("is_void"),
                    builder.option_none(string_type(builder)),
                    builder.option_some(string_type(builder), fresh()),
                ),
            ),
            builder.if_only(
                builder.field(builder.use(rsp), "is_some"),
                push(
                    builder,
                    rout,
                    gep(builder.field(builder.use(rsp), "value"), to_string(builder, cnt("ridx")), builder.use("fret")),
                ),
            ),
            builder.let(stv, fresh()),
            push(builder, rout, load(builder.use(stv), i32, builder.use(stp))),
        ]

    def param_places(rout, sfx):
        """Statements: onto `rout`, the registers the parameter stores (`pre`) define: the places of an aggregate
        parameter's parts, addresses over its slot (which the prologue gives under its own name), that the body and
        the glue use; `init` alone holds the stores."""
        return [
            builder.foreach(
                builder.use("pre"),
                "pp" + sfx,
                builder.if_only(
                    builder.field(def_of(builder.use("pp" + sfx)), "is_some"),
                    push(builder, rout, builder.use("pp" + sfx)),
                ),
            )
        ]

    def dispatch(rout, stv, lfinished, lstart, labels, ltrap, sfx):
        """Statements: onto `rout`, the switch on the state `stv`: -1 and -2 to `lfinished`, 0 to `lstart`, each
        suspension's number to its label in `labels`, anything else to `ltrap`."""
        cases = "cases" + sfx
        return [
            builder.let(
                cases,
                builder.list_new(
                    builder.record(entry("n", string_type(builder)), entry("label", string_type(builder)))
                ),
            ),
            push(builder, builder.use(cases), case(builder.string(STATE_DONE), lfinished)),
            push(builder, builder.use(cases), case(builder.string(STATE_GONE), lfinished)),
            push(builder, builder.use(cases), case(builder.string("0"), lstart)),
            builder.foreach(
                builder.use("sus"),
                "sn" + sfx,
                push(builder, builder.use(cases), case(builder.use("sn" + sfx), mget(labels, builder.use("sn" + sfx)))),
            ),
            push(builder, rout, switch(lvi32(builder.use(stv)), ltrap, builder.use(cases))),
            push(builder, rout, label(ltrap)),
            push(builder, rout, trap()),
        ]

    out = builder.use("out")
    return [
        builder.let("i32", li._int_ty(builder, "i32")),
        builder.let("i1", li._int_ty(builder, "i1")),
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
                    builder.module_builder.operator_ge(cnt("si"), cnt("sstart")),
                    builder.sequence(
                        builder.let("sn", builder.call_method(builder.use("s0"), "name", builder.tuple())),
                        push(builder, builder.use("slot_names"), builder.use("sn")),
                        mput(
                            builder.use("slot_ty"),
                            builder.use("sn"),
                            builder.call_method(builder.use("s0"), "ty", builder.tuple()),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(
                                builder.module_builder.operator_sub(cnt("si"), cnt("sstart")),
                                builder.field(argument(builder, "params"), "len"),
                            ),
                            push(builder, builder.use("pslots"), builder.use("sn")),
                        ),
                    ),
                ),
                builder.increment(cnt("si")),
            ),
        ),
        # One pass over the body: the block of each instruction (a label or a suspension opens one; `iblk`), the
        # control-flow edges (`efrom`/`eto` by label, `ffrom` a fall-through into the next block, `sfrom` a
        # suspension into the next block), the registers defined (typed, by block: `def_ty`/`def_blk`) and their
        # use blocks (`use_blks`), the slots' access blocks (`mem_blks`) and those whose address escapes
        # (`escaped`), and per suspension the registers (`glue_regs`) and slots (`glue_slots`) its glue reads.
        builder.let("def_ty", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("def_blk", builder.map_new(string_type(builder), int_box)),
        builder.let("use_blks", builder.map_new(string_type(builder), builder.list_type(int_t_(builder)))),
        builder.let("mem_blks", builder.map_new(string_type(builder), builder.list_type(int_t_(builder)))),
        builder.let("escaped", builder.map_new(string_type(builder), int_box)),
        builder.let("glue_regs", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
        builder.let("glue_slots", builder.map_new(string_type(builder), int_box)),
        builder.let("iblk", builder.list_new(int_t_(builder))),
        builder.let("lbl_blk", builder.map_new(string_type(builder), int_box)),
        builder.let("efrom", builder.list_new(int_t_(builder))),
        builder.let("eto", builder.list_new(string_type(builder))),
        builder.let("ffrom", builder.list_new(int_t_(builder))),
        builder.let("sfrom", builder.list_new(int_t_(builder))),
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
                                builder.equal(cnt("open"), builder.int_of(1)),
                                push(builder, builder.use("ffrom"), cnt("blk")),
                            ),
                            builder.increment(cnt("blk")),
                            mput(builder.use("lbl_blk"), builder.field(builder.use("q"), "name"), cnt("blk")),
                            builder.module_builder.set(cnt("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                push(builder, builder.use("iblk"), cnt("blk")),
                builder.foreach(
                    escapes(builder.use("i0")),
                    "u",
                    builder.if_else(
                        mhas(builder.use("def_blk"), builder.use("u")),
                        push_blk("use_blks", builder.use("u"), cnt("blk")),
                        builder.if_only(
                            mhas(builder.use("slot_ty"), builder.use("u")),
                            mark(builder.use("escaped"), builder.use("u")),
                        ),
                    ),
                ),
                builder.foreach(
                    mems(builder.use("i0")),
                    "mu",
                    builder.if_else(
                        mhas(builder.use("def_blk"), builder.use("mu")),
                        push_blk("use_blks", builder.use("mu"), cnt("blk")),
                        builder.if_only(
                            mhas(builder.use("slot_ty"), builder.use("mu")),
                            push_blk("mem_blks", builder.use("mu"), cnt("blk")),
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
                            edge(cnt("blk"), builder.field(builder.use("q"), "name")),
                            builder.module_builder.set(cnt("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "condbr",
                        builder.sequence(
                            edge(cnt("blk"), builder.field(builder.use("q"), "t")),
                            edge(cnt("blk"), builder.field(builder.use("q"), "f")),
                            builder.module_builder.set(cnt("open"), builder.int_of(0)),
                        ),
                    ),
                    entry(
                        "switch",
                        builder.sequence(
                            edge(cnt("blk"), builder.field(builder.use("q"), "default")),
                            builder.foreach(
                                builder.field(builder.use("q"), "cases"),
                                "sc",
                                edge(cnt("blk"), builder.field(builder.use("sc"), "label")),
                            ),
                            builder.module_builder.set(cnt("open"), builder.int_of(0)),
                        ),
                    ),
                    entry("ret", builder.module_builder.set(cnt("open"), builder.int_of(0))),
                    entry("throw", builder.module_builder.set(cnt("open"), builder.int_of(0))),
                    entry("trap", builder.module_builder.set(cnt("open"), builder.int_of(0))),
                    entry(
                        "suspend",
                        builder.sequence(
                            builder.let("n", sus_n("q")),
                            push(builder, builder.use("sus"), builder.use("n")),
                            mput(builder.use("glue_regs"), builder.use("n"), builder.list_new(string_type(builder))),
                            builder.let("glue_seen", builder.map_new(string_type(builder), int_box)),
                            builder.foreach(
                                glue_insts(builder.use("n")),
                                "gi",
                                builder.sequence(
                                    builder.foreach(
                                        uses(builder.use("gi")),
                                        "gu",
                                        builder.if_else(
                                            mhas(builder.use("def_blk"), builder.use("gu")),
                                            builder.if_only(
                                                builder.not_(mhas(builder.use("glue_seen"), builder.use("gu"))),
                                                builder.sequence(
                                                    mark(builder.use("glue_seen"), builder.use("gu")),
                                                    push(
                                                        builder,
                                                        mget(builder.use("glue_regs"), builder.use("n")),
                                                        builder.use("gu"),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                mhas(builder.use("slot_ty"), builder.use("gu")),
                                                mark(builder.use("glue_slots"), builder.use("gu")),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        escapes(builder.use("gi")),
                                        "ge",
                                        builder.if_only(
                                            mhas(builder.use("slot_ty"), builder.use("ge")),
                                            mark(builder.use("escaped"), builder.use("ge")),
                                        ),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("sfrom"), cnt("blk")),
                            builder.increment(cnt("blk")),
                            builder.module_builder.set(cnt("open"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.let("d0", def_of(builder.use("i0"))),
                builder.if_only(
                    builder.field(builder.use("d0"), "is_some"),
                    builder.sequence(
                        builder.let("dr", li._lv_ref(builder, builder.field(builder.use("d0"), "value"))),
                        mput(
                            builder.use("def_ty"),
                            builder.use("dr"),
                            li._lv_ty(builder, builder.field(builder.use("d0"), "value")),
                        ),
                        mput(builder.use("def_blk"), builder.use("dr"), cnt("blk")),
                    ),
                ),
            ),
        ),
        builder.let("nblk", builder.module_builder.operator_add(cnt("blk"), builder.int_of(1))),
        # The successors of each block (`succ`), and those through a suspension (`ssucc`).
        builder.let("succ", builder.map_new(string_type(builder), builder.list_type(int_t_(builder)))),
        builder.let("ssucc", builder.map_new(string_type(builder), builder.list_type(int_t_(builder)))),
        *for_range(
            "rb",
            "bi",
            builder.use("nblk"),
            mput(builder.use("succ"), blk_key(cnt("bi")), builder.list_new(int_t_(builder))),
            mput(builder.use("ssucc"), blk_key(cnt("bi")), builder.list_new(int_t_(builder))),
        ),
        *for_range(
            "re",
            "ei",
            llen(builder.use("efrom")),
            push(
                builder,
                mget(builder.use("succ"), blk_key(lget(builder.use("efrom"), cnt("ei")))),
                mget_int(builder.use("lbl_blk"), lget(builder.use("eto"), cnt("ei"))),
            ),
        ),
        builder.foreach(
            builder.use("ffrom"),
            "fb",
            push(
                builder,
                mget(builder.use("succ"), blk_key(builder.use("fb"))),
                builder.module_builder.operator_add(builder.use("fb"), builder.int_of(1)),
            ),
        ),
        builder.foreach(
            builder.use("sfrom"),
            "sb",
            push(
                builder,
                mget(builder.use("ssucc"), blk_key(builder.use("sb"))),
                builder.module_builder.operator_add(builder.use("sb"), builder.int_of(1)),
            ),
        ),
        # `sreach`: by block, the blocks reachable from it through at least one suspension (a search over
        # (block, suspended) states).
        builder.let("sreach", builder.map_new(string_type(builder), builder.map_type(string_type(builder), int_box))),
        *for_range(
            "rd",
            "di",
            builder.use("nblk"),
            builder.let("reach", builder.map_new(string_type(builder), int_box)),
            builder.let("vis", builder.map_new(string_type(builder), int_box)),
            builder.let("wb", builder.list_new(int_t_(builder))),
            builder.let("wf", builder.list_new(int_t_(builder))),
            builder.foreach(
                mget(builder.use("succ"), blk_key(cnt("di"))),
                "s1",
                builder.sequence(
                    push(builder, builder.use("wb"), builder.use("s1")),
                    push(builder, builder.use("wf"), builder.int_of(0)),
                ),
            ),
            builder.foreach(
                mget(builder.use("ssucc"), blk_key(cnt("di"))),
                "s2",
                builder.sequence(
                    push(builder, builder.use("wb"), builder.use("s2")),
                    push(builder, builder.use("wf"), builder.int_of(1)),
                ),
            ),
            *for_range(
                "rw",
                "wi",
                llen(builder.use("wb")),
                builder.let("b", lget(builder.use("wb"), cnt("wi"))),
                builder.let("f", lget(builder.use("wf"), cnt("wi"))),
                builder.let(
                    "vk",
                    builder.concatenate(
                        blk_key(builder.use("b")), builder.string(":"), to_string(builder, builder.use("f"))
                    ),
                ),
                builder.if_only(
                    builder.not_(mhas(builder.use("vis"), builder.use("vk"))),
                    builder.sequence(
                        mark(builder.use("vis"), builder.use("vk")),
                        builder.if_only(
                            builder.equal(builder.use("f"), builder.int_of(1)),
                            mark(builder.use("reach"), blk_key(builder.use("b"))),
                        ),
                        builder.foreach(
                            mget(builder.use("succ"), blk_key(builder.use("b"))),
                            "s3",
                            builder.sequence(
                                push(builder, builder.use("wb"), builder.use("s3")),
                                push(builder, builder.use("wf"), builder.use("f")),
                            ),
                        ),
                        builder.foreach(
                            mget(builder.use("ssucc"), blk_key(builder.use("b"))),
                            "s4",
                            builder.sequence(
                                push(builder, builder.use("wb"), builder.use("s4")),
                                push(builder, builder.use("wf"), builder.int_of(1)),
                            ),
                        ),
                    ),
                ),
            ),
            mput(builder.use("sreach"), blk_key(cnt("di")), builder.use("reach")),
        ),
        # The registers kept in the frame (`cross`): used in another block reachable from the definition's through
        # a suspension (a use in the definition's own block follows the definition on a straight line, whichever
        # way the block was entered), or read by drop glue.
        builder.let("cross", builder.map_new(string_type(builder), int_box)),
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
                builder.let("dreach", mget(builder.use("sreach"), blk_key(builder.use("db")))),
                builder.if_only(
                    mhas(builder.use("use_blks"), builder.use("dn")),
                    builder.foreach(
                        mget(builder.use("use_blks"), builder.use("dn")),
                        "ub",
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.not_(builder.equal(builder.use("ub"), builder.use("db"))),
                                mhas(builder.use("dreach"), blk_key(builder.use("ub"))),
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
                        mhas(builder.use("slot_ty"), builder.use("g0u")),
                        mark(builder.use("glue_slots"), builder.use("g0u")),
                    ),
                ),
                builder.foreach(
                    escapes(builder.use("g0")),
                    "g0e",
                    builder.if_only(
                        mhas(builder.use("slot_ty"), builder.use("g0e")),
                        mark(builder.use("escaped"), builder.use("g0e")),
                    ),
                ),
            ),
        ),
        # The slots kept in the frame (`fslots`): the parameters', those accessed in a block reachable from another
        # access's through a suspension, those whose address escapes, those the glue (any state's) reads.
        builder.let("fslots", builder.map_new(string_type(builder), int_box)),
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
                            mhas(mget(builder.use("sreach"), blk_key(builder.use("ma"))), blk_key(builder.use("mb"))),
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
        builder.let("fidx", builder.map_new(string_type(builder), int_box)),
        builder.let("fty", builder.map_new(string_type(builder), eval_type(builder))),
        count_let(builder, "fi"),
        builder.increment(cnt("fi")),
        builder.let("rallocas", builder.list_new(lowered_object_type(builder, "lalloca"))),
        builder.foreach(
            builder.use("slot_names"),
            "sn1",
            builder.if_else(
                mhas(builder.use("fslots"), builder.use("sn1")),
                builder.sequence(
                    push(
                        builder,
                        builder.use("fields"),
                        field(builder.use("sn1"), mget(builder.use("slot_ty"), builder.use("sn1"))),
                    ),
                    mput(builder.use("fidx"), builder.use("sn1"), cnt("fi")),
                    mput(builder.use("fty"), builder.use("sn1"), mget(builder.use("slot_ty"), builder.use("sn1"))),
                    builder.increment(cnt("fi")),
                ),
                push(
                    builder,
                    builder.use("rallocas"),
                    construct(
                        builder,
                        "lalloca",
                        entry("name", builder.use("sn1")),
                        entry("ty", mget(builder.use("slot_ty"), builder.use("sn1"))),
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
                    field(builder.use("cr"), mget(builder.use("def_ty"), builder.use("cr"))),
                ),
                mput(builder.use("fidx"), builder.use("cr"), cnt("fi")),
                mput(builder.use("fty"), builder.use("cr"), mget(builder.use("def_ty"), builder.use("cr"))),
                builder.increment(cnt("fi")),
            ),
        ),
        count_let(builder, "ridx"),
        builder.if_only(
            builder.not_(builder.use("is_void")),
            builder.sequence(
                builder.module_builder.set(cnt("ridx"), cnt("fi")),
                push(builder, builder.use("fields"), field(builder.string("result"), builder.use("fret"))),
                builder.increment(cnt("fi")),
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
        builder.foreach(builder.use("sus"), "sn0", mput(builder.use("rl"), builder.use("sn0"), fresh_label())),
        # resume: the field addresses, the dispatch, the body.
        builder.let("rout", li._insts_new(builder)),
        *prologue(builder.use("rout"), ""),
        *param_places(builder.use("rout"), "r"),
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
        push(builder, builder.use("rout"), ret_bool("true")),
        push(builder, builder.use("rout"), label(builder.use("l0"))),
        count_let(builder, "ii"),
        builder.foreach(
            out,
            "i1x",
            builder.sequence(
                builder.let("cb", lget(builder.use("iblk"), cnt("ii"))),
                builder.increment(cnt("ii")),
                # A register kept in the frame is stored after its definition and reloaded before each use outside
                # its definition's block.
                builder.let("sm", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    uses(builder.use("i1x")),
                    "u2",
                    builder.if_only(
                        and_bool(
                            builder,
                            mhas(builder.use("cross"), builder.use("u2")),
                            builder.not_(
                                builder.equal(mget_int(builder.use("def_blk"), builder.use("u2")), builder.use("cb"))
                            ),
                        ),
                        builder.if_only(
                            builder.not_(mhas(builder.use("sm"), builder.use("u2"))),
                            builder.sequence(
                                builder.let("ld", fresh()),
                                push(
                                    builder,
                                    builder.use("rout"),
                                    load(
                                        builder.use("ld"),
                                        mget(builder.use("def_ty"), builder.use("u2")),
                                        mget(builder.use("fp"), builder.use("u2")),
                                    ),
                                ),
                                mput(builder.use("sm"), builder.use("u2"), builder.use("ld")),
                            ),
                        ),
                    ),
                ),
                builder.let("i2", subst(builder.use("i1x"), builder.use("sm"))),
                builder.match_of(
                    kind(builder.use("i2")),
                    "q",
                    builder.sequence(
                        push(builder, builder.use("rout"), builder.use("i2")),
                        builder.let("d2", def_of(builder.use("i2"))),
                        builder.if_only(
                            builder.field(builder.use("d2"), "is_some"),
                            builder.sequence(
                                builder.let("d2r", li._lv_ref(builder, builder.field(builder.use("d2"), "value"))),
                                builder.if_only(
                                    mhas(builder.use("cross"), builder.use("d2r")),
                                    push(
                                        builder,
                                        builder.use("rout"),
                                        store(
                                            builder.field(builder.use("d2"), "value"),
                                            mget(builder.use("fp"), builder.use("d2r")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "suspend",
                        builder.sequence(
                            push(builder, builder.use("rout"), store(lvi32(sus_n("q")), builder.use("stp"))),
                            push(builder, builder.use("rout"), ret_bool("false")),
                            push(builder, builder.use("rout"), label(mget(builder.use("rl"), sus_n("q")))),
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
                                store(lvi32(builder.string(STATE_DONE)), builder.use("stp")),
                            ),
                            push(builder, builder.use("rout"), ret_bool("true")),
                        ),
                    ),
                    # The body's exception leaves through `resume`: the frame is finished without a result.
                    entry(
                        "throw",
                        builder.sequence(
                            push(
                                builder,
                                builder.use("rout"),
                                store(lvi32(builder.string(STATE_GONE)), builder.use("stp")),
                            ),
                            push(builder, builder.use("rout"), builder.use("i2")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "resume_t",
            fn_t(builder, builder.list_new(eval_type(builder), builder.use("fr_ptr_t")), i1, builder.use("throws")),
        ),
        builder.let("resume_abi", exc.abi_ret(builder, builder.use("ctx"), i1, builder.use("throws"))),
        define(
            builder.concatenate(builder.use("fname"), builder.string(".resume")),
            builder.use("resume_abi"),
            builder.list_new(string_type(builder), builder.string("ptr " + FRAME)),
            host_call_record(
                builder,
                "h_fn_exits",
                entry("mod", m),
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
        builder.let("dout", li._insts_new(builder)),
        *prologue(builder.use("dout"), "d"),
        *param_places(builder.use("dout"), "d"),
        builder.let("lnothing", fresh_label()),
        builder.let("l0d", fresh_label()),
        builder.let("ltrapd", fresh_label()),
        builder.let("dl", builder.map_new(string_type(builder), string_type(builder))),
        builder.foreach(builder.use("sus"), "sn2", mput(builder.use("dl"), builder.use("sn2"), fresh_label())),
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
        push(builder, builder.use("dout"), ret_void()),
        push(builder, builder.use("dout"), label(builder.use("l0d"))),
        append_code(builder, builder.use("dout"), builder.use("glue0")),
        push(builder, builder.use("dout"), store(lvi32(builder.string(STATE_GONE)), builder.use("stpd"))),
        push(builder, builder.use("dout"), ret_void()),
        builder.foreach(
            builder.use("sus"),
            "sn4",
            builder.sequence(
                push(builder, builder.use("dout"), label(mget(builder.use("dl"), builder.use("sn4")))),
                builder.let("gm", builder.map_new(string_type(builder), string_type(builder))),
                builder.foreach(
                    mget(builder.use("glue_regs"), builder.use("sn4")),
                    "gr2",
                    builder.sequence(
                        builder.let("gl", fresh()),
                        push(
                            builder,
                            builder.use("dout"),
                            load(
                                builder.use("gl"),
                                mget(builder.use("def_ty"), builder.use("gr2")),
                                mget(builder.use("fpd"), builder.use("gr2")),
                            ),
                        ),
                        mput(builder.use("gm"), builder.use("gr2"), builder.use("gl")),
                    ),
                ),
                builder.foreach(
                    glue_insts(builder.use("sn4")),
                    "gi2",
                    push(builder, builder.use("dout"), subst(builder.use("gi2"), builder.use("gm"))),
                ),
                push(builder, builder.use("dout"), store(lvi32(builder.string(STATE_GONE)), builder.use("stpd"))),
                push(builder, builder.use("dout"), ret_void()),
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
        builder.let("iout", li._insts_new(builder)),
        builder.foreach(
            builder.use("pslots"),
            "ps",
            push(
                builder,
                builder.use("iout"),
                gep(
                    builder.use("ps"),
                    to_string(builder, mget_int(builder.use("fidx"), builder.use("ps"))),
                    mget(builder.use("fty"), builder.use("ps")),
                ),
            ),
        ),
        builder.foreach(builder.use("pre"), "p0", push(builder, builder.use("iout"), builder.use("p0"))),
        builder.let("stp2", fresh()),
        push(builder, builder.use("iout"), gep(builder.use("stp2"), builder.string("0"), i32)),
        push(builder, builder.use("iout"), store(lvi32(builder.string("0")), builder.use("stp2"))),
        push(builder, builder.use("iout"), ret_void()),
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
        builder.let("qout", li._insts_new(builder)),
        builder.let("qsp", fresh()),
        push(builder, builder.use("qout"), gep(builder.use("qsp"), builder.string("0"), i32)),
        builder.let("qst", fresh()),
        push(builder, builder.use("qout"), load(builder.use("qst"), i32, builder.use("qsp"))),
        builder.let("qc", fresh()),
        push(
            builder,
            builder.use("qout"),
            cmp_eq(builder.use("qc"), lvi32(builder.use("qst")), lvi32(builder.string(STATE_DONE))),
        ),
        builder.let("lq", fresh_label()),
        builder.let("lqt", fresh_label()),
        push(builder, builder.use("qout"), condbr(lvi1(builder.use("qc")), builder.use("lq"), builder.use("lqt"))),
        push(builder, builder.use("qout"), label(builder.use("lqt"))),
        push(builder, builder.use("qout"), trap()),
        push(builder, builder.use("qout"), label(builder.use("lq"))),
        push(builder, builder.use("qout"), store(lvi32(builder.string(STATE_GONE)), builder.use("qsp"))),
        builder.if_else(
            builder.use("is_void"),
            push(builder, builder.use("qout"), ret_void()),
            builder.sequence(
                builder.let("rp", fresh()),
                push(
                    builder,
                    builder.use("qout"),
                    gep(builder.use("rp"), to_string(builder, cnt("ridx")), builder.use("fret")),
                ),
                builder.let("rv", fresh()),
                push(builder, builder.use("qout"), load(builder.use("rv"), builder.use("fret"), builder.use("rp"))),
                push(
                    builder,
                    builder.use("qout"),
                    ret_i(builder.option_some(lval_t, li._lval_new(builder, builder.use("fret"), builder.use("rv")))),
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
            fn_t(
                builder,
                builder.use("iparams"),
                construct_with(builder, "lt_void", builder.tuple()),
                builder.option_none(eval_type(builder)),
            ),
        ),
        # new: a frame by value, `init`ed from the parameters in a stack frame of its own (a frame never resumed
        # moves freely: it holds the parameters and the state 0, nothing addressing itself).
        builder.let("nout", li._insts_new(builder)),
        builder.let(
            "nargs", builder.list_new(lval_t, li._lval_new(builder, builder.use("fr_ptr_t"), builder.string(NEW_FRAME)))
        ),
        count_let(builder, "ni"),
        builder.foreach(
            builder.use("ptypes"),
            "pt2",
            builder.sequence(
                push(
                    builder,
                    builder.use("nargs"),
                    li._lval_new(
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
            li._inst(
                builder,
                loc_,
                "call",
                entry("res", builder.option_none(lval_t)),
                entry(
                    "fn",
                    li._lval_new(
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
            ret_i(builder.option_some(lval_t, li._lval_new(builder, builder.use("frame_t"), builder.use("nv")))),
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
                rt,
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
                        fn_t(
                            builder,
                            builder.list_new(eval_type(builder), builder.use("fr_ptr_t")),
                            construct_with(builder, "lt_void", builder.tuple()),
                            builder.option_none(eval_type(builder)),
                        ),
                    ),
                    entry(
                        "result_t",
                        fn_t(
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
                        fn_t(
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
DEP_PARTS = ["init", "resume", "destroy", "result", "new"]
# The parts storing their arguments in a frame (`lco_in_t`: no tracked borrow is kept there).
CHECKED_PARTS = ["init", "new"]


def co_result_t(builder):
    """What `coro_fn` and `coro_dep` yield: the frame type, the five functions, the `await`, whether the coroutine
    throws and returns, where its body is."""
    return builder.record(
        entry("frame_t", eval_type(builder)),
        *[entry(part, builder.module_builder.eval_value()) for part in DEP_PARTS],
        entry("await", builder.module_builder.eval_value()),
        entry("call", builder.module_builder.eval_value()),
        entry("throws", bool_type(builder)),
        entry("returns", bool_type(builder)),
        entry("loc", target_mb.loc_type(builder)),
    )


def dep_defs(builder, x):
    """`c_coro_dep{name, params, ty, body, sip}` (exported as `llvm.coro_dep`): a coroutine as dependencies, what a
    library module defines where an application's module defines a `coro_fn`. The body compiles at the definition
    into a builder of the dependency's identity (`sip` the module's SipHash cell, as `func_dep`), split as `coro_at`
    splits it; each of its five functions is a function dependency (`lfdep`) over its own cell holding that unit,
    named `<symbol>.<part>` (the symbol the identity's, `sym_of`), so a module using any of them (a spawn, an
    await, a frame allocation) links that unit and, through its needs, the frame type. The result is `coro_fn`'s
    record (`co_result_t`); the body's compile errors are the module's (`fn_module_throws`)."""
    li._fn_def(
        builder,
        x,
        "c_coro_dep",
        builder.record(
            entry("name", string_type(builder)),
            entry("params", builder.list_type(string_type(builder))),
            entry("ty", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
            entry("sip", object_type(builder, "lcell")),
            entry("fails", object_type(builder, "lfails")),
        ),
        co_result_t(builder),
    )
    target_mb.function_module_throws(builder, "c_coro_dep")

    def part_sym(part):
        return builder.concatenate(builder.use("sym"), builder.string("." + part))

    def part_name(part):
        return builder.concatenate(argument(builder, "name"), builder.string("." + part))

    def dep_of(part, params):
        """Statements binding `d_<part>` to the dependency type over the unit `<sym>.<part>` and `v_<part>` to its
        value."""
        cid = "cid_" + part
        cell = "cell_" + part
        return [
            builder.let(cid, target_mb.fresh_unique(builder)),
            builder.let(cell, target_mb.cell_new(builder, "lcell", builder.use(cid), part_name(part))),
            builder.foreach(
                builder.use("fs"),
                "u_" + part,
                builder.if_else(
                    builder.equal(
                        builder.call_method(builder.use("u_" + part), "sym", builder.tuple()), part_sym(part)
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use(cell),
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
                    entry("id", builder.use(cid)),
                    entry("name", part_name(part)),
                    entry("sym", part_sym(part)),
                    entry("params", params),
                    entry("ty", builder.field(builder.use("r"), part + "_t")),
                    entry("strict", builder.boolean(False)),
                    entry("cell", builder.use(cell)),
                    entry("sip", argument(builder, "sip")),
                    entry("fails", argument(builder, "fails")),
                ),
            ),
            builder.let("v_" + part, lower_wrapper(builder, builder.use("d_" + part))),
        ]

    function_implementation(
        builder,
        x,
        "c_coro_dep",
        body(
            builder,
            builder.let("fid", target_mb.fresh_unique(builder)),
            *li._mod_new_stmts(builder, builder.use("fid"), argument(builder, "sip")),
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
                builder.not_(builder.equal(builder.field(builder.use("fs"), "len"), builder.int_of(len(DEP_PARTS)))),
                builder.module_builder.panic(builder.string("c_coro_dep: a coroutine's builder holds its five units")),
            ),
            builder.let("fr_params", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.let("init_params", builder.list_new(string_type(builder), builder.string("fr"))),
            builder.foreach(
                argument(builder, "params"), "pn", push(builder, builder.use("init_params"), builder.use("pn"))
            ),
            *dep_of("init", builder.use("init_params")),
            *dep_of("resume", builder.use("fr_params")),
            *dep_of("destroy", builder.use("fr_params")),
            *dep_of("result", builder.use("fr_params")),
            *dep_of("new", argument(builder, "params")),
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
                        for part in DEP_PARTS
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


def y_defs(builder, y, exported, mod_t):
    """`llvm.suspend` and `llvm.coro_fn{mod, name, params, ty, body}` → `{frame_t, init, resume, destroy, result,
    await, new, throws, returns, loc}` (see the module docstring); `await` is the `await_t` value other coroutine
    bodies await this one with; `throws` and `returns` say whether its type throws and has a result, `loc` is where
    its body is (what a library checking a coroutine it takes reports errors at)."""
    exported.append("suspend")
    y.append(
        builder.let("suspend", lower_wrapper(builder, lowered_type_instance(builder, "lsuspend_t", builder.tuple())))
    )
    target_mb.function_definition(
        builder,
        y,
        "llvm",
        "coro_fn",
        builder.record(
            entry("mod", mod_t),
            entry("name", string_type(builder)),
            entry("params", builder.list_type(string_type(builder))),
            entry("ty", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
        ),
        co_result_t(builder),
    )
    function_module_throws(builder, "coro_fn")
    exported.append("coro_fn")
    m = builder.use("m")

    def global_t(ref, base):
        """Host expression: the global type naming the constant symbol `ref` of `base`."""
        return builder.module_builder.as_(
            builder.call(
                builder.field(builder.lower_use("k"), "lt_global_new"),
                builder.record(entry("ref", ref), entry("base", base), entry("mem", builder.boolean(False))),
            ),
            eval_type(builder),
        )

    def co_in(fn):
        """Host expression: the checked `new`/`init` over the global `fn` (`lco_in_t`)."""
        return lower_wrapper(
            builder,
            builder.call(
                builder.field(builder.lower_use("k"), "lco_in_t_new"), builder.record(entry("fn", builder.use(fn)))
            ),
        )

    function_implementation(
        builder,
        y,
        "coro_fn",
        body(
            builder,
            builder.let("m", builder.call_method(argument(builder, "mod"), "m", builder.tuple())),
            # the coroutine's functions compile into a builder of their own; the units join the module's
            builder.let("cid", builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())),
            builder.let("b", builder.call_method(m, "child", builder.use("cid"))),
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
                builder.push(builder.call_method(m, "funcs", builder.tuple()), builder.use("u0")),
            ),
            builder.let(
                "init_g", global_t(builder.field(builder.use("r"), "init"), builder.field(builder.use("r"), "init_t"))
            ),
            builder.let(
                "resume_g",
                global_t(builder.field(builder.use("r"), "resume"), builder.field(builder.use("r"), "resume_t")),
            ),
            builder.let(
                "destroy_g",
                global_t(builder.field(builder.use("r"), "destroy"), builder.field(builder.use("r"), "destroy_t")),
            ),
            builder.let(
                "result_g",
                global_t(builder.field(builder.use("r"), "result"), builder.field(builder.use("r"), "result_t")),
            ),
            builder.let(
                "new_g", global_t(builder.field(builder.use("r"), "new"), builder.field(builder.use("r"), "new_t"))
            ),
            builder.return_(
                builder.record(
                    entry("frame_t", builder.field(builder.use("r"), "frame_t")),
                    entry("init", co_in("init_g")),
                    entry("resume", builder.call(builder.module_builder.eval_lower_empty(), builder.use("resume_g"))),
                    entry("destroy", builder.call(builder.module_builder.eval_lower_empty(), builder.use("destroy_g"))),
                    entry("result", builder.call(builder.module_builder.eval_lower_empty(), builder.use("result_g"))),
                    entry("new", co_in("new_g")),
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
