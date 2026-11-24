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

    def __init__(self, e, spec):
        self.e = e
        self.spec = spec

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def ty(self, name):
        return self.e.lower(self.e.fld(self.e.v(self.spec.binding), name))

    def bool_t(self):
        return self.ty("bool")

    def matrix(self):
        return self._lo("matrix")

    def fn(self, key):
        return self._lo("fn_" + key)

    def decl(self, key):
        return self._lo("decl_" + key)

    def decl_type(self, key):
        return self._lo("decl_t_" + key)

    def param(self, name):
        return self.e.v(name)

    def fail(self, index, message):
        return self.e.call(
            self._lo("exit"),
            self.e.mb.as_(self.e.n(index), self.ty("int" if self.spec.binding == "java" else "number")),
        )


class TopBody:
    """The module's top, where function and declared types are made."""

    def __init__(self, e, spec):
        self.e = e
        self.spec = spec

    def ty(self, name):
        return self.e.fld(self.e.v(self.spec.binding), name)

    def bool_t(self):
        return self.ty("bool")

    def decl_type(self, key):
        return self.e.v("decl_t_" + key)


def _decl(e, out, decl, tb, spec):
    """Binds `decl_t_<key>` to the declaration's type and `decl_<key>` to its op value (a struct's type is bound
    already: declared first)."""
    key = decl.key
    if decl.kind == "struct":
        out.extend(spec.struct_impl(e, key, keys.rec_of(e, [(name, ty(tb)) for name, ty in decl.members])))
        out.append(e.let("decl_" + key, e.v("decl_t_" + key)))
    elif decl.kind in ("union", "option"):
        members = list(decl.members) + ([("none", None)] if decl.kind == "option" else [])
        variants = [(name, spec.none_payload(e) if ty is None else ty(tb)) for name, ty in members]
        out.extend(spec.union(e, key, variants))
        ctors = [(n, spec.variant(e, key, n)) for n, _ in variants]
        out.append(e.let("decl_" + key, keys.rec_of(e, [("type", e.v("decl_t_" + key)), *ctors])))
    elif decl.kind == "iface":
        out.extend(spec.iface(e, key, [(name, spec.fn_t(e, [], ty(tb))) for name, ty in decl.members]))
        out.append(e.let("decl_" + key, e.rec(*[e.p(name, spec.method_ref(e, key, name)) for name, _ in decl.members])))
    elif decl.kind == "impl":
        impls = [(name, e.stage(e.seq(e.ret(call(Body(e, spec)))))) for name, call in decl.members]
        out.extend(spec.impl(e, key, decl.iface, decl.inner(tb), impls))
        out.append(e.let("decl_" + key, e.rec(e.p("new", spec.impl_new(e, key)))))
    else:
        raise AssertionError(decl.kind)


def program(e, matrix_file, decls, fns, stmts, spec):
    top = []
    top.append(e.let("matrix", e.import_local("matrix", matrix_file)))
    top.append(e.let(spec.binding, e.import_local(spec.binding, spec.module_file)))
    top.append(e.let("m", e.call(e.fld(e.v(spec.binding), "new"), e.tup())))
    top.extend(spec.exit(e))
    tb = TopBody(e, spec)
    # Every struct is declared before any declaration is made, so any can name it.
    for decl in decls:
        if decl.kind == "struct":
            top.append(e.let("decl_t_" + decl.key, spec.struct_declare(e, decl.key)))
    for decl in decls:
        _decl(e, top, decl, tb, spec)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for fn in fns:
        params = [ty(tb) for _, ty in fn.params]
        ret = tb.ty("void") if fn.ret is None else fn.ret(tb)
        top.append(
            e.let(
                "fn_" + fn.key, spec.fn_declare(e, fn.key, [name for name, _ in fn.params], spec.fn_t(e, params, ret))
            )
        )
    for fn in fns:
        body = Body(e, spec)
        staged = e.stage(e.seq(e.ret(fn.call(body))) if fn.valued else fn.call(body))
        top.append(e.let("fn_" + fn.key, spec.fn_impl(e, e.v("fn_" + fn.key), staged)))
    top.extend(spec.finish(e, stmts(Body(e, spec))))
    return top
