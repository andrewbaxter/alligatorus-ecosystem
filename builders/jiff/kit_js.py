"""jiff_js.atz: the jiff port on the js target. Every int is a `bigint`, js's exact integer (its `/` truncates, as
Rust's does; `wrap` between ints is the identity); the bool is js's. A struct is a `js.record` (declared, then given
its fields; a record literal converts to it), a union a `js.tagged` with a `js.variant` constructor per variant (one
without a payload takes `undefined`).

Exports, by the spec's names (spec.py): every function (a function dependency, declared then
implemented, taking its parameters as a tuple, one as itself; a fallible one returns its result union), every
struct's type, every enum (`{type, <variant>...}`, payload-less variants), `error` and the result unions `result_<ty>`
(`{type, <variant>...}`), and `text_from_string`, `text_to_string` (a `text` from and to a js string: the result
union `result_text`, the error `text_invalid_utf8` when the bytes are not UTF-8).

Text (spec.KIT_TYPES): a `text` is a `Uint8Array` of UTF-8 bytes (js.atz's `uint8array`; binary data, `bytes`, is a
`Uint8Array` too, taken as itself by the exported functions) and a `sink` the object `JiffSink`, a growable byte buffer
(`items`, a `Uint8Array` doubling when full, and `count`, the bytes used). The exported form of a function taking a
`text` takes a js string instead (a `TextEncoder` encodes); that of a printer has no sink parameter and returns the
string it printed (a `TextDecoder` decodes: a printer writes UTF-8 only). A `text` result, and a `text` inside a struct,
stays a `Uint8Array`: `text_to_string` decodes it with a fatal `TextDecoder`, its `TypeError` on bytes that are not
UTF-8 caught as the error. The kit's sink functions are not exported.

The bundled time zone database (tzdb.py, spec.KIT_TYPES `tzdb`) is the record `Jiff_tzdb` of the kit's constant data
(`js.data_dependency`s: module constants, once per app): `names` and `data`, `Uint8Array`s of the names' bytes and the
TZif data's, and `index`, an `Int32Array` of four per name (jiff_tzdb.atz's flat lists: tzdb_module.flat_lets);
`tzdb_bundled()` makes the record over them and a name or a zone's data is a `subarray` view, never a copy."""

from ..source_builder import entry
from . import kit, now_js, spec, tzdb_module

FILE = "jiff_js.atz"

# the kit's name (spec.KITS)
KIT = "js"

# A bigint is unbounded: it is the i128 too (spec.REPRESENTATIONS).
REPRESENTATION = "native"


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def primitive_name(primitive):
    """js's type of an abstract prim: its bool, `number` for the float, `bigint` for every int."""
    return {"bool": "bool", "f64": "number"}.get(primitive, "bigint")


SINK_CAPACITY = 16


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, builder, function):
        self.builder = builder
        self.body_function = function

    def _lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def primitive(self, primitive):
        if spec.is_kit_type(primitive):
            return self._lower_use("type_" + primitive)
        return self.builder.lower(_js(self.builder, primitive_name(primitive)))

    def struct(self, name):
        return self._lower_use("struct_" + name)

    def ref_type(self, type_):
        """A borrow is the value (spec.ref_: memory is managed)."""
        return kit.type_of(self, type_)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def union(self, name):
        return self._lower_use("union_" + name)

    def enum_type(self, name):
        return self._lower_use("union_type_enum_" + name)

    def option(self, type_):
        return self._lower_use("union_option_" + type_)

    def option_type(self, type_):
        return self._lower_use("union_type_option_" + type_)

    def function(self, name):
        return self._lower_use("function_" + name)

    def parameter(self, name):
        return self.builder.use(name)

    def text_constant(self, value):
        """The text of the string `value` (`text_from_string`: a `TextEncoder`'s encoding)."""
        return self.builder.call(
            self._lower_use("text_from_string"),
            self.builder.module_builder.as_(
                self.builder.string(value), self.builder.lower(_js(self.builder, "string"))
            ),
        )

    def core(self, area):
        return self._lower_use("jiff_" + area)


