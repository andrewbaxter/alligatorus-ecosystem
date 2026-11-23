"""pipewire-1.6.atz: PipeWire externs, constants, struct types, format pods and owned handle types.

`main_loop`, `stream` and `properties` are destructor.atz types over `pv` whose destroy functions are
`pw_main_loop_destroy`, `pw_stream_destroy` and `pw_properties_free`: a binding holding one destroys it when dropped.
They are made only by their owning constructors, which yield owned values: `main_loop_new(props)`
(`pw_main_loop_new`), `properties_new(key, value, ..., null)` (`pw_properties_new`) and
`stream_new(loop, name, props, events, data)` (`pw_stream_new_simple`), which takes the owned properties by move (the
C function takes ownership of them: the constructor hands the plain pointer over inside this layer). The raw
constructors and the destroy functions are not exported: adoption happens here only. Extern parameters carry their
struct pointer types where the C API fixes them (`pw_stream_new_simple`'s events, `pw_stream_connect`'s parameter
array), so callers never cast to `ptr(void)`."""

from collections import namedtuple

from .. import target_mb as tm
from ..memory import destructor
from . import spa_pod
from ..llvm.extern import Extern, bind_types, llvm_top

LIB = "pipewire-0.3"

_EXTERNS = [
    Extern("pw_init", ["pv", "pv"], "void", False),
    Extern("pw_deinit", [], "void", False),
    Extern("pw_main_loop_new", ["pv"], "pv", False),
    Extern("pw_main_loop_get_loop", ["pv"], "pv", False),
    Extern("pw_main_loop_run", ["pv"], "i32", False),
    Extern("pw_main_loop_quit", ["pv"], "i32", False),
    Extern("pw_main_loop_destroy", ["pv"], "void", False),
    Extern(
        "pw_stream_new_simple",
        ["pv", "pu8", "pv", "p_pw_stream_events", "pv"],
        "pv",
        False,
    ),
    Extern(
        "pw_stream_connect",
        ["pv", "u32", "u32", "u32", "p_params_arr", "u32"],
        "i32",
        False,
    ),
    Extern("pw_stream_destroy", ["pv"], "void", False),
    Extern("pw_properties_new", ["pu8"], "pv", True),
    Extern("pw_properties_free", ["pv"], "void", False),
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

_Konst = namedtuple("_Konst", ["name", "value"])

_KONSTS = [
    _Konst("direction_input", 0),
    _Konst("direction_output", 1),
    _Konst("id_any", 4294967295.0),
    _Konst("flags_autoconnect_map_rt", 21),
    _Konst("pod_type_sequence", 16),
    _Konst("control_midi", 2),
    _Konst("control_ump", 4),
]

_Field = namedtuple("_Field", ["name", "ty"])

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
            _Field("destroy", "pv"),
            _Field("state_changed", "pv"),
            _Field("control_info", "pv"),
            _Field("io_changed", "pv"),
            _Field("param_changed", "pv"),
            _Field("add_buffer", "pv"),
            _Field("remove_buffer", "pv"),
            _Field("process", "pv"),
            _Field("drained", "pv"),
            _Field("command", "pv"),
            _Field("trigger_done", "pv"),
        ],
    ),
]

_TailStruct = namedtuple("_TailStruct", ["name", "fields", "views", "next", "after", "len", "align"])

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
    _Field("user_data", "pv"),
    _Field("size", "u64"),
    _Field("requested", "u64"),
    _Field("time", "u64"),
]


def _field(builder, llvm, name, ty):
    return builder.call(
        llvm("field"), builder.record(builder.entry("key", builder.string(name)), builder.entry("ty", ty))
    )


def _field_list(builder, llvm, fields):
    return builder.tuple(*fields)


def _struct_of(builder, llvm, name, fields):
    return builder.call(
        llvm("struct"),
        builder.record(builder.entry("name", name), builder.entry("fields", _field_list(builder, llvm, fields))),
    )


def _h_field(builder, llvm, name, ty):
    """A field in host code (the host function: its type may be made at the host's runtime)."""
    return builder.call(
        llvm("h_field"), builder.record(builder.entry("key", builder.string(name)), builder.entry("ty", ty))
    )


