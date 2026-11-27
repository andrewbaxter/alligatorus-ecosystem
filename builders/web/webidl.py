"""webidl.atz: WebIDL spec parser, definition table, and the shared `signature` ABI over it.

A signature names the interface of every handle it carries: `idl_parameter.interface` for a handle-kinded parameter and
`idl_signature.return_interface` for a handle-kinded return (the interface definition's name, none for any handle:
unions, mixins, callbacks and strings handed over as handles); `ancestor({table, interface, of})` is the spec's
inheritance (`parent` chain, "" above all), which the wasm side turns into handle upcasts; the `cast` kind is the
checked downcast (any handle to a new handle of the interface, none when its object does not implement it), `cast_ref`
its borrow form (any handle to whether its object implements the interface: the wasm side borrows the same handle as the
interface's). A `callback` hook whose member is an event type (`{interface: "EventListener", member: "pointerdown"}`) is
a listener for that event: its event argument is typed as the event's static interface, the meet
(`host_event_interface`: the nearest common ancestor along `parent`) of every interface webref's event data
(`ed/events`, every spec at `SPEC_COMMIT`) declares for the type, a declaration naming no interface or one outside the
table meeting at `Event`; an event type the data lacks, or one whose declarations meet nowhere, is an error. The JS side
checks the argument (a synthetic `dispatchEvent` of another interface under the type throws a TypeError before reaching
wasm: webidl_js.atz)."""

from .. import target_builder
from ..core import values
from . import source_reads
from ..target_builder import (
    argument,
    accessor,
    and_bool,
    body,
    bool_type,
    count_let,
    count_loop,
    define_interface,
    define_object,
    bool_false,
    function_implementation,
    host_call,
    inner_field,
    int_type,
    lowered_object_type,
    lower_use,
    marker_type,
    construct,
    number,
    or_bool,
    push,
    return_method,
    string_type,
    object_type,
    to_string,
    variant_is,
)

# The member text a callback hook's import name carries (`<callback name>.<callback>`, then the event type of a listener
# for one: `EventListener.<callback>pointerdown`; the signature's member is that type, none for any event): no spec
# member starts so, so the name parses back to the callback kind.
CALLBACK_MEMBER = "<callback>"

# Likewise the member text of a cast hook's import name (`<interface>.<cast>`): the checked downcast of any handle to
# the interface.
CAST_MEMBER = "<cast>"

# And of a borrow cast hook's (`<interface>.<cast_ref>`): whether any handle's object implements the interface (the
# wasm side then borrows the same handle as the interface's).
CAST_REF_MEMBER = "<cast_ref>"


def _option_string_type(builder):
    return builder.call(builder.module_builder.types_option(), string_type(builder))


def _option_int_type(builder):
    return builder.call(builder.module_builder.types_option(), int_type(builder))


def _some_string(builder, option, what):
    """The string of the option `opt`; none is a misuse of a `what` without one (the kinds without a member or an
    interface return before any read)."""
    return builder.match_of(
        option,
        "__string",
        None,
        builder.entry("some", builder.use("__string")),
        builder.entry("none", builder.module_builder.panic(builder.string("webidl: " + what))),
    )


# Imports beside the spec's members, the `intrinsic` kind: name -> (parameter kinds, result kind). `string_length(h)`
# is a string handle's UTF-8 length and `string_copy(h, ptr, len)` writes its UTF-8 bytes; `sequence_length(h)` is a
# sequence handle's length and `sequence_get(h, i)` an owned handle of its element `i`; `sin`, `cos`, `atan2(y, x)`,
# `exp`, `log` and `pow(x, y)` are ECMAScript's `Math` functions
# (ECMAScript `Number(text)`); `handle_duplicate(h)` is a new owned handle of the object `h` names (a holder that must
# outlive the handle it was given keeps one of its own); `handle_count()` is the number of live handles (a leak
# check: it returns to what it was once everything made since is dropped).
# The abi type kinds (`type_kind`, a closed union in webidl.atz): what a parameter, a result or a callback result is at
# the boundary; the scalars by their wasm type, a string, a buffer, a handle (an interface object, a sequence, any
# other JS value).
TYPE_KINDS = [
    "void",
    "bool",
    "i8",
    "u8",
    "i16",
    "u16",
    "i32",
    "u32",
    "i64",
    "u64",
    "f32",
    "f64",
    "str",
    "buf",
    "handle",
]
# The hook kinds (`hook_kind`, a closed union in webidl.atz): what a webidl import does (webidl_llvm.atz's hooks).
HOOK_KINDS_ALL = ["op", "get", "set", "ctor", "const", "callback", "cast", "cast_ref", "global", "intrinsic"]
# The variant constructors webidl.atz exports: `type_kind_<kind>` and `hook_kind_<kind>`, each called with `()`.
KIND_VARIANTS = ["type_kind_" + name for name in TYPE_KINDS] + ["hook_kind_" + name for name in HOOK_KINDS_ALL]


def kind_equal(builder, mine, theirs, names):
    """Whether two kind values of the same union (its variants `names`) are the same variant."""
    return builder.match_of(
        mine, "__kind", None, *[builder.entry(name, variant_is(builder, theirs, name)) for name in names]
    )


def kind_name(builder, kind, names):
    """The variant name of the kind value `kind` (one of the union's variants `names`: `TYPE_KINDS` or
    `HOOK_KINDS_ALL`)."""
    return builder.match_of(
        kind, "__kind", None, *[builder.entry(name, builder.string_constant(name)) for name in names]
    )


def type_kind_type(builder):
    return builder.field(builder.use("type_kind_union"), "type")


def hook_kind_type(builder):
    return builder.field(builder.use("hook_kind_union"), "type")


def lowered_type_kind(builder, name):
    """In a staged body of webidl.atz: the `type_kind` value `name`."""
    return builder.call(builder.lower_use("type_kind_" + name), builder.tuple())


def lowered_hook_kind(builder, name):
    """In a staged body of webidl.atz: the `hook_kind` value `name`."""
    return builder.call(builder.lower_use("hook_kind_" + name), builder.tuple())


def type_kind_slot(builder, name):
    """In a staged body of webidl.atz: the initial `type_kind` value `name` of a record component assigned later (the
    component's type is its initializer's: the whole union, declared here, since a component is not narrowed as a
    binding is)."""
    return builder.module_builder.as_(lowered_type_kind(builder, name), builder.lower(type_kind_type(builder)))


INTRINSICS = {
    "handle_duplicate": (["handle"], "handle"),
    "handle_count": ([], "u32"),
    "string_length": (["handle"], "u32"),
    "string_copy": (["handle", "str"], "void"),
    "sequence_length": (["handle"], "u32"),
    "sequence_get": (["handle", "u32"], "handle"),
    "sin": (["f64"], "f64"),
    "cos": (["f64"], "f64"),
    "atan2": (["f64", "f64"], "f64"),
    "exp": (["f64"], "f64"),
    "log": (["f64"], "f64"),
    "pow": (["f64", "f64"], "f64"),
}

# A callback hook's boundary parameters: the owned callback's `(call, object, destroy)` triple (closure_llvm.atz's
# `callback_of`), three i32s (webidl_llvm.atz types them as the call's function pointer, the object pointer and the
# destroy's function pointer; webidl_js.atz calls the destroy when the callback's handle is released).
CALLBACK_BOUNDARY = ["i32", "i32", "i32"]

SPEC_REPO = "https://github.com/w3c/webref"

SPEC_COMMIT = "8a9e087aee12097e86b036b8560b6b0217f784eb"

SPEC_FILES = [
    "dom.idl",
    "html.idl",
    "cssom.idl",
    "cssom-view.idl",
    "uievents.idl",
    "pointerevents.idl",
    "hr-time.idl",
    "resize-observer.idl",
    "webgl1.idl",
    "webgl2.idl",
]

# The spec's event data (webref's `ed/events`, every file at `SPEC_COMMIT`: `{spec, events: [{type, interface, ...}]}`):
# the interfaces the specs declare for each event type, met into its static type (`idl_table.events`).
SPEC_EVENT_FILES = [
    "audio-session.json",
    "background-fetch.json",
    "background-sync.json",
    "battery-status.json",
    "bluetooth.json",
    "captured-mouse-events.json",
    "capture-handle-identity.json",
    "clipboard-apis.json",
    "compat.json",
    "content-index.json",
    "cookiestore.json",
    "CSP3.json",
    "css-animations-1.json",
    "css-contain-2.json",
    "css-font-loading-3.json",
    "css-nav-1.json",
    "cssom-view-1.json",
    "css-scroll-snap-2.json",
    "css-transitions-1.json",
    "device-posture.json",
    "document-picture-in-picture.json",
    "dom.json",
    "edit-context.json",
    "encrypted-media-2.json",
    "fenced-frame.json",
    "FileAPI.json",
    "fullscreen.json",
    "gamepad.json",
    "generic-sensor.json",
    "geolocation-element.json",
    "hid.json",
    "html.json",
    "idle-detection.json",
    "IndexedDB-3.json",
    "install-element.json",
    "keyboard-map.json",
    "managed-configuration.json",
    "manifest-incubations.json",
    "mediacapture-extensions.json",
    "mediacapture-handle-actions.json",
    "mediacapture-streams.json",
    "mediacapture-surface-control.json",
    "mediaqueries-5.json",
    "media-source-2.json",
    "mediastream-recording.json",
    "netinfo.json",
    "notifications.json",
    "orientation-event.json",
    "page-lifecycle.json",
    "payment-request.json",
    "periodic-background-sync.json",
    "permissions.json",
    "picture-in-picture.json",
    "pointerevents3.json",
    "pointerevents4.json",
    "pointerlock-2.json",
    "portals.json",
    "prerendering-revamped.json",
    "presentation-api.json",
    "prompt-api.json",
    "push-api.json",
    "remote-playback.json",
    "resource-timing.json",
    "savedata.json",
    "scheduling-apis.json",
    "screen-capture.json",
    "screen-orientation.json",
    "screen-wake-lock.json",
    "selection-api.json",
    "serial.json",
    "service-workers.json",
    "speech-api.json",
    "svg-animations.json",
    "touch-events.json",
    "uievents.json",
    "usb.json",
    "virtual-keyboard.json",
    "web-animations-1.json",
    "webaudio-1.0.json",
    "webaudio-1.1.json",
    "web-based-payment-handler.json",
    "webcodecs.json",
    "webgpu.json",
    "webmcp.json",
    "webmidi.json",
    "web-nfc.json",
    "webpackage.json",
    "webrtc-encoded-transform.json",
    "webrtc-ice.json",
    "webrtc-identity.json",
    "webrtc.json",
    "websockets.json",
    "webxr-dom-overlays-1.json",
    "webxr.json",
    "webxrlayers-1.json",
    "webxr-lighting-estimation-1.json",
    "window-controls-overlay.json",
    "window-management.json",
    "writing-assistance-apis.json",
    "xhr.json",
]


def _function_definition(builder, out, name, argument_type, return_type):
    return target_builder.function_definition(builder, out, "webidl", name, argument_type, return_type)


def _function_implementation_void(builder, out, name, body_expression):
    signature = builder.function_signatures.pop(name)
    out.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            signature[0],
            builder.option_type_none(),
            signature[2],
            builder.stage(body_expression),
        )
    )


def _token_stream_type(builder):
    return object_type(builder, "token_stream")


def _cursor_type(builder):
    return object_type(builder, "cursor")


def _token_stream_cursor_type(builder):
    return builder.record(
        builder.entry("token_stream", _token_stream_type(builder)), builder.entry("cursor", _cursor_type(builder))
    )


def _token_stream_cursor_arguments(builder, *extra):
    return builder.record(
        builder.entry("token_stream", argument(builder, "token_stream")),
        builder.entry("cursor", argument(builder, "cursor")),
        *extra,
    )


def _peek(builder):
    return host_call(builder, "host_peek", _token_stream_cursor_arguments(builder))


def _next(builder):
    return host_call(builder, "host_next", _token_stream_cursor_arguments(builder))


def _next_text(builder):
    return builder.call_method(_next(builder), "text", builder.tuple())


def _accept(builder, text):
    return host_call(
        builder, "host_accept", _token_stream_cursor_arguments(builder, builder.entry("text", builder.string(text)))
    )


def _expect(builder, text):
    return host_call(
        builder, "host_expect", _token_stream_cursor_arguments(builder, builder.entry("text", builder.string(text)))
    )


def _skip_balanced(builder, close):
    return host_call(
        builder,
        "host_skip_balanced",
        _token_stream_cursor_arguments(builder, builder.entry("close", builder.string(close))),
    )


def _parse_type(builder):
    return host_call(builder, "host_type", _token_stream_cursor_arguments(builder))


def _byte_is(builder, value, character):
    return builder.equal(value, number(builder, ord(character)))


def _signature_leave(builder):
    """In `host_signature`'s checks (`_signature_checks`): leaves them; the signature of `state` is the result."""
    return builder.module_builder.return_to("__signature", builder.tuple())


def _signature_checks(builder, *checks):
    """`host_signature`'s checks, in the block each leaves (`_signature_leave`) before the signature is made once."""
    return builder.module_builder.labeled("__signature", builder.sequence(*checks, _signature_leave(builder)))


def _signature_of(builder):
    return construct(
        builder,
        "idl_signature",
        builder.entry("ok", builder.field(builder.use("state"), "ok")),
        builder.entry("error", builder.field(builder.use("state"), "error")),
        builder.entry("interface", builder.field(builder.use("state"), "interface")),
        builder.entry("member", builder.field(builder.use("state"), "member")),
        builder.entry("base", builder.field(builder.use("state"), "base")),
        builder.entry("kind", argument(builder, "kind")),
        builder.entry("self", builder.field(builder.use("state"), "self")),
        builder.entry("args", builder.use("args")),
        builder.entry("return_out", builder.field(builder.use("state"), "return_out")),
        builder.entry("return_kind", builder.field(builder.use("state"), "return_kind")),
        builder.entry("return_interface", builder.field(builder.use("state"), "return_interface")),
        builder.entry("callback_arguments", builder.use("callback_arguments")),
        builder.entry("callback_return", builder.field(builder.use("state"), "callback_return")),
    )


