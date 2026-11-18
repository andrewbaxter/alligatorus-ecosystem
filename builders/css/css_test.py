"""css-test.atz: a stylesheet through css.atz and css-classes.atz, written as a dir: style.css, its source map and
the frame sidecar (tests/css/css-test.att compares the text and checks the map).

Variants (`kind`): `app` the stylesheet; `err_*` one misuse each, every one a build failure: `err_value` a value
its property's syntax refuses, `err_range` a negative padding (its syntax's range is `[0,∞]`), `err_prop` an unknown
property, `err_ident` a runtime string that is not an identifier, `err_unit` a percentage where the property takes
only lengths, `err_prose` a value a prose-defined type refuses (`<timeline-range-name>`), `err_urange` a runtime
string that is not a unicode range, `err_at` a block at-rule used as a statement, `err_desc` a property inside
`@font-face` (not one of its descriptors).
"""

from ..eco_mb import p


def _css(e, name):
    return e.fld(e.v("css"), name)


def _as(e, v, ty):
    return e.mb.as_(v, _css(e, ty))


def _n(e, v, ty):
    return _as(e, e.n(v), ty)


def _s(e, v, ty):
    return _as(e, e.s(v), ty)


def _decl(e, name, *values):
    return e.call(_css(e, "decl"), e.tup(e.s(name), e.tup(*values)))


def _rule(e, parent, selector, *decls):
    return e.call(
        _css(e, "rule"),
        e.tup(parent, e.s(selector), e.list_new(_css(e, "decl_t"), *decls)),
    )


def _dir(e):
    bytes_t = e.call(e.mb.types_array(), e.mb.types_byte())

    def utf8(s):
        return e.call(e.mb.eval_str_utf8(), s)

    return e.ret(
        e.call(
            e.mb.builtin("dir"),
            e.map_new(
                e.mb.types_string(),
                bytes_t,
                p("style.css", utf8(e.cat(e.fld(e.v("out"), "css"), e.s("/*# sourceMappingURL=style.css.map */\n")))),
                p("style.css.map", utf8(e.fld(e.v("out"), "map"))),
                p("frames.json", utf8(e.fld(e.v("out"), "frames"))),
            ),
        )
    )


def _fn(e, name, *args):
    return e.call(_css(e, "fn"), e.tup(e.s(name), e.tup(*args)))


def _decls(e, *decls):
    return e.list_new(_css(e, "decl_t"), *decls)


