"""aargvark-text.atz: aargvark.atz's results as text, for any target: the constant functions a layer's function bodies
call (the parser and the ops are aargvark.atz's, of the layer), each yielding the target's string.

- `gen_help_text((parser, ops, help, color))`: an `aargvark_help` as the Rust crate lays it out: `Usage: ...`, the
  description indented, the entries in two aligned columns (a positional `<name>: <shape>`, a flag `[--name <shape>]`
  when optional, an inherited flag's description ending `(from <level>)`), `Subcommands:` with their patterns, then
  each section (`<level>: <pattern>`, its description and entries). `color` (the target's bool) styles it with
  ansi.atz, as the crate does: flags and subcommand names bold, positional names blue and dim, shapes magenta,
  brackets and `...` dim.
- `gen_error_text((parser, ops, command, tokens, error))`: an `aargvark_error` as the crate reports one:
  `Error parsing arguments.`, ` * ` and what was expected, then the command line (the command, each token quoted,
  `<END>`) with a `^` under the token at fault.
- `gen_complete_text((parser, ops, candidates))`: completion candidates one per line, each quoted for a POSIX shell
  when it has anything but `[A-Za-z0-9_./:=,@%+-]` (the crate's protocol: a shell's completion function reads them).

Widths are counted in the target's string length (UTF-16 code units on js), so wide characters misalign columns;
descriptions are not wrapped (no terminal width is known here)."""

from ..eco_mb import p
from ..model.gen import cf_impl
from ..target_mb import body, const_eval_in, graft, loc, staged_in, unwrap_cve_m, xx
from .syntax import foreach_i as foreach_index
from ..term import ansi
from . import aargvark
from .parser import _up, _ret_code, args, each, false_, int_, lo, op, or_, s_, s_lo, str_eq, take

FILE = "aargvark-text.atz"

# Styles by role: the ansi.atz record paths each applies.
STYLES = {
    "literal": [("bold",)],
    "id": [("fg", "blue"), ("dim",)],
    "type": [("fg", "magenta")],
    "logical": [("dim",)],
}

DQUOTE, BACKSLASH, SQUOTE, DASH = 34, 92, 39, 45
SHELL_SAFE = "_./:=,@%+-"


def _cat(e, *parts):
    out = parts[0]
    for part in parts[1:]:
        out = op(e, "cat", out, part)
    return out


def _app(e, *parts):
    return e.mb.set(e.v("__out"), _cat(e, e.v("__out"), *parts))


def _len(e, s):
    return op(e, "str_len", s)


def _ansi(e, *path):
    return op(e, "str", _up(e, e.fld(e.v("ansi"), *path)))


def _style(e, role):
    """The role's escape when coloring, else the empty string."""
    codes = [_ansi(e, *path) for path in STYLES[role]]
    return e.if_else(graft(e, e.v("color")), _cat(e, *codes), s_(e, ""))


def _styled(e, role, text):
    return _cat(e, _style(e, role), text, e.if_else(graft(e, e.v("color")), _ansi(e, "reset"), s_(e, "")))


def _nonempty(e, s):
    return e.not_(str_eq(e, s, s_(e, "")))


def _pad(e, label, count):
    """Statements appending `count` spaces (an int expression; none when it is not positive)."""
    n = e.v(label + "_n")
    return e.seq(
        e.let(label + "_n", count),
        e.mb.labeled(
            label,
            e.mb.loop(
                e.seq(
                    e.if_only(e.mb.operator_le(n, int_(e, 0)), e.mb.return_label(label)),
                    _app(e, s_(e, " ")),
                    e.mb.set(n, e.mb.operator_sub(n, int_(e, 1))),
                )
            ),
        ),
    )


