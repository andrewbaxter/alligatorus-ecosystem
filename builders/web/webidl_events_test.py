"""webidl-events-test.atz: wasm web app exercising typed WebIDL callbacks (closure-wasm.atz callables) and the
intrinsics: `_start` creates a canvas and listens for `pointerdown` and `keydown` on the body with two closures
capturing the canvas and body handles; the pointer closure adopts the event as a `PointerEvent` and writes
`pressure * 1000` and `tiltX + 100` into the canvas's width and height, the pressure's text and the text of
`pressure + 1` (the latter an unbound call result projected twice in the hook's argument tuple) into the body's
`data-p`/`data-q` attributes and the number of coalesced events into the body's `tabIndex`; the key closure copies the `KeyboardEvent.key` string into memory (`string_len`, `string_copy`)
and sets it as the body's `data-key` attribute (tests/web/webidl-events-test.att)."""

from ..collections import closure_wasm
from ..eco_mb import p
from ..target_mb import conv
from ..wasm.kit import Kit
from ..wasm.wat import bind_types

KEY_CAP = 64
HOOKS = [
    ("h_dup", "intrinsic", "", "handle_dup"),
    ("h_document", "get", "Window", "document"),
    ("h_body", "get", "Document", "body"),
    ("h_create", "op", "Document", "createElement"),
    ("h_append", "op", "Node", "appendChild"),
    ("h_listen", "op", "EventTarget", "addEventListener"),
    ("h_listener", "callback", "EventListener", ""),
    ("h_pressure", "get", "PointerEvent", "pressure"),
    ("h_tilt_x", "get", "PointerEvent", "tiltX"),
    ("h_coalesced", "op", "PointerEvent", "getCoalescedEvents"),
    ("h_key", "get", "KeyboardEvent", "key"),
    ("h_width", "set", "HTMLCanvasElement", "width"),
    ("h_height", "set", "HTMLCanvasElement", "height"),
    ("h_tab_index", "set", "HTMLElement", "tabIndex"),
    ("h_set_attr", "op", "Element", "setAttribute"),
    ("h_seq_len", "intrinsic", "", "seq_len"),
    ("h_string_len", "intrinsic", "", "string_len"),
    ("h_string_copy", "intrinsic", "", "string_copy"),
    ("h_get_attr", "op", "Element", "getAttribute"),
    ("h_pow", "intrinsic", "", "pow"),
]
HANDLES = [
    ("ev_h", "Event"),
    ("body_h", "HTMLElement"),
    ("canvas_h", "HTMLCanvasElement"),
    ("pe_h", "PointerEvent"),
    ("ke_h", "KeyboardEvent"),
]
STRINGS = ["canvas", "pointerdown", "keydown", "data-key", "data-p", "data-q"]


def _hook(e, kind, iface, member):
    return e.call(
        e.fld(e.v("webidl"), kind),
        e.rec(e.p("iface", e.s(iface)), e.p("member", e.s(member))),
    )


def _call(e, hook, *args):
    return e.call(e.lower(e.v(hook)), args[0] if len(args) == 1 else e.tup(*args))


def _some(e, opt, value):
    return e.call(e.lower(e.fld(e.v(opt), "some")), value)


def _none(e, opt):
    return e.call(e.lower(e.fld(e.v(opt), "none")), e.tup())


def _str(e, name):
    """The `(ptr(u8), int)` of the text dependency `s_<name>`, in a body."""
    d = e.call(e.lower(e.v("s_" + name)), e.tup())
    return [e.mb.field(d, e.n(0)), e.mb.field(d, e.n(1))]


