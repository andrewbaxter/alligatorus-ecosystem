"""css-test.atz: a stylesheet through css.atz and css-classes.atz, written as a dir: style.css, its source map and
the frame sidecar (tests/css/css-test.att compares the text and checks the map).

Variants (`kind`): `app` the stylesheet; `error_*` one misuse each, every one a build failure: `error_value` a value
its property's syntax refuses, `error_range` a negative padding (its syntax's range is `[0,∞]`), `error_property` an
unknown property, `error_identifier` a dynamic string that is not an identifier, `error_unit` a percentage where the
property takes only lengths, `error_prose` a value a prose-defined type refuses (`<timeline-range-name>`),
`error_unicode_range` a dynamic string that is not a unicode range, `error_at` a block at-rule used as a statement,
`error_description` a property inside `@font-face` (not one of its descriptors).
"""

from ..source_builder import entry


def _css(builder, name):
    return builder.field(builder.use("css"), name)


def _as(builder, value, type_name):
    return builder.module_builder.as_(value, _css(builder, type_name))


def _number_as(builder, value, type_name):
    return _as(builder, builder.number(value), type_name)


def _string_as(builder, value, type_name):
    return _as(builder, builder.string(value), type_name)


def _declaration(builder, name, *values):
    return builder.call(_css(builder, "declaration"), builder.tuple(builder.string(name), builder.tuple(*values)))


def _rule(builder, parent, selector, *declarations):
    return builder.call(
        _css(builder, "rule"),
        builder.tuple(
            parent, builder.string(selector), builder.list_new(_css(builder, "declaration_type"), *declarations)
        ),
    )


def _directory(builder):
    bytes_type = builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())

    def utf8(text):
        return builder.call(builder.module_builder.eval_str_utf8(), text)

    return builder.return_(
        builder.call(
            builder.module_builder.builtin("dir"),
            builder.map_new(
                builder.module_builder.types_string(),
                bytes_type,
                entry(
                    "style.css",
                    utf8(
                        builder.concatenate(
                            builder.field(builder.use("out"), "css"),
                            builder.string("/*# sourceMappingURL=style.css.map */\n"),
                        )
                    ),
                ),
                entry("style.css.map", utf8(builder.field(builder.use("out"), "map"))),
                entry("frames.json", utf8(builder.field(builder.use("out"), "frames"))),
            ),
        )
    )


def _function(builder, name, *arguments):
    return builder.call(_css(builder, "function"), builder.tuple(builder.string(name), builder.tuple(*arguments)))


def _declarations(builder, *declarations):
    return builder.list_new(_css(builder, "declaration_type"), *declarations)