class TopBody:
    def __init__(self, builder):
        self.builder = builder

    def primitive(self, primitive):
        if spec.is_kit_type(primitive):
            return self.builder.use("type_" + primitive)
        return _js(self.builder, primitive_name(primitive))

    def struct(self, name):
        return self.builder.use("struct_" + name)

    def ref_type(self, type_):
        return kit.type_of(self, type_)

    def shared_type(self, name):
        return self.struct(name)

    def enum_type(self, name):
        return self.builder.use("union_type_enum_" + name)

    def option_type(self, type_):
        return self.builder.use("union_type_option_" + type_)


def _function_type(builder, parameters, return_type):
    """js's function type (kit.function_type of js_es2020.atz's)."""
    return kit.function_type(builder, "js", parameters, return_type)


def _union(builder, statements, top, name, variants):
    """The js.tagged union `name`: `union_type_<name>` its type, `union_<name>` its op value."""
    payloads = []
    for variant, payload in variants:
        if payload is None:
            type_ = _js(builder, "undefined")
        elif payload == "error":
            type_ = builder.use("union_type_error")
        elif payload == kit.STRING:
            type_ = _js(builder, "string")
        else:
            type_ = kit.type_of(top, payload)
        payloads.append(entry(variant, type_))
    statements.append(
        builder.let("union_type_" + name, builder.call(_js(builder, "tagged"), builder.record(*payloads)))
    )
    constructors = [
        entry(
            variant,
            builder.call(
                _js(builder, "variant"),
                builder.record(entry("type", builder.use("union_type_" + name)), entry("key", builder.string(variant))),
            ),
        )
        for variant, _ in variants
    ]
    statements.append(
        builder.let("union_" + name, builder.record(entry("type", builder.use("union_type_" + name)), *constructors))
    )


def _object(builder, statements, bind, name, fields, methods):
    """The declared js object type `bind` named `name`: `fields` and `methods` ({name: type expression})."""
    statements.append(
        builder.let(bind, builder.call(_js(builder, "object"), builder.record(entry("name", builder.string(name)))))
    )
    members = [
        entry("object", builder.use(bind)),
        entry("fields", builder.record(*fields)),
        entry("methods", builder.record(*methods)),
    ]
    statements.append(builder.call(_js(builder, "members"), builder.record(*members)))


def _text_declarations(builder, statements):
    """The text types (`type_text`, `type_sink`), `TextEncoder` and `TextDecoder` (`type_encoder`, `encoder_new`,
    `type_decoder`, `decoder_new`) and the `Uint8Array` constructor `uint8array_new`."""
    statements.append(builder.let("type_text", builder.field(_js(builder, "uint8array"), "type")))
    statements.append(builder.let("uint8array_new", builder.field(_js(builder, "uint8array"), "new")))
    # binary data (spec.KIT_TYPES `bytes`) is a `Uint8Array` too
    statements.append(builder.let("type_bytes", builder.field(_js(builder, "uint8array"), "type")))
    # the owned buffers (spec.BUFFER_TYPES) are the texts and bytes themselves: memory is managed
    statements.append(builder.let("type_text_buffer", builder.use("type_text")))
    statements.append(builder.let("type_bytes_buffer", builder.use("type_bytes")))
    _object(
        builder,
        statements,
        "type_encoder",
        "TextEncoder",
        [],
        [entry("encode", _function_type(builder, [_js(builder, "string")], builder.use("type_text")))],
    )
    _object(
        builder,
        statements,
        "type_decoder",
        "TextDecoder",
        [],
        [entry("decode", _function_type(builder, [builder.use("type_text")], _js(builder, "string")))],
    )
    for bind, name, type_ in [
        ("encoder_new", "TextEncoder", "type_encoder"),
        ("decoder_new", "TextDecoder", "type_decoder"),
    ]:
        constructor = builder.call(
            _js(builder, "constructor"),
            builder.record(entry("parameters", builder.tuple()), entry("return_type", builder.use(type_))),
        )
        statements.append(
            builder.let(
                bind,
                builder.call(
                    _js(builder, "global_function"),
                    builder.record(entry("name", builder.string(name)), entry("type", constructor)),
                ),
            )
        )
    _object(
        builder,
        statements,
        "type_sink",
        "JiffSink",
        [entry("items", builder.use("type_text")), entry("count", _js(builder, "number"))],
        [],
    )


