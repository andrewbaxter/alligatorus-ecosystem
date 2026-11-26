"""pipewire_1_6.atz: PipeWire externs, constants, struct types, format pods and owned handle types.

`main_loop`, `stream` and `properties` are destructor.atz types over `pointer_void` whose destroy functions are
`pw_main_loop_destroy`, `pw_stream_destroy` and `pw_properties_free`: a binding holding one destroys it when dropped.
They are made only by their owning constructors, which yield owned values: `main_loop_new(properties)`
(`pw_main_loop_new`), `properties_new(key, value, ..., null)` (`pw_properties_new`) and
`stream_new(loop, name, properties, events, data)` (`pw_stream_new_simple`), which takes the owned properties by move
(the C function takes ownership of them: the constructor hands the plain pointer over inside this layer). The raw
constructors and the destroy functions are not exported: adoption happens here only. Extern parameters carry their
struct pointer types where the C API fixes them (`pw_stream_new_simple`'s events, `pw_stream_connect`'s parameter
array), so callers never cast to `ptr(void)`."""

from collections import namedtuple

from .. import target_builder
from ..memory import destructor
from . import spa_pod
from ..llvm.extern import Extern, bind_types, llvm_field_accessor

LIBRARY = "pipewire-0.3"

_EXTERNS = [
    Extern("pw_init", ["pointer_void", "pointer_void"], "void", False),
    Extern("pw_deinit", [], "void", False),
    Extern("pw_main_loop_new", ["pointer_void"], "pointer_void", False),
    Extern("pw_main_loop_get_loop", ["pointer_void"], "pointer_void", False),
    Extern("pw_main_loop_run", ["pointer_void"], "i32", False),
    Extern("pw_main_loop_quit", ["pointer_void"], "i32", False),
    Extern("pw_main_loop_destroy", ["pointer_void"], "void", False),
    Extern(
        "pw_stream_new_simple",
        ["pointer_void", "pointer_u8", "pointer_void", "pointer_pw_stream_events", "pointer_void"],
        "pointer_void",
        False,
    ),
    Extern(
        "pw_stream_connect",
        ["pointer_void", "u32", "u32", "u32", "pointer_parameters_array", "u32"],
        "i32",
        False,
    ),
    Extern("pw_stream_destroy", ["pointer_void"], "void", False),
    Extern("pw_properties_new", ["pointer_u8"], "pointer_void", True),
    Extern("pw_properties_free", ["pointer_void"], "void", False),
]

# (member, destroy extern): owned pointer types made in the builder body, where the externs are constants
_OWNED = [
    ("main_loop", "pw_main_loop_destroy"),
    ("stream", "pw_stream_destroy"),
    ("properties", "pw_properties_free"),
]
# The externs only this layer calls: the raw constructors (wrapped by the owning ones) and the destroys (the owned
# types' own).
_INTERNAL = {
    "pw_main_loop_new",
    "pw_main_loop_destroy",
    "pw_stream_new_simple",
    "pw_stream_destroy",
    "pw_properties_new",
    "pw_properties_free",
}
# The owning constructors: (member, the owned type it yields).
_CONSTRUCTORS = [("main_loop_new", "main_loop"), ("properties_new", "properties"), ("stream_new", "stream")]

_Constant = namedtuple("_Constant", ["name", "value"])

_CONSTANTS = [
    _Constant("direction_input", 0),
    _Constant("direction_output", 1),
    _Constant("id_any", 4294967295.0),
    _Constant("flags_autoconnect_map_buffers_realtime_process", 21),
    _Constant("pod_type_sequence", 16),
    _Constant("control_midi", 2),
    _Constant("control_ump", 4),
]

_Field = namedtuple("_Field", ["name", "type_name"])

_Struct = namedtuple("_Struct", ["name", "fields"])

