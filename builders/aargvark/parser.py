"""The parser generator of aargvark.atz (aargvark.py's module docstring is the contract): the parser object a layer
makes, and the constant functions that compose a parse function's body for the body's target over the layer's ops.

The generated code keeps everything in one parse state value (the layer's object type over `spec.state()`): the
tokens, the index of the next token `i`, the cursor `cur` (-1 when not completing), the `end` of the tokens parsed
(the cursor when completing), the cursor token's `prefix`, each level's next positional and each node's value so
far. A level's code is a loop over the tokens: the cursor completes, `-h`/`--help` stops with the level's help, an
accepted flag (the level's own, an ancestor's in scope) takes its value, anything else is the next positional's;
past the tokens the level's struct is assembled. Help, completion and errors stop the parse through the layer's
`stop` op (the layer's function catches the result); the constant functions call each other from the code they
make, so nested levels are composed inside their parent's loop."""

from ..eco_mb import p
from ..json import json
from ..target_mb import (
    a,
    bim,
    body,
    cast_value,
    code_none,
    code_t,
    const_arg,
    cv_no,
    cv_of,
    cve_code,
    graft,
    loc,
    lt,
    ok_cve,
    ret_m,
    staged_in,
    tuple_elements,
    unwrap_cve_m,
    t,
    unwrap_m,
    xx,
)
from ..model.gen import cf_impl, map_lookup
from . import syntax
from .syntax import (
    LEX,
    T_CHILD,
    T_ENTRY,
    T_ERROR,
    T_EXPECTED,
    T_EXPECTED_VALUE,
    T_HELP,
    T_SECTION,
    T_RESULT,
    lex_accepts,
    lex_step,
    method,
    panic,
    state_key_node,
    state_key_pos,
    str_t,
)

# A snippet in a constant function's body sits this deep below the module.
SNIPPET = 2

# The layer's ops: constant functions over (parser, layout, ...), each composing code. Each argument is (name, kind):
# `code` a code value, `vt` a value type (types.py) and `member` a union's variant (constants), `str` a constant
# string. Strings, lists and maps are the target's own; a list's or map's elements are read by index.
OPS = {
    "str": [("text", "str")],
    "str_len": [("s", "code")],
    "code_at": [("s", "code"), ("i", "code")],
    "index_of": [("s", "code"), ("x", "code")],
    "slice": [("s", "code"), ("from", "code"), ("to", "code")],
    "split": [("s", "code"), ("x", "code")],
    "starts_with": [("s", "code"), ("x", "code")],
    "str_eq": [("s", "code"), ("x", "code")],
    "cat": [("s", "code"), ("x", "code")],
    "str_value": [("s", "code")],
    "list_new": [("ref", "vt")],
    "list_len": [("ref", "vt"), ("l", "code")],
    "list_at": [("ref", "vt"), ("l", "code"), ("i", "code")],
    "map_new": [("ref", "vt")],
    "map_put": [("ref", "vt"), ("m", "code"), ("k", "code"), ("v", "code")],
    "map_has": [("ref", "vt"), ("m", "code"), ("k", "code")],
    "map_len": [("ref", "vt"), ("m", "code")],
    "map_key_at": [("ref", "vt"), ("m", "code"), ("i", "code")],
    "map_value_at": [("ref", "vt"), ("m", "code"), ("i", "code")],
    "parse_int": [("ref", "vt"), ("s", "code")],
    "parse_float": [("ref", "vt"), ("s", "code")],
    "num_text": [("ref", "vt"), ("v", "code")],
    "some": [("ref", "vt"), ("v", "code")],
    "none": [("ref", "vt")],
    "variant": [("vr", "member"), ("pl", "code")],
    "take": [("ref", "vt"), ("v", "code")],
    "borrow": [("ref", "vt"), ("v", "code")],
}


def layer_ops(e, top, layer, bodies):
    """Module statements of a layer (its definition set bound as `d`, its layout object type as `layout`): each op's
    constant function `<layer>.<name>` over its `bodies[name]`, and `ops`, the record of them all."""
    for name in OPS:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s(layer + "." + name))))
    for name in OPS:
        cf_impl(e, top, name, body(e, *layer_op_args(e, layer, name, e.lower(t(e, "layout"))), bodies[name]))
    top.append(e.let("ops", e.rec(*[p(n, e.fld(e.v(n + "_b"), "func")) for n in OPS])))


def layer_op_args(e, layer, name, layout_t):
    """Host statements binding the arguments of a layer's op `name` (in its body, one stage below the layer module,
    which imports aargvark.atz as `ag`): `parser`, `g` (the layer's layout, of the host type `layout_t`), then the
    op's own by their kinds."""
    label = layer + "." + name
    specs = OPS[name]
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", 2 + len(specs))
    out += const_arg(
        e,
        label,
        e.call_m(e.v("__t"), "get", e.int_of(0)),
        ("obj", e.lower(e.fld(e.v("ag"), "parser", "type"))),
        "parser",
    )
    out += const_arg(e, label, e.call_m(e.v("__t"), "get", e.int_of(1)), ("obj", layout_t), "g")
    for i, (arg_name, kind) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(2 + i))
        if kind == "code":
            out.append(e.let(arg_name, cv))
        elif kind == "str":
            out += const_arg(e, label, cv, "str", arg_name)
        else:
            out += const_arg(e, label, cv, ("obj", e.lower(e.fld(e.v("ag"), kind, "type"))), arg_name)
    return out


# The parser's types (eval types of the layer).
PARSER_TYPES = ["state_t", "int_t", "str_t", "bool_t"]

CONST_FNS = [
    "gen_parse",
    "gen_frame",
    "gen_complete",
    "gen_flags",
    "gen_flag",
    "gen_positionals",
    "gen_positional",
    "gen_value",
    "gen_pair_put",
    "gen_starts",
    "gen_lex",
    "gen_assemble",
]

EXPECTED_TAGS = ["value", "subcommand", "end", "flag_once", "flag_required", "key_once"]


# --- generated code pieces (expressions inside snippets) ---


def _up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def lo(e, name):
    """A host binding of the constant function's body, lowered into a snippet."""
    return e.lower(e.v(name))


def _st(e):
    return graft(e, e.v("st"))


def _bk(e, name):
    """A bookkeeping field of the parse state (a place)."""
    return e.fld(_st(e), name)


def _sk(e, key_bind):
    """The parse state's field keyed by the host string `key_bind` (a place)."""
    return e.mb.field(_st(e), lo(e, key_bind))


def int_(e, n):
    return e.mb.as_(e.n(n), lo(e, "int_t"))


def _int_lo(e, bind):
    return e.mb.as_(lo(e, bind), lo(e, "int_t"))


def s_(e, text):
    """A constant string as the target's string (the layer's `str` op)."""
    return op(e, "str", e.s(text))


def s_lo(e, bind):
    """The host string bound as `bind` as the target's string."""
    return op(e, "str", lo(e, bind))


def str_eq(e, a_, b_):
    return op(e, "str_eq", a_, b_)


def _tk(e):
    """The tokens (a list of the target's strings), grafted."""
    return graft(e, e.v("toks"))


def field_option(e, key, ref_bind, some_body, none_body):
    """A statement reading the state's option field `key` (of the option type bound as `ref_bind`, whose element is
    the element ref `ref_bind + "_e"`): the field matched (an owned payload moves out into the case) and assigned
    again in either arm before `some_body` or `none_body`, so the state is whole on every path."""
    return e.seq(
        e.match_of(
            key,
            "__fx",
            None,
            p(
                "some",
                e.seq(
                    e.mb.set(key, op(e, "some", lo(e, ref_bind + "_e"), take(e, ref_bind + "_e", e.v("__fx")))),
                    some_body,
                ),
            ),
            p("none", e.seq(e.mb.set(key, op(e, "none", lo(e, ref_bind + "_e"))), none_body)),
        ),
    )


