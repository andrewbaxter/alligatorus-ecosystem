"""The matrix kit of the java target (kit_objects.py's program): a case's checks run in the application's `main`; a
failed check exits with its index through `System.exit`; passing every check exits 0. The int category is `byte`,
`short`, `int`, `long` (the JVM has no unsigned types), the floats `float` and `double`. A struct is a
`java.record_declare` given its fields by `java.record_impl`, a union a `java.tagged_declare` given its variants by
`java.tagged_impl` (a variant without a payload takes `unit`), with a `java.variant` constructor per variant, an
option the tagged union of `some` and `none`, an interface a `java.object` with `members` (its op value a
`java.method_ref` per method), an implementation a `java.impl` (its op value the `java.impl_new` constructor);
the case's functions are function dependencies (`func_declare`, then `func_impl`)."""

from . import kit_objects


def _j(builder, name):
    return builder.field(builder.use("java"), name)


def _call(builder, fn, **fields):
    return builder.call(_j(builder, fn), builder.record(*[builder.entry(k, v) for k, v in fields.items()]))


def _fn_t(builder, params, ret):
    return _call(builder, "fn", parameters=builder.tuple(*params), ret=ret)


def _finish(builder, stmts):
    from .. import (
        target_builder as tm,
    )  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    return [
        tm.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*stmts)))),
        builder.return_(tm.module_must(builder, builder.call_method(builder.use("m"), "app", builder.tuple()))),
    ]


SPEC = kit_objects.Spec(
    module_file="java.atz",
    binding="java",
    exit_arg="int",
    none_payload=lambda builder: _j(builder, "unit"),
    exit=lambda builder: [
        builder.let(
            "exit",
            _call(
                builder,
                "static_fn",
                owner=builder.string("java/lang/System"),
                name=builder.string("exit"),
                ty=_fn_t(builder, [_j(builder, "int")], _j(builder, "void")),
            ),
        )
    ],
    struct_declare=lambda builder, key: _call(builder, "record_declare", name=builder.string(key)),
    struct_impl=lambda builder, key, fields: [
        _call(builder, "record_implementation", rec=builder.use("decl_t_" + key), fields=fields)
    ],
    union=lambda builder, key, variants: [
        builder.let("decl_t_" + key, _call(builder, "tagged_declare", name=builder.string(key))),
        _call(
            builder,
            "tagged_impl",
            ty=builder.use("decl_t_" + key),
            variants=kit_objects.keys.record_of(builder, variants),
        ),
    ],
    variant=lambda builder, key, name: _call(
        builder, "variant", ty=builder.use("decl_t_" + key), key=kit_objects.keys.key_expression(builder, name)
    ),
    iface=lambda builder, key, methods: [
        builder.let("decl_t_" + key, _call(builder, "object", name=builder.string(key))),
        _call(
            builder,
            "members",
            object=builder.use("decl_t_" + key),
            methods=builder.record(*[builder.entry(n, t_) for n, t_ in methods]),
            fields=builder.record(),
        ),
    ],
    method_ref=lambda builder, key, name: _call(
        builder, "method_reference", object=builder.use("decl_t_" + key), name=builder.string(name)
    ),
    impl=lambda builder, key, iface_key, inner, impls: [
        builder.let(
            "decl_t_" + key,
            _call(
                builder,
                "impl",
                name=builder.string(key),
                object=builder.use("decl_t_" + iface_key),
                inner=inner,
                methods=builder.record(
                    *[
                        builder.entry(
                            n, builder.record(builder.entry("parameters", builder.tuple()), builder.entry("body", b))
                        )
                        for n, b in impls
                    ]
                ),
            ),
        )
    ],
    impl_new=lambda builder, key: _call(builder, "implementation_new", ty=builder.use("decl_t_" + key)),
    fn_declare=lambda builder, key, names, fn_t: _call(
        builder,
        "func_declare",
        name=builder.string(key),
        parameters=builder.tuple(*[builder.string(n) for n in names]),
        type=fn_t,
    ),
    fn_impl=lambda builder, dep, body: _call(builder, "func_impl", dep=dep, body=body),
    fn_t=_fn_t,
    finish=_finish,
)


def program(builder, matrix_file, decls, fns, stmts):
    return kit_objects.program(builder, matrix_file, decls, fns, stmts, SPEC)
