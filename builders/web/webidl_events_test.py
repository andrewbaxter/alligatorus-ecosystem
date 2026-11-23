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
from ..collections import closure as closure_library
from ..collections import record as record_library

KEY_CAPACITY = 64
NUMBER_CAPACITY = 32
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


def module(builder, error_variant=None):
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
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("m", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("closure", builder.import_local("closure", closure_library.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_library.FILE)))
    # the options of the hooks' optional arguments: a text, any handle (a callback interface's is one)
    top.append(
        builder.let(
            "opt_bytes", builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_t"))
        )
    )
    top.append(builder.let("any_h", builder.call(builder.field(use("webidl"), "handle_any"), builder.tuple())))
    for name, interface in HANDLES:
        top.append(builder.let(name, builder.call(builder.field(use("webidl"), "handle"), builder.string(interface))))
    for bind, kind, interface, member in HOOKS:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(use("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(interface)),
                        builder.entry("member", builder.string(member)),
                    ),
                ),
            )
        )
    top.append(builder.let("start_fn_t", kit.fn_t([], "t_void")))
    # the callback signatures behind the object pointer: the owned event in (an `Event`, a `PointerEvent`, a
    # `KeyboardEvent`), nothing out
    for callback, handle in [("ev_cb", "ev_h"), ("pe_cb", "pe_h"), ("ke_cb", "ke_h")]:
        top.append(
            builder.let(
                callback,
                builder.call(
                    builder.field(use("closure"), "callable"),
                    builder.record(
                        builder.entry("arg", builder.field(use(handle), "type")), builder.entry("ret", use("t_void"))
                    ),
                ),
            )
        )
        top.append(builder.let(callback + "_t", builder.field(use(callback), "type")))
    # The one global: a static block holding an option of each listener's JS function handle (none until `_start`;
    # the page keeps the listeners, so the handles, which own the closures, are never released).
    top.append(
        builder.let("lis_opt", builder.call(builder.field(use("option"), "type"), builder.field(use("lis_h"), "type")))
    )
    top.append(
        builder.let(
            "keep_s",
            builder.call(
                kit.llvm("record"),
                builder.record(
                    builder.entry("down", builder.field(use("lis_opt"), "type")),
                    builder.entry("key", builder.field(use("lis_opt"), "type")),
                ),
            ),
        )
    )
    top.append(
        builder.let("keep_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("keep_s")), "raw"))
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                kit.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("keep")), builder.entry("ty", use("keep_s"))),
            ),
        )
    )
    for text in STRINGS:
        kit.text(top, "s_" + text, text)
    for name, capacity in [
        ("key_buf", KEY_CAPACITY),
        ("p_buf", NUMBER_CAPACITY),
        ("q_buf", NUMBER_CAPACITY),
        ("c_buf", NUMBER_CAPACITY),
    ]:
        top.append(
            builder.let(
                "t_" + name,
                builder.call(
                    kit.llvm("array"),
                    builder.record(
                        builder.entry("elem", use("t_u8")), builder.entry("count", builder.number(capacity))
                    ),
                ),
            )
        )
        kit.global_(top, name, "t_" + name)

    def buffer(name):
        return kit.cast(kit.gptr(name), "t_pu8")

    def text(name):
        """A text dependency as a hook's text argument: (ptr(u8), usize)."""
        return [kit.cstr("s_" + name), kit.num(len(name.encode()), "t_usize")]

    def captured(field):
        """The handle the closure captures as `field`, as the raw handle of its interface."""
        return builder.module_builder.as_(builder.field(use("self"), field), kit.lof(field + "_h", "raw"))

    # the listener's event: the closure's argument
    listener_event = use("arg")

    def must(option, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a downcast that holds here; none traps)."""
        return builder.match_of(
            option,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
        )

    def listener(name, callable_, captures, *statements):
        """The closure constructor `<name>_make` of the listener `name` (the callable type `callable_`) over the event
        and the `captures` (handle names)."""
        top.append(
            builder.let(
                name + "_make",
                builder.field(
                    builder.call(
                        builder.field(use("closure"), "new"),
                        builder.record(
                            builder.entry("callable", use(callable_)),
                            builder.entry(
                                "capture",
                                builder.record(
                                    *[
                                        builder.entry(capture, builder.field(use(capture + "_h"), "type"))
                                        for capture in captures
                                    ]
                                ),
                            ),
                            builder.entry("body", builder.stage(builder.sequence(*statements))),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def number(name, value):
        """Statements: the text of `x` (the number input's `value`) copied into the buffer `name`, its length bound
        as `<name>_n`."""
        return [
            kit.call("h_value_num", captured("num"), value),
            builder.let(name + "_s", kit.call("h_value", captured("num"))),
            builder.let(name + "_n", kit.call("h_string_len", use(name + "_s"))),
            kit.call("h_string_copy", use(name + "_s"), buffer(name), builder.number(NUMBER_CAPACITY)),
        ]

    # the pointer listener's event is a `PointerEvent` (the typed listener: no cast)
    listener(
        "on_down",
        "pe_cb_t",
        ["canvas", "body", "num"],
        builder.sequence(
            builder.let("pe", listener_event),
            builder.let("p", builder.module_builder.as_(kit.call("h_pressure", use("pe")), kit.lo("t_f64"))),
            *number("p_buf", kit.call("h_pow", use("p"), builder.number(1))),
            kit.call("h_set_attr", captured("body"), *text("data-p"), buffer("p_buf"), use("p_buf_n")),
            *number("q_buf", kit.add(use("p"), builder.number(1))),
            kit.call("h_set_attr", captured("body"), *text("data-q"), buffer("q_buf"), use("q_buf_n")),
            # getAttribute yields an option of the string handle (null for a missing attribute); its text is copied
            # into the key buffer, NUL-terminated for strtod
            builder.let("an", builder.module_builder.as_(builder.number(0), kit.lo("t_u32"))),
            builder.match_of(
                kit.call("h_get_attr", captured("body"), *text("data-p")),
                "ah",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.set(use("an"), kit.call("h_string_len", use("ah"))),
                        kit.call("h_string_copy", use("ah"), buffer("key_buf"), builder.number(KEY_CAPACITY)),
                    ),
                ),
                builder.entry("none", builder.sequence()),
            ),
            kit.set(kit.at(buffer("key_buf"), use("an")), kit.num(0, "t_u8")),
            builder.let("pp", kit.lib("libc", "strtod", buffer("key_buf"), kit.null())),
            kit.call(
                "h_width",
                captured("canvas"),
                builder.call(builder.field(kit.mul(use("pp"), builder.number(1000)), "trunc"), kit.lo("t_u32")),
            ),
            kit.call(
                "h_height",
                captured("canvas"),
                builder.call(
                    builder.field(kit.add(kit.call("h_tilt_x", use("pe")), builder.number(100)), "wrap"),
                    kit.lo("t_u32"),
                ),
            ),
            builder.let("seq", kit.call("h_coalesced", use("pe"))),
            kit.call(
                "h_tab_index",
                captured("body"),
                builder.call(builder.field(kit.call("h_seq_len", use("seq")), "wrap"), kit.lo("t_i32")),
            ),
            # a coalesced event is any handle (a sequence's element): borrowed as a `PointerEvent` by the borrow cast,
            # its pressure's text into the body's `data-c`
            builder.let("c0", kit.call("h_seq_get", use("seq"), kit.num(0, "t_u32"))),
            # the cast's result bound (it borrows `c0` while bound), then matched
            builder.let("c0r", kit.call("h_ref_pe", use("c0"))),
            must(
                use("c0r"),
                "c0p",
                *number("c_buf", builder.module_builder.as_(kit.call("h_pressure", use("c0p")), kit.lo("t_f64"))),
                kit.call("h_set_attr", captured("body"), *text("data-c"), buffer("c_buf"), use("c_buf_n")),
            ),
        ),
    )
    # registered, then its handle released while the body still holds the JS function: a click must never reach it
    listener(
        "on_click",
        "ev_cb_t",
        ["body"],
        kit.call("h_set_attr", captured("body"), *text("data-click"), *text("data-click")),
    )
    # the key listener's event is a `KeyboardEvent` (the typed listener)
    listener(
        "on_key",
        "ke_cb_t",
        ["body"],
        builder.sequence(
            builder.let("key", kit.call("h_key", listener_event)),
            builder.let("n", kit.call("h_string_len", use("key"))),
            kit.call("h_string_copy", use("key"), buffer("key_buf"), builder.number(KEY_CAPACITY)),
            kit.call("h_set_attr", captured("body"), *text("data-key"), buffer("key_buf"), use("n")),
        ),
    )

    def listen(target, event, dependency, field, hook):
        """Registers the listener closure bound as `dep` for `event` through the callback hook `hook`: moved into its
        JS function handle, kept in the global's `field`."""
        return builder.sequence(
            builder.let(
                "js_" + dependency,
                kit.call(
                    hook,
                    builder.call(
                        kit.lof("closure", "callback_of"),
                        builder.call(builder.field(use(dependency), "move"), builder.tuple()),
                    ),
                ),
            ),
            kit.call("h_listen", target, *text(event), kit.some("any_h", use("js_" + dependency)), kit.none("any_h")),
            kit.set(
                builder.field(builder.module_builder.as_(kit.gptr("keep"), kit.lo("keep_raw")), field),
                builder.call(
                    kit.lof("lis_opt", "some"),
                    builder.call(builder.field(use("js_" + dependency), "move"), builder.tuple()),
                ),
            ),
        )

    def listen_released(target, event, dependency):
        """Registers the listener closure bound as `dep` for `event`; its JS function handle is not kept: it drops
        when `_start`'s scope ends (released, its closure destroyed; the JS function the target holds throws when
        called)."""
        return builder.sequence(
            builder.let(
                "js_" + dependency,
                kit.call(
                    "h_listener",
                    builder.call(
                        kit.lof("closure", "callback_of"),
                        builder.call(builder.field(use(dependency), "move"), builder.tuple()),
                    ),
                ),
            ),
            kit.call("h_listen", target, *text(event), kit.some("any_h", use("js_" + dependency)), kit.none("any_h")),
        )

    def listeners():
        """Statements: the listeners made and registered. The pointer closure holds the canvas, a duplicate of the
        body handle and the number input (never attached), the key closure a duplicate of the body; the listeners
        borrow the body, released when `_start` returns. The canvas and the input (`createElement` yields an
        `Element`) and the body's duplicates (`handle_dup` and the cast yield new handles) are the casts' handles."""
        return [
            builder.let("num0", kit.call("h_create", use("doc"), *text("input"), kit.none("opt_bytes"))),
            must(
                kit.call("h_as_input", use("num0")),
                "num",
                kit.call("h_input_type", use("num"), *text("number")),
                must(
                    kit.call("h_as_canvas", use("canvas0")),
                    "canvas",
                    *[
                        statement
                        for duplicate in ["down", "key", "click"]
                        for statement in [builder.let("dup_" + duplicate, kit.call("h_dup", use("body")))]
                    ],
                    must(
                        kit.call("h_as_body", use("dup_down")),
                        "body_down",
                        must(
                            kit.call("h_as_body", use("dup_key")),
                            "body_key",
                            must(
                                kit.call("h_as_body", use("dup_click")),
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
                    kit.lo("on_down_make"),
                    builder.record(
                        builder.entry("canvas", builder.call(builder.field(use("canvas"), "move"), builder.tuple())),
                        builder.entry("body", builder.call(builder.field(use("body_down"), "move"), builder.tuple())),
                        builder.entry("num", builder.call(builder.field(use("num"), "move"), builder.tuple())),
                    ),
                ),
            ),
            builder.let(
                "on_key",
                builder.call(
                    kit.lo("on_key_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(use("body_key"), "move"), builder.tuple()))
                    ),
                ),
            ),
            builder.let(
                "on_click",
                builder.call(
                    kit.lo("on_click_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(use("body_click"), "move"), builder.tuple()))
                    ),
                ),
            ),
            # err_listener_type: the PointerEvent listener offered for keydown (a KeyboardEvent, not a PointerEvent)
            listen(
                use("body"),
                "pointerdown",
                "on_down",
                "down",
                "h_listener_key" if error_variant == "err_listener_type" else "h_listener_down",
            ),
            listen(use("body"), "keydown", "on_key", "key", "h_listener_key"),
            listen_released(use("body"), "click", "on_click"),
            *(
                [builder.let("js_pair", kit.call("h_listener", builder.tuple(kit.null(), kit.null())))]
                if error_variant == "err_pair"
                else []
            ),
        ]

    error_statements = {
        "err_i32": lambda: [
            builder.let("forged", builder.module_builder.as_(kit.num(3, "t_i32"), kit.lof("body_h", "raw")))
        ],
        "err_adopt": lambda: [
            builder.let("forged", builder.module_builder.as_(kit.call("h_dup", use("body")), kit.lof("body_h", "own")))
        ],
        "err_downcast": lambda: [kit.call("h_width", use("canvas0"), kit.num(1, "t_u32"))],
        "err_outlive": lambda: [
            builder.let("c2", kit.call("h_create", use("doc"), *text("canvas"), kit.none("opt_bytes"))),
            must(
                kit.call("h_ref_canvas", use("c2")),
                "c2c",
                builder.let("gone", builder.call(builder.field(use("c2"), "move"), builder.tuple())),
                kit.call("h_width", use("c2c"), kit.num(1, "t_u32")),
            ),
        ],
        "err_outlive_bound": lambda: [
            builder.let("c2", kit.call("h_create", use("doc"), *text("canvas"), kit.none("opt_bytes"))),
            builder.let("c2r", kit.call("h_ref_canvas", use("c2"))),
            builder.let("gone", builder.call(builder.field(use("c2"), "move"), builder.tuple())),
            must(use("c2r"), "c2c", kit.call("h_width", use("c2c"), kit.num(1, "t_u32"))),
        ],
        "err_return": lambda: [builder.let("leaked", builder.call(kit.lo("leak_ref"), builder.tuple()))],
    }
    if error_variant == "err_return":
        # the cast's result (unbound) of a canvas the function owns is its body's result: the canvas drops as it
        # returns
        kit.dep(
            top,
            "leak_ref",
            [],
            [],
            "t_i32",
            builder.let("win3", builder.call(kit.lof("webidl", "global"), builder.tuple())),
            builder.let("doc3", kit.call("h_document", use("win3"))),
            builder.let("c3", kit.call("h_create", use("doc3"), *text("canvas"), kit.none("opt_bytes"))),
            builder.module_builder.return_to("fn", kit.call("h_ref_canvas", use("c3"))),
        )
    start = builder.sequence(
        builder.let("win", builder.call(kit.lof("webidl", "global"), builder.tuple())),
        builder.let("doc", kit.call("h_document", use("win"))),
        # `Document.body` is nullable: its option is matched (the page has one; none traps).
        builder.match_of(
            kit.call("h_body", use("doc")),
            "body0",
            None,
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let("body", builder.call(builder.field(use("body0"), "move"), builder.tuple())),
                    builder.let("canvas0", kit.call("h_create", use("doc"), *text("canvas"), kit.none("opt_bytes"))),
                    kit.call("h_append", use("body"), use("canvas0")),
                    *error_statements.get(error_variant, lambda: [])(),
                    # the downcast checked on the wrong interface: a canvas is no input (none, its `data-cast`)
                    builder.match_of(
                        kit.call("h_as_input", use("canvas0")),
                        "wrong",
                        None,
                        builder.entry("some", kit.call("h_set_attr", use("body"), *text("data-cast"), *text("some"))),
                        builder.entry("none", kit.call("h_set_attr", use("body"), *text("data-cast"), *text("none"))),
                    ),
                    # the borrow cast likewise, its result bound first
                    builder.let("wrong_rb", kit.call("h_ref_input", use("canvas0"))),
                    builder.match_of(
                        use("wrong_rb"),
                        "wrong_r",
                        None,
                        builder.entry("some", kit.call("h_set_attr", use("body"), *text("data-cref"), *text("some"))),
                        builder.entry("none", kit.call("h_set_attr", use("body"), *text("data-cref"), *text("none"))),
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
                builder.entry("mod", use("m")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", use("start_fn_t")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("m")))
    return top