def field_take(e, key, ref_bind, init_bind, missing_bind=None):
    """Host expression: the code value of the state field `key` (of the value type bound as `ref_bind`) moved out,
    the field then assigned its first value (the code value bound as `init_bind`) so the state stays whole. An
    option is matched in place and its payload taken whole into a binding before the field is assigned (a binding
    of the field itself would be a reference to it); the option is made again, or with `missing_bind` (the code value
    of a stop) the payload is the value and its absence that stop. Any other value moves out by binding it."""
    reset = e.mb.set(key, graft(e, e.v(init_bind)))
    elem = lo(e, "__fte")
    held = e.let("__fy", take(e, "__fte", e.v("__fx")))
    if missing_bind is None:
        present = op(e, "some", elem, take(e, "__fte", e.v("__fy")))
        absent_after = e.mb.return_to("__ft", op(e, "none", elem))
    else:
        present = take(e, "__fte", e.v("__fy"))
        absent_after = graft(e, e.v(missing_bind))
    # the option taken whole out of the field (a new value, not a reference to the field), the field reset, then
    # the option matched
    option = e.mb.labeled(
        "__ft",
        e.seq(
            e.let("__fo", take(e, ref_bind, key)),
            reset,
            e.match_of(
                e.v("__fo"),
                "__fx",
                None,
                p("some", e.seq(held, e.mb.return_to("__ft", present))),
                p("none", absent_after),
            ),
        ),
    )
    moved = e.mb.labeled(
        "__ft",
        e.seq(e.let("__fm", key), reset, e.mb.return_to("__ft", take(e, ref_bind, e.v("__fm")))),
    )
    return e.match_of(
        e.call_m0(e.v(ref_bind), "view"),
        "__ftv",
        staged_in(e, moved),
        p(
            "option",
            e.mb.labeled(
                "__fth",
                e.seq(e.let("__fte", e.fld(e.v("__ftv"), "elem")), e.mb.return_to("__fth", staged_in(e, option))),
            ),
        ),
    )


def option_elem(e, bind, ref_expr):
    """Host statement binding `bind` to the element of the option value type `ref_expr`."""
    return e.let(
        bind,
        e.match_of(
            e.call_m0(ref_expr, "view"), "__oe", panic(e, e.s("not an option")), p("option", e.fld(e.v("__oe"), "elem"))
        ),
    )


def take(e, ref_bind, v):
    """`v` (a binding of a value of the value type bound as `ref_bind`) moved out of its binding."""
    return op(e, "take", lo(e, ref_bind), v)


def each(e, label, list_expr, ref_bind, item, body_):
    """A statement: `body_` for each element of the list `list_expr` (of the value type bound as `ref_bind`), bound as
    `item`, read by index (`label` names the loop's block and index). The list is bound through the layer's `borrow`
    (a place stays where it is)."""
    i = e.v(label + "_i")
    return e.seq(
        e.let(label + "_l", op(e, "borrow", lo(e, ref_bind), list_expr)),
        e.let(label + "_i", int_(e, 0)),
        e.mb.labeled(
            label,
            e.mb.loop(
                e.seq(
                    e.if_only(
                        e.mb.operator_ge(i, op(e, "list_len", lo(e, ref_bind), e.v(label + "_l"))),
                        e.mb.return_label(label),
                    ),
                    e.let(item, op(e, "list_at", lo(e, ref_bind), e.v(label + "_l"), i)),
                    body_,
                    e.mb.set(i, e.mb.operator_add(i, int_(e, 1))),
                )
            ),
        ),
    )


def true_(e):
    return e.mb.as_(e.b(True), lo(e, "bool_t"))


def false_(e):
    return e.mb.as_(e.b(False), lo(e, "bool_t"))


def or_(e, a_, b_):
    return e.if_else(a_, true_(e), b_)


def and_(e, a_, b_):
    return e.if_else(a_, b_, false_(e))


def stmt(e, expr):
    """`expr` as a statement: whatever it yields (a js `push` its new length, a map's `set` the map) dropped."""
    return e.seq(expr, e.seq())


def push(e, list_, value):
    return stmt(e, e.push(list_, value))


def incr(e, place):
    return e.mb.set(place, e.mb.operator_add(place, int_(e, 1)))


def op(e, name, *args):
    """A call of the layer's op `name` from generated code: its code spliced where the call is."""
    return e.call(graft(e, e.v("op_" + name)), e.tup(lo(e, "parser"), lo(e, "tg"), *args))


def gen(e, name, *args):
    """A call of this module's constant function `name` from generated code over the parser, the ops and `args`."""
    return e.call(_up(e, e.fld(e.v(name + "_b"), "func")), e.tup(lo(e, "parser"), graft(e, e.v("ops")), *args))


def _stop(e, result):
    """Code leaving the parse with the result `result`: a return to `gen_parse`'s block, which every snippet sits
    inside (the constant functions are called from the code they make)."""
    return e.mb.return_to("__p", result)


def _result(e, vr_bind, payload):
    return op(e, "variant", lo(e, vr_bind), payload)


def _err(e, at, tag, payload=None):
    """Code stopping the parse with an error at the token index `at`."""
    expected = op(e, "variant", lo(e, "vx_" + tag), e.tup() if payload is None else payload)
    # the index as a plain int (a state field read is a place of the state, which the stop drops)
    return _stop(
        e,
        _result(
            e,
            "vr_error",
            e.mb.as_(e.rec(p("at", e.mb.as_(at, lo(e, "int_t"))), p("expected", expected)), lo(e, "error_t")),
        ),
    )


def _err_value(e, disp_bind="disp", what_bind="what"):
    """Code stopping with: a value of the node shown as `disp_bind` of the shape shown as `what_bind` was expected
    at the current token."""
    return _err(
        e,
        _bk(e, "i"),
        "value",
        e.mb.as_(e.rec(p("node", s_lo(e, disp_bind)), p("shape", s_lo(e, what_bind))), lo(e, "evalue_t")),
    )


# --- host helpers (statements and expressions in the constant functions' bodies) ---


def args(e, label, specs):
    """Host statements binding a constant function's tuple argument: the parser, the layer's ops (bound as
    `op_<name>`), then `specs`, (name, spec) pairs: a spec None takes the code value as it is, else a `const_arg`
    spec. The parser's spec is bound as `sp`, its target as `tg`, its types by name, and the fixed handles, types
    and variants (`_fixed`)."""
    specs = [("parser", ("obj", lt(e, "parser"))), ("ops", None), *specs]
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", len(specs))
    for i, (name, spec) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(i))
        if spec is None:
            out.append(e.let(name, cv))
        else:
            out += const_arg(e, label, cv, spec, name, name)
        if name == "parser":
            out.append(e.let("tg", e.call_m0(e.v("parser"), "target")))
            out.append(e.let("sp", e.call_m0(e.v("parser"), "spec")))
            for tname in PARSER_TYPES:
                out.append(e.let(tname, e.call_m0(e.v("parser"), tname)))
            out += _fixed(e)
        if name == "ops":
            json.take_fields(e, out, e.v("ops"), list(OPS), "op_")
    return out


def obj_spec(e, kind):
    return ("obj", lt(e, kind))


def member_named(e, handle_expr, name):
    """Host expression: the member `name` of a declared type (types.py)."""
    return e.mb.labeled(
        "__mf",
        e.seq(
            e.foreach(
                e.call_m0(handle_expr, "members"),
                "__mv",
                e.if_only(e.eq(e.call_m0(e.v("__mv"), "name"), e.s(name)), e.mb.return_to("__mf", e.v("__mv"))),
            ),
            panic(e, e.s("no member " + name)),
        ),
    )


def variant_named(e, decl_expr, name):
    return member_named(e, decl_expr, name)


