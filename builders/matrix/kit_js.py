"""The matrix kit of the js target (kit_objects.py's program): a case's checks run in the main script, an app `at
run` runs with node, and a failed check exits with its index (1-based, in the order roots.py stages them) through
`process.exit`; passing every check exits 0. js has `bigint` (an integer) and `number` (a float) and no unsigned
type. The case's functions are function dependencies (`func_declare`, then `func_impl`), so their bodies can call
each other and themselves. A struct is a `js.record` (a record literal converts to it), declared first and given its
fields by `js.record_impl` (so an option of it, or a struct holding that option, can name it before), a union a
`js.tagged` with a `js.variant` constructor per variant, an option the `js.tagged` of `some` and `none`, an
interface a `js.object` with methods (its op value a `js.method_ref` per method), an implementation a `js.impl` (its
op value the `js.impl_new` constructor)."""

from . import kit_objects


def _j(e, name):
    return e.fld(e.v("js"), name)


def _call(e, fn, **fields):
    return e.call(_j(e, fn), e.rec(*[e.p(k, v) for k, v in fields.items()]))


def _fn_t(e, params, ret):
    return _call(e, "fn", params=e.tup(*params), ret=ret)


def _finish(e, stmts):
    from .. import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    return [
        tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts)))),
        e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json")))))),
        e.ret(
            e.call(
                e.mb.builtin("app"),
                e.rec(
                    e.p("executor", e.opt_some(e.mb.types_string(), e.s("node"))),
                    e.p("bytes", e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                ),
            )
        ),
    ]


SPEC = kit_objects.Spec(
    module_file="js-es2020.atz",
    binding="js",
    exit_arg="number",
    none_payload=lambda e: _j(e, "undefined"),
    exit=lambda e: [
        e.let(
            "exit",
            _call(e, "global_fn", name=e.s("process.exit"), ty=_fn_t(e, [_j(e, "number")], _j(e, "void"))),
        )
    ],
    struct_declare=lambda e, key: _call(e, "record_declare", name=e.s(key)),
    struct_impl=lambda e, key, fields: [_call(e, "record_impl", rec=e.v("decl_t_" + key), fields=fields)],
    # a js.tagged union, a variant without a payload taking `undefined` (so its constructor takes `()`)
    union=lambda e, key, variants: [
        e.let("decl_t_" + key, e.call(_j(e, "tagged"), kit_objects.keys.rec_of(e, variants)))
    ],
    variant=lambda e, key, name: _call(e, "variant", ty=e.v("decl_t_" + key), key=kit_objects.keys.key_expr(e, name)),
    # a js.object with the methods (of no arguments)
    iface=lambda e, key, methods: [
        e.let("decl_t_" + key, _call(e, "object", name=e.s(key))),
        _call(
            e, "members", object=e.v("decl_t_" + key), fields=e.rec(), methods=e.rec(*[e.p(n, t_) for n, t_ in methods])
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
