"""css.atz: CSS stylesheets built on the dynamic target, every declaration checked against the spec's grammar.

The spec is webref's consolidated CSS data (`@webref/css`, `ed/css.json` at `SPEC_COMMIT`): its properties, types,
functions and at-rules with their descriptors, each with a value definition syntax. The module reads it when it
compiles and keeps five tables (property, type, function, at-rule, descriptor syntax texts); a declaration's value is
matched against its property's (or descriptor's) syntax, the referenced types, properties and functions parsed from
the tables as the match reaches them. A function scoped to a feature (`rect() for clip`) is the one a reference
inside that feature's syntax reaches.

Values are component values (`value`), made through the component types with `as`:

    3 as css.px, 1.5 as css.em, 50 as css.pct (a percentage), 2 as css.int, 0.5 as css.num,
    "auto" as css.ident, "Helvetica Neue" as css.str (a quoted string), "a.png" as css.url, "#0af" as css.hex,
    "/" as css.delim (a delimiter: `,` `/` `+` `-` `*` `:` `=` `<` `>` `!` `[` `]` `|` `~` `$` `^` `.`),
    "U+0-7F" as css.urange (a unicode range), "@media" as css.at_keyword, "#main" as css.id (an ID)

Every CSS dimension unit is a type of its own (`UNITS`). Numbers convert from constants and from runtime numbers,
the text types from constant and runtime strings; a runtime value is checked when it converts (a malformed
identifier, a non-finite number), the error located at the conversion. A component type converts to `value`, so a
tuple of components converts to `list(value)`. `fn((name, args))` is a function value (`rgb(...)`, `calc(...)`),
`parens(args)` a parenthesized block (`( <calc-sum> )`); `args` and a declaration's values are component lists,
separated by spaces when rendered, a `,` delimiter written after the component before it.

Declarations and rules record where they were written (the const functions take the caller's location):

    decl((name, values))            a declaration; `important((name, values))` the same with `!important`
    sheet(())                       a stylesheet (its root node)
    rule((parent, selector, decls)) a style rule under `parent` (the sheet, an at-rule, or a rule: nesting), its
                                    declarations checked as properties; yields the rule, for nested rules
    at((parent, name, prelude))     a block at-rule holding rules (`@media`, `@supports`, `@layer`, `@container`,
                                    `@scope`, `@keyframes`, ...); yields its node
    at_decls((parent, name, prelude, decls))
                                    a block at-rule holding declarations (`@font-face`, `@property`, `@page`,
                                    `@counter-style`, ...), checked as the at-rule's descriptors; yields its node
    at_stmt((parent, name, prelude)) a statement at-rule (`@import`, `@namespace`, `@layer a, b`)
    node.render({frames})           {css, map, frames}: the text, its source map v3 (naming the frame sidecar
                                    `frames` its source, srcmap.atz's) and the sidecar itself

`ident_ok(s)` is whether `s` is a CSS identifier. `decl_loc`, `rule_loc`, `at_loc`, `at_decls_loc`, `at_stmt_loc` are
the const functions' implementations, their arguments a record with an explicit `loc` (a library building rules
for its callers passes its own caller's location). An at-rule name must be the spec's, and of the form used (a
block of rules, a block of declarations, a statement). A declaration's name is a property of the spec or a custom
property (`--name`, any value); the value may also be a CSS-wide keyword alone (`inherit`, `initial`, `unset`,
`revert`, `revert-layer`), and a value holding an arbitrary substitution function (`var()`, `env()`, `attr()`,
`if()`, `inherit()`) is valid as written (CSS checks it once substituted). Selectors and at-rule preludes are
written as given.

The grammar's basic types (those the spec defines in prose) are matched by component kind: `<number>`,
`<integer>`, `<percentage>`, `<dimension>`, the dimensions by unit category (`<length>` also takes a zero number),
`<zero>`, `<ident>`, `<custom-ident>`, `<dashed-ident>`, `<custom-property-name>`, `<string>`, `<hex-color>`,
`<id>`, `<url-modifier>`, the token types, and `<declaration-value>`/`<any-value>` (any components); numeric ranges
(`<length [0,∞]>`) are checked on numbers written as numbers. A URL value is the function `url(<string>)`, matched by
the spec's own `<url>`. A math function (`calc()`, `min()`, `clamp()`, ...) stands for any numeric type, its
arguments checked against its own syntax.

The other types the spec defines only in prose take the grammars of `PROSE_TYPES`, each written from its own spec,
and a few are matched by rule (`RULE_TYPES`, with the basic types): `<whole-value>` the syntax of the property it is
inside, `<boolean-expr[ T ]>` its syntax over the parameter's group, `<function-token> ... )` any function whose
arguments match, `<style-feature-name>` a property of the spec or a custom property. When the spec comes to define a
hand-written type (a prose type gets a syntax, a rule type one other than the syntax pinned), the module fails to
compile, the error at the hand-written entry: the hand-written definition is to be removed. A value reaching a type
the spec gives no grammar fails to match, and the error names that type.
"""

from ..core import srcmap, values
from ..eco_mb import p
from ..memory import borrows
from ..target_mb import (
    a,
    acc,
    accessor,
    and_b,
    asp_id,
    body,
    bool_t,
    cast_value,
    errs_t,
    const_eval_in,
    const_fn,
    cve_t,
    cve_type,
    def_iface,
    def_obj,
    dfalse,
    dtrue,
    graft,
    has,
    has_b,
    in_,
    int_t,
    is_const,
    is_equal,
    loc,
    lt,
    lv,
    method,
    mk,
    ok_cve,
    or_b,
    outer,
    push,
    ret_m,
    self_type,
    str_,
    t,
    as_er,
    type_aspect,
    ubytes,
    unwrap_cve_m,
    xx,
)

FILE = "css.atz"

SPEC_REPO = "https://github.com/w3c/webref"

# The `@webref/css@latest` release branch: the consolidated `ed/css.json`.
SPEC_COMMIT = "bb927df3d6cc86f1c0beca204844a170a0843a18"

# Every dimension unit (css-values-4/5, css-speech for decibels and semitones) by the basic type it is a value of.
UNITS = {
    "length": [
        "em",
        "rem",
        "ex",
        "rex",
        "cap",
        "rcap",
        "ch",
        "rch",
        "ic",
        "ric",
        "lh",
        "rlh",
        "vw",
        "svw",
        "lvw",
        "dvw",
        "vh",
        "svh",
        "lvh",
        "dvh",
        "vi",
        "svi",
        "lvi",
        "dvi",
        "vb",
        "svb",
        "lvb",
        "dvb",
        "vmin",
        "svmin",
        "lvmin",
        "dvmin",
        "vmax",
        "svmax",
        "lvmax",
        "dvmax",
        "cqw",
        "cqh",
        "cqi",
        "cqb",
        "cqmin",
        "cqmax",
        "cm",
        "mm",
        "q",
        "in",
        "pt",
        "pc",
        "px",
    ],
    "angle": ["deg", "grad", "rad", "turn"],
    "time": ["s", "ms"],
    "frequency": ["hz", "khz"],
    "resolution": ["dpi", "dpcm", "dppx", "x"],
    "flex": ["fr"],
    "decibel": ["db"],
    "semitones": ["st"],
}

# The component types beside the units: name -> category (how a value of it is made).
COMPONENT_TYPES = {
    "pct": "pct",
    "num": "num",
    "int": "int",
    "ident": "ident",
    "str": "str",
    "url": "url",
    "hex": "hex",
    "delim": "delim",
    "urange": "urange",
    "at_keyword": "at_keyword",
    "id": "id",
}

# The grammars of the types the spec defines in prose (each from its own spec's definition), taken where the spec's
# table has no syntax for the type. `<declaration-list>` is left out: only `{...}` blocks of at-rules hold it, and no
# value is such a block.
PROSE_TYPES = {
    # css-fonts-4: "parse a list of <font-src>s"
    "font-src-list": "<font-src>#",
    # css-speech-1 voice-family
    "age": "child | young | old",
    "gender": "male | female | neutral",
    "voice-family-name": "<string> | <custom-ident>+",
    # CSS2 rect(): "may either have a <length> value or auto"
    "top": "<length> | auto",
    "right": "<length> | auto",
    "bottom": "<length> | auto",
    "left": "<length> | auto",
    # css-ui-4 nav-*: "It is a <string>"
    "target-name": "<string>",
    # scroll-animations-1's named timeline ranges
    "timeline-range-name": "cover | contain | entry | exit | entry-crossing | exit-crossing | scroll",
    # pointer-animations-1
    "timeline-range-center-subject": "source | target",
    # animation-triggers-1
    "animation-action": "none | play | play-once | play-forwards | play-backwards | pause | reset | replay",
    # css-values-5 calc-size(): the sizing keywords (and the fit-content() function)
    "size-keyword": "auto | min-content | max-content | fit-content | stretch | <fit-content()>",
    # css-ui-4 cursor: image-set() with its <image> restricted to <url>
    "url-set": "image-set( [ [ <url> | <string> ] [ <resolution> || type( <string> ) ]? ]# )",
    # css-conditional-5 / css-anchor-position-2: "the same as for a media feature"
    "size-feature": "<mf-plain> | <mf-boolean> | <mf-range>",
    "scroll-state-feature": "<mf-plain> | <mf-boolean> | <mf-range>",
    "anchored-feature": "<mf-plain> | <mf-boolean> | <mf-range>",
    # mediaqueries-5: "a comma-separated list of component values, ... each entry as a <media-query>"
    "media-query-list": "<media-query>#",
    # css-conditional-5
    "style-feature-value": "<declaration-value>",
    "supports-condition-name": "<extension-name>",
    # css-conditional-5: what "consume a declaration" parses
    "declaration": "<ident> : <declaration-value> [ ! important ]?",
}

# css-values-4/5's math functions: each stands for any numeric type.
MATH_FUNCTIONS = [
    "calc",
    "min",
    "max",
    "clamp",
    "round",
    "mod",
    "rem",
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "atan2",
    "pow",
    "sqrt",
    "hypot",
    "log",
    "exp",
    "abs",
    "sign",
    "progress",
    "media-progress",
    "container-progress",
    "random",
    "sibling-index",
    "sibling-count",
]

# css-values-5's arbitrary substitution functions: a value holding one is valid as written.
SUBSTITUTION_FUNCTIONS = ["var", "env", "attr", "if", "inherit"]

CSS_WIDE = ["inherit", "initial", "unset", "revert", "revert-layer"]

DELIMS = [",", "/", "+", "-", "*", ":", "=", "<", ">", "!", "[", "]", "|", "~", "$", "^", "."]

# Basic types matched on a component's kind alone: type name -> kinds.
KIND_TYPES = {
    "ident": ["ident"],
    "ident-token": ["ident"],
    "string": ["string"],
    "string-token": ["string"],
    "hex-color": ["hex"],
    "hash-token": ["hex", "hash"],
    "id": ["hash"],
    "unicode-range-token": ["urange"],
    "at-keyword-token": ["at-keyword"],
    # css-values-4: "either an <ident> or a functional notation"
    "url-modifier": ["ident", "function"],
    "number-token": ["number", "integer"],
    "dimension-token": ["dimension"],
    "percentage-token": ["percentage"],
}

# Numeric basic types: name -> (kinds, unit category or None for any unit of the kinds, zero number taken).
NUMERIC_TYPES = {
    "number": (["number", "integer"], None, False),
    "integer": (["integer"], None, False),
    "percentage": (["percentage"], None, False),
    "dimension": (["dimension"], None, False),
    "zero": ([], None, True),
    "length": (["dimension"], "length", True),
    "angle": (["dimension"], "angle", False),
    "time": (["dimension"], "time", False),
    "frequency": (["dimension"], "frequency", False),
    "resolution": (["dimension"], "resolution", False),
    "flex": (["dimension"], "flex", False),
    "decibel": (["dimension"], "decibel", False),
    "semitones": (["dimension"], "semitones", False),
}

RENDER_INDENT = "  "


# ---- expression shorthands ----


def _ch(e, c):
    return e.n(ord(c))


def _is(e, x, c):
    return e.eq(x, _ch(e, c))


def _rng(e, x, lo, hi):
    return and_b(e, e.mb.operator_ge(x, _ch(e, lo)), e.mb.operator_le(x, _ch(e, hi)))


def _any(e, *conds):
    out = conds[-1]
    for c in reversed(conds[:-1]):
        out = or_b(e, c, out)
    return out


def _all(e, *conds):
    out = conds[-1]
    for c in reversed(conds[:-1]):
        out = and_b(e, c, out)
    return out


def _add(e, x, y):
    return e.mb.operator_add(x, y)


def _sub(e, x, y):
    return e.mb.operator_sub(x, y)


def _lt(e, x, y):
    return e.mb.operator_lt(x, y)


def _get(e, list_, i):
    return e.call_m(list_, "get", i)


def _len(e, list_):
    return e.fld(list_, "len")


def _i(e, n):
    return e.int_of(n)


def _m0(e, obj, name):
    return e.call_m(obj, name, e.tup())


def _while(e, label, cond, *stmts):
    return e.mb.labeled(
        label,
        e.mb.loop(e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts)),
    )


def _str_eq_any(e, x, words):
    return _any(e, *[e.eq(x, e.s(w)) for w in words])


def _fail(e, loc_, msg):
    """Throws the compile error `msg` at `loc_` to the module's top level (a statement: control ends)."""
    return e.match_of(
        e.eresult_err(str_(e), loc_, msg),
        "__x",
        None,
        p("ok", e.mb.panic(e.s("css: an error result held no error"))),
        p("errs", e.mb.throw_(e.v("__x"))),
    )


def _opt_t(e, typ):
    return e.call(e.mb.types_option(), typ)


def _tuple_t(e, *types):
    return e.call(e.mb.builtin("types", "tuple"), e.list_new(e.mb.eval_type(), *types))


def _dbl(e):
    return e.types_double()


def _loc_t(e):
    return e.types_loc()


def _utf8(e, bytes_):
    """The string of the UTF-8 bytes `bytes_` (a `list(byte)`); the bytes are always a slice of a string at ASCII
    boundaries, so they decode."""
    return e.match_of(
        e.call(e.eval_builtin("str_from_utf8"), bytes_),
        "__s",
        None,
        p("some", e.v("__s")),
        p("none", e.mb.panic(e.s("css: a slice of a string is not UTF-8"))),
    )


def _ustr(e, ubytes):
    """The string of json-dynamic.atz's unsigned bytes (keys and strings)."""
    return e.seq(
        e.let("__sb", e.list_new(e.mb.types_byte())),
        e.foreach(ubytes, "__ub", push(e, e.v("__sb"), e.call_m(e.v("__ub"), "wrap", e.mb.types_byte()))),
        e.ret(_utf8(e, e.v("__sb"))),
    )


# ---- function declarations: every function is declared before any body, so bodies call each other ----


FUNCS = {}


def _decl_fn(e, x, name):
    x.append(e.let(name + "_b", e.def_func(e.v("d"), "css." + name)))
    x.append(e.let(name, e.fld(e.v(name + "_b"), "func")))


def _impl_fn(e, x, name, arg, ret, body_):
    """The set's function `name`. Its exception type is decided once every body is built (`_declare_throws`): a
    function that fails (`_fail`), or calls one that does, throws its compile errors to the module's top level
    (`list(expr_err)`; the functions run in module-level code, the const functions' stages too)."""
    exc = e.option_type_none()
    _FN_BODIES.append((name, body_, exc))
    x.append(
        e.func_impl(
            e.v(name + "_b"),
            arg,
            e.option_type_none() if ret is None else e.option_type_some(ret),
            exc,
            e.stage(body_),
        )
    )


# (name, body, exception type node) of every `_impl_fn` of the module being built
_FN_BODIES = []


