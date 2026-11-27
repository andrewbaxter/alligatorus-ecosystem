"""spa_pod_1_6.atz: SPA pod builder and the SPA constants it uses."""

from collections import namedtuple

SpaConstant = namedtuple("SpaConstant", ["name", "value"])

SPA_TYPE_ID = SpaConstant("type_id", 3)
SPA_TYPE_INT = SpaConstant("type_int", 4)
SPA_TYPE_ARRAY = SpaConstant("type_array", 13)
SPA_TYPE_OBJECT = SpaConstant("type_object", 15)
SPA_TYPE_OBJECT_FORMAT = SpaConstant("type_object_format", 0x40003)
SPA_PARAM_ENUM_FORMAT = SpaConstant("param_enum_format", 3)
SPA_FORMAT_MEDIA_TYPE = SpaConstant("format_media_type", 1)
SPA_FORMAT_MEDIA_SUBTYPE = SpaConstant("format_media_subtype", 2)
SPA_FORMAT_AUDIO_FORMAT = SpaConstant("format_audio_format", 0x10001)
SPA_FORMAT_AUDIO_RATE = SpaConstant("format_audio_rate", 0x10003)
SPA_FORMAT_AUDIO_CHANNELS = SpaConstant("format_audio_channels", 0x10004)
SPA_FORMAT_AUDIO_POSITION = SpaConstant("format_audio_position", 0x10005)
SPA_MEDIA_TYPE_AUDIO = SpaConstant("media_type_audio", 1)
SPA_MEDIA_TYPE_APPLICATION = SpaConstant("media_type_application", 6)
SPA_MEDIA_SUBTYPE_RAW = SpaConstant("media_subtype_raw", 1)
SPA_MEDIA_SUBTYPE_CONTROL = SpaConstant("media_subtype_control", 0x60001)
SPA_AUDIO_FORMAT_F32 = SpaConstant("audio_format_f32", 0x11B)
SPA_AUDIO_CHANNEL_UNKNOWN = SpaConstant("audio_channel_unknown", 0)
SPA_AUDIO_CHANNEL_FL = SpaConstant("audio_channel_fl", 3)
SPA_AUDIO_CHANNEL_FR = SpaConstant("audio_channel_fr", 4)

