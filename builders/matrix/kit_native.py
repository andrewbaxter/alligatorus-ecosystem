"""What the wat and llvm matrix kits share: both build an app module whose entry function runs the checks, with
the types, function types and declared types made in a setup block one stage below the module (as their app
builders do) and the functions declared, then implemented, at the module's top. A struct is the target's record
(`lib.record`), a union a union-<target>.atz union, an option an option-<target>.atz option (the target's libraries,
`Native.libraries`). An implementation is a named record (`lib.record_declare`) holding its `inner` value, with a
constructor function (`A.new(v)`) and a function per method over the record; an interface an iface-tagged-<target>.atz
interface over its implementations (`S.m((x))` its method reference), declared at the top once the implementations' functions exist (so the setup block's function
types can't name an interface). `Native` holds what differs."""

from collections import namedtuple

from . import keys

# `lib`: the target module's file; `mod`: its module value's binding; `entry`: the entry function's name, `entry_ret`
# its return prim; `prims`: every prim the kit binds; `libraries`: the module file of each declaration kind a library
# provides (`option`, `union`, `iface`: `LIBRARY_KINDS`; a kit without libraries excludes the cases declaring them);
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
        "libraries",
        "fail",
        "exit_ok",
        "imports",
        "finish",
    ],
)


# The cases a native kit excludes: a record holds its fields by value, so one holding an option of itself (or of a
# record holding it) would be infinite.
HEAP = "recursive data types need heap allocation; the native targets express by-value data"

# The declaration kinds a library provides (`Native.libraries`).
LIBRARY_KINDS = ("option", "union", "iface")


def library_exclusions(cases, reason):
    """The exclusions (case id -> `reason`) of a kit without libraries: the cases declaring a library kind."""
    return {case.id: reason for case in cases if any(d.kind in LIBRARY_KINDS for d in case.decls)}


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
        return self._lo("fn_" + key)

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


def _decl(e, native, out, decl, decls, body):
    key = decl.key
    if decl.kind == "struct":
        # the target's record (a named aggregate value, made by casting a record literal: `{x: .., y: ..} as P`)
        fields = keys.rec_of(e, [(name, ty(body)) for name, ty in decl.members])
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
        out.append(
            e.let(
                "union_d_" + key, e.call(e.fld(e.v("union"), "declare"), e.tup(*[keys.key_expr(e, n) for n in names]))
            )
        )
        payloads = keys.rec_of(
            e, [(n, e.fld(e.v("lib"), "unit") if ty is None else ty(body)) for n, ty in decl.members]
        )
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
        ctors = [(n, e.call_m(e.fld(e.v("union_" + key), "make"), "get", keys.key_expr(e, n))) for n in names]
        out.append(e.let("decl_" + key, keys.rec_of(e, [("type", e.v("decl_t_" + key)), *ctors])))
    elif decl.kind == "impl":
        # a named record (two implementations over the same inner type stay distinct types) holding `inner`, and
        # the types of its constructor and of its methods' functions (over the record)
        out.append(e.let("decl_t_" + key, e.call(e.fld(e.v("lib"), "record_declare"), e.s(key))))
        out.append(
            e.call(
                e.fld(e.v("lib"), "record_impl"),
                e.rec(e.p("rec", e.v("decl_t_" + key)), e.p("fields", e.rec(e.p("inner", decl.inner(body))))),
            )
        )
        out.append(e.let("fn_t_new_" + key, _fn_t(e, [decl.inner(body)], e.v("decl_t_" + key))))
        for name, ret in _impl_methods(decl, decls):
            out.append(e.let("fn_t_" + key + "_" + name, _fn_t(e, [e.v("decl_t_" + key)], ret(body))))
    elif decl.kind != "iface":
        raise AssertionError(decl.kind)


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("lib"), "fn"), e.rec(e.p("params", e.tup(*params)), e.p("ret", ret)))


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


def _func(e, kind, *fields):
    return e.call(e.fld(e.v("lib"), "func_" + kind), e.rec(*fields))


