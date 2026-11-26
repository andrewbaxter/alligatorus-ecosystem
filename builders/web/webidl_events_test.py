"""webidl_events_test_closure.atz: a web app on the llvm target (wasm32, browser) exercising typed WebIDL
callbacks and the intrinsics. Each listener is a closure (closure_llvm.atz) owning its captures: the pointer listener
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
libc_core.atz, no stdio), reads `data-p` back (`getAttribute`, `string_length`, `string_copy`, libc's `strtod`)
and writes `pressure * 1000` and `tiltX + 100` into the canvas's width and height and the number of coalesced events
into the body's `tabIndex`; the key listener copies the `KeyboardEvent.key` string into memory and sets it as the
body's `data-key` attribute. A third listener (`click`, setting `data-click`) is registered and its handle released
before `_start` returns: the body still holds the JS function, whose call must throw a JS Error and never reach the
destroyed closure (tests/web/webidl_events_test_closure.att)."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..collections import closure as closure_library
from ..collections import record as record_library

KEY_CAPACITY = 64
NUMBER_CAPACITY = 32
HOOKS = [
    ("hook_duplicate", "intrinsic", "", "handle_duplicate"),
    ("hook_document", "get", "Window", "document"),
    ("hook_body", "get", "Document", "body"),
    ("hook_create", "op", "Document", "createElement"),
    ("hook_append", "op", "Node", "appendChild"),
    ("hook_listen", "op", "EventTarget", "addEventListener"),
    ("hook_listener", "callback", "EventListener", ""),
    # listeners for one event type: the event typed by the spec's event data (pointerdown a PointerEvent, keydown a
    # KeyboardEvent)
    ("hook_listener_down", "callback", "EventListener", "pointerdown"),
    ("hook_listener_key", "callback", "EventListener", "keydown"),
    ("hook_pressure", "get", "PointerEvent", "pressure"),
    ("hook_tilt_x", "get", "PointerEvent", "tiltX"),
    ("hook_coalesced", "op", "PointerEvent", "getCoalescedEvents"),
    ("hook_key", "get", "KeyboardEvent", "key"),
    ("hook_width", "set", "HTMLCanvasElement", "width"),
    ("hook_height", "set", "HTMLCanvasElement", "height"),
    ("hook_tab_index", "set", "HTMLElement", "tabIndex"),
    ("hook_set_attribute", "op", "Element", "setAttribute"),
    ("hook_sequence_length", "intrinsic", "", "sequence_length"),
    ("hook_sequence_get", "intrinsic", "", "sequence_get"),
    ("hook_string_length", "intrinsic", "", "string_length"),
    ("hook_string_copy", "intrinsic", "", "string_copy"),
    ("hook_get_attribute", "op", "Element", "getAttribute"),
    ("hook_pow", "intrinsic", "", "pow"),
    ("hook_input_type", "set", "HTMLInputElement", "type"),
    ("hook_value_as_number", "set", "HTMLInputElement", "valueAsNumber"),
    ("hook_value", "get", "HTMLInputElement", "value"),
    # the checked downcasts (a new handle of the interface, none when the object is not one)
    ("hook_as_canvas", "cast", "HTMLCanvasElement", ""),
    ("hook_as_input", "cast", "HTMLInputElement", ""),
    ("hook_as_body", "cast", "HTMLElement", ""),
    # the borrow casts (a borrow of the same handle as the interface's, none when the object is not one)
    ("hook_reference_pointer_event", "cast_ref", "PointerEvent", ""),
    ("hook_reference_input", "cast_ref", "HTMLInputElement", ""),
    ("hook_reference_canvas", "cast_ref", "HTMLCanvasElement", ""),
]
HANDLES = [
    ("event_handle", "Event"),
    ("pointer_event_handle", "PointerEvent"),
    ("keyboard_event_handle", "KeyboardEvent"),
    ("body_handle", "HTMLElement"),
    ("canvas_handle", "HTMLCanvasElement"),
    ("number_input_handle", "HTMLInputElement"),
    ("listener_handle", "EventListener"),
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
    """`error_variant`: a variant that must fail to build: "error_pair" a plain `(call, object)` pair offered as a
    callback (a callback is only an owned closure moved in by `closure.callback_of`); "error_i32" an i32 converted into
    a handle; "error_adopt" a handle adopted as another interface's (there is no adopting type: only a hook makes a
    handle); "error_downcast" the `Element` `createElement` yields passed where an `HTMLCanvasElement` is expected (the
    downcast is the checked `cast` hook); "error_outlive" a borrow cast's result used after the handle it borrows was
    moved away (the borrow holds the handle's binding); "error_outlive_bound" the same with the result bound before the
    move (the binding borrows the handle); "error_return" a function's body yielding a borrow cast's result of a handle
    it owns (the payload borrow refuses to leave the function); "error_listener_type" the PointerEvent listener
    registered through the keydown listener hook (its event is a KeyboardEvent: the listener's callable type is not the
    hook's)."""
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_core.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl_llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("closure", builder.import_local("closure", closure_library.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_library.FILE)))
    # the options of the hooks' optional arguments: a text, any handle (a callback interface's is one)
    top.append(
        builder.let(
            "option_bytes",
            builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_type")),
        )
    )
    top.append(builder.let("any_handle", builder.call(builder.field(use("webidl"), "handle_any"), builder.tuple())))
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
    top.append(builder.let("start_function_type", kit.function_type([], "type_void")))
    # the callback signatures behind the object pointer: the owned event in (an `Event`, a `PointerEvent`, a
    # `KeyboardEvent`), nothing out
    for callback, handle in [
        ("event_callback", "event_handle"),
        ("pointer_event_callback", "pointer_event_handle"),
        ("keyboard_event_callback", "keyboard_event_handle"),
    ]:
        top.append(
            builder.let(
                callback,
                builder.call(
                    builder.field(use("closure"), "callable"),
                    builder.record(
                        builder.entry("arg", builder.field(use(handle), "type")), builder.entry("ret", use("type_void"))
                    ),
                ),
            )
        )
        top.append(builder.let(callback + "_type", builder.field(use(callback), "type")))
    # The one global: a static block holding an option of each listener's JS function handle (none until `_start`;
    # the page keeps the listeners, so the handles, which own the closures, are never released).
    top.append(
        builder.let(
            "listener_option",
            builder.call(builder.field(use("option"), "type"), builder.field(use("listener_handle"), "type")),
        )
    )
    top.append(
        builder.let(
            "keep_struct",
            builder.call(
                kit.llvm("record"),
                builder.record(
                    builder.entry("down", builder.field(use("listener_option"), "type")),
                    builder.entry("key", builder.field(use("listener_option"), "type")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "keep_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("keep_struct")), "raw")
        )
    )
    top.append(
        builder.let(
            "keep",
            builder.call(
                kit.llvm("allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("keep")), builder.entry("type", use("keep_struct"))
                ),
            ),
        )
    )
    for text in STRINGS:
        kit.text(top, "text_" + text, text)
    for name, capacity in [
        ("key_buffer", KEY_CAPACITY),
        ("power_buffer", NUMBER_CAPACITY),
        ("sum_buffer", NUMBER_CAPACITY),
        ("coalesced_buffer", NUMBER_CAPACITY),
    ]:
        top.append(
            builder.let(
                "type_" + name,
                builder.call(
                    kit.llvm("array"),
                    builder.record(
                        builder.entry("element", use("type_u8")), builder.entry("count", builder.number(capacity))
                    ),
                ),
            )
        )
        kit.global_zeroed(top, name, "type_" + name)

    def buffer(name):
        return kit.cast(kit.global_pointer(name), "type_pointer_u8")

    def text(name):
        """A text dependency as a hook's text argument: (ptr(u8), usize)."""
        return [kit.c_string("text_" + name), kit.number(len(name.encode()), "type_usize")]

    def captured(field):
        """The handle the closure captures as `field`, as the raw handle of its interface."""
        return builder.module_builder.as_(builder.field(use("self"), field), kit.lower_field(field + "_handle", "raw"))

    # the listener's event: the closure's argument
    listener_event = use("arg")

    def must(option, name, *rest):
        """`rest` with `name` bound to the payload of the option `option` (a downcast that holds here; none traps)."""
        return builder.match_of(
            option,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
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
                                        builder.entry(capture, builder.field(use(capture + "_handle"), "type"))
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
        """Statements: the text of `value` (the number input's `value`) copied into the buffer `name`, its length bound
        as `<name>_length`."""
        return [
            kit.call("hook_value_as_number", captured("number_input"), value),
            builder.let(name + "_string", kit.call("hook_value", captured("number_input"))),
            builder.let(name + "_length", kit.call("hook_string_length", use(name + "_string"))),
            kit.call("hook_string_copy", use(name + "_string"), buffer(name), builder.number(NUMBER_CAPACITY)),
        ]

    # the pointer listener's event is a `PointerEvent` (the typed listener: no cast)
    listener(
        "on_down",
        "pointer_event_callback_type",
        ["canvas", "body", "number_input"],
        builder.sequence(
            builder.let("pointer_event", listener_event),
            builder.let(
                "pressure",
                builder.module_builder.as_(kit.call("hook_pressure", use("pointer_event")), kit.lower_use("type_f64")),
            ),
            *number("power_buffer", kit.call("hook_pow", use("pressure"), builder.number(1))),
            kit.call(
                "hook_set_attribute",
                captured("body"),
                *text("data-p"),
                buffer("power_buffer"),
                use("power_buffer_length"),
            ),
            *number("sum_buffer", kit.add(use("pressure"), builder.number(1))),
            kit.call(
                "hook_set_attribute", captured("body"), *text("data-q"), buffer("sum_buffer"), use("sum_buffer_length")
            ),
            # getAttribute yields an option of the string handle (null for a missing attribute); its text is copied
            # into the key buffer, NUL-terminated for strtod
            builder.let("attribute_length", builder.module_builder.as_(builder.number(0), kit.lower_use("type_u32"))),
            builder.match_of(
                kit.call("hook_get_attribute", captured("body"), *text("data-p")),
                "attribute_string",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.set(use("attribute_length"), kit.call("hook_string_length", use("attribute_string"))),
                        kit.call(
                            "hook_string_copy",
                            use("attribute_string"),
                            buffer("key_buffer"),
                            builder.number(KEY_CAPACITY),
                        ),
                    ),
                ),
                builder.entry("none", builder.sequence()),
            ),
            kit.set(kit.at(buffer("key_buffer"), use("attribute_length")), kit.number(0, "type_u8")),
            builder.let("parsed_pressure", kit.library_call("libc", "strtod", buffer("key_buffer"), kit.null())),
            kit.call(
                "hook_width",
                captured("canvas"),
                builder.call(
                    builder.field(kit.multiply(use("parsed_pressure"), builder.number(1000)), "trunc"),
                    kit.lower_use("type_u32"),
                ),
            ),
            kit.call(
                "hook_height",
                captured("canvas"),
                builder.call(
                    builder.field(kit.add(kit.call("hook_tilt_x", use("pointer_event")), builder.number(100)), "wrap"),
                    kit.lower_use("type_u32"),
                ),
            ),
            builder.let("coalesced_events", kit.call("hook_coalesced", use("pointer_event"))),
            kit.call(
                "hook_tab_index",
                captured("body"),
                builder.call(
                    builder.field(kit.call("hook_sequence_length", use("coalesced_events")), "wrap"),
                    kit.lower_use("type_i32"),
                ),
            ),
            # a coalesced event is any handle (a sequence's element): borrowed as a `PointerEvent` by the borrow cast,
            # its pressure's text into the body's `data-c`
            builder.let(
                "first_coalesced", kit.call("hook_sequence_get", use("coalesced_events"), kit.number(0, "type_u32"))
            ),
            # the cast's result bound (it borrows `c0` while bound), then matched
            builder.let(
                "first_coalesced_borrow_cast", kit.call("hook_reference_pointer_event", use("first_coalesced"))
            ),
            must(
                use("first_coalesced_borrow_cast"),
                "first_coalesced_borrowed",
                *number(
                    "coalesced_buffer",
                    builder.module_builder.as_(
                        kit.call("hook_pressure", use("first_coalesced_borrowed")), kit.lower_use("type_f64")
                    ),
                ),
                kit.call(
                    "hook_set_attribute",
                    captured("body"),
                    *text("data-c"),
                    buffer("coalesced_buffer"),
                    use("coalesced_buffer_length"),
                ),
            ),
        ),
    )
    # registered, then its handle released while the body still holds the JS function: a click must never reach it
    listener(
        "on_click",
        "event_callback_type",
        ["body"],
        kit.call("hook_set_attribute", captured("body"), *text("data-click"), *text("data-click")),
    )
    # the key listener's event is a `KeyboardEvent` (the typed listener)
    listener(
        "on_key",
        "keyboard_event_callback_type",
        ["body"],
        builder.sequence(
            builder.let("key", kit.call("hook_key", listener_event)),
            builder.let("key_length", kit.call("hook_string_length", use("key"))),
            kit.call("hook_string_copy", use("key"), buffer("key_buffer"), builder.number(KEY_CAPACITY)),
            kit.call(
                "hook_set_attribute", captured("body"), *text("data-key"), buffer("key_buffer"), use("key_length")
            ),
        ),
    )

    def listen(target, event, dependency, field, hook):
        """Registers the listener closure bound as `dependency` for `event` through the callback hook `hook`: moved into
        its JS function handle, kept in the global's `field`."""
        return builder.sequence(
            builder.let(
                "js_" + dependency,
                kit.call(
                    hook,
                    builder.call(
                        kit.lower_field("closure", "callback_of"),
                        builder.call(builder.field(use(dependency), "move"), builder.tuple()),
                    ),
                ),
            ),
            kit.call(
                "hook_listen",
                target,
                *text(event),
                kit.some("any_handle", use("js_" + dependency)),
                kit.none("any_handle"),
            ),
            kit.set(
                builder.field(builder.module_builder.as_(kit.global_pointer("keep"), kit.lower_use("keep_raw")), field),
                builder.call(
                    kit.lower_field("listener_option", "some"),
                    builder.call(builder.field(use("js_" + dependency), "move"), builder.tuple()),
                ),
            ),
        )

    def listen_released(target, event, dependency):
        """Registers the listener closure bound as `dependency` for `event`; its JS function handle is not kept: it
        drops when `_start`'s scope ends (released, its closure destroyed; the JS function the target holds throws when
        called)."""
        return builder.sequence(
            builder.let(
                "js_" + dependency,
                kit.call(
                    "hook_listener",
                    builder.call(
                        kit.lower_field("closure", "callback_of"),
                        builder.call(builder.field(use(dependency), "move"), builder.tuple()),
                    ),
                ),
            ),
            kit.call(
                "hook_listen",
                target,
                *text(event),
                kit.some("any_handle", use("js_" + dependency)),
                kit.none("any_handle"),
            ),
        )

    def listeners():
        """Statements: the listeners made and registered. The pointer closure holds the canvas, a duplicate of the
        body handle and the number input (never attached), the key closure a duplicate of the body; the listeners
        borrow the body, released when `_start` returns. The canvas and the input (`createElement` yields an
        `Element`) and the body's duplicates (`handle_duplicate` and the cast yield new handles) are the casts' handles.
        """
        return [
            builder.let(
                "input_element", kit.call("hook_create", use("document"), *text("input"), kit.none("option_bytes"))
            ),
            must(
                kit.call("hook_as_input", use("input_element")),
                "number_input",
                kit.call("hook_input_type", use("number_input"), *text("number")),
                must(
                    kit.call("hook_as_canvas", use("canvas_element")),
                    "canvas",
                    *[
                        statement
                        for duplicate in ["down", "key", "click"]
                        for statement in [
                            builder.let("duplicate_" + duplicate, kit.call("hook_duplicate", use("body")))
                        ]
                    ],
                    must(
                        kit.call("hook_as_body", use("duplicate_down")),
                        "body_down",
                        must(
                            kit.call("hook_as_body", use("duplicate_key")),
                            "body_key",
                            must(
                                kit.call("hook_as_body", use("duplicate_click")),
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
                    kit.lower_use("on_down_make"),
                    builder.record(
                        builder.entry("canvas", builder.call(builder.field(use("canvas"), "move"), builder.tuple())),
                        builder.entry("body", builder.call(builder.field(use("body_down"), "move"), builder.tuple())),
                        builder.entry(
                            "number_input", builder.call(builder.field(use("number_input"), "move"), builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.let(
                "on_key",
                builder.call(
                    kit.lower_use("on_key_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(use("body_key"), "move"), builder.tuple()))
                    ),
                ),
            ),
            builder.let(
                "on_click",
                builder.call(
                    kit.lower_use("on_click_make"),
                    builder.record(
                        builder.entry("body", builder.call(builder.field(use("body_click"), "move"), builder.tuple()))
                    ),
                ),
            ),
            # error_listener_type: the PointerEvent listener offered for keydown (a KeyboardEvent, not a PointerEvent)
            listen(
                use("body"),
                "pointerdown",
                "on_down",
                "down",
                "hook_listener_key" if error_variant == "error_listener_type" else "hook_listener_down",
            ),
            listen(use("body"), "keydown", "on_key", "key", "hook_listener_key"),
            listen_released(use("body"), "click", "on_click"),
            *(
                [builder.let("js_pair", kit.call("hook_listener", builder.tuple(kit.null(), kit.null())))]
                if error_variant == "error_pair"
                else []
            ),
        ]

    error_statements = {
        "error_i32": lambda: [
            builder.let(
                "forged", builder.module_builder.as_(kit.number(3, "type_i32"), kit.lower_field("body_handle", "raw"))
            )
        ],
        "error_adopt": lambda: [
            builder.let(
                "forged",
                builder.module_builder.as_(
                    kit.call("hook_duplicate", use("body")), kit.lower_field("body_handle", "own")
                ),
            )
        ],
        "error_downcast": lambda: [kit.call("hook_width", use("canvas_element"), kit.number(1, "type_u32"))],
        "error_outlive": lambda: [
            builder.let(
                "second_canvas", kit.call("hook_create", use("document"), *text("canvas"), kit.none("option_bytes"))
            ),
            must(
                kit.call("hook_reference_canvas", use("second_canvas")),
                "second_canvas_borrowed",
                builder.let("gone", builder.call(builder.field(use("second_canvas"), "move"), builder.tuple())),
                kit.call("hook_width", use("second_canvas_borrowed"), kit.number(1, "type_u32")),
            ),
        ],
        "error_outlive_bound": lambda: [
            builder.let(
                "second_canvas", kit.call("hook_create", use("document"), *text("canvas"), kit.none("option_bytes"))
            ),
            builder.let("second_canvas_borrow_cast", kit.call("hook_reference_canvas", use("second_canvas"))),
            builder.let("gone", builder.call(builder.field(use("second_canvas"), "move"), builder.tuple())),
            must(
                use("second_canvas_borrow_cast"),
                "second_canvas_borrowed",
                kit.call("hook_width", use("second_canvas_borrowed"), kit.number(1, "type_u32")),
            ),
        ],
        "error_return": lambda: [builder.let("leaked", builder.call(kit.lower_use("leak_reference"), builder.tuple()))],
    }
    if error_variant == "error_return":
        # the cast's result (unbound) of a canvas the function owns is its body's result: the canvas drops as it
        # returns
        kit.dependency(
            top,
            "leak_reference",
            [],
            [],
            "type_i32",
            builder.let("leak_window", builder.call(kit.lower_field("webidl", "global"), builder.tuple())),
            builder.let("leak_document", kit.call("hook_document", use("leak_window"))),
            builder.let(
                "leak_canvas", kit.call("hook_create", use("leak_document"), *text("canvas"), kit.none("option_bytes"))
            ),
            builder.module_builder.return_to("function", kit.call("hook_reference_canvas", use("leak_canvas"))),
        )
    start = builder.sequence(
        builder.let("window", builder.call(kit.lower_field("webidl", "global"), builder.tuple())),
        builder.let("document", kit.call("hook_document", use("window"))),
        # `Document.body` is nullable: its option is matched (the page has one; none traps).
        builder.match_of(
            kit.call("hook_body", use("document")),
            "body_found",
            None,
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
            builder.entry(
                "some",
                builder.sequence(
                    builder.let("body", builder.call(builder.field(use("body_found"), "move"), builder.tuple())),
                    builder.let(
                        "canvas_element",
                        kit.call("hook_create", use("document"), *text("canvas"), kit.none("option_bytes")),
                    ),
                    kit.call("hook_append", use("body"), use("canvas_element")),
                    *error_statements.get(error_variant, lambda: [])(),
                    # the downcast checked on the wrong interface: a canvas is no input (none, its `data-cast`)
                    builder.match_of(
                        kit.call("hook_as_input", use("canvas_element")),
                        "wrong",
                        None,
                        builder.entry(
                            "some", kit.call("hook_set_attribute", use("body"), *text("data-cast"), *text("some"))
                        ),
                        builder.entry(
                            "none", kit.call("hook_set_attribute", use("body"), *text("data-cast"), *text("none"))
                        ),
                    ),
                    # the borrow cast likewise, its result bound first
                    builder.let("wrong_borrow_cast", kit.call("hook_reference_input", use("canvas_element"))),
                    builder.match_of(
                        use("wrong_borrow_cast"),
                        "wrong_borrowed",
                        None,
                        builder.entry(
                            "some", kit.call("hook_set_attribute", use("body"), *text("data-cref"), *text("some"))
                        ),
                        builder.entry(
                            "none", kit.call("hook_set_attribute", use("body"), *text("data-cref"), *text("none"))
                        ),
                    ),
                    *listeners(),
                ),
            ),
        ),
    )
    top.append(
        builder.call(
            builder.field(builder.use("platform"), "main_function"),
            builder.record(
                builder.entry("module", use("llvm_module")),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", use("start_function_type")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
