"""synth-midi-sine.atz / synth-midi-sine-ir.atz: PipeWire MIDI-driven sine synth (llvm app)."""

from .. import target_mb as tm

import math

from ..pipewire import pipewire
from ..root_mode import platform_let, root_mode_finish
from ..target_mb import int_as

TWO_PI = 2.0 * math.pi
AMP = 0.2
RATE = 48000.0


def _pf(e, ptr, *names):
    """Field `names[0]` of the C struct `ptr` points at, then on through each further pointer field."""
    for name in names:
        ptr = e.fld(tm.ptr_at(e, ptr, e.n(0)), name)
    return ptr


def _lo(e, name):
    return e.lower(e.v(name))


_LLVM_TYPES = ["i32", "u32", "f32", "f64", "void"]


def _refs_top(e):
    return e.v


def _ty(e, refs, name):
    base = name[len("t_") :]
    if base in _LLVM_TYPES:
        return e.fld(refs("llvm"), base)
    return refs(name)


class _Cx:
    def __init__(self):
        self.setup = []
        self.top = []


def _def_type(e, cx, name, type_expr):
    cx.setup.append(e.let(name, type_expr))


def _def_value(e, cx, name, value):
    cx.top.append(e.let(name, value))


def _call_fn(e, fn, arg):
    return e.call(_lo(e, fn), arg)


def _call_fn_tup(e, fn, *args):
    return e.call(_lo(e, fn), e.tup(*args))


def _conv(e, type_, value):
    return e.mb.as_(value, e.lower(_ty(e, _refs_top(e), type_)))


def _set(e, base, value):
    return e.mb.set(base, value)


def _cstr(e, cx, bind, content):
    _def_value(e, cx, bind, e.call_m(_refs_top(e)("ll"), "cstr", e.s(content)))


def _init(e, form, *args):
    """The llvm data initializer form `form` (`llvm.init_<form>`) of the payload `args` (none: the unit forms)."""
    return e.call(e.fld(_refs_top(e)("llvm"), "init_" + form), args[0] if args else e.tup())


def _global(e, cx, bind, name, type_, init):
    """A global of the llvm type `type_` initialized by the llvm initializer form `init` (None: zero)."""
    top = _refs_top(e)
    _def_value(
        e,
        cx,
        bind,
        e.call(
            e.fld(top("llvm"), "global_def"),
            e.rec(
                e.p("mod", top("ll")),
                e.p("name", e.s(name)),
                e.p("ty", _ty(e, top, type_)),
                e.p("init", _init(e, "zero") if init is None else init),
            ),
        ),
    )


def _func(e, cx, name, param_names, param_types, ret, body):
    top = _refs_top(e)
    setup = _refs_top(e)
    names = []
    types = []
    for param_name, param_type in zip(param_names, param_types):
        names.append(e.s(param_name))
        types.append(_ty(e, setup, param_type))
    _def_type(
        e,
        cx,
        name + "_fn_t",
        e.call_m(
            e.v("llvm"),
            "fn",
            e.rec(e.p("params", e.tup(*types)), e.p("ret", _ty(e, setup, ret))),
        ),
    )
    fields = [
        e.p("params", e.tup(*names)),
        e.p("ty", top(name + "_fn_t")),
        e.p("body", e.stage(body)),
    ]
    # `main` is the app's C entry point, its platform's; the others are the module's own functions
    defined = (
        e.call(e.fld(top("platform"), "main_fn"), e.rec(e.p("mod", top("ll")), *fields))
        if name == "main"
        else e.call(e.fld(top("llvm"), "func_fn"), e.rec(e.p("mod", top("ll")), e.p("name", e.s(name)), *fields))
    )
    _def_value(e, cx, name, defined)


