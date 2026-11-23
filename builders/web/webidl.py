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
    a,
    accessor,
    and_b,
    body,
    bool_t,
    count_let,
    count_loop,
    def_iface,
    def_obj,
    dfalse,
    fn_impl,
    hf,
    in_,
    int_t,
    lt,
    lv,
    marker_type,
    mk,
    num,
    or_b,
    push,
    ret_m,
    str_,
    t,
    to_str,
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


def _opt_str(e):
    return e.call(e.mb.types_option(), str_(e))


def _opt_int(e):
    return e.call(e.mb.types_option(), int_t(e))


def _some_str(e, opt, what):
    """The string of the option `opt`; none is a misuse of a `what` without one (the kinds without a member or an
    interface return before any read)."""
    return e.match_of(
        opt,
        "__s",
        None,
        e.p("some", e.v("__s")),
        e.p("none", e.mb.panic(e.s("webidl: " + what))),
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
TKINDS = [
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
MKINDS = ["op", "get", "set", "ctor", "const", "callback", "cast", "cast_ref", "global", "intrinsic"]
# The variant constructors webidl.atz exports: `tk_<kind>` and `mk_<kind>`, each called with `()`.
KIND_VARIANTS = ["tk_" + n for n in TKINDS] + ["mk_" + n for n in MKINDS]


def kind_eq(e, mine, theirs, names):
    """Whether two kind values of the same union (its variants `names`) are the same variant."""
    return e.match_of(mine, "__k", None, *[e.p(n, variant_is(e, theirs, n)) for n in names])


def kind_name(e, kind, names):
    """The variant name of the kind value `kind` (one of the union's variants `names`: `TKINDS` or `MKINDS`)."""
    return e.match_of(kind, "__k", None, *[e.p(n, e.dstr(n)) for n in names])


def tkind_t(e):
    return e.fld(e.v("tkind_u"), "type")


def mkind_t(e):
    return e.fld(e.v("mkind_u"), "type")


def ltkind(e, name):
    """In a staged body of webidl.atz: the `tkind` value `name`."""
    return e.call(e.lower_v("tk_" + name), e.tup())


def lmkind(e, name):
    """In a staged body of webidl.atz: the `mkind` value `name`."""
    return e.call(e.lower_v("mk_" + name), e.tup())


def tkind_slot(e, name):
    """In a staged body of webidl.atz: the initial `tkind` value `name` of a record component assigned later (the
    component's type is its initializer's: the whole union, declared here, since a component is not narrowed as a
    binding is)."""
    return e.mb.as_(ltkind(e, name), e.lower(tkind_t(e)))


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


def _fn_def(e, out, name, arg_type, ret):
    return target_mb.fn_def(e, out, "webidl", name, arg_type, ret)


def _fn_impl_void(e, out, name, body_expr):
    sig = e.fn_sigs.pop(name)
    out.append(e.func_impl(e.v(name + "_b"), sig[0], e.option_type_none(), sig[2], e.stage(body_expr)))


def _lex_t(e):
    return t(e, "lex")


def _cur_t(e):
    return t(e, "cur")


def _lc(e):
    return e.rec(e.p("lex", _lex_t(e)), e.p("cur", _cur_t(e)))


def _lc_args(e, *extra):
    return e.rec(e.p("lex", a(e, "lex")), e.p("cur", a(e, "cur")), *extra)


def _peek(e):
    return hf(e, "h_peek", _lc_args(e))


def _next(e):
    return hf(e, "h_next", _lc_args(e))


def _next_text(e):
    return e.call_m(_next(e), "text", e.tup())


def _accept(e, text):
    return hf(e, "h_accept", _lc_args(e, e.p("text", e.s(text))))


def _expect(e, text):
    return hf(e, "h_expect", _lc_args(e, e.p("text", e.s(text))))


def _skip_balanced(e, close):
    return hf(e, "h_skip_balanced", _lc_args(e, e.p("close", e.s(close))))


def _parse_type(e):
    return hf(e, "h_type", _lc_args(e))


def _byte_is(e, n, c):
    return e.eq(n, num(e, ord(c)))


def _sig_of(e):
    return mk(
        e,
        "isig",
        e.p("ok", e.fld(e.v("st"), "ok")),
        e.p("err", e.fld(e.v("st"), "err")),
        e.p("iface", e.fld(e.v("st"), "iface")),
        e.p("member", e.fld(e.v("st"), "member")),
        e.p("base", e.fld(e.v("st"), "base")),
        e.p("kind", a(e, "kind")),
        e.p("self", e.fld(e.v("st"), "self")),
        e.p("args", e.v("args")),
        e.p("ret_out", e.fld(e.v("st"), "ret_out")),
        e.p("ret_kind", e.fld(e.v("st"), "ret_kind")),
        e.p("ret_iface", e.fld(e.v("st"), "ret_iface")),
        e.p("cb_args", e.v("cb_args")),
        e.p("cb_ret", e.fld(e.v("st"), "cb_ret")),
    )


def _intrinsic_sigs(e):
    """In `h_sig`, kind `intrinsic`: the signature of the intrinsic `member` (`INTRINSICS`), handles of any
    interface."""
    out = []
    for name, (params, ret) in INTRINSICS.items():
        pushes = []
        for kind in params:
            pushes.append(
                push(
                    e,
                    e.v("args"),
                    mk(
                        e,
                        "iparam",
                        e.p("optional", e.b(False)),
                        e.p("nullable", e.b(False)),
                        e.p("kind", ltkind(e, kind)),
                        e.p("iface", e.opt_none(str_(e))),
                    ),
                )
            )
        out.append(
            e.if_only(
                e.eq(e.v("mname"), e.s(name)),
                e.seq(
                    *pushes,
                    e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, ret)),
                    ret_m(e, _sig_of(e)),
                ),
            )
        )
    out.append(_sig_err(e, e.cat(e.s("no intrinsic "), e.v("mname"))))
    return out


def _sig_err(e, message):
    return e.seq(
        e.mb.set(e.fld(e.v("st"), "ok"), e.b(False)),
        e.mb.set(e.fld(e.v("st"), "err"), message),
        ret_m(e, _sig_of(e)),
    )


def _sig_call(e, iface, member, kind):
    return hf(
        e,
        "h_sig",
        e.rec(
            e.p("table", a(e, "table")),
            e.p("iface", iface),
            e.p("member", member),
            e.p("kind", lmkind(e, kind)),
        ),
    )


def _in_range(e, n, lo, hi):
    return and_b(e, e.mb.operator_ge(n, num(e, ord(lo))), e.mb.operator_le(n, num(e, ord(hi))))


def _utf8(e, bytes_):
    return e.match_of(
        e.call(e.eval_builtin("str_from_utf8"), bytes_),
        "__s",
        None,
        e.p("some", e.v("__s")),
        e.p("none", e.mb.panic(e.s("webidl: spec text is not valid UTF-8"))),
    )


def _event_iface_body(e):
    """`h_event_iface({table, event})`: the static interface of the event type `event` (a key of `table.events`, the
    spec's event data: the interfaces every spec declares for it, "" for a declaration naming none), the nearest
    interface every declared one is or inherits from (the meet along `parent`); "" when they meet nowhere. Every event
    is an `Event`: a declaration naming no interface, or one the table lacks, is only known to be one (it meets at
    `Event`)."""

    def cell():
        return e.fld(e.v("common"), "v")

    def defs():
        return e.call_m(a(e, "table"), "defs", e.tup())

    return body(
        e,
        e.let("common", e.rec(e.p("v", e.list_new(str_(e))), e.p("first", target_mb.dtrue(e)))),
        e.foreach(
            e.call_m(e.call_m(a(e, "table"), "events", e.tup()), "get", a(e, "event")),
            "di",
            e.seq(
                # the declared interface and the ones it inherits from, nearest first
                e.let("chain", e.list_new(str_(e))),
                e.let("cur", e.rec(e.p("v", e.v("di")))),
                e.if_else(
                    e.call_m(defs(), "has", e.v("di")),
                    e.mb.labeled(
                        "walk",
                        e.mb.loop(
                            e.seq(
                                push(e, e.v("chain"), e.fld(e.v("cur"), "v")),
                                e.let(
                                    "par", e.call_m(e.call_m(defs(), "get", e.fld(e.v("cur"), "v")), "parent", e.tup())
                                ),
                                e.if_only(
                                    e.not_(e.call_m(defs(), "has", e.v("par"))),
                                    e.mb.return_label("walk"),
                                ),
                                e.mb.set(e.fld(e.v("cur"), "v"), e.v("par")),
                            )
                        ),
                    ),
                    push(e, e.v("chain"), e.s("Event")),
                ),
                e.if_else(
                    e.fld(e.v("common"), "first"),
                    e.seq(
                        e.mb.set(cell(), e.v("chain")),
                        e.mb.set(e.fld(e.v("common"), "first"), dfalse(e)),
                    ),
                    e.seq(
                        e.let("kept", e.list_new(str_(e))),
                        e.foreach(
                            cell(),
                            "ci",
                            e.seq(
                                e.let("inc", e.rec(e.p("v", dfalse(e)))),
                                e.foreach(
                                    e.v("chain"),
                                    "hi",
                                    e.if_only(
                                        e.eq(e.v("hi"), e.v("ci")),
                                        e.mb.set(e.fld(e.v("inc"), "v"), target_mb.dtrue(e)),
                                    ),
                                ),
                                e.if_only(e.fld(e.v("inc"), "v"), push(e, e.v("kept"), e.v("ci"))),
                            ),
                        ),
                        e.mb.set(cell(), e.v("kept")),
                    ),
                ),
            ),
        ),
        e.if_only(e.mb.operator_gt(e.fld(cell(), "len"), num(e, 0)), ret_m(e, e.call_m(cell(), "get", e.int_of(0)))),
        e.ret(e.dstr("")),
    )


def _event_reads(e):
    """The bytes of every file of the spec's event data (`SPEC_EVENT_FILES`), in order: `h_events`'s argument."""
    byte_list = e.list_type(e.mb.types_byte())
    reads = []
    for file in SPEC_EVENT_FILES:
        reads.append(
            e.seq(
                e.let("f", e.fld(e.import_git("w", SPEC_REPO, SPEC_COMMIT), "ed", "events", file)),
                e.ret(
                    e.mb.as_(
                        e.call_m(
                            e.v("f"), "read", e.rec(e.p("offset", e.int_of(0)), e.p("len", e.fld(e.v("f"), "len")))
                        ),
                        byte_list,
                    )
                ),
            )
        )
    return e.list_new(byte_list, *reads)