def _tzdb_declarations(builder, statements):
    """The record type `type_tzdb` (`Jiff_tzdb`) of the bundled time zone database."""
    statements.append(
        builder.let(
            "type_tzdb",
            builder.call(_js(builder, "record_declare"), builder.record(entry("name", builder.string("Jiff_tzdb")))),
        )
    )
    fields = builder.record(
        entry("names", builder.use("type_text")),
        entry("data", builder.use("type_bytes")),
        entry("index", builder.field(_js(builder, "int32array"), "type")),
    )
    statements.append(
        builder.call(
            _js(builder, "record_implementation"),
            builder.record(entry("record", builder.use("type_tzdb")), entry("fields", fields)),
        )
    )


# The bundled time zone database's data (jiff_tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# typed array).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "uint8array"),
    ("data", "tzdb_data_bytes", "uint8array"),
    ("index", "tzdb_index", "int32array"),
]


def _tzdb_data(builder, statements):
    """The bundled database's data (jiff_tzdb.atz's flat lists, tzdb_module.lists), each list a `js.data_dependency`
    (`<list>_dependency`), the kit function `tzdb_bundled`'s (`_kit_body`)."""
    statements += tzdb_module.lists(builder)
    for _, values, array in TZDB_DATA:
        dependency = builder.record(
            entry("name", builder.string("jiff_" + values)),
            entry("type", builder.field(_js(builder, array), "type")),
            entry("values", builder.use(values)),
        )
        statements.append(
            builder.let(values + "_dependency", builder.call(_js(builder, "data_dependency"), dependency))
        )


def _dependency(builder, statements, bind, name, parameter_names, type_, code):
    """The js function dependency `bind` (declared, then given the staged body `code`)."""
    declared = builder.record(
        entry("name", builder.string(name)),
        entry("parameters", builder.tuple(*[builder.string(name) for name in parameter_names])),
        entry("type", type_),
    )
    statements.append(builder.let(bind, builder.call(_js(builder, "function_declare"), declared)))
    statements.append(
        builder.let(
            bind,
            builder.call(
                _js(builder, "function_implementation"),
                builder.record(entry("dependency", builder.use(bind)), entry("body", builder.stage(code))),
            ),
        )
    )


def _number(builder, value):
    return builder.module_builder.as_(builder.number(value), builder.lower(_js(builder, "number")))


def _to_number(builder, value):
    return builder.call_method(value, "to_float", builder.lower(_js(builder, "number")))


def _to_bigint(builder, value):
    return builder.call_method(value, "trunc", builder.lower(_js(builder, "bigint")))


def _decode(builder, bytes_):
    return builder.call_method(
        builder.call(builder.lower(builder.use("decoder_new")), builder.tuple()), "decode", bytes_
    )


def _text_dependencies(builder, statements):
    """`text_from_string`, `sink_new` (an empty sink) and `sink_text` (a sink's bytes as a string)."""
    string, text, sink = _js(builder, "string"), builder.use("type_text"), builder.use("type_sink")
    encode = builder.call_method(
        builder.call(builder.lower(builder.use("encoder_new")), builder.tuple()), "encode", builder.use("string")
    )
    _dependency(
        builder,
        statements,
        "text_from_string",
        "jiff_text_from_string",
        ["string"],
        _function_type(builder, [string], text),
        builder.sequence(builder.return_(encode)),
    )
    fresh = builder.record(
        entry("items", builder.call(builder.lower(builder.use("uint8array_new")), _number(builder, SINK_CAPACITY))),
        entry("count", _number(builder, 0)),
    )
    _dependency(
        builder,
        statements,
        "sink_new",
        "jiff_sink_new",
        [],
        _function_type(builder, [], sink),
        builder.sequence(builder.return_(builder.module_builder.as_(fresh, builder.lower(sink)))),
    )
    used = builder.call_method(
        builder.field(builder.use("sink"), "items"),
        "subarray",
        builder.tuple(_number(builder, 0), builder.field(builder.use("sink"), "count")),
    )
    _dependency(
        builder,
        statements,
        "sink_text",
        "jiff_sink_text",
        ["sink"],
        _function_type(builder, [builder.use("type_sink")], _js(builder, "string")),
        builder.sequence(builder.return_(_decode(builder, used))),
    )


