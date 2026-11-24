"""synth-midi-sine.atz / synth-midi-sine-ir.atz: PipeWire MIDI-driven sine synth (llvm app)."""

from .. import target_mb as tm

import math

from ..pipewire import pipewire
from ..root_mode import platform_let, root_mode_finish
from ..target_mb import int_as

TWO_PI = 2.0 * math.pi
AMPLITUDE = 0.2
RATE = 48000.0


def _pointer_field(builder, pointer, *names):
    """Field `names[0]` of the C struct `pointer` points at, then on through each further pointer field."""
    for name in names:
        pointer = builder.field(tm.pointer_at(builder, pointer, builder.number(0)), name)
    return pointer


def _lowered_use(builder, name):
    return builder.lower(builder.use(name))


_LLVM_TYPES = ["i32", "u32", "f32", "f64", "void"]


def _refs_top(builder):
    return builder.use


def _type(builder, refs, name):
    base = name[len("t_") :]
    if base in _LLVM_TYPES:
        return builder.field(refs("llvm"), base)
    return refs(name)


class _Context:
    def __init__(self):
        self.setup = []
        self.top = []


def _def_type(builder, context, name, type_expression):
    context.setup.append(builder.let(name, type_expression))


def _def_value(builder, context, name, value):
    context.top.append(builder.let(name, value))


def _call_function(builder, function, argument):
    return builder.call(_lowered_use(builder, function), argument)


def _call_function_tuple(builder, function, *arguments):
    return builder.call(_lowered_use(builder, function), builder.tuple(*arguments))


def _convert(builder, type_, value):
    return builder.module_builder.as_(value, builder.lower(_type(builder, _refs_top(builder), type_)))


def _set(builder, base, value):
    return builder.module_builder.set(base, value)


def _c_string(builder, context, bind, content):
    _def_value(builder, context, bind, builder.call_method(_refs_top(builder)("ll"), "cstr", builder.string(content)))


def _initializer(builder, form, *arguments):
    """The llvm data initializer form `form` (`llvm.init_<form>`) of the payload `arguments` (none: the unit forms)."""
    return builder.call(
        builder.field(_refs_top(builder)("llvm"), "init_" + form), arguments[0] if arguments else builder.tuple()
    )


def _global(builder, context, bind, name, type_, initializer):
    """A global of the llvm type `type_` initialized by the llvm initializer form `initializer` (None: zero)."""
    top = _refs_top(builder)
    _def_value(
        builder,
        context,
        bind,
        builder.call(
            builder.field(top("llvm"), "global_def"),
            builder.record(
                builder.entry("mod", top("ll")),
                builder.entry("name", builder.string(name)),
                builder.entry("ty", _type(builder, top, type_)),
                builder.entry("init", _initializer(builder, "zero") if initializer is None else initializer),
            ),
        ),
    )


def _function(builder, context, name, parameter_names, parameter_types, return_type, body):
    top = _refs_top(builder)
    setup = _refs_top(builder)
    names = []
    types = []
    for parameter_name, parameter_type in zip(parameter_names, parameter_types):
        names.append(builder.string(parameter_name))
        types.append(_type(builder, setup, parameter_type))
    _def_type(
        builder,
        context,
        name + "_fn_t",
        builder.call_method(
            builder.use("llvm"),
            "fn",
            builder.record(
                builder.entry("params", builder.tuple(*types)), builder.entry("ret", _type(builder, setup, return_type))
            ),
        ),
    )
    fields = [
        builder.entry("params", builder.tuple(*names)),
        builder.entry("ty", top(name + "_fn_t")),
        builder.entry("body", builder.stage(body)),
    ]
    # `main` is the app's C entry point, its platform's; the others are the module's own functions
    defined = (
        builder.call(
            builder.field(top("platform"), "main_fn"), builder.record(builder.entry("mod", top("ll")), *fields)
        )
        if name == "main"
        else builder.call(
            builder.field(top("llvm"), "func_fn"),
            builder.record(builder.entry("mod", top("ll")), builder.entry("name", builder.string(name)), *fields),
        )
    )
    _def_value(builder, context, name, defined)


