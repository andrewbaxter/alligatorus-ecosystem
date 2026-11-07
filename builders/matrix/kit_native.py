"""What the wat and llvm matrix kits share: both build an app module whose entry function runs the checks, with
the types, function types and declared types made in a setup block one stage below the module (as their app
builders do) and the functions declared, then implemented, at the module's top. A struct is the target's record
(`lib.record`), a union a union.atz union, an option an option.atz option. `Native` holds what differs."""

from collections import namedtuple

# `lib`: the target module's file; `mod`: its module value's binding; `entry`: the entry function's name, `entry_ret`
# its return prim; `prims`: every prim the kit binds; `option_file`, `union_file`: the option and union modules;
# `fail(e, body, index)`: the failure report; `exit_ok(e, body)`: the entry's last statements; `imports(e, top)`:
# module-level imports and host functions; `finish(e)`: the module's last expression.
Native = namedtuple(
    "Native",
    [
        "lib",
        "mod",
        "entry",
        "entry_ret",
        "prims",
        "option_file",
        "union_file",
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

    def __init__(self, e, native):
        self.e = e
        self.native = native

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def ty(self, name):
        return self._lo("t_" + name)

    def bool_t(self):
        return self._lo("t_i1")

    def matrix(self):
        return self._lo("matrix")

    def fn(self, key):
        # A function value is the function's reference (`fn_ref`): called through it, and one chosen at run time
        # (F5) is a reference of the same function type.
        return self.e.call(self._lo("fn_ref"), self._lo("fn_" + key))

    def decl(self, key):
        return self._lo("decl_" + key)

    def decl_type(self, key):
        return self._lo("decl_t_" + key)

    def param(self, name):
        return self.e.v(name)

    def fail(self, index, message):
        return self.native.fail(self.e, self, index)


class SetupBody:
    """The setup block's own bindings: where function and declared types are made."""

    def __init__(self, e):
        self.e = e

    def ty(self, name):
        return self.e.v("t_" + name)

    def bool_t(self):
        return self.e.v("t_i1")

    def decl_type(self, key):
        return self.e.v("decl_t_" + key)


def _decl(e, native, out, decl, body):
    key = decl.key
    if decl.kind == "struct":
        # the target's record (a named aggregate value, made by casting a record literal: `{x: .., y: ..} as P`)
        fields = e.rec(*[e.p(name, ty(body)) for name, ty in decl.members])
        out.append(e.let("decl_t_" + key, e.call(e.fld(e.v("lib"), "record"), fields)))
        out.append(e.let("decl_" + key, e.v("decl_t_" + key)))
    elif decl.kind == "option":
        ((_, ty),) = decl.members
        out.append(e.let("decl_" + key, e.call(e.fld(e.v("option"), "type"), ty(body))))
        out.append(e.let("decl_t_" + key, e.fld(e.v("decl_" + key), "type")))
    elif decl.kind == "union":
        # union.atz: declared over the variant names, then given the payloads (the target's unit for a variant
        # without one); the declaration's op value names each constructor (`U.num(7)`) and the `type`.
        names = [name for name, _ in decl.members]
        out.append(e.let("union_d_" + key, e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(n) for n in names]))))
        payloads = e.rec(*[e.p(n, e.fld(e.v("lib"), "unit") if ty is None else ty(body)) for n, ty in decl.members])
        out.append(
            e.let(
                "union_" + key,
                e.call(
                    e.fld(e.v("union"), "impl"),
                    e.rec(e.p("union", e.fld(e.v("union_d_" + key), "raw")), e.p("payloads", payloads)),
                ),
            )
        )
        out.append(e.let("decl_t_" + key, e.fld(e.v("union_" + key), "type")))
        ctors = [e.p(n, e.call_m(e.fld(e.v("union_" + key), "make"), "get", e.s(n))) for n in names]
        out.append(e.let("decl_" + key, e.rec(e.p("type", e.v("decl_t_" + key)), *ctors)))
    else:
        raise AssertionError(decl.kind)


def program(native, e, matrix_file, decls, fns, stmts):
    lib = native.lib
    setup = [e.let("lib", e.import_local("lib", lib))]
    if any(d.kind == "option" for d in decls):
        setup.append(e.let("option", e.import_local("option", native.option_file)))
    if any(d.kind == "union" for d in decls):
        setup.append(e.let("union", e.import_local("union", native.union_file)))
    setup.append(e.let(native.mod, e.call(e.fld(e.v("lib"), "new"), e.tup())))
    for p_ in native.prims:
        setup.append(e.let("t_" + p_, e.fld(e.v("lib"), p_)))
    sb = SetupBody(e)
    for decl in decls:
        _decl(e, native, setup, decl, sb)

    def fn_t(params, ret):
        return e.call(e.fld(e.v("lib"), "fn"), e.rec(e.p("params", e.tup(*params)), e.p("ret", ret)))

    setup.append(e.let("entry_fn_t", fn_t([], e.v("t_" + native.entry_ret))))
    for fn in fns:
        ret = e.v("t_void") if fn.ret is None else fn.ret(sb)
        setup.append(e.let("fn_t_" + fn.key, fn_t([ty(sb) for _, ty in fn.params], ret)))
    exported = [native.mod, "entry_fn_t"] + ["t_" + p_ for p_ in native.prims]
    exported += ["fn_t_" + fn.key for fn in fns]
    exported += [n + decl.key for decl in decls for n in ["decl_", "decl_t_"]]
    setup.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported])))

    top = [e.let("matrix", e.import_local("matrix", matrix_file)), e.let("lib", e.import_local("lib", lib))]
    top.append(e.let("fn_ref", e.fld(e.v("lib"), "fn_ref")))
    native.imports(e, top)
    top.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in exported:
        top.append(e.let(n, e.fld(e.v("k"), n)))
    # Every function is declared before any body, so a body may call any of them (itself included).
    for fn in fns:
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("lib"), "func_declare"),
                    e.rec(
                        e.p("name", e.s(fn.key)),
                        e.p("params", e.tup(*[e.s(name) for name, _ in fn.params])),
                        e.p("ty", e.v("fn_t_" + fn.key)),
                    ),
                ),
            )
        )
    body = Body(e, native)
    for fn in fns:
        code = e.seq(e.ret(fn.call(body))) if fn.valued else fn.call(body)
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("lib"), "func_impl"),
                    e.rec(e.p("dep", e.v("fn_" + fn.key)), e.p("body", e.stage(code))),
                ),
            )
        )
    top.append(
        e.call(
            e.fld(e.v("lib"), "export_fn"),
            e.rec(
                e.p("mod", e.v(native.mod)),
                e.p("name", e.s(native.entry)),
                e.p("params", e.tup()),
                e.p("ty", e.v("entry_fn_t")),
                e.p("body", e.stage(e.seq(*stmts(body), *native.exit_ok(e, body)))),
            ),
        )
    )
    top.append(native.finish(e))
    return top