def _handle(e, name):
    return e.call_m(e.v("sp"), "fixed", e.s(name))


def _fixed(e):
    """Host statements binding the fixed types' pieces the generated code uses: `vr_<name>` the result variants,
    `vx_<tag>` the expected variants, the struct types (`error_t`, `evalue_t`, `help_t`, `entry_t`, `child_t`,
    `section_t`),
    the refs `str_ref` (a string) and `strs_ref` (a list of them), `entries_ref`, `children_ref` and `sections_ref`
    (the help's lists) and `origin_ref` (an entry's origin, an option of a string)."""
    out = []
    for name in ["value", "help", "complete", "error"]:
        out.append(e.let("vr_" + name, variant_named(e, _handle(e, T_RESULT), name)))
    for tag in EXPECTED_TAGS:
        out.append(e.let("vx_" + tag, variant_named(e, _handle(e, T_EXPECTED), tag)))
    for bind, name in [
        ("error_t", T_ERROR),
        ("evalue_t", T_EXPECTED_VALUE),
        ("help_t", T_HELP),
        ("entry_t", T_ENTRY),
        ("child_t", T_CHILD),
        ("section_t", T_SECTION),
    ]:
        out.append(e.let(bind, e.call_m(e.v("parser"), "type", _handle(e, name))))
    # the string and list-of-strings types, as the fixed types hold them (any module reads them off the spec)
    out.append(e.let("strs_ref", e.call_m0(member_named(e, _handle(e, T_RESULT), "complete"), "type")))
    out.append(
        e.let(
            "str_ref",
            e.match_of(
                e.call_m0(e.v("strs_ref"), "view"),
                "__sr",
                panic(e, e.s("the complete variant is not a list")),
                p("list", e.fld(e.v("__sr"), "elem")),
            ),
        )
    )
    out.append(e.let("entries_ref", e.call_m0(member_named(e, _handle(e, T_HELP), "entries"), "type")))
    out.append(e.let("children_ref", e.call_m0(member_named(e, _handle(e, T_HELP), "children"), "type")))
    out.append(e.let("sections_ref", e.call_m0(member_named(e, _handle(e, T_HELP), "sections"), "type")))
    out.append(e.let("origin_ref", e.call_m0(member_named(e, _handle(e, T_ENTRY), "origin"), "type")))
    return out


def _ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def _codes_new(e, bind):
    return e.let(bind, e.list_new(code_t(e)))


def _push_code(e, list_name, cv):
    return e.push(e.v(list_name), cve_code(e, cv))


def _seq_codes(e, list_expr):
    """The code value sequencing the codes in the host list `list_expr`."""
    return cv_no(
        e,
        unwrap_m(
            e,
            bim(e, e.mb.eval_target(), "seq", e.fld(xx(e), "target"), e.rec(p("loc", loc(e)), p("entries", list_expr))),
            e.mb.types_cve(),
        ),
    )


def _get0(e, bind):
    return e.call_m(e.v(bind), "get", e.int_of(0))


def _set0(e, bind, cv):
    return e.call_m(e.v(bind), "set", e.tup(e.int_of(0), cv))


def list_lit(e, bind, ref_bind, items, item, elem_cv):
    """Host statements binding `bind` to the code value of a list of the ref bound as `ref_bind`: an element per item
    of the host list `items` (bound as `item`), `elem_cv` (a host expression over it) its code value."""
    return [
        e.let(bind + "_h", e.list_new(e.mb.types_cve(), staged_in(e, op(e, "list_new", lo(e, ref_bind))))),
        e.foreach(
            items,
            item,
            _set0(
                e,
                bind + "_h",
                staged_in(
                    e,
                    e.mb.labeled(
                        "__ll",
                        e.seq(
                            e.let("__l", graft(e, _get0(e, bind + "_h"))),
                            push(e, e.v("__l"), graft(e, elem_cv)),
                            e.mb.return_to("__ll", take(e, ref_bind, e.v("__l"))),
                        ),
                    ),
                ),
            ),
        ),
        e.let(bind, _get0(e, bind + "_h")),
    ]


def _strings_lit(e, bind, items_expr):
    """Host statements binding `bind` to the code value of a list of the host strings `items_expr`."""
    return list_lit(e, bind, "strs_ref", items_expr, "__si", staged_in(e, s_lo(e, "__si")))


def _complete_cv(e, bind, cands_expr):
    """Host statements binding `bind` to the code stopping with the candidates `cands_expr` (host strings) that
    start with the cursor token's prefix."""
    return [
        *_strings_lit(e, bind + "_l", cands_expr),
        e.let(
            bind,
            staged_in(
                e,
                e.seq(
                    e.let("__out", op(e, "list_new", lo(e, "strs_ref"))),
                    # the cursor's token, partly typed (complete_partial), or none past the tokens (complete_empty)
                    e.let(
                        "__pre",
                        e.if_else(
                            e.mb.operator_lt(_bk(e, "cur"), op(e, "list_len", lo(e, "strs_ref"), _tk(e))),
                            # a copy: both arms are owned strings
                            op(e, "str_value", op(e, "list_at", lo(e, "strs_ref"), _tk(e), _bk(e, "cur"))),
                            s_(e, ""),
                        ),
                    ),
                    each(
                        e,
                        "__cl",
                        graft(e, e.v(bind + "_l")),
                        "strs_ref",
                        "__cd",
                        e.if_only(
                            op(e, "starts_with", e.v("__cd"), e.v("__pre")),
                            push(e, e.v("__out"), op(e, "str_value", e.v("__cd"))),
                        ),
                    ),
                    _stop(e, _result(e, "vr_complete", e.v("__out"))),
                ),
            ),
        ),
    ]


def initial(e, ref_expr):
    """Host expression: the code value of a parse state field's first value, by its ref: none, false, 0, the empty
    string, an empty list or map."""
    return e.mb.labeled(
        "__in",
        e.seq(
            e.let("__ir", ref_expr),
            e.mb.return_to(
                "__in",
                e.match_of(
                    e.call_m0(e.v("__ir"), "view"),
                    "__iv",
                    panic(e, e.s("a parse state field has no first value")),
                    p(
                        "option",
                        e.mb.labeled(
                            "__io",
                            e.seq(
                                e.let("__ie", e.fld(e.v("__iv"), "elem")),
                                e.mb.return_to("__io", staged_in(e, op(e, "none", lo(e, "__ie")))),
                            ),
                        ),
                    ),
                    p("bool", staged_in(e, false_(e))),
                    p("int", staged_in(e, int_(e, 0))),
                    p("string", staged_in(e, s_(e, ""))),
                    p("list", staged_in(e, op(e, "list_new", lo(e, "__ir")))),
                    p("map", staged_in(e, op(e, "map_new", lo(e, "__ir")))),
                ),
            ),
        ),
    )


def _record_cv(e, type_expr, fields_bind):
    """Host expression: the code value of the record of the field code values in the map `fields_bind` (field name
    -> eresult(cve)) cast to `type_expr`."""
    return unwrap_cve_m(
        e,
        cast_value(
            e,
            xx(e),
            loc(e),
            type_expr,
            cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v(fields_bind))),
        ),
    )


def _fields_new(e, bind):
    return e.let(bind, e.map_new(e.mb.types_constkey(), e.call(e.mb.types_eresult(), e.mb.types_cve())))


def _field_put(e, bind, name_expr, cv):
    return e.call_m(e.v(bind), "put", e.tup(syntax.key(e, name_expr), e.eresult_ok(e.mb.types_cve(), cv)))


def _host_call(e, name, *args_):
    """A call of aargvark's host function `name` from a constant function's body."""
    return syntax.call(e, name, *args_)


def _kind_cond(e, node_expr, positional, subcommands, flag):
    """Host expression matching a node's kind: `positional`, `subcommands`, `flag` the arms (payload `__nk`)."""
    return e.match_of(
        e.call_m0(node_expr, "kind"),
        "__nk",
        None,
        p("positional", positional),
        p("subcommands", subcommands),
        p("flag", flag),
    )