def _columns(e, label, items, ref_bind, left, desc):
    """Statements appending the rows of the list `items` (bound as `__it`) in two columns: `left(styled)` the left
    cell (plain for its width, styled for the output), `desc` the right; a blank line before the rows."""
    w = e.v(label + "_w")
    return e.seq(
        e.let(label + "_w", int_(e, 0)),
        each(
            e,
            label + "_a",
            items,
            ref_bind,
            "__it",
            e.seq(
                e.let("__lw", _len(e, left(False))),
                e.if_only(e.mb.operator_gt(e.v("__lw"), w), e.mb.set(w, e.v("__lw"))),
            ),
        ),
        e.if_only(e.mb.operator_gt(op(e, "list_len", lo(e, ref_bind), items), int_(e, 0)), _app(e, s_(e, "\n"))),
        each(
            e,
            label + "_b",
            items,
            ref_bind,
            "__it",
            e.seq(
                e.let("__d", desc),
                _app(e, s_(e, "    "), left(True)),
                e.if_only(
                    _nonempty(e, e.v("__d")),
                    e.seq(
                        _pad(
                            e, label + "_p", e.mb.operator_add(e.mb.operator_sub(w, _len(e, left(False))), int_(e, 4))
                        ),
                        _app(e, e.v("__d")),
                    ),
                ),
                _app(e, s_(e, "\n")),
            ),
        ),
    )


def _entry_left(e, styled):
    """The left cell of the help entry bound as `__it`."""
    en = e.v("__it")
    name, shape = e.fld(en, "name"), e.fld(en, "shape")

    def sty(role, text):
        return _styled(e, role, text) if styled else text

    def lit(text):
        return sty("logical", s_(e, text))

    with_shape = e.if_else(_nonempty(e, shape), _cat(e, s_(e, " "), sty("type", shape)), s_(e, ""))
    flag = e.if_else(
        e.fld(en, "optional"),
        _cat(e, lit("["), sty("literal", name), with_shape, lit("]")),
        _cat(e, sty("literal", name), with_shape),
    )
    positional = _cat(e, sty("id", name), s_(e, ": "), sty("type", shape))
    return e.if_else(e.eq(op(e, "code_at", name, int_(e, 0)), int_(e, DASH)), flag, positional)


def _entry_desc(e):
    en = e.v("__it")
    # the origin is matched through its borrow (its payload is read where it is: the entry is the list's)
    origin = e.match_of(
        op(e, "borrow", lo(e, "origin_ref"), e.fld(en, "origin")),
        "__o",
        None,
        p("some", _cat(e, s_(e, " (from "), e.v("__o"), s_(e, ")"))),
        p("none", s_(e, "")),
    )
    return e.if_else(
        _nonempty(e, e.fld(en, "description")),
        _cat(e, e.fld(en, "description"), origin),
        e.match_of(
            op(e, "borrow", lo(e, "origin_ref"), e.fld(en, "origin")),
            "__o",
            None,
            p("some", _cat(e, s_(e, "(from "), e.v("__o"), s_(e, ")"))),
            p("none", s_(e, "")),
        ),
    )


def _child_left(e, styled):
    ch = e.v("__it")
    pattern = e.fld(ch, "pattern")
    if not styled:
        return _cat(e, e.fld(ch, "name"), s_(e, " "), pattern)
    return _cat(
        e,
        _styled(e, "literal", e.fld(ch, "name")),
        s_(e, " "),
        # both arms new strings (the pattern is a field of the entry, read where it is)
        e.if_else(str_eq(e, pattern, s_(e, "...")), _styled(e, "logical", pattern), op(e, "str_value", pattern)),
    )


def _help_snippet(e):
    h = graft(e, e.v("help"))
    desc = lambda d: e.if_only(_nonempty(e, d), _app(e, s_(e, "\n    "), d, s_(e, "\n")))
    return e.mb.labeled(
        "__ht",
        e.seq(
            e.let("__out", s_(e, "")),
            _app(e, s_(e, "Usage: "), e.fld(h, "usage"), s_(e, "\n")),
            desc(e.fld(h, "description")),
            _columns(e, "__he", e.fld(h, "entries"), "entries_ref", lambda st: _entry_left(e, st), _entry_desc(e)),
            e.if_only(
                e.mb.operator_gt(op(e, "list_len", lo(e, "children_ref"), e.fld(h, "children")), int_(e, 0)),
                e.seq(
                    _app(e, s_(e, "\nSubcommands:\n")),
                    _columns(
                        e,
                        "__hc",
                        e.fld(h, "children"),
                        "children_ref",
                        lambda st: _child_left(e, st),
                        # a new string, as an entry's description is (the field stays in the entry)
                        op(e, "str_value", e.fld(e.v("__it"), "description")),
                    ),
                ),
            ),
            each(
                e,
                "__hl",
                e.fld(h, "sections"),
                "sections_ref",
                "__sc",
                e.seq(
                    _app(
                        e,
                        s_(e, "\n"),
                        _styled(e, "literal", e.fld(e.v("__sc"), "name")),
                        s_(e, ": "),
                        e.fld(e.v("__sc"), "pattern"),
                        s_(e, "\n"),
                    ),
                    desc(e.fld(e.v("__sc"), "description")),
                    _columns(
                        e,
                        "__hs",
                        e.fld(e.v("__sc"), "entries"),
                        "entries_ref",
                        lambda st: _entry_left(e, st),
                        _entry_desc(e),
                    ),
                ),
            ),
            e.mb.return_to("__ht", take(e, "str_ref", e.v("__out"))),
        ),
    )


