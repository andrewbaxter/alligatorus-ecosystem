"""The glsl target's statements and their control flow: labeled exits, loops and the function body layout.

A function body is a flat list of `ginst`s, by `kind`:

- `s`: a statement (`text`); `writes` names the variables it assigns.
- `decl`: a variable declaration (`text`), of the variable `label` with the type `value`.
- `if` (`if (c) {`), `else` (`} else {`), `loop` (`while (true) {`) and `close` (`}`): the block structure.
- `exit`: leaves the labeled block `label`, storing `value` (an expression) into its result variable first.
- `land`: where the labeled block `label` ends; `value` is its result's type, declared as the variable `label`.

GLSL has no labels, only `break`, `continue` and `return`, so a function body's exits are laid out (`h_resolve`) by
where their block lands. A valued return site's stub (the compiler lands each site on its own, converting its value
to the block's type there, then exits the block) is folded into the site first (`h_flow_fold`): the site's exit
becomes the stub's statements and exit. An exit landing where control falls through anyway is its store; one to the
innermost enclosing loop's label is `break`, to the label at the end of that loop's body `continue`, and to a label
landing at the end of the function the function's return. Any other block gets its body outlined into a synthetic
function:
the locals the body reads are its `in` parameters, those it writes `inout` (GLSL has no pointers or aliasing, so
copy-in/copy-out is exact), and its exits are `return` with the block's value, the call storing it. When the body
also exits blocks outside it, the function returns which label it left by (0: its own), those exits store their
values first, and the caller branches on it, each branch an exit of its own laid out the same way.
"""

from .. import target_mb as tm

from ..target_mb import (
    a,
    and_b,
    body,
    count_let,
    count_loop,
    hf,
    hf_rec,
    int_t,
    lt,
    mk,
    num,
    or_b,
    push,
    ret_m,
    str_,
    t,
    to_str,
)

TARGET = "glsl"


def _opt_str_t(e):
    return e.call(e.mb.types_option(), str_(e))


def insts_t(e):
    return e.list_type(t(e, "ginst"))


def insts_lt(e):
    """The statement list type in staged code."""
    return e.list_type(lt(e, "ginst"))


def insts_new(e):
    return e.list_new(lt(e, "ginst"))


def _str_list(e):
    return e.list_new(str_(e))


def _ginst(e, kind, text, label, value, writes):
    return mk(
        e,
        "ginst",
        e.p("kind", e.dstr(kind)),
        e.p("text", text),
        e.p("label", label),
        e.p("value", value),
        e.p("writes", writes),
    )


def _none(e):
    return e.opt_none(str_(e))


def _some(e, v):
    return e.opt_some(str_(e), v)


def inst(e, text):
    """A statement assigning no variable."""
    return _ginst(e, "s", text, _none(e), _none(e), _str_list(e))


def inst_writes(e, text, writes):
    """A statement assigning the variables `writes` (a list of names)."""
    return _ginst(e, "s", text, _none(e), _none(e), writes)


def decl_inst(e, ir, name, init=None):
    """The declaration of the variable `name` of the type `ir` (its glsl spelling), initialized to `init`."""
    text = (
        e.cat(ir, e.s(" "), name, e.s(";")) if init is None else e.cat(ir, e.s(" "), name, e.s(" = "), init, e.s(";"))
    )
    return _ginst(e, "decl", text, _some(e, name), _some(e, ir), _str_list(e))


def ctl_inst(e, kind, text):
    """A block structure statement: `if`, `else`, `loop` or `close`."""
    assert kind in ("if", "else", "loop", "close"), kind
    return _ginst(
        e,
        kind,
        e.dstr(text) if isinstance(text, str) else text,
        _none(e),
        _none(e),
        _str_list(e),
    )


def exit_inst(e, label, value):
    """An exit of the block `label` storing `value` (an option of the expression)."""
    return _ginst(e, "exit", e.dstr(""), _some(e, label), value, _str_list(e))


def land_inst(e, label, ty_ir):
    """The landing of the block `label`, its result of the type `ty_ir` (an option of its glsl spelling)."""
    return _ginst(e, "land", e.dstr(""), _some(e, label), ty_ir, _str_list(e))


def _m(e, recv, name):
    return e.call_m(recv, name, e.tup())


def _kind_is(e, x, *kinds):
    out = e.eq(_m(e, x, "kind"), e.s(kinds[0]))
    for k in kinds[1:]:
        out = or_b(e, out, e.eq(_m(e, x, "kind"), e.s(k)))
    return out


def _lbl(e, x):
    return e.fld(_m(e, x, "label"), "value")


def _get(e, lst, i):
    return e.call_m(lst, "get", i)


def _lset(e, lst, i, v):
    return e.call_m(lst, "set", e.tup(i, v))


def _cell(e, name, init):
    return e.let(name, e.rec(e.p("v", init)))


def _c(e, name):
    return e.fld(e.v(name), "v")


def _cset(e, name, v):
    return e.mb.set(_c(e, name), v)


def _int(e, n):
    return e.int_of(n)


def _add(e, x, n):
    return e.mb.operator_add(x, _int(e, n))


def _info_t(e):
    il = e.list_type(int_t(e))
    return e.rec(e.p("close", il), e.p("open", il), e.p("loop", il), e.p("region", il))


def _walk_t(e):
    return e.rec(e.p("stop", int_t(e)), e.p("lands", e.list_type(str_(e))))


def _info(e, insts):
    return hf(e, "h_flow_info", insts)


def _walk(e, insts, info, from_):
    return hf_rec(e, "h_flow_walk", e.p("insts", insts), e.p("info", info), e.p("from", from_))


def _has(e, lst, s):
    return hf_rec(e, "h_flow_has", e.p("list", lst), e.p("s", s))


