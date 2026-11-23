"""spa-pod-1.6.atz: SPA pod builder and the SPA constants it uses."""

from collections import namedtuple

SpaConst = namedtuple("SpaConst", ["name", "value"])

SPA_TYPE_ID = SpaConst("type_id", 3)
SPA_TYPE_INT = SpaConst("type_int", 4)
SPA_TYPE_ARRAY = SpaConst("type_array", 13)
SPA_TYPE_OBJECT = SpaConst("type_object", 15)
SPA_TYPE_OBJECT_FORMAT = SpaConst("type_object_format", 0x40003)
SPA_PARAM_ENUM_FORMAT = SpaConst("param_enum_format", 3)
SPA_FORMAT_MEDIA_TYPE = SpaConst("format_media_type", 1)
SPA_FORMAT_MEDIA_SUBTYPE = SpaConst("format_media_subtype", 2)
SPA_FORMAT_AUDIO_FORMAT = SpaConst("format_audio_format", 0x10001)
SPA_FORMAT_AUDIO_RATE = SpaConst("format_audio_rate", 0x10003)
SPA_FORMAT_AUDIO_CHANNELS = SpaConst("format_audio_channels", 0x10004)
SPA_FORMAT_AUDIO_POSITION = SpaConst("format_audio_position", 0x10005)
SPA_MEDIA_TYPE_AUDIO = SpaConst("media_type_audio", 1)
SPA_MEDIA_TYPE_APPLICATION = SpaConst("media_type_application", 6)
SPA_MEDIA_SUBTYPE_RAW = SpaConst("media_subtype_raw", 1)
SPA_MEDIA_SUBTYPE_CONTROL = SpaConst("media_subtype_control", 0x60001)
SPA_AUDIO_FORMAT_F32 = SpaConst("audio_format_f32", 0x11B)
SPA_AUDIO_CHANNEL_UNKNOWN = SpaConst("audio_channel_unknown", 0)
SPA_AUDIO_CHANNEL_FL = SpaConst("audio_channel_fl", 3)
SPA_AUDIO_CHANNEL_FR = SpaConst("audio_channel_fr", 4)

_SPA_CONSTS = [
    SPA_TYPE_ID,
    SPA_TYPE_INT,
    SPA_TYPE_ARRAY,
    SPA_TYPE_OBJECT,
    SPA_TYPE_OBJECT_FORMAT,
    SPA_PARAM_ENUM_FORMAT,
    SPA_FORMAT_MEDIA_TYPE,
    SPA_FORMAT_MEDIA_SUBTYPE,
    SPA_FORMAT_AUDIO_FORMAT,
    SPA_FORMAT_AUDIO_RATE,
    SPA_FORMAT_AUDIO_CHANNELS,
    SPA_FORMAT_AUDIO_POSITION,
    SPA_MEDIA_TYPE_AUDIO,
    SPA_MEDIA_TYPE_APPLICATION,
    SPA_MEDIA_SUBTYPE_RAW,
    SPA_MEDIA_SUBTYPE_CONTROL,
    SPA_AUDIO_FORMAT_F32,
    SPA_AUDIO_CHANNEL_UNKNOWN,
    SPA_AUDIO_CHANNEL_FL,
    SPA_AUDIO_CHANNEL_FR,
]


def _spa(builder, c):
    return builder.lower(builder.use(c.name))


def _pod_new(builder):
    return builder.call(
        builder.lower(builder.field(builder.use("pod_b"), "new")),
        builder.record(builder.entry("bytes", builder.list_new(builder.module_builder.builtin("types", "ubyte")))),
    )


def _pod_bytes(builder):
    return builder.field(builder.use("inner"), "bytes")


def _self(builder, method, arg):
    return builder.call_method(builder.use("outer"), method, arg)


def _byte_of(builder, v, shift):
    return builder.call_method(
        builder.module_builder.operator_and(
            v if shift == 0 else builder.module_builder.operator_ushr(v, builder.number(shift)), builder.number(255)
        ),
        "wrap",
        builder.module_builder.builtin("types", "ubyte"),
    )


def _pod_method(builder, out, name, arg, ret, body):
    out.append(
        builder.method_implementation(
            builder.use("pod_b"), name, arg, ret, builder.module_builder.option_none_type(), builder.stage(body)
        )
    )