def _events_body(e):
    """`h_events(files)`: every event type of the spec's event data (`files`, each file's bytes, parsed with
    json-dynamic.atz's parser) -> the interface of each of its declarations, in file order ("" for one naming
    none). A compiled function, like `h_parse`: evaluated at the module's level the walk was most of the module's
    compile. The walk: depth 1 a file's document, 2 its `events` array, 3 an event (its `type` and `interface`
    strings)."""

    def st(f):
        return e.fld(e.v("est"), f)

    def depth_is(n):
        return e.eq(st("depth"), e.int_of(n))

    def dec(f):
        return e.mb.set(st(f), e.mb.operator_sub(st(f), e.int_of(1)))

    commit = e.if_only(
        and_b(e, depth_is(3), e.eq(st("section"), e.s("events"))),
        e.seq(
            e.if_only(
                e.eq(st("ty"), e.s("")),
                e.mb.panic(e.s("webidl: an event of the spec's event data has no type")),
            ),
            e.let(
                "ifaces",
                e.if_else(
                    e.call_m(e.v("decls"), "has", st("ty")),
                    e.call_m(e.v("decls"), "get", st("ty")),
                    e.list_new(str_(e)),
                ),
            ),
            push(e, e.v("ifaces"), st("iface")),
            e.call_m(e.v("decls"), "put", e.tup(st("ty"), e.v("ifaces"))),
        ),
    )

    def jd(obj):
        return e.lower(e.fld(e.v("jd"), obj, "new"))

    return body(
        e,
        e.let("decls", e.map_new(str_(e), e.list_type(str_(e)))),
        e.foreach(
            e.v("arg"),
            "efile",
            e.seq(
                e.let(
                    "ejp",
                    e.call(
                        jd("parser"),
                        e.call(
                            jd("reader"),
                            e.rec(e.p("bytes", target_mb.ubytes(e, e.v("efile"))), e.p("pos", e.int_of(0))),
                        ),
                    ),
                ),
                e.let(
                    "est",
                    e.rec(
                        e.p("depth", e.int_of(0)),
                        e.p("section", e.dstr("")),
                        e.p("key3", e.dstr("")),
                        e.p("ty", e.dstr("")),
                        e.p("iface", e.dstr("")),
                    ),
                ),
                e.mb.labeled(
                    "edoc",
                    e.mb.loop(
                        e.match_of(
                            e.call_m(e.v("ejp"), "next", e.tup()),
                            "ev",
                            e.seq(),
                            e.p("end", e.mb.return_label("edoc")),
                            e.p("error", e.mb.panic(e.s("webidl: a file of the spec's event data is not json"))),
                            e.p(
                                "object_begin",
                                e.seq(
                                    e.incr(st("depth")),
                                    e.if_only(
                                        depth_is(3),
                                        e.seq(e.mb.set(st("ty"), e.dstr("")), e.mb.set(st("iface"), e.dstr(""))),
                                    ),
                                ),
                            ),
                            e.p("object_end", e.seq(commit, dec("depth"))),
                            e.p("array_begin", e.incr(st("depth"))),
                            e.p("array_end", dec("depth")),
                            e.p(
                                "key",
                                e.seq(
                                    e.let("kk", target_mb.ustr(e, e.v("ev"), "webidl")),
                                    e.if_only(depth_is(1), e.mb.set(st("section"), e.v("kk"))),
                                    e.if_only(depth_is(3), e.mb.set(st("key3"), e.v("kk"))),
                                ),
                            ),
                            e.p(
                                "string",
                                e.if_only(
                                    depth_is(3),
                                    e.seq(
                                        e.let("sv", target_mb.ustr(e, e.v("ev"), "webidl")),
                                        e.if_only(e.eq(st("key3"), e.s("type")), e.mb.set(st("ty"), e.v("sv"))),
                                        e.if_only(e.eq(st("key3"), e.s("interface")), e.mb.set(st("iface"), e.v("sv"))),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        ),
        e.ret(e.v("decls")),
    )


def _itype(e, name, nullable, args):
    return mk(e, "itype", e.p("name", name), e.p("nullable", nullable), e.p("args", args))


def _imember(e, kind, name, ty, args, readonly, static_, special):
    return _imember_value(e, kind, name, ty, args, readonly, static_, special, e.dstr(""))


def _imember_value(e, kind, name, ty, args, readonly, static_, special, value):
    return mk(
        e,
        "imember",
        e.p("kind", kind),
        e.p("name", name),
        e.p("ty", ty),
        e.p("args", args),
        e.p("readonly", readonly),
        e.p("static_", static_),
        e.p("special", special),
        e.p("value", value),
    )


def _ifound(e, found, iface, member, count):
    return mk(
        e,
        "ifound",
        e.p("found", found),
        e.p("iface", iface),
        e.p("member", member),
        e.p("count", count),
    )


def _no_member(e):
    return _imember(
        e,
        e.dstr(""),
        e.dstr(""),
        _no_type(e),
        e.list_new(lt(e, "iarg")),
        e.b(False),
        e.b(False),
        e.dstr(""),
    )


BUF_NAMES = [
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


def _no_type(e):
    return _itype(e, e.dstr("undefined"), e.b(False), e.list_new(lt(e, "itype")))


def _idef(e, kind, name, parent, partial, members, ty):
    return mk(
        e,
        "idef",
        e.p("kind", kind),
        e.p("name", name),
        e.p("parent", parent),
        e.p("partial", partial),
        e.p("members", members),
        e.p("strings", e.list_new(str_(e))),
        e.p("ty", ty),
    )


def _push_def(e, def_):
    return push(e, a(e, "out"), def_)


def module(e):
    x = []
    x.append(e.let("d", e.define()))
    for u, names in [("tkind", TKINDS), ("mkind", MKINDS)]:
        x.append(e.let(u + "_u", e.call_m0(e.v("d"), "union")))
        for name in names:
            x.append(
                e.let(
                    u[0] + "k_" + name,
                    e.call_m(
                        e.v(u + "_u"),
                        "variant",
                        e.rec(e.p("tag", e.s(name)), e.p("type_ref", e.tup())),
                    ),
                )
            )
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("jd", e.import_local("jd", "json-dynamic.atz")))
    x.append(e.option_type_let())
    def_obj(e, x, "tok", "webidl token", e.rec(e.p("kind", str_(e)), e.p("text", str_(e))))
    accessor(e, x, "tok", "kind", str_(e))
    accessor(e, x, "tok", "text", str_(e))
    def_obj(
        e,
        x,
        "lex",
        "webidl token stream",
        e.rec(e.p("toks", e.map_type(str_(e), t(e, "tok"))), e.p("n", int_t(e))),
    )
    accessor(e, x, "lex", "toks", e.map_type(str_(e), t(e, "tok")))
    accessor(e, x, "lex", "n", int_t(e))
    def_obj(e, x, "cur", "webidl cursor", e.rec(e.p("i", int_t(e))))
    accessor(e, x, "cur", "i", int_t(e))
    x.append(
        e.method_impl(
            e.v("cur"),
            "adv",
            e.tup(),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(e.incr(in_(e, "i"))),
        )
    )
    def_obj(
        e,
        x,
        "itype",
        "webidl type",
        e.rec(
            e.p("name", str_(e)),
            e.p("nullable", bool_t(e)),
            e.p("args", e.list_type(t(e, "itype"))),
        ),
    )
    accessor(e, x, "itype", "name", str_(e))
    accessor(e, x, "itype", "nullable", bool_t(e))
    accessor(e, x, "itype", "args", e.list_type(t(e, "itype")))
    def_obj(
        e,
        x,
        "iarg",
        "webidl argument",
        e.rec(
            e.p("name", str_(e)),
            e.p("ty", t(e, "itype")),
            e.p("optional", bool_t(e)),
            e.p("variadic", bool_t(e)),
        ),
    )
    accessor(e, x, "iarg", "name", str_(e))
    accessor(e, x, "iarg", "ty", t(e, "itype"))
    accessor(e, x, "iarg", "optional", bool_t(e))
    accessor(e, x, "iarg", "variadic", bool_t(e))
    def_obj(
        e,
        x,
        "imember",
        "webidl member",
        e.rec(
            e.p("kind", str_(e)),
            e.p("name", str_(e)),
            e.p("ty", t(e, "itype")),
            e.p("args", e.list_type(t(e, "iarg"))),
            e.p("readonly", bool_t(e)),
            e.p("static_", bool_t(e)),
            e.p("special", str_(e)),
            e.p("value", str_(e)),
        ),
    )
    accessor(e, x, "imember", "value", str_(e))
    accessor(e, x, "imember", "kind", str_(e))
    accessor(e, x, "imember", "name", str_(e))
    accessor(e, x, "imember", "ty", t(e, "itype"))
    accessor(e, x, "imember", "args", e.list_type(t(e, "iarg")))
    accessor(e, x, "imember", "readonly", bool_t(e))
    accessor(e, x, "imember", "static_", bool_t(e))
    accessor(e, x, "imember", "special", str_(e))
    def_obj(
        e,
        x,
        "idef",
        "webidl definition",
        e.rec(
            e.p("kind", str_(e)),
            e.p("name", str_(e)),
            e.p("parent", str_(e)),
            e.p("partial", bool_t(e)),
            e.p("members", e.list_type(t(e, "imember"))),
            e.p("strings", e.list_type(str_(e))),
            e.p("ty", t(e, "itype")),
        ),
    )
    accessor(e, x, "idef", "kind", str_(e))
    accessor(e, x, "idef", "name", str_(e))
    accessor(e, x, "idef", "parent", str_(e))
    accessor(e, x, "idef", "partial", bool_t(e))
    accessor(e, x, "idef", "members", e.list_type(t(e, "imember")))
    accessor(e, x, "idef", "strings", e.list_type(str_(e)))
    accessor(e, x, "idef", "ty", t(e, "itype"))
    def_obj(
        e,
        x,
        "itable",
        "webidl definition table",
        e.rec(
            e.p("defs", e.map_type(str_(e), t(e, "idef"))),
            e.p("typedefs", e.map_type(str_(e), t(e, "itype"))),
            e.p("events", e.map_type(str_(e), e.list_type(str_(e)))),
        ),
    )
    accessor(e, x, "itable", "defs", e.map_type(str_(e), t(e, "idef")))
    accessor(e, x, "itable", "typedefs", e.map_type(str_(e), t(e, "itype")))
    accessor(e, x, "itable", "events", e.map_type(str_(e), e.list_type(str_(e))))
    def_obj(
        e,
        x,
        "ifound",
        "webidl member lookup",
        e.rec(
            e.p("found", bool_t(e)),
            e.p("iface", str_(e)),
            e.p("member", t(e, "imember")),
            e.p("count", int_t(e)),
        ),
    )
    accessor(e, x, "ifound", "found", bool_t(e))
    accessor(e, x, "ifound", "iface", str_(e))
    accessor(e, x, "ifound", "member", t(e, "imember"))
    accessor(e, x, "ifound", "count", int_t(e))
    def_obj(
        e,
        x,
        "iparam",
        "webidl abi parameter",
        e.rec(
            e.p("optional", bool_t(e)),
            e.p("nullable", bool_t(e)),
            e.p("kind", tkind_t(e)),
            e.p("iface", _opt_str(e)),
        ),
    )
    accessor(e, x, "iparam", "optional", bool_t(e))
    accessor(e, x, "iparam", "nullable", bool_t(e))
    accessor(e, x, "iparam", "kind", tkind_t(e))
    accessor(e, x, "iparam", "iface", _opt_str(e))
    def_obj(
        e,
        x,
        "isig",
        "webidl abi signature",
        e.rec(
            e.p("ok", bool_t(e)),
            e.p("err", str_(e)),
            e.p("iface", str_(e)),
            e.p("member", _opt_str(e)),
            e.p("base", _opt_str(e)),
            e.p("kind", mkind_t(e)),
            e.p("self", bool_t(e)),
            e.p("args", e.list_type(t(e, "iparam"))),
            e.p("ret_out", bool_t(e)),
            e.p("ret_kind", tkind_t(e)),
            e.p("ret_iface", _opt_str(e)),
            e.p("cb_args", e.list_type(t(e, "iparam"))),
            e.p("cb_ret", tkind_t(e)),
        ),
    )
    for f in ["ok", "self", "ret_out"]:
        accessor(e, x, "isig", f, bool_t(e))
    for f in ["err", "iface"]:
        accessor(e, x, "isig", f, str_(e))
    accessor(e, x, "isig", "kind", mkind_t(e))
    for f in ["ret_kind", "cb_ret"]:
        accessor(e, x, "isig", f, tkind_t(e))
    for f in ["member", "base", "ret_iface"]:
        accessor(e, x, "isig", f, _opt_str(e))
    accessor(e, x, "isig", "args", e.list_type(t(e, "iparam")))
    accessor(e, x, "isig", "cb_args", e.list_type(t(e, "iparam")))
    for vo in [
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
        def_iface(e, x, vo + "_m")
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))

    _fn_def(e, x, "h_lex", str_(e), _lex_t(e))
    _fn_def(e, x, "h_peek", _lc(e), str_(e))
    _fn_def(e, x, "h_next", _lc(e), t(e, "tok"))
    _fn_def(
        e,
        x,
        "h_accept",
        e.rec(e.p("lex", _lex_t(e)), e.p("cur", _cur_t(e)), e.p("text", str_(e))),
        bool_t(e),
    )
    _fn_def(
        e,
        x,
        "h_expect",
        e.rec(e.p("lex", _lex_t(e)), e.p("cur", _cur_t(e)), e.p("text", str_(e))),
        e.tup(),
    )
    _fn_def(
        e,
        x,
        "h_skip_balanced",
        e.rec(e.p("lex", _lex_t(e)), e.p("cur", _cur_t(e)), e.p("close", str_(e))),
        e.tup(),
    )
    _fn_def(e, x, "h_skip_ext", _lc(e), e.tup())
    _fn_def(e, x, "h_skip_to_semi", _lc(e), e.tup())
    _fn_def(e, x, "h_skip_default", _lc(e), e.tup())
    _fn_def(e, x, "h_type", _lc(e), t(e, "itype"))
    _fn_def(
        e,
        x,
        "h_type_args",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "itype"))),
        ),
        e.tup(),
    )
    _fn_def(
        e,
        x,
        "h_union_rest",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "itype"))),
        ),
        e.tup(),
    )
    _fn_def(
        e,
        x,
        "h_args",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "iarg"))),
        ),
        e.tup(),
    )
    _fn_def(e, x, "h_member", _lc(e), t(e, "imember"))
    _fn_def(
        e,
        x,
        "h_members",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "imember"))),
        ),
        e.tup(),
    )
    _fn_def(
        e,
        x,
        "h_enum_values",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(str_(e))),
        ),
        e.tup(),
    )
    _fn_def(
        e,
        x,
        "h_def",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "idef"))),
        ),
        bool_t(e),
    )
    _fn_def(
        e,
        x,
        "h_defs",
        e.rec(
            e.p("lex", _lex_t(e)),
            e.p("cur", _cur_t(e)),
            e.p("out", e.list_type(t(e, "idef"))),
        ),
        e.tup(),
    )
    _fn_def(e, x, "h_parse", str_(e), e.list_type(t(e, "idef")))
    _fn_def(e, x, "h_events", e.list_type(e.list_type(e.mb.types_byte())), e.map_type(str_(e), e.list_type(str_(e))))
    _fn_def(
        e,
        x,
        "h_table",
        e.rec(
            e.p("defs", e.list_type(t(e, "idef"))),
            e.p("events", e.map_type(str_(e), e.list_type(str_(e)))),
        ),
        t(e, "itable"),
    )
    _fn_def(
        e,
        x,
        "h_has",
        e.rec(e.p("defs", e.map_type(str_(e), t(e, "idef"))), e.p("name", str_(e))),
        bool_t(e),
    )
    _fn_def(
        e,
        x,
        "h_has_td",
        e.rec(e.p("typedefs", e.map_type(str_(e), t(e, "itype"))), e.p("name", str_(e))),
        bool_t(e),
    )
    _fn_def(
        e,
        x,
        "h_resolve",
        e.rec(e.p("table", t(e, "itable")), e.p("ty", t(e, "itype"))),
        t(e, "itype"),
    )
    _fn_def(
        e,
        x,
        "h_kind",
        e.rec(e.p("table", t(e, "itable")), e.p("ty", t(e, "itype"))),
        tkind_t(e),
    )
    _fn_def(
        e,
        x,
        "h_param",
        e.rec(
            e.p("table", t(e, "itable")),
            e.p("ty", t(e, "itype")),
            e.p("optional", bool_t(e)),
        ),
        t(e, "iparam"),
    )
    _fn_def(
        e,
        x,
        "h_sig",
        e.rec(
            e.p("table", t(e, "itable")),
            e.p("iface", str_(e)),
            e.p("member", _opt_str(e)),
            e.p("kind", mkind_t(e)),
        ),
        t(e, "isig"),
    )
    _fn_def(
        e,
        x,
        "h_sig_name",
        e.rec(e.p("table", t(e, "itable")), e.p("name", str_(e))),
        t(e, "isig"),
    )
    _fn_def(
        e,
        x,
        "h_handle_iface",
        e.rec(e.p("table", t(e, "itable")), e.p("kind", tkind_t(e)), e.p("name", str_(e))),
        _opt_str(e),
    )
    _fn_def(
        e,
        x,
        "h_ancestor",
        e.rec(e.p("table", t(e, "itable")), e.p("iface", str_(e)), e.p("of", _opt_str(e))),
        bool_t(e),
    )
    _fn_def(
        e,
        x,
        "h_event_iface",
        e.rec(e.p("table", t(e, "itable")), e.p("event", str_(e))),
        str_(e),
    )
    _fn_def(
        e,
        x,
        "h_ancestors",
        e.rec(e.p("table", t(e, "itable")), e.p("iface", str_(e))),
        e.list_type(str_(e)),
    )
    _fn_def(
        e,
        x,
        "h_abi_ret",
        e.rec(e.p("table", t(e, "itable")), e.p("ty", t(e, "itype"))),
        e.rec(e.p("out", bool_t(e)), e.p("kind", tkind_t(e)), e.p("iface", _opt_str(e))),
    )
    _fn_def(
        e,
        x,
        "h_find",
        e.rec(
            e.p("table", t(e, "itable")),
            e.p("iface", str_(e)),
            e.p("member", str_(e)),
            e.p("kind", str_(e)),
            e.p("index", _opt_int(e)),
        ),
        t(e, "ifound"),
    )
    _fn_def(
        e,
        x,
        "h_mangle",
        e.rec(e.p("iface", str_(e)), e.p("member", _opt_str(e)), e.p("kind", mkind_t(e))),
        str_(e),
    )
    _fn_def(e, x, "h_number", str_(e), e.types_double())
    _fn_def(
        e,
        x,
        "h_const_value",
        e.rec(e.p("table", t(e, "itable")), e.p("iface", str_(e)), e.p("member", str_(e))),
        e.types_double(),
    )
    _fn_def(
        e,
        x,
        "h_split_overload",
        str_(e),
        e.rec(e.p("base", str_(e)), e.p("index", _opt_int(e))),
    )

    emit = e.seq(
        e.if_only(
            e.mb.operator_gt(e.fld(e.v("st"), "n"), num(e, 0)),
            e.seq(
                e.call_m(
                    e.v("toks"),
                    "put",
                    e.tup(
                        to_str(e, e.fld(e.v("st"), "count")),
                        mk(
                            e,
                            "tok",
                            e.p("kind", e.dstr("id")),
                            e.p("text", _utf8(e, e.fld(e.v("st"), "tok"))),
                        ),
                    ),
                ),
                e.incr(e.fld(e.v("st"), "count")),
                e.mb.set(e.fld(e.v("st"), "tok"), e.list_new(e.mb.types_byte())),
                e.mb.set(e.fld(e.v("st"), "n"), e.int_of(0)),
            ),
        )
    )
    push_byte = e.seq(push(e, e.fld(e.v("st"), "tok"), e.v("b")), e.incr(e.fld(e.v("st"), "n")))
    emit_sym = e.seq(
        e.call_m(
            e.v("toks"),
            "put",
            e.tup(
                to_str(e, e.fld(e.v("st"), "count")),
                mk(
                    e,
                    "tok",
                    e.p("kind", e.dstr("sym")),
                    e.p("text", _utf8(e, e.list_new(e.mb.types_byte(), e.v("b")))),
                ),
            ),
        ),
        e.incr(e.fld(e.v("st"), "count")),
    )
    emit_str = e.seq(
        e.call_m(
            e.v("toks"),
            "put",
            e.tup(
                to_str(e, e.fld(e.v("st"), "count")),
                mk(
                    e,
                    "tok",
                    e.p("kind", e.dstr("str")),
                    e.p("text", _utf8(e, e.fld(e.v("st"), "tok"))),
                ),
            ),
        ),
        e.incr(e.fld(e.v("st"), "count")),
        e.mb.set(e.fld(e.v("st"), "tok"), e.list_new(e.mb.types_byte())),
        e.mb.set(e.fld(e.v("st"), "n"), e.int_of(0)),
    )
    is_word_char = or_b(
        e,
        _in_range(e, e.v("n"), "a", "z"),
        or_b(
            e,
            _in_range(e, e.v("n"), "A", "Z"),
            or_b(
                e,
                _in_range(e, e.v("n"), "0", "9"),
                or_b(e, _byte_is(e, e.v("n"), "_"), _byte_is(e, e.v("n"), "-")),
            ),
        ),
    )
    numeric_word = and_b(
        e,
        e.mb.operator_gt(e.fld(e.v("st"), "n"), num(e, 0)),
        or_b(
            e,
            _in_range(e, e.fld(e.v("st"), "first"), "0", "9"),
            _byte_is(e, e.fld(e.v("st"), "first"), "-"),
        ),
    )
    is_space = or_b(
        e,
        _byte_is(e, e.v("n"), " "),
        or_b(
            e,
            _byte_is(e, e.v("n"), "\n"),
            or_b(e, _byte_is(e, e.v("n"), "\t"), _byte_is(e, e.v("n"), "\r")),
        ),
    )
    plain = e.if_else(
        _byte_is(e, e.v("n"), "/"),
        e.seq(emit, e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(1))),
        e.if_else(
            _byte_is(e, e.v("n"), '"'),
            e.seq(emit, e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(4))),
            e.if_else(
                is_word_char,
                e.seq(
                    e.if_only(
                        e.eq(e.fld(e.v("st"), "n"), num(e, 0)),
                        e.mb.set(e.fld(e.v("st"), "first"), e.v("n")),
                    ),
                    push_byte,
                ),
                e.if_else(
                    and_b(e, _byte_is(e, e.v("n"), "."), numeric_word),
                    push_byte,
                    e.if_else(is_space, emit, e.seq(emit, emit_sym)),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_lex",
        body(
            e,
            e.let("toks", e.map_new(str_(e), lt(e, "tok"))),
            e.let(
                "st",
                e.rec(
                    e.p("mode", e.int_of(0)),
                    e.p("tok", e.list_new(e.mb.types_byte())),
                    e.p("n", e.int_of(0)),
                    e.p("first", e.int_of(0)),
                    e.p("count", e.int_of(0)),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let("n", e.mb.as_(e.v("b"), int_t(e))),
                    e.let("mode", e.fld(e.v("st"), "mode")),
                    e.if_else(
                        e.eq(e.v("mode"), num(e, 1)),
                        e.if_else(
                            _byte_is(e, e.v("n"), "/"),
                            e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(2)),
                            e.if_else(
                                _byte_is(e, e.v("n"), "*"),
                                e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(3)),
                                e.mb.panic(e.s("webidl: stray '/'")),
                            ),
                        ),
                        e.if_else(
                            e.eq(e.v("mode"), num(e, 2)),
                            e.if_only(
                                _byte_is(e, e.v("n"), "\n"),
                                e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(0)),
                            ),
                            e.if_else(
                                e.eq(e.v("mode"), num(e, 3)),
                                e.if_only(
                                    _byte_is(e, e.v("n"), "*"),
                                    e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(5)),
                                ),
                                e.if_else(
                                    e.eq(e.v("mode"), num(e, 5)),
                                    e.if_else(
                                        _byte_is(e, e.v("n"), "/"),
                                        e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(0)),
                                        e.if_only(
                                            e.not_(_byte_is(e, e.v("n"), "*")),
                                            e.mb.set(e.fld(e.v("st"), "mode"), e.int_of(3)),
                                        ),
                                    ),
                                    e.if_else(
                                        e.eq(e.v("mode"), num(e, 4)),
                                        e.if_else(
                                            _byte_is(e, e.v("n"), '"'),
                                            e.seq(
                                                emit_str,
                                                e.mb.set(
                                                    e.fld(e.v("st"), "mode"),
                                                    e.int_of(0),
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
            e.ret(
                mk(
                    e,
                    "lex",
                    e.p("toks", e.v("toks")),
                    e.p("n", e.fld(e.v("st"), "count")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_peek",
        body(
            e,
            e.if_only(
                e.mb.operator_ge(
                    e.call_m(a(e, "cur"), "i", e.tup()),
                    e.call_m(a(e, "lex"), "n", e.tup()),
                ),
                ret_m(e, e.dstr("")),
            ),
            e.ret(
                e.call_m(
                    e.call_m(
                        e.call_m(a(e, "lex"), "toks", e.tup()),
                        "get",
                        to_str(e, e.call_m(a(e, "cur"), "i", e.tup())),
                    ),
                    "text",
                    e.tup(),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_next",
        body(
            e,
            e.if_only(
                e.mb.operator_ge(
                    e.call_m(a(e, "cur"), "i", e.tup()),
                    e.call_m(a(e, "lex"), "n", e.tup()),
                ),
                e.mb.panic(e.s("webidl: unexpected end of input")),
            ),
            e.let(
                "t",
                e.call_m(
                    e.call_m(a(e, "lex"), "toks", e.tup()),
                    "get",
                    to_str(e, e.call_m(a(e, "cur"), "i", e.tup())),
                ),
            ),
            e.call_m(a(e, "cur"), "adv", e.tup()),
            e.ret(e.v("t")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_accept",
        body(
            e,
            e.if_only(e.not_(e.eq(_peek(e), a(e, "text"))), ret_m(e, dfalse(e))),
            e.call_m(a(e, "cur"), "adv", e.tup()),
            e.ret(e.b(True)),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_expect",
        e.seq(
            e.let("t", _next_text(e)),
            e.if_only(
                e.not_(e.eq(e.v("t"), a(e, "text"))),
                e.mb.panic(
                    e.cat(
                        e.s("webidl: expected '"),
                        a(e, "text"),
                        e.s("' but found '"),
                        e.v("t"),
                        e.s("'"),
                    )
                ),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_skip_balanced",
        e.seq(
            e.let("t", _next_text(e)),
            e.if_only(
                e.not_(e.eq(e.v("t"), a(e, "close"))),
                e.seq(
                    e.if_only(e.eq(e.v("t"), e.s("(")), _skip_balanced(e, ")")),
                    e.if_only(e.eq(e.v("t"), e.s("[")), _skip_balanced(e, "]")),
                    e.if_only(e.eq(e.v("t"), e.s("{")), _skip_balanced(e, "}")),
                    hf(e, "h_skip_balanced", _lc_args(e, e.p("close", a(e, "close")))),
                ),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_skip_ext",
        e.if_only(
            _accept(e, "["),
            e.seq(_skip_balanced(e, "]"), hf(e, "h_skip_ext", _lc_args(e))),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_skip_to_semi",
        e.seq(
            e.let("t", _next_text(e)),
            e.if_only(
                e.not_(e.eq(e.v("t"), e.s(";"))),
                e.seq(
                    e.if_only(e.eq(e.v("t"), e.s("(")), _skip_balanced(e, ")")),
                    e.if_only(e.eq(e.v("t"), e.s("[")), _skip_balanced(e, "]")),
                    e.if_only(e.eq(e.v("t"), e.s("{")), _skip_balanced(e, "}")),
                    hf(e, "h_skip_to_semi", _lc_args(e)),
                ),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_skip_default",
        e.seq(
            e.let("p", _peek(e)),
            e.if_only(
                e.not_(
                    or_b(
                        e,
                        e.eq(e.v("p"), e.s(",")),
                        or_b(e, e.eq(e.v("p"), e.s(")")), e.eq(e.v("p"), e.s(";"))),
                    )
                ),
                e.seq(
                    e.let("t", _next_text(e)),
                    e.if_only(e.eq(e.v("t"), e.s("(")), _skip_balanced(e, ")")),
                    e.if_only(e.eq(e.v("t"), e.s("[")), _skip_balanced(e, "]")),
                    e.if_only(e.eq(e.v("t"), e.s("{")), _skip_balanced(e, "}")),
                    hf(e, "h_skip_default", _lc_args(e)),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_type",
        body(
            e,
            hf(e, "h_skip_ext", _lc_args(e)),
            e.let("first", _next_text(e)),
            e.let("name", e.rec(e.p("v", e.dstr("")))),
            e.let("args", e.list_new(lt(e, "itype"))),
            e.if_else(
                e.eq(e.v("first"), e.s("(")),
                e.seq(
                    e.mb.set(e.fld(e.v("name"), "v"), e.dstr("union")),
                    push(e, e.v("args"), _parse_type(e)),
                    hf(e, "h_union_rest", _lc_args(e, e.p("out", e.v("args")))),
                    _expect(e, ")"),
                ),
                e.seq(
                    e.mb.set(e.fld(e.v("name"), "v"), e.v("first")),
                    e.if_only(
                        or_b(
                            e,
                            e.eq(e.v("first"), e.s("unsigned")),
                            e.eq(e.v("first"), e.s("unrestricted")),
                        ),
                        e.mb.set(
                            e.fld(e.v("name"), "v"),
                            e.cat(e.fld(e.v("name"), "v"), e.s(" "), _next_text(e)),
                        ),
                    ),
                    e.if_only(
                        and_b(
                            e,
                            or_b(
                                e,
                                e.eq(e.fld(e.v("name"), "v"), e.s("long")),
                                e.eq(e.fld(e.v("name"), "v"), e.s("unsigned long")),
                            ),
                            e.eq(_peek(e), e.s("long")),
                        ),
                        e.mb.set(
                            e.fld(e.v("name"), "v"),
                            e.cat(e.fld(e.v("name"), "v"), e.s(" "), _next_text(e)),
                        ),
                    ),
                    e.if_only(
                        _accept(e, "<"),
                        e.seq(
                            hf(e, "h_type_args", _lc_args(e, e.p("out", e.v("args")))),
                            _expect(e, ">"),
                        ),
                    ),
                ),
            ),
            e.let("nullable", _accept(e, "?")),
            e.ret(_itype(e, e.fld(e.v("name"), "v"), e.v("nullable"), e.v("args"))),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_type_args",
        e.seq(
            push(e, a(e, "out"), _parse_type(e)),
            e.if_only(
                _accept(e, ","),
                hf(e, "h_type_args", _lc_args(e, e.p("out", a(e, "out")))),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_union_rest",
        e.if_only(
            _accept(e, "or"),
            e.seq(
                push(e, a(e, "out"), _parse_type(e)),
                hf(e, "h_union_rest", _lc_args(e, e.p("out", a(e, "out")))),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_args",
        e.if_only(
            e.not_(_accept(e, ")")),
            e.seq(
                hf(e, "h_skip_ext", _lc_args(e)),
                e.let("optional", _accept(e, "optional")),
                e.let("ty", _parse_type(e)),
                e.let("variadic", _accept(e, ".")),
                e.if_only(e.v("variadic"), e.seq(_expect(e, "."), _expect(e, "."))),
                e.let("name", _next_text(e)),
                e.if_only(_accept(e, "="), hf(e, "h_skip_default", _lc_args(e))),
                push(
                    e,
                    a(e, "out"),
                    mk(
                        e,
                        "iarg",
                        e.p("name", e.v("name")),
                        e.p("ty", e.v("ty")),
                        e.p("optional", e.v("optional")),
                        e.p("variadic", e.v("variadic")),
                    ),
                ),
                e.if_else(
                    _accept(e, ","),
                    hf(e, "h_args", _lc_args(e, e.p("out", a(e, "out")))),
                    _expect(e, ")"),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_member",
        body(
            e,
            hf(e, "h_skip_ext", _lc_args(e)),
            e.let(
                "st",
                e.rec(
                    e.p("readonly", e.int_of(0)),
                    e.p("static_", e.int_of(0)),
                    e.p("special", e.dstr("")),
                ),
            ),
            e.if_only(_accept(e, "static"), e.mb.set(e.fld(e.v("st"), "static_"), e.int_of(1))),
            e.if_only(
                _accept(e, "stringifier"),
                e.if_only(
                    _accept(e, ";"),
                    ret_m(
                        e,
                        _imember(
                            e,
                            e.dstr("other"),
                            e.dstr("stringifier"),
                            _no_type(e),
                            e.list_new(lt(e, "iarg")),
                            e.b(False),
                            e.b(False),
                            e.dstr(""),
                        ),
                    ),
                ),
            ),
            e.if_only(_accept(e, "inherit"), e.seq()),
            e.if_only(
                _accept(e, "readonly"),
                e.mb.set(e.fld(e.v("st"), "readonly"), e.int_of(1)),
            ),
            e.if_only(_accept(e, "required"), e.seq()),
            e.if_only(_accept(e, "async"), e.seq()),
            e.if_only(
                _accept(e, "getter"),
                e.mb.set(e.fld(e.v("st"), "special"), e.dstr("getter")),
            ),
            e.if_only(
                _accept(e, "setter"),
                e.mb.set(e.fld(e.v("st"), "special"), e.dstr("setter")),
            ),
            e.if_only(
                _accept(e, "deleter"),
                e.mb.set(e.fld(e.v("st"), "special"), e.dstr("deleter")),
            ),
            e.if_only(
                _accept(e, "const"),
                e.seq(
                    e.let("cty", _parse_type(e)),
                    e.let("cname", _next_text(e)),
                    _expect(e, "="),
                    e.let("cvalue", _next_text(e)),
                    _expect(e, ";"),
                    ret_m(
                        e,
                        _imember_value(
                            e,
                            e.dstr("const"),
                            e.v("cname"),
                            e.v("cty"),
                            e.list_new(lt(e, "iarg")),
                            e.b(True),
                            e.b(True),
                            e.dstr(""),
                            e.v("cvalue"),
                        ),
                    ),
                ),
            ),
            e.let("p", _peek(e)),
            e.if_only(
                or_b(
                    e,
                    e.eq(e.v("p"), e.s("iterable")),
                    or_b(
                        e,
                        e.eq(e.v("p"), e.s("maplike")),
                        e.eq(e.v("p"), e.s("setlike")),
                    ),
                ),
                e.seq(
                    e.let("kw", _next_text(e)),
                    hf(e, "h_skip_to_semi", _lc_args(e)),
                    ret_m(
                        e,
                        _imember(
                            e,
                            e.dstr("other"),
                            e.v("kw"),
                            _no_type(e),
                            e.list_new(lt(e, "iarg")),
                            e.b(False),
                            e.b(False),
                            e.dstr(""),
                        ),
                    ),
                ),
            ),
            e.if_only(
                _accept(e, "constructor"),
                e.seq(
                    _expect(e, "("),
                    e.let("cargs", e.list_new(lt(e, "iarg"))),
                    hf(e, "h_args", _lc_args(e, e.p("out", e.v("cargs")))),
                    _expect(e, ";"),
                    ret_m(
                        e,
                        _imember(
                            e,
                            e.dstr("ctor"),
                            e.dstr("constructor"),
                            _no_type(e),
                            e.v("cargs"),
                            e.b(False),
                            e.b(False),
                            e.dstr(""),
                        ),
                    ),
                ),
            ),
            e.if_only(
                _accept(e, "attribute"),
                e.seq(
                    e.let("aty", _parse_type(e)),
                    e.let("aname", _next_text(e)),
                    _expect(e, ";"),
                    ret_m(
                        e,
                        _imember(
                            e,
                            e.dstr("attr"),
                            e.v("aname"),
                            e.v("aty"),
                            e.list_new(lt(e, "iarg")),
                            e.eq(e.fld(e.v("st"), "readonly"), num(e, 1)),
                            e.eq(e.fld(e.v("st"), "static_"), num(e, 1)),
                            e.fld(e.v("st"), "special"),
                        ),
                    ),
                ),
            ),
            e.let("ty", _parse_type(e)),
            e.let("name", e.if_else(e.eq(_peek(e), e.s("(")), e.dstr(""), _next_text(e))),
            e.if_only(_accept(e, "="), hf(e, "h_skip_default", _lc_args(e))),
            e.if_only(
                _accept(e, ";"),
                ret_m(
                    e,
                    _imember(
                        e,
                        e.dstr("field"),
                        e.v("name"),
                        e.v("ty"),
                        e.list_new(lt(e, "iarg")),
                        e.b(False),
                        e.b(False),
                        e.dstr(""),
                    ),
                ),
            ),
            _expect(e, "("),
            e.let("args", e.list_new(lt(e, "iarg"))),
            hf(e, "h_args", _lc_args(e, e.p("out", e.v("args")))),
            _expect(e, ";"),
            e.ret(
                _imember(
                    e,
                    e.dstr("op"),
                    e.v("name"),
                    e.v("ty"),
                    e.v("args"),
                    e.eq(e.fld(e.v("st"), "readonly"), num(e, 1)),
                    e.eq(e.fld(e.v("st"), "static_"), num(e, 1)),
                    e.fld(e.v("st"), "special"),
                )
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_members",
        e.if_only(
            e.not_(_accept(e, "}")),
            e.seq(
                push(e, a(e, "out"), hf(e, "h_member", _lc_args(e))),
                hf(e, "h_members", _lc_args(e, e.p("out", a(e, "out")))),
            ),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_enum_values",
        e.seq(
            e.let("t", _next(e)),
            e.if_only(
                e.not_(e.eq(e.call_m(e.v("t"), "text", e.tup()), e.s("}"))),
                e.seq(
                    e.if_only(
                        e.eq(e.call_m(e.v("t"), "kind", e.tup()), e.s("str")),
                        push(e, a(e, "out"), e.call_m(e.v("t"), "text", e.tup())),
                    ),
                    hf(e, "h_enum_values", _lc_args(e, e.p("out", a(e, "out")))),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_def",
        body(
            e,
            hf(e, "h_skip_ext", _lc_args(e)),
            e.if_only(e.eq(_peek(e), e.s("")), ret_m(e, dfalse(e))),
            e.let("partial", _accept(e, "partial")),
            e.let("kw", _next_text(e)),
            e.if_only(
                e.eq(e.v("kw"), e.s("interface")),
                e.seq(
                    e.let("mixin", _accept(e, "mixin")),
                    e.let("name", _next_text(e)),
                    e.let("parent", e.if_else(_accept(e, ":"), _next_text(e), e.dstr(""))),
                    _expect(e, "{"),
                    e.let("members", e.list_new(lt(e, "imember"))),
                    hf(e, "h_members", _lc_args(e, e.p("out", e.v("members")))),
                    _expect(e, ";"),
                    _push_def(
                        e,
                        _idef(
                            e,
                            e.if_else(e.v("mixin"), e.dstr("mixin"), e.dstr("interface")),
                            e.v("name"),
                            e.v("parent"),
                            e.v("partial"),
                            e.v("members"),
                            _no_type(e),
                        ),
                    ),
                    ret_m(e, e.b(True)),
                ),
            ),
            e.if_only(
                or_b(
                    e,
                    e.eq(e.v("kw"), e.s("dictionary")),
                    e.eq(e.v("kw"), e.s("namespace")),
                ),
                e.seq(
                    e.let("name", _next_text(e)),
                    e.let("parent", e.if_else(_accept(e, ":"), _next_text(e), e.dstr(""))),
                    _expect(e, "{"),
                    e.let("members", e.list_new(lt(e, "imember"))),
                    hf(e, "h_members", _lc_args(e, e.p("out", e.v("members")))),
                    _expect(e, ";"),
                    _push_def(
                        e,
                        _idef(
                            e,
                            e.v("kw"),
                            e.v("name"),
                            e.v("parent"),
                            e.v("partial"),
                            e.v("members"),
                            _no_type(e),
                        ),
                    ),
                    ret_m(e, e.b(True)),
                ),
            ),
            e.if_only(
                e.eq(e.v("kw"), e.s("enum")),
                e.seq(
                    e.let("name", _next_text(e)),
                    _expect(e, "{"),
                    e.let(
                        "def",
                        _idef(
                            e,
                            e.dstr("enum"),
                            e.v("name"),
                            e.dstr(""),
                            e.b(False),
                            e.list_new(lt(e, "imember")),
                            _no_type(e),
                        ),
                    ),
                    hf(
                        e,
                        "h_enum_values",
                        _lc_args(e, e.p("out", e.call_m(e.v("def"), "strings", e.tup()))),
                    ),
                    _expect(e, ";"),
                    _push_def(e, e.v("def")),
                    ret_m(e, e.b(True)),
                ),
            ),
            e.if_only(
                e.eq(e.v("kw"), e.s("typedef")),
                e.seq(
                    e.let("ty", _parse_type(e)),
                    e.let("name", _next_text(e)),
                    _expect(e, ";"),
                    e.let(
                        "def",
                        _idef(
                            e,
                            e.dstr("typedef"),
                            e.v("name"),
                            e.dstr(""),
                            e.b(False),
                            e.list_new(lt(e, "imember")),
                            e.v("ty"),
                        ),
                    ),
                    _push_def(e, e.v("def")),
                    ret_m(e, e.b(True)),
                ),
            ),
            e.if_only(
                e.eq(e.v("kw"), e.s("callback")),
                e.seq(
                    e.if_only(
                        _accept(e, "interface"),
                        e.seq(
                            e.let("cname", _next_text(e)),
                            _expect(e, "{"),
                            e.let("cmembers", e.list_new(lt(e, "imember"))),
                            hf(e, "h_members", _lc_args(e, e.p("out", e.v("cmembers")))),
                            _expect(e, ";"),
                            _push_def(
                                e,
                                _idef(
                                    e,
                                    e.dstr("callback_interface"),
                                    e.v("cname"),
                                    e.dstr(""),
                                    e.b(False),
                                    e.v("cmembers"),
                                    _no_type(e),
                                ),
                            ),
                            ret_m(e, e.b(True)),
                        ),
                    ),
                    e.let("name", _next_text(e)),
                    _expect(e, "="),
                    e.let("ty", _parse_type(e)),
                    _expect(e, "("),
                    e.let("cargs", e.list_new(lt(e, "iarg"))),
                    hf(e, "h_args", _lc_args(e, e.p("out", e.v("cargs")))),
                    _expect(e, ";"),
                    e.let(
                        "def",
                        _idef(
                            e,
                            e.dstr("callback"),
                            e.v("name"),
                            e.dstr(""),
                            e.b(False),
                            e.list_new(
                                lt(e, "imember"),
                                _imember(
                                    e,
                                    e.dstr("op"),
                                    e.dstr(""),
                                    e.v("ty"),
                                    e.v("cargs"),
                                    e.b(False),
                                    e.b(False),
                                    e.dstr(""),
                                ),
                            ),
                            e.v("ty"),
                        ),
                    ),
                    _push_def(e, e.v("def")),
                    ret_m(e, e.b(True)),
                ),
            ),
            _expect(e, "includes"),
            e.let("target", _next_text(e)),
            _expect(e, ";"),
            _push_def(
                e,
                _idef(
                    e,
                    e.dstr("includes"),
                    e.v("kw"),
                    e.v("target"),
                    e.b(False),
                    e.list_new(lt(e, "imember")),
                    _no_type(e),
                ),
            ),
            e.ret(e.b(True)),
        ),
    )
    _fn_impl_void(
        e,
        x,
        "h_defs",
        e.if_only(
            hf(e, "h_def", _lc_args(e, e.p("out", a(e, "out")))),
            hf(e, "h_defs", _lc_args(e, e.p("out", a(e, "out")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_parse",
        body(
            e,
            e.let("lex", hf(e, "h_lex", e.v("arg"))),
            e.let("cur", mk(e, "cur", e.p("i", e.int_of(0)))),
            e.let("out", e.list_new(lt(e, "idef"))),
            hf(
                e,
                "h_defs",
                e.rec(
                    e.p("lex", e.v("lex")),
                    e.p("cur", e.v("cur")),
                    e.p("out", e.v("out")),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_has",
        body(
            e,
            e.foreach(
                a(e, "defs"),
                "en",
                e.if_only(
                    e.eq(e.fld(e.v("en"), "key"), a(e, "name")),
                    ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
            e.ret(dfalse(e)),
        ),
    )
    fn_impl(
        e,
        x,
        "h_has_td",
        body(
            e,
            e.foreach(
                a(e, "typedefs"),
                "en",
                e.if_only(
                    e.eq(e.fld(e.v("en"), "key"), a(e, "name")),
                    ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
            e.ret(dfalse(e)),
        ),
    )
    fn_impl(
        e,
        x,
        "h_resolve",
        body(
            e,
            e.let("tds", e.call_m(a(e, "table"), "typedefs", e.tup())),
            e.let("name", e.call_m(a(e, "ty"), "name", e.tup())),
            e.if_only(
                e.not_(
                    hf(
                        e,
                        "h_has_td",
                        e.rec(e.p("typedefs", e.v("tds")), e.p("name", e.v("name"))),
                    )
                ),
                ret_m(e, a(e, "ty")),
            ),
            e.let(
                "r",
                hf(
                    e,
                    "h_resolve",
                    e.rec(
                        e.p("table", a(e, "table")),
                        e.p("ty", e.call_m(e.v("tds"), "get", e.v("name"))),
                    ),
                ),
            ),
            e.ret(
                _itype(
                    e,
                    e.call_m(e.v("r"), "name", e.tup()),
                    or_b(
                        e,
                        e.call_m(a(e, "ty"), "nullable", e.tup()),
                        e.call_m(e.v("r"), "nullable", e.tup()),
                    ),
                    e.call_m(e.v("r"), "args", e.tup()),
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
        kind_entries.append(e.p(idl_name, ltkind(e, kind)))
    buf_entries = []
    for name in BUF_NAMES:
        buf_entries.append(e.p(name, ltkind(e, "buf")))
    fn_impl(
        e,
        x,
        "h_kind",
        body(
            e,
            e.let("bufs", e.map_new(str_(e), e.lower(tkind_t(e)), *buf_entries)),
            e.if_only(
                e.call_m(e.v("bufs"), "has", e.call_m(a(e, "ty"), "name", e.tup())),
                ret_m(e, ltkind(e, "buf")),
            ),
            e.let(
                "r",
                hf(
                    e,
                    "h_resolve",
                    e.rec(e.p("table", a(e, "table")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.let("name", e.call_m(e.v("r"), "name", e.tup())),
            e.if_only(e.call_m(e.v("bufs"), "has", e.v("name")), ret_m(e, ltkind(e, "buf"))),
            e.if_only(
                e.eq(e.v("name"), e.s("union")),
                e.seq(
                    e.foreach(
                        e.call_m(e.v("r"), "args", e.tup()),
                        "ua",
                        e.if_only(
                            variant_is(
                                e,
                                hf(
                                    e,
                                    "h_kind",
                                    e.rec(
                                        e.p("table", a(e, "table")),
                                        e.p("ty", e.v("ua")),
                                    ),
                                ),
                                "str",
                            ),
                            ret_m(e, ltkind(e, "str")),
                        ),
                    ),
                    ret_m(e, ltkind(e, "handle")),
                ),
            ),
            e.let("scalars", e.map_new(str_(e), e.lower(tkind_t(e)), *kind_entries)),
            e.foreach(
                e.v("scalars"),
                "en",
                e.if_only(
                    e.eq(e.fld(e.v("en"), "key"), e.v("name")),
                    ret_m(e, e.fld(e.v("en"), "value")),
                ),
            ),
            e.let("defs", e.call_m(a(e, "table"), "defs", e.tup())),
            e.if_only(
                and_b(
                    e,
                    hf(
                        e,
                        "h_has",
                        e.rec(e.p("defs", e.v("defs")), e.p("name", e.v("name"))),
                    ),
                    e.eq(
                        e.call_m(e.call_m(e.v("defs"), "get", e.v("name")), "kind", e.tup()),
                        e.s("enum"),
                    ),
                ),
                ret_m(e, ltkind(e, "str")),
            ),
            e.ret(ltkind(e, "handle")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_param",
        body(
            e,
            e.let(
                "r",
                hf(
                    e,
                    "h_resolve",
                    e.rec(e.p("table", a(e, "table")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.let(
                "k",
                hf(
                    e,
                    "h_kind",
                    e.rec(e.p("table", a(e, "table")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.ret(
                mk(
                    e,
                    "iparam",
                    e.p("optional", a(e, "optional")),
                    e.p("nullable", e.call_m(e.v("r"), "nullable", e.tup())),
                    e.p("kind", e.v("k")),
                    e.p(
                        "iface",
                        hf(
                            e,
                            "h_handle_iface",
                            e.rec(
                                e.p("table", a(e, "table")),
                                e.p("kind", e.v("k")),
                                e.p("name", e.call_m(e.v("r"), "name", e.tup())),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_abi_ret",
        body(
            e,
            e.let(
                "r",
                hf(
                    e,
                    "h_resolve",
                    e.rec(e.p("table", a(e, "table")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.let(
                "k",
                hf(
                    e,
                    "h_kind",
                    e.rec(e.p("table", a(e, "table")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.ret(
                e.rec(
                    e.p("out", e.call_m(e.v("r"), "nullable", e.tup())),
                    e.p("kind", e.v("k")),
                    e.p(
                        "iface",
                        hf(
                            e,
                            "h_handle_iface",
                            e.rec(
                                e.p("table", a(e, "table")),
                                e.p("kind", e.v("k")),
                                e.p("name", e.call_m(e.v("r"), "name", e.tup())),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # The interface a handle-kinded type names: an interface definition's name, else none (any handle: unions, mixins
    # and the rest that JS hands over as a handle).
    fn_impl(
        e,
        x,
        "h_handle_iface",
        body(
            e,
            e.if_only(
                e.not_(variant_is(e, a(e, "kind"), "handle")),
                ret_m(e, e.opt_none(str_(e))),
            ),
            e.let("defs", e.call_m(a(e, "table"), "defs", e.tup())),
            e.if_only(
                e.not_(
                    hf(
                        e,
                        "h_has",
                        e.rec(e.p("defs", e.v("defs")), e.p("name", a(e, "name"))),
                    )
                ),
                ret_m(e, e.opt_none(str_(e))),
            ),
            e.if_only(
                e.not_(
                    e.eq(
                        e.call_m(e.call_m(e.v("defs"), "get", a(e, "name")), "kind", e.tup()),
                        e.s("interface"),
                    )
                ),
                ret_m(e, e.opt_none(str_(e))),
            ),
            e.ret(e.opt_some(str_(e), a(e, "name"))),
        ),
    )
    fn_impl(e, x, "h_event_iface", _event_iface_body(e))
    fn_impl(e, x, "h_events", _events_body(e))
    # The interface `iface` and the ones it inherits from (along `parent`), nearest first.
    fn_impl(
        e,
        x,
        "h_ancestors",
        body(
            e,
            e.let("out", e.list_new(str_(e), a(e, "iface"))),
            e.let("defs", e.call_m(a(e, "table"), "defs", e.tup())),
            e.let("cur", e.rec(e.p("v", a(e, "iface")))),
            e.mb.labeled(
                "walk",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.not_(
                                hf(
                                    e,
                                    "h_has",
                                    e.rec(
                                        e.p("defs", e.v("defs")),
                                        e.p("name", e.fld(e.v("cur"), "v")),
                                    ),
                                )
                            ),
                            e.mb.return_label("walk"),
                        ),
                        e.let(
                            "parent",
                            e.call_m(
                                e.call_m(e.v("defs"), "get", e.fld(e.v("cur"), "v")),
                                "parent",
                                e.tup(),
                            ),
                        ),
                        e.if_only(e.eq(e.v("parent"), e.s("")), e.mb.return_label("walk")),
                        push(e, e.v("out"), e.v("parent")),
                        e.mb.set(e.fld(e.v("cur"), "v"), e.v("parent")),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # Whether the interface `iface` is `of` or inherits from it (along `parent`); none (any handle) is above every
    # interface.
    fn_impl(
        e,
        x,
        "h_ancestor",
        body(
            e,
            e.let(
                "ofn",
                e.match_of(
                    a(e, "of"),
                    "o",
                    None,
                    e.p("some", e.v("o")),
                    e.p("none", ret_m(e, e.mb.as_(e.b(True), bool_t(e)))),
                ),
            ),
            e.if_only(
                e.eq(a(e, "iface"), e.v("ofn")),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
            e.let("defs", e.call_m(a(e, "table"), "defs", e.tup())),
            e.if_only(
                e.not_(
                    hf(
                        e,
                        "h_has",
                        e.rec(e.p("defs", e.v("defs")), e.p("name", a(e, "iface"))),
                    )
                ),
                ret_m(e, e.mb.as_(e.b(False), bool_t(e))),
            ),
            e.let(
                "parent",
                e.call_m(e.call_m(e.v("defs"), "get", a(e, "iface")), "parent", e.tup()),
            ),
            e.if_only(e.eq(e.v("parent"), e.s("")), ret_m(e, e.mb.as_(e.b(False), bool_t(e)))),
            e.ret(
                hf(
                    e,
                    "h_ancestor",
                    e.rec(
                        e.p("table", a(e, "table")),
                        e.p("iface", e.v("parent")),
                        e.p("of", a(e, "of")),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_find",
        body(
            e,
            e.let("defs", e.call_m(a(e, "table"), "defs", e.tup())),
            e.let("none", _ifound(e, e.b(False), e.dstr(""), _no_member(e), e.int_of(0))),
            e.if_only(
                e.not_(
                    hf(
                        e,
                        "h_has",
                        e.rec(e.p("defs", e.v("defs")), e.p("name", a(e, "iface"))),
                    )
                ),
                ret_m(e, e.v("none")),
            ),
            e.let("def", e.call_m(e.v("defs"), "get", a(e, "iface"))),
            e.let("hits", e.list_new(lt(e, "imember"))),
            e.foreach(
                e.call_m(e.v("def"), "members", e.tup()),
                "m",
                e.if_only(
                    and_b(
                        e,
                        e.eq(e.call_m(e.v("m"), "name", e.tup()), a(e, "member")),
                        e.eq(e.call_m(e.v("m"), "kind", e.tup()), a(e, "kind")),
                    ),
                    push(e, e.v("hits"), e.v("m")),
                ),
            ),
            count_let(e, "nh"),
            count_loop(e, "nh", e.v("hits")),
            e.let("count", e.fld(e.v("nh"), "v")),
            e.if_only(
                e.eq(e.v("count"), num(e, 0)),
                e.seq(
                    e.if_only(
                        e.eq(e.call_m(e.v("def"), "parent", e.tup()), e.s("")),
                        ret_m(e, e.v("none")),
                    ),
                    ret_m(
                        e,
                        hf(
                            e,
                            "h_find",
                            e.rec(
                                e.p("table", a(e, "table")),
                                e.p("iface", e.call_m(e.v("def"), "parent", e.tup())),
                                e.p("member", a(e, "member")),
                                e.p("kind", a(e, "kind")),
                                e.p("index", a(e, "index")),
                            ),
                        ),
                    ),
                ),
            ),
            # no overload index names the one member; several members need one
            e.if_only(
                and_b(
                    e,
                    e.not_(e.fld(a(e, "index"), "is_some")),
                    e.not_(e.eq(e.v("count"), num(e, 1))),
                ),
                ret_m(
                    e,
                    _ifound(e, e.b(False), a(e, "iface"), _no_member(e), e.v("count")),
                ),
            ),
            e.let(
                "want",
                e.if_else(
                    e.fld(a(e, "index"), "is_some"),
                    e.fld(a(e, "index"), "value"),
                    e.int_of(0),
                ),
            ),
            e.let("i", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.v("hits"),
                "h",
                e.seq(
                    e.if_only(
                        e.eq(e.fld(e.v("i"), "v"), e.v("want")),
                        ret_m(
                            e,
                            _ifound(e, e.b(True), a(e, "iface"), e.v("h"), e.v("count")),
                        ),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.ret(_ifound(e, e.b(False), a(e, "iface"), _no_member(e), e.v("count"))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_number",
        body(
            e,
            e.let(
                "st",
                e.rec(
                    e.p("v", e.mb.as_(e.n(0), e.types_double())),
                    e.p("neg", dfalse(e)),
                    e.p("hex", dfalse(e)),
                    e.p("i", e.int_of(0)),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let("n", e.mb.as_(e.v("b"), int_t(e))),
                    e.let("i", e.fld(e.v("st"), "i")),
                    # the byte's value as a hex digit, none for another byte
                    e.let(
                        "digit",
                        e.if_else(
                            _in_range(e, e.v("n"), "0", "9"),
                            e.opt_some(
                                int_t(e),
                                e.mb.operator_sub(e.v("n"), e.int_of(ord("0"))),
                            ),
                            e.if_else(
                                _in_range(e, e.v("n"), "a", "f"),
                                e.opt_some(
                                    int_t(e),
                                    e.mb.operator_sub(e.v("n"), e.int_of(ord("a") - 10)),
                                ),
                                e.if_else(
                                    _in_range(e, e.v("n"), "A", "F"),
                                    e.opt_some(
                                        int_t(e),
                                        e.mb.operator_sub(e.v("n"), e.int_of(ord("A") - 10)),
                                    ),
                                    e.opt_none(int_t(e)),
                                ),
                            ),
                        ),
                    ),
                    e.if_else(
                        and_b(e, e.eq(e.v("i"), num(e, 0)), _byte_is(e, e.v("n"), "-")),
                        e.mb.set(e.fld(e.v("st"), "neg"), e.b(True)),
                        e.if_else(
                            and_b(
                                e,
                                e.eq(e.v("i"), num(e, 1)),
                                or_b(
                                    e,
                                    _byte_is(e, e.v("n"), "x"),
                                    _byte_is(e, e.v("n"), "X"),
                                ),
                            ),
                            e.mb.set(e.fld(e.v("st"), "hex"), e.b(True)),
                            e.if_else(
                                or_b(
                                    e,
                                    e.not_(e.fld(e.v("digit"), "is_some")),
                                    and_b(
                                        e,
                                        e.not_(e.fld(e.v("st"), "hex")),
                                        e.mb.operator_gt(e.fld(e.v("digit"), "value"), num(e, 9)),
                                    ),
                                ),
                                e.mb.panic(e.cat(e.s("webidl: malformed number "), e.v("arg"))),
                                e.mb.set(
                                    e.fld(e.v("st"), "v"),
                                    e.mb.operator_add(
                                        e.mb.operator_mul(
                                            e.fld(e.v("st"), "v"),
                                            e.if_else(
                                                e.fld(e.v("st"), "hex"),
                                                e.mb.as_(e.n(16), e.types_double()),
                                                e.mb.as_(e.n(10), e.types_double()),
                                            ),
                                        ),
                                        e.mb.as_(
                                            e.fld(e.v("digit"), "value"),
                                            e.types_double(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("st"), "i")),
                ),
            ),
            e.ret(
                e.if_else(
                    e.fld(e.v("st"), "neg"),
                    e.mb.operator_sub(e.mb.as_(e.n(0), e.types_double()), e.fld(e.v("st"), "v")),
                    e.fld(e.v("st"), "v"),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_const_value",
        body(
            e,
            e.let(
                "f",
                hf(
                    e,
                    "h_find",
                    e.rec(
                        e.p("table", a(e, "table")),
                        e.p("iface", a(e, "iface")),
                        e.p("member", a(e, "member")),
                        e.p("kind", e.s("const")),
                        e.p("index", e.opt_none(int_t(e))),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.call_m(e.v("f"), "found", e.tup())),
                e.mb.panic(
                    e.cat(
                        e.s("webidl: no const "),
                        a(e, "member"),
                        e.s(" on "),
                        a(e, "iface"),
                    )
                ),
            ),
            e.ret(
                hf(
                    e,
                    "h_number",
                    e.call_m(e.call_m(e.v("f"), "member", e.tup()), "value", e.tup()),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_split_overload",
        body(
            e,
            e.let(
                "st",
                e.rec(
                    e.p("hash", dfalse(e)),
                    e.p("a", e.list_new(e.mb.types_byte())),
                    e.p("b", e.list_new(e.mb.types_byte())),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.if_else(
                    and_b(
                        e,
                        e.not_(e.fld(e.v("st"), "hash")),
                        _byte_is(e, e.mb.as_(e.v("b"), int_t(e)), "#"),
                    ),
                    e.mb.set(e.fld(e.v("st"), "hash"), e.b(True)),
                    e.if_else(
                        e.not_(e.fld(e.v("st"), "hash")),
                        push(e, e.fld(e.v("st"), "a"), e.v("b")),
                        push(e, e.fld(e.v("st"), "b"), e.v("b")),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("st"), "hash")),
                ret_m(
                    e,
                    e.rec(e.p("base", e.v("arg")), e.p("index", e.opt_none(int_t(e)))),
                ),
            ),
            e.ret(
                e.rec(
                    e.p("base", _utf8(e, e.fld(e.v("st"), "a"))),
                    e.p(
                        "index",
                        e.opt_some(
                            int_t(e),
                            e.call_m(
                                hf(e, "h_number", _utf8(e, e.fld(e.v("st"), "b"))),
                                "trunc",
                                int_t(e),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_sig",
        body(
            e,
            e.let("args", e.list_new(lt(e, "iparam"))),
            e.let("cb_args", e.list_new(lt(e, "iparam"))),
            e.let(
                "st",
                e.rec(
                    e.p("ok", target_mb.dtrue(e)),
                    e.p("err", e.dstr("")),
                    e.p("iface", a(e, "iface")),
                    e.p("member", a(e, "member")),
                    e.p("base", e.opt_none(str_(e))),
                    e.p("self", dfalse(e)),
                    e.p("ret_out", dfalse(e)),
                    e.p("ret_kind", tkind_slot(e, "void")),
                    e.p("ret_iface", e.opt_none(str_(e))),
                    e.p("cb_ret", tkind_slot(e, "void")),
                ),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "global"),
                e.seq(
                    e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, "handle")),
                    e.mb.set(
                        e.fld(e.v("st"), "ret_iface"),
                        e.opt_some(str_(e), e.dstr("Window")),
                    ),
                    ret_m(e, _sig_of(e)),
                ),
            ),
            # A cast: `iface` names an interface (not a mixin: one with an interface object JS tests objects against);
            # the hook takes any handle and returns a new handle of the interface when the handle's object implements
            # it (the JS side's prototype chain test), none otherwise. A borrow cast (`cast_ref`) takes the same and
            # returns whether the object implements it (the wasm side borrows the same handle as the interface's).
            *[
                e.if_only(
                    variant_is(e, a(e, "kind"), ck),
                    e.seq(
                        push(
                            e,
                            e.v("args"),
                            mk(
                                e,
                                "iparam",
                                e.p("optional", e.b(False)),
                                e.p("nullable", e.b(False)),
                                e.p("kind", ltkind(e, "handle")),
                                e.p("iface", e.opt_none(str_(e))),
                            ),
                        ),
                        *(
                            [
                                e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, "handle")),
                                e.mb.set(e.fld(e.v("st"), "ret_iface"), e.opt_some(str_(e), a(e, "iface"))),
                                e.mb.set(e.fld(e.v("st"), "ret_out"), e.b(True)),
                            ]
                            if ck == "cast"
                            else [e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, "bool"))]
                        ),
                        e.let("xdefs", e.call_m(a(e, "table"), "defs", e.tup())),
                        e.if_only(
                            e.not_(hf(e, "h_has", e.rec(e.p("defs", e.v("xdefs")), e.p("name", a(e, "iface"))))),
                            _sig_err(e, e.cat(e.s("no interface "), a(e, "iface"))),
                        ),
                        e.if_only(
                            e.not_(
                                e.eq(
                                    e.call_m(e.call_m(e.v("xdefs"), "get", a(e, "iface")), "kind", e.tup()),
                                    e.s("interface"),
                                )
                            ),
                            _sig_err(e, e.cat(a(e, "iface"), e.s(" is not an interface"))),
                        ),
                        ret_m(e, _sig_of(e)),
                    ),
                )
                for ck in ["cast", "cast_ref"]
            ],
            # A callback: `iface` names a callback function or a single-operation callback interface; the hook takes
            # an owned callback (closure-llvm.atz: the reference to its `call` function, its object pointer and the
            # reference to its destroy, three i32s at the boundary) and returns the function's handle, typed as the
            # callback; the function's parameters after the object and its result are the callback's (`cb_args`,
            # `cb_ret`).
            e.if_only(
                variant_is(e, a(e, "kind"), "callback"),
                e.seq(
                    e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, "handle")),
                    e.mb.set(
                        e.fld(e.v("st"), "ret_iface"),
                        e.opt_some(str_(e), a(e, "iface")),
                    ),
                    *[
                        push(
                            e,
                            e.v("args"),
                            mk(
                                e,
                                "iparam",
                                e.p("optional", e.b(False)),
                                e.p("nullable", e.b(False)),
                                e.p("kind", ltkind(e, kind)),
                                e.p("iface", e.opt_none(str_(e))),
                            ),
                        )
                        for kind in CALLBACK_BOUNDARY
                    ],
                    e.let("cdefs", e.call_m(a(e, "table"), "defs", e.tup())),
                    e.if_only(
                        e.not_(
                            hf(
                                e,
                                "h_has",
                                e.rec(
                                    e.p("defs", e.v("cdefs")),
                                    e.p("name", a(e, "iface")),
                                ),
                            )
                        ),
                        _sig_err(e, e.cat(e.s("no callback "), a(e, "iface"))),
                    ),
                    e.let("cdef", e.call_m(e.v("cdefs"), "get", a(e, "iface"))),
                    e.let("ckind", e.call_m(e.v("cdef"), "kind", e.tup())),
                    e.if_only(
                        e.not_(
                            or_b(
                                e,
                                e.eq(e.v("ckind"), e.s("callback")),
                                e.eq(e.v("ckind"), e.s("callback_interface")),
                            )
                        ),
                        _sig_err(e, e.cat(a(e, "iface"), e.s(" is not a callback"))),
                    ),
                    e.let("cops", e.list_new(lt(e, "imember"))),
                    e.foreach(
                        e.call_m(e.v("cdef"), "members", e.tup()),
                        "cm",
                        e.if_only(
                            e.eq(e.call_m(e.v("cm"), "kind", e.tup()), e.s("op")),
                            push(e, e.v("cops"), e.v("cm")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("cops"), "len"), num(e, 1))),
                        _sig_err(
                            e,
                            e.cat(
                                e.s("callback "),
                                a(e, "iface"),
                                e.s(" must have exactly one operation"),
                            ),
                        ),
                    ),
                    e.let("cop", e.call_m(e.v("cops"), "get", e.int_of(0))),
                    # A listener for one event type (`member`, the event's type): its first argument is that event,
                    # typed as the event's static interface (the spec's event data, met: `itable.events`).
                    e.let("evt", e.rec(e.p("on", dfalse(e)), e.p("iface", e.dstr("")), e.p("i", e.int_of(0)))),
                    e.match_of(
                        a(e, "member"),
                        "evn",
                        None,
                        e.p(
                            "some",
                            e.seq(
                                e.let("evs", e.call_m(a(e, "table"), "events", e.tup())),
                                e.if_only(
                                    e.not_(e.call_m(e.v("evs"), "has", e.v("evn"))),
                                    _sig_err(
                                        e,
                                        e.cat(e.s("no event type "), e.v("evn"), e.s(" in the spec's event data")),
                                    ),
                                ),
                                e.let(
                                    "evi",
                                    hf(
                                        e, "h_event_iface", e.rec(e.p("table", a(e, "table")), e.p("event", e.v("evn")))
                                    ),
                                ),
                                e.if_only(
                                    e.eq(e.v("evi"), e.s("")),
                                    _sig_err(
                                        e,
                                        e.cat(
                                            e.s("the interfaces declared for event type "),
                                            e.v("evn"),
                                            e.s(" meet nowhere"),
                                        ),
                                    ),
                                ),
                                e.mb.set(e.fld(e.v("evt"), "on"), target_mb.dtrue(e)),
                                e.mb.set(e.fld(e.v("evt"), "iface"), e.v("evi")),
                            ),
                        ),
                        e.p("none", e.seq()),
                    ),
                    e.foreach(
                        e.call_m(e.v("cop"), "args", e.tup()),
                        "ar",
                        e.seq(
                            e.if_only(
                                e.call_m(e.v("ar"), "variadic", e.tup()),
                                _sig_err(
                                    e,
                                    e.cat(
                                        e.s("variadic callback argument "),
                                        e.call_m(e.v("ar"), "name", e.tup()),
                                        e.s(" is not supported"),
                                    ),
                                ),
                            ),
                            e.let(
                                "cpp",
                                hf(
                                    e,
                                    "h_param",
                                    e.rec(
                                        e.p("table", a(e, "table")),
                                        e.p("ty", e.call_m(e.v("ar"), "ty", e.tup())),
                                        e.p(
                                            "optional",
                                            e.call_m(e.v("ar"), "optional", e.tup()),
                                        ),
                                    ),
                                ),
                            ),
                            e.if_else(
                                and_b(e, e.fld(e.v("evt"), "on"), e.eq(e.fld(e.v("evt"), "i"), e.int_of(0))),
                                e.seq(
                                    e.if_only(
                                        e.not_(
                                            and_b(
                                                e,
                                                variant_is(e, e.call_m(e.v("cpp"), "kind", e.tup()), "handle"),
                                                hf(
                                                    e,
                                                    "h_ancestor",
                                                    e.rec(
                                                        e.p("table", a(e, "table")),
                                                        e.p("iface", e.fld(e.v("evt"), "iface")),
                                                        e.p("of", e.call_m(e.v("cpp"), "iface", e.tup())),
                                                    ),
                                                ),
                                            )
                                        ),
                                        _sig_err(
                                            e,
                                            e.cat(
                                                e.s("callback "),
                                                a(e, "iface"),
                                                e.s(" does not take the event's interface "),
                                                e.fld(e.v("evt"), "iface"),
                                            ),
                                        ),
                                    ),
                                    push(
                                        e,
                                        e.v("cb_args"),
                                        mk(
                                            e,
                                            "iparam",
                                            e.p("optional", e.call_m(e.v("cpp"), "optional", e.tup())),
                                            e.p("nullable", e.call_m(e.v("cpp"), "nullable", e.tup())),
                                            e.p("kind", e.call_m(e.v("cpp"), "kind", e.tup())),
                                            e.p("iface", e.opt_some(str_(e), e.fld(e.v("evt"), "iface"))),
                                        ),
                                    ),
                                ),
                                push(e, e.v("cb_args"), e.v("cpp")),
                            ),
                            e.incr(e.fld(e.v("evt"), "i")),
                        ),
                    ),
                    e.if_only(
                        and_b(e, e.fld(e.v("evt"), "on"), e.eq(e.fld(e.v("evt"), "i"), e.int_of(0))),
                        _sig_err(e, e.cat(e.s("callback "), a(e, "iface"), e.s(" takes no event"))),
                    ),
                    e.let(
                        "car",
                        hf(
                            e,
                            "h_abi_ret",
                            e.rec(
                                e.p("table", a(e, "table")),
                                e.p("ty", e.call_m(e.v("cop"), "ty", e.tup())),
                            ),
                        ),
                    ),
                    e.mb.set(e.fld(e.v("st"), "cb_ret"), e.fld(e.v("car"), "kind")),
                    ret_m(e, _sig_of(e)),
                ),
            ),
            # The member kinds: the member's name (its overload index split off), `constructor` for a constructor.
            e.let("mname", _some_str(e, a(e, "member"), "member hook without a member")),
            e.if_only(variant_is(e, a(e, "kind"), "intrinsic"), e.seq(*_intrinsic_sigs(e))),
            e.let("sp", hf(e, "h_split_overload", e.v("mname"))),
            e.let("basev", e.rec(e.p("v", e.fld(e.v("sp"), "base")))),
            e.if_only(
                variant_is(e, a(e, "kind"), "ctor"),
                e.seq(
                    e.mb.set(
                        e.fld(e.v("st"), "member"),
                        e.opt_some(str_(e), e.dstr("constructor")),
                    ),
                    e.mb.set(e.fld(e.v("basev"), "v"), e.dstr("constructor")),
                ),
            ),
            e.mb.set(e.fld(e.v("st"), "base"), e.opt_some(str_(e), e.fld(e.v("basev"), "v"))),
            e.let(
                "mkind",
                e.if_else(
                    variant_is(e, a(e, "kind"), "op"),
                    e.dstr("op"),
                    e.if_else(variant_is(e, a(e, "kind"), "ctor"), e.dstr("ctor"), e.dstr("attr")),
                ),
            ),
            e.let(
                "f",
                hf(
                    e,
                    "h_find",
                    e.rec(
                        e.p("table", a(e, "table")),
                        e.p("iface", a(e, "iface")),
                        e.p("member", e.fld(e.v("basev"), "v")),
                        e.p("kind", e.v("mkind")),
                        e.p("index", e.fld(e.v("sp"), "index")),
                    ),
                ),
            ),
            e.if_only(
                and_b(
                    e,
                    e.not_(e.call_m(e.v("f"), "found", e.tup())),
                    e.mb.operator_gt(e.call_m(e.v("f"), "count", e.tup()), num(e, 1)),
                ),
                _sig_err(
                    e,
                    e.cat(
                        to_str(e, e.call_m(e.v("f"), "count", e.tup())),
                        e.s(" overloads of "),
                        e.fld(e.v("basev"), "v"),
                        e.s(" on "),
                        e.call_m(e.v("f"), "iface", e.tup()),
                        e.s("; select one as "),
                        e.fld(e.v("basev"), "v"),
                        e.s("#<index> (declaration order from 0)"),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.call_m(e.v("f"), "found", e.tup())),
                _sig_err(
                    e,
                    e.cat(
                        e.s("no "),
                        e.v("mkind"),
                        e.s(" "),
                        e.v("mname"),
                        e.s(" on "),
                        a(e, "iface"),
                    ),
                ),
            ),
            e.mb.set(e.fld(e.v("st"), "iface"), e.call_m(e.v("f"), "iface", e.tup())),
            e.let("m", e.call_m(e.v("f"), "member", e.tup())),
            e.if_only(
                and_b(
                    e,
                    variant_is(e, a(e, "kind"), "set"),
                    e.call_m(e.v("m"), "readonly", e.tup()),
                ),
                _sig_err(e, e.cat(e.s("readonly attribute "), e.v("mname"))),
            ),
            e.if_only(
                e.not_(
                    or_b(
                        e,
                        variant_is(e, a(e, "kind"), "ctor"),
                        e.call_m(e.v("m"), "static_", e.tup()),
                    )
                ),
                e.mb.set(e.fld(e.v("st"), "self"), e.b(True)),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "op", "ctor"),
                e.foreach(
                    e.call_m(e.v("m"), "args", e.tup()),
                    "ar",
                    e.seq(
                        e.if_only(
                            e.call_m(e.v("ar"), "variadic", e.tup()),
                            _sig_err(
                                e,
                                e.cat(
                                    e.s("variadic argument "),
                                    e.call_m(e.v("ar"), "name", e.tup()),
                                    e.s(" is not supported"),
                                ),
                            ),
                        ),
                        push(
                            e,
                            e.v("args"),
                            hf(
                                e,
                                "h_param",
                                e.rec(
                                    e.p("table", a(e, "table")),
                                    e.p("ty", e.call_m(e.v("ar"), "ty", e.tup())),
                                    e.p(
                                        "optional",
                                        e.call_m(e.v("ar"), "optional", e.tup()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "set"),
                push(
                    e,
                    e.v("args"),
                    hf(
                        e,
                        "h_param",
                        e.rec(
                            e.p("table", a(e, "table")),
                            e.p("ty", e.call_m(e.v("m"), "ty", e.tup())),
                            e.p("optional", e.b(False)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "ctor"),
                e.seq(
                    e.mb.set(e.fld(e.v("st"), "ret_kind"), ltkind(e, "handle")),
                    e.mb.set(
                        e.fld(e.v("st"), "ret_iface"),
                        e.opt_some(str_(e), a(e, "iface")),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "op", "get"),
                e.seq(
                    e.let(
                        "ar",
                        hf(
                            e,
                            "h_abi_ret",
                            e.rec(
                                e.p("table", a(e, "table")),
                                e.p("ty", e.call_m(e.v("m"), "ty", e.tup())),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.fld(e.v("ar"), "out"),
                        e.mb.set(e.fld(e.v("st"), "ret_out"), e.b(True)),
                    ),
                    e.mb.set(e.fld(e.v("st"), "ret_kind"), e.fld(e.v("ar"), "kind")),
                    e.mb.set(e.fld(e.v("st"), "ret_iface"), e.fld(e.v("ar"), "iface")),
                ),
            ),
            e.if_only(
                variant_is(e, e.fld(e.v("st"), "ret_kind"), "buf"),
                _sig_err(e, e.cat(e.s("buffer-typed return of "), e.fld(e.v("basev"), "v"))),
            ),
            e.ret(_sig_of(e)),
        ),
    )
    fn_impl(
        e,
        x,
        "h_sig_name",
        body(
            e,
            e.if_only(
                e.eq(a(e, "name"), e.s("global")),
                ret_m(e, _sig_call(e, e.dstr(""), e.opt_none(str_(e)), "global")),
            ),
            *[
                e.if_only(
                    e.eq(a(e, "name"), e.s(name)),
                    ret_m(
                        e,
                        _sig_call(
                            e,
                            e.dstr(""),
                            e.opt_some(str_(e), e.dstr(name)),
                            "intrinsic",
                        ),
                    ),
                )
                for name in INTRINSICS
            ],
            e.let(
                "st",
                e.rec(
                    e.p("dot", e.int_of(0)),
                    e.p("a", e.list_new(e.mb.types_byte())),
                    e.p("b", e.list_new(e.mb.types_byte())),
                    e.p("nb", e.int_of(0)),
                    e.p("last", e.int_of(0)),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), a(e, "name")),
                "b",
                e.seq(
                    e.let("n", e.mb.as_(e.v("b"), int_t(e))),
                    e.if_else(
                        and_b(
                            e,
                            e.eq(e.fld(e.v("st"), "dot"), num(e, 0)),
                            _byte_is(e, e.v("n"), "."),
                        ),
                        e.mb.set(e.fld(e.v("st"), "dot"), e.int_of(1)),
                        e.if_else(
                            e.eq(e.fld(e.v("st"), "dot"), num(e, 0)),
                            push(e, e.fld(e.v("st"), "a"), e.v("b")),
                            e.seq(
                                push(e, e.fld(e.v("st"), "b"), e.v("b")),
                                e.incr(e.fld(e.v("st"), "nb")),
                                e.mb.set(e.fld(e.v("st"), "last"), e.v("n")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.fld(e.v("st"), "dot"), num(e, 0)),
                e.mb.panic(e.cat(e.s("webidl: malformed import name "), a(e, "name"))),
            ),
            e.let("set", _byte_is(e, e.fld(e.v("st"), "last"), "=")),
            e.let("mb", e.list_new(e.mb.types_byte())),
            e.let("i", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.fld(e.v("st"), "b"),
                "b",
                e.seq(
                    e.if_only(
                        or_b(
                            e,
                            e.not_(e.v("set")),
                            e.mb.operator_lt(
                                e.fld(e.v("i"), "v"),
                                e.mb.operator_sub(e.fld(e.v("st"), "nb"), num(e, 1)),
                            ),
                        ),
                        push(e, e.v("mb"), e.v("b")),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.let("iface", _utf8(e, e.fld(e.v("st"), "a"))),
            e.let("mtext", _utf8(e, e.v("mb"))),
            # a callback: `<callback>` then the event type of a listener for one (none: any event)
            e.let("cbp", e.call(e.mb.eval_str_utf8(), e.s(CALLBACK_MEMBER))),
            e.let("cbm", e.rec(e.p("pre", target_mb.dtrue(e)), e.p("i", e.int_of(0)))),
            e.let("cbrest", e.list_new(e.mb.types_byte())),
            e.foreach(
                e.v("mb"),
                "b",
                e.seq(
                    e.if_else(
                        e.mb.operator_lt(e.fld(e.v("cbm"), "i"), e.fld(e.v("cbp"), "len")),
                        e.if_only(
                            e.not_(e.eq(e.v("b"), e.call_m(e.v("cbp"), "get", e.fld(e.v("cbm"), "i")))),
                            e.mb.set(e.fld(e.v("cbm"), "pre"), dfalse(e)),
                        ),
                        push(e, e.v("cbrest"), e.v("b")),
                    ),
                    e.incr(e.fld(e.v("cbm"), "i")),
                ),
            ),
            e.if_only(
                and_b(
                    e,
                    e.fld(e.v("cbm"), "pre"),
                    e.mb.operator_ge(e.fld(e.v("cbm"), "i"), e.fld(e.v("cbp"), "len")),
                ),
                ret_m(
                    e,
                    _sig_call(
                        e,
                        e.v("iface"),
                        e.if_else(
                            e.eq(e.fld(e.v("cbrest"), "len"), e.int_of(0)),
                            e.opt_none(str_(e)),
                            e.opt_some(str_(e), _utf8(e, e.v("cbrest"))),
                        ),
                        "callback",
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("mtext"), e.s(CAST_MEMBER)),
                ret_m(e, _sig_call(e, e.v("iface"), e.opt_none(str_(e)), "cast")),
            ),
            e.if_only(
                e.eq(e.v("mtext"), e.s(CAST_REF_MEMBER)),
                ret_m(e, _sig_call(e, e.v("iface"), e.opt_none(str_(e)), "cast_ref")),
            ),
            e.let("member", e.opt_some(str_(e), e.v("mtext"))),
            e.if_only(e.v("set"), ret_m(e, _sig_call(e, e.v("iface"), e.v("member"), "set"))),
            e.if_only(
                e.eq(e.v("mtext"), e.s("constructor")),
                ret_m(e, _sig_call(e, e.v("iface"), e.v("member"), "ctor")),
            ),
            e.let("op", _sig_call(e, e.v("iface"), e.v("member"), "op")),
            e.if_only(e.call_m(e.v("op"), "ok", e.tup()), ret_m(e, e.v("op"))),
            e.ret(_sig_call(e, e.v("iface"), e.v("member"), "get")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_mangle",
        body(
            e,
            e.if_only(
                variant_is(e, a(e, "kind"), "callback"),
                ret_m(
                    e,
                    e.cat(
                        a(e, "iface"),
                        e.s("." + CALLBACK_MEMBER),
                        e.match_of(
                            a(e, "member"),
                            "__ev",
                            None,
                            e.p("some", e.v("__ev")),
                            e.p("none", e.dstr("")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "cast"),
                ret_m(e, e.cat(a(e, "iface"), e.s("." + CAST_MEMBER))),
            ),
            e.if_only(
                variant_is(e, a(e, "kind"), "cast_ref"),
                ret_m(e, e.cat(a(e, "iface"), e.s("." + CAST_REF_MEMBER))),
            ),
            e.let(
                "mname",
                _some_str(e, a(e, "member"), "import name of a member hook without a member"),
            ),
            e.if_only(variant_is(e, a(e, "kind"), "intrinsic"), ret_m(e, e.v("mname"))),
            e.ret(
                e.cat(
                    a(e, "iface"),
                    e.s("."),
                    e.v("mname"),
                    e.if_else(variant_is(e, a(e, "kind"), "set"), e.dstr("="), e.dstr("")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_table",
        body(
            e,
            e.let("defs", e.map_new(str_(e), lt(e, "idef"))),
            e.let("typedefs", e.map_new(str_(e), lt(e, "itype"))),
            e.let("kind", e.rec(e.p("v", e.dstr("")))),
            e.foreach(
                a(e, "defs"),
                "d0",
                e.seq(
                    e.mb.set(e.fld(e.v("kind"), "v"), e.call_m(e.v("d0"), "kind", e.tup())),
                    e.if_only(
                        e.eq(e.fld(e.v("kind"), "v"), e.s("typedef")),
                        e.call_m(
                            e.v("typedefs"),
                            "put",
                            e.tup(
                                e.call_m(e.v("d0"), "name", e.tup()),
                                e.call_m(e.v("d0"), "ty", e.tup()),
                            ),
                        ),
                    ),
                    e.if_only(
                        and_b(
                            e,
                            e.not_(e.eq(e.fld(e.v("kind"), "v"), e.s("typedef"))),
                            and_b(
                                e,
                                e.not_(e.eq(e.fld(e.v("kind"), "v"), e.s("includes"))),
                                e.not_(e.call_m(e.v("d0"), "partial", e.tup())),
                            ),
                        ),
                        e.call_m(
                            e.v("defs"),
                            "put",
                            e.tup(e.call_m(e.v("d0"), "name", e.tup()), e.v("d0")),
                        ),
                    ),
                ),
            ),
            e.foreach(
                a(e, "defs"),
                "d1",
                e.if_only(
                    and_b(
                        e,
                        e.call_m(e.v("d1"), "partial", e.tup()),
                        hf(
                            e,
                            "h_has",
                            e.rec(
                                e.p("defs", e.v("defs")),
                                e.p("name", e.call_m(e.v("d1"), "name", e.tup())),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.call_m(e.v("d1"), "members", e.tup()),
                        "m",
                        push(
                            e,
                            e.call_m(
                                e.call_m(
                                    e.v("defs"),
                                    "get",
                                    e.call_m(e.v("d1"), "name", e.tup()),
                                ),
                                "members",
                                e.tup(),
                            ),
                            e.v("m"),
                        ),
                    ),
                ),
            ),
            e.foreach(
                a(e, "defs"),
                "d2",
                e.if_only(
                    and_b(
                        e,
                        e.eq(e.call_m(e.v("d2"), "kind", e.tup()), e.s("includes")),
                        and_b(
                            e,
                            hf(
                                e,
                                "h_has",
                                e.rec(
                                    e.p("defs", e.v("defs")),
                                    e.p("name", e.call_m(e.v("d2"), "name", e.tup())),
                                ),
                            ),
                            hf(
                                e,
                                "h_has",
                                e.rec(
                                    e.p("defs", e.v("defs")),
                                    e.p("name", e.call_m(e.v("d2"), "parent", e.tup())),
                                ),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.call_m(
                            e.call_m(
                                e.v("defs"),
                                "get",
                                e.call_m(e.v("d2"), "parent", e.tup()),
                            ),
                            "members",
                            e.tup(),
                        ),
                        "m",
                        push(
                            e,
                            e.call_m(
                                e.call_m(
                                    e.v("defs"),
                                    "get",
                                    e.call_m(e.v("d2"), "name", e.tup()),
                                ),
                                "members",
                                e.tup(),
                            ),
                            e.v("m"),
                        ),
                    ),
                ),
            ),
            e.ret(
                mk(
                    e,
                    "itable",
                    e.p("defs", e.v("defs")),
                    e.p("typedefs", e.v("typedefs")),
                    e.p("events", a(e, "events")),
                )
            ),
        ),
    )

    x.append(e.finish(e.v("d")))
    defs = []
    defs.append(e.p("parse", e.v("h_parse")))
    defs.append(e.p("table", e.v("h_table")))
    defs.append(e.p("events", e.v("h_events")))
    for fn in [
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
        defs.append(e.p(fn, e.v("h_" + fn)))
    for obj in [
        "itype",
        "iarg",
        "imember",
        "idef",
        "itable",
        "ifound",
        "iparam",
        "isig",
    ]:
        defs.append(e.p(obj + "_t", t(e, obj)))
    defs.append(e.p("tkind_t", tkind_t(e)))
    defs.append(e.p("mkind_t", mkind_t(e)))
    for name in KIND_VARIANTS:
        defs.append(e.p(name, e.v(name)))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    texts = []
    for file in SPEC_FILES:
        texts.append(
            e.seq(
                e.let(
                    "f",
                    e.fld(e.import_git("w", SPEC_REPO, SPEC_COMMIT), "ed", "idl", file),
                ),
                e.ret(
                    _utf8(
                        e,
                        e.mb.as_(
                            e.call_m(
                                e.v("f"),
                                "read",
                                e.rec(
                                    e.p("offset", e.int_of(0)),
                                    e.p("len", e.fld(e.v("f"), "len")),
                                ),
                            ),
                            e.list_type(e.mb.types_byte()),
                        ),
                    )
                ),
            )
        )
        texts.append(e.s("\n"))
    y.append(e.let("text", e.cat(*texts)))
    y.append(e.let("spec_defs", e.call(e.fld(e.v("k"), "parse"), e.v("text"))))
    y.append(e.let("event_decls", e.call(e.fld(e.v("k"), "events"), _event_reads(e))))
    y.append(
        e.let(
            "spec",
            e.call(
                e.fld(e.v("k"), "table"),
                e.rec(e.p("defs", e.v("spec_defs")), e.p("events", e.v("event_decls"))),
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
    ydefs = []
    for name in names:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    ydefs.append(e.p("spec_defs", e.v("spec_defs")))
    ydefs.append(e.p("spec", e.v("spec")))
    y.append(e.ret(e.rec(*ydefs)))

    top = []
    top.append(e.let("s", e.lower(e.mb.seq(y))))
    exports = []
    for name in names:
        exports.append(e.p(name, e.fld(e.v("s"), name)))
    exports.append(e.p("spec_defs", e.fld(e.v("s"), "spec_defs")))
    exports.append(e.p("spec", e.fld(e.v("s"), "spec")))
    top.append(e.ret(e.rec(*exports)))
    return top