def module(e):
    top = []
    top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    bind_types(e, top)
    top.append(e.let("closure", e.import_local("closure", closure_wasm.FILE)))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-wasm.atz")))
    top.append(e.let("web", e.import_local("web", "web-wasm.atz")))
    top.append(e.let("text", e.import_local("text", "text-wasm.atz")))
    top.append(e.let("option", e.import_local("option", "option-wasm.atz")))
    # the options of the hooks' optional arguments: a text, any handle (a callback interface's is one)
    top.append(
        e.let(
            "opt_bytes",
            e.call(e.fld(e.v("option"), "type"), e.fld(e.v("webidl"), "bytes_t")),
        )
    )
    top.append(e.let("any_h", e.call(e.fld(e.v("webidl"), "handle_any"), e.tup())))
    for name in ["bytes_new", "bytes_mut"]:
        top.append(e.let(name, e.fld(e.v("text"), name)))
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))

    k = Kit(e)

    def fn_t(params, ret):
        return k.fn_t(params, ret)

    top.append(e.let("start_fn_t", fn_t([], "t_void")))
    # the handle types, and the callback signature: the owned event in, nothing out
    for name, iface in HANDLES:
        top.append(e.let(name, e.call(e.fld(e.v("webidl"), "handle"), e.s(iface))))
    top.append(
        e.let(
            "ev_cb",
            e.call(
                e.fld(e.v("closure"), "callable"),
                e.rec(p("arg", e.fld(e.v("ev_h"), "type")), p("ret", e.v("t_void"))),
            ),
        )
    )
    top.append(e.let("ev_cb_t", e.fld(e.v("ev_cb"), "type")))
    for bind, kind, iface, member in HOOKS:
        top.append(e.let(bind, _hook(e, kind, iface, member)))
    # the texts and the key buffer are dependencies: constants a body lowers, defined in the module on first use
    for text in STRINGS:
        top.append(
            e.let(
                "s_" + text,
                e.call(
                    e.fld(e.v("wasm"), "cstr_dep"),
                    e.rec(e.p("name", e.s("s_" + text)), e.p("text", e.s(text))),
                ),
            )
        )
    top.append(
        e.let(
            "key_buf",
            e.call(
                e.fld(e.v("wasm"), "alloc_dep"),
                e.rec(e.p("name", e.s("key_buf")), e.p("size", e.n(KEY_CAP))),
            ),
        )
    )

    def key_buf():
        """The key buffer's pointer, as a `ptr(u8)`, in a body."""
        return conv(
            e,
            e.lower(e.v("ptr_cast")),
            e.call(e.lower(e.v("key_buf")), e.tup()),
            e.lower(e.v("t_pu8")),
        )

    def cap(name):
        return e.fld(e.v("self"), name)

    canvas_raw = e.mb.as_(cap("canvas"), e.lower(e.fld(e.v("canvas_h"), "raw")))
    body_raw = e.mb.as_(cap("body"), e.lower(e.fld(e.v("body_h"), "raw")))
    data_p = _str(e, "data-p")
    data_q = _str(e, "data-q")

    def f64_text(x, buf):
        """The text of the double `x` appended to the byte buffer binding `buf` (a `str`: the slice's `data`/`len`
        are places)."""
        return e.call(
            e.lower(e.fld(e.v("text"), "f64_text")),
            e.tup(e.mb.as_(e.v(buf), e.lower(e.v("bytes_mut"))), x),
        )

    def sargs(s_, s2=None):
        """The `str` `s_` as a hook's text argument: (ptr(u8), u32); the length read from `s2` when given."""
        return [
            e.fld(s_, "data"),
            e.call(
                e.fld(e.fld(s2 if s2 is not None else s_, "len"), "wrap"),
                e.lower(e.v("t_u32")),
            ),
        ]

    down_body = e.seq(
        e.let(
            "pe",
            e.mb.as_(
                e.call(e.fld(e.v("arg"), "move"), e.tup()),
                e.lower(e.fld(e.v("pe_h"), "own")),
            ),
        ),
        e.let("p", e.mb.as_(_call(e, "h_pressure", e.v("pe")), e.lower(e.v("t_f64")))),
        # The pressure goes through its text (text-wasm's f64_text, set and read back as an attribute through
        # string_len and string_copy, f64_parse) and pow(p, 1).
        e.let("nb", e.call(e.lower(e.v("bytes_new")), e.tup())),
        e.let("ps", f64_text(_call(e, "h_pow", e.v("p"), e.n(1)), "nb")),
        _call(e, "h_set_attr", body_raw, data_p[0], data_p[1], *sargs(e.v("ps"))),
        # data-q: the same text with the call's results unbound, a `data` and a `len` place projected from two calls
        # in the hook's argument tuple (the tuple of five parts, two of them projections of multi-value call
        # results); each call into a buffer of its own (the second's growth would move the first's text)
        e.let("nb2", e.call(e.lower(e.v("bytes_new")), e.tup())),
        _call(
            e,
            "h_set_attr",
            body_raw,
            data_q[0],
            data_q[1],
            *sargs(
                f64_text(e.mb.operator_add(e.v("p"), e.n(1)), "nb"),
                f64_text(e.mb.operator_add(e.v("p"), e.n(1)), "nb2"),
            ),
        ),
        # getAttribute yields an option of the string handle (null for a missing attribute)
        e.let("pn", e.mb.as_(e.n(0), e.lower(e.v("t_u32")))),
        e.match_of(
            _call(e, "h_get_attr", body_raw, data_p[0], data_p[1]),
            "ah",
            None,
            p(
                "some",
                e.seq(
                    e.mb.set(e.v("pn"), _call(e, "h_string_len", e.v("ah"))),
                    _call(e, "h_string_copy", e.v("ah"), key_buf(), e.n(KEY_CAP)),
                ),
            ),
            p("none", e.seq()),
        ),
        e.let(
            "pp",
            e.match_of(
                e.call(
                    e.lower(e.fld(e.v("text"), "f64_parse")),
                    e.mb.as_(
                        e.tup(
                            key_buf(),
                            e.call(e.fld(e.v("pn"), "wrap"), e.lower(e.v("t_i32"))),
                        ),
                        e.lower(e.fld(e.v("text"), "str_of")),
                    ),
                ),
                "pv",
                None,
                p("some", e.v("pv")),
                p("none", e.mb.as_(e.n(0), e.lower(e.v("t_f64")))),
            ),
        ),
        e.let(
            "w",
            e.call(
                e.fld(e.mb.operator_mul(e.v("pp"), e.n(1000)), "trunc"),
                e.lower(e.v("t_u32")),
            ),
        ),
        _call(e, "h_width", canvas_raw, e.v("w")),
        _call(
            e,
            "h_height",
            canvas_raw,
            e.call(
                e.fld(
                    e.mb.operator_add(_call(e, "h_tilt_x", e.v("pe")), e.n(100)), "wrap"
                ),
                e.lower(e.v("t_u32")),
            ),
        ),
        e.let("seq", _call(e, "h_coalesced", e.v("pe"))),
        _call(
            e,
            "h_tab_index",
            body_raw,
            e.call(
                e.fld(_call(e, "h_seq_len", e.v("seq")), "wrap"), e.lower(e.v("t_i32"))
            ),
        ),
    )
    attr = _str(e, "data-key")
    key_body = e.seq(
        e.let(
            "ke",
            e.mb.as_(
                e.call(e.fld(e.v("arg"), "move"), e.tup()),
                e.lower(e.fld(e.v("ke_h"), "own")),
            ),
        ),
        e.let("key", _call(e, "h_key", e.v("ke"))),
        e.let("n", _call(e, "h_string_len", e.v("key"))),
        _call(e, "h_string_copy", e.v("key"), key_buf(), e.n(KEY_CAP)),
        _call(e, "h_set_attr", body_raw, attr[0], attr[1], key_buf(), e.v("n")),
    )
    for name, caps, body_ in [
        ("down", ["canvas", "body"], down_body),
        ("key", ["body"], key_body),
    ]:
        top.append(
            e.let(
                name + "_make",
                e.fld(
                    e.call(
                        e.fld(e.v("closure"), "new"),
                        e.rec(
                            p("callable", e.v("ev_cb_t")),
                            p(
                                "capture",
                                e.rec(
                                    *[p(c, e.fld(e.v(c + "_h"), "type")) for c in caps]
                                ),
                            ),
                            p("body", e.stage(body_)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def listen(target, event, cb):
        """Registers the owned callable `cb` for `event`; the closure and the JS function handle outlive `_start`."""
        ev = _str(e, event)
        return e.seq(
            e.let(
                "js_" + cb,
                _call(
                    e,
                    "h_listener",
                    e.call(e.lower(e.fld(e.v("closure"), "callback_of")), e.v(cb)),
                ),
            ),
            _call(
                e,
                "h_listen",
                target,
                ev[0],
                ev[1],
                _some(e, "any_h", e.v("js_" + cb)),
                _none(e, "any_h"),
            ),
            e.call(e.fld(e.v("js_" + cb), "forget"), e.tup()),
            e.call(e.fld(e.v(cb), "forget"), e.tup()),
        )

    canvas = _str(e, "canvas")

    def body_dup():
        """A duplicate of the body handle, owned (`handle_dup` yields any handle; adopted as the body's type)."""
        return e.mb.as_(
            _call(e, "h_dup", e.v("body")), e.lower(e.fld(e.v("body_h"), "own"))
        )

    start_body = e.stage(
        e.seq(
            e.let("win", e.call(e.lower(e.fld(e.v("webidl"), "global")), e.tup())),
            e.let("doc", _call(e, "h_document", e.v("win"))),
            # `Document.body` is nullable: its option is matched (the page has one; none traps).
            e.match_of(
                _call(e, "h_body", e.v("doc")),
                "body0",
                None,
                p("none", e.call(e.lower(e.fld(e.v("wasm"), "trap")), e.tup())),
                p(
                    "some",
                    e.seq(
                        e.let(
                            "body",
                            e.mb.as_(
                                e.call(e.fld(e.v("body0"), "move"), e.tup()),
                                e.lower(e.fld(e.v("body_h"), "own")),
                            ),
                        ),
                        e.let(
                            "canvas",
                            _call(
                                e,
                                "h_create",
                                e.v("doc"),
                                canvas[0],
                                canvas[1],
                                _none(e, "opt_bytes"),
                            ),
                        ),
                        _call(e, "h_append", e.v("body"), e.v("canvas")),
                        # The closures own the canvas and duplicates of the body handle (never destroyed: the page
                        # keeps them); the listeners borrow the body, released when `_start` returns.
                        e.let(
                            "on_down",
                            e.call(
                                e.lower(e.v("down_make")),
                                e.rec(
                                    p(
                                        "canvas",
                                        e.mb.as_(
                                            e.call(
                                                e.fld(e.v("canvas"), "move"), e.tup()
                                            ),
                                            e.lower(e.fld(e.v("canvas_h"), "own")),
                                        ),
                                    ),
                                    p("body", body_dup()),
                                ),
                            ),
                        ),
                        e.let(
                            "on_key",
                            e.call(
                                e.lower(e.v("key_make")), e.rec(p("body", body_dup()))
                            ),
                        ),
                        listen(e.v("body"), "pointerdown", "on_down"),
                        listen(e.v("body"), "keydown", "on_key"),
                    ),
                ),
            ),
        )
    )
    top.append(
        e.call(
            e.fld(e.v("wasm"), "export_fn"),
            e.rec(
                e.p("mod", e.v("m")),
                e.p("name", e.s("_start")),
                e.p("params", e.tup()),
                e.p("ty", e.v("start_fn_t")),
                e.p("body", start_body),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("web"), "build"), e.call_m0(e.v("m"), "render"))))
    return top