def _body_throws(node, throwing):
    """Whether the body `node` throws (a call of the `throw` builtin) or calls a function of `throwing` (a set
    function is called through its lowered binding)."""
    if isinstance(node, dict):
        variant = node.get("variant")
        if isinstance(variant, dict) and len(variant) == 1:
            ((kind, v),) = variant.items()
            if kind == "field" and v["key"]["variant"].get("literal", {}).get("str") == "throw":
                ((bk, bv),) = v["base"]["variant"].items()
                if bk == "scope_use" and bv["variant"].get("literal", {}).get("str") == "builtins":
                    return True
            if kind == "lower" and isinstance(v, dict):
                ((uk, uv),) = v["variant"].items()
                if uk == "scope_use" and uv["variant"].get("literal", {}).get("str") in throwing:
                    return True
        return any(_body_throws(x, throwing) for x in node.values())
    if isinstance(node, list):
        return any(_body_throws(x, throwing) for x in node)
    return False


def _declare_throws(e):
    """Sets the exception type of every `_impl_fn` that fails, directly or through the set's functions it calls."""
    throwing = set()
    changed = True
    while changed:
        changed = False
        for name, body_, _ in _FN_BODIES:
            if name not in throwing and _body_throws(body_, throwing):
                throwing.add(name)
                changed = True
    for name, _, exc in _FN_BODIES:
        if name in throwing:
            exc.clear()
            exc.update(e.mb.opt_some_type(errs_t(e)))
    _FN_BODIES.clear()
    return throwing


def _f(e, name, arg):
    """A call of the set's function `name` from a body."""
    return e.call(lv(e, name), arg)


def _fr(e, name, *fields):
    return _f(e, name, e.rec(*fields))


# ---- the spec tables, read when the module compiles ----


