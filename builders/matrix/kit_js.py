"""The matrix kit of the js target: a case's checks run in the main script, an app `at run` runs with node, and a
failed check exits with its index (1-based, in the order roots.py stages them) through `process.exit`; passing
every check exits 0. js has `bigint` (an integer) and `number` (a float) and no unsigned type. The case's functions
are function dependencies (`function_declare`, then `function_implementation`), so their bodies can call each other and
themselves. A struct is a `js.record` (a record literal converts to it), declared first and given its fields by
`js.record_implementation` (so an option of it, or a struct holding that option, can name it before), a union a
`js.tagged` with a `js.variant` constructor per variant, an option the `js.tagged` of `some` and `none`, an interface a
`js.object` with methods (its operand value a `js.method_reference` per method), an implementation a `js.implementation`
(its operand value the `js.implementation_new` constructor)."""

from . import keys


def _type(builder, name):
    return builder.field(builder.use("js"), name)


class Body:
    """What code staged in the script (the checks and function bodies) sees: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lowered(self, name):
        return self.builder.lower(self.builder.use(name))

    def type_(self, name):
        return self.builder.lower(_type(self.builder, name))

    def boolean_type(self):
        return self.builder.lower(_type(self.builder, "bool"))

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

    def fail(self, index, message):
        return self.builder.call(
            self._lowered("exit"), self.builder.module_builder.as_(self.builder.number(index), self.type_("number"))
        )


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("js"), "function"),
        builder.record(
            builder.entry("parameters", builder.tuple(*parameters)), builder.entry("return_type", return_type)
        ),
    )


class TopBody:
    """The module's top, where function and declared types are made."""

    def __init__(self, builder):
        self.builder = builder

    def type_(self, name):
        return _type(self.builder, name)

    def boolean_type(self):
        return _type(self.builder, "bool")

    def declaration_type(self, key):
        return self.builder.use("declaration_type_" + key)


def _declaration(builder, out, declaration, top_body):
    """Binds `declaration_type_<key>` to the declaration's type and `declaration_<key>` to its operand value (a struct's
    type is bound already: declared first)."""
    key = declaration.key
    if declaration.kind == "struct":
        # the js.record (declared already) given the fields: a record literal converts to it
        fields = keys.record_of(builder, [(name, type_in(top_body)) for name, type_in in declaration.members])
        out.append(
            builder.call(
                builder.field(builder.use("js"), "record_implementation"),
                builder.record(
                    builder.entry("record", builder.use("declaration_type_" + key)), builder.entry("fields", fields)
                ),
            )
        )
        out.append(builder.let("declaration_" + key, builder.use("declaration_type_" + key)))
    elif declaration.kind in ("union", "option"):
        # a js.tagged union (an option is the one of `some` and `none`), a variant without a payload taking
        # `undefined` (so its constructor takes `()`); the operand value is the type and a constructor per variant
        members = list(declaration.members) + ([("none", None)] if declaration.kind == "option" else [])
        variants = [
            (name, _type(builder, "undefined") if type_in is None else type_in(top_body)) for name, type_in in members
        ]
        out.append(
            builder.let(
                "declaration_type_" + key,
                builder.call(builder.field(builder.use("js"), "tagged"), keys.record_of(builder, variants)),
            )
        )
        constructors = [
            (
                variant,
                builder.call(
                    builder.field(builder.use("js"), "variant"),
                    builder.record(
                        builder.entry("type", builder.use("declaration_type_" + key)),
                        builder.entry("key", keys.key_expression(builder, variant)),
                    ),
                ),
            )
            for variant, _ in variants
        ]
        out.append(
            builder.let(
                "declaration_" + key,
                keys.record_of(builder, [("type", builder.use("declaration_type_" + key)), *constructors]),
            )
        )
    elif declaration.kind == "interface":
        # a js.object with the methods (of no arguments); the operand value holds a method reference per method
        # (`valued.value((x))` is `x.value()`)
        out.append(
            builder.let(
                "declaration_type_" + key,
                builder.call(
                    builder.field(builder.use("js"), "object"),
                    builder.record(builder.entry("name", builder.string(key))),
                ),
            )
        )
        methods = builder.record(
            *[
                builder.entry(name, _function_type(builder, [], type_in(top_body)))
                for name, type_in in declaration.members
            ]
        )
        out.append(
            builder.call(
                builder.field(builder.use("js"), "members"),
                builder.record(
                    builder.entry("object", builder.use("declaration_type_" + key)),
                    builder.entry("fields", builder.record()),
                    builder.entry("methods", methods),
                ),
            )
        )
        references = [
            builder.entry(
                name,
                builder.call(
                    builder.field(builder.use("js"), "method_reference"),
                    builder.record(
                        builder.entry("object", builder.use("declaration_type_" + key)),
                        builder.entry("name", builder.string(name)),
                    ),
                ),
            )
            for name, _ in declaration.members
        ]
        out.append(builder.let("declaration_" + key, builder.record(*references)))
    elif declaration.kind == "implementation":
        # a js.implementation of the interface, each method's body the case's method body (over `inner`); the operand
        # value holds the constructor
        inner = declaration.inner(top_body)
        implementations = [
            builder.entry(
                name,
                builder.record(
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("body", builder.stage(builder.sequence(builder.return_(call(Body(builder)))))),
                ),
            )
            for name, call in declaration.members
        ]
        out.append(
            builder.let(
                "declaration_type_" + key,
                builder.call(
                    builder.field(builder.use("js"), "implementation"),
                    builder.record(
                        builder.entry("name", builder.string(key)),
                        builder.entry("object", builder.use("declaration_type_" + declaration.interface)),
                        builder.entry("inner", inner),
                        builder.entry("methods", builder.record(*implementations)),
                    ),
                ),
            )
        )
        constructor = builder.call(
            builder.field(builder.use("js"), "implementation_new"),
            builder.record(builder.entry("type", builder.use("declaration_type_" + key))),
        )
        out.append(builder.let("declaration_" + key, builder.record(builder.entry("new", constructor))))
    else:
        raise AssertionError(declaration.kind)