def _h_struct_of(builder, llvm, name, fields):
    return builder.call(
        llvm("h_struct"),
        builder.record(
            builder.entry("name", name), builder.entry("fields", builder.list_new(llvm("field_t"), *fields))
        ),
    )


# Pod values: ("id", SpaConst) | ("int", int) | ("id_array", [SpaConst])
_PodProp = namedtuple("_PodProp", ["key", "value"])

_PodObject = namedtuple("_PodObject", ["object_type", "object_id", "props"])

_POD_AUDIO_F32_MONO_48K = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_AUDIO)),
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_RAW)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_FORMAT, ("id", spa_pod.SPA_AUDIO_FORMAT_F32)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_RATE, ("int", 48000)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_CHANNELS, ("int", 1)),
        _PodProp(
            spa_pod.SPA_FORMAT_AUDIO_POSITION,
            ("id_array", [spa_pod.SPA_AUDIO_CHANNEL_UNKNOWN]),
        ),
    ],
)

_POD_AUDIO_F32_STEREO_44K1 = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_AUDIO)),
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_RAW)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_FORMAT, ("id", spa_pod.SPA_AUDIO_FORMAT_F32)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_RATE, ("int", 44100)),
        _PodProp(spa_pod.SPA_FORMAT_AUDIO_CHANNELS, ("int", 2)),
        _PodProp(
            spa_pod.SPA_FORMAT_AUDIO_POSITION,
            ("id_array", [spa_pod.SPA_AUDIO_CHANNEL_FL, spa_pod.SPA_AUDIO_CHANNEL_FR]),
        ),
    ],
)

_POD_MIDI_CONTROL = _PodObject(
    spa_pod.SPA_TYPE_OBJECT_FORMAT,
    spa_pod.SPA_PARAM_ENUM_FORMAT,
    [
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_TYPE, ("id", spa_pod.SPA_MEDIA_TYPE_APPLICATION)),
        _PodProp(spa_pod.SPA_FORMAT_MEDIA_SUBTYPE, ("id", spa_pod.SPA_MEDIA_SUBTYPE_CONTROL)),
    ],
)


def _spa_ref(builder, c):
    return builder.field(builder.use("spa"), c.name)


def _pod_value(builder, props, value):
    kind, data = value
    if kind == "id":
        return builder.call_method(builder.use(props), "pod_id", _spa_ref(builder, data))
    if kind == "int":
        return builder.call_method(builder.use(props), "pod_int", builder.int_of(data))
    if kind == "id_array":
        values = []
        for v in data:
            values.append(_spa_ref(builder, v))
        return builder.call_method(
            builder.use(props), "pod_id_array", builder.list_new(builder.module_builder.types_int(), *values)
        )
    raise AssertionError(kind)


def _pod_build(builder, body, name, obj):
    props = name + "_props"
    body.append(builder.let(props, builder.call_method_no_argument(builder.use("spa"), "new_pod")))
    for prop in obj.props:
        body.append(builder.call_method(builder.use(props), "prop", _spa_ref(builder, prop.key)))
        body.append(_pod_value(builder, props, prop.value))
    body.append(builder.let(name + "_pod", builder.call_method_no_argument(builder.use("spa"), "new_pod")))
    body.append(
        builder.call_method(
            builder.use(name + "_pod"),
            "pod_object",
            builder.record(
                builder.entry("ty", _spa_ref(builder, obj.object_type)),
                builder.entry("id", _spa_ref(builder, obj.object_id)),
                builder.entry("props", builder.use(props)),
            ),
        )
    )


def byte_array_type(builder, llvm, count):
    return builder.call(llvm("array"), builder.record(builder.entry("elem", llvm("u8")), builder.entry("count", count)))


_Global = namedtuple("_Global", ["name", "global_name", "init"])

_POD_GLOBALS = [
    _Global("pod_audio_f32_mono_48k", "pw.pod.audio_f32_mono_48k", "audio"),
    _Global("pod_audio_f32_stereo_44k1", "pw.pod.audio_f32_stereo_44k1", "audio_stereo_44k1"),
    _Global("pod_midi_control", "pw.pod.midi_control", "midi"),
]