def _spec(e, x):
    """Binds `props`, `types`, `fns`, `ats`, `descs` (name -> syntax text, "" for a feature without one; a scoped
    function under `name() for <scope>` as well as its own name when unscoped) and `unit_cat` (unit -> category)."""
    for m in ["props", "types", "fns", "ats", "descs", "unit_cat"]:
        x.append(e.let(m, e.map_new(str_(e), str_(e))))
    for cat, units in UNITS.items():
        for u in units:
            x.append(e.call_m(e.v("unit_cat"), "put", e.tup(e.s(u), e.s(cat))))
    x.append(e.let("jd", e.import_local("jd", "json-dynamic.atz")))
    x.append(e.let("f", e.fld(e.import_git("w", SPEC_REPO, SPEC_COMMIT), "ed", "css.json")))
    x.append(
        e.let(
            "bytes",
            ubytes(
                e,
                e.call_m(
                    e.v("f"),
                    "read",
                    e.rec(p("offset", e.int_of(0)), p("len", e.fld(e.v("f"), "len"))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "jp",
            e.call(
                e.fld(e.fld(e.v("jd"), "parser"), "new"),
                e.call(
                    e.fld(e.fld(e.v("jd"), "reader"), "new"),
                    e.rec(p("bytes", e.v("bytes")), p("pos", e.int_of(0))),
                ),
            ),
        )
    )
    # The walk: depth 1 the document, 2 a section's array, 3 a feature, 4 a feature's array (`for`, `descriptors`),
    # 5 a descriptor.
    x.append(
        e.let(
            "st",
            e.rec(
                p("depth", e.int_of(0)),
                p("section", e.dstr("")),
                p("key3", e.dstr("")),
                p("key5", e.dstr("")),
                p("name", e.dstr("")),
                p("syntax", e.dstr("")),
                p("dname", e.dstr("")),
                p("dsyntax", e.dstr("")),
                p("fstart", e.int_of(0)),
                p("dstart", e.int_of(0)),
            ),
        )
    )
    # every feature's `for` scopes and descriptors, in order: a feature's own start at its index `fstart`/`dstart`
    x.append(e.let("fors", e.str_list()))
    x.append(e.let("dnames", e.str_list()))
    x.append(e.let("dsyntaxes", e.str_list()))
    st = lambda f: e.fld(e.v("st"), f)
    depth_is = lambda n: e.eq(st("depth"), e.n(n))
    commit = e.seq(
        e.if_only(
            e.eq(st("section"), e.s("properties")), e.call_m(e.v("props"), "put", e.tup(st("name"), st("syntax")))
        ),
        e.if_only(e.eq(st("section"), e.s("types")), e.call_m(e.v("types"), "put", e.tup(st("name"), st("syntax")))),
        e.if_only(
            e.eq(st("section"), e.s("functions")),
            e.seq(
                e.if_only(
                    e.eq(_len(e, e.v("fors")), st("fstart")),
                    e.call_m(e.v("fns"), "put", e.tup(st("name"), st("syntax"))),
                ),
                e.let("fi", st("fstart")),
                _while(
                    e,
                    "cf",
                    _lt(e, e.v("fi"), _len(e, e.v("fors"))),
                    e.call_m(
                        e.v("fns"),
                        "put",
                        e.tup(e.cat(st("name"), e.s(" for "), _get(e, e.v("fors"), e.v("fi"))), st("syntax")),
                    ),
                    e.incr(e.v("fi")),
                ),
            ),
        ),
        e.if_only(
            e.eq(st("section"), e.s("atrules")),
            e.seq(
                e.call_m(e.v("ats"), "put", e.tup(st("name"), st("syntax"))),
                e.let("di", st("dstart")),
                _while(
                    e,
                    "cd",
                    _lt(e, e.v("di"), _len(e, e.v("dnames"))),
                    e.call_m(
                        e.v("descs"),
                        "put",
                        e.tup(
                            e.cat(st("name"), e.s(" "), _get(e, e.v("dnames"), e.v("di"))),
                            _get(e, e.v("dsyntaxes"), e.v("di")),
                        ),
                    ),
                    e.incr(e.v("di")),
                ),
            ),
        ),
    )
    x.append(
        e.mb.labeled(
            "doc",
            e.mb.loop(
                e.match_of(
                    e.call_m(e.v("jp"), "next", e.tup()),
                    "ev",
                    e.seq(),
                    p("end", e.mb.return_label("doc")),
                    p("error", e.mb.panic(e.s("css: the spec's css.json is not json"))),
                    p(
                        "object_begin",
                        e.seq(
                            e.incr(st("depth")),
                            e.if_only(
                                depth_is(3),
                                e.seq(
                                    e.mb.set(st("name"), e.dstr("")),
                                    e.mb.set(st("syntax"), e.dstr("")),
                                    e.mb.set(st("fstart"), _len(e, e.v("fors"))),
                                    e.mb.set(st("dstart"), _len(e, e.v("dnames"))),
                                ),
                            ),
                            e.if_only(
                                depth_is(5),
                                e.seq(e.mb.set(st("dname"), e.dstr("")), e.mb.set(st("dsyntax"), e.dstr(""))),
                            ),
                        ),
                    ),
                    p(
                        "object_end",
                        e.seq(
                            e.if_only(depth_is(3), commit),
                            e.if_only(
                                and_b(e, depth_is(5), e.eq(st("key3"), e.s("descriptors"))),
                                e.seq(push(e, e.v("dnames"), st("dname")), push(e, e.v("dsyntaxes"), st("dsyntax"))),
                            ),
                            e.mb.set(st("depth"), _sub(e, st("depth"), e.int_of(1))),
                        ),
                    ),
                    p("array_begin", e.incr(st("depth"))),
                    p("array_end", e.mb.set(st("depth"), _sub(e, st("depth"), e.int_of(1)))),
                    p(
                        "key",
                        e.seq(
                            e.let("kk", _ustr(e, e.v("ev"))),
                            e.if_only(depth_is(1), e.mb.set(st("section"), e.v("kk"))),
                            e.if_only(depth_is(3), e.mb.set(st("key3"), e.v("kk"))),
                            e.if_only(depth_is(5), e.mb.set(st("key5"), e.v("kk"))),
                        ),
                    ),
                    p(
                        "string",
                        e.seq(
                            e.let("sv", _ustr(e, e.v("ev"))),
                            e.if_only(
                                depth_is(3),
                                e.seq(
                                    e.if_only(e.eq(st("key3"), e.s("name")), e.mb.set(st("name"), e.v("sv"))),
                                    e.if_only(e.eq(st("key3"), e.s("syntax")), e.mb.set(st("syntax"), e.v("sv"))),
                                ),
                            ),
                            e.if_only(
                                and_b(e, depth_is(4), e.eq(st("key3"), e.s("for"))),
                                push(e, e.v("fors"), e.v("sv")),
                            ),
                            e.if_only(
                                and_b(e, depth_is(5), e.eq(st("key3"), e.s("descriptors"))),
                                e.seq(
                                    e.if_only(e.eq(st("key5"), e.s("name")), e.mb.set(st("dname"), e.v("sv"))),
                                    e.if_only(e.eq(st("key5"), e.s("syntax")), e.mb.set(st("dsyntax"), e.v("sv"))),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )
    )


# The types the matcher handles by rule rather than by a grammar of the spec (`single`, `single_c`): each must stay
# without a syntax in the spec, or have exactly the syntax pinned here (one the rule implements more precisely than
# the grammar can say: an integer is a number token whose type flag is integer).
RULE_TYPES = {
    **{name: "" for name in KIND_TYPES},
    **{name: "" for name in NUMERIC_TYPES},
    "integer": "<number-token>",
    "custom-ident": "",
    "dashed-ident": "",
    "custom-property-name": "",
    "extension-name": "",
    "declaration-value": "",
    "any-value": "",
    "whole-value": "",
    "style-feature-name": "",
    "boolean-expr-group": "",
    "function-token": "",
}


def _hand_written(e, x):
    """Fills `PROSE_TYPES` into the type table, and fails the module's compile for every hand-written type the spec
    now defines (a prose type with a syntax of its own, a rule type with a syntax other than the pinned one): its
    hand-written definition is to be removed. Each error is located at the hand-written entry."""
    expr_err_t = e.mb.builtin("types", "expr_err")
    x.append(e.let("hw_errs", e.list_new(expr_err_t)))
    spec_syntax = lambda name: e.call_m(e.v("types"), "get", e.s(name))
    spec_has = lambda name: and_b(
        e,
        e.call_m(e.v("types"), "has", e.s(name)),
        e.not_(e.eq(spec_syntax(name), e.s(""))),
    )

    def err(entry, msg):
        return e.match_of(
            e.eresult_err(str_(e), e.call(e.eval_builtin("expr_loc"), e.stage(e.s(entry))), msg),
            "__x",
            None,
            p("ok", e.mb.panic(e.s("css: an error result held no error"))),
            p("errs", e.foreach(e.v("__x"), "__e", push(e, e.v("hw_errs"), e.v("__e")))),
        )

    for name, syntax in PROSE_TYPES.items():
        x.append(
            e.if_else(
                spec_has(name),
                err(
                    syntax,
                    e.cat(
                        e.s("css: the spec now defines <" + name + "> as `"),
                        spec_syntax(name),
                        e.s("`: remove its hand-written grammar (css.py PROSE_TYPES)"),
                    ),
                ),
                e.call_m(e.v("types"), "put", e.tup(e.s(name), e.s(syntax))),
            )
        )
    for name, pinned in RULE_TYPES.items():
        x.append(
            e.if_only(
                and_b(e, spec_has(name), e.not_(e.eq(spec_syntax(name), e.s(pinned)))),
                err(
                    name,
                    e.cat(
                        e.s("css: the spec now defines <" + name + "> as `"),
                        spec_syntax(name),
                        e.s("`: match it by that grammar instead of by rule (css.py RULE_TYPES)"),
                    ),
                ),
            )
        )
    x.append(e.if_only(e.mb.operator_gt(_len(e, e.v("hw_errs")), _i(e, 0)), e.mb.throw_(e.v("hw_errs"))))


# ---- objects ----


def _vmethod(e, x, obj, name, arg_type, body_):
    """A method yielding nothing."""
    x.append(e.method_impl(e.v(obj), name, arg_type, e.option_type_none(), e.stage(body_)))


def _objects(e, x):
    l_ = e.list_type
    def_obj(
        e,
        x,
        "cval",
        "css component value",
        e.rec(
            p("kind", str_(e)),
            p("text", str_(e)),
            p("num", _dbl(e)),
            p("unit", str_(e)),
            p("name", str_(e)),
            p("args", l_(t(e, "cval"))),
        ),
    )
    for f, ft in [("kind", str_), ("text", str_), ("num", _dbl), ("unit", str_), ("name", str_)]:
        accessor(e, x, "cval", f, ft(e))
    accessor(e, x, "cval", "args", l_(t(e, "cval")))
    def_obj(
        e,
        x,
        "decl",
        "css declaration",
        e.rec(
            p("name", str_(e)),
            p("values", l_(t(e, "cval"))),
            p("important", bool_t(e)),
            p("loc", _loc_t(e)),
        ),
    )
    accessor(e, x, "decl", "name", str_(e))
    accessor(e, x, "decl", "values", l_(t(e, "cval")))
    accessor(e, x, "decl", "important", bool_t(e))
    accessor(e, x, "decl", "loc", _loc_t(e))
    def_obj(
        e,
        x,
        "node",
        "css rule node",
        e.rec(
            p("kind", str_(e)),
            p("head", str_(e)),
            p("decls", l_(t(e, "decl"))),
            p("kids", l_(t(e, "node"))),
            p("loc", _opt_t(e, _loc_t(e))),
        ),
    )
    for f in ["kind", "head"]:
        accessor(e, x, "node", f, str_(e))
    accessor(e, x, "node", "decls", l_(t(e, "decl")))
    accessor(e, x, "node", "kids", l_(t(e, "node")))
    accessor(e, x, "node", "loc", _opt_t(e, _loc_t(e)))
    _vmethod(e, x, "node", "add_kid", t(e, "node"), push(e, in_(e, "kids"), e.v("arg")))
    def_obj(e, x, "gtok", "css syntax token", e.rec(p("kind", str_(e)), p("text", str_(e))))
    accessor(e, x, "gtok", "kind", str_(e))
    accessor(e, x, "gtok", "text", str_(e))
    def_obj(
        e,
        x,
        "gnode",
        "css syntax node",
        e.rec(
            p("kind", str_(e)),
            p("name", str_(e)),
            p("min", int_t(e)),
            p("max", int_t(e)),
            p("hash", bool_t(e)),
            p("bang", bool_t(e)),
            p("kids", l_(t(e, "gnode"))),
            p("ranged", bool_t(e)),
            p("lo", _dbl(e)),
            p("hi", _dbl(e)),
        ),
    )
    for f in ["kind", "name"]:
        accessor(e, x, "gnode", f, str_(e))
    for f in ["min", "max"]:
        accessor(e, x, "gnode", f, int_t(e))
    for f in ["hash", "bang", "ranged"]:
        accessor(e, x, "gnode", f, bool_t(e))
    for f in ["lo", "hi"]:
        accessor(e, x, "gnode", f, _dbl(e))
    accessor(e, x, "gnode", "kids", l_(t(e, "gnode")))
    # A parse in progress: the tokens and the position.
    def_obj(e, x, "gp", "css syntax parse", e.rec(p("toks", l_(t(e, "gtok"))), p("pos", int_t(e))))
    accessor(e, x, "gp", "pos", int_t(e))
    method(
        e,
        x,
        "gp",
        "peek",
        e.tup(),
        str_(e),
        e.if_else(
            _lt(e, in_(e, "pos"), _len(e, in_(e, "toks"))),
            _m0(e, _get(e, in_(e, "toks"), in_(e, "pos")), "kind"),
            e.dstr("end"),
        ),
    )
    method(e, x, "gp", "text", e.tup(), str_(e), _m0(e, _get(e, in_(e, "toks"), in_(e, "pos")), "text"))
    _vmethod(e, x, "gp", "adv", e.tup(), e.incr(in_(e, "pos")))
    method(
        e,
        x,
        "gp",
        "next_kind",
        e.tup(),
        str_(e),
        e.if_else(
            _lt(e, _add(e, in_(e, "pos"), _i(e, 1)), _len(e, in_(e, "toks"))),
            _m0(e, _get(e, in_(e, "toks"), _add(e, in_(e, "pos"), _i(e, 1))), "kind"),
            e.dstr("end"),
        ),
    )
    # A match in progress: the syntaxes parsed so far (by table and name) and the types reached without a grammar.
    def_obj(
        e,
        x,
        "mctx",
        "css match",
        e.rec(p("cache", e.map_type(str_(e), t(e, "gnode"))), p("missing", l_(str_(e)))),
    )
    accessor(e, x, "mctx", "cache", e.map_type(str_(e), t(e, "gnode")))
    accessor(e, x, "mctx", "missing", l_(str_(e)))


# ---- text utilities ----


def _text_fns(e, x):
    # codes(s): the bytes of `s` as integers (negative for the bytes of a non-ASCII character)
    _impl_fn(
        e,
        x,
        "codes",
        str_(e),
        e.list_type(int_t(e)),
        e.seq(
            e.let("out", e.list_new(int_t(e))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                push(e, e.v("out"), e.mb.as_(e.v("b"), int_t(e))),
            ),
            e.ret(e.v("out")),
        ),
    )
    # slice({cs, from, to}): the text of the codes `cs[from..to)`
    _impl_fn(
        e,
        x,
        "slice",
        e.rec(p("cs", e.list_type(int_t(e))), p("from", int_t(e)), p("to", int_t(e))),
        str_(e),
        e.seq(
            e.let("bs", e.list_new(e.mb.types_byte())),
            e.let("i", a(e, "from")),
            _while(
                e,
                "sl",
                _lt(e, e.v("i"), a(e, "to")),
                push(e, e.v("bs"), e.call_m(_get(e, a(e, "cs"), e.v("i")), "wrap", e.mb.types_byte())),
                e.incr(e.v("i")),
            ),
            e.ret(_utf8(e, e.v("bs"))),
        ),
    )
    # starts({s, prefix})
    _impl_fn(
        e,
        x,
        "starts",
        e.rec(p("s", str_(e)), p("prefix", str_(e))),
        bool_t(e),
        e.seq(
            e.let("sc", _f(e, "codes", a(e, "s"))),
            e.let("pc", _f(e, "codes", a(e, "prefix"))),
            e.ret(
                and_b(
                    e,
                    e.mb.operator_ge(_len(e, e.v("sc")), _len(e, e.v("pc"))),
                    e.eq(
                        _fr(e, "slice", p("cs", e.v("sc")), p("from", _i(e, 0)), p("to", _len(e, e.v("pc")))),
                        a(e, "prefix"),
                    ),
                )
            ),
        ),
    )
    # finite(n): neither infinite nor NaN
    _impl_fn(
        e,
        x,
        "finite",
        _dbl(e),
        bool_t(e),
        e.seq(e.ret(e.eq(_sub(e, e.v("arg"), e.v("arg")), e.mb.as_(e.n(0), _dbl(e))))),
    )
    # fmt(n): a finite number as CSS writes it (an integral value without a fraction, else the shortest text that
    # reads back, its exponent marked `e`)
    _impl_fn(
        e,
        x,
        "fmt",
        _dbl(e),
        str_(e),
        e.seq(
            e.let("l", e.call_m(e.v("arg"), "trunc", e.mb.types_long())),
            e.ret(
                e.if_else(
                    and_b(
                        e,
                        e.eq(e.call_m(e.v("l"), "to_float", _dbl(e)), e.v("arg")),
                        and_b(
                            e,
                            _lt(e, e.v("arg"), e.mb.as_(e.n(1e15), _dbl(e))),
                            e.mb.operator_gt(e.v("arg"), e.mb.as_(e.n(-1e15), _dbl(e))),
                        ),
                    ),
                    e.to_str(e.v("l")),
                    e.call_m(e.to_str(e.v("arg")), "toLowerCase", e.tup()),
                )
            ),
        ),
    )
    # quoted(s): `s` as a CSS string (double quotes; `"`, `\\` and line breaks escaped)
    _impl_fn(
        e,
        x,
        "quoted",
        str_(e),
        str_(e),
        e.seq(
            e.let("bs", e.list_new(e.mb.types_byte())),
            e.let("q", e.mb.as_(_ch(e, '"'), e.mb.types_byte())),
            push(e, e.v("bs"), e.v("q")),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let("n", e.mb.as_(e.v("b"), int_t(e))),
                    e.if_else(
                        or_b(e, _is(e, e.v("n"), '"'), _is(e, e.v("n"), "\\")),
                        e.seq(
                            push(e, e.v("bs"), e.mb.as_(_ch(e, "\\"), e.mb.types_byte())),
                            push(e, e.v("bs"), e.v("b")),
                        ),
                        e.if_else(
                            or_b(e, _is(e, e.v("n"), "\n"), _is(e, e.v("n"), "\r")),
                            e.foreach(
                                e.call(e.mb.eval_str_utf8(), e.s("\\a ")),
                                "eb",
                                push(e, e.v("bs"), e.v("eb")),
                            ),
                            push(e, e.v("bs"), e.v("b")),
                        ),
                    ),
                ),
            ),
            push(e, e.v("bs"), e.v("q")),
            e.ret(_utf8(e, e.v("bs"))),
        ),
    )

    # ident_ok(s): `s` is a CSS identifier: a name start (a letter, `_`, a non-ASCII character), or `-` followed by
    # one or by `-`, then name characters (those, digits, `-`)
    def name_start(c):
        return _any(e, _rng(e, c, "a", "z"), _rng(e, c, "A", "Z"), _is(e, c, "_"), _lt(e, c, e.n(0)))

    def name_char(c):
        return _any(e, name_start(c), _rng(e, c, "0", "9"), _is(e, c, "-"))

    _impl_fn(
        e,
        x,
        "ident_ok",
        str_(e),
        bool_t(e),
        body(
            e,
            e.let("cs", _f(e, "codes", e.v("arg"))),
            e.let("n", _len(e, e.v("cs"))),
            e.if_only(e.eq(e.v("n"), e.n(0)), ret_m(e, dfalse(e))),
            e.let("c0", _get(e, e.v("cs"), _i(e, 0))),
            e.let("start", _i(e, 1)),
            e.if_else(
                _is(e, e.v("c0"), "-"),
                e.seq(
                    e.if_only(e.eq(e.v("n"), e.n(1)), ret_m(e, dfalse(e))),
                    e.let("c1", _get(e, e.v("cs"), _i(e, 1))),
                    e.if_only(
                        e.not_(or_b(e, name_start(e.v("c1")), _is(e, e.v("c1"), "-"))),
                        ret_m(e, dfalse(e)),
                    ),
                    e.mb.set(e.v("start"), _i(e, 2)),
                ),
                e.if_only(e.not_(name_start(e.v("c0"))), ret_m(e, dfalse(e))),
            ),
            e.let("i", e.v("start")),
            _while(
                e,
                "ic",
                _lt(e, e.v("i"), e.v("n")),
                e.if_only(e.not_(name_char(_get(e, e.v("cs"), e.v("i")))), ret_m(e, dfalse(e))),
                e.incr(e.v("i")),
            ),
            e.ret(dtrue(e)),
        ),
    )

    # urange_ok(s)
    def hexd(c):
        return _any(e, _rng(e, c, "0", "9"), _rng(e, c, "a", "f"), _rng(e, c, "A", "F"))

    _impl_fn(
        e,
        x,
        "urange_ok",
        str_(e),
        bool_t(e),
        body(
            e,
            e.let("cs", _f(e, "codes", e.v("arg"))),
            e.let("n", _len(e, e.v("cs"))),
            e.if_only(_lt(e, e.v("n"), _i(e, 3)), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(
                    and_b(
                        e,
                        or_b(e, _is(e, _get(e, e.v("cs"), _i(e, 0)), "U"), _is(e, _get(e, e.v("cs"), _i(e, 0)), "u")),
                        _is(e, _get(e, e.v("cs"), _i(e, 1)), "+"),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            # the first part: digits, then `?`s
            e.let("i", _i(e, 2)),
            e.let("digits", _i(e, 0)),
            e.let("qs", _i(e, 0)),
            _while(
                e,
                "u1",
                and_b(
                    e,
                    _lt(e, e.v("i"), e.v("n")),
                    and_b(e, e.eq(e.v("qs"), _i(e, 0)), hexd(_get(e, e.v("cs"), e.v("i")))),
                ),
                e.incr(e.v("digits")),
                e.incr(e.v("i")),
            ),
            _while(
                e,
                "u2",
                and_b(e, _lt(e, e.v("i"), e.v("n")), _is(e, _get(e, e.v("cs"), e.v("i")), "?")),
                e.incr(e.v("qs")),
                e.incr(e.v("i")),
            ),
            e.let("first", _add(e, e.v("digits"), e.v("qs"))),
            e.if_only(
                or_b(e, e.eq(e.v("first"), _i(e, 0)), e.mb.operator_gt(e.v("first"), _i(e, 6))),
                ret_m(e, dfalse(e)),
            ),
            e.if_only(e.eq(e.v("i"), e.v("n")), ret_m(e, dtrue(e))),
            # a range end: only after a first part without `?`s
            e.if_only(
                or_b(e, e.mb.operator_gt(e.v("qs"), _i(e, 0)), e.not_(_is(e, _get(e, e.v("cs"), e.v("i")), "-"))),
                ret_m(e, dfalse(e)),
            ),
            e.incr(e.v("i")),
            e.let("second", _i(e, 0)),
            _while(
                e,
                "u3",
                and_b(e, _lt(e, e.v("i"), e.v("n")), hexd(_get(e, e.v("cs"), e.v("i")))),
                e.incr(e.v("second")),
                e.incr(e.v("i")),
            ),
            e.ret(
                _all(
                    e,
                    e.eq(e.v("i"), e.v("n")),
                    e.mb.operator_gt(e.v("second"), _i(e, 0)),
                    e.mb.operator_le(e.v("second"), _i(e, 6)),
                )
            ),
        ),
    )
    # replace({s, part, with}): `s` with every `part` replaced by `with`
    _impl_fn(
        e,
        x,
        "replace",
        e.rec(p("s", str_(e)), p("part", str_(e)), p("with", str_(e))),
        str_(e),
        e.seq(
            e.let("sc", _f(e, "codes", a(e, "s"))),
            e.let("pn", _len(e, _f(e, "codes", a(e, "part")))),
            e.let("out", e.str_list()),
            e.let("i", _i(e, 0)),
            e.let("from", _i(e, 0)),
            _while(
                e,
                "rp",
                e.mb.operator_le(_add(e, e.v("i"), e.v("pn")), _len(e, e.v("sc"))),
                e.if_else(
                    e.eq(
                        _fr(e, "slice", p("cs", e.v("sc")), p("from", e.v("i")), p("to", _add(e, e.v("i"), e.v("pn")))),
                        a(e, "part"),
                    ),
                    e.seq(
                        push(
                            e,
                            e.v("out"),
                            _fr(e, "slice", p("cs", e.v("sc")), p("from", e.v("from")), p("to", e.v("i"))),
                        ),
                        push(e, e.v("out"), a(e, "with")),
                        e.mb.set(e.v("i"), _add(e, e.v("i"), e.v("pn"))),
                        e.mb.set(e.v("from"), e.v("i")),
                    ),
                    e.incr(e.v("i")),
                ),
            ),
            push(
                e, e.v("out"), _fr(e, "slice", p("cs", e.v("sc")), p("from", e.v("from")), p("to", _len(e, e.v("sc"))))
            ),
            e.ret(e.join(e.v("out"), "")),
        ),
    )
    # join(values): components separated by spaces, a `,` delimiter written after the component before it
    _impl_fn(
        e,
        x,
        "join",
        e.list_type(t(e, "cval")),
        str_(e),
        e.seq(
            e.let("parts", e.str_list()),
            e.foreach(
                e.v("arg"),
                "c",
                e.seq(
                    e.let("tx", _m0(e, e.v("c"), "text")),
                    e.if_else(
                        and_b(
                            e,
                            e.eq(_m0(e, e.v("c"), "kind"), e.s("delim")),
                            and_b(
                                e,
                                e.eq(_m0(e, e.v("c"), "name"), e.s(",")),
                                e.mb.operator_gt(_len(e, e.v("parts")), _i(e, 0)),
                            ),
                        ),
                        e.seq(
                            e.let("last", _sub(e, _len(e, e.v("parts")), _i(e, 1))),
                            e.call_m(
                                e.v("parts"),
                                "set",
                                e.tup(e.v("last"), e.cat(_get(e, e.v("parts"), e.v("last")), e.s(","))),
                            ),
                        ),
                        push(e, e.v("parts"), e.v("tx")),
                    ),
                ),
            ),
            e.ret(e.join(e.v("parts"), " ")),
        ),
    )


# ---- component values ----


def _cval(e, kind, text, num=None, unit=None, name=None, args=None):
    return mk(
        e,
        "cval",
        p("kind", kind),
        p("text", text),
        p("num", e.mb.as_(e.n(0), _dbl(e)) if num is None else num),
        p("unit", e.dstr("") if unit is None else unit),
        p("name", e.dstr("") if name is None else name),
        p("args", e.list_new(lt(e, "cval")) if args is None else args),
    )


def _value_fns(e, x):
    loc_f = p("loc", _loc_t(e))
    finite_check = e.if_only(
        e.not_(_f(e, "finite", a(e, "n"))),
        _fail(e, a(e, "loc"), e.s("css: a CSS number must be finite")),
    )
    # mk_num({n, int, loc}): a number (an integer when `int`)
    _impl_fn(
        e,
        x,
        "mk_num",
        e.rec(p("n", _dbl(e)), p("int", bool_t(e)), loc_f),
        t(e, "cval"),
        e.seq(
            finite_check,
            e.ret(
                _cval(
                    e,
                    e.if_else(a(e, "int"), e.dstr("integer"), e.dstr("number")),
                    _f(e, "fmt", a(e, "n")),
                    num=a(e, "n"),
                )
            ),
        ),
    )
    # mk_dim({n, unit, loc}): a dimension, a percentage for the unit `%`
    _impl_fn(
        e,
        x,
        "mk_dim",
        e.rec(p("n", _dbl(e)), p("unit", str_(e)), loc_f),
        t(e, "cval"),
        e.seq(
            finite_check,
            e.ret(
                _cval(
                    e,
                    e.if_else(e.eq(a(e, "unit"), e.s("%")), e.dstr("percentage"), e.dstr("dimension")),
                    e.cat(_f(e, "fmt", a(e, "n")), a(e, "unit")),
                    num=a(e, "n"),
                    unit=a(e, "unit"),
                )
            ),
        ),
    )
    # mk_text({cat, s, loc}): a component of a text category (ident, str, url, hex, delim) from its text
    _impl_fn(
        e,
        x,
        "mk_text",
        e.rec(p("cat", str_(e)), p("s", str_(e)), loc_f),
        t(e, "cval"),
        body(
            e,
            e.let("s", a(e, "s")),
            e.if_only(
                e.eq(a(e, "cat"), e.s("ident")),
                e.seq(
                    e.if_only(
                        e.not_(_f(e, "ident_ok", e.v("s"))),
                        _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS identifier: "), e.v("s"))),
                    ),
                    ret_m(e, _cval(e, e.dstr("ident"), e.v("s"), name=e.v("s"))),
                ),
            ),
            e.if_only(
                e.eq(a(e, "cat"), e.s("str")),
                ret_m(e, _cval(e, e.dstr("string"), _f(e, "quoted", e.v("s")), name=e.v("s"))),
            ),
            # a URL is the function `url(<string>)`, matched by the spec's `<url>` (`<url()> | <src()>`)
            e.if_only(
                e.eq(a(e, "cat"), e.s("url")),
                ret_m(
                    e,
                    _cval(
                        e,
                        e.dstr("function"),
                        e.cat(e.s("url("), _f(e, "quoted", e.v("s")), e.s(")")),
                        name=e.dstr("url"),
                        args=e.list_new(
                            lt(e, "cval"),
                            _cval(e, e.dstr("string"), _f(e, "quoted", e.v("s")), name=e.v("s")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.eq(a(e, "cat"), e.s("hex")),
                e.seq(
                    e.let("cs", _f(e, "codes", e.v("s"))),
                    e.let("n", _len(e, e.v("cs"))),
                    e.let(
                        "ok",
                        and_b(
                            e,
                            _any(e, *[e.eq(e.v("n"), e.n(k)) for k in (4, 5, 7, 9)]),
                            _is(e, _get(e, e.v("cs"), _i(e, 0)), "#"),
                        ),
                    ),
                    e.let("i", _i(e, 1)),
                    _while(
                        e,
                        "hx",
                        and_b(e, e.v("ok"), _lt(e, e.v("i"), e.v("n"))),
                        e.let("c", _get(e, e.v("cs"), e.v("i"))),
                        e.if_only(
                            e.not_(
                                _any(
                                    e,
                                    _rng(e, e.v("c"), "0", "9"),
                                    _rng(e, e.v("c"), "a", "f"),
                                    _rng(e, e.v("c"), "A", "F"),
                                )
                            ),
                            e.mb.set(e.v("ok"), dfalse(e)),
                        ),
                        e.incr(e.v("i")),
                    ),
                    e.if_only(
                        e.not_(e.v("ok")),
                        _fail(
                            e,
                            a(e, "loc"),
                            e.cat(e.s("css: not a hex color (#rgb, #rgba, #rrggbb, #rrggbbaa): "), e.v("s")),
                        ),
                    ),
                    ret_m(e, _cval(e, e.dstr("hex"), e.v("s"), name=e.v("s"))),
                ),
            ),
            # an ID (`#name`) or an at-keyword (`@name`): the sign, then an identifier
            *[
                e.if_only(
                    e.eq(a(e, "cat"), e.s(cat)),
                    e.seq(
                        e.let("cs", _f(e, "codes", e.v("s"))),
                        e.if_only(
                            e.not_(
                                and_b(
                                    e,
                                    and_b(
                                        e,
                                        e.mb.operator_gt(_len(e, e.v("cs")), _i(e, 1)),
                                        _is(e, _get(e, e.v("cs"), _i(e, 0)), sign),
                                    ),
                                    _f(
                                        e,
                                        "ident_ok",
                                        _fr(
                                            e,
                                            "slice",
                                            p("cs", e.v("cs")),
                                            p("from", _i(e, 1)),
                                            p("to", _len(e, e.v("cs"))),
                                        ),
                                    ),
                                )
                            ),
                            _fail(e, a(e, "loc"), e.cat(e.s("css: not " + what + ": "), e.v("s"))),
                        ),
                        ret_m(e, _cval(e, e.dstr(kind), e.v("s"), name=e.v("s"))),
                    ),
                )
                for cat, sign, kind, what in [
                    ("id", "#", "hash", "an ID (#name)"),
                    ("at_keyword", "@", "at-keyword", "an at-keyword (@name)"),
                ]
            ],
            # a unicode range: `U+` then 1-6 hex digits, trailing `?`s standing for any digit, or a second
            # 1-6 digits after a `-`
            e.if_only(
                e.eq(a(e, "cat"), e.s("urange")),
                e.seq(
                    e.if_only(
                        e.not_(_f(e, "urange_ok", e.v("s"))),
                        _fail(e, a(e, "loc"), e.cat(e.s("css: not a unicode range (U+0-7F, U+4??): "), e.v("s"))),
                    ),
                    ret_m(e, _cval(e, e.dstr("urange"), e.v("s"), name=e.v("s"))),
                ),
            ),
            # a delimiter
            e.if_only(
                e.not_(_str_eq_any(e, e.v("s"), DELIMS)),
                _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS delimiter: "), e.v("s"))),
            ),
            e.ret(_cval(e, e.dstr("delim"), e.v("s"), name=e.v("s"))),
        ),
    )
    # fn_loc({name, args, loc}): the function value `name(args)`
    _impl_fn(
        e,
        x,
        "fn_loc",
        e.rec(p("name", str_(e)), p("args", e.list_type(t(e, "cval"))), loc_f),
        t(e, "cval"),
        e.seq(
            e.if_only(
                e.not_(_f(e, "ident_ok", a(e, "name"))),
                _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS function name: "), a(e, "name"))),
            ),
            e.ret(
                _cval(
                    e,
                    e.dstr("function"),
                    e.cat(a(e, "name"), e.s("("), _f(e, "join", a(e, "args")), e.s(")")),
                    name=a(e, "name"),
                    args=a(e, "args"),
                )
            ),
        ),
    )
    # parens(args): the block `(args)`
    _impl_fn(
        e,
        x,
        "parens",
        e.list_type(t(e, "cval")),
        t(e, "cval"),
        e.seq(
            e.ret(
                _cval(
                    e,
                    e.dstr("block"),
                    e.cat(e.s("("), _f(e, "join", e.v("arg")), e.s(")")),
                    args=e.v("arg"),
                )
            )
        ),
    )


# ---- the value definition syntax: lexing and parsing ----


def _gtok(e, kind, text):
    return mk(e, "gtok", p("kind", kind), p("text", text))


def _syntax_fns(e, x):
    cs = e.v("cs")
    c_at = lambda i: _get(e, cs, i)
    ln = _len(e, cs)

    def word_char(c):
        return _any(e, _rng(e, c, "a", "z"), _rng(e, c, "A", "Z"), _rng(e, c, "0", "9"), _is(e, c, "-"), _is(e, c, "_"))

    def tok(kind, text):
        return push(e, e.v("out"), _gtok(e, e.dstr(kind), text))

    def text_to(end):
        return _fr(e, "slice", p("cs", cs), p("from", e.v("i")), p("to", end))

    # glex(s): the tokens of a syntax text: `<...>` references (kind `ref`, the text inside the brackets, nested
    # brackets kept), `word(` (kind `func`, the name), words (`word`: keywords, numbers with units), `'x'` quoted
    # literals and other single characters (`sym`: delimiters), and the combinators `||`, `&&` (`sym`)
    _impl_fn(
        e,
        x,
        "glex",
        str_(e),
        e.list_type(t(e, "gtok")),
        e.seq(
            e.let("cs", _f(e, "codes", e.v("arg"))),
            e.let("out", e.list_new(lt(e, "gtok"))),
            e.let("i", _i(e, 0)),
            _while(
                e,
                "lx",
                _lt(e, e.v("i"), ln),
                e.let("c", c_at(e.v("i"))),
                e.if_else(
                    _any(e, _is(e, e.v("c"), " "), _is(e, e.v("c"), "\n"), _is(e, e.v("c"), "\t")),
                    e.incr(e.v("i")),
                    e.if_else(
                        _is(e, e.v("c"), "<"),
                        e.seq(
                            e.let("dep", _i(e, 1)),
                            e.let("j", _add(e, e.v("i"), _i(e, 1))),
                            _while(
                                e,
                                "lr",
                                and_b(e, _lt(e, e.v("j"), ln), e.mb.operator_gt(e.v("dep"), _i(e, 0))),
                                e.if_only(_is(e, c_at(e.v("j")), "<"), e.incr(e.v("dep"))),
                                e.if_only(
                                    _is(e, c_at(e.v("j")), ">"),
                                    e.mb.set(e.v("dep"), _sub(e, e.v("dep"), _i(e, 1))),
                                ),
                                e.incr(e.v("j")),
                            ),
                            tok(
                                "ref",
                                _fr(
                                    e,
                                    "slice",
                                    p("cs", cs),
                                    p("from", _add(e, e.v("i"), _i(e, 1))),
                                    p("to", _sub(e, e.v("j"), _i(e, 1))),
                                ),
                            ),
                            e.mb.set(e.v("i"), e.v("j")),
                        ),
                        e.if_else(
                            _is(e, e.v("c"), "'"),
                            e.seq(
                                e.let("j", _add(e, e.v("i"), _i(e, 1))),
                                _while(
                                    e,
                                    "lq",
                                    and_b(e, _lt(e, e.v("j"), ln), e.not_(_is(e, c_at(e.v("j")), "'"))),
                                    e.incr(e.v("j")),
                                ),
                                tok(
                                    "sym",
                                    _fr(
                                        e,
                                        "slice",
                                        p("cs", cs),
                                        p("from", _add(e, e.v("i"), _i(e, 1))),
                                        p("to", e.v("j")),
                                    ),
                                ),
                                e.mb.set(e.v("i"), _add(e, e.v("j"), _i(e, 1))),
                            ),
                            e.if_else(
                                _any(
                                    e,
                                    word_char(e.v("c")),
                                    _is(e, e.v("c"), "@"),
                                    _is(e, e.v("c"), "."),
                                    e.mb.operator_lt(e.v("c"), e.n(0)),
                                ),
                                e.seq(
                                    e.let("j", _add(e, e.v("i"), _i(e, 1))),
                                    _while(
                                        e,
                                        "lw",
                                        and_b(
                                            e,
                                            _lt(e, e.v("j"), ln),
                                            _any(
                                                e,
                                                word_char(c_at(e.v("j"))),
                                                _is(e, c_at(e.v("j")), "."),
                                                _lt(e, c_at(e.v("j")), e.n(0)),
                                            ),
                                        ),
                                        e.incr(e.v("j")),
                                    ),
                                    e.if_else(
                                        and_b(e, _lt(e, e.v("j"), ln), _is(e, c_at(e.v("j")), "(")),
                                        e.seq(
                                            tok("func", text_to(e.v("j"))),
                                            e.mb.set(e.v("i"), _add(e, e.v("j"), _i(e, 1))),
                                        ),
                                        e.seq(tok("word", text_to(e.v("j"))), e.mb.set(e.v("i"), e.v("j"))),
                                    ),
                                ),
                                e.if_else(
                                    and_b(
                                        e,
                                        _lt(e, _add(e, e.v("i"), _i(e, 1)), ln),
                                        or_b(
                                            e,
                                            and_b(
                                                e, _is(e, e.v("c"), "|"), _is(e, c_at(_add(e, e.v("i"), _i(e, 1))), "|")
                                            ),
                                            and_b(
                                                e, _is(e, e.v("c"), "&"), _is(e, c_at(_add(e, e.v("i"), _i(e, 1))), "&")
                                            ),
                                        ),
                                    ),
                                    e.seq(
                                        tok("sym", text_to(_add(e, e.v("i"), _i(e, 2)))),
                                        e.mb.set(e.v("i"), _add(e, e.v("i"), _i(e, 2))),
                                    ),
                                    e.seq(
                                        tok("sym", text_to(_add(e, e.v("i"), _i(e, 1)))),
                                        e.incr(e.v("i")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )

    def gnode(kind, name, kids, min_=1, max_=1, ranged=None):
        lo, hi, rg = (e.mb.as_(e.n(0), _dbl(e)), e.mb.as_(e.n(0), _dbl(e)), dfalse(e)) if ranged is None else ranged
        return mk(
            e,
            "gnode",
            p("kind", kind),
            p("name", name),
            p("min", _i(e, min_) if isinstance(min_, int) else min_),
            p("max", _i(e, max_) if isinstance(max_, int) else max_),
            p("hash", dfalse(e)),
            p("bang", dfalse(e)),
            p("kids", kids),
            p("ranged", rg),
            p("lo", lo),
            p("hi", hi),
        )

    def gnode_with(g, **over):
        fields = {}
        for f in ["kind", "name", "min", "max", "hash", "bang", "kids", "ranged", "lo", "hi"]:
            fields[f] = over[f] if f in over else _m0(e, g, f)
        return mk(e, "gnode", *[p(f, v) for f, v in fields.items()])

    gp = e.v("arg")
    peek = _m0(e, gp, "peek")
    text = _m0(e, gp, "text")
    adv = _m0(e, gp, "adv")
    gnodes = lambda *xs: e.list_new(lt(e, "gnode"), *xs)

    def at_sym(s):
        return and_b(e, e.eq(peek, e.s("sym")), e.eq(text, e.s(s)))

    # The combinator levels, loosest first: `|`, `||`, `&&`, juxtaposition. A level of one operand is the operand.
    for name, op, kind, next_ in [
        ("gp_one", "|", "one", "gp_any"),
        ("gp_any", "||", "any", "gp_all"),
        ("gp_all", "&&", "all", "gp_seq"),
    ]:
        _impl_fn(
            e,
            x,
            name,
            t(e, "gp"),
            t(e, "gnode"),
            e.seq(
                e.let("kids", gnodes(_f(e, next_, gp))),
                _while(e, "lv", at_sym(op), adv, push(e, e.v("kids"), _f(e, next_, gp))),
                e.ret(
                    e.if_else(
                        e.eq(_len(e, e.v("kids")), _i(e, 1)),
                        _get(e, e.v("kids"), _i(e, 0)),
                        gnode(e.dstr(kind), e.dstr(""), e.v("kids")),
                    )
                ),
            ),
        )
    # A term starts at anything but a closing bracket, a combinator or the end.
    term_starts = e.not_(
        _any(
            e,
            e.eq(peek, e.s("end")),
            at_sym("]"),
            at_sym(")"),
            at_sym("}"),
            at_sym("|"),
            at_sym("||"),
            at_sym("&&"),
        )
    )
    _impl_fn(
        e,
        x,
        "gp_seq",
        t(e, "gp"),
        t(e, "gnode"),
        e.seq(
            e.let("kids", gnodes()),
            _while(e, "ls", term_starts, push(e, e.v("kids"), _f(e, "gp_term", gp))),
            e.ret(
                e.if_else(
                    e.eq(_len(e, e.v("kids")), _i(e, 1)),
                    _get(e, e.v("kids"), _i(e, 0)),
                    gnode(e.dstr("seq"), e.dstr(""), e.v("kids")),
                )
            ),
        ),
    )
    # gp_int(gp): a non-negative integer word, or -1 for none (an open bound)
    _impl_fn(
        e,
        x,
        "gp_int",
        t(e, "gp"),
        int_t(e),
        body(
            e,
            e.if_only(e.not_(e.eq(peek, e.s("word"))), ret_m(e, _i(e, -1))),
            e.let("cs", _f(e, "codes", text)),
            e.let("v", _i(e, 0)),
            e.foreach(
                e.v("cs"),
                "c",
                e.mb.set(e.v("v"), _add(e, e.mb.operator_mul(e.v("v"), _i(e, 10)), _sub(e, e.v("c"), _ch(e, "0")))),
            ),
            adv,
            e.ret(e.v("v")),
        ),
    )

    # A multiplier wraps a node that has one already (`<x>#?`): the outer one applies to the inner repetition.
    def rewrap(mn, mx):
        return e.call_m(
            e.v("gc"),
            "set",
            e.tup(
                _i(e, 0),
                e.if_else(
                    and_b(
                        e,
                        e.eq(_m0(e, _get(e, e.v("gc"), _i(e, 0)), "min"), _i(e, 1)),
                        and_b(
                            e,
                            e.eq(_m0(e, _get(e, e.v("gc"), _i(e, 0)), "max"), _i(e, 1)),
                            e.not_(_m0(e, _get(e, e.v("gc"), _i(e, 0)), "hash")),
                        ),
                    ),
                    gnode_with(_get(e, e.v("gc"), _i(e, 0)), min=mn, max=mx),
                    gnode(e.dstr("seq"), e.dstr(""), gnodes(_get(e, e.v("gc"), _i(e, 0))), mn, mx),
                ),
            ),
        )

    # `{` opens a multiplier's bounds when a number follows; otherwise it is a block
    bounds_next = and_b(e, at_sym("{"), e.eq(_m0(e, gp, "next_kind"), e.s("word")))
    _impl_fn(
        e,
        x,
        "gp_term",
        t(e, "gp"),
        t(e, "gnode"),
        e.seq(
            e.let("gc", e.list_new(lt(e, "gnode"), _f(e, "gp_atom", gp))),
            _while(
                e,
                "lm",
                _any(e, at_sym("?"), at_sym("*"), at_sym("+"), at_sym("#"), at_sym("!"), bounds_next),
                e.let("m", text),
                adv,
                e.if_only(e.eq(e.v("m"), e.s("?")), rewrap(_i(e, 0), _i(e, 1))),
                e.if_only(e.eq(e.v("m"), e.s("*")), rewrap(_i(e, 0), _i(e, -1))),
                e.if_only(e.eq(e.v("m"), e.s("+")), rewrap(_i(e, 1), _i(e, -1))),
                e.if_only(
                    e.eq(e.v("m"), e.s("!")),
                    e.call_m(
                        e.v("gc"), "set", e.tup(_i(e, 0), gnode_with(_get(e, e.v("gc"), _i(e, 0)), bang=dtrue(e)))
                    ),
                ),
                e.if_only(
                    e.eq(e.v("m"), e.s("#")),
                    e.seq(
                        rewrap(_i(e, 1), _i(e, -1)),
                        e.call_m(
                            e.v("gc"), "set", e.tup(_i(e, 0), gnode_with(_get(e, e.v("gc"), _i(e, 0)), hash=dtrue(e)))
                        ),
                        # `#{a,b}`: the comma list's bounds
                        e.if_only(
                            bounds_next,
                            e.seq(
                                adv,
                                e.let("mn", _f(e, "gp_int", gp)),
                                e.let("mx", e.v("mn")),
                                e.if_only(at_sym(","), e.seq(adv, e.mb.set(e.v("mx"), _f(e, "gp_int", gp)))),
                                adv,
                                e.call_m(
                                    e.v("gc"),
                                    "set",
                                    e.tup(
                                        _i(e, 0), gnode_with(_get(e, e.v("gc"), _i(e, 0)), min=e.v("mn"), max=e.v("mx"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.v("m"), e.s("{")),
                    e.seq(
                        e.let("mn", _f(e, "gp_int", gp)),
                        e.let("mx", e.v("mn")),
                        e.if_only(at_sym(","), e.seq(adv, e.mb.set(e.v("mx"), _f(e, "gp_int", gp)))),
                        adv,
                        rewrap(e.v("mn"), e.v("mx")),
                    ),
                ),
            ),
            e.ret(_get(e, e.v("gc"), _i(e, 0))),
        ),
    )

    # A group closed by `close`: its node (the empty sequence when nothing is inside).
    def group(close):
        return [
            e.let("inner", e.if_else(at_sym(close), gnode(e.dstr("seq"), e.dstr(""), gnodes()), _f(e, "gp_one", gp))),
            adv,
        ]

    _impl_fn(
        e,
        x,
        "gp_atom",
        t(e, "gp"),
        t(e, "gnode"),
        body(
            e,
            e.let("k", peek),
            e.let("tx", text),
            adv,
            e.if_only(
                and_b(e, e.eq(e.v("k"), e.s("sym")), e.eq(e.v("tx"), e.s("["))),
                e.seq(*group("]"), ret_m(e, e.v("inner"))),
            ),
            e.if_only(
                and_b(e, e.eq(e.v("k"), e.s("sym")), e.eq(e.v("tx"), e.s("("))),
                e.seq(*group(")"), ret_m(e, gnode(e.dstr("parens"), e.dstr(""), gnodes(e.v("inner"))))),
            ),
            e.if_only(
                and_b(e, e.eq(e.v("k"), e.s("sym")), e.eq(e.v("tx"), e.s("{"))),
                e.seq(*group("}"), ret_m(e, gnode(e.dstr("curly"), e.dstr(""), gnodes(e.v("inner"))))),
            ),
            e.if_only(
                e.eq(e.v("k"), e.s("func")),
                e.seq(
                    *group(")"),
                    ret_m(e, gnode(e.dstr("func"), e.call_m(e.v("tx"), "toLowerCase", e.tup()), gnodes(e.v("inner")))),
                ),
            ),
            # `<function-token> ... )`: any function whose arguments match what is inside
            e.if_only(
                and_b(e, e.eq(e.v("k"), e.s("ref")), e.eq(e.v("tx"), e.s("function-token"))),
                e.seq(*group(")"), ret_m(e, gnode(e.dstr("anyfunc"), e.dstr(""), gnodes(e.v("inner"))))),
            ),
            e.if_only(e.eq(e.v("k"), e.s("ref")), ret_m(e, _f(e, "gref", e.v("tx")))),
            e.if_only(
                e.eq(e.v("k"), e.s("word")),
                e.seq(
                    e.let("wc", _get(e, _f(e, "codes", e.v("tx")), _i(e, 0))),
                    ret_m(
                        e,
                        e.if_else(
                            or_b(e, _rng(e, e.v("wc"), "0", "9"), _is(e, e.v("wc"), "-")),
                            gnode(e.dstr("lit"), e.call_m(e.v("tx"), "toLowerCase", e.tup()), gnodes()),
                            gnode(e.dstr("kw"), e.call_m(e.v("tx"), "toLowerCase", e.tup()), gnodes()),
                        ),
                    ),
                ),
            ),
            e.ret(gnode(e.dstr("delim"), e.v("tx"), gnodes())),
        ),
    )
    # num_of(s): the number a range bound's text starts with (`0`, `-90deg`, `∞`, `-∞`, `1.5`)
    _impl_fn(
        e,
        x,
        "num_of",
        str_(e),
        _dbl(e),
        body(
            e,
            e.let("cs", _f(e, "codes", e.v("arg"))),
            e.let("neg", dfalse(e)),
            e.let("i", _i(e, 0)),
            e.if_only(
                and_b(e, _lt(e, _i(e, 0), _len(e, e.v("cs"))), _is(e, _get(e, e.v("cs"), _i(e, 0)), "-")),
                e.seq(e.mb.set(e.v("neg"), dtrue(e)), e.incr(e.v("i"))),
            ),
            e.let("v", e.mb.as_(e.n(0), _dbl(e))),
            e.if_else(
                and_b(e, _lt(e, e.v("i"), _len(e, e.v("cs"))), _lt(e, _get(e, e.v("cs"), e.v("i")), e.n(0))),
                # the one non-ASCII bound is `∞`
                e.mb.set(e.v("v"), e.mb.operator_div(e.mb.as_(e.n(1), _dbl(e)), e.mb.as_(e.n(0), _dbl(e)))),
                e.seq(
                    e.let("scale", e.mb.as_(e.n(0), _dbl(e))),
                    _while(
                        e,
                        "nd",
                        and_b(
                            e,
                            _lt(e, e.v("i"), _len(e, e.v("cs"))),
                            or_b(
                                e,
                                _rng(e, _get(e, e.v("cs"), e.v("i")), "0", "9"),
                                _is(e, _get(e, e.v("cs"), e.v("i")), "."),
                            ),
                        ),
                        e.let("c", _get(e, e.v("cs"), e.v("i"))),
                        e.if_else(
                            _is(e, e.v("c"), "."),
                            e.mb.set(e.v("scale"), e.mb.as_(e.n(1), _dbl(e))),
                            e.seq(
                                e.let("dg", e.call_m(_sub(e, e.v("c"), _ch(e, "0")), "to_float", _dbl(e))),
                                e.if_else(
                                    e.eq(e.v("scale"), e.mb.as_(e.n(0), _dbl(e))),
                                    e.mb.set(
                                        e.v("v"),
                                        _add(e, e.mb.operator_mul(e.v("v"), e.mb.as_(e.n(10), _dbl(e))), e.v("dg")),
                                    ),
                                    e.seq(
                                        e.mb.set(
                                            e.v("scale"), e.mb.operator_div(e.v("scale"), e.mb.as_(e.n(10), _dbl(e)))
                                        ),
                                        e.mb.set(
                                            e.v("v"), _add(e, e.v("v"), e.mb.operator_mul(e.v("dg"), e.v("scale")))
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.v("i")),
                    ),
                ),
            ),
            e.ret(e.if_else(e.v("neg"), e.mb.operator_neg(e.v("v")), e.v("v"))),
        ),
    )
    # gref(text): the node of a reference's text: `'name'` a property, `name()` a function, `name [lo,hi]` a
    # ranged type, `name` a type
    _impl_fn(
        e,
        x,
        "gref",
        str_(e),
        t(e, "gnode"),
        body(
            e,
            e.let("cs", _f(e, "codes", e.v("arg"))),
            e.let("n", _len(e, e.v("cs"))),
            e.if_only(
                _is(e, _get(e, e.v("cs"), _i(e, 0)), "'"),
                ret_m(
                    e,
                    gnode(
                        e.dstr("prop"),
                        _fr(e, "slice", p("cs", e.v("cs")), p("from", _i(e, 1)), p("to", _sub(e, e.v("n"), _i(e, 1)))),
                        gnodes(),
                    ),
                ),
            ),
            e.if_only(
                and_b(
                    e,
                    e.mb.operator_gt(e.v("n"), _i(e, 2)),
                    _is(e, _get(e, e.v("cs"), _sub(e, e.v("n"), _i(e, 1))), ")"),
                ),
                ret_m(e, gnode(e.dstr("fnref"), e.v("arg"), gnodes())),
            ),
            # a range: the name, then ` [lo,hi]`
            e.let("sp", _i(e, 0)),
            _while(
                e,
                "rs",
                and_b(e, _lt(e, e.v("sp"), e.v("n")), e.not_(_is(e, _get(e, e.v("cs"), e.v("sp")), " "))),
                e.incr(e.v("sp")),
            ),
            e.if_only(e.eq(e.v("sp"), e.v("n")), ret_m(e, gnode(e.dstr("type"), e.v("arg"), gnodes()))),
            e.let("cm", e.v("sp")),
            _while(
                e,
                "rc",
                and_b(e, _lt(e, e.v("cm"), e.v("n")), e.not_(_is(e, _get(e, e.v("cs"), e.v("cm")), ","))),
                e.incr(e.v("cm")),
            ),
            e.let("ob", _add(e, e.v("sp"), _i(e, 1))),
            e.if_only(
                e.not_(and_b(e, _lt(e, e.v("ob"), e.v("n")), _is(e, _get(e, e.v("cs"), e.v("ob")), "["))),
                # a parametrized reference (`boolean-expr[ <if-test> ]` has no space before its bracket; any
                # other text with a space) names a type of that whole text
                ret_m(e, gnode(e.dstr("type"), e.v("arg"), gnodes())),
            ),
            e.ret(
                gnode(
                    e.dstr("type"),
                    _fr(e, "slice", p("cs", e.v("cs")), p("from", _i(e, 0)), p("to", e.v("sp"))),
                    gnodes(),
                    ranged=(
                        _f(
                            e,
                            "num_of",
                            _fr(
                                e,
                                "slice",
                                p("cs", e.v("cs")),
                                p("from", _add(e, e.v("ob"), _i(e, 1))),
                                p("to", e.v("cm")),
                            ),
                        ),
                        _f(
                            e,
                            "num_of",
                            _fr(
                                e,
                                "slice",
                                p("cs", e.v("cs")),
                                p("from", _add(e, e.v("cm"), _i(e, 1))),
                                p("to", _sub(e, e.v("n"), _i(e, 1))),
                            ),
                        ),
                        dtrue(e),
                    ),
                )
            ),
        ),
    )
    # gparse(text): the node of a whole syntax text
    _impl_fn(
        e,
        x,
        "gparse",
        str_(e),
        t(e, "gnode"),
        e.seq(
            e.let("g", mk(e, "gp", p("toks", _f(e, "glex", e.v("arg"))), p("pos", _i(e, 0)))),
            e.ret(_f(e, "gp_one", e.v("g"))),
        ),
    )


# ---- matching ----


def _match_fns(e, x):
    mc = a(e, "mc")
    g = a(e, "g")
    cs = a(e, "cs")
    pos = a(e, "pos")
    ctx = a(e, "ctx")
    ints = lambda *xs: e.list_new(int_t(e), *xs)
    at_end = e.not_(_lt(e, pos, _len(e, cs)))
    comp = _get(e, cs, pos)

    def margs(**over):
        fields = {"mc": mc, "g": g, "cs": cs, "pos": pos, "ctx": ctx}
        fields.update(over)
        return e.rec(*[p(k, v) for k, v in fields.items()])

    match_t = e.rec(
        p("mc", t(e, "mctx")),
        p("g", t(e, "gnode")),
        p("cs", e.list_type(t(e, "cval"))),
        p("pos", int_t(e)),
        p("ctx", e.list_type(str_(e))),
    )
    lower_ = lambda v: e.call_m(v, "toLowerCase", e.tup())
    # extend(out, more): `more`'s positions not in `out` yet
    _impl_fn(
        e,
        x,
        "extend",
        e.rec(p("out", e.list_type(int_t(e))), p("more", e.list_type(int_t(e)))),
        None,
        e.foreach(
            a(e, "more"),
            "m",
            e.seq(
                e.let("seen", dfalse(e)),
                e.foreach(a(e, "out"), "o", e.if_only(e.eq(e.v("o"), e.v("m")), e.mb.set(e.v("seen"), dtrue(e)))),
                e.if_only(e.not_(e.v("seen")), push(e, a(e, "out"), e.v("m"))),
            ),
        ),
    )
    # ctx_in({ctx, name}): the features a match is inside (`ctx`: properties by name, types as `<name>`, functions as
    # `name()`, the at-rule of a descriptor), then `name`
    _impl_fn(
        e,
        x,
        "ctx_in",
        e.rec(p("ctx", e.list_type(str_(e))), p("name", str_(e))),
        e.list_type(str_(e)),
        e.seq(
            e.let("out", e.str_list()),
            e.foreach(ctx, "cx", push(e, e.v("out"), e.v("cx"))),
            push(e, e.v("out"), a(e, "name")),
            e.ret(e.v("out")),
        ),
    )
    # scope_fn({name, ctx}): the function table's key for the function `name` (`f()`) inside `ctx`: the definition
    # scoped to the innermost feature of the context that has one, else the unscoped one
    _impl_fn(
        e,
        x,
        "scope_fn",
        e.rec(p("name", str_(e)), p("ctx", e.list_type(str_(e)))),
        str_(e),
        body(
            e,
            e.let("ci", _sub(e, _len(e, ctx), _i(e, 1))),
            _while(
                e,
                "sc",
                e.mb.operator_ge(e.v("ci"), _i(e, 0)),
                e.let("scoped", e.cat(a(e, "name"), e.s(" for "), _get(e, ctx, e.v("ci")))),
                e.if_only(e.call_m(lv(e, "fns"), "has", e.v("scoped")), ret_m(e, e.v("scoped"))),
                e.mb.set(e.v("ci"), _sub(e, e.v("ci"), _i(e, 1))),
            ),
            e.ret(a(e, "name")),
        ),
    )
    # grammar({mc, key, syntax}): the parsed syntax (memoized under `key`)
    _impl_fn(
        e,
        x,
        "grammar",
        e.rec(p("mc", t(e, "mctx")), p("key", str_(e)), p("syntax", str_(e))),
        t(e, "gnode"),
        e.seq(
            e.let("cache", _m0(e, mc, "cache")),
            e.if_only(
                e.not_(e.call_m(e.v("cache"), "has", a(e, "key"))),
                e.call_m(e.v("cache"), "put", e.tup(a(e, "key"), _f(e, "gparse", a(e, "syntax")))),
            ),
            e.ret(e.call_m(e.v("cache"), "get", a(e, "key"))),
        ),
    )
    # by_syntax(args + key, syntax, ctx'): the ends of the syntax text `syntax` from `pos`, its references resolved in
    # the context `ctx'`
    _impl_fn(
        e,
        x,
        "by_syntax",
        e.rec(
            p("mc", t(e, "mctx")),
            p("key", str_(e)),
            p("syntax", str_(e)),
            p("cs", e.list_type(t(e, "cval"))),
            p("pos", int_t(e)),
            p("ctx", e.list_type(str_(e))),
        ),
        e.list_type(int_t(e)),
        e.seq(
            e.ret(
                _f(
                    e,
                    "ends",
                    margs(g=_fr(e, "grammar", p("mc", mc), p("key", a(e, "key")), p("syntax", a(e, "syntax")))),
                )
            )
        ),
    )
    # missing(mc, what): a type reached without a grammar, for the error
    _impl_fn(
        e,
        x,
        "missing",
        e.rec(p("mc", t(e, "mctx")), p("what", str_(e))),
        None,
        e.seq(
            e.let("ms", _m0(e, mc, "missing")),
            e.let("seen", dfalse(e)),
            e.foreach(e.v("ms"), "m", e.if_only(e.eq(e.v("m"), a(e, "what")), e.mb.set(e.v("seen"), dtrue(e)))),
            e.if_only(e.not_(e.v("seen")), push(e, e.v("ms"), a(e, "what"))),
        ),
    )
    # ends(m): every position the node `g` (with its multiplier) can end at, matched from `pos`
    _impl_fn(
        e,
        x,
        "ends",
        match_t,
        e.list_type(int_t(e)),
        body(
            e,
            e.if_only(
                _all(
                    e,
                    e.eq(_m0(e, g, "min"), _i(e, 1)),
                    e.eq(_m0(e, g, "max"), _i(e, 1)),
                    e.not_(_m0(e, g, "bang")),
                ),
                ret_m(e, _f(e, "single", margs())),
            ),
            e.let("out", ints()),
            e.if_only(e.eq(_m0(e, g, "min"), _i(e, 0)), push(e, e.v("out"), pos)),
            e.let("cc", e.list_new(e.list_type(int_t(e)), ints(pos))),
            e.let("k", _i(e, 0)),
            _while(
                e,
                "rp",
                e.mb.operator_gt(_len(e, _get(e, e.v("cc"), _i(e, 0))), _i(e, 0)),
                e.incr(e.v("k")),
                e.if_only(
                    and_b(
                        e, e.mb.operator_ge(_m0(e, g, "max"), _i(e, 0)), e.mb.operator_gt(e.v("k"), _m0(e, g, "max"))
                    ),
                    e.mb.return_label("rp"),
                ),
                e.let("nxt", ints()),
                e.foreach(
                    _get(e, e.v("cc"), _i(e, 0)),
                    "cp",
                    e.seq(
                        e.let("q", e.v("cp")),
                        e.let("go", dtrue(e)),
                        e.if_only(
                            and_b(e, e.mb.operator_gt(e.v("k"), _i(e, 1)), _m0(e, g, "hash")),
                            e.if_else(
                                and_b(
                                    e,
                                    _lt(e, e.v("cp"), _len(e, cs)),
                                    and_b(
                                        e,
                                        e.eq(_m0(e, _get(e, cs, e.v("cp")), "kind"), e.s("delim")),
                                        e.eq(_m0(e, _get(e, cs, e.v("cp")), "name"), e.s(",")),
                                    ),
                                ),
                                e.incr(e.v("q")),
                                e.mb.set(e.v("go"), dfalse(e)),
                            ),
                        ),
                        e.if_only(
                            e.v("go"),
                            e.foreach(
                                _f(e, "single", margs(pos=e.v("q"))),
                                "r",
                                # a repetition after the first must move on, or it would repeat forever
                                e.if_only(
                                    or_b(e, e.eq(e.v("k"), _i(e, 1)), e.mb.operator_gt(e.v("r"), e.v("cp"))),
                                    _fr(e, "extend", p("out", e.v("nxt")), p("more", ints(e.v("r")))),
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.mb.operator_ge(e.v("k"), _m0(e, g, "min")),
                    _fr(e, "extend", p("out", e.v("out")), p("more", e.v("nxt"))),
                ),
                e.call_m(e.v("cc"), "set", e.tup(_i(e, 0), e.v("nxt"))),
            ),
            e.if_only(
                _m0(e, g, "bang"),
                e.seq(
                    e.let("kept", ints()),
                    e.foreach(e.v("out"), "o", e.if_only(e.not_(e.eq(e.v("o"), pos)), push(e, e.v("kept"), e.v("o")))),
                    ret_m(e, e.v("kept")),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # perm({mc, gs, cs, pos, ctx, all}): the ends of the `||` (some, any order) or `&&` (all, any order) of `gs`
    _impl_fn(
        e,
        x,
        "perm",
        e.rec(
            p("mc", t(e, "mctx")),
            p("gs", e.list_type(t(e, "gnode"))),
            p("cs", e.list_type(t(e, "cval"))),
            p("pos", int_t(e)),
            p("ctx", e.list_type(str_(e))),
            p("all", bool_t(e)),
        ),
        e.list_type(int_t(e)),
        e.seq(
            e.let("out", ints()),
            e.let("gi", _i(e, 0)),
            e.foreach(
                a(e, "gs"),
                "gk",
                e.seq(
                    e.let("rest", e.list_new(lt(e, "gnode"))),
                    e.let("gj", _i(e, 0)),
                    e.foreach(
                        a(e, "gs"),
                        "go",
                        e.seq(
                            e.if_only(e.not_(e.eq(e.v("gj"), e.v("gi"))), push(e, e.v("rest"), e.v("go"))),
                            e.incr(e.v("gj")),
                        ),
                    ),
                    # an operand may match nothing (`only?`): each step takes one operand out, so the walk ends
                    e.foreach(
                        _f(e, "ends", margs(g=e.v("gk"))),
                        "r",
                        e.seq(
                            e.seq(
                                e.if_only(
                                    e.if_else(
                                        a(e, "all"),
                                        e.eq(_len(e, e.v("rest")), _i(e, 0)),
                                        e.mb.operator_gt(e.v("r"), pos),
                                    ),
                                    _fr(e, "extend", p("out", e.v("out")), p("more", ints(e.v("r")))),
                                ),
                                e.if_only(
                                    e.mb.operator_gt(_len(e, e.v("rest")), _i(e, 0)),
                                    _fr(
                                        e,
                                        "extend",
                                        p("out", e.v("out")),
                                        p(
                                            "more",
                                            _fr(
                                                e,
                                                "perm",
                                                p("mc", mc),
                                                p("gs", e.v("rest")),
                                                p("cs", cs),
                                                p("pos", e.v("r")),
                                                p("ctx", ctx),
                                                p("all", a(e, "all")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.v("gi")),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # inner({mc, g, args, ctx}): whether the block or function arguments `args` match `g`'s inner node whole
    _impl_fn(
        e,
        x,
        "inner",
        e.rec(
            p("mc", t(e, "mctx")),
            p("g", t(e, "gnode")),
            p("args", e.list_type(t(e, "cval"))),
            p("ctx", e.list_type(str_(e))),
        ),
        bool_t(e),
        e.seq(
            e.let("ok", dfalse(e)),
            e.foreach(
                _f(
                    e,
                    "ends",
                    margs(g=_get(e, _m0(e, g, "kids"), _i(e, 0)), cs=a(e, "args"), pos=_i(e, 0)),
                ),
                "r",
                e.if_only(e.eq(e.v("r"), _len(e, a(e, "args"))), e.mb.set(e.v("ok"), dtrue(e))),
            ),
            e.ret(e.v("ok")),
        ),
    )
    one = ints(_add(e, pos, _i(e, 1)))
    kind_of_c = _m0(e, e.v("c"), "kind")

    def in_range():
        return or_b(
            e,
            e.not_(_m0(e, g, "ranged")),
            and_b(
                e,
                e.mb.operator_ge(_m0(e, e.v("c"), "num"), _m0(e, g, "lo")),
                e.mb.operator_le(_m0(e, e.v("c"), "num"), _m0(e, g, "hi")),
            ),
        )

    numeric_cases = []
    for name, (kinds, cat, zero) in NUMERIC_TYPES.items():
        cond = _str_eq_any(e, kind_of_c, kinds) if kinds else dfalse(e)
        if cat is not None:
            cond = and_b(
                e,
                cond,
                and_b(
                    e,
                    e.call_m(lv(e, "unit_cat"), "has", _m0(e, e.v("c"), "unit")),
                    e.eq(e.call_m(lv(e, "unit_cat"), "get", _m0(e, e.v("c"), "unit")), e.s(cat)),
                ),
            )
        if zero:
            cond = or_b(
                e,
                cond,
                and_b(
                    e,
                    _str_eq_any(e, kind_of_c, ["number", "integer"]),
                    e.eq(_m0(e, e.v("c"), "num"), e.mb.as_(e.n(0), _dbl(e))),
                ),
            )
        numeric_cases.append((name, cond))
    # single(m): the ends of `g` itself (no multiplier) from `pos`
    _impl_fn(
        e,
        x,
        "single",
        match_t,
        e.list_type(int_t(e)),
        body(
            e,
            e.let("gk", _m0(e, g, "kind")),
            e.let("gn", _m0(e, g, "name")),
            # A sequence: a comma of the grammar is omitted when every term before it matched nothing (it stays at
            # the start), or when every term after it does (the positions in `qc`, which only empty matches keep);
            # adjacent commas, the terms between them empty, are one (css-values-4 2.6).
            e.if_only(
                e.eq(e.v("gk"), e.s("seq")),
                e.seq(
                    e.let("pc", e.list_new(e.list_type(int_t(e)), ints(pos))),
                    e.let("qc", e.list_new(e.list_type(int_t(e)), ints())),
                    e.foreach(
                        _m0(e, g, "kids"),
                        "kid",
                        e.seq(
                            e.let("nps", ints()),
                            e.let("nqs", ints()),
                            e.if_else(
                                _all(
                                    e,
                                    e.eq(_m0(e, e.v("kid"), "kind"), e.s("delim")),
                                    e.eq(_m0(e, e.v("kid"), "name"), e.s(",")),
                                    e.eq(_m0(e, e.v("kid"), "min"), _i(e, 1)),
                                    e.eq(_m0(e, e.v("kid"), "max"), _i(e, 1)),
                                ),
                                e.seq(
                                    e.foreach(
                                        _get(e, e.v("pc"), _i(e, 0)),
                                        "pp",
                                        e.if_else(
                                            e.eq(e.v("pp"), pos),
                                            _fr(e, "extend", p("out", e.v("nps")), p("more", ints(e.v("pp")))),
                                            e.seq(
                                                _fr(e, "extend", p("out", e.v("nqs")), p("more", ints(e.v("pp")))),
                                                e.if_only(
                                                    _all(
                                                        e,
                                                        _lt(e, e.v("pp"), _len(e, cs)),
                                                        e.eq(_m0(e, _get(e, cs, e.v("pp")), "kind"), e.s("delim")),
                                                        e.eq(_m0(e, _get(e, cs, e.v("pp")), "name"), e.s(",")),
                                                    ),
                                                    _fr(
                                                        e,
                                                        "extend",
                                                        p("out", e.v("nps")),
                                                        p("more", ints(_add(e, e.v("pp"), _i(e, 1)))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    _fr(e, "extend", p("out", e.v("nqs")), p("more", _get(e, e.v("qc"), _i(e, 0)))),
                                ),
                                e.seq(
                                    e.foreach(
                                        _get(e, e.v("pc"), _i(e, 0)),
                                        "pp",
                                        _fr(
                                            e,
                                            "extend",
                                            p("out", e.v("nps")),
                                            p("more", _f(e, "ends", margs(g=e.v("kid"), pos=e.v("pp")))),
                                        ),
                                    ),
                                    e.foreach(
                                        _get(e, e.v("qc"), _i(e, 0)),
                                        "qq",
                                        e.foreach(
                                            _f(e, "ends", margs(g=e.v("kid"), pos=e.v("qq"))),
                                            "qr",
                                            e.if_only(
                                                e.eq(e.v("qr"), e.v("qq")),
                                                _fr(e, "extend", p("out", e.v("nqs")), p("more", ints(e.v("qq")))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.call_m(e.v("pc"), "set", e.tup(_i(e, 0), e.v("nps"))),
                            e.call_m(e.v("qc"), "set", e.tup(_i(e, 0), e.v("nqs"))),
                        ),
                    ),
                    e.let("all_ends", _get(e, e.v("pc"), _i(e, 0))),
                    _fr(e, "extend", p("out", e.v("all_ends")), p("more", _get(e, e.v("qc"), _i(e, 0)))),
                    ret_m(e, e.v("all_ends")),
                ),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("one")),
                e.seq(
                    e.let("os", ints()),
                    e.foreach(
                        _m0(e, g, "kids"),
                        "kid",
                        _fr(e, "extend", p("out", e.v("os")), p("more", _f(e, "ends", margs(g=e.v("kid"))))),
                    ),
                    ret_m(e, e.v("os")),
                ),
            ),
            e.if_only(
                or_b(e, e.eq(e.v("gk"), e.s("any")), e.eq(e.v("gk"), e.s("all"))),
                ret_m(
                    e,
                    _fr(
                        e,
                        "perm",
                        p("mc", mc),
                        p("gs", _m0(e, g, "kids")),
                        p("cs", cs),
                        p("pos", pos),
                        p("ctx", ctx),
                        p("all", e.eq(e.v("gk"), e.s("all"))),
                    ),
                ),
            ),
            # a property's syntax
            e.if_only(
                e.eq(e.v("gk"), e.s("prop")),
                e.seq(
                    e.if_only(
                        e.not_(e.call_m(lv(e, "props"), "has", e.v("gn"))),
                        e.seq(
                            _fr(e, "missing", p("mc", mc), p("what", e.cat(e.s("<'"), e.v("gn"), e.s("'>")))),
                            ret_m(e, ints()),
                        ),
                    ),
                    ret_m(
                        e,
                        _fr(
                            e,
                            "by_syntax",
                            p("mc", mc),
                            p("key", e.cat(e.s("p "), e.v("gn"))),
                            p("syntax", e.call_m(lv(e, "props"), "get", e.v("gn"))),
                            p("cs", cs),
                            p("pos", pos),
                            p("ctx", _fr(e, "ctx_in", p("ctx", ctx), p("name", e.v("gn")))),
                        ),
                    ),
                ),
            ),
            # a function's syntax: the one scoped to the context, else the unscoped one
            e.if_only(
                e.eq(e.v("gk"), e.s("fnref")),
                e.seq(
                    e.let("fk", _fr(e, "scope_fn", p("name", e.v("gn")), p("ctx", ctx))),
                    e.if_only(
                        e.not_(e.call_m(lv(e, "fns"), "has", e.v("fk"))),
                        e.seq(
                            _fr(e, "missing", p("mc", mc), p("what", e.cat(e.s("<"), e.v("gn"), e.s(">")))),
                            ret_m(e, ints()),
                        ),
                    ),
                    ret_m(
                        e,
                        _fr(
                            e,
                            "by_syntax",
                            p("mc", mc),
                            p("key", e.cat(e.s("f "), e.v("fk"))),
                            p("syntax", e.call_m(lv(e, "fns"), "get", e.v("fk"))),
                            p("cs", cs),
                            p("pos", pos),
                            p("ctx", _fr(e, "ctx_in", p("ctx", ctx), p("name", e.v("gn")))),
                        ),
                    ),
                ),
            ),
            # `<whole-value>` (css-values-5): a value the property it is inside takes whole
            e.if_only(
                and_b(e, e.eq(e.v("gk"), e.s("type")), e.eq(e.v("gn"), e.s("whole-value"))),
                e.seq(
                    e.let("wp", _get(e, ctx, _i(e, 0))),
                    e.if_only(
                        e.not_(e.call_m(lv(e, "props"), "has", e.v("wp"))),
                        e.seq(
                            _fr(e, "missing", p("mc", mc), p("what", e.s("<whole-value> outside a property"))),
                            ret_m(e, ints()),
                        ),
                    ),
                    ret_m(
                        e,
                        _fr(
                            e,
                            "by_syntax",
                            p("mc", mc),
                            p("key", e.cat(e.s("p "), e.v("wp"))),
                            p("syntax", e.call_m(lv(e, "props"), "get", e.v("wp"))),
                            p("cs", cs),
                            p("pos", pos),
                            p("ctx", ctx),
                        ),
                    ),
                ),
            ),
            # `<boolean-expr[ T ]>` (css-values-5): its syntax with each `<boolean-expr-group>` the group over T,
            # `T | ( <boolean-expr[ T ]> ) | <general-enclosed>`
            e.if_only(
                and_b(
                    e,
                    e.eq(e.v("gk"), e.s("type")),
                    _fr(e, "starts", p("s", e.v("gn")), p("prefix", e.s("boolean-expr["))),
                ),
                e.seq(
                    e.let("gcs", _f(e, "codes", e.v("gn"))),
                    e.let(
                        "param",
                        _fr(
                            e,
                            "slice",
                            p("cs", e.v("gcs")),
                            p("from", _i(e, len("boolean-expr["))),
                            p("to", _sub(e, _len(e, e.v("gcs")), _i(e, 1))),
                        ),
                    ),
                    ret_m(
                        e,
                        _fr(
                            e,
                            "by_syntax",
                            p("mc", mc),
                            p("key", e.cat(e.s("t "), e.v("gn"))),
                            p(
                                "syntax",
                                _fr(
                                    e,
                                    "replace",
                                    p("s", e.call_m(lv(e, "types"), "get", e.s("boolean-expr"))),
                                    p("part", e.s("<boolean-expr-group>")),
                                    p(
                                        "with",
                                        e.cat(
                                            e.s("[ "),
                                            e.v("param"),
                                            e.s(" | ( <"),
                                            e.v("gn"),
                                            e.s("> ) | <general-enclosed> ]"),
                                        ),
                                    ),
                                ),
                            ),
                            p("cs", cs),
                            p("pos", pos),
                            p("ctx", _fr(e, "ctx_in", p("ctx", ctx), p("name", e.s("<boolean-expr>")))),
                        ),
                    ),
                ),
            ),
            # `<declaration-value>`, `<any-value>`: any run of components
            e.if_only(
                and_b(e, e.eq(e.v("gk"), e.s("type")), _str_eq_any(e, e.v("gn"), ["declaration-value", "any-value"])),
                e.seq(
                    e.let("rs", ints()),
                    e.let("rp", _add(e, pos, _i(e, 1))),
                    _while(
                        e,
                        "av",
                        e.mb.operator_le(e.v("rp"), _len(e, cs)),
                        push(e, e.v("rs"), e.v("rp")),
                        e.incr(e.v("rp")),
                    ),
                    ret_m(e, e.v("rs")),
                ),
            ),
            e.ret(_f(e, "single_c", margs())),
        ),
    )
    # single_c(m): the ends of the kinds that take one component (split from `single`: a JVM method is bounded)
    _impl_fn(
        e,
        x,
        "single_c",
        match_t,
        e.list_type(int_t(e)),
        body(
            e,
            e.let("gk", _m0(e, g, "kind")),
            e.let("gn", _m0(e, g, "name")),
            e.if_only(at_end, ret_m(e, ints())),
            e.let("c", comp),
            e.if_only(
                e.eq(e.v("gk"), e.s("kw")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(e, e.eq(kind_of_c, e.s("ident")), e.eq(lower_(_m0(e, e.v("c"), "name")), e.v("gn"))),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("delim")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(e, e.eq(kind_of_c, e.s("delim")), e.eq(_m0(e, e.v("c"), "name"), e.v("gn"))),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("lit")),
                ret_m(e, e.if_else(e.eq(lower_(_m0(e, e.v("c"), "text")), e.v("gn")), one, ints())),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("func")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("function")),
                            and_b(
                                e,
                                e.eq(lower_(_m0(e, e.v("c"), "name")), e.v("gn")),
                                _fr(
                                    e,
                                    "inner",
                                    p("mc", mc),
                                    p("g", g),
                                    p("args", _m0(e, e.v("c"), "args")),
                                    p("ctx", ctx),
                                ),
                            ),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("anyfunc")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("function")),
                            _fr(e, "inner", p("mc", mc), p("g", g), p("args", _m0(e, e.v("c"), "args")), p("ctx", ctx)),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            # `<style-feature-name>` (css-conditional-5): a property of the spec or a custom property
            e.if_only(
                e.eq(e.v("gn"), e.s("style-feature-name")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("ident")),
                            or_b(
                                e,
                                e.call_m(lv(e, "props"), "has", lower_(_m0(e, e.v("c"), "name"))),
                                _fr(e, "starts", p("s", _m0(e, e.v("c"), "name")), p("prefix", e.s("--"))),
                            ),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("gk"), e.s("parens")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("block")),
                            _fr(e, "inner", p("mc", mc), p("g", g), p("args", _m0(e, e.v("c"), "args")), p("ctx", ctx)),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            # a `{...}` block appears only in at-rule syntaxes: no value holds one
            e.if_only(e.eq(e.v("gk"), e.s("curly")), ret_m(e, ints())),
            # a type: the basic types by kind, a math function for any numeric type, then the spec's types
            *[
                e.if_only(
                    e.eq(e.v("gn"), e.s(name)),
                    ret_m(e, e.if_else(_str_eq_any(e, kind_of_c, kinds), one, ints())),
                )
                for name, kinds in KIND_TYPES.items()
            ],
            e.if_only(
                e.eq(e.v("gn"), e.s("custom-ident")),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("ident")),
                            e.not_(_str_eq_any(e, lower_(_m0(e, e.v("c"), "name")), CSS_WIDE + ["default"])),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                _str_eq_any(e, e.v("gn"), ["dashed-ident", "custom-property-name", "extension-name"]),
                ret_m(
                    e,
                    e.if_else(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("ident")),
                            _fr(e, "starts", p("s", _m0(e, e.v("c"), "name")), p("prefix", e.s("--"))),
                        ),
                        one,
                        ints(),
                    ),
                ),
            ),
            e.if_only(
                _str_eq_any(e, e.v("gn"), list(NUMERIC_TYPES)),
                e.seq(
                    e.if_only(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("function")),
                            _str_eq_any(e, lower_(_m0(e, e.v("c"), "name")), MATH_FUNCTIONS),
                        ),
                        e.seq(
                            e.let("mf", e.cat(lower_(_m0(e, e.v("c"), "name")), e.s("()"))),
                            e.if_only(
                                e.not_(e.call_m(lv(e, "fns"), "has", e.v("mf"))),
                                e.seq(
                                    _fr(e, "missing", p("mc", mc), p("what", e.cat(e.s("<"), e.v("mf"), e.s(">")))),
                                    ret_m(e, ints()),
                                ),
                            ),
                            ret_m(
                                e,
                                _fr(
                                    e,
                                    "by_syntax",
                                    p("mc", mc),
                                    p("key", e.cat(e.s("f "), e.v("mf"))),
                                    p("syntax", e.call_m(lv(e, "fns"), "get", e.v("mf"))),
                                    p("cs", cs),
                                    p("pos", pos),
                                    p("ctx", _fr(e, "ctx_in", p("ctx", ctx), p("name", e.v("mf")))),
                                ),
                            ),
                        ),
                    ),
                    *[
                        e.if_only(
                            e.eq(e.v("gn"), e.s(name)),
                            ret_m(e, e.if_else(and_b(e, cond, in_range()), one, ints())),
                        )
                        for name, cond in numeric_cases
                    ],
                ),
            ),
            e.if_only(
                e.not_(
                    and_b(
                        e,
                        e.call_m(lv(e, "types"), "has", e.v("gn")),
                        e.not_(e.eq(e.call_m(lv(e, "types"), "get", e.v("gn")), e.s(""))),
                    )
                ),
                e.seq(
                    _fr(e, "missing", p("mc", mc), p("what", e.cat(e.s("<"), e.v("gn"), e.s(">")))), ret_m(e, ints())
                ),
            ),
            e.let(
                "tr",
                _fr(
                    e,
                    "by_syntax",
                    p("mc", mc),
                    p("key", e.cat(e.s("t "), e.v("gn"))),
                    p("syntax", e.call_m(lv(e, "types"), "get", e.v("gn"))),
                    p("cs", cs),
                    p("pos", pos),
                    p("ctx", _fr(e, "ctx_in", p("ctx", ctx), p("name", e.cat(e.s("<"), e.v("gn"), e.s(">"))))),
                ),
            ),
            # a range on a type of the spec (`<length-percentage [0,∞]>`) bounds the number the type matched
            e.if_only(
                and_b(
                    e, _m0(e, g, "ranged"), _str_eq_any(e, kind_of_c, ["number", "integer", "percentage", "dimension"])
                ),
                ret_m(e, e.if_else(in_range(), e.v("tr"), ints())),
            ),
            e.ret(e.v("tr")),
        ),
    )
    # substituted(values): whether a component (or one inside a function or block) is an arbitrary substitution
    _impl_fn(
        e,
        x,
        "substituted",
        e.list_type(t(e, "cval")),
        bool_t(e),
        body(
            e,
            e.foreach(
                e.v("arg"),
                "c",
                e.seq(
                    e.if_only(
                        and_b(
                            e,
                            e.eq(kind_of_c, e.s("function")),
                            _str_eq_any(e, lower_(_m0(e, e.v("c"), "name")), SUBSTITUTION_FUNCTIONS),
                        ),
                        ret_m(e, dtrue(e)),
                    ),
                    e.if_only(_f(e, "substituted", _m0(e, e.v("c"), "args")), ret_m(e, dtrue(e))),
                ),
            ),
            e.ret(dfalse(e)),
        ),
    )
    # check({d, at}): the declaration `d` checked as a property (`at` empty) or a descriptor of the at-rule `at`
    d_ = a(e, "d")
    dname = _m0(e, d_, "name")
    dloc = _m0(e, d_, "loc")
    vals = _m0(e, d_, "values")
    _impl_fn(
        e,
        x,
        "check",
        e.rec(p("d", t(e, "decl")), p("at", str_(e))),
        None,
        body(
            e,
            e.let("name", dname),
            e.let("vs", vals),
            e.let("prop", e.eq(a(e, "at"), e.s(""))),
            e.if_only(
                and_b(e, e.v("prop"), _fr(e, "starts", p("s", e.v("name")), p("prefix", e.s("--")))),
                e.mb.return_label("m"),
            ),
            e.let("key", e.if_else(e.v("prop"), e.v("name"), e.cat(a(e, "at"), e.s(" "), e.v("name")))),
            e.if_only(
                e.not_(
                    e.if_else(
                        e.v("prop"),
                        e.call_m(lv(e, "props"), "has", e.v("key")),
                        e.call_m(lv(e, "descs"), "has", e.v("key")),
                    )
                ),
                _fail(
                    e,
                    dloc,
                    e.if_else(
                        e.v("prop"),
                        e.cat(e.s("css: not a CSS property: "), e.v("name")),
                        e.cat(e.s("css: not a descriptor of "), a(e, "at"), e.s(": "), e.v("name")),
                    ),
                ),
            ),
            e.let(
                "syn",
                e.if_else(
                    e.v("prop"),
                    e.call_m(lv(e, "props"), "get", e.v("key")),
                    e.call_m(lv(e, "descs"), "get", e.v("key")),
                ),
            ),
            e.if_only(
                e.eq(e.v("syn"), e.s("")),
                _fail(e, dloc, e.cat(e.s("css: the spec gives no syntax for "), e.v("key"))),
            ),
            e.if_only(
                e.eq(_len(e, e.v("vs")), _i(e, 0)), _fail(e, dloc, e.cat(e.s("css: no value for "), e.v("name")))
            ),
            e.if_only(
                _all(
                    e,
                    e.v("prop"),
                    e.eq(_len(e, e.v("vs")), _i(e, 1)),
                    e.eq(_m0(e, _get(e, e.v("vs"), _i(e, 0)), "kind"), e.s("ident")),
                    _str_eq_any(e, lower_(_m0(e, _get(e, e.v("vs"), _i(e, 0)), "name")), CSS_WIDE),
                ),
                e.mb.return_label("m"),
            ),
            e.if_only(_f(e, "substituted", e.v("vs")), e.mb.return_label("m")),
            e.let(
                "mc",
                mk(
                    e,
                    "mctx",
                    p("cache", e.map_new(str_(e), lt(e, "gnode"))),
                    p("missing", e.str_list()),
                ),
            ),
            e.let("ok", dfalse(e)),
            e.foreach(
                _fr(
                    e,
                    "by_syntax",
                    p("mc", e.v("mc")),
                    p("key", e.cat(e.s("d "), e.v("key"))),
                    p("syntax", e.v("syn")),
                    p("cs", e.v("vs")),
                    p("pos", _i(e, 0)),
                    p("ctx", e.str_list(e.if_else(e.v("prop"), e.v("name"), a(e, "at")))),
                ),
                "r",
                e.if_only(e.eq(e.v("r"), _len(e, e.v("vs"))), e.mb.set(e.v("ok"), dtrue(e))),
            ),
            e.if_only(
                e.not_(e.v("ok")),
                e.seq(
                    e.let("ms", _m0(e, e.v("mc"), "missing")),
                    _fail(
                        e,
                        dloc,
                        e.cat(
                            e.s("css: `"),
                            e.v("name"),
                            e.s(": "),
                            _f(e, "join", e.v("vs")),
                            e.s("` does not match its syntax `"),
                            e.v("syn"),
                            e.s("`"),
                            e.if_else(
                                e.mb.operator_gt(_len(e, e.v("ms")), _i(e, 0)),
                                e.cat(e.s(" (the spec gives no grammar for "), e.join(e.v("ms"), ", "), e.s(")")),
                                e.dstr(""),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


# ---- rules and rendering ----


def _node(e, kind, head, decls, loc_):
    return mk(
        e,
        "node",
        p("kind", e.dstr(kind) if isinstance(kind, str) else kind),
        p("head", head),
        p("decls", decls),
        p("kids", e.list_new(lt(e, "node"))),
        p("loc", loc_),
    )


def _at_form(e, syn, forms):
    """Whether the at-rule syntax text `syn` has one of the block bodies `forms` (`{ <rule-list> }`, ...)."""
    return _any(
        e,
        *[
            _fr(
                e,
                "contains",
                p("s", syn),
                p("part", e.s(f)),
            )
            for f in forms
        ],
    )


AT_RULE_BODIES = ["{ <rule-list> }", "{ <qualified-rule-list> }", "{ <block-contents> }"]
AT_DECL_BODIES = ["{ <declaration-list> }", "{ <declaration-rule-list> }"]


def _rule_fns(e, x):
    l_cval = e.list_type(t(e, "cval"))
    l_decl = e.list_type(t(e, "decl"))
    loc_f = p("loc", _loc_t(e))
    # contains({s, part})
    _impl_fn(
        e,
        x,
        "contains",
        e.rec(p("s", str_(e)), p("part", str_(e))),
        bool_t(e),
        body(
            e,
            e.let("sc", _f(e, "codes", a(e, "s"))),
            e.let("pc", _f(e, "codes", a(e, "part"))),
            e.let("i", _i(e, 0)),
            _while(
                e,
                "cn",
                e.mb.operator_le(_add(e, e.v("i"), _len(e, e.v("pc"))), _len(e, e.v("sc"))),
                e.if_only(
                    e.eq(
                        _fr(
                            e,
                            "slice",
                            p("cs", e.v("sc")),
                            p("from", e.v("i")),
                            p("to", _add(e, e.v("i"), _len(e, e.v("pc")))),
                        ),
                        a(e, "part"),
                    ),
                    ret_m(e, dtrue(e)),
                ),
                e.incr(e.v("i")),
            ),
            e.ret(dfalse(e)),
        ),
    )
    # decl_loc({name, values, important, loc})
    _impl_fn(
        e,
        x,
        "decl_loc",
        e.rec(p("name", str_(e)), p("values", l_cval), p("important", bool_t(e)), loc_f),
        t(e, "decl"),
        e.seq(
            e.if_only(
                e.not_(_f(e, "ident_ok", a(e, "name"))),
                _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS property name: "), a(e, "name"))),
            ),
            e.ret(
                mk(
                    e,
                    "decl",
                    p("name", a(e, "name")),
                    p("values", a(e, "values")),
                    p("important", a(e, "important")),
                    p("loc", a(e, "loc")),
                )
            ),
        ),
    )
    _impl_fn(
        e,
        x,
        "sheet",
        e.tup(),
        t(e, "node"),
        e.seq(e.ret(_node(e, "root", e.dstr(""), e.list_new(lt(e, "decl")), e.opt_none(_loc_t(e))))),
    )
    some_loc = e.opt_some(_loc_t(e), a(e, "loc"))
    # rule_loc({parent, selector, decls, loc})
    _impl_fn(
        e,
        x,
        "rule_loc",
        e.rec(p("parent", t(e, "node")), p("selector", str_(e)), p("decls", l_decl), loc_f),
        t(e, "node"),
        e.seq(
            e.foreach(a(e, "decls"), "dd", _fr(e, "check", p("d", e.v("dd")), p("at", e.dstr("")))),
            e.let("n", _node(e, "rule", a(e, "selector"), a(e, "decls"), some_loc)),
            e.call_m(a(e, "parent"), "add_kid", e.v("n")),
            e.ret(e.v("n")),
        ),
    )

    def at_checked(forms, what):
        return e.seq(
            e.if_only(
                e.not_(e.call_m(lv(e, "ats"), "has", a(e, "name"))),
                _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS at-rule: "), a(e, "name"))),
            ),
            e.if_only(
                e.not_(_at_form(e, e.call_m(lv(e, "ats"), "get", a(e, "name")), forms)),
                _fail(e, a(e, "loc"), e.cat(e.s("css: "), a(e, "name"), e.s(" is not " + what))),
            ),
        )

    def head():
        return e.if_else(
            e.eq(a(e, "prelude"), e.s("")),
            a(e, "name"),
            e.cat(a(e, "name"), e.s(" "), a(e, "prelude")),
        )

    at_args = [p("parent", t(e, "node")), p("name", str_(e)), p("prelude", str_(e))]
    _impl_fn(
        e,
        x,
        "at_loc",
        e.rec(*at_args, loc_f),
        t(e, "node"),
        e.seq(
            at_checked(AT_RULE_BODIES, "an at-rule holding rules"),
            e.let("n", _node(e, "at", head(), e.list_new(lt(e, "decl")), some_loc)),
            e.call_m(a(e, "parent"), "add_kid", e.v("n")),
            e.ret(e.v("n")),
        ),
    )
    _impl_fn(
        e,
        x,
        "at_decls_loc",
        e.rec(*at_args, p("decls", l_decl), loc_f),
        t(e, "node"),
        e.seq(
            at_checked(AT_DECL_BODIES, "an at-rule holding declarations"),
            e.foreach(a(e, "decls"), "dd", _fr(e, "check", p("d", e.v("dd")), p("at", a(e, "name")))),
            e.let("n", _node(e, "at", head(), a(e, "decls"), some_loc)),
            e.call_m(a(e, "parent"), "add_kid", e.v("n")),
            e.ret(e.v("n")),
        ),
    )
    _impl_fn(
        e,
        x,
        "at_stmt_loc",
        e.rec(*at_args, loc_f),
        None,
        e.seq(
            e.if_only(
                e.not_(e.call_m(lv(e, "ats"), "has", a(e, "name"))),
                _fail(e, a(e, "loc"), e.cat(e.s("css: not a CSS at-rule: "), a(e, "name"))),
            ),
            e.if_only(
                e.not_(_fr(e, "contains", p("s", e.call_m(lv(e, "ats"), "get", a(e, "name"))), p("part", e.s(";")))),
                _fail(e, a(e, "loc"), e.cat(e.s("css: "), a(e, "name"), e.s(" is not a statement at-rule"))),
            ),
            e.call_m(a(e, "parent"), "add_kid", _node(e, "stmt", head(), e.list_new(lt(e, "decl")), some_loc)),
        ),
    )
    # lines({n, depth, texts, frames, tb}): the node's lines (a sheet's root holds only its children)
    n_ = a(e, "n")
    pad = e.v("pad")

    def line(text, frame):
        return e.seq(push(e, a(e, "texts"), text), push(e, a(e, "frames"), frame))

    _impl_fn(
        e,
        x,
        "lines",
        e.rec(
            p("n", t(e, "node")),
            p("depth", int_t(e)),
            p("texts", e.list_type(str_(e))),
            p("frames", e.list_type(_opt_t(e, int_t(e)))),
            p("tb", e.fld(e.v("srcmap"), "table_t")),
        ),
        None,
        e.seq(
            e.let("kind", _m0(e, n_, "kind")),
            e.let("pads", e.str_list()),
            e.let("pi", _i(e, 0)),
            _while(
                e, "pd", _lt(e, e.v("pi"), a(e, "depth")), push(e, e.v("pads"), e.s(RENDER_INDENT)), e.incr(e.v("pi"))
            ),
            e.let("pad", e.join(e.v("pads"), "")),
            e.let(
                "fr",
                e.if_else(
                    e.fld(_m0(e, n_, "loc"), "is_some"),
                    e.opt_some(int_t(e), e.call_m(a(e, "tb"), "index", e.fld(_m0(e, n_, "loc"), "value"))),
                    e.opt_none(int_t(e)),
                ),
            ),
            e.if_else(
                e.eq(e.v("kind"), e.s("stmt")),
                line(e.cat(pad, _m0(e, n_, "head"), e.s(";")), e.v("fr")),
                e.seq(
                    e.let(
                        "inner",
                        e.if_else(e.eq(e.v("kind"), e.s("root")), a(e, "depth"), _add(e, a(e, "depth"), _i(e, 1))),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.v("kind"), e.s("root"))),
                        line(e.cat(pad, _m0(e, n_, "head"), e.s(" {")), e.v("fr")),
                    ),
                    e.foreach(
                        _m0(e, n_, "decls"),
                        "dd",
                        line(
                            e.cat(
                                pad,
                                e.s(RENDER_INDENT),
                                _m0(e, e.v("dd"), "name"),
                                e.s(": "),
                                _f(e, "join", _m0(e, e.v("dd"), "values")),
                                e.if_else(_m0(e, e.v("dd"), "important"), e.dstr(" !important"), e.dstr("")),
                                e.s(";"),
                            ),
                            e.opt_some(int_t(e), e.call_m(a(e, "tb"), "index", _m0(e, e.v("dd"), "loc"))),
                        ),
                    ),
                    e.foreach(
                        _m0(e, n_, "kids"),
                        "kd",
                        _fr(
                            e,
                            "lines",
                            p("n", e.v("kd")),
                            p("depth", e.v("inner")),
                            p("texts", a(e, "texts")),
                            p("frames", a(e, "frames")),
                            p("tb", a(e, "tb")),
                        ),
                    ),
                    e.if_only(e.not_(e.eq(e.v("kind"), e.s("root"))), line(e.cat(pad, e.s("}")), e.v("fr"))),
                ),
            ),
        ),
    )


RENDER_FIELDS = ["css", "map", "frames"]


def _render(e, x):
    method(
        e,
        x,
        "node",
        "render",
        e.rec(p("frames", str_(e))),
        e.rec(*[p(f, str_(e)) for f in RENDER_FIELDS]),
        e.seq(
            e.let("tb", e.call(e.lower(e.fld(e.v("srcmap"), "new")), e.tup())),
            e.let("texts", e.str_list()),
            e.let("frs", e.list_new(_opt_t(e, int_t(e)))),
            _fr(
                e,
                "lines",
                p("n", outer(e)),
                p("depth", _i(e, 0)),
                p("texts", e.v("texts")),
                p("frames", e.v("frs")),
                p("tb", e.v("tb")),
            ),
            e.ret(
                e.rec(
                    p("css", e.cat(e.join(e.v("texts"), "\n"), e.s("\n"))),
                    p("map", e.call_m(e.v("tb"), "map", e.rec(p("frames", a(e, "frames")), p("lines", e.v("frs"))))),
                    p("frames", e.call_m(e.v("tb"), "render", e.tup())),
                )
            ),
        ),
    )


# ---- component types ----


def _component_types(e, x):
    """`ct{name, cat, cv}`: a component type (`px`, `ident`, ...), the component value object `cv` viewed as its own
    type: nothing converts into it but a number (`dim`, `pct`, `num`, `int`) or a string (the text categories),
    and it converts to `value`."""
    def_iface(e, x, "ct_m", p("name", str_(e)))
    def_obj(e, x, "ct", "css component type", e.rec(p("name", str_(e)), p("cat", str_(e)), p("cv", e.mb.eval_type())))
    x.append(e.impl_interface(e.v("ct"), t(e, "ct_m"), p("name", in_(e, "name"))))
    numeric = _str_eq_any(e, in_(e, "cat"), ["dim", "pct", "num", "int"])
    src = a(e, "source_type")
    is_num_src = or_b(
        e,
        is_const(e, xx(e), src),
        e.fld(type_aspect(e, xx(e), src, asp_id(e, "numeric_dynamic")), "is_some"),
    )
    is_str_src = or_b(
        e,
        has_b(e, xx(e), src, e.eval_builtin("aspect_string_const")),
        is_equal(e, xx(e), e.mb.types_string(), src),
    )

    def staged(call):
        return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(call)))

    def retag(cv, typ):
        return unwrap_cve_m(e, as_er(e, borrows.retag(e, cv, typ), cve_t(e)))

    lloc = p("loc", e.lower(loc(e)))
    self_type(
        e,
        x,
        "ct",
        e.cat(e.s("css."), in_(e, "name")),
        type_aspect(e, xx(e), in_(e, "cv"), a(e, "key")),
        body(
            e,
            e.ret(
                _any(
                    e,
                    is_equal(e, xx(e), outer(e), src),
                    and_b(e, numeric, is_num_src),
                    and_b(e, e.not_(numeric), is_str_src),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.if_only(
                e.eq(in_(e, "cat"), e.s("int")),
                e.seq(
                    e.let("lv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.mb.types_long(), a(e, "cv")))),
                    e.let(
                        "c",
                        staged(
                            e.call(
                                e.lower(lv(e, "mk_num")),
                                e.rec(
                                    p("n", e.call_m(graft(e, e.v("lv")), "to_float", _dbl(e))),
                                    p("int", dtrue(e)),
                                    lloc,
                                ),
                            )
                        ),
                    ),
                    ret_m(e, ok_cve(e, retag(e.v("c"), outer(e)))),
                ),
            ),
            e.if_only(
                numeric,
                e.seq(
                    e.let("dv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), _dbl(e), a(e, "cv")))),
                    e.let(
                        "c",
                        e.if_else(
                            e.eq(in_(e, "cat"), e.s("num")),
                            staged(
                                e.call(
                                    e.lower(lv(e, "mk_num")),
                                    e.rec(p("n", graft(e, e.v("dv"))), p("int", dfalse(e)), lloc),
                                )
                            ),
                            staged(
                                e.call(
                                    e.lower(lv(e, "mk_dim")),
                                    e.rec(
                                        p("n", graft(e, e.v("dv"))),
                                        p(
                                            "unit",
                                            e.lower(
                                                e.if_else(e.eq(in_(e, "cat"), e.s("pct")), e.dstr("%"), in_(e, "name"))
                                            ),
                                        ),
                                        lloc,
                                    ),
                                )
                            ),
                        ),
                    ),
                    ret_m(e, ok_cve(e, retag(e.v("c"), outer(e)))),
                ),
            ),
            e.let("sv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.mb.types_string(), a(e, "cv")))),
            e.let(
                "c",
                staged(
                    e.call(
                        e.lower(lv(e, "mk_text")),
                        e.rec(p("cat", e.lower(in_(e, "cat"))), p("s", graft(e, e.v("sv"))), lloc),
                    )
                ),
            ),
            e.ret(ok_cve(e, retag(e.v("c"), outer(e)))),
        ),
        is_equal(e, xx(e), in_(e, "cv"), a(e, "dest_type")),
        body(e, e.ret(ok_cve(e, retag(a(e, "cv"), in_(e, "cv"))))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ct_m"),
                    e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), "ct_m", "name")),
                )
            ),
        ),
    )
    _impl_fn(
        e,
        x,
        "ct_of",
        e.rec(p("name", str_(e)), p("cat", str_(e))),
        t(e, "ct"),
        e.seq(e.ret(mk(e, "ct", p("name", a(e, "name")), p("cat", a(e, "cat")), p("cv", lt(e, "cval"))))),
    )


# ---- the const functions: the caller's location recorded ----

# name -> (implementation, its argument record from the caller's tuple `__a` (fields `0`, `1`, ...), yields)
CONST_FNS = {
    "decl": ("decl_loc", [("name", 0), ("values", 1)], {"important": False}),
    "important": ("decl_loc", [("name", 0), ("values", 1)], {"important": True}),
    "rule": ("rule_loc", [("parent", 0), ("selector", 1), ("decls", 2)], {}),
    "at": ("at_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "at_decls": ("at_decls_loc", [("parent", 0), ("name", 1), ("prelude", 2), ("decls", 3)], {}),
    "at_stmt": ("at_stmt_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "fn": ("fn_loc", [("name", 0), ("args", 1)], {}),
}


VOID_CONST_FNS = ["at_stmt"]


def _const_fns(e, x):
    for name, (impl, fields, consts) in CONST_FNS.items():
        rec_fields = [p(f, e.mb.field(e.v("__a"), e.n(i))) for f, i in fields]
        rec_fields += [p(f, dtrue(e) if v else dfalse(e)) for f, v in consts.items()]
        rec_fields.append(p("loc", e.lower(loc(e))))
        const_fn(
            e,
            x,
            name + "_cb",
            name,
            body(
                e,
                e.ret(
                    const_eval_in(
                        e,
                        xx(e),
                        loc(e),
                        e.stage(
                            e.seq(
                                e.let("__a", graft(e, a(e, "argument"))),
                                (
                                    e.call(e.lower(lv(e, impl)), e.rec(*rec_fields))
                                    if name in VOID_CONST_FNS
                                    else e.ret(e.call(e.lower(lv(e, impl)), e.rec(*rec_fields)))
                                ),
                            )
                        ),
                    )
                ),
            ),
        )


FUNCTIONS = [
    "codes",
    "slice",
    "starts",
    "contains",
    "finite",
    "fmt",
    "quoted",
    "ident_ok",
    "urange_ok",
    "replace",
    "join",
    "mk_num",
    "mk_dim",
    "mk_text",
    "fn_loc",
    "parens",
    "glex",
    "gp_one",
    "gp_any",
    "gp_all",
    "gp_seq",
    "gp_int",
    "gp_term",
    "gp_atom",
    "num_of",
    "gref",
    "gparse",
    "extend",
    "ctx_in",
    "scope_fn",
    "grammar",
    "by_syntax",
    "missing",
    "ends",
    "perm",
    "inner",
    "single",
    "single_c",
    "substituted",
    "check",
    "decl_loc",
    "sheet",
    "rule_loc",
    "at_loc",
    "at_decls_loc",
    "at_stmt_loc",
    "lines",
    "ct_of",
]

# Exported by name from the definitions (functions and const functions).
EXPORTED_FNS = ["sheet", "parens", "ident_ok", "rule_loc", "at_loc", "at_decls_loc", "at_stmt_loc", "decl_loc"]


def _upper(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("srcmap", e.import_local("srcmap", srcmap.FILE)))
    _spec(e, x)
    _hand_written(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    _objects(e, x)
    for f in FUNCTIONS:
        _decl_fn(e, x, f)
    _text_fns(e, x)
    _value_fns(e, x)
    _syntax_fns(e, x)
    _match_fns(e, x)
    _rule_fns(e, x)
    _render(e, x)
    _component_types(e, x)
    _const_fns(e, x)
    _declare_throws(e)
    x.append(e.finish(e.v("d")))
    out = [p(f, e.v(f)) for f in EXPORTED_FNS + ["ct_of"]]
    out += [p(name, e.fld(e.v(name + "_cb"), "func")) for name in CONST_FNS]
    out += [p("value", t(e, "cval")), p("decl_t", t(e, "decl")), p("node_t", t(e, "node"))]
    x.append(e.ret(e.rec(*out)))
    return x


def module(e):
    top = []
    top.append(e.let("k", e.lower(e.mb.seq(_upper(e)))))
    exports = [p(f, e.fld(e.v("k"), f)) for f in EXPORTED_FNS + list(CONST_FNS) + ["value", "decl_t", "node_t"]]
    for units in UNITS.values():
        for u in units:
            exports.append(p(u, e.call(e.fld(e.v("k"), "ct_of"), e.rec(p("name", e.s(u)), p("cat", e.s("dim"))))))
    for name, cat in COMPONENT_TYPES.items():
        exports.append(p(name, e.call(e.fld(e.v("k"), "ct_of"), e.rec(p("name", e.s(name)), p("cat", e.s(cat))))))
    top.append(e.ret(e.rec(*exports)))
    return top