def _intrinsic_signatures(builder):
    """In `host_signature`, kind `intrinsic`: the signature of the intrinsic `member` (`INTRINSICS`), handles of any
    interface."""
    out = []
    for name, (parameters, result) in INTRINSICS.items():
        pushes = []
        for kind in parameters:
            pushes.append(
                push(
                    builder,
                    builder.use("args"),
                    construct(
                        builder,
                        "idl_parameter",
                        builder.entry("optional", builder.boolean(False)),
                        builder.entry("nullable", builder.boolean(False)),
                        builder.entry("kind", lowered_type_kind(builder, kind)),
                        builder.entry("interface", builder.option_none(string_type(builder))),
                    ),
                )
            )
        out.append(
            builder.if_only(
                builder.equal(builder.use("member_name"), builder.string(name)),
                builder.sequence(
                    *pushes,
                    builder.module_builder.set(
                        builder.field(builder.use("state"), "return_kind"), lowered_type_kind(builder, result)
                    ),
                    _signature_leave(builder),
                ),
            )
        )
    out.append(
        _signature_error(builder, builder.concatenate(builder.string("no intrinsic "), builder.use("member_name")))
    )
    return out


def _signature_error(builder, message):
    return builder.sequence(
        builder.module_builder.set(builder.field(builder.use("state"), "ok"), builder.boolean(False)),
        builder.module_builder.set(builder.field(builder.use("state"), "error"), message),
        _signature_leave(builder),
    )


def _signature_call(builder, interface, member, kind):
    return host_call(
        builder,
        "host_signature",
        builder.record(
            builder.entry("table", argument(builder, "table")),
            builder.entry("interface", interface),
            builder.entry("member", member),
            builder.entry("kind", lowered_hook_kind(builder, kind)),
        ),
    )


def _in_range(builder, value, low, high):
    return and_bool(
        builder,
        builder.module_builder.operator_ge(value, number(builder, ord(low))),
        builder.module_builder.operator_le(value, number(builder, ord(high))),
    )


def _utf8(builder, bytes_):
    return builder.match_of(
        builder.call(builder.eval_builtin("str_from_utf8"), bytes_),
        "__string",
        None,
        builder.entry("some", builder.use("__string")),
        builder.entry("none", builder.module_builder.panic(builder.string("webidl: spec text is not valid UTF-8"))),
    )


