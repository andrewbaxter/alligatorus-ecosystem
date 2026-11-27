"""css.atz: CSS stylesheets built on the dynamic target, every declaration checked against the spec's grammar.

The spec is webref's consolidated CSS data (`@webref/css`, `ed/css.json` at `SPEC_COMMIT`): its properties, types,
functions and at-rules with their descriptors, each with a value definition syntax. The module reads it when it
compiles and keeps five tables (property, type, function, at-rule, descriptor syntax texts); a declaration's value is
matched against its property's (or descriptor's) syntax, the referenced types, properties and functions parsed from
the tables as the match reaches them. A function scoped to a feature (`rect() for clip`) is the one a reference
inside that feature's syntax reaches.

Values are component values (`value`), made through the component types with `as`:

    3 as css.px, 1.5 as css.em, 50 as css.percentage (a percentage), 2 as css.integer, 0.5 as css.number,
    "auto" as css.ident, "Helvetica Neue" as css.string (a quoted string), "a.png" as css.url, "#0af" as css.hex,
    "/" as css.delim (a delimiter: `,` `/` `+` `-` `*` `:` `=` `<` `>` `!` `[` `]` `|` `~` `$` `^` `.`),
    "U+0-7F" as css.urange (a unicode range), "@media" as css.at_keyword, "#main" as css.id (an ID)

Every CSS dimension unit is a type of its own (`UNITS`). Numbers convert from constants and from dynamic numbers,
the text types from constant and dynamic strings; a dynamic value is checked when it converts (a malformed
identifier, a non-finite number), the error located at the conversion. A component type converts to `value`, so a
tuple of components converts to `list(value)`. `function((name, arguments))` is a function value (`rgb(...)`,
`calc(...)`), `parentheses(arguments)` a parenthesized block (`( <calc-sum> )`); `arguments` and a declaration's values
are component lists, separated by spaces when rendered, a `,` delimiter written after the component before it.

Declarations and rules record where they were written (the const functions take the caller's location):

    declaration((name, values))            a declaration; `important((name, values))` the same with `!important`
    sheet(())                       a stylesheet (its root node)
    rule((parent, selector, declarations)) a style rule under `parent` (the sheet, an at-rule, or a rule: nesting), its
                                    declarations checked as properties; yields the rule, for nested rules
    at((parent, name, prelude))     a block at-rule holding rules (`@media`, `@supports`, `@layer`, `@container`,
                                    `@scope`, `@keyframes`, ...); yields its node
    at_declarations((parent, name, prelude, declarations))
                                    a block at-rule holding declarations (`@font-face`, `@property`, `@page`,
                                    `@counter-style`, ...), checked as the at-rule's descriptors; yields its node
    at_statement((parent, name, prelude)) a statement at-rule (`@import`, `@namespace`, `@layer a, b`)
    node.render({frames})           {css, map, frames}: the text, its source map v3 (naming the frame sidecar
                                    `frames` its source, source_map.atz's) and the sidecar itself

`identifier_ok(s)` is whether `s` is a CSS identifier. `declaration_loc`, `rule_loc`, `at_loc`, `at_declarations_loc`,
`at_statement_loc` are the const functions' implementations, their arguments a record with an explicit `loc` (a library
building rules for its callers passes its own caller's location). An at-rule name must be the spec's, and of the form
used (a block of rules, a block of declarations, a statement). A declaration's name is a property of the spec or a
custom property (`--name`, any value); the value may also be a CSS-wide keyword alone (`inherit`, `initial`, `unset`,
`revert`, `revert-layer`), and a value holding an arbitrary substitution function (`var()`, `env()`, `attribute()`,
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

from ..core import source_map, values
from ..source_builder import entry
from ..memory import borrows
from ..target_builder import (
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
    "percentage": "percentage",
    "number": "number",
    "integer": "integer",
    "ident": "ident",
    "string": "string",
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
    """Throws the compile error `message` at `loc_` to the module's top level (a statement: control ends)."""
    return builder.match_eresult(
        builder.eresult_error(string_type(builder), loc_, message),
        "__errors",
        builder.module_builder.panic(builder.string("css: an error result held no error")),
        builder.module_builder.throw_(builder.use("__errors")),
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
        "__string",
        None,
        entry("some", builder.use("__string")),
        entry("none", builder.module_builder.panic(builder.string("css: a slice of a string is not UTF-8"))),
    )


# ---- function declarations: every function is declared before any body, so bodies call each other ----


FUNCTION_DECLARATIONS = {}


def _declare_function(builder, statements, name):
    statements.append(builder.let(name + "_builder", builder.define_function(builder.use("definer"), "css." + name)))
    statements.append(builder.let(name, builder.field(builder.use(name + "_builder"), "func")))


def _implement_function(builder, statements, name, argument_type, return_type, body_):
    """The set's function `name`. Its exception type is decided once every body is built (`_declare_throws`): a
    function that fails (`_fail`), or calls one that does, throws its compile errors to the module's top level
    (`list(expr_err)`; the functions run in module-level code, the const functions' stages too)."""
    exception_type = builder.option_type_none()
    _FUNCTION_BODIES.append((name, body_, exception_type))
    statements.append(
        builder.function_implementation(
            builder.use(name + "_builder"),
            argument_type,
            builder.option_type_none() if return_type is None else builder.option_type_some(return_type),
            exception_type,
            builder.stage(body_),
        )
    )


# (name, body, exception type node) of every `_implement_function` of the module being built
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
    """Sets the exception type of every `_implement_function` that fails, directly or through the set's functions it
    calls."""
    throwing = set()
    changed = True
    while changed:
        changed = False
        for name, body_, _ in _FUNCTION_BODIES:
            if name not in throwing and _body_throws(body_, throwing):
                throwing.add(name)
                changed = True
    for name, _, exception_type in _FUNCTION_BODIES:
        if name in throwing:
            exception_type.clear()
            exception_type.update(builder.module_builder.option_some_type(errors_type(builder)))
    _FUNCTION_BODIES.clear()
    return throwing


def _call(builder, name, argument_value):
    """A call of the set's function `name` from a body."""
    return builder.call(lower_use(builder, name), argument_value)


def _call_record(builder, name, *fields):
    return _call(builder, name, builder.record(*fields))


# ---- the spec tables, read when the module compiles ----


