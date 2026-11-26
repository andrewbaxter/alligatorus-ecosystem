"""js_const_test.atz (`library`) and js_const_app_test.atz (`app`): constant data as js dependencies
(`js.data_dependency`). The library makes a `Uint8Array` and an `Int32Array` (negative and 32-bit values) dependency and
three function dependencies reading them, two over the same bytes; the app imports the library, calls the functions and
reads the `Int32Array` in its own body too (tests/javascript/js_const_app_test.att runs it under node and checks that
each array is one module constant: defined once whatever uses it, every use that array). js_fail_data.atz
(js_fail_test.py) is a value out of its element type's range."""

from .. import target_builder

BYTES = [1, 2, 250]
INTS = [-5, 70000, 2147483647, -2147483648]


def _js_field(builder, name):
    return builder.field(builder.use("js"), name)


def _js_define(builder, kind, *fields):
    return builder.call(_js_field(builder, kind), builder.record(*fields))


def _function_type(builder, parameters, return_type):
    return _js_define(
        builder,
        "function",
        builder.entry("parameters", builder.tuple(*parameters)),
        builder.entry("return_type", return_type),
    )


def _function_dependency(builder, top, bind, parameters, type_, code):
    """The function dependency `bind` (declared, then given the staged body `code`)."""
    declared = _js_define(
        builder,
        "function_declare",
        builder.entry("name", builder.string(bind)),
        builder.entry("parameters", builder.tuple(*[builder.string(parameter) for parameter in parameters])),
        builder.entry("type", type_),
    )
    top.append(builder.let(bind, declared))
    top.append(
        builder.let(
            bind,
            _js_define(
                builder,
                "function_implementation",
                builder.entry("dependency", builder.use(bind)),
                builder.entry("body", builder.stage(code)),
            ),
        )
    )


def _data_dependency(builder, top, bind, array, values):
    element_list = builder.list_new(builder.module_builder.types_int(), *[builder.int_of(value) for value in values])
    dependency = _js_define(
        builder,
        "data_dependency",
        builder.entry("name", builder.string(bind)),
        builder.entry("type", builder.field(_js_field(builder, array), "type")),
        builder.entry("values", element_list),
    )
    top.append(builder.let(bind, dependency))


def module(builder, part):
    top = [builder.let("js", builder.import_local("js", "js_es2020.atz"))]
    number = lambda: _js_field(builder, "number")  # noqa: E731
    lowered_number = lambda: builder.lower(_js_field(builder, "number"))  # noqa: E731
    if part == "library":
        _data_dependency(builder, top, "bytes", "uint8array", BYTES)
        _data_dependency(builder, top, "ints", "int32array", INTS)
        _function_dependency(
            builder,
            top,
            "byte_at",
            ["index"],
            _function_type(builder, [number()], number()),
            builder.sequence(
                builder.return_(builder.call_method(builder.lower(builder.use("bytes")), "at", builder.use("index")))
            ),
        )
        _function_dependency(
            builder,
            top,
            "bytes_length",
            [],
            _function_type(builder, [], number()),
            builder.sequence(builder.return_(builder.field(builder.lower(builder.use("bytes")), "length"))),
        )
        _function_dependency(
            builder,
            top,
            "int_at",
            ["index"],
            _function_type(builder, [number()], number()),
            builder.sequence(
                builder.return_(builder.call_method(builder.lower(builder.use("ints")), "at", builder.use("index")))
            ),
        )
        exports = [builder.entry(name, builder.use(name)) for name in ["ints", "byte_at", "bytes_length", "int_at"]]
        top.append(builder.return_(builder.record(*exports)))
        return top
    top.append(builder.let("library", builder.import_local("library", "js_const_test.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    string = _js_field(builder, "string")
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], _js_field(builder, "void"))),
        ("to_string", "String", _function_type(builder, [number()], _js_field(builder, "string"))),
    ]:
        top.append(
            builder.let(
                name,
                _js_define(
                    builder,
                    "global_function",
                    builder.entry("name", builder.string(js_name)),
                    builder.entry("type", type_),
                ),
            )
        )

    def library_field(name):
        return builder.lower(builder.field(builder.use("library"), name))

    def log(label, value):
        text = builder.module_builder.operator_add(
            builder.module_builder.as_(builder.string(label + " "), builder.lower(_js_field(builder, "string"))),
            builder.call(builder.lower(builder.use("to_string")), value),
        )
        return builder.call(builder.lower(builder.use("log")), text)

    staged = builder.sequence(
        *[
            log(
                "byte %d" % i,
                builder.call(library_field("byte_at"), builder.module_builder.as_(builder.number(i), lowered_number())),
            )
            for i in range(len(BYTES))
        ],
        log("bytes len", builder.call(library_field("bytes_length"), builder.tuple())),
        *[
            log(
                "int %d" % i,
                builder.call(library_field("int_at"), builder.module_builder.as_(builder.number(i), lowered_number())),
            )
            for i in range(len(INTS))
        ],
        # the app's own body reads the library's array: the module's one constant
        log("ints len", builder.field(library_field("ints"), "length")),
        log(
            "ints[1]",
            builder.call_method(
                library_field("ints"), "at", builder.module_builder.as_(builder.number(1), lowered_number())
            ),
        ),
    )
    top.append(
        target_builder.module_must(builder, builder.call_method(builder.use("js_module"), "run", builder.stage(staged)))
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("js_module"),
                    "render",
                    builder.record(builder.entry("frames", builder.string("frames.json"))),
                ),
            ),
        )
    )
    files = builder.map_new(
        builder.module_builder.types_string(),
        builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte()),
        builder.entry(
            "main.js", builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js"))
        ),
    )
    top.append(builder.return_(builder.call(builder.module_builder.builtin("dir"), files)))
    return top
