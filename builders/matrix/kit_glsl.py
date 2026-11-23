"""The matrix kit of the glsl target: a case's checks run in a fragment shader's `main`, drawn on one pixel by a
node app (webgl_runner.js) in headless chromium's WebGL2. The pixel starts green; a failed check makes it red with
the check's index (1-based, in the order roots.py stages them) and returns, and the app exits with that index (0
when green). A struct is a `glsl.struct` (declared in the shader on first use); GLSL ES has no unions, options,
interfaces, function values or recursion, so the cases needing them are exclusions."""

import pathlib

from . import keys

# The label of the shader's `main` body, which a failed check leaves.
MAIN = "shader"

_PRIMS = ["int", "uint", "float", "bool", "void", "vec4"]

_RUNNER = (pathlib.Path(__file__).parent / "webgl_runner.js").read_text()


class Body:
    """What code staged in the shader's functions sees: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def ty(self, name):
        return self._lo("t_" + name)

    def bool_t(self):
        return self._lo("t_bool")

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

    def color(self, r, g):
        builder = self.builder
        return builder.module_builder.set(
            self._lo("color"),
            builder.module_builder.as_(
                builder.tuple(builder.number(r), builder.number(g), builder.number(0), builder.number(1)),
                self.ty("vec4"),
            ),
        )

    def fail(self, index, message):
        return self.builder.sequence(self.color(index / 255, 0), self.builder.module_builder.return_label(MAIN))


class SetupBody:
    """The setup block's own bindings, where function types are made."""

    def __init__(self, builder):
        self.builder = builder

    def ty(self, name):
        return self.builder.use("t_" + name)

    def bool_t(self):
        return self.builder.use("t_bool")

    def decl_type(self, key):
        return self.builder.use("decl_t_" + key)


def program(builder, matrix_file, decls, fns, stmts):
    setup = [
        builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")),
        builder.let("fs", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())),
    ]
    for p_ in _PRIMS:
        setup.append(builder.let("t_" + p_, builder.field(builder.use("glsl"), p_)))

    def fn_t(params, ret):
        return builder.call(
            builder.field(builder.use("glsl"), "fn"),
            builder.record(
                builder.entry("params", builder.list_new(builder.module_builder.eval_type(), *params)),
                builder.entry("ret", ret),
            ),
        )

    sb = SetupBody(builder)
    # A struct is a glsl struct type (a record literal converts to it); its op value is the type. The declarations
    # are in definition order, so a nested struct's fields name the ones made before it.
    for decl in decls:
        assert decl.kind == "struct", decl.kind
        fields = keys.rec_of(builder, [(name, ty(sb)) for name, ty in decl.members])
        setup.append(
            builder.let(
                "decl_t_" + decl.key,
                builder.call(
                    builder.field(builder.use("glsl"), "struct"),
                    builder.record(builder.entry("name", builder.string(decl.key)), builder.entry("fields", fields)),
                ),
            )
        )
        setup.append(builder.let("decl_" + decl.key, builder.use("decl_t_" + decl.key)))
    setup.append(builder.let("main_t", fn_t([], builder.use("t_void"))))
    for fn in fns:
        ret = builder.use("t_void") if fn.ret is None else fn.ret(sb)
        setup.append(builder.let("fn_t_" + fn.key, fn_t([ty(sb) for _, ty in fn.params], ret)))
    exported = ["fs", "main_t"] + ["t_" + p_ for p_ in _PRIMS] + ["fn_t_" + fn.key for fn in fns]
    exported += [n for decl in decls for n in ["decl_" + decl.key, "decl_t_" + decl.key]]
    setup.append(builder.return_(builder.record(*[builder.entry(n, builder.use(n)) for n in exported])))

    top = [
        builder.let("matrix", builder.import_local("matrix", matrix_file)),
        builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")),
    ]
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(setup))))
    for n in exported:
        top.append(builder.let(n, builder.field(builder.use("k"), n)))
    top.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("glsl"), "out_fn"),
                builder.record(
                    builder.entry("mod", builder.use("fs")),
                    builder.entry("name", builder.string("color")),
                    builder.entry("ty", builder.use("t_vec4")),
                ),
            ),
        )
    )
    body = Body(builder)
    for fn in fns:
        code = builder.sequence(builder.return_(fn.call(body))) if fn.valued else fn.call(body)
        top.append(
            builder.let(
                "fn_" + fn.key,
                builder.call(
                    builder.field(builder.use("glsl"), "func_fn"),
                    builder.record(
                        builder.entry("mod", builder.use("fs")),
                        builder.entry("name", builder.string(fn.key)),
                        builder.entry("params", builder.tuple(*[builder.string(name) for name, _ in fn.params])),
                        builder.entry("ty", builder.use("fn_t_" + fn.key)),
                        builder.entry("body", builder.stage(code)),
                    ),
                ),
            )
        )
    top.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_fn"),
            builder.record(
                builder.entry("mod", builder.use("fs")),
                builder.entry("name", builder.string("main")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", builder.use("main_t")),
                builder.entry(
                    "body",
                    builder.stage(
                        builder.module_builder.labeled(MAIN, builder.sequence(body.color(0, 1), *stmts(body)))
                    ),
                ),
            ),
        )
    )
    script = builder.concatenate(
        builder.string("const FS = String.raw`"),
        builder.field(builder.call_method_no_argument(builder.use("fs"), "render"), "glsl"),
        builder.string("`;\n" + _RUNNER),
    )
    top.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    builder.entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    builder.entry("bytes", builder.call(builder.module_builder.eval_str_utf8(), script)),
                ),
            )
        )
    )
    return top
