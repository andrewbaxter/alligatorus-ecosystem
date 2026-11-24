"""The node functions of the inarybay crate's ported format and network tests on the llvm target
(inarybay_llvm_formats_test.py, inarybay_llvm_network_test.py): the crate's `quote!` closures as staged bodies
(constant `types.expr` values the test's setup module binds as `fn_<name>`: the schema's `value`-typed function
fields hold them where the dynamic layer holds function values), in inarybay-llvm.atz's calling convention (a
node's function takes one record of code values, `{node_context, inputs, context}` reading, `{node_context, value,
context}` writing, `{node_context, context}` deriving or computing, `{node_context, inputs}` checking, and yields the
code of its result: inarybay_llvm.py).

A function's body is a snippet (staged llvm code the generator evaluates in the generated reader's or writer's
context, with the argument record's fields bound under their names in a scope nested in its own:
inarybay_llvm_nodes `_function_lets`), so it inlines where the generated code calls it and throws the codec's `custom`
error (`llvm.throw` of `inarybay_llvm.error.type`) straight out of the enclosing generated function. `LlvmFunctions`
collects the declarations (the `fn_<name>` bodies and the C strings of the failure details); `names` maps the names the
schemas use to the bodies lowered into the setup body (inarybay_mirror.Mirror's `fns`). Snippet helpers:
`module_use(name)` a setup module binding (one lowering: the body is staged at the module), `primitive_type(primitive)`
the llvm type `t_<primitive>`, `number(value, primitive)` a typed literal, `argument(field)` an argument record field (a
scope use of its binding: the value, not its code again), `wrap(value, primitive)` an int conversion, `valued(label,
*statements)` a block yielding its last element, `throw(detail)` the custom error at the node's position
(`node_context`)."""

from ..source_builder import entry
from .inarybay_snippets import up

# The argument record's fields by the mode a node's function runs in (inarybay_llvm.py); every one also holds
# `new_bytes` (`LlvmFunctions.new_bytes`); a custom node's `types`, `constructors` and `lists` too
# (`LlvmFunctions.model_type`, `make`, `list_new`).
READ = ["node_context", "inputs", "context", "types", "constructors", "lists"]
WRITE = ["node_context", "value", "context", "types", "constructors", "lists"]
DERIVE = ["node_context", "context"]
CHECK = ["node_context", "inputs", "context"]
COMPUTE = ["node_context", "context"]


class LlvmFunctions:
    def __init__(self, builder, qualifier):
        self.builder = builder
        self.qualifier = qualifier
        self.declarations = []
        self.names = {}
        self._details = {}

    # --- in snippets ---

    def module_use(self, name):
        """In a body: the module binding `name` (a body is staged inside the setup function: two lowerings)."""
        return up(self.builder, self.builder.use(name))

    def primitive_type(self, primitive):
        return self.module_use("type_" + primitive)

    def number(self, value, primitive):
        return self.builder.module_builder.as_(self.builder.number(value), self.primitive_type(primitive))

    def true(self):
        return self.builder.module_builder.as_(self.builder.boolean(True), self.primitive_type("i1"))

    def false(self):
        return self.builder.module_builder.as_(self.builder.boolean(False), self.primitive_type("i1"))

    def argument(self, field):
        """In a body: the field of the argument record, bound under its name in the generator's nested scope where the
        body is evaluated (inarybay_llvm_nodes `_function_lets`): a plain scope use."""
        return self.builder.use(field)

    def wrap(self, value, primitive):
        return self.builder.call(self.builder.field(value, "wrap"), self.primitive_type(primitive))

    def new_bytes(self):
        """In a body: a new owned byte vec (the argument record's `new_bytes`)."""
        builder = self.builder
        return builder.call(self.argument("new_bytes"), builder.tuple())

    def list_new(self, port):
        """In a custom node's body: a new owned vec of the list-typed port `port` of the node (`output` the value's;
        the argument record's `lists`)."""
        builder = self.builder
        return builder.call(builder.field(self.argument("lists"), port), builder.tuple())

    def model_type(self, name):
        """In a custom node's body: the llvm type of the model's named type `name` (the argument record's `types`)."""
        return self.builder.field(self.argument("types"), name)

    def make(self, union, variant, payload):
        """In a custom node's body: the union value of the model union `union`'s variant `variant` over `payload`
        (the argument record's `constructors`; `()` for a variant carrying nothing), typed by the union."""
        builder = self.builder
        return builder.module_builder.as_(
            builder.call(builder.field(self.argument("constructors"), union, variant), payload), self.model_type(union)
        )

    def valued(self, label, *statements):
        builder = self.builder
        return builder.module_builder.labeled(
            label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
        )

    def loop(self):
        """The llvm infinite loop value (a `foreach` over it runs until a labeled return leaves it)."""
        return up(self.builder, self.builder.field(self.builder.use("llvm"), "loop"))

    def while_(self, label, condition, *statements):
        builder = self.builder
        return builder.module_builder.labeled(
            label,
            builder.foreach(
                self.loop(),
                "_",
                builder.sequence(
                    builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
                ),
            ),
        )

    def and_(self, first, second):
        return self.builder.if_else(first, second, self.false())

    def or_(self, first, second):
        return self.builder.if_else(first, self.true(), second)

    def throw(self, detail):
        """The codec's `custom` error with the detail text, at the node and offset of the function's `node_context`."""
        builder = self.builder
        if detail not in self._details:
            name = f"string_detail_{len(self._details)}"
            self._details[detail] = name
            self.declarations.append(
                builder.let(
                    name,
                    builder.call(
                        builder.field(builder.use("llvm"), "c_string_dependency"),
                        builder.record(entry("name", builder.string(name)), entry("text", builder.string(detail))),
                    ),
                )
            )
        text = builder.module_builder.field(
            builder.call(self.module_use(self._details[detail]), builder.tuple()), builder.number(0)
        )
        payload = builder.module_builder.as_(
            builder.record(entry("detail", text)), self.module_use("error_kind_payload_custom")
        )
        error = builder.module_builder.as_(
            builder.record(
                entry("kind", builder.call(self.module_use("error_kind_custom"), payload)),
                entry("node", builder.field(self.argument("node_context"), "node")),
                entry("offset", builder.field(self.argument("node_context"), "offset")),
            ),
            self.module_use("type_error"),
        )
        return builder.call(up(builder, builder.field(builder.use("llvm"), "throw")), error)

    # --- module level ---

    def function(self, name, fields, expr):
        """The function `name`: a staged body (a constant `types.expr`, a host value the schema holds like the dynamic
        layer's function values) whose result is the snippet `expr` (a statement for a function yielding nothing)
        over the argument record's `fields`, read by `argument` as plain names: the generator binds them in a nested
        scope and evaluates the body there (inarybay_llvm_nodes `node_function`). The body is staged where the schema
        uses it (inside the setup function: a module-level constant lowered in would resolve the names at the module).
        Module references in it (`module_use`) are two lowerings. The value is the constant expression a `stage` in a
        constant function's body yields (the schema's `value` fields hold host values; `node_function` casts it to
        `types.expr`).
        """
        self.names[name] = self.builder.stage(expr)
