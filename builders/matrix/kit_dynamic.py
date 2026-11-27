"""The matrix kit of the dynamic target (the builtin target `lower` blocks run on): a case's checks run in a
block evaluated when the module compiles, and a failed check panics, failing the build."""

from . import keys

# Where code is: the module's top (the checks; the definitions are the fields of `definitions`), the block defining the
# declared types and functions (its own bindings), or a function or method body one stage below that block.
TOP = "top"
BLOCK = "block"
INNER = "inner"


class Body:
    """What code sees at `where`: `declarations` are the DeclarationInstances by key, `parameters` a function's
    parameters (or a method's `inner`) as expressions. An option type is made where it is used in the block
    (types.option can't leave it), once at the module's top for the checks; a struct (a declared record:
    `definer.record(name)`, its fields given by `impl`, so it can be named before), union, interface or implementation
    is its builder's, defined once in the block."""

    def __init__(self, builder, where, declarations, parameters=None):
        self.builder = builder
        self.where = where
        self.declarations = declarations
        self.parameters = parameters or {}

    def _block_binding(self, name):
        """The block's binding `name`."""
        return self.builder.lower(self.builder.use(name)) if self.where == INNER else self.builder.use(name)

    def type_(self, name):
        return self.builder.module_builder.builtin("types", name)

    def boolean_type(self):
        return self.builder.module_builder.types_bool()

    def matrix(self):
        return self._block_binding("matrix") if self.where != TOP else self.builder.use("matrix")

    def function(self, key):
        if self.where == TOP:
            return self.builder.field(self.builder.use("definitions"), "function_" + key)
        function_value = self.builder.field(self.builder.use("function_builder_" + key), "func")
        return self.builder.lower(function_value) if self.where == INNER else function_value

    def declaration(self, key):
        declaration = self.declarations[key]
        builder = self.builder
        if self.where == TOP:
            if declaration.kind == "option":
                return builder.use("declaration_" + key)
            return builder.field(builder.use("definitions"), "declaration_" + key)
        if declaration.kind == "option":
            return self.option(declaration)
        if declaration.kind == "struct":
            return self._block_binding("record_type_" + key)
        if declaration.kind == "union":
            variants = [
                (name, self._block_binding("union_variant_" + key + "_" + str(i)))
                for i, (name, _) in enumerate(declaration.members)
            ]
            return keys.record_of(
                builder,
                [("type", builder.field(self._block_binding("union_builder_" + key), "type")), *variants],
                self.where == INNER,
            )
        if declaration.kind == "interface":
            return builder.field(self._block_binding("interface_builder_" + key), "type")
        if declaration.kind == "implementation":
            return builder.record(
                builder.entry("new", builder.field(self._block_binding("object_builder_" + key), "new"))
            )
        raise AssertionError(declaration.kind)

    def option(self, declaration):
        """The option type `declaration` declares, made here."""
        ((_, type_in),) = declaration.members
        return self.builder.call(self.builder.module_builder.types_option(), type_in(self))

    def declaration_type(self, key):
        declaration = self.declarations[key]
        if declaration.kind in ("struct", "option", "interface"):
            return self.declaration(key)
        assert self.where != TOP, "checks don't name declared types"
        prefix = {"union": "union_builder_", "implementation": "object_builder_"}[declaration.kind]
        return self.builder.field(self._block_binding(prefix + key), "type")

    def parameter(self, name):
        return self.parameters[name]

    def operands(self, name, record):
        """The statements naming the operand record `record()` the checks share, and a function making a use of it:
        bound once as `name` (the checks run at the module's top)."""
        return [self.builder.let(name, record())], lambda: self.builder.use(name)

    def fail(self, index, message):
        return self.builder.module_builder.panic(self.builder.string("matrix: " + message))


