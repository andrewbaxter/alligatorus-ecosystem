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

TARGET = "js"

RUN = "run"

TYPES = {
    "int": ["bigint"],
    "uint": [],
    "float": ["number"],
}

# A bigint has no bound.
BITS = {"bigint": None, "number": 64}

# Resources the test's processes hold alone (`at test`).
EXCLUSIVE = []

EXCLUSIONS = {}

CHECK_EXCLUSIONS = {
    ("i3_ushr", "bigint"): "js has no unsigned right shift of a bigint (`>>>` is number-only: a bigint is unbounded)",
}

GAPS = {}


def _type(e, name):
    return e.fld(e.v("js"), name)


class Body:
    """What code staged in the script (the checks and function bodies) sees: module bindings one stage up."""

    def __init__(self, e):
        self.e = e

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def ty(self, name):
        return self.e.lower(_type(self.e, name))

    def bool_t(self):
        return self.e.lower(_type(self.e, "bool"))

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
        return self.e.call(self._lo("exit"), self.e.mb.as_(self.e.n(index), self.ty("number")))


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("js"), "fn"), e.rec(e.p("params", e.tup(*params)), e.p("ret", ret)))


class TopBody:
    """The module's top, where function and declared types are made."""

    def __init__(self, e):
        self.e = e

    def ty(self, name):
        return _type(self.e, name)

    def bool_t(self):
        return _type(self.e, "bool")

    def decl_type(self, key):
        return self.e.v("decl_t_" + key)


def _decl(e, out, decl, tb):
    """Binds `decl_t_<key>` to the declaration's type and `decl_<key>` to its op value (a struct's type is bound
    already: declared first)."""
    key = decl.key
    if decl.kind == "struct":
        # the js.record (declared already) given the fields: a record literal converts to it
        fields = keys.rec_of(e, [(name, ty(tb)) for name, ty in decl.members])
        out.append(
            e.call(
                e.fld(e.v("js"), "record_impl"),
                e.rec(e.p("rec", e.v("decl_t_" + key)), e.p("fields", fields)),
            )
        )
        out.append(e.let("decl_" + key, e.v("decl_t_" + key)))
    elif decl.kind in ("union", "option"):
        # a js.tagged union (an option is the one of `some` and `none`), a variant without a payload taking
        # `undefined` (so its constructor takes `()`); the op value is the type and a constructor per variant
        members = list(decl.members) + ([("none", None)] if decl.kind == "option" else [])
        variants = [(name, _type(e, "undefined") if ty is None else ty(tb)) for name, ty in members]
        out.append(e.let("decl_t_" + key, e.call(e.fld(e.v("js"), "tagged"), keys.rec_of(e, variants))))
        ctors = [
            (
                n,
                e.call(
                    e.fld(e.v("js"), "variant"),
                    e.rec(e.p("ty", e.v("decl_t_" + key)), e.p("key", keys.key_expr(e, n))),
                ),
            )
            for n, _ in variants
        ]
        out.append(e.let("decl_" + key, keys.rec_of(e, [("type", e.v("decl_t_" + key)), *ctors])))
    elif decl.kind == "iface":
        # a js.object with the methods (of no arguments); the op value holds a method reference per method
        # (`S.val((x))` is `x.val()`)
        out.append(e.let("decl_t_" + key, e.call(e.fld(e.v("js"), "object"), e.rec(e.p("name", e.s(key))))))
        methods = e.rec(*[e.p(name, _fn_t(e, [], ty(tb))) for name, ty in decl.members])
        out.append(
            e.call(
                e.fld(e.v("js"), "members"),
                e.rec(e.p("object", e.v("decl_t_" + key)), e.p("fields", e.rec()), e.p("methods", methods)),
            )
        )
        refs = [
            e.p(
                name,
                e.call(
                    e.fld(e.v("js"), "method_ref"), e.rec(e.p("object", e.v("decl_t_" + key)), e.p("name", e.s(name)))
                ),
            )
            for name, _ in decl.members
        ]
        out.append(e.let("decl_" + key, e.rec(*refs)))
    elif decl.kind == "impl":
        # a js.impl of the interface, each method's body the case's method body (over `inner`); the op value holds
        # the constructor
        inner = decl.inner(tb)
        impls = [
            e.p(name, e.rec(e.p("params", e.tup()), e.p("body", e.stage(e.seq(e.ret(call(Body(e))))))))
            for name, call in decl.members
        ]
        out.append(
            e.let(
                "decl_t_" + key,
                e.call(
                    e.fld(e.v("js"), "impl"),
                    e.rec(
                        e.p("name", e.s(key)),
                        e.p("object", e.v("decl_t_" + decl.iface)),
                        e.p("inner", inner),
                        e.p("methods", e.rec(*impls)),
                    ),
                ),
            )
        )
        new = e.call(e.fld(e.v("js"), "impl_new"), e.rec(e.p("ty", e.v("decl_t_" + key))))
        out.append(e.let("decl_" + key, e.rec(e.p("new", new))))
    else:
        raise AssertionError(decl.kind)


def program(e, matrix_file, decls, fns, stmts):
    from .. import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    top = []
    top.append(e.let("matrix", e.import_local("matrix", matrix_file)))
    top.append(e.let("js", e.import_local("js", "js-es2020.atz")))
    top.append(e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())))
    top.append(
        e.let(
            "exit",
            e.call(
                e.fld(e.v("js"), "global_fn"),
                e.rec(e.p("name", e.s("process.exit")), e.p("ty", _fn_t(e, [_type(e, "number")], _type(e, "void")))),
            ),
        )
    )
    tb = TopBody(e)
    # Every struct is declared (a js.record without fields) before any declaration is made, so any can name it.
    for decl in decls:
        if decl.kind == "struct":
            top.append(
                e.let(
                    "decl_t_" + decl.key,
                    e.call(e.fld(e.v("js"), "record_declare"), e.rec(e.p("name", e.s(decl.key)))),
                )
            )
    for decl in decls:
        _decl(e, top, decl, tb)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for fn in fns:
        params = [ty(tb) for _, ty in fn.params]
        ret = _type(e, "void") if fn.ret is None else fn.ret(tb)
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("js"), "func_declare"),
                    e.rec(
                        e.p("name", e.s(fn.key)),
                        e.p("params", e.tup(*[e.s(name) for name, _ in fn.params])),
                        e.p("ty", _fn_t(e, params, ret)),
                    ),
                ),
            )
        )
    for fn in fns:
        body = Body(e)
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("js"), "func_impl"),
                    e.rec(
                        e.p("dep", e.v("fn_" + fn.key)),
                        e.p("body", e.stage(e.seq(e.ret(fn.call(body))) if fn.valued else fn.call(body))),
                    ),
                ),
            )
        )
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts(Body(e)))))))
    top.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json")))))))
    top.append(
        e.ret(
            e.call(
                e.mb.builtin("app"),
                e.rec(
                    e.p("executor", e.opt_some(e.mb.types_string(), e.s("node"))),
                    e.p("bytes", e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                ),
            )
        )
    )
    return top
