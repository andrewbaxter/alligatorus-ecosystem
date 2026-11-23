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
    argument,
    and_bool,
    body,
    count_let,
    count_loop,
    host_call,
    host_call_record,
    int_type,
    lowered_object_type,
    construct,
    number,
    or_bool,
    push,
    return_method,
    string_type,
    object_type,
    to_string,
)

TARGET = "glsl"


def _opt_str_t(builder):
    return builder.call(builder.module_builder.types_option(), string_type(builder))


def insts_t(builder):
    return builder.list_type(object_type(builder, "ginst"))


def insts_lt(builder):
    """The statement list type in staged code."""
    return builder.list_type(lowered_object_type(builder, "ginst"))


def insts_new(builder):
    return builder.list_new(lowered_object_type(builder, "ginst"))


def _str_list(builder):
    return builder.list_new(string_type(builder))


def _ginst(builder, kind, text, label, value, writes):
    return construct(
        builder,
        "ginst",
        builder.entry("kind", builder.string_constant(kind)),
        builder.entry("text", text),
        builder.entry("label", label),
        builder.entry("value", value),
        builder.entry("writes", writes),
    )


def _none(builder):
    return builder.option_none(string_type(builder))


def _some(builder, v):
    return builder.option_some(string_type(builder), v)


def inst(builder, text):
    """A statement assigning no variable."""
    return _ginst(builder, "s", text, _none(builder), _none(builder), _str_list(builder))


def inst_writes(builder, text, writes):
    """A statement assigning the variables `writes` (a list of names)."""
    return _ginst(builder, "s", text, _none(builder), _none(builder), writes)


def decl_inst(builder, ir, name, init=None):
    """The declaration of the variable `name` of the type `ir` (its glsl spelling), initialized to `init`."""
    text = (
        builder.concatenate(ir, builder.string(" "), name, builder.string(";"))
        if init is None
        else builder.concatenate(ir, builder.string(" "), name, builder.string(" = "), init, builder.string(";"))
    )
    return _ginst(builder, "decl", text, _some(builder, name), _some(builder, ir), _str_list(builder))


def ctl_inst(builder, kind, text):
    """A block structure statement: `if`, `else`, `loop` or `close`."""
    assert kind in ("if", "else", "loop", "close"), kind
    return _ginst(
        builder,
        kind,
        builder.string_constant(text) if isinstance(text, str) else text,
        _none(builder),
        _none(builder),
        _str_list(builder),
    )


def exit_inst(builder, label, value):
    """An exit of the block `label` storing `value` (an option of the expression)."""
    return _ginst(builder, "exit", builder.string_constant(""), _some(builder, label), value, _str_list(builder))


def land_inst(builder, label, ty_ir):
    """The landing of the block `label`, its result of the type `ty_ir` (an option of its glsl spelling)."""
    return _ginst(builder, "land", builder.string_constant(""), _some(builder, label), ty_ir, _str_list(builder))


def _m(builder, recv, name):
    return builder.call_method(recv, name, builder.tuple())


def _kind_is(builder, x, *kinds):
    out = builder.equal(_m(builder, x, "kind"), builder.string(kinds[0]))
    for k in kinds[1:]:
        out = or_bool(builder, out, builder.equal(_m(builder, x, "kind"), builder.string(k)))
    return out


def _lbl(builder, x):
    return builder.field(_m(builder, x, "label"), "value")


def _get(builder, lst, i):
    return builder.call_method(lst, "get", i)


def _lset(builder, lst, i, v):
    return builder.call_method(lst, "set", builder.tuple(i, v))


def _cell(builder, name, init):
    return builder.let(name, builder.record(builder.entry("v", init)))


def _c(builder, name):
    return builder.field(builder.use(name), "v")


def _cset(builder, name, v):
    return builder.module_builder.set(_c(builder, name), v)


def _int(builder, n):
    return builder.int_of(n)


def _add(builder, x, n):
    return builder.module_builder.operator_add(x, _int(builder, n))


def _info_t(builder):
    il = builder.list_type(int_type(builder))
    return builder.record(
        builder.entry("close", il), builder.entry("open", il), builder.entry("loop", il), builder.entry("region", il)
    )


def _walk_t(builder):
    return builder.record(
        builder.entry("stop", int_type(builder)), builder.entry("lands", builder.list_type(string_type(builder)))
    )


def _info(builder, insts):
    return host_call(builder, "h_flow_info", insts)


def _walk(builder, insts, info, from_):
    return host_call_record(
        builder, "h_flow_walk", builder.entry("insts", insts), builder.entry("info", info), builder.entry("from", from_)
    )


def _has(builder, lst, s):
    return host_call_record(builder, "h_flow_has", builder.entry("list", lst), builder.entry("s", s))


def _exit_kind(builder, insts, info, at):
    return host_call_record(
        builder, "h_flow_exit_kind", builder.entry("insts", insts), builder.entry("info", info), builder.entry("at", at)
    )


def _lower(builder, insts, end):
    return host_call_record(builder, "h_flow_lower", builder.entry("insts", insts), builder.entry("end", end))


def _end_t(builder):
    return builder.call(builder.module_builder.types_option(), insts_t(builder))


def _for_index(builder, lst, elem, idx, *stmts):
    """`foreach elem in lst` with the cell `idx` counting from 0 (bound before)."""
    return builder.sequence(
        _cell(builder, idx, _int(builder, 0)),
        builder.foreach(lst, elem, builder.sequence(*stmts, builder.increment(_c(builder, idx)))),
    )


def _alpha(builder, n):
    def rng(lo, hi):
        return and_bool(
            builder,
            builder.module_builder.operator_ge(n, number(builder, ord(lo))),
            builder.module_builder.operator_le(n, number(builder, ord(hi))),
        )

    return or_bool(builder, or_bool(builder, rng("a", "z"), rng("A", "Z")), builder.equal(n, number(builder, ord("_"))))


