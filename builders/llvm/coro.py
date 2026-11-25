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
- a frame is never a register value: `new(params...)` (the `lco_new_t` value a coroutine's result carries, no
  function of its own) makes a fresh slot of the frame type in the calling function and `init`s it there, and what
  it yields is that place (an unbound slot: a binding adopts it, `addr_of` is its address), so a frame moves only
  as memory (an executor copies the bytes of a frame never resumed into its heap task; once resumed a frame may
  address itself through an escaped slot, so it stays where it is until it is finished or destroyed). Passing,
  returning, loading or storing a whole frame would make the optimizer unpack it leaf by leaf (SROA, then
  InstCombine superlinear on the insertvalue chains: minutes to hours on a large app), so the frame type refuses
  it: the frame is llvm_ir's `lt_frame` (a struct-shaped type of its own, `_frame_type`), whose values a binding
  adopts from `new`'s slot and a reference addresses, and nothing else takes: every path into a register (`h_ssa`,
  `h_operand`: a rebinding, an argument, a return, an assignment, a composite part or an aggregate holding a frame)
  is a compile error (`_frame_refuse`), as is a function parameter of the frame type (no parameter binding) and a
  `new(...)` temporary used as a value (bound or addressed, or refused the same way);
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
the definition into a builder of its own, and each of the four functions is a function dependency over the unit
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
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    and_b,
    append_code,
    asp,
    asp_iface,
    bim,
    body,
    bool_t,
    callable_type,
    code_none,
    const_eval_in,
    const_fn,
    count_let,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_type,
    cve_value,
    err_cve,
    fn_impl,
    graft,
    has,
    hf,
    hf_rec,
    im0,
    in_,
    is_equal,
    loc,
    lookup,
    lower_wrap,
    lt,
    lty,
    mapped,
    mk,
    mk_arg,
    fn_module_throws,
    module_must,
    ok_cve,
    or_b,
    outer,
    p_,
    push,
    ret_m,
    str_,
    t,
    to_str,
    ty,
    unwrap_cve_m,
    xx,
)
from . import exc
from . import llvm_ir as li

# The const functions `type_defs` defines (`<name>_b`), exported by the module.
CONST_FNS = ["await_fn"]

FRAME = "%fr"


def int_t_(e):
    return e.mb.types_int()


STATE_DONE = "-1"
STATE_GONE = "-2"


def _lval_t(e):
    return lt(e, "lval")


def _opt_lval_t(e):
    """The type `option(lval)` at the definition level (the type object, not lowered)."""
    return e.call(e.mb.types_option(), t(e, "lval"))


def _refs_of(e, lv, out):
    """Statement: the register `lv` names (its ssa name, or the pointer it lives at) pushed onto `out`."""
    return e.match_of(
        e.call_m(lv, "source", e.tup()),
        "s",
        None,
        p("ssa", push(e, out, e.v("s"))),
        p("mem", push(e, out, e.v("s"))),
        p("comps", e.mb.panic(e.s("llvm: composite not materialized"))),
        p("slot", e.mb.panic(e.s("llvm: a composite part read before its binding adopts its slot"))),
    )


def _opt_refs_of(e, lv_opt, out, var):
    return e.match_of(lv_opt, var, None, p("some", _refs_of(e, e.v(var), out)), p("none", e.seq()))


def h_defs(e, x):
    """The split's readers of one instruction: `h_coro_mems` (the names it loads from or stores to), `h_coro_escapes`
    (the names it reads any other way: a slot among them has its address taken), `h_coro_uses` (both), `h_coro_def`
    (the typed register it defines, as the instruction carries it) and `h_coro_subst` (the instruction with its
    operand registers renamed through a map)."""
    inst_t = t(e, "linst")
    names_t = e.list_type(str_(e))
    li._fn_def(e, x, "h_coro_mems", inst_t, names_t)
    li._fn_def(e, x, "h_coro_escapes", inst_t, names_t)
    li._fn_def(e, x, "h_coro_uses", inst_t, names_t)
    li._fn_def(e, x, "h_coro_def", inst_t, _opt_lval_t(e))
    li._fn_def(e, x, "h_coro_subst", e.rec(p("inst", inst_t), p("map", e.map_type(str_(e), str_(e)))), inst_t)
    out = e.v("out")

    def refs(lv):
        return _refs_of(e, lv, out)

    fn_impl(
        e,
        x,
        "h_coro_mems",
        body(
            e,
            e.let("out", e.list_new(str_(e))),
            e.match_of(
                e.call_m(e.v("arg"), "k", e.tup()),
                "p",
                e.seq(),
                p("load", push(e, out, p_(e, "ptr"))),
                p("store", push(e, out, p_(e, "ptr"))),
                p("atomic_load", push(e, out, p_(e, "ptr"))),
                p("atomic_store", push(e, out, p_(e, "ptr"))),
                p("atomicrmw", push(e, out, p_(e, "ptr"))),
                p("cmpxchg", push(e, out, p_(e, "ptr"))),
            ),
            e.ret(out),
        ),
    )
    fn_impl(
        e,
        x,
        "h_coro_escapes",
        body(
            e,
            e.let("out", e.list_new(str_(e))),
            e.match_of(
                e.call_m(e.v("arg"), "k", e.tup()),
                "p",
                None,
                p("label", e.seq()),
                p("br", e.seq()),
                p("condbr", refs(p_(e, "cond"))),
                p("switch", refs(p_(e, "val"))),
                p("binop", e.seq(refs(p_(e, "a")), refs(p_(e, "b")))),
                p("cmp", e.seq(refs(p_(e, "a")), refs(p_(e, "b")))),
                p("unop", refs(p_(e, "a"))),
                p("conv", refs(p_(e, "a"))),
                p("load", e.seq()),
                p("store", refs(p_(e, "val"))),
                p("atomic_load", e.seq()),
                p("atomic_store", refs(p_(e, "val"))),
                p("atomicrmw", refs(p_(e, "val"))),
                p("cmpxchg", e.seq(refs(p_(e, "cmp")), refs(p_(e, "new")))),
                p("fence", e.seq()),
                p("gep", e.seq(push(e, out, p_(e, "ptr")), e.foreach(p_(e, "idx"), "ix", refs(e.v("ix"))))),
                p("insv", e.seq(_opt_refs_of(e, p_(e, "agg"), out, "ag"), refs(p_(e, "val")))),
                p("extv", refs(p_(e, "agg"))),
                p("call", e.seq(refs(p_(e, "fn")), e.foreach(p_(e, "args"), "ca", refs(e.v("ca"))))),
                p("fpc", e.foreach(p_(e, "args"), "fa", refs(e.v("fa")))),
                p("asm", e.foreach(p_(e, "args"), "aa", refs(e.v("aa")))),
                p("ret", _opt_refs_of(e, p_(e, "val"), out, "rv")),
                p("trap", e.seq()),
                p("meta", e.seq()),
                p("suspend", e.seq()),
                p("throw", refs(p_(e, "exc"))),
                p("excheck", e.seq(refs(p_(e, "flag")), refs(p_(e, "exc")))),
            ),
            e.ret(out),
        ),
    )
    fn_impl(
        e,
        x,
        "h_coro_uses",
        body(
            e,
            e.let("out", hf(e, "h_coro_mems", e.v("arg"))),
            e.foreach(hf(e, "h_coro_escapes", e.v("arg")), "en", push(e, out, e.v("en"))),
            e.ret(out),
        ),
    )
    none = e.opt_none(_lval_t(e))
    some = e.opt_some(_lval_t(e), p_(e, "res"))
    fn_impl(
        e,
        x,
        "h_coro_def",
        body(
            e,
            e.ret(
                e.match_of(
                    e.call_m(e.v("arg"), "k", e.tup()),
                    "p",
                    None,
                    p("label", none),
                    p("br", none),
                    p("condbr", none),
                    p("switch", none),
                    p("store", none),
                    p("atomic_store", none),
                    p("fence", none),
                    p("atomic_load", some),
                    p("atomicrmw", some),
                    p("cmpxchg", some),
                    p("ret", none),
                    p("trap", none),
                    p("meta", none),
                    p("suspend", none),
                    p("throw", none),
                    p("excheck", none),
                    p("binop", some),
                    p("cmp", some),
                    p("unop", some),
                    p("conv", some),
                    p("load", some),
                    p("gep", some),
                    p("insv", some),
                    p("extv", some),
                    p("fpc", some),
                    p("call", p_(e, "res")),
                    p("asm", p_(e, "res")),
                )
            ),
        ),
    )
    m = a(e, "map")

    def sub_ref(r):
        return e.if_else(e.call_m(m, "has", r), e.call_m(m, "get", r), r)

    def sub_lv(lv):
        return mk(
            e,
            "lval",
            p("ty", li._lv_ty(e, lv)),
            p(
                "source",
                e.match_of(
                    e.call_m(lv, "source", e.tup()),
                    "s",
                    None,
                    p("ssa", e.call(e.lower_v("ls_ssa"), sub_ref(e.v("s")))),
                    p("mem", e.call(e.lower_v("ls_mem"), sub_ref(e.v("s")))),
                    p("comps", e.mb.panic(e.s("llvm: composite not materialized"))),
                    p("slot", e.mb.panic(e.s("llvm: a composite part read before its binding adopts its slot"))),
                ),
            ),
        )

    def sub_opt(lv_opt, var):
        return e.match_of(
            lv_opt,
            var,
            None,
            p("some", e.opt_some(_lval_t(e), sub_lv(e.v(var)))),
            p("none", e.opt_none(_lval_t(e))),
        )

    def rebuilt(tag, *fields):
        return li._inst_at(e, e.call_m(a(e, "inst"), "loc", e.tup()), tag, *fields)

    fn_impl(
        e,
        x,
        "h_coro_subst",
        body(
            e,
            e.ret(
                e.match_of(
                    e.call_m(a(e, "inst"), "k", e.tup()),
                    "p",
                    None,
                    p("label", a(e, "inst")),
                    p("br", a(e, "inst")),
                    p(
                        "condbr",
                        rebuilt("condbr", p("cond", sub_lv(p_(e, "cond"))), p("t", p_(e, "t")), p("f", p_(e, "f"))),
                    ),
                    p(
                        "switch",
                        rebuilt(
                            "switch",
                            p("val", sub_lv(p_(e, "val"))),
                            p("default", p_(e, "default")),
                            p("cases", p_(e, "cases")),
                        ),
                    ),
                    p(
                        "binop",
                        rebuilt(
                            "binop",
                            p("res", p_(e, "res")),
                            p("op", p_(e, "op")),
                            p("a", sub_lv(p_(e, "a"))),
                            p("b", sub_lv(p_(e, "b"))),
                        ),
                    ),
                    p(
                        "cmp",
                        rebuilt(
                            "cmp",
                            p("res", p_(e, "res")),
                            p("op", p_(e, "op")),
                            p("a", sub_lv(p_(e, "a"))),
                            p("b", sub_lv(p_(e, "b"))),
                        ),
                    ),
                    p(
                        "unop",
                        rebuilt("unop", p("res", p_(e, "res")), p("op", p_(e, "op")), p("a", sub_lv(p_(e, "a")))),
                    ),
                    p(
                        "conv",
                        rebuilt(
                            "conv",
                            p("res", p_(e, "res")),
                            p("op", p_(e, "op")),
                            p("a", sub_lv(p_(e, "a"))),
                            p("to", p_(e, "to")),
                        ),
                    ),
                    p("load", rebuilt("load", p("res", p_(e, "res")), p("ptr", sub_ref(p_(e, "ptr"))))),
                    p("store", rebuilt("store", p("val", sub_lv(p_(e, "val"))), p("ptr", sub_ref(p_(e, "ptr"))))),
                    p(
                        "atomic_load",
                        rebuilt(
                            "atomic_load",
                            p("res", p_(e, "res")),
                            p("ptr", sub_ref(p_(e, "ptr"))),
                            p("ordering", p_(e, "ordering")),
                            p("align", p_(e, "align")),
                        ),
                    ),
                    p(
                        "atomic_store",
                        rebuilt(
                            "atomic_store",
                            p("val", sub_lv(p_(e, "val"))),
                            p("ptr", sub_ref(p_(e, "ptr"))),
                            p("ordering", p_(e, "ordering")),
                            p("align", p_(e, "align")),
                        ),
                    ),
                    p(
                        "atomicrmw",
                        rebuilt(
                            "atomicrmw",
                            p("res", p_(e, "res")),
                            p("op", p_(e, "op")),
                            p("ptr", sub_ref(p_(e, "ptr"))),
                            p("val", sub_lv(p_(e, "val"))),
                            p("ordering", p_(e, "ordering")),
                            p("align", p_(e, "align")),
                        ),
                    ),
                    p(
                        "cmpxchg",
                        rebuilt(
                            "cmpxchg",
                            p("res", p_(e, "res")),
                            p("agg", p_(e, "agg")),
                            p("ptr", sub_ref(p_(e, "ptr"))),
                            p("cmp", sub_lv(p_(e, "cmp"))),
                            p("new", sub_lv(p_(e, "new"))),
                            p("success", p_(e, "success")),
                            p("failure", p_(e, "failure")),
                            p("align", p_(e, "align")),
                        ),
                    ),
                    p("fence", a(e, "inst")),
                    p(
                        "gep",
                        rebuilt(
                            "gep",
                            p("res", p_(e, "res")),
                            p("base", p_(e, "base")),
                            p("ptr", sub_ref(p_(e, "ptr"))),
                            p("idx", mapped(e, "gi", _lval_t(e), p_(e, "idx"), "ix", sub_lv)),
                        ),
                    ),
                    p(
                        "insv",
                        rebuilt(
                            "insv",
                            p("res", p_(e, "res")),
                            p("ty", p_(e, "ty")),
                            p("agg", sub_opt(p_(e, "agg"), "ag")),
                            p("val", sub_lv(p_(e, "val"))),
                            p("idx", p_(e, "idx")),
                        ),
                    ),
                    p(
                        "extv",
                        rebuilt("extv", p("res", p_(e, "res")), p("agg", sub_lv(p_(e, "agg"))), p("idx", p_(e, "idx"))),
                    ),
                    p(
                        "call",
                        rebuilt(
                            "call",
                            p("res", p_(e, "res")),
                            p("fn", sub_lv(p_(e, "fn"))),
                            p("args", mapped(e, "ca", _lval_t(e), p_(e, "args"), "cx", sub_lv)),
                        ),
                    ),
                    p(
                        "fpc",
                        rebuilt(
                            "fpc",
                            p("res", p_(e, "res")),
                            p("name", p_(e, "name")),
                            p("ret", p_(e, "ret")),
                            p("args", mapped(e, "fa", _lval_t(e), p_(e, "args"), "fx", sub_lv)),
                            p("meta", p_(e, "meta")),
                        ),
                    ),
                    p(
                        "asm",
                        rebuilt(
                            "asm",
                            p("res", p_(e, "res")),
                            p("ret", p_(e, "ret")),
                            p("callee", p_(e, "callee")),
                            p("args", mapped(e, "aa", _lval_t(e), p_(e, "args"), "ax", sub_lv)),
                            p("indirect", p_(e, "indirect")),
                        ),
                    ),
                    p("ret", rebuilt("ret", p("val", sub_opt(p_(e, "val"), "rv")))),
                    p("trap", a(e, "inst")),
                    p("meta", a(e, "inst")),
                    p("suspend", a(e, "inst")),
                    p("throw", rebuilt("throw", p("exc", sub_lv(p_(e, "exc"))))),
                    p("excheck", rebuilt("excheck", p("flag", sub_lv(p_(e, "flag"))), p("exc", sub_lv(p_(e, "exc"))))),
                )
            ),
        ),
    )


