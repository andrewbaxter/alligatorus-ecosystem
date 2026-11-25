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
        "exit_argument",
        "none_payload",
        "exit",
        "struct_declare",
        "struct_implementation",
        "union",
        "variant",
        "interface",
        "method_reference",
        "implementation",
        "implementation_new",
        "function_declare",
        "function_implementation",
        "function_type",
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
            self.builder.module_builder.as_(self.builder.number(index), self.type_(self.spec.exit_argument)),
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


def _declaration(builder, out, declaration, top_body, spec):
    """Binds `decl_t_<key>` to the declaration's type and `decl_<key>` to its op value (a struct's type is bound
    already: declared first)."""
    key = declaration.key
    if declaration.kind == "struct":
        out.extend(
            spec.struct_implementation(
                builder,
                key,
                keys.record_of(builder, [(name, type_in(top_body)) for name, type_in in declaration.members]),
            )
        )
        out.append(builder.let("decl_" + key, builder.use("decl_t_" + key)))
    elif declaration.kind in ("union", "option"):
        members = list(declaration.members) + ([("none", None)] if declaration.kind == "option" else [])
        variants = [
            (name, spec.none_payload(builder) if type_in is None else type_in(top_body)) for name, type_in in members
        ]
        out.extend(spec.union(builder, key, variants))
        constructors = [(name, spec.variant(builder, key, name)) for name, _ in variants]
        out.append(
            builder.let("decl_" + key, keys.record_of(builder, [("type", builder.use("decl_t_" + key)), *constructors]))
        )
    elif declaration.kind == "interface":
        out.extend(
            spec.interface(
                builder,
                key,
                [(name, spec.function_type(builder, [], type_in(top_body))) for name, type_in in declaration.members],
            )
        )
        out.append(
            builder.let(
                "decl_" + key,
                builder.record(
                    *[builder.entry(name, spec.method_reference(builder, key, name)) for name, _ in declaration.members]
                ),
            )
        )
    elif declaration.kind == "implementation":
        implementations = [
            (name, builder.stage(builder.sequence(builder.return_(call(Body(builder, spec))))))
            for name, call in declaration.members
        ]
        out.extend(
            spec.implementation(builder, key, declaration.interface, declaration.inner(top_body), implementations)
        )
        out.append(
            builder.let("decl_" + key, builder.record(builder.entry("new", spec.implementation_new(builder, key))))
        )
    else:
        raise AssertionError(declaration.kind)


def program(builder, matrix_file, declarations, functions, statements, spec):
    top = []
    top.append(builder.let("matrix", builder.import_local("matrix", matrix_file)))
    top.append(builder.let(spec.binding, builder.import_local(spec.binding, spec.module_file)))
    top.append(builder.let("m", builder.call(builder.field(builder.use(spec.binding), "new"), builder.tuple())))
    top.extend(spec.exit(builder))
    top_body = TopBody(builder, spec)
    # Every struct is declared before any declaration is made, so any can name it.
    for declaration in declarations:
        if declaration.kind == "struct":
            top.append(builder.let("decl_t_" + declaration.key, spec.struct_declare(builder, declaration.key)))
    for declaration in declarations:
        _declaration(builder, top, declaration, top_body, spec)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for function in functions:
        parameters = [type_in(top_body) for _, type_in in function.parameters]
        return_type = top_body.type_("void") if function.return_type is None else function.return_type(top_body)
        top.append(
            builder.let(
                "fn_" + function.key,
                spec.function_declare(
                    builder,
                    function.key,
                    [name for name, _ in function.parameters],
                    spec.function_type(builder, parameters, return_type),
                ),
            )
        )
    for function in functions:
        body = Body(builder, spec)
        staged = builder.stage(
            builder.sequence(builder.return_(function.call(body))) if function.valued else function.call(body)
        )
        top.append(
            builder.let(
                "fn_" + function.key, spec.function_implementation(builder, builder.use("fn_" + function.key), staged)
            )
        )
    top.extend(spec.finish(builder, statements(Body(builder, spec))))
    return top
