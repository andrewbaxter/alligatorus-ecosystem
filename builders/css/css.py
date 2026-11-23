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
from ..eco_mb import entry
from ..memory import borrows
from ..target_mb import (
    argument,
    aspect_call,
    accessor,
    and_bool,
    aspect_id,
    body,
    bool_type,
    cast_value,
    errors_type,
    const_eval_in,
    const_function,
    code_value_type,
    code_value_value_type,
    define_interface,
    define_object,
    bool_false,
    bool_true,
    graft,
    has_aspect,
    has_aspect_type,
    inner_field,
    int_type,
    is_const,
    is_equal,
    loc,
    lowered_object_type,
    lower_use,
    method,
    construct,
    ok_code_value,
    or_bool,
    outer,
    push,
    return_method,
    self_type,
    string_type,
    object_type,
    as_eresult,
    type_aspect,
    unsigned_bytes,
    unsigned_string,
    unwrap_code_value_method,
    xx,
)

FILE = "css.atz"

SPEC_REPOSITORY = "https://github.com/w3c/webref"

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

CSS_WIDE_KEYWORDS = ["inherit", "initial", "unset", "revert", "revert-layer"]

DELIMITERS = [",", "/", "+", "-", "*", ":", "=", "<", ">", "!", "[", "]", "|", "~", "$", "^", "."]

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


def _character(builder, character):
    return builder.number(ord(character))


def _is_character(builder, code, character):
    return builder.equal(code, _character(builder, character))


def _between(builder, code, low, high):
    return and_bool(
        builder,
        builder.module_builder.operator_ge(code, _character(builder, low)),
        builder.module_builder.operator_le(code, _character(builder, high)),
    )


def _any(builder, *conditions):
    out = conditions[-1]
    for condition in reversed(conditions[:-1]):
        out = or_bool(builder, condition, out)
    return out


def _all(builder, *conditions):
    out = conditions[-1]
    for condition in reversed(conditions[:-1]):
        out = and_bool(builder, condition, out)
    return out


def _add(builder, left, right):
    return builder.module_builder.operator_add(left, right)


def _subtract(builder, left, right):
    return builder.module_builder.operator_sub(left, right)


def _less_than(builder, left, right):
    return builder.module_builder.operator_lt(left, right)


def _get(builder, list_, i):
    return builder.call_method(list_, "get", i)


def _length(builder, list_):
    return builder.field(list_, "len")


def _integer(builder, value):
    return builder.int_of(value)


def _call_method_no_argument(builder, object_, name):
    return builder.call_method(object_, name, builder.tuple())


def _while(builder, label, condition, *statements):
    return builder.module_builder.labeled(
        label,
        builder.module_builder.loop(
            builder.sequence(
                builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
            )
        ),
    )


def _string_equal_any(builder, value, words):
    return _any(builder, *[builder.equal(value, builder.string(word)) for word in words])


def _fail(builder, loc_, message):
    """Throws the compile error `msg` at `loc_` to the module's top level (a statement: control ends)."""
    return builder.match_eresult(
        builder.eresult_error(string_type(builder), loc_, message),
        "__x",
        builder.module_builder.panic(builder.string("css: an error result held no error")),
        builder.module_builder.throw_(builder.use("__x")),
    )


def _option_type(builder, type_):
    return builder.call(builder.module_builder.types_option(), type_)


def _tuple_type(builder, *types):
    return builder.call(
        builder.module_builder.builtin("types", "tuple"), builder.list_new(builder.module_builder.eval_type(), *types)
    )


def _double(builder):
    return builder.types_double()


def _loc_type(builder):
    return builder.types_loc()


def _utf8(builder, bytes_):
    """The string of the UTF-8 bytes `bytes_` (a `list(byte)`); the bytes are always a slice of a string at ASCII
    boundaries, so they decode."""
    return builder.match_of(
        builder.call(builder.eval_builtin("str_from_utf8"), bytes_),
        "__s",
        None,
        entry("some", builder.use("__s")),
        entry("none", builder.module_builder.panic(builder.string("css: a slice of a string is not UTF-8"))),
    )


# ---- function declarations: every function is declared before any body, so bodies call each other ----


FUNCTION_DECLARATIONS = {}


def _declare_function(builder, statements, name):
    statements.append(builder.let(name + "_b", builder.define_function(builder.use("d"), "css." + name)))
    statements.append(builder.let(name, builder.field(builder.use(name + "_b"), "func")))


def _implement_function(builder, statements, name, argument_type, return_type, body_):
    """The set's function `name`. Its exception type is decided once every body is built (`_declare_throws`): a
    function that fails (`_fail`), or calls one that does, throws its compile errors to the module's top level
    (`list(expr_err)`; the functions run in module-level code, the const functions' stages too)."""
    exception_type = builder.option_type_none()
    _FUNCTION_BODIES.append((name, body_, exception_type))
    statements.append(
        builder.function_implementation(
            builder.use(name + "_b"),
            argument_type,
            builder.option_type_none() if return_type is None else builder.option_type_some(return_type),
            exception_type,
            builder.stage(body_),
        )
    )


# (name, body, exception type node) of every `_impl_fn` of the module being built
_FUNCTION_BODIES = []


def _body_throws(node, throwing):
    """Whether the body `node` throws (a call of the `throw` builtin) or calls a function of `throwing` (a set
    function is called through its lowered binding)."""
    if isinstance(node, dict):
        variant = node.get("variant")
        if isinstance(variant, dict) and len(variant) == 1:
            ((kind, payload),) = variant.items()
            if kind == "field" and payload["key"]["variant"].get("literal", {}).get("str") == "throw":
                ((base_kind, base_value),) = payload["base"]["variant"].items()
                if base_kind == "scope_use" and base_value["variant"].get("literal", {}).get("str") == "builtins":
                    return True
            if kind == "lower" and isinstance(payload, dict):
                ((use_kind, use_value),) = payload["variant"].items()
                if use_kind == "scope_use" and use_value["variant"].get("literal", {}).get("str") in throwing:
                    return True
        return any(_body_throws(child, throwing) for child in node.values())
    if isinstance(node, list):
        return any(_body_throws(child, throwing) for child in node)
    return False


def _declare_throws(builder):
    """Sets the exception type of every `_impl_fn` that fails, directly or through the set's functions it calls."""
    throwing = set()
    changed = True
    while changed:
        changed = False
        for name, body_, _ in _FUNCTION_BODIES:
            if name not in throwing and _body_throws(body_, throwing):
                throwing.add(name)
                changed = True
    for name, _, exc in _FUNCTION_BODIES:
        if name in throwing:
            exc.clear()
            exc.update(builder.module_builder.option_some_type(errors_type(builder)))
    _FUNCTION_BODIES.clear()
    return throwing


def _call(builder, name, argument_value):
    """A call of the set's function `name` from a body."""
    return builder.call(lower_use(builder, name), argument_value)


def _call_record(builder, name, *fields):
    return _call(builder, name, builder.record(*fields))


# ---- the spec tables, read when the module compiles ----