def suspend_inst(e, loc_, n):
    return mk(
        e,
        "linst",
        p("k", e.call(e.lower_v("li_suspend"), e.rec(p("n", n)))),
        p("loc", e.opt_some(target_mb.loc_t(e), loc_)),
    )


def _empty(e, type_):
    """Host expression: the empty value of `type_`, what lowering its wrapper into a body yields."""
    return e.call(e.eval_builtin("value_empty"), type_)


def glue_of(e, xx_, loc_):
    """Host expression: the drop glue of the scope of `xx_` (an `eresult(code)`): the compiler's `eval.drop_scope`,
    every live entry (forked, so the body's own tracking stands) and pending operand dropped, innermost first, no
    `finally` block."""
    return e.call(e.eval_builtin("drop_scope"), e.rec(p("xx", xx_), p("loc", loc_), p("fork", e.b(True))))


def pre_body(e, unwrap):
    """Statements of the function compile before a coroutine body compiles: `glue0`, the drop glue of the start
    (the parameters)."""
    return [e.let("glue0", unwrap(glue_of(e, e.v("ctx"), e.v("loc"))))]


def callee_fn_t(e, callee):
    """Host expression: the function type of the callable type `callee`, a declared function (a global naming its
    symbol) or a function dependency."""
    return e.if_else(
        has(e, xx(e), callee, "lfdep_m"),
        acc(e, xx(e), callee, "lfdep_m", "ty"),
        acc(e, xx(e), callee, "lgtype_m", "base"),
    )