def _exit_kind(e, insts, info, at):
    return hf_rec(e, "h_flow_exit_kind", e.p("insts", insts), e.p("info", info), e.p("at", at))


def _lower(e, insts, end):
    return hf_rec(e, "h_flow_lower", e.p("insts", insts), e.p("end", end))


def _end_t(e):
    return e.call(e.mb.types_option(), insts_t(e))


def _for_index(e, lst, elem, idx, *stmts):
    """`foreach elem in lst` with the cell `idx` counting from 0 (bound before)."""
    return e.seq(
        _cell(e, idx, _int(e, 0)),
        e.foreach(lst, elem, e.seq(*stmts, e.incr(_c(e, idx)))),
    )


def _alpha(e, n):
    def rng(lo, hi):
        return and_b(
            e,
            e.mb.operator_ge(n, num(e, ord(lo))),
            e.mb.operator_le(n, num(e, ord(hi))),
        )

    return or_b(e, or_b(e, rng("a", "z"), rng("A", "Z")), e.eq(n, num(e, ord("_"))))


def _digit(e, n):
    return and_b(e, e.mb.operator_ge(n, num(e, ord("0"))), e.mb.operator_le(n, num(e, ord("9"))))


def def_flow(e, x, fn_def):
    """The control flow host functions (`fn_def` defines one of the target's host functions)."""
    il_t = e.list_type(int_t(e))
    fn_def(e, x, "h_flow_ids", str_(e), e.list_type(str_(e)))
    fn_def(
        e,
        x,
        "h_flow_has",
        e.rec(e.p("list", e.list_type(str_(e))), e.p("s", str_(e))),
        e.mb.types_bool(),
    )
    fn_def(e, x, "h_flow_info", insts_t(e), _info_t(e))
    fn_def(
        e,
        x,
        "h_flow_walk",
        e.rec(e.p("insts", insts_t(e)), e.p("info", _info_t(e)), e.p("from", int_t(e))),
        _walk_t(e),
    )
    fn_def(
        e,
        x,
        "h_flow_land_at",
        e.rec(e.p("insts", insts_t(e)), e.p("label", str_(e))),
        int_t(e),
    )
    fn_def(
        e,
        x,
        "h_flow_exit_kind",
        e.rec(e.p("insts", insts_t(e)), e.p("info", _info_t(e)), e.p("at", int_t(e))),
        str_(e),
    )
    fn_def(
        e,
        x,
        "h_flow_lower",
        e.rec(e.p("insts", insts_t(e)), e.p("end", _end_t(e))),
        insts_t(e),
    )
    fn_def(e, x, "h_flow_indent", int_t(e), str_(e))
    fn_def(e, x, "h_flow_render", insts_t(e), e.list_type(str_(e)))
    fn_def(e, x, "h_flow_fold", insts_t(e), insts_t(e))
    fn_def(e, x, "h_flow_slots", insts_t(e), insts_t(e))
    fn_def(e, x, "h_flow_needs_outline", insts_t(e), int_t(e))
    mod_t = t(e, "gmod")
    fn_def(
        e,
        x,
        "h_flow_outline",
        e.rec(
            e.p("mod", mod_t),
            e.p("insts", insts_t(e)),
            e.p("params", insts_t(e)),
            e.p("at", int_t(e)),
        ),
        insts_t(e),
    )
    fn_def(
        e,
        x,
        "h_resolve",
        e.rec(
            e.p("mod", mod_t),
            e.p("insts", insts_t(e)),
            e.p("params", insts_t(e)),
            e.p("end", _end_t(e)),
        ),
        insts_t(e),
    )

    # The identifiers of a statement's text, but member names (after `.`): the variables it reads or writes.
    n = e.mb.as_(e.v("b"), int_t(e))
    finish = e.if_only(
        e.not_(e.fld(e.v("st"), "member")),
        push(e, e.v("out"), hf(e, "h_utf8", e.fld(e.v("st"), "cur"))),
    )
    tm.fn_impl(
        e,
        x,
        "h_flow_ids",
        body(
            e,
            e.let("out", _str_list(e)),
            e.let(
                "st",
                e.rec(
                    e.p("cur", e.list_new(e.mb.types_byte())),
                    e.p("mode", _int(e, 0)),
                    e.p("member", tm.dfalse(e)),
                    e.p("dot", tm.dfalse(e)),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let("al", _alpha(e, n)),
                    e.let("dg", _digit(e, n)),
                    # an identifier: continues over letters and digits
                    e.if_only(
                        e.eq(e.fld(e.v("st"), "mode"), num(e, 1)),
                        e.if_else(
                            or_b(e, e.v("al"), e.v("dg")),
                            push(e, e.fld(e.v("st"), "cur"), e.v("b")),
                            e.seq(finish, e.mb.set(e.fld(e.v("st"), "mode"), _int(e, 0))),
                        ),
                    ),
                    # a number: continues over letters, digits and `.` (`1.5e3`, `2u`)
                    e.if_only(
                        and_b(
                            e,
                            e.eq(e.fld(e.v("st"), "mode"), num(e, 2)),
                            e.not_(
                                or_b(
                                    e,
                                    or_b(e, e.v("al"), e.v("dg")),
                                    e.eq(n, num(e, ord("."))),
                                )
                            ),
                        ),
                        e.mb.set(e.fld(e.v("st"), "mode"), _int(e, 0)),
                    ),
                    e.if_only(
                        e.eq(e.fld(e.v("st"), "mode"), num(e, 0)),
                        e.if_else(
                            e.v("al"),
                            e.seq(
                                e.mb.set(e.fld(e.v("st"), "mode"), _int(e, 1)),
                                e.mb.set(
                                    e.fld(e.v("st"), "cur"),
                                    e.list_new(e.mb.types_byte(), e.v("b")),
                                ),
                                e.mb.set(e.fld(e.v("st"), "member"), e.fld(e.v("st"), "dot")),
                                e.mb.set(e.fld(e.v("st"), "dot"), tm.dfalse(e)),
                            ),
                            e.if_else(
                                e.v("dg"),
                                e.seq(
                                    e.mb.set(e.fld(e.v("st"), "mode"), _int(e, 2)),
                                    e.mb.set(e.fld(e.v("st"), "dot"), tm.dfalse(e)),
                                ),
                                e.if_else(
                                    e.eq(n, num(e, ord("."))),
                                    e.mb.set(e.fld(e.v("st"), "dot"), tm.dtrue(e)),
                                    e.if_only(
                                        e.not_(e.eq(n, num(e, ord(" ")))),
                                        e.mb.set(e.fld(e.v("st"), "dot"), tm.dfalse(e)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(e.eq(e.fld(e.v("st"), "mode"), num(e, 1)), finish),
            e.ret(e.v("out")),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_flow_has",
        body(
            e,
            e.foreach(
                a(e, "list"),
                "s0",
                e.if_only(e.eq(e.v("s0"), a(e, "s")), ret_m(e, tm.dtrue(e))),
            ),
            e.ret(tm.dfalse(e)),
        ),
    )

    # Per statement: `close` (of an `if`, `loop` or `else`: its block's `close`), `open` (of a `close`: its block's
    # `if` or `loop`), `loop` (the innermost loop enclosing it, -1 for none) and `region` (the first statement of
    # the innermost block enclosing it).
    def stack_put(lst, v):
        return e.if_else(
            e.mb.operator_lt(_c(e, "d"), _c(e, "sn")),
            _lset(e, e.v(lst), _c(e, "d"), v),
            push(e, e.v(lst), v),
        )

    tm.fn_impl(
        e,
        x,
        "h_flow_info",
        body(
            e,
            *[e.let(name, e.list_new(int_t(e))) for name in ["close", "open", "lp", "rg", "so", "se", "sl", "sr"]],
            e.foreach(
                e.v("arg"),
                "_",
                e.seq(
                    push(e, e.v("close"), _int(e, -1)),
                    push(e, e.v("open"), _int(e, -1)),
                ),
            ),
            _cell(e, "d", _int(e, 0)),
            _cell(e, "sn", _int(e, 0)),
            _cell(e, "cl", _int(e, -1)),
            _cell(e, "cr", _int(e, 0)),
            _for_index(
                e,
                e.v("arg"),
                "x0",
                "i",
                e.if_only(
                    _kind_is(e, e.v("x0"), "else"),
                    e.seq(
                        _lset(
                            e,
                            e.v("se"),
                            e.mb.operator_sub(_c(e, "d"), _int(e, 1)),
                            _c(e, "i"),
                        ),
                        _cset(e, "cr", _add(e, _c(e, "i"), 1)),
                    ),
                ),
                e.if_only(
                    _kind_is(e, e.v("x0"), "close"),
                    e.seq(
                        _cset(e, "d", e.mb.operator_sub(_c(e, "d"), _int(e, 1))),
                        e.let("o", _get(e, e.v("so"), _c(e, "d"))),
                        _lset(e, e.v("close"), e.v("o"), _c(e, "i")),
                        _lset(e, e.v("open"), _c(e, "i"), e.v("o")),
                        e.let("el", _get(e, e.v("se"), _c(e, "d"))),
                        e.if_only(
                            e.mb.operator_ge(e.v("el"), num(e, 0)),
                            _lset(e, e.v("close"), e.v("el"), _c(e, "i")),
                        ),
                        _cset(e, "cl", _get(e, e.v("sl"), _c(e, "d"))),
                        _cset(e, "cr", _get(e, e.v("sr"), _c(e, "d"))),
                    ),
                ),
                push(e, e.v("lp"), _c(e, "cl")),
                push(e, e.v("rg"), _c(e, "cr")),
                e.if_only(
                    _kind_is(e, e.v("x0"), "if", "loop"),
                    e.seq(
                        stack_put("so", _c(e, "i")),
                        stack_put("se", _int(e, -1)),
                        stack_put("sl", _c(e, "cl")),
                        stack_put("sr", _c(e, "cr")),
                        e.if_only(e.eq(_c(e, "d"), _c(e, "sn")), e.incr(_c(e, "sn"))),
                        e.incr(_c(e, "d")),
                        _cset(e, "cr", _add(e, _c(e, "i"), 1)),
                        e.if_only(_kind_is(e, e.v("x0"), "loop"), _cset(e, "cl", _c(e, "i"))),
                    ),
                ),
            ),
            e.ret(
                e.rec(
                    e.p("close", e.v("close")),
                    e.p("open", e.v("open")),
                    e.p("loop", e.v("lp")),
                    e.p("region", e.v("rg")),
                )
            ),
        ),
    )

    # From the statement `from` on, the landings control passes without running anything (it falls out of `if`
    # branches, not loop bodies) and the statement it stops at (the count at the body's end).
    tm.fn_impl(
        e,
        x,
        "h_flow_walk",
        body(
            e,
            count_let(e, "nw"),
            count_loop(e, "nw", a(e, "insts")),
            e.let("lands", _str_list(e)),
            _cell(e, "i", a(e, "from")),
            e.mb.labeled(
                "w",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(_c(e, "i"), _c(e, "nw")),
                            e.mb.return_label("w"),
                        ),
                        e.let("x0", _get(e, a(e, "insts"), _c(e, "i"))),
                        e.if_else(
                            _kind_is(e, e.v("x0"), "land"),
                            e.seq(
                                push(e, e.v("lands"), _lbl(e, e.v("x0"))),
                                e.incr(_c(e, "i")),
                            ),
                            e.if_else(
                                _kind_is(e, e.v("x0"), "close"),
                                e.if_else(
                                    _kind_is(
                                        e,
                                        _get(
                                            e,
                                            a(e, "insts"),
                                            _get(e, a(e, "info", "open"), _c(e, "i")),
                                        ),
                                        "loop",
                                    ),
                                    e.mb.return_label("w"),
                                    e.incr(_c(e, "i")),
                                ),
                                e.if_else(
                                    _kind_is(e, e.v("x0"), "else"),
                                    _cset(
                                        e,
                                        "i",
                                        _add(
                                            e,
                                            _get(e, a(e, "info", "close"), _c(e, "i")),
                                            1,
                                        ),
                                    ),
                                    e.mb.return_label("w"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            e.ret(e.rec(e.p("stop", _c(e, "i")), e.p("lands", e.v("lands")))),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_flow_land_at",
        body(
            e,
            _for_index(
                e,
                a(e, "insts"),
                "x0",
                "i",
                e.if_only(
                    and_b(
                        e,
                        _kind_is(e, e.v("x0"), "land"),
                        e.eq(_lbl(e, e.v("x0")), a(e, "label")),
                    ),
                    ret_m(e, _c(e, "i")),
                ),
            ),
            e.ret(_int(e, -1)),
        ),
    )

    # How the exit at `at` is laid out: `tail` (control reaches its landing anyway), `break`, `continue`, `end` (its
    # block lands at the end of the body), `foreign` (it lands outside the body) or `outline`.
    insts = a(e, "insts")
    info = a(e, "info")
    tm.fn_impl(
        e,
        x,
        "h_flow_exit_kind",
        body(
            e,
            count_let(e, "nk"),
            count_loop(e, "nk", insts),
            e.let("k", _lbl(e, _get(e, insts, a(e, "at")))),
            e.if_only(
                _has(
                    e,
                    e.fld(_walk(e, insts, info, _add(e, a(e, "at"), 1)), "lands"),
                    e.v("k"),
                ),
                ret_m(e, e.dstr("tail")),
            ),
            e.let(
                "p",
                hf_rec(e, "h_flow_land_at", e.p("insts", insts), e.p("label", e.v("k"))),
            ),
            e.if_only(e.mb.operator_lt(e.v("p"), num(e, 0)), ret_m(e, e.dstr("foreign"))),
            e.let("lp", _get(e, e.fld(info, "loop"), a(e, "at"))),
            e.if_only(
                e.mb.operator_ge(e.v("lp"), num(e, 0)),
                e.seq(
                    e.let("lc", _get(e, e.fld(info, "close"), e.v("lp"))),
                    e.if_only(
                        _has(
                            e,
                            e.fld(_walk(e, insts, info, _add(e, e.v("lc"), 1)), "lands"),
                            e.v("k"),
                        ),
                        ret_m(e, e.dstr("break")),
                    ),
                    e.if_only(
                        e.eq(
                            e.fld(_walk(e, insts, info, _add(e, e.v("p"), 1)), "stop"),
                            e.v("lc"),
                        ),
                        ret_m(e, e.dstr("continue")),
                    ),
                ),
            ),
            e.if_only(
                e.eq(
                    e.fld(_walk(e, insts, info, _add(e, e.v("p"), 1)), "stop"),
                    _c(e, "nk"),
                ),
                ret_m(e, e.dstr("end")),
            ),
            e.ret(e.dstr("outline")),
        ),
    )

    # The body with its exits laid out (each `tail`, `break`, `continue` or `end`: `end` runs the body's ending
    # `end`) and its landings dropped.
    tm.fn_impl(
        e,
        x,
        "h_flow_lower",
        body(
            e,
            e.let("info", _info(e, insts)),
            e.let("out", insts_new(e)),
            _for_index(
                e,
                insts,
                "x0",
                "i",
                e.if_else(
                    _kind_is(e, e.v("x0"), "exit"),
                    e.seq(
                        e.let("k", _lbl(e, e.v("x0"))),
                        e.if_only(
                            e.fld(_m(e, e.v("x0"), "value"), "is_some"),
                            push(
                                e,
                                e.v("out"),
                                inst_writes(
                                    e,
                                    e.cat(
                                        e.v("k"),
                                        e.s(" = "),
                                        e.fld(_m(e, e.v("x0"), "value"), "value"),
                                        e.s(";"),
                                    ),
                                    e.list_new(str_(e), e.v("k")),
                                ),
                            ),
                        ),
                        e.let("ek", _exit_kind(e, insts, e.v("info"), _c(e, "i"))),
                        e.if_only(
                            e.eq(e.v("ek"), e.s("break")),
                            push(e, e.v("out"), inst(e, e.dstr("break;"))),
                        ),
                        e.if_only(
                            e.eq(e.v("ek"), e.s("continue")),
                            push(e, e.v("out"), inst(e, e.dstr("continue;"))),
                        ),
                        e.if_only(
                            e.eq(e.v("ek"), e.s("end")),
                            e.match_of(
                                a(e, "end"),
                                "en",
                                None,
                                e.p(
                                    "some",
                                    e.foreach(e.v("en"), "y0", push(e, e.v("out"), e.v("y0"))),
                                ),
                                e.p(
                                    "none",
                                    e.mb.panic(e.s("glsl: a block's end is reached without the block's value")),
                                ),
                            ),
                        ),
                        e.if_only(
                            or_b(
                                e,
                                e.eq(e.v("ek"), e.s("outline")),
                                e.eq(e.v("ek"), e.s("foreign")),
                            ),
                            e.mb.panic(e.s("glsl: a labeled exit is left unresolved")),
                        ),
                    ),
                    e.if_only(
                        e.not_(_kind_is(e, e.v("x0"), "land")),
                        push(e, e.v("out"), e.v("x0")),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_flow_indent",
        body(
            e,
            _cell(e, "s0", e.dstr("")),
            _cell(e, "k", _int(e, 0)),
            e.mb.labeled(
                "w",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(_c(e, "k"), e.v("arg")),
                            e.mb.return_label("w"),
                        ),
                        _cset(e, "s0", e.cat(_c(e, "s0"), e.s("  "))),
                        e.incr(_c(e, "k")),
                    )
                ),
            ),
            e.ret(_c(e, "s0")),
        ),
    )
    # The lines of a laid out body, indented one level deeper than the function.
    tm.fn_impl(
        e,
        x,
        "h_flow_render",
        body(
            e,
            e.let("out", _str_list(e)),
            _cell(e, "d", _int(e, 1)),
            e.foreach(
                e.v("arg"),
                "x0",
                e.seq(
                    e.if_only(
                        _kind_is(e, e.v("x0"), "close", "else"),
                        _cset(e, "d", e.mb.operator_sub(_c(e, "d"), _int(e, 1))),
                    ),
                    push(
                        e,
                        e.v("out"),
                        e.cat(hf(e, "h_flow_indent", _c(e, "d")), _m(e, e.v("x0"), "text")),
                    ),
                    e.if_only(_kind_is(e, e.v("x0"), "if", "loop", "else"), e.incr(_c(e, "d"))),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # The stubs folded into their sites. A valued return site exits to a stub of its own (the compiler's per-site
    # landing: `land` of the stub, the site's value converted to the block's type, `exit` of the block), emitted
    # after the body with the block's landing last; nothing else reaches it. Here a stub is a landing with one exit
    # to it whose region, up to an exit of another label, is statements (`s`, `decl`): the site's exit becomes the
    # stub's statements and its exit, the value it stored the declaration of the stub's variable (its landing's
    # type). The body's exits then all leave to block landings, which the layout below reaches by structure.
    tm.fn_impl(
        e,
        x,
        "h_flow_fold",
        body(
            e,
            _cell(e, "cur", e.v("arg")),
            e.mb.labeled(
                "f",
                e.mb.loop(
                    e.seq(
                        count_let(e, "nf"),
                        count_loop(e, "nf", _c(e, "cur")),
                        e.let(
                            "fold", e.rec(e.p("land", _int(e, -1)), e.p("site", _int(e, -1)), e.p("end", _int(e, -1)))
                        ),
                        _for_index(
                            e,
                            _c(e, "cur"),
                            "x0",
                            "j",
                            e.if_only(
                                and_b(
                                    e,
                                    e.mb.operator_lt(e.fld(e.v("fold"), "land"), _int(e, 0)),
                                    _kind_is(e, e.v("x0"), "land"),
                                ),
                                e.seq(
                                    # the region: statements up to the first other instruction
                                    _cell(e, "m", _add(e, _c(e, "j"), 1)),
                                    e.mb.labeled(
                                        "r",
                                        e.mb.loop(
                                            e.seq(
                                                e.if_only(
                                                    e.mb.operator_ge(_c(e, "m"), _c(e, "nf")),
                                                    e.mb.return_label("r"),
                                                ),
                                                e.if_only(
                                                    e.not_(_kind_is(e, _get(e, _c(e, "cur"), _c(e, "m")), "s", "decl")),
                                                    e.mb.return_label("r"),
                                                ),
                                                e.incr(_c(e, "m")),
                                            )
                                        ),
                                    ),
                                    e.if_only(
                                        and_b(
                                            e,
                                            e.mb.operator_lt(_c(e, "m"), _c(e, "nf")),
                                            and_b(
                                                e,
                                                _kind_is(e, _get(e, _c(e, "cur"), _c(e, "m")), "exit"),
                                                e.not_(
                                                    e.eq(_lbl(e, _get(e, _c(e, "cur"), _c(e, "m"))), _lbl(e, e.v("x0")))
                                                ),
                                            ),
                                        ),
                                        e.seq(
                                            # the exits to the landing: one
                                            _cell(e, "n", _int(e, 0)),
                                            _cell(e, "site", _int(e, -1)),
                                            _for_index(
                                                e,
                                                _c(e, "cur"),
                                                "y0",
                                                "i",
                                                e.if_only(
                                                    and_b(
                                                        e,
                                                        _kind_is(e, e.v("y0"), "exit"),
                                                        e.eq(_lbl(e, e.v("y0")), _lbl(e, e.v("x0"))),
                                                    ),
                                                    e.seq(e.incr(_c(e, "n")), _cset(e, "site", _c(e, "i"))),
                                                ),
                                            ),
                                            e.if_only(
                                                e.eq(_c(e, "n"), _int(e, 1)),
                                                e.seq(
                                                    e.mb.set(e.fld(e.v("fold"), "land"), _c(e, "j")),
                                                    e.mb.set(e.fld(e.v("fold"), "site"), _c(e, "site")),
                                                    e.mb.set(e.fld(e.v("fold"), "end"), _c(e, "m")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.if_only(e.mb.operator_lt(e.fld(e.v("fold"), "land"), _int(e, 0)), e.mb.return_label("f")),
                        e.let("ld", _get(e, _c(e, "cur"), e.fld(e.v("fold"), "land"))),
                        e.let("ex", _get(e, _c(e, "cur"), e.fld(e.v("fold"), "site"))),
                        e.let("out", insts_new(e)),
                        _for_index(
                            e,
                            _c(e, "cur"),
                            "z0",
                            "q",
                            e.if_else(
                                e.eq(_c(e, "q"), e.fld(e.v("fold"), "site")),
                                e.seq(
                                    e.if_only(
                                        e.fld(_m(e, e.v("ld"), "value"), "is_some"),
                                        push(
                                            e,
                                            e.v("out"),
                                            decl_inst(
                                                e,
                                                e.fld(_m(e, e.v("ld"), "value"), "value"),
                                                _lbl(e, e.v("ld")),
                                                e.fld(_m(e, e.v("ex"), "value"), "value"),
                                            ),
                                        ),
                                    ),
                                    _cell(e, "w", _add(e, e.fld(e.v("fold"), "land"), 1)),
                                    e.mb.labeled(
                                        "c",
                                        e.mb.loop(
                                            e.seq(
                                                e.if_only(
                                                    e.mb.operator_gt(_c(e, "w"), e.fld(e.v("fold"), "end")),
                                                    e.mb.return_label("c"),
                                                ),
                                                push(e, e.v("out"), _get(e, _c(e, "cur"), _c(e, "w"))),
                                                e.incr(_c(e, "w")),
                                            )
                                        ),
                                    ),
                                ),
                                e.if_only(
                                    or_b(
                                        e,
                                        e.mb.operator_lt(_c(e, "q"), e.fld(e.v("fold"), "land")),
                                        e.mb.operator_gt(_c(e, "q"), e.fld(e.v("fold"), "end")),
                                    ),
                                    push(e, e.v("out"), e.v("z0")),
                                ),
                            ),
                        ),
                        _cset(e, "cur", e.v("out")),
                    )
                ),
            ),
            e.ret(_c(e, "cur")),
        ),
    )
    # A valued block's result variable, declared where the innermost block enclosing its landing begins.
    tm.fn_impl(
        e,
        x,
        "h_flow_slots",
        body(
            e,
            e.let("info", _info(e, e.v("arg"))),
            e.let("out", insts_new(e)),
            _for_index(
                e,
                e.v("arg"),
                "x0",
                "i",
                _for_index(
                    e,
                    e.v("arg"),
                    "y0",
                    "j",
                    e.if_only(
                        and_b(
                            e,
                            _kind_is(e, e.v("y0"), "land"),
                            and_b(
                                e,
                                e.fld(_m(e, e.v("y0"), "value"), "is_some"),
                                e.eq(
                                    _get(e, e.fld(e.v("info"), "region"), _c(e, "j")),
                                    _c(e, "i"),
                                ),
                            ),
                        ),
                        push(
                            e,
                            e.v("out"),
                            decl_inst(
                                e,
                                e.fld(_m(e, e.v("y0"), "value"), "value"),
                                _lbl(e, e.v("y0")),
                            ),
                        ),
                    ),
                ),
                push(e, e.v("out"), e.v("x0")),
            ),
            e.ret(e.v("out")),
        ),
    )
    # The landing of the first block (the innermost: an enclosed block lands first) with an exit to be outlined, -1
    # for none.
    tm.fn_impl(
        e,
        x,
        "h_flow_needs_outline",
        body(
            e,
            e.let("info", _info(e, e.v("arg"))),
            _for_index(
                e,
                e.v("arg"),
                "y0",
                "j",
                e.if_only(
                    _kind_is(e, e.v("y0"), "land"),
                    _for_index(
                        e,
                        e.v("arg"),
                        "x0",
                        "i",
                        e.if_only(
                            and_b(
                                e,
                                _kind_is(e, e.v("x0"), "exit"),
                                and_b(
                                    e,
                                    e.eq(_lbl(e, e.v("x0")), _lbl(e, e.v("y0"))),
                                    e.eq(
                                        _exit_kind(e, e.v("arg"), e.v("info"), _c(e, "i")),
                                        e.s("outline"),
                                    ),
                                ),
                            ),
                            ret_m(e, _c(e, "j")),
                        ),
                    ),
                ),
            ),
            e.ret(_int(e, -1)),
        ),
    )
    _def_outline(e, x)
    tm.fn_impl(
        e,
        x,
        "h_resolve",
        body(
            e,
            _cell(e, "cur", hf(e, "h_flow_slots", hf(e, "h_flow_fold", a(e, "insts")))),
            e.mb.labeled(
                "o",
                e.mb.loop(
                    e.seq(
                        e.let("p", hf(e, "h_flow_needs_outline", _c(e, "cur"))),
                        e.if_only(
                            e.mb.operator_lt(e.v("p"), num(e, 0)),
                            e.mb.return_label("o"),
                        ),
                        _cset(
                            e,
                            "cur",
                            hf_rec(
                                e,
                                "h_flow_outline",
                                e.p("mod", a(e, "mod")),
                                e.p("insts", _c(e, "cur")),
                                e.p("params", a(e, "params")),
                                e.p("at", e.v("p")),
                            ),
                        ),
                    )
                ),
            ),
            e.ret(_lower(e, _c(e, "cur"), a(e, "end"))),
        ),
    )
    return il_t


def _def_outline(e, x):
    insts = a(e, "insts")
    at = a(e, "at")
    k = e.v("k")

    def in_range(i):
        return and_b(e, e.mb.operator_ge(i, _c(e, "s")), e.mb.operator_lt(i, at))

    def ret_text(v):
        return inst(e, e.cat(e.s("return "), v, e.s(";")))

    def store(x0, name):
        """The store of the exit `x0`'s value into the variable `name`, when it has one."""
        return e.if_only(
            e.fld(_m(e, x0, "value"), "is_some"),
            push(
                e,
                e.v("bd"),
                inst_writes(
                    e,
                    e.cat(name, e.s(" = "), e.fld(_m(e, x0, "value"), "value"), e.s(";")),
                    e.list_new(str_(e), name),
                ),
            ),
        )

    tm.fn_impl(
        e,
        x,
        "h_flow_outline",
        body(
            e,
            e.let("info", _info(e, insts)),
            e.let("land", _get(e, insts, at)),
            e.let("k", _lbl(e, e.v("land"))),
            # The body starts at the first statement of the landing's block holding an exit to it.
            _cell(e, "s", _int(e, -1)),
            _cell(e, "i", _get(e, e.fld(e.v("info"), "region"), at)),
            e.mb.labeled(
                "f",
                e.mb.loop(
                    e.seq(
                        e.let(
                            "last",
                            e.if_else(
                                _kind_is(e, _get(e, insts, _c(e, "i")), "if", "loop"),
                                _get(e, e.fld(e.v("info"), "close"), _c(e, "i")),
                                _c(e, "i"),
                            ),
                        ),
                        _for_index(
                            e,
                            insts,
                            "x0",
                            "j",
                            e.if_only(
                                and_b(
                                    e,
                                    and_b(
                                        e,
                                        e.mb.operator_ge(_c(e, "j"), _c(e, "i")),
                                        e.mb.operator_le(_c(e, "j"), e.v("last")),
                                    ),
                                    and_b(
                                        e,
                                        _kind_is(e, e.v("x0"), "exit"),
                                        e.eq(_lbl(e, e.v("x0")), k),
                                    ),
                                ),
                                _cset(e, "s", _c(e, "i")),
                            ),
                        ),
                        e.if_only(
                            e.mb.operator_ge(_c(e, "s"), num(e, 0)),
                            e.mb.return_label("f"),
                        ),
                        _cset(e, "i", _add(e, e.v("last"), 1)),
                    )
                ),
            ),
            # The blocks landing inside the body, and the ones its exits leave to outside it.
            e.let("inner", _str_list(e)),
            e.let("foreign", _str_list(e)),
            _for_index(
                e,
                insts,
                "x0",
                "j",
                e.if_only(
                    and_b(e, in_range(_c(e, "j")), _kind_is(e, e.v("x0"), "land")),
                    push(e, e.v("inner"), _lbl(e, e.v("x0"))),
                ),
            ),
            _for_index(
                e,
                insts,
                "x0",
                "j",
                e.if_only(
                    and_b(
                        e,
                        and_b(e, in_range(_c(e, "j")), _kind_is(e, e.v("x0"), "exit")),
                        and_b(
                            e,
                            e.not_(e.eq(_lbl(e, e.v("x0")), k)),
                            and_b(
                                e,
                                e.not_(_has(e, e.v("inner"), _lbl(e, e.v("x0")))),
                                e.not_(_has(e, e.v("foreign"), _lbl(e, e.v("x0")))),
                            ),
                        ),
                    ),
                    push(e, e.v("foreign"), _lbl(e, e.v("x0"))),
                ),
            ),
            count_let(e, "nf"),
            count_loop(e, "nf", e.v("foreign")),
            e.let("multi", e.mb.operator_gt(_c(e, "nf"), num(e, 0))),
            e.let("valued", e.fld(_m(e, e.v("land"), "value"), "is_some")),
            e.let(
                "rty",
                e.if_else(
                    e.v("multi"),
                    e.dstr("int"),
                    e.if_else(
                        e.v("valued"),
                        e.fld(_m(e, e.v("land"), "value"), "value"),
                        e.dstr("void"),
                    ),
                ),
            ),
            e.let("gname", e.call_m(a(e, "mod"), "mint", e.s("blk"))),
            # The function's body: its own exits return its value (or 0, the caller branching on the label it
            # left by), the others store theirs and return their label's index.
            e.let("bd", insts_new(e)),
            _for_index(
                e,
                insts,
                "x0",
                "j",
                e.if_only(
                    in_range(_c(e, "j")),
                    e.if_else(
                        and_b(
                            e,
                            _kind_is(e, e.v("x0"), "exit"),
                            e.eq(_lbl(e, e.v("x0")), k),
                        ),
                        e.if_else(
                            e.v("multi"),
                            e.seq(
                                store(e.v("x0"), k),
                                push(e, e.v("bd"), ret_text(e.dstr("0"))),
                            ),
                            e.if_else(
                                e.v("valued"),
                                push(
                                    e,
                                    e.v("bd"),
                                    ret_text(e.fld(_m(e, e.v("x0"), "value"), "value")),
                                ),
                                push(e, e.v("bd"), inst(e, e.dstr("return;"))),
                            ),
                        ),
                        e.if_else(
                            and_b(
                                e,
                                _kind_is(e, e.v("x0"), "exit"),
                                _has(e, e.v("foreign"), _lbl(e, e.v("x0"))),
                            ),
                            e.seq(
                                store(e.v("x0"), _lbl(e, e.v("x0"))),
                                _for_index(
                                    e,
                                    e.v("foreign"),
                                    "f0",
                                    "fi",
                                    e.if_only(
                                        e.eq(e.v("f0"), _lbl(e, e.v("x0"))),
                                        push(
                                            e,
                                            e.v("bd"),
                                            ret_text(to_str(e, _add(e, _c(e, "fi"), 1))),
                                        ),
                                    ),
                                ),
                            ),
                            push(e, e.v("bd"), e.v("x0")),
                        ),
                    ),
                ),
            ),
            e.if_only(e.v("multi"), push(e, e.v("bd"), ret_text(e.dstr("0")))),
            e.let(
                "fbody",
                _lower(
                    e,
                    e.v("bd"),
                    e.if_else(
                        e.v("multi"),
                        e.opt_some(
                            insts_lt(e),
                            e.list_new(lt(e, "ginst"), ret_text(e.dstr("0"))),
                        ),
                        e.if_else(
                            e.v("valued"),
                            e.opt_none(insts_lt(e)),
                            e.opt_some(
                                insts_lt(e),
                                e.list_new(lt(e, "ginst"), inst(e, e.dstr("return;"))),
                            ),
                        ),
                    ),
                ),
            ),
            # Its parameters: the enclosing function's parameters and the locals declared outside the body, which
            # the body reads (`in`) or writes (`inout`).
            e.let("reads", _str_list(e)),
            e.let("writes", _str_list(e)),
            e.foreach(
                e.v("fbody"),
                "y0",
                e.seq(
                    e.foreach(
                        hf(e, "h_flow_ids", _m(e, e.v("y0"), "text")),
                        "id",
                        push(e, e.v("reads"), e.v("id")),
                    ),
                    e.foreach(
                        _m(e, e.v("y0"), "writes"),
                        "id",
                        push(e, e.v("writes"), e.v("id")),
                    ),
                ),
            ),
            e.let("cands", insts_new(e)),
            e.foreach(a(e, "params"), "y0", push(e, e.v("cands"), e.v("y0"))),
            _for_index(
                e,
                insts,
                "x0",
                "j",
                e.if_only(
                    and_b(e, e.not_(in_range(_c(e, "j"))), _kind_is(e, e.v("x0"), "decl")),
                    push(e, e.v("cands"), e.v("x0")),
                ),
            ),
            e.let("sig", _str_list(e)),
            e.let("args", _str_list(e)),
            e.let("inouts", _str_list(e)),
            e.foreach(
                e.v("cands"),
                "c0",
                e.seq(
                    e.let("cn", _lbl(e, e.v("c0"))),
                    e.let("cty", e.fld(_m(e, e.v("c0"), "value"), "value")),
                    e.if_else(
                        _has(e, e.v("writes"), e.v("cn")),
                        e.seq(
                            push(
                                e,
                                e.v("sig"),
                                e.cat(e.s("inout "), e.v("cty"), e.s(" "), e.v("cn")),
                            ),
                            push(e, e.v("args"), e.v("cn")),
                            push(e, e.v("inouts"), e.v("cn")),
                        ),
                        e.if_only(
                            _has(e, e.v("reads"), e.v("cn")),
                            e.seq(
                                push(
                                    e,
                                    e.v("sig"),
                                    e.cat(e.s("in "), e.v("cty"), e.s(" "), e.v("cn")),
                                ),
                                push(e, e.v("args"), e.v("cn")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("all", _str_list(e)),
            push(
                e,
                e.v("all"),
                e.cat(
                    e.v("rty"),
                    e.s(" "),
                    e.v("gname"),
                    e.s("("),
                    e.join(e.v("sig"), ", "),
                    e.s(") {"),
                ),
            ),
            e.foreach(
                hf(e, "h_flow_render", e.v("fbody")),
                "l0",
                push(e, e.v("all"), e.v("l0")),
            ),
            push(e, e.v("all"), e.s("}")),
            e.call_m(a(e, "mod"), "func_text", e.join(e.v("all"), "\n")),
            # The call replacing the body.
            e.let(
                "call",
                e.cat(e.v("gname"), e.s("("), e.join(e.v("args"), ", "), e.s(")")),
            ),
            e.let("rep", insts_new(e)),
            e.if_else(
                e.v("multi"),
                e.seq(
                    e.let("w", e.call_m(a(e, "mod"), "fresh", e.tup())),
                    push(
                        e,
                        e.v("rep"),
                        _decl_writes(e, e.v("w"), e.v("call"), e.v("inouts")),
                    ),
                    _for_index(
                        e,
                        e.v("foreign"),
                        "f0",
                        "fi",
                        push(
                            e,
                            e.v("rep"),
                            ctl_inst(
                                e,
                                "if",
                                e.cat(
                                    e.s("if ("),
                                    e.v("w"),
                                    e.s(" == "),
                                    to_str(e, _add(e, _c(e, "fi"), 1)),
                                    e.s(") {"),
                                ),
                            ),
                        ),
                        push(e, e.v("rep"), exit_inst(e, e.v("f0"), _none(e))),
                        push(e, e.v("rep"), ctl_inst(e, "close", "}")),
                    ),
                ),
                e.if_else(
                    e.v("valued"),
                    e.seq(
                        push(e, e.v("inouts"), k),
                        push(
                            e,
                            e.v("rep"),
                            inst_writes(
                                e,
                                e.cat(k, e.s(" = "), e.v("call"), e.s(";")),
                                e.v("inouts"),
                            ),
                        ),
                    ),
                    push(
                        e,
                        e.v("rep"),
                        inst_writes(e, e.cat(e.v("call"), e.s(";")), e.v("inouts")),
                    ),
                ),
            ),
            e.let("out", insts_new(e)),
            _for_index(
                e,
                insts,
                "x0",
                "j",
                e.if_only(
                    e.eq(_c(e, "j"), _c(e, "s")),
                    e.foreach(e.v("rep"), "y0", push(e, e.v("out"), e.v("y0"))),
                ),
                e.if_only(e.not_(in_range(_c(e, "j"))), push(e, e.v("out"), e.v("x0"))),
            ),
            e.ret(e.v("out")),
        ),
    )


def _decl_writes(e, name, call, writes):
    """`int name = call;`, the call assigning `writes` (its `inout` arguments)."""
    return _ginst(
        e,
        "decl",
        e.cat(e.s("int "), name, e.s(" = "), call, e.s(";")),
        _some(e, name),
        _some(e, e.dstr("int")),
        writes,
    )
