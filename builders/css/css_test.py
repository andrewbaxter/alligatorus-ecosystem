"""css-test.atz: a stylesheet through css.atz and css-classes.atz, written as a dir: style.css, its source map and
the frame sidecar (tests/css/css-test.att compares the text and checks the map).

Variants (`kind`): `app` the stylesheet; `err_*` one misuse each, every one a build failure: `err_value` a value
its property's syntax refuses, `err_range` a negative padding (its syntax's range is `[0,∞]`), `err_prop` an unknown
property, `err_ident` a runtime string that is not an identifier, `err_unit` a percentage where the property takes
only lengths, `err_prose` a value a prose-defined type refuses (`<timeline-range-name>`), `err_urange` a runtime
string that is not a unicode range, `err_at` a block at-rule used as a statement, `err_desc` a property inside
`@font-face` (not one of its descriptors).
"""

from ..eco_mb import entry


def _css(builder, name):
    return builder.field(builder.use("css"), name)


def _as(builder, v, ty):
    return builder.module_builder.as_(v, _css(builder, ty))


def _n(builder, v, ty):
    return _as(builder, builder.number(v), ty)


def _s(builder, v, ty):
    return _as(builder, builder.string(v), ty)


def _decl(builder, name, *values):
    return builder.call(_css(builder, "decl"), builder.tuple(builder.string(name), builder.tuple(*values)))


def _rule(builder, parent, selector, *decls):
    return builder.call(
        _css(builder, "rule"),
        builder.tuple(parent, builder.string(selector), builder.list_new(_css(builder, "decl_t"), *decls)),
    )


