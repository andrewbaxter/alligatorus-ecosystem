"""webidl.atz: WebIDL spec parser, definition table, and the shared `sig` ABI over it.

A signature names the interface of every handle it carries: `iparam.iface` for a handle-kinded parameter and
`isig.ret_iface` for a handle-kinded return (the interface definition's name, none for any handle: unions, mixins,
callbacks and strings handed over as handles); `ancestor({table, iface, of})` is the spec's inheritance (`parent`
chain, "" above all), which the wasm side turns into handle upcasts; the `cast` kind is the checked downcast (any handle
to a new handle of the interface, none when its object does not implement it), `cast_ref` its borrow form (any handle
to whether its object implements the interface: the wasm side borrows the same handle as the interface's). A
`callback` hook whose member is an event type (`{iface: "EventListener", member: "pointerdown"}`) is a listener for
that event: its event argument is typed as the event's static interface, the meet (`h_event_iface`: the nearest
common ancestor along `parent`) of every interface webref's event data (`ed/events`, every spec at `SPEC_COMMIT`)
declares for the type, a declaration naming no interface or one outside the table meeting at `Event`; an event type
the data lacks, or one whose declarations meet nowhere, is an error. The JS side checks the argument (a synthetic
`dispatchEvent` of another interface under the type throws a TypeError before reaching wasm: webidl-js.atz)."""

from .. import target_mb
from ..core import values
from ..target_mb import (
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
        "__s",
        None,
        builder.entry("some", builder.use("__s")),
        builder.entry("none", builder.module_builder.panic(builder.string("webidl: " + what))),
    )


# Imports beside the spec's members, the `intrinsic` kind: name -> (parameter kinds, result kind). `string_len(h)`
# is a string handle's UTF-8 length and `string_copy(h, ptr, len)` writes its UTF-8 bytes; `seq_len(h)` is a
# sequence handle's length and `seq_get(h, i)` an owned handle of its element `i`; `sin`, `cos`, `atan2(y, x)`,
# `exp`, `log` and `pow(x, y)` are ECMAScript's `Math` functions
# (ECMAScript `Number(text)`); `handle_dup(h)` is a new owned handle of the object `h` names (a holder that must
# outlive the handle it was given keeps one of its own); `handle_count()` is the number of live handles (a leak
# check: it returns to what it was once everything made since is dropped).
# The abi type kinds (`tkind`, a closed union in webidl.atz): what a parameter, a result or a callback result is at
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
# The hook kinds (`mkind`, a closed union in webidl.atz): what a webidl import does (webidl-llvm.atz's hooks).
HOOK_KINDS_ALL = ["op", "get", "set", "ctor", "const", "callback", "cast", "cast_ref", "global", "intrinsic"]
# The variant constructors webidl.atz exports: `tk_<kind>` and `mk_<kind>`, each called with `()`.
KIND_VARIANTS = ["tk_" + name for name in TYPE_KINDS] + ["mk_" + name for name in HOOK_KINDS_ALL]


def kind_equal(builder, mine, theirs, names):
    """Whether two kind values of the same union (its variants `names`) are the same variant."""
    return builder.match_of(
        mine, "__k", None, *[builder.entry(name, variant_is(builder, theirs, name)) for name in names]
    )


def kind_name(builder, kind, names):
    """The variant name of the kind value `kind` (one of the union's variants `names`: `TKINDS` or `MKINDS`)."""
    return builder.match_of(kind, "__k", None, *[builder.entry(name, builder.string_constant(name)) for name in names])


def type_kind_type(builder):
    return builder.field(builder.use("tkind_u"), "type")


def hook_kind_type(builder):
    return builder.field(builder.use("mkind_u"), "type")


def lowered_type_kind(builder, name):
    """In a staged body of webidl.atz: the `tkind` value `name`."""
    return builder.call(builder.lower_use("tk_" + name), builder.tuple())


def lowered_hook_kind(builder, name):
    """In a staged body of webidl.atz: the `mkind` value `name`."""
    return builder.call(builder.lower_use("mk_" + name), builder.tuple())


def type_kind_slot(builder, name):
    """In a staged body of webidl.atz: the initial `tkind` value `name` of a record component assigned later (the
    component's type is its initializer's: the whole union, declared here, since a component is not narrowed as a
    binding is)."""
    return builder.module_builder.as_(lowered_type_kind(builder, name), builder.lower(type_kind_type(builder)))


INTRINSICS = {
    "handle_dup": (["handle"], "handle"),
    "handle_count": ([], "u32"),
    "string_len": (["handle"], "u32"),
    "string_copy": (["handle", "str"], "void"),
    "seq_len": (["handle"], "u32"),
    "seq_get": (["handle", "u32"], "handle"),
    "sin": (["f64"], "f64"),
    "cos": (["f64"], "f64"),
    "atan2": (["f64", "f64"], "f64"),
    "exp": (["f64"], "f64"),
    "log": (["f64"], "f64"),
    "pow": (["f64", "f64"], "f64"),
}

# A callback hook's boundary parameters: the owned callback's `(call, object, destroy)` triple (closure-llvm.atz's
# `callback_of`), three i32s (webidl-llvm.atz types them as the call's function pointer, the object pointer and the
# destroy's function pointer; webidl-js.atz calls the destroy when the callback's handle is released).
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
# the interfaces the specs declare for each event type, met into its static type (`itable.events`).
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
    return target_mb.function_definition(builder, out, "webidl", name, argument_type, return_type)


def _function_implementation_void(builder, out, name, body_expression):
    signature = builder.function_signatures.pop(name)
    out.append(
        builder.function_implementation(
            builder.use(name + "_b"),
            signature[0],
            builder.option_type_none(),
            signature[2],
            builder.stage(body_expression),
        )
    )


def _token_stream_type(builder):
    return object_type(builder, "lex")


def _cursor_type(builder):
    return object_type(builder, "cur")


def _token_stream_cursor_type(builder):
    return builder.record(
        builder.entry("lex", _token_stream_type(builder)), builder.entry("cur", _cursor_type(builder))
    )


def _token_stream_cursor_arguments(builder, *extra):
    return builder.record(
        builder.entry("lex", argument(builder, "lex")), builder.entry("cur", argument(builder, "cur")), *extra
    )


def _peek(builder):
    return host_call(builder, "h_peek", _token_stream_cursor_arguments(builder))


def _next(builder):
    return host_call(builder, "h_next", _token_stream_cursor_arguments(builder))


def _next_text(builder):
    return builder.call_method(_next(builder), "text", builder.tuple())


def _accept(builder, text):
    return host_call(
        builder, "h_accept", _token_stream_cursor_arguments(builder, builder.entry("text", builder.string(text)))
    )


def _expect(builder, text):
    return host_call(
        builder, "h_expect", _token_stream_cursor_arguments(builder, builder.entry("text", builder.string(text)))
    )


def _skip_balanced(builder, close):
    return host_call(
        builder,
        "h_skip_balanced",
        _token_stream_cursor_arguments(builder, builder.entry("close", builder.string(close))),
    )


def _parse_type(builder):
    return host_call(builder, "h_type", _token_stream_cursor_arguments(builder))


def _byte_is(builder, value, character):
    return builder.equal(value, number(builder, ord(character)))


def _signature_of(builder):
    return construct(
        builder,
        "isig",
        builder.entry("ok", builder.field(builder.use("st"), "ok")),
        builder.entry("err", builder.field(builder.use("st"), "err")),
        builder.entry("iface", builder.field(builder.use("st"), "iface")),
        builder.entry("member", builder.field(builder.use("st"), "member")),
        builder.entry("base", builder.field(builder.use("st"), "base")),
        builder.entry("kind", argument(builder, "kind")),
        builder.entry("self", builder.field(builder.use("st"), "self")),
        builder.entry("args", builder.use("args")),
        builder.entry("ret_out", builder.field(builder.use("st"), "ret_out")),
        builder.entry("ret_kind", builder.field(builder.use("st"), "ret_kind")),
        builder.entry("ret_iface", builder.field(builder.use("st"), "ret_iface")),
        builder.entry("cb_args", builder.use("cb_args")),
        builder.entry("cb_ret", builder.field(builder.use("st"), "cb_ret")),
    )


