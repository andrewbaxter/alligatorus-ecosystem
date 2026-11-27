"""The llvm matrix kit's program: an app module whose entry function runs the checks, with the types, function
types and declared types made in a setup block one stage below the module (as the llvm app builders do) and the
functions declared, then implemented, at the module's top. A struct is the target's struct (`library.record`), a union
a union_llvm.atz union, an option an option_llvm.atz option (`Native.libraries`). An implementation is a named struct
(`library.record_declare`) holding its `inner` value, with a constructor function (`A.new(v)`) and a function per
method over the struct; an interface an interface_tagged_llvm.atz interface over its implementations (`S.m((x))` its
method reference), declared at the top once the implementations' functions exist (so the setup block's function
types can't name an interface). `Native` holds the kit's parts (kit_llvm.py)."""

from collections import namedtuple

from . import keys

# `library_file`: the target module's file; `module_binding`: its module value's binding; `entry(builder, fields)`: the
# entry function's definition from its record fields (`module`, `parameters`, `type`, `body`), `entry_return` its return
# primitive; `primitives`: every primitive the kit binds; `libraries`: the module file of each declaration kind a
# library provides (`option`, `union`, `interface`); `fail(builder, body, index)`: the
# failure report; `exit_ok(builder, body)`: the entry's last statements; `imports(builder, top)`: module-level imports
# and host functions; `finish(builder)`: the module's last expression.
Native = namedtuple(
    "Native",
    [
        "library_file",
        "module_binding",
        "entry",
        "entry_return",
        "primitives",
        "libraries",
        "fail",
        "exit_ok",
        "imports",
        "finish",
    ],
)


def primitive(name):
    """The primitive a type name stands for: a numeric type, or the bool's i1."""
    return "i1" if name == "bool" else name


class Body:
    """What code staged in the module's functions sees: module bindings one stage up."""

    def __init__(self, builder, native):
        self.builder = builder
        self.native = native

    def _lowered(self, name):
        return self.builder.lower(self.builder.use(name))

    def type_(self, name):
        return self._lowered("type_" + name)

    def boolean_type(self):
        return self._lowered("type_i1")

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

    def operands(self, name, record):
        """The statements naming the operand record `record()` the checks share, and a function making a use of it:
        none here, the record is made at each use (target code holds no operand values)."""
        return [], record

    def fail(self, index, message):
        return self.native.fail(self.builder, self, index)


class SetupBody:
    """The setup block's own bindings: where function and declared types are made."""

    def __init__(self, builder):
        self.builder = builder

    def type_(self, name):
        return self.builder.use("type_" + name)

    def boolean_type(self):
        return self.builder.use("type_i1")

    def declaration_type(self, key):
        return self.builder.use("declaration_type_" + key)


def _declaration(builder, native, out, declaration, declarations, body):
    key = declaration.key
    if declaration.kind == "struct":
        # the target's struct (a named aggregate value, made by casting a record literal: `{horizontal: .., vertical:
        # ..} as point`)
        fields = keys.record_of(builder, [(name, type_in(body)) for name, type_in in declaration.members])
        out.append(
            builder.let(
                "declaration_type_" + key, builder.call(builder.field(builder.use("library"), "record"), fields)
            )
        )
        out.append(builder.let("declaration_" + key, builder.use("declaration_type_" + key)))
    elif declaration.kind == "option":
        ((_, type_in),) = declaration.members
        out.append(
            builder.let("declaration_" + key, builder.call(builder.field(builder.use("option"), "type"), type_in(body)))
        )
        out.append(builder.let("declaration_type_" + key, builder.field(builder.use("declaration_" + key), "type")))
    elif declaration.kind == "union":
        # union.atz: declared over the variant names, then given the payloads (the target's unit for a variant
        # without one); the declaration's operand value names each constructor (`choice.number(7)`) and the `type`.
        names = [name for name, _ in declaration.members]
        out.append(
            builder.let(
                "union_declaration_" + key,
                builder.call(
                    builder.field(builder.use("union"), "declare"),
                    builder.tuple(*[keys.key_expression(builder, variant) for variant in names]),
                ),
            )
        )
        payloads = keys.record_of(
            builder,
            [
                (variant, builder.field(builder.use("library"), "unit") if type_in is None else type_in(body))
                for variant, type_in in declaration.members
            ],
        )
        out.append(
            builder.let(
                "union_" + key,
                builder.call(
                    builder.field(builder.use("union"), "implement"),
                    builder.record(
                        builder.entry("union", builder.field(builder.use("union_declaration_" + key), "raw")),
                        builder.entry("payloads", payloads),
                    ),
                ),
            )
        )
        out.append(builder.let("declaration_type_" + key, builder.field(builder.use("union_" + key), "type")))
        constructors = [
            (
                variant,
                builder.call_method(
                    builder.field(builder.use("union_" + key), "make"), "get", keys.key_expression(builder, variant)
                ),
            )
            for variant in names
        ]
        out.append(
            builder.let(
                "declaration_" + key,
                keys.record_of(builder, [("type", builder.use("declaration_type_" + key)), *constructors]),
            )
        )
    elif declaration.kind == "implementation":
        # a named struct (two implementations over the same inner type stay distinct types) holding `inner`, and
        # the types of its constructor and of its methods' functions (over the struct)
        out.append(
            builder.let(
                "declaration_type_" + key,
                builder.call(builder.field(builder.use("library"), "record_declare"), builder.string(key)),
            )
        )
        out.append(
            builder.call(
                builder.field(builder.use("library"), "record_implementation"),
                builder.record(
                    builder.entry("record", builder.use("declaration_type_" + key)),
                    builder.entry("fields", builder.record(builder.entry("inner", declaration.inner(body)))),
                ),
            )
        )
        out.append(
            builder.let(
                "function_type_new_" + key,
                _function_type(builder, [declaration.inner(body)], builder.use("declaration_type_" + key)),
            )
        )
        for name, return_type in _implementation_methods(declaration, declarations):
            out.append(
                builder.let(
                    "function_type_" + key + "_" + name,
                    _function_type(builder, [builder.use("declaration_type_" + key)], return_type(body)),
                )
            )
    elif declaration.kind != "interface":
        raise AssertionError(declaration.kind)


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("library"), "function"),
        builder.record(
            builder.entry("parameters", builder.tuple(*parameters)), builder.entry("return_type", return_type)
        ),
    )