# --- the constant functions ---


def _gen_parse(e, top):
    """`gen_parse((parser, ops, tokens, mode))`: the parse of the tokens (the layer's list of strings) in the mode
    (`aargvark_mode`): the root struct as the result's `value` (help, completion and errors stop)."""
    st = e.v("__st")
    toks = graft(e, e.v("tokens"))
    n = e.v("__n")
    last = e.mb.operator_sub(n, int_(e, 1))
    snippet = e.mb.labeled(
        "__p",
        e.seq(
            e.let("__st", graft(e, e.v("state_cv"))),
            e.let("__n", op(e, "list_len", lo(e, "strs_ref"), toks)),
            e.mb.set(e.fld(st, "cur"), int_(e, -1)),
            e.mb.set(e.fld(st, "end"), n),
            e.match_of(
                graft(e, e.v("mode")),
                "__md",
                None,
                p("run", e.seq()),
                p("complete_empty", e.mb.set(e.fld(st, "cur"), n)),
                p(
                    "complete_partial",
                    e.if_only(
                        e.mb.operator_gt(n, int_(e, 0)),
                        e.seq(e.mb.set(e.fld(st, "cur"), last), e.mb.set(e.fld(st, "end"), last)),
                    ),
                ),
            ),
            e.mb.return_to("__p", _result(e, "vr_value", gen(e, "gen_frame", st, toks, lo(e, "root")))),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_parse",
        body(
            e,
            *args(e, "aargvark.gen_parse", [("tokens", None), ("mode", None)]),
            e.let("root", e.call_m0(e.v("sp"), "root")),
            _fields_new(e, "fields"),
            e.foreach(
                e.call_m0(e.v("sp"), "state"),
                "__sf",
                _field_put(
                    e,
                    "fields",
                    e.fld(e.v("__sf"), "key"),
                    initial(e, e.fld(e.v("__sf"), "ref")),
                ),
            ),
            e.let("state_cv", _record_cv(e, e.v("state_t"), "fields")),
            _ret_code(e, staged_in(e, snippet)),
        ),
    )


def _help_cv(e):
    """Host statements binding `help_cv`, the code value of the site's help (bound as `site`) as an
    `aargvark_help`."""

    def text(expr):
        return op(e, "str", e.lower(expr))

    def entry_cv(item):
        """The code value of the help entry bound as `item`."""
        en = e.v(item)

        def entry(origin):
            return staged_in(
                e,
                e.mb.as_(
                    e.rec(
                        p("name", text(e.fld(en, "name"))),
                        p("shape", text(e.fld(en, "shape"))),
                        p("description", text(e.fld(en, "description"))),
                        p("optional", e.mb.as_(e.lower(e.fld(en, "optional")), lo(e, "bool_t"))),
                        p("origin", origin),
                    ),
                    lo(e, "entry_t"),
                ),
            )

        return e.match_of(
            e.fld(en, "origin"),
            "__o",
            None,
            p("some", entry(op(e, "some", lo(e, "str_ref"), s_lo(e, "__o")))),
            p("none", entry(op(e, "none", lo(e, "str_ref")))),
        )

    child_cv = staged_in(
        e,
        e.mb.as_(
            e.rec(
                p("name", text(e.fld(e.v("__ch"), "name"))),
                p("description", text(e.fld(e.v("__ch"), "description"))),
                p("pattern", text(e.fld(e.v("__ch"), "pattern"))),
            ),
            lo(e, "child_t"),
        ),
    )
    sec = e.v("__sc")
    section_cv = e.mb.labeled(
        "__scv",
        e.seq(
            *list_lit(e, "sents_cv", "entries_ref", e.fld(sec, "entries"), "__se", entry_cv("__se")),
            e.mb.return_to(
                "__scv",
                staged_in(
                    e,
                    e.mb.as_(
                        e.rec(
                            p("name", text(e.fld(sec, "name"))),
                            p("pattern", text(e.fld(sec, "pattern"))),
                            p("description", text(e.fld(sec, "description"))),
                            p("entries", graft(e, e.v("sents_cv"))),
                        ),
                        lo(e, "section_t"),
                    ),
                ),
            ),
        ),
    )
    hd = e.v("__hd")
    return [
        e.let("__hd", e.call_m0(e.v("site"), "help")),
        *list_lit(e, "ents_cv", "entries_ref", e.fld(hd, "entries"), "__en", entry_cv("__en")),
        *list_lit(e, "kids_cv", "children_ref", e.fld(hd, "children"), "__ch", child_cv),
        *list_lit(e, "secs_cv", "sections_ref", e.fld(hd, "sections"), "__sc", section_cv),
        e.let(
            "help_cv",
            staged_in(
                e,
                e.mb.as_(
                    e.rec(
                        p("usage", text(e.fld(hd, "usage"))),
                        p("description", text(e.fld(hd, "description"))),
                        p("entries", graft(e, e.v("ents_cv"))),
                        p("children", graft(e, e.v("kids_cv"))),
                        p("sections", graft(e, e.v("secs_cv"))),
                    ),
                    lo(e, "help_t"),
                ),
            ),
        ),
    ]


def _gen_frame(e, top):
    """`gen_frame((parser, ops, st, level))`: a level's parse over the state `st` (its nodes reset, the token loop,
    then its struct assembled), the struct's value."""
    t_ = e.v("__t")
    pos = _sk(e, "pkey")

    def loop(group):
        stmts = []
        if group:
            stmts.append(e.if_only(e.eq(pos, _int_lo(e, "npos")), e.mb.return_label("__f")))
        stmts.append(gen(e, "gen_positionals", _st(e), _tk(e), lo(e, "level"), t_))
        return e.mb.labeled(
            "__f",
            e.mb.loop(
                e.seq(
                    e.if_only(e.eq(_bk(e, "i"), _bk(e, "cur")), gen(e, "gen_complete", _st(e), _tk(e), lo(e, "level"))),
                    e.if_only(e.mb.operator_ge(_bk(e, "i"), _bk(e, "end")), e.mb.return_label("__f")),
                    # the token as a copy: the stops inside the loop leave no borrow of the tokens behind
                    e.let("__t", op(e, "str_value", op(e, "list_at", lo(e, "strs_ref"), _tk(e), _bk(e, "i")))),
                    e.if_only(
                        or_(e, str_eq(e, t_, s_(e, "-h")), str_eq(e, t_, s_(e, "--help"))),
                        _stop(e, _result(e, "vr_help", graft(e, e.v("help_cv")))),
                    ),
                    e.if_only(e.not_(gen(e, "gen_flags", _st(e), _tk(e), lo(e, "level"), t_)), e.seq(*stmts)),
                )
            ),
        )

    cf_impl(
        e,
        top,
        "gen_frame",
        body(
            e,
            *args(e, "aargvark.gen_frame", [("st", None), ("toks", None), ("level", obj_spec(e, "level"))]),
            e.let("site", e.call_m(e.v("sp"), "site", e.v("level"))),
            e.let("lname", e.call_m0(e.v("level"), "name")),
            e.let("pkey", state_key_pos(e, e.v("lname"))),
            e.let("npos", e.fld(_host_call(e, "positionals", e.v("level")), "len")),
            _codes_new(e, "resets"),
            e.foreach(
                e.call_m0(e.v("level"), "nodes"),
                "__n",
                e.seq(
                    e.let("rkey", state_key_node(e, e.v("lname"), e.call_m0(e.v("__n"), "name"))),
                    e.let("rinit", initial(e, e.call_m(e.v("sp"), "state_ref", e.v("__n")))),
                    _push_code(e, "resets", staged_in(e, e.mb.set(_sk(e, "rkey"), graft(e, e.v("rinit"))))),
                ),
            ),
            *_help_cv(e),
            e.let(
                "loop_cv",
                e.if_else(
                    e.eq(e.call_m0(e.v("site"), "kind"), e.s("group")),
                    staged_in(e, loop(True)),
                    staged_in(e, loop(False)),
                ),
            ),
            _ret_code(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "__fv",
                        e.seq(
                            graft(e, _seq_codes(e, e.v("resets"))),
                            e.mb.set(pos, int_(e, 0)),
                            graft(e, e.v("loop_cv")),
                            e.mb.return_to("__fv", gen(e, "gen_assemble", _st(e), _tk(e), lo(e, "level"))),
                        ),
                    ),
                ),
            ),
        ),
    )