def _spec(builder, statements):
    """Binds `props`, `types`, `fns`, `ats`, `descs` (name -> syntax text, "" for a feature without one; a scoped
    function under `name() for <scope>` as well as its own name when unscoped) and `unit_cat` (unit -> category)."""
    for table in ["props", "types", "fns", "ats", "descs", "unit_cat"]:
        statements.append(builder.let(table, builder.map_new(string_type(builder), string_type(builder))))
    for category, units in UNITS.items():
        for unit in units:
            statements.append(
                builder.call_method(
                    builder.use("unit_cat"), "put", builder.tuple(builder.string(unit), builder.string(category))
                )
            )
    statements.append(builder.let("jd", builder.import_local("jd", "json-dynamic.atz")))
    statements.append(
        builder.let("f", builder.field(builder.import_git("w", SPEC_REPOSITORY, SPEC_COMMIT), "ed", "css.json"))
    )
    statements.append(
        builder.let(
            "bytes",
            unsigned_bytes(
                builder,
                builder.call_method(
                    builder.use("f"),
                    "read",
                    builder.record(
                        entry("offset", builder.int_of(0)), entry("len", builder.field(builder.use("f"), "len"))
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "jp",
            builder.call(
                builder.field(builder.field(builder.use("jd"), "parser"), "new"),
                builder.call(
                    builder.field(builder.field(builder.use("jd"), "reader"), "new"),
                    builder.record(entry("bytes", builder.use("bytes")), entry("pos", builder.int_of(0))),
                ),
            ),
        )
    )
    # The walk: depth 1 the document, 2 a section's array, 3 a feature, 4 a feature's array (`for`, `descriptors`),
    # 5 a descriptor.
    statements.append(
        builder.let(
            "st",
            builder.record(
                entry("depth", builder.int_of(0)),
                entry("section", builder.string_constant("")),
                entry("key3", builder.string_constant("")),
                entry("key5", builder.string_constant("")),
                entry("name", builder.string_constant("")),
                entry("syntax", builder.string_constant("")),
                entry("dname", builder.string_constant("")),
                entry("dsyntax", builder.string_constant("")),
                entry("fstart", builder.int_of(0)),
                entry("dstart", builder.int_of(0)),
            ),
        )
    )
    # every feature's `for` scopes and descriptors, in order: a feature's own start at its index `fstart`/`dstart`
    statements.append(builder.let("fors", builder.string_list()))
    statements.append(builder.let("dnames", builder.string_list()))
    statements.append(builder.let("dsyntaxes", builder.string_list()))

    def walk_field(field):
        return builder.field(builder.use("st"), field)

    def depth_is(depth):
        return builder.equal(walk_field("depth"), builder.number(depth))

    commit = builder.sequence(
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("properties")),
            builder.call_method(builder.use("props"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("types")),
            builder.call_method(builder.use("types"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("functions")),
            builder.sequence(
                builder.if_only(
                    builder.equal(_length(builder, builder.use("fors")), walk_field("fstart")),
                    builder.call_method(
                        builder.use("fns"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))
                    ),
                ),
                builder.let("fi", walk_field("fstart")),
                _while(
                    builder,
                    "cf",
                    _less_than(builder, builder.use("fi"), _length(builder, builder.use("fors"))),
                    builder.call_method(
                        builder.use("fns"),
                        "put",
                        builder.tuple(
                            builder.concatenate(
                                walk_field("name"),
                                builder.string(" for "),
                                _get(builder, builder.use("fors"), builder.use("fi")),
                            ),
                            walk_field("syntax"),
                        ),
                    ),
                    builder.increment(builder.use("fi")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("atrules")),
            builder.sequence(
                builder.call_method(builder.use("ats"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))),
                builder.let("di", walk_field("dstart")),
                _while(
                    builder,
                    "cd",
                    _less_than(builder, builder.use("di"), _length(builder, builder.use("dnames"))),
                    builder.call_method(
                        builder.use("descs"),
                        "put",
                        builder.tuple(
                            builder.concatenate(
                                walk_field("name"),
                                builder.string(" "),
                                _get(builder, builder.use("dnames"), builder.use("di")),
                            ),
                            _get(builder, builder.use("dsyntaxes"), builder.use("di")),
                        ),
                    ),
                    builder.increment(builder.use("di")),
                ),
            ),
        ),
    )
    statements.append(
        builder.module_builder.labeled(
            "doc",
            builder.module_builder.loop(
                builder.match_of(
                    builder.call_method(builder.use("jp"), "next", builder.tuple()),
                    "ev",
                    builder.sequence(),
                    entry("end", builder.module_builder.return_label("doc")),
                    entry(
                        "error", builder.module_builder.panic(builder.string("css: the spec's css.json is not json"))
                    ),
                    entry(
                        "object_begin",
                        builder.sequence(
                            builder.increment(walk_field("depth")),
                            builder.if_only(
                                depth_is(3),
                                builder.sequence(
                                    builder.module_builder.set(walk_field("name"), builder.string_constant("")),
                                    builder.module_builder.set(walk_field("syntax"), builder.string_constant("")),
                                    builder.module_builder.set(
                                        walk_field("fstart"), _length(builder, builder.use("fors"))
                                    ),
                                    builder.module_builder.set(
                                        walk_field("dstart"), _length(builder, builder.use("dnames"))
                                    ),
                                ),
                            ),
                            builder.if_only(
                                depth_is(5),
                                builder.sequence(
                                    builder.module_builder.set(walk_field("dname"), builder.string_constant("")),
                                    builder.module_builder.set(walk_field("dsyntax"), builder.string_constant("")),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "object_end",
                        builder.sequence(
                            builder.if_only(depth_is(3), commit),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    depth_is(5),
                                    builder.equal(walk_field("key3"), builder.string("descriptors")),
                                ),
                                builder.sequence(
                                    push(builder, builder.use("dnames"), walk_field("dname")),
                                    push(builder, builder.use("dsyntaxes"), walk_field("dsyntax")),
                                ),
                            ),
                            builder.module_builder.set(
                                walk_field("depth"), _subtract(builder, walk_field("depth"), builder.int_of(1))
                            ),
                        ),
                    ),
                    entry("array_begin", builder.increment(walk_field("depth"))),
                    entry(
                        "array_end",
                        builder.module_builder.set(
                            walk_field("depth"), _subtract(builder, walk_field("depth"), builder.int_of(1))
                        ),
                    ),
                    entry(
                        "key",
                        builder.sequence(
                            builder.let("kk", unsigned_string(builder, builder.use("ev"), "css")),
                            builder.if_only(
                                depth_is(1), builder.module_builder.set(walk_field("section"), builder.use("kk"))
                            ),
                            builder.if_only(
                                depth_is(3), builder.module_builder.set(walk_field("key3"), builder.use("kk"))
                            ),
                            builder.if_only(
                                depth_is(5), builder.module_builder.set(walk_field("key5"), builder.use("kk"))
                            ),
                        ),
                    ),
                    entry(
                        "string",
                        builder.sequence(
                            builder.let("sv", unsigned_string(builder, builder.use("ev"), "css")),
                            builder.if_only(
                                depth_is(3),
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(walk_field("key3"), builder.string("name")),
                                        builder.module_builder.set(walk_field("name"), builder.use("sv")),
                                    ),
                                    builder.if_only(
                                        builder.equal(walk_field("key3"), builder.string("syntax")),
                                        builder.module_builder.set(walk_field("syntax"), builder.use("sv")),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                and_bool(
                                    builder, depth_is(4), builder.equal(walk_field("key3"), builder.string("for"))
                                ),
                                push(builder, builder.use("fors"), builder.use("sv")),
                            ),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    depth_is(5),
                                    builder.equal(walk_field("key3"), builder.string("descriptors")),
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(walk_field("key5"), builder.string("name")),
                                        builder.module_builder.set(walk_field("dname"), builder.use("sv")),
                                    ),
                                    builder.if_only(
                                        builder.equal(walk_field("key5"), builder.string("syntax")),
                                        builder.module_builder.set(walk_field("dsyntax"), builder.use("sv")),
                                    ),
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


def _hand_written(builder, statements):
    """Fills `PROSE_TYPES` into the type table, and fails the module's compile for every hand-written type the spec
    now defines (a prose type with a syntax of its own, a rule type with a syntax other than the pinned one): its
    hand-written definition is to be removed. Each error is located at the hand-written entry."""
    expr_err_type = builder.module_builder.builtin("types", "expr_err")
    statements.append(builder.let("hw_errs", builder.list_new(expr_err_type)))

    def spec_syntax(name):
        return builder.call_method(builder.use("types"), "get", builder.string(name))

    def spec_has(name):
        return and_bool(
            builder,
            builder.call_method(builder.use("types"), "has", builder.string(name)),
            builder.not_(builder.equal(spec_syntax(name), builder.string(""))),
        )

    def error(entry, message):
        return builder.match_eresult(
            builder.eresult_error(
                string_type(builder),
                builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.string(entry))),
                message,
            ),
            "__x",
            builder.module_builder.panic(builder.string("css: an error result held no error")),
            builder.foreach(builder.use("__x"), "__e", push(builder, builder.use("hw_errs"), builder.use("__e"))),
        )

    for name, syntax in PROSE_TYPES.items():
        statements.append(
            builder.if_else(
                spec_has(name),
                error(
                    syntax,
                    builder.concatenate(
                        builder.string("css: the spec now defines <" + name + "> as `"),
                        spec_syntax(name),
                        builder.string("`: remove its hand-written grammar (css.py PROSE_TYPES)"),
                    ),
                ),
                builder.call_method(
                    builder.use("types"), "put", builder.tuple(builder.string(name), builder.string(syntax))
                ),
            )
        )
    for name, pinned in RULE_TYPES.items():
        statements.append(
            builder.if_only(
                and_bool(
                    builder, spec_has(name), builder.not_(builder.equal(spec_syntax(name), builder.string(pinned)))
                ),
                error(
                    name,
                    builder.concatenate(
                        builder.string("css: the spec now defines <" + name + "> as `"),
                        spec_syntax(name),
                        builder.string("`: match it by that grammar instead of by rule (css.py RULE_TYPES)"),
                    ),
                ),
            )
        )
    statements.append(
        builder.if_only(
            builder.module_builder.operator_gt(_length(builder, builder.use("hw_errs")), _integer(builder, 0)),
            builder.module_builder.throw_(builder.use("hw_errs")),
        )
    )


# ---- objects ----


def _void_method(builder, statements, object_name, name, arg_type, body_):
    """A method yielding nothing."""
    statements.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            arg_type,
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(body_),
        )
    )


def _objects(builder, statements):
    list_type = builder.list_type
    define_object(
        builder,
        statements,
        "cval",
        "css component value",
        builder.record(
            entry("kind", string_type(builder)),
            entry("text", string_type(builder)),
            entry("num", _double(builder)),
            entry("unit", string_type(builder)),
            entry("name", string_type(builder)),
            entry("args", list_type(object_type(builder, "cval"))),
        ),
    )
    for field, field_type in [
        ("kind", string_type),
        ("text", string_type),
        ("num", _double),
        ("unit", string_type),
        ("name", string_type),
    ]:
        accessor(builder, statements, "cval", field, field_type(builder))
    accessor(builder, statements, "cval", "args", list_type(object_type(builder, "cval")))
    define_object(
        builder,
        statements,
        "decl",
        "css declaration",
        builder.record(
            entry("name", string_type(builder)),
            entry("values", list_type(object_type(builder, "cval"))),
            entry("important", bool_type(builder)),
            entry("loc", _loc_type(builder)),
        ),
    )
    accessor(builder, statements, "decl", "name", string_type(builder))
    accessor(builder, statements, "decl", "values", list_type(object_type(builder, "cval")))
    accessor(builder, statements, "decl", "important", bool_type(builder))
    accessor(builder, statements, "decl", "loc", _loc_type(builder))
    define_object(
        builder,
        statements,
        "node",
        "css rule node",
        builder.record(
            entry("kind", string_type(builder)),
            entry("head", string_type(builder)),
            entry("decls", list_type(object_type(builder, "decl"))),
            entry("kids", list_type(object_type(builder, "node"))),
            entry("loc", _option_type(builder, _loc_type(builder))),
        ),
    )
    for field in ["kind", "head"]:
        accessor(builder, statements, "node", field, string_type(builder))
    accessor(builder, statements, "node", "decls", list_type(object_type(builder, "decl")))
    accessor(builder, statements, "node", "kids", list_type(object_type(builder, "node")))
    accessor(builder, statements, "node", "loc", _option_type(builder, _loc_type(builder)))
    _void_method(
        builder,
        statements,
        "node",
        "add_kid",
        object_type(builder, "node"),
        push(builder, inner_field(builder, "kids"), builder.use("arg")),
    )
    define_object(
        builder,
        statements,
        "gtok",
        "css syntax token",
        builder.record(entry("kind", string_type(builder)), entry("text", string_type(builder))),
    )
    accessor(builder, statements, "gtok", "kind", string_type(builder))
    accessor(builder, statements, "gtok", "text", string_type(builder))
    define_object(
        builder,
        statements,
        "gnode",
        "css syntax node",
        builder.record(
            entry("kind", string_type(builder)),
            entry("name", string_type(builder)),
            entry("min", int_type(builder)),
            entry("max", int_type(builder)),
            entry("hash", bool_type(builder)),
            entry("bang", bool_type(builder)),
            entry("kids", list_type(object_type(builder, "gnode"))),
            entry("ranged", bool_type(builder)),
            entry("lo", _double(builder)),
            entry("hi", _double(builder)),
        ),
    )
    for field in ["kind", "name"]:
        accessor(builder, statements, "gnode", field, string_type(builder))
    for field in ["min", "max"]:
        accessor(builder, statements, "gnode", field, int_type(builder))
    for field in ["hash", "bang", "ranged"]:
        accessor(builder, statements, "gnode", field, bool_type(builder))
    for field in ["lo", "hi"]:
        accessor(builder, statements, "gnode", field, _double(builder))
    accessor(builder, statements, "gnode", "kids", list_type(object_type(builder, "gnode")))
    # A parse in progress: the tokens and the position.
    define_object(
        builder,
        statements,
        "gp",
        "css syntax parse",
        builder.record(entry("toks", list_type(object_type(builder, "gtok"))), entry("pos", int_type(builder))),
    )
    accessor(builder, statements, "gp", "pos", int_type(builder))
    method(
        builder,
        statements,
        "gp",
        "peek",
        builder.tuple(),
        string_type(builder),
        builder.if_else(
            _less_than(builder, inner_field(builder, "pos"), _length(builder, inner_field(builder, "toks"))),
            _call_method_no_argument(
                builder, _get(builder, inner_field(builder, "toks"), inner_field(builder, "pos")), "kind"
            ),
            builder.string_constant("end"),
        ),
    )
    method(
        builder,
        statements,
        "gp",
        "text",
        builder.tuple(),
        string_type(builder),
        _call_method_no_argument(
            builder, _get(builder, inner_field(builder, "toks"), inner_field(builder, "pos")), "text"
        ),
    )
    _void_method(builder, statements, "gp", "adv", builder.tuple(), builder.increment(inner_field(builder, "pos")))
    method(
        builder,
        statements,
        "gp",
        "next_kind",
        builder.tuple(),
        string_type(builder),
        builder.if_else(
            _less_than(
                builder,
                _add(builder, inner_field(builder, "pos"), _integer(builder, 1)),
                _length(builder, inner_field(builder, "toks")),
            ),
            _call_method_no_argument(
                builder,
                _get(
                    builder,
                    inner_field(builder, "toks"),
                    _add(builder, inner_field(builder, "pos"), _integer(builder, 1)),
                ),
                "kind",
            ),
            builder.string_constant("end"),
        ),
    )
    # A match in progress: the syntaxes parsed so far (by table and name) and the types reached without a grammar.
    define_object(
        builder,
        statements,
        "mctx",
        "css match",
        builder.record(
            entry("cache", builder.map_type(string_type(builder), object_type(builder, "gnode"))),
            entry("missing", list_type(string_type(builder))),
        ),
    )
    accessor(
        builder, statements, "mctx", "cache", builder.map_type(string_type(builder), object_type(builder, "gnode"))
    )
    accessor(builder, statements, "mctx", "missing", list_type(string_type(builder)))


# ---- text utilities ----


def _text_functions(builder, statements):
    # codes(s): the bytes of `s` as integers (negative for the bytes of a non-ASCII character)
    _implement_function(
        builder,
        statements,
        "codes",
        string_type(builder),
        builder.list_type(int_type(builder)),
        builder.sequence(
            builder.let("out", builder.list_new(int_type(builder))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                push(builder, builder.use("out"), builder.module_builder.as_(builder.use("b"), int_type(builder))),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # slice({cs, from, to}): the text of the codes `cs[from..to)`
    _implement_function(
        builder,
        statements,
        "slice",
        builder.record(
            entry("cs", builder.list_type(int_type(builder))),
            entry("from", int_type(builder)),
            entry("to", int_type(builder)),
        ),
        string_type(builder),
        builder.sequence(
            builder.let("bs", builder.list_new(builder.module_builder.types_byte())),
            builder.let("i", argument(builder, "from")),
            _while(
                builder,
                "sl",
                _less_than(builder, builder.use("i"), argument(builder, "to")),
                push(
                    builder,
                    builder.use("bs"),
                    builder.call_method(
                        _get(builder, argument(builder, "cs"), builder.use("i")),
                        "wrap",
                        builder.module_builder.types_byte(),
                    ),
                ),
                builder.increment(builder.use("i")),
            ),
            builder.return_(_utf8(builder, builder.use("bs"))),
        ),
    )
    # starts({s, prefix})
    _implement_function(
        builder,
        statements,
        "starts",
        builder.record(entry("s", string_type(builder)), entry("prefix", string_type(builder))),
        bool_type(builder),
        builder.sequence(
            builder.let("sc", _call(builder, "codes", argument(builder, "s"))),
            builder.let("pc", _call(builder, "codes", argument(builder, "prefix"))),
            builder.return_(
                and_bool(
                    builder,
                    builder.module_builder.operator_ge(
                        _length(builder, builder.use("sc")), _length(builder, builder.use("pc"))
                    ),
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("cs", builder.use("sc")),
                            entry("from", _integer(builder, 0)),
                            entry("to", _length(builder, builder.use("pc"))),
                        ),
                        argument(builder, "prefix"),
                    ),
                )
            ),
        ),
    )
    # finite(n): neither infinite nor NaN
    _implement_function(
        builder,
        statements,
        "finite",
        _double(builder),
        bool_type(builder),
        builder.sequence(
            builder.return_(
                builder.equal(
                    _subtract(builder, builder.use("arg"), builder.use("arg")),
                    builder.module_builder.as_(builder.number(0), _double(builder)),
                )
            )
        ),
    )
    # fmt(n): a finite number as CSS writes it (an integral value without a fraction, else the shortest text that
    # reads back, its exponent marked `e`)
    _implement_function(
        builder,
        statements,
        "fmt",
        _double(builder),
        string_type(builder),
        builder.sequence(
            builder.let("l", builder.call_method(builder.use("arg"), "trunc", builder.module_builder.types_long())),
            builder.return_(
                builder.if_else(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("l"), "to_float", _double(builder)), builder.use("arg")
                        ),
                        and_bool(
                            builder,
                            _less_than(
                                builder,
                                builder.use("arg"),
                                builder.module_builder.as_(builder.number(1e15), _double(builder)),
                            ),
                            builder.module_builder.operator_gt(
                                builder.use("arg"), builder.module_builder.as_(builder.number(-1e15), _double(builder))
                            ),
                        ),
                    ),
                    builder.to_string(builder.use("l")),
                    builder.call_method(builder.to_string(builder.use("arg")), "toLowerCase", builder.tuple()),
                )
            ),
        ),
    )
    # quoted(s): `s` as a CSS string (double quotes; `"`, `\\` and line breaks escaped)
    _implement_function(
        builder,
        statements,
        "quoted",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("bs", builder.list_new(builder.module_builder.types_byte())),
            builder.let("q", builder.module_builder.as_(_character(builder, '"'), builder.module_builder.types_byte())),
            push(builder, builder.use("bs"), builder.use("q")),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let("n", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.if_else(
                        or_bool(
                            builder,
                            _is_character(builder, builder.use("n"), '"'),
                            _is_character(builder, builder.use("n"), "\\"),
                        ),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("bs"),
                                builder.module_builder.as_(
                                    _character(builder, "\\"), builder.module_builder.types_byte()
                                ),
                            ),
                            push(builder, builder.use("bs"), builder.use("b")),
                        ),
                        builder.if_else(
                            or_bool(
                                builder,
                                _is_character(builder, builder.use("n"), "\n"),
                                _is_character(builder, builder.use("n"), "\r"),
                            ),
                            builder.foreach(
                                builder.call(builder.module_builder.eval_str_utf8(), builder.string("\\a ")),
                                "eb",
                                push(builder, builder.use("bs"), builder.use("eb")),
                            ),
                            push(builder, builder.use("bs"), builder.use("b")),
                        ),
                    ),
                ),
            ),
            push(builder, builder.use("bs"), builder.use("q")),
            builder.return_(_utf8(builder, builder.use("bs"))),
        ),
    )

    # ident_ok(s): `s` is a CSS identifier: a name start (a letter, `_`, a non-ASCII character), or `-` followed by
    # one or by `-`, then name characters (those, digits, `-`)
    def name_start(code):
        return _any(
            builder,
            _between(builder, code, "a", "z"),
            _between(builder, code, "A", "Z"),
            _is_character(builder, code, "_"),
            _less_than(builder, code, builder.number(0)),
        )

    def name_char(code):
        return _any(builder, name_start(code), _between(builder, code, "0", "9"), _is_character(builder, code, "-"))

    _implement_function(
        builder,
        statements,
        "ident_ok",
        string_type(builder),
        bool_type(builder),
        body(
            builder,
            builder.let("cs", _call(builder, "codes", builder.use("arg"))),
            builder.let("n", _length(builder, builder.use("cs"))),
            builder.if_only(
                builder.equal(builder.use("n"), builder.number(0)), return_method(builder, bool_false(builder))
            ),
            builder.let("c0", _get(builder, builder.use("cs"), _integer(builder, 0))),
            builder.let("start", _integer(builder, 1)),
            builder.if_else(
                _is_character(builder, builder.use("c0"), "-"),
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("n"), builder.number(1)), return_method(builder, bool_false(builder))
                    ),
                    builder.let("c1", _get(builder, builder.use("cs"), _integer(builder, 1))),
                    builder.if_only(
                        builder.not_(
                            or_bool(
                                builder, name_start(builder.use("c1")), _is_character(builder, builder.use("c1"), "-")
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.module_builder.set(builder.use("start"), _integer(builder, 2)),
                ),
                builder.if_only(
                    builder.not_(name_start(builder.use("c0"))), return_method(builder, bool_false(builder))
                ),
            ),
            builder.let("i", builder.use("start")),
            _while(
                builder,
                "ic",
                _less_than(builder, builder.use("i"), builder.use("n")),
                builder.if_only(
                    builder.not_(name_char(_get(builder, builder.use("cs"), builder.use("i")))),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.use("i")),
            ),
            builder.return_(bool_true(builder)),
        ),
    )

    # urange_ok(s)
    def hex_digit(code):
        return _any(
            builder,
            _between(builder, code, "0", "9"),
            _between(builder, code, "a", "f"),
            _between(builder, code, "A", "F"),
        )

    _implement_function(
        builder,
        statements,
        "urange_ok",
        string_type(builder),
        bool_type(builder),
        body(
            builder,
            builder.let("cs", _call(builder, "codes", builder.use("arg"))),
            builder.let("n", _length(builder, builder.use("cs"))),
            builder.if_only(
                _less_than(builder, builder.use("n"), _integer(builder, 3)), return_method(builder, bool_false(builder))
            ),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        or_bool(
                            builder,
                            _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 0)), "U"),
                            _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 0)), "u"),
                        ),
                        _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 1)), "+"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            # the first part: digits, then `?`s
            builder.let("i", _integer(builder, 2)),
            builder.let("digits", _integer(builder, 0)),
            builder.let("qs", _integer(builder, 0)),
            _while(
                builder,
                "u1",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("n")),
                    and_bool(
                        builder,
                        builder.equal(builder.use("qs"), _integer(builder, 0)),
                        hex_digit(_get(builder, builder.use("cs"), builder.use("i"))),
                    ),
                ),
                builder.increment(builder.use("digits")),
                builder.increment(builder.use("i")),
            ),
            _while(
                builder,
                "u2",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("n")),
                    _is_character(builder, _get(builder, builder.use("cs"), builder.use("i")), "?"),
                ),
                builder.increment(builder.use("qs")),
                builder.increment(builder.use("i")),
            ),
            builder.let("first", _add(builder, builder.use("digits"), builder.use("qs"))),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("first"), _integer(builder, 0)),
                    builder.module_builder.operator_gt(builder.use("first"), _integer(builder, 6)),
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.equal(builder.use("i"), builder.use("n")), return_method(builder, bool_true(builder))
            ),
            # a range end: only after a first part without `?`s
            builder.if_only(
                or_bool(
                    builder,
                    builder.module_builder.operator_gt(builder.use("qs"), _integer(builder, 0)),
                    builder.not_(_is_character(builder, _get(builder, builder.use("cs"), builder.use("i")), "-")),
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.increment(builder.use("i")),
            builder.let("second", _integer(builder, 0)),
            _while(
                builder,
                "u3",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("n")),
                    hex_digit(_get(builder, builder.use("cs"), builder.use("i"))),
                ),
                builder.increment(builder.use("second")),
                builder.increment(builder.use("i")),
            ),
            builder.return_(
                _all(
                    builder,
                    builder.equal(builder.use("i"), builder.use("n")),
                    builder.module_builder.operator_gt(builder.use("second"), _integer(builder, 0)),
                    builder.module_builder.operator_le(builder.use("second"), _integer(builder, 6)),
                )
            ),
        ),
    )
    # replace({s, part, with}): `s` with every `part` replaced by `with`
    _implement_function(
        builder,
        statements,
        "replace",
        builder.record(
            entry("s", string_type(builder)), entry("part", string_type(builder)), entry("with", string_type(builder))
        ),
        string_type(builder),
        builder.sequence(
            builder.let("sc", _call(builder, "codes", argument(builder, "s"))),
            builder.let("pn", _length(builder, _call(builder, "codes", argument(builder, "part")))),
            builder.let("out", builder.string_list()),
            builder.let("i", _integer(builder, 0)),
            builder.let("from", _integer(builder, 0)),
            _while(
                builder,
                "rp",
                builder.module_builder.operator_le(
                    _add(builder, builder.use("i"), builder.use("pn")), _length(builder, builder.use("sc"))
                ),
                builder.if_else(
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("cs", builder.use("sc")),
                            entry("from", builder.use("i")),
                            entry("to", _add(builder, builder.use("i"), builder.use("pn"))),
                        ),
                        argument(builder, "part"),
                    ),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("out"),
                            _call_record(
                                builder,
                                "slice",
                                entry("cs", builder.use("sc")),
                                entry("from", builder.use("from")),
                                entry("to", builder.use("i")),
                            ),
                        ),
                        push(builder, builder.use("out"), argument(builder, "with")),
                        builder.module_builder.set(
                            builder.use("i"), _add(builder, builder.use("i"), builder.use("pn"))
                        ),
                        builder.module_builder.set(builder.use("from"), builder.use("i")),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _call_record(
                    builder,
                    "slice",
                    entry("cs", builder.use("sc")),
                    entry("from", builder.use("from")),
                    entry("to", _length(builder, builder.use("sc"))),
                ),
            ),
            builder.return_(builder.join(builder.use("out"), "")),
        ),
    )
    # join(values): components separated by spaces, a `,` delimiter written after the component before it
    _implement_function(
        builder,
        statements,
        "join",
        builder.list_type(object_type(builder, "cval")),
        string_type(builder),
        builder.sequence(
            builder.let("parts", builder.string_list()),
            builder.foreach(
                builder.use("arg"),
                "c",
                builder.sequence(
                    builder.let("tx", _call_method_no_argument(builder, builder.use("c"), "text")),
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(
                                _call_method_no_argument(builder, builder.use("c"), "kind"), builder.string("delim")
                            ),
                            and_bool(
                                builder,
                                builder.equal(
                                    _call_method_no_argument(builder, builder.use("c"), "name"), builder.string(",")
                                ),
                                builder.module_builder.operator_gt(
                                    _length(builder, builder.use("parts")), _integer(builder, 0)
                                ),
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "last", _subtract(builder, _length(builder, builder.use("parts")), _integer(builder, 1))
                            ),
                            builder.call_method(
                                builder.use("parts"),
                                "set",
                                builder.tuple(
                                    builder.use("last"),
                                    builder.concatenate(
                                        _get(builder, builder.use("parts"), builder.use("last")), builder.string(",")
                                    ),
                                ),
                            ),
                        ),
                        push(builder, builder.use("parts"), builder.use("tx")),
                    ),
                ),
            ),
            builder.return_(builder.join(builder.use("parts"), " ")),
        ),
    )


