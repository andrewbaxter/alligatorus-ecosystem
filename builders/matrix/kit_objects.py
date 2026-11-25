"""The matrix kit shared by the targets whose declarations are objects with reference semantics (js, java): the
program's shape (the module made, every struct declared first, the declarations in order, every function declared
then given its body, the checks run in the module's main body, the app returned) over a `Spec` of what differs
per target: the module file and the binding it goes by, the names of its types, how a struct is declared and
given its fields, how a union (or option) is made with its constructors, how an interface and an implementation
are made, how a failed check exits, and how the module runs and ends."""

from collections import namedtuple

from . import keys

# `module_file`, `binding` (the imported module's name); `exit_arg`: the type `exit` takes its code as; `none_payload`:
# the type a variant without a payload takes; `exit(e)`: statements binding `exit`; `struct_declare(e, key)`: the
# struct's type (declared, no fields); `struct_impl(e, key, fields_rec)`: statements giving its fields; `union(e, key,
# variants)`: statements binding `decl_t_<key>` ((name, type) pairs, canonical); `variant(e, key, name)`: a variant
# constructor; `iface(e, key, methods)`: statements binding `decl_t_<key>` (methods: (name, fn type) pairs);
# `method_ref(e, key, name)`; `impl(e, key, iface_key, inner, impls)`: statements binding `decl_t_<key>` (impls: (name,
# staged body) pairs); `impl_new(e, key)`; `fn_declare(e, key, names, fn_t)`; `fn_impl(e, dep, body)`; `fn_t(e, params,
# ret)`; `finish(e, stmts)`: statements running the checks and returning the app.
Spec = namedtuple(
    "Spec",
    [
        "module_file",
        "binding",
        "exit_arg",
        "none_payload",
        "exit",
        "struct_declare",
        "struct_impl",
        "union",
        "variant",
        "iface",
        "method_ref",
        "impl",
        "impl_new",
        "fn_declare",
        "fn_impl",
        "fn_t",
        "finish",
    ],
)


class Body:
    """What code staged in the program sees: module bindings one stage up."""

    def __init__(self, builder, spec):
        self.builder = builder
        self.spec = spec

    def _lowered(self, name):
        return self.builder.lower(self.builder.use(name))

    def type_(self, name):
        return self.builder.lower(self.builder.field(self.builder.use(self.spec.binding), name))

    def boolean_type(self):
        return self.type_("bool")

    def matrix(self):
        return self._lowered("matrix")

    def function(self, key):
        return self._lowered("fn_" + key)

    def declaration(self, key):
        return self._lowered("decl_" + key)

    def declaration_type(self, key):
        return self._lowered("decl_t_" + key)

    def parameter(self, name):
        return self.builder.use(name)

    def fail(self, index, message):
        return self.builder.call(
            self._lowered("exit"),
            self.builder.module_builder.as_(self.builder.number(index), self.type_(self.spec.exit_arg)),
        )


class TopBody:
    """The module's top, where function and declared types are made."""

    def __init__(self, builder, spec):
        self.builder = builder
        self.spec = spec

    def type_(self, name):
        return self.builder.field(self.builder.use(self.spec.binding), name)

    def boolean_type(self):
        return self.type_("bool")

    def declaration_type(self, key):
        return self.builder.use("decl_t_" + key)


def _decl(builder, out, decl, tb, spec):
    """Binds `decl_t_<key>` to the declaration's type and `decl_<key>` to its op value (a struct's type is bound
    already: declared first)."""
    key = decl.key
    if decl.kind == "struct":
        out.extend(
            spec.struct_impl(builder, key, keys.record_of(builder, [(name, ty(tb)) for name, ty in decl.members]))
        )
        out.append(builder.let("decl_" + key, builder.use("decl_t_" + key)))
    elif decl.kind in ("union", "option"):
        members = list(decl.members) + ([("none", None)] if decl.kind == "option" else [])
        variants = [(name, spec.none_payload(builder) if ty is None else ty(tb)) for name, ty in members]
        out.extend(spec.union(builder, key, variants))
        ctors = [(n, spec.variant(builder, key, n)) for n, _ in variants]
        out.append(
            builder.let("decl_" + key, keys.record_of(builder, [("type", builder.use("decl_t_" + key)), *ctors]))
        )
    elif decl.kind == "interface":
        out.extend(spec.iface(builder, key, [(name, spec.fn_t(builder, [], ty(tb))) for name, ty in decl.members]))
        out.append(
            builder.let(
                "decl_" + key,
                builder.record(*[builder.entry(name, spec.method_ref(builder, key, name)) for name, _ in decl.members]),
            )
        )
    elif decl.kind == "implementation":
        impls = [
            (name, builder.stage(builder.sequence(builder.return_(call(Body(builder, spec))))))
            for name, call in decl.members
        ]
        out.extend(spec.impl(builder, key, decl.interface, decl.inner(tb), impls))
        out.append(builder.let("decl_" + key, builder.record(builder.entry("new", spec.impl_new(builder, key)))))
    else:
        raise AssertionError(decl.kind)


def program(builder, matrix_file, decls, fns, stmts, spec):
    top = []
    top.append(builder.let("matrix", builder.import_local("matrix", matrix_file)))
    top.append(builder.let(spec.binding, builder.import_local(spec.binding, spec.module_file)))
    top.append(builder.let("m", builder.call(builder.field(builder.use(spec.binding), "new"), builder.tuple())))
    top.extend(spec.exit(builder))
    tb = TopBody(builder, spec)
    # Every struct is declared before any declaration is made, so any can name it.
    for decl in decls:
        if decl.kind == "struct":
            top.append(builder.let("decl_t_" + decl.key, spec.struct_declare(builder, decl.key)))
    for decl in decls:
        _decl(builder, top, decl, tb, spec)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for fn in fns:
        params = [ty(tb) for _, ty in fn.parameters]
        ret = tb.type_("void") if fn.return_type is None else fn.return_type(tb)
        top.append(
            builder.let(
                "fn_" + fn.key,
                spec.fn_declare(builder, fn.key, [name for name, _ in fn.parameters], spec.fn_t(builder, params, ret)),
            )
        )
    for fn in fns:
        body = Body(builder, spec)
        staged = builder.stage(builder.sequence(builder.return_(fn.call(body))) if fn.valued else fn.call(body))
        top.append(builder.let("fn_" + fn.key, spec.fn_impl(builder, builder.use("fn_" + fn.key), staged)))
    top.extend(spec.finish(builder, stmts(Body(builder, spec))))
    return top