def _intrinsic_signatures(builder):
    """In `h_sig`, kind `intrinsic`: the signature of the intrinsic `member` (`INTRINSICS`), handles of any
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
                        "iparam",
                        builder.entry("optional", builder.boolean(False)),
                        builder.entry("nullable", builder.boolean(False)),
                        builder.entry("kind", lowered_type_kind(builder, kind)),
                        builder.entry("iface", builder.option_none(string_type(builder))),
                    ),
                )
            )
        out.append(
            builder.if_only(
                builder.equal(builder.use("mname"), builder.string(name)),
                builder.sequence(
                    *pushes,
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, result)
                    ),
                    return_method(builder, _signature_of(builder)),
                ),
            )
        )
    out.append(_signature_error(builder, builder.concatenate(builder.string("no intrinsic "), builder.use("mname"))))
    return out


def _signature_error(builder, message):
    return builder.sequence(
        builder.module_builder.set(builder.field(builder.use("st"), "ok"), builder.boolean(False)),
        builder.module_builder.set(builder.field(builder.use("st"), "err"), message),
        return_method(builder, _signature_of(builder)),
    )


def _signature_call(builder, interface, member, kind):
    return host_call(
        builder,
        "h_sig",
        builder.record(
            builder.entry("table", argument(builder, "table")),
            builder.entry("iface", interface),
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
        "__s",
        None,
        builder.entry("some", builder.use("__s")),
        builder.entry("none", builder.module_builder.panic(builder.string("webidl: spec text is not valid UTF-8"))),
    )


def _event_interface_body(builder):
    """`h_event_iface({table, event})`: the static interface of the event type `event` (a key of `table.events`, the
    spec's event data: the interfaces every spec declares for it, "" for a declaration naming none), the nearest
    interface every declared one is or inherits from (the meet along `parent`); "" when they meet nowhere. Every event
    is an `Event`: a declaration naming no interface, or one the table lacks, is only known to be one (it meets at
    `Event`)."""

    def cell():
        return builder.field(builder.use("common"), "v")

    def definitions():
        return builder.call_method(argument(builder, "table"), "defs", builder.tuple())

    return body(
        builder,
        builder.let(
            "common",
            builder.record(
                builder.entry("v", builder.list_new(string_type(builder))),
                builder.entry("first", target_mb.bool_true(builder)),
            ),
        ),
        builder.foreach(
            builder.call_method(
                builder.call_method(argument(builder, "table"), "events", builder.tuple()),
                "get",
                argument(builder, "event"),
            ),
            "di",
            builder.sequence(
                # the declared interface and the ones it inherits from, nearest first
                builder.let("chain", builder.list_new(string_type(builder))),
                builder.let("cur", builder.record(builder.entry("v", builder.use("di")))),
                builder.if_else(
                    builder.call_method(definitions(), "has", builder.use("di")),
                    builder.module_builder.labeled(
                        "walk",
                        builder.module_builder.loop(
                            builder.sequence(
                                push(builder, builder.use("chain"), builder.field(builder.use("cur"), "v")),
                                builder.let(
                                    "par",
                                    builder.call_method(
                                        builder.call_method(
                                            definitions(), "get", builder.field(builder.use("cur"), "v")
                                        ),
                                        "parent",
                                        builder.tuple(),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(builder.call_method(definitions(), "has", builder.use("par"))),
                                    builder.module_builder.return_label("walk"),
                                ),
                                builder.module_builder.set(builder.field(builder.use("cur"), "v"), builder.use("par")),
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
                            "ci",
                            builder.sequence(
                                builder.let("inc", builder.record(builder.entry("v", bool_false(builder)))),
                                builder.foreach(
                                    builder.use("chain"),
                                    "hi",
                                    builder.if_only(
                                        builder.equal(builder.use("hi"), builder.use("ci")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("inc"), "v"), target_mb.bool_true(builder)
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.field(builder.use("inc"), "v"),
                                    push(builder, builder.use("kept"), builder.use("ci")),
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
    """The bytes of every file of the spec's event data (`SPEC_EVENT_FILES`), in order: `h_events`'s argument."""
    byte_list = builder.list_type(builder.module_builder.types_byte())
    reads = []
    for file in SPEC_EVENT_FILES:
        reads.append(
            builder.sequence(
                builder.let("f", builder.field(builder.import_git("w", SPEC_REPO, SPEC_COMMIT), "ed", "events", file)),
                builder.return_(
                    builder.module_builder.as_(
                        builder.call_method(
                            builder.use("f"),
                            "read",
                            builder.record(
                                builder.entry("offset", builder.int_of(0)),
                                builder.entry("len", builder.field(builder.use("f"), "len")),
                            ),
                        ),
                        byte_list,
                    )
                ),
            )
        )
    return builder.list_new(byte_list, *reads)


def _events_body(builder):
    """`h_events(files)`: every event type of the spec's event data (`files`, each file's bytes, parsed with
    json-dynamic.atz's parser) -> the interface of each of its declarations, in file order ("" for one naming
    none). A compiled function, like `h_parse`: evaluated at the module's level the walk was most of the module's
    compile. The walk: depth 1 a file's document, 2 its `events` array, 3 an event (its `type` and `interface`
    strings)."""

    def state(field):
        return builder.field(builder.use("est"), field)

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
                builder.equal(state("ty"), builder.string("")),
                builder.module_builder.panic(builder.string("webidl: an event of the spec's event data has no type")),
            ),
            builder.let(
                "ifaces",
                builder.if_else(
                    builder.call_method(builder.use("decls"), "has", state("ty")),
                    builder.call_method(builder.use("decls"), "get", state("ty")),
                    builder.list_new(string_type(builder)),
                ),
            ),
            push(builder, builder.use("ifaces"), state("iface")),
            builder.call_method(builder.use("decls"), "put", builder.tuple(state("ty"), builder.use("ifaces"))),
        ),
    )

    def json_dynamic_constructor(object_name):
        return builder.lower(builder.field(builder.use("jd"), object_name, "new"))

    return body(
        builder,
        builder.let("decls", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
        builder.foreach(
            builder.use("arg"),
            "efile",
            builder.sequence(
                builder.let(
                    "ejp",
                    builder.call(
                        json_dynamic_constructor("parser"),
                        builder.call(
                            json_dynamic_constructor("reader"),
                            builder.record(
                                builder.entry("bytes", target_mb.unsigned_bytes(builder, builder.use("efile"))),
                                builder.entry("pos", builder.int_of(0)),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "est",
                    builder.record(
                        builder.entry("depth", builder.int_of(0)),
                        builder.entry("section", builder.string_constant("")),
                        builder.entry("key3", builder.string_constant("")),
                        builder.entry("ty", builder.string_constant("")),
                        builder.entry("iface", builder.string_constant("")),
                    ),
                ),
                builder.module_builder.labeled(
                    "edoc",
                    builder.module_builder.loop(
                        builder.match_of(
                            builder.call_method(builder.use("ejp"), "next", builder.tuple()),
                            "ev",
                            builder.sequence(),
                            builder.entry("end", builder.module_builder.return_label("edoc")),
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
                                            builder.module_builder.set(state("ty"), builder.string_constant("")),
                                            builder.module_builder.set(state("iface"), builder.string_constant("")),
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
                                    builder.let("kk", target_mb.unsigned_string(builder, builder.use("ev"), "webidl")),
                                    builder.if_only(
                                        depth_is(1), builder.module_builder.set(state("section"), builder.use("kk"))
                                    ),
                                    builder.if_only(
                                        depth_is(3), builder.module_builder.set(state("key3"), builder.use("kk"))
                                    ),
                                ),
                            ),
                            builder.entry(
                                "string",
                                builder.if_only(
                                    depth_is(3),
                                    builder.sequence(
                                        builder.let(
                                            "sv", target_mb.unsigned_string(builder, builder.use("ev"), "webidl")
                                        ),
                                        builder.if_only(
                                            builder.equal(state("key3"), builder.string("type")),
                                            builder.module_builder.set(state("ty"), builder.use("sv")),
                                        ),
                                        builder.if_only(
                                            builder.equal(state("key3"), builder.string("interface")),
                                            builder.module_builder.set(state("iface"), builder.use("sv")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        ),
        builder.return_(builder.use("decls")),
    )


def _idl_type(builder, name, nullable, args):
    return construct(
        builder, "itype", builder.entry("name", name), builder.entry("nullable", nullable), builder.entry("args", args)
    )


def _idl_member(builder, kind, name, type_, args, readonly, static_, special):
    return _idl_member_value(builder, kind, name, type_, args, readonly, static_, special, builder.string_constant(""))


def _idl_member_value(builder, kind, name, type_, args, readonly, static_, special, value):
    return construct(
        builder,
        "imember",
        builder.entry("kind", kind),
        builder.entry("name", name),
        builder.entry("ty", type_),
        builder.entry("args", args),
        builder.entry("readonly", readonly),
        builder.entry("static_", static_),
        builder.entry("special", special),
        builder.entry("value", value),
    )


def _idl_found(builder, found, interface, member, count):
    return construct(
        builder,
        "ifound",
        builder.entry("found", found),
        builder.entry("iface", interface),
        builder.entry("member", member),
        builder.entry("count", count),
    )


def _no_member(builder):
    return _idl_member(
        builder,
        builder.string_constant(""),
        builder.string_constant(""),
        _no_type(builder),
        builder.list_new(lowered_object_type(builder, "iarg")),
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
        builder.list_new(lowered_object_type(builder, "itype")),
    )


def _idl_definition(builder, kind, name, parent, partial, members, type_):
    return construct(
        builder,
        "idef",
        builder.entry("kind", kind),
        builder.entry("name", name),
        builder.entry("parent", parent),
        builder.entry("partial", partial),
        builder.entry("members", members),
        builder.entry("strings", builder.list_new(string_type(builder))),
        builder.entry("ty", type_),
    )


def _push_definition(builder, definition):
    return push(builder, argument(builder, "out"), definition)


def module(builder):
    out = []
    out.append(builder.let("d", builder.define()))
    for union_name, names in [("tkind", TYPE_KINDS), ("mkind", HOOK_KINDS_ALL)]:
        out.append(builder.let(union_name + "_u", builder.call_method_no_argument(builder.use("d"), "union")))
        for name in names:
            out.append(
                builder.let(
                    union_name[0] + "k_" + name,
                    builder.call_method(
                        builder.use(union_name + "_u"),
                        "variant",
                        builder.record(
                            builder.entry("tag", builder.string(name)), builder.entry("type_ref", builder.tuple())
                        ),
                    ),
                )
            )
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("jd", builder.import_local("jd", "json-dynamic.atz")))
    out.append(builder.option_type_let())
    define_object(
        builder,
        out,
        "tok",
        "webidl token",
        builder.record(builder.entry("kind", string_type(builder)), builder.entry("text", string_type(builder))),
    )
    accessor(builder, out, "tok", "kind", string_type(builder))
    accessor(builder, out, "tok", "text", string_type(builder))
    define_object(
        builder,
        out,
        "lex",
        "webidl token stream",
        builder.record(
            builder.entry("toks", builder.map_type(string_type(builder), object_type(builder, "tok"))),
            builder.entry("n", int_type(builder)),
        ),
    )
    accessor(builder, out, "lex", "toks", builder.map_type(string_type(builder), object_type(builder, "tok")))
    accessor(builder, out, "lex", "n", int_type(builder))
    define_object(builder, out, "cur", "webidl cursor", builder.record(builder.entry("i", int_type(builder))))
    accessor(builder, out, "cur", "i", int_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("cur"),
            "adv",
            builder.tuple(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.increment(inner_field(builder, "i"))),
        )
    )
    define_object(
        builder,
        out,
        "itype",
        "webidl type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("nullable", bool_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "itype"))),
        ),
    )
    accessor(builder, out, "itype", "name", string_type(builder))
    accessor(builder, out, "itype", "nullable", bool_type(builder))
    accessor(builder, out, "itype", "args", builder.list_type(object_type(builder, "itype")))
    define_object(
        builder,
        out,
        "iarg",
        "webidl argument",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ty", object_type(builder, "itype")),
            builder.entry("optional", bool_type(builder)),
            builder.entry("variadic", bool_type(builder)),
        ),
    )
    accessor(builder, out, "iarg", "name", string_type(builder))
    accessor(builder, out, "iarg", "ty", object_type(builder, "itype"))
    accessor(builder, out, "iarg", "optional", bool_type(builder))
    accessor(builder, out, "iarg", "variadic", bool_type(builder))
    define_object(
        builder,
        out,
        "imember",
        "webidl member",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", object_type(builder, "itype")),
            builder.entry("args", builder.list_type(object_type(builder, "iarg"))),
            builder.entry("readonly", bool_type(builder)),
            builder.entry("static_", bool_type(builder)),
            builder.entry("special", string_type(builder)),
            builder.entry("value", string_type(builder)),
        ),
    )
    accessor(builder, out, "imember", "value", string_type(builder))
    accessor(builder, out, "imember", "kind", string_type(builder))
    accessor(builder, out, "imember", "name", string_type(builder))
    accessor(builder, out, "imember", "ty", object_type(builder, "itype"))
    accessor(builder, out, "imember", "args", builder.list_type(object_type(builder, "iarg")))
    accessor(builder, out, "imember", "readonly", bool_type(builder))
    accessor(builder, out, "imember", "static_", bool_type(builder))
    accessor(builder, out, "imember", "special", string_type(builder))
    define_object(
        builder,
        out,
        "idef",
        "webidl definition",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("parent", string_type(builder)),
            builder.entry("partial", bool_type(builder)),
            builder.entry("members", builder.list_type(object_type(builder, "imember"))),
            builder.entry("strings", builder.list_type(string_type(builder))),
            builder.entry("ty", object_type(builder, "itype")),
        ),
    )
    accessor(builder, out, "idef", "kind", string_type(builder))
    accessor(builder, out, "idef", "name", string_type(builder))
    accessor(builder, out, "idef", "parent", string_type(builder))
    accessor(builder, out, "idef", "partial", bool_type(builder))
    accessor(builder, out, "idef", "members", builder.list_type(object_type(builder, "imember")))
    accessor(builder, out, "idef", "strings", builder.list_type(string_type(builder)))
    accessor(builder, out, "idef", "ty", object_type(builder, "itype"))
    define_object(
        builder,
        out,
        "itable",
        "webidl definition table",
        builder.record(
            builder.entry("defs", builder.map_type(string_type(builder), object_type(builder, "idef"))),
            builder.entry("typedefs", builder.map_type(string_type(builder), object_type(builder, "itype"))),
            builder.entry("events", builder.map_type(string_type(builder), builder.list_type(string_type(builder)))),
        ),
    )
    accessor(builder, out, "itable", "defs", builder.map_type(string_type(builder), object_type(builder, "idef")))
    accessor(builder, out, "itable", "typedefs", builder.map_type(string_type(builder), object_type(builder, "itype")))
    accessor(
        builder,
        out,
        "itable",
        "events",
        builder.map_type(string_type(builder), builder.list_type(string_type(builder))),
    )
    define_object(
        builder,
        out,
        "ifound",
        "webidl member lookup",
        builder.record(
            builder.entry("found", bool_type(builder)),
            builder.entry("iface", string_type(builder)),
            builder.entry("member", object_type(builder, "imember")),
            builder.entry("count", int_type(builder)),
        ),
    )
    accessor(builder, out, "ifound", "found", bool_type(builder))
    accessor(builder, out, "ifound", "iface", string_type(builder))
    accessor(builder, out, "ifound", "member", object_type(builder, "imember"))
    accessor(builder, out, "ifound", "count", int_type(builder))
    define_object(
        builder,
        out,
        "iparam",
        "webidl abi parameter",
        builder.record(
            builder.entry("optional", bool_type(builder)),
            builder.entry("nullable", bool_type(builder)),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("iface", _option_string_type(builder)),
        ),
    )
    accessor(builder, out, "iparam", "optional", bool_type(builder))
    accessor(builder, out, "iparam", "nullable", bool_type(builder))
    accessor(builder, out, "iparam", "kind", type_kind_type(builder))
    accessor(builder, out, "iparam", "iface", _option_string_type(builder))
    define_object(
        builder,
        out,
        "isig",
        "webidl abi signature",
        builder.record(
            builder.entry("ok", bool_type(builder)),
            builder.entry("err", string_type(builder)),
            builder.entry("iface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("base", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
            builder.entry("self", bool_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "iparam"))),
            builder.entry("ret_out", bool_type(builder)),
            builder.entry("ret_kind", type_kind_type(builder)),
            builder.entry("ret_iface", _option_string_type(builder)),
            builder.entry("cb_args", builder.list_type(object_type(builder, "iparam"))),
            builder.entry("cb_ret", type_kind_type(builder)),
        ),
    )
    for field in ["ok", "self", "ret_out"]:
        accessor(builder, out, "isig", field, bool_type(builder))
    for field in ["err", "iface"]:
        accessor(builder, out, "isig", field, string_type(builder))
    accessor(builder, out, "isig", "kind", hook_kind_type(builder))
    for field in ["ret_kind", "cb_ret"]:
        accessor(builder, out, "isig", field, type_kind_type(builder))
    for field in ["member", "base", "ret_iface"]:
        accessor(builder, out, "isig", field, _option_string_type(builder))
    accessor(builder, out, "isig", "args", builder.list_type(object_type(builder, "iparam")))
    accessor(builder, out, "isig", "cb_args", builder.list_type(object_type(builder, "iparam")))
    for object_name in [
        "tok",
        "lex",
        "cur",
        "itype",
        "iarg",
        "imember",
        "idef",
        "itable",
        "ifound",
        "iparam",
        "isig",
    ]:
        define_interface(builder, out, object_name + "_m")
        marker_type(
            builder,
            out,
            object_name,
            object_name,
            object_name + "_m",
            builder.aspect_dispatch(lower_use(builder, object_name + "_m_id")),
        )
        out.append(builder.implement_interface(builder.use(object_name), object_type(builder, object_name + "_m")))

    _function_definition(builder, out, "h_lex", string_type(builder), _token_stream_type(builder))
    _function_definition(builder, out, "h_peek", _token_stream_cursor_type(builder), string_type(builder))
    _function_definition(builder, out, "h_next", _token_stream_cursor_type(builder), object_type(builder, "tok"))
    _function_definition(
        builder,
        out,
        "h_accept",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_expect",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "h_skip_balanced",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("close", string_type(builder)),
        ),
        builder.tuple(),
    )
    _function_definition(builder, out, "h_skip_ext", _token_stream_cursor_type(builder), builder.tuple())
    _function_definition(builder, out, "h_skip_to_semi", _token_stream_cursor_type(builder), builder.tuple())
    _function_definition(builder, out, "h_skip_default", _token_stream_cursor_type(builder), builder.tuple())
    _function_definition(builder, out, "h_type", _token_stream_cursor_type(builder), object_type(builder, "itype"))
    _function_definition(
        builder,
        out,
        "h_type_args",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "itype"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "h_union_rest",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "itype"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "h_args",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "iarg"))),
        ),
        builder.tuple(),
    )
    _function_definition(builder, out, "h_member", _token_stream_cursor_type(builder), object_type(builder, "imember"))
    _function_definition(
        builder,
        out,
        "h_members",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "imember"))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "h_enum_values",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(string_type(builder))),
        ),
        builder.tuple(),
    )
    _function_definition(
        builder,
        out,
        "h_def",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idef"))),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_defs",
        builder.record(
            builder.entry("lex", _token_stream_type(builder)),
            builder.entry("cur", _cursor_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "idef"))),
        ),
        builder.tuple(),
    )
    _function_definition(builder, out, "h_parse", string_type(builder), builder.list_type(object_type(builder, "idef")))
    _function_definition(
        builder,
        out,
        "h_events",
        builder.list_type(builder.list_type(builder.module_builder.types_byte())),
        builder.map_type(string_type(builder), builder.list_type(string_type(builder))),
    )
    _function_definition(
        builder,
        out,
        "h_table",
        builder.record(
            builder.entry("defs", builder.list_type(object_type(builder, "idef"))),
            builder.entry("events", builder.map_type(string_type(builder), builder.list_type(string_type(builder)))),
        ),
        object_type(builder, "itable"),
    )
    _function_definition(
        builder,
        out,
        "h_has",
        builder.record(
            builder.entry("defs", builder.map_type(string_type(builder), object_type(builder, "idef"))),
            builder.entry("name", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_has_td",
        builder.record(
            builder.entry("typedefs", builder.map_type(string_type(builder), object_type(builder, "itype"))),
            builder.entry("name", string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_resolve",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("ty", object_type(builder, "itype"))
        ),
        object_type(builder, "itype"),
    )
    _function_definition(
        builder,
        out,
        "h_kind",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("ty", object_type(builder, "itype"))
        ),
        type_kind_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_param",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("ty", object_type(builder, "itype")),
            builder.entry("optional", bool_type(builder)),
        ),
        object_type(builder, "iparam"),
    )
    _function_definition(
        builder,
        out,
        "h_sig",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("iface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
        ),
        object_type(builder, "isig"),
    )
    _function_definition(
        builder,
        out,
        "h_sig_name",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("name", string_type(builder))
        ),
        object_type(builder, "isig"),
    )
    _function_definition(
        builder,
        out,
        "h_handle_iface",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("name", string_type(builder)),
        ),
        _option_string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_ancestor",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("iface", string_type(builder)),
            builder.entry("of", _option_string_type(builder)),
        ),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_event_iface",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("event", string_type(builder))
        ),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_ancestors",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("iface", string_type(builder))
        ),
        builder.list_type(string_type(builder)),
    )
    _function_definition(
        builder,
        out,
        "h_abi_ret",
        builder.record(
            builder.entry("table", object_type(builder, "itable")), builder.entry("ty", object_type(builder, "itype"))
        ),
        builder.record(
            builder.entry("out", bool_type(builder)),
            builder.entry("kind", type_kind_type(builder)),
            builder.entry("iface", _option_string_type(builder)),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_find",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("iface", string_type(builder)),
            builder.entry("member", string_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("index", _option_int_type(builder)),
        ),
        object_type(builder, "ifound"),
    )
    _function_definition(
        builder,
        out,
        "h_mangle",
        builder.record(
            builder.entry("iface", string_type(builder)),
            builder.entry("member", _option_string_type(builder)),
            builder.entry("kind", hook_kind_type(builder)),
        ),
        string_type(builder),
    )
    _function_definition(builder, out, "h_number", string_type(builder), builder.types_double())
    _function_definition(
        builder,
        out,
        "h_const_value",
        builder.record(
            builder.entry("table", object_type(builder, "itable")),
            builder.entry("iface", string_type(builder)),
            builder.entry("member", string_type(builder)),
        ),
        builder.types_double(),
    )
    _function_definition(
        builder,
        out,
        "h_split_overload",
        string_type(builder),
        builder.record(builder.entry("base", string_type(builder)), builder.entry("index", _option_int_type(builder))),
    )

    emit = builder.sequence(
        builder.if_only(
            builder.module_builder.operator_gt(builder.field(builder.use("st"), "n"), number(builder, 0)),
            builder.sequence(
                builder.call_method(
                    builder.use("toks"),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use("st"), "count")),
                        construct(
                            builder,
                            "tok",
                            builder.entry("kind", builder.string_constant("id")),
                            builder.entry("text", _utf8(builder, builder.field(builder.use("st"), "tok"))),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("st"), "count")),
                builder.module_builder.set(
                    builder.field(builder.use("st"), "tok"), builder.list_new(builder.module_builder.types_byte())
                ),
                builder.module_builder.set(builder.field(builder.use("st"), "n"), builder.int_of(0)),
            ),
        )
    )
    push_byte = builder.sequence(
        push(builder, builder.field(builder.use("st"), "tok"), builder.use("b")),
        builder.increment(builder.field(builder.use("st"), "n")),
    )
    emit_symbol = builder.sequence(
        builder.call_method(
            builder.use("toks"),
            "put",
            builder.tuple(
                to_string(builder, builder.field(builder.use("st"), "count")),
                construct(
                    builder,
                    "tok",
                    builder.entry("kind", builder.string_constant("sym")),
                    builder.entry(
                        "text", _utf8(builder, builder.list_new(builder.module_builder.types_byte(), builder.use("b")))
                    ),
                ),
            ),
        ),
        builder.increment(builder.field(builder.use("st"), "count")),
    )
    emit_string = builder.sequence(
        builder.call_method(
            builder.use("toks"),
            "put",
            builder.tuple(
                to_string(builder, builder.field(builder.use("st"), "count")),
                construct(
                    builder,
                    "tok",
                    builder.entry("kind", builder.string_constant("str")),
                    builder.entry("text", _utf8(builder, builder.field(builder.use("st"), "tok"))),
                ),
            ),
        ),
        builder.increment(builder.field(builder.use("st"), "count")),
        builder.module_builder.set(
            builder.field(builder.use("st"), "tok"), builder.list_new(builder.module_builder.types_byte())
        ),
        builder.module_builder.set(builder.field(builder.use("st"), "n"), builder.int_of(0)),
    )
    is_word_char = or_bool(
        builder,
        _in_range(builder, builder.use("n"), "a", "z"),
        or_bool(
            builder,
            _in_range(builder, builder.use("n"), "A", "Z"),
            or_bool(
                builder,
                _in_range(builder, builder.use("n"), "0", "9"),
                or_bool(builder, _byte_is(builder, builder.use("n"), "_"), _byte_is(builder, builder.use("n"), "-")),
            ),
        ),
    )
    numeric_word = and_bool(
        builder,
        builder.module_builder.operator_gt(builder.field(builder.use("st"), "n"), number(builder, 0)),
        or_bool(
            builder,
            _in_range(builder, builder.field(builder.use("st"), "first"), "0", "9"),
            _byte_is(builder, builder.field(builder.use("st"), "first"), "-"),
        ),
    )
    is_space = or_bool(
        builder,
        _byte_is(builder, builder.use("n"), " "),
        or_bool(
            builder,
            _byte_is(builder, builder.use("n"), "\n"),
            or_bool(builder, _byte_is(builder, builder.use("n"), "\t"), _byte_is(builder, builder.use("n"), "\r")),
        ),
    )
    plain = builder.if_else(
        _byte_is(builder, builder.use("n"), "/"),
        builder.sequence(emit, builder.module_builder.set(builder.field(builder.use("st"), "mode"), builder.int_of(1))),
        builder.if_else(
            _byte_is(builder, builder.use("n"), '"'),
            builder.sequence(
                emit, builder.module_builder.set(builder.field(builder.use("st"), "mode"), builder.int_of(4))
            ),
            builder.if_else(
                is_word_char,
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("st"), "n"), number(builder, 0)),
                        builder.module_builder.set(builder.field(builder.use("st"), "first"), builder.use("n")),
                    ),
                    push_byte,
                ),
                builder.if_else(
                    and_bool(builder, _byte_is(builder, builder.use("n"), "."), numeric_word),
                    push_byte,
                    builder.if_else(is_space, emit, builder.sequence(emit, emit_symbol)),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_lex",
        body(
            builder,
            builder.let("toks", builder.map_new(string_type(builder), lowered_object_type(builder, "tok"))),
            builder.let(
                "st",
                builder.record(
                    builder.entry("mode", builder.int_of(0)),
                    builder.entry("tok", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("n", builder.int_of(0)),
                    builder.entry("first", builder.int_of(0)),
                    builder.entry("count", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let("n", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.let("mode", builder.field(builder.use("st"), "mode")),
                    builder.if_else(
                        builder.equal(builder.use("mode"), number(builder, 1)),
                        builder.if_else(
                            _byte_is(builder, builder.use("n"), "/"),
                            builder.module_builder.set(builder.field(builder.use("st"), "mode"), builder.int_of(2)),
                            builder.if_else(
                                _byte_is(builder, builder.use("n"), "*"),
                                builder.module_builder.set(builder.field(builder.use("st"), "mode"), builder.int_of(3)),
                                builder.module_builder.panic(builder.string("webidl: stray '/'")),
                            ),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("mode"), number(builder, 2)),
                            builder.if_only(
                                _byte_is(builder, builder.use("n"), "\n"),
                                builder.module_builder.set(builder.field(builder.use("st"), "mode"), builder.int_of(0)),
                            ),
                            builder.if_else(
                                builder.equal(builder.use("mode"), number(builder, 3)),
                                builder.if_only(
                                    _byte_is(builder, builder.use("n"), "*"),
                                    builder.module_builder.set(
                                        builder.field(builder.use("st"), "mode"), builder.int_of(5)
                                    ),
                                ),
                                builder.if_else(
                                    builder.equal(builder.use("mode"), number(builder, 5)),
                                    builder.if_else(
                                        _byte_is(builder, builder.use("n"), "/"),
                                        builder.module_builder.set(
                                            builder.field(builder.use("st"), "mode"), builder.int_of(0)
                                        ),
                                        builder.if_only(
                                            builder.not_(_byte_is(builder, builder.use("n"), "*")),
                                            builder.module_builder.set(
                                                builder.field(builder.use("st"), "mode"), builder.int_of(3)
                                            ),
                                        ),
                                    ),
                                    builder.if_else(
                                        builder.equal(builder.use("mode"), number(builder, 4)),
                                        builder.if_else(
                                            _byte_is(builder, builder.use("n"), '"'),
                                            builder.sequence(
                                                emit_string,
                                                builder.module_builder.set(
                                                    builder.field(builder.use("st"), "mode"),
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
                    "lex",
                    builder.entry("toks", builder.use("toks")),
                    builder.entry("n", builder.field(builder.use("st"), "count")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_peek",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.call_method(argument(builder, "cur"), "i", builder.tuple()),
                    builder.call_method(argument(builder, "lex"), "n", builder.tuple()),
                ),
                return_method(builder, builder.string_constant("")),
            ),
            builder.return_(
                builder.call_method(
                    builder.call_method(
                        builder.call_method(argument(builder, "lex"), "toks", builder.tuple()),
                        "get",
                        to_string(builder, builder.call_method(argument(builder, "cur"), "i", builder.tuple())),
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
        "h_next",
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.call_method(argument(builder, "cur"), "i", builder.tuple()),
                    builder.call_method(argument(builder, "lex"), "n", builder.tuple()),
                ),
                builder.module_builder.panic(builder.string("webidl: unexpected end of input")),
            ),
            builder.let(
                "t",
                builder.call_method(
                    builder.call_method(argument(builder, "lex"), "toks", builder.tuple()),
                    "get",
                    to_string(builder, builder.call_method(argument(builder, "cur"), "i", builder.tuple())),
                ),
            ),
            builder.call_method(argument(builder, "cur"), "adv", builder.tuple()),
            builder.return_(builder.use("t")),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_accept",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(_peek(builder), argument(builder, "text"))),
                return_method(builder, bool_false(builder)),
            ),
            builder.call_method(argument(builder, "cur"), "adv", builder.tuple()),
            builder.return_(builder.boolean(True)),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_expect",
        builder.sequence(
            builder.let("t", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("t"), argument(builder, "text"))),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("webidl: expected '"),
                        argument(builder, "text"),
                        builder.string("' but found '"),
                        builder.use("t"),
                        builder.string("'"),
                    )
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_skip_balanced",
        builder.sequence(
            builder.let("t", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("t"), argument(builder, "close"))),
                builder.sequence(
                    builder.if_only(builder.equal(builder.use("t"), builder.string("(")), _skip_balanced(builder, ")")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("[")), _skip_balanced(builder, "]")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("{")), _skip_balanced(builder, "}")),
                    host_call(
                        builder,
                        "h_skip_balanced",
                        _token_stream_cursor_arguments(builder, builder.entry("close", argument(builder, "close"))),
                    ),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_skip_ext",
        builder.if_only(
            _accept(builder, "["),
            builder.sequence(
                _skip_balanced(builder, "]"), host_call(builder, "h_skip_ext", _token_stream_cursor_arguments(builder))
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_skip_to_semi",
        builder.sequence(
            builder.let("t", _next_text(builder)),
            builder.if_only(
                builder.not_(builder.equal(builder.use("t"), builder.string(";"))),
                builder.sequence(
                    builder.if_only(builder.equal(builder.use("t"), builder.string("(")), _skip_balanced(builder, ")")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("[")), _skip_balanced(builder, "]")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("{")), _skip_balanced(builder, "}")),
                    host_call(builder, "h_skip_to_semi", _token_stream_cursor_arguments(builder)),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_skip_default",
        builder.sequence(
            builder.let("p", _peek(builder)),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        builder.equal(builder.use("p"), builder.string(",")),
                        or_bool(
                            builder,
                            builder.equal(builder.use("p"), builder.string(")")),
                            builder.equal(builder.use("p"), builder.string(";")),
                        ),
                    )
                ),
                builder.sequence(
                    builder.let("t", _next_text(builder)),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("(")), _skip_balanced(builder, ")")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("[")), _skip_balanced(builder, "]")),
                    builder.if_only(builder.equal(builder.use("t"), builder.string("{")), _skip_balanced(builder, "}")),
                    host_call(builder, "h_skip_default", _token_stream_cursor_arguments(builder)),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_type",
        body(
            builder,
            host_call(builder, "h_skip_ext", _token_stream_cursor_arguments(builder)),
            builder.let("first", _next_text(builder)),
            builder.let("name", builder.record(builder.entry("v", builder.string_constant("")))),
            builder.let("args", builder.list_new(lowered_object_type(builder, "itype"))),
            builder.if_else(
                builder.equal(builder.use("first"), builder.string("(")),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("name"), "v"), builder.string_constant("union")
                    ),
                    push(builder, builder.use("args"), _parse_type(builder)),
                    host_call(
                        builder,
                        "h_union_rest",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("args"))),
                    ),
                    _expect(builder, ")"),
                ),
                builder.sequence(
                    builder.module_builder.set(builder.field(builder.use("name"), "v"), builder.use("first")),
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.equal(builder.use("first"), builder.string("unsigned")),
                            builder.equal(builder.use("first"), builder.string("unrestricted")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("name"), "v"),
                            builder.concatenate(
                                builder.field(builder.use("name"), "v"), builder.string(" "), _next_text(builder)
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            or_bool(
                                builder,
                                builder.equal(builder.field(builder.use("name"), "v"), builder.string("long")),
                                builder.equal(builder.field(builder.use("name"), "v"), builder.string("unsigned long")),
                            ),
                            builder.equal(_peek(builder), builder.string("long")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("name"), "v"),
                            builder.concatenate(
                                builder.field(builder.use("name"), "v"), builder.string(" "), _next_text(builder)
                            ),
                        ),
                    ),
                    builder.if_only(
                        _accept(builder, "<"),
                        builder.sequence(
                            host_call(
                                builder,
                                "h_type_args",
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
                    builder, builder.field(builder.use("name"), "v"), builder.use("nullable"), builder.use("args")
                )
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_type_args",
        builder.sequence(
            push(builder, argument(builder, "out"), _parse_type(builder)),
            builder.if_only(
                _accept(builder, ","),
                host_call(
                    builder,
                    "h_type_args",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_union_rest",
        builder.if_only(
            _accept(builder, "or"),
            builder.sequence(
                push(builder, argument(builder, "out"), _parse_type(builder)),
                host_call(
                    builder,
                    "h_union_rest",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_args",
        builder.if_only(
            builder.not_(_accept(builder, ")")),
            builder.sequence(
                host_call(builder, "h_skip_ext", _token_stream_cursor_arguments(builder)),
                builder.let("optional", _accept(builder, "optional")),
                builder.let("ty", _parse_type(builder)),
                builder.let("variadic", _accept(builder, ".")),
                builder.if_only(
                    builder.use("variadic"), builder.sequence(_expect(builder, "."), _expect(builder, "."))
                ),
                builder.let("name", _next_text(builder)),
                builder.if_only(
                    _accept(builder, "="), host_call(builder, "h_skip_default", _token_stream_cursor_arguments(builder))
                ),
                push(
                    builder,
                    argument(builder, "out"),
                    construct(
                        builder,
                        "iarg",
                        builder.entry("name", builder.use("name")),
                        builder.entry("ty", builder.use("ty")),
                        builder.entry("optional", builder.use("optional")),
                        builder.entry("variadic", builder.use("variadic")),
                    ),
                ),
                builder.if_else(
                    _accept(builder, ","),
                    host_call(
                        builder,
                        "h_args",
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
        "h_member",
        body(
            builder,
            host_call(builder, "h_skip_ext", _token_stream_cursor_arguments(builder)),
            builder.let(
                "st",
                builder.record(
                    builder.entry("readonly", builder.int_of(0)),
                    builder.entry("static_", builder.int_of(0)),
                    builder.entry("special", builder.string_constant("")),
                ),
            ),
            builder.if_only(
                _accept(builder, "static"),
                builder.module_builder.set(builder.field(builder.use("st"), "static_"), builder.int_of(1)),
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
                            builder.list_new(lowered_object_type(builder, "iarg")),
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
                builder.module_builder.set(builder.field(builder.use("st"), "readonly"), builder.int_of(1)),
            ),
            builder.if_only(_accept(builder, "required"), builder.sequence()),
            builder.if_only(_accept(builder, "async"), builder.sequence()),
            builder.if_only(
                _accept(builder, "getter"),
                builder.module_builder.set(
                    builder.field(builder.use("st"), "special"), builder.string_constant("getter")
                ),
            ),
            builder.if_only(
                _accept(builder, "setter"),
                builder.module_builder.set(
                    builder.field(builder.use("st"), "special"), builder.string_constant("setter")
                ),
            ),
            builder.if_only(
                _accept(builder, "deleter"),
                builder.module_builder.set(
                    builder.field(builder.use("st"), "special"), builder.string_constant("deleter")
                ),
            ),
            builder.if_only(
                _accept(builder, "const"),
                builder.sequence(
                    builder.let("cty", _parse_type(builder)),
                    builder.let("cname", _next_text(builder)),
                    _expect(builder, "="),
                    builder.let("cvalue", _next_text(builder)),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member_value(
                            builder,
                            builder.string_constant("const"),
                            builder.use("cname"),
                            builder.use("cty"),
                            builder.list_new(lowered_object_type(builder, "iarg")),
                            builder.boolean(True),
                            builder.boolean(True),
                            builder.string_constant(""),
                            builder.use("cvalue"),
                        ),
                    ),
                ),
            ),
            builder.let("p", _peek(builder)),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("p"), builder.string("iterable")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("p"), builder.string("maplike")),
                        builder.equal(builder.use("p"), builder.string("setlike")),
                    ),
                ),
                builder.sequence(
                    builder.let("kw", _next_text(builder)),
                    host_call(builder, "h_skip_to_semi", _token_stream_cursor_arguments(builder)),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("other"),
                            builder.use("kw"),
                            _no_type(builder),
                            builder.list_new(lowered_object_type(builder, "iarg")),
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
                    builder.let("cargs", builder.list_new(lowered_object_type(builder, "iarg"))),
                    host_call(
                        builder,
                        "h_args",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("cargs"))),
                    ),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("ctor"),
                            builder.string_constant("constructor"),
                            _no_type(builder),
                            builder.use("cargs"),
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
                    builder.let("aty", _parse_type(builder)),
                    builder.let("aname", _next_text(builder)),
                    _expect(builder, ";"),
                    return_method(
                        builder,
                        _idl_member(
                            builder,
                            builder.string_constant("attr"),
                            builder.use("aname"),
                            builder.use("aty"),
                            builder.list_new(lowered_object_type(builder, "iarg")),
                            builder.equal(builder.field(builder.use("st"), "readonly"), number(builder, 1)),
                            builder.equal(builder.field(builder.use("st"), "static_"), number(builder, 1)),
                            builder.field(builder.use("st"), "special"),
                        ),
                    ),
                ),
            ),
            builder.let("ty", _parse_type(builder)),
            builder.let(
                "name",
                builder.if_else(
                    builder.equal(_peek(builder), builder.string("(")), builder.string_constant(""), _next_text(builder)
                ),
            ),
            builder.if_only(
                _accept(builder, "="), host_call(builder, "h_skip_default", _token_stream_cursor_arguments(builder))
            ),
            builder.if_only(
                _accept(builder, ";"),
                return_method(
                    builder,
                    _idl_member(
                        builder,
                        builder.string_constant("field"),
                        builder.use("name"),
                        builder.use("ty"),
                        builder.list_new(lowered_object_type(builder, "iarg")),
                        builder.boolean(False),
                        builder.boolean(False),
                        builder.string_constant(""),
                    ),
                ),
            ),
            _expect(builder, "("),
            builder.let("args", builder.list_new(lowered_object_type(builder, "iarg"))),
            host_call(
                builder, "h_args", _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("args")))
            ),
            _expect(builder, ";"),
            builder.return_(
                _idl_member(
                    builder,
                    builder.string_constant("op"),
                    builder.use("name"),
                    builder.use("ty"),
                    builder.use("args"),
                    builder.equal(builder.field(builder.use("st"), "readonly"), number(builder, 1)),
                    builder.equal(builder.field(builder.use("st"), "static_"), number(builder, 1)),
                    builder.field(builder.use("st"), "special"),
                )
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_members",
        builder.if_only(
            builder.not_(_accept(builder, "}")),
            builder.sequence(
                push(
                    builder,
                    argument(builder, "out"),
                    host_call(builder, "h_member", _token_stream_cursor_arguments(builder)),
                ),
                host_call(
                    builder,
                    "h_members",
                    _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                ),
            ),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_enum_values",
        builder.sequence(
            builder.let("t", _next(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.call_method(builder.use("t"), "text", builder.tuple()), builder.string("}"))
                ),
                builder.sequence(
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("t"), "kind", builder.tuple()), builder.string("str")
                        ),
                        push(
                            builder,
                            argument(builder, "out"),
                            builder.call_method(builder.use("t"), "text", builder.tuple()),
                        ),
                    ),
                    host_call(
                        builder,
                        "h_enum_values",
                        _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
                    ),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_def",
        body(
            builder,
            host_call(builder, "h_skip_ext", _token_stream_cursor_arguments(builder)),
            builder.if_only(
                builder.equal(_peek(builder), builder.string("")), return_method(builder, bool_false(builder))
            ),
            builder.let("partial", _accept(builder, "partial")),
            builder.let("kw", _next_text(builder)),
            builder.if_only(
                builder.equal(builder.use("kw"), builder.string("interface")),
                builder.sequence(
                    builder.let("mixin", _accept(builder, "mixin")),
                    builder.let("name", _next_text(builder)),
                    builder.let(
                        "parent",
                        builder.if_else(_accept(builder, ":"), _next_text(builder), builder.string_constant("")),
                    ),
                    _expect(builder, "{"),
                    builder.let("members", builder.list_new(lowered_object_type(builder, "imember"))),
                    host_call(
                        builder,
                        "h_members",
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
                    builder.equal(builder.use("kw"), builder.string("dictionary")),
                    builder.equal(builder.use("kw"), builder.string("namespace")),
                ),
                builder.sequence(
                    builder.let("name", _next_text(builder)),
                    builder.let(
                        "parent",
                        builder.if_else(_accept(builder, ":"), _next_text(builder), builder.string_constant("")),
                    ),
                    _expect(builder, "{"),
                    builder.let("members", builder.list_new(lowered_object_type(builder, "imember"))),
                    host_call(
                        builder,
                        "h_members",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("members"))),
                    ),
                    _expect(builder, ";"),
                    _push_definition(
                        builder,
                        _idl_definition(
                            builder,
                            builder.use("kw"),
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
                builder.equal(builder.use("kw"), builder.string("enum")),
                builder.sequence(
                    builder.let("name", _next_text(builder)),
                    _expect(builder, "{"),
                    builder.let(
                        "def",
                        _idl_definition(
                            builder,
                            builder.string_constant("enum"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(lowered_object_type(builder, "imember")),
                            _no_type(builder),
                        ),
                    ),
                    host_call(
                        builder,
                        "h_enum_values",
                        _token_stream_cursor_arguments(
                            builder,
                            builder.entry("out", builder.call_method(builder.use("def"), "strings", builder.tuple())),
                        ),
                    ),
                    _expect(builder, ";"),
                    _push_definition(builder, builder.use("def")),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("kw"), builder.string("typedef")),
                builder.sequence(
                    builder.let("ty", _parse_type(builder)),
                    builder.let("name", _next_text(builder)),
                    _expect(builder, ";"),
                    builder.let(
                        "def",
                        _idl_definition(
                            builder,
                            builder.string_constant("typedef"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(lowered_object_type(builder, "imember")),
                            builder.use("ty"),
                        ),
                    ),
                    _push_definition(builder, builder.use("def")),
                    return_method(builder, builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("kw"), builder.string("callback")),
                builder.sequence(
                    builder.if_only(
                        _accept(builder, "interface"),
                        builder.sequence(
                            builder.let("cname", _next_text(builder)),
                            _expect(builder, "{"),
                            builder.let("cmembers", builder.list_new(lowered_object_type(builder, "imember"))),
                            host_call(
                                builder,
                                "h_members",
                                _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("cmembers"))),
                            ),
                            _expect(builder, ";"),
                            _push_definition(
                                builder,
                                _idl_definition(
                                    builder,
                                    builder.string_constant("callback_interface"),
                                    builder.use("cname"),
                                    builder.string_constant(""),
                                    builder.boolean(False),
                                    builder.use("cmembers"),
                                    _no_type(builder),
                                ),
                            ),
                            return_method(builder, builder.boolean(True)),
                        ),
                    ),
                    builder.let("name", _next_text(builder)),
                    _expect(builder, "="),
                    builder.let("ty", _parse_type(builder)),
                    _expect(builder, "("),
                    builder.let("cargs", builder.list_new(lowered_object_type(builder, "iarg"))),
                    host_call(
                        builder,
                        "h_args",
                        _token_stream_cursor_arguments(builder, builder.entry("out", builder.use("cargs"))),
                    ),
                    _expect(builder, ";"),
                    builder.let(
                        "def",
                        _idl_definition(
                            builder,
                            builder.string_constant("callback"),
                            builder.use("name"),
                            builder.string_constant(""),
                            builder.boolean(False),
                            builder.list_new(
                                lowered_object_type(builder, "imember"),
                                _idl_member(
                                    builder,
                                    builder.string_constant("op"),
                                    builder.string_constant(""),
                                    builder.use("ty"),
                                    builder.use("cargs"),
                                    builder.boolean(False),
                                    builder.boolean(False),
                                    builder.string_constant(""),
                                ),
                            ),
                            builder.use("ty"),
                        ),
                    ),
                    _push_definition(builder, builder.use("def")),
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
                    builder.use("kw"),
                    builder.use("target"),
                    builder.boolean(False),
                    builder.list_new(lowered_object_type(builder, "imember")),
                    _no_type(builder),
                ),
            ),
            builder.return_(builder.boolean(True)),
        ),
    )
    _function_implementation_void(
        builder,
        out,
        "h_defs",
        builder.if_only(
            host_call(
                builder,
                "h_def",
                _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
            ),
            host_call(
                builder,
                "h_defs",
                _token_stream_cursor_arguments(builder, builder.entry("out", argument(builder, "out"))),
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_parse",
        body(
            builder,
            builder.let("lex", host_call(builder, "h_lex", builder.use("arg"))),
            builder.let("cur", construct(builder, "cur", builder.entry("i", builder.int_of(0)))),
            builder.let("out", builder.list_new(lowered_object_type(builder, "idef"))),
            host_call(
                builder,
                "h_defs",
                builder.record(
                    builder.entry("lex", builder.use("lex")),
                    builder.entry("cur", builder.use("cur")),
                    builder.entry("out", builder.use("out")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_has",
        body(
            builder,
            builder.foreach(
                argument(builder, "defs"),
                "en",
                builder.if_only(
                    builder.equal(builder.field(builder.use("en"), "key"), argument(builder, "name")),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_has_td",
        body(
            builder,
            builder.foreach(
                argument(builder, "typedefs"),
                "en",
                builder.if_only(
                    builder.equal(builder.field(builder.use("en"), "key"), argument(builder, "name")),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_resolve",
        body(
            builder,
            builder.let("tds", builder.call_method(argument(builder, "table"), "typedefs", builder.tuple())),
            builder.let("name", builder.call_method(argument(builder, "ty"), "name", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "h_has_td",
                        builder.record(
                            builder.entry("typedefs", builder.use("tds")), builder.entry("name", builder.use("name"))
                        ),
                    )
                ),
                return_method(builder, argument(builder, "ty")),
            ),
            builder.let(
                "r",
                host_call(
                    builder,
                    "h_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("ty", builder.call_method(builder.use("tds"), "get", builder.use("name"))),
                    ),
                ),
            ),
            builder.return_(
                _idl_type(
                    builder,
                    builder.call_method(builder.use("r"), "name", builder.tuple()),
                    or_bool(
                        builder,
                        builder.call_method(argument(builder, "ty"), "nullable", builder.tuple()),
                        builder.call_method(builder.use("r"), "nullable", builder.tuple()),
                    ),
                    builder.call_method(builder.use("r"), "args", builder.tuple()),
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
        "h_kind",
        body(
            builder,
            builder.let(
                "bufs", builder.map_new(string_type(builder), builder.lower(type_kind_type(builder)), *buffer_entries)
            ),
            builder.if_only(
                builder.call_method(
                    builder.use("bufs"), "has", builder.call_method(argument(builder, "ty"), "name", builder.tuple())
                ),
                return_method(builder, lowered_type_kind(builder, "buf")),
            ),
            builder.let(
                "r",
                host_call(
                    builder,
                    "h_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")), builder.entry("ty", argument(builder, "ty"))
                    ),
                ),
            ),
            builder.let("name", builder.call_method(builder.use("r"), "name", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("bufs"), "has", builder.use("name")),
                return_method(builder, lowered_type_kind(builder, "buf")),
            ),
            builder.if_only(
                builder.equal(builder.use("name"), builder.string("union")),
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("r"), "args", builder.tuple()),
                        "ua",
                        builder.if_only(
                            variant_is(
                                builder,
                                host_call(
                                    builder,
                                    "h_kind",
                                    builder.record(
                                        builder.entry("table", argument(builder, "table")),
                                        builder.entry("ty", builder.use("ua")),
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
                "en",
                builder.if_only(
                    builder.equal(builder.field(builder.use("en"), "key"), builder.use("name")),
                    return_method(builder, builder.field(builder.use("en"), "value")),
                ),
            ),
            builder.let("defs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
            builder.if_only(
                and_bool(
                    builder,
                    host_call(
                        builder,
                        "h_has",
                        builder.record(
                            builder.entry("defs", builder.use("defs")), builder.entry("name", builder.use("name"))
                        ),
                    ),
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("defs"), "get", builder.use("name")),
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
        "h_param",
        body(
            builder,
            builder.let(
                "r",
                host_call(
                    builder,
                    "h_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")), builder.entry("ty", argument(builder, "ty"))
                    ),
                ),
            ),
            builder.let(
                "k",
                host_call(
                    builder,
                    "h_kind",
                    builder.record(
                        builder.entry("table", argument(builder, "table")), builder.entry("ty", argument(builder, "ty"))
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "iparam",
                    builder.entry("optional", argument(builder, "optional")),
                    builder.entry("nullable", builder.call_method(builder.use("r"), "nullable", builder.tuple())),
                    builder.entry("kind", builder.use("k")),
                    builder.entry(
                        "iface",
                        host_call(
                            builder,
                            "h_handle_iface",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("kind", builder.use("k")),
                                builder.entry("name", builder.call_method(builder.use("r"), "name", builder.tuple())),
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
        "h_abi_ret",
        body(
            builder,
            builder.let(
                "r",
                host_call(
                    builder,
                    "h_resolve",
                    builder.record(
                        builder.entry("table", argument(builder, "table")), builder.entry("ty", argument(builder, "ty"))
                    ),
                ),
            ),
            builder.let(
                "k",
                host_call(
                    builder,
                    "h_kind",
                    builder.record(
                        builder.entry("table", argument(builder, "table")), builder.entry("ty", argument(builder, "ty"))
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("out", builder.call_method(builder.use("r"), "nullable", builder.tuple())),
                    builder.entry("kind", builder.use("k")),
                    builder.entry(
                        "iface",
                        host_call(
                            builder,
                            "h_handle_iface",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("kind", builder.use("k")),
                                builder.entry("name", builder.call_method(builder.use("r"), "name", builder.tuple())),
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
        "h_handle_iface",
        body(
            builder,
            builder.if_only(
                builder.not_(variant_is(builder, argument(builder, "kind"), "handle")),
                return_method(builder, builder.option_none(string_type(builder))),
            ),
            builder.let("defs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "h_has",
                        builder.record(
                            builder.entry("defs", builder.use("defs")), builder.entry("name", argument(builder, "name"))
                        ),
                    )
                ),
                return_method(builder, builder.option_none(string_type(builder))),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("defs"), "get", argument(builder, "name")),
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
    function_implementation(builder, out, "h_event_iface", _event_interface_body(builder))
    function_implementation(builder, out, "h_events", _events_body(builder))
    # The interface `iface` and the ones it inherits from (along `parent`), nearest first.
    function_implementation(
        builder,
        out,
        "h_ancestors",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder), argument(builder, "iface"))),
            builder.let("defs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
            builder.let("cur", builder.record(builder.entry("v", argument(builder, "iface")))),
            builder.module_builder.labeled(
                "walk",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                host_call(
                                    builder,
                                    "h_has",
                                    builder.record(
                                        builder.entry("defs", builder.use("defs")),
                                        builder.entry("name", builder.field(builder.use("cur"), "v")),
                                    ),
                                )
                            ),
                            builder.module_builder.return_label("walk"),
                        ),
                        builder.let(
                            "parent",
                            builder.call_method(
                                builder.call_method(builder.use("defs"), "get", builder.field(builder.use("cur"), "v")),
                                "parent",
                                builder.tuple(),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("parent"), builder.string("")),
                            builder.module_builder.return_label("walk"),
                        ),
                        push(builder, builder.use("out"), builder.use("parent")),
                        builder.module_builder.set(builder.field(builder.use("cur"), "v"), builder.use("parent")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # Whether the interface `iface` is `of` or inherits from it (along `parent`); none (any handle) is above every
    # interface.
    function_implementation(
        builder,
        out,
        "h_ancestor",
        body(
            builder,
            builder.let(
                "ofn",
                builder.match_of(
                    argument(builder, "of"),
                    "o",
                    None,
                    builder.entry("some", builder.use("o")),
                    builder.entry(
                        "none",
                        return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "iface"), builder.use("ofn")),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
            builder.let("defs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "h_has",
                        builder.record(
                            builder.entry("defs", builder.use("defs")),
                            builder.entry("name", argument(builder, "iface")),
                        ),
                    )
                ),
                return_method(builder, builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
            ),
            builder.let(
                "parent",
                builder.call_method(
                    builder.call_method(builder.use("defs"), "get", argument(builder, "iface")),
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
                    "h_ancestor",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("iface", builder.use("parent")),
                        builder.entry("of", argument(builder, "of")),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_find",
        body(
            builder,
            builder.let("defs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
            builder.let(
                "none",
                _idl_found(
                    builder, builder.boolean(False), builder.string_constant(""), _no_member(builder), builder.int_of(0)
                ),
            ),
            builder.if_only(
                builder.not_(
                    host_call(
                        builder,
                        "h_has",
                        builder.record(
                            builder.entry("defs", builder.use("defs")),
                            builder.entry("name", argument(builder, "iface")),
                        ),
                    )
                ),
                return_method(builder, builder.use("none")),
            ),
            builder.let("def", builder.call_method(builder.use("defs"), "get", argument(builder, "iface"))),
            builder.let("hits", builder.list_new(lowered_object_type(builder, "imember"))),
            builder.foreach(
                builder.call_method(builder.use("def"), "members", builder.tuple()),
                "m",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("m"), "name", builder.tuple()), argument(builder, "member")
                        ),
                        builder.equal(
                            builder.call_method(builder.use("m"), "kind", builder.tuple()), argument(builder, "kind")
                        ),
                    ),
                    push(builder, builder.use("hits"), builder.use("m")),
                ),
            ),
            count_let(builder, "nh"),
            count_loop(builder, "nh", builder.use("hits")),
            builder.let("count", builder.field(builder.use("nh"), "v")),
            builder.if_only(
                builder.equal(builder.use("count"), number(builder, 0)),
                builder.sequence(
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("def"), "parent", builder.tuple()), builder.string("")
                        ),
                        return_method(builder, builder.use("none")),
                    ),
                    return_method(
                        builder,
                        host_call(
                            builder,
                            "h_find",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry(
                                    "iface", builder.call_method(builder.use("def"), "parent", builder.tuple())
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
                        argument(builder, "iface"),
                        _no_member(builder),
                        builder.use("count"),
                    ),
                ),
            ),
            builder.let(
                "want",
                builder.if_else(
                    builder.field(argument(builder, "index"), "is_some"),
                    builder.field(argument(builder, "index"), "value"),
                    builder.int_of(0),
                ),
            ),
            builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                builder.use("hits"),
                "h",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("i"), "v"), builder.use("want")),
                        return_method(
                            builder,
                            _idl_found(
                                builder,
                                builder.boolean(True),
                                argument(builder, "iface"),
                                builder.use("h"),
                                builder.use("count"),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("i"), "v")),
                ),
            ),
            builder.return_(
                _idl_found(
                    builder,
                    builder.boolean(False),
                    argument(builder, "iface"),
                    _no_member(builder),
                    builder.use("count"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_number",
        body(
            builder,
            builder.let(
                "st",
                builder.record(
                    builder.entry("v", builder.module_builder.as_(builder.number(0), builder.types_double())),
                    builder.entry("neg", bool_false(builder)),
                    builder.entry("hex", bool_false(builder)),
                    builder.entry("i", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let("n", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.let("i", builder.field(builder.use("st"), "i")),
                    # the byte's value as a hex digit, none for another byte
                    builder.let(
                        "digit",
                        builder.if_else(
                            _in_range(builder, builder.use("n"), "0", "9"),
                            builder.option_some(
                                int_type(builder),
                                builder.module_builder.operator_sub(builder.use("n"), builder.int_of(ord("0"))),
                            ),
                            builder.if_else(
                                _in_range(builder, builder.use("n"), "a", "f"),
                                builder.option_some(
                                    int_type(builder),
                                    builder.module_builder.operator_sub(
                                        builder.use("n"), builder.int_of(ord("a") - 10)
                                    ),
                                ),
                                builder.if_else(
                                    _in_range(builder, builder.use("n"), "A", "F"),
                                    builder.option_some(
                                        int_type(builder),
                                        builder.module_builder.operator_sub(
                                            builder.use("n"), builder.int_of(ord("A") - 10)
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
                            builder.equal(builder.use("i"), number(builder, 0)),
                            _byte_is(builder, builder.use("n"), "-"),
                        ),
                        builder.module_builder.set(builder.field(builder.use("st"), "neg"), builder.boolean(True)),
                        builder.if_else(
                            and_bool(
                                builder,
                                builder.equal(builder.use("i"), number(builder, 1)),
                                or_bool(
                                    builder,
                                    _byte_is(builder, builder.use("n"), "x"),
                                    _byte_is(builder, builder.use("n"), "X"),
                                ),
                            ),
                            builder.module_builder.set(builder.field(builder.use("st"), "hex"), builder.boolean(True)),
                            builder.if_else(
                                or_bool(
                                    builder,
                                    builder.not_(builder.field(builder.use("digit"), "is_some")),
                                    and_bool(
                                        builder,
                                        builder.not_(builder.field(builder.use("st"), "hex")),
                                        builder.module_builder.operator_gt(
                                            builder.field(builder.use("digit"), "value"), number(builder, 9)
                                        ),
                                    ),
                                ),
                                builder.module_builder.panic(
                                    builder.concatenate(builder.string("webidl: malformed number "), builder.use("arg"))
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "v"),
                                    builder.module_builder.operator_add(
                                        builder.module_builder.operator_mul(
                                            builder.field(builder.use("st"), "v"),
                                            builder.if_else(
                                                builder.field(builder.use("st"), "hex"),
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
                    builder.increment(builder.field(builder.use("st"), "i")),
                ),
            ),
            builder.return_(
                builder.if_else(
                    builder.field(builder.use("st"), "neg"),
                    builder.module_builder.operator_sub(
                        builder.module_builder.as_(builder.number(0), builder.types_double()),
                        builder.field(builder.use("st"), "v"),
                    ),
                    builder.field(builder.use("st"), "v"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_const_value",
        body(
            builder,
            builder.let(
                "f",
                host_call(
                    builder,
                    "h_find",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("iface", argument(builder, "iface")),
                        builder.entry("member", argument(builder, "member")),
                        builder.entry("kind", builder.string("const")),
                        builder.entry("index", builder.option_none(int_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("f"), "found", builder.tuple())),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("webidl: no const "),
                        argument(builder, "member"),
                        builder.string(" on "),
                        argument(builder, "iface"),
                    )
                ),
            ),
            builder.return_(
                host_call(
                    builder,
                    "h_number",
                    builder.call_method(
                        builder.call_method(builder.use("f"), "member", builder.tuple()), "value", builder.tuple()
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_split_overload",
        body(
            builder,
            builder.let(
                "st",
                builder.record(
                    builder.entry("hash", bool_false(builder)),
                    builder.entry("a", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("b", builder.list_new(builder.module_builder.types_byte())),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.if_else(
                    and_bool(
                        builder,
                        builder.not_(builder.field(builder.use("st"), "hash")),
                        _byte_is(builder, builder.module_builder.as_(builder.use("b"), int_type(builder)), "#"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("st"), "hash"), builder.boolean(True)),
                    builder.if_else(
                        builder.not_(builder.field(builder.use("st"), "hash")),
                        push(builder, builder.field(builder.use("st"), "a"), builder.use("b")),
                        push(builder, builder.field(builder.use("st"), "b"), builder.use("b")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("st"), "hash")),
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
                    builder.entry("base", _utf8(builder, builder.field(builder.use("st"), "a"))),
                    builder.entry(
                        "index",
                        builder.option_some(
                            int_type(builder),
                            builder.call_method(
                                host_call(builder, "h_number", _utf8(builder, builder.field(builder.use("st"), "b"))),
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
        "h_sig",
        body(
            builder,
            builder.let("args", builder.list_new(lowered_object_type(builder, "iparam"))),
            builder.let("cb_args", builder.list_new(lowered_object_type(builder, "iparam"))),
            builder.let(
                "st",
                builder.record(
                    builder.entry("ok", target_mb.bool_true(builder)),
                    builder.entry("err", builder.string_constant("")),
                    builder.entry("iface", argument(builder, "iface")),
                    builder.entry("member", argument(builder, "member")),
                    builder.entry("base", builder.option_none(string_type(builder))),
                    builder.entry("self", bool_false(builder)),
                    builder.entry("ret_out", bool_false(builder)),
                    builder.entry("ret_kind", type_kind_slot(builder, "void")),
                    builder.entry("ret_iface", builder.option_none(string_type(builder))),
                    builder.entry("cb_ret", type_kind_slot(builder, "void")),
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "global"),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, "handle")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_iface"),
                        builder.option_some(string_type(builder), builder.string_constant("Window")),
                    ),
                    return_method(builder, _signature_of(builder)),
                ),
            ),
            # A cast: `iface` names an interface (not a mixin: one with an interface object JS tests objects against);
            # the hook takes any handle and returns a new handle of the interface when the handle's object implements
            # it (the JS side's prototype chain test), none otherwise. A borrow cast (`cast_ref`) takes the same and
            # returns whether the object implements it (the wasm side borrows the same handle as the interface's).
            *[
                builder.if_only(
                    variant_is(builder, argument(builder, "kind"), cast_kind),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("args"),
                            construct(
                                builder,
                                "iparam",
                                builder.entry("optional", builder.boolean(False)),
                                builder.entry("nullable", builder.boolean(False)),
                                builder.entry("kind", lowered_type_kind(builder, "handle")),
                                builder.entry("iface", builder.option_none(string_type(builder))),
                            ),
                        ),
                        *(
                            [
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, "handle")
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "ret_iface"),
                                    builder.option_some(string_type(builder), argument(builder, "iface")),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "ret_out"), builder.boolean(True)
                                ),
                            ]
                            if cast_kind == "cast"
                            else [
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, "bool")
                                )
                            ]
                        ),
                        builder.let("xdefs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
                        builder.if_only(
                            builder.not_(
                                host_call(
                                    builder,
                                    "h_has",
                                    builder.record(
                                        builder.entry("defs", builder.use("xdefs")),
                                        builder.entry("name", argument(builder, "iface")),
                                    ),
                                )
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(builder.string("no interface "), argument(builder, "iface")),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.call_method(
                                        builder.call_method(builder.use("xdefs"), "get", argument(builder, "iface")),
                                        "kind",
                                        builder.tuple(),
                                    ),
                                    builder.string("interface"),
                                )
                            ),
                            _signature_error(
                                builder,
                                builder.concatenate(argument(builder, "iface"), builder.string(" is not an interface")),
                            ),
                        ),
                        return_method(builder, _signature_of(builder)),
                    ),
                )
                for cast_kind in ["cast", "cast_ref"]
            ],
            # A callback: `iface` names a callback function or a single-operation callback interface; the hook takes
            # an owned callback (closure-llvm.atz: the reference to its `call` function, its object pointer and the
            # reference to its destroy, three i32s at the boundary) and returns the function's handle, typed as the
            # callback; the function's parameters after the object and its result are the callback's (`cb_args`,
            # `cb_ret`).
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "callback"),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, "handle")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_iface"),
                        builder.option_some(string_type(builder), argument(builder, "iface")),
                    ),
                    *[
                        push(
                            builder,
                            builder.use("args"),
                            construct(
                                builder,
                                "iparam",
                                builder.entry("optional", builder.boolean(False)),
                                builder.entry("nullable", builder.boolean(False)),
                                builder.entry("kind", lowered_type_kind(builder, kind)),
                                builder.entry("iface", builder.option_none(string_type(builder))),
                            ),
                        )
                        for kind in CALLBACK_BOUNDARY
                    ],
                    builder.let("cdefs", builder.call_method(argument(builder, "table"), "defs", builder.tuple())),
                    builder.if_only(
                        builder.not_(
                            host_call(
                                builder,
                                "h_has",
                                builder.record(
                                    builder.entry("defs", builder.use("cdefs")),
                                    builder.entry("name", argument(builder, "iface")),
                                ),
                            )
                        ),
                        _signature_error(
                            builder, builder.concatenate(builder.string("no callback "), argument(builder, "iface"))
                        ),
                    ),
                    builder.let("cdef", builder.call_method(builder.use("cdefs"), "get", argument(builder, "iface"))),
                    builder.let("ckind", builder.call_method(builder.use("cdef"), "kind", builder.tuple())),
                    builder.if_only(
                        builder.not_(
                            or_bool(
                                builder,
                                builder.equal(builder.use("ckind"), builder.string("callback")),
                                builder.equal(builder.use("ckind"), builder.string("callback_interface")),
                            )
                        ),
                        _signature_error(
                            builder,
                            builder.concatenate(argument(builder, "iface"), builder.string(" is not a callback")),
                        ),
                    ),
                    builder.let("cops", builder.list_new(lowered_object_type(builder, "imember"))),
                    builder.foreach(
                        builder.call_method(builder.use("cdef"), "members", builder.tuple()),
                        "cm",
                        builder.if_only(
                            builder.equal(
                                builder.call_method(builder.use("cm"), "kind", builder.tuple()), builder.string("op")
                            ),
                            push(builder, builder.use("cops"), builder.use("cm")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.field(builder.use("cops"), "len"), number(builder, 1))),
                        _signature_error(
                            builder,
                            builder.concatenate(
                                builder.string("callback "),
                                argument(builder, "iface"),
                                builder.string(" must have exactly one operation"),
                            ),
                        ),
                    ),
                    builder.let("cop", builder.call_method(builder.use("cops"), "get", builder.int_of(0))),
                    # A listener for one event type (`member`, the event's type): its first argument is that event,
                    # typed as the event's static interface (the spec's event data, met: `itable.events`).
                    builder.let(
                        "evt",
                        builder.record(
                            builder.entry("on", bool_false(builder)),
                            builder.entry("iface", builder.string_constant("")),
                            builder.entry("i", builder.int_of(0)),
                        ),
                    ),
                    builder.match_of(
                        argument(builder, "member"),
                        "evn",
                        None,
                        builder.entry(
                            "some",
                            builder.sequence(
                                builder.let(
                                    "evs", builder.call_method(argument(builder, "table"), "events", builder.tuple())
                                ),
                                builder.if_only(
                                    builder.not_(builder.call_method(builder.use("evs"), "has", builder.use("evn"))),
                                    _signature_error(
                                        builder,
                                        builder.concatenate(
                                            builder.string("no event type "),
                                            builder.use("evn"),
                                            builder.string(" in the spec's event data"),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "evi",
                                    host_call(
                                        builder,
                                        "h_event_iface",
                                        builder.record(
                                            builder.entry("table", argument(builder, "table")),
                                            builder.entry("event", builder.use("evn")),
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.equal(builder.use("evi"), builder.string("")),
                                    _signature_error(
                                        builder,
                                        builder.concatenate(
                                            builder.string("the interfaces declared for event type "),
                                            builder.use("evn"),
                                            builder.string(" meet nowhere"),
                                        ),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("evt"), "on"), target_mb.bool_true(builder)
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("evt"), "iface"), builder.use("evi")
                                ),
                            ),
                        ),
                        builder.entry("none", builder.sequence()),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("cop"), "args", builder.tuple()),
                        "ar",
                        builder.sequence(
                            builder.if_only(
                                builder.call_method(builder.use("ar"), "variadic", builder.tuple()),
                                _signature_error(
                                    builder,
                                    builder.concatenate(
                                        builder.string("variadic callback argument "),
                                        builder.call_method(builder.use("ar"), "name", builder.tuple()),
                                        builder.string(" is not supported"),
                                    ),
                                ),
                            ),
                            builder.let(
                                "cpp",
                                host_call(
                                    builder,
                                    "h_param",
                                    builder.record(
                                        builder.entry("table", argument(builder, "table")),
                                        builder.entry(
                                            "ty", builder.call_method(builder.use("ar"), "ty", builder.tuple())
                                        ),
                                        builder.entry(
                                            "optional",
                                            builder.call_method(builder.use("ar"), "optional", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                            builder.if_else(
                                and_bool(
                                    builder,
                                    builder.field(builder.use("evt"), "on"),
                                    builder.equal(builder.field(builder.use("evt"), "i"), builder.int_of(0)),
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        builder.not_(
                                            and_bool(
                                                builder,
                                                variant_is(
                                                    builder,
                                                    builder.call_method(builder.use("cpp"), "kind", builder.tuple()),
                                                    "handle",
                                                ),
                                                host_call(
                                                    builder,
                                                    "h_ancestor",
                                                    builder.record(
                                                        builder.entry("table", argument(builder, "table")),
                                                        builder.entry(
                                                            "iface", builder.field(builder.use("evt"), "iface")
                                                        ),
                                                        builder.entry(
                                                            "of",
                                                            builder.call_method(
                                                                builder.use("cpp"), "iface", builder.tuple()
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
                                                argument(builder, "iface"),
                                                builder.string(" does not take the event's interface "),
                                                builder.field(builder.use("evt"), "iface"),
                                            ),
                                        ),
                                    ),
                                    push(
                                        builder,
                                        builder.use("cb_args"),
                                        construct(
                                            builder,
                                            "iparam",
                                            builder.entry(
                                                "optional",
                                                builder.call_method(builder.use("cpp"), "optional", builder.tuple()),
                                            ),
                                            builder.entry(
                                                "nullable",
                                                builder.call_method(builder.use("cpp"), "nullable", builder.tuple()),
                                            ),
                                            builder.entry(
                                                "kind", builder.call_method(builder.use("cpp"), "kind", builder.tuple())
                                            ),
                                            builder.entry(
                                                "iface",
                                                builder.option_some(
                                                    string_type(builder), builder.field(builder.use("evt"), "iface")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                push(builder, builder.use("cb_args"), builder.use("cpp")),
                            ),
                            builder.increment(builder.field(builder.use("evt"), "i")),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.field(builder.use("evt"), "on"),
                            builder.equal(builder.field(builder.use("evt"), "i"), builder.int_of(0)),
                        ),
                        _signature_error(
                            builder,
                            builder.concatenate(
                                builder.string("callback "),
                                argument(builder, "iface"),
                                builder.string(" takes no event"),
                            ),
                        ),
                    ),
                    builder.let(
                        "car",
                        host_call(
                            builder,
                            "h_abi_ret",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("ty", builder.call_method(builder.use("cop"), "ty", builder.tuple())),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "cb_ret"), builder.field(builder.use("car"), "kind")
                    ),
                    return_method(builder, _signature_of(builder)),
                ),
            ),
            # The member kinds: the member's name (its overload index split off), `constructor` for a constructor.
            builder.let("mname", _some_string(builder, argument(builder, "member"), "member hook without a member")),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "intrinsic"),
                builder.sequence(*_intrinsic_signatures(builder)),
            ),
            builder.let("sp", host_call(builder, "h_split_overload", builder.use("mname"))),
            builder.let("basev", builder.record(builder.entry("v", builder.field(builder.use("sp"), "base")))),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "ctor"),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "member"),
                        builder.option_some(string_type(builder), builder.string_constant("constructor")),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("basev"), "v"), builder.string_constant("constructor")
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.field(builder.use("st"), "base"),
                builder.option_some(string_type(builder), builder.field(builder.use("basev"), "v")),
            ),
            builder.let(
                "mkind",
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
                "f",
                host_call(
                    builder,
                    "h_find",
                    builder.record(
                        builder.entry("table", argument(builder, "table")),
                        builder.entry("iface", argument(builder, "iface")),
                        builder.entry("member", builder.field(builder.use("basev"), "v")),
                        builder.entry("kind", builder.use("mkind")),
                        builder.entry("index", builder.field(builder.use("sp"), "index")),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.call_method(builder.use("f"), "found", builder.tuple())),
                    builder.module_builder.operator_gt(
                        builder.call_method(builder.use("f"), "count", builder.tuple()), number(builder, 1)
                    ),
                ),
                _signature_error(
                    builder,
                    builder.concatenate(
                        to_string(builder, builder.call_method(builder.use("f"), "count", builder.tuple())),
                        builder.string(" overloads of "),
                        builder.field(builder.use("basev"), "v"),
                        builder.string(" on "),
                        builder.call_method(builder.use("f"), "iface", builder.tuple()),
                        builder.string("; select one as "),
                        builder.field(builder.use("basev"), "v"),
                        builder.string("#<index> (declaration order from 0)"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("f"), "found", builder.tuple())),
                _signature_error(
                    builder,
                    builder.concatenate(
                        builder.string("no "),
                        builder.use("mkind"),
                        builder.string(" "),
                        builder.use("mname"),
                        builder.string(" on "),
                        argument(builder, "iface"),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.field(builder.use("st"), "iface"),
                builder.call_method(builder.use("f"), "iface", builder.tuple()),
            ),
            builder.let("m", builder.call_method(builder.use("f"), "member", builder.tuple())),
            builder.if_only(
                and_bool(
                    builder,
                    variant_is(builder, argument(builder, "kind"), "set"),
                    builder.call_method(builder.use("m"), "readonly", builder.tuple()),
                ),
                _signature_error(
                    builder, builder.concatenate(builder.string("readonly attribute "), builder.use("mname"))
                ),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        variant_is(builder, argument(builder, "kind"), "ctor"),
                        builder.call_method(builder.use("m"), "static_", builder.tuple()),
                    )
                ),
                builder.module_builder.set(builder.field(builder.use("st"), "self"), builder.boolean(True)),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "op", "ctor"),
                builder.foreach(
                    builder.call_method(builder.use("m"), "args", builder.tuple()),
                    "ar",
                    builder.sequence(
                        builder.if_only(
                            builder.call_method(builder.use("ar"), "variadic", builder.tuple()),
                            _signature_error(
                                builder,
                                builder.concatenate(
                                    builder.string("variadic argument "),
                                    builder.call_method(builder.use("ar"), "name", builder.tuple()),
                                    builder.string(" is not supported"),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("args"),
                            host_call(
                                builder,
                                "h_param",
                                builder.record(
                                    builder.entry("table", argument(builder, "table")),
                                    builder.entry("ty", builder.call_method(builder.use("ar"), "ty", builder.tuple())),
                                    builder.entry(
                                        "optional",
                                        builder.call_method(builder.use("ar"), "optional", builder.tuple()),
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
                        "h_param",
                        builder.record(
                            builder.entry("table", argument(builder, "table")),
                            builder.entry("ty", builder.call_method(builder.use("m"), "ty", builder.tuple())),
                            builder.entry("optional", builder.boolean(False)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "ctor"),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_kind"), lowered_type_kind(builder, "handle")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_iface"),
                        builder.option_some(string_type(builder), argument(builder, "iface")),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "op", "get"),
                builder.sequence(
                    builder.let(
                        "ar",
                        host_call(
                            builder,
                            "h_abi_ret",
                            builder.record(
                                builder.entry("table", argument(builder, "table")),
                                builder.entry("ty", builder.call_method(builder.use("m"), "ty", builder.tuple())),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("ar"), "out"),
                        builder.module_builder.set(builder.field(builder.use("st"), "ret_out"), builder.boolean(True)),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_kind"), builder.field(builder.use("ar"), "kind")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "ret_iface"), builder.field(builder.use("ar"), "iface")
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.field(builder.use("st"), "ret_kind"), "buf"),
                _signature_error(
                    builder,
                    builder.concatenate(
                        builder.string("buffer-typed return of "), builder.field(builder.use("basev"), "v")
                    ),
                ),
            ),
            builder.return_(_signature_of(builder)),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_sig_name",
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
                "st",
                builder.record(
                    builder.entry("dot", builder.int_of(0)),
                    builder.entry("a", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("b", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("nb", builder.int_of(0)),
                    builder.entry("last", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), argument(builder, "name")),
                "b",
                builder.sequence(
                    builder.let("n", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.if_else(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("st"), "dot"), number(builder, 0)),
                            _byte_is(builder, builder.use("n"), "."),
                        ),
                        builder.module_builder.set(builder.field(builder.use("st"), "dot"), builder.int_of(1)),
                        builder.if_else(
                            builder.equal(builder.field(builder.use("st"), "dot"), number(builder, 0)),
                            push(builder, builder.field(builder.use("st"), "a"), builder.use("b")),
                            builder.sequence(
                                push(builder, builder.field(builder.use("st"), "b"), builder.use("b")),
                                builder.increment(builder.field(builder.use("st"), "nb")),
                                builder.module_builder.set(builder.field(builder.use("st"), "last"), builder.use("n")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("st"), "dot"), number(builder, 0)),
                builder.module_builder.panic(
                    builder.concatenate(builder.string("webidl: malformed import name "), argument(builder, "name"))
                ),
            ),
            builder.let("set", _byte_is(builder, builder.field(builder.use("st"), "last"), "=")),
            builder.let("mb", builder.list_new(builder.module_builder.types_byte())),
            builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                builder.field(builder.use("st"), "b"),
                "b",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.not_(builder.use("set")),
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("i"), "v"),
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("st"), "nb"), number(builder, 1)
                                ),
                            ),
                        ),
                        push(builder, builder.use("mb"), builder.use("b")),
                    ),
                    builder.increment(builder.field(builder.use("i"), "v")),
                ),
            ),
            builder.let("iface", _utf8(builder, builder.field(builder.use("st"), "a"))),
            builder.let("mtext", _utf8(builder, builder.use("mb"))),
            # a callback: `<callback>` then the event type of a listener for one (none: any event)
            builder.let("cbp", builder.call(builder.module_builder.eval_str_utf8(), builder.string(CALLBACK_MEMBER))),
            builder.let(
                "cbm",
                builder.record(
                    builder.entry("pre", target_mb.bool_true(builder)), builder.entry("i", builder.int_of(0))
                ),
            ),
            builder.let("cbrest", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use("mb"),
                "b",
                builder.sequence(
                    builder.if_else(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("cbm"), "i"), builder.field(builder.use("cbp"), "len")
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("b"),
                                    builder.call_method(
                                        builder.use("cbp"), "get", builder.field(builder.use("cbm"), "i")
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("cbm"), "pre"), bool_false(builder)),
                        ),
                        push(builder, builder.use("cbrest"), builder.use("b")),
                    ),
                    builder.increment(builder.field(builder.use("cbm"), "i")),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.field(builder.use("cbm"), "pre"),
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("cbm"), "i"), builder.field(builder.use("cbp"), "len")
                    ),
                ),
                return_method(
                    builder,
                    _signature_call(
                        builder,
                        builder.use("iface"),
                        builder.if_else(
                            builder.equal(builder.field(builder.use("cbrest"), "len"), builder.int_of(0)),
                            builder.option_none(string_type(builder)),
                            builder.option_some(string_type(builder), _utf8(builder, builder.use("cbrest"))),
                        ),
                        "callback",
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("mtext"), builder.string(CAST_MEMBER)),
                return_method(
                    builder,
                    _signature_call(builder, builder.use("iface"), builder.option_none(string_type(builder)), "cast"),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("mtext"), builder.string(CAST_REF_MEMBER)),
                return_method(
                    builder,
                    _signature_call(
                        builder, builder.use("iface"), builder.option_none(string_type(builder)), "cast_ref"
                    ),
                ),
            ),
            builder.let("member", builder.option_some(string_type(builder), builder.use("mtext"))),
            builder.if_only(
                builder.use("set"),
                return_method(builder, _signature_call(builder, builder.use("iface"), builder.use("member"), "set")),
            ),
            builder.if_only(
                builder.equal(builder.use("mtext"), builder.string("constructor")),
                return_method(builder, _signature_call(builder, builder.use("iface"), builder.use("member"), "ctor")),
            ),
            builder.let("op", _signature_call(builder, builder.use("iface"), builder.use("member"), "op")),
            builder.if_only(
                builder.call_method(builder.use("op"), "ok", builder.tuple()), return_method(builder, builder.use("op"))
            ),
            builder.return_(_signature_call(builder, builder.use("iface"), builder.use("member"), "get")),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_mangle",
        body(
            builder,
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "callback"),
                return_method(
                    builder,
                    builder.concatenate(
                        argument(builder, "iface"),
                        builder.string("." + CALLBACK_MEMBER),
                        builder.match_of(
                            argument(builder, "member"),
                            "__ev",
                            None,
                            builder.entry("some", builder.use("__ev")),
                            builder.entry("none", builder.string_constant("")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "cast"),
                return_method(
                    builder, builder.concatenate(argument(builder, "iface"), builder.string("." + CAST_MEMBER))
                ),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "cast_ref"),
                return_method(
                    builder, builder.concatenate(argument(builder, "iface"), builder.string("." + CAST_REF_MEMBER))
                ),
            ),
            builder.let(
                "mname",
                _some_string(builder, argument(builder, "member"), "import name of a member hook without a member"),
            ),
            builder.if_only(
                variant_is(builder, argument(builder, "kind"), "intrinsic"),
                return_method(builder, builder.use("mname")),
            ),
            builder.return_(
                builder.concatenate(
                    argument(builder, "iface"),
                    builder.string("."),
                    builder.use("mname"),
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
        "h_table",
        body(
            builder,
            builder.let("defs", builder.map_new(string_type(builder), lowered_object_type(builder, "idef"))),
            builder.let("typedefs", builder.map_new(string_type(builder), lowered_object_type(builder, "itype"))),
            builder.let("kind", builder.record(builder.entry("v", builder.string_constant("")))),
            builder.foreach(
                argument(builder, "defs"),
                "d0",
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("kind"), "v"),
                        builder.call_method(builder.use("d0"), "kind", builder.tuple()),
                    ),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("kind"), "v"), builder.string("typedef")),
                        builder.call_method(
                            builder.use("typedefs"),
                            "put",
                            builder.tuple(
                                builder.call_method(builder.use("d0"), "name", builder.tuple()),
                                builder.call_method(builder.use("d0"), "ty", builder.tuple()),
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(
                                builder.equal(builder.field(builder.use("kind"), "v"), builder.string("typedef"))
                            ),
                            and_bool(
                                builder,
                                builder.not_(
                                    builder.equal(builder.field(builder.use("kind"), "v"), builder.string("includes"))
                                ),
                                builder.not_(builder.call_method(builder.use("d0"), "partial", builder.tuple())),
                            ),
                        ),
                        builder.call_method(
                            builder.use("defs"),
                            "put",
                            builder.tuple(
                                builder.call_method(builder.use("d0"), "name", builder.tuple()), builder.use("d0")
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                argument(builder, "defs"),
                "d1",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.call_method(builder.use("d1"), "partial", builder.tuple()),
                        host_call(
                            builder,
                            "h_has",
                            builder.record(
                                builder.entry("defs", builder.use("defs")),
                                builder.entry("name", builder.call_method(builder.use("d1"), "name", builder.tuple())),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("d1"), "members", builder.tuple()),
                        "m",
                        push(
                            builder,
                            builder.call_method(
                                builder.call_method(
                                    builder.use("defs"),
                                    "get",
                                    builder.call_method(builder.use("d1"), "name", builder.tuple()),
                                ),
                                "members",
                                builder.tuple(),
                            ),
                            builder.use("m"),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                argument(builder, "defs"),
                "d2",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(builder.use("d2"), "kind", builder.tuple()), builder.string("includes")
                        ),
                        and_bool(
                            builder,
                            host_call(
                                builder,
                                "h_has",
                                builder.record(
                                    builder.entry("defs", builder.use("defs")),
                                    builder.entry(
                                        "name", builder.call_method(builder.use("d2"), "name", builder.tuple())
                                    ),
                                ),
                            ),
                            host_call(
                                builder,
                                "h_has",
                                builder.record(
                                    builder.entry("defs", builder.use("defs")),
                                    builder.entry(
                                        "name", builder.call_method(builder.use("d2"), "parent", builder.tuple())
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(
                            builder.call_method(
                                builder.use("defs"),
                                "get",
                                builder.call_method(builder.use("d2"), "parent", builder.tuple()),
                            ),
                            "members",
                            builder.tuple(),
                        ),
                        "m",
                        push(
                            builder,
                            builder.call_method(
                                builder.call_method(
                                    builder.use("defs"),
                                    "get",
                                    builder.call_method(builder.use("d2"), "name", builder.tuple()),
                                ),
                                "members",
                                builder.tuple(),
                            ),
                            builder.use("m"),
                        ),
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "itable",
                    builder.entry("defs", builder.use("defs")),
                    builder.entry("typedefs", builder.use("typedefs")),
                    builder.entry("events", argument(builder, "events")),
                )
            ),
        ),
    )

    out.append(builder.finish(builder.use("d")))
    definitions = []
    definitions.append(builder.entry("parse", builder.use("h_parse")))
    definitions.append(builder.entry("table", builder.use("h_table")))
    definitions.append(builder.entry("events", builder.use("h_events")))
    for function_name in [
        "has",
        "resolve",
        "kind",
        "abi_ret",
        "find",
        "mangle",
        "sig",
        "sig_name",
        "const_value",
        "ancestor",
        "ancestors",
    ]:
        definitions.append(builder.entry(function_name, builder.use("h_" + function_name)))
    for exported_object in [
        "itype",
        "iarg",
        "imember",
        "idef",
        "itable",
        "ifound",
        "iparam",
        "isig",
    ]:
        definitions.append(builder.entry(exported_object + "_t", object_type(builder, exported_object)))
    definitions.append(builder.entry("tkind_t", type_kind_type(builder)))
    definitions.append(builder.entry("mkind_t", hook_kind_type(builder)))
    for name in KIND_VARIANTS:
        definitions.append(builder.entry(name, builder.use(name)))
    out.append(builder.return_(builder.record(*definitions)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_out = []
    host_out.append(builder.let("k", builder.lower(builder.module_builder.sequence(out))))
    texts = []
    for file in SPEC_FILES:
        texts.append(
            builder.sequence(
                builder.let(
                    "f",
                    builder.field(builder.import_git("w", SPEC_REPO, SPEC_COMMIT), "ed", "idl", file),
                ),
                builder.return_(
                    _utf8(
                        builder,
                        builder.module_builder.as_(
                            builder.call_method(
                                builder.use("f"),
                                "read",
                                builder.record(
                                    builder.entry("offset", builder.int_of(0)),
                                    builder.entry("len", builder.field(builder.use("f"), "len")),
                                ),
                            ),
                            builder.list_type(builder.module_builder.types_byte()),
                        ),
                    )
                ),
            )
        )
        texts.append(builder.string("\n"))
    host_out.append(builder.let("text", builder.concatenate(*texts)))
    host_out.append(
        builder.let("spec_defs", builder.call(builder.field(builder.use("k"), "parse"), builder.use("text")))
    )
    host_out.append(
        builder.let("event_decls", builder.call(builder.field(builder.use("k"), "events"), _event_reads(builder)))
    )
    host_out.append(
        builder.let(
            "spec",
            builder.call(
                builder.field(builder.use("k"), "table"),
                builder.record(
                    builder.entry("defs", builder.use("spec_defs")), builder.entry("events", builder.use("event_decls"))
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
        "abi_ret",
        "find",
        "mangle",
        "sig",
        "sig_name",
        "const_value",
        "ancestor",
        "ancestors",
        "itype_t",
        "iarg_t",
        "imember_t",
        "idef_t",
        "itable_t",
        "ifound_t",
        "iparam_t",
        "isig_t",
        "tkind_t",
        "mkind_t",
        *KIND_VARIANTS,
    ]
    host_exports = []
    for name in names:
        host_exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    host_exports.append(builder.entry("spec_defs", builder.use("spec_defs")))
    host_exports.append(builder.entry("spec", builder.use("spec")))
    host_out.append(builder.return_(builder.record(*host_exports)))

    top = []
    top.append(builder.let("s", builder.lower(builder.module_builder.sequence(host_out))))
    exports = []
    for name in names:
        exports.append(builder.entry(name, builder.field(builder.use("s"), name)))
    exports.append(builder.entry("spec_defs", builder.field(builder.use("s"), "spec_defs")))
    exports.append(builder.entry("spec", builder.field(builder.use("s"), "spec")))
    top.append(builder.return_(builder.record(*exports)))
    return top