# ---- component values ----


def _component_value(builder, kind, text, number=None, unit=None, name=None, arguments=None):
    return construct(
        builder,
        "cval",
        entry("kind", kind),
        entry("text", text),
        entry("num", builder.module_builder.as_(builder.number(0), _double(builder)) if number is None else number),
        entry("unit", builder.string_constant("") if unit is None else unit),
        entry("name", builder.string_constant("") if name is None else name),
        entry("args", builder.list_new(lowered_object_type(builder, "cval")) if arguments is None else arguments),
    )


def _value_functions(builder, statements):
    loc_field = entry("loc", _loc_type(builder))
    finite_check = builder.if_only(
        builder.not_(_call(builder, "finite", argument(builder, "n"))),
        _fail(builder, argument(builder, "loc"), builder.string("css: a CSS number must be finite")),
    )
    # mk_num({n, int, loc}): a number (an integer when `int`)
    _implement_function(
        builder,
        statements,
        "mk_num",
        builder.record(entry("n", _double(builder)), entry("int", bool_type(builder)), loc_field),
        object_type(builder, "cval"),
        builder.sequence(
            finite_check,
            builder.return_(
                _component_value(
                    builder,
                    builder.if_else(
                        argument(builder, "int"), builder.string_constant("integer"), builder.string_constant("number")
                    ),
                    _call(builder, "fmt", argument(builder, "n")),
                    number=argument(builder, "n"),
                )
            ),
        ),
    )
    # mk_dim({n, unit, loc}): a dimension, a percentage for the unit `%`
    _implement_function(
        builder,
        statements,
        "mk_dim",
        builder.record(entry("n", _double(builder)), entry("unit", string_type(builder)), loc_field),
        object_type(builder, "cval"),
        builder.sequence(
            finite_check,
            builder.return_(
                _component_value(
                    builder,
                    builder.if_else(
                        builder.equal(argument(builder, "unit"), builder.string("%")),
                        builder.string_constant("percentage"),
                        builder.string_constant("dimension"),
                    ),
                    builder.concatenate(_call(builder, "fmt", argument(builder, "n")), argument(builder, "unit")),
                    number=argument(builder, "n"),
                    unit=argument(builder, "unit"),
                )
            ),
        ),
    )
    # mk_text({cat, s, loc}): a component of a text category (ident, str, url, hex, delim) from its text
    _implement_function(
        builder,
        statements,
        "mk_text",
        builder.record(entry("cat", string_type(builder)), entry("s", string_type(builder)), loc_field),
        object_type(builder, "cval"),
        body(
            builder,
            builder.let("s", argument(builder, "s")),
            builder.if_only(
                builder.equal(argument(builder, "cat"), builder.string("ident")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(_call(builder, "ident_ok", builder.use("s"))),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(builder.string("css: not a CSS identifier: "), builder.use("s")),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("ident"), builder.use("s"), name=builder.use("s")
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "cat"), builder.string("str")),
                return_method(
                    builder,
                    _component_value(
                        builder,
                        builder.string_constant("string"),
                        _call(builder, "quoted", builder.use("s")),
                        name=builder.use("s"),
                    ),
                ),
            ),
            # a URL is the function `url(<string>)`, matched by the spec's `<url>` (`<url()> | <src()>`)
            builder.if_only(
                builder.equal(argument(builder, "cat"), builder.string("url")),
                return_method(
                    builder,
                    _component_value(
                        builder,
                        builder.string_constant("function"),
                        builder.concatenate(
                            builder.string("url("), _call(builder, "quoted", builder.use("s")), builder.string(")")
                        ),
                        name=builder.string_constant("url"),
                        arguments=builder.list_new(
                            lowered_object_type(builder, "cval"),
                            _component_value(
                                builder,
                                builder.string_constant("string"),
                                _call(builder, "quoted", builder.use("s")),
                                name=builder.use("s"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "cat"), builder.string("hex")),
                builder.sequence(
                    builder.let("cs", _call(builder, "codes", builder.use("s"))),
                    builder.let("n", _length(builder, builder.use("cs"))),
                    builder.let(
                        "ok",
                        and_bool(
                            builder,
                            _any(
                                builder,
                                *[builder.equal(builder.use("n"), builder.number(length)) for length in (4, 5, 7, 9)],
                            ),
                            _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 0)), "#"),
                        ),
                    ),
                    builder.let("i", _integer(builder, 1)),
                    _while(
                        builder,
                        "hx",
                        and_bool(builder, builder.use("ok"), _less_than(builder, builder.use("i"), builder.use("n"))),
                        builder.let("c", _get(builder, builder.use("cs"), builder.use("i"))),
                        builder.if_only(
                            builder.not_(
                                _any(
                                    builder,
                                    _between(builder, builder.use("c"), "0", "9"),
                                    _between(builder, builder.use("c"), "a", "f"),
                                    _between(builder, builder.use("c"), "A", "F"),
                                )
                            ),
                            builder.module_builder.set(builder.use("ok"), bool_false(builder)),
                        ),
                        builder.increment(builder.use("i")),
                    ),
                    builder.if_only(
                        builder.not_(builder.use("ok")),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("css: not a hex color (#rgb, #rgba, #rrggbb, #rrggbbaa): "),
                                builder.use("s"),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("hex"), builder.use("s"), name=builder.use("s")
                        ),
                    ),
                ),
            ),
            # an ID (`#name`) or an at-keyword (`@name`): the sign, then an identifier
            *[
                builder.if_only(
                    builder.equal(argument(builder, "cat"), builder.string(cat)),
                    builder.sequence(
                        builder.let("cs", _call(builder, "codes", builder.use("s"))),
                        builder.if_only(
                            builder.not_(
                                and_bool(
                                    builder,
                                    and_bool(
                                        builder,
                                        builder.module_builder.operator_gt(
                                            _length(builder, builder.use("cs")), _integer(builder, 1)
                                        ),
                                        _is_character(
                                            builder, _get(builder, builder.use("cs"), _integer(builder, 0)), sign
                                        ),
                                    ),
                                    _call(
                                        builder,
                                        "ident_ok",
                                        _call_record(
                                            builder,
                                            "slice",
                                            entry("cs", builder.use("cs")),
                                            entry("from", _integer(builder, 1)),
                                            entry("to", _length(builder, builder.use("cs"))),
                                        ),
                                    ),
                                )
                            ),
                            _fail(
                                builder,
                                argument(builder, "loc"),
                                builder.concatenate(builder.string("css: not " + what + ": "), builder.use("s")),
                            ),
                        ),
                        return_method(
                            builder,
                            _component_value(
                                builder, builder.string_constant(kind), builder.use("s"), name=builder.use("s")
                            ),
                        ),
                    ),
                )
                for cat, sign, kind, what in [
                    ("id", "#", "hash", "an ID (#name)"),
                    ("at_keyword", "@", "at-keyword", "an at-keyword (@name)"),
                ]
            ],
            # a unicode range: `U+` then 1-6 hex digits, trailing `?`s standing for any digit, or a second
            # 1-6 digits after a `-`
            builder.if_only(
                builder.equal(argument(builder, "cat"), builder.string("urange")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(_call(builder, "urange_ok", builder.use("s"))),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("css: not a unicode range (U+0-7F, U+4??): "), builder.use("s")
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("urange"), builder.use("s"), name=builder.use("s")
                        ),
                    ),
                ),
            ),
            # a delimiter
            builder.if_only(
                builder.not_(_string_equal_any(builder, builder.use("s"), DELIMITERS)),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS delimiter: "), builder.use("s")),
                ),
            ),
            builder.return_(
                _component_value(builder, builder.string_constant("delim"), builder.use("s"), name=builder.use("s"))
            ),
        ),
    )
    # fn_loc({name, args, loc}): the function value `name(args)`
    _implement_function(
        builder,
        statements,
        "fn_loc",
        builder.record(
            entry("name", string_type(builder)),
            entry("args", builder.list_type(object_type(builder, "cval"))),
            loc_field,
        ),
        object_type(builder, "cval"),
        builder.sequence(
            builder.if_only(
                builder.not_(_call(builder, "ident_ok", argument(builder, "name"))),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS function name: "), argument(builder, "name")),
                ),
            ),
            builder.return_(
                _component_value(
                    builder,
                    builder.string_constant("function"),
                    builder.concatenate(
                        argument(builder, "name"),
                        builder.string("("),
                        _call(builder, "join", argument(builder, "args")),
                        builder.string(")"),
                    ),
                    name=argument(builder, "name"),
                    arguments=argument(builder, "args"),
                )
            ),
        ),
    )
    # parens(args): the block `(args)`
    _implement_function(
        builder,
        statements,
        "parens",
        builder.list_type(object_type(builder, "cval")),
        object_type(builder, "cval"),
        builder.sequence(
            builder.return_(
                _component_value(
                    builder,
                    builder.string_constant("block"),
                    builder.concatenate(
                        builder.string("("), _call(builder, "join", builder.use("arg")), builder.string(")")
                    ),
                    arguments=builder.use("arg"),
                )
            )
        ),
    )


# ---- the value definition syntax: lexing and parsing ----


def _syntax_token(builder, kind, text):
    return construct(builder, "gtok", entry("kind", kind), entry("text", text))