_SPA_CONSTANTS = [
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


def _spa(builder, constant):
    return builder.lower(builder.use(constant.name))


def _pod_new(builder):
    """A new empty pod (`pod_builder.new`), the body of `new_pod`."""
    return builder.call(
        builder.lower(builder.field(builder.use("pod_builder"), "new")),
        builder.record(builder.entry("bytes", builder.list_new(builder.module_builder.builtin("types", "ubyte")))),
    )


def _pod_bytes(builder):
    return builder.field(builder.use("inner"), "bytes")


def _self(builder, method, argument):
    return builder.call_method(builder.use("outer"), method, argument)


def _byte_of(builder, value, shift):
    return builder.call_method(
        builder.module_builder.operator_and(
            value if shift == 0 else builder.module_builder.operator_ushr(value, builder.number(shift)),
            builder.number(255),
        ),
        "wrap",
        builder.module_builder.builtin("types", "ubyte"),
    )


def _pod_method(builder, out, name, argument, return_type, body):
    out.append(
        builder.method_implementation(
            builder.use("pod_builder"),
            name,
            argument,
            return_type,
            builder.module_builder.option_none_type(),
            builder.stage(body),
        )
    )


def module(builder):
    expressions = []
    expressions.append(builder.let("definer", builder.define()))
    expressions.append(builder.option_type_let())
    pod_type = builder.field(builder.use("pod_builder"), "type")
    int_type = builder.module_builder.types_int()
    byte_type = builder.module_builder.builtin("types", "ubyte")
    for constant in _SPA_CONSTANTS:
        expressions.append(builder.let(constant.name, builder.module_builder.number(constant.value)))
    expressions.append(builder.let("pod_builder", builder.define_object(builder.use("definer"), "spa pod builder")))
    expressions.append(
        builder.object_implementation(
            builder.use("pod_builder"), builder.record(builder.entry("bytes", builder.list_type(byte_type)))
        )
    )
    expressions.append(builder.let("new_pod_definition", builder.define_function(builder.use("definer"), "new_pod")))
    expressions.append(
        builder.function_implementation(
            builder.use("new_pod_definition"),
            builder.tuple(),
            builder.option_type_some(pod_type),
            builder.module_builder.option_none_type(),
            builder.stage(_pod_new(builder)),
        )
    )
    expressions.append(builder.let("new_pod", builder.field(builder.use("new_pod_definition"), "func")))
    _pod_method(
        builder,
        expressions,
        "bytes",
        builder.tuple(),
        builder.option_type_some(builder.list_type(byte_type)),
        _pod_bytes(builder),
    )
    _pod_method(
        builder,
        expressions,
        "length",
        builder.tuple(),
        builder.option_type_some(int_type),
        builder.sequence(
            builder.let("count", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(_pod_bytes(builder), "_", builder.increment(builder.field(builder.use("count"), "value"))),
            builder.return_(builder.field(builder.use("count"), "value")),
        ),
    )
    _pod_method(
        builder,
        expressions,
        "u32",
        int_type,
        builder.option_type_none(),
        builder.sequence(
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 0)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 8)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 16)),
            builder.push(_pod_bytes(builder), _byte_of(builder, builder.use("arg"), 24)),
        ),
    )
    # pad: zero bytes up to the next multiple of 8
    _pod_method(
        builder,
        expressions,
        "pad",
        builder.tuple(),
        builder.option_type_none(),
        builder.module_builder.labeled(
            "pad",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.equal(
                            builder.module_builder.operator_mod(
                                _self(builder, "length", builder.tuple()), builder.int_of(8)
                            ),
                            builder.int_of(0),
                        ),
                        builder.module_builder.return_label("pad"),
                    ),
                    builder.push(_pod_bytes(builder), builder.number(0)),
                )
            ),
        ),
    )
    _pod_method(
        builder,
        expressions,
        "append",
        pod_type,
        builder.option_type_none(),
        builder.foreach(
            builder.call_method(builder.use("arg"), "bytes", builder.tuple()),
            "byte",
            builder.push(_pod_bytes(builder), builder.use("byte")),
        ),
    )
    _pod_method(
        builder,
        expressions,
        "pod",
        builder.record(builder.entry("type", int_type), builder.entry("body", pod_type)),
        builder.option_type_none(),
        builder.sequence(
            _self(
                builder,
                "u32",
                builder.call_method(builder.field(builder.use("arg"), "body"), "length", builder.tuple()),
            ),
            _self(builder, "u32", builder.field(builder.use("arg"), "type")),
            _self(builder, "append", builder.field(builder.use("arg"), "body")),
            _self(builder, "pad", builder.tuple()),
        ),
    )
    for scalar in ["pod_id", "pod_int"]:
        _pod_method(
            builder,
            expressions,
            scalar,
            int_type,
            builder.option_type_none(),
            builder.sequence(
                builder.let("body_pod", builder.call(builder.lower(builder.use("new_pod")), builder.tuple())),
                builder.call_method(builder.use("body_pod"), "u32", builder.use("arg")),
                _self(
                    builder,
                    "pod",
                    builder.record(
                        builder.entry(
                            "type",
                            _spa(builder, SPA_TYPE_ID if scalar == "pod_id" else SPA_TYPE_INT),
                        ),
                        builder.entry("body", builder.use("body_pod")),
                    ),
                ),
            ),
        )
    _pod_method(
        builder,
        expressions,
        "pod_id_array",
        builder.list_type(int_type),
        builder.option_type_none(),
        builder.sequence(
            builder.let("body_pod", builder.call(builder.lower(builder.use("new_pod")), builder.tuple())),
            builder.call_method(builder.use("body_pod"), "u32", builder.number(4)),
            builder.call_method(builder.use("body_pod"), "u32", _spa(builder, SPA_TYPE_ID)),
            builder.foreach(
                builder.use("arg"),
                "identifier",
                builder.call_method(builder.use("body_pod"), "u32", builder.use("identifier")),
            ),
            _self(
                builder,
                "pod",
                builder.record(
                    builder.entry("type", _spa(builder, SPA_TYPE_ARRAY)), builder.entry("body", builder.use("body_pod"))
                ),
            ),
        ),
    )
    _pod_method(
        builder,
        expressions,
        "prop",
        int_type,
        builder.option_type_none(),
        builder.sequence(_self(builder, "u32", builder.use("arg")), _self(builder, "u32", builder.number(0))),
    )
    _pod_method(
        builder,
        expressions,
        "pod_object",
        builder.record(
            builder.entry("type", int_type), builder.entry("id", int_type), builder.entry("properties", pod_type)
        ),
        builder.option_type_none(),
        builder.sequence(
            builder.let("body_pod", builder.call(builder.lower(builder.use("new_pod")), builder.tuple())),
            builder.call_method(builder.use("body_pod"), "u32", builder.field(builder.use("arg"), "type")),
            builder.call_method(builder.use("body_pod"), "u32", builder.field(builder.use("arg"), "id")),
            builder.call_method(builder.use("body_pod"), "append", builder.field(builder.use("arg"), "properties")),
            _self(
                builder,
                "pod",
                builder.record(
                    builder.entry("type", _spa(builder, SPA_TYPE_OBJECT)),
                    builder.entry("body", builder.use("body_pod")),
                ),
            ),
        ),
    )
    expressions.append(builder.finish(builder.use("definer")))
    exports = []
    exports.append(builder.entry("new_pod", builder.use("new_pod")))
    exports.append(builder.entry("pod_type", pod_type))
    for constant in _SPA_CONSTANTS:
        exports.append(builder.entry(constant.name, builder.use(constant.name)))
    expressions.append(builder.return_(builder.record(*exports)))
    return expressions