_STRUCTS = [
    _Struct(
        "spa_chunk",
        [
            _Field("offset", "u32"),
            _Field("size", "u32"),
            _Field("stride", "i32"),
            _Field("flags", "i32"),
        ],
    ),
    _Struct("spa_pod", [_Field("size", "u32"), _Field("type", "u32")]),
    _Struct(
        "pw_stream_events",
        [
            _Field("version", "u32"),
            _Field("destroy", "pointer_void"),
            _Field("state_changed", "pointer_void"),
            _Field("control_info", "pointer_void"),
            _Field("io_changed", "pointer_void"),
            _Field("param_changed", "pointer_void"),
            _Field("add_buffer", "pointer_void"),
            _Field("remove_buffer", "pointer_void"),
            _Field("process", "pointer_void"),
            _Field("drained", "pointer_void"),
            _Field("command", "pointer_void"),
            _Field("trigger_done", "pointer_void"),
        ],
    ),
]

_TailStruct = namedtuple("_TailStruct", ["name", "fields", "views", "next", "after", "length_path", "align"])

_TAIL_STRUCTS = [
    _TailStruct(
        "spa_pod_control",
        [_Field("offset", "u32"), _Field("type", "u32"), _Field("value", "spa_pod")],
        [_Field("body", "u8"), _Field("words", "u32")],
        "next",
        "value",
        ["value", "size"],
        8,
    ),
    _TailStruct(
        "spa_pod_sequence",
        [_Field("pod", "spa_pod"), _Field("unit", "u32"), _Field("pad", "u32")],
        [_Field("controls", "spa_pod_control")],
        "next",
        "pod",
        ["pod", "size"],
        8,
    ),
]

_SPA_DATA_FIELDS = [
    _Field("type", "u32"),
    _Field("flags", "u32"),
    _Field("fd", "i64"),
    _Field("mapoffset", "u32"),
    _Field("maxsize", "u32"),
]

_PW_BUFFER_FIELDS = [
    _Field("user_data", "pointer_void"),
    _Field("size", "u64"),
    _Field("requested", "u64"),
    _Field("time", "u64"),
]


def _field(builder, llvm, name, type_):
    return builder.call(
        llvm("field"), builder.record(builder.entry("key", builder.string(name)), builder.entry("type", type_))
    )


def _field_list(builder, llvm, fields):
    return builder.tuple(*fields)


def _struct_of(builder, llvm, name, fields):
    return builder.call(
        llvm("struct"),
        builder.record(builder.entry("name", name), builder.entry("fields", _field_list(builder, llvm, fields))),
    )


def _host_field(builder, llvm, name, type_):
    """A field in host code (the host function: its type may be made at the host's runtime)."""
    return builder.call(
        llvm("host_field"), builder.record(builder.entry("key", builder.string(name)), builder.entry("type", type_))
    )


def _host_struct_of(builder, llvm, name, fields):
    return builder.call(
        llvm("host_struct"),
        builder.record(
            builder.entry("name", name), builder.entry("fields", builder.list_new(llvm("field_type"), *fields))
        ),
    )


# Pod values: ("id", SpaConst) | ("int", int) | ("id_array", [SpaConst])
_PodProperty = namedtuple("_PodProperty", ["key", "value"])

_PodObject = namedtuple("_PodObject", ["object_type", "object_id", "properties"])

_POD_AUDIO_F32_MONO_48000 = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_AUDIO)),
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_RAW)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_FORMAT, ("id", spa_pod.SPA_AUDIO_FORMAT_F32)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_RATE, ("int", 48000)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_CHANNELS, ("int", 1)),
        _PodProperty(
            spa_pod.SPA_FORMAT_AUDIO_POSITION,
            ("id_array", [spa_pod.SPA_AUDIO_CHANNEL_UNKNOWN]),
        ),
    ],
)

_POD_AUDIO_F32_STEREO_44100 = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_AUDIO)),
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_RAW)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_FORMAT, ("id", spa_pod.SPA_AUDIO_FORMAT_F32)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_RATE, ("int", 44100)),
        _PodProperty(spa_pod.SPA_FORMAT_AUDIO_CHANNELS, ("int", 2)),
        _PodProperty(
            spa_pod.SPA_FORMAT_AUDIO_POSITION,
            ("id_array", [spa_pod.SPA_AUDIO_CHANNEL_FL, spa_pod.SPA_AUDIO_CHANNEL_FR]),
        ),
    ],
)

_POD_MIDI_CONTROL = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_APPLICATION)),
        _PodProperty(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_CONTROL)),
    ],
)