def _implementation_methods(implementation, declarations):
    """(method, return_type) of the implementation `implementation`: its interface's methods."""
    (interface,) = [declaration for declaration in declarations if declaration.key == implementation.interface]
    names = [name for name, _ in implementation.members]
    assert names == [name for name, _ in interface.members], (implementation.key, interface.key)
    return interface.members


def _setup_exports(declaration, declarations):
    """The setup block's bindings of the declaration `declaration` the module's top reads."""
    if declaration.kind == "interface":
        return []
    if declaration.kind == "implementation":
        return ["declaration_type_" + declaration.key, "function_type_new_" + declaration.key] + [
            "function_type_" + declaration.key + "_" + name
            for name, _ in _implementation_methods(declaration, declarations)
        ]
    return ["declaration_" + declaration.key, "declaration_type_" + declaration.key]


def _function(builder, kind, *fields):
    return builder.call(builder.field(builder.use("library"), "function_" + kind), builder.record(*fields))


def _implementations_top(builder, top, declarations, body):
    """The implementations' functions (declared and implemented), then each interface over them:
    `declaration_type_<interface>` the interface type, `declaration_<interface>` its method references by name,
    `declaration_<implementation>` an implementation's constructor.
    """
    for implementation in [declaration for declaration in declarations if declaration.kind == "implementation"]:
        key = implementation.key
        constructor = "function_new_" + key
        top.append(
            builder.let(
                constructor,
                _function(
                    builder,
                    "declare",
                    builder.entry("name", builder.string(key + "_new")),
                    builder.entry("parameters", builder.tuple(builder.string("inner"))),
                    builder.entry("type", builder.use("function_type_new_" + key)),
                ),
            )
        )
        record = builder.module_builder.as_(
            builder.record(builder.entry("inner", builder.use("inner"))),
            builder.lower(builder.use("declaration_type_" + key)),
        )
        top.append(
            builder.let(
                constructor,
                _function(
                    builder,
                    "implementation",
                    builder.entry("dependency", builder.use(constructor)),
                    builder.entry("body", builder.stage(builder.sequence(builder.return_(record)))),
                ),
            )
        )
        for name, call in implementation.members:
            function_key = "function_" + key + "_" + name
            top.append(
                builder.let(
                    function_key,
                    _function(
                        builder,
                        "declare",
                        builder.entry("name", builder.string(key + "_" + name)),
                        builder.entry("parameters", builder.tuple(builder.string("self"))),
                        builder.entry("type", builder.use("function_type_" + key + "_" + name)),
                    ),
                )
            )
            code = builder.sequence(
                builder.let("inner", builder.field(builder.use("self"), "inner")), builder.return_(call(body))
            )
            top.append(
                builder.let(
                    function_key,
                    _function(
                        builder,
                        "implementation",
                        builder.entry("dependency", builder.use(function_key)),
                        builder.entry("body", builder.stage(code)),
                    ),
                )
            )
        top.append(builder.let("declaration_" + key, builder.record(builder.entry("new", builder.use(constructor)))))
    for interface in [declaration for declaration in declarations if declaration.kind == "interface"]:
        key = interface.key
        implementations = [
            declaration
            for declaration in declarations
            if declaration.kind == "implementation" and declaration.interface == key
        ]
        implementation_records = [
            builder.entry(
                declaration.key,
                builder.record(
                    builder.entry("self", builder.use("declaration_type_" + declaration.key)),
                    builder.entry(
                        "methods",
                        builder.record(
                            *[
                                builder.entry(name, builder.use("function_" + declaration.key + "_" + name))
                                for name, _ in declaration.members
                            ]
                        ),
                    ),
                ),
            )
            for declaration in implementations
        ]
        setup_body = SetupBody(builder)
        methods = builder.record(
            *[builder.entry(name, return_type(setup_body)) for name, return_type in interface.members]
        )
        top.append(
            builder.let(
                "interface_" + key,
                builder.call(
                    builder.field(builder.use("interface"), "declare"),
                    builder.record(
                        builder.entry("methods", methods),
                        builder.entry("implementations", builder.record(*implementation_records)),
                    ),
                ),
            )
        )
        top.append(builder.let("declaration_type_" + key, builder.field(builder.use("interface_" + key), "type")))
        references = [
            builder.entry(
                name,
                builder.call_method(
                    builder.field(builder.use("interface_" + key), "methods"), "get", builder.string(name)
                ),
            )
            for name, _ in interface.members
        ]
        top.append(builder.let("declaration_" + key, builder.record(*references)))