def _app(builder):
    out = []
    out.append(
        builder.call(
            _css(builder, "at_statement"),
            builder.tuple(builder.use("sheet"), builder.string("@import"), builder.string('url("base.css")')),
        )
    )
    out.append(
        builder.call(
            _css(builder, "at_declarations"),
            builder.tuple(
                builder.use("sheet"),
                builder.string("@font-face"),
                builder.string(""),
                _declarations(
                    builder,
                    _declaration(builder, "font-family", _string_as(builder, "Body", "string")),
                    _declaration(
                        builder, "font-weight", _number_as(builder, 400, "integer"), _number_as(builder, 700, "integer")
                    ),
                    _declaration(
                        builder,
                        "src",
                        _string_as(builder, "body.woff2", "url"),
                        _function(builder, "format", _string_as(builder, "woff2", "string")),
                        _string_as(builder, ",", "delim"),
                        _function(builder, "local", _string_as(builder, "Body", "string")),
                    ),
                    _declaration(
                        builder,
                        "unicode-range",
                        _string_as(builder, "U+0000-00FF", "urange"),
                        _string_as(builder, ",", "delim"),
                        _string_as(builder, "U+4??", "urange"),
                    ),
                    _declaration(builder, "font-display", _string_as(builder, "swap", "ident")),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "root",
            _rule(
                builder,
                builder.use("sheet"),
                ":root",
                _declaration(builder, "--gap", _number_as(builder, 8, "px")),
                _declaration(
                    builder, "color-scheme", _string_as(builder, "light", "ident"), _string_as(builder, "dark", "ident")
                ),
            ),
        )
    )
    out.append(builder.let("css_classes", builder.import_local("css_classes", "css-classes.atz")))
    out.append(
        builder.let(
            "maker",
            builder.call(
                builder.field(builder.use("css_classes"), "classes"),
                builder.tuple(builder.use("sheet"), builder.string("ui")),
            ),
        )
    )
    # a dynamic number: the columns' widths, computed
    out.append(builder.let("columns", builder.string_list()))
    out.append(builder.let("column_width", builder.module_builder.as_(builder.number(10), builder.types_double())))
    out.append(
        builder.foreach(
            builder.list_new(
                builder.module_builder.types_int(), builder.number(1), builder.number(2), builder.number(3)
            ),
            "i",
            builder.sequence(
                builder.module_builder.set(
                    builder.use("column_width"),
                    builder.module_builder.operator_mul(
                        builder.use("column_width"),
                        builder.module_builder.as_(builder.number(1.5), builder.types_double()),
                    ),
                ),
                builder.push(
                    builder.use("columns"),
                    builder.call(
                        builder.field(builder.use("css_classes"), "class_"),
                        builder.tuple(
                            builder.use("maker"),
                            _declarations(
                                builder,
                                _declaration(builder, "width", _as(builder, builder.use("column_width"), "px")),
                                _declaration(builder, "z-index", _as(builder, builder.use("i"), "integer")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "button",
            builder.call(
                builder.field(builder.use("css_classes"), "class_"),
                builder.tuple(
                    builder.use("maker"),
                    _declarations(
                        builder,
                        _declaration(
                            builder,
                            "display",
                            _string_as(builder, "inline", "ident"),
                            _string_as(builder, "flex", "ident"),
                        ),
                        _declaration(builder, "gap", _function(builder, "var", _string_as(builder, "--gap", "ident"))),
                        _declaration(
                            builder,
                            "background",
                            _function(
                                builder,
                                "rgb",
                                _number_as(builder, 255, "integer"),
                                _number_as(builder, 0, "integer"),
                                _number_as(builder, 0, "integer"),
                                _string_as(builder, "/", "delim"),
                                _number_as(builder, 50, "percentage"),
                            ),
                        ),
                        _declaration(
                            builder,
                            "border",
                            _number_as(builder, 1, "px"),
                            _string_as(builder, "solid", "ident"),
                            _string_as(builder, "currentColor", "ident"),
                        ),
                        builder.call(
                            _css(builder, "important"),
                            builder.tuple(
                                builder.string("transition"),
                                builder.tuple(
                                    _string_as(builder, "opacity", "ident"),
                                    _number_as(builder, 200, "ms"),
                                    _string_as(builder, "ease-in-out", "ident"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    # nested rules: a state of the class, and a rule under a media query
    out.append(
        builder.let(
            "hover",
            builder.call(
                _css(builder, "rule"),
                builder.tuple(
                    builder.use("sheet"),
                    builder.concatenate(builder.string("."), builder.use("button"), builder.string(":hover")),
                    _declarations(builder, _declaration(builder, "opacity", _number_as(builder, 0.75, "number"))),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "media",
            builder.call(
                _css(builder, "at"),
                builder.tuple(builder.use("sheet"), builder.string("@media"), builder.string("(max-width: 600px)")),
            ),
        )
    )
    out.append(
        builder.let(
            "narrow",
            builder.call(
                _css(builder, "rule"),
                builder.tuple(
                    builder.use("media"),
                    builder.concatenate(builder.string("."), builder.use("button")),
                    _declarations(
                        builder, _declaration(builder, "flex-direction", _string_as(builder, "column", "ident"))
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "inner",
            _rule(
                builder,
                builder.use("narrow"),
                "& > span",
                _declaration(builder, "margin", _number_as(builder, 0, "px"), _string_as(builder, "auto", "ident")),
            ),
        )
    )
    out.append(
        builder.let(
            "keyframes",
            builder.call(
                _css(builder, "at"),
                builder.tuple(builder.use("sheet"), builder.string("@keyframes"), builder.string("fade")),
            ),
        )
    )
    out.append(
        builder.let(
            "keyframe_from",
            _rule(
                builder,
                builder.use("keyframes"),
                "from",
                _declaration(builder, "opacity", _number_as(builder, 0, "number")),
            ),
        )
    )
    out.append(
        builder.let(
            "keyframe_to",
            _rule(
                builder,
                builder.use("keyframes"),
                "to",
                _declaration(builder, "opacity", _number_as(builder, 1, "number")),
            ),
        )
    )

    # common declarations across the grammar's constructs
    def number_value(value, type_name):
        return _number_as(builder, value, type_name)

    def string_value(value, type_name="ident"):
        return _string_as(builder, value, type_name)

    comma = string_value(",", "delim")
    slash = string_value("/", "delim")
    out.append(
        builder.let(
            "sample",
            _rule(
                builder,
                builder.use("sheet"),
                ".sample",
                _declaration(
                    builder,
                    "grid-template-columns",
                    _function(builder, "repeat", number_value(3, "integer"), comma, number_value(1, "fr")),
                ),
                _declaration(
                    builder,
                    "transform",
                    _function(builder, "translate", number_value(10, "px"), comma, number_value(20, "percentage")),
                    _function(builder, "rotate", number_value(45, "deg")),
                ),
                _declaration(
                    builder,
                    "box-shadow",
                    number_value(0, "integer"),
                    number_value(2, "px"),
                    number_value(4, "px"),
                    _function(
                        builder,
                        "rgb",
                        number_value(0, "integer"),
                        number_value(0, "integer"),
                        number_value(0, "integer"),
                        slash,
                        number_value(20, "percentage"),
                    ),
                    comma,
                    string_value("inset"),
                    number_value(0, "integer"),
                    number_value(0, "integer"),
                    number_value(0, "integer"),
                    number_value(1, "px"),
                    string_value("#fff", "hex"),
                ),
                _declaration(
                    builder,
                    "font",
                    string_value("italic"),
                    string_value("bold"),
                    number_value(12, "px"),
                    slash,
                    number_value(1.5, "number"),
                    string_value("Helvetica", "string"),
                    comma,
                    string_value("sans-serif"),
                ),
                _declaration(builder, "margin", number_value(0, "integer"), string_value("auto")),
                _declaration(
                    builder,
                    "flex",
                    number_value(1, "integer"),
                    number_value(1, "integer"),
                    number_value(0, "percentage"),
                ),
                _declaration(builder, "aspect-ratio", number_value(16, "integer"), slash, number_value(9, "integer")),
                _declaration(
                    builder,
                    "animation",
                    string_value("fade"),
                    number_value(1, "s"),
                    string_value("ease-in-out"),
                    string_value("infinite"),
                    string_value("alternate"),
                ),
                _declaration(
                    builder,
                    "background",
                    string_value("a.png", "url"),
                    string_value("no-repeat"),
                    string_value("center"),
                    slash,
                    string_value("cover"),
                    comma,
                    _function(
                        builder,
                        "linear-gradient",
                        string_value("to"),
                        string_value("right"),
                        comma,
                        string_value("red"),
                        comma,
                        string_value("blue"),
                    ),
                ),
                _declaration(
                    builder,
                    "grid-area",
                    number_value(1, "integer"),
                    slash,
                    number_value(2, "integer"),
                    slash,
                    number_value(3, "integer"),
                    slash,
                    number_value(4, "integer"),
                ),
                _declaration(
                    builder,
                    "transition",
                    string_value("opacity"),
                    number_value(0.3, "s"),
                    comma,
                    string_value("transform"),
                    number_value(0.3, "s"),
                    string_value("ease"),
                ),
                _declaration(
                    builder, "content", string_value("a", "string"), _function(builder, "counter", string_value("item"))
                ),
                _declaration(
                    builder,
                    "width",
                    _function(builder, "min", number_value(100, "percentage"), comma, number_value(600, "px")),
                ),
                _declaration(
                    builder,
                    "height",
                    _function(
                        builder,
                        "clamp",
                        number_value(1, "rem"),
                        comma,
                        number_value(2, "vw"),
                        comma,
                        number_value(3, "rem"),
                    ),
                ),
                _declaration(
                    builder,
                    "color",
                    _function(
                        builder,
                        "hsl",
                        number_value(120, "deg"),
                        number_value(50, "percentage"),
                        number_value(50, "percentage"),
                    ),
                ),
                _declaration(builder, "inset", number_value(0, "integer")),
                _declaration(builder, "position", string_value("sticky")),
                _declaration(builder, "line-height", number_value(1.5, "number")),
                _declaration(builder, "opacity", number_value(50, "percentage")),
                _declaration(builder, "cursor", string_value("pointer")),
                _declaration(builder, "user-select", string_value("none")),
                _declaration(builder, "border-radius", number_value(4, "px"), slash, number_value(2, "px")),
                _declaration(builder, "outline", string_value("inherit")),
                _declaration(builder, "animation-range-start", string_value("entry"), number_value(10, "percentage")),
                _declaration(
                    builder,
                    "clip",
                    _function(
                        builder,
                        "rect",
                        number_value(1, "px"),
                        comma,
                        string_value("auto"),
                        comma,
                        number_value(2, "px"),
                        comma,
                        number_value(3, "px"),
                    ),
                ),
                _declaration(builder, "nav-up", string_value("#main", "id"), string_value("current")),
                _declaration(
                    builder,
                    "cursor",
                    _function(builder, "image-set", string_value("hand.png", "string"), number_value(1, "x")),
                    comma,
                    string_value("auto"),
                ),
                _declaration(
                    builder, "voice-family", string_value("valley girl", "string"), comma, string_value("male")
                ),
                _declaration(
                    builder, "animation-trigger", string_value("--t"), string_value("play"), string_value("pause")
                ),
            ),
        )
    )
    # the generated names, listed in a rule's content so the test sees them
    out.append(
        builder.let(
            "names",
            _rule(
                builder,
                builder.use("sheet"),
                ".names::after",
                _declaration(builder, "content", _as(builder, builder.join(builder.use("columns"), " "), "string")),
            ),
        )
    )
    return out


def module(builder, kind):
    top = []
    top.append(builder.let("css", builder.import_local("css", "css.atz")))
    top.append(builder.let("sheet", builder.call(_css(builder, "sheet"), builder.tuple())))
    if kind == "app":
        top.extend(_app(builder))
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "body",
                _declaration(builder, "margin", _number_as(builder, 0, "px")),
                _declaration(
                    builder,
                    "font-family",
                    _string_as(builder, "Helvetica Neue", "string"),
                    _string_as(builder, ",", "delim"),
                    _string_as(builder, "sans-serif", "ident"),
                ),
                _declaration(builder, "color", _string_as(builder, "#0af", "hex")),
                _declaration(builder, "padding", _number_as(builder, 1.5, "em"), _number_as(builder, 4, "px")),
                _declaration(
                    builder,
                    "width",
                    builder.call(
                        _css(builder, "function"),
                        builder.tuple(
                            builder.string("calc"),
                            builder.tuple(
                                _number_as(builder, 100, "percentage"),
                                _string_as(builder, "-", "delim"),
                                _number_as(builder, 2, "rem"),
                            ),
                        ),
                    ),
                ),
            )
        )
    if kind == "error_value":
        top.append(
            _rule(builder, builder.use("sheet"), "a", _declaration(builder, "display", _number_as(builder, 3, "px")))
        )
    if kind == "error_property":
        top.append(
            _rule(
                builder, builder.use("sheet"), "a", _declaration(builder, "colr", _string_as(builder, "red", "ident"))
            )
        )
    if kind == "error_identifier":
        top.append(builder.let("word", builder.concatenate(builder.string("a"), builder.string(" b"))))
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "a",
                _declaration(builder, "color", _as(builder, builder.use("word"), "ident")),
            )
        )
    if kind == "error_unit":
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "a",
                _declaration(builder, "border-width", _number_as(builder, 5, "percentage")),
            )
        )
    if kind == "error_range":
        top.append(
            _rule(
                builder, builder.use("sheet"), "a", _declaration(builder, "padding-top", _number_as(builder, -1, "px"))
            )
        )
    if kind == "error_prose":
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "a",
                _declaration(
                    builder,
                    "animation-range-start",
                    _string_as(builder, "sideways", "ident"),
                    _number_as(builder, 10, "percentage"),
                ),
            )
        )
    if kind == "error_unicode_range":
        top.append(builder.let("unicode_range", builder.concatenate(builder.string("U+"), builder.string("GG"))))
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "a",
                _declaration(builder, "color", _as(builder, builder.use("unicode_range"), "urange")),
            )
        )
    if kind == "error_at":
        top.append(
            builder.call(
                _css(builder, "at_statement"),
                builder.tuple(builder.use("sheet"), builder.string("@media"), builder.string("print")),
            )
        )
    if kind == "error_description":
        top.append(
            builder.call(
                _css(builder, "at_declarations"),
                builder.tuple(
                    builder.use("sheet"),
                    builder.string("@font-face"),
                    builder.string(""),
                    builder.list_new(
                        _css(builder, "declaration_type"),
                        _declaration(builder, "color", _string_as(builder, "red", "ident")),
                    ),
                ),
            )
        )
    top.append(
        builder.let(
            "out",
            builder.call_method(
                builder.use("sheet"), "render", builder.record(entry("frames", builder.string("frames.json")))
            ),
        )
    )
    top.append(_directory(builder))
    return top