def program(builder, matrix_file, declarations, functions, statements):
    from .. import (
        target_builder,
    )  # the registry imports the kits: target_builder (through source_builder) imports the registry

    top = []
    top.append(builder.let("matrix", builder.import_local("matrix", matrix_file)))
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))
    top.append(
        builder.let(
            "exit",
            builder.call(
                builder.field(builder.use("js"), "global_function"),
                builder.record(
                    builder.entry("name", builder.string("process.exit")),
                    builder.entry("type", _function_type(builder, [_type(builder, "number")], _type(builder, "void"))),
                ),
            ),
        )
    )
    top_body = TopBody(builder)
    # Every struct is declared (a js.record without fields) before any declaration is made, so any can name it.
    for declaration in declarations:
        if declaration.kind == "struct":
            top.append(
                builder.let(
                    "declaration_type_" + declaration.key,
                    builder.call(
                        builder.field(builder.use("js"), "record_declare"),
                        builder.record(builder.entry("name", builder.string(declaration.key))),
                    ),
                )
            )
    for declaration in declarations:
        _declaration(builder, top, declaration, top_body)
    # Every function is declared before any body is given, so bodies can call each other and themselves.
    for function in functions:
        parameters = [type_in(top_body) for _, type_in in function.parameters]
        return_type = _type(builder, "void") if function.return_type is None else function.return_type(top_body)
        top.append(
            builder.let(
                "function_" + function.key,
                builder.call(
                    builder.field(builder.use("js"), "function_declare"),
                    builder.record(
                        builder.entry("name", builder.string(function.key)),
                        builder.entry(
                            "parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])
                        ),
                        builder.entry("type", _function_type(builder, parameters, return_type)),
                    ),
                ),
            )
        )
    for function in functions:
        body = Body(builder)
        top.append(
            builder.let(
                "function_" + function.key,
                builder.call(
                    builder.field(builder.use("js"), "function_implementation"),
                    builder.record(
                        builder.entry("dep", builder.use("function_" + function.key)),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.sequence(builder.return_(function.call(body)))
                                if function.valued
                                else function.call(body)
                            ),
                        ),
                    ),
                ),
            )
        )
    top.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"), "run", builder.stage(builder.sequence(*statements(Body(builder))))
            ),
        )
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("js_module"),
                    "render",
                    builder.record(builder.entry("frames", builder.string("frames.json"))),
                ),
            ),
        )
    )
    top.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    builder.entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    builder.entry(
                        "bytes",
                        builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js")),
                    ),
                ),
            )
        )
    )
    return top