def _digit(builder, n):
    return and_bool(
        builder,
        builder.module_builder.operator_ge(n, number(builder, ord("0"))),
        builder.module_builder.operator_le(n, number(builder, ord("9"))),
    )


def def_flow(builder, x, fn_def):
    """The control flow host functions (`fn_def` defines one of the target's host functions)."""
    il_t = builder.list_type(int_type(builder))
    fn_def(builder, x, "h_flow_ids", string_type(builder), builder.list_type(string_type(builder)))
    fn_def(
        builder,
        x,
        "h_flow_has",
        builder.record(
            builder.entry("list", builder.list_type(string_type(builder))), builder.entry("s", string_type(builder))
        ),
        builder.module_builder.types_bool(),
    )
    fn_def(builder, x, "h_flow_info", insts_t(builder), _info_t(builder))
    fn_def(
        builder,
        x,
        "h_flow_walk",
        builder.record(
            builder.entry("insts", insts_t(builder)),
            builder.entry("info", _info_t(builder)),
            builder.entry("from", int_type(builder)),
        ),
        _walk_t(builder),
    )
    fn_def(
        builder,
        x,
        "h_flow_land_at",
        builder.record(builder.entry("insts", insts_t(builder)), builder.entry("label", string_type(builder))),
        int_type(builder),
    )
    fn_def(
        builder,
        x,
        "h_flow_exit_kind",
        builder.record(
            builder.entry("insts", insts_t(builder)),
            builder.entry("info", _info_t(builder)),
            builder.entry("at", int_type(builder)),
        ),
        string_type(builder),
    )
    fn_def(
        builder,
        x,
        "h_flow_lower",
        builder.record(builder.entry("insts", insts_t(builder)), builder.entry("end", _end_t(builder))),
        insts_t(builder),
    )
    fn_def(builder, x, "h_flow_indent", int_type(builder), string_type(builder))
    fn_def(builder, x, "h_flow_render", insts_t(builder), builder.list_type(string_type(builder)))
    fn_def(builder, x, "h_flow_fold", insts_t(builder), insts_t(builder))
    fn_def(builder, x, "h_flow_slots", insts_t(builder), insts_t(builder))
    fn_def(builder, x, "h_flow_needs_outline", insts_t(builder), int_type(builder))
    mod_t = object_type(builder, "gmod")
    fn_def(
        builder,
        x,
        "h_flow_outline",
        builder.record(
            builder.entry("mod", mod_t),
            builder.entry("insts", insts_t(builder)),
            builder.entry("params", insts_t(builder)),
            builder.entry("at", int_type(builder)),
        ),
        insts_t(builder),
    )
    fn_def(
        builder,
        x,
        "h_resolve",
        builder.record(
            builder.entry("mod", mod_t),
            builder.entry("insts", insts_t(builder)),
            builder.entry("params", insts_t(builder)),
            builder.entry("end", _end_t(builder)),
        ),
        insts_t(builder),
    )

    # The identifiers of a statement's text, but member names (after `.`): the variables it reads or writes.
    n = builder.module_builder.as_(builder.use("b"), int_type(builder))
    finish = builder.if_only(
        builder.not_(builder.field(builder.use("st"), "member")),
        push(builder, builder.use("out"), host_call(builder, "h_utf8", builder.field(builder.use("st"), "cur"))),
    )
    tm.function_implementation(
        builder,
        x,
        "h_flow_ids",
        body(
            builder,
            builder.let("out", _str_list(builder)),
            builder.let(
                "st",
                builder.record(
                    builder.entry("cur", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("mode", _int(builder, 0)),
                    builder.entry("member", tm.bool_false(builder)),
                    builder.entry("dot", tm.bool_false(builder)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let("al", _alpha(builder, n)),
                    builder.let("dg", _digit(builder, n)),
                    # an identifier: continues over letters and digits
                    builder.if_only(
                        builder.equal(builder.field(builder.use("st"), "mode"), number(builder, 1)),
                        builder.if_else(
                            or_bool(builder, builder.use("al"), builder.use("dg")),
                            push(builder, builder.field(builder.use("st"), "cur"), builder.use("b")),
                            builder.sequence(
                                finish,
                                builder.module_builder.set(builder.field(builder.use("st"), "mode"), _int(builder, 0)),
                            ),
                        ),
                    ),
                    # a number: continues over letters, digits and `.` (`1.5e3`, `2u`)
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("st"), "mode"), number(builder, 2)),
                            builder.not_(
                                or_bool(
                                    builder,
                                    or_bool(builder, builder.use("al"), builder.use("dg")),
                                    builder.equal(n, number(builder, ord("."))),
                                )
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("st"), "mode"), _int(builder, 0)),
                    ),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("st"), "mode"), number(builder, 0)),
                        builder.if_else(
                            builder.use("al"),
                            builder.sequence(
                                builder.module_builder.set(builder.field(builder.use("st"), "mode"), _int(builder, 1)),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "cur"),
                                    builder.list_new(builder.module_builder.types_byte(), builder.use("b")),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "member"), builder.field(builder.use("st"), "dot")
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "dot"), tm.bool_false(builder)
                                ),
                            ),
                            builder.if_else(
                                builder.use("dg"),
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.field(builder.use("st"), "mode"), _int(builder, 2)
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("st"), "dot"), tm.bool_false(builder)
                                    ),
                                ),
                                builder.if_else(
                                    builder.equal(n, number(builder, ord("."))),
                                    builder.module_builder.set(
                                        builder.field(builder.use("st"), "dot"), tm.bool_true(builder)
                                    ),
                                    builder.if_only(
                                        builder.not_(builder.equal(n, number(builder, ord(" ")))),
                                        builder.module_builder.set(
                                            builder.field(builder.use("st"), "dot"), tm.bool_false(builder)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(builder.equal(builder.field(builder.use("st"), "mode"), number(builder, 1)), finish),
            builder.return_(builder.use("out")),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_flow_has",
        body(
            builder,
            builder.foreach(
                argument(builder, "list"),
                "s0",
                builder.if_only(
                    builder.equal(builder.use("s0"), argument(builder, "s")),
                    return_method(builder, tm.bool_true(builder)),
                ),
            ),
            builder.return_(tm.bool_false(builder)),
        ),
    )

    # Per statement: `close` (of an `if`, `loop` or `else`: its block's `close`), `open` (of a `close`: its block's
    # `if` or `loop`), `loop` (the innermost loop enclosing it, -1 for none) and `region` (the first statement of
    # the innermost block enclosing it).
    def stack_put(lst, v):
        return builder.if_else(
            builder.module_builder.operator_lt(_c(builder, "d"), _c(builder, "sn")),
            _lset(builder, builder.use(lst), _c(builder, "d"), v),
            push(builder, builder.use(lst), v),
        )

    tm.function_implementation(
        builder,
        x,
        "h_flow_info",
        body(
            builder,
            *[
                builder.let(name, builder.list_new(int_type(builder)))
                for name in ["close", "open", "lp", "rg", "so", "se", "sl", "sr"]
            ],
            builder.foreach(
                builder.use("arg"),
                "_",
                builder.sequence(
                    push(builder, builder.use("close"), _int(builder, -1)),
                    push(builder, builder.use("open"), _int(builder, -1)),
                ),
            ),
            _cell(builder, "d", _int(builder, 0)),
            _cell(builder, "sn", _int(builder, 0)),
            _cell(builder, "cl", _int(builder, -1)),
            _cell(builder, "cr", _int(builder, 0)),
            _for_index(
                builder,
                builder.use("arg"),
                "x0",
                "i",
                builder.if_only(
                    _kind_is(builder, builder.use("x0"), "else"),
                    builder.sequence(
                        _lset(
                            builder,
                            builder.use("se"),
                            builder.module_builder.operator_sub(_c(builder, "d"), _int(builder, 1)),
                            _c(builder, "i"),
                        ),
                        _cset(builder, "cr", _add(builder, _c(builder, "i"), 1)),
                    ),
                ),
                builder.if_only(
                    _kind_is(builder, builder.use("x0"), "close"),
                    builder.sequence(
                        _cset(builder, "d", builder.module_builder.operator_sub(_c(builder, "d"), _int(builder, 1))),
                        builder.let("o", _get(builder, builder.use("so"), _c(builder, "d"))),
                        _lset(builder, builder.use("close"), builder.use("o"), _c(builder, "i")),
                        _lset(builder, builder.use("open"), _c(builder, "i"), builder.use("o")),
                        builder.let("el", _get(builder, builder.use("se"), _c(builder, "d"))),
                        builder.if_only(
                            builder.module_builder.operator_ge(builder.use("el"), number(builder, 0)),
                            _lset(builder, builder.use("close"), builder.use("el"), _c(builder, "i")),
                        ),
                        _cset(builder, "cl", _get(builder, builder.use("sl"), _c(builder, "d"))),
                        _cset(builder, "cr", _get(builder, builder.use("sr"), _c(builder, "d"))),
                    ),
                ),
                push(builder, builder.use("lp"), _c(builder, "cl")),
                push(builder, builder.use("rg"), _c(builder, "cr")),
                builder.if_only(
                    _kind_is(builder, builder.use("x0"), "if", "loop"),
                    builder.sequence(
                        stack_put("so", _c(builder, "i")),
                        stack_put("se", _int(builder, -1)),
                        stack_put("sl", _c(builder, "cl")),
                        stack_put("sr", _c(builder, "cr")),
                        builder.if_only(
                            builder.equal(_c(builder, "d"), _c(builder, "sn")), builder.increment(_c(builder, "sn"))
                        ),
                        builder.increment(_c(builder, "d")),
                        _cset(builder, "cr", _add(builder, _c(builder, "i"), 1)),
                        builder.if_only(
                            _kind_is(builder, builder.use("x0"), "loop"), _cset(builder, "cl", _c(builder, "i"))
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("close", builder.use("close")),
                    builder.entry("open", builder.use("open")),
                    builder.entry("loop", builder.use("lp")),
                    builder.entry("region", builder.use("rg")),
                )
            ),
        ),
    )

    # From the statement `from` on, the landings control passes without running anything (it falls out of `if`
    # branches, not loop bodies) and the statement it stops at (the count at the body's end).
    tm.function_implementation(
        builder,
        x,
        "h_flow_walk",
        body(
            builder,
            count_let(builder, "nw"),
            count_loop(builder, "nw", argument(builder, "insts")),
            builder.let("lands", _str_list(builder)),
            _cell(builder, "i", argument(builder, "from")),
            builder.module_builder.labeled(
                "w",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(_c(builder, "i"), _c(builder, "nw")),
                            builder.module_builder.return_label("w"),
                        ),
                        builder.let("x0", _get(builder, argument(builder, "insts"), _c(builder, "i"))),
                        builder.if_else(
                            _kind_is(builder, builder.use("x0"), "land"),
                            builder.sequence(
                                push(builder, builder.use("lands"), _lbl(builder, builder.use("x0"))),
                                builder.increment(_c(builder, "i")),
                            ),
                            builder.if_else(
                                _kind_is(builder, builder.use("x0"), "close"),
                                builder.if_else(
                                    _kind_is(
                                        builder,
                                        _get(
                                            builder,
                                            argument(builder, "insts"),
                                            _get(builder, argument(builder, "info", "open"), _c(builder, "i")),
                                        ),
                                        "loop",
                                    ),
                                    builder.module_builder.return_label("w"),
                                    builder.increment(_c(builder, "i")),
                                ),
                                builder.if_else(
                                    _kind_is(builder, builder.use("x0"), "else"),
                                    _cset(
                                        builder,
                                        "i",
                                        _add(
                                            builder,
                                            _get(builder, argument(builder, "info", "close"), _c(builder, "i")),
                                            1,
                                        ),
                                    ),
                                    builder.module_builder.return_label("w"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.return_(
                builder.record(builder.entry("stop", _c(builder, "i")), builder.entry("lands", builder.use("lands")))
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_flow_land_at",
        body(
            builder,
            _for_index(
                builder,
                argument(builder, "insts"),
                "x0",
                "i",
                builder.if_only(
                    and_bool(
                        builder,
                        _kind_is(builder, builder.use("x0"), "land"),
                        builder.equal(_lbl(builder, builder.use("x0")), argument(builder, "label")),
                    ),
                    return_method(builder, _c(builder, "i")),
                ),
            ),
            builder.return_(_int(builder, -1)),
        ),
    )

    # How the exit at `at` is laid out: `tail` (control reaches its landing anyway), `break`, `continue`, `end` (its
    # block lands at the end of the body), `foreign` (it lands outside the body) or `outline`.
    insts = argument(builder, "insts")
    info = argument(builder, "info")
    tm.function_implementation(
        builder,
        x,
        "h_flow_exit_kind",
        body(
            builder,
            count_let(builder, "nk"),
            count_loop(builder, "nk", insts),
            builder.let("k", _lbl(builder, _get(builder, insts, argument(builder, "at")))),
            builder.if_only(
                _has(
                    builder,
                    builder.field(_walk(builder, insts, info, _add(builder, argument(builder, "at"), 1)), "lands"),
                    builder.use("k"),
                ),
                return_method(builder, builder.string_constant("tail")),
            ),
            builder.let(
                "p",
                host_call_record(
                    builder, "h_flow_land_at", builder.entry("insts", insts), builder.entry("label", builder.use("k"))
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("p"), number(builder, 0)),
                return_method(builder, builder.string_constant("foreign")),
            ),
            builder.let("lp", _get(builder, builder.field(info, "loop"), argument(builder, "at"))),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("lp"), number(builder, 0)),
                builder.sequence(
                    builder.let("lc", _get(builder, builder.field(info, "close"), builder.use("lp"))),
                    builder.if_only(
                        _has(
                            builder,
                            builder.field(_walk(builder, insts, info, _add(builder, builder.use("lc"), 1)), "lands"),
                            builder.use("k"),
                        ),
                        return_method(builder, builder.string_constant("break")),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.field(_walk(builder, insts, info, _add(builder, builder.use("p"), 1)), "stop"),
                            builder.use("lc"),
                        ),
                        return_method(builder, builder.string_constant("continue")),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(
                    builder.field(_walk(builder, insts, info, _add(builder, builder.use("p"), 1)), "stop"),
                    _c(builder, "nk"),
                ),
                return_method(builder, builder.string_constant("end")),
            ),
            builder.return_(builder.string_constant("outline")),
        ),
    )

    # The body with its exits laid out (each `tail`, `break`, `continue` or `end`: `end` runs the body's ending
    # `end`) and its landings dropped.
    tm.function_implementation(
        builder,
        x,
        "h_flow_lower",
        body(
            builder,
            builder.let("info", _info(builder, insts)),
            builder.let("out", insts_new(builder)),
            _for_index(
                builder,
                insts,
                "x0",
                "i",
                builder.if_else(
                    _kind_is(builder, builder.use("x0"), "exit"),
                    builder.sequence(
                        builder.let("k", _lbl(builder, builder.use("x0"))),
                        builder.if_only(
                            builder.field(_m(builder, builder.use("x0"), "value"), "is_some"),
                            push(
                                builder,
                                builder.use("out"),
                                inst_writes(
                                    builder,
                                    builder.concatenate(
                                        builder.use("k"),
                                        builder.string(" = "),
                                        builder.field(_m(builder, builder.use("x0"), "value"), "value"),
                                        builder.string(";"),
                                    ),
                                    builder.list_new(string_type(builder), builder.use("k")),
                                ),
                            ),
                        ),
                        builder.let("ek", _exit_kind(builder, insts, builder.use("info"), _c(builder, "i"))),
                        builder.if_only(
                            builder.equal(builder.use("ek"), builder.string("break")),
                            push(builder, builder.use("out"), inst(builder, builder.string_constant("break;"))),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("ek"), builder.string("continue")),
                            push(builder, builder.use("out"), inst(builder, builder.string_constant("continue;"))),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("ek"), builder.string("end")),
                            builder.match_of(
                                argument(builder, "end"),
                                "en",
                                None,
                                builder.entry(
                                    "some",
                                    builder.foreach(
                                        builder.use("en"), "y0", push(builder, builder.use("out"), builder.use("y0"))
                                    ),
                                ),
                                builder.entry(
                                    "none",
                                    builder.module_builder.panic(
                                        builder.string("glsl: a block's end is reached without the block's value")
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            or_bool(
                                builder,
                                builder.equal(builder.use("ek"), builder.string("outline")),
                                builder.equal(builder.use("ek"), builder.string("foreign")),
                            ),
                            builder.module_builder.panic(builder.string("glsl: a labeled exit is left unresolved")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(_kind_is(builder, builder.use("x0"), "land")),
                        push(builder, builder.use("out"), builder.use("x0")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_flow_indent",
        body(
            builder,
            _cell(builder, "s0", builder.string_constant("")),
            _cell(builder, "k", _int(builder, 0)),
            builder.module_builder.labeled(
                "w",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(_c(builder, "k"), builder.use("arg")),
                            builder.module_builder.return_label("w"),
                        ),
                        _cset(builder, "s0", builder.concatenate(_c(builder, "s0"), builder.string("  "))),
                        builder.increment(_c(builder, "k")),
                    )
                ),
            ),
            builder.return_(_c(builder, "s0")),
        ),
    )
    # The lines of a laid out body, indented one level deeper than the function.
    tm.function_implementation(
        builder,
        x,
        "h_flow_render",
        body(
            builder,
            builder.let("out", _str_list(builder)),
            _cell(builder, "d", _int(builder, 1)),
            builder.foreach(
                builder.use("arg"),
                "x0",
                builder.sequence(
                    builder.if_only(
                        _kind_is(builder, builder.use("x0"), "close", "else"),
                        _cset(builder, "d", builder.module_builder.operator_sub(_c(builder, "d"), _int(builder, 1))),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            host_call(builder, "h_flow_indent", _c(builder, "d")),
                            _m(builder, builder.use("x0"), "text"),
                        ),
                    ),
                    builder.if_only(
                        _kind_is(builder, builder.use("x0"), "if", "loop", "else"), builder.increment(_c(builder, "d"))
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # The stubs folded into their sites. A valued return site exits to a stub of its own (the compiler's per-site
    # landing: `land` of the stub, the site's value converted to the block's type, `exit` of the block), emitted
    # after the body with the block's landing last; nothing else reaches it. Here a stub is a landing with one exit
    # to it whose region, up to an exit of another label, is statements (`s`, `decl`): the site's exit becomes the
    # stub's statements and its exit, the value it stored the declaration of the stub's variable (its landing's
    # type). The body's exits then all leave to block landings, which the layout below reaches by structure.
    tm.function_implementation(
        builder,
        x,
        "h_flow_fold",
        body(
            builder,
            _cell(builder, "cur", builder.use("arg")),
            builder.module_builder.labeled(
                "f",
                builder.module_builder.loop(
                    builder.sequence(
                        count_let(builder, "nf"),
                        count_loop(builder, "nf", _c(builder, "cur")),
                        builder.let(
                            "fold",
                            builder.record(
                                builder.entry("land", _int(builder, -1)),
                                builder.entry("site", _int(builder, -1)),
                                builder.entry("end", _int(builder, -1)),
                            ),
                        ),
                        _for_index(
                            builder,
                            _c(builder, "cur"),
                            "x0",
                            "j",
                            builder.if_only(
                                and_bool(
                                    builder,
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("fold"), "land"), _int(builder, 0)
                                    ),
                                    _kind_is(builder, builder.use("x0"), "land"),
                                ),
                                builder.sequence(
                                    # the region: statements up to the first other instruction
                                    _cell(builder, "m", _add(builder, _c(builder, "j"), 1)),
                                    builder.module_builder.labeled(
                                        "r",
                                        builder.module_builder.loop(
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_ge(
                                                        _c(builder, "m"), _c(builder, "nf")
                                                    ),
                                                    builder.module_builder.return_label("r"),
                                                ),
                                                builder.if_only(
                                                    builder.not_(
                                                        _kind_is(
                                                            builder,
                                                            _get(builder, _c(builder, "cur"), _c(builder, "m")),
                                                            "s",
                                                            "decl",
                                                        )
                                                    ),
                                                    builder.module_builder.return_label("r"),
                                                ),
                                                builder.increment(_c(builder, "m")),
                                            )
                                        ),
                                    ),
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            builder.module_builder.operator_lt(_c(builder, "m"), _c(builder, "nf")),
                                            and_bool(
                                                builder,
                                                _kind_is(
                                                    builder, _get(builder, _c(builder, "cur"), _c(builder, "m")), "exit"
                                                ),
                                                builder.not_(
                                                    builder.equal(
                                                        _lbl(
                                                            builder, _get(builder, _c(builder, "cur"), _c(builder, "m"))
                                                        ),
                                                        _lbl(builder, builder.use("x0")),
                                                    )
                                                ),
                                            ),
                                        ),
                                        builder.sequence(
                                            # the exits to the landing: one
                                            _cell(builder, "n", _int(builder, 0)),
                                            _cell(builder, "site", _int(builder, -1)),
                                            _for_index(
                                                builder,
                                                _c(builder, "cur"),
                                                "y0",
                                                "i",
                                                builder.if_only(
                                                    and_bool(
                                                        builder,
                                                        _kind_is(builder, builder.use("y0"), "exit"),
                                                        builder.equal(
                                                            _lbl(builder, builder.use("y0")),
                                                            _lbl(builder, builder.use("x0")),
                                                        ),
                                                    ),
                                                    builder.sequence(
                                                        builder.increment(_c(builder, "n")),
                                                        _cset(builder, "site", _c(builder, "i")),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.equal(_c(builder, "n"), _int(builder, 1)),
                                                builder.sequence(
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "land"), _c(builder, "j")
                                                    ),
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "site"), _c(builder, "site")
                                                    ),
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "end"), _c(builder, "m")
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("fold"), "land"), _int(builder, 0)
                            ),
                            builder.module_builder.return_label("f"),
                        ),
                        builder.let(
                            "ld", _get(builder, _c(builder, "cur"), builder.field(builder.use("fold"), "land"))
                        ),
                        builder.let(
                            "ex", _get(builder, _c(builder, "cur"), builder.field(builder.use("fold"), "site"))
                        ),
                        builder.let("out", insts_new(builder)),
                        _for_index(
                            builder,
                            _c(builder, "cur"),
                            "z0",
                            "q",
                            builder.if_else(
                                builder.equal(_c(builder, "q"), builder.field(builder.use("fold"), "site")),
                                builder.sequence(
                                    builder.if_only(
                                        builder.field(_m(builder, builder.use("ld"), "value"), "is_some"),
                                        push(
                                            builder,
                                            builder.use("out"),
                                            decl_inst(
                                                builder,
                                                builder.field(_m(builder, builder.use("ld"), "value"), "value"),
                                                _lbl(builder, builder.use("ld")),
                                                builder.field(_m(builder, builder.use("ex"), "value"), "value"),
                                            ),
                                        ),
                                    ),
                                    _cell(builder, "w", _add(builder, builder.field(builder.use("fold"), "land"), 1)),
                                    builder.module_builder.labeled(
                                        "c",
                                        builder.module_builder.loop(
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_gt(
                                                        _c(builder, "w"), builder.field(builder.use("fold"), "end")
                                                    ),
                                                    builder.module_builder.return_label("c"),
                                                ),
                                                push(
                                                    builder,
                                                    builder.use("out"),
                                                    _get(builder, _c(builder, "cur"), _c(builder, "w")),
                                                ),
                                                builder.increment(_c(builder, "w")),
                                            )
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    or_bool(
                                        builder,
                                        builder.module_builder.operator_lt(
                                            _c(builder, "q"), builder.field(builder.use("fold"), "land")
                                        ),
                                        builder.module_builder.operator_gt(
                                            _c(builder, "q"), builder.field(builder.use("fold"), "end")
                                        ),
                                    ),
                                    push(builder, builder.use("out"), builder.use("z0")),
                                ),
                            ),
                        ),
                        _cset(builder, "cur", builder.use("out")),
                    )
                ),
            ),
            builder.return_(_c(builder, "cur")),
        ),
    )
    # A valued block's result variable, declared where the innermost block enclosing its landing begins.
    tm.function_implementation(
        builder,
        x,
        "h_flow_slots",
        body(
            builder,
            builder.let("info", _info(builder, builder.use("arg"))),
            builder.let("out", insts_new(builder)),
            _for_index(
                builder,
                builder.use("arg"),
                "x0",
                "i",
                _for_index(
                    builder,
                    builder.use("arg"),
                    "y0",
                    "j",
                    builder.if_only(
                        and_bool(
                            builder,
                            _kind_is(builder, builder.use("y0"), "land"),
                            and_bool(
                                builder,
                                builder.field(_m(builder, builder.use("y0"), "value"), "is_some"),
                                builder.equal(
                                    _get(builder, builder.field(builder.use("info"), "region"), _c(builder, "j")),
                                    _c(builder, "i"),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("out"),
                            decl_inst(
                                builder,
                                builder.field(_m(builder, builder.use("y0"), "value"), "value"),
                                _lbl(builder, builder.use("y0")),
                            ),
                        ),
                    ),
                ),
                push(builder, builder.use("out"), builder.use("x0")),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # The landing of the first block (the innermost: an enclosed block lands first) with an exit to be outlined, -1
    # for none.
    tm.function_implementation(
        builder,
        x,
        "h_flow_needs_outline",
        body(
            builder,
            builder.let("info", _info(builder, builder.use("arg"))),
            _for_index(
                builder,
                builder.use("arg"),
                "y0",
                "j",
                builder.if_only(
                    _kind_is(builder, builder.use("y0"), "land"),
                    _for_index(
                        builder,
                        builder.use("arg"),
                        "x0",
                        "i",
                        builder.if_only(
                            and_bool(
                                builder,
                                _kind_is(builder, builder.use("x0"), "exit"),
                                and_bool(
                                    builder,
                                    builder.equal(_lbl(builder, builder.use("x0")), _lbl(builder, builder.use("y0"))),
                                    builder.equal(
                                        _exit_kind(builder, builder.use("arg"), builder.use("info"), _c(builder, "i")),
                                        builder.string("outline"),
                                    ),
                                ),
                            ),
                            return_method(builder, _c(builder, "j")),
                        ),
                    ),
                ),
            ),
            builder.return_(_int(builder, -1)),
        ),
    )
    _def_outline(builder, x)
    tm.function_implementation(
        builder,
        x,
        "h_resolve",
        body(
            builder,
            _cell(
                builder,
                "cur",
                host_call(builder, "h_flow_slots", host_call(builder, "h_flow_fold", argument(builder, "insts"))),
            ),
            builder.module_builder.labeled(
                "o",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let("p", host_call(builder, "h_flow_needs_outline", _c(builder, "cur"))),
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use("p"), number(builder, 0)),
                            builder.module_builder.return_label("o"),
                        ),
                        _cset(
                            builder,
                            "cur",
                            host_call_record(
                                builder,
                                "h_flow_outline",
                                builder.entry("mod", argument(builder, "mod")),
                                builder.entry("insts", _c(builder, "cur")),
                                builder.entry("params", argument(builder, "params")),
                                builder.entry("at", builder.use("p")),
                            ),
                        ),
                    )
                ),
            ),
            builder.return_(_lower(builder, _c(builder, "cur"), argument(builder, "end"))),
        ),
    )
    return il_t


def _def_outline(builder, x):
    insts = argument(builder, "insts")
    at = argument(builder, "at")
    k = builder.use("k")

    def in_range(i):
        return and_bool(
            builder, builder.module_builder.operator_ge(i, _c(builder, "s")), builder.module_builder.operator_lt(i, at)
        )

    def ret_text(v):
        return inst(builder, builder.concatenate(builder.string("return "), v, builder.string(";")))

    def store(x0, name):
        """The store of the exit `x0`'s value into the variable `name`, when it has one."""
        return builder.if_only(
            builder.field(_m(builder, x0, "value"), "is_some"),
            push(
                builder,
                builder.use("bd"),
                inst_writes(
                    builder,
                    builder.concatenate(
                        name,
                        builder.string(" = "),
                        builder.field(_m(builder, x0, "value"), "value"),
                        builder.string(";"),
                    ),
                    builder.list_new(string_type(builder), name),
                ),
            ),
        )

    tm.function_implementation(
        builder,
        x,
        "h_flow_outline",
        body(
            builder,
            builder.let("info", _info(builder, insts)),
            builder.let("land", _get(builder, insts, at)),
            builder.let("k", _lbl(builder, builder.use("land"))),
            # The body starts at the first statement of the landing's block holding an exit to it.
            _cell(builder, "s", _int(builder, -1)),
            _cell(builder, "i", _get(builder, builder.field(builder.use("info"), "region"), at)),
            builder.module_builder.labeled(
                "f",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "last",
                            builder.if_else(
                                _kind_is(builder, _get(builder, insts, _c(builder, "i")), "if", "loop"),
                                _get(builder, builder.field(builder.use("info"), "close"), _c(builder, "i")),
                                _c(builder, "i"),
                            ),
                        ),
                        _for_index(
                            builder,
                            insts,
                            "x0",
                            "j",
                            builder.if_only(
                                and_bool(
                                    builder,
                                    and_bool(
                                        builder,
                                        builder.module_builder.operator_ge(_c(builder, "j"), _c(builder, "i")),
                                        builder.module_builder.operator_le(_c(builder, "j"), builder.use("last")),
                                    ),
                                    and_bool(
                                        builder,
                                        _kind_is(builder, builder.use("x0"), "exit"),
                                        builder.equal(_lbl(builder, builder.use("x0")), k),
                                    ),
                                ),
                                _cset(builder, "s", _c(builder, "i")),
                            ),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_ge(_c(builder, "s"), number(builder, 0)),
                            builder.module_builder.return_label("f"),
                        ),
                        _cset(builder, "i", _add(builder, builder.use("last"), 1)),
                    )
                ),
            ),
            # The blocks landing inside the body, and the ones its exits leave to outside it.
            builder.let("inner", _str_list(builder)),
            builder.let("foreign", _str_list(builder)),
            _for_index(
                builder,
                insts,
                "x0",
                "j",
                builder.if_only(
                    and_bool(builder, in_range(_c(builder, "j")), _kind_is(builder, builder.use("x0"), "land")),
                    push(builder, builder.use("inner"), _lbl(builder, builder.use("x0"))),
                ),
            ),
            _for_index(
                builder,
                insts,
                "x0",
                "j",
                builder.if_only(
                    and_bool(
                        builder,
                        and_bool(builder, in_range(_c(builder, "j")), _kind_is(builder, builder.use("x0"), "exit")),
                        and_bool(
                            builder,
                            builder.not_(builder.equal(_lbl(builder, builder.use("x0")), k)),
                            and_bool(
                                builder,
                                builder.not_(_has(builder, builder.use("inner"), _lbl(builder, builder.use("x0")))),
                                builder.not_(_has(builder, builder.use("foreign"), _lbl(builder, builder.use("x0")))),
                            ),
                        ),
                    ),
                    push(builder, builder.use("foreign"), _lbl(builder, builder.use("x0"))),
                ),
            ),
            count_let(builder, "nf"),
            count_loop(builder, "nf", builder.use("foreign")),
            builder.let("multi", builder.module_builder.operator_gt(_c(builder, "nf"), number(builder, 0))),
            builder.let("valued", builder.field(_m(builder, builder.use("land"), "value"), "is_some")),
            builder.let(
                "rty",
                builder.if_else(
                    builder.use("multi"),
                    builder.string_constant("int"),
                    builder.if_else(
                        builder.use("valued"),
                        builder.field(_m(builder, builder.use("land"), "value"), "value"),
                        builder.string_constant("void"),
                    ),
                ),
            ),
            builder.let("gname", builder.call_method(argument(builder, "mod"), "mint", builder.string("blk"))),
            # The function's body: its own exits return its value (or 0, the caller branching on the label it
            # left by), the others store theirs and return their label's index.
            builder.let("bd", insts_new(builder)),
            _for_index(
                builder,
                insts,
                "x0",
                "j",
                builder.if_only(
                    in_range(_c(builder, "j")),
                    builder.if_else(
                        and_bool(
                            builder,
                            _kind_is(builder, builder.use("x0"), "exit"),
                            builder.equal(_lbl(builder, builder.use("x0")), k),
                        ),
                        builder.if_else(
                            builder.use("multi"),
                            builder.sequence(
                                store(builder.use("x0"), k),
                                push(builder, builder.use("bd"), ret_text(builder.string_constant("0"))),
                            ),
                            builder.if_else(
                                builder.use("valued"),
                                push(
                                    builder,
                                    builder.use("bd"),
                                    ret_text(builder.field(_m(builder, builder.use("x0"), "value"), "value")),
                                ),
                                push(builder, builder.use("bd"), inst(builder, builder.string_constant("return;"))),
                            ),
                        ),
                        builder.if_else(
                            and_bool(
                                builder,
                                _kind_is(builder, builder.use("x0"), "exit"),
                                _has(builder, builder.use("foreign"), _lbl(builder, builder.use("x0"))),
                            ),
                            builder.sequence(
                                store(builder.use("x0"), _lbl(builder, builder.use("x0"))),
                                _for_index(
                                    builder,
                                    builder.use("foreign"),
                                    "f0",
                                    "fi",
                                    builder.if_only(
                                        builder.equal(builder.use("f0"), _lbl(builder, builder.use("x0"))),
                                        push(
                                            builder,
                                            builder.use("bd"),
                                            ret_text(to_string(builder, _add(builder, _c(builder, "fi"), 1))),
                                        ),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("bd"), builder.use("x0")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.use("multi"), push(builder, builder.use("bd"), ret_text(builder.string_constant("0")))
            ),
            builder.let(
                "fbody",
                _lower(
                    builder,
                    builder.use("bd"),
                    builder.if_else(
                        builder.use("multi"),
                        builder.option_some(
                            insts_lt(builder),
                            builder.list_new(
                                lowered_object_type(builder, "ginst"), ret_text(builder.string_constant("0"))
                            ),
                        ),
                        builder.if_else(
                            builder.use("valued"),
                            builder.option_none(insts_lt(builder)),
                            builder.option_some(
                                insts_lt(builder),
                                builder.list_new(
                                    lowered_object_type(builder, "ginst"),
                                    inst(builder, builder.string_constant("return;")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # Its parameters: the enclosing function's parameters and the locals declared outside the body, which
            # the body reads (`in`) or writes (`inout`).
            builder.let("reads", _str_list(builder)),
            builder.let("writes", _str_list(builder)),
            builder.foreach(
                builder.use("fbody"),
                "y0",
                builder.sequence(
                    builder.foreach(
                        host_call(builder, "h_flow_ids", _m(builder, builder.use("y0"), "text")),
                        "id",
                        push(builder, builder.use("reads"), builder.use("id")),
                    ),
                    builder.foreach(
                        _m(builder, builder.use("y0"), "writes"),
                        "id",
                        push(builder, builder.use("writes"), builder.use("id")),
                    ),
                ),
            ),
            builder.let("cands", insts_new(builder)),
            builder.foreach(argument(builder, "params"), "y0", push(builder, builder.use("cands"), builder.use("y0"))),
            _for_index(
                builder,
                insts,
                "x0",
                "j",
                builder.if_only(
                    and_bool(
                        builder, builder.not_(in_range(_c(builder, "j"))), _kind_is(builder, builder.use("x0"), "decl")
                    ),
                    push(builder, builder.use("cands"), builder.use("x0")),
                ),
            ),
            builder.let("sig", _str_list(builder)),
            builder.let("args", _str_list(builder)),
            builder.let("inouts", _str_list(builder)),
            builder.foreach(
                builder.use("cands"),
                "c0",
                builder.sequence(
                    builder.let("cn", _lbl(builder, builder.use("c0"))),
                    builder.let("cty", builder.field(_m(builder, builder.use("c0"), "value"), "value")),
                    builder.if_else(
                        _has(builder, builder.use("writes"), builder.use("cn")),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("sig"),
                                builder.concatenate(
                                    builder.string("inout "), builder.use("cty"), builder.string(" "), builder.use("cn")
                                ),
                            ),
                            push(builder, builder.use("args"), builder.use("cn")),
                            push(builder, builder.use("inouts"), builder.use("cn")),
                        ),
                        builder.if_only(
                            _has(builder, builder.use("reads"), builder.use("cn")),
                            builder.sequence(
                                push(
                                    builder,
                                    builder.use("sig"),
                                    builder.concatenate(
                                        builder.string("in "),
                                        builder.use("cty"),
                                        builder.string(" "),
                                        builder.use("cn"),
                                    ),
                                ),
                                push(builder, builder.use("args"), builder.use("cn")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("all", _str_list(builder)),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(
                    builder.use("rty"),
                    builder.string(" "),
                    builder.use("gname"),
                    builder.string("("),
                    builder.join(builder.use("sig"), ", "),
                    builder.string(") {"),
                ),
            ),
            builder.foreach(
                host_call(builder, "h_flow_render", builder.use("fbody")),
                "l0",
                push(builder, builder.use("all"), builder.use("l0")),
            ),
            push(builder, builder.use("all"), builder.string("}")),
            builder.call_method(argument(builder, "mod"), "func_text", builder.join(builder.use("all"), "\n")),
            # The call replacing the body.
            builder.let(
                "call",
                builder.concatenate(
                    builder.use("gname"),
                    builder.string("("),
                    builder.join(builder.use("args"), ", "),
                    builder.string(")"),
                ),
            ),
            builder.let("rep", insts_new(builder)),
            builder.if_else(
                builder.use("multi"),
                builder.sequence(
                    builder.let("w", builder.call_method(argument(builder, "mod"), "fresh", builder.tuple())),
                    push(
                        builder,
                        builder.use("rep"),
                        _decl_writes(builder, builder.use("w"), builder.use("call"), builder.use("inouts")),
                    ),
                    _for_index(
                        builder,
                        builder.use("foreign"),
                        "f0",
                        "fi",
                        push(
                            builder,
                            builder.use("rep"),
                            ctl_inst(
                                builder,
                                "if",
                                builder.concatenate(
                                    builder.string("if ("),
                                    builder.use("w"),
                                    builder.string(" == "),
                                    to_string(builder, _add(builder, _c(builder, "fi"), 1)),
                                    builder.string(") {"),
                                ),
                            ),
                        ),
                        push(builder, builder.use("rep"), exit_inst(builder, builder.use("f0"), _none(builder))),
                        push(builder, builder.use("rep"), ctl_inst(builder, "close", "}")),
                    ),
                ),
                builder.if_else(
                    builder.use("valued"),
                    builder.sequence(
                        push(builder, builder.use("inouts"), k),
                        push(
                            builder,
                            builder.use("rep"),
                            inst_writes(
                                builder,
                                builder.concatenate(k, builder.string(" = "), builder.use("call"), builder.string(";")),
                                builder.use("inouts"),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("rep"),
                        inst_writes(
                            builder,
                            builder.concatenate(builder.use("call"), builder.string(";")),
                            builder.use("inouts"),
                        ),
                    ),
                ),
            ),
            builder.let("out", insts_new(builder)),
            _for_index(
                builder,
                insts,
                "x0",
                "j",
                builder.if_only(
                    builder.equal(_c(builder, "j"), _c(builder, "s")),
                    builder.foreach(builder.use("rep"), "y0", push(builder, builder.use("out"), builder.use("y0"))),
                ),
                builder.if_only(
                    builder.not_(in_range(_c(builder, "j"))), push(builder, builder.use("out"), builder.use("x0"))
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )


def _decl_writes(builder, name, call, writes):
    """`int name = call;`, the call assigning `writes` (its `inout` arguments)."""
    return _ginst(
        builder,
        "decl",
        builder.concatenate(builder.string("int "), name, builder.string(" = "), call, builder.string(";")),
        _some(builder, name),
        _some(builder, builder.string_constant("int")),
        writes,
    )
