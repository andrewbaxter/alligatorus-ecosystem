"""synth-midi-sine.atz / synth-midi-sine-ir.atz: PipeWire MIDI-driven sine synth (llvm app)."""

from .. import target_builder

import math

from ..pipewire import pipewire
from ..root_mode import platform_let, root_mode_finish
from ..target_builder import int_as

TWO_PI = 2.0 * math.pi
AMPLITUDE = 0.2
RATE = 48000.0


def _pointer_field(builder, pointer, *names):
    """Field `names[0]` of the C struct `pointer` points at, then on through each further pointer field."""
    for name in names:
        pointer = builder.field(target_builder.pointer_at(builder, pointer, builder.number(0)), name)
    return pointer


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


_LLVM_TYPES = ["i32", "u32", "f32", "f64", "void"]


def _references_top(builder):
    return builder.use


def _type(builder, references, name):
    base = name[len("type_") :]
    if base in _LLVM_TYPES:
        return builder.field(references("llvm"), base)
    return references(name)


class _Context:
    def __init__(self):
        self.setup = []
        self.top = []


def _define_type(builder, context, name, type_expression):
    context.setup.append(builder.let(name, type_expression))


def _define_value(builder, context, name, value):
    context.top.append(builder.let(name, value))


def _call_function(builder, function, argument):
    return builder.call(_lower_use(builder, function), argument)


def _call_function_tuple(builder, function, *arguments):
    return builder.call(_lower_use(builder, function), builder.tuple(*arguments))


def _convert(builder, type_, value):
    return builder.module_builder.as_(value, builder.lower(_type(builder, _references_top(builder), type_)))


def _set(builder, base, value):
    return builder.module_builder.set(base, value)


def _c_string(builder, context, bind, content):
    _define_value(
        builder,
        context,
        bind,
        builder.call_method(_references_top(builder)("llvm_module"), "c_string", builder.string(content)),
    )


def _initializer(builder, form, *arguments):
    """The llvm data initializer form `form` (`llvm.init_<form>`) of the payload `arguments` (none: the unit forms)."""
    return builder.call(
        builder.field(_references_top(builder)("llvm"), "initializer_" + form),
        arguments[0] if arguments else builder.tuple(),
    )


def _global(builder, context, bind, name, type_, initializer):
    """A global of the llvm type `type_` initialized by the llvm initializer form `initializer` (None: zero)."""
    top = _references_top(builder)
    _define_value(
        builder,
        context,
        bind,
        builder.call(
            builder.field(top("llvm"), "global_variable_definition"),
            builder.record(
                builder.entry("module", top("llvm_module")),
                builder.entry("name", builder.string(name)),
                builder.entry("type", _type(builder, top, type_)),
                builder.entry("init", _initializer(builder, "zero") if initializer is None else initializer),
            ),
        ),
    )


def _function(builder, context, name, parameter_names, parameter_types, return_type, body):
    top = _references_top(builder)
    setup = _references_top(builder)
    names = []
    types = []
    for parameter_name, parameter_type in zip(parameter_names, parameter_types):
        names.append(builder.string(parameter_name))
        types.append(_type(builder, setup, parameter_type))
    _define_type(
        builder,
        context,
        name + "_function_type",
        builder.call_method(
            builder.use("llvm"),
            "function",
            builder.record(
                builder.entry("parameters", builder.tuple(*types)),
                builder.entry("return_type", _type(builder, setup, return_type)),
            ),
        ),
    )
    fields = [
        builder.entry("parameters", builder.tuple(*names)),
        builder.entry("type", top(name + "_function_type")),
        builder.entry("body", builder.stage(body)),
    ]
    # `main` is the app's C entry point, its platform's; the others are the module's own functions
    defined = (
        builder.call(
            builder.field(top("platform"), "main_function"),
            builder.record(builder.entry("module", top("llvm_module")), *fields),
        )
        if name == "main"
        else builder.call(
            builder.field(top("llvm"), "internal_function"),
            builder.record(
                builder.entry("module", top("llvm_module")), builder.entry("name", builder.string(name)), *fields
            ),
        )
    )
    _define_value(builder, context, name, defined)