def program(native, builder, matrix_file, declarations, functions, statements):
    library_file = native.library_file
    setup = [builder.let("library", builder.import_local("library", library_file))]
    if any(declaration.kind == "option" for declaration in declarations):
        setup.append(builder.let("option", builder.import_local("option", native.libraries["option"])))
    if any(declaration.kind == "union" for declaration in declarations):
        setup.append(builder.let("union", builder.import_local("union", native.libraries["union"])))
    setup.append(
        builder.let(native.module_binding, builder.call(builder.field(builder.use("library"), "new"), builder.tuple()))
    )
    for primitive_name in native.primitives:
        setup.append(builder.let("type_" + primitive_name, builder.field(builder.use("library"), primitive_name)))
    setup_body = SetupBody(builder)
    for declaration in declarations:
        _declaration(builder, native, setup, declaration, declarations, setup_body)

    setup.append(
        builder.let("entry_function_type", _function_type(builder, [], builder.use("type_" + native.entry_return)))
    )
    for function in functions:
        return_type = builder.use("type_void") if function.return_type is None else function.return_type(setup_body)
        setup.append(
            builder.let(
                "function_type_" + function.key,
                _function_type(builder, [type_in(setup_body) for _, type_in in function.parameters], return_type),
            )
        )
    exported = [native.module_binding, "entry_function_type"] + [
        "type_" + primitive_name for primitive_name in native.primitives
    ]
    exported += ["function_type_" + function.key for function in functions]
    exported += [name for declaration in declarations for name in _setup_exports(declaration, declarations)]
    setup.append(builder.return_(builder.record(*[builder.entry(name, builder.use(name)) for name in exported])))

    top = [
        builder.let("matrix", builder.import_local("matrix", matrix_file)),
        builder.let("library", builder.import_local("library", library_file)),
    ]
    native.imports(builder, top)
    if any(declaration.kind == "interface" for declaration in declarations):
        top.append(builder.let("interface", builder.import_local("interface", native.libraries["interface"])))
    top.append(builder.let("setup", builder.lower(builder.module_builder.sequence(setup))))
    for name in exported:
        top.append(builder.let(name, builder.field(builder.use("setup"), name)))
    # Every function is declared before any body, so a body may call any of them (itself included).
    for function in functions:
        top.append(
            builder.let(
                "function_" + function.key,
                builder.call(
                    builder.field(builder.use("library"), "function_declare"),
                    builder.record(
                        builder.entry("name", builder.string(function.key)),
                        builder.entry(
                            "parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])
                        ),
                        builder.entry("type", builder.use("function_type_" + function.key)),
                    ),
                ),
            )
        )
    body = Body(builder, native)
    _implementations_top(builder, top, declarations, body)
    for function in functions:
        code = builder.sequence(builder.return_(function.call(body))) if function.valued else function.call(body)
        top.append(
            builder.let(
                "function_" + function.key,
                builder.call(
                    builder.field(builder.use("library"), "function_implementation"),
                    builder.record(
                        builder.entry("dependency", builder.use("function_" + function.key)),
                        builder.entry("body", builder.stage(code)),
                    ),
                ),
            )
        )
    top.append(
        native.entry(
            builder,
            [
                builder.entry("module", builder.use(native.module_binding)),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", builder.use("entry_function_type")),
                builder.entry(
                    "body", builder.stage(builder.sequence(*statements(body), *native.exit_ok(builder, body)))
                ),
            ],
        )
    )
    top.append(native.finish(builder))
    return top