def _spa_ref(builder, constant):
    return builder.field(builder.use("spa"), constant.name)


def _pod_value(builder, properties, value):
    kind, data = value
    if kind == "id":
        return builder.call_method(builder.use(properties), "pod_id", _spa_ref(builder, data))
    if kind == "int":
        return builder.call_method(builder.use(properties), "pod_int", builder.int_of(data))
    if kind == "id_array":
        values = []
        for item in data:
            values.append(_spa_ref(builder, item))
        return builder.call_method(
            builder.use(properties), "pod_id_array", builder.list_new(builder.module_builder.types_int(), *values)
        )
    raise AssertionError(kind)


def _pod_build(builder, body, name, pod_object):
    properties = name + "_properties"
    body.append(builder.let(properties, builder.call_method_no_argument(builder.use("spa"), "new_pod")))
    for property_ in pod_object.properties:
        body.append(builder.call_method(builder.use(properties), "prop", _spa_ref(builder, property_.key)))
        body.append(_pod_value(builder, properties, property_.value))
    body.append(builder.let(name + "_pod", builder.call_method_no_argument(builder.use("spa"), "new_pod")))
    body.append(
        builder.call_method(
            builder.use(name + "_pod"),
            "pod_object",
            builder.record(
                builder.entry("type", _spa_ref(builder, pod_object.object_type)),
                builder.entry("id", _spa_ref(builder, pod_object.object_id)),
                builder.entry("properties", builder.use(properties)),
            ),
        )
    )


def byte_array_type(builder, llvm, count):
    return builder.call(
        llvm("array"), builder.record(builder.entry("element", llvm("u8")), builder.entry("count", count))
    )


_Global = namedtuple("_Global", ["name", "global_name", "init"])

_POD_GLOBALS = [
    _Global("pod_audio_f32_mono_48000", "pipewire.pod.audio_f32_mono_48000", "audio"),
    _Global("pod_audio_f32_stereo_44100", "pipewire.pod.audio_f32_stereo_44100", "audio_stereo_44100"),
    _Global("pod_midi_control", "pipewire.pod.midi_control", "midi"),
]

_PARAMETER_GLOBALS = [
    _Global("parameters_audio", "pipewire.parameters.audio", "pod_audio_f32_mono_48000"),
    _Global(
        "parameters_audio_stereo_44100",
        "pipewire.parameters.audio_stereo_44100",
        "pod_audio_f32_stereo_44100",
    ),
    _Global("parameters_midi", "pipewire.parameters.midi", "pod_midi_control"),
]