def _events(builder, context, bind, name, process):
    """The constant `pw_stream_events` struct `name`: version 2, the `process` callback, the other hooks null."""
    top = _references_top(builder)
    fields = [_initializer(builder, "integer", builder.number(2))]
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
            _initializer(builder, "pointer", builder.use(process))
            if callback == "process"
            else _initializer(builder, "null")
        )
    _define_value(
        builder,
        context,
        bind,
        builder.call(
            builder.field(top("llvm"), "constant_definition"),
            builder.record(
                builder.entry("module", top("llvm_module")),
                builder.entry("name", builder.string(name)),
                builder.entry("type", top("type_events")),
                builder.entry(
                    "init",
                    _initializer(
                        builder, "aggregate", builder.list_new(builder.field(top("llvm"), "initializer_type"), *fields)
                    ),
                ),
            ),
        ),
    )


def _with_streams(builder, body):
    """A callback's body: `body` with `streams` the streams record borrowed from the global (none before `main` sets it
    and after the loop ends: the callback does nothing)."""
    return builder.match_of(
        _streams_cell(builder), "streams", None, builder.entry("some", body), builder.entry("none", builder.sequence())
    )


def _streams_cell(builder):
    """The global's place: the option of the streams record."""
    return builder.field(
        builder.module_builder.as_(
            builder.call(_lower_use(builder, "global_streams"), builder.tuple()), _lower_use(builder, "cell_raw")
        ),
        "streams",
    )


def _stream_new(builder, stream, properties, media, category, role, name, events):
    """Statements: the owned properties `properties` (media type, category and role) and the owned stream `stream` named
    `name` over them (moved in) with the events `events`, on the loop `pipewire_loop`."""
    return [
        builder.let(
            properties,
            _call_function_tuple(
                builder,
                "properties_new",
                _lower_use(builder, "string_media_type"),
                _lower_use(builder, media),
                _lower_use(builder, "string_media_category"),
                _lower_use(builder, category),
                _lower_use(builder, "string_media_role"),
                _lower_use(builder, role),
                _lower_use(builder, "null_pointer"),
            ),
        ),
        builder.let(
            stream,
            _call_function_tuple(
                builder,
                "stream_new",
                builder.use("pipewire_loop"),
                _lower_use(builder, name),
                builder.call(builder.field(builder.use(properties), "move"), builder.tuple()),
                _lower_use(builder, events),
                _lower_use(builder, "null_pointer"),
            ),
        ),
    ]


def _pipewire_type(builder, references, name):
    return builder.call_method(references("pipewire"), name, builder.tuple())


