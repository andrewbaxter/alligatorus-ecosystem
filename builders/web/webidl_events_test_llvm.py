"""webidl-events-test-llvm.atz / webidl-events-test-closure-llvm.atz: web apps on the llvm target (wasm32-browser)
exercising typed WebIDL callbacks and the intrinsics, one module per way of making the callbacks. In
webidl-events-test-llvm.atz a callback is a function dependency of the callback's signature behind an object pointer
(the `(call, object)` pair a callback hook takes, the call a pointer to the function type) the program makes itself:
`_start` creates a canvas and listens for `pointerdown` and `keydown` on the body, both listeners over one heap struct
holding the canvas, body and a number input's handles. In webidl-events-test-closure-llvm.atz each listener is a
closure (closure-llvm.atz, `callback_of`) owning its captures: the pointer listener the canvas, a duplicate of the
body and the number input, the key listener a duplicate of the body. The pointer listener adopts the event as a `PointerEvent`, writes the text of `pow(pressure, 1)` into the body's `data-p` and of
`pressure + 1` into `data-q` (each the number input's `value` once its `valueAsNumber` is set: a number's text without
libc's stdio, whose FILE machinery would import WASI's fd functions, which a browser does not provide), reads `data-p`
back (`getAttribute`, `string_len`, `string_copy`, libc's `strtod`)
and writes `pressure * 1000` and `tiltX + 100` into the canvas's width and height and the number of coalesced events
into the body's `tabIndex`; the key listener copies the `KeyboardEvent.key` string into memory and sets it as the
body's `data-key` attribute (tests/web/webidl-events-test-llvm.att, tests/web/webidl-events-test-closure-llvm.att)."""

from .. import target_mb as tm
from ..llvm.kit import Kit
from ..llvm.llvm_config import config_select
from ..collections import closure_wasm
from ..target_mb import LLVM

KEY_CAP = 64
NUM_CAP = 32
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
    ("h_input_type", "set", "HTMLInputElement", "type"),
    ("h_value_num", "set", "HTMLInputElement", "valueAsNumber"),
    ("h_value", "get", "HTMLInputElement", "value"),
]
HANDLES = [
    ("ev_h", "Event"),
    ("body_h", "HTMLElement"),
    ("canvas_h", "HTMLCanvasElement"),
    ("pe_h", "PointerEvent"),
    ("ke_h", "KeyboardEvent"),
    ("num_h", "HTMLInputElement"),
]
STRINGS = ["canvas", "pointerdown", "keydown", "data-key", "data-p", "data-q", "input", "number"]


# How the listeners are made: function dependencies over a struct the program allocates, or closures.
PAIR = "pair"
CLOSURE = "closure"


