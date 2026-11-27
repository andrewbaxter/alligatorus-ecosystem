"""The target functions of the inarybay crate's ported format and network tests (inarybay_formats_test.py,
inarybay_network_test.py): the crate's `quote!` closures as target functions in the generator's calling convention
(inarybay_dynamic.py), and the test modules' shared shape."""

from ..source_builder import entry
from ..target_builder import set_function
from .inarybay_check import Vectors
from .inarybay_shorthands import Library


class Functions:
    """A test's target functions, defined in the setup block's own definition set (`definer`), bound as
    `function_<name>` (`qualifier` qualifies their names); `names` maps the names the schemas use to them."""

    def __init__(self, builder, qualifier):
        self.builder = builder
        self.qualifier = qualifier
        self.library = Library(builder, qualifier, qualifier)
        self.statements = []
        self.names = {}
        # functions over a schema's model types: declared with the others, implemented once the schema's graph
        # (`graph_<schema>`) is built (`late`, by schema)
        self.declarations = []
        self.late = {}

    def context_type(self):
        return self.builder.field(self.builder.use("inarybay_dynamic"), "node_context", "type")

    def error_type(self):
        return self.builder.field(self.builder.use("inarybay_dynamic"), "error", "type")

    def throw(self, detail):
        """In a body: the codec's `custom` error at the context's node and offset (`arg.ctx`)."""
        builder = self.builder
        context = builder.field(builder.use("arg"), "node_context")
        offset = builder.if_else(
            builder.field(context, "writing"),
            builder.call_method(
                builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()),
                "none",
                builder.tuple(),
            ),
            builder.call_method(
                builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()),
                "some",
                builder.field(context, "offset"),
            ),
        )
        return builder.module_builder.throw_(
            builder.call(
                builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "custom")),
                builder.record(
                    entry("node", builder.field(context, "node")),
                    entry("offset", offset),
                    entry("detail", builder.string_constant(detail)),
                ),
            )
        )

    def function(self, name, argument_fields, result, body_):
        builder = self.builder
        set_function(
            builder,
            self.statements,
            self.qualifier,
            "function_" + name,
            builder.record(entry("node_context", self.context_type()), *argument_fields),
            result,
            body_,
            self.error_type(),
        )
        self.names[name] = builder.use("function_" + name)

    def plain(self, name, argument_type, result, body_):
        """A helper function the others call (lowered: `self.call`), not throwing."""
        set_function(self.builder, self.statements, self.qualifier, "function_" + name, argument_type, result, body_)

    def call(self, name, *arguments):
        """In a body: a call of the function `name` (several arguments are a tuple)."""
        return self.library.call("function_" + name, *arguments)

    def late_function(self, schema, name, argument_fields, result, body_):
        """`function` over the types of `schema`'s model (`argument_fields` may name `graph_<schema>` and its
        handles)."""
        builder = self.builder
        self.declarations.append(
            builder.let(
                "function_" + name + "_definition",
                builder.define_function(builder.use("definer"), self.qualifier + ".function_" + name),
            )
        )
        self.declarations.append(
            builder.let("function_" + name, builder.field(builder.use("function_" + name + "_definition"), "func"))
        )
        out = self.late.setdefault(schema, [])
        set_function(
            builder,
            out,
            self.qualifier,
            "function_" + name,
            builder.record(entry("node_context", self.context_type()), *argument_fields),
            result,
            body_,
            self.error_type(),
            False,
        )
        self.names[name] = builder.use("function_" + name)


def test_module(builder, functions, setup, cases, setup_file, part):
    """A test module's two parts: `setup`, the module of the setup statements (`setup(builder, functions)` ->
    (statements, mirrors)) at its top level, returning the record of what the tests use; `test`, which imports it
    (`setup_file`), binds the cases' byte vectors (`Vectors`), then each case's statement."""
    block, mirrors = setup(builder, functions)
    if part == "setup":
        return block
    top = [
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", "themodel_dynamic.atz")),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", "inarybay_dynamic.atz")),
        builder.let("setup", builder.import_local("setup", setup_file)),
    ]
    vectors = Vectors(builder)
    statements = [case.statement() for case in cases(builder, builder.use("setup"), mirrors, vectors)]
    return top + vectors.statements + statements


def expected_log(builder, functions, setup, cases):
    """The expected log of a test module: the lines the crate's assertions call for."""
    _, mirrors = setup(builder, functions)
    lines = []
    for case in cases(builder, builder.use("setup"), mirrors, Vectors(builder)):
        lines += case.expected
    return "\n".join(lines) + "\n"