def _gen_complete(e, top):
    """`gen_complete((parser, ops, st, level))`: the code stopping with the completion candidates at the cursor, by
    the level's next positional."""
    cf_impl(
        e,
        top,
        "gen_complete",
        body(
            e,
            *args(e, "aargvark.gen_complete", [("st", None), ("toks", None), ("level", obj_spec(e, "level"))]),
            e.let("site", e.call_m(e.v("sp"), "site", e.v("level"))),
            e.let("pkey", state_key_pos(e, e.call_m0(e.v("level"), "name"))),
            e.let("__ps", _host_call(e, "positionals", e.v("level"))),
            *_complete_cv(e, "past_cv", _host_call(e, "cands_at", e.v("site"), e.fld(e.v("__ps"), "len"))),
            e.let("rest", e.list_new(e.mb.types_cve(), e.v("past_cv"))),
            syntax.foreach_i(
                e,
                e.v("__ps"),
                "__pn",
                "__k",
                e.seq(
                    *_complete_cv(e, "k_cv", _host_call(e, "cands_at", e.v("site"), e.v("__k"))),
                    _set0(
                        e,
                        "rest",
                        staged_in(
                            e,
                            e.if_else(
                                e.eq(_sk(e, "pkey"), _int_lo(e, "__k")),
                                graft(e, e.v("k_cv")),
                                graft(e, _get0(e, "rest")),
                            ),
                        ),
                    ),
                ),
            ),
            _ret_code(e, _get0(e, "rest")),
        ),
    )


def _gen_flags(e, top):
    """`gen_flags((parser, ops, st, level, t))`: whether the token `t` is a flag accepted in the level; when it is,
    the flag taken (`gen_flag`)."""
    t_ = graft(e, e.v("t"))
    arm = e.mb.labeled(
        "__fh",
        e.seq(gen(e, "gen_flag", _st(e), _tk(e), lo(e, "owner"), lo(e, "anode")), e.mb.return_to("__fh", true_(e))),
    )
    cf_impl(
        e,
        top,
        "gen_flags",
        body(
            e,
            *args(
                e, "aargvark.gen_flags", [("st", None), ("toks", None), ("level", obj_spec(e, "level")), ("t", None)]
            ),
            e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, false_(e)))),
            e.foreach(
                e.call_m0(e.call_m(e.v("sp"), "site", e.v("level")), "accepted"),
                "__a",
                e.seq(
                    e.let("owner", e.fld(e.v("__a"), "owner")),
                    e.let("anode", e.fld(e.v("__a"), "node")),
                    e.let("tok", e.fld(e.v("__a"), "token")),
                    e.let(
                        "cond_cv",
                        e.match_of(
                            e.fld(e.v("__a"), "short"),
                            "__sh",
                            None,
                            p(
                                "some",
                                staged_in(e, or_(e, str_eq(e, t_, s_lo(e, "tok")), str_eq(e, t_, s_lo(e, "__sh")))),
                            ),
                            p("none", staged_in(e, str_eq(e, t_, s_lo(e, "tok")))),
                        ),
                    ),
                    _set0(
                        e,
                        "rest",
                        staged_in(e, e.if_else(graft(e, e.v("cond_cv")), arm, graft(e, _get0(e, "rest")))),
                    ),
                ),
            ),
            _ret_code(e, _get0(e, "rest")),
        ),
    )


def _gen_flag(e, top):
    """`gen_flag((parser, ops, st, owner, node))`: the code taking the flag `node` of the level `owner` at the
    current token: a value-less one set (once), else its value read from the next token and stored by its count
    (once, or pushed onto its list, or put into its map)."""
    key = _sk(e, "key")
    once = e.seq(
        e.if_only(key, _err(e, _bk(e, "i"), "flag_once", s_lo(e, "tok"))),
        e.mb.set(key, true_(e)),
        incr(e, _bk(e, "i")),
    )
    value = gen(e, "gen_value", _st(e), _tk(e), lo(e, "__s"), lo(e, "tok"), lo(e, "what"), e.v("__tv"))

    def valued(store):
        return e.seq(
            incr(e, _bk(e, "i")),
            e.if_only(e.eq(_bk(e, "i"), _bk(e, "cur")), graft(e, e.v("comp_cv"))),
            e.if_only(e.mb.operator_ge(_bk(e, "i"), _bk(e, "end")), _err_value(e, "tok", "what")),
            e.let("__tv", op(e, "list_at", lo(e, "strs_ref"), _tk(e), _bk(e, "i"))),
            store,
            incr(e, _bk(e, "i")),
        )

    store_once = field_option(
        e,
        key,
        "oref",
        _err(e, e.mb.operator_sub(_bk(e, "i"), int_(e, 1)), "flag_once", s_lo(e, "tok")),
        e.mb.set(key, op(e, "some", lo(e, "vref"), value)),
    )
    store_list = push(e, key, value)
    store_map = gen(
        e, "gen_pair_put", _st(e), _tk(e), key, lo(e, "fref"), lo(e, "__s"), lo(e, "tok"), lo(e, "what"), e.v("__tv")
    )
    with_value = e.seq(
        e.let("what", _host_call(e, "shape_text", e.v("__s"))),
        e.let("fref", e.call_m0(e.call_m(e.v("sp"), "field", e.v("node")), "type")),
        *_complete_cv(e, "comp_cv", _host_call(e, "class_cands", _host_call(e, "class_of", e.v("__s")))),
        e.if_else(
            e.eq(e.fld(e.v("__fl"), "count"), e.s("repeated")),
            e.match_of(
                e.call_m0(e.v("__s"), "view"),
                "__pv",
                _ret_code(e, staged_in(e, valued(store_list))),
                p("pair", _ret_code(e, staged_in(e, valued(store_map)))),
            ),
            e.seq(
                e.let("vref", e.call_m(e.v("sp"), "shape_ref", e.v("__s"))),
                e.let("oref", e.call_m(e.v("sp"), "state_ref", e.v("node"))),
                option_elem(e, "oref_e", e.v("oref")),
                _ret_code(e, staged_in(e, valued(store_once))),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_flag",
        body(
            e,
            *args(
                e,
                "aargvark.gen_flag",
                [("st", None), ("toks", None), ("owner", obj_spec(e, "level")), ("node", obj_spec(e, "node"))],
            ),
            e.let("key", state_key_node(e, e.call_m0(e.v("owner"), "name"), e.call_m0(e.v("node"), "name"))),
            e.let("tok", _host_call(e, "display", e.v("node"))),
            _kind_cond(
                e,
                e.v("node"),
                panic(e, e.s("a positional is not a flag")),
                panic(e, e.s("subcommands are not a flag")),
                e.seq(
                    e.let("__fl", e.v("__nk")),
                    e.match_of(
                        e.fld(e.v("__fl"), "value"),
                        "__s",
                        None,
                        p("none", _ret_code(e, staged_in(e, once))),
                        p("some", with_value),
                    ),
                ),
            ),
        ),
    )


def _gen_positionals(e, top):
    """`gen_positionals((parser, ops, st, level, t))`: the token `t` taken by the level's next positional (past them
    all: an error, the end was expected)."""
    cf_impl(
        e,
        top,
        "gen_positionals",
        body(
            e,
            *args(
                e,
                "aargvark.gen_positionals",
                [("st", None), ("toks", None), ("level", obj_spec(e, "level")), ("t", None)],
            ),
            e.let("pkey", state_key_pos(e, e.call_m0(e.v("level"), "name"))),
            e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, _err(e, _bk(e, "i"), "end")))),
            syntax.foreach_i(
                e,
                _host_call(e, "positionals", e.v("level")),
                "__pn",
                "__k",
                _set0(
                    e,
                    "rest",
                    staged_in(
                        e,
                        e.if_else(
                            e.eq(_sk(e, "pkey"), _int_lo(e, "__k")),
                            gen(e, "gen_positional", _st(e), _tk(e), lo(e, "level"), lo(e, "__pn"), graft(e, e.v("t"))),
                            graft(e, _get0(e, "rest")),
                        ),
                    ),
                ),
            ),
            _ret_code(e, _get0(e, "rest")),
        ),
    )


