"""The matrix kit of the js target: a case's checks run in the main script, an app `at run` runs with node, and a
failed check exits with its index (1-based, in the order roots.py stages them) through `process.exit`; passing
every check exits 0. js has `bigint` (an integer) and `number` (a float) and no unsigned type. The case's functions
are function dependencies (`func_declare`, then `func_impl`), so their bodies can call each other and themselves."""

TARGET = "js"

RUN = "run"

TYPES = {
    "int": ["bigint"],
    "uint": [],
    "float": ["number"],
}

# A bigint has no bound.
BITS = {"bigint": None}

# Resources the test's processes hold alone (`at test`).
EXCLUSIVE = []

EXCLUSIONS = {}

CHECK_EXCLUSIONS = {
    ("i3_ushr", "bigint"): "js has no unsigned right shift of a bigint (`>>>` is number-only: a bigint is unbounded)",
}

GAPS = {
    "d8": "no option type (see d7)",
    "d9": "no option type (see d7)",
    "o1": "js has object methods but no interfaces",
    "d5": "js has no tuple type (a tuple literal converts to a homogeneous array)",
    "d6": "js unions are untagged unions of member types, without variant constructors",
    "d7": "js has no option type (a union with undefined stands in)",
    "x10": "no tagged union (see d6)",
    "x11": "no tagged union (see d6)",
}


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
        # A function op is the function's value, converted from its declaration (`as` its function type): called
        # through it, and two chosen at run time share that type.
        return self.e.mb.as_(self._lo("fn_" + key), self._lo("fnt_" + key))

    def decl(self, key):
        return self._lo("decl_" + key)

    def decl_type(self, key):
        return self._lo("decl_" + key)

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
        return self.e.v("decl_" + key)


def program(e, matrix_file, decls, fns, stmts):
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
    for decl in decls:
        assert decl.kind == "struct", decl.kind
        top.append(e.let("decl_" + decl.key, e.call(e.fld(e.v("js"), "object"), e.rec(e.p("name", e.s(decl.key))))))
        fields = e.rec(*[e.p(name, ty(tb)) for name, ty in decl.members])
        top.append(
            e.call(
                e.fld(e.v("js"), "members"),
                e.rec(e.p("object", e.v("decl_" + decl.key)), e.p("fields", fields), e.p("methods", e.rec())),
            )
        )
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for fn in fns:
        params = [ty(tb) for _, ty in fn.params]
        ret = _type(e, "void") if fn.ret is None else fn.ret(tb)
        top.append(e.let("fnt_" + fn.key, _fn_t(e, params, ret)))
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("js"), "func_declare"),
                    e.rec(
                        e.p("name", e.s(fn.key)),
                        e.p("params", e.tup(*[e.s(name) for name, _ in fn.params])),
                        e.p("ty", e.v("fnt_" + fn.key)),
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
    top.append(e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts(Body(e))))))
    top.append(e.let("out", e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json"))))))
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