def _text_to_string(builder, statements):
    """`text_to_string` (after the unions): a text's string in the result union spec.PRINTER_RESULT, decoded by a
    `TextDecoder("utf-8", {fatal: true})` (`TextDecoderFatal`: its `decode` throws a `TypeError` on bytes that are
    not UTF-8, caught as the error `text_invalid_utf8`)."""
    string, module_builder = _js(builder, "string"), builder.module_builder
    _object(builder, statements, "type_type_error", "TypeError", [], [])
    _object(
        builder, statements, "type_decoder_options", "TextDecoderOptions", [entry("fatal", _js(builder, "bool"))], []
    )
    decode_type = builder.call(
        _js(builder, "function"),
        builder.record(
            entry("parameters", builder.tuple(builder.use("type_text"))),
            entry("return_type", string),
            entry("throws", builder.use("type_type_error")),
        ),
    )
    _object(builder, statements, "type_decoder_fatal", "TextDecoderFatal", [], [entry("decode", decode_type)])
    constructor = builder.call(
        _js(builder, "constructor"),
        builder.record(
            entry("parameters", builder.tuple(string, builder.use("type_decoder_options"))),
            entry("return_type", builder.use("type_decoder_fatal")),
        ),
    )
    statements.append(
        builder.let(
            "decoder_fatal_new",
            builder.call(
                _js(builder, "global_function"),
                builder.record(entry("name", builder.string("TextDecoder")), entry("type", constructor)),
            ),
        )
    )
    printer_result = lambda: builder.lower(builder.use("union_" + spec.PRINTER_RESULT))  # noqa: E731
    error_union = lambda: builder.lower(builder.use("union_error"))  # noqa: E731
    options = module_builder.as_(
        builder.record(entry("fatal", module_builder.as_(builder.boolean(True), builder.lower(_js(builder, "bool"))))),
        builder.lower(builder.use("type_decoder_options")),
    )
    decoder = builder.call(
        builder.lower(builder.use("decoder_fatal_new")),
        builder.tuple(module_builder.as_(builder.string("utf-8"), builder.lower(string)), options),
    )
    decoded = builder.call_method(decoder, "decode", builder.use("text"))
    invalid = module_builder.as_(
        builder.call(builder.field(error_union(), "text_invalid_utf8"), builder.tuple()),
        builder.field(error_union(), "type"),
    )
    converted = module_builder.try_catch_finally(
        module_builder.as_(
            builder.call(builder.field(printer_result(), "ok"), decoded), builder.field(printer_result(), "type")
        ),
        (
            "__invalid",
            builder.lower(builder.use("type_type_error")),
            module_builder.as_(
                builder.call(builder.field(printer_result(), "err"), invalid), builder.field(printer_result(), "type")
            ),
        ),
        None,
    )
    type_ = _function_type(builder, [builder.use("type_text")], builder.use("union_type_" + spec.PRINTER_RESULT))
    _dependency(
        builder,
        statements,
        "text_to_string",
        "jiff_text_to_string",
        ["text"],
        type_,
        builder.sequence(builder.return_(converted)),
    )