def _app(e):
    out = []
    out.append(e.call(_css(e, "at_stmt"), e.tup(e.v("sheet"), e.s("@import"), e.s('url("base.css")'))))
    out.append(
        e.call(
            _css(e, "at_decls"),
            e.tup(
                e.v("sheet"),
                e.s("@font-face"),
                e.s(""),
                _decls(
                    e,
                    _decl(e, "font-family", _s(e, "Body", "str")),
                    _decl(e, "font-weight", _n(e, 400, "int"), _n(e, 700, "int")),
                    _decl(
                        e,
                        "src",
                        _s(e, "body.woff2", "url"),
                        _fn(e, "format", _s(e, "woff2", "str")),
                        _s(e, ",", "delim"),
                        _fn(e, "local", _s(e, "Body", "str")),
                    ),
                    _decl(
                        e,
                        "unicode-range",
                        _s(e, "U+0000-00FF", "urange"),
                        _s(e, ",", "delim"),
                        _s(e, "U+4??", "urange"),
                    ),
                    _decl(e, "font-display", _s(e, "swap", "ident")),
                ),
            ),
        )
    )
    out.append(
        e.let(
            "root",
            _rule(
                e,
                e.v("sheet"),
                ":root",
                _decl(e, "--gap", _n(e, 8, "px")),
                _decl(e, "color-scheme", _s(e, "light", "ident"), _s(e, "dark", "ident")),
            ),
        )
    )
    out.append(e.let("cls", e.import_local("cls", "css-classes.atz")))
    out.append(e.let("mk", e.call(e.fld(e.v("cls"), "classes"), e.tup(e.v("sheet"), e.s("ui")))))
    # a runtime number: the columns' widths, computed
    out.append(e.let("cols", e.str_list()))
    out.append(e.let("w", e.mb.as_(e.n(10), e.types_double())))
    out.append(
        e.foreach(
            e.list_new(e.mb.types_int(), e.n(1), e.n(2), e.n(3)),
            "i",
            e.seq(
                e.mb.set(e.v("w"), e.mb.operator_mul(e.v("w"), e.mb.as_(e.n(1.5), e.types_double()))),
                e.push(
                    e.v("cols"),
                    e.call(
                        e.fld(e.v("cls"), "class_"),
                        e.tup(
                            e.v("mk"),
                            _decls(
                                e,
                                _decl(e, "width", _as(e, e.v("w"), "px")),
                                _decl(e, "z-index", _as(e, e.v("i"), "int")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    out.append(
        e.let(
            "button",
            e.call(
                e.fld(e.v("cls"), "class_"),
                e.tup(
                    e.v("mk"),
                    _decls(
                        e,
                        _decl(e, "display", _s(e, "inline", "ident"), _s(e, "flex", "ident")),
                        _decl(e, "gap", _fn(e, "var", _s(e, "--gap", "ident"))),
                        _decl(
                            e,
                            "background",
                            _fn(
                                e,
                                "rgb",
                                _n(e, 255, "int"),
                                _n(e, 0, "int"),
                                _n(e, 0, "int"),
                                _s(e, "/", "delim"),
                                _n(e, 50, "pct"),
                            ),
                        ),
                        _decl(e, "border", _n(e, 1, "px"), _s(e, "solid", "ident"), _s(e, "currentColor", "ident")),
                        e.call(
                            _css(e, "important"),
                            e.tup(
                                e.s("transition"),
                                e.tup(_s(e, "opacity", "ident"), _n(e, 200, "ms"), _s(e, "ease-in-out", "ident")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    # nested rules: a state of the class, and a rule under a media query
    out.append(
        e.let(
            "hover",
            e.call(
                _css(e, "rule"),
                e.tup(
                    e.v("sheet"),
                    e.cat(e.s("."), e.v("button"), e.s(":hover")),
                    _decls(e, _decl(e, "opacity", _n(e, 0.75, "num"))),
                ),
            ),
        )
    )
    out.append(
        e.let(
            "media",
            e.call(_css(e, "at"), e.tup(e.v("sheet"), e.s("@media"), e.s("(max-width: 600px)"))),
        )
    )
    out.append(
        e.let(
            "narrow",
            e.call(
                _css(e, "rule"),
                e.tup(
                    e.v("media"),
                    e.cat(e.s("."), e.v("button")),
                    _decls(e, _decl(e, "flex-direction", _s(e, "column", "ident"))),
                ),
            ),
        )
    )
    out.append(
        e.let(
            "inner",
            _rule(e, e.v("narrow"), "& > span", _decl(e, "margin", _n(e, 0, "px"), _s(e, "auto", "ident"))),
        )
    )
    out.append(e.let("kf", e.call(_css(e, "at"), e.tup(e.v("sheet"), e.s("@keyframes"), e.s("fade")))))
    out.append(e.let("k0", _rule(e, e.v("kf"), "from", _decl(e, "opacity", _n(e, 0, "num")))))
    out.append(e.let("k1", _rule(e, e.v("kf"), "to", _decl(e, "opacity", _n(e, 1, "num")))))

    # common declarations across the grammar's constructs
    def num(v, ty):
        return _n(e, v, ty)

    def sv(v, ty="ident"):
        return _s(e, v, ty)

    comma = sv(",", "delim")
    slash = sv("/", "delim")
    out.append(
        e.let(
            "sample",
            _rule(
                e,
                e.v("sheet"),
                ".sample",
                _decl(e, "grid-template-columns", _fn(e, "repeat", num(3, "int"), comma, num(1, "fr"))),
                _decl(
                    e,
                    "transform",
                    _fn(e, "translate", num(10, "px"), comma, num(20, "pct")),
                    _fn(e, "rotate", num(45, "deg")),
                ),
                _decl(
                    e,
                    "box-shadow",
                    num(0, "int"),
                    num(2, "px"),
                    num(4, "px"),
                    _fn(e, "rgb", num(0, "int"), num(0, "int"), num(0, "int"), slash, num(20, "pct")),
                    comma,
                    sv("inset"),
                    num(0, "int"),
                    num(0, "int"),
                    num(0, "int"),
                    num(1, "px"),
                    sv("#fff", "hex"),
                ),
                _decl(
                    e,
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
                _decl(e, "margin", num(0, "int"), sv("auto")),
                _decl(e, "flex", num(1, "int"), num(1, "int"), num(0, "pct")),
                _decl(e, "aspect-ratio", num(16, "int"), slash, num(9, "int")),
                _decl(e, "animation", sv("fade"), num(1, "s"), sv("ease-in-out"), sv("infinite"), sv("alternate")),
                _decl(
                    e,
                    "background",
                    sv("a.png", "url"),
                    sv("no-repeat"),
                    sv("center"),
                    slash,
                    sv("cover"),
                    comma,
                    _fn(e, "linear-gradient", sv("to"), sv("right"), comma, sv("red"), comma, sv("blue")),
                ),
                _decl(e, "grid-area", num(1, "int"), slash, num(2, "int"), slash, num(3, "int"), slash, num(4, "int")),
                _decl(e, "transition", sv("opacity"), num(0.3, "s"), comma, sv("transform"), num(0.3, "s"), sv("ease")),
                _decl(e, "content", sv("a", "str"), _fn(e, "counter", sv("item"))),
                _decl(e, "width", _fn(e, "min", num(100, "pct"), comma, num(600, "px"))),
                _decl(e, "height", _fn(e, "clamp", num(1, "rem"), comma, num(2, "vw"), comma, num(3, "rem"))),
                _decl(e, "color", _fn(e, "hsl", num(120, "deg"), num(50, "pct"), num(50, "pct"))),
                _decl(e, "inset", num(0, "int")),
                _decl(e, "position", sv("sticky")),
                _decl(e, "line-height", num(1.5, "num")),
                _decl(e, "opacity", num(50, "pct")),
                _decl(e, "cursor", sv("pointer")),
                _decl(e, "user-select", sv("none")),
                _decl(e, "border-radius", num(4, "px"), slash, num(2, "px")),
                _decl(e, "outline", sv("inherit")),
                _decl(e, "animation-range-start", sv("entry"), num(10, "pct")),
                _decl(
                    e, "clip", _fn(e, "rect", num(1, "px"), comma, sv("auto"), comma, num(2, "px"), comma, num(3, "px"))
                ),
                _decl(e, "nav-up", sv("#main", "id"), sv("current")),
                _decl(e, "cursor", _fn(e, "image-set", sv("hand.png", "str"), num(1, "x")), comma, sv("auto")),
                _decl(e, "voice-family", sv("valley girl", "str"), comma, sv("male")),
                _decl(e, "animation-trigger", sv("--t"), sv("play"), sv("pause")),
            ),
        )
    )
    # the generated names, listed in a rule's content so the test sees them
    out.append(
        e.let(
            "names",
            _rule(e, e.v("sheet"), ".names::after", _decl(e, "content", _as(e, e.join(e.v("cols"), " "), "str"))),
        )
    )
    return out


def module(e, kind):
    top = []
    top.append(e.let("css", e.import_local("css", "css.atz")))
    top.append(e.let("sheet", e.call(_css(e, "sheet"), e.tup())))
    if kind == "app":
        top.extend(_app(e))
        top.append(
            _rule(
                e,
                e.v("sheet"),
                "body",
                _decl(e, "margin", _n(e, 0, "px")),
                _decl(
                    e, "font-family", _s(e, "Helvetica Neue", "str"), _s(e, ",", "delim"), _s(e, "sans-serif", "ident")
                ),
                _decl(e, "color", _s(e, "#0af", "hex")),
                _decl(e, "padding", _n(e, 1.5, "em"), _n(e, 4, "px")),
                _decl(
                    e,
                    "width",
                    e.call(
                        _css(e, "fn"),
                        e.tup(e.s("calc"), e.tup(_n(e, 100, "pct"), _s(e, "-", "delim"), _n(e, 2, "rem"))),
                    ),
                ),
            )
        )
    if kind == "err_value":
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "display", _n(e, 3, "px"))))
    if kind == "err_prop":
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "colr", _s(e, "red", "ident"))))
    if kind == "err_ident":
        top.append(e.let("word", e.cat(e.s("a"), e.s(" b"))))
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "color", _as(e, e.v("word"), "ident"))))
    if kind == "err_unit":
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "border-width", _n(e, 5, "pct"))))
    if kind == "err_range":
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "padding-top", _n(e, -1, "px"))))
    if kind == "err_prose":
        top.append(
            _rule(e, e.v("sheet"), "a", _decl(e, "animation-range-start", _s(e, "sideways", "ident"), _n(e, 10, "pct")))
        )
    if kind == "err_urange":
        top.append(e.let("r", e.cat(e.s("U+"), e.s("GG"))))
        top.append(_rule(e, e.v("sheet"), "a", _decl(e, "color", _as(e, e.v("r"), "urange"))))
    if kind == "err_at":
        top.append(e.call(_css(e, "at_stmt"), e.tup(e.v("sheet"), e.s("@media"), e.s("print"))))
    if kind == "err_desc":
        top.append(
            e.call(
                _css(e, "at_decls"),
                e.tup(
                    e.v("sheet"),
                    e.s("@font-face"),
                    e.s(""),
                    e.list_new(_css(e, "decl_t"), _decl(e, "color", _s(e, "red", "ident"))),
                ),
            )
        )
    top.append(e.let("out", e.call_m(e.v("sheet"), "render", e.rec(p("frames", e.s("frames.json"))))))
    top.append(_dir(e))
    return top