def _spec(builder, statements):
    """Binds `property_table`, `type_table`, `function_table`, `at_rule_table`, `descriptor_table` (name -> syntax text,
    "" for a feature without one; a scoped function under `name() for <scope>` as well as its own name when unscoped)
    and `unit_category` (unit -> category).
    """
    for table in [
        "property_table",
        "type_table",
        "function_table",
        "at_rule_table",
        "descriptor_table",
        "unit_category",
    ]:
        statements.append(builder.let(table, builder.map_new(string_type(builder), string_type(builder))))
    for category, units in UNITS.items():
        for unit in units:
            statements.append(
                builder.call_method(
                    builder.use("unit_category"), "put", builder.tuple(builder.string(unit), builder.string(category))
                )
            )
    statements.append(builder.let("json_dynamic", builder.import_local("json_dynamic", "json_dynamic.atz")))
    statements.append(
        builder.let(
            "bytes",
            unsigned_bytes(builder, builder.file_bytes(builder.open_git(SPEC_REPOSITORY, SPEC_COMMIT, "ed/css.json"))),
        )
    )
    statements.append(
        builder.let(
            "json_parser",
            builder.call(
                builder.field(builder.field(builder.use("json_dynamic"), "parser"), "new"),
                builder.call(
                    builder.field(builder.field(builder.use("json_dynamic"), "reader"), "new"),
                    builder.record(entry("bytes", builder.use("bytes")), entry("position", builder.int_of(0))),
                ),
            ),
        )
    )
    # The walk: depth 1 the document, 2 a section's array, 3 a feature, 4 a feature's array (`for`, `descriptors`),
    # 5 a descriptor.
    statements.append(
        builder.let(
            "walk",
            builder.record(
                entry("depth", builder.int_of(0)),
                entry("section", builder.string_constant("")),
                entry("feature_key", builder.string_constant("")),
                entry("descriptor_key", builder.string_constant("")),
                entry("name", builder.string_constant("")),
                entry("syntax", builder.string_constant("")),
                entry("descriptor_name", builder.string_constant("")),
                entry("descriptor_syntax", builder.string_constant("")),
                entry("scope_start", builder.int_of(0)),
                entry("descriptor_start", builder.int_of(0)),
            ),
        )
    )
    # every feature's `for` scopes and descriptors, in order: a feature's own start at its index
    # `scope_start`/`descriptor_start`
    statements.append(builder.let("scopes", builder.string_list()))
    statements.append(builder.let("descriptor_names", builder.string_list()))
    statements.append(builder.let("descriptor_syntaxes", builder.string_list()))

    def walk_field(field):
        return builder.field(builder.use("walk"), field)

    def depth_is(depth):
        return builder.equal(walk_field("depth"), builder.number(depth))

    commit = builder.sequence(
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("properties")),
            builder.call_method(
                builder.use("property_table"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))
            ),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("types")),
            builder.call_method(
                builder.use("type_table"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))
            ),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("functions")),
            builder.sequence(
                builder.if_only(
                    builder.equal(_length(builder, builder.use("scopes")), walk_field("scope_start")),
                    builder.call_method(
                        builder.use("function_table"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))
                    ),
                ),
                builder.let("scope_index", walk_field("scope_start")),
                _while(
                    builder,
                    "function_scope_loop",
                    _less_than(builder, builder.use("scope_index"), _length(builder, builder.use("scopes"))),
                    builder.call_method(
                        builder.use("function_table"),
                        "put",
                        builder.tuple(
                            builder.concatenate(
                                walk_field("name"),
                                builder.string(" for "),
                                _get(builder, builder.use("scopes"), builder.use("scope_index")),
                            ),
                            walk_field("syntax"),
                        ),
                    ),
                    builder.increment(builder.use("scope_index")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(walk_field("section"), builder.string("atrules")),
            builder.sequence(
                builder.call_method(
                    builder.use("at_rule_table"), "put", builder.tuple(walk_field("name"), walk_field("syntax"))
                ),
                builder.let("descriptor_index", walk_field("descriptor_start")),
                _while(
                    builder,
                    "descriptor_loop",
                    _less_than(
                        builder, builder.use("descriptor_index"), _length(builder, builder.use("descriptor_names"))
                    ),
                    builder.call_method(
                        builder.use("descriptor_table"),
                        "put",
                        builder.tuple(
                            builder.concatenate(
                                walk_field("name"),
                                builder.string(" "),
                                _get(builder, builder.use("descriptor_names"), builder.use("descriptor_index")),
                            ),
                            _get(builder, builder.use("descriptor_syntaxes"), builder.use("descriptor_index")),
                        ),
                    ),
                    builder.increment(builder.use("descriptor_index")),
                ),
            ),
        ),
    )
    statements.append(
        builder.module_builder.labeled(
            "document",
            builder.module_builder.loop(
                builder.match_of(
                    builder.call_method(builder.use("json_parser"), "next", builder.tuple()),
                    "event",
                    builder.sequence(),
                    entry("end", builder.module_builder.return_label("document")),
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
                                        walk_field("scope_start"), _length(builder, builder.use("scopes"))
                                    ),
                                    builder.module_builder.set(
                                        walk_field("descriptor_start"),
                                        _length(builder, builder.use("descriptor_names")),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                depth_is(5),
                                builder.sequence(
                                    builder.module_builder.set(
                                        walk_field("descriptor_name"), builder.string_constant("")
                                    ),
                                    builder.module_builder.set(
                                        walk_field("descriptor_syntax"), builder.string_constant("")
                                    ),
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
                                    builder.equal(walk_field("feature_key"), builder.string("descriptors")),
                                ),
                                builder.sequence(
                                    push(builder, builder.use("descriptor_names"), walk_field("descriptor_name")),
                                    push(builder, builder.use("descriptor_syntaxes"), walk_field("descriptor_syntax")),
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
                            builder.let("key_string", unsigned_string(builder, builder.use("event"), "css")),
                            builder.if_only(
                                depth_is(1),
                                builder.module_builder.set(walk_field("section"), builder.use("key_string")),
                            ),
                            builder.if_only(
                                depth_is(3),
                                builder.module_builder.set(walk_field("feature_key"), builder.use("key_string")),
                            ),
                            builder.if_only(
                                depth_is(5),
                                builder.module_builder.set(walk_field("descriptor_key"), builder.use("key_string")),
                            ),
                        ),
                    ),
                    entry(
                        "string",
                        builder.sequence(
                            builder.let("string_value", unsigned_string(builder, builder.use("event"), "css")),
                            builder.if_only(
                                depth_is(3),
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(walk_field("feature_key"), builder.string("name")),
                                        builder.module_builder.set(walk_field("name"), builder.use("string_value")),
                                    ),
                                    builder.if_only(
                                        builder.equal(walk_field("feature_key"), builder.string("syntax")),
                                        builder.module_builder.set(walk_field("syntax"), builder.use("string_value")),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    depth_is(4),
                                    builder.equal(walk_field("feature_key"), builder.string("for")),
                                ),
                                push(builder, builder.use("scopes"), builder.use("string_value")),
                            ),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    depth_is(5),
                                    builder.equal(walk_field("feature_key"), builder.string("descriptors")),
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(walk_field("descriptor_key"), builder.string("name")),
                                        builder.module_builder.set(
                                            walk_field("descriptor_name"), builder.use("string_value")
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.equal(walk_field("descriptor_key"), builder.string("syntax")),
                                        builder.module_builder.set(
                                            walk_field("descriptor_syntax"), builder.use("string_value")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )
    )


# The types the matcher handles by rule rather than by a grammar of the spec (`single`, `single_component`): each must
# stay without a syntax in the spec, or have exactly the syntax pinned here (one the rule implements more precisely than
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
    statements.append(builder.let("hand_written_errors", builder.list_new(expr_err_type)))

    def spec_syntax(name):
        return builder.call_method(builder.use("type_table"), "get", builder.string(name))

    def spec_has(name):
        return and_bool(
            builder,
            builder.call_method(builder.use("type_table"), "has", builder.string(name)),
            builder.not_(builder.equal(spec_syntax(name), builder.string(""))),
        )

    def error(entry, message):
        return builder.match_eresult(
            builder.eresult_error(
                string_type(builder),
                builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.string(entry))),
                message,
            ),
            "__errors",
            builder.module_builder.panic(builder.string("css: an error result held no error")),
            builder.foreach(
                builder.use("__errors"),
                "__error",
                push(builder, builder.use("hand_written_errors"), builder.use("__error")),
            ),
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
                    builder.use("type_table"), "put", builder.tuple(builder.string(name), builder.string(syntax))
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
            builder.module_builder.operator_gt(
                _length(builder, builder.use("hand_written_errors")), _integer(builder, 0)
            ),
            builder.module_builder.throw_(builder.use("hand_written_errors")),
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
        "component_value",
        "css component value",
        builder.record(
            entry("kind", string_type(builder)),
            entry("text", string_type(builder)),
            entry("number", _double(builder)),
            entry("unit", string_type(builder)),
            entry("name", string_type(builder)),
            entry("arguments", list_type(object_type(builder, "component_value"))),
        ),
    )
    for field, field_type in [
        ("kind", string_type),
        ("text", string_type),
        ("number", _double),
        ("unit", string_type),
        ("name", string_type),
    ]:
        accessor(builder, statements, "component_value", field, field_type(builder))
    accessor(builder, statements, "component_value", "arguments", list_type(object_type(builder, "component_value")))
    define_object(
        builder,
        statements,
        "declaration",
        "css declaration",
        builder.record(
            entry("name", string_type(builder)),
            entry("values", list_type(object_type(builder, "component_value"))),
            entry("important", bool_type(builder)),
            entry("loc", _loc_type(builder)),
        ),
    )
    accessor(builder, statements, "declaration", "name", string_type(builder))
    accessor(builder, statements, "declaration", "values", list_type(object_type(builder, "component_value")))
    accessor(builder, statements, "declaration", "important", bool_type(builder))
    accessor(builder, statements, "declaration", "loc", _loc_type(builder))
    define_object(
        builder,
        statements,
        "node",
        "css rule node",
        builder.record(
            entry("kind", string_type(builder)),
            entry("head", string_type(builder)),
            entry("declarations", list_type(object_type(builder, "declaration"))),
            entry("children", list_type(object_type(builder, "node"))),
            entry("loc", _option_type(builder, _loc_type(builder))),
        ),
    )
    for field in ["kind", "head"]:
        accessor(builder, statements, "node", field, string_type(builder))
    accessor(builder, statements, "node", "declarations", list_type(object_type(builder, "declaration")))
    accessor(builder, statements, "node", "children", list_type(object_type(builder, "node")))
    accessor(builder, statements, "node", "loc", _option_type(builder, _loc_type(builder)))
    _void_method(
        builder,
        statements,
        "node",
        "add_child",
        object_type(builder, "node"),
        push(builder, inner_field(builder, "children"), builder.use("arg")),
    )
    define_object(
        builder,
        statements,
        "syntax_token",
        "css syntax token",
        builder.record(entry("kind", string_type(builder)), entry("text", string_type(builder))),
    )
    accessor(builder, statements, "syntax_token", "kind", string_type(builder))
    accessor(builder, statements, "syntax_token", "text", string_type(builder))
    define_object(
        builder,
        statements,
        "syntax_node",
        "css syntax node",
        builder.record(
            entry("kind", string_type(builder)),
            entry("name", string_type(builder)),
            entry("min", int_type(builder)),
            entry("max", int_type(builder)),
            entry("hash", bool_type(builder)),
            entry("bang", bool_type(builder)),
            entry("children", list_type(object_type(builder, "syntax_node"))),
            entry("ranged", bool_type(builder)),
            entry("low", _double(builder)),
            entry("high", _double(builder)),
        ),
    )
    for field in ["kind", "name"]:
        accessor(builder, statements, "syntax_node", field, string_type(builder))
    for field in ["min", "max"]:
        accessor(builder, statements, "syntax_node", field, int_type(builder))
    for field in ["hash", "bang", "ranged"]:
        accessor(builder, statements, "syntax_node", field, bool_type(builder))
    for field in ["low", "high"]:
        accessor(builder, statements, "syntax_node", field, _double(builder))
    accessor(builder, statements, "syntax_node", "children", list_type(object_type(builder, "syntax_node")))
    # A parse in progress: the tokens and the position.
    define_object(
        builder,
        statements,
        "syntax_parser",
        "css syntax parse",
        builder.record(
            entry("tokens", list_type(object_type(builder, "syntax_token"))), entry("position", int_type(builder))
        ),
    )
    accessor(builder, statements, "syntax_parser", "position", int_type(builder))
    method(
        builder,
        statements,
        "syntax_parser",
        "peek",
        builder.tuple(),
        string_type(builder),
        builder.if_else(
            _less_than(builder, inner_field(builder, "position"), _length(builder, inner_field(builder, "tokens"))),
            _call_method_no_argument(
                builder, _get(builder, inner_field(builder, "tokens"), inner_field(builder, "position")), "kind"
            ),
            builder.string_constant("end"),
        ),
    )
    method(
        builder,
        statements,
        "syntax_parser",
        "text",
        builder.tuple(),
        string_type(builder),
        _call_method_no_argument(
            builder, _get(builder, inner_field(builder, "tokens"), inner_field(builder, "position")), "text"
        ),
    )
    _void_method(
        builder,
        statements,
        "syntax_parser",
        "advance",
        builder.tuple(),
        builder.increment(inner_field(builder, "position")),
    )
    method(
        builder,
        statements,
        "syntax_parser",
        "next_kind",
        builder.tuple(),
        string_type(builder),
        builder.if_else(
            _less_than(
                builder,
                _add(builder, inner_field(builder, "position"), _integer(builder, 1)),
                _length(builder, inner_field(builder, "tokens")),
            ),
            _call_method_no_argument(
                builder,
                _get(
                    builder,
                    inner_field(builder, "tokens"),
                    _add(builder, inner_field(builder, "position"), _integer(builder, 1)),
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
        "match_state",
        "css match",
        builder.record(
            entry("cache", builder.map_type(string_type(builder), object_type(builder, "syntax_node"))),
            entry("missing", list_type(string_type(builder))),
        ),
    )
    accessor(
        builder,
        statements,
        "match_state",
        "cache",
        builder.map_type(string_type(builder), object_type(builder, "syntax_node")),
    )
    accessor(builder, statements, "match_state", "missing", list_type(string_type(builder)))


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
                "byte",
                push(builder, builder.use("out"), builder.module_builder.as_(builder.use("byte"), int_type(builder))),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # slice({character_codes, from, to}): the text of the codes `character_codes[from..to)`
    _implement_function(
        builder,
        statements,
        "slice",
        builder.record(
            entry("character_codes", builder.list_type(int_type(builder))),
            entry("from", int_type(builder)),
            entry("to", int_type(builder)),
        ),
        string_type(builder),
        builder.sequence(
            builder.let("byte_list", builder.list_new(builder.module_builder.types_byte())),
            builder.let("i", argument(builder, "from")),
            _while(
                builder,
                "slice_loop",
                _less_than(builder, builder.use("i"), argument(builder, "to")),
                push(
                    builder,
                    builder.use("byte_list"),
                    builder.call_method(
                        _get(builder, argument(builder, "character_codes"), builder.use("i")),
                        "wrap",
                        builder.module_builder.types_byte(),
                    ),
                ),
                builder.increment(builder.use("i")),
            ),
            builder.return_(_utf8(builder, builder.use("byte_list"))),
        ),
    )
    # starts({text, prefix})
    _implement_function(
        builder,
        statements,
        "starts",
        builder.record(entry("text", string_type(builder)), entry("prefix", string_type(builder))),
        bool_type(builder),
        builder.sequence(
            builder.let("text_codes", _call(builder, "codes", argument(builder, "text"))),
            builder.let("prefix_codes", _call(builder, "codes", argument(builder, "prefix"))),
            builder.return_(
                and_bool(
                    builder,
                    builder.module_builder.operator_ge(
                        _length(builder, builder.use("text_codes")), _length(builder, builder.use("prefix_codes"))
                    ),
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("character_codes", builder.use("text_codes")),
                            entry("from", _integer(builder, 0)),
                            entry("to", _length(builder, builder.use("prefix_codes"))),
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
    # format_number(n): a finite number as CSS writes it (an integral value without a fraction, else the shortest text
    # that reads back, its exponent marked `e`)
    _implement_function(
        builder,
        statements,
        "format_number",
        _double(builder),
        string_type(builder),
        builder.sequence(
            builder.let(
                "truncated", builder.call_method(builder.use("arg"), "trunc", builder.module_builder.types_long())
            ),
            builder.return_(
                builder.if_else(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("truncated"), "to_float", _double(builder)),
                            builder.use("arg"),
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
                    builder.to_string(builder.use("truncated")),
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
            builder.let("byte_list", builder.list_new(builder.module_builder.types_byte())),
            builder.let(
                "quote", builder.module_builder.as_(_character(builder, '"'), builder.module_builder.types_byte())
            ),
            push(builder, builder.use("byte_list"), builder.use("quote")),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let("byte_value", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.if_else(
                        or_bool(
                            builder,
                            _is_character(builder, builder.use("byte_value"), '"'),
                            _is_character(builder, builder.use("byte_value"), "\\"),
                        ),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("byte_list"),
                                builder.module_builder.as_(
                                    _character(builder, "\\"), builder.module_builder.types_byte()
                                ),
                            ),
                            push(builder, builder.use("byte_list"), builder.use("byte")),
                        ),
                        builder.if_else(
                            or_bool(
                                builder,
                                _is_character(builder, builder.use("byte_value"), "\n"),
                                _is_character(builder, builder.use("byte_value"), "\r"),
                            ),
                            builder.foreach(
                                builder.call(builder.module_builder.eval_str_utf8(), builder.string("\\a ")),
                                "escape_byte",
                                push(builder, builder.use("byte_list"), builder.use("escape_byte")),
                            ),
                            push(builder, builder.use("byte_list"), builder.use("byte")),
                        ),
                    ),
                ),
            ),
            push(builder, builder.use("byte_list"), builder.use("quote")),
            builder.return_(_utf8(builder, builder.use("byte_list"))),
        ),
    )

    # identifier_ok(s): `s` is a CSS identifier: a name start (a letter, `_`, a non-ASCII character), or `-` followed by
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
        "identifier_ok",
        string_type(builder),
        bool_type(builder),
        body(
            builder,
            builder.let("character_codes", _call(builder, "codes", builder.use("arg"))),
            builder.let("count", _length(builder, builder.use("character_codes"))),
            builder.if_only(
                builder.equal(builder.use("count"), builder.number(0)), return_method(builder, bool_false(builder))
            ),
            builder.let("first_code", _get(builder, builder.use("character_codes"), _integer(builder, 0))),
            builder.let("start", _integer(builder, 1)),
            builder.if_else(
                _is_character(builder, builder.use("first_code"), "-"),
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("count"), builder.number(1)),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.let("second_code", _get(builder, builder.use("character_codes"), _integer(builder, 1))),
                    builder.if_only(
                        builder.not_(
                            or_bool(
                                builder,
                                name_start(builder.use("second_code")),
                                _is_character(builder, builder.use("second_code"), "-"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.module_builder.set(builder.use("start"), _integer(builder, 2)),
                ),
                builder.if_only(
                    builder.not_(name_start(builder.use("first_code"))), return_method(builder, bool_false(builder))
                ),
            ),
            builder.let("i", builder.use("start")),
            _while(
                builder,
                "name_loop",
                _less_than(builder, builder.use("i"), builder.use("count")),
                builder.if_only(
                    builder.not_(name_char(_get(builder, builder.use("character_codes"), builder.use("i")))),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.use("i")),
            ),
            builder.return_(bool_true(builder)),
        ),
    )

    # unicode_range_ok(s)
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
        "unicode_range_ok",
        string_type(builder),
        bool_type(builder),
        body(
            builder,
            builder.let("character_codes", _call(builder, "codes", builder.use("arg"))),
            builder.let("count", _length(builder, builder.use("character_codes"))),
            builder.if_only(
                _less_than(builder, builder.use("count"), _integer(builder, 3)),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        or_bool(
                            builder,
                            _is_character(
                                builder, _get(builder, builder.use("character_codes"), _integer(builder, 0)), "U"
                            ),
                            _is_character(
                                builder, _get(builder, builder.use("character_codes"), _integer(builder, 0)), "u"
                            ),
                        ),
                        _is_character(
                            builder, _get(builder, builder.use("character_codes"), _integer(builder, 1)), "+"
                        ),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            # the first part: digits, then `?`s
            builder.let("i", _integer(builder, 2)),
            builder.let("digits", _integer(builder, 0)),
            builder.let("wildcards", _integer(builder, 0)),
            _while(
                builder,
                "first_digits_loop",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("count")),
                    and_bool(
                        builder,
                        builder.equal(builder.use("wildcards"), _integer(builder, 0)),
                        hex_digit(_get(builder, builder.use("character_codes"), builder.use("i"))),
                    ),
                ),
                builder.increment(builder.use("digits")),
                builder.increment(builder.use("i")),
            ),
            _while(
                builder,
                "first_wildcards_loop",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("count")),
                    _is_character(builder, _get(builder, builder.use("character_codes"), builder.use("i")), "?"),
                ),
                builder.increment(builder.use("wildcards")),
                builder.increment(builder.use("i")),
            ),
            builder.let("first", _add(builder, builder.use("digits"), builder.use("wildcards"))),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("first"), _integer(builder, 0)),
                    builder.module_builder.operator_gt(builder.use("first"), _integer(builder, 6)),
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.equal(builder.use("i"), builder.use("count")), return_method(builder, bool_true(builder))
            ),
            # a range end: only after a first part without `?`s
            builder.if_only(
                or_bool(
                    builder,
                    builder.module_builder.operator_gt(builder.use("wildcards"), _integer(builder, 0)),
                    builder.not_(
                        _is_character(builder, _get(builder, builder.use("character_codes"), builder.use("i")), "-")
                    ),
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.increment(builder.use("i")),
            builder.let("second", _integer(builder, 0)),
            _while(
                builder,
                "second_digits_loop",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), builder.use("count")),
                    hex_digit(_get(builder, builder.use("character_codes"), builder.use("i"))),
                ),
                builder.increment(builder.use("second")),
                builder.increment(builder.use("i")),
            ),
            builder.return_(
                _all(
                    builder,
                    builder.equal(builder.use("i"), builder.use("count")),
                    builder.module_builder.operator_gt(builder.use("second"), _integer(builder, 0)),
                    builder.module_builder.operator_le(builder.use("second"), _integer(builder, 6)),
                )
            ),
        ),
    )
    # replace({text, part, with}): `text` with every `part` replaced by `with`
    _implement_function(
        builder,
        statements,
        "replace",
        builder.record(
            entry("text", string_type(builder)),
            entry("part", string_type(builder)),
            entry("with", string_type(builder)),
        ),
        string_type(builder),
        builder.sequence(
            builder.let("text_codes", _call(builder, "codes", argument(builder, "text"))),
            builder.let("part_length", _length(builder, _call(builder, "codes", argument(builder, "part")))),
            builder.let("out", builder.string_list()),
            builder.let("i", _integer(builder, 0)),
            builder.let("from", _integer(builder, 0)),
            _while(
                builder,
                "replace_loop",
                builder.module_builder.operator_le(
                    _add(builder, builder.use("i"), builder.use("part_length")),
                    _length(builder, builder.use("text_codes")),
                ),
                builder.if_else(
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("character_codes", builder.use("text_codes")),
                            entry("from", builder.use("i")),
                            entry("to", _add(builder, builder.use("i"), builder.use("part_length"))),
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
                                entry("character_codes", builder.use("text_codes")),
                                entry("from", builder.use("from")),
                                entry("to", builder.use("i")),
                            ),
                        ),
                        push(builder, builder.use("out"), argument(builder, "with")),
                        builder.module_builder.set(
                            builder.use("i"), _add(builder, builder.use("i"), builder.use("part_length"))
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
                    entry("character_codes", builder.use("text_codes")),
                    entry("from", builder.use("from")),
                    entry("to", _length(builder, builder.use("text_codes"))),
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
        builder.list_type(object_type(builder, "component_value")),
        string_type(builder),
        builder.sequence(
            builder.let("parts", builder.string_list()),
            builder.foreach(
                builder.use("arg"),
                "component",
                builder.sequence(
                    builder.let("component_text", _call_method_no_argument(builder, builder.use("component"), "text")),
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(
                                _call_method_no_argument(builder, builder.use("component"), "kind"),
                                builder.string("delim"),
                            ),
                            and_bool(
                                builder,
                                builder.equal(
                                    _call_method_no_argument(builder, builder.use("component"), "name"),
                                    builder.string(","),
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
                        push(builder, builder.use("parts"), builder.use("component_text")),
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
        "component_value",
        entry("kind", kind),
        entry("text", text),
        entry("number", builder.module_builder.as_(builder.number(0), _double(builder)) if number is None else number),
        entry("unit", builder.string_constant("") if unit is None else unit),
        entry("name", builder.string_constant("") if name is None else name),
        entry(
            "arguments",
            builder.list_new(lowered_object_type(builder, "component_value")) if arguments is None else arguments,
        ),
    )


def _value_functions(builder, statements):
    loc_field = entry("loc", _loc_type(builder))
    finite_check = builder.if_only(
        builder.not_(_call(builder, "finite", argument(builder, "number"))),
        _fail(builder, argument(builder, "loc"), builder.string("css: a CSS number must be finite")),
    )
    # make_number({number, integer, loc}): a number (an integer when `integer`)
    _implement_function(
        builder,
        statements,
        "make_number",
        builder.record(entry("number", _double(builder)), entry("integer", bool_type(builder)), loc_field),
        object_type(builder, "component_value"),
        builder.sequence(
            finite_check,
            builder.return_(
                _component_value(
                    builder,
                    builder.if_else(
                        argument(builder, "integer"),
                        builder.string_constant("integer"),
                        builder.string_constant("number"),
                    ),
                    _call(builder, "format_number", argument(builder, "number")),
                    number=argument(builder, "number"),
                )
            ),
        ),
    )
    # make_dimension({number, unit, loc}): a dimension, a percentage for the unit `%`
    _implement_function(
        builder,
        statements,
        "make_dimension",
        builder.record(entry("number", _double(builder)), entry("unit", string_type(builder)), loc_field),
        object_type(builder, "component_value"),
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
                    builder.concatenate(
                        _call(builder, "format_number", argument(builder, "number")), argument(builder, "unit")
                    ),
                    number=argument(builder, "number"),
                    unit=argument(builder, "unit"),
                )
            ),
        ),
    )
    # make_text({category, text, loc}): a component of a text category (ident, string, url, hex, delim) from its text
    _implement_function(
        builder,
        statements,
        "make_text",
        builder.record(entry("category", string_type(builder)), entry("text", string_type(builder)), loc_field),
        object_type(builder, "component_value"),
        body(
            builder,
            builder.let("text", argument(builder, "text")),
            builder.if_only(
                builder.equal(argument(builder, "category"), builder.string("ident")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(_call(builder, "identifier_ok", builder.use("text"))),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(builder.string("css: not a CSS identifier: "), builder.use("text")),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("ident"), builder.use("text"), name=builder.use("text")
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "category"), builder.string("string")),
                return_method(
                    builder,
                    _component_value(
                        builder,
                        builder.string_constant("string"),
                        _call(builder, "quoted", builder.use("text")),
                        name=builder.use("text"),
                    ),
                ),
            ),
            # a URL is the function `url(<string>)`, matched by the spec's `<url>` (`<url()> | <src()>`)
            builder.if_only(
                builder.equal(argument(builder, "category"), builder.string("url")),
                return_method(
                    builder,
                    _component_value(
                        builder,
                        builder.string_constant("function"),
                        builder.concatenate(
                            builder.string("url("), _call(builder, "quoted", builder.use("text")), builder.string(")")
                        ),
                        name=builder.string_constant("url"),
                        arguments=builder.list_new(
                            lowered_object_type(builder, "component_value"),
                            _component_value(
                                builder,
                                builder.string_constant("string"),
                                _call(builder, "quoted", builder.use("text")),
                                name=builder.use("text"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "category"), builder.string("hex")),
                builder.sequence(
                    builder.let("character_codes", _call(builder, "codes", builder.use("text"))),
                    builder.let("count", _length(builder, builder.use("character_codes"))),
                    builder.let(
                        "ok",
                        and_bool(
                            builder,
                            _any(
                                builder,
                                *[
                                    builder.equal(builder.use("count"), builder.number(length))
                                    for length in (4, 5, 7, 9)
                                ],
                            ),
                            _is_character(
                                builder, _get(builder, builder.use("character_codes"), _integer(builder, 0)), "#"
                            ),
                        ),
                    ),
                    builder.let("i", _integer(builder, 1)),
                    _while(
                        builder,
                        "hex_loop",
                        and_bool(
                            builder, builder.use("ok"), _less_than(builder, builder.use("i"), builder.use("count"))
                        ),
                        builder.let("code", _get(builder, builder.use("character_codes"), builder.use("i"))),
                        builder.if_only(
                            builder.not_(
                                _any(
                                    builder,
                                    _between(builder, builder.use("code"), "0", "9"),
                                    _between(builder, builder.use("code"), "a", "f"),
                                    _between(builder, builder.use("code"), "A", "F"),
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
                                builder.use("text"),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("hex"), builder.use("text"), name=builder.use("text")
                        ),
                    ),
                ),
            ),
            # an ID (`#name`) or an at-keyword (`@name`): the sign, then an identifier
            *[
                builder.if_only(
                    builder.equal(argument(builder, "category"), builder.string(cat)),
                    builder.sequence(
                        builder.let("character_codes", _call(builder, "codes", builder.use("text"))),
                        builder.if_only(
                            builder.not_(
                                and_bool(
                                    builder,
                                    and_bool(
                                        builder,
                                        builder.module_builder.operator_gt(
                                            _length(builder, builder.use("character_codes")), _integer(builder, 1)
                                        ),
                                        _is_character(
                                            builder,
                                            _get(builder, builder.use("character_codes"), _integer(builder, 0)),
                                            sign,
                                        ),
                                    ),
                                    _call(
                                        builder,
                                        "identifier_ok",
                                        _call_record(
                                            builder,
                                            "slice",
                                            entry("character_codes", builder.use("character_codes")),
                                            entry("from", _integer(builder, 1)),
                                            entry("to", _length(builder, builder.use("character_codes"))),
                                        ),
                                    ),
                                )
                            ),
                            _fail(
                                builder,
                                argument(builder, "loc"),
                                builder.concatenate(builder.string("css: not " + what + ": "), builder.use("text")),
                            ),
                        ),
                        return_method(
                            builder,
                            _component_value(
                                builder, builder.string_constant(kind), builder.use("text"), name=builder.use("text")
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
                builder.equal(argument(builder, "category"), builder.string("urange")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(_call(builder, "unicode_range_ok", builder.use("text"))),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("css: not a unicode range (U+0-7F, U+4??): "), builder.use("text")
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        _component_value(
                            builder, builder.string_constant("urange"), builder.use("text"), name=builder.use("text")
                        ),
                    ),
                ),
            ),
            # a delimiter
            builder.if_only(
                builder.not_(_string_equal_any(builder, builder.use("text"), DELIMITERS)),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS delimiter: "), builder.use("text")),
                ),
            ),
            builder.return_(
                _component_value(
                    builder, builder.string_constant("delim"), builder.use("text"), name=builder.use("text")
                )
            ),
        ),
    )
    # function_loc({name, arguments, loc}): the function value `name(arguments)`
    _implement_function(
        builder,
        statements,
        "function_loc",
        builder.record(
            entry("name", string_type(builder)),
            entry("arguments", builder.list_type(object_type(builder, "component_value"))),
            loc_field,
        ),
        object_type(builder, "component_value"),
        builder.sequence(
            builder.if_only(
                builder.not_(_call(builder, "identifier_ok", argument(builder, "name"))),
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
                        _call(builder, "join", argument(builder, "arguments")),
                        builder.string(")"),
                    ),
                    name=argument(builder, "name"),
                    arguments=argument(builder, "arguments"),
                )
            ),
        ),
    )
    # parentheses(arguments): the block `(arguments)`
    _implement_function(
        builder,
        statements,
        "parentheses",
        builder.list_type(object_type(builder, "component_value")),
        object_type(builder, "component_value"),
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
    return construct(builder, "syntax_token", entry("kind", kind), entry("text", text))


def _syntax_functions(builder, statements):
    codes = builder.use("character_codes")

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
        return _call_record(
            builder, "slice", entry("character_codes", codes), entry("from", builder.use("i")), entry("to", end)
        )

    # syntax_lex(s): the tokens of a syntax text: `<...>` references (kind `reference`, the text inside the brackets,
    # nested brackets kept), `word(` (kind `function`, the name), words (`word`: keywords, numbers with units), `'x'`
    # quoted literals and other single characters (`symbol`: delimiters), and the combinators `||`, `&&` (`symbol`)
    _implement_function(
        builder,
        statements,
        "syntax_lex",
        string_type(builder),
        builder.list_type(object_type(builder, "syntax_token")),
        builder.sequence(
            builder.let("character_codes", _call(builder, "codes", builder.use("arg"))),
            builder.let("out", builder.list_new(lowered_object_type(builder, "syntax_token"))),
            builder.let("i", _integer(builder, 0)),
            _while(
                builder,
                "lex_loop",
                _less_than(builder, builder.use("i"), codes_length),
                builder.let("code", code_at(builder.use("i"))),
                builder.if_else(
                    _any(
                        builder,
                        _is_character(builder, builder.use("code"), " "),
                        _is_character(builder, builder.use("code"), "\n"),
                        _is_character(builder, builder.use("code"), "\t"),
                    ),
                    builder.increment(builder.use("i")),
                    builder.if_else(
                        _is_character(builder, builder.use("code"), "<"),
                        builder.sequence(
                            builder.let("bracket_depth", _integer(builder, 1)),
                            builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                            _while(
                                builder,
                                "reference_loop",
                                and_bool(
                                    builder,
                                    _less_than(builder, builder.use("j"), codes_length),
                                    builder.module_builder.operator_gt(
                                        builder.use("bracket_depth"), _integer(builder, 0)
                                    ),
                                ),
                                builder.if_only(
                                    _is_character(builder, code_at(builder.use("j")), "<"),
                                    builder.increment(builder.use("bracket_depth")),
                                ),
                                builder.if_only(
                                    _is_character(builder, code_at(builder.use("j")), ">"),
                                    builder.module_builder.set(
                                        builder.use("bracket_depth"),
                                        _subtract(builder, builder.use("bracket_depth"), _integer(builder, 1)),
                                    ),
                                ),
                                builder.increment(builder.use("j")),
                            ),
                            token(
                                "reference",
                                _call_record(
                                    builder,
                                    "slice",
                                    entry("character_codes", codes),
                                    entry("from", _add(builder, builder.use("i"), _integer(builder, 1))),
                                    entry("to", _subtract(builder, builder.use("j"), _integer(builder, 1))),
                                ),
                            ),
                            builder.module_builder.set(builder.use("i"), builder.use("j")),
                        ),
                        builder.if_else(
                            _is_character(builder, builder.use("code"), "'"),
                            builder.sequence(
                                builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                                _while(
                                    builder,
                                    "quoted_loop",
                                    and_bool(
                                        builder,
                                        _less_than(builder, builder.use("j"), codes_length),
                                        builder.not_(_is_character(builder, code_at(builder.use("j")), "'")),
                                    ),
                                    builder.increment(builder.use("j")),
                                ),
                                token(
                                    "symbol",
                                    _call_record(
                                        builder,
                                        "slice",
                                        entry("character_codes", codes),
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
                                    word_char(builder.use("code")),
                                    _is_character(builder, builder.use("code"), "@"),
                                    _is_character(builder, builder.use("code"), "."),
                                    builder.module_builder.operator_lt(builder.use("code"), builder.number(0)),
                                ),
                                builder.sequence(
                                    builder.let("j", _add(builder, builder.use("i"), _integer(builder, 1))),
                                    _while(
                                        builder,
                                        "word_loop",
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
                                            token("function", text_to(builder.use("j"))),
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
                                                _is_character(builder, builder.use("code"), "|"),
                                                _is_character(
                                                    builder,
                                                    code_at(_add(builder, builder.use("i"), _integer(builder, 1))),
                                                    "|",
                                                ),
                                            ),
                                            and_bool(
                                                builder,
                                                _is_character(builder, builder.use("code"), "&"),
                                                _is_character(
                                                    builder,
                                                    code_at(_add(builder, builder.use("i"), _integer(builder, 1))),
                                                    "&",
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.sequence(
                                        token("symbol", text_to(_add(builder, builder.use("i"), _integer(builder, 2)))),
                                        builder.module_builder.set(
                                            builder.use("i"), _add(builder, builder.use("i"), _integer(builder, 2))
                                        ),
                                    ),
                                    builder.sequence(
                                        token("symbol", text_to(_add(builder, builder.use("i"), _integer(builder, 1)))),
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
            "syntax_node",
            entry("kind", kind),
            entry("name", name),
            entry("min", _integer(builder, min_) if isinstance(min_, int) else min_),
            entry("max", _integer(builder, max_) if isinstance(max_, int) else max_),
            entry("hash", bool_false(builder)),
            entry("bang", bool_false(builder)),
            entry("children", kids),
            entry("ranged", ranged_flag),
            entry("low", low),
            entry("high", high),
        )

    def syntax_node_with(node, **over):
        fields = {}
        for field in ["kind", "name", "min", "max", "hash", "bang", "children", "ranged", "low", "high"]:
            fields[field] = over[field] if field in over else _call_method_no_argument(builder, node, field)
        return construct(builder, "syntax_node", *[entry(field, value) for field, value in fields.items()])

    parser = builder.use("arg")
    peek = _call_method_no_argument(builder, parser, "peek")
    text = _call_method_no_argument(builder, parser, "text")
    advance = _call_method_no_argument(builder, parser, "advance")

    def syntax_nodes(*nodes):
        return builder.list_new(lowered_object_type(builder, "syntax_node"), *nodes)

    def at_symbol(symbol):
        return and_bool(
            builder, builder.equal(peek, builder.string("symbol")), builder.equal(text, builder.string(symbol))
        )

    # The combinator levels, loosest first: `|`, `||`, `&&`, juxtaposition. A level of one operand is the operand.
    for name, operator, kind, next_ in [
        ("syntax_parse_one", "|", "one", "syntax_parse_any"),
        ("syntax_parse_any", "||", "any", "syntax_parse_all"),
        ("syntax_parse_all", "&&", "all", "syntax_parse_sequence"),
    ]:
        _implement_function(
            builder,
            statements,
            name,
            object_type(builder, "syntax_parser"),
            object_type(builder, "syntax_node"),
            builder.sequence(
                builder.let("children", syntax_nodes(_call(builder, next_, parser))),
                _while(
                    builder,
                    "level_loop",
                    at_symbol(operator),
                    advance,
                    push(builder, builder.use("children"), _call(builder, next_, parser)),
                ),
                builder.return_(
                    builder.if_else(
                        builder.equal(_length(builder, builder.use("children")), _integer(builder, 1)),
                        _get(builder, builder.use("children"), _integer(builder, 0)),
                        syntax_node(
                            builder.string_constant(kind), builder.string_constant(""), builder.use("children")
                        ),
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
        "syntax_parse_sequence",
        object_type(builder, "syntax_parser"),
        object_type(builder, "syntax_node"),
        builder.sequence(
            builder.let("children", syntax_nodes()),
            _while(
                builder,
                "sequence_loop",
                term_starts,
                push(builder, builder.use("children"), _call(builder, "syntax_parse_term", parser)),
            ),
            builder.return_(
                builder.if_else(
                    builder.equal(_length(builder, builder.use("children")), _integer(builder, 1)),
                    _get(builder, builder.use("children"), _integer(builder, 0)),
                    syntax_node(
                        builder.string_constant("sequence"), builder.string_constant(""), builder.use("children")
                    ),
                )
            ),
        ),
    )
    # syntax_parse_integer(parser): a non-negative integer word, or -1 for none (an open bound)
    _implement_function(
        builder,
        statements,
        "syntax_parse_integer",
        object_type(builder, "syntax_parser"),
        int_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(peek, builder.string("word"))), return_method(builder, _integer(builder, -1))
            ),
            builder.let("character_codes", _call(builder, "codes", text)),
            builder.let("parsed", _integer(builder, 0)),
            builder.foreach(
                builder.use("character_codes"),
                "code",
                builder.module_builder.set(
                    builder.use("parsed"),
                    _add(
                        builder,
                        builder.module_builder.operator_mul(builder.use("parsed"), _integer(builder, 10)),
                        _subtract(builder, builder.use("code"), _character(builder, "0")),
                    ),
                ),
            ),
            advance,
            builder.return_(builder.use("parsed")),
        ),
    )

    # A multiplier wraps a node that has one already (`<x>#?`): the outer one applies to the inner repetition.
    node = builder.field(builder.use("arg"), "node")
    minimum_argument = builder.field(builder.use("arg"), "min")
    maximum_argument = builder.field(builder.use("arg"), "max")
    _implement_function(
        builder,
        statements,
        "syntax_rewrap",
        builder.record(
            entry("node", object_type(builder, "syntax_node")),
            entry("min", int_type(builder)),
            entry("max", int_type(builder)),
        ),
        object_type(builder, "syntax_node"),
        builder.sequence(
            builder.return_(
                builder.if_else(
                    and_bool(
                        builder,
                        builder.equal(_call_method_no_argument(builder, node, "min"), _integer(builder, 1)),
                        and_bool(
                            builder,
                            builder.equal(_call_method_no_argument(builder, node, "max"), _integer(builder, 1)),
                            builder.not_(_call_method_no_argument(builder, node, "hash")),
                        ),
                    ),
                    syntax_node_with(node, min=minimum_argument, max=maximum_argument),
                    syntax_node(
                        builder.string_constant("sequence"),
                        builder.string_constant(""),
                        syntax_nodes(node),
                        minimum_argument,
                        maximum_argument,
                    ),
                )
            )
        ),
    )

    def rewrap(minimum, maximum):
        return builder.call_method(
            builder.use("term"),
            "set",
            builder.tuple(
                _integer(builder, 0),
                _call_record(
                    builder,
                    "syntax_rewrap",
                    entry("node", _get(builder, builder.use("term"), _integer(builder, 0))),
                    entry("min", minimum),
                    entry("max", maximum),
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
        "syntax_parse_term",
        object_type(builder, "syntax_parser"),
        object_type(builder, "syntax_node"),
        builder.sequence(
            builder.let(
                "term",
                builder.list_new(
                    lowered_object_type(builder, "syntax_node"), _call(builder, "syntax_parse_atom", parser)
                ),
            ),
            _while(
                builder,
                "multiplier_loop",
                _any(
                    builder, at_symbol("?"), at_symbol("*"), at_symbol("+"), at_symbol("#"), at_symbol("!"), bounds_next
                ),
                builder.let("multiplier", text),
                advance,
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("?")),
                    rewrap(_integer(builder, 0), _integer(builder, 1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("*")),
                    rewrap(_integer(builder, 0), _integer(builder, -1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("+")),
                    rewrap(_integer(builder, 1), _integer(builder, -1)),
                ),
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("!")),
                    builder.call_method(
                        builder.use("term"),
                        "set",
                        builder.tuple(
                            _integer(builder, 0),
                            syntax_node_with(
                                _get(builder, builder.use("term"), _integer(builder, 0)), bang=bool_true(builder)
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("#")),
                    builder.sequence(
                        rewrap(_integer(builder, 1), _integer(builder, -1)),
                        builder.call_method(
                            builder.use("term"),
                            "set",
                            builder.tuple(
                                _integer(builder, 0),
                                syntax_node_with(
                                    _get(builder, builder.use("term"), _integer(builder, 0)), hash=bool_true(builder)
                                ),
                            ),
                        ),
                        # `#{a,b}`: the comma list's bounds
                        builder.if_only(
                            bounds_next,
                            builder.sequence(
                                advance,
                                builder.let("minimum", _call(builder, "syntax_parse_integer", parser)),
                                builder.let("maximum", builder.use("minimum")),
                                builder.if_only(
                                    at_symbol(","),
                                    builder.sequence(
                                        advance,
                                        builder.module_builder.set(
                                            builder.use("maximum"), _call(builder, "syntax_parse_integer", parser)
                                        ),
                                    ),
                                ),
                                advance,
                                builder.call_method(
                                    builder.use("term"),
                                    "set",
                                    builder.tuple(
                                        _integer(builder, 0),
                                        syntax_node_with(
                                            _get(builder, builder.use("term"), _integer(builder, 0)),
                                            min=builder.use("minimum"),
                                            max=builder.use("maximum"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("multiplier"), builder.string("{")),
                    builder.sequence(
                        builder.let("minimum", _call(builder, "syntax_parse_integer", parser)),
                        builder.let("maximum", builder.use("minimum")),
                        builder.if_only(
                            at_symbol(","),
                            builder.sequence(
                                advance,
                                builder.module_builder.set(
                                    builder.use("maximum"), _call(builder, "syntax_parse_integer", parser)
                                ),
                            ),
                        ),
                        advance,
                        rewrap(builder.use("minimum"), builder.use("maximum")),
                    ),
                ),
            ),
            builder.return_(_get(builder, builder.use("term"), _integer(builder, 0))),
        ),
    )

    # A group closed by `close`: its node (the empty sequence when nothing is inside).
    def group(close):
        return [
            builder.let(
                "inner",
                builder.if_else(
                    at_symbol(close),
                    syntax_node(builder.string_constant("sequence"), builder.string_constant(""), syntax_nodes()),
                    _call(builder, "syntax_parse_one", parser),
                ),
            ),
            advance,
        ]

    _implement_function(
        builder,
        statements,
        "syntax_parse_atom",
        object_type(builder, "syntax_parser"),
        object_type(builder, "syntax_node"),
        body(
            builder,
            builder.let("token_kind", peek),
            builder.let("token_text", text),
            advance,
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("token_kind"), builder.string("symbol")),
                    builder.equal(builder.use("token_text"), builder.string("[")),
                ),
                builder.sequence(*group("]"), return_method(builder, builder.use("inner"))),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("token_kind"), builder.string("symbol")),
                    builder.equal(builder.use("token_text"), builder.string("(")),
                ),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("parentheses"),
                            builder.string_constant(""),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("token_kind"), builder.string("symbol")),
                    builder.equal(builder.use("token_text"), builder.string("{")),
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
                builder.equal(builder.use("token_kind"), builder.string("function")),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("function"),
                            builder.call_method(builder.use("token_text"), "toLowerCase", builder.tuple()),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            # `<function-token> ... )`: any function whose arguments match what is inside
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("token_kind"), builder.string("reference")),
                    builder.equal(builder.use("token_text"), builder.string("function-token")),
                ),
                builder.sequence(
                    *group(")"),
                    return_method(
                        builder,
                        syntax_node(
                            builder.string_constant("any_function"),
                            builder.string_constant(""),
                            syntax_nodes(builder.use("inner")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("token_kind"), builder.string("reference")),
                return_method(builder, _call(builder, "syntax_reference", builder.use("token_text"))),
            ),
            builder.if_only(
                builder.equal(builder.use("token_kind"), builder.string("word")),
                builder.sequence(
                    builder.let(
                        "word_code",
                        _get(builder, _call(builder, "codes", builder.use("token_text")), _integer(builder, 0)),
                    ),
                    return_method(
                        builder,
                        builder.if_else(
                            or_bool(
                                builder,
                                _between(builder, builder.use("word_code"), "0", "9"),
                                _is_character(builder, builder.use("word_code"), "-"),
                            ),
                            syntax_node(
                                builder.string_constant("literal"),
                                builder.call_method(builder.use("token_text"), "toLowerCase", builder.tuple()),
                                syntax_nodes(),
                            ),
                            syntax_node(
                                builder.string_constant("keyword"),
                                builder.call_method(builder.use("token_text"), "toLowerCase", builder.tuple()),
                                syntax_nodes(),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(syntax_node(builder.string_constant("delim"), builder.use("token_text"), syntax_nodes())),
        ),
    )
    # number_of(s): the number a range bound's text starts with (`0`, `-90deg`, `∞`, `-∞`, `1.5`)
    _implement_function(
        builder,
        statements,
        "number_of",
        string_type(builder),
        _double(builder),
        body(
            builder,
            builder.let("character_codes", _call(builder, "codes", builder.use("arg"))),
            builder.let("negative", bool_false(builder)),
            builder.let("i", _integer(builder, 0)),
            builder.if_only(
                and_bool(
                    builder,
                    _less_than(builder, _integer(builder, 0), _length(builder, builder.use("character_codes"))),
                    _is_character(builder, _get(builder, builder.use("character_codes"), _integer(builder, 0)), "-"),
                ),
                builder.sequence(
                    builder.module_builder.set(builder.use("negative"), bool_true(builder)),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.let("parsed", builder.module_builder.as_(builder.number(0), _double(builder))),
            builder.if_else(
                and_bool(
                    builder,
                    _less_than(builder, builder.use("i"), _length(builder, builder.use("character_codes"))),
                    _less_than(
                        builder, _get(builder, builder.use("character_codes"), builder.use("i")), builder.number(0)
                    ),
                ),
                # the one non-ASCII bound is `∞`
                builder.module_builder.set(
                    builder.use("parsed"),
                    builder.module_builder.operator_div(
                        builder.module_builder.as_(builder.number(1), _double(builder)),
                        builder.module_builder.as_(builder.number(0), _double(builder)),
                    ),
                ),
                builder.sequence(
                    builder.let("scale", builder.module_builder.as_(builder.number(0), _double(builder))),
                    _while(
                        builder,
                        "digit_loop",
                        and_bool(
                            builder,
                            _less_than(builder, builder.use("i"), _length(builder, builder.use("character_codes"))),
                            or_bool(
                                builder,
                                _between(
                                    builder, _get(builder, builder.use("character_codes"), builder.use("i")), "0", "9"
                                ),
                                _is_character(
                                    builder, _get(builder, builder.use("character_codes"), builder.use("i")), "."
                                ),
                            ),
                        ),
                        builder.let("code", _get(builder, builder.use("character_codes"), builder.use("i"))),
                        builder.if_else(
                            _is_character(builder, builder.use("code"), "."),
                            builder.module_builder.set(
                                builder.use("scale"), builder.module_builder.as_(builder.number(1), _double(builder))
                            ),
                            builder.sequence(
                                builder.let(
                                    "digit",
                                    builder.call_method(
                                        _subtract(builder, builder.use("code"), _character(builder, "0")),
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
                                        builder.use("parsed"),
                                        _add(
                                            builder,
                                            builder.module_builder.operator_mul(
                                                builder.use("parsed"),
                                                builder.module_builder.as_(builder.number(10), _double(builder)),
                                            ),
                                            builder.use("digit"),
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
                                            builder.use("parsed"),
                                            _add(
                                                builder,
                                                builder.use("parsed"),
                                                builder.module_builder.operator_mul(
                                                    builder.use("digit"), builder.use("scale")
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
                    builder.use("negative"),
                    builder.module_builder.operator_neg(builder.use("parsed")),
                    builder.use("parsed"),
                )
            ),
        ),
    )
    # syntax_reference(text): the node of a reference's text: `'name'` a property, `name()` a function, `name [lo,hi]` a
    # ranged type, `name` a type
    _implement_function(
        builder,
        statements,
        "syntax_reference",
        string_type(builder),
        object_type(builder, "syntax_node"),
        body(
            builder,
            builder.let("character_codes", _call(builder, "codes", builder.use("arg"))),
            builder.let("count", _length(builder, builder.use("character_codes"))),
            builder.if_only(
                _is_character(builder, _get(builder, builder.use("character_codes"), _integer(builder, 0)), "'"),
                return_method(
                    builder,
                    syntax_node(
                        builder.string_constant("property"),
                        _call_record(
                            builder,
                            "slice",
                            entry("character_codes", builder.use("character_codes")),
                            entry("from", _integer(builder, 1)),
                            entry("to", _subtract(builder, builder.use("count"), _integer(builder, 1))),
                        ),
                        syntax_nodes(),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.module_builder.operator_gt(builder.use("count"), _integer(builder, 2)),
                    _is_character(
                        builder,
                        _get(
                            builder,
                            builder.use("character_codes"),
                            _subtract(builder, builder.use("count"), _integer(builder, 1)),
                        ),
                        ")",
                    ),
                ),
                return_method(
                    builder,
                    syntax_node(builder.string_constant("function_reference"), builder.use("arg"), syntax_nodes()),
                ),
            ),
            # a range: the name, then ` [lo,hi]`
            builder.let("space", _integer(builder, 0)),
            _while(
                builder,
                "space_loop",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("space"), builder.use("count")),
                    builder.not_(
                        _is_character(builder, _get(builder, builder.use("character_codes"), builder.use("space")), " ")
                    ),
                ),
                builder.increment(builder.use("space")),
            ),
            builder.if_only(
                builder.equal(builder.use("space"), builder.use("count")),
                return_method(
                    builder, syntax_node(builder.string_constant("type"), builder.use("arg"), syntax_nodes())
                ),
            ),
            builder.let("comma", builder.use("space")),
            _while(
                builder,
                "comma_loop",
                and_bool(
                    builder,
                    _less_than(builder, builder.use("comma"), builder.use("count")),
                    builder.not_(
                        _is_character(builder, _get(builder, builder.use("character_codes"), builder.use("comma")), ",")
                    ),
                ),
                builder.increment(builder.use("comma")),
            ),
            builder.let("open_bracket", _add(builder, builder.use("space"), _integer(builder, 1))),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        _less_than(builder, builder.use("open_bracket"), builder.use("count")),
                        _is_character(
                            builder, _get(builder, builder.use("character_codes"), builder.use("open_bracket")), "["
                        ),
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
                        entry("character_codes", builder.use("character_codes")),
                        entry("from", _integer(builder, 0)),
                        entry("to", builder.use("space")),
                    ),
                    syntax_nodes(),
                    ranged=(
                        _call(
                            builder,
                            "number_of",
                            _call_record(
                                builder,
                                "slice",
                                entry("character_codes", builder.use("character_codes")),
                                entry("from", _add(builder, builder.use("open_bracket"), _integer(builder, 1))),
                                entry("to", builder.use("comma")),
                            ),
                        ),
                        _call(
                            builder,
                            "number_of",
                            _call_record(
                                builder,
                                "slice",
                                entry("character_codes", builder.use("character_codes")),
                                entry("from", _add(builder, builder.use("comma"), _integer(builder, 1))),
                                entry("to", _subtract(builder, builder.use("count"), _integer(builder, 1))),
                            ),
                        ),
                        bool_true(builder),
                    ),
                )
            ),
        ),
    )
    # syntax_parse(text): the node of a whole syntax text
    _implement_function(
        builder,
        statements,
        "syntax_parse",
        string_type(builder),
        object_type(builder, "syntax_node"),
        builder.sequence(
            builder.let(
                "parse",
                construct(
                    builder,
                    "syntax_parser",
                    entry("tokens", _call(builder, "syntax_lex", builder.use("arg"))),
                    entry("position", _integer(builder, 0)),
                ),
            ),
            builder.return_(_call(builder, "syntax_parse_one", builder.use("parse"))),
        ),
    )


# ---- matching ----


def _match_functions(builder, statements):
    match = argument(builder, "match")
    syntax_node = argument(builder, "syntax_node")
    components = argument(builder, "components")
    position = argument(builder, "position")
    context = argument(builder, "context")

    def integers(*items):
        return builder.list_new(int_type(builder), *items)

    at_end = builder.not_(_less_than(builder, position, _length(builder, components)))
    component = _get(builder, components, position)

    def match_arguments(**over):
        fields = {
            "match": match,
            "syntax_node": syntax_node,
            "components": components,
            "position": position,
            "context": context,
        }
        fields.update(over)
        return builder.record(*[entry(key, value) for key, value in fields.items()])

    match_type = builder.record(
        entry("match", object_type(builder, "match_state")),
        entry("syntax_node", object_type(builder, "syntax_node")),
        entry("components", builder.list_type(object_type(builder, "component_value"))),
        entry("position", int_type(builder)),
        entry("context", builder.list_type(string_type(builder))),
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
            "candidate",
            builder.sequence(
                builder.let("seen", bool_false(builder)),
                builder.foreach(
                    argument(builder, "out"),
                    "existing",
                    builder.if_only(
                        builder.equal(builder.use("existing"), builder.use("candidate")),
                        builder.module_builder.set(builder.use("seen"), bool_true(builder)),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.use("seen")), push(builder, argument(builder, "out"), builder.use("candidate"))
                ),
            ),
        ),
    )
    # context_in({context, name}): the features a match is inside (`context`: properties by name, types as `<name>`,
    # functions as `name()`, the at-rule of a descriptor), then `name`
    _implement_function(
        builder,
        statements,
        "context_in",
        builder.record(entry("context", builder.list_type(string_type(builder))), entry("name", string_type(builder))),
        builder.list_type(string_type(builder)),
        builder.sequence(
            builder.let("out", builder.string_list()),
            builder.foreach(context, "feature", push(builder, builder.use("out"), builder.use("feature"))),
            push(builder, builder.use("out"), argument(builder, "name")),
            builder.return_(builder.use("out")),
        ),
    )
    # scope_function({name, context}): the function table's key for the function `name` (`f()`) inside `context`: the
    # definition scoped to the innermost feature of the context that has one, else the unscoped one
    _implement_function(
        builder,
        statements,
        "scope_function",
        builder.record(entry("name", string_type(builder)), entry("context", builder.list_type(string_type(builder)))),
        string_type(builder),
        body(
            builder,
            builder.let("context_index", _subtract(builder, _length(builder, context), _integer(builder, 1))),
            _while(
                builder,
                "scope_loop",
                builder.module_builder.operator_ge(builder.use("context_index"), _integer(builder, 0)),
                builder.let(
                    "scoped",
                    builder.concatenate(
                        argument(builder, "name"),
                        builder.string(" for "),
                        _get(builder, context, builder.use("context_index")),
                    ),
                ),
                builder.if_only(
                    builder.call_method(lower_use(builder, "function_table"), "has", builder.use("scoped")),
                    return_method(builder, builder.use("scoped")),
                ),
                builder.module_builder.set(
                    builder.use("context_index"), _subtract(builder, builder.use("context_index"), _integer(builder, 1))
                ),
            ),
            builder.return_(argument(builder, "name")),
        ),
    )
    # grammar({match, key, syntax}): the parsed syntax (memoized under `key`)
    _implement_function(
        builder,
        statements,
        "grammar",
        builder.record(
            entry("match", object_type(builder, "match_state")),
            entry("key", string_type(builder)),
            entry("syntax", string_type(builder)),
        ),
        object_type(builder, "syntax_node"),
        builder.sequence(
            builder.let("cache", _call_method_no_argument(builder, match, "cache")),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("cache"), "has", argument(builder, "key"))),
                builder.call_method(
                    builder.use("cache"),
                    "put",
                    builder.tuple(
                        argument(builder, "key"), _call(builder, "syntax_parse", argument(builder, "syntax"))
                    ),
                ),
            ),
            builder.return_(builder.call_method(builder.use("cache"), "get", argument(builder, "key"))),
        ),
    )
    # by_syntax(arguments + key, syntax, context'): the ends of the syntax text `syntax` from `position`, its references
    # resolved in the context `context'`
    _implement_function(
        builder,
        statements,
        "by_syntax",
        builder.record(
            entry("match", object_type(builder, "match_state")),
            entry("key", string_type(builder)),
            entry("syntax", string_type(builder)),
            entry("components", builder.list_type(object_type(builder, "component_value"))),
            entry("position", int_type(builder)),
            entry("context", builder.list_type(string_type(builder))),
        ),
        builder.list_type(int_type(builder)),
        builder.sequence(
            builder.return_(
                _call(
                    builder,
                    "ends",
                    match_arguments(
                        syntax_node=_call_record(
                            builder,
                            "grammar",
                            entry("match", match),
                            entry("key", argument(builder, "key")),
                            entry("syntax", argument(builder, "syntax")),
                        )
                    ),
                )
            )
        ),
    )
    # missing(match, what): a type reached without a grammar, for the error
    _implement_function(
        builder,
        statements,
        "missing",
        builder.record(entry("match", object_type(builder, "match_state")), entry("what", string_type(builder))),
        None,
        builder.sequence(
            builder.let("missing_types", _call_method_no_argument(builder, match, "missing")),
            builder.let("seen", bool_false(builder)),
            builder.foreach(
                builder.use("missing_types"),
                "listed",
                builder.if_only(
                    builder.equal(builder.use("listed"), argument(builder, "what")),
                    builder.module_builder.set(builder.use("seen"), bool_true(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("seen")),
                push(builder, builder.use("missing_types"), argument(builder, "what")),
            ),
        ),
    )
    # ends(m): every position the node `syntax_node` (with its multiplier) can end at, matched from `position`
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
            builder.let("frontier", builder.list_new(builder.list_type(int_type(builder)), integers(position))),
            builder.let("repetition", _integer(builder, 0)),
            _while(
                builder,
                "repetition_loop",
                builder.module_builder.operator_gt(
                    _length(builder, _get(builder, builder.use("frontier"), _integer(builder, 0))), _integer(builder, 0)
                ),
                builder.increment(builder.use("repetition")),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.module_builder.operator_ge(
                            _call_method_no_argument(builder, syntax_node, "max"), _integer(builder, 0)
                        ),
                        builder.module_builder.operator_gt(
                            builder.use("repetition"), _call_method_no_argument(builder, syntax_node, "max")
                        ),
                    ),
                    builder.module_builder.return_label("repetition_loop"),
                ),
                builder.let("next_frontier", integers()),
                builder.foreach(
                    _get(builder, builder.use("frontier"), _integer(builder, 0)),
                    "frontier_position",
                    builder.sequence(
                        builder.let("start_position", builder.use("frontier_position")),
                        builder.let("proceed", bool_true(builder)),
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.module_builder.operator_gt(builder.use("repetition"), _integer(builder, 1)),
                                _call_method_no_argument(builder, syntax_node, "hash"),
                            ),
                            builder.if_else(
                                and_bool(
                                    builder,
                                    _less_than(builder, builder.use("frontier_position"), _length(builder, components)),
                                    and_bool(
                                        builder,
                                        builder.equal(
                                            _call_method_no_argument(
                                                builder,
                                                _get(builder, components, builder.use("frontier_position")),
                                                "kind",
                                            ),
                                            builder.string("delim"),
                                        ),
                                        builder.equal(
                                            _call_method_no_argument(
                                                builder,
                                                _get(builder, components, builder.use("frontier_position")),
                                                "name",
                                            ),
                                            builder.string(","),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.use("start_position")),
                                builder.module_builder.set(builder.use("proceed"), bool_false(builder)),
                            ),
                        ),
                        builder.if_only(
                            builder.use("proceed"),
                            builder.foreach(
                                _call(builder, "single", match_arguments(position=builder.use("start_position"))),
                                "end_position",
                                # a repetition after the first must move on, or it would repeat forever
                                builder.if_only(
                                    or_bool(
                                        builder,
                                        builder.equal(builder.use("repetition"), _integer(builder, 1)),
                                        builder.module_builder.operator_gt(
                                            builder.use("end_position"), builder.use("frontier_position")
                                        ),
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("next_frontier")),
                                        entry("more", integers(builder.use("end_position"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_ge(
                        builder.use("repetition"), _call_method_no_argument(builder, syntax_node, "min")
                    ),
                    _call_record(
                        builder, "extend", entry("out", builder.use("out")), entry("more", builder.use("next_frontier"))
                    ),
                ),
                builder.call_method(
                    builder.use("frontier"), "set", builder.tuple(_integer(builder, 0), builder.use("next_frontier"))
                ),
            ),
            builder.if_only(
                _call_method_no_argument(builder, syntax_node, "bang"),
                builder.sequence(
                    builder.let("kept", integers()),
                    builder.foreach(
                        builder.use("out"),
                        "found_end",
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("found_end"), position)),
                            push(builder, builder.use("kept"), builder.use("found_end")),
                        ),
                    ),
                    return_method(builder, builder.use("kept")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # permutations({match, operands, components, position, context, all}): the ends of the `||` (some, any order) or
    # `&&` (all, any order) of `operands`
    _implement_function(
        builder,
        statements,
        "permutations",
        builder.record(
            entry("match", object_type(builder, "match_state")),
            entry("operands", builder.list_type(object_type(builder, "syntax_node"))),
            entry("components", builder.list_type(object_type(builder, "component_value"))),
            entry("position", int_type(builder)),
            entry("context", builder.list_type(string_type(builder))),
            entry("all", bool_type(builder)),
        ),
        builder.list_type(int_type(builder)),
        builder.sequence(
            builder.let("out", integers()),
            builder.let("operand_index", _integer(builder, 0)),
            builder.foreach(
                argument(builder, "operands"),
                "operand",
                builder.sequence(
                    builder.let("rest", builder.list_new(lowered_object_type(builder, "syntax_node"))),
                    builder.let("other_index", _integer(builder, 0)),
                    builder.foreach(
                        argument(builder, "operands"),
                        "other_operand",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.equal(builder.use("other_index"), builder.use("operand_index"))),
                                push(builder, builder.use("rest"), builder.use("other_operand")),
                            ),
                            builder.increment(builder.use("other_index")),
                        ),
                    ),
                    # an operand may match nothing (`only?`): each step takes one operand out, so the walk ends
                    builder.foreach(
                        _call(builder, "ends", match_arguments(syntax_node=builder.use("operand"))),
                        "end_position",
                        builder.sequence(
                            builder.sequence(
                                builder.if_only(
                                    builder.if_else(
                                        argument(builder, "all"),
                                        builder.equal(_length(builder, builder.use("rest")), _integer(builder, 0)),
                                        builder.module_builder.operator_gt(builder.use("end_position"), position),
                                    ),
                                    _call_record(
                                        builder,
                                        "extend",
                                        entry("out", builder.use("out")),
                                        entry("more", integers(builder.use("end_position"))),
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
                                                "permutations",
                                                entry("match", match),
                                                entry("operands", builder.use("rest")),
                                                entry("components", components),
                                                entry("position", builder.use("end_position")),
                                                entry("context", context),
                                                entry("all", argument(builder, "all")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("operand_index")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # inner({match, syntax_node, arguments, context}): whether the block or function arguments `arguments` match
    # `syntax_node`'s inner node whole
    _implement_function(
        builder,
        statements,
        "inner",
        builder.record(
            entry("match", object_type(builder, "match_state")),
            entry("syntax_node", object_type(builder, "syntax_node")),
            entry("arguments", builder.list_type(object_type(builder, "component_value"))),
            entry("context", builder.list_type(string_type(builder))),
        ),
        bool_type(builder),
        builder.sequence(
            builder.let("ok", bool_false(builder)),
            builder.foreach(
                _call(
                    builder,
                    "ends",
                    match_arguments(
                        syntax_node=_get(
                            builder, _call_method_no_argument(builder, syntax_node, "children"), _integer(builder, 0)
                        ),
                        components=argument(builder, "arguments"),
                        position=_integer(builder, 0),
                    ),
                ),
                "end_position",
                builder.if_only(
                    builder.equal(builder.use("end_position"), _length(builder, argument(builder, "arguments"))),
                    builder.module_builder.set(builder.use("ok"), bool_true(builder)),
                ),
            ),
            builder.return_(builder.use("ok")),
        ),
    )
    one = integers(_add(builder, position, _integer(builder, 1)))
    kind_of_component = _call_method_no_argument(builder, builder.use("component"), "kind")

    def in_range():
        return or_bool(
            builder,
            builder.not_(_call_method_no_argument(builder, syntax_node, "ranged")),
            and_bool(
                builder,
                builder.module_builder.operator_ge(
                    _call_method_no_argument(builder, builder.use("component"), "number"),
                    _call_method_no_argument(builder, syntax_node, "low"),
                ),
                builder.module_builder.operator_le(
                    _call_method_no_argument(builder, builder.use("component"), "number"),
                    _call_method_no_argument(builder, syntax_node, "high"),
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
                        lower_use(builder, "unit_category"),
                        "has",
                        _call_method_no_argument(builder, builder.use("component"), "unit"),
                    ),
                    builder.equal(
                        builder.call_method(
                            lower_use(builder, "unit_category"),
                            "get",
                            _call_method_no_argument(builder, builder.use("component"), "unit"),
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
                        _call_method_no_argument(builder, builder.use("component"), "number"),
                        builder.module_builder.as_(builder.number(0), _double(builder)),
                    ),
                ),
            )
        numeric_cases.append((name, condition))
    # single(m): the ends of `syntax_node` itself (no multiplier) from `position`
    _implement_function(
        builder,
        statements,
        "single",
        match_type,
        builder.list_type(int_type(builder)),
        body(
            builder,
            builder.let("node_kind", _call_method_no_argument(builder, syntax_node, "kind")),
            builder.let("node_name", _call_method_no_argument(builder, syntax_node, "name")),
            # A sequence: a comma of the grammar is omitted when every term before it matched nothing (it stays at
            # the start), or when every term after it does (the positions in `empty_positions`, which only empty matches
            # keep); adjacent commas, the terms between them empty, are one (css-values-4 2.6).
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("sequence")),
                builder.sequence(
                    builder.let(
                        "positions", builder.list_new(builder.list_type(int_type(builder)), integers(position))
                    ),
                    builder.let("empty_positions", builder.list_new(builder.list_type(int_type(builder)), integers())),
                    builder.foreach(
                        _call_method_no_argument(builder, syntax_node, "children"),
                        "child",
                        builder.sequence(
                            builder.let("next_positions", integers()),
                            builder.let("next_empty_positions", integers()),
                            builder.if_else(
                                _all(
                                    builder,
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("child"), "kind"),
                                        builder.string("delim"),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("child"), "name"),
                                        builder.string(","),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("child"), "min"),
                                        _integer(builder, 1),
                                    ),
                                    builder.equal(
                                        _call_method_no_argument(builder, builder.use("child"), "max"),
                                        _integer(builder, 1),
                                    ),
                                ),
                                builder.sequence(
                                    builder.foreach(
                                        _get(builder, builder.use("positions"), _integer(builder, 0)),
                                        "reached_position",
                                        builder.if_else(
                                            builder.equal(builder.use("reached_position"), position),
                                            _call_record(
                                                builder,
                                                "extend",
                                                entry("out", builder.use("next_positions")),
                                                entry("more", integers(builder.use("reached_position"))),
                                            ),
                                            builder.sequence(
                                                _call_record(
                                                    builder,
                                                    "extend",
                                                    entry("out", builder.use("next_empty_positions")),
                                                    entry("more", integers(builder.use("reached_position"))),
                                                ),
                                                builder.if_only(
                                                    _all(
                                                        builder,
                                                        _less_than(
                                                            builder,
                                                            builder.use("reached_position"),
                                                            _length(builder, components),
                                                        ),
                                                        builder.equal(
                                                            _call_method_no_argument(
                                                                builder,
                                                                _get(
                                                                    builder, components, builder.use("reached_position")
                                                                ),
                                                                "kind",
                                                            ),
                                                            builder.string("delim"),
                                                        ),
                                                        builder.equal(
                                                            _call_method_no_argument(
                                                                builder,
                                                                _get(
                                                                    builder, components, builder.use("reached_position")
                                                                ),
                                                                "name",
                                                            ),
                                                            builder.string(","),
                                                        ),
                                                    ),
                                                    _call_record(
                                                        builder,
                                                        "extend",
                                                        entry("out", builder.use("next_positions")),
                                                        entry(
                                                            "more",
                                                            integers(
                                                                _add(
                                                                    builder,
                                                                    builder.use("reached_position"),
                                                                    _integer(builder, 1),
                                                                )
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
                                        entry("out", builder.use("next_empty_positions")),
                                        entry(
                                            "more", _get(builder, builder.use("empty_positions"), _integer(builder, 0))
                                        ),
                                    ),
                                ),
                                builder.sequence(
                                    builder.foreach(
                                        _get(builder, builder.use("positions"), _integer(builder, 0)),
                                        "reached_position",
                                        _call_record(
                                            builder,
                                            "extend",
                                            entry("out", builder.use("next_positions")),
                                            entry(
                                                "more",
                                                _call(
                                                    builder,
                                                    "ends",
                                                    match_arguments(
                                                        syntax_node=builder.use("child"),
                                                        position=builder.use("reached_position"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        _get(builder, builder.use("empty_positions"), _integer(builder, 0)),
                                        "empty_position",
                                        builder.foreach(
                                            _call(
                                                builder,
                                                "ends",
                                                match_arguments(
                                                    syntax_node=builder.use("child"),
                                                    position=builder.use("empty_position"),
                                                ),
                                            ),
                                            "empty_end",
                                            builder.if_only(
                                                builder.equal(builder.use("empty_end"), builder.use("empty_position")),
                                                _call_record(
                                                    builder,
                                                    "extend",
                                                    entry("out", builder.use("next_empty_positions")),
                                                    entry("more", integers(builder.use("empty_position"))),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("positions"),
                                "set",
                                builder.tuple(_integer(builder, 0), builder.use("next_positions")),
                            ),
                            builder.call_method(
                                builder.use("empty_positions"),
                                "set",
                                builder.tuple(_integer(builder, 0), builder.use("next_empty_positions")),
                            ),
                        ),
                    ),
                    builder.let("all_ends", _get(builder, builder.use("positions"), _integer(builder, 0))),
                    _call_record(
                        builder,
                        "extend",
                        entry("out", builder.use("all_ends")),
                        entry("more", _get(builder, builder.use("empty_positions"), _integer(builder, 0))),
                    ),
                    return_method(builder, builder.use("all_ends")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("one")),
                builder.sequence(
                    builder.let("alternative_ends", integers()),
                    builder.foreach(
                        _call_method_no_argument(builder, syntax_node, "children"),
                        "child",
                        _call_record(
                            builder,
                            "extend",
                            entry("out", builder.use("alternative_ends")),
                            entry("more", _call(builder, "ends", match_arguments(syntax_node=builder.use("child")))),
                        ),
                    ),
                    return_method(builder, builder.use("alternative_ends")),
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("node_kind"), builder.string("any")),
                    builder.equal(builder.use("node_kind"), builder.string("all")),
                ),
                return_method(
                    builder,
                    _call_record(
                        builder,
                        "permutations",
                        entry("match", match),
                        entry("operands", _call_method_no_argument(builder, syntax_node, "children")),
                        entry("components", components),
                        entry("position", position),
                        entry("context", context),
                        entry("all", builder.equal(builder.use("node_kind"), builder.string("all"))),
                    ),
                ),
            ),
            # a property's syntax
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("property")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.call_method(lower_use(builder, "property_table"), "has", builder.use("node_name"))
                        ),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("match", match),
                                entry(
                                    "what",
                                    builder.concatenate(
                                        builder.string("<'"), builder.use("node_name"), builder.string("'>")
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
                            entry("match", match),
                            entry("key", builder.concatenate(builder.string("p "), builder.use("node_name"))),
                            entry(
                                "syntax",
                                builder.call_method(
                                    lower_use(builder, "property_table"), "get", builder.use("node_name")
                                ),
                            ),
                            entry("components", components),
                            entry("position", position),
                            entry(
                                "context",
                                _call_record(
                                    builder,
                                    "context_in",
                                    entry("context", context),
                                    entry("name", builder.use("node_name")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # a function's syntax: the one scoped to the context, else the unscoped one
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("function_reference")),
                builder.sequence(
                    builder.let(
                        "function_key",
                        _call_record(
                            builder,
                            "scope_function",
                            entry("name", builder.use("node_name")),
                            entry("context", context),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                lower_use(builder, "function_table"), "has", builder.use("function_key")
                            )
                        ),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("match", match),
                                entry(
                                    "what",
                                    builder.concatenate(
                                        builder.string("<"), builder.use("node_name"), builder.string(">")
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
                            entry("match", match),
                            entry("key", builder.concatenate(builder.string("f "), builder.use("function_key"))),
                            entry(
                                "syntax",
                                builder.call_method(
                                    lower_use(builder, "function_table"), "get", builder.use("function_key")
                                ),
                            ),
                            entry("components", components),
                            entry("position", position),
                            entry(
                                "context",
                                _call_record(
                                    builder,
                                    "context_in",
                                    entry("context", context),
                                    entry("name", builder.use("node_name")),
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
                    builder.equal(builder.use("node_kind"), builder.string("type")),
                    builder.equal(builder.use("node_name"), builder.string("whole-value")),
                ),
                builder.sequence(
                    builder.let("whole_property", _get(builder, context, _integer(builder, 0))),
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                lower_use(builder, "property_table"), "has", builder.use("whole_property")
                            )
                        ),
                        builder.sequence(
                            _call_record(
                                builder,
                                "missing",
                                entry("match", match),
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
                            entry("match", match),
                            entry("key", builder.concatenate(builder.string("p "), builder.use("whole_property"))),
                            entry(
                                "syntax",
                                builder.call_method(
                                    lower_use(builder, "property_table"), "get", builder.use("whole_property")
                                ),
                            ),
                            entry("components", components),
                            entry("position", position),
                            entry("context", context),
                        ),
                    ),
                ),
            ),
            # `<boolean-expr[ T ]>` (css-values-5): its syntax with each `<boolean-expr-group>` the group over T,
            # `T | ( <boolean-expr[ T ]> ) | <general-enclosed>`
            builder.if_only(
                and_bool(
                    builder,
                    builder.equal(builder.use("node_kind"), builder.string("type")),
                    _call_record(
                        builder,
                        "starts",
                        entry("text", builder.use("node_name")),
                        entry("prefix", builder.string("boolean-expr[")),
                    ),
                ),
                builder.sequence(
                    builder.let("name_codes", _call(builder, "codes", builder.use("node_name"))),
                    builder.let(
                        "parameter",
                        _call_record(
                            builder,
                            "slice",
                            entry("character_codes", builder.use("name_codes")),
                            entry("from", _integer(builder, len("boolean-expr["))),
                            entry(
                                "to",
                                _subtract(builder, _length(builder, builder.use("name_codes")), _integer(builder, 1)),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        _call_record(
                            builder,
                            "by_syntax",
                            entry("match", match),
                            entry("key", builder.concatenate(builder.string("t "), builder.use("node_name"))),
                            entry(
                                "syntax",
                                _call_record(
                                    builder,
                                    "replace",
                                    entry(
                                        "text",
                                        builder.call_method(
                                            lower_use(builder, "type_table"), "get", builder.string("boolean-expr")
                                        ),
                                    ),
                                    entry("part", builder.string("<boolean-expr-group>")),
                                    entry(
                                        "with",
                                        builder.concatenate(
                                            builder.string("[ "),
                                            builder.use("parameter"),
                                            builder.string(" | ( <"),
                                            builder.use("node_name"),
                                            builder.string("> ) | <general-enclosed> ]"),
                                        ),
                                    ),
                                ),
                            ),
                            entry("components", components),
                            entry("position", position),
                            entry(
                                "context",
                                _call_record(
                                    builder,
                                    "context_in",
                                    entry("context", context),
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
                    builder.equal(builder.use("node_kind"), builder.string("type")),
                    _string_equal_any(builder, builder.use("node_name"), ["declaration-value", "any-value"]),
                ),
                builder.sequence(
                    builder.let("run_ends", integers()),
                    builder.let("run_end", _add(builder, position, _integer(builder, 1))),
                    _while(
                        builder,
                        "run_loop",
                        builder.module_builder.operator_le(builder.use("run_end"), _length(builder, components)),
                        push(builder, builder.use("run_ends"), builder.use("run_end")),
                        builder.increment(builder.use("run_end")),
                    ),
                    return_method(builder, builder.use("run_ends")),
                ),
            ),
            builder.return_(_call(builder, "single_component", match_arguments())),
        ),
    )
    # single_component(m): the ends of the kinds that take one component (split from `single`: a JVM method is bounded)
    _implement_function(
        builder,
        statements,
        "single_component",
        match_type,
        builder.list_type(int_type(builder)),
        body(
            builder,
            builder.let("node_kind", _call_method_no_argument(builder, syntax_node, "kind")),
            builder.let("node_name", _call_method_no_argument(builder, syntax_node, "name")),
            builder.if_only(at_end, return_method(builder, integers())),
            builder.let("component", component),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("keyword")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            builder.equal(
                                lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                builder.use("node_name"),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("delim")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("delim")),
                            builder.equal(
                                _call_method_no_argument(builder, builder.use("component"), "name"),
                                builder.use("node_name"),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("literal")),
                return_method(
                    builder,
                    builder.if_else(
                        builder.equal(
                            lowercase(_call_method_no_argument(builder, builder.use("component"), "text")),
                            builder.use("node_name"),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("function")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            and_bool(
                                builder,
                                builder.equal(
                                    lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                    builder.use("node_name"),
                                ),
                                _call_record(
                                    builder,
                                    "inner",
                                    entry("match", match),
                                    entry("syntax_node", syntax_node),
                                    entry(
                                        "arguments",
                                        _call_method_no_argument(builder, builder.use("component"), "arguments"),
                                    ),
                                    entry("context", context),
                                ),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("any_function")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _call_record(
                                builder,
                                "inner",
                                entry("match", match),
                                entry("syntax_node", syntax_node),
                                entry(
                                    "arguments",
                                    _call_method_no_argument(builder, builder.use("component"), "arguments"),
                                ),
                                entry("context", context),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            # `<style-feature-name>` (css-conditional-5): a property of the spec or a custom property
            builder.if_only(
                builder.equal(builder.use("node_name"), builder.string("style-feature-name")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            or_bool(
                                builder,
                                builder.call_method(
                                    lower_use(builder, "property_table"),
                                    "has",
                                    lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                ),
                                _call_record(
                                    builder,
                                    "starts",
                                    entry("text", _call_method_no_argument(builder, builder.use("component"), "name")),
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
                builder.equal(builder.use("node_kind"), builder.string("parentheses")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("block")),
                            _call_record(
                                builder,
                                "inner",
                                entry("match", match),
                                entry("syntax_node", syntax_node),
                                entry(
                                    "arguments",
                                    _call_method_no_argument(builder, builder.use("component"), "arguments"),
                                ),
                                entry("context", context),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            # a `{...}` block appears only in at-rule syntaxes: no value holds one
            builder.if_only(
                builder.equal(builder.use("node_kind"), builder.string("curly")), return_method(builder, integers())
            ),
            # a type: the basic types by kind, a math function for any numeric type, then the spec's types
            *[
                builder.if_only(
                    builder.equal(builder.use("node_name"), builder.string(name)),
                    return_method(
                        builder, builder.if_else(_string_equal_any(builder, kind_of_component, kinds), one, integers())
                    ),
                )
                for name, kinds in KIND_TYPES.items()
            ],
            builder.if_only(
                builder.equal(builder.use("node_name"), builder.string("custom-ident")),
                return_method(
                    builder,
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("ident")),
                            builder.not_(
                                _string_equal_any(
                                    builder,
                                    lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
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
                    builder, builder.use("node_name"), ["dashed-ident", "custom-property-name", "extension-name"]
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
                                entry("text", _call_method_no_argument(builder, builder.use("component"), "name")),
                                entry("prefix", builder.string("--")),
                            ),
                        ),
                        one,
                        integers(),
                    ),
                ),
            ),
            builder.if_only(
                _string_equal_any(builder, builder.use("node_name"), list(NUMERIC_TYPES)),
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _string_equal_any(
                                builder,
                                lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                MATH_FUNCTIONS,
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "math_function",
                                builder.concatenate(
                                    lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                    builder.string("()"),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(
                                    builder.call_method(
                                        lower_use(builder, "function_table"), "has", builder.use("math_function")
                                    )
                                ),
                                builder.sequence(
                                    _call_record(
                                        builder,
                                        "missing",
                                        entry("match", match),
                                        entry(
                                            "what",
                                            builder.concatenate(
                                                builder.string("<"), builder.use("math_function"), builder.string(">")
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
                                    entry("match", match),
                                    entry(
                                        "key", builder.concatenate(builder.string("f "), builder.use("math_function"))
                                    ),
                                    entry(
                                        "syntax",
                                        builder.call_method(
                                            lower_use(builder, "function_table"), "get", builder.use("math_function")
                                        ),
                                    ),
                                    entry("components", components),
                                    entry("position", position),
                                    entry(
                                        "context",
                                        _call_record(
                                            builder,
                                            "context_in",
                                            entry("context", context),
                                            entry("name", builder.use("math_function")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *[
                        builder.if_only(
                            builder.equal(builder.use("node_name"), builder.string(name)),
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
                        builder.call_method(lower_use(builder, "type_table"), "has", builder.use("node_name")),
                        builder.not_(
                            builder.equal(
                                builder.call_method(lower_use(builder, "type_table"), "get", builder.use("node_name")),
                                builder.string(""),
                            )
                        ),
                    )
                ),
                builder.sequence(
                    _call_record(
                        builder,
                        "missing",
                        entry("match", match),
                        entry(
                            "what",
                            builder.concatenate(builder.string("<"), builder.use("node_name"), builder.string(">")),
                        ),
                    ),
                    return_method(builder, integers()),
                ),
            ),
            builder.let(
                "type_ends",
                _call_record(
                    builder,
                    "by_syntax",
                    entry("match", match),
                    entry("key", builder.concatenate(builder.string("t "), builder.use("node_name"))),
                    entry(
                        "syntax", builder.call_method(lower_use(builder, "type_table"), "get", builder.use("node_name"))
                    ),
                    entry("components", components),
                    entry("position", position),
                    entry(
                        "context",
                        _call_record(
                            builder,
                            "context_in",
                            entry("context", context),
                            entry(
                                "name",
                                builder.concatenate(builder.string("<"), builder.use("node_name"), builder.string(">")),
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
                return_method(builder, builder.if_else(in_range(), builder.use("type_ends"), integers())),
            ),
            builder.return_(builder.use("type_ends")),
        ),
    )
    # substituted(values): whether a component (or one inside a function or block) is an arbitrary substitution
    _implement_function(
        builder,
        statements,
        "substituted",
        builder.list_type(object_type(builder, "component_value")),
        bool_type(builder),
        body(
            builder,
            builder.foreach(
                builder.use("arg"),
                "component",
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(kind_of_component, builder.string("function")),
                            _string_equal_any(
                                builder,
                                lowercase(_call_method_no_argument(builder, builder.use("component"), "name")),
                                SUBSTITUTION_FUNCTIONS,
                            ),
                        ),
                        return_method(builder, bool_true(builder)),
                    ),
                    builder.if_only(
                        _call(
                            builder,
                            "substituted",
                            _call_method_no_argument(builder, builder.use("component"), "arguments"),
                        ),
                        return_method(builder, bool_true(builder)),
                    ),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    # check({checked, at}): the declaration `checked` checked as a property (`at` empty) or a descriptor of the at-rule
    # `at`
    declaration_argument = argument(builder, "checked")
    declaration_name = _call_method_no_argument(builder, declaration_argument, "name")
    declaration_loc = _call_method_no_argument(builder, declaration_argument, "loc")
    declaration_values = _call_method_no_argument(builder, declaration_argument, "values")
    _implement_function(
        builder,
        statements,
        "check",
        builder.record(entry("checked", object_type(builder, "declaration")), entry("at", string_type(builder))),
        None,
        body(
            builder,
            builder.let("name", declaration_name),
            builder.let("declaration_values", declaration_values),
            builder.let("as_property", builder.equal(argument(builder, "at"), builder.string(""))),
            builder.if_only(
                and_bool(
                    builder,
                    builder.use("as_property"),
                    _call_record(
                        builder, "starts", entry("text", builder.use("name")), entry("prefix", builder.string("--"))
                    ),
                ),
                builder.module_builder.return_label("method"),
            ),
            builder.let(
                "key",
                builder.if_else(
                    builder.use("as_property"),
                    builder.use("name"),
                    builder.concatenate(argument(builder, "at"), builder.string(" "), builder.use("name")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.if_else(
                        builder.use("as_property"),
                        builder.call_method(lower_use(builder, "property_table"), "has", builder.use("key")),
                        builder.call_method(lower_use(builder, "descriptor_table"), "has", builder.use("key")),
                    )
                ),
                _fail(
                    builder,
                    declaration_loc,
                    builder.if_else(
                        builder.use("as_property"),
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
                "declaration_syntax",
                builder.if_else(
                    builder.use("as_property"),
                    builder.call_method(lower_use(builder, "property_table"), "get", builder.use("key")),
                    builder.call_method(lower_use(builder, "descriptor_table"), "get", builder.use("key")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("declaration_syntax"), builder.string("")),
                _fail(
                    builder,
                    declaration_loc,
                    builder.concatenate(builder.string("css: the spec gives no syntax for "), builder.use("key")),
                ),
            ),
            builder.if_only(
                builder.equal(_length(builder, builder.use("declaration_values")), _integer(builder, 0)),
                _fail(
                    builder,
                    declaration_loc,
                    builder.concatenate(builder.string("css: no value for "), builder.use("name")),
                ),
            ),
            builder.if_only(
                _all(
                    builder,
                    builder.use("as_property"),
                    builder.equal(_length(builder, builder.use("declaration_values")), _integer(builder, 1)),
                    builder.equal(
                        _call_method_no_argument(
                            builder, _get(builder, builder.use("declaration_values"), _integer(builder, 0)), "kind"
                        ),
                        builder.string("ident"),
                    ),
                    _string_equal_any(
                        builder,
                        lowercase(
                            _call_method_no_argument(
                                builder, _get(builder, builder.use("declaration_values"), _integer(builder, 0)), "name"
                            )
                        ),
                        CSS_WIDE_KEYWORDS,
                    ),
                ),
                builder.module_builder.return_label("method"),
            ),
            builder.if_only(
                _call(builder, "substituted", builder.use("declaration_values")),
                builder.module_builder.return_label("method"),
            ),
            builder.let(
                "match",
                construct(
                    builder,
                    "match_state",
                    entry("cache", builder.map_new(string_type(builder), lowered_object_type(builder, "syntax_node"))),
                    entry("missing", builder.string_list()),
                ),
            ),
            builder.let("ok", bool_false(builder)),
            builder.foreach(
                _call_record(
                    builder,
                    "by_syntax",
                    entry("match", builder.use("match")),
                    entry("key", builder.concatenate(builder.string("d "), builder.use("key"))),
                    entry("syntax", builder.use("declaration_syntax")),
                    entry("components", builder.use("declaration_values")),
                    entry("position", _integer(builder, 0)),
                    entry(
                        "context",
                        builder.string_list(
                            builder.if_else(builder.use("as_property"), builder.use("name"), argument(builder, "at"))
                        ),
                    ),
                ),
                "end_position",
                builder.if_only(
                    builder.equal(builder.use("end_position"), _length(builder, builder.use("declaration_values"))),
                    builder.module_builder.set(builder.use("ok"), bool_true(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("ok")),
                builder.sequence(
                    builder.let("missing_types", _call_method_no_argument(builder, builder.use("match"), "missing")),
                    _fail(
                        builder,
                        declaration_loc,
                        builder.concatenate(
                            builder.string("css: `"),
                            builder.use("name"),
                            builder.string(": "),
                            _call(builder, "join", builder.use("declaration_values")),
                            builder.string("` does not match its syntax `"),
                            builder.use("declaration_syntax"),
                            builder.string("`"),
                            builder.if_else(
                                builder.module_builder.operator_gt(
                                    _length(builder, builder.use("missing_types")), _integer(builder, 0)
                                ),
                                builder.concatenate(
                                    builder.string(" (the spec gives no grammar for "),
                                    builder.join(builder.use("missing_types"), ", "),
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
        entry("declarations", declarations),
        entry("children", builder.list_new(lowered_object_type(builder, "node"))),
        entry("loc", loc_),
    )


def _at_form(builder, syntax, forms):
    """Whether the at-rule syntax text `syntax` has one of the block bodies `forms` (`{ <rule-list> }`, ...)."""
    return _any(
        builder,
        *[
            _call_record(
                builder,
                "contains",
                entry("text", syntax),
                entry("part", builder.string(form)),
            )
            for form in forms
        ],
    )


AT_RULE_BODIES = ["{ <rule-list> }", "{ <qualified-rule-list> }", "{ <block-contents> }"]
AT_DECLARATION_BODIES = ["{ <declaration-list> }", "{ <declaration-rule-list> }"]


def _rule_functions(builder, statements):
    component_value_list = builder.list_type(object_type(builder, "component_value"))
    declaration_list = builder.list_type(object_type(builder, "declaration"))
    loc_field = entry("loc", _loc_type(builder))
    # contains({text, part})
    _implement_function(
        builder,
        statements,
        "contains",
        builder.record(entry("text", string_type(builder)), entry("part", string_type(builder))),
        bool_type(builder),
        body(
            builder,
            builder.let("text_codes", _call(builder, "codes", argument(builder, "text"))),
            builder.let("part_codes", _call(builder, "codes", argument(builder, "part"))),
            builder.let("i", _integer(builder, 0)),
            _while(
                builder,
                "contains_loop",
                builder.module_builder.operator_le(
                    _add(builder, builder.use("i"), _length(builder, builder.use("part_codes"))),
                    _length(builder, builder.use("text_codes")),
                ),
                builder.if_only(
                    builder.equal(
                        _call_record(
                            builder,
                            "slice",
                            entry("character_codes", builder.use("text_codes")),
                            entry("from", builder.use("i")),
                            entry("to", _add(builder, builder.use("i"), _length(builder, builder.use("part_codes")))),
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
    # declaration_loc({name, values, important, loc})
    _implement_function(
        builder,
        statements,
        "declaration_loc",
        builder.record(
            entry("name", string_type(builder)),
            entry("values", component_value_list),
            entry("important", bool_type(builder)),
            loc_field,
        ),
        object_type(builder, "declaration"),
        builder.sequence(
            builder.if_only(
                builder.not_(_call(builder, "identifier_ok", argument(builder, "name"))),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS property name: "), argument(builder, "name")),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "declaration",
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
                    builder.list_new(lowered_object_type(builder, "declaration")),
                    builder.option_none(_loc_type(builder)),
                )
            )
        ),
    )
    some_loc = builder.option_some(_loc_type(builder), argument(builder, "loc"))
    # rule_loc({parent, selector, declarations, loc})
    _implement_function(
        builder,
        statements,
        "rule_loc",
        builder.record(
            entry("parent", object_type(builder, "node")),
            entry("selector", string_type(builder)),
            entry("declarations", declaration_list),
            loc_field,
        ),
        object_type(builder, "node"),
        builder.sequence(
            builder.foreach(
                argument(builder, "declarations"),
                "declared",
                _call_record(
                    builder,
                    "check",
                    entry("checked", builder.use("declared")),
                    entry("at", builder.string_constant("")),
                ),
            ),
            builder.let(
                "added_node",
                _node(builder, "rule", argument(builder, "selector"), argument(builder, "declarations"), some_loc),
            ),
            builder.call_method(argument(builder, "parent"), "add_child", builder.use("added_node")),
            builder.return_(builder.use("added_node")),
        ),
    )

    def at_checked(forms, what):
        return builder.sequence(
            builder.if_only(
                builder.not_(
                    builder.call_method(lower_use(builder, "at_rule_table"), "has", argument(builder, "name"))
                ),
                _fail(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(builder.string("css: not a CSS at-rule: "), argument(builder, "name")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    _at_form(
                        builder,
                        builder.call_method(lower_use(builder, "at_rule_table"), "get", argument(builder, "name")),
                        forms,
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
                "added_node",
                _node(builder, "at", head(), builder.list_new(lowered_object_type(builder, "declaration")), some_loc),
            ),
            builder.call_method(argument(builder, "parent"), "add_child", builder.use("added_node")),
            builder.return_(builder.use("added_node")),
        ),
    )
    _implement_function(
        builder,
        statements,
        "at_declarations_loc",
        builder.record(*at_fields, entry("declarations", declaration_list), loc_field),
        object_type(builder, "node"),
        builder.sequence(
            at_checked(AT_DECLARATION_BODIES, "an at-rule holding declarations"),
            builder.foreach(
                argument(builder, "declarations"),
                "declared",
                _call_record(
                    builder, "check", entry("checked", builder.use("declared")), entry("at", argument(builder, "name"))
                ),
            ),
            builder.let("added_node", _node(builder, "at", head(), argument(builder, "declarations"), some_loc)),
            builder.call_method(argument(builder, "parent"), "add_child", builder.use("added_node")),
            builder.return_(builder.use("added_node")),
        ),
    )
    _implement_function(
        builder,
        statements,
        "at_statement_loc",
        builder.record(*at_fields, loc_field),
        None,
        builder.sequence(
            builder.if_only(
                builder.not_(
                    builder.call_method(lower_use(builder, "at_rule_table"), "has", argument(builder, "name"))
                ),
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
                        entry(
                            "text",
                            builder.call_method(lower_use(builder, "at_rule_table"), "get", argument(builder, "name")),
                        ),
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
                "add_child",
                _node(
                    builder,
                    "statement",
                    head(),
                    builder.list_new(lowered_object_type(builder, "declaration")),
                    some_loc,
                ),
            ),
        ),
    )
    # lines({node, depth, texts, frames, table}): the node's lines (a sheet's root holds only its children)
    node_argument = argument(builder, "node")
    indent = builder.use("indent")

    def line(text, frame):
        return builder.sequence(
            push(builder, argument(builder, "texts"), text), push(builder, argument(builder, "frames"), frame)
        )

    _implement_function(
        builder,
        statements,
        "lines",
        builder.record(
            entry("node", object_type(builder, "node")),
            entry("depth", int_type(builder)),
            entry("texts", builder.list_type(string_type(builder))),
            entry("frames", builder.list_type(_option_type(builder, int_type(builder)))),
            entry("table", builder.field(builder.use("srcmap"), "table_type")),
        ),
        None,
        builder.sequence(
            builder.let("kind", _call_method_no_argument(builder, node_argument, "kind")),
            builder.let("indents", builder.string_list()),
            builder.let("level", _integer(builder, 0)),
            _while(
                builder,
                "indent_loop",
                _less_than(builder, builder.use("level"), argument(builder, "depth")),
                push(builder, builder.use("indents"), builder.string(RENDER_INDENT)),
                builder.increment(builder.use("level")),
            ),
            builder.let("indent", builder.join(builder.use("indents"), "")),
            builder.let(
                "frame",
                builder.if_else(
                    builder.field(_call_method_no_argument(builder, node_argument, "loc"), "is_some"),
                    builder.option_some(
                        int_type(builder),
                        builder.call_method(
                            argument(builder, "table"),
                            "index",
                            builder.field(_call_method_no_argument(builder, node_argument, "loc"), "value"),
                        ),
                    ),
                    builder.option_none(int_type(builder)),
                ),
            ),
            builder.if_else(
                builder.equal(builder.use("kind"), builder.string("statement")),
                line(
                    builder.concatenate(
                        indent, _call_method_no_argument(builder, node_argument, "head"), builder.string(";")
                    ),
                    builder.use("frame"),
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
                            builder.use("frame"),
                        ),
                    ),
                    builder.foreach(
                        _call_method_no_argument(builder, node_argument, "declarations"),
                        "declared",
                        line(
                            builder.concatenate(
                                indent,
                                builder.string(RENDER_INDENT),
                                _call_method_no_argument(builder, builder.use("declared"), "name"),
                                builder.string(": "),
                                _call(
                                    builder,
                                    "join",
                                    _call_method_no_argument(builder, builder.use("declared"), "values"),
                                ),
                                builder.if_else(
                                    _call_method_no_argument(builder, builder.use("declared"), "important"),
                                    builder.string_constant(" !important"),
                                    builder.string_constant(""),
                                ),
                                builder.string(";"),
                            ),
                            builder.option_some(
                                int_type(builder),
                                builder.call_method(
                                    argument(builder, "table"),
                                    "index",
                                    _call_method_no_argument(builder, builder.use("declared"), "loc"),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        _call_method_no_argument(builder, node_argument, "children"),
                        "child_node",
                        _call_record(
                            builder,
                            "lines",
                            entry("node", builder.use("child_node")),
                            entry("depth", builder.use("inner")),
                            entry("texts", argument(builder, "texts")),
                            entry("frames", argument(builder, "frames")),
                            entry("table", argument(builder, "table")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("kind"), builder.string("root"))),
                        line(builder.concatenate(indent, builder.string("}")), builder.use("frame")),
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
                "table", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
            ),
            builder.let("texts", builder.string_list()),
            builder.let("line_frames", builder.list_new(_option_type(builder, int_type(builder)))),
            _call_record(
                builder,
                "lines",
                entry("node", outer(builder)),
                entry("depth", _integer(builder, 0)),
                entry("texts", builder.use("texts")),
                entry("frames", builder.use("line_frames")),
                entry("table", builder.use("table")),
            ),
            builder.return_(
                builder.record(
                    entry("css", builder.concatenate(builder.join(builder.use("texts"), "\n"), builder.string("\n"))),
                    entry(
                        "map",
                        builder.call_method(
                            builder.use("table"),
                            "map",
                            builder.record(
                                entry("frames", argument(builder, "frames")), entry("lines", builder.use("line_frames"))
                            ),
                        ),
                    ),
                    entry("frames", builder.call_method(builder.use("table"), "render", builder.tuple())),
                )
            ),
        ),
    )


# ---- component types ----


def _component_types(builder, statements):
    """`component_type{name, category, value_type}`: a component type (`px`, `ident`, ...), the component value object
    `value_type` viewed as its own type: nothing converts into it but a number (`dimension`, `percentage`, `number`,
    `integer`) or a string (the text categories), and it converts to `value`."""
    define_interface(builder, statements, "component_type_interface", entry("name", string_type(builder)))
    define_object(
        builder,
        statements,
        "component_type",
        "css component type",
        builder.record(
            entry("name", string_type(builder)),
            entry("category", string_type(builder)),
            entry("value_type", builder.module_builder.eval_type()),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("component_type"),
            object_type(builder, "component_type_interface"),
            entry("name", inner_field(builder, "name")),
        )
    )
    numeric = _string_equal_any(
        builder, inner_field(builder, "category"), ["dimension", "percentage", "number", "integer"]
    )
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
        "component_type",
        builder.concatenate(builder.string("css."), inner_field(builder, "name")),
        type_aspect(builder, xx(builder), inner_field(builder, "value_type"), argument(builder, "key")),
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
                builder.equal(inner_field(builder, "category"), builder.string("integer")),
                builder.sequence(
                    builder.let(
                        "long_value",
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
                        "component",
                        staged(
                            builder.call(
                                builder.lower(lower_use(builder, "make_number")),
                                builder.record(
                                    entry(
                                        "number",
                                        builder.call_method(
                                            graft(builder, builder.use("long_value")), "to_float", _double(builder)
                                        ),
                                    ),
                                    entry("integer", bool_true(builder)),
                                    lowered_loc,
                                ),
                            )
                        ),
                    ),
                    return_method(builder, ok_code_value(builder, retag(builder.use("component"), outer(builder)))),
                ),
            ),
            builder.if_only(
                numeric,
                builder.sequence(
                    builder.let(
                        "double_value",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), _double(builder), argument(builder, "cv")),
                        ),
                    ),
                    builder.let(
                        "component",
                        builder.if_else(
                            builder.equal(inner_field(builder, "category"), builder.string("number")),
                            staged(
                                builder.call(
                                    builder.lower(lower_use(builder, "make_number")),
                                    builder.record(
                                        entry("number", graft(builder, builder.use("double_value"))),
                                        entry("integer", bool_false(builder)),
                                        lowered_loc,
                                    ),
                                )
                            ),
                            staged(
                                builder.call(
                                    builder.lower(lower_use(builder, "make_dimension")),
                                    builder.record(
                                        entry("number", graft(builder, builder.use("double_value"))),
                                        entry(
                                            "unit",
                                            builder.lower(
                                                builder.if_else(
                                                    builder.equal(
                                                        inner_field(builder, "category"), builder.string("percentage")
                                                    ),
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
                    return_method(builder, ok_code_value(builder, retag(builder.use("component"), outer(builder)))),
                ),
            ),
            builder.let(
                "string_value",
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
                "component",
                staged(
                    builder.call(
                        builder.lower(lower_use(builder, "make_text")),
                        builder.record(
                            entry("category", builder.lower(inner_field(builder, "category"))),
                            entry("text", graft(builder, builder.use("string_value"))),
                            lowered_loc,
                        ),
                    )
                ),
            ),
            builder.return_(ok_code_value(builder, retag(builder.use("component"), outer(builder)))),
        ),
        is_equal(builder, xx(builder), inner_field(builder, "value_type"), argument(builder, "dest_type")),
        body(
            builder,
            builder.return_(ok_code_value(builder, retag(argument(builder, "cv"), inner_field(builder, "value_type")))),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "component_type_interface"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "component_type_interface", "name"
                        ),
                    ),
                )
            ),
        ),
    )
    _implement_function(
        builder,
        statements,
        "component_type_of",
        builder.record(entry("name", string_type(builder)), entry("category", string_type(builder))),
        object_type(builder, "component_type"),
        builder.sequence(
            builder.return_(
                construct(
                    builder,
                    "component_type",
                    entry("name", argument(builder, "name")),
                    entry("category", argument(builder, "category")),
                    entry("value_type", lowered_object_type(builder, "component_value")),
                )
            )
        ),
    )


# ---- the const functions: the caller's location recorded ----

# name -> (implementation, its argument record from the caller's tuple `__arguments` (fields `0`, `1`, ...), yields)
CONST_FUNCTIONS = {
    "declaration": ("declaration_loc", [("name", 0), ("values", 1)], {"important": False}),
    "important": ("declaration_loc", [("name", 0), ("values", 1)], {"important": True}),
    "rule": ("rule_loc", [("parent", 0), ("selector", 1), ("declarations", 2)], {}),
    "at": ("at_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "at_declarations": ("at_declarations_loc", [("parent", 0), ("name", 1), ("prelude", 2), ("declarations", 3)], {}),
    "at_statement": ("at_statement_loc", [("parent", 0), ("name", 1), ("prelude", 2)], {}),
    "function": ("function_loc", [("name", 0), ("arguments", 1)], {}),
}


VOID_CONST_FUNCTIONS = ["at_statement"]


def _const_functions(builder, statements):
    for name, (implementation, fields, constants) in CONST_FUNCTIONS.items():
        record_fields = [
            entry(field, builder.module_builder.field(builder.use("__arguments"), builder.number(i)))
            for field, i in fields
        ]
        record_fields += [
            entry(field, bool_true(builder) if value else bool_false(builder)) for field, value in constants.items()
        ]
        record_fields.append(entry("loc", builder.lower(loc(builder))))
        const_function(
            builder,
            statements,
            name + "_const_function",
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
                                builder.let("__arguments", graft(builder, argument(builder, "argument"))),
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
    "format_number",
    "quoted",
    "identifier_ok",
    "unicode_range_ok",
    "replace",
    "join",
    "make_number",
    "make_dimension",
    "make_text",
    "function_loc",
    "parentheses",
    "syntax_lex",
    "syntax_parse_one",
    "syntax_parse_any",
    "syntax_parse_all",
    "syntax_parse_sequence",
    "syntax_parse_integer",
    "syntax_parse_term",
    "syntax_rewrap",
    "syntax_parse_atom",
    "number_of",
    "syntax_reference",
    "syntax_parse",
    "extend",
    "context_in",
    "scope_function",
    "grammar",
    "by_syntax",
    "missing",
    "ends",
    "permutations",
    "inner",
    "single",
    "single_component",
    "substituted",
    "check",
    "declaration_loc",
    "sheet",
    "rule_loc",
    "at_loc",
    "at_declarations_loc",
    "at_statement_loc",
    "lines",
    "component_type_of",
]

# Exported by name from the definitions (functions and const functions).
EXPORTED_FUNCTIONS = [
    "sheet",
    "parentheses",
    "identifier_ok",
    "rule_loc",
    "at_loc",
    "at_declarations_loc",
    "at_statement_loc",
    "declaration_loc",
]


def _upper(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("srcmap", builder.import_local("srcmap", source_map.FILE)))
    _spec(builder, statements)
    _hand_written(builder, statements)
    statements.append(builder.let("definer", builder.define()))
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
    statements.append(builder.finish(builder.use("definer")))
    out = [
        entry(function_name, builder.use(function_name)) for function_name in EXPORTED_FUNCTIONS + ["component_type_of"]
    ]
    out += [entry(name, builder.field(builder.use(name + "_const_function"), "func")) for name in CONST_FUNCTIONS]
    out += [
        entry("value", object_type(builder, "component_value")),
        entry("declaration_type", object_type(builder, "declaration")),
        entry("node_type", object_type(builder, "node")),
    ]
    statements.append(builder.return_(builder.record(*out)))
    return statements


# The module of the definitions (`module(builder, "definitions")`): the css module imports it as `definitions` and
# exports its functions and the component types.
DEFINITIONS_FILE = "css_definitions.atz"


def module(builder, part="css"):
    """The css module (`part` "css"), or the module of its definitions (`part` "definitions", `DEFINITIONS_FILE`)."""
    if part == "definitions":
        return _upper(builder)
    top = []
    top.append(builder.let("definitions", builder.import_local("definitions", DEFINITIONS_FILE)))
    exports = [
        entry(field, builder.field(builder.use("definitions"), field))
        for field in EXPORTED_FUNCTIONS + list(CONST_FUNCTIONS) + ["value", "declaration_type", "node_type"]
    ]
    for units in UNITS.values():
        for unit in units:
            exports.append(
                entry(
                    unit,
                    builder.call(
                        builder.field(builder.use("definitions"), "component_type_of"),
                        builder.record(
                            entry("name", builder.string(unit)), entry("category", builder.string("dimension"))
                        ),
                    ),
                )
            )
    for name, cat in COMPONENT_TYPES.items():
        exports.append(
            entry(
                name,
                builder.call(
                    builder.field(builder.use("definitions"), "component_type_of"),
                    builder.record(entry("name", builder.string(name)), entry("category", builder.string(cat))),
                ),
            )
        )
    top.append(builder.return_(builder.record(*exports)))
    return top
