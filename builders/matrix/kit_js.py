"""The matrix kit of the js target (kit_objects.py's program): a case's checks run in the main script, an app `at
run` runs with node, and a failed check exits with its index (1-based, in the order roots.py stages them) through
`process.exit`; passing every check exits 0. js has `bigint` (an integer) and `number` (a float) and no unsigned
type. The case's functions are function dependencies (`function_declare`, then `function_implementation`), so their
bodies can call each other and themselves. A struct is a `js.record` (a record literal converts to it), declared
first and given its fields by `js.record_implementation` (so an option of it, or a struct holding that option, can
name it before), a union a `js.tagged` with a `js.variant` constructor per variant, an option the `js.tagged` of
`some` and `none`, an interface a `js.object` with methods (its value a `js.method_reference` per method), an
implementation a `js.implementation` (its value the `js.implementation_new` constructor)."""

from . import kit_objects


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def _call(builder, function, **fields):
    return builder.call(
        _js(builder, function), builder.record(*[builder.entry(key, value) for key, value in fields.items()])
    )


def _function_type(builder, parameters, return_type):
    return _call(builder, "function", parameters=builder.tuple(*parameters), return_type=return_type)


def _finish(builder, statements):
    from .. import (
        target_builder,
    )  # the registry imports the kits: target_builder (through source_builder) imports the registry

    return [
        target_builder.module_must(
            builder,
            builder.call_method(builder.use("target_module"), "run", builder.stage(builder.sequence(*statements))),
        ),
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("target_module"),
                    "render",
                    builder.record(builder.entry("frames", builder.string("frames.json"))),
                ),
            ),
        ),
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    builder.entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    builder.entry(
                        "bytes",
                        builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js")),
                    ),
                ),
            )
        ),
    ]


SPEC = kit_objects.Spec(
    module_file="js_es2020.atz",
    binding="js",
    exit_argument="number",
    none_payload=lambda builder: _js(builder, "undefined"),
    exit=lambda builder: [
        builder.let(
            "exit",
            _call(
                builder,
                "global_function",
                name=builder.string("process.exit"),
                type=_function_type(builder, [_js(builder, "number")], _js(builder, "void")),
            ),
        )
    ],
    struct_declare=lambda builder, key: _call(builder, "record_declare", name=builder.string(key)),
    struct_implementation=lambda builder, key, fields: [
        _call(builder, "record_implementation", record=builder.use("declaration_type_" + key), fields=fields)
    ],
    # a js.tagged union, a variant without a payload taking `undefined` (so its constructor takes `()`)
    union=lambda builder, key, variants: [
        builder.let(
            "declaration_type_" + key,
            builder.call(_js(builder, "tagged"), kit_objects.keys.record_of(builder, variants)),
        )
    ],
    variant=lambda builder, key, name: _call(
        builder,
        "variant",
        type=builder.use("declaration_type_" + key),
        key=kit_objects.keys.key_expression(builder, name),
    ),
    # a js.object with the methods (of no arguments)
    interface=lambda builder, key, methods: [
        builder.let("declaration_type_" + key, _call(builder, "object", name=builder.string(key))),
        _call(
            builder,
            "members",
            object=builder.use("declaration_type_" + key),
            fields=builder.record(),
            methods=builder.record(*[builder.entry(name, type_) for name, type_ in methods]),
        ),
    ],
    method_reference=lambda builder, key, name: _call(
        builder, "method_reference", object=builder.use("declaration_type_" + key), name=builder.string(name)
    ),
    implementation=lambda builder, key, interface_key, inner, implementations: [
        builder.let(
            "declaration_type_" + key,
            _call(
                builder,
                "implementation",
                name=builder.string(key),
                object=builder.use("declaration_type_" + interface_key),
                inner=inner,
                methods=builder.record(
                    *[
                        builder.entry(
                            name,
                            builder.record(builder.entry("parameters", builder.tuple()), builder.entry("body", body_)),
                        )
                        for name, body_ in implementations
                    ]
                ),
            ),
        )
    ],
    implementation_new=lambda builder, key: _call(
        builder, "implementation_new", type=builder.use("declaration_type_" + key)
    ),
    function_declare=lambda builder, key, names, function_type: _call(
        builder,
        "function_declare",
        name=builder.string(key),
        parameters=builder.tuple(*[builder.string(name) for name in names]),
        type=function_type,
    ),
    function_implementation=lambda builder, dependency, body: _call(
        builder, "function_implementation", dependency=dependency, body=body
    ),
    function_type=_function_type,
    finish=_finish,
)


def program(builder, matrix_file, declarations, functions, statements):
    return kit_objects.program(builder, matrix_file, declarations, functions, statements, SPEC)
