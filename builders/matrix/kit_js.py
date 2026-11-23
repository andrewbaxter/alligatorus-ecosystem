"""The matrix kit of the js target: a case's checks run in the main script, an app `at run` runs with node, and a
failed check exits with its index (1-based, in the order roots.py stages them) through `process.exit`; passing
every check exits 0. js has `bigint` (an integer) and `number` (a float) and no unsigned type. The case's functions
are function dependencies (`func_declare`, then `func_impl`), so their bodies can call each other and themselves. A
struct is a `js.record` (a record literal converts to it), declared first and given its fields by `js.record_impl` (so
an option of it, or a struct holding that option, can name it before), a union a `js.tagged` with a `js.variant`
constructor per variant, an option the `js.tagged` of `some` and `none`, an interface a `js.object` with methods
(its op value a `js.method_ref` per method), an implementation a `js.impl` (its op value the `js.impl_new`
constructor)."""

from . import keys


def _type(builder, name):
    return builder.field(builder.use("js"), name)


class Body:
    """What code staged in the script (the checks and function bodies) sees: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def ty(self, name):
        return self.builder.lower(_type(self.builder, name))

    def bool_t(self):
        return self.builder.lower(_type(self.builder, "bool"))

    def matrix(self):
        return self._lo("matrix")

    def fn(self, key):
        return self._lo("fn_" + key)

    def decl(self, key):
        return self._lo("decl_" + key)

    def decl_type(self, key):
        return self._lo("decl_t_" + key)

    def param(self, name):
        return self.builder.use(name)

    def fail(self, index, message):
        return self.builder.call(
            self._lo("exit"), self.builder.module_builder.as_(self.builder.number(index), self.ty("number"))
        )


def _fn_t(builder, params, ret):
    return builder.call(
        builder.field(builder.use("js"), "fn"),
        builder.record(builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret)),
    )


class TopBody:
    """The module's top, where function and declared types are made."""

    def __init__(self, builder):
        self.builder = builder

    def ty(self, name):
        return _type(self.builder, name)

    def bool_t(self):
        return _type(self.builder, "bool")

    def decl_type(self, key):
        return self.builder.use("decl_t_" + key)


def _decl(builder, out, decl, tb):
    """Binds `decl_t_<key>` to the declaration's type and `decl_<key>` to its op value (a struct's type is bound
    already: declared first)."""
    key = decl.key
    if decl.kind == "struct":
        # the js.record (declared already) given the fields: a record literal converts to it
        fields = keys.rec_of(builder, [(name, ty(tb)) for name, ty in decl.members])
        out.append(
            builder.call(
                builder.field(builder.use("js"), "record_impl"),
                builder.record(builder.entry("rec", builder.use("decl_t_" + key)), builder.entry("fields", fields)),
            )
        )
        out.append(builder.let("decl_" + key, builder.use("decl_t_" + key)))
    elif decl.kind in ("union", "option"):
        # a js.tagged union (an option is the one of `some` and `none`), a variant without a payload taking
        # `undefined` (so its constructor takes `()`); the op value is the type and a constructor per variant
        members = list(decl.members) + ([("none", None)] if decl.kind == "option" else [])
        variants = [(name, _type(builder, "undefined") if ty is None else ty(tb)) for name, ty in members]
        out.append(
            builder.let(
                "decl_t_" + key,
                builder.call(builder.field(builder.use("js"), "tagged"), keys.rec_of(builder, variants)),
            )
        )
        ctors = [
            (
                n,
                builder.call(
                    builder.field(builder.use("js"), "variant"),
                    builder.record(
                        builder.entry("ty", builder.use("decl_t_" + key)),
                        builder.entry("key", keys.key_expr(builder, n)),
                    ),
                ),
            )
            for n, _ in variants
        ]
        out.append(builder.let("decl_" + key, keys.rec_of(builder, [("type", builder.use("decl_t_" + key)), *ctors])))
    elif decl.kind == "iface":
        # a js.object with the methods (of no arguments); the op value holds a method reference per method
        # (`S.val((x))` is `x.val()`)
        out.append(
            builder.let(
                "decl_t_" + key,
                builder.call(
                    builder.field(builder.use("js"), "object"),
                    builder.record(builder.entry("name", builder.string(key))),
                ),
            )
        )
        methods = builder.record(*[builder.entry(name, _fn_t(builder, [], ty(tb))) for name, ty in decl.members])
        out.append(
            builder.call(
                builder.field(builder.use("js"), "members"),
                builder.record(
                    builder.entry("object", builder.use("decl_t_" + key)),
                    builder.entry("fields", builder.record()),
                    builder.entry("methods", methods),
                ),
            )
        )
        refs = [
            builder.entry(
                name,
                builder.call(
                    builder.field(builder.use("js"), "method_ref"),
                    builder.record(
                        builder.entry("object", builder.use("decl_t_" + key)),
                        builder.entry("name", builder.string(name)),
                    ),
                ),
            )
            for name, _ in decl.members
        ]
        out.append(builder.let("decl_" + key, builder.record(*refs)))
    elif decl.kind == "impl":
        # a js.impl of the interface, each method's body the case's method body (over `inner`); the op value holds
        # the constructor
        inner = decl.inner(tb)
        impls = [
            builder.entry(
                name,
                builder.record(
                    builder.entry("params", builder.tuple()),
                    builder.entry("body", builder.stage(builder.sequence(builder.return_(call(Body(builder)))))),
                ),
            )
            for name, call in decl.members
        ]
        out.append(
            builder.let(
                "decl_t_" + key,
                builder.call(
                    builder.field(builder.use("js"), "impl"),
                    builder.record(
                        builder.entry("name", builder.string(key)),
                        builder.entry("object", builder.use("decl_t_" + decl.iface)),
                        builder.entry("inner", inner),
                        builder.entry("methods", builder.record(*impls)),
                    ),
                ),
            )
        )
        new = builder.call(
            builder.field(builder.use("js"), "impl_new"),
            builder.record(builder.entry("ty", builder.use("decl_t_" + key))),
        )
        out.append(builder.let("decl_" + key, builder.record(builder.entry("new", new))))
    else:
        raise AssertionError(decl.kind)