def module(builder, mode):
    context = _Context()
    setup = context.setup
    top = context.top
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(platform_let(builder))
    setup.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("libc", builder.import_local("libc", "libc-hosted.atz")))
    setup.append(
        builder.let(
            "pipewire", builder.call(builder.import_local("pipewire", "pipewire-1.6.atz"), builder.use("llvm_module"))
        )
    )
    setup.append(
        builder.let(
            "type_pointer_void",
            builder.call_method(builder.use("llvm"), "pointer", builder.field(builder.use("llvm"), "void")),
        )
    )
    setup.append(builder.let("type_events", _pipewire_type(builder, _references_top(builder), "pw_stream_events")))
    setup.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    setup.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    setup.append(
        builder.let(
            "streams_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("audio", _pipewire_type(builder, _references_top(builder), "stream")),
                            builder.entry("midi", _pipewire_type(builder, _references_top(builder), "stream")),
                        ),
                    )
                ),
            ),
        )
    )
    setup.append(builder.let("streams_new", builder.field(builder.use("streams_record"), "new")))
    setup.append(
        builder.let(
            "streams_option",
            builder.call(
                builder.field(builder.use("option"), "type"), builder.field(builder.use("streams_record"), "type")
            ),
        )
    )
    setup.append(builder.let("streams_some", builder.field(builder.use("streams_option"), "some")))
    setup.append(builder.let("streams_none", builder.field(builder.use("streams_option"), "none")))
    setup.append(
        builder.let(
            "cell_struct",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(builder.entry("streams", builder.field(builder.use("streams_option"), "type"))),
            ),
        )
    )
    setup.append(
        builder.let(
            "cell_raw",
            builder.field(
                builder.call(builder.field(builder.use("record"), "over"), builder.use("cell_struct")), "raw"
            ),
        )
    )
    # The control pointer type: a sequence's end (its `next`) is compared against the control cursor as one.
    setup.append(
        builder.let(
            "type_pointer_control",
            builder.call_method(
                builder.use("llvm"), "pointer", _pipewire_type(builder, _references_top(builder), "spa_pod_control")
            ),
        )
    )
    for stream in ["audio", "midi"]:
        payload = (
            builder.field(builder.use("llvm"), "f32")
            if stream == "audio"
            else _pipewire_type(builder, _references_top(builder), "spa_pod_sequence")
        )
        setup.append(
            builder.let(
                "type_buffer_" + stream,
                builder.call_method(
                    builder.use("pipewire"),
                    "buffer_type",
                    builder.record(builder.entry("name", builder.string(stream)), builder.entry("payload", payload)),
                ),
            )
        )
        # The global (reference) types of the pointers compared against null (null is a reference of a global type).
        for kind, pointee in [("pointer_buffer", builder.use("type_buffer_" + stream)), ("pointer_payload", payload)]:
            setup.append(
                builder.let(
                    "global_type_" + kind + "_" + stream,
                    builder.call_method(builder.use("llvm"), "pointer", pointee),
                )
            )
        for op in ["dequeue", "queue"]:
            _define_type(
                builder,
                context,
                op + "_" + stream + "_function_type",
                builder.call_method(builder.use("pipewire"), op + "_buffer_type", builder.use("type_buffer_" + stream)),
            )
            _define_value(
                builder,
                context,
                op + "_" + stream,
                builder.call(
                    builder.field(_references_top(builder)("llvm"), "extern_function"),
                    builder.record(
                        builder.entry("libraries", builder.tuple(builder.string(pipewire.LIBRARY))),
                        builder.entry("name", builder.string("pw_stream_" + op + "_buffer")),
                        builder.entry("type", _references_top(builder)(op + "_" + stream + "_function_type")),
                    ),
                ),
            )
    _define_type(
        builder,
        context,
        "type_range_u32",
        builder.call_method(builder.use("llvm"), "range", builder.field(builder.use("llvm"), "u32")),
    )
    _define_value(
        builder,
        context,
        "null_pointer",
        builder.call_method(_references_top(builder)("llvm_module"), "null", builder.tuple()),
    )
    _define_value(builder, context, "pointer_cast", builder.field(_references_top(builder)("llvm"), "pointer_cast"))
    _define_value(builder, context, "type_pointer_control", _references_top(builder)("type_pointer_control"))
    # The null reference under each pointer type it is compared against (pointers never convert implicitly).
    for stream in ["audio", "midi"]:
        for kind in ["pointer_buffer", "pointer_payload"]:
            _define_value(
                builder,
                context,
                "null_" + kind + "_" + stream,
                builder.call(
                    builder.field(_references_top(builder)("llvm"), "reference_function"),
                    builder.record(
                        builder.entry("ref", builder.string("null")),
                        builder.entry("type", _references_top(builder)("global_type_" + kind + "_" + stream)),
                    ),
                ),
            )
    _define_value(builder, context, "range_u32", _references_top(builder)("type_range_u32"))
    _define_value(
        builder,
        context,
        "loop",
        builder.field(_references_top(builder)("llvm"), "loop"),
    )

    for function in ["sin", "exp2"]:
        _define_value(builder, context, function, builder.field(_references_top(builder)("libc"), function))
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
        "flags_autoconnect_map_buffers_realtime_process",
        "pod_type_sequence",
        "control_midi",
        "control_ump",
        "parameters_audio",
        "parameters_midi",
    ]:
        _define_value(builder, context, function, _pipewire_type(builder, _references_top(builder), function))

    for global_name in ["global_phase", "global_increment", "global_gate"]:
        _global(
            builder, context, global_name, global_name, "type_f64", _initializer(builder, "float", builder.number(0))
        )
    _global(
        builder, context, "global_note", "global_note", "type_u32", _initializer(builder, "integer", builder.number(0))
    )
    # The one global holding the streams: a static block of an option of the owned record of both (set once they
    # are connected, before the loop runs; none again after it ends, which destroys them)
    _define_value(
        builder,
        context,
        "global_streams",
        builder.call(
            builder.field(_references_top(builder)("llvm"), "allocation_dependency"),
            builder.record(
                builder.entry("name", builder.string("global_streams")),
                builder.entry("type", builder.use("cell_struct")),
            ),
        ),
    )

    _c_string(builder, context, "string_media_type", "media.type")
    _c_string(builder, context, "string_audio", "Audio")
    _c_string(builder, context, "string_media_category", "media.category")
    _c_string(builder, context, "string_playback", "Playback")
    _c_string(builder, context, "string_media_role", "media.role")
    _c_string(builder, context, "string_music", "Music")
    _c_string(builder, context, "string_midi", "Midi")
    _c_string(builder, context, "string_capture", "Capture")
    _c_string(builder, context, "string_dsp", "DSP")
    _c_string(builder, context, "string_audio_name", "atsynth-out")
    _c_string(builder, context, "string_midi_name", "atsynth-midi-in")

    _function(
        builder,
        context,
        "on_process",
        ["data"],
        ["type_pointer_void"],
        "type_void",
        _with_streams(
            builder,
            builder.sequence(
                builder.let(
                    "buffer", _call_function(builder, "dequeue_audio", builder.field(builder.use("streams"), "audio"))
                ),
                builder.if_only(
                    builder.module_builder.operator_ne(
                        builder.use("buffer"), _lower_use(builder, "null_pointer_buffer_audio")
                    ),
                    builder.sequence(
                        builder.let("spa_data", _pointer_field(builder, builder.use("buffer"), "buffer", "datas")),
                        builder.let("out", _pointer_field(builder, builder.use("spa_data"), "data")),
                        builder.if_only(
                            builder.module_builder.operator_ne(
                                builder.use("out"), _lower_use(builder, "null_pointer_payload_audio")
                            ),
                            builder.sequence(
                                builder.let(
                                    "maximum_frames",
                                    builder.module_builder.operator_div(
                                        _pointer_field(builder, builder.use("spa_data"), "maxsize"), builder.number(4)
                                    ),
                                ),
                                builder.let("requested", _pointer_field(builder, builder.use("buffer"), "requested")),
                                builder.let(
                                    "frames_requested",
                                    builder.if_else(
                                        builder.equal(builder.use("requested"), builder.number(0)),
                                        builder.use("maximum_frames"),
                                        int_as(
                                            builder,
                                            builder.use("requested"),
                                            builder.lower(_type(builder, _references_top(builder), "type_u32")),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "frames",
                                    builder.if_else(
                                        builder.module_builder.operator_gt(
                                            builder.use("frames_requested"), builder.use("maximum_frames")
                                        ),
                                        builder.use("maximum_frames"),
                                        builder.use("frames_requested"),
                                    ),
                                ),
                                builder.foreach(
                                    builder.call(
                                        _lower_use(builder, "range_u32"),
                                        builder.call(
                                            builder.field(builder.use("frames"), "wrap"),
                                            builder.lower(_type(builder, _references_top(builder), "type_u32")),
                                        ),
                                    ),
                                    "i",
                                    builder.sequence(
                                        builder.let(
                                            "sample",
                                            builder.module_builder.operator_mul(
                                                _call_function(builder, "sin", _lower_use(builder, "global_phase")),
                                                _lower_use(builder, "global_gate"),
                                            ),
                                        ),
                                        _set(
                                            builder,
                                            target_builder.pointer_at(builder, builder.use("out"), builder.use("i")),
                                            builder.call(
                                                builder.field(builder.use("sample"), "to_float"),
                                                builder.lower(_type(builder, _references_top(builder), "type_f32")),
                                            ),
                                        ),
                                        _set(
                                            builder,
                                            _lower_use(builder, "global_phase"),
                                            builder.module_builder.operator_add(
                                                _lower_use(builder, "global_phase"),
                                                _lower_use(builder, "global_increment"),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(
                                                _lower_use(builder, "global_phase"), builder.number(TWO_PI)
                                            ),
                                            _set(
                                                builder,
                                                _lower_use(builder, "global_phase"),
                                                builder.module_builder.operator_sub(
                                                    _lower_use(builder, "global_phase"), builder.number(TWO_PI)
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("chunk", _pointer_field(builder, builder.use("spa_data"), "chunk")),
                                _set(
                                    builder, _pointer_field(builder, builder.use("chunk"), "offset"), builder.number(0)
                                ),
                                _set(
                                    builder,
                                    _pointer_field(builder, builder.use("chunk"), "size"),
                                    builder.module_builder.operator_mul(builder.use("frames"), builder.number(4)),
                                ),
                                _set(
                                    builder, _pointer_field(builder, builder.use("chunk"), "stride"), builder.number(4)
                                ),
                            ),
                        ),
                        _call_function_tuple(
                            builder,
                            "queue_audio",
                            builder.field(builder.use("streams"), "audio"),
                            builder.use("buffer"),
                        ),
                    ),
                ),
            ),
        ),
    )

    midi_event = builder.if_else(
        builder.equal(builder.use("control_type"), _lower_use(builder, "control_midi")),
        builder.sequence(
            builder.let("message_bytes", _pointer_field(builder, builder.use("control"), "body")),
            _set(
                builder,
                builder.use("status"),
                builder.module_builder.operator_and(
                    _convert(
                        builder,
                        "type_u32",
                        target_builder.pointer_at(builder, builder.use("message_bytes"), builder.number(0)),
                    ),
                    builder.number(240),
                ),
            ),
            _set(
                builder,
                builder.use("note"),
                _convert(
                    builder,
                    "type_u32",
                    target_builder.pointer_at(builder, builder.use("message_bytes"), builder.number(1)),
                ),
            ),
            _set(
                builder,
                builder.use("velocity"),
                _convert(
                    builder,
                    "type_u32",
                    target_builder.pointer_at(builder, builder.use("message_bytes"), builder.number(2)),
                ),
            ),
            _set(builder, builder.use("has_event"), builder.number(1)),
        ),
        builder.if_only(
            builder.equal(builder.use("control_type"), _lower_use(builder, "control_ump")),
            builder.sequence(
                builder.let(
                    "word",
                    target_builder.pointer_at(
                        builder, _pointer_field(builder, builder.use("control"), "words"), builder.number(0)
                    ),
                ),
                builder.if_only(
                    builder.equal(
                        builder.module_builder.operator_shr(builder.use("word"), builder.number(28)), builder.number(2)
                    ),
                    builder.sequence(
                        _set(
                            builder,
                            builder.use("status"),
                            builder.module_builder.operator_and(
                                builder.module_builder.operator_shr(builder.use("word"), builder.number(16)),
                                builder.number(240),
                            ),
                        ),
                        _set(
                            builder,
                            builder.use("note"),
                            builder.module_builder.operator_and(
                                builder.module_builder.operator_shr(builder.use("word"), builder.number(8)),
                                builder.number(127),
                            ),
                        ),
                        _set(
                            builder,
                            builder.use("velocity"),
                            builder.module_builder.operator_and(builder.use("word"), builder.number(127)),
                        ),
                        _set(builder, builder.use("has_event"), builder.number(1)),
                    ),
                ),
            ),
        ),
    )
    note_event = builder.if_only(
        builder.module_builder.operator_ne(builder.use("has_event"), builder.number(0)),
        builder.if_else(
            builder.module_builder.operator_and(
                builder.equal(builder.use("status"), builder.number(144)),
                builder.module_builder.operator_ne(builder.use("velocity"), builder.number(0)),
            ),
            builder.sequence(
                _set(
                    builder,
                    _lower_use(builder, "global_increment"),
                    builder.module_builder.operator_mul(
                        _call_function(
                            builder,
                            "exp2",
                            builder.module_builder.operator_div(
                                builder.module_builder.operator_sub(
                                    _convert(builder, "type_f64", builder.use("note")), builder.number(69)
                                ),
                                builder.number(12),
                            ),
                        ),
                        builder.number(TWO_PI * 440.0 / RATE),
                    ),
                ),
                _set(builder, _lower_use(builder, "global_note"), builder.use("note")),
                _set(builder, _lower_use(builder, "global_gate"), builder.number(AMPLITUDE)),
            ),
            builder.if_only(
                builder.module_builder.operator_or(
                    builder.equal(builder.use("status"), builder.number(128)),
                    builder.module_builder.operator_and(
                        builder.equal(builder.use("status"), builder.number(144)),
                        builder.equal(builder.use("velocity"), builder.number(0)),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("note"), _lower_use(builder, "global_note")),
                    _set(builder, _lower_use(builder, "global_gate"), builder.number(0)),
                ),
            ),
        ),
    )
    _function(
        builder,
        context,
        "on_midi",
        ["data"],
        ["type_pointer_void"],
        "type_void",
        _with_streams(
            builder,
            builder.sequence(
                builder.let(
                    "buffer", _call_function(builder, "dequeue_midi", builder.field(builder.use("streams"), "midi"))
                ),
                builder.if_only(
                    builder.module_builder.operator_ne(
                        builder.use("buffer"), _lower_use(builder, "null_pointer_buffer_midi")
                    ),
                    builder.sequence(
                        builder.let(
                            "sequence_pointer",
                            _pointer_field(builder, builder.use("buffer"), "buffer", "datas", "data"),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_ne(
                                builder.use("sequence_pointer"), _lower_use(builder, "null_pointer_payload_midi")
                            ),
                            builder.if_only(
                                builder.equal(
                                    builder.field(
                                        _pointer_field(builder, builder.use("sequence_pointer"), "pod"), "type"
                                    ),
                                    _lower_use(builder, "pod_type_sequence"),
                                ),
                                builder.sequence(
                                    builder.let(
                                        "end",
                                        target_builder.convert(
                                            builder,
                                            _lower_use(builder, "pointer_cast"),
                                            _pointer_field(builder, builder.use("sequence_pointer"), "next"),
                                            _lower_use(builder, "type_pointer_control"),
                                        ),
                                    ),
                                    builder.let(
                                        "control", _pointer_field(builder, builder.use("sequence_pointer"), "controls")
                                    ),
                                    builder.module_builder.labeled(
                                        "scan",
                                        builder.foreach(
                                            _lower_use(builder, "loop"),
                                            "_",
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_gt(
                                                        builder.module_builder.operator_add(
                                                            builder.use("control"), builder.number(1)
                                                        ),
                                                        builder.use("end"),
                                                    ),
                                                    builder.module_builder.return_label("scan"),
                                                ),
                                                builder.let("status", _convert(builder, "type_u32", builder.number(0))),
                                                builder.let("note", _convert(builder, "type_u32", builder.number(0))),
                                                builder.let(
                                                    "velocity", _convert(builder, "type_u32", builder.number(0))
                                                ),
                                                builder.let(
                                                    "has_event", _convert(builder, "type_u32", builder.number(0))
                                                ),
                                                builder.let(
                                                    "control_type",
                                                    _pointer_field(builder, builder.use("control"), "type"),
                                                ),
                                                midi_event,
                                                note_event,
                                                _set(
                                                    builder,
                                                    builder.use("control"),
                                                    _pointer_field(builder, builder.use("control"), "next"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        _call_function_tuple(
                            builder, "queue_midi", builder.field(builder.use("streams"), "midi"), builder.use("buffer")
                        ),
                    ),
                ),
            ),
        ),
    )

    _events(builder, context, "global_audio_events", "pipewire.events.audio", "on_process")
    _events(builder, context, "global_midi_events", "pipewire.events.midi", "on_midi")

    _function(
        builder,
        context,
        "main",
        [],
        [],
        "type_i32",
        builder.sequence(
            _call_function_tuple(
                builder, "pw_init", _lower_use(builder, "null_pointer"), _lower_use(builder, "null_pointer")
            ),
            # The PipeWire objects live in this block: the streams in the global from before the loop runs until it
            # ends (none again then: destroyed), then the loop at the block's end, before pw_deinit. The streams take
            # their properties by move.
            builder.sequence(
                builder.let(
                    "pipewire_main_loop",
                    _call_function(builder, "main_loop_new", _lower_use(builder, "null_pointer")),
                ),
                builder.let(
                    "pipewire_loop", _call_function(builder, "pw_main_loop_get_loop", builder.use("pipewire_main_loop"))
                ),
                *_stream_new(
                    builder,
                    "audio_stream",
                    "audio_properties",
                    "string_audio",
                    "string_playback",
                    "string_music",
                    "string_audio_name",
                    "global_audio_events",
                ),
                *_stream_new(
                    builder,
                    "midi_stream",
                    "midi_properties",
                    "string_midi",
                    "string_capture",
                    "string_dsp",
                    "string_midi_name",
                    "global_midi_events",
                ),
                _call_function_tuple(
                    builder,
                    "pw_stream_connect",
                    builder.use("audio_stream"),
                    _lower_use(builder, "direction_output"),
                    _lower_use(builder, "id_any"),
                    _lower_use(builder, "flags_autoconnect_map_buffers_realtime_process"),
                    _lower_use(builder, "parameters_audio"),
                    builder.number(1),
                ),
                _call_function_tuple(
                    builder,
                    "pw_stream_connect",
                    builder.use("midi_stream"),
                    _lower_use(builder, "direction_input"),
                    _lower_use(builder, "id_any"),
                    _lower_use(builder, "flags_autoconnect_map_buffers_realtime_process"),
                    _lower_use(builder, "parameters_midi"),
                    builder.number(1),
                ),
                # the callbacks reach the streams through the global
                _set(
                    builder,
                    _streams_cell(builder),
                    builder.call(
                        _lower_use(builder, "streams_some"),
                        builder.call(
                            _lower_use(builder, "streams_new"),
                            builder.record(
                                builder.entry(
                                    "audio",
                                    builder.call(builder.field(builder.use("audio_stream"), "move"), builder.tuple()),
                                ),
                                builder.entry(
                                    "midi",
                                    builder.call(builder.field(builder.use("midi_stream"), "move"), builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                ),
                _call_function(builder, "pw_main_loop_run", builder.use("pipewire_main_loop")),
                _set(
                    builder,
                    _streams_cell(builder),
                    builder.call(_lower_use(builder, "streams_none"), builder.tuple()),
                ),
            ),
            _call_function(builder, "pw_deinit", builder.tuple()),
            builder.return_(builder.number(0)),
        ),
    )

    top.append(
        root_mode_finish(mode, builder, _references_top(builder)("platform"), _references_top(builder)("llvm_module"))
    )
    return setup + top
