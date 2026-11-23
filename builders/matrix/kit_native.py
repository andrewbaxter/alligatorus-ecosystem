"""The llvm matrix kit's program: an app module whose entry function runs the checks, with the types, function
types and declared types made in a setup block one stage below the module (as the llvm app builders do) and the
functions declared, then implemented, at the module's top. A struct is the target's record (`lib.record`), a union
a union-llvm.atz union, an option an option-llvm.atz option (`Native.libraries`). An implementation is a named record
(`lib.record_declare`) holding its `inner` value, with a constructor function (`A.new(v)`) and a function per
method over the record; an interface an iface-tagged-llvm.atz interface over its implementations (`S.m((x))` its
method reference), declared at the top once the implementations' functions exist (so the setup block's function
types can't name an interface). `Native` holds the kit's parts (kit_llvm.py)."""

from collections import namedtuple

from . import keys

# `lib`: the target module's file; `mod`: its module value's binding; `entry(e, fields)`: the entry function's
# definition from its record fields (`mod`, `params`, `ty`, `body`), `entry_ret` its return prim; `prims`: every prim
# the kit binds; `libraries`: the module file of each declaration kind a library provides (`option`, `union`,
# `iface`); `fail(e, body, index)`: the
# failure report; `exit_ok(e, body)`: the entry's last statements; `imports(e, top)`: module-level imports and host
# functions; `finish(e)`: the module's last expression.
Native = namedtuple(
    "Native",
    [
        "lib",
        "mod",
        "entry",
        "entry_ret",
        "prims",
        "libraries",
        "fail",
        "exit_ok",
        "imports",
        "finish",
    ],
)


def prim(name):
    """The prim a type name stands for: a numeric type, or the bool's i1."""
    return "i1" if name == "bool" else name


class Body:
    """What code staged in the module's functions sees: module bindings one stage up."""

    def __init__(self, builder, native):
        self.builder = builder
        self.native = native

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def ty(self, name):
        return self._lo("t_" + name)

    def bool_t(self):
        return self._lo("t_i1")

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
        return self.native.fail(self.builder, self, index)


class SetupBody:
    """The setup block's own bindings: where function and declared types are made."""

    def __init__(self, builder):
        self.builder = builder

    def ty(self, name):
        return self.builder.use("t_" + name)

    def bool_t(self):
        return self.builder.use("t_i1")

    def decl_type(self, key):
        return self.builder.use("decl_t_" + key)


def _decl(builder, native, out, decl, decls, body):
    key = decl.key
    if decl.kind == "struct":
        # the target's record (a named aggregate value, made by casting a record literal: `{x: .., y: ..} as P`)
        fields = keys.rec_of(builder, [(name, ty(body)) for name, ty in decl.members])
        out.append(builder.let("decl_t_" + key, builder.call(builder.field(builder.use("lib"), "record"), fields)))
        out.append(builder.let("decl_" + key, builder.use("decl_t_" + key)))
    elif decl.kind == "option":
        ((_, ty),) = decl.members
        out.append(builder.let("decl_" + key, builder.call(builder.field(builder.use("option"), "type"), ty(body))))
        out.append(builder.let("decl_t_" + key, builder.field(builder.use("decl_" + key), "type")))
    elif decl.kind == "union":
        # union.atz: declared over the variant names, then given the payloads (the target's unit for a variant
        # without one); the declaration's op value names each constructor (`U.num(7)`) and the `type`.
        names = [name for name, _ in decl.members]
        out.append(
            builder.let(
                "union_d_" + key,
                builder.call(
                    builder.field(builder.use("union"), "declare"),
                    builder.tuple(*[keys.key_expr(builder, n) for n in names]),
                ),
            )
        )
        payloads = keys.rec_of(
            builder,
            [(n, builder.field(builder.use("lib"), "unit") if ty is None else ty(body)) for n, ty in decl.members],
        )
        out.append(
            builder.let(
                "union_" + key,
                builder.call(
                    builder.field(builder.use("union"), "impl"),
                    builder.record(
                        builder.entry("union", builder.field(builder.use("union_d_" + key), "raw")),
                        builder.entry("payloads", payloads),
                    ),
                ),
            )
        )
        out.append(builder.let("decl_t_" + key, builder.field(builder.use("union_" + key), "type")))
        ctors = [
            (
                n,
                builder.call_method(
                    builder.field(builder.use("union_" + key), "make"), "get", keys.key_expr(builder, n)
                ),
            )
            for n in names
        ]
        out.append(builder.let("decl_" + key, keys.rec_of(builder, [("type", builder.use("decl_t_" + key)), *ctors])))
    elif decl.kind == "impl":
        # a named record (two implementations over the same inner type stay distinct types) holding `inner`, and
        # the types of its constructor and of its methods' functions (over the record)
        out.append(
            builder.let(
                "decl_t_" + key, builder.call(builder.field(builder.use("lib"), "record_declare"), builder.string(key))
            )
        )
        out.append(
            builder.call(
                builder.field(builder.use("lib"), "record_impl"),
                builder.record(
                    builder.entry("rec", builder.use("decl_t_" + key)),
                    builder.entry("fields", builder.record(builder.entry("inner", decl.inner(body)))),
                ),
            )
        )
        out.append(builder.let("fn_t_new_" + key, _fn_t(builder, [decl.inner(body)], builder.use("decl_t_" + key))))
        for name, ret in _impl_methods(decl, decls):
            out.append(
                builder.let("fn_t_" + key + "_" + name, _fn_t(builder, [builder.use("decl_t_" + key)], ret(body)))
            )
    elif decl.kind != "iface":
        raise AssertionError(decl.kind)