def type_defs(e, x):
    """`lsuspend_t` (its call takes the drop glue of the scope there, numbers the suspension and is the `suspend`
    instruction, no value), `lsuspend_in_t{destroy}` (the suspension of an await in place: its call on the awaited
    frame's pointer is a suspension whose glue destroys that frame first) and `lawait_t{resume, result}` (over the two
    function types naming a coroutine's `resume` and `result` symbols, equal to another `await` over the same two:
    its call on a frame pointer resumes that frame until it completes, suspending after each step, then yields its
    result; it throws what `resume` throws)."""

    def gv(name):
        return graft(e, cv_of(e, code_none(e, loc(e)), e.v(name)))

    def suspension(pre, glue):
        """Host statements of a suspension's call: the live scope checked (values.atz's `suspend_check`: a binding
        that may not stay live across a suspension, a mutex guard, is refused), then the instructions `pre` (a host
        list) and the `suspend` instruction, numbered, with `glue` (a code) its drop glue."""
        return [
            target_mb.unwrap_m(
                e,
                e.call(e.lower(e.fld(e.v("values"), "suspend_check")), e.rec(p("xx", xx(e)), p("loc", loc(e)))),
                e.mb.types_cve(),
            ),
            e.let("mod", li._xmod(e)),
            e.let("n", e.call_m(e.v("mod"), "fresh_n", e.tup())),
            e.call_m(e.call_m(e.v("mod"), "suspends", e.tup()), "put", e.tup(to_str(e, e.v("n")), glue)),
            push(e, pre, suspend_inst(e, loc(e), e.v("n"))),
            e.ret(ok_cve(e, cv_no(e, li._code_of(e, pre)))),
        ]

    callable_type(
        e,
        x,
        "lsuspend_t",
        e.s("suspend"),
        [],
        None,
        "lebinding",
        [
            e.let("out", li._insts_new(e)),
            *suspension(e.v("out"), unwrap_cve_m(e, glue_of(e, xx(e), loc(e)))),
        ],
    )
    # The awaited frame is destroyed before the awaiter's bindings drop: it may borrow them (a `call` lends its
    # arguments for the await).
    callable_type(
        e,
        x,
        "lsuspend_in_t",
        e.s("suspend in an await in place"),
        [("destroy", ty(e))],
        lambda other: is_equal(e, xx(e), in_(e, "destroy"), acc(e, xx(e), other, "lsuspend_in_t_m", "destroy")),
        "lebinding",
        [
            e.let("destroy_v", _empty(e, in_(e, "destroy"))),
            e.let(
                "fr_v",
                cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "argument"))),
            ),
            e.let(
                "dcall",
                unwrap_cve_m(
                    e, const_eval_in(e, xx(e), loc(e), e.stage(e.call(gv("destroy_v"), graft(e, e.v("fr_v")))))
                ),
            ),
            e.let("gout", li._insts_new(e)),
            append_code(e, e.v("gout"), cve_code(e, e.v("dcall"))),
            append_code(e, e.v("gout"), unwrap_cve_m(e, glue_of(e, xx(e), loc(e)))),
            e.let("out", li._insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "argument"))),
            *suspension(e.v("out"), li._code_of(e, e.v("gout"))),
        ],
    )

    def empty(type_):
        return _empty(e, type_)

    def same_await(other):
        return and_b(
            e,
            is_equal(e, xx(e), in_(e, "resume"), acc(e, xx(e), other, "lawait_t_m", "resume")),
            is_equal(e, xx(e), in_(e, "result"), acc(e, xx(e), other, "lawait_t_m", "result")),
        )

    def values_i(name):
        return e.lower(e.fld(e.v("values"), name))

    def throws_of(resume):
        return im0(e, "lfn", "throws", asp(e, xx(e), callee_fn_t(e, resume), "lfn"))

    def await_loop(frame, suspend_arg):
        """Host statement: the staged loop resuming the frame at the pointer `frame` (a host variable holding a code
        value; grafted, so never an expression of host code) until it completes,
        suspending after each step (`suspend_v` called on `suspend_arg`, a staged expression over the pointer `fr`),
        then its result (`resume_v`, `result_v`, `suspend_v` bound)."""
        return e.ret(
            const_eval_in(
                e,
                xx(e),
                loc(e),
                e.stage(
                    e.seq(
                        e.let("fr", graft(e, frame)),
                        e.mb.labeled(
                            "aw",
                            e.mb.loop(
                                e.seq(
                                    e.if_only(e.call(gv("resume_v"), e.v("fr")), e.mb.return_label("aw")),
                                    e.call(gv("suspend_v"), suspend_arg),
                                )
                            ),
                        ),
                        e.ret(e.call(gv("result_v"), e.v("fr"))),
                    )
                ),
            )
        )

    def await_vals(suspend):
        """Host statements binding `resume_v`, `result_v` and `suspend_v` (the empty value of the suspension type
        `suspend`, a host expression)."""
        return [
            e.let("resume_v", empty(in_(e, "resume"))),
            e.let("result_v", empty(in_(e, "result"))),
            e.let("suspend_v", empty(e.mb.as_(suspend, ty(e)))),
        ]

    callable_type(
        e,
        x,
        "lawait_t",
        e.s("await"),
        [("resume", ty(e)), ("result", ty(e))],
        same_await,
        "lebinding",
        [*await_vals(mk_arg(e, "lsuspend_t", e.tup())), await_loop(a(e, "argument"), e.tup())],
        exception_type=throws_of(in_(e, "resume")),
    )
    # `lawait_in_t{resume, result, destroy}`: the same await of a frame given as its place (a binding of the frame by
    # value, in memory), what a coroutine's `call` awaits the frame it makes with. The frame is the awaiter's: its
    # suspensions (`lsuspend_in_t`) destroy it with the awaiter, which a destroy of the awaiter reaches there.
    callable_type(
        e,
        x,
        "lawait_in_t",
        e.s("await in place"),
        [("resume", ty(e)), ("result", ty(e)), ("destroy", ty(e))],
        lambda other: and_b(
            e,
            is_equal(e, xx(e), in_(e, "resume"), acc(e, xx(e), other, "lawait_in_t_m", "resume")),
            and_b(
                e,
                is_equal(e, xx(e), in_(e, "result"), acc(e, xx(e), other, "lawait_in_t_m", "result")),
                is_equal(e, xx(e), in_(e, "destroy"), acc(e, xx(e), other, "lawait_in_t_m", "destroy")),
            ),
        ),
        "lebinding",
        [
            e.let("lv", li._lval_of(e, a(e, "argument"))),
            e.if_only(
                e.not_(li._lv_is_mem(e, e.v("lv"))),
                ret_m(e, err_cve(e, loc(e), "await in place: the frame is not in memory")),
            ),
            e.let(
                "fp_t",
                e.call_m(
                    im0(e, "lfn", "params", asp(e, xx(e), callee_fn_t(e, in_(e, "resume")), "lfn")),
                    "get",
                    e.int_of(0),
                ),
            ),
            e.let(
                "fp",
                cv_of(e, cve_code(e, a(e, "argument")), li._lval_new(e, e.v("fp_t"), li._lv_mem(e, e.v("lv")))),
            ),
            *await_vals(mk(e, "lsuspend_in_t", p("destroy", in_(e, "destroy")))),
            await_loop(e.v("fp"), e.v("fr")),
        ],
        exception_type=throws_of(in_(e, "resume")),
    )

    def frame_arg_stmts(fn_ty, n_single):
        """Host statements binding `ps` (the parameters of the callable type `fn_ty`, a host expression) and `elems`
        (the call's arguments as code values: the argument itself when the callee takes `n_single` parameters, else
        its tuple's parts)."""
        return [
            e.let("ps", im0(e, "lfn", "params", asp(e, xx(e), callee_fn_t(e, fn_ty), "lfn"))),
            e.let("elems", e.list_new(target_mb.cve_t(e))),
            e.if_else(
                e.eq(e.fld(e.v("ps"), "len"), e.int_of(n_single)),
                e.push(e.v("elems"), a(e, "argument")),
                e.seq(
                    e.let("tk", target_mb.tuple_parts(e, xx(e), loc(e), a(e, "argument"))),
                    e.if_only(
                        e.fld(e.v("tk"), "is_some"),
                        e.foreach(
                            e.fld(e.v("tk"), "value"),
                            "er",
                            e.match_er(e.v("er"), "__ep", e.push(e.v("elems"), e.v("__ep")), e.seq()),
                        ),
                    ),
                ),
            ),
        ]

    def escape_check_stmts(offset):
        """Host statements refusing (the gathered errors `__esc`) an argument in `elems` that a reference parameter
        of `ps` (one with values.atz's `under_i`: a borrow type; element `i` converts to parameter `i + offset`)
        would keep in the frame while it refers to the caller's places: (a) a reference the borrow checker tracks
        (values.atz's `escape_i` refuses: nothing bounds how long the frame holds its root), or (b) an argument that
        is no reference (no `under_i`: an owned binding, which the call's conversion to the parameter borrows; a
        plain value converts to no borrow type at all), whose address the frame would hold. A reference without a
        root (a raw handle as a borrow: lifetimes-sys's `unchecked`) is kept as it is, and a raw pointer parameter
        (`ptr(T)`, no `under_i`) is not a reference the check sees: a pointer is the unsafe hatch of the sys layers,
        for `new` and `init` as for every other call."""
        return [
            target_mb.gather_let(e, "__esc"),
            count_let(e, "ei"),
            e.foreach(
                e.v("elems"),
                "ec",
                e.seq(
                    e.let("pi", e.mb.operator_add(e.fld(e.v("ei"), "v"), e.int_of(offset))),
                    e.if_only(
                        and_b(
                            e,
                            e.mb.operator_lt(e.v("pi"), e.fld(e.v("ps"), "len")),
                            and_b(
                                e,
                                cve_has(e, e.v("ec")),
                                target_mb.has_b(e, xx(e), e.call_m(e.v("ps"), "get", e.v("pi")), values_i("under_i")),
                            ),
                        ),
                        e.if_else(
                            target_mb.has_b(e, xx(e), cve_type(e, e.v("ec")), values_i("escape_i")),
                            e.match_er(
                                bim(
                                    e,
                                    values_i("escape_i"),
                                    "escape",
                                    target_mb.lookup_v(e, xx(e), cve_type(e, e.v("ec")), values_i("escape_i")),
                                    e.rec(p("xx", xx(e)), p("loc", loc(e))),
                                ),
                                "__eo",
                                e.seq(),
                                e.foreach(e.v("__eo"), "__ee", e.push(e.v("__esc"), e.v("__ee"))),
                            ),
                            # not a reference: the parameter would take the address of the caller's place
                            e.if_only(
                                e.not_(target_mb.has_b(e, xx(e), cve_type(e, e.v("ec")), values_i("under_i"))),
                                e.seq(
                                    *target_mb.err_push(
                                        e,
                                        "__esc",
                                        e.cat(
                                            e.s(
                                                "borrow: a coroutine frame made by new or init can be spawned or"
                                                " stored, so it cannot hold the address of the caller's "
                                            ),
                                            target_mb.ty_desc(e, cve_type(e, e.v("ec"))),
                                            e.s(
                                                ": await the coroutine in place (its call), which lends it for the"
                                                " await"
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("ei"), "v")),
                ),
            ),
            target_mb.fail_gathered(e, "__esc", target_mb.fail_ret(e)),
        ]

    def new_frame_stmts(init_ty):
        """Host statements (after `frame_arg_stmts(_, 2)`: `ps` are `init`'s parameters, `elems` the coroutine's
        arguments) binding `__nf` to the frame made: a fresh slot of the frame type (the pointee of `init`'s first
        parameter) in the current function, `init` (the callable type `init_ty`) called on its address and the
        arguments (a tuple the call converts to the parameters as any call does: a borrow passed is reborrowed, the
        argument borrows held for the call), and the value that slot (unbound: a binding adopts it, `addr_of` is its
        address; a frame is never a register value, see the module docstring). Inside a coroutine body the slot's
        address escapes into the call, so the split keeps it in the parent frame."""
        tuple_code = e.if_else(
            e.eq(e.fld(e.v("ps"), "len"), e.int_of(2)), code_none(e, loc(e)), cve_code(e, a(e, "argument"))
        )
        return [
            e.let("fp_t", e.call_m(e.v("ps"), "get", e.int_of(0))),
            e.let("fr_t", acc(e, xx(e), e.v("fp_t"), "lptr", "pointee")),
            e.let("slot", e.call_m(li._xmod(e), "slot", e.v("fr_t"))),
            e.let(
                "nelems",
                e.list_new(
                    target_mb.cve_t(e), cv_of(e, code_none(e, loc(e)), li._lval_new(e, e.v("fp_t"), e.v("slot")))
                ),
            ),
            e.foreach(e.v("elems"), "ne", e.push(e.v("nelems"), e.v("ne"))),
            e.let("ntys", e.list_new(ty(e))),
            e.let("nkeys", e.list_new(e.mb.types_constkey())),
            count_let(e, "ni"),
            e.foreach(
                e.v("nelems"),
                "ne2",
                e.seq(
                    e.push(e.v("ntys"), cve_type(e, e.v("ne2"))),
                    e.push(e.v("nkeys"), target_mb.index_key(e, e.fld(e.v("ni"), "v"))),
                    e.incr(e.fld(e.v("ni"), "v")),
                ),
            ),
            e.let("nty", li._composite_type(e, e.v("ntys"), e.v("nkeys"), li._held_new(e))),
            e.let("init_v", empty(init_ty)),
            # a callee of one parameter takes its argument itself (a coroutine without parameters: the pointer alone,
            # carrying the argument's code), any other the tuple
            e.let(
                "ntup",
                e.if_else(
                    e.eq(e.fld(e.v("ps"), "len"), e.int_of(1)),
                    cv_of(e, cve_code(e, a(e, "argument")), li._lval_new(e, e.v("fp_t"), e.v("slot"))),
                    cv_of(e, tuple_code, li._lval_comps(e, e.v("nty"), e.v("nelems"))),
                ),
            ),
            e.let(
                "ncall",
                unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.call(gv("init_v"), graft(e, e.v("ntup")))))),
            ),
            e.let("__nf", cv_of(e, cve_code(e, e.v("ncall")), li._lval_slot(e, e.v("fr_t"), e.v("slot")))),
        ]

    # `lcall_t{init, resume, result, destroy}`: a coroutine's `call`, the coroutine awaited in place on the call's
    # argument (as Rust's `f(args).await`): a frame made in a binding of the caller's (`new_frame_stmts` over `init`,
    # unchecked: the call lends), awaited there (`lawait_in_t`), its result. The arguments convert to the parameters
    # at `init` as a call's do, so a borrow passed is reborrowed for the call, and the call lasts until the await
    # completes: the caller, suspended meanwhile, has its borrow back after it. The frame never leaves the call, so
    # nothing it holds outlives it: a destroy of the caller while the await is suspended destroys the frame first
    # (`lsuspend_in_t`).
    callable_type(
        e,
        x,
        "lcall_t",
        e.s("awaited call"),
        [("init", ty(e)), ("resume", ty(e)), ("result", ty(e)), ("destroy", ty(e))],
        lambda other: and_b(
            e,
            and_b(
                e,
                is_equal(e, xx(e), in_(e, "init"), acc(e, xx(e), other, "lcall_t_m", "init")),
                is_equal(e, xx(e), in_(e, "destroy"), acc(e, xx(e), other, "lcall_t_m", "destroy")),
            ),
            and_b(
                e,
                is_equal(e, xx(e), in_(e, "resume"), acc(e, xx(e), other, "lcall_t_m", "resume")),
                is_equal(e, xx(e), in_(e, "result"), acc(e, xx(e), other, "lcall_t_m", "result")),
            ),
        ),
        "lebinding",
        [
            *frame_arg_stmts(in_(e, "init"), 2),
            *new_frame_stmts(in_(e, "init")),
            e.let(
                "here_v",
                empty(
                    e.mb.as_(
                        mk(
                            e,
                            "lawait_in_t",
                            p("resume", in_(e, "resume")),
                            p("result", in_(e, "result")),
                            p("destroy", in_(e, "destroy")),
                        ),
                        ty(e),
                    )
                ),
            ),
            e.ret(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(
                        e.mb.labeled(
                            "__cw",
                            e.seq(
                                e.let("__cf", graft(e, e.v("__nf"))),
                                e.mb.return_to("__cw", e.call(gv("here_v"), e.v("__cf"))),
                            ),
                        )
                    ),
                )
            ),
        ],
        exception_type=throws_of(in_(e, "resume")),
    )
    # `lco_in_t{fn}`: a coroutine's `init` (`fn`), refusing what a reference parameter would keep in the frame of
    # the caller's (`escape_check_stmts`): a frame can be spawned or stored, outliving what it borrows; `call` lends
    # a borrow for the await instead.
    callable_type(
        e,
        x,
        "lco_in_t",
        e.s("coroutine frame init"),
        [("fn", ty(e))],
        lambda other: is_equal(e, xx(e), in_(e, "fn"), acc(e, xx(e), other, "lco_in_t_m", "fn")),
        "lebinding",
        [
            *frame_arg_stmts(in_(e, "fn"), 1),
            *escape_check_stmts(0),
            e.let("fn_v", empty(in_(e, "fn"))),
            e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.call(gv("fn_v"), graft(e, a(e, "argument")))))),
        ],
    )
    # `lco_new_t{fn}`: a coroutine's `new` over its `init` (`fn`): the same check on the coroutine's arguments
    # (element `i` is `init`'s parameter `i + 1`, after the frame pointer), then the frame made in a fresh slot of the
    # calling function (`new_frame_stmts`), the value being that place.
    callable_type(
        e,
        x,
        "lco_new_t",
        e.s("coroutine frame constructor"),
        [("fn", ty(e))],
        lambda other: is_equal(e, xx(e), in_(e, "fn"), acc(e, xx(e), other, "lco_new_t_m", "fn")),
        "lebinding",
        [
            *frame_arg_stmts(in_(e, "fn"), 2),
            *escape_check_stmts(1),
            *new_frame_stmts(in_(e, "fn")),
            e.ret(ok_cve(e, e.v("__nf"))),
        ],
    )
    # `lbox_t{fn, dep}`: the boxing of a coroutine (coro-dyn-llvm.atz, `h_coro_box`): the frame made in a fresh slot
    # of the calling function over the coroutine's `init` (`fn`, the function a checked `lco_in_t` holds; the
    # arguments convert at `init` as a call's do), then `dep` (a function over the frame's pointer: the block
    # allocation moving the bytes) called on the slot's address; its value. No escape check (`escape_check_stmts`):
    # the box's call is a lifetime function (lifetimes.atz's `call_of`) whose owned result holds a loan on every
    # argument borrowed for the call, and both halves of the check are borrows the call makes: (a) a tracked
    # reference argument is reborrowed into the parameter, (b) an owned binding passed to a reference parameter is
    # borrowed by the conversion; either loan moves to the dyn value, which cannot outlive its roots. What the check
    # does not see for `new` and `init` it does not see here either: a raw pointer parameter (no `under_i`) is the
    # sys layers' unsafe hatch, bounded by nothing.
    callable_type(
        e,
        x,
        "lbox_t",
        e.s("coroutine box"),
        [("fn", ty(e)), ("dep", ty(e))],
        lambda other: and_b(
            e,
            is_equal(e, xx(e), in_(e, "fn"), acc(e, xx(e), other, "lbox_t_m", "fn")),
            is_equal(e, xx(e), in_(e, "dep"), acc(e, xx(e), other, "lbox_t_m", "dep")),
        ),
        "lebinding",
        [
            *frame_arg_stmts(in_(e, "fn"), 2),
            *new_frame_stmts(in_(e, "fn")),
            e.let("dep_v", empty(in_(e, "dep"))),
            e.let("__bp", cv_of(e, cve_code(e, e.v("__nf")), li._lval_new(e, e.v("fp_t"), e.v("slot")))),
            e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.call(gv("dep_v"), graft(e, e.v("__bp")))))),
        ],
    )

    await_fn_def(e, x)


