"""The matrix kit of the glsl target: a case's checks run in a fragment shader's `main`, drawn on one pixel by a
node app (webgl_runner.js) in headless chromium's WebGL2. The pixel starts green; a failed check makes it red with
the check's index (1-based, in the order roots.py stages them) and returns, and the app exits with that index (0
when green). A struct is a `glsl.struct` (declared in the shader on first use); GLSL ES has no unions, options,
interfaces, function values or recursion, so the cases needing them are exclusions."""

import pathlib

from . import keys

# The label of the shader's `main` body, which a failed check leaves.
MAIN = "shader"

_PRIMITIVES = ["int", "uint", "float", "bool", "void", "vec4"]

_RUNNER = (pathlib.Path(__file__).parent / "webgl_runner.js").read_text()


class Body:
    """What code staged in the shader's functions sees: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lowered(self, name):
        return self.builder.lower(self.builder.use(name))

    def type_(self, name):
        return self._lowered("type_" + name)

    def boolean_type(self):
        return self._lowered("type_bool")

    def matrix(self):
        return self._lowered("matrix")

    def function(self, key):
        return self._lowered("function_" + key)

    def declaration(self, key):
        return self._lowered("declaration_" + key)

    def declaration_type(self, key):
        return self._lowered("declaration_type_" + key)

    def parameter(self, name):
        return self.builder.use(name)

    def color(self, red, green):
        builder = self.builder
        return builder.module_builder.set(
            self._lowered("color"),
            builder.module_builder.as_(
                builder.tuple(builder.number(red), builder.number(green), builder.number(0), builder.number(1)),
                self.type_("vec4"),
            ),
        )

    def operands(self, name, record):
        """The statements naming the operand record `record()` the checks share, and a function making a use of it:
        none here, the record is made at each use (target code holds no operand values)."""
        return [], record

    def fail(self, index, message):
        return self.builder.sequence(self.color(index / 255, 0), self.builder.module_builder.return_label(MAIN))


class SetupBody:
    """The setup block's own bindings, where function types are made."""

    def __init__(self, builder):
        self.builder = builder

    def type_(self, name):
        return self.builder.use("type_" + name)

    def boolean_type(self):
        return self.builder.use("type_bool")

    def declaration_type(self, key):
        return self.builder.use("declaration_type_" + key)


def program(builder, matrix_file, declarations, functions, statements):
    setup = [
        builder.let("glsl", builder.import_local("glsl", "glsl_es_3_00.atz")),
        builder.let("fragment_shader", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())),
    ]
    for primitive_name in _PRIMITIVES:
        setup.append(builder.let("type_" + primitive_name, builder.field(builder.use("glsl"), primitive_name)))

    def function_type(parameters, return_type):
        return builder.call(
            builder.field(builder.use("glsl"), "function"),
            builder.record(
                builder.entry("parameters", builder.list_new(builder.module_builder.eval_type(), *parameters)),
                builder.entry("return_type", return_type),
            ),
        )

    setup_body = SetupBody(builder)
    # A struct is a glsl struct type (a record literal converts to it); its operand value is the type. The declarations
    # are in definition order, so a nested struct's fields name the ones made before it.
    for declaration in declarations:
        assert declaration.kind == "struct", declaration.kind
        fields = keys.record_of(builder, [(name, type_in(setup_body)) for name, type_in in declaration.members])
        setup.append(
            builder.let(
                "declaration_type_" + declaration.key,
                builder.call(
                    builder.field(builder.use("glsl"), "struct"),
                    builder.record(
                        builder.entry("name", builder.string(declaration.key)), builder.entry("fields", fields)
                    ),
                ),
            )
        )
        setup.append(builder.let("declaration_" + declaration.key, builder.use("declaration_type_" + declaration.key)))
    setup.append(builder.let("main_type", function_type([], builder.use("type_void"))))
    for function in functions:
        return_type = builder.use("type_void") if function.return_type is None else function.return_type(setup_body)
        setup.append(
            builder.let(
                "function_type_" + function.key,
                function_type([type_in(setup_body) for _, type_in in function.parameters], return_type),
            )
        )
    exported = (
        ["fragment_shader", "main_type"]
        + ["type_" + primitive_name for primitive_name in _PRIMITIVES]
        + ["function_type_" + function.key for function in functions]
    )
    exported += [
        name
        for declaration in declarations
        for name in ["declaration_" + declaration.key, "declaration_type_" + declaration.key]
    ]
    setup.append(builder.return_(builder.record(*[builder.entry(name, builder.use(name)) for name in exported])))

    top = [
        builder.let("matrix", builder.import_local("matrix", matrix_file)),
        builder.let("glsl", builder.import_local("glsl", "glsl_es_3_00.atz")),
    ]
    top.append(builder.let("setup", builder.lower(builder.module_builder.sequence(setup))))
    for name in exported:
        top.append(builder.let(name, builder.field(builder.use("setup"), name)))
    top.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("glsl"), "out_function"),
                builder.record(
                    builder.entry("module", builder.use("fragment_shader")),
                    builder.entry("name", builder.string("color")),
                    builder.entry("type", builder.use("type_vec4")),
                ),
            ),
        )
    )
    body = Body(builder)
    for function in functions:
        code = builder.sequence(builder.return_(function.call(body))) if function.valued else function.call(body)
        top.append(
            builder.let(
                "function_" + function.key,
                builder.call(
                    builder.field(builder.use("glsl"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("fragment_shader")),
                        builder.entry("name", builder.string(function.key)),
                        builder.entry(
                            "parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])
                        ),
                        builder.entry("type", builder.use("function_type_" + function.key)),
                        builder.entry("body", builder.stage(code)),
                    ),
                ),
            )
        )
    top.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_function"),
            builder.record(
                builder.entry("module", builder.use("fragment_shader")),
                builder.entry("name", builder.string("main")),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", builder.use("main_type")),
                builder.entry(
                    "body",
                    builder.stage(
                        builder.module_builder.labeled(MAIN, builder.sequence(body.color(0, 1), *statements(body)))
                    ),
                ),
            ),
        )
    )
    script = builder.concatenate(
        builder.string("const FS = String.raw`"),
        builder.field(builder.call_method_no_argument(builder.use("fragment_shader"), "render"), "glsl"),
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