def _fn_t(builder, params, ret):
    return builder.call(
        builder.field(builder.use("lib"), "fn"),
        builder.record(builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret)),
    )


def _impl_methods(impl, decls):
    """(method, ret) of the implementation `impl`: its interface's methods."""
    (iface,) = [d for d in decls if d.key == impl.iface]
    names = [name for name, _ in impl.members]
    assert names == [name for name, _ in iface.members], (impl.key, iface.key)
    return iface.members


def _setup_exports(decl, decls):
    """The setup block's bindings of the declaration `decl` the module's top reads."""
    if decl.kind == "iface":
        return []
    if decl.kind == "impl":
        return ["decl_t_" + decl.key, "fn_t_new_" + decl.key] + [
            "fn_t_" + decl.key + "_" + name for name, _ in _impl_methods(decl, decls)
        ]
    return ["decl_" + decl.key, "decl_t_" + decl.key]


def _func(builder, kind, *fields):
    return builder.call(builder.field(builder.use("lib"), "func_" + kind), builder.record(*fields))


def _impls_top(builder, top, decls, body):
    """The implementations' functions (declared and implemented), then each interface over them: `decl_t_<S>` the
    interface type, `decl_<S>` its method references by name, `decl_<A>` an implementation's constructor."""
    for impl in [d for d in decls if d.kind == "impl"]:
        key = impl.key
        new = "fn_new_" + key
        top.append(
            builder.let(
                new,
                _func(
                    builder,
                    "declare",
                    builder.entry("name", builder.string(key + "_new")),
                    builder.entry("params", builder.tuple(builder.string("inner"))),
                    builder.entry("ty", builder.use("fn_t_new_" + key)),
                ),
            )
        )
        record = builder.module_builder.as_(
            builder.record(builder.entry("inner", builder.use("inner"))), builder.lower(builder.use("decl_t_" + key))
        )
        top.append(
            builder.let(
                new,
                _func(
                    builder,
                    "impl",
                    builder.entry("dep", builder.use(new)),
                    builder.entry("body", builder.stage(builder.sequence(builder.return_(record)))),
                ),
            )
        )
        for name, call in impl.members:
            fkey = "fn_" + key + "_" + name
            top.append(
                builder.let(
                    fkey,
                    _func(
                        builder,
                        "declare",
                        builder.entry("name", builder.string(key + "_" + name)),
                        builder.entry("params", builder.tuple(builder.string("self"))),
                        builder.entry("ty", builder.use("fn_t_" + key + "_" + name)),
                    ),
                )
            )
            code = builder.sequence(
                builder.let("inner", builder.field(builder.use("self"), "inner")), builder.return_(call(body))
            )
            top.append(
                builder.let(
                    fkey,
                    _func(
                        builder,
                        "impl",
                        builder.entry("dep", builder.use(fkey)),
                        builder.entry("body", builder.stage(code)),
                    ),
                )
            )
        top.append(builder.let("decl_" + key, builder.record(builder.entry("new", builder.use(new)))))
    for iface in [d for d in decls if d.kind == "iface"]:
        key = iface.key
        impls = [d for d in decls if d.kind == "impl" and d.iface == key]
        impl_recs = [
            builder.entry(
                d.key,
                builder.record(
                    builder.entry("self", builder.use("decl_t_" + d.key)),
                    builder.entry(
                        "methods",
                        builder.record(
                            *[builder.entry(name, builder.use("fn_" + d.key + "_" + name)) for name, _ in d.members]
                        ),
                    ),
                ),
            )
            for d in impls
        ]
        sb = SetupBody(builder)
        methods = builder.record(*[builder.entry(name, ret(sb)) for name, ret in iface.members])
        top.append(
            builder.let(
                "iface_" + key,
                builder.call(
                    builder.field(builder.use("iface"), "declare"),
                    builder.record(
                        builder.entry("methods", methods), builder.entry("impls", builder.record(*impl_recs))
                    ),
                ),
            )
        )
        top.append(builder.let("decl_t_" + key, builder.field(builder.use("iface_" + key), "type")))
        refs = [
            builder.entry(
                name,
                builder.call_method(builder.field(builder.use("iface_" + key), "methods"), "get", builder.string(name)),
            )
            for name, _ in iface.members
        ]
        top.append(builder.let("decl_" + key, builder.record(*refs)))