def await_fn_def(e, x):
    """`llvm.await_fn{resume, result}`: the `await` of any pair of functions (declared functions or function
    dependencies) over one pointer, `resume(ptr) -> i1`
    (true once complete) and `result(ptr) -> T` (read once complete), what a coroutine's `await` is over its own
    two: anything driven by polling (an executor's pending operation) is awaited like a coroutine frame. The
    functions' code (a dependency's) comes along with the value."""
    name = "llvm.await_fn"

    def field_cv(bind, key):
        return [
            e.let(bind, unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s(key)))),
            e.if_only(
                e.not_(cve_has(e, e.v(bind))),
                ret_m(e, err_cve(e, loc(e), name + ": " + key + " has no value")),
            ),
            e.if_only(
                e.not_(
                    or_b(
                        e,
                        has(e, xx(e), cve_type(e, e.v(bind)), "lfdep_m"),
                        and_b(
                            e,
                            has(e, xx(e), cve_type(e, e.v(bind)), "lgtype_m"),
                            has(e, xx(e), acc(e, xx(e), cve_type(e, e.v(bind)), "lgtype_m", "base"), "lfn"),
                        ),
                    )
                ),
                ret_m(e, err_cve(e, loc(e), name + ": " + key + " must be a function")),
            ),
        ]

    const_fn(
        e,
        x,
        "await_fn_b",
        name,
        body(
            e,
            e.let("argv", a(e, "argument")),
            e.if_only(
                e.not_(cve_has(e, e.v("argv"))),
                ret_m(e, err_cve(e, loc(e), name + ": argument has no value")),
            ),
            e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
            e.if_only(
                e.not_(e.fld(e.v("rk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), name + ": argument must be {resume, result}")),
            ),
            e.let(
                "fields",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("rk"), "value"),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, e.v("argv")))),
                ),
            ),
            *field_cv("resume_cv", "resume"),
            *field_cv("result_cv", "result"),
            e.let("out", li._insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("resume_cv"))),
            append_code(e, e.v("out"), cve_code(e, e.v("result_cv"))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        li._code_of(e, e.v("out")),
                        _empty(
                            e,
                            e.mb.as_(
                                mk(
                                    e,
                                    "lawait_t",
                                    p("resume", cve_type(e, e.v("resume_cv"))),
                                    p("result", cve_type(e, e.v("result_cv"))),
                                ),
                                ty(e),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def result_t(e):
    """`coro_at`'s result: the frame type, the four functions' symbols and their types."""
    return e.rec(
        p("frame_t", ty(e)),
        p("init", str_(e)),
        p("resume", str_(e)),
        p("destroy", str_(e)),
        p("result", str_(e)),
        p("init_t", ty(e)),
        p("resume_t", ty(e)),
        p("destroy_t", ty(e)),
        p("result_t", ty(e)),
        p("throws", bool_t(e)),
        p("returns", bool_t(e)),
        p("params", e.list_type(ty(e))),
        p("ret", ty(e)),
    )


def fn_t(e, params, ret, throws):
    return mk(e, "lt_fn", p("params", params), p("ret", ret), p("varargs", e.b(False)), p("throws", throws))


def split_tail(e, rt):
    """`coro_at`'s end (after the body compile: `out` its instructions, `pre` the parameter stores, `sig` the
    parameter signature, `sstart` the first slot index, `glue0` the start's drop glue, `throws` the coroutine's
    exception type, `suspends` the drop glue by suspension): the frame type, the functions defined."""
    loc_ = e.v("loc")
    i32 = e.v("i32")
    i1 = e.v("i1")
    m = outer(e)
    lval_t = _lval_t(e)
    int_box = e.mb.types_int_box()

    def lvi32(s):
        return li._lval_new(e, i32, s)

    def lvi1(s):
        return li._lval_new(e, i1, s)

    def gep(res, idx, pointee):
        """The address of the frame field `idx` (of type `pointee`) as the register `res`."""
        return li._inst(
            e,
            loc_,
            "gep",
            p("res", li._lval_new(e, mk(e, "lt_ptr", p("pointee", pointee)), res)),
            p("base", e.v("frame_t")),
            p("ptr", e.s(FRAME)),
            p("idx", e.list_new(lval_t, lvi32(e.s("0")), lvi32(idx))),
        )

    def store(val, ptr):
        return li._store_inst(e, loc_, val, ptr)

    def load(res, ty_, ptr):
        return li._load_inst(e, loc_, res, ty_, ptr)

    def ret_i(val_opt):
        return li._inst(e, loc_, "ret", p("val", val_opt))

    def ret_void():
        return ret_i(e.opt_none(lval_t))

    def ret_bool(s):
        return ret_i(e.opt_some(lval_t, lvi1(e.s(s))))

    def cmp_eq(res, a_, b_):
        return li._inst(e, loc_, "cmp", p("res", lvi1(res)), p("op", e.s("icmp eq")), p("a", a_), p("b", b_))

    def condbr(c, t_, f_):
        return li._inst_bare(e, "condbr", p("cond", c), p("t", t_), p("f", f_))

    def case(n, label_):
        return e.rec(p("n", n), p("label", label_))

    def switch(val, default, cases):
        return li._inst_bare(e, "switch", p("val", val), p("default", default), p("cases", cases))

    def label(name):
        return li._label_inst(e, name)

    def trap():
        return mk(
            e, "linst", p("k", e.call(e.lower_v("li_trap"), e.tup())), p("loc", e.opt_some(target_mb.loc_t(e), loc_))
        )

    def uses(i):
        return hf(e, "h_coro_uses", i)

    def mems(i):
        return hf(e, "h_coro_mems", i)

    def escapes(i):
        return hf(e, "h_coro_escapes", i)

    def def_of(i):
        return hf(e, "h_coro_def", i)

    def subst(i, mp):
        return hf_rec(e, "h_coro_subst", p("inst", i), p("map", mp))

    def field(k, ty_):
        return mk(e, "lfield", p("key", e.mb.as_(k, e.mb.types_constkey())), p("ty", ty_))

    def kind(inst):
        return e.call_m(inst, "k", e.tup())

    def mget_int(mp, k):
        return e.mb.as_(e.call_m(mp, "get", k), e.mb.types_int())

    def mput(mp, k, v):
        return e.call_m(mp, "put", e.tup(k, v))

    def mhas(mp, k):
        return e.call_m(mp, "has", k)

    def mget(mp, k):
        return e.call_m(mp, "get", k)

    def mark(mp, k):
        return mput(mp, k, e.int_of(0))

    def cnt(name):
        return e.fld(e.v(name), "v")

    def lget(lst, i):
        return e.call_m(lst, "get", i)

    def llen(lst):
        return e.fld(lst, "len")

    def fresh():
        return li._fresh(e, m)

    def fresh_label():
        return li._fresh_label(e, m)

    def sus_n(q):
        """The state number of the `suspend` instruction matched as `q`."""
        return to_str(e, e.fld(e.v(q), "n"))

    def glue_insts(n_str):
        return hf(e, "h_insts", mget(e.v("suspends"), n_str))

    def for_range(label_, i_name, n_expr, *stmts):
        """Statements: `stmts` for `i_name` (a counter) from 0 below `n_expr`."""
        return [
            count_let(e, i_name),
            e.mb.labeled(
                label_,
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(cnt(i_name), n_expr), e.mb.return_label(label_)),
                        *stmts,
                        e.incr(cnt(i_name)),
                    )
                ),
            ),
        ]

    def blk_key(b):
        return to_str(e, b)

    def push_blk(lst_name, name, b):
        """Statement: the block `b` appended to the list of `name` in the map `lst_name` (made on first use)."""
        return e.seq(
            e.if_only(e.not_(mhas(e.v(lst_name), name)), mput(e.v(lst_name), name, e.list_new(int_t_(e)))),
            push(e, mget(e.v(lst_name), name), b),
        )

    def edge(from_b, to_lbl):
        return e.seq(push(e, e.v("efrom"), from_b), push(e, e.v("eto"), to_lbl))

    def define(name, ret, sig, insts, allocas):
        return e.call_m(
            m,
            "define_fn",
            e.rec(
                p("name", name),
                p("ret", ret),
                p("sig", sig),
                p("insts", insts),
                p("allocas", allocas),
                p("loc", loc_),
                p("public", e.b(False)),
                p("attrs", e.dstr("")),
            ),
        )

    def prologue(rout, sfx):
        """Statements: onto `rout`, the frame field addresses (a slot's under its own name, so the body and the
        glue stand; `stp<sfx>` the state's, `rsp<sfx>` the result's, `stv<sfx>` the state loaded, `fp<sfx>` a
        field's address by name)."""
        fp, stp, rsp, stv = "fp" + sfx, "stp" + sfx, "rsp" + sfx, "stv" + sfx
        return [
            e.let(fp, e.map_new(str_(e), str_(e))),
            e.foreach(
                e.v("fidx"),
                "fe",
                e.seq(
                    e.let("fk", e.fld(e.v("fe"), "key")),
                    e.let("fv", to_str(e, e.mb.as_(e.fld(e.v("fe"), "value"), e.mb.types_int()))),
                    e.if_else(
                        mhas(e.v("def_ty"), e.v("fk")),
                        e.seq(
                            e.let("g", fresh()),
                            push(e, rout, gep(e.v("g"), e.v("fv"), mget(e.v("fty"), e.v("fk")))),
                            mput(e.v(fp), e.v("fk"), e.v("g")),
                        ),
                        e.seq(
                            push(e, rout, gep(e.v("fk"), e.v("fv"), mget(e.v("fty"), e.v("fk")))),
                            mput(e.v(fp), e.v("fk"), e.v("fk")),
                        ),
                    ),
                ),
            ),
            e.let(stp, fresh()),
            push(e, rout, gep(e.v(stp), e.s("0"), i32)),
            e.let(rsp, e.if_else(e.v("is_void"), e.opt_none(str_(e)), e.opt_some(str_(e), fresh()))),
            e.if_only(
                e.fld(e.v(rsp), "is_some"),
                push(e, rout, gep(e.fld(e.v(rsp), "value"), to_str(e, cnt("ridx")), e.v("fret"))),
            ),
            e.let(stv, fresh()),
            push(e, rout, load(e.v(stv), i32, e.v(stp))),
        ]

    def param_places(rout, sfx):
        """Statements: onto `rout`, the registers the parameter stores (`pre`) define: the places of an aggregate
        parameter's parts, addresses over its slot (which the prologue gives under its own name), that the body and
        the glue use; `init` alone holds the stores."""
        return [
            e.foreach(
                e.v("pre"),
                "pp" + sfx,
                e.if_only(e.fld(def_of(e.v("pp" + sfx)), "is_some"), push(e, rout, e.v("pp" + sfx))),
            )
        ]

    def dispatch(rout, stv, lfinished, lstart, labels, ltrap, sfx):
        """Statements: onto `rout`, the switch on the state `stv`: -1 and -2 to `lfinished`, 0 to `lstart`, each
        suspension's number to its label in `labels`, anything else to `ltrap`."""
        cases = "cases" + sfx
        return [
            e.let(cases, e.list_new(e.rec(p("n", str_(e)), p("label", str_(e))))),
            push(e, e.v(cases), case(e.s(STATE_DONE), lfinished)),
            push(e, e.v(cases), case(e.s(STATE_GONE), lfinished)),
            push(e, e.v(cases), case(e.s("0"), lstart)),
            e.foreach(
                e.v("sus"), "sn" + sfx, push(e, e.v(cases), case(e.v("sn" + sfx), mget(labels, e.v("sn" + sfx))))
            ),
            push(e, rout, switch(lvi32(e.v(stv)), ltrap, e.v(cases))),
            push(e, rout, label(ltrap)),
            push(e, rout, trap()),
        ]

    out = e.v("out")
    return [
        e.let("i32", li._int_ty(e, "i32")),
        e.let("i1", li._int_ty(e, "i1")),
        # The function's slots from `sstart` (the parameters' first).
        e.let("slot_ty", e.map_new(str_(e), ty(e))),
        e.let("slot_names", e.list_new(str_(e))),
        e.let("pslots", e.list_new(str_(e))),
        count_let(e, "si"),
        e.foreach(
            in_(e, "slots"),
            "s0",
            e.seq(
                e.if_only(
                    e.mb.operator_ge(cnt("si"), cnt("sstart")),
                    e.seq(
                        e.let("sn", e.call_m(e.v("s0"), "name", e.tup())),
                        push(e, e.v("slot_names"), e.v("sn")),
                        mput(e.v("slot_ty"), e.v("sn"), e.call_m(e.v("s0"), "ty", e.tup())),
                        e.if_only(
                            e.mb.operator_lt(e.mb.operator_sub(cnt("si"), cnt("sstart")), e.fld(a(e, "params"), "len")),
                            push(e, e.v("pslots"), e.v("sn")),
                        ),
                    ),
                ),
                e.incr(cnt("si")),
            ),
        ),
        # One pass over the body: the block of each instruction (a label or a suspension opens one; `iblk`), the
        # control-flow edges (`efrom`/`eto` by label, `ffrom` a fall-through into the next block, `sfrom` a
        # suspension into the next block), the registers defined (typed, by block: `def_ty`/`def_blk`) and their
        # use blocks (`use_blks`), the slots' access blocks (`mem_blks`) and those whose address escapes
        # (`escaped`), and per suspension the registers (`glue_regs`) and slots (`glue_slots`) its glue reads.
        e.let("def_ty", e.map_new(str_(e), ty(e))),
        e.let("def_blk", e.map_new(str_(e), int_box)),
        e.let("use_blks", e.map_new(str_(e), e.list_type(int_t_(e)))),
        e.let("mem_blks", e.map_new(str_(e), e.list_type(int_t_(e)))),
        e.let("escaped", e.map_new(str_(e), int_box)),
        e.let("glue_regs", e.map_new(str_(e), e.list_type(str_(e)))),
        e.let("glue_slots", e.map_new(str_(e), int_box)),
        e.let("iblk", e.list_new(int_t_(e))),
        e.let("lbl_blk", e.map_new(str_(e), int_box)),
        e.let("efrom", e.list_new(int_t_(e))),
        e.let("eto", e.list_new(str_(e))),
        e.let("ffrom", e.list_new(int_t_(e))),
        e.let("sfrom", e.list_new(int_t_(e))),
        count_let(e, "blk"),
        e.let("open", e.rec(p("v", e.int_of(1)))),
        e.let("sus", e.list_new(str_(e))),
        e.foreach(
            out,
            "i0",
            e.seq(
                e.match_of(
                    kind(e.v("i0")),
                    "q",
                    e.seq(),
                    p(
                        "label",
                        e.seq(
                            e.if_only(e.eq(cnt("open"), e.int_of(1)), push(e, e.v("ffrom"), cnt("blk"))),
                            e.incr(cnt("blk")),
                            mput(e.v("lbl_blk"), e.fld(e.v("q"), "name"), cnt("blk")),
                            e.mb.set(cnt("open"), e.int_of(1)),
                        ),
                    ),
                ),
                push(e, e.v("iblk"), cnt("blk")),
                e.foreach(
                    escapes(e.v("i0")),
                    "u",
                    e.if_else(
                        mhas(e.v("def_blk"), e.v("u")),
                        push_blk("use_blks", e.v("u"), cnt("blk")),
                        e.if_only(mhas(e.v("slot_ty"), e.v("u")), mark(e.v("escaped"), e.v("u"))),
                    ),
                ),
                e.foreach(
                    mems(e.v("i0")),
                    "mu",
                    e.if_else(
                        mhas(e.v("def_blk"), e.v("mu")),
                        push_blk("use_blks", e.v("mu"), cnt("blk")),
                        e.if_only(mhas(e.v("slot_ty"), e.v("mu")), push_blk("mem_blks", e.v("mu"), cnt("blk"))),
                    ),
                ),
                e.match_of(
                    kind(e.v("i0")),
                    "q",
                    e.seq(),
                    p("br", e.seq(edge(cnt("blk"), e.fld(e.v("q"), "name")), e.mb.set(cnt("open"), e.int_of(0)))),
                    p(
                        "condbr",
                        e.seq(
                            edge(cnt("blk"), e.fld(e.v("q"), "t")),
                            edge(cnt("blk"), e.fld(e.v("q"), "f")),
                            e.mb.set(cnt("open"), e.int_of(0)),
                        ),
                    ),
                    p(
                        "switch",
                        e.seq(
                            edge(cnt("blk"), e.fld(e.v("q"), "default")),
                            e.foreach(e.fld(e.v("q"), "cases"), "sc", edge(cnt("blk"), e.fld(e.v("sc"), "label"))),
                            e.mb.set(cnt("open"), e.int_of(0)),
                        ),
                    ),
                    p("ret", e.mb.set(cnt("open"), e.int_of(0))),
                    p("throw", e.mb.set(cnt("open"), e.int_of(0))),
                    p("trap", e.mb.set(cnt("open"), e.int_of(0))),
                    p(
                        "suspend",
                        e.seq(
                            e.let("n", sus_n("q")),
                            push(e, e.v("sus"), e.v("n")),
                            mput(e.v("glue_regs"), e.v("n"), e.list_new(str_(e))),
                            e.let("glue_seen", e.map_new(str_(e), int_box)),
                            e.foreach(
                                glue_insts(e.v("n")),
                                "gi",
                                e.seq(
                                    e.foreach(
                                        uses(e.v("gi")),
                                        "gu",
                                        e.if_else(
                                            mhas(e.v("def_blk"), e.v("gu")),
                                            e.if_only(
                                                e.not_(mhas(e.v("glue_seen"), e.v("gu"))),
                                                e.seq(
                                                    mark(e.v("glue_seen"), e.v("gu")),
                                                    push(e, mget(e.v("glue_regs"), e.v("n")), e.v("gu")),
                                                ),
                                            ),
                                            e.if_only(
                                                mhas(e.v("slot_ty"), e.v("gu")), mark(e.v("glue_slots"), e.v("gu"))
                                            ),
                                        ),
                                    ),
                                    e.foreach(
                                        escapes(e.v("gi")),
                                        "ge",
                                        e.if_only(mhas(e.v("slot_ty"), e.v("ge")), mark(e.v("escaped"), e.v("ge"))),
                                    ),
                                ),
                            ),
                            push(e, e.v("sfrom"), cnt("blk")),
                            e.incr(cnt("blk")),
                            e.mb.set(cnt("open"), e.int_of(1)),
                        ),
                    ),
                ),
                e.let("d0", def_of(e.v("i0"))),
                e.if_only(
                    e.fld(e.v("d0"), "is_some"),
                    e.seq(
                        e.let("dr", li._lv_ref(e, e.fld(e.v("d0"), "value"))),
                        mput(e.v("def_ty"), e.v("dr"), li._lv_ty(e, e.fld(e.v("d0"), "value"))),
                        mput(e.v("def_blk"), e.v("dr"), cnt("blk")),
                    ),
                ),
            ),
        ),
        e.let("nblk", e.mb.operator_add(cnt("blk"), e.int_of(1))),
        # The successors of each block (`succ`), and those through a suspension (`ssucc`).
        e.let("succ", e.map_new(str_(e), e.list_type(int_t_(e)))),
        e.let("ssucc", e.map_new(str_(e), e.list_type(int_t_(e)))),
        *for_range(
            "rb",
            "bi",
            e.v("nblk"),
            mput(e.v("succ"), blk_key(cnt("bi")), e.list_new(int_t_(e))),
            mput(e.v("ssucc"), blk_key(cnt("bi")), e.list_new(int_t_(e))),
        ),
        *for_range(
            "re",
            "ei",
            llen(e.v("efrom")),
            push(
                e,
                mget(e.v("succ"), blk_key(lget(e.v("efrom"), cnt("ei")))),
                mget_int(e.v("lbl_blk"), lget(e.v("eto"), cnt("ei"))),
            ),
        ),
        e.foreach(
            e.v("ffrom"),
            "fb",
            push(e, mget(e.v("succ"), blk_key(e.v("fb"))), e.mb.operator_add(e.v("fb"), e.int_of(1))),
        ),
        e.foreach(
            e.v("sfrom"),
            "sb",
            push(e, mget(e.v("ssucc"), blk_key(e.v("sb"))), e.mb.operator_add(e.v("sb"), e.int_of(1))),
        ),
        # `sreach`: by block, the blocks reachable from it through at least one suspension (a search over
        # (block, suspended) states).
        e.let("sreach", e.map_new(str_(e), e.map_type(str_(e), int_box))),
        *for_range(
            "rd",
            "di",
            e.v("nblk"),
            e.let("reach", e.map_new(str_(e), int_box)),
            e.let("vis", e.map_new(str_(e), int_box)),
            e.let("wb", e.list_new(int_t_(e))),
            e.let("wf", e.list_new(int_t_(e))),
            e.foreach(
                mget(e.v("succ"), blk_key(cnt("di"))),
                "s1",
                e.seq(push(e, e.v("wb"), e.v("s1")), push(e, e.v("wf"), e.int_of(0))),
            ),
            e.foreach(
                mget(e.v("ssucc"), blk_key(cnt("di"))),
                "s2",
                e.seq(push(e, e.v("wb"), e.v("s2")), push(e, e.v("wf"), e.int_of(1))),
            ),
            *for_range(
                "rw",
                "wi",
                llen(e.v("wb")),
                e.let("b", lget(e.v("wb"), cnt("wi"))),
                e.let("f", lget(e.v("wf"), cnt("wi"))),
                e.let("vk", e.cat(blk_key(e.v("b")), e.s(":"), to_str(e, e.v("f")))),
                e.if_only(
                    e.not_(mhas(e.v("vis"), e.v("vk"))),
                    e.seq(
                        mark(e.v("vis"), e.v("vk")),
                        e.if_only(e.eq(e.v("f"), e.int_of(1)), mark(e.v("reach"), blk_key(e.v("b")))),
                        e.foreach(
                            mget(e.v("succ"), blk_key(e.v("b"))),
                            "s3",
                            e.seq(push(e, e.v("wb"), e.v("s3")), push(e, e.v("wf"), e.v("f"))),
                        ),
                        e.foreach(
                            mget(e.v("ssucc"), blk_key(e.v("b"))),
                            "s4",
                            e.seq(push(e, e.v("wb"), e.v("s4")), push(e, e.v("wf"), e.int_of(1))),
                        ),
                    ),
                ),
            ),
            mput(e.v("sreach"), blk_key(cnt("di")), e.v("reach")),
        ),
        # The registers kept in the frame (`cross`): used in another block reachable from the definition's through
        # a suspension (a use in the definition's own block follows the definition on a straight line, whichever
        # way the block was entered), or read by drop glue.
        e.let("cross", e.map_new(str_(e), int_box)),
        e.foreach(
            e.v("def_blk"),
            "de",
            e.seq(
                e.let("dn", e.fld(e.v("de"), "key")),
                e.let("db", e.mb.as_(e.fld(e.v("de"), "value"), e.mb.types_int())),
                e.let("dreach", mget(e.v("sreach"), blk_key(e.v("db")))),
                e.if_only(
                    mhas(e.v("use_blks"), e.v("dn")),
                    e.foreach(
                        mget(e.v("use_blks"), e.v("dn")),
                        "ub",
                        e.if_only(
                            and_b(e, e.not_(e.eq(e.v("ub"), e.v("db"))), mhas(e.v("dreach"), blk_key(e.v("ub")))),
                            mark(e.v("cross"), e.v("dn")),
                        ),
                    ),
                ),
            ),
        ),
        e.foreach(
            e.v("glue_regs"),
            "gre",
            e.foreach(e.fld(e.v("gre"), "value"), "gr", mark(e.v("cross"), e.v("gr"))),
        ),
        # The start's glue (the parameters' drops, `destroy` at state 0) reads slots too, as each suspension's does.
        e.foreach(
            hf(e, "h_insts", e.v("glue0")),
            "g0",
            e.seq(
                e.foreach(
                    uses(e.v("g0")),
                    "g0u",
                    e.if_only(mhas(e.v("slot_ty"), e.v("g0u")), mark(e.v("glue_slots"), e.v("g0u"))),
                ),
                e.foreach(
                    escapes(e.v("g0")),
                    "g0e",
                    e.if_only(mhas(e.v("slot_ty"), e.v("g0e")), mark(e.v("escaped"), e.v("g0e"))),
                ),
            ),
        ),
        # The slots kept in the frame (`fslots`): the parameters', those accessed in a block reachable from another
        # access's through a suspension, those whose address escapes, those the glue (any state's) reads.
        e.let("fslots", e.map_new(str_(e), int_box)),
        e.foreach(e.v("pslots"), "ps0", mark(e.v("fslots"), e.v("ps0"))),
        e.foreach(e.v("escaped"), "es", mark(e.v("fslots"), e.fld(e.v("es"), "key"))),
        e.foreach(e.v("glue_slots"), "gs", mark(e.v("fslots"), e.fld(e.v("gs"), "key"))),
        e.foreach(
            e.v("mem_blks"),
            "me",
            e.seq(
                e.let("mn", e.fld(e.v("me"), "key")),
                e.foreach(
                    e.fld(e.v("me"), "value"),
                    "ma",
                    e.foreach(
                        e.fld(e.v("me"), "value"),
                        "mb",
                        e.if_only(
                            mhas(mget(e.v("sreach"), blk_key(e.v("ma"))), blk_key(e.v("mb"))),
                            mark(e.v("fslots"), e.v("mn")),
                        ),
                    ),
                ),
            ),
        ),
        # The frame: state, the frame slots (the parameters' first), the registers kept across, the result;
        # `fidx` the field index by slot or register name. The other slots are `resume`'s allocas.
        e.let("fields", e.list_new(lt(e, "lfield"))),
        push(e, e.v("fields"), field(e.s("state"), i32)),
        e.let("fidx", e.map_new(str_(e), int_box)),
        e.let("fty", e.map_new(str_(e), ty(e))),
        count_let(e, "fi"),
        e.incr(cnt("fi")),
        e.let("rallocas", e.list_new(lt(e, "lalloca"))),
        e.foreach(
            e.v("slot_names"),
            "sn1",
            e.if_else(
                mhas(e.v("fslots"), e.v("sn1")),
                e.seq(
                    push(e, e.v("fields"), field(e.v("sn1"), mget(e.v("slot_ty"), e.v("sn1")))),
                    mput(e.v("fidx"), e.v("sn1"), cnt("fi")),
                    mput(e.v("fty"), e.v("sn1"), mget(e.v("slot_ty"), e.v("sn1"))),
                    e.incr(cnt("fi")),
                ),
                push(
                    e,
                    e.v("rallocas"),
                    mk(e, "lalloca", p("name", e.v("sn1")), p("ty", mget(e.v("slot_ty"), e.v("sn1")))),
                ),
            ),
        ),
        e.foreach(
            e.v("cross"),
            "ce",
            e.seq(
                e.let("cr", e.fld(e.v("ce"), "key")),
                push(e, e.v("fields"), field(e.v("cr"), mget(e.v("def_ty"), e.v("cr")))),
                mput(e.v("fidx"), e.v("cr"), cnt("fi")),
                mput(e.v("fty"), e.v("cr"), mget(e.v("def_ty"), e.v("cr"))),
                e.incr(cnt("fi")),
            ),
        ),
        count_let(e, "ridx"),
        e.if_only(
            e.not_(e.v("is_void")),
            e.seq(
                e.mb.set(cnt("ridx"), cnt("fi")),
                push(e, e.v("fields"), field(e.s("result"), e.v("fret"))),
                e.incr(cnt("fi")),
            ),
        ),
        e.let(
            "frame_t",
            mk(e, "lt_frame", p("name", e.cat(e.v("fname"), e.s(".frame"))), p("fields", e.v("fields"))),
        ),
        e.let("fr_ptr_t", mk(e, "lt_ptr", p("pointee", e.v("frame_t")))),
        # The label after each suspension, by its state number.
        e.let("rl", e.map_new(str_(e), str_(e))),
        e.foreach(e.v("sus"), "sn0", mput(e.v("rl"), e.v("sn0"), fresh_label())),
        # resume: the field addresses, the dispatch, the body.
        e.let("rout", li._insts_new(e)),
        *prologue(e.v("rout"), ""),
        *param_places(e.v("rout"), "r"),
        e.let("ldone", fresh_label()),
        e.let("l0", fresh_label()),
        e.let("ltrap", fresh_label()),
        *dispatch(e.v("rout"), "stv", e.v("ldone"), e.v("l0"), e.v("rl"), e.v("ltrap"), "r"),
        push(e, e.v("rout"), label(e.v("ldone"))),
        push(e, e.v("rout"), ret_bool("true")),
        push(e, e.v("rout"), label(e.v("l0"))),
        count_let(e, "ii"),
        e.foreach(
            out,
            "i1x",
            e.seq(
                e.let("cb", lget(e.v("iblk"), cnt("ii"))),
                e.incr(cnt("ii")),
                # A register kept in the frame is stored after its definition and reloaded before each use outside
                # its definition's block.
                e.let("sm", e.map_new(str_(e), str_(e))),
                e.foreach(
                    uses(e.v("i1x")),
                    "u2",
                    e.if_only(
                        and_b(
                            e,
                            mhas(e.v("cross"), e.v("u2")),
                            e.not_(e.eq(mget_int(e.v("def_blk"), e.v("u2")), e.v("cb"))),
                        ),
                        e.if_only(
                            e.not_(mhas(e.v("sm"), e.v("u2"))),
                            e.seq(
                                e.let("ld", fresh()),
                                push(
                                    e,
                                    e.v("rout"),
                                    load(e.v("ld"), mget(e.v("def_ty"), e.v("u2")), mget(e.v("fp"), e.v("u2"))),
                                ),
                                mput(e.v("sm"), e.v("u2"), e.v("ld")),
                            ),
                        ),
                    ),
                ),
                e.let("i2", subst(e.v("i1x"), e.v("sm"))),
                e.match_of(
                    kind(e.v("i2")),
                    "q",
                    e.seq(
                        push(e, e.v("rout"), e.v("i2")),
                        e.let("d2", def_of(e.v("i2"))),
                        e.if_only(
                            e.fld(e.v("d2"), "is_some"),
                            e.seq(
                                e.let("d2r", li._lv_ref(e, e.fld(e.v("d2"), "value"))),
                                e.if_only(
                                    mhas(e.v("cross"), e.v("d2r")),
                                    push(e, e.v("rout"), store(e.fld(e.v("d2"), "value"), mget(e.v("fp"), e.v("d2r")))),
                                ),
                            ),
                        ),
                    ),
                    p(
                        "suspend",
                        e.seq(
                            push(e, e.v("rout"), store(lvi32(sus_n("q")), e.v("stp"))),
                            push(e, e.v("rout"), ret_bool("false")),
                            push(e, e.v("rout"), label(mget(e.v("rl"), sus_n("q")))),
                        ),
                    ),
                    p(
                        "ret",
                        e.seq(
                            e.if_only(
                                e.fld(e.v("q"), "val", "is_some"),
                                push(
                                    e,
                                    e.v("rout"),
                                    store(e.fld(e.v("q"), "val", "value"), e.fld(e.v("rsp"), "value")),
                                ),
                            ),
                            push(e, e.v("rout"), store(lvi32(e.s(STATE_DONE)), e.v("stp"))),
                            push(e, e.v("rout"), ret_bool("true")),
                        ),
                    ),
                    # The body's exception leaves through `resume`: the frame is finished without a result.
                    p(
                        "throw",
                        e.seq(
                            push(e, e.v("rout"), store(lvi32(e.s(STATE_GONE)), e.v("stp"))),
                            push(e, e.v("rout"), e.v("i2")),
                        ),
                    ),
                ),
            ),
        ),
        e.let("resume_t", fn_t(e, e.list_new(ty(e), e.v("fr_ptr_t")), i1, e.v("throws"))),
        e.let("resume_abi", exc.abi_ret(e, e.v("ctx"), i1, e.v("throws"))),
        define(
            e.cat(e.v("fname"), e.s(".resume")),
            e.v("resume_abi"),
            e.list_new(str_(e), e.s("ptr " + FRAME)),
            hf_rec(
                e,
                "h_fn_exits",
                p("mod", m),
                p("loc", loc_),
                p("insts", e.v("rout")),
                p("abi", e.v("resume_abi")),
                p("throws", e.v("throws")),
                p("is_void", e.b(False)),
            ),
            e.v("rallocas"),
        ),
        # destroy: the dispatch on the state to that suspension's drop glue (the start's: the parameters'), the
        # registers the glue reads loaded there, then the state -2; a finished frame needs nothing.
        e.let("dout", li._insts_new(e)),
        *prologue(e.v("dout"), "d"),
        *param_places(e.v("dout"), "d"),
        e.let("lnothing", fresh_label()),
        e.let("l0d", fresh_label()),
        e.let("ltrapd", fresh_label()),
        e.let("dl", e.map_new(str_(e), str_(e))),
        e.foreach(e.v("sus"), "sn2", mput(e.v("dl"), e.v("sn2"), fresh_label())),
        *dispatch(e.v("dout"), "stvd", e.v("lnothing"), e.v("l0d"), e.v("dl"), e.v("ltrapd"), "d"),
        push(e, e.v("dout"), label(e.v("lnothing"))),
        push(e, e.v("dout"), ret_void()),
        push(e, e.v("dout"), label(e.v("l0d"))),
        append_code(e, e.v("dout"), e.v("glue0")),
        push(e, e.v("dout"), store(lvi32(e.s(STATE_GONE)), e.v("stpd"))),
        push(e, e.v("dout"), ret_void()),
        e.foreach(
            e.v("sus"),
            "sn4",
            e.seq(
                push(e, e.v("dout"), label(mget(e.v("dl"), e.v("sn4")))),
                e.let("gm", e.map_new(str_(e), str_(e))),
                e.foreach(
                    mget(e.v("glue_regs"), e.v("sn4")),
                    "gr2",
                    e.seq(
                        e.let("gl", fresh()),
                        push(
                            e,
                            e.v("dout"),
                            load(e.v("gl"), mget(e.v("def_ty"), e.v("gr2")), mget(e.v("fpd"), e.v("gr2"))),
                        ),
                        mput(e.v("gm"), e.v("gr2"), e.v("gl")),
                    ),
                ),
                e.foreach(glue_insts(e.v("sn4")), "gi2", push(e, e.v("dout"), subst(e.v("gi2"), e.v("gm")))),
                push(e, e.v("dout"), store(lvi32(e.s(STATE_GONE)), e.v("stpd"))),
                push(e, e.v("dout"), ret_void()),
            ),
        ),
        define(
            e.cat(e.v("fname"), e.s(".destroy")),
            mk_arg(e, "lt_void", e.tup()),
            e.list_new(str_(e), e.s("ptr " + FRAME)),
            e.v("dout"),
            e.list_new(lt(e, "lalloca")),
        ),
        # init: the parameters into their frame slots, the state 0.
        e.let("iout", li._insts_new(e)),
        e.foreach(
            e.v("pslots"),
            "ps",
            push(
                e, e.v("iout"), gep(e.v("ps"), to_str(e, mget_int(e.v("fidx"), e.v("ps"))), mget(e.v("fty"), e.v("ps")))
            ),
        ),
        e.foreach(e.v("pre"), "p0", push(e, e.v("iout"), e.v("p0"))),
        e.let("stp2", fresh()),
        push(e, e.v("iout"), gep(e.v("stp2"), e.s("0"), i32)),
        push(e, e.v("iout"), store(lvi32(e.s("0")), e.v("stp2"))),
        push(e, e.v("iout"), ret_void()),
        e.let("isig", e.list_new(str_(e), e.s("ptr " + FRAME))),
        e.foreach(e.v("sig"), "sg", push(e, e.v("isig"), e.v("sg"))),
        define(
            e.cat(e.v("fname"), e.s(".init")),
            mk_arg(e, "lt_void", e.tup()),
            e.v("isig"),
            e.v("iout"),
            e.list_new(lt(e, "lalloca")),
        ),
        # result: the result of a frame at state -1 moved out (the state -2 after); any other state is a trap.
        e.let("qout", li._insts_new(e)),
        e.let("qsp", fresh()),
        push(e, e.v("qout"), gep(e.v("qsp"), e.s("0"), i32)),
        e.let("qst", fresh()),
        push(e, e.v("qout"), load(e.v("qst"), i32, e.v("qsp"))),
        e.let("qc", fresh()),
        push(e, e.v("qout"), cmp_eq(e.v("qc"), lvi32(e.v("qst")), lvi32(e.s(STATE_DONE)))),
        e.let("lq", fresh_label()),
        e.let("lqt", fresh_label()),
        push(e, e.v("qout"), condbr(lvi1(e.v("qc")), e.v("lq"), e.v("lqt"))),
        push(e, e.v("qout"), label(e.v("lqt"))),
        push(e, e.v("qout"), trap()),
        push(e, e.v("qout"), label(e.v("lq"))),
        push(e, e.v("qout"), store(lvi32(e.s(STATE_GONE)), e.v("qsp"))),
        e.if_else(
            e.v("is_void"),
            push(e, e.v("qout"), ret_void()),
            e.seq(
                e.let("rp", fresh()),
                push(e, e.v("qout"), gep(e.v("rp"), to_str(e, cnt("ridx")), e.v("fret"))),
                e.let("rv", fresh()),
                push(e, e.v("qout"), load(e.v("rv"), e.v("fret"), e.v("rp"))),
                push(e, e.v("qout"), ret_i(e.opt_some(lval_t, li._lval_new(e, e.v("fret"), e.v("rv"))))),
            ),
        ),
        define(
            e.cat(e.v("fname"), e.s(".result")),
            e.v("fret"),
            e.list_new(str_(e), e.s("ptr " + FRAME)),
            e.v("qout"),
            e.list_new(lt(e, "lalloca")),
        ),
        e.let("iparams", e.list_new(ty(e), e.v("fr_ptr_t"))),
        e.foreach(e.v("ptypes"), "pt", push(e, e.v("iparams"), e.v("pt"))),
        e.let("init_ft", fn_t(e, e.v("iparams"), mk_arg(e, "lt_void", e.tup()), e.opt_none(ty(e)))),
        e.ret(
            e.eresult_ok(
                rt,
                e.rec(
                    p("frame_t", e.v("frame_t")),
                    p("init", e.cat(e.s("@"), e.v("fname"), e.s(".init"))),
                    p("resume", e.cat(e.s("@"), e.v("fname"), e.s(".resume"))),
                    p("destroy", e.cat(e.s("@"), e.v("fname"), e.s(".destroy"))),
                    p("result", e.cat(e.s("@"), e.v("fname"), e.s(".result"))),
                    p("init_t", e.v("init_ft")),
                    p("resume_t", e.v("resume_t")),
                    p(
                        "destroy_t",
                        fn_t(e, e.list_new(ty(e), e.v("fr_ptr_t")), mk_arg(e, "lt_void", e.tup()), e.opt_none(ty(e))),
                    ),
                    p("result_t", fn_t(e, e.list_new(ty(e), e.v("fr_ptr_t")), e.v("fret"), e.opt_none(ty(e)))),
                    p("throws", e.fld(e.v("throws"), "is_some")),
                    p("returns", e.not_(e.v("is_void"))),
                    p("params", e.v("ptypes")),
                    p("ret", e.v("fret")),
                ),
            )
        ),
    ]