def module(builder):
    exprs = []
    exprs.append(builder.let("d", builder.define()))
    exprs.append(builder.option_type_let())
    pod_t = builder.field(builder.use("pod_b"), "type")
    int_t = builder.module_builder.types_int()
    byte_t = builder.module_builder.builtin("types", "ubyte")
    for c in _SPA_CONSTS:
        exprs.append(builder.let(c.name, builder.module_builder.number(c.value)))
    exprs.append(builder.let("pod_b", builder.define_object(builder.use("d"), "spa pod builder")))
    exprs.append(
        builder.object_implementation(
            builder.use("pod_b"), builder.record(builder.entry("bytes", builder.list_type(byte_t)))
        )
    )
    _pod_method(
        builder,
        exprs,
        "bytes",
        builder.tuple(),
        builder.option_type_some(builder.list_type(byte_t)),
        _pod_bytes(builder),
    )
    _pod_method(
        builder,
        exprs,
        "len",
        builder.tuple(),
        builder.option_type_some(int_t),
        builder.sequence(
            builder.let("n", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(_pod_bytes(builder), "_", builder.increment(builder.field(builder.use("n"), "v"))),
            builder.return_(builder.field(builder.use("n"), "v")),
        ),
    )
    _pod_method(
        builder,
        exprs,
        "u32",
        int_t,
        builder.option_type_none(),
        builder.sequence(
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 0)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 8)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 16)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 24)),
        ),
    )
    pad_steps = []
    for _ in range(7):
        pad_steps.append(
            builder.if_only(
                builder.module_builder.operator_ne(
                    builder.module_builder.operator_mod(_self(builder, "len", builder.tuple()), builder.int_of(8)),
                    builder.int_of(0),
                ),
                builder.push(_pod_bytes(builder), builder.number(0)),
            )
        )
    _pod_method(builder, exprs, "pad", builder.tuple(), builder.option_type_none(), builder.sequence(*pad_steps))
    _pod_method(
        builder,
        exprs,
        "append",
        pod_t,
        builder.option_type_none(),
        builder.foreach(
            builder.call_method(builder.use("arg"), "bytes", builder.tuple()),
            "b",
            builder.push(_pod_bytes(builder), builder.use("b")),
        ),
    )
    _pod_method(
        builder,
        exprs,
        "pod",
        builder.record(builder.entry("ty", int_t), builder.entry("body", pod_t)),
        builder.option_type_none(),
        builder.sequence(
            _self(
                builder, "u32", builder.call_method(builder.field(builder.use("arg"), "body"), "len", builder.tuple())
            ),
            _self(builder, "u32", builder.field(builder.use("arg"), "ty")),
            _self(builder, "append", builder.field(builder.use("arg"), "body")),
            _self(builder, "pad", builder.tuple()),
        ),
    )
    for scalar in ["pod_id", "pod_int"]:
        _pod_method(
            builder,
            exprs,
            scalar,
            int_t,
            builder.option_type_none(),
            builder.sequence(
                builder.let("b", _pod_new(builder)),
                builder.call_method(builder.use("b"), "u32", builder.use("arg")),
                _self(
                    builder,
                    "pod",
                    builder.record(
                        builder.entry(
                            "ty",
                            _spa(builder, SPA_TYPE_ID if scalar == "pod_id" else SPA_TYPE_INT),
                        ),
                        builder.entry("body", builder.use("b")),
                    ),
                ),
            ),
        )
    _pod_method(
        builder,
        exprs,
        "pod_id_array",
        builder.list_type(int_t),
        builder.option_type_none(),
        builder.sequence(
            builder.let("b", _pod_new(builder)),
            builder.call_method(builder.use("b"), "u32", builder.number(4)),
            builder.call_method(builder.use("b"), "u32", _spa(builder, SPA_TYPE_ID)),
            builder.foreach(builder.use("arg"), "v", builder.call_method(builder.use("b"), "u32", builder.use("v"))),
            _self(
                builder,
                "pod",
                builder.record(
                    builder.entry("ty", _spa(builder, SPA_TYPE_ARRAY)), builder.entry("body", builder.use("b"))
                ),
            ),
        ),
    )
    _pod_method(
        builder,
        exprs,
        "prop",
        int_t,
        builder.option_type_none(),
        builder.sequence(_self(builder, "u32", builder.use("arg")), _self(builder, "u32", builder.number(0))),
    )
    _pod_method(
        builder,
        exprs,
        "pod_object",
        builder.record(builder.entry("ty", int_t), builder.entry("id", int_t), builder.entry("props", pod_t)),
        builder.option_type_none(),
        builder.sequence(
            builder.let("b", _pod_new(builder)),
            builder.call_method(builder.use("b"), "u32", builder.field(builder.use("arg"), "ty")),
            builder.call_method(builder.use("b"), "u32", builder.field(builder.use("arg"), "id")),
            builder.call_method(builder.use("b"), "append", builder.field(builder.use("arg"), "props")),
            _self(
                builder,
                "pod",
                builder.record(
                    builder.entry("ty", _spa(builder, SPA_TYPE_OBJECT)), builder.entry("body", builder.use("b"))
                ),
            ),
        ),
    )
    exprs.append(builder.let("new_pod_b", builder.define_function(builder.use("d"), "new_pod")))
    exprs.append(
        builder.function_implementation(
            builder.use("new_pod_b"),
            builder.tuple(),
            builder.option_type_some(pod_t),
            builder.module_builder.option_none_type(),
            builder.stage(_pod_new(builder)),
        )
    )
    exprs.append(builder.finish(builder.use("d")))
    exports = []
    exports.append(builder.entry("new_pod", builder.field(builder.use("new_pod_b"), "func")))
    exports.append(builder.entry("pod_t", pod_t))
    for c in _SPA_CONSTS:
        exports.append(builder.entry(c.name, builder.use(c.name)))
    exprs.append(builder.return_(builder.record(*exports)))
    return exprs
