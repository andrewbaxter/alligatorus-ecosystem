"""The matrix kit of the java target (kit_objects.py's program): a case's checks run in the application's `main`; a
failed check exits with its index through `System.exit`; passing every check exits 0. The int category is `byte`,
`short`, `int`, `long` (the JVM has no unsigned types), the floats `float` and `double`. A struct is a
`java.record_declare` given its fields by `java.record_implementation`, a union a `java.tagged_declare` given its
variants by `java.tagged_impl` (a variant without a payload takes `unit`), with a `java.variant` constructor per
variant, an option the tagged union of `some` and `none`, an interface a `java.object` with `members` (its value a
`java.method_reference` per method), an implementation a `java.impl` (its value the `java.implementation_new`
constructor);
the case's functions are function dependencies (`func_declare`, then `func_impl`)."""

from . import kit_objects


def _java(builder, name):
    return builder.field(builder.use("java"), name)


def _call(builder, function, **fields):
    return builder.call(
        _java(builder, function), builder.record(*[builder.entry(key, value) for key, value in fields.items()])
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
        builder.return_(
            target_builder.module_must(
                builder, builder.call_method(builder.use("target_module"), "app", builder.tuple())
            )
        ),
    ]


SPEC = kit_objects.Spec(
    module_file="java.atz",
    binding="java",
    exit_argument="int",
    none_payload=lambda builder: _java(builder, "unit"),
    exit=lambda builder: [
        builder.let(
            "exit",
            _call(
                builder,
                "static_function",
                owner=builder.string("java/lang/System"),
                name=builder.string("exit"),
                type=_function_type(builder, [_java(builder, "int")], _java(builder, "void")),
            ),
        )
    ],
    struct_declare=lambda builder, key: _call(builder, "record_declare", name=builder.string(key)),
    struct_implementation=lambda builder, key, fields: [
        _call(builder, "record_implementation", record=builder.use("declaration_type_" + key), fields=fields)
    ],
    union=lambda builder, key, variants: [
        builder.let("declaration_type_" + key, _call(builder, "tagged_declare", name=builder.string(key))),
        _call(
            builder,
            "tagged_implementation",
            type=builder.use("declaration_type_" + key),
            variants=kit_objects.keys.record_of(builder, variants),
        ),
    ],
    variant=lambda builder, key, name: _call(
        builder,
        "variant",
        type=builder.use("declaration_type_" + key),
        key=kit_objects.keys.key_expression(builder, name),
    ),
    interface=lambda builder, key, methods: [
        builder.let("declaration_type_" + key, _call(builder, "object", name=builder.string(key))),
        _call(
            builder,
            "members",
            object=builder.use("declaration_type_" + key),
            methods=builder.record(*[builder.entry(name, type_) for name, type_ in methods]),
            fields=builder.record(),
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