# The functions a coroutine splits into, each a dependency of its own under `<sym>.<part>`.
DEP_PARTS = ["init", "resume", "destroy", "result"]


def co_result_t(e):
    """What `coro_fn` and `coro_dep` yield: the frame type, the four functions (`init` checked: `lco_in_t`), `new`
    (the frame constructor over `init`: `lco_new_t`), the `await`, the `call`, the coroutine's declared function type
    `ty` (its parameters, result and exception: what a library taking a coroutine reads, `llvm.h_fn_parts`) and its
    declared parameter types `params` and result type `ret` (the language-level types of its `ty`: what a library
    checking what a frame holds asks about, never the frame struct's own parts), whether it throws and returns, where
    its body is."""
    return e.rec(
        p("frame_t", ty(e)),
        *[p(part, e.mb.eval_value()) for part in DEP_PARTS],
        p("new", e.mb.eval_value()),
        p("await", e.mb.eval_value()),
        p("call", e.mb.eval_value()),
        p("ty", ty(e)),
        p("throws", bool_t(e)),
        p("returns", bool_t(e)),
        p("params", e.list_type(ty(e))),
        p("ret", ty(e)),
        p("loc", target_mb.loc_t(e)),
    )


def dep_defs(e, x):
    """`c_coro_dep{name, params, ty, body, sip}` (exported as `llvm.coro_dep`): a coroutine as dependencies, what a
    library module defines where an application's module defines a `coro_fn`. The body compiles at the definition
    into a builder of the dependency's identity (`sip` the module's SipHash cell, as `func_dep`), split as `coro_at`
    splits it; each of its four functions is a function dependency (`lfdep`) over its own cell holding that unit,
    named `<symbol>.<part>` (the symbol the identity's, `sym_of`), so a module using any of them (a spawn, an
    await, a frame allocation) links that unit and, through its needs, the frame type. The result is `coro_fn`'s
    record (`co_result_t`); the body's compile errors are the module's (`fn_module_throws`)."""
    li._fn_def(
        e,
        x,
        "c_coro_dep",
        e.rec(
            p("name", str_(e)),
            p("params", e.list_type(str_(e))),
            p("ty", ty(e)),
            p("body", e.mb.types_expr()),
            p("sip", t(e, "lcell")),
            p("fails", t(e, "lfails")),
        ),
        co_result_t(e),
    )
    target_mb.fn_module_throws(e, "c_coro_dep")

    def part_sym(part):
        return e.cat(e.v("sym"), e.s("." + part))

    def part_name(part):
        return e.cat(a(e, "name"), e.s("." + part))

    def dep_of(part, params):
        """Statements binding `d_<part>` to the dependency type over the unit `<sym>.<part>` and `v_<part>` to its
        value."""
        cid = "cid_" + part
        cell = "cell_" + part
        return [
            e.let(cid, target_mb.fresh_unique(e)),
            e.let(cell, target_mb.cell_new(e, "lcell", e.v(cid), part_name(part))),
            e.foreach(
                e.v("fs"),
                "u_" + part,
                e.if_else(
                    e.eq(e.call_m(e.v("u_" + part), "sym", e.tup()), part_sym(part)),
                    e.seq(e.call_m(e.v(cell), "set_unit", target_mb.obj_value(e, "lfunc", e.v("u_" + part))), e.seq()),
                    e.seq(),
                ),
            ),
            e.let(
                "d_" + part,
                mk(
                    e,
                    "lfdep",
                    p("id", e.v(cid)),
                    p("name", part_name(part)),
                    p("sym", part_sym(part)),
                    p("params", params),
                    p("ty", e.fld(e.v("r"), part + "_t")),
                    p("strict", e.b(False)),
                    p("cell", e.v(cell)),
                    p("sip", a(e, "sip")),
                    p("fails", a(e, "fails")),
                ),
            ),
            e.let("v_" + part, lower_wrap(e, e.v("d_" + part))),
        ]

    fn_impl(
        e,
        x,
        "c_coro_dep",
        body(
            e,
            e.let("fid", target_mb.fresh_unique(e)),
            *li._mod_new_stmts(e, e.v("fid"), a(e, "sip")),
            e.let("sym", target_mb.sym_of(e, a(e, "name"), e.v("fid"))),
            e.let(
                "r",
                module_must(
                    e,
                    e.call_m(
                        e.v("m"),
                        "coro_at",
                        e.rec(p("sym", e.v("sym")), *[p(f, a(e, f)) for f in ["name", "params", "ty", "body"]]),
                    ),
                ),
            ),
            e.let("fs", e.call_m(e.v("m"), "funcs", e.tup())),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("fs"), "len"), e.int_of(len(DEP_PARTS)))),
                e.mb.panic(e.s("c_coro_dep: a coroutine's builder holds its four units")),
            ),
            e.let("fr_params", e.list_new(str_(e), e.s("fr"))),
            e.let("init_params", e.list_new(str_(e), e.s("fr"))),
            e.foreach(a(e, "params"), "pn", push(e, e.v("init_params"), e.v("pn"))),
            *dep_of("init", e.v("init_params")),
            *dep_of("resume", e.v("fr_params")),
            *dep_of("destroy", e.v("fr_params")),
            *dep_of("result", e.v("fr_params")),
            e.ret(
                e.rec(
                    p("frame_t", e.fld(e.v("r"), "frame_t")),
                    p("init", lower_wrap(e, mk(e, "lco_in_t", p("fn", e.v("d_init"))))),
                    *[p(part, e.v("v_" + part)) for part in DEP_PARTS if part != "init"],
                    p("new", lower_wrap(e, mk(e, "lco_new_t", p("fn", e.v("d_init"))))),
                    p(
                        "await",
                        lower_wrap(e, mk(e, "lawait_t", p("resume", e.v("d_resume")), p("result", e.v("d_result")))),
                    ),
                    p(
                        "call",
                        lower_wrap(
                            e,
                            mk(
                                e,
                                "lcall_t",
                                p("init", e.v("d_init")),
                                p("resume", e.v("d_resume")),
                                p("result", e.v("d_result")),
                                p("destroy", e.v("d_destroy")),
                            ),
                        ),
                    ),
                    p("ty", a(e, "ty")),
                    p("throws", e.fld(e.v("r"), "throws")),
                    p("returns", e.fld(e.v("r"), "returns")),
                    p("params", e.fld(e.v("r"), "params")),
                    p("ret", e.fld(e.v("r"), "ret")),
                    p("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
                )
            ),
        ),
    )