def _dir(builder):
    bytes_t = builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())

    def utf8(s):
        return builder.call(builder.module_builder.eval_str_utf8(), s)

    return builder.return_(
        builder.call(
            builder.module_builder.builtin("dir"),
            builder.map_new(
                builder.module_builder.types_string(),
                bytes_t,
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


def _fn(builder, name, *args):
    return builder.call(_css(builder, "fn"), builder.tuple(builder.string(name), builder.tuple(*args)))


def _decls(builder, *decls):
    return builder.list_new(_css(builder, "decl_t"), *decls)


def _app(builder):
    out = []
    out.append(
        builder.call(
            _css(builder, "at_stmt"),
            builder.tuple(builder.use("sheet"), builder.string("@import"), builder.string('url("base.css")')),
        )
    )
    out.append(
        builder.call(
            _css(builder, "at_decls"),
            builder.tuple(
                builder.use("sheet"),
                builder.string("@font-face"),
                builder.string(""),
                _decls(
                    builder,
                    _decl(builder, "font-family", _s(builder, "Body", "str")),
                    _decl(builder, "font-weight", _n(builder, 400, "int"), _n(builder, 700, "int")),
                    _decl(
                        builder,
                        "src",
                        _s(builder, "body.woff2", "url"),
                        _fn(builder, "format", _s(builder, "woff2", "str")),
                        _s(builder, ",", "delim"),
                        _fn(builder, "local", _s(builder, "Body", "str")),
                    ),
                    _decl(
                        builder,
                        "unicode-range",
                        _s(builder, "U+0000-00FF", "urange"),
                        _s(builder, ",", "delim"),
                        _s(builder, "U+4??", "urange"),
                    ),
                    _decl(builder, "font-display", _s(builder, "swap", "ident")),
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
                _decl(builder, "--gap", _n(builder, 8, "px")),
                _decl(builder, "color-scheme", _s(builder, "light", "ident"), _s(builder, "dark", "ident")),
            ),
        )
    )
    out.append(builder.let("cls", builder.import_local("cls", "css-classes.atz")))
    out.append(
        builder.let(
            "mk",
            builder.call(
                builder.field(builder.use("cls"), "classes"), builder.tuple(builder.use("sheet"), builder.string("ui"))
            ),
        )
    )
    # a runtime number: the columns' widths, computed
    out.append(builder.let("cols", builder.string_list()))
    out.append(builder.let("w", builder.module_builder.as_(builder.number(10), builder.types_double())))
    out.append(
        builder.foreach(
            builder.list_new(
                builder.module_builder.types_int(), builder.number(1), builder.number(2), builder.number(3)
            ),
            "i",
            builder.sequence(
                builder.module_builder.set(
                    builder.use("w"),
                    builder.module_builder.operator_mul(
                        builder.use("w"), builder.module_builder.as_(builder.number(1.5), builder.types_double())
                    ),
                ),
                builder.push(
                    builder.use("cols"),
                    builder.call(
                        builder.field(builder.use("cls"), "class_"),
                        builder.tuple(
                            builder.use("mk"),
                            _decls(
                                builder,
                                _decl(builder, "width", _as(builder, builder.use("w"), "px")),
                                _decl(builder, "z-index", _as(builder, builder.use("i"), "int")),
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
                builder.field(builder.use("cls"), "class_"),
                builder.tuple(
                    builder.use("mk"),
                    _decls(
                        builder,
                        _decl(builder, "display", _s(builder, "inline", "ident"), _s(builder, "flex", "ident")),
                        _decl(builder, "gap", _fn(builder, "var", _s(builder, "--gap", "ident"))),
                        _decl(
                            builder,
                            "background",
                            _fn(
                                builder,
                                "rgb",
                                _n(builder, 255, "int"),
                                _n(builder, 0, "int"),
                                _n(builder, 0, "int"),
                                _s(builder, "/", "delim"),
                                _n(builder, 50, "pct"),
                            ),
                        ),
                        _decl(
                            builder,
                            "border",
                            _n(builder, 1, "px"),
                            _s(builder, "solid", "ident"),
                            _s(builder, "currentColor", "ident"),
                        ),
                        builder.call(
                            _css(builder, "important"),
                            builder.tuple(
                                builder.string("transition"),
                                builder.tuple(
                                    _s(builder, "opacity", "ident"),
                                    _n(builder, 200, "ms"),
                                    _s(builder, "ease-in-out", "ident"),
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
                    _decls(builder, _decl(builder, "opacity", _n(builder, 0.75, "num"))),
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
                    _decls(builder, _decl(builder, "flex-direction", _s(builder, "column", "ident"))),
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
                _decl(builder, "margin", _n(builder, 0, "px"), _s(builder, "auto", "ident")),
            ),
        )
    )
    out.append(
        builder.let(
            "kf",
            builder.call(
                _css(builder, "at"),
                builder.tuple(builder.use("sheet"), builder.string("@keyframes"), builder.string("fade")),
            ),
        )
    )
    out.append(
        builder.let("k0", _rule(builder, builder.use("kf"), "from", _decl(builder, "opacity", _n(builder, 0, "num"))))
    )
    out.append(
        builder.let("k1", _rule(builder, builder.use("kf"), "to", _decl(builder, "opacity", _n(builder, 1, "num"))))
    )

    # common declarations across the grammar's constructs
    def num(v, ty):
        return _n(builder, v, ty)

    def sv(v, ty="ident"):
        return _s(builder, v, ty)

    comma = sv(",", "delim")
    slash = sv("/", "delim")
    out.append(
        builder.let(
            "sample",
            _rule(
                builder,
                builder.use("sheet"),
                ".sample",
                _decl(builder, "grid-template-columns", _fn(builder, "repeat", num(3, "int"), comma, num(1, "fr"))),
                _decl(
                    builder,
                    "transform",
                    _fn(builder, "translate", num(10, "px"), comma, num(20, "pct")),
                    _fn(builder, "rotate", num(45, "deg")),
                ),
                _decl(
                    builder,
                    "box-shadow",
                    num(0, "int"),
                    num(2, "px"),
                    num(4, "px"),
                    _fn(builder, "rgb", num(0, "int"), num(0, "int"), num(0, "int"), slash, num(20, "pct")),
                    comma,
                    sv("inset"),
                    num(0, "int"),
                    num(0, "int"),
                    num(0, "int"),
                    num(1, "px"),
                    sv("#fff", "hex"),
                ),
                _decl(
                    builder,
                    "font",
                    sv("italic"),
                    sv("bold"),
                    num(12, "px"),
                    slash,
                    num(1.5, "num"),
                    sv("Helvetica", "str"),
                    comma,
                    sv("sans-serif"),
                ),
                _decl(builder, "margin", num(0, "int"), sv("auto")),
                _decl(builder, "flex", num(1, "int"), num(1, "int"), num(0, "pct")),
                _decl(builder, "aspect-ratio", num(16, "int"), slash, num(9, "int")),
                _decl(
                    builder, "animation", sv("fade"), num(1, "s"), sv("ease-in-out"), sv("infinite"), sv("alternate")
                ),
                _decl(
                    builder,
                    "background",
                    sv("a.png", "url"),
                    sv("no-repeat"),
                    sv("center"),
                    slash,
                    sv("cover"),
                    comma,
                    _fn(builder, "linear-gradient", sv("to"), sv("right"), comma, sv("red"), comma, sv("blue")),
                ),
                _decl(
                    builder,
                    "grid-area",
                    num(1, "int"),
                    slash,
                    num(2, "int"),
                    slash,
                    num(3, "int"),
                    slash,
                    num(4, "int"),
                ),
                _decl(
                    builder,
                    "transition",
                    sv("opacity"),
                    num(0.3, "s"),
                    comma,
                    sv("transform"),
                    num(0.3, "s"),
                    sv("ease"),
                ),
                _decl(builder, "content", sv("a", "str"), _fn(builder, "counter", sv("item"))),
                _decl(builder, "width", _fn(builder, "min", num(100, "pct"), comma, num(600, "px"))),
                _decl(
                    builder, "height", _fn(builder, "clamp", num(1, "rem"), comma, num(2, "vw"), comma, num(3, "rem"))
                ),
                _decl(builder, "color", _fn(builder, "hsl", num(120, "deg"), num(50, "pct"), num(50, "pct"))),
                _decl(builder, "inset", num(0, "int")),
                _decl(builder, "position", sv("sticky")),
                _decl(builder, "line-height", num(1.5, "num")),
                _decl(builder, "opacity", num(50, "pct")),
                _decl(builder, "cursor", sv("pointer")),
                _decl(builder, "user-select", sv("none")),
                _decl(builder, "border-radius", num(4, "px"), slash, num(2, "px")),
                _decl(builder, "outline", sv("inherit")),
                _decl(builder, "animation-range-start", sv("entry"), num(10, "pct")),
                _decl(
                    builder,
                    "clip",
                    _fn(builder, "rect", num(1, "px"), comma, sv("auto"), comma, num(2, "px"), comma, num(3, "px")),
                ),
                _decl(builder, "nav-up", sv("#main", "id"), sv("current")),
                _decl(
                    builder, "cursor", _fn(builder, "image-set", sv("hand.png", "str"), num(1, "x")), comma, sv("auto")
                ),
                _decl(builder, "voice-family", sv("valley girl", "str"), comma, sv("male")),
                _decl(builder, "animation-trigger", sv("--t"), sv("play"), sv("pause")),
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
                _decl(builder, "content", _as(builder, builder.join(builder.use("cols"), " "), "str")),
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
                _decl(builder, "margin", _n(builder, 0, "px")),
                _decl(
                    builder,
                    "font-family",
                    _s(builder, "Helvetica Neue", "str"),
                    _s(builder, ",", "delim"),
                    _s(builder, "sans-serif", "ident"),
                ),
                _decl(builder, "color", _s(builder, "#0af", "hex")),
                _decl(builder, "padding", _n(builder, 1.5, "em"), _n(builder, 4, "px")),
                _decl(
                    builder,
                    "width",
                    builder.call(
                        _css(builder, "fn"),
                        builder.tuple(
                            builder.string("calc"),
                            builder.tuple(_n(builder, 100, "pct"), _s(builder, "-", "delim"), _n(builder, 2, "rem")),
                        ),
                    ),
                ),
            )
        )
    if kind == "err_value":
        top.append(_rule(builder, builder.use("sheet"), "a", _decl(builder, "display", _n(builder, 3, "px"))))
    if kind == "err_prop":
        top.append(_rule(builder, builder.use("sheet"), "a", _decl(builder, "colr", _s(builder, "red", "ident"))))
    if kind == "err_ident":
        top.append(builder.let("word", builder.concatenate(builder.string("a"), builder.string(" b"))))
        top.append(
            _rule(
                builder, builder.use("sheet"), "a", _decl(builder, "color", _as(builder, builder.use("word"), "ident"))
            )
        )
    if kind == "err_unit":
        top.append(_rule(builder, builder.use("sheet"), "a", _decl(builder, "border-width", _n(builder, 5, "pct"))))
    if kind == "err_range":
        top.append(_rule(builder, builder.use("sheet"), "a", _decl(builder, "padding-top", _n(builder, -1, "px"))))
    if kind == "err_prose":
        top.append(
            _rule(
                builder,
                builder.use("sheet"),
                "a",
                _decl(builder, "animation-range-start", _s(builder, "sideways", "ident"), _n(builder, 10, "pct")),
            )
        )
    if kind == "err_urange":
        top.append(builder.let("r", builder.concatenate(builder.string("U+"), builder.string("GG"))))
        top.append(
            _rule(builder, builder.use("sheet"), "a", _decl(builder, "color", _as(builder, builder.use("r"), "urange")))
        )
    if kind == "err_at":
        top.append(
            builder.call(
                _css(builder, "at_stmt"),
                builder.tuple(builder.use("sheet"), builder.string("@media"), builder.string("print")),
            )
        )
    if kind == "err_desc":
        top.append(
            builder.call(
                _css(builder, "at_decls"),
                builder.tuple(
                    builder.use("sheet"),
                    builder.string("@font-face"),
                    builder.string(""),
                    builder.list_new(_css(builder, "decl_t"), _decl(builder, "color", _s(builder, "red", "ident"))),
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
    top.append(_dir(builder))
    return top
