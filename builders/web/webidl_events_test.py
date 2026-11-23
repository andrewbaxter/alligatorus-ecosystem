"""webidl-events-test-closure.atz: a web app on the llvm target (wasm32, browser) exercising typed WebIDL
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
destroyed closure (tests/web/webidl-events-test-closure.att)."""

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


def module(builder, err=None):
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
    k = Kit(builder)
    k.bind(top)
    v = builder.use
    top.append(builder.let("m", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
    # the options of the hooks' optional arguments: a text, any handle (a callback interface's is one)
    top.append(
        builder.let(
            "opt_bytes", builder.call(builder.field(v("option"), "type"), builder.field(v("webidl"), "bytes_t"))
        )
    )
    top.append(builder.let("any_h", builder.call(builder.field(v("webidl"), "handle_any"), builder.tuple())))
    for name, iface in HANDLES:
        top.append(builder.let(name, builder.call(builder.field(v("webidl"), "handle"), builder.string(iface))))
    for bind, kind, iface, member in HOOKS:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(v("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(iface)), builder.entry("member", builder.string(member))
                    ),
                ),
            )
        )
    top.append(builder.let("start_fn_t", k.fn_t([], "t_void")))
    # the callback signatures behind the object pointer: the owned event in (an `Event`, a `PointerEvent`, a
    # `KeyboardEvent`), nothing out
    for cb, h in [("ev_cb", "ev_h"), ("pe_cb", "pe_h"), ("ke_cb", "ke_h")]:
        top.append(
            builder.let(
                cb,
                builder.call(
                    builder.field(v("closure"), "callable"),
                    builder.record(
                        builder.entry("arg", builder.field(v(h), "type")), builder.entry("ret", v("t_void"))
                    ),
                ),
            )
        )
        top.append(builder.let(cb + "_t", builder.field(v(cb), "type")))
    # The one global: a static block holding an option of each listener's JS function handle (none until `_start`;
    # the page keeps the listeners, so the handles, which own the closures, are never released).
    top.append(
        builder.let("lis_opt", builder.call(builder.field(v("option"), "type"), builder.field(v("lis_h"), "type")))
    )
    top.append(
        builder.let(
            "keep_s",
            builder.call(
                k.llvm("record"),
                builder.record(
                    builder.entry("down", builder.field(v("lis_opt"), "type")),
                    builder.entry("key", builder.field(v("lis_opt"), "type")),
                ),
            ),
        )
    )
    top.append(
        builder.let("keep_raw", builder.field(builder.call(builder.field(v("record"), "over"), v("keep_s")), "raw"))
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                k.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("keep")), builder.entry("ty", v("keep_s"))),
            ),
        )
    )
    for text in STRINGS:
        k.text(top, "s_" + text, text)
    for name, cap in [("key_buf", KEY_CAP), ("p_buf", NUM_CAP), ("q_buf", NUM_CAP), ("c_buf", NUM_CAP)]:
        top.append(
            builder.let(
                "t_" + name,
                builder.call(
                    k.llvm("array"),
                    builder.record(builder.entry("elem", v("t_u8")), builder.entry("count", builder.number(cap))),
                ),
            )
        )
        k.global_(top, name, "t_" + name)

    def buf(name):
        return k.cast(k.gptr(name), "t_pu8")

    def text(name):
        """A text dependency as a hook's text argument: (ptr(u8), usize)."""
        return [k.cstr("s_" + name), k.num(len(name.encode()), "t_usize")]

    def caps(field):
        """The handle the closure captures as `field`, as the raw handle of its interface."""
        return builder.module_builder.as_(builder.field(v("self"), field), k.lof(field + "_h", "raw"))

    # the listener's event: the closure's argument
    ev = v("arg")

    def must(opt, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a downcast that holds here; none traps)."""
        return builder.match_of(
            opt,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
        )

    def listener(name, callable_, captures, *stmts):
        """The closure constructor `<name>_make` of the listener `name` (the callable type `callable_`) over the event
        and the `captures` (handle names)."""
        top.append(
            builder.let(
                name + "_make",
                builder.field(
                    builder.call(
                        builder.field(v("closure"), "new"),
                        builder.record(
                            builder.entry("callable", v(callable_)),
                            builder.entry(
                                "capture",
                                builder.record(
                                    *[builder.entry(c, builder.field(v(c + "_h"), "type")) for c in captures]
                                ),
                            ),
                            builder.entry("body", builder.stage(builder.sequence(*stmts))),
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
            builder.let(name + "_s", k.call("h_value", caps("num"))),
            builder.let(name + "_n", k.call("h_string_len", v(name + "_s"))),
            k.call("h_string_copy", v(name + "_s"), buf(name), builder.number(NUM_CAP)),
        ]

    # the pointer listener's event is a `PointerEvent` (the typed listener: no cast)
    listener(
        "on_down",
        "pe_cb_t",
        ["canvas", "body", "num"],
        builder.sequence(
            builder.let("pe", ev),
            builder.let("p", builder.module_builder.as_(k.call("h_pressure", v("pe")), k.lo("t_f64"))),
            *number("p_buf", k.call("h_pow", v("p"), builder.number(1))),
            k.call("h_set_attr", caps("body"), *text("data-p"), buf("p_buf"), v("p_buf_n")),
            *number("q_buf", k.add(v("p"), builder.number(1))),
            k.call("h_set_attr", caps("body"), *text("data-q"), buf("q_buf"), v("q_buf_n")),
            # getAttribute yields an option of the string handle (null for a missing attribute); its text is copied
            # into the key buffer, NUL-terminated for strtod
            builder.let("an", builder.module_builder.as_(builder.number(0), k.lo("t_u32"))),
            builder.match_of(
                k.call("h_get_attr", caps("body"), *text("data-p")),
                "ah",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        k.set(v("an"), k.call("h_string_len", v("ah"))),
                        k.call("h_string_copy", v("ah"), buf("key_buf"), builder.number(KEY_CAP)),
                    ),
                ),
                builder.entry("none", builder.sequence()),
            ),
            k.set(k.at(buf("key_buf"), v("an")), k.num(0, "t_u8")),
            builder.let("pp", k.lib("libc", "strtod", buf("key_buf"), k.null())),
            k.call(
                "h_width",
                caps("canvas"),
                builder.call(builder.field(k.mul(v("pp"), builder.number(1000)), "trunc"), k.lo("t_u32")),
            ),
            k.call(
                "h_height",
                caps("canvas"),
                builder.call(
                    builder.field(k.add(k.call("h_tilt_x", v("pe")), builder.number(100)), "wrap"), k.lo("t_u32")
                ),
            ),
            builder.let("seq", k.call("h_coalesced", v("pe"))),
            k.call(
                "h_tab_index",
                caps("body"),
                builder.call(builder.field(k.call("h_seq_len", v("seq")), "wrap"), k.lo("t_i32")),
            ),
            # a coalesced event is any handle (a sequence's element): borrowed as a `PointerEvent` by the borrow cast,
            # its pressure's text into the body's `data-c`
            builder.let("c0", k.call("h_seq_get", v("seq"), k.num(0, "t_u32"))),
            # the cast's result bound (it borrows `c0` while bound), then matched
            builder.let("c0r", k.call("h_ref_pe", v("c0"))),
            must(
                v("c0r"),
                "c0p",
                *number("c_buf", builder.module_builder.as_(k.call("h_pressure", v("c0p")), k.lo("t_f64"))),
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
        builder.sequence(
            builder.let("key", k.call("h_key", ev)),
            builder.let("n", k.call("h_string_len", v("key"))),
            k.call("h_string_copy", v("key"), buf("key_buf"), builder.number(KEY_CAP)),
            k.call("h_set_attr", caps("body"), *text("data-key"), buf("key_buf"), v("n")),
        ),
    )

    def listen(target, event, dep, field, hook):
        """Registers the listener closure bound as `dep` for `event` through the callback hook `hook`: moved into its
        JS function handle, kept in the global's `field`."""
        return builder.sequence(
            builder.let(
                "js_" + dep,
                k.call(
                    hook,
                    builder.call(
                        k.lof("closure", "callback_of"), builder.call(builder.field(v(dep), "move"), builder.tuple())
                    ),
                ),
            ),
            k.call("h_listen", target, *text(event), k.some("any_h", v("js_" + dep)), k.none("any_h")),
            k.set(
                builder.field(builder.module_builder.as_(k.gptr("keep"), k.lo("keep_raw")), field),
                builder.call(
                    k.lof("lis_opt", "some"), builder.call(builder.field(v("js_" + dep), "move"), builder.tuple())
                ),
            ),
        )

    def listen_released(target, event, dep):
        """Registers the listener closure bound as `dep` for `event`; its JS function handle is not kept: it drops
        when `_start`'s scope ends (released, its closure destroyed; the JS function the target holds throws when
        called)."""
        return builder.sequence(
            builder.let(
                "js_" + dep,
                k.call(
                    "h_listener",
                    builder.call(
                        k.lof("closure", "callback_of"), builder.call(builder.field(v(dep), "move"), builder.tuple())
                    ),
                ),
            ),
            k.call("h_listen", target, *text(event), k.some("any_h", v("js_" + dep)), k.none("any_h")),
        )

    def listeners():
        """Statements: the listeners made and registered. The pointer closure holds the canvas, a duplicate of the
        body handle and the number input (never attached), the key closure a duplicate of the body; the listeners
        borrow the body, released when `_start` returns. The canvas and the input (`createElement` yields an
        `Element`) and the body's duplicates (`handle_dup` and the cast yield new handles) are the casts' handles."""
        return [
            builder.let("num0", k.call("h_create", v("doc"), *text("input"), k.none("opt_bytes"))),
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
                        for stmt in [builder.let("dup_" + dup, k.call("h_dup", v("body")))]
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
            builder.let(
                "on_down",
                builder.call(
                    k.lo("on_down_make"),
                    builder.record(
                        builder.entry("canvas", builder.call(builder.field(v("canvas"), "move"), builder.tuple())),
                        builder.entry("body", builder.call(builder.field(v("body_down"), "move"), builder.tuple())),
                        builder.entry("num", builder.call(builder.field(v("num"), "move"), builder.tuple())),
                    ),
                ),
            ),
            builder.let(
                "on_key",
                builder.call(
                    k.lo("on_key_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(v("body_key"), "move"), builder.tuple()))
                    ),
                ),
            ),
            builder.let(
                "on_click",
                builder.call(
                    k.lo("on_click_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(v("body_click"), "move"), builder.tuple()))
                    ),
                ),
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
            *(
                [builder.let("js_pair", k.call("h_listener", builder.tuple(k.null(), k.null())))]
                if err == "err_pair"
                else []
            ),
        ]

    err_stmts = {
        "err_i32": lambda: [
            builder.let("forged", builder.module_builder.as_(k.num(3, "t_i32"), k.lof("body_h", "raw")))
        ],
        "err_adopt": lambda: [
            builder.let("forged", builder.module_builder.as_(k.call("h_dup", v("body")), k.lof("body_h", "own")))
        ],
        "err_downcast": lambda: [k.call("h_width", v("canvas0"), k.num(1, "t_u32"))],
        "err_outlive": lambda: [
            builder.let("c2", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
            must(
                k.call("h_ref_canvas", v("c2")),
                "c2c",
                builder.let("gone", builder.call(builder.field(v("c2"), "move"), builder.tuple())),
                k.call("h_width", v("c2c"), k.num(1, "t_u32")),
            ),
        ],
        "err_outlive_bound": lambda: [
            builder.let("c2", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
            builder.let("c2r", k.call("h_ref_canvas", v("c2"))),
            builder.let("gone", builder.call(builder.field(v("c2"), "move"), builder.tuple())),
            must(v("c2r"), "c2c", k.call("h_width", v("c2c"), k.num(1, "t_u32"))),
        ],
        "err_return": lambda: [builder.let("leaked", builder.call(k.lo("leak_ref"), builder.tuple()))],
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
            builder.let("win3", builder.call(k.lof("webidl", "global"), builder.tuple())),
            builder.let("doc3", k.call("h_document", v("win3"))),
            builder.let("c3", k.call("h_create", v("doc3"), *text("canvas"), k.none("opt_bytes"))),
            builder.module_builder.return_to("fn", k.call("h_ref_canvas", v("c3"))),
        )
    start = builder.sequence(
        builder.let("win", builder.call(k.lof("webidl", "global"), builder.tuple())),
        builder.let("doc", k.call("h_document", v("win"))),
        # `Document.body` is nullable: its option is matched (the page has one; none traps).
        builder.match_of(
            k.call("h_body", v("doc")),
            "body0",
            None,
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let("body", builder.call(builder.field(v("body0"), "move"), builder.tuple())),
                    builder.let("canvas0", k.call("h_create", v("doc"), *text("canvas"), k.none("opt_bytes"))),
                    k.call("h_append", v("body"), v("canvas0")),
                    *err_stmts.get(err, lambda: [])(),
                    # the downcast checked on the wrong interface: a canvas is no input (none, its `data-cast`)
                    builder.match_of(
                        k.call("h_as_input", v("canvas0")),
                        "wrong",
                        None,
                        builder.entry("some", k.call("h_set_attr", v("body"), *text("data-cast"), *text("some"))),
                        builder.entry("none", k.call("h_set_attr", v("body"), *text("data-cast"), *text("none"))),
                    ),
                    # the borrow cast likewise, its result bound first
                    builder.let("wrong_rb", k.call("h_ref_input", v("canvas0"))),
                    builder.match_of(
                        v("wrong_rb"),
                        "wrong_r",
                        None,
                        builder.entry("some", k.call("h_set_attr", v("body"), *text("data-cref"), *text("some"))),
                        builder.entry("none", k.call("h_set_attr", v("body"), *text("data-cref"), *text("none"))),
                    ),
                    *listeners(),
                ),
            ),
        ),
    )
    top.append(
        builder.call(
            builder.field(builder.use("platform"), "main_fn"),
            builder.record(
                builder.entry("mod", v("m")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", v("start_fn_t")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("m")))
    return top