def _events(builder, context, bind, name, process):
    """The constant `pw_stream_events` struct `name`: version 2, the `process` callback, the other hooks null."""
    top = _refs_top(builder)
    fields = [_initializer(builder, "int", builder.number(2))]
    for callback in [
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
        fields.append(
            _initializer(builder, "ptr", builder.use(process))
            if callback == "process"
            else _initializer(builder, "null")
        )
    _def_value(
        builder,
        context,
        bind,
        builder.call(
            builder.field(top("llvm"), "const_def"),
            builder.record(
                builder.entry("mod", top("ll")),
                builder.entry("name", builder.string(name)),
                builder.entry("ty", top("t_events")),
                builder.entry(
                    "init",
                    _initializer(builder, "agg", builder.list_new(builder.field(top("llvm"), "init_t"), *fields)),
                ),
            ),
        ),
    )


def _with_streams(builder, body):
    """A callback's body: `body` with `ss` the streams record borrowed from the global (none before `main` sets it
    and after the loop ends: the callback does nothing)."""
    return builder.match_of(
        _streams_cell(builder), "ss", None, builder.entry("some", body), builder.entry("none", builder.sequence())
    )


def _streams_cell(builder):
    """The global's place: the option of the streams record."""
    return builder.field(
        builder.module_builder.as_(
            builder.call(_lowered_use(builder, "g_streams"), builder.tuple()), _lowered_use(builder, "cell_raw")
        ),
        "st",
    )


def _stream_new(builder, stream, props, media, category, role, name, events):
    """Statements: the owned properties `props` (media type, category and role) and the owned stream `stream` named
    `name` over them (moved in) with the events `events`, on the loop `l`."""
    return [
        builder.let(
            props,
            _call_function_tuple(
                builder,
                "properties_new",
                _lowered_use(builder, "s_media_type"),
                _lowered_use(builder, media),
                _lowered_use(builder, "s_media_category"),
                _lowered_use(builder, category),
                _lowered_use(builder, "s_media_role"),
                _lowered_use(builder, role),
                _lowered_use(builder, "nullp"),
            ),
        ),
        builder.let(
            stream,
            _call_function_tuple(
                builder,
                "stream_new",
                builder.use("l"),
                _lowered_use(builder, name),
                builder.call(builder.field(builder.use(props), "move"), builder.tuple()),
                _lowered_use(builder, events),
                _lowered_use(builder, "nullp"),
            ),
        ),
    ]


def _pipewire_type(builder, refs, name):
    return builder.call_method(refs("pw"), name, builder.tuple())


def module(builder, mode):
    context = _Context()
    setup = context.setup
    top = context.top
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(platform_let(builder))
    setup.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    setup.append(
        builder.let("pw", builder.call(builder.import_local("pipewire", "pipewire-1.6.atz"), builder.use("ll")))
    )
    setup.append(
        builder.let("t_pv", builder.call_method(builder.use("llvm"), "ptr", builder.field(builder.use("llvm"), "void")))
    )
    setup.append(builder.let("t_events", _pipewire_type(builder, _refs_top(builder), "pw_stream_events")))
    setup.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    setup.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    setup.append(
        builder.let(
            "streams_r",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("audio", _pipewire_type(builder, _refs_top(builder), "stream")),
                            builder.entry("midi", _pipewire_type(builder, _refs_top(builder), "stream")),
                        ),
                    )
                ),
            ),
        )
    )
    setup.append(builder.let("streams_new", builder.field(builder.use("streams_r"), "new")))
    setup.append(
        builder.let(
            "streams_opt",
            builder.call(builder.field(builder.use("option"), "type"), builder.field(builder.use("streams_r"), "type")),
        )
    )
    setup.append(builder.let("streams_some", builder.field(builder.use("streams_opt"), "some")))
    setup.append(builder.let("streams_none", builder.field(builder.use("streams_opt"), "none")))
    setup.append(
        builder.let(
            "cell_s",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(builder.entry("st", builder.field(builder.use("streams_opt"), "type"))),
            ),
        )
    )
    setup.append(
        builder.let(
            "cell_raw",
            builder.field(builder.call(builder.field(builder.use("record"), "over"), builder.use("cell_s")), "raw"),
        )
    )
    # The control pointer type: a sequence's end (its `next`) is compared against the control cursor as one.
    setup.append(
        builder.let(
            "t_pctrl",
            builder.call_method(
                builder.use("llvm"), "ptr", _pipewire_type(builder, _refs_top(builder), "spa_pod_control")
            ),
        )
    )
    for stream in ["audio", "midi"]:
        payload = (
            builder.field(builder.use("llvm"), "f32")
            if stream == "audio"
            else _pipewire_type(builder, _refs_top(builder), "spa_pod_sequence")
        )
        setup.append(
            builder.let(
                "t_buf_" + stream,
                builder.call_method(
                    builder.use("pw"),
                    "buffer_t",
                    builder.record(builder.entry("name", builder.string(stream)), builder.entry("payload", payload)),
                ),
            )
        )
        # The global (reference) types of the pointers compared against null (null is a reference of a global type).
        for kind, pointee in [("pbuf", builder.use("t_buf_" + stream)), ("ppayload", payload)]:
            setup.append(
                builder.let(
                    "gt_" + kind + "_" + stream,
                    builder.call_method(builder.use("llvm"), "ptr", pointee),
                )
            )
        for op in ["dequeue", "queue"]:
            _def_type(
                builder,
                context,
                op + "_" + stream + "_fn_t",
                builder.call_method(builder.use("pw"), op + "_buffer_t", builder.use("t_buf_" + stream)),
            )
            _def_value(
                builder,
                context,
                op + "_" + stream,
                builder.call(
                    builder.field(_refs_top(builder)("llvm"), "extern_fn"),
                    builder.record(
                        builder.entry("libs", builder.tuple(builder.string(pipewire.LIBRARY))),
                        builder.entry("name", builder.string("pw_stream_" + op + "_buffer")),
                        builder.entry("ty", _refs_top(builder)(op + "_" + stream + "_fn_t")),
                    ),
                ),
            )
    _def_type(
        builder,
        context,
        "t_range_u32",
        builder.call_method(builder.use("llvm"), "range", builder.field(builder.use("llvm"), "u32")),
    )
    _def_value(builder, context, "nullp", builder.call_method(_refs_top(builder)("ll"), "null", builder.tuple()))
    _def_value(builder, context, "ptr_cast", builder.field(_refs_top(builder)("llvm"), "ptr_cast"))
    _def_value(builder, context, "t_pctrl", _refs_top(builder)("t_pctrl"))
    # The null reference under each pointer type it is compared against (pointers never convert implicitly).
    for stream in ["audio", "midi"]:
        for kind in ["pbuf", "ppayload"]:
            _def_value(
                builder,
                context,
                "null_" + kind + "_" + stream,
                builder.call(
                    builder.field(_refs_top(builder)("llvm"), "ref_fn"),
                    builder.record(
                        builder.entry("ref", builder.string("null")),
                        builder.entry("ty", _refs_top(builder)("gt_" + kind + "_" + stream)),
                    ),
                ),
            )
    _def_value(builder, context, "range_u32", _refs_top(builder)("t_range_u32"))
    _def_value(
        builder,
        context,
        "loop",
        builder.field(_refs_top(builder)("llvm"), "loop"),
    )

    for function in ["sin", "exp2"]:
        _def_value(builder, context, function, builder.field(_refs_top(builder)("c"), function))
    for function in [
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
        _def_value(builder, context, function, _pipewire_type(builder, _refs_top(builder), function))

    for global_name in ["g_phase", "g_inc", "g_gate"]:
        _global(builder, context, global_name, global_name, "t_f64", _initializer(builder, "float", builder.number(0)))
    _global(builder, context, "g_note", "g_note", "t_u32", _initializer(builder, "int", builder.number(0)))
    # The one global holding the streams: a static block of an option of the owned record of both (set once they
    # are connected, before the loop runs; none again after it ends, which destroys them)
    _def_value(
        builder,
        context,
        "g_streams",
        builder.call(
            builder.field(_refs_top(builder)("llvm"), "alloc_dep"),
            builder.record(
                builder.entry("name", builder.string("g_streams")), builder.entry("ty", builder.use("cell_s"))
            ),
        ),
    )

    _c_string(builder, context, "s_media_type", "media.type")
    _c_string(builder, context, "s_audio", "Audio")
    _c_string(builder, context, "s_media_category", "media.category")
    _c_string(builder, context, "s_playback", "Playback")
    _c_string(builder, context, "s_media_role", "media.role")
    _c_string(builder, context, "s_music", "Music")
    _c_string(builder, context, "s_midi", "Midi")
    _c_string(builder, context, "s_capture", "Capture")
    _c_string(builder, context, "s_dsp", "DSP")
    _c_string(builder, context, "s_aname", "atsynth-out")
    _c_string(builder, context, "s_mname", "atsynth-midi-in")

    _function(
        builder,
        context,
        "on_process",
        ["data"],
        ["t_pv"],
        "t_void",
        _with_streams(
            builder,
            builder.sequence(
                builder.let("buf", _call_function(builder, "dequeue_audio", builder.field(builder.use("ss"), "audio"))),
                builder.if_only(
                    builder.module_builder.operator_ne(builder.use("buf"), _lowered_use(builder, "null_pbuf_audio")),
                    builder.sequence(
                        builder.let("datas", _pointer_field(builder, builder.use("buf"), "buffer", "datas")),
                        builder.let("out", _pointer_field(builder, builder.use("datas"), "data")),
                        builder.if_only(
                            builder.module_builder.operator_ne(
                                builder.use("out"), _lowered_use(builder, "null_ppayload_audio")
                            ),
                            builder.sequence(
                                builder.let(
                                    "maxframes",
                                    builder.module_builder.operator_div(
                                        _pointer_field(builder, builder.use("datas"), "maxsize"), builder.number(4)
                                    ),
                                ),
                                builder.let("req", _pointer_field(builder, builder.use("buf"), "requested")),
                                builder.let(
                                    "n0",
                                    builder.if_else(
                                        builder.equal(builder.use("req"), builder.number(0)),
                                        builder.use("maxframes"),
                                        int_as(
                                            builder,
                                            builder.use("req"),
                                            builder.lower(_type(builder, _refs_top(builder), "t_u32")),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "n",
                                    builder.if_else(
                                        builder.module_builder.operator_gt(builder.use("n0"), builder.use("maxframes")),
                                        builder.use("maxframes"),
                                        builder.use("n0"),
                                    ),
                                ),
                                builder.foreach(
                                    builder.call(
                                        _lowered_use(builder, "range_u32"),
                                        builder.call(
                                            builder.field(builder.use("n"), "wrap"),
                                            builder.lower(_type(builder, _refs_top(builder), "t_u32")),
                                        ),
                                    ),
                                    "i",
                                    builder.sequence(
                                        builder.let(
                                            "sv",
                                            builder.module_builder.operator_mul(
                                                _call_function(builder, "sin", _lowered_use(builder, "g_phase")),
                                                _lowered_use(builder, "g_gate"),
                                            ),
                                        ),
                                        _set(
                                            builder,
                                            tm.pointer_at(builder, builder.use("out"), builder.use("i")),
                                            builder.call(
                                                builder.field(builder.use("sv"), "to_float"),
                                                builder.lower(_type(builder, _refs_top(builder), "t_f32")),
                                            ),
                                        ),
                                        _set(
                                            builder,
                                            _lowered_use(builder, "g_phase"),
                                            builder.module_builder.operator_add(
                                                _lowered_use(builder, "g_phase"), _lowered_use(builder, "g_inc")
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(
                                                _lowered_use(builder, "g_phase"), builder.number(TWO_PI)
                                            ),
                                            _set(
                                                builder,
                                                _lowered_use(builder, "g_phase"),
                                                builder.module_builder.operator_sub(
                                                    _lowered_use(builder, "g_phase"), builder.number(TWO_PI)
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("chunk", _pointer_field(builder, builder.use("datas"), "chunk")),
                                _set(
                                    builder, _pointer_field(builder, builder.use("chunk"), "offset"), builder.number(0)
                                ),
                                _set(
                                    builder,
                                    _pointer_field(builder, builder.use("chunk"), "size"),
                                    builder.module_builder.operator_mul(builder.use("n"), builder.number(4)),
                                ),
                                _set(
                                    builder, _pointer_field(builder, builder.use("chunk"), "stride"), builder.number(4)
                                ),
                            ),
                        ),
                        _call_function_tuple(
                            builder, "queue_audio", builder.field(builder.use("ss"), "audio"), builder.use("buf")
                        ),
                    ),
                ),
            ),
        ),
    )

    midi_event = builder.if_else(
        builder.equal(builder.use("ctype"), _lowered_use(builder, "control_midi")),
        builder.sequence(
            builder.let("d", _pointer_field(builder, builder.use("c"), "body")),
            _set(
                builder,
                builder.use("st"),
                builder.module_builder.operator_and(
                    _convert(builder, "t_u32", tm.pointer_at(builder, builder.use("d"), builder.number(0))),
                    builder.number(240),
                ),
            ),
            _set(
                builder,
                builder.use("note"),
                _convert(builder, "t_u32", tm.pointer_at(builder, builder.use("d"), builder.number(1))),
            ),
            _set(
                builder,
                builder.use("vel"),
                _convert(builder, "t_u32", tm.pointer_at(builder, builder.use("d"), builder.number(2))),
            ),
            _set(builder, builder.use("have"), builder.number(1)),
        ),
        builder.if_only(
            builder.equal(builder.use("ctype"), _lowered_use(builder, "control_ump")),
            builder.sequence(
                builder.let(
                    "w", tm.pointer_at(builder, _pointer_field(builder, builder.use("c"), "words"), builder.number(0))
                ),
                builder.if_only(
                    builder.equal(
                        builder.module_builder.operator_shr(builder.use("w"), builder.number(28)), builder.number(2)
                    ),
                    builder.sequence(
                        _set(
                            builder,
                            builder.use("st"),
                            builder.module_builder.operator_and(
                                builder.module_builder.operator_shr(builder.use("w"), builder.number(16)),
                                builder.number(240),
                            ),
                        ),
                        _set(
                            builder,
                            builder.use("note"),
                            builder.module_builder.operator_and(
                                builder.module_builder.operator_shr(builder.use("w"), builder.number(8)),
                                builder.number(127),
                            ),
                        ),
                        _set(
                            builder,
                            builder.use("vel"),
                            builder.module_builder.operator_and(builder.use("w"), builder.number(127)),
                        ),
                        _set(builder, builder.use("have"), builder.number(1)),
                    ),
                ),
            ),
        ),
    )
    note_event = builder.if_only(
        builder.module_builder.operator_ne(builder.use("have"), builder.number(0)),
        builder.if_else(
            builder.module_builder.operator_and(
                builder.equal(builder.use("st"), builder.number(144)),
                builder.module_builder.operator_ne(builder.use("vel"), builder.number(0)),
            ),
            builder.sequence(
                _set(
                    builder,
                    _lowered_use(builder, "g_inc"),
                    builder.module_builder.operator_mul(
                        _call_function(
                            builder,
                            "exp2",
                            builder.module_builder.operator_div(
                                builder.module_builder.operator_sub(
                                    _convert(builder, "t_f64", builder.use("note")), builder.number(69)
                                ),
                                builder.number(12),
                            ),
                        ),
                        builder.number(TWO_PI * 440.0 / RATE),
                    ),
                ),
                _set(builder, _lowered_use(builder, "g_note"), builder.use("note")),
                _set(builder, _lowered_use(builder, "g_gate"), builder.number(AMPLITUDE)),
            ),
            builder.if_only(
                builder.module_builder.operator_or(
                    builder.equal(builder.use("st"), builder.number(128)),
                    builder.module_builder.operator_and(
                        builder.equal(builder.use("st"), builder.number(144)),
                        builder.equal(builder.use("vel"), builder.number(0)),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("note"), _lowered_use(builder, "g_note")),
                    _set(builder, _lowered_use(builder, "g_gate"), builder.number(0)),
                ),
            ),
        ),
    )
    _function(
        builder,
        context,
        "on_midi",
        ["data"],
        ["t_pv"],
        "t_void",
        _with_streams(
            builder,
            builder.sequence(
                builder.let("buf", _call_function(builder, "dequeue_midi", builder.field(builder.use("ss"), "midi"))),
                builder.if_only(
                    builder.module_builder.operator_ne(builder.use("buf"), _lowered_use(builder, "null_pbuf_midi")),
                    builder.sequence(
                        builder.let("seqp", _pointer_field(builder, builder.use("buf"), "buffer", "datas", "data")),
                        builder.if_only(
                            builder.module_builder.operator_ne(
                                builder.use("seqp"), _lowered_use(builder, "null_ppayload_midi")
                            ),
                            builder.if_only(
                                builder.equal(
                                    builder.field(_pointer_field(builder, builder.use("seqp"), "pod"), "type"),
                                    _lowered_use(builder, "pod_type_sequence"),
                                ),
                                builder.sequence(
                                    builder.let(
                                        "end",
                                        tm.convert(
                                            builder,
                                            _lowered_use(builder, "ptr_cast"),
                                            _pointer_field(builder, builder.use("seqp"), "next"),
                                            _lowered_use(builder, "t_pctrl"),
                                        ),
                                    ),
                                    builder.let("c", _pointer_field(builder, builder.use("seqp"), "controls")),
                                    builder.module_builder.labeled(
                                        "scan",
                                        builder.foreach(
                                            _lowered_use(builder, "loop"),
                                            "_",
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_gt(
                                                        builder.module_builder.operator_add(
                                                            builder.use("c"), builder.number(1)
                                                        ),
                                                        builder.use("end"),
                                                    ),
                                                    builder.module_builder.return_label("scan"),
                                                ),
                                                builder.let("st", _convert(builder, "t_u32", builder.number(0))),
                                                builder.let("note", _convert(builder, "t_u32", builder.number(0))),
                                                builder.let("vel", _convert(builder, "t_u32", builder.number(0))),
                                                builder.let("have", _convert(builder, "t_u32", builder.number(0))),
                                                builder.let("ctype", _pointer_field(builder, builder.use("c"), "type")),
                                                midi_event,
                                                note_event,
                                                _set(
                                                    builder,
                                                    builder.use("c"),
                                                    _pointer_field(builder, builder.use("c"), "next"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        _call_function_tuple(
                            builder, "queue_midi", builder.field(builder.use("ss"), "midi"), builder.use("buf")
                        ),
                    ),
                ),
            ),
        ),
    )

    _events(builder, context, "g_audio_events", "pw.events.audio", "on_process")
    _events(builder, context, "g_midi_events", "pw.events.midi", "on_midi")

    _function(
        builder,
        context,
        "main",
        [],
        [],
        "t_i32",
        builder.sequence(
            _call_function_tuple(builder, "pw_init", _lowered_use(builder, "nullp"), _lowered_use(builder, "nullp")),
            # The PipeWire objects live in this block: the streams in the global from before the loop runs until it
            # ends (none again then: destroyed), then the loop at the block's end, before pw_deinit. The streams take
            # their properties by move.
            builder.sequence(
                builder.let("mloop", _call_function(builder, "main_loop_new", _lowered_use(builder, "nullp"))),
                builder.let("l", _call_function(builder, "pw_main_loop_get_loop", builder.use("mloop"))),
                *_stream_new(
                    builder, "astream", "aprops", "s_audio", "s_playback", "s_music", "s_aname", "g_audio_events"
                ),
                *_stream_new(builder, "mstream", "mprops", "s_midi", "s_capture", "s_dsp", "s_mname", "g_midi_events"),
                _call_function_tuple(
                    builder,
                    "pw_stream_connect",
                    builder.use("astream"),
                    _lowered_use(builder, "direction_output"),
                    _lowered_use(builder, "id_any"),
                    _lowered_use(builder, "flags_autoconnect_map_rt"),
                    _lowered_use(builder, "params_audio"),
                    builder.number(1),
                ),
                _call_function_tuple(
                    builder,
                    "pw_stream_connect",
                    builder.use("mstream"),
                    _lowered_use(builder, "direction_input"),
                    _lowered_use(builder, "id_any"),
                    _lowered_use(builder, "flags_autoconnect_map_rt"),
                    _lowered_use(builder, "params_midi"),
                    builder.number(1),
                ),
                # the callbacks reach the streams through the global
                _set(
                    builder,
                    _streams_cell(builder),
                    builder.call(
                        _lowered_use(builder, "streams_some"),
                        builder.call(
                            _lowered_use(builder, "streams_new"),
                            builder.record(
                                builder.entry(
                                    "audio",
                                    builder.call(builder.field(builder.use("astream"), "move"), builder.tuple()),
                                ),
                                builder.entry(
                                    "midi", builder.call(builder.field(builder.use("mstream"), "move"), builder.tuple())
                                ),
                            ),
                        ),
                    ),
                ),
                _call_function(builder, "pw_main_loop_run", builder.use("mloop")),
                _set(
                    builder,
                    _streams_cell(builder),
                    builder.call(_lowered_use(builder, "streams_none"), builder.tuple()),
                ),
            ),
            _call_function(builder, "pw_deinit", builder.tuple()),
            builder.return_(builder.number(0)),
        ),
    )

    top.append(root_mode_finish(mode, builder, _refs_top(builder)("platform"), _refs_top(builder)("ll")))
    return setup + top