def module(builder):
    expressions = []
    expressions.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    expressions.append(builder.let("spa", builder.import_local("spa", "spa_pod_1_6.atz")))
    expressions.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_field_accessor(builder)
    bind_types(builder, expressions, llvm)
    for struct in _STRUCTS:
        fields = []
        for field in struct.fields:
            fields.append(_field(builder, llvm, field.name, builder.use("type_" + field.type_name)))
        expressions.append(
            builder.let("type_" + struct.name, _struct_of(builder, llvm, builder.string(struct.name), fields))
        )
        expressions.append(
            builder.let(
                "type_pointer_" + struct.name, builder.call(llvm("pointer"), builder.use("type_" + struct.name))
            )
        )
    for struct in _TAIL_STRUCTS:
        fields = []
        for field in struct.fields:
            fields.append(_field(builder, llvm, field.name, builder.use("type_" + field.type_name)))
        views = []
        for field in struct.views:
            views.append(_field(builder, llvm, field.name, builder.use("type_" + field.type_name)))
        length_path = []
        for segment in struct.length_path:
            length_path.append(builder.string(segment))
        expressions.append(
            builder.let(
                "type_" + struct.name,
                builder.call(
                    llvm("struct_tail"),
                    builder.record(
                        builder.entry("name", builder.string(struct.name)),
                        builder.entry("fields", _field_list(builder, llvm, fields)),
                        builder.entry(
                            "tail",
                            builder.call(
                                llvm("tail"),
                                builder.record(
                                    builder.entry("views", _field_list(builder, llvm, views)),
                                    builder.entry("next", builder.string(struct.next)),
                                    builder.entry("after", builder.string(struct.after)),
                                    builder.entry("len", builder.tuple(*length_path)),
                                    builder.entry("align", builder.number(struct.align)),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    # The stream parameters: a pointer to a one-pod array of pod pointers (the globals below, and connect's argument).
    expressions.append(
        builder.let(
            "parameters_array_type",
            builder.call(
                llvm("array"),
                builder.record(
                    builder.entry("element", builder.use("type_pointer_void")),
                    builder.entry("count", builder.number(1)),
                ),
            ),
        )
    )
    expressions.append(
        builder.let(
            "type_pointer_parameters_array", builder.call(llvm("pointer"), builder.use("parameters_array_type"))
        )
    )
    members = []
    for extern in _EXTERNS:
        expressions.append(builder.let(extern.name + "_function_type", extern.function_type(builder, llvm)))
        if extern.name not in _INTERNAL:
            members.append(extern.name)
            expressions.append(builder.let(extern.name + "_type", builder.module_builder.eval_value()))
    for name, _ in _OWNED:
        members.append(name)
        expressions.append(builder.let(name + "_type", builder.module_builder.eval_type()))
    for name, _ in _CONSTRUCTORS:
        members.append(name)
        expressions.append(builder.let(name + "_type", builder.module_builder.eval_value()))
    expressions.append(builder.let("constant_type", builder.module_builder.builtin("types", "uint")))
    for constant in _CONSTANTS:
        members.append(constant.name)
        expressions.append(builder.let(constant.name + "_type", builder.use("constant_type")))
    _pod_build(builder, expressions, "audio", _POD_AUDIO_F32_MONO_48000)
    _pod_build(builder, expressions, "audio_stereo_44100", _POD_AUDIO_F32_STEREO_44100)
    _pod_build(builder, expressions, "midi", _POD_MIDI_CONTROL)
    for global_ in _POD_GLOBALS + _PARAMETER_GLOBALS:
        members.append(global_.name)
        expressions.append(builder.let(global_.name + "_type", builder.module_builder.eval_value()))

    expressions.append(builder.let("definer", builder.define()))
    expressions.append(builder.option_type_let())
    expressions.append(builder.let("pipewire_object", builder.define_object(builder.use("definer"), "pipewire 1.6")))
    inner_fields = []
    for member in members:
        inner_fields.append(builder.entry(member, builder.use(member + "_type")))
    expressions.append(builder.object_implementation(builder.use("pipewire_object"), builder.record(*inner_fields)))
    for member in members:
        expressions.append(
            builder.method_implementation(
                builder.use("pipewire_object"),
                member,
                builder.tuple(),
                builder.option_type_some(builder.use(member + "_type")),
                builder.module_builder.option_none_type(),
                builder.stage(builder.field(builder.use("inner"), member)),
            )
        )
    struct_names = []
    for struct in _STRUCTS:
        struct_names.append(struct.name)
    for struct in _TAIL_STRUCTS:
        struct_names.append(struct.name)
    for name in struct_names:
        expressions.append(
            builder.method_implementation(
                builder.use("pipewire_object"),
                name,
                builder.tuple(),
                builder.option_type_some(builder.module_builder.eval_type()),
                builder.module_builder.option_none_type(),
                builder.stage(builder.lower_use("type_" + name)),
            )
        )

    def llvm_lowered(name):
        return builder.lower(builder.field(builder.use("llvm"), name))

    spa_data = []
    for field in _SPA_DATA_FIELDS:
        spa_data.append(_host_field(builder, llvm_lowered, field.name, builder.lower_use("type_" + field.type_name)))
    spa_data.append(
        _host_field(
            builder,
            llvm_lowered,
            "data",
            builder.call(llvm_lowered("host_pointer"), builder.field(builder.use("arg"), "payload")),
        )
    )
    spa_data.append(_host_field(builder, llvm_lowered, "chunk", builder.lower_use("type_pointer_spa_chunk")))
    spa_buffer = [
        _host_field(builder, llvm_lowered, "n_metas", builder.lower_use("type_u32")),
        _host_field(builder, llvm_lowered, "n_datas", builder.lower_use("type_u32")),
        _host_field(builder, llvm_lowered, "metas", builder.lower_use("type_pointer_void")),
        _host_field(
            builder, llvm_lowered, "datas", builder.call(llvm_lowered("host_pointer"), builder.use("spa_data"))
        ),
    ]
    pw_buffer = [
        _host_field(
            builder, llvm_lowered, "buffer", builder.call(llvm_lowered("host_pointer"), builder.use("spa_buffer"))
        )
    ]
    for field in _PW_BUFFER_FIELDS:
        pw_buffer.append(_host_field(builder, llvm_lowered, field.name, builder.lower_use("type_" + field.type_name)))
    expressions.append(
        builder.method_implementation(
            builder.use("pipewire_object"),
            "buffer_type",
            builder.record(
                builder.entry("name", builder.module_builder.types_string()),
                builder.entry("payload", builder.module_builder.eval_type()),
            ),
            builder.option_type_some(builder.module_builder.eval_type()),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.let(
                        "spa_data",
                        _host_struct_of(
                            builder,
                            llvm_lowered,
                            builder.concatenate(builder.string("spa_data."), builder.field(builder.use("arg"), "name")),
                            spa_data,
                        ),
                    ),
                    builder.let(
                        "spa_buffer",
                        _host_struct_of(
                            builder,
                            llvm_lowered,
                            builder.concatenate(
                                builder.string("spa_buffer."), builder.field(builder.use("arg"), "name")
                            ),
                            spa_buffer,
                        ),
                    ),
                    builder.return_(
                        _host_struct_of(
                            builder,
                            llvm_lowered,
                            builder.concatenate(
                                builder.string("pw_buffer."), builder.field(builder.use("arg"), "name")
                            ),
                            pw_buffer,
                        )
                    ),
                )
            ),
        )
    )
    expressions.append(
        builder.method_implementation(
            builder.use("pipewire_object"),
            "dequeue_buffer_type",
            builder.module_builder.eval_type(),
            builder.option_type_some(builder.module_builder.eval_type()),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.call(
                    llvm_lowered("host_function"),
                    builder.record(
                        builder.entry(
                            "parameters",
                            builder.list_new(
                                builder.module_builder.eval_type(), builder.lower_use("type_pointer_void")
                            ),
                        ),
                        builder.entry("return_type", builder.call(llvm_lowered("host_pointer"), builder.use("arg"))),
                    ),
                )
            ),
        )
    )
    expressions.append(
        builder.method_implementation(
            builder.use("pipewire_object"),
            "queue_buffer_type",
            builder.module_builder.eval_type(),
            builder.option_type_some(builder.module_builder.eval_type()),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.call(
                    llvm_lowered("host_function"),
                    builder.record(
                        builder.entry(
                            "parameters",
                            builder.list_new(
                                builder.module_builder.eval_type(),
                                builder.lower_use("type_pointer_void"),
                                builder.call(llvm_lowered("host_pointer"), builder.use("arg")),
                            ),
                        ),
                        builder.entry("return_type", builder.lower_use("type_i32")),
                    ),
                )
            ),
        )
    )

    expressions.append(builder.let("pipewire_definition", builder.define_function(builder.use("definer"), "pipewire")))
    body = []
    for extern in _EXTERNS:
        body.append(
            builder.let(
                extern.name,
                extern.declare(
                    builder,
                    builder.lower(builder.field(builder.use("llvm"), "extern_function")),
                    builder.lower_use(extern.name + "_function_type"),
                    LIBRARY,
                ),
            )
        )
    for name, destroy in _OWNED:
        body.append(
            builder.let(
                name + "_destructor",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "type")),
                    builder.record(
                        builder.entry("under", builder.lower_use("type_pointer_void")),
                        builder.entry(
                            "destroy",
                            builder.stage(builder.call(builder.lower(builder.use(destroy)), builder.use("self"))),
                        ),
                    ),
                ),
            )
        )
        body.append(builder.let(name, builder.field(builder.use(name + "_destructor"), "type")))
        body.append(builder.let("own_" + name, builder.field(builder.use(name + "_destructor"), "own")))
    # `stream_new`'s raw half: the properties taken by move, their plain pointer handed to pw_stream_new_simple (which
    # owns them from then on)
    body.append(
        builder.let(
            "stream_new_raw",
            target_builder.function_dependency(
                builder,
                builder.lower(llvm("host_function_dependency")),
                builder.string("pipewire_stream_new_owned"),
                ["loop", "name", "owned_properties", "events", "data"],
                target_builder.function_type_of(
                    builder,
                    builder.lower(builder.use("llvm")),
                    [
                        builder.lower_use("type_pointer_void"),
                        builder.lower_use("type_pointer_u8"),
                        builder.use("properties"),
                        builder.lower_use("type_pointer_pw_stream_events"),
                        builder.lower_use("type_pointer_void"),
                    ],
                    builder.lower_use("type_pointer_void"),
                ),
                builder.stage(
                    builder.call(
                        builder.lower(builder.use("pw_stream_new_simple")),
                        builder.tuple(
                            builder.use("loop"),
                            builder.use("name"),
                            target_builder.sys_forget(
                                builder,
                                builder.use("owned_properties"),
                                builder.lower(builder.lower(builder.field(builder.use("destructor"), "forget_key"))),
                            ),
                            builder.use("events"),
                            builder.use("data"),
                        ),
                    )
                ),
            ),
        )
    )
    for name, raw in [
        ("main_loop_new", "pw_main_loop_new"),
        ("properties_new", "pw_properties_new"),
        ("stream_new", "stream_new_raw"),
    ]:
        owned = dict(_CONSTRUCTORS)[name]
        body.append(
            builder.let(
                name,
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owning_of")),
                    builder.record(
                        builder.entry("own", builder.use("own_" + owned)), builder.entry("new", builder.use(raw))
                    ),
                ),
            )
        )
    for constant in _CONSTANTS:
        body.append(
            builder.let(
                constant.name,
                builder.module_builder.as_(
                    builder.number(constant.value), builder.module_builder.builtin("types", "uint")
                ),
            )
        )
    for global_ in _POD_GLOBALS:
        body.append(
            builder.let(
                global_.name,
                builder.call(
                    builder.lower(llvm("const_list")),
                    builder.record(
                        builder.entry("module", builder.use("arg")),
                        builder.entry("name", builder.string(global_.global_name)),
                        builder.entry("element", builder.lower(llvm("u8"))),
                        builder.entry(
                            "values",
                            builder.call(
                                builder.lower(llvm("initializer_unsigned_bytes")),
                                builder.lower(
                                    builder.call_method_no_argument(builder.use(global_.init + "_pod"), "bytes")
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    for global_ in _PARAMETER_GLOBALS:
        body.append(
            builder.let(
                global_.name,
                builder.call(
                    builder.lower(llvm("const_list")),
                    builder.record(
                        builder.entry("module", builder.use("arg")),
                        builder.entry("name", builder.string(global_.global_name)),
                        builder.entry("element", builder.lower_use("type_pointer_void")),
                        builder.entry(
                            "values",
                            builder.call(
                                builder.lower(llvm("initializer_pointers")),
                                builder.list_new(builder.module_builder.eval_value(), builder.use(global_.init)),
                            ),
                        ),
                    ),
                ),
            )
        )
    constructor_fields = []
    for member in members:
        constructor_fields.append(builder.entry(member, builder.use(member)))
    body.append(
        builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use("pipewire_object"), "new")), builder.record(*constructor_fields)
            )
        )
    )
    expressions.append(
        builder.function_implementation(
            builder.use("pipewire_definition"),
            builder.field(builder.use("llvm"), "module_type"),
            builder.option_type_some(builder.field(builder.use("pipewire_object"), "type")),
            # a definition function: the types it builds (destructor's factories) throw their compile errors to the
            # module's top level
            builder.module_builder.option_some_type(target_builder.errors_type(builder)),
            builder.stage(builder.module_builder.sequence(body)),
        )
    )

    expressions.append(builder.finish(builder.use("definer")))
    expressions.append(builder.return_(builder.field(builder.use("pipewire_definition"), "func")))
    return expressions