def _events(e, cx, bind, name, process):
    """The constant `pw_stream_events` struct `name`: version 2, the `process` callback, the other hooks null."""
    top = _refs_top(e)
    fields = [_init(e, "int", e.n(2))]
    for f in [
        "destroy",
        "state_changed",
        "control_info",
        "io_changed",
        "param_changed",
        "add_buffer",
        "remove_buffer",
        "process",
        "drained",
        "command",
        "trigger_done",
    ]:
        fields.append(_init(e, "ptr", e.v(process)) if f == "process" else _init(e, "null"))
    _def_value(
        e,
        cx,
        bind,
        e.call(
            e.fld(top("llvm"), "const_def"),
            e.rec(
                e.p("mod", top("ll")),
                e.p("name", e.s(name)),
                e.p("ty", top("t_events")),
                e.p(
                    "init",
                    _init(e, "agg", e.list_new(e.fld(top("llvm"), "init_t"), *fields)),
                ),
            ),
        ),
    )


def _with_streams(e, body):
    """A callback's body: `body` with `ss` the streams record borrowed from the global (none before `main` sets it
    and after the loop ends: the callback does nothing)."""
    return e.match_of(_streams_cell(e), "ss", None, e.p("some", body), e.p("none", e.seq()))


def _streams_cell(e):
    """The global's place: the option of the streams record."""
    return e.fld(e.mb.as_(e.call(_lo(e, "g_streams"), e.tup()), _lo(e, "cell_raw")), "st")


def _stream_new(e, stream, props, media, category, role, name, events):
    """Statements: the owned properties `props` (media type, category and role) and the owned stream `stream` named
    `name` over them (moved in) with the events `events`, on the loop `l`."""
    return [
        e.let(
            props,
            _call_fn_tup(
                e,
                "properties_new",
                _lo(e, "s_media_type"),
                _lo(e, media),
                _lo(e, "s_media_category"),
                _lo(e, category),
                _lo(e, "s_media_role"),
                _lo(e, role),
                _lo(e, "nullp"),
            ),
        ),
        e.let(
            stream,
            _call_fn_tup(
                e,
                "stream_new",
                e.v("l"),
                _lo(e, name),
                e.call(e.fld(e.v(props), "move"), e.tup()),
                _lo(e, events),
                _lo(e, "nullp"),
            ),
        ),
    ]


def _pw_t(e, refs, name):
    return e.call_m(refs("pw"), name, e.tup())