def y_defs(e, y, exported, mod_t):
    """`llvm.suspend` and `llvm.coro_fn{mod, name, params, ty, body}` → `{frame_t, init, resume, destroy, result,
    await, call, new, ty, throws, returns, params, ret, loc}` (see the module docstring); `await` is the `await_t`
    value other coroutine bodies await this one with; `ty` is the declared function type, `params` and `ret` its
    declared parameter and result types, `throws` and `returns` say whether it throws and has a result, `loc` is where
    its body is (what a library checking a coroutine it takes reports errors at)."""
    exported.append("suspend")
    y.append(e.let("suspend", lower_wrap(e, lty(e, "lsuspend_t", e.tup()))))
    target_mb.fn_def(
        e,
        y,
        "llvm",
        "coro_fn",
        e.rec(
            p("mod", mod_t),
            p("name", str_(e)),
            p("params", e.list_type(str_(e))),
            p("ty", ty(e)),
            p("body", e.mb.types_expr()),
        ),
        co_result_t(e),
    )
    fn_module_throws(e, "coro_fn")
    exported.append("coro_fn")
    m = e.v("m")

    def global_t(ref, base):
        """Host expression: the global type naming the constant symbol `ref` of `base`."""
        return e.mb.as_(
            e.call(e.fld(e.lower_v("k"), "lt_global_new"), e.rec(p("ref", ref), p("base", base), p("mem", e.b(False)))),
            ty(e),
        )

    def co_in(obj, fn):
        """Host expression: the checked `init` (`lco_in_t`) or the frame constructor `new` (`lco_new_t`) over the
        global `fn`, `init`'s."""
        return lower_wrap(e, e.call(e.fld(e.lower_v("k"), obj + "_new"), e.rec(p("fn", e.v(fn)))))

    fn_impl(
        e,
        y,
        "coro_fn",
        body(
            e,
            e.let("m", e.call_m(a(e, "mod"), "m", e.tup())),
            # the coroutine's functions compile into a builder of their own; the units join the module's
            e.let("cid", e.call(e.eval_builtin("fresh_unique"), e.tup())),
            e.let("b", e.call_m(m, "child", e.v("cid"))),
            e.let(
                "r",
                module_must(
                    e,
                    e.call_m(
                        e.v("b"),
                        "coro_at",
                        e.rec(
                            p("sym", e.call_m(e.v("b"), "mint", a(e, "name"))),
                            *[p(f, a(e, f)) for f in ["name", "params", "ty", "body"]],
                        ),
                    ),
                ),
            ),
            e.foreach(e.call_m(e.v("b"), "funcs", e.tup()), "u0", e.push(e.call_m(m, "funcs", e.tup()), e.v("u0"))),
            e.let("init_g", global_t(e.fld(e.v("r"), "init"), e.fld(e.v("r"), "init_t"))),
            e.let("resume_g", global_t(e.fld(e.v("r"), "resume"), e.fld(e.v("r"), "resume_t"))),
            e.let("destroy_g", global_t(e.fld(e.v("r"), "destroy"), e.fld(e.v("r"), "destroy_t"))),
            e.let("result_g", global_t(e.fld(e.v("r"), "result"), e.fld(e.v("r"), "result_t"))),
            e.ret(
                e.rec(
                    p("frame_t", e.fld(e.v("r"), "frame_t")),
                    p("init", co_in("lco_in_t", "init_g")),
                    p("resume", e.call(e.mb.eval_lower_empty(), e.v("resume_g"))),
                    p("destroy", e.call(e.mb.eval_lower_empty(), e.v("destroy_g"))),
                    p("result", e.call(e.mb.eval_lower_empty(), e.v("result_g"))),
                    p("new", co_in("lco_new_t", "init_g")),
                    p("ty", a(e, "ty")),
                    p("throws", e.fld(e.v("r"), "throws")),
                    p("returns", e.fld(e.v("r"), "returns")),
                    p("params", e.fld(e.v("r"), "params")),
                    p("ret", e.fld(e.v("r"), "ret")),
                    p("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
                    p(
                        "await",
                        lower_wrap(
                            e,
                            e.call(
                                e.fld(e.lower_v("k"), "lawait_t_new"),
                                e.rec(p("resume", e.v("resume_g")), p("result", e.v("result_g"))),
                            ),
                        ),
                    ),
                    p(
                        "call",
                        lower_wrap(
                            e,
                            e.call(
                                e.fld(e.lower_v("k"), "lcall_t_new"),
                                e.rec(
                                    p("init", e.v("init_g")),
                                    p("resume", e.v("resume_g")),
                                    p("result", e.v("result_g")),
                                    p("destroy", e.v("destroy_g")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
