"""The matrix kit of the java target (kit_objects.py's program): a case's checks run in the application's `main`; a
failed check exits with its index through `System.exit`; passing every check exits 0. The int category is `byte`,
`short`, `int`, `long` (the JVM has no unsigned types), the floats `float` and `double`. A struct is a
`java.record_declare` given its fields by `java.record_impl`, a union a `java.tagged_declare` given its variants by
`java.tagged_impl` (a variant without a payload takes `unit`), with a `java.variant` constructor per variant, an
option the tagged union of `some` and `none`, an interface a `java.object` with `members` (its op value a
`java.method_ref` per method), an implementation a `java.impl` (its op value the `java.impl_new` constructor);
the case's functions are function dependencies (`func_declare`, then `func_impl`)."""

from . import kit_objects


def _j(e, name):
    return e.fld(e.v("java"), name)


def _call(e, fn, **fields):
    return e.call(_j(e, fn), e.rec(*[e.p(k, v) for k, v in fields.items()]))


def _fn_t(e, params, ret):
    return _call(e, "fn", params=e.tup(*params), ret=ret)


def _finish(e, stmts):
    from .. import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    return [
        tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts)))),
        e.ret(tm.module_must(e, e.call_m(e.v("m"), "app", e.tup()))),
    ]


SPEC = kit_objects.Spec(
    module_file="java.atz",
    binding="java",
    exit_arg="int",
    none_payload=lambda e: _j(e, "unit"),
    exit=lambda e: [
        e.let(
            "exit",
            _call(
                e,
                "static_fn",
                owner=e.s("java/lang/System"),
                name=e.s("exit"),
                ty=_fn_t(e, [_j(e, "int")], _j(e, "void")),
            ),
        )
    ],
    struct_declare=lambda e, key: _call(e, "record_declare", name=e.s(key)),
    struct_impl=lambda e, key, fields: [_call(e, "record_impl", rec=e.v("decl_t_" + key), fields=fields)],
    union=lambda e, key, variants: [
        e.let("decl_t_" + key, _call(e, "tagged_declare", name=e.s(key))),
        _call(e, "tagged_impl", ty=e.v("decl_t_" + key), variants=kit_objects.keys.rec_of(e, variants)),
    ],
    variant=lambda e, key, name: _call(e, "variant", ty=e.v("decl_t_" + key), key=kit_objects.keys.key_expr(e, name)),
    iface=lambda e, key, methods: [
        e.let("decl_t_" + key, _call(e, "object", name=e.s(key))),
        _call(
            e,
            "members",
            object=e.v("decl_t_" + key),
            methods=e.rec(*[e.p(n, t_) for n, t_ in methods]),
            fields=e.rec(),
        ),
    ],
    method_ref=lambda e, key, name: _call(e, "method_ref", object=e.v("decl_t_" + key), name=e.s(name)),
    impl=lambda e, key, iface_key, inner, impls: [
        e.let(
            "decl_t_" + key,
            _call(
                e,
                "impl",
                name=e.s(key),
                object=e.v("decl_t_" + iface_key),
                inner=inner,
                methods=e.rec(*[e.p(n, e.rec(e.p("params", e.tup()), e.p("body", b))) for n, b in impls]),
            ),
        )
    ],
    impl_new=lambda e, key: _call(e, "impl_new", ty=e.v("decl_t_" + key)),
    fn_declare=lambda e, key, names, fn_t: _call(
        e, "func_declare", name=e.s(key), params=e.tup(*[e.s(n) for n in names]), ty=fn_t
    ),
    fn_impl=lambda e, dep, body: _call(e, "func_impl", dep=dep, body=body),
    fn_t=_fn_t,
    finish=_finish,
)


def program(e, matrix_file, decls, fns, stmts):
    return kit_objects.program(e, matrix_file, decls, fns, stmts, SPEC)