def module(e, mode):
    cx = _Cx()
    setup = cx.setup
    top = cx.top
    setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(platform_let(e))
    setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    setup.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    setup.append(e.let("pw", e.call(e.import_local("pipewire", "pipewire-1.6.atz"), e.v("ll"))))
    setup.append(e.let("t_pv", e.call_m(e.v("llvm"), "ptr", e.fld(e.v("llvm"), "void"))))
    setup.append(e.let("t_events", _pw_t(e, _refs_top(e), "pw_stream_events")))
    setup.append(e.let("record", e.import_local("record", "record-llvm.atz")))
    setup.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    setup.append(
        e.let(
            "streams_r",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(
                    e.p(
                        "fields",
                        e.rec(
                            e.p("audio", _pw_t(e, _refs_top(e), "stream")),
                            e.p("midi", _pw_t(e, _refs_top(e), "stream")),
                        ),
                    )
                ),
            ),
        )
    )
    setup.append(e.let("streams_new", e.fld(e.v("streams_r"), "new")))
    setup.append(e.let("streams_opt", e.call(e.fld(e.v("option"), "type"), e.fld(e.v("streams_r"), "type"))))
    setup.append(e.let("streams_some", e.fld(e.v("streams_opt"), "some")))
    setup.append(e.let("streams_none", e.fld(e.v("streams_opt"), "none")))
    setup.append(
        e.let("cell_s", e.call(e.fld(e.v("llvm"), "record"), e.rec(e.p("st", e.fld(e.v("streams_opt"), "type")))))
    )
    setup.append(e.let("cell_raw", e.fld(e.call(e.fld(e.v("record"), "over"), e.v("cell_s")), "raw")))
    # The control pointer type: a sequence's end (its `next`) is compared against the control cursor as one.
    setup.append(
        e.let(
            "t_pctrl",
            e.call_m(e.v("llvm"), "ptr", _pw_t(e, _refs_top(e), "spa_pod_control")),
        )
    )
    for stream in ["audio", "midi"]:
        payload = e.fld(e.v("llvm"), "f32") if stream == "audio" else _pw_t(e, _refs_top(e), "spa_pod_sequence")
        setup.append(
            e.let(
                "t_buf_" + stream,
                e.call_m(
                    e.v("pw"),
                    "buffer_t",
                    e.rec(e.p("name", e.s(stream)), e.p("payload", payload)),
                ),
            )
        )
        # The global (reference) types of the pointers compared against null (null is a reference of a global type).
        for kind, pointee in [("pbuf", e.v("t_buf_" + stream)), ("ppayload", payload)]:
            setup.append(
                e.let(
                    "gt_" + kind + "_" + stream,
                    e.call_m(e.v("llvm"), "ptr", pointee),
                )
            )
        for op in ["dequeue", "queue"]:
            _def_type(
                e,
                cx,
                op + "_" + stream + "_fn_t",
                e.call_m(e.v("pw"), op + "_buffer_t", e.v("t_buf_" + stream)),
            )
            _def_value(
                e,
                cx,
                op + "_" + stream,
                e.call(
                    e.fld(_refs_top(e)("llvm"), "extern_fn"),
                    e.rec(
                        e.p("libs", e.tup(e.s(pipewire.LIB))),
                        e.p("name", e.s("pw_stream_" + op + "_buffer")),
                        e.p("ty", _refs_top(e)(op + "_" + stream + "_fn_t")),
                    ),
                ),
            )
    _def_type(e, cx, "t_range_u32", e.call_m(e.v("llvm"), "range", e.fld(e.v("llvm"), "u32")))
    _def_value(e, cx, "nullp", e.call_m(_refs_top(e)("ll"), "null", e.tup()))
    _def_value(e, cx, "ptr_cast", e.fld(_refs_top(e)("llvm"), "ptr_cast"))
    _def_value(e, cx, "t_pctrl", _refs_top(e)("t_pctrl"))
    # The null reference under each pointer type it is compared against (pointers never convert implicitly).
    for stream in ["audio", "midi"]:
        for kind in ["pbuf", "ppayload"]:
            _def_value(
                e,
                cx,
                "null_" + kind + "_" + stream,
                e.call(
                    e.fld(_refs_top(e)("llvm"), "ref_fn"),
                    e.rec(
                        e.p("ref", e.s("null")),
                        e.p("ty", _refs_top(e)("gt_" + kind + "_" + stream)),
                    ),
                ),
            )
    _def_value(e, cx, "range_u32", _refs_top(e)("t_range_u32"))
    _def_value(
        e,
        cx,
        "loop",
        e.fld(_refs_top(e)("llvm"), "loop"),
    )

    for fn in ["sin", "exp2"]:
        _def_value(e, cx, fn, e.fld(_refs_top(e)("c"), fn))
    for fn in [
        "pw_init",
        "pw_deinit",
        "pw_main_loop_get_loop",
        "pw_main_loop_run",
        "pw_stream_connect",
        "main_loop_new",
        "properties_new",
        "stream_new",
        "direction_input",
        "direction_output",
        "id_any",
        "flags_autoconnect_map_rt",
        "pod_type_sequence",
        "control_midi",
        "control_ump",
        "params_audio",
        "params_midi",
    ]:
        _def_value(e, cx, fn, _pw_t(e, _refs_top(e), fn))

    for g in ["g_phase", "g_inc", "g_gate"]:
        _global(e, cx, g, g, "t_f64", _init(e, "float", e.n(0)))
    _global(e, cx, "g_note", "g_note", "t_u32", _init(e, "int", e.n(0)))
    # The one global holding the streams: a static block of an option of the owned record of both (set once they
    # are connected, before the loop runs; none again after it ends, which destroys them)
    _def_value(
        e,
        cx,
        "g_streams",
        e.call(
            e.fld(_refs_top(e)("llvm"), "alloc_dep"), e.rec(e.p("name", e.s("g_streams")), e.p("ty", e.v("cell_s")))
        ),
    )

    _cstr(e, cx, "s_media_type", "media.type")
    _cstr(e, cx, "s_audio", "Audio")
    _cstr(e, cx, "s_media_category", "media.category")
    _cstr(e, cx, "s_playback", "Playback")
    _cstr(e, cx, "s_media_role", "media.role")
    _cstr(e, cx, "s_music", "Music")
    _cstr(e, cx, "s_midi", "Midi")
    _cstr(e, cx, "s_capture", "Capture")
    _cstr(e, cx, "s_dsp", "DSP")
    _cstr(e, cx, "s_aname", "atsynth-out")
    _cstr(e, cx, "s_mname", "atsynth-midi-in")

    _func(
        e,
        cx,
        "on_process",
        ["data"],
        ["t_pv"],
        "t_void",
        _with_streams(
            e,
            e.seq(
                e.let("buf", _call_fn(e, "dequeue_audio", e.fld(e.v("ss"), "audio"))),
                e.if_only(
                    e.mb.operator_ne(e.v("buf"), _lo(e, "null_pbuf_audio")),
                    e.seq(
                        e.let("datas", _pf(e, e.v("buf"), "buffer", "datas")),
                        e.let("out", _pf(e, e.v("datas"), "data")),
                        e.if_only(
                            e.mb.operator_ne(e.v("out"), _lo(e, "null_ppayload_audio")),
                            e.seq(
                                e.let(
                                    "maxframes",
                                    e.mb.operator_div(_pf(e, e.v("datas"), "maxsize"), e.n(4)),
                                ),
                                e.let("req", _pf(e, e.v("buf"), "requested")),
                                e.let(
                                    "n0",
                                    e.if_else(
                                        e.eq(e.v("req"), e.n(0)),
                                        e.v("maxframes"),
                                        int_as(
                                            e,
                                            e.v("req"),
                                            e.lower(_ty(e, _refs_top(e), "t_u32")),
                                        ),
                                    ),
                                ),
                                e.let(
                                    "n",
                                    e.if_else(
                                        e.mb.operator_gt(e.v("n0"), e.v("maxframes")),
                                        e.v("maxframes"),
                                        e.v("n0"),
                                    ),
                                ),
                                e.foreach(
                                    e.call(
                                        _lo(e, "range_u32"),
                                        e.call(
                                            e.fld(e.v("n"), "wrap"),
                                            e.lower(_ty(e, _refs_top(e), "t_u32")),
                                        ),
                                    ),
                                    "i",
                                    e.seq(
                                        e.let(
                                            "sv",
                                            e.mb.operator_mul(
                                                _call_fn(e, "sin", _lo(e, "g_phase")),
                                                _lo(e, "g_gate"),
                                            ),
                                        ),
                                        _set(
                                            e,
                                            tm.ptr_at(e, e.v("out"), e.v("i")),
                                            e.call(
                                                e.fld(e.v("sv"), "to_float"),
                                                e.lower(_ty(e, _refs_top(e), "t_f32")),
                                            ),
                                        ),
                                        _set(
                                            e,
                                            _lo(e, "g_phase"),
                                            e.mb.operator_add(_lo(e, "g_phase"), _lo(e, "g_inc")),
                                        ),
                                        e.if_only(
                                            e.mb.operator_gt(_lo(e, "g_phase"), e.n(TWO_PI)),
                                            _set(
                                                e,
                                                _lo(e, "g_phase"),
                                                e.mb.operator_sub(_lo(e, "g_phase"), e.n(TWO_PI)),
                                            ),
                                        ),
                                    ),
                                ),
                                e.let("chunk", _pf(e, e.v("datas"), "chunk")),
                                _set(e, _pf(e, e.v("chunk"), "offset"), e.n(0)),
                                _set(
                                    e,
                                    _pf(e, e.v("chunk"), "size"),
                                    e.mb.operator_mul(e.v("n"), e.n(4)),
                                ),
                                _set(e, _pf(e, e.v("chunk"), "stride"), e.n(4)),
                            ),
                        ),
                        _call_fn_tup(e, "queue_audio", e.fld(e.v("ss"), "audio"), e.v("buf")),
                    ),
                ),
            ),
        ),
    )

    midi_event = e.if_else(
        e.eq(e.v("ctype"), _lo(e, "control_midi")),
        e.seq(
            e.let("d", _pf(e, e.v("c"), "body")),
            _set(
                e,
                e.v("st"),
                e.mb.operator_and(_conv(e, "t_u32", tm.ptr_at(e, e.v("d"), e.n(0))), e.n(240)),
            ),
            _set(e, e.v("note"), _conv(e, "t_u32", tm.ptr_at(e, e.v("d"), e.n(1)))),
            _set(e, e.v("vel"), _conv(e, "t_u32", tm.ptr_at(e, e.v("d"), e.n(2)))),
            _set(e, e.v("have"), e.n(1)),
        ),
        e.if_only(
            e.eq(e.v("ctype"), _lo(e, "control_ump")),
            e.seq(
                e.let("w", tm.ptr_at(e, _pf(e, e.v("c"), "words"), e.n(0))),
                e.if_only(
                    e.eq(e.mb.operator_shr(e.v("w"), e.n(28)), e.n(2)),
                    e.seq(
                        _set(
                            e,
                            e.v("st"),
                            e.mb.operator_and(e.mb.operator_shr(e.v("w"), e.n(16)), e.n(240)),
                        ),
                        _set(
                            e,
                            e.v("note"),
                            e.mb.operator_and(e.mb.operator_shr(e.v("w"), e.n(8)), e.n(127)),
                        ),
                        _set(e, e.v("vel"), e.mb.operator_and(e.v("w"), e.n(127))),
                        _set(e, e.v("have"), e.n(1)),
                    ),
                ),
            ),
        ),
    )
    note_event = e.if_only(
        e.mb.operator_ne(e.v("have"), e.n(0)),
        e.if_else(
            e.mb.operator_and(e.eq(e.v("st"), e.n(144)), e.mb.operator_ne(e.v("vel"), e.n(0))),
            e.seq(
                _set(
                    e,
                    _lo(e, "g_inc"),
                    e.mb.operator_mul(
                        _call_fn(
                            e,
                            "exp2",
                            e.mb.operator_div(
                                e.mb.operator_sub(_conv(e, "t_f64", e.v("note")), e.n(69)),
                                e.n(12),
                            ),
                        ),
                        e.n(TWO_PI * 440.0 / RATE),
                    ),
                ),
                _set(e, _lo(e, "g_note"), e.v("note")),
                _set(e, _lo(e, "g_gate"), e.n(AMP)),
            ),
            e.if_only(
                e.mb.operator_or(
                    e.eq(e.v("st"), e.n(128)),
                    e.mb.operator_and(e.eq(e.v("st"), e.n(144)), e.eq(e.v("vel"), e.n(0))),
                ),
                e.if_only(
                    e.eq(e.v("note"), _lo(e, "g_note")),
                    _set(e, _lo(e, "g_gate"), e.n(0)),
                ),
            ),
        ),
    )
    _func(
        e,
        cx,
        "on_midi",
        ["data"],
        ["t_pv"],
        "t_void",
        _with_streams(
            e,
            e.seq(
                e.let("buf", _call_fn(e, "dequeue_midi", e.fld(e.v("ss"), "midi"))),
                e.if_only(
                    e.mb.operator_ne(e.v("buf"), _lo(e, "null_pbuf_midi")),
                    e.seq(
                        e.let("seqp", _pf(e, e.v("buf"), "buffer", "datas", "data")),
                        e.if_only(
                            e.mb.operator_ne(e.v("seqp"), _lo(e, "null_ppayload_midi")),
                            e.if_only(
                                e.eq(
                                    e.fld(_pf(e, e.v("seqp"), "pod"), "type"),
                                    _lo(e, "pod_type_sequence"),
                                ),
                                e.seq(
                                    e.let(
                                        "end",
                                        tm.conv(
                                            e,
                                            _lo(e, "ptr_cast"),
                                            _pf(e, e.v("seqp"), "next"),
                                            _lo(e, "t_pctrl"),
                                        ),
                                    ),
                                    e.let("c", _pf(e, e.v("seqp"), "controls")),
                                    e.mb.labeled(
                                        "scan",
                                        e.foreach(
                                            _lo(e, "loop"),
                                            "_",
                                            e.seq(
                                                e.if_only(
                                                    e.mb.operator_gt(
                                                        e.mb.operator_add(e.v("c"), e.n(1)),
                                                        e.v("end"),
                                                    ),
                                                    e.mb.return_label("scan"),
                                                ),
                                                e.let("st", _conv(e, "t_u32", e.n(0))),
                                                e.let("note", _conv(e, "t_u32", e.n(0))),
                                                e.let("vel", _conv(e, "t_u32", e.n(0))),
                                                e.let("have", _conv(e, "t_u32", e.n(0))),
                                                e.let("ctype", _pf(e, e.v("c"), "type")),
                                                midi_event,
                                                note_event,
                                                _set(e, e.v("c"), _pf(e, e.v("c"), "next")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        _call_fn_tup(e, "queue_midi", e.fld(e.v("ss"), "midi"), e.v("buf")),
                    ),
                ),
            ),
        ),
    )

    _events(e, cx, "g_audio_events", "pw.events.audio", "on_process")
    _events(e, cx, "g_midi_events", "pw.events.midi", "on_midi")

    _func(
        e,
        cx,
        "main",
        [],
        [],
        "t_i32",
        e.seq(
            _call_fn_tup(e, "pw_init", _lo(e, "nullp"), _lo(e, "nullp")),
            # The PipeWire objects live in this block: the streams in the global from before the loop runs until it
            # ends (none again then: destroyed), then the loop at the block's end, before pw_deinit. The streams take
            # their properties by move.
            e.seq(
                e.let("mloop", _call_fn(e, "main_loop_new", _lo(e, "nullp"))),
                e.let("l", _call_fn(e, "pw_main_loop_get_loop", e.v("mloop"))),
                *_stream_new(e, "astream", "aprops", "s_audio", "s_playback", "s_music", "s_aname", "g_audio_events"),
                *_stream_new(e, "mstream", "mprops", "s_midi", "s_capture", "s_dsp", "s_mname", "g_midi_events"),
                _call_fn_tup(
                    e,
                    "pw_stream_connect",
                    e.v("astream"),
                    _lo(e, "direction_output"),
                    _lo(e, "id_any"),
                    _lo(e, "flags_autoconnect_map_rt"),
                    _lo(e, "params_audio"),
                    e.n(1),
                ),
                _call_fn_tup(
                    e,
                    "pw_stream_connect",
                    e.v("mstream"),
                    _lo(e, "direction_input"),
                    _lo(e, "id_any"),
                    _lo(e, "flags_autoconnect_map_rt"),
                    _lo(e, "params_midi"),
                    e.n(1),
                ),
                # the callbacks reach the streams through the global
                _set(
                    e,
                    _streams_cell(e),
                    e.call(
                        _lo(e, "streams_some"),
                        e.call(
                            _lo(e, "streams_new"),
                            e.rec(
                                e.p("audio", e.call(e.fld(e.v("astream"), "move"), e.tup())),
                                e.p("midi", e.call(e.fld(e.v("mstream"), "move"), e.tup())),
                            ),
                        ),
                    ),
                ),
                _call_fn(e, "pw_main_loop_run", e.v("mloop")),
                _set(e, _streams_cell(e), e.call(_lo(e, "streams_none"), e.tup())),
            ),
            _call_fn(e, "pw_deinit", e.tup()),
            e.ret(e.n(0)),
        ),
    )

    top.append(root_mode_finish(mode, e, _refs_top(e)("platform"), _refs_top(e)("ll")))
    return setup + top