def _gen_positional(e, top):
    """`gen_positional((parser, ops, st, level, node, t))`: the token `t` taken by the positional `node`: a value, a
    subcommand's level (the variant over its struct), a group's level, or a space list's element (a token outside
    the element's class moves on to the next positional, the token left for it)."""
    t_ = graft(e, e.v("t"))
    key = _sk(e, "key")
    pos = _sk(e, "pkey")
    sub_arm = e.seq(
        incr(e, _bk(e, "i")),
        e.mb.set(
            key,
            op(
                e,
                "some",
                lo(e, "fref"),
                op(e, "variant", lo(e, "cvr"), gen(e, "gen_frame", _st(e), _tk(e), lo(e, "__c"))),
            ),
        ),
        incr(e, pos),
    )
    subcommands = e.seq(
        e.let("__sn", e.list_new(str_t(e))),
        e.foreach(e.fld(e.v("__nk"), "choices"), "__c", e.push(e.v("__sn"), e.call_m0(e.v("__c"), "token"))),
        *_strings_lit(e, "names_cv", e.v("__sn")),
        e.let(
            "rest",
            e.list_new(e.mb.types_cve(), staged_in(e, _err(e, _bk(e, "i"), "subcommand", graft(e, e.v("names_cv"))))),
        ),
        e.foreach(
            e.fld(e.v("__nk"), "choices"),
            "__c",
            e.seq(
                e.let("cname", e.call_m0(e.v("__c"), "token")),
                e.let("cvr", e.call_m(e.v("sp"), "choice", e.v("__c"))),
                _set0(
                    e,
                    "rest",
                    staged_in(e, e.if_else(str_eq(e, t_, s_lo(e, "cname")), sub_arm, graft(e, _get0(e, "rest")))),
                ),
            ),
        ),
        _ret_code(e, _get0(e, "rest")),
    )
    value = gen(e, "gen_value", _st(e), _tk(e), lo(e, "__sh"), lo(e, "disp"), lo(e, "what"), t_)
    elem_value = gen(e, "gen_value", _st(e), _tk(e), lo(e, "__el"), lo(e, "disp"), lo(e, "what"), t_)
    starts = gen(e, "gen_starts", lo(e, "__el"), t_)

    def space(element):
        return _ret_code(e, staged_in(e, e.if_else(starts, element, incr(e, pos))))

    space_list = e.seq(
        e.let("__el", e.fld(e.v("__ls"), "elem")),
        e.match_of(
            e.call_m0(e.v("__el"), "view"),
            "__ev",
            space(e.seq(push(e, key, elem_value), incr(e, _bk(e, "i")))),
            p(
                "group",
                e.seq(
                    e.let("glevel", e.fld(e.v("__ev"), "level")),
                    space(push(e, key, gen(e, "gen_frame", _st(e), _tk(e), lo(e, "glevel")))),
                ),
            ),
            p(
                "pair",
                space(
                    e.seq(
                        gen(
                            e,
                            "gen_pair_put",
                            _st(e),
                            _tk(e),
                            key,
                            lo(e, "fref"),
                            lo(e, "__el"),
                            lo(e, "disp"),
                            lo(e, "what"),
                            t_,
                        ),
                        incr(e, _bk(e, "i")),
                    )
                ),
            ),
        ),
    )
    single = _ret_code(
        e, staged_in(e, e.seq(e.mb.set(key, op(e, "some", lo(e, "fref"), value)), incr(e, _bk(e, "i")), incr(e, pos)))
    )
    group = e.seq(
        e.let("glevel", e.fld(e.v("__sv"), "level")),
        _ret_code(
            e,
            staged_in(
                e,
                e.seq(
                    e.mb.set(key, op(e, "some", lo(e, "fref"), gen(e, "gen_frame", _st(e), _tk(e), lo(e, "glevel")))),
                    incr(e, pos),
                ),
            ),
        ),
    )
    positional = e.seq(
        e.let("__sh", e.fld(e.v("__nk"), "shape")),
        e.let("what", _host_call(e, "shape_text", e.v("__sh"))),
        e.match_of(
            e.call_m0(e.v("__sh"), "view"),
            "__sv",
            single,
            p(
                "list",
                e.seq(
                    e.let("__ls", e.v("__sv")),
                    e.if_else(e.eq(e.fld(e.v("__ls"), "sep"), e.s("space")), space_list, single),
                ),
            ),
            p("group", group),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_positional",
        body(
            e,
            *args(
                e,
                "aargvark.gen_positional",
                [
                    ("st", None),
                    ("toks", None),
                    ("level", obj_spec(e, "level")),
                    ("node", obj_spec(e, "node")),
                    ("t", None),
                ],
            ),
            e.let("key", state_key_node(e, e.call_m0(e.v("level"), "name"), e.call_m0(e.v("node"), "name"))),
            e.let("pkey", state_key_pos(e, e.call_m0(e.v("level"), "name"))),
            e.let("disp", _host_call(e, "display", e.v("node"))),
            e.let("fref", e.call_m0(e.call_m(e.v("sp"), "field", e.v("node")), "type")),
            _kind_cond(e, e.v("node"), positional, subcommands, panic(e, e.s("a flag is not a positional"))),
        ),
    )


def _gen_value(e, top):
    """`gen_value((parser, ops, st, shape, disp, what, t))`: the value of the shape in the token `t` (a scalar, an
    enum's variant, a comma list or map), or an error (the node shown as `disp`, its shape as `what`)."""
    t_ = graft(e, e.v("t"))
    bad = _err_value(e)

    def number(parse_op):
        return _ret_code(
            e,
            staged_in(
                e,
                e.mb.labeled(
                    "__nv",
                    e.seq(
                        e.if_only(e.not_(gen(e, "gen_lex", lo(e, "lkind"), t_)), bad),
                        e.match_of(
                            op(e, parse_op, lo(e, "vref"), t_),
                            "__pv",
                            None,
                            p("some", e.mb.return_to("__nv", e.v("__pv"))),
                            p("none", bad),
                        ),
                    ),
                ),
            ),
        )

    enum = e.seq(
        e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, bad))),
        e.foreach(
            e.call_m0(e.call_m(e.v("sp"), "enum", e.v("shape")), "members"),
            "__ev",
            e.seq(
                e.let("ename", e.call_m0(e.v("__ev"), "name")),
                _set0(
                    e,
                    "rest",
                    staged_in(
                        e,
                        e.if_else(
                            str_eq(e, t_, s_lo(e, "ename")),
                            op(e, "variant", lo(e, "__ev"), e.tup()),
                            graft(e, _get0(e, "rest")),
                        ),
                    ),
                ),
            ),
        ),
        _ret_code(e, _get0(e, "rest")),
    )
    pieces = op(e, "split", t_, s_(e, ","))
    comma_map = staged_in(
        e,
        e.mb.labeled(
            "__cm",
            e.seq(
                e.let("__m", op(e, "map_new", lo(e, "vref"))),
                each(
                    e,
                    "__cp",
                    pieces,
                    "strs_ref",
                    "__pc",
                    gen(
                        e,
                        "gen_pair_put",
                        _st(e),
                        _tk(e),
                        e.v("__m"),
                        lo(e, "vref"),
                        lo(e, "__el"),
                        lo(e, "disp"),
                        lo(e, "what"),
                        e.v("__pc"),
                    ),
                ),
                e.mb.return_to("__cm", take(e, "vref", e.v("__m"))),
            ),
        ),
    )
    comma_list = staged_in(
        e,
        e.mb.labeled(
            "__cl",
            e.seq(
                e.let("__l", op(e, "list_new", lo(e, "vref"))),
                each(
                    e,
                    "__cp",
                    pieces,
                    "strs_ref",
                    "__pc",
                    push(
                        e,
                        e.v("__l"),
                        gen(e, "gen_value", _st(e), _tk(e), lo(e, "__el"), lo(e, "disp"), lo(e, "what"), e.v("__pc")),
                    ),
                ),
                e.mb.return_to("__cl", take(e, "vref", e.v("__l"))),
            ),
        ),
    )
    vref = e.let("vref", e.call_m(e.v("sp"), "shape_ref", e.v("shape")))
    cf_impl(
        e,
        top,
        "gen_value",
        body(
            e,
            *args(
                e,
                "aargvark.gen_value",
                [
                    ("st", None),
                    ("toks", None),
                    ("shape", obj_spec(e, "shape")),
                    ("disp", "str"),
                    ("what", "str"),
                    ("t", None),
                ],
            ),
            e.match_of(
                e.call_m0(e.v("shape"), "view"),
                "__x",
                panic(e, e.s("a pair or a group has no one-token value")),
                p("string", _ret_code(e, staged_in(e, op(e, "str_value", t_)))),
                p(
                    "bool",
                    _ret_code(
                        e,
                        staged_in(
                            e,
                            e.if_else(
                                str_eq(e, t_, s_(e, "true")),
                                true_(e),
                                e.if_else(str_eq(e, t_, s_(e, "false")), false_(e), bad),
                            ),
                        ),
                    ),
                ),
                p(
                    "int",
                    e.seq(
                        vref,
                        e.let("lkind", e.if_else(e.fld(e.v("__x"), "signed"), e.dstr("int"), e.dstr("uint"))),
                        number("parse_int"),
                    ),
                ),
                p("float", e.seq(vref, e.let("lkind", e.dstr("float")), number("parse_float"))),
                p("enum", enum),
                p(
                    "list",
                    e.seq(
                        vref,
                        e.let("__el", e.fld(e.v("__x"), "elem")),
                        e.match_of(
                            e.call_m0(e.v("__el"), "view"),
                            "__ev",
                            _ret_code(e, comma_list),
                            p("pair", _ret_code(e, comma_map)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _gen_pair_put(e, top):
    """`gen_pair_put((parser, ops, st, m, ref, shape, disp, what, t))`: the token `t`, a `key=value` of the pair
    shape, put into the map `m` (of the map ref `ref`); a key given twice is an error."""
    t_ = graft(e, e.v("t"))
    m = graft(e, e.v("m"))
    eq = e.v("__eq")
    snippet = e.seq(
        e.let("__eq", op(e, "index_of", t_, s_(e, "="))),
        e.if_only(e.mb.operator_lt(eq, int_(e, 0)), _err_value(e)),
        e.let("__ks", op(e, "slice", t_, int_(e, 0), eq)),
        e.let("__vs", op(e, "slice", t_, e.mb.operator_add(eq, int_(e, 1)), op(e, "str_len", t_))),
        e.let("__k", gen(e, "gen_value", _st(e), _tk(e), lo(e, "kshape"), lo(e, "disp"), lo(e, "what"), e.v("__ks"))),
        e.let("__v", gen(e, "gen_value", _st(e), _tk(e), lo(e, "vshape"), lo(e, "disp"), lo(e, "what"), e.v("__vs"))),
        e.if_only(
            op(e, "map_has", lo(e, "mref"), m, e.v("__k")),
            _err(e, _bk(e, "i"), "key_once", op(e, "str_value", e.v("__ks"))),
        ),
        stmt(e, op(e, "map_put", lo(e, "mref"), m, e.v("__k"), e.v("__v"))),
    )
    cf_impl(
        e,
        top,
        "gen_pair_put",
        body(
            e,
            *args(
                e,
                "aargvark.gen_pair_put",
                [
                    ("st", None),
                    ("toks", None),
                    ("m", None),
                    ("mref", obj_spec(e, "vt")),
                    ("shape", obj_spec(e, "shape")),
                    ("disp", "str"),
                    ("what", "str"),
                    ("t", None),
                ],
            ),
            e.match_of(
                e.call_m0(e.v("shape"), "view"),
                "__x",
                panic(e, e.s("not a pair")),
                p(
                    "pair",
                    e.seq(
                        e.let("kshape", e.fld(e.v("__x"), "key")),
                        e.let("vshape", e.fld(e.v("__x"), "value")),
                        _ret_code(e, staged_in(e, snippet)),
                    ),
                ),
            ),
        ),
    )


def _gen_starts(e, top):
    """`gen_starts((parser, ops, shape, t))`: whether the token `t` can start a value of the shape (its class: what
    a space list takes as its next element)."""
    t_ = graft(e, e.v("t"))
    enum = e.seq(
        e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, false_(e)))),
        e.foreach(
            e.fld(e.v("__x"), "choices"),
            "__ch",
            e.seq(
                e.let("ename", e.fld(e.v("__ch"), "name")),
                _set0(e, "rest", staged_in(e, or_(e, str_eq(e, t_, s_lo(e, "ename")), graft(e, _get0(e, "rest"))))),
            ),
        ),
        _ret_code(e, _get0(e, "rest")),
    )
    group = e.seq(
        e.let("__ps", _host_call(e, "positionals", e.fld(e.v("__x"), "level"))),
        e.match_of(
            e.call_m0(e.call_m(e.v("__ps"), "get", e.int_of(0)), "kind"),
            "__fk",
            panic(e, e.s("a group's first node is a positional")),
            p(
                "positional",
                e.seq(
                    e.let("first", e.fld(e.v("__fk"), "shape")),
                    _ret_code(e, staged_in(e, gen(e, "gen_starts", lo(e, "first"), t_))),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_starts",
        body(
            e,
            *args(e, "aargvark.gen_starts", [("shape", obj_spec(e, "shape")), ("t", None)]),
            e.match_of(
                e.call_m0(e.v("shape"), "view"),
                "__x",
                None,
                p("string", _ret_code(e, staged_in(e, true_(e)))),
                p(
                    "bool",
                    _ret_code(e, staged_in(e, or_(e, str_eq(e, t_, s_(e, "true")), str_eq(e, t_, s_(e, "false"))))),
                ),
                p(
                    "int",
                    e.seq(
                        e.let("lkind", e.if_else(e.fld(e.v("__x"), "signed"), e.dstr("int"), e.dstr("uint"))),
                        _ret_code(e, staged_in(e, gen(e, "gen_lex", lo(e, "lkind"), t_))),
                    ),
                ),
                p(
                    "float",
                    e.seq(
                        e.let("lkind", e.dstr("float")),
                        _ret_code(e, staged_in(e, gen(e, "gen_lex", lo(e, "lkind"), t_))),
                    ),
                ),
                p("enum", enum),
                p("pair", _ret_code(e, staged_in(e, e.mb.operator_ge(op(e, "index_of", t_, s_(e, "=")), int_(e, 0))))),
                p(
                    "list",
                    e.seq(
                        e.let("first", e.fld(e.v("__x"), "elem")),
                        _ret_code(e, staged_in(e, gen(e, "gen_starts", lo(e, "first"), t_))),
                    ),
                ),
                p("group", group),
            ),
        ),
    )


def _gen_lex(e, top):
    """`gen_lex((parser, ops, kind, t))`: whether the token `t` is in the token syntax `kind` (int, uint or float),
    by the state machine `finish` runs too."""
    t_ = graft(e, e.v("t"))
    lit = lambda n: int_(e, n)

    def machine(kind):
        s = e.v("__s")
        j = e.v("__j")
        return e.mb.labeled(
            "__lx",
            e.seq(
                e.let("__ln", op(e, "str_len", t_)),
                e.let("__j", int_(e, 0)),
                e.let("__s", int_(e, 0)),
                e.mb.labeled(
                    "__lxl",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.mb.operator_ge(j, e.v("__ln")), e.mb.return_label("__lxl")),
                            e.let("__c", op(e, "code_at", t_, j)),
                            e.let("__x", lex_step(e, kind, e.v("__c"), s, lit, true_(e), false_(e))),
                            e.if_only(e.mb.operator_lt(e.v("__x"), int_(e, 0)), e.mb.return_to("__lx", false_(e))),
                            e.mb.set(s, e.v("__x")),
                            e.mb.set(j, e.mb.operator_add(j, int_(e, 1))),
                        )
                    ),
                ),
                e.mb.return_to("__lx", lex_accepts(e, kind, s, lit, true_(e), false_(e))),
            ),
        )

    cf_impl(
        e,
        top,
        "gen_lex",
        body(
            e,
            *args(e, "aargvark.gen_lex", [("kind", "str"), ("t", None)]),
            *[e.if_only(e.eq(e.v("kind"), e.s(k)), _ret_code(e, staged_in(e, machine(k)))) for k in LEX],
            panic(e, e.s("no token syntax "), e.v("kind")),
        ),
    )


def _gen_assemble(e, top):
    """`gen_assemble((parser, ops, st, level))`: the level's struct from the parse state: a value still unset (a
    positional, the subcommand, a required flag) is an error, the first in the level's order."""
    key = _sk(e, "key")

    def missing():
        return e.match_of(
            e.call_m0(e.v("__n"), "kind"),
            "__mk",
            None,
            p(
                "subcommands",
                e.mb.labeled(
                    "__ms",
                    e.seq(
                        e.let("__sn", e.list_new(str_t(e))),
                        e.foreach(
                            e.fld(e.v("__mk"), "choices"), "__c", e.push(e.v("__sn"), e.call_m0(e.v("__c"), "token"))
                        ),
                        *_strings_lit(e, "names_cv", e.v("__sn")),
                        e.mb.return_to(
                            "__ms", staged_in(e, _err(e, _bk(e, "i"), "subcommand", graft(e, e.v("names_cv"))))
                        ),
                    ),
                ),
            ),
            p("flag", staged_in(e, _err(e, _bk(e, "i"), "flag_required", s_lo(e, "disp")))),
            p(
                "positional",
                e.mb.labeled(
                    "__mp",
                    e.seq(
                        e.let("what", _host_call(e, "shape_text", e.fld(e.v("__mk"), "shape"))),
                        e.mb.return_to("__mp", staged_in(e, _err_value(e))),
                    ),
                ),
            ),
        )

    unset = e.match_of(
        e.call_m0(e.v("__n"), "kind"),
        "__uk",
        None,
        p("positional", e.not_(_host_call(e, "nullable", e.v("__n")))),
        p("subcommands", syntax.true(e)),
        p("flag", e.eq(e.fld(e.v("__uk"), "count"), e.s("required"))),
    )
    cf_impl(
        e,
        top,
        "gen_assemble",
        body(
            e,
            *args(e, "aargvark.gen_assemble", [("st", None), ("toks", None), ("level", obj_spec(e, "level"))]),
            e.let("lname", e.call_m0(e.v("level"), "name")),
            _fields_new(e, "fields"),
            e.foreach(
                e.call_m0(e.v("level"), "nodes"),
                "__n",
                e.seq(
                    e.let("key", state_key_node(e, e.v("lname"), e.call_m0(e.v("__n"), "name"))),
                    e.let("disp", _host_call(e, "display", e.v("__n"))),
                    e.let("sref", e.call_m(e.v("sp"), "state_ref", e.v("__n"))),
                    # the field's value type (an unset field's state is an option of it)
                    e.let("fref", e.call_m0(e.call_m(e.v("sp"), "field", e.v("__n")), "type")),
                    # the state's first value of the node, put back as the field moves out (the state stays whole)
                    e.let("init_cv", initial(e, e.v("sref"))),
                    e.if_else(
                        unset,
                        e.seq(
                            # a required node left unset: the error (the fields are taken in node order, so the first
                            # missing one is reported)
                            e.let("miss2", missing()),
                            _field_put(
                                e,
                                "fields",
                                e.call_m0(e.v("__n"), "name"),
                                field_take(e, key, "sref", "init_cv", "miss2"),
                            ),
                        ),
                        _field_put(
                            e,
                            "fields",
                            e.call_m0(e.v("__n"), "name"),
                            field_take(e, key, "sref", "init_cv"),
                        ),
                    ),
                ),
            ),
            e.let(
                "struct_cv",
                _record_cv(e, e.call_m(e.v("parser"), "type", e.call_m(e.v("sp"), "struct", e.v("level"))), "fields"),
            ),
            _ret_code(e, e.v("struct_cv")),
        ),
    )


# --- the parser object ---

PARSER_FIELDS = lambda e: [
    ("spec", syntax.t(e, "spec")),
    ("target", e.mb.builtin("types", "object")),
    *[(name, e.mb.eval_type()) for name in PARSER_TYPES],
]


def _parser_obj(e, top):
    """The parser (`parser.new({spec, target, types, state_t, int_t, str_t, bool_t})`, made by a layer): the spec,
    the layer's own description of its layout as a plain object (handed back to its ops), the target type of each
    declared type (types.py) by its id, the parse state's type and the target's int, string and bool."""
    top.append(e.let("parser", e.def_object(e.v("d"), "aargvark parser")))
    top.append(
        e.object_impl(
            e.v("parser"),
            e.rec(*[p(n, ty_) for n, ty_ in PARSER_FIELDS(e)], p("types", syntax.map_t(e, e.mb.eval_type()))),
        )
    )
    for name, type_ in PARSER_FIELDS(e):
        method(e, top, "parser", name, e.tup(), type_, e.seq(e.ret(e.fld(e.v("inner"), name))))
    method(
        e,
        top,
        "parser",
        "type",
        syntax.t(e, "decl"),
        e.mb.eval_type(),
        map_lookup(
            e,
            e.fld(e.v("inner"), "types"),
            e.call_m0(e.v("arg"), "id"),
            panic(e, e.s("the type "), e.call_m0(e.v("arg"), "name"), e.s(" is not of this parser's model")),
        ),
    )


def declare(e, top):
    """The parser object, then the constant functions declared together before any body."""
    _parser_obj(e, top)
    for name in CONST_FNS:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s("aargvark." + name))))


def build(e, top):
    for gen_fn in [
        _gen_parse,
        _gen_frame,
        _gen_complete,
        _gen_flags,
        _gen_flag,
        _gen_positionals,
        _gen_positional,
        _gen_value,
        _gen_pair_put,
        _gen_starts,
        _gen_lex,
        _gen_assemble,
    ]:
        gen_fn(e, top)


def exports(e):
    return [
        p("parser", e.rec(p("type", syntax.t(e, "parser")), p("new", e.fld(e.v("parser"), "new")))),
        p("gen_parse", e.fld(e.v("gen_parse_b"), "func")),
    ]