def _kit_body(builder, function):
    """The body (statements) of the kit function `f` (text.py): a text is a `Uint8Array`, a sink a `JiffSink`."""
    use, module_builder = builder.use, builder.module_builder
    items, count = builder.field(use("sink"), "items"), builder.field(use("sink"), "count")

    def grow():
        """Doubles the sink's bytes when they are full."""
        items_ = builder.field(use("sink"), "items")
        grown = builder.call(
            builder.lower(use("uint8array_new")),
            module_builder.operator_mul(builder.field(items_, "length"), _number(builder, 2)),
        )
        return builder.if_only(
            builder.equal(
                builder.field(use("sink"), "count"), builder.field(builder.field(use("sink"), "items"), "length")
            ),
            builder.sequence(
                builder.let("grown", grown),
                builder.call_method(
                    use("grown"), "set", builder.tuple(builder.field(use("sink"), "items"), _number(builder, 0))
                ),
                module_builder.set(builder.field(use("sink"), "items"), use("grown")),
            ),
        )

    def length(parameter_name):
        return [builder.return_(_to_bigint(builder, builder.field(use(parameter_name), "length")))]

    def tzdb_at(offset):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return builder.call_method(
            builder.field(use("database"), "index"),
            "at",
            kit.tzdb_entry(builder, _to_number(builder, use("index")), offset, lambda value: _number(builder, value)),
        )

    def tzdb_view(field, offset):
        return [
            builder.return_(
                builder.call_method(
                    builder.field(use("database"), field),
                    "subarray",
                    builder.tuple(tzdb_at(offset), tzdb_at(offset + 1)),
                )
            )
        ]

    def byte(parameter_name):
        return [
            builder.return_(
                _to_bigint(builder, builder.call_method(use(parameter_name), "at", _to_number(builder, use("index"))))
            )
        ]

    def subarray(parameter_name):
        return [
            builder.return_(
                builder.call_method(
                    use(parameter_name),
                    "subarray",
                    builder.tuple(_to_number(builder, use("start")), _to_number(builder, use("end"))),
                )
            )
        ]

    bodies = {
        "text_length": lambda: length("text"),
        "text_byte": lambda: byte("text"),
        "text_slice": lambda: subarray("text"),
        "bytes_length": lambda: length("bytes"),
        "bytes_byte": lambda: byte("bytes"),
        "bytes_text": lambda: subarray("bytes"),
        "bytes_slice": lambda: subarray("bytes"),
        "sink_push": lambda: [
            grow(),
            module_builder.set(
                builder.call_method(items, "at", builder.field(use("sink"), "count")), _to_number(builder, use("byte"))
            ),
            module_builder.set(
                count, module_builder.operator_add(builder.field(use("sink"), "count"), _number(builder, 1))
            ),
            builder.return_(_to_bigint(builder, builder.field(use("sink"), "count"))),
        ],
        "sink_length": lambda: [builder.return_(_to_bigint(builder, builder.field(use("sink"), "count")))],
        # the bundled time zone database (`_tzdb_data`): `index` holds four per name
        "tzdb_length": lambda: [
            builder.return_(
                _to_bigint(
                    builder,
                    module_builder.operator_div(
                        builder.field(builder.field(use("database"), "index"), "length"),
                        _number(builder, kit.TZDB_STRIDE),
                    ),
                )
            )
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        **kit.managed_bodies(
            builder,
            lambda value: [builder.return_(value)],
            lambda name: builder.lower(builder.use("struct_" + name)),
            use,
        ),
        # the record of the kit's data (`_tzdb_data`), each dependency taken as its typed array (a record literal
        # converts values of its field types only)
        "tzdb_bundled": lambda: [
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        *[
                            entry(
                                field,
                                builder.module_builder.as_(
                                    builder.lower(builder.use(values + "_dependency")),
                                    builder.lower(builder.field(_js(builder, array), "type")),
                                ),
                            )
                            for field, values, array in TZDB_DATA
                        ]
                    ),
                    builder.lower(builder.use("type_tzdb")),
                )
            )
        ],
    }
    if _has_system():
        bodies.update(now_js.bodies(builder, Body(builder, function)))
    assert sorted(bodies) == sorted(
        function.name for function in spec.functions_for(KIT) if spec.is_kit_function(function)
    ), sorted(bodies)
    return bodies[function.name]()


def _has_system():
    """Whether the kit builds the now area (now.py: its kit functions are node's, now_js.py)."""
    return any(function.name == "system_clock" for function in spec.functions_for(KIT))


def _public_type(top, type_):
    """The type of the parameter type `ty` in an exported form: a js string for a `text`."""
    return _js(top.builder, "string") if type_ == "text" else kit.type_of(top, type_)