def _quoted(e, label, s):
    """An expression: `s` in double quotes, `"` and `\\` escaped (how the Rust crate shows a token)."""
    j, q = e.v(label + "_j"), e.v(label + "_q")
    c = e.v(label + "_c")
    one = op(e, "slice", s, j, e.mb.operator_add(j, int_(e, 1)))
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_q", s_(e, '"')),
            e.let(label + "_j", int_(e, 0)),
            e.mb.labeled(
                label + "_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(j, _len(e, s)), e.mb.return_label(label + "_l")),
                        e.let(label + "_c", op(e, "code_at", s, j)),
                        e.if_only(
                            or_(e, e.eq(c, int_(e, DQUOTE)), e.eq(c, int_(e, BACKSLASH))),
                            e.mb.set(q, _cat(e, q, s_(e, "\\"))),
                        ),
                        e.mb.set(q, _cat(e, q, one)),
                        e.mb.set(j, e.mb.operator_add(j, int_(e, 1))),
                    )
                ),
            ),
            e.mb.return_to(label, _cat(e, q, s_(e, '"'))),
        ),
    )


def _joined(e, label, items, sep):
    """An expression: the strings of the list `items` joined by `sep`."""
    out = e.v(label + "_o")
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_o", s_(e, "")),
            each(
                e,
                label + "_e",
                items,
                "strs_ref",
                label + "_x",
                e.seq(
                    e.if_only(_nonempty(e, out), e.mb.set(out, _cat(e, out, s_(e, sep)))),
                    e.mb.set(out, _cat(e, out, e.v(label + "_x"))),
                ),
            ),
            e.mb.return_to(label, take(e, "str_ref", out)),
        ),
    )


def _error_snippet(e):
    err = graft(e, e.v("error"))
    toks = graft(e, e.v("tokens"))
    at, n = e.v("__at"), e.v("__n")
    within = e.mb.operator_lt(at, n)

    def where(inside, past):
        return e.if_else(within, _cat(e, *inside), _cat(e, *past))

    message = e.match_of(
        e.fld(err, "expected"),
        "__x",
        None,
        p(
            "value",
            where(
                [
                    s_(e, "invalid value for "),
                    e.fld(e.v("__x"), "node"),
                    s_(e, ": expected "),
                    e.fld(e.v("__x"), "shape"),
                ],
                [s_(e, "missing "), e.fld(e.v("__x"), "node"), s_(e, " ("), e.fld(e.v("__x"), "shape"), s_(e, ")")],
            ),
        ),
        p(
            "subcommand",
            where(
                [s_(e, "unknown subcommand, expected one of: "), _joined(e, "__sj", e.v("__x"), ", ")],
                [s_(e, "missing subcommand, one of: "), _joined(e, "__sk", e.v("__x"), ", ")],
            ),
        ),
        p("end", _cat(e, s_(e, "unexpected argument"))),
        p("flag_once", _cat(e, e.v("__x"), s_(e, " given more than once"))),
        p("flag_required", _cat(e, s_(e, "missing required flag "), e.v("__x"))),
        p("key_once", _cat(e, s_(e, "key "), e.v("__x"), s_(e, " given more than once"))),
    )
    line, caret, i = e.v("__line"), e.v("__caret"), e.v("__i")
    return e.mb.labeled(
        "__et",
        e.seq(
            e.let("__at", e.fld(err, "at")),
            e.let("__n", op(e, "list_len", lo(e, "strs_ref"), toks)),
            e.let("__line", graft(e, e.v("command"))),
            e.let("__caret", int_(e, 0)),
            e.let("__i", int_(e, 0)),
            e.mb.labeled(
                "__el",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(i, n), e.mb.return_label("__el")),
                        e.if_only(e.eq(i, at), e.mb.set(caret, e.mb.operator_add(_len(e, line), int_(e, 1)))),
                        e.mb.set(
                            line,
                            _cat(e, line, s_(e, " "), _quoted(e, "__q", op(e, "list_at", lo(e, "strs_ref"), toks, i))),
                        ),
                        e.mb.set(i, e.mb.operator_add(i, int_(e, 1))),
                    )
                ),
            ),
            e.if_only(e.mb.operator_ge(at, n), e.mb.set(caret, e.mb.operator_add(_len(e, line), int_(e, 1)))),
            e.let(
                "__out",
                _cat(e, s_(e, "Error parsing arguments.\n\n * "), message, s_(e, "\n   "), line, s_(e, " <END>\n   ")),
            ),
            _pad(e, "__ep", caret),
            _app(e, s_(e, "^\n")),
            e.mb.return_to("__et", take(e, "str_ref", e.v("__out"))),
        ),
    )


