"""webidl-events-test-closure-llvm.atz: a web app on the llvm target (wasm32, browser) exercising typed WebIDL
callbacks and the intrinsics. Each listener is a closure (closure-llvm.atz) owning its captures: the pointer listener
the canvas, a duplicate of the body and the number input, the key listener a duplicate of the body; `callback_of`
moves it into the callback hook, whose JS function handle owns it. `_start` creates a canvas and listens for
`pointerdown` and `keydown` on the body; the two handles are kept for the page's lifetime in the one global, a static
block holding an option of each. The pointer listener borrows the event as a `PointerEvent` (the `cast_ref` hook: a
borrow of the same handle, checked by the JS side; the canvas cast to an `HTMLInputElement` by it must fail: the body's
`data-cref` is "none"), the key listener casts its event to a `KeyboardEvent` (the `cast` hook: a new handle; the
canvas, the number input and the body's duplicates are cast likewise, and the canvas cast to an `HTMLInputElement`
must fail: `data-cast` is "none"); the pointer listener writes the text of
`pow(pressure, 1)` into the body's `data-p` and of `pressure + 1` into `data-q` (each the number input's `value` once
its `valueAsNumber` is set: a number's text without a C formatter: a browser's C runtime has its core alone,
libc-core.atz, no stdio), reads `data-p` back (`getAttribute`, `string_len`, `string_copy`, libc's `strtod`)
and writes `pressure * 1000` and `tiltX + 100` into the canvas's width and height and the number of coalesced events
into the body's `tabIndex`; the key listener copies the `KeyboardEvent.key` string into memory and sets it as the
body's `data-key` attribute. A third listener (`click`, setting `data-click`) is registered and its handle released
before `_start` returns: the body still holds the JS function, whose call must throw a JS Error and never reach the
destroyed closure (tests/web/webidl-events-test-closure-llvm.att)."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..collections import closure as closure_lib
from ..collections import record as record_lib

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
    # listeners for one event type: the event typed by the spec's event data (pointerdown a PointerEvent, keydown a
    # KeyboardEvent)
    ("h_listener_down", "callback", "EventListener", "pointerdown"),
    ("h_listener_key", "callback", "EventListener", "keydown"),
    ("h_pressure", "get", "PointerEvent", "pressure"),
    ("h_tilt_x", "get", "PointerEvent", "tiltX"),
    ("h_coalesced", "op", "PointerEvent", "getCoalescedEvents"),
    ("h_key", "get", "KeyboardEvent", "key"),
    ("h_width", "set", "HTMLCanvasElement", "width"),
    ("h_height", "set", "HTMLCanvasElement", "height"),
    ("h_tab_index", "set", "HTMLElement", "tabIndex"),
    ("h_set_attr", "op", "Element", "setAttribute"),
    ("h_seq_len", "intrinsic", "", "seq_len"),
    ("h_seq_get", "intrinsic", "", "seq_get"),
    ("h_string_len", "intrinsic", "", "string_len"),
    ("h_string_copy", "intrinsic", "", "string_copy"),
    ("h_get_attr", "op", "Element", "getAttribute"),
    ("h_pow", "intrinsic", "", "pow"),
    ("h_input_type", "set", "HTMLInputElement", "type"),
    ("h_value_num", "set", "HTMLInputElement", "valueAsNumber"),
    ("h_value", "get", "HTMLInputElement", "value"),
    # the checked downcasts (a new handle of the interface, none when the object is not one)
    ("h_as_canvas", "cast", "HTMLCanvasElement", ""),
    ("h_as_input", "cast", "HTMLInputElement", ""),
    ("h_as_body", "cast", "HTMLElement", ""),
    # the borrow casts (a borrow of the same handle as the interface's, none when the object is not one)
    ("h_ref_pe", "cast_ref", "PointerEvent", ""),
    ("h_ref_input", "cast_ref", "HTMLInputElement", ""),
    ("h_ref_canvas", "cast_ref", "HTMLCanvasElement", ""),
]
HANDLES = [
    ("ev_h", "Event"),
    ("pe_h", "PointerEvent"),
    ("ke_h", "KeyboardEvent"),
    ("body_h", "HTMLElement"),
    ("canvas_h", "HTMLCanvasElement"),
    ("num_h", "HTMLInputElement"),
    ("lis_h", "EventListener"),
]
STRINGS = [
    "canvas",
    "pointerdown",
    "keydown",
    "click",
    "data-key",
    "data-p",
    "data-q",
    "data-click",
    "input",
    "number",
    "data-cast",
    "data-cref",
    "data-c",
    "some",
    "none",
]


def module(e, err=None):
    """`err`: a variant that must fail to build: "err_pair" a plain `(call, object)` pair offered as a callback (a
    callback is only an owned closure moved in by `closure.callback_of`); "err_i32" an i32 converted into a handle;
    "err_adopt" a handle adopted as another interface's (there is no adopting type: only a hook makes a handle);
    "err_downcast" the `Element` `createElement` yields passed where an `HTMLCanvasElement` is expected (the downcast
    is the checked `cast` hook); "err_outlive" a borrow cast's result used after the handle it borrows was moved away
    (the borrow holds the handle's binding); "err_outlive_bound" the same with the result bound before the move (the
    binding borrows the handle); "err_return" a function's body yielding a borrow cast's result of a handle it owns
    (the payload borrow refuses to leave the function); "err_listener_type" the PointerEvent listener registered
    through the keydown listener hook (its event is a KeyboardEvent: the listener's callable type is not the hook's)."""
    top = []
    k = Kit(e)
    k.bind(top)
    v = e.v
    top.append(e.let("m", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("libc", e.import_local("libc", "libc-core.atz")))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(e))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("closure", e.import_local("closure", closure_lib.FILE)))
    top.append(e.let("record", e.import_local("record", record_lib.FILE)))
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
    # the callback signatures behind the object pointer: the owned event in (an `Event`, a `PointerEvent`, a
    # `KeyboardEvent`), nothing out
    for cb, h in [("ev_cb", "ev_h"), ("pe_cb", "pe_h"), ("ke_cb", "ke_h")]:
        top.append(
            e.let(
                cb,
                e.call(
                    e.fld(v("closure"), "callable"),
                    e.rec(e.p("arg", e.fld(v(h), "type")), e.p("ret", v("t_void"))),
                ),
            )
        )
        top.append(e.let(cb + "_t", e.fld(v(cb), "type")))
    # The one global: a static block holding an option of each listener's JS function handle (none until `_start`;
    # the page keeps the listeners, so the handles, which own the closures, are never released).
    top.append(e.let("lis_opt", e.call(e.fld(v("option"), "type"), e.fld(v("lis_h"), "type"))))
    top.append(
        e.let(
            "keep_s",
            e.call(
                k.llvm("record"),
                e.rec(e.p("down", e.fld(v("lis_opt"), "type")), e.p("key", e.fld(v("lis_opt"), "type"))),
            ),
        )
    )
    top.append(e.let("keep_raw", e.fld(e.call(e.fld(v("record"), "over"), v("keep_s")), "raw")))
    top.append(e.let("keep", e.call(k.llvm("alloc_dep"), e.rec(e.p("name", e.s("keep")), e.p("ty", v("keep_s"))))))
    for text in STRINGS:
        k.text(top, "s_" + text, text)
    for name, cap in [("key_buf", KEY_CAP), ("p_buf", NUM_CAP), ("q_buf", NUM_CAP), ("c_buf", NUM_CAP)]:
        top.append(e.let("t_" + name, e.call(k.llvm("array"), e.rec(e.p("elem", v("t_u8")), e.p("count", e.n(cap))))))
        k.global_(top, name, "t_" + name)

    def buf(name):
        return k.cast(k.gptr(name), "t_pu8")

    def text(name):
        """A text dependency as a hook's text argument: (ptr(u8), usize)."""
        return [k.cstr("s_" + name), k.num(len(name.encode()), "t_usize")]

    def caps(field):
        """The handle the closure captures as `field`, as the raw handle of its interface."""
        return e.mb.as_(e.fld(v("self"), field), k.lof(field + "_h", "raw"))

    # the listener's event: the closure's argument
    ev = v("arg")

    def must(opt, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a downcast that holds here; none traps)."""
        return e.match_of(
            opt,
            name,
            None,
            e.p("some", e.seq(*rest)),
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
        )

    def listener(name, callable_, captures, *stmts):
        """The closure constructor `<name>_make` of the listener `name` (the callable type `callable_`) over the event
        and the `captures` (handle names)."""
        top.append(
            e.let(
                name + "_make",
                e.fld(
                    e.call(
                        e.fld(v("closure"), "new"),
                        e.rec(
                            e.p("callable", v(callable_)),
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

    # the pointer listener's event is a `PointerEvent` (the typed listener: no cast)
    listener(
        "on_down",
        "pe_cb_t",
        ["canvas", "body", "num"],
        e.seq(
            e.let("pe", ev),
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
            # a coalesced event is any handle (a sequence's element): borrowed as a `PointerEvent` by the borrow cast,
            # its pressure's text into the body's `data-c`
            e.let("c0", k.call("h_seq_get", v("seq"), k.num(0, "t_u32"))),
            # the cast's result bound (it borrows `c0` while bound), then matched
            e.let("c0r", k.call("h_ref_pe", v("c0"))),
            must(
                v("c0r"),
                "c0p",
                *number("c_buf", e.mb.as_(k.call("h_pressure", v("c0p")), k.lo("t_f64"))),
                k.call("h_set_attr", caps("body"), *text("data-c"), buf("c_buf"), v("c_buf_n")),
            ),
        ),
    )
    # registered, then its handle released while the body still holds the JS function: a click must never reach it
    listener(
        "on_click",
        "ev_cb_t",
        ["body"],
        k.call("h_set_attr", caps("body"), *text("data-click"), *text("data-click")),
    )
    # the key listener's event is a `KeyboardEvent` (the typed listener)
    listener(
        "on_key",
        "ke_cb_t",
        ["body"],
        e.seq(
            e.let("key", k.call("h_key", ev)),
            e.let("n", k.call("h_string_len", v("key"))),
            k.call("h_string_copy", v("key"), buf("key_buf"), e.n(KEY_CAP)),
            k.call("h_set_attr", caps("body"), *text("data-key"), buf("key_buf"), v("n")),
        ),
    )

    def listen(target, event, dep, field, hook):
        """Registers the listener closure bound as `dep` for `event` through the callback hook `hook`: moved into its
        JS function handle, kept in the global's `field`."""
        return e.seq(
            e.let(
                "js_" + dep,
                k.call(hook, e.call(k.lof("closure", "callback_of"), e.call(e.fld(v(dep), "move"), e.tup()))),
            ),
            k.call("h_listen", target, *text(event), k.some("any_h", v("js_" + dep)), k.none("any_h")),
            k.set(
                e.fld(e.mb.as_(k.gptr("keep"), k.lo("keep_raw")), field),
                e.call(k.lof("lis_opt", "some"), e.call(e.fld(v("js_" + dep), "move"), e.tup())),
            ),
        )

    def listen_released(target, event, dep):
        """Registers the listener closure bound as `dep` for `event`; its JS function handle is not kept: it drops
        when `_start`'s scope ends (released, its closure destroyed; the JS function the target holds throws when
        called)."""
        return e.seq(
            e.let(
                "js_" + dep,
                k.call("h_listener", e.call(k.lof("closure", "callback_of"), e.call(e.fld(v(dep), "move"), e.tup()))),
            ),
            k.call("h_listen", target, *text(event), k.some("any_h", v("js_" + dep)), k.none("any_h")),
        )

    def listeners():
        """Statements: the listeners made and registered. The pointer closure holds the canvas, a duplicate of the
        body handle and the number input (never attached), the key closure a duplicate of the body; the listeners
        borrow the body, released when `_start` returns. The canvas and the input (`createElement` yields an
        `Element`) and the body's duplicates (`handle_dup` and the cast yield new handles) are the casts' handles."""
        return [
            e.let("num0", k.call("h_create", v("doc"), *text("input"), k.none("opt_bytes"))),
            must(
                k.call("h_as_input", v("num0")),
                "num",
                k.call("h_input_type", v("num"), *text("number")),
                must(
                    k.call("h_as_canvas", v("canvas0")),
                    "canvas",
                    *[
                        stmt
                        for dup in ["down", "key", "click"]
                        for stmt in [e.let("dup_" + dup, k.call("h_dup", v("body")))]
                    ],
                    must(
                        k.call("h_as_body", v("dup_down")),
                        "body_down",
                        must(
                            k.call("h_as_body", v("dup_key")),
                            "body_key",
                            must(
                                k.call("h_as_body", v("dup_click")),
                                "body_click",
                                *registered(),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def registered():
        """Statements: the listener closures made over the casts' handles and registered."""
        return [
            e.let(
                "on_down",
                e.call(
                    k.lo("on_down_make"),
                    e.rec(
                        e.p("canvas", e.call(e.fld(v("canvas"), "move"), e.tup())),
                        e.p("body", e.call(e.fld(v("body_down"), "move"), e.tup())),
                        e.p("num", e.call(e.fld(v("num"), "move"), e.tup())),
                    ),
                ),
            ),
            e.let(
                "on_key",
                e.call(k.lo("on_key_make"), e.rec(e.p("body", e.call(e.fld(v("body_key"), "move"), e.tup())))),
            ),
            e.let(
                "on_click",
                e.call(k.lo("on_click_make"), e.rec(e.p("body", e.call(e.fld(v("body_click"), "move"), e.tup())))),
            ),
            # err_listener_type: the PointerEvent listener offered for keydown (a KeyboardEvent, not a PointerEvent)
            listen(
                v("body"),
                "pointerdown",
                "on_down",
                "down",
                "h_listener_key" if err == "err_listener_type" else "h_listener_down",
            ),
            listen(v("body"), "keydown", "on_key", "key", "h_listener_key"),
            listen_released(v("body"), "click", "on_click"),
            *([e.let("js_pair", k.call("h_listener", e.tup(k.null(), k.null())))] if err == "err_pair" else []),
        ]

    err_stmts = {
        "err_i32": lambda: [e.let("forged", e.mb.as_(k.num(3, "t_i32"), k.lof("body_h", "raw")))],
        "err_adopt": lambda: [e.let("forged", e.mb.as_(k.call("h_dup", v("body")), k.lof("body_h", "own")))],
        "err_downcast": lambda: [k.call("h_width", v("canvas0"), k.num(1, "t_u32"))],
        "err_outlive": lambda: [
            e.let("c2", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
            must(
                k.call("h_ref_canvas", v("c2")),
                "c2c",
                e.let("gone", e.call(e.fld(v("c2"), "move"), e.tup())),
                k.call("h_width", v("c2c"), k.num(1, "t_u32")),
            ),
        ],
        "err_outlive_bound": lambda: [
            e.let("c2", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
            e.let("c2r", k.call("h_ref_canvas", v("c2"))),
            e.let("gone", e.call(e.fld(v("c2"), "move"), e.tup())),
            must(v("c2r"), "c2c", k.call("h_width", v("c2c"), k.num(1, "t_u32"))),
        ],
        "err_return": lambda: [e.let("leaked", e.call(k.lo("leak_ref"), e.tup()))],
    }
    if err == "err_return":
        # the cast's result (unbound) of a canvas the function owns is its body's result: the canvas drops as it
        # returns
        k.dep(
            top,
            "leak_ref",
            [],
            [],
            "t_i32",
            e.let("win3", e.call(k.lof("webidl", "global"), e.tup())),
            e.let("doc3", k.call("h_document", v("win3"))),
            e.let("c3", k.call("h_create", v("doc3"), *text("canvas"), k.none("opt_bytes"))),
            e.mb.return_to("fn", k.call("h_ref_canvas", v("c3"))),
        )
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
                    e.let("body", e.call(e.fld(v("body0"), "move"), e.tup())),
                    e.let("canvas0", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
                    k.call("h_append", v("body"), v("canvas0")),
                    *err_stmts.get(err, lambda: [])(),
                    # the downcast checked on the wrong interface: a canvas is no input (none, its `data-cast`)
                    e.match_of(
                        k.call("h_as_input", v("canvas0")),
                        "wrong",
                        None,
                        e.p("some", k.call("h_set_attr", v("body"), *text("data-cast"), *text("some"))),
                        e.p("none", k.call("h_set_attr", v("body"), *text("data-cast"), *text("none"))),
                    ),
                    # the borrow cast likewise, its result bound first
                    e.let("wrong_rb", k.call("h_ref_input", v("canvas0"))),
                    e.match_of(
                        v("wrong_rb"),
                        "wrong_r",
                        None,
                        e.p("some", k.call("h_set_attr", v("body"), *text("data-cref"), *text("some"))),
                        e.p("none", k.call("h_set_attr", v("body"), *text("data-cref"), *text("none"))),
                    ),
                    *listeners(),
                ),
            ),
        ),
    )
    top.append(
        e.call(
            e.fld(e.v("platform"), "main_fn"),
            e.rec(
                e.p("mod", v("m")),
                e.p("params", e.tup()),
                e.p("ty", v("start_fn_t")),
                e.p("body", e.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("m")))
    return top
