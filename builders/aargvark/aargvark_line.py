"""aargvark-line.atz: a command line typed as one string (a readline app's input) split into tokens, for any target:
`gen_line((parser, ops, text, cursor))` is the constant function a layer's function body calls (the parser and the
ops are aargvark.atz's, of the layer), yielding an `aargvark_line_result`.

Tokens are separated by spaces and tabs. Outside quotes a backslash takes the next char as it is; `'...'` takes
everything up to the next `'`; inside `"..."` a backslash before `"` or `\\` takes that char (before any other char
it is itself). Quotes join with what is around them (`a"b c"d` is one token `ab cd`); an empty quote is an empty
token.

`cursor` is the index of the cursor in `text` (the target's string indices: UTF-16 code units on js, bytes on wasm
and llvm), or negative for a whole line. With a whole line the result is `ok` with the tokens and the mode `run`, or
`unterminated` (the index of the quote left open). With a cursor only the text before it is split (what follows is ignored): the mode is
`complete_partial` when the cursor is inside or at the end of a token (an open quote included: the token so far is
the last one, unquoted), else `complete_empty`; the result is always `ok`. So `parse(tokens, mode)` of an
`ok` line is the parse or the completion the line asks for."""

from ..eco_mb import p
from ..model.gen import cf_impl
from ..target_mb import body, staged_in
from . import aargvark, parser
from .parser import args, false_, int_, lo, op, or_, push, s_, true_, variant_named
from .syntax import T_LINE, T_LINE_RESULT, T_MODE, MODES

FILE = "aargvark-line.atz"

SPACE, TAB, SQUOTE, DQUOTE, BACKSLASH = 32, 9, 39, 34, 92


def _snippet(e):
    text = graft_v(e, "text")
    cursor = graft_v(e, "cursor")
    v = e.v
    add = e.mb.operator_add
    eq = e.eq
    j1 = add(v("__j"), int_(e, 1))

    def set_(name, value):
        return e.mb.set(v(name), value)

    def append(piece):
        return set_("__cur", op(e, "cat", v("__cur"), piece))

    def char_at(index):
        return op(e, "slice", text, index, add(index, int_(e, 1)))

    def is_(c, code):
        return eq(c, int_(e, code))

    def mode(name):
        return op(e, "variant", lo(e, "vm_" + name), e.tup())

    in_single = e.if_else(is_(v("__c"), SQUOTE), set_("__q", int_(e, 0)), append(char_at(v("__j"))))
    in_double = e.if_else(
        is_(v("__c"), DQUOTE),
        set_("__q", int_(e, 0)),
        e.if_else(
            e.if_else(is_(v("__c"), BACKSLASH), e.mb.operator_lt(j1, v("__lim")), false_(e)),
            e.seq(
                e.let("__nx", op(e, "code_at", text, j1)),
                e.if_else(
                    or_(e, is_(v("__nx"), DQUOTE), is_(v("__nx"), BACKSLASH)),
                    e.seq(append(char_at(j1)), set_("__j", j1)),
                    append(char_at(v("__j"))),
                ),
            ),
            append(char_at(v("__j"))),
        ),
    )
    unquoted = e.if_else(
        or_(e, is_(v("__c"), SPACE), is_(v("__c"), TAB)),
        e.if_only(
            v("__in"),
            e.seq(push(e, v("__toks"), v("__cur")), set_("__cur", s_(e, "")), set_("__in", false_(e))),
        ),
        e.if_else(
            or_(e, is_(v("__c"), SQUOTE), is_(v("__c"), DQUOTE)),
            e.seq(set_("__q", v("__c")), set_("__qs", v("__j")), set_("__in", true_(e))),
            e.if_else(
                is_(v("__c"), BACKSLASH),
                e.seq(
                    set_("__in", true_(e)),
                    e.if_only(e.mb.operator_lt(j1, v("__lim")), e.seq(append(char_at(j1)), set_("__j", j1))),
                ),
                e.seq(append(char_at(v("__j"))), set_("__in", true_(e))),
            ),
        ),
    )
    whole = e.mb.operator_lt(cursor, int_(e, 0))
    return e.mb.labeled(
        "__ln",
        e.seq(
            e.let("__n", op(e, "str_len", text)),
            e.let("__lim", v("__n")),
            e.if_only(
                e.if_else(e.mb.operator_ge(cursor, int_(e, 0)), e.mb.operator_lt(cursor, v("__n")), false_(e)),
                set_("__lim", cursor),
            ),
            e.let("__toks", op(e, "list_new", lo(e, "strs_ref"))),
            e.let("__cur", s_(e, "")),
            e.let("__in", false_(e)),
            e.let("__q", int_(e, 0)),
            e.let("__qs", int_(e, -1)),
            e.let("__j", int_(e, 0)),
            e.mb.labeled(
                "__lp",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(v("__j"), v("__lim")), e.mb.return_label("__lp")),
                        e.let("__c", op(e, "code_at", text, v("__j"))),
                        e.if_else(
                            is_(v("__q"), SQUOTE), in_single, e.if_else(is_(v("__q"), DQUOTE), in_double, unquoted)
                        ),
                        set_("__j", add(v("__j"), int_(e, 1))),
                    )
                ),
            ),
            e.if_only(
                e.if_else(whole, e.not_(is_(v("__q"), 0)), false_(e)),
                e.mb.return_to("__ln", op(e, "variant", lo(e, "vl_unterminated"), v("__qs"))),
            ),
            # the last token (the current string revived after it moves, as inside the loop)
            e.if_only(v("__in"), e.seq(push(e, v("__toks"), v("__cur")), set_("__cur", s_(e, "")))),
            e.mb.return_to(
                "__ln",
                op(
                    e,
                    "variant",
                    lo(e, "vl_ok"),
                    e.mb.as_(
                        e.rec(
                            p("tokens", v("__toks")),
                            p(
                                "mode",
                                e.if_else(
                                    whole,
                                    mode("run"),
                                    e.if_else(v("__in"), mode("complete_partial"), mode("complete_empty")),
                                ),
                            ),
                        ),
                        lo(e, "line_t"),
                    ),
                ),
            ),
        ),
    )


def graft_v(e, name):
    return parser.graft(e, e.v(name))


def module(e):
    top = [
        e.let("ag", e.import_local("ag", aargvark.FILE)),
        e.let("parser", e.fld(e.v("ag"), "parser")),
        e.let("d", e.define()),
        e.let("gen_line_b", e.call_m(e.v("d"), "const_func", e.s("aargvark_line.gen_line"))),
    ]
    cf_impl(
        e,
        top,
        "gen_line",
        body(
            e,
            *args(e, "aargvark_line.gen_line", [("text", None), ("cursor", None)]),
            e.let("line_t", e.call_m(e.v("parser"), "type", e.call_m(e.v("sp"), "fixed", e.s(T_LINE)))),
            e.let("vl_ok", variant_named(e, e.call_m(e.v("sp"), "fixed", e.s(T_LINE_RESULT)), "ok")),
            e.let(
                "vl_unterminated", variant_named(e, e.call_m(e.v("sp"), "fixed", e.s(T_LINE_RESULT)), "unterminated")
            ),
            *[e.let("vm_" + m, variant_named(e, e.call_m(e.v("sp"), "fixed", e.s(T_MODE)), m)) for m in MODES],
            parser._ret_code(e, staged_in(e, _snippet(e))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("gen_line", e.fld(e.v("gen_line_b"), "func")))))
    return top