def _event_interface_body(builder):
    """`host_event_interface({table, event})`: the static interface of the event type `event` (a key of `table.events`,
    the spec's event data: the interfaces every spec declares for it, "" for a declaration naming none), the nearest
    interface every declared one is or inherits from (the meet along `parent`); "" when they meet nowhere. Every event
    is an `Event`: a declaration naming no interface, or one the table lacks, is only known to be one (it meets at
    `Event`)."""

    def cell():
        return builder.field(builder.use("common"), "value")

    def definitions():
        return builder.call_method(argument(builder, "table"), "definitions", builder.tuple())

    return body(
        builder,
        builder.let(
            "common",
            builder.record(
                builder.entry("value", builder.list_new(string_type(builder))),
                builder.entry("first", target_builder.bool_true(builder)),
            ),
        ),
        builder.foreach(
            builder.call_method(
                builder.call_method(argument(builder, "table"), "events", builder.tuple()),
                "get",
                argument(builder, "event"),
            ),
            "declared_interface",
            builder.sequence(
                # the declared interface and the ones it inherits from, nearest first
                builder.let("chain", builder.list_new(string_type(builder))),
                builder.let("current", builder.record(builder.entry("value", builder.use("declared_interface")))),
                builder.if_else(
                    builder.call_method(definitions(), "has", builder.use("declared_interface")),
                    builder.module_builder.labeled(
                        "walk",
                        builder.module_builder.loop(
                            builder.sequence(
                                push(builder, builder.use("chain"), builder.field(builder.use("current"), "value")),
                                builder.let(
                                    "parent",
                                    builder.call_method(
                                        builder.call_method(
                                            definitions(), "get", builder.field(builder.use("current"), "value")
                                        ),
                                        "parent",
                                        builder.tuple(),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(builder.call_method(definitions(), "has", builder.use("parent"))),
                                    builder.module_builder.return_label("walk"),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("current"), "value"), builder.use("parent")
                                ),
                            )
                        ),
                    ),
                    push(builder, builder.use("chain"), builder.string("Event")),
                ),
                builder.if_else(
                    builder.field(builder.use("common"), "first"),
                    builder.sequence(
                        builder.module_builder.set(cell(), builder.use("chain")),
                        builder.module_builder.set(builder.field(builder.use("common"), "first"), bool_false(builder)),
                    ),
                    builder.sequence(
                        builder.let("kept", builder.list_new(string_type(builder))),
                        builder.foreach(
                            cell(),
                            "common_interface",
                            builder.sequence(
                                builder.let("included", builder.record(builder.entry("value", bool_false(builder)))),
                                builder.foreach(
                                    builder.use("chain"),
                                    "chain_interface",
                                    builder.if_only(
                                        builder.equal(builder.use("chain_interface"), builder.use("common_interface")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("included"), "value"),
                                            target_builder.bool_true(builder),
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.field(builder.use("included"), "value"),
                                    push(builder, builder.use("kept"), builder.use("common_interface")),
                                ),
                            ),
                        ),
                        builder.module_builder.set(cell(), builder.use("kept")),
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(builder.field(cell(), "len"), number(builder, 0)),
            return_method(builder, builder.call_method(cell(), "get", builder.int_of(0))),
        ),
        builder.return_(builder.string_constant("")),
    )


def _event_reads(builder):
    """The bytes of every file of the spec's event data (`SPEC_EVENT_FILES`), in order: `host_events`'s argument."""
    byte_list = builder.list_type(builder.module_builder.types_byte())
    reads = [source_reads.read(builder, "spec", builder.string("ed/events/" + file)) for file in SPEC_EVENT_FILES]
    return builder.list_new(byte_list, *reads)


def _events_body(builder):
    """`host_events(files)`: every event type of the spec's event data (`files`, each file's bytes, parsed with
    json_dynamic.atz's parser) -> the interface of each of its declarations, in file order ("" for one naming
    none). A compiled function, like `host_parse`: evaluated at the module's level the walk was most of the module's
    compile. The walk: depth 1 a file's document, 2 its `events` array, 3 an event (its `type` and `interface`
    strings)."""

    def state(field):
        return builder.field(builder.use("event_state"), field)

    def depth_is(depth):
        return builder.equal(state("depth"), builder.int_of(depth))

    def decrement(field):
        return builder.module_builder.set(
            state(field), builder.module_builder.operator_sub(state(field), builder.int_of(1))
        )

    commit = builder.if_only(
        and_bool(builder, depth_is(3), builder.equal(state("section"), builder.string("events"))),
        builder.sequence(
            builder.if_only(
                builder.equal(state("type"), builder.string("")),
                builder.module_builder.panic(builder.string("webidl: an event of the spec's event data has no type")),
            ),
            builder.let(
                "interfaces",
                builder.if_else(
                    builder.call_method(builder.use("declarations"), "has", state("type")),
                    builder.call_method(builder.use("declarations"), "get", state("type")),
                    builder.list_new(string_type(builder)),
                ),
            ),
            push(builder, builder.use("interfaces"), state("interface")),
            builder.call_method(
                builder.use("declarations"), "put", builder.tuple(state("type"), builder.use("interfaces"))
            ),
        ),
    )

    def json_dynamic_constructor(object_name):
        return builder.lower(builder.field(builder.use("json_dynamic"), object_name, "new"))

    return body(
        builder,
        builder.let("declarations", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
        builder.foreach(
            builder.use("arg"),
            "event_file",
            builder.sequence(
                builder.let(
                    "event_parser",
                    builder.call(
                        json_dynamic_constructor("parser"),
                        builder.call(
                            json_dynamic_constructor("reader"),
                            builder.record(
                                builder.entry(
                                    "bytes", target_builder.unsigned_bytes(builder, builder.use("event_file"))
                                ),
                                builder.entry("position", builder.int_of(0)),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "event_state",
                    builder.record(
                        builder.entry("depth", builder.int_of(0)),
                        builder.entry("section", builder.string_constant("")),
                        builder.entry("event_key", builder.string_constant("")),
                        builder.entry("type", builder.string_constant("")),
                        builder.entry("interface", builder.string_constant("")),
                    ),
                ),
                builder.module_builder.labeled(
                    "event_document",
                    builder.module_builder.loop(
                        builder.match_of(
                            builder.call_method(builder.use("event_parser"), "next", builder.tuple()),
                            "event",
                            builder.sequence(),
                            builder.entry("end", builder.module_builder.return_label("event_document")),
                            builder.entry(
                                "error",
                                builder.module_builder.panic(
                                    builder.string("webidl: a file of the spec's event data is not json")
                                ),
                            ),
                            builder.entry(
                                "object_begin",
                                builder.sequence(
                                    builder.increment(state("depth")),
                                    builder.if_only(
                                        depth_is(3),
                                        builder.sequence(
                                            builder.module_builder.set(state("type"), builder.string_constant("")),
                                            builder.module_builder.set(state("interface"), builder.string_constant("")),
                                        ),
                                    ),
                                ),
                            ),
                            builder.entry("object_end", builder.sequence(commit, decrement("depth"))),
                            builder.entry("array_begin", builder.increment(state("depth"))),
                            builder.entry("array_end", decrement("depth")),
                            builder.entry(
                                "key",
                                builder.sequence(
                                    builder.let(
                                        "key", target_builder.unsigned_string(builder, builder.use("event"), "webidl")
                                    ),
                                    builder.if_only(
                                        depth_is(1), builder.module_builder.set(state("section"), builder.use("key"))
                                    ),
                                    builder.if_only(
                                        depth_is(3), builder.module_builder.set(state("event_key"), builder.use("key"))
                                    ),
                                ),
                            ),
                            builder.entry(
                                "string",
                                builder.if_only(
                                    depth_is(3),
                                    builder.sequence(
                                        builder.let(
                                            "string_value",
                                            target_builder.unsigned_string(builder, builder.use("event"), "webidl"),
                                        ),
                                        builder.if_only(
                                            builder.equal(state("event_key"), builder.string("type")),
                                            builder.module_builder.set(state("type"), builder.use("string_value")),
                                        ),
                                        builder.if_only(
                                            builder.equal(state("event_key"), builder.string("interface")),
                                            builder.module_builder.set(state("interface"), builder.use("string_value")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        ),
        builder.return_(builder.use("declarations")),
    )


def _idl_type(builder, name, nullable, arguments):
    return construct(
        builder,
        "idl_type",
        builder.entry("name", name),
        builder.entry("nullable", nullable),
        builder.entry("args", arguments),
    )


def _idl_member(builder, kind, name, type_, arguments, readonly, static_, special):
    return _idl_member_value(
        builder, kind, name, type_, arguments, readonly, static_, special, builder.string_constant("")
    )


def _idl_member_value(builder, kind, name, type_, arguments, readonly, static_, special, value):
    return construct(
        builder,
        "idl_member",
        builder.entry("kind", kind),
        builder.entry("name", name),
        builder.entry("type", type_),
        builder.entry("args", arguments),
        builder.entry("readonly", readonly),
        builder.entry("static_", static_),
        builder.entry("special", special),
        builder.entry("value", value),
    )


def _idl_found(builder, found, interface, member, count):
    return construct(
        builder,
        "idl_found",
        builder.entry("found", found),
        builder.entry("interface", interface),
        builder.entry("member", member),
        builder.entry("count", count),
    )


def _no_member(builder):
    return _idl_member(
        builder,
        builder.string_constant(""),
        builder.string_constant(""),
        _no_type(builder),
        builder.list_new(lowered_object_type(builder, "idl_argument")),
        builder.boolean(False),
        builder.boolean(False),
        builder.string_constant(""),
    )


BUFFER_NAMES = [
    "BufferSource",
    "AllowSharedBufferSource",
    "ArrayBuffer",
    "ArrayBufferView",
    "Int8Array",
    "Uint8Array",
    "Uint8ClampedArray",
    "Int16Array",
    "Uint16Array",
    "Int32Array",
    "Uint32Array",
    "Float32Array",
    "Float64Array",
    "DataView",
]


def _no_type(builder):
    return _idl_type(
        builder,
        builder.string_constant("undefined"),
        builder.boolean(False),
        builder.list_new(lowered_object_type(builder, "idl_type")),
    )


def _idl_definition(builder, kind, name, parent, partial, members, type_):
    return construct(
        builder,
        "idl_definition",
        builder.entry("kind", kind),
        builder.entry("name", name),
        builder.entry("parent", parent),
        builder.entry("partial", partial),
        builder.entry("members", members),
        builder.entry("strings", builder.list_new(string_type(builder))),
        builder.entry("type", type_),
    )


def _push_definition(builder, definition):
    return push(builder, argument(builder, "out"), definition)


# The module's layers as modules (`module(builder, part)`): "types" the type objects and hooks; "host" the
# host-facing level over them (importing the types module as `type_stage`); the module itself imports the host module
# as `stage` and builds the exported surface.
TYPES_FILE = "webidl_types.atz"
HOST_FILE = "webidl_host.atz"


def module(builder, part="webidl"):
    """The webidl module (`part` "webidl"), or its layer module `part` ("types": `TYPES_FILE`, "host": `HOST_FILE`)."""
    out = []
    out.append(builder.let("definer", builder.define()))
    for union_name, names in [("type_kind", TYPE_KINDS), ("hook_kind", HOOK_KINDS_ALL)]:
        out.append(builder.let(union_name + "_union", builder.call_method_no_argument(builder.use("definer"), "union")))
        for name in names:
            out.append(
                builder.let(
                    union_name + "_" + name,
                    builder.call_method(
                        builder.use(union_name + "_union"),
                        "variant",
                        builder.record(
                            builder.entry("tag", builder.string(name)), builder.entry("type_ref", builder.tuple())
                        ),
                    ),
                )
            )
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("json_dynamic", builder.import_local("json_dynamic", "json_dynamic.atz")))
    out.append(builder.option_type_let())
    define_object(
        builder,
        out,
        "token",
        "webidl token",
        builder.record(builder.entry("kind", string_type(builder)), builder.entry("text", string_type(builder))),
    )
    accessor(builder, out, "token", "kind", string_type(builder))
    accessor(builder, out, "token", "text", string_type(builder))
    define_object(
        builder,
        out,
        "token_stream",
        "webidl token stream",
        builder.record(
            builder.entry("tokens", builder.map_type(string_type(builder), object_type(builder, "token"))),
            builder.entry("count", int_type(builder)),
        ),
    )
    accessor(
        builder, out, "token_stream", "tokens", builder.map_type(string_type(builder), object_type(builder, "token"))
    )
    accessor(builder, out, "token_stream", "count", int_type(builder))
    define_object(builder, out, "cursor", "webidl cursor", builder.record(builder.entry("index", int_type(builder))))
    accessor(builder, out, "cursor", "index", int_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("cursor"),
            "advance",
            builder.tuple(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.increment(inner_field(builder, "index"))),
        )
    )
    define_object(
        builder,
        out,
        "idl_type",
        "webidl type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("nullable", bool_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "idl_type"))),
        ),
    )
    accessor(builder, out, "idl_type", "name", string_type(builder))
    accessor(builder, out, "idl_type", "nullable", bool_type(builder))
    accessor(builder, out, "idl_type", "args", builder.list_type(object_type(builder, "idl_type")))
    define_object(
        builder,
        out,
        "idl_argument",
        "webidl argument",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("type", object_type(builder, "idl_type")),
            builder.entry("optional", bool_type(builder)),
            builder.entry("variadic", bool_type(builder)),
        ),
    )
    accessor(builder, out, "idl_argument", "name", string_type(builder))
    accessor(builder, out, "idl_argument", "type", object_type(builder, "idl_type"))
    accessor(builder, out, "idl_argument", "optional", bool_type(builder))
    accessor(builder, out, "idl_argument", "variadic", bool_type(builder))
    define_object(
        builder,
        out,
        "idl_member",
        "webidl member",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", object_type(builder, "idl_type")),
            builder.entry("args", builder.list_type(object_type(builder, "idl_argument"))),
            builder.entry("readonly", bool_type(builder)),
            builder.entry("static_", bool_type(builder)),
            builder.entry("special", string_type(builder)),
            builder.entry("value", string_type(builder)),
        ),
    )
    accessor(builder, out, "idl_member", "value", string_type(builder))
    accessor(builder, out, "idl_member", "kind", string_type(builder))
    accessor(builder, out, "idl_member", "name", string_type(builder))
    accessor(builder, out, "idl_member", "type", object_type(builder, "idl_type"))
    accessor(builder, out, "idl_member", "args", builder.list_type(object_type(builder, "idl_argument")))
    accessor(builder, out, "idl_member", "readonly", bool_type(builder))
    accessor(builder, out, "idl_member", "static_", bool_type(builder))
    accessor(builder, out, "idl_member", "special", string_type(builder))
    define_object(
        builder,
        out,
        "idl_definition",
        "webidl definition",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("parent", string_type(builder)),
            builder.entry("partial", bool_type(builder)),
            builder.entry("members", builder.list_type(object_type(builder, "idl_member"))),
            builder.entry("strings", builder.list_type(string_type(builder))),
            builder.entry("type", object_type(builder, "idl_type")),
        ),
    )
    accessor(builder, out, "idl_definition", "kind", string_type(builder))
    accessor(builder, out, "idl_definition", "name", string_type(builder))
    accessor(builder, out, "idl_definition", "parent", string_type(builder))
    accessor(builder, out, "idl_definition", "partial", bool_type(builder))
    accessor(builder, out, "idl_definition", "members", builder.list_type(object_type(builder, "idl_member")))
    accessor(builder, out, "idl_definition", "strings", builder.list_type(string_type(builder)))
    accessor(builder, out, "idl_definition", "type", object_type(builder, "idl_type"))
    define_object(
        builder,
        out,
        "idl_table",
        "webidl definition table",
        builder.record(
            builder.entry(
                "definitions", builder.map_type(string_type(builder), object_type(builder, "idl_definition"))
            ),
            builder.entry("typedefs", builder.map_type(string_type(builder), object_type(builder, "idl_type"))),
            builder.entry("events", builder.map_type(string_type(builder), builder.list_type(string_type(builder)))),
        ),
    )
    accessor(
        builder,
        out,
        "idl_table",
        "definitions",
        builder.map_type(string_type(builder), object_type(builder, "idl_definition")),
    )
    accessor(
        builder, out, "idl_table", "typedefs", builder.map_type(string_type(builder), object_type(builder, "idl_type"))
    )
    accessor(
        builder,
        out,
        "idl_table",
        "events",
        builder.map_type(string_type(builder), builder.list_type(string_type(builder))),
    )
    define_object(
        builder,
        out,
        "idl_found",
        "webidl member lookup",
        builder.record(
            builder.entry("found", bool_type(builder)),
            builder.entry("interface", string_type(builder)),
            builder.entry("member", object_type(builder, "idl_member")),
            builder.entry("count", int_type(builder)),
        ),
    )
    accessor(builder, out, "idl_found", "found", bool_type(builder))
    accessor(builder, out, "idl_found", "interface", string_type(builder))
    accessor(builder, out, "idl_found", "member", object_type(builder, "idl_member"))
    accessor(builder, out, "idl_found", "count", int_type(builder))
    define_object(
        builder,
        out,
        "idl_parameter",
        "webidl abi parameter",
        builder.record(
            builder.entry("optional", bool_type(builder)),
            builder.entry("nullable", bool_type(builder)),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("interface", _option_string_type(builder)),
        ),
    )
    accessor(builder, out, "idl_parameter", "optional", bool_type(builder))
    accessor(builder, out, "idl_parameter", "nullable", bool_type(builder))
    accessor(builder, out, "idl_parameter", "kind", type_kind_type(builder))
    accessor(builder, out, "idl_parameter", "interface", _option_string_type(builder))
    define_object(
        builder,
        out,
        "idl_signature",
        "webidl abi signature",
        builder.record(
            builder.entry("ok", bool_type(builder)),
            builder.entry("error", string_type(builder)),
            builder.entry("interface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("base", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
            builder.entry("self", bool_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "idl_parameter"))),
            builder.entry("return_out", bool_type(builder)),
            builder.entry("return_kind", type_kind_type(builder)),
            builder.entry("return_interface", _option_string_type(builder)),
            builder.entry("callback_arguments", builder.list_type(object_type(builder, "idl_parameter"))),
            builder.entry("callback_return", type_kind_type(builder)),
        ),
    )
    for field in ["ok", "self", "return_out"]:
        accessor(builder, out, "idl_signature", field, bool_type(builder))
    for field in ["error", "interface"]:
        accessor(builder, out, "idl_signature", field, string_type(builder))
    accessor(builder, out, "idl_signature", "kind", hook_kind_type(builder))
    for field in ["return_kind", "callback_return"]:
        accessor(builder, out, "idl_signature", field, type_kind_type(builder))
    for field in ["member", "base", "return_interface"]:
        accessor(builder, out, "idl_signature", field, _option_string_type(builder))
    accessor(builder, out, "idl_signature", "args", builder.list_type(object_type(builder, "idl_parameter")))
    accessor(
        builder, out, "idl_signature", "callback_arguments", builder.list_type(object_type(builder, "idl_parameter"))
    )
    for object_name in [
        "token",
        "token_stream",
        "cursor",
        "idl_type",
        "idl_argument",
        "idl_member",
        "idl_definition",
        "idl_table",
        "idl_found",
        "idl_parameter",
        "idl_signature",
    ]:
        define_interface(builder, out, object_name + "_interface")
        marker_type(
            builder,
            out,
            object_name,
            object_name,
            object_name + "_interface",
            builder.aspect_dispatch(lower_use(builder, object_name + "_interface_id")),
        )
        out.append(
            builder.implement_interface(builder.use(object_name), object_type(builder, object_name + "_interface"))
        )

    _function_definition(builder, out, "host_tokenize", string_type(builder), _token_stream_type(builder))
    _function_definition(builder, out, "host_peek", _token_stream_cursor_type(builder), string_type(builder))
    _function_definition(builder, out, "host_next", _token_stream_cursor_type(builder), object_type(builder, "token"))
    _function_definition(
        builder,
        out,
        "host_accept",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_expect",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "host_skip_balanced",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("close", string_type(builder)),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder, out, "host_skip_extended_attributes", _token_stream_cursor_type(builder), builder.tuple()
    )
    _function_definition(builder, out, "host_skip_to_semicolon", _token_stream_cursor_type(builder), builder.tuple())
    _function_definition(builder, out, "host_skip_default", _token_stream_cursor_type(builder), builder.tuple())
    _function_definition(
        builder, out, "host_type", _token_stream_cursor_type(builder), object_type(builder, "idl_type")
    )
    _function_definition(
        builder,
        out,
        "host_type_arguments",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_type"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "host_union_rest",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_type"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "host_arguments",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_argument"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder, out, "host_member", _token_stream_cursor_type(builder), object_type(builder, "idl_member")
    )
    _function_definition(
        builder,
        out,
        "host_members",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_member"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "host_enum_values",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(string_type(builder))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "host_definition",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_definition"))),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_definitions",
        builder.record(
            builder.entry("token_stream", _token_stream_type(builder)),
            builder.entry("cursor", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idl_definition"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder, out, "host_parse", string_type(builder), builder.list_type(object_type(builder, "idl_definition"))
    )
    _function_definition(
        builder,
        out,
        "host_events",
        builder.list_type(builder.list_type(builder.module_builder.types_byte())),
        builder.map_type(string_type(builder), builder.list_type(string_type(builder))),
    )
    _function_definition(
        builder,
        out,
        "host_table",
        builder.record(
            builder.entry("definitions", builder.list_type(object_type(builder, "idl_definition"))),
            builder.entry("events", builder.map_type(string_type(builder), builder.list_type(string_type(builder)))),
        ),
        object_type(builder, "idl_table"),
    )
    _function_definition(
        builder,
        out,
        "host_has",
        builder.record(
            builder.entry(
                "definitions", builder.map_type(string_type(builder), object_type(builder, "idl_definition"))
            ),
            builder.entry("name", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_has_typedef",
        builder.record(
            builder.entry("typedefs", builder.map_type(string_type(builder), object_type(builder, "idl_type"))),
            builder.entry("name", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_resolve",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("type", object_type(builder, "idl_type")),
        ),
        object_type(builder, "idl_type"),
    )
    _function_definition(
        builder,
        out,
        "host_kind",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("type", object_type(builder, "idl_type")),
        ),
        type_kind_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_parameter",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("type", object_type(builder, "idl_type")),
            builder.entry("optional", bool_type(builder)),
        ),
        object_type(builder, "idl_parameter"),
    )
    _function_definition(
        builder,
        out,
        "host_signature",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("interface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
        ),
        object_type(builder, "idl_signature"),
    )
    _function_definition(
        builder,
        out,
        "host_signature_name",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")), builder.entry("name", string_type(builder))
        ),
        object_type(builder, "idl_signature"),
    )
    _function_definition(
        builder,
        out,
        "host_handle_interface",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("name", string_type(builder)),
        ),
        _option_string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_ancestor",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("interface", string_type(builder)),
            builder.entry("of", _option_string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_event_interface",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")), builder.entry("event", string_type(builder))
        ),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_ancestors",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")), builder.entry("interface", string_type(builder))
        ),
        builder.list_type(string_type(builder)),
    )
    _function_definition(
        builder,
        out,
        "host_abi_return",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("type", object_type(builder, "idl_type")),
        ),
        builder.record(
            builder.entry("out", bool_type(builder)),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("interface", _option_string_type(builder)),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_find",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("interface", string_type(builder)),
            builder.entry("member", string_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("index", _option_int_type(builder)),
        ),
        object_type(builder, "idl_found"),
    )
    _function_definition(
        builder,
        out,
        "host_mangle",
        builder.record(
            builder.entry("interface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
        ),
        string_type(builder),
    )
    _function_definition(builder, out, "host_number", string_type(builder), builder.types_double())
    _function_definition(
        builder,
        out,
        "host_const_value",
        builder.record(
            builder.entry("table", object_type(builder, "idl_table")),
            builder.entry("interface", string_type(builder)),
            builder.entry("member", string_type(builder)),
        ),
        builder.types_double(),
    )
    _function_definition(
        builder,
        out,
        "host_split_overload",
        string_type(builder),
        builder.record(builder.entry("base", string_type(builder)), builder.entry("index", _option_int_type(builder))),
    )

    emit = builder.sequence(
        builder.if_only(
            builder.module_builder.operator_gt(builder.field(builder.use("state"), "length"), number(builder, 0)),
            builder.sequence(
                builder.call_method(
                    builder.use("tokens"),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use("state"), "count")),
                        construct(
                            builder,
                            "token",
                            builder.entry("kind", builder.string_constant("id")),
                            builder.entry("text", _utf8(builder, builder.field(builder.use("state"), "bytes"))),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("state"), "count")),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "bytes"), builder.list_new(builder.module_builder.types_byte())
                ),
                builder.module_builder.set(builder.field(builder.use("state"), "length"), builder.int_of(0)),
            ),
        )
    )
    push_byte = builder.sequence(
        push(builder, builder.field(builder.use("state"), "bytes"), builder.use("byte")),
        builder.increment(builder.field(builder.use("state"), "length")),
    )
    emit_symbol = builder.sequence(
        builder.call_method(
            builder.use("tokens"),
            "put",
            builder.tuple(
                to_string(builder, builder.field(builder.use("state"), "count")),
                construct(
                    builder,
                    "token",
                    builder.entry("kind", builder.string_constant("symbol")),
                    builder.entry(
                        "text",
                        _utf8(builder, builder.list_new(builder.module_builder.types_byte(), builder.use("byte"))),
                    ),
                ),
            ),
        ),
        builder.increment(builder.field(builder.use("state"), "count")),
    )
    emit_string = builder.sequence(
        builder.call_method(
            builder.use("tokens"),
            "put",
            builder.tuple(
                to_string(builder, builder.field(builder.use("state"), "count")),
                construct(
                    builder,
                    "token",
                    builder.entry("kind", builder.string_constant("string")),
                    builder.entry("text", _utf8(builder, builder.field(builder.use("state"), "bytes"))),
                ),
            ),
        ),
        builder.increment(builder.field(builder.use("state"), "count")),
        builder.module_builder.set(
            builder.field(builder.use("state"), "bytes"), builder.list_new(builder.module_builder.types_byte())
        ),
        builder.module_builder.set(builder.field(builder.use("state"), "length"), builder.int_of(0)),
    )
    is_word_char = or_bool(
        builder,
        _in_range(builder, builder.use("byte_value"), "a", "z"),
        or_bool(
            builder,
            _in_range(builder, builder.use("byte_value"), "A", "Z"),
            or_bool(
                builder,
                _in_range(builder, builder.use("byte_value"), "0", "9"),
                or_bool(
                    builder,
                    _byte_is(builder, builder.use("byte_value"), "_"),
                    _byte_is(builder, builder.use("byte_value"), "-"),
                ),
            ),
        ),
    )
    numeric_word = and_bool(
        builder,
        builder.module_builder.operator_gt(builder.field(builder.use("state"), "length"), number(builder, 0)),
        or_bool(
            builder,
            _in_range(builder, builder.field(builder.use("state"), "first"), "0", "9"),
            _byte_is(builder, builder.field(builder.use("state"), "first"), "-"),
        ),
    )
    is_space = or_bool(
        builder,
        _byte_is(builder, builder.use("byte_value"), " "),
        or_bool(
            builder,
            _byte_is(builder, builder.use("byte_value"), "\n"),
            or_bool(
                builder,
                _byte_is(builder, builder.use("byte_value"), "\t"),
                _byte_is(builder, builder.use("byte_value"), "\r"),
            ),
        ),
    )
    plain = builder.if_else(
        _byte_is(builder, builder.use("byte_value"), "/"),
        builder.sequence(
            emit, builder.module_builder.set(builder.field(builder.use("state"), "mode"), builder.int_of(1))
        ),
        builder.if_else(
            _byte_is(builder, builder.use("byte_value"), '"'),
            builder.sequence(
                emit, builder.module_builder.set(builder.field(builder.use("state"), "mode"), builder.int_of(4))
            ),
            builder.if_else(
                is_word_char,
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("state"), "length"), number(builder, 0)),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "first"), builder.use("byte_value")
                        ),
                    ),
                    push_byte,
                ),
                builder.if_else(
                    and_bool(builder, _byte_is(builder, builder.use("byte_value"), "."), numeric_word),
                    push_byte,
                    builder.if_else(is_space, emit, builder.sequence(emit, emit_symbol)),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_tokenize",
        body(
            builder,
            builder.let("tokens", builder.map_new(string_type(builder), lowered_object_type(builder, "token"))),
            builder.let(
                "state",
                builder.record(
                    builder.entry("mode", builder.int_of(0)),
                    builder.entry("bytes", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("length", builder.int_of(0)),
                    builder.entry("first", builder.int_of(0)),
                    builder.entry("count", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let("byte_value", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.let("mode", builder.field(builder.use("state"), "mode")),
                    builder.if_else(
                        builder.equal(builder.use("mode"), number(builder, 1)),
                        builder.if_else(
                            _byte_is(builder, builder.use("byte_value"), "/"),
                            builder.module_builder.set(builder.field(builder.use("state"), "mode"), builder.int_of(2)),
                            builder.if_else(
                                _byte_is(builder, builder.use("byte_value"), "*"),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "mode"), builder.int_of(3)
                                ),
                                builder.module_builder.panic(builder.string("webidl: stray '/'")),
                            ),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("mode"), number(builder, 2)),
                            builder.if_only(
                                _byte_is(builder, builder.use("byte_value"), "\n"),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "mode"), builder.int_of(0)
                                ),
                            ),
                            builder.if_else(
                                builder.equal(builder.use("mode"), number(builder, 3)),
                                builder.if_only(
                                    _byte_is(builder, builder.use("byte_value"), "*"),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "mode"), builder.int_of(5)
                                    ),
                                ),
                                builder.if_else(
                                    builder.equal(builder.use("mode"), number(builder, 5)),
                                    builder.if_else(
                                        _byte_is(builder, builder.use("byte_value"), "/"),
                                        builder.module_builder.set(
                                            builder.field(builder.use("state"), "mode"), builder.int_of(0)
                                        ),
                                        builder.if_only(
                                            builder.not_(_byte_is(builder, builder.use("byte_value"), "*")),
                                            builder.module_builder.set(
                                                builder.field(builder.use("state"), "mode"), builder.int_of(3)
                                            ),
                                        ),
                                    ),
                                    builder.if_else(
                                        builder.equal(builder.use("mode"), number(builder, 4)),
                                        builder.if_else(
                                            _byte_is(builder, builder.use("byte_value"), '"'),
                                            builder.sequence(
                                                emit_string,
                                                builder.module_builder.set(
                                                    builder.field(builder.use("state"), "mode"),
                                                    builder.int_of(0),
                                                ),
                                            ),
                                            push_byte,
                                        ),
                                        plain,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            emit,
            builder.return_(
                construct(
                    builder,
                    "token_stream",
                    builder.entry("tokens", builder.use("tokens")),
                    builder.entry("count", builder.field(builder.use("state"), "count")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_peek",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.call_method(argument(builder, "cursor"), "index", builder.tuple()),
                    builder.call_method(argument(builder, "token_stream"), "count", builder.tuple()),
                ),
                return_method(builder, builder.string_constant("")),
            ),
            builder.return_(
                builder.call_method(
                    builder.call_method(
                        builder.call_method(argument(builder, "token_stream"), "tokens", builder.tuple()),
                        "get",
                        to_string(builder, builder.call_method(argument(builder, "cursor"), "index", builder.tuple())),
                    ),
                    "text",
                    builder.tuple(),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_next",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.call_method(argument(builder, "cursor"), "index", builder.tuple()),
                    builder.call_method(argument(builder, "token_stream"), "count", builder.tuple()),
                ),
                builder.module_builder.panic(builder.string("webidl: unexpected end of input")),
            ),
            builder.let(
                "token",
                builder.call_method(
                    builder.call_method(argument(builder, "token_stream"), "tokens", builder.tuple()),
                    "get",
                    to_string(builder, builder.call_method(argument(builder, "cursor"), "index", builder.tuple())),
                ),
            ),
            builder.call_method(argument(builder, "cursor"), "advance", builder.tuple()),
            builder.return_(builder.use("token")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_accept",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(_peek(builder), argument(builder, "text"))),
                return_method(builder, bool_false(builder)),
            ),
            builder.call_method(argument(builder, "cursor"), "advance", builder.tuple()),
            builder.return_(builder.boolean(True)),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_expect",
        builder.sequence(
            builder.let("token_text", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("token_text"), argument(builder, "text"))),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("webidl: expected '"),
                        argument(builder, "text"),
                        builder.string("' but found '"),
                        builder.use("token_text"),
                        builder.string("'"),
                    )
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_skip_balanced",
        builder.sequence(
            builder.let("token_text", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("token_text"), argument(builder, "close"))),
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("(")), _skip_balanced(builder, ")")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("[")), _skip_balanced(builder, "]")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("{")), _skip_balanced(builder, "}")
                    ),
                    host_call(
                        builder,
                        "host_skip_balanced",
                        _token_stream_cursor_arguments(builder, builder.entry("close", argument(builder, "close"))),
                    ),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_skip_extended_attributes",
        builder.if_only(
            _accept(builder, "["),
            builder.sequence(
                _skip_balanced(builder, "]"),
                host_call(builder, "host_skip_extended_attributes", _token_stream_cursor_arguments(builder)),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_skip_to_semicolon",
        builder.sequence(
            builder.let("token_text", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("token_text"), builder.string(";"))),
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("(")), _skip_balanced(builder, ")")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("[")), _skip_balanced(builder, "]")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("{")), _skip_balanced(builder, "}")
                    ),
                    host_call(builder, "host_skip_to_semicolon", _token_stream_cursor_arguments(builder)),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_skip_default",
        builder.sequence(
            builder.let("peeked", _peek(builder)),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        builder.equal(builder.use("peeked"), builder.string(",")),
                        or_bool(
                            builder,
                            builder.equal(builder.use("peeked"), builder.string(")")),
                            builder.equal(builder.use("peeked"), builder.string(";")),
                        ),
                    )
                ),
                builder.sequence(
                    builder.let("token_text", _next_text(builder)),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("(")), _skip_balanced(builder, ")")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("[")), _skip_balanced(builder, "]")
                    ),
                    builder.if_only(
                        builder.equal(builder.use("token_text"), builder.string("{")), _skip_balanced(builder, "}")
                    ),
                    host_call(builder, "host_skip_default", _token_stream_cursor_arguments(builder)),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_type",
        body(
            builder,
            host_call(builder, "host_skip_extended_attributes", _token_stream_cursor_arguments(builder)),
            builder.let("first", _next_text(builder)),
            builder.let("name", builder.record(builder.entry("value", builder.string_constant("")))),
            builder.let("args", builder.list_new(lowered_object_type(builder, "idl_type"))),
            builder.if_else(
                builder.equal(builder.use("first"), builder.string("(")),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("name"), "value"), builder.string_constant("union")
                    ),
                    push(builder, builder.use("args"), _parse_type(builder)),
                    host_call(
                        builder,
                        "host_union_rest",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("args"))),
                    ),
                    _expect(builder, ")"),
                ),
                builder.sequence(
                    builder.module_builder.set(builder.field(builder.use("name"), "value"), builder.use("first")),
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.equal(builder.use("first"), builder.string("unsigned")),
                            builder.equal(builder.use("first"), builder.string("unrestricted")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("name"), "value"),
                            builder.concatenate(
                                builder.field(builder.use("name"), "value"), builder.string(" "), _next_text(builder)
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            or_bool(
                                builder,
                                builder.equal(builder.field(builder.use("name"), "value"), builder.string("long")),
                                builder.equal(
                                    builder.field(builder.use("name"), "value"), builder.string("unsigned long")
                                ),
                            ),
                            builder.equal(_peek(builder), builder.string("long")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("name"), "value"),
                            builder.concatenate(
                                builder.field(builder.use("name"), "value"), builder.string(" "), _next_text(builder)
                            ),
                        ),
                    ),
                    builder.if_only(
                        _accept(builder, "<"),
                        builder.sequence(
                            host_call(
                                builder,
                                "host_type_arguments",
                                _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("args"))),
                            ),
                            _expect(builder, ">"),
                        ),
                    ),
                ),
            ),
            builder.let("nullable", _accept(builder, "?")),
            builder.return_(
                _idl_type(
                    builder, builder.field(builder.use("name"), "value"), builder.use("nullable"), builder.use("args")
                )
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_type_arguments",
        builder.sequence(
            push(builder, argument(builder, "out"), _parse_type(builder)),
            builder.if_only(
                _accept(builder, ","),
                host_call(
                    builder,
                    "host_type_arguments",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_union_rest",
        builder.if_only(
            _accept(builder, "or"),
            builder.sequence(
                push(builder, argument(builder, "out"), _parse_type(builder)),
                host_call(
                    builder,
                    "host_union_rest",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_arguments",
        builder.if_only(
            builder.not_(_accept(builder, ")")),
            builder.sequence(
                host_call(builder, "host_skip_extended_attributes", _token_stream_cursor_arguments(builder)),
                builder.let("optional", _accept(builder, "optional")),
                builder.let("type", _parse_type(builder)),
                builder.let("variadic", _accept(builder, ".")),
                builder.if_only(
                    builder.use("variadic"), builder.sequence(_expect(builder, "."), _expect(builder, "."))
                ),
                builder.let("name", _next_text(builder)),
                builder.if_only(
                    _accept(builder, "="),
                    host_call(builder, "host_skip_default", _token_stream_cursor_arguments(builder)),
                ),
                push(
                    builder,
                    argument(builder, "out"),
                    construct(
                        builder,
                        "idl_argument",
                        builder.entry("name", builder.use("name")),
                        builder.entry("type", builder.use("type")),
                        builder.entry("optional", builder.use("optional")),
                        builder.entry("variadic", builder.use("variadic")),
                    ),
                ),
                builder.if_else(
                    _accept(builder, ","),
                    host_call(
                        builder,
                        "host_arguments",
                        _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                    ),
                    _expect(builder, ")"),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_member",
        body(
            builder,
            host_call(builder, "host_skip_extended_attributes", _token_stream_cursor_arguments(builder)),
            builder.let(
                "state",
                builder.record(
                    builder.entry("readonly", builder.int_of(0)),
                    builder.entry("static_", builder.int_of(0)),
                    builder.entry("special", builder.string_constant("")),
                ),
            ),
            builder.if_only(
                _accept(builder, "static"),
                builder.module_builder.set(builder.field(builder.use("state"), "static_"), builder.int_of(1)),
            ),
            builder.if_only(
                _accept(builder, "stringifier"),
                builder.if_only(
                    _accept(builder, ";"),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("other"),
                            builder.string_constant("stringifier"),
                            _no_type(builder),
                            builder.list_new(lowered_object_type(builder, "idl_argument")),
                            builder.boolean(False),
                            builder.boolean(False),
                            builder.string_constant(""),
                        ),
                    ),
                ),
            ),
            builder.if_only(_accept(builder, "inherit"), builder.sequence()),
            builder.if_only(
                _accept(builder, "readonly"),
                builder.module_builder.set(builder.field(builder.use("state"), "readonly"), builder.int_of(1)),
            ),
            builder.if_only(_accept(builder, "required"), builder.sequence()),
            builder.if_only(_accept(builder, "async"), builder.sequence()),
            builder.if_only(
                _accept(builder, "getter"),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "special"), builder.string_constant("getter")
                ),
            ),
            builder.if_only(
                _accept(builder, "setter"),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "special"), builder.string_constant("setter")
                ),
            ),
            builder.if_only(
                _accept(builder, "deleter"),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "special"), builder.string_constant("deleter")
                ),
            ),
            builder.if_only(
                _accept(builder, "const"),
                builder.sequence(
                    builder.let("constant_type", _parse_type(builder)),
                    builder.let("constant_name", _next_text(builder)),
                    _expect(builder, "="),
                    builder.let("constant_value", _next_text(builder)),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member_value(
                            builder,
                            builder.string_constant("const"),
                            builder.use("constant_name"),
                            builder.use("constant_type"),
                            builder.list_new(lowered_object_type(builder, "idl_argument")),
                            builder.boolean(True),
                            builder.boolean(True),
                            builder.string_constant(""),
                            builder.use("constant_value"),
                        ),
                    ),
                ),
            ),
            builder.let("peeked", _peek(builder)),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("peeked"), builder.string("iterable")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("peeked"), builder.string("maplike")),
                        builder.equal(builder.use("peeked"), builder.string("setlike")),
                    ),
                ),
                builder.sequence(
                    builder.let("keyword", _next_text(builder)),
                    host_call(builder, "host_skip_to_semicolon", _token_stream_cursor_arguments(builder)),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("other"),
                            builder.use("keyword"),
                            _no_type(builder),
                            builder.list_new(lowered_object_type(builder, "idl_argument")),
                            builder.boolean(False),
                            builder.boolean(False),
                            builder.string_constant(""),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                _accept(builder, "constructor"),
                builder.sequence(
                    _expect(builder, "("),
                    builder.let(
                        "constructor_arguments", builder.list_new(lowered_object_type(builder, "idl_argument"))
                    ),
                    host_call(
                        builder,
                        "host_arguments",
                        _token_stream_cursor_arguments(
                            builder, builder.entry("out", builder.use("constructor_arguments"))
                        ),
                    ),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("ctor"),
                            builder.string_constant("constructor"),
                            _no_type(builder),
                            builder.use("constructor_arguments"),
                            builder.boolean(False),
                            builder.boolean(False),
                            builder.string_constant(""),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                _accept(builder, "attribute"),
                builder.sequence(
                    builder.let("attribute_type", _parse_type(builder)),
                    builder.let("attribute_name", _next_text(builder)),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("attr"),
                            builder.use("attribute_name"),
                            builder.use("attribute_type"),
                            builder.list_new(lowered_object_type(builder, "idl_argument")),
                            builder.equal(builder.field(builder.use("state"), "readonly"), number(builder, 1)),
                            builder.equal(builder.field(builder.use("state"), "static_"), number(builder, 1)),
                            builder.field(builder.use("state"), "special"),
                        ),
                    ),
                ),
            ),
            builder.let("type", _parse_type(builder)),
            builder.let(
                "name",
                builder.if_else(
                    builder.equal(_peek(builder), builder.string("(")), builder.string_constant(""), _next_text(builder)
                ),
            ),
            builder.if_only(
                _accept(builder, "="), host_call(builder, "host_skip_default", _token_stream_cursor_arguments(builder))
            ),
            builder.if_only(
                _accept(builder, ";"),
                return_method(
                    builder,
                    _idl_member(
                        builder,
                        builder.string_constant("field"),
                        builder.use("name"),
                        builder.use("type"),
                        builder.list_new(lowered_object_type(builder, "idl_argument")),
                        builder.boolean(False),
                        builder.boolean(False),
                        builder.string_constant(""),
                    ),
                ),
            ),
            _expect(builder, "("),
            builder.let("args", builder.list_new(lowered_object_type(builder, "idl_argument"))),
            host_call(
                builder,
                "host_arguments",
                _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("args"))),
            ),
            _expect(builder, ";"),
            builder.return_(
                _idl_member(
                    builder,
                    builder.string_constant("op"),
                    builder.use("name"),
                    builder.use("type"),
                    builder.use("args"),
                    builder.equal(builder.field(builder.use("state"), "readonly"), number(builder, 1)),
                    builder.equal(builder.field(builder.use("state"), "static_"), number(builder, 1)),
                    builder.field(builder.use("state"), "special"),
                )
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_members",
        builder.if_only(
            builder.not_(_accept(builder, "}")),
            builder.sequence(
                push(
                    builder,
                    argument(builder, "out"),
                    host_call(builder, "host_member", _token_stream_cursor_arguments(builder)),
                ),
                host_call(
                    builder,
                    "host_members",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_enum_values",
        builder.sequence(
            builder.let("token", _next(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(builder.use("token"), "text", builder.tuple()), builder.string("}")
                    )
                ),
                builder.sequence(
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("token"), "kind", builder.tuple()), builder.string("string")
                        ),
                        push(
                            builder,
                            argument(builder, "out"),
                            builder.call_method(builder.use("token"), "text", builder.tuple()),
                        ),
                    ),
                    host_call(
                        builder,
                        "host_enum_values",
                        _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                    ),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_definition",
        body(
            builder,
            host_call(builder, "host_skip_extended_attributes", _token_stream_cursor_arguments(builder)),
            builder.if_only(
                builder.equal(_peek(builder), builder.string("")), return_method(builder, bool_false(builder))
            ),
            builder.let("partial", _accept(builder, "partial")),
            builder.let("keyword", _next_text(builder)),
            builder.if_only(
                builder.equal(builder.use("keyword"), builder.string("interface")),
                builder.sequence(
                    builder.let("mixin", _accept(builder, "mixin")),
                    builder.let("name", _next_text(builder)),
                    builder.let(
                        "parent",
                        builder.if_else(_accept(builder, ":"), _next_text(builder), builder.string_constant("")),
                    ),
                    _expect(builder, "{"),
                    builder.let("members", builder.list_new(lowered_object_type(builder, "idl_member"))),
                    host_call(
                        builder,
                        "host_members",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("members"))),
                    ),
                    _expect(builder, ";"),
                    _push_definition(
                        builder,
                        _idl_definition(
                            builder,
                            builder.if_else(
                                builder.use("mixin"),
                                builder.string_constant("mixin"),
                                builder.string_constant("interface"),
                            ),
                            builder.use("name"),
                            builder.use("parent"),
                            builder.use("partial"),
                            builder.use("members"),
                            _no_type(builder),
                        ),
                    ),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("keyword"), builder.string("dictionary")),
                    builder.equal(builder.use("keyword"), builder.string("namespace")),
                ),
                builder.sequence(
                    builder.let("name", _next_text(builder)),
                    builder.let(
                        "parent",
                        builder.if_else(_accept(builder, ":"), _next_text(builder), builder.string_constant("")),
                    ),
                    _expect(builder, "{"),
                    builder.let("members", builder.list_new(lowered_object_type(builder, "idl_member"))),
                    host_call(
                        builder,
                        "host_members",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("members"))),
                    ),
                    _expect(builder, ";"),
                    _push_definition(
                        builder,
                        _idl_definition(
                            builder,
                            builder.use("keyword"),
                            builder.use("name"),
                            builder.use("parent"),
                            builder.use("partial"),
                            builder.use("members"),
                            _no_type(builder),
                        ),
                    ),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("keyword"), builder.string("enum")),
                builder.sequence(
                    builder.let("name", _next_text(builder)),
                    _expect(builder, "{"),
                    builder.let(
                        "definition",
                        _idl_definition(
                            builder,
                            builder.string_constant("enum"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(lowered_object_type(builder, "idl_member")),
                            _no_type(builder),
                        ),
                    ),
                    host_call(
                        builder,
                        "host_enum_values",
                        _token_stream_cursor_arguments(
                            builder,
                            builder.entry(
                                "out", builder.call_method(builder.use("definition"), "strings", builder.tuple())
                            ),
                        ),
                    ),
                    _expect(builder, ";"),
                    _push_definition(builder, builder.use("definition")),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("keyword"), builder.string("typedef")),
                builder.sequence(
                    builder.let("type", _parse_type(builder)),
                    builder.let("name", _next_text(builder)),
                    _expect(builder, ";"),
                    builder.let(
                        "definition",
                        _idl_definition(
                            builder,
                            builder.string_constant("typedef"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(lowered_object_type(builder, "idl_member")),
                            builder.use("type"),
                        ),
                    ),
                    _push_definition(builder, builder.use("definition")),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("keyword"), builder.string("callback")),
                builder.sequence(
                    builder.if_only(
                        _accept(builder, "interface"),
                        builder.sequence(
                            builder.let("callback_name", _next_text(builder)),
                            _expect(builder, "{"),
                            builder.let(
                                "callback_members", builder.list_new(lowered_object_type(builder, "idl_member"))
                            ),
                            host_call(
                                builder,
                                "host_members",
                                _token_stream_cursor_arguments(
                                    builder, builder.entry("out", builder.use("callback_members"))
                                ),
                            ),
                            _expect(builder, ";"),
                            _push_definition(
                                builder,
                                _idl_definition(
                                    builder,
                                    builder.string_constant("callback_interface"),
                                    builder.use("callback_name"),
                                    builder.string_constant(""),
                                    builder.boolean(False),
                                    builder.use("callback_members"),
                                    _no_type(builder),
                                ),
                            ),
                            return_method(builder, builder.boolean(True)),
                        ),
                    ),
                    builder.let("name", _next_text(builder)),
                    _expect(builder, "="),
                    builder.let("type", _parse_type(builder)),
                    _expect(builder, "("),
                    builder.let("callback_arguments", builder.list_new(lowered_object_type(builder, "idl_argument"))),
                    host_call(
                        builder,
                        "host_arguments",
                        _token_stream_cursor_arguments(
                            builder, builder.entry("out", builder.use("callback_arguments"))
                        ),
                    ),
                    _expect(builder, ";"),
                    builder.let(
                        "definition",
                        _idl_definition(
                            builder,
                            builder.string_constant("callback"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(
                                lowered_object_type(builder, "idl_member"),
                                _idl_member(
                                    builder,
                                    builder.string_constant("op"),
                                    builder.string_constant(""),
                                    builder.use("type"),
                                    builder.use("callback_arguments"),
                                    builder.boolean(False),
                                    builder.boolean(False),
                                    builder.string_constant(""),
                                ),
                            ),
                            builder.use("type"),
                        ),
                    ),
                    _push_definition(builder, builder.use("definition")),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            _expect(builder, "includes"),
            builder.let("target", _next_text(builder)),
            _expect(builder, ";"),
            _push_definition(
                builder,
                _idl_definition(
                    builder,
                    builder.string_constant("includes"),
                    builder.use("keyword"),
                    builder.use("target"),
                    builder.boolean(False),
                    builder.list_new(lowered_object_type(builder, "idl_member")),
                    _no_type(builder),
                ),
            ),
            builder.return_(builder.boolean(True)),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "host_definitions",
        builder.if_only(
            host_call(
                builder,
                "host_definition",
                _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
            ),
            host_call(
                builder,
                "host_definitions",
                _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_parse",
        body(
            builder,
            builder.let("token_stream", host_call(builder, "host_tokenize", builder.use("arg"))),
            builder.let("cursor", construct(builder, "cursor", builder.entry("index", builder.int_of(0)))),
            builder.let("out", builder.list_new(lowered_object_type(builder, "idl_definition"))),
            host_call(
                builder,
                "host_definitions",
                builder.record(
                    builder.entry("token_stream", builder.use("token_stream")),
                    builder.entry("cursor", builder.use("cursor")),
                    builder.entry("out", builder.use("out")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_has",
        body(
            builder,
            builder.foreach(
                argument(builder, "definitions"),
                "entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("entry"), "key"), argument(builder, "name")),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_has_typedef",
        body(
            builder,
            builder.foreach(
                argument(builder, "typedefs"),
                "entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("entry"), "key"), argument(builder, "name")),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_resolve",
        body(
            builder,
            builder.let("typedefs", builder.call_method(argument(builder, "table"), "typedefs", builder.tuple())),
            builder.let("name", builder.call_method(argument(builder, "type"), "name", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "host_has_typedef",
                        builder.record(
                            builder.entry("typedefs", builder.use("typedefs")),
                            builder.entry("name", builder.use("name")),
                        ),
                    )
                ),
                return_method(builder, argument(builder, "type")),
            ),
            builder.let(
                "resolved",
                host_call(
                    builder,
                    "host_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", builder.call_method(builder.use("typedefs"), "get", builder.use("name"))),
                    ),
                ),
            ),
            builder.return_(
                _idl_type(
                    builder,
                    builder.call_method(builder.use("resolved"), "name", builder.tuple()),
                    or_bool(
                        builder,
                        builder.call_method(argument(builder, "type"), "nullable", builder.tuple()),
                        builder.call_method(builder.use("resolved"), "nullable", builder.tuple()),
                    ),
                    builder.call_method(builder.use("resolved"), "args", builder.tuple()),
                )
            ),
        ),
    )
    scalars = [
        ("DOMString", "str"),
        ("USVString", "str"),
        ("ByteString", "str"),
        ("CSSOMString", "str"),
        ("boolean", "bool"),
        ("byte", "i8"),
        ("octet", "u8"),
        ("short", "i16"),
        ("unsigned short", "u16"),
        ("long", "i32"),
        ("unsigned long", "u32"),
        ("long long", "i64"),
        ("unsigned long long", "u64"),
        ("float", "f32"),
        ("unrestricted float", "f32"),
        ("double", "f64"),
        ("unrestricted double", "f64"),
        ("undefined", "void"),
    ]
    kind_entries = []
    for idl_name, kind in scalars:
        kind_entries.append(builder.entry(idl_name, lowered_type_kind(builder, kind)))
    buffer_entries = []
    for name in BUFFER_NAMES:
        buffer_entries.append(builder.entry(name, lowered_type_kind(builder, "buf")))
    function_implementation(
        builder,
        out,
        "host_kind",
        body(
            builder,
            builder.let(
                "buffer_names",
                builder.map_new(string_type(builder), builder.lower(type_kind_type(builder)), *buffer_entries),
            ),
            builder.if_only(
                builder.call_method(
                    builder.use("buffer_names"),
                    "has",
                    builder.call_method(argument(builder, "type"), "name", builder.tuple()),
                ),
                return_method(builder, lowered_type_kind(builder, "buf")),
            ),
            builder.let(
                "resolved",
                host_call(
                    builder,
                    "host_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let("name", builder.call_method(builder.use("resolved"), "name", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("buffer_names"), "has", builder.use("name")),
                return_method(builder, lowered_type_kind(builder, "buf")),
            ),
            builder.if_only(
                builder.equal(builder.use("name"), builder.string("union")),
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("resolved"), "args", builder.tuple()),
                        "member_type",
                        builder.if_only(
                            variant_is(
                                builder,
                                host_call(
                                    builder,
                                    "host_kind",
                                    builder.record(
                                        builder.entry("table", argument(builder, "table")),
                                        builder.entry("type", builder.use("member_type")),
                                    ),
                                ),
                                "str",
                            ),
                            return_method(builder, lowered_type_kind(builder, "str")),
                        ),
                    ),
                    return_method(builder, lowered_type_kind(builder, "handle")),
                ),
            ),
            builder.let(
                "scalars", builder.map_new(string_type(builder), builder.lower(type_kind_type(builder)), *kind_entries)
            ),
            builder.foreach(
                builder.use("scalars"),
                "entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("entry"), "key"), builder.use("name")),
                    return_method(builder, builder.field(builder.use("entry"), "value")),
                ),
            ),
            builder.let("definitions", builder.call_method(argument(builder, "table"), "definitions", builder.tuple())),
            builder.if_only(
                and_bool(
                    builder,
                    host_call(
                        builder,
                        "host_has",
                        builder.record(
                            builder.entry("definitions", builder.use("definitions")),
                            builder.entry("name", builder.use("name")),
                        ),
                    ),
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("definitions"), "get", builder.use("name")),
                            "kind",
                            builder.tuple(),
                        ),
                        builder.string("enum"),
                    ),
                ),
                return_method(builder, lowered_type_kind(builder, "str")),
            ),
            builder.return_(lowered_type_kind(builder, "handle")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_parameter",
        body(
            builder,
            builder.let(
                "resolved",
                host_call(
                    builder,
                    "host_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "kind",
                host_call(
                    builder,
                    "host_kind",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "idl_parameter",
                    builder.entry("optional", argument(builder, "optional")),
                    builder.entry(
                        "nullable", builder.call_method(builder.use("resolved"), "nullable", builder.tuple())
                    ),
                    builder.entry("kind", builder.use("kind")),
                    builder.entry(
                        "interface",
                        host_call(
                            builder,
                            "host_handle_interface",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("kind", builder.use("kind")),
                                builder.entry(
                                    "name", builder.call_method(builder.use("resolved"), "name", builder.tuple())
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_abi_return",
        body(
            builder,
            builder.let(
                "resolved",
                host_call(
                    builder,
                    "host_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "kind",
                host_call(
                    builder,
                    "host_kind",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("out", builder.call_method(builder.use("resolved"), "nullable", builder.tuple())),
                    builder.entry("kind", builder.use("kind")),
                    builder.entry(
                        "interface",
                        host_call(
                            builder,
                            "host_handle_interface",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("kind", builder.use("kind")),
                                builder.entry(
                                    "name", builder.call_method(builder.use("resolved"), "name", builder.tuple())
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # The interface a handle-kinded type names: an interface definition's name, else none (any handle: unions, mixins
    # and the rest that JS hands over as a handle).
    function_implementation(
        builder,
        out,
        "host_handle_interface",
        body(
            builder,
            builder.if_only(
                builder.not_(variant_is(builder, argument(builder, "kind"), "handle")),
                return_method(builder, builder.option_none(string_type(builder))),
            ),
            builder.let("definitions", builder.call_method(argument(builder, "table"), "definitions", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "host_has",
                        builder.record(
                            builder.entry("definitions", builder.use("definitions")),
                            builder.entry("name", argument(builder, "name")),
                        ),
                    )
                ),
                return_method(builder, builder.option_none(string_type(builder))),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("definitions"), "get", argument(builder, "name")),
                            "kind",
                            builder.tuple(),
                        ),
                        builder.string("interface"),
                    )
                ),
                return_method(builder, builder.option_none(string_type(builder))),
            ),
            builder.return_(builder.option_some(string_type(builder), argument(builder, "name"))),
        ),
    )
    function_implementation(builder, out, "host_event_interface", _event_interface_body(builder))
    function_implementation(builder, out, "host_events", _events_body(builder))
    # The interface `interface` and the ones it inherits from (along `parent`), nearest first.
    function_implementation(
        builder,
        out,
        "host_ancestors",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder), argument(builder, "interface"))),
            builder.let("definitions", builder.call_method(argument(builder, "table"), "definitions", builder.tuple())),
            builder.let("current", builder.record(builder.entry("name", argument(builder, "interface")))),
            builder.module_builder.labeled(
                "walk",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                host_call(
                                    builder,
                                    "host_has",
                                    builder.record(
                                        builder.entry("definitions", builder.use("definitions")),
                                        builder.entry("name", builder.field(builder.use("current"), "name")),
                                    ),
                                )
                            ),
                            builder.module_builder.return_label("walk"),
                        ),
                        builder.let(
                            "parent",
                            builder.call_method(
                                builder.call_method(
                                    builder.use("definitions"), "get", builder.field(builder.use("current"), "name")
                                ),
                                "parent",
                                builder.tuple(),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("parent"), builder.string("")),
                            builder.module_builder.return_label("walk"),
                        ),
                        push(builder, builder.use("out"), builder.use("parent")),
                        builder.module_builder.set(
                            builder.field(builder.use("current"), "name"), builder.use("parent")
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # Whether the interface `interface` is `of` or inherits from it (along `parent`); none (any handle) is above every
    # interface.
    function_implementation(
        builder,
        out,
        "host_ancestor",
        body(
            builder,
            builder.let(
                "of_name",
                builder.match_of(
                    argument(builder, "of"),
                    "name",
                    None,
                    builder.entry("some", builder.use("name")),
                    builder.entry(
                        "none",
                        return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "interface"), builder.use("of_name")),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
            builder.let("definitions", builder.call_method(argument(builder, "table"), "definitions", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "host_has",
                        builder.record(
                            builder.entry("definitions", builder.use("definitions")),
                            builder.entry("name", argument(builder, "interface")),
                        ),
                    )
                ),
                return_method(builder, builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
            ),
            builder.let(
                "parent",
                builder.call_method(
                    builder.call_method(builder.use("definitions"), "get", argument(builder, "interface")),
                    "parent",
                    builder.tuple(),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("parent"), builder.string("")),
                return_method(builder, builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
            ),
            builder.return_(
                host_call(
                    builder,
                    "host_ancestor",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("interface", builder.use("parent")),
                        builder.entry("of", argument(builder, "of")),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_find",
        body(
            builder,
            builder.let("definitions", builder.call_method(argument(builder, "table"), "definitions", builder.tuple())),
            builder.let(
                "not_found",
                _idl_found(
                    builder, builder.boolean(False), builder.string_constant(""), _no_member(builder), builder.int_of(0)
                ),
            ),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "host_has",
                        builder.record(
                            builder.entry("definitions", builder.use("definitions")),
                            builder.entry("name", argument(builder, "interface")),
                        ),
                    )
                ),
                return_method(builder, builder.use("not_found")),
            ),
            builder.let(
                "definition", builder.call_method(builder.use("definitions"), "get", argument(builder, "interface"))
            ),
            builder.let("hits", builder.list_new(lowered_object_type(builder, "idl_member"))),
            builder.foreach(
                builder.call_method(builder.use("definition"), "members", builder.tuple()),
                "member",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("member"), "name", builder.tuple()),
                            argument(builder, "member"),
                        ),
                        builder.equal(
                            builder.call_method(builder.use("member"), "kind", builder.tuple()),
                            argument(builder, "kind"),
                        ),
                    ),
                    push(builder, builder.use("hits"), builder.use("member")),
                ),
            ),
            count_let(builder, "hit_count"),
            count_loop(builder, "hit_count", builder.use("hits")),
            builder.let("count", builder.field(builder.use("hit_count"), "value")),
            builder.if_only(
                builder.equal(builder.use("count"), number(builder, 0)),
                builder.sequence(
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("definition"), "parent", builder.tuple()),
                            builder.string(""),
                        ),
                        return_method(builder, builder.use("not_found")),
                    ),
                    return_method(
                        builder,
                        host_call(
                            builder,
                            "host_find",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry(
                                    "interface",
                                    builder.call_method(builder.use("definition"), "parent", builder.tuple()),
                                ),
                                builder.entry("member", argument(builder, "member")),
                                builder.entry("kind", argument(builder, "kind")),
                                builder.entry("index", argument(builder, "index")),
                            ),
                        ),
                    ),
                ),
            ),
            # no overload index names the one member; several members need one
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.field(argument(builder, "index"), "is_some")),
                    builder.not_(builder.equal(builder.use("count"), number(builder, 1))),
                ),
                return_method(
                    builder,
                    _idl_found(
                        builder,
                        builder.boolean(False),
                        argument(builder, "interface"),
                        _no_member(builder),
                        builder.use("count"),
                    ),
                ),
            ),
            builder.let(
                "wanted_index",
                builder.if_else(
                    builder.field(argument(builder, "index"), "is_some"),
                    builder.field(argument(builder, "index"), "value"),
                    builder.int_of(0),
                ),
            ),
            builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.use("hits"),
                "hit",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("index"), "value"), builder.use("wanted_index")),
                        return_method(
                            builder,
                            _idl_found(
                                builder,
                                builder.boolean(True),
                                argument(builder, "interface"),
                                builder.use("hit"),
                                builder.use("count"),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("index"), "value")),
                ),
            ),
            builder.return_(
                _idl_found(
                    builder,
                    builder.boolean(False),
                    argument(builder, "interface"),
                    _no_member(builder),
                    builder.use("count"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_number",
        body(
            builder,
            builder.let(
                "state",
                builder.record(
                    builder.entry("value", builder.module_builder.as_(builder.number(0), builder.types_double())),
                    builder.entry("negative", bool_false(builder)),
                    builder.entry("hex", bool_false(builder)),
                    builder.entry("index", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let("byte_value", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.let("index", builder.field(builder.use("state"), "index")),
                    # the byte's value as a hex digit, none for another byte
                    builder.let(
                        "digit",
                        builder.if_else(
                            _in_range(builder, builder.use("byte_value"), "0", "9"),
                            builder.option_some(
                                int_type(builder),
                                builder.module_builder.operator_sub(
                                    builder.use("byte_value"), builder.int_of(ord("0"))
                                ),
                            ),
                            builder.if_else(
                                _in_range(builder, builder.use("byte_value"), "a", "f"),
                                builder.option_some(
                                    int_type(builder),
                                    builder.module_builder.operator_sub(
                                        builder.use("byte_value"), builder.int_of(ord("a") - 10)
                                    ),
                                ),
                                builder.if_else(
                                    _in_range(builder, builder.use("byte_value"), "A", "F"),
                                    builder.option_some(
                                        int_type(builder),
                                        builder.module_builder.operator_sub(
                                            builder.use("byte_value"), builder.int_of(ord("A") - 10)
                                        ),
                                    ),
                                    builder.option_none(int_type(builder)),
                                ),
                            ),
                        ),
                    ),
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(builder.use("index"), number(builder, 0)),
                            _byte_is(builder, builder.use("byte_value"), "-"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "negative"), builder.boolean(True)
                        ),
                        builder.if_else(
                            and_bool(
                                builder,
                                builder.equal(builder.use("index"), number(builder, 1)),
                                or_bool(
                                    builder,
                                    _byte_is(builder, builder.use("byte_value"), "x"),
                                    _byte_is(builder, builder.use("byte_value"), "X"),
                                ),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("state"), "hex"), builder.boolean(True)
                            ),
                            builder.if_else(
                                or_bool(
                                    builder,
                                    builder.not_(builder.field(builder.use("digit"), "is_some")),
                                    and_bool(
                                        builder,
                                        builder.not_(builder.field(builder.use("state"), "hex")),
                                        builder.module_builder.operator_gt(
                                            builder.field(builder.use("digit"), "value"), number(builder, 9)
                                        ),
                                    ),
                                ),
                                builder.module_builder.panic(
                                    builder.concatenate(builder.string("webidl: malformed number "), builder.use("arg"))
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "value"),
                                    builder.module_builder.operator_add(
                                        builder.module_builder.operator_mul(
                                            builder.field(builder.use("state"), "value"),
                                            builder.if_else(
                                                builder.field(builder.use("state"), "hex"),
                                                builder.module_builder.as_(builder.number(16), builder.types_double()),
                                                builder.module_builder.as_(builder.number(10), builder.types_double()),
                                            ),
                                        ),
                                        builder.module_builder.as_(
                                            builder.field(builder.use("digit"), "value"),
                                            builder.types_double(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("state"), "index")),
                ),
            ),
            builder.return_(
                builder.if_else(
                    builder.field(builder.use("state"), "negative"),
                    builder.module_builder.operator_sub(
                        builder.module_builder.as_(builder.number(0), builder.types_double()),
                        builder.field(builder.use("state"), "value"),
                    ),
                    builder.field(builder.use("state"), "value"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_const_value",
        body(
            builder,
            builder.let(
                "found",
                host_call(
                    builder,
                    "host_find",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("interface", argument(builder, "interface")),
                        builder.entry("member", argument(builder, "member")),
                        builder.entry("kind", builder.string("const")),
                        builder.entry("index", builder.option_none(int_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("found"), "found", builder.tuple())),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("webidl: no const "),
                        argument(builder, "member"),
                        builder.string(" on "),
                        argument(builder, "interface"),
                    )
                ),
            ),
            builder.return_(
                host_call(
                    builder,
                    "host_number",
                    builder.call_method(
                        builder.call_method(builder.use("found"), "member", builder.tuple()), "value", builder.tuple()
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_split_overload",
        body(
            builder,
            builder.let(
                "state",
                builder.record(
                    builder.entry("hash", bool_false(builder)),
                    builder.entry("base_bytes", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("index_bytes", builder.list_new(builder.module_builder.types_byte())),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.if_else(
                    and_bool(
                        builder,
                        builder.not_(builder.field(builder.use("state"), "hash")),
                        _byte_is(builder, builder.module_builder.as_(builder.use("byte"), int_type(builder)), "#"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("state"), "hash"), builder.boolean(True)),
                    builder.if_else(
                        builder.not_(builder.field(builder.use("state"), "hash")),
                        push(builder, builder.field(builder.use("state"), "base_bytes"), builder.use("byte")),
                        push(builder, builder.field(builder.use("state"), "index_bytes"), builder.use("byte")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("state"), "hash")),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("base", builder.use("arg")),
                        builder.entry("index", builder.option_none(int_type(builder))),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("base", _utf8(builder, builder.field(builder.use("state"), "base_bytes"))),
                    builder.entry(
                        "index",
                        builder.option_some(
                            int_type(builder),
                            builder.call_method(
                                host_call(
                                    builder,
                                    "host_number",
                                    _utf8(builder, builder.field(builder.use("state"), "index_bytes")),
                                ),
                                "trunc",
                                int_type(builder),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_signature",
        body(
            builder,
            builder.let("args", builder.list_new(lowered_object_type(builder, "idl_parameter"))),
            builder.let("callback_arguments", builder.list_new(lowered_object_type(builder, "idl_parameter"))),
            builder.let(
                "state",
                builder.record(
                    builder.entry("ok", target_builder.bool_true(builder)),
                    builder.entry("error", builder.string_constant("")),
                    builder.entry("interface", argument(builder, "interface")),
                    builder.entry("member", argument(builder, "member")),
                    builder.entry("base", builder.option_none(string_type(builder))),
                    builder.entry("self", bool_false(builder)),
                    builder.entry("return_out", bool_false(builder)),
                    builder.entry("return_kind", type_kind_slot(builder, "void")),
                    builder.entry("return_interface", builder.option_none(string_type(builder))),
                    builder.entry("callback_return", type_kind_slot(builder, "void")),
                ),
            ),
            _signature_checks(
                builder,
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "global"),
                    builder.sequence(
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_kind"), lowered_type_kind(builder, "handle")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_interface"),
                            builder.option_some(string_type(builder), builder.string_constant("Window")),
                        ),
                        _signature_leave(builder),
                    ),
                ),
                # A cast: `interface` names an interface (not a mixin: one with an interface object JS tests objects
                # against); the hook takes any handle and returns a new handle of the interface when the handle's object
                # implements it (the JS side's prototype chain test), none otherwise. A borrow cast (`cast_ref`) takes
                # the same and returns whether the object implements it (the wasm side borrows the same handle as the
                # interface's).
                *[
                    builder.if_only(
                        variant_is(builder, argument(builder, "kind"), cast_kind),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("args"),
                                construct(
                                    builder,
                                    "idl_parameter",
                                    builder.entry("optional", builder.boolean(False)),
                                    builder.entry("nullable", builder.boolean(False)),
                                    builder.entry("kind", lowered_type_kind(builder, "handle")),
                                    builder.entry("interface", builder.option_none(string_type(builder))),
                                ),
                            ),
                            *(
                                [
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "return_kind"),
                                        lowered_type_kind(builder, "handle"),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "return_interface"),
                                        builder.option_some(string_type(builder), argument(builder, "interface")),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "return_out"), builder.boolean(True)
                                    ),
                                ]
                                if cast_kind == "cast"
                                else [
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "return_kind"),
                                        lowered_type_kind(builder, "bool"),
                                    )
                                ]
                            ),
                            builder.let(
                                "cast_definitions",
                                builder.call_method(argument(builder, "table"), "definitions", builder.tuple()),
                            ),
                            builder.if_only(
                                builder.not_(
                                    host_call(
                                        builder,
                                        "host_has",
                                        builder.record(
                                            builder.entry("definitions", builder.use("cast_definitions")),
                                            builder.entry("name", argument(builder, "interface")),
                                        ),
                                    )
                                ),
                                _signature_error(
                                    builder,
                                    builder.concatenate(
                                        builder.string("no interface "), argument(builder, "interface")
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.call_method(
                                            builder.call_method(
                                                builder.use("cast_definitions"), "get", argument(builder, "interface")
                                            ),
                                            "kind",
                                            builder.tuple(),
                                        ),
                                        builder.string("interface"),
                                    )
                                ),
                                _signature_error(
                                    builder,
                                    builder.concatenate(
                                        argument(builder, "interface"), builder.string(" is not an interface")
                                    ),
                                ),
                            ),
                            _signature_leave(builder),
                        ),
                    )
                    for cast_kind in ["cast", "cast_ref"]
                ],
                # A callback: `interface` names a callback function or a single-operation callback interface; the hook
                # takes an owned callback (closure_llvm.atz: the reference to its `call` function, its object pointer
                # and the reference to its destroy, three i32s at the boundary) and returns the function's handle, typed
                # as the callback; the function's parameters after the object and its result are the callback's
                # (`callback_arguments`, `callback_return`).
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "callback"),
                    builder.sequence(
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_kind"), lowered_type_kind(builder, "handle")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_interface"),
                            builder.option_some(string_type(builder), argument(builder, "interface")),
                        ),
                        *[
                            push(
                                builder,
                                builder.use("args"),
                                construct(
                                    builder,
                                    "idl_parameter",
                                    builder.entry("optional", builder.boolean(False)),
                                    builder.entry("nullable", builder.boolean(False)),
                                    builder.entry("kind", lowered_type_kind(builder, kind)),
                                    builder.entry("interface", builder.option_none(string_type(builder))),
                                ),
                            )
                            for kind in CALLBACK_BOUNDARY
                        ],
                        builder.let(
                            "callback_definitions",
                            builder.call_method(argument(builder, "table"), "definitions", builder.tuple()),
                        ),
                        builder.if_only(
                            builder.not_(
                                host_call(
                                    builder,
                                    "host_has",
                                    builder.record(
                                        builder.entry("definitions", builder.use("callback_definitions")),
                                        builder.entry("name", argument(builder, "interface")),
                                    ),
                                )
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(builder.string("no callback "), argument(builder, "interface")),
                            ),
                        ),
                        builder.let(
                            "callback_definition",
                            builder.call_method(
                                builder.use("callback_definitions"), "get", argument(builder, "interface")
                            ),
                        ),
                        builder.let(
                            "callback_kind",
                            builder.call_method(builder.use("callback_definition"), "kind", builder.tuple()),
                        ),
                        builder.if_only(
                            builder.not_(
                                or_bool(
                                    builder,
                                    builder.equal(builder.use("callback_kind"), builder.string("callback")),
                                    builder.equal(builder.use("callback_kind"), builder.string("callback_interface")),
                                )
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(
                                    argument(builder, "interface"), builder.string(" is not a callback")
                                ),
                            ),
                        ),
                        builder.let(
                            "callback_operations", builder.list_new(lowered_object_type(builder, "idl_member"))
                        ),
                        builder.foreach(
                            builder.call_method(builder.use("callback_definition"), "members", builder.tuple()),
                            "callback_member",
                            builder.if_only(
                                builder.equal(
                                    builder.call_method(builder.use("callback_member"), "kind", builder.tuple()),
                                    builder.string("op"),
                                ),
                                push(builder, builder.use("callback_operations"), builder.use("callback_member")),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.field(builder.use("callback_operations"), "len"), number(builder, 1)
                                )
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(
                                    builder.string("callback "),
                                    argument(builder, "interface"),
                                    builder.string(" must have exactly one operation"),
                                ),
                            ),
                        ),
                        builder.let(
                            "callback_operation",
                            builder.call_method(builder.use("callback_operations"), "get", builder.int_of(0)),
                        ),
                        # A listener for one event type (`member`, the event's type): its first argument is that event,
                        # typed as the event's static interface (the spec's event data, met: `idl_table.events`).
                        builder.let(
                            "event",
                            builder.record(
                                builder.entry("on", bool_false(builder)),
                                builder.entry("interface", builder.string_constant("")),
                                builder.entry("index", builder.int_of(0)),
                            ),
                        ),
                        builder.match_of(
                            argument(builder, "member"),
                            "event_name",
                            None,
                            builder.entry(
                                "some",
                                builder.sequence(
                                    builder.let(
                                        "events",
                                        builder.call_method(argument(builder, "table"), "events", builder.tuple()),
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            builder.call_method(builder.use("events"), "has", builder.use("event_name"))
                                        ),
                                        _signature_error(
                                            builder,
                                            builder.concatenate(
                                                builder.string("no event type "),
                                                builder.use("event_name"),
                                                builder.string(" in the spec's event data"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "event_interface",
                                        host_call(
                                            builder,
                                            "host_event_interface",
                                            builder.record(
                                                builder.entry("table", argument(builder, "table")),
                                                builder.entry("event", builder.use("event_name")),
                                            ),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.equal(builder.use("event_interface"), builder.string("")),
                                        _signature_error(
                                            builder,
                                            builder.concatenate(
                                                builder.string("the interfaces declared for event type "),
                                                builder.use("event_name"),
                                                builder.string(" meet nowhere"),
                                            ),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("event"), "on"), target_builder.bool_true(builder)
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("event"), "interface"), builder.use("event_interface")
                                    ),
                                ),
                            ),
                            builder.entry("none", builder.sequence()),
                        ),
                        builder.foreach(
                            builder.call_method(builder.use("callback_operation"), "args", builder.tuple()),
                            "argument",
                            builder.sequence(
                                builder.if_only(
                                    builder.call_method(builder.use("argument"), "variadic", builder.tuple()),
                                    _signature_error(
                                        builder,
                                        builder.concatenate(
                                            builder.string("variadic callback argument "),
                                            builder.call_method(builder.use("argument"), "name", builder.tuple()),
                                            builder.string(" is not supported"),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "callback_parameter",
                                    host_call(
                                        builder,
                                        "host_parameter",
                                        builder.record(
                                            builder.entry("table", argument(builder, "table")),
                                            builder.entry(
                                                "type",
                                                builder.call_method(builder.use("argument"), "type", builder.tuple()),
                                            ),
                                            builder.entry(
                                                "optional",
                                                builder.call_method(
                                                    builder.use("argument"), "optional", builder.tuple()
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.if_else(
                                    and_bool(
                                        builder,
                                        builder.field(builder.use("event"), "on"),
                                        builder.equal(builder.field(builder.use("event"), "index"), builder.int_of(0)),
                                    ),
                                    builder.sequence(
                                        builder.if_only(
                                            builder.not_(
                                                and_bool(
                                                    builder,
                                                    variant_is(
                                                        builder,
                                                        builder.call_method(
                                                            builder.use("callback_parameter"), "kind", builder.tuple()
                                                        ),
                                                        "handle",
                                                    ),
                                                    host_call(
                                                        builder,
                                                        "host_ancestor",
                                                        builder.record(
                                                            builder.entry("table", argument(builder, "table")),
                                                            builder.entry(
                                                                "interface",
                                                                builder.field(builder.use("event"), "interface"),
                                                            ),
                                                            builder.entry(
                                                                "of",
                                                                builder.call_method(
                                                                    builder.use("callback_parameter"),
                                                                    "interface",
                                                                    builder.tuple(),
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                )
                                            ),
                                            _signature_error(
                                                builder,
                                                builder.concatenate(
                                                    builder.string("callback "),
                                                    argument(builder, "interface"),
                                                    builder.string(" does not take the event's interface "),
                                                    builder.field(builder.use("event"), "interface"),
                                                ),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("callback_arguments"),
                                            construct(
                                                builder,
                                                "idl_parameter",
                                                builder.entry(
                                                    "optional",
                                                    builder.call_method(
                                                        builder.use("callback_parameter"), "optional", builder.tuple()
                                                    ),
                                                ),
                                                builder.entry(
                                                    "nullable",
                                                    builder.call_method(
                                                        builder.use("callback_parameter"), "nullable", builder.tuple()
                                                    ),
                                                ),
                                                builder.entry(
                                                    "kind",
                                                    builder.call_method(
                                                        builder.use("callback_parameter"), "kind", builder.tuple()
                                                    ),
                                                ),
                                                builder.entry(
                                                    "interface",
                                                    builder.option_some(
                                                        string_type(builder),
                                                        builder.field(builder.use("event"), "interface"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    push(builder, builder.use("callback_arguments"), builder.use("callback_parameter")),
                                ),
                                builder.increment(builder.field(builder.use("event"), "index")),
                            ),
                        ),
                        builder.if_only(
                            and_bool(
                                builder,
                                builder.field(builder.use("event"), "on"),
                                builder.equal(builder.field(builder.use("event"), "index"), builder.int_of(0)),
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(
                                    builder.string("callback "),
                                    argument(builder, "interface"),
                                    builder.string(" takes no event"),
                                ),
                            ),
                        ),
                        builder.let(
                            "callback_abi_return",
                            host_call(
                                builder,
                                "host_abi_return",
                                builder.record(
                                    builder.entry("table", argument(builder, "table")),
                                    builder.entry(
                                        "type",
                                        builder.call_method(builder.use("callback_operation"), "type", builder.tuple()),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "callback_return"),
                            builder.field(builder.use("callback_abi_return"), "kind"),
                        ),
                        _signature_leave(builder),
                    ),
                ),
                # The member kinds: the member's name (its overload index split off), `constructor` for a constructor.
                builder.let(
                    "member_name", _some_string(builder, argument(builder, "member"), "member hook without a member")
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "intrinsic"),
                    builder.sequence(*_intrinsic_signatures(builder)),
                ),
                builder.let("split", host_call(builder, "host_split_overload", builder.use("member_name"))),
                builder.let(
                    "base_name", builder.record(builder.entry("value", builder.field(builder.use("split"), "base")))
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "ctor"),
                    builder.sequence(
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "member"),
                            builder.option_some(string_type(builder), builder.string_constant("constructor")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("base_name"), "value"), builder.string_constant("constructor")
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "base"),
                    builder.option_some(string_type(builder), builder.field(builder.use("base_name"), "value")),
                ),
                builder.let(
                    "member_kind",
                    builder.if_else(
                        variant_is(builder, argument(builder, "kind"), "op"),
                        builder.string_constant("op"),
                        builder.if_else(
                            variant_is(builder, argument(builder, "kind"), "ctor"),
                            builder.string_constant("ctor"),
                            builder.string_constant("attr"),
                        ),
                    ),
                ),
                builder.let(
                    "found",
                    host_call(
                        builder,
                        "host_find",
                        builder.record(
                            builder.entry("table", argument(builder, "table")),
                            builder.entry("interface", argument(builder, "interface")),
                            builder.entry("member", builder.field(builder.use("base_name"), "value")),
                            builder.entry("kind", builder.use("member_kind")),
                            builder.entry("index", builder.field(builder.use("split"), "index")),
                        ),
                    ),
                ),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.not_(builder.call_method(builder.use("found"), "found", builder.tuple())),
                        builder.module_builder.operator_gt(
                            builder.call_method(builder.use("found"), "count", builder.tuple()), number(builder, 1)
                        ),
                    ),
                    _signature_error(
                        builder,
                        builder.concatenate(
                            to_string(builder, builder.call_method(builder.use("found"), "count", builder.tuple())),
                            builder.string(" overloads of "),
                            builder.field(builder.use("base_name"), "value"),
                            builder.string(" on "),
                            builder.call_method(builder.use("found"), "interface", builder.tuple()),
                            builder.string("; select one as "),
                            builder.field(builder.use("base_name"), "value"),
                            builder.string("#<index> (declaration order from 0)"),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.call_method(builder.use("found"), "found", builder.tuple())),
                    _signature_error(
                        builder,
                        builder.concatenate(
                            builder.string("no "),
                            builder.use("member_kind"),
                            builder.string(" "),
                            builder.use("member_name"),
                            builder.string(" on "),
                            argument(builder, "interface"),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("state"), "interface"),
                    builder.call_method(builder.use("found"), "interface", builder.tuple()),
                ),
                builder.let("member", builder.call_method(builder.use("found"), "member", builder.tuple())),
                builder.if_only(
                    and_bool(
                        builder,
                        variant_is(builder, argument(builder, "kind"), "set"),
                        builder.call_method(builder.use("member"), "readonly", builder.tuple()),
                    ),
                    _signature_error(
                        builder, builder.concatenate(builder.string("readonly attribute "), builder.use("member_name"))
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        or_bool(
                            builder,
                            variant_is(builder, argument(builder, "kind"), "ctor"),
                            builder.call_method(builder.use("member"), "static_", builder.tuple()),
                        )
                    ),
                    builder.module_builder.set(builder.field(builder.use("state"), "self"), builder.boolean(True)),
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "op", "ctor"),
                    builder.foreach(
                        builder.call_method(builder.use("member"), "args", builder.tuple()),
                        "argument",
                        builder.sequence(
                            builder.if_only(
                                builder.call_method(builder.use("argument"), "variadic", builder.tuple()),
                                _signature_error(
                                    builder,
                                    builder.concatenate(
                                        builder.string("variadic argument "),
                                        builder.call_method(builder.use("argument"), "name", builder.tuple()),
                                        builder.string(" is not supported"),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("args"),
                                host_call(
                                    builder,
                                    "host_parameter",
                                    builder.record(
                                        builder.entry("table", argument(builder, "table")),
                                        builder.entry(
                                            "type",
                                            builder.call_method(builder.use("argument"), "type", builder.tuple()),
                                        ),
                                        builder.entry(
                                            "optional",
                                            builder.call_method(builder.use("argument"), "optional", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "set"),
                    push(
                        builder,
                        builder.use("args"),
                        host_call(
                            builder,
                            "host_parameter",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry(
                                    "type", builder.call_method(builder.use("member"), "type", builder.tuple())
                                ),
                                builder.entry("optional", builder.boolean(False)),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "ctor"),
                    builder.sequence(
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_kind"), lowered_type_kind(builder, "handle")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_interface"),
                            builder.option_some(string_type(builder), argument(builder, "interface")),
                        ),
                    ),
                ),
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), "op", "get"),
                    builder.sequence(
                        builder.let(
                            "abi_return",
                            host_call(
                                builder,
                                "host_abi_return",
                                builder.record(
                                    builder.entry("table", argument(builder, "table")),
                                    builder.entry(
                                        "type", builder.call_method(builder.use("member"), "type", builder.tuple())
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.field(builder.use("abi_return"), "out"),
                            builder.module_builder.set(
                                builder.field(builder.use("state"), "return_out"), builder.boolean(True)
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_kind"),
                            builder.field(builder.use("abi_return"), "kind"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "return_interface"),
                            builder.field(builder.use("abi_return"), "interface"),
                        ),
                    ),
                ),
                builder.if_only(
                    variant_is(builder, builder.field(builder.use("state"), "return_kind"), "buf"),
                    _signature_error(
                        builder,
                        builder.concatenate(
                            builder.string("buffer-typed return of "), builder.field(builder.use("base_name"), "value")
                        ),
                    ),
                ),
            ),
            builder.return_(_signature_of(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_signature_name",
        body(
            builder,
            builder.if_only(
                builder.equal(argument(builder, "name"), builder.string("global")),
                return_method(
                    builder,
                    _signature_call(
                        builder, builder.string_constant(""), builder.option_none(string_type(builder)), "global"
                    ),
                ),
            ),
            *[
                builder.if_only(
                    builder.equal(argument(builder, "name"), builder.string(name)),
                    return_method(
                        builder,
                        _signature_call(
                            builder,
                            builder.string_constant(""),
                            builder.option_some(string_type(builder), builder.string_constant(name)),
                            "intrinsic",
                        ),
                    ),
                )
                for name in INTRINSICS
            ],
            builder.let(
                "state",
                builder.record(
                    builder.entry("dot", builder.int_of(0)),
                    builder.entry("before_dot", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("after_dot", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("after_dot_count", builder.int_of(0)),
                    builder.entry("last", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), argument(builder, "name")),
                "byte",
                builder.sequence(
                    builder.let("byte_value", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("state"), "dot"), number(builder, 0)),
                            _byte_is(builder, builder.use("byte_value"), "."),
                        ),
                        builder.module_builder.set(builder.field(builder.use("state"), "dot"), builder.int_of(1)),
                        builder.if_else(
                            builder.equal(builder.field(builder.use("state"), "dot"), number(builder, 0)),
                            push(builder, builder.field(builder.use("state"), "before_dot"), builder.use("byte")),
                            builder.sequence(
                                push(builder, builder.field(builder.use("state"), "after_dot"), builder.use("byte")),
                                builder.increment(builder.field(builder.use("state"), "after_dot_count")),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "last"), builder.use("byte_value")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("state"), "dot"), number(builder, 0)),
                builder.module_builder.panic(
                    builder.concatenate(builder.string("webidl: malformed import name "), argument(builder, "name"))
                ),
            ),
            builder.let("set", _byte_is(builder, builder.field(builder.use("state"), "last"), "=")),
            builder.let("member_bytes", builder.list_new(builder.module_builder.types_byte())),
            builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.field(builder.use("state"), "after_dot"),
                "byte",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.not_(builder.use("set")),
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("index"), "value"),
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("state"), "after_dot_count"), number(builder, 1)
                                ),
                            ),
                        ),
                        push(builder, builder.use("member_bytes"), builder.use("byte")),
                    ),
                    builder.increment(builder.field(builder.use("index"), "value")),
                ),
            ),
            builder.let("interface", _utf8(builder, builder.field(builder.use("state"), "before_dot"))),
            builder.let("member_text", _utf8(builder, builder.use("member_bytes"))),
            # a callback: `<callback>` then the event type of a listener for one (none: any event)
            builder.let(
                "callback_prefix", builder.call(builder.module_builder.eval_str_utf8(), builder.string(CALLBACK_MEMBER))
            ),
            builder.let(
                "callback_match",
                builder.record(
                    builder.entry("matches", target_builder.bool_true(builder)),
                    builder.entry("index", builder.int_of(0)),
                ),
            ),
            builder.let("callback_rest", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use("member_bytes"),
                "byte",
                builder.sequence(
                    builder.if_else(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("callback_match"), "index"),
                            builder.field(builder.use("callback_prefix"), "len"),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("byte"),
                                    builder.call_method(
                                        builder.use("callback_prefix"),
                                        "get",
                                        builder.field(builder.use("callback_match"), "index"),
                                    ),
                                )
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("callback_match"), "matches"), bool_false(builder)
                            ),
                        ),
                        push(builder, builder.use("callback_rest"), builder.use("byte")),
                    ),
                    builder.increment(builder.field(builder.use("callback_match"), "index")),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.field(builder.use("callback_match"), "matches"),
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("callback_match"), "index"),
                        builder.field(builder.use("callback_prefix"), "len"),
                    ),
                ),
                return_method(
                    builder,
                    _signature_call(
                        builder,
                        builder.use("interface"),
                        builder.if_else(
                            builder.equal(builder.field(builder.use("callback_rest"), "len"), builder.int_of(0)),
                            builder.option_none(string_type(builder)),
                            builder.option_some(string_type(builder), _utf8(builder, builder.use("callback_rest"))),
                        ),
                        "callback",
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("member_text"), builder.string(CAST_MEMBER)),
                return_method(
                    builder,
                    _signature_call(
                        builder, builder.use("interface"), builder.option_none(string_type(builder)), "cast"
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("member_text"), builder.string(CAST_REF_MEMBER)),
                return_method(
                    builder,
                    _signature_call(
                        builder, builder.use("interface"), builder.option_none(string_type(builder)), "cast_ref"
                    ),
                ),
            ),
            builder.let("member", builder.option_some(string_type(builder), builder.use("member_text"))),
            builder.if_only(
                builder.use("set"),
                return_method(
                    builder, _signature_call(builder, builder.use("interface"), builder.use("member"), "set")
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("member_text"), builder.string("constructor")),
                return_method(
                    builder, _signature_call(builder, builder.use("interface"), builder.use("member"), "ctor")
                ),
            ),
            builder.let("operation", _signature_call(builder, builder.use("interface"), builder.use("member"), "op")),
            builder.if_only(
                builder.call_method(builder.use("operation"), "ok", builder.tuple()),
                return_method(builder, builder.use("operation")),
            ),
            builder.return_(_signature_call(builder, builder.use("interface"), builder.use("member"), "get")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_mangle",
        body(
            builder,
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "callback"),
                return_method(
                    builder,
                    builder.concatenate(
                        argument(builder, "interface"),
                        builder.string("." + CALLBACK_MEMBER),
                        builder.match_of(
                            argument(builder, "member"),
                            "__event",
                            None,
                            builder.entry("some", builder.use("__event")),
                            builder.entry("none", builder.string_constant("")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "cast"),
                return_method(
                    builder, builder.concatenate(argument(builder, "interface"), builder.string("." + CAST_MEMBER))
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "cast_ref"),
                return_method(
                    builder, builder.concatenate(argument(builder, "interface"), builder.string("." + CAST_REF_MEMBER))
                ),
            ),
            builder.let(
                "member_name",
                _some_string(builder, argument(builder, "member"), "import name of a member hook without a member"),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "intrinsic"),
                return_method(builder, builder.use("member_name")),
            ),
            builder.return_(
                builder.concatenate(
                    argument(builder, "interface"),
                    builder.string("."),
                    builder.use("member_name"),
                    builder.if_else(
                        variant_is(builder, argument(builder, "kind"), "set"),
                        builder.string_constant("="),
                        builder.string_constant(""),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_table",
        body(
            builder,
            builder.let(
                "definitions", builder.map_new(string_type(builder), lowered_object_type(builder, "idl_definition"))
            ),
            builder.let("typedefs", builder.map_new(string_type(builder), lowered_object_type(builder, "idl_type"))),
            builder.let("kind", builder.record(builder.entry("value", builder.string_constant("")))),
            builder.foreach(
                argument(builder, "definitions"),
                "definition",
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("kind"), "value"),
                        builder.call_method(builder.use("definition"), "kind", builder.tuple()),
                    ),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("kind"), "value"), builder.string("typedef")),
                        builder.call_method(
                            builder.use("typedefs"),
                            "put",
                            builder.tuple(
                                builder.call_method(builder.use("definition"), "name", builder.tuple()),
                                builder.call_method(builder.use("definition"), "type", builder.tuple()),
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(
                                builder.equal(builder.field(builder.use("kind"), "value"), builder.string("typedef"))
                            ),
                            and_bool(
                                builder,
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("kind"), "value"), builder.string("includes")
                                    )
                                ),
                                builder.not_(
                                    builder.call_method(builder.use("definition"), "partial", builder.tuple())
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.use("definitions"),
                            "put",
                            builder.tuple(
                                builder.call_method(builder.use("definition"), "name", builder.tuple()),
                                builder.use("definition"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                argument(builder, "definitions"),
                "definition",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.call_method(builder.use("definition"), "partial", builder.tuple()),
                        host_call(
                            builder,
                            "host_has",
                            builder.record(
                                builder.entry("definitions", builder.use("definitions")),
                                builder.entry(
                                    "name", builder.call_method(builder.use("definition"), "name", builder.tuple())
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("definition"), "members", builder.tuple()),
                        "member",
                        push(
                            builder,
                            builder.call_method(
                                builder.call_method(
                                    builder.use("definitions"),
                                    "get",
                                    builder.call_method(builder.use("definition"), "name", builder.tuple()),
                                ),
                                "members",
                                builder.tuple(),
                            ),
                            builder.use("member"),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                argument(builder, "definitions"),
                "definition",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("definition"), "kind", builder.tuple()),
                            builder.string("includes"),
                        ),
                        and_bool(
                            builder,
                            host_call(
                                builder,
                                "host_has",
                                builder.record(
                                    builder.entry("definitions", builder.use("definitions")),
                                    builder.entry(
                                        "name", builder.call_method(builder.use("definition"), "name", builder.tuple())
                                    ),
                                ),
                            ),
                            host_call(
                                builder,
                                "host_has",
                                builder.record(
                                    builder.entry("definitions", builder.use("definitions")),
                                    builder.entry(
                                        "name",
                                        builder.call_method(builder.use("definition"), "parent", builder.tuple()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(
                            builder.call_method(
                                builder.use("definitions"),
                                "get",
                                builder.call_method(builder.use("definition"), "parent", builder.tuple()),
                            ),
                            "members",
                            builder.tuple(),
                        ),
                        "member",
                        push(
                            builder,
                            builder.call_method(
                                builder.call_method(
                                    builder.use("definitions"),
                                    "get",
                                    builder.call_method(builder.use("definition"), "name", builder.tuple()),
                                ),
                                "members",
                                builder.tuple(),
                            ),
                            builder.use("member"),
                        ),
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "idl_table",
                    builder.entry("definitions", builder.use("definitions")),
                    builder.entry("typedefs", builder.use("typedefs")),
                    builder.entry("events", argument(builder, "events")),
                )
            ),
        ),
    )

    out.append(builder.finish(builder.use("definer")))
    definitions = []
    definitions.append(builder.entry("parse", builder.use("host_parse")))
    definitions.append(builder.entry("table", builder.use("host_table")))
    definitions.append(builder.entry("events", builder.use("host_events")))
    for function_name in [
        "has",
        "resolve",
        "kind",
        "abi_return",
        "find",
        "mangle",
        "signature",
        "signature_name",
        "const_value",
        "ancestor",
        "ancestors",
    ]:
        definitions.append(builder.entry(function_name, builder.use("host_" + function_name)))
    for exported_object in [
        "idl_type",
        "idl_argument",
        "idl_member",
        "idl_definition",
        "idl_table",
        "idl_found",
        "idl_parameter",
        "idl_signature",
    ]:
        definitions.append(builder.entry(exported_object + "_type", object_type(builder, exported_object)))
    definitions.append(builder.entry("type_kind_type", type_kind_type(builder)))
    definitions.append(builder.entry("hook_kind_type", hook_kind_type(builder)))
    for name in KIND_VARIANTS:
        definitions.append(builder.entry(name, builder.use(name)))
    out.append(builder.return_(builder.record(*definitions)))
    if part == "types":
        return out

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_out = []
    host_out.append(builder.let("type_stage", builder.import_local("type_stage", TYPES_FILE)))
    # Every spec file is read by one const function, called per file.
    source_reads.block(
        builder,
        host_out,
        [
            (
                "spec",
                source_reads.git(
                    builder, SPEC_REPO, SPEC_COMMIT, lambda: builder.list_type(builder.module_builder.types_byte())
                ),
            )
        ],
    )
    texts = []
    for file in SPEC_FILES:
        texts.append(_utf8(builder, source_reads.read(builder, "spec", builder.string("ed/idl/" + file))))
        texts.append(builder.string("\n"))
    host_out.append(builder.let("text", builder.concatenate(*texts)))
    host_out.append(
        builder.let(
            "spec_definitions", builder.call(builder.field(builder.use("type_stage"), "parse"), builder.use("text"))
        )
    )
    host_out.append(
        builder.let(
            "event_declarations",
            builder.call(builder.field(builder.use("type_stage"), "events"), _event_reads(builder)),
        )
    )
    host_out.append(
        builder.let(
            "spec",
            builder.call(
                builder.field(builder.use("type_stage"), "table"),
                builder.record(
                    builder.entry("definitions", builder.use("spec_definitions")),
                    builder.entry("events", builder.use("event_declarations")),
                ),
            ),
        )
    )
    names = [
        "parse",
        "table",
        "has",
        "resolve",
        "kind",
        "abi_return",
        "find",
        "mangle",
        "signature",
        "signature_name",
        "const_value",
        "ancestor",
        "ancestors",
        "idl_type_type",
        "idl_argument_type",
        "idl_member_type",
        "idl_definition_type",
        "idl_table_type",
        "idl_found_type",
        "idl_parameter_type",
        "idl_signature_type",
        "type_kind_type",
        "hook_kind_type",
        *KIND_VARIANTS,
    ]
    host_exports = []
    for name in names:
        host_exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    host_exports.append(builder.entry("spec_definitions", builder.use("spec_definitions")))
    host_exports.append(builder.entry("spec", builder.use("spec")))
    host_out.append(builder.return_(builder.record(*host_exports)))
    if part == "host":
        return host_out

    top = []
    top.append(builder.let("stage", builder.import_local("stage", HOST_FILE)))
    exports = []
    for name in names:
        exports.append(builder.entry(name, builder.field(builder.use("stage"), name)))
    exports.append(builder.entry("spec_definitions", builder.field(builder.use("stage"), "spec_definitions")))
    exports.append(builder.entry("spec", builder.field(builder.use("stage"), "spec")))
    top.append(builder.return_(builder.record(*exports)))
    return top