def _declaration(builder, out, declaration, body, declarations):
    """The block's statements defining `declaration`'s builders (an option needs none; a struct is declared already)."""
    key = declaration.key
    if declaration.kind == "struct":
        out.append(
            builder.call_method(
                builder.use("record_builder_" + key),
                "impl",
                keys.record_of(builder, [(name, type_in(body)) for name, type_in in declaration.members]),
            )
        )
    elif declaration.kind == "union":
        out.append(
            builder.let(
                "union_builder_" + key, builder.call(builder.field(builder.use("definer"), "union"), builder.tuple())
            )
        )
        for i, (name, type_in) in enumerate(declaration.members):
            payload = builder.tuple() if type_in is None else type_in(body)
            out.append(
                builder.let(
                    "union_variant_" + key + "_" + str(i),
                    builder.call(
                        builder.field(builder.use("union_builder_" + key), "variant"),
                        builder.record(
                            builder.entry("tag", keys.key_expression(builder, name)), builder.entry("type_ref", payload)
                        ),
                    ),
                )
            )
    elif declaration.kind == "interface":
        out.append(
            builder.let(
                "interface_builder_" + key, builder.call_method_no_argument(builder.use("definer"), "interface")
            )
        )
        out.append(builder.interface_implementation(builder.use("interface_builder_" + key), False))
        for name, type_in in declaration.members:
            out.append(
                builder.call_method(
                    builder.use("interface_builder_" + key),
                    "func",
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("arg", builder.tuple()),
                        builder.entry("ret", builder.option_type_some(type_in(body))),
                        builder.entry("exception_type", builder.option_type_none()),
                    ),
                )
            )
    elif declaration.kind == "implementation":
        out.append(builder.let("object_builder_" + key, builder.define_object(builder.use("definer"), key)))
        out.append(builder.object_implementation(builder.use("object_builder_" + key), declaration.inner(body)))
        inner = Body(builder, INNER, declarations, {"inner": builder.use("inner")})
        methods = [(name, call(inner)) for name, call in declaration.members]
        out.append(
            builder.implement_interface(
                builder.use("object_builder_" + key), body.declaration_type(declaration.interface), *methods
            )
        )


def program(builder, matrix_file, declarations, functions, statements):
    """The root: the case's declared types and functions defined in a block (a function's body is an expression:
    its value is the return value; it takes its parameter, or its parameters as a tuple), then the checks
    `statements(body)`, run as the module compiles."""
    declarations_by_key = {declaration.key: declaration for declaration in declarations}
    top = [builder.let("matrix", builder.import_local("matrix", matrix_file))]
    if declarations or functions:
        block_statements = [
            builder.let("matrix", builder.import_local("matrix", matrix_file)),
            builder.let("definer", builder.define()),
        ]
        # `option_type` (the option of eval types): the functions' and interface methods' result and exception types
        if functions or any(declaration.kind == "interface" for declaration in declarations):
            block_statements.append(builder.option_type_let())
        block_body = Body(builder, BLOCK, declarations_by_key)
        # Every struct is declared first, so any declaration can name it.
        for declaration in declarations:
            if declaration.kind == "struct":
                block_statements.append(
                    builder.let(
                        "record_builder_" + declaration.key,
                        builder.call_method(builder.use("definer"), "record", builder.string(declaration.key)),
                    )
                )
                block_statements.append(
                    builder.let(
                        "record_type_" + declaration.key,
                        builder.field(builder.use("record_builder_" + declaration.key), "type"),
                    )
                )
        for declaration in declarations:
            _declaration(builder, block_statements, declaration, block_body, declarations_by_key)
        for function in functions:
            block_statements.append(
                builder.let(
                    "function_builder_" + function.key, builder.define_function(builder.use("definer"), function.key)
                )
            )
        for function in functions:
            types = [type_in(block_body) for _, type_in in function.parameters]
            if len(function.parameters) == 1:
                argument = types[0]
                parameters = {function.parameters[0][0]: builder.use("arg")}
            else:
                argument = builder.tuple(*types)
                parameters = {
                    name: builder.module_builder.field(builder.use("arg"), builder.number(i))
                    for i, (name, _) in enumerate(function.parameters)
                }
            return_type = (
                builder.option_type_none()
                if function.return_type is None
                else builder.option_type_some(function.return_type(block_body))
            )
            code = function.call(Body(builder, INNER, declarations_by_key, parameters))
            block_statements.append(
                builder.function_implementation(
                    builder.use("function_builder_" + function.key),
                    argument,
                    return_type,
                    builder.option_type_none(),
                    builder.stage(code),
                )
            )
        block_statements.append(builder.finish(builder.use("definer")))
        exported = [
            builder.entry(
                "function_" + function.key, builder.field(builder.use("function_builder_" + function.key), "func")
            )
            for function in functions
        ]
        exported += [
            builder.entry("declaration_" + declaration.key, block_body.declaration(declaration.key))
            for declaration in declarations
            if declaration.kind != "option"
        ]
        block_statements.append(builder.return_(builder.record(*exported)))
        top.append(builder.let("definitions", builder.lower(builder.sequence(*block_statements))))
    top_body = Body(builder, TOP, declarations_by_key)
    # the checks' option types, made once at the top
    top.extend(
        builder.let("declaration_" + declaration.key, top_body.option(declaration))
        for declaration in declarations
        if declaration.kind == "option"
    )
    top.extend(statements(top_body))
    return top