def program(native, builder, matrix_file, decls, fns, stmts):
    lib = native.lib
    setup = [builder.let("lib", builder.import_local("lib", lib))]
    if any(d.kind == "option" for d in decls):
        setup.append(builder.let("option", builder.import_local("option", native.libraries["option"])))
    if any(d.kind == "union" for d in decls):
        setup.append(builder.let("union", builder.import_local("union", native.libraries["union"])))
    setup.append(builder.let(native.mod, builder.call(builder.field(builder.use("lib"), "new"), builder.tuple())))
    for p_ in native.prims:
        setup.append(builder.let("t_" + p_, builder.field(builder.use("lib"), p_)))
    sb = SetupBody(builder)
    for decl in decls:
        _decl(builder, native, setup, decl, decls, sb)

    setup.append(builder.let("entry_fn_t", _fn_t(builder, [], builder.use("t_" + native.entry_ret))))
    for fn in fns:
        ret = builder.use("t_void") if fn.ret is None else fn.ret(sb)
        setup.append(builder.let("fn_t_" + fn.key, _fn_t(builder, [ty(sb) for _, ty in fn.params], ret)))
    exported = [native.mod, "entry_fn_t"] + ["t_" + p_ for p_ in native.prims]
    exported += ["fn_t_" + fn.key for fn in fns]
    exported += [n for decl in decls for n in _setup_exports(decl, decls)]
    setup.append(builder.return_(builder.record(*[builder.entry(n, builder.use(n)) for n in exported])))

    top = [
        builder.let("matrix", builder.import_local("matrix", matrix_file)),
        builder.let("lib", builder.import_local("lib", lib)),
    ]
    native.imports(builder, top)
    if any(d.kind == "iface" for d in decls):
        top.append(builder.let("iface", builder.import_local("iface", native.libraries["iface"])))
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(setup))))
    for n in exported:
        top.append(builder.let(n, builder.field(builder.use("k"), n)))
    # Every function is declared before any body, so a body may call any of them (itself included).
    for fn in fns:
        top.append(
            builder.let(
                "fn_" + fn.key,
                builder.call(
                    builder.field(builder.use("lib"), "func_declare"),
                    builder.record(
                        builder.entry("name", builder.string(fn.key)),
                        builder.entry("params", builder.tuple(*[builder.string(name) for name, _ in fn.params])),
                        builder.entry("ty", builder.use("fn_t_" + fn.key)),
                    ),
                ),
            )
        )
    body = Body(builder, native)
    _impls_top(builder, top, decls, body)
    for fn in fns:
        code = builder.sequence(builder.return_(fn.call(body))) if fn.valued else fn.call(body)
        top.append(
            builder.let(
                "fn_" + fn.key,
                builder.call(
                    builder.field(builder.use("lib"), "func_impl"),
                    builder.record(
                        builder.entry("dep", builder.use("fn_" + fn.key)), builder.entry("body", builder.stage(code))
                    ),
                ),
            )
        )
    top.append(
        native.entry(
            builder,
            [
                builder.entry("mod", builder.use(native.mod)),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", builder.use("entry_fn_t")),
                builder.entry("body", builder.stage(builder.sequence(*stmts(body), *native.exit_ok(builder, body)))),
            ],
        )
    )
    top.append(native.finish(builder))
    return top