def _shell_quoted(e, s):
    """An expression: `s` as one POSIX shell word: itself when every char is safe, else in single quotes (a `'`
    inside written `'\\''`)."""
    j, c = e.v("__sj"), e.v("__sc")
    one = op(e, "slice", s, j, e.mb.operator_add(j, int_(e, 1)))

    def rng(lo_, hi):
        return e.if_else(e.mb.operator_ge(c, int_(e, ord(lo_))), e.mb.operator_le(c, int_(e, ord(hi))), false_(e))

    safe = or_(e, or_(e, rng("a", "z"), rng("A", "Z")), rng("0", "9"))
    for ch in SHELL_SAFE:
        safe = or_(e, safe, e.eq(c, int_(e, ord(ch))))

    def each(body_):
        return e.seq(
            e.mb.set(j, int_(e, 0)),
            e.mb.labeled(
                "__sl",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(j, _len(e, s)), e.mb.return_label("__sl")),
                        e.mb.set(c, op(e, "code_at", s, j)),
                        body_,
                        e.mb.set(j, e.mb.operator_add(j, int_(e, 1))),
                    )
                ),
            ),
        )

    q = e.v("__sq")
    return e.mb.labeled(
        "__sh",
        e.seq(
            e.let("__sj", int_(e, 0)),
            e.let("__sc", int_(e, 0)),
            e.let("__ok", _nonempty(e, s)),
            each(e.if_only(e.not_(safe), e.mb.set(e.v("__ok"), false_(e)))),
            # a copy: the quoted word below is a new string too
            e.if_only(e.v("__ok"), e.mb.return_to("__sh", op(e, "str_value", s))),
            e.let("__sq", s_(e, "'")),
            each(
                e.if_else(
                    e.eq(c, int_(e, SQUOTE)), e.mb.set(q, _cat(e, q, s_(e, "'\\''"))), e.mb.set(q, _cat(e, q, one))
                )
            ),
            e.mb.return_to("__sh", _cat(e, q, s_(e, "'"))),
        ),
    )


def _complete_snippet(e):
    return e.mb.labeled(
        "__ct",
        e.seq(
            e.let("__out", s_(e, "")),
            each(
                e,
                "__cc",
                graft(e, e.v("candidates")),
                "strs_ref",
                "__cd",
                _app(e, _shell_quoted(e, e.v("__cd")), s_(e, "\n")),
            ),
            e.mb.return_to("__ct", take(e, "str_ref", e.v("__out"))),
        ),
    )