def _impls_top(e, top, decls, body):
    """The implementations' functions (declared and implemented), then each interface over them: `decl_t_<S>` the
    interface type, `decl_<S>` its method references by name, `decl_<A>` an implementation's constructor."""
    for impl in [d for d in decls if d.kind == "impl"]:
        key = impl.key
        new = "fn_new_" + key
        top.append(
            e.let(
                new,
                _func(
                    e,
                    "declare",
                    e.p("name", e.s(key + "_new")),
                    e.p("params", e.tup(e.s("inner"))),
                    e.p("ty", e.v("fn_t_new_" + key)),
                ),
            )
        )
        record = e.mb.as_(e.rec(e.p("inner", e.v("inner"))), e.lower(e.v("decl_t_" + key)))
        top.append(e.let(new, _func(e, "impl", e.p("dep", e.v(new)), e.p("body", e.stage(e.seq(e.ret(record)))))))
        for name, call in impl.members:
            fkey = "fn_" + key + "_" + name
            top.append(
                e.let(
                    fkey,
                    _func(
                        e,
                        "declare",
                        e.p("name", e.s(key + "_" + name)),
                        e.p("params", e.tup(e.s("self"))),
                        e.p("ty", e.v("fn_t_" + key + "_" + name)),
                    ),
                )
            )
            code = e.seq(e.let("inner", e.fld(e.v("self"), "inner")), e.ret(call(body)))
            top.append(e.let(fkey, _func(e, "impl", e.p("dep", e.v(fkey)), e.p("body", e.stage(code)))))
        top.append(e.let("decl_" + key, e.rec(e.p("new", e.v(new)))))
    for iface in [d for d in decls if d.kind == "iface"]:
        key = iface.key
        impls = [d for d in decls if d.kind == "impl" and d.iface == key]
        impl_recs = [
            e.p(
                d.key,
                e.rec(
                    e.p("self", e.v("decl_t_" + d.key)),
                    e.p("methods", e.rec(*[e.p(name, e.v("fn_" + d.key + "_" + name)) for name, _ in d.members])),
                ),
            )
            for d in impls
        ]
        sb = SetupBody(e)
        methods = e.rec(*[e.p(name, ret(sb)) for name, ret in iface.members])
        top.append(
            e.let(
                "iface_" + key,
                e.call(
                    e.fld(e.v("iface"), "declare"),
                    e.rec(e.p("methods", methods), e.p("impls", e.rec(*impl_recs))),
                ),
            )
        )
        top.append(e.let("decl_t_" + key, e.fld(e.v("iface_" + key), "type")))
        refs = [
            e.p(name, e.call_m(e.fld(e.v("iface_" + key), "methods"), "get", e.s(name))) for name, _ in iface.members
        ]
        top.append(e.let("decl_" + key, e.rec(*refs)))


def program(native, e, matrix_file, decls, fns, stmts):
    lib = native.lib
    setup = [e.let("lib", e.import_local("lib", lib))]
    if any(d.kind == "option" for d in decls):
        setup.append(e.let("option", e.import_local("option", native.libraries["option"])))
    if any(d.kind == "union" for d in decls):
        setup.append(e.let("union", e.import_local("union", native.libraries["union"])))
    setup.append(e.let(native.mod, e.call(e.fld(e.v("lib"), "new"), e.tup())))
    for p_ in native.prims:
        setup.append(e.let("t_" + p_, e.fld(e.v("lib"), p_)))
    sb = SetupBody(e)
    for decl in decls:
        _decl(e, native, setup, decl, decls, sb)

    setup.append(e.let("entry_fn_t", _fn_t(e, [], e.v("t_" + native.entry_ret))))
    for fn in fns:
        ret = e.v("t_void") if fn.ret is None else fn.ret(sb)
        setup.append(e.let("fn_t_" + fn.key, _fn_t(e, [ty(sb) for _, ty in fn.params], ret)))
    exported = [native.mod, "entry_fn_t"] + ["t_" + p_ for p_ in native.prims]
    exported += ["fn_t_" + fn.key for fn in fns]
    exported += [n for decl in decls for n in _setup_exports(decl, decls)]
    setup.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported])))

    top = [e.let("matrix", e.import_local("matrix", matrix_file)), e.let("lib", e.import_local("lib", lib))]
    native.imports(e, top)
    if any(d.kind == "iface" for d in decls):
        top.append(e.let("iface", e.import_local("iface", native.libraries["iface"])))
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
    _impls_top(e, top, decls, body)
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