_PARAMS_GLOBALS = [
    _Global("params_audio", "pw.params.audio", "pod_audio_f32_mono_48k"),
    _Global(
        "params_audio_stereo_44k1",
        "pw.params.audio_stereo_44k1",
        "pod_audio_f32_stereo_44k1",
    ),
    _Global("params_midi", "pw.params.midi", "pod_midi_control"),
]


def module(builder):
    exprs = []
    exprs.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    exprs.append(builder.let("spa", builder.import_local("spa", "spa-pod-1.6.atz")))
    exprs.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_top(builder)
    bind_types(builder, exprs, llvm)
    for s in _STRUCTS:
        fields = []
        for f in s.fields:
            fields.append(_field(builder, llvm, f.name, builder.use("t_" + f.ty)))
        exprs.append(builder.let("t_" + s.name, _struct_of(builder, llvm, builder.string(s.name), fields)))
        exprs.append(builder.let("t_p_" + s.name, builder.call(llvm("ptr"), builder.use("t_" + s.name))))
    for s in _TAIL_STRUCTS:
        fields = []
        for f in s.fields:
            fields.append(_field(builder, llvm, f.name, builder.use("t_" + f.ty)))
        views = []
        for f in s.views:
            views.append(_field(builder, llvm, f.name, builder.use("t_" + f.ty)))
        len_ = []
        for seg in s.len:
            len_.append(builder.string(seg))
        exprs.append(
            builder.let(
                "t_" + s.name,
                builder.call(
                    llvm("struct_tail"),
                    builder.record(
                        builder.entry("name", builder.string(s.name)),
                        builder.entry("fields", _field_list(builder, llvm, fields)),
                        builder.entry(
                            "tail",
                            builder.call(
                                llvm("tail"),
                                builder.record(
                                    builder.entry("views", _field_list(builder, llvm, views)),
                                    builder.entry("next", builder.string(s.next)),
                                    builder.entry("after", builder.string(s.after)),
                                    builder.entry("len", builder.tuple(*len_)),
                                    builder.entry("align", builder.number(s.align)),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    # The stream parameters: a pointer to a one-pod array of pod pointers (the globals below, and connect's argument).
    exprs.append(
        builder.let(
            "params_arr_t",
            builder.call(
                llvm("array"),
                builder.record(builder.entry("elem", builder.use("t_pv")), builder.entry("count", builder.number(1))),
            ),
        )
    )
    exprs.append(builder.let("t_p_params_arr", builder.call(llvm("ptr"), builder.use("params_arr_t"))))
    members = []
    for ex in _EXTERNS:
        exprs.append(builder.let(ex.name + "_fn_t", ex.fn_type(builder, llvm)))
        if ex.name not in _INTERNAL:
            members.append(ex.name)
            exprs.append(builder.let(ex.name + "_t", builder.module_builder.eval_value()))
    for name, _ in _OWNED:
        members.append(name)
        exprs.append(builder.let(name + "_t", builder.module_builder.eval_type()))
    for name, _ in _CONSTRUCTORS:
        members.append(name)
        exprs.append(builder.let(name + "_t", builder.module_builder.eval_value()))
    exprs.append(builder.let("konst_t", builder.module_builder.builtin("types", "uint")))
    for k in _KONSTS:
        members.append(k.name)
        exprs.append(builder.let(k.name + "_t", builder.use("konst_t")))
    _pod_build(builder, exprs, "audio", _POD_AUDIO_F32_MONO_48K)
    _pod_build(builder, exprs, "audio_stereo_44k1", _POD_AUDIO_F32_STEREO_44K1)
    _pod_build(builder, exprs, "midi", _POD_MIDI_CONTROL)
    for g in _POD_GLOBALS + _PARAMS_GLOBALS:
        members.append(g.name)
        exprs.append(builder.let(g.name + "_t", builder.module_builder.eval_value()))

    exprs.append(builder.let("d", builder.define()))
    exprs.append(builder.option_type_let())
    exprs.append(builder.let("pw_o", builder.define_object(builder.use("d"), "pipewire 1.6")))
    inner_fields = []
    for m in members:
        inner_fields.append(builder.entry(m, builder.use(m + "_t")))
    exprs.append(builder.object_implementation(builder.use("pw_o"), builder.record(*inner_fields)))
    for m in members:
        exprs.append(
            builder.method_implementation(
                builder.use("pw_o"),
                m,
                builder.tuple(),
                builder.option_type_some(builder.use(m + "_t")),
                builder.module_builder.option_none_type(),
                builder.stage(builder.field(builder.use("inner"), m)),
            )
        )
    struct_names = []
    for s in _STRUCTS:
        struct_names.append(s.name)
    for s in _TAIL_STRUCTS:
        struct_names.append(s.name)
    for name in struct_names:
        exprs.append(
            builder.method_implementation(
                builder.use("pw_o"),
                name,
                builder.tuple(),
                builder.option_type_some(builder.module_builder.eval_type()),
                builder.module_builder.option_none_type(),
                builder.stage(builder.lower_use("t_" + name)),
            )
        )

    def llvm_lowered(name):
        return builder.lower(builder.field(builder.use("llvm"), name))

    spa_data = []
    for f in _SPA_DATA_FIELDS:
        spa_data.append(_h_field(builder, llvm_lowered, f.name, builder.lower_use("t_" + f.ty)))
    spa_data.append(
        _h_field(
            builder,
            llvm_lowered,
            "data",
            builder.call(llvm_lowered("h_ptr"), builder.field(builder.use("arg"), "payload")),
        )
    )
    spa_data.append(_h_field(builder, llvm_lowered, "chunk", builder.lower_use("t_p_spa_chunk")))
    spa_buffer = [
        _h_field(builder, llvm_lowered, "n_metas", builder.lower_use("t_u32")),
        _h_field(builder, llvm_lowered, "n_datas", builder.lower_use("t_u32")),
        _h_field(builder, llvm_lowered, "metas", builder.lower_use("t_pv")),
        _h_field(builder, llvm_lowered, "datas", builder.call(llvm_lowered("h_ptr"), builder.use("spa_data"))),
    ]
    pw_buffer = [
        _h_field(builder, llvm_lowered, "buffer", builder.call(llvm_lowered("h_ptr"), builder.use("spa_buffer")))
    ]
    for f in _PW_BUFFER_FIELDS:
        pw_buffer.append(_h_field(builder, llvm_lowered, f.name, builder.lower_use("t_" + f.ty)))
    exprs.append(
        builder.method_implementation(
            builder.use("pw_o"),
            "buffer_t",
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
                        _h_struct_of(
                            builder,
                            llvm_lowered,
                            builder.concatenate(builder.string("spa_data."), builder.field(builder.use("arg"), "name")),
                            spa_data,
                        ),
                    ),
                    builder.let(
                        "spa_buffer",
                        _h_struct_of(
                            builder,
                            llvm_lowered,
                            builder.concatenate(
                                builder.string("spa_buffer."), builder.field(builder.use("arg"), "name")
                            ),
                            spa_buffer,
                        ),
                    ),
                    builder.return_(
                        _h_struct_of(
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
    exprs.append(
        builder.method_implementation(
            builder.use("pw_o"),
            "dequeue_buffer_t",
            builder.module_builder.eval_type(),
            builder.option_type_some(builder.module_builder.eval_type()),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.call(
                    llvm_lowered("h_fn"),
                    builder.record(
                        builder.entry(
                            "params", builder.list_new(builder.module_builder.eval_type(), builder.lower_use("t_pv"))
                        ),
                        builder.entry("ret", builder.call(llvm_lowered("h_ptr"), builder.use("arg"))),
                    ),
                )
            ),
        )
    )
    exprs.append(
        builder.method_implementation(
            builder.use("pw_o"),
            "queue_buffer_t",
            builder.module_builder.eval_type(),
            builder.option_type_some(builder.module_builder.eval_type()),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.call(
                    llvm_lowered("h_fn"),
                    builder.record(
                        builder.entry(
                            "params",
                            builder.list_new(
                                builder.module_builder.eval_type(),
                                builder.lower_use("t_pv"),
                                builder.call(llvm_lowered("h_ptr"), builder.use("arg")),
                            ),
                        ),
                        builder.entry("ret", builder.lower_use("t_i32")),
                    ),
                )
            ),
        )
    )

    exprs.append(builder.let("pw_builder", builder.define_function(builder.use("d"), "pipewire")))
    body = []
    for ex in _EXTERNS:
        body.append(
            builder.let(
                ex.name,
                ex.declare(
                    builder,
                    builder.lower(builder.field(builder.use("llvm"), "extern_fn")),
                    builder.lower_use(ex.name + "_fn_t"),
                    LIB,
                ),
            )
        )
    for name, destroy in _OWNED:
        body.append(
            builder.let(
                name + "_r",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "type")),
                    builder.record(
                        builder.entry("under", builder.lower_use("t_pv")),
                        builder.entry(
                            "destroy",
                            builder.stage(builder.call(builder.lower(builder.use(destroy)), builder.use("self"))),
                        ),
                    ),
                ),
            )
        )
        body.append(builder.let(name, builder.field(builder.use(name + "_r"), "type")))
        body.append(builder.let("own_" + name, builder.field(builder.use(name + "_r"), "own")))
    # `stream_new`'s raw half: the properties taken by move, their plain pointer handed to pw_stream_new_simple (which
    # owns them from then on)
    body.append(
        builder.let(
            "stream_new_raw",
            tm.function_dependency(
                builder,
                builder.lower(llvm("h_func_dep")),
                builder.string("pw_stream_new_owned"),
                ["loop", "name", "props", "events", "data"],
                tm.function_type_of(
                    builder,
                    builder.lower(builder.use("llvm")),
                    [
                        builder.lower_use("t_pv"),
                        builder.lower_use("t_pu8"),
                        builder.use("properties"),
                        builder.lower_use("t_p_pw_stream_events"),
                        builder.lower_use("t_pv"),
                    ],
                    builder.lower_use("t_pv"),
                ),
                builder.stage(
                    builder.call(
                        builder.lower(builder.use("pw_stream_new_simple")),
                        builder.tuple(
                            builder.use("loop"),
                            builder.use("name"),
                            tm.sys_forget(
                                builder,
                                builder.use("props"),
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
    for k in _KONSTS:
        body.append(
            builder.let(
                k.name,
                builder.module_builder.as_(builder.number(k.value), builder.module_builder.builtin("types", "uint")),
            )
        )
    for g in _POD_GLOBALS:
        body.append(
            builder.let(
                g.name,
                builder.call(
                    builder.lower(llvm("const_list")),
                    builder.record(
                        builder.entry("mod", builder.use("arg")),
                        builder.entry("name", builder.string(g.global_name)),
                        builder.entry("elem", builder.lower(llvm("u8"))),
                        builder.entry(
                            "values",
                            builder.call(
                                builder.lower(llvm("init_ubytes")),
                                builder.lower(builder.call_method_no_argument(builder.use(g.init + "_pod"), "bytes")),
                            ),
                        ),
                    ),
                ),
            )
        )
    for g in _PARAMS_GLOBALS:
        body.append(
            builder.let(
                g.name,
                builder.call(
                    builder.lower(llvm("const_list")),
                    builder.record(
                        builder.entry("mod", builder.use("arg")),
                        builder.entry("name", builder.string(g.global_name)),
                        builder.entry("elem", builder.lower_use("t_pv")),
                        builder.entry(
                            "values",
                            builder.call(
                                builder.lower(llvm("init_ptrs")),
                                builder.list_new(builder.module_builder.eval_value(), builder.use(g.init)),
                            ),
                        ),
                    ),
                ),
            )
        )
    ctor_fields = []
    for m in members:
        ctor_fields.append(builder.entry(m, builder.use(m)))
    body.append(
        builder.return_(
            builder.call(builder.lower(builder.field(builder.use("pw_o"), "new")), builder.record(*ctor_fields))
        )
    )
    exprs.append(
        builder.function_implementation(
            builder.use("pw_builder"),
            builder.field(builder.use("llvm"), "mod_t"),
            builder.option_type_some(builder.field(builder.use("pw_o"), "type")),
            # a definition function: the types it builds (destructor's factories) throw their compile errors to the
            # module's top level
            builder.module_builder.option_some_type(tm.errors_type(builder)),
            builder.stage(builder.module_builder.sequence(body)),
        )
    )

    exprs.append(builder.finish(builder.use("d")))
    exprs.append(builder.return_(builder.field(builder.use("pw_builder"), "func")))
    return exprs