def _gen_debug(e, top):
    """`gen_debug((parser, ops, ref, v))`: the value `v` of the value type `ref` as text, the same on every target
    (what tests compare): a struct `{field: value, ...}`, a union's variant `name(payload)` or `name`, an enum's
    choice `name`, a list `[a, b]`, a map `{key: value, ...}` in its order, an option `some(value)` or `none`, a
    string quoted as the error report quotes tokens, numbers in the target's decimal text, `true`/`false`.

    A string, a list, a map and a struct are read more than once: their value is bound once (`__dvb`, through the
    layer's `borrow`: a temporary moves in, a place is borrowed) and read through the binding (a code value spliced
    twice would run its code twice: on an SSA target, defining the same names twice). A struct is read where it is,
    once per field: it is a binding, a part of one or a list's or map's element, which is bound once where it is read
    (a struct is never a temporary here: `debug` reads a binding). An option is matched through `borrow` (its
    payload read where it is, not moved out of what holds it); a union, a number or a bool is read once (a union is
    a part of the value `debug` owns: a case takes its payload)."""
    v = e.v("__dvb")
    once = graft(e, e.v("v"))

    def bound(expr):
        """`expr` (reading the value as `__dvb`) with the value bound once."""
        return e.mb.labeled(
            "__db",
            e.seq(
                e.let("__dvb", op(e, "borrow", lo(e, "ref"), once)),
                e.mb.return_to("__db", expr),
            ),
        )

    out = e.v("__dv")

    def app(*parts):
        return e.mb.set(out, _cat(e, out, *parts))

    def sub_debug(ref_bind, value):
        return gen_call(e, "gen_debug", lo(e, ref_bind), value)

    def read_once(label, lets, expr):
        """`expr` with each element read bound once (a number is copied, anything else is a borrow of the
        element): an element's text reads it more than once (a struct's, each field)."""
        return e.mb.labeled(label, e.seq(*[e.let(n, x) for n, x in lets], e.mb.return_to(label, expr)))

    def joined(label, open_, close, count, item):
        """`open_`, the items `item(i)` (an expression of the text of the `i`th) joined by `, `, `close`."""
        i = e.v(label + "_i")
        return e.mb.labeled(
            label,
            e.seq(
                e.let("__dv", s_(e, open_)),
                e.let(label + "_i", int_(e, 0)),
                e.mb.labeled(
                    label + "_l",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.mb.operator_ge(i, count), e.mb.return_label(label + "_l")),
                            e.if_only(e.mb.operator_gt(i, int_(e, 0)), app(s_(e, ", "))),
                            app(item(i)),
                            e.mb.set(i, e.mb.operator_add(i, int_(e, 1))),
                        )
                    ),
                ),
                e.mb.return_to(label, _cat(e, out, s_(e, close))),
            ),
        )

    def code(expr):
        return _ret_code(e, staged_in(e, expr))

    def code_bound(expr):
        return code(bound(expr))

    list_text = joined(
        "__dl",
        "[",
        "]",
        op(e, "list_len", lo(e, "ref"), v),
        lambda i: read_once("__dle", [("__de", op(e, "list_at", lo(e, "ref"), v, i))], sub_debug("elem", e.v("__de"))),
    )
    map_text = joined(
        "__dm",
        "{",
        "}",
        op(e, "map_len", lo(e, "ref"), v),
        lambda i: read_once(
            "__dme",
            [
                ("__dk", op(e, "map_key_at", lo(e, "ref"), v, i)),
                ("__dw", op(e, "map_value_at", lo(e, "ref"), v, i)),
            ],
            _cat(e, sub_debug("kref", e.v("__dk")), s_(e, ": "), sub_debug("vref", e.v("__dw"))),
        ),
    )
    option_text = e.match_of(
        op(e, "borrow", lo(e, "ref"), once),
        "__dp",
        None,
        p("some", _cat(e, s_(e, "some("), sub_debug("elem", e.v("__dp")), s_(e, ")"))),
        p("none", s_(e, "none")),
    )
    # a declared type: a struct's fields, or a chain of matches over a union's or enum's members
    struct_fields = e.seq(
        e.let("__fields", e.list_new(e.mb.types_cve())),
        e.foreach(
            e.call_m0(e.v("decl"), "members"),
            "__m",
            e.seq(
                e.let("mname", e.call_m0(e.v("__m"), "name")),
                e.let("mref", e.call_m0(e.v("__m"), "type")),
                e.push(
                    e.v("__fields"),
                    staged_in(
                        e,
                        _cat(e, s_lo(e, "mname"), s_(e, ": "), sub_debug("mref", e.mb.field(once, lo(e, "mname")))),
                    ),
                ),
            ),
        ),
        e.let("rest", e.list_new(e.mb.types_cve(), staged_in(e, s_(e, "{")))),
        foreach_index(
            e,
            e.v("__fields"),
            "__fc",
            "__fi",
            e.call_m(
                e.v("rest"),
                "set",
                e.tup(
                    e.int_of(0),
                    e.if_else(
                        e.eq(e.v("__fi"), e.int_of(0)),
                        staged_in(
                            e, _cat(e, graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))), graft(e, e.v("__fc")))
                        ),
                        staged_in(
                            e,
                            _cat(
                                e,
                                graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))),
                                s_(e, ", "),
                                graft(e, e.v("__fc")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        code(_cat(e, graft(e, e.call_m(e.v("rest"), "get", e.int_of(0))), s_(e, "}"))),
    )
    # a union's or enum's members: one match over them all (eval.expr_match), each arm's text made inside the match,
    # where the payload `__vp` is bound
    with_payload = _cat(e, s_lo(e, "mname"), s_(e, "("), sub_debug("mref", e.v("__vp")), s_(e, ")"))

    def branch(arm):
        return e.push(
            e.v("cases"),
            e.call(
                e.eval_builtin("expr_match_branch"),
                e.rec(p("condition", e.stage(e.lower(e.v("mname")))), p("body", e.stage(arm))),
            ),
        )

    alternatives = e.seq(
        e.let("cases", e.list_new(e.mb.builtin("types", "expr_match_branch"))),
        e.foreach(
            e.call_m0(e.v("decl"), "members"),
            "__m",
            e.seq(
                e.let("mname", e.call_m0(e.v("__m"), "name")),
                e.match_of(
                    e.call_m0(e.v("__m"), "payload"),
                    "__mp",
                    None,
                    p("some", e.seq(e.let("mref", e.v("__mp")), branch(with_payload))),
                    p("none", branch(s_lo(e, "mname"))),
                ),
            ),
        ),
        _ret_code(
            e,
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(
                        e.eval_builtin("expr_match"),
                        e.rec(
                            p("loc", loc(e)),
                            p("base", e.stage(once)),
                            p("element_key", e.stage(e.s("__vp"))),
                            p("cases", e.v("cases")),
                            p("fallback", e.opt_none(e.mb.types_expr())),
                        ),
                    ),
                ),
            ),
        ),
    )
    ref_spec = ("ref", ("obj", e.lower(e.fld(e.v("ag"), "vt", "type"))))
    cf_impl(
        e,
        top,
        "gen_debug",
        body(
            e,
            *args(e, "aargvark_text.gen_debug", [ref_spec, ("v", None)]),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__r",
                None,
                p("bool", code(e.if_else(once, s_(e, "true"), s_(e, "false")))),
                p("int", code(op(e, "num_text", lo(e, "ref"), once))),
                p("float", code(op(e, "num_text", lo(e, "ref"), once))),
                p("string", code_bound(_quoted(e, "__dq", v))),
                p("list", e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), code_bound(list_text))),
                p("option", e.seq(e.let("elem", e.fld(e.v("__r"), "elem")), code(option_text))),
                p(
                    "map",
                    e.seq(
                        e.let("kref", e.fld(e.v("__r"), "key")),
                        e.let("vref", e.fld(e.v("__r"), "value")),
                        code_bound(map_text),
                    ),
                ),
                p(
                    "named",
                    e.seq(
                        e.let("decl", e.fld(e.v("__r"), "decl")),
                        e.match_of(
                            e.call_m0(e.v("decl"), "kind"),
                            "__dk",
                            None,
                            p("struct", struct_fields),
                            p("union", alternatives),
                            p("enum", alternatives),
                        ),
                    ),
                ),
            ),
        ),
    )


def gen_call(e, name, *args_):
    """A call of this module's constant function `name` from generated code over the parser, the ops and `args_`."""
    return e.call(_up(e, e.fld(e.v(name + "_b"), "func")), e.tup(lo(e, "parser"), graft(e, e.v("ops")), *args_))


FNS = {
    "gen_help_text": ([("help", None), ("color", None)], _help_snippet),
    "gen_error_text": ([("command", None), ("tokens", None), ("error", None)], _error_snippet),
    "gen_complete_text": ([("candidates", None)], _complete_snippet),
}


def module(e):
    top = [
        e.let("ag", e.import_local("ag", aargvark.FILE)),
        e.let("ansi", e.import_local("ansi", ansi.FILE)),
        e.let("parser", e.fld(e.v("ag"), "parser")),
        e.let("d", e.define()),
    ]
    for name in [*FNS, "gen_debug"]:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s("aargvark_text." + name))))
    for name, (specs, snippet) in FNS.items():
        cf_impl(e, top, name, body(e, *args(e, "aargvark_text." + name, specs), _ret_code(e, staged_in(e, snippet(e)))))
    _gen_debug(e, top)
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(*[p(name, e.fld(e.v(name + "_b"), "func")) for name in [*FNS, "gen_debug"]])))
    return top