def _syntax_functions(builder, statements):
    codes = builder.use("cs")

    def code_at(i):
        return _get(builder, codes, i)

    codes_length = _length(builder, codes)

    def word_char(code):
        return _any(
            builder,
            _between(builder, code, "a", "z"),
            _between(builder, code, "A", "Z"),
            _between(builder, code, "0", "9"),
            _is_character(builder, code, "-"),
            _is_character(builder, code, "_"),
        )

    def token(kind, text):
        return push(builder, builder.use("out"), _syntax_token(builder, builder.string_constant(kind), text))

    def text_to(end):
        return _call_record(builder, "slice", entry("cs", codes), entry("from", builder.use("i")), entry("to", end))

    # glex(s): the tokens of a syntax text: `<...>` references (kind `ref`, the text inside the brackets, nested
    # brackets kept), `word(` (kind `func`, the name), words (`word`: keywords, numbers with units), `'x'` quoted
    # literals and other single characters (`sym`: delimiters), and the combinators `||`, `&&` (`sym`)
    _implement_function(
        builder,
        statements,
        "glex",
        string_type(builder),
        builder.list_type(object_type(builder, "gtok")),
        builder.sequence(
            builder.let("cs", _call(builder, "codes", builder.use("arg"))),
            builder.let("out", builder.list_new(lowered_object_type(builder, "gtok"))),
            builder.let("i", _integer(builder, 0)),
            _while(
                builder,
                "lx",
                _less_than(builder, builder.use("i"), codes_length),
                builder.let("c", code_at(builder.use("i"))),
                builder.if_else(
                    _any(
                        builder,
                        _is_character(builder, builder.use("c"), " "),
                        _is_character(builder, builder.use("c"), "\n"),
                        _is_character(builder, builder.use("c"), "\t"),
                    ),
                    builder.increment(builder.use("i")),
                    builder.if_else(
                        _is_character(builder, builder.use("c"), "<"),
                        builder.sequence(
                            builder.let("dep", _integer(builder, 1)),
                            builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                            _while(
                                builder,
                                "lr",
                                and_bool(
                                    builder,
                                    _less_than(builder, builder.use("j"), codes_length),
                                    builder.module_builder.operator_gt(builder.use("dep"), _integer(builder, 0)),
                                ),
                                builder.if_only(
                                    _is_character(builder, code_at(builder.use("j")), "<"),
                                    builder.increment(builder.use("dep")),
                                ),
                                builder.if_only(
                                    _is_character(builder, code_at(builder.use("j")), ">"),
                                    builder.module_builder.set(
                                        builder.use("dep"), _subtract(builder, builder.use("dep"), _integer(builder, 1))
                                    ),
                                ),
                                builder.increment(builder.use("j")),
                            ),
                            token(
                                "ref",
                                _call_record(
                                    builder,
                                    "slice",
                                    entry("cs", codes),
                                    entry("from", _add(builder, builder.use("i"), _integer(builder, 1))),
                                    entry("to", _subtract(builder, builder.use("j"), _integer(builder, 1))),
                                ),
                            ),
                            builder.module_builder.set(builder.use("i"), builder.use("j")),
                        ),
                        builder.if_else(
                            _is_character(builder, builder.use("c"), "'"),
                            builder.sequence(
                                builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                                _while(
                                    builder,
                                    "lq",
                                    and_bool(
                                        builder,
                                        _less_than(builder, builder.use("j"), codes_length),
                                        builder.not_(_is_character(builder, code_at(builder.use("j")), "'")),
                                    ),
                                    builder.increment(builder.use("j")),
                                ),
                                token(
                                    "sym",
                                    _call_record(
                                        builder,
                                        "slice",
                                        entry("cs", codes),
                                        entry("from", _add(builder, builder.use("i"), _integer(builder, 1))),
                                        entry("to", builder.use("j")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.use("i"), _add(builder, builder.use("j"), _integer(builder, 1))
                                ),
                            ),
                            builder.if_else(
                                _any(
                                    builder,
                                    word_char(builder.use("c")),
                                    _is_character(builder, builder.use("c"), "@"),
                                    _is_character(builder, builder.use("c"), "."),
                                    builder.module_builder.operator_lt(builder.use("c"), builder.number(0)),
                                ),
                                builder.sequence(
                                    builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                                    _while(
                                        builder,
                                        "lw",
                                        and_bool(
                                            builder,
                                            _less_than(builder, builder.use("j"), codes_length),
                                            _any(
                                                builder,
                                                word_char(code_at(builder.use("j"))),
                                                _is_character(builder, code_at(builder.use("j")), "."),
                                                _less_than(builder, code_at(builder.use("j")), builder.number(0)),
                                            ),
                                        ),
                                        builder.increment(builder.use("j")),
                                    ),
                                    builder.if_else(
                                        and_bool(
                                            builder,
                                            _less_than(builder, builder.use("j"), codes_length),
                                            _is_character(builder, code_at(builder.use("j")), "("),
                                        ),
                                        builder.sequence(
                                            token("func", text_to(builder.use("j"))),
                                            builder.module_builder.set(
                                                builder.use("i"), _add(builder, builder.use("j"), _integer(builder, 1))
                                            ),
                                        ),
                                        builder.sequence(
                                            token("word", text_to(builder.use("j"))),
                                            builder.module_builder.set(builder.use("i"), builder.use("j")),
                                        ),
                                    ),
                                ),
                                builder.if_else(
                                    and_bool(
                                        builder,
                                        _less_than(
                                            builder, _add(builder, builder.use("i"), _integer(builder, 1)), codes_length
                                        ),
                                        or_bool(
                                            builder,
                                            and_bool(
                                                builder,
                                                _is_character(builder, builder.use("c"), "|"),
                                                _is_character(
                                                    builder,
                                                    code_at(_add(builder, builder.use("i"), _integer(builder, 1))),
                                                    "|",
                                                ),
                                            ),
                                            and_bool(
                                                builder,
                                                _is_character(builder, builder.use("c"), "&"),
                                                _is_character(
                                                    builder,
                                                    code_at(_add(builder, builder.use("i"), _integer(builder, 1))),
                                                    "&",
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.sequence(
                                        token("sym", text_to(_add(builder, builder.use("i"), _integer(builder, 2)))),
                                        builder.module_builder.set(
                                            builder.use("i"), _add(builder, builder.use("i"), _integer(builder, 2))
                                        ),
                                    ),
                                    builder.sequence(
                                        token("sym", text_to(_add(builder, builder.use("i"), _integer(builder, 1)))),
                                        builder.increment(builder.use("i")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )

    def syntax_node(kind, name, kids, min_=1, max_=1, ranged=None):
        low, high, ranged_flag = (
            (
                builder.module_builder.as_(builder.number(0), _double(builder)),
                builder.module_builder.as_(builder.number(0), _double(builder)),
                bool_false(builder),
            )
            if ranged is None
            else ranged
        )
        return construct(
            builder,
            "gnode",
            entry("kind", kind),
            entry("name", name),
            entry("min", _integer(builder, min_) if isinstance(min_, int) else min_),
            entry("max", _integer(builder, max_) if isinstance(max_, int) else max_),
            entry("hash", bool_false(builder)),
            entry("bang", bool_false(builder)),
            entry("kids", kids),
            entry("ranged", ranged_flag),
            entry("lo", low),
            entry("hi", high),
        )

    def syntax_node_with(node, **over):
        fields = {}
        for field in ["kind", "name", "min", "max", "hash", "bang", "kids", "ranged", "lo", "hi"]:
            fields[field] = over[field] if field in over else _call_method_no_argument(builder, node, field)
        return construct(builder, "gnode", *[entry(field, value) for field, value in fields.items()])

    parser = builder.use("arg")
    peek = _call_method_no_argument(builder, parser, "peek")
    text = _call_method_no_argument(builder, parser, "text")
    advance = _call_method_no_argument(builder, parser, "adv")

    def syntax_nodes(*nodes):
        return builder.list_new(lowered_object_type(builder, "gnode"), *nodes)

    def at_symbol(symbol):
        return and_bool(
            builder, builder.equal(peek, builder.string("sym")), builder.equal(text, builder.string(symbol))
        )

    # The combinator levels, loosest first: `|`, `||`, `&&`, juxtaposition. A level of one operand is the operand.
    for name, operator, kind, next_ in [
        ("gp_one", "|", "one", "gp_any"),
        ("gp_any", "||", "any", "gp_all"),
        ("gp_all", "&&", "all", "gp_seq"),
    ]:
        _implement_function(
            builder,
            statements,
            name,
            object_type(builder, "gp"),
            object_type(builder, "gnode"),
            builder.sequence(
                builder.let("kids", syntax_nodes(_call(builder, next_, parser))),
                _while(
                    builder,
                    "lv",
                    at_symbol(operator),
                    advance,
                    push(builder, builder.use("kids"), _call(builder, next_, parser)),
                ),
                builder.return_(
                    builder.if_else(
                        builder.equal(_length(builder, builder.use("kids")), _integer(builder, 1)),
                        _get(builder, builder.use("kids"), _integer(builder, 0)),
                        syntax_node(builder.string_constant(kind), builder.string_constant(""), builder.use("kids")),
                    )
                ),
            ),
        )
    # A term starts at anything but a closing bracket, a combinator or the end.
    term_starts = builder.not_(
        _any(
            builder,
            builder.equal(peek, builder.string("end")),
            at_symbol("]"),
            at_symbol(")"),
            at_symbol("}"),
            at_symbol("|"),
            at_symbol("||"),
            at_symbol("&&"),
        )
    )
    _implement_function(
        builder,
        statements,
        "gp_seq",
        object_type(builder, "gp"),
        object_type(builder, "gnode"),
        builder.sequence(
            builder.let("kids", syntax_nodes()),
            _while(builder, "ls", term_starts, push(builder, builder.use("kids"), _call(builder, "gp_term", parser))),
            builder.return_(
                builder.if_else(
                    builder.equal(_length(builder, builder.use("kids")), _integer(builder, 1)),
                    _get(builder, builder.use("kids"), _integer(builder, 0)),
                    syntax_node(builder.string_constant("seq"), builder.string_constant(""), builder.use("kids")),
                )
            ),
        ),
    )
    # gp_int(gp): a non-negative integer word, or -1 for none (an open bound)
    _implement_function(
        builder,
        statements,
        "gp_int",
        object_type(builder, "gp"),
        int_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(peek, builder.string("word"))), return_method(builder, _integer(builder, -1))
            ),
            builder.let("cs", _call(builder, "codes", text)),
            builder.let("v", _integer(builder, 0)),
            builder.foreach(
                builder.use("cs"),
                "c",
                builder.module_builder.set(
                    builder.use("v"),
                    _add(
                        builder,
                        builder.module_builder.operator_mul(builder.use("v"), _integer(builder, 10)),
                        _subtract(builder, builder.use("c"), _character(builder, "0")),
                    ),
                ),
            ),
            advance,
            builder.return_(builder.use("v")),
        ),
    )

    # A multiplier wraps a node that has one already (`<x>#?`): the outer one applies to the inner repetition.
    def rewrap(minimum, maximum):
        return builder.call_method(
            builder.use("gc"),
            "set",
            builder.tuple(
                _integer(builder, 0),
                builder.if_else(
                    and_bool(
                        builder,
                        builder.equal(
                            _call_method_no_argument(
                                builder, _get(builder, builder.use("gc"), _integer(builder, 0)), "min"
                            ),
                            _integer(builder, 1),
                        ),
                        and_bool(
                            builder,
                            builder.equal(
                                _call_method_no_argument(
                                    builder, _get(builder, builder.use("gc"), _integer(builder, 0)), "max"
                                ),
                                _integer(builder, 1),
                            ),
                            builder.not_(
                                _call_method_no_argument(
                                    builder, _get(builder, builder.use("gc"), _integer(builder, 0)), "hash"
                                )
                            ),
                        ),
                    ),
                    syntax_node_with(_get(builder, builder.use("gc"), _integer(builder, 0)), min=minimum, max=maximum),
                    syntax_node(
                        builder.string_constant("seq"),
                        builder.string_constant(""),
                        syntax_nodes(_get(builder, builder.use("gc"), _integer(builder, 0))),
                        minimum,
                        maximum,
                    ),
                ),
            ),
        )

    # `{` opens a multiplier's bounds when a number follows; otherwise it is a block
    bounds_next = and_bool(
        builder,
        at_symbol("{"),
        builder.equal(_call_method_no_argument(builder, parser, "next_kind"), builder.string("word")),
    )
    _implement_function(
        builder,
        statements,
        "gp_term",
        object_type(builder, "gp"),
        object_type(builder, "gnode"),
        builder.sequence(
            builder.let(
                "gc", builder.list_new(lowered_object_type(builder, "gnode"), _call(builder, "gp_atom", parser))
            ),
            _while(
                builder,
                "lm",
                _any(
                    builder, at_symbol("?"), at_symbol("*"), at_symbol("+"), at_symbol("#"), at_symbol("!"), bounds_next
                ),
                builder.let("m", text),
                advance,
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("?")),
                    rewrap(_integer(builder, 0), _integer(builder, 1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("*")),
                    rewrap(_integer(builder, 0), _integer(builder, -1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("+")),
                    rewrap(_integer(builder, 1), _integer(builder, -1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("!")),
                    builder.call_method(
                        builder.use("gc"),
                        "set",
                        builder.tuple(
                            _integer(builder, 0),
                            syntax_node_with(
                                _get(builder, builder.use("gc"), _integer(builder, 0)), bang=bool_true(builder)
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("#")),
                    builder.sequence(
                        rewrap(_integer(builder, 1), _integer(builder, -1)),
                        builder.call_method(
                            builder.use("gc"),
                            "set",
                            builder.tuple(
                                _integer(builder, 0),
                                syntax_node_with(
                                    _get(builder, builder.use("gc"), _integer(builder, 0)), hash=bool_true(builder)
                                ),
                            ),
                        ),
                        # `#{a,b}`: the comma list's bounds
                        builder.if_only(
                            bounds_next,
                            builder.sequence(
                                advance,
                                builder.let("mn", _call(builder, "gp_int", parser)),
                                builder.let("mx", builder.use("mn")),
                                builder.if_only(
                                    at_symbol(","),
                                    builder.sequence(
                                        advance,
                                        builder.module_builder.set(builder.use("mx"), _call(builder, "gp_int", parser)),
                                    ),
                                ),
                                advance,
                                builder.call_method(
                                    builder.use("gc"),
                                    "set",
                                    builder.tuple(
                                        _integer(builder, 0),
                                        syntax_node_with(
                                            _get(builder, builder.use("gc"), _integer(builder, 0)),
                                            min=builder.use("mn"),
                                            max=builder.use("mx"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("m"), builder.string("{")),
                    builder.sequence(
                        builder.let("mn", _call(builder, "gp_int", parser)),
                        builder.let("mx", builder.use("mn")),
                        builder.if_only(
                            at_symbol(","),
                            builder.sequence(
                                advance, builder.module_builder.set(builder.use("mx"), _call(builder, "gp_int", parser))
                            ),
                        ),
                        advance,
                        rewrap(builder.use("mn"), builder.use("mx")),
                    ),
                ),
            ),
            builder.return_(_get(builder, builder.use("gc"), _integer(builder, 0))),
        ),
    )

    # A group closed by `close`: its node (the empty sequence when nothing is inside).
    def group(close):
        return [
            builder.let(
                "inner",
                builder.if_else(
                    at_symbol(close),
                    syntax_node(builder.string_constant("seq"), builder.string_constant(""), syntax_nodes()),
                    _call(builder, "gp_one", parser),
                ),
            ),
            advance,
        ]

    _implement_function(
        builder,
        statements,
        "gp_atom",
        object_type(builder, "gp"),
        object_type(builder, "gnode"),
        body(
            builder,
            builder.let("k", peek),
            builder.let("tx", text),
            advance,
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("k"), builder.string("sym")),
                    builder.equal(builder.use("tx"), builder.string("[")),
                ),
                builder.sequence(*group("]"), return_method(builder, builder.use("inner"))),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("k"), builder.string("sym")),
                    builder.equal(builder.use("tx"), builder.string("(")),
                ),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("parens"),
                            builder.string_constant(""),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("k"), builder.string("sym")),
                    builder.equal(builder.use("tx"), builder.string("{")),
                ),
                builder.sequence(
                    *group("}"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("curly"),
                            builder.string_constant(""),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("k"), builder.string("func")),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("func"),
                            builder.call_method(builder.use("tx"), "toLowerCase", builder.tuple()),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            # `<function-token> ... )`: any function whose arguments match what is inside
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("k"), builder.string("ref")),
                    builder.equal(builder.use("tx"), builder.string("function-token")),
                ),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("anyfunc"),
                            builder.string_constant(""),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("k"), builder.string("ref")),
                return_method(builder, _call(builder, "gref", builder.use("tx"))),
            ),
            builder.if_only(
                builder.equal(builder.use("k"), builder.string("word")),
                builder.sequence(
                    builder.let("wc", _get(builder, _call(builder, "codes", builder.use("tx")), _integer(builder, 0))),
                    return_method(
                        builder,
                        builder.if_else(
                            or_bool(
                                builder,
                                _between(builder, builder.use("wc"), "0", "9"),
                                _is_character(builder, builder.use("wc"), "-"),
                            ),
                            syntax_node(
                                builder.string_constant("lit"),
                                builder.call_method(builder.use("tx"), "toLowerCase", builder.tuple()),
                                syntax_nodes(),
                            ),
                            syntax_node(
                                builder.string_constant("kw"),
                                builder.call_method(builder.use("tx"), "toLowerCase", builder.tuple()),
                                syntax_nodes(),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(syntax_node(builder.string_constant("delim"), builder.use("tx"), syntax_nodes())),
        ),
    )
    # num_of(s): the number a range bound's text starts with (`0`, `-90deg`, `∞`, `-∞`, `1.5`)
    _implement_function(
        builder,
        statements,
        "num_of",
        string_type(builder),
        _double(builder),
        body(
            builder,
            builder.let("cs", _call(builder, "codes", builder.use("arg"))),
            builder.let("neg", bool_false(builder)),
            builder.let("i", _integer(builder, 0)),
            builder.if_only(
                and_bool(
                    builder,
                    _less_than(builder, _integer(builder, 0), _length(builder, builder.use("cs"))),
                    _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 0)), "-"),
                ),
                builder.sequence(
                    builder.module_builder.set(builder.use("neg"), bool_true(builder)),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.let("v", builder.module_builder.as_(builder.number(0), _double(builder))),
            builder.if_else(
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), _length(builder, builder.use("cs"))),
                    _less_than(builder, _get(builder, builder.use("cs"), builder.use("i")), builder.number(0)),
                ),
                # the one non-ASCII bound is `∞`
                builder.module_builder.set(
                    builder.use("v"),
                    builder.module_builder.operator_div(
                        builder.module_builder.as_(builder.number(1), _double(builder)),
                        builder.module_builder.as_(builder.number(0), _double(builder)),
                    ),
                ),
                builder.sequence(
                    builder.let("scale", builder.module_builder.as_(builder.number(0), _double(builder))),
                    _while(
                        builder,
                        "nd",
                        and_bool(
                            builder,
                            _less_than(builder, builder.use("i"), _length(builder, builder.use("cs"))),
                            or_bool(
                                builder,
                                _between(builder, _get(builder, builder.use("cs"), builder.use("i")), "0", "9"),
                                _is_character(builder, _get(builder, builder.use("cs"), builder.use("i")), "."),
                            ),
                        ),
                        builder.let("c", _get(builder, builder.use("cs"), builder.use("i"))),
                        builder.if_else(
                            _is_character(builder, builder.use("c"), "."),
                            builder.module_builder.set(
                                builder.use("scale"), builder.module_builder.as_(builder.number(1), _double(builder))
                            ),
                            builder.sequence(
                                builder.let(
                                    "dg",
                                    builder.call_method(
                                        _subtract(builder, builder.use("c"), _character(builder, "0")),
                                        "to_float",
                                        _double(builder),
                                    ),
                                ),
                                builder.if_else(
                                    builder.equal(
                                        builder.use("scale"),
                                        builder.module_builder.as_(builder.number(0), _double(builder)),
                                    ),
                                    builder.module_builder.set(
                                        builder.use("v"),
                                        _add(
                                            builder,
                                            builder.module_builder.operator_mul(
                                                builder.use("v"),
                                                builder.module_builder.as_(builder.number(10), _double(builder)),
                                            ),
                                            builder.use("dg"),
                                        ),
                                    ),
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.use("scale"),
                                            builder.module_builder.operator_div(
                                                builder.use("scale"),
                                                builder.module_builder.as_(builder.number(10), _double(builder)),
                                            ),
                                        ),
                                        builder.module_builder.set(
                                            builder.use("v"),
                                            _add(
                                                builder,
                                                builder.use("v"),
                                                builder.module_builder.operator_mul(
                                                    builder.use("dg"), builder.use("scale")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.increment(builder.use("i")),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    builder.use("neg"), builder.module_builder.operator_neg(builder.use("v")), builder.use("v")
                )
            ),
        ),
    )
    # gref(text): the node of a reference's text: `'name'` a property, `name()` a function, `name [lo,hi]` a
    # ranged type, `name` a type
    _implement_function(
        builder,
        statements,
        "gref",
        string_type(builder),
        object_type(builder, "gnode"),
        body(
            builder,
            builder.let("cs", _call(builder, "codes", builder.use("arg"))),
            builder.let("n", _length(builder, builder.use("cs"))),
            builder.if_only(
                _is_character(builder, _get(builder, builder.use("cs"), _integer(builder, 0)), "'"),
                return_method(
                    builder,
                    syntax_node(
                        builder.string_constant("prop"),
                        _call_record(
                            builder,
                            "slice",
                            entry("cs", builder.use("cs")),
                            entry("from", _integer(builder, 1)),
                            entry("to", _subtract(builder, builder.use("n"), _integer(builder, 1))),
                        ),
                        syntax_nodes(),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.module_builder.operator_gt(builder.use("n"), _integer(builder, 2)),
                    _is_character(
                        builder,
                        _get(builder, builder.use("cs"), _subtract(builder, builder.use("n"), _integer(builder, 1))),
                        ")",
                    ),
                ),
                return_method(
                    builder, syntax_node(builder.string_constant("fnref"), builder.use("arg"), syntax_nodes())
                ),
            ),
            # a range: the name, then ` [lo,hi]`
            builder.let("sp", _integer(builder, 0)),
            _while(
                builder,
                "rs",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("sp"), builder.use("n")),
                    builder.not_(_is_character(builder, _get(builder, builder.use("cs"), builder.use("sp")), " ")),
                ),
                builder.increment(builder.use("sp")),
            ),
            builder.if_only(
                builder.equal(builder.use("sp"), builder.use("n")),
                return_method(
                    builder, syntax_node(builder.string_constant("type"), builder.use("arg"), syntax_nodes())
                ),
            ),
            builder.let("cm", builder.use("sp")),
            _while(
                builder,
                "rc",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("cm"), builder.use("n")),
                    builder.not_(_is_character(builder, _get(builder, builder.use("cs"), builder.use("cm")), ",")),
                ),
                builder.increment(builder.use("cm")),
            ),
            builder.let("ob", _add(builder, builder.use("sp"), _integer(builder, 1))),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        _less_than(builder, builder.use("ob"), builder.use("n")),
                        _is_character(builder, _get(builder, builder.use("cs"), builder.use("ob")), "["),
                    )
                ),
                # a parametrized reference (`boolean-expr[ <if-test> ]` has no space before its bracket; any
                # other text with a space) names a type of that whole text
                return_method(
                    builder, syntax_node(builder.string_constant("type"), builder.use("arg"), syntax_nodes())
                ),
            ),
            builder.return_(
                syntax_node(
                    builder.string_constant("type"),
                    _call_record(
                        builder,
                        "slice",
                        entry("cs", builder.use("cs")),
                        entry("from", _integer(builder, 0)),
                        entry("to", builder.use("sp")),
                    ),
                    syntax_nodes(),
                    ranged=(
                        _call(
                            builder,
                            "num_of",
                            _call_record(
                                builder,
                                "slice",
                                entry("cs", builder.use("cs")),
                                entry("from", _add(builder, builder.use("ob"), _integer(builder, 1))),
                                entry("to", builder.use("cm")),
                            ),
                        ),
                        _call(
                            builder,
                            "num_of",
                            _call_record(
                                builder,
                                "slice",
                                entry("cs", builder.use("cs")),
                                entry("from", _add(builder, builder.use("cm"), _integer(builder, 1))),
                                entry("to", _subtract(builder, builder.use("n"), _integer(builder, 1))),
                            ),
                        ),
                        bool_true(builder),
                    ),
                )
            ),
        ),
    )
    # gparse(text): the node of a whole syntax text
    _implement_function(
        builder,
        statements,
        "gparse",
        string_type(builder),
        object_type(builder, "gnode"),
        builder.sequence(
            builder.let(
                "g",
                construct(
                    builder,
                    "gp",
                    entry("toks", _call(builder, "glex", builder.use("arg"))),
                    entry("pos", _integer(builder, 0)),
                ),
            ),
            builder.return_(_call(builder, "gp_one", builder.use("g"))),
        ),
    )


# ---- matching ----


def _match_functions(builder, statements):
    match = argument(builder, "mc")
    syntax_node = argument(builder, "g")
    components = argument(builder, "cs")
    position = argument(builder, "pos")
    context = argument(builder, "ctx")

    def integers(*items):
        return builder.list_new(int_type(builder), *items)

    at_end = builder.not_(_less_than(builder, position, _length(builder, components)))
    component = _get(builder, components, position)

    def match_arguments(**over):
        fields = {"mc": match, "g": syntax_node, "cs": components, "pos": position, "ctx": context}
        fields.update(over)
        return builder.record(*[entry(key, value) for key, value in fields.items()])

    match_type = builder.record(
        entry("mc", object_type(builder, "mctx")),
        entry("g", object_type(builder, "gnode")),
        entry("cs", builder.list_type(object_type(builder, "cval"))),
        entry("pos", int_type(builder)),
        entry("ctx", builder.list_type(string_type(builder))),
    )

    def lowercase(value):
        return builder.call_method(value, "toLowerCase", builder.tuple())

    # extend(out, more): `more`'s positions not in `out` yet
    _implement_function(
        builder,
        statements,
        "extend",
        builder.record(
            entry("out", builder.list_type(int_type(builder))), entry("more", builder.list_type(int_type(builder)))
        ),
        None,
        builder.foreach(
            argument(builder, "more"),
            "m",
            builder.sequence(
                builder.let("seen", bool_false(builder)),
                builder.foreach(
                    argument(builder, "out"),
                    "o",
                    builder.if_only(
                        builder.equal(builder.use("o"), builder.use("m")),
                        builder.module_builder.set(builder.use("seen"), bool_true(builder)),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.use("seen")), push(builder, argument(builder, "out"), builder.use("m"))
                ),
            ),
        ),
    )
    # ctx_in({ctx, name}): the features a match is inside (`ctx`: properties by name, types as `<name>`, functions as
    # `name()`, the at-rule of a descriptor), then `name`
    _implement_function(
        builder,
        statements,
        "ctx_in",
        builder.record(entry("ctx", builder.list_type(string_type(builder))), entry("name", string_type(builder))),
        builder.list_type(string_type(builder)),
        builder.sequence(
            builder.let("out", builder.string_list()),
            builder.foreach(context, "cx", push(builder, builder.use("out"), builder.use("cx"))),
            push(builder, builder.use("out"), argument(builder, "name")),
            builder.return_(builder.use("out")),
        ),
    )
    # scope_fn({name, ctx}): the function table's key for the function `name` (`f()`) inside `ctx`: the definition
    # scoped to the innermost feature of the context that has one, else the unscoped one
    _implement_function(
        builder,
        statements,
        "scope_fn",
        builder.record(entry("name", string_type(builder)), entry("ctx", builder.list_type(string_type(builder)))),
        string_type(builder),
        body(
            builder,
            builder.let("ci", _subtract(builder, _length(builder, context), _integer(builder, 1))),
            _while(
                builder,
                "sc",
                builder.module_builder.operator_ge(builder.use("ci"), _integer(builder, 0)),
                builder.let(
                    "scoped",
                    builder.concatenate(
                        argument(builder, "name"), builder.string(" for "), _get(builder, context, builder.use("ci"))
                    ),
                ),
                builder.if_only(
                    builder.call_method(lower_use(builder, "fns"), "has", builder.use("scoped")),
                    return_method(builder, builder.use("scoped")),
                ),
                builder.module_builder.set(
                    builder.use("ci"), _subtract(builder, builder.use("ci"), _integer(builder, 1))
                ),
            ),
            builder.return_(argument(builder, "name")),
        ),
    )
    # grammar({mc, key, syntax}): the parsed syntax (memoized under `key`)
    _implement_function(
        builder,
        statements,
        "grammar",
        builder.record(
            entry("mc", object_type(builder, "mctx")),
            entry("key", string_type(builder)),
            entry("syntax", string_type(builder)),
        ),
        object_type(builder, "gnode"),
        builder.sequence(
            builder.let("cache", _call_method_no_argument(builder, match, "cache")),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("cache"), "has", argument(builder, "key"))),
                builder.call_method(
                    builder.use("cache"),
                    "put",
                    builder.tuple(argument(builder, "key"), _call(builder, "gparse", argument(builder, "syntax"))),
                ),
            ),
            builder.return_(builder.call_method(builder.use("cache"), "get", argument(builder, "key"))),
        ),
    )
    # by_syntax(args + key, syntax, ctx'): the ends of the syntax text `syntax` from `pos`, its references resolved in
    # the context `ctx'`
    _implement_function(
        builder,
        statements,
        "by_syntax",
        builder.record(
            entry("mc", object_type(builder, "mctx")),
            entry("key", string_type(builder)),
            entry("syntax", string_type(builder)),
            entry("cs", builder.list_type(object_type(builder, "cval"))),
            entry("pos", int_type(builder)),
            entry("ctx", builder.list_type(string_type(builder))),
        ),
        builder.list_type(int_type(builder)),
        builder.sequence(
            builder.return_(
                _call(
                    builder,
                    "ends",
                    match_arguments(
                        g=_call_record(
                            builder,
                            "grammar",
                            entry("mc", match),
                            entry("key", argument(builder, "key")),
                            entry("syntax", argument(builder, "syntax")),
                        )
                    ),
                )
            )
        ),
    )
    # missing(mc, what): a type reached without a grammar, for the error
    _implement_function(
        builder,
        statements,
        "missing",
        builder.record(entry("mc", object_type(builder, "mctx")), entry("what", string_type(builder))),
        None,
        builder.sequence(
            builder.let("ms", _call_method_no_argument(builder, match, "missing")),
            builder.let("seen", bool_false(builder)),
            builder.foreach(
                builder.use("ms"),
                "m",
                builder.if_only(
                    builder.equal(builder.use("m"), argument(builder, "what")),
                    builder.module_builder.set(builder.use("seen"), bool_true(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("seen")), push(builder, builder.use("ms"), argument(builder, "what"))
            ),
        ),
    )
    # ends(m): every position the node `g` (with its multiplier) can end at, matched from `pos`
    _implement_function(
        builder,
        statements,
        "ends",
        match_type,
        builder.list_type(int_type(builder)),
        body(
            builder,
            builder.if_only(
                _all(
                    builder,
                    builder.equal(_call_method_no_argument(builder, syntax_node, "min"), _integer(builder, 1)),
                    builder.equal(_call_method_no_argument(builder, syntax_node, "max"), _integer(builder, 1)),
                    builder.not_(_call_method_no_argument(builder, syntax_node, "bang")),
                ),
                return_method(builder, _call(builder, "single", match_arguments())),
            ),
            builder.let("out", integers()),
            builder.if_only(
                builder.equal(_call_method_no_argument(builder, syntax_node, "min"), _integer(builder, 0)),
                push(builder, builder.use("out"), position),
            ),
            builder.let("cc", builder.list_new(builder.list_type(int_type(builder)), integers(position))),
            builder.let("k", _integer(builder, 0)),
            _while(
                builder,
                "rp",
                builder.module_builder.operator_gt(
                    _length(builder, _get(builder, builder.use("cc"), _integer(builder, 0))), _integer(builder, 0)
                ),
                builder.increment(builder.use("k")),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.module_builder.operator_ge(
                            _call_method_no_argument(builder, syntax_node, "max"), _integer(builder, 0)
                        ),
                        builder.module_builder.operator_gt(
                            builder.use("k"), _call_method_no_argument(builder, syntax_node, "max")
                        ),
                    ),
                    builder.module_builder.return_label("rp"),
                ),
                builder.let("nxt", integers()),
                builder.foreach(
                    _get(builder, builder.use("cc"), _integer(builder, 0)),
                    "cp",
                    builder.sequence(
                        builder.let("q", builder.use("cp")),
                        builder.let("go", bool_true(builder)),
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.module_builder.operator_gt(builder.use("k"), _integer(builder, 1)),
                                _call_method_no_argument(builder, syntax_node, "hash"),
                            ),
                            builder.if_else(
                                and_bool(
                                    builder,
                                    _less_than(builder, builder.use("cp"), _length(builder, components)),
                                    and_bool(
                                        builder,
                                        builder.equal(
                                            _call_method_no_argument(
                                                builder, _get(builder, components, builder.use("cp")), "kind"
                                            ),
                                            builder.string("delim"),
                                        ),
                                        builder.equal(
                                            _call_method_no_argument(
                                                builder, _get(builder, components, builder.use("cp")), "name"
                                            ),
                                            builder.string(","),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.use("q")),
                                builder.module_builder.set(builder.use("go"), bool_false(builder)),
                            ),
                        ),
                        builder.if_only(
                            builder.use("go"),
                            builder.foreach(
                                _call(builder, "single", match_arguments(pos=builder.use("q"))),
                                "r",
                                # a repetition after the first must move on, or it would repeat forever
                                builder.if_only(
                                    or_bool(
                                        builder,
                                        builder.equal(builder.use("k"), _integer(builder, 1)),
                                        builder.module_builder.operator_gt(builder.use("r"), builder.use("cp")),
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("nxt")),
                                        entry("more", integers(builder.use("r"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_ge(
                        builder.use("k"), _call_method_no_argument(builder, syntax_node, "min")
                    ),
                    _call_record(
                        builder, "extend", entry("out", builder.use("out")), entry("more", builder.use("nxt"))
                    ),
                ),
                builder.call_method(builder.use("cc"), "set", builder.tuple(_integer(builder, 0), builder.use("nxt"))),
            ),
            builder.if_only(
                _call_method_no_argument(builder, syntax_node, "bang"),
                builder.sequence(
                    builder.let("kept", integers()),
                    builder.foreach(
                        builder.use("out"),
                        "o",
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("o"), position)),
                            push(builder, builder.use("kept"), builder.use("o")),
                        ),
                    ),
                    return_method(builder, builder.use("kept")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # perm({mc, gs, cs, pos, ctx, all}): the ends of the `||` (some, any order) or `&&` (all, any order) of `gs`
    _implement_function(
        builder,
        statements,
        "perm",
        builder.record(
            entry("mc", object_type(builder, "mctx")),
            entry("gs", builder.list_type(object_type(builder, "gnode"))),
            entry("cs", builder.list_type(object_type(builder, "cval"))),
            entry("pos", int_type(builder)),
            entry("ctx", builder.list_type(string_type(builder))),
            entry("all", bool_type(builder)),
        ),
        builder.list_type(int_type(builder)),
        builder.sequence(
            builder.let("out", integers()),
            builder.let("gi", _integer(builder, 0)),
            builder.foreach(
                argument(builder, "gs"),
                "gk",
                builder.sequence(
                    builder.let("rest", builder.list_new(lowered_object_type(builder, "gnode"))),
                    builder.let("gj", _integer(builder, 0)),
                    builder.foreach(
                        argument(builder, "gs"),
                        "go",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.equal(builder.use("gj"), builder.use("gi"))),
                                push(builder, builder.use("rest"), builder.use("go")),
                            ),
                            builder.increment(builder.use("gj")),
                        ),
                    ),
                    # an operand may match nothing (`only?`): each step takes one operand out, so the walk ends
                    builder.foreach(
                        _call(builder, "ends", match_arguments(g=builder.use("gk"))),
                        "r",
                        builder.sequence(
                            builder.sequence(
                                builder.if_only(
                                    builder.if_else(
                                        argument(builder, "all"),
                                        builder.equal(_length(builder, builder.use("rest")), _integer(builder, 0)),
                                        builder.module_builder.operator_gt(builder.use("r"), position),
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("out")),
                                        entry("more", integers(builder.use("r"))),
                                    ),
                                ),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        _length(builder, builder.use("rest")), _integer(builder, 0)
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("out")),
                                        entry(
                                            "more",
                                            _call_record(
                                                builder,
                                                "perm",
                                                entry("mc", match),
                                                entry("gs", builder.use("rest")),
                                                entry("cs", components),
                                                entry("pos", builder.use("r")),
                                                entry("ctx", context),
                                                entry("all", argument(builder, "all")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("gi")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # inner({mc, g, args, ctx}): whether the block or function arguments `args` match `g`'s inner node whole
    _implement_function(
        builder,
        statements,
        "inner",
        builder.record(
            entry("mc", object_type(builder, "mctx")),
            entry("g", object_type(builder, "gnode")),
            entry("args", builder.list_type(object_type(builder, "cval"))),
            entry("ctx", builder.list_type(string_type(builder))),
        ),
        bool_type(builder),
        builder.sequence(
            builder.let("ok", bool_false(builder)),
            builder.foreach(
                _call(
                    builder,
                    "ends",
                    match_arguments(
                        g=_get(builder, _call_method_no_argument(builder, syntax_node, "kids"), _integer(builder, 0)),
                        cs=argument(builder, "args"),
                        pos=_integer(builder, 0),
                    ),
                ),
                "r",
                builder.if_only(
                    builder.equal(builder.use("r"), _length(builder, argument(builder, "args"))),
                    builder.module_builder.set(builder.use("ok"), bool_true(builder)),
                ),
            ),
            builder.return_(builder.use("ok")),
        ),
    )
    one = integers(_add(builder, position, _integer(builder, 1)))
    kind_of_component = _call_method_no_argument(builder, builder.use("c"), "kind")

    def in_range():
        return or_bool(
            builder,
            builder.not_(_call_method_no_argument(builder, syntax_node, "ranged")),
            and_bool(
                builder,
                builder.module_builder.operator_ge(
                    _call_method_no_argument(builder, builder.use("c"), "num"),
                    _call_method_no_argument(builder, syntax_node, "lo"),
                ),
                builder.module_builder.operator_le(
                    _call_method_no_argument(builder, builder.use("c"), "num"),
                    _call_method_no_argument(builder, syntax_node, "hi"),
                ),
            ),
        )

    numeric_cases = []
    for name, (kinds, category, zero) in NUMERIC_TYPES.items():
        condition = _string_equal_any(builder, kind_of_component, kinds) if kinds else bool_false(builder)
        if category is not None:
            condition = and_bool(
                builder,
                condition,
                and_bool(
                    builder,
                    builder.call_method(
                        lower_use(builder, "unit_cat"),
                        "has",
                        _call_method_no_argument(builder, builder.use("c"), "unit"),
                    ),
                    builder.equal(
                        builder.call_method(
                            lower_use(builder, "unit_cat"),
                            "get",
                            _call_method_no_argument(builder, builder.use("c"), "unit"),
                        ),
                        builder.string(category),
                    ),
                ),
            )
        if zero:
            condition = or_bool(
                builder,
                condition,
                and_bool(
                    builder,
                    _string_equal_any(builder, kind_of_component, ["number", "integer"]),
                    builder.equal(
                        _call_method_no_argument(builder, builder.use("c"), "num"),
                        builder.module_builder.as_(builder.number(0), _double(builder)),
                    ),
                ),
            )
        numeric_cases.append((name, condition))
    # single(m): the ends of `g` itself (no multiplier) from `pos`
    _implement_function(
        builder,
        statements,
        "single",
        match_type,
        builder.list_type(int_type(builder)),
        body(
            builder,
            builder.let("gk", _call_method_no_argument(builder, syntax_node, "kind")),
            builder.let("gn", _call_method_no_argument(builder, syntax_node, "name")),
            # A sequence: a comma of the grammar is omitted when every term before it matched nothing (it stays at
            # the start), or when every term after it does (the positions in `qc`, which only empty matches keep);
            # adjacent commas, the terms between them empty, are one (css-values-4 2.6).
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("seq")),
                builder.sequence(
                    builder.let("pc", builder.list_new(builder.list_type(int_type(builder)), integers(position))),
                    builder.let("qc", builder.list_new(builder.list_type(int_type(builder)), integers())),
                    builder.foreach(
                        _call_method_no_argument(builder, syntax_node, "kids"),
                        "kid",
                        builder.sequence(
                            builder.let("nps", integers()),
                            builder.let("nqs", integers()),
                            builder.if_else(
                                _all(
                                    builder,
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("kid"), "kind"),
                                        builder.string("delim"),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("kid"), "name"),
                                        builder.string(","),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("kid"), "min"),
                                        _integer(builder, 1),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("kid"), "max"),
                                        _integer(builder, 1),
                                    ),
                                ),
                                builder.sequence(
                                    builder.foreach(
                                        _get(builder, builder.use("pc"), _integer(builder, 0)),
                                        "pp",
                                        builder.if_else(
                                            builder.equal(builder.use("pp"), position),
                                            _call_record(
                                                builder,
                                                "extend",
                                                entry("out", builder.use("nps")),
                                                entry("more", integers(builder.use("pp"))),
                                            ),
                                            builder.sequence(
                                                _call_record(
                                                    builder,
                                                    "extend",
                                                    entry("out", builder.use("nqs")),
                                                    entry("more", integers(builder.use("pp"))),
                                                ),
                                                builder.if_only(
                                                    _all(
                                                        builder,
                                                        _less_than(
                                                            builder, builder.use("pp"), _length(builder, components)
                                                        ),
                                                        builder.equal(
                                                            _call_method_no_argument(
                                                                builder,
                                                                _get(builder, components, builder.use("pp")),
                                                                "kind",
                                                            ),
                                                            builder.string("delim"),
                                                        ),
                                                        builder.equal(
                                                            _call_method_no_argument(
                                                                builder,
                                                                _get(builder, components, builder.use("pp")),
                                                                "name",
                                                            ),
                                                            builder.string(","),
                                                        ),
                                                    ),
                                                    _call_record(
                                                        builder,
                                                        "extend",
                                                        entry("out", builder.use("nps")),
                                                        entry(
                                                            "more",
                                                            integers(
                                                                _add(builder, builder.use("pp"), _integer(builder, 1))
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("nqs")),
                                        entry("more", _get(builder, builder.use("qc"), _integer(builder, 0))),
                                    ),
                                ),
                                builder.sequence(
                                    builder.foreach(
                                        _get(builder, builder.use("pc"), _integer(builder, 0)),
                                        "pp",
                                        _call_record(
                                            builder,
                                            "extend",
                                            entry("out", builder.use("nps")),
                                            entry(
                                                "more",
                                                _call(
                                                    builder,
                                                    "ends",
                                                    match_arguments(g=builder.use("kid"), pos=builder.use("pp")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        _get(builder, builder.use("qc"), _integer(builder, 0)),
                                        "qq",
                                        builder.foreach(
                                            _call(
                                                builder,
                                                "ends",
                                                match_arguments(g=builder.use("kid"), pos=builder.use("qq")),
                                            ),
                                            "qr",
                                            builder.if_only(
                                                builder.equal(builder.use("qr"), builder.use("qq")),
                                                _call_record(
                                                    builder,
                                                    "extend",
                                                    entry("out", builder.use("nqs")),
                                                    entry("more", integers(builder.use("qq"))),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("pc"), "set", builder.tuple(_integer(builder, 0), builder.use("nps"))
                            ),
                            builder.call_method(
                                builder.use("qc"), "set", builder.tuple(_integer(builder, 0), builder.use("nqs"))
                            ),
                        ),
                    ),
                    builder.let("all_ends", _get(builder, builder.use("pc"), _integer(builder, 0))),
                    _call_record(
                        builder,
                        "extend",
                        entry("out", builder.use("all_ends")),
                        entry("more", _get(builder, builder.use("qc"), _integer(builder, 0))),
                    ),
                    return_method(builder, builder.use("all_ends")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("one")),
                builder.sequence(
                    builder.let("os", integers()),
                    builder.foreach(
                        _call_method_no_argument(builder, syntax_node, "kids"),
                        "kid",
                        _call_record(
                            builder,
                            "extend",
                            entry("out", builder.use("os")),
                            entry("more", _call(builder, "ends", match_arguments(g=builder.use("kid")))),
                        ),
                    ),
                    return_method(builder, builder.use("os")),
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("gk"), builder.string("any")),
                    builder.equal(builder.use("gk"), builder.string("all")),
                ),
                return_method(
                    builder,
                    _call_record(
                        builder,
                        "perm",
                        entry("mc", match),
                        entry("gs", _call_method_no_argument(builder, syntax_node, "kids")),
                        entry("cs", components),
                        entry("pos", position),
                        entry("ctx", context),
                        entry("all", builder.equal(builder.use("gk"), builder.string("all"))),
                    ),
                ),
            ),
            # a property's syntax
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("prop")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.call_method(lower_use(builder, "props"), "has", builder.use("gn"))),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("mc", match),
                                entry(
                                    "what",
                                    builder.concatenate(builder.string("<'"), builder.use("gn"), builder.string("'>")),
                                ),
                            ),
                            return_method(builder, integers()),
                        ),
                    ),
                    return_method(
                        builder,
                        _call_record(
                            builder,
                            "by_syntax",
                            entry("mc", match),
                            entry("key", builder.concatenate(builder.string("p "), builder.use("gn"))),
                            entry("syntax", builder.call_method(lower_use(builder, "props"), "get", builder.use("gn"))),
                            entry("cs", components),
                            entry("pos", position),
                            entry(
                                "ctx",
                                _call_record(
                                    builder, "ctx_in", entry("ctx", context), entry("name", builder.use("gn"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # a function's syntax: the one scoped to the context, else the unscoped one
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("fnref")),
                builder.sequence(
                    builder.let(
                        "fk", _call_record(builder, "scope_fn", entry("name", builder.use("gn")), entry("ctx", context))
                    ),
                    builder.if_only(
                        builder.not_(builder.call_method(lower_use(builder, "fns"), "has", builder.use("fk"))),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("mc", match),
                                entry(
                                    "what",
                                    builder.concatenate(builder.string("<"), builder.use("gn"), builder.string(">")),
                                ),
                            ),
                            return_method(builder, integers()),
                        ),
                    ),
                    return_method(
                        builder,
                        _call_record(
                            builder,
                            "by_syntax",
                            entry("mc", match),
                            entry("key", builder.concatenate(builder.string("f "), builder.use("fk"))),
                            entry("syntax", builder.call_method(lower_use(builder, "fns"), "get", builder.use("fk"))),
                            entry("cs", components),
                            entry("pos", position),
                            entry(
                                "ctx",
                                _call_record(
                                    builder, "ctx_in", entry("ctx", context), entry("name", builder.use("gn"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # `<whole-value>` (css-values-5): a value the property it is inside takes whole
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("gk"), builder.string("type")),
                    builder.equal(builder.use("gn"), builder.string("whole-value")),
                ),
                builder.sequence(
                    builder.let("wp", _get(builder, context, _integer(builder, 0))),
                    builder.if_only(
                        builder.not_(builder.call_method(lower_use(builder, "props"), "has", builder.use("wp"))),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("mc", match),
                                entry("what", builder.string("<whole-value> outside a property")),
                            ),
                            return_method(builder, integers()),
                        ),
                    ),
                    return_method(
                        builder,
                        _call_record(
                            builder,
                            "by_syntax",
                            entry("mc", match),
                            entry("key", builder.concatenate(builder.string("p "), builder.use("wp"))),
                            entry("syntax", builder.call_method(lower_use(builder, "props"), "get", builder.use("wp"))),
                            entry("cs", components),
                            entry("pos", position),
                            entry("ctx", context),
                        ),
                    ),
                ),
            ),
            # `<boolean-expr[ T ]>` (css-values-5): its syntax with each `<boolean-expr-group>` the group over T,
            # `T | ( <boolean-expr[ T ]> ) | <general-enclosed>`
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("gk"), builder.string("type")),
                    _call_record(
                        builder,
                        "starts",
                        entry("s", builder.use("gn")),
                        entry("prefix", builder.string("boolean-expr[")),
                    ),
                ),
                builder.sequence(
                    builder.let("gcs", _call(builder, "codes", builder.use("gn"))),
                    builder.let(
                        "param",
                        _call_record(
                            builder,
                            "slice",
                            entry("cs", builder.use("gcs")),
                            entry("from", _integer(builder, len("boolean-expr["))),
                            entry("to", _subtract(builder, _length(builder, builder.use("gcs")), _integer(builder, 1))),
                        ),
                    ),
                    return_method(
                        builder,
                        _call_record(
                            builder,
                            "by_syntax",
                            entry("mc", match),
                            entry("key", builder.concatenate(builder.string("t "), builder.use("gn"))),
                            entry(
                                "syntax",
                                _call_record(
                                    builder,
                                    "replace",
                                    entry(
                                        "s",
                                        builder.call_method(
                                            lower_use(builder, "types"), "get", builder.string("boolean-expr")
                                        ),
                                    ),
                                    entry("part", builder.string("<boolean-expr-group>")),
                                    entry(
                                        "with",
                                        builder.concatenate(
                                            builder.string("[ "),
                                            builder.use("param"),
                                            builder.string(" | ( <"),
                                            builder.use("gn"),
                                            builder.string("> ) | <general-enclosed> ]"),
                                        ),
                                    ),
                                ),
                            ),
                            entry("cs", components),
                            entry("pos", position),
                            entry(
                                "ctx",
                                _call_record(
                                    builder,
                                    "ctx_in",
                                    entry("ctx", context),
                                    entry("name", builder.string("<boolean-expr>")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # `<declaration-value>`, `<any-value>`: any run of components
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("gk"), builder.string("type")),
                    _string_equal_any(builder, builder.use("gn"), ["declaration-value", "any-value"]),
                ),
                builder.sequence(
                    builder.let("rs", integers()),
                    builder.let("rp", _add(builder, position, _integer(builder, 1))),
                    _while(
                        builder,
                        "av",
                        builder.module_builder.operator_le(builder.use("rp"), _length(builder, components)),
                        push(builder, builder.use("rs"), builder.use("rp")),
                        builder.increment(builder.use("rp")),
                    ),
                    return_method(builder, builder.use("rs")),
                ),
            ),
            builder.return_(_call(builder, "single_c", match_arguments())),
        ),
    )
    # single_c(m): the ends of the kinds that take one component (split from `single`: a JVM method is bounded)
    _implement_function(
        builder,
        statements,
        "single_c",
        match_type,
        builder.list_type(int_type(builder)),
        body(
            builder,
            builder.let("gk", _call_method_no_argument(builder, syntax_node, "kind")),
            builder.let("gn", _call_method_no_argument(builder, syntax_node, "name")),
            builder.if_only(at_end, return_method(builder, integers())),
            builder.let("c", component),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("kw")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            builder.equal(
                                lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                builder.use("gn"),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("delim")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("delim")),
                            builder.equal(
                                _call_method_no_argument(builder, builder.use("c"), "name"), builder.use("gn")
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("lit")),
                return_method(
                    builder,
                    builder.if_else(
                        builder.equal(
                            lowercase(_call_method_no_argument(builder, builder.use("c"), "text")), builder.use("gn")
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("func")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            and_bool(
                                builder,
                                builder.equal(
                                    lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                    builder.use("gn"),
                                ),
                                _call_record(
                                    builder,
                                    "inner",
                                    entry("mc", match),
                                    entry("g", syntax_node),
                                    entry("args", _call_method_no_argument(builder, builder.use("c"), "args")),
                                    entry("ctx", context),
                                ),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("anyfunc")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _call_record(
                                builder,
                                "inner",
                                entry("mc", match),
                                entry("g", syntax_node),
                                entry("args", _call_method_no_argument(builder, builder.use("c"), "args")),
                                entry("ctx", context),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            # `<style-feature-name>` (css-conditional-5): a property of the spec or a custom property
            builder.if_only(
                builder.equal(builder.use("gn"), builder.string("style-feature-name")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            or_bool(
                                builder,
                                builder.call_method(
                                    lower_use(builder, "props"),
                                    "has",
                                    lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                ),
                                _call_record(
                                    builder,
                                    "starts",
                                    entry("s", _call_method_no_argument(builder, builder.use("c"), "name")),
                                    entry("prefix", builder.string("--")),
                                ),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("parens")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("block")),
                            _call_record(
                                builder,
                                "inner",
                                entry("mc", match),
                                entry("g", syntax_node),
                                entry("args", _call_method_no_argument(builder, builder.use("c"), "args")),
                                entry("ctx", context),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            # a `{...}` block appears only in at-rule syntaxes: no value holds one
            builder.if_only(
                builder.equal(builder.use("gk"), builder.string("curly")), return_method(builder, integers())
            ),
            # a type: the basic types by kind, a math function for any numeric type, then the spec's types
            *[
                builder.if_only(
                    builder.equal(builder.use("gn"), builder.string(name)),
                    return_method(
                        builder, builder.if_else(_string_equal_any(builder, kind_of_component, kinds), one, integers())
                    ),
                )
                for name, kinds in KIND_TYPES.items()
            ],
            builder.if_only(
                builder.equal(builder.use("gn"), builder.string("custom-ident")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            builder.not_(
                                _string_equal_any(
                                    builder,
                                    lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                    CSS_WIDE_KEYWORDS + ["default"],
                                )
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                _string_equal_any(
                    builder, builder.use("gn"), ["dashed-ident", "custom-property-name", "extension-name"]
                ),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            _call_record(
                                builder,
                                "starts",
                                entry("s", _call_method_no_argument(builder, builder.use("c"), "name")),
                                entry("prefix", builder.string("--")),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                _string_equal_any(builder, builder.use("gn"), list(NUMERIC_TYPES)),
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _string_equal_any(
                                builder,
                                lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                MATH_FUNCTIONS,
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "mf",
                                builder.concatenate(
                                    lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                    builder.string("()"),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.call_method(lower_use(builder, "fns"), "has", builder.use("mf"))),
                                builder.sequence(
                                    _call_record(
                                        builder,
                                        "missing",
                                        entry("mc", match),
                                        entry(
                                            "what",
                                            builder.concatenate(
                                                builder.string("<"), builder.use("mf"), builder.string(">")
                                            ),
                                        ),
                                    ),
                                    return_method(builder, integers()),
                                ),
                            ),
                            return_method(
                                builder,
                                _call_record(
                                    builder,
                                    "by_syntax",
                                    entry("mc", match),
                                    entry("key", builder.concatenate(builder.string("f "), builder.use("mf"))),
                                    entry(
                                        "syntax",
                                        builder.call_method(lower_use(builder, "fns"), "get", builder.use("mf")),
                                    ),
                                    entry("cs", components),
                                    entry("pos", position),
                                    entry(
                                        "ctx",
                                        _call_record(
                                            builder, "ctx_in", entry("ctx", context), entry("name", builder.use("mf"))
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *[
                        builder.if_only(
                            builder.equal(builder.use("gn"), builder.string(name)),
                            return_method(
                                builder, builder.if_else(and_bool(builder, condition, in_range()), one, integers())
                            ),
                        )
                        for name, condition in numeric_cases
                    ],
                ),
            ),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        builder.call_method(lower_use(builder, "types"), "has", builder.use("gn")),
                        builder.not_(
                            builder.equal(
                                builder.call_method(lower_use(builder, "types"), "get", builder.use("gn")),
                                builder.string(""),
                            )
                        ),
                    )
                ),
                builder.sequence(
                    _call_record(
                        builder,
                        "missing",
                        entry("mc", match),
                        entry("what", builder.concatenate(builder.string("<"), builder.use("gn"), builder.string(">"))),
                    ),
                    return_method(builder, integers()),
                ),
            ),
            builder.let(
                "tr",
                _call_record(
                    builder,
                    "by_syntax",
                    entry("mc", match),
                    entry("key", builder.concatenate(builder.string("t "), builder.use("gn"))),
                    entry("syntax", builder.call_method(lower_use(builder, "types"), "get", builder.use("gn"))),
                    entry("cs", components),
                    entry("pos", position),
                    entry(
                        "ctx",
                        _call_record(
                            builder,
                            "ctx_in",
                            entry("ctx", context),
                            entry(
                                "name", builder.concatenate(builder.string("<"), builder.use("gn"), builder.string(">"))
                            ),
                        ),
                    ),
                ),
            ),
            # a range on a type of the spec (`<length-percentage [0,∞]>`) bounds the number the type matched
            builder.if_only(
                and_bool(
                    builder,
                    _call_method_no_argument(builder, syntax_node, "ranged"),
                    _string_equal_any(builder, kind_of_component, ["number", "integer", "percentage", "dimension"]),
                ),
                return_method(builder, builder.if_else(in_range(), builder.use("tr"), integers())),
            ),
            builder.return_(builder.use("tr")),
        ),
    )
    # substituted(values): whether a component (or one inside a function or block) is an arbitrary substitution
    _implement_function(
        builder,
        statements,
        "substituted",
        builder.list_type(object_type(builder, "cval")),
        bool_type(builder),
        body(
            builder,
            builder.foreach(
                builder.use("arg"),
                "c",
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _string_equal_any(
                                builder,
                                lowercase(_call_method_no_argument(builder, builder.use("c"), "name")),
                                SUBSTITUTION_FUNCTIONS,
                            ),
                        ),
                        return_method(builder, bool_true(builder)),
                    ),
                    builder.if_only(
                        _call(builder, "substituted", _call_method_no_argument(builder, builder.use("c"), "args")),
                        return_method(builder, bool_true(builder)),
                    ),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    # check({d, at}): the declaration `d` checked as a property (`at` empty) or a descriptor of the at-rule `at`
    declaration_argument = argument(builder, "d")
    declaration_name = _call_method_no_argument(builder, declaration_argument, "name")
    declaration_loc = _call_method_no_argument(builder, declaration_argument, "loc")
    declaration_values = _call_method_no_argument(builder, declaration_argument, "values")
    _implement_function(
        builder,
        statements,
        "check",
        builder.record(entry("d", object_type(builder, "decl")), entry("at", string_type(builder))),
        None,
        body(
            builder,
            builder.let("name", declaration_name),
            builder.let("vs", declaration_values),
            builder.let("prop", builder.equal(argument(builder, "at"), builder.string(""))),
            builder.if_only(
                and_bool(
                    builder,
                    builder.use("prop"),
                    _call_record(
                        builder, "starts", entry("s", builder.use("name")), entry("prefix", builder.string("--"))
                    ),
                ),
                builder.module_builder.return_label("m"),
            ),
            builder.let(
                "key",
                builder.if_else(
                    builder.use("prop"),
                    builder.use("name"),
                    builder.concatenate(argument(builder, "at"), builder.string(" "), builder.use("name")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.if_else(
                        builder.use("prop"),
                        builder.call_method(lower_use(builder, "props"), "has", builder.use("key")),
                        builder.call_method(lower_use(builder, "descs"), "has", builder.use("key")),
                    )
                ),
                _fail(
                    builder,
                    declaration_loc,
                    builder.if_else(
                        builder.use("prop"),
                        builder.concatenate(builder.string("css: not a CSS property: "), builder.use("name")),
                        builder.concatenate(
                            builder.string("css: not a descriptor of "),
                            argument(builder, "at"),
                            builder.string(": "),
                            builder.use("name"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "syn",
                builder.if_else(
                    builder.use("prop"),
                    builder.call_method(lower_use(builder, "props"), "get", builder.use("key")),
                    builder.call_method(lower_use(builder, "descs"), "get", builder.use("key")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("syn"), builder.string("")),
                _fail(
                    builder,
                    declaration_loc,
                    builder.concatenate(builder.string("css: the spec gives no syntax for "), builder.use("key")),
                ),
            ),
            builder.if_only(
                builder.equal(_length(builder, builder.use("vs")), _integer(builder, 0)),
                _fail(
                    builder,
                    declaration_loc,
                    builder.concatenate(builder.string("css: no value for "), builder.use("name")),
                ),
            ),
            builder.if_only(
                _all(
                    builder,
                    builder.use("prop"),
                    builder.equal(_length(builder, builder.use("vs")), _integer(builder, 1)),
                    builder.equal(
                        _call_method_no_argument(
                            builder, _get(builder, builder.use("vs"), _integer(builder, 0)), "kind"
                        ),
                        builder.string("ident"),
                    ),
                    _string_equal_any(
                        builder,
                        lowercase(
                            _call_method_no_argument(
                                builder, _get(builder, builder.use("vs"), _integer(builder, 0)), "name"
                            )
                        ),
                        CSS_WIDE_KEYWORDS,
                    ),
                ),
                builder.module_builder.return_label("m"),
            ),
            builder.if_only(_call(builder, "substituted", builder.use("vs")), builder.module_builder.return_label("m")),
            builder.let(
                "mc",
                construct(
                    builder,
                    "mctx",
                    entry("cache", builder.map_new(string_type(builder), lowered_object_type(builder, "gnode"))),
                    entry("missing", builder.string_list()),
                ),
            ),
            builder.let("ok", bool_false(builder)),
            builder.foreach(
                _call_record(
                    builder,
                    "by_syntax",
                    entry("mc", builder.use("mc")),
                    entry("key", builder.concatenate(builder.string("d "), builder.use("key"))),
                    entry("syntax", builder.use("syn")),
                    entry("cs", builder.use("vs")),
                    entry("pos", _integer(builder, 0)),
                    entry(
                        "ctx",
                        builder.string_list(
                            builder.if_else(builder.use("prop"), builder.use("name"), argument(builder, "at"))
                        ),
                    ),
                ),
                "r",
                builder.if_only(
                    builder.equal(builder.use("r"), _length(builder, builder.use("vs"))),
                    builder.module_builder.set(builder.use("ok"), bool_true(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("ok")),
                builder.sequence(
                    builder.let("ms", _call_method_no_argument(builder, builder.use("mc"), "missing")),
                    _fail(
                        builder,
                        declaration_loc,
                        builder.concatenate(
                            builder.string("css: `"),
                            builder.use("name"),
                            builder.string(": "),
                            _call(builder, "join", builder.use("vs")),
                            builder.string("` does not match its syntax `"),
                            builder.use("syn"),
                            builder.string("`"),
                            builder.if_else(
                                builder.module_builder.operator_gt(
                                    _length(builder, builder.use("ms")), _integer(builder, 0)
                                ),
                                builder.concatenate(
                                    builder.string(" (the spec gives no grammar for "),
                                    builder.join(builder.use("ms"), ", "),
                                    builder.string(")"),
                                ),
                                builder.string_constant(""),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


# ---- rules and rendering ----


def _node(builder, kind, head, declarations, loc_):
    return construct(
        builder,
        "node",
        entry("kind", builder.string_constant(kind) if isinstance(kind, str) else kind),
        entry("head", head),
        entry("decls", declarations),
        entry("kids", builder.list_new(lowered_object_type(builder, "node"))),
        entry("loc", loc_),
    )


def _at_form(builder, syntax, forms):
    """Whether the at-rule syntax text `syn` has one of the block bodies `forms` (`{ <rule-list> }`, ...)."""
    return _any(
        builder,
        *[
            _call_record(
                builder,
                "contains",
                entry("s", syntax),
                entry("part", builder.string(form)),
            )
            for form in forms
        ],
    )


AT_RULE_BODIES = ["{ <rule-list> }", "{ <qualified-rule-list> }", "{ <block-contents> }"]
AT_DECLARATION_BODIES = ["{ <declaration-list> }", "{ <declaration-rule-list> }"]


def _rule_functions(builder, statements):
    component_value_list = builder.list_type(object_type(builder, "cval"))
    declaration_list = builder.list_type(object_type(builder, "decl"))
    loc_field = entry("loc", _loc_type(builder))
    # contains({s, part})
    _implement_function(
        builder,
        statements,
        "contains",
        builder.record(entry("s", string_type(builder)), entry("part", string_type(builder))),
        bool_type(builder),
        body(
            builder,
            builder.let("sc", _call(builder, "codes", argument(builder, "s"))),
            builder.let("pc", _call(builder, "codes", argument(builder, "part"))),
            builder.let("i", _integer(builder, 0)),
            _while(
                builder,
                "cn",
                builder.module_builder.operator_le(
                    _add(builder, builder.use("i"), _length(builder, builder.use("pc"))),
                    _length(builder, builder.use("sc")),
                ),
                builder.if_only(
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("cs", builder.use("sc")),
                            entry("from", builder.use("i")),
                            entry("to", _add(builder, builder.use("i"), _length(builder, builder.use("pc")))),
                        ),
                        argument(builder, "part"),
                    ),
                    return_method(builder, bool_true(builder)),
                ),
                builder.increment(builder.use("i")),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    # decl_loc({name, values, important, loc})
    _implement_function(
        builder,
        statements,
        "decl_loc",
        builder.record(
            entry("name", string_type(builder)),
            entry("values", component_value_list),
            entry("important", bool_type(builder)),
            loc_field,
        ),
        object_type(builder, "decl"),
        builder.sequence(
            builder.if_only(
                builder.not_(_call(builder, "ident_ok", argument(builder, "name"))),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS property name: "), argument(builder, "name")),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "decl",
                    entry("name", argument(builder, "name")),
                    entry("values", argument(builder, "values")),
                    entry("important", argument(builder, "important")),
                    entry("loc", argument(builder, "loc")),
                )
            ),
        ),
    )
    _implement_function(
        builder,
        statements,
        "sheet",
        builder.tuple(),
        object_type(builder, "node"),
        builder.sequence(
            builder.return_(
                _node(
                    builder,
                    "root",
                    builder.string_constant(""),
                    builder.list_new(lowered_object_type(builder, "decl")),
                    builder.option_none(_loc_type(builder)),
                )
            )
        ),
    )
    some_loc = builder.option_some(_loc_type(builder), argument(builder, "loc"))
    # rule_loc({parent, selector, decls, loc})
    _implement_function(
        builder,
        statements,
        "rule_loc",
        builder.record(
            entry("parent", object_type(builder, "node")),
            entry("selector", string_type(builder)),
            entry("decls", declaration_list),
            loc_field,
        ),
        object_type(builder, "node"),
        builder.sequence(
            builder.foreach(
                argument(builder, "decls"),
                "dd",
                _call_record(builder, "check", entry("d", builder.use("dd")), entry("at", builder.string_constant(""))),
            ),
            builder.let(
                "n", _node(builder, "rule", argument(builder, "selector"), argument(builder, "decls"), some_loc)
            ),
            builder.call_method(argument(builder, "parent"), "add_kid", builder.use("n")),
            builder.return_(builder.use("n")),
        ),
    )

    def at_checked(forms, what):
        return builder.sequence(
            builder.if_only(
                builder.not_(builder.call_method(lower_use(builder, "ats"), "has", argument(builder, "name"))),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS at-rule: "), argument(builder, "name")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    _at_form(
                        builder, builder.call_method(lower_use(builder, "ats"), "get", argument(builder, "name")), forms
                    )
                ),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(
                        builder.string("css: "), argument(builder, "name"), builder.string(" is not " + what)
                    ),
                ),
            ),
        )

    def head():
        return builder.if_else(
            builder.equal(argument(builder, "prelude"), builder.string("")),
            argument(builder, "name"),
            builder.concatenate(argument(builder, "name"), builder.string(" "), argument(builder, "prelude")),
        )

    at_fields = [
        entry("parent", object_type(builder, "node")),
        entry("name", string_type(builder)),
        entry("prelude", string_type(builder)),
    ]
    _implement_function(
        builder,
        statements,
        "at_loc",
        builder.record(*at_fields, loc_field),
        object_type(builder, "node"),
        builder.sequence(
            at_checked(AT_RULE_BODIES, "an at-rule holding rules"),
            builder.let(
                "n", _node(builder, "at", head(), builder.list_new(lowered_object_type(builder, "decl")), some_loc)
            ),
            builder.call_method(argument(builder, "parent"), "add_kid", builder.use("n")),
            builder.return_(builder.use("n")),
        ),
    )
    _implement_function(
        builder,
        statements,
        "at_decls_loc",
        builder.record(*at_fields, entry("decls", declaration_list), loc_field),
        object_type(builder, "node"),
        builder.sequence(
            at_checked(AT_DECLARATION_BODIES, "an at-rule holding declarations"),
            builder.foreach(
                argument(builder, "decls"),
                "dd",
                _call_record(builder, "check", entry("d", builder.use("dd")), entry("at", argument(builder, "name"))),
            ),
            builder.let("n", _node(builder, "at", head(), argument(builder, "decls"), some_loc)),
            builder.call_method(argument(builder, "parent"), "add_kid", builder.use("n")),
            builder.return_(builder.use("n")),
        ),
    )
    _implement_function(
        builder,
        statements,
        "at_stmt_loc",
        builder.record(*at_fields, loc_field),
        None,
        builder.sequence(
            builder.if_only(
                builder.not_(builder.call_method(lower_use(builder, "ats"), "has", argument(builder, "name"))),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS at-rule: "), argument(builder, "name")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    _call_record(
                        builder,
                        "contains",
                        entry("s", builder.call_method(lower_use(builder, "ats"), "get", argument(builder, "name"))),
                        entry("part", builder.string(";")),
                    )
                ),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(
                        builder.string("css: "),
                        argument(builder, "name"),
                        builder.string(" is not a statement at-rule"),
                    ),
                ),
            ),
            builder.call_method(
                argument(builder, "parent"),
                "add_kid",
                _node(builder, "stmt", head(), builder.list_new(lowered_object_type(builder, "decl")), some_loc),
            ),
        ),
    )
    # lines({n, depth, texts, frames, tb}): the node's lines (a sheet's root holds only its children)
    node_argument = argument(builder, "n")
    indent = builder.use("pad")

    def line(text, frame):
        return builder.sequence(
            push(builder, argument(builder, "texts"), text), push(builder, argument(builder, "frames"), frame)
        )

    _implement_function(
        builder,
        statements,
        "lines",
        builder.record(
            entry("n", object_type(builder, "node")),
            entry("depth", int_type(builder)),
            entry("texts", builder.list_type(string_type(builder))),
            entry("frames", builder.list_type(_option_type(builder, int_type(builder)))),
            entry("tb", builder.field(builder.use("srcmap"), "table_t")),
        ),
        None,
        builder.sequence(
            builder.let("kind", _call_method_no_argument(builder, node_argument, "kind")),
            builder.let("pads", builder.string_list()),
            builder.let("pi", _integer(builder, 0)),
            _while(
                builder,
                "pd",
                _less_than(builder, builder.use("pi"), argument(builder, "depth")),
                push(builder, builder.use("pads"), builder.string(RENDER_INDENT)),
                builder.increment(builder.use("pi")),
            ),
            builder.let("pad", builder.join(builder.use("pads"), "")),
            builder.let(
                "fr",
                builder.if_else(
                    builder.field(_call_method_no_argument(builder, node_argument, "loc"), "is_some"),
                    builder.option_some(
                        int_type(builder),
                        builder.call_method(
                            argument(builder, "tb"),
                            "index",
                            builder.field(_call_method_no_argument(builder, node_argument, "loc"), "value"),
                        ),
                    ),
                    builder.option_none(int_type(builder)),
                ),
            ),
            builder.if_else(
                builder.equal(builder.use("kind"), builder.string("stmt")),
                line(
                    builder.concatenate(
                        indent, _call_method_no_argument(builder, node_argument, "head"), builder.string(";")
                    ),
                    builder.use("fr"),
                ),
                builder.sequence(
                    builder.let(
                        "inner",
                        builder.if_else(
                            builder.equal(builder.use("kind"), builder.string("root")),
                            argument(builder, "depth"),
                            _add(builder, argument(builder, "depth"), _integer(builder, 1)),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("kind"), builder.string("root"))),
                        line(
                            builder.concatenate(
                                indent, _call_method_no_argument(builder, node_argument, "head"), builder.string(" {")
                            ),
                            builder.use("fr"),
                        ),
                    ),
                    builder.foreach(
                        _call_method_no_argument(builder, node_argument, "decls"),
                        "dd",
                        line(
                            builder.concatenate(
                                indent,
                                builder.string(RENDER_INDENT),
                                _call_method_no_argument(builder, builder.use("dd"), "name"),
                                builder.string(": "),
                                _call(builder, "join", _call_method_no_argument(builder, builder.use("dd"), "values")),
                                builder.if_else(
                                    _call_method_no_argument(builder, builder.use("dd"), "important"),
                                    builder.string_constant(" !important"),
                                    builder.string_constant(""),
                                ),
                                builder.string(";"),
                            ),
                            builder.option_some(
                                int_type(builder),
                                builder.call_method(
                                    argument(builder, "tb"),
                                    "index",
                                    _call_method_no_argument(builder, builder.use("dd"), "loc"),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        _call_method_no_argument(builder, node_argument, "kids"),
                        "kd",
                        _call_record(
                            builder,
                            "lines",
                            entry("n", builder.use("kd")),
                            entry("depth", builder.use("inner")),
                            entry("texts", argument(builder, "texts")),
                            entry("frames", argument(builder, "frames")),
                            entry("tb", argument(builder, "tb")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("kind"), builder.string("root"))),
                        line(builder.concatenate(indent, builder.string("}")), builder.use("fr")),
                    ),
                ),
            ),
        ),
    )


RENDER_FIELDS = ["css", "map", "frames"]


def _render(builder, statements):
    method(
        builder,
        statements,
        "node",
        "render",
        builder.record(entry("frames", string_type(builder))),
        builder.record(*[entry(field, string_type(builder)) for field in RENDER_FIELDS]),
        builder.sequence(
            builder.let(
                "tb", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
            ),
            builder.let("texts", builder.string_list()),
            builder.let("frs", builder.list_new(_option_type(builder, int_type(builder)))),
            _call_record(
                builder,
                "lines",
                entry("n", outer(builder)),
                entry("depth", _integer(builder, 0)),
                entry("texts", builder.use("texts")),
                entry("frames", builder.use("frs")),
                entry("tb", builder.use("tb")),
            ),
            builder.return_(
                builder.record(
                    entry("css", builder.concatenate(builder.join(builder.use("texts"), "\n"), builder.string("\n"))),
                    entry(
                        "map",
                        builder.call_method(
                            builder.use("tb"),
                            "map",
                            builder.record(
                                entry("frames", argument(builder, "frames")), entry("lines", builder.use("frs"))
                            ),
                        ),
                    ),
                    entry("frames", builder.call_method(builder.use("tb"), "render", builder.tuple())),
                )
            ),
        ),
    )


# ---- component types ----


def _component_types(builder, statements):
    """`ct{name, cat, cv}`: a component type (`px`, `ident`, ...), the component value object `cv` viewed as its own
    type: nothing converts into it but a number (`dim`, `pct`, `num`, `int`) or a string (the text categories),
    and it converts to `value`."""
    define_interface(builder, statements, "ct_m", entry("name", string_type(builder)))
    define_object(
        builder,
        statements,
        "ct",
        "css component type",
        builder.record(
            entry("name", string_type(builder)),
            entry("cat", string_type(builder)),
            entry("cv", builder.module_builder.eval_type()),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("ct"), object_type(builder, "ct_m"), entry("name", inner_field(builder, "name"))
        )
    )
    numeric = _string_equal_any(builder, inner_field(builder, "cat"), ["dim", "pct", "num", "int"])
    source = argument(builder, "source_type")
    is_number_source = or_bool(
        builder,
        is_const(builder, xx(builder), source),
        builder.field(type_aspect(builder, xx(builder), source, aspect_id(builder, "numeric_dynamic")), "is_some"),
    )
    is_string_source = or_bool(
        builder,
        has_aspect_type(builder, xx(builder), source, builder.eval_builtin("aspect_string_const")),
        is_equal(builder, xx(builder), builder.module_builder.types_string(), source),
    )

    def staged(call):
        return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(call)))

    def retag(code_value, type_):
        return unwrap_code_value_method(
            builder, as_eresult(builder, borrows.retag(builder, code_value, type_), code_value_type(builder))
        )

    lowered_loc = entry("loc", builder.lower(loc(builder)))
    self_type(
        builder,
        statements,
        "ct",
        builder.concatenate(builder.string("css."), inner_field(builder, "name")),
        type_aspect(builder, xx(builder), inner_field(builder, "cv"), argument(builder, "key")),
        body(
            builder,
            builder.return_(
                _any(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source),
                    and_bool(builder, numeric, is_number_source),
                    and_bool(builder, builder.not_(numeric), is_string_source),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                builder.equal(inner_field(builder, "cat"), builder.string("int")),
                builder.sequence(
                    builder.let(
                        "lv",
                        unwrap_code_value_method(
                            builder,
                            cast_value(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.module_builder.types_long(),
                                argument(builder, "cv"),
                            ),
                        ),
                    ),
                    builder.let(
                        "c",
                        staged(
                            builder.call(
                                builder.lower(lower_use(builder, "mk_num")),
                                builder.record(
                                    entry(
                                        "n",
                                        builder.call_method(
                                            graft(builder, builder.use("lv")), "to_float", _double(builder)
                                        ),
                                    ),
                                    entry("int", bool_true(builder)),
                                    lowered_loc,
                                ),
                            )
                        ),
                    ),
                    return_method(builder, ok_code_value(builder, retag(builder.use("c"), outer(builder)))),
                ),
            ),
            builder.if_only(
                numeric,
                builder.sequence(
                    builder.let(
                        "dv",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), _double(builder), argument(builder, "cv")),
                        ),
                    ),
                    builder.let(
                        "c",
                        builder.if_else(
                            builder.equal(inner_field(builder, "cat"), builder.string("num")),
                            staged(
                                builder.call(
                                    builder.lower(lower_use(builder, "mk_num")),
                                    builder.record(
                                        entry("n", graft(builder, builder.use("dv"))),
                                        entry("int", bool_false(builder)),
                                        lowered_loc,
                                    ),
                                )
                            ),
                            staged(
                                builder.call(
                                    builder.lower(lower_use(builder, "mk_dim")),
                                    builder.record(
                                        entry("n", graft(builder, builder.use("dv"))),
                                        entry(
                                            "unit",
                                            builder.lower(
                                                builder.if_else(
                                                    builder.equal(inner_field(builder, "cat"), builder.string("pct")),
                                                    builder.string_constant("%"),
                                                    inner_field(builder, "name"),
                                                )
                                            ),
                                        ),
                                        lowered_loc,
                                    ),
                                )
                            ),
                        ),
                    ),
                    return_method(builder, ok_code_value(builder, retag(builder.use("c"), outer(builder)))),
                ),
            ),
            builder.let(
                "sv",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.module_builder.types_string(),
                        argument(builder, "cv"),
                    ),
                ),
            ),
            builder.let(
                "c",
                staged(
                    builder.call(
                        builder.lower(lower_use(builder, "mk_text")),
                        builder.record(
                            entry("cat", builder.lower(inner_field(builder, "cat"))),
                            entry("s", graft(builder, builder.use("sv"))),
                            lowered_loc,
                        ),
                    )
                ),
            ),
            builder.return_(ok_code_value(builder, retag(builder.use("c"), outer(builder)))),
        ),
        is_equal(builder, xx(builder), inner_field(builder, "cv"), argument(builder, "dest_type")),
        body(
            builder, builder.return_(ok_code_value(builder, retag(argument(builder, "cv"), inner_field(builder, "cv"))))
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "ct_m"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "ct_m", "name"),
                    ),
                )
            ),
        ),
    )
    _implement_function(
        builder,
        statements,
        "ct_of",
        builder.record(entry("name", string_type(builder)), entry("cat", string_type(builder))),
        object_type(builder, "ct"),
        builder.sequence(
            builder.return_(
                construct(
                    builder,
                    "ct",
                    entry("name", argument(builder, "name")),
                    entry("cat", argument(builder, "cat")),
                    entry("cv", lowered_object_type(builder, "cval")),
                )
            )
        ),
    )


# ---- the const functions: the caller's location recorded ----

# name -> (implementation, its argument record from the caller's tuple `__a` (fields `0`, `1`, ...), yields)
CONST_FUNCTIONS = {
    "decl": ("decl_loc", [("name", 0), ("values", 1)], {"important": False}),
    "important": ("decl_loc", [("name", 0), ("values", 1)], {"important": True}),
    "rule": ("rule_loc", [("parent", 0), ("selector", 1), ("decls", 2)], {}),
    "at": ("at_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "at_decls": ("at_decls_loc", [("parent", 0), ("name", 1), ("prelude", 2), ("decls", 3)], {}),
    "at_stmt": ("at_stmt_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "fn": ("fn_loc", [("name", 0), ("args", 1)], {}),
}


VOID_CONST_FUNCTIONS = ["at_stmt"]


def _const_functions(builder, statements):
    for name, (implementation, fields, constants) in CONST_FUNCTIONS.items():
        record_fields = [
            entry(field, builder.module_builder.field(builder.use("__a"), builder.number(i))) for field, i in fields
        ]
        record_fields += [
            entry(field, bool_true(builder) if value else bool_false(builder)) for field, value in constants.items()
        ]
        record_fields.append(entry("loc", builder.lower(loc(builder))))
        const_function(
            builder,
            statements,
            name + "_cb",
            name,
            body(
                builder,
                builder.return_(
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            builder.sequence(
                                builder.let("__a", graft(builder, argument(builder, "argument"))),
                                (
                                    builder.call(
                                        builder.lower(lower_use(builder, implementation)),
                                        builder.record(*record_fields),
                                    )
                                    if name in VOID_CONST_FUNCTIONS
                                    else builder.return_(
                                        builder.call(
                                            builder.lower(lower_use(builder, implementation)),
                                            builder.record(*record_fields),
                                        )
                                    )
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
EXPORTED_FUNCTIONS = ["sheet", "parens", "ident_ok", "rule_loc", "at_loc", "at_decls_loc", "at_stmt_loc", "decl_loc"]


def _upper(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("srcmap", builder.import_local("srcmap", srcmap.FILE)))
    _spec(builder, statements)
    _hand_written(builder, statements)
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    _objects(builder, statements)
    for function_name in FUNCTIONS:
        _declare_function(builder, statements, function_name)
    _text_functions(builder, statements)
    _value_functions(builder, statements)
    _syntax_functions(builder, statements)
    _match_functions(builder, statements)
    _rule_functions(builder, statements)
    _render(builder, statements)
    _component_types(builder, statements)
    _const_functions(builder, statements)
    _declare_throws(builder)
    statements.append(builder.finish(builder.use("d")))
    out = [entry(function_name, builder.use(function_name)) for function_name in EXPORTED_FUNCTIONS + ["ct_of"]]
    out += [entry(name, builder.field(builder.use(name + "_cb"), "func")) for name in CONST_FUNCTIONS]
    out += [
        entry("value", object_type(builder, "cval")),
        entry("decl_t", object_type(builder, "decl")),
        entry("node_t", object_type(builder, "node")),
    ]
    statements.append(builder.return_(builder.record(*out)))
    return statements


def module(builder):
    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(_upper(builder)))))
    exports = [
        entry(field, builder.field(builder.use("k"), field))
        for field in EXPORTED_FUNCTIONS + list(CONST_FUNCTIONS) + ["value", "decl_t", "node_t"]
    ]
    for units in UNITS.values():
        for unit in units:
            exports.append(
                entry(
                    unit,
                    builder.call(
                        builder.field(builder.use("k"), "ct_of"),
                        builder.record(entry("name", builder.string(unit)), entry("cat", builder.string("dim"))),
                    ),
                )
            )
    for name, cat in COMPONENT_TYPES.items():
        exports.append(
            entry(
                name,
                builder.call(
                    builder.field(builder.use("k"), "ct_of"),
                    builder.record(entry("name", builder.string(name)), entry("cat", builder.string(cat))),
                ),
            )
        )
    top.append(builder.return_(builder.record(*exports)))
    return top