def module(e, mode):
    top = [config_select(e, "wasm32-browser")]
    k = Kit(e)
    k.bind(top)
    v = e.v
    top.append(e.let("m", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("libc", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-llvm.atz")))
    top.append(e.let("web", e.import_local("web", "web-llvm.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    if mode == CLOSURE:
        top.append(e.let("closure", e.import_local("closure", closure_wasm.FILES[LLVM])))
    # the options of the hooks' optional arguments: a text, any handle (a callback interface's is one)
    top.append(e.let("opt_bytes", e.call(e.fld(v("option"), "type"), e.fld(v("webidl"), "bytes_t"))))
    top.append(e.let("any_h", e.call(e.fld(v("webidl"), "handle_any"), e.tup())))
    for name, iface in HANDLES:
        top.append(e.let(name, e.call(e.fld(v("webidl"), "handle"), e.s(iface))))
    for bind, kind, iface, member in HOOKS:
        top.append(
            e.let(bind, e.call(e.fld(v("webidl"), kind), e.rec(e.p("iface", e.s(iface)), e.p("member", e.s(member)))))
        )
    top.append(e.let("start_fn_t", k.fn_t([], "t_void")))
    # the callback signature behind the object pointer: the owned event in, nothing out
    top.append(e.let("t_ev", e.fld(v("ev_h"), "type")))
    if mode == PAIR:
        top.append(e.let("ev_cb_t", k.fn_t(["t_pv", "t_ev"], "t_void")))
        # the call's reference a callback hook takes: a pointer to the function type
        top.append(e.let("t_pev_cb", k.ptr_t("ev_cb_t")))
    else:
        top.append(
            e.let("ev_cb", e.call(e.fld(v("closure"), "callable"), e.rec(e.p("arg", v("t_ev")), e.p("ret", v("t_void")))))
        )
        top.append(e.let("ev_cb_t", e.fld(v("ev_cb"), "type")))
    # what the listeners share: the canvas and the body handles, kept for the page's lifetime
    top.append(e.let("t_caps", k.struct_t("caps", [("canvas", "t_i32"), ("body", "t_i32"), ("num", "t_i32")])))
    top.append(e.let("t_pcaps", k.ptr_t("t_caps")))
    for text in STRINGS:
        k.text(top, "s_" + text, text)
    for name, cap in [("key_buf", KEY_CAP), ("p_buf", NUM_CAP), ("q_buf", NUM_CAP)]:
        top.append(e.let("t_" + name, e.call(k.llvm("array"), e.rec(e.p("elem", v("t_u8")), e.p("count", e.n(cap))))))
        k.global_(top, name, "t_" + name)

    def buf(name):
        return k.cast(k.gptr(name), "t_pu8")

    def text(name):
        """A text dependency as a hook's text argument: (ptr(u8), u32)."""
        return [k.cstr("s_" + name), k.num(len(name.encode()), "t_u32")]

    def caps(field):
        """The handle the listener holds in `field` (the shared struct's, or the closure's capture), as the raw handle
        of its interface."""
        if mode == PAIR:
            return e.mb.as_(k.fld(k.cast(v("obj"), "t_pcaps"), field), k.lof(field + "_h", "raw"))
        return e.mb.as_(e.fld(v("self"), field), k.lof(field + "_h", "raw"))

    # the listener's event: the dependency's parameter, the closure's argument
    ev = v("ev" if mode == PAIR else "arg")

    def listener(name, captures, *stmts):
        """The listener `name` over the event: a dependency (`obj` the shared struct), or the closure constructor
        `<name>_make` over the `captures` (handle names)."""
        if mode == PAIR:
            k.dep(top, name, ["obj", "ev"], ["t_pv", "t_ev"], "t_void", *stmts)
            return
        top.append(
            e.let(
                name + "_make",
                e.fld(
                    e.call(
                        e.fld(v("closure"), "new"),
                        e.rec(
                            e.p("callable", v("ev_cb_t")),
                            e.p("capture", e.rec(*[e.p(c, e.fld(v(c + "_h"), "type")) for c in captures])),
                            e.p("body", e.stage(e.seq(*stmts))),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def number(name, x):
        """Statements: the text of `x` (the number input's `value`) copied into the buffer `name`, its length bound
        as `<name>_n`."""
        return [
            k.call("h_value_num", caps("num"), x),
            e.let(name + "_s", k.call("h_value", caps("num"))),
            e.let(name + "_n", k.call("h_string_len", v(name + "_s"))),
            k.call("h_string_copy", v(name + "_s"), buf(name), e.n(NUM_CAP)),
        ]

    listener(
        "on_down",
        ["canvas", "body", "num"],
        e.let("pe", e.mb.as_(e.call(e.fld(ev, "move"), e.tup()), k.lof("pe_h", "own"))),
        e.let("p", e.mb.as_(k.call("h_pressure", v("pe")), k.lo("t_f64"))),
        *number("p_buf", k.call("h_pow", v("p"), e.n(1))),
        k.call("h_set_attr", caps("body"), *text("data-p"), buf("p_buf"), v("p_buf_n")),
        *number("q_buf", k.add(v("p"), e.n(1))),
        k.call("h_set_attr", caps("body"), *text("data-q"), buf("q_buf"), v("q_buf_n")),
        # getAttribute yields an option of the string handle (null for a missing attribute); its text is copied
        # into the key buffer, NUL-terminated for strtod
        e.let("an", e.mb.as_(e.n(0), k.lo("t_u32"))),
        e.match_of(
            k.call("h_get_attr", caps("body"), *text("data-p")),
            "ah",
            None,
            e.p(
                "some",
                e.seq(
                    k.set(v("an"), k.call("h_string_len", v("ah"))),
                    k.call("h_string_copy", v("ah"), buf("key_buf"), e.n(KEY_CAP)),
                ),
            ),
            e.p("none", e.seq()),
        ),
        k.set(k.at(buf("key_buf"), v("an")), k.num(0, "t_u8")),
        e.let("pp", k.lib("libc", "strtod", buf("key_buf"), k.null())),
        k.call("h_width", caps("canvas"), e.call(e.fld(k.mul(v("pp"), e.n(1000)), "trunc"), k.lo("t_u32"))),
        k.call(
            "h_height",
            caps("canvas"),
            e.call(e.fld(k.add(k.call("h_tilt_x", v("pe")), e.n(100)), "wrap"), k.lo("t_u32")),
        ),
        e.let("seq", k.call("h_coalesced", v("pe"))),
        k.call("h_tab_index", caps("body"), e.call(e.fld(k.call("h_seq_len", v("seq")), "wrap"), k.lo("t_i32"))),
    )
    listener(
        "on_key",
        ["body"],
        e.let("ke", e.mb.as_(e.call(e.fld(ev, "move"), e.tup()), k.lof("ke_h", "own"))),
        e.let("key", k.call("h_key", v("ke"))),
        e.let("n", k.call("h_string_len", v("key"))),
        k.call("h_string_copy", v("key"), buf("key_buf"), e.n(KEY_CAP)),
        k.call("h_set_attr", caps("body"), *text("data-key"), buf("key_buf"), v("n")),
    )

    def listen(target, event, dep):
        """Registers the listener `dep` for `event` (over the shared struct, or the closure bound as `dep`); the JS
        function handle and the closure outlive `_start`."""
        if mode == PAIR:
            cb = e.tup(k.cast(k.fn_ptr(dep), "t_pev_cb"), v("shared"))
        else:
            cb = e.call(k.lof("closure", "callback_of"), v(dep))
        return e.seq(
            e.let("js_" + dep, k.call("h_listener", cb)),
            k.call("h_listen", target, *text(event), k.some("any_h", v("js_" + dep)), k.none("any_h")),
            e.call(e.fld(v("js_" + dep), "forget"), e.tup()),
            *([] if mode == PAIR else [e.call(e.fld(v(dep), "forget"), e.tup())]),
        )

    def number_input():
        """Statements: the number input (never attached) as `num`, its handle adopted as an HTMLInputElement's."""
        return [
            e.let("num0", k.call("h_create", v("doc"), *text("input"), k.none("opt_bytes"))),
            e.let(
                "num",
                e.mb.as_(e.mb.as_(e.call(e.fld(v("num0"), "forget"), e.tup()), k.lo("t_i32")), k.lof("num_h", "own")),
            ),
            k.call("h_input_type", v("num"), *text("number")),
        ]

    def body_dup():
        """A duplicate of the body handle, owned (`handle_dup` yields any handle; adopted as the body's type)."""
        return e.mb.as_(k.call("h_dup", v("body")), k.lof("body_h", "own"))

    def listeners():
        """Statements: the listeners made and registered. The shared struct (or the pointer closure) holds the
        canvas, a duplicate of the body handle and the number input, never released (the page keeps the
        listeners); the listeners borrow the body, released when `_start` returns."""
        if mode == CLOSURE:
            return [
                *number_input(),
                e.let(
                    "on_down",
                    e.call(
                        k.lo("on_down_make"),
                        e.rec(
                            e.p("canvas", e.mb.as_(e.call(e.fld(v("canvas"), "move"), e.tup()), k.lof("canvas_h", "own"))),
                            e.p("body", body_dup()),
                            e.p("num", e.call(e.fld(v("num"), "move"), e.tup())),
                        ),
                    ),
                ),
                e.let("on_key", e.call(k.lo("on_key_make"), e.rec(e.p("body", body_dup())))),
                listen(v("body"), "pointerdown", "on_down"),
                listen(v("body"), "keydown", "on_key"),
            ]
        return [
            e.let(
                "shared",
                tm.alloc_or_trap(
                    e,
                    k.lib("libc", "malloc", k.sizeof(k.lo("t_pcaps"))),
                    k.lof("llvm", "ptr_to_int"),
                    k.lo("t_isize"),
                    e.call(k.lof("llvm", "trap"), e.tup()),
                ),
            ),
            k.set(
                k.fld(k.cast(v("shared"), "t_pcaps"), "canvas"),
                e.call(e.fld(v("canvas"), "forget"), e.tup()),
            ),
            e.let("body2", body_dup()),
            *number_input(),
            k.set(k.fld(k.cast(v("shared"), "t_pcaps"), "num"), e.call(e.fld(v("num"), "forget"), e.tup())),
            k.set(k.fld(k.cast(v("shared"), "t_pcaps"), "body"), e.call(e.fld(v("body2"), "forget"), e.tup())),
            listen(v("body"), "pointerdown", "on_down"),
            listen(v("body"), "keydown", "on_key"),
        ]

    start = e.seq(
        e.let("win", e.call(k.lof("webidl", "global"), e.tup())),
        e.let("doc", k.call("h_document", v("win"))),
        # `Document.body` is nullable: its option is matched (the page has one; none traps).
        e.match_of(
            k.call("h_body", v("doc")),
            "body0",
            None,
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
            e.p(
                "some",
                e.seq(
                    e.let("body", e.mb.as_(e.call(e.fld(v("body0"), "move"), e.tup()), k.lof("body_h", "own"))),
                    e.let("canvas", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
                    k.call("h_append", v("body"), v("canvas")),
                    *listeners(),
                ),
            ),
        ),
    )
    top.append(
        e.call(
            k.llvm("export_host_fn"),
            e.rec(
                e.p("mod", v("m")),
                e.p("name", e.s("_start")),
                e.p("params", e.tup()),
                e.p("ty", v("start_fn_t")),
                e.p("body", e.stage(start)),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(v("web"), "build"), tm.module_must(e, e.call_m0(v("m"), "render")))))
    return top