def program(builder, matrix_file, decls, fns, stmts):
    from .. import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    top = []
    top.append(builder.let("matrix", builder.import_local("matrix", matrix_file)))
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))
    top.append(
        builder.let(
            "exit",
            builder.call(
                builder.field(builder.use("js"), "global_fn"),
                builder.record(
                    builder.entry("name", builder.string("process.exit")),
                    builder.entry("ty", _fn_t(builder, [_type(builder, "number")], _type(builder, "void"))),
                ),
            ),
        )
    )
    tb = TopBody(builder)
    # Every struct is declared (a js.record without fields) before any declaration is made, so any can name it.
    for decl in decls:
        if decl.kind == "struct":
            top.append(
                builder.let(
                    "decl_t_" + decl.key,
                    builder.call(
                        builder.field(builder.use("js"), "record_declare"),
                        builder.record(builder.entry("name", builder.string(decl.key))),
                    ),
                )
            )
    for decl in decls:
        _decl(builder, top, decl, tb)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for fn in fns:
        params = [ty(tb) for _, ty in fn.params]
        ret = _type(builder, "void") if fn.ret is None else fn.ret(tb)
        top.append(
            builder.let(
                "fn_" + fn.key,
                builder.call(
                    builder.field(builder.use("js"), "func_declare"),
                    builder.record(
                        builder.entry("name", builder.string(fn.key)),
                        builder.entry("params", builder.tuple(*[builder.string(name) for name, _ in fn.params])),
                        builder.entry("ty", _fn_t(builder, params, ret)),
                    ),
                ),
            )
        )
    for fn in fns:
        body = Body(builder)
        top.append(
            builder.let(
                "fn_" + fn.key,
                builder.call(
                    builder.field(builder.use("js"), "func_impl"),
                    builder.record(
                        builder.entry("dep", builder.use("fn_" + fn.key)),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.sequence(builder.return_(fn.call(body))) if fn.valued else fn.call(body)
                            ),
                        ),
                    ),
                ),
            )
        )
    top.append(
        tm.module_must(
            builder,
            builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*stmts(Body(builder))))),
        )
    )
    top.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(builder.entry("frames", builder.string("frames.json")))
                ),
            ),
        )
    )
    top.append(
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
        )
    )
    return top
