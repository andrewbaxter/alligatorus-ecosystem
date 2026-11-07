"""The matrix kit of the glsl target: a case's checks run in a fragment shader's `main`, drawn on one pixel by a
node app (webgl_runner.js) in headless chromium's WebGL2. The pixel starts green; a failed check makes it red with
the check's index (1-based, in the order roots.py stages them) and returns, and the app exits with that index (0
when green). glsl has no structs, unions, options or interfaces the kit can declare (gaps), and GLSL ES forbids
recursion and function values (exclusions)."""

import pathlib

TARGET = "glsl"

RUN = "run"

TYPES = {
    "int": ["int"],
    "uint": ["uint"],
    "float": ["float"],
}

BITS = {"int": 32, "uint": 32}

# The app spawns chromium, which the tests share one at a time.
EXCLUSIVE = ["chromium"]

EXCLUSIONS = {
    "f3": "GLSL ES forbids recursion",
    "f4": "GLSL ES forbids recursion",
    "f5": "GLSL ES has no function values",
}

CHECK_EXCLUSIONS = {}

_NO_STRUCT = "the glsl target has no user struct types"
_NO_UNION = "the glsl target has no unions"

GAPS = {
    "d8": "the glsl target has no user struct types",
    "d9": "the glsl target has no user struct types",
    "d1": _NO_STRUCT,
    "d2": _NO_STRUCT,
    "d3": _NO_STRUCT,
    "d4": _NO_STRUCT,
    "d6": _NO_UNION,
    "d7": "the glsl target has no option type",
    "o1": "the glsl target has no interfaces",
    "x8": _NO_STRUCT,
    "x9": _NO_STRUCT,
    "x10": _NO_UNION,
    "x11": _NO_UNION,
}

# The label of the shader's `main` body, which a failed check leaves.
MAIN = "shader"

_PRIMS = ["int", "uint", "float", "bool", "void", "vec4"]

_RUNNER = (pathlib.Path(__file__).parent / "webgl_runner.js").read_text()


class Body:
    """What code staged in the shader's functions sees: module bindings one stage up."""

    def __init__(self, e):
        self.e = e

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def ty(self, name):
        return self._lo("t_" + name)

    def bool_t(self):
        return self._lo("t_bool")

    def matrix(self):
        return self._lo("matrix")

    def fn(self, key):
        return self._lo("fn_" + key)

    def param(self, name):
        return self.e.v(name)

    def color(self, r, g):
        e = self.e
        return e.mb.set(self._lo("color"), e.mb.as_(e.tup(e.n(r), e.n(g), e.n(0), e.n(1)), self.ty("vec4")))

    def fail(self, index, message):
        return self.e.seq(self.color(index / 255, 0), self.e.mb.return_label(MAIN))


class SetupBody:
    """The setup block's own bindings, where function types are made."""

    def __init__(self, e):
        self.e = e

    def ty(self, name):
        return self.e.v("t_" + name)

    def bool_t(self):
        return self.e.v("t_bool")


def program(e, matrix_file, decls, fns, stmts):
    assert not decls, "the glsl kit declares no types"
    setup = [
        e.let("glsl", e.import_local("glsl", "glsl-es-3.00.atz")),
        e.let("fs", e.call(e.fld(e.v("glsl"), "new"), e.tup())),
    ]
    for p_ in _PRIMS:
        setup.append(e.let("t_" + p_, e.fld(e.v("glsl"), p_)))

    def fn_t(params, ret):
        return e.call(
            e.fld(e.v("glsl"), "fn"), e.rec(e.p("params", e.list_new(e.mb.eval_type(), *params)), e.p("ret", ret))
        )

    sb = SetupBody(e)
    setup.append(e.let("main_t", fn_t([], e.v("t_void"))))
    for fn in fns:
        ret = e.v("t_void") if fn.ret is None else fn.ret(sb)
        setup.append(e.let("fn_t_" + fn.key, fn_t([ty(sb) for _, ty in fn.params], ret)))
    exported = ["fs", "main_t"] + ["t_" + p_ for p_ in _PRIMS] + ["fn_t_" + fn.key for fn in fns]
    setup.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported])))

    top = [
        e.let("matrix", e.import_local("matrix", matrix_file)),
        e.let("glsl", e.import_local("glsl", "glsl-es-3.00.atz")),
    ]
    top.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in exported:
        top.append(e.let(n, e.fld(e.v("k"), n)))
    top.append(
        e.let(
            "color",
            e.call(
                e.fld(e.v("glsl"), "out_fn"),
                e.rec(e.p("mod", e.v("fs")), e.p("name", e.s("color")), e.p("ty", e.v("t_vec4"))),
            ),
        )
    )
    body = Body(e)
    for fn in fns:
        code = e.seq(e.ret(fn.call(body))) if fn.valued else fn.call(body)
        top.append(
            e.let(
                "fn_" + fn.key,
                e.call(
                    e.fld(e.v("glsl"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("fs")),
                        e.p("name", e.s(fn.key)),
                        e.p("params", e.tup(*[e.s(name) for name, _ in fn.params])),
                        e.p("ty", e.v("fn_t_" + fn.key)),
                        e.p("body", e.stage(code)),
                    ),
                ),
            )
        )
    top.append(
        e.call(
            e.fld(e.v("glsl"), "export_fn"),
            e.rec(
                e.p("mod", e.v("fs")),
                e.p("name", e.s("main")),
                e.p("params", e.tup()),
                e.p("ty", e.v("main_t")),
                e.p("body", e.stage(e.mb.labeled(MAIN, e.seq(body.color(0, 1), *stmts(body))))),
            ),
        )
    )
    script = e.cat(e.s("const FS = String.raw`"), e.fld(e.call_m0(e.v("fs"), "render"), "glsl"), e.s("`;\n" + _RUNNER))
    top.append(
        e.ret(
            e.call(
                e.mb.builtin("app"),
                e.rec(
                    e.p("executor", e.opt_some(e.mb.types_string(), e.s("node"))),
                    e.p("bytes", e.call(e.mb.eval_str_utf8(), script)),
                ),
            )
        )
    )
    return top