def _public_body(builder, body, function):
    """The exported form of `f` (`kit.public`): its `text` parameters encoded, a fresh sink for a printer, the printed
    text decoded."""
    arguments = []
    for name, type_ in function.parameters:
        if type_ == "text":
            arguments.append(builder.call(builder.lower(builder.use("text_from_string")), builder.use(name)))
        elif type_ == "sink":
            arguments.append(builder.use("sink"))
        else:
            arguments.append(builder.use(name))
    call = builder.call(
        body.function(function.name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )
    if spec.is_printer(function):
        fresh = builder.let("sink", builder.call(builder.lower(builder.use("sink_new")), builder.tuple()))
        text = builder.call(builder.lower(builder.use("sink_text")), builder.use("sink"))
        if not function.fallible:
            return builder.sequence(fresh, call, builder.return_(text))

        printed = kit.printer_result(builder, lambda: body.union(spec.PRINTER_RESULT), call, text)
        return builder.sequence(fresh, builder.return_(printed))
    return builder.sequence(builder.return_(call))


def module(builder):
    top = TopBody(builder)
    statements = [*kit.core_imports(builder, KIT), builder.let("js", builder.import_local("js", "js_es2020.atz"))]
    _text_declarations(builder, statements)
    _tzdb_declarations(builder, statements)
    _text_dependencies(builder, statements)
    for struct in spec.structs_for(REPRESENTATION, KIT):
        statements.append(
            builder.let(
                "struct_" + struct.name,
                builder.call(
                    _js(builder, "record_declare"), builder.record(entry("name", builder.string("Jiff_" + struct.name)))
                ),
            )
        )
    for name, variants in kit.enums(KIT):
        _union(builder, statements, top, name, variants)
    # an option is the js.tagged union of `some` and `none`
    for type_ in spec.options_for(KIT):
        _union(builder, statements, top, "option_" + type_, [("some", type_), ("none", None)])
    for struct in spec.structs_for(REPRESENTATION, KIT):
        fields = builder.record(*[entry(name, kit.type_of(top, type_)) for name, type_ in struct.fields])
        statements.append(
            builder.call(
                _js(builder, "record_implementation"),
                builder.record(entry("record", builder.use("struct_" + struct.name)), entry("fields", fields)),
            )
        )
    for name, variants in kit.unions(KIT):
        _union(builder, statements, top, name, variants)
    _text_to_string(builder, statements)
    if _has_system():
        now_js.declarations(builder, statements, _object)
    for function in spec.functions_for(KIT):
        return_type = (
            builder.use("union_type_" + spec.result_name(function.return_type))
            if function.fallible
            else kit.type_of(top, function.return_type)
        )
        statements.append(
            builder.let(
                "function_" + function.name,
                builder.call(
                    _js(builder, "function_declare"),
                    builder.record(
                        entry("name", builder.string("jiff_" + function.name)),
                        entry("parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])),
                        entry(
                            "type",
                            _function_type(
                                builder, [kit.type_of(top, type_) for _, type_ in function.parameters], return_type
                            ),
                        ),
                    ),
                ),
            )
        )
    _tzdb_data(builder, statements)
    for function in spec.functions_for(KIT):
        if spec.is_kit_function(function):
            code = builder.sequence(*_kit_body(builder, function))
        else:
            code = builder.sequence(
                builder.return_(kit.core_call(builder, Body(builder, function), function, REPRESENTATION))
            )
        statements.append(
            builder.let(
                "function_" + function.name,
                builder.call(
                    _js(builder, "function_implementation"),
                    builder.record(
                        entry("dependency", builder.use("function_" + function.name)),
                        entry("body", builder.stage(code)),
                    ),
                ),
            )
        )
    public = [function for function in spec.functions_for(KIT) if kit.exported(function)]
    for function in public:
        if not kit.public(function):
            continue
        parameters = [(name, type_) for name, type_ in function.parameters if type_ != "sink"]
        return_type = _js(builder, "string") if spec.is_printer(function) else kit.type_of(top, function.return_type)
        if function.fallible:
            return_type = builder.use(
                "union_type_"
                + (spec.PRINTER_RESULT if spec.is_printer(function) else spec.result_name(function.return_type))
            )
        type_ = _function_type(
            builder, [_public_type(top, parameter_type) for _, parameter_type in parameters], return_type
        )
        _dependency(
            builder,
            statements,
            "function_public_" + function.name,
            "jiff_" + function.name + "_string",
            [name for name, _ in parameters],
            type_,
            _public_body(builder, Body(builder, function), function),
        )
    exports = [
        builder.entry(
            function.name, builder.use(("function_public_" if kit.public(function) else "function_") + function.name)
        )
        for function in public
    ]
    exports += [entry(name, builder.use(name)) for name in ["text_from_string", "text_to_string"]]
    exports += [entry("tzdb", builder.use("type_tzdb"))]
    exports += [
        entry(struct.name, builder.use("struct_" + struct.name)) for struct in spec.structs_for(REPRESENTATION, KIT)
    ]
    exports += [entry(enum.name, builder.use("union_enum_" + enum.name)) for enum in spec.enums_for(KIT)]
    exports += [entry(name, builder.use("union_" + name)) for name, _ in kit.unions(KIT)]
    exports += [entry("option_" + type_, builder.use("union_option_" + type_)) for type_ in spec.options_for(KIT)]
    statements.append(builder.return_(builder.record(*exports)))
    return statements
